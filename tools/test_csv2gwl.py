# -*- coding: utf-8 -*-
"""`csv2gwl.py` 的回归：用审计归档里软件自己的 CSV→GWL 那一对做**逐行比对**。

这是本项目唯一能"复现软件产物"的地方：输入 CSV 是软件当初吃的那份，
参考 GWL 是软件自己吐出来、并被 `LoadWorklist` 成功加载过的那份。

    CSV   tests/fixtures/refs/vendor_SOP03_source.csv
    参考  tests/fixtures/refs/vendor_SOP03_loaded.gwl

判据：我们的 24 行动作行与参考文件**逐行完全相同**（参考文件第 25 行是签名，我们不产出）。
"""
from __future__ import annotations

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable

CSV = os.path.join(HERE, 'tests', 'fixtures', 'refs', 'vendor_SOP03_source.csv')
REF = os.path.join(HERE, 'tests', 'fixtures', 'refs', 'vendor_SOP03_loaded.gwl')
OUT = os.path.join(HERE, 'out', '_csv2gwl_test.gwl')


def main():
    if not (os.path.exists(CSV) and os.path.exists(REF)):
        print('缺夹具，跳过')
        return 0
    ok = True

    # 1) 正常转换并与软件产物比对
    r = subprocess.run([PY, os.path.join(HERE, 'tools', 'csv2gwl.py'), CSV, OUT,
                        '--check', REF], cwd=HERE, capture_output=True, text=True,
                       encoding='utf-8', errors='replace')
    same = '比对  : 一致' in (r.stdout or '')
    print('%-30s %s  %s' % ('与软件产物逐行一致', 'PASS' if same else 'FAIL',
                            '' if same else (r.stdout or r.stderr or '').strip()[-90:]))
    ok &= same

    # 2) 动作行数 = 8 组 × 3 行（吸/排/洗）
    ours = [l for l in open(OUT, encoding='utf-8').read().splitlines() if l.strip()]
    good = len(ours) == 24
    print('%-30s %s  实际 %d 行' % ('产出 24 动作行', 'PASS' if good else 'FAIL', len(ours)))
    ok &= good

    # 3) 首行形状：A;<labware>;;;<well>;;<vol>;;;;
    parts = ours[0].split(';') if ours else []
    good = len(parts) == 11 and parts[0] == 'A' and parts[1] == '8' and parts[4] == 'A1'
    print('%-30s %s  %r' % ('首行 11 段且为 A;8;;;A1', 'PASS' if good else 'FAIL', ours[0] if ours else ''))
    ok &= good

    # 4) --no-wash 时不产出 W 行
    OUT2 = os.path.join(HERE, 'out', '_csv2gwl_nowash.gwl')
    subprocess.run([PY, os.path.join(HERE, 'tools', 'csv2gwl.py'), CSV, OUT2, '--no-wash'],
                   cwd=HERE, capture_output=True, text=True, encoding='utf-8', errors='replace')
    nowash = [l for l in open(OUT2, encoding='utf-8').read().splitlines() if l.strip()]
    # --no-wash 仍必须满足"每段 A/D 以 F 或 W 终止" -> 出 A/D/F 三种，24 行
    good = (len(nowash) == 24 and all(l[:2] in ('A;', 'D;', 'F;') for l in nowash)
            and nowash[2].startswith('F;'))
    print('%-30s %s  实际 %d 行（A/D/F）' % ('--no-wash 用 F 终止', 'PASS' if good else 'FAIL', len(nowash)))
    ok &= good

    print('verdict: %s' % ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
