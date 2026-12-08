# 发现两套 GWL 方言：厂商自己写的那份 `索引+孔名`

## 一、怎么发现的

找"比我们手写样本更有说服力的参照物"时，在审计目录里找到一份**真实生产工作单**：

```
C:\ProgramData\Tecan\VisionX\AuditTrail\Data\SOP03_WHT_2026-03-26_16-16-09-660.gwl
```

（已复制为测试夹具 `tests/fixtures/vendor_SOP03.gwl`，840 字节）

它的内容是：

```
A;8;;;A1;;20;;;;
D;10;;;A1;;20;;;;
W;
A;8;;;B1;;25;;;;
D;10;;;B1;;25;;;;
W;
...
F0396FD943C923F9...(384 位十六进制签名)
```

## 二、与我们写的差异（都在同一位置，字段数都是 11）

| 字段 | 厂商（机器生成） | 我们（`core/worklist.py`） |
|---|---|---|
| f1 耗材 | **索引** `8` / `9` / `10` | **名字** `QC_96 Well Flat` |
| f3 类型 | 空 | `96 Well Flat` |
| f4 孔位 | **孔名** `A1` | **孔序号** `1` |
| f7 液体类别 | 空 | `Water Free Single` |
| f9 tipmask | 空 | `255` |
| 丢枪头 | `W;` | `W1;` |
| 尾行 | **384 位签名** | 无 |

两套都"能被软件读"（我们的文件在早期 GUI 对照里 InfoPad 零错误），
但**机器自己写出来的形状是另一套**。这意味着：用名字引用耗材时，
软件要靠工作台上的名字去匹配；而用索引时靠位置编号。
之前 GUI 里出现过的 `'TOOLNAME:FCA, 1000ul' not found on the workspace`
正是"名字对不上"的典型症状 —— 索引方言从根上避免了这个问题。

## 三、这一轮落地的（都可复跑）

1. **`tools/check_gwl_conformance.py` 支持双方言**
   - 自动判定：f1 是数字且 f4 是孔名 → `index+wellname`；否则 `label+wellindex`
   - **按方言分组建基准**，只与同方言比（不再拿我们的方言去判厂商文件）
   - 修掉两条自己写错的规则：`W`（不只是 `W1`）格式上不带耗材名
   - 现在：**15/15 通过**，厂商文件单独作为 `index+wellname` 基准
2. **新回归 `tools/test_gwl_read.py`**：厂商文件必须读通
   - 25 条记录（24 动作 + 1 签名，签名被识别为 `__SIGNATURE__`）
   - `to_protocol` → 24 步、aspirate/dispense 各 8
   - 首条 `labware='8' wells='A1' vol=20.0`；体积集合 `{10,15,20,25}`；孔名集合 `{A1,B1,C1,D1}`
   - 已并入 `run_all.py`（**15/15**）
3. 验收清单的项也改了：不再写死 "14/14"，改成"有比率行且无 FAIL"

## 四、索引方言现在可以**写**了（第十七轮）

`tools/gwl_dialect.py` 把我们的 gwl 转成厂商形状：

```powershell
python tools\gwl_dialect.py out\nl_demo.gwl \
       --rack-map "QC_96 Well Flat=8,QC_96 Well Flat_2=10" -o out\nl_vendor_dialect.gwl
```

输出：

```
A;8;;;A1;;100;;;;
D;10;;;A1;;100;;;;
W;
```

**机架索引必须由人给**（`--rack-map`），原因见下：厂商那份用的 8/9/10 是**运行当时的台面绝对编号**，
而那次运行的台面状态已经不在了 —— 现在的 `Siat_Test_wht` 只剩 58 个组件 / 4 个耗材，
与 2026-03-26 当成 8/9/10 三件载架的状态不是同一份。**推不出来就不猜**，改成显式映射参数。

回归 `tools/test_gwl_dialect.py`（已并入 `run_all`）：转换后

```
ours   pattern: {'A': [0, 1, 4, 6], 'D': [0, 1, 4, 6], 'W': []}
vendor pattern: {'A': [0, 1, 4, 6], 'D': [0, 1, 4, 6], 'W': []}
round-trip: 17 条记录，aspirate 8/8，dispense 8/8
```

**"哪些字段非空"的集合与厂商文件完全一致**（`{0 记录类型, 1 索引, 4 孔名, 6 体积}`），
且转回去能被解析、动作数量不变。

## 四点五、机架编号的候选表（第四十六轮）

厂商的索引是**运行时枚举**出来的：工作台目录里只有 `Components / Connectors / Sites / Workspaces`，
**没有 Rack 定义文件**。所以文件层推不出唯一答案。

`tools/rack_map.py` 把两种最常见的枚举方式都列出来，供人对照软件界面挑：

```powershell
python tools\rack_map.py --top 12
python tools\rack_map.py --write out/rack_map.json     # 两种方案都写出来
```

```
序    X序   名字                                    x(mm) 类型
1    4    QC_MCA96 1000ul SBS                   395.4 Labware.MCA96 DiTi
2    3    QC_300ml SBS                          395.4 Labware.Trough
4    1    QC_96 Well Flat                       395.4 Labware.Microplate
5    8    QC_MCA96 1000ul SBS_2                 545.4 Labware.MCA96 DiTi
……
```

两列（文档顺序 / 按 X 排序）都是**候选，不是真值**。校准只有两条可信路径：
在 Worktable 面板里点一个耗材看 InfoPad 的编号，或导出一份软件自己生成的 `.gwl` 对比。

拿到真值后用：

```powershell
python tools\gwl_dialect.py out\x.gwl --rack-map "QC_96 Well Flat=8,QC_96 Well Flat_2=10" -o out\x_index.gwl
```

## 五、还没做的（诚实）
- 尾行那个 384 位签名：我们**不生成**。它是审计/防篡改用的，加载普通 worklist 应该不需要
  （早期 GUI 对照里我们的文件没有签名也没报错），但没有进一步验证。
- 两套方言哪一套在 GUI 里更稳，仍需要一次真实加载（`docs/17_acceptance.md` 第 3 项）。
- 机架索引的自动推导：需要"运行当时的台面状态"，我们只有当前状态；如果软件里有底台快照
  （`Workspaces\` 的历史版本）或审计目录里的其他记录，可以再试。

## 五、复现

```powershell
cd D:\RE\fluentai-ot
python tools\check_gwl_conformance.py     # 15/15，含方言判定
python tools/test_gwl_read.py             # 厂商样例读取 PASS
python tools\run_all.py                   # 15/15
```
