# 43 · 真机接入清单（FluentControl）

> 目标：把“受控中文 → 工作单 → FluentControl”的仿真桥接，接到一台真实连接的 Fluent
> 移液工作站上。**当前公开仓库里的桥接只在仿真中验证过；真机验收需要按本清单完成。**
> 本清单只在有 FluentControl 的 Windows 主机上适用。

## 0. 先确认前提

- 仪器已连接到运行 FluentControl 的 Windows 主机，软件已登录，仪器模式为 real。
- 软件处于 `EditMode`，没有正在运行或准备中的方法。
- 该 FluentControl 安装里有一个可用的载体方法（下一节）。
- 本仓库已安装 Python 依赖，并能运行 `python tools\fluent_run.py --help`。

桥接不会在 real 模式下自动启动 FluentControl。软件没开、还在 Simulated、或者没有登录时，
请先把软件切到 real 并进入 EditMode；命令会在 mode/state 门禁留下证据并停止，不会点 Run。

## 1. 准备载体方法

工作单 `.gwl` 不能单独运行，必须由 FluentControl 里的脚本加载。按
[03_template_method_setup.md](03_template_method_setup.md) 在**真机所用的 FluentControl 安装**里
建一次载体方法，并注意这些设置：

- 脚本必须依次包含 **`Load Worklist`** 和 **`Execute Worklist`**。
- `Worklist Path` 指向你的 `.gwl`；桥接会自动读取脚本里的 `<WorklistPath>`，把它当作写入目标。
- 勾选 **`GWL file uses Well Index Numbers`**（等价于 `UseLegacyGwlFileFormat=True`）。
  如果这个选项没有勾选，桥接会拒绝运行并提示。
- **`If Labware not found` 选 `StopWithError`**。这样实际台面缺少耗材时会失败而不是跳过。
- `Tip Selection` 选择实际通道；先做单通道验证时只选一个。
- `Get Tips` 的 DiTi 类型、`Drop DiTis` 的废液位置/名称、以及台面上的枪头盒和废液槽必须对得上。
- 载体脚本绑定的工作区（WorktableWorkspace）必须和下面的台面 JSON 是同一个工作区。

桥接校验的是方法脚本里的工作区引用。方法存在同名多份时，桥接会拒绝猜测；请保留一个明确的载体方法名。

## 2. 导出真机工作区 JSON

在同一个 FluentControl 主机上，用仓库的台面解析工具导出该工作区的 JSON：

```powershell
# 让工具选当前/自动工作区
python servers\fluent-mcp\core\worktable.py auto out\my_worktable.json

# 或者明确指定工作区文件（.xwsp）
python servers\fluent-mcp\core\worktable.py "C:\ProgramData\Tecan\VisionX\DataBase\SystemSpecific\Worktable\Workspaces\<workspace>.xwsp" out\my_worktable.json
```

JSON 里的 `meta.workspace_name` 必须等于载体方法脚本里的工作区名。两者不一致时桥接会在
`validation` 阶段失败，这是为了避免把工作单投向错误的台面。

台面 JSON 属于从 FluentControl 本地提取的数据，本仓库不分发；请放在 `out/` 或个人本地目录，
不要提交 `profiles.local.json`。

## 3. 配置 profile

```powershell
copy tools\fluent_bridge\profiles.example.json tools\fluent_bridge\profiles.local.json
```

编辑 `profiles.local.json`：

- `default` / `profiles` 里的 profile 名可自己取。
- `deck` 指向第 2 步导出的 JSON（相对仓库根目录或绝对路径）。
- `method` 指向第 1 步的载体方法名。
- `mode` 建议保留 `"sim"`，真机运行时在命令里显式加 `--mode real`。
- `smoke_tests` 放一条用**真机台面标签**写的小体积配方，例如 10 µL 水转移。
- 不要把该文件提交到公开仓库（`.gitignore` 已忽略 `profiles.local.json`）。

## 4. 先 dry-run，再检查物理台面

```powershell
# 只生成/校验工作单，不按 Run、不碰软件
python tools\fluent_run.py "从 YOUR_SOURCE[001] 取 10 µL 到 YOUR_DEST[001] 的 A1，1 通道" --profile my_fluent --dry-run
```

确认：

- [ ] 源/目标实例名、孔位、体积、通道数与真机台面一致。
- [ ] 工作单的 RackType 是工作区中的实际耗材型号名（不是目录里的简称）。
- [ ] 实际枪头盒类型、盒位和余量足够。
- [ ] 源槽/源板有足够液体，目标孔不会溢出，废液槽/丢头位置正确。
- [ ] FluentControl 已登录、连接仪器、real 模式、EditMode、没有别的恢复/运行任务。

仿真只验证软件流程；**真机第一次运行请用清水、小体积、有人在场，并确认急停位置。**

## 5. 最小真机运行

```powershell
python tools\fluent_run.py "从 YOUR_SOURCE[001] 取 10 µL 到 YOUR_DEST[001] 的 A1，1 通道" --profile my_fluent --mode real
```

这条命令会：

1. 生成并写入 `.gwl`；
2. 调用 FluentControl API 准备载体方法（遇到恢复点对话框时自动选 `Keep Previous`）；
3. 由 UI 驱动点击 Run；
4. 等 `RunModeRunFinished` 或错误状态，读回审计；
5. 正常结束时点击 `Switch To Edit Mode`，把证据保存到 `out/fluent_bridge/<时间戳>/evidence.json`。

真机模式不会自动启动软件。界面上的模式标签如果还是 `Simulated`，命令会在 `stage=mode` 被挡住，
`run_clicked=false`；这是保护测试，不是运行失败。

## 6. 验收记录

- [ ] `result.json` / `evidence.json` 的 `ok=true`，`final_state=RunModeRunFinished`。
- [ ] 状态序列从 `EditMode` 开始并回到 `EditMode`。
- [ ] 审计包含 `<载体方法>;...;LoadWorklist;`，并有对应的运行开始/结束行。
- [ ] AuditTrail 里的运行状态、警告与仪器日志一致。
- [ ] 检查实际移液量、枪头、液面和废液位；若有警告，先处理再扩大实验规模。
- [ ] 把这次真机验证的日期、FluentControl 版本、载体方法名、台面 JSON 版本和证据路径记入
  你的记录。**目前仓库里尚无真机验收结论**，不要把仿真结果当成真机结果。

## 7. 常见适配点

- `tools/fluent_bridge/*.ps1` 通过 UI 元素名（比如 `ActionButton`、`Keep Previous`、`Switch To Edit Mode`）
  驱动软件。当前只在 FluentControl 3.7.12 的英文界面验证过；换版本/语言包时需要重新核对。
- 当前验证的载体为单通道。多通道、MCA96、夹爪搬运等需要另建载体方法，并重新跑仿真与真机测试。
- 桥接不会自动启动 real 模式。请保留“人先切模式、AI 再执行”的顺序。
- 载体方法的恢复点处理使用 `Keep Previous`；如果实验室对恢复点有别的规定，先在
  `tools/fluent_bridge/drive.ps1` 里调整并重新测试。
