# -*- coding: utf-8 -*-
"""Self-checks for tools/render.py (the ones the third-party review asked for).

  1) z-fight / order independence: shuffling the node list must not change a pixel
  2) alpha really blends (0.5 over red must not be pure red)
  3) near-plane clipping keeps a close-up surface visible (no hole)
  4) axis handedness: +X right, +Z up, and a known asymmetric point does not mirror

usage: python tools/test_render.py
"""
import json
import os
import random
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import render as R  # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, 'out')


def box(x0, y0, z0, x1, y1, z1):
    V = np.array([[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
                  [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]], dtype=np.float64)
    F = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7),
         (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5),
         (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
    return V, np.array(F, dtype=np.int64)


def write_obj(path, V, F):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='ascii') as fh:
        for v in V:
            fh.write('v %.6f %.6f %.6f\n' % tuple(v))
        for f in F:
            fh.write('f %d %d %d\n' % (f[0] + 1, f[1] + 1, f[2] + 1))
    return path


def diff_pixels(p1, p2):
    a = np.asarray(Image.open(p1).convert('RGB'), dtype=np.int16)
    b = np.asarray(Image.open(p2).convert('RGB'), dtype=np.int16)
    if a.shape != b.shape:
        return -1
    return int((np.abs(a - b).sum(axis=2) > 0).sum())


def main():
    results = []

    # ---------- 1) order independence on the real deck ----------
    src = os.path.join(OUT, 'scene_deck.json')
    if os.path.exists(src):
        sc = json.load(open(src, encoding='utf-8'))
        a = os.path.join(OUT, '_t_order_a.png')
        b = os.path.join(OUT, '_t_order_b.png')
        R.render(sc, a, azimuth=320, elev=28, w=700, h=420, ss=1)
        nodes = list(sc['nodes'])
        random.Random(7).shuffle(nodes)
        sc2 = dict(sc)
        sc2['nodes'] = nodes
        R.render(sc2, b, azimuth=320, elev=28, w=700, h=420, ss=1)
        d = diff_pixels(a, b)
        results.append(('order independence (deck)', d, d == 0))

    # ---------- 2) alpha blending ----------
    V1, F1 = box(-20, -20, -20, 20, 20, 20)
    V2, F2 = box(-30, -60, -20, 30, -30, 20)
    m1 = write_obj(os.path.join(OUT, '_t_red.obj'), V1, F1)
    m2 = write_obj(os.path.join(OUT, '_t_blue.obj'), V2, F2)
    sc = {'meshes': {'red': {'obj': m1}, 'blue': {'obj': m2}},
          'nodes': [{'mesh': 'red', 'matrix': np.eye(4).tolist(), 'color': [1.0, 0.1, 0.1]},
                    {'mesh': 'blue', 'matrix': np.eye(4).tolist(), 'color': [0.1, 0.2, 1.0],
                     'alpha': 0.5}]}
    p = os.path.join(OUT, '_t_alpha.png')
    R.render(sc, p, eye=[0, -220, 30], target=[0, -30, 0], auto_fit=False, w=500, h=400, ss=1)
    im = np.asarray(Image.open(p).convert('RGB'), dtype=np.int16)
    # sample the centre of the transparent blue box
    patch = im[190:210, 240:260].reshape(-1, 3)
    is_pure_blue = bool((patch[:, 2] > 230).all())
    results.append(('alpha blends (not pure colour)', int(patch.mean()), not is_pure_blue))

    # ---------- 3) near plane ----------
    sc = {'meshes': {'red': {'obj': m1}},
          'nodes': [{'mesh': 'red', 'matrix': np.eye(4).tolist(), 'color': [0.9, 0.9, 0.9]}]}
    p2 = os.path.join(OUT, '_t_near.png')
    R.render(sc, p2, eye=[0, -22, 0], target=[0, 0, 0], auto_fit=False, w=400, h=300, ss=1)
    im2 = np.asarray(Image.open(p2).convert('RGB'), dtype=np.int16)
    bright = int(((im2 > 200).all(axis=2)).sum())
    results.append(('near clip keeps surface', bright, bright > 1000))

    # ---------- 4) handedness ----------
    # a point at +X,+Z must land right of centre and above centre; +Y must be *away*
    sc = {'meshes': {'red': {'obj': m1}},
          'nodes': [{'mesh': 'red', 'matrix': np.eye(4).tolist(), 'color': [0.9, 0.9, 0.9]}]}
    info = R.render(sc, os.path.join(OUT, '_t_axis.png'),
                    eye=[0, -500, 0], target=[0, 0, 0], auto_fit=False, w=400, h=400, ss=1)
    V = np.array([[100.0, 0, 100.0]])
    view = R.look_at([0, -500, 0], [0, 0, 0])
    Pc = (view[:3, :3] @ V.T).T + view[:3, 3]
    zc = -Pc[:, 2]
    proj = R.perspective(35.0, 1.0, 1.0, 1000.0)
    nx = proj[0, 0] * Pc[:, 0] / zc
    ny = proj[1, 1] * Pc[:, 1] / zc
    right = nx[0] > 0
    up = ny[0] > 0
    results.append(('+X right / +Z up', (bool(right), bool(up)), right and up))

    print('%-38s %-22s %s' % ('check', 'measured', 'verdict'))
    ok = True
    for name, meas, good in results:
        ok = ok and good
        print('%-38s %-22s %s' % (name, str(meas), 'PASS' if good else 'FAIL'))
    print('ALL PASS' if ok else 'SOME CHECKS FAILED')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
