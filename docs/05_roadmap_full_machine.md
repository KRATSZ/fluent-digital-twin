# 整机 3D 复刻：数据源清单 + 路线图

> 目标（用户原话）：**自然语言描述移液实验 → 浏览器里看到和 FluentControl 里一模一样的 3D → 导出能进软件的 .gwl。**
>
> 本文只写「已经用数据验证过的事实」和「据此排的路线」。凡是推测都标了 `[待验证]`。

---

## 一、先把用户的「两个翻译」拆开

用户要的其实是两个独立编译器，中间用**同一份执行过程 IR** 解耦：

```
      ①  NL → 执行过程                     ②  执行过程 → 动画
 ┌───────────────────────────┐      ┌────────────────────────────────┐
 │ 自然语言                    │      │ IR → 轴坐标时间轴               │
 │   ↓ 解析/对话              │      │   ↓                              │
 │ IR (labware + steps)       │─────→│ 每帧 (X,Y,Z,S) + 事件            │
 │   ↓ 生成                  │      │   ↓ 与场景几何求值               │
 │ .gwl (软件原生格式)         │      │ 3D 场景（工作台+耗材+手臂）        │
 │   ↓ 校验                  │      │   ↓ 渲染                        │
 │ 软件 Run 通过               │      │ 浏览器 WebGL（视觉等同软件视图）    │
 └───────────────────────────┘      └────────────────────────────────┘
```

关键点：**②的输入必须是软件自己的语义，不能是「我们编的动画参数」**。所以 ② 的每一环都要有软件数据支撑：

| 环节 | 软件里对应物 | 我们用什么 |
|---|---|---|
| 执行过程 | Worklist(.gwl) / Script 命令 | IR → GWL（已验证被软件接受） |
| 轴运动 | 设备驱动 + ProfileGenerator | 轴行程来自 `system.config`；曲线 `[待验证]` |
| 台面 | Worktable（底层=装配树） | `.xwsp` + `.xcmp` + `.xsit`（本次已挖到坐标字段） |
| 耗材几何 | `Meshes\*.xmsh` → Mesh3D | 已解 196/317，正在补全 |
| 仪器/手臂几何 | `meta\*.x3d` | 已能解析层级与包围盒 |

**上一棒被否的根因**：只做了几何，没做装配 —— 台面是 `SLOT_W/SLOT_D` 编出来的规则网格（`core/scene.py` 里的 `slot_position()`），手臂是整体平移。几何真、摆位假 = 假。

---

## 二、软件 3D 的真实数据源（本轮实测）

### 2.1 工作台 = 一棵 DataContract 装配树（**这才是摆位来源**）

```
C:\ProgramData\Tecan\VisionX\DataBase\SystemSpecific\Worktable\
  Workspaces\*.xwsp   118 个   实例树（哪个底台、每个槽位放了什么）
  Components\*.xcmp   609 个   组件/载架模板（尺寸、网格、子槽位模板）
  Sites\*.xsit        547 个   站点模板（Dimension / Orientation / LocationGroupName）
  Connectors\*.xcon  10604 个  连接器（槽位之间的装配关系）
  Meshes\*.xmsh       317 个   网格本体（BinaryFormatter+Deflate 的 Mesh3D）
```

实测字段（例：`Components\11111111-...-0001.xcmp` = "1080 Base Unit"）：

| 字段 | 值 | 含义 |
|---|---|---|
| `Dimension` | `1979 × 606.5 × 137` | 毫米，**Z 是上**（渲染出来是一圈 1979×606 的底板框，见 `out/_t2.png`） |
| `Renderer` | `30048277_200_frame_prt` | 对应 `Meshes\0b4f4340-...xmsh`（3.4MB，已解） |
| `FunctionalGroup` | `Carrier.Base Unit` | 组件类别（`Carrier.Runner/Nest/Hotel/Grid Segment`、`Labware.Microplate/Tube/Trough`…） |
| `Arrangements/ArrangementTemplate` | 60 个 | 该组件上的**槽位**：`InternalID`(模板 GUID) + `PositionInParent(X,Y,Z)` + `SiteTemplateIdentifiers` + `SitesInX/Y/Z` + `SiteSpacingInX/Y/Z`（规则阵列靠它展开，例如 8×12 孔板） |
| 首例实测 | `PositionInParent = 34.5, 80, -4` | 毫米，相对父组件 |

实例树（`.xwsp`）：

```
PayloadData/WorktableWorkspace/RuntimeWorkspace/Worktables/<k>/Value/Frame/Arrangements/Arrangement
  ├ TemplateID            → 指向 xcmp 里某个 ArrangementTemplate.InternalID
  └ Sites/{index → {InternalID, BaseTemplateGuid(→xsit), ConnectorTemplateGuid,
                    Adjustment{orientation.Matrix(3×3) + origin(X,Y,Z)},
                    ConnectedComponent{ ... 递归同结构 ..., LabwareName }}}
```

→ **每一层都有自己的 `Adjustment`（相对父的位姿）**，累乘即得毫米级绝对坐标。这就是「真实摆位」。
（`connected` 空 = 空槽位；`Adjustment` 全 0/nil 时要回退到模板里的 `PositionInParent`。`depth of 树` 即载体→nest→labware。）

### 2.2 仪器本体与手臂 = X3D（米，轴层级命名）

```
meta\Instrument\Myrius1080.x3d      255 顶点整机壳  bbox 2.150 × 0.919 × 1.152 m（一层 Transform rotation="1 0 0 1.5708"）
meta\Mca96\Mca96.x3d                52 个 Shape（51 有几何，含 DEF/USE 复用），146,043 面；层级 X_AXIS > Y_AXIS > Z_AXIS > HEAD
meta\Mca384\Mca384Vx.x3d  meta\Liha\LiHaVx.x3d  meta\Cga\CgaVx.x3d  meta\Grippers\*（10 个夹具）
```

- 三轴 `translation` 全 0 = **静止姿态**，运动靠外部驱动
- 实测 MCA96 包围盒（展开 DEF/USE 后）：`x[−112.5,110.5] y[−66.1,747.0] z[−20,832.5] mm` → 模型里 **Y 是竖直**；换到世界 Z-up 必须用 **det=+1** 的旋转（`yup`），det=−1 的轴交换等于镜像
- 吸头锚点已由模型本体算出：`(15.00, -12.59, 2.45) mm`（`probe\FINDINGS_arm_axes.md`）

### 2.3 设备参数 = `system.config`（当前生效配置）

```
C:\ProgramData\Tecan\VisionX\InstrumentInformation\InstrumentConfiguration\system.config
（379,116 B，与 InstrumentConfigurations\1080_liqFCA_MCA_RGA.config 逐字节等长 → 当前就是这台）
```

已读到的硬参数（MCA 段）：`ArmWidth 223`、`ArmDisplacement 129.5`、`IsMCA384Head true`、
`NomRangeY 494.5`、`NomRangeZ 209.5`、`Mca384Tip0XOffset 51.75 / YOffset -33.75 / ZOffset 7`、
`Mca96Tip0XOffset 49.5 / -31.5 / 12.5`；CGA 段：`ArmWidth 130`、`NomRangeY 477`、`NomRangeZ 335`。
`InstrumentConfiguration`：`InstrumentXRange 1932`、`ChassisName myWT`。

### 2.4 缺口（诚实列出）

| 缺口 | 影响 | 打算怎么补 |
|---|---|---|
| **手臂在台面坐标系里的装配变换**（哪个矩阵把 `Mca96.x3d` 的模型坐标放到 X∈[0,1979],Y∈[0,606.5] 的台面上） | 手臂位置只能靠猜 → 一眼假 | ① 用软件自己的 3D 视图截图反测（底台面板已是 3D 渲染）；② 用 `NomRangeY/Z` + 台面尺寸做几何约束求解；③ 若仍不唯一，找二进制常量 |
| 121 个 xmsh 未解码 | 部分耗材没网格 | `mesh-lib` 正在补 |
| 加减速曲线 ProfileGenerator | 动画速度不像真机 | 先用梯形速度，标 `[待验证]` |
| `World.Initialize()` | 拿不到运行时求值 | 不做，改用静态装配树 + 自己的运动学 |

---

## 三、路线图

> 每个阶段都有**可验收的证据**，不通过不进下一阶段。

### P0 清场 ✅（本轮完成）
删掉被否的 `viewer/`、`assets/meshes_bin|meshes_lod`、`tools_export_arm*|tools_tip_anchor|tools_make_lod`，
归档旧截图 135 张。保留 `core/`、`tests/`、`probe/`、GWL 样本。

### P1 整机模型单独渲染（**当前阶段，等用户确认**）
- 交付：`tools/render.py`（numpy z-buffer 软件光栅器，输出 PNG）+ 整机截图
- 验收：用户看一眼说「这台就是我的机器」；背面/正面/俯视三视图包围盒与 `Dimension` 吻合
- 不做别的代码，等确认

### P2 真实摆位：台面 + 耗材
- `core/worktable.py` 解析 `.xwsp/.xcmp/.xsit` → `out/wt_tree.json`（绝对 4×4 + 网格 GUID）
- 验收：① 底台上每个耗材的 X/Y 与软件「Worktable」面板位置一致（截图对照）；② 孔板 A1 孔中心 = 载架 nest 坐标 + 孔位偏移，误差 < 0.5 mm；③ 空槽位不渲染

### P3 手臂装配 + 轴驱动
- 手臂 x3d 按 `X_AXIS/Y_AXIS/Z_AXIS/HEAD` 拆节点，装配变换定标
- 验收：静止姿态下手臂立柱不穿台面、导轨跨过整个台面宽度；单轴逐动（X/Y/Z）与软件手动移动一致

### P4 执行过程 → 时间轴
- IR → 每步的轴目标值（吸头/孔位坐标来自 P2；Z 深度来自液面模型）
- 验收：一条 4 步梯度稀释，关键帧与软件 Run 的截图逐帧对比（位置差 < 2 mm）

### P5 浏览器查看器
- three.js + 同一份 scene JSON + 同一套相机参数；`OrbitControls` 交互
- 验收：同一机位渲染图与 `render.py` 的 PNG 差异仅抗锯齿级别；用户能在浏览器里转

### P6 NL → IR → GWL 端到端 —— ✅ 第一版已通（2026-10-31 第五轮）
- 新增 `servers/fluent-mcp/core/nl.py`（句式解析 + 台面绑定 + 型号推断）与 `tools/nl2gwl.py`（CLI）
- 新增 `tools/test_nl.py` 回归：**8/8 全通**（解析 / 展开 / validate 无 error / .gwl 可重新解析）
- 顺手修 `core/labware.py::parse_well_list()`：矩形孔位 `A1:H12` 与 `A1-A12` 现在正确展开（原先被当成一个孔名）
- 边界：这一版是确定性句式解析，不是大模型；但"语言→IR"的接口已固定，接 LLM 时下游不用改
- 详见 `docs/09_nl2gwl.md`
- 验收：生成的 gwl 拖进软件 `Load Worklist` 零错误（现有验证手法：`Ignore GWL until Run` 取消勾选仍零错）

### P7 与软件逐帧对照
- 固定机位、固定帧号，软件截图 vs 我们渲染，并排比对
- 验收：用户判定「一模一样」

---

## 四、纪律（写在最前面，防止再翻车）

1. **任何坐标必须有出处**（哪个文件哪个字段）。没有出处就标 `[待验证]`，不填默认值糊过去。
2. **不编台面**：禁止 `slot_position()` 这类规则网格。摆位只来自 `wt_tree.json`。
3. **几何只用软件本体**：xmsh / x3d，不自己建模。
4. 每次改动都要能重跑：`python tools\render.py out\scene_*.json out\*.png`。
5. 阶段不通过不往下写代码 —— 上一棒就是「几何真 + 台面假」一次性堆完被否。


---

## 六、P1 之后的实测进展与下一步实验设计（2026-10-31 第二轮）

### 6.1 已完成的
- P1 整机几何第一版已出图并通过三方审查返工：见 `docs/06_step1_render.md`、`probe/REVIEW_SUMMARY.md`
- 摆位链：独立复算 446/446 节点偏差 5.7e-14 mm；并修掉"同 InternalID 多副本"导致 **37 个节点、最大 369.5 mm** 的错位（`probe/FIX_placement.md`）
- 几何库：xmsh 317/317、x3d 11 模块 / 341,176 面，与审查员独立解码 **误差 0**（`probe/FIX_mesh.md`）

### 6.2 相机标定：做了一次，结论是"不能用全局轮廓拟合"
工具：`tools/fit_panel_camera.py`（对软件 Worktable 面板做 IoU 轮廓匹配，遍历 azimuth×elevation×fov）
结果：**最好 IoU 仅 0.174（az=270 el=2 fov=34）**，且 az=270 与 az=90 几乎并列（0.174 vs 0.169）。
看 `out/fit/panel_vs_render.png` 就明白了：**面板是放大+平移过的局部视图**（能看清载体插槽），我们渲的是整台面。
→ 全局轮廓 IoU 不是合适的判据，**左右镜像问题因此仍未定案**。

正确的做法（留给 P5）：面板视图要么是固定机位 + 可平移缩放，要么是 software 自己的一套相机；
应改为**特征点**拟合（用载体插槽、绿/青高亮件、台面边界这些可辨认特征），而不是整图 IoU。

### 6.3 P3（手臂装配）需要的唯一外部输入
手臂 x3d 与台面坐标系之间只差一个**沿 X 的平移 X0**（轴向映射已定：模型 Y→世界 Z、模型 Z→世界 Y、det=+1）。
三个可选基准，按代价排序：
1. **一次软件仿真截图**：跑一条只有 `Get DiTis` 的 worklist，截一帧手臂在枪头盒上方的画面 → 用枪头盒已知坐标反解 X0（最直接，1 分钟）
2. **告诉我手臂静止时停在哪个槽位上方**（例如"停在 4 FCA DiTi Nest 上"）→ 我用该槽位 X 反解
3. 从 `Probe` 里已有的 `axis_anchor.json` + 吸头锚点 `(15.00,−12.59,2.45)` 做刚体求解（需要先确认静姿态是 park 还是 home）

### 6.4 P4（执行过程→动画）：✅ 第一版已通（2026-10-31 第四轮）
关键认识：**动画不需要 X0**。运动由「吸头锚点该到哪儿」唯一确定，X0 只决定静姿态，在差分里被消掉。
- 新增 `servers/fluent-mcp/core/stage.py`：IR + 真实摆位 → `out/timeline.json`（272 帧 / 16 事件）
- 新增 `web/viewer.html`（three.js）+ `tools/serve_web.py`：浏览器里拖时间轴逐帧看
- 实测：绑定 8/8、越界 0/272 帧、锚点从 HEAD 7 个 part 直接算得 `[-9.0, 85.26, -66.1]`
- 三个近似里**已消掉一个**（第七轮）：手臂改成两级运动（立柱只走 X/Y、吸头架只走 Z，
  第 84 帧实测 `立柱 ΔZ=0.0 / 吸头架 ΔZ=72.5`）；第八轮又消掉一个：**液面按体积算**（逐孔记账，吸头 z 随液面变，实测 250 µL/孔 → 液面 9.72 mm → z=15.72 mm）；
只剩"示例 IR 的耗材名是早期测试名"这一条（自然语言层已能绑真台面名）
- 详见 `docs/08_stage_timeline.md`

### 6.5 明确不做（已验证代价过高）
- `World.Initialize()`（需要主程序进程内 DriverManager）、`Visualizer.exe` 脱离 CID → 见 `probe/FINDINGS_stage2.md`
- 用全局轮廓 IoU 反解软件相机（本轮已证否）

### 6.5 端到端合流（2026-10-31 第六轮）
一条命令把两个需求串起来：`tools/nl2anim.py`
```
一句话 -> core/nl.py -> core/expand.py -> .gwl -> worklist.to_protocol(回读)
      -> core/stage.py -> timeline.json -> web/viewer.html
```
实测：`aspirate 8/8、dispense 8/8、drop 1`，tipmask=255（GWL 里取枪头是隐含的），
272 帧 / 16 事件 / 0 越界，浏览器第 84 帧状态栏显示 `#84 · aspirate QC_96 Well Flat E1`。
详见 `docs/10_nl2anim.md`。

顺手修：枪头盒选择把 `DiTi Nest` 当成了枪头盒（排除表修掉）；
"回读步数不一致"其实是判据错——GWL 逐孔记录 + 取枪头隐含在 tipmask 里。

### 6.6 端到端回归 + 真台面协议（2026-10-31 第九轮）
- 新协议 `protocols/deck_dilution_3step.json`：用真实例名 -> 绑定 4/4 exact
- 新回归 `tools/test_pipeline.py`：5/5，口径写死（解析/展开/validate/gwl 记录数/帧数/不外溢/液面有变化）
- 回归抓出真 bug：`Liquid._base()` 键优先级写反（先整件后逐孔）-> 打进目标孔的量永远读不到；
  修后同一协议读出 5.4 -> 3.6 -> 1.8 -> 7.2 mm 的完整液面链
- 顺带查清：孔板的 8x12/9mm 网格不在 `.xcmp` 里（组件层只有 1 个"整板孔位站点"），
  所以型号仍来自 `core/labware.py` 常量；下一步要去 `LiquidClasses` / `Templates_v0` / 程序集里找厂商标称值

### 6.7 型号判定（2026-10-31 第十轮）
- 判定链改成：`FunctionalGroup`（组件定义）→ 限定类别 → 与目录型号求外形残差 → 名字孔数消歧 → 残差>0.12 报 no-fit
- 新体检工具 `tools/check_types.py`：本台面 **20/43 贴合**；未贴合的 23 个里 15 个是试管（目录没有试管型号）、其余是清洗站/60ml 槽
- **抓到一个会让全盘孔位错的 bug**：`QC_96 Well Flat` 一度被判成 `384 Well`（外形完全一样，残差 0.017 更"贴合"），
  若没查，H12 的 Y 会偏 38 mm；现在用名字里的孔数消歧后稳定判成 96 孔
- 厂商标称孔网格的位置三个都查过：`.xcmp`（1/1/1）、`.xsit`（只是盖子站点）、`.xlqc`（无 Pitch/Rows）→
  **不在文件层**，需从程序集反射或由用户导出底台清单对照

### 6.8 GWL 格式一致性（2026-10-31 第十一轮）
- 新增 `tools/check_gwl_conformance.py`：以 5 份**早期经 GUI 验证过**的 GWL 为基准，逐字段比对
- 抓到真缺口：新生成的 `A/D` 记录**液体类别为空**（基准恒为 `Water Free Single`）→
  `core/worklist.py` 加 `DEFAULT_LIQUID_CLASS` 修掉，现在输出与基准逐字段一致
- 结果 **14/14 通过**，这条检查已并入 `tools/test_pipeline.py`
- 局限：只能证明"结构上一致"，不能替代真拖进软件跑一次（需 GUI 或你允许我起仿真）
- 另外：厂商标称孔网格在 DLL 里只找到 UI 资源串（`Tecan.Core.Instrument.Devices.LiHaOnVx.dll`
  UTF-16 偏移 1,904,260），没有几何表 —— 这条探索到此为止

### 6.9 一键复现 + X0 参数化（2026-10-31 第十二轮）
- 新增 `tools/run_all.py`：重建装配树/场景/轨迹 + 跑 7 组回归，**11/11 通过**，失败非 0 退出
- X0 变成 `--x0` 一个参数（写进 scene 的 `meta.arm_rest_x`，查看器空闲时用；有时间轴时逐帧位置绝对，X0 不参与）
- X0 仍不可推导：`system.config` 的 29 个 drive 无轴名；`Tipblock`/`Teach Tool` 只给类别不含坐标；
  归档截图的面板不画手臂；面板毫米标尺字高 3px 读不出 —— 四条路都留下了记录

### 6.10 三臂装配（2026-10-31 第十三轮）
- 修掉一个物理错误：8 通道协议以前由 MCA96（96 通道）执行，现在按通道数自动选臂（1/8->liha，96->mca96），
  吸头锚点也从被选中的那条臂自己的模型算
- 关键实测：三臂（MCA96/LiHa/CGA）的 Y（进深）与 Z（高度）范围几乎一致，只有 X 各自居中
  -> 它们导出在同一龙门坐标系里，装配只差一个 X 平移（未知量 6 -> 3）
- 3 个 X 做成参数 `--x0 / --liha-x / --cga-x`，默认 0/900/1500 并在日志与 scene.meta 里标注"占位"
- LiHa 模型没有 HEAD 命名层级（1476 part 全 X_AXIS），锚点退化为"最低顶点簇"，口径已注明
- 查看器改 24 并发加载：**1975 节点 / 247,063 面**可在 18s 内出图（out/multiarm.png）
- `run_all.py` 覆盖三臂，**13/13 通过**

### 6.11 色调一致性尝试（2026-10-31 第十四轮）
- 新工具 `tools/color_parity.py`：哨兵背景取精确物体掩码 + 16 档亮度直方图 + 总变差 TV
- 三个版本实测：v1 std 15.5 / TV 0.850 -> v2（提亮台面）mean 175.7 对上 ±3% 但"看着更平" / v3 折中 std 22.0
- **结论：全局直方图只能当粗筛**。软件面板是放大局部视图（26% 像素在深灰载体档），
  整机取景下这个比例天然不同 -> 真正的"一模一样"要先标定面板相机（特征点拟合），而不是调到指标好看
- 落地改动：环境光 0.32->0.14、主光提高、调色板按"载体深/孔板亮"重排、`render.py --bg` 纯色背景、
  浏览器端同参数
- 详见 `docs/16_color_parity.md`

### 6.12 验收清单（2026-11-01 第十五轮）
- 新 `tools/acceptance.py`：18 项拆成 PASS / FAIL / NEEDS-USER 三态，已并入 `run_all.py`
- 本机侧 **14/14 通过**（数据层 4、摆位 2、协议 2、动画 3、浏览器 3）
- 待人工 3 项：三臂 X 落位、面板相机标定、GWL 真进软件跑一次；每项都写了"你要做什么 + 我这边已就绪什么"
- 详见 `docs/17_acceptance.md`

### 6.13 发现两套 GWL 方言（2026-11-01 第十六轮）
- 在 `AuditTrail\Data` 找到**真实生产工作单** `SOP03_WHT_2026-03-26_16-16-09-660.gwl`（已存为测试夹具）
- 它用 **索引 + 孔名**（`A;8;;;A1;;20;;;;`、`W;`、尾行 384 位签名），
  我们用的是 **名字 + 孔序号 + 液体类别 + tipmask**（`A;名字;;类型;1;;100;Water Free Single;;255;`）
- 两套都能被软件读（早期 GUI 零错误），但机器自己写的是另一套 —— 名字方言靠"名字匹配"，
  正是 GUI 里 `'TOOLNAME:...' not found on the workspace` 的根因，索引方言从根上避开
- 落地：一致性检查支持双方言并按方言分组比基准（15/15）；新增 `tools/test_gwl_read.py` 读厂商样例（24 步/体积集合/孔名集合）
- 未做：**写**索引方言（缺"耗材->机架索引"的映射，厂商用 8/9/10 = 台面绝对编号，未验证）；
  签名行不生成
- 详见 `docs/18_gwl_dialects.md`

### 6.14 索引方言的写出口（2026-11-01 第十七轮）
- 新增 `tools/gwl_dialect.py`：我们的（名字+孔序号）-> 厂商的（索引+孔名），`--rack-map` 显式给编号
- 新增回归 `tools/test_gwl_dialect.py`：转换后**非空字段集合与厂商文件完全一致**（{0,1,4,6}），
  且转回去可解析、动作数不变；已并入 run_all
- 机架索引**推不出来就不猜**：厂商用的 8/9/10 是运行当时的台面绝对编号，那份台面状态已不存在
  （现在的 `Siat_Test_wht` 只剩 58 组件/4 耗材）
- `run_all` 现在 **16/16**

### 6.15 自然语言覆盖扩到 11 类（2026-11-01 第十八轮）
- 新增三类操作：**混匀**（`混匀 X 的 A1:H1 5 次，每次 100 µL`）、**搬板**（夹爪）、**洗针**（`洗针 3 次`）
- 关键取舍：这三类**写不进 `.gwl`**（工作单只表达吸/排/丢枪头，它们在软件里是 Script 命令）——
  所以照样解析成 IR、照样过校验，但写文件时**明确提示"不能写进 .gwl，已跳过"**，不假装成功
- 顺手补：`expand` 允许 mix/move/wash 透传；`validate` 对 wash 免"必须带耗材"、对 move 免"必须带孔位"；
  耗材绑定也补上了直接挂在 `labware` 键上的操作（混匀原先会报"台面上不存在该耗材"）
- 回归：`test_nl` **11/11**（8 pipetting + 3 非 pipetting），`run_all` **16/16**

### 6.16 混匀/洗针进动画 + 两个解析 bug（2026-11-01 第十九轮）
- `stage.build` 支持 `mix`（液面处 ±2mm 往复 `cycles` 次）与 `wash`（走到清洗位往复）；`move` 只记事件
- 修 bug1：**多句只解析第一句** -> 按 然后/接着/；/then 切段解析再合并（并带上 source，否则初始液量会丢）
- 修 bug2：**动画只从 .gwl 回读** -> mix 写不进 gwl 导致 0 帧；现在动画用完整 IR（`animation_source: "ir"`）
- 实测：`ops=2 steps=5 frames=93 events=5 越界=0`，Z 序列可见 5 个往复；液面 9.0 -> 5.4 -> 3.6 连贯
- `test_nl` **12/12**（新增"两句组合"），`run_all` **16/16**

### 6.17 搬板动画（2026-11-01 第二十轮）
- 场景节点加 `uid`（来自装配树），时间轴输出 `moves:[{uid,from,to,f0,f1}]`，查看器按帧线性插值耗材位移
- `Step` 新增 `target` 字段（move 的目标位置），`_passthrough` 带上
- 实测：`搬到` 一句 -> `moves=1 from[395.35,42.53,7.0] to[545.35,42.53,7.0] f0..11`，12 帧
- 回归 `test_pipeline` 加"搬板动画"用例（6/6），`run_all` 仍 16/16
- 第二十一轮：CGA 夹爪改为**与耗材同 u 同步平移**（HUD 显示 `ΔX=122.7 u=0.82`），
  第二十二轮补上：`GRIPPER_LEFT/RIGHT`（各 31 part）单独分组，按 u 张开 6mm / 夹紧，头部下探 −12mm；
  HUD 显示 `夹爪 夹紧 头 ΔZ=-12.0`。仍未画：真正的父子挂载、闭合速度曲线

### 6.18 自然语言模板库（2026-11-01 第二十三轮）
- 新增 `templates/nl_library.json`（7 条模板）+ `tools/nl_template.py`（list/show/run/lint）+ `tools/demo_templates.py`
- 模板 = 带占位符的中文句子；渲染后走同一条链（nl -> expand -> validate -> gwl）
- **lint 判据**：渲染成功 + 解析出预期操作 + 展开成功 + validate 无 error；**7/7 通过**，已并入 run_all
- 默认参数指向本机真实实例，开箱即可编译；换工作区用 `--deck`
- 详见 `docs/19_nl_templates.md`

### 6.19 展开策略修正：分列 + 锚点记录（2026-11-01 第二十四轮）
- `core/expand.py::split_by_channels()`：按通道数把 wells 分列（`A1:H12`+8 通道 -> 12 步，每步一列 8 孔）
- `core/worklist.py`：多通道一步**只写一条记录**（位置=该组首孔，tipmask=通道掩码），
  整板工作单 194 行 -> **26 行**（C+12A+12D+W），与厂商样例"一条记录一次动作"一致
- 修测试口径：`test_pipeline` 数"步"不再数"孔"；`test_nl` 的整板用例补上初始液量
  （validate 的 `insufficient_liquid` 抓得对，是模板缺参数不是校验错）
- `run_all` **17/17**、`test_nl` **12/12**、`test_pipeline` **6/6**

### 6.20 搬板后的语义与矩阵别名 bug（2026-11-01 第二十五轮）
- 搬板后更新 `pos` **和** `matrix` 的平移列（`local_to_world` 优先用矩阵，只改 pos 不生效）
- 修 `bind()` 浅引用矩阵导致"搬板位移污染全局实例表"（带/不带搬板两次构建互相干扰）
- 新回归：带 move 与不带 move 各构建一次，**吸液点之差应等于搬板位移**（PASS: 150.0 = 150.0）
- `run_all` 17/17、`test_pipeline` 7/7、验收清单本机侧 14/14

### 6.21 状态卫生 + 逐孔记账（2026-11-01 第二十六轮）
- 新回归 `tools/test_determinism.py`：同协议连跑两次一致 / 构建不改实例表 / 顺序无关 / 场景转换两次矩阵一致（4/4）
- 修 `Liquid.apply()`：多孔列表**逐孔记账**（以前只取第一孔，分列展开后 8 孔只记 1 孔）；
  整板转移后 源 96 孔=80.0 µL、目标 96 孔=20.0 µL（精确）
- `test_pipeline` 加"整板逐孔液量记账"用例（8/8），`run_all` 18/18

### 6.22 MCP 场景工具接回新管线（2026-11-01 第二十七轮）
- 发现：`mcp_server.py` / `server.py` / `demo.py` 仍用旧 `core/scene.py` 播放器，且素材路径指向**已删除**的
  `assets/meshes_bin`、`assets/meshes_lod` —— MCP 工具在真机上其实是坏的
- 新增 `tools/protocol2anim.py`：吃协议 JSON，走 `stage` + `scene_from_tree` 同一条验证链
- `mcp_server.tool_preview()` 改调它，返回 scene/timeline 路径与 viewer URL；实测 51 帧/3 事件/arm=liha
- 新回归 `tools/test_mcp_preview.py`（检查 `moves` 键区分新旧格式），`run_all` **19/19**
- 详见 `docs/20_mcp_pipeline.md`；`server.py` / `demo.py` 待同样切换

### 6.23 入口统一 + 旧动画退役（2026-11-01 第二十八轮）
- 新增 `core/pipeline.py`：`run(protocol, out_dir, tree, tag, **kw)` 是**唯一**的"协议->时间轴+场景"入口
- `server.py`（HTTP）与 `demo.py` 都改调它；失败时打印原因，不再静默产出空场景
- `core/scene.py` 标记**已退役**（保留仅为兼容导入），并改掉一句过期且有害的话：
  原文"当前是示意性的规则网格" -> 改为"已推翻，真实摆位来自 xwsp/xcmp/xsit/xcon"
- 回归 `test_mcp_preview.py` 增加 HTTP 服务段（server refresh 必须产出含 moves 的时间轴），`run_all` **19/19**
- 详见 `docs/21_entry_unification.md`

### 6.24 从零重建（2026-11-01 第二十九轮）
- 清空 `out/` 后发现**做不到复现**，三处断链：
  1. `wt_full.json` 是手工生成的——演示台面其实是指定工作区 `1080_RGA_MCA96Gripper_FCA`
     （GUID `5508f783-…`），而 `auto` 挑的是 `RuntimeWorkspace`；现在按 GUID 固定重建
  2. GWL 基准样本放在 `out/`（清空即丢）-> 移到 `tests/fixtures/refs/`（6 份）
  3. `tools/ci.py` 早已坏死（等旧的 `scene["timeline"]`、等已删的 `meshes_bin/lod`）-> 改为转发 `run_all`
- 结果：`Remove-Item out -Recurse; mkdir out; python tools\run_all.py` -> **21/21 通过**
- README 全面重写：删掉对已移除功能（viewer/、meshes_bin、LOD、`?lod=`）的 ✅ 描述，
  补上"从零重建"证明与诚实清单

### 6.25 状态快照（2026-11-01 第三十轮）
- 新增 `docs/22_status_snapshot.md`：一页看完「已闭环 17 条 / 已证否 8 条 / 待外部输入 3 项 / 明确没做 5 项」
- 每条闭环项都带**可复跑命令**，避免"文档说的"和"现在跑的"脱节
- 顺手纠正一处不严谨：GWL 一致性写"27/27"其实是**清空重建前的产物个数**，现在表述为
  "6 份基准 + 当前目标文件（重建后 14/14），总数随产物个数变化"

### 6.26 厂商解析器验 GWL：走到墙前（2026-11-01 第三十一轮）
- 新探针 `probe/ParserProbe4.cs`：用 `Reflection.Emit` 造接口万能桩（.NET 4.0 无 DispatchProxy）
- 推进三步：构造 `Worklist` ✅ -> 进入 `Read` ✅ -> 补程序集搜索路径后卡在
  `ArgumentNullException: root`（Ninject `Get<T>`）
- 结论：**墙在 `Read` 内部** —— 解析器本体依赖软件组合根；塞裸 `StandardKernel` 会直接崩（异常都无法打印）
- 因此"GWL 进软件"仍只有静态证据（与 6 份基准逐字段一致），运行级验证仍需 GUI
- 详见 `docs/23_vendor_parser_wall.md`

### 6.27 probe/ 索引（2026-11-01 第三十二轮）
- 新增 `probe/INDEX.md`：把 81 个文件分成「结论文档 / 复核脚本（活的）/ 一次性探针 / 同族脚本 / 数据文件」
- 关键标注：`FINDINGS_arm_axes.md` 里"台面是示意网格"的结论**已推翻**，文件头加了显式警告并指向复算命令
- 用脚本核对索引覆盖率（索引提到 vs 目录实有），把 `fixplacement_*`/`review_mesh_*`/`pdf_*` 等族补齐，**遗漏 0**
- 顺带删掉第 31 轮的三个一次性中间产物（`ParserProbe3.cs`、`Introspect2.*`、`Sig.*`）

### 6.28 浏览器端回归（2026-11-01 第三十三轮）
- `web/viewer.html` 加 `?selftest=1` 钩子：把 ok/nodes/tris/meshErrors/arms/armsSplit/fingers/frames/events/moves/box 写成隐藏 JSON
- 新 `tools/test_viewer.py`：本地服务 + `msedge --headless --dump-dom` + 正则取摘要 + 断言，**不需要 Selenium**
- 3 个场景（三臂+时间轴 / 纯台面 / 带 focus），实测全 PASS；故障注入（场景 URL 不存在）能正确判 FAIL
- 顺带确认：`armsSplit` 只有 mca96 与 cga —— LiHa 全在 X_AXIS 一层，无分层（与 docs/15 一致）
- 已并入 `run_all`（22/22，66s）

### 6.29 自然语言补两句（2026-11-01 第三十四轮）
- **重复 N 次**：`…，重复 3 次` -> 整段操作复制 N 份（`report['repeat']=3`，ops=3）
- **目标预置液**：`目标板每孔 50 µL` -> 写进 `meta.initial_volume_ul[目标]`；以前只认源板，
  做"往已有稀释剂的孔里加样"会误报液体不足
- 修一个真 bug：`expand` 里通道数可以大于孔位数（8 通道盖 1 孔 = 8 个通道吸同一孔），
  导致校验按 8 倍体积算而误报"液体不足"；现在 **通道数 clamp 到孔位数**
- `test_nl` **14/14**（新增两例），`run_all` **22/22**

### 6.30 一站式入口（2026-11-01 第三十五轮）
- 新增 `tools/one_shot.py`：一句话 -> IR + gwl（两套方言）+ 时间轴 + 场景 + 校验汇总，一条命令出全套产物
- 两条"不硬来"的规则：校验不过就停并打印错误清单；**没有 pipetting 记录就不生成 .gwl**（以前会写出只有注释行的废文件）
- 新回归 `tools/test_one_shot.py`（五个产物齐全 + 时间轴含 moves + 索引方言首行形状），`run_all` **23/23**
- 详见 `docs/25_one_shot.md`

### 6.31 动画几何正确性 + 取枪头下探（2026-11-01 第三十六轮）
- 新 `tools/check_animation.py`：逐事件核对吸头 x/y 是否落在耗材投影内、z 是否在耗材高度范围内
- **第一次跑就抓到真问题**：取/丢枪头只走到"盒顶+60mm"就记事件（`target_for` 已含 clearance，代码又加一次），
  等于悬在半空宣告"已取枪头"
- 修：取/丢枪头补"下探到盒顶-2mm → 停留 3 帧 → 抬起"，事件落在抓取高度
  （实测 z: 163.3→142→120.7→111.0 停留 →120.7→142→163.3）
- 三个用例全绿，已并入 `run_all`（**24/24**）

### 6.32 安全高度（safe-Z）与路径碰撞（2026-11-01 第三十七轮）
- 新 `tools/check_collisions.py`：帧间线段采样 + AABB 相交，测"吸头会不会穿过别的耗材"
- 第一次跑：**104 处穿越**（手臂贴着台面横飞，穿过枪头盒与两块孔板）
- 修：`stage.build` 新增 `travel()` —— 抬到 SAFE_Z（最高耗材顶+20mm）-> 平移 -> 下降；
  吸/排、取/丢枪头、洗针、混匀四处全部改用它
- 结果：穿越 104 -> **0**（整板协议 710 帧 / 26 事件同样 0）；代价是帧数增加（76->116，450->710）
- 帧上新增 `own` 字段（属于哪一步/哪个耗材），让检查器不误报"离开源孔/进入目标孔"
- `run_all` **25/25**

### 6.33 关键帧对照图 + 相机 bug（2026-11-01 第三十八轮）
- 新 `tools/make_strip.py`：把关键帧渲成一张对照图，**每帧对准吸头当前位置**，标注帧号与事件
- 修 `render.py` 相机 bug：没给 `--eye` 时**强制自动取景**，`--target/--dist` 被静默忽略
  —— 前几轮所有"特写"其实都是全景；现在 --eye / --dist+target / 自动取景 三级决策
- `test_render` 四条自检仍全绿，`run_all` 25/25

### 6.34 参数空转体检 + 看不动的假象（2026-11-01 第三十九轮）
- 新 `tools/test_render_params.py`：渲染器 10 个参数逐个"改值渲两次比像素"，**全部生效**（`--dist` 的空转已在第 38 轮修掉）
- 查看器侧加了"换帧必须让画面变化"的断言：实测帧 0 与帧 70 相差 **3775 像素** -> 时间轴确实驱动了手臂
- 走过的弯路：先用 JS 读 `armGroups.get(k).root.position` 断言，读到 `[900,0,0]` 恒定 ——
  渲染循环每帧会重设位置，读到的是中间态；**改用像素判据**并在 viewer 里留了注释，禁止再用坐标断言
- `test_viewer` 也修了两处：断言写在了 `finally: srv.terminate()` 之后（服务器已关）、无头 Edge 超时与白屏混杂
- `run_all` 25/25

### 6.35 整机四视图（2026-11-01 第四十轮）
- 新 `tools/make_views.py`：等轴/正视/俯视/侧视四宫格，默认取带三臂的场景（1975 节点 / 247,063 面）
- 这就是指令里"第一步：解析并单独渲染整机模型，截图确认"的交付物；早期那几张是 **`--dist` 空转**时期拍的
- 修两处：默认场景曾取 `scene_deck.json`（不含手臂）；PIL 默认字体无中文字形 -> 标签改 ASCII
- 已并入 `run_all`（**26/26**）

### 6.36 又关掉两条 X0 的可能路径（2026-11-01 第四十一轮）
- `meta\Instrument\Myrius1080.x3d`：30 KB 的**静态外壳**，无 `Inline`、不引用 Mca96/LiHa/Cga，只有 1 个根 Transform
  -> 不含手臂安装信息
- `system.config`（379 KB）：有 `<ParkPosition>`，但与 `DiscardPosition`/`DetectTipsPosition` 同组，是 **Z** 不是 X
- 因此三臂 X 落位仍只能靠外部基准；`make_views.py` 现在把三个占位值**印在图上**：
  `arm X (PLACEHOLDER, not calibrated): cga=1500 liha=900 mca96=0 -> set with --x0/--liha-x/--cga-x`
- `run_all` 26/26

### 6.37 收尾：清理与文档索引（2026-11-01 第四十二轮）
- 新 `tools/clean_out.py`：out/ 分三类（核心产物 / 交付图 / 临时件），`--apply` 清掉 **67 个**中间产物，
  清完 `run_all` 仍 26/26（说明没有一个测试依赖"历史遗留文件"）
- 新 `docs/INDEX.md`：26 篇文档按"现状/逆向/语言/动画/GWL/工程"六类排，每篇带状态标记
  （🟢 有效 / 🟡 部分过期 / 🔴 已作废），并用脚本核对"每篇都被索引覆盖、索引里没有幽灵条目"
- 标 🔴 的一例：`04_lod_and_size_budget.md` —— LOD 网格已按用户要求删除，这篇文章只作历史

### 6.38 枪头取放的两个真 bug（2026-11-01 第四十三轮）
- **按列换枪头**：`change_tips` 的取/丢原先在按列循环外，整板 12 列只取 1 次枪头（8 根枪头连吸 12 列）；
  现在每列单独取/丢（整板 12 取 12 丢，不换枪头则 1 取 1 丢）
- **否定式误判**：`不换枪头` 里含"换枪头"，先匹配 TIPS_RE 导致 change_tips=True；改为先判 NO_TIPS_RE
- **容量检查**：`TipState.get` 新增 capacity 参数，超量直接报错（两整板要 192 根，96 位盒报"枪头不够"）
- 新回归"枪头取放策略"（换头 12/12、不换 1/1、超量报错），`run_all` 26/26

### 6.39 非法孔位被静默替换成 A1（2026-11-01 第四十四轮）
- 现象：`…到 X 的 I1`（96 板无 I 行）被**静默变成 A1** —— 给出"看着正常但错"的工作单
- 根因：孔位正则只认 `A-H`；且单孔没有匹配分支，wells 留空后在 `wells or 'A1'` 处回落
- 修：正则放宽到 `A-Z` + 新增单孔分支；越界交给 `validate.well_not_exist` 明确报错
- `test_nl` 新增"非法孔位"用例（新增 `expect_invalid` 规则：名字以"非法"开头就期望校验失败）
- `test_nl` 15/15，`run_all` 26/26

### 6.40 默认假设显式化（2026-11-01 第四十五轮）
- 未指定孔位 / 通道数时，仍给可执行结果，但把假设写进 `report['notes']`，`one_shot` 会打印"提示:"行
  （以前 `wells or 'A1'`、`chan = 8` 完全静默，用户拿到工作单却不知道按什么假设生成）
- 与第 44 轮同一条思路：**静默假设 = 看着正常的错答案**
- `test_nl` 15/15，`run_all` 26/26

### 6.41 机架编号候选表（2026-11-01 第四十六轮）
- 查证：工作台目录只有 `Components/Connectors/Sites/Workspaces`，**没有 Rack 定义** -> 索引是运行时枚举
- 新 `tools/rack_map.py`：按"文档顺序"与"按 X 排序"两种口径列出候选编号（43 个耗材级实例），
  可选 `--write` 输出 `out/rack_map.json`
- 位置取自节点 `matrix` 的平移列（树里没有 `pos` 字段，第一版全取成 0.0 才发现）
- 文档写清：两列都是**候选**，校准只有"面板点一下看编号"或"对比软件自产 gwl"两条路
- `run_all` 26/26

### 6.42 面板相机第四条路也关了 + 仿真软件试启动（2026-11-01 第四十七轮）
- 相机：想用"检测台面四角 + 反解相机"绕开人工标定；实测面板里最大亮区
  `x[0..869] y[0..439]`（**贴满整个裁剪区**）→ 面板是放大视图，四角根本不在画面内 -> 无法求解
  （这是第 5 轮 IoU、第 16 轮直方图之后的第三条独立证据，都是"面板取景未知"）
- 仿真：用开始菜单的 `FluentControl - Simulation.lnk` 成功启动（进程 `SystemSW`，20 秒出现启动窗），
  但主界面停在**"recover 未保存方法"**的模态提示上——涉及用户数据，我不替你选，已终止进程；
  Workspaces 目录最近写入仍是 10-31，**没有任何文件被改动**
- 结论：GUI 路线可行（能起），但下一步需要一个授权动作：由你 dismiss 那个恢复提示，
  或明确告诉我"可以丢弃/恢复"

### 6.43 GUI 尝试的副作用与规矩（2026-11-01 第四十八轮）
- 核对第 47 轮启动软件的影响：`Workspaces\*.xwsp` **未变**（仍 10-31 14:30），
  但 `DataBase\SystemSpecific\Configuration\*` 被写入 3 个文件（11-01 03:05）——会话/配置标记
- 因在恢复提示期间终止进程，软件可能每次启动都再问"是否恢复" -> 已在 `docs/17` 立规矩：
  **无授权不启动 FluentControl**
- 结论不变：需要 GUI 的三样（InfoPad 编号 / 手臂画面 / GWL 导入）等人工操作或明确授权

### 6.44 `.xscr` 脚本格式：相机/语句/工作区引用（2026-11-01 第四十九轮）
- **重大发现**：`DataBase\**\*.xscr` 是软件脚本（Method），**XML 明文**（`sd:VxData` v4），不是二进制
- 里面直接存 **工作台 3D 相机**（`vPos 989.5,303.25,2745.48 / vLook 0,0,-1 / vUp 0,1,0`，mm，与我们同一坐标系）
  —— 前面三轮"从像素反推相机"的失败有了根治办法：**相机是存下来的，不是猜的**
- 71 个脚本各存不同相机（用户调过）-> 无全局默认值；参考截图那个脚本的相机已复现渲染
- 参考截图里 `GWL file uses Well Index Numbers` **已勾选** -> 印证我们默认输出孔序号是对的；
  同时 `If Labware not found = Skip entries without warning` 说明**名字写错会被静默跳过**
- `LoadWorklistStatementDataV4` 参数完整（SelectedTips 0..7 / WashParameters / GetDiTiParameters AirgapSpeed 70）
  -> **生成 `.xscr` 可行**，是"一句话到能真正跑"的最后一段
- 新工具 `tools/xscr_info.py`（列出 71 个脚本的工作区/液体类别/gwl/相机/语句）；
  参考脚本存为夹具 `tests/fixtures/refs/vendor_script_loadworklist.xscr`
- 详见 `docs/26_xscr_script.md`

### 6.45 生成 `.xscr` 脚本（2026-11-01 第五十轮）
- 新 `tools/make_xscr.py`：基于厂商参考脚本**最小替换**（脚本名 / 工作区 GUID+名字 / 引用 .gwl），
  其余字段原样保留；`--list-workspaces` 可列出可绑工作区
- `one_shot.py --xscr` 一条命令同时出 gwl + xscr + 动画
- 新回归 `tools/test_xscr.py`：XML 可解析 + **元素序列与厂商脚本完全一致（134 个元素）** +
  替换项生效 + LoadWorklist 语句/SelectedTips/相机块保留
- 意义：产物从"工作单"升级到"**软件里能打开的脚本**"（自带工作区绑定与加载参数）
- `run_all` **27/27**

### 6.46 脚本风格与"缺耗材"策略（2026-11-01 第五十一轮）
- 统计 71 个脚本的 3519 条语句对象：只有两种风格 —— **加载工作单** 与 **直接设备命令**（Mca384/Liha 命令、
  AddLabware/SetLocation/Loop/SetVariable）；**没有独立的 Execute 语句** -> `LoadWorklist` 执行时既加载也运行，
  故"单语句脚本"就是可运行形态
- 发现 `HandleMissingLabwareOptionEnum` 有两个取值：`SkipWithoutWarning`(21) / `StopWithError`(4)
  -> 我们生成时**默认 StopWithError**（名字对不上就报错，别静默跳过），`--missing-labware skip` 可退回
- `test_xscr` 增加该断言，`run_all` **27/27**

### 6.47 软件相机接入渲染 + 朝向确认（2026-11-01 第五十二轮）
- `make_views.py --xscr-camera <xscr>`：额外渲一格"软件相机"视角（读 vPos/vLook/vUp，`--no-fit` 直接摆相机）
- 与面板截图并排比对：两者都是**载体在左/中、右侧空区** -> **X 向右、不镜像**（定性关闭早期遗留疑问）
- 面板仍比我们的图更放大，说明 UI 缩放没存进文件（脚本只有相机位置，没有缩放），所以只能定性
- `run_all` 27/27

### 6.48 浏览器默认用软件视角（2026-11-01 第五十三轮）
- 新 `tools/scene_camera.py`：把 `.xscr` 的 vPos/vLook/vUp 写进场景 `meta.camera`（`--clear` 可去掉）
- `web/viewer.html`：有 `meta.camera` 就直接摆相机（position/up/target），否则回退自动取景
- `one_shot.py --xscr` 串成一条龙：gwl -> xscr -> 动画 -> **套用脚本相机**
- 实测 `out/viewer_swcam.png`：俯视台面、载体居中，与软件机位一致
- `run_all` 27/27

### 6.49 软件自己的移液默认参数（2026-11-01 第五十四轮）
- 统计 71 个脚本：`AirgapSpeed=70`(58)、`AirgapVolume=10 µL`(58)、`BlowoutAirgap=0`(73)、
  `CleanerVolume=4`(27)、`LiquidClassSelectionMode=SingleByName`(63)
- **脚本里没有吸液速度参数** —— 速度属于液体类别（`Water Free Single` 等），印证我们 .gwl 不写速度是对的
- `test_xscr` 增加"厂商默认参数原样保留"的断言（只断言模板里存在的；缺的标 SKIP，不假装通过）
- `run_all` 27/27

### 6.50 速度藏在液体类别里（2026-11-01 第五十五轮）
- `.xlqc` 共 **59 个液体类别**，按器件子类（Fca/Mca96/Mca384/AirFca）各存一套参数
- `Water Free Single`：Fca `MoveSpeed=450/60/retractSpeed`、`SearchSpeed=60`；
  Mca384 `MoveSpeed=10/150/retractSpeed`、`Delay=200`；吸液速度是**按体积的公式**
- 还有 `AspirationDelay=200ms`、前后气隙 5–15 µL / 0–1.5 µL
- 新工具 `tools/liquidclass_info.py`（按器件分组提取，`--json` 导出 `out/liquidclasses.json`）
- 结论：**.gwl 不写速度是对的**（速度属于液体类别）；动画的"多久走完"本应由这些速度决定
- `run_all` 27/27

### 6.51 真实速度接时间轴：可选、且标清未验证（2026-11-01 第五十六轮）
- `stage.build` 新增 `speeds` 参数与 `frames_for()`：帧数 = 距离/速度×24fps（2..60 帧夹取）
- **默认仍用固定帧数**：直接套 10 mm/s 升降 500mm 会算出 1200 帧/段（截到 60），整段 116→527 帧，不合理
- `protocol2anim.py --speed-profile` 可启用（横移 450 / 垂直 150 / 接近 60 mm/s），
  其中 150 是"取中间值"的假设，**文档标注未验证**；启用后 116 → 316 帧
- 两种模式下 `check_animation`（1392 帧 / 48 事件）与 `check_collisions`（穿越 0）都通过
- `run_all` 27/27

### 6.52 IR 形状不兼容导致"0 步 0 帧"（2026-11-01 第五十六轮续）
- `one_shot` 写的 `ir_<tag>.json` 是 `{protocol, report}`，`protocol2anim` 只吃裸协议
  -> 直接喂会得到 **0 步 / 0 帧且不报错**
- 修：`protocol2anim` 兼容两种形状，且**步骤为 0 时明确报错**
- `test_one_shot` 增加互操作断言（`ir -> protocol2anim 复用: steps=4`）
- `run_all` 27/27

### 6.53 信息边界整理（2026-11-01 第五十七轮）
- 查 `submergeDepth`：`.xlqc` 里只是符号变量，**71 个脚本 0 处定义** -> 插入深度运行时才定，文件层无解
- 新增 `docs/27_information_boundary.md`：把"哪些数据在文件里 / 哪些只在运行时"穷举成表
- 结论写清"一模一样"的可达上限，并列出 5 个已修的"看着正常但没干活"的 bug 作为"必须留断言"的理由
- `run_all` 27/27

### 6.54 吸/排时长按液体类别公式算（2026-11-01 第五十八轮）
- 从 `.xlqc` 取到按器件的吸液速度公式：Fca `round(145/(1+24.533·e^(-0.04v))+5,2)`（100µL→105.05 µL/s）、
  Mca96 `118/(1+58.4·e^(-0.0678v))+2`（→112.66）
- `stage.pipette_frames()`：帧数 = 体积/速度×24 + `AspirationDelay 200ms`；**默认启用**
  （以前恒定停 3 帧，比真实快约 7 倍）
- 实测：单列 116→166 帧、稀释 108→278、整板 1392→2112；`check_animation`/`check_collisions` 仍全 PASS
- **这是第一个"由文件数据直接决定动画节奏"的地方**
- `run_all` 27/27

### 6.55 取/丢枪头下探用真实速度（2026-11-01 第五十九轮）
- `system.config` 的 `LihaChannelConfiguration/ConstantTorque`：`SpeedGetDiTis=125`、`SpeedDropDiTis=250` mm/s
- 接进 `stage.build` 的取/丢分支：下探帧数 = 距离/速度×24（实测每帧约 7mm ≈ 125mm/s）
- 试着把 20 个 `MaxSpeed`(90/156/180/200) 映射到轴：**块里没有轴名标识**，映射失败 -> 横移速度仍用常数
- 单列协议 166→186 帧；`run_all` 27/27

### 6.56 横移速度：文件层确认没有（2026-11-01 第六十轮）
- 查 `MaxSpeed`(20 个) 的结构：全在 `<ReducedMovementData>`（降速/安全模式：MaxSpeed 200、Accel 300、ForceFactor 0.2）
- `SpeedRange` 95 条只有上下限（0.1–1000、0.1–780），是**允许范围**不是实际速度
- 结论：**"某轴用多少 mm/s"在文件里没有** -> 横移/升降仍用常数
- 给 `--speed-profile` 加了显式取值（`travel=300,vertical=120`），将来若从真机/仿真量到实际速度可直接填
- `run_all` 27/27

### 6.57 config 结构修正 + X0 第七次否证（2026-11-01 第六十一轮）
- **修正错误结论**：轴名其实在 `system.config` 的 `<FunctionConfiguration><FunctionName>` 里
  （X/Y/Z/Z1/Z2/R/S/G/P/DRIVE/VALVE/BRAKE…，59 个），第 12 轮说"drive 无轴名"是没往下钻
- 模块归属靠 `Configuration/@IdSuffix`：`MCA:1` / `LIHA:1` / `CGA:1` / `INSTRUMENT`
- 但**三臂安装 X 仍然找不到**：MCA 的 27 个 Position 全是机头机构（`ParkPosition` 是 Z、
  `Mca384Tip0XOffset=51.75` 是通道间距）；`INSTRUMENT.XDisplacement=0`；整机 x3d 是静态外壳
- 新工具 `tools/instrument_config.py`（按模块列出字段，`--grep` 过滤）
- `run_all` 27/27

### 6.58 模块→设备→轴 全映射，X0 第八次否证（2026-11-01 第六十二轮）
- 找到映射机制：外层 `Configuration@IdSuffix=MODULE:N/FUNCTION:m`，内层 `<IdSuffix>` 是设备标识
  （`LIHA:1/CONFIGURATION:X`、`MCA:1,384/DRIVE:X` 等），共 82 条
- 定位到 `LIHA:1/DRIVE:X` 与 `MCA:1,384/DRIVE:X`，逐字段看完（196 个叶子）：
  **全是电机/编码器级参数**（Speed 1.8、Accel 3.8、EncoderOffset 0、PolePairs 50），**无 mm 级轴原点**
- 结论：三臂安装 X 在文件层确实不存在（8 条路），不是"没找到"
- `instrument_config.py` 增加 `--map / --device`，`run_all` 27/27

### 6.59 驱动配置与命名位置（2026-11-01 第六十三轮）
- 新发现 `DataBase\SystemSpecific\DriverConfiguration\*.xdrv`：`RGA 1` 夹爪参数（GripDetection/Force 20/Speed 100）、`SampleTracking`
- 其中的 `RegripStation=Regrip_Pos` 是**名字**，不带坐标；全 ProgramData 搜索 `Regrip` 只命中 DLL 与这个 xdrv
  -> 命名位置是代码常量，运行时对工作台解析，不是数据表
- `InstrumentConfigurations\` 有 6 个机型配置（1080/480 × liqFCA/airFCA × MCA_RGA/FluentID），
  当前 `system.config` 与 `1080_liqFCA_MCA_RGA.config` 同尺寸（379116）-> 就是这台
- `run_all` 27/27

### 6.60 工具链 CLI 冒烟（2026-11-01 第六十四轮）
- 前 63 轮出现过多次"只影响用起来那一层"的事故：参数名拼错（`a.linha_x`）、步骤顺序错（相机写在场景生成前）、
  默认取了错场景（`scene_deck` 不含手臂）
- 新 `tools/test_tool_clis.py`：19 个命令入口 + 1 个写路径（临时目录）逐个跑，**20/20 通过**
- 写路径一律指向临时目录，不碰真实产物；缺产物时 SKIP 而不是假装通过
- 已并入 `run_all`（**28/28**，该项 2.3s）
- 顺带确认 `Reference_Point` 只在 DLL 里（代码常量），文件层无此数据

### 6.61 工作区必须跟台面走（2026-11-01 第六十五轮 · 真 bug）
- 第 50 轮生成的 `.xscr` 绑的是参考脚本里的 `20260129_GUVwxl-Copy 1`，
  而工作单引用的是 `1080_RGA_MCA96Gripper_FCA` 台面的耗材 -> 运行时会**整段被跳过**或报错
- 修：`make_xscr.py` 默认从 `--deck`（默认 out/wt_full.json）的 meta 推导工作区名与 GUID；
  `one_shot --xscr` 把台面传进去
- `test_xscr` 新增断言：脚本的工作区 GUID/名字必须等于装配树记的
- `run_all` 28/28

### 6.62 三件产物一致性检查（2026-11-01 第六十六轮）
- 新 `tools/check_artifacts.py`：gwl 耗材 ⊆ 台面；脚本工作区 GUID == 台面；脚本引用 == 给定 gwl
- **故障注入验证过**：把脚本 GUID 改成别的台面 -> 第 2 项 FAIL（脚本=4094aecb 台面=5508f783）
- `one_shot --xscr` 末尾打印 `一致性: 通过`；`test_tool_clis` 纳入 `check_artifacts --auto`
- `run_all` 28/28

### 6.63 IR ↔ GWL 语义往返（2026-11-01 第六十七轮）
- `check_artifacts.py` 增加第 4 项：`--ir` 给协议后，逐步骤比对 A/D 记录的**顺序与体积**
- 故障注入：删一条 -> `步骤 2 条 vs 记录 1 条`；改体积 -> `aspirate 体积 999 vs 100.0`
- `one_shot` 把 IR 路径传进去，输出末尾多一行 `一致性: 通过`
- `run_all` 28/28

### 6.64 多段长句：`最后` 是分隔符 + 多动作提示（2026-11-01 第六十八轮）
- 一句真实实验（转移→混匀→稀释→搬板）走全链，发现**梯度稀释被吃掉**：切分标记无"最后"
- 修：切分加 `最后/最终`；并在一句命中多个动作模式时提示只解析了哪个
- `test_nl` 新增"四段长句"（16 例）；整链 10 步 / gwl 4 条 / 一致性通过 / 动画 435 帧
- `run_all` 28/28

### 6.65 "理解结果"表：区分原话与默认（2026-11-01 第六十九轮）
- `one_shot` 新增理解结果表：源/目标/体积/孔位/通道/换枪头，用 `←默认` 标出猜测项，缺项显示 `—（缺！）`
- 布尔显示成 `是/否`；缺体积时明确停在"校验不通过"，不产出半成品
- 三种说法实测：明确句子全非默认；含糊句子暴露"体积缺失"
- `run_all` 28/28

### 6.66 歧义与错误输入（2026-11-01 第七十轮）
- 六种说法实测：歧义/超容/单位错/不存在的板 -> 都正确拒绝或报错
- **负体积被静默改成正数**（`[\d.]+` 吃掉负号）-> 已修：显式拒绝并说明
- **同板同孔转移无提示** -> 已加 `same_well_transfer` 警告
- `test_nl` 17 例（新增负体积），`run_all` 28/28

### 6.67 拒绝时给可用信息（2026-11-01 第七十一轮）
- 口语化输入：`帮我从这块板吸一点到那块板`（无名字）-> 拒绝；`把 X 里面的东西弄到 Y` -> 仍能解析
- "没认出操作类型"补全为 **6 类**（原来只写 3 类）并附一个例句
- "没认出源和目标"附**台面可用耗材列表**（只列 `Labware.*`，不列侧墙/推车）
- 中途改坏过 `nl.py` 缩进（SyntaxError），`run_all` 立刻 17/28 -> 修好后 28/28
- `run_all` 28/28

### 6.68 混用通道数：通道钳制提示 + 多枪头盒尝试后回退（2026-11-01 第七十二轮）
- 发现 `96 通道` 请求被**静默钳制成 8**（因孔位只有 8 个）-> 已加提示 `通道数 96 超过孔位数 8，按 8 通道执行`
- 混用 8+96 通道协议会因"一个盒子不够"报错（真机同样拿不出来）：尝试自动换同型盒，
  中间连续踩了三坑（缩进破坏、`slot=0` 越界、`ltype` 用了功能组名而非目录类型）-> **整体回退**
- 保留 `_get_tips()` 重试框架（单盒等价原逻辑），多枪头盒支持记为待做
- `run_all` 28/28

### 6.69 规模与性能实测（2026-11-01 第七十三轮）
- 大时间轴：整板协议 2352 帧 / 48 事件，浏览器 4.3s 加载完、meshErrors=0 -> 规模不是问题
- 用户路径耗时：单列 1.9s、整板 1.6s（含 gwl + xscr + 时间轴 + 场景 + 相机 + 一致性检查）
- 2352 帧 @24fps ≈ 98 秒，与 96 孔每孔约 1 秒吻合（吸排时长由液体类别公式决定）
- `run_all` 28/28

### 6.70 交接报告（2026-11-01 第七十四轮）
- 新增 `docs/HANDOFF.md`：一页看完 74 轮结论 —— 怎么用（3 条命令）/ 三段链路 / 数据来源 /
  能对齐与不能对齐 / 已知限制（含回退项）/ 28 项门禁 / 待人工三件事 / 关键数字 /
  **8 类"不报错的错误"清单**
- 报告里每个数字都当场复核过：test_nl 17/17、test_pipeline 9/9、模板 7/7、xscr PASS、CLI 21/21、验收 14/14
- README 与 `docs/INDEX.md` 都把它放在最前面
- `run_all` 28/28

### 6.71 死代码清理（2026-11-01 第七十五轮）
- 第 72 轮回退多枪头盒后留下的 `_pick_tip_box` 已删；另用 AST 粗筛出 9 个"只有定义、没有引用"的顶层函数，
  逐个核对后删除（共约 123 行）：
  `formats.load_protocol`、`meshbin.read_bin` / `decimate_grid`、`scriptxml.tip_indexes_of`、
  `stage.well_world`、`worktable.mat_identity` / `overlap_report`、`nl2anim.lab_wells`、`render.draw_triangles`
- 验证**产物不变**：清理后重跑同一句话，`afterclean.gwl` 与清理前的 `perf.gwl` **逐字节一致**；
  `.xscr` 只有脚本名与 gwl 路径两行不同（tag 不同所致，非回归）
- 备份在 `out/_codebackup/`；`run_all` 28/28

### 6.72 审计日志的三条硬证据（2026-11-01 第七十六轮）
- `AuditTrail\*.csv` 是真实运行记录，挖到三条：
  1. **`SOP03_WHT.gwl` 被 `LoadWorklist` 真的加载过**（2026-03-26）—— 正是我们当基准的索引方言文件，
     从"结构一致"升级为"该文件被软件实际执行过"
  2. 存在 **`Convert CSV to GWL`** 语句（71 个脚本里没见过）：工作单可由方法运行时从 CSV 生成
  3. 坏文件的完整报错落盘：`Parsing failed in line 2: Invalid syntax for 'A' GWL statement: Invalid well position 'A1'`
- 日志里**没有坐标**（`Journaling` 是方法/撤销日志，`DumpFiles`/`PathFinderDumps`/`Output` 空）
  -> 日志不是找三臂 X 的第九条路；但 `TipsToUpdate`+`CarrierID` 印证了我们的 `TipState` 模型
- `run_all` 28/28

### 6.73 CSV↔GWL 配对：索引编号含义定死（2026-11-01 第七十七轮）
- 审计归档 `AuditTrail\Data\` 存着 `Convert CSV to GWL` 的**输入与输出一对**
  （`SOP03_WHT_…-453.csv` / `…-660.gwl`，后者正是软件 LoadWorklist 加载过的那份）
- 配对比对得出：**索引方言里的数字 = 方法的 labware id = 台面耗材次序**，
  不是"神秘机架索引" -> **"面板耗材编号"这条待办不必再问人**
- 我们的索引输出 `A;8;;;A1;;100;;;;` 与生产文件 `A;8;;;A1;;20;;;;` 字段数/列位完全相同（11 段）
- 厂商在每次 D 后插 `W;`（每次洗），我们默认不插：**用法差异，非格式差异**
- 归档件已作为夹具 `tests/fixtures/refs/vendor_SOP03_loaded.gwl`，`test_gwl_read` 增加 4 项断言
- `run_all` 28/28

### 6.74 CSV 输入路径 + 签名风险（2026-11-01 第七十八轮）
- 新 `tools/csv2gwl.py`：CSV -> 索引方言，与软件 `Convert CSV to GWL` 的产物**逐行相同**
  （`vendor_SOP03_source.csv` -> 24 行 vs 参考 24 行，全部一致）
- 于是 **CSV 成为第二条输入路径**（除自然语言外），且有软件产出的逐行基准
- 新 `tools/test_csv2gwl.py`（4 项断言）并入 `run_all` -> **29/29**
- **风险记录**：生产文件末尾有 512 位十六进制签名（256 字节 = RSA-2048 长度），
  试过 sha256/sha512/sha3_512/blake2b x 4 种换行均不匹配 -> 不是简单摘要；
  我们**不产出签名**，是否强制校验未知 -> 由"真进软件"那次定案

### 6.75 签名风险追查到代码级（2026-11-01 第七十九轮）
- `SignatureVerificationService.dll` 只被 `Tecan.CommonComponents.dll` 与 `System.Security.Cryptography.Xml.dll` 引用
  （XML 签名 -> 证书/审计），**worklist 三个程序集都不引用它**
- `Worklist.Parser.dll` 里 `signature` 一词仅出现在 .NET 反射报错文字中，**无 hash/verify 逻辑**
- `Convert CSV to GWL` 实现在 `Scripting.Worklist.dll`，描述为 "Generate a worklist file that can be loaded and executed"
- 结论：**GWL 加载不校验末尾 512 位签名**（代码级证据）；CSV 原文也带同样一行 -> 源侧完整性标记
- 风险由"可能被拒"下调为"解析器不查"，仍以一次真实加载定案
- `run_all` 29/29

### 6.76 三臂 X：第九条路也否证（2026-11-01 第八十轮）
- 查 `Myrius1080.x3d`：全文只有 **2 个 `Transform`**（一个旋转、一个外壳 `translation="-0.088 0.135 -0.52"`），无臂安装位
- 查 DLL：`AxisOffset` 在 `LiHaOnVx.dll` 里，但上下文是 **`IAxisOffsetProvider zOffsetProvider`** -> 是 **Z** 不是 X
- `ArmHome/HomePosition` 只是类型名（`get_DefaultHomePosition`），默认值来自运行期配置
- 结论：**三臂 X 在文件与代码里都没有可直接读的常量**；仍按占位（0 / 900 / 1500）并在图上标注
- `run_all` 29/29

### 6.77 贴图是 2D 线稿，不是 3D 材质（2026-11-01 第八十一轮）
- `Textures\*.xtx` 共 68 个，每个含 base64 **JPEG**（标签叫 Bitmap 但不是 BMP）
- 解码后看清：**蓝图式线稿**（浅底 + 黑轮廓，`_Front/_Back/_Left/_Right` 四视图）-> 工作面 2D 示意图
- 网格无 UV（每 part 只有顶点/法线 + 三角索引）-> **贴图无法用于 3D**
- 新工具 `tools/texture_palette.py`（导出 68 张 JPEG 与平均色）
- 结论：3D 颜色只能近似；不影响几何/摆位/运动
- `run_all` 29/29

### 6.78 每帧带 arm：混用通道数画对臂（2026-11-01 第八十二轮）
- 以前只驱动 `animate_arm` 一条臂；含 96 通道或搬板的协议会把动作画错对象
- `stage.build` 给每帧写 `arm`（96ch=mca96 / <=8ch=liha / move=cga）；查看器按帧切换，其余臂归位
- 实测：转移+混匀+搬板 -> `{liha: 221, cga: 12}`；HUD 在 #230 显示 `cga`
- `check_animation` 新增 2 项断言 -> `run_all` 29/29

### 6.79 多枪头盒 + split 核心 bug（2026-11-01 第八十三轮）
- 按"先写小测试再改"重做第 72 轮回退的功能，一次通过
- 修 `guess_type` 越界（只有 1 个候选时访问 `fits[1]`，9 个 FCA 盒推断失败）
- 同型盒判定改为"同功能组 + 同容量"
- **修 `split_by_channels` 核心 bug**：96 通道整板仍按每列 8 孔切组却按 96 根取枪头 ->
  永远不够；并修掉 `chunk[:n]` 截断导致的静默丢孔（1 通道时 8 孔只留 1 孔）
- 实测：混用 8+96 协议 steps=8、两个枪头盒、arm={liha:221, mca96:161}
- `test_pipeline` 枪头用例扩展为"换盒=成功 / 三段超量=报错" -> `run_all` 29/29

### 6.80 96 通道的 GWL 表达天花板（2026-11-01 第八十四轮）
- 96 通道整板现在算出正确 4 步（取 -> 吸 96 -> 排 96 -> 丢）
- 但 `TipMask` 规格只到 128（8 通道）：`tipmask_of` 以前静默只累加 <8 的位 -> 96 通道变 255
- `write_file` 现在明示 `通道数 >8 ... 表达不完整`；`test_gwl_read` 增加断言
- 结论：96 通道能算能动画，**GWL 只表达 8 通道**；改写方式（12 条每列 / Mca384 直连）待运行确认
- `run_all` 29/29

### 6.81 从解析器报错文案反推 GWL 语法（2026-11-01 第八十五轮）
- `Worklist.Parser.dll` 内含完整校验文案，据此确定字母表：A/D/W/B/S/F/C
- **发现我们违反过一条规则**：`csv2gwl --no-wash` 只出 A/D 不收尾，而解析器要求
  "Each A/D sequence has to be terminated by 'F' or 'W'" -> 现在不洗针时输出 `F;`
- 新工具 `tools/check_gwl_grammar.py`：按原文规则校验 6 项（空行/终止/mask 一致/D 前置 A/体积/S 位置）
- 修 `check_gwl_conformance.py` 不认 `F` 记录的问题
- `run_all` **30/30**（新增 1 项）

### 6.82 96 通道的正确载体是脚本（2026-11-01 第八十六轮）
- 工作单四程序集里 `Mca96`/`Mca384` 各 0 次出现 -> GWL 根本不认识 96 头
- 23 个厂商脚本含 MCA 直连命令；摸清 Mca384Aspirate 的完整字段
- 96 通道靠 `PositionFirstTip`(12x8 网格起点) + `WellOffset` + `AdapterData`(XCount12/YCount8/间距9/UsableTips) 表达
- 架构：<=8 通道走 GWL（已通），>8 通道/混匀/换头走 xscr 的 Mca384* 语句（待实现）
- `run_all` 30/30

### 6.83 设备直连脚本生成器（2026-11-01 第八十七轮）
- 新 `tools/make_xscr_devices.py`：以外壳脚本为骨架，把 LoadWorklist 语句换成按 IR 生成的 Mca384* 序列
- 原型存 `tests/fixtures/xscr_proto/*.xml`（按嵌套配对抽取，不能用 find('</Object>')）
- 自检 5 项全 PASS：XML / 语句数 / 序列与 IR / 移除 LoadWorklist / 首条 GetTips
- 实测替换：LabwareName 四个、Volume 100、适配器 96 MCA96 Tips（12x8/All）
- 环境事故：run_all 失败源于 **C 盘满**（C:\temp 24 GB），Edge 静默产出 0 字节截图；已把截图改到 out/_viewer/
- `run_all` 31/31

### 6.84 设备脚本进一键流程 + 环境加固（2026-11-01 第八十八轮）
- `one_shot` 检测 channels>8 时额外产出 `<tag>.dev.xscr`，实测 25 KB / 4 条语句 / 字段正确
- `UsableTips` 部分吸头不猜：厂商 170 处全是 All，取值域无从证实
- 环境：C 盘仅剩 0.02 GB，Edge 连 profile 都建不出（静默 0 字节）；profile 与截图都移到 out/_viewer/
- `run_all` 31/31

### 6.85 设备脚本里的序列号问题（2026-11-01 第八十九轮）
- 原型里的 `AvailableID=USB:TECAN,FLUENT,2211011573/MCA384:1` 是**模板机器**的序列号；
  本机 `SerialNumber.txt` 只有配置名 `1080_liqFCA_MCA_RGA`，拿不到真序列号
- 处理：默认沿用 + **每次打印警告**，新增 `--available-id` 可指定；自检加断言 `AvailableID 有来源`
- `run_all` 31/31

### 6.86 设备脚本结构自检（2026-11-01 第九十轮）
- 自检从 6 项扩到 **8 项**：新增"块数闭合完整"（Object 头数 == 配对块数 == 语句数）与
  "结构与原型一致"（每块 XML 元素集合与原型完全相同）
- 故障注入验证：删掉一个 `</Object>` 后块数掉到 3，断言能抓到
- `run_all` 31/31

### 6.87 颜色在数据里，只是我们没用（2026-11-01 第九十一轮）
- `MESH3D_MEMBERS` 含 `color`/`material`/`textureCoords`；实际解码 `class_names` 出现 `Color`、`Material3D`
- 修正第 81 轮措辞：不是"格式没有 UV"，而是**本机这批网格没有 UV 数组**（每节点 2 Single + 1 Int32），格式本身支持
- 于是 3D 颜色**可以从数据里取**（需遍历 NRBF 记录把 Color 对应到 Mesh3D 节点）——列为待做
- `run_all` 31/31

### 6.88 网格颜色提取成功（2026-11-01 第九十二轮）
- 新 `tools/mesh_colors.py`：`Mesh3D.material`(MemberReference→oid) → `Material3D` → `Color` 的 ARGB
- **317/317 网格、6552 部件、132 种颜色**全部解出；近灰黑白占 85.3%，最鲜艳为 #FFCC00/#FF0000/#00FFFF
- 推翻第 81 轮"颜色只能近似"的结论——颜色一直在数据里，只是没取
- 产物 `out/mesh_colors.json`；接进场景 JSON 仍未做
- `run_all` 31/31

### 6.89 颜色接进渲染（2026-11-01 第九十三轮）
- `scene_from_tree.py` 读 `out/mesh_colors.json`，按 guid 取出现最多的不透明色写进节点 `color`
- 渲染器早支持 `n.get('color')`；查看器 `hexToMat` 现同时吃 `#rrggbb` 与 `[r,g,b]`
- 实测 `scene_col.json` **1975/1975 节点带色**；出图可见黄枪头盒/绿槽/白板/灰机身
- 颜色来源是软件 `Material3D`，不是启发式
- `run_all` 31/31

### 6.90 颜色与软件面板对照（2026-11-01 第九十四轮）
- 面板 3D 视图里只有橄榄绿 + 薄荷绿两处非灰；查我们 131 色调色板：
  橄榄绿无，薄荷绿**有** `#66FFCC`（另有 `#9BFFFF`/`#00FF00`/`#00FFFF`）
- 结论：那两处是**高亮/标记色**，与基础色同存于 `Material3D`
- 现在按"每 guid 取主色"着色 -> 灰占 85%，饱和色被平均掉；还原高亮需**按部件着色**（待做）
- `run_all` 31/31

### 6.91 默认使用软件机位（2026-11-01 第九十五轮）
- `nl2anim.build_scene()` 默认把 `vendor_script_loadworklist.xscr` 的 `CameraView` 写进 `meta.camera`
  （以前只有 `--xscr` 才做，普通动画是我自动取景猜的角度）
- 可传 `software_camera=False` 关闭；实测 `scene_camdef.json` 的 `meta.camera` 已带 pos/target/up/source
- 配合第 93 轮的材质色：打开浏览器即软件俯视机位 + 真实配色
- `run_all` 31/31

### 6.92 手臂颜色用 x3d 真值（2026-11-01 第九十六轮）
- `nl2anim` 里写死的 `[0.46,0.50,0.57]` 覆盖了手臂各部件自己的材质色
  （`Mca96.x3d`：0.9 亮灰 ×44、0.2 深色 ×6、0.57-0.67 蓝灰 ×1）
- 改成保留真色 + 非活动臂乘 0.72 压暗；实测 1879 个手臂节点出现 4 档层次
- 回归中 `test_viewer` 偶发 `meshErrors=18`（1907 个网格经 HTTP 抓取时抖动），单独重跑即 PASS
- `run_all` 31/31

### 6.93 定位并修掉门禁抖动（2026-11-01 第九十七轮）
- 现象：`test_viewer` 偶发 `meshErrors=18 nodes=1957`（1907 个网格没加载全）
- **根因**：`tools/serve_web.py` 用的是 `socketserver.TCPServer`（**单线程**）——
  1900+ 个网格请求全排队，浏览器侧并发取就超时
- 修：改为 `ThreadingTCPServer`（`allow_reuse_address`、`daemon_threads`）；重试次数 2 -> 3
- 一度把加载并发从 24 降到 12，结果单次测试从 ~90s 涨到十几分钟，**已回退**
- 实测：`test_viewer` PASS（93s），`run_all` 31/31（浏览器项 41.7s、总计 125.7s）

### 6.94 交接报告刷新到第 98 轮（2026-11-01 第九十八轮）
- `docs/HANDOFF.md` 自第 74 轮未更新；这轮全面刷新：
  - 首段：四条出口（gwl / xscr / dev.xscr / 动画）+ 相机与材质颜色都来自软件数据；门禁 **31/31**、验收 **15/15**
  - 用法加 `csv2gwl`；链路图加 `make_xscr_devices`
  - §3 新增材质颜色、手臂颜色、96 通道写法三行
  - §4 "机架编号"标为**已解决**（CSV↔GWL 配对证据）
  - §5 更新：多枪头盒**已解决**；新增 `UsableTips`/`AvailableID`/高亮色三条限制
  - §6 改为 31 项并写明抖动的根因与修法
  - §9 从 8 类扩到 **12 类"不报错的错误"**
- `run_all` 31/31

### 6.95 设备脚本层级断言 + 三臂局部坐标确认（2026-11-01 第九十九轮）
- 自检加到 **9 项**：新增"语句层级正确"（`Object < Objects < ScriptGroup < Commands`）
- 顺带确认三臂模型的坐标框架：`mca96` X -110.5..112.5、`lihavx` -64.5..63.5、`cgavx` -63.5..63.5
  —— 三者都**以 X=0 居中**，说明模型是各自局部坐标系、由运行时轴坐标定位 -> X0 仍需外部基准
- `run_all` 31/31

### 6.96 第 93 轮的颜色接线是死代码（2026-11-01 第一百轮）
- **自查发现**：`scene_from_tree` 里材质色写在 `'color': pick_color(node)` **之前**，
  字典字面量后写键胜出 -> 材质色从未生效（场景颜色与材料色板**交集为 0**）
- 修好后 `--color-mode material` 实测**更差**：众数聚合会选到纯黑，板子整块变黑
- 改为 `--color-mode group|material`，**默认 group**（标定过、观感最接近面板）
- 另修一个真实隐患：`out/mesh_colors.json` 原先不在 `run_all` 构建步骤里，已补；新增门禁
  `check_scene_colors.py`（≥95% 节点带色、≥3 种颜色）-> `run_all` **33/33**

### 6.97 两种上色方式实测对比（2026-11-01 第一百零一轮）
- `material` 模式排除近黑后改善但仍偏暗（载架发黑），`group` 调色板明显更接近软件面板
- 结论：默认保持 `group`；`material` 保留为数据通路，要可用需**按部件着色**
- 证据图 `out/_color_compare.png`
- `run_all` 33/33

### 6.98 one_shot 自验收 + 产物清单（2026-11-01 第一百零二轮）
- 末尾新增 `语法 :` 一行（调 `check_gwl_grammar`）与 `产物 :` 列表（文件名 + 大小 + 合计）
- 故障注入：删掉 gwl 的 `W` 终止行 -> `FAIL 第 3 行 [unterminated]`
- `run_all` 33/33

### 6.99 已有工作单直接出动画 gwl2anim（2026-11-01 第一百零三轮）
- 新 `tools/gwl2anim.py`：`.gwl` -> IR（`worklist.to_protocol`）-> 时间轴 + 场景
- 解决索引方言编号到台面名的映射：`--map` / `--rack-map` / `--auto-slot`，未映射则明确报错
- 实测厂商生产件 **25 条记录 -> 868 帧 / 16 事件**
- 纳入 CLI 冒烟（25 项）-> `run_all` 33/33

### 6.100 从 xscr 脚本出动画 xscr2anim（2026-11-01 第一百零四轮）
- 新 `tools/xscr2anim.py`：认两种脚本写法（LoadWorklist -> 走 gwl2anim；Mca384* -> 拼 IR）
- 实测厂商设备脚本：8 条设备命令读成 `get/aspirate/dispense/drop` 序列（两套枪头、50/54 µL），
  给映射后跑通 **402 帧 / 8 事件**
- 台面上没有的耗材跳过并列出可用名；`--list` 可只列语句
- 纳入 CLI 冒烟（26 项）-> `run_all` 33/33

### 6.101 工具清理 + 工具一览（2026-11-01 第一百零五轮）
- 早期一次性探针（`wt_debug_*` 29 个、`probe_*`、`scan_*`、`vx_*`、`x3d_probe`、`xmsh_fill` 等）
  **42 个无人引用**，已移出 `tools/`（备份 `out/_toolbackup/`）；根目录残留 `tmp_cat2.py` 一并删除
- 工具数 95 -> **53**；文档覆盖从 52/95 提升到 **53/53**
- 新增 `docs/28_tools.md`：按用途分组（入口 / 导出 / 软件数据 / 场景渲染 / 检查 / 回归），每个一句作用
- `run_all` 33/33、CLI 冒烟 26/26

### 6.102 设备脚本没有显式孔位（2026-11-01 第一百零六轮）
- 查 71 个脚本里的 38 条 `Mca384Aspirate`：`PositionFirstTip` **全是 (0,0)**，
  块内无井位数组（只有 `Compartment`/`OffsetX,Y`/`AdapterPlate`）
- 结论：设备脚本的孔位是**隐式**的（由运行时上下文决定），`xscr2anim` 按 A1 画属**已知近似**
- 工具现在明确打印 `孔位 : 脚本语句不含显式孔位，动画按 A1 处理（已知近似）`；
  工作单（`.gwl`）路线不受影响（每条记录都带孔名/孔号）
- `run_all` 33/33

### 6.103 色调一致性指标：修好之后发现不可用（2026-11-01 第一百零七轮）
- `color_parity.py` 的面板掩码判据写成 `lum > bg + 8`，而面板底色是白(255) -> 掩码**恒为空**，
  出来的 `TV = 0.5` 是无意义值（又一个"看着有数、其实空的"）
- 修成 `|lum - bg| > 8` 并把裁剪收窄到 Worktable 视图（y>=410）后才有真数字
- **但测完判定不可用**：group 0.794~0.855、全灰 mono 0.864、material 0.885 ——
  "最好的"与"全灰"只差 0.07，16 档亮度直方图区分不出来 -> **不进回归门禁**，只作参考值
- `run_all` 33/33

### 6.104 检查器 fail-closed 审计（2026-11-01 第一百零八轮）
- 排查"退化输入 → 静默通过"这一类（第 107 轮 color_parity 就是），实测 3 个检查器 fail-open：
  - `check_gwl_grammar`：**空文件 / 只有注释**都报"语法 PASS"
  - `check_gwl_conformance`：空文件算 `SKIP`，而 SKIP 被计入"通过"
- 修：语法检查要求**至少一条 A/D**；一致性检查 SKIP 在**点名文件**时按失败计
  （自动扫描时允许跳过——`out/nl/nonpip_*.gwl` 这类非移液协议本来就没有 A/D）
- 新 `tools/test_checker_failclosed.py`：给 4 个检查器喂退化输入，要求全部返回非 0 —— 已并入 `run_all`
- `run_all` **34/34**

### 6.105 fail-closed 扩到全部检查器（2026-11-01 第一百零九轮）
- 又查出 3 个 fail-open：
  - `check_artifacts` 空工作单 -> 打印"4) 跳过"并 **exit 0**
  - `check_bounds` 空树 -> `nodes checked: 0` 仍 **exit 0**
  - `check_types` 空树 -> `0/0 贴合` 仍 **exit 0**
- 修：三者都加"一件都没量到就判失败"的守卫（`0) 工作单有动作记录 FAIL` / `nodes checked: 0 -> 判失败` / `没有任何耗材实例 -> 判失败`）
- `test_checker_failclosed.py` 从 4 例扩到 **7 例**，全部 fail-closed
- 注：`check_animation` / `check_collisions` 不接受文件参数（内部自建协议），探测不适用
- `run_all` **34/34**

### 6.106 交接报告据实修正（2026-11-01 第一百一十轮）
- 报告里"**材质颜色已接进渲染**""85% 灰白"是被我自己第 100/101 轮**证伪**的说法，改掉：
  默认用 `group` 调色板（TV≈0.79），材质色可选但实测更差（TV≈0.89），原因写进 §5
- 门禁数 31 -> **34**；§2 补 `gwl2anim` / `xscr2anim` 两条入口（后者标注孔位按 A1 的已知近似）
- §9 从 12 类扩到 **14 类**（新增"颜色接线是死代码""检查器对空输入报通过"）
- `run_all` 34/34

### 6.107 从零重建暴露"门禁靠残留文件通过"（2026-11-01 第一百一十一轮）
- 清空 `out/` 后跑 `run_all` -> **33/34**：`GWL 语法` 失败
- 原因：该门禁指向 `out/_smoke_oneshot_index.gwl`，而生成它的用例排在**后面**；
  旧 `out/` 里恰好有残留文件，所以一直"通过"。**顺序依赖 + 残留状态**，正是 fail-closed 才暴露的
- 修：门禁移到 `test_one_shot` 之后；`check_gwl_grammar` 在目标文件缺失时退回厂商真实件（并打印用的是哪份）
- 再次清空 `out/` 重跑 -> **34/34**，272 秒
- 顺手清掉旧备份：`out_bak` **12 GB**（历次 one_shot 累积的场景/截图），重建后的 `out/` 只有 328 MB

### 6.108 重写 check_deps 并作为第一道门禁（2026-11-01 第一百一十二轮）
- **我的误判**：第 105 轮把 `check_deps.py` 当成"无引用探针"删掉了——它其实是换机器时最有用的一个；
  备份目录 `out/_toolbackup` 又在第 111 轮清 `out/` 时一起没了 -> **重写一份**
- 新 `check_deps.py` 检查 11 项软件数据（模型/网格/摆位/站点/耗材定义/贴图/液体类别/仪器配置/工作单/脚本/审计），
  必需项缺失即 FAIL；实测 23 / 317 / 118 / 547 / 609 / 68 / 59 / 1 / 2 / 71 / 5 全部到位
- 接成 `run_all` 的 **第 0 道门禁**（换机器第一眼就知道缺什么，而不是让后面的门禁各报一堆费解错）
- `run_all` **35/35**

### 6.109 文档同步 + 从零重建复核（2026-11-01 第一百一十三轮）
- 文档同步：交接报告 34 -> **35/35**，§6 增加"依赖"一行；工具一览补 `check_deps`
- 工具数 55，**文档覆盖率 55/55**
- 再清 `out/` 从零跑一遍 -> **35/35，243.5 秒**（新加的第 0 道门禁不依赖任何产物，只读 ProgramData）

### 6.110 补上"最后一公里"：打印的 URL 端到端验证（2026-11-01 第一百一十四轮）
- 发现一个没人验过的缝：`test_one_shot` 只查文件生成，`test_viewer` 用自己写死的场景路径，
  **`one_shot` 打印出来的那行 URL 能不能打开并动起来，没有任何门禁覆盖**（打印错路径 -> 用户白屏，而门禁全绿）
- 新 `tools/test_user_url.py`：跑 `one_shot` 抓出 URL -> 起服务 -> 无头 Edge 打开 -> 读 selftest 摘要
- 实测 `frames=186 nodes=1975 meshErrors=0` PASS
- 并入 `run_all` -> **36/36**

### 6.111 serve_web 的默认 URL 指向不存在的文件（2026-11-01 第一百一十五轮）
- `serve_web.py` 的 `DEFAULT_SCENE = "out/scene_deck_arm.json"` —— **没有任何工具生成这个文件**；
  照 README「run serve_web 然后打开打印的链接」走，看到的是**白屏**，而当时 35 项门禁全绿
- 修：改指向 `out/scene_nl.json`（`nl2anim` 会生成、带手臂）；并自动把 `timeline_*` 一并拼进 URL
- `test_user_url.py` 扩成两段：① `one_shot` 打印的 URL；② `serve_web` 的默认 URL。
  **故障注入验证**：把默认值改回旧文件 -> `默认场景文件存在 FAIL`（退出码 1）
- `run_all` 36/36

### 6.112 文档里的命令也要有门禁（2026-11-01 第一百一十六轮）
- 新 `tools/check_doc_commands.py`：扫 `README.md` 与 `docs/HANDOFF.md` 里的 `python tools\xxx.py ...`，
  逐条跑（重活/有副作用的只查存在性）
- 首跑就抓到一个：`check_gwl_conformance.py --help` **退出码 1** —— 它把 `--help` 当成文件名；
  顺带修掉"传错路径直接抛 traceback"（现在明确说 `这些路径不存在：...` 并返回 2）
- 再接上第 115 轮那条经验：**文档是用户第一入口，文档里的命令必须被门禁照着跑一遍**
- `run_all` **37/37**

### 6.113 文档命令从"--help"升级到"原样跑"（2026-11-01 第一百一十七轮）
- `check_doc_commands.py` 现在对**带参数**的文档例子按原样执行（`one_shot`/`nl2gwl`/`nl2anim`/`csv2gwl`/
  `gwl2anim`/`xscr2anim`/`nl_template`），验的是**参数语法**而不只是入口能开
- 21 条命令（去重后）全部 `原样跑 PASS`，含中文引号参数
- **故障注入验证**：往 README 插一条 `nl_template.py --不存在参数 list` -> `FAIL 原样跑 退出码 2`，退出码 1
- `run_all` 37/37

### 6.114 文档里的数字也要防漂移（2026-11-01 第一百一十八轮）
- 重新核算 `HANDOFF.md` §8 的关键数字，发现**一处真漂移**：颜色种数文档写 132，实际是 **131**
  （第 92 轮用的是"含 alpha=0"的统计，第 94 轮起改成"不透明才算"）
- 新 `tools/check_doc_numbers.py`：重算 网格数/三角数/颜色网格数/颜色部件数/颜色种数/场景节点数，
  与文档期望值逐一比对；不一致就 FAIL 并提示"要么改代码说明、要么改文档"
- 实测 6 项全 OK；并入 `run_all` -> **38/38**

### 6.115 英文 move 的歧义（2026-11-01 第一百一十九轮）
- 端到端跑英文输入：`transfer ... with 8 channels` 全链通过（gwl 2 条、动画 186 帧、语法 PASS）
- 但发现 `move A to B` 被当成**转移**（中文"搬到"没这个问题）；而 `move 100 uL ...` 又该是转移
- 修 `MOVE_RE`：`\bmove\b` 后紧跟"数字+体积单位"时不算搬板；`test_nl` 加 2 条用例（19 例）
- `run_all` 38/38

### 6.116 install.ps1 是上一棒架构的遗留（2026-11-01 第一百二十轮）
- 查用户第一步会跑的 `install.ps1`，三处失效：
  1. `pip install` 报 `Invalid requirement: '项目'` —— 它以为 `check_deps.py` 输出**缺失的包名**，
     而我第 112 轮重写该脚本时把输出改成了中文数据体检 -> **这是我引入的回归**
  2. 资产检查指向 `assets\meshes_bin`（任务第一步就要求删除的目录）
  3. 提示"run tools_export_arm.py"（同样在删除清单里）
- 修：`check_deps.py` 加 `--python`（只打印缺失包名，恢复原契约）；install.ps1 改查 `assets\meshes`
  与 Tecan `meta` 目录；`-CheckOnly` 实测四项全 OK
- `run_all` 新增"安装脚本体检" -> **39/39**

### 6.117 验收清单的断言修严（2026-11-01 第一百二十一轮）
- `acceptance.py` 是给用户看的"完成度清单"，误报 PASS 危害最大。查出四处不严谨并修：
  1. 尺寸一致率写死 `'86/100' in` -> 指标**变好**反而 FAIL；改成解析数字后 `>= 86`
  2. "GWL 逐字段一致" 只看文字不看退出码 -> 加 `rc == 0`
  3. "端到端" 同样 -> 加 `rc == 0`
  4. **"手臂分工（按通道数选臂）"其实查的是 `meta.generator`，与选臂无关** ->
     改成查每帧的 `arm` 字段（第 82 轮才有的东西）
- 故障注入：删掉时间轴里的 `arm` 字段 -> `❌ FAIL 手臂分工 arm 取值 []`，退出码 1
- `run_all` 39/39

### 6.118 从零重建复核 39 项（2026-11-01 第一百二十二轮）
- 再次清空 `out/` 从零跑：**39/39 通过，190.4 秒**
- 这 8 轮新增的门禁（用户 URL / 文档命令 / 文档数字 / 安装脚本 / 检查器 fail-closed）
  在干净环境下全部成立，不依赖任何残留文件
- 构建完 `out/` 为 360 MB（含 317 份网格 bin/json 与场景），旧目录已清理
