# -*- coding: utf-8 -*-
"""Impact of the duplicate-InternalID collapse on the three shipped products.

A component may contain several ``ArrangementTemplate`` elements with the same
``InternalID`` but different ``PositionInParent`` / site set (38 components, 40
groups, 228 extra elements store-wide).  ``Component.arrangements`` is a dict
keyed by InternalID, so only the last element survives and every site of that
arrangement inherits its origin.  The workspace itself references *both* site
templates, so the per-site "matching copy" is derivable.

This script measures, per product, how many site nodes are affected and how far
the current origin is from the per-site-matching copy's origin.  It does not
change any output -- it exists to size the decision (see FIX_placement.md §4).

    python probe\fixplacement_dupimpact.py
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


def copies(st):
    """component guid -> internal_id -> [ (position, sites_in, spacing, {key: site_guid}) ]"""
    out = {}
    for p in sorted(glob.glob(os.path.join(st.root, 'Components', '*.xcmp'))):
        root = ET.parse(p).getroot()
        payload = wt.child(root, 'Payload')
        pdata = wt.child(payload, 'PayloadData') or wt.child(root, 'PayloadData')
        clt = wt.child(wt.child(pdata, 'WorktableComponent'), 'CarrierOrLabwareTemplate')
        if clt is None:
            continue
        guid = (wt.text(clt, 'GUID') or os.path.basename(p)[:-5]).lower()
        name = wt.text(clt, 'Name') or wt.text(payload, 'ObjectName') or ''
        by = {}
        for at in wt.children(wt.child(clt, 'Arrangements'), 'ArrangementTemplate'):
            iid = (wt.text(at, 'InternalID') or '').lower()
            by.setdefault(iid, []).append({
                'name': name,
                'position': wt.vec3(wt.child(at, 'PositionInParent')),
                'sites_in': [int(wt.fnum(wt.text(at, 'SitesInX'), 1) or 1),
                             int(wt.fnum(wt.text(at, 'SitesInY'), 1) or 1),
                             int(wt.fnum(wt.text(at, 'SitesInZ'), 1) or 1)],
                'spacing': [wt.fnum(wt.text(at, 'SiteSpacingInX'), 0.0),
                            wt.fnum(wt.text(at, 'SiteSpacingInY'), 0.0),
                            wt.fnum(wt.text(at, 'SiteSpacingInZ'), 0.0)],
                'site_guids': {int(wt.fnum(wt.text(kv, 'Key'), 0) or 0):
                               (wt.text(kv, 'Value') or '').lower()
                               for kv in wt.children(wt.child(at, 'SiteTemplateIdentifiers'),
                                                     'KeyValueOfintguid')},
            })
        d = {k: v for k, v in by.items() if len(v) > 1}
        if d:
            out[guid] = d
    return out


def main():
    st = wt.store()
    cp = copies(st)
    print('components with duplicate InternalID : %d' % len(cp))
    print('groups                                : %d' % sum(len(v) for v in cp.values()))
    for gi, d in list(cp.items())[:3]:
        iid = list(d)[0]
        print('  %-44s %s copies=%d origins=%s'
              % (st.load_component(gi).name[:44], iid[:8], len(d[iid]),
                 [c['position'] for c in d[iid]][:4]))
    summary = {}
    for name in ('wt_tree', 'wt_full', 'wt_gv'):
        p = os.path.join(OUT, name + '.json')
        if not os.path.exists(p):
            continue
        with open(p, encoding='utf-8') as f:
            doc = json.load(f)
        affected = 0
        worst = 0.0
        worst_uid = None
        rows = []
        owner = {}

        def index(n):
            if n.get('kind') in ('component', 'worktable') and n.get('component_guid'):
                owner[n['uid']] = n['component_guid'].lower()
            for c in n.get('children') or []:
                index(c)
        for n in doc['worktables']:
            index(n)

        def walk(n, parent_comp=None):
            nonlocal affected, worst, worst_uid
            comp = parent_comp
            if n.get('kind') in ('component', 'worktable') and n.get('component_guid'):
                comp = n['component_guid'].lower()
            if n.get('kind') == 'site':
                gi = comp
                iid = (n.get('arrangement_id') or '').lower()
                if gi in cp and iid in cp[gi]:
                    cands = cp[gi][iid]
                    sg = (n.get('template_guid') or '').lower()
                    hit = None
                    for c in cands:
                        if sg in c['site_guids'].values():
                            hit = c
                            break
                    cur = n['local_pos']
                    if hit is not None:
                        ref = hit['position']
                        delta = max(abs(cur[i] - ref[i]) for i in range(3))
                    else:
                        delta = None
                    affected += 1
                    if delta and delta > worst:
                        worst, worst_uid = delta, n['uid']
                    if len(rows) < 6:
                        rows.append({'uid': n['uid'], 'name': n.get('name'),
                                     'current_local_pos': cur,
                                     'matching_copy_origin': (None if hit is None else list(ref)),
                                     'delta_mm': delta,
                                     'copies': len(cands)})
            for c in n.get('children') or []:
                walk(c, comp)
        for n in doc['worktables']:
            walk(n)
        summary[name] = {'site_nodes_on_duplicate_arrangements': affected,
                         'max_delta_mm': round(worst, 6), 'worst_uid': worst_uid,
                         'examples': rows}
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
