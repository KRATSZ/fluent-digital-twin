# 用厂商自己的解析器验 GWL：走到墙前为止（第三十一轮）

目标：不经 GUI，用 **`Tecan.Core.Worklist.Parser.Worklist`**（GUI 用的同一份代码）读我们的 `.gwl`。
如果它能读通，就等于"软件的解析器认可这个文件"。

## 一、之前卡在哪

`probe/FINDINGS_worklist_format.md` 的记录是：构造 `Worklist(path, AvailableID, ISystemInformationProvider)`
时，`ISystemInformationProvider` 要从 Ninject 容器解析，激活链
`ISystemInformationProvider → SystemInformationProvider(IScriptContext) → ScriptContext(IVariableContainer)`
在 `IVariableContainer` 处断了，手动 `ToConstant` 绑定也失败。

## 二、这一轮换了条路：给接口造"万能空实现"

`.NET 4.0` 没有 `DispatchProxy`，改用 `Reflection.Emit` 动态生成实现类，所有成员返回默认值
（`string→""`、`bool→false`、`List<T>→空表`、接口→`null`）。代码在 `probe/ParserProbe4.cs`。

推进了三步：

| 阶段 | 结果 |
|---|---|
| 1. 构造 `Worklist` | ✅ `ctor OK`（三个实参：路径 / `new AvailableID()` / 桩） |
| 2. 调 `Read(params, cb)` | 进入成功，但在内部抛 `FileNotFoundException: Tecan.CommonComponents.DriverLoading` |
| 3. 补齐程序集搜索路径（`Core`、`FluentControl`、`FluentSetup\Recent`） | 越过上一步，抛 `ArgumentNullException: root` |

复现：

```powershell
cd D:\RE\fluentai-ot\probe
C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe /nologo /out:ParserProbe4.exe /r:System.dll /r:System.Core.dll ParserProbe4.cs
.\ParserProbe4.exe ..\out\probe_subject.gwl
```

输出（关键三行）：

```
file = D:\RE\fluentai-ot\out\probe_subject.gwl
ctor OK
Read 抛: ArgumentNullException: Cannot be null   参数名: root
      在 Ninject.ResolutionExtensions.GetResolutionIterator(IResolutionRoot root, ...)
      在 Ninject.ResolutionExtensions.Get[T](IResolutionRoot root, IParameter[] parameters)
      在 Tecan.Core.Worklist.Parser.Worklist.Read(...)
callback 次数 = 0
RecordQueue.Count = 0
```

## 三、结论：墙在 `Read` 里面，不在构造

- 桩能骗过**构造**（`ISystemInformationProvider` 那层已经不是障碍了）
- 但 `Read` 内部直接调 Ninject 的 `Get<T>`，`root` 来自它自己解析的 `IResolutionRoot`
  —— 也就是说**解析器本体依赖软件的组合根**（composition root），不只是"某个 provider"
- 试过把参数桩额外实现 `IResolutionRoot` 并转发给一个裸 `StandardKernel`：
  **直接崩到异常都打印不出来**（`Exception.ToString()` 失败），比"报错"更糟，已回退

所以这条路和 `World.Initialize()` 是同一类墙：
**Tecan 的组件不是设计成可独立运行的，脱离主进程的 DI 图就没有可靠行为。**

## 四、这对"GWL 能不能进软件"意味着什么

- 我们**仍然只有静态证据**：与 6 份基准（其中 1 份是厂商自产的生产工作单）逐字段一致
- 想要**运行级证据**，只剩 GUI 一条路：
  `Load Worklist` → 取消勾选 `Ignore GWL until Run` → 看 InfoPad 是否零错误

这条仍写在 `docs/17_acceptance.md` 的"待人工"里，我没有把它算作已完成。

## 五、顺带确认的事

`Worklist` 的公开面（这次反射拿到的，比之前的记录更全）：

```csharp
ctor(String filePath, AvailableID device, ISystemInformationProvider sysInfo)
void Read(IWorklistEngineParameters parameters, Action<Int32, Int32, String> errorHandlingActionForMissingLabware)
Worklist Clone()
IList RecordQueue { get; }
```

注意第二个参数是 `Action<int,int,string>` —— 回调签名带两个 int，说明"缺耗材"的报错是可以被捕获并继续解析的。
真要有组合根，这份文件是能被逐条验证的。
