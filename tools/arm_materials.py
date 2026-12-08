# -*- coding: utf-8 -*-
"""把手臂 x3d 的**真值材质**写进场景节点（替掉按 group 猜的 0.648）。

用法：
    python tools/arm_materials.py                      # 只打印对照表
    python tools/arm_materials.py --apply              # 写 out/scene_nl_mat.json

原理（实测）：场景里手臂是"一个 Shape 一个节点"，命名 `arm_<key>_<file>_<NNN>`，
NNN 就是 x3d 里的 Shape 序号；所以按文档序取该 Shape 的材質色即可，
不需要重导几何、不会动到摆位。
x3d 通路只认 `diffuseColor`（`X3dConverter::ConvertMaterial` 代码级），
没有 `<Material>` 的 Shape 落到默认 `Colors.LightGray #D3D3D3`。
"""
from __future__ import annotations
import argparse, json, os, re, sys
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
from core import paths  # noqa: E402

#: 手臂 x3d 的四个子目录名（目录本身来自 paths.cid_meta_dir()）
ARM_FILES = {
    'liha':   ('Liha', 'LiHaVx.x3d'),
    'mca96':  ('Mca96', 'Mca96.x3d'),
    'mca384': ('Mca384', 'Mca384Vx.x3d'),
    'cga':    ('Cga', 'CgaVx.x3d'),
}
DEFAULT = (0.8275, 0.8275, 0.8275)      # Colors.LightGray = #D3D3D3


def sn(t):
    return t.split('}')[-1]


def color_of(matel, defs):
    if matel is None:
        return DEFAULT
    if matel.get('USE'):
        matel = defs.get(matel.get('USE'))
        if matel is None:
            return DEFAULT
    s = matel.get('diffuseColor')
    if not s:
        return DEFAULT
    v = [float(x) for x in s.replace(',', ' ').split()]
    if len(v) < 3:
        return DEFAULT
    return (round(v[0], 4), round(v[1], 4), round(v[2], 4))


def scan(path):
    root = ET.parse(path).getroot()
    defs = {}
    for el in root.iter():
        d = el.get('DEF')
        if d:
            defs[d] = el
    rows = []
    for el in root.iter():
        if sn(el.tag) != 'Shape':
            continue
        has_geo = False
        matel = None
        for sub in el.iter():
            t = sn(sub.tag)
            if t == 'Material' and matel is None:
                matel = sub
            if t == 'IndexedFaceSet':
                has_geo = True
        rows.append((color_of(matel, defs) if has_geo else None, has_geo))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true')
    ap.add_argument('--scene', default='out/scene_nl.json')
    ap.add_argument('--out', default='out/scene_nl_mat.json')
    a = ap.parse_args()

    # 手臂模型在 Tecan 的 meta 目录里（环境变量 FLUENT_CID_META）
    meta = paths.cid_meta_dir(must_exist=False)
    if not meta:
        print('找不到 Tecan meta 目录：请设置环境变量 FLUENT_CID_META '
              r'指向 ...\Tecan\CID\Core\Recent\Data\meta（默认值见 core/paths.py）')
        return 2
    arm_x3d = {k: os.path.join(meta, *v) for k, v in ARM_FILES.items()}

    table = {}
    for key, p in arm_x3d.items():
        if not os.path.exists(p):
            print('缺 %s' % p); continue
        rows = scan(p)
        geo = [r for r in rows if r[1]]
        table[key] = {'file': p, 'shapes': len(rows), 'with_geo': len(geo),
                      'colors': {str(i): c for i, (c, g) in enumerate(rows) if g}}
        from collections import Counter
        cnt = Counter('#%02X%02X%02X' % tuple(int(round(x * 255)) for x in c) for c, g in geo)
        print('%-7s Shape %4d  有几何 %4d  材质 %s' % (key, len(rows), len(geo), cnt.most_common(6)))

    if not a.apply:
        return 0

    doc = json.load(open(a.scene, encoding='utf-8'))
    n_ok = n_miss = 0
    for n in doc['nodes']:
        m = str(n.get('mesh') or '')
        mm = re.match(r'^arm_([a-z0-9]+)_[a-z0-9_]*?_(\d{3})$', m)
        if not mm:
            continue
        key, idx = mm.group(1), mm.group(2)
        t = table.get(key)
        if not t:
            n_miss += 1; continue
        c = t['colors'].get(str(int(idx)))
        if c is None:
            n_miss += 1; continue
        n['color'] = [c[0], c[1], c[2]]
        n['color_src'] = 'x3d_material'
        n_ok += 1
    print('手臂节点写入真值材质 %d 个，未匹配 %d 个' % (n_ok, n_miss))
    json.dump(doc, open(a.out, 'w', encoding='utf-8'), ensure_ascii=False)
    print('-> %s（%d 节点）' % (a.out, len(doc['nodes'])))
    json.dump(table, open('out/arm_materials.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    return 0


if __name__ == '__main__':
    sys.exit(main())
