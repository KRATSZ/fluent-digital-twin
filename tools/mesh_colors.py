# -*- coding: utf-8 -*-
"""从 `.xmsh` 里提取**每个网格部件的材质颜色**（ARGB）。

之前（第 81 轮）判断"颜色只能近似"，第 91 轮发现 `Mesh3D` 的成员表里就有
`color` / `material` / `textureCoords`，实际解码时 `class_names` 里也出现了
`Color` 与 `Material3D` —— 颜色**在数据里**，只是我们的解码器只取了几何。

本工具把它取出来：

    Mesh3D.material  ->  Material3D  ->  diffuse / ambient / specular / emissive 各是一个 Color
    Color 记录的原始字节里，ARGB 是一个 int32（例如 A6A6A6FF = RGB(166,166,166)）

    Material3D 的成员顺序是固定的：
      ambient, diffuse, specular, emissive, shininess, textureFile, transparent, transparentColor

用法:
    python tools/mesh_colors.py                      # 抽查几个网格
    python tools/mesh_colors.py --json out/colors.json
    python tools/mesh_colors.py --limit 40
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import struct
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
from core import paths  # noqa: E402

#: 环境变量 FLUENT_MESH_DB（默认 ...\Worktable\Meshes）
MESH_DIR = paths.meshes_db()
COLOR_MEMBERS = ('ambient', 'diffuse', 'specular', 'emissive')


def argb_of(raw):
    """Color 记录的原始字节里，ARGB 是尾部 12 字节的第一个 int32。"""
    if len(raw) < 12:
        return None
    return struct.unpack('<I', raw[-12:-8])[0]


def split_argb(v):
    return ((v >> 24) & 0xFF, (v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF)


def colors_of(path):
    from core import xmsh
    shell = xmsh.read_xmsh(path)
    off, payload, _ = xmsh.find_payload(shell['blob'])
    if payload is None:
        return None, 'no payload'
    st = xmsh.load_nrbf(payload)
    colors = [r for r in st.records if r.short_name() == 'Color']
    mats = [r for r in st.records if r.short_name() == 'Material3D']
    meshes = [r for r in st.records if r.short_name() == 'Mesh3D']

    # NRBF 里同一对象只序列化一次，后面都是 MemberReference（rt=9, ref=<oid>）
    by_oid = {}
    for r in st.records:
        if getattr(r, "oid", None) is not None:
            by_oid[r.oid] = r

    def deref(rec):
        if rec is not None and getattr(rec, "rt", None) == 9 and getattr(rec, "ref", None) is not None:
            return by_oid.get(rec.ref)
        return rec

    # 先给每个 Color 记录算出 ARGB（用记录在 payload 里的偏移区间）
    argb = {}
    for c in colors:
        v = argb_of(payload[c.offset:c.end])
        if v is not None:
            argb[id(c)] = v

    out = []
    for mi, mesh in enumerate(meshes):
        rec = {'index': mi, 'materials': {}}
        mv = mesh.values or []
        # Mesh3D 成员表里第 6 个是 material（见 MESH3D_MEMBERS）
        try:
            idx = xmsh.MESH3D_MEMBERS.index('material')
        except ValueError:
            idx = -1
        mat = None
        if 0 <= idx < len(mv):
            for r in mv[idx]:
                cand = deref(r)
                if cand is not None and getattr(cand, 'short_name', lambda: '')() == 'Material3D':
                    mat = cand
                    break
        if mat is None:
            rec['note'] = '没有找到 Material3D'
            out.append(rec)
            continue
        for k, name in enumerate(COLOR_MEMBERS):
            if not mat.values or k >= len(mat.values):
                continue
            for r in mat.values[k]:
                rr0 = deref(r)
                if rr0 is not None and getattr(rr0, 'short_name', lambda: '')() == 'Color':
                    v = argb.get(id(rr0))
                    if v is not None:
                        a, rr, gg, bb = split_argb(v)
                        rec['materials'][name] = [a, rr, gg, bb]
                    break
        out.append(rec)
    return out, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', default='')
    ap.add_argument('--limit', type=int, default=6)
    ap.add_argument('--all', action='store_true', help='处理全部网格')
    a = ap.parse_args()

    files = sorted(glob.glob(os.path.join(MESH_DIR, '*.xmsh')))
    if not files:
        print('没找到 .xmsh')
        return 2
    if not a.all:
        files = files[:a.limit]

    rows = []
    ok = 0
    for p in files:
        try:
            parts, err = colors_of(p)
        except Exception as ex:
            parts, err = None, '%s: %s' % (type(ex).__name__, str(ex)[:50])
        nm = os.path.splitext(os.path.basename(p))[0]
        if err or parts is None:
            rows.append({'file': nm, 'error': err})
            continue
        ok += 1
        rows.append({'file': nm, 'meshes': parts})
        if not a.json:
            print('%-14s %d 个网格' % (nm[:14], len(parts)))
            for r in parts[:3]:
                d = r.get('materials', {}).get('diffuse')
                if d:
                    print('    #%-2d diffuse A=%3d R=%3d G=%3d B=%3d  #%02X%02X%02X'
                          % (r['index'], d[0], d[1], d[2], d[3], d[1], d[2], d[3]))
                else:
                    print('    #%-2d %s' % (r['index'], r.get('note', '(无 diffuse)')))

    print()
    print('处理 %d 个文件，成功 %d' % (len(files), ok))
    if a.json:
        os.makedirs(os.path.dirname(os.path.abspath(a.json)) or '.', exist_ok=True)
        json.dump(rows, open(a.json, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print('已导出 %s' % a.json)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
