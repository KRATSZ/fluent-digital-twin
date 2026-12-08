# -*- coding: utf-8 -*-
"""P1-5 (duplicate-InternalID) change list: pre-fix products vs post-fix products.

Compares the snapshot taken before the fix (``%TEMP%\\p15_pre\\wt_*.json``) with
the products on disk, and prints
  * node count / kind / bbox changes (expected: none)
  * every node whose matrix moved, with the mm delta and local_pos before/after
  * whether the *new* fields added by the P1-1/P1-3/P2 fixes stayed identical
    (`site_offset`, `render_offset`, `pos_source_class`, `mesh_origin_z`)

    python probe\\fixplacement_p15diff.py
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'out')
PRE = os.path.join(os.environ.get('TEMP', r'C:\temp'), 'p15_pre')
PRODUCTS = ('wt_tree', 'wt_full', 'wt_gv')
KEEP = ('site_offset', 'render_offset', 'pos_source_class', 'mesh_origin_z',
        'render_offset_basis', 'size', 'kind', 'name', 'template_guid')


def flat(nodes):
    out = {}

    def walk(n, _p):
        out[n['uid']] = n

    for r in nodes:
        stack = [r]
        while stack:
            n = stack.pop()
            out[n['uid']] = n
            stack.extend(n.get('children') or [])
    return out


def main():
    total_changed = 0
    for name in PRODUCTS:
        pre_p = os.path.join(PRE, name + '.json')
        post_p = os.path.join(OUT, name + '.json')
        if not (os.path.exists(pre_p) and os.path.exists(post_p)):
            print('%s: missing input (%s / %s)' % (name, pre_p, post_p))
            continue
        with open(pre_p, encoding='utf-8') as f:
            pre = json.load(f)
        with open(post_p, encoding='utf-8') as f:
            post = json.load(f)
        a, b = flat(pre['worktables']), flat(post['worktables'])
        stats_a, stats_b = pre['meta']['stats'], post['meta']['stats']
        print('== %s ==' % name)
        print('   nodes        : %d -> %d | kinds %s -> %s'
              % (stats_a['node_count'], stats_b['node_count'],
                 stats_a['by_kind'], stats_b['by_kind']))
        print('   sites        : %s -> %s | labware_names %d -> %d'
              % (stats_a['sites'], stats_b['sites'],
                 pre['meta']['labware_names'], post['meta']['labware_names']))
        print('   bbox         : %s -> %s'
              % (stats_a['bbox_mm'], stats_b['bbox_mm']))
        print('   uid set equal: %s (only_pre %s / only_post %s)'
              % (set(a) == set(b), sorted(set(a) - set(b))[:3],
                 sorted(set(b) - set(a))[:3]))
        moved = []
        field_drift = []
        for uid, na in a.items():
            nb = b.get(uid)
            if nb is None:
                continue
            d = max(abs(na['matrix'][r][c] - nb['matrix'][r][c])
                    for r in range(4) for c in range(4))
            if d > 1e-9:
                moved.append((d, uid, na, nb))
            for k in KEEP:
                if na.get(k) != nb.get(k):
                    field_drift.append((uid, k, na.get(k), nb.get(k)))
        moved.sort(reverse=True, key=lambda t: t[0])
        total_changed += len(moved)
        print('   moved nodes  : %d  (max %.6f mm)' % (len(moved), moved[0][0] if moved else 0.0))
        print('   %-46s %9s  %-24s -> %-24s' % ('uid', 'delta_mm', 'local_pos pre', 'local_pos post'))
        for d, uid, na, nb in moved:
            print('   %-46s %9.3f  %-24s -> %-24s  %s'
                  % (uid[-46:], d, na['local_pos'], nb['local_pos'],
                     na.get('name', '')[:34]))
        drift = [x for x in field_drift if x[1] != 'render_offset_basis']
        print('   new-field drift (site_offset/render_offset/pos_source_class/'
              'mesh_origin_z/size/kind/name/template_guid): %d' % len(drift))
        for uid, k, va, vb in drift[:6]:
            print('      %s %s %r -> %r' % (uid[-30:], k, va, vb))
        sel = [n for n in b.values() if n.get('arrangement_copy_selected') is not None]
        unres = [n for n in b.values() if n.get('arrangement_copy_unresolved')]
        print('   arrangement_copy_selected nodes: %d | unresolved: %d'
              % (len(sel), len(unres)))
        print('   store_statistics (copy counters): resolved=%s unresolved=%s ambiguous=%s'
              % (post['meta']['store_statistics'].get('arrangement_copy_resolved'),
                 post['meta']['store_statistics'].get('arrangement_copy_unresolved'),
                 post['meta']['store_statistics'].get('arrangement_ambiguous')))
        print()
    print('total moved nodes across the three products: %d' % total_changed)
    return 0


if __name__ == '__main__':
    sys.exit(main())
