# -*- coding: utf-8 -*-
"""文档里写的命令，真的能跑吗？

起因（第 115 轮）：`serve_web.py` 打印的默认 URL 指向一个**不存在**的文件，
而 README 的"快速上手"就是让用户开那条链接 —— 照做得到白屏，门禁却全绿。

文档是用户的第一入口，所以**文档里的命令必须有门禁照着跑一遍**。

做法：扫 `README.md` / `docs/HANDOFF.md`，抽出 `python tools\\xxx.py ...` 形式的命令，
逐条跑（`--help` 级别的重风险命令跳过），报告哪条跑不通。

用法:
    python tools/check_doc_commands.py            # 全量
    python tools/check_doc_commands.py --list     # 只列命令
"""
from __future__ import annotations

import argparse
import os
import re
import shlex
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable

DOCS = ['README.md', os.path.join('docs', 'HANDOFF.md')]
PAT = re.compile(r'python\s+(tools|servers)[\\/]([A-Za-z0-9_./\\-]+\.py)([^\r\n`#]*)')

# 这些是重活/有副作用，跑一次成本高或会改状态，只做存在性检查
SKIP_RUN = {'run_all.py', 'ci.py', 'clean_out.py', 'serve_web.py', 'acceptance.py'}

# 文档里**带参数**的例子，按原样跑一遍（验的是参数语法，不只是入口能开）
RUN_VERBATIM = {'one_shot.py', 'nl2gwl.py', 'nl2anim.py', 'csv2gwl.py',
                'gwl2anim.py', 'xscr2anim.py', 'nl_template.py'}
PLACEHOLDER = ('<', '>', '...', 'APP', 'TARGET', 'in.csv', 'out.gwl', 'file.xscr')


def collect():
    out = []
    for d in DOCS:
        p = os.path.join(HERE, d)
        if not os.path.exists(p):
            continue
        t = open(p, encoding='utf-8', errors='replace').read()
        for m in PAT.finditer(t):
            rel = '%s/%s' % (m.group(1), m.group(2))
            args = m.group(3).strip().rstrip('^').strip()
            out.append((rel, args))
    # 去重保序
    seen, uniq = set(), []
    for rel, args in out:
        if (rel, args) in seen:
            continue
        seen.add((rel, args))
        uniq.append((rel, args))
    return uniq


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--list', action='store_true')
    a = ap.parse_args()

    cmds = collect()
    if not cmds:
        print('文档里没找到 python tools\\... 形式的命令')
        return 2
    print('文档里的命令 %d 条' % len(cmds))
    if a.list:
        for rel, args in cmds:
            print('   %-34s %s' % (rel, args[:60]))
        return 0

    ok = True
    for rel, args in cmds:
        path = os.path.join(HERE, rel.replace('/', os.sep))
        base = os.path.basename(rel)
        if not os.path.exists(path):
            print('%-38s FAIL  文件不存在' % rel)
            ok = False
            continue
        if base in SKIP_RUN:
            print('%-38s SKIP  重活/有副作用（只查存在性）' % rel)
            continue
        argv = [PY, path, '--help']
        verbatim = (base in RUN_VERBATIM and args
                    and not any(ph in args for ph in PLACEHOLDER))
        if verbatim:
            # 文档里的原话（含中文引号参数）直接当 argv 传，验参数语法
            argv = [PY, path] + shlex.split(args, posix=False)
        r = subprocess.run(argv, cwd=HERE, capture_output=True, text=True,
                           encoding='utf-8', errors='replace', timeout=300)
        good = r.returncode == 0
        mode = '原样跑' if verbatim else '--help'
        print('%-38s %s  %s 退出码 %d' % (rel, 'PASS' if good else 'FAIL', mode, r.returncode))
        if not good:
            print('       %s' % (r.stderr or r.stdout or '').strip().splitlines()[-1:])
        ok = ok and good

    print('verdict: %s' % ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
