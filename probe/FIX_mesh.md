# FIX_mesh —— 按 `REVIEW_mesh.md` 逐条返工（xmsh 顶点表 / x3d USE / 几何完整性 / 去重）

**一句话**：审查判定「部分证实、需返工」的 7 条 P0/P1 全部修掉，并且**用审查员自己的独立解码器**
（`probe/review_mesh_nrbf.py`、`probe/review_mesh_x3d.py`、`probe/review_mesh_bins.py`，未改一行）
逐件对账：**317/317 件 xmsh、23/23 个 x3d 全部字段误差 0**。

| 项 | 问题 | 状态 | 关键数字 |
|---|---|---|---|
| P0-1 | `textureCoords` 被当顶点表（2 个文件成 1000 mm 点云） | **已修** | 575 / 128×86×44；69,871 / 128×86×66（与独立解码全等） |
| P0-2 | `Coordinate/@USE` 没解析（5 个模块缺 65% 面） | **已修** | mca96 **51 / 146,043**（HEAD 640→**107,024**）；11 模块 **6,347 / 341,176** |
| P1-1 | 越界面被静默当“清洗” | **已修** | 38 个文件有越界、**20 个** `geometry_incomplete`、17 个丢 ≥10%；manifest 汇总 |
| P1-2 | TeachTool90 误杀小尺寸顶点表 | **已修** | **560 part / 1,570 面**，`dropped_parts=[]` |
| P1-3 | 600mlTrough −28% 高度 | **查清** | 19 个“越界”**全是退化填充面**，真实面 0 丢失；结论写进 `note` |
| P1-4 | 去重只按整池字节 | **已修** | fca_standard_gripper 132,732→**7,332**；fixtip96_short 10,272→**520** |
| P1-4b | 轴序对调没提示 | **已加** | `c8c85f2f` = `yxz` + 90°（只提示，未改几何） |
| P2 | 文档被证伪的数字 | **已改** | `FINDINGS_mesh_library.md` 文首「勘误（第三方审查 2026-10-31）」 |

**改动范围**（严格遵守任务书的纪律）：
`core/xmsh.py`（607 → 1,747 行）、`core/x3d.py`（674 → 797 行）、
`assets/meshes/`（317 bin + 317 obj + 317 json + `_manifest.json`，同名覆盖）、
`assets/modules/`（11 bin + 23 json + `_manifest.json`，同名覆盖）、
`probe/FINDINGS_mesh_library.md`、`probe/FIX_mesh.md`（本文件）、
新建调试脚本 `probe/fixmesh_probe1.py`、`probe/fixmesh_compare.py`、`probe/fixmesh_x3d_compare.py`、`probe/fixmesh_verify.py`。
**未动**：`core/worktable.py`、`tools/*`、`docs/*`、`out/*`、`probe/review_mesh_*.py`（审查员产物，只读引用）。

复跑入口（三条命令覆盖全部验收）：

```powershell
cd D:\RE\fluentai-ot\servers\fluent-mcp
python core\xmsh.py all ..\..\assets\meshes --obj     # 重生成 317 件（~27 s）
python core\x3d.py all ..\..\assets\modules           # 重生成 23 个模块（~2 s）
cd ..\..\probe
python fixmesh_verify.py                              # P0/P1 全部验收项，exit 0
python fixmesh_compare.py                             # 2 个 UV 文件 + 10 随机件 vs 独立解码器
python fixmesh_compare.py --all                       # 317 件全量（~4 min）
python fixmesh_x3d_compare.py                         # 23 个 x3d vs 独立解析器
```

---

## P0-1 `.xmsh`：按 NRBF 成员名取顶点表，不再猜「最大的位置型数组」

### 问题
`classify_rows()` 只按「模长是否≈1」区分位置/法线，而 `textureCoords`（UV，取值 0~1）既不是单位向量
也不是 NaN 稀疏，被判成 **position**；`pick_parts()` 再取「段内最大的位置型 float32 数组」，
UV 行数（2292）> 顶点行数（575）→ 必错。产物因此是 1000×1000×1000 mm 的 UV 点云，
且面数/退化面/越界面/deflate offset **全部与真值一致**，任何只查计数与索引的自检都发现不了。

### 改法（`core/xmsh.py`）
1. 新写 `NrbfStream`：真正解析 MS-NRBF 记录流（`SerializedStreamHeader` / `ClassWithMembersAndTypes` /
   `ClassWithId` / `SystemClassWithMembers(AndTypes)` / `MemberReference` / `BinaryLibrary` /
   `ArraySinglePrimitive` / `ObjectNull(Multiple)` / `BinaryObjectString` / `MessageEnd`），
   记录每条 `ArraySinglePrimitive` 的 **objectId**、`data_offset`、`count`、`primitiveType`。
   自证判据：整条流必须解析到 `MessageEnd` **且正好耗尽**（`consumed_all`）。
2. `parts_from_nrbf()`：对每个 `Mesh3D` 类记录，按 **ClassInfo 里的成员声明顺序** 逐成员取成员值
   （成员值是 `MemberReference` 就按 idRef 解引用到数组记录），于是 3 条 float32 按声明顺序落到
   `vertices` / `textureCoords` / `normals`，int32 落到 `triangles` —— 完全确定。
3. `_pick_by_index()` 只作降级（成员缺失时），注释里写死两条判据：
   **① 边界**：`max(int32 索引)+1 ≤ 候选数组长度/3`；**② 覆盖率**：`triangles` 的索引覆盖率最高者优先，
   并列时取顶点数最小者（UV 表行数总是 ≥ 顶点数，取小者恰好避开 UV 表）。
4. 旧的 `classify_rows()` / `scan_arrays()` / `segment_arrays()` 保留为 `decoder="heuristic-fallback"`
   路径，docstring 里写明它们的历史坑，防止有人再把它当主判据。

### 验证命令
```powershell
cd D:\RE\fluentai-ot\probe
python fixmesh_verify.py            # 输出里的 P0-1 段
python fixmesh_compare.py           # 2 个 UV 文件 + 10 随机件 vs probe\review_mesh_nrbf.py
```

### 验证输出（`fixmesh_verify.py` 原样复制）
```
=== P0-1  xmsh 按 NRBF 成员名取顶点表（2 个 UV 陷阱文件）===
 34d75692 30187789part_
   顶点表行数                      我方=575            独立=575            OK
   真值(575 / 69,871)           我方=575            独立=575            OK
   面数                         我方=1146           独立=1146           OK
   真值(1146 / 141,350)         我方=1146           独立=1146           OK
   bbox(池口径)                  我方=[128.0, 86.0, 44.0] 独立=[128.0, 86.0, 44.0] OK
   真值 bbox                    我方=[128.0, 86.0, 44.0] 独立=[128.0, 86.0, 44.0] OK
   .bin 去重后顶点 = 552（顶点表 575）
   textureCoords 行数 = 2292 / vertices 行数 = 575（旧规则就是在这里选错）
 f8660fb6 502863648_x3d
   顶点表行数                      我方=69871          独立=69871          OK
   真值(575 / 69,871)           我方=69871          独立=69871          OK
   面数                         我方=141350         独立=141350         OK
   真值(1146 / 141,350)         我方=141350         独立=141350         OK
   bbox(池口径)                  我方=[128.0, 86.0, 66.0] 独立=[128.0, 86.0, 66.0] OK
   真值 bbox                    我方=[128.0, 86.0, 66.0] 独立=[128.0, 86.0, 66.0] OK
   .bin 去重后顶点 = 68941（顶点表 69871）
   textureCoords 行数 = 209192 / vertices 行数 = 51764（旧规则就是在这里选错）
```

10 个随机件（seed=20251031）+ 2 个 UV 文件，逐件比对**顶点行数 / 唯一点池行数 / 面数 / 退化面 / 越界面 / bbox / deflate offset**：

```
guid                                   name                       顶点行(raw/pool)         面数                    bbox(mm)        判定
34d75692-f67b-4f9b-82d1-8bc9cfa2f2c6   30187789part_              575      /575       1146     /1146      128.0x86.0x44.0 OK
f8660fb6-4e58-4309-b95c-598c7612936c   502863648_x3d              69871    /69871     141350   /141350    128.0x86.0x66.0 OK
d3fb4ff5-07ab-4562-b16a-9c93132fcb39   30069200_X3D               144      /144       284      /284       8.0x8.0x155.0   OK
88d3ce67-7e28-4b9d-a623-ea63ab99d6d2   30054746_BackExtension     25368    /25368     1772     /1772      500.0x144.0x9.0 OK
3b498bcd-d7c5-4fa4-839d-8526ed77e88e   ODTC 96                    408      /408       536      /536       156.5x248.0x124.3 OK
b87ef5e2-b7af-4397-9e88-d43092c118e1   te-vacs                    5988     /5988      6166     /6166      174.0x380.0x56.0 OK
de8fd30f-242e-490b-a329-b8ac4487ebdd   tube_16x100                768      /768       398      /398       16.0x16.0x100.0 OK
25ea8612-b66d-4bd6-9179-264b061cf137   500489530                  2076     /2076      4422     /4422      138.0x95.0x124.0 OK
7c50137c-2fae-4b20-b5d7-6a4466952e5a   0702417_DitiTray           2664     /2664      140      /140       128.0x88.0x16.0 OK
e9966216-7e34-4735-bda9-e85b0b30a0b9   Nest 7mm                   232      /232       614      /614       137.3x95.0x15.0 OK
f47a2f84-b712-4c99-b77c-8dd07935c766   30090599_FCATransferTool   572      /572       1148     /1148      20.0x80.0x80.0  OK
947c8141-1f25-47af-b245-0a3fd12d8bb0   Carousel Right 383mm       360      /360       44       /44        1230.0x780.0x222.0 OK

12/12 件全部字段误差 0；不一致 0 件
```

全量 317 件：

```
317/317 件全部字段误差 0；不一致 0 件
```

> 口径说明：`顶点行(raw)` 对应 `json: raw_vertex_count`，`顶点行(pool)` 对应 `json: vertex_count_table`
> （整池去重后的顶点表行数，也就是「575 / 69,871」这个真值的口径）。`.bin` 里的顶点数在 P1-4 的压缩后
> 分别是 552 / 68,941 —— **顶点表一个没少，只是重复坐标被合并**；`.bin` 的 bbox 仍是 128×86×44 / 128×86×66。

---

## P0-2 `.x3d`：解析 `Coordinate/@USE`（含 `xml.etree` 空元素布尔值这个坑）

### 问题
`core/x3d.py` 取 `Coordinate` 时只认 `point` 属性，遇到 `<Coordinate USE="ID…"/>` 就
`stats["coordinate_missing"] += 1; return None` —— 整个 Shape 丢弃且不计入 part。
`mca96` 因此少 6 个 part / 106,384 个三角形（HEAD 640 → 应有 107,024），`liha_boxed` 少 900 个 Shape。

### 改法（`core/x3d.py`）
1. 新增 `collect_defs(root)` / `resolve(el, defs)`：`USE` 一路解到 `DEF` 元素；解不到返回 `None`。
   **坑（照任务书）：`xml.etree.ElementTree` 的 Element 没有子节点时布尔值为 `False`，
   所以绝不能写 `resolve(x) or x` —— 必须 `r = resolve(x); if r is None: r = x`。**
   代码里这条写成显式分支并在 docstring 里写明原因。
2. `walk()` 里所有子节点先 `resolve` 再分派 → `Shape` / `Transform` / `Group` / 容器上的 `USE` 都支持。
3. `_shape_geometry()` 里：`IndexedFaceSet`/`IndexedTriangle*Set` 本身可以是 `USE`；其子节点
   `Coordinate` 的 `USE` 也解；返回结构改成 dict（`V/F/geom_type/polygons/normal_rows`）。
4. `_normals_count()`：`Normal/@USE` 同样解析（该文件里 1,196 处），解析成功计入 `normal_rows`。
5. `_shape_color()`：`Appearance`/`Material` 上的 `USE` 一并解。
6. `_points()` 加按元素 id 的缓存：`Mca96` 那张 52,553 点的共享坐标表被几十个 `USE` 复用，
   不缓存就要重复解析几十遍。
7. 统计项：`coordinate_use_resolved` / `coordinate_use_unresolved` / `normal_use_resolved` /
   `use_resolved` / `use_missing`，`coordinate_missing` 现在只在**真解不到**时才涨（当前 0）。

### 验证命令
```powershell
cd D:\RE\fluentai-ot\servers\fluent-mcp
python core\x3d.py all ..\..\assets\modules
python core\x3d.py list "C:\Program Files (x86)\Common Files\Tecan\Core\Recent\Data\meta\Mca96\Mca96.x3d"
cd ..\..\probe
python fixmesh_x3d_compare.py          # vs 审查员独立实现 probe\review_mesh_x3d.py
```

### 验证输出
```
OK   cgacad_boxed             parts=287  v=42412   t=1464    130 x 742 x 185 mm
OK   lihavx_shield            parts=1482 v=260557  t=13046   128 x 827 x 948 mm
OK   liha_boxed               parts=925  v=130260  t=5068    137 x 742 x 348 mm
OK   mca96                    parts=51   v=405869  t=146043  223 x 813 x 852 mm
OK   mca96_withgripper        parts=54   v=408502  t=149945  223 x 813 x 852 mm
11/23 有几何，12 个纯 Metadata，合计 26.14 MB / 341176 面
```

`core\x3d.py list` 的 mca96 轴拆分（HEAD 从 1 个 part / 640 面变成 7 个 part / 107,024 面，
那个 52,553 点的共享坐标表 `ID5908194_6` 就是被 `Coordinate/@USE` 引用的）：

```
Mca96\Mca96.x3d  parts=51  stats={'shape_total': 52, 'shape_with_geometry': 51, 'shape_without_geometry': 1,
 'coordinate_use_resolved': 6, 'normal_use_resolved': 6, 'defs': 196, 'normal_use_seen': 6}
  [47] X_AXIS/Y_AXIS/Z_AXIS/HEAD/ShapeIndexedFace_737 HEAD     v=52553  t=1664   size=199.9 x 149.0 x 210.5
  [48] X_AXIS/Y_AXIS/Z_AXIS/HEAD/ShapeIndexedFace_738 HEAD     v=52553  t=896    size=199.9 x 149.0 x 210.5
  [49] X_AXIS/Y_AXIS/Z_AXIS/HEAD/ShapeIndexedFace_739 HEAD     v=52553  t=80     size=199.9 x 149.0 x 210.5
  [50] X_AXIS/Y_AXIS/Z_AXIS/HEAD/ShapeIndexedFace_740 HEAD     v=52553  t=56     size=199.9 x 149.0 x 210.5
  axis X_AXIS   parts=37  tris=1476    size=223.0 x 752.0 x 243.6
  axis Y_AXIS   parts=6   tris=35020   size=165.3 x 120.0 x 423.5
  axis Z_AXIS   parts=1   tris=2523    size=126.0 x 94.0 x 310.0
  axis HEAD     parts=7   tris=107024  size=199.9 x 149.0 x 210.5
```

与审查员独立解析器（`probe/review_mesh_x3d.py`，独立实现、支持 `Coordinate/@USE`）逐文件对账
part 数、三角形数、**按轴三角形分布**：

```
module                   part 我/独立     tri 我/独立      轴分布         判定
cgavx                    352/352       1728/1728     X_AXIS:458,Z_AXIS:1270 OK
cgacad_boxed             287/287       1464/1464     FRAME:1464  OK
...
liha_boxed               925/925       5068/5068     FRAME:5068  OK
mca384vx                 1717/1717     11822/11822   HEAD:2382,X_AXIS:1646,Y_AXIS:7090,Z_AXIS OK
mca96                    51/51         146043/146043 HEAD:107024,X_AXIS:1476,Y_AXIS:35020,Z_A OK
mca96_withgripper        54/54         149945/149945 HEAD:110926,X_AXIS:1476,Y_AXIS:35020,Z_A OK

23 个文件里 0 个不一致；我合计 6347 part / 341176 面
```

---

## P1-1 越界面不再被当“清洗”：`geometry_incomplete` + `coverage` + manifest 汇总

### 问题
`core/xmsh.py:257-259` 与 `:421` 把越界面静默剔掉、只记总数，`ok` 恒为 `true`。
17 个文件因此丢 ≥10% 真实面（最狠 40.7%），下游无从分辨。

### 改法
1. `_face_stats()` 逐 part 给出：`raw_triangles` / `degenerate` / `out_of_range`（非退化且越界的**真实**丢面）/
   `negative_index` / `kept` / `real` / `coverage=kept/real` / `max_index` / `required_vertices`，
   外加审查员口径的 `out_of_range_any`（任何越界面）与 `out_of_range_only_degenerate`。
2. `decode()` 汇总：`geometry_incomplete`（`coverage < 0.98`）、`faces_dropped_by_truncation`、
   `coverage`、`truncated_parts`（内含 `vertices_available` / `required_vertices` / `faces_dropped`）、
   以及自然语言 `note`（写清“文件里顶点表被截断、字节流里没有缺失坐标、不是解码丢面”）。
   **`ok` 保持 `true`**（解析确实成功），完整性单独用 `geometry_incomplete` 表达。
3. `_manifest.json` 汇总：`geometry_complete_count` / `geometry_incomplete_count` /
   `faces_dropped_by_truncation_total` / `incomplete{guid: coverage, kept, real, faces_dropped_by_truncation, truncated_parts}`，
   每个 `meshes[guid]` 也带 `coverage` / `geometry_incomplete` / `note`。
4. 顺带修掉 P2-8：`merge_parts()` 只在“有面的 part”上统计，`parts_without_faces` 单独列出。

### 验证命令
```powershell
cd D:\RE\fluentai-ot\probe; python fixmesh_verify.py     # P1-1 段
cd D:\RE\fluentai-ot; python -c "import json;m=json.load(open('assets/meshes/_manifest.json',encoding='utf-8'));print(m['geometry_complete_count'],m['geometry_incomplete_count'],m['faces_dropped_by_truncation_total'])"
```

### 验证输出
```
=== P1-1  上游顶点表截断不再当“清洗” ===
   geometry_complete=297  geometry_incomplete=20  faces_dropped_by_truncation=199081
   有越界面的文件 = 38 个；丢 ≥10% 真实面的文件 = 17 个
   guid       name                               coverage 保留/真实           丢面
   4c470de6   30052858_SegmentEVOcolor           0.5932   1260/2124       864
   4a772efd   300mL Trough                       0.6818   60/88           28
   47c82654   Te-Chrom MicroPlate Spacer v1      0.6830   1060/1552       492
   a54556ed   Nest 61mm                          0.6977   614/880         266
   e9966216   Nest 7mm                           0.6977   614/880         266
   a18b9b0d   Multipurpose Deck Segment v5 Final 0.7451   16423/22040     5617
   7c2a4753   12 Well Plate v2                   0.7458   5692/7632       1940
   cc2a33c1   502456130.01                       0.7461   102521/137416   34895
   e65e83ba   Inheco ThermoShake with PCR Adapte 0.7708   161880/210004   48124
   9bf959cc   Inheco CPAC with PCR Adapter v0    0.7917   168425/212736   44311
   c6a9aa30   BioShake ELM-T ETS v7              0.7929   17377/21916     4539
   8b2e0d18   Hotel Generic Simplified v9 2 Pos  0.7961   46960/58984     12024
   30587e40   Hotel Generic Simplified v9 3 Nest 0.8020   57840/72124     14284
   307b05d1   Hotel Generic Simplified v9 3 Nest 0.8020   57840/72124     14284
   af4712d0   Hotel Generic Simplified v9 4 Nest 0.8060   68720/85264     16544
   c83428f0   30157273                           0.8421   32/38           6
   2d1cba9b   30039798_asm                       0.8542   41/48           7
   7e827ae4   esteregg_prt                       0.9322   1596/1712       116
   a84ae40b   Teleshake 95 AC                    0.9733   1789/1838       49
   63153c7b   TeachTool90                        0.9758   1570/1609       39
   f8cea7e3   TeChrom RoboColumn Tray Assembly - 0.9880   3049/3086       37
   6808e7a2   TeChrom Waste Tray Assembly - NEW  0.9919   3538/3567       29
   417a8479   100mL Trough                       0.9921   879/886         7
   8f749280   Downholder Assembly - Short RoboCo 0.9978   53056/53172     116
   ae912cf4   Downholder Assembly v8             0.9978   53056/53172     116
   06500a36   8 Grid Segment EVO Pins            0.9986   40716/40772     56
   8e908924   plate96                            0.9990   10799/10810     11
   ac8b48bc   Microplate                         0.9990   10799/10810     11
   4b7a956b   Te-Shake                           0.9996   7822/7825       3
   样例 4c470de6 note: 几何不完整：864 个真实面因索引超出顶点表被丢弃（coverage=0.5932，kept=1260/real=2124）。
   根因是文件里 vertices 成员被上游截断（例如 part0 需要 3168 个顶点、成员里只有 576 行），
   字节流里没有缺失顶点的坐标，解码侧无法恢复 —— 这不是解码丢面。
```

`38 个文件有越界面` 与审查员的「按索引 200,862 面 / 38 个文件」是同一个口径（我方 json 里
`out_of_range_faces_any_criterion` 全量合计 **200,862**）。`≥10%` 的 17 个与 REVIEW P1-1 表中
（含 `c83428f0` 15.8% / `2d1cba9b` 14.6%）**逐个相同**；多出的 3 个（`7e827ae4`/`a84ae40b`/`63153c7b`）
是 2–3% 的截断，被 0.98 的阈值一起标出来了（比审查要求的更严格）。

---

## P1-2 TeachTool90：10 个 part 不再被当“只剩法线表”丢掉

### 问题
`classify_rows()` 用「模长≈1」判法线。TeachTool90 整件 raw 最大边长只有 4.331 mm，
那 10 个 part 的**真实顶点表**只有 3–4 行、模长也≈1 → 被判成 normal 丢弃（550 part / 1,558 面）。

### 改法
P0-1 的成员名对齐自然修好：`vertices` 成员就是顶点表，不再看模长。`dropped_parts` 现在为空。

### 验证命令 / 输出
```powershell
cd D:\RE\fluentai-ot\probe; python fixmesh_verify.py     # P1-2 段
```
```
=== P1-2  TeachTool90 不再误杀小尺寸顶点表 ===
   part 数(真值 560)             我方=560            独立=560            OK
   Mesh3D 节点                  我方=560            独立=560            OK
   面数(真值 1,570)               我方=1570           独立=1570           OK
   面数(独立解码)                   我方=1570           独立=1570           OK
   dropped_parts = 0 个（旧实现 10 个）
   vertices 行数最小的 part = 3 行（模长≈1 但确实是位置）
```

---

## P1-3 `600mlTrough`：是解码丢面还是文件本来如此 → **文件本来如此**

### 问题
`010d94bd 600mlTrough` 现在 124 面、高 90 mm，组件声明 Dimension 125 mm（−28%）；
审查报告记为「丢 19 面」。

### 查证（直接解析三角形的索引分布）
```powershell
cd D:\RE\fluentai-ot\probe; python fixmesh_verify.py     # P1-3 段
```
```
=== P1-3  600mlTrough：是解码丢面还是文件本来如此 ===
   vertices 行数 = 64；triangles 三元组 = 248；max(index) = 78
   越界面(任何口径) = 19，其中退化填充面 = 19，非退化 = 0
   非退化面的 max(index) = 63（< 顶点数 64，说明真实面一个都没丢）
   json: coverage=1.0000  faces_dropped_by_truncation=0  size=[52.85, 157.85, 90.0]
   声明 Dimension = [52.8, 157.8, 125.0]（Z 差 -28.0%）
   note: 另有 19 个「索引越界」只出现在退化填充面里（形如 (64,64,64) 的填充计数，三个索引相同），
   **没有丢掉任何真实面**（faces_dropped_by_truncation=0）…
```

**结论（已写进 json 的 `note`）**：那 19 个“越界”面全是 `(64,64,64)`/`(65,65,65)` 这类**
三点索引相同的退化填充面**（写文件时的填充计数越过了顶点表末尾），非退化面的最大索引只到 63。
所以：**解码侧一个真实面都没丢**（`coverage=1.0`、`faces_dropped_by_truncation=0`）；
网格高 90 mm 是因为文件里的顶点表最高只到 90 mm，**字节流里没有 90–125 mm 之间任何坐标**，
这 35 mm 谁也无法恢复。声明尺寸 125 mm 描述的是该耗材的外廓（含未建模的翻边/盖子），
不是解码错。两个越界口径（19 / 0）都写在 json 里，避免下一个人重复踩。

---

## P1-4 顶点池：先剔未引用 → 再按内容去重（跨池也要合并）

### 问题
去重单位是「整条顶点数组的字节」，池内重复行、池内未引用行都不处理：
`fca_standard_gripper` 132,732 顶点里唯一坐标 7,330（94.5% 重复）、
`fixtip96_short` 10,272 里 9,752 没被任何三角形引用。

### 改法（`merge_parts()` 三级压缩）
1. **整池内容去重**（原逻辑保留）：字节相同的池只留一份。
2. **剔未引用**：每个池取「所有 part 的面引用到的顶点并集」，其余行删掉并重映射。
3. **全局坐标内容去重**：把各池拼成一条数组后 `np.unique(axis=0)` —— 重复常常是**跨池**的
   （`fca_standard_gripper` 两个池各含同样的 3,665 个坐标，一个写 12 遍、一个写 24 遍）。
4. **塌陷保护**：坐标合并会把「三点里两点同坐标」的面压成退化面。被卷进这种面的**行**各给一个
   私有槽位（不合并），保证「任何面里同坐标的两点必然拿到不同槽位」→ 面数/面积/索引范围一律不变。
   代价上界：`最终顶点数 = 用到的坐标类数 + 被卷进塌陷面的行数 ≤ 整池去重行数`，**绝不会膨胀**。
5. json 里报 `dedup` 明细：`rows_raw` / `rows_pool_dedup` / `pool_dedup_dropped` /
   `unreferenced_dropped` / `rows_after_unreferenced` / `coordinate_dedup_dropped` /
   `faces_needing_vertex_split` / `extra_vertices_for_split` / `rows_final` / `reduction`。

### 验证命令 / 输出
```powershell
cd D:\RE\fluentai-ot\probe; python fixmesh_verify.py     # P1-4 段
```
```
=== P1-4  顶点池：先剔未引用 → 再内容去重 ===
   5a6e32a5 fca_standard_gripper
     rows_raw=132732  → 整池去重 132732  → 剔未引用 132732  → 坐标去重 7330    → .bin 7332   （降 94.5%）
     未引用顶点 0、坐标重复 125402、为保住零面积面保留的私有槽位 2
     面数 44292（与独立解码 44292 一致）
   e021a8bc fixtip96_short
     rows_raw=51360   → 整池去重 10272   → 剔未引用 520     → 坐标去重 160     → .bin 520    （降 99.0%）
     未引用顶点 9752、坐标重复 360、为保住零面积面保留的私有槽位 424
     面数 892（与独立解码 892 一致）
```

全量效果：`.bin` 顶点 **2,096,386 → 1,635,513**（−22.0%），顶点表口径 **1,881,872**；
面数 **不变**（4,562,806，与独立解码逐件相等）。
`f8660fb6` 这类“三角形汤”文件只能从 69,871 压到 68,941 —— 它的 141,350 个面里有 78,134 个是
**零面积面**（三点里两点同坐标），合并坐标就必须给这些面留私有槽位（51,050 行），这是数据本身的性质，
不是没压干净。

---

## P1-4b 轴序对调：加 `axis_permutation_hint`，**不改几何**

### 问题
`c8c85f2f plexiglasscheibe1` 网格 bbox 423×4×363，组件 Dimension 4×423.4×363.3（绕 Z 转 90°），
下游若按轴直接摆位会横过来。

### 改法
`decode()` 里新增 `component_dimensions()`（读 `.xcmp` 的 `CarrierOrLabwareTemplate/Dimension` +
`Reference[TypeId=WorktableMesh]`，进程内缓存）与 `axis_permutation_hint(size, dims)`：
* 声明尺寸唯一时才判；被多种尺寸复用的网格给 `perm=null` + 理由；
* 枚举 6 个轴置换，取最大单轴相对偏差最小的那个，≤10% 才认；
* 输出 `{"perm": "xyz"|"yxz"|…, "angle_deg": 0|90|120, "about": "Z"|…, "mesh_size", "declared_dimension",
  "max_deviation", "note"}`。**几何一个字节都没动。**

### 验证命令 / 输出
```powershell
cd D:\RE\fluentai-ot\probe; python fixmesh_verify.py     # P1-4b 段
```
```
=== P1-4b  轴序提示（只提示、不改几何）===
   c8c85f2f plexiglasscheibe1  网格 bbox=[423.0, 4.0, 363.0]  声明 Dimension=[4.0, 423.4, 363.3]
   axis_permutation_hint: perm=yxz  angle=90°  about=Z  最大偏差=0.09%
```

全量分布（`_manifest.json: axis_permutation_counts`）：`xyz` 180 件、`yxz` **4 件**
（`4b19e188 force_measurement_block`、`b2f55a47 24 Eppendorf Adapter`、`c8c85f2f plexiglasscheibe1`、
`f5e4ca86 MTP_384_eppendorf_pcr_03`）、`null` 133 件（无 .xcmp 引用或被多种尺寸复用，不可判）。

---

## P2 文档/注释纠错

* `probe/FINDINGS_mesh_library.md` 文首新增 **「## 勘误（第三方审查 2026-10-31）」** 12 行表，
  逐条列「原来写的（错）→ 改成（对）→ 依据」，并链接 [`REVIEW_mesh.md`](REVIEW_mesh.md) 与本文；
  正文里被证伪的数字全部就地改掉：
  primitiveType（Single=11/Int32=8）、6,552 Mesh3D /最大 560、越界 200,862（38 文件） vs 真实丢面 199,081、
  `191/315`、`315/317`（`.bin` 口径 313/317）、原始三角形 6,605,820 / 退化 1,843,933 / 保留 4,562,806、
  顶点 1,881,872（表）/1,635,513（bin）、17/20 个不完整文件清单、`600mlTrough` 结论、
  x3d 全表（6,347 part / 341,176 面、mca96 51/146,043、HEAD 107,024）、
  「USE 0 处未解析」→ 元素级 14 处 + 节点级 Coordinate/Normal 各 1,196 处。
* `core/xmsh.py` 模块 docstring：
  * 改正 primitiveType 说明（规范原值，不是「整体 +1」）；
  * `normalize_units()` 文档里的阈值 5 → 实际 **3.0**；
  * 新增「deflate 没有 BFINAL 结束块，别拿 eof 当校验」；
  * 新增「顶点表按成员名取」+ 两条降级判据的说明，并记下旧判据的两个坑。
* `core/x3d.py` 模块 docstring：
  * `M_mm = S(1000)·M·S⁻¹` → 实际 `S(1000)·M·S(1/1000)`（`S @ M @ Si`，旋转不变、平移 ×1000）；
  * 新增 `USE` 必须解析的说明，并把「空 Element 布尔值为 False，禁止 `resolve(x) or x`」写进 docstring。
* 自检口径（P2-1）：`FINDINGS` 里「317/317 索引全在范围内、退化面 0」改成明确说明
  **那是过滤后产物的恒真属性**，真正的自检是 part 级 `max(index) vs 顶点表行数` + `coverage`。

---

## 交叉验证总表（全部用审查员独立实现，未改其一行）

| 验证 | 脚本（审查员的） | 规模 | 结果 |
|---|---|---|---|
| xmsh 顶点/面/bbox/offset/退化/越界 | `probe/review_mesh_nrbf.py`（自解析 NRBF，按成员名取几何） | **317/317** | **误差 0** |
| x3d part/面/轴分布 | `probe/review_mesh_x3d.py`（独立实现，支持 `Coordinate/@USE`） | **23/23** | **误差 0** |
| `.bin` 读回自检 | `probe/review_mesh_bins.py 0` | 317 bin | 索引越界 **0** 件、退化面 **0** 件、计数不符 **0** 件、尾部多余字节 **0** 件、面积全 0 **0** 件、面积 > 对角线² **0** 件 |

`review_mesh_bins.py 0` 的真实输出：

```
索引越界: 0 件
退化面:   0 件
bin/json 计数不符: 0 件
bin 尾部有多余字节: 0 件
面积全为 0: 0 件 []
面积 > bbox对角线² 的面: 0 件
…
去重后仍有重复顶点行 top8:
   af800ae6 500895303_prt2                   nv=788    uniq=134    dup=0.830 unused=0
   e021a8bc fixtip96_short                   nv=520    uniq=160    dup=0.692 unused=0
   …
```

`unused=0`（旧产物里 `fixtip96_short` 是 9,752）证明“剔未引用”生效；
残留的 `dup` 是“零面积面必须留私有槽位”的必然结果（见 P1-4 第 4 步）。

---

## 修前 / 修后对照表

### `.xmsh`（317 个文件）

| 指标 | 修前（REVIEW 判定有问题的那版） | 修后 | 说明 |
|---|---|---|---|
| 解出 | 317/317 | 317/317 | 不变 |
| **几何正确的文件** | 315/317（2 件 1000 mm 点云） | **317/317** | P0-1，独立解码逐件误差 0 |
| 顶点（`.bin`） | 2,096,386 | **1,635,513** | P1-4 三级压缩（−22.0%），面数不变 |
| 顶点（顶点表口径） | （无此字段） | **1,881,872** | 与独立复算相等 |
| **面数** | 4,562,794 | **4,562,806** | +12 = TeachTool90 的 10 个 part（P1-2） |
| `Mesh3D` 节点 | 记成 6,502 | **6,552** | 口径纠正（P2-3） |
| 退化面 | 1,843,921 | **1,843,933** | +12 同上 |
| 越界面 | 199,081（29 文件，只有总数） | **199,081 真实丢面 / 200,862 任何越界面（38 文件）** | 两个口径分开记 |
| **几何不完整标注** | 无（`ok` 恒 true） | **20 个文件**带 `geometry_incomplete` + `coverage` + `faces_dropped_by_truncation`，manifest 汇总 | P1-1 |
| TeachTool90 | 550 part / 1,558 面 | **560 part / 1,570 面** | P1-2 |
| fca_standard_gripper | 132,732 顶点 | **7,332** | P1-4（唯一坐标 7,330 + 2 私有槽位） |
| fixtip96_short | 10,272 顶点（9,752 未引用） | **520** | P1-4 |
| 轴序提示 | 无 | **4 件 `yxz`**、180 件 `xyz` | P1-4b，未改几何 |
| bin 体积（MiB） | 76.2 | **70.9** | 磁盘占用（十进制 79.9 MB → 74.4 MB） |

### `.x3d`（23 个文件）

| 指标 | 修前 | 修后 | 说明 |
|---|---|---|---|
| 有几何的模块 | 11 / 12 纯 metadata | 11 / 12 | 不变 |
| **part 合计** | 5,151 | **6,347** | +1,196（=`Coordinate/@USE` 解析数） |
| **三角形合计** | 120,293 | **341,176** | +220,883（+184%） |
| `mca96` | 45 / 39,659（HEAD 640） | **51 / 146,043（HEAD 107,024）** | 缺 6 part / 106,384 面 |
| `mca96_withgripper` | 48 / 43,561 | **54 / 149,945** | 同上 |
| `liha_boxed` | 25 / 945 | **925 / 5,068** | 900 个 Shape |
| `cgacad_boxed` | 8 / 156 | **287 / 1,464** | 279 个 Shape |
| `lihavx_shield` | 1,477 / 10,362 | **1,482 / 13,046** | 5 个 |
| 其余 6 个模块 | 不变 | 不变 | 无 `USE` 几何 |
| `.bin` 体积（MiB） | 14.4 | **26.1** | 面多了，体积必然涨（十进制 15.1 MB → 27.4 MB） |

---

## 还剩下什么（没修 / 修不了）

1. **17+3 个文件的几何缺一段，谁都补不回来**：`vertices` 成员在上游写文件时就被截断了，
   缺失顶点的坐标**不在字节流里**。现在能做的是如实标注（`geometry_incomplete` / `coverage` /
   `faces_dropped_by_truncation` / 每 part 的 `required_vertices` vs `vertices_available`），
   下游 `tools/scene_from_tree.py` 之类要自己决定是否提示“该资产几何不完整”。
   `600mlTrough` 的高度差（90 vs 125 mm）属于同一类：文件里只有 90 mm 那段。
2. **b 轴置换只给提示，没做摆位**：`axis_permutation_hint` 只是“网格 bbox 与组件 Dimension 在哪个轴序上吻合”，
   真正要绕哪根轴、转 +90 还是 −90 度，光靠包围盒判不出来（`angle_deg` 给的是绝对值）。
   摆位属于别人范围，我没动几何。
3. **7 个文件的 `.bin` bbox 比旧产物小**（`34d75692`/`f8660fb6` 是修 P0-1 的必然结果；
   `9e91a89c` 950→673、`28d85a2a` 109→70、`ae2f3d62`/`14798e00`/`a942c0c0` 微小变化）：
   原因是顶点池里有**从未被任何三角形引用**的极值顶点，压缩时被剔除。
   json 里两个口径都留着（`size` = `.bin` 实际几何；`bounds_pool_dedup.size` = 顶点池口径，与独立解码器逐件相等）。
   若下游需要“资产声明范围”，应该用组件 `.xcmp` 的 `Dimension`，不是顶点池 bbox。
4. **x3d 的“米→毫米 + 旋转约定”仍无真机基准**：`M_mm = S(1000)·M·S(1/1000)` 在数学上是
   “平移 ×1000、旋转不动”，与注释一致；但没有 VisionX 运行时做对照（REVIEW §5.3 同样列为无法判定）。
5. **材质/贴图/颜色**：仍不在范围（只取 `diffuseColor`，`Material/@USE` 现在能解了）。
6. **`review_mesh_bins.py` 仍会报“去重后仍有重复顶点行”**：那是零面积面需要的私有槽位（见 P1-4 第 4 步），
   要去掉它就得允许少面或允许退化面，两者都比“多几个顶点”更糟，所以保留并说明。
