# LabscriptAI-fluent

**用一句中文描述移液实验，得到 `FluentControl` 里那样的三维执行过程，并导出能进软件的 `.gwl`。**

![10 秒演示](media/demo_preview.gif)

▶ 完整 10 秒 720p：[media/demo_10s.mp4](media/demo_10s.mp4)
（前 5 秒是全流程延时全景，后 5 秒推进到吸液特写：8 根枪头吸满 100 µL，液面同步变化）

```
自然语言 ──core/nl.py──> IR ──core/expand.py──> 步骤序列 ──core/worklist.py──> .gwl
                                  └──core/stage.py──> 时间轴 + 浏览器 3D
```

> ### ⚠️ 关于数据来源，先读这一条
>
> 这个项目的几何、台面摆位、运动学、速度参数**全部来自 Tecan FluentControl 软件本体**——
> 不是手绘建模，这也是它能"和真机对得上"的唯一原因。
>
> **本仓库不包含任何 Tecan 原厂数据。** 原厂网格（317 件 `.xmsh`）、机械臂 `.x3d`、
> 台面 `.xwsp/.xcmp` 都是厂商资产，需要你在**自己已授权的安装**上用
> `tools/extract_assets.py` 在本地提取。
>
> 本仓库与 Tecan 无关，未经 Tecan 授权或背书。`Fluent`、`FluentControl` 是其各自所有者的商标。

---

## 你需要什么

| 你的情况 | 能做什么 |
|---|---|
| 只想看看是什么 | clone 后跑**合成演示场景**（不依赖原厂数据）：台面 + 载架 + 耗材 + 简化三臂，20 秒假协议 |
| 本机装了 FluentControl | 跑 `tools/extract_assets.py` 提取原厂数据，之后**全部功能**可用，包括满保真三维预演与碰撞门禁 |

## 快速开始

```bash
git clone <this-repo> && cd fluentai-ot
pip install -r requirements.txt

# ── 路线 A：没有原厂数据，先看合成演示 ──────────────────
python tools/make_demo_scene.py
python tools/serve_web.py                 # 打开 http://127.0.0.1:8791/

# ── 路线 B：本机有 FluentControl，要满保真 ──────────────
export FLUENT_META="C:/Program Files (x86)/Common Files/Tecan/Core/Recent/Data/meta"
export FLUENT_MESH_DB="C:/ProgramData/Tecan/VisionX/DataBase/SystemSpecific/Worktable/Meshes"
python tools/extract_assets.py            # 原厂网格 + 机械臂 → assets/

# 一句话 -> 全套产物（gwl 两套方言 + 动画 + 场景 + 校验报告）
python tools/one_shot.py "源板每孔 300 µL，从 QC_96 Well Flat 取 100 µL 到 QC_96 Well Flat_2 的 A1:H1，8 通道"

# 或者只要其中一件
python tools/nl2gwl.py   "从 QC_96 Well Flat 取 100 µL 到 QC_96 Well Flat_2 的 A1:H1，8 通道" --out out/demo.gwl
python tools/nl2anim.py  "源板每孔 250 µL，从 QC_96 Well Flat 取 100 µL 到 QC_96 Well Flat_2 的 A1:H1，8 通道"
python tools/serve_web.py                 # 浏览器里播

# 模板库（常见实验 9 条）
python tools/nl_template.py list
python tools/nl_template.py run serial_dilution --set levels=4 --set vol=50

# 总门禁：从零重建全部产物 + 跑完全部回归
python tools/run_all.py
```

Windows 上把 `export X=Y` 换成 `$env:X="Y"`，路径用反斜杠。以上命令在 PowerShell 与 bash 下都可用。

## 它是怎么做到"跟真机对得上"的

| 资产 | 出处 |
|---|---|
| 台面摆位 | `DataBase\SystemSpecific\Worktable\Workspaces\*.xwsp` → `.xcmp`/`.xsit`/`.xcon` 的 `PositionInParent`/`Orientation` |
| 耗材几何 | `...\VisionX\...\Meshes\*.xmsh`（Base64 → BinaryFormatter → Deflate → Mesh3D），317 件全部解码 |
| 机械臂 | `meta/<Arm>/*.x3d`，按 `X_AXIS > Y_AXIS > Z_AXIS > HEAD` 分层，MCA96 51 部件 / 146,043 面 |
| 臂配置 | `system.config` 的 `McaSetupConfiguration` / `LihaSetupConfiguration` / `CgaSetupConfiguration` |
| 速度曲线 | `system.config` 的 `TeMotionDriveConfiguration/<ReducedMovementData>`（`MaxSpeed`/`MaxAcceleration`），轴名由子元素 `IdSuffix` 证实 |
| 液面 | `.xcmp` 的 `CavityShapes`（如 96 孔板圆台 H=10.9 d0=6.58 d1=6.96）+ 二分反解高度 |
| GWL 格式 | 5 份历史样本 + 1 份厂商生产工作单（`tests/fixtures/vendor_SOP03.gwl`）逐字段对齐 |

台面摆位用独立解析器复算，446/446 节点最大偏差 **5.684e-14 mm**。

## 现在是什么状态

| 环节 | 状态 | 证据 |
|---|---|---|
| 台面摆位 | ✅ 软件数据 | 独立解析器复算 446/446 节点，最大偏差 5.684e-14 mm |
| 几何 | ✅ | 网格 317/317（4,562,806 面）；11 个 x3d 模块 |
| 三臂装配 | ✅ | MCA96 / LiHa / CGA，1979 节点 / 279,751 面 |
| 自然语言 | ✅ | 6 类句式（转移/稀释/分装/混匀/搬板/洗针）+ 多句组合；19/19 用例 |
| `.gwl` 格式 | ✅ | 与 6 份基准逐字段一致，两套方言都能读写 |
| 执行过程 → 动画 | ✅ | 嵌套四轴、真机梯形速度曲线、逐孔液面、混匀/洗针/搬板/丢头 |
| 碰撞 | ✅ | MuJoCo 逐帧刚体接触，`penetration = 0` |
| 三臂 X 落位 | ⏳ | 未定标（`--x0/--liha-x/--cga-x` 占位） |
| 面板相机标定 | ⏳ | 需要一次人工基准 |
| `.gwl` 真进软件 | ⏳ | 需要 GUI 里 Load Worklist 跑一次 |

> 待人工项的**具体操作步骤**见 [docs/17_acceptance.md](docs/17_acceptance.md)。

## 从零重建是验证过的

```bash
rm -rf out && mkdir out
python tools/run_all.py        # -> 46/46 通过
```

## 关键约定

- 单位 **mm**，**Z 向上**；X = 台面宽度方向，Y = 进深；台面 X 0..1979，Y 0..606.5，台面顶 Z=0
- 三臂共用**同一个龙门坐标系**，装配只差一个 X 平移（实测三臂 Y/Z 范围几乎一致）
- 8 通道 → LiHa，96 通道 → MCA96（按 `system.config` 自动选臂，锚点取该臂自己的模型）
- 多通道一步盖多孔：**展开按列切**，**工作单一步一条记录**（锚点孔 + tipmask）
- 混匀 / 洗针 / 搬板是 **Script 级动作，写不进 `.gwl`**，只进动画（写文件时会明确提示，不假装成功）
- 丢头动作按"**持有枪头的那条臂**"派发，不是按通道数猜

## 测试

```bash
python tools/run_all.py                  # 46 项总门禁（tools/ci.py 已转发到它）
python tools/test_pipeline.py            # 端到端 9 例
python tools/test_nl.py                  # 语言层 19 例（含 3 个非 pipetting）
python tools/test_determinism.py         # 重复构建一致性
python tools/check_mujoco.py             # 逐帧刚体穿模（penetration 必须 0）
python tools/check_motion_speed.py       # 三臂每轴 |Δ|×fps / v_max ≤ 1.05
python tools/check_animation.py          # 几何 + 速度子项
python tools/check_collisions.py         # 工具点穿越
python tools/check_types.py              # 耗材型号判定（.xcmp 优先）
python tools/check_gwl_conformance.py    # GWL 逐字段（基准 6 份）
python tools/test_gwl_read.py            # 厂商样例读取
python tools/test_gwl_dialect.py         # 索引方言输出
python tools/test_viewer.py              # 浏览器端（无头 Edge 断言）
python tools/acceptance.py               # 验收清单
```

## 目录

```
servers/fluent-mcp/core/   数据层与语义层（worktable / xmsh / x3d / nl / expand / stage / worklist / pipeline）
tools/                     命令行入口、资源提取与回归门禁
web/viewer.html            three.js 查看器（单文件，scene + timeline）
media/                     演示视频与预览图
templates/nl_library.json  自然语言模板库
tests/fixtures/            厂商样例（vendor_SOP03）+ 历史基准（refs/）
probe/                     逆向现场：探针源码与发现（含被证否的结论）
docs/                      文档
assets/                    原厂数据落点（**不随仓库分发**，由 extract_assets.py 生成）
out/                       产物（可清空，run_all 会重建）
```

## 文档索引

| 文档 | 内容 |
|---|---|
| [docs/HANDOFF.md](docs/HANDOFF.md) | **交接报告（先看这个）**：怎么用 / 数据来源 / 能与不能 / 待人工 |
| [docs/INDEX.md](docs/INDEX.md) | 文档索引（怎么读 + 状态标记） |
| [docs/22_status_snapshot.md](docs/22_status_snapshot.md) | **状态快照**：已闭环 / 已证否 / 待外部输入 |
| [probe/INDEX.md](probe/INDEX.md) | 逆向现场索引：哪些探针还活着、哪些结论已被推翻 |
| [docs/37_mujoco_collision_arm_dispatch.md](docs/37_mujoco_collision_arm_dispatch.md) | 用 MuJoCo 做碰撞门禁与三臂避让 |
| [docs/40_arm_dispatch_concurrent.md](docs/40_arm_dispatch_concurrent.md) | 三臂避让：并发窗口 + 真机限速 |
| [docs/39_model_fidelity.md](docs/39_model_fidelity.md) | 模型保真度：型号判定、代理几何、尺寸超差定性 |
| [docs/08_stage_timeline.md](docs/08_stage_timeline.md) | 执行过程 → 时间轴：两级运动、液面、混匀/洗针/搬板 |
| [docs/09_nl2gwl.md](docs/09_nl2gwl.md) | 自然语言 → IR → 展开 → `.gwl` |
| [docs/17_acceptance.md](docs/17_acceptance.md) | 验收清单 + 待人工操作步骤 |
| [docs/18_gwl_dialects.md](docs/18_gwl_dialects.md) | 两套 GWL 方言，与厂商生产样本对照 |
| [docs/19_nl_templates.md](docs/19_nl_templates.md) | 模板库 |
| [docs/15_multi_arm.md](docs/15_multi_arm.md) | 三臂装配与"同一龙门坐标系"的实测 |
| [docs/20_mcp_pipeline.md](docs/20_mcp_pipeline.md) / [docs/21_entry_unification.md](docs/21_entry_unification.md) | MCP/HTTP 入口统一、旧动画退役 |
| [docs/14_run_all.md](docs/14_run_all.md) | 一键复现与 X0 参数 |

## 诚实清单

这个项目**故意把没做到的事写在最显眼的地方**。

| 项 | 现状 |
|---|---|
| `.gwl` 结构 | ✅ 已与 6 份基准逐字段对齐；⏳ **尚未在 GUI 里真正 Load 一次**（GWL 只在 Run 时解析） |
| 三臂静姿态 X | ⏳ 推不出来（四条路都试过并留档），需要一帧仿真画面或一句"停在哪个槽位上方" |
| 面板相机 | ⏳ 未标定；轮廓 IoU 与亮度直方图两条路都已证否 |
| 碰撞检测 | ✅ MuJoCo 逐帧刚体接触（`tools/check_mujoco.py`）：三条时间轴 `penetration = 0`；修复前是 1402 / 2060 条、最大穿透 174.57 mm |
| 三臂避让 | ✅ 同一龙门上按 X 排布 + 停泊避让，最小间距 8 mm；非执行臂会主动让位 |
| 避让速度 | ✅ 并发窗口内按真机限速移动（改前固定 8 帧 = 超速 15~25 倍）；代价是解除横移压缩后帧数 662→967 / 962→1404 / 1245→1443，见 [docs/40](docs/40_arm_dispatch_concurrent.md) |
| 加减速曲线 | ✅ 真机梯形速度曲线，`tools/check_motion_speed.py` 门禁：三臂每轴 \|Δ\|×fps/v_max ≤ 1.05 |
| 取插深度 | ✅ 按 `.xcmp` 的 `ZBottom`/`ZMax` + 当前液面动态计算（不再是写死 15 mm） |
| 夹爪 | ✅ 指片按 `eccentricFingers.x3d` 的真实四段轮廓重建（悬臂/立筋/指体/橡胶夹持垫），闭合内距 85.5 mm 贴 SBS 板侧壁；板真正挂到 `cga_plateMount` 下随之搬运 |
| 96 通道丢头位 | ⚠️ 本台面**没有** 96 位丢头工位：96 头阵列包络 109.6×73.6 mm 塞不进 30×75 mm 槽口，动画如实停在槽口 z=155 |
| 混匀振幅 | ⚠️ 固定 ±2 mm：`.xlqc`/`.xscr` 里没有 mm 振幅字段，无数据来源 |
| 网格尺寸超差 | ⚠️ 14 个`envelope` 类（`.xcmp` 的 `Dimension` 是包络、网格只是其中一个子件），硬缩放会变形，保留 `mismatch` 并逐条定性，见 [docs/39](docs/39_model_fidelity.md) |
| 贴图 | ❌ 未解（`.xtx` 解出的多是 UI 面板图，价值低） |

## 使用与授权

- 本仓库**不提供开源许可证**，默认保留所有权利。想引用或复用请先开 issue 联系。
- 仓库内代码与文档为本项目作者所有；**Tecan 原厂数据不在本仓库内**，也不随任何发布物分发。
- 提取脚本只在你本机读取你自己已安装的软件数据，不上传、不外发。
- 本项目与 Tecan 无任何关联，未获其授权或背书。相关商标归其各自所有者。
