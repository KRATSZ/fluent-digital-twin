# -*- coding: utf-8 -*-
"""MuJoCo 刚体碰撞门禁：逐帧重建三维动画的刚体位姿，用 MuJoCo 的真实接触检测
报出「哪两个对象、第几帧、穿透多深」。

为什么需要它（旧检查器的盲区）
    tools/check_collisions.py  只跟踪**吸头单点**在相邻帧之间的线段是否落进别的耗材 AABB，
                               看不见整条手臂、看不见被搬的板、看不见夹爪与枪头盒。
    tools/check_animation.py   只用「事件帧的吸头点 vs 该耗材 AABB + 容差」，
                               结构上不可能发现「两条臂撞在一起」。
    这两个脚本没报错，不代表动画在几何上成立 —— 这正是穿模长期没被发现的原因。

本脚本的做法（**不做动力学积分**，只做碰撞检测）
    1. 每一帧把每个对象重建成凸体（box），交给 MuJoCo 做 broadphase/narrowphase：
       三条臂   ：**按轴层级分别建体**（X_AXIS 只动 X、Y_AXIS 只动 Y、Z/HEAD/GRIPPER 跟随 Z），
                  尺寸取该层零件的世界 AABB —— 不把整条臂当一个刚体平移。
       吸液杆   ：LiHa 的 Z 层底部 110mm 按细杆（±2mm）建，其余按整层 AABB；
                  否则「整层 AABB」会把吸头伸进孔里的动作判成穿透。
       台面耗材 ：每个 component 按 matrix × size 建 box；
                  **孔板按真实孔几何建井格**（行/列隔墙 + 底板 + 裙边），
                  否则吸头一进孔就会被误判成「穿进板里」；
                  **枪头盒只建外壁 + 底板**（盒里本来就插着枪头，再建井格会把下压取头全判成穿透）；
                  **被别的耗材坐进去的载架（Nest / Deck Segment）按子件挖空**（底板 + 侧壁），
                  否则「板坐在巢里」这种正常叠放会被当成穿透。
       被搬的板 ：单独一个刚体；抓取帧之前停在原位、抓取到释放之间跟着 gripperHead 走、之后停在新位。
       枪头     ：按 TIP_PROFILES 建「细尖 + 颈 + 领圈」三段，逐通道一个，随执行臂的锚点走。
       夹爪指   ：CGA 偏心指片（viewer 里程序化生成，x3d 模型里没有）。
       机箱外壳 ：web/shell/Myrius1080.bin 的包络拆成 5 块壁板，只用来判「臂穿出机箱」。
    2. 每帧 mj_kinematics + mj_collision（**不 mj_step**），读 d.contact 的 geom1/geom2/dist
       （dist < 0 = 穿透，单位 mm）。
    3. 输出人类可读汇总（按对象对：帧数 + 最大穿透深度）+ JSON。

为什么会用 qpos 而不是直接改 geom_pos
    mujoco 4.1 的 python 绑定里 `m.geom_pos` / `m.geom_size` 拿到的是**副本**
    （写进去不生效，实测确认）；能可靠驱动位姿的只有 free body 的 qpos。
    所以本脚本「一个运动体一个 free body，每帧写 qpos」，几何尺寸在建模时一次定死
    （它们本来就不随时间变）。

用法
    python tools/check_mujoco.py                        # 自动检查 nl + demo_full 两套产物
    python tools/check_mujoco.py --timeline out/timeline_nl.json
    python tools/check_mujoco.py --all-pairs            # 逐条打印
退出码：0 = 0 穿透，1 = 有穿透，2 = 缺输入。
"""
from __future__ import annotations

import argparse
import json
import os
import struct
import sys
import time
from collections import defaultdict

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
sys.path.insert(0, HERE)

import mujoco  # noqa: E402

from core import labware as lw  # noqa: E402

OUT = os.path.join(HERE, 'out')
DECK_TREE = os.path.join(OUT, 'wt_full.json')
SHELL_BIN = os.path.join(HERE, 'web', 'shell', 'Myrius1080.bin')
ARM_SCENES = {
    'mca96': os.path.join(OUT, 'sc_arm_yup.json'),
    'liha': os.path.join(OUT, 'sc_liha.json'),
    'cga': os.path.join(OUT, 'sc_cga.json'),
}
ARM_LAYER_CACHE = os.path.join(OUT, '_arm_layers.json')
ARMS = ('mca96', 'liha', 'cga')

# 三臂归零停泊位（= web/viewer.html 的 ARM_CFG：x0 / parkY / parkZ + 各自 anchor）
#   停泊位姿（= 该臂吸头锚点的世界坐标）= (anchor_x + x0, anchor_y + parkY, anchor_z + parkZ)
# 检查器与前端必须用同一套停泊定义，否则「检查通过」和「画出来」不是同一件事。
ARM_CFG = {
    'liha':  dict(anchor=[0.0, 0.0, 0.0],    x0=277.5, parkY=460.0, parkZ=240.0),
    # anchor 必须与 core/stage.py head_anchor()（= timeline.anchors / 场景 arm_anchors）一致：
    # 96 通道头用**吸头座下表面**的中心 (-2.45,-3.09)，不是整块外壳 AABB 中心
    # （9.0,8.4 偏了 11.5mm，取枪头时头部会探出枪头盒内壁）。
    'mca96': dict(anchor=[-2.45, -3.09, -20.0], x0=557.3, parkY=460.0, parkZ=250.0),
    'cga':   dict(anchor=[-0.4, 0.0, -34.5], x0=940.5, parkY=460.0, parkZ=260.0),
}

# CGA 夹爪几何（与 web/viewer.html 的 FINGER_DROP / GRIP_HALF / FINGER_OPEN 同值）
FINGER_DROP = 85.35        # eccentricFingers.x3d ZOffset
GRIP_HALF = 42.75          # SBS 板 85.5/2，闭合间距
FINGER_OPEN = 10.0         # 每侧张开量（viewer 的视觉开度；碰撞按闭合钳口建模，见 FINGER_T）
FINGER_T = 4.0              # 指片厚度：SBS 95mm 槽距 - 85.5mm 板 = 每侧上限 4.75mm，取 4.0
CH_PITCH = 9.0
Z_SPLIT_ROD = 110.0        # LiHa Z 层底部这一段按「细吸液杆」建模
ROD_HALF = 2.0

# 枪头外形（与 viewer.html 的 TIP_PROFILES 同源，取半径）
TIP_PROFILES = {
    '1000': dict(collar=5.3, neck=4.7, mid=2.35, tip=0.75),
    '200':  dict(collar=4.4, neck=3.9, mid=1.95, tip=0.62),
    '50':   dict(collar=4.2, neck=2.4, mid=1.85, tip=0.58),
}
SHELL_WALL = 8.0           # 外壳壁板厚度（mm）：只用来判「臂穿出机箱」；这就是容差
HIDDEN = ('Front Wall', 'Production Cart', 'Plexiglas')   # 与 scene_from_tree --hide 一致
CONTACT_EPS = 0.5          # dist < -0.5mm 才算"有接触"
PEN_EPS = 2.0              # 接触里 > 2mm 才算真穿透（<=2mm 记作 expected_contact：正常的贴合）
STRICT_KINDS = ('arm-arm', 'tips-arm', 'tips-well')       # 这几类只要 > CONTACT_EPS 就要清零


# ------------------------------------------------------------------ 部件
def part(obj, cls, lo, hi):
    lo = [float(v) for v in lo]
    hi = [float(v) for v in hi]
    return dict(obj=obj, cls=cls,
                size=[max((hi[i] - lo[i]) / 2.0, 0.05) for i in range(3)],
                ctr=[(hi[i] + lo[i]) / 2.0 for i in range(3)])


# ------------------------------------------------------------------ 臂：轴层 AABB
def _obj_points(path):
    V = []
    with open(path, encoding='utf-8', errors='replace') as fh:
        for line in fh:
            if line.startswith('v '):
                a = line.split()
                V.append((float(a[1]), float(a[2]), float(a[3])))
    return np.asarray(V, dtype=float)


def arm_layers(scene_path):
    """-> {'X_AXIS': [lo,hi], 'Y_AXIS': [...], 'Z_AXIS': [...], ...}（模型坐标世界 AABB）。

    按 x3d 的语义字段 `axis` 分组，每组一个世界 AABB —— 这就是「每个轴层一个 box」。
    """
    sc = json.load(open(scene_path, encoding='utf-8'))
    groups = defaultdict(list)
    cache = {}
    for n in sc['nodes']:
        spec = sc['meshes'].get(n['mesh']) or {}
        p = spec.get('obj')
        if not p or not os.path.exists(p):
            continue
        mt = os.path.getmtime(p)
        if p in cache and cache[p][0] == mt:
            P = cache[p][1]
        else:
            P = _obj_points(p)
            cache[p] = (mt, P)
        if not len(P):
            continue
        V = P * float(n.get('scale', 1.0) or 1.0)
        M = np.asarray(n['matrix'], dtype=float)
        groups[n.get('axis') or 'ROOT'].append((M[:3, :3] @ V.T).T + M[:3, 3])
    out = {}
    for g, arrs in groups.items():
        A = np.vstack(arrs)
        out[g] = [[round(float(v), 3) for v in A.min(axis=0)],
                  [round(float(v), 3) for v in A.max(axis=0)]]
    return out


def arm_layers_cached():
    stamp = {k: os.path.getmtime(p) for k, p in ARM_SCENES.items() if os.path.exists(p)}
    if os.path.exists(ARM_LAYER_CACHE):
        try:
            d = json.load(open(ARM_LAYER_CACHE, encoding='utf-8'))
            if (d.get('__stamp__') == stamp and (d.get('layers') or {})
                    and d.get('head_slabs') is not None):
                return d['layers'], (d.get('head_slabs') or {})
        except Exception:
            pass
    layers = {k: arm_layers(p) for k, p in ARM_SCENES.items() if os.path.exists(p)}
    slabs = {k: head_slabs(p) for k, p in ARM_SCENES.items() if os.path.exists(p)}
    try:
        json.dump({'__stamp__': stamp, 'layers': layers, 'head_slabs': slabs},
                  open(ARM_LAYER_CACHE, 'w', encoding='utf-8'), ensure_ascii=False)
    except Exception:
        pass
    return layers, slabs


def head_slabs(scene_path, group='HEAD', slab_mm=5.0):
    """某个轴层按**水平切片**的 AABB 列表（世界坐标）。

    为什么要切片：MCA96 的整个头部在 x3d 里被归成一个 `HEAD` 层，AABB 是
    200×149×210（7 个网格节点其实是同一份几何，坐标完全一致）。用一个大方块去
    判碰撞，等于假设"头部整块都是 200×149 的方柱" —— 取枪头时头部要下到枪头盒口，
    于是必然撞在盒壁上（实测 13.8 mm 假穿透）。而真实头部的**下表面**只有
    104×68（实测：z 最低那 10 mm 内的顶点范围），正好套在 96 孔枪头阵列
    （99×63）外面。
    所以这里按实际网格顶点把头部切成 5 mm 薄片，每片一个 box，外形就贴近真实轮廓。
    （5mm 而不是更粗：实测头部下表面 10mm 内是 104x68 的窄颈，10mm 以上立刻张开`r
    到 177x110 —— 用 15mm 切片会把这两段混成一片，等于又回到大方块。）
    只对 `mca96/HEAD` 用它（其它轴层的 AABB 已经很窄，不需要）。
    """
    if not os.path.exists(scene_path):
        return []
    sc = json.load(open(scene_path, encoding='utf-8'))
    seen, P = set(), []
    for n in sc['nodes']:
        if (n.get('axis') or '') != group:
            continue
        spec = sc['meshes'].get(n['mesh']) or {}
        p = spec.get('obj')
        if not p or not os.path.exists(p):
            continue
        key = (p, tuple(tuple(r) for r in n['matrix']))
        if key in seen:                 # 同一份几何被引用多次：只算一次
            continue
        seen.add(key)
        V = _obj_points(p) * float(n.get('scale', 1.0) or 1.0)
        M = np.asarray(n['matrix'], dtype=float)
        P.append((M[:3, :3] @ V.T).T + M[:3, 3])
    if not P:
        return []
    A = np.vstack(P)
    z0, z1 = float(A[:, 2].min()), float(A[:, 2].max())
    out = []
    z = z0
    prev = None
    while z < z1 - 1e-9:
        zt = min(z + slab_mm, z1)
        m = (A[:, 2] >= z) & (A[:, 2] <= zt + 1e-6)
        if m.sum() >= 3:
            S = A[m]
            lo = [float(S[:, 0].min()), float(S[:, 1].min()), z]
            hi = [float(S[:, 0].max()), float(S[:, 1].max()), zt]
            prev = (lo, hi)
        elif prev is not None:          # 该片没有顶点：沿用上一片（保守：不比相邻片窄）
            lo, hi = [prev[0][0], prev[0][1], z], [prev[1][0], prev[1][1], zt]
            prev = (lo, hi)
        else:
            z = zt
            continue
        out.append([[round(v, 3) for v in lo], [round(v, 3) for v in hi]])
        z = zt
    return out


# ------------------------------------------------------------------ 台面
def load_components(tree_path):
    d = json.load(open(tree_path, encoding='utf-8'))
    roots = d.get('worktables') or d.get('roots') or []
    out = []

    def walk(n, parent):
        par = parent
        if n.get('kind') == 'component':
            M = n.get('matrix')
            s = n.get('size') or [0, 0, 0]
            if M and min(float(x or 0) for x in s) > 0:
                pos = [float(M[0][3]), float(M[1][3]), float(M[2][3])]
                nm = (n.get('name') or '').strip()
                out.append(dict(name=nm, uid=n.get('uid'),
                                pos=pos, size=[float(x) for x in s], lo=list(pos),
                                hi=[pos[i] + float(s[i]) for i in range(3)],
                                fg=n.get('functional_group') or '',
                                parent=parent,
                                component_guid=n.get('component_guid'),
                                mesh_guid=n.get('mesh_guid')))
                par = nm
        for c in n.get('children') or []:
            walk(c, par)
    for r in roots:
        walk(r, None)
    return out


def allowed_pairs(comps, moves):
    """「落座/嵌合」关系白名单：耗材 vs 它的直接父载架（巢/台面段），以及被搬的板
    与源巢/目标巢。这类 AABB 重叠是**设计上的嵌合**，不是穿模。"""
    ok = set()
    for c in comps:
        if c.get('parent'):
            ok.add(frozenset((c['name'], c['parent'])))
    for mv in moves or []:
        nm, dn = mv.get('name'), mv.get('dst_name')
        if nm and dn:
            ok.add(frozenset((nm, dn)))
    return ok


def _inst(o):
    """'deck:QC_96 Well Flat/row3' -> 'QC_96 Well Flat'"""
    s = o.split(':', 1)[-1]
    return s.split('/')[0]


# ---------------------------------------------------------------- 空心件（真腔体）
# 为什么需要这一层（第 39 轮）：`hollow()` 只会"看子件在哪、把周围留空"，对
# **没有子件的空心件**（废液滑槽 `QC_FCA Thru Deck Waste Chute`、清洗站、废液盒）
# 完全无效 —— 它们被建成实心盒子，于是枪头只要伸进槽口就报穿透，stage.py 只好
# 把落点钳到槽口上方 6 mm（`z_rule = "slot_mouth(ZStart)"`）。真机是把枪头送进槽里的。
#
# 现在按 `.xcmp` 的 `CavityShapes` 把这几件**真的挖空**：每个腔体孔位周围建一圈薄壁
# + 腔体底以下建一块底板，腔体本身留空。三类形状的近似：
#   Cuboid        -> 内腔矩形（`.xcmp` 的 Length 沿 Y、Width 沿 X，见下方实测）
#   Cylinder      -> 内接正方形（边长 = 直径）
#   TruncatedCone -> 取两端直径的较大者做内接正方形（保守：孔口最大处）
# 其余形状（Trapezoid / TruncatedPyramid）按 Length/Width 同样处理。
#
# 尺寸依据（实测，不是猜）：
#   * 轴向：`QC_FCA Thru Deck Waste Chute` 的 .xcmp 是 Cuboid(H=155, L=75, W=30)，
#     而它自己的网格 `2615d72a` 顶面内孔实测 X=2..30（28 宽）、Y=2..78（76 长）
#     —— 即 Length 沿 Y、Width 沿 X，且孔心在件的中线上（16, 40）。所以
#     `PositionOfFirstWell=(16,71)` 对单腔件**不是**孔心，这里单腔件按件中心放。
#   * 深度：腔体顶面 = 件顶面，腔底 = 件顶面 - Σ(shape.height)。
#     校验：96 Well Flat 3.5+10.9=14.4 == Dimension.z；清洗站立式孔 69+36≈100。
def _shape_footprint(shapes):
    """CavityShapes -> (内腔 X 宽, 内腔 Y 长, 腔体总深)；读不出返回 None。"""
    wx, wy, h = 0.0, 0.0, 0.0
    for s in shapes or []:
        ty = s.get('type')
        sh = float(s.get('height') or 0.0)
        if ty == 'TruncatedCone':
            d = max(float(s.get('d_bottom') or 0.0), float(s.get('d_top') or 0.0))
            a, b = d, d
        elif ty in ('Cylinder', 'PartialSphere'):
            d = float(s.get('diameter') or 0.0)
            a, b = d, d
        elif ty in ('Cuboid', 'Trapezoid'):
            a = float(s.get('width_base') or 0.0)      # X
            b = float(s.get('length') or 0.0)          # Y（实测见上）
        elif ty == 'TruncatedPyramid':
            import math as _m
            d = 2.0 * _m.sqrt(max(float(s.get('area_top') or s.get('area_bottom') or 0.0), 0.0))
            a, b = d, d
        else:
            continue
        wx = max(wx, a)
        wy = max(wy, b)
        h += sh
    if wx <= 0.0 or wy <= 0.0 or h <= 0.0:
        return None
    return wx, wy, h


def cavity_parts(inst, prefix='deck'):
    """按 `.xcmp` 的 CavityShapes 建"外壳 + 腔底"，腔体留空。无腔体数据返回 None。"""
    geo = lw.load_xcmp_geometry(inst.get('component_guid'))
    cavs = (geo or {}).get('cavities') or []
    shapes = (cavs[0].get('shapes') if cavs else None) or (geo or {}).get('shapes') or []
    fp = _shape_footprint(shapes)
    if not fp:
        return None
    wx, wy, depth = fp
    name = inst['name']
    tag = '%s:%s' % (prefix, name)
    lo, hi = list(inst['lo']), list(inst['hi'])
    ox, oy = lo[0], lo[1]
    if wx > (hi[0] - lo[0]) + 0.6 or wy > (hi[1] - lo[1]) + 0.6:
        return None                    # 腔体比件还大：数据不可用，退回实心
    z_hi = hi[2]
    z_lo = max(lo[2], z_hi - depth)
    n = (geo or {}).get('n_wells') or {}
    nx, ny = int(n.get('x') or 0), int(n.get('y') or 0)
    sp = (geo or {}).get('spacing') or {}
    sx, sy = float(sp.get('x') or 0.0), float(sp.get('y') or 0.0)
    first = (geo or {}).get('first_well') or {}
    centres = []
    if nx * ny > 1 and first:
        for j in range(ny):
            for i in range(nx):
                centres.append((first.get('x', 0.0) + i * sx, first.get('y', 0.0) + j * sy))
    else:
        # 单腔件：孔心 = 件中心（实测见函数头注释）
        centres.append(((hi[0] - lo[0]) / 2.0, (hi[1] - lo[1]) / 2.0))
    # 壁厚：孔与孔之间的净间隙的一半，夹在 [0.4, 2.0]；单腔/单排时补到件边
    tx = min(2.0, max(0.4, (abs(sx) - wx) / 2.0)) if nx > 1 and abs(sx) > 0 else None
    ty = min(2.0, max(0.4, (abs(sy) - wy) / 2.0)) if ny > 1 and abs(sy) > 0 else None
    out = []
    if z_lo - lo[2] > 0.4:
        out.append(part('%s/floor' % tag, 'deck', [lo[0], lo[1], lo[2]], [hi[0], hi[1], z_lo]))
    for (cx, cy) in centres:
        wx0, wx1 = ox + cx - wx / 2.0, ox + cx + wx / 2.0
        wy0, wy1 = oy + cy - wy / 2.0, oy + cy + wy / 2.0
        ex = tx if tx is not None else max(0.4, wx0 - lo[0])
        ey = ty if ty is not None else max(0.4, wy0 - lo[1])
        # X 两壁（沿 Y 全长 + 壁厚）
        out.append(part('%s/wallX-.%g_%g' % (tag, cx, cy), 'deck',
                        [max(lo[0], wx0 - ex), max(lo[1], wy0 - ey), z_lo],
                        [wx0, min(hi[1], wy1 + ey), z_hi]))
        out.append(part('%s/wallX+.%g_%g' % (tag, cx, cy), 'deck',
                        [wx1, max(lo[1], wy0 - ey), z_lo],
                        [min(hi[0], wx1 + ex), min(hi[1], wy1 + ey), z_hi]))
        # Y 两壁（只跨内腔 X 宽度）
        out.append(part('%s/wallY-.%g_%g' % (tag, cx, cy), 'deck',
                        [wx0, max(lo[1], wy0 - ey), z_lo],
                        [wx1, wy0, z_hi]))
        out.append(part('%s/wallY+.%g_%g' % (tag, cx, cy), 'deck',
                        [wx0, wy1, z_lo],
                        [wx1, min(hi[1], wy1 + ey), z_hi]))
    return out


def _is_well_labware(inst, meta):
    """这个实例是"有孔的耗材"（要按孔几何建模）还是"载架/巢"（要按子件挖空）？

    判据用 functional_group（软件自己的分类）：
      Carrier.*            -> 载架/巢：内部是空的，给子件让位
      Labware.* 且有行列 -> 有孔耗材
    名字里带 Nest 但被误判成孔板的那种（7mm Nest[018] 被 stage 猜成 96 Well Flat）
    必须靠 functional_group 掰回来，否则"板落进巢"会被算成 7.5mm 穿透。
    """
    fg = (inst.get('fg') or '').lower()
    if fg.startswith('carrier.') or fg.startswith('tool.'):
        return False
    return int(meta.get('rows') or 0) * int(meta.get('cols') or 0) > 1


def hollow(c, kids):
    """有子件坐进去的载架 -> 底板 + 侧壁（否则正常叠放会被当成穿透）。"""
    lo, hi = list(c['lo']), list(c['hi'])
    tag = 'deck:%s' % c['name']
    for k in kids:
        kl, kh = k['lo'], k['hi']
        if not (kl[2] > lo[2] + 0.5 and kl[2] < hi[2] - 0.5):
            continue
        if not (kl[0] >= lo[0] - 0.5 and kh[0] <= hi[0] + 0.5
                and kl[1] >= lo[1] - 0.5 and kh[1] <= hi[1] + 0.5):
            continue
        out = []
        if kl[2] - lo[2] > 0.4:
            out.append(part('%s/base' % tag, 'deck',
                            [lo[0], lo[1], lo[2]], [hi[0], hi[1], kl[2]]))
        for ax in (0, 1):
            if kl[ax] - lo[ax] > 0.4:
                out.append(part('%s/wall%d-.%s' % (tag, ax, k['name'][:18]), 'deck',
                                [lo[0] if ax else lo[0], lo[1] if ax else lo[1], kl[2]]
                                if False else [lo[0], lo[1], kl[2]],
                                [kl[0] if ax == 0 else hi[0],
                                 kl[1] if ax == 1 else hi[1], hi[2]]))
            if hi[ax] - kh[ax] > 0.4:
                out.append(part('%s/wall%d+.%s' % (tag, ax, k['name'][:18]), 'deck',
                                [kh[0] if ax == 0 else lo[0],
                                 kh[1] if ax == 1 else lo[1], kl[2]],
                                [hi[0], hi[1], hi[2]]))
        return out
    return [part(tag, 'deck', lo, hi)]


def well_parts(inst, meta, lattice, prefix='deck', tip_box=False):
    """孔板 / 枪头盒：底板 +（孔板才有的）井格隔墙 + 外裙边。

    lattice=True  ：行/列之间加隔墙，孔口 = 孔面径（用来判「吸头 vs 孔壁」）
    lattice=False ：只留外壁 + 底板，内部当空腔（枪头盒里本来就插着枪头）
    """
    name = inst['name']
    lo, hi = list(inst['lo']), list(inst['hi'])
    ox, oy = lo[0], lo[1]
    zb = float(meta.get('z_bottom') or (lo[2] + 1.0))
    zt = float(meta.get('z_top') or hi[2])
    zb = min(max(zb, lo[2]), hi[2])
    zt = min(max(zt, zb), hi[2])
    # 枪头盒：盒壁不可能高过 `.xcmp` 里的最高合法针尖位 ZMax —— 否则软件自己规划的
    # 那次取头动作（针尖走到 ZMax）就会撞上自己的盒壁。所以盒壁顶 = min(Dimension.z, ZMax)。
    # 实测：MCA96 盒 Dimension 106 / ZMax 92.2 -> 顶部 13.8mm 是开口区，头部要伸进来；
    #       FCA 200ul 托盘 Dimension 16.3 / ZMax 18.3 -> min 后不变（行为零改动）。
    if tip_box:
        gx = lw.load_xcmp_geometry(inst.get('component_guid'))
        zmax = ((gx or {}).get('z_heights') or {}).get('ZMax')
        if zmax is not None:
            zt = min(zt, max(lo[2], lo[2] + float(zmax)))
    tag = '%s:%s' % (prefix, name)
    out = [part('%s/base' % tag, 'well', [lo[0], lo[1], lo[2]], [hi[0], hi[1], zb])]
    rows = int(meta.get('rows') or 0)
    cols = int(meta.get('cols') or 0)
    px = abs(float(meta.get('pitch_x') or 9.0))
    py = abs(float(meta.get('pitch_y') or 9.0))
    a1x = float(meta.get('a1_x') or 0.0)
    a1y = float(meta.get('a1_y') or 0.0)
    rd = -1.0 if float(meta.get('row_dir') or 1) < 0 else 1.0
    wd = float(meta.get('well_diam') or 0.0)
    if lattice and rows >= 1 and cols >= 1 and px > 0 and py > 0:
        tx = max(0.6, px - (wd if wd > 0 else px * 0.78))
        ty = max(0.6, py - (wd if wd > 0 else py * 0.78))
        # a1_x / a1_y 是**耗材自身坐标系**里的首孔中心，要平移回世界
        xb = sorted(ox + a1x + (i - 0.5) * px for i in range(cols + 1))
        yb = sorted(oy + a1y + (i - 0.5) * rd * py for i in range(rows + 1))
        fx0, fx1 = xb[0] - tx / 2.0, xb[-1] + tx / 2.0
        fy0, fy1 = yb[0] - ty / 2.0, yb[-1] + ty / 2.0
        for i, y in enumerate(yb):          # 横向隔墙
            out.append(part('%s/row%d' % (tag, i), 'well',
                            [max(fx0, lo[0]), y - ty / 2.0, zb],
                            [min(fx1, hi[0]), y + ty / 2.0, zt]))
        for i, x in enumerate(xb):          # 纵向隔墙
            out.append(part('%s/col%d' % (tag, i), 'well',
                            [x - tx / 2.0, max(fy0, lo[1]), zb],
                            [x + tx / 2.0, min(fy1, hi[1]), zt]))
        # 外裙边（孔区之外、板子之内）
        if fx0 - lo[0] > 0.4:
            out.append(part('%s/skirtX-' % tag, 'well', [lo[0], lo[1], zb], [fx0, hi[1], zt]))
        if hi[0] - fx1 > 0.4:
            out.append(part('%s/skirtX+' % tag, 'well', [fx1, lo[1], zb], [hi[0], hi[1], zt]))
        if fy0 - lo[1] > 0.4:
            out.append(part('%s/skirtY-' % tag, 'well',
                            [max(fx0, lo[0]), lo[1], zb], [min(fx1, hi[0]), fy0, zt]))
        if hi[1] - fy1 > 0.4:
            out.append(part('%s/skirtY+' % tag, 'well',
                            [max(fx0, lo[0]), fy1, zb], [min(fx1, hi[0]), hi[1], zt]))
        return out
    # 外壁一圈
    for ax in (0, 1):
        th = min(2.0, (hi[ax] - lo[ax]) / 4.0)
        l0, h0 = list(lo), list(hi)
        h0[ax] = lo[ax] + th
        h0[2] = zt          # 盒壁顶：枪头盒按 ZMax 截过（见上面 tip_box 分支）
        l0[2] = zb
        out.append(part('%s/wall%d-' % (tag, ax), 'well', l0, h0))
        l1, h1 = list(lo), list(hi)
        l1[ax] = hi[ax] - th
        l1[2] = zb
        h1[2] = zt
        out.append(part('%s/wall%d+' % (tag, ax), 'well', l1, h1))
    return out


def shell_parts():
    buf = open(SHELL_BIN, 'rb').read()
    magic, nv, nf = struct.unpack_from('<III', buf, 0)
    if magic != 0x4D455348:
        return []
    pos = np.frombuffer(buf, dtype='<f4', count=nv * 3, offset=16).reshape(nv, 3)
    lo = [float(v) for v in pos.min(axis=0)]
    hi = [float(v) for v in pos.max(axis=0)]
    t = SHELL_WALL
    out = []
    for ax in (0, 1):
        l0, h0 = list(lo), list(hi)
        h0[ax] = lo[ax] + t
        out.append(part('shell:Myrius1080/wall%d-' % ax, 'shell', l0, h0))
        l1, h1 = list(lo), list(hi)
        l1[ax] = hi[ax] - t
        out.append(part('shell:Myrius1080/wall%d+' % ax, 'shell', l1, h1))
    out.append(part('shell:Myrius1080/top', 'shell',
                    [lo[0], lo[1], hi[2] - t], [hi[0], hi[1], hi[2]]))
    return out


# ------------------------------------------------------------------ 模型
class Model:
    """一个 body = 一组刚性部件（同一 body 内的接触 MuJoCo 自动跳过）。"""

    def __init__(self):
        self.bodies = []
        self.index = {}

    def body(self, name):
        if name not in self.index:
            self.index[name] = len(self.bodies)
            self.bodies.append(dict(name=name, parts=[]))
        return self.index[name]

    def add(self, body, p):
        self.bodies[self.body(body)]['parts'].append(p)

    def xml(self, excludes):
        L = ['<mujoco>', '  <option gravity="0 0 0"/>', '  <size memory="1G"/>',
             '  <worldbody>']
        for bi, b in enumerate(self.bodies):
            L.append('    <body name="b%d">' % bi)
            L.append('      <freejoint/>')
            for p in b['parts']:
                L.append('      <geom type="box" size="%.4f %.4f %.4f" pos="%.4f %.4f %.4f"/>'
                         % (p['size'][0], p['size'][1], p['size'][2],
                            p['ctr'][0], p['ctr'][1], p['ctr'][2]))
            L.append('    </body>')
        L.append('  </worldbody>')
        if excludes:
            L.append('  <contact>')
            for a, b in excludes:
                L.append('    <exclude body1="b%d" body2="b%d"/>' % (a, b))
            L.append('  </contact>')
        L.append('</mujoco>')
        return '\n'.join(L)

    def compile(self, excludes):
        m = mujoco.MjModel.from_xml_string(self.xml(excludes))
        return m, mujoco.MjData(m)

    def geom_map(self):
        out, g = [], 0
        for bi, b in enumerate(self.bodies):
            for pi in range(len(b['parts'])):
                out.append((bi, pi))
        return out


# ------------------------------------------------------------------ 逐帧位姿
def arm_pose(f, key):
    """该帧这条臂的吸头锚点世界坐标（mm）。优先用 frames[].arms（新字段）。"""
    cfg = ARM_CFG[key]
    a = cfg['anchor']
    arms = f.get('arms') or {}
    if key in arms:
        o = arms[key]
        return float(o.get('x', f['tx'])), float(o.get('y', f['ty'])), float(o.get('z', f['tz']))
    if f.get('arm') == key:
        return float(f['tx']), float(f['ty']), float(f['tz'])
    return a[0] + cfg['x0'], a[1] + cfg['parkY'], a[2] + cfg['parkZ']


def frame_deltas(f, layers_by_arm):
    """-> {body_name: (dx,dy,dz)}：**按轴层级累积平移**。

        X_AXIS      只加 X
        Y / Y0..Y7  加 X + Y（挂在 X 层下面）
        Z/HEAD/R/GRIPPER_*  加 X + Y + Z（挂在 Y 层下面，跟随父级）
    """
    out = {}
    for k in ARMS:
        L = layers_by_arm.get(k) or {}
        x, y, z = arm_pose(f, k)
        a = ARM_CFG[k]['anchor']
        tip_len = float(f.get('tip_len') or 0.0) if (f.get('arm') == k and f.get('has_tips')) else 0.0
        dx, dy = x - a[0], y - a[1]
        dz = (z + FINGER_DROP) if k == 'cga' else (z + tip_len - a[2])
        for g in L:
            if g == 'X_AXIS':
                v = (dx, 0.0, 0.0)
            elif g == 'Y_AXIS':
                v = (dx, dy, 0.0)
            else:
                v = (dx, dy, dz)
            out['arm_%s_%s' % (k, g)] = v
        if k == 'cga':
            out['arm_cga_finger_l'] = (dx, dy, dz)
            out['arm_cga_finger_r'] = (dx, dy, dz)
        if f.get('arm') == k and f.get('has_tips') and tip_len > 0:
            out['tips_%s_%g' % (k, round(tip_len, 1))] = (x, y, z)
    return out


# ------------------------------------------------------------------ 组装
def build(timeline_path, deck_path, verbose=False):
    tl = json.load(open(timeline_path, encoding='utf-8'))
    layers_all, head_slabs_all = arm_layers_cached()
    comps = load_components(deck_path)
    meta = tl.get('labware_meta') or {}
    frames = tl['frames']
    moves = tl.get('moves') or []

    byname = {c['name']: c for c in comps}
    vis = [c for c in comps if not any(h in (c['name'] or '') for h in HIDDEN)]
    allowed = allowed_pairs(comps, moves)

    # ---- 被搬的板
    moved = {}
    for mv in moves:
        c = byname.get(mv.get('name'))
        if c is None:
            continue
        moved[c['name']] = dict(name=c['name'], lo=list(c['lo']), hi=list(c['hi']),
                                size=list(c['size']), fg=c.get('fg') or '',
                                src=list(mv['from']), dst=list(mv['to']),
                                f0=int(mv['f0']),
                                rel=int(mv.get('release_frame') if mv.get('release_frame') is not None
                                        else mv['f1']))

    mdl = Model()
    mdl.body('deck')
    for c in vis:
        if c['name'] in moved:
            continue
        m = meta.get(c['name'])
        if m and _is_well_labware(c, m):
            t = lw.lookup(m.get('type') or '')
            for p in well_parts(c, m, bool(t is not None and t.kind == 'plate'),
                                tip_box=bool(t is not None and t.kind == 'tips')):
                mdl.add('deck', p)
            continue
        # 没有孔阵列、但 .xcmp 给了真实腔体形状的件（滑槽/清洗站/废液盒）：挖空
        cp = cavity_parts(c)
        if cp:
            for p in cp:
                mdl.add('deck', p)
            continue
        kids = [k for k in vis if k is not c
                and k['lo'][0] >= c['lo'][0] - 0.5 and k['hi'][0] <= c['hi'][0] + 0.5
                and k['lo'][1] >= c['lo'][1] - 0.5 and k['hi'][1] <= c['hi'][1] + 0.5]
        for p in hollow(c, kids):
            mdl.add('deck', p)
    for p in shell_parts():
        mdl.add('shell', p)

    # ---- 被搬的板：独立刚体，局部坐标以板的最小角为原点
    for nm, mv in moved.items():
        o = mv['lo']
        m = meta.get(nm)
        parts = []
        if m and _is_well_labware(mv, m):
            t = lw.lookup(m.get('type') or '')
            parts = well_parts(mv, m, bool(t is not None and t.kind == 'plate'), 'carry',
                               tip_box=bool(t is not None and t.kind == 'tips'))
        else:
            parts = [part('carry:%s' % nm, 'plate', mv['lo'], mv['hi'])]
        for p in parts:
            p = dict(p, ctr=[p['ctr'][i] - o[i] for i in range(3)])
            mdl.add('carry:%s' % nm, p)

    # ---- 三臂（按轴层）
    layers_by_arm = {}
    for k in ARMS:
        L = layers_all.get(k)
        if not L:
            continue
        layers_by_arm[k] = L
        a = ARM_CFG[k]['anchor']
        for g, (lo, hi) in L.items():
            tag = 'arm:%s/%s' % (k, g)
            body = 'arm_%s_%s' % (k, g)
            if k == 'cga' and g == 'GRIPPER_HEAD':
                # GRIPPER_HEAD 的 AABB 在 Y 上是 ±59.5（119mm），比 SBS 载架 95mm 的
                # 槽距还宽 —— 那段是 R 轴旋转护罩，不在钳口那一层。真正下到板边的是
                # GRIPPER_LEFT/RIGHT（±36.8）与两片指片，所以这一层不建。
                continue
            if k == 'liha' and g == 'Z_AXIS':
                # 底部一段是 8 根细吸液杆：按细杆建，否则吸头进孔会被判成穿透
                z1 = min(lo[2] + Z_SPLIT_ROD, hi[2])
                mdl.add(body, part(tag + '-rod', 'arm',
                                   [a[0] - ROD_HALF, a[1] - ROD_HALF, lo[2]],
                                   [a[0] + ROD_HALF, a[1] + ROD_HALF, z1]))
                mdl.add(body, part(tag + '-body', 'arm', [lo[0], lo[1], z1], hi))
                continue
            if k == 'mca96' and g == 'HEAD' and (head_slabs_all.get(k) or []):
                # 头部按**实测网格切片**建（见 head_slabs() 的说明）：
                # 一整个 200x149x210 的大方块会把'头部下表面 104x68'这件事抹掉，
                # 取枪头时必然假穿透盒壁。切片属于同一个 body，所以位姿仍由
                # frame_deltas() 的 arm_mca96_HEAD 一条驱动。
                for si, (slo, shi) in enumerate(head_slabs_all[k]):
                    mdl.add(body, part('%s.slab%d' % (tag, si), 'arm', slo, shi))
                continue
            mdl.add(body, part(tag, 'arm', lo, hi))
        if k == 'cga':
            for side, sgn in (('l', -1.0), ('r', 1.0)):
                y0 = sgn * GRIP_HALF
                y1 = sgn * (GRIP_HALF + FINGER_T)
                mdl.add('arm_cga_finger_%s' % side,
                        part('arm:cga/finger_%s' % side, 'gripper',
                             [0.4 - 13.0, min(y0, y1), -86.35],
                             [0.4 + 13.0, max(y0, y1), -33.5]))

    # ---- 枪头：每种 (臂, tip_len) 一套；同一 body 内相对位置恒定
    tip_keys = set()
    for f in frames:
        if f.get('has_tips') and float(f.get('tip_len') or 0.0) > 0:
            k = 'mca96' if int(f.get('channels') or 0) >= 96 else 'liha'
            tip_keys.add((k, round(float(f['tip_len']), 1)))
    for k, L in sorted(tip_keys):
        prof = TIP_PROFILES['1000' if L >= 80 else '200' if L >= 48 else '50']
        body = 'tips_%s_%g' % (k, L)
        mdl.body(body)
        if k == 'liha':
            slots = [(0.0, (3.5 - c) * CH_PITCH) for c in range(8)]
        else:
            slots = [((c - 5.5) * CH_PITCH, (r - 3.5) * CH_PITCH)
                     for r in range(8) for c in range(12)]
        for si, (sx, sy) in enumerate(slots):
            t0 = 'arm:%s/tip%d' % (k, si)
            mdl.add(body, part(t0 + '.cone', 'tips',
                               [sx - prof['tip'] * 1.5, sy - prof['tip'] * 1.5, 0.0],
                               [sx + prof['tip'] * 1.5, sy + prof['tip'] * 1.5, L * 0.70]))
            mdl.add(body, part(t0 + '.neck', 'tips',
                               [sx - prof['mid'] * 1.2, sy - prof['mid'] * 1.2, L * 0.55],
                               [sx + prof['mid'] * 1.2, sy + prof['mid'] * 1.2, L * 0.72]))
            mdl.add(body, part(t0 + '.collar', 'tips',
                               [sx - prof['collar'], sy - prof['collar'], L * 0.70],
                               [sx + prof['collar'], sy + prof['collar'], L]))

    for bi, b in enumerate(mdl.bodies):
        mdl.index.setdefault(b['name'], bi)

    # ---- 同一条臂的部件之间不判碰撞（本来就是拧在一起的）
    excludes = []
    for k in ARMS:
        bs = [bi for bi, b in enumerate(mdl.bodies)
              if b['name'].startswith('arm_%s_' % k) or b['name'].startswith('tips_%s_' % k)]
        for i in range(len(bs)):
            for j in range(i + 1, len(bs)):
                excludes.append((bs[i], bs[j]))
    # 台面与机箱都是**不动的机器结构**：外壳只是一层包络近似（壁厚 SHELL_WALL），
    # 与台面框体在数据上本来就互相嵌入。动画不可能造成这一对，所以不参与判定。
    if 'deck' in mdl.index and 'shell' in mdl.index:
        excludes.append((mdl.index['deck'], mdl.index['shell']))
    m, d = mdl.compile(excludes)
    gmap = mdl.geom_map()

    # 每个刚体各自一个远离工作区的停泊槽（避免"停泊体之间"互相碰撞）
    base = np.zeros((len(mdl.bodies), 7))
    for bi in range(len(mdl.bodies)):
        base[bi] = [bi * 20000.0, -1.0e6, -1.0e6, 1.0, 0.0, 0.0, 0.0]
    for nm in ('deck', 'shell'):
        if nm in mdl.index:
            base[mdl.index[nm]] = [0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0]
    base = base.ravel()
    d.qpos[:] = base

    fps = defaultdict(int)
    hits = []
    t0 = time.time()
    for i, f in enumerate(frames):
        q = base.copy()
        dels = frame_deltas(f, layers_by_arm)
        for name, v in dels.items():
            bi = mdl.index.get(name)
            if bi is None:
                continue
            q[7 * bi:7 * bi + 3] = v
            q[7 * bi + 3:7 * bi + 7] = [1, 0, 0, 0]
        # 夹爪指：按**闭合钳口**外形建模（±GRIP_HALF..±(GRIP_HALF+FINGER_T)）。
        # 张开量不建模：指片无论怎么张，都必须放得进 95mm 的 SBS 载架槽距
        # （85.5mm 板 + 两侧各 ≤4.75mm），否则那台机器本身就不成立；
        # viewer 里的 FINGER_OPEN=10mm/侧 是视觉夸张，不是可用的几何约束。
        # 被搬的板
        for nm, mv in moved.items():
            bi = mdl.index.get('carry:%s' % nm)
            if bi is None:
                continue
            if i < mv['f0']:
                p3 = mv['src']
            elif i <= mv['rel']:
                # 板挂在夹爪下面：位姿必须跟**该帧夹爪的实际位姿**（arms[臂]）走，
                # 而不是跟着 tx/ty/tz —— 过渡帧上两者不同，用 tx 会让板跑到爪外面去。
                ka = f.get('arm') if f.get('arm') in ARMS else 'cga'
                ka = 'cga' if ka != 'cga' and f.get('arms') and 'cga' in f['arms'] else ka
                ax = (f.get('arms') or {}).get(ka) or {}
                gx = float(ax.get('x', f['tx']))
                gy = float(ax.get('y', f['ty']))
                gz = float(ax.get('z', f['tz']))
                off = min(max(mv['size'][2] * 0.55, 2.0), mv['size'][2])
                p3 = [gx - mv['size'][0] / 2.0, gy - mv['size'][1] / 2.0, gz - off]
            else:
                p3 = mv['dst']
            q[7 * bi:7 * bi + 3] = p3
            q[7 * bi + 3:7 * bi + 7] = [1, 0, 0, 0]
        d.qpos[:] = q
        mujoco.mj_kinematics(m, d)
        mujoco.mj_collision(m, d)
        best = {}
        for ci in range(d.ncon):
            c = d.contact[ci]
            if c.dist >= -CONTACT_EPS:
                continue
            b1, p1 = gmap[int(c.geom1)]
            b2, p2 = gmap[int(c.geom2)]
            o1 = mdl.bodies[b1]['parts'][p1]['obj']
            o2 = mdl.bodies[b2]['parts'][p2]['obj']
            if o1 > o2:
                o1, o2 = o2, o1
            cur = best.get((o1, o2))
            if cur is None or c.dist < cur[0]:
                best[(o1, o2)] = (float(c.dist), [float(v) for v in c.pos])
        for (o1, o2), (dist, pos) in best.items():
            kind = kind_of(o1, o2)
            verdict, why = classify(o1, o2, kind, -dist, allowed)
            hits.append(dict(frame=i, a=o1, b=o2, kind=kind,
                             depth_mm=round(-dist, 2),
                             verdict=verdict, why=why,
                             pos=[round(v, 2) for v in pos]))
        fps[i] = d.ncon
    return tl, hits, dict(frames=len(frames), geoms=int(m.ngeom), bodies=int(m.nbody),
                          secs=round(time.time() - t0, 2),
                          allowed=len(allowed),
                          _dbg=dict(mdl=mdl, m=m, d=d, gmap=gmap,
                                    layers=layers_by_arm, moved=moved, meta=meta))


def classify(a, b, kind, depth, allowed):
    """一次接触算「正常贴合」还是「真穿透」。返回 (verdict, why)。

    expected_contact（允许）：
      * relation：白名单关系 —— 耗材 vs 它的直接父载架（巢/台面段）、被搬的板 vs
        源巢/目标巢。板本来就坐在巢的凹槽里（7mm 巢 Z0..15、板 Z7..23，重叠 8mm 是
        设计上的嵌合），AABB 必然重叠；
      * depth<=PEN_EPS：2mm 以内的贴合 —— 夹爪指贴到巢壁顶沿这类真实轻接触。
    penetration（必须清零）：
      * arm-arm / tips-arm / tips-wells 只要 > CONTACT_EPS(0.5mm) 就算 —— 这三类
        几何上根本没有"该贴"的地方；
      * arm/gripper/tips/plate vs deck、臂 vs 外壳… 深度 > 2mm 就算 —— 2mm 以上
        不可能是"贴合"，只能是指片/枪头/板体扎进了别的实体。
    """
    if frozenset((_inst(a), _inst(b))) in (allowed or set()):
        return 'expected_contact', 'relation'
    if kind in STRICT_KINDS:
        return ('penetration' if depth > CONTACT_EPS else 'expected_contact',
                'depth_strict')
    return ('penetration' if depth > PEN_EPS else 'expected_contact'), 'depth'


def _cls(o):
    if o.startswith('arm:'):
        if '/tip' in o:
            return 'tips'
        if '/finger' in o:
            return 'gripper'
        return 'arm'
    if o.startswith('carry:'):
        return 'plate'
    if o.startswith('shell:'):
        return 'shell'
    return 'deck'


def kind_of(a, b):
    ca, cb = _cls(a), _cls(b)
    if ca == cb == 'arm':
        return 'arm-arm'
    if ca == 'tips' or cb == 'tips':
        o = cb if ca == 'tips' else ca
        return 'tips-%s' % ('wells' if o in ('deck', 'plate') else o)
    if ca == 'gripper' or cb == 'gripper':
        o = cb if ca == 'gripper' else ca
        return 'gripper-%s' % ('deck' if o in ('deck', 'plate') else o)
    if ca == 'plate' or cb == 'plate':
        o = cb if ca == 'plate' else ca
        return 'plate-%s' % ('deck' if o == 'deck' else o)
    if ca == 'shell' or cb == 'shell':
        o = cb if ca == 'shell' else ca
        return '%s-shell' % ('arm' if o == 'arm' else o)
    return '%s-deck' % (ca if ca != 'deck' else cb)


# ------------------------------------------------------------------ 报告
def _summarise(rows, top, title):
    pairs = {}
    for h in rows:
        p = pairs.setdefault((h['a'], h['b']),
                             dict(kind=h['kind'], n=0, maxd=0.0, frames=[], pos=None))
        p['n'] += 1
        p['frames'].append(h['frame'])
        if h['depth_mm'] > p['maxd']:
            p['maxd'] = h['depth_mm']
            p['pos'] = h['pos']
    order = sorted(pairs.items(), key=lambda kv: -kv[1]['maxd'])
    print('  %s：%d 组 / %d 条' % (title, len(pairs), len(rows)))
    if not pairs:
        return
    print('  %-44s %-40s %5s %9s  %s' % ('对象 A', '对象 B', '帧数', '最大深度', '帧号示例'))
    for (a, b), p in order[:top]:
        print('  %-44s %-40s %5d %8.2fmm  %s'
              % (a[:44], b[:40], p['n'], p['maxd'],
                 ','.join(str(x) for x in p['frames'][:8])))


def report(hits, stats, label, out_json, top=20, all_pairs=False):
    pen = [h for h in hits if h.get('verdict') == 'penetration']
    exp = [h for h in hits if h.get('verdict') != 'penetration']
    print('-' * 100)
    print('MuJoCo 碰撞检测  %s' % label)
    print('  帧数=%d  几何体=%d  刚体=%d  用时=%.2fs  '
          '穿透(penetration)=%d 条  贴合(expected_contact)=%d 条  '
          '嵌合白名单=%d 组关系'
          % (stats['frames'], stats['geoms'], stats['bodies'], stats['secs'],
             len(pen), len(exp), stats.get('allowed', 0)))
    if pen:
        _summarise(pen, top, '真穿透 penetration（必须清零）')
    if exp:
        _summarise(exp, min(top, 8), '预期贴合 expected_contact（不判失败）')
    agg = {}
    for h in hits:
        q = agg.setdefault((h['kind'], h['verdict'], h.get('why', '')), [0, 0.0])
        q[0] += 1
        q[1] = max(q[1], h['depth_mm'])
    if agg:
        print('  按 kind / 判定 / 依据 汇总：')
        for (k, v, w), (n, mx) in sorted(agg.items(),
                                         key=lambda kv: (kv[0][1] != 'penetration', -kv[1][1])):
            print('    %-16s %-18s %-14s %6d 条  最大 %7.2f mm' % (k, v, w, n, mx))
    if all_pairs:
        print('  逐条：')
        for h in hits:
            print('    fr%-5d %-42s %-34s %7.2fmm %-18s %s'
                  % (h['frame'], h['a'][:42], h['b'][:34], h['depth_mm'],
                     h.get('verdict'), h['pos']))
    if out_json:
        json.dump(hits, open(out_json, 'w', encoding='utf-8'), ensure_ascii=False)
        print('  -> %s' % out_json)
    return not pen


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--timeline', default='')
    ap.add_argument('--deck', default=DECK_TREE)
    ap.add_argument('--out', default='')
    ap.add_argument('--top', type=int, default=20)
    ap.add_argument('--all-pairs', action='store_true')
    a = ap.parse_args()
    if not os.path.exists(a.deck):
        print('缺台面树 %s（先跑 tools/run_all.py）' % a.deck)
        return 2
    if a.timeline:
        jobs = [(os.path.basename(a.timeline), a.timeline,
                 a.out or os.path.join(OUT, 'mujoco_collision.json'))]
    else:
        jobs = []
        for t, o in (('timeline_nl.json', 'mujoco_collision.json'),
                     ('timeline_demo_full.json', 'mujoco_collision_demo_full.json')):
            p = os.path.join(OUT, t)
            if os.path.exists(p):
                jobs.append((t, p, os.path.join(OUT, o)))
        if not jobs:
            print('缺 out/timeline_nl.json（先跑 tools/nl2anim.py）')
            return 2
    ok = True
    print('=' * 100)
    print('MuJoCo 刚体碰撞门禁（%d 套产物）' % len(jobs))
    for label, tl, oj in jobs:
        _, hits, stats = build(tl, a.deck)
        ok = report(hits, stats, label, oj, a.top, a.all_pairs) and ok
    print('=' * 100)
    print('verdict: %s' % ('PASS（0 穿透）' if ok else 'FAIL（有穿透，见上表）'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
