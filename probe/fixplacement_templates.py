# -*- coding: utf-8 -*-
"""Raw-XML cross-check of the ArrangementTemplate / SiteOffsets census.

The store-indexed view in core.worktable keys arrangements by InternalID inside
one component; this script counts the raw XML elements instead, so the two views
can be reconciled (P1-1 wants a number with an explicit denominator).

    python probe\fixplacement_templates.py
"""
import glob
import json
import os
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                'servers', 'fluent-mcp'))
from core import worktable as wt  # noqa: E402


def main():
    st = wt.store()
    files = sorted(glob.glob(os.path.join(st.root, 'Components', '*.xcmp')))
    n_files = 0
    n_tmpl = 0
    dup_ids = 0
    no_clt = []
    entries = 0
    nonzero = 0
    maxc = 0.0
    prod_sum = 0
    mismatch = 0
    mismatch_detail = []
    per_comp = {}
    for p in files:
        n_files += 1
        root = ET.parse(p).getroot()
        payload = wt.child(root, 'Payload')
        pdata = wt.child(payload, 'PayloadData') or wt.child(root, 'PayloadData')
        wtc = wt.child(pdata, 'WorktableComponent')
        clt = wt.child(wtc, 'CarrierOrLabwareTemplate')
        if clt is None:
            no_clt.append(os.path.basename(p))
            continue
        name = wt.text(clt, 'Name') or wt.text(payload, 'ObjectName') or ''
        arrs = wt.child(clt, 'Arrangements')
        tlist = wt.children(arrs, 'ArrangementTemplate')
        per_comp[name] = len(tlist)
        ids = {}
        for at in tlist:
            n_tmpl += 1
            iid = (wt.text(at, 'InternalID') or '').lower()
            ids[iid] = ids.get(iid, 0) + 1
            sx = int(wt.fnum(wt.text(at, 'SitesInX'), 1) or 1)
            sy = int(wt.fnum(wt.text(at, 'SitesInY'), 1) or 1)
            sz = int(wt.fnum(wt.text(at, 'SitesInZ'), 1) or 1)
            prod = sx * sy * sz
            kvs = wt.children(wt.child(at, 'SiteOffsets'),
                              'KeyValueOfintVector3DOWqAvU1B')
            keys = set(int(wt.fnum(wt.text(kv, 'Key'), 0) or 0) for kv in kvs)
            e = len(kvs)
            entries += e
            prod_sum += prod
            for kv in kvs:
                v = wt.vec3(wt.child(kv, 'Value'))
                m = max(abs(x) for x in v)
                if m > 0:
                    nonzero += 1
                    maxc = max(maxc, m)
            if e != prod:
                mismatch += 1
                if len(mismatch_detail) < 200:
                    mismatch_detail.append({
                        'component': name, 'internal_id': iid,
                        'sites_in': [sx, sy, sz], 'product': prod,
                        'entries': e, 'distinct_keys': len(keys),
                        'missing_keys': sorted(set(range(prod)) - keys)[:20]})
        dup_ids += sum(v - 1 for v in ids.values() if v > 1)
    multi = {k: v for k, v in per_comp.items() if v > 1}
    res = {
        'component_files': n_files,
        'components_without_carrier_template': len(no_clt),
        'arrangement_templates_raw': n_tmpl,
        'duplicate_internal_ids_in_one_component': dup_ids,
        'components_with_several_arrangements': len(multi),
        'component_max_arrangements': max(per_comp.values()) if per_comp else 0,
        'site_offsets_entries_raw': entries,
        'site_offsets_nonzero_raw': nonzero,
        'site_offsets_max_abs_mm': round(maxc, 6),
        'grid_product_sum': prod_sum,
        'templates_count_mismatch': mismatch,
        'mismatch_detail': mismatch_detail,
    }
    print(json.dumps({k: v for k, v in res.items() if k != 'mismatch_detail'},
                     ensure_ascii=False, indent=1))
    for m in mismatch_detail[:10]:
        print('  %-46s S=%s prod=%d entries=%d missing=%s'
              % (m['component'][:46], m['sites_in'], m['product'], m['entries'],
                 m['missing_keys'][:8]))
    return 0


if __name__ == '__main__':
    sys.exit(main())
