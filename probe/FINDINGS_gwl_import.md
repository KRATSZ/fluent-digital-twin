# GWL 导入验证 — GUI 实测记录（Round 6-7）

**结论：脚本已配好 `Load Worklist` + `Execute Worklist`，路径指向我们生成的 `.gwl`，
软件读取了文件并在命令标题里显示 `Worklist file ...\gui_test.gwl`。
剩下的校验错误全部是 DiTi 配置问题，没有一条是 GWL 格式错误。
但完整执行（Run）仍未跑通。**

---

## 一、命令能从 Controlbar 插入脚本

```
Category: Commands
Group:    Worklist
  ├─ Convert CSV to GWL
  ├─ Load Worklist        ← 拖入脚本成功
  └─ Execute Worklist     ← 拖入脚本成功
```

脚本结构：`001 Load Worklist` → `002 Execute Worklist`

---

## 二、关键发现：默认要求「数字孔位序号」

`Load Worklist` 面板上的实际控件：

| 控件 | 值 |
|---|---|
| Used pipetting device | `FCA 1` |
| Worklist Path and File Name | （RichTextBox） |
| Browse... | 按钮，AutomationId = `Wpf_WorklistCommand_BrowseBtnLabel` |
| Ignore GWL file content until Run | ☑ 默认勾选 |
| Tip Selection | 8 个吸头 |
| Liquid Class | `Water Free Single` |
| Additional commands | Empty Tips / Get Tips（10–70 µl/s）/ Drop DiTis |
| **GWL file uses Well Index Numbers** | **☑ 默认勾选** |
| Skip Wash / Disposable Tip replacement before worklist | ☐ |
| If Labware not found on Worktable | `Skip entries without warning` |

### 含义

软件默认期望 GWL 的 `Position` 字段是**数字序号 1..N**，不是 `A1` 孔名。

这印证了：
- 手册 p.387「Position: 1 .. number of wells，由后到前、由左到右递增」
- `Aspirate` 类的 `Position` / `PositionStr` 双属性 + `UseNumericGwlNumbering` 开关
- AuditTrail 里那份真实 `.gwl` 用 `A1`，是关掉这个勾选时生成的

### 代码已改

`core/worklist.py` 的 `emit_records(use_position_numbers=...)` 默认值 `False` → `True`。

```
改前: A;Src;;96 Deep Well 2ml;A1;;100;Water Free Single;;255;
改后: A;Src;;96 Deep Well 2ml;1;;100;Water Free Single;;255;
```

孔位↔序号映射（列优先，按手册）：`A1→1  B1→2  H1→8  A2→9  H12→96`

新增 `tests/test_numeric_pos.py` 覆盖。

---

## 三、突破：路径字段不是普通 Edit

### 障碍

`Worklist Path and File Name` 实际是：

```
ControlType.Document   cls = RichTextBox
AutomationId = PART_EditableRichTextBox
```

而且它带一个**自动补全 Popup**，会吃掉键盘输入——之前字段里冒出的 `FCA 1`
就是补全列表第一项。

### 绕过办法

用 UIA 找到 `Browse...` 按钮，`Invoke` 它 → 弹出**标准 Windows 打开对话框**，
那里 `SendKeys` 完全可靠。

### 顺带发现：软件的默认 GWL 目录

对话框默认打开在：

```
C:\ProgramData\Tecan\VisionX\Worklists
```

过滤器：`Worklist files (.gwl)`

**这是软件期望放 `.gwl` 的地方**，阶段 3.3 文档要用。

---

## 四、验证结果

### 操作

1. 生成 `out\gui_test.gwl`（数字序号，8 通道，100 µl）
2. `Browse...` → 输入路径 → 打开
3. 路径进入字段，命令标题变为：

```
Load Worklist        Worklist file ...\gui_test.gwl
                     FCA 1 / Water Free Single / DiTi(s) / numeric w...
```

### InfoPad 错误数量变化

| 阶段 | 错误数 |
|---|---|
| 插入命令、未配路径 | 5 |
| **填入路径后** | **3** |
| 加上 `Execute Worklist` 后 | **2** |

填入路径后消失的两条：

```
~~001: No GWL file selected. Please select a GWL file.~~
~~001: 'Worklist Path and File Name': Please enter a valid path.~~
```

加入 `Execute Worklist` 后消失的一条：

```
~~001: 'Load Worklist' command without a following 'Execute Worklist'.~~
```

### 剩余两条（原文，UIA 读取）

```
001: Drop DiTis: Name of labware cannot be empty.
001: Get DiTis: No DiTi type in 'Get DiTis' was selected.
```

**两条都是 `Load Worklist` 的 Additional commands 配置问题，与 GWL 文件格式无关。**

### 结论边界

- ✅ 软件接受了路径
- ✅ 软件读取了文件，标题显示 `...\gui_test.gwl`
- ✅ **未出现任何 GWL 解析错误**
- ❌ 未正面证明它逐条解析了记录（`Ignore GWL file content until Run` 仍勾着，
  真正解析发生在 Run 时）

**所以：格式「大概率可用」，但不能宣称「已验证能跑」。**

---

## 五、还没做的

1. 配 `Get Tips` 的 DiTi 类型 + `Drop DiTis` 的 labware（清掉那两条错误）
2. 取消 `Ignore GWL file content until Run`（勾选框点击在自绘控件上不生效，
   点 (965,192) 和 (1014,192) 都没切换）
3. `Prepare Method` → 切 simulation → `Run`
4. 观察运行时是否报记录级错误

## 下次的路径

- 先把 `.gwl` 复制到 `C:\ProgramData\Tecan\VisionX\Worklists\`，
  在 `Browse...` 里从默认目录选（不用打长路径）
- DiTi 配置：点 `Get Tips` 行展开配置面板选 DiTi 类型
- 勾选框点不动时，试双击，或先点标签文字再按空格

---

## 六、状态汇总

- ✅ 两条命令都能插入脚本
- ✅ 路径能填入（RichTextBox + Browse 的办法）
- ✅ 找到「数字孔位序号」默认行为并改了代码
- ✅ 软件读取文件未报格式错误
- ✅ 找到软件默认 GWL 目录
- ❌ 完整导入 + 执行仍未跑通

**README 与 SKILL.md 里的「未验证」标注保持原样。**
