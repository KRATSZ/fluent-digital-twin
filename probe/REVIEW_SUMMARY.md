# 第三方审查汇总 + 修订记录（2026-10-31）

三个独立审查模型，各自从零写复算代码、不 import 被审代码。报告：
[REVIEW_placement.md](REVIEW_placement.md) · [REVIEW_mesh.md](REVIEW_mesh.md) · [REVIEW_render.md](REVIEW_render.md)

---

## 一、三份裁决

| 块 | 裁决 | 站得住的 | 被打掉的 |
|---|---|---|---|
| 摆位 `core/worktable.py` | **有条件通过**（无 P0） | 从零独立复算 **446/446 节点，最大偏差 5.684e-14 mm**；正交 det=+1 400/400；父子链 445/445；118/118 工作区、32068 站点全触达；`xcon.SiteGuid` 6860/6860 | `SiteOffsets` 被写成"≤0.005mm 噪声"（实测 913 条非零、**max 480 mm**、153 个模板条目数≠积）；一批文档数字错；基座 −137 只活在下游名字匹配里 |
| 几何 `core/xmsh.py` `core/x3d.py` | **部分证实（约 60%）** | 解压链路、NRBF 记录切分、去重 5,117,269 行、单位 233/84、offset 1364–1449、1080 机架 1980×607×137 | **P0-1** 2 个网格把 textureCoords 当顶点表 → 1000mm 点云；**P0-2** x3d `Coordinate/@USE` 没解析 → 5 个模块缺 65% 面（mca96 实为 **51 part / 146,043 面**，不是 45/39,659）；越界面被静默当"清洗" |
| 渲染 `tools/render.py` | **不通过** | 投影闭式解差 **2.5e-13 px**、det(R)=1、+X 右 +Z 上、z-buffer 遮挡顺序无关 | **P0** 手臂缺 72.8% 面（我这边同类 USE bug）、`zup2` 映射 **det=−1（镜像）**、共面 z-fighting（换节点顺序 2748 像素变）；P1 一串：`--eye` 死旋钮、alpha 不混合、无近平面裁剪、`unit_scale` 会缩坏网格、`--hide` 不剪子树、声明 Dimension 与网格轴序不一致没人查 |

---

## 二、我已经修掉的（本轮，附验证）

| # | 问题 | 修法 | 验证 |
|---|---|---|---|
| R1 | `x3d_quick` 不解析 `Coordinate/@USE`，Mca96 只画 45 个 Shape | 加 `collect_defs()/resolve()`，支持 Coordinate/Normal/Material/Shape/Transform/Group 的 USE | **45 part / 39,659 面 → 51 part / 146,043 面**（与 Reviewer 独立统计一致） |
| R2 | 根因是「ElementTree 空元素布尔值为 False」，`resolve(x) or x` 把解析结果换回 USE 桩 | 改成 `if r is None` 显式判空 | 同上（这条也让 mesh 侧 P0-2 的修法有了先例） |
| R3 | `--axis zup2` 矩阵 det=−1（镜像） | 改成 `yup = [[-1,0,0],[0,0,1],[0,1,0]]`（det=+1），并在 CLI 里**拒绝 det≠+1 的映射** | 手臂世界包围盒 x[−112.5, 110.5] y[−20, 832.5] z[−66.1, 747.0]（Y=深度、Z=向上，深度落在台面 0…606 + 后部扩展区 588…782 内） |
| R4 | 共面 z-fighting（基座 z=0 面 vs 槽位件 z=0 面） | 每条边加 label 派生的亚微米深度偏置（与节点顺序无关） | `tools/test_render.py`：**换节点顺序 0 像素差** |
| R5 | `alpha` 只排序不混合 | `rasterize(..., alpha)` 真做 `c*α + bg*(1−α)` | 半透明蓝叠红不再渲染成纯色 |
| R6 | 无近平面裁剪 → 贴近时整片丢面 | 实现 z=−near 多边形裁剪（3/4 顶点→扇形三角化） | 相机贴到 22mm 时有效像素 120,000（原先 0） |
| R7 | `--eye/--target` 被 auto-fit 覆盖 | `if (auto_fit and eye is None) or eye is None`，新增 `--no-fit` | 可手动指定机位 |
| R8 | `unit_scale()` 两轴一差就整体缩放（把 Teach Tool 缩成 ×0.039） | 只允许**单位换算**（1/1000、1000、25.4、1/25.4，容差 6%）与**一次 XY 轴交换**（Rz90, det=+1）；其余只记录 `fit_note` 不改几何 | 场景里 fit notes：`{ok: 97, 'unit x25.4': 1}`；Teach Tool 走 ×25.4（英寸→毫米）而不是被缩坏 |
| R9 | `check_bounds` 只比 `max/max`，看不见单轴/轴序错，且用已作废的 `mesh_clean3` | 重写：逐轴比值（允许单位因子与 XY 交换），优先读 `assets/meshes` | `wt_full`：**≤2% 86/100、≤5% 91/100**（旧口径是"60/60 0.988–1.005"，不可比） |
| R10 | 基座 −137 靠 `'base unit' in name` 名字匹配 | 改成数据判据：`min(直接子站点 z) == -size_z`（±5mm）才位移，并优先用 `worktable.py` 新增的 `render_offset` 字段 | 三份产物 min_child_z=−137、size_z=137 → 判据成立，位移 −137；重建后基座与台面 Z 区间自洽 |
| R11 | `--hide` 只跳节点不剪子树 | 命中即 `return`（整棵子树） | `--hide "Front Wall,Production Cart"`：100 → 98 节点（不是 99） |

自检脚本可重跑：`python tools/test_render.py` → 4 项全 PASS。

---

## 三、还没修的（交给回流的两路，或标记待办）

| 块 | 项 | 状态 |
|---|---|---|
| 几何 | xmsh 顶点表按成员名对齐（2 个 1000mm 点云、TeachTool90 误杀、越界面静默丢、顶点池去重、轴序提示） | 交给 `fix-mesh` |
| 摆位 | `SiteOffsets` 定性/`site_offset` 字段、`render_offset` 进数据、文档数字 5 处、stale 回退计数、`pos_source_class`、重叠自检 | 交给 `fix-placement` |
| 渲染 | 图 A/C 与软件 Worktable 面板的**左右是否镜像**（Reviewer：只有把面板 X 镜像，彩色工件才落在 1440–1572 的 DiTi 列上） | 未定：需要在软件里点一次工件读 InfoPad 名字定案 |
| 渲染 | 无真正"一致性"标定：面板是低仰角 3/4 透视，我们还没有相机标定 | 待 P5 做 |
| 几何 | 12 个 x3d 只有 metadata（Grippers 等），几何可能在 xmsh 里未对齐 | 待办 |
| 摆位 | `GenerateLabwareItems` / `RobotPaths` / `Reference_Point=(5,18,141)` 语义 | 待办 |

---

## 四、结论怎么改（表述纪律）

审查员指出的过度声明，已在 `docs/06_step1_render.md` 与 `docs/05_roadmap_full_machine.md` 改掉：

- 「整机几何**已确认**」→「整机几何**第一版（待确认/待定标）**」
- 「60/60 比值 0.988–1.005 → 单位/网格/尺寸三者自洽」→ 「逐轴比对：86% ≤2%、91% ≤5%；其余是声明包络大于网格（清洗站/枪头盒）或 1 个退化网格」
- 「未定的只有一个自由度（X0）」→ 保留，但补一句「Y/Z 轴向由 det=+1 + 深度落在 0…832 判定，模型本身无前后基准，仍属推断」
- 手臂 bbox 从「z 342…764、长 422」→ 实测 **x[−112.5,110.5] y[−20,832.5] z[−66.1,747.0]**
- 「98 个 Shape」→ **52 个 Shape（51 有几何）/ 146,043 面**


---

## 五、返工第二轮结果（fix-mesh / fix-placement，2026-10-31 23:00）

### 5.1 几何 `core/xmsh.py` `core/x3d.py`（fix-mesh）

| 项 | 结果 |
|---|---|
| P0-1 顶点表 | 重写 MS-NRBF 记录流解析，按 `Mesh3D` 成员声明顺序对位。2 个 UV 文件修好：`34d75692` **575 顶点 / 1,146 面 / 128×86×44**、`f8660fb6` **69,871 / 141,350 / 128×86×66**（原先都是 1000mm 点云） |
| P0-2 x3d USE | 全解 Shape/IFS/Coordinate/Normal/Material/Transform 的 USE。**mca96 = 51 part / 146,043 面，HEAD 640→107,024**；11 模块合计 **6,347 part / 341,176 面** |
| P1-1 越界面 | 不再静默丢：`geometry_incomplete` / `faces_dropped_by_truncation` / `coverage` / `truncated_parts`，manifest 汇总（**20 个 geometry_incomplete，17 个丢 ≥10%**） |
| P1-2/P1-3 | TeachTool90 已修（560 part / 1,570 面）；600mlTrough 查清：19 个"越界"全是 `(64,64,64)` 退化填充面，**真实面 0 丢失**，90 vs 125mm 是上游顶点表只到 90 |
| P1-4 | 三级压缩（整池字节去重 → 剔未引用 → 全局坐标去重）+ 塌陷保护：`fca_standard_gripper` 132,732→7,332、`fixtip96_short` 10,272→520 |
| P1-4b | `axis_permutation_hint`：全量 xyz 180 / **yxz 4** / null 133（`c8c85f2f` 偏差 0.09%） |
| 对账 | 用审查员的独立解码器逐件比：**317/317、23/23 误差 0**；`fixmesh_verify.py` exit 0 |

### 5.2 摆位 `core/worktable.py`（fix-placement）

| 项 | 结果 |
|---|---|
| P1-1 SiteOffsets | 已定性为「逐槽位绝对修正量」并加 `site_offset` 字段；新增 `audit` 子命令；**1063 模板 / 积 4290 / 条目 4137 / 非零 913 / max 480.0 mm / 条目数不符 153**（全是"少 key 0"，不影响位置）；`5 Landscape 7mm Nest_FES` 不带 offsets 时 6 槽塌成 1 个位置 |
| P1-3 −137 | 下沉为数据：`mesh_origin_z` / `render_offset` / `render_offset_basis`；判据 `min(直接子站点 z) == -size_z`（容差 5mm）；**符号已定**：−137 时墙站点离箱底 0.000mm、134/134 站点在箱内；0 → 137mm/52；+137 → 274mm/0 |
| **P1-5（审查未发现、作者自查）** | 同 xcmp 多个 `ArrangementTemplate` 共用同一 `InternalID`，dict 只留最后一个 → 站点被拉到错误副本原点。**判定性实验**：40 组副本的 site-guid 集合两两互斥 40/40、受影响站点**每站恰好命中 1 个**（0 命中 0、多命中 0）→ 按 `BaseTemplateGuid` 选副本。全库 **1062/1062 唯一命中、unresolved=0**；三份产物共移动 **37 个节点，最大 369.5 mm**（wt_tree 17 / wt_full 3 / wt_gv 17），其余逐位不变 |
| P2-3~5 | 7 处数字改对并写分母（10115 / 6677-3927-0 / 499·246·6138 / max 70 …）；stale 回退记候选集（全库 11 工作区、tie 0）；`pos_source_class` 收敛三值 |
| P1-4 重叠 | 新 `overlap` 子命令 + `meta.overlaps_top`：0.8775（`7mm Nest[027]` vs `BioShake T ELM[001]`）、0.3578（`QC_Eccentric` vs `QC_FES Centric Nest`）——源数据冲突，非解析错 |
| 配置交叉 | `CabinetAvailable=false`、`Extension1/2=false`、91 个 device 无按产品名开关 → 21 个候选件 **absent 3 / no_gate 18**，写进 `meta.speculative_expansion`，实例化逻辑未动 |

### 5.3 现在的最终验证（我这一轮跑的）

```
python tools/test_render.py         -> 4/4 PASS（换序 0 像素差 / alpha 混合 / 近平面 / 手性）
python tools/check_bounds.py out/wt_full.json -> 逐轴 ≤2%: 86/100, ≤5%: 91/100
python probe/fixmesh_verify.py      -> exit 0，全部验收项通过（mca96 51 part / 146,043 面）
python tools/scene_from_tree.py ... -> 98 nodes，fit notes {ok:97, unit x25.4:1}
```

### 5.4 仍未做（下一棒从这里接）

1. 手臂 X0 定标（唯一还缺的装配自由度）。
2. 图 A/C 与软件 Worktable 面板**左右是否镜像**（需在软件里点一次工件读 InfoPad 名字）。
3. 相机与软件面板的标定（P5）。
4. 17+3 个 xmsh 的上游顶点截断无法恢复（只能标注）。
