# 第一步交付：整机几何第一版（等确认；已过第三方审查修订）

> 只做了一件事：**把软件自己的整机几何解析出来、渲染出来**。
> 2026-10-31 经三个独立模型对抗式审查（`probe/REVIEW_SUMMARY.md`），本文件里被证伪的数字已按实测改正，标记【审查修订】。
> 没有改台面、没有编尺寸、没有动协议/动画代码。

主图：[`out/step1_sheet.png`](../out/step1_sheet.png)（A 台面装配 / B 加 MCA96 手臂 / C 俯视 / D 手臂单体）

---

## 一、三条数据链（全部来自软件本体）

| 链 | 文件 | 内容 | 本轮状态 |
|---|---|---|---|
| 几何 | `Meshes\*.xmsh` → `Mesh3D` | 耗材/底板/侧墙/塔架 | **317 / 317 解码成功**（`assets/meshes/`，多 part 合并去重） |
| 摆位 | `Workspaces\*.xwsp` + `Components\*.xcmp` + `Sites\*.xsit` + `Connectors\*.xcon` | 层级位姿累乘 → 绝对 4×4 | **118/118 工作区解析通过** |
| 仪器模块 | `meta\*.x3d`（`Instrument/Mca96/Mca384/Liha/Cga/Grippers`） | 整机壳 + 各手臂（米，命名轴 X_AXIS>Y_AXIS>Z_AXIS>HEAD） | 已解析并单独渲染 |

### 摆位链（这是上一棒缺的那一环）

```
绝对位姿 = Π ( 父组件 xcmp.ArrangementTemplate.PositionInParent
                + 阵列展开 SitesInX/Y/Z × SiteSpacingInX/Y/Z（Y 最快→X→Z）
                + xsit.Orientation（绕 Z 0/90/180/270）
                + xcon.ConnectorTemplate.PositionInParent / Orientation )
```
- `Adjustment` 在 **33020 个站点实例里只有 nil 或单位阵**，从不参与 → 上一棒想从它挖绝对坐标是挖不到的。
- `CreateChildrenComponents` **1063 个模板全 false** → 不存在"模板自动生成墙体"。
- 子件落位唯一权威是 **`xcon`**（10604 个连接器）。

### 坐标系（已被数据钉死）

- 单位 **毫米**；**X = 台面宽（0…1979）**，**Y = 深度（0…606.5）**，**Z = 上**（台面 ≈ z 0；框架体积 z∈[−137, 0]）
- 1080 基座在原点、单位阵、`Dimension = 1979 × 606.5 × 137`
- 槽位阵列实测间距 **25.0 mm**（`WorktableFrame_WorktableGrids`：84.5, 109.5, 134.5, …）

---

## 二、数值校验（不是"看着像"）

| 校验 | 结果 |
|---|---|
| 网格包围盒 vs 组件声明 `Dimension` | 【审查修订】逐轴比对（允许单位因子与一次 XY 轴交换）：`wt_full` **86/100 ≤2%**、**91/100 ≤5%**；超差的是「声明包络大于网格」（清洗站 25 vs 15 mm、Trough Nest 54 vs 88.2 mm）与 1 个退化网格（Front Wall 1080）。旧口径「60/60 比值 0.988–1.005」只比一维最大值，测不出单轴/轴序错，已废弃 |
| 父子链自洽 `M.t == M_p.R·local_pos + M_p.t` | 400/400 节点 |
| 旋转块正交性 `det(R)=+1` | 400/400 |
| site / ConnectedComponent / LabwareName 计数 | 338 = 338，61 = 61，62 = 61 + Frame 自身 `myWT` |
| 网格引用命中 `.xmsh` | 【审查修订】`xcmp` 内 `WorktableMesh` 引用 **499 条 / 246 唯一 / 缺失 0**（原写 6138/6138，未交代分母，已撤） |
| `xcon.SiteGuid == site.BaseTemplateGuid` | 6860/6860 |
| `xcon.ComponentGuid == CC.CarrierOrLabwareTemplateGuid` | 6835/6860（25 条旧工作区过期绑定，以工作区 guid 为准） |
| 与软件 InfoPad 对照（`20260129_GUVwxl-Copy 1`） | 名称完全一致：`FrameSideWallLeft/Right`、`4 FCA DiTi Nest`、`4 Landscape 61mm Nest`、`5 Landscape 7mm Nest` … |

---

## 三、手臂为什么这么摆

MCA96 的 x3d 模型是 **Y 向上**（立柱 747 mm 在 Y 上），世界要 Z 向上，实测轴向对应关系：

```
x3d 模型轴            →  工作台轴
X (±111 = ArmWidth 223) →  X（台面宽，手臂横向）
Y (6…747)               →  Z（向上，立柱高 747）
Z (−20…832)             →  Y（深度；台面 0…606 + 后部扩展区 588…782）
```

依据：`system.config` 里 `McaSetupConfiguration.ArmWidth = 223` 与模型 X 跨度 ±111 吻合；
【审查修订】全量展开 DEF/USE 后，模型实际包围盒是 **x[−112.5,110.5] y[−66.1,747.0] z[−20,832.5] mm**（旧文写的「z 342…764、长 422」是漏 72.8% 面的残缺几何）。`NomRangeY ≈ 494.5`（竖直行程）落在 747 mm 立柱内；深度 −20…832 覆盖台面与后部扩展区。映射取 det=+1 的 `yup`，**模型本身没有前后基准，这条仍属推断**。

**未定的只有一个自由度**：手臂 X 的落位（模型的 X 是相对手臂自身中心，当前按 X0=0 摆放会插进左侧板 106 mm）。
这就是下一步（P3）要标定的量，见 §四第 1 条。

---

## 四、诚实的缺口

1. **手臂 X 落位（X0）未定标** —— 缺一个基准点。三种补法（按代价排序）：
   a. 软件里跑一次仿真，截一帧手臂 3D 画面反测（最直接）；
   b. 用台面上的 `Tool.MCA96 / Tipblock` 站点 + 吸头锚点 `(15.00, −12.59, 2.45)` 做刚体求解（需先确认 park 姿态）；
   c. 在二进制里找常量（最慢）。
2. **2 个 xmsh 顶点表退化**：`2d1cba9b…(30039798_asm)` = `Front Wall 1080`、`c83428f0…(30157273)`。三条数组头显示位置表只有 16/20 行（覆盖不了 56/72 个面的索引上限 33/48），真顶点表在导出时丢了；现按越界面剔除，只渲染 32/41 个有效面。详见 `probe/FINDINGS_mesh_library.md`。
3. **基座网格 Z 朝向**：XML 逻辑要求框架在 z∈[−137, 0]，而 OBJ 顶点是 0…+137；已在渲染层整体 −137 处理（`tools/scene_from_tree.py::top_origin_z_fix`），根因待定（可能是导出时的原点约定）。
4. `GenerateLabwareItems`、`RobotPaths`、`Reference_Point=(5,18,141)` 语义未解析（暂不影响几何）。

---

## 四之二、两处纠偏（mesh-lib 实测）

- **不要再用 `D:\RE\mesh_clean3` 当基准**：两套算法混产，191/317 面数不符，一批（`600mlTrough` 等）把法线表当成了顶点表（几何是 2×2×2 立方体）。渲染器已改成优先读 `assets/meshes/`。
- **单位阈值 3.0 而不是 5.0**：实测 raw 边长双峰，空档在 2.16–4.33；1080 机架 raw 1.980×0.607×0.137 m 必须 ×1000 才等于 `Dimension` 1979×606.5×137。

## 五、复现命令

```powershell
cd D:\RE\fluentai-ot

# 1) 网格（一次即可；已解好的会跳过）
python servers\fluent-mcp\core\xmsh.py all ..\..\assets\meshes --obj

# 2) 装配树（三选一：auto=当前 RuntimeWorkspace，或指定 xwsp）
python servers\fluent-mcp\core\worktable.py auto out\wt_tree.json
python servers\fluent-mcp\core\worktable.py "<...>\5508f783-....xwsp" out\wt_full.json

# 3) 装配树 -> 场景 -> PNG
python tools\scene_from_tree.py out\wt_full.json out\scene_deck.json --hide "Front Wall,Production Cart"
python tools\render.py out\scene_deck.json out\deck_iso.png --w 1600 --h 950 --ss 2 --az 320 --el 28
python tools\render.py out\scene_deck.json out\deck_top.png --w 1600 --h 800 --ss 2 --az 270 --el 88

# 4) x3d 模块
python tools\x3d_quick.py "...\meta\Mca96\Mca96.x3d" --out out\sc_mca96.json --axis zup2

# 5) 校验
python tools\check_bounds.py out\wt_tree.json
```

---

## 六、需要你确认的三件事

1. **A/C 两图的台面摆放是不是你的机器？**（侧板、塔架、枪头盒位置对不对）
2. **手臂要不要现在就装？** 装的话我需要一次「软件仿真跑到手臂动起来」的截图来定标 X0（或者你告诉我手臂停在哪个槽位上方）。
3. **整机的边界**：这台 `CabinetAvailable=false`、无 Extension，所以"整机"= 1080 基座 + 侧墙 + 台面 + 龙门手臂；如果你要连外壳/柜门一起，那是另一套组件（`BackWall 1080`、`6 Position Wall/Door`），我可以加，但它们在当前工作区是空槽位。


---

## 七、第三方审查与修订（2026-10-31）

三份独立报告 + 本轮修复清单见 **[`probe/REVIEW_SUMMARY.md`](REVIEW_SUMMARY.md)**。摘要：

| 块 | 裁决 | 关键数字 |
|---|---|---|
| 摆位 `core/worktable.py` | 有条件通过（无 P0） | 独立复算 446/446 节点，最大偏差 **5.684e-14 mm** |
| 几何 `xmsh/x3d` | 部分证实（≈60%） | mca96 真值 **51 part / 146,043 面**（原 45/39,659） |
| 渲染 `render.py` | 不通过 → 已修 R1–R11 | 投影闭式解差 2.5e-13 px（成立）；镜像/丢面/z-fighting（已修） |

已修（附验证）：DEF/USE 展开（+106,384 面）、det=−1 镜像映射、共面 z-fighting（换序 0 像素差）、
alpha 混合、近平面裁剪、`--eye` 生效、`unit_scale` 只做单位换算+一次轴交换、`--hide` 剪子树、
基座 −137 改成数据判据、`check_bounds` 逐轴化。自检：`python tools/test_render.py` 四项全 PASS。

未决（防止下一棒当成已完成）：
1. 图 A/C 与软件 Worktable 面板**左右是否镜像**未定案（Reviewer 指出只有把面板 X 镜像，彩色工件才落到 DiTi 那一列）；
2. 手臂 X 落位（X0）未定标；
3. 相机还没与软件面板做标定（P5 才做）。

图 A/B/C **隐藏了 `Front Wall 1080` 与 `Production Cart 1080`**（前者是 960×21×510 的实心前挡板，挡住台面；后者是运输车，位于台面下方 −193…−991 mm），仅为了看清台面，不是数据里没有。
