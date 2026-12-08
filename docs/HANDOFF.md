# 交接报告（第 98 轮）

**一句话**：自然语言 → 执行过程 → 3D 动画 / `.gwl` / `.xscr` / 设备脚本四条出口都已打通；
几何、摆位、相机全部来自 FluentControl 软件数据；颜色用的是一张**按面板亮度标定**的调色板
（软件材质色也提取出来了，但实测观感更差，见 §5）；
**本机可判定项 15/15、回归 39/39 全绿**。剩下的事项都需要软件界面里的一个事实（见 §7）。

---

## 1. 怎么用（三条命令）

```powershell
cd D:\RE\fluentai-ot

# ① 一句话出全套：gwl（两套方言）+ xscr 脚本 + 时间轴 + 3D 场景 + 一致性检查
python tools\one_shot.py "源板每孔 300 µL，从 QC_96 Well Flat 取 100 µL 到 QC_96 Well Flat_2 的 A1:H1，8 通道" --xscr

# ② 浏览器看动画（打开打印出来的 URL）
python tools\serve_web.py

# ③ CSV 工作单直接转（第二条输入路径，与软件产物逐行一致）
python tools\csv2gwl.py in.csv out.gwl --check tests\fixtures\refs\vendor_SOP03_loaded.gwl

# ④ 全部重建 + 全部回归（约 2 分钟）
python tools\run_all.py
```

模板（常见实验）：

```powershell
python tools\nl_template.py list
python tools\nl_template.py run serial_dilution --set levels=4 --set vol=50
```

---

## 2. 三段链路

```
自然语言 ──core/nl.py──> IR ──core/expand.py──> 步骤 ──core/worklist.py──> .gwl（≤8 通道）
   CSV  ──tools/csv2gwl.py──┘            └──tools/make_xscr.py──> .xscr（LoadWorklist）
                                          └──tools/make_xscr_devices.py──> .dev.xscr（Mca384*，>8 通道）
                                          └──core/stage.py──> 时间轴 ──> 浏览器 3D（软件机位 + 材质色）
```

| 段 | 入口 | 状态 |
|---|---|---|
| 自然语言 → IR | `nl.py`（6 类操作 + 多句 + 默认标注） | ✅ 17 例 |
| IR → 步骤 | `expand.py`（按列切分、按步换枪头、时长按速度算） | ✅ 9 例 |
| 步骤 → `.gwl` | `worklist.py`（两套方言，字段级一致） | ✅ 6 份基准 |
| CSV → `.gwl` | `csv2gwl.py`（第二条输入路径） | ✅ 与软件产物**逐行相同** |
| 步骤 → `.xscr` | `make_xscr.py`（最小替换，结构等价） | ✅ 12 项断言 |
| 步骤 → `.dev.xscr` | `make_xscr_devices.py`（`Mca384*`，96 通道/混匀的载体） | ✅ 8 项自检 |
| 步骤 → 动画 | `stage.py` + `scene_from_tree.py` | ✅ 几何/路径/规模三层 |
| GWL 语法 | `check_gwl_grammar.py`（按解析器报错文案） | ✅ 6 条规则 |
| 三件产物一致 | `check_artifacts.py`（耗材/工作区/引用/语义往返） | ✅ 4 项 |

---

## 3. 数据来自哪里（全部可复跑）

| 数据 | 文件 | 验证 |
|---|---|---|
| 台面摆位 | `.xwsp` → `.xcmp`/`.xsit`/`.xcon` | 446/446 节点，独立复算偏差 **5.684e-14 mm** |
| 耗材几何 | `.xmsh`（MS-NRBF + deflate） | 317/317，与独立解码器误差 **0** |
| 手臂几何/轴层级 | `meta\<Arm>\*.x3d` | 11 模块；MCA96 51 部件/146,043 面 |
| 工作台相机 | `.xscr` 的 `CameraView` | 浏览器默认视角已接入 |
| 移液参数 | `.xscr` 语句 | `AirgapSpeed=70`、`AirgapVolume=10`、`BlowoutAirgap=0` |
| 移液时长 | `.xlqc` 的速度公式 | 100 µL → 105 µL/s → 23 帧 |
| 取/丢枪头速度 | `system.config` | `SpeedGetDiTis=125`、`SpeedDropDiTis=250` |
| GWL 格式 | 6 份基准（含厂商生产件） | 逐字段一致；其中 `SOP03_WHT.gwl` **审计日志证明被软件 LoadWorklist 执行过**（2026-03-26） |
| 材质颜色 | `Mesh3D → Material3D → Color` | 317/317 网格、6552 部件、131 色全部解出（`out/mesh_colors.json`）；**默认不用**，原因见 §5 |
| 手臂颜色 | `.x3d` 的 `diffuseColor` | 0.9 亮灰 / 0.2 深色 / 0.57-0.67 蓝灰三档真值 |
| 96 通道写法 | 厂商脚本的 `Mca384*` 语句 | 语句类型/字段/适配器网格（12×8、间距 9）全部摸清 |

---

## 4. 能对齐 / 不能对齐

**能对齐**：几何、摆位、朝向（不镜像）、相机位置、色调分布、脚本结构、GWL 格式、液体参数、吸排与取丢时长。

**文件层确实拿不到**（每条都有 1–8 次带证据的否证，详见 `docs/27`）：

| 拿不到的 | 证据 |
|---|---|
| 三臂 X 安装位 | **9 条路**：drive 无 mm 原点、`ParkPosition` 是 Z、x3d 只有 2 个 Transform、`AxisOffset` 是 zOffsetProvider、审计/日志无坐标… |
| 横移/升降额定速度 | 20 个 `MaxSpeed` 全在 `ReducedMovementData`（降速模式） |
| 插入深度 `submergeDepth` | 符号变量，71 个脚本 0 处定义 |
| 面板 UI 缩放 | 脚本只存相机，不存 zoom/fov |
| ~~机架编号~~ | **已解决**：审计归档里 `Convert CSV to GWL` 的输入输出配对证明，索引方言的数字 = 方法的 labware id = 台面耗材次序 |
| 运行期解析结果 | GWL 只在 Run 时解析 |
| DI 组合根 | `World.Initialize()` / `Worklist.Read()` 都要主进程内图 |

---

## 5. 已知限制（含主动回退的）

| 项 | 现状 |
|---|---|
| **GWL 末尾签名** | 软件产的文件带 512 位十六进制签名；**代码级证据表明解析器不校验**（worklist 三程序集都不引用签名服务、parser 无 hash 逻辑），仍以一次真实加载为准 |
| ~~一个协议一个枪头盒~~ | **已解决**（第 83 轮）：同型号盒子声明进协议 + `_get_tips` 重试；顺带修了 `split_by_channels` 的 96 通道分组错误与 `chunk[:n]` 静默丢孔 |
| `UsableTips` 部分吸头 | 厂商 170 处全是 `All`，取值域无从证实 —— **不猜**，目前填 `All`（整板） |
| 设备脚本 `AvailableID` | 带模板机器的序列号 `2211011573`（本机 `SerialNumber.txt` 只有配置名）；默认沿用 + 每次警告，可用 `--available-id` 指定 |
| 高亮/选中色 | 属 UI 状态；我们按"每 guid 取主色"着色，饱和度色被平均掉（需按部件着色） |
| **颜色用哪套** | 默认 `group`（按面板亮度标定的调色板，TV≈0.79）；`--color-mode material` 用软件材质色，但众数聚合会选到黑色，实测 TV≈0.89、观感更差 |
| 色调量化指标 | `color_parity.py` 的 TV 区分力不足（最好 0.79 / 全灰 0.86），**不进回归**，只作参考 |
| 横移/升降节奏 | ~~固定帧数（6/8/6）~~ → **已解决（第 83 轮）**：帧数由真机梯形曲线决定，每帧每轴 `|Δ|×fps ≤ v_max`（`tools/check_motion_speed.py` 门禁）；三臂换臂改成并发窗口 + 逐帧 X 净空（见 `docs/40`） |
| 插入深度 | 常数 15 mm（`submergeDepth` 运行时才定） |
| 碰撞检测 | 只有路径 AABB 检查，无真实干涉计算 |
| 夹爪 | 开合与随动已画；耗材"挂到爪下"是等效做法 |

---

## 6. 39 项回归（`python tools\run_all.py`，约 3–5 分钟）

| 层 | 项 |
|---|---|
| **依赖** | **外部数据体检（11 项，缺失即停）** |
| 数据 | 装配树、指定台面、网格 317、尺寸逐轴 |
| 语义 | 语言 17 例、端到端 9 例、模板 7 条、确定性 4 项 |
| 格式 | GWL 逐字段、厂商样例读取、索引方言、**xscr 结构等价**、**设备脚本 8 项自检**、**GWL 语法 6 条**、**CSV→GWL 与软件逐行一致** |
| 表现 | 浏览器断言、渲染器自检、渲染参数 10 个、动画几何、路径碰撞、**每帧 arm 归属** |
| 入口 | MCP、一站式、CLI 冒烟 26 项、三件产物一致性、验收清单 |
| **入口(新)** | `gwl2anim`（已有 gwl -> 动画）、`xscr2anim`（脚本 -> 动画） |
| **自检** | **检查器 fail-closed（7 例）**：空文件/空树一律判失败 |

> 门禁抖动已定位并修掉：`serve_web.py` 原是单线程 `TCPServer`，1907 个网格请求排队导致偶发
> `meshErrors>0`；改为 `ThreadingTCPServer` 后恢复稳定。

---

## 7. 三件"只在界面里"的事：1 件已完成，2 件待续

> 第 124–130 轮已用 GUI 自动化直接操作 FluentControl（仿真），不再需要用户动手。
> 过程见 `docs/29_gui_session.md`。

| 事项 | 状态 | 证据 |
|---|---|---|
| **① 三臂静止 X** | ✅ **已完成** | `Run → Initialize Instrument` + 强制重初始化期间高频轮询 `Move Tool` 的 `labelPosX`：**MCA384=557.3、FCA(LiHa)=277.5、RGA(CGA)=940.5**（两次复现一致）。已写进 `nl2anim.py` / `protocol2anim.py` / `one_shot.py` 默认参数，原占位值 0/900/1500 作废 |
| ~~面板耗材编号~~ | ✅ 已由文件证据解决 | 审计归档里 `Convert CSV to GWL` 的输入输出配对证明：索引方言的数字 = 方法 labware id = 台面耗材次序 |
| **② 面板缩放/视野** | ✅ **比例已定标** | 打开方法后 Worktable 面板会渲染并浮出耗材标签；用三个标签反解：X 300 mm↔122 px、Y 96 mm↔39 px → **2.459 / 2.462 mm/px**（两轴一致），俯仰由 Z 位移反推 **el≈82°**。已固化为 `render.py --panel-view`；轮廓对齐 IoU 0.586（残差 6/−16 px） |
| **③ GWL / .xscr 真进软件** | ⏳ 未完成 | 路径已探明：`.gwl` **无文件关联**、`.xscr` 只有 InfoTip 扩展无 `shell\open\command`（实测双击/命令行均报"没有关联"）；`File → Open` 只认库内对象，`Database → Import` 只收 `.zeia`。只能在软件内**新建脚本粘贴内容**或建方法加 `Load Worklist` |

### 下一步（已明确，不需要用户输入）

- ②：把软件视图缩到能同时看到两块 96 孔板，量两块板中心像素间距；或开 `View → Show Bounding Boxes` 辅助认身份
- ③：在软件里新建一个脚本，把我们 `out/_dev_test.xscr` 的 XML 粘进去再 `Run`，看 InfoPad

## 8. 关键数字

```
台面 1080 Base Unit 1979 × 606.5 × 137 mm；槽距 25.0 mm
摆位 446 节点，偏差 5.684e-14 mm
网格 317 件，4,562,806 面
手臂 MCA96 51/146,043；LiHa 1476/10,346；CGA 352/1,728
场景 1979 节点 / 190,805 面；**1979/1979 节点带材质色**
  （1979 = 1975 + 4：第 39 轮给 4 个 MCA96 枪头盒实例补了 proxy 几何；
   面数按 out\scene_nl.json 的 mesh bin 头逐网格重算，旧文档的 247,063 面无法复现，已换成可复现口径）
颜色 317 网格 / 6552 部件 / 131 种（85% 灰白 + 少量米黄/黄/绿）
时长 单列 186 帧；整板 2352 帧（≈98 s @24fps）
耗时 one_shot 端到端 1.6–1.9 s；run_all 约 2 分钟
```

---

## 9. 110 轮里修掉的 14 类"不报错的错误"

这一类是本项目最关键的经验：**没有任何环节会主动报错**。

| # | 问题 | 现在的守卫 |
|---|---|---|
| 1 | 取枪头悬在 173 mm 从不下探 | `check_animation` |
| 2 | 手臂贴台面横飞穿过 3 个耗材 | `check_collisions` |
| 3 | `--dist` 参数被静默忽略 | `test_render_params` |
| 4 | 非法孔位 `I1` 被换成 `A1` | `test_nl` 非法孔位用例 |
| 5 | IR 形状不兼容 → 0 步 0 帧 | `test_one_shot` 互操作断言 |
| 6 | 脚本绑的工作区 ≠ 工作单的耗材台面 | `check_artifacts` |
| 7 | 负体积 `-50 µL` 被当成 `+50` | `test_nl` 负体积用例 |
| 8 | 四段长句里"梯度稀释"被吃掉 | `test_nl` 四段长句用例 + 多动作提示 |
| 9 | `split_by_channels` 让 96 通道永远"枪头不够"，且 `chunk[:n]` 静默丢孔 | `test_pipeline` 枪头用例 + 分组用例 |
| 10 | `guess_type` 在只有 1 个候选时越界（9 个枪头盒推断失败） | 111 个实例全量推断 |
| 11 | `csv2gwl --no-wash` 违反"每段 A/D 须以 F/W 终止" | `check_gwl_grammar` |
| 12 | 设备脚本带着**模板机器的序列号** | `--available-id` + 每次警告 + 自检断言 |
| 13 | 颜色接线是**死代码**（字典字面量后写键覆盖） | `color_src` 字段 + 场景颜色门禁 |
| 14 | 检查器对**空输入报通过**（空工作单语法 PASS、SKIP 算过） | `test_checker_failclosed.py`（7 例） |

**共同点**：格式对、帧数对、校验过，但结果是错的。唯一的防线是**为每条"看起来对"的东西配断言**。

---

## 10. 如果只读一份文档

`docs/INDEX.md`（26 篇怎么读 + 状态标记：🟢 有效 / 🟡 部分过期 / 🔴 已作废）。
