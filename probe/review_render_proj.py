# -*- coding: utf-8 -*-
"""ADVERSARIAL REVIEW probe #2 — projection / camera / framing.

Independent verification of tools/render.py's camera pipeline. Nothing here imports
render.py's math: the camera basis is derived in closed form from the azimuth /
elevation definition, and the ground truth for orientation comes from the pixel
buffer of the produced PNG.

Checks
  T1  closed-form camera basis vs render.look_at + perspective, 8 corners of the deck bbox
  T2  pixel test: +X is screen-right, +Z is screen-up, +Y is screen-up in the top view
  T3  square-pixel test: a centred 100 mm cube must project to a square in pixels
  T4  auto-fit: final normalised margin, fill ratio, clipping
  T5  --eye / --target are silently ignored (CLI has no way to disable auto_fit)
  T6  repro: documented commands reproduce the delivered PNGs (hash compare)

usage: python probe/review_render_proj.py
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, 'out')
TMP = os.path.join(tempfile.gettempdir(), 'review_render')
os.makedirs(TMP, exist_ok=True)
sys.path.insert(0, os.path.join(HERE, 'tools'))

import render as R  # noqa: E402  (audited module, used as black box only)


# ---------------------------------------------------------------- helpers
def write_box_obj(path, lo, hi):
    x0, y0, z0 = lo
    x1, y1, z1 = hi
    V = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
         (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    F = [(1, 2, 3), (1, 3, 4), (5, 8, 7), (5, 7, 6), (1, 5, 6), (1, 6, 2),
         (2, 6, 7), (2, 7, 3), (3, 7, 8), (3, 8, 4), (4, 8, 5), (4, 5, 1)]
    with open(path, 'w', encoding='ascii') as fh:
        for v in V:
            fh.write('v %.4f %.4f %.4f\n' % v)
        for f in F:
            fh.write('f %d %d %d\n' % f)


def closed_form_camera(az_deg, el_deg, eye, target):
    """Camera basis written down from the spherical definition, independent of look_at.

    a = azimuth (deg, measured from +X towards +Y), e = elevation (deg).
    For a right-handed Z-up world the camera placed at azimuth a / elevation e and
    looking at its target has:
        right   = (-sin a,        cos a,        0)
        up_cam  = (-sin e cos a, -sin e sin a,  cos e)
        forward = (-cos e cos a, -cos e sin a, -sin e)
    Sanity: a=270, e=0 -> right=(1,0,0), forward=(0,1,0)  (observer south of the
    machine looking north sees +X, i.e. east, on the right hand side).
    """
    a = math.radians(az_deg)
    e = math.radians(el_deg)
    right = np.array([-math.sin(a), math.cos(a), 0.0])
    up_cam = np.array([-math.sin(e) * math.cos(a), -math.sin(e) * math.sin(a), math.cos(e)])
    fwd = np.array([-math.cos(e) * math.cos(a), -math.cos(e) * math.sin(a), -math.sin(e)])
    return right, up_cam, fwd


def project_closed_form(P, eye, right, up_cam, fwd, fovy_deg, W, H):
    d = np.atleast_2d(P) - eye
    zc = d @ fwd
    xs = (d @ right) / zc
    ys = (d @ up_cam) / zc
    t = math.tan(math.radians(fovy_deg) / 2.0)
    ndc_x = xs / (t * (W / float(H)))
    ndc_y = ys / t
    px = (ndc_x * 0.5 + 0.5) * W
    py = (0.5 - ndc_y * 0.5) * H
    return np.stack([px, py], axis=1), np.stack([ndc_x, ndc_y], axis=1)


def bbox_corners(lo, hi):
    return np.array([[lo[0] if i & 1 else hi[0],
                      lo[1] if i & 2 else hi[1],
                      lo[2] if i & 4 else hi[2]] for i in range(8)])


def colour_centroid(img, target_rgb, tol=40):
    a = np.asarray(img.convert('RGB'), dtype=np.int16)
    m = (np.abs(a - np.array(target_rgb, dtype=np.int16)).max(axis=2) <= tol)
    if not m.any():
        return None, 0
    ys, xs = np.nonzero(m)
    return (float(xs.mean()), float(ys.mean())), int(m.sum())


def nonbg_mask(img):
    """pixels that differ from the synthetic background gradient (dark blue-grey)"""
    a = np.asarray(img.convert('RGB'), dtype=np.float64)
    # background is a vertical gradient between (0.10,0.11,0.13) and (0.02,0.025,0.03)
    h = a.shape[0]
    t = np.linspace(0, 1, h)[:, None, None]
    bg = np.array([0.10, 0.11, 0.13]) * (1 - t) + np.array([0.02, 0.025, 0.03]) * t
    bg = np.repeat(bg, a.shape[1], axis=1) * 255.0
    return (np.abs(a - bg).max(axis=2) > 6)


def main():
    print('=' * 78)
    print('T1  closed-form camera vs render.look_at/perspective — deck bbox 8 corners')
    print('=' * 78)
    scene_deck = json.load(open(os.path.join(OUT, 'scene_deck.json'), encoding='utf-8'))
    info = R.render(json.loads(json.dumps(scene_deck)), os.path.join(TMP, 't1_probe.png'),
                    w=400, h=250, ss=1, azimuth=320.0, elev=28.0)
    lo, hi = np.array(info['lo']), np.array(info['hi'])
    eye = np.array(info['eye'])
    target = np.array(info['target'])
    W, H = 1600, 950
    fov = 35.0
    corners = bbox_corners(lo, hi)

    # (a) render.py's own matrices
    V = R.look_at(eye, target, (0, 0, 1))
    P = R.perspective(fov, W / float(H), 1.0, 1e7)
    Pc = (V[:3, :3] @ corners.T).T + V[:3, 3]
    zc = -Pc[:, 2]
    xn = (P[0, 0] * Pc[:, 0]) / zc
    yn = (P[1, 1] * Pc[:, 1]) / zc
    px_a = (xn * 0.5 + 0.5) * W
    py_a = (0.5 - yn * 0.5) * H

    # (b) closed form, camera angles taken from the same number the CLI was given
    right, up_cam, fwd = closed_form_camera(320.0, 28.0, eye, target)
    px_b, ndc_b = project_closed_form(corners, eye, right, up_cam, fwd, fov, W, H)

    print('eye   =', np.round(eye, 2))
    print('target=', np.round(target, 2))
    print('bbox  = x[%.1f %.1f] y[%.1f %.1f] z[%.1f %.1f]  size %.1f x %.1f x %.1f'
          % (lo[0], hi[0], lo[1], hi[1], lo[2], hi[2], hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]))
    print('%-4s %-22s %-22s %-8s %-22s %-8s' % ('corner', 'render.py px', 'closed-form px', 'd(px)', 'render.py ndc', 'z_cam'))
    dmax = 0.0
    for i in range(8):
        d = math.hypot(px_a[i] - px_b[i, 0], py_a[i] - px_b[i, 1])
        dmax = max(dmax, d)
        print('%-4d (%8.3f,%8.3f)  (%8.3f,%8.3f)  %7.2e  (%6.3f,%6.3f)  %8.1f'
              % (i, px_a[i], py_a[i], px_b[i, 0], px_b[i, 1], d, xn[i], yn[i], zc[i]))
    print('=> max screen discrepancy = %.3e px   (documented fov=%g, W x H=%dx%d)' % (dmax, fov, W, H))
    print('=> max |ndc| = %.4f x, %.4f y   (1.0 would be the frame edge)' % (np.abs(ndc_b[:, 0]).max(), np.abs(ndc_b[:, 1]).max()))

    print()
    print('=' * 78)
    print('T2  orientation / mirror test — pixels, not matrices')
    print('=' * 78)
    # three probes: +X, -X, +Z, plus a near/far pair on Y
    probes = {
        'px': (dict(lo=(900, -50, -50), hi=(1000, 50, 50)), (230, 40, 40)),    # +X marker, red
        'nx': (dict(lo=(-1000, -50, -50), hi=(-900, 50, 50)), (40, 230, 40)),  # -X marker, green
        'pz': (dict(lo=(-50, -50, 900), hi=(50, 50, 1000)), (40, 40, 230)),    # +Z marker, blue
    }
    scene = {'meta': {}, 'meshes': {}, 'nodes': []}
    for k, (bb, col) in probes.items():
        p = os.path.join(TMP, 'probe_%s.obj' % k)
        write_box_obj(p, bb['lo'], bb['hi'])
        scene['meshes'][k] = {'obj': p}
        scene['nodes'].append({'mesh': k, 'matrix': np.eye(4).tolist(),
                               'color': [c / 255.0 for c in col], 'label': k})
    # camera: observer at -Y (azimuth 270, elevation 0), 4000 mm away, looking at origin
    eye = np.array([0.0, -4000.0, 0.0])
    tgt = np.array([0.0, 0.0, 0.0])
    png = os.path.join(TMP, 't2_orient.png')
    R.render(json.loads(json.dumps(scene)), png, eye=eye, target=tgt, up=[0, 0, 1],
             fov=45.0, w=800, h=600, ss=2, auto_fit=False)
    im = Image.open(png)
    W2, H2 = im.size
    print('camera eye=%s target=%s fov=45 (observer south of the origin, looking north, up=+Z)'
          % (eye.tolist(), tgt.tolist()))
    for k, (bb, col) in probes.items():
        c, n = colour_centroid(im, col, tol=45)
        world_c = [(bb['lo'][i] + bb['hi'][i]) / 2.0 for i in range(3)]
        pred, _ = project_closed_form(np.array([world_c]), eye,
                                      *closed_form_camera(270.0, 0.0, eye, tgt),
                                      45.0, W2, H2)
        print('  %s world=(%7.1f,%7.1f,%7.1f)  pixels=%6s  n=%6d  closed-form=%s  err=%.2f px'
              % (k, world_c[0], world_c[1], world_c[2], None if c is None else
                 ('(%.1f,%.1f)' % c), n, np.round(pred[0], 1), 0 if c is None else
                 math.hypot(c[0] - pred[0][0], c[1] - pred[0][1])))
        if c:
            side = 'RIGHT' if c[0] > W2 / 2 else 'LEFT'
            vert = 'ABOVE' if c[1] < H2 / 2 else 'BELOW'
            print('       -> %s half, %s centre ; physical expectation: %s'
                  % (side, vert, {'px': 'RIGHT (east = +X)', 'nx': 'LEFT', 'pz': 'ABOVE (up = +Z)'}[k]))

    print()
    print('=' * 78)
    print('T3  square-pixel test — a centred 100 mm cube head-on must be square')
    print('=' * 78)
    p = os.path.join(TMP, 'cube100.obj')
    write_box_obj(p, (-50, -50, -50), (50, 50, 50))
    sc = {'meta': {}, 'meshes': {'c': {'obj': p}},
          'nodes': [{'mesh': 'c', 'matrix': np.eye(4).tolist(), 'color': [0.9, 0.9, 0.9], 'label': 'cube'}]}
    png = os.path.join(TMP, 't3_cube.png')
    R.render(sc, png, eye=[0, -1000, 0], target=[0, 0, 0], up=[0, 0, 1],
             fov=35.0, w=800, h=600, ss=1, auto_fit=False)
    im = Image.open(png)
    m = nonbg_mask(im)
    ys, xs = np.nonzero(m)
    bw, bh = xs.max() - xs.min() + 1, ys.max() - ys.min() + 1
    t = math.tan(math.radians(35.0) / 2)
    predw = 2 * (50.0 / 1000.0) / (t * (800 / 600.0)) * 0.5 * 800
    predh = 2 * (50.0 / 1000.0) / t * 0.5 * 600
    print('cube 100mm at 1000mm, fov 35, 800x600 -> measured %dx%d px, expected %.1fx%.1f px, ratio w/h=%.4f'
          % (bw, bh, predw, predh, bw / float(bh)))

    print()
    print('=' * 78)
    print('T4  auto-fit convergence / fill / clipping for the delivered scenes')
    print('=' * 78)
    for scene_fn, (aw, ah, az, el) in [
            ('scene_deck.json', (1600, 950, 320.0, 28.0)),
            ('scene_deck.json', (1600, 800, 270.0, 88.0)),
            ('scene_deck_arm.json', (1600, 950, 320.0, 28.0)),
            ('scene_deck_arm.json', (1600, 900, 300.0, 22.0))]:
        f = os.path.join(OUT, scene_fn)
        if not os.path.exists(f):
            continue
        sc = json.load(open(f, encoding='utf-8'))
        png = os.path.join(TMP, 'fit_%s_%s_%s.png' % (scene_fn.split('_')[-1].split('.')[0], int(az), int(el)))
        info = R.render(json.loads(json.dumps(sc)), png, w=aw, h=ah, ss=1, azimuth=az, elev=el)
        eye = np.array(info['eye'])
        tgt = np.array(info['target'])
        lo, hi = np.array(info['lo']), np.array(info['hi'])
        right, up_cam, fwd = closed_form_camera(az, el, eye, tgt)
        px, ndc = project_closed_form(bbox_corners(lo, hi), eye, right, up_cam, fwd, 35.0, aw, ah)
        m = max(np.abs(ndc[:, 0]).max(), np.abs(ndc[:, 1]).max())
        im = Image.open(png)
        nm = nonbg_mask(im)
        ys, xs = np.nonzero(nm)
        fill = nm.mean()
        print('%-20s %4dx%-4d az=%g el=%g | max|ndc|=%.4f (loop aims 0.92)  px bbox x[%d..%d] y[%d..%d]'
              % (scene_fn, aw, ah, az, el, m, xs.min(), xs.max(), ys.min(), ys.max()))
        print('    margins: left=%d right=%d top=%d bottom=%d   non-bg pixel share=%.1f%%  (hull fill %.1f%% of bbox)'
              % (xs.min(), aw - 1 - xs.max(), ys.min(), ah - 1 - ys.max(), 100 * fill,
                 100 * fill / (((xs.max() - xs.min() + 1) * (ys.max() - ys.min() + 1)) / float(aw * ah))))

    print()
    print('=' * 78)
    print('T5  --eye / --target on the CLI: honoured or overwritten by auto_fit?')
    print('=' * 78)
    sc = json.load(open(os.path.join(OUT, 'scene_deck.json'), encoding='utf-8'))
    png = os.path.join(TMP, 't5_eye.png')
    info = R.render(json.loads(json.dumps(sc)), png, w=200, h=120, ss=1,
                    eye=[0.0, -9000.0, 500.0], target=[1000.0, 300.0, 0.0])
    print('requested eye=(0,-9000,500) target=(1000,300,0)')
    print('render() used eye=%s target=%s' % (np.round(info['eye'], 2).tolist(), np.round(info['target'], 2).tolist()))
    print('match eye:', np.allclose(info['eye'], [0, -9000, 500]), '  match target:', np.allclose(info['target'], [1000, 300, 0]))
    r = subprocess.run([sys.executable, os.path.join(HERE, 'tools', 'render.py'),
                        os.path.join(OUT, 'scene_deck.json'), os.path.join(TMP, 't5_cli_eye.png'),
                        '--eye', '0,-9000,500', '--target', '1000,300,0', '--w', '200', '--h', '120', '--ss', '1'],
                       capture_output=True, text=True)
    j = json.loads(r.stdout)
    print('CLI --eye 0,-9000,500 --target 1000,300,0 -> used eye=%s' % np.round(j['eye'], 2).tolist())
    print('CLI has a --no-fit switch?', '--no-fit' in subprocess.run(
        [sys.executable, os.path.join(HERE, 'tools', 'render.py'), '-h'],
        capture_output=True, text=True).stdout)

    print()
    print('=' * 78)
    print('T6  do the documented repro commands reproduce the delivered PNGs?')
    print('=' * 78)
    pairs = [('deck_iso2.png', 'chk_iso_a320e28.png'), ('deck_top2.png', 'chk_top_a270e88.png')]
    for a, b in pairs:
        pa, pb = os.path.join(OUT, a), os.path.join(TMP, b)
        if not (os.path.exists(pa) and os.path.exists(pb)):
            print('missing', a, b)
            continue
        ha = hashlib.sha256(open(pa, 'rb').read()).hexdigest()
        hb = hashlib.sha256(open(pb, 'rb').read()).hexdigest()
        print('  %-16s %s\n  %-16s %s  -> %s' % (a, ha[:32], b, hb[:32], 'IDENTICAL' if ha == hb else 'DIFFERENT'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
