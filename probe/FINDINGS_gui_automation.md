# FluentControl GUI 自动化手法（Round 6-16 汇总）

**目的：记录哪些操作能可靠自动化、哪些不能，避免每轮重新踩。**

---

## 一、窗口被遮挡 / 不可见（Round 16 解）

### 症状

`WinCap shot <hwnd>` 抓到的是**别的窗口**。`SetForegroundWindow` 返回成功、
`GetForegroundWindow` 也确实返回 FluentControl 的 hwnd，但截图没变。

### 真因

**主窗口被隐藏了**，不是「在后面」：

```powershell
[WS]::IsWindowVisible(0x510428)   # -> False
[WS]::IsIconic(0x510428)          # -> False（也不是最小化）
```

### 修法

```powershell
[WS]::ShowWindow($h, 9)   # SW_RESTORE
[WS]::ShowWindow($h, 5)   # SW_SHOW
[WS]::SetForegroundWindow($h)
```

之后 `IsWindowVisible` 变 True，`WinCap shot` 正常。

### 试过但没用的

| 方法 | 结果 |
|---|---|
| `SetForegroundWindow` 单独用 | 无效（窗口本来就是隐藏的） |
| `PrintWindow` + `PW_RENDERFULLCONTENT` | 返回 True 但抓到纯白图（WPF 内容抓不到） |
| 全屏截图 | 只能看到 DeepSeek 窗口盖住的部分 |

---

## 二、可靠的 UIA 操作

### AutomationId 清单（`Load Worklist` 命令面板）

| AutomationId | 控件 | 用途 |
|---|---|---|
| `Wpf_WorklistCommand_BrowseBtnLabel` | Button | **点它能稳定打开文件对话框** |
| `PART_EditableRichTextBox` | RichTextBox | 工作列表路径字段（不是 Edit！） |
| `cbDiTiTypes` | ComboBox | DiTi 类型选择 |
| `BaseworktableComboBox` | ComboBox | 底台选择 |
| `CategoryCombo` | ComboBox | Controlbar 分类 |

### 复选框：UIA 可靠

```powershell
$tp = $cb.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern)
$tp.Toggle()          # Off -> On 成功
```

`GWL file uses Well Index Numbers` 用坐标点击**两次都没生效**（Round 7），
UIA `TogglePattern` 一次成功。

### 文件对话框：Invoke Browse 按钮

```powershell
$btn.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
```

弹出标准 Windows 打开对话框后，`SendKeys` 输入路径**完全可靠**
（默认目录 `C:\ProgramData\Tecan\VisionX\Worklists`，过滤器 `Worklist files (.gwl)`）。

### 点击「打开(O)」按钮

`InvokePattern` 不支持（异常「不支持的模式」）。**必须按坐标点**：

```
对话框内相对坐标 (748, 560)
```

---

## 三、不可靠 / 需要坐标的操作

### 下拉框选值：UIA Select 不一定提交

```powershell
$item.GetCurrentPattern([SelectionItemPattern]::Pattern).Select()   # 选中了
```

- **有时生效**（Round 16 成功把 `FCA, 10ul SBS` 换成 `FCA, 1000ul`，
  证据是错误文本从 `'...10ul SBS'` 变成 `'...1000ul'`）
- **有时不生效**（同一轮后面连试 7 个类型，错误文本一直停在 `1000ul`）

补一次 `SendKeys("{ENTER}")` 有时管用，不可靠。

**可靠的替代**：用坐标点列表项（需要先截图确认位置）。

### Controlbar 列表项

ListItem 的 `Name` 全是 `Tecan.VisionX.Controlbar.ControlbarItem`，
真实标签在**子元素**里：

```powershell
$kids = $it.FindAll(TreeScope.Descendants, TrueCondition)
foreach ($k in $kids) { if ($k.Current.Name -notmatch "ControlbarItem") { ... } }
```

列表结构固定：`[0..9]` = 分类，`[10..19]` = 分组，`[20+]` = 条目。

### 拖放：坐标 drag 不可靠

| 目标 | 结果 |
|---|---|
| `Load Worklist` / `Execute Worklist` → 脚本区 | ✅ 成功 |
| `FCA, 1000ul` 枪头盒 → Worktable 面板 | ❌ 没反应 |

**原因**：工作台不能直接放 labware，要先放**载架（carrier）**，
再把 labware 放到载架的 nest 上。这是两步拖放，还没打通。

---

## 四、Dialog 处理

启动序列（实测）：

1. `FluentControl Startup Window` → 等进度条
2. `Error`（上次未正常关闭）→ UIA 找 `OK` 按钮，`InvokePattern` 点掉
3. `Question`（未找到仪器）→ UIA 点 `Simulate`
4. `Warning`（仪器未放行）→ UIA 点 `OK`
5. 主窗口，`Mode: EDIT` / `Instrument Mode: Simulated (...)`

**UIA `InvokePattern` 对这些标准按钮可靠。**

### 空闲屏保

不动一段时间会弹出「touch to start」全屏遮罩。点任意位置（如窗口相对 320,300）可退出。

---

## 五、当前验证进度

### 已经做到的

| 项 | 证据 |
|---|---|
| 脚本建好，两条命令插入 | `NewScript-9`：`001 Load Worklist` → `002 Execute Worklist` |
| 路径填好 | 命令标题显示 `Worklist file ...\gui_test.gwl` |
| **没有 GWL 解析错误** | 错误从 5 条降到 2 条，消失的两条都是 GWL 相关 |
| 找到了底台列表 | 45 个已保存底台 |
| 找到了 DiTi 完整清单 | 38 项，与 `core/labware.py` 的命名一致 |

### 还差什么

实测 InfoPad 剩余错误：

```
001: Drop DiTis: Name of labware cannot be empty.
001: Get DiTis: 'TOOLNAME:FCA, 1000ul' not found on the workspace.
```

**两条都是「工作台上没有对应枪头盒」，不是 GWL 格式问题。**

要清掉它们需要：

1. 往工作台上放一个载架 + 一个 `FCA, 1000ul` 枪头盒（两步拖放）
2. 给 `Drop DiTis` 指定 labware
3. 然后 `Prepare Method` → 切 simulation → `Run`

### 下次的建议路径

1. **先找现成的底台**：45 个里挑一个明确带 FCA 枪头盒的
   （名字线索：`ZRR-FCA-20230302`、`Siat_Test_wht`、`Worktable0906_2set`）
   选中后看 InfoPad 的 DiTi 错误消不消失，这是最快的筛选法
2. **用「Labware Details」标签页**看当前底台到底摆了什么，
   比看图猜快
3. 拖放枪头盒时：Category=Carriers 先拖一个载架到空位，
   再从 Labware → FCA DiTi 拖枪头盒到载架 nest 上

---

## 六、复现脚本

本轮用到的窗口恢复片段：

```powershell
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class WS {
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
}
"@
$h = [IntPtr]0x510428
[WS]::ShowWindow($h, 9) | Out-Null
[WS]::ShowWindow($h, 5) | Out-Null
[WS]::SetForegroundWindow($h) | Out-Null
```

---

## 七、Round 17 新进展

### 7.1 从磁盘读底台文件（比 GUI 盲试快得多）

```
C:\ProgramData\Tecan\VisionX\DataBase\SystemSpecific\Worktable\Workspaces\*.xwsp
```

118 个文件，是 DataContract XML 序列化。关键元素：

| 元素 | 内容 |
|---|---|
| `<ObjectName>` | **底台名字**（文件头附近第一个） |
| `<Name>` | labware 类型名（如 `FCA, 1000ul SBS`） |
| `ToolIdName` | 枪头盒类型 |
| `<LabwareName>` | 实例标签 |

扫描脚本：`tools/scan_worktables.py`、`tools/scan_both.py`

**结论**：
- 118 个底台里，只有 **1 个**含 1000ul 枪头盒：`20260129_GUVwxl-Copy 1`
- 同时有枪头盒和孔板类的有 15 个
- `20250728GUV` 有 `Deep Well 2mL U bottom`（真深孔板）

### 7.2 实例标签要从 GUI 读，不能从文件猜

文件里的 `<Name>` 是**模板类型**，不是实际摆放的实例。
实际实例标签在 GUI 里（UIA 能读到）：

```
FCA_ 200ul SBS[001]
FCA_ 200ul SBS[002]
```

所以 `20260129_GUVwxl-Copy 1` 上实际是 **200ul 盒子**，不是 1000ul。

### 7.3 下拉框选值：坐标点击可靠，UIA Select 不可靠

**可靠做法**：展开下拉 → 从 UIA 读目标项的 `BoundingRectangle` → 按坐标点它。

```powershell
$ec.Expand()
$items = $combo.FindAll(TreeScope.Descendants, ListItemCond)
foreach ($it in $items) { if ($it.Current.Name -like "*TOOLNAME:$want") { $target = $it } }
$r = $target.Current.BoundingRectangle
WinCap click <hwnd> (r.X + r.Width/2 - 31) (r.Y + r.Height/2 - 31)
```

这一招把 DiTi 从 `FCA, 1000ul` 换成了 `FCA, 200µl SBS`（行标题同步更新可见）。

### 7.4 菜单弹窗：键盘导航有效

Run 菜单是独立弹窗（`title=''`），**坐标点击无效**（WinCap click 和系统级
`mouse_event` 都试过，菜单不关）。但 **SendKeys 方向键有效**：

```powershell
[System.Windows.Forms.SendKeys]::SendWait("{DOWN}{DOWN}{ENTER}")
```

实测 2 次下方向键落到 `Switch to real mode`（跳过禁用的 `Switch to simulation mode`），
说明 `{DOWN}` 只在可用项之间移动。**3 次下方向键 = Run。**

### 7.5 当前达到的状态（重要）

配好以下组合后，**InfoPad 错误从 2 条降到 0 条**：

| 设置 | 值 |
|---|---|
| 底台 | `20260129_GUVwxl-Copy 1` |
| DiTi 类型 | `FCA DiTi 200µl SBS`（与台面上的 `FCA_ 200ul SBS[001]` 匹配） |
| 命令 | `Load Worklist` → `Execute Worklist` |
| 路径 | `D:\RE\fluentai-ot\out\gui_test.gwl` |
| **Ignore GWL file content until Run** | **Off**（取消勾选，逼它立刻解析） |
| GWL file uses Well Index Numbers | On |

**在这个状态下 InfoPad 零错误。**

含义：取消勾选后解析不再推迟到 Run，而校验结果依然干净 →
**软件读了我们的 .gwl 且没报格式错误**。

### 7.6 没做成的对照实验

想把路径换到故意写坏的 `bad_test.gwl`（含 `NOTANUMBER`、非法类型名、
乱写的记录类型），如果它报错就证明解析确实发生。

**试了 3 次路径都没换成**（Browse 对话框打开后 SendKeys 输入没落到文件名框）。
所以这条证据链还缺一环。

**下次补做**：文件对话框里先点一下文件名输入框（坐标约 470,520），确认光标后再输入。
