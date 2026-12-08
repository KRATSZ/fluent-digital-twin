# -*- coding: utf-8 -*-
"""生成**不依赖 FluentControl 原厂数据**的演示场景：`out/scene_demo_min.json` + `out/timeline_demo_min.json`。

## 为什么需要它

`assets/meshes/`（317 件原厂网格）和 `assets/modules/`（23 个原厂 x3d）不进公开仓库
（版权 + 有授权机器才提取得出来，见 `tools/extract_assets.py`）。没有它们，
`out/scene_nl.json` 一件网格都加载不出来 —— clone 下来就是白屏。

这个脚本只用**仓库里本来就有**的两样东西拼一个"能跑、能看"的场景：

  * `servers/fluent-mcp/core/labware.py::CATALOG` —— 我们自己维护的耗材尺寸表
    （96 孔板 127.76×85.48×14、FCA 200ul 枪头盒 128×88×16、废液槽 32×80…）
  * `tools/make_proxy_mesh.py` 里的参数化几何原语（`box` / `frustum` / `write_bin`）

产物写到 `out/_portable/meshes/*.bin`（meshbin，与 viewer 的 `loadBin` 同格式），
所以**不需要 assets/ 一个字节**也能在 `web/viewer.html` 里渲染出三臂 + 台面 + 耗材。

## 场景里有什么

    台面            1979 × 606.5，台面顶 Z = 0（与真机坐标系一致）
    载架 ×4         3 个装件 + 1 个空巢；枪头盒用一个 45mm 高的空心立架托起来
    96 孔板 ×2      平底 96 Well Flat（尺寸取自 CATALOG），A 板每孔 250 µL，B 板空
    FCA 200ul 枪头盒 ×1   托盘壳 + viewer 自己往盘里插 96 根枪头
    废液槽 ×1       穿过台面的槽口（丢枪头落进去）
    三臂            简化盒体，X 梁 → Y 小车 → Z 头 三层嵌套（frame 里 arms{} 驱动）

## 时间轴（fake 协议，约 20 s @ 24 fps）

取枪头 → 吸液（A 板 A1:H1 各 100 µL）→ 放液（B 板 A1:H1）→ 丢枪头 → 抬起。

运动学只用 `system.config` 里的**公开速度值**（`motion_params` 里逐条标了出处）：
LiHa X 200 mm/s ÷ 300 mm/s²、Z 90 ÷ 440（Y 未证实 → 120 ÷ 280，与
`out/timeline_nl.json` 的口径一致）。梯形曲线按帧积分，所以 `frames[i].v/a`
真就是轴速度，`tools/check_animation.py` 那套速度门禁能直接吃。

帧格式与 `out/timeline_nl.json` **同构**（`frames[i].arms{k:{x,y,z,nozzle_z}}`、
`v`/`a`/`tx,ty,tz`/`events`/`liquid_ops`/`tip_ops`/`motion_params`/`labware_meta`…），
`web/viewer.html` 不用改一行就能播。

用法::

    python tools/make_demo_scene.py              # 生成网格 + 场景 + 时间轴
    python tools/make_demo_scene.py --check      # 只校验产物在不在、结构对不对（CI 用）

**注意**：手臂是简化盒体，只求"三层嵌套的运动看得对"，不是原厂外观；
载架/枪头立架也是自造件（没有原厂网格可用）。所有非原厂件在产物里都标 `demo: true`。
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
sys.path.insert(0, os.path.join(HERE, 'tools'))

from core import labware as lw                      # noqa: E402
from core import stage                              # noqa: E402  运动学常量/梯形曲线的唯一出处
import make_proxy_mesh as ppm                       # noqa: E402  只要 box/frustum/write_bin
import numpy as np                                  # noqa: E402

OUT_DIR = os.path.join(HERE, 'out')
MESH_DIR = os.path.join(OUT_DIR, '_portable', 'meshes')
SCENE_PATH = os.path.join(OUT_DIR, 'scene_demo_min.json')
TIMELINE_PATH = os.path.join(OUT_DIR, 'timeline_demo_min.json')
MESH_URL = '/out/_portable/meshes/%s.bin'

FPS = 24
TIP_LEN = 51.0                       # 200 µL FCA 枪头（同 core/stage.py::TIP_LEN_MM）

# ------------------------------------------------------------------ 台面
DECK_X0, DECK_X1 = 0.0, 1979.0       # 项目已知台面范围（与 out/wt_full.json 一致）
DECK_Y0, DECK_Y1 = 0.0, 606.5
DECK_TOP = 0.0                       # 台面顶 Z = 0
DECK_TH = 18.0                       # 演示用台面厚度（只为了看起来是块板）

# 载架 / 耗材落位（演示常量：x, y 是左前角，z 是底面）
NEST_H = 7.0                         # SBS 巢高
STAND_H = 45.0                       # 枪头盒立架高（让 51mm 枪头有地方垂下去）
PLATE_A_XY = (300.0, 120.0)
PLATE_B_XY = (300.0, 330.0)
TIPBOX_XY = (620.0, 330.0)           # 与 B 板同一条 Y（换头时 Y 要动，画面才有变化）
NEST_EMPTY_XY = (900.0, 120.0)       # 一个空巢，让台面不空
CHUTE_XY = (700.0, 120.0)            # 废液槽（穿台面），紧邻 A 板右侧
CHUTE_TOP = 5.0                      # 槽口略高于台面
CHUTE_DEPTH = 110.0                  # 演示用槽深（原厂 265，太深会把地面拖到机身以下）

SAFE_Z = 110.0                       # 安全行程高度（枪尖 / 喷嘴的世界 Z）

# 三臂静姿态（X 落位取项目实测值：MCA96 557.3 / LiHa 277.5 / CGA 940.5）
ARM_X0 = {'mca96': 557.3, 'liha': 277.5, 'cga': 940.5}
PARK = {'mca96': (557.3, 460.0, 240.0), 'liha': (277.5, 460.0, 230.0),
        'cga': (940.5, 460.0, 200.0)}
ARM_COLOR = {'mca96': (0.62, 0.68, 0.78), 'liha': (0.84, 0.86, 0.89),
             'cga': (0.45, 0.48, 0.52)}

# ------------------------------------------------------------------ 速度（system.config 公开值）
# **直接从 core/stage.py 读**，不另抄一份：MOTION_DRIVE 里每条都是
# (MaxSpeed, MaxAcceleration, 出处)，出处是 system.config 的
# TeMotionDriveConfiguration/<ReducedMovementData> 加 <IdSuffix> 轴映射。
DRIVE = stage.MOTION_DRIVE


def _speed(arm, ax):
    v, a, src = DRIVE[arm][ax]
    return (float(v), float(a), src)


SPEED_LIHA = {ax: _speed('liha', ax) for ax in ('x', 'y', 'z')}
SPEED_TOL = 1.05                      # 与 tools/check_animation.py 的速度门禁同一判据


# ============================================================================ #
# 几何原语（复用 tools/make_proxy_mesh.py 的 box / frustum / write_bin）
# ============================================================================ #
def ring(cx, cy, z_top, r_in, r_out, depth, V, F, seg=10):
    """井口环面 + 内壁：**不封顶**，这样上面能看见 viewer 画的液体柱。"""
    b = len(V)
    for k in range(seg):
        a = 2.0 * math.pi * k / seg
        c, s = math.cos(a), math.sin(a)
        V.append((cx + r_in * c, cy + r_in * s, z_top))            # 3k+0 内沿上
        V.append((cx + r_out * c, cy + r_out * s, z_top))         # 3k+1 外沿上
        V.append((cx + r_in * c, cy + r_in * s, z_top - depth))   # 3k+2 内壁下
    for k in range(seg):
        i0, i1 = b + 3 * k, b + 3 * ((k + 1) % seg)
        F.extend([i0, i0 + 1, i1 + 1, i0, i1 + 1, i1])            # 顶环
        F.extend([i0, i1, i1 + 2, i0, i1 + 2, i0 + 2])            # 内壁画一圈（单面朝内）
        F.extend([i0, i1 + 2, i1, i0, i0 + 2, i1 + 2])            # 反向再画一遍（两侧可见）


def mesh_deck():
    V, F = [], []
    ppm.box((DECK_X0 - 20.0, DECK_Y0 - 20.0, DECK_TOP - DECK_TH),
            (DECK_X1 + 20.0, DECK_Y1 + 20.0, DECK_TOP), V, F)
    # 两侧台面导轨（真机上是插槽边轨，这里只要一条能看出"平面感"的线）
    for y0, y1 in ((DECK_Y0 + 4.0, DECK_Y0 + 26.0), (DECK_Y1 - 26.0, DECK_Y1 - 4.0)):
        ppm.box((DECK_X0, y0, DECK_TOP), (DECK_X1, y1, DECK_TOP + 8.0), V, F)
    return V, F


def mesh_nest():
    """SBS 巢：7mm 底板 + 一圈 3mm 高的挡边（载架）。"""
    V, F = [], []
    w, d, h = 132.0, 90.0, NEST_H
    ppm.box((0.0, 0.0, 0.0), (w, d, h), V, F)
    rim = 3.0
    ppm.box((0.0, 0.0, h), (w, rim, h + rim), V, F)
    ppm.box((0.0, d - rim, h), (w, d, h + rim), V, F)
    ppm.box((0.0, rim, h), (rim, d - rim, h + rim), V, F)
    ppm.box((w - rim, rim, h), (w, d - rim, h + rim), V, F)
    return V, F


def mesh_tipstand():
    """枪头盒立架：空心方框（51mm 枪头取头时要垂到盘下面去，中间不能有实体）。"""
    V, F = [], []
    w, d, h = 132.0, 90.0, STAND_H
    wall = 6.0
    ppm.box((0.0, 0.0, 0.0), (w, d, 4.0), V, F)                 # 底框
    ppm.box((0.0, 0.0, 4.0), (wall, d, h), V, F)
    ppm.box((w - wall, 0.0, 4.0), (w, d, h), V, F)
    ppm.box((wall, 0.0, 4.0), (w - wall, wall, h), V, F)
    ppm.box((wall, d - wall, 4.0), (w - wall, d, h), V, F)
    ppm.box((0.0, 0.0, h), (w, d, h + 3.0), V, F)               # 顶面托板
    return V, F


def mesh_plate(spec):
    """96 孔板：外壳（底板 + 四壁）+ 每孔一圈井口（开口朝上，液体看得见）。"""
    V, F = [], []
    W, D, H = spec.width, spec.depth, spec.height
    wall, floor = 2.0, 2.0
    ppm.box((0.0, 0.0, 0.0), (W, D, floor), V, F)
    ppm.box((0.0, 0.0, floor), (wall, D, H), V, F)
    ppm.box((W - wall, 0.0, floor), (W, D, H), V, F)
    ppm.box((wall, 0.0, floor), (W - wall, wall, H), V, F)
    ppm.box((wall, D - wall, floor), (W - wall, D, H), V, F)
    a1x, a1y_raw, row_dir = _plate_grid(spec)
    for r in range(spec.rows):
        for c in range(spec.cols):
            cx = a1x + c * spec.pitch_x
            cy = a1y_raw + r * row_dir * spec.pitch_y
            ring(cx, cy, H, spec.pitch_x * 0.36, spec.pitch_x * 0.46,
                 min(spec.height - floor, 8.5), V, F)
    return V, F


def mesh_tipbox(spec):
    """FCA 枪头托盘壳：底板 + 四壁 + 一圈盘沿（枪头由 viewer 的 buildTipRacks 插进去）。"""
    V, F = [], []
    W, D, H = spec.width, spec.depth, spec.height
    wall, floor = 2.0, 2.0
    ppm.box((0.0, 0.0, 0.0), (W, D, floor), V, F)
    ppm.box((0.0, 0.0, floor), (wall, D, H), V, F)
    ppm.box((W - wall, 0.0, floor), (W, D, H), V, F)
    ppm.box((wall, 0.0, floor), (W - wall, wall, H), V, F)
    ppm.box((wall, D - wall, floor), (W - wall, D, H), V, F)
    # 盘口一圈薄沿，读起来才像"托盘"而不是一个桶
    ppm.box((-1.0, -1.0, H), (W + 1.0, D + 1.0, H + 1.6), V, F)
    return V, F


def mesh_chute(spec):
    """废液槽（穿台面）：四壁 + 底板，槽口在 z=CHUTE_TOP，深度向下。

    真实件是 32×80×265 的穿台面槽；演示把槽深压到 110mm —— 否则场景包围盒会被拖到
    机身底面（-141）以下，viewer 按包围盒铺的地面就会悬空。
    """
    V, F = [], []
    W, D = spec.width, spec.depth
    z1, z0 = CHUTE_TOP, CHUTE_TOP - CHUTE_DEPTH
    wall = 3.0
    ppm.box((0.0, 0.0, z0), (W, D, z0 + 4.0), V, F)
    ppm.box((0.0, 0.0, z0 + 4.0), (wall, D, z1), V, F)
    ppm.box((W - wall, 0.0, z0 + 4.0), (W, D, z1), V, F)
    ppm.box((wall, 0.0, z0 + 4.0), (W - wall, wall, z1), V, F)
    ppm.box((wall, D - wall, z0 + 4.0), (W - wall, D, z1), V, F)
    # 槽口法兰（盖住台面开孔的缝）
    ppm.box((-4.0, -4.0, z1 - 1.0), (W + 4.0, D + 4.0, z1), V, F)
    return V, F


# ------------------------------------------------------------------ 手臂零件
# 三臂共用一个龙门坐标系（与真机一致：三条臂同一套 X/Y 行程，只有 X 落位不同）。
# 分工按 viewer 的 rig 层级来：
#   X_AXIS 件的局部 Y/Z **就是世界 Y/Z**（轴组只在 X 上平移）→ 烘成一条横跨台面的龙门桥
#   Y_AXIS 件的局部 X 相对臂的 X                        → 烘成骑在桥上的小车
#   Z_AXIS 件的局部 z=0 就是喷嘴所在工具点              → 烘成"头 + 向上的活塞杆 + 喷嘴"
ARM_Z = {                    # 龙门桥的 Z 区间（三条臂各一层，避免几何完全重叠）
    'liha': (430.0, 462.0),
    'mca96': (482.0, 514.0),
    'cga': (534.0, 566.0),
}


def mesh_bridge(z0, z1, x_half=40.0):
    """X 轴龙门桥：横跨台面整个 Y 向（0..606.5），X 向很窄 —— 它只跟着 X 平移。"""
    V, F = [], []
    ppm.box((-x_half, DECK_Y0, z0), (x_half, DECK_Y1, z1), V, F)
    # 桥两端的端板，让"桥"有厚度感
    for xa, xb in ((-x_half - 8.0, -x_half), (x_half, x_half + 8.0)):
        ppm.box((xa, DECK_Y0, z0 - 6.0), (xb, DECK_Y1, z1 + 6.0), V, F)
    # 桥下的导轨条（Y 小车骑在这上面）
    ppm.box((-16.0, DECK_Y0, z0 - 12.0), (16.0, DECK_Y1, z0), V, F)
    return V, F


def mesh_slider(z0, z1, x_half=46.0, y_half=30.0):
    """Y 轴小车：骑在龙门桥下面（局部原点 = 该臂的 (X, Y) 位置，z 是世界 z）。"""
    V, F = [], []
    ppm.box((-x_half, -y_half, z0 - 14.0), (x_half, y_half, z1 + 4.0), V, F)
    return V, F


def mesh_head(x_half=30.0, y_half=20.0, h=14.0, shaft_top=200.0,
              shaft_half=9.0, nozzle=True, nozzle_h=14.0):
    """Z 轴头：滑块（局部 z=0 就是喷嘴所在的工具点）+ 向上的活塞杆 + 喷嘴。"""
    V, F = [], []
    ppm.box((-x_half, -y_half, 0.0), (x_half, y_half, h), V, F)
    ppm.box((-shaft_half, -shaft_half, h), (shaft_half, shaft_half, shaft_top), V, F)
    if nozzle:
        ppm.frustum(0.0, 0.0, 0.0, 2.6, nozzle_h, 6.0, V, F, seg=10)
    return V, F


# ============================================================================ #
# 场景
# ============================================================================ #
def _plate_grid(spec):
    """CATALOG 的 a1_y 是"最小 Y"口径；timeline 要的是原厂口径（首孔 Y + row_dir）。"""
    a1y_raw = spec.a1_y + (spec.rows - 1) * spec.pitch_y
    return spec.a1_x, a1y_raw, -1


def _uid(name):
    return 'wt:demo/%s' % name


def build_scene(plate, tips, chute):
    meshes, nodes = {}, []

    def put(key, VF):
        V, F = VF
        path = os.path.join(MESH_DIR, key + '.bin')
        # make_proxy_mesh.write_bin 要 numpy 数组（box/frustum 产出的都是 list）
        Vn = np.asarray(V, dtype=np.float32)
        Fn = np.asarray(F, dtype=np.uint32).reshape(-1)
        n = ppm.write_bin(path, Vn, Fn)
        meshes[key] = {'obj': '', 'bin': '', 'url': MESH_URL % key,
                       'demo': True, 'vertex_count': int(len(Vn)),
                       'triangle_count': int(len(Fn) // 3), 'bytes': n}
        return key

    def node(mesh, label, pos=(0.0, 0.0, 0.0), color=(0.72, 0.73, 0.75),
             uid=None, arm=None, axis=None, channel=None):
        n = {'mesh': mesh,
             'matrix': [[1.0, 0.0, 0.0, float(pos[0])],
                        [0.0, 1.0, 0.0, float(pos[1])],
                        [0.0, 0.0, 1.0, float(pos[2])],
                        [0.0, 0.0, 0.0, 1.0]],
             'scale': 1.0, 'fit_note': 'ok', 'render_offset': None,
             'color': [round(float(c), 3) for c in color], 'color_src': 'demo',
             'label': label, 'uid': uid, 'proxy': False, 'proxy_reason': None,
             'demo': True}
        if arm:
            n['arm_key'] = arm
            n['arm_x0'] = float(ARM_X0[arm])
            n['axis'] = axis
            n['channel'] = channel
        nodes.append(n)
        return n

    # ---- 台面 / 载架
    deck_key = put('demo_deck', mesh_deck())
    node(deck_key, 'Demo Deck Plate（1979 × 606.5，台面顶 Z=0）', color=(0.74, 0.75, 0.77))

    nest_key = put('demo_nest', mesh_nest())
    stand_key = put('demo_tipstand', mesh_tipstand())
    for (x, y), label, key in (
            (PLATE_A_XY, 'Demo Nest A（96 孔板巢）', nest_key),
            (PLATE_B_XY, 'Demo Nest B（96 孔板巢）', nest_key),
            (NEST_EMPTY_XY, 'Demo Nest C（空巢）', nest_key),
            (TIPBOX_XY, 'Demo Tip Stand（枪头盒立架）', stand_key)):
        node(key, label, pos=(x, y, DECK_TOP), color=(0.55, 0.57, 0.60))

    # ---- 耗材
    plate_key = put('demo_plate96', mesh_plate(plate))
    tipbox_key = put('demo_tipbox', mesh_tipbox(tips))
    chute_key = put('demo_chute', mesh_chute(chute))

    node(plate_key, 'Demo_Plate_A', pos=(PLATE_A_XY[0], PLATE_A_XY[1], NEST_H),
         color=(0.94, 0.95, 0.96), uid=_uid('plate_a'))
    node(plate_key, 'Demo_Plate_B', pos=(PLATE_B_XY[0], PLATE_B_XY[1], NEST_H),
         color=(0.94, 0.95, 0.96), uid=_uid('plate_b'))
    node(tipbox_key, 'Demo_FCA 200ul', pos=(TIPBOX_XY[0], TIPBOX_XY[1], STAND_H),
         color=(0.88, 0.86, 0.80), uid=_uid('tipbox'))
    node(chute_key, 'Demo_Waste_Chute', pos=(CHUTE_XY[0], CHUTE_XY[1], CHUTE_TOP - CHUTE_DEPTH),
         color=(0.40, 0.42, 0.45), uid=_uid('chute'))

    # ---- 三臂（简化盒体：X 龙门桥 / Y 小车 / Z 头，三层嵌套）
    bridges = {k: put('demo_arm_bridge_' + k, mesh_bridge(*ARM_Z[k]))
               for k in ('mca96', 'liha', 'cga')}
    sliders = {
        'liha': put('demo_arm_slider_liha',
                    mesh_slider(ARM_Z['liha'][0] - 10.0, ARM_Z['liha'][1] + 6.0,
                                x_half=40.0, y_half=18.0)),
        'mca96': put('demo_arm_slider_mca96',
                     mesh_slider(ARM_Z['mca96'][0] - 10.0, ARM_Z['mca96'][1] + 6.0,
                                 x_half=76.0, y_half=52.0)),
        'cga': put('demo_arm_slider_cga',
                   mesh_slider(ARM_Z['cga'][0] - 10.0, ARM_Z['cga'][1] + 6.0,
                               x_half=72.0, y_half=52.0)),
    }
    heads = {
        'liha': put('demo_arm_head_liha', mesh_head(x_half=26.0, y_half=8.0, h=13.0,
                                                    shaft_top=200.0, shaft_half=6.0)),
        'mca96': put('demo_arm_head_mca96', mesh_head(x_half=95.0, y_half=72.0, h=45.0,
                                                      shaft_top=250.0, shaft_half=26.0,
                                                      nozzle=False)),
        'cga': put('demo_arm_head_cga', mesh_head(x_half=80.0, y_half=60.0, h=45.0,
                                                  shaft_top=330.0, shaft_half=24.0,
                                                  nozzle=False)),
    }
    for key in ('mca96', 'liha', 'cga'):
        col = ARM_COLOR[key]
        node(bridges[key], 'Demo Arm %s（X 轴龙门桥）' % key, color=col,
             arm=key, axis='X_AXIS')
        if key == 'liha':                       # 8 通道：每通道一套小车 + 通道头
            for k in range(8):
                node(sliders[key], 'Demo Arm liha Y carr[%d]' % k, color=col,
                     arm=key, axis='Y_AXIS', channel=k)
                node(heads[key], 'Demo Arm liha Z head[%d]' % k, color=col,
                     arm=key, axis='Z_AXIS', channel=k)
        else:
            node(sliders[key], 'Demo Arm %s（Y 轴小车）' % key, color=col,
                 arm=key, axis='Y_AXIS')
            node(heads[key], 'Demo Arm %s（Z 轴头）' % key, color=col,
                 arm=key, axis='Z_AXIS')
            if key == 'cga':
                node(heads[key], 'Demo Arm cga（夹爪头）', color=col,
                     arm=key, axis='GRIPPER_HEAD')

    meta = {
        'generator': 'tools/make_demo_scene.py',
        'source': 'demo（不依赖 FluentControl 原厂数据）',
        'workspace': 'demo_min · 无原厂数据也能跑',
        'unit': 'mm', 'up': 'Z',
        'arms': {k: float(v) for k, v in ARM_X0.items()},
        'animate_arm': 'liha',
        'hidden_for_view': [],
        'arm_rest_x': float(ARM_X0['liha']),
        'arm_axis': 'asis',
        # 三臂锚点全部取 0：手臂几何就是按"轴组原点"烘的，自洽即可
        'arm_anchors': {k: [0.0, 0.0, 0.0] for k in ('mca96', 'liha', 'cga')},
        'deck_range': [DECK_X0, DECK_X1, DECK_Y0, DECK_Y1],
        'deck_top_z': DECK_TOP,
        'note': ('台面与耗材尺寸取自 core/labware.py::CATALOG；载架、枪头立架、废液槽槽体与'
                 '三臂都是 tools/make_proxy_mesh.py 的参数化几何（不是原厂外观）。'
                 '原厂网格请在有 FluentControl 的机器上跑 tools/extract_assets.py。'),
    }
    return {'meta': meta, 'meshes': meshes, 'nodes': nodes}


# ============================================================================ #
# 时间轴
# ============================================================================ #
def _trap(dist, v, a):
    """梯形/三角速度曲线：返回 (总时长, 峰值速度)。"""
    d = abs(float(dist))
    if d < 1e-9:
        return 0.0, 0.0
    if d >= v * v / a:
        return d / v + v / a, v
    return 2.0 * math.sqrt(d / a), a * math.sqrt(d / a)


def _trap_at(dist, v, a, tau):
    """τ 秒时的 (位移, 速度, 加速度)，位移带符号。"""
    d = abs(float(dist))
    sign = 1.0 if dist >= 0 else -1.0
    if d < 1e-9:
        return 0.0, 0.0, 0.0
    t, vpk = _trap(d, v, a)
    if tau <= 0.0:
        return 0.0, 0.0, 0.0
    if tau >= t:
        return sign * d, 0.0, 0.0
    ta = vpk / a
    if tau < ta:
        s, vel, acc = 0.5 * a * tau * tau, a * tau, a
    elif tau > t - ta:
        s, vel, acc = d - 0.5 * a * (t - tau) ** 2, a * (t - tau), -a
    else:
        s, vel, acc = 0.5 * a * ta * ta + vpk * (tau - ta), vpk, 0.0
    return sign * s, sign * vel, sign * acc


def mount_speed(d_tool, dz_delta):
    """取/丢枪头那两段专用的速度表：把工具点 Z 速按 dz 占比压低。

    为什么要压：`nozzle_z = tz + dz`（viewer 的 mount 过渡口径，见 `_apply_mount_ramp`）。
    枪头装上/脱开的那一段里，喷嘴自己要相对工具点走 `|dz|`(51mm)；如果工具点还按
    Z 的 v_max(90 mm/s) 跑，喷嘴实际会到 90 + 90*51/46.6 ≈ 170 mm/s —— 真机 Z 轴
    不可能这么快（`tools/check_animation.py::arm_speed` 的门禁判据就是
    |Δarms.z|·fps / v_max ≤ 1.05）。所以这一段的工具点速度取
    `v_z * d_tool / (d_tool + |dz|) * 0.95`，让**喷嘴**贴着 v_max 走。
    """
    v = SPEED_LIHA['z'][0] * abs(d_tool) / max(1e-6, abs(d_tool) + abs(dz_delta)) * 0.95
    return {'x': SPEED_LIHA['x'], 'y': SPEED_LIHA['y'],
            'z': (v, SPEED_LIHA['z'][1], SPEED_LIHA['z'][2])}


def plan_move(p0, p1, speeds, min_frames=2):
    """三轴各自走自己的梯形曲线（各轴不超 v_max），整段时长 = 最慢那根轴。"""
    t_max = 0.0
    for ax in 'xyz':
        t_max = max(t_max, _trap(p1[ax] - p0[ax], speeds[ax][0], speeds[ax][1])[0])
    n = max(min_frames, int(math.ceil(t_max * FPS)))
    out = []
    for i in range(1, n + 1):
        tau = t_max * i / n
        pos, vel, acc = {}, {}, {}
        for ax in 'xyz':
            d = p1[ax] - p0[ax]
            pos[ax], vel[ax], acc[ax] = _trap_at(d, speeds[ax][0], speeds[ax][1], tau)
            pos[ax] += p0[ax]
        out.append((pos, vel, acc))
    return out


class Timeline(object):
    """把轨迹片段攒成 frames，并顺手记 events / tip_ops / liquid_ops。"""

    def __init__(self, plate, tips, chute):
        self.frames = []
        self.events = []
        self.tip_ops = []
        self.liquid_ops = []
        self.plate, self.tips, self.chute = plate, tips, chute
        self.cur = {'x': PARK['liha'][0], 'y': PARK['liha'][1], 'z': PARK['liha'][2]}
        self.state = {'tips': False, 'vol': 0.0, 'channels': 0, 'own': None, 'op': None,
                      'wells': '', 'label': '', 'n_wells': 0, 'well_vol': None}
        self.speeds = {k: (v[0], v[1]) for k, v in SPEED_LIHA.items()}

    # -- 单帧
    def _push(self, pose, vel, acc, ys, ch_mask):
        st = self.state
        tz = pose['z']
        nozzle = tz                       # 真实 nozzle 由 _apply_mount_ramp 统一修正
        dom = max('xyz', key=lambda ax: abs(vel[ax]))
        v = abs(vel[dom])
        a = acc[dom]
        arms = {}
        for key in ('mca96', 'liha', 'cga'):
            if key == 'liha':
                arms[key] = {'x': round(pose['x'], 4), 'y': round(pose['y'], 4),
                             'z': round(tz, 4), 'nozzle_z': round(nozzle, 4),
                             'v': round(v, 3)}
            else:
                px, py, pz = PARK[key]
                arms[key] = {'x': px, 'y': py, 'z': pz, 'nozzle_z': pz, 'v': 0.0}
        f = {
            'tx': round(pose['x'], 4), 'ty': round(pose['y'], 4), 'tz': round(tz, 4),
            'own': st['own'], 'arm': 'liha',
            'has_tips': bool(st['tips']), 'tip_len': TIP_LEN if st['tips'] else 0.0,
            'tip_vol_ul': round(st['vol'], 3), 'channels': int(st['channels']),
            'nozzle_z': round(nozzle, 4), 'tip_mount_dz': 0.0,
            'v': round(v, 3), 'a': round(a, 3),
            'arms': arms,
        }
        if ys:
            f['ys'] = [round(y, 4) for y in ys]
        if ch_mask:
            f['ch_mask'] = list(ch_mask)
            f['n_wells'] = len(ch_mask)
        if st['op']:
            f['op'] = st['op']
            f['label'] = st['label']
        if st['well_vol'] is not None:
            f['well_vol_ul'] = round(st['well_vol'], 3)
        self.frames.append(f)
        return f

    # -- 片段
    def move(self, to, speed=None, ys=None, ch_mask=None, force_frames=0):
        """走到 to=(x,y,z)；force_frames>0 时按指定帧数走完（移液那种"按体积配速"的段）。"""
        speed = speed or self.speeds
        p0 = dict(self.cur)
        if force_frames:
            n = int(force_frames)
            for i in range(1, n + 1):
                u = i / float(n)
                pose = {ax: p0[ax] + (to[ax] - p0[ax]) * u for ax in 'xyz'}
                # 速度/加速度按平均速度给（移液段的活塞速度不是轴限速）
                vel = {ax: (to[ax] - p0[ax]) / (n / float(FPS)) for ax in 'xyz'}
                acc = {ax: 0.0 for ax in 'xyz'}
                self._push(pose, vel, acc, ys, ch_mask)
            self.cur = dict(to)
            return
        for pose, vel, acc in plan_move(p0, to, speed):
            self._push(pose, vel, acc, ys, ch_mask)
        self.cur = dict(to)

    def hold(self, n, ys=None, ch_mask=None):
        pose = dict(self.cur)
        zeros = {ax: 0.0 for ax in 'xyz'}
        for _ in range(int(n)):
            self._push(pose, zeros, zeros, ys, ch_mask)

    def set_state(self, **kw):
        self.state.update(kw)

    # -- 事件
    def event(self, op, labware, wells='', volume=None, liquid_mm=0.0, z=0.0, **extra):
        e = {'frame': len(self.frames) - 1, 'op': op, 'labware': labware, 'wells': wells,
             'volume_ul': volume, 'step': len(self.events), 'liquid_mm': round(liquid_mm, 3),
             'z': round(z, 3)}
        e.update(extra)
        self.events.append(e)
        return e


def _apply_mount_ramp(frames):
    """把 nozzle_z 按 viewer 的 precomputeMountZ 口径补上（取头抬升 / 丢头下探的过渡）。

    与 `web/viewer.html::precomputeMountZ` 同一套判据：取头后到抬升顶点、丢头前从下降
    起点到触底，`nozzle_z = tz + tip_len * u`，其余帧 `nozzle_z = tz + (has_tips ? tip_len : 0)`。
    这样前端算出来的 mountZ 与本文件给的 nozzle_z 完全一致（不会在取/丢头那帧瞬跳一个枪头长）。
    """
    n = len(frames)
    tz = [float(f['tz']) for f in frames]
    ln = [float(f['tip_len']) for f in frames]
    out = [tz[i] + (ln[i] if frames[i]['has_tips'] else 0.0) for i in range(n)]
    u_arr = [1.0] * n
    attaches = [i for i in range(n) if frames[i]['has_tips'] and
                (i == 0 or not frames[i - 1]['has_tips'])]
    detaches = [i for i in range(n) if not frames[i]['has_tips'] and
                i > 0 and frames[i - 1]['has_tips']]
    for a in attaches:
        L = ln[a]
        if not (L > 0):
            continue
        j, peak = a, tz[a]
        while j + 1 < n and tz[j + 1] >= tz[j] - 0.35:
            j += 1
            peak = max(peak, tz[j])
            if j - a > 90:
                break
        if peak - tz[a] < 1:
            continue
        for i in range(a, j + 1):
            u = max(0.0, min(1.0, (tz[i] - tz[a]) / (peak - tz[a])))
            out[i] = tz[i] + L * u
            u_arr[i] = u
    for d in detaches:
        L = ln[d - 1]
        if not (L > 0):
            continue
        j, peak = d - 1, tz[d - 1]
        while j - 1 >= 0 and tz[j - 1] >= tz[j] - 0.35:
            j -= 1
            peak = max(peak, tz[j])
            if d - j > 90:
                break
        if peak - tz[d - 1] < 1:
            continue
        for i in range(j, d):
            u = max(0.0, min(1.0, (tz[i] - tz[d - 1]) / (peak - tz[d - 1])))
            out[i] = tz[i] + L * u
            u_arr[i] = u
    for i, f in enumerate(frames):
        f['nozzle_z'] = round(out[i], 4)
        f['tip_mount_dz'] = round(out[i] - tz[i], 4)
        A = f['arms']['liha']
        A['nozzle_z'] = round(out[i], 4)
        A['z'] = round(out[i], 4)          # 吸头锚点 = 喷嘴（anchor 为 0 时二者重合）
    return frames


def build_timeline(plate, tips, chute):
    a1x, a1y_raw, row_dir = _plate_grid(plate)
    plate_a = (PLATE_A_XY[0], PLATE_A_XY[1], NEST_H)
    plate_b = (PLATE_B_XY[0], PLATE_B_XY[1], NEST_H)
    tipbox = (TIPBOX_XY[0], TIPBOX_XY[1], STAND_H)
    chute_p = (CHUTE_XY[0], CHUTE_XY[1], CHUTE_TOP - CHUTE_DEPTH)

    def col1(lab_pos):
        """8 通道落在第 1 列（A1:H1）：X = 板左沿 + a1_x，Y = 8 行中点。"""
        return (lab_pos[0] + a1x, lab_pos[1] + a1y_raw - 3.5 * plate.pitch_y)

    def rows_y(lab_pos):
        return [lab_pos[1] + a1y_raw + r * row_dir * plate.pitch_y for r in range(8)]

    tx, ty = col1(tipbox)
    ax, ay = col1(plate_a)
    bx, by = col1(plate_b)
    cx = CHUTE_XY[0] + chute.width / 2.0
    cy = CHUTE_XY[1] + chute.depth / 2.0

    stand_tray_top = tipbox[2] + tips.height          # 76.0
    pick_z = stand_tray_top + 2.4                     # 喷嘴进到盘口里 2.4mm（同真机 2.3）
    well_bottom_a = plate_a[2] + 3.5
    well_bottom_b = plate_b[2] + 3.5
    well_top_a = plate_a[2] + plate.height
    vol0, vol_take = 250.0, 100.0
    mm_per_ul = 10.5 / 360.0                          # 演示取的井深/容量（≈0.0292 mm/µL）
    h_before = vol0 * mm_per_ul
    h_after = (vol0 - vol_take) * mm_per_ul
    h_disp_before, h_disp_after = 0.0, vol_take * mm_per_ul
    asp_start = well_top_a - 1.0                      # 下探起点（井口以下 1mm）
    asp_end = well_bottom_a + h_after - 1.2           # 吸完停在"液面下 1.2mm"
    disp_start = well_top_a - 1.0
    disp_end = well_bottom_b + 1.8                    # 排液口贴近井底
    chute_drop = CHUTE_TOP + 20.0                     # 丢头：枪头尖在槽口上方 20mm

    ch = list(range(8))
    ys_pick, ys_a, ys_b = rows_y(tipbox), rows_y(plate_a), rows_y(plate_b)

    tl = Timeline(plate, tips, chute)
    tl.set_state(own=None, tips=False, channels=0)

    # ---- 1. 回停泊位（起手式：一帧原地）
    tl.hold(2)

    # ---- 2. 到枪头盒上方
    tl.set_state(own='Demo_FCA 200ul')
    tl.move({'x': tx, 'y': ty, 'z': SAFE_Z}, ys=ys_pick, ch_mask=ch)
    # ---- 3. 下探取头
    tl.move({'x': tx, 'y': ty, 'z': pick_z}, ys=ys_pick, ch_mask=ch)
    tip_f0 = len(tl.frames)
    tl.set_state(tips=True, channels=8, vol=0.0, op='get_tips',
                 label='Demo_FCA 200ul 第 1 列', wells='')
    tl.hold(3, ys=ys_pick, ch_mask=ch)
    tip_f1 = len(tl.frames) - 1
    tl.event('get_tips', 'Demo_FCA 200ul', z=pick_z)
    tl.tip_ops.append({
        'f0': tip_f0, 'f1': tip_f1, 'op': 'get_tips', 'labware': 'Demo_FCA 200ul',
        'uid': _uid('tipbox'), 'wells': '', 'tip_type': '200ul', 'tip_len': TIP_LEN,
        'channels': 8, 'has_tips': True, 'z': round(pick_z, 3), 'z_off_before': 0.0,
        'z_rule': 'zmax', 'drop_fit': None, 'z_clamped': False,
        'labware_pos_z': tipbox[2], 'labware_top_z': round(stand_tray_top, 3)})
    tl.set_state(op=None)

    # ---- 4. 抬起 + 走到 A 板
    #     这一段的 dz 从 0 抬到 51（枪头装到喷嘴上的过渡），喷嘴自己要走这 51mm，
    #     所以工具点的 Z 速要按 dz 占比压到 43 mm/s 左右（详见 mount_speed()）
    tl.move({'x': tx, 'y': ty, 'z': SAFE_Z}, speed=mount_speed(SAFE_Z - pick_z, TIP_LEN),
            ys=ys_pick, ch_mask=ch)
    tl.set_state(own='Demo_Plate_A')
    tl.move({'x': ax, 'y': ay, 'z': SAFE_Z}, ys=ys_a, ch_mask=ch)
    tl.move({'x': ax, 'y': ay, 'z': asp_start}, ys=ys_a, ch_mask=ch)

    # ---- 5. 吸液 8 × 100 µL（按体积配速：26 帧 ≈ 1.08 s）
    liq_f0 = len(tl.frames)
    tl.set_state(op='aspirate', label='Demo_Plate_A A1:H1',
                 wells=','.join('ABCDEFGH'[r] + '1' for r in range(8)),
                 n_wells=8, well_vol=vol0 - vol_take, vol=0.0)
    for k in range(1, 27):
        u = k / 26.0
        tl.move({'x': ax, 'y': ay, 'z': asp_start + (asp_end - asp_start) * u},
                force_frames=1, ys=ys_a, ch_mask=ch)
        tl.state['vol'] = vol_take * u
        tl.state['well_vol'] = vol0 - vol_take * u
        tl.frames[-1]['tip_vol_ul'] = round(vol_take * u, 3)
        tl.frames[-1]['well_vol_ul'] = round(vol0 - vol_take * u, 3)
    liq_f1 = len(tl.frames) - 1
    tl.set_state(vol=vol_take)
    tl.event('aspirate', 'Demo_Plate_A',
             wells=','.join('ABCDEFGH'[r] + '1' for r in range(8)),
             volume=vol_take, liquid_mm=h_after, z=asp_end,
             h_before=round(h_before, 3), h_after=round(h_after, 3),
             vol_before=vol0, vol_after=vol0 - vol_take)
    tl.liquid_ops.append({
        'f0': liq_f0, 'f1': liq_f1, 'op': 'aspirate', 'labware': 'Demo_Plate_A',
        'uid': _uid('plate_a'),
        'wells': ','.join('ABCDEFGH'[r] + '1' for r in range(8)),
        'vol_before': vol0, 'vol_after': vol0 - vol_take,
        'h_before': round(h_before, 4), 'h_after': round(h_after, 4),
        'tip_vol_before': 0.0, 'tip_vol_after': vol_take,
        'z_start': round(asp_start, 3), 'z_end': round(asp_end, 3), 'n_wells': 8})
    tl.set_state(op=None)

    # ---- 6. 抬起 + 走到 B 板 + 放液
    tl.move({'x': ax, 'y': ay, 'z': SAFE_Z}, ys=ys_a, ch_mask=ch)
    tl.set_state(own='Demo_Plate_B')
    tl.move({'x': bx, 'y': by, 'z': SAFE_Z}, ys=ys_b, ch_mask=ch)
    tl.move({'x': bx, 'y': by, 'z': disp_start}, ys=ys_b, ch_mask=ch)
    liq_f0 = len(tl.frames)
    tl.set_state(op='dispense', label='Demo_Plate_B A1:H1',
                 wells=','.join('ABCDEFGH'[r] + '1' for r in range(8)),
                 n_wells=8, well_vol=0.0)
    for k in range(1, 27):
        u = k / 26.0
        tl.move({'x': bx, 'y': by, 'z': disp_start + (disp_end - disp_start) * u},
                force_frames=1, ys=ys_b, ch_mask=ch)
        tl.frames[-1]['tip_vol_ul'] = round(vol_take * (1.0 - u), 3)
        tl.frames[-1]['well_vol_ul'] = round(vol_take * u, 3)
    liq_f1 = len(tl.frames) - 1
    tl.set_state(vol=0.0)
    tl.event('dispense', 'Demo_Plate_B',
             wells=','.join('ABCDEFGH'[r] + '1' for r in range(8)),
             volume=vol_take, liquid_mm=h_disp_after, z=disp_end,
             h_before=round(h_disp_before, 3), h_after=round(h_disp_after, 3),
             vol_before=0.0, vol_after=vol_take)
    tl.liquid_ops.append({
        'f0': liq_f0, 'f1': liq_f1, 'op': 'dispense', 'labware': 'Demo_Plate_B',
        'uid': _uid('plate_b'),
        'wells': ','.join('ABCDEFGH'[r] + '1' for r in range(8)),
        'vol_before': 0.0, 'vol_after': vol_take,
        'h_before': round(h_disp_before, 4), 'h_after': round(h_disp_after, 4),
        'tip_vol_before': vol_take, 'tip_vol_after': 0.0,
        'z_start': round(disp_start, 3), 'z_end': round(disp_end, 3), 'n_wells': 8})
    tl.set_state(op=None)

    # ---- 7. 抬起 → 废液槽上方 → 丢枪头
    tl.move({'x': bx, 'y': by, 'z': SAFE_Z}, ys=ys_b, ch_mask=ch)
    tl.set_state(own='Demo_Waste_Chute')
    tl.move({'x': cx, 'y': cy, 'z': SAFE_Z})
    # 下探这段 dz 要从 51 收回 0（枪头留在槽口），同样按 dz 占比压工具点 Z 速
    tl.move({'x': cx, 'y': cy, 'z': chute_drop},
            speed=mount_speed(chute_drop - SAFE_Z, -TIP_LEN))
    tip_f0 = len(tl.frames)
    tl.set_state(tips=False, channels=0, vol=0.0, op='drop_tips',
                 label='Demo_Waste_Chute', wells='')
    tl.hold(3)
    tip_f1 = len(tl.frames) - 1
    tl.event('drop_tips', 'Demo_Waste_Chute', z=chute_drop)
    tl.tip_ops.append({
        'f0': tip_f0, 'f1': tip_f1, 'op': 'drop_tips', 'labware': 'Demo_Waste_Chute',
        'uid': _uid('chute'), 'wells': '', 'tip_type': '200ul', 'tip_len': 0.0,
        'channels': 0, 'has_tips': False, 'z': round(chute_drop, 3),
        'z_off_before': TIP_LEN, 'z_rule': 'zmax',
        'drop_fit': {'footprint': [63.0, 72.0], 'opening': [chute.width, chute.depth],
                     'fits': True},
        'z_clamped': False, 'labware_pos_z': chute_p[2],
        'labware_top_z': round(CHUTE_TOP, 3)})
    tl.set_state(op=None)

    # ---- 8. 抬起收尾
    tl.move({'x': cx, 'y': cy, 'z': SAFE_Z})
    tl.hold(4)

    frames = _apply_mount_ramp(tl.frames)
    return frames, tl


# ------------------------------------------------------------------ 时间轴其余字段
def labware_meta(plate, tips, chute):
    a1x, a1y_raw, row_dir = _plate_grid(plate)

    def entry(label, uid, pos, size, **kw):
        d = {'label': label, 'uid': uid, 'name': label, 'type': kw.pop('type'),
             'pos': [round(float(v), 3) for v in pos],
             'size': [round(float(v), 3) for v in size],
             'rows': kw.pop('rows'), 'cols': kw.pop('cols'),
             'pitch_x': kw.pop('pitch_x'), 'pitch_y': kw.pop('pitch_y'),
             'a1_x': kw.pop('a1_x'), 'a1_y': kw.pop('a1_y'),
             'row_dir': row_dir, 'geometry_source': 'demo:CATALOG',
             # 与 out/timeline_nl.json 同构的字段（原厂口径来自 .xcmp，演示没有 → 自造稳定 id）
             'component_guid': 'demo-' + uid.replace('/', '-').replace(':', '-')}
        d.update(kw)
        return d

    plate_kw = dict(type=plate.name, rows=plate.rows, cols=plate.cols,
                    pitch_x=plate.pitch_x, pitch_y=plate.pitch_y,
                    a1_x=a1x, a1_y=a1y_raw,
                    z_bottom=round(NEST_H + 3.5, 3),
                    z_top=round(NEST_H + plate.height, 3),
                    well_depth=10.5, well_diam=6.96, capacity_ul=360.0)
    out = {}
    out['Demo_Plate_A'] = entry('Demo_Plate_A', _uid('plate_a'),
                                (PLATE_A_XY[0], PLATE_A_XY[1], NEST_H),
                                (plate.width, plate.depth, plate.height),
                                initial_vol_ul=250.0, **plate_kw)
    out['Demo_Plate_B'] = entry('Demo_Plate_B', _uid('plate_b'),
                                (PLATE_B_XY[0], PLATE_B_XY[1], NEST_H),
                                (plate.width, plate.depth, plate.height),
                                initial_vol_ul=0.0, **plate_kw)
    out['Demo_FCA 200ul'] = entry('Demo_FCA 200ul', _uid('tipbox'),
                               (TIPBOX_XY[0], TIPBOX_XY[1], STAND_H),
                               (tips.width, tips.depth, tips.height),
                               type=tips.name, rows=tips.rows, cols=tips.cols,
                               pitch_x=tips.pitch_x, pitch_y=tips.pitch_y,
                               a1_x=a1x, a1_y=a1y_raw,
                               z_bottom=round(STAND_H + 2.0, 3),
                               z_top=round(STAND_H + tips.height, 3),
                               well_depth=0.0, well_diam=0.0, capacity_ul=0.0,
                               initial_vol_ul=0.0, tip_count=tips.tip_count)
    out['Demo_Waste_Chute'] = entry('Demo_Waste_Chute', _uid('chute'),
                                    (CHUTE_XY[0], CHUTE_XY[1], CHUTE_TOP - CHUTE_DEPTH),
                                    (chute.width, chute.depth, CHUTE_DEPTH),
                                    type='FCA Thru Deck Waste Chute（demo 浅槽）',
                                    rows=0, cols=0, pitch_x=0.0, pitch_y=0.0,
                                    a1_x=0.0, a1_y=0.0,
                                    z_bottom=round(CHUTE_TOP - CHUTE_DEPTH, 3),
                                    z_top=round(CHUTE_TOP, 3),
                                    well_depth=0.0, well_diam=0.0, capacity_ul=0.0,
                                    initial_vol_ul=0.0)
    return out


def bindings(meta):
    out = {}
    for label, m in meta.items():
        out[label] = {
            'name': label, 'uid': m['uid'], 'pos': m['pos'], 'size': m['size'],
            'matrix': [[1.0, 0.0, 0.0, m['pos'][0]], [0.0, 1.0, 0.0, m['pos'][1]],
                       [0.0, 0.0, 1.0, m['pos'][2]], [0.0, 0.0, 0.0, 1.0]],
            'matched_by': 'demo', 'type': m['type'],
            'component_guid': 'demo-' + m['uid'].replace('/', '-').replace(':', '-'),
        }
    return out


def motion_params():
    """与 out/timeline_nl.json 同构；数值/出处全部来自 core/stage.py::MOTION_DRIVE。"""
    per_arm = {}
    for arm in ('liha', 'mca96', 'cga'):
        per_arm[arm] = {ax: {'v_max': float(DRIVE[arm][ax][0]),
                             'a_max': float(DRIVE[arm][ax][1]),
                             'source': DRIVE[arm][ax][2]} for ax in ('x', 'y', 'z')}
    return {
        'x': per_arm['liha']['x'], 'y': per_arm['liha']['y'], 'z': per_arm['liha']['z'],
        'arm': 'liha', 'profile': stage.MOTION_PROFILE, 'fps': FPS,
        'n_range': [stage.MOTION_N_MIN, 0],
        'n_max': None,
        'n_max_source': 'demo 不压缩运动：帧数由梯形曲线决定，任何一帧不超 v_max',
        'units': 'mm/s, mm/s^2',
        'source': ('system.config TeMotionDriveConfiguration/<ReducedMovementData>'
                   '（<MaxSpeed>/<MaxAcceleration>，按 <IdSuffix> 做轴映射，逐轴出处见 per_arm[*][*].source）；'
                   '主执行臂 liha；曲线 trapezoid；LiHa 的 Y 轴在本机配置里没有驱动条目，'
                   '取 Y 轴驱动 MaxSpeed{100,140}/MaxAcceleration{200,360} 的中位数 120/280（映射未证实）'),
        'per_arm': per_arm,
        'v_semantics': 'frames[i].v/.a = 当帧**执行臂工具点**的指令速度/加速度（梯形曲线，减速为负）',
        'arm_v_semantics': 'frames[i].arms[k].v = 该臂自己当帧的速度标量 mm/s（停泊臂恒 0）',
    }


def build_timeline_json(frames, tl, meta):
    xs = [f['arms']['liha']['x'] for f in frames]
    gap_min = min(abs(ARM_X0['mca96'] - ARM_X0['liha']), abs(ARM_X0['liha'] - ARM_X0['cga']),
                  abs(ARM_X0['mca96'] - ARM_X0['cga']))
    return {
        'meta': {'generator': 'tools/make_demo_scene.py',
                 'animation_source': 'demo（手写假协议，不依赖原厂数据）',
                 'text': '演示协议：取 200µL 枪头 → 从 Demo_Plate_A 的 A1:H1 吸 8×100 µL → '
                         '放到 Demo_Plate_B 的 A1:H1 → 丢弃枪头',
                 'gwl': None, 'deck': 'demo（内置布局常量）',
                 'arm_axis': 'asis', 'arm_executes': 'liha'},
        'fps': FPS,
        'anchor': [0.0, 0.0, 0.0],
        'anchors': {k: [0.0, 0.0, 0.0] for k in ('mca96', 'liha', 'cga')},
        'x0': float(ARM_X0['liha']),
        'frames': frames,
        'events': tl.events,
        'moves': [],
        'bindings': bindings(meta),
        'labware_meta': meta,
        'liquid_ops': tl.liquid_ops,
        'tip_ops': tl.tip_ops,
        'motion_params': motion_params(),
        'motion_clips': [],
        'arm_dispatch': {
            'order': ['mca96', 'liha', 'cga'],
            'park': {k: float(v[0]) for k, v in PARK.items()},
            'ramp': 0, 'ramp_mode': 'demo-not-needed', 'gap_min': round(gap_min, 3),
            'worst': None, 'phases': [], 'sweep': None,
            'arms_x': {'liha': [round(min(xs), 3), round(max(xs), 3)]},
            'inserts': [], 'extend_frames': 0, 'windows': [], 'hold_windows': [],
            'clips': [], 'v_bad': [], 'v_ratio': 1.0, 'frames': len(frames),
        },
        'arm_conflict': [],
        'report': {
            'steps': len(tl.events), 'gwl_steps': 0, 'frames': len(frames),
            'bound': len(tl.events), 'unmatched': [], 'head_parts': 0,
            'out_of_envelope': 0, 'liquid_ops': len(tl.liquid_ops),
            'tip_ops': len(tl.tip_ops), 'moves': 0, 'motion_clips': 0,
            'arm_order': ['mca96', 'liha', 'cga'], 'arm_gap_min': round(gap_min, 3),
            'arm_extend_frames': 0, 'arm_windows': 0, 'arm_v_bad': 0, 'arm_conflict': [],
            'tip_box': 'Demo_FCA 200ul',
            'demo': True,
            'note': ('演示数据：协议是手写的（没有 .gwl / 原厂台面求值），'
                     '耗材尺寸取自 core/labware.py::CATALOG'),
        },
    }


# ============================================================================ #
# 校验 / CLI
# ============================================================================ #
def axis_speed_ratios(frames):
    """三臂 x/y/z 逐帧速度比 |Δ|·fps / v_max（判据与 tools/check_animation.py::arm_speed 一致）。

    这个 demo 时间轴最容易踩的坑就在 Z：取/丢枪头的 mount 过渡会让喷嘴比工具点多走一个
    枪头长，不压速就会超 Z 轴 v_max。这里把它变成可断言的门禁，而不是"看起来还行"。
    """
    fps = float(FPS)
    worst = {}
    bad = []
    for arm in ('mca96', 'liha', 'cga'):
        for ax in ('x', 'y', 'z'):
            vmax = float(DRIVE[arm][ax][0])
            m = 0.0
            for i in range(1, len(frames)):
                d = abs(frames[i]['arms'][arm][ax] - frames[i - 1]['arms'][arm][ax])
                r = d * fps / vmax
                if r > m:
                    m = r
                if r > SPEED_TOL:
                    bad.append((arm, ax, i, round(r, 3)))
            worst['%s.%s' % (arm, ax)] = round(m, 4)
    return worst, bad


def check():
    """--check：产物在不在、结构对不对（不重新生成）。"""
    bad = []
    for p in (SCENE_PATH, TIMELINE_PATH):
        if not os.path.exists(p):
            bad.append('缺产物 %s（先跑 python tools/make_demo_scene.py）' % p)
    if bad:
        print('\n'.join(bad))
        return 1
    sc = json.load(open(SCENE_PATH, encoding='utf-8'))
    tl = json.load(open(TIMELINE_PATH, encoding='utf-8'))
    miss_mesh = [k for k, v in (sc.get('meshes') or {}).items()
                 if not os.path.exists(os.path.join(MESH_DIR, k + '.bin'))]
    if miss_mesh:
        bad.append('缺 meshbin：%s' % ', '.join(miss_mesh[:5]))
    arms = {n.get('arm_key') for n in sc['nodes'] if n.get('arm_key')}
    if arms != {'mca96', 'liha', 'cga'}:
        bad.append('场景里三臂不全：%s' % sorted(arms))
    for f in tl['frames'][:1] + tl['frames'][-1:]:
        for k in ('tx', 'ty', 'tz', 'v', 'a', 'nozzle_z', 'arms'):
            if k not in f:
                bad.append('帧缺字段 %s' % k)
        for k in ('mca96', 'liha', 'cga'):
            if k not in f['arms']:
                bad.append('帧缺 arms.%s' % k)
    for k in ('meta', 'fps', 'anchors', 'frames', 'events', 'moves', 'bindings',
              'labware_meta', 'liquid_ops', 'tip_ops', 'motion_params', 'arm_dispatch'):
        if k not in tl:
            bad.append('时间轴缺字段 %s' % k)
    ratios, sp_bad = axis_speed_ratios(tl['frames'])
    if sp_bad:
        bad.append('轴速超限 %d 帧（最大比值 %s）：%s'
                   % (len(sp_bad), max(ratios.items(), key=lambda kv: kv[1]),
                      sp_bad[:6]))
    if bad:
        print('FAIL：\n  - ' + '\n  - '.join(bad))
        return 1
    print('OK：%s（%d 节点 / %d 网格）  %s（%d 帧 = %.1f s）'
          % (os.path.relpath(SCENE_PATH, HERE), len(sc['nodes']), len(sc['meshes']),
             os.path.relpath(TIMELINE_PATH, HERE), len(tl['frames']),
             len(tl['frames']) / float(tl['fps'])))
    print('  轴速比值（|Δ|·fps / v_max，判据 ≤%.2f）：%s'
          % (SPEED_TOL, '  '.join('%s=%.2f' % (k, v) for k, v in ratios.items())))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog='make_demo_scene.py',
        description='生成不依赖原厂数据的演示场景（out/scene_demo_min.json + out/timeline_demo_min.json）')
    ap.add_argument('--check', action='store_true', help='只校验已有产物，不生成')
    a = ap.parse_args(argv)
    if a.check:
        return check()

    plate = lw.CATALOG['96 Well Flat']
    tips = lw.CATALOG['FCA, 200ul Filtered']
    chute = lw.CATALOG['FCA Thru Deck Waste Chute']

    os.makedirs(MESH_DIR, exist_ok=True)
    os.makedirs(OUT_DIR, exist_ok=True)
    sc = build_scene(plate, tips, chute)
    # 本场景不含原厂外壳网格，显式声明：viewer 看到 shell:null 就不会去请求
    # web/shell/Myrius1080.bin，避免在没有原厂数据的机器上留一条 404。
    sc['shell'] = None
    with open(SCENE_PATH, 'w', encoding='utf-8') as fh:
        json.dump(sc, fh, ensure_ascii=False, indent=1)

    frames, tl = build_timeline(plate, tips, chute)
    meta = labware_meta(plate, tips, chute)
    tlj = build_timeline_json(frames, tl, meta)
    with open(TIMELINE_PATH, 'w', encoding='utf-8') as fh:
        json.dump(tlj, fh, ensure_ascii=False, indent=1)

    mb = sum(v['bytes'] for v in sc['meshes'].values()) / 1048576.0
    tris = sum(v['triangle_count'] for v in sc['meshes'].values())
    xs = [f['arms']['liha']['x'] for f in frames]
    ys = [f['arms']['liha']['y'] for f in frames]
    zs = [f['arms']['liha']['z'] for f in frames]
    vs = [f['v'] for f in frames]
    print('场景 -> %s' % os.path.relpath(SCENE_PATH, HERE))
    print('  节点 %d / 网格 %d（%.2f MB / %d 三角面）-> %s'
          % (len(sc['nodes']), len(sc['meshes']), mb, tris,
             os.path.relpath(MESH_DIR, HERE)))
    print('时间轴 -> %s' % os.path.relpath(TIMELINE_PATH, HERE))
    print('  帧数 %d = %.2f s @ %d fps；事件 %d / 吸排 %d / 取头 %d'
          % (len(frames), len(frames) / float(FPS), FPS, len(tl.events),
             len(tl.liquid_ops), len(tl.tip_ops)))
    print('  LiHa 运动范围：X %.1f..%.1f  Y %.1f..%.1f  Z(喷嘴) %.1f..%.1f mm'
          % (min(xs), max(xs), min(ys), max(ys), min(zs), max(zs)))
    print('  速度峰值 %.1f mm/s（限速 %s mm/s）'
          % (max(vs), '/'.join('%s=%.0f' % (ax, SPEED_LIHA[ax][0]) for ax in 'xyz')))
    return check()


if __name__ == '__main__':
    sys.exit(main())

