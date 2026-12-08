# -*- coding: utf-8 -*-
"""Numeric claims of probe/FINDINGS_worktable_placement.md, recomputed from raw XML.

    python probe/review_placement_claims.py
"""
import glob
import os as _os  # 原厂路径：环境变量优先，缺省值与厂商默认安装位一致
def _envpath(var, default):
    return _os.environ.get(var) or default
import json
import os
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict

ROOT = _envpath('FLUENT_WORKTABLE', _envpath('FLUENT_WORKTABLE', 'C:\\ProgramData\\Tecan\\VisionX\\DataBase\\SystemSpecific\\Worktable'))
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ZERO = '00000000-0000-0000-0000-000000000000'


def tag(e):
    return e.tag.split('}')[-1] if isinstance(e.tag, str) else ''


def child(e, n):
    if e is None:
        return None
    for k in e:
        if tag(k) == n:
            return k
    return None


def children(e, n):
    return [] if e is None else [k for k in e if tag(k) == n]


def txt(e, n, d=None):
    k = child(e, n)
    return d if k is None else (k.text or '').strip()


def fnum(s, d=0.0):
    try:
        return float(s)
    except (TypeError, ValueError):
        return d


def vec3(e):
    return (fnum(txt(e, 'X')), fnum(txt(e, 'Y')), fnum(txt(e, 'Z')))


def c_mesh_refs():
    """Claim: 6138 mesh references, all present in Meshes/<guid>.xmsh."""
    refs = []
    for p in glob.glob(os.path.join(ROOT, 'Components', '*.xcmp')):
        r = ET.parse(p).getroot()
        for ref in children(child(r, 'Payload'), 'Reference'):
            if txt(ref, 'TypeId') == 'WorktableMesh':
                refs.append(((txt(ref, 'Guid') or '').lower(), p))
    miss = [(g, p) for g, p in refs if not os.path.exists(
        os.path.join(ROOT, 'Meshes', g + '.xmsh'))]
    print('component WorktableMesh refs: %d ; distinct guid: %d ; missing .xmsh: %d'
          % (len(refs), len(set(g for g, _ in refs)), len(miss)))
    # same for sites
    srefs = []
    for p in glob.glob(os.path.join(ROOT, 'Sites', '*.xsit')):
        r = ET.parse(p).getroot()
        for ref in children(child(r, 'Payload'), 'Reference'):
            srefs.append(txt(ref, 'TypeId'))
    print('site Payload/Reference TypeId histogram:', dict(Counter(srefs)),
          ' total', len(srefs))


def c_site_refs():
    n = 0
    per = []
    for p in glob.glob(os.path.join(ROOT, 'Sites', '*.xsit')):
        r = ET.parse(p).getroot()
        k = len([ref for ref in children(child(r, 'Payload'), 'Reference')])
        n += k
        per.append(k)
    print('xsit Payload/Reference total=%d  per-file min=%d max=%d mean=%.1f'
          % (n, min(per), max(per), n / len(per)))


def c_xcon(ws_files):
    """Claim: xcon.SiteGuid == site.BaseTemplateGuid 6860/6860 and
    xcon.ComponentGuid == CC.CarrierOrLabwareTemplateGUID 6835/6860."""
    idx = {}
    for p in glob.glob(os.path.join(ROOT, 'Connectors', '*.xcon')):
        r = ET.parse(p).getroot()
        ct = None
        for e in r.iter():
            if tag(e) == 'ConnectorTemplate':
                ct = e
                break
        if ct is None:
            continue
        g = (txt(ct, 'GUID') or '').lower()
        idx[g] = {'site': (txt(ct, 'SiteGuid') or '').lower(),
                  'comp': (txt(ct, 'ComponentGuid') or '').lower(),
                  'pos': vec3(child(ct, 'PositionInParent'))}
    print('connectors indexed:', len(idx))
    tot = ok_site = ok_comp = 0
    bad = []
    nosite = 0
    for p in ws_files:
        r = ET.parse(p).getroot()
        for e in r.iter():
            if tag(e) != 'KeyValueOfintSite1z8Zwvmi':
                continue
            v = child(e, 'Value')
            if v is None:
                continue
            cc = child(v, 'ConnectedComponent')
            if cc is None or not len(cc):
                continue
            tot += 1
            sg = (txt(v, 'BaseTemplateGuid') or '').lower()
            cg = (txt(v, 'ConnectorTemplateGuid') or '').lower()
            comp = (txt(cc, 'CarrierOrLabwareTemplateGUID') or '').lower()
            c = idx.get(cg)
            if c is None:
                nosite += 1
                continue
            if c['site'] == sg:
                ok_site += 1
            else:
                bad.append(('site', os.path.basename(p)[:8], cg, sg, c['site']))
            if c['comp'] == comp:
                ok_comp += 1
            else:
                bad.append(('comp', os.path.basename(p)[:8], cg, comp, c['comp']))
    print('occupied sites with connector: %d ; connector not found: %d' % (tot, nosite))
    print('xcon.SiteGuid == BaseTemplateGuid: %d/%d' % (ok_site, tot))
    print('xcon.ComponentGuid == CC.CarrierOrLabwareTemplateGUID: %d/%d' % (ok_comp, tot))
    cc = Counter([(b[0], b[2], b[3], b[4]) for b in bad if b[0] == 'comp'])
    print('mismatching (kind, connector, workspace_guid, xcon_guid):')
    for k, v in cc.most_common(6):
        print('   %-4s n=%-3d %s  ws=%s  xcon=%s' % (k[0], v, k[1], k[2], k[3]))
    return idx


def c_rt_workspace(ws):
    """RuntimeWorkspace counters + shell candidates (claim 4 / claim 6)."""
    r = ET.parse(ws).getroot()
    site_kv = [e for e in r.iter() if tag(e) == 'KeyValueOfintSite1z8Zwvmi']
    live = 0
    par = {c: e for e in r.iter() for c in e}
    for e in site_kv:
        cur, dead = e, False
        while cur is not None:
            if tag(cur) == 'DeletedLabwareHistory':
                dead = True
                break
            cur = par.get(cur)
        if not dead:
            live += 1
    cc_all = [e for e in r.iter() if tag(e) == 'ConnectedComponent']
    cc_nonempty = 0
    for e in cc_all:
        if not len(e):
            continue
        cur, dead = e, False
        while cur is not None:
            if tag(cur) == 'DeletedLabwareHistory':
                dead = True
                break
            cur = par.get(cur)
        if not dead:
            cc_nonempty += 1
    lab = 0
    for e in r.iter():
        if tag(e) == 'LabwareName':
            for kv in e.iter():
                if tag(kv) == 'Value' and (kv.text or '').strip():
                    lab += 1
                    break
    print('RT workspace %s' % os.path.basename(ws))
    print('  live site instances: %d ; live non-empty CC: %d ; non-empty LabwareName: %d'
          % (live, cc_nonempty, lab))
    # shell candidates: empty sites + default connectors of their xsit
    conn_by_site = defaultdict(list)
    isdef = {}
    for p in glob.glob(os.path.join(ROOT, 'Connectors', '*.xcon')):
        r2 = ET.parse(p).getroot()
        ct = None
        for e in r2.iter():
            if tag(e) == 'ConnectorTemplate':
                ct = e
                break
        if ct is None:
            continue
        g = (txt(ct, 'GUID') or '').lower()
        sg = (txt(ct, 'SiteGuid') or '').lower()
        d = (txt(ct, 'IsDefaultConnector') == 'true')
        isdef[g] = d
        if d:
            conn_by_site[sg].append(g)
    emp = []
    for e in site_kv:
        v = child(e, 'Value')
        if v is None:
            continue
        cc = child(v, 'ConnectedComponent')
        if cc is not None and len(cc):
            continue
        sg = (txt(v, 'BaseTemplateGuid') or '').lower()
        ds = conn_by_site.get(sg, [])
        if ds:
            emp.append((sg, len(ds)))
    hist = Counter([n for _, n in emp])
    print('  empty sites with >=1 default connector: %d ; default-count histogram: %s'
          % (len(emp), dict(sorted(hist.items()))))
    print('  empty sites with exactly 1 default (--expand-defaults would add): %d'
          % sum(1 for _, n in emp if n == 1))
    print('  max defaults on one site: %d (%s)'
          % (max(hist) if hist else 0,
             [s for s, n in emp if n == (max(hist) if hist else 0)][:3]))
    # compare with produced json
    j = os.path.join(HERE, 'out', 'wt_tree.json')
    if os.path.exists(j):
        d = json.load(open(j, encoding='utf-8'))
        print('  wt_tree.json shell_candidates: %d ; nodes: %d'
              % (len(d.get('shell_candidates') or []),
                 d['meta']['stats']['node_count']))


def c_1080grid():
    g = '11111111-1234-aaaa-ffff-000000000001'
    p = os.path.join(ROOT, 'Components', g + '.xcmp')
    r = ET.parse(p).getroot()
    pl = child(r, 'Payload')
    pd = child(pl, 'PayloadData')
    clt = child(child(pd, 'WorktableComponent'), 'CarrierOrLabwareTemplate')
    print('1080 Base Unit: dim=%s name=%s' % (vec3(child(clt, 'Dimension')),
                                              txt(pl, 'ObjectName')))
    for at in children(child(clt, 'Arrangements'), 'ArrangementTemplate'):
        si = [txt(at, 'SitesIn%s' % a) for a in 'XYZ']
        sp = [txt(at, 'SiteSpacingIn%s' % a) for a in 'XYZ']
        pos = vec3(child(at, 'PositionInParent'))
        n_off = len(children(child(at, 'SiteOffsets'), 'KeyValueOfintVector3DOWqAvU1B'))
        if int(fnum(si[0])) > 1 or int(fnum(si[1])) > 1:
            print('  tmpl %-38s S=%s sp=%s pos=%s offsets=%d  -> X span %.1f..%.1f'
                  % ((txt(at, 'InternalID') or '')[:38], si, sp, pos, n_off,
                     pos[0], pos[0] + max(0, int(fnum(si[0])) - 1) * fnum(sp[0])))


def c_offsets():
    """Claim 5.3: SiteOffsets non-zero entries are 146, magnitude 0.001-0.005 mm."""
    tot = nz = 0
    mx = 0.0
    big = Counter()
    for p in glob.glob(os.path.join(ROOT, 'Components', '*.xcmp')):
        r = ET.parse(p).getroot()
        name = txt(child(r, 'Payload'), 'ObjectName')
        for e in r.iter():
            if tag(e) != 'KeyValueOfintVector3DOWqAvU1B':
                continue
            tot += 1
            v = vec3(child(e, 'Value'))
            m = max(abs(c) for c in v)
            if m > 0:
                nz += 1
                mx = max(mx, m)
                if m > 0.005:
                    big[(name, tuple(round(c, 3) for c in v))] += 1
    print('SiteOffsets entries: %d ; non-zero: %d ; max |component| = %.3f mm'
          % (tot, nz, mx))
    print('entries with |component| > 0.005 mm:')
    for k, v in big.most_common(8):
        print('   n=%-3d %-40s %s' % (v, (k[0] or '')[:40], k[1]))


def c_bounds():
    p = os.path.join(HERE, 'out', 'bounds_check.json')
    rows = json.load(open(p, encoding='utf-8'))
    print('bounds_check.json rows: %d' % len(rows))
    rs = sorted(r['ratio'] for r in rows)
    print('  ratio min=%.4f median=%.4f max=%.4f' % (rs[0], rs[len(rs) // 2], rs[-1]))
    # per-axis comparison: sorted(mesh ext) vs sorted(size)
    worst = []
    for r in rows:
        e = sorted(r['mesh_ext'])
        s = sorted([x for x in r['size'] if x])
        while len(s) < 3:
            s.append(0.0)
        d = [abs(e[i] - s[i]) for i in range(3)]
        rel = max(d[i] / max(s[i], 1e-9) for i in range(3))
        worst.append((round(rel, 3), r['name'], e, s))
    worst.sort(reverse=True)
    print('  worst per-axis relative deviation (sorted axes):')
    for w in worst[:8]:
        print('     %.3f  %-40s mesh=%s size=%s' % (w[0], (w[1] or '')[:40], w[2], w[3]))
    # does the metric compare only the max axis?  show how many rows differ on the
    # 2nd/3rd axis while ratio stays ~1
    bad_shape = [w for w in worst if w[0] > 0.02]
    print('  rows whose axis-wise deviation exceeds 2%%: %d' % len(bad_shape))


def c_ws_counts(ws):
    """Claim 4: 400 nodes / 338 sites / 61 cc / 62 labware for the RT workspace."""
    j = os.path.join(HERE, 'out', 'wt_tree.json')
    if not os.path.exists(j):
        print('wt_tree.json missing')
        return
    d = json.load(open(j, encoding='utf-8'))
    st = d['meta']['stats']
    print('wt_tree.json: node_count=%s by_kind=%s sites=%s pos_source=%s rot=%s'
          % (st['node_count'], st['by_kind'], st['sites'], st['by_pos_source'],
             st['by_rot_z_deg']))
    print('  by_depth=%s' % (st['by_depth'],))
    print('  bbox=%s' % (st['bbox_mm'],))
    print('  meta.workspace_file=%s' % os.path.basename(d['meta']['workspace_file']))
    print('  store_statistics=%s' % json.dumps(d['meta'].get('store_statistics'), ensure_ascii=False))


if __name__ == '__main__':
    ws_rt = os.path.join(ROOT, 'Workspaces', '00000001-4321-aaaa-ffff-000000000000.xwsp')
    ws_full = os.path.join(ROOT, 'Workspaces', '5508f783-2f47-4d9d-b4f0-d8b1d8604c3f.xwsp')
    allws = sorted(glob.glob(os.path.join(ROOT, 'Workspaces', '*.xwsp')))
    print('### mesh refs')
    c_mesh_refs()
    print('\n### xsit reference counts (FINDINGS says 912)')
    c_site_refs()
    print('\n### connector <-> workspace consistency')
    c_xcon(allws)
    print('\n### RuntimeWorkspace counters + shell candidates')
    c_rt_workspace(ws_rt)
    print('\n### 1080 base unit grid')
    c_1080grid()
    print('\n### SiteOffsets magnitudes')
    c_offsets()
    print('\n### bounds_check.json')
    c_bounds()
    print('\n### wt_tree.json stats')
    c_ws_counts(ws_rt)
