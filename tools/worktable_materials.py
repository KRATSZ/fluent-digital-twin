# -*- coding: utf-8 -*-
"""台面部件换真值材质：把场景里的 parts 颜色（group 调色板）换成 `Material3D.diffuse`。

    python tools/worktable_materials.py --scene out/scene_base.json --out out/scene_base_mat.json

数据来源：`probe/render/params_extracted.json`（317 网格 / 6552 部件，8 字段全解出）
配对方式：`assets/meshes/<guid>.json` 的 `parts[].index` ↔ params 里同 index 的部件
        （与 `tools/mesh_part_colors.py` 完全同一套编号；三角形区间按 `real_triangles` 累加）
`diffuse` 的 A=0 表示"没设颜色"，用 FALLBACK 兜底（与旧行为一致）。
"""
from __future__ import annotations
import argparse, json, os, sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PARAMS = os.path.join(HERE, 'probe', 'render', '_materials_raw.json')
MESH_JSON = os.path.join(HERE, 'assets', 'meshes')
FALLBACK = [0.72, 0.72, 0.73]


def load_params():
    doc = json.load(open(PARAMS, encoding='utf-8'))
    out = {}
    for m in doc['meshes']:
        row = {}
        # _materials_raw.json 的 parts 是 Mesh3D 记录序，与 assets/meshes/<guid>.json 的
        # parts[].index 一一对应（index 就是记录序号），所以用位置当 index。
        for ip, p in enumerate(m['parts']):
            mf = p['material']
            a = mf.get('diffuse_argb')
            if a and a[0] > 0:
                row[str(ip)] = [round(a[1] / 255.0, 4), round(a[2] / 255.0, 4), round(a[3] / 255.0, 4)]
        out[m['file']] = row
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--scene', default='out/scene_base.json')
    ap.add_argument('--out', default='out/scene_base_mat.json')
    a = ap.parse_args()

    params = load_params()
    doc = json.load(open(a.scene, encoding='utf-8'))
    n_mesh = n_part = n_true = 0
    for guid, spec in (doc.get('meshes') or {}).items():
        if not spec.get('parts'):
            continue
        mj = os.path.join(MESH_JSON, guid + '.json')
        if not os.path.exists(mj):
            continue
        d = json.load(open(mj, encoding='utf-8'))
        if not d.get('ok'):
            continue
        table = params.get(guid)
        if not table:
            continue
        pmap = {str(p.get('index')): p for p in (d.get('parts') or [])}
        rows, acc, changed = [], 0, 0
        for idx, pt in pmap.items():
            cnt = int(pt.get('real_triangles') or 0)
            if cnt <= 0:
                continue
            rgb = table.get(idx)
            if rgb is None:
                rgb = FALLBACK
            else:
                changed += 1
            rows.append([acc, cnt] + rgb)
            acc += cnt
        if rows:
            spec['parts'] = rows
            spec['color_src'] = 'material3d_diffuse'
            n_mesh += 1
            n_part += len(rows)
            n_true += changed
    print('换真值材质：网格 %d、部件段 %d（其中命中真值 %d）' % (n_mesh, n_part, n_true))
    json.dump(doc, open(a.out, 'w', encoding='utf-8'), ensure_ascii=False)
    print('-> %s' % a.out)
    return 0


if __name__ == '__main__':
    sys.exit(main())
