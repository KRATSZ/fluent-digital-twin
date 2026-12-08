# -*- coding: utf-8 -*-
"""ADVERSARIAL REVIEW probe #6 — Worktable panel (software) vs out/deck_top2.png.

The panel crop has no scale bar and is an oblique 3D view, so absolute agreement is not
decidable from it.  What IS decidable:
  * feature sequence along X and the number of slot columns per zone
  * which coloured containers the software shows vs which we colour
  * the world-X position of every node we render (exact, from the scene + camera)
Outputs out/review_panel_compare.png (ref crop above, our top view below, same width).

usage: python probe/review_render_panel.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile

import numpy as np
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, 'out')
REF = os.path.join(OUT, '_ref_wt_panel.png')
TMP = os.path.join(tempfile.gettempdir(), 'review_render')
os.makedirs(TMP, exist_ok=True)
sys.path.insert(0, os.path.join(HERE, 'tools'))
import render as R  # noqa: E402


def load(p):
    return np.asarray(Image.open(p).convert('RGB'), dtype=np.int16)


def sat(a):
    mx = a.max(axis=2)
    mn = a.min(axis=2)
    return mx - mn


def bands(mask1d, minlen=4):
    """contiguous True runs -> [(start, end)]"""
    out = []
    i = 0
    n = len(mask1d)
    while i < n:
        if mask1d[i]:
            j = i
            while j < n and mask1d[j]:
                j += 1
            if j - i >= minlen:
                out.append((i, j - 1))
            i = j
        else:
            i += 1
    return out


def colour_of(a, x0, x1, y0, y1):
    reg = a[y0:y1, x0:x1]
    return tuple(int(v) for v in reg.reshape(-1, 3).mean(axis=0))


def main():
    ref = load(REF)
    top = load(os.path.join(OUT, 'deck_top2.png'))
    print('=' * 78)
    print('P1  software Worktable panel (%s) %dx%d' % (os.path.basename(REF), ref.shape[1], ref.shape[0]))
    print('=' * 78)
    H, W = ref.shape[:2]
    s = sat(ref)
    colored = s > 60
    print('  coloured (saturation>60) column bands: %s' % bands(colored.any(axis=0), 8))
    for x0, x1 in bands(colored.any(axis=0), 8):
        col = colored[:, x0:x1 + 1]
        ys = np.nonzero(col.any(axis=1))[0]
        for (y0, y1) in bands(col.any(axis=1), 6):
            print('    x[%4d..%4d] y[%4d..%4d] mean rgb=%s'
                  % (x0, x1, y0, y1, colour_of(ref, x0, x1 + 1, y0, y1 + 1)))
    # deck extent: dark interior
    grey = ref.mean(axis=2)
    dark = grey < 120
    rows = np.nonzero(dark.sum(axis=1) > W * 0.3)[0]
    cols = np.nonzero(dark.sum(axis=0) > H * 0.2)[0]
    print('  dark interior: rows %s  cols %s' % ((rows.min(), rows.max()) if len(rows) else None,
                                                 (cols.min(), cols.max()) if len(cols) else None))
    # vertical structure: for each column, count of "slot" rectangles (light outlines on dark)
    light = (grey > 150) & (grey < 230)
    prof = light.sum(axis=0)
    print('  light-outline column profile (per 40-px bucket):')
    for i in range(0, W, 40):
        v = prof[i:i + 40].mean()
        print('    x %4d-%4d  %5.1f  %s' % (i, i + 39, v, '#' * int(v / 3)))

    print()
    print('=' * 78)
    print('P2  our top view out/deck_top2.png — coloured nodes and their world X')
    print('=' * 78)
    sc = json.load(open(os.path.join(OUT, 'scene_deck.json'), encoding='utf-8'))
    info = R.render(json.loads(json.dumps(sc)), os.path.join(TMP, 'panel_check.png'),
                    w=1600, h=800, ss=1, azimuth=270.0, elev=88.0)
    eye = np.array(info['eye'])
    tgt = np.array(info['target'])
    V = R.look_at(eye, tgt, (0, 0, 1))
    P = R.perspective(35.0, 1600 / 800.0, 1.0, 1e7)

    def world_to_px(pts):
        pts = np.atleast_2d(pts)
        Pc = (V[:3, :3] @ pts.T).T + V[:3, 3]
        zc = -Pc[:, 2]
        xn = (P[0, 0] * Pc[:, 0]) / zc
        yn = (P[1, 1] * Pc[:, 1]) / zc
        return np.stack([(xn * 0.5 + 0.5) * 1600, (0.5 - yn * 0.5) * 800], axis=1)

    print('  world->pixel  x=0mm -> col %.1f ; x=1979mm -> col %.1f (%.3f px/mm)'
          % (world_to_px([[0, 0, 0]])[0][0], world_to_px([[1979, 0, 0]])[0][0],
             (world_to_px([[1979, 0, 0]])[0][0] - world_to_px([[0, 0, 0]])[0][0]) / 1979.0))
    rows = []
    for n in sc['nodes']:
        spec = sc['meshes'][n['mesh']]
        Vm, Fm = R.load_mesh(spec)
        sN = float(n.get('scale', 1.0) or 1.0)
        M = np.asarray(n['matrix'], dtype=np.float64)
        Pw = (M[:3, :3] @ (Vm * sN).T).T + M[:3, 3]
        lo, hi = Pw.min(axis=0), Pw.max(axis=0)
        p0 = world_to_px([[lo[0], lo[1], hi[2]]])[0]
        p1 = world_to_px([[hi[0], hi[1], lo[2]]])[0]
        rows.append((lo[0], hi[0], n.get('label', ''), tuple(int(255 * c) for c in n['color']),
                     lo[1], hi[1], p0[0], p1[0]))
    rows.sort()
    print('  %-36s %-14s %-20s %-22s %s' % ('node', 'world x', 'world y', 'screen cols', 'colour'))
    for lo_x, hi_x, lab, col, lo_y, hi_y, c0, c1 in rows:
        if col != (153, 158, 168) and col != (158, 150, 163) and col != (168, 168, 173):
            print('  %-36s %6.0f..%-6.0f  %5.0f..%-7.0f  %5.0f..%-6.0f  %s'
                  % (lab[:36], lo_x, hi_x, lo_y, hi_y, c0, c1, col))
    print('  (only non-grey palette nodes listed; the full table is in the scene audit)')

    print()
    print('=' * 78)
    print('P3  side-by-side overlay -> out/review_panel_compare.png')
    print('=' * 78)
    ref_im = Image.open(REF).convert('RGB')
    top_im = Image.open(os.path.join(OUT, 'deck_top2.png')).convert('RGB')
    # our scene from the camera that comes closest to the software panel's (front, low elevation)
    front_png = os.path.join(TMP, 'panel_front_270_15.png')
    R.render(json.loads(json.dumps(sc)), front_png, w=1670, h=600, ss=2, azimuth=270.0, elev=15.0)
    front_im = Image.open(front_png).convert('RGB')
    w = 1600
    ref_s = ref_im.resize((w, int(ref_im.height * w / ref_im.width)), Image.LANCZOS)
    front_s = front_im.resize((w, int(front_im.height * w / front_im.width)), Image.LANCZOS)
    top_s = top_im.resize((w, int(top_im.height * w / top_im.width)), Image.LANCZOS)
    H1, H2, H3 = ref_s.height, front_s.height, top_s.height
    canvas = Image.new('RGB', (w, H1 + H2 + H3 + 16), (0, 0, 0))
    canvas.paste(ref_s, (0, 0))
    canvas.paste(front_s, (0, H1 + 8))
    canvas.paste(top_s, (0, H1 + H2 + 16))
    d = ImageDraw.Draw(canvas)
    for y0, lab in ((H1 + 8, 'ours: scene_deck az270 el15'), (H1 + H2 + 16, 'ours: scene_deck az270 el88 (delivered C)')):
        d.text((6, y0 + 4), lab, fill=(255, 120, 120))
        for mm in range(0, 2000, 250):
            px = world_to_px([[mm, 0, 0]])[0][0]
            d.line([(px, y0), (px, y0 + 12)], fill=(255, 80, 80), width=2)
            d.text((px + 3, y0 + 12), '%d' % mm, fill=(255, 120, 120))
    canvas.save(os.path.join(OUT, 'review_panel_compare.png'))
    print('  written %dx%d : top = software Worktable panel, middle = ours az270/el15, '
          'bottom = delivered top view; red ticks = world X in mm' % canvas.size)
    return 0


if __name__ == '__main__':
    sys.exit(main())
