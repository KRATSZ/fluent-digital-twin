# -*- coding: utf-8 -*-
"""修 B 类悬空件：补 render_offset.z = -z_min（纯数据层，不动台面语义）。
顺带把 C 类 46 条按"开口区 / 边缘 / 内部"粗分（只是分类，不做新几何判据）。

    python tools/fix_float.py --scene out/scene_base_arm_mat.json --out out/scene_base_arm_fix.json
"""
from __future__ import annotations
import argparse, json, os, re, struct, sys
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHELL = os.path.join(ROOT, 'web', 'shell', 'Myrius1080.bin')
TARGETS = ['TeShake MTP Nest 1 Pos Portrait', 'Wash Station Trough Nest', 'EVA[001]', '96 MCA96 Tips']
SKIP = re.compile(r'Base Unit|frame|Worktable|shell|INSTRUMENT', re.I)
ARM = re.compile(r'^arm_')


def read_bin(p):
    b = open(p, 'rb').read()
    magic, nv, nf, _ = struct.unpack_from('<IIII', b, 0)
    P = np.frombuffer(b, dtype='<f4', count=nv * 3, offset=16).reshape(-1, 3).astype(float)
    I = np.frombuffer(b, dtype='<u4', count=nf, offset=16 + nv * 12).reshape(-1, 3).astype(int)
    return P, I


def inside(pts, V, F):
    A, B, C = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    e1, e2 = B - A, C - A
    d = np.array([1.0, 0.0, 0.0])
    h = np.cross(d, e2)
    a = (e1 * h).sum(1)
    ok = np.abs(a) > 1e-12
    f = np.zeros_like(a); f[ok] = 1.0 / a[ok]
    s = pts[:, None, :] - A[None, :, :]
    u = f * (s * h).sum(2)
    q = np.cross(s, e1)
    v = f * (q * d).sum(2)
    t = f * (e2 * q).sum(2)
    hit = ok & (u >= 0) & (u <= 1) & (v >= 0) & (u + v <= 1) & (t > 1e-9)
    return (hit.sum(1) % 2) == 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--scene', required=True)
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    doc = json.load(open(a.scene, encoding='utf-8'))
    meshes = doc.get('meshes') or {}
    cache, SV, SI = {}, *read_bin(SHELL)

    def box(g):
        if g in cache:
            return cache[g]
        p = os.path.join(ROOT, ((meshes.get(g) or {}).get('url') or '').lstrip('/').replace('/', os.sep))
        try:
            V, _ = read_bin(p); cache[g] = (V.min(0), V.max(0))
        except Exception:
            cache[g] = None
        return cache[g]

    def world(n, bb):
        M = np.array(n.get('matrix') or np.eye(4).tolist(), float)
        lo, hi = bb
        cs = np.array([[x, y, z, 1.0] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
        w = (M @ cs.T).T[:, :3]
        return w.min(0), w.max(0)

    deck = next((n for n in doc['nodes'] if (n.get('label') or '').strip() == '1080 Base Unit'), None)
    deck_top = world(deck, box(deck['mesh']))[1][2] if deck else 0.0

    fixed = []
    for n in doc['nodes']:
        lab = n.get('label') or ''
        if not any(t in lab for t in TARGETS):
            continue
        bb = box(n.get('mesh'))
        if bb is None:
            continue
        lo, hi = world(n, bb)
        dz = deck_top - lo[2]
        if abs(dz) < 0.01:
            continue
        M = np.array(n.get('matrix') or np.eye(4).tolist(), float)
        M[2, 3] += dz
        n['matrix'] = M.tolist()
        n['render_offset'] = [0.0, 0.0, float(dz)]
        fixed.append((lab[:44], lo[2], lo[2] + dz, dz))

    # C 类粗分
    cw = SV[:, 0].max() - SV[:, 0].min()
    cx0, cx1 = SV[:, 0].min(), SV[:, 0].max()
    cy1 = SV[:, 1].max()
    groups = {'开口区(前缘)': 0, '边缘(左右/顶部)': 0, '内部': 0}
    for n in doc['nodes']:
        lab = n.get('label') or ''
        if SKIP.search(lab) or ARM.search(lab):
            continue
        bb = box(n.get('mesh'))
        if bb is None:
            continue
        lo, hi = world(n, bb)
        pts = np.array([lo, hi, (lo + hi) / 2])
        if inside(pts, SV, SI).any():
            continue
        if lo[1] < SV[:, 1].min() + 0.05 * cy1 or hi[1] > cy1:
            groups['开口区(前缘)'] += 1
        elif hi[0] > cx1 - 0.05 * cw or lo[0] < cx0 + 0.05 * cw or hi[2] > SV[:, 2].max() - 1:
            groups['边缘(左右/顶部)'] += 1
        else:
            groups['内部'] += 1

    json.dump(doc, open(a.out, 'w', encoding='utf-8'), ensure_ascii=False)
    print('修正悬空件 %d 个 -> %s' % (len(fixed), a.out))
    for lab, z0, z1, dz in fixed:
        print('  %-46s z %.2f -> %.2f  (dz %+.2f)' % (lab, z0, z1, dz))
    print('C 类粗分：', groups)
    return 0


if __name__ == '__main__':
    sys.exit(main())
