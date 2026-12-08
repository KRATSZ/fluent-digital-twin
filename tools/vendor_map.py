# -*- coding: utf-8 -*-
"""原厂名 <-> 本机台面名：覆盖率报告 / 映射表导出 / 单份 gwl 的耗材名校验。

    python tools/vendor_map.py report                 # 28 个上游型号的覆盖率 + 缺口 TOP5
    python tools/vendor_map.py emit                   # 重新生成 templates/vendor_labware_map.json
    python tools/vendor_map.py check tests/fixtures/vendor_refs/samples/basic_96well.gwl
    python tools/vendor_map.py check --all            # 5 个样本逐个校验
    python tools/vendor_map.py report --arm liha       # 指定臂（200 µl 枪头盒按臂选）
    python tools/vendor_map.py report --arm mca96

臂上下文：200 µl 枪头盒本机有两种（QC_FCA 200ul / QC_MCA96 200ul SBS），
8 通道走 LiHa 的 FCA 盒、96 通道走 MCA96 的 SBS 盒。**只看工作单判断不出臂**
（.gwl 里没有臂字段），所以不给 --arm 时保持 ambiguous 并提示，不猜。

判定口径（为什么不叫"匹配率"）：一个上游型号只有在本机台面上**唯一**找到同锚点、
同容量的落位，才算 mapped；锚点上有多个候选（比如 7mm 巢位上放哪个 96 孔板）
记成 ambiguous，需要人指定；锚点在本机上根本不存在记成 gap。三种都要报出来，
否则"覆盖率 100%"只是把模糊匹配的假阳性算成了真阳性。
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
sys.path.insert(0, HERE)

from core import vendor_map as VM  # noqa: E402

SAMPLES = os.path.join(HERE, 'tests', 'fixtures', 'vendor_refs', 'samples')
STATUS_CN = {'mapped': 'mapped', 'ambiguous': 'ambig.', 'gap': 'GAP', 'unknown': 'UNKNOWN'}


def cmd_report(a):
    vendor = VM.load_vendor_labware(a.vendor)
    deck = VM.load_deck(a.deck)
    arm = VM.normalize_arm(getattr(a, 'arm', None))
    cov = VM.coverage(vendor, deck, arm=arm)
    print('上游耗材表 : %s（%d 个型号）' % (os.path.relpath(a.vendor or VM.VENDOR_LABWARE, HERE),
                                       cov['total']))
    print('本机台面   : %s（%d 个实例）' % (os.path.relpath(a.deck or VM.DECK, HERE), len(deck)))
    print('臂上下文   : %s' % (VM.ARM_CN.get(arm, '未指定（枪头盒会保持 ambiguous 并提示）')))
    print('-' * 104)
    print('%-6s %-8s %-6s %-46s %s' % ('状态', '类别', '上限', '上游型号', '本机落位'))
    print('-' * 104)
    for r in cov['rows']:
        loc = ','.join(r['local'][:2]) if r['local'] else '-'
        if len(r['local']) > 2:
            loc += ' (+%d)' % (len(r['local']) - 2)
        print('%-6s %-8s %-6s %-46s %s' % (STATUS_CN[r['status']], r['category'] or '?',
                                           r['max_volume'] if r['max_volume'] is not None else '?',
                                           r['name'][:46], loc))
    print('-' * 104)
    n = cov['total'] or 1
    print('coverage: mapped %d/%d = %.0f%% ；ambiguous %d ；gap %d'
          % (cov['mapped'], cov['total'], 100.0 * cov['mapped'] / n,
             cov['ambiguous'], cov['gap']))
    gaps = [r for r in cov['rows'] if r['status'] != 'mapped']
    tiprows = [r for r in cov['rows'] if r['category'] == 'tip']
    if tiprows:
        print('\n枪头盒按臂（.gwl 里没有臂字段，所以两条臂并列）:')
        for r in tiprows:
            ba = r.get('by_arm') or {}
            print('   %-32s %-9s LiHa:%-18s MCA96:%s'
                  % (r['name'][:32], STATUS_CN[r['status']],
                     ','.join(ba.get('liha') or []) or '-',
                     ','.join(ba.get('mca96') or []) or '-'))
    print('\n缺口/待定 %d 条（按影响面排序：类别缺口 > 单型号缺口）:' % len(gaps))
    seen_cat = {}
    for r in gaps:
        seen_cat.setdefault(r['category'], []).append(r)
    order = sorted(gaps, key=lambda r: (0 if r['status'] == 'gap' else 1,
                                        -(r['wells'] or 0)))
    for i, r in enumerate(order[:5], 1):
        print('  TOP%d %-6s %-26s wells=%-4s %s'
              % (i, r['status'], r['name'][:26], r['wells'], (r['why'] or '')[:60]))
    if a.json:
        with open(a.json, 'w', encoding='utf-8', newline='\n') as fh:
            json.dump(VM.mapping_table(vendor, deck, arm=arm), fh,
                      ensure_ascii=False, indent=2)
            fh.write('\n')
        print('\nJSON: %s' % a.json)
    return 0


def cmd_emit(a):
    vendor = VM.load_vendor_labware(a.vendor)
    deck = VM.load_deck(a.deck)
    table = VM.mapping_table(vendor, deck, arm=getattr(a, 'arm', None))
    out = a.out or VM.MAP_JSON
    with open(out, 'w', encoding='utf-8', newline='\n') as fh:
        json.dump(table, fh, ensure_ascii=False, indent=2)
        fh.write('\n')
    print('写出 %s（%d 条映射，stats=%s）'
          % (os.path.relpath(out, HERE), len(table['entries']), table['stats']))
    return 0


def cmd_check(a):
    vendor = VM.load_vendor_labware(a.vendor)
    deck = VM.load_deck(a.deck)
    paths = []
    if a.all:
        paths = sorted(glob.glob(os.path.join(SAMPLES, '*.gwl')))
    else:
        paths = list(a.files)
    if not paths:
        print('没给文件。用法：python tools/vendor_map.py check <a.gwl> ... 或 --all')
        return 2
    bad = 0
    for p in paths:
        if not os.path.exists(p):
            print('路径不存在：%s' % p)
            return 2
        res = VM.check_worklist(p, vendor, deck, arm=getattr(a, 'arm', None))
        print('== %s  （%d 个耗材名）' % (os.path.relpath(p, HERE), res['names']))
        for r in res['rows']:
            loc = r['local'][0] if r['local'] else '-'
            mark = '' if r['status'] == 'mapped' else '  <== %s' % STATUS_CN[r['status']]
            print('   %-26s %-8s -> %-26s%s' % (r['vendor'], r['category'] or '?', loc, mark))
        if res['unresolved']:
            bad += len(res['unresolved'])
            print('   找不到落位 %d 个：%s' % (len(res['unresolved']),
                                          [r['vendor'] for r in res['unresolved']]))
        print('')
    return 0 if bad == 0 else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', nargs='?', default='report',
                    choices=['report', 'emit', 'check'])
    ap.add_argument('files', nargs='*')
    ap.add_argument('--deck', default='')
    ap.add_argument('--vendor', default='')
    ap.add_argument('--out', default='')
    ap.add_argument('--json', default='')
    ap.add_argument('--all', action='store_true', help='check 时校验 5 个上游样本')
    ap.add_argument('--arm', default=None,
                    help='臂上下文：liha（8 通道/FCA 盒）或 mca96（96 通道/SBS 盒）')
    a = ap.parse_args()
    if a.cmd == 'emit':
        return cmd_emit(a)
    if a.cmd == 'check':
        return cmd_check(a)
    return cmd_report(a)


if __name__ == '__main__':
    sys.exit(main())
