# 29 · GUI 实测记录（第 124 轮起）

本文只记录**在界面上真看到/真读到**的东西，附截图与读取方式。推测一律标注"推测"。

## 1. 怎么把 FluentControl 拉起来（可复现）

```powershell
# 快捷方式指向 MSI 图标壳，别用
# 正确入口：
Start-Process 'C:\Program Files (x86)\Tecan\FluentControl\SystemSW.exe' -ArgumentList '-sim' `
  -WorkingDirectory 'C:\Program Files (x86)\Tecan\FluentControl'
```

启动序列（每步都需交互）：

1. **TouchTools 全屏 "touch to start"** → 点大按钮
2. **Warning**（VX_APPR_019_002 "not released for Clinical Diagnostics"）→ 勾 `Do not show again` → OK
3. **Error**（VX_APPR_001_042 "application was not closed properly..."）→ OK
4. 进入主窗口（标题 `FluentControl`，菜单 File/Database/Edit/Run/Window/Settings/Help）

**坑（实测）**：
- 鼠标点击对弹窗**无效**，`SendKeys {ENTER}` 也**无效**
- 必须用 **UI Automation 的 InvokePattern** 点按钮
- 另一个 Error（VX_APPR_001_061 "FluentControl is already running"）出现时，说明同时起了两个实例；
  `Stop-Process` 清干净后只启动一次即可
- 屏幕分辨率两次采集之间从 1536×864 变到 1920×1080，**坐标不能硬编码**，一律走 UIA

## 2. Window 菜单里有三个关键面板

| 菜单项 | 内容 |
|---|---|
| `Worktable` | 台面视图 |
| `Move Tool` | **各设备的轴位置 + 点动按钮** |
| `Open 3D Simulator` | 软件自带的 3D 可视化（进程 `Tecan.Core.Simulator.Visualizer`） |

另外还有 `Gantt chart` / `Trace view` / `Variable View` / `Worktable Orphaned Labware`。

## 3. Move Tool：设备轴位置（第 1 项的答案在此）

面板 `MoveToolPane`，三个设备标签页：

- `FCA 1`（LiHa）→ 子控件 `LihaMoveToolCtrl`
- `MCA384 1`（MCA96）→ 选中时才加载
- `RGA 1`（CGA）→ 子控件 `CGAMoveToolCtrl`

每页读出 5 个轴：`labelPosX/Y/Z`（mm）、`labelPosG`、`labelPosR`（°）。

**实测（`Run → Initialize Instrument` 之后立刻读）**：

```
RGA 1 : X = 940.5   Y = 270.4   Z = 255.6
```

之后三页都变成 `Standby`（轴空闲时标签显示状态字而非数字）。
`FCA 1` / `MCA384 1` 在初始化后**仍显示 Standby**，原因未定（推测只初始化了 RGA，或它们的轴不需要参考）。

点动按钮的 UIA 特征（容易踩空）：

| 控件 | AutomationId | 支持的 Pattern |
|---|---|---|
| 回 Home | `homePosButton` | **Invoke** |
| 连续点动 | `btnXContp` / `btnXContm` / `btnY…` / `btnZ…` / `btnG…` / `btnR…` | **Toggle**（不是 Invoke） |
| 单步点动 | `btnX1p` / `btnX1m` / … | **Toggle** |

切标签页用 `SelectionItemPattern.Select()`。

## 4. 3D Simulator（"一模一样"的官方参照）

从 `Window → Open 3D Simulator` 启动 —— **必须在主程序内部拉起**，直接跑 Visualizer.exe 会崩（与 `probe/FINDINGS_stage2.md` 的结论一致）。

菜单：`File / View / Actions / Process Speed / Record / Help`

- `View`：**Front View**、Show Bounding Boxes、Show Worktable Objects、**Show Shield**、**Show Chassis**、Stay on Top、Full Screen Mode
- `Actions`：Stand By、Open Door

`Show Shield` / `Show Chassis` 是 Toggle，实测 `On -> Off` 生效，但**截图里外壳圆柱仍在**——
推测是外罩属于另一层（`Show Shield` 关的是门，外罩归 chassis 但重绘滞后），**未验证**。

滚动滚轮可缩放（`mouse_event 0x0800`，delta −120 每次约一档）。

## 5. 本机 AvailableID（第 3 项的一部分）

审计日志原文：

```
2026-11-01 19:09:33.466;No user logged in;FluentControl Status;;;;3.7.12.125 Simulated instrument connected: USB:TECAN,MYRIUS,17137;
```

**本机是 `USB:TECAN,MYRIUS,17137`**，而设备脚本模板里写的是
`USB:TECAN,FLUENT,2211011573/MCA384:1` —— **两者不同**，生成设备脚本时必须用本机的。

## 5.5 Move Tool 停靠形态（`Window → Move Tool` 之后）

打开后先以**右边缘竖标签**形式自隐藏；选中该标签（`TabItem`，UIA 位置 x≈1243）
才会滑出并停靠。停靠后主窗口右侧出现一条窄面板（宽约 90 px），从上到下是：

- 三个设备缩略图按钮（选中项决定下面读的是哪台）
- `Tools mounted …`
- `X (mm)` + 数值/状态 + 点动箭头
- `Y (mm)`、`Z (mm)`、`S (mm)` 同构

`S` 轴是吸头推杆行程（LiHa 特有），`G`/`R` 是抓手（RGA）的回转/夹持。

### 5.6 读数的坑（第 2 轮实测）

- 轴空闲时标签显示状态字 **`Standby`**，不显示数字
- 只有轴**正在动**时才出数字 —— RGA 那次 940.5 就是 `Initialize Instrument` 过程中抓到的
- 因此：**先发起运动，再高频轮询**（实测 50ms 间隔、4 秒窗口，仍只抓到 `Standby` 一种取值
  —— 说明 `homePosButton` 的 Invoke 在 EDIT 模式下**没有真的驱动设备**，未解决）
- `btnX1p`/`btnXContp` 的 `TogglePattern` 能切（On/Off），但同样不产出数字

## 5.7 Worktable 面板（软件自己的台面 3D）

`Window → Worktable` 打开，面板 AutomationId = `Worktable`，导航按钮：

| 按钮 AutomationId | 作用 |
|---|---|
| `Wpf_WorktableCtrl_Navigate_DefaultViewBtn` | 默认视图 |
| `Wpf_WorktableCtrl_Navigate_NaturalViewBtn` | 自然视图 |
| `Wpf_WorktableCtrl_Navigate_RotateBtn` / `PanBtn` | 旋转/平移 |
| `Wpf_WorktableCtrl_Navigate_ZoomInBtn` / `ZoomOutBtn` | 缩放 |

**实测：`Mode: EDIT` 下没有装台面时该面板是空白**（浅蓝空区）。
两个 View 按钮和 ZoomOut 点了都不改变空白状态。

## 5.8 Controlbar 里能列出真实台面

左栏 `Controlbar` 的 `list1` 有 10 个类别项（Methods/Processes/Scripts/Modules/Commands/
Liquid classes/Worktables/Carriers/…）。选中 `Worktables` 后右侧弹出列表，UIA 能读到真实名字：

```
0807 ZRR-EXP For 780 backup-Copy 1
0807 ZRR-EXP-Continuous For 780 …
```

**但 `Select()` 一个台面并不会把它载入 Worktable 面板**（实测面板仍空白），
猜测要双击或走"打开方法"的路径 —— 未验证。

## 6. 还没拿到的

| 目标 | 状态 |
|---|---|
| 三臂静止 X | 只拿到 RGA 一个（940.5）；FCA/MCA 仍 `Standby`，需让它们真正动一次 |
| 面板缩放/视野 | 3D Simulator 能开、能滚轮缩放，但**缩放值没有数字显示**，仍需用已知耗材间距在截图里标定 |
| GWL / 设备脚本真加载 | 尚未做。可用入口已探明：`File → Open/Save`、`Run → Prepare Method / Run`、`Database → Import` |

## 7. 截图存档

| 文件 | 内容 |
|---|---|
| `out/gui/s01_startup.png` | 启动即报 "already running" |
| `out/gui/s05_after_click.png` | touch-to-start 后的 Clinical Diagnostics 警告 |
| `out/gui/s06_continue.png` | OK 后的第二个警告 + 主界面露出 |
| `out/gui/s08_main.png` | 主窗口 + "not closed properly" 错误 |
| `out/gui/s10_movetool.png` | Move Tool 以竖标签形式出现 |
| `out/gui/s11_simulator.png` | 3D Simulator 初次打开 |
| `out/gui/s13_zoomout.png` / `s14_front_far.png` | 滚轮拉远 + Front View |

| `out/gui/s15_worktable.png` | Move Tool 停靠 + Worktable 面板 |
| `out/gui/s16_shield_chassis_off.png` | Shield/Chassis 关闭后（外壳仍在） |
| `out/gui/s17_worktable_pane.png` | Worktable 面板裁切（空白） |
| `out/gui/s18_worktables_list.png` | 左栏选中 Worktables 类别 |
| `out/gui/s19_wt_loaded_full.png` | 选中台面后（面板仍空白） |

## 7. 第 3 轮新增（`3D Simulator` 的 World Objects / Open 菜单）

### 7.1 本机四个设备的完整 AvailableID（UIA 读到的原文）

`Window → Open 3D Simulator → 标签 World Objects` 列出：

```
USB:TECAN,MYRIUS,17137/CGA:1
USB:TECAN,MYRIUS,17137/INSTRUMENT
USB:TECAN,MYRIUS,17137/LIHA:1
USB:TECAN,MYRIUS,17137/MCA384:1
```

我们 `out/\_dev_test.xscr` 里带的是模板值 `USB:TECAN,FLUENT,2211011573/MCA384:1` —— **不同**。
这四条可直接作为 `--available-id` 的正确答案。

（该列表不可展开，没有位姿子项。）

### 7.2 为什么 MCA384 的轴一直是 Standby

`Move Tool → MCA384 1` 页显示 **`No tool mounted.`**，`labelPosZ` 显示 `ZeroGravity`。
即**没挂吸头适配器时轴不动**，所以读不到 X。LiHa 页显示 `8x No tips mounted`，同样不出数字。

### 7.3 `File → Open` 是子菜单，只有数据库对象

```
Method / Process / Script / Module / Liquid Class / Worktable / Carrier / Labware / Tool
```

**没有 Worklist/GWL 入口。** 选 `Script` 后弹的是库内脚本选择框
（"Select Script to load:" + `Path to Element: ROOT\`），**不是文件选择框** ——
也就是说外部 `.xscr` 必须先 **`Database → Import`** 进库，才能被 Open 打开。

### 7.4 库内已有的脚本名（部分，可作为格式参照）

`2023.3.6QQ-FCA-test`、`2023.3.7QQ-MCA-test`、`20230802Test`、`20260129_GUVtest03`、
`230803Test`、`APITestProbe`、`ceshibu_jiang`、`ceshibu_xishi`、`Dilution_A_MCA_For780_wht_old`、
`Dilution_B_MCA_For780_wht_old`、`DNA SOP_1`、`DNA SOP_2`

### 7.5 仍未解决

- 三臂 X：MCA 需先装适配器、LiHa 需装 tips；`homePosButton` 在 EDIT 下不驱动设备（未查明原因）
- 缩放：Simulator 滚轮能缩，但**每档跨度极大**（13 档就从"拳头大"到"爆框"），且无数值显示
- `.gwl`：`File → Open` 没有入口，需走方法与 `Load Worklist` 语句，或 `Database → Import`

## 8. 三臂 X 坐标（第 4 轮，已拿到并写进代码）

### 8.1 方法：`Run → Initialize Instrument` + 强制重新初始化期间高频轮询

静止时 Move Tool 一律显示 `Standby`（数字只在**运动过程中**出现）。因此做法是：
选中设备标签 → 触发初始化（弹 `VX_APPR_010_002 "The instrument is already initialized.
Would you like to force a reinitialization?"` 时点 **Yes**）→ 每 ~50ms 读一次 `labelPosX/Y/Z`。

### 8.2 实测（可复现，跑两次一致）

| 设备 | 归零序列 X (mm) | **静止 X** |
|---|---|---|
| MCA384:1（MCA96） | 502.3 → 370.3 → 333.8 → **557.3** | **557.3** |
| FCA:1（LiHa） | 277.5 → 127.5 → **277.5** | **277.5** |
| RGA:1（CGA） | **940.5**（Y=270.4 Z=255.6 G=87.0） | **940.5** |

（MCA384 两次跑：`502.3/367.3/356.8/557.3` 与 `502.3/370.3/333.8/557.3`，
末值都是 **557.3**；LiHa 两次都是 `277.5 → 127.5 → 277.5`。）

三个值都在台面 X 范围 0–1979 内，且互不重叠。原先代码里的占位值 0/900/1500 **全部作废**。

### 8.3 已写入代码

```
tools/nl2anim.py        --x0 557.3   --liha-x 277.5   --cga-x 940.5
tools/protocol2anim.py  x0=557.3     liha_x=277.5     cga_x=940.5
tools/one_shot.py       --liha-x 277.5  --cga-x 940.5
```

`run_all` 39/39 通过。

## 9. Edge 138 的 `--dump-dom` / `--screenshot` 失效（第 4 轮踩到）

`msedge --headless=new --dump-dom <url>` **任何页面都返回 0 字节**（退出码 0、stderr 为空），
`--screenshot` 同样出空图。于是 `test_viewer` 三项报"没拿到 selftest 摘要"、
"帧 0 与帧 70 画面差异 0 像素" —— **是门禁坏了，不是页面坏了**：

用 Playwright（`channel='msedge'`）加载同一 URL，页面完全正常：

```
节点 1975 · 三角面 247,063 · 时间轴 186 帧 @ 24fps · 4 个事件
```

修法：`tools/test_viewer.py` 的 `dump_dom()` 与 `shot()` 改为**优先 Playwright**，
失败才退回旧 Edge 命令行。修后 4/4 通过（换帧画面差异 45114 像素）。

附带教训：反复跑失败用例会**残留 msedge 进程**（本次积到 279 个），
既拖慢又互相抢 profile；排查前先 `Get-Process msedge | Stop-Process -Force`。

## 10. 第 5 轮：②与③的可行路径否证

### 10.1 文件关联登记表（决定"能不能双击打开"）

`HKLM\SOFTWARE\Classes` 下 FluentControl 注册的类**只有**：

```
.xatr .xcfg .xcmp .xcon .xdrv .xlqc .xmsh .xmth .xprc .xrec
.xscr .xsit .xsns .xtx .xur .xurh .xvfg .xwsp
```

- **`.gwl` 没有注册**（工作单只能经方法里的 `Load Worklist` 语句进入）
- `.xscr` 有类，但**只有 InfoTip/Preview 的 shell 扩展，没有 `shell\open\command`**
  —— 实测 `Start-Process out\_dev_test.xscr` 返回
  `没有应用程序与此操作的指定文件有关联`

结论：③ **只能**在软件内部完成（新建脚本粘贴内容，或建方法加 `Load Worklist`），
不存在"双击/命令行喂文件"的捷径。

### 10.2 Worktable 面板仍无法载入台面

`Controlbar → Worktables` 的弹层能读到真实名字（`0807 ZRR-EXP For 1080 backup` 就对应本机），
但 `SelectionItemPattern.Select()` 与 `SendKeys {ENTER}` 都**不会**把它载进 `Worktable` 面板
（面板 rect 存在，内容仍是空白的浅蓝区）。推测需要真正的**拖放**到 "Drop items here"，
未验证。

### 10.3 对照图（`out/cmp_side_by_side.png`）

上：我们渲染（az=270, el=2）；下：软件 3D Simulator 正视截图。可看出：

- 双方都渲染同一批对象（黄色吸头盒、绿色槽、灰色载架、带蓝色三角的白色件）
- **软件视图是局部特写**（只覆盖台面左侧约 1/3），我们的图是整机
- 因此**无法**用这张软件截图反推缩放比：看不到两个可确认身份的耗材

②仍未解决，需要：把软件视图缩到能同时看见两个已知耗材（例如两块 96 孔板）再量像素间距。

## 11. 第 6 轮：缩放标定的两条线索（② 仍未定案）

### 11.1 软件正视截图里量到的四条亮竖条

对 `out/gui/s27_front5.png` 在台面高度区间（y 520–900）做"每列亮像素(>215)占比 > 0.55"扫描：

| 竖条 | x 范围 | 中心 | 宽 |
|---|---|---|---|
| 左外 | 148–211 | **179.5** | 64 |
| 左内 | 332–381 | **356.5** | 50 |
| 右内 | 1542–1591 | **1566.5** | 50 |
| 右外 | 1711–1775 | **1743.0** | 65 |

两组都严格关于视口中心（x≈961）对称，所以不是噪声。

### 11.2 我们数据里的两个已知跨度

```
FrameSideWallLeft[001]  X =  -95.0
FrameSideWallRight[001] X = 1969.0      -> 间距 2064 mm
台面（deck）                           -> 1979 mm
```

### 11.3 两个候选比例（差 24%，还没判定）

| 假设 | 像素跨度 | 比例 |
|---|---|---|
| 外沿 = 侧墙（2064 mm） | 1743.0 − 179.5 = 1563.5 px | **1.320 mm/px** |
| 内沿 = 侧墙（2064 mm） | 1566.5 − 356.5 = 1210.0 px | **1.706 mm/px** |

用三条臂的实测 X 反推像素位置（中心取 961.3）：

| 臂 | X (mm) | 按 1.320 | 按 1.706 |
|---|---|---|---|
| LiHa | 277.5 | 461.9 | 558.3 |
| MCA96 | 557.3 | 673.8 | 729.3 |
| CGA | 940.5 | 963.9 | 963.6 |

### 11.4 为什么还没定案

软件截图是**局部特写**（只覆盖台面左侧约 1/3），画面里没有能被身份确认的耗材：
绿色件（`QC_WXS205` X=995.5 / `QC_100ml` X=1687）在视口区域里**检不到绿色像素**
（阈值 g>90 且 g-r>18 且 g-b>12，y 400–820、x 200–1500 全为 0），
说明它们要么在视野外，要么被外壳遮挡。

**下一步（已明确）**：把软件视图滚轮缩到能同时看到两块 96 孔板，直接量两块板的中心像素间距；
或用 `View → Show Bounding Boxes` 让每件耗材带线框，便于识别身份。

## 12. 第 8 轮：软件 Worktable 视图的比例（② 有实质进展）

### 12.1 让 Worktable 面板真的渲染

关键：**必须先打开一个方法**。可复现路径：

1. `File → Open → Method`（Open 是子菜单，要先 Expand 再点 Method）
2. 弹 `Select Method to load:` → 选中 `ceshibu_xishi` → **Accept**
3. 弹 `VX_EMB_001_002 "There is a recovery point for this method..."` → **OK**
4. 主窗口出现 `ceshibuxishi` 标签，`Worktable` 面板（AutomationId `Worktable`，
   rect 401,814,839,284）**才开始渲染台面**

面板内 UIA 暴露 6 个导航按钮 + 3 个浮在视口上的耗材标签（**位置随物体走**）：

```
'FCA_ 200ul SBS[001]'          x=683 y=849
'FCA_ 50ul Filtered SBS[001]'  x=683 y=888
'96 Deep Well 2ml[004]'        x=805 y=852
```

### 12.2 比例标定

`FCA_ 200ul SBS[001]` 与 `[002]` 是**同型耗材**，我们解析器读到的世界坐标：

```
[001] XYZ = [95.3, 426.5, 61.0]   size = [127.76, 85.5, 65.0]
[002] XYZ = [95.3, 330.5, 61.0]   size = [127.76, 85.5, 65.0]
```

两者 **Y 差 96.0 mm**，屏幕上两个标签 **y 差 39 px**（849 → 888）
→ 软件 Worktable 视图当前缩放 ≈ **2.46 mm/px**。

旁证：第三个标签 `96 Deep Well 2ml[004]` 在 y=852（不是继续往下排 927），
说明这些标签是**贴着物体**而不是一个竖直列表，39 px 的差值可信。

### 12.3 已经写进渲染器

`tools/render.py` 新增 `--mm-per-px`：按 `dist = mm_per_px * h / (2*tan(fov/2))` 反推相机距离，
使输出画面与软件面板同比例。

```powershell
python tools\render.py out\scene_nl.json out\sw_scale2.png --w 839 --h 284 --mm-per-px 2.46
```

产出 `out/cmp_scale.png`（上：我们 839×284 同比例；下：软件面板裁切）。

**仍未定案的部分**：软件视图的**相机角度/位置**是它自己捏的（非 `.xscr` 里那组），
所以"同比例"目前只是"同 mm/px"，不是"同机位"。要达到 ② 的"并排一致"，
还需要把角度也对上（下一步：用 `Rotate/Pan` 按钮把软件视图转到 Front/Natural 再量）。

## 13. 第 9 轮：相机角度反解 + 一个关键教训

### 13.1 三个标签的世界坐标（找到方法用的台面文件）

软件打开的 `ceshibu_xishi` 用的是
`Workspaces\53e37910-ec0d-43b4-96ee-e7eccfb2f850.xwsp`（全库只有它同时含
`96 Deep Well 2ml` 与 `FCA_ 50ul Filtered`）。用我们自己的解析器读出：

| 标签 | 世界 XYZ | 面板像素 (pane-relative) |
|---|---|---|
| `FCA_ 200ul SBS[001]` | (645.4, 426.5, 61.0) | (282, 35) |
| `FCA_ 50ul Filtered SBS[001]` | (645.4, 330.5, 61.0) | (282, 74) |
| `96 Deep Well 2ml[004]` | (945.4, 426.5, 7.0) | (404, 38) |

### 13.2 反解结果

| 方向 | 世界差 | 像素差 | mm/px |
|---|---|---|---|
| X | 300.0 mm | 122 px | **2.459** |
| Y | 96.0 mm | 39 px | **2.462** |

两轴一致 → 该视图**几乎没有透视畸变**，可当正交处理。

由 Z 差 −54 mm 只引起 +3 px 纵向位移，反推俯仰角 `sinθ = 3×2.46/54 = 0.137` → **θ ≈ 7.9°**
即 **el ≈ 82°（近乎正俯视）**，且 `screen_x = (world_x + 48.0)/2.459`、
`screen_y = 208.4 − world_y/2.462`。

### 13.3 教训：先确认"两边是同一个台面"

第一次并排对不上，原因不是相机，而是**我们渲染的是默认台面**，
软件里装的是方法自带的 `53e37910…`。换成同一个 `.xwsp` 后，布局结构立刻对上了
（`out/cmp_same_ws.png`）。

**并列比较前必须先对齐"比的是什么"。**

### 13.4 现状

- `--mm-per-px` 已进 `render.py`（等价于按 `h`/`fov` 反推 `dist`，实测与手算 `--dist 1107.9` 一致）
- 同工作区、同比例、同俯仰角的并排图已产出：`out/cmp_same_ws.png`
- **还差的**：横向/纵向锚点（标签是"贴着物体"的辅助文字，不是物体中心），
  以及透视残留。要像素级对齐，得用**物体轮廓**（不是标签）求解平移量

### 13.5 轮廓对齐（第 10 轮）

用两张图的**物体掩码**（|亮度−背景中位数|>18）做平移搜索：

```
粗搜 IoU=0.586 dx=+8  dy=-16
精搜 IoU=0.586 dx=+6  dy=-16
```

即：同比例、同俯仰下，只需 **6 px 横移、−16 px 纵移** 就能叠上。
`out/cmp_overlay.png` 里大片黄色（红=我们、绿=软件、黄=重合）集中在载架区域。

残差来源（已知，不用再猜）：
- 软件面板是**近正交**，我们是**透视**（`--fov 35`），越靠边缘偏差越大
- 面板图里含标题栏/工具条/滚动条，裁切边界不可能完全一致
- 我们把整机（含框架）画出来了，软件面板只画台面

### 13.6 已固化为渲染器预设

```powershell
python tools\render.py out\scene_ws53.json out\x.png --w 839 --h 284 --panel-view --no-fit --target 983.5,163.5,0
```

`--panel-view` = `az=270, el=82, mm-per-px=2.46`（三个数都来自实测，非估算）。
单独给 `--mm-per-px / --az / --el` 时以后者为准。

## 14. 第 11 轮：③ 的三条路，两条已否证，一条是正解

### 14.1 否证：直接往数据库目录塞 `.xscr` 不行

脚本在磁盘上确实就是 `DataBase\UserSpecific\<guid>.xscr`（71 个）。
把我们的 `_dev_test.xscr` 复制进去（72 个）后，`File → Open → Script` 的
"Select Script to load:" 里**不会出现**它 —— 数据库另有索引/元数据，
裸文件不注册。（已把复制进去的测试文件删除，目录恢复 71 个。）

### 14.2 否证：`Database → Import` 只收整库备份

文件类型下拉只有 `External Deep Save Data Files ( *.zeia )` 一项，接受不了单个 `.gwl`/`.xscr`。

### 14.3 正解：`File → New → Script` 才有脚本编辑器

点下去会新建 `NewScript-13` 标签，左侧出现**命令面板**，实测列出的命令名：

```
Get Head Adapter (MCA384 1)     Drop Head Adapter (MCA384 1)
Get Tips (FCA 1)                Get Tips (MCA384 1)
Drop Tips (MCA384 1)            Drop Tips (FCA 1)
Flush (FCA 1)                   Pick Up Tips (MCA384 1)
```

同时 `Worktable` 面板会渲染台面，底部有 `Save` 与 **`Prepare Method`** 按钮
（`Prepare Method` 就是"强制解析并检查上下文"的入口）。

### 14.4 我们的设备脚本与这套命令名对得上

`out/_dev_test.xscr` 里的语句类型：

```
Mca384GetTipsScriptCommandDataV1        ×1   ↔ Get Tips (MCA384 1)
Mca384AspirateScriptCommandDataV2       ×1   ↔ Aspirate
Mca384DispenseScriptCommandDataV2       ×1   ↔ Dispense
Mca384DropTipsScriptCommandDataV1       ×1   ↔ Drop Tips (MCA384 1)
ExecuteWorklistStatementDataV1          ×1   ↔ Load Worklist
```

**注意最后一条**：我们生成的设备脚本里已经带了 `ExecuteWorklistStatementDataV1`，
即工作单执行语句与设备直连语句是**同一条脚本里共存**的。

### 14.5 ③ 剩下的动作（纯 GUI 录入）

在 `NewScript-13` 里：命令面板拖入 `Load Worklist`（或等价语句）→ 指向
`C:\ProgramData\Tecan\VisionX\Worklists\<我们的.gwl>` → 点 **`Prepare Method`**
→ 看 InfoPad 是否零错误。这一步没有文件层面的捷径，需要逐步点。

## 15. 第 12 轮：命令面板的类别结构（`Load Worklist` 还没找到）

脚本编辑器的命令面板是**三级选择器**，三级都能用 UIA 读到：

| 层级 | AutomationId | 实测取值 |
|---|---|---|
| 分类 | `ListBack1`（标签 "Category"） | Methods / Processes / Scripts / Modules / **Commands** / Liquid classes / … |
| 大类 | `ListBack2` | 当前 `Commands` |
| 子类 | `ListBack3` | All / **Direct commands** / **Programming** / FCA 1 / MCA384 1 / RGA 1 |

- `Direct commands` → Get Head Adapter / Drop Head Adapter / Get Tips / Drop Tips / Flush / Pick Up Tips（带设备后缀，如 `(MCA384 1)`）
- `Programming` → Comment / Group / Loop / Leave Loop/Group / Next Cycle / **If** / Else / User Prompt / User Input / Set Variable

**这两类里都没有 `Load Worklist`**。剩下的候选是 `FCA 1` / `MCA384 1` / `RGA 1` 三个设备子类，
以及分类里还没展开的下半段 —— 下一轮继续。

### 15.1 另外两条已否证的路

- 直接 `Copy-Item` 把 `.xscr` 放进 `DataBase\UserSpecific\` **不注册**（已删除测试文件，恢复 71 个）
- 在整个 `Program Files (x86)\Tecan` 下按文件名与文件内容搜 `Worklist` / `ExecuteWorklistStatementData` /
  `VX_WKLST_002_009`，**都没命中** —— 解析器不在可直接反射调用的位置，
  想绕过 GUI 直接调解析器这条路暂时走不通

## 16. 第 13 轮：找到了 `Load Worklist`，但拖不进去

### 16.1 命令面板其实是三个并排的 List（UIA 可读）

| List | rect | 内容 |
|---|---|---|
| `list1` | x=-313（屏外） | **顶层分类**：Methods / Processes / Scripts / Modules / Commands / Liquid classes / Worktables / Carriers / Labware / Tools |
| `list2` | (41,170,354,559) | **子分类**：All / Direct commands / Programming / FCA 1 / MCA384 1 / RGA 1 / Touch Tools / Worktable / **Worklist** / Sample Tracking / Communication / DeckCheck / Introspect |
| `list3` | (395,170,354,559) | 该子分类下的命令 |

`list2` 里 **有 `Worklist`**（第 9 项）。用
`SelectionItemPattern.Select()` 选中它之后，`list3` 变成 3 项：

```
Convert CSV to GWL
Load Worklist
Execute Worklist
```

这三条与审计证据完全对应 —— 归档里那份"软件真正执行过"的配对就叫
`Convert CSV to GWL`（见 `docs/27_information_boundary.md`）。

### 16.2 阻塞：合成鼠标事件触发不了 WPF 拖放

- `list3` 的命令项支持的 UIA Pattern **为空**（既无 Invoke、也无 SelectionItem），
  是**纯拖拽源**
- 用 `mouse_event(LEFTDOWN)` + `SetCursorPos` 分 20/30 步移动到编辑区再 `LEFTUP`，
  编辑区始终停在 `Drop items here to start editing`，**没有插入任何语句**
- 双击同样无效（只会把 `list2` 重新弹出）

**结论**：这一版 WPF 的拖放需要真实的拖拽序列（DragDetect），合成事件不够。
下一步要么换 `SendInput` 绝对坐标 + 带 `MOUSEEVENTF_MOVE` 的连续报文再试，
要么绕开编辑器直接构造脚本文件并让数据库登记。

### 16.3 本轮新增的可复用事实

- `list1/list2/list3` 是稳定的三级结构，**以后任何"命令在哪"的问题都能用 UIA 一次读全**
- 命令全集（Commands 下 13 个子分类）已可枚举，不需要再靠截图猜

## 17. 第 14 轮：又试了三条，仍卡在"把语句放进脚本"

| 尝试 | 结果 |
|---|---|
| `SendInput` 绝对坐标 + 40 段连续 MOVE 的拖放 | 编辑区仍显示 `Drop items here to start editing`，未插入 |
| 点编辑区的 `edit` 磁贴 | 无反应（不是按钮，只是占位图） |
| `DataAuditTool.exe /?` | 该 exe 不带命令行参数，直接起 GUI 并挂住（已结束进程，未污染） |

另外确认：`ceshibu_xishi` 标签打开的是**方法视图**（`01 Script ceshibu_xishi Iterations` +
Method properties / Variables / Touch Tools Settings），不是语句列表，也没有现成的
`Load Worklist` 语句可以直接改路径。

### 17.1 现状判断

③ 的阻塞点收敛为一条：**这一版 WPF 编辑器的拖放不接受合成输入**
（`mouse_event` 与 `SendInput` 都试过；命令项无任何 UIA Pattern 可以 Invoke）。
要继续只有两条路：
1. 找到不经过编辑器的登记方式（脚本文件 + 数据库索引），需要先搞清索引存在哪
2. 用真实硬件输入设备（不在本会话能力范围内）

前 1 条下一轮可以继续查：数据库对 `UserSpecific\*.xscr` 的登记位置（可能是
`Vision-X-Masterconfig` 的 datastore 列表，或 `AuditTrail\Data` 里的配对记录）。

## 18. 第 15 轮：文件层覆盖被数据库拒绝（③ 的最后一条非 GUI 路也否证）

### 18.1 关键发现：`Save` 会真的落盘

`File → New → Script` 建的空脚本，**选中该标签后** `Save`（AutomationId `ApplyButton`）
才由禁用变可用；点它会在 `DataBase\UserSpecific\` 生成
`94a14ede-a1b1-47fc-b317-ca155ca89d78.xscr`（3214 字节，`ObjectName=NewScript-13`）。

### 18.2 覆盖试验（失败）

把我们的 `_dev_test.xscr`（5 条语句）改名/改 Guid 后覆盖该文件（26194 字节），
两种时机都试过：

| 时机 | 结果 |
|---|---|
| 软件运行时覆盖 | `File → Open → Script` 里 **找不到** `NewScript-13` |
| 强制结束进程 → 覆盖 → 重启 | 重启后**仍找不到**（0 个匹配） |

文件本身还在磁盘上（26194 字节），但**数据库不认它了** —— 说明
`DataBase\UserSpecific\*.xscr` **不是权威来源**，条目由 datastore 索引，
内容被替换后索引失配即被丢弃。（两个不同脚本的 `<Checksum>` 完全相同，
说明校验和不是内容哈希，排除"校验不过"这个解释。）

（已把该文件删除，`UserSpecific` 下回到 71 个，不留脏数据。）

### 18.3 ③ 的结论

要在软件里加载我们的 `.gwl` / `.dev.xscr`，**只能**通过脚本编辑器手工添加语句；
而这一版 WPF 编辑器的拖放**不接受任何合成输入**（`mouse_event` / `SendInput` 都试过，
命令项也没有可 Invoke 的 UIA Pattern）。三条非 GUI 路径（文件关联、数据库导入、
直接覆盖已登记文件）**全部否证**。

## 19. 3D 观感打磨（P0–P4）实做记录

改的都是 `web/viewer.html`（three.js 端），数据侧只加了 `tools/mesh_part_colors.py`。

| 阶段 | 做了什么 | 结论 |
|---|---|---|
| **P0** 打底 | 背景改灰 `#d7dbe0`、材质 `Lambert → Standard`、环境光+主光+补光、开 shadowMap(2048)、ACES 色调映射、加地面接影 | 观感提升最大的一步：从"黑底纸模"变成有空间感的模型 |
| **P1** 颜色 | `.xmsh` 的 `parts[]` 三角范围 + `mesh_colors.json` 同 index 的 diffuse → `assets/meshes/_parts.json`（317 文件 / 6512 段 / 187 KB），viewer 用 `geometry.addGroup()` + 材质数组逐段上色 | 出现了青色枪头、红色标记、刻度数字等真实细节 |
| **P2** 过程 | 8 根枪头（沿 **Y** 排，9 mm 间距）、液柱随 `liquid_mm` 升降、当前孔高亮框、底部步骤字幕 | 光看画面就知道在第几步、在吸还是在放 |
| **P3** 界面 | 播放/暂停（空格）、逐帧（方向键）、0.25–4× 速度、正视/俯视/等轴/跟随、HUD 折叠 | 打开就能自己播 |
| **P4** 美化 | 按用途分 PBR 参数（塑料/金属/玻璃）、程序化环境贴图、边缘光 | **环境贴图实测是负收益**，改为 `?env=1` 可选 |

### 19.1 P1 的关键坑：三角偏移是"筛前"编号

`parts[].triangle_offset` 是**剔除退化面之前**的编号，而 `.bin` 里是**剔除之后**重新打包的三角形。
直接用会让颜色整片错位。正确做法是按 part 顺序用 `real_triangles` **累加**，
并验证 `Σreal_triangles == triangle_count`（317 个文件全部成立）。

另外：**没有颜色的部件不能跳过**。three.js 的 `addGroup` 只渲染被 group 覆盖的三角形，
留空洞那些面会**直接消失**。补兜底灰后，15 段连续覆盖 44 个三角形，零间隙。

### 19.2 P2 的坑：LiHa 8 通道沿 Y 不沿 X

96 孔板的 A–H 是**行**，沿 Y 走。第一版按 X 排，枪头就横在板外面。

### 19.3 P3 的两个坑

- 播放用 `setTimeout` 会被后台节流到 ~1 Hz（实测 2.5 秒只走 3 帧），改 `requestAnimationFrame` + 时间累积
- 俯视角度**不能正对下方**：极角 = 0 是 OrbitControls 的奇异点，相机会被弹开。改成 `(0.16, -0.13, 1)`

### 19.4 P4 的结论：环境贴图不要默认开

场景里绝大多数件本身是浅灰（0.72–0.90），加 IBL 后漫反射整体抬高，
**明暗对比被冲淡、画面发白**，与"像软件"相反。实测对比后改为默认关、`?env=1` 才开；
同时把金属 `metalness` 从 0.85 降到 0.30（无 env 时高 metalness 会发黑）。

### 19.5 反复踩到的同一类坑：JS 错误不显眼

- P0：变量名 `sc` 与场景对象冲突 → 整页不渲染
- P2：`evNow` 在声明前使用（TDZ）→ `apply()` 静默中断，高亮框一直不显示

两次都是"页面照旧画上一帧、看着像功能没做"。**改完必须读一次对象状态**（`visible` / `scale`），
不能只靠截图判断。

### 19.6 逐条验收核对（第 7 轮）

| 阶段 | 原定验收 | 实际 | 证据 |
|---|---|---|---|
| P0 | 画面有明暗过渡、手臂在台面有投影 | ✅ 达成 | `out/p0_test3.png` 可见投影与层次 |
| P1 | 吸头盒是亮黄、槽是绿、导轨是金属灰 | ⚠️ **部分**：导轨有金属参数；盒体与槽在软件材质里**本来就是灰** | 台面 946 个色段中**只有 226 个（24%）有彩度**，76% 是灰/近灰；`QC_FCA 200ul` 盒体 37 段全是 (0.42,0.42,0.42) |
| P2 | 光看画面就知道在吸还是放 | ✅ 达成 | 字幕 + 8 根枪头 + 蓝色液柱 + 按孔高亮框（9×72mm） |
| P3 | 一进来就能自己播 | ✅ 达成 | 播放/逐帧/速度/视角/跟随/HUD 折叠 |
| P4 | PBR 分材质、环境反射、接触阴影、边缘光 | ⚠️ 分材质 ✅、边缘光 ✅；**环境反射实测负收益默认关**（`?env=1` 可选）；接触阴影未做（平行光阴影已有，叠加会更脏） | 四组参数对比见 §19.4 |

**关于"亮黄"这条**：早先看到的"黄"来自按面板亮度自己标定的调色板（`#FFCC00`），
不是软件材质色。改用真实材质色后盒子是灰的 —— 这是**数据的真相**，不是回归。
需要更跳的颜色可加 `?color=boost`（把有彩度的件饱和度 ×2，灰件不变）。

### 19.7 四档对比图

`out/stages_all.png`：BEFORE（黑底平光）→ P0（材质+光照+阴影）→ P1（按部件真实色）→ P4（PBR 分材质+边缘光+boost）。

### 19.8 P1 验收的两种解读都给出来了（第 8 轮）

"吸头盒是亮黄、槽是绿"这条验收，与"颜色必须来自软件材质"是冲突的：
软件里这些件 76% 无彩度，盒子实测 37 段全是灰。

解法：做成**两个模式**，不牺牲任何一边。

| 模式 | URL | 颜色来源 | 适用 |
|---|---|---|---|
| 默认 | 不带参数 | 软件 `Material3D` 真实色 | "像软件"、截图对照 |
| `boost` | `?color=boost` | 真实色，但有彩度的件饱和度 ×2 | 稍微提神 |
| **`semantic`** | `?color=semantic` | **按用途染色**：枪头盒=琥珀黄、废液=绿、槽=青、板=冷白；**只替换无彩度的件**，红标记/青枪头保留真实 | 演示、汇报、一眼看懂 |

`semantic` 的关键设计：**只改灰件**。所以它既能给出验收要的"亮黄"，又不会把软件里本来有颜色的部件（红色三角、青色枪头）涂错。

对比图 `out/p1_color_compare.png`。

### 19.9 接触阴影：做了，实测变脏，改为默认关

按计划实现了"耗材底部径向渐变暗斑"（`CanvasTexture` + `PlaneGeometry`），
建出来 **1940 个面片**（`boxByLabel` 里连手臂零件一起算了），叠加后透明累加，
画面左半直接糊成一片黑（`out/p4_contact2.png`）。

结论与最初判断一致：**这个场景不该加接触阴影**。
- 耗材都坐在载架上，底部不是地面，贴地暗斑没有物理意义
- 面片互相重叠 → 透明度累加 → 发黑
- 平行光阴影已经给了"落点"

保留为 `?contact=1`，默认关闭。改默认后画面恢复（`out/p4_no_contact.png`）。

### 19.10 最终开关一览

| 参数 | 默认 | 作用 |
|---|---|---|
| `?color=semantic` | 关 | 语义配色（枪头盒亮黄、废液绿、槽青），只替换无彩度件 |
| `?color=boost` | 关 | 真实色 + 有彩度件饱和度 ×2 |
| `?env=1` | 关 | 环境贴图（实测冲淡对比，默认不开） |
| `?contact=1` | 关 | 接触阴影（实测变脏，默认不开） |
| `?theme=dark` | 关 | 深色背景（改造前的风格） |
| `?frame=N` | 0 | 直接定位到第 N 帧 |

## 20. 查看器二轮整改（作业视角 / 视角操作）

### 20.1 第一步：作业视角（为什么必须做）

默认相机来自软件 `.xscr`：`vPos(989.5,303,2745) vLook(0,0,-1)`，是**正俯视 + 2745mm 远**。
实测同一帧里 7.2mm 的液柱只占 **0.3 像素** —— 等于看不见，这才是"看不清移液过程"的真正原因，
不是材质或光照问题。

新增「作业」按钮：相机贴在吸头后方（方向保持 后方260 / 侧上150 的比例），视线钉在吸头尖端，
播放时自动跟拍。**距离按窗口高度自适应**：

```
实测标定  k = 液柱像素 × 距离 = 4408（H=800）
目标 16px  →  dist = k × (H/800) / 16
```

| 窗口 | 液柱像素 |
|---|---|
| 1280×720 | 16.1 |
| 1500×800 | 16.1 |
| 1920×1080 | 16.0 |

写死距离会翻车：380mm 时大窗口刚好，小窗口只有 11.6px。

**一次失败的尝试**：为了让手臂下段入镜，把视线中心抬到吸头上方 45mm → 液柱掉到 11.4px。
7mm 的液柱和 200mm 外的手臂，在 35° 视野里没法同时"看清"。最后靠**拉远 + 自适应**才两全。

### 20.2 第二步：视角操作

**极角限制**（Z-up 场景的根因）：

```js
controls.minPolarAngle = 0.14;          // 8°
controls.maxPolarAngle = Math.PI * 0.86; // 154.8°
```

验证（把相机强行放到三个极端方向，读回实际极角）：

| 拖向 | 期望 | 实际 |
|---|---|---|
| 正上方 (0°) | 被挡 | **8.0°** |
| 正下方 (180°) | 被挡 | **154.8°** |
| 水平 (90°) | 正常 | 90.0° |

到不了 0°/180° 这两个 lookAt 退化点，画面就不会翻转。

**双击定位**：`Raycaster` 拾取 → 取该物体（优先按耗材 label 取整件）的包围盒 → 飞到跟前，
目标"最大边占画面 55%"。实测：

```
dblclick(700,380) -> arm_cga_CgaVx/...      fracH 0.553
dblclick(980,400) -> QC_4 FCA DiTi Nest     fracH 0.546
```

**关于"水平拖动锁世界 X"**：Z-up 场景里 OrbitControls 的水平拖动本来就是绕世界 Z 轴
（改变方位角），不需要额外改；用户感到"绕错轴"的根因就是上面的极角翻转，已修。

## 21. 第三、四步：穿模核查与细节

### 21.1 "手臂穿台面"——数据核查的结论：不成立

| 量 | 数值 |
|---|---|
| 孔板底面 Z | 7.0 mm |
| 孔板高 | 16.0 mm |
| **孔板顶面 Z** | **23.0 mm** |
| `aspirate` 吸头尖端 z | 16.8 mm → 顶面下 **6.2 mm**（在孔内） |
| `dispense` 吸头尖端 z | 7.5 mm → 顶面下 **15.5 mm**（贴孔底） |

吸头最低到 7.5 mm，而台面在 0 附近 —— **根本没有穿到台面以下**。
6.2 / 15.5 mm 都是正常入孔深度。**不是数据错，也不是锚点错。**

### 21.2 真正错的是高亮框的孔位常量

原用 `WELL_X0=9.0 / WELL_Y0=6.75`（估的），SBS 标准应为 **14.38 / 9.00**：

```
板左边缘 395.4 + 14.38 = 409.78
时间轴吸头锚点          = 409.73      差 0.05 mm  ← 完全吻合，证明锚点就是 A1 孔中心
旧常量推出的 A1 X        = 404.4       偏 5.38 mm  ← 框没套住孔，看着像穿模
```

修正后高亮框中心 X=410、覆盖 A1–H1 共 72mm 高，与锚点一致。

### 21.3 多余大面板

识别条件：**最薄 <25mm 且最长 >180mm**，不限 arm（台面载架的挡板同样挡视线）。
实测命中 **396 件**，默认隐藏，`?panels=1` 全显示。

**踩的坑**：x3d 零件是**米制**（配 `n.scale` 放大），第一版直接用毫米阈值比，
0.2 永远不满足 >200，一片都识别不出来。必须 `尺寸 × n.scale` 换成毫米再判。

风险：这 396 件没有语义名，按几何形状判断**可能混有真实零件**。所以保留开关。

### 21.4 相机防钻模

`controls.minDistance = 40`，配合已有近裁剪面，进不了模型内部。

### 21.5 细节：阴影

| 参数 | 改前 | 改后 |
|---|---|---|
| shadowMap | 2048² | **3072²** |
| shadow.bias | -0.0009 | **-0.0004** |
| normalBias | 2.5 mm | **1.6 mm** |

bias 过大是"漏光/边缘发虚"的主因。对比图 `out/s4_compare.png`（同相机、只改这三项参数）：
AFTER 的阴影边缘更连续，块状台阶明显减少。

材质另加一档 **dark**（三通道都 <0.18 的件走 roughness 0.92），避免黑色件反光发灰。

## 22. 数字孪生化改造（UI 风格）

用户要求把 CAD 风改成"明亮、通透、无遮挡"的 UI 风，参考工业仿真软件。

### 22.1 结构做减法

| 目标 | 做法 | 依据 |
|---|---|---|
| 左右大立柱 | 按 label 隐藏 | `FrameSideWallLeft/Right`（90×778×842） |
| 背部/顶部挡板 | 薄大判断：最薄<25mm 且最长>180mm **且 z>100** | 只清高处外壳，台面载架不动 |
| 手臂大件 | >250mm 隐藏；140–250mm 半透明(0.22) | 保留导轨与末端，不挡视线 |
| 必须保留 | 台面/载架/耗材/导轨/末端 | 不动 |

**一次误判**：曾把"z 高的小零件"当成待清理的悬空垃圾。查数据后发现
**z>200 的节点一个也没有** —— 那些是手臂的导轨和 Z 轴滑块，正是要求保留的东西。

### 22.2 色彩重构

| 层 | 颜色（UI 风格） |
|---|---|
| 底座/导轨 | `#F0F2F5` 近白 |
| 载架 | `#C7CFDB` 浅灰 |
| 吸头盒 | `#FFC73D` 明黄 |
| 孔板 | `#9154DE` 紫 |
| 废液 | `#52C21A` 绿 |
| 槽 | 青 |
| 手臂 | `#575B66` 深灰 |

`?style=classic` 可回到软件真实材质色。

### 22.3 去阴影

`renderer.shadowMap.enabled = false`（`?soft=0` 可恢复）。照明改成无影灯：
环境光 0.62 + 半球光 0.52 + 方向光 0.28 + 补光 0.12。

**AO 做不了**：SSAO 需要 `EffectComposer`/`SSAOPass`，本项目 `web/vendor/` 只有
three 本体和 OrbitControls，没有后处理插件。现在的立体感只靠半球光的上下渐变。

### 22.4 视角

默认相机改成 45° 等距（`?cam=software` 可回到软件 .xscr 机位）。
取景对准**台面**（Z=50）而不是包围盒中心 —— 隐藏立柱后盒中心会飘。
距离系数从 0.72 调到 0.58：0.72 时台面只占画面下三分之一。

**方向踩的坑**：一度把 `r` 从 0.62 调到 0.95 想"拉近"，结果相机更远
（`dist = r / tan(fov/2) × 系数`，r 越大越远）。真正该改的是系数。

### 22.5 未完成

- **刻度尺强化**：底座前沿网格编号（1–72）要"白底+黑字加粗"，需要单独识别那块斜面，
  没做
- **AO**：缺后处理插件

### 22.6 刻度尺（第 4 步补完）

原模型的网格编号认不出独立几何：`Base Unit` 是一个 mesh 带 10 个 part、26450 三角面，
无法定位"哪部分是数字"，所以没法给数字单独换色。

做法改成**自绘覆盖层**：`CanvasTexture` 画白底 + 黑色加粗数字 1..72，
贴到台面前沿的 `PlaneGeometry`（宽 1980 = 台面实际宽，不用包围盒——盒里混了台面外的件）。
`?ruler=0` 可关。

位置试了三版：
1. `box.min.y - 1.5` → 悬空在底座外面
2. `box.min.y + 18` → 还是偏前，且比台面宽（盒含台面外的件）
3. 固定 `(990, 10, 7)` → 贴住前缘、宽度对齐、不被底座边遮住

### 22.7 AO：不用插件，用世界法线做方向性遮蔽

真正的 SSAO 需要 `EffectComposer` + `SSAOPass`（vendor 里没有）。
改用手写 shader 注入，零依赖：

```glsl
// 顶点阶段把世界法线传出去
vWNO = normalize(mat3(modelMatrix) * objectNormal);
// 片元阶段按"朝下程度"压暗
float _ao = mix(0.66, 1.0, smoothstep(-0.90, 0.10, vWNO.z));
gl_FragColor.rgb *= _ao;
```

用 `material.onBeforeCompile` 注入，在 `hexToMat` 里统一挂上。

**效果**（`out/u_ao_compare.png`）：朝下的面、底面、遮挡处自然变暗，
朝上的面保持亮 —— 物件之间有了分界，不再是"每个面一个亮度"的纸片感。
无闪烁、无额外渲染 pass、零性能成本。

**局限（要说清楚）**：
- 这是**方向性遮蔽**，不是真正的"缝隙暗角"。真正的 AO 会按周围几何的遮挡积分，
  这里只看单个面的朝向。所以两个平行贴合的板之间**不会**出现接触暗线。
- 要真正的缝隙暗角，还是得引 `SSAOPass`。
