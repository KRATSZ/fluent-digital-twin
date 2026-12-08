# -*- coding: utf-8 -*-
"""给"索引方言"用的机架编号**候选表**（不猜，只列候选）。

背景：厂商生产工作单用的是 `A;8;;;A1;;20;;;;` 这种"机架索引 + 孔名"，
而索引是**运行时枚举**出来的（工作台目录里没有 Rack 定义文件，只有 Components/Connectors/
Sites/Workspaces），所以文件层推不出唯一答案。

本工具把两种最常见的枚举方式都列出来，供人对照软件界面挑一个：

    a) 文档顺序   —— 装配树里组件的出现顺序
    b) 按 X 排序   —— 从左到右（软件工作台面板通常这么排）

    python tools/rack_map.py                          # 打印候选表
    python tools/rack_map.py --write out/rack_map.json # 写出两种方案供选用
    python tools/rack_map.py --only labware            # 只列耗材级（默认）

拿到确定的编号后，用 `tools/gwl_dialect.py --rack-map "名字=8,名字2=10"` 生成索引方言。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
sys.path.insert(0, HERE)

DECK = os.path.join(HERE, 'out', 'wt_full.json')


def walk(node, out):
    if node.get('kind') == 'component':
        out.append(node)
    for c in node.get('children') or []:
        walk(c, out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--deck', default=DECK)
    ap.add_argument('--only', default='labware', choices=['labware', 'carrier', 'all'],
                    help='labware=只列带孔的耗材；carrier=载体级；all=全部组件')
    ap.add_argument('--write', default='')
    ap.add_argument('--top', type=int, default=40)
    a = ap.parse_args()

    if not os.path.exists(a.deck):
        print('缺台面树 %s（先跑 tools/run_all.py）' % a.deck)
        return 2
    doc = json.load(open(a.deck, encoding='utf-8'))
    comps = []
    for wt in doc.get('worktables') or []:
        walk(wt, comps)

    def keep(n):
        fg = (n.get('functional_group') or '')
        if a.only == 'labware':
            return fg.startswith('Labware.')
        if a.only == 'carrier':
            return fg.startswith('Carrier.')
        return True

    items = [n for n in comps if keep(n)]
    rows = []
    for n in items:
        # 位置在 matrix 的平移列里（节点没有 'pos' 字段；local_pos 是相对父节点的）
        M = n.get('matrix') or []
        pos = [M[i][3] for i in range(3)] if len(M) == 4 else (n.get('local_pos') or [0, 0, 0])
        rows.append({
            'label': n.get('name') or '',
            'x': round(float(pos[0]), 2),
            'y': round(float(pos[1]), 2),
            'functional_group': n.get('functional_group') or '',
            'size': [round(float(v), 1) for v in (n.get('size') or [0, 0, 0])],
        })

    by_doc = list(rows)
    by_x = sorted(rows, key=lambda r: (r['x'], r['y']))

    print('台面 : %s（%s）' % (os.path.basename(a.deck), doc['meta'].get('workspace_name')))
    print('筛选 : %s，共 %d 项' % (a.only, len(rows)))
    print()
    print('%-4s %-4s %-34s %8s %-24s' % ('序', 'X序', '名字', 'x(mm)', '类型'))
    print('-' * 84)
    order = {id(r): i for i, r in enumerate(by_x, 1)}
    for i, r in enumerate(by_doc[:a.top], 1):
        print('%-4d %-4d %-34s %8.1f %-24s'
              % (i, order[id(r)], r['label'][:34], r['x'], r['functional_group'][:24]))
    if len(by_doc) > a.top:
        print('… 还有 %d 项' % (len(by_doc) - a.top))

    print()
    print('说明：这两列都是**候选**，不是软件的真值。方法论上只有两种校准方式可信：')
    print('  1) 在 Worktable 面板里点一个耗材，看 InfoPad 显示的编号；')
    print('  2) 导出一份软件自己生成的 .gwl，对比里面的机架数字。')

    if a.write:
        out = {
            'deck': os.path.basename(a.deck),
            'workspace': doc['meta'].get('workspace_name'),
            'note': '两种候选枚举；未经软件确认前都不可信。用 gwl_dialect.py --rack-map 指定真值。',
            'by_document_order': {r['label']: i for i, r in enumerate(by_doc, 1)},
            'by_x_order': {r['label']: i for i, r in enumerate(by_x, 1)},
            'items': by_doc,
        }
        os.makedirs(os.path.dirname(os.path.abspath(a.write)) or '.', exist_ok=True)
        with open(a.write, 'w', encoding='utf-8') as fh:
            json.dump(out, fh, ensure_ascii=False, indent=1)
        print('\n已写出：%s' % a.write)
    return 0


if __name__ == '__main__':
    sys.exit(main())
