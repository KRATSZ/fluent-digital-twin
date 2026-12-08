# 在 FluentControl 里建一次 Worklist 模板方法

**目的**：`.gwl` 文件不能单独执行。你要在软件里**手工建一次**带 `Load Worklist` +
`Execute Worklist` 的脚本，之后每次只需替换 `.gwl` 文件内容。

> 本文所有界面细节、默认值、错误原文都来自实际 GUI 操作（Round 6-8 实测），
> 不是从手册推断的。

---

## 0. 为什么必须先建模板

FluentControl 的执行模型是：

```
脚本（XML，含台面定义 + 命令序列）
  └─ Load Worklist 命令   → 指向一个 .gwl 文件
  └─ Execute Worklist 命令 → 执行已加载的工作列表
```

`.gwl` 只描述「吸哪里、排哪里、多少体积」。它**不包含**：
- 台面上放了什么耗材
- 用哪个移液设备
- 用哪种枪头（DiTi）
- 液体类别

这些都在**脚本**里。所以脚本必须存在一次，`.gwl` 才能挂上去。

---

## 1. 一次性搭建（约 5 分钟）

### 1.1 新建脚本

```
File → New → Script
```

得到一个空的 `NewScript-N`，编辑区显示「Drop items here to start editing」。

### 1.2 放入 Load Worklist

Controlbar 里：

```
Category: Commands
Group:    Worklist
```

把 **`Load Worklist`** 拖进编辑区。

### 1.3 放入 Execute Worklist

同样从 Worklist 组把 **`Execute Worklist`** 拖到 `Load Worklist` **下面**。

> ⚠️ **两条命令缺一不可。** 只有 Load 会报：
> `001: 'Load Worklist' command without a following 'Execute Worklist'.`

### 1.4 配置 Load Worklist

面板上的控件（实测默认值）：

| 控件 | 设成什么 |
|---|---|
| Used pipetting device | 你的 FCA 设备（如 `FCA 1`） |
| Worklist Path and File Name | 指向 `.gwl`。<br>**建议放在 `C:\ProgramData\Tecan\VisionX\Worklists\`**（软件的默认目录，Browse 会直接打开这里） |
| Ignore GWL file content until Run | 调试期建议**取消勾选**，让它在编辑期就校验 |
| Tip Selection | 选要用的通道（8 通道就全选） |
| Liquid Class | 如 `Water Free Single` |
| **GWL file uses Well Index Numbers** | **默认勾选**。保持勾选 → 你的 `.gwl` 用数字序号 1..N；<br>取消 → 用孔名 `A1` |
| Skip Wash / Disposable Tip replacement before worklist | 一般不勾 |
| If Labware not found on Worktable | `Skip entries without warning`（调试期可以改成报错以便发现漏配） |

### 1.5 配置 Additional commands（最容易漏）

面板中间有三行，**每一行都要配**，否则会报错：

| 行 | 必须配什么 | 不配报什么 |
|---|---|---|
| `Empty Tips` | 空枪头放回位置 | — |
| `Get Tips` | **DiTi Types** + Airgap | `001: Get DiTis: No DiTi type in 'Get DiTis' was selected.` |
| `Drop DiTis` | **labware 名称** | `001: Drop DiTis: Name of labware cannot be empty.` |

点行首的 `▶` 展开配置。

#### DiTi Types 选什么

下拉框里的名字**大小写和空格都敏感**，完整清单见
[`probe/DITI_types_official.md`](../probe/DITI_types_official.md)。

常用：

```
FCA, 1000ul
FCA, 200ul
FCA, 200ul Filtered
FCA, 50ul
FCA, 5000ul SBS
```

> ⚠️ `FCA 1000µl`（空格 + µ）和 `FCA, 1000ul`（逗号 + u）**是两个不同条目**，别选错。

**选完还要保证工作台上真的摆了对应的枪头盒**，否则报：

```
001: Get DiTis: 'TOOLNAME:FCA, 10ul SBS' not found on the workspace.
```

### 1.6 摆台面

在 Worktable 面板里放入：
- 枪头盒（类型必须和 1.5 选的 DiTi 匹配）
- 源板 / 目标板
- 废液位置（如果用了 `Drop DiTis`）

**labware 的 label 必须和你生成 `.gwl` 时用的 label 一致**——这是两者之间唯一的连接键。

### 1.7 保存并试跑

```
Save → Prepare Method → 切 simulation → Run
```

InfoPad 无红色错误即通过。

---

## 2. 之后每次只做这些

模板建好后，每次新协议只需：

1. 用工具生成新的 `.gwl`（`fluent_emit_gwl`）
2. **保证里面的 labware label 和模板脚本里的对得上**
3. 覆盖到 `C:\ProgramData\Tecan\VisionX\Worklists\<同名>.gwl`
4. 打开模板脚本 → `Prepare Method` → `Run`

**不用再动脚本。** 除非：
- 换了板型/枪头类型
- 加了新的台面位置
- 体积单位变了

---

## 3. `.gwl` 里哪些字段必须和模板对齐

| GWL 字段 | 对应模板里的什么 | 对不上会怎样 |
|---|---|---|
| `RackLabel` | 台面 labware 的 label | `If Labware not found` 那条设置决定是跳过还是报错 |
| `RackType` | labware 类型名 | 同上 |
| `Position` | 孔位（数字或孔名，看那个勾选框） | 孔位越界会报错 |
| `Volume` | —（GWL 自带） | 超孔容/超枪头量程会报错 |
| `LiquidClass` | 留空则用命令里的设置 | 名字不存在会报错 |
| `TipMask` | 留空则用 Tip Selection 的设置 | — |

---

## 4. 排错对照表（错误原文 → 原因）

以下都是实测抓到的 InfoPad 原文：

| InfoPad 错误 | 原因 | 修法 |
|---|---|---|
| `'Load Worklist' command without a following 'Execute Worklist'.` | 只放了 Load | 加 `Execute Worklist` |
| `No GWL file selected. Please select a GWL file.` | 路径为空 | 用 Browse 选文件 |
| `'Worklist Path and File Name': Please enter a valid path.` | 路径无效 | 同上 |
| `Get DiTis: No DiTi type in 'Get DiTis' was selected.` | DiTi Types 没选 | 展开 Get Tips 选类型 |
| `Get DiTis: 'TOOLNAME:XXX' not found on the workspace.` | 工作台上没有对应枪头盒 | 摆上匹配的枪头盒 |
| `Drop DiTis: Name of labware cannot be empty.` | Drop DiTis 没配 labware | 展开 Drop DiTis 选位置 |

**注意：以上没有一条是「GWL 格式错误」。** 格式问题在 Run 阶段才会暴露。

---

## 5. 一个坑：路径字段不好输入

`Worklist Path and File Name` 实际是个 **RichTextBox**，而且带自动补全弹窗，
键盘输入容易被吃掉（会出现旁边下拉框的值，比如 `FCA 1`）。

**可靠做法**：点 `Browse...` 按钮，在标准 Windows 文件对话框里选/输路径。

---

## 6. 还没验证的部分

**格式已验证**：对照实验证明 FluentControl 能解析我们生成的 `.gwl`。

已确认：
- ✅ 两条命令能插入
- ✅ 路径能填进去，命令标题显示文件名
- ✅ **`.gwl` 能被解析**（坏文件报 `VX_WKLST_002_009 Parsing failed in line N: ...`，
  我们的格式无解析错误）
- ✅ 数字孔位 vs 孔名由 `GWL file uses Well Index Numbers` 控制，解析时强制

未确认：
- ❌ 完整跑完一次移液（差 `Drop DiTis` 的 `Drop location` 必填字段）

**解析只在 Run 时发生**，EDIT 模式的上下文检查不读文件内容。

**一个坑**：Run 菜单里的 `Auto Context Check` 可能被误关，此时所有校验都不跑，
「零错误」是假的。每次 Run 前确认它勾着。

第一次用务必先在仿真模式下跑一遍，并盯着 InfoPad。

