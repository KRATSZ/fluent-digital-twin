# -*- coding: utf-8 -*-
"""out/wt_tree.json  ->  scene JSON for tools/render.py (and later the WebGL viewer).

Resolves every node's mesh GUID to an OBJ on disk:
    1) assets/meshes/<guid>.obj    (decoded by mesh-lib, 按 __file__ 推算)
    2) $MESH_CLEAN_DIR/<guid>.obj  (开发期临时目录，可选；默认不设 = 不参与)
    3) assets/meshes/<guid>.bin    (mesh-lib binary)

Colour is derived from the functional group / name so the picture is readable
(the software palette is grey on grey; we keep the same lightness range).

usage:
  python tools/scene_from_tree.py out/wt_tree.json out/scene_wt.json [--color-mode group|mono]
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
from core import paths  # noqa: E402

ASSETS = paths.assets_dir(must_exist=False)
#: 开发期临时 OBJ 目录（环境变量 MESH_CLEAN_DIR）——纯兜底，默认 None
CLEAN = paths.mesh_clean_dir(must_exist=False)

# 调色板按软件 Worktable 面板的亮度分布标定（见 tools/color_parity.py）：
# 面板里载体 ~100/255、台面段 ~140、孔板/枪头盒 ~225，层次跨度大；
# 早期版本全挤在 150 附近，std 只有 15，看起来"一片灰"。
GROUP_COLOR = {
    'base unit': [0.72, 0.72, 0.73],
    'deck extension': [0.68, 0.68, 0.70],
    'deck segment': [0.60, 0.61, 0.63],
    'grid segment': [0.50, 0.51, 0.53],
    'runner': [0.38, 0.40, 0.43],
    'nest': [0.52, 0.53, 0.55],
    'hotel': [0.32, 0.34, 0.37],
    'microplate': [0.90, 0.90, 0.92],
    'tube': [0.90, 0.82, 0.62],
    'trough': [0.55, 0.76, 0.64],
    'diti': [0.93, 0.88, 0.58],
    'wash and waste': [0.46, 0.53, 0.58],
}
DEFAULT_COLOR = [0.54, 0.55, 0.58]


def web_url(path):
    """absolute disk path -> URL path served from the project root"""
    try:
        rel = os.path.relpath(path, HERE).replace(os.sep, '/')
    except ValueError:
        return None
    return '/' + rel if not rel.startswith('..') else None


def find_mesh(guid, name):
    if not guid:
        return None
    g = guid.lower()
    for d in (os.path.join(ASSETS, 'meshes'), CLEAN):
        if not d:
            continue
        p = os.path.join(d, g + '.obj')
        if os.path.exists(p):
            return {'obj': p}
        p = os.path.join(d, g + '.bin')
        if os.path.exists(p):
            return {'bin': p}
    return None


_MESH_EXT = {}
HIDE = []  # label substrings to skip (set from CLI)


def mesh_extent(path):
    """bbox extent of an OBJ or a meshbin .bin (cached)."""
    key = path
    if key in _MESH_EXT:
        return _MESH_EXT[key]
    ext = [0.0, 0.0, 0.0]
    if path.lower().endswith('.bin'):
        import struct
        with open(path, 'rb') as fh:
            raw = fh.read()
        magic, nv, nf, _ = struct.unpack('<IIII', raw[:16])
        if magic == 0x4D455348 and nv:
            import numpy as np
            V = np.frombuffer(raw, dtype=np.float32, count=nv * 3, offset=16).reshape(nv, 3)
            ext = [float(x) for x in (V.max(axis=0) - V.min(axis=0))]
    else:
        lo = [1e30] * 3
        hi = [-1e30] * 3
        n = 0
        with open(path, 'r', encoding='utf-8', errors='replace') as fh:
            for line in fh:
                if line.startswith('v '):
                    a = line.split()
                    for i in range(3):
                        v = float(a[i + 1])
                        if v < lo[i]:
                            lo[i] = v
                        if v > hi[i]:
                            hi[i] = v
                    n += 1
        ext = [hi[i] - lo[i] for i in range(3)] if n else [0.0, 0.0, 0.0]
    _MESH_EXT[key] = ext
    return ext


UNIT_FACTORS = (1000.0, 0.001, 25.4, 1.0 / 25.4)
PERM_XY = [[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]]   # Rz(90), det = +1


def _match_extents(ext, size):
    """median ratio over the axes where both are non-degenerate"""
    r = [size[i] / ext[i] for i in range(3) if ext[i] > 1e-6 and size[i] > 1e-6]
    if not r:
        return None
    r.sort()
    return r[len(r) // 2]


def unit_scale(node, mesh_spec):
    """Decide how to fit a decoded mesh onto its declared component envelope.

    Returns (scale, perm, note).

    Only *unit conversions* and a single 90-degree axis swap are ever applied;
    anything else is left untouched (and reported) instead of being stretched.
    The previous version rescaled on any two-axis mismatch, which silently
    shrank meshes like QC_MCA96 Teach Tool by 25x.
    """
    path = mesh_spec.get('obj') or mesh_spec.get('bin')
    size = node.get('size') or []
    if not path or len(size) != 3:
        return 1.0, None, 'no-size'
    ext = mesh_extent(path)
    if not max(ext or [0]):
        return 1.0, None, 'empty-mesh'

    med = _match_extents(ext, size)
    if med is None:
        return 1.0, None, 'degenerate'
    if 0.85 <= med <= 1.18:
        return 1.0, None, 'ok'
    for f in UNIT_FACTORS:
        if abs(med / f - 1.0) <= 0.06:
            return f, None, 'unit x%g' % f

    # axis permutation? compare sorted extents
    se, ss = sorted(ext), sorted(size)
    med_sorted = _match_extents(se, ss)
    if med_sorted is not None and abs(med_sorted - 1.0) <= 0.18:
        if abs(med - med_sorted) > 0.15:
            return 1.0, PERM_XY, 'axis xy swapped'
    return 1.0, None, 'mismatch(med=%.3f) left unscaled' % med


def pick_color(node, mode='group'):
    if mode == 'mono':
        return DEFAULT_COLOR
    fg = (node.get('functional_group') or '').lower()
    nm = (node.get('name') or '').lower()
    for k, c in GROUP_COLOR.items():
        if k in fg or k in nm:
            return c
    return DEFAULT_COLOR


def root_render_offset(node):
    """Some Tecan meshes put their origin at the top face instead of the bottom.

    Evidence (probe/FINDINGS_worktable_placement.md, REVIEW_placement.md P1-3):
    the 1080 Base Unit frame mesh occupies z 0..+137 in its own file, while every
    wall/side site of the same component sits at z = -137, i.e. the frame has to
    hang *below* the deck plane (deck = z 0).  We derive the shift from the data:
    if min(child site z) == -size_z the mesh is top-origin.

    worktable.py is being extended with an explicit `render_offset` field; when it
    is present we use it verbatim.
    """
    if node.get('render_offset'):
        return [float(v) for v in node['render_offset']]
    if node.get('kind') != 'worktable':
        return [0.0, 0.0, 0.0]
    size = node.get('size') or [0, 0, 0]
    kids = node.get('children') or []
    zs = [(c.get('local_pos') or [0, 0, 0])[2] for c in kids]
    if zs and size[2] > 0 and abs(min(zs) + size[2]) <= 5.0:
        return [0.0, 0.0, -float(size[2])]
    return [0.0, 0.0, 0.0]


def apply_offset(M, off):
    if not any(off):
        return M
    M = [row[:] for row in M]
    for i in range(3):
        M[i][3] = M[i][3] + off[i]
    return M


def _part_colors(guid):
    """按**部件**取三角色段：[[tri_start, tri_count, r, g, b], ...]。

    数据由 `tools/mesh_part_colors.py` 生成（`.xmsh` 的 parts[] 三角范围
    + `mesh_colors.json` 同 index 的 diffuse 色）。没有该文件时返回 None，
    viewer 会退回"一网格一色"的老行为。
    """
    global _PARTS
    try:
        _PARTS
    except NameError:
        _PARTS = None
    if _PARTS is None:
        p = os.path.join(HERE, 'assets', 'meshes', '_parts.json')
        _PARTS = json.load(open(p, encoding='utf-8')) if os.path.exists(p) else {}
    return _PARTS.get((guid or '').lower())


def load_colors():
    """读 `out/mesh_colors.json`，给每个 guid 取**出现最多的不透明色**当主色。

    颜色来自软件自己的 Mesh3D -> Material3D -> Color（见 tools/mesh_colors.py）。
    """
    p = os.path.join(HERE, 'out', 'mesh_colors.json')
    if not os.path.exists(p):
        return {}
    try:
        data = json.load(open(p, encoding='utf-8'))
    except Exception:
        return {}
    out = {}
    for f in data:
        cnt, cnt_all = {}, {}
        for m in f.get('meshes') or []:
            c = (m.get('materials') or {}).get('diffuse')
            if not c or c[0] == 0:          # alpha=0 视为未设置
                continue
            t = tuple(c[1:])
            cnt_all[t] = cnt_all.get(t, 0) + 1
            if max(t) < 40:                 # 近黑多半是阴影/内腔，不该当主色
                continue
            cnt[t] = cnt.get(t, 0) + 1
        src = cnt or cnt_all
        if src:
            rgb = max(src.items(), key=lambda kv: kv[1])[0]
            out[f['file'].lower()] = [round(v / 255.0, 4) for v in rgb]
    return out


COLORS = {}
MODE = 'group'      # group（默认，标定过） | material（软件材质色）


def walk(node, scene, missing, depth=0):
    M = node.get('matrix')
    if M is None:
        return
    label = node.get('name') or ''
    if HIDE and any(h.lower() in label.lower() for h in HIDE):
        return  # whole subtree, not just this node
    if not COLORS:
        COLORS.update(load_colors())
    off = root_render_offset(node)
    M = apply_offset(M, off)
    mesh_spec = find_mesh(node.get('mesh_guid'), node.get('name'))
    if mesh_spec:
        key = node.get('mesh_guid', '').lower()
        if key not in scene['meshes']:
            spec = dict(mesh_spec)
            b = spec.get('bin') or (spec.get('obj') or '')[:-4] + '.bin'
            spec['url'] = web_url(b) if b and os.path.exists(b) else web_url(spec.get('obj') or '')
            # P1：带上**按部件**的三角色段，viewer 用 geometry.addGroup 逐段上色。
            # 没有它，一个网格只能有一个颜色 —— 吸头盒的黄和槽的绿会被平均成灰。
            # 注意用 **bin 的 guid**（= 网格文件 guid）而不是 node 的 mesh_guid：
            # 后者是实例级的，和 `_parts.json` 的键对不上。
            pcs = _part_colors(os.path.basename(b).replace('.bin', '')) if b else None
            if pcs:
                spec['parts'] = pcs
            scene['meshes'][key] = spec
        s, perm, note = unit_scale(node, mesh_spec)
        Mn = M
        if perm is not None:
            Mn = [[sum(M[i][k] * perm[k][j] for k in range(3)) if j < 3 else M[i][3]
                   for j in range(4)] for i in range(4)]
            Mn = [[Mn[i][j] if j < 3 else M[i][3] for j in range(4)] for i in range(4)]
            Mn[3] = M[3][:]
        _col = COLORS.get(key)
        # 注意：字典字面量里**后写的键胜出**。第 93 轮我把 mesh_colors 的颜色写在
        # pick_color() 之前，被后者覆盖，等于没生效（第 100 轮才发现）。
        # 现在：有真实材质色就用它，否则退回按功能组标定的调色板。
        scene['nodes'].append({
            'mesh': key,
            'matrix': Mn,
            'scale': round(s, 9),
            'fit_note': note,
            'render_offset': off if any(off) else None,
            # 默认用按功能组标定的调色板（`--color-mode group`，与面板亮度分布对齐）；
            # `--color-mode material` 才用软件材质色。实测材料色反而更差：
            # 很多网格的"出现最多的不透明色"是纯黑，板子会整块变黑（见 docs/27 §颜色）。
            'color': (_col if (MODE == 'material' and _col) else pick_color(node)),
            'color_src': 'material' if (MODE == 'material' and _col) else 'group',
            'label': node.get('name') or '',
            'uid': node.get('uid') or '',
            # 参数化替代几何（不是软件本体网格）：MCA96 枪头盒这类组件模板在软件里
            # 只有贴图、没有网格，网格是 tools/make_proxy_mesh.py 按 .xcmp 尺寸生成的。
            # 前端当普通网格渲染即可，但这个标记必须传下去，别让人以为这是原厂几何。
            'proxy': bool(node.get('proxy')),
            'proxy_reason': node.get('proxy_reason') or None,
        })
    elif node.get('mesh_guid'):
        missing.add((node.get('mesh_guid', '').lower(), node.get('name') or '', node.get('mesh_name') or ''))
    for ch in node.get('children') or []:
        walk(ch, scene, missing, depth + 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('tree')
    ap.add_argument('out')
    ap.add_argument('--color-mode', default='group', choices=['group', 'mono', 'material'])
    ap.add_argument('--hide', default='', help='comma separated label substrings to skip')
    a = ap.parse_args()

    global HIDE
    HIDE = [x.strip() for x in (a.hide or '').split(',') if x.strip()]
    with open(a.tree, 'r', encoding='utf-8') as fh:
        data = json.load(fh)

    if isinstance(data, list):
        roots = data
    elif isinstance(data, dict):
        roots = data.get('roots')
        if not roots and 'worktables' in data:
            roots = list(data['worktables'])
        if not roots:
            roots = data.get('nodes')
    else:
        roots = None
    if not roots:
        raise SystemExit('no roots in %s' % a.tree)
    global MODE
    MODE = a.color_mode
    scene = {'meta': {'generator': 'scene_from_tree', 'source': a.tree,
                      'unit': 'mm', 'up': 'Z'}, 'meshes': {}, 'nodes': []}
    missing = set()
    for r in roots:
        walk(r, scene, missing)
    with open(a.out, 'w', encoding='utf-8') as fh:
        json.dump(scene, fh)
    notes = {}
    for n in scene['nodes']:
        notes[n.get('fit_note', '?')] = notes.get(n.get('fit_note', '?'), 0) + 1
    print('nodes=%d meshes=%d missing_mesh=%d -> %s'
          % (len(scene['nodes']), len(scene['meshes']), len(missing), a.out))
    print('fit notes: %s' % notes)
    for g, n, mn in sorted(missing)[:20]:
        print('  missing mesh %s  %s (%s)' % (g, n, mn))


if __name__ == '__main__':
    main()
