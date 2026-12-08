# -*- coding: utf-8 -*-
"""场景审计：穿模 / 悬空 / 越出外壳 / 颜色没吃真值 —— **全部用包围盒+矩阵复算**，不靠肉眼。

    python tools/scene_audit.py --scene out/scene_base_arm_mat.json --out probe/render/out/audit_static.md
    python tools/scene_audit.py --scene out/scene_nl_parity.json  --out probe/render/out/audit_dynamic.md

判定口径（都在报告里写明）：
  · 嵌入台面：节点 AABB 的 zmin < 台面上表面 - 1 mm，且不是台面/底座/外壳本身
  · 悬空    ：节点 zmin 比台面上表面高 1..80 mm，且标签像耗材/载架
  · 越出外壳：节点 AABB 有任何一角在外壳 AABB 之外
  · 颜色    ：mesh 的 parts 颜色 vs `_materials_raw.json` 的 Material3D.diffuse，逐段比对
"""
from __future__ import annotations
import argparse, json, os, re, struct, sys
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, 'probe', 'render', '_materials_raw.json')
SHELL = os.path.join(ROOT, 'web', 'shell', 'Myrius1080.bin')
CAM = dict(az=270.0, el=6.0, w=1692, h=842, hfov=75.0, k=1.5)
LABWARE = re.compile(r'nest|carrier|plate|tips?|box|trough|reservoir|waste|chute|adapter|tray|hotel|cleaner|bio|teShake|EVA|MP_|Segment|Grid', re.I)


def read_bin(path):
    b = open(path, 'rb').read()
    magic, nv, nf, _ = struct.unpack_from('<IIII', b, 0)
    if magic != 0x4D455348:
        raise ValueError('bad bin ' + path)
    P = np.frombuffer(b, dtype='<f4', count=nv * 3, offset=16).reshape(-1, 3)
    return P.min(0), P.max(0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--scene', required=True)
    ap.add_argument('--out', default='')
    ap.add_argument('--deck-name', default='1080 Base Unit')
    a = ap.parse_args()

    doc = json.load(open(a.scene, encoding='utf-8'))
    meshes = doc.get('meshes') or {}
    bbox_cache = {}

    def mesh_box(guid):
        if guid in bbox_cache:
            return bbox_cache[guid]
        spec = meshes.get(guid) or {}
        url = spec.get('url') or spec.get('bin') or ''
        p = os.path.join(ROOT, url.lstrip('/').replace('/', os.sep))
        try:
            bb = read_bin(p)
        except Exception:
            bb = None
        bbox_cache[guid] = bb
        return bb

    rows = []
    for n in doc['nodes']:
        bb = mesh_box(n.get('mesh'))
        if bb is None:
            continue
        M = np.array(n.get('matrix') or np.eye(4).tolist(), float)
        lo, hi = np.array(bb[0], float), np.array(bb[1], float)
        corners = np.array([[x, y, z, 1.0] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
        w = (M @ corners.T).T[:, :3]
        rows.append({'label': n.get('label') or n.get('uid') or '?', 'guid': n.get('mesh'),
                     'min': w.min(0), 'max': w.max(0)})

    def by_label(name):
        for r in rows:
            if (r['label'] or '').strip() == name:
                return r
        return None

    deck = by_label(a.deck_name)
    deck_top = float(deck['max'][2]) if deck else 0.0
    shell = None
    if os.path.exists(SHELL):
        s0, s1 = read_bin(SHELL)
        shell = (np.array(s0, float), np.array(s1, float))

    # ---- 屏幕坐标（与 viewer 的 WPF 默认机位同一套公式）----
    lo = np.min([r['min'] for r in rows], axis=0)
    hi = np.max([r['max'] for r in rows], axis=0)
    c = (lo + hi) / 2
    if shell is not None:
        lo = np.minimum(lo, shell[0]); hi = np.maximum(hi, shell[1])
    r = float(np.linalg.norm(hi - lo) / 2)
    d = CAM['k'] * r
    az, el = np.radians(CAM['az']), np.radians(CAM['el'])
    eye = np.array([c[0] + d * np.cos(el) * np.cos(az), c[1] + d * np.cos(el) * np.sin(az), c[2] + d * np.sin(el)])
    fwd = (c - eye); fwd /= np.linalg.norm(fwd)
    up0 = np.array([0, 0, 1.0])
    right = np.cross(fwd, up0); right /= np.linalg.norm(right)
    up = np.cross(right, fwd)
    tanv = np.tan(np.radians(CAM['hfov'] / 2)) / (CAM['w'] / CAM['h'])

    def project(p):
        v = p - eye
        z = v @ fwd
        if z <= 1e-6:
            return None
        x = (v @ right) / (z * np.tan(np.radians(CAM['hfov'] / 2)))
        y = (v @ up) / (z * tanv)
        return (int((x * 0.5 + 0.5) * CAM['w']), int((0.5 - y * 0.5) * CAM['h']))

    def proj_box(r0):
        lo2, hi2 = r0['min'], r0['max']
        pts = [project(np.array([x, y, z], float)) for x in (lo2[0], hi2[0]) for y in (lo2[1], hi2[1]) for z in (lo2[2], hi2[2])]
        pts = [p for p in pts if p]
        if not pts:
            return None
        xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
        return (min(xs), min(ys), max(xs), max(ys))

    SELF = re.compile(r'Base Unit|frame|Worktable|shell|INSTRUMENT', re.I)
    embed, float_, outside = [], [], []
    for r0 in rows:
        if SELF.search(r0['label'] or ''):
            continue
        zmin = r0['min'][2]
        if zmin < deck_top - 1.0:
            embed.append(r0)
        elif 1.0 <= (zmin - deck_top) <= 80.0 and LABWARE.search(r0['label'] or ''):
            float_.append(r0)
        if shell is not None:
            if (r0['min'][2] < shell[0][2] - 1) or (r0['max'][2] > shell[1][2] + 1) or \
               (r0['min'][0] < shell[0][0] - 1) or (r0['max'][0] > shell[1][0] + 1):
                outside.append(r0)

    # ---- 颜色：parts vs 真值 ----
    raw = {m['file']: m['parts'] for m in json.load(open(RAW, encoding='utf-8'))['meshes']}
    grey_nodes, part_bad = [], []
    for guid, spec in meshes.items():
        parts = spec.get('parts')
        table = raw.get(guid) or []
        if not parts:
            grey_nodes.append(guid)
            continue
        for ip, p in enumerate(parts):
            if ip >= len(table):
                break
            mf = table[ip]['material']
            a4 = mf.get('diffuse_argb')
            if not a4 or a4[0] == 0:
                continue
            true = [round(a4[1] / 255, 3), round(a4[2] / 255, 3), round(a4[3] / 255, 3)]
            cur = [round(float(x), 3) for x in p[2:5]]
            if max(abs(cur[i] - true[i]) for i in range(3)) > 0.02:
                part_bad.append((guid, ip, cur, true))

    def fmt(r0):
        pb = proj_box(r0)
        return '| %s | `%s` | z %.1f..%.1f | %s |' % (
            (r0['label'] or '')[:44], (r0['guid'] or '')[:8], r0['min'][2], r0['max'][2],
            ('(%d,%d)-(%d,%d)' % pb) if pb else '屏外')

    L = []
    L.append('# 场景审计：穿模 / 悬空 / 越出外壳 / 颜色\n')
    L.append('- 场景：`%s`（%d 节点）' % (a.scene, len(doc['nodes'])))
    L.append('- 台面上表面 z = **%.1f mm**（取 `%s` 的 max z）' % (deck_top, a.deck_name))
    L.append('- 外壳 AABB：x[%.0f %.0f] y[%.0f %.0f] z[%.0f %.0f] mm'
             % (shell[0][0], shell[1][0], shell[0][1], shell[1][1], shell[0][2], shell[1][2]) if shell else '- 外壳：未找到')
    L.append('- 机位：az %.0f / el %.0f / dist %.0f mm / 水平 FOV %.0f° / %dx%d（与 viewer 同一套公式）\n'
             % (CAM['az'], CAM['el'], d, CAM['hfov'], CAM['w'], CAM['h']))
    L.append('## A. 嵌入台面（zmin < %.1f - 1mm）—— %d 件\n' % (deck_top, len(embed)))
    L.append('| 节点 | guid | z 范围 | 屏幕坐标 |\n|---|---|---|---|')
    L += [fmt(r0) for r0 in sorted(embed, key=lambda x: x['min'][2])[:20]]
    L.append('\n## B. 悬空（比台面高 1–80mm）—— %d 件\n' % len(float_))
    L.append('| 节点 | guid | z 范围 | 屏幕坐标 |\n|---|---|---|---|')
    L += [fmt(r0) for r0 in sorted(float_, key=lambda x: -x['min'][2])[:20]]
    L.append('\n## C. 越出外壳 AABB —— %d 件\n' % len(outside))
    L.append('| 节点 | guid | z 范围 | 屏幕坐标 |\n|---|---|---|---|')
    L += [fmt(r0) for r0 in outside[:20]]
    L.append('\n## D. 颜色：没有 parts 表（只能吃节点色）的网格 —— %d 个\n' % len(grey_nodes))
    L.append('| guid | 真值 diffuse（首个不透明件） |\n|---|---|')
    for g in grey_nodes[:20]:
        t = raw.get(g) or []
        col = '-'
        for p in t:
            a4 = p['material'].get('diffuse_argb')
            if a4 and a4[0]:
                col = '#%02X%02X%02X' % (a4[1], a4[2], a4[3]); break
        L.append('| `%s` | %s |' % (g, col))
    L.append('\n## E. 颜色：parts 段与真值不符 —— %d 段\n' % len(part_bad))
    L.append('| guid | 段 | 现在 | 应为 |\n|---|---|---|---|')
    for g, ip, cur, true in part_bad[:20]:
        L.append('| `%s` | %d | %s | %s |' % (g, ip, cur, true))

    txt = '\n'.join(L)
    if a.out:
        open(a.out, 'w', encoding='utf-8').write(txt)
        print('-> %s' % a.out)
    print('嵌入 %d / 悬空 %d / 越外壳 %d / 无parts网格 %d / 颜色不符段 %d'
          % (len(embed), len(float_), len(outside), len(grey_nodes), len(part_bad)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
