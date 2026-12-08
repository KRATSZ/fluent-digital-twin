# -*- coding: utf-8 -*-
"""Recompute every number that FIX_placement.md touches (fixer's own harness).

Standalone: reads the VxData XML store directly (uses only low-level helpers of
core.worktable -- no product JSON is trusted for any number printed here).

    python probe\fixplacement_scan.py offsets      # P1-1: SiteOffsets magnitudes
    python probe\fixplacement_scan.py audit        # P1-1: templates with n != Sx*Sy*Sz
    python probe\fixplacement_scan.py root         # P1-3: root render offset criterion
    python probe\fixplacement_scan.py numbers      # P2-3: xsit refs / xcon orient / mesh refs / defaults
    python probe\fixplacement_scan.py all
"""
import json
import os
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                'servers', 'fluent-mcp'))
from core import worktable as wt  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'out')


# ---------------------------------------------------------------- offsets ----
def offsets(st):
    comps = []
    for guid in sorted(st.components):
        c = st.load_component(guid)
        if c is None:
            continue
        comps.append(c)
    n_tmpl = 0
    n_entries = 0
    n_nonzero = 0
    max_comp = 0.0
    worst = None
    mismatch = []
    for c in comps:
        for aid, t in c.arrangements.items():
            n_tmpl += 1
            keys = set(t.site_offsets)
            prod = t.sites_in[0] * t.sites_in[1] * t.sites_in[2]
            n_entries += len(keys)
            for k, v in t.site_offsets.items():
                m = max(abs(x) for x in v)
                if m > 0.0:
                    n_nonzero += 1
                    if m > max_comp:
                        max_comp, worst = m, (c.name, t.internal_id, k, v)
            if len(keys) != prod:
                missing = sorted(set(range(prod)) - keys)
                extra = sorted(keys - set(range(prod)))
                mismatch.append({'name': c.name, 'component_guid': c.guid,
                                 'internal_id': t.internal_id,
                                 'sites_in': list(t.sites_in), 'product': prod,
                                 'entries': len(keys), 'missing_count': len(missing),
                                 'missing_keys': missing[:40], 'extra_keys': extra[:40]})
    res = {'templates': n_tmpl, 'components': len(comps), 'offset_entries': n_entries,
           'nonzero_entries': n_nonzero, 'max_abs_component_mm': round(max_comp, 6),
           'max_example': (None if worst is None else
                           {'name': worst[0], 'internal_id': worst[1],
                            'key': worst[2], 'offset': list(worst[3])}),
           'templates_with_count_mismatch': len(mismatch),
           'mismatch_product_sum': sum(m['product'] for m in mismatch),
           'mismatch_entry_sum': sum(m['entries'] for m in mismatch),
           'mismatch': mismatch}
    print(json.dumps({k: v for k, v in res.items() if k != 'mismatch'},
                     ensure_ascii=False, indent=1))
    print('mismatch head:')
    for m in mismatch[:8]:
        print('  %-42s S=%s prod=%d entries=%d missing=%s'
              % (m['name'][:42], m['sites_in'], m['product'], m['entries'],
                 m['missing_keys'][:6]))
    return res


# ------------------------------------------------------------------ root ----
def root(st):
    """P1-3 criterion: min(direct child site z) == -size_z (tolerance 5 mm)."""
    paths = []
    for prod in ('wt_tree', 'wt_full', 'wt_gv'):
        p = os.path.join(OUT, prod + '.json')
        if not os.path.exists(p):
            continue
        with open(p, encoding='utf-8') as f:
            paths.append(json.load(f)['meta']['workspace_file'])
    out = []
    for p in paths:
        nodes = wt.resolve_workspace(p, st=st)
        for n in nodes:
            size = n.get('size')
            kids = [c for c in (n.get('children') or []) if c.get('kind') == 'site']
            zs = [round(c['local_pos'][2], 6) for c in kids]
            zmin = min(zs) if zs else None
            rec = {
                'workspace': os.path.basename(p),
                'root_name': n.get('name'),
                'root_matrix_t': [round(n['matrix'][i][3], 6) for i in range(3)],
                'size': size,
                'direct_site_children': len(kids),
                'min_child_site_z': zmin,
                'neg_size_z': (-size[2]) if size else None,
                'abs_diff_mm': (None if (zmin is None or not size)
                                else round(abs(zmin + size[2]), 6)),
                'criterion_holds_5mm': (None if (zmin is None or not size)
                                        else abs(zmin + size[2]) <= 5.0),
                'child_z_histogram': {},
                'evidence_child_example': None,
            }
            hist = {}
            for c in kids:
                hist[str(round(c['local_pos'][2], 3))] = hist.get(
                    str(round(c['local_pos'][2], 3)), 0) + 1
            rec['child_z_histogram'] = dict(sorted(hist.items(), key=lambda kv: float(kv[0])))
            for c in kids:
                if abs(c['local_pos'][2] - (zmin or 0)) < 1e-9:
                    rec['evidence_child_example'] = {'uid': c['uid'], 'name': c['name'],
                                                     'local_pos': c['local_pos']}
                    break
            out.append(rec)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return out


# --------------------------------------------------------------- numbers ----
def numbers(st):
    # xsit Payload/Reference by TypeId
    ref_by_type = {}
    n_sites = 0
    per_file = []
    for guid, p in sorted(st.sites.items()):
        n_sites += 1
        r = ET.parse(p).getroot()
        payload = wt.child(r, 'Payload')
        cnt = 0
        for ref in wt.children(payload, 'Reference'):
            t = (wt.text(ref, 'TypeId') or '?')
            ref_by_type[t] = ref_by_type.get(t, 0) + 1
            cnt += 1
        per_file.append(cnt)

    # xcon Orientation distribution
    conns = {}
    for i in [st]:
        pass
    if st._conn_index is None:
        st._build_connector_index()
    det_hist, pure_z, nonpure = {}, 0, 0
    for c in st._conn_index.values():
        m = c.orientation
        d = (m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
             - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
             + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]))
        det_hist[round(d, 6)] = det_hist.get(round(d, 6), 0) + 1
        if (abs(m[2][0]) < 1e-9 and abs(m[2][1]) < 1e-9 and abs(m[0][2]) < 1e-9
                and abs(m[1][2]) < 1e-9 and abs(m[2][2] - 1.0) < 1e-9):
            pure_z += 1
        else:
            nonpure += 1
    # rotate-angle histogram (about Z)
    ang_hist = {}
    for c in st._conn_index.values():
        a = wt.rot_z_deg(((c.orientation[0][0], c.orientation[0][1], c.orientation[0][2], 0.0),
                          (c.orientation[1][0], c.orientation[1][1], c.orientation[1][2], 0.0),
                          (c.orientation[2][0], c.orientation[2][1], c.orientation[2][2], 0.0),
                          (0.0, 0.0, 0.0, 1.0)))
        ang_hist[a] = ang_hist.get(a, 0) + 1

    # xcmp WorktableMesh refs
    mesh_refs = 0
    mesh_guids = set()
    missing_mesh = 0
    n_comp = 0
    for guid in sorted(st.components):
        c = st.load_component(guid)
        if c is None:
            continue
        n_comp += 1
        for r in c.mesh_refs:
            mesh_refs += 1
            mesh_guids.add((r['guid'] or '').lower())
            if not st.mesh_path(r['guid']):
                missing_mesh += 1

    # empty sites: default connector histogram (RuntimeWorkspace only, from XML)
    ws = os.path.join(st.root, 'Workspaces', '00000001-4321-aaaa-ffff-000000000000.xwsp')
    r = ET.parse(ws).getroot()
    hist = {}
    empty = 0
    max_site = None
    for kvs in [e for e in r.iter() if wt.tag(e) == 'KeyValueOfintSite1z8Zwvmi']:
        v = wt.child(kvs, 'Value')
        if v is None:
            continue
        cc = wt.child(v, 'ConnectedComponent')
        if cc is not None and len(cc):
            continue
        empty += 1
        sg = (wt.text(v, 'BaseTemplateGuid') or '').lower()
        cands = [c for c in st.connectors_for_site(sg) if c.is_default]
        n = len(cands)
        hist[n] = hist.get(n, 0) + 1
        if n >= 1 and (max_site is None or n > max_site['defaults']):
            max_site = {'site_guid': sg, 'defaults': n,
                        'site_name': (wt.load_site(sg) or wt.Site(guid=sg, type_name='',
                                                                  dimension=None,
                                                                  orientation=None,
                                                                  location_group='',
                                                                  renderer=None,
                                                                  allows_lid_or_insert=False,
                                                                  ignore_orientation_offset=False,
                                                                  accepted_bbox=None,
                                                                  path=None)).type_name,
                        'internal': wt.text(v, 'InternalID')}
    res = {
        'sites_parsed': n_sites,
        'xsit_references_by_type': ref_by_type,
        'xsit_refs_total': sum(ref_by_type.values()),
        'xsit_refs_per_file': {'min': min(per_file), 'max': max(per_file),
                               'mean': round(sum(per_file) / len(per_file), 2),
                               'files_with_zero': sum(1 for x in per_file if x == 0)},
        'xcon_count': len(st._conn_index),
        'xcon_orientation_angles': {str(k): v for k, v in sorted(ang_hist.items())},
        'xcon_det_histogram': {str(k): v for k, v in sorted(det_hist.items())},
        'xcon_pure_z_rotation': pure_z,
        'xcon_non_pure_z_rotation': nonpure,
        'components_parsed': n_comp,
        'xcmp_mesh_refs': mesh_refs,
        'xcmp_mesh_refs_distinct_guid': len(mesh_guids),
        'xcmp_mesh_refs_missing_xmsh': missing_mesh,
        'empty_sites_runtime': empty,
        'empty_site_default_histogram': {str(k): v for k, v in sorted(hist.items())},
        'empty_site_max_defaults': max_site,
    }
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return res


# --------------------------------------------------------------- collapse ----
def collapse(st):
    """Show what dropping SiteOffsets would do to the worst templates (P1-1)."""
    want = ('5 Landscape 7mm Nest_FES', 'Carousel Left Tower 19mm 25 Nest',
            '7 plus 8 10ml to 20ml Tilted Vial Runner')
    for guid in sorted(st.components):
        c = st.load_component(guid)
        if c is None or c.name not in want:
            continue
        for aid, t in c.arrangements.items():
            n = t.sites_in[0] * t.sites_in[1] * t.sites_in[2]
            with_off, without = [], []
            for k in range(n):
                g = t.grid_offset(k)[:3]
                o = t.site_offsets.get(k, (0.0, 0.0, 0.0))
                with_off.append(tuple(round(t.position[i] + g[i] + o[i], 3) for i in range(3)))
                without.append(tuple(round(t.position[i] + g[i], 3) for i in range(3)))
            uniq_with = len({p for p in with_off})
            uniq_without = len({p for p in without})
            print('%-42s InternalID=%s S=%s spacing=%s slots=%d'
                  % (c.name, t.internal_id[:8], t.sites_in, t.spacing, n))
            print('   with    SiteOffsets: %d distinct positions  %s'
                  % (uniq_with, with_off[:6]))
            print('   without SiteOffsets: %d distinct positions  %s'
                  % (uniq_without, without[:6]))
    return True


def product_site_offsets():
    """Per-product census of the new ``site_offset`` field (P1-1 evidence)."""
    import glob as _glob
    rows = {}
    for p in sorted(_glob.glob(os.path.join(OUT, 'wt_*.json'))):
        name = os.path.basename(p)[:-5]
        if name == 'wt_offsets_audit':
            continue
        try:
            with open(p, encoding='utf-8') as f:
                doc = json.load(f)
        except ValueError:
            continue
        sites = 0
        nz = []
        stack = list(doc.get('worktables') or [])
        while stack:
            n = stack.pop()
            if n.get('kind') == 'site':
                sites += 1
                so = n.get('site_offset')
                if so and any(v != 0.0 for v in so):
                    nz.append((n['uid'], n.get('name'), so))
            stack.extend(n.get('children') or [])
        rows[name] = {
            'site_nodes': sites,
            'nonzero_site_offset': len(nz),
            'max_abs_component_mm': max((max(abs(v) for v in s) for _, _, s in nz),
                                        default=0.0),
            'examples': [{'uid': u, 'name': nm, 'site_offset': s} for u, nm, s in nz[:3]],
        }
    print(json.dumps(rows, ensure_ascii=False, indent=1))
    return rows


def main(argv):
    st = wt.store()
    cmd = argv[1] if len(argv) > 1 else 'all'
    res = {}
    if cmd in ('offsets', 'all', 'audit'):
        res['offsets'] = offsets(st)
    if cmd in ('root', 'all'):
        res['root'] = root(st)
    if cmd in ('numbers', 'all'):
        res['numbers'] = numbers(st)
    if cmd in ('collapse', 'all'):
        collapse(st)
    if cmd in ('products', 'all'):
        res['products'] = product_site_offsets()
    if len(argv) > 2 and argv[2].endswith('.json'):
        with open(argv[2], 'w', encoding='utf-8') as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
        print('written: %s' % os.path.abspath(argv[2]))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
