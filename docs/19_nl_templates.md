# 自然语言模板库（`templates/nl_library.json` + `tools/nl_template.py`）

目标：让"自然语言 → 执行过程"**真的能用**——不是每次都要憋一句完整长句，
而是挑一个模板、填几个参数，得到一句可读的中文，再走同一条链。

```
模板（带占位符的中文） → 渲染成完整句子 → core/nl.py → core/expand.py → .gwl / 轨迹
```

## 一、现有 7 条模板（全部通过 lint）

| id | 名称 | 模板 | 默认产出 |
|---|---|---|---|
| `transfer` | 单次转移 | `从 {src} 取 {vol} µL 到 {dst} 的 {wells}，{channels} 通道，每次换枪头` | 4 步 |
| `serial_dilution` | 梯度稀释 | `源板每孔 {init} µL，梯度稀释 {levels} 级，每次 {vol} µL：{chain}` | 6 步 |
| `dispense_series` | 分装 | `源板每孔 {init} µL，分装 {vol} µL 从 {src} -> {targets} 的 {wells}` | 5 步 |
| `mix_then_transfer` | 混匀后转移 | `…混匀 {src} 的 {wells} {cycles} 次…然后从 {src} 取 …` | 5 步 |
| `wash_then_transfer` | 洗针后转移 | `洗针 {cycles} 次，然后从 {src} 取 …` | 5 步 |
| `move_plate` | 搬板 | `把 {src} 搬到 {dst}` | 1 步 |
| `whole_plate_transfer` | 整板转移 | `…{wells}=A1:H12…` | 4 步 |

默认参数指向 `out/wt_full.json` 里**真实存在**的实例（`QC_96 Well Flat`、`QC_96 Well Flat_2`…），
所以开箱就能编译，不需要先动手改参数。

## 二、怎么用

```powershell
cd D:\RE\fluentai-ot

python tools\nl_template.py list                       # 看有哪些
python tools\nl_template.py show serial_dilution       # 看一条的模板/渲染/参数
python tools\nl_template.py run serial_dilution --set levels=4 --set vol=50 --out out\tpl_serial.gwl
python tools\nl_template.py lint                       # 7 条全过才算健康
python tools\demo_templates.py                         # 三条示例串起来看
```

`run` 的实际输出：

```
模板 : serial_dilution
句子 : 源板每孔 300 µL，梯度稀释 4 级，每次 50 µL：QC_96 Well Flat -> QC_96 Well Flat_2 -> QC_Test Plate 450G
操作 : ['dilution_series']
步骤 : 6
gwl  : out\tpl_serial.gwl
```

## 三、lint 判据（为什么可信）

每条模板都要：**渲染成功 → 解析出预期操作 → 展开成功 → `validate` 无 error**。
只要有一条编译不过，`lint` 非 0 退出 —— 已并入 `run_all.py`：

```
template               verdict ops                        detail
transfer               PASS   transfer                   4 步
serial_dilution        PASS   dilution_series            6 步
dispense_series        PASS   dispense_series            5 步
mix_then_transfer      PASS   mix,transfer               5 步
wash_then_transfer     PASS   wash,transfer              5 步
move_plate             PASS   move                       1 步
whole_plate_transfer   PASS   transfer                   4 步
7/7 模板可编译
```

## 四、已知限制

1. **整板 + 8 通道**：`A1:H12` 会展开成 96 个逐孔记录，但物理上 8 通道应该分 12 列执行。
   这是"展开策略"问题（`docs/09` §五），不是模板问题。
2. **模板里的名字必须是台面上真实存在的实例**（`out/wt_*.json` 的 `LabwareName`）。
   换工作区时要改参数或用 `--deck` 指另一棵树。
3. 混匀/洗针/搬板**进不了 `.gwl`**（Script 级动作），只进动画——这一点在 `docs/18` 里已说明。

## 五、扩展方式

往 `templates/nl_library.json` 里加一条 `{id, name, text, params, expect, 说明}` 即可；
`lint` 会自动把它纳入回归。`expect` 用来断言"至少解析出这个操作"。
