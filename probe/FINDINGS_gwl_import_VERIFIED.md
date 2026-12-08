# GWL 导入验证 — 最终结论（Round 18）

**结论：FluentControl 成功解析了我们生成的 `.gwl`。**
**剩余的唯一错误是 `Drop DiTis` 命令的配置问题，与文件格式无关。**

---

## 一、决定性对照实验

同一个文件名、同一个命令、同一个路径，**只有文件内容不同**：

| 文件内容 | 软件的反应 |
|---|---|
| 故意写坏<br>（`NOTANUMBER`、非法类型名、乱写记录类型） | ❌ `VX_WKLST_002_009`<br>`Parsing failed in line 2: Invalid syntax for 'A' GWL statement: Invalid well position 'A1'.` |
| **我们生成的格式**<br>（数字孔位、正常字段） | ✅ **没有解析错误**<br>推进到下一步才报 `Drop DiTis: Name of labware cannot be empty.` |

**文件名一样（`bad_test.gwl`），路径一样，命令一样。**
差别只有内容 —— 所以解析器确实读了文件，而我们的格式通过了。

---

## 二、解析错误的完整格式（实测）

```
ID: VX_WKLST_002_009
Parsing failed in line 2: Invalid syntax for 'A' GWL statement:
Invalid well position 'A1'.
[GWL file: 'C:\ProgramData\Tecan\VisionX\Worklists\bad_test.gwl'].
```

关键信息：
- **行号**（`line 2`）
- **语句类型**（`'A' GWL statement`）
- **具体问题**（`Invalid well position 'A1'`）
- **文件路径**

说明解析器是逐行严格校验的，不是模糊匹配。

### 这条错误还验证了一个格式细节

坏文件的那一行是：

```
A;Src;;96 Deep Well 2ml;A1;;NOTANUMBER;Water Free Single;;255;
```

报的是 `Invalid well position 'A1'` —— **因为 `GWL file uses Well Index Numbers` 是勾选的**，
此时 Position 字段必须是数字，`A1` 非法。

这**直接印证了第 7 轮的发现**：那个勾选框控制孔位是数字还是孔名，
而且这个约束在解析时强制执行。

---

## 三、一个重要教训：差点报出假结论

Round 17 我取消勾选 `Ignore GWL file content until Run` 后看到「零错误」，
差点写成「格式已验证」。

**实际上是 `Auto Context Check` 被我之前的菜单操作误关了。** 证据是 Run 时弹出的：

```
ID: VX_MTHED_Wpf_Script_DisabledAutoContextCheck
Context Errors will not be displayed because the context check feature is disabled.
This could lead to runtime errors. Do you want to execute the run anyway?
```

**上下文检查整个是关的，所以「零错误」毫无意义。**

Round 18 用坏文件做对照才发现这一点 —— 坏文件也是「零错误」。

### 教训

> 「没有报错」不等于「检查通过」。**必须先证明检查在运行。**

这正是为什么对照实验是必要的：它同时验证了「检查在跑」和「我们的东西没问题」。

---

## 四、校验时机

| 时机 | 是否解析 GWL |
|---|---|
| EDIT 模式下的上下文检查 | ❌ **不解析**（即使取消 Ignore 勾选） |
| **Run 时的 `Load Worklist` 命令** | ✅ **解析**，错误精确到行 |

所以文档里「导入需要 Load Worklist + Execute Worklist」这条是准确的 ——
**文件内容只有在 Run 到那条命令时才被读取。**

---

## 五、剩余的那一条错误

```
ID: Wpf_Format_NotEmpty_LabwareName
Drop DiTis: Name of labware cannot be empty.
```

这是 `Load Worklist` 命令的 **Additional commands → Drop DiTis** 区域的
`Drop location` 字段为空。**是命令配置问题，不是文件问题。**

配置方法：展开 `Drop DiTis`，在 `Drop location` 里填工作台上真实存在的
labware 名（如 `Wash Station Waste_1`）。

> 试过用 SendKeys 输入，但带空格的名称被逐段提交成了 `Wash` / `WashStation` /
> `WashStationWaste_` 三条无效值。**下次应用坐标点击下拉项，或从 Worktable
> 面板拖拽填充，不要用键盘打字。**

---

## 六、最终状态

| 项 | 结论 |
|---|---|
| 两条命令能在脚本里插入 | ✅ |
| 路径能填、能切文件 | ✅ |
| **`.gwl` 能被解析** | ✅ **本项目核心格式假设已证实** |
| 解析错误能精确定位 | ✅ 行号 + 语句 + 字段 |
| 数字孔位 vs 孔名由勾选框控制 | ✅ 被软件的错误信息验证 |
| 完整跑完一次移液 | ❌ 差一步：配 `Drop location` |
| 真实仪器执行 | ❌ 无仪器，只能仿真 |

**还没做到的**：让 Run 真正走完。卡在一个必填字段上，不是格式问题。

---

## 七、复现步骤

1. 底台选 `20260129_GUVwxl-Copy 1`（有 `FCA_ 200ul SBS[001/002]`）
2. DiTi 类型选 `FCA, 200ul SBS`（与台面匹配）—— 用坐标点下拉项，别用 UIA Select
3. 把要测的 `.gwl` 复制到 `C:\ProgramData\Tecan\VisionX\Worklists\`
4. Browse 选中它
5. **确认 Run 菜单里 `Auto Context Check` 是勾选的**
6. Run → 处理 DiTi 位置提示 → 看是否出现 `VX_WKLST_*` 解析错误
7. 有 `VX_WKLST_002_009` = 格式错；有 `Wpf_Format_*` = 命令配置问题（格式没事）

### 已知的 GUI 坑

- **文件对话框**：文件名框不接受 SendKeys（只有补全提示显示）。
  可靠做法：把文件复制到 `C:\ProgramData\Tecan\VisionX\Worklists\`，
  刷新对话框后在列表里点选。
- **Run 菜单是独立弹窗**，鼠标点不动。用 `SendKeys("{DOWN}×N{ENTER}")`。
  实测 4 次下方向键 = Run。
- **`Auto Context Check` 会被方向键误切**，每次 Run 前确认它还在勾选状态。

---

## 八、Round 19：最后一环没打通的细节

### 试过的所有办法（`Drop location` 字段）

目标：给 `Load Worklist → Additional commands → Drop DiTis → Drop location` 填一个
工作台上真实存在的 labware 名。

| 尝试 | 结果 |
|---|---|
| SendKeys 输入 `Wash Station Waste_1` | 空格被剥离，变成 `WashStationWaste_`，且被拆成 `Wash` / `WashStation` / `WashStationWaste_` 三条无效值 |
| SendKeys `{SPACE}` | .NET SendKeys 不认这个 token，抛「关键字 SPACE 无效」 |
| 加引号 `"Wash Station Waste_1"` | 引号被 IME 转成中文引号 `“”`，空格照样丢 |
| 试单词 `Waste` | 点击没落进字段（UIA 报的 rect 会随面板滚动变化，坐标对不上） |
| 右键行标题想删除该子命令 | 弹出的是**系统输入法菜单**，不是软件上下文菜单 |

### 这个字段的真面目

- 它是 **RichTextBox**（`PART_EditableRichTextBox`），不是普通输入框
- 聚焦时会弹**表达式编辑器的函数补全**（`abs` / `acos` / `atan` / `time` / `tipsUsed` …），
  说明它支持**表达式**，而空格是表达式里的分隔符 —— 所以带空格的 labware 名打不进去
- 旁边还有一个 526×96 的弹窗按钮（截图可见），**大概率是选择器**，但 UIA 读不到它的内容

### 下次怎么做

1. **先截图确认字段的当前 y 坐标**（面板展开/收起会滚动，UIA 的 rect 会过期）
2. 点字段**右侧那个 526×96 弹窗的按钮**，从选择器里点选，不要键盘输入
3. 或者干脆**不用 `Drop DiTis`** —— 如果脚本不需要退枪头，这个子命令应该是可移除的

### 这一环不影响主结论

`Drop location` 是**命令配置**，跟 `.gwl` 文件格式完全无关。
文件格式已经被对照实验证实（见本文第二节）。
