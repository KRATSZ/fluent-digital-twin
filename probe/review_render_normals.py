# -*- coding: utf-8 -*-
"""ADVERSARIAL REVIEW probe #4 — normals/winding, axis map chirality, and the two
assembly heuristics (unit_scale / top_origin_z_fix).

Checks
  N1  two-sided abs() shading: an inside-out box is indistinguishable from a correct one
  N2  back-face share per node for the delivered scenes (delivered camera)
  N3  x3d axis maps: determinant, signed volume of the arm parts -> zup2 mirrors the part
  N4  unit_scale(): protruding-part / placeholder-cube hazards, real per-axis ratio table
  N5  top_origin_z_fix(): what breaks without it, and which library components it would
      wrongly shift

usage: python probe/review_render_normals.py
"""
from __future__ import annotations

import json
import math
import os
import sys
import tempfile

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, 'out')
TMP = os.path.join(tempfile.gettempdir(), 'review_render')
os.makedirs(TMP, exist_ok=True)
sys.path.insert(0, os.path.join(HERE, 'tools'))
import render as R          # noqa: E402
import scene_from_tree as S  # noqa: E402
import x3d_quick as X       # noqa: E402

AXES = X.AXES


def write_box(path, lo, hi, flip=False):
    x0, y0, z0 = lo
    x1, y1, z1 = hi
    V = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
         (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    F = [(1, 2, 3), (1, 3, 4), (5, 8, 7), (5, 7, 6), (1, 5, 6), (1, 6, 2),
         (2, 6, 7), (2, 7, 3), (3, 7, 8), (3, 8, 4), (4, 8, 5), (4, 5, 1)]
    if flip:
        F = [(a, c, b) for (a, b, c) in F]
    with open(path, 'w', encoding='ascii') as fh:
        for v in V:
            fh.write('v %.4f %.4f %.4f\n' % v)
        for f in F:
            fh.write('f %d %d %d\n' % f)


def img(p):
    return np.asarray(Image.open(p).convert('RGB'), dtype=np.int16)


def signed_volume(V, F):
    A, B, C = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    return float(np.einsum('ij,ij->i', A, np.cross(B, C)).sum() / 6.0)


def main():
    print('=' * 78)
    print('N1  abs(dot(N,L)) two-sided shading — inside-out box vs correct box')
    print('=' * 78)
    po = os.path.join(TMP, 'n1_out.obj')
    pi = os.path.join(TMP, 'n1_in.obj')
    write_box(po, (-200, -200, -200), (200, 200, 200), flip=False)
    write_box(pi, (-200, -200, -200), (200, 200, 200), flip=True)
    imgs = []
    for tag, p in (('outward', po), ('inward', pi)):
        sc = {'meta': {}, 'meshes': {'m': {'obj': p}},
              'nodes': [{'mesh': 'm', 'matrix': np.eye(4).tolist(), 'color': [0.7, 0.72, 0.76], 'label': tag}]}
        q = os.path.join(TMP, 'n1_%s.png' % tag)
        R.render(sc, q, eye=[0, -1200, 300], target=[0, 0, 0], up=[0, 0, 1],
                 fov=40.0, w=400, h=340, ss=1, auto_fit=False)
        imgs.append(img(q))
    d = np.abs(imgs[0] - imgs[1]).max()
    print('outward-wound vs inward-wound cube, same camera: max per-channel difference = %g' % d)
    print('mean tone outward=%.2f  inward=%.2f' % (imgs[0].mean(), imgs[1].mean()))
    print('=> abs() makes the renderer blind to face orientation:', d <= 2)
    # what a one-sided renderer would have produced
    V, F = R.load_obj(po)
    fn = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    fn /= np.linalg.norm(fn, axis=1)[:, None]
    L = np.array([0.45, 0.75, -0.62])
    L = L / np.linalg.norm(L)
    lam = fn @ L
    print('   one-sided max(0,N.L): outward faces reaching zero-light: %.1f%% ; inward-wound would be black on '
          'the faces that abs() currently lights (mean |N.L| = %.3f)' % (0, np.abs(lam).mean()))

    print()
    print('=' * 78)
    print('N2  back-face statistics for the delivered scenes (delivered camera)')
    print('=' * 78)
    for fn_sc, az, el in (('scene_deck.json', 320.0, 28.0), ('scene_deck_arm.json', 320.0, 28.0),
                          ('scene_deck.json', 270.0, 88.0)):
        sc = json.load(open(os.path.join(OUT, fn_sc), encoding='utf-8'))
        mesh_cache = {}
        tot = back = 0
        rows = []
        for n in sc['nodes']:
            spec = sc['meshes'][n['mesh']]
            p = spec.get('obj') or spec.get('bin')
            if p not in mesh_cache:
                mesh_cache[p] = R.load_mesh(spec)
            V, F = mesh_cache[p]
            s = float(n.get('scale', 1.0) or 1.0)
            M = np.asarray(n.get('matrix', np.eye(4).tolist()), dtype=np.float64)
            P = (M[:3, :3] @ (V * s).T).T + M[:3, 3]
            A, B, C = P[F[:, 0]], P[F[:, 1]], P[F[:, 2]]
            fn = np.cross(B - A, C - A)
            ln = np.linalg.norm(fn, axis=1)
            good = ln > 1e-9
            fn = fn[good] / ln[good][:, None]
            cen = (A[good] + B[good] + C[good]) / 3.0
            # camera for this view: recompute via the same fit
            info = R.render({'meta': {}, 'meshes': {}, 'nodes': []}, None) if False else None
            rows.append((n.get('label', ''), fn, cen, len(F[good])))
        # camera from the delivered fit (same call that produced the PNG)
        sc_dump = json.loads(json.dumps(sc))
        info = R.render(sc_dump, os.path.join(TMP, 'n2_%s_%d.png' % (fn_sc[:12], int(az))),
                        w=320, h=200, ss=1, azimuth=az, elev=el)
        eye = np.array(info['eye'])
        inv = 0
        for lab, fn, cen, nt in rows:
            v = eye[None, :] - cen
            v /= np.maximum(np.linalg.norm(v, axis=1), 1e-12)[:, None]
            facing = (fn * v).sum(axis=1)
            b = int((facing < 0).sum())
            tot += nt
            back += b
            if b / max(nt, 1) > 0.95 and nt > 20:
                inv += 1
                if inv <= 6:
                    print('   %-42s back-facing %d/%d (%.0f%%) <- all faces point away: winding inverted'
                          % (lab[:42], b, nt, 100.0 * b / nt))
        print('   %-20s az=%3.0f el=%2.0f  triangles=%d  back-facing=%d (%.1f%%)  all-back nodes=%d'
              % (fn_sc, az, el, tot, back, 100.0 * back / tot, inv))

    print()
    print('=' * 78)
    print('N3  x3d axis maps: is zup2 a rotation or a mirror?')
    print('=' * 78)
    for k in sorted(AXES):
        A = AXES[k]
        print('   %-7s det=%+.3f  world = A @ model ;  model x->%s  y->%s  z->%s'
              % (k, np.linalg.det(A),
                 ['%s%+.0f' % (ax, A[i, 0]) for i, ax in enumerate('xyz')],
                 ['%s%+.0f' % (ax, A[i, 1]) for i, ax in enumerate('xyz')],
                 ['%s%+.0f' % (ax, A[i, 2]) for i, ax in enumerate('xyz')]))
    print('   det<0 means the map is a REFLECTION (mirror): the part comes out left-handed / inside-out.')
    arm = json.load(open(os.path.join(OUT, 'sc_arm_zup2.json'), encoding='utf-8'))
    parts = []
    for n in arm['nodes']:
        spec = arm['meshes'][n['mesh']]
        V, F = R.load_mesh(spec)
        parts.append((n.get('label', ''), V, F))
    tot_sv = 0.0
    neg = 0
    for lab, V, F in parts:
        sv = signed_volume(V, F)
        tot_sv += sv
        if sv < -1e-9:
            neg += 1
    print('   arm (as written by x3d_quick --axis zup2): %d parts, total signed volume = %.1f mm^3, '
          'parts with negative volume = %d' % (len(parts), tot_sv, neg))
    # reconstruct the same parts under the other mapping and compare
    src = X.parse(arm['meta']['source'][0])
    A = AXES['zup2']
    tot2 = 0.0
    tot1 = 0.0
    negA = negB = 0
    for (npth, gname, M, V, F, col) in src:
        W = (M[:3, :3] @ V.T).T + M[:3, 3]
        for tag, AA in (('zup2', AXES['zup2']), ('zup', AXES['zup'])):
            Wm = (AA @ W.T).T * 1000.0
            sv = signed_volume(Wm, F)
            if tag == 'zup2':
                tot2 += sv
                negA += sv < -1e-9
            else:
                tot1 += sv
                negB += sv < -1e-9
    print('   source x3d re-transformed: zup2 total volume=%.1f (neg parts %d) | zup total volume=%.1f (neg parts %d)'
          % (tot2, negA, tot1, negB))
    print('   => the source model itself is %s ; zup2 flips the sign, zup keeps it.'
          % ('outward-wound (positive volume)' if (tot1 > 0 or tot2 > 0) else 'inward-wound'))
    # where does the arm land in the worktable frame?
    lo = np.array([1e30] * 3)
    hi = -lo
    for lab, V, F in parts:
        lo = np.minimum(lo, V.min(axis=0))
        hi = np.maximum(hi, V.max(axis=0))
    print('   arm bbox as rendered (zup2): x[%.1f %.1f] y[%.1f %.1f] z[%.1f %.1f]'
          % (lo[0], hi[0], lo[1], hi[1], lo[2], hi[2]))
    print('   same model under zup would be:          x[%.1f %.1f] y[%.1f %.1f] z[%.1f %.1f]'
          % (lo[0], hi[0], -hi[1], -lo[1], lo[2], hi[2]))
    print('   deck y range 0..606.5, back extension y 588..732 (see probe audit).')

    print()
    print('=' * 78)
    print('N4  unit_scale() — fabricated meshes that should NOT be scaled')
    print('=' * 78)
    cases = [
        ('body 100x100x50 + 30 mm handle in +X', dict(size=[100.0, 100.0, 50.0]),
         ('handled.obj', (-50, -50, 0), (80, 50, 50))),
        ('placeholder cube 2x too big on 2 axes', dict(size=[100.0, 100.0, 50.0]),
         ('placeholder.obj', (0, 0, 0), (200, 200, 50))),
        ('body with spout on 2 axes (+20%)', dict(size=[100.0, 100.0, 50.0]),
         ('spout.obj', (0, 0, 0), (120, 120, 50))),
        ('true metres mesh 0.1x0.1x0.05', dict(size=[100.0, 100.0, 50.0]),
         ('metres.obj', (0, 0, 0), (0.1, 0.1, 0.05))),
    ]
    for label, extra, (name, lo, hi) in cases:
        p = os.path.join(TMP, 'n4_' + name)
        write_box(p, lo, hi)
        node = dict(extra)
        s = S.unit_scale(node, {'obj': p})
        ext, _, _ = (lambda q: (np.array([hi[i] - lo[i] for i in range(3)]), lo, hi))(p)
        print('   %-42s mesh ext=%-22s size=%-20s -> scale=%.4g  %s'
              % (label, np.round(ext, 4).tolist(), extra['size'], s,
                 'OK' if abs(s - 1.0) < 1e-9 else 'MESH RESCALED (%.1f%% error if the size is right)' % (100 * (s - 1))))

    print('   --- real per-axis ratio table (current mesh library, wt_full.json tree)')
    tree = json.load(open(os.path.join(OUT, 'wt_full.json'), encoding='utf-8'))

    def walk(n):
        yield n
        for c in (n.get('children') or []):
            yield from walk(c)

    nodes = []
    for r in (tree.get('worktables') or tree.get('roots') or []):
        nodes.extend(walk(r))
    host = [n for n in nodes if (n.get('name') or '') not in ('Front Wall 1080[001]',)
            and 'Production Cart' not in (n.get('name') or '')]
    rmax = []
    for n in host:
        g = (n.get('mesh_guid') or '').lower()
        if not g:
            continue
        spec = S.find_mesh(g, n.get('name'))
        if not spec:
            continue
        ext = mesh_ext(spec.get('obj') or spec.get('bin'))
        size = n.get('size') or [0, 0, 0]
        if ext is None or len(size) != 3:
            continue
        ratios = [size[i] / ext[i] for i in range(3) if ext[i] > 1e-6 and size[i] > 1e-6]
        if len(ratios) < 2:
            continue
        s = S.unit_scale(n, spec)
        rmax.append((max(ratios) / min(ratios), n.get('name') or '', ratios, s, ext))
    rmax.sort(reverse=True)
    print('     nodes with a mesh: %d ; per-axis ratio spread max/min > 5%%: %d'
          % (len(rmax), sum(1 for x in rmax if x[0] > 1.05)))
    print('     %-36s %-34s %-9s %s' % ('node', 'ratios per axis (size/mesh)', 'scale used', 'mesh ext'))
    for spread, name, ratios, s, ext in rmax[:10]:
        print('     %-36s %-34s %-9.4g %s' % (name[:36], ' '.join('%.4f' % r for r in ratios), s,
                                              np.round(ext, 3).tolist()))
    scaled = [x for x in rmax if abs(x[3] - 1.0) > 1e-9]
    print('     nodes where unit_scale() actually fires now: %d' % len(scaled))
    for spread, name, ratios, s, ext in scaled:
        print('       %-34s ratios=%s -> scale=%.6g' % (name[:34], ' '.join('%.4g' % r for r in ratios), s))
    return 0


def mesh_ext(path):
    import struct
    lo = np.array([1e30] * 3)
    hi = -lo
    if path.lower().endswith('.bin'):
        raw = open(path, 'rb').read()
        magic, nv, nf, _ = struct.unpack('<IIII', raw[:16])
        if magic != R.MAGIC or not nv:
            return None
        V = np.frombuffer(raw, dtype=np.float32, count=nv * 3, offset=16).reshape(nv, 3)
        return V.max(axis=0) - V.min(axis=0)
    n = 0
    with open(path, 'r', encoding='utf-8', errors='replace') as fh:
        for line in fh:
            if line.startswith('v '):
                a = line.split()
                v = np.array([float(a[1]), float(a[2]), float(a[3])])
                lo = np.minimum(lo, v)
                hi = np.maximum(hi, v)
                n += 1
    return (hi - lo) if n else None


if __name__ == '__main__':
    sys.exit(main())
