# -*- coding: utf-8 -*-
"""P1-5 decisive experiment: can a duplicated `InternalID` be resolved per site?

Step 1  for each of the duplicate groups: print every copy's
        `SiteTemplateIdentifiers` (key -> xsit guid) + `PositionInParent`
        + `SitesIn*`/`SiteSpacingIn*`/`SiteOffsets` size, and check whether the
        copies' site-guid **sets** are pairwise distinct inside the group.
Step 2  for every site node of the three products that sits on a duplicated
        arrangement: look the site's own `BaseTemplateGuid` up in each copy's
        site-guid set; count hits (0 / 1 / many) and, for the 1-hit case, the
        key that guid sits at inside that copy (the copy's own slot ordinal).
Step 3  report the distribution, so "exactly one hit for every site" can be
        read off the output instead of guessed.

    python probe\\fixplacement_dupselect.py            # all three steps
    python probe\\fixplacement_dupselect.py groups      # step 1 only
    python probe\\fixplacement_dupselect.py sites       # step 2/3 only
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
PRODUCTS = ('wt_tree', 'wt_full', 'wt_gv')


# ------------------------------------------------------------------ step 1 ---
def groups(st):
    rows = []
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
            by.setdefault(iid, []).append(at)
        for iid, lst in by.items():
            if len(lst) < 2:
                continue
            copies = []
            for at in lst:
                sx = int(wt.fnum(wt.text(at, 'SitesInX'), 1) or 1)
                sy = int(wt.fnum(wt.text(at, 'SitesInY'), 1) or 1)
                sz = int(wt.fnum(wt.text(at, 'SitesInZ'), 1) or 1)
                gd = {int(wt.fnum(wt.text(kv, 'Key'), 0) or 0):
                      (wt.text(kv, 'Value') or '').lower()
                      for kv in wt.children(wt.child(at, 'SiteTemplateIdentifiers'),
                                            'KeyValueOfintguid')}
                copies.append({
                    'position': list(wt.vec3(wt.child(at, 'PositionInParent'))),
                    'sites_in': [sx, sy, sz],
                    'spacing': [wt.fnum(wt.text(at, 'SiteSpacingInX'), 0.0),
                                wt.fnum(wt.text(at, 'SiteSpacingInY'), 0.0),
                                wt.fnum(wt.text(at, 'SiteSpacingInZ'), 0.0)],
                    'site_guids': {str(k): v for k, v in sorted(gd.items())},
                    'n_offsets': len(wt.children(wt.child(at, 'SiteOffsets'),
                                                 'KeyValueOfintVector3DOWqAvU1B')),
                })
            sets = [frozenset(c['site_guids'].values()) for c in copies]
            distinct = len(set(sets)) == len(sets)
            disjoint = all(not (sets[i] & sets[j])
                           for i in range(len(sets)) for j in range(i + 1, len(sets)))
            dup_guids = len(set().union(*sets)) != sum(len(s) for s in sets)
            rows.append({
                'component': name, 'component_guid': guid,
                'internal_id': iid, 'copies': len(copies),
                'site_guid_sets_pairwise_distinct': distinct,
                'site_guid_sets_pairwise_disjoint': disjoint,
                'guids_reused_across_copies': dup_guids,
                'copies_detail': copies,
            })
    n = len(rows)
    print('duplicate groups                : %d' % n)
    print('groups with pairwise distinct site-guid sets : %d / %d'
          % (sum(1 for r in rows if r['site_guid_sets_pairwise_distinct']), n))
    print('groups with pairwise disjoint  site-guid sets: %d / %d'
          % (sum(1 for r in rows if r['site_guid_sets_pairwise_disjoint']), n))
    print('groups where a guid is reused by 2 copies    : %d / %d'
          % (sum(1 for r in rows if r['guids_reused_across_copies']), n))
    print()
    for r in rows:
        print('%-44s %s copies=%d distinct=%s disjoint=%s'
              % (r['component'][:44], r['internal_id'][:8], r['copies'],
                 r['site_guid_sets_pairwise_distinct'],
                 r['site_guid_sets_pairwise_disjoint']))
        for i, c in enumerate(r['copies_detail']):
            print('    #[%d] pos=%-28s S=%-9s sp=%-22s keys=%s'
                  % (i, str(c['position']), str(c['sites_in']), str(c['spacing']),
                     {k: v[:8] for k, v in c['site_guids'].items()}))
    return rows


# ------------------------------------------------------------- step 2 / 3 ---
def copy_index(st):
    """component guid -> internal_id -> [copy dict with guid->key maps]"""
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
            by.setdefault(iid, []).append(at)
        for iid, lst in by.items():
            if len(lst) < 2:
                continue
            copies = []
            for at in lst:
                gd = {int(wt.fnum(wt.text(kv, 'Key'), 0) or 0):
                      (wt.text(kv, 'Value') or '').lower()
                      for kv in wt.children(wt.child(at, 'SiteTemplateIdentifiers'),
                                            'KeyValueOfintguid')}
                offs = {int(wt.fnum(wt.text(kv, 'Key'), 0) or 0):
                        wt.vec3(wt.child(kv, 'Value'))
                        for kv in wt.children(wt.child(at, 'SiteOffsets'),
                                              'KeyValueOfintVector3DOWqAvU1B')}
                copies.append({
                    'position': wt.vec3(wt.child(at, 'PositionInParent')),
                    'sites_in': [int(wt.fnum(wt.text(at, 'SitesInX'), 1) or 1),
                                 int(wt.fnum(wt.text(at, 'SitesInY'), 1) or 1),
                                 int(wt.fnum(wt.text(at, 'SitesInZ'), 1) or 1)],
                    'spacing': [wt.fnum(wt.text(at, 'SiteSpacingInX'), 0.0),
                                wt.fnum(wt.text(at, 'SiteSpacingInY'), 0.0),
                                wt.fnum(wt.text(at, 'SiteSpacingInZ'), 0.0)],
                    'site_guids': gd,
                    'offsets': offs,
                    'guid_to_keys': {},
                })
                for k, g in gd.items():
                    copies[-1]['guid_to_keys'].setdefault(g, []).append(k)
            idx.setdefault(guid, {})[iid] = copies
    return idx


def _copy_outcome(c, sg, ws_key, offsets_ok=True):
    """(local_pos, key_used) a site would get from copy ``c``."""
    keys = c['guid_to_keys'].get(sg) or []
    sy = c['sites_in'][1] or 1
    sz = c['sites_in'][2] or 1
    best = []
    for k in keys:
        iz, iy, ix = k % sz, (k // sz) % sy, k // sz // sy
        g = (ix * c['spacing'][0], iy * c['spacing'][1], iz * c['spacing'][2])
        o = c['offsets'].get(k, (0.0, 0.0, 0.0))
        best.append(((round(c['position'][0] + g[0] + o[0], 6),
                      round(c['position'][1] + g[1] + o[1], 6),
                      round(c['position'][2] + g[2] + o[2], 6)), k))
    if not best:
        return None
    for pos, k in best:
        if k == ws_key:
            return pos, k
    return best[0]


def sites(st):
    idx = copy_index(st)
    summary = {}
    for name in PRODUCTS:
        p = os.path.join(OUT, name + '.json')
        if not os.path.exists(p):
            continue
        with open(p, encoding='utf-8') as f:
            doc = json.load(f)

        hit_hist = {}
        outcome_hist = {}
        rows = []
        unresolved = []

        def walk(n, comp=None):
            if n.get('kind') in ('component', 'worktable') and n.get('component_guid'):
                comp = n['component_guid'].lower()
            if n.get('kind') == 'site' and n.get('arrangement_id'):
                iid = n['arrangement_id'].lower()
                copies = (idx.get(comp) or {}).get(iid)
                if copies:
                    sg = (n.get('template_guid') or '').lower()
                    hits = [i for i, c in enumerate(copies)
                            if sg in c['guid_to_keys']]
                    k = len(hits)
                    hit_hist[k] = hit_hist.get(k, 0) + 1
                    outcomes = []
                    for i in hits:
                        o = _copy_outcome(copies[i], sg, n.get('site_index'))
                        if o is not None:
                            outcomes.append((i, o[0], o[1]))
                    distinct = {o[1] for o in outcomes}
                    outcome_hist[len(distinct)] = outcome_hist.get(len(distinct), 0) + 1
                    rec = {'uid': n['uid'], 'name': n.get('name'),
                           'component': comp, 'internal_id': iid,
                           'base_template_guid': sg, 'hits': k,
                           'copy_ids': hits[:6], 'key_workspace': n.get('site_index'),
                           'distinct_outcomes': len(distinct),
                           'current_local_pos': n['local_pos']}
                    if len(distinct) == 1 and outcomes:
                        i, pos, key = outcomes[0]
                        rec['resolved_copy'] = i
                        rec['copy_position'] = list(copies[i]['position'])
                        rec['copy_sites_in'] = copies[i]['sites_in']
                        rec['key_used'] = key
                        rec['resolved_local_pos'] = list(pos)
                        rec['delta_mm'] = round(max(abs(pos[j] - n['local_pos'][j])
                                                    for j in range(3)), 6)
                    else:
                        rec['outcomes'] = [{'copy': i, 'pos': list(pos), 'key': key}
                                           for i, pos, key in outcomes[:4]]
                        unresolved.append(rec)
                    rows.append(rec)
            for c in n.get('children') or []:
                walk(c, comp)
        for n in doc['worktables']:
            walk(n)
        summary[name] = {
            'sites_on_duplicate_arrangements': len(rows),
            'hit_histogram': {str(k): v for k, v in sorted(hit_hist.items())},
            'distinct_outcome_histogram': {str(k): v for k, v in sorted(outcome_hist.items())},
            'resolved_sites': sum(1 for r in rows if 'resolved_copy' in r),
            'changed_sites': sum(1 for r in rows if (r.get('delta_mm') or 0.0) > 1e-9),
            'max_delta_mm': max((r.get('delta_mm') or 0.0 for r in rows), default=0.0),
            'unresolved': unresolved,
            'rows': rows,
        }
    for name, s in summary.items():
        print('%s : sites=%d hit_hist=%s outcome_hist=%s resolved=%d changed=%d max_delta=%.6f'
              % (name, s['sites_on_duplicate_arrangements'], s['hit_histogram'],
                 s['distinct_outcome_histogram'], s['resolved_sites'],
                 s['changed_sites'], s['max_delta_mm']))
        for r in s['unresolved'][:5]:
            print('    UNRESOLVED %-10s %-34s hits=%d outcomes=%d'
                  % (r['uid'][-10:], (r['name'] or '')[:34], r['hits'],
                     r['distinct_outcomes']))
    # the two examples the lead asked about
    for name, s in summary.items():
        for r in s['rows']:
            if r['name'] in ('FrameSideWall_DummySite', 'FrameSideWall_PlexiglasSite') \
                    or (r.get('copy_sites_in') and r['copy_sites_in'][1] > 1) \
                    or (r.get('copy_sites_in') and r['copy_sites_in'][2] > 1):
                print('  %-9s %-42s cur=%s -> %s key=%s copy=%s delta=%.3f'
                      % (name, (r['name'] or '')[:42], r['current_local_pos'],
                         r.get('resolved_local_pos'), r.get('key_used'),
                         r.get('copy_sites_in'), r.get('delta_mm') or 0.0))
    if len(sys.argv) > 2 and sys.argv[2].endswith('.json'):
        with open(sys.argv[2], 'w', encoding='utf-8') as f:
            json.dump(summary, f, ensure_ascii=False, indent=1)
        print('written: %s' % os.path.abspath(sys.argv[2]))
    return summary


def main():
    st = wt.store()
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'all'
    if cmd in ('groups', 'all'):
        groups(st)
    if cmd in ('sites', 'all'):
        sites(st)
    return 0


if __name__ == '__main__':
    sys.exit(main())
