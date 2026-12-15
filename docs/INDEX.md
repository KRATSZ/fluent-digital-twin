# docs/ 索引（26 篇怎么读）

**只想起步**：看 **`HANDOFF.md`（交接报告，74 轮结论一页）** → `22_status_snapshot.md`（现状）→ `README.md`（怎么跑）→ `probe/INDEX.md`（哪些结论已作废）。

---

## 一、现状与路线（先看这几篇）

| 文档 | 一句话 | 状态 |
|---|---|---|
| `28_tools.md` | **工具一览**：53 个工具按用途分组，每个一句作用 |
| `HANDOFF.md` | **交接报告（先看这个）**：怎么用、数据来源、能与不能、待人工三件事 |
| `27_information_boundary.md` | **信息边界**：哪些数据在文件里、哪些只在运行时（穷举结果） |
| `22_status_snapshot.md` | **状态快照**：17 条已闭环（带复跑命令）、8+ 条已证否、3 项待外部输入 | 🟢 最新 |
| `05_roadmap_full_machine.md` | 路线图 + 逐轮记录（§6.x，每轮一条） | 🟢 全量历史 |
| `17_acceptance.md` | 验收清单：本机可判定 14 项 + 待人工 3 项的具体操作 | 🟢 最新 |
| `04_lod_and_size_budget.md` | 早期 LOD 与体积方案 | 🔴 **已作废**（LOD 网格已删） |
| `06_step1_render.md` | 第一步整机渲染的记录 | 🟡 相机在 §38 修过，图见 `out/machine_sheet.png` |

## 二、逆向：数据从哪来

| 文档 | 内容 |
|---|---|
| `01_architecture.md` | 总体架构与数据流 |
| （`probe/FINDINGS_mesh_library.md`） | 网格库全量调查：317 件、截断件、单位混用 |
| （`probe/FINDINGS_worktable_placement.md`） | 摆位求值链 `xwsp→xcmp→xsit→xcon` |
| `12_labware_types.md` | 耗材类型目录与尺寸拟合（20/43 贴合） |

## 三、自然语言 → 执行过程

| 文档 | 内容 |
|---|---|
| `09_nl2gwl.md` | 句式表、修饰、**为什么混匀/搬板/洗针写不进 .gwl** |
| `19_nl_templates.md` | 模板库（7 条）与 lint 判据 |
| `25_one_shot.md` | 一站式入口：一句话出全套产物 |

## 四、执行过程 → 动画

| 文档 | 内容 |
|---|---|
| `08_stage_timeline.md` | 时间轴：两级运动、液面、safe-Z、取枪头下探、搬板跟随 |
| `07_web_viewer.md` | 浏览器查看器（three.js） |
| `24_viewer_test.md` | 浏览器端断言（`?selftest=1` + 无头 Edge） |
| `15_multi_arm.md` | 三臂装配、同一龙门坐标系的实测、三个 X0 占位 |
| `16_color_parity.md` | 色调一致性尝试（**含被证否的路线**） |

## 五、导出 .gwl

| 文档 | 内容 |
|---|---|
| `13_gwl_conformance.md` | 与基准样本逐字段对齐的检查器 |
| `18_gwl_dialects.md` | 两套方言（名字+孔序号 / 索引+孔名）+ 厂商生产样本对照 |
| `23_vendor_parser_wall.md` | 用厂商解析器验 GWL：**走到墙前**（Read 内部要 Ninject） |

## 六、工程与入口

| 文档 | 内容 |
|---|---|
| `14_run_all.md` | 一键复现与 X0 参数 |
| （`tools/test_tool_clis.py`） | 工具链 CLI 冒烟：20 个命令入口逐个验 |
| `11_pipeline_test.md` | 端到端测试（8 例） |
| `10_nl2anim.md` | 一句话 → 动画的入口 |
| `20_mcp_pipeline.md` | MCP 场景工具接回新管线 |
| `32_pytecanfluent_integration.md` | 接入 pyTecanFluent：上游表/样本/legacy 方言/映射覆盖率/两条实验级语义 |
| `35_fix_log.md` | 语义护栏修复记录（误放 50%→0、静默改写 9→0，逐条改法 + 复跑命令） |
| `39_model_fidelity.md` | 模型/动作保真度（第 39 轮）：14 个网格超差逐个定性、型号判定改用 `.xcmp`（20/43→43/43）、MCA96 枪头盒 proxy 几何、废液槽挖空后下探 71.7、运动压缩逐段记账、96 通道端到端、夹爪 `CenterOffset` 结论、混匀/洗针落点 |
| `40_arm_dispatch_concurrent.md` | **三臂避让改成并发窗口 + 真机限速**（第 83 轮）：固定 8 帧瞬移 → 梯形曲线铺进「别的臂不钉在作业位」的帧、两条臂并发 + 逐帧 X 净空、窗口不够就延长帧并记账；含三臂每轴 `max |Δ|×fps / v_max` 改前改后对照（全部 ≤ 1.05）、帧数拆解、新增字段 |
| `21_entry_unification.md` | `core/pipeline.py` 成为唯一入口，旧动画退役 |
| `02_quickstart.md` | 早期上手步骤（命令以 `README.md` 为准） |
| `03_template_method_setup.md` | 在软件里建 Worklist 模板 |
| `42_sim_control_bridge.md` | 一句中文操作 FluentControl 的桥接层：profile、证据和自检 |
| `43_real_instrument_onboarding.md` | 真机接入清单：载体、台面 JSON、real 模式与最小实跑 |

---

## 读文档的三条规矩

1. **先看状态标记**：🟢 有效 / 🟡 部分过期 / 🔴 已作废。标 🔴 的只作历史，别引用数字。
2. **任何数字都要能复跑**。快照里每条闭环项都带命令；跑不出来说明文档过期了，以代码为准。
3. **被证否的路线也是资产**。`22_status_snapshot.md` §二 与 `probe/INDEX.md` 记了 10 条死路，
   它们省掉的时间比成功经验更多。
