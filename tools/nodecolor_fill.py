# -*- coding: utf-8 -*-
"""给"没有 parts 表"的单色网格回填**真值节点色**（只回填能证明有色的）。

    python tools/nodecolor_fill.py --scene out/scene_nl_parity.json --out out/scene_nl_parity_flat.json

规则（严格，不迎合"觉得灰"）：
  · 只用 `_materials_raw.json` 里该网格的 `Material3D.diffuse`（真值），不调色、不提亮；
  · 取"出现次数最多的**有彩度**不透明色"（chroma = max-min ≥ 0.05，对应 8bit ≥13）；
  · **找不到有彩度的 → 保持原样**（真值本来就灰，就该灰），并进清单；
  · 原场景文件不动，另存 `*_flat.json`；回滚只需换回原文件或加 `?nodecolor=0`。
"""
from __future__ import annotations
import argparse, json, os, sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, 'probe', 'render', '_materials_raw.json')
CHROMA_MIN = 0.05


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--scene', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--list', default='')
    a = ap.parse_args()

    raw = {m['file']: m['parts'] for m in json.load(open(RAW, encoding='utf-8'))['meshes']}
    doc = json.load(open(a.scene, encoding='utf-8'))

    # guid -> 最有代表性的"有彩度"diffuse
    colored = {}
    grey = {}
    for guid, parts in raw.items():
        cnt = Counter()
        grey_cnt = Counter()
        for p in parts:
            c = p['material'].get('diffuse_argb')
            if not c or c[0] == 0:
                continue
            rgb = (c[1], c[2], c[3])
            if (max(rgb) - min(rgb)) / 255.0 >= CHROMA_MIN:
                cnt[rgb] += 1
            else:
                grey_cnt[rgb] += 1
        if cnt:
            colored[guid] = cnt.most_common(1)[0][0]
        elif grey_cnt:
            grey[guid] = grey_cnt.most_common(1)[0][0]

    n_fill = n_stay = 0
    rows = []
    for n in doc['nodes']:
        g = n.get('mesh')
        spec = (doc.get('meshes') or {}).get(g) or {}
        if spec.get('parts'):
            continue                      # 有 parts 表的已经逐段吃真值
        if g in colored:
            c = colored[g]
            n['color'] = [round(c[0] / 255.0, 4), round(c[1] / 255.0, 4), round(c[2] / 255.0, 4)]
            n['color_src'] = 'material3d_dominant_colored'
            n_fill += 1
            rows.append((g, '#%02X%02X%02X' % c, 'filled'))
        else:
            n_stay += 1
            rows.append((g, '#%02X%02X%02X' % grey[g] if g in grey else '-', 'kept-grey'))

    json.dump(doc, open(a.out, 'w', encoding='utf-8'), ensure_ascii=False)
    print('回填真值节点色 %d 个节点；保持原样（真值本身灰/无数据）%d 个' % (n_fill, n_stay))
    print('-> %s' % a.out)
    if a.list:
        with open(a.list, 'w', encoding='utf-8') as f:
            f.write('# 单色网格回填清单（T12）\n\n| guid | 真值 | 动作 |\n|---|---|---|\n')
            for g, h, act in sorted(set(rows)):
                f.write('| `%s` | %s | %s |\n' % (g, h, act))
        print('清单 -> %s' % a.list)
    return 0


if __name__ == '__main__':
    sys.exit(main())
