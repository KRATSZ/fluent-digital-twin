# -*- coding: utf-8 -*-
"""把一个**已经存在的** `.gwl` 工作单变成 3D 动画（执行过程 → 动画）。

与 `nl2anim`（自然语言 → IR → 动画）互补：这条入口不需要自然语言，
用户手上有什么工作单就动什么，包括厂商产的文件。

难点：索引方言里的耗材写的是**编号**（`8`/`10`/`9`），要映射到台面上的真实耗材名。
映射来源：

    --map 8=QC_96 Well Flat,10=QC_96 Well Flat_2     直接给
    --rack-map out/rack_map.json                     用 rack_map 生成的候选表
    不给映射且编号恰好等于台面槽位号时，自动按槽位对上（并提示）

用法:
    python tools/gwl2anim.py in.gwl --tag demo --map 8="QC_96 Well Flat",10="QC_96 Well Flat_2"
    python tools/gwl2anim.py in.gwl --tag demo --auto-slot
"""
from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
sys.path.insert(0, HERE)

from core import worklist  # noqa: E402


def parse_map(text):
    out = {}
    for part in (text or '').split(','):
        part = part.strip()
        if not part or '=' not in part:
            continue
        k, v = part.split('=', 1)
        out[k.strip()] = v.strip().strip('"\'')
    return out


def load_rack_map(path):
    """rack_map.py 的输出：{编号: [候选名, …]}"""
    d = json.load(open(path, encoding='utf-8'))
    out = {}
    for k, v in d.items():
        if isinstance(v, list) and v:
            out[str(k)] = v[0]
        elif isinstance(v, str):
            out[str(k)] = v
    return out


def auto_slot(proto, instances):
    """编号恰好等于台面槽位号时，按槽位对上。"""
    by_slot = {}
    for i in instances:
        slot = i.get('slot') or i.get('site_index')
        if slot is not None:
            by_slot[str(int(slot) + 1)] = i['name']
            by_slot[str(int(slot))] = i['name']
    out = {}
    for lab in proto.labware:
        if lab.label in by_slot:
            out[lab.label] = by_slot[lab.label]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('gwl')
    ap.add_argument('--tag', default='gwl2anim')
    ap.add_argument('--deck', default=os.path.join(HERE, 'out', 'wt_full.json'))
    ap.add_argument('--out-dir', default=os.path.join(HERE, 'out'))
    ap.add_argument('--map', dest='mapping', default='', help='8=名字,10=名字')
    ap.add_argument('--rack-map', default='', help='tools/rack_map.py 产出的 JSON')
    ap.add_argument('--auto-slot', action='store_true', help='编号当槽位号自动对')
    a = ap.parse_args()

    if not os.path.exists(a.gwl):
        print('没有 %s' % a.gwl)
        return 2

    proto = worklist.to_protocol(a.gwl)
    recs, _meta = worklist.parse_file(a.gwl)
    print('gwl  : %s（%d 条记录）' % (os.path.basename(a.gwl), len(recs)))
    print('耗材 : %s' % [l.label for l in proto.labware])

    from core import nl as _nl
    instances = _nl.deck_names(a.deck)
    deck_names = {i['name'] for i in instances}

    mapping = parse_map(a.mapping)
    if a.rack_map:
        mapping.update(load_rack_map(a.rack_map))
    if a.auto_slot:
        mapping.update({k: v for k, v in auto_slot(proto, instances).items()
                        if k not in mapping})

    # 编号还没映射到台面名字的，报出来（不要静默丢掉整个工作单）
    missing = [l.label for l in proto.labware if l.label not in deck_names and l.label not in mapping]
    if missing:
        print('未映射的耗材 %s —— 用 --map 或 --rack-map 指定；台面上可用的例如：%s'
              % (missing, sorted(deck_names)[:5]))
        return 2

    for lab in proto.labware:
        if lab.label in mapping:
            lab.label = mapping[lab.label]
        # 类型留空会让 bind 找不到尺寸，按名字回填
        if not lab.ltype:
            inst = next((i for i in instances if i['name'] == lab.label), None)
            if inst is not None:
                lab.ltype = _nl.guess_type(inst)[0]

    steps = [s for s in proto.steps if s.op in ('get_tips', 'aspirate', 'dispense', 'drop_tips')]
    for s in proto.steps:
        if s.labware in mapping:
            s.labware = mapping[s.labware]
    print('映射 : %s' % (mapping or '（无）'))
    print('步骤 : %d' % len(steps))
    if not steps:
        print('这个工作单里没有可动画的移液步骤')
        return 2

    from core import pipeline
    tl, info = pipeline.run(proto, a.out_dir, tree=a.deck, tag=a.tag)
    if tl is None:
        print('动画失败：%s' % info)
        return 2
    print('动画 : %d 帧 / %d 事件' % (len(tl['frames']), len(tl['events'])))
    print('场景 : %s' % os.path.basename(info))
    print('打开 : python tools\\serve_web.py 然后')
    print('   http://127.0.0.1:8791/web/viewer.html?scene=../out/scene_%s.json'
          '&timeline=../out/timeline_%s.json' % (a.tag, a.tag))
    return 0


if __name__ == '__main__':
    sys.exit(main())
