# -*- coding: utf-8 -*-
"""Where does the "6138 mesh references" figure come from? (P2-3, claim 4a)

FINDINGS §7.2 claimed "全库 6138 个引用全部命中 Meshes\\<guid>.xmsh".  The
review measured 499 WorktableMesh references inside Components/*.xcmp (246
distinct guids, 0 missing) and could not reproduce 6138.  This script enumerates
the candidate denominators over all 118 workspaces so the figure can be stated
with an explicit one.

    python probe\fixplacement_meshrefs.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                'servers', 'fluent-mcp'))
from core import worktable as wt  # noqa: E402


def main():
    st = wt.store()
    ws = sorted(wt.glob.glob(os.path.join(st.root, 'Workspaces', '*.xwsp')))
    tot_nodes = 0
    tot_comp_nodes = 0
    comp_with_mesh = 0
    comp_without_mesh = 0
    missing_files = 0
    distinct = set()
    per_ws = []
    failed = []
    for p in ws:
        try:
            nodes = wt.resolve_workspace(p, st=st, include_shell=False)
        except Exception as e:  # noqa: BLE001
            failed.append((os.path.basename(p), repr(e)))
            continue
        n_comp = n_mesh = 0

        def visit(n, _p, acc=None):
            pass

        stack = list(nodes)
        while stack:
            n = stack.pop()
            tot_nodes += 1
            if n['kind'] == 'component':
                n_comp += 1
                g = n.get('mesh_guid')
                if g:
                    n_mesh += 1
                    distinct.add(g.lower())
                    if not st.mesh_path(g):
                        missing_files += 1
            stack.extend(n.get('children') or [])
        tot_comp_nodes += n_comp
        comp_with_mesh += n_mesh
        per_ws.append({'file': os.path.basename(p), 'component_nodes': n_comp,
                       'with_mesh': n_mesh})
    print(json.dumps({
        'workspaces': len(ws),
        'workspaces_failed': failed,
        'nodes_total': tot_nodes,
        'component_nodes_total': tot_comp_nodes,
        'component_nodes_with_mesh': comp_with_mesh,
        'component_nodes_without_mesh': tot_comp_nodes - comp_with_mesh,
        'distinct_mesh_guid': len(distinct),
        'missing_xmsh': missing_files,
    }, ensure_ascii=False, indent=1))
    hist = {}
    for r in per_ws:
        hist[r['with_mesh']] = hist.get(r['with_mesh'], 0) + 1
    print('per-workspace with_mesh histogram:', dict(sorted(hist.items())))
    return 0


if __name__ == '__main__':
    sys.exit(main())
