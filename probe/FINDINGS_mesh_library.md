# FINDINGS_mesh_library —— Tecan 两类 3D 资产全量解码（xmsh + x3d）

## 勘误（第三方审查 2026-10-31）

第三方对抗审查（[`REVIEW_mesh.md`](REVIEW_mesh.md)）判定本文「部分证实、需返工」。返工已完成，
逐条「问题 → 改法 → 验证命令 → 验证输出」见 [`FIX_mesh.md`](FIX_mesh.md)；本节只列**本文被证伪的表述**与改后的数。

| # | 原来写的（错） | 改成（对） | 依据 |
|---|---|---|---|
| 1 | `primitiveType` 规范里 `Single=10 / Int32=7`，Tecan 写出的枚举整体 +1 | **规范原值**：`Single=11=0x0B`、`Int32=8=0x08`（`0x07` 是 Int16），没有“整体 +1” | MS-NRBF 2.1.2.2；`core/xmsh.py` 常量注释 |
| 2 | 6502 个 part；最多一个文件 550 part | **6,552 个 `Mesh3D` 节点**；最多 **560**（`63153c7b` TeachTool90）。6502 = 不同的数组三元组数量，差 50 来自 3 个文件里 50 个 `Mesh3D` 通过 `MemberReference` 复用别处已定义的数组（plate96 +20 / Microplate +20 / TeachTool90 +10） | `_manifest.json: total_mesh3d_nodes` |
| 3 | 越界面 199,081（29 个文件） | 按「索引 ≥ 顶点数」的**任何**面计 = **200,862 面 / 38 个文件**；其中 **199,081** 个是「非退化且越界」的真实面（这才是真丢的几何），另 **1,781** 个越界只出现在退化填充面里（如 `600mlTrough` 的 19 面） | json 里两个口径都记：`out_of_range_faces_any_criterion` / `out_of_range_dropped` |
| 4 | 191/317 面数不符 | **191/315**（`mesh_clean3` 只有 315 个 obj，缺 2 件） | REVIEW §2.4 |
| 5 | 305 个文件包围盒从 `[0,0,0]` 起步 | **315/317**（顶点池口径）；按 `.bin` 实际几何是 **313/317** —— 非原点的 4 件里，`14798e00`/`ae2f3d62` 是“0 那一端的顶点从未被三角形引用、压缩时被剔除”，`9ebde894`/`ac8b48bc` 本来就不在原点 | `json: bounds_min` / `bounds_pool_dedup` |
| 6 | 「顶点数组不能按长度猜」，判据是 `classify_rows()`（模长≈1 判法线） | **按 NRBF 成员名对齐**：`Mesh3D` 的 12 个成员顺序固定，`vertices`/`textureCoords`/`normals`/`triangles` 按声明顺序取。`classify_rows()` 只作解析失败时的降级判据。原判据在 `textureCoords`（UV）表上必然选错（2 个文件变成 1000 mm 单位点云），在小尺寸模型上会把真顶点表误判成法线（TeachTool90 少 10 个 part） | FIX_mesh P0-1 / P1-2 |
| 7 | 「剔除越界面 = 清洗」；只有 `c83428f0`/`2d1cba9b` 两个顶点表退化文件 | **38 个文件有越界面，17 个文件丢 ≥10% 真实面（最狠 40.7%）**——上游写文件时 `vertices` 成员被截断，不能算清洗。现在 json 写 `geometry_incomplete` / `faces_dropped_by_truncation` / `coverage=kept/real`，`_manifest.json` 汇总 | FIX_mesh P1-1 |
| 8 | TeachTool90「10 个段里只有法线表（无位置数组）」，550 part / 1,558 面 | 那 10 个段**有**顶点表（3–4 行，模长≈1 只是因为它整件只有 4.331 mm 大），是旧判据误杀。现在 **560 part / 1,570 面** | FIX_mesh P1-2 |
| 9 | 去重按整池字节；「省 5,117,269 行」= 完事 | 整池去重确实省 5,117,269 行（数字对），但**池内/跨池还有大量重复**：`fca_standard_gripper` 132,732 行里唯一坐标 7,330、`fixtip96_short` 10,272 行里 9,752 行没人引用。现在「先剔未引用 → 再全局内容去重」，`.bin` 顶点 2,096,386 → **1,635,513** | FIX_mesh P1-4 |
| 10 | 「自检：317/317 索引全在范围内、退化面 0」当结论 | 那是**过滤后产物**的恒真属性（P2-1），对 P0-1/P1-1 完全不敏感。真正的自检是 part 级 `max(index) vs 顶点表行数` + `coverage` | FIX_mesh P2 |
| 11 | `.x3d`：11 个模块 5,151 part / 120,293 面；`mca96` 45/39,659、HEAD 640 面 | **6,347 part / 341,176 面**；`mca96` **51/146,043**、HEAD **107,024** 面。根因是 `Coordinate/@USE` 没解析（漏了 1,196 处坐标 `USE`） | FIX_mesh P0-2 |
| 12 | `.x3d`「`USE` 引用 0 处未解析」 | 元素级 `USE` 确实都解析了（14 处），但**节点级 `Coordinate`/`Normal` 的 `USE` 全被丢掉**（1,196 处）—— 错的结论就出在这句“0 处未解析”上 | FIX_mesh P0-2 |

**口径说明（重要）**：本文「顶点数」现在有两个数：
* **顶点表行数**（整池去重后、未剔未引用）= 与独立解码器对账用的口径，`json: vertex_count_table`，全量 **1,881,872**；
* **`.bin` 顶点数**（再经「剔未引用 + 全局坐标去重」）= 实际交付的几何，`json: vertex_count`，全量 **1,635,513**。

「面数」两处都是 **4,562,806**（过滤退化面/越界面之后），与审查员独立复算逐件相等。

---

**结论先行**（下表已按返工后的产物更新）

| 资产 | 文件数 | 结果 | 顶点（.bin / 顶点表） | 三角形 | 产物 |
|---|---|---|---|---|---|
| 耗材/工作台网格 `.xmsh` | 317 | **317 成功 / 0 失败**（其中 20 个 `geometry_incomplete`，见 §六） | 1,635,513 / 1,881,872 | 4,562,806 | `assets/meshes/`：317 × `.bin` + 317 × `.obj` + 317 × `.json` + `_manifest.json`（70.9 MB bin） |
| 仪器模块 `.x3d` | 23 | **11 有几何 / 12 纯 Metadata** | 1,942,917 | **341,176**（6,347 part） | `assets/modules/`：11 × `.bin` + 23 × `.json` + `_manifest.json`（26.1 MB） |

代码：`servers/fluent-mcp/core/xmsh.py`、`servers/fluent-mcp/core/x3d.py`。
摆位/装配不在本次范围（由别人做），这里只产出**干净几何 + 元数据**。

---

## 一、`.xmsh` 解码链路（byte 级实测）

```
.xmsh  = UTF-8 XML，根 sd:VxData
         Payload/ObjectName                     <- 资产真名
         Payload/PayloadData/WorktableMesh/Mesh <- base64

base64 -> 外层 .NET BinaryFormatter(MS-NRBF)
          00 01 00 00 00 | FF FF FF FF | 01 00 00 00 | 00 00 00 00   (SerializedStreamHeader)
          0C <libId> <len> 'Tecan.VisionX.Worktable.Core.WorktableBase, Version=1.0.0.59'  (BinaryLibrary)
          ...
          >>> raw-deflate 字节直接贴在这些记录后面，没有长度前缀 <<<

raw deflate -> 内层 BinaryFormatter：MeshArchiveGraph { mesh: Mesh3D }
          Mesh3D 成员顺序（固定）：
            children addendums color material vertices textureCoords
            normals triangles smoothness triangleStrips triangleFans triangleIsles

几何数组 = ArraySinglePrimitive 记录
          0F | objectId:i32 | count:i32 | primitiveType:u8 | count*元素
          实测只有两种 primitiveType：0x0B = 11 = Single(float32)，0x08 = 8 = Int32
          —— 这是 MS-NRBF 的**规范原值**（PrimitiveTypeEnumeration），
          不是“Tecan 私有枚举”，0x07 是 Int16 不是 Int32。
```

要点：

1. **deflate 起点只能靠“解压自证”找。** 实测 317 个文件全部落在 offset **1364 ~ 1449** 之间。判定标准写死在 `find_payload()`：先做“以合法内层 NRBF 头开头 + 前 512 字节含 `Tecan.VisionX`”的便宜筛，再做**语义自证**（整条 NRBF 流解析到 `MessageEnd` 且正好耗尽）。
   早期解码器只要求“解出 > 64 字节”，于是把某些文件里一段假的 deflate 流解成了 116 个 `0xC8`（`338b4d20 carrier_trought_320_2` 就是这么被误判成“无几何”的）。
   注意这套 deflate **没有 BFINAL 结束块**（`decompressobj.eof` 恒为 False、`unused_data` 为空），别拿 `eof` 当校验。
2. **几何数组在流里是背靠背排列的**：一条记录结束的位置通常正好是下一条的 `0F`。
   所以扫描是“链式前进 + 只接受 pt∈{0x0B,0x08}”，类名/成员名里偶然出现的 `0x0F` 全部被过滤掉。
3. **一个 xmsh 往往包含多个 Mesh3D**（父 mesh + children 集合）。实测 **6,552 个 `Mesh3D` 节点**分布在 317 个文件里，最多一个文件 **560** 个（`63153c7b` TeachTool90）。
   （旧稿写“6502 个 part / 最多 550”——6502 是“数组三元组数量”，差 50 来自 3 个文件里 50 个 `Mesh3D` 通过 `MemberReference` 复用了别处已定义的数组。）
4. **顶点表按 NRBF 成员名取，不按长度/模长猜。** `Mesh3D` 的成员顺序固定为
   `children addendums color material vertices textureCoords normals triangles smoothness triangleStrips triangleFans triangleIsles`，
   解析 `ClassWithMembersAndTypes` 时按声明顺序把 3 条 float32 数组分给 `vertices`/`textureCoords`/`normals`、int32 分给 `triangles`（成员值是 `MemberReference` 就按 idRef 解引用）。
   旧做法（“段内最大的位置型数组”，位置/法线靠“模长是否≈1”）在 UV 表上必然选错——`34d75692` 的 `vertices` 只有 575 行、`textureCoords` 却有 2292 行，于是产物变成 1000×1000×1000 mm 的 UV 点云；`f8660fb6` 同理。这条降级判据只剩“解析失败时兜底”，判据写在 `_pick_by_index` 的注释里（`max(index)+1 ≤ 候选长度/3` + 索引覆盖率最高 + 覆盖率并列取顶点数最小）。
5. **每个 Mesh3D 子件都自带一整份顶点池。** `Diti_halter_mit_loch` 的 3152 行顶点池被重复写了 237 次（≈9 MB，payload 的 97%）。合并时按顶点数组字节内容去重，实测省掉 **5,117,269** 行重复顶点。
   此外池内还有两类冗余，现在一并处理：**从未被三角形引用的行**（`fixtip96_short` 10,272 行里 9,752 行）和**跨池重复的坐标**（`fca_standard_gripper` 132,732 行里唯一坐标 7,330）。见 §六。
6. **三角形数据里约 28% 是垃圾面**：`(a,a,b)` / `(0,0,0)` 这类填充，退化面 **1,843,933** 个；另有 **200,862** 个面按索引口径越界（38 个文件），其中 **199,081** 个是非退化、真丢几何的越界面，**1,781** 个只出现在退化填充面里。全部在导出时剔除并记进 json（两个口径分开记）。

### 段内解析产物（`decode()` 的 meta，节选新字段）

```json
{ "guid": "...", "name": "ObjectName", "source": "...xmsh",
  "payload_offset": 1449, "payload_bytes": 9242344,
  "decoder": "nrbf-member-align",
  "nrbf": {"records": 1460, "ended": true, "consumed_all": true,
           "mesh3d_nodes": 44, "aligned": 44, "fallback": 0},
  "mesh3d_nodes": 44,
  "parts": [{"index":0,"segment":0,"vertex_source":"member:vertices",
             "vertex_offset":0,"vertex_count":3152,"vertex_referenced":3152,
             "triangle_count":1972,"triangles_raw":3944,
             "triangles_degenerate_dropped":1972,
             "triangles_out_of_range_dropped":0,
             "coverage":1.0,"vertices_available":3152,"required_vertices":3152,
             "truncated":false, ...}, ...],
  "vertex_count": 3152,                    // .bin 里实际写的顶点数
  "vertex_count_table": 747024,            // 顶点表行数（整池去重后）= 对账口径
  "dedup": {"rows_raw":747024,"rows_pool_dedup":743872,"pool_dedup_dropped":3152,
            "unreferenced_dropped":0,"coordinate_dedup_dropped":0,
            "rows_final":743872,"reduction":0.0038, ...},
  "degenerate_dropped": ..., "out_of_range_dropped": ...,
  "out_of_range_faces_any_criterion": ..., "out_of_range_only_degenerate": ...,
  "coverage": 1.0, "geometry_incomplete": false, "faces_dropped_by_truncation": 0,
  "axis_permutation_hint": {"perm":"xyz","angle_deg":0,"about":null,...},
  "unit": "m->mm", "unit_scale": 1000.0,
  "unit_basis": "最大边长 0.1278 < 3，判为米并 ×1000",
  "bounds_min": [...], "bounds_max": [...], "size": [...],
  "bounds_pool_dedup": {...}, "note": null,
  "ok": true, "error": null }
```

## 二、此前“121 个解不出来”的真相

不是解不出来，是旧解码器（`D:\RE\xmsh2obj.py` 的 `scan_arrays` + `identify`）有三条规则会误杀：

| 旧规则 | 误杀方式 | 现代码做法 |
|---|---|---|
| `_f32_ok`：1e-6 < \|v\| < 1e6，且不许 NaN | 坐标里出现 0.0/极小值/NaN（缺失法线）就整条数组作废 | 按 NRBF 成员名取数组，不做数值合法性猜测 |
| 顶点 = 最长的 `len%3==0` float32 数组 | 常常选中**法线表** → 导出单位立方体（`600mlTrough`/`100mL Trough`/`PositionCarrier_Small2` 的历史 OBJ 尺寸都恰好是 2.0 = 单位立方体） | 按成员名取 `vertices`（不再是“最长/位置型”启发式） |
| 只取一对 (vertices, triangles) | 多 part 文件只导出第一个 part（243/317 个文件是多 part） | 每个 `Mesh3D` 记录一个 part，全部合并 |

复跑实测：121 个“失败”文件里 **119 个立即解出**，剩下 2 个（下面单独说）也能解出**部分**几何。

另外 `D:\RE\mesh_clean3` 里现有的 315 个 OBJ **不是同一套算法产出的**（196 个是旧版产物，119 个是后补的）：**191/315** 与本次结果面数不一致，典型如 `Carousel Left Std` 只有 24 个面（本次 44 个、15 个 part）、`600mlTrough` 顶点是 79 行单位法线（本次 64 个真实位置）。所以它只能当参考，不能当基准。

## 三、vertex 表被上游截断的 xmsh —— 实测结论

`c83428f0` / `2d1cba9b` 两个是最早发现的例子，**但同类一共 38 个文件有越界面、17 个文件丢 ≥10% 真实面**（清单见 §六）。这些文件都能解压、都有几何数组，**都有几何，只是 `vertices` 成员不够长**。下面两个的记录头 32 字节逐一如下。

### `c83428f0-3abc-4e1f-9ea8-6a1e84e33af6` — ObjectName `30157273`

payload 2633 字节，deflate offset 1365，几何数组 **f32×2 + i32×1**，三段紧邻（最后一段正好顶到 MessageEnd）：

```
0F 09 00 00 00 | 30 00 00 00 | 0B | 54 e3 a5 3d 06 81 15 3f 00 00 00 00 54 e3 a5 3d ...
   -> oid=9  count=48  pt=0x0B(float32)  16 个顶点，bbox 0.168 × 0.584 × 0.004 m  ✅ 真实位置
0F 0A 00 00 00 | 66 00 00 00 | 0B | 00 00 00 80 00 00 00 80 00 00 80 bf 00 00 c0 ff ...
   -> oid=10 count=102 pt=0x0B(float32)  34 行，90 行是 NaN、有限行模长恒为 1  ❌ 法线表
0F 0B 00 00 00 | a8 00 00 00 | 08 | 00 00 00 00 02 00 00 00 01 00 00 00 ...
   -> oid=11 count=168 pt=0x08(int32)   56 个三角形，max(index)=33  ← 需要 34 个顶点
```

结论：**该 xmsh 的顶点表是退化的** —— 位置数组只有 16 个顶点，三角形却引用到 33。能解出 32 个面（剔除退化 18 个、越界 6 个），尺寸 168 × 584 × 4 mm。

### `2d1cba9b-365d-42b0-aed3-2481a00aef76` — ObjectName `30039798_asm`

payload 3053 字节，deflate offset 1365，几何数组 **f32×2 + i32×1**，三段紧邻（最后一段正好顶到 MessageEnd）：

```
0F 09 00 00 00 | 3C 00 00 00 | 0B | 8f c2 75 3f 96 43 8b 3c 00 00 00 00 00 00 00 00 ...
   -> oid=9  count=60  pt=0x0B(float32)  20 个顶点，bbox 0.96 × 0.021 × 0.51 m  ✅ 真实位置
0F 0A 00 00 00 | 93 00 00 00 | 0B | 00 00 00 00 f4 fd 34 bf f4 fd 34 bf 00 00 00 00 ...
   -> oid=10 count=147 pt=0x0B(float32)  49 行，108 行是 NaN、有限行模长恒为 1  ❌ 法线表
0F 0B 00 00 00 | D8 00 00 00 | 08 | 00 00 00 00 02 00 00 00 01 00 00 00 ...
   -> oid=11 count=216 pt=0x08(int32)   72 个三角形，max(index)=48  ← 需要 49 个顶点
```

结论：同样**顶点表退化**（位置 20 个，索引引用到 48）。能解出 41 个面（剔除退化 24 个、越界 7 个），尺寸 960 × 21 × 510 mm。

**给 Lead 的答复**：这两个 xmsh 都**含几何**，不是空网格；它们的问题是«顶点表行数不够覆盖三角形索引范围»（上游写文件时只写了一部分顶点）。现在按“成员名取 vertices + 越界面标注”能产出可用的部分几何，并在 json 里明确写 `geometry_incomplete` / `faces_dropped_by_truncation` / `coverage`，不再当“清洗”静默吞掉。

## 四、单位判定

317 个文件的**原始**最大边长分布是双峰，中间是空档：

| 区间 | 文件数 | 代表 |
|---|---|---|
| 0.03 – 2.16（米） | 233 | `501022344_troughRack4Sites` 0.336、`30048277_200_frame` 1.98、`Transportwagen_200` 2.156 |
| **2.16 – 4.33（空档）** | **0** | —— |
| 4.33 – 1422（毫米） | 84 | `FridaReader` 35.4、`Deck Segment` 583.5、`30048277_200_frame` 1422 |

所以阈值取 **3.0**（落在空档里），比仓库早期用的 5.0 安全：5.0 会把 raw 4.331 的 `TeachTool90` 误判成米 → 4331 mm。

证据链（1080 机架）：

```
0b4f4340-55a1-4896-aeb1-e192ef755910  ObjectName '30048277_200_frame_prt'
  raw bbox  1.980 × 0.607 × 0.137      (米)
  ×1000  =  1980  × 607  × 137  mm
  VisionX Dimension 1979 × 606.5 × 137 mm   ✅ 对得上
8e908924 plate96  raw 0.127 m -> 127 × 85 × 16 mm  ✅（96 孔板标准 127.76 mm）
```

结果：`m->mm` 233 个、`mm` 84 个。唯一歧义点是 `TeachTool90`（raw 4.331，判为毫米 → 4.3 mm）；它那 10 个“只剩法线表”的段其实**有**顶点表（3–4 行，因为整件只有 4.3 mm 大，模长才≈1），已随 P0-1 修好（见第六节）。

## 五、坐标范围与规模

315/317 个文件的包围盒从 `[0,0,0]` 起步（Tecan 导出的局部坐标原点在自身左下角；按 `.bin` 实际几何是 313/317，差的 2 件是极值顶点从未被三角形引用、压缩时被剔除）。尺寸：

| 项 | 值 |
|---|---|
| 全部尺寸最小值 | 4.331 × 2.953 × 2.913 mm（`TeachTool90`） |
| 全部尺寸最大值 | 2156 × 1034 × 799 mm（`Transportwagen_200`） |
| 三角形最多 | `502358946.01` 393,455 面 / 106,991 顶点（表口径；`.bin` 106,595） |
| 顶点最多 | `NBE Column in Holder` 121,128 顶点（表口径；`.bin` 121,059）/ 355,386 面 |

面数 top-5：

| GUID | 名字 | 顶点（表 / .bin） | 面 | 单位 | 尺寸 (mm) |
|---|---|---|---|---|---|
| `d37a273b` | 502358946.01 | 106,991 / 106,595 | 393,455 | mm | 127.800 × 85.400 × 107 |
| `234a110e` | 502358944.01 | 107,406 / 105,643 | 374,894 | mm | 127.800 × 85.400 × 75.541 |
| `a8b3c13f` | NBE Column in Holder | 121,128 / 121,059 | 355,386 | mm | 127.500 × 85.499 × 62.700 |
| `aaf98807` | Atlas_Column_in_Holder | 121,128 / 121,059 | 355,386 | mm | 127.500 × 85.499 × 62.700 |
| `9ec90d07` | 502358943.02 | 93,996 / 92,029 | 323,160 | mm | 127.800 × 85.400 × 72.541 |

## 六、清洗、自检与几何完整性

| 项 | 数量 |
|---|---|
| `Mesh3D` 节点（= part 数） | **6,552**（最大单文件 560） |
| 原始三角形（数组里读到的） | **6,605,820** |
| 剔除退化面 `(a,a,b)`/`(0,0,0)` | **1,843,933**（27.9%） |
| 越界面（按「索引 ≥ 顶点数」的任何面） | **200,862**（38 个文件） |
| ↳ 其中非退化、真正丢掉的真实面 | **199,081** |
| ↳ 其中只出现在退化填充面里（不影响几何） | **1,781** |
| 保留面 | **4,562,806** |
| 整池去重省掉的顶点行 | **5,117,269** |
| 顶点表行数（整池去重后）= 对账口径 | **1,881,872** |
| 剔未引用顶点 | 13,916 |
| 全局坐标内容去重 | 394,303 |
| 为保住“零面积但不能少的面”而保留的私有槽位 | 234,277 |
| **最终 `.bin` 顶点** | **1,635,513** |

**几何完整性（P1-1）**：`_manifest.json` 里 `geometry_complete_count = 297`、
`geometry_incomplete_count = 20`、`faces_dropped_by_truncation_total = 199,081`。
20 个文件里 **17 个丢 ≥10% 真实面**（最狠 `4c470de6` 40.7%），另外 3 个是 2–3% 的小截断：

| 文件 | coverage | 保留/真实 | 丢面 |
|---|---|---|---|
| `4c470de6` 30052858_SegmentEVOcolor | 0.5932 | 1,260 / 2,124 | 864 |
| `4a772efd` 300mL Trough | 0.6818 | 60 / 88 | 28 |
| `47c82654` Te-Chrom MicroPlate Spacer v1 | 0.6830 | 1,060 / 1,552 | 492 |
| `a54556ed` / `e9966216` Nest 61mm / 7mm | 0.6977 | 614 / 880 | 266 |
| `a18b9b0d` Multipurpose Deck Segment v5 | 0.7451 | 16,423 / 22,040 | 5,617 |
| `7c2a4753` 12 Well Plate v2 | 0.7458 | 5,692 / 7,632 | 1,940 |
| `cc2a33c1` 502456130.01 | 0.7461 | 102,521 / 137,416 | 34,895 |
| `e65e83ba` Inheco ThermoShake v2 | 0.7708 | 161,880 / 210,004 | 48,124 |
| `9bf959cc` Inheco CPAC v0 | 0.7917 | 168,425 / 212,736 | 44,311 |
| `c6a9aa30` BioShake ELM-T ETS v7 | 0.7929 | 17,377 / 21,916 | 4,539 |
| `8b2e0d18`/`30587e40`/`307b05d1`/`af4712d0` Hotel Generic v9 | 0.796–0.806 | — | 12,024 / 14,284 / 14,284 / 16,544 |
| `c83428f0`/`2d1cba9b` | 0.8421 / 0.8542 | 32/38、41/48 | 6 / 7 |
| `7e827ae4` esteregg_prt / `a84ae40b` Teleshake 95 AC / `63153c7b` TeachTool90 | 0.932 / 0.973 / 0.976 | — | 116 / 49 / 39 |

**`600mlTrough`（P1-3）**：`vertices` 64 行、`triangles` 索引到 78，但**越界的 19 个面全是 `(64,64,64)`/`(65,65,65)` 这类三点相同的退化填充面**，非退化面最大索引只到 63 —— 也就是**一个真实面都没丢**（`faces_dropped_by_truncation = 0`，`coverage = 1.0`）。保留几何 52.85 × 157.85 × 90 mm 而组件 Dimension 声明 52.8 × 157.8 × 125 mm（Z −28%），根因是文件里顶点表最高只到 90 mm，字节流里没有更高处的坐标 —— 不是解码丢面。

自检（读回每个 `.bin`，用审查员的独立 bin 校验脚本 `probe/review_mesh_bins.py 0`）：
**317/317 索引全在范围内、退化面 0、bin 头计数与 json 一致、尾部无多余字节、面积全为 0 的件 0、面积超过 bbox 对角线的件 0**。
注意：这类检查是**过滤后产物**的恒真属性（P2-1），真正有信息量的是上面 part 级的 `max(index) vs 顶点表行数` 与 `coverage`。

**唯一“整段放弃”的情况**：没有。解析层面 317/317 全部 `Mesh3D` 都拿到了 `vertices`/`triangles`（`nrbf.aligned == nrbf.mesh3d_nodes`），`dropped_parts` 全空。

唯一有“整段放弃”的文件：**没有**。`Mesh3D` 层面 317/317 全部拿到 `vertices`/`triangles`，`dropped_parts` 全空；`63153c7b TeachTool90` 那 10 个段经 P0-1 修复后正常解出（560 part / 1,570 面）。

## 七、`.x3d` 模块清单

x3d 是 X3D/VRML97 文本，几何节点只有 `IndexedFaceSet`（`coordIndex` 用 `-1` 分隔多边形）。层级靠 `Transform/@DEF`：`X_AXIS > Y_AXIS > Z_AXIS > HEAD`，三个轴的 `translation` 实测全是 `0 0 0`（静止姿态，运动由软件驱动）。单位是米，`parse()` 已 ×1000 换成毫米，`matrix` 也换成了毫米空间（`M_mm = S(1000)·M·S(1/1000)`，即 `world = V_mm·Rᵀ + 1000·t`）。

**`DEF`/`USE` 必须解**：除元素级 `USE`（14 处）外，还有 **1,196 处节点级 `Coordinate/@USE`**（`mca96` 6、`mca96_withgripper` 6、`liha_boxed` 900、`cgacad_boxed` 279、`lihavx_shield` 5）+ 同样数量的 `Normal/@USE`。
漏掉它的后果是 5 个模块少 65% 三角形（11 个模块合计 5,151 part / 120,293 面 → 真实 6,347 part / 341,176 面）。

| 模块 | 源文件 | part | 三角形 | 尺寸 (mm) | 轴 |
|---|---|---|---|---|---|
| `cgavx` | `Cga\CgaVx.x3d` | 352 | 1728 | 127.000 × 800.998 × 897.801 | X_AXIS, Z_AXIS |
| `cgacad_boxed` | `Cga\cgaCAD_boxed.x3d` | **287** | **1,464** | 130.006 × 741.501 × 185.000 | — |
| `omronimager` | `Grippers\OmronImager.x3d` | 0 | 0 | — | — |
| `_proto2_referencepin1` | `Grippers\_Proto2_referencePin1.x3d` | 0 | 0 | — | — |
| `_proto3.5_referencepin1` | `Grippers\_Proto3.5_referencePin1.x3d` | 0 | 0 | — | — |
| `_proto3_referencepin1` | `Grippers\_Proto3_referencePin1.x3d` | 0 | 0 | — | — |
| `_short_tubefingers` | `Grippers\_short_tubeFingers.x3d` | 0 | 0 | — | — |
| `barcodereader` | `Grippers\barcodeReader.x3d` | 0 | 0 | — | — |
| `centricgripper` | `Grippers\centricGripper.x3d` | 0 | 0 | — | — |
| `eccentricfingers` | `Grippers\eccentricFingers.x3d` | 0 | 0 | — | — |
| `eccentricfingerslong` | `Grippers\eccentricFingersLong.x3d` | 0 | 0 | — | — |
| `referencepin1` | `Grippers\referencePin1.x3d` | 0 | 0 | — | — |
| `tubefingers` | `Grippers\tubeFingers.x3d` | 0 | 0 | — | — |
| `myrius1080` | `Instrument\Myrius1080.x3d` | 1 | 526 | 2150 × 919.493 × 1152.003 | — |
| `myrius480` | `Instrument\Myrius480.x3d` | 1 | 636 | 1150 × 920.800 × 1152.003 | — |
| `myrius780` | `Instrument\Myrius780.x3d` | 1 | 552 | 1650 × 919.317 × 1152.003 | — |
| `lihavx` | `Liha\LiHaVx.x3d` | 1476 | 10346 | 128.002 × 826.552 × 947.704 | X_AXIS |
| `lihavx_shield` | `Liha\LiHaVx_Shield.x3d` | **1,482** | **13,046** | 128.002 × 826.552 × 947.704 | X_AXIS |
| `liha_boxed` | `Liha\liha_boxed.x3d` | **925** | **5,068** | 136.502 × 741.501 × 348.200 | — |
| `standardtip1` | `Liha\standardTip1.x3d` | 0 | 0 | — | — |
| `mca384vx` | `Mca384\Mca384Vx.x3d` | 1717 | 11822 | 216.803 × 825.212 × 878.893 | HEAD, X_AXIS, Y_AXIS, Z_AXIS |
| `mca96` | `Mca96\Mca96.x3d` | **51** | **146,043** | 223 × 813.097 × 852.497 | HEAD, X_AXIS, Y_AXIS, Z_AXIS |
| `mca96_withgripper` | `Mca96\Mca96_WithGripper.x3d` | **54** | **149,945** | 223 × 813.097 × 852.497 | HEAD, X_AXIS, Y_AXIS, Z_AXIS |

11 个有几何的模块合计 **6,347 part / 341,176 面**（旧稿的 5,151 / 120,293 是漏 `Coordinate/@USE` 的数）。

12 个纯 Metadata（只有 `AxisConfig`/`CenterOffset`/`SpreadOffset` 之类，没有 `Coordinate`）：

```
omronimager, _proto2_referencepin1, _proto3.5_referencepin1, _proto3_referencepin1, _short_tubefingers, barcodereader, centricgripper, eccentricfingers, eccentricfingerslong, referencepin1, tubefingers, standardtip1
```

### 轴层级 → 合并包围盒（与 FINDINGS_arm_axes.md 交叉验证）

**`mca96`**（51 个 part / 146,043 面）

| 轴 | part | 三角形 | 合并包围盒尺寸 (mm) | bounds_min → bounds_max |
|---|---|---|---|---|
| HEAD | **7** | **107,024** | 199.901 × 149.003 × 210.507 | [-90.950, -66.102, -19.998] → [108.951, 82.901, 190.509] |
| X_AXIS | 37 | 1476 | 223 × 751.997 × 243.600 | [-110.500, -5.002, 341.896] → [112.500, 746.995, 585.496] |
| Y_AXIS | 6 | 35020 | 165.300 × 120.002 × 423.499 | [-81, -45.800, 409] → [84.300, 74.202, 832.499] |
| Z_AXIS | 1 | 2523 | 126 × 94 × 310.024 | [-63, -46, 172] → [63, 48, 482.024] |

**`mca384vx`**（1717 个 part / 11822 面）

| 轴 | part | 三角形 | 合并包围盒尺寸 (mm) | bounds_min → bounds_max |
|---|---|---|---|---|
| HEAD | 426 | 2382 | 172.500 × 158.209 × 284.574 | [-86.250, -79.209, -7.431] → [86.250, 79.000, 277.142] |
| X_AXIS | 349 | 1646 | 209.034 × 755.005 × 532.112 | [-104.552, -9.002, 339.350] → [104.481, 746.003, 871.462] |
| Y_AXIS | 879 | 7090 | 216.803 × 132.402 × 417.712 | [-108.414, -66.206, 338.254] → [108.390, 66.196, 755.966] |
| Z_AXIS | 63 | 704 | 126.000 × 92.004 × 325.007 | [-63.002, -46.005, 169.465] → [62.998, 46.000, 494.472] |

**`cgavx`**（352 个 part / 1728 面）

| 轴 | part | 三角形 | 合并包围盒尺寸 (mm) | bounds_min → bounds_max |
|---|---|---|---|---|
| X_AXIS | 140 | 458 | 127 × 750.500 × 519.300 | [-63.499, -9.002, 344.001] → [63.501, 741.498, 863.301] |
| Z_AXIS | 212 | 1270 | 75.800 × 119.000 × 586.252 | [-35.299, -59.500, -34.500] → [40.501, 59.500, 551.752] |

**`lihavx`**（1476 个 part / 10346 面）

| 轴 | part | 三角形 | 合并包围盒尺寸 (mm) | bounds_min → bounds_max |
|---|---|---|---|---|
| X_AXIS | 1476 | 10346 | 128.002 × 826.552 × 947.704 | [-64.498, -69.300, -0] → [63.504, 757.252, 947.704] |

MCA96 的轴拆分与 `probe/FINDINGS_arm_axes.md` 逐项对齐（**X/Y/Z 三轴的面数完全一致**；尺寸因为分组口径略有差别，
差在柱体宽 219→223 mm，其余 ≤1 mm。HEAD 那一栏变化很大，见下）：

| 轴 | 本解码器（修好后） | FINDINGS_arm_axes.md |
|---|---|---|
| X_AXIS（立柱） | 1,476 面 / 223.0 × 752.0 × 243.6 mm | 1,476 面 / 243.6 × 751.0 × 219.0 mm ✅ |
| Y_AXIS（臂主体） | 35,020 面 / 423.5 × 120.0 × 165.3 mm | 35,020 面 / 423.5 × 120.0 × 165.3 mm ✅ |
| Z_AXIS（导轨） | 2,523 面 / 310.0 × 94.0 × 126.0 mm | 3,163 面（= Z_AXIS 2,523 + HEAD **640**）⚠️ |
| HEAD（吸头架） | **107,024 面 / 7 个 part** | 164 × 19 × 6 mm 子树（只数到 640 面）⚠️ |

**注意**：`FINDINGS_arm_axes.md` 里 HEAD = 640 面、Z_AXIS 合计 3,163 面这两个数**是基于漏掉 `Coordinate/@USE` 的解析**得到的；
HEAD 子树真实是 7 个 part / 107,024 面（那个 52,553 点的共享坐标表 `ID5908194_6` 正是被 `USE` 引用、原来整个跳过），
所以「Z_AXIS 3,163」应改为「Z_AXIS 2,523 + HEAD 107,024」。轴归属逻辑（`axis` 取最深已知轴）不变。

整机 **51 个 part / 146,043 面**，与审查员独立 X3D 解析器（`probe/review_mesh_x3d.py`）逐项相等：
该脚本对 23 个文件复算的 part 数、三角形数、按轴三角形分布与我方 `assets/modules/*.json` **23/23 全同**（`probe/fixmesh_x3d_compare.py`）。

注：`axis` 取路径里**最深**的已知轴（`X_AXIS` 是整机根，所有几何都在它下面；按最外层分组会全部落进 X_AXIS，没有信息量）。json 里另有 `root_axis` 和 `axis_path`。

## 八、可复现命令

```powershell
cd D:\RE\fluentai-ot\servers\fluent-mcp

# 1) 全部 xmsh -> bin + obj + json + _manifest.json
python core\xmsh.py all ..\..\assets\meshes --obj

# 2) 单个 xmsh（打印一遍 meta 摘要）
python core\xmsh.py one "C:\ProgramData\Tecan\VisionX\DataBase\SystemSpecific\Worktable\Meshes\0b4f4340-55a1-4896-aeb1-e192ef755910.xmsh" ..\..\assets\meshes

# 3) 全部 x3d -> bin + json + _manifest.json
python core\x3d.py all ..\..\assets\modules

# 4) 打印某个 x3d 的 part 清单（node_path / 轴 / 面数 / 包围盒）
python core\x3d.py list "C:\Program Files (x86)\Common Files\Tecan\Core\Recent\Data\meta\Mca96\Mca96.x3d"
```

Python 侧 API：

```python
from core import xmsh, x3d
V, F, meta = xmsh.decode(path)          # V f32[N,3] mm, F u32[M,3], meta['ok']
xmsh.to_obj(V, F, 'out.obj', meta)
xmsh.to_bin(V, F, 'out.bin')            # 复用 core/meshbin.py 的 write_bin

parts = x3d.parse(path)                 # list[Part]
p = parts[0]
p.node_path, p.axis, p.matrix, p.V, p.F, p.color, p.kind
p.bounds()                              # 世界包围盒（mm）
```

## 九、坑与未做的事

1. **`mesh_clean3` 不能当基准**：196 个旧产物 + 119 个后补，算法不一致，191/**315** 面数对不上；其中一批（`600mlTrough`/`100mL Trough`/`300mL Trough`/`PositionCarrier_Small2`…）顶点表被错当成法线表，几何是单位立方体。本次产物**不要**再混用那份。
2. **退化面规律**：三角形数组里约 28% 是填充，几乎每个 part 的“真实面”都紧跟着一条退化面。只丢退化面而不丢越界面，会得到“索引看起来合法但其实跨了 part”的假几何 —— 必须逐 part 校验索引范围（现在 part 级记 `coverage` / `required_vertices` / `vertices_available`）。
3. **顶点池重复**：多 part 文件里顶点池被重复序列化（最多 ×237），合并时按字节内容去重；去重是“同内容才合并”，不会误合并不同零件。池内残留的重复坐标与未引用行另做两级压缩（见 §六）。
4. **38 个文件有越界面、20 个 `geometry_incomplete`**（`c83428f0` / `2d1cba9b` 只是其中最早发现的两个），它们的 `vertices` 成员被上游截断，缺失的顶点坐标在文件里根本不存在，**谁也恢复不了**；下游要按 `coverage` 决定是否提示“该资产几何不完整”。
5. **12 个 gripper x3d 只有 Metadata**（`Grippers\*.x3d`、`standardTip1.x3d`）：几何应该在 xmsh 里（同名零件），需要靠别的元数据把两边对上——不在本次范围。
6. **x3d 里的 `USE`/`DEF`**：23 个文件里 DEF 合计 11,949 个、元素级 `USE` 14 处、**节点级 `Coordinate`/`Normal` `USE` 各 1,196 处**——全部解析。`IndexedTriangleSet` 类型在现有文件里没有出现，代码里已按 `index`/fan/strip 三种模式实现；`coordinate_missing` 现在只在**真解不到**时才涨（当前 0）。教训：`xml.etree` 的空 `Element` 布尔值是 `False`，`resolve(x) or x` 会把解出来的 DEF 又换回 USE 占位符（P0-2 第一次修就是这么没修干净的）。
7. **没有做**：摆位矩阵（模型坐标 → 台面坐标）、LOD、材质以外的外观、xmsh 里的贴图引用。
8. **轴序提示只是个 hint**：4 个网格的 bbox 与组件 `Dimension` 只在轴置换后吻合（`c8c85f2f plexiglasscheibe1` 等 4 件，`perm = "yxz"` ≈ 绕 Z 转 90°），json 里给 `axis_permutation_hint`，**没有改几何**，摆位侧自行决定是否用。

