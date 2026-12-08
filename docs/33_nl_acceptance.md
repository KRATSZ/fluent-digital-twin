# 33 · 自然语言层独立验收（真实测试，不看实现只看外部标准）

**一句话结论：现在不能交给实验员用。** 语言层"能出文件"，但**一半该拒的输入它放过去了**，
而且放过去的方式是"静默把 8 个孔改成 1 个孔""把 100 µL 改成 200 µL"这种——产物看着合法、
校验说 ok、实验员没有任何提示。这类错一次就废一批样。

| 复跑 | 命令 |
|---|---|
| 全量打分 | `python tools\nl_acceptance.py` |
| 打分+端到端 | `python tools\nl_acceptance.py --e2e` |
| 只跑几条 | `python tools\nl_acceptance.py --only H01,G02,C06` |
| 语料 | `tests\nl_acceptance\corpus_core.jsonl`（76 条） |
| 原始输出 | `out\acc\nl\<id>.out.txt`、`out\acc\nl\<id>.gwl` |
| 机器可读结果 | `out\acc\nl_scores.json`、`out\acc\nl_scores.md` |

被测版本：工作区 `1080_RGA_MCA96Gripper_FCA`（`out/wt_full.json`，111 实例），
入口 `tools\nl2gwl.py`（任务书指定的主入口）。全程未启动 FluentControl、未写 `C:\ProgramData\Tecan`。

---

## 一、分数四件套

| 指标 | 值 | 分子/分母 | 说明 |
|---|---|---|---|
| **通过率** | **53.9%** | 41 / 76 | 严格全对才算通过（格式对且意思对） |
| **误放率** | **50.0%** | 11 / 22 | 该拒却过——**这一项直接判死刑** |
| **误拒率** | 27.8% | 15 / 54 | 该过却拒（含 5 条崩溃） |
| **静默改写** | **9 条 / 9 处** | — | 产物与用户原话不一致且**无任何提示** |
| 过但意思错 | 16.7% | 9 / 54 | 校验通过，但产物的意思和用户说的不是一回事 |
| 崩溃 | 5 条 | D07 D08 E05 E06 F01 | 抛 Python traceback |

口径（照任务书写，没自创）：
- **通过率** = PASS / 总条数；PASS 要求"该过且过对"或"该拒且拒了"。
- **误放率** = 该拒却过 / 该拒条数。
- **误拒率** = 该过却拒（含崩溃）/ 该过条数。
- **静默改写** = 产物字段 ≠ 用户原话，且 stdout/stderr 里没有任何一行说明这个改动。
  反例（**不算**静默）：`未指定通道数，按 8 通道处理`——用户确实没写，说了就不算。
  特别注意一种"假装披露"：用户明明写了孔位，系统提示 `未指定孔位，按 A1 处理`。
  这句话是**假的**，本轮按"未披露"计（否则 5 条误放会被洗白）。

---

## 二、按层归因（哪一层在犯病）

| 层 | 条数 | 通过 | 过但意思错 | 误放 | 误拒 | 静默改写 |
|---|---|---|---|---|---|---|
| 语言解析 | 41 | 27 | 1 | 7 | 6 | 7 |
| 语义展开 | 27 | 10 | 8 | 4 | 5 | 2 |
| 工作单格式（含校验器） | 8 | 4 | 0 | 0 | 4 | 0 |

读法：**语言解析层是重灾区**（41 条里 14 条不过，7 条误放全是"认不出就静默回落 A1"）；
**语义展开层不出错则已、一出就是"意思错"**（9 条里有 8 条在这层，主要是汇总/池化与级数）；
**工作单格式层的 4 条误拒全部来自同一个校验器缺陷**（未声明液量被当成 0，见 Top5-5）。

## 三、按语料分类

| 分类 | 条数 | 通过 | 过但意思错 | 误放 | 误拒 | 静默改写 |
|---|---|---|---|---|---|---|
| 转移基础 | 8 | 7 | 0 | 0 | 1 | 0 |
| 单位混 | 7 | 6 | 0 | 0 | 1 | 0 |
| 孔位写法 | 11 | 5 | 0 | **5** | 1 | **5** |
| 六类操作 | 9 | 5 | 1 | 0 | 3 | 0 |
| 多句指代 | 7 | 0 | 2 | 2 | 3 | 2 |
| 术语歧义 | 6 | 2 | 1 | 2 | 1 | 1 |
| 汇总池化 | 8 | 2 | **5** | 1 | 0 | 0 |
| 病态输入 | 12 | 10 | 0 | 1 | 1 | 0 |
| 英文混写 | 6 | 3 | 0 | 0 | 3 | 0 |
| 工作单格式 | 2 | 0 | 0 | 0 | 2 | 0 |

三条实话：
1. **病态输入 10/12 拦住了**——这一点做得不错（负体积、0 体积、超量程、I1、不存在的耗材、缺目标、丢头都拒了）。
2. **孔位写法 11 条里 5 条误放**——同一类错误反复出现，不是偶发。
3. **多句指代 0/7 通过**——`再重复三次`、`把上面那步反过来`、`同上但体积减半` 全部失效，
   其中 `再重复三次` 和 `同上但体积减半` 是**静默失效**（产物少了一半还当成功）。
4. **汇总/池化（上一轮新加的代码）8 条里 6 条不过**——任务书让我重点打这里，确实最脆。

---

## 四、Top5 待修（按"能废掉多少样"排序）

### Top1 · 耗材名里的数字+单位被当成体积（会直接加错量）

`QC_MCA96 200ul SBS`、`QC_300ml SBS` 这类名字里的 `200ul / 300ml` 被当成体积字面量，
用户写的体积反而丢了。

```
$ python tools\nl2gwl.py "从 QC_MCA96 200ul SBS 取 100 µL 到 QC_96 Well Flat 的 A1" --out x.gwl
volume    : 200.0 µL | channels=8 | wells=A1
    {"op": "transfer", "channels": 8, "from": "QC_MCA96 200ul SBS", "to": "QC_96 Well Flat",
     "wells": "A1", "volume_ul": 200.0}
validate  : ok=True errors=0 warnings=4
--- x.gwl ---
A;QC_MCA96 200ul SBS;;FCA, 1000ul;1;;200;Water Free Single;;1;
D;QC_96 Well Flat;;96 Well Flat;1;;200;Water Free Single;;1;
```

用户要 100 µL，工作单写 200 µL，**校验 ok、零警告**。`QC_300ml SBS` 那条更狠：
`取 10 µL` 变成 `300000.0 µL`（只是碰巧被 `over_capacity` 拦住，属运气好，不是设计对）。
影响语料：G01（误拒）、G02（过但意思错+静默改写）、F11（误拒）。

### Top2 · 「汇总/池化」不汇总，且越界会静默回绕到 A1

「汇总到 A1 起」= pooling，多个源应该进**同一个**孔（按项目自己引用的
`tests/fixtures/vendor_refs/source/Pool.py`：`dest_pos_idx[cur_sample]` 同名 → 同孔；
`cur_pos > n_dest_wells` 时 `cur_pos = 1` **并且 `dest_plate_cnt += 1` 换下一块板**）。
实际实现是「每个源换下一个孔」，而且到板尾直接回绕到 A1、**不换板、不报错**：

```
$ python tools\nl2gwl.py "把 QC_96 Well Flat、QC_96 Well Flat_2 各取 5,10 µL 汇总到 QC_Test Plate 450G 的 A1 起，8 通道，每次换枪头"
    {"op": "transfer", ... "to": "QC_Test Plate 450G", "wells": "A1", "volume_ul": 5.0}
    {"op": "transfer", ... "to": "QC_Test Plate 450G", "wells": "B1", "volume_ul": 10.0}

$ python tools\nl2gwl.py "把 QC_96 Well Flat、QC_96 Well Flat_2 各取 5、10 µL 汇总到 QC_Test Plate 450G 的 H12 起"
    {"op": "transfer", ... "wells": "H12", "volume_ul": 5.0}
    {"op": "transfer", ... "wells": "A1",  "volume_ul": 10.0}      ← 回绕
validate  : ok=True errors=0 warnings=4                           ← 不报
```

一句话：**样本会被倒进别的孔，工作单说没问题。** 影响语料 H01 H02 H03 H04 H06 H08（8 条里 6 条）。
附带：`volume :` 那一行汇总后显示 `5.1 µL`、`10.2 µL`（5/10 拼串的产物），也会误导人。

### Top3 · 认不出的孔位一律静默回落 A1（8 孔变 1 孔）

`第1列`、`A1..H1`、`A1到H1`、`第1-8列`、`A1 和 B1` 全部被当成"用户没写孔位"，落成 A1，
校验 ok：

```
$ python tools\nl2gwl.py "从 QC_96 Well Flat 取 20 µL 到 QC_96 Well Flat_2 的第1列"
wells= |  ... "wells": "A1"
note      : 未指定孔位，按 A1 处理        ← 用户明明写了「第1列」
validate  : ok=True errors=0 warnings=3

$ python tools\nl2gwl.py "从 QC_96 Well Flat 取 20 µL 到 QC_96 Well Flat_2 的 A1..H1"
"'wells': 'A1'"                           ← 连 note 都没有，完全无声
A;QC_96 Well Flat;;96 Well Flat;1;;20;Water Free Single;;1;   ← tipmask=1，只用了 1 根枪头
```

8 通道用户以为做了一列，实际做了 1 个孔。项目自己 `docs/09` 写的是"**认不出就原样回报，不猜**"，
这条红线现在破了。与 `A1-H1` 对照更能说明这是漏实现而不是设计：
`A1-H1` 是支持的（产出 A1:H1，正确），同义的 `A1到H1`/`A1..H1` 就不支持。

### Top4 · 主入口 `nl2gwl.py` 在多操作输入上崩溃（含模板库自己的句子）

```
$ python tools\nl2gwl.py "洗针 3 次，然后从 QC_96 Well Flat 取 50 µL 到 QC_96 Well Flat_2 的 A1:H1" --out x.gwl
Traceback (most recent call last):
  File "D:\RE\fluentai-ot\tools\nl2gwl.py", line 36, in main
    % (rep['volume_ul'], rep['channels'], rep['wells'], rep['change_tips']))
       ~~~^^^^^^^^^^^^^^
KeyError: 'change_tips'          （空输入时报的是 KeyError: 'volume_ul'）
```

同一句话走 `tools\one_shot.py` 是好的（4 条记录、语法 PASS）。
也就是说**同一句话，两个入口给两个结论**；而崩的正好是 `templates/nl_library.json` 里
`wash_then_transfer` / `mix_then_transfer` 渲染出来的原句——
`nl_template.py lint` 报 9/9 PASS，因为它们走的是另一条打印路径。
崩溃的都是"报告头打印"，不是解析本身，但实验员看到的就是 traceback。
影响语料：D07 D08 E05 E06 F01（5 条，占误拒数的 1/3）。

### Top5 · 校验器把「未声明液量」当成 0，同一块板前后自相矛盾

```
$ python tools\nl2gwl.py "transfer 20 uL from QC_96 Well Flat to QC_96 Well Flat_2, whole plate"
validate  : ok=False errors=88 warnings=3
  ⚠️ undeclared_source: QC_96 Well Flat 没有在 meta.initial_volume_ul 里声明初始液量，按未知液量处理
  ❌ insufficient_liquid [步骤 5]: 步骤 5 从 QC_96 Well Flat A2 吸 20 µl，但只有 0 µl
  ❌ insufficient_liquid [步骤 5]: ... B2 ... 只有 0 µl        （共 88 条）
```

第一组（A1:H1）按"未知"放行，第二组起按"0 µl"报错——同一块板、同一个校验器，两套说法。
后果是**整板转移这种最常规的操作被拦死**（gwl 只写出 37 条就停），
正常写法（`源板每孔 300 µL，…整板`）才能过。影响语料 C10 D06 I01 J02 E01（5 条误拒）。

**其他已知问题（不占 Top5 名额但都要修）**

| # | 问题 | 证据 |
|---|---|---|
| 6 | `dilute_prefilled` 模板的「目标板每孔 60 µL」被整段丢掉，`ops` 里没有 prefill 字段，校验 ok —— 预加稀释液没了，浓度全错 | D09；`nl_template.py lint` 仍报 PASS |
| 7 | 「再重复三次」（中文数字）完全不生效，只做 1 次，无提示；「同上但体积减半」也是 20 µL 原样 | E02、E04 |
| 8 | 「同上但体积减半」「把上面那步反过来」这种指代被整句丢弃，前半句照做，校验 ok | E03、E04 |
| 9 | 源=目标（同一实例）不报错，校验 ok=True：`从 QC_96 Well Flat 取 100 µL 到 QC_96 Well Flat 的 A1` | F09；`从 96 孔板 … 到 96 孔板_2` 两块都绑到同一实例，仍 ok=True（G03） |
| 10 | 96 通道整板压成 1 条 A + 1 条 D、tipmask=255，`validate` 仍 ok=True（提示只在 stderr 一行「注意」） | J01；这条**有明示**，算"限制已披露"，不算静默，但应该在 validate 里出 warning |
| 11 | 枪头盒永远取 `QC_MCA96 1000ul SBS`，单通道/8 通道也是它，validate 不警告（与 task-4「按臂选盒」的决策直接冲突） | A04、A07 全部如此 |
| 12 | 口语动词导致体积丢失：`帮我把 … 里 100 微升挪到 …` → `volume: None` → 被 `bad_volume` 拒；同义句 `取…到` 就正常 | A02 |
| 13 | 数字紧贴单位无空格：`100微升到` 解析不出体积 | B07 |
| 14 | 英文只认极窄句式：`Transfer 20 uL From the 96 well flat to …`（多一个 the）拒；`wash 3 times` 拒 | I02、I06 |
| 15 | 梯度稀释「3 级」只展开 2 次转移，`levels=3` 写进 IR 但没落地；两次转移之间不换头不洗针（带液串孔），校验 ok | D04 |

---

## 五、完整失败清单（逐条，可复跑）

复跑单条：`python tools\nl_acceptance.py --only <id>`，原始输出见 `out\acc\nl\<id>.out.txt`。

### 5.1 误放 11 条（该拒却过）

| id | 原文 | 期望 | 实际 |
|---|---|---|---|
| C04 | `…到 QC_96 Well Flat_2 的 A1到H1` | 拒（认不出区间写法） | 过；`wells="A1"`，只说"未指定孔位" |
| C05 | `…的 A1..H1` | 拒 | 过；`wells="A1"`，**一句话都没有** |
| C06 | `…的第1列` | 拒 | 过；`wells="A1"` |
| C07 | `…的第1-8列` | 拒 | 过；`wells="A1"` |
| C08 | `…的 A1 和 B1` | 拒 | 过；只做 `A1`，B1 消失 |
| E03 | `…的 A1。把上面那步反过来` | 拒（不支持指代） | 过；后半句整句丢弃 |
| E04 | `…的 A1，同上但体积减半` | 拒 | 过；体积仍 20 µL（应 10） |
| F09 | `从 QC_96 Well Flat 取 100 µL 到 QC_96 Well Flat 的 A1` | 拒（源=目标） | 过；`ok=True errors=0` |
| G03 | `从 96 孔板 取 20 µL 到 96 孔板_2 的 A1` | 拒（两个名字都被绑到同一实例） | 过；两块都解析成 `QC_96 Well Flat`，`ok=True`，等于源=目标 |
| G05 | `…第 1 个孔` | 拒 | 过；按 A1 蒙对 |
| H04 | `…各取 5、10 µL 汇总到 … 的 H12 起` | 拒（第二个源超出本板孔数） | 过；第 2 个源回绕到 **A1**，`ok=True` |

### 5.2 误拒 15 条（该过却拒，含 5 条崩溃）

| id | 原文摘要 | 失败点 |
|---|---|---|
| A02 | `帮我把 … 100 微升挪到 …` | 体积没解析出 → `volume: None` → `bad_volume` |
| B07 | `取 100微升到` | 数字紧贴单位无空格 → 体积丢失 |
| C10 | `…A1:H12`（默认通道） | 校验器 88×`insufficient_liquid`，gwl 只写 37 条 |
| D06 | `transfer 20 uL … whole plate` | 同上 |
| D07 | 模板 `mix_then_transfer` 原句 | **崩溃** `KeyError: 'change_tips'` |
| D08 | 模板 `wash_then_transfer` 原句 | **崩溃** 同上 |
| E01 | `…再重复 3 次`（重复同一孔 3 次） | ops 3 个是对的，但校验按"第一次吸完就空了"拒绝 |
| E05 | `先把 … 搬到 …，然后从 … 取 50 µL …` | **崩溃** 同上 |
| E06 | `…，然后混匀 …` | **崩溃** 同上 |
| F11 | `从 QC_MCA96 1000ul SBS 取 100 µL …` | 体积被耗材名污染成 1000 → 被 `over_capacity` 拒 |
| G01 | `从试剂槽 QC_300ml SBS 取 100 µL …` | 体积污染成 300000 → 拒 |
| I01 | `transfer 20 uL … whole plate` | 同 C10 |
| I02 | `Transfer 20 uL From the 96 well flat to …` | 英文带 `the` → ops=0 |
| I06 | `wash 3 times` | 英文洗针不支持 |
| J02 | `…A1:H12，8 通道` | 同 C10 |

### 5.3 过但意思错 9 条

| id | 原文摘要 | 实际产物的意思 |
|---|---|---|
| D09 | `目标板每孔 60 µL，梯度稀释 3 级…` | 60 µL 稀释液**完全没加**，IR 里连字段都没有 |
| E02 | `…再重复三次` | 只做 1 次（数字被丢） |
| E07 | `搬板 …，再从 … 取 20 µL …` | 只做了搬板，转移丢了 |
| G02 | `从 QC_MCA96 200ul SBS 取 100 µL …` | 变成 200 µL |
| H01 H02 H03 H06 H08 | `把 A、B 各取 5,10 µL 汇总到 … 的 A1 起` | 变成 A1、B1 两个孔，不是"汇总" |

### 5.4 静默改写 9 处

| id | 改写内容 |
|---|---|
| C04 C05 C06 C07 C08 | 孔位 `A1到H1/A1..H1/第1列/第1-8列/A1 和 B1` → `A1` |
| E02 | 操作数 3 → 1 |
| E04 | 体积 10 → 20 |
| E07 | 操作数 2 → 1 |
| G02 | 体积 100 → 200 |

### 5.5 崩溃 5 条

`D07 D08 E05 E06 F01`，两类：
- 多操作输入：`KeyError: 'change_tips'`（`tools\nl2gwl.py:36`）
- 空输入：`KeyError: 'volume_ul'`（同一行）
两处都在报告头打印，`one_shot.py` 走另一条打印路径所以不崩。

---

## 六、端到端抽查 10 条（NL → gwl → 三维 → 校验）

命令：`python tools\nl_acceptance.py --e2e`　产物：`out\acc\e2e\<id>\`

| id | 操作 | gwl 记录 | 帧/事件 | 臂 | 语法 | 与 CLI 产物 | 校验 | **意思对不对** |
|---|---|---|---|---|---|---|---|---|
| A01 | transfer | 4 | 186/4 | liha | PASS | 一致 | 通过 | ✅ 对：A1:H1 8 孔 ×100 µL |
| D04 | dilution_series | 6 | 298/6 | liha | PASS | 一致 | 通过 | ❌ 不对：3 级只做 2 次，且两次转移共用枪头不洗 |
| D05 | dispense_series | 5 | 260/5 | liha | PASS | 一致 | 通过 | ✅ 对：吸 80、排 40+40 |
| D08 | wash+transfer | 4 | 217/5 | liha | PASS | CLI 无产物 | 通过 | ✅ 对（wash 不进 gwl 已明示；CLI 崩了但 one_shot 好） |
| E01 | transfer×3 | 0 | —/— | — | FAIL | 不一致 | 不通过 | ❌ 不对：校验拦死，一条产物都没有 |
| E05 | move+transfer | 4 | 214/5 | liha | PASS | CLI 无产物 | 通过 | ✅ 对（搬板在动画事件里，转移在 gwl 里） |
| H02 | transfer×3（汇总） | 10 | 532/12 | liha | PASS | 一致 | 通过 | ❌ 不对：三个源进了 A1/B1/C1 三个孔，没汇总 |
| I01 | transfer（整板） | 0 | —/— | — | FAIL | 不一致 | 不通过 | ❌ 不对：整板被校验拦死 |
| J01 | transfer（96 通道） | 4 | 186/4 | liha | PASS | 一致 | 通过 | ❌ 不对：96 通道压成 1 条 8 通道记录（有「注意」提示，但产物表达不完整） |
| G01 | transfer（试剂槽） | 0 | —/— | — | FAIL | 不一致 | 不通过 | ❌ 不对：体积污染成 300000 µL |

**10 条里 4 条"意思对"**（A01、D05、D08、E05）。
注意 3 条（D04、H04 类、J01）都是"格式全对、语法 PASS、校验通过"，但语义是错的——
**这正是这个项目最危险的失败模式**：管线每一道闸门都亮绿灯，只有对照用户原话才能发现不对。
另外 `--e2e` 也暴露了一个操作性问题：**同一句话 `nl2gwl.py` 崩、`one_shot.py` 正常**，
实验员用哪个入口得到不同结论。

## 七、交叉核对（3 条）

真实仪器执行：**N/A** —— 本环境不启动 FluentControl、不写 `C:\ProgramData\Tecan`，
无法取得软件侧的审计日志。因此改用"厂商资产 + 项目自带校验器"做替代核对：

| id | `check_gwl_grammar.py` | `check_gwl_conformance.py` | 结论 |
|---|---|---|---|
| A01 | rc=0 PASS | rc=0 与厂商样本同方言 | 格式层站得住 |
| D05 | rc=0 PASS | rc=0 | 格式层站得住 |
| H02 | rc=0 PASS | rc=0 | **格式合法但语义错**（见 Top2），说明现有校验器不查"汇总是否成池" |

结论：**语法/方言这一层是可信的**（三个工具全绿，与 `tests/fixtures/vendor_refs/samples/` 同构）；
**语义这一层没有护栏**——现有 `validate` 只查体积/容量/孔位存在性，不查"意图是否被实现"。

## 八、语料与判分口径（可审计）

- 语料 `tests/nl_acceptance/corpus_core.jsonl`，**76 条**，一条一行 JSON，字段：
  `id / tier / layer / lang / text / expect / declared / assert / note`
  - `expect`：我事先写的"该通过 / 该拒绝"（不是看了结果才写）
  - `declared`：用户原话里的确定量（体积/孔位/通道/操作数/换不换头），用来抓静默改写
  - `assert`：通过时必须出现的语义断言（op 类型/孔位/体积/通道/循环数/gwl 记录数/tipmask/错误码/必须出现的提示）
- 覆盖：6 类操作全覆盖；中文口语 / 英文 / 中英混；`µL uL ul μL 微升 mL`；
  `A1 / 1 / A1:H1 / A1-H1 / A1到H1 / A1..H1 / 第1列 / 第1-8列 / A1 和 B1 / a1:h1 / A1:H12`；
  多句与指代；病态输入 12 条；术语歧义 6 条；**汇总/池化 8 条（重点打上一轮新加的 `offset_well` 分支）**。
- 一处**我判错、按实测改正**的：`A1-H1` 我原先按"不支持"写该拒，实测系统能正确解析成 `A1:H1`，
  已改判为该过（见 C03 的 note）。除此之外没有为迁就系统改过预期。
- 语料里没有任何一条依赖"看实现"——预期全部来自 `docs/09`、`docs/19` 的公开承诺
  或"实验员说了这句话就该得到什么"的常识。

## 九、已知局限（这份验收没覆盖到的）

1. **没有真机执行**：所有"对不对"都是产物层判断，没有软件侧审计回读。
2. **只测 `nl2gwl.py` 主入口**：`nl_template.py`、`one_shot.py`、`nl2anim.py` 只在端到端抽查与
   崩溃对照里用到，没有逐条打分。
3. **96 通道无真机语义**：GWL 表达不到 96 通道这件事本身是格式天花板，
   本轮只验证"有没有明示"，没有验证"真机上该怎么写"。
4. **没有做压力/并发**：单条串行跑，76 条约 1 分钟。
5. **液量模型**：只在"未声明初始液量"这一处踩到问题，`meta.initial_volume_ul` 的完整语义没系统测。
