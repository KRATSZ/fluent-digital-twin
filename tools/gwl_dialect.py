# -*- coding: utf-8 -*-
"""把我们的 GWL（名字+孔序号方言）转成厂商形状（索引+孔名方言）。

厂商真实生产工作单（tests/fixtures/vendor_SOP03.gwl）的形状：

    A;8;;;A1;;20;;;;
    D;10;;;A1;;20;;;;
    W;

我们的形状：

    A;QC_96 Well Flat;;96 Well Flat;1;;100;Water Free Single;;255;
    W1;

差异：f1 索引 / f3 类型 / f4 孔名 / f7 液体类别 / f9 tipmask / W 记录。

**机架索引必须由人给**（`--rack-map`）：厂商那份用的是 8/9/10，是运行当时的台面绝对编号；
那次运行的台面状态已经不在了（现在的 `Siat_Test_wht` 只剩 58 个组件），
所以不给就不转 —— 不猜编号。

用法:
  python tools/gwl_dialect.py in.gwl --rack-map "QC_96 Well Flat=8,QC_96 Well Flat_2=10" -o out.gwl
  python tools/gwl_dialect.py in.gwl --rack-map "8=8,10=10" -o out.gwl --identity
"""
from __future__ import annotations

import argparse
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
sys.path.insert(0, HERE)

from core import labware as lw, worklist  # noqa: E402


def parse_map(s):
    m = {}
    for part in (s or '').split(','):
        part = part.strip()
        if not part:
            continue
        if '=' not in part:
            raise SystemExit('rack-map 条目要写成 名字=索引：%r' % part)
        k, v = part.split('=', 1)
        m[k.strip()] = int(v.strip())
    return m


def convert(path, rack_map, identity=False):
    """读我们的 gwl -> 写厂商方言。identity=True 时 f1 原样带到索引列（用于已是索引的文件）。"""
    recs, meta = worklist.parse_file(path)
    lines = []
    unknown = set()
    for r in recs:
        kind = r.kind
        if kind in ('C',):
            continue                       # 厂商文件没有注释行
        if kind in ('W', 'W1'):
            lines.append('W;')
            continue
        if kind not in ('A', 'D'):
            continue
        label = r.rack_label
        if identity:
            try:
                idx = int(label)
            except ValueError:
                unknown.add(label)
                idx = None
        else:
            idx = rack_map.get(label)
            if idx is None:
                unknown.add(label)
        if idx is None:
            continue
        # 孔位：我们有可能是序号（"1"）也可能是孔名（"A1"），统一成孔名
        well = r.position
        if well and well.replace('.', '', 1).isdigit():
            t = lw.lookup(r.rack_type or '')
            if t is not None:
                well = worklist.position_to_well(int(float(well)), t) or well
        lines.append('%s;%d;;;%s;;%s;;;;' % (kind, idx, well, r.volume))
    return lines, unknown, meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('inp')
    ap.add_argument('--rack-map', default='')
    ap.add_argument('--identity', action='store_true',
                    help='f1 本身就是索引（已是索引方言的文件）')
    ap.add_argument('-o', '--out', required=True)
    a = ap.parse_args()

    rack_map = parse_map(a.rack_map)
    lines, unknown, meta = convert(a.inp, rack_map, a.identity)
    with open(a.out, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write('\n'.join(lines) + '\n')
    print('in  : %s  (%s)' % (a.inp, meta))
    print('out : %s  %d 行' % (a.out, len(lines)))
    if unknown:
        print('未给索引、已跳过的耗材：%s' % sorted(unknown))
    return 0 if lines else 2


if __name__ == '__main__':
    sys.exit(main())
