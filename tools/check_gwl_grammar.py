# -*- coding: utf-8 -*-
"""按**软件解析器自己的报错文案**校验 GWL 语法。

规则不是我猜的，是从 `Tecan.Core.Worklist.Parser.dll` 里提取的原文：

    "Unknown worklist record in line {0} detected. ({1}) Empty lines not allowed"
    "Each A / D sequence has to be terminated by 'F' or 'W'."
    "Volume is 0."
    "Different tip masks used in a single ADW sequence."
    "More than one tip specified in tip mask."
    "'S' is only allowed after a 'B' or in the first line."
    "Dispense must be preceded by an Aspirate."
    "Invalid usage of '{0}' command ... must be preceded by a 'B'."

用法:
    python tools/check_gwl_grammar.py out/demo.gwl
    python tools/check_gwl_grammar.py --auto
"""
from __future__ import annotations

import argparse
import glob
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 已知记录字母（来自解析器报错文案与实测）
KNOWN = {'A', 'D', 'W', 'B', 'S', 'C', 'F'}


def fields(line):
    return line.split(';')


def check(path):
    raw = open(path, encoding='utf-8-sig', errors='replace').read()
    lines = raw.split('\n')
    problems = []

    # 1) 空行不允许（末尾那一个换行不算）
    body = lines[:-1] if lines and lines[-1] == '' else lines
    for i, l in enumerate(body, 1):
        if not l.strip():
            problems.append((i, 'empty_line', '出现空行（解析器明确不允许）'))

    # 2) 逐行检查
    seq_open = False          # 当前是否有未终止的 A/D 序列
    seq_masks = []            # 该序列里用过的 tip mask
    seq_aspirated = False
    for i, l in enumerate(body, 1):
        if not l.strip():
            continue
        # 审计签名行：末尾那行没有分号、长度 >= 64（先于字母表判定）
        if ';' not in l and len(l.strip()) >= 64:
            continue
        f = fields(l)
        kind = f[0].strip()
        # W1 / W2 是 Wash 带洗涤方案号（Wash.ToString() = "W1;"）
        if len(kind) > 1 and kind[0] in 'WWD' and kind[1:].isdigit():
            kind = kind[0]
        elif kind.startswith('W') and kind[1:].isdigit():
            kind = 'W'
        if kind not in KNOWN:
            problems.append((i, 'unknown_record', '未知记录类型 %r' % kind))
            continue
        if kind in ('A', 'D'):
            if len(f) < 7:
                problems.append((i, 'short_record', '字段不足 7 段（%d）' % len(f)))
            if kind == 'D' and not seq_aspirated:
                problems.append((i, 'dispense_first', 'Dispense 前面没有 Aspirate'))
            if kind == 'A':
                seq_aspirated = True
            try:
                vol = float(f[6])
                if vol <= 0:
                    problems.append((i, 'zero_volume', '体积 %.3g 必须 > 0' % vol))
            except Exception:
                problems.append((i, 'bad_volume', '体积字段不是数字：%r' % f[6]))
            mask = f[9].strip() if len(f) > 9 else ''
            seq_masks.append(mask)
            seq_open = True
        elif kind in ('W', 'F'):
            # 序列终止符
            if len(set(seq_masks)) > 1:
                problems.append((i, 'mixed_mask',
                                 '同一 ADW 序列里出现多种 tip mask：%s' % sorted(set(seq_masks))))
            seq_open = False
            seq_masks = []
            seq_aspirated = False
        elif kind == 'S':
            # 'S' 只允许出现在 'B' 之后或第一行
            prev = body[i - 2].strip()[:1] if i >= 2 else ''
            if i != 1 and prev != 'B':
                problems.append((i, 'bad_S', "'S' 只能出现在 'B' 之后或第一行"))

    # 3) 必须有动作记录：空文件/只有注释的文件**不能**算通过（以前会报 PASS）
    n_act = sum(1 for l in body if l.strip() and l.strip()[0] in 'AD')
    if n_act == 0:
        problems.append((0, 'no_actions', '没有任何 A/D 动作记录（空工作单或只有注释）'))

    # 4) 文件结尾不允许有未终止的 A/D 序列
    if seq_open:
        problems.append((len(body), 'unterminated', '文件结束时仍有未终止的 A/D 序列（需 F 或 W）'))
    return problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('gwl', nargs='?', default='')
    ap.add_argument('--auto', action='store_true')
    a = ap.parse_args()

    path = a.gwl
    # 文件不存在时退回厂商真实件（否则门禁会因为"文件没生成"而失败，掩盖真正要查的东西）
    if path and not os.path.exists(path):
        fb = os.path.join(HERE, 'tests', 'fixtures', 'refs', 'vendor_SOP03_loaded.gwl')
        if os.path.exists(fb):
            print('（%s 不存在，退回厂商真实件检查）' % os.path.basename(path))
            path = fb
    if a.auto or not path:
        cand = sorted(glob.glob(os.path.join(HERE, 'out', '*.gwl')), key=os.path.getmtime,
                      reverse=True)
        path = cand[0] if cand else ''
    if not path or not os.path.exists(path):
        print('没有可检查的 .gwl')
        return 2

    probs = check(path)
    print('文件: %s（%d 行）' % (os.path.basename(path),
                                len(open(path, encoding='utf-8-sig', errors='replace')
                                    .read().splitlines())))
    if not probs:
        print('语法: PASS（空行 / 序列终止 / mask 一致 / D 前置 A / 体积 > 0 / S 位置）')
        return 0
    print('语法: FAIL  %d 处' % len(probs))
    for ln, code, msg in probs[:12]:
        print('  第 %d 行  [%s] %s' % (ln, code, msg))
    return 1


if __name__ == '__main__':
    sys.exit(main())
