# -*- coding: utf-8 -*-
"""Software rasterizer for Tecan worktable scenes (numpy z-buffer -> PNG).

Scene JSON (mm, Z up):

    {
      "meta": {...},
      "meshes": {"<name>": {"obj": "<path>"} | {"bin": "<path>"} , ...},
      "nodes": [
         {"mesh": "<name>", "matrix": [[16 numbers, row-major 4x4, mm]],
          "color": [r,g,b] (0..1), "alpha": 1.0, "emissive": 0.0,
          "label": "..."}
      ],
      "lights": [{"dir": [x,y,z], "color": [r,g,b], "intensity": 1.0}]
    }

Camera: eye/target/up in mm, perspective fov.

usage:
    python tools/render.py scene.json out.png [--eye x,y,z --target x,y,z --fov 35 --w 1600 --h 1000]
                                 [--auto-fit] [--ss 2]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import struct
import sys
import zlib

import numpy as np
from PIL import Image

MAGIC = 0x4D455348


# ---------------------------------------------------------------- mesh io
def load_obj(path):
    verts = []
    tris = []
    with open(path, 'r', encoding='utf-8', errors='replace') as fh:
        for line in fh:
            if line.startswith('v '):
                p = line.split()
                verts.append((float(p[1]), float(p[2]), float(p[3])))
            elif line.startswith('f '):
                idx = []
                for tok in line.split()[1:]:
                    i = int(tok.split('/')[0])
                    idx.append(i - 1 if i > 0 else len(verts) + i)
                for k in range(1, len(idx) - 1):
                    tris.append((idx[0], idx[k], idx[k + 1]))
    V = np.asarray(verts, dtype=np.float64)
    F = np.asarray(tris, dtype=np.int64)
    return V, F


def load_bin(path):
    with open(path, 'rb') as fh:
        raw = fh.read()
    magic, nv, nf, _ = struct.unpack('<IIII', raw[:16])
    if magic != MAGIC:
        raise ValueError('bad bin magic: %s' % path)
    off = 16
    V = np.frombuffer(raw, dtype=np.float32, count=nv * 3, offset=off).reshape(nv, 3).astype(np.float64)
    off += nv * 3 * 4
    nf = min(nf, (len(raw) - off) // 4)
    nf -= nf % 3
    F = np.frombuffer(raw, dtype=np.uint32, count=nf, offset=off).reshape(-1, 3).astype(np.int64)
    return V, F


def load_mesh(spec):
    if 'obj' in spec:
        return load_obj(spec['obj'])
    if 'bin' in spec:
        return load_bin(spec['bin'])
    raise ValueError('mesh spec needs obj or bin')


# ---------------------------------------------------------------- math
def normalize(v):
    v = np.asarray(v, dtype=np.float64)
    n = np.linalg.norm(v)
    return v / n if n > 0 else v


def look_at(eye, target, up=(0.0, 0.0, 1.0)):
    eye = np.asarray(eye, dtype=np.float64)
    target = np.asarray(target, dtype=np.float64)
    up = np.asarray(up, dtype=np.float64)
    f = normalize(target - eye)
    s = normalize(np.cross(f, up))
    if np.linalg.norm(s) < 1e-9:
        up = np.array([0.0, 1.0, 0.0])
        s = normalize(np.cross(f, up))
    u = np.cross(s, f)
    M = np.eye(4)
    M[0, :3] = s
    M[1, :3] = u
    M[2, :3] = -f
    M[0, 3] = -s.dot(eye)
    M[1, 3] = -u.dot(eye)
    M[2, 3] = f.dot(eye)
    return M


def perspective(fovy_deg, aspect, near, far):
    f = 1.0 / math.tan(math.radians(fovy_deg) / 2.0)
    M = np.zeros((4, 4))
    M[0, 0] = f / aspect
    M[1, 1] = f
    M[2, 2] = (far + near) / (near - far)
    M[2, 3] = (2 * far * near) / (near - far)
    M[3, 2] = -1.0
    return M


# ---------------------------------------------------------------- rasterizer
class Target:
    def __init__(self, w, h, bg_top=(0.09, 0.10, 0.12), bg_bot=(0.03, 0.035, 0.045)):
        self.w, self.h = w, h
        t = np.linspace(0.0, 1.0, h)[:, None]
        top = np.asarray(bg_top)
        bot = np.asarray(bg_bot)
        img = top[None, None, :] * (1 - t[:, :, None]) + bot[None, None, :] * t[:, :, None]
        self.color = np.repeat(img, w, axis=1).astype(np.float64)
        self.depth = np.full((h, w), np.inf)


def rasterize(tgt, V_screen, inv_z, indices, colors, depth_only=False, alpha=1.0):
    """V_screen (Nv,2) float, inv_z (Nv,) = 1/z_cam; indices (M,3); colors (M,3) or (3,)."""
    w, h = tgt.w, tgt.h
    depth = tgt.depth
    color = tgt.color
    tri = indices
    if len(tri) == 0:
        return
    x0 = V_screen[tri[:, 0], 0]
    y0 = V_screen[tri[:, 0], 1]
    x1 = V_screen[tri[:, 1], 0]
    y1 = V_screen[tri[:, 1], 1]
    x2 = V_screen[tri[:, 2], 0]
    y2 = V_screen[tri[:, 2], 1]

    # bounding boxes, clipped to screen
    minx = np.floor(np.minimum(np.minimum(x0, x1), x2)).astype(np.int64)
    maxx = np.ceil(np.maximum(np.maximum(x0, x1), x2)).astype(np.int64)
    miny = np.floor(np.minimum(np.minimum(y0, y1), y2)).astype(np.int64)
    maxy = np.ceil(np.maximum(np.maximum(y0, y1), y2)).astype(np.int64)
    keep = (maxx >= 0) & (minx < w) & (maxy >= 0) & (miny < h)
    # cull degenerate / huge
    area2 = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
    keep &= np.abs(area2) > 1e-12
    keep &= (maxx - minx) < w * 3
    keep &= (maxy - miny) < h * 3
    idxs = np.nonzero(keep)[0]
    if len(idxs) == 0:
        return
    np.clip(minx, 0, w - 1, out=minx)
    np.clip(maxx, 0, w - 1, out=maxx)
    np.clip(miny, 0, h - 1, out=miny)
    np.clip(maxy, 0, h - 1, out=maxy)

    order = idxs
    for t in order:
        ix0, ix1 = minx[t], maxx[t]
        iy0, iy1 = miny[t], maxy[t]
        bw = ix1 - ix0 + 1
        bh = iy1 - iy0 + 1
        if bw <= 0 or bh <= 0:
            continue
        xs = np.arange(ix0, ix1 + 1) + 0.5
        ys = np.arange(iy0, iy1 + 1) + 0.5
        px = xs[None, :]
        py = ys[:, None]
        d = area2[t]
        w0 = ((x2[t] - x1[t]) * (py - y1[t]) - (y2[t] - y1[t]) * (px - x1[t]))
        w1 = ((x0[t] - x2[t]) * (py - y2[t]) - (y0[t] - y2[t]) * (px - x2[t]))
        w2 = ((x1[t] - x0[t]) * (py - y0[t]) - (y1[t] - y0[t]) * (px - x0[t]))
        b0 = w0 / d
        b1 = w1 / d
        b2 = w2 / d
        inside = (b0 >= -1e-9) & (b1 >= -1e-9) & (b2 >= -1e-9)
        if not inside.any():
            continue
        iz = b0 * inv_z[tri[t, 0]] + b1 * inv_z[tri[t, 1]] + b2 * inv_z[tri[t, 2]]
        zz = np.where(iz > 1e-12, 1.0 / np.maximum(iz, 1e-12), np.inf)
        sub_depth = depth[iy0:iy1 + 1, ix0:ix1 + 1]
        mask = inside & (zz < sub_depth)
        if not mask.any():
            continue
        sub_depth[mask] = zz[mask]
        depth[iy0:iy1 + 1, ix0:ix1 + 1] = sub_depth
        if depth_only:
            continue
        c = colors[t] if colors.ndim == 2 else colors
        sub_col = color[iy0:iy1 + 1, ix0:ix1 + 1]
        if alpha >= 0.999:
            sub_col[mask] = c
        else:
            sub_col[mask] = c * alpha + sub_col[mask] * (1.0 - alpha)


def render(scene, out_png, eye=None, target=None, up=(0, 0, 1), fov=35.0, w=1600, h=1000,
           ss=2, auto_fit=True, bg_top=(0.10, 0.11, 0.13), bg_bot=(0.02, 0.025, 0.03),
           bg_solid=None,
           azimuth=None, elev=None, dist=None, fit_pad=1.15, mm_per_px=None):
    meshes = {}
    allV = []
    allP = []
    norms = []
    cols = []
    alphas = []
    node_bounds = []

    nodes = scene.get('nodes', [])
    # load meshes once (no unit guessing here: scaling is per node via 'scale')
    for n in nodes:
        key = n['mesh']
        if key not in meshes:
            V, F = load_mesh(scene['meshes'][key])
            meshes[key] = (V, F)

    for n in nodes:
        V, F = meshes[n['mesh']]
        s = float(n.get('scale', 1.0) or 1.0)
        if s != 1.0:
            V = V * s
        M = np.asarray(n.get('matrix', np.eye(4).tolist()), dtype=np.float64)
        P = (M[:3, :3] @ V.T).T + M[:3, 3]
        # face normals
        A = P[F[:, 0]]
        B = P[F[:, 1]]
        C = P[F[:, 2]]
        fn = np.cross(B - A, C - A)
        ln = np.linalg.norm(fn, axis=1)
        good = ln > 1e-9
        fn = fn / np.where(ln[:, None] > 1e-9, ln[:, None], 1.0)
        # two-sided
        c = np.asarray(n.get('color') or [0.72, 0.74, 0.78], dtype=np.float64)
        allP.append(P)
        norms.append(fn)
        tri_ok = np.nonzero(good)[0]
        cols.append((np.tile(c, (len(F), 1)), tri_ok, F))
        alphas.append(float(n.get('alpha', 1.0)))
        node_bounds.append((P.min(axis=0), P.max(axis=0)))
        # stash
        n['_P'] = P
        n['_F'] = F
        n['_N'] = fn
        n['_good'] = good

    if not node_bounds:
        raise SystemExit('scene has no nodes')

    lo = np.min([b[0] for b in node_bounds], axis=0)
    hi = np.max([b[1] for b in node_bounds], axis=0)
    center = (lo + hi) / 2.0
    radius = float(np.linalg.norm(hi - lo)) / 2.0

    # 相机决策顺序（第三十八轮修）：
    #   给了 --eye        -> 完全用给定值
    #   给了 --mm-per-px -> 反推相机距离，使画面比例与"软件面板实测"一致
    #   （竖直方向视野高度 = 2*d*tan(fov/2) mm 对应 h 像素）
    if mm_per_px is not None and mm_per_px > 0:
        dist = float(mm_per_px) * float(h) / (2.0 * math.tan(math.radians(fov) / 2.0))

    #   给了 --dist/target -> 围绕 target 按方位角/仰角摆相机（**不再自动取景**）
    #   都没给            -> 自动取景到整场景
    # 以前只要没给 --eye 就强制自动取景，`--target/--dist` 被静默忽略。
    if eye is not None:
        if target is None:
            target = list(center)
        eye = list(eye)
    elif dist is not None:
        if target is None:
            target = list(center)
        _az = 35.0 if azimuth is None else azimuth
        _el = 22.0 if elev is None else elev
        a_ = math.radians(_az)
        e_ = math.radians(_el)
        d_ = np.array([math.cos(e_) * math.cos(a_), math.cos(e_) * math.sin(a_), math.sin(e_)])
        eye = list(np.asarray(target, dtype=float) + d_ * float(dist))
    else:
        if azimuth is None:
            azimuth = 35.0
        if elev is None:
            elev = 22.0
        a = math.radians(azimuth)
        e = math.radians(elev)
        direction = np.array([math.cos(e) * math.cos(a), math.cos(e) * math.sin(a), math.sin(e)])
        dist = radius / math.tan(math.radians(fov) / 2.0) * fit_pad

        # refine: fit the projected bounding box (not just the diagonal)
        corners = np.array([[lo[0] if i & 1 else hi[0],
                             lo[1] if i & 2 else hi[1],
                             lo[2] if i & 4 else hi[2]] for i in range(8)])
        aspect = w / float(h)
        for _ in range(6):
            e_ = center + direction * dist
            V = look_at(e_, center, up)
            Pc = (V[:3, :3] @ corners.T).T + V[:3, 3]
            zc = np.maximum(-Pc[:, 2], 1e-6)
            f = 1.0 / math.tan(math.radians(fov) / 2.0)
            nx = (f / aspect) * Pc[:, 0] / zc
            ny = f * Pc[:, 1] / zc
            m = max(np.abs(nx).max(), np.abs(ny).max())
            if m <= 0:
                break
            dist *= m / 0.92
        eye = center + direction * dist
    eye = np.asarray(eye, dtype=np.float64)
    if target is None:
        target = center
    target = np.asarray(target, dtype=np.float64)

    W, H = w * ss, h * ss
    view = look_at(eye, target, up)
    near = max(radius * 1e-4, 1.0)
    far = radius * 100.0
    proj = perspective(fov, W / H, near, far)
    vp = (0.0, 0.0, W, H)

    if bg_solid is not None:
        bg_top = bg_bot = tuple(c / 255.0 for c in bg_solid)
    tgt = Target(W, H, bg_top, bg_bot)

    # 环境光压低、主光提高 -> 明暗层次接近软件面板（std 15 -> ~50）
    lights = scene.get('lights') or [
        {'dir': [0.45, 0.75, -0.62], 'color': [1.0, 1.0, 1.0], 'intensity': 1.05},
        {'dir': [-0.55, -0.35, -0.5], 'color': [0.70, 0.76, 0.88], 'intensity': 0.42},
        {'dir': [0.0, -0.2, 1.0], 'color': [0.45, 0.47, 0.52], 'intensity': 0.18},
    ]

    # back-to-front by node centroid: alpha blending needs it, opaque nodes ignore it
    cent = []
    for i, n in enumerate(nodes):
        c = n['_P'].mean(axis=0)
        cent.append(float(-((view[:3, :3] @ c) + view[:3, 3])[2]))
    order = sorted(range(len(nodes)), key=lambda i: cent[i])

    def clip_near(Pc, tri, near):
        """Split triangles crossing z=-near; returns (list of (3,) index triples, Pc) or None."""
        zc = -Pc[:, 2]
        keep = (zc[tri[:, 0]] > near) & (zc[tri[:, 1]] > near) & (zc[tri[:, 2]] > near)
        if keep.all():
            return tri, None
        if not keep.any():
            return None, None
        newP = list(map(tuple, Pc))
        out = list(tri[keep])
        for t in tri[~keep]:
            poly = [Pc[t[0]], Pc[t[1]], Pc[t[2]]]
            idxp = [int(t[0]), int(t[1]), int(t[2])]
            res = []
            for k in range(3):
                a, b = poly[k], poly[(k + 1) % 3]
                za, zb = -a[2], -b[2]
                ia, ib = idxp[k], idxp[(k + 1) % 3]
                if za > near:
                    res.append(ia)
                if (za > near) != (zb > near):
                    u = (near - za) / (zb - za)
                    np_ = a + (b - a) * u
                    newP.append(tuple(np_))
                    res.append(len(newP) - 1)
            for k in range(1, len(res) - 1):
                out.append((res[0], res[k], res[k + 1]))
        return np.asarray(out, dtype=np.int64), np.asarray(newP)

    for oi in order:
        n = nodes[oi]
        P = n['_P']
        F = n['_F']
        fn = n['_N']
        good = n['_good']
        alpha = alphas[oi]
        base = np.asarray(n.get('color') or [0.72, 0.74, 0.78], dtype=np.float64)
        acc = np.full((len(F), 3), 0.0)
        for L in lights:
            d = normalize(L['dir'])
            lam = np.abs(fn @ d)
            c = np.asarray(L['color'], dtype=np.float64) * L['intensity']
            acc += lam[:, None] * c[None, :]
        amb = float(n.get('ambient', 0.14))
        shaded = np.clip(base[None, :] * (amb + acc * 0.85), 0.0, 1.0)

        # camera transform
        Pc = (view[:3, :3] @ P.T).T + view[:3, 3]
        tri = F[good]
        if len(tri) == 0:
            continue
        tri_c, extra = clip_near(Pc, tri, near)
        if tri_c is None or len(tri_c) == 0:
            continue
        if extra is not None:
            Pc_use = extra
            shade_use = np.repeat(shaded[:1], len(tri_c), axis=0)
            # clipped triangles keep the flat colour of the node
            shade_use[:] = shaded.mean(axis=0) if len(shaded) else base
        else:
            Pc_use = Pc
            shade_use = shaded[good]
        zc = np.maximum(-Pc_use[:, 2], 1e-6)
        # coplanar tie-break that does NOT depend on node order in the file:
        # a sub-micrometre bias derived from the node label.
        zc = zc + (zlib.crc32((n.get('label') or '').encode('utf-8')) % 1024) * 1e-6
        inv_z = 1.0 / zc
        x_ndc = (proj[0, 0] * Pc_use[:, 0]) * inv_z
        y_ndc = (proj[1, 1] * Pc_use[:, 1]) * inv_z
        X = (x_ndc * 0.5 + 0.5) * W
        Y = (0.5 - y_ndc * 0.5) * H
        Vs = np.stack([X, Y], axis=1)
        rasterize(tgt, Vs, inv_z, tri_c, shade_use, alpha=alpha)

    img = tgt.color
    if ss > 1:
        img = img.reshape(h, ss, w, ss, 3).mean(axis=(1, 3))
    img8 = np.clip(img * 255.0, 0, 255).astype(np.uint8)
    os.makedirs(os.path.dirname(os.path.abspath(out_png)) or '.', exist_ok=True)
    Image.fromarray(img8, 'RGB').save(out_png)
    return dict(lo=lo.tolist(), hi=hi.tolist(), center=center.tolist(), radius=radius,
                eye=eye.tolist(), target=target.tolist(), size=[w, h],
                near=near, nodes=len(nodes))


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument('scene')
    ap.add_argument('out')
    ap.add_argument('--eye', default=None)
    ap.add_argument('--target', default=None)
    ap.add_argument('--up', default='0,0,1')
    ap.add_argument('--fov', type=float, default=35.0)
    ap.add_argument('--w', type=int, default=1600)
    ap.add_argument('--h', type=int, default=1000)
    ap.add_argument('--ss', type=int, default=2)
    ap.add_argument('--no-fit', action='store_true', help='use --eye/--target verbatim')
    ap.add_argument('--bg', default=None, help='solid background R,G,B (0-255)')
    ap.add_argument('--az', type=float, default=None)
    ap.add_argument('--el', type=float, default=None)
    ap.add_argument('--panel-view', action='store_true',
                    help='按 FluentControl Worktable 面板实测视图渲染：'
                         'az=270 el=82 mm/px=2.46（见 docs/29_gui_session.md §13）')
    ap.add_argument('--mm-per-px', type=float, default=None,
                    help='按"每像素多少 mm"反推相机距离（用于与软件面板同比例）')
    ap.add_argument('--dist', type=float, default=None)
    a = ap.parse_args(argv)

    with open(a.scene, 'r', encoding='utf-8') as fh:
        scene = json.load(fh)
    info = render(scene, a.out,
                  eye=[float(x) for x in a.eye.split(',')] if a.eye else None,
                  target=[float(x) for x in a.target.split(',')] if a.target else None,
                  up=[float(x) for x in a.up.split(',')],
                  fov=a.fov, w=a.w, h=a.h, ss=a.ss,
                  azimuth=a.az, elev=a.el, dist=a.dist,
                  mm_per_px=a.mm_per_px,
                  auto_fit=not a.no_fit,
                  bg_solid=[int(x) for x in a.bg.split(',')] if a.bg else None)
    print(json.dumps(info, indent=1))


if __name__ == '__main__':
    main(sys.argv[1:])
