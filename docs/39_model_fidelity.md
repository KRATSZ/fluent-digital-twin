# 39 · 模型保真度与动作保真度（第 39 轮）

本轮的题目只有两个字：**对齐真机**。所有结论都拿"数据说"而不是"看起来对"：
网格顶点实测、`.xcmp` 字段、x3d 的 bbox 描述、以及 `tools/check_mujoco.py` 的逐帧接触。

改动只落在 `servers\`（`core/labware.py`、`core/nl.py`、`core/stage.py`、`core/worktable.py`）、
`tools\`（`check_types.py`、`check_bounds.py`、`check_mujoco.py`、`scene_from_tree.py`、
`nl2anim.py`、新增 `make_proxy_mesh.py`）与 `docs\`。`web\viewer.html` 一个字没动。

---

## 0. 一张表：改前 / 改后

| 指标 | 改前 | 改后 | 说明 |
|---|---|---|---|
| `check_types` 型号贴合 | **20/43** | **43/43** | 28 条由 `.xcmp` 真实模板判定，15 条退回 CATALOG |
| `check_bounds` 逐轴 ≤2% | 86/100 | 90/104 | 分母 +4 是 4 个 MCA96 枪头盒拿到 proxy 几何（偏差 0）；14 个超差**全部**是口径差，本轮 0 个可修 |
| MCA96 枪头盒几何 | 无（`mesh_guid` 空） | 3 个组件 / 4 个实例有 proxy 几何 | `proxy:true`，尺寸 = `.xcmp` Dimension |
| `drop_tips` 下探 z（8 通道） | 161.0（钳在槽口上方 6mm） | **71.7** | `z_clamped` → false，`z_rule` → `zmax` |
| 96 通道 `drop_tips` | 97 帧被错记成 liha（空手去丢头） | 由 mca96 执行，停在槽口 155.0 | 枪头阵列 109.6 宽 > 槽口 30，实测塞不下（§8.2） |
| `check_mujoco` | 0 穿透 | **0 穿透** | 2 套门禁产物 + 96 通道产物 + 洗针协议，四个产物都是 0 |
| `timeline_nl` 帧数 | 614 | 662 | 下探更深，多 48 帧 |
| 被压缩的运动段 | 无记录 | `motion_clips[]` 逐段记录 | 实测 2.77× / 2.62× |
| 96 通道端到端 | 无产物 | `timeline_mca96.json` 1245 帧 | arm 全 mca96，0 穿透 |
| `wash` 落点 | 落到**废液槽** z=215 | 落到**清洗站** Deep Cleaner z=18 | 见 §6 |

---

## 1. 网格尺寸偏差：14 个超差，逐个定性

`tools/check_bounds.py` 现在会给**每个**节点打根因标签（输出在 `out/bounds_check.json` 的
`cause` / `fix` / `detail.ratios` 字段）：

| cause | 含义 | 能不能修 |
|---|---|---|
| `ok` | 三轴都在 2% 内 | — |
| `unit` | 存在**统一**单位因子（1 / 1000 / 0.001 / 25.4 / 1/25.4）让三轴同时进 2% | 能用数据修 |
| `axis` | 只有再加一次 90° XY 换轴才进 2% | 能用数据修 |
| `envelope` | **每轴比值彼此不一致**（例如 X 差 2.04 倍、Y 差 1.0 倍） | 不许缩放：网格画的是另一个口径 |

### 实测：14 个超差**全部**是 `envelope`（0 个 `unit`、0 个 `axis`）

| 实例 | .xcmp Dimension | 网格 bbox | 网格文件 | 逐轴比值 | 判定 | 为什么不能修 |
|---|---|---|---|---|---|---|
| `Front Wall 1080[001]` | 1960 × 5 × 510 | 960 × 21 × 510 | `30039798_asm` | 0.490 / 4.20 / 1.00 | envelope | 网格是**一段 960 长的壁板**（含 21 厚的型材），Dimension 是整面 1960 的包络。既非单位也非换轴；放大到 1960 会把型材拉成 42mm 厚。该件在场景里被 `--hide` |
| `Wash Station Shallow Cleaner_1` | 15 × 78 × 100 | 25 × 78 × 100 | `30053127_1_1_leftCleaner` | 1.667 / 1.00 / 1.00 | envelope | 只有 X 差 10mm，Y/Z 完全一致；网格含安装法兰/管接头。按 25/15 缩放会把 Y/Z 一起缩掉 |
| `Wash Station Deep Cleaner_1` | 15 × 78 × 100 | 25 × 78 × 100 | `30053127_1_3_rightCleaner` | 1.667 / 1.00 / 1.00 | envelope | 同上（同一族的配件） |
| `QC_Wash Station Waste` | 15 × 95 × 100 | 25 × 96 × 100 | `30053127_1_2_middleCleaner` | 1.667 / 1.011 / 1.00 | envelope | 同上 |
| `Wash Station Trough Nest[001]` | 23 × 340 × 88.2 | 22 × 336 × 54 | `501022344_troughRack4Sites` | 0.957 / 0.988 / 0.612 | envelope | 网格是**空载架**（54 高），Dimension 含插进去的 4 个 100 mL 槽（88.2 高） |
| `QC_WXS205` | 127 × 242 × 137 | 127 × 242 × 113 | `wxs_mit_protector` | 1.00 / 1.00 / 0.825 | envelope | X/Y 精确一致，只有 Z 差 24mm（网格是不含防护罩顶盖的件） |
| `QC_100ml` | 22 × 82.5 × 90.3 | 80 × 19 × 88 | `0767597_Trough` | 3.636 / 0.230 / 0.975 | envelope | 网格本身是"长边在 Y"的形状（换轴后 19/80/88 vs 22/82.5/90.3 仍差 13.6%）；网格是**内胆**，Dimension 是外套，每边小 1.5mm |
| `QC_96 Well Flat` / `_2` | 127.76 × 85.48 × 14.4 | 127 × 85 × 16 | `plate96` | 0.994 / 0.994 / 1.111 | envelope | X/Y 差 0.6%，Z 差 11%。`plate96` 画了裙边/翻边（16 高），Dimension 是 ANSI 板高 14.4。`.xcmp` 的 `BoundingBox/_dimension` 也是 14.4，两份软件数据自洽 → 网格才是"另一个口径" |
| `QC_MCA96 FES Eccentric Nest` / `QC_FES Eccentric Nest` | 120 × 80 × 110 | 120 × 80 × 114 | `feslong1` | 1.00 / 1.00 / 1.036 | envelope | X/Y 精确，Z 差 4mm（网格有 4mm 的定位销/凸台） |
| `QC_6 Grid` / `QC_2 Grid` | 150/50 × 583.5 × 11.3 | 150/50 × 584 × 11 | `worktable_6_fold` / `wt_2fold_colored2` | 1.00 / 1.001 / 0.974 | envelope | 台面段：X 精确，Y 差 0.5mm、Z 差 0.3mm（网格是 584×11 的整数网格段） |
| `QC_1x16 16x100mm Tube Runner` | 24 × 398 × 115 | 24 × 399 × 112 | `sthe_tubecarrier` | 1.00 / 1.003 / 0.974 | envelope | X 精确，Y/Z 差 1/3mm（载架本体 vs 含管子的包络） |

**结论：14 个里能修的 0 个。** 没有一条能用一个统一的单位换算或一次换轴同时解释三轴的
偏差 —— 这类"比值三轴互相不一致"的差，只可能是**两个不同口径的模型**（子装配 / 含盖 /
含内胆 / 包络 vs 本体）。按其中某一轴硬缩，等于把网格拉变形，比留着 mismatch 更糟。

`tools/scene_from_tree.py` 的 `unit_scale()` 因此对这些件保持 `mismatch(...) left unscaled`
（行为未改，只在本轮把 `check_bounds` 的判定口径解释清楚了）。

> 顺带说明 86/100 → 90/104：4 个 MCA96 枪头盒实例本轮拿到了 proxy 几何（见 §3），它们的
> bbox 与 `.xcmp` Dimension **完全相等**（偏差 0.000），所以分子 +4、分母 +4。比例从 86.0%
> 变成 86.5%，超差个数仍然是 14。

---

## 2. 型号判定：`CATALOG` 兜底，`.xcmp` 优先

### 做法

`core/labware.py` 新增一层"真实组件模板模型表"：

```
xcmp_models()          # 扫 609 个 .xcmp（约 1.4 s，进程内缓存）-> {guid: model}
model_from_geo()       # Dimension + PositionOfFirstWell/X/YNumberOfWells/X/YSpacing
                       # + CavityShapes + ZHeights -> 型号模型（含外形/孔阵列/腔体/容量）
model_for_instance()   # 台面实例 -> 它自己那份模板（先 component_guid，再同名）
lookup_xcmp()          # 按名字查真实模板 -> LabwareType
model_as_type()        # 模型 -> LabwareType（stage/expand/validate 直接可用）
```

`core/nl.py::catalogue_fit()` 的候选池现在是两层，**同残差时按来源可信度排序**：

```
xcmp-own(实例自己那份 .xcmp) > xcmp-name(同名模板) > xcmp-outline(全库按外形) > catalog-fit(手写兜底)
```

两个必要的判别规则（写在代码注释里，都是实测踩出来的）：

* **孔位可用性优先**：真实模板里有一批没有孔阵列的件（`Test Plate 450G` /
  `Reference Plate` 这种 `Tool.Service` 教学板，`PositionOfFirstWell` 是 1×1）。若让它们凭
  "残差 0"顶掉能给出 8×12 的型号，台面上的板就只剩 A1 可用 —— `test_pipeline` 的稀释/分装
  两条用例当场变成 `well_not_exist`。所以"能给出孔阵列"是第一关键字，但**单腔耗材**
  （试剂槽/试管/清洗站，`Labware.Trough` / `Labware.Tube` / Wash&Waste）本来就该是 1×1，不罚。
* **同名不用字母序**：`Wash Station Shallow/Deep Cleaner` 外形完全相同（15×78×100），只比
  残差时字母序会让 Deep 抢走 Shallow 的判定，所以 `xcmp-own` 排在 `xcmp-outline` 前面。

### 兼容性（一条都没动）

* `CATALOG` 的键、`LabwareType` 的字段、`parse_well_list()` 的行为**不变**。
* `lookup(name)` 的解析顺序**保持**：CATALOG 精确 → ALIASES → 前缀 → 别名包含 →
  **然后才**落到真实模板。为什么不把真实模板放最前面：真实 `.xcmp` 的
  `PositionOfFirstWell` 配**带符号** YSpacing（96 孔板 Row A 在 Y=74.24、Row H 在 11.24），
  而本项目的 `well_xy()` 一直按"最小 Y = 第 0 行"递增。直接换源会把所有孔位整体翻面，
  `A1:H1` 的语义、前端已消费的坐标、`test_nl` 的断言全都会变。真实模板里的
  外形/孔数/孔距/腔体由 `model_*` 系列单独提供，型号推断优先用它。
* 枪头盒的型号串仍是 `FCA, 1000ul`（它写进 `.gwl` 的 R/A/D 记录，属输出契约）；
  真实模板名（`MCA96, 1000ul SBS` 等）由 `model_for_instance()` 单独给出，
  `check_types` 两列都打印。

### 实测（`python tools\check_types.py`）

```
43/43 贴合（残差 <= 0.12）；其中 28 条由 .xcmp 真实模板判定、15 条退回 CATALOG；
39 条判定型号与 .xcmp 模板名一致
```

**注意口径**：实例的 Dimension 本身就取自它自己那份 `.xcmp`，所以 `xcmp-own` 的残差必然是
0 —— 这一列的 0 **不代表独立测量**，只代表"工作区节点缓存与组件模板同源数据自洽"。真正有
信息量的是最后两个数字：43 条里 39 条的"判定型号"与"真实模板"指向同一个型号（剩下 4 条是
枪头盒，型号串按 `.gwl` 契约固定在 `FCA, 1000ul`）。

---

## 3. MCA96 枪头盒：软件里**没有**网格，只能给 proxy

### 先查清有没有

| 查的地方 | 结果 |
|---|---|
| `Components\3549f699-….xcmp`（MCA96 1000ul SBS） | `Payload/Reference` 只有 **44 个 `WorktableConnector` + 5 个 `WorktableTexture` + 1 个 `WorktableSite`，一个 `WorktableMesh` 都没有** |
| 同上，自定义数据 | `TipMeshFile` = 空串；`TipCapacity=1100`、`TipOffset=81.7`、`TipIndex=902`、`ToolType=Mca96.TecanDiTi` |
| 贴图 | `TextureCollection` 的 5 个面：`1000ul DiTis_{Top,Front,Back,Left,Right}`（200ul / 50ul 盒同理）；贴图实体在 `Worktable\Textures\*.xtx` |
| `assets\meshes\_manifest.json`（317 件） | 没有 127.76×85.5×106 的枪头盒；最接近的 `30054428_DitiBox` 是 131×86×94、`Diti_halter_mit_loch` 是 127.76×85.48×18.05 |
| `C:\Program Files (x86)\Common Files\Tecan\Core\Recent\Data\**\*.xmsh` | 就是那 317 件的源，没有额外件 |

**结论：软件自己画这三件时用的是"贴图盒子"，数据库里不存在对应网格。**
所以只能生成参数化替代几何，而且必须标明它不是原厂网格。

### 生成方式（`tools/make_proxy_mesh.py`，尺寸全部来自 `.xcmp`）

```
python tools\make_proxy_mesh.py           # 生成/更新
python tools\make_proxy_mesh.py --check   # 只校验（CI 可加）
```

* 外形：`CarrierOrLabwareTemplate/Dimension`（127.76 × 85.5 × 106 / 65 / 65）
* 枪头阵列：`PipettingTool/PositionOfFirstTool` + `XNumberOfTools=12` / `YNumberOfTools=8`
  + `XSpacing=9` / `YSpacing=-9`（与 `labware.load_xcmp_geometry` 同一份数据）
* 枪头长度：`core.stage.TIP_LEN_MM`（1000ul=95 / 200ul=51 / 50ul=51，动画里取头用的同一常量）
* 座面：`ZHeights/ZBottom`（87 / 46 / 46）—— 托板边框放在这里
* 结构：底板 2mm + 四壁 1.5mm + 托板边框（中间留空，否则 96 根枪头全被遮住）+ 96 根
  8 棱柱枪头（锥身 + 颈部 + 帽口三段），4,680 顶点 / 8,172 三角 / 154 KB each

### 标注位置（三处，缺一不可）

1. **注册表** `assets\meshes\_proxy.json`：`proxy: true` + `reason` + `dimension` +
   `mesh_grid` + `shelf_z` + `tip_len_mm` + `evidence`（含 `.xcmp` 的 guid 与"没有
   WorktableMesh 引用"这条依据）。
2. **报告副本** `out\proxy_meshes.json`（同样的字段，给前端/交接看）。
3. **场景节点**：`core/worktable.py` 读注册表补 `mesh_guid`，节点上写
   `proxy: true` / `proxy_reason: "…"`；`tools/scene_from_tree.py` 原样带进
   `scene.nodes[i].proxy` / `.proxy_reason`。前端当普通网格渲染即可，但看得见它是 proxy。

### 尺寸校验（`tools/check_bounds.py` 实测）

```
3549f699…  127.76 x 85.5 x 106.0   (dev 0.000)
bbc48617…  127.76 x 85.5 x  65.0   (dev 0.000)
9370fe06…  127.76 x 85.5 x  65.0   (dev 0.000)
```

---

## 4. 废液槽下探：把空心件真的挖空，然后把深度还给 `.xcmp`

### 以前为什么被钳

`QC_FCA Thru Deck Waste Chute` 的 `.xcmp`：`Dimension = 32 × 80 × 265`、
`PositionOfFirstWell = (16, 71)`、`CavityShape = Cuboid(H=155, L=75, W=30)`、
`ZHeights = {ZTravel 271, ZStart 271, ZDispense 220, ZMax 181.7, ZBottom 181.7}`。
实例 `pos[2] = -110` → 槽口 = 155、`ZMax` 的世界值 = **71.7**（枪头伸进槽腔 83.3mm）。

但 `tools/check_mujoco.py` 的 `hollow()` 只会"看子件在哪、把周围留空"，这件**没有子件**，
于是被建成实心盒子 → 下到 71.7 必然报穿透 → `stage.py` 只能钳到 `ZStart`（161，槽口上方 6mm）。

### 现在怎么挖（`check_mujoco.cavity_parts()`）

判据：**有 `component_guid` 且 `load_xcmp_geometry()` 能读到非空 `CavityShapes`**，并且该件
不是"有孔阵列的耗材"（那些仍走 `well_parts()`，门禁已验证，不动）。三类形状的近似：

| `.xcmp` 形状 | 内腔近似 |
|---|---|
| `Cuboid` / `Trapezoid` | 内腔矩形：`Length` 沿 **Y**、`Width` 沿 **X**（见下方向实测） |
| `Cylinder` / `PartialSphere` | 内接正方形，边长 = 直径 |
| `TruncatedCone` | 内接正方形，边长 = 两端直径的较大者 |

几何构成：每个孔位建"一圈薄壁（4 块）+ 腔底以下的底板"，腔体本身留空，腔体顶面 = 件顶面、
腔底 = 件顶面 − Σ(shape.height)。壁厚取孔间距净空的一半，夹在 [0.4, 2.0] mm；单腔件补到件边。

**方向与位置是实测出来的，不是猜**：`QC_FCA Thru Deck Waste Chute` 的网格 `2615d72a` 顶面
内孔实测 X = 2..30（28 宽）、Y = 2..78（76 长），孔心 (16, 40) = 件的中线。所以：
`Length` 沿 Y、`Width` 沿 X；单腔件的 `PositionOfFirstWell=(16,71)` **不是孔心**，
单腔件按件中心放（多孔件才用 `first_well + i*spacing`，清洗站的 8 个孔就是这样排的，
与网格一致）。

### 结果（实测）

```
tip_ops[drop_tips]  QC_FCA Thru Deck Waste Chute   z = 71.7   z_rule = zmax   z_clamped = false
                    （改前：z = 161.0  z_rule = slot_mouth(ZStart)  z_clamped = true）
check_mujoco        帧数=662  穿透(penetration)=0 条
```

`stage.py` 里那段钳位逻辑保留成**降级路径**：只有当 `.xcmp` 没有腔体数据
（`no_cavity_data`）时才会回退到 `slot_mouth(...)`，并且立刻标在 `z_rule` 里。

> 顺带一条独立佐证：软件自己的脚本里，丢枪头的目标是
> `DropDitiParameters/LabwareName = "MCA Thru Deck Waste Chute_1"`（见
> `UserSpecific\6583ffbb-….xscr`），与我们选的废液槽一致。

---

## 5. 两段最长横移被压快：现在逐段记账

### 新增字段

* `timeline.motion_clips[]`：逐段
  ```
  {f0, f1, arm, op, from_: [x,y,z], to: [x,y,z], d,
   n_theory,   # 按真机梯形曲线（system.config 的 ReducedMovementData）算出来的理论帧数
   n,          # 实际画出来的帧数
   ratio,      # n_theory / n，>1 就是这一段被压缩的倍率
   v_max, v_peak, v_axis, shape}
  ```
* `frames[i].clip = true`：落在被压段里的帧打标（前端可以据此提示"这段不是 1:1"）。
* `timeline.motion_params.n_max` / `n_max_source` / `n_range`：当前上限与来源
  （`default(保守值)` / `cli(--motion-n-max N)` / `auto(不压缩，与真机 1:1)`）。
* CLI：`python tools\nl2anim.py "<话>" --motion-n-max 90|auto|<N>`

### 实测（默认 90）

| 产物 | 帧段 | 距离 | 理论帧数 | 实际帧数 | 倍率 |
|---|---|---|---|---|---|
| `timeline_nl.json` | f71..160（liha，取头前横移到 QC_FCA 200ul） | 1190.6 mm | 249 | 90 | **2.77×** |
| `timeline_nl.json` | f465..554（liha，丢头后横移到废液槽） | 1128.2 mm | 236 | 90 | **2.62×** |
| `timeline_demo_full.json` | f71..160 | 1190.6 mm | 249 | 90 | **2.77×** |
| `timeline_demo_full.json` | f580..669 | 1049.7 mm | 221 | 90 | **2.46×** |
| `timeline_mca96.json` | f176..265（mca96） | 384.0 mm | 105 | 90 | 1.17× |
| `timeline_mca96.json` | f988..1077（mca96，横移到废液槽） | 1078.8 mm | 273 | 90 | **3.03×** |

`--motion-n-max auto` 对同一句话：**967 帧、`motion_clips` 0 条**（与真机 1:1，动画变长）。
默认仍是 90（老行为不变），但现在**没有任何一段变快是查不出来的**。

---

## 6. 混匀 / 洗针

### `mix`

* 软件数据里**有**：`*.xscr` 的 `LihaMixScriptCommandDataV4` 给 `Cycles`（实测一条 20 次）、
  8 个通道各自的 `Volumes`（45 µL）、`OffsetX/OffsetY`，以及液体类别 `Water Mix`。
* 软件数据里**没有**：mm 级振幅、往复速率 —— `.xlqc`（59 个液体类别）里只有吸/排的
  PlungerSpeed、ZPosition、LLD 等，没有混匀振幅字段。
* 所以：**振幅仍用固定 ±2 mm**（并在孔腔 `[ZBottom+0.8, ZTop-1.0]` 之间夹紧，防止扎穿孔底），
  `cycles` 取用户句子里写的次数（缺省 5 变成 3 次实际往复 2 次/cycle）。
  这条是"无数据来源，用固定振幅"，不假装是实测参数。
* 实测落点：`timeline_demo_full` → `{'op':'mix','labware':'QC_96 Well Flat_2','wells':'A1:H1','z':13.3}`
  （孔底 10.5、液面 11.46、振幅 +2 → 13.3）。

### `wash`（本轮修掉的一个真错误）

改前：`stage.py` 的 wash 分支是"取 `table` 里第一个名字含 wash/waste 的绑定实例"，
而台面绑定里只有废液槽 → **洗针落到 `QC_FCA Thru Deck Waste Chute`，z = 215（槽口上方 60mm）**。
软件的 `WashParameters` 明明把「洗」和「废」分成 `CleanerName` / `WasteName` 两个字段。

改后：按 `.xcmp` 数据在**台面实例**里选清洗站，排序规则（都可解释、确定性）：

1. 名字含 `Cleaner`（软件口径）优先；
2. 腔体孔数 ≥ 本步通道数（8 通道 → 1×8 的清洗孔排布，节距 9mm 与通道一致）；
3. 腔体更深（更彻底的一遍）优先；
4. 名字兜底（`test_determinism` 依赖）。

落点 z = `pos_z + .xcmp 的 ZMax`（插入深度，与取枪头同口径）：

```
实测（"洗针 3 次，然后从 QC_96 Well Flat 取 50 µL …"）：
  wash → Wash Station Deep Cleaner_1   z = 18.0   z_rule = cleaner/zmax   z_source = cleaner
  候选排序（前 4 条，逐条记录在 events[i].wash_candidates）：
    Wash Station Deep Cleaner_1     wells=8  cavity=87.25  ZMax=18.0   rank=(0,0,-87.25,name)
    Wash Station Shallow Cleaner_1  wells=8  cavity=36.0   ZMax=70.0   rank=(0,0,-36.0,name)
    QC_FCA Thru Deck Waste Chute    wells=1  cavity=155.0  ZMax=181.7  rank=(1,1,-155.0,name)
    QC_Wash Station Waste           wells=1  cavity=80.0   ZMax=70.0   rank=(1,1,-80.0,name)
```

8 个清洗孔在 `y = 387+{9.5…72.5}` → 与 LiHa 8 通道（节距 9、跨度 63）逐孔对齐。

> **本轮先发现、随后修掉的**：这个带洗针的协议一度在 MuJoCo 里报
> `arm:liha/X_AXIS` vs `arm:mca96/X_AXIS` 3.45mm 干涉 —— 起因是 §8.3 改了 mca96 的锚点却
> 没同步三臂调度用的 `ARM_X_OFF`（`-8.0` 是配旧锚点 9.0 算的，改锚点后实际是 `3.45`），
> 于是 8mm 的 X 净空被吃掉 11.45mm。两处一起改之后：
> `dispatch.gap_min = 8.0`、该协议 MuJoCo **0 穿透**（`arm_dispatch.park = {mca96: 222.28,
> liha: 409.73, cga: 1819.1}`）。

---

## 7. 夹爪 `CenterOffset = 152.5 mm` 到底是什么

### 数据

`Grippers\eccentricFingers.x3d` 里没有真正的网格，**只有 8 个 bbox 描述 + GripPosition**：

```
gripperleft / gripperright 各 4 块，X 方向 5mm 厚（x=∓2.5 → 分别占 -5..0 与 0..+5），
  _box_1l  5 × 125   × 8      center (-2.5, -114.0, -73.0)
  _box_2l  5 × 47.5  × 8.5    center (-2.5, -152.5, -81.0)
  _box_3l  5 × 10    × 45.5   center (-2.5, -56.5,  -46.0)
  _box_4l  5 × 50    × 11     center (-2.5, -36.5,  -29.0)
GripPosition: CenterOffset 0.1525, ZOffset 0.08535, SpreadOffset 0.00
```

### 相关性实测（`probe\grip_position_probe.py`，11 个 Grippers 文件全跑）

| 文件 | CenterOffset | ZOffset | 指片最低点 | 指片 Y 跨距 |
|---|---|---|---|---|
| `centricGripper.x3d` | **0.00** | 0.13835 | −138.36 | −38.6 … +38.6 |
| `tubeFingers.x3d` | **0** | 0.1325 | −132.5 | −5 … +5 |
| `_short_tubeFingers.x3d` | **0** | 0.0755 | −104.0 | −5 … +5 |
| `referencePin1.x3d` / `_Proto2` / `_Proto3` / `_Proto3.5` | **0** | 与最低点一致 | −106 / −110.5 / −72.7 / −105.7 | ±4 |
| `barcodeReader` / `OmronImager` | **0** | 0.0 | −68 / −73 | — |
| **`eccentricFingers.x3d`** | **0.1525** | 0.08535 | −85.25 | **−176.5 … −11.5** |
| **`eccentricFingersLong.x3d`** | **0.1540** | 0.08535 | −85.25 | **−191.5 … −11.5** |

### 结论（有数字支撑，不猜）

1. **`CenterOffset` 是"指片组沿 Y（夹持/进给轴）的偏心量"，不是 Z 方向的落点偏移。**
   证据：11 个文件里只有两个 "eccentric" 文件非 0；这两个文件里过 `gripperleft/right`
   的四个 box **整体只落在 Y 的负半轴**（−176.5…−11.5），其余 9 个（centric / tube /
   short-tube / referencePin）在 Y 上都是对称的，`CenterOffset` 全为 0.00。
   `CenterOffset` 的数值还**精确等于** `_box_2l` 的 Y 中心：152.5 ↔ −0.1525（Long 版
   154.0 ↔ −0.1540）——两个文件唯一差别就是 Y 方向尺寸/中心，`ZOffset` 完全相同（0.08535），
   而 `CenterOffset` 跟着 Y 变。
2. **`ZOffset = 85.35` 就是"指片最低点距参考面 85.35mm"**（实测最低 box 底 −85.25，差 0.1mm），
   这条与本项目一直用的 `FINGER_DROP = 85.35` **一致**，用对了。
3. **`CenterOffset` 在本项目里完全没有用，也不该直接加到 `moves[]` / `tip_ops` 的几何上：**
   * 本机 CGA 模型（`out\sc_cga.json`，来自 `CgaVx.x3d`）实测
     `GRIPPER_LEFT` y = −36.8…+3.25、`GRIPPER_RIGHT` y = −3.25…+36.8，**关于轴线对称**，
     是"centric"构型；整个 CGA 模型里没有任何 152.5mm 尺度的特征（最大尺寸 69.8×119×34.5）。
     也就是说这台机器的 3D 模型**没有装 eccentric 指片**，`CenterOffset` 该为 0。
   * 若把这 152.5mm 当成"夹持中心相对 `R_AXIS` 的偏移"直接加到搬板几何上，被夹的板会
     偏离巢位 152.5mm（远超 SBS 槽距 9mm），是明显的破坏性改动。
4. 因此本轮**不改**夹持几何参数，并把这条写进文档：`CenterOffset` 是 eccentric 指片的
   Y 向偏心量（centric 构型下为 0），与本机 CGA 模型无关；`ZOffset` 已在用。
   如果哪天换成 eccentric 指片，需要改的是"指片整体相对 R 轴的 Y 偏移"，而不是板/枪头的落点。

---

## 8. 96 通道（MCA96）端到端

一句话协议（本轮新增的验收句）：

```
python tools\nl2anim.py "源板每孔 300 µL，从 QC_96 Well Flat 取 20 µL 到 QC_96 Well Flat_2 的 A1:H12，96 通道" ^
       --timeline out\timeline_mca96.json --scene out\scene_mca96.json --gwl out\nl_mca96.gwl
```

实测：

```
labware=5  tip_box='QC_MCA96 1000ul SBS'  waste='QC_FCA Thru Deck Waste Chute'
steps=4    validate ok=True errors=0 warnings=1（SBS_2 未使用）
frames=1245 events=4 越界=0   arm=mca96  anchor=[-2.45, -3.09, -20.0]
arm 分布        : {'mca96': 1245}  ← 全是 MCA96（以前有 97 帧被错记成 liha，见下）
events          : get_tips@94   QC_MCA96 1000ul SBS  z=99.2   z_rule=zmax
                  aspirate@449  QC_96 Well Flat      z=16.9（孔底 10.5 + 液面）
                  dispense@832  QC_96 Well Flat_2    z=12.09
                  drop_tips@1184 QC_FCA Thru Deck Waste Chute  z=155.0
                                 z_rule=slot_mouth(does_not_fit)（塞不下，见下）
tip_len=95.0  channels=96  ch_mask 96 位、96 根枪头的 ys 实测 116.77…53.77（节距 9）
check_mujoco    : 帧数=1245  几何体=747  穿透(penetration)=0 条  贴合=0 条
```

### 8.1 修掉的 `arm` 错位（Lead 报的 bug）

以前 `stage.build()` 只按 `s.channels` 选臂，而 `expand.TipState.drop()` 造出的
`drop_tips` 步骤**不带 channels**（只写 op/labware），于是 96 通道协议的最后一次丢头被判成
LiHa —— 实测 `frames[901..997]`（97 帧）`arm='liha'`、`own='QC_FCA Thru Deck Waste Chute'`、
`has_tips=True`：LiHa 空手跑到废液槽"丢"枪头，MCA96 头上那 96 根反而一直没摘掉
（前端按 `arm` 决定谁挂枪头，画面上就是"MCA96 插着 96 根、LiHa 空手去丢头"）。

修法：

* `stage.build()` 维护 `holder_arm`（谁手里有枪头）：
  `get_tips` 用按通道数选出的臂并记成 holder；`drop_tips` 以及吸/排/混匀/洗针**优先用 holder**；
  `drop_tips` 之后清空 holder。
* `expand.TipState.drop()` 顺手把丢之前的 `mounted` 写成 `channels`（兜底信息，不是判据）。

实测（`timeline_mca96.json`）：`arm` 分布 `{'mca96': 1245}`（不再出现 liha），末帧
`has_tips=False`；`timeline_nl.json` 仍是 `{'liha': 662}`、`timeline_demo_full.json` 是
`{'liha': 723, 'cga': 239}` —— 8 通道那两条没有同类错位。

> 帧数从 998 变成 1245 的原因：丢头现在由 **MCA96** 执行，而 MCA96 的 Z 驱动限速是
> 30 mm/s（LiHa 是 90 mm/s），下探/抬起帧数按真机曲线算自然变多。这是修对之后的正确代价。

### 8.2 96 根枪头**塞不进** FCA 废液槽（本轮新发现）

废液槽腔口实测 30 × 75（`.xcmp` `Cuboid Width=30 / Length=75`；网格 `2615d72a` 顶面内孔
28 × 76，同口径）。枪头阵列包络：

| 通道 | 包络（X × Y） | 放进 30 × 75？ |
|---|---|---|
| 8（LiHa，1×8） | 10.6 × 73.6 | ✅ 放得下（Y 向余量 1.4mm，与实测 0.7mm/侧一致） |
| 96（MCA96，12×8） | **109.6 × 73.6** | ❌ 差 79.6mm |

也就是说：**96 通道不能把枪头丢进这台机器的 FCA Thru Deck Waste Chute**（它只按 8 通道宽设计）。
本工作区里也没有 96 位丢头工位（`assets\meshes\_manifest.json` 里有
`MCA Off Deck Waste Chute`、`4TipDropStations`、`Ditiwaste1`、`XcaOnDeckDiTiDropStation` 这类件，
但都不在 `wt_full.json` 的台面上）。

处理（如实钳住 + 记账，不假装塞进去了）：

```
tip_ops[drop_tips].z        = 155.0   （= 槽口，不再往下）
tip_ops[drop_tips].z_rule   = 'slot_mouth(does_not_fit)'
tip_ops[drop_tips].z_clamped = true
tip_ops[drop_tips].drop_fit = {'footprint': [109.6, 73.6], 'opening': [30.0, 75.0], 'fits': false}
```

8 通道那条仍然下到 `.xcmp` 的 71.7（`z_rule='zmax'`、`z_clamped=false`、`drop_fit.fits=true`）。


### 8.3 两个 96 通道专属的几何修正（以前没有任何 96 通道产物，这轮才暴露）

1. **Mca96 头部锚点用错了**：`head_anchor()` 原来取 `HEAD` 层整块 AABB 的中心 → `(9.0, 8.4)`。
   但实测头部几何：AABB x −91…109 的 +109 极值只来自 z 63…77 处的一个侧向支架（1190 个顶点）；
   **最低 10mm（吸头座面）只有 104.2×68.2、中心 (−2.45, −3.09)**。96 根吸头就挂在这个面上，
   用整块 AABB 中心等于把头部整体画偏 11.45mm —— 取枪头时头部下表面会探出枪头盒内壁
   （MuJoCo 实测 13.8mm 假穿透）。现在 `head_anchor()` 对 `HEAD` 层用"最低 10mm 的 XY 中心"，
   `ARM_CFG`、`ARM_PARK`、`ARM_X_OFF` 三处同步（不一起改会把三臂 8mm 净空吃掉 11.45mm，
   实测会撞出 3.45mm）。
2. **枪头盒的盒壁高度**：`.xcmp` 的 `ZMax`（1000ul 盒 92.2 / 200ul 盒 51.2）是软件自己规划的
   **针尖最高合法位**；盒壁若高过它，软件那次取头动作本身就不成立。所以枪头盒的碰撞盒壁顶
   取 `min(Dimension.z, ZMax)`：MCA96 盒 → 92.2（顶部 13.8mm 是开口，头部伸进来），
   FCA 200ul 托盘 `ZMax=18.3 > 16.3` → 结果不变（门禁行为零改动）。

### 8.4 头部按网格切片（`check_mujoco.head_slabs`）

MCA96 的 `HEAD` 层在 x3d 里是一整块（7 个节点引同一份几何，AABB 200×149×210）。
用一个方块判碰撞等于假设"头部是 200×149 的方柱"。现在按实际网格顶点把头部切成 **5mm 薄片**、
每片一个 box（同一 body，位姿仍由一条 `arm_mca96_HEAD` 驱动）。切片必须够细：实测头部
下表面 10mm 内是 104×68 的窄颈，**10mm 以上立刻张开到 177×110**，用 15mm 切片会把两段混成
一片，等于又回到大方块（实测 42 条 vs 112 条穿透的差别）。

---

## 9. 本轮新增/变更的字段（给前端）

### `timeline.json`（顶层）

| 字段 | 类型 | 含义 |
|---|---|---|
| `motion_clips[]` | array | 被帧数上限压过的运动段，见 §5。每项：`f0/f1`（帧区间）、`arm`、`op`、`from_`/`to`（起止 mm）、`d`（距离 mm）、`n_theory`（真机曲线理论帧数）、`n`（实际帧数）、`ratio`（= n_theory/n，>1 即被压快）、`v_max`/`v_peak`/`v_axis`（mm/s）、`shape`（trapezoid/triangle） |
| `motion_params.n_max` | number \| null | 当前每段帧数上限（null = 不设上限） |
| `motion_params.n_max_source` | string | `default(保守值)` / `cli(--motion-n-max N)` / `auto(不压缩，与真机 1:1)` |
| `motion_params.n_range` | [int,int] | 仍是 `[2, n_max]`（`n_max` 为 null 时第二项是 0） |
| `report.motion_clips` | int | 被压段的数量 |

### `frames[i]`

| 字段 | 含义 |
|---|---|
| `clip` | `true` = 这一帧属于被压段（以前"某段突然变快"没有任何标记） |

| `tip_ops[i]`（已有字段，含义变了）

| 字段 | 变化 |
|---|---|
| `z` | 废液槽丢头的下探位从 161.0 → **71.7**（`.xcmp` 的 ZMax 世界值）；**96 通道例外**：塞不进槽口时抬到 155.0，见 §8.2 |
| `z_rule` | `zmax`（数据原值）/ `slot_mouth(does_not_fit)`（这一排枪头比槽口宽）/ `slot_mouth(...)+no_cavity_data`（缺腔体数据）/ `cleaner/zmax`（洗针） |
| `z_clamped` | 8 通道丢头现在为 **false**；96 通道因 `does_not_fit` 为 true（原因写在 `z_rule` 里） |
| `drop_fit` | 新增：`{'footprint': [X,Y], 'opening': [X,Y], 'fits': bool}` —— 丢头位腔口与枪头阵列包络的实测比对（只有丢头步骤有） |

### `frames[i].arm`（含义修正）

| 变化 | 说明 |
|---|---|
| `arm` | `get_tips` 之后的 `drop_tips` / 吸 / 排 / 混匀 / 洗针，现在由**持有枪头的那条臂**执行（`stage.build()` 的 `holder_arm`），不再只看 `s.channels`。96 通道协议里不会再出现"LiHa 空手去废液槽丢头"的帧 |

### `events[i]`（wash 相关新增）

| 字段 | 含义 |
|---|---|
| `z_rule` | `cleaner/zmax`（清洗站插入深度）或 `top+clearance`（无 ZMax 时） |
| `wash_source` | 清洗站是怎么选出来的：`cleaner` / `name` / `bound(__wash__)` |
| `wash_candidates[]` | 参与排序的前 4 个候选：`{name, rank, wells, cavity_depth, z_max}`，`rank` 越小越优 |

### 场景 `scene.nodes[i]`（新增）

| 字段 | 含义 |
|---|---|
| `proxy` | `true` = 这个网格是**参数化替代几何**，不是软件本体网格（当前只有 3 个 MCA96 枪头盒） |
| `proxy_reason` | 为什么是 proxy（中文一句话：软件模板里没有 WorktableMesh，只有贴图） |

### `out\wt_full.json` 节点（新增）

| 字段 | 含义 |
|---|---|
| `proxy` / `proxy_reason` | 同上，节点级 |

### 其它产物

| 文件 | 内容 |
|---|---|
| `assets\meshes\_proxy.json` | proxy 网格注册表（`core/worktable.py` 读它补 `mesh_guid`） |
| `out\proxy_meshes.json` | 同一份信息的报告副本 |
| `tools\make_proxy_mesh.py` | 生成/校验 proxy（`--check` 供 CI） |

---

## 10. 没做到 / 证据不足 / 选择不做

1. **14 个网格超差一个都没修**（§1）。不是偷懒：三条判据（单位因子 / 换轴 / 三轴一致性）
   逐个试过，14 条都落在"每轴比值互相不一致"这一档。要修只能凭空把网格拉变形。
2. **`mix` 的振幅仍是固定 ±2mm**（§6）。`.xcmp`/`.xlqc`/`.xscr` 里只有次数与体积，没有 mm
   振幅；不编数据。
3. **~~带 wash 的协议仍有 arm-arm 干涉~~ —— 本轮已修掉**（§6 末）：根因是 §8.3 改了 mca96
   锚点却没同步 `ARM_X_OFF` / `ARM_PARK`。两处一起改后该协议 0 穿透、`gap_min = 8.0`。
4. **MCA96 枪头盒的盒壁高度是推断值**（`min(Dimension.z, ZMax)`）。`.xcmp` 对枪头盒
   **没有 CavityShapes**，软件只有贴图，所以软件自己也没说盒壁多高。我们的代理几何把壁画到
   106（= Dimension），碰撞模型按 ZMax 截到 92.2。这两者不完全一致：**渲染出的盒 106 高、
   碰撞盒 92.2 高**。要统一得先有盒壁高度的数据。
5. **`CenterOffset` 没有落地到任何几何**（§7）。结论是"本机 CGA 是 centric 构型，该项应为 0"，
   依据写在 §7；如果这个判断错了（即本机真的装了 eccentric 指片），需要的是 CGA 模型本身的
   重新导出，不是改一个参数。
6. **96 通道没有可用的丢头工位**（§8.2）：本工作区台面上唯一的丢头目标是 FCA 废液槽，
   槽口 30×75，而 96 枪头阵列是 109.6×73.6，塞不进去。本轮的处理是"停在槽口 + 记账"，
   **不是**修复：真正的修法是在台面上加 96 位丢头工位（或把 `drop_tips` 指向
   `MCA Off Deck Waste Chute` / `XcaOnDeckDiTiDropStation` 这类件），那需要先确认
   真机上到底装的是哪一个 —— 本工作区里没有。
7. **`_short_tubeFingers.x3d` 的 `ZOffset`（0.0755）与它自己的指片最低点（−104）对不上**
   （等于 box 的**长度**而不是落点）。只记录，不影响本机（本机用 centric/eccentric 那一族）。
