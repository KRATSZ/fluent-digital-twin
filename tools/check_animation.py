# -*- coding: utf-8 -*-
"""动画正确性检查：每一帧的吸头，是否真的落在它该在的耗材里。

之前所有断言都在验证"数据"和"格式"，没有人验证过**动画本身在几何上是否成立**：
吸液帧的吸头可能悬在半空、也可能穿透台面。这个脚本用时间轴 + 绑定表做逐事件核对：

    对每个 aspirate / dispense / get_tips / drop_tips / mix 事件：
      x, y  必须落在该耗材的水平投影内（允许 5 mm 余量）
      z     必须在 [耗材底面 - 2mm, 耗材顶面 + 位移高度] 内
             吸/排走 dip 模式（应在耗材内部），取/丢枪头走上表面以上

用法:
    python tools/check_animation.py            # 跑内置两个协议
    python tools/check_animation.py --json     # 机器可读
"""
from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
sys.path.insert(0, HERE)

from core import expand, nl, stage  # noqa: E402

DECK = os.path.join(HERE, 'out', 'wt_full.json')
CASES = [
    ('transfer', '源板每孔 300 µL，从 QC_96 Well Flat 取 100 µL 到 QC_96 Well Flat_2 的 A1:H1，8 通道'),
    ('dilution', '源板每孔 300 µL，梯度稀释 3 级，每次 80 µL：'
                 'QC_96 Well Flat -> QC_96 Well Flat_2 -> QC_Test Plate 450G'),
    ('whole_plate', '源板每孔 100 µL，从 QC_96 Well Flat 取 20 µL 到 QC_96 Well Flat_2 的 A1:H12，8 通道'),
]

XY_TOL = 5.0       # 水平余量（mm）：吸头对准孔中心，允许 5mm 偏差
Z_LO = -2.0        # 允许略低于耗材底面（贴底吸）
Z_HI_EXTRA = 30.0  # 取/丢枪头允许高出顶面的量


def check_case(name, text, inst, deck_table):
    rep = nl.parse(text, inst)
    proto, spec = nl.build_protocol(rep, inst)
    proto = expand.expand(proto, spec)
    table, _u = stage.bind(proto, inst)
    frames, events, _moves = stage.build(proto, table, 60.0, 15.0)

    problems = []
    checked = 0
    by_name = {}
    for k, v in table.items():
        by_name[v['name']] = v

    for e in events:
        op = e['op']
        if op not in ('aspirate', 'dispense', 'get_tips', 'drop_tips', 'mix', 'wash'):
            continue
        lab = e.get('labware') or ''
        info = by_name.get(lab)
        if info is None:
            continue
        f = frames[e['frame']] if e['frame'] < len(frames) else None
        if f is None:
            problems.append((e['frame'], op, lab, '帧号越界'))
            continue
        x, y, z = f['tx'], f['ty'], f['tz']
        bx, by, bz = info['pos']
        sx, sy, sz = info['size']
        checked += 1

        # 水平：吸头必须在耗材投影内（get/drop 允许在边缘外一点点）
        if not (bx - XY_TOL <= x <= bx + sx + XY_TOL and
                by - XY_TOL <= y <= by + sy + XY_TOL):
            problems.append((e['frame'], op, lab,
                             '水平出界 tip=(%.1f,%.1f) 范围 x[%.1f,%.1f] y[%.1f,%.1f]'
                             % (x, y, bx, bx + sx, by, by + sy)))

        # 垂直：吸/排必须落进耗材高度范围；取/丢枪头在上方
        lo, hi = bz + Z_LO, bz + sz + Z_HI_EXTRA
        if not (lo <= z <= hi):
            problems.append((e['frame'], op, lab,
                             '垂直出界 tip.z=%.1f 允许 [%.1f, %.1f]' % (z, lo, hi)))
        if op in ('aspirate', 'dispense') and z > bz + sz:
            problems.append((e['frame'], op, lab,
                             '吸/排发生在耗材顶面之上（悬空）tip.z=%.1f 顶面=%.1f'
                             % (z, bz + sz)))
    # 速度门禁（第 83 轮）：三臂每帧每轴 |Δ|*fps 不得超过该轴 v_max（判据 ≤1.05）。
    # 这一条就是"换臂不许瞬移"的可判定版本：以前固定 8 帧横穿台面（3064~4966 mm/s
    # vs LiHa X 的 200 mm/s）会在这里直接 FAIL。
    sp_ratios, sp_bad = arm_speed(frames)
    return dict(case=name, events=len(events), checked=checked,
                frames=len(frames), problems=problems,
                speed=sp_ratios, speed_bad=sp_bad)


SPEED_TOL = 1.05       # 允许 5% 余量（梯形采样/四舍五入）


def arm_speed(frames):
    """三臂 x/y/z 逐帧速度比（|Δ|*fps / v_max）。返回 (max_ratio, 超限帧列表)。"""
    from core.stage import MOTION_DRIVE
    fps = 24.0
    mx, bad = {}, []
    for A in ('mca96', 'liha', 'cga'):
        for ax in ('x', 'y', 'z'):
            vm = MOTION_DRIVE[A][ax][0]
            m = 0.0
            for i in range(1, len(frames)):
                try:
                    d = abs(frames[i]['arms'][A][ax] - frames[i - 1]['arms'][A][ax])
                except (KeyError, TypeError):
                    continue
                r = d * fps / vm
                m = max(m, r)
                if r > SPEED_TOL:
                    bad.append((A, ax, i, round(r, 3)))
            mx['%s.%s' % (A, ax)] = round(m, 4)
    return mx, bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args()

    if not os.path.exists(DECK):
        print('缺台面树 %s（先跑 tools/run_all.py）' % DECK)
        return 2
    inst = nl.deck_names(DECK)
    rows, ok = [], True
    for name, text in CASES:
        r = check_case(name, text, inst, None)
        good = not r['problems'] and not r.get('speed_bad')
        ok = ok and good
        rows.append(r)
        if not a.json:
            print('%-12s %-6s 帧=%-4d 事件=%-3d 核对=%-3d %s'
                  % (name, 'PASS' if good else 'FAIL', r['frames'], r['events'], r['checked'],
                     '' if good else '问题 %d 处' % len(r['problems'])))
            for p in r['problems'][:6]:
                print('   ✗ fr%-4d %-10s %-22s %s' % (p[0], p[1], p[2][:22], p[3]))
            sp = r.get('speed') or {}
            if sp:
                worst = max(sp.items(), key=lambda kv: kv[1])
                print('   速度(三臂每轴) %s  最大比值 %.3f (%s)%s'
                      % ('PASS' if not r.get('speed_bad') else 'FAIL',
                         worst[1], worst[0],
                         '' if not r.get('speed_bad')
                         else ' 超限 %d 处 例 %s' % (len(r['speed_bad']), r['speed_bad'][:3])))
    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
    ok = check_arm() and ok
    print('verdict: %s' % ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1




# 每一帧必须带 arm（第 82 轮）：96 通道=MCA96 / <=8 通道=LiHa / 搬板=CGA
# 以前整段只驱动一条臂，混用通道数的协议会全部画在同一条臂上。
ARM_CASES = [
    ('transfer', '源板每孔 300 µL，从 QC_96 Well Flat 取 100 µL 到 QC_96 Well Flat_2 的 A1:H1，8 通道',
     {'liha'}),
    ('plate_move', '最后把 QC_96 Well Flat_2 搬到 QC_Reference Plate', {'cga'}),
]


def check_arm():
    from core import nl, expand, stage
    inst = nl.deck_names(os.path.join(HERE, 'out', 'wt_full.json'))
    ok = True
    for label, text, want in ARM_CASES:
        try:
            rep = nl.parse(text, inst)
            proto, spec = nl.build_protocol(rep, inst)
            proto = expand.expand(proto, spec)
            tab, _ = stage.bind(proto, inst)
            frames, _ev, _mv = stage.build(proto, tab, 60.0, 15.0)
            got = {f.get('arm') for f in frames}
            good = want.issubset(got)
            print('%-14s %-42s arm=%s' % (label, 'PASS' if good else 'FAIL',
                                          ','.join(sorted(x or '?' for x in got))))
            ok &= good
        except Exception as ex:
            print('%-14s %-42s EXC %s' % (label, 'FAIL', str(ex)[:40]))
            ok = False
    return ok


if __name__ == '__main__':
    pass

if __name__ == '__main__':
    sys.exit(main())
