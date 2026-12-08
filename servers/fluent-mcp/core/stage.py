# -*- coding: utf-8 -*-
"""执行过程 -> 动画轨迹（P4 的核心，**不需要手臂 X0**）。

为什么不需要 X0：动画只由「吸头锚点该在哪儿」决定。设静姿态锚点为 A（世界坐标，
从 MCA96 的 HEAD part 直接算），某一步要求锚点到 T，则整条手臂的刚性平移就是
T - A —— X0（手臂沿 X 的安装落位）只影响静姿态本身，在差分里被消掉。

输入
  ir        : core/ir.py 的 Protocol（JSON），步骤含 get_tips/aspirate/dispense/drop_tips
  tree      : core/worktable.py 的产物（out/wt_*.json），提供耗材实例的真实位姿
  arm scene : tools/x3d_quick.py 的产物（out/sc_arm_yup.json），提供 HEAD 锚点

输出
  timeline.json  面向 web/viewer.html：
      { "fps", "anchor":[x,y,z], "frames":[{"tx","ty","tz","op","label"}], "events":[...],
        "bindings": {...}, "report": {...} }

用法
  python core/stage.py protocols/serial_dilution_4step.json out/wt_full.json out/timeline.json \
         [--arm out/sc_arm_yup.json] [--clearance 60] [--dip 15]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))  # project root
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))     # servers/fluent-mcp
sys.path.insert(0, HERE)

from core import labware as lw          # noqa: E402
from core.ir import Protocol            # noqa: E402

DECK_W, DECK_D = 1979.0, 606.5
FPS = 24


# ================================================================== 真机运动参数
# 来源：system.config（环境变量 FLUENT_INSTRUMENT_CONFIG）
#
# 每条 <Configuration Type="...TeMotionDriveConfiguration" IdSuffix="MODULE:<n>/FUNCTION:<m>">
# 的**子元素** `<IdSuffix>LIHA:1/DRIVE:X</IdSuffix>` 就写着它驱动的是哪台器件的哪根轴。
# —— 「这些块里没有轴名」（docs/26 §三点十三 / docs/27）是**错的**：当时看的是
# Configuration 的 IdSuffix **属性**（只有 MODULE/FUNCTION），没看子元素。本轮实测
# 29 条 TeMotionDriveConfiguration **全部**带子元素 IdSuffix，轴映射是证实的，不是猜的。
# 复核命令（一次跑完，证据落在 out/_scratch/tecan_motion_axes.txt）：
#     python out\_scratch\dump_tecan_motion.py
#
# 单位：mm/s 与 mm/s²。依据（三条互相独立）：
#   1) 同块 <IsLinearAxis>true</IsLinearAxis>，且 <MoveableRange> 与台面毫米坐标同量级：
#      LIHA:1/DRIVE:X 83..1532（台面 X 0..1979）、MCA:1,384/DRIVE:X 起点 259.5、
#      CGA:1/DRIVE:X 起点 436、MCA Z 起点 26.5；
#   2) <LihaSetupConfiguration><NomRangeY>505</NomRangeY>/<NomRangeZ>228.5 同样是毫米行程；
#   3) 同族字段 <ConstantTorque><SpeedGetDiTis>125 / <SpeedDropDiTis>250 在本项目里已按
#      mm/s 用通（docs/26 §三点十三 实测「每帧约 7mm ≈ 125 mm/s @24fps」）。
#
# 保守性（**必读**）：MaxSpeed / MaxAcceleration 取的是 <ReducedMovementData> 里的值
# —— 那是 Tecan「降速/示教」模式允许的上限（同块 <MaxForceFactor>0.2</MaxForceFactor>）；
# 硬件包络在 <ChargeDefinitions><SpeedRange><Max>（1000/900/780/450… mm/s）与
# <AccelerationRange><Max>（1500/900/5450… mm/s²）里。取 Reduced = 取保守下限，
# 与 docs/27 记录的区别一致。液体类别给的横移 MoveSpeed=450 mm/s **高于** LIHA X 的
# 200 mm/s，所以这里以驱动限值为准，不被液体类别抬高（真机也是取两者的小值）。
#
# 取值：(v_max mm/s, a_max mm/s², 来源)
MOTION_DRIVE = {
    'liha': {
        'x': (200.0, 300.0, 'MODULE:0/FUNCTION:1 = LIHA:1/DRIVE:X（已证实）'),
        'y': (120.0, 280.0,
              'LIHA 在本文件的 29 条驱动里**没有** DRIVE:Y（只有 X/E,0-1/P,0-7/Z,0-7）'
              ' -> 映射未证实，取本文件 Y 轴驱动 MaxSpeed{100,140} / '
              'MaxAcceleration{200,360} 的中位数 120/280'),
        'z': (90.0, 440.0, 'MODULE:2..5/FUNCTION:1,2 = LIHA:1/DRIVE:Z,0..7（已证实，8 通道同值）'),
    },
    'mca96': {
        'x': (180.0, 180.0, 'MODULE:36/FUNCTION:1 = MCA:1,384/DRIVE:X（已证实）'),
        'y': (100.0, 200.0, 'MODULE:37/FUNCTION:1 = MCA:1,384/DRIVE:Y（已证实）'),
        'z': (30.0, 60.0, 'MODULE:39/FUNCTION:1 = MCA:1,384/DRIVE:Z（已证实）'),
    },
    'cga': {
        'x': (200.0, 300.0, 'MODULE:52/FUNCTION:1 = CGA:1/DRIVE:X（已证实）'),
        'y': (140.0, 360.0, 'MODULE:48/FUNCTION:1 = CGA:1/DRIVE:Y（已证实）'),
        'z': (120.0, 360.0, 'MODULE:49/FUNCTION:1 = CGA:1/DRIVE:Z（已证实）'),
    },
}
MOTION_AXES = ('x', 'y', 'z')
MOTION_N_MIN, MOTION_N_MAX = 2, 90      # 每段帧数上下限（帧数由曲线算，不写死 6/8/10）
MOTION_PROFILE = 'trapezoid'            # 梯形；d 不够升到 v_max 时自动退化为三角形

# 每段帧数上限现在可以调（tools/nl2anim.py --motion-n-max / core.stage.set_motion_n_max）。
# **默认不设上限**（n_max=None）：帧数由真机梯形曲线自己决定，于是任何一帧任何一轴
# 都不会超过 v_max —— HUD 上的 "v / v_max" 从此不会出现 2.7 倍这种数字。
# 以前默认 90：横移最长的一段（1190 mm / 120 mm/s）按真机要 249 帧，被压成 90 帧 =
# **2.77 倍速**，画面里就是"某段突然变快"。这种压缩现在只有显式传 --motion-n-max 才会
# 发生，且一律记进 timeline.motion_clips[]（f0/f1/理论帧数/实际帧数/倍率），不静默。
MOTION_N_MAX_DEFAULT = None
MOTION_LIMITS = {'n_max': MOTION_N_MAX_DEFAULT,
                 'n_max_source': 'default(真机限速：不压缩，帧数由梯形曲线决定)'}


def set_motion_n_max(n_max=None, source=None):
    """设定每段帧数上限。n_max=None -> 回到默认（不压缩）。

    传 'auto'/0 也是不压缩；传数字则按该上限压缩（压缩会记进 motion_clips[]）。
    """
    if n_max is None:
        MOTION_LIMITS['n_max'] = MOTION_N_MAX_DEFAULT
        MOTION_LIMITS['n_max_source'] = 'default(真机限速：不压缩，帧数由梯形曲线决定)'
    elif str(n_max).lower() == 'auto' or int(n_max) == 0:
        MOTION_LIMITS['n_max'] = None            # None = 不设上限
        MOTION_LIMITS['n_max_source'] = 'auto(不压缩，与真机 1:1)'
    else:
        MOTION_LIMITS['n_max'] = max(int(n_max), MOTION_N_MIN)
        MOTION_LIMITS['n_max_source'] = 'cli(--motion-n-max %d)' % MOTION_LIMITS['n_max']
    return MOTION_LIMITS['n_max']


def motion_params(arm='liha'):
    """时间轴顶层 motion_params：该协议的 (v_max, a_max) 与出处。

    顶层 x/y/z 取**主执行臂**的值（这些协议里真正做吸排的是 LiHa）；三臂全套在
    per_arm 里，前端/检查器想按臂取就取 per_arm。
    """
    lim = MOTION_DRIVE.get(arm) or MOTION_DRIVE['liha']
    out = {ax: {'v_max': lim[ax][0], 'a_max': lim[ax][1], 'source': lim[ax][2]}
           for ax in MOTION_AXES}
    out['arm'] = arm
    out['profile'] = MOTION_PROFILE
    out['fps'] = FPS
    out['n_range'] = [MOTION_N_MIN, MOTION_LIMITS.get('n_max') or 0]
    out['n_max'] = MOTION_LIMITS.get('n_max')
    out['n_max_source'] = MOTION_LIMITS.get('n_max_source')
    out['units'] = 'mm/s, mm/s^2'
    out['source'] = (
        'system.config TeMotionDriveConfiguration/<ReducedMovementData> '
        '(<MaxSpeed>/<MaxAcceleration>)；轴映射由同块子元素 <IdSuffix> 证实；'
        '主执行臂 %s；曲线 %s，帧数 n=ceil(t_total*fps) 夹在 [%d,%d]；'
        'LiHa 的 Y 轴在本文件里没有驱动配置，取 Y 轴驱动中位数（映射未证实）'
        % (arm, MOTION_PROFILE, MOTION_N_MIN, MOTION_N_MAX))
    out['per_arm'] = {a: {ax: {'v_max': v[0], 'a_max': v[1], 'source': v[2]}
                          for ax, v in MOTION_DRIVE[a].items()} for a in MOTION_DRIVE}
    # v/a 的口径（换臂并发避让之后必须写清楚）：顶层 frames[i].v/.a 只描述**执行臂的
    # 工具点**（吸头锚点），因为协议语义上"当前这一步"只有一条臂；另外两条臂在做避让，
    # 它们的运动在 frames[i].arms[k].v 里（该臂自己的速度标量）。
    out['v_semantics'] = ('frames[i].v/.a = 当帧**执行臂工具点**的指令速度/加速度'
                          '（梯形曲线，减速为负）；停泊/避让/纯停留帧为 0')
    out['arm_v_semantics'] = ('frames[i].arms[k].v = **该臂自己**当帧的速度标量 mm/s'
                              '（锚点位姿的逐帧位移 × fps），换臂并发时两条臂各自有值')
    return out


def trap_profile(dist, v_max, a_max):
    """一段直线运动的梯形速度曲线参数（距离不够升到 v_max 就退化成三角形）。"""
    d = abs(float(dist))
    v_max = max(float(v_max), 1e-6)
    a_max = max(float(a_max), 1e-6)
    if d <= 0.0:
        return dict(d=0.0, v_peak=0.0, a_acc=a_max, a_dec=a_max,
                    t_acc=0.0, t_cruise=0.0, t_total=0.0, d_acc=0.0, shape='none')
    v_peak = min(v_max, math.sqrt(a_max * d))     # 三角形: v=sqrt(a*d)；梯形: v=v_max
    t_acc = v_peak / a_max
    d_acc = 0.5 * v_peak * t_acc
    t_cruise = max(0.0, (d - 2.0 * d_acc) / v_peak)
    return dict(d=d, v_peak=v_peak, a_acc=a_max, a_dec=a_max, t_acc=t_acc,
                t_cruise=t_cruise, t_total=2.0 * t_acc + t_cruise, d_acc=d_acc,
                shape=('trapezoid' if t_cruise > 1e-9 else 'triangle'))


def trap_state(p, t):
    """曲线上的 (s, v, a)：位移 mm、速度 mm/s、加速度 mm/s²（减速段为负）。"""
    a, vp, ta, tc = p['a_acc'], p['v_peak'], p['t_acc'], p['t_cruise']
    t = min(max(float(t), 0.0), p['t_total'])
    if t <= ta:
        return 0.5 * a * t * t, a * t, a
    if t <= ta + tc:
        return p['d_acc'] + vp * (t - ta), vp, 0.0
    tr = p['t_total'] - t
    return p['d'] - 0.5 * a * tr * tr, a * tr, -a


def trap_samples(dist, v_max, a_max, fps=None, lo=None, hi=None, clip_out=None):
    """按 fps 采样梯形曲线 -> [(u, v, a)]，u=位移系数(0..1]，v/a 为 mm/s、mm/s²。

    帧数 n = clamp(ceil(t_total*fps), [lo,hi])——**由曲线自己决定**，不再是固定 6/8/10。
    被上下限截断时，采样时间仍是 t_total 均匀分 n 份，所以 v 峰值会低于真机（动画变快）。
    截断**不再静默**：`clip_out` 是调用方给的 list，被上限压过就追加一条
        {'d','v_max','a_max','n_theory','n','ratio','shape','v_peak'}
    ratio = 理论帧数 / 实际帧数（>1 就是这一段被压缩的倍率）。
    """
    fps = float(fps or FPS)
    lo = MOTION_N_MIN if lo is None else int(lo)
    hi = MOTION_LIMITS.get('n_max') if hi is None else int(hi)
    p = trap_profile(dist, v_max, a_max)
    if p['d'] <= 1e-6 or p['t_total'] <= 0.0:
        return [(1.0, 0.0, 0.0)] * max(lo, 1)
    n_theory = max(lo, int(math.ceil(p['t_total'] * fps - 1e-9)))
    n = n_theory if hi is None else max(lo, min(hi, n_theory))
    if clip_out is not None and n_theory > n:
        clip_out.append(dict(d=round(float(dist), 3), v_max=float(v_max),
                             a_max=float(a_max), n_theory=int(n_theory), n=int(n),
                             ratio=round(n_theory / float(max(n, 1)), 4),
                             shape=p['shape'], v_peak=round(p['v_peak'], 3)))
    out = []
    for k in range(1, n + 1):
        s, v, a = trap_state(p, p['t_total'] * k / float(n))
        out.append((min(max(s / p['d'], 0.0), 1.0), v, a))
    out[-1] = (1.0, 0.0, 0.0)
    return out


# ------------------------------------------------------------------ tree access
def walk(node, out):
    out.append(node)
    for c in node.get('children') or []:
        walk(c, out)


def load_instances(tree_path):
    """worktable tree -> [{name, kind, matrix, size, labware, type}]"""
    d = json.load(open(tree_path, encoding='utf-8'))
    roots = d.get('worktables') or d.get('roots') or []
    nodes = []
    for r in roots:
        walk(r, nodes)
    out = []
    for n in nodes:
        if n.get('kind') != 'component':
            continue
        M = n.get('matrix')
        if not M:
            continue
        out.append(dict(
            name=(n.get('name') or '').strip(),
            uid=n.get('uid'),
            size=n.get('size') or [0, 0, 0],
            pos=[float(M[0][3]), float(M[1][3]), float(M[2][3])],
            matrix=M,
            labware=n.get('labware'),
            functional_group=n.get('functional_group') or '',
            footprint=n.get('footprint') or '',
            component_guid=n.get('component_guid'),
            # 场景里能不能画出几何：枪头盒选择要靠它（MCA96 的盒子 mesh_guid 为空）
            mesh_guid=n.get('mesh_guid'),
            mesh_name=n.get('mesh_name'),
        ))
    return out, d.get('meta', {})


# ------------------------------------------------------------------ binding
def norm(s):
    return ''.join(ch for ch in (s or '').lower() if ch.isalnum())


def bind(protocol, instances):
    """IR labware label -> real worktable instance (exact, then fuzzy type)."""
    by_name = {norm(i['name']): i for i in instances}
    used = set()
    table, unmatched = {}, []
    for lab in protocol.labware:
        cand = by_name.get(norm(lab.label))
        why = 'exact'
        if cand is None:
            toks = [t for t in ''.join(ch if ch.isalnum() else ' ' for ch in lab.ltype.lower()).split() if t]
            best, bs = None, 0
            for i in instances:
                if i['uid'] in used:
                    continue
                nm = ''.join(ch if ch.isalnum() else ' ' for ch in i['name'].lower())
                sc_ = sum(1 for t in toks if t in nm.split() or t in nm)
                if sc_ > bs:
                    best, bs = i, sc_
            cand = best if bs > 0 else None
            why = 'fuzzy(%d/%d)' % (bs, len(toks))
        if cand is None:
            unmatched.append(lab.label)
            continue
        used.add(cand['uid'])
        table[lab.label] = dict(name=cand['name'], uid=cand['uid'], pos=cand['pos'],
                                size=cand['size'],
                                # 深拷贝：搬板会改矩阵平移列，浅引用会污染全局实例表
                                matrix=[row[:] for row in cand['matrix']] if cand.get('matrix') else None,
                                matched_by=why, type=lab.ltype,
                                # 组件模板 GUID：孔几何（ZBottom/腔体形状）全靠它去查 .xcmp
                                component_guid=cand.get('component_guid'))
    return table, unmatched


def local_to_world(inst, dx, dy, dz=0.0):
    """component-local mm -> worktable mm (honours the node's rotation)."""
    M = inst.get('matrix')
    if M:
        R = [[M[i][j] for j in range(3)] for i in range(3)]
        t = [M[i][3] for i in range(3)]
        out = [t[i] + R[i][0] * dx + R[i][1] * dy + R[i][2] * dz for i in range(3)]
    else:
        p = inst['pos']
        out = [p[0] + dx, p[1] + dy, p[2] + dz]
    return out


def target_for(inst, wells, ltype, clearance, dip, mode):
    """Return (x, y, z) of the head anchor for a step.

    The component origin is its minimum corner (verified: FrameSideWallLeft sits at
    x=-95 with size 90, i.e. it occupies -95..-5), so well offsets are added in the
    component's own frame and then rotated by the node matrix.

    mode: 'top' -> above the wells (transport / tip pick approach)
          'dip' -> inside the well (aspirate / dispense)
    """
    t = lw.lookup(ltype)
    xy = None
    if t is not None and wells:
        w = lw.parse_well_list(wells)
        if w:
            first = t.well_xy(w[0])
            if first:
                xy = first
    if xy is None:
        xy = (inst['size'][0] / 2.0, inst['size'][1] / 2.0)
    top = inst['size'][2] if inst['size'][2] > 0 else 0.0
    base = local_to_world(inst, xy[0], xy[1], 0.0)
    z = inst['pos'][2] + top + (clearance if mode == 'top' else -dip)
    return [round(base[0], 2), round(base[1], 2), round(z, 2)]


# ------------------------------------------------------------------ anchor
def _node_points(sc, node):
    """一个 scene 节点（含 matrix/scale）的世界顶点；读不到返回 None。"""
    spec = sc['meshes'].get(node['mesh']) or {}
    p = spec.get('obj')
    if not p or not os.path.exists(p):
        return None
    V = []
    with open(p, encoding='utf-8', errors='replace') as fh:
        for line in fh:
            if line.startswith('v '):
                a = line.split()
                V.append([float(a[1]), float(a[2]), float(a[3])])
    if not V:
        return None
    V = np.asarray(V) * float(node.get('scale', 1.0))
    M = np.asarray(node['matrix'], dtype=float)
    return (M[:3, :3] @ V.T).T + M[:3, 3]


def _stack(sc, sel):
    pts = [_node_points(sc, n) for n in sel]
    pts = [p for p in pts if p is not None]
    return np.vstack(pts) if pts else None


def head_anchor(arm_scene, part_filter='HEAD'):
    """吸头锚点（世界 mm）：静姿态下"吸头尖端"落在哪儿。

    三种真实命名层级各有一条精准口径（`--axis asis` 的 Tecan 台面坐标系）：
      * Mca96: `HEAD` 节点包围盒底面中心          （96 通道头）
      * LiHa : `Z0_AXIS` 最低顶点簇中心           （8 根吸液杆，实测 ≈ [0,0,0]）
      * Cga  : `GRIPPER_HEAD` 包围盒底面中心      （夹爪，实测 ≈ [0,0,-34.5]）
    都不存在时退回"整个模型的最低顶点簇"，并在返回值里说明用的是哪种口径 —— 不猜。

    返回 (anchor, n_parts)。
    """
    sc = json.load(open(arm_scene, encoding='utf-8'))
    nodes = sc['nodes']

    def bottom_centre(sel):
        allp = _stack(sc, sel)
        if allp is None:
            return None
        lo, hi = allp.min(axis=0), allp.max(axis=0)
        return [round(float((lo[0] + hi[0]) / 2.0), 2),
                round(float((lo[1] + hi[1]) / 2.0), 2),
                round(float(lo[2]), 2)], len(sel)

    head = [n for n in nodes if n.get('axis') == 'HEAD']
    if head:
        # 96 通道头：锚点必须是**吸头座所在的那个下表面**的中心，不能整块外壳 AABB
        # 的中心。实测 Mca96.x3d：整个 HEAD 的 AABB 是 x -91..109 / y -66.1..82.9
        # （中心 (9.0, 8.4)），但那个 +109 的极值来自 z 63..77 的一个侧向支架
        # （1190 个顶点）；**最低 10 mm**（吸头座面）只有 104.2×68.2、中心
        # (-2.45, -3.1)。96 个吸头的阵列就挂在这个面上（阵列 99×63，居中对齐后
        # 两侧余量 2.6/2.6 mm），所以用整块 AABB 中心会把头部整体画偏 11.5 mm ——
        # 96 通道取枪头时头部下表面因此探出枪头盒内壁（MuJoCo 实测 13.8 mm 穿透）。
        allp = _stack(sc, head)
        if allp is not None:
            zmin = float(allp[:, 2].min())
            low = allp[allp[:, 2] <= zmin + 10.0]
            if len(low) >= 10:
                return [round(float((low[:, 0].min() + low[:, 0].max()) / 2.0), 2),
                        round(float((low[:, 1].min() + low[:, 1].max()) / 2.0), 2),
                        round(zmin, 2)], len(head)
        r = bottom_centre(head)
        if r:
            return r
    z0 = [n for n in nodes if n.get('axis') == 'Z_AXIS' and n.get('channel') == 0]
    if z0:
        allp = _stack(sc, z0)
        if allp is not None:
            zmin = float(allp[:, 2].min())
            low = allp[allp[:, 2] <= zmin + 3.0]      # 最低那一簇 = 吸头座
            return [round(float(low[:, 0].mean()), 2),
                    round(float(low[:, 1].mean()), 2),
                    round(zmin, 2)], len(z0)
    gh = [n for n in nodes if n.get('axis') == 'GRIPPER_HEAD']
    if gh:
        r = bottom_centre(gh)
        if r:
            return r
    # ---- 兜底：没有语义轴信息（老场景 / 未重导出的模型）
    if part_filter and not any(part_filter in (n.get('label') or '') for n in nodes):
        part_filter = ''
    if part_filter:
        sel = [n for n in nodes if part_filter in (n.get('label') or '')]
        r = bottom_centre(sel) if sel else None
        if r:
            return r
    allp = _stack(sc, nodes)
    if allp is None:
        raise SystemExit('no parts found in %s' % arm_scene)
    zmin = float(allp[:, 2].min())
    low = allp[allp[:, 2] <= zmin + 20.0]
    return [round(float(low[:, 0].mean()), 2), round(float(low[:, 1].mean()), 2),
            round(zmin, 2)], len(nodes)


def all_arm_anchors(arms_map):
    """三臂各自锚点：{'mca96': [...], 'liha': [...], 'cga': [...]}（缺模型就不出现）"""
    out = {}
    for key in ('mca96', 'liha', 'cga'):
        path = (arms_map or {}).get(key)
        if not path or not os.path.exists(path):
            continue
        try:
            out[key] = head_anchor(path)[0]
        except SystemExit:
            continue
    return out


# ------------------------------------------------------------------ liquid
class Liquid:
    """按体积算液面高度（几何来自真实 `.xcmp`，不再用一个常数当插入深度）。

    每个绑定耗材的几何口径：
      xcmp 的 `Dimension` + `Pipettable/PositionOfFirstWell` + `X/YNumberOfWells`
      + `X/YSpacing` + `ZHeights{ZBottom,...}` + `CavityDefinition/ShapeList`
      -> z_bottom（世界 Z = pos[2] + ZBottom）、z_top（= pos[2] + size_z）、
         well_depth、shapes（可多段叠加）、z_heights、well_diam、a1_x/a1_y、row_dir。

    注意真实的 Row A 在**后排**：96 Well Flat 的 `PositionOfFirstWell.Y = 74.24`
    （板深 85.48），因此 `YSpacing = -9`、`row_dir = -1`（Row H 在前排 Y=11.24）。
    以前按 a1_y=11.24 递增排，孔位集合一样但"第几排"的语义是反的。

    没有 xcmp 时退回"孔容量 / 孔深"的名义截面积，并明确降低精度（不是静默猜）。
    """

    def __init__(self, protocol, table):
        self.vol = {}                 # 'label|well' -> µL（逐孔记账，test_pipeline 依赖它）
        self.geo = {}                 # 台面实例名 -> 几何口径
        self.extras = {'labware_meta': {}, 'liquid_ops': [], 'tip_ops': []}
        init = (protocol.meta or {}).get('initial_volume_ul') or {}
        for ir_label, info in table.items():
            inst = info['name']              # 一切以台面实例名为键（绑定可能是 fuzzy）
            t = lw.lookup(info.get('type') or '')
            size = [float(x or 0.0) for x in (info.get('size') or [0, 0, 0])[:3]]
            while len(size) < 3:
                size.append(0.0)
            pos = [float(x or 0.0) for x in (info.get('pos') or [0, 0, 0])[:3]]
            while len(pos) < 3:
                pos.append(0.0)
            gx = lw.load_xcmp_geometry(info.get('component_guid'))
            shapes = list((gx or {}).get('shapes') or [])
            zh = dict((gx or {}).get('z_heights') or {})
            size_x, size_y, size_z = size
            zb_off = zh.get('ZBottom')
            if zb_off is None:
                zb_off = min(3.5, max(size_z * 0.2, 0.0))
            z_bottom = pos[2] + float(zb_off)
            z_top = pos[2] + max(size_z, float(zb_off) + 0.1)
            well_depth = max(1.0, z_top - z_bottom)
            first = (gx or {}).get('first_well') or None
            sp = (gx or {}).get('spacing') or {}
            pitch_x = abs(float(sp.get('x') or (t.pitch_x if t else 9.0) or 9.0))
            pitch_y = abs(float(sp.get('y') or (t.pitch_y if t else 9.0) or 9.0))
            if first is not None:
                a1_x = float(first.get('x') or 0.0)
                a1_y = float(first.get('y') or 0.0)
            else:
                a1_x = float(t.a1_x) if t else size_x / 2.0
                a1_y = float(t.a1_y) if t else size_y / 2.0
            row_dir = -1 if (first is not None and a1_y > size_y / 2.0) else 1
            nw = (gx or {}).get('n_wells') or {}
            rows = int(nw.get('y') or (t.rows if t else 8) or 8)
            cols = int(nw.get('x') or (t.cols if t else 12) or 12)
            circ = lw.cavity_total_volume(shapes) if shapes else 0.0
            cap = float(circ or (t.capacity_ul if t else 350.0) or 0.0)
            well_diam = lw.well_diam_from_shapes(shapes) if shapes else 0.0
            if well_diam <= 0:
                well_diam = round(min(pitch_x, pitch_y) * 0.7, 4)
            # 没有真实腔体时，用"名义容量 / 孔深"当截面积
            area = (cap / well_depth) if cap > 0 and well_depth > 0 else 25.0
            self.geo[inst] = dict(
                type=info.get('type') or '', uid=info.get('uid'),
                component_guid=info.get('component_guid'),
                pos=list(pos), size=list(size), matrix=info.get('matrix'),
                shapes=shapes, z_heights=zh,
                z_bottom=round(z_bottom, 4), z_top=round(z_top, 4),
                depth=round(well_depth, 4), area=round(area, 6),
                well_diam=well_diam, a1_x=a1_x, a1_y=a1_y, row_dir=row_dir,
                pitch_x=pitch_x, pitch_y=pitch_y, rows=rows, cols=cols,
                capacity_ul=round(cap, 3), source=('xcmp' if gx else 'nominal'),
            )
            # 初始液量可能挂在 IR 名上（示例协议），也可能挂在实例名上（自然语言）
            v0 = float(init.get(ir_label, init.get(inst, 0.0)) or 0.0)
            self.vol[inst] = v0
            self.geo[inst]['initial_vol_ul'] = v0

    # ---------------- 账 ----------------
    @staticmethod
    def _key(label, well):
        return '%s|%s' % (label, (well or '*').split(',')[0])

    def _base(self, label, well):
        """逐孔优先，回落到整件（先写成 label 优先，导致打进去的量永远读不到 —— 已修）"""
        k = self._key(label, well)
        if k in self.vol:
            return self.vol[k]
        return self.vol.get(label, 0.0)

    # ---------------- 几何 ----------------
    def well_local_xy(self, label, well):
        """孔在**耗材自身坐标系**里的 XY（mm）；孔名不合法返回 None。"""
        g = self.geo.get(label)
        w = (well or '').strip().upper()
        if not g or len(w) < 2 or w[0] not in lw.ROWS_16 or not w[1:].isdigit():
            return None
        r, c = lw.ROWS_16.index(w[0]), int(w[1:]) - 1
        if r < 0 or c < 0 or r >= g['rows'] or c >= g['cols']:
            return None
        return (g['a1_x'] + c * g['pitch_x'], g['a1_y'] + r * g['row_dir'] * g['pitch_y'])

    def height(self, label, well=None):
        """液面高度（mm，**相对孔底 z_bottom**）。"""
        g = self.geo.get(label)
        if not g:
            return 0.0
        return lw.height_for_volume(self._base(label, well), g['shapes'],
                                   fallback_area=g['area'], max_depth=g['depth'])

    def tip_z(self, label, well=None, margin=2.0, mode='aspirate'):
        """吸头尖端的世界 Z（mm）。

        aspirate : 液面下浸 margin（默认 2.0），夹在 [z_bottom+0.5, z_top-0.8]
        dispense : 液面上 h+1.0，夹在 [z_bottom+0.8, z_top-0.5]
        mix      : h*0.45，夹在 [z_bottom+0.8, z_top-1.0]
        浅孔不扎穿、深孔不悬空（以前固定 dip=15mm，96 孔板孔深只有 10.9mm）。
        """
        g = self.geo.get(label)
        if not g:
            return None
        h = self.height(label, well)
        zb, zt = g['z_bottom'], g['z_top']
        if mode == 'dispense':
            z, lo_b, hi_b = zb + h + 1.0, zb + 0.8, zt - 0.5
        elif mode in ('mix', 'wet'):
            z, lo_b, hi_b = zb + h * 0.45, zb + 0.8, zt - 1.0
        else:
            z, lo_b, hi_b = zb + max(h - float(margin), 0.5), zb + 0.5, zt - 0.8
        if hi_b < lo_b:                       # 极浅的孔：上下界不交叉
            return round(zb + max(0.2, g['depth'] * 0.5), 2)
        return round(min(max(z, lo_b), hi_b), 2)

    def apply(self, label, well, delta_ul):
        # 一步可能盖多孔（8 通道一列 = "A1,B1,...,H1"），逐孔记账；
        # 以前 _key() 只取逗号列表的第一孔，分列展开后 8 孔里只有 1 孔被记账。
        names = lw.parse_well_list(well) if well else []
        if len(names) > 1:
            for w in names:
                k = self._key(label, w)
                cur = self.vol[k] if k in self.vol else self.vol.get(label, 0.0)
                self.vol[k] = max(0.0, cur + float(delta_ul or 0.0))
            return
        k = self._key(label, well)
        cur = self.vol[k] if k in self.vol else self.vol.get(label, 0.0)
        self.vol[k] = max(0.0, cur + float(delta_ul or 0.0))


# ------------------------------------------------------------------ 三臂调度（避让 / 停泊）
# 三臂共用同一条 X 龙门导轨，**X_AXIS 层本体**在 Y/Z 上几乎整幅覆盖（实测：mca96
# Y=-5..747 / Z=341.9..585.5，liha Y=-20.7..757.3 / Z=344..947.7，cga Y=-9..741.5 /
# Z=344..863.3），所以两条臂唯一能互不接触的办法就是**X 上不重叠**。
# 下面两个数是从 out/sc_*.json 的 X_AXIS 节点层实测的世界 AABB（tools/check_mujoco.py
# 会从同一份模型重新推导并在门禁里核对，漂了会被抓到）：
#   ARM_X_HW  : X 半宽
#   ARM_X_OFF : X 层盒子中心相对"吸头锚点 X"的偏移（= 模型中心 - anchor_x）
ARM_X_HW = {'mca96': 111.5, 'liha': 64.0, 'cga': 63.5}
# mca96 的 X 层 AABB 中心 = 1.0（世界），减掉锚点 x（第 39 轮改为 -2.45，以前是 9.0）
# 就是 +3.45；旧值 -8.0 是配旧锚点算的，锚点一改这里必须跟着改，否则净空算错 11.45mm。
ARM_X_OFF = {'mca96': 3.45, 'liha': -0.5, 'cga': 0.4}
# 停泊位（该臂吸头锚点的世界坐标）= 各臂 anchor + viewer 的 x0/parkY/parkZ。
# 停泊时 Z 抬到 225~240（台面最高件是 155 的废液滑道，够安全），Y 退到 460~468 的后排。
ARM_PARK = {
    'liha':  (277.5, 460.0, 240.0),
    # mca96 的停泊 X = 实测归零 X（557.3）+ 该臂锚点 x（head_anchor() = -2.45，
    # 第 39 轮改用"吸头座下表面中心"，以前误用整块外壳 AABB 中心 9.0）。
    # 这两者必须一起改：调度按 ARM_X_HW/OFF 算 X 净空，而 check_mujoco 与前端
    # 按 anchor+x0 摆停泊位；只改一处会把 8mm 的净空吃掉 11.45mm（实测穿 3.45mm）。
    'mca96': (554.85, 468.4, 230.0),
    'cga':   (940.1, 460.0, 225.5),
}
ARM_GAP = 8.0        # 两臂 X 之间的安全余量（mm）
ARM_RAMP = 8         # 换位过渡帧数（会自动收缩到"能通过逐帧校验"的最大值）


def _ax_iv(x, key):
    """吸头锚点 X = x 时，该臂 X 层盒子占的 X 区间。"""
    o, h = ARM_X_OFF[key], ARM_X_HW[key]
    return (float(x) + o - h, float(x) + o + h)


def _iv_clear(a, b, gap=ARM_GAP):
    return (a[1] + gap <= b[0]) or (b[1] + gap <= a[0])


def _phase_sweep(frames, i0, i1, key):
    lo, hi = 1e18, -1e18
    for i in range(i0, i1 + 1):
        a, b = _ax_iv(frames[i]['tx'], key)
        lo, hi = min(lo, a), max(hi, b)
    return (lo, hi)


# 三臂沿 X 的**先后顺序在整个协议里不能变**：X 上一旦有两条臂互换位置，它们必然
# 在某一帧穿过去（间距检测会抓到）。所以调度先枚举 6 种顺序，再为每条臂求一个
# **全程不变的停泊位**（躲开别人的作业扫掠区间），最后逐帧校验 + 平滑过渡。
def _x_lo(prev_box_hi, key, gap=ARM_GAP):
    """盒子必须落在 prev_box_hi 右侧 -> 吸头锚点 X 的下界。"""
    return prev_box_hi + gap - ARM_X_OFF[key] + ARM_X_HW[key]


def _x_hi(next_box_lo, key, gap=ARM_GAP):
    """盒子必须落在 next_box_lo 左侧 -> 吸头锚点 X 的上界。"""
    return next_box_lo - gap - ARM_X_OFF[key] - ARM_X_HW[key]


def _parks_for_order(order, sweep, rest):
    """给定全程不变的 X 先后顺序，求每条臂的停泊位。不可行返回 None。

    sweep: {arm: (box_lo, box_hi)} —— 该臂**执行时**扫过的 X 盒子区间（不执行就没有）

    约束只发生在「一条在作业、另一条在停泊」以及「两条都停泊」这两种情形
    —— 两条臂永远不会同时作业（每帧只有一条执行臂），所以两个作业扫掠之间
    不需要互不重叠（它们只在时间上错开）。
    对顺序相邻的 A(左) < B(右)：
        A 作业、B 停泊 : box_hi(sweep_A) + gap <= box_lo(park_B)
        B 作业、A 停泊 : box_hi(park_A) + gap <= box_lo(sweep_B)
        两条都停泊     : box_hi(park_A) + gap <= box_lo(park_B)

    ⚠️ 第 83 轮修：左边那条臂的**实际占位**是「扫掠区间 ∪ 停泊盒子」的并集 ——
    停泊位可能落在自己扫掠区间的外面（比如停泊位在扫掠右侧 70 mm），
    只按扫掠算会让右边那条臂的停泊位压进左边那条的停泊盒子（实测重叠 127 mm）。
    """
    parks = {}
    for i, A in enumerate(order):
        low = -1e18
        for B in order[:i]:
            hi_b = None
            if B in sweep:
                hi_b = sweep[B][1]
            if B in parks:
                pb = _ax_iv(parks[B], B)[1]
                hi_b = pb if hi_b is None else max(hi_b, pb)
            if hi_b is not None:
                low = max(low, _x_lo(hi_b, A))
        high = 1e18
        for B in order[i + 1:]:
            if B in sweep:
                high = min(high, _x_hi(sweep[B][0], A))
            if B in parks:                        # 已经排好的右邻居也要让
                high = min(high, _x_hi(_ax_iv(parks[B], B)[0], A))
        if low > high + 1e-9:
            return None
        parks[A] = round(min(max(rest[A], low), high), 2)
    return parks


# ================================================================== 并发避让调度
# 老实现：换臂时用**固定 8 帧**（ARM_RAMP）把"让位/进场"两个位移一起走完。
#   实测 timeline_nl.json 开头 liha.x: 458.2 -> 585.8 -> ... -> 1536.8（8 帧走 1078 mm
#   = 3064~4966 mm/s），而 LiHa X 的 v_max 只有 200 mm/s —— 超限 15~25 倍，全时间轴
#   183 个「帧-轴」组合超限。真机不可能 0.3 秒横穿台面。
#
# 新实现（**并发窗口 + 真机梯形曲线**）：
#   1) 把"某条臂必须待在作业位"的帧钉住（= 它执业的帧），其余帧对它就是**空闲窗口**；
#   2) 每段换位按 (v_max, a_max) 用 trap_profile/trap_state 算曲线，铺进窗口；
#      窗口够长 -> 真机曲线；窗口更长 -> 降巡航速度把整段铺满（更慢更安全）；
#      窗口比真机需要的还短 -> **延长帧**（在截止帧后插"换臂过渡帧"），并在
#      timeline.motion_clips[] 记 reason='arm_dispatch'（n_theory/n/ratio）；
#   3) 两条臂可以**同时**移动（这正是并发：A 让位的同时 B 进场），但每一帧都要过
#      X 净空校验（X_AXIS 层在 Y/Z 上整幅覆盖，X 不重叠才真的不重叠）；
#   4) 任何一帧出现净空不足 -> 把进场的那条臂再往后推几帧（继续延长），不硬塞。
#
# 关键取舍（写进 docs/37）：时间轴**从 t=0 起就是作业位**，取头前的归位移动不在
# 本时间轴的帧范围里，所以第一段**不需要**"预滚"—— 老实现的那 8 帧进场斜坡纯属
# 装置（把 t<0 的移动强行塞进 f0..f7），删掉它，帧数不变，速度也不再超限。


def _shift_rec(rec, at, k):
    """插帧之后，把一条记录里的帧号字段整体后移 k。"""
    if not isinstance(rec, dict):
        return
    for key in ('frame', 'f0', 'f1', 'grab_frame', 'release_frame'):
        v = rec.get(key)
        if isinstance(v, int) and not isinstance(v, bool) and v >= at:
            rec[key] = v + k


def _insert_frames(frames, events, at, k):
    """在 at 处插入 k 帧"换臂过渡帧"（复制 at-1 的工具姿态，标 dispatch_hold）。

    为什么这些帧要独立的身份：它们**不属于任何一条臂的作业路径** —— 上一段作业
    已经做完、下一段还没开始，两条臂只是在这段时间里换位。
    - 若把它们算成上一条臂的作业帧，那条臂的"让位窗口"恒等于 0（永远不够）；
    - arm=None 让前端/检查器都不会误认为"某条臂正在执行某一步"；
    - 工具点 tx/ty/tz 保持复制值、v/a 归零：这一段没有人在走液路，也没有"工具目标"。
    """
    k = int(k)
    if k <= 0 or at <= 0 or at > len(frames):
        return None
    src = frames[at - 1]
    for _ in range(k):
        f = dict(src)
        f['arm'] = None
        f['v'] = 0.0
        f['a'] = 0.0
        f['dispatch_hold'] = True
        f.pop('clip', None)
        frames.insert(at, f)
    for e in events:
        _shift_rec(e, at, k)
    return (int(at), k)


def _pose_at(frames, i):
    f = frames[i]
    return (float(f['tx']), float(f['ty']), float(f['tz']))


def _slow_v(d, a_max, T):
    """把距离 d 铺满 T 秒所需的巡航速度（同样 a_max，只是不到 v_max）。

    解 d/v + v/a = T 的较小根；T 比"三角曲线"还短时返回 sqrt(a*d)（真机最快）。
    """
    disc = T * T - 4.0 * d / max(a_max, 1e-9)
    if disc <= 0.0:
        return math.sqrt(max(a_max * d, 0.0))
    return 0.5 * a_max * (T - math.sqrt(disc))


def _axis_curve(dist, v_max, a_max, n, fps=None):
    """把 dist 分成 n 帧的位移系数（0..1]），**任何一帧的轴速度都不超过 v_max**。

    窗口够长   -> 真机梯形曲线（v_max 封顶）；
    窗口更长   -> 降巡航速度铺满整个窗口（更慢，换臂更安全）；
    窗口更短   -> 返回 None：物理上做不到，调用方必须延长窗口，不许压缩。
    """
    fps = float(fps or FPS)
    n = int(n)
    if n <= 0:
        return []
    d = abs(float(dist))
    if d <= 1e-9:
        return [1.0] * n
    # 0.9995：给"输出保留两位小数"留 0.05% 余量 —— 否则四舍五入能把某一帧从
    # 199.99 抬到 200.01 mm/s，自检里就会冒出 1.0008 这种"技术上超了"的噪声。
    v_max = float(v_max) * 0.9995
    T = n / fps
    p = trap_profile(d, v_max, a_max)                 # 真机最快曲线
    if p['t_total'] > T + 1e-9:
        return None
    if p['t_total'] < T - 1e-9:                       # 窗口富裕：放慢铺满
        v = min(float(v_max), _slow_v(d, a_max, T))
        if v < p['v_peak'] - 1e-9:
            ta = v / max(a_max, 1e-9)
            p = dict(d=d, v_peak=v, a_acc=a_max, a_dec=a_max, t_acc=ta,
                     t_cruise=max(0.0, T - 2.0 * ta), t_total=T,
                     d_acc=0.5 * v * ta, shape='trapezoid')
    out = []
    for k in range(1, n + 1):
        s, _v, _a = trap_state(p, p['t_total'] * k / float(n))
        out.append(min(max(s / d, 0.0), 1.0))
    out[-1] = 1.0
    return out


def _need_frames(arm, src, dst, fps=None):
    """这段三维位移按该臂各轴 (v_max, a_max) 最少要几帧（各轴取最大）。"""
    fps = float(fps or FPS)
    need = MOTION_N_MIN
    for ai, ax in enumerate(MOTION_AXES):
        d = abs(float(dst[ai]) - float(src[ai]))
        if d <= 1e-9:
            continue
        v_max, a_max, _s = MOTION_DRIVE[arm][ax]
        p = trap_profile(d, v_max, a_max)
        need = max(need, int(math.ceil(p['t_total'] * fps - 1e-9)))
    return need


def _dist3(a, b):
    return math.sqrt(sum((float(b[i]) - float(a[i])) ** 2 for i in range(3)))


def _blocks(frames, arms):
    """每条臂"被钉在作业位"的连续帧段 [(i0, i1)]。

    `dispatch_hold` 的帧不算任何臂的作业帧（换臂过渡时两条臂都在动，谁也没有
    "必须待在这儿"的要求）——这正是"可用窗口"的判据：**该臂在这段里自身不需要移动**。
    """
    out = {A: [] for A in arms}
    for i, f in enumerate(frames):
        k = f.get('arm')
        if k not in arms or f.get('dispatch_hold'):
            continue
        b = out[k]
        if b and b[-1][1] == i - 1:
            b[-1][1] = i
        else:
            b.append([i, i])
    return {A: [(int(a), int(b)) for a, b in v] for A, v in out.items()}


def _hold_windows(frames, arms, min_len=3):
    """停留窗口：同一 `arm` 连续多帧 tx/ty/tz 完全相同的连续段（吸/排/混匀/触底）。"""
    out = []
    cur = None

    def close():
        if cur and cur[2] - cur[1] + 1 >= min_len:
            out.append(dict(arm=cur[0][0], f0=cur[1], f1=cur[2],
                            frames=cur[2] - cur[1] + 1,
                            pose=[round(cur[0][1], 2), round(cur[0][2], 2),
                                  round(cur[0][3], 2)]))

    for i, f in enumerate(frames):
        k = f.get('arm')
        if k not in arms or f.get('dispatch_hold'):
            close()
            cur = None
            continue
        key = (k, round(float(f['tx']), 3), round(float(f['ty']), 3),
               round(float(f['tz']), 3))
        if cur and cur[0] == key:
            cur[2] = i
        else:
            close()
            cur = [key, i, i]
    close()
    return out


def _pin_others(frames, blocks, A, arms):
    """每帧是否被**别的臂**钉在作业位。

    这条掩码就是"窗口"的判据：一段位移只能铺在"别的臂不会被我撞到"的帧里 ——
    别的臂钉在作业位时，它的 X 是死的，我从它身上穿过去就是穿模。
    """
    m = [False] * len(frames)
    for B in arms:
        if B == A:
            continue
        for (i0, i1) in blocks[B]:
            for i in range(i0, i1 + 1):
                m[i] = True
    return m


def _segments(pin, lo, hi):
    """[lo,hi] 里"别的臂没被钉住"的连续帧段列表 [[a,b], ...]。"""
    segs, cur = [], None
    for i in range(max(int(lo), 0), int(hi) + 1):
        if pin[i]:
            if cur:
                segs.append(cur)
                cur = None
        else:
            if cur is None:
                cur = [i, i]
            else:
                cur[1] = i
    if cur:
        segs.append(cur)
    return segs


def _pick_window(pin, lo, hi, need, kind):
    """在 [lo,hi] 里挑一段可用窗口。

    进场(entry) 取**最靠后**的一段（贴着 deadline 收尾 -> 让上一条臂先走）；
    让位/换位取**最靠前**的一段（越早让开越好）。优先挑装得下 need 的段；
    一段都不够长就挑最长的那段（剩下的交给延长帧）。
    """
    lo, hi = max(int(lo), 0), int(hi)
    if hi < lo:
        return lo, lo - 1
    segs = _segments(pin, lo, hi)
    if not segs:
        return lo, lo - 1                  # 一帧空闲都没有：窗口退化，必须延长
    fit = [s for s in segs if s[1] - s[0] + 1 >= need]
    if fit:
        seg = fit[-1] if kind == 'entry' else fit[0]
    else:
        seg = max(segs, key=lambda s: (s[1] - s[0], s[0] if kind == 'entry' else -s[0]))
    return seg[0], seg[1]


def _plan_moves(frames, blocks, park, arms):
    """每条臂的位移需求（帧号口径）：进场 entry / 段间换位 relocate / 让位 exit。

      entry   : 停泊姿态 -> 下一段首帧姿态；窗口 = 该段之前的空闲帧（别的臂不钉住的）
                （**该段从 f0 就开始 -> 不生成需求**：时间轴起点就在作业位）
      relocate: 上一段末帧姿态 -> 下一段首帧姿态；窗口 = 两段之间
      exit    : 最后一段末帧姿态 -> 停泊姿态；ddl = 别的臂最早开工帧 - 1

    `at` 是"窗口不够时往哪儿插帧"：一律插在截止帧之后（进场 = 该段首帧前，
    让位 = 别的臂开工前）—— 插出来的是换臂过渡帧（dispatch_hold），谁都不钉。
    """
    n = len(frames)
    rest_pose = {A: (float(park[A]), float(ARM_PARK[A][1]), float(ARM_PARK[A][2]))
                 for A in arms}
    specs = []
    for A in arms:
        bl = blocks[A]
        pin = _pin_others(frames, blocks, A, arms)

        def add(kind, src, dst, lo, ddl0):
            need = _need_frames(A, src, dst)
            rel, ddl = _pick_window(pin, lo, ddl0, need, kind)
            specs.append(dict(arm=A, kind=kind, src=src, dst=dst, rel=rel, ddl=ddl,
                              at=max(1, min(int(ddl0) + 1, n)), need=need,
                              d=round(_dist3(src, dst), 2)))

        for bi, (i0, i1) in enumerate(bl):
            if bi == 0 and i0 == 0:
                continue                    # 时间轴起点就在作业位：不需要预滚
            if bi == 0:
                add('entry', rest_pose[A], _pose_at(frames, i0), 0, i0 - 1)
                continue
            prev_i1 = bl[bi - 1][1]
            # 中间夹着别人的作业段 -> 先**让位到停泊位**，等别人做完再**进场**。
            # 不能一步换位（prev 姿态 -> 下一段首帧姿态）直着走过去：那条直线会横穿
            # 别人正在作业的 X 区（实测 liha 1536 -> 409 与 cga 1819 -> 609 互相穿）。
            nxt = None
            for B in arms:
                if B == A:
                    continue
                for (j0, _j1) in blocks[B]:
                    if prev_i1 < j0 <= i0 and (nxt is None or j0 < nxt):
                        nxt = j0
            if nxt is not None:
                add('exit', _pose_at(frames, prev_i1), rest_pose[A], prev_i1 + 1, nxt - 1)
            else:
                add('relocate', _pose_at(frames, prev_i1), _pose_at(frames, i0),
                    prev_i1 + 1, i0 - 1)
            add('entry', rest_pose[A], _pose_at(frames, i0), prev_i1 + 1, i0 - 1)
        if bl:
            i1 = bl[-1][1]
            nxt = None
            for B in arms:
                if B == A:
                    continue
                for (j0, _j1) in blocks[B]:
                    if j0 > i1 and (nxt is None or j0 < nxt):
                        nxt = j0
            if nxt is not None:
                add('exit', _pose_at(frames, i1), rest_pose[A], i1 + 1, nxt - 1)
    return specs


def _assign_windows(specs, n):
    """给每个需求分配帧窗口：进场贴 deadline 收尾（越晚越安全），
    让位/换位贴 release 起步（越早让开越好）。窗口不够的 f0=f1=None（待延长）。"""
    for sp in specs:
        avail = sp['ddl'] - sp['rel'] + 1
        sp['avail'] = avail
        if avail >= sp['need']:
            if sp['kind'] == 'entry':
                sp['f1'] = min(sp['ddl'], n - 1)
                sp['f0'] = sp['f1'] - sp['need'] + 1
            else:
                sp['f0'] = sp['rel']
                sp['f1'] = sp['f0'] + sp['need'] - 1
        else:
            sp['f0'] = sp['f1'] = None
    return specs


def _layout(frames, blocks, specs, park, arms):
    """铺逐帧位姿：作业段钉死 + 位移窗口按曲线过渡 + 空档**保持上一步的落点**。

    空档必须保持上一步的落点（而不是回到停泊位）：比如一条臂先换位到半路等对方做完
    （窗口结束在 1036），它的下一段作业在 1610 才开始 —— 1037..1609 它就必须停在
    窗口的终点，不能弹回停泊位（那是 135 倍速的瞬移，`v_bad` 会当场报出来）。
    """
    n = len(frames)
    X, Y, Z = {}, {}, {}
    for A in arms:
        xs, ys, zs = [0.0] * n, [0.0] * n, [0.0] * n
        cur = (float(park[A]), float(ARM_PARK[A][1]), float(ARM_PARK[A][2]))
        items = [('block', i0, i1, None) for (i0, i1) in blocks[A]]
        items += [('win', int(sp['f0']), int(sp['f1']), sp) for sp in specs
                  if sp['arm'] == A and sp.get('f0') is not None
                  and sp.get('f1') is not None and sp['f1'] >= sp['f0']]
        items.sort(key=lambda t: (t[1], 0 if t[0] == 'block' else 1))
        idx = 0
        for kind, a, b, sp in items:
            for i in range(idx, min(a, n)):        # 空档：保持上一步落点
                xs[i], ys[i], zs[i] = cur
            if kind == 'block':
                for i in range(a, min(b, n - 1) + 1):
                    p = _pose_at(frames, i)
                    xs[i], ys[i], zs[i] = p
                cur = _pose_at(frames, b)
            else:
                src, dst = sp['src'], sp['dst']
                nf = b - a + 1
                curve = []
                for ai, ax in enumerate(MOTION_AXES):
                    v_max, a_max, _s = MOTION_DRIVE[A][ax]
                    c = _axis_curve(dst[ai] - src[ai], v_max, a_max, nf)
                    if c is None:                  # 理论上不会：窗口已按 need 定过
                        c = [min(1.0, (k + 1) / float(nf)) for k in range(nf)]
                    curve.append(c)
                for k in range(nf):
                    i = a + k
                    if i >= n:
                        break
                    xs[i] = src[0] + (dst[0] - src[0]) * curve[0][k]
                    ys[i] = src[1] + (dst[1] - src[1]) * curve[1][k]
                    zs[i] = src[2] + (dst[2] - src[2]) * curve[2][k]
                cur = dst
            idx = min(b, n - 1) + 1
        for i in range(idx, n):
            xs[i], ys[i], zs[i] = cur
        X[A], Y[A], Z[A] = xs, ys, zs
    return X, Y, Z


def _gap_check(X, arms, n):
    """逐帧 X 净空：X_AXIS 层在 Y/Z 上整幅覆盖，所以 X 分离是"不重叠"的充要条件。"""
    gap_min, worst, bad = 1e18, None, set()
    for i in range(n):
        for a in range(3):
            for b in range(a + 1, 3):
                A, B = arms[a], arms[b]
                ia, ib = _ax_iv(X[A][i], A), _ax_iv(X[B][i], B)
                g = max(ia[0] - ib[1], ib[0] - ia[1])
                if g < gap_min:
                    gap_min, worst = g, [i, A, B]
                if g < ARM_GAP - 1e-6:      # 与老实现同口径：1e-6 容差，不吃浮点误差
                    bad.add((A, B))
    return gap_min, worst, bad


def dispatch_arms(frames, events=None, ramp=None, extend=True):
    """给**每一帧**算出三条臂各自的位姿 —— 避让 / 停泊 / 换臂都在这里决定。

    返回 (info, conflict)：
        info     : {'order','park','ramp','ramp_mode','gap_min','worst','phases',
                    'sweep','arms_x','inserts','extend_frames','windows',
                    'hold_windows','clips','v_bad','v_ratio','frames'}
        conflict : [[A, B]] —— 真的无法调和的臂对（不静默糊弄，交给调用方出声）

    每帧写入 frames[i]['arms'] = {arm: {'x','y','z','nozzle_z','v'}}：
        x/y/z    = 该臂**吸头锚点的世界坐标**（mm），语义与顶层 tx/ty/tz 完全一致；
        nozzle_z = 该臂喷嘴（Z 轴下端）的世界 Z；
        v        = 该臂**自己**当帧的速度标量（mm/s）= 锚点位移 × fps。
                  顶层 frames[i].v/.a 仍然是"执行臂工具点"的口径（换臂窗口里没人执行）。

    `extend=True` 时，窗口不够就**插帧**（`inserts` 会回传给 build() 去挪其它记录的帧号）。
    """
    import itertools
    arms = ['mca96', 'liha', 'cga']
    events = events if events is not None else []
    if not frames:
        return dict(order=arms, park={}, ramp=0, ramp_mode='concurrent_window',
                    gap_min=None, worst=None, phases=[], arms_x={}, inserts=[],
                    extend_frames=0, windows=[], hold_windows=[], clips=[],
                    v_bad=[], v_ratio={}, frames=0), []

    # ---- 每条臂"执行时"的 X 扫掠区间（决定停泊位，与老实现同口径）
    sweep = {}
    for f in frames:
        k = f.get('arm')
        if k not in arms:
            continue
        a, b = _ax_iv(f['tx'], k)
        cur = sweep.get(k)
        sweep[k] = [min(cur[0], a), max(cur[1], b)] if cur else [a, b]
    sweep = {k: (v[0], v[1]) for k, v in sweep.items()}
    rest = {A: ARM_PARK[A][0] for A in arms}

    # ---- 枚举 X 先后顺序：① 净空冲突最少；② 停泊位别跑出台面；③ 能不延长就不延长；
    # ④ **停泊位离各自归零位越近越好**（老实现就是这个口径，所以 park/order 与第 82 轮
    # 解出来的完全一致，不因为避让算法换了就漂）
    best = None
    for order in itertools.permutations(arms):
        park = _parks_for_order(list(order), sweep, rest)
        if park is None:
            continue
        bl = _blocks(frames, arms)
        specs = _assign_windows(_plan_moves(frames, bl, park, arms), len(frames))
        ext = sum(max(0, sp['need'] - sp['avail']) for sp in specs)
        move = sum(abs(park[A] - rest[A]) for A in arms if A in park)
        offdeck = sum(1 for A in arms if A in park and not (0.0 <= park[A] <= DECK_W))
        # 净空冲突数：用"不延长"的布局先算一遍（真需要延长的由后面的循环处理）
        Xs, Ys, Zs = _layout(frames, bl, specs, park, arms)
        _g, _w, badd = _gap_check(Xs, arms, len(frames))
        score = (len(badd), offdeck, 1 if ext > 0 else 0, round(float(move), 3), int(ext))
        if best is None or score < best[0]:
            best = (score, list(order), park)
    if best is None:                      # 连"顺序+停泊"都排不出来：全线停在归零位
        order, park = arms[:], {A: rest[A] for A in arms}
    else:
        order, park = best[1], best[2]

    # ---- 规划 -> （窗口不够就插帧重规划）-> 布局 -> （净空不够就推后进场重布局）
    inserts, plans = [], []
    X = Y = Z = None
    gap_min, worst, bad = None, None, set()
    # 每段需求被"延长"了多少帧（键 = (臂, 类型, 目标位姿)，位姿在这几轮里不会变，
    # 所以插帧导致帧号漂移也不影响这条账）：用来写 motion_clips[reason=arm_dispatch]
    grew = {}

    def _grow_of(sp):
        return (sp['arm'], sp['kind'], tuple(round(float(v), 2) for v in sp['dst']))

    for attempt in range(10):
        n = len(frames)
        bl = _blocks(frames, arms)
        specs = _assign_windows(_plan_moves(frames, bl, park, arms), n)
        short = [sp for sp in specs if sp.get('f0') is None]
        if short and extend:
            todo = {}
            for sp in short:
                at = int(max(1, min(sp['at'], len(frames))))
                need_k = int(sp['need'] - sp['avail'])
                # 同一个截止帧上的几段需求共用同一段窗口，取**最大**缺口就够了
                todo[at] = max(todo.get(at, 0), need_k)
                kk = _grow_of(sp)
                grew[kk] = max(grew.get(kk, 0), need_k)
            ok_any = False
            for at in sorted(todo, reverse=True):
                rec = _insert_frames(frames, events, at, todo[at])
                if rec:
                    inserts.append(rec)
                    ok_any = True
            if ok_any:
                continue                    # 帧数变了 -> 重新规划
            plans = specs                   # 插不进去（不该发生）：按现状交差并出声
            break
        X, Y, Z = _layout(frames, bl, specs, park, arms)
        gap_min, worst, bad = _gap_check(X, arms, n)
        if not bad or not extend:
            plans = specs
            break
        # 净空不足：把**进场**的那条臂整体往后推（插在它的截止帧后），继续延长
        ent = [sp for sp in specs
               if sp['kind'] == 'entry' and sp.get('f1') is not None
               and sp['arm'] in (worst[1], worst[2])]
        if not ent:
            ent = [sp for sp in specs if sp['kind'] == 'entry' and sp.get('f1') is not None]
        if not ent:
            plans = specs
            break
        sp = max(ent, key=lambda s: s['f1'])
        k_push = max(8, int(round(sp['need'] * 0.25)))
        rec = _insert_frames(frames, events, int(max(1, min(sp['at'], len(frames)))), k_push)
        if not rec:
            plans = specs
            break
        inserts.append(rec)
        kk = _grow_of(sp)
        grew[kk] = grew.get(kk, 0) + k_push

    n = len(frames)
    # 兜底：上面可能以"插帧"收尾（帧数变了但还没重新铺位姿），一律按最终帧重铺一遍。
    # 这一步不会失败：最坏情况是某条臂不够时间到位，v_bad/conflict 会把它报出来。
    if X is None or any(len(X[A]) != n for A in arms):
        bl = _blocks(frames, arms)
        specs = _assign_windows(_plan_moves(frames, bl, park, arms), n)
        X, Y, Z = _layout(frames, bl, specs, park, arms)
        plans = specs
        gap_min, worst, bad = _gap_check(X, arms, n)

    # ---- 先四舍五入到输出精度，再据此算速度/自检：这样 arms[k].v 与"把 json 里两个
    # 数直接相减"完全一致（检查器/前端各自算一遍也不会对不上）
    for A in arms:
        for arr in (X[A], Y[A], Z[A]):
            for i in range(n):
                arr[i] = round(arr[i], 2)

    # ---- 每条臂自己的速度标量（换臂窗口里两条臂都在动，顶层 v/a 只描述执行臂）
    vel = {A: [0.0] * n for A in arms}
    for A in arms:
        for i in range(1, n):
            vel[A][i] = math.sqrt((X[A][i] - X[A][i - 1]) ** 2
                                  + (Y[A][i] - Y[A][i - 1]) ** 2
                                  + (Z[A][i] - Z[A][i - 1]) ** 2) * FPS

    # ---- 写回 frames[i].arms（字段名/语义不变，只增 v）
    for i, f in enumerate(frames):
        act = f.get('arm')
        mdz = float(f.get('tip_mount_dz') or 0.0)
        obj = {}
        for A in arms:
            zz = float(Z[A][i])
            obj[A] = {'x': round(X[A][i], 2), 'y': round(Y[A][i], 2), 'z': round(zz, 2),
                      # 该臂喷嘴世界 Z = 该臂自己的锚点 z + 枪头座偏移（只有执行臂带枪头）
                      'nozzle_z': round(zz + (mdz if A == act else 0.0), 2),
                      'v': round(vel[A][i], 2)}
        f['arms'] = obj

    # ---- 自检：每帧每轴 |Δ|×fps ≤ v_max（这一层出问题就是算法写错了，不放过）
    v_ratio = {A: {ax: 0.0 for ax in MOTION_AXES} for A in arms}
    v_bad = []
    for A in arms:
        for ax in MOTION_AXES:
            v_max = MOTION_DRIVE[A][ax][0]
            arr = {'x': X, 'y': Y, 'z': Z}[ax][A]
            mx = 0.0
            for i in range(1, n):
                r = abs(arr[i] - arr[i - 1]) * FPS / v_max
                mx = max(mx, r)
                if r > 1.0 + 1e-6:
                    v_bad.append([A, ax, i, round(r, 4)])
            v_ratio[A][ax] = round(mx, 4)

    # ---- 窗口清单（做什么、用了多少帧、里面有几帧另一条臂完全不动）
    wins = []
    for sp in plans:
        f0, f1 = sp.get('f0'), sp.get('f1')
        if f0 is None or f1 is None:
            continue
        hold = 0
        for i in range(max(1, int(f0)), int(f1) + 1):
            still = all(abs(X[B][i] - X[B][i - 1]) < 1e-9
                        and abs(Y[B][i] - Y[B][i - 1]) < 1e-9
                        and abs(Z[B][i] - Z[B][i - 1]) < 1e-9
                        for B in arms if B != sp['arm'])
            if still:
                hold += 1
        wins.append(dict(arm=sp['arm'], kind=sp['kind'], f0=int(f0), f1=int(f1),
                         frames=int(f1 - f0 + 1), sec=round((f1 - f0 + 1) / float(FPS), 3),
                         dist=sp['d'], need=int(sp['need']), hold_frames=hold,
                         ratio=round(sp['need'] / float(f1 - f0 + 1), 4),
                         inserted=int(grew.get(_grow_of(sp), 0)),
                         src=[round(v, 2) for v in sp['src']],
                         dst=[round(v, 2) for v in sp['dst']]))
    # 换臂过渡被"延长/铺满"的段：reason=arm_dispatch，n_theory=真机最少帧数、
    # n=实际帧数、ratio=n_theory/n（<1 = 铺得比真机更慢，>1 = 被压缩，都不许静默）
    clips = [dict(reason='arm_dispatch', arm=w['arm'], kind=w['kind'], f0=w['f0'],
                  f1=w['f1'], n_theory=w['need'], n=w['frames'], ratio=w['ratio'],
                  d=w['dist'], inserted=w['inserted'], hold_frames=w['hold_frames'])
             for w in wins if w['inserted'] or w['frames'] != w['need']]

    # ---- 相位（按最终帧重新算，供前端/检查器用）
    phases = []
    for i, f in enumerate(frames):
        k = f.get('arm') if f.get('arm') in arms else None
        if phases and phases[-1][0] == k and phases[-1][2] == i - 1:
            phases[-1][2] = i
        else:
            phases.append([k, i, i])

    info = dict(order=order, park={A: round(float(park.get(A, rest[A])), 2) for A in arms},
                ramp=max([w['frames'] for w in wins] or [0]),
                ramp_mode='concurrent_window',
                gap_min=round(float(gap_min), 2), worst=worst,
                phases=[[ph[0], ph[1], ph[2]] for ph in phases],
                sweep={A: [round(v, 1) for v in sweep[A]] for A in arms if A in sweep},
                arms_x={A: [round(X[A][i], 2) for i in range(0, n, max(1, n // 12))]
                        for A in arms},
                inserts=inserts, extend_frames=int(sum(k for _at, k in inserts)),
                windows=wins, hold_windows=_hold_windows(frames, arms),
                clips=clips, v_bad=v_bad, v_ratio=v_ratio, frames=n)
    conflict = [list(p) for p in sorted(bad)]
    return info, conflict


# ------------------------------------------------------------------ frames
# 吸/排速度公式：直接取自液体类别 `Water Free Single` 的 <AspiratePipettingSpeed>
#（docs/26 §三点十）。按体积求值，单位 µL/s；吸 100 µL 时 Fca≈105、Mca96≈113。
PIPETTE_SPEED_EXPR = {
    'Fca':   lambda v: round((145.0 / (1 + 24.533 * __import__('math').exp(-0.04 * v))) + 5, 2),
    'Mca96': lambda v: round((118.0 / (1 + 58.4 * __import__('math').exp(-0.0678 * v))) + 2, 2),
}
ARM_DEVICE = {'liha': 'Fca', 'mca96': 'Mca96', 'cga': 'Fca'}
ASPIRATION_DELAY_MS = 200.0     # 液体类别里的 <AspirationDelay>
# 取/丢枪头的下探速度（mm/s）：system.config 的
#   <LihaChannelConfiguration><SpeedGetDiTis>125 / <SpeedDropDiTis>250
# 注意：LIHA:1/DRIVE:Z 的 MaxSpeed 只有 90 mm/s，"取小值"之后下探实际按 90 走
# （见 MOTION_DRIVE；真机同样受驱动限值约束）。这张表留作对照/给前端展示。
DITI_SPEED = {'get_tips': 125.0, 'drop_tips': 250.0}

# 参考速度（mm/s）：来自液体类别 `Water Free Single` 的 MoveSpeed（Fca 器件）
#   docs/26 §三点十：Fca = 450 / 60 / retractSpeed；Mca384 = 10 / 150 / retractSpeed
DEFAULT_SPEEDS = {'travel': 450.0, 'search': 60.0, 'fine': 10.0}


def pipette_frames(volume_ul, device='Fca', fps=24.0, lo=2, hi=90):
    """按"体积 / 速度(体积)"算吸/排需要多少帧（速度来自液体类别公式）。"""
    f = PIPETTE_SPEED_EXPR.get(device)
    if not f or not volume_ul:
        return 3
    try:
        speed = f(abs(float(volume_ul)))
    except Exception:
        return 3
    if speed <= 0:
        return 3
    return max(lo, min(hi, int(round(abs(float(volume_ul)) / speed * fps))))


def frames_for(dist_mm, speed_mm_s, fps=24.0, lo=2, hi=60):
    """匀速估帧（保留给外部调用方）。

    **build() 内部已经不用它了**：横移/升降改成 `trap_samples()` 的真机梯形曲线后，
    帧数由 t_total 决定（含加减速段），不再用"距离/匀速速度"折算。
    """
    if not speed_mm_s or speed_mm_s <= 0:
        return lo
    return max(lo, min(hi, int(round(abs(dist_mm) / float(speed_mm_s) * fps))))


TIP_LEN_MM = {'1000ul': 95.0, '200ul': 51.0, '50ul': 51.0, '10ul': 45.0}
DEFAULT_TIP_LEN = 60.0


def tip_type_from_name(name):
    """"QC_MCA96 1000ul SBS" -> '1000ul'（只认 4 种量程，认不出就空串）"""
    m = re.search(r'(\d+)\s*ul', (name or '').lower())
    if not m:
        return ''
    key = '%sul' % m.group(1)
    return key if key in TIP_LEN_MM else ''


# ---- 丢头位能不能容下这一排枪头（不是几何建错，是"真装不下"） ----
TIP_COLLAR_R = {'1000ul': 5.3, '200ul': 4.4, '50ul': 4.2, '10ul': 4.0}   # 与 viewer/check_mujoco 同源
TIP_PITCH = 9.0


def _tip_footprint(channels):
    """一排枪头的 XY 包络（mm）：8 通道 = 1x8，96 通道 = 12x8。"""
    n = int(channels or 8)
    r = TIP_COLLAR_R['1000ul'] if n >= 96 else TIP_COLLAR_R['1000ul']
    if n >= 96:
        return (11 * TIP_PITCH + 2 * r, 7 * TIP_PITCH + 2 * r)     # 109.6 x 73.6
    return (2 * r, (n - 1) * TIP_PITCH + 2 * r)                    # 10.6 x 73.6（8 通道）


def _cavity_opening(geo):
    """`.xcmp` 的腔口内空（mm）-> (X 宽, Y 长)；读不出返回 None。

    口径与 tools/check_mujoco.py 的 cavity_parts() 一致：Cuboid/Trapezoid 的
    `Length` 沿 Y、`Width` 沿 X；圆柱/圆锥取直径。
    """
    cav = ((geo or {}).get('cavities') or [{}])[0]
    shapes = cav.get('shapes') or (geo or {}).get('shapes') or []
    wx = wy = 0.0
    for sh in shapes:
        ty = sh.get('type')
        if ty in ('Cuboid', 'Trapezoid'):
            a = float(sh.get('width_base') or 0.0)
            b = float(sh.get('length') or 0.0)
        elif ty == 'TruncatedCone':
            a = b = max(float(sh.get('d_bottom') or 0.0), float(sh.get('d_top') or 0.0))
        elif ty in ('Cylinder', 'PartialSphere'):
            a = b = float(sh.get('diameter') or 0.0)
        else:
            continue
        wx, wy = max(wx, a), max(wy, b)
    if wx <= 0.0 or wy <= 0.0:
        return None
    return (wx, wy)


def tip_len_for(name):
    return TIP_LEN_MM.get(tip_type_from_name(name), DEFAULT_TIP_LEN)


def _plate_grip_z(inst):
    """夹爪夹持点的高度（世界 Z）：板侧面中部，太低顶到底座、太高碰板沿。"""
    sz = float(inst['size'][2] or 0.0)
    return round(float(inst['pos'][2]) + min(max(sz * 0.55, 2.0), sz), 2)


def move_target(src_b, dst_b):
    """搬板落点 -> (tgt_pos[3], dst_is_plate, dst_kind)

    * 目标是空巢（Nest）：板必须**坐在巢的载板座面**上（7mm Nest -> pos[2]+7，
      61mm Nest -> pos[2]+61），并居中对齐板尺寸 —— 直接搬用巢的 pos 会把板沉进巢里。
    * 目标是另一块板：直接用它的 pos，并标记 dst_is_plate=True（前端据此知道
      目的地原本就有占位，避免视觉重叠）。
    """
    if dst_b is None:
        return [round(float(v), 2) for v in src_b['pos']], False, ''
    nm = (dst_b.get('name') or '').lower()
    if 'nest' in nm:
        m = re.search(r'(\d+(?:\.\d+)?)\s*mm', dst_b.get('name') or '')
        seat = float(m.group(1)) if m else float(dst_b['size'][2] or 0.0)
        dx = (float(dst_b['size'][0]) - float(src_b['size'][0])) / 2.0
        dy = (float(dst_b['size'][1]) - float(src_b['size'][1])) / 2.0
        return [round(float(dst_b['pos'][0]) + max(dx, 0.0), 2),
                round(float(dst_b['pos'][1]) + max(dy, 0.0), 2),
                round(float(dst_b['pos'][2]) + seat, 2)], False, 'nest'
    return [round(float(v), 2) for v in dst_b['pos']], True, 'plate'


def _chan_kw(pts):
    """多通道帧字段：ys（各通道世界 Y，最多 8 个）/ ch_mask（活跃通道索引）/ n_wells。"""
    return {'ys': [p[1] for p in pts][:8],
            'ch_mask': list(range(len(pts))),
            'n_wells': len(pts)}


def build(protocol, table, clearance, dip, liquid=None, speeds=None, real_pipetting=True,
          device='Fca', instances=None):
    frames, events, moves = [], [], []
    liquid_ops, tip_ops = [], []
    cur = None
    cur_arm = None
    # 谁手里有枪头（第 39 轮）：drop_tips / 吸排 都要跟着它，不能只看 channels
    holder_arm = None
    # 当前帧"属于哪一步"：检查碰撞时用它在作业中的耗材上放行
    ctx = {'own': '', 'arm': None}
    # 默认**不**按速度算帧：液体类别给的是 450/60/10 三个 MoveSpeed，但"哪个对应抬升、
    # 哪个对应横移"没有文件依据（只有名字和数量，没有语义绑定）。
    # 想试可以传 speeds=...（见 --speed-profile），此时帧数由距离/速度决定。
    sp = dict(speeds) if speeds else {}
    liq = liquid or Liquid(protocol, table)
    # 枪头状态：支持多轮取/丢（换头、丢头）—— 每帧都带，前端不用自己推
    st = {'has_tips': False, 'tip_type': '', 'tip_len': 0.0, 'tip_vol': 0.0, 'channels': 0,
          # z_off：把「指令点 tz」换成「喷嘴（工具下端）世界 Z」要加的偏移。
          #   tz 的语义随动作而变：get_tips 的 tz 就是**喷嘴**（下探到盒内 ZMax），
          #   aspirate/dispense/mix/移动 的 tz 是**枪头尖端**。
          #   所以带枪头时 nozzle = tz + tip_len；而取头后抬起、丢头前下探的两个
          #   斜坡里，z_off 必须在 0 ↔ tip_len 之间连续过渡，否则喷头会瞬跳一个枪头长度。
          'z_off': 0.0}

    # 安全高度：高于台面上最高耗材。真机不会贴着台面横飞（tools/check_collisions.py 抓到的
    # 104 处穿越就是这么来的）。
    _safe = 0.0
    for _k, _v in table.items():
        _z = float(_v['pos'][2]) + float(_v['size'][2])
        if _z > _safe:
            _safe = _z
    SAFE_Z = round(_safe + 20.0, 2)

    def emit(x, y, z, **kw):
        """写一帧：位置 + 当前臂 + 枪头状态 + 喷嘴世界 Z + 指令速度/加速度。

        ``v``/``a``：该帧的**指令**速度 mm/s / 加速度 mm/s²（减速为负）。
        只有 ramp() 产出的运动帧带非零值；停留帧（吸/排保压、夹爪开合、取/丢头触底）
        写 0 —— 它们的"速度"是移液泵的速度，不属于轴运动，见 pipette_frames()。
        """
        f = {'tx': round(float(x), 2), 'ty': round(float(y), 2), 'tz': round(float(z), 2),
             'own': ctx['own'], 'arm': ctx.get('arm'),
             'has_tips': bool(st['has_tips']),
             'tip_len': round(float(st['tip_len']), 2),
             'tip_vol_ul': round(float(st['tip_vol']), 3),
             'channels': int(st['channels'] or 0),
             # 喷嘴（Z 轴下端 / 枪头座）的世界 Z：前端按它驱动 Z 轴层，
             # 不必自己猜「要不要加 tip_len」，也就不会在取头那一帧瞬跳。
             'nozzle_z': round(float(z) + float(st['z_off']), 2),
             'tip_mount_dz': round(float(st['z_off']), 2),
             # 指令速度/加速度（3D 里当前**主导轴**的标量）：由 ramp() 按真机梯形曲线填；
             # 纯停留帧是 0，前端据此可以画速度条 / 判断加减速段。
             'v': 0.0, 'a': 0.0}
        f.update(kw)
        frames.append(f)
        return f

    def _limits(du):
        """这一段运动的 (v_max, a_max, 主导轴占比) —— 按**当前执行臂**的轴参数取。

        同时沿 X/Y 走时取两轴里更保守的限值（这样任意轴都不会超自己的 v_max）。
        """
        arm_k = ctx.get('arm') if ctx.get('arm') in MOTION_DRIVE else 'liha'
        lim = MOTION_DRIVE[arm_k]
        movers = [i for i in range(3) if abs(du[i]) > 1e-9]
        if not movers:
            return lim['x'][0], lim['x'][1], 0.0
        v_max = min(lim[MOTION_AXES[i]][0] for i in movers)
        a_max = min(lim[MOTION_AXES[i]][1] for i in movers)
        if sp:                       # --speed-profile 仍可压低速度，但**不能抬高**驱动限值
            horiz = abs(du[0]) > 1e-9 or abs(du[1]) > 1e-9
            v_max = min(v_max, float(sp.get('travel' if horiz else 'vertical', v_max)))
        dist = math.sqrt(sum(v * v for v in du))
        dom = max(movers, key=lambda i: abs(du[i]))
        share = (abs(du[dom]) / dist) if dist > 1e-9 else 0.0
        return v_max, a_max, share

    def ramp(src, dst, n=None, zo=None, **kw):
        """按**真机梯形速度曲线**插值一段（不再是 smoothstep）。

        ``n`` 仅为兼容老调用点保留，**不再决定帧数**：帧数 = ceil(t_total*fps)，
        夹在 [MOTION_N_MIN, MOTION_N_MAX]。``zo=(z0,z1)`` 让喷嘴偏移沿同一条 u(t) 过渡。

        被上限截断的段会记进 `ctx['clips']`（-> timeline.motion_clips[]），
        并给该段所有帧打 `clip=True`：
            {'f0','f1','arm','op','from','to','dist','n_theory','n','ratio',
             'v_peak_theory','v_max'}
        ratio>1 表示"这一段画出来比真机快 ratio 倍"。
        """
        du = [float(dst[i]) - float(src[i]) for i in range(3)]
        dist = math.sqrt(sum(v * v for v in du))
        v_max, a_max, share = _limits(du)
        z0, z1 = (zo if zo is not None else (st['z_off'], st['z_off']))
        cut = []
        f0 = len(frames)
        for u, v, acc in trap_samples(dist, v_max, a_max, clip_out=cut):
            st['z_off'] = z0 + (z1 - z0) * u
            emit(src[0] + du[0] * u, src[1] + du[1] * u, src[2] + du[2] * u,
                 v=round(v * share, 2), a=round(acc * share, 2), **kw)
        st['z_off'] = z1
        if cut:
            c = cut[0]
            for f in frames[f0:]:
                f['clip'] = True
            ctx.setdefault('clips', []).append(dict(
                c, reason='motion_n_max', f0=f0, f1=len(frames) - 1, arm=ctx.get('arm'),
                op=kw.get('op') or (frames[-1].get('op') if frames else '') or '',
                from_=[round(float(x), 2) for x in src],
                to=[round(float(x), 2) for x in dst],
                v_axis=round(c['v_peak'] * share, 2)))

    def travel(src, dst, up=None, across=None, down=None, **kw):
        """先抬到安全高度 -> 平移 -> 再下降。

        三段各自按梯形曲线走，各自用自己那根轴的参数：抬升/下降走 Z，
        横移走 X/Y（同时走两轴时取两轴更保守的限值）。up/across/down 保留兼容，不再用。
        """
        if src is None:
            src = [dst[0], dst[1], SAFE_Z]
        z_from = max(src[2], SAFE_Z)
        if src[2] < SAFE_Z - 0.01:
            ramp(src, [src[0], src[1], SAFE_Z], **kw)
        else:
            ramp(src, [src[0], src[1], max(src[2], SAFE_Z)], **kw)
        top = [dst[0], dst[1], z_from]
        ramp([frames[-1]['tx'], frames[-1]['ty'], frames[-1]['tz']], top, **kw)
        ramp(top, dst, **kw)

    def oscillate(at, cycles, amp=2.0, per=2, **kw):
        """原位小幅上下（洗针），每次一个上下往返。

        v 由**逐帧位移反算**（|Δz|*fps）：它是往复擦洗，没有统一的 v_max/a_max 曲线，
        所以 a 写 0，不假装是加减速段。
        """
        prev = at[2]

        def _step(z):
            nonlocal prev
            v = round(abs(z - prev) * FPS, 2)
            prev = z
            return v

        for _ in range(int(cycles)):
            for k in range(per):
                z = at[2] + amp * (k + 1) / per
                emit(at[0], at[1], z, v=_step(z), **kw)
            for k in range(per):
                z = at[2] - amp * (k + 1) / per
                emit(at[0], at[1], z, v=_step(z), **kw)
            emit(at[0], at[1], at[2], v=_step(at[2]), **kw)

    def channel_points(inst, label, wells):
        """这一动作覆盖的**全部活跃孔**的世界 XY（多通道/整板都算全，不止第一孔）。"""
        pts = []
        for w in (lw.parse_well_list(wells) if wells else []):
            loc = liq.well_local_xy(label, w)
            if loc is None:
                continue
            wx, wy, _wz = local_to_world(inst, loc[0], loc[1], 0.0)
            pts.append((round(float(wx), 2), round(float(wy), 2)))
        return pts

    for si, s in enumerate(protocol.steps):
        b = table.get(s.labware) if s.labware else None
        ctx['own'] = table.get(s.labware or '', {}).get('name', '')
        # 这一步由哪条臂执行：96 通道走 MCA96，≤8 通道走 LiHa，搬板走 CGA
        # （以前整段只驱动一条臂，混用通道数的协议会全部画在同一条臂上）
        #
        # 第 39 轮修掉的错位：**取/丢枪头必须由"当前持有枪头的那条臂"执行**。
        # 以前只看 `s.channels`，而 `expand` 造出来的 `drop_tips` 步骤不带 channels
        # （`TipState.drop()` 只写 op/labware），于是 96 通道协议的最后一次丢头被
        # 判成 LiHa —— 实测 timeline_mca96.json 里 f901..997 共 97 帧 arm='liha'：
        # LiHa 空手跑到废液槽"丢"枪头，MCA96 头上那 96 根反而一直没摘掉
        # （前端按 arm 决定谁挂枪头，画面上就是"MCA96 插着 96 根、LiHa 空手丢头"）。
        # 现在维护 holder_arm：get_tips 用按通道数选出的臂并把它记成 holder，
        # drop_tips（以及吸/排/混匀）优先用 holder。
        ch = int(getattr(s, 'channels', 0) or 0)
        if s.op == 'move':
            ctx['arm'] = 'cga'
        elif s.op == 'get_tips':
            ctx['arm'] = 'mca96' if ch >= 96 else 'liha'
            holder_arm = ctx['arm']
        elif s.op == 'drop_tips':
            ctx['arm'] = holder_arm or ('mca96' if ch >= 96 else 'liha')
            holder_arm = None          # 丢完就不在手里了
        else:
            ctx['arm'] = holder_arm or ('mca96' if ch >= 96 else 'liha')
        # 换臂时**不能继承上一条臂的吸头位置**：cur 是"吸头锚点",是某一条臂的坐标。
        # 以前 cur 跨臂复用，CGA 会从 LiHa 的针尖位置横飞过去 —— 正是穿模的一大来源。
        if ctx['arm'] != cur_arm:
            cur = None
            cur_arm = ctx['arm']
        if s.op == 'wash':
            # 洗针：走到**清洗站**把枪头伸进清洗孔里往复（以前落到"废液槽"，是错的）
            #
            # 台面上与洗针有关的实例（.xcmp 数据实测，见 docs/39）：
            #   Wash Station Shallow Cleaner   pos=(1669.5,387,0) 1x8 圆柱 d=8 深36 ZMax=70
            #   Wash Station Deep Cleaner      pos=(1669.5,217,0) 1x8 圆柱 d=8 深87.25 ZMax=18
            #   QC_Wash Station Waste          pos=(1669.5,295,0) 1x1 方槽 88x11 深80（排废）
            # 软件自己的 `WashParameters` 就把「洗」和「废」分开写
            # （`CleanerName` / `WasteName` 两个字段），所以洗针必须落到 Cleaner，
            # 不能落到 waste/chute。选哪一台用可解释的排序：
            #   (1) 名字含 Cleaner（软件的口径）优先；
            #   (2) 腔体孔数 >= 本步通道数（8 通道 -> 1x8 的清洗孔排布，与 9mm 节距吻合）；
            #   (3) 腔体更深（更彻底的一遍）优先；
            #   (4) 名字兜底，保证同一句话每次选同一个（test_determinism 依赖）。
            # 落点 z = pos_z + `.xcmp` 的 ZMax（插入深度），与取枪头的口径一致。
            w = table.get('__wash__')
            wash_why = 'bound(__wash__)'
            wash_cands = []
            if w is None:
                best = None
                for i in (instances or []):
                    nm = i['name'] or ''
                    fg = (i.get('functional_group') or '').lower()
                    if 'wash' not in fg and 'wash' not in nm.lower():
                        continue
                    g = lw.load_xcmp_geometry(i.get('component_guid')) or {}
                    cav = (g.get('cavities') or [{}])[0]
                    shapes = cav.get('shapes') or []
                    nw = (g.get('n_wells') or {})
                    wells = max(int(nw.get('x') or 0), 1) * max(int(nw.get('y') or 0), 1)
                    depth = sum(float(sh.get('height') or 0.0) for sh in shapes)
                    zh = cav.get('z_heights') or {}
                    key = (0 if 'cleaner' in nm.lower() else 1,
                           0 if wells >= (int(getattr(s, 'channels', 0) or 0) or 8) else 1,
                           -round(depth, 3), nm)
                    wash_cands.append({'name': nm, 'rank': list(key),
                                       'wells': wells, 'cavity_depth': round(depth, 2),
                                       'z_max': zh.get('ZMax')})
                    if best is None or key < best[0]:
                        best = (key, i, zh)
                if best is not None:
                    _, bi, zh = best
                    w = dict(name=bi['name'], uid=bi['uid'], pos=list(bi['pos']),
                             size=list(bi['size']), type='', component_guid=bi.get('component_guid'))
                    off = zh.get('ZMax')
                    z_hit = (float(bi['pos'][2]) + float(off)) if off is not None else None
                    wash_why = ('cleaner' if 'cleaner' in bi['name'].lower() else 'name')
                    wash_cands.sort(key=lambda d: d['rank'])
            if w is None:
                continue
            gx_w = lw.load_xcmp_geometry(w.get('component_guid'))
            zh_w = (gx_w or {}).get('z_heights') or {}
            off_w = zh_w.get('ZMax')
            if off_w is not None:
                z_w = round(float(w['pos'][2]) + float(off_w), 2)
            else:
                z_w = round(float(w['pos'][2]) + float(w['size'][2]) + clearance, 2)
            cw = channel_points(w, w['name'], 'A1:H1') if (gx_w or {}).get('n_wells') else []
            if cw:
                tx = sum(p[0] for p in cw) / len(cw)
                ty = sum(p[1] for p in cw) / len(cw)
            else:
                tx = float(w['pos'][0]) + float(w['size'][0]) / 2.0
                ty = float(w['pos'][1]) + float(w['size'][1]) / 2.0
            at = [round(tx, 2), round(ty, 2), z_w]
            if cur is not None:
                travel(cur, at)
            else:
                ramp([at[0], at[1], max(z_w + clearance, SAFE_Z)], at)
            oscillate(at, int(getattr(s, 'cycles', 0) or 0) or 3, op='wash')
            events.append({'frame': len(frames) - 1, 'op': 'wash', 'labware': w['name'],
                           'wells': '', 'volume_ul': None, 'step': si, 'liquid_mm': 0.0,
                           'z': at[2],
                           # 落点依据：清洗站从哪儿来、为什么选它、插到多深
                           'z_rule': 'cleaner/zmax' if off_w is not None else 'top+clearance',
                           'wash_source': wash_why,
                           'wash_candidates': wash_cands[:4]})
            cur = at
            continue
        if s.op == 'move':
            # 真实 5 阶段 CGA 搬板：上方对位 -> 下降闭爪 -> 抬升横移下降 -> 张爪 -> 抬回
            src_b = table.get(s.labware)
            dst_b = table.get(getattr(s, 'target', '') or '') or None
            if src_b is None:
                events.append({'frame': len(frames) - 1, 'op': 'move',
                               'labware': s.labware or '', 'wells': '', 'volume_ul': None,
                               'step': si, 'note': '源耗材不在台面绑定里，跳过'})
                continue
            f0 = len(frames)
            src_uid = src_b.get('uid')
            src_pos = [float(v) for v in src_b['pos']]
            tgt_pos, dst_is_plate, dst_kind = move_target(src_b, dst_b)
            cx_s = src_pos[0] + float(src_b['size'][0]) / 2.0
            cy_s = src_pos[1] + float(src_b['size'][1]) / 2.0
            cx_d = tgt_pos[0] + float(src_b['size'][0]) / 2.0
            cy_d = tgt_pos[1] + float(src_b['size'][1]) / 2.0
            grip_s = _plate_grip_z(src_b)
            grip_d = round(tgt_pos[2] + (grip_s - src_pos[2]), 2)
            src_top = src_pos[2] + float(src_b['size'][2])
            dst_top = tgt_pos[2] + float(src_b['size'][2])
            lift_z = round(max(SAFE_Z, src_top + 40.0, dst_top + 40.0), 2)
            if dst_b is not None and dst_b.get('pos'):
                lift_z = round(max(lift_z, float(dst_b['pos'][2])
                                   + float(dst_b['size'][2]) + 30.0), 2)
            dst_name = (dst_b or {}).get('name', '')
            # ---- 1) 移到源板正上方（夹爪张开）
            travel(cur if cur is not None else [cx_s, cy_s, SAFE_Z],
                   [cx_s, cy_s, SAFE_Z], grip_open=1.0, carrying_uid='')
            # ---- 2) 垂直下降到抓持高度 + 闭爪
            ramp([cx_s, cy_s, frames[-1]['tz']], [cx_s, cy_s, grip_s], 4,
                 grip_open=1.0, carrying_uid='')
            for gv in (1.0, 0.65, 0.3, 0.0):
                emit(cx_s, cy_s, grip_s, grip_open=gv, carrying_uid='')
            grab_frame = len(frames) - 1
            # ---- 3) 抬升 -> 横移 -> 下降到落位（全程 carrying_uid=src）
            ramp([cx_s, cy_s, grip_s], [cx_s, cy_s, lift_z], 6,
                 grip_open=0.0, carrying_uid=src_uid)
            ramp([cx_s, cy_s, lift_z], [cx_d, cy_d, lift_z], 10,
                 grip_open=0.0, carrying_uid=src_uid)
            own_prev = ctx['own']
            if dst_name:
                ctx['own'] = dst_name       # 落在目标上方/目标座面上，属于目标耗材
            ramp([cx_d, cy_d, lift_z], [cx_d, cy_d, grip_d], 6,
                 grip_open=0.0, carrying_uid=src_uid)
            # ---- 4) 张开夹爪释放
            for gv in (0.0, 0.3, 0.65, 1.0):
                emit(cx_d, cy_d, grip_d, grip_open=gv, carrying_uid=src_uid)
            release_frame = len(frames) - 1
            # ---- 5) 抬回安全高度
            ramp([cx_d, cy_d, grip_d], [cx_d, cy_d, SAFE_Z], 6,
                 grip_open=1.0, carrying_uid='')
            ctx['own'] = own_prev
            f1 = len(frames) - 1
            moves.append({'uid': src_uid, 'name': src_b['name'],
                          'from': [round(v, 2) for v in src_pos],
                          'to': [round(v, 2) for v in tgt_pos], 'f0': f0, 'f1': f1,
                          'grab_frame': grab_frame, 'release_frame': release_frame,
                          'lift_z': lift_z, 'dst_uid': (dst_b or {}).get('uid'),
                          'dst_name': dst_name, 'dst_is_plate': bool(dst_is_plate),
                          'dst_kind': dst_kind})
            events.append({'frame': release_frame, 'op': 'move', 'labware': src_b['name'],
                           'wells': '', 'volume_ul': None, 'step': si,
                           'note': '%s 搬到 %s 的位置' % (src_b['name'],
                                                         dst_name or src_b['name'])})
            # 搬到新位置后，后续步骤必须去**新位置**，否则臂会飞去旧地方。
            # 注意：local_to_world 优先用 matrix 的平移列，所以两处都要改。
            delta = [tgt_pos[i] - src_pos[i] for i in range(3)]
            src_b['pos'] = list(tgt_pos)
            M = src_b.get('matrix')
            if M:
                for i in range(3):
                    M[i][3] += delta[i]
            g = liq.geo.get(src_b['name'])
            if g:                            # 液面几何跟着板走（x/y 变了，z 不变）
                g['pos'] = list(tgt_pos)
                # 注意：g['matrix'] 与 src_b['matrix'] 是**同一份**对象，上面对 matrix
                # 已经加过一次位移了，这里只做引用同步（再加一次会变成搬两倍距离）
                g['matrix'] = src_b.get('matrix')
            cur = [cx_d, cy_d, SAFE_Z]
            continue
        if b is None:
            continue
        inst = dict(pos=b['pos'], size=b['size'], matrix=b.get('matrix'))
        ctx['own'] = b['name']
        b_top = float(b['pos'][2]) + float(b['size'][2])
        wells = s.wells or ''
        names = lw.parse_well_list(wells) if wells else []
        first_w = names[0] if names else None

        if s.op == 'mix':
            # 混匀：停在孔内液面处平滑上下往复；枪头液量与孔内液量同步脉动
            cycles = int(getattr(s, 'cycles', 0) or 0) or 5
            st['channels'] = int(s.channels or (len(names) or 0))
            pts = channel_points(inst, b['name'], wells)
            if pts:
                tx = sum(p[0] for p in pts) / len(pts)
                ty = sum(p[1] for p in pts) / len(pts)
                ch_kw = _chan_kw(pts)
            else:
                fb = target_for(inst, wells, b['type'], clearance, dip, 'top')
                tx, ty = fb[0], fb[1]
                ch_kw = {'ys': [], 'ch_mask': [], 'n_wells': 0}
            zt = liq.tip_z(b['name'], first_w, mode='mix')
            if zt is None:
                zt = target_for(inst, wells, b['type'], clearance, dip, 'dip')[2]
            v_w = float(liq._base(b['name'], first_w))
            at = [tx, ty, zt]
            if cur is not None:
                travel(cur, at)
            f0 = len(frames)
            tip0 = float(st['tip_vol'])
            # 混匀是"吸一半 -> 打回去"的往复：枪头液量升、孔内液量降（反相脉动）。
            # 只动**显示**字段，孔内记账（liq.vol）不变 —— test_pipeline 要的是精确账。
            mix_vol = max(0.0, min(v_w * 0.5,
                                   float((liq.geo.get(b['name']) or {}).get('capacity_ul')
                                         or v_w * 0.5)))
            amp, per = 2.0, 2
            # 混匀是**孔内**往复：上下摆幅必须夹在孔腔里，否则枪头会扎穿孔底
            # （MuJoCo 门禁实测：QC_96 Well Flat 孔底 z_bottom=10.5，摆到 9.3 就是 1.2mm 穿底）
            _g = liq.geo.get(b['name']) or {}
            _zlo = float(_g.get('z_bottom', zt)) + 0.8
            _zhi = float(_g.get('z_top', zt)) - 1.0
            if _zhi - _zlo < 1.0:
                _zlo, _zhi = zt, zt
            zt = min(max(zt, _zlo + amp), max(_zhi - amp, _zlo + amp))
            at[2] = zt
            _mz = [zt]                       # 上一帧的 z，用来反算混匀的逐帧速度
            for _c in range(cycles):
                for sgn in (1.0, -1.0):
                    for k in range(1, per + 1):
                        frac = k / float(per)
                        st['tip_vol'] = tip0 + mix_vol * frac
                        z_k = min(max(zt + amp * sgn * frac, _zlo), _zhi)
                        # 混匀是孔内往复，没有统一的 v_max 曲线：v 由逐帧位移反算，a 写 0
                        emit(tx, ty, z_k, op='mix', label='%s %s' % (b['name'], wells),
                             well_vol_ul=round(max(0.0, v_w - mix_vol * frac), 3),
                             v=round(abs(z_k - _mz[0]) * FPS, 2), **ch_kw)
                        _mz[0] = z_k
                st['tip_vol'] = tip0
                emit(tx, ty, zt, op='mix', label='%s %s' % (b['name'], wells),
                     well_vol_ul=round(v_w, 3),
                     v=round(abs(zt - _mz[0]) * FPS, 2), **ch_kw)
                _mz[0] = zt
            st['tip_vol'] = tip0
            f1 = len(frames) - 1
            liquid_ops.append({'f0': f0, 'f1': f1, 'op': 'mix', 'labware': b['name'],
                               'uid': b.get('uid'), 'wells': wells,
                               'vol_before': round(v_w, 3), 'vol_after': round(v_w, 3),
                               'h_before': round(liq.height(b['name'], first_w), 4),
                               'h_after': round(liq.height(b['name'], first_w), 4),
                               'tip_vol_before': round(tip0, 3),
                               'tip_vol_after': round(tip0 + mix_vol, 3),
                               'mix_vol_ul': round(mix_vol, 3), 'cycles': cycles})
            events.append({'frame': f1, 'op': 'mix', 'labware': b['name'],
                           'wells': wells, 'volume_ul': s.volume_ul, 'step': si,
                           'liquid_mm': round(liq.height(b['name'], first_w), 2), 'z': zt})
            cur = at
            continue

        if s.op in ('get_tips', 'drop_tips'):
            # 取/丢枪头必须有**下探**：下探深度用枪头盒 .xcmp 的 ZMax
            # （以前只走到"顶面 + clearance"就记事件，等于悬在盒子上方宣告"已取枪头"）
            bz, sz = float(b['pos'][2]), float(b['size'][2])
            gx_ = lw.load_xcmp_geometry(b.get('component_guid'))
            zh = (gx_ or {}).get('z_heights') or {}
            off = zh.get('ZMax')
            grip_z = (bz + float(off)) if off is not None else (bz + sz - 2.0)
            grip_z = round(min(max(grip_z, bz - 2.0), bz + sz + 30.0), 2)
            # ---- 穿透台面的滑槽（废液槽）：ZMax 会把人送到槽腔里，以前被钳住了 ----
            # 例：QC_FCA Thru Deck Waste Chute pos[2]=-110，size[2]=265 ->
            #     槽顶 = 155；ZMax=181.7 -> 世界 71.7（枪头伸进槽腔 83.3 mm）。
            # 以前 tools/check_mujoco.py 把滑槽建成**实心盒子**（它没有子件，hollow()
            # 不会挖空），下到 71.7 必然报穿透，所以这里把落点钳到 ZStart（槽口上方
            # 6 mm），并标 z_rule='slot_mouth(ZStart)' / z_clamped=true。
            # 第 39 轮起 check_mujoco 会按 .xcmp 的 CavityShapes 把空心件**真挖空**
            # （cavity_parts()），所以这里恢复成 .xcmp 的值（z_rule='zmax'）。
            # 只有"腔体数据缺失"时才回退到旧的钳位 —— 而且要立刻说出来。
            z_rule = 'zmax'
            cav = (gx_ or {}).get('cavities') or []
            hollow_known = bool(cav and (cav[0].get('shapes') or []))
            if off is not None and bz < 0.0 and grip_z < bz + sz and not hollow_known:
                z_start = zh.get('ZStart')
                alt = (bz + float(z_start)) if z_start is not None else None
                if alt is None or alt < bz + sz + 1.0:
                    alt = bz + sz + 6.0
                grip_z = round(alt, 2)
                z_rule = 'slot_mouth(ZStart)' if z_start is not None else 'slot_mouth(top+6)'
                z_rule += '+no_cavity_data'
            # ---- 枪头**塞不进去**的情况：不是几何建错，是真装不下 ----
            # 废液槽 `QC_FCA Thru Deck Waste Chute` 的腔口实测 30 × 75（.xcmp: Cuboid
            # Width=30 / Length=75，与网格顶面内孔 28 × 76 同口径）。8 通道的枪头阵列
            # 是 10.6 × 73.6 —— 放得下；**96 通道是 109.6 × 73.6，塞不进去**。
            # 所以 96 通道丢枪头时只能停在槽口（真机也换 96 位丢头工位，
            # 本工作区里没有那种工位，见 docs/39 §8）。这里如实钳住并记账，
            # 并把 footprint / opening 一起写进 tip_ops，便于核对谁放不下。
            drop_fit = None
            opening = _cavity_opening(gx_)
            if s.op == 'drop_tips' and opening:
                foot = _tip_footprint(int(getattr(s, 'channels', 0) or 0) or
                                      int(st['channels'] or 0))
                fits = (foot[0] <= opening[0] + 0.5) and (foot[1] <= opening[1] + 0.5)
                drop_fit = {'footprint': [round(v, 2) for v in foot],
                            'opening': [round(v, 2) for v in opening], 'fits': bool(fits)}
                if not fits:
                    # 塞不下 -> 只能停在**槽口**（把落点抬到槽口，不是压下去）
                    grip_z = round(max(grip_z, bz + sz), 2)
                    z_rule = 'slot_mouth(does_not_fit)'
            if grip_z < 0.0:                      # 兜底：任何情况下不许落到台面以下
                grip_z = 0.0
                z_rule += '+deck_clamp'
            pts = channel_points(inst, b['name'], wells)
            if pts:
                tx = sum(p[0] for p in pts) / len(pts)
                ty = sum(p[1] for p in pts) / len(pts)
            else:
                tx = float(b['pos'][0]) + float(b['size'][0]) / 2.0
                ty = float(b['pos'][1]) + float(b['size'][1]) / 2.0
            top = [tx, ty, round(b_top + clearance, 2)]
            if cur is None:
                cur = [tx, ty, top[2]]
            travel(cur, top)                    # 抬到安全高度 -> 平移 -> 下到盒子上方
            # 下探帧数不再手算：ramp() 按 Z 轴的 (v_max,a_max) 出梯形曲线。
            # 参考：真机取/丢枪头的下探速度是 <SpeedGetDiTis>125 / <SpeedDropDiTis>250 mm/s，
            # 但 LIHA Z 驱动的 MaxSpeed 只有 90 mm/s，取小值后仍是 90（受驱动限制，见 MOTION_DRIVE）。
            old_type = st['tip_type']
            old_len = float(st['tip_len'])
            if s.op == 'get_tips':
                # 取头前一刻还没枪头：喷嘴偏移必须已经归零，否则下探途中会偏低一个枪头长
                st['z_off'] = 0.0
                ramp(top, [tx, ty, grip_z])
            else:
                # 丢头前一刻还带着枪头：下探途中把 z_off 从 tip_len 平滑收到 0，
                # 让「喷嘴」与「枪头尖端」在这一段互相衔接，不出现瞬跳
                ramp(top, [tx, ty, grip_z], zo=(old_len, 0.0))
            # 触底/释放帧切换枪头状态：之后所有帧都带新的 has_tips / tip_len
            if s.op == 'get_tips':
                tt = tip_type_from_name(b['name'])
                st['has_tips'] = True
                st['tip_type'] = tt
                st['tip_len'] = TIP_LEN_MM.get(tt, DEFAULT_TIP_LEN)
                st['channels'] = int(s.channels or 0) or st['channels']
                st['tip_vol'] = 0.0
            else:
                st['has_tips'] = False
                st['tip_vol'] = 0.0
                st['tip_len'] = 0.0
                st['channels'] = 0
            # 触底这 3 帧：喷嘴就停在 grip_z（枪头刚套上/刚松开，还没被抬走）
            st['z_off'] = 0.0
            f_touch = len(frames)
            for _ in range(3):
                emit(tx, ty, grip_z, op=s.op, label=b['name'])
            tip_ops.append({'f0': f_touch, 'f1': len(frames) - 1, 'op': s.op,
                            'labware': b['name'], 'uid': b.get('uid'), 'wells': wells,
                            'tip_type': (st['tip_type'] if s.op == 'get_tips' else old_type),
                            'tip_len': round(float(st['tip_len']), 2),
                            'channels': int(st['channels'] or 0),
                            'has_tips': bool(st['has_tips']), 'z': grip_z,
                            'z_off_before': round(old_len, 2),
                            # 下面四个是「丢进废液槽」这条改动新加的（原字段一个没动）：
                            'z_rule': z_rule,                     # zmax / slot_mouth(...)
                            # 丢头位容不容得下这一排枪头（含叉口内空比对），塞不下时 z_rule 会是
                            # slot_mouth(does_not_fit)，见 _tip_footprint/_cavity_opening
                            'drop_fit': drop_fit,
                            'z_clamped': bool(z_rule != 'zmax'),   # 下探位被钳过没有
                            'labware_pos_z': round(bz, 2),         # 目标件 pos[2]（滑槽是负的）
                            'labware_top_z': round(bz + sz, 2)})   # 目标件顶面（滑槽槽口）
            events.append({'frame': len(frames) - 1, 'op': s.op,
                           'labware': b['name'], 'wells': wells,
                           'volume_ul': s.volume_ul, 'step': si,
                           'liquid_mm': round(liq.height(b['name'], first_w), 2),
                           'z': grip_z})
            # 抬起：取头后喷嘴要回到「尖端在 top」的位置，所以 z_off 0 -> tip_len；
            # 丢头后已无枪头，z_off 保持 0
            if s.op == 'get_tips':
                ramp([tx, ty, grip_z], top, zo=(0.0, float(st['tip_len'])))
            else:
                ramp([tx, ty, grip_z], top, zo=(0.0, 0.0))
            cur = top
            continue

        # ---------------- 吸液 / 排液（以及只到上方的其它动作） ----------------
        mode = s.op if s.op in ('aspirate', 'dispense') else 'top'
        st['channels'] = int(s.channels or (len(names) or 0))
        pts = channel_points(inst, b['name'], wells)
        if pts:
            tx = sum(p[0] for p in pts) / len(pts)
            ty = sum(p[1] for p in pts) / len(pts)
            ch_kw = _chan_kw(pts)
        else:
            fb = target_for(inst, wells, b['type'], clearance, dip,
                            'dip' if mode != 'top' else 'top')
            tx, ty = fb[0], fb[1]
            ch_kw = {'ys': [], 'ch_mask': [], 'n_wells': 0}
        if mode == 'top':
            tgt = [tx, ty, round(b_top + clearance, 2)]
            travel(cur, tgt)
            cur = tgt
            continue

        vol = abs(float(s.volume_ul or 0.0))
        h_before = liq.height(b['name'], first_w)
        v_before = float(liq._base(b['name'], first_w))
        z_start = liq.tip_z(b['name'], first_w, mode=mode)
        if z_start is None:                       # 没有几何：退回老的 target_for
            z_start = target_for(inst, wells, b['type'], clearance, dip, 'dip')[2]
        liq.apply(b['name'], wells, -vol if mode == 'aspirate' else vol)
        h_after = liq.height(b['name'], first_w)
        v_after = float(liq._base(b['name'], first_w))
        # 吸：吸前液面下 2mm -> 吸后液面下 1.5mm（跟随液面下降）
        # 排：液面上 h+1.0，随液面升高略微上提
        z_end = liq.tip_z(b['name'], first_w,
                          margin=1.5 if mode == 'aspirate' else 2.0, mode=mode)
        if z_end is None:
            z_end = z_start
        tip_before = float(st['tip_vol'])
        tip_after = max(0.0, tip_before + (vol if mode == 'aspirate' else -vol))

        approach = [tx, ty, round(b_top + clearance, 2)]
        travel(cur, approach)              # 先到目标正上方的安全高度
        last = frames[-1]
        # 下扎到吸/排高度：帧数由 Z 轴梯形曲线决定（不再是固定 4 帧）
        ramp([last['tx'], last['ty'], last['tz']], [tx, ty, z_start], **ch_kw)
        # 吸/排的停留时长：按体积/速度算（液体类别公式），再加班次延时 200ms
        hold = (pipette_frames(s.volume_ul, device)
                + int(round(ASPIRATION_DELAY_MS / 1000.0 * FPS)) if real_pipetting else 3)
        hold = max(3, int(hold))
        f0 = len(frames)
        # 停留帧内**逐帧跟踪真实液面**：tz 跟着液面走，枪头液量/孔内液量同步变化
        for k in range(1, hold + 1):
            u = k / float(hold)
            ue = u * u * (3 - 2 * u)
            st['tip_vol'] = tip_before + (tip_after - tip_before) * ue
            emit(tx, ty, z_start + (z_end - z_start) * ue, op=mode,
                 label='%s %s' % (b['name'], wells),
                 well_vol_ul=round(v_before + (v_after - v_before) * ue, 3), **ch_kw)
        st['tip_vol'] = tip_after
        f1 = len(frames) - 1
        liquid_ops.append({'f0': f0, 'f1': f1, 'op': mode, 'labware': b['name'],
                           'uid': b.get('uid'), 'wells': wells,
                           'vol_before': round(v_before, 3), 'vol_after': round(v_after, 3),
                           'h_before': round(h_before, 4), 'h_after': round(h_after, 4),
                           'tip_vol_before': round(tip_before, 3),
                           'tip_vol_after': round(tip_after, 3),
                           'z_start': round(z_start, 2), 'z_end': round(z_end, 2),
                           'n_wells': len(pts)})
        events.append({'frame': f1, 'op': mode,
                       'labware': b['name'], 'wells': wells,
                       'volume_ul': s.volume_ul, 'step': si,
                       'liquid_mm': round(h_after, 2), 'z': round(z_end, 2),
                       'h_before': round(h_before, 2), 'h_after': round(h_after, 2),
                       'vol_before': round(v_before, 2), 'vol_after': round(v_after, 2)})
        # 完成后**先平滑垂直抬离孔口**再横移（不拖着枪头刮孔壁）
        ramp([tx, ty, z_end], [tx, ty, approach[2]], 4, **ch_kw)
        cur = [tx, ty, approach[2]]

    # ---------------- 三臂调度：为**每一帧**算出三条臂各自的位姿 ----------------
    # （在此之前所有帧只有执行臂在动，其余两条死板停在归零位 —— 只要执行臂横移就会
    #  和它们撞上。tools/check_mujoco.py 实测 liha vs mca96 200/200 帧、174.6mm 穿透。）
    #
    # 第 83 轮：换臂不再用固定 8 帧瞬移，改成"并发窗口 + 真机梯形曲线"。窗口不够时会
    # **插帧**（换臂过渡帧），插帧把后面所有帧号后移，所以 events/tip_ops/liquid_ops/
    # moves/motion_clips 里的帧号必须按同一套 (at, k) 顺序重放一次（events 已经在
    # dispatch_arms 内部挪过了）。
    n_before = len(frames)
    arm_info, arm_conflict = dispatch_arms(frames, events)
    ins = list(arm_info.get('inserts') or [])
    if ins:
        for at, k in ins:
            for rec in (tip_ops + liquid_ops + moves):
                _shift_rec(rec, at, k)
            for rec in (ctx.get('clips') or []):
                _shift_rec(rec, at, k)

    # ---------------- 明细（给前端 / 下一阶段用） ----------------
    meta = {}
    for key, info in table.items():
        g = liq.geo.get(info['name'])
        if not g:
            continue
        meta[info['name']] = {
            'label': key, 'uid': info.get('uid'), 'name': info['name'],
            'type': info.get('type') or '', 'pos': [round(float(v), 2) for v in info['pos']],
            'size': [round(float(v), 2) for v in info['size']],
            'rows': g['rows'], 'cols': g['cols'],
            'pitch_x': g['pitch_x'], 'pitch_y': g['pitch_y'],
            'a1_x': g['a1_x'], 'a1_y': g['a1_y'], 'row_dir': g['row_dir'],
            'z_bottom': g['z_bottom'], 'z_top': g['z_top'],
            'well_depth': g['depth'], 'well_diam': g['well_diam'],
            'capacity_ul': g['capacity_ul'], 'initial_vol_ul': g['initial_vol_ul'],
            'geometry_source': g['source'],
            'component_guid': g.get('component_guid'),
        }
    liq.extras = {'labware_meta': meta, 'liquid_ops': liquid_ops, 'tip_ops': tip_ops,
                  'arm_dispatch': arm_info, 'arm_conflict': arm_conflict,
                  # 被 MOTION_N_MAX 压过的段（见 ramp()）+ 换臂过渡被延长/铺满的段
                  # （reason='arm_dispatch'，见 dispatch_arms）：逐段记倍率，不静默
                  'motion_clips': sorted(list(ctx.get('clips') or [])
                                         + list(arm_info.get('clips') or []),
                                         key=lambda c: (c.get('f0') or 0, c.get('arm') or ''))}
    return frames, events, moves


def build_with_meta(protocol, table, clearance=60.0, dip=15.0, liquid=None, instances=None, **kw):
    """同 build()，但把 labware_meta / liquid_ops / tip_ops 一并带回来。

    返回 {'frames','events','moves','labware_meta','liquid_ops','tip_ops',
          'arm_dispatch','arm_conflict','motion_params'}；
    build() 的 (frames, events, moves) 三元组签名保持不变（下游一堆调用方）。
    """
    liq = liquid or Liquid(protocol, table)
    frames, events, moves = build(protocol, table, clearance, dip, liquid=liq,
                                     instances=instances, **kw)
    ex = dict(liq.extras or {})
    # 主执行臂：帧数最多的那条（这些协议里就是真正做吸排的臂）
    arm_main = 'liha'
    cnt = {}
    for f in frames:
        k = f.get('arm')
        if k:
            cnt[k] = cnt.get(k, 0) + 1
    if cnt:
        arm_main = sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
    return {'frames': frames, 'events': events, 'moves': moves,
            'labware_meta': ex.get('labware_meta') or {},
            'liquid_ops': ex.get('liquid_ops') or [],
            'tip_ops': ex.get('tip_ops') or [],
            'arm_dispatch': ex.get('arm_dispatch') or {},
            'arm_conflict': ex.get('arm_conflict') or [],
            'motion_clips': ex.get('motion_clips') or [],
            'motion_params': motion_params(arm_main)}



def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('ir')
    ap.add_argument('tree')
    ap.add_argument('out')
    ap.add_argument('--arm', default=os.path.join(HERE, 'out', 'sc_arm_yup.json'))
    ap.add_argument('--clearance', type=float, default=60.0)
    ap.add_argument('--dip', type=float, default=15.0)
    a = ap.parse_args()

    proto = Protocol.from_dict(json.load(open(a.ir, encoding='utf-8')))
    instances, tmeta = load_instances(a.tree)
    table, unmatched = bind(proto, instances)
    anchor, nhead = head_anchor(a.arm)
    frames, events, moves = build(proto, table, a.clearance, a.dip)

    # ---- checks
    bad = []
    for f in frames:
        if not (0 <= f['tx'] <= DECK_W):
            bad.append(('X', f))
        if not (0 <= f['ty'] <= DECK_D):
            bad.append(('Y', f))
        if not (-50 <= f['tz'] <= 900):
            bad.append(('Z', f))

    doc = {
        'moves': moves,
        'meta': {'generator': 'core/stage.py', 'ir': os.path.basename(a.ir),
                 'tree': os.path.basename(a.tree), 'arm': os.path.basename(a.arm),
                 'unit': 'mm', 'up': 'Z', 'x0_needed': False},
        'fps': FPS,
        'anchor': anchor,
        'frames': frames,
        'events': events,
        'bindings': table,
        'report': {'steps': len(proto.steps), 'frames': len(frames),
                   'bound': len(table), 'unmatched': unmatched,
                   'head_parts': nhead, 'out_of_envelope': len(bad)},
    }
    with open(a.out, 'w', encoding='utf-8') as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1)

    print('IR        : %s (%d steps)' % (proto.name, len(proto.steps)))
    print('tree      : %s  (%d component instances)' % (os.path.basename(a.tree), len(instances)))
    print('anchor    : %s  (from %d HEAD parts)' % (anchor, nhead))
    print('bindings  : %d/%d' % (len(table), len(proto.labware)))
    for k, v in table.items():
        print('   %-18s -> %-30s %s %s' % (k, v['name'][:30], v['matched_by'], v['pos']))
    if unmatched:
        print('UNMATCHED : %s' % unmatched)
    print('frames    : %d  events %d' % (len(frames), len(events)))
    print('out of envelope: %d' % len(bad))
    for b in bad[:5]:
        print('   ', b)
    print('->', a.out)
    return 0


if __name__ == '__main__':
    sys.exit(main())
