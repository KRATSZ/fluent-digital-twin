# 对抗式审查：软件光栅器 + 场景装配 + 「整机几何已确认」的表述

- 审查对象：`tools/render.py`、`tools/scene_from_tree.py`、`tools/x3d_quick.py`、`tools/make_sheet.py`、
  `tools/check_bounds.py`、`tools/component_index.py`；产物 `out/step1_sheet.png`、`out/deck_iso2.png`、
  `out/deck_arm2.png`、`out/deck_top2.png`、`out/arm_only.png`、`out/scene_*.json`；
  表述 `docs/06_step1_render.md`、`docs/05_roadmap_full_machine.md`
- 对照：`out/_ref_wt_panel.png`（软件 Worktable 面板，2× 放大裁切，源 `r16_wt.png`）
- 纪律：只新建 `probe/REVIEW_render.md`、`probe/review_render_*.py` 与 `out/review_*.png`；未改动任何 `tools/ docs/ core/ assets/` 文件
- 所有结论都附命令；无证据的写「无法判定」

---

## 1. 总裁决

**不通过（成立的部分很硬，不成立的部分也很硬）。**

一句话：**投影与 z-buffer 内核是对的（独立复算到 1e-13、像素级无镜像、遮挡与顺序无关），但「整机几何已确认」不成立 ——
手臂图缺 72.8% 三角面、映射是镜像（det=−1）且穿到台面以下 66 mm，台面图存在确定性的共面 z-fighting，
而支撑「自洽」的证据用的是作者自己已作废的网格集和另一个口径。**

证据分三层：

1. **内核可信**：`look_at`/`perspective`/NDC→像素 与独立闭式解差 2.5e-13 px；`det(R)=+1.000000000000`；
   像素测试 +X 在右、+Z 在上、100 mm 立方体投影 100×100 px（w/h=1.0000）；z-buffer 对非共面几何**顺序无关**（0 像素差）。
2. **装配层有 P0**：`out/arm_only.png` / `out/deck_arm2.png` 的 MCA96 只画了 45/52 个 Shape，
   **106,384 / 146,043 个三角面（72.8%）被解析器静默丢弃**；`--axis zup2` 的矩阵 `det=−1`，
   手臂体积符号为负（内翻），落位 y 到 832.5 mm（超出侧墙 760 mm）、z 到 −66.1 mm（穿到台面以下）。
3. **表述层过度**：至少 6 句断言超出证据（见 §3-P2 与 §6），其中「60/60 比值 0.988–1.005 → 三者自洽」
   经复核：**该数字来自 `check_bounds.py` 的 `max(ext)/max(Dimension)` 标量口径 + `D:\RE\mesh_clean3`（米制）
   网格集**，而 doc 自己在 §四之二 里写了「不要再用 mesh_clean3 当基准」。

另外两个「会让判断错」的问题：`--eye/--target` 在 CLI 上是死旋钮（`auto_fit` 永远覆盖），
以及「图 A/C 与软件面板布局一致」这句话既没有标定、也没有排除**左右镜像**（P1-9：按面板宽度换算，
彩色工件的位置只有把 X 反过来才与我们的场景吻合 —— 两种可能都必须先定案）。

建议处置：内核保留；**图 B/D 撤回重做**；图 A/C 保留但需重渲（先解决 P0-3 的共面打架）；
面板对照先做一次「点击取件名」的标定再谈一致；文档按 §6 改句。

---

## 2. 逐条声称验证表

| # | 声称 | 裁决 | 证据（命令 / 数值） |
|---|---|---|---|
| 1 | 正确透视投影 + z-buffer；`look_at` 右手正交、近远比、NDC→像素无误；遮挡不是画家算法 | **成立（有两条限定）** | `probe/review_render_proj.py` T1：8 角点 render.py 矩阵 vs 独立闭式解，最大差 **2.5e-13 px**；`det(R)=1.000000000000`，正交误差 ≤2.2e-16；`proj[0,0]=1.883134`≡`1/tan(17.5°)/aspect`；`proj[1,1]=3.171595`。`probe/review_render_zbuf.py` Z1：near/far 盒交换节点顺序 → **0 像素差**。限定：①无近平面裁剪（Z5）；②共面几何按顺序决胜负（Z2/Z3） |
| 2 | Lambert+环境、双面 `abs(dot)`，「没有方向性错误」 | **半成立**：光照方向确实没有错，但 `abs()` 把**几何朝向**信息一起抹掉了，而几何里真的存在内翻面 | `review_render_normals.py` N1：同一立方体正向/反向绕序 → **最大差 0**，平均亮度 61.70 vs 61.70。N3：手臂总签名体积 `−1,518,757 mm³`（`zup` 下为 `+1,518,757`），45 件里 25 件负体积 → 几何确实内翻，`abs()` 看不见 |
| 3 | 自动取景能让物体填满画面且不裁切，对 2283×1034×1692 细长盒也成立 | **不裁切成立 / 填满不成立 / 引用的包围盒无法复现** | `review_render_proj.py` T4：4 个机位 `max|ndc|=0.9198–0.9200`（收敛到 0.92，符合设计），**最小边距 65 px** → **不裁切**。但内容像素占比只有 **11.9% / 25.9% / 11.8% / 17.2%**，`deck_iso2` 内容只占画面宽度 **45%**（x[434..1156]/1600）。`scene_full` 更差：非背景像素 **10.53%**，内容 x[501..1086]=36.6%。三个场景实测包围盒：deck `2573×778×842`、deck_arm `2588.5×852.5×884`、full `2573.3×1032.7×1696` —— **没有一个是 2283×1034×1692** |
| 4 | `unit_scale()` 只在严重不符时缩放；60/60 比值 0.988–1.005 → 单位/网格/尺寸自洽 | **口径不符 + 会缩坏** | 60/60 复现成功但只是**标量口径**：`probe/review_render_scene_audit.py` 复算 `max(ext·u)/max(size)` → min 0.9882 / max 1.0048，且 `out/bounds_check.json` 里 **55/60 行 `unit=="m"`**（来自 `mesh_clean3`）。而 `unit_scale()` 用的是**逐轴中位数**：同一批节点该口径为 0.9896–**1.0455**，98 个节点里 **10 个轴间偏差>5%**。危险案例（N4）：网格在 2 个轴上大 2 倍 → `scale=0.5`；大 20% → `scale=0.8333`（把主体缩小 16.7%）。当前库仍有 1 个节点被缩放：`QC_MCA96 Teach Tool → ×25.3983`（英寸制），历史产物 `out/scene_full.json` 里还有一个 **×57.25** |
| 5 | `top_origin_z_fix()` 把 1080 基座 −137 是正确做法 | **对本场景成立，但规则是「名字启发式」，且有 5 个组件会被误伤** | `probe/review_render_zfix.py` A1–A3：基座 z[−137,0]、台面件 z[0,69]、槽位段 z[−4,0] —— 逻辑一致；不做位移时与基座体积相交的件数 **85（做位移后 15）**，渲染差异 **35,591 px（4.2%）**，见 `out/review_zfix_on.png` / `out/review_zfix_off.png`。A4：库里 `480/780 Base Unit`（z=137）、`4/6/9 Position Base Unit`（z=256）**全部命中同一谓词**，会被按自身高度下移；而 `BackWall 1080 *`、`Front Wall 1080` 不命中 —— 规则与几何无关，只与名字有关 |
| 6 | `--axis zup2`（(x,y,z)→(x,z,y)）是手臂在工作台坐标系里的正确轴向映射 | **落位方向可用 / 映射性质错误 / 引用的实测数据错误** | `review_render_normals.py` N3：`det(zup2)=−1`（镜像，`zup=+1`），手臂签名体积被翻号；`x3d_quick` 导出的 45 件里 25 件负体积。重建模型包围盒（独立解析）：**x[−110.5,112.5] y[−66.1,747.0] z[−20.0,832.5] = 223.0×813.1×852.5 mm**，doc 写的是「y 6…747、z 342…764、长 422」→ **z 区间与长度都复现不出来**。落到台面后 y[−20,832.5]（侧墙到 760、后扩展区 588…732）、z[−66.1,747]（台面平面 z=0）→ **穿台面 66 mm、越过后墙 72 mm** |
| 7 | 图 A/C 与软件 Worktable 面板「在布局上一致」 | **不成立（不可比 + 有可见差异 + 未排除左右镜像）** | 软件面板是**低仰角 3/4 透视**（每个 carrier 同时可见顶面与前面、近大远小），图 A 是 az320/el28、图 C 是 az270/el88 —— 三张图不是同一机位；面板无比例尺；按「台面横跨面板宽」换算出的彩色工件位置与我们**对不上**，除非面板 X 是镜像的（见 P1-9）。逐项差异见 §4，对照图 `out/review_panel_compare.png` |

---

## 3. 问题清单

### P0 — 会让图错

**P0-1 手臂图缺 72.8% 三角面（解析器丢弃 `Coordinate USE`），作者自己在图注里写了 39,659 面却没发现**

- 现象：`out/arm_only.png`、`out/deck_arm2.png` 里的 MCA96 只有两片竖板和一根导轨，没有 housing/吸头架。
  `Mca96.x3d` 有 **52 个 Shape**，`x3d_quick.parse()` 只保留 **45 个 / 39,659 面**；
  被丢的 6 个 Shape（#47–#52）都用 `Coordinate USE="ID5908194_6"` 共享坐标，`x3d_quick` 只读 `point` 属性，
  于是 `pts` 为 `None`，`if pts:` 直接把几何跳过 —— 这 6 个 Shape 共 **106,384 面**。
- 复现：`python probe/review_render_zfix.py`（§A5）
  ```
  XML Shape elements           : 52   (doc 05_roadmap §2.2 says "98 个 Shape")
  shapes kept by x3d_quick     : 45   triangles=39659
  shapes dropped (Coordinate USE, no inline point): 6   triangles=106384
  => 72.8% of the arm triangles are absent from out/arm_only.png / out/deck_arm2.png
  ```
- 根因：`tools/x3d_quick.py:96-100`（`pts = s.get('point')` 无 `USE` 解析；`if pts:` 静默丢弃），
  以及 `tools/x3d_quick.py:73-124`（`parse()` 无 DEF/USE 表）。
- 建议：解析阶段建 DEF→(points, coordIndex) 表，`USE` 时取共享顶点；丢弃时 `print` 警告并计数；
  图注改成实际面数并把 45/52 写进去。

**P0-2 `--axis zup2` 是镜像（det=−1）：手臂是反手件，且所有面内翻**

- 现象：`zup2 = [[1,0,0],[0,0,1],[0,1,0]]`，`det=−1` ⇒ 反射而非旋转；手臂签名体积 −1,518,757 mm³，
  25/45 件负体积。`abs()` 光照下肉眼不可见，但任何后续一次背面剔除（three.js 默认 `FrontSide`，P5 计划）就会露馅。
- 复现：`python probe/review_render_normals.py`（§N3）
  ```
  zup     det=+1.000  model x->x  y->z  z->y-
  zup2    det=-1.000  model x->x  y->z  z->y+
  source x3d re-transformed: zup2 total volume=-1518757.0 (neg parts 25) | zup total volume=1518757.0 (neg parts 20)
  ```
- 根因：`tools/x3d_quick.py:23`；`docs/06_step1_render.md:57-62` 把这套映射当成「实测对应关系」。
- 建议：改用 `det=+1` 的映射并同时给出平移（`zup` + `translate(0, +Y0, 0)`）；或在导出时统一翻转三角面绕序并记录；
  在 `scene.json` 里写 `handedness` 字段，别让镜像靠中位数/绝对值遮住。

**P0-3 交付图里有确定性的共面 z-fighting（2748 像素随节点顺序改变）**

- 现象：`out/scene_deck.json` 顶视图，把 `nodes` 反序后 **2748 像素（0.215%）改变**，`max|d|=44`,
  位置集中在 x[379..1089] y[328..523]（台面槽位带）；把 `1080 Base Unit` 去掉后 **归零** → 打架的是
  「基座上表面 z=0」与「槽位段/nest 底面 z=0」。
- 复现：`python probe/review_render_zbuf.py`（§Z3）→ `out/review_zfight_iso_diff.png`；
  合成用例 `out/review_zfight_coplanar.png`：共面双面片换序 → 10,897 像素变化、`max|d|=215`，谁赢 6.52% vs 53.37%。
- 根因：`tools/render.py:218`（`zz < sub_depth` 严格小于，共面即按绘制顺序决胜负）、`render.py:335`（唯一排序键是 alpha，
  全 1.0 时等于输入顺序）；场景层没有任何深度偏置/去重。
- 建议：深度比较加 epsilon 或按法线做 offset（`zz < sub_depth - 1e-6 * z`）；装配期把与基座共面的槽位件抬 ≥0.1 mm
  （数据侧写在 `scene_from_tree`，不改台面语义）。

### P1 — 会让判断错

**P1-1 `--eye` / `--target` 在 CLI 上是死旋钮：auto_fit 永远覆盖 eye，且没有 `--no-fit`**

- 现象：`render.py --eye 0,-9000,500 --target 1000,300,0` 实际用 `eye=[4246.56, 2510.17, 1790.83]`；
  `-h` 里没有 `--no-fit`。文档 docstring 第 20 行却把 `--eye/--target` 当正常用法写。
- 复现：`python probe/review_render_proj.py`（§T5）
- 根因：`tools/render.py:286` `if auto_fit or eye is None:` + `render.py:405-410`（CLI 从不传 `auto_fit=False`）
- 建议：CLI 加 `--no-fit`，或改成 `if auto_fit and not eye:`；`--eye` 生效时打印所用相机。

**P1-2 `alpha` 只参与排序，从不混合：透明件（Plexiglas、废液槽）会被画成实心**

- 现象：α=0.5 的红盒子挡在蓝盒子前 → 中心像素 `[253,27,28]`（纯红），50/50 混合应为 `[128,32,150]`。
- 复现：`python probe/review_render_zbuf.py`（§Z4）
- 根因：`tools/render.py:159-227`（`rasterize()` 无 alpha 参数、无 src-over）、`render.py:270/335`（alpha 只用于排序）
- 建议：`rasterize` 增加 `alpha` 并按深度排序后做 src-over；或在 docstring 与 doc 里明确「不支持透明」。

**P1-3 没有近平面裁剪：一个顶点跑到相机后面，整片三角形被丢弃 → 洞**

- 现象：一块 600 mm 方板，相机退到 900 mm 时可见（6.6% 像素）；相机移到板中心上方 150 mm（板跨越近平面）→
  **黄色板像素 0.0%**，板整片消失，尽管它就在相机正下方。见 `out/review_nearplane_hole.png`。
- 复现：`python probe/review_render_zbuf.py`（§Z5）
- 根因：`tools/render.py:368` `tri_ok = good & okv[F[:,0]] & okv[F[:,1]] & okv[F[:,2]]`；`render.py:183-184` 另有
  `(maxx-minx) < w*3` 的「超大三角形」剔除，同一个洞的第二种来源。
- 建议：实现 Sutherland–Hodgman 近平面裁剪（或按 `z>eps` 做顶点投影截断）；修掉 `render.py:370`
  `tri_ok &= (... if False else True)` 这段死代码，别让人以为有裁剪。

**P1-4 `unit_scale()` 会静默缩坏「网格含探出件」的网格；阈值带宽 ±18%**

- 现象：内存里实测（`probe/review_render_normals.py` §N4）：
  ```
  body 100x100x50 + 30 mm handle (2 轴不变)      -> scale=1        OK（中位数救了它）
  placeholder cube 2x too big on 2 axes          -> scale=0.5      MESH RESCALED (-50%)
  body with spout on 2 axes (+20%)               -> scale=0.8333   MESH RESCALED (-16.7%)
  真·米制网格 0.1x0.1x0.05                        -> scale=1000     OK
  ```
  只要**两个轴**同时偏离（带把手的载体、占位立方体、注塑件含飞边），三轴中位数就选中错误值并整体缩放。
  真实数据里 `unit_scale` 现在仍对 1 个节点生效：`QC_MCA96 Teach Tool → 25.3983`（寸→mm，文档里没有这一步）；
  作废产物 `out/scene_full.json` 里还有 `QC_MCA96 Eccentric → 57.25`（既不是 1000、也不是 25.4 —— 说明它当时
  把一个比例完全不对的网格硬拉到 `Dimension`）。
- 复现：`python probe/review_render_normals.py`（§N4 全表）
- 根因：`tools/scene_from_tree.py:111-118`（逐轴比值取中位数 + `0.85..1.18` 放过）
- 建议：中位数只用于**单位判定**（`1000`/`100`/`25.4` 三个候选），三个候选都不接近就**报错不缩**；
  轴序核对（见 P1-5）先做；把每次缩放写进 `scene.json` 的 `scale_reason`，别无声。

**P1-5 声明 `Dimension` 的轴序与网格轴序可以不一致，现有检查完全覆盖不到**

- 现象：`Plexiglas Pane[001/002]`：声明 `Dimension = [4.0, 423.4, 363.3]`（薄在 X、423 沿 Y ⇒ 一块贴在**侧墙**上的竖板），
  网格实际 `[423, 4, 363]`（薄在 Y、423 沿 X）→ **X/Y 互换，等于绕 Z 转了 90°**。
  逐轴比值 `0.0095 / 105.85 / 1.0008`，中位数 **1.0008 → 不缩放、也不转**，于是在图 A/C 里这块 423×4×363 的板
  被摆成了**前面板**（y 37..41），并因节点原点在 x=2055 而伸到 **x=2478**（右侧墙外 419 mm）；
  `deck_iso2`/`step1_sheet` A 右下那块「大翼」就是它，`front_270_15` 里更明显。
  （注意 `FrameSideWall_PlexiglasSite` 的 size 是 `[4, 423.4, 5]`，别和组件自身的 `Dimension` 混用。）
- 复现：`python probe/review_render_normals.py`（§N4 表，逐轴比值）；包围盒见 `python probe/review_render_scene_audit.py`（§B）
- 根因：`tools/check_bounds.py:57`（`ratio = e.max()/max(size)`，只比「最大边 vs 最大边」），
  `tools/scene_from_tree.py:111`（逐轴但取中位数，轴错位被中位数吃掉）
- 建议：把 `check_bounds` 改成逐轴 + 允许的轴置换（检测哪条置换最吻合），不一致就报；`Plexiglas Pane` 这类
  「声明是薄片、网格是竖板」的节点单独标 `axis_perm=`。

**P1-6 「自洽」的证据链用的是作废网格集 + 另一个口径（内部矛盾）**

- 现象：doc 06 §二 第 1 行（第 42 行）的 0.988–1.005 来自 `out/bounds_check.json`，
  该文件 **60/60 行**、其中 **55 行 `unit=="m"`**，即 `check_bounds.py:41` 硬编码的 `D:\RE\mesh_clean3`；
  而 doc 06 §四之二（第 86 行）自己写「不要再用 `D:\RE\mesh_clean3` 当基准：两套算法混产，191/317 面数不符」。
  此外 `check_bounds.py:53` 的单位猜测仍是 `1000 if max<5.0`，而 §四之二 第 87 行要求「阈值 3.0」——代码没改。
- 复现：`python tools\scene_from_tree.py out\wt_tree.json $env:TEMP\review_render\scene_wt_now.json`
  → 全部 60 个节点 `scale=1.0`（当前 `assets/meshes` 已是毫米），交付的 `out/scene_wt.json` 里 55 个是 `×1000`。
- 根因：`tools/check_bounds.py:41,53,57`；`docs/06_step1_render.md:42,86,87`
- 建议：让 `check_bounds` 走 `scene_from_tree.find_mesh()` 的同一套解析（先 assets 后 clean），重跑并把新数字写回 doc；
  删掉「60/60 → 三者自洽」这句话，改成「60/60 的**最大边**一致（米→毫米路径），轴序未校验」。

**P1-7 交付目录里并存两代场景/渲染产物，文档的复现命令指向作废文件**

- 现象：`out/scene_wt.json`（55/60 节点与当前代码输出不同）、`out/scene_full.json`（98/100 不同）都是旧网格集产物；
  旧 PNG `deck_iso.png`(72239B)/`deck_top.png`(33068B) 与交付的 `deck_iso2.png`(76849B)/`deck_top2.png`(42163B) 不是同一张图。
  好消息：文档 §五 的命令**内容**是对的 —— 按 `--az 320 --el 28 --w 1600 --h 950` 渲 `scene_deck.json` 得到
  `sha256 45ad747b…`，与 `deck_iso2.png` **逐字节相同**；`--az 270 --el 88 --w 1600 --h 800` 得 `d15bd28a…` = `deck_top2.png`。
- 复现：`python probe/review_render_proj.py`（§T6）
- 根因：`docs/06_step1_render.md:103-104` 写的输出名是 `out\deck_iso.png` / `out\deck_top.png`
- 建议：删/归档旧 4 个产物；文档命令直接写 `_2` 名字；`make_sheet.py` 目前**没有任何调用者**（`grep` 无命中），
  `step1_sheet.png` 无法用一条命令复现 —— 补一个 `tools/sheet_step1.ps1` 或把命令写进 doc。

**P1-8 `--hide` 只跳过节点自身，子树继续走（`--hide` 语义与直觉相反）**

- 现象：`--hide "1080 Base Unit"` → 100 个节点里只掉 1 个（剩 99），子节点全部保留。
  当前数据里恰好没影响（被 hide 的 `Production Cart`/`Front Wall` 子树没有带网格的子件），但这是随时会出错的坑。
- 复现：`python tools\scene_from_tree.py out\wt_full.json $env:TEMP\review_render\hide_test.json --hide "1080 Base Unit"`
- 根因：`tools/scene_from_tree.py:154-157`
- 建议：命中 hide 时直接 `return`（不递归），或加 `--hide-subtree/--hide-node` 两个开关。

**P1-9 「图 A/C 与软件面板布局一致」这句话既没标定、也没排除左右镜像**

- 现象：软件面板是低仰角 3/4 透视（A=az320/el28、C=az270/el88 都不是这个机位），且**没有任何比例尺**。
  按「面板浅灰台面横跨面板宽」这一假设换算（0.53 px/mm），面板里并排的两块彩色工件（橄榄+青，同一 X、两个 Y 位）
  落在世界 x=407–540；那个区间我们只有 1 块微孔板，**对不上**。若面板的 X 是镜像的（相当于软件从 az≈90 看），
  同一位置换算成 x=1439–1572，那里正好是 `FCA DiTi Nest`+`FCA 200ul` 沿 Y 排开的一列吸头盒，**完全吻合**。
  也就是说：**要么面板没标定，要么我们整张图左右反了**，两种都不能支撑「一致」。
- 复现：`python probe\review_render_panel.py` → `out/review_panel_compare.png`（三层对照 + 世界 X 毫米刻度）
- 根因：`docs/06_step1_render.md:117`（「A/C 两图的台面摆放是不是你的机器」这句把判断责任推给用户，
  而上一行「看着一致」的说法没有任何坐标级证据支撑）
- 建议：一次点击即可定案 —— 在软件面板里点那块橄榄色工件，读 Infopad 名字，把「件名 + 它在我们场景里的世界 x」
  这对证据写进 doc；若确认镜像，`x3d_quick`/装配层要统一翻一次 X（并重渲 A/C）。

### P2 — 表述过度 / 卫生问题

**P2-1 文档里的手臂包围盒数字复现不出来**
`docs/05_roadmap_full_machine.md:85`「x ±0.111, y 0.006…0.747, z 0.342…0.764」与 `docs/06_step1_render.md:61`
「Z (342…764, 长 422)」。独立重解 = x[−110.5,112.5]、y[−66.1,747.0]、z[−20.0,832.5]（223.0×813.1×852.5 mm）。
`0.342` 对得上 `probe/FINDINGS_arm_axes.md:29` 的 `mca_x`「X 范围 342–586」，`764` 对不上任何量 —— 疑似把某个分件
的区间当成了整机 Z 区间。**复现命令**：`python probe/review_render_zfix.py`（§A5 末段）。

**P2-2 `docs/05`「98 个 Shape」不成立**
实测 `Mca96.x3d` = **52 个 `Shape`**（51 个 `IndexedFaceSet/IndexedTriangleSet`，+1 个空 Shape），
`x3d_quick` 保留 45 个。`docs/05_roadmap_full_machine.md:80`。

**P2-3 「未定的只有一个自由度」不成立（`docs/06_step1_render.md:67`）**
实测手臂落位至少还有两个未定：镜像手性（P0-2）、z 穿台面 66 mm / y 越后墙 72 mm（P0-2 末段数值）。
应按「X0 未定 + 手性未定 + Z 基准未定」三条列。

**P2-4 「整机几何确认」这个标题本身（`step1_sheet.png` 标题、`docs/06` 第 1、3 行）**
证据只覆盖：台面装配（98/118 节点有网格）+ 手臂的 27% 三角面 + 一个未定标的机位。建议标题改
「工作台装配几何 + MCA96 片段（45/52 Shape）」，「整机」留到 P3 验收后再说。

**P2-5 阴影观感与软件差太远（会直接影响「一模一样」的判定）**
物体像素平均亮度：`deck_iso2` **60.1**、`deck_arm2` **54.2**、`deck_top2` **88.6**（0–255），无描边、无边缘线，
无遮挡暗角；软件面板台面 ~200 灰、每个 carrier 有亮边把手条、件与件之间有清晰分界。
这不是 bug，但如果目标是「一模一样」，光照/描边是主要差距来源（对比图 `out/review_panel_compare.png` 上下两层一眼可见）。

**P2-6 死代码 / 残留**
`tools/render.py:150`（`... if False else None`）、`:370`（`tri_ok &= (... if False else True)`）、
`:132-156` 整个 `draw_triangles()` 无人调用（里面有 `tgt_` 未使用、`sx` 恒 None）。审阅者会误以为有近平面裁剪。

---

## 4. 图 vs 软件面板：具体差异清单

前置事实（决定了能比到什么程度）：
`out/_ref_wt_panel.png` 是 `r16_wt.png` 里 Worktable 面板的 **2× 放大裁切**（1670×600），
而该面板是**低仰角 3/4 透视视图**（每个 carrier 同时露出顶面与前面、近大远小、槽位把手条在顶面）；
我们的 A 是 `az=320 el=28`、C 是 `az=270 el=88`。**三张图不是同一机位**，所以「布局一致」不能用它们互证；
下表只列「与机位无关可判定」的部分。

| # | 项 | 软件面板（实测/可见） | 我们的图（实测） | 判定 |
|---|---|---|---|---|
| 1 | 视图类型 | 低仰角 3/4 透视（可见顶面+前面，透视收缩） | A: 透视 az320/el28；C: az270/**el88**（近平面）；均无边缘线 | **不同机位**，不能互证；要对照必须渲 `az≈270, el≈15–25`（对照图 `out/review_panel_compare.png` 的**中层**） |
| 2 | 空槽位 | 每个空槽画成完整 carrier 体（顶面有把手横条），是画面主体 | 只画「有 mesh 的节点」：`wt_full` 446 个节点里 **100 个有 mesh**（98 个进场景），**346 个无 mesh 的站点/空槽根本不出现** | **少画**（结构性，无法靠渲染参数补） |
| 3 | 彩色工件 | 同一 X、相邻两个 Y 位各一块：橄榄绿 + 青（各约 70×70 px 的大色块） | 我们的绿件是 `QC_WXS205`(x 996..1123, 127 mm) 与 `QC_100ml`(1687..1767)、`Wash Station Trough Nest[001]`(1686..1708, 仅 22 mm 宽)；其余全是灰阶 | **不一致**：软件是两块并排的醒目工件色块，我们是「一个大绿件 + 一条窄槽」，位置也对不上（见第 10 行） |
| 4 | 台面亮度 | 台面浅灰 ~200，工件深灰，分界清楚 | 物体像素均值 60.1 / 54.2 / 88.6（iso/arm/top），台面与工件同亮度区间 | **观感差异大** |
| 5 | 右端构图 | 右侧约 25% 宽度是一整块深色平面（导航罗盘压在上面） | x1860..1979 是空档；另有 `Plexiglas Pane[001]` 伸到 **x=2478**（右墙外 419 mm），在 A/C 里表现为右下的「大翼」 | **不一致，需查**（是面板那块平面 = 我们的 Pane？还是空槽位？无法判定，见 §5） |
| 6 | 左侧 | 最左：深灰侧墙 → 竖立的白色/亮灰框板（y 全高） | 最左：`FrameSideWallLeft` (x −95..−5) + `Plexiglas Pane[002]`（横放，y 37..41，z −1.5..361.5） | **形状不一致**（我们的 Pane 被转成了横向薄板，见 P1-5） |
| 7 | 列数 | 中部可数出约 5 列 carrier（ref_mid 内 640 px/5 列）+ 右侧一个 4 列网格 | 对应区间（x 234..834）是连续 **4 个 150 mm 的 base segment**，x 1134..1284 还有 1 个 | **列数接近但节距不同**；未标定，判为「无法判定」 |
| 8 | 手臂 | 面板里没有手臂 | A/C 也没有 ✓ | **一致**（B/D 是单独加的，面板无法对照） |
| 9 | 俯视信息 | 面板不是俯视，没有尺寸标注 | C 的图注写「俯视 · 1979 × 606.5 mm，槽位间距 25 mm（数据原值）」 | 图注正确，但**不能**用它去对照面板 |
| 10 | **X 方向是否镜像**（最关键，未解决） | 假设面板浅灰台面横跨面板宽（对照图 1600 宽里 px 55→1100 ⇒ 0.53 px/mm，**这是假设**）：橄榄/青两块在 px 270–340 ⇒ 世界 x≈**407–540**，若面板 X 是镜像的 ⇒ 世界 x≈**1439–1572** | 世界 x 407–540 = `QC_5 Landscape 7mm Nest`(384..534)+`QC_96 Well Flat`(395..522)，只有 **1 个**微孔板，与「同一 X、两个 Y 位两块色块」不符；x 1439–1572 = `FCA DiTi Nest`(1460..1610)+`FCA 200ul` 5 个吸头盒（y 41..513），**正好是同一 X 上沿 Y 排开的一列**，与橄榄/青两块完全吻合 | **必须先用一次点击确认**：面板里点那块橄榄色工件读 Infopad 名字。若是 `Wash Station Trough`/`FCA 200ul` 一类 ⇒ 面板的 X 相对我们的场景是**镜像**的（等于软件是从 az≈90 那一侧看的），那 A/C 的左右布局整体反了；若名字落在 384..534 那一段（7mm nest 区）⇒ 不镜像 |

对照图：`out/review_panel_compare.png` —— 三层（上=软件面板裁切，中=我们的 `az270/el15` 前视，下=交付的
`deck_top2` 顶视），红色刻度是**世界 X 的毫米值**，由 `render.py` 同一套相机矩阵算出：
x=0 → 第 282.8 列，1979 mm → 第 1141.8 列（0.434 px/mm，1600 宽原图）。

> 说明：第 10 行是本轮**没有解决但必须先解决**的问题。第 2/3/5/6 行与机位无关，是确定的差异；
> 第 7/10 行取决于标定，作者若坚持「布局一致」，需要给出「面板点击得到的件名 + 该件在我们场景里的世界 x」这一对证据。

---

## 5. 无法判定的项 + 原因

| 项 | 为什么判不了 | 需要什么才能判 |
|---|---|---|
| 软件面板与我们的**绝对**位置/尺度是否一致，以及 X 是否左右镜像 | 面板是透视 3/4 视图，没有比例尺、没有坐标读数；裁切去掉了面板边框与滚动条，无法确定它的视野范围（是整台刚好铺满，还是被缩放过）；`_ref_wt_panel.png` 是 2× 放大，原始面板只有 835 px 宽 | 面板截图带上：整块面板边框 + 在软件里点中一块工件后的 Infopad/属性（会给出件名，甚至坐标）；或跑软件仿真截一帧 3D 视图当机位标定 |
| 面板右侧那块深色平面是什么 | 我们的场景里对应位置（x 1860..1979）是空档，同时 `Plexiglas Pane[001]` 又伸到 2478；两者都可能是它 | 面板里点一下那块区域看 Infopad 名字 |
| 手臂取 `zup2` 还是 `zup` 与真机一致 | 两个映射都能自圆其说（`zup2` 落位合理但镜像，`zup` 保持手性但落到 y<0）；模型本身没有「前/后」标定基准 | 软件 3D 视图里手臂的一帧（能看到吸头朝向）或 `NomRangeY/NomRangeZ` 的零位定义 |
| 手臂 X0（作者已自认） | 缺基准点 | 同上 |
| `Mca96.x3d` 的 106,384 个被丢三角形长什么样 | 需要先实现 `USE` 解析才能看到 | 修 P0-1 后重渲 |
| 「2283×1034×1692」这个包围盒 | 三个场景实测都不是它（2573×778×842 / 2588.5×852.5×884 / 2573.3×1032.7×1696） | 作者说明这是哪个场景、什么机位下的包围盒 |
| 60/60「自洽」是否涵盖全部节点 | 只有 100/446 个节点带网格（`wt_tree` 60/400）；其余 346 个是站点/空槽，**从未参与任何校验** | 报告里把「60（wt_tree）/ 98（scene_deck）/ 100（wt_full 有网格）/ 446（wt_full 全树）」四个数写清楚 |

---

## 6. 应当改写的**最小**句子集合（`docs/06_step1_render.md`）

| 行 | 现文 | 改成 |
|---|---|---|
| 1、3 | 「第一步交付：整机几何渲染（等确认）」/「把软件自己的**整机**几何解析出来」 | 「第一步交付：工作台装配几何 + MCA96 片段（45/52 Shape，X0/手性/Z 基准未定标）」 |
| 6 | 「B 加 MCA96 手臂 / D 手臂单体」 | 在括号里补：「D 只含 45/52 Shape、39,659/146,043 面（其余 6 个 Shape 用 `Coordinate USE`，解析器未支持）」 |
| 42 | 「60/60 节点，比值 0.988–1.005 → 单位、网格、尺寸三者自洽」 | 「60/60 节点的**最大边**比值 0.988–1.005（`check_bounds.py` 口径、`mesh_clean3` 米制网格）→ 只证明『单位是米、最大边对得上』；**轴序与逐轴一致性未校验**（`Plexiglas Pane` 逐轴 0.0095/105.85/1.0008 即反例）」 |
| 55-62 | 「实测轴向对应关系 …模型 Z 342…764，长 422」 | 「模型包围盒实测（独立解析）x[−110.5,112.5] y[−66.1,747.0] z[−20.0,832.5]；`zup2` 把 model Y→world Z、model Z→world Y，**det=−1（镜像）**」 |
| 67 | 「未定的只有一个自由度」 | 「未定：①X0；②手性（`zup2` 是镜像，见上）；③Z 基准（按现有映射手臂到 z=−66 mm，穿台面）」 |
| 79 | 「已在渲染层整体 −137 处理（`top_origin_z_fix`）」 | 补一句：「该规则是**组件名启发式**（name 含 `base unit` 或 kind=worktable 且 size.z≥100），库里 `480/780 Base Unit`、`4/6/9 Position Base Unit` 同样会命中，需要逐网格确认后才可推广」 |
| 103-104 | 输出 `out\deck_iso.png` / `out\deck_top.png` | 输出 `out\deck_iso2.png` / `out\deck_top2.png`（内容与现交付图逐字节一致，`sha256 45ad747b…/d15bd28a…`） |
| 117 附录 | — | 加一条：`python probe\review_render_*.py` 复算全部校验 |

`docs/05_roadmap_full_machine.md` 最小改动：
- 第 80 行「98 个 Shape」→「52 个 Shape / 51 个 IndexedFaceSet」；
- 第 85 行包围盒数字 → 上面那组实测值；
- P1 阶段「验收：用户看一眼说『这台就是我的机器』」→ 补「视图类型须为软件面板同类 3/4 透视（az≈270/el≈15–25），
  且必须先补齐 `Coordinate USE` 的 6 个 Shape」。

---

## 附录 A：我写的验证脚本（全部只读，不 import 被审代码的启发式）

| 脚本 | 覆盖 |
|---|---|
| `probe/review_render_scene_audit.py` | 树/场景审计：`top_origin_z_fix` 谓词命中、逐场景世界包围盒、`unit_scale` 复算 |
| `probe/review_render_proj.py` | T1 独立闭式投影 vs `look_at`/`perspective`；T2 像素级镜像测试；T3 方形像素；T4 auto-fit 收敛/填充/裁切；T5 `--eye` 死旋钮；T6 交付图可复现性（sha256） |
| `probe/review_render_zbuf.py` | Z1 遮挡顺序无关；Z2 共面 z-fighting；Z3 真实场景换序定位（并证明凶手是基座）；Z4 alpha；Z5 近平面；Z6 三角面预算 |
| `probe/review_render_normals.py` | N1 `abs()` 使内外不可分辨；N2 背面占比；N3 轴向映射行列式/签名体积；N4 `unit_scale` 危害用例 + 逐轴比值表 |
| `probe/review_render_zfix.py` | A1–A3 `top_origin_z_fix` 必要性（含开关渲染对照图）；A4 库内误伤面；A5 MCA96 解析丢失量 |
| `probe/review_render_panel.py` | 面板 vs 我们的场景：彩色区块提取、世界 X→像素标定、三层对照图（面板 / `az270/el15` / `deck_top2`） |

## 附录 B：复现命令（一条一条都能跑）

```powershell
cd D:\RE\fluentai-ot
python probe\review_render_scene_audit.py
python probe\review_render_proj.py
python probe\review_render_zbuf.py
python probe\review_render_normals.py
python probe\review_render_zfix.py
python probe\review_render_panel.py

# 关键单点复核
python -c "import json,statistics as st;r=json.load(open('out/bounds_check.json',encoding='utf-8'));print(len(r),min(x['ratio'] for x in r),max(x['ratio'] for x in r),st.median(x['ratio'] for x in r))"
python -c "import json;r=json.load(open('out/bounds_check.json',encoding='utf-8'));print('unit==m',sum(1 for x in r if x['unit']=='m'),'/',len(r))"
Get-FileHash out\deck_iso2.png,out\deck_top2.png -Algorithm SHA256
python tools\render.py out\scene_deck.json $env:TEMP\chk.png --w 1600 --h 950 --ss 2 --az 320 --el 28   # 与 deck_iso2.png 同 sha256
python tools\scene_from_tree.py out\wt_tree.json $env:TEMP\wt_now.json                            # 全部 scale=1.0（交付的 scene_wt.json 是 ×1000 旧产物）
```

## 附录 C：本轮生成的图（`out/review_*.png`）

- `review_zfight_coplanar.png` —— 共面双面片 z-fighting（谁赢取决于绘制顺序）
- `review_zfight_iso_diff.png` —— 交付场景换节点顺序后的差异掩码（2748 像素）
- `review_nearplane_hole.png` —— 近平面裁剪缺失：板整片消失
- `review_zfix_on.png` / `review_zfix_off.png` —— 基座 −137 mm 开关对照（35,591 像素差）
- `review_panel_compare.png` —— 三层对照：软件面板 / 我们的 `az270 el15` / 交付的 `deck_top2`（带世界 X 毫米刻度）
