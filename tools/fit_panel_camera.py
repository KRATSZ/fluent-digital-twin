# -*- coding: utf-8 -*-
"""Fit our camera to the FluentControl Worktable panel screenshot.

The panel (`out/_ref_wt_panel.png`, cropped from the archived full-window shot)
is a fixed low-angle perspective render of the same worktable we build from
.xwsp/.xcmp/.xsit/.xcon.  If we can reproduce it, "looks exactly like the
software" stops being an opinion.

Method: brute force (azimuth, elevation) of our renderer, binarise both images
(object vs background), resize to a common grid and score IoU.  Azimuth 90 and
270 differ by an X reflection, so the search also answers the "is the panel
mirrored relative to our world frame" question.

usage: python tools/fit_panel_camera.py [scene.json] [--out out/fit]
"""
import argparse
import itertools
import json
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import render as R  # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PANEL = os.path.join(HERE, 'out', '_ref_wt_panel.png')
GRID = (240, 72)


def panel_mask():
    """Object mask of the software panel (1 = object)."""
    im = Image.open(PANEL).convert('RGB')
    a = np.asarray(im).astype(float).mean(axis=2)
    # the panel's title bar / frame is at the top; the render area starts below
    a = a[40:, :]
    # drop the light footer strip if present
    rows = a.mean(axis=1)
    keep = rows < 200
    if keep.any():
        last = np.nonzero(keep)[0].max()
        a = a[:last + 1]
    med = np.median(a)
    m = (a > med + 8).astype(np.float32)
    return m


def render_mask(scene, az, el, w=830, h=150, fov=30.0, pad=1.02):
    tmp = os.path.join(HERE, 'out', '_fit_tmp.png')
    R.render(scene, tmp, azimuth=az, elev=el, fov=fov, w=w, h=h, ss=1, fit_pad=pad)
    a = np.asarray(Image.open(tmp).convert('RGB')).astype(float).mean(axis=2)
    # our background is a dark vertical gradient; objects are much brighter
    m = (a > 55).astype(np.float32)
    return m


def resize_mask(m, grid=GRID):
    im = Image.fromarray((m * 255).astype(np.uint8))
    im = im.resize(grid, Image.BILINEAR)
    return (np.asarray(im, dtype=np.float32) > 127).astype(np.float32)


def iou(a, b):
    inter = float((a * b).sum())
    union = float(((a + b) > 0).sum())
    return inter / union if union else 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('scene', nargs='?', default=os.path.join(HERE, 'out', 'scene_gv.json'))
    ap.add_argument('--out', default=os.path.join(HERE, 'out', 'fit'))
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)

    scene = json.load(open(a.scene, encoding='utf-8'))
    pm = resize_mask(panel_mask())
    print('panel object pixels: %d / %d' % (int(pm.sum()), pm.size))

    results = []
    for az, el, fov in itertools.product((60, 90, 120, 240, 270, 300), (2, 6, 10, 14), (26.0, 34.0)):
        try:
            rm = resize_mask(render_mask(scene, az, el, fov=fov))
        except Exception as ex:
            print('  !! az=%s el=%s: %s' % (az, el, ex))
            continue
        s = iou(pm, rm)
        results.append((s, az, el, fov))
        print('  az=%-4s el=%-3s fov=%-4s IoU=%.4f' % (az, el, fov, s))
    results.sort(reverse=True)
    print('\nbest 5:')
    for s, az, el, fov in results[:5]:
        print('  IoU=%.4f  az=%s el=%s fov=%s' % (s, az, el, fov))
    best = results[0]
    json.dump([dict(iou=s, az=az, el=el, fov=fov) for s, az, el, fov in results],
              open(os.path.join(a.out, 'fit_scores.json'), 'w', encoding='utf-8'), indent=1)

    # side-by-side of the winner
    s, az, el, fov = best
    R.render(scene, os.path.join(a.out, 'best_render.png'), azimuth=az, elev=el,
             fov=fov, w=830, h=150, ss=2)
    pim = Image.open(PANEL).convert('RGB')
    rim = Image.open(os.path.join(a.out, 'best_render.png')).convert('RGB')
    W = 830
    canvas = Image.new('RGB', (W, pim.height + rim.height + 8), (12, 13, 16))
    canvas.paste(pim, (0, 0))
    canvas.paste(rim.resize((W, rim.height * W // rim.width)), (0, pim.height + 8))
    canvas.save(os.path.join(a.out, 'panel_vs_render.png'))
    print('\naz=%s el=%s fov=%s -> %s' % (az, el, fov, os.path.join(a.out, 'panel_vs_render.png')))
    return 0


if __name__ == '__main__':
    sys.exit(main())
