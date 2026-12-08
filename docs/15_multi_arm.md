# 三臂装配（MCA96 + LiHa + CGA）与一个物理错误的修正

## 一、先说被修掉的错误：8 通道协议该由 LiHa 执行，不是 MCA96

之前所有动画都让 **MCA96（96 通道）** 去执行 8 通道协议 —— 物理上不成立。
`system.config` 里这台机器同时有三条臂：

| 臂 | 配置证据 | 用途 |
|---|---|---|
| MCA96 | `McaSetupConfiguration`（`IsMCA384Head=true`、DiTi 96/384） | 96/384 通道 |
| LiHa（FCA） | `LihaSetupConfiguration`（8 个 `LihaChannelConfiguration`，`SyringeSize 1250`） | 1–8 通道 |
| CGA | `CgaSetupConfiguration`（`GripperType FixedExcentric`） | 夹爪搬板 |

现在按 **通道数自动选臂**：1/8 → `liha`，96 → `mca96`；也可以用 `--arm` 强制指定。
吸头锚点也从**被选中的那条臂自己的模型**算，而不是固定用 MCA96 的 HEAD。

## 二、三臂模型的一个关键实测：它们在同一个龙门坐标系里

```
mca96  51 parts    X -112.5..110.5   Y -20.0..832.5   Z -66.1..747.0   axes={X_AXIS37, Y_AXIS6, Z_AXIS1, HEAD7}
liha   1476 parts  X  -63.5.. 64.5   Y   0.0..947.7   Z -69.3..757.3   axes={X_AXIS1476}
cga    352 parts   X  -63.5.. 63.5   Y -34.5..863.3   Z -59.5..741.5   axes={X_AXIS140, Z_AXIS212}
```

三臂的 **Y（进深）与 Z（高度）范围几乎一致**，只有 X 是各自居中的 ±宽度。
结论：**它们导出在同一个龙门坐标系里，装配时每个臂只差一个 X 平移**。
这既是好消息（未知量从 6 个降到 3 个），也是坏消息（3 个 X 仍然推不出来）。

## 三、3 个 X 现在是 3 个参数，且明确标注"占位"

```powershell
python tools\nl2anim.py "<一句话>" --x0 0 --liha-x 900 --cga-x 1500
```

| 参数 | 含义 | 现在取值 | 依据 |
|---|---|---|---|
| `--x0` | MCA96 静姿态 X | 0 | **占位**（未定标） |
| `--liha-x` | LiHa 静姿态 X | 900 | **占位**，只为渲染时不重叠 |
| `--cga-x` | CGA 静姿态 X | 1500 | **占位**，同上 |

三个都写进 `scene.meta.arms`，并在 HUD/日志里打印。
**这不是从软件数据里推出来的**，所以不写进"已验证"清单 —— 拿到真值改三个数字即可。

## 四、LiHa 的吸头锚点是"最低顶点簇"，口径已注明

MCA96 有 `HEAD` 命名层级，锚点 = HEAD 包围盒底面中心（7 个 part）。
**LiHa 的 x3d 只有 X_AXIS 一层（1476 个 part，没有 HEAD 命名）**，所以退化为：
取整个模型里**最低的那一簇顶点**（`zmin .. zmin+20mm`）的 XY 均值 —— 吸头是最低几何。

```
mca96  anchor = [-9.00, 85.26, -66.10]   (7 个 HEAD part)
liha   anchor = [20.70, 288.95, -69.30]  (1476 个 part，最低簇)
```

LiHa 这个锚点的 Y=289 mm 偏深，**属于未验证的近似**（模型的前后基准没定），
和 X0 一样需要一次仿真画面校准。

## 五、查看器：三臂分组 + 并发加载

- 节点带 `arm_key`，查看器按 `arm_key` 生成一组 `{root, head}`；只有 `meta.animate_arm` 那条臂受时间轴驱动
- 原来一次只 fetch 一个 mesh（1907 个 part 会等到超时），现在改成 **24 并发池** 先取几何再建 mesh
- 实测：**1975 节点 / 247,063 三角面**，无头 Edge 18s 内出图（`out/multiarm.png`）

## 六、复现

```powershell
cd D:\RE\fluentai-ot
python tools\x3d_quick.py "...\meta\Liha\LiHaVx.x3d" --out out\sc_liha.json --axis yup
python tools\x3d_quick.py "...\meta\Cga\CgaVx.x3d"   --out out\sc_cga.json  --axis yup
python tools\nl2anim.py "<一句话>" --liha-x 900 --cga-x 1500
python tools\serve_web.py
```

顺手修：`x3d_quick` 解析 `Coordinate/@point` 时，`LiHaVx.x3d` 里有空段/多空格导致
`inhomogeneous shape` 崩溃；现在只接受"恰好三个数"的段，其余计入 `bad_points`。
