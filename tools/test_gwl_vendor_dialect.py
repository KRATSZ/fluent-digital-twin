# -*- coding: utf-8 -*-
"""厂商 legacy 方言回归：5 个上游样本，**逐字段**比对，不看"有没有抛异常"。

夹具：tests/fixtures/vendor_refs/samples/（由 tools/fetch_vendor_refs.py 拉取，
commit 与 sha256 见 tests/fixtures/vendor_refs/MANIFEST.json）

为什么写成逐字段：
  这个项目历史上栽过 14 次"解析不报错就算过"。legacy 方言少一个字段
  （没有 ForcedRackType），补空位之后**所有字段都能取到值**，
  如果只断言"字段非空"，字段整体错位一格也照样绿。所以这里：
    1. 期望值按**行号 + 字段名**写死（人工看过原文件后抄下来的）
    2. 记录条数与原始字节里对应的行数独立核对一遍
    3. CRLF 版本与 LF 版本必须产出**完全相同的记录流**
    4. legacy10 升到 canonical11 之后，重解析回来的字段值必须一字不差

方言依据（代码级）：tests/fixtures/vendor_refs/source/Fluent.py
  asp_disp.field_order = _ID, RackLabel, RackID, RackType, Position, TubeID,
                         Volume, LiquidClass, TipType, TipMask, ForceRackType   -> 11 段
  Reagent_distribution.key_order = _ID + 16 个字段（ExcludedDestWell 收尾）-> 17 段
  上游 tests/data 的样本各少一段（ForceRackType / ExcludedDestWell），即 10 段 / 16 段。
"""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
sys.path.insert(0, HERE)

from core import worklist as W  # noqa: E402

SAMPLES = os.path.join(HERE, 'tests', 'fixtures', 'vendor_refs', 'samples')
FAILS = []


def check(cond, what, got=None):
    if cond:
        print('   PASS %s' % what)
    else:
        print('   FAIL %s   实际=%r' % (what, got))
        FAILS.append(what)
    return cond


def raw_lines(path):
    """按字节自己切一遍，作为"解析器有没有偷偷丢行"的独立参照。"""
    with open(path, 'rb') as fh:
        data = fh.read()
    return [l for l in data.decode('utf-8-sig', errors='replace').splitlines() if l.strip()]


def fields(rec):
    return (rec.kind, rec.rack_label, rec.rack_id, rec.rack_type, rec.position,
            rec.tube_id, rec.volume, rec.liquid_class, rec.tip_type, rec.tip_mask,
            rec.forced_rack_type)


def case_tecan_dilute():
    p = os.path.join(SAMPLES, 'TECAN_dilute.gwl')
    print('== TECAN_dilute.gwl（legacy10，LF）')
    recs, stats, info = W.scan_file(p)
    raw = raw_lines(p)
    check(info['newline'] == 'LF', 'LF 换行', info['newline'])
    check(len(recs) == len(raw) == 394, '记录数 = 原始行数 = 394', (len(recs), len(raw)))
    check(stats == {'C': 2, 'A': 100, 'D': 192, 'W': 100}, '记录种类统计', stats)
    check(info['dialects'] == {'legacy10': 292, 'wash_bare': 100}, '方言分布', info['dialects'])
    ad = [r for r in recs if r.kind in ('A', 'D')]
    check(len(ad) == sum(1 for l in raw if l[:2] in ('A;', 'D;')), 'A/D 条数与原始行一致')
    check(all(r.n_fields == 10 for r in ad), '每条 A/D 都是 10 段')
    check(all(r.dialect == 'legacy10' for r in ad), '每条 A/D 都判成 legacy10')
    r0 = ad[0]
    want = ('A', '100ml_1', '', '', '1', '', '45.3', 'Water Free Multi', '', '', '')
    check(fields(r0) == want, '第 1 条 A 记录逐字段', fields(r0))
    rl = ad[-1]
    want = ('D', '96 Well[001]', '', '', '96', '', '30.0', 'Water Contact Wet Single', '', '', '')
    check(fields(rl) == want, '最后一条 D 记录逐字段', fields(rl))
    # 体积必须都能转成 float（纯数字的孔位 + 体积是这份文件的核心特征）
    bad = [r.raw for r in ad if not r.volume.replace('.', '', 1).isdigit()]
    check(not bad, '所有 A/D 体积都是数字（没有错位到别的字段）', bad[:2])
    check(all(r.position.isdigit() and 1 <= int(r.position) <= 96 for r in ad),
          '孔位是纯数字且在 1..96 内')
    check({r.rack_label for r in ad} == {'100ml_1', '96 Well[001]'}, '只有两个耗材',
          sorted({r.rack_label for r in ad}))


def case_basic_96well():
    p = os.path.join(SAMPLES, 'basic_96well.gwl')
    print('== basic_96well.gwl（legacy10，LF）')
    recs, stats, info = W.scan_file(p)
    raw = raw_lines(p)
    check(len(recs) == len(raw) == 463, '记录数 = 原始行数 = 463', (len(recs), len(raw)))
    check(stats == {'C': 5, 'A': 139, 'D': 180, 'W': 139}, '记录种类统计', stats)
    ad = [r for r in recs if r.kind in ('A', 'D')]
    check(all(r.n_fields == 10 for r in ad), '每条 A/D 都是 10 段')
    want = ('A', 'micro15[001]', '', '', '1', '', '157.2', 'MasterMix Free Multi', '', '', '')
    check(fields(ad[0]) == want, '第 1 条 A 记录逐字段', fields(ad[0]))
    want = ('D', '96 Well[008]', '', '', '1', '', '13.1', 'MasterMix Free Multi', '', '', '')
    check(fields(ad[1]) == want, '第 2 条 D 记录逐字段', fields(ad[1]))
    want = ('A', 'micro15[007]', '', '', '1', '', '8.9', 'Water Contact Wet Single', '', '', '')
    check(fields(ad[-2]) == want, '倒数第 2 条 A 记录逐字段', fields(ad[-2]))
    want = ('D', '96 Well[008]', '', '', '45', '', '8.9', 'Water Contact Wet Single', '', '', '')
    check(fields(ad[-1]) == want, '最后一条 D 记录逐字段', fields(ad[-1]))
    labels = sorted({r.rack_label for r in ad})
    check(labels == ['96 Well[001]', '96 Well[003]', '96 Well[008]',
                     'micro15[001]', 'micro15[003]', 'micro15[004]',
                     'micro15[005]', 'micro15[006]', 'micro15[007]'],
          '[NNN] 后缀被原样保留（9 个耗材名）', labels)
    lcs = sorted({r.liquid_class for r in ad})
    check(lcs == ['MasterMix Free Multi', 'Water Contact Wet Single', 'Water Free Single'],
          '液体类别取自第 8 字段（没有错位）', lcs)
    check(all(r.position.isdigit() and 1 <= int(r.position) <= 96 for r in ad),
          '孔位是纯数字且在 1..96 内')


def case_basic_96well_win():
    print('== basic_96well_win.gwl（CRLF，内容应与 LF 版逐字段相同）')
    a = os.path.join(SAMPLES, 'basic_96well.gwl')
    b = os.path.join(SAMPLES, 'basic_96well_win.gwl')
    ra, sa, ia = W.scan_file(a)
    rb, sb, ib = W.scan_file(b)
    check(ia['newline'] == 'LF' and ib['newline'] == 'CRLF', '换行识别 LF / CRLF',
          (ia['newline'], ib['newline']))
    check(ib['crlf'] == 463 and ib['lf'] == 0, 'CRLF 行数 463 / 裸 LF 0',
          (ib['crlf'], ib['lf']))
    check(sa == sb, '两种换行的记录种类统计相同', (sa, sb))
    # 这才是 CRLF 支持的证据：记录流逐字段相等
    fa = [fields(r) for r in ra]
    fb = [fields(r) for r in rb]
    check(len(fa) == len(fb), '记录条数相同', (len(fa), len(fb)))
    diff = [(i, x, y) for i, (x, y) in enumerate(zip(fa, fb)) if x != y]
    check(not diff, '逐字段完全相同（差异 %d 处）' % len(diff), diff[:2])
    # 原始字节里每行都以 \r\n 结尾（不许只有一部分）
    with open(b, 'rb') as fh:
        data = fh.read()
    n_crlf = data.count(b'\r\n')
    n_bare_lf = data.count(b'\n') - n_crlf
    check(n_bare_lf == 0 and n_crlf == 463, '字节级：463 个 CRLF，0 个裸 LF',
          (n_crlf, n_bare_lf))


def case_multi_dispense():
    p = os.path.join(SAMPLES, 'multi_dispense.gwl')
    print('== multi_dispense.gwl（canonical11 + 裸 W;）')
    recs, stats, info = W.scan_file(p)
    check(len(recs) == 4, '4 条记录', len(recs))
    check(stats == {'A': 1, 'D': 2, 'W': 1}, '记录种类统计', stats)
    check(info['dialects'] == {'canonical11': 3, 'wash_bare': 1}, '方言分布', info['dialects'])
    want = ('A', '96 Well Skirted PCR[002]', '', '', '1', '', '10', '', '', '', '')
    check(fields(recs[0]) == want, '第 1 条（11 段，液体类别为空）', fields(recs[0]))
    want = ('D', '384 Well[001]', '', '', '2', '', '5', '', '', '', '')
    check(fields(recs[2]) == want, '第 3 条 孔位 2 / 5 µl', fields(recs[2]))
    check(recs[3].kind == 'W' and recs[3].to_line() == 'W;', '裸 W; 原样回写', recs[3].to_line())
    # canonical11 的行必须能一字不差回写
    same = [r.raw == r.to_line() for r in recs if r.kind in ('A', 'D')]
    check(all(same), 'canonical11 的 A/D 行原样回写', same)


def case_reagent_dispense():
    p = os.path.join(SAMPLES, 'reagent_dispense.gwl')
    print('== reagent_dispense.gwl（R 记录，rdist16）')
    recs, stats, info = W.scan_file(p)
    check(len(recs) == 1 and recs[0].kind == 'R', '1 条 R 记录', stats)
    r = recs[0]
    check(info['dialects'] == {'rdist16': 1}, '方言 = rdist16', info['dialects'])
    want = {
        'SrcRackLabel': '100ml_2', 'SrcRackID': '', 'SrcRackType': '',
        'SrcPosStart': '1', 'SrcPosEnd': '1',
        'DestRackLabel': '96 Well Skirted PCR[003]', 'DestRackID': '', 'DestRackType': '',
        'DestPosStart': '1', 'DestPosEnd': '96',
        'Volume': '20', 'LiquidClass': 'Water Free Multi',
        'NoOfDiTiReuses': '1', 'NoOfMultiDisp': '5', 'Direction': '0',
        'ExcludedDestWell': '',
    }
    check(r.named == want, '16 个分名字段逐字段', r.named)
    check(r.rack_label == '100ml_2' and r.volume == '20' and r.liquid_class == 'Water Free Multi',
          '常用字段映射到通用槽位', (r.rack_label, r.volume, r.liquid_class))
    # 以前这里字段全丢，只剩 kind —— 现在回写必须还原成同一行
    check(r.to_line() == r.raw, 'R 记录原样回写', (r.to_line(), r.raw))


def case_upconvert():
    """legacy10 -> canonical11 的升格：段数变了，但字段值一个都不能变。"""
    print('== legacy10 升格到 canonical11（段数变、字段值不变）')
    p = os.path.join(SAMPLES, 'TECAN_dilute.gwl')
    recs, _s, _i = W.scan_file(p)
    ad = [r for r in recs if r.kind in ('A', 'D')]
    for r in ad:
        line = r.to_line()
        if len(line.split(';')) != 11:
            check(False, '升格后应为 11 段', line)
            return
    up = [W.parse_line(r.to_line()) for r in ad]
    diff = [(a.raw, b.n_fields, fields(a), fields(b))
            for a, b in zip(ad, up) if fields(a) != fields(b)]
    check(not diff, '%d 条记录升格后重解析字段值不变' % len(ad), diff[:1])
    check(all(b.n_fields == 11 for b in up), '重解析后 n_fields=11')
    check(all(b.dialect == 'canonical11' for b in up), '重解析后 dialect=canonical11')


def case_wash_fidelity():
    print('== W 记录：裸 W; 与 W1; 都原样保持')
    for raw, want in (('W;', 'W;'), ('W1;', 'W1;'), ('W;3', 'W3;'), ('W2;', 'W2;')):
        r = W.parse_line(raw)
        check(r is not None and r.to_line() == want, '%-5s -> %-5s' % (raw, want),
              (r.to_line() if r else None))
    r = W.parse_line('W;')
    check(r.kind == 'W' and r.dialect == 'wash_bare', '裸 W; 判定为 wash_bare',
          (r.kind, r.dialect))


def case_no_silent_drop():
    """任何一条记录都不许"看着有、其实字段空"：标签/孔位/体积三件套必须齐全。"""
    print('== 无静默丢字段（5 个样本全扫）')
    bad = []
    for nm in sorted(os.listdir(SAMPLES)):
        if not nm.endswith('.gwl'):
            continue
        recs, _s, _i = W.scan_file(os.path.join(SAMPLES, nm))
        for r in recs:
            if r.kind in ('A', 'D'):
                if not r.rack_label or not r.position or not r.volume:
                    bad.append((nm, r.raw))
            elif r.kind == 'R':
                if not r.named.get('SrcRackLabel') or not r.named.get('DestRackLabel'):
                    bad.append((nm, r.raw))
    check(not bad, '所有动作记录都有 耗材名/孔位/体积', bad[:3])


def main():
    print('夹具目录 : %s' % os.path.relpath(SAMPLES, HERE))
    case_tecan_dilute()
    case_basic_96well()
    case_basic_96well_win()
    case_multi_dispense()
    case_reagent_dispense()
    case_upconvert()
    case_wash_fidelity()
    case_no_silent_drop()
    print('-' * 60)
    if FAILS:
        print('FAIL %d 项：%s' % (len(FAILS), FAILS[:6]))
        return 1
    print('全部逐字段断言通过')
    return 0


if __name__ == '__main__':
    sys.exit(main())
