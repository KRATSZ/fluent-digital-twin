# -*- coding: utf-8 -*-
"""CSV 工作单 → GWL（索引方言）。

实验室里常见的工作单来源就是一张 CSV。软件自己也有 `Convert CSV to GWL` 这条语句
（审计日志 2026-03-26 有记录），本工具复现它的输出格式。

输入 CSV（表头任意大小写，列名可带空格的常见变体）：

    SourceLabWare,SourceWell,TargetLabware,TargetWell,Volume
    8,A1,10,A1,20
    8,B1,10,B1,25

输出（索引方言，与软件产出的那份逐行一致）：

    A;8;;;A1;;20;;;;
    D;10;;;A1;;20;;;;
    W;

用法:
    python tools/csv2gwl.py in.csv out.gwl
    python tools/csv2gwl.py in.csv out.gwl --no-wash     # 不插洗针行
    python tools/csv2gwl.py in.csv out.gwl --check tests/fixtures/refs/vendor_SOP03_loaded.gwl
"""
from __future__ import annotations

import argparse
import csv
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 表头别名（都小写比较）
ALIASES = {
    'source_labware': ('sourcelabware', 'source labware', 'src_labware', 'src', 'source'),
    'source_well': ('sourcewell', 'source well', 'src_well', 'from_well', 'from'),
    'target_labware': ('targetlabware', 'target labware', 'dst_labware', 'dst', 'target'),
    'target_well': ('targetwell', 'target well', 'dst_well', 'to_well', 'to'),
    'volume': ('volume', 'vol', 'volume_ul', 'volume[ul]', 'volume (ul)'),
}


def pick(header):
    """把实际表头映射到规范字段名。"""
    idx = {}
    low = [h.strip().lower().lstrip('\ufeff') for h in header]
    for key, cands in ALIASES.items():
        for i, h in enumerate(low):
            if h in cands:
                idx[key] = i
                break
    return idx


def rows_of(path):
    with open(path, encoding='utf-8-sig', newline='') as fh:
        rd = list(csv.reader(fh))
    if not rd:
        raise SystemExit('CSV 是空的：%s' % path)
    idx = pick(rd[0])
    missing = [k for k in ALIASES if k not in idx]
    if missing:
        raise SystemExit('CSV 缺少列：%s（表头是 %s）' % (', '.join(missing), rd[0]))
    need = max(idx.values()) + 1
    out = []
    for r in rd[1:]:
        if not any(x.strip() for x in r):
            continue
        # 文件末尾常有单独一行的签名（几十位十六进制），不是数据行
        if len(r) < need or (len([x for x in r if x.strip()]) == 1
                             and len(r[0].strip()) > 40):
            continue
        out.append({k: r[i].strip() for k, i in idx.items()})
    return out


def fmt_vol(v):
    """20 / 20.0 / 20.00 都写成 20；12.5 保留小数。"""
    try:
        f = float(v)
    except Exception:
        return str(v)
    return str(int(f)) if abs(f - int(f)) < 1e-9 else ('%.3f' % f).rstrip('0').rstrip('.')


def lines_of(rows, wash=True):
    out = []
    for r in rows:
        lab_s, well_s = r['source_labware'], r['source_well']
        lab_t, well_t = r['target_labware'], r['target_well']
        vol = fmt_vol(r['volume'])
        out.append('A;%s;;;%s;;%s;;;;' % (lab_s, well_s, vol))
        out.append('D;%s;;;%s;;%s;;;;' % (lab_t, well_t, vol))
        # 解析器规则："Each A / D sequence has to be terminated by 'F' or 'W'"
        # 所以不洗针也要用 F; 收尾，否则整份工作单不合法
        out.append('W;' if wash else 'F;')
    return out


def action_lines(path):
    """读一个 gwl，取出动作行（去掉末尾没有分号的签名行）。"""
    out = []
    for l in open(path, encoding='utf-8-sig', errors='replace').read().splitlines():
        if ';' in l and l.strip():
            out.append(l.rstrip())
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('src')
    ap.add_argument('dst')
    ap.add_argument('--no-wash', action='store_true', help='不插 W; 洗针行')
    ap.add_argument('--check', default='', help='与一份参考 gwl 逐行比对（忽略签名行）')
    a = ap.parse_args()

    if not os.path.exists(a.src):
        print('没有 %s' % a.src)
        return 2
    rows = rows_of(a.src)
    lines = lines_of(rows, wash=not a.no_wash)
    with open(a.dst, 'w', encoding='utf-8', newline='') as fh:
        fh.write('\r\n'.join(lines) + '\r\n')
    print('CSV   : %s（%d 行数据）' % (os.path.basename(a.src), len(rows)))
    print('GWL   : %s（%d 行）' % (os.path.basename(a.dst), len(lines)))

    rc = 0
    if a.check:
        if not os.path.exists(a.check):
            print('参考文件不存在：%s' % a.check)
            return 2
        ref = action_lines(a.check)
        same = ref == lines
        print('比对  : %s（参考 %d 行 / 我们 %d 行）%s'
              % ('一致' if same else '不一致', len(ref), len(lines), '' if same else ''))
        if not same:
            rc = 1
            for i, (x, y) in enumerate(zip(ref, lines)):
                if x != y:
                    print('  第 %d 行不同：\n    参考 %r\n    我们 %r' % (i + 1, x, y))
                    break
            if len(ref) != len(lines):
                extra = ref[len(lines):] or lines[len(ref):]
                print('  行数差 %d，多出的首行 %r' % (abs(len(ref) - len(lines)), extra[0] if extra else ''))
    return rc


if __name__ == '__main__':
    sys.exit(main())
