# 32 · 接入 pyTecanFluent（表 / 样本 / 方言 / 语义）

上游：<https://github.com/leylabmpi/pyTecanFluent>（MIT），固定 commit
`2760b798b1e1666334835dc20600d6d395e1da6f`（2024-04-18）。
本文件里每条结论都标证据等级：**实测** / **代码级** / **推测**。

---

## 1. 拉了哪些资产

拉取脚本：`python tools/fetch_vendor_refs.py`（幂等，可复跑；`--check` 离线校验 sha256）。

| 类别 | 数量 | 落地目录 | 说明 |
|---|---|---|---|
| 数据库表 | 4 | `tests/fixtures/vendor_refs/database/` | `labware.json`（28 个型号，带 `target_location`）、`tip_type.json`（8 种枪头 + DTH）、`liquid_class.json`（34 个液体类别）、`target_position.json`（7 种巢位及每种的孔数/空位） |
| 工作单样本 | 5 | `tests/fixtures/vendor_refs/samples/` | `TECAN_dilute.gwl`、`basic_96well.gwl`、`basic_96well_win.gwl`（CRLF）、`multi_dispense.gwl`、`reagent_dispense.gwl` |
| 语义来源 | 4 | `tests/fixtures/vendor_refs/source/` | `Dilute.py`、`Pool.py`（本次搬的两条语义）、`Fluent.py`（GWL 记录写法的权威）、`Labware.py`（`[NNN]` 命名的权威） |
| 许可 | 1 | `tests/fixtures/vendor_refs/LICENSE.txt` | MIT 原文 |

合计 **14 个文件**，逐个 sha256 记在 `tests/fixtures/vendor_refs/MANIFEST.json`，
许可与归属写在 `tests/fixtures/vendor_refs/NOTICE.md`。

网络路径：`raw.githubusercontent.com/<sha>/<path>` 固定到 commit（不跟 master，
避免内容漂）；失败依次退到 jsdelivr、ghproxy；TLS 校验失败时降级并在 stdout 明示。
本机实测：三者都通，本次全部走 `raw`。

---

## 2. legacy 方言与 CRLF 是怎么支持的（核心）

### 2.1 三种 A/D 形状，一种 R 形状

上游 `pyTecanFluent/Fluent.py` 里记录是按字段顺序 `';'.join` 出来的（**代码级**）：

- `asp_disp.field_order` = `_ID, RackLabel, RackID, RackType, Position, TubeID, Volume, LiquidClass, TipType, TipMask, ForceRackType`
  ⇒ 11 段（与我们现在写的一致，记作 `canonical11`）
- `Reagent_distribution.key_order` = `_ID` + 16 个字段（`ExcludedDestWell` 收尾）⇒ 17 段

而上游 `tests/data` 里归档的样本各**少一段**（**实测**，逐行数出来的）：

| 样本 | A/D 段数 | 方言 | 记录数 |
|---|---|---|---|
| `TECAN_dilute.gwl` | 10 | `legacy10`（少 `ForceRackType`） | C2 / A100 / D192 / W100 = 394 |
| `basic_96well.gwl` | 10 | `legacy10` | C5 / A139 / D180 / W139 = 463 |
| `basic_96well_win.gwl` | 10 | `legacy10` + CRLF | 同上 463 |
| `multi_dispense.gwl` | 11 | `canonical11` | A1 / D2 / W1 = 4 |
| `reagent_dispense.gwl` | R 16 段 | `rdist16`（少 `ExcludedDestWell`） | 1 |

要点：`multi_dispense.gwl` 是 11 段，而其它三份是 10 段 —— **同一批样本里混着两种方言**，
"按一种写法硬解"一定会有一边错位。

### 2.2 代码位置

| 做了什么 | 位置 |
|---|---|
| 记录对象加方言字段（`raw_kind / n_fields / dialect / named`） | `servers/fluent-mcp/core/worklist.py::WlRecord` |
| 方言识别（10 段→`legacy10`、11 段→`canonical11`、R 15/16 段→`rdist16/17`、裸 `W;`→`wash_bare`） | `worklist.py::parse_line` |
| 换行/BOM/方言统计（`newline / crlf / lf / bom / dialects`） | `worklist.py::scan_file`（`parse_file` 保留原签名转调它） |
| R 记录分名字段（源 5 + 目标 5 + 其它 6） | `worklist.py::REAGENT_FIELDS` |
| 回写保真（`W;` 不变成 `W1;`；R 少一段就回写少一段） | `worklist.py::WlRecord.to_line` |

以前的样子：10 段行被 `params + [""] * 10` 补成 10 个参数，**字段值其实都对**，
但"少了一个字段"这件事没有留痕，于是"解析没报错"被当成了"解析正确"。
现在方言、段数、换行都进了返回值，测试可以直接断言。

### 2.3 CRLF

`scan_file` 按字节读，自己数 `\r\n` 与裸 `\n`，再 `splitlines()`（对两种换行都成立）。
实证不只是"能读通"：`basic_96well_win.gwl`（CRLF）与 `basic_96well.gwl`（LF）
**逐字段比较整条记录流**，463 条记录 0 处差异（**实测**）。

### 2.4 逐字段回归

`python tools/test_gwl_vendor_dialect.py` —— 49 条断言（**实测**）：

- 每份样本：记录数 = 原始字节切出来的行数（防"解析器偷偷丢行"）
- 每种记录：记录种类计数、方言计数、段数
- 首条 / 末条 / 倒数第二条：**11 个字段逐个比对**，期望值是从原文件抄下来的字面量
- 孔位必须是 1..96 的纯数字、体积必须是能 `float()` 的字符串（防整体错位一格）
- legacy10 升格到 canonical11 后重解析，字段值必须**一字不差**
- `W;` / `W1;` / `W;3` 三种写法的回写保真
- 全样本扫描：任何动作记录都不许缺 耗材名/孔位/体积

---

## 3. 映射层：原厂名 ↔ 本机台面名

### 3.1 为什么不按名字模糊匹配

上游耗材名 = `型号[实例序号]`，序号由 `labware.json` 的分配逻辑给出（**代码级**，
见 `Labware.py` 的 `'{0}[{1:0>3}]'.format(labware_type, i + 1)`）。
名字本身不携带"这在台面上什么地方"，所以映射走：

`型号 → labware.json 的 target_location → 本机同一锚点上的实例`

锚点（`target_location`）是上游台面与原厂台面的公共词汇（**代码级**，来自
`target_position.json` 的 7 个巢位名）。本机侧对应关系写在
`servers/fluent-mcp/core/vendor_map.py::ANCHORS`：

| 上游锚点 | 本机功能组 | 本机实例举例 |
|---|---|---|
| `Nest7mm_Pos` | `Carrier.Nest` / `Labware.FCA DiTi` / `Labware.MCA96 DiTi` | `7mm Nest[014]`、`QC_FCA 10ul` |
| `Nest61mm_Pos` | `Carrier.Nest` / `Labware.Microplate` | `61mm Nest[007]`、`QC_96 Well Flat` |
| `Trough_100ml_3` | `Labware.Trough` | `QC_100ml`、`QC_25ml`、`QC_300ml SBS` |
| `Trough_100ml_Wash_1` | `Carrier.Nest` / `Labware.Trough` / `Labware.Wash and Waste` | `Wash Station Trough Nest[001]` |
| `eppendorf` / `eppendorf_5ml` | `Labware.Tube` | `G16x100mm[001..016]` |
| `Falcon10_Pos_1` | `Labware.Tube` | 同上 |

判定口径：**mapped** = 本机有同类同容量的耗材（同型号的多个实例算一个）；
**ambiguous** = 本机有多个不同型号都能承接，或容量无标记无法判断，交人挑；
**gap** = 本机没有能承接的耗材。三类都报，不把模糊匹配算成 mapped。

### 3.2 覆盖率（本机台面 = `out/wt_full.json`，111 个实例）

**mapped 24/28 = 86%，ambiguous 2，gap 2**（**实测**，`python tools/vendor_map.py report`）。
这是**不给臂上下文**的默认口径（只看一份工作单判断不出臂，见 3.3 第 3 条）。

给臂上下文之后：`--arm liha` 与 `--arm mca96` 各自再算一遍，结论写在映射表的
`by_arm` 字段里，两条臂的差异是**真实的物理差异**而不是舍入：

| 型号 | 无臂上下文 | arm=liha（8 通道） | arm=mca96（96 通道） |
|---|---|---|---|
| FCA, 10ul SBS High | mapped（`QC_FCA 10ul`） | mapped | **gap**（MCA96 上没有 10 µl 盒） |
| FCA, 50ul SBS High | mapped（`QC_MCA96 50ul Filtered SBS`） | **gap**（FCA 组没有 50 µl 盒） | mapped |
| FCA, 200ul SBS High | **ambiguous**（缺臂上下文） | mapped（`QC_FCA 200ul`） | mapped（`QC_MCA96 200ul SBS`） |
| FCA, 1000ul SBS | mapped（`QC_MCA96 1000ul SBS`） | **gap**（FCA 组没有 1000 µl 盒） | mapped |

### 3.3 缺口 TOP5

| # | 型号 | 状态 | 原因 |
|---|---|---|---|
| 1 | `384 Well Biorad PCR` | **gap** | 本机台面上没有任何 384 孔耗材/适配器（实测扫了 111 个实例）。**决策：不做**，见 §6 第 1 条 |
| 2 | `PCR Adapter 384 Well and 384 Well Biorad PCR` | **gap** | 同上；这类型号**不能**落到 96 孔平底板上 |
| 3 | `FCA, 200ul SBS High` | **ambiguous** | 缺臂上下文。本机两条臂上都有 200 µl 盒（LiHa 的 `QC_FCA 200ul` / MCA96 的 `QC_MCA96 200ul SBS`），只看 .gwl 判断不出用哪条臂（.gwl 没有臂字段），所以**不猜**，给 `--arm` 就定 |
| 4 | `FCA, 200ul Filtered SBS High` | **ambiguous** | 同上 |
| 5 | `1.5ml / 2ml / 5ml Eppendorf、10ml Falcon` | mapped ✅ | 原先是 ambiguous（管位名字里没有容量），现已由网格几何算出容积判定，见 §7 |

`python tools/vendor_map.py check <gwl> --arm liha|mca96` 可以按臂校验一份工作单；
不给 `--arm` 时枪头那两条会带着提示语保持 ambiguous。

### 3.4 校验工具：给一份 gwl，报出哪些耗材名在本机找不到

    python tools/vendor_map.py check tests/fixtures/vendor_refs/samples/multi_dispense.gwl
    python tools/vendor_map.py check --all
    python tools/vendor_map.py emit      # 重新生成 templates/vendor_labware_map.json

映射表 `templates/vendor_labware_map.json` 由 `emit` 生成，**不许手改**：
`tools/test_vendor_map.py` 会重新算一遍并与文件比对，不一致直接 FAIL（防漂移）。

### 3.5 样本里那些"上游自己也没有"的名字

`96 Well`、`96 Well Skirted PCR`、`384 Well`、`micro15` 这几个名字在
`database/labware.json` 里**查不到**（**实测**：28 个型号里没有它们）——
上游的 `tests/data` 样本是用另一套测试台面生成的，那套配置不在仓库里。
因此它们单独登记在 `core/vendor_map.py::SAMPLE_ONLY`，逐条标证据等级：
`96 Well` / `96 Well Skirted PCR` -> `QC_96 Well Flat` 是**推测**（本机没有 PCR 裙边板型）；
`384 Well` -> 无落位是**实测**；`micro15` -> 无落位是**推测**。

---

## 4. 搬进来的两条实验级语义

上游 `Dilute.py` / `Pool.py` 里，实验级语义不在文档里，在**写工作单的循环**里
（**代码级**）：

- `Pool.py::add_dest`：`cur_pos = dest_start` → 每个新样本 `cur_pos += 1` →
  超过 `n_dest_wells` 就 `cur_pos = 1; dest_plate_cnt += 1`
  ⇒ **目标孔位顺序偏移、满板换板** ⇒ 搬成 `pool_well_offset`
- `Pool.py::pool_samples`：`asp.Volume = df_sub.loc[i, volume_col]`
  ⇒ **每个源的体积可以不同**（不是常数）⇒ 同一条模板里的 `{vols}` = `5,10`
- `Dilute.py`：`--reuse-tips` 时跳过 `Fluent.Waste()`；
  默认每次转移后 `gwl.add(Fluent.Waste())` ⇒ 默认**每步换枪头**
- `Dilute.py::pip_dilutant` + `pip_samples`：先给目标孔加稀释液，再做样本梯度转移
  ⇒ 搬成 `dilute_prefilled`（目标孔预加量走「目标板每孔 X µL」，进容量校验与 IR meta）

### 4.1 新增的两条模板（`templates/nl_library.json`，7 → 9 条）

| id | 渲染后的一句话 | 语义 |
|---|---|---|
| `pool_well_offset` | 把 QC_96 Well Flat、QC_Test Plate 450G 各取 5,10 µL 汇总到 QC_96 Well Flat_2 的 A1 起，8 通道，每次换枪头 | 多源汇总：目标孔 A1 → B1 顺序偏移，体积 5 / 10 不同 |
| `dilute_prefilled` | 目标板每孔 60 µL，梯度稀释 3 级，每次 40 µL：QC_96 Well Flat -> QC_96 Well Flat_2 -> QC_Test Plate 450G | 梯度稀释 + 目标孔预加稀释液 |

`python tools/nl_template.py lint` ：**9/9 可编译**（**实测**）。
`pool_well_offset` 实际展开成 2 个 transfer、8 步，写出的工作单是：

    A;QC_96 Well Flat;;96 Well Flat;1;;5;Water Free Single;;1;
    D;QC_96 Well Flat_2;;96 Well Flat;1;;5;Water Free Single;;1;
    W1;
    A;QC_Test Plate 450G;;96 Deep Well 2ml;2;;10;Water Free Single;;2;
    D;QC_96 Well Flat_2;;96 Well Flat;2;;10;Water Free Single;;2;
    W1;

注意第二段的目标孔是 `2`（= B1），第一段是 `1`（= A1）—— 这就是孔位偏移；
体积 5 / 10 不同 —— 这就是不等体积。

新增的解析能力（`core/nl.py`）：「汇总 / 池化 / pooling」分支 + `offset_well()`
（列优先、与 GWL 的 position 递增同序）+ 逗号分隔的**不等体积列表**。

---

## 5. 门禁与回归

`python tools/run_all.py` 新增 3 条：

| 新增门禁 | 断言数 | 盯什么 |
|---|---|---|
| 上游夹具完整性（`fetch_vendor_refs.py --check`，**离线**） | 14 | 夹具是否还是 MANIFEST 里那个 sha256（防止有人手改夹具让测试变绿） |
| GWL 厂商方言（`test_gwl_vendor_dialect.py`） | 49 | 逐字段 |
| 原厂名 → 本机台面（`test_vendor_map.py`） | 18 | 假阳性防线（384 孔型号必须 gap、未知名字必须 unknown） |

纪律遵守情况：未改 `web/viewer.html`；未写 `C:\ProgramData\Tecan` 任何文件；
未动 `probe/api_b`；`run_all` 全绿（数字见交付回复）。

---

## 6. 明确没做的事 / 现存风险

1. **384 孔相关能力完全缺失**（gap）。
   **决策（lead，2026-12-02）：不做。** 只保留 gap 报告，不凭空造 384 孔型号：
   本机台面上一个 384 实例都没有（实测扫了 111 个），硬造型号只会污染
   `core/labware.py` 的 CATALOG，让后续所有"型号贴合"判断都不可信。
   要真做，先得在台面数据里放进 384 孔板 + 4.5 mm 间距的真实型号。
2. **管位容量是几何近似，不是实测**。`墙厚` 与 `管口余量` 是假设值，见 §7.3；拿到内壁面或实测容积后可以升级证据等级。
3. **R 记录（ReagentDistribution）只解析、不生成**。`worklist.emit_records` 仍然只写
   A/D/W；把 R 写出来要连带处理 `NoOfMultiDisp` / `NoOfDiTiReuses` / `Direction`
   的语义，风险大，本次只做只读侧（解析 + 命名 + 回写保真）。
4. **`[NNN]` 实例序号没有映射到本机的站位号**。本次是"型号级"映射（型号 → 本机同类
   实例集合），不是"站位级"映射（第 8 个 96 孔板 → 具体哪个巢位）。后者需要把
   装配树的父子关系（`uid` 前缀）接进来，本次没做。
5. 上游样本里 `96 Well` / `micro15` 的语义是**推测**（那套测试台面配置不在仓库里）。

---

## 7. 决策落地记录（task-4）

三条决策都落了地，每条都能用命令复跑。**先记 5 个结论数字**（**实测**）：

| 指标 | 决策前 | 决策后 |
|---|---|---|
| mapped | 18/28 = 64% | **24/28 = 86%** |
| ambiguous | 8 | **2**（都是"缺臂上下文"的 200 µl，附提示语） |
| gap | 2 | 2（都是 384 孔，**决策不做**） |

### 7.1 决策 1：384 孔 —— 不做

只留 gap 报告，不造型号。理由写进 §6 第 1 条：台面无 384 实例，硬造型号会污染
CATALOG，让"型号贴合"整体不可信。回归里钉死了"384 必须 gap"（防止哪天有人
为了覆盖率把它映射到 96 孔平底板 —— 这个假阳性在开发中真出现过）。

### 7.2 决策 2：200 µl 枪头盒 —— 按臂选，不是二选一

规则（`core/vendor_map.py::ARM_GROUPS`）：

    arm=liha （8 通道）  -> Labware.FCA DiTi     -> QC_FCA 200ul
    arm=mca96（96 通道） -> Labware.MCA96 DiTi   -> QC_MCA96 200ul SBS

关键点是**上下文缺失时的行为**：.gwl 里没有臂字段（实测：5 份样本里没有任何
臂/通道信息），所以只看一份工作单**判断不出**用哪条臂。此时：

- 保持 `ambiguous`，并在 `why` 里给提示语（`ARM_HINT`）："给 --arm liha 或
  --arm mca96 可以定下来"
- 映射表的 `by_arm` 字段把两条臂的结论并列写出来，让人一眼看到差异

**不猜**的理由：猜对了没人知道，猜错了是静默出错 —— 200 µl 的活让 MCA96 去做
（或反之）在台面上是直接撞头。

顺带一个真实收益：限定了臂之后，"该臂上没有这个容量的盒"会变成 `gap` 而不是
退回同类的别的盒。例如 `--arm liha` 下 1000 µl 与 50 µl 都是 gap（FCA 组没有
这两种盒），`--arm mca96` 下 10 µl 是 gap。这些在无臂上下文时是看不出来的。

用法：

    python tools/vendor_map.py report --arm liha
    python tools/vendor_map.py report --arm mca96
    python tools/vendor_map.py check <gwl> --arm mca96

回归（`tools/test_vendor_map.py::case_arm`）：同一型号两种上下文 → 落位集合
不同且互不相交（`QC_FCA 200ul*` vs `QC_MCA96 200ul SBS`）；缺上下文时必须是
ambiguous 且带提示语；臂上没有的容量必须是 gap。

### 7.3 决策 3：管位容量 —— 从网格算，不靠人拿尺子量

先报一个必须说清的**实测结论**：317 件已解码网格里，管子类网格
（`tube_16x100` / `tube_13x100` / `tube_falcon`）导出的都是**只有外轮廓的
封闭壳** —— 没有任何一个高度环同时给出「外壁 + 内壁」两个分离的半径簇（判定阈值 1.0 mm）。
`tube_falcon` 的管口环是 8.6/9.0/9.49/10.0 的锥口阶梯，最大间距 0.51 mm，脚本把 `rim_max_gap_mm` 一起记进 json 备查，所以那**不是**内壁面。
<br>因此**没有内径可量**，只能按 §7.3 的三层做法估。

| 量 | 来源 | 证据等级 |
|---|---|---|
| 外径 D_out、总高、管口环半径、直壁段起点 | 网格顶点直接算 | **实测** |
| 半径随高度的剖面 r(z) | 网格顶点按高度环切片 | **实测** |
| 容积 V | 沿高度对 r(z) 做**圆台积分**，半径扣掉壁厚 | **推测（几何近似 + 壁厚假设）** |

唯一的假设是 `wall_mm = 1.0`（PP 圆底/锥底管常见壁厚）与 `rim_margin_mm = 2.0`
（管口留 2 mm 不装满），两项都写在 `templates/tube_capacity.json` 的
`assumptions` 里，可以改、改了要重跑 `emit`。同时给出**薄壁上界**
（wall=0 的积分）作为该假设的上界，两个数一起写进 json，**判定用保守的那个**。

    python tools/tube_capacity.py report      # 每个管子的几何推导
    python tools/tube_capacity.py emit        # 写 templates/tube_capacity.json
    python tools/tube_capacity.py --check     # 与 json 比对（防手改/防漂移）

本机结果（wall=1.0 mm）：

| 网格 | D_out | D_in | 可用高 | 估算容积 | 薄壁上界 |
|---|---|---|---|---|---|
| `tube_16x100`（台面上的 G16x100mm） | 16.00 mm | 14.00 mm | 98.0 mm | **14 781 µl** | 19 345 µl |
| `tube_13x100` | 13.00 mm | 11.00 mm | 98.0 mm | 9 166 µl | 12 828 µl |
| `tube_falcon` | 18.00 mm | 16.00 mm | 116.0 mm | 19 664 µl | 25 267 µl |

判定规则：**估算容积 ≥ 上游要的体积就 mapped，不够就 gap**。于是
1.5 ml / 2 ml / 5 ml Eppendorf 与 10 ml Falcon 全部 mapped（14.8 ml ≥ 10 ml）。

回归里故意把表换成一个"装不下"的假设值（500 µl），断言 `10ml Falcon` 必须翻成
`gap` 且原因写"装不下" —— 证明这个结论是**跟着数据走**的，不是写死的。

**这条规矩的边界**：如果哪天拿到带内壁面的网格，把 `has_inner_wall` 为真的管子
按内壁实测半径算，`wall_mm` 假设就可以删掉，证据等级能升到"实测"。

### 7.4 补充：汇总语义按上游对齐，越界改成 fail-closed（验收反馈驱动）

独立验收（nl-acceptance）指出两条，都是**我这个 T4 实现自己带进来的**，已修：

1. **孔位越界静默回绕 A1**：`offset_well()` 里原来是
   `idx = (c * rows + r + k) % well_count`，于是"汇总到 H12 起"的第二个孔变成 A1，
   工作单合法、validate 通过、**零提示**。现改成越界返回 `None`，
   由汇总分支报错并把原句回显，**一条记录都不写**（fail-closed）。
2. **汇总语义与上游 Pool.py::add_dest 相反**：上游是"**同一个样本**的多份进同一孔，
   孔位只在换成另一个样本时 +1，孔数用尽换下一块板"；我原来是"每个源都给一个新孔"。
   现改成用耗材名当样本身份做**同名合并**（名字重复的源落到同一目标孔），
   孔数用尽明确报错而不是偷偷换板（一次汇总只声明一块目标板，换板表达不了）。

三条实测（同一台面 `out/wt_full.json`）：

| 输入 | 修前 | 修后（实测） |
|---|---|---|
| 两个不同源汇总到 `A1` 起 | A1、B1 | A1、B1（不变） |
| 两个不同源汇总到 `H12` 起 | H12、**A1**（合法、零提示） | **报错回显原句，0 条记录** |
| 同一个源写两遍，汇总到 `A1` 起 | A1、B1（当成两个样本） | **A1、A1**（同名合并，与上游一致） |

剩下的"名字里的 200ul 被当体积""认不出孔位回落 A1""`A1..H1` / 第1列 不认"
属于解析层普遍问题，按 lead 的判断统一改成 fail-closed，见 task-5。
