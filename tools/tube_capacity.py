# -*- coding: utf-8 -*-
"""管位容积：从已解码的 .xmsh 网格几何算，不靠人拿尺子量，也不手填数字。

    python tools/tube_capacity.py report          # 打印每个管子的几何推导与估算容积
    python tools/tube_capacity.py emit            # 写 templates/tube_capacity.json
    python tools/tube_capacity.py --check         # 与 json 比对（防手改/防漂移）

**先说一个必须说清的实测结论**：317 件 .xmsh 里，管子类网格（tube_16x100 / tube_13x100 /
tube_falcon / falcon_50ml）导出的都是**只有外轮廓的封闭壳**——每个高度环只有一个半径簇，
没有任何内壁面（脚本里的 has_inner_wall 会给出这个判定并列出证据）。
所以「内径」不可能从网格直接量出来，只能：
  1. 从网格量 **外径 D_out、总高 H、底部锥段高度 h_cone、直壁段可用高度**（这些是真量出来的）
  2. 对壁厚 wall_mm 取一个**显式假设**（默认 1.0 mm，PP 圆底管常见值），并在 json 里写明
  3. V = π ((D_out/2 - wall)² · h_usable)，单位 mm³ = µl
同时给出 **薄壁上限 V_max = π (D_out/2)² h_usable** 作为该假设的上界，
两个数一起写进 json，判定时用**下界**（V_point），保守。
证据等级：几何量 = 实测（网格顶点直接算出）；容积 = **推测（几何近似 + 壁厚假设）**。
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MESH_DIR = os.path.join(HERE, 'assets', 'meshes')
OUT_JSON = os.path.join(HERE, 'templates', 'tube_capacity.json')

# 管子类网格的筛选口径：名字像管子，且三个方向里两个是细的（排除管架/载体）
NAME_PREFIX = ('tube_', 'falcon_', 'eppi_')
MAX_DIA_MM = 60.0
MIN_HEIGHT_MM = 40.0

# 壁厚假设（唯一的假设值，写在 json 里，改这里就要重跑 emit）
PARAMS = {
    'wall_mm': 1.0,
    'wall_mm_note': ('PP 圆底/锥底管常见壁厚；网格没有内壁面，这一项是假设不是测量。'
                     '改用别的值时 mapped/gap 判定会跟着变，见 --wall 选项'),
    'rim_margin_mm': 2.0,
    'rim_margin_note': '管口到液面留 2 mm（不装满），同样是假设，与壁厚一起标在 json 里',
}


def load_obj_vertices(path):
    vs = []
    with open(path, 'r', encoding='utf-8', errors='replace') as fh:
        for line in fh:
            if line.startswith('v '):
                a = line.split()
                if len(a) >= 4:
                    vs.append((float(a[1]), float(a[2]), float(a[3])))
    return vs


def analyse(mesh_json, wall_mm, rim_margin_mm):
    """一个网格 -> 几何量 + 容积估算。返回 None 表示不像管子（不参与）。"""
    with open(mesh_json, encoding='utf-8') as fh:
        meta = json.load(fh)
    name = meta.get('name') or ''
    if not name.lower().startswith(NAME_PREFIX):
        return None
    size = [float(x) for x in (meta.get('size') or [0, 0, 0])]
    obj = os.path.join(MESH_DIR, os.path.basename(mesh_json)[:-5] + '.obj')
    if not os.path.exists(obj):
        return None
    vs = load_obj_vertices(obj)
    if len(vs) < 12:
        return None
    ext = [max(v[i] for v in vs) - min(v[i] for v in vs) for i in range(3)]
    axis = max(range(3), key=lambda i: ext[i])
    rad = [i for i in range(3) if i != axis]
    dia = max(ext[i] for i in rad)
    height = ext[axis]
    if dia > MAX_DIA_MM or height < MIN_HEIGHT_MM:
        return {'name': name, 'skipped': '不像管子（直径 %.1f / 高 %.1f）' % (dia, height),
                'size': size, 'vertices': len(vs)}
    # 径向中心
    cx = (max(v[rad[0]] for v in vs) + min(v[rad[0]] for v in vs)) / 2.0
    cy = (max(v[rad[1]] for v in vs) + min(v[rad[1]] for v in vs)) / 2.0
    base_z = min(v[axis] for v in vs)
    rings = {}
    for v in vs:
        z = round(v[axis] - base_z, 3)
        r = math.hypot(v[rad[0]] - cx, v[rad[1]] - cy)
        rings.setdefault(z, []).append(r)
    # 多边形的外接半径会把圆高估（16 边形：r_circum = r_nominal / cos(pi/16)），
    # 所以用网格元数据里的外形尺寸做上盖，取两者的较小值。
    r_global = max(max(rs) for rs in rings.values())
    r_cap = min(r_global, 0.5 * min(ext[rad[0]], ext[rad[1]]))
    profile = [(z, min(max(rs), r_cap)) for z, rs in sorted(rings.items())]
    z_base, z_top = profile[0][0], profile[-1][0]

    # 直壁段起点（信息量，不参与容积计算）：第一个半径达到 r_cap 98% 的高度
    z_straight = None
    for z, r in profile:
        if r >= 0.98 * r_cap:
            z_straight = z
            break

    # 内壁面判定：管口那一环上有没有两个相距 > 1.0 mm 的半径簇。
    # 阈值不能太小：锥形管口（tube_falcon）的半径是 8.6/9.0/9.49/10.0 阶梯，
    # 相邻间距 0.4~0.51 mm，用 0.4 mm 当阈值会把**锥度**误判成内壁。
    # 1.0 mm 是"薄壁管的内外壁间距"与"锥口阶梯"的分界，同时把最大间距记下来备查。
    top_rs = sorted(rings[z_top])
    clusters = []
    for r in top_rs:
        if not clusters or r - clusters[-1][-1] > 1.0:
            clusters.append([r])
        else:
            clusters[-1].append(r)
    has_inner_wall = len(clusters) >= 2
    rim_gap_mm = round(max((b - a for a, b in zip(top_rs, top_rs[1:])), default=0.0), 3)

    # 容积 = 沿高度对 r(z) 做圆台积分（锥底/锥形管都成立），
    # 壁厚按 wall_mm 从半径里扣掉；管口留 rim_margin_mm 不装满。
    z_fill = z_top - rim_margin_mm

    def integrate(dr):
        v = 0.0
        for i in range(len(profile) - 1):
            z1, r1 = profile[i]
            z2, r2 = profile[i + 1]
            if z2 <= z_base:
                continue
            lo, hi = z1, min(z2, z_fill)
            if hi <= lo:
                continue
            # 线性插值到截断高度
            k = (hi - z1) / (z2 - z1)
            ra = max(0.0, r1 - dr)
            rb = max(0.0, r2 - dr)
            rb_cut = ra + (rb - ra) * k
            v += math.pi * (hi - lo) * (ra * ra + ra * rb_cut + rb_cut * rb_cut) / 3.0
        return v

    d_out = 2.0 * r_cap
    h_usable = max(0.0, z_fill - z_base)
    r_in = max(0.1, r_cap - wall_mm)
    v_point = integrate(wall_mm)
    v_max = integrate(0.0)
    return {
        'name': name,
        'mesh': os.path.basename(mesh_json),
        'obj': os.path.basename(obj),
        'size': size,
        'vertices': len(vs),
        'axis': 'xyz'[axis],
        'd_out_mm': round(d_out, 3),
        'height_mm': round(z_top - z_base, 3),
        'bottom_cone_mm': round((z_straight if z_straight is not None else 0.0) - z_base, 3),
        'rim_ring_radii_mm': [round(x, 2) for x in top_rs][:8],
        'rim_max_gap_mm': rim_gap_mm,
        'has_inner_wall': has_inner_wall,
        'wall_mm': wall_mm,
        'd_in_mm': round(r_in * 2.0, 3),
        'h_usable_mm': round(h_usable, 3),
        'volume_ul': round(v_point, 1),
        'volume_thin_wall_ul': round(v_max, 1),
        'evidence': '推测（几何近似 + 壁厚假设）',
        'note': ('外径/总高/可用高度/圆台积分都是从网格顶点算出来的（实测）；'
                 '内径靠 wall_mm 假设，所以最终容积是几何近似。'
                 + ('网格**没有内壁面**（管口环只有一个半径簇）。' if not has_inner_wall
                    else '管口环有两个半径簇，可能带内壁面。')),
    }


def build(wall_mm=None, rim_margin_mm=None):
    """扫全部网格 -> (tubes, skipped)。可复跑，没有任何手填的容积数字。"""
    wall = PARAMS['wall_mm'] if wall_mm is None else float(wall_mm)
    rim = PARAMS['rim_margin_mm'] if rim_margin_mm is None else float(rim_margin_mm)
    tubes, skipped = [], []
    for p in sorted(glob.glob(os.path.join(MESH_DIR, '*.json'))):
        if os.path.basename(p) == '_manifest.json':
            continue
        try:
            r = analyse(p, wall, rim)
        except Exception as ex:                      # noqa: BLE001
            skipped.append({'mesh': os.path.basename(p), 'why': '解析失败：%s' % ex})
            continue
        if r is None:
            continue
        if 'skipped' in r:
            skipped.append(dict(r, mesh=os.path.basename(p)))
        else:
            tubes.append(r)
    tubes.sort(key=lambda t: t['name'])
    return tubes, skipped


def table(wall_mm=None, rim_margin_mm=None):
    tubes, skipped = build(wall_mm, rim_margin_mm)
    return {
        'version': 1,
        'note': ('管位容积。由 tools/tube_capacity.py emit 生成，不许手改；'
                 'tools/test_vendor_map.py 会重算比对，不一致直接 FAIL。'),
        'source': {'meshes': 'assets/meshes/*.json + *.obj（317 件已解码网格）',
                   'script': 'tools/tube_capacity.py'},
        'assumptions': PARAMS,
        'evidence': ('几何量（外径/总高/锥段/可用高度）= 实测（网格顶点）；'
                     '容积 = 推测（几何近似 + 壁厚假设）'),
        'key_rule': ('本地实例名里的管径写法 G<dia>x<len>mm 对应网格名 tube_<dia>x<len>，'
                     '例如台面上的 G16x100mm -> tube_16x100'),
        'tubes': tubes,
        'skipped': skipped,
    }


def lookup_index(tb=None):
    """网格名 -> 容积。同时给出 'G16x100mm' 这种实例名写法 -> 网格名 的换算。"""
    tb = tb or table()
    return {t['name']: t for t in tb['tubes']}


def volume_for_instance(name, tb=None):
    """台面实例名（如 G16x100mm[003]）-> 该管子的估算容积（µl）；认不出返回 None。

    换算规则写在 json 的 key_rule 里：G16x100mm -> tube_16x100。
    """
    import re
    m = re.search(r'g\s*(\d{1,2})\s*x\s*(\d{2,3})\s*mm', name or '', re.IGNORECASE)
    if not m:
        return None
    key = 'tube_%sx%s' % (m.group(1), m.group(2))
    idx = lookup_index(tb)
    hit = idx.get(key)
    if hit is None:
        return None
    return {'tube': key, 'volume_ul': hit['volume_ul'],
            'evidence': hit['evidence'], 'wall_mm': hit['wall_mm']}


def cmd_report(a):
    tb = table(a.wall, a.rim)
    print('网格目录 : %s' % os.path.relpath(MESH_DIR, HERE))
    print('假设     : wall_mm=%s  rim_margin_mm=%s（%s）'
          % (tb['assumptions']['wall_mm'], tb['assumptions']['rim_margin_mm'],
             '网格无内壁面，壁厚是假设' if True else ''))
    print('-' * 104)
    print('%-24s %-7s %-7s %-7s %-9s %-8s %-9s %s'
          % ('网格', 'D_out', 'D_in', '可用高', '估算µl', '薄壁上界', '内壁面', '证据'))
    print('-' * 104)
    for t in tb['tubes']:
        print('%-24s %-7.2f %-7.2f %-7.1f %-9.0f %-8.0f %-9s %s'
              % (t['name'][:24], t['d_out_mm'], t['d_in_mm'], t['h_usable_mm'],
                 t['volume_ul'], t['volume_thin_wall_ul'],
                 '有' if t['has_inner_wall'] else '无', t['evidence']))
    if tb['skipped']:
        print('\n跳过 %d 件：%s' % (len(tb['skipped']),
                                 [(x.get('name') or x.get('mesh'), x.get('why') or x.get('skipped'))
                                  for x in tb['skipped']][:6]))
    print('\n台面实例换算示例：G16x100mm[003] -> %s' % volume_for_instance('G16x100mm[003]', tb))
    return 0


def cmd_emit(a):
    tb = table(a.wall, a.rim)
    with open(OUT_JSON, 'w', encoding='utf-8', newline='\n') as fh:
        json.dump(tb, fh, ensure_ascii=False, indent=2)
        fh.write('\n')
    print('写出 %s（%d 个管子，跳过 %d 件）'
          % (os.path.relpath(OUT_JSON, HERE), len(tb['tubes']), len(tb['skipped'])))
    return 0


def cmd_check(a):
    if not os.path.exists(OUT_JSON):
        print('缺 %s（先跑 emit）' % OUT_JSON)
        return 2
    disk = json.load(open(OUT_JSON, encoding='utf-8'))
    now = table(a.wall, a.rim)
    a1 = json.loads(json.dumps(disk, ensure_ascii=False, sort_keys=True))
    b1 = json.loads(json.dumps(now, ensure_ascii=False, sort_keys=True))
    if a1 == b1:
        print('tube_capacity.json 与当前网格算出来的一致（%d 个管子）' % len(now['tubes']))
        return 0
    print('tube_capacity.json 与重算结果不一致（网格换了或参数改了，重跑 emit）')
    for k in ('tubes', 'skipped', 'assumptions'):
        if a1.get(k) != b1.get(k):
            print('  差异字段：%s' % k)
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', nargs='?', default='report', choices=['report', 'emit', 'check'])
    ap.add_argument('--wall', type=float, default=None, help='壁厚假设 mm（默认取 PARAMS）')
    ap.add_argument('--rim', type=float, default=None, help='管口余量 mm（默认取 PARAMS）')
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()
    if a.check or a.cmd == 'check':
        return cmd_check(a)
    if a.cmd == 'emit':
        return cmd_emit(a)
    return cmd_report(a)


if __name__ == '__main__':
    sys.exit(main())
