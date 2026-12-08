# 31 · 自然语言 → FluentControl：打通笔记（2026-12-02 实测）

## 一句话结论

**"程序控制软件跑"已经通了；"一句中文直接跑到软件里"还差最后一环——把我们的工作单塞进载位。**

---

## 一、已证实（有证据，可复跑）

| # | 结论 | 证据 |
|---|---|---|
| 1 | 官方 API 能起软件并附着 | `Tecan.VisionX.API.V2.FluentControl.StartInSimulationMode()` / `StartOrAttach()`；`IsRunning/IsAttached=True` |
| 2 | 能读到软件里的方法清单 | `GetAllRunnableMethods()` 返回 32 个真实方法名 |
| 3 | 能让软件准备指定方法 | `PrepareMethod("...")`；准备耗时约 60 s |
| 4 | **能真正执行语句** | 审计日志 `Statement / GUV_test_new` 连续 4 条（15:05:13） |
| 5 | 能拿到官方 3D | `Window → Open 3D Simulator`（`Wpf_AppCmd_ShowVisualizer`）→ 进程 `Tecan.Core.Simulator.Visualizer` 起来并渲染台面 |
| 6 | 能关掉启动弹窗 | API `CloseQueryAtStartUpDialog(true/false)` |
| 7 | 能程序化处理"恢复未保存方法" | `StopMethod()` + `CloseMethod()` → 回到 `EditMode` |
| 8 | API 能收任意脚本 XML | `Commands.GenericCommand.Content` 收 `<ScriptGroup>`，`Validate()` 通过；`Subroutine.ToXML()` 证明 XML 由 API 自己生成 |
| 9 | 工作单是"纯文件、运行时才读" | `LoadWorklistStatementDataV4.WorklistPath` + 审计里 `Convert CSV to GWL` 配对 |

## 二、未证实（下一步）

| # | 待办 | 卡在哪 |
|---|---|---|
| 1 | 把**我们的** `.gwl` 放进软件跑 | 需要一个"载体方法"（`Load Worklist` + `Execute Worklist`），且工作单里的耗材名要匹配目标台面 |
| 2 | 一句中文 → 全自动 | 依赖第 1 条 |
| 3 | 真机（非 `-sim`）跑 | 需要 license + 真机 AvailableID（本机仿真为 `USB:TECAN,MYRIUS,17137`） |

---

## 三、五步启动手册（全部可代码化）

```powershell
# ① 起软件（不要用开始菜单那个 MSI 图标壳，会触发安装器自我修复）
Start-Process 'C:\Program Files (x86)\Tecan\FluentControl\SystemSW.exe' -ArgumentList '-sim' `
  -WorkingDirectory 'C:\Program Files (x86)\Tecan\FluentControl'
```

| 步 | 画面 | 怎么过 | AutomationId |
|---|---|---|---|
| ② | TouchTools 九宫格 "touch to start" | UIA 点 `Continue` | `IconPathOk` |
| ③ | 恢复提示 | UIA 点 `No`（放弃恢复） | — |
| ④ | 接口准备 + 申请运行 | `PrepareMethod(name)` → `RunMethod()` | — |
| ⑤ | 警告"上下文检查已关闭，仍要执行吗" | UIA 点 `Yes` | — |
| ⑥ | **绿色 Run 键（真正踩油门）** | UIA `Invoke` | `ActionButton`（Name=`Run`） |

> 关键教训：`RunMethod()` 只是**申请**，界面不点那一下不跑。

## 四、API 关键面（`Tecan.VisionX.API.V2`）

```
FluentControl: StartInSimulationMode / StartAndLogin / StartIntegrationMode / StartOrAttach
               IsRunning / IsAttached / GetRuntime / ForceShutdown
RuntimeController: PrepareMethod / RunMethod / StopMethod / CloseMethod
               PauseRun / ResumeRun / InitializeInstrument(WorkspaceSelection, name)
               GetProgress / GetProgressInitialization / GetFluentStatus / IsReady
               GetAllRunnableMethods / GetAllMaintenanceMethods
               GetVariableNames / GetVariableValue / SetVariableValue / ResolveExpression
               CloseQueryAtStartUpDialog / LoginUser / GetCurrentUserName
               ModeChanged / ProgressChanged / Error / CommonErrorDialog 事件
ExecutionChannel: ExecuteCommand(ICommand)
Commands: AddLabware / RemoveLabware / SetLocation / TransferLabware
          GetFingers / DropFingers / Subroutine / GenericCommand / UserPrompt
GenericCommand.Content = <ScriptGroup>…</ScriptGroup>（与 .xscr 语句同一套 XML）
```

状态机枚举含：`EditMode / RunModePreRunChecks / RunModePreparingRun / RunModeQueryVariables /
RunModeRunning / RunModePaused / RunModeStopOnError / RunModeRunFinished / RunModePreparingRecovery` 等。

## 五、已知坑

1. 开始菜单快捷方式指向 MSI 图标壳 → 会触发"Windows 正在配置 Tecan FluentControl"，卡死，别用
2. `SystemSW.exe -sim` 起来是 **TouchTools 壳**，不是主界面；必须点 `Continue` 才进主界面
3. 生产方法（如 `GUV_test_new`）跑到中途会 `RunModeStopOnError`，别拿它做试验田
4. 审计里用户名恒为 `No user logged in`；配置 `<LoginRequired>False</LoginRequired>`，本机本来就不用账号
5. 台面耗材名大量是 GUID，工作单里的名字必须按目标台面真实名字生成

## 六、探针与截图

- 脚本：`probe/api_b/p1_load.ps1` … `p34_stop.ps1`
- 关键截图：`s_editmode.png`（主界面）、`s_run3.png`（警告框）、`s_sim_run_b.png`（官方 3D 跑动中）
