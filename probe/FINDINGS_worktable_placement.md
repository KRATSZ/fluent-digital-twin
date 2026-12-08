# 工作台装配树：放置语义 / 字段字典 / 证据（FINDINGS_worktable_placement）

作者：worktable-tree（子代理）· 生成时间 2026-10-31
产物：
- 解析器 `servers/fluent-mcp/core/worktable.py`（纯 stdlib）
- 全量结果 `out/wt_tree.json`（814 KB，400 节点，含 266 条 shell 候选清单）
- 本文

数据根：`C:\ProgramData\Tecan\VisionX\DataBase\SystemSpecific\Worktable\`
（`Workspaces` 118 / `Components` 609 / `Sites` 547 / `Connectors` 10604 / `Meshes` 317 / `Textures` 68）

---

## 0. 一句话结论

整棵装配树可以只用 `xcmp`（组件模板）+ `xsit`（站点模板）+ `xcon`（连接器模板）三张表完整还原：
**父组件模板的 `ArrangementTemplate.PositionInParent` 决定槽位阵列原点，`SitesIn*×SiteSpacingIn*` 按 site 序号展开阵列，
`xsit` 的 `Orientation` 旋转站点坐标系，`xcon` 的 `PositionInParent+Orientation` 决定子组件在站点坐标系里的落位**。
`Adjustment` 在全部 118 个工作区里都是 nil 或单位阵，**从未参与放置**；`CreateChildrenComponents` 全库 1063 个模板全为 `false`，**不是外壳自动生成的开关**。

两条会让人踩坑的定量事实（都是后来实测修正的）：

- **`SiteOffsets` 是逐槽位绝对修正量，不是浮点噪声**：4137 条里 913 条非零，最大 480 mm，153/1063 个模板条目数与阵列积不符。丢掉它会让至少 5 个模板的槽位塌陷（见 §5.3）。产物里每个 site 节点已显式给出 `site_offset`。
- **基座的 −137 mm 位移已下沉为数据字段**：根节点带 `mesh_origin_z="top"` / `render_offset=[0,0,-137]`，判据是 `min(直接子站点 z) == -size_z`（容差 5 mm），不再依赖渲染器按名字猜（见 §9.1a）。

---

## 1. 装配树层级语义

```
VxData
└─ Payload/ObjectName = "RuntimeWorkspace"            ← 工作区实例名
└─ PayloadData/WorktableWorkspace
   └─ RuntimeWorkspace | Workspace                    ← 两种容器名，各占一半文件（59/59）
      └─ Worktables/KeyValueOfstringWorktable1z8Zwvmi
         ├─ Key = "myWT"
         └─ Value                                      ← 一台工作台
            ├─ Position_x0020_in_x0020_parent          ← 工作台自身位姿（3x3 + origin）
            ├─ Reference_x0020_Point (5,18,141)        ← 语义未知，见 §8
            ├─ OrientationToMaster = SideBySideWithMaster
            └─ Frame                                   ← 工作台"框架"实例（= 一个 xcmp 实例）
               ├─ CarrierOrLabwareTemplateGUID → Components\<guid>.xcmp
               ├─ Arrangements/Arrangement
               │  ├─ TemplateID  → 该 xcmp 内某个 ArrangementTemplate/InternalID
               │  └─ Sites/KeyValueOfintSite1z8Zwvmi
               │     ├─ Key = 槽位序号（0..n-1，索引阵列）
               │     └─ Value                            ← 一个"站点实例"
               │        ├─ InternalID
               │        ├─ BaseTemplateGuid    → Sites\<guid>.xsit（槽位几何）
               │        ├─ ConnectorTemplateGuid → Connectors\<guid>.xcon（子件落位）
               │        ├─ Adjustment / Orientation     ← 见 §6（基本恒为 nil）
               │        └─ ConnectedComponent            ← 真正放上去的东西（可为空）
               │           ├─ CarrierOrLabwareTemplateGUID → Components\<guid>.xcmp
               │           ├─ LabwareName / LabwareBarcode / BaseLocationIdentifier ...
               │           └─ Arrangements/...           ← 递归，结构同上
```

层级链因此是 **组件 → 排列(Arrangement) → 站点(site) → 连接器(xcon) → 子组件 → ...**，
Depth 实测分布（RuntimeWorkspace）：`0:1, 1:134, 2:14, 3:141, 4:43, 5:60, 6:4, 7:3`，最深 7 层
（例：Frame → 20 Grid Back Extension → 61mm Nest → FCA,200ul SBS → ...）。

---

## 2. 字段字典（只列有放置意义的）

### 2.1 `Components\<guid>.xcmp`（609 个）

| 字段 | 含义 | 实测例 |
|---|---|---|
| `Payload/ObjectName` | 显示名 | `1080 Base Unit` |
| `Payload/Reference[TypeId=WorktableMesh]/Guid` | **渲染网格 guid** → `Meshes\<guid>.xmsh` | `0b4f4340-55a1-4896-aeb1-e192ef755910` |
| `Payload/Reference[TypeId=WorktableMesh]/ObjectName` | 网格名 | `30048277_200_frame_prt` |
| `Payload/Reference[TypeId=WorktableComponent]` | 模板内固定子组件（129 条，如 FrameSideWallL/R） | `5533f328… FrameSideWallRight` |
| `…/CarrierOrLabwareTemplate/Dimension` | **包围盒尺寸 mm**（局部坐标，未旋转） | 1080 Base Unit = 1979 × 606.5 × 137 |
| `…/Renderer` | 网格名（110/609 为空） | `30048277_200_frame_prt` |
| `…/FootPrint` | 占位族（决定能放什么） | `wt_VX200` / `Worktable_Segment` / `FrameSideWall` |
| `…/FunctionalGroup` | 功能分类 | `Carrier.Base Unit` / `Carrier.Grid Segment` / `Carrier.Nest` |
| `…/Arrangements/ArrangementTemplate` | **槽位阵列模板**（1063 条） | 见下 |

`ArrangementTemplate`（每条 = 父组件上的一个槽位阵列）：

| 字段 | 含义 |
|---|---|
| `InternalID` | 被工作区 `Arrangement/TemplateID` 引用 |
| `PositionInParent{X,Y,Z}` | **阵列原点，父组件坐标系，mm**（如 1080 基座第一条 = 34.5, 80, -4） |
| `SitesInX/Y/Z` + `SiteSpacingInX/Y/Z` | 规则阵列：第 k 个槽位偏移 = `(ix*spx, iy*spy, iz*spz)` |
| `SiteTemplateIdentifiers/KeyValueOfintguid` | 槽位序号 → `xsit` guid |
| `SiteOffsets/KeyValueOfintVector3DOWqAvU1B` | **逐槽位绝对修正量（不是浮点噪声）**：全库 4137 条中 **913 条非零**，最大分量 **480 mm**，**153/1063** 个模板条目数 ≠ `Sx*Sy*Sz`。见 §5.3 与 `worktable.py audit` |
| `CreateChildrenComponents` | **全 1063 条均为 `false`** → 不自动实例化子组件 |
| `RenderMyChildren` | 全 1063 条均为 `true` |
| `AllowedGripModes` | 抓取模式（与放置无关，未用） |

### 2.2 `Sites\<guid>.xsit`（547 个）

| 字段 | 含义 |
|---|---|
| `…/SiteTemplate/TypeName` | 站点类型名，如 `WorktableFrame_SideSegmentGridLeft`、`Nest 6 Grid Cutout_Cutout_CPAC_Portrait_Site` |
| `Dimension{X,Y,Z}` | 槽位尺寸 mm（**站点局部坐标**，旋转前），如 25×446×1（1080 甲板格） |
| `Orientation/Matrix/Mat` | **3x3 绕 Z 旋转**（实测 506 单位 / 18 个 90° / 16 个 −90° / 7 个 180°） |
| `LocationGroupName` | 逻辑分组名（`SideSegmentGridLeft` …） |
| `Renderer` | **547 个全为空** → 站点本身不画网格（只有 AcceptedBoundingBox 线框） |
| `Reference` | **10115 条**（分母：547 个 `xsit` 文件，每文件 0–248 条，均值 18.5，55 个文件为 0），全部 `TypeId=WorktableConnector`，**没有 WorktableMesh** |
| `AcceptedBoundingBox{corners,normals,triangles}` | 可接受包络三角面（本任务未用） |
| `RobotPaths / RobotWayPoint / AbsolutePositionMask` | 机器人示教点（本任务未解析） |
| `CompatibleFootPrints` / `AllowsLidOrInsert` / `IgnoreOrientationOffset` | 兼容性开关，放置计算不用 |

### 2.3 `Connectors\<guid>.xcon`（10604 个）—— **子件落位的关键表**

| 字段 | 含义 |
|---|---|
| `GUID` | 连接器 id（= 工作区 site 实例的 `ConnectorTemplateGuid`） |
| `SiteGuid` | 该连接器属于哪个 `xsit`（10604 条中 492 个不同站点） |
| `ComponentGuid` | **放到这个站点上的子组件 xcmp guid** |
| `IsDefaultConnector` | `true` 1653 / `false` 8951 —— 注意"默认"≠唯一（见 §7） |
| `PositionInParent{X,Y,Z}` | **子件相对站点坐标系的偏移 mm**（10604 条全部存在） |
| `Orientation/Matrix/Mat` | 子件在站点内的旋转：**单位 6677 / 180° 3927 / 其它 0**（分母 10604）。10604/10604 条纯绕 Z（`m02=m12=m20=m21=0, m22=1`），det = **+1**（10604/10604），无镜像、无倾斜 |

### 2.4 `Workspaces\<guid>.xwsp` 站点实例 `Value`

| 字段 | 含义 / 处理 |
|---|---|
| `InternalID` | 实例 id（本模块作为 `node.id`） |
| `BaseTemplateGuid` | → `xsit` |
| `ConnectorTemplateGuid` | → `xcon`；**空站点恒为 `00000000…`** |
| `Adjustment{orientation,origin}` | 实测全部 nil(11375) 或 单位阵+零原点(21645)；从不参与 |
| `Orientation` | 实测 33020 条全空 |
| `IgnoreOrientationOffset` | 32018 false / 50 true（这 50 个站点本身 Orientation 为单位阵，等价无影响） |
| `ConnectedComponent` | 非空 = 占用；空 = 未占用（本文件 61 占用 / 277 空） |
| `ConnectedComponent/LabwareName` | `KeyValueOfstringstring`，`Key=default`，`Value=显示名` |
| `ConnectedComponent/CarrierOrLabwareTemplateGUID` | 实际放的 xcmp（6610 条全部能在 Components 里找到） |
| `ConnectedComponent/BaseLocationIdentifier` | = 所属 site 的 `InternalID`（6860/6860 吻合） |
| `ConnectedComponent/BaseLocationConnectorIdentifier` | = 所属 site 的 `ConnectorTemplateGuid` |

---

## 3. 坐标 / 单位 / 朝向：证据链

1. **单位 = mm**：`1080 Base Unit` 的 `Dimension = 1979 × 606.5 × 137`，与其渲染网格几何一致（Lead 已单独验证 `Meshes\0b4f4340….xmsh`）。甲板阵列 `SiteSpacingInX = 25` 且共 72 格：`84.5 + 71×25 = 1859.5 < 1979`，闭区间自洽。
2. **X = 宽度方向**：72 格阵列沿 X、间距 25 mm，实测每个已占用甲板格子的子件 X 恰好落在 `84.5 + 25k`（k=0,7,9 → 84.5 / 259.5 / 309.5，逐个核对通过）。
3. **Y = 深度方向**：甲板槽 `PositionInParent.Y = 80`，连接器 `(0,−80,0)` → 子件 Y=0；同一组件模板里更深的槽位 Y 递增（`Worktable_Segment` 类 `61mm Nest` 的 Y = 37.5/133.5/229.5/325.5/421.5，步长 96）——与 606.5 的台深自洽。
4. **Z = 上**：`6 Nest Incubator` 槽位 Z=190.1、`9 Nest Hotel` 沿 −Z 每层 −28、`Stacker Tower 16 Nest` 沿 +Z 每层 45 → 只有 Z 为上时这些数值才有物理意义（层叠塔向上）。
5. **旋转只有绕 Z**：547 个 `xsit/Orientation` + 10604 个 `xcon/Orientation` 的 3x3 全是 0/90/180/270°，无倾斜；`xcon` 侧逐条验证：`det = +1` **10604/10604**，纯绕 Z（`m02=m12=m20=m21=0, m22=1`）**10604/10604**，角度分布 **0° 6677 / 180° 3927 / 其它 0**。输出里 `rot_z_deg` 分布：0°×378、180°×2、270°×20（270 = 站点 90° + 连接器 180° 复合）。
6. **站点 Orientation 参与放置**：`Nest 6 Grid Cutout_Cutout_CPAC_Portrait_Site` 的 `Dimension = 129 × 89`（横向数字）却带 90° 旋转，名字写着 `Portrait` → 旋转后才是竖放的物理朝向；`4 Nest Hotel`（128×86, 90°）同理。故本模块把 `Rz(xsit.Orientation)` 计入站点坐标系。
7. **`Adjustment` 不可信**：全库 33020 个站点实例，`Adjustment` 只有 nil 或单位阵+零原点两种形态，**所以"用 Adjustment 覆盖模板位置"这条路径在本机数据上从未触发**——本模块仍实现了它（触发时 `pos_source="adjustment"`），可复现地证明它不生效。

---

## 4. 矩阵约定（渲染器请按此解释）

- 列向量 4×4：`world = M @ [x,y,z,1]ᵀ`，`M[i][3]` 是平移，`M[3] = [0,0,0,1]`。
- `matrix` 是**绝对矩阵**（父链已累乘）；`local_pos` 是本节点相对父节点施加的平移（未旋转前的原始值）。
- 组合方式：`M_child = M_parent · T(local_pos) · R(rot)`；站点层 `rot = xsit.Orientation`，子件层 `rot = xcon.Orientation`。
- 相邻节点的自洽性是可验证的：`M_node[0:3][3] == M_parent[0:3][0:3] · local_pos + M_parent[0:3][3]`，**实测 400/400 全部成立**（见 §7 验证脚本）。

---

## 5. 站点阵列展开（本任务最容易搞错的一环）

### 5.1 序号 → 格子：**Z 最快，其次 Y，最后 X**（以代码为准）

代码（`worktable.py:ArrangementTemplate.grid_offset`）是：

```
iz = key % sz;  iy = (key // sz) % sy;  ix = key // sz // sy   # Z 最快
offset = (ix*spx, iy*spy, iz*spz)
```

本文件早期版本写的是 `key = (z*SitesInX + x)*SitesInY + y`（Y 最快、Z 最慢），**与代码不一致**。
两者只在 `Sy>1 且 Sz>1` 时才有差别，而全库没有这种组合（32 个 `SitesInZ>1` 的模板全部 `Sx=Sy=1`），
**所以当前输出没有任何差异**；但公式必须以代码为准，别再按旧公式重写解析器。

**证据链（按可复现的那一条改写）**：

1. `24 Eppendorf Adapter`（`SitesIn=(6,4,1)`，24 条 offsets）呈现 **6 块 × 4 键**的结构
   （`block0 = 0/.001/.002/.003`、`block1 = .001/.002/.003/.004`…），**每 4 个键复位一次，4 = `SitesInY`**。
   这是支持"Y 比 X 快"的那一条真证据。
2. 该结构能携带遍历顺序，是因为 `SiteOffsets` 的 `Key` **覆盖 `0…Sx*Sy*Sz−1`，是按槽位序号存储的**
   （4137 条 / 4290 个槽位），不是另一个与遍历无关的旁表。
3. 早期版本用"`SiteOffsets` 浮点噪声块长恒等于 `SitesInY`"作论证——**按位复算不成立**：
   `4x24 13x100mm Tube Runner` 的 96 条 offsets 全是 ±0.0（只有零的符号在交替），
   `1x24 Tube Rack 13mm` 全为 0；按位周期一律是 `Sx*Sy`（整张阵列）而不是 `Sy`。该论证已从证据链里删除。
4. 影响面：全库 **27 个多轴模板**（`Sx>1 且 Sy>1`）只有 **2 个**在 118 个工作区里被实例化，
   且 **8 次实例化全部满员**（`4x24 10mm Tube Runner no Tubes` 7 次 96/96、`24 Eppendorf Adapter` 1 次 24/24）。
   满员矩形阵列在两种次序下**槽位集合完全相同**，只有"哪个 key 落到哪个格子"的标签不同 →
   **即使次序写反，这三份产物的坐标一个也不会变**。

### 5.2 站点尺寸 vs 阵列间距

`xsit.Dimension` 是**站点自身**的尺寸（甲板格 25×446×1），不一定等于组件占位（`4 FCA DiTi Nest` 150×583.5×4 会跨 6 个甲板格）。二者不要混用：`size` 输出的是**该节点自己的** `Dimension`。

### 5.3 `SiteOffsets` 到底是什么：**逐槽位绝对修正量，不是噪声**

实测（`python core\worktable.py audit out\wt_offsets_audit.json`，分母写清）：

| 指标 | 实测 | 分母 |
|---|---|---|
| 非零条目 | **913** | 4137 条条目（1063 个 `ArrangementTemplate`；609 个 `xcmp`） |
| 最大分量 | **480.000 mm**（`5 Landscape 7mm Nest_FES`，`Key=5`，`(0,-480,0)`） | 同上 |
| 条目数 ≠ `SitesInX*SitesInY*SitesInZ` 的模板 | **153** | 1063 个模板（`Sx*Sy*Sz` 之和 4290 vs 条目 4137） |
| 本产物的非零槽位 | `wt_tree` 9 / `wt_full` 12 / `wt_gv` 9 个站点，最大分量绝对值 **226.666 mm** | 338 / 334 / 338 个站点 |

- **丢掉 `SiteOffsets` 会让至少 5 个模板的槽位塌陷**：`5 Landscape 7mm Nest_FES`（`SitesInX=1`、
  `SitesInY=6`、`SiteSpacingInY=0`，偏移 `-89.5/-192/-288/-384/-480`）的 **6 个槽位会全部重合**；
  同理还有 `7 plus 8 10ml to 20ml Tilted Vial Runner`（`(0,23,-5)`）、`2x12 3ml to 4ml Tilted Vial Runner`
  （`(0,15,-3)`）、`Carousel Left Tower 19mm 25 Nest`（逐层 −4.5 mm 递减）等。
- 因此本模块**按其语义相加**（`PositionInParent + 网格 + SiteOffsets`），并且把每个站点的偏移量
  **显式写进产物**：site 节点字段 `site_offset: [x,y,z]`（此前只存在于 `evidence` 字符串里）。
- 那 153 个"条目数不齐"的模板，**目前全部是"少一条"**：某个槽位的修正量为全 0 时厂商没有写出该
  `KeyValue`，缺的 key 解析为 `[0,0,0]`，**位置不受影响**。清单见 `audit` 的 `mismatch` 段
  （模板名 / `SitesIn` / `Sx*Sy*Sz` / 实际条目数 / 缺哪些 key）。
- 用途仍未证实：480 mm / 23 mm / 15 mm 这种量级更像**真实布局修正**（把一个阵列手工摊开），
  与"z-fighting 抖动"肯定不是一回事；`0.001` 级的条目可能才是抖动。按"绝对修正"处理是安全的。

---

## 6. 空值 / nil 回退表

| 情况 | 实测数量 | 处理 | 输出标记 |
|---|---|---|---|
| 工作台自身 `Position_in_parent` 为单位阵 | 118/118 | 直接用（= 原点） | 根节点 `pos_source="none"`，并另存 `worktable.position_in_parent_*` 与 `reference_point` |
| `Arrangement/TemplateID` 在父组件里找不到（stale） | 11 个工作区触发；52 个站点实例（2 个旧 TemplateID） | **按 site guid 签名反查同组件内的模板**；保留全部候选集，并列时不静默取第一个 | `pos_source="template"`，`evidence.position` 标注 `matched by site-guid`，节点加 `position_stale_fallback=true` / `position_stale_candidates=[[重叠槽位数, InternalID],…]` / `position_stale_tie`，计数进 `meta.store_statistics.position_stale_fallback`（并列另计 `position_stale_tie`） |
| 同一 `xcmp` 内有多个同 `InternalID` 的 `ArrangementTemplate` | **38 个组件 / 40 组 / 228 条多余元素**（全库）；118 个工作区里 112 个命中，630 个 arrangement、1062 个站点 | **按站点自己的 `BaseTemplateGuid` 选副本**（各副本的 site-guid 集合两两不相交；实测 1062/1062 个站点恰好命中 1 个副本，0 未解析）；0 或 >1 命中才退回"最后一个副本"并标记 | 节点 `arrangement_candidates=N`（仅 N>1）+ `arrangement_copy_selected=副本序号`（稀疏 `site_key_workspace` 当副本内 key 与工作区 key 不同）；未解析时 `arrangement_copy_unresolved`；计数 `arrangement_ambiguous` / `arrangement_copy_resolved` / `arrangement_copy_unresolved`；清单见 `audit` 的 `duplicate_internal_ids` 段 |
| `Adjustment` 非单位 | 0 / 33020 | 不参与（代码支持，未触发） | `adjustment_applied=false` |
| 站点 `Orientation` 为空 | 33020/33020 | 单位阵 | — |
| 占用站点但 `ConnectorTemplateGuid` 为空 | 0 | 先按 (site,component) 查 xcon，再退到该站点的 default | `pos_source="connector_default"` |
| 完全查不到连接器 | 0 | 子件落在站点原点并显著记录 | `pos_source="none"` + `evidence.connector_warning` |
| 组件/站点/网格文件缺失 | 0（118 个工作区全量） | 该节点 `size=null`/`mesh_guid=null` | `missing_component` 等计数在 `meta.store_statistics` |

**`pos_source` 取值**：`template`（来自 ArrangementTemplate）· `adjustment`（来自实例 Adjustment）· `connector`（来自 xcon，子件层）· `connector_default`（连接器 guid 不可用、从站点 default 清单里挑的）· `worktable`（根）· `none`（该层确无位置数据）。规范里要求的 `template|adjustment|none` 都保留，只是把真实存在的另外几类显式命名，避免把"连接器给的偏移"伪装成"模板给的"。

**`pos_source_class`（收敛字段，新）**：每个节点另带 `pos_source_class ∈ {template, adjustment, none}`，映射固定为
`template→template`、`adjustment→adjustment`、`connector/connector_default/worktable/none→none`
（`none` 的含义是"模板层与调整层都没有给偏移"，真实来源仍看 `pos_source`）。映射表同时写进 `meta.pos_source_class_map`。
本产物分布：`{'template': 338, 'none': 62}`（338 site + 61 component + 1 根）。

**`position_fallbacks` 的语义（写清）**：它是**两个不同层的合计**——
`position_fallbacks_template`（该 site 一个 ArrangementTemplate 都没解析出来）+
`position_fallbacks_connector`（站点有子件但既无连接器 guid、也无 default 连接器）。
早期版本只写一个总数，于是"52 个站点走了 stale 回退"与"`position_fallbacks = 0`"能同时成立而不矛盾；
现在 stale 回退单独计 `position_stale_fallback`，三层不再混。

---

## 7. 输出规模、坐标范围、验证结果

### 7.1 本产物（`out/wt_tree.json`，RuntimeWorkspace）

```
workspace : 00000001-4321-aaaa-ffff-000000000000.xwsp  (RuntimeWorkspace, mtime 2026-10-31T14:30:11)
nodes     : 400 = worktable 1 + site 338 + component 61
sites     : occupied 61 / empty 277       ← 空站点全部保留，带 occupied=false
pos_source: template 338 / connector 61 / none 1(根)
pos_source_class: template 338 / none 62  ← 收敛字段（新）
rot_z_deg : 0°×378 / 180°×2 / 270°×20
深度分布  : 0:1, 1:134, 2:14, 3:141, 4:43, 5:60, 6:4, 7:3
根节点    : mesh_origin_z="top", render_offset=[0,0,-137]   ← 新字段，(min 直接子站点 z = -137) == -size_z
重叠自检  : 非嵌套 5 对，最大 0.8775（7mm Nest[027] vs BioShake T ELM[001]）  ← meta.overlaps_top
bbox(mm)  : min = [-152.0, -136.9, -606.7]
            max = [ 2131.0,  764.5,  701.0]
            size= [ 2283.0,  901.4, 1307.7]
```

数值解释：X −152…2131（甲板 0…1979 + 左侧 Carousel/Extension 外扩）；Y −136.9…764.5（台深 606.5 + 前后外挂）；
Z −606.7…701.0（负：甲板下方的 Carousel/Stacker 塔；正：96 吸头盒、Incubator、Stacker 塔向上）。1080 基座本身在原点、单位阵。

### 7.2 交叉验证（全部通过）

| 检查 | 结果 |
|---|---|
| 工作区 XML 里 `KeyValueOfintSite` 数 == JSON site 节点数 | 338 == 338 |
| 非空 `ConnectedComponent` 数 == JSON component 节点数 | 61 == 61 |
| 非空 `LabwareName` 数 | 62 = JSON 61 + **Frame 自身**的 `LabwareName="myWT"`（已并入 `worktable.labware_name`） |
| 4×4 旋转块正交且 det=+1 | 400/400 |
| `M_child.t == M_parent.R·local_pos + M_parent.t` | 400/400（误差 <1e-6） |
| 非有限浮点数 | 0 |
| 网格文件存在 | **三个口径分开写**：① 本文件 `59/59` 个带网格的组件节点命中 `.xmsh`；② 模板层 `xcmp` 内 `WorktableMesh` 引用 **499 条 / 246 个唯一 guid / 缺失 0**（分母 609 个 `xcmp`）；③ **118 个工作区里带 mesh 的组件实例节点 6138 个**（分母 6609 个组件实例节点 / 38795 个节点），缺失 0，实例层去重 62 个 guid。早期版本把 ③ 写成"6138 个引用"，口径没交代 |
| AABB 重叠自检（新） | `worktable.py overlap <json>`：排除祖先-后代、排除站点线框后，`wt_tree` 只有 **5 对**非嵌套相交，最差 `7mm Nest[027]` vs `BioShake T ELM[001]` = **0.8775**；`wt_full` **2 对**，最差 `QC_Eccentric` vs `QC_FES Centric Nest` = **0.3578**。这三对是**源数据冲突**（同一座上放了两件），不是解析错；详见 `probe/FIX_placement.md` §5 与产物 `meta.overlaps_top` |
| 连接器↔组件一致 | `xcon.SiteGuid == site.BaseTemplateGuid` 6860/6860；`xcon.ComponentGuid == CC.CarrierOrLabwareTemplateGUID` **6835/6860**，25 条过期绑定（同一 connector guid 在多个旧工作区里仍指向老组件） |
| 118 个工作区全量解析 | 118/118 成功，0 异常；合计 38795 节点（32068 site + 6609 component + 118 worktable）；stale 回退命中 11 个工作区、并列 0 次 |

### 7.3 `auto` 是怎么挑的（数据驱动，可复现）

`python core\worktable.py auto out\wt_tree.json` 的打分依据：

1. `Payload/ObjectName == "RuntimeWorkspace"` → `00000001-4321-aaaa`（运行时容器名，另有 `ObjectAttributes/VisionX/Worktable/DontShowInControlbar` 属性）；
2. 文件 mtime 最新：`2026-10-31 14:30:11`，而其余 117 个都停在 `2026-10-30 15:28` —— 只有它在被运行时改写；
3. 结构最丰富：`LabwareName` 非空 62 个、占用站点 61 个（注意：`Worktable-XiaAiGuo` 等大工作区 LabwareName 计数更高 136，但**没有 RuntimeWorkspace 名、mtime 更旧**，所以不选）。

三项证据指向同一个文件，**不是盲信文件名**。选择理由写在 `meta.auto_choice`。

---

## 8. 关于"整机外壳"的三个明确答复（给 Lead）

1. **`CreateChildrenComponents` 不是外壳开关**：全库 1063 个 `ArrangementTemplate`，`CreateChildrenComponents` **一律 `false`**（`RenderMyChildren` 一律 `true`）。不存在"模板自动生成墙体"的实例。
2. **`xsit` 里没有直接指向默认子组件的字段**：`CompatibleFootPrints` 是占位族字符串，`TypeName`/`LocationGroupName` 只是命名；547 个 xsit 的 `Reference` 全是 `WorktableConnector`（**10115 条**，每文件 0–248，均值 18.5），**没有 mesh 也没有 component 引用**。
3. **答案在 `Connectors\*.xcon`，必须解析它**：`ConnectorTemplate` = `{SiteGuid, ComponentGuid, IsDefaultConnector, PositionInParent, Orientation}`，这就是"站点 → 子组件 + 偏移 + 旋转"的唯一权威表。工作区实例用 `ConnectorTemplateGuid` 指向其中一条，所以**每个已占用站点的子件位置本来就在 xcon 里**——我已在 `out/wt_tree.json` 里把它乘进绝对矩阵（`pos_source="connector"`）。

**外壳能不能自动补齐？** 能，但只能"猜"，而且证据显示不该无条件猜：

- **266 个空站点**（分母 277 个空站点 / 338 个站点实例，RuntimeWorkspace）有至少 1 个 default 连接器；按**空站点**统计 default 个数直方图为
  `0:11, 1:21, 3:14, 4:49, 5:10, 7:1, 11:55, 12:2, 14:6, 16:1, 30:15, 55:63, 68:23, 70:6`，
  **最大值 70**（`f1111111-…-49` = `MPBoxHigh_Nest61mm_Pos`，6 个站点各挂 70 条）；**55 出现在 63 个空站点上**。
  一个站点挂 55/70 条 default 显然是**可选清单**，不是实例。早期版本写的 `1:144,2:35,3:30,…` 是另一个口径（把已占用站点也算进去），已改。
- 于是本产物把"空站点 + 候选子件"放进 `shell_candidates`（266 条 = 有 ≥1 个 default 的空站点数，含 `default_count`、`ambiguous`、站点绝对矩阵），**不塞进 children**，以免渲染出成千上万个重叠的幽灵件。
- 需要整机图时加 `--expand-defaults`：只对 **default 恰好 1 个**的站点实例化（本工作区 21 个，标注 `kind="component_candidate"`、`speculative=true`、`occupied=false`），例如
  `Front Wall 1080`、`Plexiglas Pane`、`Barcode Scanner`、`96 Well Flat_1`。命令见 §10。
- 至于"整机外壳是否真的存在于这台机器上"，`.xwsp` 只说明**用户摆了什么**：本工作区里 `FrameSideWallLeft/Right` 是**已占用**站点（有 ConnectedComponent 和 LabwareName），而 `Front Wall 1080`、`BackWall` 仍是空站点。真正的整机配置属于 `InstrumentConfigurations\*` / `*.xcfg`（本任务未涉及），不要从工作区反推外壳清单。

---

## 9. 我没能解释的字段 / 存疑点（诚实清单）

1. **基座网格的局部 Z 朝向（已下沉为数据字段，见 §9.1a）**：`1080 Base Unit` 的 `Dimension.Z = 137`，其 `BoundingBox` 子盒也都以 `z=0` 起、高 137；而甲板槽位在 `z=-4`、侧墙/前墙/背墙站点在 `z=-137`、塔类向上到 `+701`。这说明**台面≈z=0、137 mm 的框架体积在 z∈[−137,0]**；但 `D:\RE\mesh_clean3\0b4f4340….obj` 的顶点 Z 是 `0…+0.137`（含 1.98/0.607/0.137，单位米）。二者必有一个被归一化过。**其余所有相对放置不受影响。**

   **9.1a 结论与判据（不再靠消费者按名字猜）**：根节点现在自带
   `mesh_origin_z` / `render_offset` / `render_offset_basis`，判据是**从数据算的**：
   根节点 `min(直接子站点 z)` 是否等于 `-size_z`（容差 5 mm）。三份产物都命中：
   `wt_tree`/`wt_gv` 的 134 个直接子站点 z 直方图 = `{-137: 4, -4: 78, 0: 52}` → min = **−137** = `-size_z` → 容差内 →
   `mesh_origin_z="top"`、`render_offset=[0,0,-137]`（`wt_full` 同样）。`-137` 的 4 个站点就是
   侧墙/前墙/背墙站点（`WorktableFrame_SideFrameWallSiteLeft` 等，`local_pos=(-5,-18,-137)`），
   这正是"框架底面"；`-4` 的 78 个是甲板格。**矩阵本身没有预移**（预移会打断已有消费者），
   位移只作为字段给出。
   **符号也是判定的**（`render_offset_basis.sign_check`）：对 `{−size_z, 0, +size_z}` 三个候选算
   "墙站点到箱底距离 + 箱内站点数"，只有 `−137` 同时满足（0.000 mm / 134 个全在内；`0` → 137 mm / 52 个；
   `+137` → 274 mm / 0 个）→ `sign_determined=true`，不是"两解都行"。详见 `probe/FIX_placement.md` §11-2。
2. `Worktable/Reference_x0020_in_x0020_parent`（`Reference_Point = (5,18,141)`，118 个文件里 117 个同值、1 个 `(0,0,260)`）：无任何字段引用它，语义不明（疑似机器人参考点/RGA 示教位）。
3. `OrientationToMaster = SideBySideWithMaster`：字符串枚举，取值只出现这一种，未解。
4. `Adjustment` 从未非空 → "调整量"在真实数据里如何产生（夹具校正？）无法从本机数据反推。
5. `IgnoreOrientationOffset` 语义按字面实现（true 时不施加 `xsit.Orientation`）；可验证样本全落在单位阵站点上，**逻辑未被数据检验**。
6. 25 条 `xcon.ComponentGuid` 与工作区 `CC.CarrierOrLabwareTemplateGUID` 不一致（同一 connector guid `7cf7453e`，出现在旧工作区）：本模块以**工作区**的 guid 为准（它才是"摆了什么"），xcon 只取位置/旋转。
7. `SiteOffsets` 的用途仍未证实，但**量级已实测**（913 条非零、最大 480 mm、153 个模板条目数不齐），按"逐槽绝对修正"相加处理；详见 §5.3。早期"0.001–0.005 mm 微偏移"的说法作废。
8. `GenerateLabwareItems/GenerateLabwareItem`（80 个 xcmp，字段 `Connector`+`Sites/int`）会"凭空生成"虚拟载架项，未解析；`GenTempl/Sites/SubItems` 同。
9. **阵列枚举顺序**：以代码为准 = Z 最快、其次 Y、最后 X（`iz = key % sz` 等）。语料无 `Sy>1 且 Sz>1` 的模板，故"Z 与 Y 谁更外层"无法用数据判定，也不影响当前输出；见 §5.1。
10. 站点层 `Orientation` 与连接器层 `Orientation` 的**施加顺序**按 `M_site·R_site·T_conn·R_conn` 实现；数据里没有能区分"先站点后连接器"与"先连接器后站点"的样本（两者只在站点非 90/270° 且有非零连接器偏移时才不同，全集里这种组合只出现在 `4 Nest Hotel` 一处，且两解只差一次转置）。
11. `WellDataDictionary` / `WellBarcodeDataNew` / `TipStatus` / `WorkspaceDeltaLevel` / `ReservedBy` / `CustomAttribute`：原样抄进 `labware`（或忽略），含义未解，本任务不需要。
12. `LidIdentifier`：始终等于 `00000000…` 或一个 guid，未验证是否真实盖子在位。

---

## 10. 可复现命令

```bat
:: 0) 环境
cd /d D:\RE\fluentai-ot
python -V                :: 3.11.9

:: 1) 生成主产物（auto 选 RuntimeWorkspace，400 节点）
python servers\fluent-mcp\core\worktable.py auto out\wt_tree.json

:: 2) 指定工作区
python servers\fluent-mcp\core\worktable.py "C:\ProgramData\Tecan\VisionX\DataBase\SystemSpecific\Worktable\Workspaces\00000001-4321-aaaa-ffff-000000000000.xwsp" out\wt_tree.json

:: 3) 连"唯一 default 的空站点"一起实例化（+21 个候选件，标 speculative）
python servers\fluent-mcp\core\worktable.py auto out\wt_tree.json --expand-defaults

:: 4) 只出实例树、不要 shell_candidates 清单
python servers\fluent-mcp\core\worktable.py auto out\wt_tree.json --no-shell

:: 5) 从包目录里跑（等价写法）
cd servers\fluent-mcp
python core\worktable.py auto ..\..\out\wt_tree.json

:: 6) 肉眼核对任意 VxData 文件结构
python tools\vx_dump.py "…\Components\11111111-1234-aaaa-ffff-000000000001.xcmp" 14 3
python tools\vx_outline.py "…\Connectors\8899f1c9-83ab-446e-bd76-356b778369db.xcon" ConnectorTemplate 1

:: 7) 独立复核产物（正交性/父子链/计数/包围盒，全不依赖 core 里的解析逻辑）
python tools\wt_debug_check_out.py

:: 8) 118 个工作区全量回归（0 失败）
python tools\wt_debug_all.py

:: 9) 枚举顺序证据（以代码为准：Z 最快；数据只钉住 Y 比 X 快）
python tools\wt_debug_order.py
python probe\fixplacement_scan.py offsets

:: 10) 连接器↔组件一致性、xsit 旋转分布、非零 SiteOffsets
python tools\wt_debug_validate.py
python tools\wt_debug_orient.py
python tools\wt_debug_nz.py

:: 11) 模板级诊断（P1-1）：153 个"条目数不齐"的模板 + 40 组同 InternalID 副本
python servers\fluent-mcp\core\worktable.py audit out\wt_offsets_audit.json

:: 12) 重叠自检（P1-4）：排除祖先-后代后的 AABB 相交比，前 20 对
python servers\fluent-mcp\core\worktable.py overlap out\wt_tree.json --top 20
python servers\fluent-mcp\core\worktable.py overlap out\wt_full.json
::   --include-nested 连父子对一起看（朴素口径，会看到"载架套耗材"）
```

Python API（供渲染器直接调）：

```python
import sys; sys.path.insert(0, r'D:\RE\fluentai-ot\servers\fluent-mcp')
from core import worktable as wt

comp = wt.load_component('11111111-1234-aaaa-ffff-000000000001')
#   comp.name / dimension / mesh_guid / mesh_name / footprint / functional_group
#   comp.arrangements[internal_id].position / sites_in / spacing / grid_offset(key)
site = wt.load_site('f1111111-1234-aaaa-ffff-000000000099')
#   site.type_name / dimension / orientation / location_group
conn = wt.load_connector('8899f1c9-83ab-446e-bd76-356b778369db')
#   conn.component_guid / site_guid / is_default / position / orientation

nodes = wt.resolve_workspace(r'…\Workspaces\00000001-4321-aaaa-ffff-000000000000.xwsp')
#   默认返回 list[Node]（每台工作台一个根，通常是 1 个）；
#   需要统计就传 with_stats=True，拿 (nodes, stats)。
nodes, stats = wt.resolve_workspace(path, with_stats=True)
#   node 含 id/uid/name/kind/template_guid/component_guid/mesh_guid/mesh_name/
#   mesh_file/matrix/local_pos/size/pos_source/occupied/rot_z_deg/site_index/
#   grid_index/parent_uid/depth/labware/evidence/children
```

---

## 11. 节点字段速查（`out/wt_tree.json`）

| 字段 | 说明 |
|---|---|
| `id` | 实例 GUID（site 用 `InternalID`，组件用 `ConnectedComponent/InternalID`，避免重名） |
| `uid` | 层级路径（`wt:myWT/s12/cc/s3`），**唯一、稳定、可排序**，建议渲染器用它做 key |
| `name` | 显示名：组件 = `LabwareName`（如 `7mm Nest[006]`），站点 = `xsit.TypeName` |
| `kind` | `worktable` · `site` · `component` · `component_candidate`（仅 --expand-defaults） |
| `template_guid` | site → xsit guid；component → xcmp guid |
| `mesh_guid` / `mesh_name` / `mesh_file` | 网格 guid / 模板里的 Renderer 名 / 解析出的 `.xmsh` 绝对路径（站点恒为 null） |
| `matrix` | **绝对 4x4**（列向量约定） |
| `local_pos` | 本节点相对父节点的平移（未旋转原值） |
| `size` | 本节点 `Dimension`（mm，未旋转） |
| `pos_source` / `occupied` | 见 §6 / 空站点 `false` |
| `pos_source_class` | **新**：`template` / `adjustment` / `none` 三值收敛字段（`connector*`、`worktable`、`none` → `none`，原值仍在 `pos_source`）；映射在 `meta.pos_source_class_map` |
| `site_offset` | **新**（site 节点）：该槽位 `SiteOffsets` 的原始修正量 `[x,y,z]`（0…480 mm 级，**不是噪声**，见 §5.3）；无该 key 时为 `[0,0,0]` |
| `mesh_origin_z` / `render_offset` / `render_offset_basis` | **新**（根节点）：网格局部原点在顶面/底面、渲染应加的位移（本产物 `[0,0,-137]`）、以及判据与数字（`min(直接子站点 z)` vs `-size_z`，容差 5 mm） |
| `arrangement_candidates` | **新**（仅当 >1）：该站点的 `ArrangementTemplate/InternalID` 在同一 `xcmp` 里有几个同 ID 副本 |
| `arrangement_copy_selected` / `site_key_workspace` | **新**（稀疏）：选中的副本序号（文档顺序 0 起）；副本内该 xsit 的槽位 key 与工作区 key 不同时保留原值 |
| `arrangement_copy_unresolved` | **新**（稀疏）：0 或 >1 个副本命中时写原因，此时位置退回"最后一个副本" |
| `speculative_config_support` / `speculative_basis` | **新**（仅候选件与 `shell_candidates`）：仪器配置交叉判断 `absent`/`present`/`no_gate` + 依据 |
| `position_stale_fallback` / `position_stale_candidates` / `position_stale_tie` | **新**（仅当 stale TemplateID 被回退命中）：是否走了 site-guid 回退、候选集 `[[重叠槽位数, InternalID],…]`、是否并列 |
| `rot_z_deg` | 从绝对矩阵反推的绕 Z 角 |
| `site_index` / `grid_index` | 槽位序号 / 在 `SitesInX/Y/Z` 里的 `[ix,iy,iz]` |
| `labware` | `{name, barcode, base_location_identifier, base_location_connector, lid_identifier, tip_status, workspace_delta_level, show_label, template_guid}`（空站点为 null） |
| `evidence` | 该节点每个数值的**出处字符串**（哪个文件的哪个字段、怎么算出来的） |
| `children` | 子节点数组 |
