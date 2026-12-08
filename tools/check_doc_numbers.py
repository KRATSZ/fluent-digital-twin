# -*- coding: utf-8 -*-
"""交接报告里的关键数字，现在还算得出来吗？（漂移检测）

`docs/HANDOFF.md` §8 写了一组数字（网格数、三角数、颜色种数、场景节点数…）。
这些数字是某一轮算出来的，之后代码改动可能让它们悄悄失效 —— 文档没人跑，最容易过期。

本工具把这些数字**重新算一遍**并与文档里的期望值比对；任何一处对不上就报 FAIL，
提示"要么改代码说明、要么改文档"，不允许两边不一致。

期望值直接写在下面的 EXPECT 里（与 `docs/HANDOFF.md` §8 保持一致）。

用法: python tools/check_doc_numbers.py
"""
from __future__ import annotations

import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
from core import paths  # noqa: E402

# 与 docs/HANDOFF.md §8 保持一致
EXPECT = {
    '网格文件数': 317,
    '网格总三角': 4562806,
    '颜色网格数': 317,
    '颜色部件数': 6552,
    '颜色种数': 131,
    '场景节点': 1979,
}


def mesh_triangles():
    tot = 0
    for p in glob.glob(os.path.join(HERE, 'assets', 'meshes', '*.json')):
        if os.path.basename(p) == '_manifest.json':
            continue
        try:
            tot += int(json.load(open(p, encoding='utf-8')).get('triangle_count') or 0)
        except Exception:
            pass
    return tot


def color_stats():
    p = os.path.join(HERE, 'out', 'mesh_colors.json')
    if not os.path.exists(p):
        return None, None, None
    data = json.load(open(p, encoding='utf-8'))
    parts, pal = 0, set()
    for f in data:
        for m in f.get('meshes') or []:
            parts += 1
            c = (m.get('materials') or {}).get('diffuse')
            if c and c[0] > 0:
                pal.add(tuple(c[1:]))
    return len(data), parts, len(pal)


def main():
    got = {}
    # 原厂网格库（环境变量 FLUENT_MESH_DB）；目录不在时给出可照做的中文提示
    mesh_dir = paths.meshes_db()
    got['网格文件数'] = len(glob.glob(os.path.join(mesh_dir, '*.xmsh')))
    got['网格总三角'] = mesh_triangles()
    nfiles, nparts, npal = color_stats()
    got['颜色网格数'] = nfiles
    got['颜色部件数'] = nparts
    got['颜色种数'] = npal
    sc_path = os.path.join(HERE, 'out', 'scene_nl.json')
    got['场景节点'] = (len(json.load(open(sc_path, encoding='utf-8')).get('nodes') or [])
                    if os.path.exists(sc_path) else None)

    ok = True
    print('%-12s %-12s %-12s %s' % ('指标', '文档期望', '现在', '结果'))
    print('-' * 52)
    for k, want in EXPECT.items():
        have = got.get(k)
        good = (have == want)
        print('%-12s %-12s %-12s %s' % (k, want, have, 'OK' if good else '不一致'))
        ok = ok and good
    if not ok:
        print('\n文档与实现不一致：改了行为就同步改 docs/HANDOFF.md §8 与 EXPECT，别让两边漂。')
    print('verdict: %s' % ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
