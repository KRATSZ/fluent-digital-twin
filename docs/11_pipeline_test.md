# 端到端回归（`tools/test_pipeline.py`）+ 真台面协议

## 一、这一轮解决的两件事

1. **示例协议换成真台面名**：新增 `protocols/deck_dilution_3step.json`，用具名实例
   （`QC_96 Well Flat` / `QC_96 Well Flat_2` / `QC_MCA96 1000ul SBS` / `QC_FCA Thru Deck Waste Chute`）
   → 绑定从 fuzzy 变成 **4/4 exact**。
2. **端到端回归**：以前只测到 `.gwl` 就停了，现在一直测到轨迹帧。

## 二、回归结果（5/5）

| 用例 | 结果 | 细节 |
|---|---|---|
| NL 转移 | PASS | steps=4 frames=272 events=16 液面 5.4 mm |
| NL 梯度稀释 | PASS | steps=6 frames=544 events=32 液面 7.9 mm |
| NL 分装 | PASS | steps=5 frames=408 events=24 液面 88.6 mm |
| IR 真台面协议 | PASS | 绑定 4/4 exact、events=8、frames=136、越界 0、液面 **5.4 → 3.6 → 1.8 → 7.2** |
| NL 负例（缺目标） | PASS | 拒绝并说明"转移需要同时认出源和目标" |

验收口径写死在脚本里（不是"看着对"）：
解析出预期操作 → 展开成功 → `validate` 无 error → `.gwl` 记录数与孔数一致 →
轨迹帧数 > 0 且**没有一帧越出台面包络** → 液面**至少出现两个不同值**。

## 三、回归抓出来的真 bug

`core/stage.py::Liquid._base()` 的键优先级写反了：先查整件体积、后查逐孔，
于是**打进去的量永远读不到**（分装后目标孔仍显示 0 mm）。

```
修前: dispense 100 µL 到 空孔 → liquid_mm = 0.0
修后: dispense 100 µL 到 空孔 → liquid_mm = 3.6   （100µL / 27.8mm²）
```

修好后同一份协议能读出完整链条：源 250µL → 吸 100 → 5.4mm；目标 0 → +100 → 3.6mm；
再吸 50 → 1.8mm；最后打回源 → 7.2mm。**每一步都对得上**。

## 四、顺便查清的一件事：孔板的孔位不在 `.xcmp` 里

想给"型号靠猜"做个了断，去 `.xcmp` 找孔网格，结果：

```
Components\e6d083ca-….xcmp（96 Well Flat）
  ArrangementTemplate: SitesIn X/Y/Z = 1/1/1, spacing = 0/0/0, siteTpl = fa9b71ea
运行期该实例只有一个 site 子节点：
  site  Microplate96_Well_96Micropla…  size=[5.0, 85.0, 5.0]
```

即：**组件层只有一个"整板孔位站点"**，8×12/9mm 这种网格不在 xcmp 里。
所以型号/孔距目前仍来自 `core/labware.py` 的常量表（`96 Well Flat` = 8×12, pitch 9.0）。
要拿到厂商标称值，下一步得去找 `SystemSpecific\LiquidClasses`、`ServiceSW\Configuration\Templates_v0`
或程序集里的 labware 定义，而不是继续在 `.xcmp` 里挖。

## 五、复现

```powershell
cd D:\RE\fluentai-ot
python tools\test_pipeline.py                     # 5/5
python tools\test_nl.py                           # 8/8（只测到 .gwl）
python servers\fluent-mcp\core\stage.py protocols\deck_dilution_3step.json out\wt_full.json out\timeline_deck.json
```
