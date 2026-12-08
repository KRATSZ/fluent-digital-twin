# -*- coding: utf-8 -*-
"""P2-4 support: stale TemplateID lookups and duplicate-InternalID collisions.

Two distinct hazards in `Arrangement/TemplateID` -> `ArrangementTemplate`:

1. stale id: the workspace points at an InternalID the component no longer has
   (component re-saved) -> resolved by site-guid signature (worktable.py:803).
2. duplicated id: one component contains several ArrangementTemplate elements
   with the *same* InternalID but different geometry (38 components / 40 groups
   / 228 extra elements store-wide).  ``Component.arrangements`` is keyed by
   InternalID, so the last element wins.  This script counts how often a
   workspace actually hits such an id, per workspace and for the three shipped
   products.

    python probe\fixplacement_stale.py
"""
import glob
import json
import os
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                'servers', 'fluent-mcp'))
from core import worktable as wt  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'out')


def dup_index(st):
    """component guid -> {internal_id: n_elements} for ids that occur >1 time."""
    idx = {}
    for p in sorted(glob.glob(os.path.join(st.root, 'Components', '*.xcmp'))):
        root = ET.parse(p).getroot()
        payload = wt.child(root, 'Payload')
        pdata = wt.child(payload, 'PayloadData') or wt.child(root, 'PayloadData')
        clt = wt.child(wt.child(pdata, 'WorktableComponent'), 'CarrierOrLabwareTemplate')
        if clt is None:
            continue
        guid = (wt.text(clt, 'GUID') or os.path.basename(p)[:-5]).lower()
        by = {}
        for at in wt.children(wt.child(clt, 'Arrangements'), 'ArrangementTemplate'):
            iid = (wt.text(at, 'InternalID') or '').lower()
            by[iid] = by.get(iid, 0) + 1
        d = {k: v for k, v in by.items() if v > 1}
        if d:
            idx[guid] = d
    return idx


def containers(el, cg=''):
    """Yield (component_guid, Arrangement element) pairs, tracking the owner."""
    for e in el:
        t = wt.tag(e)
        if t in ('Frame', 'ConnectedComponent'):
            cg2 = (wt.text(e, 'CarrierOrLabwareTemplateGUID') or '').lower() or cg
            yield from containers(e, cg2)
        elif t == 'Arrangement':
            yield cg, e
            yield from containers(e, cg)
        else:
            yield from containers(e, cg)


def scan_workspace(path, dup):
    root = ET.parse(path).getroot()
    n_arr = 0
    hits = {}
    for cg, arr in containers(root):
        tid = (wt.text(arr, 'TemplateID') or '').lower()
        if not tid:
            continue
        n_arr += 1
        d = dup.get(cg)
        if d and tid in d:
            key = cg + '/' + tid
            hits[key] = hits.get(key, 0) + 1
    return n_arr, hits


def product_scan(path, dup):
    with open(path, encoding='utf-8') as f:
        d = json.load(f)
    hits = 0
    details = []
    matched_by = {}

    def visit(node, parent_component=None):
        nonlocal hits
        ev = (node.get('evidence') or {}).get('position') or ''
        if 'matched by ' in ev:
            k = ev.split('matched by ')[1].split(')')[0]
            matched_by[k] = matched_by.get(k, 0) + 1
        if node.get('kind') == 'site':
            owner = parent_component or (NODE_COMPONENT.get(node.get('parent_uid')))
            tid = (node.get('arrangement_id') or '').lower()
            if owner and tid and dup.get(owner) and tid in dup[owner]:
                hits += 1
                details.append({'uid': node['uid'], 'component': owner, 'template_id': tid,
                                'candidates': dup[owner][tid]})
        comp_here = node.get('template_guid') if node.get('kind') in ('component',
                                                                     'worktable',
                                                                     'component_candidate') else None
        if node.get('component_guid') and node.get('kind') in ('component', 'worktable'):
            comp_here = node['component_guid']
        for c in node.get('children') or []:
            visit(c, comp_here)
    NODE_COMPONENT = {}
    stack = list(d['worktables'])
    while stack:
        n = stack.pop()
        if n.get('kind') in ('component', 'worktable') and n.get('component_guid'):
            NODE_COMPONENT[n['uid']] = n['component_guid'].lower()
        stack.extend(n.get('children') or [])
    for n in d['worktables']:
        visit(n, None)
    return {'dup_id_sites': hits, 'details': details[:5],
            'arrangement_match_by': matched_by}


def main():
    st = wt.store()
    dup = dup_index(st)
    print('components with duplicated InternalID: %d  (groups %d)'
          % (len(dup), sum(len(v) for v in dup.values())))
    rows = []
    total = 0
    for p in sorted(glob.glob(os.path.join(st.root, 'Workspaces', '*.xwsp'))):
        n_arr, hits = scan_workspace(p, dup)
        total += sum(hits.values())
        if hits:
            rows.append({'file': os.path.basename(p), 'arrangements': n_arr,
                         'hits': hits})
    print('workspaces hitting a duplicated InternalID: %d / 118' % len(rows))
    print('total hit arrangements: %d' % total)
    for r in rows[:6]:
        print('  %s arrangements=%d hits=%s' % (r['file'], r['arrangements'], r['hits']))
    prod = {}
    for name in ('wt_tree', 'wt_full', 'wt_gv'):
        p = os.path.join(OUT, name + '.json')
        if os.path.exists(p):
            prod[name] = product_scan(p, dup)
    print(json.dumps(prod, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
