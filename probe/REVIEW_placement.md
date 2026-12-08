# 独立审查：工作台装配树解析器与放置结论（REVIEW_placement）

审查员：review-placement（独立第三方，对抗式）· 时间 2026-10-31
被审对象：
- 代码 `servers\fluent-mcp\core\worktable.py`（1308 行）
- 产物 `out\wt_tree.json`（RuntimeWorkspace）、`out\wt_full.json`（1080_RGA_MCA96Gripper_FCA）、`out\wt_gv.json`（20260129_GUVwxl-Copy 1）
- 自述 `probe\FINDINGS_worktable_placement.md`
- 消费方 `tools\scene_from_tree.py`、`tools\check_bounds.py`、`docs\06_step1_render.md`

纪律遵守情况：只新建了 `probe\REVIEW_placement.md` 与 `probe\review_placement_{scan,recompute,order,claims}.py`；
未修改 `core\worktable.py`、`tools\*`、`out\*.json`、`docs\*`。所有脚本**不 import** 作者的 `worktable.py`，
全部直接读 XML 复算。

---

## 1. 总裁决：**有条件通过**

一句话：**位姿链本身站得住**（我用从零写的独立解析器复算 446 个节点，与 `wt_full.json` 的最大偏差
**5.684e-14 mm**，无一个节点不吻合），但**自述里的关键"证据"和一批数字是错的**——特别是把
`SiteOffsets` 说成"≤0.005 mm 的浮点噪声、对渲染无可感影响"（实测最大 **480 mm**、913 条非零、153 个模板
条目数与阵列积不符），以及"噪声块长 = SitesInY"这条被判为"不是经验而是证据"的推理（按位复算不成立）。
结论结论没错（Y 最快），但支撑它的论据不是它写的那个；一旦有人按文档重写解析器，会丢掉整层布局。

条件（放行前必须做）：
1. 修正 FINDINGS §5.3 / §7.2 / §2.2 / §2.3 / §8 的五个数字与"微偏移"定性（见 P1-1、P2-3）。
2. 在产物里显式给出网格局部原点/单位约定，或把基座的 −137 mm 位移下沉为数据字段（见 P1-3）。
3. 把 `check_bounds` 的"60/60 自洽"降级为"仅一维最大值比较，不能证明尺寸/单位正确"（见 P1-2）。

---

## 2. 逐条声称的验证结果

| # | 声称 | 结论 | 证据（命令 + 输出片段） |
|---|---|---|---|
| 1 | 绝对位姿 = `xcmp.ArrangementTemplate.PositionInParent` + 阵列展开 + `xsit.Orientation` + `xcon.PositionInParent/Orientation` 累乘 | **证实（实现层面）** | `python probe\review_placement_recompute.py diff "...\Workspaces\5508f783-….xwsp" out\wt_full.json` → `independent nodes: 446 ; json nodes: 446` / `max \|matrix delta\| = 5.684e-14 at node (314,'wt:myWT/s302/cc/s308/cc/s314',…)` / `unresolved templates: []`。另 `… phys out\wt_full.json` → `parent-chain violations: 0`（445 条非根边全过） |
| 1a | `Adjustment` 全库 33020 个站点实例只有 nil 或单位阵 | **证实** | `python probe\review_placement_scan.py catalogue` → `site_instances 33020` / `adjustment_forms {"nil": 11375, "identity": 21645}`（和恰为 33020；用 is_identity(3×3)+is_zero3(origin) 判定） |
| 1b | 枚举顺序 Y 最快 → X → Z，即 `key=(z*Sx+x)*Sy+y` | **表述错误（代码不是这个）** | 代码 `worktable.py:496-501` 实为 `iz=key%sz; iy=(key//sz)%sy; ix=key//sy//sz`，即 **Z 最快**。语料无 `Sx>1 且 Sz>1`、无 `Sy>1 且 Sz>1`（32 个 `Sz>1` 模板全部 `Sx=Sy=1`，见 P2-1）故当前无输出差异 |
| 2 | `CreateChildrenComponents` 全库 1063 一律 false，`RenderMyChildren` 全 true | **证实** | `review_placement_scan.py catalogue` → `templates 1063` / `create_children_components {"false": 1063}` / `render_my_children {"true": 1063}` |
| 3 | mm；X 宽、Y 深、Z 上；台面 ≈ z=0，框架体积 z∈[−137,0]；1080 基座原点单位阵，`Dimension=1979×606.5×137`；槽位间距 25.0 | **基本证实（一半是渲染约定，不是数据）** | `review_placement_claims.py` → `1080 Base Unit: dim=(1979.0,606.5,137.0)`；`arr fceba2ea S=['72','1','1'] sp=['25','0','0'] pos=(84.5,80.0,-4.0)` → X 跨度 84.5…1859.5 < 1979 ✓（`wt_tree` 根矩阵=单位阵、`pos_source="none"`）。但 JSON 里基座节点自身 bbox 是 **z 0…137**，−137 只存在于 `tools\scene_from_tree.py:132-145` 的名字启发式里（P1-3） |
| 4 | site 338=338；CC 61=61；LabwareName 62=61+Frame；旋转块 det=+1 400/400；父子链 400/400；118/118 无异常 | **证实** | `review_placement_claims.py` → `live site instances: 338 ; live non-empty CC: 61 ; non-empty LabwareName: 62`；`review_placement_recompute.py phys out\wt_tree.json` → `nodes: 400` / `orthonormal/det=+1 violations: 0` / `parent-chain violations: 0 worst=0.000e+00` / bbox 与自述完全一致；`allws` → 118 个 .xwsp 全部展开成功、live 站点 32068 全触达 |
| 4a | 网格引用 6138/6138 命中 `.xmsh` | **数字无法复现（口径不明）** | `review_placement_claims.py c_mesh_refs` → `component WorktableMesh refs: 499 ; distinct guid: 246 ; missing .xmsh: 0`；`component Payload/Reference total=11993 {WorktableSite:1063, WorktableMesh:499, WorktableConnector:10115, WorktableComponent:129, WorktableTexture:187}`。499/10115/11993 都不是 6138 → 需要写清 6138 是"118 个工作区里带 mesh 的组件节点数"还是别的口径（P2-3） |
| 4b | `xcon.SiteGuid == site.BaseTemplateGuid` 6860/6860；`xcon.ComponentGuid == CC…` 6835/6860（25 条过期） | **证实（逐条复现）** | `review_placement_claims.py c_xcon` → `occupied sites with connector: 6860 ; connector not found: 0` / `6860/6860` / `6835/6860` / 25 条全部同一个 `7cf7453e-05fd-4045-b69d-012a8ba32a1e`（ws `a581e854`） |
| 5 | 组件 `Dimension` 与网格包围盒 60/60 比值 0.988–1.005（渲染侧声称） | **数字对，方法不成立** | `review_placement_claims.py c_bounds` → `rows: 60` / `ratio min=0.9880 median=0.9980 max=1.0050` ✓；但同一批数据按轴比：`rows whose axis-wise deviation exceeds 2%: 11`，最差 `Wash Station Waste_1 mesh=[25,96,100] size=[15,95,100]`（67%）、`96 MCA96 Tips[001] mesh=[16,116,126] size=[25.6,116,125.8]`（37.5%）。`check_bounds.py:57` 用的是 `e.max()/max(size)`——只比一维最大值，轴交换/单轴错都测不出来（P1-2） |
| 6 | `shell_candidates` 266 条；某站点挂 55 条 default；`--expand-defaults` 只实例化 default 恰好 1 个的 21 个空站点 | **数量证实，两条定性有偏差** | `review_placement_claims.py c_rt_workspace` → `empty sites with >=1 default connector: 266` / `exactly 1 default: 21` / `wt_tree.json shell_candidates: 266`。但 `max defaults on one site: 70`（`f1111111-…-49`），55 出现在 63 个空站点上；作者的直方图 `{1:144,2:35,3:30,4:60,…}` 与空站点口径 `{1:21,3:14,4:49,5:10,7:1,11:55,12:2,14:6,16:1,30:15,55:63,68:23,70:6}` 完全不同 → 分母未交代（P2-3） |
| 7 | 阵列次序的"证据"= `SiteOffsets` 浮点噪声块长恒等于 `SitesInY` | **结论弱证实，证据证伪** | 见 §3 P2-2 与下方专项 |
| 7a | `SiteOffsets` 条目数 == `Sx*Sy*Sz`；146 条非零；量级 0.001–0.005 mm；对渲染无可感影响 | **证伪（三条全错）** | `c_offsets` → `SiteOffsets entries: 4137 ; non-zero: 913 ; max \|component\| = 480.000 mm`；`templates with n_offsets != Sx*Sy*Sz: 153`（总积 4290 vs 条目 4137）。大偏移实例：`5 Landscape 7mm Nest_FES` key5 `(0,-480,0)`、`7 plus 8 10ml to 20ml Tilted Vial Runner` `(0,23,-5)`、`2x12 3ml to 4ml Tilted Vial Runner` `(0,15,-3)`、`Carousel Left Tower 19mm 25 Nest` 每层 −4.5 mm 递减（P1-1） |
| 7b | 加和语义（`PositionInParent + 网格 + SiteOffsets`） | **弱证实** | 对 237 个"带 >0.05 mm 偏移"的槽位做越界判据：父件尺寸外原点数 → **加和 0 / 纯偏移 6 / 纯网格 0**。纯偏移解释被 6 例否证；但"纯网格"也 0 → 该判据只能排除一种错误解释，不能证明加和正确（另一侧证据：`5 Landscape 7mm Nest_FES` 只用网格会让 6 个槽位全部重合，说明偏移必须参与） |
| 8 | `pos_source` 标注与数据一致 | **证实（抽样）** | `review_placement_recompute.py posource out\wt_full.json` → 20 个随机节点（16 site + 4 component）`pos_source mismatches: 0`；直方图 `{'none':1,'template':334,'connector':111}` 与 `meta.stats` 一致 |
| 9 | 全 118 工作区解析、"0 异常" | **证实（但"异常"口径窄）** | `allws` → 118/118 展开成功；`stale TemplateIDs: {6053a360…:50, 0000a000…:2} = 52 站点`（与自述 §6 一致）。注意这 52 个站点走的是"按 site-guid 反查"，而 `store_statistics.position_fallbacks` 仍为 0（见 P2-4） |

### 专项：第 7 条（阵列枚举顺序）——作者要求重点打

作者的三步推理是：①`SiteOffsets` 存着 ±1.8e-15 的浮点噪声；②噪声在"同一 column 内恒定"，块长 = `SitesInY`；
③所以 y 在最内层。我按位复算了它自己列在表里的每一个模板（`python probe\review_placement_order.py`）：

```
1x24 Tube Rack 13mm  S=(6,4,1)   exact repeat period: 16 (Sy=4, Sx*Sy=24)
24 Eppendorf Adapter S=(6,4,1)   exact repeat period: 24 (Sy=4, Sx*Sy=24)
4x24 13x100mm Tube Runner S=(4,24,1) exact repeat period: 96 (Sy=24, Sx*Sy=96)
6x16 16x100mm Tube Runner S=(6,16,1) exact repeat period: 96 (Sy=16, Sx*Sy=96)
2x12 3ml to 4ml Tilted Vial Runner  S=(2,12,1) exact repeat period: 24 (Sy=12, Sx*Sy=24)
```

- 按位比较，"周期"一律是 **Sx*Sy（即整张阵列）**，不是 Sy。`24 Eppendorf Adapter` 的真实结构是
  `block0 = 0/.001/.002/.003`、`block1 = .001/.002/.003/.004`、…（6 块 × 4 键），**在每 4 个键处重置**，
  4 = Sy —— 这才是支持"Y 最快"的那一条真证据。
- `4x24 13x100mm Tube Runner` 的 96 个偏移**全部是 ±0.0**（0 与 −0.0 交替，块长 24 = Sy）。所以作者说的
  "噪声在同一 column 内恒定"并不成立：**没有噪声，只有零的符号**。
- `1x24 Tube Rack 13mm` 被作者标成"噪声太小看不出"，实际**全为 0**（按位周期 16 只是 −0.0/0.0 的花样）。
- 替代解释（作者要我重点问的）："`SiteOffsets` 本来就按 Y 索引存放、与遍历顺序无关" —— 这个解释**不能用噪声块长排除**
  （按 Y 索引的旁表同样产生周期 Sy 的外观）。真正排除它的是另一件事：`KeyValueOfintVector3DOWqAvU1B` 的 `Key`
  覆盖 `0..Sx*Sy*Sz-1`（4137 条 / 4290 个槽位），**是按槽位序号存储的**，所以块结构确实携带遍历顺序信息。
  但这是我在审查里补的论据，作者文档里没有。
- 独立的第三条路（非浮点）：`SiteTemplateIdentifiers` 的 per-key guid 模式。全库只有 3 个模板有 ≥2 个不同 xsit
  （`FES Eccentric Nest` / `FES Centric Nest` / `Base Plate Balance…`），全是 `S=(1,2)`，`Sx=1` → **零信息量**。
- 物理反推（作者要求）：全库 27 个多轴模板中只有 2 个真的被实例化，且**8 次实例化全部满员**：
  `4x24 10mm Tube Runner no Tubes` 7 次 `96/96`、`24 Eppendorf Adapter` 1 次 `24/24`。
  满员矩形阵列在两种次序下**槽位集合完全相同**，只有"哪个 key 落到哪个格子"的标签不同 →
  **即使次序写反，这三份产物的坐标一个也不会变**（`probe_b` 输出 `-> FULL`）。

裁决：**结论（Y 最快）成立但只是弱证实**；作者给出的"块长 = Sy"论证按其自己的表复算**不成立**，
且**这 27 个多轴模板对现有 118 个工作区的坐标没有任何影响**——文档把它写成"已被数据钉死"属于过度声明。

---

## 3. 发现的问题

### P0（会导致图错）
**未发现。** 从零复算 446/446 节点一致（最大 5.684e-14 mm），旋转全正交 det=+1，父子链 445/445，
无未解析模板、无缺失网格/站点/连接器，Z/X 极值全部可解释。下面是逼近 P0 但被判为 P1 的项。

### P1-1 `SiteOffsets` 被写成"≤0.005 mm 微抖动"，实测最大 480 mm —— 按文档重写必错
- 现象：`FINDINGS §5.3` 称"只有 146 个条目非零，量级 0.001–0.005 mm …… 对渲染无可感影响"。
  实测 `913` 条非零、`max |component| = 480.0 mm`；`5 Landscape 7mm Nest_FES` 的 6 个槽位**完全靠 offsets 排布**
  （`SitesInX=1`、`SitesInY=6`、`SiteSpacingInY=0`，offsets = −89.5/−192/−288/−384/−480）。
  若按文档"可忽略"而丢掉 offsets，这 6 个槽位会**全部重合到同一点**。另有 153 个模板的条目数 ≠ `Sx*Sy*Sz`。
- 复现：`python probe\review_placement_claims.py`（见 `### SiteOffsets magnitudes`）；
  `python -c` 版见 §2 表 7a 命令。
- 根因：`core\worktable.py:405-406`（解析）+ `:838-843`（`pos = position + grid + slot`）；
  文档 `FINDINGS_worktable_placement.md:177-179`。
- 建议：把 `SiteOffsets` 定性改为"**逐槽位绝对修正量**（0…480 mm，146→913 条非零，153 个模板条目数不齐）"，
  在产物里给每个 site 节点加 `site_offset` 字段（现在只在 `evidence` 字符串里），并在 §5.3 加一句
  "丢掉 offsets 会让至少 5 个模板的槽位塌陷"。

### P1-2 `check_bounds` 的"60/60 比值 0.988–1.005"不能支撑"尺寸/单位自洽"
- 现象：`tools\check_bounds.py:57` 用 `ratio = max(mesh_ext) / max(size)`，只比较一维最大值；阈值
  `0.5..2.0`（:67）极宽。同一批 60 行里，轴级偏差 >2% 的有 **11 行**，最差 **66.7%**
  （`Wash Station Waste_1` mesh `[25,96,100]` vs size `[15,95,100]`；`96 MCA96 Tips[001]` `16` vs `25.6`）。
  且 60 行只覆盖 `wt_full` 的 111 个组件节点（54%），文档未披露。
- 复现：`python probe\review_placement_claims.py`（`### bounds_check.json` 段）。
- 根因：`tools\check_bounds.py:57`、`:67`；`docs\06_step1_render.md` 第二节表格首行。
- 建议：改成逐轴比值（排序后逐轴比对）+ 报最大轴偏差；把结论降级为"最大轴尺寸一致，单轴最大偏差 67%"；
  或改用网格顶点在节点矩阵下的世界 AABB 与 `Dimension` 求交比。

### P1-3 网格局部原点/单位约定没有进产物，−137 mm 位移只活在消费方的名字启发式里
- 现象：`wt_tree.json` 根节点矩阵 = 单位阵、`size=[1979,606.5,137]` → 该节点 bbox 是 **z 0…137**；
  而文档（`docs\06_step1_render.md`、claim 3）说"框架体积 z∈[−137,0]"。两者之间的 −137 只出现在
  `tools\scene_from_tree.py:132-145 top_origin_z_fix()`，判据是 `'base unit' in name or kind=='worktable'`。
  任何直接读 `wt_*.json` 的渲染器会把基座整体画高 137 mm；任何名字里带 "base unit" 的非同类节点也会被误移。
- 复现：`python -c "import json;d=json.load(open(r'out\wt_tree.json',encoding='utf-8'));r=d['worktables'][0];print(r['matrix'],r['size'])"`
  → `[[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]] [1979.0,606.5,137.0]`；对照片区 `arr d80abed6 … pos=(-5.0,-18.0,-137.0)`
  （同一 xcmp 里侧墙站点就在 −137）。
- 根因：`core\worktable.py:413`（只取 `Dimension`，不取网格原点约定）+ `tools\scene_from_tree.py:132-145`。
- 建议：在产物里加 `mesh_origin: "top"|"bottom"` 或给根节点一个 `render_offset_z`，把这个约定从消费方的
  名字匹配挪回数据；至少修掉 `top_origin_z_fix` 的名字匹配（用 `template_guid` 白名单）。

### P1-4 三对"非嵌套组件大面积重叠"，作者完全没记录
- 现象（排除父子/祖孙关系后的 AABB 相交体积 / 较小盒体积）：
  `wt_tree.json`：`7mm Nest[027]` vs `BioShake T ELM[001]` = **0.877**（同挂 `Multipurpose Base Plate` 的 s206 / s219 两个不同站点）；
  `MCA384 Adapter Nest[001]` vs `96 MCA96 Tips[001]` = **0.496**（z 58.3 沉入 71 mm 的适配巢 12.7 mm）；
  `wt_full.json`：`QC_Eccentric` vs `QC_FES Centric Nest` = **0.358**。
  朴素（含父子）比对会得到 46 对，全部是合法的"载架套耗材"，说明这是**数据层冲突**（同一座上放了两件）而不是解析错。
- 复现：`python probe\review_placement_recompute.py overlap out\wt_tree.json`（NON-NESTED 段）。
- 根因：源 `.xwsp` 内容；解析器无重叠校验。
- 建议：文档加一条"已知源数据冲突"；或用 `bins` 做一次 O(n log n) 的自检工具，把这类"物理不可能"作为
  工作区健康度指标暴露出来（现在的自述会让人以为图是干净的）。

### P2-1 声称的枚举公式与代码不一致（潜在 P0，当前无输出差异）
- 现象：文档与自述写 `key=(z*Sx+x)*Sy+y`（Y 最快、Z 最慢），代码 `worktable.py:496-501` 是
  `iz=key%sz`（**Z 最快**）。二者只在 `Sy>1 且 Sz>1` 时不同——全库无此组合（32 个 `Sz>1` 模板全部 `Sx=Sy=1`，
  见 `review_placement_scan.py grids` 直方图 `(False,False,True): 32`）。
- 建议：以代码为准改文档，或改代码以匹配文档；在 `grid_offset` 上加注释说明该组合未被数据覆盖。

### P2-2 阵列次序的证据链不可复现（详见 §2 专项）
- 现象：按位复算的周期是 `Sx*Sy`，不是 `Sy`；被引用的多数模板 offsets 全 0；`1x24 Tube Rack 13mm` 的"周期 16"
  纯属 −0.0/0.0 的花样。唯一可判读的模板是 `24 Eppendorf Adapter`（每 4 键重置，4 = Sy）。
- 根因：`FINDINGS_worktable_placement.md:159-169`；`worktable.py:487-502`（docstring 的说明）。
- 建议：把证据改写为"`24 Eppendorf Adapter` 的 SiteOffsets 呈现 6 块 × 4 键的复位结构，4 = SitesInY，
  且 SiteOffsets 的 Key 覆盖 0…Sx*Sy*Sz−1（按槽位序号存储），故块结构携带遍历顺序"；并补一句
  "27 个多轴模板在 118 个工作区里只有 2 个被实例化，且 8 次全为满员阵列，次序对现有坐标无影响"。

### P2-3 一批具体数字错误
| 位置 | 作者 | 实测 | 命令 |
|---|---|---|---|
| §2.2 xsit 的 `Reference` 条数 | 912 | **10115**（全部 `WorktableConnector`，每文件 0–248，均值 18.5） | `review_placement_claims.py`（`xsit Payload/Reference total=10115`） |
| §2.3 `xcon.Orientation` 分布 | 单位 6677 / 180° 3923 / "4 条" | **6677 / 3927 / 0**；10604 条全部纯绕 Z、det=+1 | 同上 det 扫描 `xcon det histogram: {1: 10604}`, `non-pure-Z-rotation: 0` |
| §7.2 网格引用 | 6138/6138 | `xcmp` 内 `WorktableMesh` 引用 **499**（246 唯一，0 缺失） | `component WorktableMesh refs: 499` |
| §5.3 SiteOffsets | 146 条非零 / ≤0.005 mm / 条目数=积 | **913 / 480 mm / 153 个模板不符** | 见 P1-1 |
| §8 default 直方图 | `1:144,2:35,3:30,…`，最大 55 | 空站点口径 `1:21,…`，最大 **70**（`f1111111-…-49`），55 见 63 次 | `review_placement_claims.py c_rt_workspace` |

建议：所有数字标注**分母**（"118 个工作区的实例"还是"609 个模板"），并放进 `tools\wt_debug_*.py` 里可复跑。

### P2-4 stale `TemplateID` 回退没有歧义保护，且不计入统计
- 现象：`worktable.py:803-814` 用"与该 arrangement 槽位 guid 集合的最大重叠数"选模板，`n > best_n` 才替换 →
  并列时**静默取第一个**；实测 11 个 stale arrangement 的候选都唯一（`candidates=[(1,'43619fe2…')]`），
  所以目前没出错。但 `worktable.py:851-852` 的 `position_fallbacks` 只在"模板彻底找不到"时 +1，
  于是 `meta.store_statistics.position_fallbacks = 0` 与"52 个站点实际走了回退"并存（这三份产物恰好没触发，
  `site-guid fallback=0`；其它工作区会触发）。
- 复现：`python -c` 扫描（见 §2 表 9 命令）；`python -c "...json... 'matched by site-guid'"` → 三份产物均 0。
- 建议：回退也计数（另开 `position_stale_fallback`），并在重叠并列时报错/记录候选集。

### P2-5 `pos_source` 取值超出规范三值
- 现象：产物出现 `connector` / `connector_default` / `worktable`（`worktable.py:60-70` 有说明），但规范要求
  `template|adjustment|none`。消费方若按三值分支会漏判（`scene_from_tree.py` 不关心，但下一个消费方会）。
- 建议：保留扩展值，同时加一个 `pos_source_class: template|adjustment|none` 的收敛字段。

### 顺带：任务本身建议的两个判据在这份数据上不成立（写进报告免得下一棒踩）
1. **"子站点阵列必须落在父件 Dimension 内，越界即错"——不成立。** 80 个带 site 子节点的组件里 11 个越界，
   但都是合法设计：`Landscape Nest Base Segment`（`Dimension=150×583.5×4`）有 **3 个 arrangement**，
   甲板巢在 `z=+4`（`MPCarrier_PlateNest_Site`），另有一个**甲板下方的废液滑道**
   `(-17.5,-136.9,-602.7)`（`MPCarrier_WasteSlide_Site`，站点尺寸 `185×110×606.7`）。
   正确的粒度是**每个 arrangement 自身**是否自洽（1×6 @ −96 → 517.5…37.5 ∈ 583.5 ✓；72×25 → 84.5…1859.5 ∈ 1979 ✓）。
2. **"Z 最小值 < −200 mm 需解释"——解释得通，不是错。** `wt_full` 的 `Z min = −991.0` 来自
   `Production Cart 1080[001]`（`size=[2149,1034,798]`，顶面 −193，挂在 `wt:myWT/s2/cc` 的台面下座），
   `−606.7` 来自 `MPCarrier_WasteSlide_Site`（甲板下废液滑道，高 606.7）。X 方向**没有**任何节点越出
   `[−200, 2179]`（0 个）。

---

## 4. 无法验证的项

1. **厂商真实语义**：没有 FluentControl 的渲染/示教画面可对照，所有"坐标对不对"都是**内部自洽 + 物理合理性**，
   不是与厂商输出逐像素比对。`M_site·R_site·T_conn·R_conn` 的施加顺序（自述 §9.10 自己承认只有一处样本可区分）
   我同样无法判定——数据里没有能决定的样本。
2. **`SiteOffsets` 的真实用途**：加和解释通过了弱判据（见 7b），但"这是 z-fighting 抖动 / 还是逐槽绝对修正"
   无法从数据判定。480 mm / 23 mm / 15 mm 的条目更像"真实布局修正"，与"抖动"肯定不是一回事。
3. **网格局部原点约定**（`0…137` vs `−137…0`）：我只验证了"JSON 与文档不一致"，没有解码 `.xmsh`/`.obj` 顶点
   去判定哪个约定是厂商真值（`bounds_check` 用的 `mesh_clean3\*.obj` 是上一棒归一化过的产物，不能作证）。
   `tools\scene_from_tree.py` 的 −137 位移是否正确，取决于这一步。
4. **6138 这个数字的口径**：见 4a。除非作者说明口径，我判"无法判定"。
5. **`--expand-defaults` 的 21 个候选件是否物理上真的存在**：我只验证了"21 个空站点的 xsit 恰好有 1 个
   default 连接器"，没有验证这些候选件在这台机器上装机与否（自述 §8 也承认要靠 `InstrumentConfigurations\*`）。
6. **`wt_gv.json`**：第三份产物（`20260129_GUVwxl-Copy 1`，400 节点）结构与 `wt_tree` 同构，我做了计数/正交/回退
   标记扫描（全 0），但没有单独跑逐节点独立重算。

---

## 5. 附：本次新增的复算脚本（均在 `probe\`，未改动他人文件）

| 脚本 | 作用 |
|---|---|
| `probe\review_placement_scan.py` | 全库目录级复算：1063 模板 / 547 xsit / 10604 xcon / 118 xwsp 的计数与分布（claims 1,2,3,6） |
| `probe\review_placement_recompute.py` | **从零写的独立解析器** + `diff`（逐节点比对 JSON，报最大偏差/首个不吻合）、`allws`（118 个工作区节点守恒）、`phys`（正交/det/父子链/bbox/机械量）、`overlap`（排除祖孙关系的 AABB 相交）、`zchain`（Z 极值溯源）、`posource`（20 节点抽样）、`order`（四种枚举次序的越界对比） |
| `probe\review_placement_order.py` | 阵列次序专项：SiteOffsets 分块/周期、多轴模板实例化是否满员、`SiteTemplateIdentifiers` 周期 |
| `probe\review_placement_claims.py` | 逐条数字复算：网格引用、xsit 引用、连接器一致性、shell 候选、1080 阵列、SiteOffsets 量级、bounds_check、wt_tree 统计 |

关键命令（PowerShell，工作目录 `D:\RE\fluentai-ot`）：

```powershell
python probe\review_placement_scan.py catalogue
python probe\review_placement_scan.py grids
python probe\review_placement_recompute.py diff "C:\ProgramData\Tecan\VisionX\DataBase\SystemSpecific\Worktable\Workspaces\5508f783-2f47-4d9d-b4f0-d8b1d8604c3f.xwsp" out\wt_full.json
python probe\review_placement_recompute.py allws
python probe\review_placement_recompute.py phys out\wt_full.json
python probe\review_placement_recompute.py overlap out\wt_tree.json
python probe\review_placement_recompute.py zchain out\wt_full.json
python probe\review_placement_recompute.py posource out\wt_full.json
python probe\review_placement_order.py
python probe\review_placement_claims.py
```

---

## 6. 给下一棒的三句话

1. 位姿链可以直接用，`wt_full.json`/`wt_tree.json` 的坐标我逐节点复算过（5.7e-14 mm），别再重做这一步。
2. 要动渲染，先读 `SiteOffsets`：它不是噪声，是 0–480 mm 的逐槽修正；`FINDINGS §5.3` 那句会让你把它丢掉。
3. 基座的 −137 mm 不在数据里，在 `scene_from_tree.py` 的名字匹配里；换渲染器/换名字就会错，建议先把它变成数据字段。
