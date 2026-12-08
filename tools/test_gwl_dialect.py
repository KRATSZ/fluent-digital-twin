# -*- coding: utf-8 -*-
"""索引方言输出回归：把我们的 gwl 转成厂商形状后，**字段"非空模式"必须与厂商文件一致**。

判据（不是"看着像"）：
  1. 每个 A/D 行 11 字段、f1 是数字、f4 是孔名、f3/f7/f9 为空
  2. W 行就是 `W;`
  3. 转回去能被解析：aspirate/dispense 数量与源文件一致
  4. 与厂商文件 `tests/fixtures/vendor_SOP03.gwl` 比，每种记录的"哪些字段非空"集合相同

用法: python tools/test_gwl_dialect.py
"""
from __future__ import annotations

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
sys.path.insert(0, HERE)

from core import worklist  # noqa: E402

VENDOR = os.path.join(HERE, 'tests', 'fixtures', 'vendor_SOP03.gwl')
def _pick_src():
    """任取一个我们生成的 gwl 当输入（clean rebuild 后不一定有 nl_demo.gwl）"""
    for name in ('nl_demo.gwl', 'nl_anim.gwl'):
        p = os.path.join(HERE, 'out', name)
        if os.path.exists(p):
            return p
    import glob as _g
    cand = sorted(_g.glob(os.path.join(HERE, 'out', '*.gwl')))
    return cand[0] if cand else os.path.join(HERE, 'out', 'nl_demo.gwl')


SRC = _pick_src()
DST = os.path.join(HERE, 'out', '_dialect_test.gwl')
RACK_MAP = 'QC_96 Well Flat=8,QC_96 Well Flat_2=10'


def nonempty_pattern(path):
    """{kind: set(非空字段下标)} + 每种记录的字段数"""
    pat, nf = {}, {}
    for line in open(path, encoding='utf-8', errors='replace'):
        line = line.rstrip('\r\n')
        if not line.strip():
            continue
        parts = line.split(';')
        k = parts[0]
        if k not in ('A', 'D', 'W', 'W1', 'C'):
            continue          # 厂商文件尾行是 384 位签名，不计入模式
        nf.setdefault(k, set()).add(len(parts))
        pat.setdefault(k, set())
        if k in ('A', 'D'):
            pat[k] |= {i for i, v in enumerate(parts) if v.strip()}
    return pat, nf


def main():
    ok = True
    if not os.path.exists(SRC):
        print('缺少 %s（先跑 tools/nl2gwl.py）' % SRC)
        return 2
    r = subprocess.run([sys.executable, os.path.join(HERE, 'tools', 'gwl_dialect.py'),
                        SRC, '--rack-map', RACK_MAP, '-o', DST],
                       cwd=HERE, capture_output=True, text=True, encoding='utf-8', errors='replace')
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        return 2

    lines = [l.rstrip('\r\n') for l in open(DST, encoding='utf-8') if l.strip()]
    print('converted : %d 行 -> %s' % (len(lines), os.path.relpath(DST, HERE)))
    print('  sample  : %s' % lines[0])

    # 1) 形状
    for l in lines:
        p = l.split(';')
        if p[0] in ('A', 'D'):
            if len(p) != 11:
                print('  !! 字段数 %d != 11: %s' % (len(p), l)); ok = False
            if not p[1].isdigit():
                print('  !! f1 不是索引: %s' % l); ok = False
            if not (p[4][:1].isalpha() and p[4][1:].isdigit()):
                print('  !! f4 不是孔名: %s' % l); ok = False
            for i in (3, 7, 9):
                if p[i].strip():
                    print('  !! f%d 应该为空: %s' % (i, l)); ok = False
        elif p[0] == 'W':
            if l.strip() != 'W;':
                print('  !! W 行形状不对: %r' % l); ok = False

    # 2) 与厂商文件比非空模式
    ours, onf = nonempty_pattern(DST)
    vend, vnf = nonempty_pattern(VENDOR)
    print('  ours   pattern: %s' % {k: sorted(v) for k, v in ours.items()})
    print('  vendor pattern: %s' % {k: sorted(v) for k, v in vend.items()})
    for k in ('A', 'D'):
        if ours.get(k) != vend.get(k):
            print('  !! %s 记录的非空字段集合与厂商不同: ours=%s vendor=%s'
                  % (k, sorted(ours.get(k) or []), sorted(vend.get(k) or [])))
            ok = False

    # 3) 回读
    recs, meta = worklist.parse_file(DST)
    p = worklist.to_protocol(DST)
    n_asp = sum(1 for s in p.steps if s.op == 'aspirate')
    n_dis = sum(1 for s in p.steps if s.op == 'dispense')
    src_recs, _ = worklist.parse_file(SRC)
    want_asp = sum(1 for r_ in src_recs if r_.kind == 'A')
    want_dis = sum(1 for r_ in src_recs if r_.kind == 'D')
    print('  round-trip: %d 条记录，aspirate %d/%d，dispense %d/%d'
          % (len(recs), n_asp, want_asp, n_dis, want_dis))
    if (n_asp, n_dis) != (want_asp, want_dis):
        print('  !! 转换后动作数量不一致'); ok = False

    print('verdict   : %s' % ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
