# -*- coding: utf-8 -*-
"""场景审计 v2：手臂过滤 + **逐三角面**越界判据 + 悬空清单（带 z 修正建议）。

    python tools/scene_audit2.py --scene out/scene_base_arm_mat.json --out probe/render/out/audit2_static.md

与 v1 的区别：
  · `arm_` 前缀的节点不参与"嵌入台面"（吸液时枪头本来就低于台面 z=0，属正常物理）；
  · "越出外壳"改成**点在外壳网格体内**的射线奇偶判定（外壳 526 面，包络盒法会误报开口处立柱）；
  · 悬空件给出原 z 与建议 z（按 `mesh_origin_z` 约定补 `render_offset`）。
"""
from __future__ import annotations
import argparse, json, os, re, struct, sys
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHELL = os.path.join(ROOT, 'web', 'shell', 'Myrius1080.bin')
LABWARE = re.compile(r'nest|carrier|plate|tips?|box|trough|reservoir|waste|chute|adapter|tray|hotel|cleaner|bio|shake|EVA|Segment|Grid', re.I)
SKIP = re.compile(r'Base Unit|frame|Worktable|shell|INSTRUMENT', re.I)
ARM = re.compile(r'^arm_')


def read_bin(path):
    b = open(path, 'rb').read()
    magic, nv, nf, _ = struct.unpack_from('<IIII', b, 0)
    if magic != 0x4D455348:
        raise ValueError('bad bin ' + path)
    P = np.frombuffer(b, dtype='<f4', count=nv * 3, offset=16).reshape(-1, 3).astype(np.float64)
    I = np.frombuffer(b, dtype='<u4', count=nf, offset=16 + nv * 12).reshape(-1, 3).astype(np.int64)
    return P, I


def inside_mesh(pts, V, F):
    """射线奇偶法：从点沿 +X 打一条射线，数穿面次数。向量化到所有点。"""
    out = np.zeros(len(pts), bool)
    A, B, C = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    for i, p in enumerate(pts):
        d = np.array([1.0, 0.0, 0.0])
        e1, e2 = B - A, C - A
        h = np.cross(d, e2)
        a = (e1 * h).sum(1)
        ok = np.abs(a) > 1e-12
        f = np.zeros_like(a); f[ok] = 1.0 / a[ok]
        s = p - A
        u = f * (s * h).sum(1)
        q = np.cross(s, e1)
        v = f * (q * d).sum(1)
        t = f * (e2 * q).sum(1)
        hit = ok & (u >= 0) & (u <= 1) & (v >= 0) & (u + v <= 1) & (t > 1e-9)
        out[i] = (hit.sum() % 2) == 1
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--scene', required=True)
    ap.add_argument('--out', default='')
    a = ap.parse_args()
    doc = json.load(open(a.scene, encoding='utf-8'))
    meshes = doc.get('meshes') or {}
    cache = {}

    def box(guid):
        if guid in cache:
            return cache[guid]
        spec = meshes.get(guid) or {}
        p = os.path.join(ROOT, (spec.get('url') or '').lstrip('/').replace('/', os.sep))
        try:
            V, I = read_bin(p)
            cache[guid] = (V.min(0), V.max(0))
        except Exception:
            cache[guid] = None
        return cache[guid]

    rows = []
    for n in doc['nodes']:
        bb = box(n.get('mesh'))
        if bb is None:
            continue
        M = np.array(n.get('matrix') or np.eye(4).tolist(), float)
        lo, hi = bb
        cs = np.array([[x, y, z, 1.0] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
        w = (M @ cs.T).T[:, :3]
        rows.append({'label': n.get('label') or '?', 'guid': n.get('mesh'), 'min': w.min(0), 'max': w.max(0),
                     'ctr': w.mean(0)})

    deck = next((r for r in rows if (r['label'] or '').strip() == '1080 Base Unit'), None)
    deck_top = float(deck['max'][2]) if deck else 0.0
    SV, SI = read_bin(SHELL)

    embed, float_, outside = [], [], []
    for r in rows:
        lab = r['label'] or ''
        if SKIP.search(lab) or ARM.search(lab):
            continue
        zmin = r['min'][2]
        if zmin < deck_top - 1.0:
            embed.append(r)
        elif 1.0 <= (zmin - deck_top) <= 80.0 and LABWARE.search(lab):
            float_.append(r)
        pts = np.array([r['min'], r['max'], r['ctr']])
        ins = inside_mesh(pts, SV, SI)
        if not ins.any():
            outside.append(r)

    L = ['# 场景审计 v2（手臂过滤 / 逐三角面越界）\n',
         '- 场景 `%s`（%d 节点），台面上表面 z=%.1f mm' % (a.scene, len(doc['nodes']), deck_top),
         '- 外壳：`web/shell/Myrius1080.bin`，%d 顶点 / %d 三角形，判据 = 射线奇偶（点是否在壳体内）\n' % (len(SV), len(SI)),
         '## B. 悬空（比台面高 1–80mm）—— %d 件\n' % len(float_),
         '| 节点 | guid | 原 z | 建议 z（贴台面） | 需要下移 |', '|---|---|---|---|---|']
    for r in float_:
        L.append('| %s | `%s` | %.2f | %.2f | %.2f mm |' % (
            (r['label'] or '')[:40], (r['guid'] or '')[:8], r['min'][2], deck_top, r['min'][2] - deck_top))
    L.append('\n## A. 嵌入台面（已排除 `arm_`）—— %d 件\n' % len(embed))
    L.append('| 节点 | guid | z 范围 |')
    L.append('|---|---|---|')
    L += ['| %s | `%s` | %.1f..%.1f |' % ((r['label'] or '')[:40], (r['guid'] or '')[:8], r['min'][2], r['max'][2]) for r in embed[:20]]
    L.append('\n## C. 点全在外壳体外（逐三角面）—— %d 件\n' % len(outside))
    L.append('| 节点 | guid | z 范围 |')
    L.append('|---|---|---|')
    L += ['| %s | `%s` | %.1f..%.1f |' % ((r['label'] or '')[:40], (r['guid'] or '')[:8], r['min'][2], r['max'][2]) for r in outside[:20]]

    txt = '\n'.join(L)
    if a.out:
        open(a.out, 'w', encoding='utf-8').write(txt)
        print('-> %s' % a.out)
    print('嵌入(非臂) %d / 悬空 %d / 体外 %d' % (len(embed), len(float_), len(outside)))
    for r in float_:
        print('  悬浮: %-30s z=%.2f 需下移 %.2f mm' % ((r['label'] or '')[:30], r['min'][2], r['min'][2] - deck_top))
    return 0


if __name__ == '__main__':
    sys.exit(main())
