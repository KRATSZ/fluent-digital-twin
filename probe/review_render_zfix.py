# -*- coding: utf-8 -*-
"""ADVERSARIAL REVIEW probe #5 — top_origin_z_fix necessity/misfire, and the
x3d arm parse completeness (Coordinate USE references).

Checks
  A1  base unit / deck / wall z intervals with and without the -137 shift
  A2  how many parts would interpenetrate the base-unit volume without the shift
  A3  render on/off -> out/review_zfix_on.png / out/review_zfix_off.png (+ diff)
  A4  which library components the name/kind predicate would wrongly shift
  A5  MCA96.x3d: Shape count, faces rendered vs dropped by x3d_quick (Coordinate USE)

usage: python probe/review_render_zfix.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import xml.etree.ElementTree as ET

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, 'out')
TMP = os.path.join(tempfile.gettempdir(), 'review_render')
os.makedirs(TMP, exist_ok=True)
sys.path.insert(0, os.path.join(HERE, 'tools'))
import render as R           # noqa: E402
import scene_from_tree as S  # noqa: E402
import x3d_quick as X        # noqa: E402


def node_bbox(scene, n):
    spec = scene['meshes'][n['mesh']]
    V, F = R.load_mesh(spec)
    s = float(n.get('scale', 1.0) or 1.0)
    M = np.asarray(n.get('matrix', np.eye(4).tolist()), dtype=np.float64)
    P = (M[:3, :3] @ (V * s).T).T + M[:3, 3]
    return P.min(axis=0), P.max(axis=0)


def aabb_overlap(a0, a1, b0, b1, tol=0.01):
    return np.all(np.minimum(a1, b1) - np.maximum(a0, b0) > tol)


def main():
    sc = json.load(open(os.path.join(OUT, 'scene_deck.json'), encoding='utf-8'))
    base = [n for n in sc['nodes'] if n.get('label') == '1080 Base Unit'][0]
    b0, b1 = node_bbox(sc, base)
    print('=' * 78)
    print('A1  1080 Base Unit mesh, as rendered (with top_origin_z_fix)')
    print('=' * 78)
    print('  node matrix translation z = %.1f ; scale = %s' % (base['matrix'][2][3], base['scale']))
    print('  world bbox x[%.1f %.1f] y[%.1f %.1f] z[%.1f %.1f]  (declared Dimension %s)'
          % (b0[0], b1[0], b0[1], b1[1], b0[2], b1[2], [1979.0, 606.5, 137.0]))
    print('  without the shift the same mesh would sit at z[%.1f %.1f]' % (b0[2] + 137, b1[2] + 137))

    print()
    print('=' * 78)
    print('A2  parts whose volume would intersect the base-unit frame without the shift')
    print('=' * 78)
    rows = []
    for n in sc['nodes']:
        if n is base:
            continue
        lo, hi = node_bbox(sc, n)
        rows.append((n.get('label', ''), lo, hi))
    for tag, dz in (('shifted   (deck plate top at z=0)', 0.0), ('unshifted (deck plate occupies z 0..137)', 137.0)):
        c0, c1 = b0 + np.array([0, 0, dz]), b1 + np.array([0, 0, dz])
        hit = [(lab, lo, hi) for lab, lo, hi in rows if aabb_overlap(c0, c1, lo, hi)]
        print('  %-40s base-unit volume z[%.0f %.0f] -> overlapping parts: %d'
              % (tag, c0[2], c1[2], len(hit)))
        for lab, lo, hi in hit[:8]:
            print('      %-40s z[%7.1f %7.1f]' % (lab[:40], lo[2], hi[2]))
    print()
    print('  z intervals that matter:')
    for want in ('1080 Base Unit', '61mm Nest[007]', 'QC_6 Landscape 61mm Nest_2',
                 'FrameSideWallLeft[001]', 'FrameSideWallRight[001]', '20 Grid Back Extension[001]'):
        for lab, lo, hi in rows + [(base.get('label'), b0, b1)]:
            if lab == want:
                print('      %-34s z[%8.1f %8.1f]' % (lab, lo[2], hi[2]))
                break

    print()
    print('=' * 78)
    print('A3  render with / without the shift (same camera, auto-fit)')
    print('=' * 78)
    sc_off = json.loads(json.dumps(sc))
    for n in sc_off['nodes']:
        if n.get('label') == '1080 Base Unit':
            n['matrix'][2][3] += 137.0
    pa = os.path.join(OUT, 'review_zfix_on.png')
    pb = os.path.join(OUT, 'review_zfix_off.png')
    R.render(json.loads(json.dumps(sc)), pa, w=1200, h=700, ss=2, azimuth=320.0, elev=28.0)
    R.render(sc_off, pb, w=1200, h=700, ss=2, azimuth=320.0, elev=28.0)
    A = np.asarray(Image.open(pa).convert('RGB'), dtype=np.int16)
    B = np.asarray(Image.open(pb).convert('RGB'), dtype=np.int16)
    d = np.abs(A - B).max(axis=2)
    print('  out/review_zfix_on.png vs out/review_zfix_off.png : changed pixels=%d (%.1f%%), max|d|=%d'
          % ((d > 2).sum(), 100.0 * (d > 2).mean(), d.max()))

    print()
    print('=' * 78)
    print('A4  the predicate is a name test — which LIBRARY components it matches')
    print('=' * 78)
    ci = json.load(open(os.path.join(OUT, 'component_index.json'), encoding='utf-8'))
    print('  %-30s %-24s %-12s %s' % ('component name', 'Dimension X/Y/Z', 'matches?', 'shift it would get'))
    for v in sorted(ci.values(), key=lambda v: v.get('name') or ''):
        nm = (v.get('name') or '')
        dim = v.get('dim')
        if not dim or None in dim:
            continue
        pred = ('base unit' in nm.lower()) and dim[2] >= 100
        if pred or 'Wall' in nm and '1080' in nm:
            print('  %-30s %-24s %-12s %s' % (nm[:30], dim, 'YES' if pred else 'no',
                                              ('%.1f mm down' % dim[2]) if pred else '-'))

    print()
    print('=' * 78)
    print('A5  MCA96.x3d — what x3d_quick.parse() actually keeps')
    print('=' * 78)
    src = r'C:\Program Files (x86)\Common Files\Tecan\Core\Recent\Data\meta\Mca96\Mca96.x3d'
    if not os.path.exists(src):
        print('  source missing:', src)
        return 0
    root = ET.parse(src).getroot()

    def loc(t):
        return t.split('}')[-1]

    shapes = [e for e in root.iter() if loc(e.tag) == 'Shape']
    kept = X.parse(src)
    kept_tris = sum(len(p[4]) for p in kept)

    def tri_of(g):
        ci_txt = (g.get('coordIndex') if loc(g.tag) == 'IndexedFaceSet' else g.get('index')) or ''
        idx = [int(x) for x in ci_txt.replace(',', ' ').split()]
        poly = fan = 0
        for k in idx:
            if k == -1:
                fan += max(0, poly - 2)
                poly = 0
            else:
                poly += 1
        return fan + max(0, poly - 2)

    dropped = []
    for i, sh in enumerate(shapes, 1):
        for g in sh.iter():
            if loc(g.tag) in ('IndexedFaceSet', 'IndexedTriangleSet'):
                use = [s for s in g.iter() if loc(s.tag) == 'Coordinate' and s.get('USE')]
                has_pts = [s for s in g.iter() if loc(s.tag) == 'Coordinate' and s.get('point')]
                if use and not has_pts:
                    dropped.append((i, g.get('DEF') or g.get('USE') or '', tri_of(g), use[0].get('USE')))
    print('  XML Shape elements           : %d   (doc 05_roadmap §2.2 says "98 个 Shape")' % len(shapes))
    print('  shapes kept by x3d_quick     : %d   triangles=%d' % (len(kept), kept_tris))
    print('  shapes dropped (Coordinate USE, no inline point): %d   triangles=%d'
          % (len(dropped), sum(d[2] for d in dropped)))
    for i, name, tris, use in dropped:
        print('      Shape #%-2d DEF=%-24s triangles=%-7d Coordinate USE="%s"' % (i, name[:24], tris, use))
    tot = kept_tris + sum(d[2] for d in dropped)
    print('  => %.1f%% of the arm triangles are absent from out/arm_only.png / out/deck_arm2.png'
          % (100.0 * sum(d[2] for d in dropped) / max(tot, 1)))
    print('  => model bbox from the kept shapes only (doc 06 §三 claims y 0.006..0.747, z 0.342..0.764):')
    lo = np.array([1e30] * 3)
    hi = -lo
    for (npth, gn, M, V, F, col) in kept:
        W = (M[:3, :3] @ V.T).T + M[:3, 3]
        lo = np.minimum(lo, W.min(axis=0))
        hi = np.maximum(hi, W.max(axis=0))
    print('     measured model bbox (m): x[%.4f %.4f] y[%.4f %.4f] z[%.4f %.4f]  => %.1f x %.1f x %.1f mm'
          % (lo[0], hi[0], lo[1], hi[1], lo[2], hi[2], (hi[0] - lo[0]) * 1000,
             (hi[1] - lo[1]) * 1000, (hi[2] - lo[2]) * 1000))
    return 0


if __name__ == '__main__':
    sys.exit(main())
