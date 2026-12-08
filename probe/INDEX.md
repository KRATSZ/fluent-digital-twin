# probe/ 索引（第 32 轮建立）

这个目录是**逆向过程的现场**：探针脚本 + 一次性 exe + 结论文档。文件多且年代跨度大，
没有索引时很容易让人（包括我自己）拿过期的结论当现状。下面是分类与状态。

判读规则：

- **🟢 活的** —— 现在还能跑，且结论仍然成立，值得当回归/复核用
- **🟡 一次性** —— 探针，跑过一次拿到结论就够了，别指望它还能跑
- **🔴 已推翻** —— 里面的结论**已被后来的证据否定**，只作历史记录，**不要引用**
- **📄 文档** —— 结论本体

---

## 一、结论文档

| 文件 | 状态 | 一句话 |
|---|---|---|
| `REVIEW_SUMMARY.md` | 📄 🟢 | 第三方审查总报告（多轮审查的汇总与评分） |
| `REVIEW_mesh.md` | 📄 🟢 | 网格解码的对抗性审查（字段错位、法线表当顶点等） |
| `REVIEW_placement.md` | 📄 🟢 | 摆位审查（`InternalID` 多副本、`Adjustment` 恒等、阵列展开） |
| `REVIEW_render.md` | 📄 🟢 | 渲染审查（z-fighting、alpha、近平面、手性） |
| `FIX_mesh.md` / `FIX_placement.md` | 📄 🟢 | 针对上述审查的修复记录与复验数据 |
| `FINDINGS_mesh_library.md` | 📄 🟢 | 网格库全量调查（317 件、截断件、单位混用、轴置换） |
| `FINDINGS_worktable_placement.md` | 📄 🟢 | 摆位求值链 `xwsp→xcmp→xsit→xcon` 的完整推导 |
| `FINDINGS_worklist_format.md` | 📄 🟢 | GWL 记录类反射 + `ToString()` 实测；DI 墙的第一份记录 |
| `FINDINGS_gwl_import.md` | 📄 🟢 | 第 6–7 轮 GUI 实测：默认要求数字孔位序号 |
| `FINDINGS_gwl_import_VERIFIED.md` | 📄 🟢 | **第 18 轮决定性对照实验**：坏文件报 `VX_WKLST_002_009`，我们的不报 |
| `FINDINGS_gui_automation.md` | 📄 🟢 | GUI 自动化踩坑（窗口"隐藏"、输入法吃空格、菜单只能方向键） |
| `FINDINGS_stage2.md` | 📄 🟢 | `World.Initialize()` 需要主进程内 DriverManager（此路已确认不通） |
| `FINDINGS_arm_axes.md` | 📄 🔴 | 里面 3 处说"台面是示意性规则网格/取不到" —— **已被推翻**，见 `docs/05` §6.1 |
| `DITI_types_official.md` | 📄 🟢 | DiTi 类型名清单（38 项，来自 GUI 下拉框） |

## 二、复核脚本（🟢 活的，建议留着）

| 文件 | 用途 | 现在怎么跑 |
|---|---|---|
| `fixmesh_verify.py` | 网格解码验收（P0/P1 共 7 项） | `python probe\fixmesh_verify.py`（已并入 `run_all`） |
| `review_placement_recompute.py` | 摆位独立复算（不 import 被测模块） | `python probe\review_placement_recompute.py phys out\wt_full.json` |
| `review_mesh_nrbf.py` | 审查员独立 NRBF 解码器 | 需要网格目录参数，见文件头 |
| `review_render_*.py` | 渲染审查（投影/z-buf/法线/场景审计） | 各自 `--help` |

## 三、一次性探针（🟡 别指望能跑）

| 组 | 文件 | 拿到过什么 |
|---|---|---|
| World 初始化（第 1–2 轮） | `probe_world_init.ps1`、`probe_world_trace.ps1`、`probe_build_world.ps1`、`probe_sim.ps1`、`run_probe.ps1`、`TecanProbe.exe/.dll` | `World.Initialize()` 需要进程内 DriverManager → 死路 |
| Ninject / DI（第 3–5 轮） | `probe_ninject.ps1`、`probe_kernel.cs`、`probe_locator.ps1` | `Bind(Type)` 是显式接口实现，反射绑不上 |
| DriverManager | `probe_dm.cs`、`probe_dm_ctor.cs`、`probe_local_dm.cs`、`DmProbe.exe`、`DmCtorProbe.exe`、`LocalDmProbe.exe` | 构造函数需要设备管理器，脱离主进程不成立 |
| 记录类反射 | `probe_records.cs`、`Rec.exe` | 拿到各记录类属性名与 `ToString()` 形状 |
| 容器/上下文 | `probe_vc.cs`、`Vc.exe` | `IVariableContainer` 实现类存在但绑定不上 |
| 解析器构造 | `probe_wl2.cs`、`probe_worklist_parser.cs`、`Wl2.exe`、`WlProbe.exe` | `Worklist` 的 ctor 与成员面 |
| **解析器桩（第 31 轮）** | `ParserProbe4.cs`、`ParserProbe4.exe` | **🟢 这个还能跑**：给接口造 Emit 桩后 `ctor OK`，但 `Read` 内部要 Ninject `root` → 见 `docs/23` |
| 编译失败/仅看签名的中间产物 | `ParserProbe3.cs`（已删）、`Introspect2.cs/.exe`（已删）、`Sig.cs/.exe`（已删） | 仅用于看类型签名，已被 `ParserProbe4` 取代 |
| 早期 World 探针二进制 | `TecanProbe.exe`、`TecanProbe.dll` | 第 1 轮反射探针，同上 |

编译一次性探针的公用命令（本机只有 .NET 4.0，没有 dotnet SDK）：

```powershell
C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe /nologo /out:X.exe /r:System.dll /r:System.Core.dll X.cs
```

## 三之二、同族脚本（一次性，按族归档）

这些是审查/修复过程中成组跑过的脚本，**同族一次性**，留作追溯用：

| 族 | 文件 | 干什么 |
|---|---|---|
| `fixplacement_*.py`（11 个） | `fixplacement_allws` / `_baseline_worktable` / `_dupid` / `_dupimpact` / `_dupselect` / `_examples` / `_meshrefs` / `_overlapcheck` / `_p15diff` / `_scan` / `_stale` / `_templates` / `_verify` | 摆位修复期的逐项核对（`InternalID` 多副本选择、阵列展开、重叠检查、模板比对） |
| `fixmesh_*.py`（3 个，另 3 个见 §二） | `fixmesh_compare` / `fixmesh_probe1` / `fixmesh_x3d_compare` | 网格解码比对（含与 x3d 的尺寸对照） |
| `review_mesh_*.py`（8 个） | `review_mesh_bins` / `_compare` / `_legacy` / `_nrbf` / `_oor` / `_pick` / `_units` / `_x3d` | 审查员的独立解码器与逐项质疑（`_nrbf` 是 §二 里那个能复跑的） |
| `pdf_*.py`（2 个） | `pdf_wl_spec` / `pdf_worklist` | 从 FluentControl 手册 PDF 里抽 GWL 规格（p.386–388） |

## 四、数据文件

| 文件 | 说明 |
|---|---|
| `review_placement_templates.json`（288 KB） | 审查员抓的全部 `ArrangementTemplate` 副本，用于复算 |
| `review_placement_catalogue.json` | 目录侧（labware 类型/尺寸）快照 |
| `review_placement_claims.py` 等 `review_placement_*.py` | 当时逐条核对的脚本（一次性） |

---

## 五、读这个目录的正确顺序

1. 先看 `docs/22_status_snapshot.md`（现状）
2. 想知道**为什么**某个做法不行 → 查 §三 与 `docs/23_vendor_parser_wall.md`
3. 想复核某个数字 → 用 §二 的四个脚本
4. 只有在追历史时才读 §三 的一次性探针和 `FINDINGS_arm_axes.md`（🔴）
