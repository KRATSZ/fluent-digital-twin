# -*- coding: utf-8 -*-
"""端到端回归：一句话 → IR → .gwl → 回读 → 轨迹，以及真台面协议 → 轨迹。

验收口径（每条都必须成立，否则这条用例 FAIL）：
  1. 语言层解析出预期操作，负例必须拒绝
  2. 展开 + validate 无 error
  3. .gwl 能写能回读，且 aspirate/dispense 记录数 == 孔数
  4. 轨迹帧数 > 0，且没有任何一帧越出台面包络
  5. 液面按体积变化（给出两个采样点，必须是不同值）

用法: python tools/test_pipeline.py
"""
from __future__ import annotations

import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
sys.path.insert(0, HERE)

from core import expand, labware as lw, nl, stage, validate, worklist  # noqa: E402
import check_gwl_conformance as conf  # noqa: E402  (同目录)

DECK = os.path.join(HERE, 'out', 'wt_full.json')
ARM = os.path.join(HERE, 'out', 'sc_arm_yup.json')
OUTDIR = os.path.join(HERE, 'out', 'pipeline')
NL_CASES = [
    ('转移', '源板每孔 250 µL，从 QC_96 Well Flat 取 100 µL 到 QC_96 Well Flat_2 的 A1:H1，8 通道，每次换枪头'),
    ('稀释', '源板每孔 300 µL，梯度稀释 3 级，每次 80 µL：QC_96 Well Flat -> QC_96 Well Flat_2 -> QC_Test Plate 450G'),
    ('分装', '源板每孔 300 µL，分装 40 µL 从 QC_96 Well Flat -> QC_96 Well Flat_2 -> QC_Reference Plate 的 A1:H1'),
]


def run_nl(text, inst, tag):
    rep = nl.parse(text, inst)
    if not rep['operations']:
        return False, 'no operation parsed: %s' % rep['unparsed']
    proto, spec = nl.build_protocol(rep, inst)
    try:
        proto = expand.expand(proto, spec)
    except Exception as ex:
        return False, 'expand: %s' % ex
    vr = validate.validate(proto)
    if not vr.ok:
        return False, 'validate errors: %s' % [i.message for i in vr.issues if i.level == 'error'][:2]

    gwl = os.path.join(OUTDIR, tag + '.gwl')
    worklist.write_file(proto, gwl)
    # 格式一致性：必须与"早期被软件接受过"的样本逐字段对齐
    ref_paths = []
    for n in conf.REFS:
        for d in conf.REF_DIRS:
            if os.path.exists(os.path.join(d, n)):
                ref_paths.append(os.path.join(d, n))
                break
    schema = conf.build_schema(ref_paths)
    issues = conf.check(gwl, schema)
    if issues:
        return False, 'gwl conformance: %s' % issues[:2]
    back = worklist.to_protocol(gwl, name=tag)
    back.meta = dict(proto.meta or {})

    def wc(p, op):
        # 多通道一步盖多孔时，工作单写一条（锚点孔+tipmask），所以数"步"不是数"孔"
        return sum(1 for st in p.steps if st.op == op)
    got = {}
    for r in worklist.parse_file(gwl)[0]:
        got[r.kind] = got.get(r.kind, 0) + 1
    if got.get('A', 0) != wc(proto, 'aspirate') or got.get('D', 0) != wc(proto, 'dispense'):
        return False, 'gwl record mismatch: %s vs asp=%d disp=%d' % (got, wc(proto, 'aspirate'),
                                                                     wc(proto, 'dispense'))

    table, _ = stage.bind(back, inst)
    anchor, _n = stage.head_anchor(ARM)
    frames, events, moves = stage.build(back, table, 60.0, 15.0)
    bad = [f for f in frames if not (0 <= f['tx'] <= stage.DECK_W and 0 <= f['ty'] <= stage.DECK_D)]
    if not frames or bad:
        return False, 'frames=%d out_of_envelope=%d' % (len(frames), len(bad))
    liq = [e['liquid_mm'] for e in events if e['op'] in ('aspirate', 'dispense')]
    if len(set(liq)) < 2:
        return False, 'liquid level never changed: %s' % liq[:4]
    return True, 'ops=1 steps=%d frames=%d events=%d liq=%s' % (
        len(proto.steps), len(frames), len(events), [round(x, 1) for x in liq[:4]])


def run_ir(path, inst, want_events):
    proto = stage.Protocol.from_dict(json.load(open(path, encoding='utf-8')))
    table, unmatched = stage.bind(proto, inst)
    exact = sum(1 for v in table.values() if v['matched_by'] == 'exact')
    frames, events, moves = stage.build(proto, table, 60.0, 15.0)
    bad = [f for f in frames if not (0 <= f['tx'] <= stage.DECK_W and 0 <= f['ty'] <= stage.DECK_D)]
    ok = (not unmatched and exact == len(table) and len(frames) > 0 and not bad
          and len(events) == want_events)
    liq = [e['liquid_mm'] for e in events if e['op'] in ('aspirate', 'dispense')]
    return ok, 'bindings=%d(exact %d) events=%d frames=%d ooe=%d liq=%s' % (
        len(table), exact, len(events), len(frames), len(bad), [round(x, 1) for x in liq[:5]])


def main():
    os.makedirs(OUTDIR, exist_ok=True)
    inst = nl.deck_names(DECK)
    rows = []

    for tag, text in NL_CASES:
        ok, msg = run_nl(text, inst, tag)
        rows.append(('NL ' + tag, ok, msg))

    deck_ir = os.path.join(HERE, 'protocols', 'deck_dilution_3step.json')
    ok, msg = run_ir(deck_ir, inst, 8)
    rows.append(('IR deck_dilution_3step', ok, msg))

    # 搬板：时间轴必须给出 from/to 与帧窗，且两点不同
    rep = nl.parse('把 QC_96 Well Flat 搬到 QC_96 Well Flat_2', inst)
    if not rep['operations']:
        rows.append(('搬板动画', False, '没解析出 move'))
    else:
        p2, spec2 = nl.build_protocol(rep, inst)
        p2 = expand.expand(p2, spec2)
        t2, _ = stage.bind(p2, inst)
        fr2, ev2, mv2 = stage.build(p2, t2, 60.0, 15.0)
        okm = (len(mv2) == 1 and mv2[0]['from'] != mv2[0]['to']
               and mv2[0]['f1'] > mv2[0]['f0'] and len(fr2) > 0)
        rows.append(('搬板动画', okm,
                     'moves=%d %s f%d..%d frames=%d' % (
                         len(mv2), mv2[0]['from'] if mv2 else '-',
                         mv2[0]['f0'] if mv2 else -1, mv2[0]['f1'] if mv2 else -1, len(fr2))))

    # 搬板之后：后续移液必须去**新位置**。
    # 判据不依赖绝对坐标：带 move 与不带 move 两次构建，吸液点之差应≈搬板位移
    txt_move = ('把 QC_96 Well Flat 搬到 QC_96 Well Flat_2，然后从 QC_96 Well Flat '
                '取 50 µL 到 QC_Reference Plate 的 A1')
    txt_plain = '从 QC_96 Well Flat 取 50 µL 到 QC_Reference Plate 的 A1'
    def _asp_x(txt):
        rp = nl.parse(txt, inst)
        if not rp['operations']:
            return None, None
        pp, sp = nl.build_protocol(rp, inst)
        pp = expand.expand(pp, sp)
        tt, _u = stage.bind(pp, inst)
        ff, ee, mm = stage.build(pp, tt, 60.0, 15.0)
        aa = [e for e in ee if e['op'] == 'aspirate']
        return (ff[aa[0]['frame']]['tx'] if aa else None), (mm[0] if mm else None)
    x_move, mv_rec = _asp_x(txt_move)
    x_plain, _ = _asp_x(txt_plain)
    if x_move is None or x_plain is None:
        rows.append(('搬板后移液跟新位置', False, '解析失败'))
    else:
        delta = (mv_rec['to'][0] - mv_rec['from'][0]) if mv_rec else 0.0
        shifted = abs((x_move - x_plain) - delta) <= 1.0
        rows.append(('搬板后移液跟新位置', shifted,
                     '位移=%.1f 吸液点差=%.1f（应为同值）' % (delta, x_move - x_plain)))

    # 整板液量记账：96 孔都要被记到（分列展开后一步盖 8 孔）
    rep = nl.parse('源板每孔 100 uL，从 QC_96 Well Flat 取 20 uL 到 QC_96 Well Flat_2 '
                   '的 A1:H12，8 通道', inst)
    if rep['operations']:
        p4, spec4 = nl.build_protocol(rep, inst)
        p4 = expand.expand(p4, spec4)
        t4, _u = stage.bind(p4, inst)
        L4 = stage.Liquid(p4, t4)
        stage.build(p4, t4, 60.0, 15.0, liquid=L4)
        srcw = [v for k, v in L4.vol.items() if k.startswith('QC_96 Well Flat|')]
        dstw = [v for k, v in L4.vol.items() if k.startswith('QC_96 Well Flat_2|')]
        okw = (len(srcw) == 96 and len(dstw) == 96
               and all(abs(v - 80.0) < 1e-6 for v in srcw)
               and all(abs(v - 20.0) < 1e-6 for v in dstw))
        rows.append(('整板逐孔液量记账', okw,
                     '源 %d 孔=%s 目标 %d 孔=%s' % (len(srcw), sorted({round(v, 1) for v in srcw}),
                                                   len(dstw), sorted({round(v, 1) for v in dstw}))))

    # 枪头：换头必须**按列**取/丢；不换头只取一次；超容量必须报错
    def _tips(txt):
        rp = nl.parse(txt, inst)
        pp, sp = nl.build_protocol(rp, inst)
        try:
            pp = expand.expand(pp, sp)
        except Exception as ex:
            return None, str(ex)
        return (sum(1 for x in pp.steps if x.op == 'get_tips'),
                sum(1 for x in pp.steps if x.op == 'drop_tips')), ''

    g1, e1 = _tips('源板每孔 100 uL，从 QC_96 Well Flat 取 20 uL 到 QC_96 Well Flat_2 的 A1:H12，8 通道，每次换枪头')
    g2, e2 = _tips('源板每孔 100 uL，从 QC_96 Well Flat 取 20 uL 到 QC_96 Well Flat_2 的 A1:H12，8 通道，不换枪头')
    # 两段 96 通道（192 根）= 正好用完两个同型号盒 -> 应当**成功换盒**（第 83 轮新增能力）
    g4, e4 = _tips('源板每孔 300 uL，从 QC_96 Well Flat 取 20 uL 到 QC_96 Well Flat_2 的 A1:H12，'
                   '96 通道，每次换枪头，然后从 QC_96 Well Flat 取 20 uL 到 QC_Reference Plate 的 A1:H12，'
                   '96 通道，每次换枪头')
    # 三段 96 通道（288 根）> 两个盒 192 位 -> 必须报错
    g3, e3 = _tips('源板每孔 300 uL，从 QC_96 Well Flat 取 20 uL 到 QC_96 Well Flat_2 的 A1:H12，'
                   '96 通道，每次换枪头，然后从 QC_96 Well Flat 取 20 uL 到 QC_Reference Plate 的 A1:H12，'
                   '96 通道，每次换枪头，然后从 QC_Reference Plate 取 20 uL 到 QC_Test Plate 450G 的 A1:H12，'
                   '96 通道，每次换枪头')
    ok_tips = ((g1 == (12, 12)) and (g2 == (1, 1)) and g4 is not None
               and (g3 is None and '枪头不够' in e3))
    rows.append(('枪头取放策略', ok_tips,
                 '换头=%s 不换=%s 换盒=%s 超量=%s'
                 % (g1, g2, g4, (e3 or '')[:20])))

    # 负例：必须拒绝，而不是瞎猜
    rep = nl.parse('从 QC_96 Well Flat 取 100 µL', inst)
    rows.append(('NL 负例(缺目标)', len(rep['operations']) == 0 and bool(rep['unparsed']),
                 'unparsed=%s' % rep['unparsed'][:1]))

    print('%-24s %-6s %s' % ('case', 'verdict', 'detail'))
    print('-' * 100)
    good = 0
    for name, ok, msg in rows:
        good += 1 if ok else 0
        print('%-24s %-6s %s' % (name, 'PASS' if ok else 'FAIL', msg))
    print('-' * 100)
    print('%d/%d passed' % (good, len(rows)))
    return 0 if good == len(rows) else 1


if __name__ == '__main__':
    sys.exit(main())
