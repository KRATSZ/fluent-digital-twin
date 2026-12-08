# -*- coding: utf-8 -*-
"""断言场景节点带材质色（防止颜色数据缺失时**无声退回默认灰**）。

第 100 轮发现：`out/mesh_colors.json` 原来不在 `run_all` 的构建步骤里，
从零重建后场景会全部退回默认灰，而当时 31 项门禁一个都不会报。
"""
from __future__ import annotations

import json
import sys


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else 'out/scene_nl.json'
    d = json.load(open(path, encoding='utf-8'))
    nodes = d.get('nodes') or []
    colored = [n for n in nodes if n.get('color')]
    ratio = len(colored) / float(len(nodes) or 1)
    uniq = len({tuple(n['color']) for n in colored})
    print('场景   : %s' % path)
    print('节点 %d，带颜色 %d（%.1f%%），唯一颜色 %d 种'
          % (len(nodes), len(colored), 100 * ratio, uniq))
    ok = bool(nodes) and ratio >= 0.95 and uniq >= 3
    if not ok:
        print('  !! 节点没有颜色 —— 多半是 out/mesh_colors.json 没生成（先跑 tools/mesh_colors.py --all）')
    print('verdict: %s' % ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
