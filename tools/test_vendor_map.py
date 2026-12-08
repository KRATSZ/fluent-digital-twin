# -*- coding: utf-8 -*-
"""映射层回归：原厂名 -> 本机台面名。

盯的是"假阳性"，不是"覆盖率好看"：
  - 384 孔型号**必须**判成 gap（曾经被 mapped 到 96 孔平底板上，是错的最坏形态：
    名字对得上、孔数不对，预览和校验都会跟着错）
  - 认不出的名字必须是 unknown，不许回落成"最像的那个"
  - 200 µl 枪头有两个不同型号能承接，必须报 ambiguous 让人挑
  - templates/vendor_labware_map.json 必须与当前代码算出来的一致（防漂移）
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
sys.path.insert(0, HERE)

from core import vendor_map as VM  # noqa: E402

FAILS = []


def check(cond, what, got=None):
    if cond:
        print('   PASS %s' % what)
    else:
        print('   FAIL %s   实际=%r' % (what, got))
        FAILS.append(what)
    return cond


def case_arm():
    """决策 2：200 µl 枪头盒按臂选，缺上下文不猜。"""
    vendor = VM.load_vendor_labware()
    deck = VM.load_deck()
    name = 'FCA, 200ul SBS High'

    r_none = VM.resolve(name, vendor, deck)
    check(r_none['status'] == 'ambiguous', '不给臂上下文 -> 保持 ambiguous', r_none['status'])
    check(VM.ARM_HINT in (r_none['why'] or ''), 'ambiguous 时给出臂提示语', r_none['why'])
    check(set(r_none.get('by_arm') or {}) == {'liha', 'mca96'}, '两条臂的结论都列出来',
          r_none.get('by_arm'))

    r_liha = VM.resolve(name, vendor, deck, arm='liha')
    check(r_liha['status'] == 'mapped', 'arm=liha -> mapped', r_liha['status'])
    check(r_liha['local'] and all(VM.type_key(n) == 'fca 200ul' for n in r_liha['local']),
          'arm=liha 落到的都是 FCA 200ul 这一型号（%d 个实例）' % len(r_liha['local']),
          r_liha['local'])
    check('QC_FCA 200ul' in r_liha['local'], 'arm=liha 的首选实例是 QC_FCA 200ul',
          r_liha['local'])

    r_mca = VM.resolve(name, vendor, deck, arm='mca96')
    check(r_mca['status'] == 'mapped', 'arm=mca96 -> mapped', r_mca['status'])
    check(r_mca['local'] == ['QC_MCA96 200ul SBS'], 'arm=mca96 落到 MCA96 的 SBS 盒',
          r_mca['local'])
    check(not (set(r_liha['local']) & set(r_mca['local'])),
          '两种上下文的落位互不相同（不是同一个答案换皮）',
          (r_liha['local'], r_mca['local']))

    # 该臂上真没有这种容量的盒 -> gap，不许退回"同类的别的盒"
    r = VM.resolve('FCA, 1000ul SBS', vendor, deck, arm='liha')
    check(r['status'] == 'gap', 'LiHa 上没有 1000 µl 盒 -> gap', (r['status'], r['local']))
    r = VM.resolve('FCA, 10ul SBS High', vendor, deck, arm='mca96')
    check(r['status'] == 'gap', 'MCA96 上没有 10 µl 盒 -> gap', (r['status'], r['local']))

    # 单份 gwl 也吃 --arm（虽然样本里没有枪头盒记录，接口必须一致）
    gwl = os.path.join(HERE, 'tests', 'fixtures', 'vendor_refs', 'samples', 'basic_96well.gwl')
    a0 = VM.check_worklist(gwl, vendor, deck)
    a1 = VM.check_worklist(gwl, vendor, deck, arm='liha')
    check(a0['arm'] is None and a1['arm'] == 'liha', 'check_worklist 记住臂上下文',
          (a0['arm'], a1['arm']))

    # 覆盖率：两条臂各自算，200 µl 在两边都应该是 mapped
    for a in ('liha', 'mca96'):
        cov = VM.coverage(vendor, deck, arm=a)
        st = {r['name']: r['status'] for r in cov['rows']}
        check(st.get(name) == 'mapped', 'arm=%s 覆盖率里 200 µl 是 mapped' % a, st.get(name))


def case_tube_capacity():
    """决策 3：管位容量从网格算，判定跟着数据走。"""
    vendor = VM.load_vendor_labware()
    deck = VM.load_deck()
    tab = VM.load_tube_capacity()
    check(bool(tab), 'templates/tube_capacity.json 读得到（%d 个管子）' % len(tab), sorted(tab))
    t16 = tab.get('tube_16x100')
    check(t16 is not None, 'tube_16x100 在表里')
    check(t16 and t16['evidence'].startswith('推测（几何近似'),
          '容积标 推测（几何近似）', t16 and t16['evidence'])
    check(t16 and t16['volume_ul'] > t16['volume_thin_wall_ul'] * 0.5,
          '估算容积与薄壁上界同量级（没算飞）',
          t16 and (t16['volume_ul'], t16['volume_thin_wall_ul']))
    v = VM.tube_cap_ul('G16x100mm[003]', tab)
    check(v and abs(v - t16['volume_ul']) < 1e-6, 'G16x100mm[003] -> tube_16x100 的容积', v)

    # 四个容量相关型号：估算容积够装 -> mapped
    for name, need in (('1.5ml Eppendorf', 1200), ('2ml Eppendorf', 1800),
                       ('5ml Eppendorf waste', 4800), ('10ml Falcon', 10000)):
        r = VM.resolve(name, vendor, deck)
        check(r['status'] == 'mapped', '%s（%s µl）够装 -> mapped' % (name, need),
              (r['status'], r['why']))

    # 把同一张表换成"装不下"的假设值，判定必须跟着翻转成 gap（证明不是写死的结论）
    fake = {'tube_16x100': {'name': 'tube_16x100', 'volume_ul': 500.0,
                            'evidence': '推测（几何近似 + 壁厚假设）', 'wall_mm': 1.0}}
    r = VM.resolve('10ml Falcon', vendor, deck, tube_table=fake)
    check(r['status'] == 'gap', '估算容积 500 µl 时装不下 10 ml -> gap', (r['status'], r['why']))
    check('装不下' in (r['why'] or ''), 'gap 的原因写清"装不下"', r['why'])


def main():
    vendor = VM.load_vendor_labware()
    deck = VM.load_deck()
    check(len(vendor) == 28, '上游耗材表 28 个型号', len(vendor))
    check(len(deck) >= 100, '本机台面实例 >= 100', len(deck))

    # --- 名字拆解
    check(VM.split_index('96 Well[008]') == ('96 Well', 8), '[NNN] 拆解',
          VM.split_index('96 Well[008]'))
    check(VM.split_index('100ml_1') == ('100ml_1', None), '无 [NNN] 原样',
          VM.split_index('100ml_1'))
    check(VM.type_key('QC_FCA 10ul') == VM.type_key('QC_FCA 10ul_2') == 'fca 10ul',
          '同型号不同实例折成一个型号键',
          (VM.type_key('QC_FCA 10ul'), VM.type_key('QC_FCA 10ul_2')))

    # --- 单条解析：上游登记过的
    r = VM.resolve('100ml_1', vendor, deck)
    check(r['status'] == 'mapped' and r['local'] == ['QC_100ml'],
          '100ml_1 -> QC_100ml（100ml 槽）', (r['status'], r['local']))
    r = VM.resolve('FCA, 50ul SBS High', vendor, deck)
    check(r['status'] == 'mapped' and r['local'] == ['QC_MCA96 50ul Filtered SBS'],
          '50 µl 枪头盒唯一', (r['status'], r['local']))

    # --- 关键假阳性防线
    r = VM.resolve('384 Well Biorad PCR', vendor, deck)
    check(r['status'] == 'gap', '384 孔型号必须是 gap（不许落到 96 孔板）',
          (r['status'], r['local']))
    r = VM.resolve('PCR Adapter 384 Well and 384 Well Biorad PCR', vendor, deck)
    check(r['status'] == 'gap', '384 孔适配器也是 gap', (r['status'], r['local']))
    r = VM.resolve('FCA, 200ul SBS High', vendor, deck)
    check(r['status'] == 'ambiguous', '200 µl 枪头两种型号 -> ambiguous 交人挑',
          (r['status'], r['local'][:3]))

    # --- fail-closed：不认识的名字
    r = VM.resolve('这玩意不存在[001]', vendor, deck)
    check(r['status'] == 'unknown' and not r['local'],
          '不认识的名字 -> unknown（不回落）', (r['status'], r['local']))

    # --- 覆盖率
    cov = VM.coverage(vendor, deck)
    check(cov['mapped'] >= 20, 'mapped >= 20/28', cov['mapped'])
    check(cov['ambiguous'] <= 4, 'ambiguous <= 4（决策 2/3 之后只剩缺臂上下文的 200 µl）',
          cov['ambiguous'])
    check(cov['gap'] == 2, 'gap = 2（两条 384 孔型号）', cov['gap'])
    check(cov['mapped'] + cov['ambiguous'] + cov['gap'] == cov['total'],
          '三类之和 = 总数')

    # --- 单份 gwl 的耗材名校验
    gwl = os.path.join(HERE, 'tests', 'fixtures', 'vendor_refs', 'samples', 'multi_dispense.gwl')
    res = VM.check_worklist(gwl, vendor, deck)
    names = {r['vendor']: r['status'] for r in res['rows']}
    check(names.get('96 Well Skirted PCR') == 'mapped', '96 Well Skirted PCR 有落位', names)
    check(names.get('384 Well') == 'gap', '384 Well 在样本里被报成 gap', names)
    check(len(res['unresolved']) == 1, '未落位数 = 1', res['unresolved'])

    case_arm()
    case_tube_capacity()

    # --- 映射表防漂移
    table = VM.mapping_table(vendor, deck)
    if os.path.exists(VM.MAP_JSON):
        disk = json.load(open(VM.MAP_JSON, encoding='utf-8'))
        same = json.loads(json.dumps(table, ensure_ascii=False, sort_keys=True)) == \
            json.loads(json.dumps(disk, ensure_ascii=False, sort_keys=True))
        check(same, '%s 与当前代码算出来的一致' % os.path.relpath(VM.MAP_JSON, HERE),
              '不一致就重跑 python tools/vendor_map.py emit')
    else:
        check(False, '缺 %s（先跑 python tools/vendor_map.py emit）' % VM.MAP_JSON)

    print('-' * 60)
    if FAILS:
        print('FAIL %d 项：%s' % (len(FAILS), FAILS[:6]))
        return 1
    print('映射层断言全部通过（含假阳性防线）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
