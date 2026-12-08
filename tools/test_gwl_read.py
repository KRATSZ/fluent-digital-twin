# -*- coding: utf-8 -*-
"""GWL 读取回归：厂商自己生成的 worklist 必须能被我们读通。

fixture: tests/fixtures/vendor_SOP03.gwl
    A;8;;;A1;;20;;;;       <- 耗材用索引(8/9/10)，孔位用孔名(A1)，没有液体类别
    W;                     <- 每次转移后丢枪头
    末行是签名（长 hex）
"""
import collections
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
sys.path.insert(0, HERE)

from core import worklist  # noqa: E402

FIX = os.path.join(HERE, 'tests', 'fixtures', 'vendor_SOP03.gwl')


def main():
    assert os.path.exists(FIX), FIX
    recs, meta = worklist.parse_file(FIX)
    ok = True
    print('file      : %s' % os.path.basename(FIX))
    print('records   : %d   meta=%s' % (len(recs), meta))
    if len(recs) != 25:
        print('  !! 期望 25 条（24 动作 + 1 签名）'); ok = False
    if meta.get('__SIGNATURE__') != 1:
        print('  !! 签名行没被识别'); ok = False

    p = worklist.to_protocol(FIX, name='SOP03')
    print('labware   : %s' % [(l.label, l.ltype) for l in p.labware])
    print('steps     : %d' % len(p.steps))
    if len(p.steps) != 24:
        print('  !! 期望 24 步'); ok = False

    asp = [s for s in p.steps if s.op == 'aspirate']
    disp = [s for s in p.steps if s.op == 'dispense']
    if (len(asp), len(disp)) != (8, 8):
        print('  !! aspirate/dispense 数量不符 %d/%d' % (len(asp), len(disp))); ok = False
    # 首条：从索引 8 的 A1 吸 20 µL
    s0 = asp[0]
    print('first asp : labware=%r wells=%r vol=%s' % (s0.labware, s0.wells, s0.volume_ul))
    if s0.labware != '8' or s0.wells != 'A1' or abs((s0.volume_ul or 0) - 20.0) > 1e-9:
        print('  !! 首条解析不符'); ok = False
    vols = sorted({s.volume_ul for s in p.steps if s.volume_ul})
    print('volumes   : %s' % vols)
    if vols != [10.0, 15.0, 20.0, 25.0]:
        print('  !! 体积集合不符'); ok = False
    wells = sorted({s.wells for s in p.steps if s.wells})
    print('wells     : %s' % wells)
    if wells != ['A1', 'B1', 'C1', 'D1']:
        print('  !! 孔名集合不符'); ok = False

    ok = check_loaded() and ok
    ok = check_over_channel() and ok
    print('verdict   : %s' % ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1




# 生产文件：软件 2026-03-26 实际 LoadWorklist 加载过的那份（审计日志归档）
# 它同时是"CSV -> GWL"转换的输出，配对 CSV 见 AuditTrail\Data\
LOADED = os.path.join(HERE, 'tests', 'fixtures', 'refs', 'vendor_SOP03_loaded.gwl')


def check_loaded():
    if not os.path.exists(LOADED):
        print('vendor_SOP03_loaded.gwl   SKIP（缺夹具）')
        return True
    t = open(LOADED, encoding='utf-8-sig').read()
    lines = [l for l in t.splitlines() if l.strip()]
    recs, meta = worklist.parse_file(LOADED)
    kinds = collections.Counter(r.kind for r in recs)
    ok = True

    # 1) 8 组 吸/排/洗 + 1 条签名
    exp = {'A': 8, 'D': 8, 'W': 8, '__SIGNATURE__': 1}
    good = dict(kinds) == exp
    print('%-26s %s  实际 %s' % ('生产文件记录数', 'PASS' if good else 'FAIL', dict(kinds)))
    ok &= good

    # 2) 首条内容：从 8 号耗材 A1 吸 20 µL
    a0 = [r for r in recs if r.kind == 'A'][0]
    good = a0.rack_label == '8' and str(getattr(a0, 'position_str', a0.position)) == 'A1' \
        and abs(float(a0.volume) - 20.0) < 1e-9
    print('%-26s %s  rack=%s well=%s vol=%s' % ('首条 = 8/A1/20µL', 'PASS' if good else 'FAIL',
                                              a0.rack_label, getattr(a0, 'position_str', a0.position), a0.volume))
    ok &= good

    # 3) 行结构与我们的索引方言一致（11 段；W 行 2 段）
    # 末尾那行是没有分号的签名（SHA 摘要），不属于动作行
    act = [l for l in lines if ';' in l]
    good = bool(act) and all(len(l.split(';')) in (11, 2) for l in act)
    print('%-26s %s  样例 %r' % ('行结构与索引方言一致', 'PASS' if good else 'FAIL', lines[0][:22]))
    ok &= good

    # 4) 我们写出来的索引方言，字段数与生产文件相同
    our = os.path.join(HERE, 'out', '_smoke_oneshot_index.gwl')
    if os.path.exists(our):
        ol = [l for l in open(our, encoding='utf-8').read().splitlines() if l.strip()]
        good = bool(ol) and len(ol[0].split(';')) == len(lines[0].split(';'))
        print('%-26s %s  我们 %d 段 / 生产 %d 段' % ('与生产文件同字段数', 'PASS' if good else 'FAIL',
                                                 len(ol[0].split(';')) if ol else 0,
                                                 len(lines[0].split(';'))))
        ok &= good
    return ok




def check_over_channel():
    "通道数 >8 的步骤必须**明示**不能完整表达（以前静默丢掉 >=8 的通道位）"
    import sys as _sys
    sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
    from core import nl, expand, worklist
    inst = nl.deck_names(os.path.join(HERE, 'out', 'wt_full.json'))
    txt = '源板每孔 300 µL，从 QC_96 Well Flat 取 20 µL 到 QC_96 Well Flat_2 的 A1:H12，96 通道'
    rep = nl.parse(txt, inst)
    proto, spec = nl.build_protocol(rep, inst)
    proto = expand.expand(proto, spec)
    over = worklist.over_channel_steps(proto)
    good = bool(over)
    print('%-26s %s  通道>8 的步骤 %s' % ('96 通道步骤被标记', 'PASS' if good else 'FAIL', over[:4]))
    return good


if __name__ == '__main__':
    sys.exit(main())
