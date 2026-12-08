# -*- coding: utf-8 -*-
"""Are the duplicated ArrangementTemplate InternalIDs inside one .xcmp identical?

If yes, core.worktable's dict keyed by InternalID (835 entries from 1063 raw
elements) loses nothing; if no, the collapse is a real resolution hazard and
must be reported.

    python probe\fixplacement_dupid.py
"""
import glob
import os
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                'servers', 'fluent-mcp'))
from core import worktable as wt  # noqa: E402


def sig(at):
    sx = int(wt.fnum(wt.text(at, 'SitesInX'), 1) or 1)
    sy = int(wt.fnum(wt.text(at, 'SitesInY'), 1) or 1)
    sz = int(wt.fnum(wt.text(at, 'SitesInZ'), 1) or 1)
    pos = wt.vec3(wt.child(at, 'PositionInParent'))
    sp = (wt.fnum(wt.text(at, 'SiteSpacingInX'), 0.0),
          wt.fnum(wt.text(at, 'SiteSpacingInY'), 0.0),
          wt.fnum(wt.text(at, 'SiteSpacingInZ'), 0.0))
    guids = tuple(sorted((wt.text(kv, 'Value') or '').lower() for kv in
                         wt.children(wt.child(at, 'SiteTemplateIdentifiers'),
                                     'KeyValueOfintguid')))
    offs = tuple(sorted((int(wt.fnum(wt.text(kv, 'Key'), 0) or 0), wt.vec3(wt.child(kv, 'Value')))
                        for kv in wt.children(wt.child(at, 'SiteOffsets'),
                                              'KeyValueOfintVector3DOWqAvU1B')))
    return (pos, (sx, sy, sz), sp, guids, offs)


def main():
    st = wt.store()
    groups = 0
    identical = 0
    differing = []
    for p in sorted(glob.glob(os.path.join(st.root, 'Components', '*.xcmp'))):
        root = ET.parse(p).getroot()
        payload = wt.child(root, 'Payload')
        pdata = wt.child(payload, 'PayloadData') or wt.child(root, 'PayloadData')
        clt = wt.child(wt.child(pdata, 'WorktableComponent'), 'CarrierOrLabwareTemplate')
        name = wt.text(clt, 'Name') or wt.text(payload, 'ObjectName') or ''
        by = {}
        for at in wt.children(wt.child(clt, 'Arrangements'), 'ArrangementTemplate'):
            by.setdefault((wt.text(at, 'InternalID') or '').lower(), []).append(at)
        for iid, lst in by.items():
            if len(lst) < 2:
                continue
            groups += 1
            sigs = {sig(a) for a in lst}
            if len(sigs) == 1:
                identical += 1
            else:
                differing.append({'component': name, 'internal_id': iid,
                                  'n': len(lst),
                                  'positions': [list(s[0]) for s in sigs],
                                  'sites_in': [list(s[1]) for s in sigs]})
    print('duplicate groups                : %d' % groups)
    print('groups whose copies are equal   : %d' % identical)
    print('groups whose copies DIFFER      : %d' % len(differing))
    for d in differing[:12]:
        print('  %-40s %s n=%d pos=%s S=%s'
              % (d['component'][:40], d['internal_id'][:8], d['n'], d['positions'], d['sites_in']))
    return 0


if __name__ == '__main__':
    sys.exit(main())
