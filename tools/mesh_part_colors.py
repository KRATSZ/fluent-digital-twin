# -*- coding: utf-8 -*-
"""按**部件**导出颜色：给每个 .bin 生成三角形色段表。

问题（第 100 轮发现）：一个 `.xmsh` 里有很多部件（part），每个部件有自己的材质色。
但场景 JSON 里每个网格只带**一个**颜色（取主色/众数），于是"黄吸头盒 + 绿槽 + 金属导轨"
被平均成一片灰 —— 这就是 viewer 里颜色发土的根因。

解法：`.xmsh` 解码出的 json 里有 `parts[]`，每项带 `triangle_offset / triangle_count`；
`out/mesh_colors.json` 里有同 `index` 的 `materials.diffuse`。两边按 index 配对，
就能得到"三角形区间 → 颜色"的色段表，交给 three.js 的 `geometry.addGroup()` 用。

输出 `assets/meshes/_parts.json`：

    { "<guid>": [[tri_start, tri_count, r, g, b], ...], ... }

用法:
    python tools/mesh_part_colors.py
    python tools/mesh_part_colors.py --report      # 只打印统计
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MESH_DIR = os.path.join(HERE, 'assets', 'meshes')
COLORS = os.path.join(HERE, 'out', 'mesh_colors.json')
OUT = os.path.join(MESH_DIR, '_parts.json')

# 无颜色部件的兜底色（与 viewer 的默认灰一致）
FALLBACK = [0.72, 0.72, 0.73]

# diffuse 为 [a,r,g,b]；a=0 表示该部件没设颜色，交给调用方用默认色
def color_of(materials):
    if not isinstance(materials, dict):
        return None
    for key in ('diffuse', 'ambient', 'specular'):
        c = materials.get(key)
        if isinstance(c, (list, tuple)) and len(c) >= 4 and c[0] > 0:
            return [round(c[1] / 255.0, 4), round(c[2] / 255.0, 4), round(c[3] / 255.0, 4)]
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--report', action='store_true')
    a = ap.parse_args()

    if not os.path.exists(COLORS):
        print('缺 %s —— 先跑 tools/mesh_colors.py' % os.path.relpath(COLORS, HERE))
        return 2
    colors = {e['file']: e for e in json.load(open(COLORS, encoding='utf-8'))}

    out = {}
    n_file = n_part = n_col = 0
    missing = []
    for p in sorted(glob.glob(os.path.join(MESH_DIR, '*.json'))):
        if os.path.basename(p) == '_manifest.json':
            continue
        try:
            d = json.load(open(p, encoding='utf-8'))
        except Exception:
            continue
        if not d.get('ok'):
            continue
        guid = d.get('guid')
        parts = d.get('parts') or []
        if not guid or not parts:
            continue
        ce = colors.get(guid)
        cmap = {}
        if ce:
            for m in ce.get('meshes') or []:
                cmap[str(m.get('index'))] = m.get('materials')
        rows = []
        # 注意：`.bin` 里是**筛过退化面之后**重新打包的三角形，而 `parts[].triangle_offset`
        # 是**筛之前**的原始编号，直接用会错位。所以按 part 顺序用 `real_triangles` 累加。
        acc = 0
        for pt in parts:
            cnt = int(pt.get('real_triangles') or 0)
            if cnt <= 0:
                continue
            rgb = color_of(cmap.get(str(pt.get('index'))))
            if rgb is None:
                # 没设颜色的部件不能跳过：three.js 的 addGroup 只渲染被 group 覆盖的三角形，
                # 留空洞会让那些面**直接消失**。用场景默认灰补上。
                rgb = FALLBACK
            rows.append([acc, cnt] + rgb)
            n_col += 1
            acc += cnt
        if rows:
            out[guid] = rows
            n_file += 1
            n_part += len(rows)
        elif guid not in colors:
            missing.append(guid)

    print('有色的网格文件: %d' % n_file)
    print('色段总数: %d' % n_part)
    if missing:
        print('在 mesh_colors 里找不到的 guid: %d 个' % len(missing))
    if a.report:
        tot = sum(len(v) for v in out.values())
        print('平均每文件段数: %.1f' % (tot / max(1, n_file)))
        return 0

    json.dump(out, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    kb = os.path.getsize(OUT) / 1024.0
    print('写出 %s（%.0f KB）' % (os.path.relpath(OUT, HERE), kb))
    return 0


if __name__ == '__main__':
    sys.exit(main())
