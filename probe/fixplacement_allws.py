# -*- coding: utf-8 -*-
"""Whole-store regression after the P1/P2 fixes.

Expands all 118 workspaces with the fixed resolver and reports
  * failures / node totals (must stay 118 / 38795)
  * the new counters (position_stale_fallback, position_stale_tie,
    position_fallbacks_template/connector, arrangement_ambiguous)
  * how many workspaces actually exercise the stale-TemplateID path

    python probe\fixplacement_allws.py
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'servers', 'fluent-mcp'))
from core import worktable as wt  # noqa: E402


def main():
    st = wt.store()
    paths = sorted(wt.glob.glob(os.path.join(st.root, 'Workspaces', '*.xwsp')))
    total = 0
    failed = []
    pos_src = {}
    stale_ws = []
    arr_amb = 0
    for p in paths:
        st.statistics = {k: 0 for k in st.statistics}
        try:
            nodes = wt.resolve_workspace(p, st=st, include_shell=False)
        except Exception as e:  # noqa: BLE001
            failed.append((os.path.basename(p), repr(e)))
            continue
        stack = list(nodes)
        while stack:
            n = stack.pop()
            total += 1
            pos_src[n['pos_source']] = pos_src.get(n['pos_source'], 0) + 1
            stack.extend(n.get('children') or [])
        if st.statistics['position_stale_fallback'] or st.statistics['position_stale_tie']:
            stale_ws.append({'file': os.path.basename(p),
                             'stale_fallback': st.statistics['position_stale_fallback'],
                             'stale_tie': st.statistics['position_stale_tie']})
        arr_amb += st.statistics['arrangement_ambiguous']
    print(json.dumps({
        'workspaces': len(paths),
        'failed': failed,
        'nodes_total': total,
        'by_pos_source': pos_src,
        'workspaces_with_stale_fallback': len(stale_ws),
        'stale_examples': stale_ws[:8],
        'arrangement_ambiguous_sites_total': arr_amb,
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
