# -*- coding: utf-8 -*-
"""NL -> IR -> .gwl 回归用例（每句都必须解析出预期操作，且 GWL 能被重新解析）。"""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
sys.path.insert(0, HERE)

from core import expand, nl, validate, worklist  # noqa: E402

DECK = os.path.join(HERE, 'out', 'wt_full.json')
OUTDIR = os.path.join(HERE, 'out', 'nl')

CASES = [
    ('转移-范围孔', '从 QC_96 Well Flat 取 100 µL 到 QC_96 Well Flat_2 的 A1:H1，8 通道，每次换枪头', 'transfer', 1),
    ('转移-单孔', '把 50 µL 从 QC_96 Well Flat 移到 QC_96 Well Flat_2 的 A1', 'transfer', 1),
    ('转移-整板', '源板每孔 100 uL，transfer 20 uL from QC_96 Well Flat to QC_96 Well Flat_2, whole plate', 'transfer', 1),
    ('梯度稀释', '梯度稀释 4 级，每次 100 µL：QC_96 Well Flat -> QC_96 Well Flat_2 -> QC_Test Plate 450G', 'dilution_series', 1),
    ('分装', '源板每孔 300 µL，分装 50 µL 从 QC_96 Well Flat -> QC_96 Well Flat_2 -> QC_Reference Plate 的 A1:H1', 'dispense_series', 1),
    ('不换枪头', '从 QC_96 Well Flat 取 30 µL 到 QC_Test Plate 450G 的 A1:H1，不换枪头', 'transfer', 1),
    ('单通道', '单通道转移 10 µL 从 QC_96 Well Flat 到 QC_96 Well Flat_2 的 A1', 'transfer', 1),
    ('缺目标', '从 QC_96 Well Flat 取 100 µL', 'NONE', 0),
    # 英文 move：move A to B 是搬板，move 100 uL 是转移（第 119 轮加）
    ('英文 move 搬板', 'move QC_96 Well Flat_2 to QC_Reference Plate', 'move', 1),
    ('英文 move 带体积', 'move 100 uL from QC_96 Well Flat to QC_96 Well Flat_2 well A1',
     'transfer', 1),
    # 负体积必须被拒绝（正则会把 "-50 µL" 的负号吃掉，变成 +50）
    ('负体积', '源板每孔 300 µL，从 QC_96 Well Flat 取 -50 µL 到 QC_96 Well Flat_2 的 A1',
     'NONE', 0),
    # 非法孔位必须被**识别并报错**，不能静默回落成 A1（那会给出"看着正常但错"的答案）
    ('非法孔位', '源板每孔 300 µL，从 QC_96 Well Flat 取 50 µL 到 QC_96 Well Flat_2 的 I1',
     'transfer', 1),
    # 重复：实现方式是把整段操作复制 N 份，所以操作数是 3（不是 1）
    ('重复三次', '源板每孔 300 µL，从 QC_96 Well Flat 取 50 µL 到 QC_96 Well Flat_2 的 A1:H1，重复 3 次',
     'transfer', 3),
    ('目标预置液', '源板每孔 300 µL，目标板每孔 50 µL，从 QC_96 Well Flat 取 100 µL 到 '
                   'QC_96 Well Flat_2 的 A1', 'transfer', 1),
    # 四段真实句式：转移 -> 混匀 -> 梯度稀释 -> 搬板（"最后"必须能被切分）
    ('四段长句', '源板每孔 300 µL，从 QC_96 Well Flat 取 100 µL 到 QC_96 Well Flat_2 的 A1:H1，'
                 '8 通道，然后混匀 QC_96 Well Flat_2 的 A1:H1 3 次，每次 100 µL，'
                 '然后梯度稀释 2 级，每次 50 µL：QC_96 Well Flat_2 -> QC_Test Plate 450G，'
                 '最后把 QC_Test Plate 450G 搬到 QC_Reference Plate', 'transfer', 4),
    ('两句组合', '源板每孔 250 µL，混匀 QC_96 Well Flat 的 A1:H1 3 次，每次 100 µL，'
                 '然后从 QC_96 Well Flat 取 100 µL 到 QC_96 Well Flat_2 的 A1:H1', 'mix', 2),
]


# 非 pipetting 操作：能解析、能校验，但**写不进 .gwl**（工作单只表达吸/排/丢枪头）
NON_PIPETTING = [
    ('混匀', '混匀 QC_96 Well Flat 的 A1:H1 5 次，每次 100 µL', 'mix'),
    ('搬板', '把 QC_96 Well Flat 搬到 QC_96 Well Flat_2', 'move'),
    ('洗针', '洗针 3 次', 'wash'),
]


def main():
    os.makedirs(OUTDIR, exist_ok=True)
    inst = nl.deck_names(DECK)
    print('deck: %d instances\n' % len(inst))
    ok = 0
    for name, text, want_op, want_n in CASES:
        rep = nl.parse(text, inst)
        ops = rep['operations']
        got = ops[0]['op'] if ops else 'NONE'
        good = (got == want_op) and (len(ops) == want_n)
        if want_op == 'NONE':
            # negative case: must refuse, and must say why
            good = (len(ops) == 0 and bool(rep['unparsed']))
            print('%-12s %-4s %-16s ops=0 unparsed=%s'
                  % (name, 'PASS' if good else 'FAIL', 'NONE(refused)', rep['unparsed'][:1]))
            ok += 1 if good else 0
            continue
        proto, spec = nl.build_protocol(rep, inst)
        steps = vok = '-'
        expect_invalid = name.startswith('非法')      # 这些用例**应当**被校验拦下
        if good and ops:
            try:
                proto = expand.expand(proto, spec)
                steps = len(proto.steps)
                vr = validate.validate(proto)
                vok = 'ok' if vr.ok else 'ERR'
                if not vr.ok:
                    for i in vr.issues:
                        if i.level == 'error':
                            print('             validate: %s %s' % (i.code, i.message[:90]))
                gwl = os.path.join(OUTDIR, name + '.gwl')
                worklist.write_file(proto, gwl)
                recs, _m = worklist.parse_file(gwl)
                rt = len(recs)
            except Exception as ex:
                steps, vok, rt = 'EXC:%s' % str(ex)[:24], 'ERR', 0
        else:
            rt = 0
        if expect_invalid:
            good = good and vok == 'ERR'
        if good and vok == ('ERR' if expect_invalid else 'ok') and rt:
            ok += 1
        print('%-12s %-4s %-16s ops=%d steps=%-4s validate=%-3s gwl_lines=%-4s %s'
              % (name, 'PASS' if good else 'FAIL', got, len(ops), steps, vok, rt,
                 '' if good else ('unparsed=%s' % rep['unparsed'])))
        if not good:
            print('             text: %s' % text)
            print('             report: vol=%s wells=%s src=%s dst=%s'
                  % (rep['volume_ul'], rep['wells'], rep['source'], rep['dest']))
    # 非 pipetting 操作
    import contextlib
    import io as _io
    for tag, text, want in NON_PIPETTING:
        rep = nl.parse(text, inst)
        got = rep['operations'][0]['op'] if rep['operations'] else '-'
        proto, spec = nl.build_protocol(rep, inst)
        try:
            proto = expand.expand(proto, spec)
        except Exception as ex:
            print('%-12s FAIL expand: %s' % (tag, ex)); ok -= 1; continue
        vr = validate.validate(proto)
        gwl = os.path.join(OUTDIR, 'nonpip_' + tag + '.gwl')
        buf = _io.StringIO()
        with contextlib.redirect_stderr(buf):
            worklist.write_file(proto, gwl)
        n_ad = sum(1 for l in open(gwl, encoding='utf-8') if l[:2] in ('A;', 'D;'))
        good = (got == want and vr.ok and n_ad == 0 and '不能写进 .gwl' in buf.getvalue())
        ok += 1 if good else 0
        print('%-12s %-4s %-6s validate=%s gwl_ad_records=%d %s'
              % (tag, 'PASS' if good else 'FAIL', got, 'ok' if vr.ok else 'ERR', n_ad,
                 '（已提示不能写进 .gwl）' if '不能写进 .gwl' in buf.getvalue() else ''))

    print('\n%d/%d cases fully passed (parse + expand + validate + gwl round-trip)，'
          '另含 %d 个非 pipetting 用例' % (ok, len(CASES) + len(NON_PIPETTING), len(NON_PIPETTING)))
    return 0 if ok == len(CASES) + len(NON_PIPETTING) else 1


if __name__ == '__main__':
    sys.exit(main())
