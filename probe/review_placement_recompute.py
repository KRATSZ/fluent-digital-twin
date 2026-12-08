# -*- coding: utf-8 -*-
"""Independent recomputation + falsification harness for
out/wt_full.json (1080_RGA_MCA96Gripper_FCA) and out/wt_tree.json.

Never imports servers/fluent-mcp/core/worktable.py -- the whole placement chain is
re-implemented here from raw XML so results are independent.

    python probe/review_placement_recompute.py ancestry
    python probe/review_placement_recompute.py diff    <xwsp> <json>
    python probe/review_placement_recompute.py allws
    python probe/review_placement_recompute.py phys    <json>
    python probe/review_placement_recompute.py order   <xwsp> <json>
    python probe/review_placement_recompute.py posource <json>
"""
import glob
import os as _os  # 原厂路径：环境变量优先，缺省值与厂商默认安装位一致
def _envpath(var, default):
    return _os.environ.get(var) or default
import json
import math
import os
import random
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict

ROOT = _envpath('FLUENT_WORKTABLE', _envpath('FLUENT_WORKTABLE', 'C:\\ProgramData\\Tecan\\VisionX\\DataBase\\SystemSpecific\\Worktable'))
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IDENT3 = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


# ------------------------------------------------------------------ helpers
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


def mm(a, b):
    return tuple(tuple(sum(a[r][k] * b[k][c] for k in range(4)) for c in range(4))
                 for r in range(4))


def frame4(pos, rot):
    r = rot or IDENT3
    return ((r[0][0], r[0][1], r[0][2], pos[0]),
            (r[1][0], r[1][1], r[1][2], pos[1]),
            (r[2][0], r[2][1], r[2][2], pos[2]),
            (0.0, 0.0, 0.0, 1.0))


def apply4(m, p):
    return tuple(m[i][0] * p[0] + m[i][1] * p[1] + m[i][2] * p[2] + m[i][3] for i in range(3))


# ------------------------------------------------------- own data caches
class Store(object):
    def __init__(self, root=ROOT):
        self.root = root
        self._c = {}
        self._s = {}
        self._k = None

    def comp(self, guid):
        g = (guid or '').lower()
        if g in self._c:
            return self._c[g]
        p = os.path.join(self.root, 'Components', g + '.xcmp')
        v = None
        if os.path.exists(p):
            r = ET.parse(p).getroot()
            pl = child(r, 'Payload')
            pd = child(pl, 'PayloadData') or child(r, 'PayloadData')
            clt = child(child(pd, 'WorktableComponent'), 'CarrierOrLabwareTemplate')
            if clt is not None:
                arrs = {}
                for at in children(child(clt, 'Arrangements'), 'ArrangementTemplate'):
                    arrs[(txt(at, 'InternalID') or '').lower()] = {
                        'pos': vec3(child(at, 'PositionInParent')),
                        'si': tuple(int(fnum(txt(at, 'SitesIn%s' % a), 1) or 1) for a in 'XYZ'),
                        'sp': tuple(fnum(txt(at, 'SiteSpacingIn%s' % a)) for a in 'XYZ'),
                        'guids': {int(fnum(txt(kv, 'Key'))): (txt(kv, 'Value') or '').lower()
                                  for kv in children(child(at, 'SiteTemplateIdentifiers'),
                                                     'KeyValueOfintguid')},
                        'offs': {int(fnum(txt(kv, 'Key'))): vec3(child(kv, 'Value'))
                                 for kv in children(child(at, 'SiteOffsets'),
                                                    'KeyValueOfintVector3DOWqAvU1B')},
                    }
                v = {'guid': (txt(clt, 'GUID') or g).lower(),
                     'name': txt(pl, 'ObjectName'),
                     'dim': vec3(child(clt, 'Dimension')),
                     'arrs': arrs}
        self._c[g] = v
        return v

    def site(self, guid):
        g = (guid or '').lower()
        if g in self._s:
            return self._s[g]
        p = os.path.join(self.root, 'Sites', g + '.xsit')
        v = None
        if os.path.exists(p):
            r = ET.parse(p).getroot()
            pl = child(r, 'Payload')
            pd = child(pl, 'PayloadData') or child(r, 'PayloadData')
            st = child(child(pd, 'WorktableSite'), 'SiteTemplate')
            if st is not None:
                v = {'guid': g, 'type': txt(st, 'TypeName'),
                     'dim': vec3(child(st, 'Dimension')),
                     'rot': mat3(child(st, 'Orientation')) or IDENT3,
                     'ignore': (txt(st, 'IgnoreOrientationOffset') == 'true')}
        self._s[g] = v
        return v

    def conn(self, guid):
        g = (guid or '').lower()
        if g in ('', '00000000-0000-0000-0000-000000000000'):
            return None
        if self._k is None:
            self._k = {}
            for p in glob.glob(os.path.join(self.root, 'Connectors', '*.xcon')):
                r = ET.parse(p).getroot()
                ct = None
                for e in r.iter():
                    if tag(e) == 'ConnectorTemplate':
                        ct = e
                        break
                if ct is None:
                    continue
                cg = (txt(ct, 'GUID') or '').lower()
                self._k[cg] = {'guid': cg,
                               'comp': (txt(ct, 'ComponentGuid') or '').lower(),
                               'site': (txt(ct, 'SiteGuid') or '').lower(),
                               'pos': vec3(child(ct, 'PositionInParent')),
                               'rot': mat3(child(ct, 'Orientation')) or IDENT3}
        return self._k.get(g)


def grid_offset(tmpl, key, order='y'):
    sx, sy, sz = tmpl['si']
    sy = sy or 1
    sz = sz or 1
    if order == 'y':          # claim: key = (z*Sx + x)*Sy + y
        iz, r = divmod(key, sy * sx)
        ix, iy = divmod(r, sy)
    elif order == 'x':        # alternative: key = (z*Sy + y)*Sx + x
        iz, r = divmod(key, sx * sy)
        iy, ix = divmod(r, sx)
    elif order == 'z':        # what worktable.py actually computes: key % Sz first
        iz, r = divmod(key, sz)
        iy, ix = divmod(r, sy)
    elif order == 'zy':       # z fastest, then x: key = (y*Sx + x)*Sz + z
        iz = key % sz
        r = key // sz
        iy, ix = divmod(r, sx)
    else:
        raise ValueError(order)
    return (ix * tmpl['sp'][0], iy * tmpl['sp'][1], iz * tmpl['sp'][2]), (ix, iy, iz)


# --------------------------------------------------- independent expansion
def expand(xwsp, store=None, order='y', collect_issues=None):
    """Return list of root node dicts computed from scratch."""
    store = store or Store()
    root_el = ET.parse(xwsp).getroot()
    ws = None
    for e in root_el.iter():
        if tag(e) == 'WorktableWorkspace':
            ws = e
            break
    container = None
    if ws is not None:
        for cand in ('RuntimeWorkspace', 'Workspace'):
            c = child(ws, cand)
            if c is not None and child(c, 'Worktables') is not None:
                container = c
                break
        if container is None:
            for c in ws:
                if child(c, 'Worktables') is not None:
                    container = c
                    break
    nodes = []
    wts = child(container, 'Worktables')
    for kvt in children(wts, 'KeyValueOfstringWorktable1z8Zwvmi'):
        wt = child(kvt, 'Value')
        if wt is None:
            continue
        pip = child(wt, 'Position_x0020_in_x0020_parent')
        wt_pos = vec3(child(pip, 'origin'))
        wt_rot = mat3(child(pip, 'orientation')) or IDENT3
        m_wt = frame4(wt_pos, wt_rot)
        fr = child(wt, 'Frame')
        if fr is None:
            continue
        fg = (txt(fr, 'CarrierOrLabwareTemplateGUID') or '').lower()
        fc = store.comp(fg)
        node = {'uid': 'wt:' + (txt(kvt, 'Key') or ''), 'kind': 'worktable',
                'template_guid': fg, 'matrix': [list(r) for r in m_wt],
                'local_pos': list(wt_pos), 'size': list(fc['dim']) if fc else None,
                'pos_source': 'worktable' if (any(wt_pos) or wt_rot != IDENT3) else 'none',
                'children': []}
        node['children'] = _expand(store, fr, fc, m_wt, node['uid'], store, order, collect_issues)
        nodes.append(node)
    return nodes


def _expand(st, container, comp, parent_m, parent_uid, store, order, issues, depth=1):
    out = []
    arrs = child(container, 'Arrangements')
    if arrs is None:
        return out
    for arr in children(arrs, 'Arrangement'):
        tid = (txt(arr, 'TemplateID') or '').lower()
        sites = child(arr, 'Sites')
        items = [(int(fnum(txt(kvs, 'Key'))), child(kvs, 'Value'))
                 for kvs in children(sites, 'KeyValueOfintSite1z8Zwvmi')
                 if child(kvs, 'Value') is not None]
        for key, sv in items:
            out.append(_expand_site(st, sv, key, tid, comp, parent_m, parent_uid,
                                   store, order, issues))
    return out


def _expand_site(st, sv, key, tid, comp, parent_m, parent_uid, store, order, issues):
    sg = (txt(sv, 'BaseTemplateGuid') or '').lower()
    site = st.site(sg)
    cc = child(sv, 'ConnectedComponent')
    occupied = cc is not None and len(cc) > 0
    tmpl = comp['arrs'].get(tid) if (comp and tid) else None
    local = (0.0, 0.0, 0.0)
    src = 'none'
    if tmpl is not None:
        g, gi = grid_offset(tmpl, key, order)
        off = tmpl['offs'].get(key, (0.0, 0.0, 0.0))
        local = tuple(tmpl['pos'][i] + g[i] + off[i] for i in range(3))
        src = 'template'
    else:
        if issues is not None:
            issues.append(('unresolved_template', tid, parent_uid))
    rot = IDENT3
    ignore = (txt(sv, 'IgnoreOrientationOffset') == 'true')
    if site is not None and not ignore:
        rot = site['rot']
    m_site = mm(parent_m, frame4(local, rot))
    adj = child(sv, 'Adjustment')
    if adj is not None and len(adj):
        ap = vec3(child(adj, 'origin'))
        ar = mat3(child(adj, 'orientation')) or IDENT3
        if any(abs(v) > 1e-9 for v in ap) or ar != IDENT3:
            m_site = mm(m_site, frame4(ap, ar))
            src = 'adjustment'
    node = {'uid': parent_uid, 'kind': 'site', 'template_guid': sg,
            'matrix': [list(r) for r in m_site], 'local_pos': list(local),
            'size': list(site['dim']) if site else None, 'pos_source': src,
            'site_index': key, 'grid_index': list(gi) if tmpl is not None else None,
            'children': []}
    if not occupied:
        return node
    cg = (txt(cc, 'CarrierOrLabwareTemplateGUID') or '')
    ccomp = st.comp(cg)
    conn = st.conn(txt(sv, 'ConnectorTemplateGuid'))
    cpos = conn['pos'] if conn else (0.0, 0.0, 0.0)
    crot = conn['rot'] if conn else IDENT3
    m_cc = mm(m_site, frame4(cpos, crot))
    cnode = {'uid': parent_uid + '/cc', 'kind': 'component' if ccomp else 'labware',
             'template_guid': cg.lower(), 'matrix': [list(r) for r in m_cc],
             'local_pos': list(cpos), 'size': list(ccomp['dim']) if ccomp else None,
             'pos_source': 'connector' if conn else 'none', 'children': []}
    cnode['children'] = _expand(st, cc, ccomp, m_cc, cnode['uid'], store, order, issues)
    node['children'].append(cnode)
    return node


_ARR_CACHE = {}


# ------------------------------------------------------------------ modes
def walk_json(nodes, fn, parent=None):
    for n in nodes:
        fn(n, parent)
        walk_json(n.get('children') or [], fn, n)


def flatten(nodes):
    out = []

    def f(n, p):
        out.append((n, p))
    walk_json(nodes, f)
    return out


def ancestry():
    """Where do the site instances live that the resolver may not reach?"""
    ws_files = sorted(glob.glob(os.path.join(ROOT, 'Workspaces', '*.xwsp')))
    par_of = {}
    total = Counter()
    for p in ws_files:
        r = ET.parse(p).getroot()
        par = {c: e for e in r.iter() for c in e}
        for e in r.iter():
            if tag(e) == 'KeyValueOfintSite1z8Zwvmi':
                chain = []
                cur = par.get(e)
                while cur is not None:
                    chain.append(tag(cur))
                    cur = par.get(cur)
                # compress chain to the interesting frames
                keypath = '/'.join(reversed(chain[:6]))
                total[keypath] += 1
    for k, v in total.most_common(15):
        print('%6d  %s' % (v, k))
    print('total site instances:', sum(total.values()))


def diff(xwsp, jsonpath):
    d = json.load(open(jsonpath, encoding='utf-8'))
    roots = d['worktables']
    issues = []
    mine = expand(xwsp, collect_issues=issues)
    print('independent roots: %d ; json roots: %d' % (len(mine), len(roots)))
    a = flatten(mine)
    b = flatten(roots)
    print('independent nodes: %d ; json nodes: %d' % (len(a), len(b)))
    if len(a) != len(b):
        print('!! node count mismatch')
    maxd = 0.0
    worst = None
    first = None
    n = min(len(a), len(b))
    for i in range(n):
        na, nb = a[i][0], b[i][0]
        if na['template_guid'] != (nb.get('template_guid') or '').lower() and \
                na['template_guid'] != (nb.get('component_guid') or '').lower():
            if first is None:
                first = (i, na['template_guid'], nb.get('template_guid'),
                         nb.get('component_guid'), nb.get('name'))
            continue
        ma, mb = na['matrix'], nb['matrix']
        for r in range(3):
            for c in range(4):
                dv = abs(ma[r][c] - mb[r][c])
                if dv > maxd:
                    maxd = dv
                    worst = (i, nb.get('uid'), nb.get('name'), r, c, ma[r][c], mb[r][c])
    print('max |matrix delta| = %.3e  at node %s' % (maxd, worst))
    if first:
        print('first template mismatch:', first)
    print('unresolved templates:', Counter([i[1] for i in issues]).most_common(5))


def allws():
    """Per workspace: site instances present in XML vs nodes reached by expansion,
    plus how many multi-axis grids are instantiated."""
    ws_files = sorted(glob.glob(os.path.join(ROOT, 'Workspaces', '*.xwsp')))
    tot_xml = tot_mine = 0
    bad = []
    multi_axis_used = Counter()
    store = Store()
    multi = set()
    for p in glob.glob(os.path.join(ROOT, 'Components', '*.xcmp')):
        c = store.comp(os.path.basename(p)[:-5])
        if not c:
            continue
        for iid, t in c['arrs'].items():
            if sum(1 for v in t['si'] if v > 1) >= 2:
                multi.add(c['guid'])
    for p in ws_files:
        r = ET.parse(p).getroot()
        n_xml = sum(1 for e in r.iter() if tag(e) == 'KeyValueOfintSite1z8Zwvmi')
        roots = expand(p, store)
        n_mine = sum(1 for n, _ in flatten(roots) if n['kind'] == 'site')
        tot_xml += n_xml
        tot_mine += n_mine
        if n_mine != n_xml:
            bad.append((os.path.basename(p), n_xml, n_mine))
        for n, par in flatten(roots):
            if n['kind'] == 'component' and n['template_guid'] in multi:
                multi_axis_used[n['template_guid']] += 1
    print('site instances in XML total: %d ; reached by expansion: %d ; lost: %d'
          % (tot_xml, tot_mine, tot_xml - tot_mine))
    print('workspaces with node-count mismatch: %d' % len(bad))
    for b in bad[:20]:
        print('   %-42s xml=%-5d expanded=%-5d' % b)
    print('multi-axis components instantiated anywhere:', dict(multi_axis_used) or 'NONE')


def bbox_of(n):
    m, s = n['matrix'], n.get('size')
    if not s or not any(s):
        return None
    pts = [apply4(m, (x, y, z)) for x in (0, s[0]) for y in (0, s[1]) for z in (0, s[2])]
    return ([min(p[i] for p in pts) for i in range(3)],
            [max(p[i] for p in pts) for i in range(3)])


def _ancestors(nodes):
    """uid -> set of ancestor uids."""
    out = {}

    def f(n, p):
        out[n['uid']] = (out.get(p['uid'], set()) | {p['uid']}) if p else set()
        for c in n.get('children') or []:
            f(c, n)
    for r in nodes:
        f(r, None)
    return out


def overlap(jsonpath):
    """Sibling/cousin component overlaps only (ancestor-descendant nesting excluded)."""
    d = json.load(open(jsonpath, encoding='utf-8'))
    roots = d['worktables']
    anc = _ancestors(roots)
    flat = flatten(roots)
    comps = [(n, bbox_of(n)) for n, p in flat
             if n['kind'] in ('component', 'labware', 'component_candidate')]
    comps = [(n, b) for n, b in comps if b]
    print('component-ish nodes with bbox: %d' % len(comps))
    res = []
    for i in range(len(comps)):
        ni, bi = comps[i]
        vi = 1.0
        for k in range(3):
            vi *= max(0.0, bi[1][k] - bi[0][k])
        for j in range(i + 1, len(comps)):
            nj, bj = comps[j]
            if nj['uid'] in anc[ni['uid']] or ni['uid'] in anc[nj['uid']]:
                continue
            inter = 1.0
            for k in range(3):
                inter *= max(0.0, min(bi[1][k], bj[1][k]) - max(bi[0][k], bj[0][k]))
            if inter <= 0:
                continue
            vj = 1.0
            for k in range(3):
                vj *= max(0.0, bj[1][k] - bj[0][k])
            base = min(vi, vj)
            if base <= 0:
                continue
            fr = inter / base
            if fr > 0.30:
                res.append((round(fr, 3), round(inter), ni['name'], ni['uid'],
                            nj['name'], nj['uid'],
                            [round(v, 1) for v in bi[0]], [round(v, 1) for v in bi[1]]))
    res.sort(reverse=True)
    print('NON-NESTED pairs overlapping > 30%% of the smaller box: %d' % len(res))
    for r in res[:30]:
        print('  %.3f inter=%8d  %-30s | %-30s  A=[%s]..[%s]'
              % (r[0], r[1], (r[2] or '')[:30], (r[4] or '')[:30], r[6], r[7]))
        print('        %s / %s' % (r[3], r[5]))


def zchain(jsonpath, k=12):
    d = json.load(open(jsonpath, encoding='utf-8'))
    roots = d['worktables']
    flat = flatten(roots)
    rows = []
    for n, p in flat:
        b = bbox_of(n)
        if b:
            rows.append((b[0][2], b[1][2], n))
    rows.sort(key=lambda r: (r[0], r[2].get("uid") or ""))
    print('%-46s %-9s %-9s %-26s %s' % ('uid', 'zmin', 'zmax', 'name', 'size'))
    for zmin, zmax, n in rows[:k]:
        print('%-46s %-9.1f %-9.1f %-26s %s'
              % (n['uid'][-46:], zmin, zmax, (n['name'] or '')[:26], n.get('size')))
    print('...')
    for zmin, zmax, n in rows[-6:]:
        print('%-46s %-9.1f %-9.1f %-26s %s'
              % (n['uid'][-46:], zmin, zmax, (n['name'] or '')[:26], n.get('size')))


def phys(jsonpath):
    d = json.load(open(jsonpath, encoding='utf-8'))
    roots = d['worktables']
    flat = flatten(roots)
    print('nodes:', len(flat))
    bad_orth = []
    for n, p in flat:
        m = n['matrix']
        R = [[m[r][c] for c in range(3)] for r in range(3)]
        for i in range(3):
            for j in range(3):
                dot = sum(R[i][k] * R[j][k] for k in range(3))
                exp = 1.0 if i == j else 0.0
                if abs(dot - exp) > 1e-6:
                    bad_orth.append((n['uid'], i, j, dot))
        det = (R[0][0] * (R[1][1] * R[2][2] - R[1][2] * R[2][1])
               - R[0][1] * (R[1][0] * R[2][2] - R[1][2] * R[2][0])
               + R[0][2] * (R[1][0] * R[2][1] - R[1][1] * R[2][0]))
        if abs(det - 1.0) > 1e-6:
            bad_orth.append((n['uid'], 'det', det))
    print('orthonormal/det=+1 violations: %d' % len(bad_orth), bad_orth[:5])
    # 2) parent chain
    bad_chain = 0
    worst = (0, None)
    for n, p in flat:
        if p is None:
            continue
        mp, mn = p['matrix'], n['matrix']
        exp = [sum(mp[i][k] * n['local_pos'][k] for k in range(3)) + mp[i][3] for i in range(3)]
        dv = max(abs(exp[i] - mn[i][3]) for i in range(3))
        if dv > 1e-6:
            bad_chain += 1
        if dv > worst[0]:
            worst = (dv, n['uid'])
    print('parent-chain violations: %d  worst=%.3e at %s' % (bad_chain, worst[0], worst[1]))
    # 3) bbox + mechanical sanity
    def bbox(n):
        m, s = n['matrix'], n.get('size')
        if not s:
            return None
        pts = [apply4(m, (x, y, z)) for x in (0, s[0]) for y in (0, s[1]) for z in (0, s[2])]
        return ([min(p[i] for p in pts) for i in range(3)],
                [max(p[i] for p in pts) for i in range(3)])
    lo = [1e18] * 3
    hi = [-1e18] * 3
    for n, p in flat:
        b = bbox(n)
        if not b:
            continue
        for i in range(3):
            lo[i] = min(lo[i], b[0][i])
            hi[i] = max(hi[i], b[1][i])
    print('world bbox min', [round(v, 2) for v in lo], 'max', [round(v, 2) for v in hi])
    print('Z min %.1f  (threshold -200)' % lo[2])
    out_x = [(n['uid'], n['name'], bbox(n)[0][0], bbox(n)[1][0]) for n, p in flat
             if bbox(n) and (bbox(n)[0][0] < -200 or bbox(n)[1][0] > 1979 + 200)]
    print('nodes outside X in [-200, 2179]: %d' % len(out_x))
    for r in out_x[:10]:
        print('   ', r)
    # 4) overlap of component nodes
    comps = [(n, p) for n, p in flat if n['kind'] in ('component',) and n.get('size')]
    print('component nodes with size: %d' % len(comps))
    pairs = []
    for i in range(len(comps)):
        bi = bbox(comps[i][0])
        if not bi:
            continue
        vi = 1.0
        for k in range(3):
            vi *= max(0.0, bi[1][k] - bi[0][k])
        for j in range(i + 1, len(comps)):
            bj = bbox(comps[j][0])
            if not bj:
                continue
            inter = 1.0
            for k in range(3):
                inter *= max(0.0, min(bi[1][k], bj[1][k]) - max(bi[0][k], bj[0][k]))
            if inter <= 0:
                continue
            vj = 1.0
            for k in range(3):
                vj *= max(0.0, bj[1][k] - bj[0][k])
            base = min(vi, vj)
            if base <= 0:
                continue
            frac = inter / base
            if frac > 0.30:
                pairs.append((round(frac, 3), inter, comps[i][0]['name'],
                              comps[i][0]['uid'], comps[j][0]['name'], comps[j][0]['uid']))
    pairs.sort(reverse=True)
    print('component pairs with overlap > 30%% of the smaller box: %d' % len(pairs))
    for r in pairs[:25]:
        print('   %.3f  inter=%9.0f mm3  %-28s vs %-28s' % (r[0], r[1], (r[2] or '')[:28], (r[4] or '')[:28]))


def posource(jsonpath, xwsp=None, n=20, seed=7):
    """Sample nodes and re-derive pos_source from the raw XML."""
    d = json.load(open(jsonpath, encoding='utf-8'))
    flat = flatten(d['worktables'])
    if xwsp is None:
        xwsp = d['meta']['workspace_file']
    r = ET.parse(xwsp).getroot()
    inst = {}
    for e in r.iter():
        if tag(e) == 'KeyValueOfintSite1z8Zwvmi':
            v = child(e, 'Value')
            if v is not None:
                inst[txt(v, 'InternalID') or ''] = v
    sites = [(x, p) for x, p in flat if x['kind'] == 'site']
    comps = [(x, p) for x, p in flat if x['kind'] == 'component']
    random.seed(seed)
    pick = random.sample(sites, min(max(n - 4, 1), len(sites))) + \
        random.sample(comps, min(4, len(comps)))
    print('%-30s %-6s %-16s %-8s %-10s %s'
          % ('uid', 'key', 'pos_source', 'adj?', 'recomputed', 'verdict'))
    bad = 0
    for node, par in pick:
        if node['kind'] == 'component':
            print('%-30s %-6s %-16s %-8s %-10s %s'
                  % (node['uid'][-30:], '-', node['pos_source'], '-',
                     'connector', 'OK' if node['pos_source'] in ('connector', 'none') else 'CHECK'))
            continue
        v = inst.get(node['id'])
        adj_nonid = False
        if v is not None:
            adj = child(v, 'Adjustment')
            if adj is not None and len(adj):
                ap = vec3(child(adj, 'origin'))
                ar = mat3(child(adj, 'orientation')) or IDENT3
                adj_nonid = any(abs(c) > 1e-9 for c in ap) or ar != IDENT3
        expect = 'adjustment' if adj_nonid else 'template'
        ok = (node['pos_source'] == expect)
        if not ok:
            bad += 1
        print('%-30s %-6s %-16s %-8s %-10s %s'
              % (node['uid'][-30:], node.get('site_index'), node['pos_source'],
                 str(adj_nonid), expect, 'OK' if ok else 'MISMATCH'))
    print('sampled %d ; pos_source mismatches: %d' % (len(pick), bad))
    print('pos_source histogram:', dict(Counter(x['pos_source'] for x, _ in flat)))


def order(xwsp, jsonpath):
    """Recompute all coordinates under each candidate enumeration order and report
    the physically implausible ones (positions outside the parent's Dimension)."""
    store = Store()
    for o in ('y', 'x', 'z', 'zy'):
        roots = expand(xwsp, store, order=o)
        flat = flatten(roots)
        viol = []
        for n, p in flat:
            if p is None:
                continue
            # parent component/site box in the parent's own frame
            psize = p.get('size')
            if not psize or not any(psize):
                continue
            # node origin expressed in the parent frame
            mp = p['matrix']
            R = [[mp[r][c] for c in range(3)] for r in range(3)]
            rel = [sum(R[k][i] * (n['matrix'][k][3] - mp[k][3]) for k in range(3)) for i in range(3)]
            out = [i for i in range(3) if rel[i] < -1e-6 or rel[i] > psize[i] + 1e-6]
            if out:
                viol.append((n['kind'], n.get('name'), [round(v, 1) for v in rel],
                             [round(v, 1) for v in psize], out))
        print('order=%-2s : nodes with origin outside parent Dimension: %d' % (o, len(viol)))
        if o != 'y':
            for v in viol[:6]:
                print('     ', v)


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'ancestry'
    if cmd == 'ancestry':
        ancestry()
    elif cmd == 'diff':
        diff(sys.argv[2], sys.argv[3])
    elif cmd == 'allws':
        allws()
    elif cmd == 'phys':
        phys(sys.argv[2])
    elif cmd == 'posource':
        posource(sys.argv[2])
    elif cmd == 'order':
        order(sys.argv[2], sys.argv[3])
    elif cmd == 'overlap':
        overlap(sys.argv[2])
    elif cmd == 'zchain':
        zchain(sys.argv[2])
    else:
        print(__doc__)

