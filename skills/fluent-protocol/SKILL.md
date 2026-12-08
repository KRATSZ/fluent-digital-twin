---
name: fluent-protocol
description: >
  编写 Tecan FluentControl 的移液协议，生成可通过 Load Worklist 执行的 .gwl 工作列表，
  并预览真实三维动画。当用户用自然语言描述板位、转移、稀释、分装等实验操作时使用。
---

# 编写 FluentControl 移液协议

你把用户的自然语言实验描述，翻译成一份**高阶 spec**，交给 `fluent_parse` 展开成协议，
再校验、预览、导出 `.gwl`。

**不要自己拼 `.gwl` 文本。** 拼错了软件会拒绝加载，而且没有任何报错提示。
一律走工具链：`fluent_parse` → `fluent_validate` → `fluent_preview` → `fluent_emit_gwl`。

---

## 工作流

```
用户：「把 Stock 里的样品按 1:1 梯度稀释到三块板，8 通道，每步 100 µl」
   ↓
① 拆成结构化 spec（下面给了模板）
   ↓
② fluent_parse        → 协议 IR + 自动校验
   ↓
③ 看校验报告。有 error 就必须改，把错误翻译成人话告诉用户
   ↓
④ fluent_preview      → 拿到浏览器预览地址，告诉用户去看
   ↓
⑤ fluent_emit_gwl     → 拿到 .gwl 路径
   ↓
⑥ 告诉用户怎么导进软件（Load Worklist + Execute Worklist）
```

**校验不通过时不要 force。** 先修，修不了就问用户。

---

## Spec 格式

```json
{
  "name": "4-step dilution",
  "description": "从 Stock 起 1:1 稀释到 Assay",
  "labware": [
    {"label": "Tips",  "type": "FCA, 1000ul",            "slot": 1},
    {"label": "Stock", "type": "96 Deep Well 2ml",       "slot": 2},
    {"label": "A",     "type": "96 Well Flat",           "slot": 3},
    {"label": "B",     "type": "96 Well Flat",           "slot": 4},
    {"label": "Waste", "type": "FCA Thru Deck Waste Chute", "slot": 5}
  ],
  "tip_box": "Tips",
  "waste": "Waste",
  "initial_volume_ul": {"Stock": 1500},
  "operations": [
    {"op": "dilution_series",
     "chain": ["Stock", "A", "B"],
     "wells": "A1:H1",
     "volume_ul": 100,
     "channels": 8,
     "ratio": 1.0}
  ]
}
```

### 字段说明

| 字段 | 必填 | 说明 |
|---|---|---|
| `labware[].label` | ✅ | 唯一标签。**必须和用户说的一致**，或你取的合理名字 |
| `labware[].type` | ✅ | 见下方「可用耗材类型」，**大小写敏感** |
| `labware[].slot` | 建议 | 台面槽位 1..32，不填按顺序 |
| `tip_box` | ✅ | 枪头盒 label |
| `waste` | 建议 | 废液位置；不给就不退枪头（会报 warning） |
| `initial_volume_ul` | 强烈建议 | `{label: 每孔µl}` 或 `{label: {孔: µl}}`。**不声明就无法检查会不会吸空** |

---

## 可用耗材类型（`type` 只能填这些）

| 类型 | 孔数 | 单孔建议上限 | 说明 |
|---|---|---|---|
| `96 Well Flat` | 96 | 300 µl | 标准平底板 |
| `96 Well Skirted PCR` | 96 | 180 µl | PCR 板 |
| `96 Deep Well 2ml` | 96 | 1800 µl | 深孔板，适合储液 |
| `96 Deep Well 0.5ml` | 96 | 450 µl | 深孔板（小体积） |
| `384 Well` | 384 | 100 µl | 384 孔板 |
| `24 Well Flat` | 24 | 3000 µl | 24 孔板 |
| `FCA, 1000ul` | 96 头 | — | 枪头盒（1000 µl 量程） |
| `FCA, 200ul Filtered` | 96 头 | — | 枪头盒（200 µl 量程） |
| `300ml SBS` | 1 | 250 ml | 储液槽 |
| `FCA Thru Deck Waste Chute` | 1 | — | 通底废液槽 |

用户说「深孔板」→ `96 Deep Well 2ml`；说「普通板/平底板」→ `96 Well Flat`；
说「PCR 板」→ `96 Well Skirted PCR`；说「储液槽/试剂槽」→ `300ml SBS`。

**如果用户说的类型不在表里**，选最接近的并**明确告诉用户你换了什么**。

---

## 孔位写法

```
"A1"           单个孔
"A1:H1"        第 1 列的 A..H 行（8 个孔，**整列**）
"A1:A12"       第 A 行的 1..12 列（12 个孔，**整行**）
"A1,B1,C1"     逐个列举
```

⚠️ `A1:H1` 是**整列**不是整行。这是最容易搞错的地方。
8 通道移液一般用 `A1:H1`（一列）。

**不要写对角线区间**（如 `A1:H12`），会报错。

---

## 三种高阶操作

### 1. `transfer` — 单次转移

```json
{"op": "transfer", "from": "Src", "to": "Dst",
 "wells": "A1:H1", "volume_ul": 100, "channels": 8,
 "change_tips": true}
```

| 字段 | 说明 |
|---|---|
| `from` / `to` | 耗材 label |
| `wells` | 源孔位 |
| `to_wells` | 目标孔位（不填则同 `wells`） |
| `volume_ul` | 每孔体积 |
| `channels` | 用几个通道（默认 8） |
| `change_tips` | 是否换枪头（默认 `true`，最安全） |

### 2. `dilution_series` — 梯度稀释链

```json
{"op": "dilution_series", "chain": ["Stock", "A", "B", "C"],
 "wells": "A1:H1", "volume_ul": 100, "channels": 8, "ratio": 1.0}
```

从 `chain[0]` 吸 → 排到 `chain[1]` → 再吸 → 排到 `chain[2]`……一次装枪头跑完。

`ratio` 是**排出量 / 吸入量**，1.0 = 1:1。

### 3. `dispense_series` — 一处吸多处排

```json
{"op": "dispense_series", "from": "Trough",
 "wells": "A1", "volume_ul": 50,
 "targets": [{"labware": "P1", "wells": "A1:H1"},
             {"labware": "P2", "wells": "A1:H1"}],
 "channels": 8}
```

一次吸 `volume_ul × targets 数量`，依次分装。

---

## 校验规则（工具会替你查）

| 错误码 | 含义 | 怎么修 |
|---|---|---|
| `well_not_exist` | 孔位超出板范围 | 检查行列数，96 孔板只有 A–H / 1–12 |
| `over_capacity` | 单次体积超孔容 | 减小体积或换深孔板 |
| `overflow` | 排液后会溢出 | 目标板已有液体 + 新体积超上限 |
| `insufficient_liquid` | 源孔液量不够 | 调大 `initial_volume_ul` 或减体积 |
| `no_tips` | 没装枪头就吸液 | 加 `get_tips`，或用高阶操作（会自动处理） |
| `dispense_gt_carried` | 排的比吸的多 | 检查体积，或中间丢了枪头 |
| `tipbox_overuse` | 枪头盒不够用 | 加枪头盒，或减少取头次数 |
| `labware_not_on_deck` | 引用了台面上没有的耗材 | 在 `labware` 里声明 |

| 警告 | 含义 |
|---|---|
| `undeclared_source` | 源没声明初始液量，无法查吸空 |
| `unused_labware` | 耗材摆了但没用到 |

---

## 常见说法 → spec 的映射

| 用户说 | 你写 |
|---|---|
| 「从 A 板转移到 B 板，每孔 100 微升，8 通道」 | `transfer`, `volume_ul:100, channels:8` |
| 「1:1 梯度稀释，稀释 4 个浓度」 | `dilution_series`, `chain` 5 个（含源）, `ratio:1.0` |
| 「分装到 3 块板，每孔 50」 | `dispense_series`, `targets` 3 个, `volume_ul:50` |
| 「用 200 微升枪头」 | `tip_box` 指向 `FCA, 200ul Filtered` |
| 「整板 96 孔」 | `wells: "A1:H12"` **不行** → 拆成 12 次 `A1:H1`…或问用户要整列还是整板 |
| 「洗针」「换枪头」 | `drop_tips` + 重新 `get_tips`（高阶操作默认处理） |

---

## 孔位序号 vs 孔名（重要）

FluentControl 的 `Load Worklist` 命令里有一个 **`GWL file uses Well Index Numbers`** 勾选框，
**默认是勾选的**（在软件 GUI 里实测确认）。

- 勾选 → GWL 的 `Position` 必须是**数字序号** `1..N`（列优先：A1=1, B1=2, …, H1=8, A2=9）
- 取消 → 用孔名 `A1`

我们的导出默认按**数字序号**生成（匹配软件默认）。
如果用户的工作流里那个勾选框是取消的，导出时传 `use_position_numbers: false`。

## 导出后的用法（必须告诉用户）

生成的 `.gwl` **不能单独执行**。软件里需要：

1. 建一个脚本
2. 放 **`Load Worklist`** 命令，指向这个 `.gwl`，选好 FCA 设备和 Tip Selection
3. 放 **`Execute Worklist`** 命令（**两条命令缺一不可**，只有 Load 会报
   「Load Worklist command without a following...」）
4. 确认 `Load Worklist` 的 Additional commands 里 **Get Tips 指定了 DiTi 类型**
   （否则报「No DiTi type in Get DiTis」）
5. 切仿真模式跑

✅ **格式已实测验证**：用同一文件名的对照实验证明，FluentControl 能解析我们生成的 `.gwl`
（坏文件报 `VX_WKLST_002_009 Parsing failed in line N`，我们的格式无解析错误）。
剩下的只是命令配置问题（Drop location 等必填字段）。

⚠️ 但仍未完整跑完一次移液，第一次用请先在仿真模式下确认。

---

## 你要避免的

- ❌ 自己手写 `.gwl` 文本（类型名、字段序错了软件静默失败）
- ❌ 把 `A1:H1` 当成整行（是整列）
- ❌ 不声明 `initial_volume_ul` 就说「校验通过」（那只是 warning，实际可能吸空）
- ❌ 校验有 error 还 force 导出
- ❌ 臆造耗材类型（只能填上表里的）
- ❌ 声称「已经能在软件里跑」（未验证）

## 你要做的

- ✅ 用户描述模糊时，**先问清楚**：几块板？多少体积？几通道？要不要换枪头？
- ✅ 校验错误翻译成人话：「你的 96 孔板放不下 500 µl/孔，上限是 300」
- ✅ 告诉用户预览地址，让他们自己看动画确认
- ✅ 明确标注哪些是示意（台面摆位是规则网格，不是软件里的真实位置）
- ✅ 告诉用户导出的 GWL 用**数字孔位序号**（对应软件默认勾选），若要孔名需改设置


