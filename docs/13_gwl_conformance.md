# GWL 格式一致性：拿"软件接受过的样本"当基准逐字段比

## 一、为什么要做

软件那边我们手上唯一的硬证据是：**坏文件报 `VX_WKLST_002_009`，我们的不报**
（`probe/FINDINGS_gwl_import_VERIFIED.md`）。但那批文件是早期手写的样本。
后来生成器换过（逐孔记录、tipmask、初始液量…），**没人保证新输出和"被接受过的那份"在同一条线上**。

所以做一次静态对齐：把 `out/` 里 5 个**早期经 GUI 验证过**的 GWL 当基准，
把新生成的文件逐字段比。

## 二、检查器报出的真缺口

第一次跑就抓到一条：

```
A 第 7 字段（基准恒非空，通常是液体类别）我们为空
```

基准里每条 `A/D` 记录都长这样（液体类别 = `Water Free Single`）：

```
A;Src[001];;96 Deep Well 2ml;1;;100;Water Free Single;;255;
```

而我们 NL 生成的是：

```
A;QC_96 Well Flat;;96 Well Flat;1;;100;;;255;
```

字段数一样（11），但**液体类别空了**。修法：`core/worklist.py` 加 `DEFAULT_LIQUID_CLASS = "Water Free Single"`，
`write_file()` 默认带上（仍可被单步的 `liquid_class` 覆盖）。

修后我们的输出与基准**逐字段一致**：

```
A;QC_96 Well Flat;;96 Well Flat;1;;100;Water Free Single;;255;
```

## 三、检查器做什么（`tools/check_gwl_conformance.py`）

| 判据 | 说明 |
|---|---|
| 记录类型 | 只能出现基准里有的（`C` / `A` / `D` / `W1`） |
| 字段数 | 每种记录必须与基准一致（`A/D` = 11、`C/W1` = 2） |
| "恒非空"字段 | 基准里每条都非空的字段，我们也必须非空（液体类别就是这么被抓到的） |
| 孔位 | 可以是孔序号（数字）**或**孔名（`A1`）——软件有 `uses Well Index Numbers` 开关，两种都合法 |
| 体积 | 必须是数字 |
| tipmask | 整数且 0…255 |

>`W1`（丢枪头/清洗）格式上不带耗材名，`C`（注释）只有文本 —— 这两条是检查器自己第一版写错的规则，
> 已经被基准纠正。

## 四、结果

```
基准文件 5 个：roundtrip / gui_test / 4-step_serial_dilution / serial_dilution_4_levels / mcp_demo
基准记录类型：{'C': ([2], 5), 'A': ([11], 72), 'D': ([11], 72), 'W1': ([2], 6)}

14/14 通过     （out/*.gwl 与 out/nl/*.gwl 全部）
```

这条检查已经并进 `tools/test_pipeline.py`：以后任何改动只要把液体类别弄丢，回归会立刻红。

## 五、还没做到的

- 这份对齐只能证明"**结构上**与被接受过的样本一致"，不能替代"真的拖进软件跑一次"。
  真跑需要 GUI（`Load Worklist` → 取消 `Ignore GWL until Run` → 看 InfoPad 是否零错误），
  这一步得在你的机器上做，或者你允许我起 FluentControl 仿真跑一遍。
- 液体类别的取值没有全量校验：基准只有 `Water Free Single` 一种，其它合法值（`Water`, `DMSO`…）
  在 `.xlqc`（59 个文件）里，但还没和 GWL 的写法则对齐。

## 六、复现

```powershell
cd D:\RE\fluentai-ot
python tools\check_gwl_conformance.py     # 14/14
python tools\test_pipeline.py             # 5/5（已含这项检查）
```
