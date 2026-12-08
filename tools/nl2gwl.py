# -*- coding: utf-8 -*-
"""自然语言 -> IR -> .gwl（端到端）。

usage:
  python tools\nl2gwl.py "从 QC_96 Well Flat 取 100 µL 到 QC_96 Well Flat_2 的 A1:H1" ^
        --deck out\wt_full.json --out out\nl_demo.gwl
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
sys.path.insert(0, HERE)

from core import expand, nl, validate, worklist  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('text')
    ap.add_argument('--deck', default=os.path.join(HERE, 'out', 'wt_full.json'))
    ap.add_argument('--out', default=os.path.join(HERE, 'out', 'nl_demo.gwl'))
    ap.add_argument('--ir', default='', help='also dump the expanded IR here')
    ap.add_argument('--tips', default='', help='override tip box name')
    ap.add_argument('--waste', default='', help='override waste name')
    a = ap.parse_args()

    inst = nl.deck_names(a.deck)
    print('deck      : %s (%d instances)' % (os.path.basename(a.deck), len(inst)))

    rep = nl.parse(a.text, inst)
    print('text      : %s' % a.text)
    print('volume    : %s µL | channels=%s | wells=%s | change_tips=%s'
          % (rep['volume_ul'], rep['channels'], rep['wells'], rep['change_tips']))
    print('ops       : %d' % len(rep['operations']))
    for o in rep['operations']:
        print('   ', json.dumps(o, ensure_ascii=False))
    for n in rep['notes']:
        print('note      : %s' % n)
    for u in rep['unparsed']:
        print('UNPARSED  : %s' % u)
    # 根因要排在最前面：验收要求"首条错误码指向根因"，而不是症状码（no_steps 之类）。
    # 这里用 RE_ERRCODE 认得的形状（❌ CODE [..]），并且出现在 validate 输出之前。
    if rep['unparsed']:
        print('❌ unparsed [根因] %s' % rep['unparsed'][0])
    # 统一的 warning 通道：每一处"给默认值/改写"都必须在这里出现，
    # 三要素缺一不可（原文片段 / 改成什么 / 为什么）
    for w in rep.get('warnings') or []:
        tag = '默认值' if w.get('kind') == 'default' else '提示'
        print('⚠ %s [%s] 原文 %r → %r（%s）'
              % (tag, w.get('code'), w.get('fragment'), w.get('value'), w.get('why')))

    proto, spec = nl.build_protocol(rep, inst)
    spec['tip_box'] = a.tips or spec.get('tip_box')
    spec['waste'] = a.waste or spec.get('waste')
    print('labware   : %d  tip_box=%r waste=%r'
          % (len(proto.labware), spec['tip_box'], spec['waste']))
    for nm, info in rep['assumed_types'].items():
        print('   %-32s type=%-18s (%s) size=%s' % (nm, info['type'], info['why'], info['size']))

    try:
        proto = expand.expand(proto, spec)
    except Exception as ex:
        print('EXPAND FAILED: %s' % ex)
        return 2
    print('steps     : %d' % len(proto.steps))
    for i, s in enumerate(proto.steps[:12]):
        print('   %02d %-10s %-28s %-8s %s' % (i + 1, s.op, s.labware, s.wells,
                                              '' if s.volume_ul is None else s.volume_ul))

    vr = validate.validate(proto)
    print('validate  : ok=%s errors=%d warnings=%d'
          % (vr.ok, sum(1 for i in vr.issues if i.level == 'error'),
             sum(1 for i in vr.issues if i.level == 'warning')))
    if not vr.ok:
        print(validate.format_report(vr, limit=8))

    info = worklist.write_file(proto, a.out)
    print('gwl       : %s  %s' % (a.out, info))

    recs, meta = worklist.parse_file(a.out)
    print('re-parse  : %d records, meta=%s' % (len(recs), meta))
    for r in recs[:6]:
        print('   ', r.to_line())

    if a.ir:
        with open(a.ir, 'w', encoding='utf-8') as fh:
            json.dump(proto.to_dict() if hasattr(proto, 'to_dict') else {}, fh,
                      ensure_ascii=False, indent=1)
    return 0


if __name__ == '__main__':
    sys.exit(main())
