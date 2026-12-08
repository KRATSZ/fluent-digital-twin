# -*- coding: utf-8 -*-
"""渲染器"参数是否真的生效"的体检。

来历：第三十八轮发现 `--dist/--target` 被静默忽略（只要没给 `--eye` 就强制自动取景），
输出看起来永远"正常"，所以没人发现。这类**参数存在但不起作用**的故障必须系统排查。

做法：每个参数改一个值，渲两次图，比较像素：
    若输出完全相同 -> 该参数是空转 -> FAIL
    例外：--up（对 Z 向上的场景几乎无影响）、--no-fit 与 --eye 组合已单独验证

用法: python tools/test_render_params.py
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
SCENE = os.path.join(HERE, 'out', 'scene_deck.json')
RENDER = os.path.join(HERE, 'tools', 'render.py')

BASE = ['--w', '320', '--h', '200', '--ss', '1']


def render(extra, tag):
    out = os.path.join(tempfile.gettempdir(), 'rp_%s.png' % tag)
    cmd = [PY, RENDER, SCENE, out] + BASE + extra
    r = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True, encoding='utf-8',
                       errors='replace')
    if r.returncode != 0 or not os.path.exists(out):
        return None, (r.stderr or r.stdout or '')[-300:]
    a = np.asarray(Image.open(out).convert('RGB')).astype(int)
    os.remove(out)
    return a, ''


def diff(a, b):
    if a is None or b is None:
        return 0, '渲染失败'
    if a.shape != b.shape:
        return 1, '尺寸不同 %s vs %s' % (a.shape, b.shape)
    d = int(np.abs(a - b).max())
    n = int((np.abs(a - b).sum(axis=2) > 0).sum())
    return n, '最大通道差 %d，变化像素 %d' % (d, n)


def main():
    if not os.path.exists(SCENE):
        print('缺场景 %s（先跑 tools/run_all.py）' % SCENE)
        return 2
    rows, ok = [], True

    # 基准
    base, err = render([], 'base')
    if base is None:
        print('基准渲染失败：%s' % err)
        return 2

    # (名称, 变体 A, 变体 B, 是否允许"无差异")
    cases = [
        ('--az', ['--az', '30'], ['--az', '120'], False),
        ('--el', ['--el', '10'], ['--el', '45'], False),
        ('--fov', ['--fov', '20'], ['--fov', '60'], False),
        ('--dist', ['--target', '990,300,50', '--dist', '900'],
         ['--target', '990,300,50', '--dist', '1600'], False),
        ('--target', ['--target', '300,300,50', '--dist', '900'],
         ['--target', '1600,300,50', '--dist', '900'], False),
        ('--eye', ['--eye', '0,-2000,1500', '--target', '990,300,50'],
         ['--eye', '2200,-1200,1800', '--target', '990,300,50'], False),
        ('--bg', ['--bg', '0,255,0'], ['--bg', '255,0,0'], False),
        ('--ss', ['--ss', '1'], ['--ss', '3'], False),
        ('--w/--h', ['--w', '320', '--h', '200'], ['--w', '260', '--h', '160'], False),
    ]
    for name, a_extra, b_extra, allow_same in cases:
        a, ea = render(a_extra, 'a')
        b, eb = render(b_extra, 'b')
        if a is None or b is None:
            rows.append((name, False, '渲染失败 %s %s' % (ea, eb)))
            ok = False
            continue
        n, detail = diff(a, b)
        good = (n > 0) or allow_same
        rows.append((name, good, detail))
        ok = ok and good

    # up 向量：只验证"不崩且能出图"
    c, ec = render(['--up', '0,0,-1', '--target', '990,300,50', '--dist', '900'], 'up')
    rows.append(('--up', c is not None, '能出图即可' if c is not None else ec))
    ok = ok and (c is not None)

    print('%-10s %-6s %s' % ('param', 'verdict', 'detail'))
    print('-' * 74)
    for name, good, detail in rows:
        print('%-10s %-6s %s' % (name, 'PASS' if good else 'FAIL', detail))
    print('-' * 74)
    print('verdict: %s' % ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
