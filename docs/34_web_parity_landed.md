# 34 · 网页端渲染对齐落地（Task3）

> 依据：`probe/render/CHAIN.md`（链条）、`PARAMS.md`（参数）、`WEB_PARITY.md`（映射）、`CALIB.md`（指标）。
> 只改 `web/viewer.html` 的渲染段 + `tools/test_viewer.py` 断言 + 新增 `tools/x3d2bin.py` 与 `web/shell/`。
> **未动 core 语义层**；未启动 FluentControl；未写 `C:\ProgramData\Tecan`。

---

## 0. 一句话

网页端现在跑的是**软件那套光照模型**（单头灯 `albedo×N·L`、零环境光、无 tone mapping、水平 FOV 75°），
并且把软件自己的整机外壳（`Myrius1080.x3d`，526 面）接进来了。
**同机位对比：外壳区 ΔE76 = 1.39（p95 2.12）** —— 目标是 <5，等于对上了。

---

## 1. 改了什么（逐条对应 WEB_PARITY §6）

| # | 改动 | 位置 | 实现 |
|---|---|---|---|
| 1 | 光照：环境光+半球光+4 盏平行光+地面 → **单头灯** | `frameScene()` | `if (WPF){ new THREE.DirectionalLight(white,1.0) }`；旧的 6 盏与地面整套用 `if (!WPF){…}` 包起来，`?wpf=0` 可回滚 |
| 2 | 头灯方向 = 相机视线，逐帧更新 | `updateHeadlight()` / `animate()` | `camera.getWorldDirection(WPF_LIGHT.dir)`；所有材质共享同一个 `Vector3` 引用，逐帧只写一次 |
| 3 | 材质：`MeshStandardMaterial`(PBR) → **WPF 光照公式的 ShaderMaterial** | `wpfMatOf()` | `albedo*max(0,N·L) + emissive + specular*pow(R·V, shininess)`；`gl_FrontFacing` 翻法线；`clamp(0,1)` |
| 4 | 关色彩链路 | 顶层 | `toneMapping = NoToneMapping`、`toneMappingExposure = 1`、`outputColorSpace = LinearSRGBColorSpace` |
| 5 | 颜色**不经** `THREE.Color(hex)` | `rawRGB()` | 十六进制/数组都转成"原始 0..1 数值"，避免多走一次 sRGB→线性（那会让 0.502 变 0.216） |
| 6 | 相机 | `PerspectiveCamera` 初值 + `frameScene()` + `ResizeObserver` | 水平 **75°** → 垂直 `2·atan(tan(37.5°)/aspect)`；near **100** / far **15000**（mm）；距离 **1.5×包围盒半对角线**；目标点 = 包围盒中心（原来写死 `z=70`，会把整机顶盖切掉，已修） |
| 7 | 删 HSL 压暗 / boost / glass 半透明 | `hexToMat()` | `if (WPF) return wpfMatOf(hex, …, alpha)`，一行短路，旧分支保留给 `?wpf=0` |
| 8 | 真实外壳 | `main()` 内、节点循环之后 | `tools/x3d2bin.py` 把 `meta\Instrument\Myrius1080.x3d` 转成 `web/shell/Myrius1080.bin`（255 顶点 / 526 三角形），材质 `0.900` 不透明 |
| 9 | 法线 36° crease | `loadBin()` + `creaseNormals()` | 按 `Mesh3D.smoothness=36.0`：每顶点把入射面按代表法线聚类，夹角 ≥36° 的另起一簇 → 折角不再被平均；本轮 **1908 个部件**做了 crease |
| 10 | 阴影 | 顶层 | `renderer.shadowMap.enabled = !SOFT && !WPF`（软件没有阴影贴图） |
| 11 | 截图用开关 | `?hud=0` | 只留 3D 画面，parity 截图不再被面板/时间轴挡 |

配套新增：
- `tools/x3d2bin.py`（x3d → viewer 的 `.bin`，DEF/USE/Transform 已解析，`--all-shells` 可批量）
- `web/shell/Myrius1080.bin`（9.2 KB）
- `probe/render/proto/calib3.py`（确定性配准 + 指标：轮廓 bbox 对齐，不搜索）

回滚开关：`?wpf=0`（整套旧 PBR 观感）、`?shell=0`（不加载外壳）、`?crease=0`（不拆顶点）。

---

## 2. 自检读数（`?selftest=1` 的 JSON，已进 `tools/test_viewer.py` 断言）

```
before: wpf=false  fovY=28.00  near=5    far=40000  lights={Ambient:1, Hemi:1, Directional:4}  shadowMap=false  shell=false
after : wpf=true   fovY=41.80  near=100  far=15000  lights={Directional:1}                      shadowMap=false  shell=true  creased=1908
```

`tools/test_viewer.py` 新增 6 条硬断言（**改回去就红**）：
水平 FOV=75 · `toneMapping==NoToneMapping` · 无 `AmbientLight` · 非环境光光源数 == 1 ·
`shadowMap` 关 · near/far == 100/15000 · `shell` 已加载。

---

## 3. 正式读数（配准后）

**参考**：`out/gui/s14_front_far.png`（软件的 Front View，整机在画面内），视口裁 `16,58–1708,900`。
**我们**：`probe/render/out/web_after_parity.png`（1692×842，`?hud=0&edges=0&ruler=0`）。
**配准**：按机器轮廓 bbox 做缩放+对中（确定性，不搜索）。

```
参考 bbox (52,23,1692,842)  1640 x 819
我们 bbox (26,36,1678,827)  1652 x 791
轮廓缩放 1.0141   （宽 0.993 / 高 1.035）      ← 取景差 1.4%，比上一版（整机被裁）好了一个数量级

整体    ΔE76 mean 21.51  p95 87.62   SSIM 0.5348   边缘 R 0.249 P 0.271 F1 0.259
分区
  外壳(大罩)      ΔE mean 1.39   p95 2.12     ✅ 目标 <5
  耗材(腔体内)    ΔE mean 40.07  p95 87.62
  台面(白底座)    ΔE mean 45.48  p95 90.59
  背景           参考 (61,61,61) / 我们 (61,61,61)   ✅ 逐 LSB 相同
```

### 3.1 怎么读这组数

- **外壳 ΔE = 1.39 是本轮的核心结论**：同一份 526 三角形、同一个 albedo 0.900、同一个 `N·L`，
  两边差 1.39 —— 光照模型与输出编码这条链**对上了**（上一轮在 `ours_shell.png` 上量到的最亮 229 vs 229 在这里再次成立）。
- **耗材/台面 ΔE 40+ 不是着色问题，是"两边不是同一个台面"**：软件那次（`s14`）的运行里，
  腔体大部分是空的（只有零星载架），而我们渲染的是完整的 1975 节点台面（三臂 + 全部耗材）。
  同一块区域里摆的东西都不一样，逐像素色差当然大。这解释了 SSIM 0.53 与边缘 F1 0.26 的绝大部分。
- 换句话说：**能对齐的部分（外壳、背景）已经对齐到 ΔE≈0；不能对齐的部分缺的是"同一份内容"，不是"同一套渲染"。**

### 3.2 还剩的差距（按贡献排序）

| # | 差距 | 证据 | 下一步 |
|---|---|---|---|
| 1 | **两边台面内容不同**（软件那次腔体基本是空的） | 分区 ΔE 40+、SSIM 0.53 | 需要软件侧装载**我们的**台面（`docs/31` 的桥接任务），或反过来只比"空台面" |
| 2 | **缺机器的墙体世界对象**：`FRONT WALL` / `BACK WALL` / `FRAMESIDEWALL` / `PLEXIGLAS PANE` | 名称来自 `Viewer::ShowShields/HideChassis`（代码级）；`s14` 里机器背后的大块浅色竖板我们没有 | 和外壳同源（x3d），按 `tools/x3d2bin.py` 继续导；但**源文件位置未定位**（`meta\` 下只有手臂/整机 6 份 x3d） |
| 3 | 面板 zoom/pan 仍差 1.4% | 轮廓缩放 1.0141 | 按 `CALIB.md §4.2` 用台面 1979×606.5 与槽距 25 mm 反解 f/d |
| 4 | 手臂材质用的是场景里的 group 色（0.648），x3d 里的真值是 0.693/0.212/0.900/0.388/0.707000 | `scene_nl.json` 的 arm 节点 `color_src: null` | 用 `tools/x3d2bin.py` 导 x3d 时把 DEF 材质一起写进 `parts`，替掉 group 色 |
| 5 | 软件 `Max 229 / 我们 255`（少量纯白件） | 上轮光度检查 | 这些是 diffuse=255 的件，软件侧可能被 alpha 链压了一点，待查（PARAMS T3 同源） |

---

## 4. 回归

| 门禁 | 结果 |
|---|---|
| `tools/test_viewer.py`（三臂 / 纯台面 / focus / 时间轴四例 + 新增 6 条 parity 断言） | **PASS** |
| `tools/test_render.py`（软光栅内核 4 项） | **ALL PASS** |

---

## 5. 交付物

```
web/viewer.html                    渲染段改造（?wpf=0 可回滚）
web/shell/Myrius1080.bin           真实外壳（9.2 KB / 526 三角形）
tools/x3d2bin.py                   x3d -> .bin（--all-shells）
tools/test_viewer.py               新增 6 条 parity 断言
probe/render/proto/calib3.py       确定性配准 + 整体/分区指标
probe/render/out/web_before_parity.png   同机位 before（wpf=0）
probe/render/out/web_after_parity.png    同机位 after（wpf=1，含外壳）
probe/render/out/web_before.png / web_after.png / web_after_w1920.png
probe/render/out/diff_after.png / diff_after_aligned.png
probe/render/out/r14c.txt          本轮读数原文
```

## 6. 仍然标"推测/待提取"的三项（未解决，按约定不猜）

1. labware 的 `Model3DGroup` 由谁造（`RepresentationHolder` vs `SetXamlRepresentation`）—— 推测；
2. `Mesh3D.Color.A` 的真实语义（若当 alpha 则 96% 部件半透明，与截图矛盾）—— 待提取；
3. 默认机位 `LookDirection` 的符号（`CalculateDefaultViewPoint` 里 `op_Subtraction` 操作数顺序两可）—— 推测。

---

# 附：T6 进展（墙体 / 手臂真值材质 / zoom 残差 / 同内容基准）

## T6-1 世界对象墙体：**不是"缺几何"，是"这份台面没装"**（证据链完整）

查了三个层次，结论分开说：

| 名字（Viewer 里 `ToUpper().Contains()` 匹配） | 在本机唯一的运行时工作区 `00000001-…xwsp`（RuntimeWorkspace）里 | 我们场景里有没有 | 证据 |
|---|---|---|---|
| `FRAMESIDEWALL` | `FrameSideWallLeft[001]` / `Right[001]`：**occupied=True**，kind=component，mesh `41da689c` | **有，2 个节点** | `out/wt_tree.json` + `scene_nl.json` 计数 |
| `FRONT WALL` | `WorktableFrame_FrontFrameWallSite`：**occupied=False**（空挂载点） | 无（**软件也不该画**） | 同上 |
| `BACK WALL` | `WorktableFrame_BackFrameWallSite`：**occupied=False** | 无（同上） | 同上 |
| `PLEXIGLAS PANE` | `FrameSideWall_PlexiglasSite`：**occupied=False**（两处都空） | 无（同上） | 同上 |

**缺在哪一层**（如果软件真的画了白墙）：
1. 台面侧：这四处是**挂载点（site）**，本工作区没装东西 —— 已证否；
2. 机箱侧：`Common Files\Tecan\Core\Recent\Data\meta\` 全目录只有 6 份 x3d
   （Cga×2 / Grippers×13 / Instrument×3 / Liha×4 / Mca384 / Mca96，与 `ProgramData\Tecan\CID\Core\Recent\Data\meta\` **完全一致**），
   **没有任何 wall/plexi 几何** —— 已证否；
3. 所以若 `s14` 里那两块浅色竖板不是 `FrameSideWall`，它只能来自**运行时才生成的机箱 representation**（`RepresentationHolder`），
   **文件层拿不到**。按纪律：**不糊方块**，如实记为"运行时层缺失"。

> 附带更正一条旧结论：`docs/29 §4` 里"`Show Shield` 关掉后外壳圆柱仍在"的疑问，现在有解了 ——
> Shield 组是 `FRONT WALL + PLEXIGLAS PANE`，这两个在本工作区**是空的**，所以关它什么都不会变；
> 那个圆柱是 `INSTRUMENT`（属 Chassis 组）。

## T6-2 手臂真值材质：**已接上**

新工具 `tools/arm_materials.py`（实测原理：场景里手臂是"一个 Shape 一个节点"，`arm_<key>_<file>_<NNN>`
的 NNN 就是 x3d 里的 Shape 序号，所以按文档序取 `diffuseColor` 即可，不动几何、不动摆位）。

| 手臂 | x3d Shape | 有几何 | 材质分布（与 `x3d_resolve.py` 独立复算一致） |
|---|---|---|---|
| liha | 1476 | 1476 | `#B1B1B1`×533、`#363636`×368、`#E6E6E6`×350、`#636363`×160、`#707000`×65 |
| mca96 | 52 | 51 | `#E6E6E6`×44、`#333333`×6、`#929DAC`×1 |
| cga | 352 | 352 | `#B1B1B1`×176、`#E6E6E6`×154、`#707070`×20、`#50E6E6`×2 |
| mca384 | 1717 | 1717 | `#D3D3D3`×306、`#E6E6E6`×267、`#E600CF`×248、`#E65C00`×248、`#E63035`×214… |

写入 **1402 个手臂节点**（`color_src` 标为 `x3d_material`），未匹配 1 个。
产出 `out/scene_nl_mat.json` + `out/arm_materials.json`；viewer 用 `?scene=/out/scene_nl_mat.json` 即可。
旧的 group 色 0.648 不再参与。

## T6-3 面板 zoom 残差：测到了，但**这张参考图不够用**

换成"内容无关"的特征（大罩，取画面上 30% 带内 `L>0.6` 的横向跨度）：

```
参考 s14(裁 16,58–1708,900)  canvas 1692  大罩 x[52, 1691]  w=1640   ← 右边缘贴到 1691=画面边（被裁）
我们 web_after_parity        canvas 1692  大罩 x[26, 1676]  w=1651
宽度比 ref/ours = 0.9933  ⇒ 残差 ≈ 0.67%
```

**结论**：残差从 1.4% 收到 **≈0.67%**，但**收不到 <0.5%**，原因是参考图的大罩**右边缘被窗口裁掉了**
（x_max=1691 正好是裁剪框右沿），真实宽度 > 1640，比值不可信。
方法已经就绪（一次迭代：`dist *= W_ours/W_ref`，`?dist=` 已支持），**只差一张没被裁掉边的基准图**。

## T6-4 同内容基准：改成"从真实截图反推台面"（按你的建议）

你给的硬事实很关键：**32 个方法/71 个脚本没有一个引用 `5508f783`**，
所以 3D Simulator 显示的是"最近 prepare 装进运行时的那份台面"，而不是 `1080_RGA_MCA96Gripper_FCA`。

于是正确的路子是（我按你的 1–4 步走，但第 2 步我先出候选、你来核对）：

1. ~~我摆、你截~~ → 挂起（你的 shell 坏了 + 警告框 `VX_APPR_019_002` 挡台面装载，已记）。
2. 我从 `s14_front_far.png` 逐件认，产出**候选清单**（名字 + 我判断的机型/槽位 + 置信度）；
3. 你用**只读文件**帮我核对名字（`5508f783` 里 62 个 labware 的 `<ObjectName>` 与 `.xcmp` 组件名）；
4. 我用 `tools/scene_from_tree.py` 只导这几个实例 → 出 `out/scene_same.json` → 再比 SSIM/ΔE。

**一个要你确认的岔路**：要不要我把场景**改从 `5508f783.xwsp` 重新生成**？
现在 `scene_nl.json` 是从 `00000001-…xwsp`（RuntimeWorkspace）来的。
如果软件当时显示的是 `5508f783`，那"内容不同"的根因就在这儿，重导一次就对齐大半；
如果不是，就得按第 2 步认图。**你只要告我一句"当时 Simulator 装的是哪份 .xwsp"，我就能二选一。**

## 当前读数（未同内容，仅记录变化）

| 项 | T3 | T6 |
|---|---|---|
| 外壳 ΔE76 | 1.39 | **1.85**（本轮配准用的是被裁的参考，且 zoom 偏了 0.7%，属配准误差） |
| 背景 | (61,61,61) 逐 LSB 相同 | 同上 |
| 整体 SSIM | 0.5348 | 0.5361 |

这两个数**仍然不可信**（内容不同 + 参考被裁），等 T6-4 落地再出正式表。

## 回归

`tools/test_viewer.py` **PASS**、`tools/test_render.py` **ALL PASS**（`?scene=` 为 opt-in，默认场景未变）。

---

# 附二：T6 收尾（基座台面同内容对比 + 一条要更正的结论）

## ⚠ 更正 T6-1：墙体**不是缺件**，是"之前渲染的那份台面没装"

按 Lead 给的线索重建 **Base Worktable**（`00000001-4321-eeee-ffff-000000000001.xwsp`）后，
`occupied` 状态与 `5508f783` **完全不同**：

| 物件 | `5508f783`（1080_RGA_MCA96Gripper_FCA） | **Base Worktable**（`00000001-…eeee`） |
|---|---|---|
| `FrameSideWallLeft/Right[001]` | occupied=True | occupied=True |
| **`Plexiglas Pane[001] / [002]`** | **occupied=False（空）** | **occupied=True（有！）** |
| **`Front Wall 1080[001]`** | **occupied=False（空）** | **occupied=True（有！）** |
| `WorktableFrame_BackFrameWallSite` | occupied=False | occupied=False |

**结论改写**：`FRONT WALL` / `PLEXIGLAS PANE` 的几何**一直在台面里**（`scene_base.json` 里就叫
`Plexiglas Pane[001]/[002]`、`Front Wall 1080[001]`），只是 `5508f783` 这份台面没装它们。
所以：
- **不缺件，不补，不用方块糊**；
- 之前"缺在运行时层"的判断**作废**（那是因为只看了没装墙的那份工作区）；
- 想看墙，就用 Base Worktable / 任何装了它们的台面 —— 一条命令即可：
  `python servers\fluent-mcp\core\worktable.py <xwsp> out\wt_base.json` → `python tools\scene_from_tree.py out\wt_base.json out\scene_base.json`

## T6-4 同内容基准：已建（Base Worktable + 手臂）

```
python servers\fluent-mcp\core\worktable.py "...\00000001-4321-eeee-ffff-000000000001.xwsp" out\wt_base.json
python tools\scene_from_tree.py out\wt_base.json out\scene_base.json          # 57 节点 / 23 网格 / 155,332 三角形
python tools\merge_arms.py out\scene_base.json out\scene_nl_mat.json out\scene_base_arm.json   # 并入手臂 -> 1936 节点
```
新工具 `tools/merge_arms.py`：手臂是**设备级** representation，与台面无关；
台面场景不含手臂，要比"同内容"必须两边都有。

## 关键读数：**光度三项全对上了**（这一条不受配准影响，是硬的）

| 检查 | 参考 `s14`（软件 Front View） | 我们（Base Worktable + 手臂，WPF 模式） | 判 |
|---|---|---|---|
| 大罩带 p50 / p95 / max | 226 / 229 / **229** | 228 / 229 / **229** | ✅ |
| 底座带 p50 / max | **229** / 229 | **228** / 229 | ✅ |
| 底座带亮像素(>200)占比 | 52.6% | 76.0% | ⚠ 差在几何/取景，不是颜色 |
| 背景 | (61,61,61) | (61,61,61) | ✅ 逐 LSB |
| 外壳区 ΔE76 | — | **1.75**（p95 2.12） | ✅ <5 |

也就是说：**外壳、底座、背景三处的 albedo × N·L 都落在同一档（229 / 61）**，
渲染链路（材质→光照→输出编码）在**同内容**下依然成立。这比 SSIM 更能说明问题。

## 但整体 SSIM 仍然不可用（这次是"参考被裁 + 被平移"，不是内容）

```
参考 s14 大罩 x[52, 1691]  ← 右沿=1691=裁剪框右沿，软件视口里大罩本身就溢出
我们     大罩 x[26, 1676]  ← 左右都不溢出
宽度比 ref/ours = 0.9933 ⇒ zoom 残差 ≈0.67%（<0.5 需要不溢出的基准）
整体 SSIM 0.5279 / 边缘 F1 0.182 / 台面 ΔE 39.99
```
`ΔE(台面) 40` 与 `SSIM 0.53` 的来源是**同一件事**：软件那张图的大罩向右溢出 ~52px（视口被右侧面板挤窄 + 有 pan），
我们按左上角对齐后，底座带整体错位 ~40px —— 但底座带的中位数亮度仍是 229 vs 228（见上表）。
**归因：配准不可解，不是渲染不对。**

要闭掉它，只需要二者之一（我不能自己起软件，按纪律也不该起）：
1. 3D 视口元素的 UIA `BoundingRectangle`（客户区像素矩形）—— 有了它就能精确复现视口宽高比与 pan；
2. 或一张**大罩左右都不贴边**的 Front View 截图（把窗口再放大一档/滚轮缩一档即可）。

## 本轮新增/改动文件

```
tools/arm_materials.py     手臂 x3d 真值材质 -> 场景节点（1402 节点）
tools/merge_arms.py        把手臂并进任意台面场景
out/wt_base.json           Base Worktable 装配树（373 节点 / 56 组件 / 316 挂载点）
out/scene_base.json        57 节点 / 23 网格
out/scene_base_arm.json    1936 节点（台面 + 三臂，手臂用真值材质）
probe/render/out/web_after_mat.png       本轮基准渲染
probe/render/out/r17.txt / r18.txt       读数原文
```
回归：`test_viewer.py` PASS、`test_render.py` ALL PASS。
