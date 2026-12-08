# -*- coding: utf-8 -*-
"""和软件 Worktable 面板做"色调一致性"量化对比。

做法：
  1. 用 **纯色哨兵背景**（默认绿）渲一张我们的图 → 用"非哨兵色"得到精确的物体掩码
  2. 软件面板用"与背景众数差 > 8"得到物体掩码
  3. 两边都取亮度直方图（16 档，归一化），算 **总变差距离 TV = 0.5 * Σ|h1-h2|**（0 = 完全相同）
  4. 同时打印 mean / median / std，std 反映"明暗层次"，是当前最大的差距

**注意：这个指标区分力不够，不进回归门禁**（第 107 轮实测）：

    group 调色板   TV = 0.794 ~ 0.855
    全灰 mono      TV = 0.864
    material 材质色 TV = 0.885

"最好的"和"全灰"只差 0.07 —— 用 16 档亮度直方图比不出真实差异（面板视图与我们的
取景、缩放都不同）。它只能当**参考值**看趋势，不能当门禁。要看真实差异请直接看图。

用法:
  python tools/color_parity.py [scene.json] [--az 270] [--el 6] [--max-tv 0.9]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PANEL = os.path.join(HERE, 'out', '_ref_wt_panel.png')
SENTINEL = (0, 255, 0)


def panel_stats():
    # 只取 Worktable 3D 视图那一块（面板标题 "Worktable" 在 y≈400，视图从 ~410 开始）
    a = np.asarray(Image.open(PANEL).convert('RGB')).astype(float)[410:, :]
    lum = a.mean(axis=2)
    vals, counts = np.unique(np.round(lum).astype(int), return_counts=True)
    bg = vals[np.argmax(counts)]
    # 以前写成 lum > bg + 8：面板底色是白(255)，于是掩码恒为空、TV 恒为 0.5（无意义值）。
    # 正确判据是"与底色差异超过 8"，不分亮暗。
    m = np.abs(lum - bg) > 8
    return lum[m], bg


def ours_stats(png):
    a = np.asarray(Image.open(png).convert('RGB')).astype(float)
    sent = np.array(SENTINEL, dtype=float)
    d = np.abs(a - sent).sum(axis=2)
    m = d > 30                       # 不是哨兵色 = 物体
    lum = a.mean(axis=2)
    return lum[m]


def report(lum_obj, tag):
    h, _ = np.histogram(lum_obj, bins=16, range=(0, 256))
    hn = h / max(h.sum(), 1)
    return dict(n=int(lum_obj.size), mean=float(lum_obj.mean()), med=float(np.median(lum_obj)),
                std=float(lum_obj.std()), hist=hn), hn


def render(scene, az, el, out):
    cmd = [sys.executable, os.path.join(HERE, 'tools', 'render.py'), scene, out,
           '--w', '1400', '--h', '420', '--ss', '1', '--az', str(az), '--el', str(el),
           '--bg', '%d,%d,%d' % SENTINEL]
    r = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True, encoding='utf-8',
                       errors='replace')
    if r.returncode != 0:
        print((r.stderr or '')[-500:])
        raise SystemExit('render failed')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('scene', nargs='?', default=os.path.join(HERE, 'out', 'scene_gv.json'))
    ap.add_argument('--az', type=float, default=270.0)
    ap.add_argument('--el', type=float, default=6.0)
    ap.add_argument('--max-tv', type=float, default=None,
                    help='给了就把 TV 当门禁：超过它返回非 0（0=完全相同，1=完全不同）')
    a = ap.parse_args()

    tmp = os.path.join(HERE, 'out', '_color_ours.png')
    render(a.scene, a.az, a.el, tmp)

    p_lum, p_bg = panel_stats()
    o_lum = ours_stats(tmp)
    ps, ph = report(p_lum, 'panel')
    os_, oh = report(o_lum, 'ours')
    tv = 0.5 * float(np.abs(ph - oh).sum())

    print('%-8s %-6s %-9s %-9s %-8s' % ('', 'n', 'mean', 'median', 'std'))
    print('%-8s %-6d %-9.1f %-9.1f %-8.1f' % ('panel', ps['n'], ps['mean'], ps['med'], ps['std']))
    print('%-8s %-6d %-9.1f %-9.1f %-8.1f' % ('ours', os_['n'], os_['mean'], os_['med'], os_['std']))
    print('直方图总变差距离 TV = %.3f   （0 = 完全相同，1 = 完全不同）' % tv)
    if a.max_tv is not None:
        ok = tv <= a.max_tv
        print('门禁 : TV <= %.2f  %s' % (a.max_tv, 'PASS' if ok else 'FAIL'))
        if not ok:
            return 1
    print('panel hist:', ' '.join('%.2f' % x for x in ph))
    print('ours  hist:', ' '.join('%.2f' % x for x in oh))
    return 0


if __name__ == '__main__':
    sys.exit(main())
