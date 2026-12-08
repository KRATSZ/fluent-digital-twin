# -*- coding: utf-8 -*-
"""Focused attack on claim 6: the site-array enumeration order.

Three independent probes:
  A) raw SiteOffsets of the multi-axis templates the author cites, block by block
  B) every instantiated multi-axis grid: are the slots fully populated? which keys?
     under Y-fastest vs X-fastest, where do they land, and does that stay inside
     the parent's Dimension?
  C) SiteTemplateIdentifiers pattern period (an independent, non-float signal)

    python probe/review_placement_order.py
"""
import glob
import os as _os  # 原厂路径：环境变量优先，缺省值与厂商默认安装位一致
def _envpath(var, default):
    return _os.environ.get(var) or default
import json
import os
import xml.etree.ElementTree as ET

ROOT = _envpath('FLUENT_WORKTABLE', _envpath('FLUENT_WORKTABLE', 'C:\\ProgramData\\Tecan\\VisionX\\DataBase\\SystemSpecific\\Worktable'))
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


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


def load_templates():
    out = []
    for p in glob.glob(os.path.join(ROOT, 'Components', '*.xcmp')):
        r = ET.parse(p).getroot()
        pl = child(r, 'Payload')
        pd = child(pl, 'PayloadData') or child(r, 'PayloadData')
        clt = child(child(pd, 'WorktableComponent'), 'CarrierOrLabwareTemplate')
        if clt is None:
            continue
        for at in children(child(clt, 'Arrangements'), 'ArrangementTemplate'):
            out.append({
                'file': p,
                'comp': (txt(clt, 'GUID') or '').lower(),
                'name': txt(pl, 'ObjectName'),
                'iid': txt(at, 'InternalID'),
                'pos': vec3(child(at, 'PositionInParent')),
                'si': tuple(int(fnum(txt(at, 'SitesIn%s' % a), 1) or 1) for a in 'XYZ'),
                'sp': tuple(fnum(txt(at, 'SiteSpacingIn%s' % a)) for a in 'XYZ'),
                'dim': vec3(child(clt, 'Dimension')),
                'offs': [(int(fnum(txt(kv, 'Key'))), vec3(child(kv, 'Value')))
                         for kv in children(child(at, 'SiteOffsets'), 'KeyValueOfintVector3DOWqAvU1B')],
                'guids': [(int(fnum(txt(kv, 'Key'))), (txt(kv, 'Value') or '').lower())
                          for kv in children(child(at, 'SiteTemplateIdentifiers'), 'KeyValueOfintguid')],
            })
    return out


def probe_a(tmpls):
    print('== A. raw SiteOffsets blocks (author cites these as proof of Y-fastest) ==')
    want = {'4x24 13x100mm Tube Runner', '24 Eppendorf Adapter', '1x24 Tube Rack 13mm',
            '3x32 10mm Tube Runner', '2x12 3ml to 4ml Tilted Vial Runner', '6x16 16x100mm Tube Runner'}
    seen = set()
    for t in tmpls:
        if t['name'] not in want or t['name'] in seen:
            continue
        sx, sy, sz = t['si']
        if sx * sy != len(t['offs']):
            continue
        seen.add(t['name'])
        print('\n%s  S=%s sp=%s dim=%s  n_offsets=%d' % (t['name'], t['si'], t['sp'], t['dim'], len(t['offs'])))
        vals = [v for _, v in sorted(t['offs'])]
        print('  all values (x,y,z) rounded 9dp:')
        for b in range(sx):
            blk = vals[b * sy:(b + 1) * sy]
            print('   block %d (keys %3d..%3d): %s' % (b, b * sy, b * sy + sy - 1,
                                                       [tuple(round(c, 9) for c in v) for v in blk][:6]))
        # is block 0 == block 1 == ... ?
        blocks = [vals[b * sy:(b + 1) * sy] for b in range(sx)]
        same = all(blocks[0] == b for b in blocks[1:])
        print('  identical across the %d x-blocks: %s' % (sx, same))
        # does value depend only on key%sy (period sy)?
        per = None
        for p in range(1, len(vals) + 1):
            if all(vals[i] == vals[i % p] for i in range(len(vals))):
                per = p
                break
        print('  exact repeat period: %s (Sy=%d, Sx*Sy=%d)' % (per, sy, sx * sy))


def probe_b(tmpls):
    print('\n== B. instantiated multi-axis grids: full or partial? ==')
    multi = {}
    for t in tmpls:
        if sum(1 for v in t['si'] if v > 1) >= 2:
            multi[(t['comp'], t['iid'])] = t
    hits = []
    for p in sorted(glob.glob(os.path.join(ROOT, 'Workspaces', '*.xwsp'))):
        r = ET.parse(p).getroot()
        par = {c: e for e in r.iter() for c in e}
        # map every container element -> its own component guid
        # container = Frame or ConnectedComponent; for CC the guid is a child
        def compguid(c):
            if tag(c) == 'Frame':
                return (txt(c, 'CarrierOrLabwareTemplateGUID') or '').lower()
            return (txt(c, 'CarrierOrLabwareTemplateGUID') or '').lower()

        for e in r.iter():
            if tag(e) in ('Frame', 'ConnectedComponent'):
                g = compguid(e)
                if not g:
                    continue
                for arr in children(child(e, 'Arrangements'), 'Arrangement'):
                    tid = (txt(arr, 'TemplateID') or '').lower()
                    key = (g, tid)
                    if key not in multi:
                        continue
                    keys = [int(fnum(txt(kvs, 'Key')))
                            for kvs in children(child(arr, 'Sites'), 'KeyValueOfintSite1z8Zwvmi')]
                    hits.append((os.path.basename(p), multi[key], sorted(keys), len(keys)))
    if not hits:
        print('  none instantiated')
        return
    for ws, t, keys, n in hits:
        sx, sy, sz = t['si']
        full = sx * sy * sz
        print('\n  ws=%s' % ws[:12])
        print('   %s  S=%s  dim=%s  pos=%s' % (t['name'], t['si'], t['dim'], t['pos']))
        print('   instantiated keys n=%d / full=%d  -> %s' % (n, full, 'FULL' if n == full else 'PARTIAL'))
        if n != full:
            print('   keys:', keys)
            # where do they land under each hypothesis?
            for order in ('y', 'x'):
                pts = []
                for k in keys:
                    if order == 'y':
                        iz, r2 = divmod(k, sy and sy or 1)
                        # key = (z*Sx + x)*Sy + y
                        iz, r2 = divmod(k, sx * sy)
                        ix, iy = divmod(r2, sy)
                    else:
                        iz, r2 = divmod(k, sx * sy)
                        iy, ix = divmod(r2, sx)
                    pts.append((round(t['pos'][0] + ix * t['sp'][0], 2),
                                round(t['pos'][1] + iy * t['sp'][1], 2),
                                round(t['pos'][2] + iz * t['sp'][2], 2)))
                xs = sorted(set(p[0] for p in pts))
                ys = sorted(set(p[1] for p in pts))
                inside = all(-1e-6 <= p[0] <= t['dim'][0] + 1e-6 and
                             -1e-6 <= p[1] <= t['dim'][1] + 1e-6 for p in pts)
                print('   order=%s -> %d distinct X, %d distinct Y, inside parent dim: %s'
                      % (order, len(xs), len(ys), inside))
                print('        first 6:', pts[:6])


def probe_c(tmpls):
    print('\n== C. SiteTemplateIdentifiers period (independent of float noise) ==')
    for t in tmpls:
        gs = [g for _, g in sorted(t['guids'])]
        if len(set(gs)) < 2:
            continue
        sx, sy, sz = t['si']
        per = None
        for p2 in range(1, len(gs) + 1):
            if all(gs[i] == gs[i % p2] for i in range(len(gs))):
                per = p2
                break
        print('  %-38s S=%s keys=%d distinct=%d period=%d -> %s'
              % ((t['name'] or '')[:38], t['si'], len(gs), len(set(gs)), per,
                 'Sy' if per == sy else ('Sx' if per == sx else 'neither')))


if __name__ == '__main__':
    t = load_templates()
    probe_a(t)
    probe_b(t)
    probe_c(t)

