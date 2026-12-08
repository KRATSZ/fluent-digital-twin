# 修复记录：Tecan 工作台装配树解析器（FIX_placement）

修复手：fix-placement（子代理）· 时间 2026-10-31
输入：`probe/REVIEW_placement.md`（审查报告，238 行）+ `probe/FINDINGS_worktable_placement.md`（作者自述）
改动范围（未越界）：`servers/fluent-mcp/core/worktable.py`、`out/wt_tree.json`、`out/wt_full.json`、
`out/wt_gv.json`、`probe/FINDINGS_worktable_placement.md`、本文件、`probe/fixplacement_*.py`（新增 8 个调试脚本）、
以及一个**新产物** `out/wt_offsets_audit.json`（P1-1 要求的"单独列一个诊断输出"，按 `out/` 里既有
`bounds_check.json` / `component_index.json` 的惯例放）。
**没动** `tools\*`、`core\xmsh.py`、`core\x3d.py`、`assets\*`、`docs\*`；**没有改放置算法**（除 P1-3 的字段外）。

---

## 0. 一句话结论

审查报告的 P1-1 / P1-3 / P2-3 / P2-4 / P2-5 与新增的 P1-4 全部按条修完；**位姿链一位没动**：
用修复前的模块快照（`probe/fixplacement_baseline_worktable.py`）与修复后的模块并排重算三份产物，
**逐节点矩阵最大偏差 = 0.0，节点数 400 / 446 / 400 与 bbox 全部与审查基准逐位相同**。
另外在复算过程中发现一个**审查与作者都没抓到的真问题**（同 `InternalID` 的 `ArrangementTemplate`
被 dict 折叠，影响 112/118 个工作区、`wt_tree` 25 个站点、最大 488 mm 位移），已按纪律**只诊断、不修**，
见 §7-1；这条需要 Lead 拍板（修它会动坐标）。

---

## 1. 回归基线（先证明"没改坏"，再谈改了什么）

```
> python probe\fixplacement_verify.py
wt_tree 400 400 delta 0.0 bbox {'min': [-152.0, -136.9, -606.7], 'max': [2131.0, 764.5, 701.0], 'size': [2283.0, 901.4, 1307.7]} equal True
wt_full 446 446 delta 0.0 bbox {'min': [-152.0, -210.0, -991.0], 'max': [2131.0, 824.0, 701.0], 'size': [2283.0, 1034.0, 1692.0]} equal True
wt_gv   400 400 delta 0.0 bbox {'min': [-152.0, -136.9, -606.7], 'max': [2131.0, 764.5, 701.0], 'size': [2283.0, 901.4, 1307.7]} equal True
```

同一命令还逐 `kind` 比对了字段集：`lost_fields = worktable[] / site[] / component[]`（**没有任何字段被删或改名**），
`new_fields = worktable[mesh_origin_z, pos_source_class, render_offset, render_offset_basis] /
site[arrangement_candidates, pos_source_class, site_offset] / component[pos_source_class]`。
全库回归：

```
> python probe\fixplacement_allws.py
workspaces 118 / failed [] / nodes_total 38795
by_pos_source {"none": 118, "template": 32068, "connector": 6609}
workspaces_with_stale_fallback 11 / stale_tie 全 0 / arrangement_ambiguous_sites_total 1062
```

（38795 = 118 + 32068 + 6609，与审查报告"118/118 成功、合计 38795 节点"一致。）

三份产物的重出命令与输出：

```
> python servers\fluent-mcp\core\worktable.py auto out\wt_tree.json
auto -> ...\Workspaces\00000001-4321-aaaa-ffff-000000000000.xwsp  (Payload/ObjectName='RuntimeWorkspace'; newest mtime=2026-10-31T14:30:11; labware_names=62 occupied_sites=61)
nodes     : 400  {'worktable': 1, 'site': 338, 'component': 61}
sites     : {'occupied': 61, 'empty': 277}
pos_source: {'none': 1, 'template': 338, 'connector': 61}
bbox mm   : min=[-152.0, -136.9, -606.7] max=[2131.0, 764.5, 701.0] size=[2283.0, 901.4, 1307.7]

> python servers\fluent-mcp\core\worktable.py "...\5508f783-2f47-4d9d-b4f0-d8b1d8604c3f.xwsp" out\wt_full.json
nodes     : 446  {'worktable': 1, 'site': 334, 'component': 111}
pos_source: {'none': 1, 'template': 334, 'connector': 111}
bbox mm   : min=[-152.0, -210.0, -991.0] max=[2131.0, 824.0, 701.0] size=[2283.0, 1034.0, 1692.0]

> python servers\fluent-mcp\core\worktable.py "...\4094aecb-2036-4666-980d-f795c90044c5.xwsp" out\wt_gv.json
nodes     : 400  {'worktable': 1, 'site': 338, 'component': 61}
bbox mm   : min=[-152.0, -136.9, -606.7] max=[2131.0, 764.5, 701.0] size=[2283.0, 901.4, 1307.7]
```

与审查报告基准对齐：**400 / 446 / 400 节点**、`wt_full` 的 `Z min = −991.0`、`X` 极值 `−152 … 2131`，
以及审查独立复算的 446 节点（最大偏差 5.684e-14 mm 是它与原产物的差，我这里与原产物差 **0.0**）。

---

## 2. P1-1 `SiteOffsets` 定性错误（最要紧）

### 2.1 代码（其实是"补显式字段"，不是改算法）
`worktable.py:838-843` 早就把 offsets 加进 `pos[0..2]`，这一点没动；新增的是**把它写进产物**：
site 节点新增 `site_offset: [x,y,z]`（原始 `SiteOffsets[Key]`，无该 key 时为 `[0,0,0]`），
并在 `evidence.site_offset` 里写清出处（文件名 / InternalID / Key）。

```
> python probe\fixplacement_scan.py products
wt_tree : site_nodes 338  nonzero_site_offset 9   max_abs_component_mm 226.666
wt_full : site_nodes 334  nonzero_site_offset 12  max_abs_component_mm 226.666
wt_gv   : site_nodes 338  nonzero_site_offset 9   max_abs_component_mm 226.666
  e.g. wt:myWT/s139/cc/s143/cc/s147  WasteStationTroughRack_Trough_100ml_Wash  [0.0, -226.666, 0.0]
       wt:myWT/s53/cc/s69/cc/s72     FES_Short_TubeFingers                    [0.0, 0.0, 55.9]
```

**这批数字本身就否掉了"≤0.005 mm 无可感影响"**：本产物里就有 113.333 / 226.666 / 55.9 mm 的逐槽修正。

### 2.2 "丢掉 offsets 会塌陷"——现在有实算证据
`probe/fixplacement_scan.py collapse`（同一模板，加/不加 offsets 的槽位坐标）：

```
> python probe\fixplacement_scan.py collapse
5 Landscape 7mm Nest_FES   S=(1, 6, 1) spacing=(9.4, 0.0, 0.0) slots=6
   with    SiteOffsets: 6 distinct positions  [(6.35,517.5,4.0),(15.75,428.0,4.0),(6.35,325.5,4.0),...]
   without SiteOffsets: 1 distinct positions  [(6.35,517.5,4.0),(6.35,517.5,4.0), ... ×6]
Carousel Left Tower 19mm 25 Nest  S=(1,1,25) spacing=(0.0,0.0,-20.5) slots=25
   with    SiteOffsets: 25 distinct positions [(0,0,542.0),(0,0,517.0),(0,0,492.0),...]   ← 修正到 25.0 层距
   without SiteOffsets: 25 distinct positions [(0,0,542.0),(0,0,521.5),(0,0,501.0),...]   ← 20.5 层距
```

即：`5 Landscape 7mm Nest_FES` 的 **6 个槽位会全部重合到同一点**（`SiteSpacingInY=0`），
`Carousel Left Tower 19mm 25 Nest` 的层距会被 WRONG 成 20.5 而不是 25.0 —— offsets 是**布局**，不是抖动。

### 2.3 `audit` 子命令（153 个条目数不齐的模板单独出诊断）
```
> python servers\fluent-mcp\core\worktable.py audit out\wt_offsets_audit.json
component files                 : 609
arrangement templates (raw)     : 1063
  visible through the store     : 835  (duplicates collapse)
grid product sum Sx*Sy*Sz       : 4290
SiteOffsets entries             : 4137  (non-zero 913, max |comp| 480.000 mm)
templates with count mismatch   : 153
duplicate InternalID groups     : 40  (38 components, 228 extra elements)

component                                      SitesIn       prod entries  missing keys
12 Well Flat                                   [1, 1, 1]        1       0  [0]
...
written: D:\RE\fluentai-ot\out\wt_offsets_audit.json
```
JSON 里 `mismatch[]` 每条含：`component / component_guid / file / internal_id / sites_in /
product / entries / missing_keys / duplicate_keys / out_of_range_keys`；
`duplicate_internal_ids[]` 每条含 `copies / origins / sites_in`。
153 条**全部是"少一条"**（缺的 key = 某个全 0 槽位，解析成 `[0,0,0]`，位置不受影响），
`missing_keys` 全为 `[0]`，`duplicate_keys` / `out_of_range_keys` 全空。

### 2.4 文档
`FINDINGS §5.3` / §2.1 表格 / §9-7 全部重写为"逐槽位绝对修正量（913 条非零、最大 480 mm、153/1063 条目数不齐）"，
并写明"丢掉 offsets 会让至少 5 个模板的槽位塌陷（例：`5 Landscape 7mm Nest_FES` 的 6 个槽位全部重合）"。

---

## 3. P1-3 基座的 −137 mm 下沉为数据字段

### 3.1 判据（从数据推，不硬编码名字）
`worktable.py:root_render_offset()`：`min(z of 根节点的直接 site 子节点) == -size_z`，容差 **5.0 mm**。
命中 → `mesh_origin_z="top"`、`render_offset=[0,0,min_child_site_z]`；不命中 → `"bottom"` / `[0,0,0]`。
**矩阵不预移**（预移会打断 `tools/scene_from_tree.py` 这类已自行加偏移的消费者）。

### 3.2 三份产物都命中
```
> python probe\fixplacement_scan.py root
workspace 00000001-...xwsp : root 1080 Base Unit  size [1979.0,606.5,137.0]
   direct_site_children 134  min_child_site_z -137.0  neg_size_z -137.0  abs_diff 0.0  holds True
   child_z_histogram {"-137.0": 4, "-4.0": 78, "0.0": 52}
   example: wt:myWT/s102 WorktableFrame_SideFrameWallSiteLeft local_pos [-5.0,-18.0,-137.0]
（5508f783 与 4094aecb 两个工作区：同上，abs_diff 0.0 / holds True）
```
产物里：
```
> python -c "..."
root fields: {'kind': 'worktable', 'name': '1080 Base Unit', 'size': [1979.0, 606.5, 137.0],
              'mesh_origin_z': 'top', 'render_offset': [0.0, 0.0, -137.0],
              'pos_source': 'none', 'pos_source_class': 'none'}
root evidence mesh_origin:
  derived from this workspace: 134 direct site children of the root Frame,
  z histogram {'-137': 4, '-4': 78, '0': 52}; min z = -137 == -size_z (-137) within 5 mm
  -> mesh local origin is the top face, render_offset [0.0, 0.0, -137.0]
  (the .xmsh/.obj vertices themselves are not re-read here)
```
另外 `meta.root_render_offsets` 把三个工作区的结论汇总成一张表（`uid/name/mesh_origin_z/render_offset/size`），
`meta.mesh_origin_convention` 写明约定，`evidence.render_offset` 写明命中的判据字符串 + `holds=True`。
`FINDINGS` 新增 §9.1a 记录判据与数字（含"−137 的 4 个站点 = 侧墙/前墙/背墙、−4 的 78 个 = 甲板格"）。

---

## 4. P2-3 一批数字（逐条改对，全部分母写明）

`python probe\fixplacement_scan.py numbers` 的实测（下面每条都来自这条命令）：

| 位置 | 原值 | 改后（分母） |
|---|---|---|
| §2.2 xsit `Reference` 条数 | 912 | **10115**（分母 547 个 `xsit`；每文件 0–248，均值 18.49，55 个文件为 0；全部 `WorktableConnector`） |
| §2.3/§3.5 `xcon.Orientation` 分布 | 单位 6677 / 180° 3923 / "4 条" | **6677 / 3927 / 0**（分母 10604）；`det=+1` **10604/10604**，纯绕 Z **10604/10604** |
| §7.2 网格引用 | "6138/6138 命中" | 三个口径分开：① 本文件 **59/59** 个带网格组件节点；② `xcmp` 内 `WorktableMesh` 引用 **499 条 / 246 唯一 / 缺失 0**（分母 609 个 xcmp）；③ **118 个工作区里带 mesh 的组件实例节点 6138 个**（分母 6609 组件实例 / 38795 节点），缺失 0，实例层去重 62 guid |
| §5.3 `SiteOffsets` | 146 条 / ≤0.005 mm / 条目数=积 | **913 / 480 mm / 153 个不符**（分母 4137 条 / 1063 模板） |
| §8 default 直方图 | `1:144,2:35,3:30,…`，最大 55 | 空站点口径 `0:11, 1:21, 3:14, 4:49, 5:10, 7:1, 11:55, 12:2, 14:6, 16:1, 30:15, 55:63, 68:23, 70:6`，**最大 70**（`f1111111-…-49` = `MPBoxHigh_Nest61mm_Pos`，6 个站点各 70 条；55 出现在 63 个空站点上）；分母 277 个空站点 / 338 个站点实例 |
| §5.1 枚举公式 | `key=(z*Sx+x)*Sy+y` | **以代码为准**：`iz = key % sz; iy = (key//sz) % sy; ix = key//sz//sy`（**Z 最快**），并注明"全库无 `Sy>1 且 Sz>1` 的组合，当前无输出差异" |
| §5.1 阵列次序证据链 | "噪声块长 = SitesInY" | 改成审查给的那条：`24 Eppendorf Adapter` **6 块 × 4 键、每 4 键复位，4 = `SitesInY`**，且 `SiteOffsets` 的 `Key` 覆盖 `0…Sx*Sy*Sz−1`（按槽位序号存储）；并补"27 个多轴模板只有 2 个被实例化、8 次全满员，次序写反坐标也不会变"；同时**明写旧论证按位复算不成立**（`4x24 13x100mm Tube Runner` 96 条全是 ±0.0） |

6138 这个数字原来是"引用数"和"实例节点数"混在一起的：我先找到能复现 6138 的唯一口径
（`probe/fixplacement_meshrefs.py`：`component_nodes_with_mesh = 6138`，`components_total = 6609`，
`distinct_mesh_guid = 62`，`missing_xmsh = 0`），再在文档里把三个口径分列。

---

## 5. P1-4 重叠自检（新 CLI + 产物 `meta.overlaps_top`）

### 5.1 实现
`worktable.py overlap <product.json> [--top N] [--include-sites] [--include-nested]`：
每节点用 `(matrix, size)` 算世界 AABB，**排除祖先-后代对（uid 前缀）**，比值 = 相交体积 / 较小盒体积，
降序输出前 N（默认 20）。站点线框默认排除（站点盒会包住已落位的子件，全变成 1.0）；
构建时同一函数跑一遍，**前 10 对写进 `meta.overlaps_top`**（`overlaps_note` 说明口径）。

```
> python servers\fluent-mcp\core\worktable.py overlap out\wt_tree.json --top 20
pairs   : 5 (ancestor/descendant excluded, sites excluded)
ratio   inter mm3 a                                         b
0.8775  171681    7mm Nest[027] 9/cc/s206/cc               BioShake T ELM[001] 9/cc/s219/cc
0.0385  4500      Wash Station Shallow Cleaner_1 ...        Wash Station Waste_1 ...
0.0210  13398     20 Grid Back Extension[001] t:myWT/s5/cc  FrameSideWallLeft[001] myWT/s102/cc
0.0042  819       BioShake T ELM[001] ...                   7mm Nest[006] ...
0.0007  136       BioShake T ELM[001] ...                   7mm Nest[007] ...

> python servers\fluent-mcp\core\worktable.py overlap out\wt_full.json
pairs   : 2 (ancestor/descendant excluded, sites excluded)
0.3578  377884    QC_Eccentric 64/cc/s66/cc                QC_FES Centric Nest 53/cc/s69/cc
0.0385  4500      Wash Station Shallow Cleaner_1 ...        QC_Wash Station Waste ...
```

### 5.2 与审查数字对齐
`probe/fixplacement_overlapcheck.py` 直接点名算比值：

| 审查报告 | 我的复算 | 说明 |
|---|---|---|
| `7mm Nest[027]` vs `BioShake T ELM[001]` = 0.877 | **0.8775** | 非嵌套，进 top |
| `MCA384 Adapter Nest[001]` vs `96 MCA96 Tips[001]` = 0.496 | **0.4961** | 这对在树里是**祖先-后代**（`…/s159/cc` ⊃ `…/s159/cc/s161/cc`），严格口径会剔除；比值本身复现 |
| `QC_Eccentric` vs `QC_FES Centric Nest` = 0.358 | **0.3578** | 非嵌套，进 top |

朴素口径的**对数**按过滤方式而异（含根 64 对 / 去根 14 对；审查报的"46 对"没复现出同一口径），
所以文档里只写"三对样例比值 + 我采用的严格口径对数"，不抄 46。`wt_gv` 与 `wt_tree` 结果相同（5 对 / 0.8775）。

### 5.3 产物
三份产物 `meta.overlaps_top`：`wt_tree` 5 条、`wt_gv` 5 条、`wt_full` 2 条（`wt_tree` 第 1 条 = 0.8775）。
`FINDINGS §7.2` 新增"重叠自检"一行，并在 §0 之外注明"这是**源数据冲突**（同一座上放了两件），不是解析错"。

---

## 6. P2-4 / P2-5

### 6.1 P2-4 stale `TemplateID` 回退不再静默取第一个
`_expand_container()` 改成：把所有"与工作区槽位 guid 集合交集 > 0"的候选**全部留下**
（`[[重叠槽位数, InternalID], …]`，按重叠数降序、InternalID 次序稳定排序），
`并列时`记录候选集并置 `position_stale_tie=true`，不静默取第一个；站点节点新增
`position_stale_fallback`（bool）/ `position_stale_candidates`（候选集）/ `position_stale_tie`（bool），
`evidence.position_stale` 写明"请求的 TemplateID、候选数、最佳重叠、选中项、是否并列"。

计数（`meta.store_statistics`）：
```
position_stale_fallback  11 个工作区命中（wt_tree/wt_full/wt_gv 均为 0，与审查"这三份产物恰好没触发"一致）
position_stale_tie       全库 0（即当前语料没有并列，但分支已在，并列会被记录而不是静默）
position_fallbacks       0（本产物）
position_fallbacks_template   0
position_fallbacks_connector  0
```

节点实例（`11d1ad29-….xwsp`，stale 命中）：
```
> python -c "…resolve_workspace('11d1ad29-….xwsp') 找 position_stale_fallback 节点…"
{"uid": "wt:myWT/s13/cc/s15", "name": "ReferencePlate_v6_TeachingTRO", "pos_source": "template",
 "pos_source_class": "template", "position_stale_fallback": true,
 "position_stale_candidates": [[1, "43619fe2-c70e-4b0e-9564-d1bc3a44b1d6"]], "position_stale_tie": false,
 "local_pos": [65.0, 422.5, 12.0]}
  evidence: Arrangement/TemplateID=0000a000-3333-1111-9999-000000000052 not present in
  11111111-1234-aaaa-ffff-00000000006a; recovered by site-guid signature, 1 candidate(s),
  best overlap 1 slot(s), selected 43619fe2-c70e-4b0e-9564-d1bc3a44b1d6
```

```
> python probe\fixplacement_allws.py      # 摘要
workspaces 118 / failed [] / nodes_total 38795
workspaces_with_stale_fallback 11 / stale_tie 全 0
  {"file": "11d1ad29-….xwsp", "stale_fallback": 2, "stale_tie": 0}
  {"file": "194a7f93-….xwsp", "stale_fallback": 5, "stale_tie": 0}
```

`position_fallbacks` 的语义已在 `FINDINGS §6` 写清：`= position_fallbacks_template + position_fallbacks_connector`，
而 stale 回退**不再**混在里面（它原先只在"模板彻底找不到"时 +1，导致 52 个站点走了回退却显示 0）。

### 6.2 P2-5 `pos_source_class`
所有节点（worktable/site/component/component_candidate）新增 `pos_source_class ∈ {template, adjustment, none}`，
映射：`template→template`、`adjustment→adjustment`、`connector/connector_default/worktable/none→none`
（`none` 的语义 = "模板层与调整层都没给偏移"，真实来源仍在 `pos_source`，扩展值一个都没删）。
映射表写进 `meta.pos_source_class_map`，直方图写进 `meta.stats.by_pos_source_class`：

```
> python -c "..."
stats.by_pos_source_class: {'none': 62, 'template': 338}      # wt_tree：338 site + 61 component + 1 根
meta.pos_source_class_map: {"adjustment":"adjustment","connector":"none","connector_default":"none",
                            "none":"none","template":"template","worktable":"none"}
```
`--expand-defaults` 冒烟：`421 节点 {worktable 1, site 338, component 61, component_candidate 21}`、
`by_pos_source_class {'none': 83, 'template': 338}` —— 候选件也带 `pos_source_class`，不报错。

---

## 7. 没修 / 需要 Lead 拍板

### 7-1 ~~同 `InternalID` 的 `ArrangementTemplate` 被 dict 折叠~~ → **已修（第二轮，Lead 批准），见 §10**
第一轮只做了诊断（节点 `arrangement_candidates` + `audit.duplicate_internal_ids`），因为改它会动坐标。
第二轮按 Lead 要求先做判定性实验，确认每站恰好命中 1 个副本后**已修**：受影响站点现在按
`BaseTemplateGuid` 选副本。**注意**：第一轮我写的"`MCA Nest Base Segment` 5 个槽位全部叠一点、正确解差
488 mm"是**错的**（实测那 5 个槽位本来就是对的），真实最大位移是 **369.5 mm**，纠正与依据见 §10.4。

### 7-2 不在我的写权限内
- **P1-2 `check_bounds` 的 60/60**（审查条件 3）：`tools\check_bounds.py` 与 `docs\06_step1_render.md`
  是明确禁止我动的文件 → 未改。`FINDINGS §7.2` 我没有把这个数字当"尺寸自洽"的证据来用（该行本来就没写 60/60），
  只补了网格引用的三个口径；`docs` 里的那句仍需要 Lead 自己改。
- `tools\scene_from_tree.py` 的名字匹配 `top_origin_z_fix()`（P1-3 的消费方一半）：Lead 说自己在改。
  数据侧已就位：改用它读 `worktables[*].render_offset` 即可（`mesh_origin_z` 给语义，`render_offset` 给数值，
  `render_offset_basis` 给判据）——**判据里没有名字**，名字启发式可以整个删掉。

### 7-3 仍然无法判定的（与审查 §4 一致，未变）
厂商真实语义、`SiteOffsets` 的真实用途、`.xmsh`/`.obj` 谁是原始朝向（我这次只做了"数据内部一致"的判据，
没有解码顶点；`render_offset` 的符号方向如果厂商是反的，改一个符号即可，字段已就位）、
6138 之外的其它历史口径、`--expand-defaults` 的 21 个候选件是否真实装机。

---

## 8. 新增文件 / 复现命令

新增调试脚本（都在 `probe\`，都不 import 任何 tqdm/第三方，只依赖 stdlib + `core.worktable` 的底层 XML 助手）：

| 脚本 | 作用 |
|---|---|
| `probe\fixplacement_scan.py` | `offsets`（P1-1 量级）/ `root`（P1-3 判据）/ `numbers`（P2-3 全部数字）/ `collapse`（丢 offsets 的塌陷实算） |
| `probe\fixplacement_templates.py` | 1063 个 `ArrangementTemplate` 的**原始 XML** 普查（store 视图只有 835） |
| `probe\fixplacement_dupid.py` | 40 组同 `InternalID` 副本是否真不同（结论：40/40 都不同） |
| `probe\fixplacement_stale.py` | 按结构配对工作区 `Arrangement` 与其组件，统计 stale / 重复 ID 命中 |
| `probe\fixplacement_dupimpact.py` | 折叠问题对三份产物的位移影响（站点数 / 最大 delta / 样例） |
| `probe\fixplacement_dupselect.py` | **P1-5 判定性实验**：40 组副本的 site-guid 集合是否互不相同 + 每个受影响站点的命中数/结果等价类 |
| `probe\fixplacement_p15diff.py` | **P1-5 变更清单**：修复前快照（`%TEMP%\p15_pre\*.json`）vs 现在的产物，逐节点矩阵偏差 + 新字段漂移 |
| `probe\fixplacement_examples.py` | Lead 点名的两个例子（`FrameSideWallLeft/Right`、`MCA Nest Base Segment`）逐站点 before/after |
| `probe\fixplacement_meshrefs.py` | 6138 的分母（118 工作区里带 mesh 的组件实例节点） |
| `probe\fixplacement_overlapcheck.py` | 与审查三对重叠样例的比值对照（0.8775 / 0.4961 / 0.3578） |
| `probe\fixplacement_verify.py` | **回归**：修复前快照 vs 现在，逐节点矩阵/字段集/bbox |
| `probe\fixplacement_allws.py` | 118 工作区回归 + 新计数器 |
| `probe\fixplacement_baseline_worktable.py` | 修复前的 `worktable.py` 快照（只读，供回归比对） |

关键命令：

```powershell
cd D:\RE\fluentai-ot
python probe\fixplacement_verify.py            # 回归：0.0 矩阵偏差、字段只增不减
python probe\fixplacement_allws.py             # 118 工作区 / 38795 节点 / stale 11
python servers\fluent-mcp\core\worktable.py audit out\wt_offsets_audit.json
python servers\fluent-mcp\core\worktable.py overlap out\wt_tree.json --top 20
python servers\fluent-mcp\core\worktable.py auto out\wt_tree.json
python servers\fluent-mcp\core\worktable.py "<5508f783>.xwsp" out\wt_full.json
python servers\fluent-mcp\core\worktable.py "<4094aecb>.xwsp" out\wt_gv.json
```

## 9. 产物字段变更总表（只增，无改名/无语义变更）

| 位置 | 新字段 | 说明 |
|---|---|---|
| `worktables[i]`（根） | `mesh_origin_z` / `render_offset` / `render_offset_basis` | P1-3；矩阵不变，位移只作数据 |
| 所有节点 | `pos_source_class` | P2-5；三值 `template` / `adjustment` / `none`（扩展原值仍在 `pos_source`） |
| site 节点 | `site_offset` | P1-1；该槽位绝对修正量 |
| site 节点（稀疏） | `arrangement_candidates` | 同 ID 副本数（仅 >1 时出现） |
| site 节点（稀疏） | `arrangement_copy_selected` / `arrangement_copy_unresolved` / `site_key_workspace` | **§10 P1-5**：选中的副本序号 / 未能唯一确定的原因 / 副本内 key 与工作区 key 不同时的原值 |
| `component_candidate` 节点、`shell_candidates` 条目 | `speculative_config_support` / `speculative_basis` | 配置交叉判断（`absent`/`present`/`no_gate`）+ 依据 |
| site 节点（稀疏） | `position_stale_fallback` / `position_stale_candidates` / `position_stale_tie` | P2-4 |
| `meta` | `pos_source_class_map` / `mesh_origin_convention` / `root_render_offsets` / `overlaps_top` / `overlaps_note` / `speculative_expansion` | 自描述 |
| `render_offset_basis` | `sign_check` / `sign_determined` / `sign_passing_candidates` / `sign_criterion` | 符号可判定性与三个候选（−size_z / 0 / +size_z）的打分 |
| `meta.stats` | `by_pos_source_class` | 直方图 |
| `meta.store_statistics` | `position_fallbacks_template` / `position_fallbacks_connector` / `position_stale_fallback` / `position_stale_tie` / `arrangement_ambiguous` / `arrangement_copy_resolved` / `arrangement_copy_unresolved` | 新计数（旧 `position_fallbacks` 保留原语义 = 前两者之和） |
| `evidence` | `mesh_origin` / `render_offset` / `site_offset` / `position_stale` / `arrangement_candidates` / `arrangement_copy` | 每个新数字的出处 |

---

## 10. P1-5 处理结果（同 `InternalID` 副本按站点选定，第二轮）

### 10.1 判定性实验（先做实验，再改代码）

**步骤 1：40 组副本的 site-guid 集合是否互不相同？**（`python probe\fixplacement_dupselect.py groups`）

```
duplicate groups                : 40
groups with pairwise distinct site-guid sets : 39 / 40
groups with pairwise disjoint  site-guid sets: 40 / 40
groups where a guid is reused by 2 copies    : 0 / 40
```

- **没有任何 guid 被两个副本共用**（40/40 组里各副本的 site-guid 集合两两**不相交**）→ 这是"按站点选副本"可行的前提。
- 唯一"两副本集合相同"的一组是 `9 Position Base Plate`（61 个副本）：其中大量副本是**字面重复**
  （`pos=(0,0,4)`、`site_guid={0:f1111111-…}` 完全一致），集合相同但**结果也相同**，不构成歧义。
- 明细（每组每个副本的 `PositionInParent` / `SitesIn*` / `SiteSpacing` / `key→xsit guid`）由同一命令逐行打印，
  例：`FrameSideWallLeft` `ba6819c2` → `#[0] (0,0,0) S=(1,1,1) keys={0:b9030484}`、`#[1] (0,55,135.5) keys={0:7d578c58}`；
  `MCA Nest Base Segment` `ca95784a` → `#[0] (0.5,220.5,4) S=(1,1,1) keys={0:97d7c8bf}`、`#[1] (6.3,525.5,4) S=(1,5,1) sp=(0,-122,0) keys={0..4:feb09510}`。

**步骤 2/3：受影响站点是否每站恰好命中 1 个副本？**（`python probe\fixplacement_dupselect.py sites`）

```
wt_tree : sites=25 hit_hist={'1': 25} outcome_hist={'1': 25} resolved=25 changed=15 max_delta=369.500000
wt_full : sites=10 hit_hist={'1': 10} outcome_hist={'1': 10} resolved=10 changed=3  max_delta=305.000000
wt_gv   : sites=25 hit_hist={'1': 25} outcome_hist={'1': 25} resolved=25 changed=15 max_delta=369.500000
```

- `hit_hist = {1: N}` → **每站恰好命中 1 个副本**；0 命中 = 0，多命中 = 0（`outcome_hist` 也全是 1，
  即"多命中但结果等价"的情形没有出现）。→ **满足 Lead 的动代码条件**。
- 全库同口径（118 工作区）：`arrangement_copy_resolved=1062 / unresolved=0 / arrangement_ambiguous=1062`，
  **1062 个站点全部唯一命中，0 个未解析**，没有需要 Lead 另想办法的站点。

### 10.2 改了什么（`worktable.py`）

1. `Component` 增加 `arrangement_groups: {InternalID: [副本模板, 文档顺序]}`（`arrangements` dict 保持原样，
   旧键语义没变，仍可当"最后一个副本"用）。
2. `_expand_site()` 在算 `pos` 之前做**按站点选副本**：候选 = 各副本的 `site_guids` 里出现该站点
   `BaseTemplateGuid` 的那些；**恰好 1 个**→ 用它的 `PositionInParent` + 它的 `SitesIn*`/`SiteSpacing`/`SiteOffsets`；
   **0 或 >1 个**→ 保持旧的 dict 行为 + 节点标 `arrangement_copy_unresolved` + 计数，不猜。
3. key 处理：优先用**工作区给的槽位 key**（若该副本的 key→guid 映射里这个 key 指向同一 xsit），
   否则用副本里该 guid 的唯一 key；两者不同时把原值留在 `site_key_workspace` 并写进 evidence。
   （实测这 25/10 个站点 key 都一致，没有触发重映射。）
4. 新增计数 `arrangement_copy_resolved` / `arrangement_copy_unresolved`；`arrangement_ambiguous`
   保持"落在重复 arrangement 上的站点数"，两个新计数说明其中多少被解开。

### 10.3 逐节点矩阵偏差清单（修复前快照 vs 现在）

`python probe\fixplacement_p15diff.py`（快照在 `%TEMP%\p15_pre\`）：

| 产物 | 节点数 | kind / sites / LabwareName | bbox | uid 集合 | **移动节点** | **最大位移** |
|---|---|---|---|---|---|---|
| wt_tree | 400 → 400 | 全同（1/338/61；61+277；62） | 全同 | 全同 | **17**（15 site + 2 个挂在其下的 component） | **369.500 mm** |
| wt_full | 446 → 446 | 全同（1/334/111；111+223；112） | 全同 | 全同 | **3**（3 site，无子件） | **305.000 mm** |
| wt_gv | 400 → 400 | 全同 | 全同 | 全同 | **17** | **369.500 mm** |

wt_tree 的变化（按位移降序，前 6；`now` = 修复后 `local_pos`）：

| uid | 位移 | before → after | 名称 |
|---|---|---|---|
| `wt:myWT/s199/cc/s225` | 369.500 | `[15,406.5,4]` → `[1.5,37,4]` | `Multipurpose Base Segment_MP_ThermoShake_Site`（key 3） |
| `wt:myWT/s199/cc/s219`（+2 后代） | 367.000 | `[15,406.5,4]` → `[4,39.5,4]` | `…_MP_BioShake_Site`（key 3），子件 `BioShake T ELM[001]` 随之移动 |
| `wt:myWT/s199/cc/s204` | 356.000 | `[15,406.5,4]` → `[10.5,50.5,4]` | `…_MP_CPAC_Site`（key 3） |
| `wt:myWT/s156/cc/s165` | 305.000 | `[6.3,525.5,4]` → `[0.5,220.5,4]` | `MCA Nest Base Segment Front_MCA384_Active…` |
| `wt:myWT/s106/cc/s108` | 135.500 | `[86,55,135.5]` → `[0,0,0]` | `FrameSideWall_DummySite`（右墙） |
| `wt:myWT/s102/cc/s104` | 135.500 | `[0,55,135.5]` → `[0,0,0]` | `FrameSideWall_DummySite`（左墙） |
| 其余 9 个（MP_CPAC / MP_BioShake / MP_ThermoShake 的 key 0–2） | 4.5 – 13.5 | 各归其位（115 mm 节距展开） | 同族站点 |

`new-field drift (site_offset / render_offset / pos_source_class / mesh_origin_z / size / kind / name / template_guid): 0`
→ **P1-1 / P1-3 / P2-* 那一批新字段一个都没被这次修改牵动**（`render_offset_basis` 只多了 `sign_check` 段，见 §11）。

### 10.4 Lead 点名的两个例子（`python probe\fixplacement_examples.py`）

**① `FrameSideWallLeft` / `FrameSideWallRight`**（两副本 `(0,0,0)` / `(0,55,135.5)` 与 `(0,0,0)` / `(86,55,135.5)`）：

```
FrameSideWallLeft  InternalID=ba6819c2 : 2 copies
  #[0] pos=[0,0,0]          S=[1,1,1] keys={0:'b9030484'}     ← DummySite
  #[1] pos=[0,55,135.5]     S=[1,1,1] keys={0:'7d578c58'}     ← PlexiglasSite
  wt:myWT/s102/cc/s104  FrameSideWall_DummySite      key=0 copy=0  [0,55,135.5]  ->  [0,0,0]        (135.500 mm)
  wt:myWT/s102/cc/s105  FrameSideWall_PlexiglasSite  key=0 copy=1  [0,55,135.5]  ->  [0,55,135.5]   (0.000 mm)
FrameSideWallRight InternalID=ba6819c2 : 2 copies
  #[0] pos=[0,0,0]          keys={0:'a1d830ec'}   #[1] pos=[86,55,135.5] keys={0:'d0302488'}
  wt:myWT/s106/cc/s108  FrameSideWall_DummySite      key=0 copy=0  [86,55,135.5] ->  [0,0,0]        (135.500 mm)
  wt:myWT/s106/cc/s109  FrameSideWall_PlexiglasSite  key=0 copy=1  [86,55,135.5] ->  [86,55,135.5]  (0.000 mm)
```

结论：**Dummy 站点回到墙体内原点 (0,0,0)，Plexiglas 站点原地不动**（它本来就是副本 #1 的），
即"两个站点不再共用同一个原点"。

**② `MCA Nest Base Segment`**（副本 `(0.5,220.5,4) S=(1,1,1)` / `(6.3,525.5,4) S=(1,5,1) sp=(0,−122,0)`）——
**这里要纠正我第一轮的说法**：

```
copy #0 (0.5,220.5,4) S=(1,1,1)  keys={0:'97d7c8bf'}
copy #1 (6.3,525.5,4) S=(1,5,1) sp=(0,-122,0) keys={0..4:'feb09510'}
wt:myWT/s156/cc/s166..s170  MCABasePlate_MCA_PlateNest_Site  key=0..4 copy=1  位置不变（6.3, 525.5/404.5/283.5/162.5/37.5）
wt:myWT/s156/cc/s165        MCA Nest Base Segment Front_MCA384_Active…  key=0 copy=0  6.3,525.5,4 -> 0.5,220.5,4  (305.000 mm)
```

- **那 5 个 PlateNest 槽位本来就是正确展开的**（4×122 = 488 mm 的节距来自副本文本 `SiteSpacingInY=-122`，
  dict 保留的"最后一个副本"恰好就是 `S=(1,5,1)` 这个）——第一轮我推测它们"叠一点、应差 488 mm"**是错的**，
  实测位移是 0.000。
- 真正错的是**另一个站点**：`Front_MCA384_Active…`（属副本 #0 的 1×1 槽）被拖到 1×5 阵列的原点，
  **偏 305 mm**，现已回到 `(0.5,220.5,4)`。
- 也就是说：折叠错误的形态是"**某一边的站点被拉到另一些副本的原点**"，不是"整组塌陷"；
  最大位移 **369.5 mm** 出现在 `Multipurpose Base Segment`（4 组站点原先全部落在 `[15,406.5,4]`，
  修复后按 115 mm 节距各归其位）。

### 10.5 回归（改动后重跑）

| 检查 | 结果 |
|---|---|
| 118 个工作区全部展开 | **118/118 无异常**，节点总数 **38795** 不变（118 + 32068 + 6609） |
| `site` / `CC` / `LabwareName` 计数 | wt_tree `338 / 61 / 62`、wt_full `334 / 111 / 112`、wt_gv `338 / 61 / 135` —— **全部不变** |
| bbox | 三份产物 **逐位不变**（改动的站点都在内部，极值由别处的塔/外挂件决定） |
| `site_offset` / `render_offset` / `pos_source_class` / `mesh_origin_z` / `size` / `kind` / `name` / `template_guid` | **漂移 0**（`p15diff` 逐字段比对） |
| `--expand-defaults` 冒烟 | 421 节点（+21 candidate）正常，`pos_source_class {'none': 83, 'template': 338}` |
| 副本选择覆盖率 | 三份产物 `arrangement_copy_selected` = 25 / 10 / 25，`arrangement_copy_unresolved` = **0**；全库 resolved 1062 / unresolved 0 |

---

## 11. 另外两件（Lead 追加）

### 11-1 `--expand-defaults` 的 21 个候选件 vs 仪器配置（只标注，不改实例化）

数据来源：`C:\ProgramData\Tecan\VisionX\InstrumentInformation\InstrumentConfiguration\system.config`
（与本机 `InstrumentConfigurations\1080_liqFCA_MCA_RGA.config` **SHA-256 完全相同**，所以不必猜预设名）。
读出的关键事实（`meta.speculative_expansion.config_facts`）：

```
instrument_type=VisionX  instrument_size=Size200  chassis_name=myWT  serial_number='17137 SN_30001'
cabinet_available=false  extension1_available=false  extension2_available=false
instrument_x_range=1932  barcode_reader_mounting=None  gripper_type=…/FixedExcentric
device inventory: 91 个 Configuration（ACCESSCONTROL:1, CGA:1, INSTRUMENT, LIHA:1, LIHA:1/RAWA, MCA:1,
                  MODULE:*/FUNCTION:* …），**没有任何按产品名的开关**（bioshake/cpac/teshake/incubator/hotel
                  /stacker/carousel 在整份配置里各出现 0 次；barcode 只出现 2 次、都是 CGA 的读头挂载）
```

判定（`speculative_expansion_report()`，规则写进 `rule` 字段）：

- `absent` = 配置里**有**对应开关且说"没装"；`present` = 开关确认；`no_gate` = 配置里**没有**按项开关。
- **21 个候选件：`absent 3 / present 0 / no_gate 18`**：
  - `Plexiglas Pane`×2、`Front Wall 1080`×1（`functional_group=Carrier.Base Unit`、`footprint=FrameSideWall`）
    → **`CabinetAvailable=false`**（`Extension1/2` 也 false）→ **`absent`**，依据写明"外壳件需要柜体，本机没有柜体"。
  - `Barcode Scanner`×3 → **`no_gate`**：配置里唯一的条码字段是 CGA 读头挂载（`None`），
    91 个 device 里没有 scanner 项；这既不能证明**也不能否证**巢式扫描器，故不下结论。
  - 其余 15（`96 Well Flat_1`×5、`Lid_DiTiFCA`×2、`CPAC DWP`×4、`BioShake T ELM`×3、`20 Grid Back Extension`×1）
    → **`no_gate`**：仪器配置里没有按载架/板/第三方设备的开关，其存在性属工作区/运行时事实。
    特别说明：`20 Grid Back Extension` 名字里有 "Extension"，但它是 `Carrier.Grid Segment`
    （footprint `Worktable_Segment`，台面网格段），**不是**机器的 Extension1/2 扩展柜，所以不按扩展柜判。
- 产物里怎么写：`meta.speculative_expansion`（含 `config_file` / `config_facts` / `device_suffixes` /
  `candidates` / `by_config_support` / `would_expand` / `would_expand_by_config_support` / 逐条 `items`），
  每个候选节点与 `shell_candidates` 条目加 `speculative_config_support` + `speculative_basis`；
  节点的 `speculative=true` **照旧**（这一步只是把"猜"的依据写出来，实例化逻辑一行没改）。
- 三份产物（未开 `--expand-defaults`）里 `candidates=0`，但 `would_expand=21`（wt_full 13）已带上同样的判定，
  方便不重跑就核对：`wt_tree/wt_gv: {'absent':3,'no_gate':18}`、`wt_full: {'absent':0,'no_gate':13}`。

### 11-2 `render_offset` 符号：给判据，且这次判据能定符号

`root_render_offset()` 里加 `sign_check`：对 `{−size_z, 0, +size_z}` 三个候选各算两件事

1. **墙站点到（位移后）箱体底面的距离**（墙体是框架自己的底面那一排，应当正好贴合）；
2. **有多少个直接 site 子节点落在（位移后）箱体内**（应当全部在内）。

只要**恰好一个**候选同时满足（1）距离 0 mm 且（2）全部在内，就判定符号唯一；否则 `sign_determined=false`，
`render_offset` 仍取 `−size_z` 并在 basis 里写"符号未定"。

三份产物实测（`root_render_offsets` → `render_offset_basis.sign_check`）：

```
offset_z  -137.0 :  wall_site_to_box_bottom = 0.000 mm    sites_inside_box = 134/134   ← 通过
offset_z     0.0 :  wall_site_to_box_bottom = 137.000 mm  sites_inside_box =  52/134   ← 不通过
offset_z  +137.0 :  wall_site_to_box_bottom = 274.000 mm  sites_inside_box =   0/134   ← 不通过
sign_determined = true   sign_passing_candidates = [-137.0]
```

结论：**符号是确定的（−137）**，不是"两解都行"。`+137` 会让墙体离箱底 274 mm、134 个站点一个都不在箱内；
`0`（不位移）则让 78 个甲板槽落在箱外（基座"浮"在台面上方）。因此 `render_offset_basis` 里写的是
`sign_determined: true` + 三个候选的打分表，而不是"符号未定"——如果将来换一台机器让判据失效，
代码会自动退化为 `sign_determined: false` 并保留 `−size_z` 的读法（那时才该写"符号未定"）。

## 12. 复现命令（第二轮）

```powershell
cd D:\RE\fluentai-ot
python probe\fixplacement_dupselect.py groups     # 步骤1：40 组副本 + site-guid 集合是否互斥
python probe\fixplacement_dupselect.py sites      # 步骤2/3：每站命中数与结果等价类
python probe\fixplacement_examples.py             # 两个例子 before/after
python probe\fixplacement_p15diff.py              # 逐节点矩阵偏差清单（对照 %TEMP%\p15_pre）
python probe\fixplacement_allws.py                # 118 工作区回归
python servers\fluent-mcp\core\worktable.py auto out\wt_tree.json                     # 重出
python servers\fluent-mcp\core\worktable.py "<5508f783>.xwsp" out\wt_full.json
python servers\fluent-mcp\core\worktable.py "<4094aecb>.xwsp" out\wt_gv.json
python servers\fluent-mcp\core\worktable.py auto "%TEMP%\wt_tree_expand.json" --expand-defaults   # 21 候选 + 配置交叉
```
