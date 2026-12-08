# -*- coding: utf-8 -*-
"""Axis-wise sanity check: decoded mesh extents vs declared component Dimension.

The previous version compared only `max(ext)/max(size)` on the obsolete
mesh_clean3 scratch set, which cannot see an axis swap or a single-axis error
(see probe/REVIEW_placement.md P1-2 / P1-6).  This one:

  * reads the same mesh library the renderer uses (assets/meshes first)
  * compares all three axes after allowing one 90-degree XY swap
  * reports the worst axis deviation per node and buckets the population
  * **classifies** every over-tolerance node (第 39 轮新增，见 docs/39):
        `ok`        逐轴都在 2% 内
        `unit`      存在一个**统一的**单位因子（1 / 1000 / 0.001 / 25.4 / 1/25.4）
                    让三轴同时落进 2% —— 这是"网格单位写错"，可以用数据修
        `axis`      只有再加一次 90° XY 换轴才能落进 2% —— 这是换轴，可以用数据修
        `envelope`  单轴比值彼此不一致（例如只有 X 差 4.2 倍、Y 差 1.0 倍），
                    既不是单位也不是换轴：网格画的是**另一个口径**（子装配/翻边/
                    带盖/不含内胆…）。这种**不许缩放**，否则等于把网格拉变形。
                    tools/scene_from_tree.py 的 `unit_scale()` 对它们保持
                    `mismatch(... left unscaled)`，清单见 docs/39_model_fidelity.md。

usage: python tools/check_bounds.py [out/wt_full.json]
"""
import json
import os
import struct
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
from core import paths  # noqa: E402

ASSETS = paths.meshes_assets_dir(must_exist=False)
#: 开发期临时 OBJ 目录（环境变量 MESH_CLEAN_DIR）——**纯兜底**，通常为 None：
#: assets/meshes 已经包含 mesh_clean3 的全部 GUID（317 ⊃ 315），这里只为兼容旧流程。
CLEAN = paths.mesh_clean_dir(must_exist=False)

_CACHE = {}


def mesh_extent(path):
    if path in _CACHE:
        return _CACHE[path]
    ext = None
    if path.lower().endswith('.bin'):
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
                        lo[i] = min(lo[i], v)
                        hi[i] = max(hi[i], v)
                    n += 1
        ext = [hi[i] - lo[i] for i in range(3)] if n else None
    _CACHE[path] = ext
    return ext


def find_mesh(guid):
    if not guid:
        return None
    g = guid.lower()
    for d in (ASSETS, CLEAN):
        if not d:
            continue
        for ext in ('.bin', '.obj'):
            p = os.path.join(d, g + ext)
            if os.path.exists(p):
                return p
    return None


UNIT_FACTORS = (1.0, 1000.0, 0.001, 25.4, 1.0 / 25.4)
UNIT_NAMES = {1.0: 'x1', 1000.0: 'x1000(m->mm)', 0.001: 'x0.001(mm->m)',
              25.4: 'x25.4(in->mm)', 1.0 / 25.4: 'x1/25.4(mm->in)'}
TOL = 0.02


def _axis_devs(ext, size, f, perm):
    """-> (max deviation, [per-axis deviation])"""
    devs = []
    for i in range(3):
        e = ext[perm[i]] * f
        s = size[i]
        if s <= 1e-6:
            devs.append(0.0 if e <= 1e-6 else 9.9)
            continue
        devs.append(abs(e / s - 1.0))
    return max(devs), devs


def axis_deviation(ext, size):
    """best of (unit factor, direct / XY-swapped) axis-wise relative deviation"""
    best = None
    for f in UNIT_FACTORS:
        for perm in ((0, 1, 2), (1, 0, 2)):
            d, devs = _axis_devs(ext, size, f, perm)
            if best is None or d < best[0]:
                best = (d, perm, f, devs)
    return best


def classify(ext, size, best):
    """-> (cause, 建议, 细节)

    `unit` / `axis` 是**可以用数据修**的两类；`envelope` 不许缩放，只能记录。
    """
    dev, perm, f, devs = best
    if dev <= TOL:
        return 'ok', '', {'axes': [round(v, 4) for v in devs]}
    # 1) 纯单位因子（不换轴）能否让三轴同时进 2%？
    for fa in UNIT_FACTORS:
        d1, devs1 = _axis_devs(ext, size, fa, (0, 1, 2))
        if fa != 1.0 and d1 <= TOL:
            return ('unit', 'scale %s' % UNIT_NAMES[fa],
                    {'axes': [round(v, 4) for v in devs1], 'factor': fa})
    # 2) 换轴后能否进 2%（含单位因子）
    for fa in UNIT_FACTORS:
        d2, devs2 = _axis_devs(ext, size, fa, (1, 0, 2))
        if d2 <= TOL and (fa != 1.0 or abs(ext[0] - ext[1]) > 1e-6):
            return ('axis', 'permute xy' + ('' if fa == 1.0 else ' + scale %s'
                                            % UNIT_NAMES[fa]),
                    {'axes': [round(v, 4) for v in devs2], 'factor': fa,
                     'perm': [1, 0, 2]})
    # 3) 单轴比值彼此不一致 -> 口径不同（子装配/翻边/带盖/不含内胆）
    ratios = [round(ext[i] / size[i], 4) if size[i] > 1e-6 else None for i in range(3)]
    return 'envelope', 'left unscaled', {'axes': [round(v, 4) for v in devs],
                                         'ratios': ratios}


def main(tree='out/wt_full.json'):
    d = json.load(open(os.path.join(HERE, tree), encoding='utf-8'))
    roots = d.get('worktables') or d.get('roots') or []
    rows = []

    def walk(n):
        p = find_mesh(n.get('mesh_guid'))
        size = n.get('size') or []
        if p and len(size) == 3:
            ext = mesh_extent(p)
            if ext and max(ext) > 0:
                r = axis_deviation(ext, size)
                if r:
                    cause, fix, detail = classify(ext, size, r)
                    rows.append((r[0], r[1], n.get('name'), [round(x, 2) for x in ext],
                                 size, r[2], cause, fix, detail,
                                 bool(n.get('proxy'))))
        for c in n.get('children') or []:
            walk(c)

    for r in roots:
        walk(r)

    rows.sort(reverse=True)
    total = len(rows)
    print('nodes checked: %d' % total)
    if total == 0:
        # 空树/读错文件时不能"通过"：一个节点都没量到，指标没有意义
        print('  !! 没有量到任何节点（空树或读错文件），判失败')
        return 1
    for lim in (0.02, 0.05, 0.10, 0.20):
        n = sum(1 for r in rows if r[0] <= lim)
        print('  axis deviation <= %4.0f%% : %d/%d (%.1f%%)'
              % (lim * 100, n, total, 100.0 * n / max(total, 1)))
    over = [r for r in rows if r[0] > TOL]
    by_cause = {}
    for r in over:
        by_cause[r[6]] = by_cause.get(r[6], 0) + 1
    print('  超差 %d 个的根因分类：%s'
          % (len(over), ', '.join('%s=%d' % kv for kv in sorted(by_cause.items())) or '（无）'))
    if over:
        print('  逐轴比值（网格/声明）—— 比值三轴不一致 = 口径不同，**不许缩放**：')
        print('  %-34s %-22s %-24s %-8s %-24s %s'
              % ('instance', 'declared size', 'mesh bbox', 'dev', 'per-axis ratio', 'cause/fix'))
        for r in over:
            rat = r[8].get('ratios') or []
            print('  %-34s %-22s %-24s %5.1f%%  %-24s %s%s'
                  % ((r[2] or '')[:34], str([round(x, 2) for x in r[4]])[:22],
                     str(r[3])[:24], r[0] * 100,
                     str(rat)[:24], r[6], (' / ' + r[7]) if r[7] else ''))
    print('worst 12:')
    for r in rows[:12]:
        print('  dev=%5.1f%% perm=%s unit x%-6g %-36s mesh=%-22s size=%-22s'
              % (r[0] * 100, ''.join(str(x) for x in r[1]), r[5], (r[2] or '')[:36], r[3], r[4]))
    out = os.path.join(HERE, 'out', 'bounds_check.json')
    with open(out, 'w', encoding='utf-8') as fh:
        json.dump([dict(dev=r[0], perm=list(r[1]), name=r[2], mesh_ext=r[3], size=r[4],
                        unit_factor=r[5], cause=r[6], fix=r[7], detail=r[8], proxy=r[9])
                   for r in rows], fh, ensure_ascii=False, indent=1)
    print('-> %s' % out)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else 'out/wt_full.json'))
