# -*- coding: utf-8 -*-
"""IR(JSON) -> 时间轴 + 场景，不经过自然语言。

和 tools/nl2anim.py 的区别只有一个入口：那边吃一句话，这边吃已经写好的协议 JSON
（MCP / HTTP 服务、以及别的程序调用用这个）。

    python tools/protocol2anim.py out/deck_dilution_3step.json \\
        --tree out/wt_full.json --out-dir out --tag tpl
"""
from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
sys.path.insert(0, HERE)

from core import ir, nl, stage  # noqa: E402
from tools import nl2anim as N  # noqa: E402


def animate(protocol, tree, out_dir, tag='anim', hide=N.HIDE_DEFAULT,
            arm='', x0=557.3, liha_x=277.5, cga_x=940.5, clearance=60.0, dip=15.0,
            speeds=None):
    os.makedirs(out_dir, exist_ok=True)
    inst = nl.deck_names(tree)
    table, unmatched = stage.bind(protocol, inst)
    arm_key = arm or N.pick_arm(protocol.meta.get('channels') if protocol.meta else 8)
    arm_scene = N.ARMS.get(arm_key) or N.ARM_SCENE
    anchor, nhead = stage.head_anchor(arm_scene)
    anchors = stage.all_arm_anchors(N.ARMS)
    built = stage.build_with_meta(protocol, table, clearance, dip, speeds=speeds)
    frames, events, moves = built['frames'], built['events'], built['moves']
    tl_path = os.path.join(out_dir, 'timeline_%s.json' % tag)
    tl = {'meta': {'generator': 'tools/protocol2anim.py', 'animation_source': 'ir',
                   'steps': len(protocol.steps), 'arm': arm_key, 'arm_axis': 'asis',
                   'anchors': anchors},
          'fps': stage.FPS, 'anchor': anchor, 'anchors': anchors, 'x0': x0,
          'frames': frames, 'events': events, 'moves': moves,
          'labware_meta': built['labware_meta'],
          'liquid_ops': built['liquid_ops'],
          'tip_ops': built['tip_ops'],
          'motion_params': built.get('motion_params') or {},
          'report': {'steps': len(protocol.steps), 'frames': len(frames),
                     'events': len(events), 'moves': len(moves),
                     'bound': len(table), 'unmatched': unmatched,
                     'head_parts': nhead,
                     'liquid_ops': len(built['liquid_ops']),
                     'tip_ops': len(built['tip_ops'])}}
    with open(tl_path, 'w', encoding='utf-8') as fh:
        json.dump(tl, fh, ensure_ascii=False, indent=1)
    scene_path = os.path.join(out_dir, 'scene_%s.json' % tag)
    arms = {'mca96': float(x0), 'liha': float(liha_x), 'cga': float(cga_x)}
    N.build_scene(tree, scene_path, hide, x0, arms=arms, animate=arm_key)
    return {'timeline_path': tl_path, 'scene_path': scene_path,
            'frames': len(frames), 'events': len(events), 'moves': len(moves),
            'arm': arm_key, 'anchor': anchor, 'unmatched': unmatched}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('ir_json')
    ap.add_argument('--tree', default=os.path.join(HERE, 'out', 'wt_full.json'))
    ap.add_argument('--out-dir', default=os.path.join(HERE, 'out'))
    ap.add_argument('--tag', default='proto')
    ap.add_argument('--arm', default='', choices=['', 'mca96', 'liha', 'cga'])
    ap.add_argument('--x0', type=float, default=557.3)
    # 三臂 X 落位：实测归零静止 X（MCA384:1=557.3 / FCA:1=277.5 / RGA:1=940.5，见 docs/15）
    ap.add_argument('--liha-x', type=float, default=277.5)
    ap.add_argument('--cga-x', type=float, default=940.5)
    ap.add_argument('--no-arms', action='store_true', help='只出台面，不带手臂模型')
    ap.add_argument('--speed-profile', nargs='?', const='default', default=None,
                    help='按速度算帧。不带值= travel=450,vertical=150,search=60；'
                         '也可写成 travel=450,vertical=150,search=60')
    a = ap.parse_args()

    raw = json.load(open(a.ir_json, encoding='utf-8'))
    # 兼容两种写法：裸协议 {name, labware, steps} 与 one_shot 写的 {protocol, report}
    if isinstance(raw, dict) and 'protocol' in raw and 'steps' not in raw:
        raw = raw['protocol']
    p = ir.Protocol.from_dict(raw)
    if not p.steps:
        print('这个 IR 里没有步骤（%s）—— 检查是不是写错了文件' % a.ir_json)
        return 2
    if a.no_arms:
        N.ARMS.clear()
    prof = None
    if a.speed_profile:
        if a.speed_profile == 'default':
            prof = {'travel': 450.0, 'vertical': 150.0, 'search': 60.0}
        else:
            prof = {'travel': 450.0, 'vertical': 150.0, 'search': 60.0}
            for kv in a.speed_profile.split(','):
                if '=' in kv:
                    k, v = kv.split('=', 1)
                    prof[k.strip()] = float(v)
    r = animate(p, a.tree, a.out_dir, a.tag, arm=a.arm, x0=a.x0,
                liha_x=a.liha_x, cga_x=a.cga_x, speeds=prof)
    print('steps   : %d' % len(p.steps))
    print('frames  : %d   events=%d   moves=%d' % (r['frames'], r['events'], r['moves']))
    print('arm     : %s  anchor=%s' % (r['arm'], r['anchor']))
    print('timeline: %s' % r['timeline_path'])
    print('scene   : %s' % r['scene_path'])
    return 0


if __name__ == '__main__':
    sys.exit(main())
