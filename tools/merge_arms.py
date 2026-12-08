# -*- coding: utf-8 -*-
"""把手臂节点（含 x3d 真值材质）并进任意台面场景。

    python tools/merge_arms.py out/scene_base.json out/scene_nl_mat.json out/scene_base_arm.json

为什么：手臂是**设备**级 representation，与台面无关；台面场景（scene_from_tree）
只导工作区里的件，不含手臂。要比"同内容"必须两边都有手臂。
"""
from __future__ import annotations
import json, sys


def main(src, arms_src, dst):
    a = json.load(open(src, encoding='utf-8'))
    b = json.load(open(arms_src, encoding='utf-8'))
    has = {n.get('mesh') for n in a['nodes']}
    n_add = 0
    for n in b['nodes']:
        m = str(n.get('mesh') or '')
        if not m.startswith('arm_'):
            continue
        if m in has and n.get('uid') in {x.get('uid') for x in a['nodes']}:
            continue
        a['nodes'].append(n)
        if m in b.get('meshes', {}):
            a.setdefault('meshes', {})[m] = b['meshes'][m]
        n_add += 1
    a.setdefault('meta', {})['merged_arms_from'] = arms_src
    a['meta']['merged_arm_nodes'] = n_add
    json.dump(a, open(dst, 'w', encoding='utf-8'), ensure_ascii=False)
    print('并入手臂节点 %d -> %s（共 %d 节点）' % (n_add, dst, len(a['nodes'])))


if __name__ == '__main__':
    if len(sys.argv) < 4:
        print(__doc__); sys.exit(2)
    main(*sys.argv[1:4])
