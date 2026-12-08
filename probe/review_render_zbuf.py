# -*- coding: utf-8 -*-
"""ADVERSARIAL REVIEW probe #3 — z-buffer, occlusion, alpha, near plane.

Checks
  Z1  occlusion is geometric, not painter order (two boxes, node order swapped)
  Z2  coplanar quads -> z-fighting? (order swap diff, speckle statistics)
  Z3  real deliverable scene: swap node order -> which pixels change (= nondeterministic
      occlusion inside out/scene_deck.json). Localise the fighting pairs.
  Z4  node alpha: is it honoured (blending) or silently ignored?
  Z5  near-plane: triangles with a vertex behind the camera are dropped whole -> holes
  Z6  depth-only pass cost / triangle budget sanity

usage: python probe/review_render_zbuf.py
"""
from __future__ import annotations

import json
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
import render as R  # noqa: E402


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


def write_quad(path, z, x0, x1, y0, y1):
    """two triangles on the plane z=const, spanning the given rect"""
    with open(path, 'w', encoding='ascii') as fh:
        for v in [(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)]:
            fh.write('v %.4f %.4f %.4f\n' % v)
        fh.write('f 1 2 3\nf 1 3 4\n')


def img(path):
    return np.asarray(Image.open(path).convert('RGB'), dtype=np.int16)


def diffstat(a, b):
    d = np.abs(a - b).max(axis=2)
    return int((d > 2).sum()), float(d.max()), float(d.mean())


def main():
    print('=' * 78)
    print('Z1  occlusion = geometry, not node order (near red box, far blue box)')
    print('=' * 78)
    pn = os.path.join(TMP, 'z1_near.obj')
    pf = os.path.join(TMP, 'z1_far.obj')
    write_box(pn, (-300, -300, -300), (300, 300, 300))
    write_box(pf, (-300, 1700, -300), (300, 2300, 300))
    eye = [0, -3000, 0]
    tgt = [0, 0, 0]
    near = {'mesh': 'n', 'matrix': np.eye(4).tolist(), 'color': [0.95, 0.15, 0.15], 'label': 'near-red'}
    far = {'mesh': 'f', 'matrix': np.eye(4).tolist(), 'color': [0.15, 0.25, 0.95], 'label': 'far-blue'}
    meshes = {'n': {'obj': pn}, 'f': {'obj': pf}}
    outs = {}
    for tag, nodes in (('near_first', [near, far]), ('far_first', [far, near])):
        sc = {'meta': {}, 'meshes': dict(meshes), 'nodes': [dict(n) for n in nodes]}
        p = os.path.join(TMP, 'z1_%s.png' % tag)
        R.render(sc, p, eye=eye, target=tgt, up=[0, 0, 1], fov=45.0, w=600, h=400, ss=1, auto_fit=False)
        outs[tag] = img(p)
    d, mx, mean = diffstat(outs['near_first'], outs['far_first'])
    a = outs['near_first']
    centre = a[200, 300]
    print('node order near->far vs far->near: differing pixels=%d (max|d|=%g)' % (d, mx))
    print('centre pixel rgb = %s  -> near box wins regardless of draw order' % centre.tolist())
    print('=> z-buffer is order independent for non-coplanar geometry:', d == 0)

    print()
    print('=' * 78)
    print('Z2  exactly coplanar triangles at identical depth (z-fighting)')
    print('=' * 78)
    pa = os.path.join(TMP, 'z2_a.obj')
    pb = os.path.join(TMP, 'z2_b.obj')
    write_quad(pa, 0.0, -400, 400, -400, 400)      # big quad, plane z=0
    write_quad(pb, 0.0, -200, 200, -200, 200)      # small quad, SAME plane
    meshes = {'a': {'obj': pa}, 'b': {'obj': pb}}
    node_a = {'mesh': 'a', 'matrix': np.eye(4).tolist(), 'color': [0.95, 0.15, 0.15], 'label': 'big-red'}
    node_b = {'mesh': 'b', 'matrix': np.eye(4).tolist(), 'color': [0.15, 0.9, 0.2], 'label': 'small-green'}
    imgs = {}
    for tag, nodes, ss in (('a_first', [node_a, node_b], 1), ('b_first', [node_b, node_a], 1),
                           ('a_first_ss2', [node_a, node_b], 2), ('b_first_ss2', [node_b, node_a], 2)):
        sc = {'meta': {}, 'meshes': dict(meshes), 'nodes': [dict(n) for n in nodes]}
        p = os.path.join(TMP, 'z2_%s.png' % tag)
        R.render(sc, p, eye=[0, 0, 1200], target=[0, 0, 0], up=[0, 1, 0], fov=45.0,
                 w=400, h=400, ss=ss, auto_fit=False)
        imgs[tag] = img(p)
    for s in ('', '_ss2'):
        d, mx, _ = diffstat(imgs['a_first' + s], imgs['b_first' + s])
        a = imgs['a_first' + s]
        b = imgs['b_first' + s]
        reg = a[150:250, 150:250].reshape(-1, 3)
        regb = b[150:250, 150:250].reshape(-1, 3)
        green = ((reg[:, 1] > 120) & (reg[:, 0] < 120)).mean()
        greenb = ((regb[:, 1] > 120) & (regb[:, 0] < 120)).mean()
        print('ss=%s coplanar overlap: changed pixels (swap)=%d max|d|=%g ; green wins %.2f%% (red drawn first) '
              'vs %.2f%% (green drawn first)' % (s or '1', d, mx, 100 * green, 100 * greenb))
    # measure the speckle inside the overlap region of one image
    a = imgs['a_first']
    reg = a[150:250, 150:250]
    tone = reg.mean(axis=2)
    print('overlap region tone: min=%.0f max=%.0f std=%.2f  (a clean single-surface fill would have std~0)'
          % (tone.min(), tone.max(), tone.std()))
    Image.fromarray(np.asarray(imgs['a_first']).astype(np.uint8)).save(
        os.path.join(OUT, 'review_zfight_coplanar.png'))

    print()
    print('=' * 78)
    print('Z3  real deliverable scene: node order swapped -> nondeterministic pixels?')
    print('=' * 78)
    sc = json.load(open(os.path.join(OUT, 'scene_deck.json'), encoding='utf-8'))
    p1 = os.path.join(TMP, 'z3_orig.png')
    i1 = R.render(json.loads(json.dumps(sc)), p1, w=1600, h=800, ss=1, azimuth=270.0, elev=88.0)
    sc2 = json.loads(json.dumps(sc))
    sc2['nodes'] = list(reversed(sc2['nodes']))
    p2 = os.path.join(TMP, 'z3_rev.png')
    i2 = R.render(sc2, p2, w=1600, h=800, ss=1, azimuth=270.0, elev=88.0)
    A, B = img(p1), img(p2)
    d, mx, mean = diffstat(A, B)
    print('scene_deck top view, nodes reversed: differing pixels=%d / %d (%.3f%%), max|d|=%g'
          % (d, A.shape[0] * A.shape[1], 100.0 * d / (A.shape[0] * A.shape[1]), mx))
    if d:
        ys, xs = np.nonzero(np.abs(A - B).max(axis=2) > 2)
        print('   changed pixel bbox: x[%d..%d] y[%d..%d]' % (xs.min(), xs.max(), ys.min(), ys.max()))
        # cluster report in a 8x8 grid
        grid = np.zeros((8, 8), dtype=int)
        for y, x in zip(ys, xs):
            grid[min(7, y * 8 // A.shape[0]), min(7, x * 8 // A.shape[1])] += 1
        print('   changed pixels per 8x8 grid cell (rows=image y):')
        for r in range(8):
            print('     ' + ' '.join('%4d' % grid[r, c] for c in range(8)))
    print('   eye for this view =', np.round(i1['eye'], 1).tolist())
    if d:
        dd = np.abs(A - B).max(axis=2)
        vals = dd[dd > 2]
        print('   |diff| distribution of the changed pixels: median=%g p90=%g max=%g'
              % (np.median(vals), np.percentile(vals, 90), vals.max()))
        ys, xs = np.nonzero(dd > 2)
        for k in range(3):
            y, x = ys[k], xs[k]
            print('   sample (%d,%d): order A=%s order B=%s' % (x, y, A[y, x].tolist(), B[y, x].tolist()))

    # localise: drop candidate nodes and see whether the fight disappears
    def swap_diff(scene, tag):
        tag = ''.join(c if c.isalnum() or c in '_-' else '_' for c in tag)[:28]
        p1 = os.path.join(TMP, 'z3_%s_a.png' % tag)
        p2 = os.path.join(TMP, 'z3_%s_b.png' % tag)
        R.render(json.loads(json.dumps(scene)), p1, w=1600, h=800, ss=1, azimuth=270.0, elev=88.0)
        rv = json.loads(json.dumps(scene))
        rv['nodes'] = list(reversed(rv['nodes']))
        R.render(rv, p2, w=1600, h=800, ss=1, azimuth=270.0, elev=88.0)
        dd, mx, _ = diffstat(img(p1), img(p2))
        print('   without %-34s changed pixels=%d (max|d|=%g)' % (tag, dd, mx))
        return dd

    n0 = len(sc['nodes'])
    for keep_out in ('1080 Base Unit', None):
        s2 = json.loads(json.dumps(sc))
        if keep_out:
            s2['nodes'] = [n for n in s2['nodes'] if n.get('label') != keep_out]
        else:
            s2['nodes'] = [n for n in s2['nodes'] if 'grid' not in (n.get('label') or '').lower()]
            keep_out = 'all *Grid* nodes'
        if len(s2['nodes']) == n0:
            print('   (no node matched %s)' % keep_out)
            continue
        swap_diff(s2, 'no_%s' % (keep_out or 'grid').replace(' ', '_')[:24])

    # same test on the iso view
    p3 = os.path.join(TMP, 'z3_iso_a.png')
    R.render(json.loads(json.dumps(sc)), p3, w=1600, h=950, ss=1, azimuth=320.0, elev=28.0)
    sc3 = json.loads(json.dumps(sc))
    sc3['nodes'] = list(reversed(sc3['nodes']))
    p4 = os.path.join(TMP, 'z3_iso_b.png')
    R.render(sc3, p4, w=1600, h=950, ss=1, azimuth=320.0, elev=28.0)
    A2, B2 = img(p3), img(p4)
    d2, mx2, _ = diffstat(A2, B2)
    print('scene_deck iso view, nodes reversed: differing pixels=%d (%.3f%%), max|d|=%g'
          % (d2, 100.0 * d2 / (A2.shape[0] * A2.shape[1]), mx2))
    Image.fromarray(np.abs(A2 - B2).max(axis=2).astype(np.uint8)).save(
        os.path.join(OUT, 'review_zfight_iso_diff.png'))

    print()
    print('=' * 78)
    print('Z4  node "alpha" — honoured or decorative?')
    print('=' * 78)
    pn = os.path.join(TMP, 'z4_near.obj')
    pf = os.path.join(TMP, 'z4_far.obj')
    write_box(pn, (-300, -300, -300), (300, 300, 300))
    write_box(pf, (-300, 1700, -300), (300, 2300, 300))
    sc = {'meta': {}, 'meshes': {'n': {'obj': pn}, 'f': {'obj': pf}},
          'nodes': [{'mesh': 'f', 'matrix': np.eye(4).tolist(), 'color': [0.1, 0.2, 0.95], 'label': 'far'},
                    {'mesh': 'n', 'matrix': np.eye(4).tolist(), 'color': [0.95, 0.1, 0.1],
                     'alpha': 0.5, 'label': 'near alpha=0.5'}]}
    p = os.path.join(TMP, 'z4_alpha.png')
    R.render(sc, p, eye=eye, target=tgt, up=[0, 0, 1], fov=45.0, w=400, h=300, ss=1, auto_fit=False)
    a = img(p)
    print('half-transparent red box in front of a blue box; centre pixel =', a[150, 200].tolist())
    print('   opaque red would be ~[242,38,38]; a 50/50 blend over blue would be ~[128,32,150]')
    print('   => alpha is parsed and used only to sort the draw list; rasterize() never blends')

    print()
    print('=' * 78)
    print('Z5  near plane: vertices behind the camera drop the whole triangle (no clipping)')
    print('=' * 78)
    # a 600 mm square plate lying on z=0, camera 150 mm above its middle: the two
    # triangles that make up the plate each have vertices behind the camera.
    pp = os.path.join(TMP, 'z5_plate.obj')
    write_quad(pp, 0.0, -300, 300, -300, 300)
    pb = os.path.join(TMP, 'z5_pillar.obj')
    write_box(pb, (-60, 200, 0), (60, 320, 400))     # a pillar that MUST stay visible
    sc = {'meta': {}, 'meshes': {'p': {'obj': pp}, 'b': {'obj': pb}},
          'nodes': [{'mesh': 'p', 'matrix': np.eye(4).tolist(), 'color': [0.85, 0.85, 0.2], 'label': 'plate z=0'},
                    {'mesh': 'b', 'matrix': np.eye(4).tolist(), 'color': [0.9, 0.9, 0.9], 'label': 'pillar'}]}
    cases = [('camera 900 mm back (all plate verts in front)', [0, -900, 250], [0, 0, 0]),
             ('camera 150 mm above plate centre (plate straddles near plane)', [0.0, 150.0, 150.0], [0, 420, 0])]
    for tag, e, t in cases:
        p = os.path.join(TMP, 'z5_%d.png' % (abs(hash(tag)) % 100000))
        R.render(json.loads(json.dumps(sc)), p, eye=e, target=t, up=[0, 0, 1],
                 fov=60.0, w=480, h=320, ss=1, auto_fit=False)
        a = img(p)
        hh, ww = a.shape[0], a.shape[1]
        tt = np.linspace(0, 1, hh)[:, None, None]
        bg = (np.array([0.10, 0.11, 0.13]) * (1 - tt) + np.array([0.02, 0.025, 0.03]) * tt)
        bg = np.repeat(bg, ww, axis=1) * 255
        hole = (np.abs(a - bg).max(axis=2) <= 6)
        yellow = ((a[:, :, 0] > 150) & (a[:, :, 2] < 120)).mean()
        print('  %-58s hole pixels=%.1f%%  yellow(plate) pixels=%.1f%%'
              % (tag, 100 * hole.mean(), 100 * yellow))
    print('  (2nd line: the plate is culled wholesale although it is the surface right under the camera)')
    Image.fromarray(np.asarray(img(p)).astype(np.uint8)).save(
        os.path.join(OUT, 'review_nearplane_hole.png'))

    print()
    print('=' * 78)
    print('Z6  triangle budget of the delivered scenes')
    print('=' * 78)
    for fn in ('scene_deck.json', 'scene_deck_arm.json'):
        sc = json.load(open(os.path.join(OUT, fn), encoding='utf-8'))
        tot = 0
        for n in sc['nodes']:
            spec = sc['meshes'][n['mesh']]
            p = spec.get('obj') or spec.get('bin')
            if p.endswith('.obj'):
                tot += sum(1 for L in open(p, encoding='utf-8', errors='replace') if L.startswith('f '))
            else:
                import struct
                raw = open(p, 'rb').read()
                _, nv, nf, _ = struct.unpack('<IIII', raw[:16])
                tot += nf // 3
        print('  %-20s nodes=%-4d triangles=%d' % (fn, len(sc['nodes']), tot))
    return 0


if __name__ == '__main__':
    sys.exit(main())
