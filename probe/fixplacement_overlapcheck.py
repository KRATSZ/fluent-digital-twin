# -*- coding: utf-8 -*-
"""Cross-check the overlap numbers against the review report.

The review quotes three non-nested pairs.  Two of them reproduce exactly with
the shipped ``overlap`` subcommand (ancestor pairs excluded, site wireframes
excluded).  The third, ``MCA384 Adapter Nest[001]`` vs ``96 MCA96 Tips[001]``,
is an **ancestor/descendant** pair in the tree (the adapter nest holds the tip
box), so the strict filter drops it -- this script prints its ratio anyway so
the review's number has a home, plus the counts under each filter variant.

    python probe\fixplacement_overlapcheck.py
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'servers', 'fluent-mcp'))
from core import worktable as wt  # noqa: E402

OUT = os.path.join(ROOT, 'out')


def load(name):
    with open(os.path.join(OUT, name + '.json'), encoding='utf-8') as f:
        return json.load(f)['worktables']


def flat(nodes):
    out = []

    def visit(n, _p):
        out.append(n)

    wt._walk(nodes, visit)
    return out


def ratio(nodes, name_a, name_b):
    boxes = {}
    for n in flat(nodes):
        if n.get('name') in (name_a, name_b):
            bb = wt._node_aabb(n)
            if bb:
                boxes.setdefault(n['name'], []).append((n['uid'], bb))
    if name_a not in boxes or name_b not in boxes:
        return None
    (ua, (loa, hia)), (ub, (lob, hib)) = boxes[name_a][0], boxes[name_b][0]
    va = (hia[0] - loa[0]) * (hia[1] - loa[1]) * (hia[2] - loa[2])
    vb = (hib[0] - lob[0]) * (hib[1] - lob[1]) * (hib[2] - lob[2])
    inter = 1.0
    for i in range(3):
        d = min(hia[i], hib[i]) - max(loa[i], lob[i])
        if d <= 0:
            return {'ratio': 0.0, 'uids': [ua, ub], 'inter_mm3': 0.0}
        inter *= d
    nested = ua.startswith(ub + '/') or ub.startswith(ua + '/')
    return {'ratio': round(inter / min(va, vb), 4), 'inter_mm3': round(inter, 1),
            'uids': [ua, ub], 'ancestor_pair': nested,
            'box_a': [round(v, 3) for v in loa + hia],
            'box_b': [round(v, 3) for v in lob + hib]}


def main():
    for name in ('wt_tree', 'wt_full', 'wt_gv'):
        nodes = load(name)
        flat_nodes = flat(nodes)
        root = nodes[0]
        no_root = [{k: v for k, v in n.items() if k != 'children'} for n in flat_nodes[1:]]
        res = {
            'product': name,
            'nodes': len(flat_nodes),
            'pairs_non_nested': len(wt.overlaps_of(nodes, top=10 ** 6)),
            'pairs_nested_root_excluded': len(
                wt.overlaps_of(no_root, top=10 ** 6, include_nested=True)),
            'top1_non_nested': (wt.overlaps_of(nodes, top=1) or [None])[0],
        }
        if name == 'wt_tree':
            res['review_pair_MCA384_tips'] = ratio(
                nodes, 'MCA384 Adapter Nest[001]', '96 MCA96 Tips[001]')
        print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
