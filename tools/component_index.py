# -*- coding: utf-8 -*-
"""Index every worktable component (.xcmp): name, group, dimension, renderer mesh.

Writes out/component_index.json:
  {guid: {name, functional_group, footprint, dim:[x,y,z], mesh_guid, mesh_name,
          decoded_obj: path|null, tris: int|null}}

Mesh availability is checked against the scratch OBJ dir (``MESH_CLEAN_DIR``,
optional) and ``assets/meshes``.
"""
import glob
import json
import os
import sys
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
from core import paths  # noqa: E402

DATA = paths.worktable_root()          # 不存在 -> 中文提示 + 退出（不打印堆栈）
CLEAN = paths.mesh_clean_dir(must_exist=False)      # 开发期临时目录，通常为 None
ASSETS = paths.meshes_assets_dir(must_exist=False)


def tag(e):
    return e.tag.split('}')[-1]


def cget(e, name):
    if e is None:
        return None
    for k in e:
        if tag(k) == name:
            return k
    return None


def ctext(e, name):
    k = cget(e, name)
    return None if k is None else (k.text or '').strip()


def fnum(s):
    try:
        return float(s)
    except Exception:
        return None


def obj_tris(path):
    n = 0
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as fh:
            for line in fh:
                if line.startswith('f '):
                    n += 1
    except Exception:
        return None
    return n


def main():
    out = {}
    for p in sorted(glob.glob(os.path.join(DATA, 'Components', '*.xcmp'))):
        guid = os.path.basename(p)[:-5].lower()
        try:
            root = ET.parse(p).getroot()
        except Exception:
            continue
        name = ''
        for e in root.iter():
            if tag(e) == 'ObjectName':
                name = (e.text or '').strip()
                break
        # mesh reference: Reference{TypeId=WorktableMesh}
        mesh_guid = mesh_name = None
        for e in root.iter():
            if tag(e) == 'Reference':
                if ctext(e, 'TypeId') == 'WorktableMesh':
                    mesh_guid = (ctext(e, 'Guid') or '').lower() or None
                    mesh_name = ctext(e, 'ObjectName')
                    break
        tpl = None
        for e in root.iter():
            if tag(e) == 'CarrierOrLabwareTemplate':
                tpl = e
                break
        dim = None
        fg = fp = None
        if tpl is not None:
            d = cget(tpl, 'Dimension')
            if d is not None:
                dim = [fnum(ctext(d, 'X')), fnum(ctext(d, 'Y')), fnum(ctext(d, 'Z'))]
            fg = ctext(tpl, 'FunctionalGroup')
            fp = ctext(tpl, 'FootPrint')
            if not mesh_name:
                mesh_name = ctext(tpl, 'Renderer')
        obj = None
        for d in (CLEAN, ASSETS):
            if mesh_guid and d:
                q = os.path.join(d, mesh_guid + '.obj')
                if os.path.exists(q):
                    obj = q
                    break
        out[guid] = dict(name=name, functional_group=fg, footprint=fp, dim=dim,
                         mesh_guid=mesh_guid, mesh_name=mesh_name,
                         decoded_obj=obj, tris=(obj_tris(obj) if obj else None))
    dst = os.path.join(HERE, 'out', 'component_index.json')
    with open(dst, 'w', encoding='utf-8') as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    have = sum(1 for v in out.values() if v['decoded_obj'])
    withmesh = sum(1 for v in out.values() if v['mesh_guid'])
    print('components=%d  with_mesh=%d  decoded=%d -> %s' % (len(out), withmesh, have, dst))
    miss = [v for v in out.values() if v['mesh_guid'] and not v['decoded_obj']]
    print('missing decoded mesh: %d' % len(miss))
    for v in miss[:15]:
        print('   %s %-40s %s' % (v['mesh_guid'], (v['name'] or '')[:40], v['mesh_name']))


if __name__ == '__main__':
    main()
