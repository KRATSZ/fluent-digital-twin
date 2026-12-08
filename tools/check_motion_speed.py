# -*- coding: utf-8 -*-
"""三臂速度门禁：每帧每个轴 |Δ| × fps 是否超过该轴真机的 v_max。

判据来自 `core/stage.py: MOTION_DRIVE`（system.config 的驱动 MaxSpeed），
容差 5%（梯形采样 + 两位小数四舍五入）。

为什么要有这一条：第 83 轮之前，换臂避让用**固定 8 帧**横穿台面
（实测 `out/timeline_nl.json` 开头 8 帧走 1078 mm = 3064~4966 mm/s，而 LiHa X 的
v_max 只有 200 mm/s），HUD 却已经显示真机速度 —— 数据与画面互相打脸，但没有任何
门禁照着跑。现在这条能跑、能判定。

用法:
    python tools/check_motion_speed.py                      # 检查三个产物
    python tools/check_motion_speed.py out/timeline_mca96.json
    python tools/check_motion_speed.py --json
    python tools/check_motion_speed.py out/_scratch/before/timeline_nl.json   # 拿改前对照
"""
from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
sys.path.insert(0, HERE)

from core.stage import MOTION_DRIVE  # noqa: E402

AXES = ('x', 'y', 'z')
ARMS = ('mca96', 'liha', 'cga')
TOL = 1.05                      # 允许 5% 余量
DEFAULT = ['out/timeline_nl.json', 'out/timeline_demo_full.json', 'out/timeline_mca96.json']


def ratios(path):
    """-> (每 (臂,轴) -> (max mm/s, 比值, 首帧, 超限帧数), 帧数, 超限总数)"""
    tl = json.load(open(path, encoding='utf-8'))
    fps = float(tl.get('fps') or 24)
    fr = tl.get('frames') or []
    out, nbad = {}, 0
    for A in ARMS:
        for ax in AXES:
            vm = MOTION_DRIVE[A][ax][0]
            mx, at, nax = 0.0, -1, 0
            for i in range(1, len(fr)):
                try:
                    d = abs(fr[i]['arms'][A][ax] - fr[i - 1]['arms'][A][ax])
                except (KeyError, TypeError):
                    continue
                r = d * fps / vm
                if r > TOL:
                    nax += 1
                    if at < 0:
                        at = i
                if r > mx:
                    mx = r
            out['%s.%s' % (A, ax)] = (mx * vm, mx, at, nax)
            nbad += nax
    return out, len(fr), nbad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('timelines', nargs='*', default=None,
                    help='时间轴 json（默认检查 %s）' % ' '.join(DEFAULT))
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--top', type=int, default=0, help='只列比值最高的 N 行')
    a = ap.parse_args()

    paths = a.timelines or [os.path.join(HERE, p) for p in DEFAULT]
    paths = [p for p in paths if os.path.exists(p)]
    if not paths:
        print('找不到时间轴（先跑 tools/run_all.py 或 tools/nl2anim.py）')
        return 2

    rows, ok = [], True
    for p in paths:
        r, n, nbad = ratios(p)
        for A in ARMS:
            for ax in AXES:
                v, ratio, at, nax = r['%s.%s' % (A, ax)]
                rows.append(dict(file=os.path.basename(p), arm=A, axis=ax,
                                 v_max=MOTION_DRIVE[A][ax][0], max_mm_s=round(v, 2),
                                 ratio=round(ratio, 4), n_over=nax, first_frame=at))
                if ratio > TOL:
                    ok = False
        rows.append(dict(file=os.path.basename(p), frames=n, n_over=nbad))

    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
    else:
        body = [r for r in rows if 'arm' in r]
        if a.top:
            body = sorted(body, key=lambda r: -r['ratio'])[:a.top]
        print('%-26s %-6s %-3s %8s %11s %8s %8s' %
              ('产物', '臂', '轴', 'v_max', 'max mm/s', '比值', '超限帧'))
        print('-' * 78)
        for r in body:
            print('%-26s %-6s %-3s %8.1f %11.2f %8.3f %8d%s'
                  % (r['file'], r['arm'], r['axis'], r['v_max'], r['max_mm_s'],
                     r['ratio'], r['n_over'], '' if r['ratio'] <= TOL else '  <== 超限'))
        for r in rows:
            if 'frames' in r:
                print('%-26s frames=%d 超限(帧-轴)=%d' % ('', r['frames'], r['n_over']))
    print('verdict: %s' % ('PASS（三臂每轴都 <= v_max x %.2f）' % TOL if ok
                           else 'FAIL（有轴超过 v_max x %.2f）' % TOL))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
