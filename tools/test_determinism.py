# -*- coding: utf-8 -*-
"""状态卫生回归：同一进程里重复构建必须得到**完全一样**的结果。

为什么需要它：第二十五轮修过一个 bug —— `stage.bind()` 把实例的矩阵**浅引用**给绑定表，
于是搬板时改矩阵会污染全局实例表；单独跑一次看不出，连续构建两次才暴露
（"带搬板"和"不带搬板"互相干扰，吸液点差变成 0）。

本脚本检查三件事：
  1. 同一句协议，连续构建两次 -> 时间轴 JSON 完全一致（逐字段）
  2. 场景树连续转换两次 -> 节点数/矩阵一致
  3. 混合顺序：先带搬板再不带搬板、先不带再带 —— 两次得到的吸液点与"单独运行"一致

用法: python tools/test_determinism.py
"""
from __future__ import annotations

import copy
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
sys.path.insert(0, HERE)

from core import expand, nl, stage  # noqa: E402

DECK = os.path.join(HERE, 'out', 'wt_full.json')
T1 = '从 QC_96 Well Flat 取 50 µL 到 QC_Reference Plate 的 A1'
T2 = '把 QC_96 Well Flat 搬到 QC_96 Well Flat_2，然后从 QC_96 Well Flat 取 50 µL 到 QC_Reference Plate 的 A1'


def build(text, deck_inst):
    rep = nl.parse(text, deck_inst)
    p, spec = nl.build_protocol(rep, deck_inst)
    p = expand.expand(p, spec)
    table, unmatched = stage.bind(p, deck_inst)
    frames, events, moves = stage.build(p, table, 60.0, 15.0)
    asp = [e for e in events if e['op'] == 'aspirate']
    anchor = (frames[asp[0]['frame']]['tx'], frames[asp[0]['frame']]['ty']) if asp else None
    return {'frames': frames, 'events': events, 'moves': moves,
            'anchor': anchor, 'steps': len(p.steps)}


def same(a, b):
    return json.dumps(a, sort_keys=True, ensure_ascii=False) == \
           json.dumps(b, sort_keys=True, ensure_ascii=False)


def main():
    ok = True
    inst = nl.deck_names(DECK)
    frozen = copy.deepcopy(inst)          # 参照：实例表是否被改动

    # 1) 同一句连续两次
    a1 = build(T1, inst)
    a2 = build(T1, inst)
    r = same(a1, a2)
    print('%-34s %s  steps=%d anchor=%s' % ('同协议连续两次一致', 'PASS' if r else 'FAIL', a1['steps'], a1['anchor']))
    ok &= r

    # 2) 实例表必须没被改动
    r = same(inst, frozen)
    print('%-34s %s' % ('构建后实例表未被修改', 'PASS' if r else 'FAIL'))
    ok &= r

    # 3) 顺序无关：先带搬板再不带 <-> 先不带再带搬板
    x_a = build(T2, inst)['anchor']
    x_b = build(T1, inst)['anchor']
    y_b = build(T1, inst)['anchor']
    y_a = build(T2, inst)['anchor']
    r = same(x_a, y_a) and same(x_b, y_b) and x_a != x_b
    print('%-34s %s  带搬板=%s 不带=%s' % ('构建顺序不影响结果', 'PASS' if r else 'FAIL', x_a, x_b))
    ok &= r

    # 4) 场景转换的确定性（用装配树两次）
    out1 = os.path.join(HERE, 'out', '_det1.json')
    out2 = os.path.join(HERE, 'out', '_det2.json')
    import subprocess
    for o in (out1, out2):
        subprocess.run([sys.executable, os.path.join(HERE, 'tools', 'scene_from_tree.py'),
                        os.path.join(HERE, 'out', 'wt_full.json'), o], cwd=HERE,
                       capture_output=True)
    d1 = json.load(open(out1, encoding='utf-8'))
    d2 = json.load(open(out2, encoding='utf-8'))
    r = same([n.get('matrix') for n in d1['nodes']], [n.get('matrix') for n in d2['nodes']])
    print('%-34s %s  节点=%d' % ('场景转换两次矩阵一致', 'PASS' if r else 'FAIL', len(d1['nodes'])))
    ok &= r
    for o in (out1, out2):
        try:
            os.remove(o)
        except OSError:
            pass

    print('\nverdict: %s' % ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
