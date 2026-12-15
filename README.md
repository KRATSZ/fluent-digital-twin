# fluent-digital-twin

**一句中文描述移液实验 → 得到 FluentControl 里那样的三维执行过程 → 导出能进软件的 `.gwl`。**

![演示](media/demo_preview.gif)

▶ [10 秒 720p 完整演示](media/demo_10s.mp4)（前 5 秒全流程全景，后 5 秒推进到吸液特写）

```
自然语言 → IR → 步骤序列 → .gwl（两套方言）
              └→ 时间轴 + 浏览器 3D（四轴嵌套 / 梯形速度 / 双液面）
```

> **⚠️ 原厂数据不在本仓库内。**
> 几何、台面摆位、运动学、速度参数全部来自 Tecan FluentControl 本体（这也是它能"和真机对得上"的唯一原因），
> 但那些是厂商资产。你需要在自己已授权的安装上用 `tools/extract_assets.py` 本地提取。
> 本仓库与 Tecan 无关联、未获授权或背书。

## 跑起来

```bash
pip install -r requirements.txt

# 没有原厂数据也能看（合成场景：台面 + 载架 + 耗材 + 简化三臂，534 帧演示协议）
python tools/make_demo_scene.py
python tools/serve_web.py            # 打开 http://127.0.0.1:8791/

# 本机装了 FluentControl，要满保真
export FLUENT_META="C:/Program Files (x86)/Common Files/Tecan/Core/Recent/Data/meta"
export FLUENT_MESH_DB="C:/ProgramData/Tecan/VisionX/DataBase/SystemSpecific/Worktable/Meshes"
python tools/extract_assets.py

# 一句话 → 全套产物
python tools/one_shot.py "源板每孔 300 µL，从 QC_96 Well Flat 取 100 µL 到 QC_96 Well Flat_2 的 A1:H1，8 通道"
```

Windows 把 `export` 换成 `$env:`。提取不到原厂数据时，相关门禁会**报"缺失"而不是崩**，提示里直接写着该设哪个变量。

## 一句中文操作 FluentControl（桥接层）

这一层需要本机安装 FluentControl，并在你自己的安装里建好一个带 `Load Worklist` +
`Execute Worklist` 的载体方法。原厂数据、工作区 JSON 和方法模板不随仓库分发。
当前只在 FluentControl 3.7.12 的仿真模式里验证过，真机尚未验收。

1. 按 [03_template_method_setup.md](docs/03_template_method_setup.md) 建一次载体方法，再按
   [43_real_instrument_onboarding.md](docs/43_real_instrument_onboarding.md) 核对真机设置。
2. 导出你的工作区 JSON，复制 `tools/fluent_bridge/profiles.example.json` 为
   `profiles.local.json`，填写 `deck` 和 `method`。
3. 运行：

```powershell
python tools\fluent_run.py "从 YOUR_SOURCE[001] 取 25 µL 到 YOUR_DEST[001] 的 A1，1 通道" --profile my_fluent
python tools\fluent_run.py "..." --profile my_fluent --dry-run
python tools\fluent_run.py "..." --profile my_fluent --mode real
```

仿真模式会按需自动启动 FluentControl，结束后回到 EditMode；真机模式要求软件已经启动并切到 real。
每次运行在 `out/fluent_bridge/<时间戳>/` 留下审计和证据。配置、流程和自检命令见
[42_sim_control_bridge.md](docs/42_sim_control_bridge.md)。

## 能做什么，不能做什么

**能做**：台面摆位（独立解析器复算 446 节点，偏差 5.7e-14 mm）· 317 件耗材几何 · 三臂四轴嵌套 · 真机梯形加减速（`system.config` 的 `MaxSpeed`/`MaxAcceleration`）· 逐孔液面（`.xcmp` 的 `CavityShapes` 二分反解）· 混匀/洗针/搬板/丢头 · 两套 `.gwl` 方言读写 · MuJoCo 逐帧碰撞门禁（`penetration = 0`）。

**不能做 / 不确定**（详见 [README 诚实清单](docs/22_status_snapshot.md)）：

- 三臂静止姿态 X 推不出来（四条路都试过并留档），现在是占位参数
- 面板相机未标定
- 本台面**没有 96 位丢头工位**（96 头包络 109.6×73.6 塞不进 30×75 槽口），动画如实停在槽口
- 混匀振幅固定 ±2 mm（`.xlqc` 里没有 mm 振幅字段）
- 14 个网格尺寸超差属 `envelope` 类，硬缩放会变形，保留原样并逐条定性

## 验证

```bash
python tools/run_all.py     # 47 项总门禁
```

含 MuJoCo 穿模、三臂速度限值（每轴 `|Δ|×fps/v_max ≤ 1.05`）、GWL 逐字段、型号判定 43/43、浏览器断言。

## 结构

```
servers/fluent-mcp/core/   数据层与语义层（worktable / xmsh / x3d / nl / expand / stage / worklist）
tools/                     命令行、资源提取、全部回归门禁
tools/fluent_bridge/       一句中文操作 FluentControl 的桥接层
web/viewer.html            单文件 three.js 查看器
media/                     演示视频
assets/                    原厂数据落点（不随仓库分发）
probe/                     逆向现场：探针与发现（含被证否的结论）
docs/                      47 篇设计与实测记录
```

## 文档

| 想看 | 去哪 |
|---|---|
| 交接与全局 | [docs/HANDOFF.md](docs/HANDOFF.md) · [docs/22_status_snapshot.md](docs/22_status_snapshot.md) |
| 数据怎么解出来的 | [docs/01_architecture.md](docs/01_architecture.md) · [docs/37](docs/37_mujoco_collision_arm_dispatch.md) · [docs/40](docs/40_arm_dispatch_concurrent.md) |
| 自然语言与 GWL | [docs/09_nl2gwl.md](docs/09_nl2gwl.md) · [docs/18_gwl_dialects.md](docs/18_gwl_dialects.md) |
| FluentControl 桥接与真机接入 | [docs/42](docs/42_sim_control_bridge.md) · [docs/43](docs/43_real_instrument_onboarding.md) |
| 动画与运动学 | [docs/08_stage_timeline.md](docs/08_stage_timeline.md) · [docs/39_model_fidelity.md](docs/39_model_fidelity.md) |
| 全部索引 | [docs/INDEX.md](docs/INDEX.md) · [probe/INDEX.md](probe/INDEX.md) |

## 授权

MIT License，见 [LICENSE](LICENSE)。

第三方组件和参考资产见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
