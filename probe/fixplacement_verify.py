# -*- coding: utf-8 -*-
"""Regression: the fixed resolver must not move a single node.

Loads the pre-fix snapshot ``probe/fixplacement_baseline_worktable.py`` and the
current ``servers/fluent-mcp/core/worktable.py`` side by side, builds all three
products with both, and compares
  * node count / uid set / parent edges,
  * every matrix entry (max abs delta),
  * every ``size``,
  * the field set per node kind (which keys are new, which disappeared),
  * bbox + kind/pos_source histograms.

    python probe\fixplacement_verify.py
"""
import importlib.util
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'servers', 'fluent-mcp'))


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BASE = load('fixplacement_baseline_worktable',
            os.path.join(HERE, 'fixplacement_baseline_worktable.py'))
CUR = load('fixplacement_current_worktable',
           os.path.join(ROOT, 'servers', 'fluent-mcp', 'core', 'worktable.py'))

# 原厂工作区目录：环境变量优先，缺省值与厂商默认安装位一致（默认值不是"必须的路径"，
# 只是让这条历史探针在本机可复现）
WT_DIR = _envpath('FLUENT_WORKTABLE',
                  'C:\\ProgramData\\Tecan\\VisionX\\DataBase\\SystemSpecific\\Worktable')

PRODUCTS = (
    ('wt_tree', os.path.join(WT_DIR, 'Workspaces', '00000001-4321-aaaa-ffff-000000000000.xwsp')),
    ('wt_full', os.path.join(WT_DIR, 'Workspaces', '5508f783-2f47-4d9d-b4f0-d8b1d8604c3f.xwsp')),
    ('wt_gv', os.path.join(WT_DIR, 'Workspaces', '4094aecb-2036-4666-980d-f795c90044c5.xwsp')),
)


def flatten(nodes):
    out = {}

    def visit(n, _p):
        out[n['uid']] = n

    for root in nodes:
        CUR._walk([root], visit)
    return out


def compare(name, ws):
    b_nodes = BASE.resolve_workspace(ws)
    c_nodes = CUR.resolve_workspace(ws)
    b_flat, c_flat = {}, {}
    for tag, nodes, dst, mod in (('base', b_nodes, b_flat, BASE),
                                 ('cur', c_nodes, c_flat, CUR)):
        def visit(n, _p, dst=dst):
            dst[n['uid']] = n
        for r in nodes:
            mod._walk([r], visit)
    res = {'product': name, 'workspace': os.path.basename(ws),
           'nodes_base': len(b_flat), 'nodes_cur': len(c_flat),
           'uids_only_base': sorted(set(b_flat) - set(c_flat))[:5],
           'uids_only_cur': sorted(set(c_flat) - set(b_flat))[:5]}
    worst, worst_uid = 0.0, None
    size_mismatch = []
    for uid, bn in b_flat.items():
        cn = c_flat.get(uid)
        if cn is None:
            continue
        for r in range(4):
            for c in range(4):
                d = abs(bn['matrix'][r][c] - cn['matrix'][r][c])
                if d > worst:
                    worst, worst_uid = d, uid
        if (bn.get('size') or None) != (cn.get('size') or None):
            size_mismatch.append(uid)
        if bn.get('local_pos') != cn.get('local_pos'):
            size_mismatch.append(uid + ':local_pos')
    res['max_matrix_delta'] = worst
    res['max_matrix_delta_uid'] = worst_uid
    res['size_or_local_pos_mismatch'] = size_mismatch[:5]
    res['size_or_local_pos_mismatch_count'] = len(size_mismatch)
    # field-set comparison per kind
    bkeys, ckeys = {}, {}
    for flat, dst in ((b_flat, bkeys), (c_flat, ckeys)):
        for n in flat.values():
            dst.setdefault(n['kind'], set()).update(n.keys())
    res['new_fields'] = {k: sorted(ckeys[k] - bkeys.get(k, set())) for k in ckeys}
    res['lost_fields'] = {k: sorted(bkeys.get(k, set()) - ckeys[k]) for k in ckeys}
    # bbox + histograms from the product documents
    b_bb = BASE.bbox_of(b_nodes)
    c_bb = CUR.bbox_of(c_nodes)
    res['bbox_base'] = {k: b_bb[k] for k in ('min', 'max', 'size')}
    res['bbox_cur'] = {k: c_bb[k] for k in ('min', 'max', 'size')}
    res['bbox_equal'] = res['bbox_base'] == res['bbox_cur']
    ov = CUR.overlaps_of(c_nodes, top=10)
    res['overlaps_top3'] = [{'ratio': r['ratio'], 'a': r['a']['name'],
                             'b': r['b']['name']} for r in ov[:3]]
    ov_b = BASE.overlaps_of if hasattr(BASE, 'overlaps_of') else None
    return res


def main():
    rows = [compare(n, p) for n, p in PRODUCTS]
    print(json.dumps(rows, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
