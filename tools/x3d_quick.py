# -*- coding: utf-8 -*-
"""Quick X3D -> OBJ + scene.json builder (temporary helper; core/x3d.py belongs to mesh-lib).

Each Shape becomes one OBJ (metres -> millimetres, with an axis conversion so the
result is Z-up like the worktable). The scene JSON is consumed by tools/render.py.

usage:
  python tools/x3d_quick.py <x3d...> --out out/x3d_scene.json [--axis zup|asis]
                                            [--trans x,y,z] [--scale 1.0]
"""
import argparse
import json
import os
import re
import struct
import sys
import xml.etree.ElementTree as ET

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OBJ_DIR = os.path.join(ROOT, 'out', '_x3dmesh')

AXES = {
    # world = A @ model   (model metres, becomes mm afterwards)
    # every entry MUST be a proper rotation: det(A) = +1  (det = -1 means a mirror,
    # which silently flips handedness and inside/outside of the geometry)
    'zup':     np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], dtype=np.float64),   # det +1, Y_model -> +Z, Z_model -> -Y
    'yup':     np.array([[-1, 0, 0], [0, 0, 1], [0, 1, 0]], dtype=np.float64),  # det +1, Y_model -> +Z, Z_model -> +Y (mounted from behind)
    'asis':    np.eye(3),
    'yzswap':  np.array([[0, 1, 0], [1, 0, 0], [0, 0, 1]], dtype=np.float64),    # det -1, kept only for comparison
    'zup2':    np.array([[-1, 0, 0], [0, 0, 1], [0, 1, 0]], dtype=np.float64),  # deprecated alias of 'yup'
}


def local(t):
    return t.split('}')[-1]


# ---------------------------------------------------------------- 语义轴
# Tecan 现代 X3D 的 DEF 名就是运动学命名（Mca96 / LiHaVx / CgaVx 都一样）：
#   Mca96 :  .../X_AXIS/Y_AXIS/Z_AXIS/HEAD/GRIPPER_LEFT
#   LiHaVx:  .../X_AXIS/Y0_AXIS../Y7_AXIS/Z0_AXIS../Z7_AXIS + LowerDiTiEject
#   CgaVx :  .../X_AXIS/Y_AXIS/Z_AXIS/R_AXIS/GRIPPER_HEAD/GRIPPER_LEFT
# 以前只认 ('GRIPPER_LEFT','GRIPPER_RIGHT','HEAD','Z_AXIS','Y_AXIS','X_AXIS')，
# 于是 LiHa 的 8 组通道（Y<k>_AXIS / Z<k>_AXIS）全被归成 X_AXIS（1476 个部件），
# CGA 的 R_AXIS / GRIPPER_HEAD 也丢了 —— 前端拿不到真正的运动层级。
SEM_AXIS_RE = re.compile(r'^(X_AXIS|Y_AXIS|Z_AXIS|Y\d+_AXIS|Z\d+_AXIS'
                         r'|LowerDiTiEject|HEAD|R_AXIS'
                         r'|GRIPPER_HEAD|GRIPPER_LEFT|GRIPPER_RIGHT)$')
# 同一部件落在多层里时取**最深**的那层（路径从左到右 = 从根到叶）
AXIS_PRIORITY = ('GRIPPER_LEFT', 'GRIPPER_RIGHT', 'GRIPPER_HEAD', 'R_AXIS',
                 'HEAD', 'Z_AXIS', 'Y_AXIS', 'X_AXIS')


def semantic_axes(npth):
    """路径里的语义轴层级（按出现顺序）。G_AXIS / R_AXIS_old 这类不算。"""
    out = []
    for seg in (npth or '').split('/'):
        if seg and SEM_AXIS_RE.match(seg):
            out.append(seg)
    return out


def classify_axis(npth):
    """-> (axis, channel, sub_axis, axis_path)

    * `/Z<k>_AXIS` -> axis='Z_AXIS', channel=k      （LiHa 8 根竖直吸液杆）
    * `/Y<k>_AXIS` -> axis='Y_AXIS', channel=k      （LiHa 8 个 Y 滑块）
      路径里带 LowerDiTiEject 时再加 sub_axis='LowerDiTiEject'
    * 其余按最深的 ('GRIPPER_LEFT','GRIPPER_RIGHT','GRIPPER_HEAD','R_AXIS',
      'HEAD','Z_AXIS','Y_AXIS','X_AXIS') 归一
    """
    path = semantic_axes(npth)
    sub = 'LowerDiTiEject' if 'LowerDiTiEject' in path else ''
    zk = [seg for seg in path if re.match(r'^Z\d+_AXIS$', seg)]
    if zk:
        return 'Z_AXIS', int(zk[-1][1:-len('_AXIS')]), sub, path
    yk = [seg for seg in path if re.match(r'^Y\d+_AXIS$', seg)]
    if yk:
        return 'Y_AXIS', int(yk[-1][1:-len('_AXIS')]), sub, path
    for seg in reversed(path):
        if seg in AXIS_PRIORITY:
            return seg, None, sub, path
    return '', None, sub, path


def rot(axis, ang):
    a = np.asarray(axis, dtype=np.float64)
    n = np.linalg.norm(a)
    if n < 1e-12:
        return np.eye(4)
    a = a / n
    c, s = np.cos(ang), np.sin(ang)
    x, y, z = a
    R = np.eye(4)
    R[:3, :3] = [[c + x * x * (1 - c), x * y * (1 - c) - z * s, x * z * (1 - c) + y * s],
                 [y * x * (1 - c) + z * s, c + y * y * (1 - c), y * z * (1 - c) - x * s],
                 [z * x * (1 - c) - y * s, z * y * (1 - c) + x * s, c + z * z * (1 - c)]]
    return R


def trs(node):
    M = np.eye(4)
    t = node.get('translation')
    if t:
        v = [float(x) for x in t.split()]
        T = np.eye(4)
        T[:3, 3] = v
        M = M @ T
    r = node.get('rotation')
    if r:
        v = [float(x) for x in r.split()]
        M = M @ rot(v[:3], v[3])
    s = node.get('scale')
    if s:
        v = [float(x) for x in s.split()]
        Sx = np.eye(4)
        Sx[0, 0], Sx[1, 1], Sx[2, 2] = v
        M = M @ Sx
    return M


def collect_defs(root):
    """DEF id -> element, whole document (X3D allows USE across the scene graph)."""
    defs = {}
    for e in root.iter():
        d = e.get('DEF')
        if d:
            defs[d] = e
    return defs


def resolve(e, defs, depth=0):
    """Follow USE to the DEF'd element (VRML/X3D node reuse)."""
    if e is None or depth > 40:
        return None
    u = e.get('USE')
    if not u:
        return e
    t = defs.get(u)
    if t is None:
        return None
    return resolve(t, defs, depth + 1)


def parse(path, stats=None):
    """Parse an X3D file into parts.

    Handles `DEF`/`USE` at Shape / Transform / Group / Coordinate / Material level.
    Skipping USE silently is how the first version lost 72.8% of the triangles in
    Mca96.x3d (52 Shapes, only 45 had inline geometry).
    """
    root = ET.parse(path).getroot()
    defs = collect_defs(root)
    parts = []
    if stats is None:
        stats = {}
    stats.setdefault('shapes', 0)
    stats.setdefault('shapes_use', 0)
    stats.setdefault('shapes_geometry', 0)
    stats.setdefault('shapes_no_geometry', 0)
    stats.setdefault('coord_use', 0)
    stats.setdefault('unresolved_use', 0)

    def walk(node, M, path_name):
        for ch in node:
            t = local(ch.tag)
            if ch.get('USE'):
                stats['shapes_use'] += 1 if t == 'Shape' else 0
                tg = resolve(ch, defs)
                if tg is None:
                    stats['unresolved_use'] += 1
                    continue
                ch = tg
                t = local(ch.tag)
            if t == 'Transform':
                nm = ch.get('DEF') or ''
                walk(ch, M @ trs(ch), path_name + '/' + nm if nm else path_name)
            elif t == 'Group':
                nm = ch.get('DEF') or ''
                walk(ch, M, path_name + '/' + nm if nm else path_name)
            elif t == 'Shape':
                stats['shapes'] += 1
                color = [0.74, 0.76, 0.80]
                geom = None
                name = ch.get('DEF') or ''
                for g in ch:
                    gt = local(g.tag)
                    if g.get('USE'):
                        gr = resolve(g, defs)
                        if gr is None:
                            stats['unresolved_use'] += 1
                            continue
                        g, gt = gr, local(gr.tag)
                    if gt == 'Appearance':
                        for m in g.iter():
                            if local(m.tag) == 'Material':
                                mr = resolve(m, defs)
                                if mr is None:
                                    mr = m
                                dc = mr.get('diffuseColor')
                                if dc:
                                    color = [float(x) for x in dc.split()[:3]]
                    elif gt in ('IndexedFaceSet', 'IndexedTriangleSet', 'IndexedTriangleFanSet'):
                        stats['ifs_seen'] = stats.get('ifs_seen', 0) + 1
                        name = name or (g.get('DEF') or '')
                        pts = None
                        for s in g:
                            if local(s.tag) == 'Coordinate':
                                if s.get('USE'):
                                    stats['coord_use'] += 1
                                cr = resolve(s, defs)
                                if cr is None:
                                    cr = s
                                pts = cr.get('point')
                        ci = g.get('coordIndex') if gt == 'IndexedFaceSet' else g.get('index')
                        if not pts:
                            stats['ifs_no_points'] = stats.get('ifs_no_points', 0) + 1
                            stats.setdefault('nopts_detail', []).append(
                                (name, tuple((local(x.tag), x.get('USE')) for x in g)))
                        if not ci:
                            stats['ifs_no_index'] = stats.get('ifs_no_index', 0) + 1
                        if pts and ci:
                            # 有的文件里 point 列表夹着空段/多空格（LiHaVx 就是这样），
                            # 只接受恰好三个数的段，其余计入 bad_points
                            rows = []
                            for chunk in pts.split(','):
                                vals = chunk.split()
                                if len(vals) == 3:
                                    rows.append([float(v) for v in vals])
                                elif vals:
                                    stats['bad_points'] = stats.get('bad_points', 0) + 1
                            V = np.array(rows, dtype=np.float64)
                            F = []
                            fan = []
                            for v in ci.replace(',', ' ').split():
                                k = int(v)
                                if k == -1:
                                    for j in range(1, len(fan) - 1):
                                        F.append((fan[0], fan[j], fan[j + 1]))
                                    fan = []
                                else:
                                    fan.append(k)
                            if len(fan) > 2:
                                for j in range(1, len(fan) - 1):
                                    F.append((fan[0], fan[j], fan[j + 1]))
                            geom = (V, np.asarray(F, dtype=np.int64))
                if geom is not None and len(geom[1]):
                    stats['shapes_geometry'] += 1
                    parts.append((path_name, name, M.copy(), geom[0], geom[1], color))
                else:
                    stats['shapes_no_geometry'] += 1
                    stats.setdefault('nogeom_shapes', []).append((name, tuple(local(c.tag) for c in ch)))
            else:
                walk(ch, M, path_name)

    walk(root, np.eye(4), '')
    return parts


def write_bin(path, V, F):
    """core/meshbin.py format: MAGIC, nv, nf(indices), 0 + float32 pos + uint32 idx"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as fh:
        fh.write(struct.pack('<IIII', 0x4D455348, len(V), int(F.size), 0))
        fh.write(V.astype('<f4').tobytes())
        fh.write(F.reshape(-1).astype('<u4').tobytes())
    return path


def write_obj(path, V, F):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    lines = []
    for v in V:
        lines.append('v %.4f %.4f %.4f' % (v[0], v[1], v[2]))
    for f in F:
        lines.append('f %d %d %d' % (f[0] + 1, f[1] + 1, f[2] + 1))
    with open(path, 'w', encoding='ascii') as fh:
        fh.write('\n'.join(lines))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('files', nargs='+')
    ap.add_argument('--out', required=True)
    ap.add_argument('--axis', default='zup', choices=sorted(AXES))
    ap.add_argument('--trans', default=None, help='per-file extra translation in metres x,y,z')
    ap.add_argument('--tag', default='')
    a = ap.parse_args()

    A = AXES[a.axis]
    det = float(np.linalg.det(A))
    if abs(det - 1.0) > 1e-9:
        print('!! axis %r has det=%.6f (must be +1); refusing to mirror geometry'
              % (a.axis, det), file=sys.stderr)
        return 2
    extra = np.eye(4)
    if a.trans:
        extra[:3, 3] = [float(x) for x in a.trans.split(',')]

    scene = {'meta': {'generator': 'x3d_quick', 'axis': a.axis,
                      'axis_matrix': A.tolist(), 'axis_det': det,
                      'source': a.files},
             'meshes': {}, 'nodes': []}
    stats = []
    axis_hist = {}
    for f in a.files:
        stem = os.path.splitext(os.path.basename(f))[0]
        st = {}
        parts = parse(f, st)
        tot = 0
        for i, (npth, gname, M, V, F, color) in enumerate(parts):
            W = (M[:3, :3] @ V.T).T + M[:3, 3]          # metres, model->file world
            W = (A @ W.T).T + (A @ extra[:3, 3])          # axis conversion
            W = W * 1000.0                                # mm
            key = ('%s_%03d' % (stem, i)).lower()
            obj = os.path.join(OBJ_DIR, key + '.obj')
            binp = os.path.join(OBJ_DIR, key + '.bin')
            write_obj(obj, W, F)
            write_bin(binp, W, F)
            scene['meshes'][key] = {'obj': obj, 'bin': binp,
                                    'url': '/' + os.path.relpath(binp, ROOT).replace(os.sep, '/')}
            axis, channel, sub_axis, axis_path = classify_axis(npth)
            axis_hist[axis or '(none)'] = axis_hist.get(axis or '(none)', 0) + 1
            node = {'mesh': key, 'matrix': np.eye(4).tolist(),
                    'color': color, 'axis': axis, 'channel': channel,
                    'axis_path': axis_path,
                    'label': '%s %s' % (stem, npth)}
            if sub_axis:
                node['sub_axis'] = sub_axis
            scene['nodes'].append(node)
            tot += len(F)
        if parts:
            stats.append((stem, len(parts), tot))
        print('%-22s parts=%-4d tris=%-7d shapes=%d (use=%d, with_geom=%d, no_geom=%d, coord_use=%d, unresolved=%d)'
              % (stem, len(parts), tot, st.get('shapes', 0), st.get('shapes_use', 0),
                 st.get('shapes_geometry', 0), st.get('shapes_no_geometry', 0),
                 st.get('coord_use', 0), st.get('unresolved_use', 0)))
    print('axis 分类: %s' % ', '.join('%s=%d' % (k, axis_hist[k])
                                      for k in sorted(axis_hist, key=lambda x: (-axis_hist[x], x))))
    scene['meta']['axis_stats'] = axis_hist
    with open(a.out, 'w', encoding='utf-8') as fh:
        json.dump(scene, fh)
    print('scene ->', a.out)
    return 0


if __name__ == '__main__':
    main()
