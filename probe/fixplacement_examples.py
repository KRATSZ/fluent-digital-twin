# -*- coding: utf-8 -*-
"""The two examples the lead asked about, spelled out (P1-5).

For `FrameSideWallLeft/Right` and `MCA Nest Base Segment`:
  * every duplicate group's copies (position / SitesIn / spacing / key->site guid)
  * every workspace site that belongs to the group: its BaseTemplateGuid, the
    copy it hits, the key used, and the local_pos **before** the fix (snapshot
    in %TEMP%\\p15_pre) vs **after** (product on disk).

    python probe\\fixplacement_examples.py
"""
import glob
import json
import os
import sys
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'servers', 'fluent-mcp'))
from core import worktable as wt  # noqa: E402

OUT = os.path.join(ROOT, 'out')
PRE = os.path.join(os.environ.get('TEMP', r'C:\temp'), 'p15_pre')
WANT = ('FrameSideWallLeft', 'FrameSideWallRight', 'MCA Nest Base Segment')


def copies_of(st, name):
    for p in sorted(glob.glob(os.path.join(st.root, 'Components', '*.xcmp'))):
        root = ET.parse(p).getroot()
        payload = wt.child(root, 'Payload')
        pdata = wt.child(payload, 'PayloadData') or wt.child(root, 'PayloadData')
        clt = wt.child(wt.child(pdata, 'WorktableComponent'), 'CarrierOrLabwareTemplate')
        if clt is None or (wt.text(clt, 'Name') or '') != name:
            continue
        guid = (wt.text(clt, 'GUID') or '').lower()
        by = {}
        for at in wt.children(wt.child(clt, 'Arrangements'), 'ArrangementTemplate'):
            iid = (wt.text(at, 'InternalID') or '').lower()
            gd = {int(wt.fnum(wt.text(kv, 'Key'), 0) or 0):
                  (wt.text(kv, 'Value') or '').lower()
                  for kv in wt.children(wt.child(at, 'SiteTemplateIdentifiers'),
                                        'KeyValueOfintguid')}
            by.setdefault(iid, []).append({
                'position': wt.vec3(wt.child(at, 'PositionInParent')),
                'sites_in': [int(wt.fnum(wt.text(at, 'SitesInX'), 1) or 1),
                             int(wt.fnum(wt.text(at, 'SitesInY'), 1) or 1),
                             int(wt.fnum(wt.text(at, 'SitesInZ'), 1) or 1)],
                'spacing': [wt.fnum(wt.text(at, 'SiteSpacingInX'), 0.0),
                            wt.fnum(wt.text(at, 'SiteSpacingInY'), 0.0),
                            wt.fnum(wt.text(at, 'SiteSpacingInZ'), 0.0)],
                'site_guids': gd,
            })
        return guid, by
    return None, {}


def flatten(nodes):
    out = {}
    stack = list(nodes)
    while stack:
        n = stack.pop()
        out[n['uid']] = n
        stack.extend(n.get('children') or [])
    return out


def main():
    st = wt.store()
    for name in WANT:
        guid, by = copies_of(st, name)
        print('== %s (%s)' % (name, guid))
        for iid, lst in by.items():
            if len(lst) < 2:
                continue
            print('   InternalID=%s : %d copies' % (iid[:8], len(lst)))
            for i, c in enumerate(lst):
                print('     #[%d] pos=%-26s S=%-9s sp=%-20s keys=%s'
                      % (i, str(list(c['position'])), str(c['sites_in']),
                         str([round(v, 3) for v in c['spacing']]),
                         {k: v[:8] for k, v in c['site_guids'].items()}))
        # site rows from both products where this component owns the parent
        for prod in ('wt_tree', 'wt_full', 'wt_gv'):
            pre_p = os.path.join(PRE, prod + '.json')
            post_p = os.path.join(OUT, prod + '.json')
            if not (os.path.exists(pre_p) and os.path.exists(post_p)):
                continue
            pre = flatten(json.load(open(pre_p, encoding='utf-8'))['worktables'])
            post = flatten(json.load(open(post_p, encoding='utf-8'))['worktables'])
            rows = []
            for uid, n in post.items():
                if n.get('kind') != 'site':
                    continue
                owner = n['uid'].rsplit('/s', 1)[0]
                o = post.get(owner) or post.get(owner.rsplit('/cc', 1)[0])
                comp = None
                p = n
                # walk up: owner uid's node is the component node
                if owner in post and post[owner].get('kind') in ('component', 'worktable'):
                    comp = post[owner].get('component_guid')
                if comp and comp.lower() == guid:
                    rows.append(n)
            if not rows:
                continue
            print('   -- %s : %d sites on this component' % (prod, len(rows)))
            for n in rows:
                b = pre.get(n['uid'])
                print('      %-28s %-38s key=%s copy=%s  %s -> %s  (%.3f mm)'
                      % (n['uid'][-28:], (n.get('name') or '')[:38],
                         n.get('site_index'), n.get('arrangement_copy_selected'),
                         b['local_pos'] if b else None, n['local_pos'],
                         max(abs(n['local_pos'][i] - b['local_pos'][i]) for i in range(3))
                         if b else 0.0))
        print()
    return 0


if __name__ == '__main__':
    sys.exit(main())
