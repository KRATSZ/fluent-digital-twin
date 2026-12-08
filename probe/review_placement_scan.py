# -*- coding: utf-8 -*-
"""Reviewer-side independent scan of the Tecan VxData worktable store.

Deliberately does NOT import servers/fluent-mcp/core/worktable.py -- every number
here is re-derived from the raw XML so it can be used to falsify the author's
claims.

Usage:
    python probe/review_placement_scan.py catalogue      # global counters (claims 1,2,3,6)
    python probe/review_placement_scan.py grids          # Sx/Sy/Sz combos + SiteOffsets period
    python probe/review_placement_scan.py dumpws FILE    # raw structure of one .xwsp
    python probe/review_placement_scan.py order          # enumeration-order evidence hunt
"""
import glob
import os as _os  # 原厂路径：环境变量优先，缺省值与厂商默认安装位一致
def _envpath(var, default):
    return _os.environ.get(var) or default
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict

ROOT = _envpath('FLUENT_WORKTABLE', _envpath('FLUENT_WORKTABLE', 'C:\\ProgramData\\Tecan\\VisionX\\DataBase\\SystemSpecific\\Worktable'))
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'probe')


def tag(e):
    return e.tag.split('}')[-1] if isinstance(e.tag, str) else ''


def child(e, name):
    if e is None:
        return None
    for k in e:
        if tag(k) == name:
            return k
    return None


def children(e, name):
    if e is None:
        return []
    return [k for k in e if tag(k) == name]


def txt(e, name, d=None):
    k = child(e, name)
    if k is None:
        return d
    return (k.text or '').strip()


def fnum(s, d=0.0):
    try:
        return float(s)
    except (TypeError, ValueError):
        return d


def vec3(e):
    if e is None:
        return (0.0, 0.0, 0.0)
    return (fnum(txt(e, 'X')), fnum(txt(e, 'Y')), fnum(txt(e, 'Z')))


def mat3(e):
    """Orientation holder -> 3x3 tuple or None when absent/empty."""
    if e is None:
        return None
    m = child(e, 'Matrix')
    if m is None:
        return None
    mm = child(m, 'Mat')
    if mm is None:
        return None
    rows = []
    for r in children(mm, 'ArrayOfdouble'):
        rows.append(tuple(fnum((d.text or '').strip()) for d in children(r, 'double')))
    if len(rows) != 3 or any(len(r) != 3 for r in rows):
        return None
    return tuple(rows)


def parse(path):
    return ET.parse(path).getroot()


# ---------------------------------------------------------------- catalogue
def catalogue():
    comp_files = sorted(glob.glob(os.path.join(ROOT, 'Components', '*.xcmp')))
    site_files = sorted(glob.glob(os.path.join(ROOT, 'Sites', '*.xsit')))
    conn_files = sorted(glob.glob(os.path.join(ROOT, 'Connectors', '*.xcon')))
    ws_files = sorted(glob.glob(os.path.join(ROOT, 'Workspaces', '*.xwsp')))

    res = {}
    # ---- components / arrangement templates -----------------------------
    n_tmpl = 0
    ccc = Counter()
    rmc = Counter()
    tmpl_rows = []
    comp_dims = {}
    for p in comp_files:
        r = parse(p)
        pl = child(r, 'Payload')
        pdata = child(pl, 'PayloadData') or child(r, 'PayloadData')
        clt = child(child(pdata, 'WorktableComponent'), 'CarrierOrLabwareTemplate')
        if clt is None:
            res.setdefault('bad_component', []).append(p)
            continue
        guid = (txt(clt, 'GUID') or '').lower()
        comp_dims[guid] = vec3(child(clt, 'Dimension'))
        for at in children(child(clt, 'Arrangements'), 'ArrangementTemplate'):
            n_tmpl += 1
            ccc[txt(at, 'CreateChildrenComponents')] += 1
            rmc[txt(at, 'RenderMyChildren')] += 1
            si = tuple(int(fnum(txt(at, 'SitesIn%s' % a), 1) or 1) for a in 'XYZ')
            sp = tuple(fnum(txt(at, 'SiteSpacingIn%s' % a)) for a in 'XYZ')
            tmpl_rows.append({
                'comp': guid,
                'compname': txt(pl, 'ObjectName'),
                'iid': txt(at, 'InternalID'),
                'pos': vec3(child(at, 'PositionInParent')),
                'sites_in': si, 'spacing': sp,
                'n_guids': len(children(child(at, 'SiteTemplateIdentifiers'), 'KeyValueOfintguid')),
                'n_offsets': len(children(child(at, 'SiteOffsets'), 'KeyValueOfintVector3DOWqAvU1B')),
                'dim': comp_dims[guid],
            })
    res['components'] = len(comp_files)
    res['templates'] = n_tmpl
    res['create_children_components'] = dict(ccc)
    res['render_my_children'] = dict(rmc)

    # ---- sites ----------------------------------------------------------
    site_rot = Counter()
    site_renderer_empty = 0
    site_ref_types = Counter()
    for p in site_files:
        r = parse(p)
        pl = child(r, 'Payload')
        pdata = child(pl, 'PayloadData') or child(r, 'PayloadData')
        st = child(child(pdata, 'WorktableSite'), 'SiteTemplate')
        if st is None:
            continue
        m = mat3(child(st, 'Orientation'))
        if m is None:
            site_rot['nil'] += 1
        else:
            site_rot[_rot_deg(m)] += 1
        if not (txt(st, 'Renderer') or ''):
            site_renderer_empty += 1
        for ref in children(pl, 'Reference'):
            site_ref_types[txt(ref, 'TypeId')] += 1
    res['xsit_orientation_deg'] = {str(k): v for k, v in site_rot.items()}
    res['xsit_renderer_empty'] = site_renderer_empty
    res['xsit_reference_typids'] = dict(site_ref_types)

    # ---- connectors ------------------------------------------------------
    isdef = Counter()
    conn_rot = Counter()
    by_site = Counter()
    site_guid_null = 0
    for p in conn_files:
        r = parse(p)
        ct = None
        for e in r.iter():
            if tag(e) == 'ConnectorTemplate':
                ct = e
                break
        if ct is None:
            continue
        isdef[txt(ct, 'IsDefaultConnector')] += 1
        m = mat3(child(ct, 'Orientation'))
        conn_rot['nil' if m is None else _rot_deg(m)] += 1
        sg = (txt(ct, 'SiteGuid') or '').lower()
        by_site[sg] += 1
        if not sg or sg == '00000000-0000-0000-0000-000000000000':
            site_guid_null += 1
    res['xcon_is_default'] = dict(isdef)
    res['xcon_orientation_deg'] = {str(k): v for k, v in conn_rot.items()}
    res['xcon_distinct_site_guids'] = len(by_site)
    res['xcon_null_site_guid'] = site_guid_null
    res['xcon_default_per_site_hist'] = dict(sorted(
        Counter([n for n in by_site.values()]).items()))

    # ---- workspaces: site instances, adjustment forms --------------------
    n_site_inst = 0
    adj_form = Counter()
    inst_orient = Counter()
    ign = Counter()
    n_cc = 0
    n_labware = 0
    n_ws = 0
    ws_bad = []
    cc_guid_vs_conn = []
    for p in ws_files:
        try:
            r = parse(p)
        except ET.ParseError as ex:
            ws_bad.append((p, str(ex)))
            continue
        n_ws += 1
        for e in r.iter():
            t = tag(e)
            if t == 'KeyValueOfintSite1z8Zwvmi':
                v = child(e, 'Value')
                if v is None:
                    continue
                n_site_inst += 1
                adj = child(v, 'Adjustment')
                if adj is None or len(adj) == 0:
                    adj_form['nil'] += 1
                else:
                    a_pos = vec3(child(adj, 'origin'))
                    a_rot = mat3(child(adj, 'orientation'))
                    if _is_ident(a_rot) and all(abs(x) < 1e-12 for x in a_pos):
                        adj_form['identity'] += 1
                    else:
                        adj_form['other'] += 1
                m = mat3(child(v, 'Orientation'))
                inst_orient['nil' if m is None else _rot_deg(m)] += 1
                ign[txt(v, 'IgnoreOrientationOffset')] += 1
            elif t == 'ConnectedComponent' and len(e):
                n_cc += 1
            elif t == 'LabwareName':
                for kv in e.iter():
                    if tag(kv) == 'Value' and (kv.text or '').strip():
                        n_labware += 1
                        break
    res['workspaces'] = n_ws
    res['workspaces_unparseable'] = ws_bad
    res['site_instances'] = n_site_inst
    res['adjustment_forms'] = dict(adj_form)
    res['site_instance_orientation'] = {str(k): v for k, v in inst_orient.items()}
    res['ignore_orientation_offset'] = dict(ign)
    res['connected_components'] = n_cc
    res['labware_names_nonempty'] = n_labware
    res['grids_partial'] = tmpl_rows  # heavy; strip on write
    with open(os.path.join(OUT, 'review_placement_catalogue.json'), 'w', encoding='utf-8') as f:
        json.dump({k: v for k, v in res.items() if k != 'grids_partial'}, f,
                  indent=1, ensure_ascii=False)
    with open(os.path.join(OUT, 'review_placement_templates.json'), 'w', encoding='utf-8') as f:
        json.dump(tmpl_rows, f, ensure_ascii=False)
    for k, v in res.items():
        if k != 'grids_partial':
            print('%-32s %s' % (k, json.dumps(v, ensure_ascii=False)[:400]))


def _rot_deg(m):
    import math
    a = math.degrees(math.atan2(m[1][0], m[0][0]))
    return round(round(a * 2) / 2.0) % 360


def _is_ident(m, eps=1e-9):
    if m is None:
        return True
    ident = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
    return all(abs(m[r][c] - ident[r][c]) <= eps for r in range(3) for c in range(3))


# ------------------------------------------------------------------ grids
def grids():
    rows = json.load(open(os.path.join(OUT, 'review_placement_templates.json'), encoding='utf-8'))
    combos = Counter()
    multi = []
    for t in rows:
        sx, sy, sz = t['sites_in']
        combos[(sx > 1, sy > 1, sz > 1)] += 1
        if sum(1 for v in (sx, sy, sz) if v > 1) >= 2:
            multi.append(t)
    print('templates:', len(rows))
    print('(sx>1, sy>1, sz>1) histogram:')
    for k, v in sorted(combos.items()):
        print('   ', k, v)
    print('\ntemplates with >=2 axes > 1: %d' % len(multi))
    for t in multi:
        print('  %-34s %-44s S=%s sp=%s dim=%s pos=%s g=%d o=%d'
              % ((t['compname'] or '')[:34], (t['iid'] or '')[:44], t['sites_in'],
                 t['spacing'], t['dim'], t['pos'], t['n_guids'], t['n_offsets']))
    # which of these are actually instantiated, with how many keys?
    used = instantiated_multi(set(t['comp'] for t in multi))
    print('\ninstantiated partial/complete occupancy for those components:')
    for k, v in used.items():
        print('  ', k, v)


def instantiated_multi(guids):
    """comp guid -> list of (workspace, templateID, n_sites, keys) for multi-axis comps."""
    out = defaultdict(list)
    ws_files = sorted(glob.glob(os.path.join(ROOT, 'Workspaces', '*.xwsp')))

    def walk_container(container, path):
        arrs = child(container, 'Arrangements')
        for arr in children(arrs, 'Arrangement'):
            tid = (txt(arr, 'TemplateID') or '').lower()
            keys = []
            for kvs in children(child(arr, 'Sites'), 'KeyValueOfintSite1z8Zwvmi'):
                keys.append(int(fnum(txt(kvs, 'Key'))))
            cc = child(container, 'ConnectedComponent')
            cguid = (txt(cc, 'CarrierOrLabwareTemplateGUID') or '').lower() if cc is not None else ''
            if cguid in guids:
                out[cguid].append((os.path.basename(path), tid, len(keys), sorted(keys)))
            for kvs in children(child(arr, 'Sites'), 'KeyValueOfintSite1z8Zwvmi'):
                v = child(kvs, 'Value')
                sub = child(v, 'ConnectedComponent')
                if sub is not None and len(sub):
                    walk_container(sub, path)

    for p in ws_files:
        r = parse(p)
        for e in r.iter():
            if tag(e) == 'KeyValueOfstringWorktable1z8Zwvmi':
                wt = child(e, 'Value')
                fr = child(wt, 'Frame')
                if fr is not None:
                    walk_container(fr, p)
    return {k: v[:3] for k, v in out.items()}


# --------------------------------------------------------------- order hunt
def order():
    """Independent evidence for the site-array enumeration order.

    1. per-template SiteOffsets noise: is the repeat period = SitesInY or SitesInX?
    2. SiteTemplateIdentifiers: does the per-key xsit guid pattern repeat with
       period Sx or Sy?
    """
    rows = json.load(open(os.path.join(OUT, 'review_placement_templates.json'), encoding='utf-8'))
    comp_files = sorted(glob.glob(os.path.join(ROOT, 'Components', '*.xcmp')))
    by_guid = {}
    for p in comp_files:
        r = parse(p)
        clt = None
        for e in r.iter():
            if tag(e) == 'CarrierOrLabwareTemplate':
                clt = e
                break
        if clt is None:
            continue
        g = (txt(clt, 'GUID') or '').lower()
        for at in children(child(clt, 'Arrangements'), 'ArrangementTemplate'):
            offs = []
            for kv in children(child(at, 'SiteOffsets'), 'KeyValueOfintVector3DOWqAvU1B'):
                k = int(fnum(txt(kv, 'Key')))
                offs.append((k, vec3(child(kv, 'Value'))))
            guids = []
            for kv in children(child(at, 'SiteTemplateIdentifiers'), 'KeyValueOfintguid'):
                guids.append((int(fnum(txt(kv, 'Key'))), (txt(kv, 'Value') or '').lower()))
            key = (g, (txt(at, 'InternalID') or '').lower())
            by_guid[key] = {
                'name': txt(child(r, 'Payload'), 'ObjectName'),
                'iid': txt(at, 'InternalID'),
                'sites_in': tuple(int(fnum(txt(at, 'SitesIn%s' % a), 1) or 1) for a in 'XYZ'),
                'spacing': tuple(fnum(txt(at, 'SiteSpacingIn%s' % a)) for a in 'XYZ'),
                'offsets': offs, 'guids': guids,
            }

    print('%-38s %-10s %-24s %s' % ('component', 'sites_in', 'offset-nonzero count', 'period test'))
    interesting = []
    for (g, iid), d in by_guid.items():
        sx, sy, sz = d['sites_in']
        if sy <= 1 and sx <= 1:
            continue
        nz = [k for k, v in d['offsets'] if any(abs(c) > 0 for c in v)]
        if len(nz) < 3:
            continue
        # period of the y-only hypothesis: values are a function of key % sy ?
        seq = [d['offsets'][k][1] if k < len(d['offsets']) else (0, 0, 0)
               for k in range(len(d['offsets']))]
        per = _period(seq)
        interesting.append((d['name'], d['sites_in'], len(nz), per, sx, sy, sz))
    for name, si, nz, per, sx, sy, sz in interesting:
        verdict = []
        if per == sy:
            verdict.append('period==Sy')
        if per == sx:
            verdict.append('period==Sx')
        print('%-38s %-10s %-24d period=%-4d Sx=%d Sy=%d Sz=%d  %s'
              % ((name or '')[:38], str(si), nz, per, sx, sy, sz, ','.join(verdict)))
    print('\ndistinct xsit per key-pattern (period detection):')
    for (g, iid), d in by_guid.items():
        sx, sy, sz = d['sites_in']
        gs = [v for _, v in d['guids']]
        if len(set(gs)) < 2 or sy <= 1 and sx <= 1:
            continue
        per = _period(gs)
        print('  %-38s S=%s keys=%d distinct=%d period=%d %s'
              % ((d['name'] or '')[:38], d['sites_in'], len(gs), len(set(gs)), per,
                 ('Sy' if per == sy else ('Sx' if per == sx else '?'))))


def _period(seq):
    n = len(seq)
    for p in range(1, n // 2 + 1):
        if all(seq[i] == seq[i % p] for i in range(n)):
            return p
    return n


def dumpws(path):
    r = parse(path)
    for e in r.iter():
        if tag(e) == 'KeyValueOfintSite1z8Zwvmi':
            print(ET.tostring(child(e, 'Value'), encoding='unicode')[:4000])
            break
    for e in r.iter():
        if tag(e) == 'Value' and child(e, 'Frame') is not None:
            f = child(e, 'Frame')
            s = ET.tostring(f, encoding='unicode')
            print('---- FRAME (first 3000) ----')
            print(s[:3000])
            break


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'catalogue'
    if cmd == 'catalogue':
        catalogue()
    elif cmd == 'grids':
        grids()
    elif cmd == 'order':
        order()
    elif cmd == 'dumpws':
        dumpws(sys.argv[2])
    else:
        print(__doc__)

