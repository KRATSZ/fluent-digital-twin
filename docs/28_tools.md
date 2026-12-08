# 工具一览（53 个）

按用途分组。每个工具都可以 `python tools\<名字>.py --help` 看参数。

## 入口 / 一条命令

| 工具 | 作用 |
|---|---|
| `one_shot` | 一句话 -> 全部产物：IR + .gwl（两套方言）+ 时间轴 + 3D 场景 + 校验报告。 |
| `nl2gwl` | 自然语言 -> IR -> .gwl（端到端）。 |
| `nl2anim` | 一句话 -> .gwl -> 轨迹 -> 浏览器场景（端到端，一条命令）。 |
| `nl_template` | 自然语言模板库：列出 / 渲染 / 一键跑成 .gwl 与轨迹。 |
| `demo_templates` | 一句话 -> 实验：把「自然语言模板库」跑成一条命令。 |
| `protocol2anim` | IR(JSON) -> 时间轴 + 场景，不经过自然语言。 |
| `gwl2anim` | 把一个**已经存在的** `.gwl` 工作单变成 3D 动画（执行过程 → 动画）。 |
| `xscr2anim` | 把软件里的 `.xscr` 脚本变成 3D 动画（执行过程 → 动画）。 |

## 导出 / 格式

| 工具 | 作用 |
|---|---|
| `csv2gwl` | CSV 工作单 → GWL（索引方言）。 |
| `gwl_dialect` | 把我们的 GWL（名字+孔序号方言）转成厂商形状（索引+孔名方言）。 |
| `make_xscr` | 生成 `.xscr`（软件可打开的脚本）：基于厂商参考脚本做**最小替换**。 |
| `make_xscr_devices` | 从 IR 生成**设备直连**的 `.xscr`（`Mca384*` 语句），用于工作单表达不了的动作。 |
| `rack_map` | 给"索引方言"用的机架编号**候选表**（不猜，只列候选）。 |
| `check_gwl_conformance` | GWL 格式一致性检查：拿"早期已被软件接受过"的样本当基准，比对新生成的文件。 |
| `check_gwl_grammar` | 按**软件解析器自己的报错文案**校验 GWL 语法。 |
| `check_artifacts` | 三件产物的一致性检查：`.gwl` + `.xscr` + 装配树（台面）必须相互对得上。 |

## 软件数据 읽기

| 工具 | 作用 |
|---|---|
| `instrument_config` | 读 `system.config`（仪器配置）：按模块列出配置与参数。 |
| `liquidclass_info` | 提取液体类别（`.xlqc`）里的移液运动参数。 |
| `mesh_colors` | 从 `.xmsh` 里提取**每个网格部件的材质颜色**（ARGB）。 |
| `texture_palette` | 提取工作台贴图（`.xtx`）里的位图与平均色。 |
| `xscr_info` | 读软件自己的脚本（`.xscr`）并打印里面可用的信息。 |
| `component_index` | Index every worktable component (.xcmp): name, group, di |

## 场景 / 渲染

| 工具 | 作用 |
|---|---|
| `scene_from_tree` | out/wt_tree.json  ->  scene JSON for tools/render.py (an |
| `scene_camera` | 把软件脚本（`.xscr`）里的工作台相机写进场景 JSON，让查看器默认就用这个视角。 |
| `render` | Software rasterizer for Tecan worktable scenes (numpy z- |
| `make_views` | 整机多视图对照图（给"第一步：整机渲染确认"用）。 |
| `make_strip` | 把一次协议的关键帧渲成一张连续图（contact sheet）。 |
| `serve_web` | Serve the project directory so web/viewer.html can fetch |
| `color_parity` | 和软件 Worktable 面板做"色调一致性"量化对比。 |
| `fit_panel_camera` | Fit our camera to the FluentControl Worktable panel scre |
| `x3d_quick` | Quick X3D -> OBJ + scene.json builder (temporary helper; |
| `check_scene_colors` | 断言场景节点带材质色（防止颜色数据缺失时**无声退回默认灰**）。 |

## 检查 / 门禁

| 工具 | 作用 |
|---|---|
| `check_deps` | 外部依赖体检：软件数据是否都在（换机器先跑这个） |
| `run_all` | 一条命令重建全部产物并跑完全部回归。 |
| `acceptance` | 验收清单：把"和软件一模一样"拆成一条条可判定项。 |
| `ci` | 旧的总门禁入口，现已**改为转发** `tools/run_all.py`。 |
| `check_animation` | 动画正确性检查：每一帧的吸头，是否真的落在它该在的耗材里。 |
| `check_collisions` | 碰撞检查：吸头在两点之间移动时，会不会从别的耗材里穿过去。 |
| `check_bounds` | Axis-wise sanity check: decoded mesh extents vs declared |
| `check_types` | 型号判定体检：台面上每个耗材实例，按外形贴合到目录型号，打印残差。 |
| `clean_out` | 清理 out/ 里的中间产物，只留**核心产物**与**交付图**。 |

## 回归测试

| 工具 | 作用 |
|---|---|
| `test_nl` | NL -> IR -> .gwl 回归用例（每句都必须解析出预期操作，且 GWL 能被重新解析）。 |
| `test_pipeline` | 端到端回归：一句话 → IR → .gwl → 回读 → 轨迹，以及真台面协议 → 轨迹。 |
| `test_one_shot` | 一站式入口的冒烟回归：一句话必须能产出 gwl + 时间轴 + 场景，且校验/文件一致。 |
| `test_gwl_read` | GWL 读取回归：厂商自己生成的 worklist 必须能被我们读通。 |
| `test_gwl_dialect` | 索引方言输出回归：把我们的 gwl 转成厂商形状后，**字段"非空模式"必须与厂商文件一致**。 |
| `test_xscr` | `.xscr` 生成的结构回归。 |
| `test_determinism` | 状态卫生回归：同一进程里重复构建必须得到**完全一样**的结果。 |
| `test_mcp_preview` | MCP 场景工具的回归：必须走新管线（stage + scene_from_tree），不能再退回旧播放器。 |
| `test_render` | Self-checks for tools/render.py (the ones the third-part |
| `test_render_params` | 渲染器"参数是否真的生效"的体检。 |
| `test_viewer` | 浏览器端回归：用无头 Edge 读 viewer.html 的 `?selftest=1` 摘要并断言。 |
| `test_tool_clis` | 工具链 CLI 冒烟：每个命令行工具至少能被调用、`--help` 能出、关键路径能跑完。 |
| `test_csv2gwl` | `csv2gwl.py` 的回归：用审计归档里软件自己的 CSV→GWL 那一对做**逐行比对**。 |

