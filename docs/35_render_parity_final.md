# 35 · 渲染对齐最终报告（T3 + T6 合并）

> **网页端的皮，已经和软件对到同一档灰度（229 / 61）；剩下的差异是几何取舍和贴图缺失，不是光照模型。**

一句话链条：`.xmsh`(Material3D) 与 `.x3d`(diffuseColor) 两条路都汇到 **WPF `Viewport3D`** ——
一盏白色平行光、方向 = 相机视线（头灯）、环境光为 0、**没有厂商 shader**、没有 tone mapping；
着色就是 `albedo × max(0, N·L)`。证据与反汇编工具见 `probe/render/CHAIN.md`。

---

## 一、已经证到什么（带数字）

### 1. 光度三项：材质数值 → 光照模型 → 输出编码，整条链闭合
| 检查 | 软件（`out/gui/s14_front_far.png` Front View） | 网页端（WPF 模式，Base Worktable + 三臂） | 判 |
|---|---|---|---|
| 大罩带 p50 / p95 / max | 226 / 229 / **229** | 228 / 229 / **229** | ✅ 差 ≤2/255 |
| 底座带 p50 / max | **229** / 229 | **228** / 229 | ✅ 差 1/255 |
| 背景色 | (61,61,61) | (61,61,61) | ✅ 逐 LSB 相同 |
| 外壳区 ΔE76 | — | **1.75**（p95 2.12） | ✅ 目标 <5 |

> 229 = `0.900 × 255`（外壳 x3d 的 `diffuseColor`）× `N·L=1`（头灯正对处）。
> 这条同时判死了"ACES + sRGB 输出"：同样的像素在旧链路会输出 ~240 / 101。

### 2. 软件的光照模型（代码级，不是猜的）
- 唯一光源 = 1 盏 `DirectionalLight`，`Color=White`，**方向每帧写成相机 LookDirection**（`Viewer::UpdateCamera`）；
- 场景里**没有 AmbientLight**，`Material3D.ambient` 也不参与 `GetWpfMaterialGroup`；
- 相机：`PerspectiveCamera`，**水平 FOV 75°**（`CalculateDefaultViewPoint` 的 `ldc.r8 75.0`），near 0.1 m / far 15 m，默认距离 1.5×包围盒半对角线；
- x3d 通路只认 `diffuseColor` + `transparency`，且透明度被乘两次 ⇒ 视觉不透明度 `(1-t)²`；
- 无 `ShaderEffect` / `Effect` / `Helix` / `DirectX` 任何字样 —— **不存在"软件自己的 shader"**。

### 3. 材质数据全部在文件里（实测，6552/6552 部件）
`Material3D` 8 字段全解出：`diffuse` 131 色、`specular` 12 种、`emissive` 3 种、
**`shininess` 0–0.6（直接当 WPF SpecularPower，不乘 100）**、`textureFile` 全空、
`transparentColor` 全黑，另有 `Mesh3D.smoothness = 36.0`（法线折角阈值）。
→ 机读版 `probe/render/params_extracted.json`。

### 4. 墙体不是缺件（一条被推翻的旧判断，留档）
`Plexiglas Pane[001]/[002]`、`Front Wall 1080[001]` 在 **Base Worktable** 里是 `occupied=True`；
在 `5508f783`（1080_RGA_MCA96Gripper_FCA）里才是空的。**几何一直在台面里**，
之前的"缺在运行时层"结论作废。

---

## 二、不可能证什么（带原因）

| 指标 | 裁定 | 原因 |
|---|---|---|
| 整体 **SSIM**（0.5279） | **N/A** | 参考图视口被右侧面板挤窄，大罩右溢出 52px；按左上角对齐后整体错位 ~40px |
| **边缘 F1**（0.182） | **N/A** | 同上 |
| 台面 / 耗材区 ΔE（40 / 41） | **N/A** | 同上；同一张图上底座带中位亮度 229 vs 228（颜色对）但亮像素占比 52.6% vs 76.0%（位置错） |
| `Model3DGroup` 由谁造 | **推测** | Simulator 不引用 Worktable 程序集，只能经 `RepresentationHolder` / `SetXamlRepresentation` 传，运行期才能证 |
| `Mesh3D.Color.A` 语义 | **待提取** | 若当 alpha 则 96% 部件半透明，与截图矛盾 |
| 默认机位 LookDirection 符号 | **推测** | `CalculateDefaultViewPoint` 里 `op_Subtraction` 操作数顺序两可 |

**恢复条件**（任一）：3D 视口 UIA `BoundingRectangle`，或一张大罩左右都不贴边的 Front View 图。
方法已就绪（`probe/render/proto/calib3.py`，一次迭代收敛），**不会为了 0.9 去改相机或调色**。

---

## 三、因此我们改了什么（全部在 `web/viewer.html`，`?wpf=0` 可整套回滚）

| # | 改动 | 开关 |
|---|---|---|
| 1 | 光照：环境光+半球+4 灯+地面 → **单头灯**（方向=相机视线，逐帧更新，共享一个 Vector3） | `?wpf=0` |
| 2 | 材质：`MeshStandardMaterial` → **WPF 光照公式的 `ShaderMaterial`**（`albedo*N·L + emissive + specular*pow(R·V,shininess)`） | `?wpf=0` |
| 3 | 色彩链：`NoToneMapping` + `exposure 1` + `LinearSRGBColorSpace`，颜色不经 `THREE.Color(hex)` | `?wpf=0` |
| 4 | 相机：水平 **75°**、near **100** / far **15000** mm、距离 **1.5×半对角线**、目标点=包围盒中心（修掉"写死 z=70 切掉顶盖"的真 bug） | — |
| 5 | 颜色：删 HSL 压暗 / boost / glass 半透明，直接吃材质值 | `?wpf=0` |
| 6 | 真实外壳：`Myrius1080.x3d` → `web/shell/Myrius1080.bin`（**526 面**，albedo 0.900 不透明） | `?shell=0` |
| 7 | 法线 **36° crease**（按 `Mesh3D.smoothness`），**1908 个部件**执行 | `?crease=0` |
| 8 | 手臂材质换 **x3d 真值**：**1402 个节点**（`tools/arm_materials.py`，`#B1B1B1/#363636/#E6E6E6/#636363/#707000`…） | — |
| 9 | 台面部件换 **Material3D.diffuse 真值**：23 网格 / 192 段全部命中（`tools/worktable_materials.py`） | — |
| 10 | 阴影关、`?hud=0` 纯净截图 | — |

新增工具：`tools/x3d2bin.py`、`tools/arm_materials.py`、`tools/worktable_materials.py`、`tools/merge_arms.py`。
新增回归断言（**改回去就红**，6 条）：水平 FOV=75 · `NoToneMapping` · 无 `AmbientLight` · 非环境光光源数=1 · `shadowMap` 关 · near/far=100/15000 · 外壳已加载。

`tools/test_viewer.py` **PASS**、`tools/test_render.py` **ALL PASS**。

---

## 四、复现（全流程）

```powershell
cd D:\RE\fluentai-ot
# 1) 参数（文件层）
python probe\render\material_extract.py --json probe\render\_materials_raw.json
python probe\render\params_merge.py
# 2) 外壳 / 手臂 / 台面 真值材质
python tools\x3d2bin.py --x3d "C:\ProgramData\Tecan\CID\Core\Recent\Data\meta\Instrument\Myrius1080.x3d" --out web\shell\Myrius1080.bin
python tools\arm_materials.py --apply
python servers\fluent-mcp\core\worktable.py "C:\ProgramData\Tecan\VisionX\DataBase\SystemSpecific\Worktable\Workspaces\00000001-4321-eeee-ffff-000000000001.xwsp" out\wt_base.json
python tools\scene_from_tree.py out\wt_base.json out\scene_base.json
python tools\worktable_materials.py --scene out\scene_base.json --out out\scene_base_mat.json
python tools\merge_arms.py out\scene_base_mat.json out\scene_nl_mat.json out\scene_base_arm_mat.json
# 3) 出图与读数
python probe\render\_shots3.py /out/scene_base_arm_mat.json
python probe\render\proto\calib3.py --ref out/gui/s14_front_far.png --ref-crop 16,58,1708,900 --ours probe/render/out/web_after_mat.png
```

## 五、剩余待办（都不影响本节结论）
1. 台面部件已换 diffuse，但 `specular/shininess` 还没接进 shader（数据已在 `params_extracted.json`，接口留好即可）；
2. SSIM/边缘 F1 等"不裁边的基准图"或"视口客户区矩形"；
3. 三项未闭环保持"推测/待提取"标记，不再投入时间。
