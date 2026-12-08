# 状态快照（第 30 轮）

一页看完：**哪些已闭环、哪些已被证否（别重走）、哪些在等外部输入**。
每条都带可复跑命令或数据出处。

---

## 一、已闭环

| # | 结论 | 证据（可复跑） |
|---|---|---|
| 1 | 台面摆位来自软件数据，446/446 节点最大偏差 **5.684e-14 mm** | `python probe/review_placement_recompute.py phys out/wt_full.json` |
| 2 | 网格 317/317 解码成功、**4,562,806** 面；与独立 NRBF 解码器误差 **0** | `python probe/fixmesh_verify.py` |
| 3 | 尺寸逐轴一致率：**86/100 ≤2%**、91/100 ≤5% | `python tools/check_bounds.py out/wt_full.json` |
| 4 | 三臂装配：MCA96 51 部件/146,043 面、LiHa 1476/10,346、CGA 352/1,728 | `tools/x3d_quick.py` 三个源文件 |
| 5 | 三臂在**同一龙门坐标系**（Y/Z 范围几乎一致），装配只差 X 平移 | `docs/15_multi_arm.md` 的实测表 |
| 6 | 浏览器场景 **1975 节点 / 247,063 面**，无头 Edge 可出图 | `out/multiarm3.png`、`out/mix_frame.png` |
| 7 | 自然语言 6 类句式 + 多句组合，**12/12** | `python tools/test_nl.py` |
| 8 | 模板库 **7/7** 可编译 | `python tools/nl_template.py lint` |
| 9 | GWL 与 **6 份基准**逐字段一致（当前 14/14；总数随 `out/` 里产物个数变化，清空重建后就是 14） | `python tools/check_gwl_conformance.py` |
| 10 | 厂商生产工作单可被读通（24 步/体积集合/孔名集合） | `python tools/test_gwl_read.py` |
| 11 | 多通道一步盖多孔：按列切 + 一步一条记录（整板 194 行 → **26 行**） | `out/tpl_whole.gwl` |
| 12 | 逐孔液量精确：整板转移后源 96 孔=80.0、目标 96 孔=20.0 µL | `python tools/test_pipeline.py`（整板用例） |
| 13 | 搬板之后后续步骤跟新位置（位移 150 = 吸液点差 150） | 同上（搬板用例） |
| 14 | 重复构建一致、构建不改实例表、顺序无关 | `python tools/test_determinism.py` |
| 15 | 从零重建：清空 `out/` 后 **21/21** | 见 §四 |
| 16 | 渲染器四条自检（换序 0 像素差 / alpha 真混合 / 近平面 / 手性） | `python tools/test_render.py` |
| 17 | 四个入口共用一条链（模板/nl2gwl/nl2anim/protocol2anim+MCP+HTTP） | `python tools/test_mcp_preview.py` |
| 18 | 浏览器端有断言（节点/三角面/meshErrors/三臂分组/帧数/包围盒） | `python tools/test_viewer.py` |

## 二、已被证否（**不要重走**）

| 想法 | 为什么不行 | 记录 |
|---|---|---|
| 用面板轮廓 IoU 标定相机 | 最好只有 0.174，整机取景 vs 放大局部，尺度对不上 | `docs/05` §6.2 |
| 用亮度直方图匹配色调 | 全局 mean/median 能对到 ±3%，但**看图更平**（v2 反例） | `docs/16` |
| 从 DLL 里反射"孔网格"（行/列/pitch） | 只找到 UI 资源串（`LiHaOnVx.dll` 偏移 1,904,260），无几何表 | `docs/05` §6.7 |
| **从像素反推面板相机**（三条都失败） | 见下一条 | 台面亮区**贴满整个裁剪区**（x 0..869 / y 0..439 全是它）→ 面板是放大视图、四角不在画面内，无法求解 |
| 从面板截图里读手臂位置 | 工作台面板**不画手臂**，只画耗材 | 第 12 轮裁剪图 |
| 从面板毫米标尺读尺度 | 字高约 3 px，3× 放大仍不可辨 | 第 12 轮 |
| 从审计/日志恢复运行时台面 | `RecoveryHistory` 空；Journal 只有启动日志；审计 CSV 无台面明细 | 第 16–18 轮 |
| 推导厂商那份的 `8/9/10` 机架索引 | 那是**运行当时**的台面绝对编号，那份台面状态已不存在 | `docs/18` |
| 用 `World.Initialize()` 起真实求值 | 需要主程序进程内的 DriverManager | `probe/FINDINGS_stage2.md` |
| 从整机模型 `Myrius1080.x3d` 读手臂安装位 | 它只有 30 KB、**静态外壳**：没有 `Inline`、不引用任何手臂模型，只有 1 个根 `Transform` |
| 从 `system.config` 读手臂停放位 | 有 `<ParkPosition>`，但它是 **Z**（与 `DiscardPosition`/`DetectTipsPosition` 同组），不是 X |
| 用厂商 `Worklist.Parser` 独立验 GWL | 桩能过构造，但 `Read` 内部直接调 Ninject `Get<T>`，`root` 为 null；塞裸 `StandardKernel` 直接崩 | `docs/23_vendor_parser_wall.md` |

## 二点五、相机不用再猜了（第 49 轮）

`.xscr`（软件自己的脚本，XML 明文）里直接存着工作台 3D 视图的相机：

```xml
<vPos>989.5, 303.25, 2745.482282836112</vPos>
<vLook>0,0,-1</vLook>  <vUp>0,1,0</vUp>
```

单位 mm，与我们的场景同一坐标系（x=989.5 正是台面宽 1979 的一半）。
71 个脚本各存各的相机（用户调过），所以没有全局默认值——但**任一脚本的视角都可精确复现**。

详细结构见 `docs/26_xscr_script.md`；工具 `tools/xscr_info.py`。

## 三、待外部输入（3 项，每项 1 分钟）

| 项 | 我需要 | 你能做的操作 | 之后我会 |
|---|---|---|---|
| **三臂 X 落位** | 一帧手臂停在某槽位上方的画面，或一句"MCA96 停在 `QC_MCA96 1000ul SBS` 上方" | 跑一条只有 `Get DiTis` 的 worklist 到仿真，截图 | 用 `--x0/--liha-x/--cga-x` 定标，其余两臂按同一龙门关系推 |
| **面板相机标定** | "点了哪个耗材、InfoPad 显示什么名字" | 在工作台面板点一下任意耗材 | 特征点拟合相机，顺带定案左右是否镜像 |
| **GWL 真进软件** | InfoPad 是否零错误 | `Load Worklist` → 取消 `Ignore GWL until Run` → 看 InfoPad | 关掉"结构一致但未验证"这条尾巴 |

## 三之二、整机确认图（第一道闸门的交付物）

```powershell
python tools\make_views.py            # 等轴 / 正视 / 俯视 / 侧视 四宫格 -> out/machine_sheet.png
```

默认取 `out/scene_nl.json`（台面 + 三臂，1975 节点 / 247,063 面）。
四个视角由 `render.py` 的 auto-fit 各自取景 —— **第三十八轮之前 `--dist` 是空转的**，
所以早期那些"特写"其实都是全景，这张图是相机修好之后重出的。

图里能看到：基座（1979×606.5×137）、两侧墙、真实摆位的耗材（载体/巢/孔板/枪头盒/清洗站）、三条手臂。

## 三点九、信息边界（第 57 轮）

`docs/27_information_boundary.md` 把"哪些数据在文件里 / 哪些只在运行时"列成了表。
一句话总结：

- **文件里有**：摆位、几何、轴层级、相机、脚本结构、移液默认参数、液体类别速度/延时/气隙、GWL 两套方言
- **文件里没有**：插入深度 `submergeDepth`（符号变量，71 个脚本 0 处定义）、MoveSpeed 的相位映射、
  面板 UI 缩放、三臂 X 安装位、机架编号、运行期解析结果、DI 组合根

所以"一模一样"的可达上限是：**几何/摆位/朝向/相机位置/参数全对齐；缩放、三臂 X、插入深度只能近似或等人工**。

## 四、从零重建（第 29 轮才做到）

```powershell
cd D:\RE\fluentai-ot
Remove-Item out -Recurse -Force; New-Item -ItemType Directory out | Out-Null
python tools\run_all.py        # -> 21/21 通过
```

断链三处及修复：

1. `wt_full.json` 是手工产物 → 现在按工作区 GUID `5508f783-…`（`1080_RGA_MCA96Gripper_FCA`）固定重建
   （`auto` 会挑 `RuntimeWorkspace`，不是演示台面）
2. GWL 基准样本放在 `out/` → 移到 `tests/fixtures/refs/`
3. `tools/ci.py` 早已坏死（等旧 `scene["timeline"]`、等已删 `meshes_bin/lod`）→ 改为转发 `run_all.py`

## 五、明确没做（不是遗漏）

| 项 | 原因 |
|---|---|
| 碰撞检测 | 软件自带的需要主程序运行 |
| 真实加减速曲线 | 只有关节位置，没有速度规划参数；现用 smoothstep |
| 贴图 | `.xtx` 解出的多是 UI 面板图，价值低 |
| 夹爪真父子挂载 | 现在是"耗材与夹爪同 u 平移"的等效做法，视觉一致但结构不同 |
| `server.py` 的 `/scene3d` 路由 | 取决于这个 HTTP 服务到底给谁用，不猜需求 |

## 六、关键数字（引用时请连同出处）

```
台面   1080 Base Unit 1979 × 606.5 × 137 mm 在原点；槽距 25.0 mm
摆位   446 节点，独立复算偏差 5.684e-14 mm
网格   317/317，4,562,806 面，20 件上游截断（已在 manifest 标注）
手臂   MCA96 51 part/146,043 面；LiHa 1476/10,346；CGA 352/1,728
场景   1975 节点 / 247,063 面
锚点   MCA96 HEAD = [-9.00, 85.26, -66.10]（7 part）
       LiHa 最低簇 = [20.70, 288.95, -69.30]（1476 part，未验证近似）
时序   DECK_W=1979.0 / DECK_D=606.5 / FPS=24
GWL    A/D 11 字段、C/W 2 字段；液体类别恒为 "Water Free Single"
```

## 七、复跑全部

```powershell
python tools\run_all.py            # 21 项总门禁
python tools\acceptance.py         # 验收清单：本机 14 项 + 待人工 3 项
```
