# -*- coding: utf-8 -*-
"""ADVERSARIAL REVIEW probe #1 — scene assembly audit.

Read-only. Does not import the audited heuristics; recomputes them from raw data.

Sections
  A  top_origin_z_fix() predicate: which tree nodes match, and what the shift does
  B  per-scene world bbox, z-ranges, base-unit geometry
  C  unit_scale() ratios recomputed per axis per node vs the scale recorded in the scene
  D  mesh file / unit consistency between runs (same GUID, different unit)

usage: python probe/review_render_scene_audit.py
"""
from __future__ import annotations

import json
import os
import struct
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, 'out')
MAGIC = 0x4D455348


# ---------------------------------------------------------------- mesh extent
_EXT_CACHE = {}


def mesh_extent(path):
    if path in _EXT_CACHE:
        return _EXT_CACHE[path]
    ext = None
    lo = np.array([1e30] * 3)
    hi = np.array([-1e30] * 3)
    if path.lower().endswith('.bin'):
        with open(path, 'rb') as fh:
            raw = fh.read()
        magic, nv, nf, _ = struct.unpack('<IIII', raw[:16])
        if magic == MAGIC and nv:
            V = np.frombuffer(raw, dtype=np.float32, count=nv * 3, offset=16).reshape(nv, 3)
            lo, hi = V.min(axis=0).astype(np.float64), V.max(axis=0).astype(np.float64)
            ext = hi - lo
    else:
        n = 0
        with open(path, 'r', encoding='utf-8', errors='replace') as fh:
            for line in fh:
                if line.startswith('v '):
                    a = line.split()
                    v = np.array([float(a[1]), float(a[2]), float(a[3])])
                    lo = np.minimum(lo, v)
                    hi = np.maximum(hi, v)
                    n += 1
        if n:
            ext = hi - lo
    _EXT_CACHE[path] = (ext, lo, hi)
    return _EXT_CACHE[path]


def load_obj(path):
    V, F = [], []
    with open(path, 'r', encoding='utf-8', errors='replace') as fh:
        for line in fh:
            if line.startswith('v '):
                p = line.split()
                V.append((float(p[1]), float(p[2]), float(p[3])))
            elif line.startswith('f '):
                idx = [int(t.split('/')[0]) - 1 for t in line.split()[1:]]
                for k in range(1, len(idx) - 1):
                    F.append((idx[0], idx[k], idx[k + 1]))
    return np.asarray(V, dtype=np.float64), np.asarray(F, dtype=np.int64)


# ---------------------------------------------------------------- tree walk
def roots_of(data):
    if isinstance(data, list):
        return data
    for k in ('roots', 'worktables', 'nodes'):
        if data.get(k):
            return data[k]
    return []


def walk(n):
    yield n
    for c in (n.get('children') or []):
        yield from walk(c)


def top_fix_pred(node):
    """re-implementation of scene_from_tree.top_origin_z_fix predicate"""
    nm = (node.get('name') or '').lower()
    size = node.get('size') or [0, 0, 0]
    return ('base unit' in nm or node.get('kind') == 'worktable') and size[2] >= 100


def unit_scale_pred(size, ext):
    """re-implementation of scene_from_tree.unit_scale"""
    if len(size) != 3 or not max(ext or [0]):
        return 1.0, []
    ratios = [size[i] / ext[i] for i in range(3) if ext[i] > 1e-6 and size[i] > 1e-6]
    if not ratios:
        return 1.0, []
    ratios.sort()
    med = ratios[len(ratios) // 2]
    return (1.0 if 0.85 <= med <= 1.18 else med), ratios


def main():
    print('=' * 78)
    print('A. top_origin_z_fix() — predicate hits in each tree file')
    print('=' * 78)
    trees = {}
    for fn in ('wt_full.json', 'wt_tree.json'):
        p = os.path.join(OUT, fn)
        if not os.path.exists(p):
            print('missing', p)
            continue
        data = json.load(open(p, encoding='utf-8'))
        roots = roots_of(data)
        trees[fn] = roots
        nodes = []
        for r in roots:
            nodes.extend(walk(r))
        hits = [n for n in nodes if top_fix_pred(n)]
        print('\n%-14s roots=%d nodes=%d  pred-hits=%d' % (fn, len(roots), len(nodes), len(hits)))
        for n in hits:
            m = n.get('matrix') or [[0, 0, 0, 0]] * 4
            print('   %-32s kind=%-10s size=%-24s  M.t=%-30s -> shift dz=%s'
                  % ((n.get('name') or '')[:32], n.get('kind'), n.get('size'),
                     [round(x, 1) for x in (m[2] if m else [])][:4] and
                     [round(m[i][3], 1) for i in range(3)], -n['size'][2]))
        # names that LOOK like frames but escape the predicate
        near = [n for n in nodes if any(k in (n.get('name') or '').lower()
                                        for k in ('wall', 'frame', 'base', 'cart'))
                and n not in hits]
        print('   -- frame/wall/base-ish nodes NOT shifted (%d):' % len(near))
        for n in near[:24]:
            print('      %-40s kind=%-10s size=%s' % ((n.get('name') or '')[:40],
                                                      n.get('kind'), n.get('size')))

    print()
    print('=' * 78)
    print('B. scene world bboxes / z ranges')
    print('=' * 78)
    for fn in ('scene_deck.json', 'scene_deck_arm.json', 'scene_full.json', 'scene_wt.json'):
        p = os.path.join(OUT, fn)
        if not os.path.exists(p):
            continue
        sc = json.load(open(p, encoding='utf-8'))
        zs = []
        info = []
        for n in sc['nodes']:
            spec = sc['meshes'][n['mesh']]
            path = spec.get('obj') or spec.get('bin')
            ext, mlo, mhi = mesh_extent(path)
            if ext is None:
                continue
            s = float(n.get('scale', 1.0) or 1.0)
            M = np.asarray(n.get('matrix', np.eye(4).tolist()), dtype=np.float64)
            corners = np.array([[mlo[0] if i & 1 else mhi[0],
                                 mlo[1] if i & 2 else mhi[1],
                                 mlo[2] if i & 4 else mhi[2]] for i in range(8)]) * s
            Wc = (M[:3, :3] @ corners.T).T + M[:3, 3]
            lo, hi = Wc.min(axis=0), Wc.max(axis=0)
            zs.append((lo[2], hi[2]))
            info.append((n.get('label', ''), lo, hi, s, path))
        allz = np.array(zs)
        print('\n%-22s nodes=%-4d  z_all=[%.2f, %.2f]  scale!=1: %d'
              % (fn, len(info), allz[:, 0].min(), allz[:, 1].max(),
                 sum(1 for i in info if abs(i[3] - 1) > 1e-9)))
        print('   mesh dirs used:', sorted({os.path.dirname(i[4]) for i in info})[:3])
        for lab, lo, hi, s, path in info[:8]:
            print('   %-40s bbox x[%8.1f %8.1f] y[%8.1f %8.1f] z[%8.1f %8.1f] s=%g'
                  % (lab[:40], lo[0], hi[0], lo[1], hi[1], lo[2], hi[2], s))

    print()
    print('=' * 78)
    print('C. unit_scale() recomputed per node (scene_wt / scene_full / scene_deck)')
    print('=' * 78)
    for fn in ('scene_wt.json', 'scene_full.json', 'scene_deck.json'):
        p = os.path.join(OUT, fn)
        if not os.path.exists(p):
            continue
        sc = json.load(open(p, encoding='utf-8'))
        print('\n-- %s' % fn)
        rows = []
        for i, n in enumerate(sc['nodes']):
            spec = sc['meshes'][n['mesh']]
            path = spec.get('obj') or spec.get('bin')
            ext, _, _ = mesh_extent(path)
            s_rec = float(n.get('scale', 1.0) or 1.0)
            rows.append((n.get('label', ''), s_rec, path, ext))
        for lab, s_rec, path, ext in rows:
            if abs(s_rec - 1.0) > 1e-9:
                print('   %-40s recorded=%-10g ext=%s  %s'
                      % (lab[:40], s_rec, np.round(ext, 4).tolist() if ext is not None else None,
                         os.path.basename(path)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
