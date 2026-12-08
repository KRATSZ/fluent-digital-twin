# 一站式入口 `tools/one_shot.py`（第三十五轮）

## 问题

之前用户要拿到完整结果得记住跑几步：

```powershell
python tools\nl2gwl.py "…" --out out\x.gwl        # 要 gwl 就跑这个
python tools\nl2anim.py "…"                        # 要动画就跑这个
python tools\gwl_dialect.py out\x.gwl --rack-map … # 要索引方言再跑一步
```

三件事分开是合理的（脚本各司其职），但对"我就想试试这句话"的人是负担。

## 现在一条命令

```powershell
python tools\one_shot.py "源板每孔 300 µL，从 QC_96 Well Flat 取 100 µL 到 QC_96 Well Flat_2 的 A1:H1，8 通道，每次换枪头" --rack-map "QC_96 Well Flat=8,QC_96 Well Flat_2=10" --tag demo
```

输出：

```
输入 : 源板每孔 300 µL，从 QC_96 Well Flat 取 100 µL 到 QC_96 Well Flat_2 的 A1:H1，8 通道，每次换枪头
操作 : ['transfer']
校验 : 通过（4 步，0 错误 / 1 警告）
gwl  : demo.gwl（1 条动作记录 {'C': 1, 'A': 1, 'D': 1, 'W': 1}）
gwl(索引): demo_index.gwl（3 行）
动画 : 68 帧 / 4 事件 / 搬板 0 件，臂=liha
场景 : scene_demo.json
--------------------------------------------------------------------------------------------
下一步：python tools\serve_web.py 然后打开
   http://127.0.0.1:8791/web/viewer.html?scene=../out/scene_demo.json&timeline=../out/timeline_demo.json
```

产物（`out/` 下，全部以 `--tag` 为前缀）：

| 文件 | 内容 |
|---|---|
| `ir_<tag>.json` | 协议 IR + 解析报告（可改完再喂 `protocol2anim.py`） |
| `<tag>.gwl` | 名字+孔序号方言 |
| `<tag>_index.gwl` | 索引+孔名方言（给了 `--rack-map` 才有） |
| `timeline_<tag>.json` | 时间轴（帧/事件/搬板） |
| `scene_<tag>.json` | 3D 场景（台面 + 三臂） |

## 自验收 + 产物清单（第一百零二轮）

`one_shot` 跑完会自己验收并列出产物，不用再去猜哪个文件是新的：

```
一致性: 通过
动画 : 186 帧 / 4 事件 / 搬板 0 件，臂=liha
场景 : scene_accept.json
视角 : 已套用脚本里的工作台相机（vPos/vLook/vUp）
语法 : 语法: PASS（空行 / 序列终止 / mask 一致 / D 前置 A / 体积 > 0 / S 位置）
产物 : 5 个文件，共 1.4 MB
        accept.gwl                    0.2 KB
        accept.xscr                  10.4 KB
        timeline_accept.json         26.4 KB
        scene_accept.json          1344.6 KB
        ir_accept.json                3.2 KB
```

**故障注入验证**：把 `.gwl` 里的 `W` 终止行删掉，语法行立刻变
`FAIL  第 3 行 [unterminated] 文件结束时仍有未终止的 A/D 序列`。

## 理解结果表：一眼看出哪里是默认值（第六十九轮）

```
理解 : 源=QC_96 Well Flat  目标=QC_96 Well Flat_2
       体积=—（缺！）  孔位=A1  ←默认  通道=8  ←默认  换枪头=是  ←默认
```

- 标 `←默认` 的，是"你没说、我按默认做的"
- `—（缺！）` 是"必须有但你没有"，校验会直接拦住
- 布尔显示成 `是/否`，不暴露内部 `True/False`

三种说法实测：

| 输入 | 理解结果 |
|---|---|
| `从 X 取 100 µL 到 Y` | 体积=100 孔位=A1←默认 通道=8←默认 |
| `把样品从 X 转移到 Y` | **体积=—（缺！）** -> 校验不通过并停下 |
| `…的 A1:H1，单通道，不换枪头` | 孔位=A1:H1 通道=1 换枪头=否（都不是默认） |

## 默认假设会**打印出来**

没写孔位、没写通道数时，仍然给出可执行结果，但把假设写在输出里：

```
输入 : 源板每孔 300 µL，从 QC_96 Well Flat 取 50 µL 到 QC_96 Well Flat_2
提示 : 未指定通道数，按 8 通道处理
提示 : 未指定孔位，按 A1 处理
```

以前这两个默认是完全静默的 —— 用户拿到工作单却不知道是按 8 通道、按 A1 生成的。

## `ir_<tag>.json` 的两种形状（第五十六轮修）

`one_shot` 写的是 `{protocol: …, report: …}`（带解析报告，便于排查），
而 `protocol2anim.py` 原本只吃**裸协议**。结果：拿 `ir_*.json` 去跑动画会得到
**0 步 / 0 帧，且不报错** —— 又一个"看着正常但没干活"。

现在 `protocol2anim` 两种形状都吃，并且在**步骤为 0 时直接报错**：

```
这个 IR 里没有步骤（out/ir_xxx.json）—— 检查是不是写错了文件
```

`test_one_shot` 也加了这条互操作断言（`ir → protocol2anim 复用: steps=4 OK`）。

## 两条"不硬来"的规则

1. **校验不过就停**：打印错误清单并返回 1，不产出半成品
   ```
   校验 : 不通过（4 步，3 错误 / 2 警告）
      ✗ over_capacity 步骤 1 体积 500.0 µl 超过 96 Well Flat 单孔建议上限 300.0 µl
   ```
2. **没有 pipetting 记录就不出 `.gwl`**：混匀/洗针/搬板是 Script 级动作，
   以前会写出一个只有注释行的废文件，现在改为
   ```
   gwl  : 未生成 —— 本协议没有 pipetting 记录（只有 Script 级动作），动画照常
   ```

## 回归

`tools/test_one_shot.py` 检查**五个产物都存在**、时间轴有帧且有 `moves` 键、
索引方言首行是 `A;8;;;A1;;100;;;;` 的形状。已并入 `run_all`：

```
一站式入口（一句话出全套产物）   OK   1.7s
总计 23/23 通过
```

## 现在五个入口的分工

| 入口 | 给谁 |
|---|---|
| `one_shot.py "…"` | **想立刻看到全部结果** |
| `nl_template.py run <id>` | 常见实验，填参数 |
| `nl2gwl.py` / `nl2anim.py` | 只要其中一件，便于调试 |
| `protocol2anim.py <ir.json>` / `core.pipeline.run` | 程序调用（MCP / HTTP） |


## 已有工作单直接出动画：`gwl2anim`（第一百零三轮）

`nl2anim` 走的是"自然语言 → IR → 动画"。如果手上**已经有一个 `.gwl`**（包括厂商产的文件），
用 `gwl2anim`：

```powershell
python tools\gwl2anim.py tests\fixtures\refs\vendor_SOP03_loaded.gwl --tag vprod ^
    --map "8=QC_96 Well Flat,10=QC_96 Well Flat_2,9=QC_96 Well Flat"
```

输出：

```
gwl  : vendor_SOP03_loaded.gwl（25 条记录）
耗材 : ['8', '10', '9']            ← 索引方言里的编号
映射 : {'8': 'QC_96 Well Flat', '10': 'QC_96 Well Flat_2', '9': 'QC_96 Well Flat'}
步骤 : 24
动画 : 868 帧 / 16 事件
场景 : scene_vprod.json
```

难点是**索引方言写的是编号**，必须映射到台面耗材名。三种给法：

| 方式 | 说明 |
|---|---|
| `--map 8=名字,10=名字` | 直接给 |
| `--rack-map out/rack_map.json` | 用 `rack_map.py` 的候选表 |
| `--auto-slot` | 编号恰好等于槽位号时自动对 |

编号没映射到台面名字时**明确报错并列出可用耗材**，不会静默产出一个空动画。


## 从 `.xscr` 脚本出动画：`xscr2anim`（第一百零四轮）

软件里的方法就是脚本。`xscr2anim` 认两种写法：

| 写法 | 处理 |
|---|---|
| **加载工作单**（只有一条 `LoadWorklist`） | 顺着引用的 `.gwl` 走 `gwl2anim` |
| **直接设备命令**（`Mca384GetTips/Aspirate/Dispense/DropTips`） | 按顺序读 `LabwareName`/`Volume` 拼成 IR 再动画 |

```powershell
python tools\xscr2anim.py script.xscr --list                 # 只看语句
python tools\xscr2anim.py script.xscr --tag demo --map "plateA=QC_96 Well Flat_2"
```

实测厂商脚本（`vendor_script_devices.xscr`，206 KB / 24 条语句）里的**设备命令序列**被读成：

```
 1 get_tips   TipsA_Bacteria
 2 aspirate   OPCUs[001]   50
 3 dispense   plateA       50
 4 drop_tips  TipsA_bacteria
 5 get_tips   TipsA_Medium
 6 aspirate   Medium_A     54
 7 dispense   plateA       54
 8 drop_tips  TipsA_Medium
```

给上映射后跑通：**8 步 -> 402 帧 / 8 事件**。

台面上没有的耗材会**跳过并列出可用名字**，不静默产出错动画。

**已知近似**：设备语句里**没有显式孔位**字段 —— 实测 71 个脚本的 38 条 `Mca384Aspirate`
全是 `PositionFirstTip=(0,0)`，块内也没有井位数组（只有 `Compartment`/`OffsetX/Y`/适配器信息）。
所以这条路线的动画**按 A1 画**，工具会明确打印：

```
孔位 : 脚本语句不含显式孔位，动画按 A1 处理（已知近似）
```

工作单（`.gwl`）路线不受影响 —— 那里每条记录都带孔名/孔号。
