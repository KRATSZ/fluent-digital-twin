# -*- coding: utf-8 -*-
"""把软件里的 `.xscr` 脚本变成 3D 动画（执行过程 → 动画）。

软里的方法就是脚本，两种写法（第 51 轮统计过 71 个脚本）：

* **加载工作单**：只有一条 `LoadWorklist` -> 顺着它引用的 `.gwl` 走 `gwl2anim` 那条路
* **直接设备命令**：`Mca384GetTips / Aspirate / Dispense / DropTips / Mix …`
  -> 按顺序读每条语句的 `LabwareName` / `Volume` / `PositionFirstTip`，拼成 IR 再动画

用法:
    python tools\\xscr2anim.py script.xscr --tag fromxscr
    python tools\\xscr2anim.py script.xscr --tag fromxscr --map 8=QC_96 Well Flat
    python tools\\xscr2anim.py script.xscr --list          # 只看语句，不渲染
"""
from __future__ import annotations

import argparse
import os
import sys
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'tools'))

# 设备语句 -> IR 的 op
OP_OF = {
    'Mca384GetTipsScriptCommandDataV1': 'get_tips',
    'Mca384AspirateScriptCommandDataV2': 'aspirate',
    'Mca384DispenseScriptCommandDataV2': 'dispense',
    'Mca384DropTipsScriptCommandDataV1': 'drop_tips',
}


def tag(e):
    return e.tag.split('}')[-1]


def leaf_text(node, name, default=''):
    for e in node.iter():
        if tag(e) == name and (e.text or '').strip():
            return e.text.strip()
    return default


def statements(root):
    """按文档顺序取出 Mca384 语句，带上系统关心的字段。"""
    out = []
    for e in root.iter():
        if tag(e) != 'Object':
            continue
        typ = (e.get('Type') or '').split('.')[-1]
        if typ not in OP_OF:
            continue
        rec = {'type': typ, 'op': OP_OF[typ],
               'labware': leaf_text(e, 'LabwareName'),
               'volume': leaf_text(e, 'Volume')}
        # 起始吸头位置（96 头按 12x8 网格）
        pft = None
        for sub in e.iter():
            if tag(sub) == 'PositionFirstTip':
                pft = sub
                break
        if pft is not None:
            rec['x'] = leaf_text(pft, 'X', '0')
            rec['y'] = leaf_text(pft, 'Y', '0')
        out.append(rec)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('xscr')
    ap.add_argument('--tag', default='fromxscr')
    ap.add_argument('--deck', default=os.path.join(HERE, 'out', 'wt_full.json'))
    ap.add_argument('--out-dir', default=os.path.join(HERE, 'out'))
    ap.add_argument('--map', dest='mapping', default='')
    ap.add_argument('--list', action='store_true', help='只列语句，不渲染')
    a = ap.parse_args()

    if not os.path.exists(a.xscr):
        print('没有 %s' % a.xscr)
        return 2
    root = ET.parse(a.xscr).getroot()

    # 1) 加载工作单型：顺着 gwl 走
    gwl = ''
    for e in root.iter():
        if tag(e) == 'File' and (e.text or '').lower().endswith('.gwl'):
            gwl = e.text.strip()
            break
    stmts = statements(root)

    print('脚本 : %s' % os.path.basename(a.xscr))
    print('语句 : %d 条设备命令%s' % (len(stmts), '，另有 LoadWorklist' if gwl else ''))

    if gwl and not stmts:
        print('类型 : 加载工作单 -> %s' % gwl)
        if not os.path.exists(gwl):
            print('这份 gwl 不在本机（%s），无法动画。可以先用 one_shot 生成一份，'
                  '或用 --list 看脚本内容。' % gwl)
            return 2
        from tools import gwl2anim
        argv = [gwl, '--tag', a.tag, '--deck', a.deck, '--out-dir', a.out_dir]
        if a.mapping:
            argv += ['--map', a.mapping]
        sys.argv = ['gwl2anim'] + argv
        return gwl2anim.main()

    if not stmts:
        print('这个脚本里既没有设备命令，也没有可用的工作单引用')
        return 2

    if a.list:
        for i, s in enumerate(stmts, 1):
            print('  %2d %-10s %-24s %s' % (i, s['op'], s['labware'][:24],
                                            s['volume'] or ''))
        return 0

    # 2) 直接设备命令型：拼 IR
    from core import ir as _ir, nl as _nl
    instances = _nl.deck_names(a.deck)
    deck_names = {i['name'] for i in instances}

    mapping = {}
    for part in (a.mapping or '').split(','):
        if '=' in part:
            k, v = part.split('=', 1)
            mapping[k.strip()] = v.strip()

    steps, used = [], []
    for s in stmts:
        lab = s['labware']
        lab = mapping.get(lab, lab)
        if lab and lab not in deck_names:
            # 台面上没有这个耗材：跳过并记一笔，不要静默产出错动画
            used.append(lab)
            continue
        if s['op'] in ('aspirate', 'dispense') and lab:
            vol = float(s['volume'] or 0) or None
            steps.append(_ir.Step(op=s['op'], labware=lab, wells='A1',
                                  volume_ul=vol, channels=96))
        elif s['op'] in ('get_tips', 'drop_tips') and lab:
            steps.append(_ir.Step(op=s['op'], labware=lab, wells='', channels=96))

    if used:
        print('台面上没有这些耗材，已跳过相关语句：%s' % sorted(set(used))[:6])
        print('可用名字例如：%s' % sorted(deck_names)[:5])
    print('可动画步骤: %d' % len(steps))
    # 设备语句里**没有**显式孔位字段（实测 71 个脚本的 38 条 aspirate 全是 PositionFirstTip=(0,0)，
    # 也没有井位数组）。所以动画只能按 A1 画 —— 这是**已知近似**，不是"读到了孔位"。
    if steps:
        print('孔位 : 脚本语句不含显式孔位，动画按 A1 处理（已知近似）')
    if not steps:
        return 2

    proto = _ir.Protocol(name=os.path.splitext(os.path.basename(a.xscr))[0], steps=steps)
    proto.labware = []
    for lab in sorted({s.labware for s in steps if s.labware}):
        inst = next((i for i in instances if i['name'] == lab), None)
        proto.labware.append(_ir.Labware(label=lab,
                                         ltype=_nl.guess_type(inst)[0] if inst else '',
                                         slot=0, rotation=0))

    from core import pipeline
    tl, info = pipeline.run(proto, a.out_dir, tree=a.deck, tag=a.tag)
    if tl is None:
        print('动画失败：%s' % info)
        return 2
    print('动画 : %d 帧 / %d 事件' % (len(tl['frames']), len(tl['events'])))
    print('场景 : %s' % os.path.basename(info))
    return 0


if __name__ == '__main__':
    sys.exit(main())
