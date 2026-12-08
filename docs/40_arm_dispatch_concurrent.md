# 三臂避让：从「固定 8 帧瞬移」改成「并发窗口 + 真机限速」

> 这一层解决的是「动画看起来在动、HUD 也显示了真机速度，但那 8 帧根本不可能发生」。
> 改的是 `servers/fluent-mcp/core/stage.py: dispatch_arms`（+ `build()` 的帧号重映射）。

## 一、实测到的问题

旧实现在换臂时用**固定 8 帧**（`ARM_RAMP`）把「让位 + 进场」两个位移一起走完。
`out/timeline_nl.json` 开头（改前）：

```
f0  liha.x=458.2   f1 585.8   f2 766.3   f3 973.2   f4 1180.2   f5 1360.7   f6 1488.3   f7 1536.8
```

8 帧走 1078 mm = **3064 ~ 4966 mm/s**，而 `LIHA:1/DRIVE:X` 的 `v_max` 只有 **200 mm/s**
→ 超限 **15~25 倍**。全时间轴按判据 `|Δ| × fps > v_max × 1.05` 统计：

| 产物 | 改前帧数 | 改前「帧-轴」超限数 |
|---|---|---|
| `timeline_nl.json` | 662 | **183** |
| `timeline_demo_full.json` | 962 | 220 |
| `timeline_mca96.json` | 1245 | 169 |

真机不可能 0.3 秒横穿台面。

## 二、算法（`dispatch_arms`）

### 1) 先钉住「谁必须待在哪儿」，剩下的帧才是窗口

- **作业帧（pinned）**：`frames[i].arm == A` 的帧，A 的吸头锚点**必须**等于该帧的
  `tx/ty/tz`（协议要求它就在那儿吸/排/取放头）。
- **窗口**：其余帧。判据是「**该臂在这段里自身不需要移动**」，不是「位置是否相等」——
  `stage.build()` 里 `hold` 帧、`tip_ops` 的 3 帧触底、`mix` 的往复都落在作业帧里，
  本来就动不了；真正的空档是**别的臂在作业、这条臂没事干**的那段。
- **换臂过渡帧（`dispatch_hold`）**：需要延长时插进来的帧，`arm=None` + `dispatch_hold=True`。
  它们不属于任何一条臂的作业路径（上一段做完了、下一段还没开始），所以调度器把它们
  当空闲帧。若不这样标，上一条臂的「让位窗口」恒等于 0（那段被算进它自己的作业帧）。

### 2) 每段位移用真机梯形曲线铺进窗口

对每个「需要移动的臂 + 轴」，用同文件里的 `trap_profile / trap_state`：

```
窗口时长 T = n / fps
真机最快曲线 p = trap_profile(d, v_max, a_max)
  p.t_total > T + eps        -> 窗口不够：返回 None，**不许压缩**，改去延长窗口
  p.t_total < T - eps        -> 窗口富裕：解 d/v + v/a = T 的较小根，降巡航速度铺满
                                  （同样 a_max，只是不跑到 v_max：更慢、更安全）
  否则                        -> 直接采样
```

`n`（该段要几帧）= 各轴 `ceil(t_total*fps)` 取最大；X/Y/Z **同时动、各算各的**，
所以每个轴都不会超自己的 `v_max / a_max`。采样点落在窗口上，最后一个采样点强制 = 目标位姿。

### 3) 三种位移需求

| 类型 | 从 → 到 | 窗口 |
|---|---|---|
| `entry` | 停泊姿态 → 该臂下一段首帧姿态 | 该段之前的空闲帧；**贴着截止帧收尾**（越晚越安全，先让别人走） |
| `relocate` | 上一段末帧姿态 → 下一段首帧姿态 | 两段之间；**贴着起点出发**（越早让开越好） |
| `exit` | 最后一段末帧姿态 → 停泊姿态 | 末帧之后到「别的臂最早开工帧」之间 |

窗口里只能铺在「别的臂没被钉住」的连续段上（`_segments`）；一段空闲都没有 → 窗口退化
→ 触发延长。修 `liha` 从 277 飞到 1536 这种「必须横穿另一条臂作业区」的协议就靠这条：
进场必须等对方让开，不能硬挤。

### 4) 窗口不够 → 延长帧，并记账

在**截止帧之后**插 `k` 帧（`k = need - avail`，同一边界上多段需求取最大缺口），然后
整体重规划。插帧把后面所有帧号后移，所以 `events / tip_ops / liquid_ops / moves /
motion_clips` 都要按同一套 `(at, k)` 顺序重放一次（`_shift_rec`；`events` 在
`dispatch_arms` 内部挪，其余三张表由 `build()` 挪）。每次延长都写一条
`timeline.motion_clips[] = {reason: "arm_dispatch", arm, kind, f0, f1, n_theory, n,
ratio, d, inserted, hold_frames}`。

### 5) 逐帧净空校验（并发的前提）

两条臂**可能同时在动**，所以每一帧都要校验：`X_AXIS` 层在 Y/Z 上整幅覆盖（见
`docs/37` §三 的实测范围），所以「X 区间不重叠」就是不重叠的充要条件：

```
box(A) = [x_A + ARM_X_OFF[A] - ARM_X_HW[A], x_A + ARM_X_OFF[A] + ARM_X_HW[A]]
每一帧、每一对臂：两个 box 之间必须 ≥ ARM_GAP (8 mm)
```

任何一帧不过 → 把**进场**的那条臂整体再往后推（继续插帧），不硬塞；推不动/排不出来
就原样写进 `arm_conflict`（不静默）。

### 6) 停泊位与 X 顺序没动

打分口径保持老实现：① 能不延长就不延长；② **停泊位离各自归零位越近越好**。
所以三个产物的 `park / order` 与改前**逐字段相同**（只有 `demo_full` 的帧数变了）：

| 产物 | order | park (mca96 / liha / cga) | gap_min |
|---|---|---|---|
| `timeline_nl.json` | `mca96 < liha < cga` | 222.28 / 409.73 / 1819.1 | 8.00 |
| `timeline_demo_full.json` | `mca96 < liha < cga` | 222.28 / 409.73 / 1671.35 | 8.00 |
| `timeline_mca96.json` | `liha < mca96 < cga` | 554.85 / 277.5 / 1870.55 | 8.00 |

`arm_conflict = []`，MuJoCo `penetration = 0`。

## 三、为什么帧数变了（这条必须讲清楚）

「避让并发」本身几乎不加帧：`timeline_nl` / `timeline_mca96` **一帧没加**，
`timeline_demo_full` 加了 152 帧（真机需要的时间，见下）。

帧数增长的**大部分来自另一件事**：为了让「每帧每轴 ≤ `v_max`」在**整条时间轴**上都成立，
把 `MOTION_N_MAX` 的默认值从 90 改成**不压缩**。原来横移最长的一段（1190 mm / 120 mm/s）
按真机要 249 帧，被压成 90 帧 = **2.77 倍速**，`HUD` 上就是「v/v_max = 277%」。
物理上 90 帧走不完 1190 mm，所以这两条要求（不留超限 + 不加帧）在数学上不可兼得：
要真机限速就得给时间。

| 产物 | 改前 | 改后 | 拆解 |
|---|---|---|---|
| `timeline_nl.json` | 662 | **967** | +305 = 解除两段横移压缩（249/90、236/90）；避让 +0 |
| `timeline_demo_full.json` | 962 | **1404** | +290 = 解除两段横移压缩（249/90、221/90）；**+152 = 换臂避让** |
| `timeline_mca96.json` | 1245 | **1443** | +198 = 解除两段横移压缩（105/90、273/90）；避让 +0 |

### 那 152 帧是怎么来的（`demo_full` 的 liha → cga 换手）

改前：`f723..f730` liha 用 8 帧从 1536.75 冲到 409.73，紧接着 `f731..738` cga 用 8 帧
从 1671.35 冲到 609.23。改后这两段合成**一段并发窗口**（`f1013..f1164`）：

| 臂 | 类型 | 帧区间 | 时长 | 位移 | 真机需要 | 帧里「另一条臂完全不动」的帧数 |
|---|---|---|---|---|---|---|
| `liha` | exit | 1013–1164 | 6.33 s | 1129.66 mm | 152 帧 | 8 |
| `cga` | entry | 1021–1164 | 6.00 s | 1127.41 mm | 144 帧 | 0 |

**为什么不能塞进停留窗口**：`timeline_demo_full` 里识别到的停留窗口一共 7 段
（`liha` 3/4/3/4 帧、`cga` 6/5/5 帧，最长 **6 帧**；`timeline_mca96` 最长 8 帧），
8 帧最多覆盖 `8 × 200/24 = 67 mm`，而这次换手两条臂各要走近 1130 mm —— 停留窗口只能
覆盖 **~6%**。所以「避让臂的移动全部安排在另一条臂的停留帧里」在物理上不可能；
能做到的是**两条臂并发移动 + 逐帧校验净空**（实测这段窗口里最小 X 净空 8.00 mm，
中段涨到 ~74 mm，因为后面那条臂走得更多，间距只会变大）。

### 为什么第一次换臂不需要「预滚」

时间轴 `f0` 就是作业位（取头/归位发生在时间轴之前，不在本时间轴的帧范围内）。
旧实现那 8 帧进场斜坡是把 `t < 0` 的移动硬塞进 `f0..f7` —— 纯属装置。
现在 `pinned` 段从 `f0` 开始，**不生成 entry 需求**：帧数不变，瞬移也消失了。
（`demo_full` 的 `cga` 首段不在 `f0`，所以它有真的 entry 需求。）

## 四、改前/改后速度对照（判据 `max |Δ| × fps / v_max`，全部必须 ≤ 1.05）

| 产物 | 臂 | 轴 | v_max | 改前 max mm/s（比值） | 改后 max mm/s（比值） |
|---|---|---|---|---|---|
| `timeline_nl` | liha | x | 200 | 4965.84（**24.83**） | 199.92（1.000） |
| `timeline_nl` | liha | y | 120 | 106.80（0.89） | 38.64（0.322） |
| `timeline_nl` | liha | z | 90 | 292.56（**3.25**） | 89.76（0.997） |
| `timeline_demo_full` | liha | x | 200 | 4965.84（**24.83**） | 199.92（1.000） |
| `timeline_demo_full` | liha | z | 90 | 337.44（**3.75**） | 89.76（0.997） |
| `timeline_demo_full` | cga | x | 200 | 4680.00（**23.40**） | 199.20（0.996） |
| `timeline_demo_full` | cga | y | 140 | 1651.20（**11.79**） | 138.96（0.993） |
| `timeline_demo_full` | cga | z | 120 | 340.32（**2.84**） | 117.12（0.976） |
| `timeline_mca96` | mca96 | x | 180 | 421.44（**2.34**） | 159.84（0.888） |
| `timeline_mca96` | mca96 | y | 100 | 115.92（**1.16**） | 99.36（0.994） |
| `timeline_mca96` | mca96 | z | 30 | 245.04（**8.17**） | 30.00（1.000） |

其余「帧-轴」组合改前改后都是 0（该臂在这些协议里不动）。可复跑：

```powershell
python tools\check_motion_speed.py out\timeline_nl.json out\timeline_demo_full.json out\timeline_mca96.json
```

## 五、新增字段（只增不改）

| 位置 | 字段 | 含义 |
|---|---|---|
| `frames[i].arms[k]` | `v` | **该臂自己**当帧的速度标量 mm/s（锚点位姿逐帧位移 × fps）。换臂窗口里两条臂都在动，各自有值 |
| `frames[i]` | `dispatch_hold` | 该帧是「换臂过渡帧」（`arm=None`，谁都不在执行某一步）；`arm` 为 `null` |
| `arm_dispatch` | `ramp_mode` | 固定 `"concurrent_window"`，说明 `ramp` 已不再是「固定帧数」 |
| `arm_dispatch` | `inserts` | `[[at, k], …]`：插帧位置与帧数（按此顺序重放可对齐其它表的帧号） |
| `arm_dispatch` | `extend_frames` | 一共延长了多少帧 |
| `arm_dispatch` | `windows` | 每段换位用的窗口：`arm/kind/f0/f1/frames/sec/dist/need/hold_frames/ratio/inserted/src/dst` |
| `arm_dispatch` | `hold_windows` | 识别到的停留窗口（同一臂连续 ≥3 帧 `tx/ty/tz` 完全相同）：`arm/f0/f1/frames/pose` |
| `arm_dispatch` | `clips` | 被延长/铺满的换臂段（与 `timeline.motion_clips` 里 `reason=arm_dispatch` 的一致） |
| `arm_dispatch` | `v_bad` / `v_ratio` | 自检：超限的「帧-轴」清单 / 每臂每轴的最大比值 |
| `arm_dispatch` | `frames` | 最终帧数 |
| `motion_clips[]` | `reason` | `motion_n_max`（横移被帧数上限压过）或 `arm_dispatch`（换臂被延长/铺满） |
| `motion_clips[]` | `inserted` / `hold_frames` | 该段延长了多少帧 / 窗口里「另一条臂完全不动」的帧数 |
| `motion_params` | `v_semantics` | `frames[i].v/.a` 指**执行臂工具点** |
| `motion_params` | `arm_v_semantics` | `arms[k].v` 指**该臂自己**的速度标量 |

`arms[k].x/y/z/nozzle_z` 的**字段名与语义一个字没动**（`web/viewer.html` 不用改）。

## 六、没做到 / 取舍（如实记）

1. **帧数涨了**（662→967 / 962→1404 / 1245→1443）。原因见 §三：不留超限与不加帧
   不可兼得；`demo_full` 那 152 帧是 X 轴 200 mm/s 走 1127 mm 的物理下限。
   想回到「短动画 + 允许压缩」，传 `--motion-n-max 90`（压缩段一律进 `motion_clips[]`），
   代价是 `tools/check_animation.py` 的速度门禁会 FAIL（这是有意的 fail-closed）。
2. **没有把避让压进「停留窗口」**：停留窗口最长 8 帧、只能覆盖 5% 的位移（§三）。
   做的是「并发移动 + 逐帧净空」，不是「只在对面的停留帧里移动」。
3. **`web/viewer.html` 没动**（前端刚定稿）。因此 HUD 顶部的 `v / v_max` 仍然只显示
   **执行臂工具点**的速度；换臂过渡帧（`arm=None`）显示 0，而实际两条臂在动（各 200 mm/s
   以内）。前端若要用上 `arms[k].v` 需要另行改动（注释 `web/viewer.html:892` 里写的
   "ramp=8 帧" 也随之过时，留着没改）。
4. **换臂过渡帧的 `tx/ty/tz` 是保持值**（复制上一帧）：那一段没有「工具目标」，
   臂的真实位置在 `arms[k]` 里。`check_collisions.py` 只看工具点，所以这样最不容易
   误报新穿越（实测 0 处）。
5. **`tx/ty/tz` 与 `arms[k]` 的一致性**：所有**作业帧**上 `arms[arm] == (tx,ty,tz)`
   逐帧成立（自检见 `dispatch_arms` 里的 `v_bad`，以及 `check_animation.py` 的新门禁）。
   只有在 `dispatch_hold` 帧上两者不同（口径已在上一条说明）。
6. **`out/_verify8/verify.py`**（上一轮的临时校验脚本）里还写着 `frames == 662/962/1245`，
   已过时；它不是 `run_all` 的组成部分，未改（`out/` 只放产物）。

## 七、复跑

```powershell
cd D:\RE\fluentai-ot
python tools\nl2anim.py "源板每孔 250 µL，从 QC_96 Well Flat 取 100 µL 到 QC_96 Well Flat_2 的 A1:H1，8 通道，每次换枪头"
python tools\nl2anim.py "源板每孔 250 µL，从 QC_96 Well Flat 取 100 µL 到 QC_96 Well Flat_2 的 A1:H1，8 通道，不换枪头，然后混匀 QC_96 Well Flat_2 的 A1:H1 3 次，最后把 QC_96 Well Flat_2 搬到 7mm Nest[018]" --scene out\scene_demo_full.json --timeline out\timeline_demo_full.json --gwl out\nl_demo_full.gwl
python tools\nl2anim.py "源板每孔 300 µL，从 QC_96 Well Flat 取 20 µL 到 QC_96 Well Flat_2 的 A1:H12，96 通道" --scene out\scene_mca96.json --timeline out\timeline_mca96.json --gwl out\nl_mca96.gwl

python tools\check_motion_speed.py      # 三臂每轴 |Δ|×fps / v_max（本轮的核验表）
python tools\check_animation.py         # 含新的速度门禁（三臂每轴，三组用例）
python tools\check_mujoco.py            # 穿模 = 0
python tools\run_all.py                 # 46/46（原 45 项 + 新增的"三臂速度限值"一项）
```

> `tools/run_all.py` 里新增的那一行 `('三臂速度限值（每轴 |Δ|×fps / v_max <= 1.05）',
> [PY, 'tools/check_motion_speed.py'])` 是与本轮并行加进去的门禁项，所以总数从 45 变 46。
