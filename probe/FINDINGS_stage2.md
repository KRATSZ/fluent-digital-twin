# 阶段 2 探测结论（Round 1）

**结论：Tecan 模拟层「能否独立跑」的答案是 —— 世界对象能，但世界填不满。**

保留自研方案（现有 `fluentfilm.py` + numba 光栅器 + 命名轴驱动）。

---

## 2.1 `Tecan.Core.Simulator.World.dll` 能否脱离主程序构建世界

**部分可行，可用部分已确认。**

### ✅ 成功的部分（实测）

| 能力 | 结果 |
|---|---|
| 类型 `Tecan.Core.Simulator.World.World` | 存在，public，非抽象 |
| 无参构造函数 | 存在 `ctor()` |
| **`new World()`** | **成功**（前提见下） |
| **`StartRecording()` / `StopRecording()`** | **成功** |
| `GetWorldObjects()` | 返回空字典（count = 0） |
| `GetViewPoints()` / `GetMountings()` / `GetWorldModifications()` | 可调用 |

### 关键前提：必须先注入 Ninject 容器

`World..ctor()` 内部执行：

```csharp
Ninject.ResolutionExtensions.Get<T>(IResolutionRoot root, ...)
```

`root` 来自静态类：

```csharp
Tecan.CommonComponents.DriverLoading.ResolutionRootLocator.ResolutionRoot : IResolutionRoot
// static property, settable = TRUE, 默认 NULL
```

**注入方法（已验证成功）：**

```csharp
// 1. 加载全部 Tecan 程序集（628 个）
// 2. 找出所有 NinjectModule 子类（170 个），实例化
// 3. 建 StandardKernel
var kernel = new StandardKernel(modules...);

// 4. 注入静态定位器
ResolutionRootLocator.ResolutionRoot = kernel;

// 5. 现在可以构造
var world = new World();          // OK
world.StartRecording();           // OK
```

### ⚠️ Ninject 版本绑定重定向必须处理

`Tecan.Core.Simulation.Infrastructure.SimulationSharedNinjectModule.Load()` 编译时针对
`Ninject 3.3.3.0`，实际安装的是 `3.3.4.0`。PowerShell 宿主没有 app.config 重定向会失败：

```
Could not load file or assembly 'Ninject, Version=3.3.3.0, ...'
```

解决：注册 `AppDomain.AssemblyResolve`，按简单名返回已加载程序集（版本宽松匹配）。

### ❌ 失败的部分：`Initialize()`

```
System.Net.Sockets.SocketException: 连接被拒 127.0.0.1:31812

at Tecan.Core.DriverLoading.DriverManagerHelper.get_DriverManager()
at Tecan.Core.DriverLoading.DriverManagerHelper.DoRetryOnSocketException(Action)
at Tecan.Core.DriverLoading.DriverManagerHelper.CreateObjects[T](Object[])
at Tecan.Core.Simulator.World.World.RequestAdapters()
at Tecan.Core.Simulator.World.World.Initialize()
```

`World.Initialize()` → `RequestAdapters()` → 需要 `IDriverManager`，而它是
**.NET Remoting 代理，指向 127.0.0.1:31812**。

**该服务由 `SystemSW.exe` 进程内宿主**，没有独立 Windows 服务（已核对服务列表）：

```
Tecan Fluent AuditTrail Service        Running
Tecan MyControl SVN                    Running
Tecan MyControl Watchdog               Running
Tecan User Management Server 1.1       Running
Tecan.LoggingService                   Running
（无 "Tecan Driver Manager"）
```

`DriverManagerHelper.DriverManagerServiceName = "Tecan Driver Manager v1.0"`（remoting 服务名）。

### 尝试过但不行：本地 DriverManager

存在本地实现：

```csharp
Tecan.Core.DriverLoading.DriverManager
  ctor(IDriverClassTypeInfoFactory, IKernel, IAssemblyLoaderFactory,
       ILoggingServiceDistributor, IDuplicateAssemblyCheck)
```

全部 5 个依赖都能从 kernel 解析出来，但其中 2 个是 **DynamicProxy2 无拦截器代理**：

```
IDriverClassTypeInfoFactory  -> IDriverClassTypeInfoFactoryProxy   (no interceptor)
IAssemblyLoaderFactory       -> IAssemblyLoaderFactoryProxy        (no interceptor)
```

构造时抛：

```
NotImplementedException: DynamicProxy2 error: no interceptors specified for
method 'IAssemblyLoader Create(IDriverManagerState)' which has no target
```

**即这两层接口本身就是「转发给远程驱动服务」的桩**，没有远程服务就没有实现。

`DriverManagerHelper.GetInstance(config, dir, false)` 也无法切换到本地模式，仍走 remoting。

---

## 2.2 `ProfileGenerator` 能否直接生成加减速曲线

**未验证完**（被 2.1 阻塞在同一处 DI 上）。

已确认存在：

```
Tecan.Core.Instrument.Devices.Infrastructure.ProfileGeneratorNinjectModule
Tecan.Core.Instrument.Devices.ProfileGenerator.Shared.dll
Tecan.Core.Instrument.Devices.ProfileGenerator.tMotion_x64.dll
```

`ProfileGeneratorNinjectModule` 能从 kernel 实例化成功（在 170 模块的全量 kernel 中）。

**下一步**：单独解析 `IProfileGenerator` 接口签名，确认能否脱离 DriverManager 直接调用。
tMotion 是 Tecan 的运动控制库，曲线生成可能在原生层，不依赖 remoting。

---

## 2.3 `Visualizer.exe` 能否脱离注册表 CID 运行

**不能（按当前拷法）。**

测试方法：把 10 个相关文件复制到隔离目录 `out\vizprobe\` 后启动。

```
process alive after 6s = False
exit code = -532462766  (0xE0434352 = .NET unhandled exception)
```

缺少的依赖未逐一定位。由于我们已有自己的渲染器，**此项不再追**。

---

## 对产品架构的影响

| 需求 | 能否用 Tecan 原生 | 结论 |
|---|---|---|
| 台面/耗材几何 | ✅ 已扒（196 mesh + 23 X3D） | 用 |
| 机械臂几何 | ✅ 已扒 | 用 |
| 命名轴运动学 | ✅ 已扒（X/Y/Z_AXIS） | 用 |
| 加减速曲线 | ⏳ 待验 2.2 | 待定 |
| 世界对象装配 | ❌ 需 SystemSW.exe | 自研 |
| 碰撞检测 | ❌ 需 SystemSW.exe | 不做，如实标注 |
| 录制/回放 | ✅ `World` 可用 | 可选 |

**所以：几何和运动学照用软件的，装配和检测保持自研。这就是最终形态。**

---

## 复现命令

```powershell
# 构造 World 并测试录制（已验证成功）
powershell -NoProfile -ExecutionPolicy Bypass -File D:\RE\fluentai-ot\probe\run_probe.ps1

# 探测 DriverManager 注入路径
D:\RE\fluentai-ot\probe\DmProbe.exe
D:\RE\fluentai-ot\probe\LocalDmProbe.exe
D:\RE\fluentai-ot\probe\DmCtorProbe.exe
```
