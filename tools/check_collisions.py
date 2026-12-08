# -*- coding: utf-8 -*-
"""碰撞检查：吸头在两点之间移动时，会不会从别的耗材里穿过去。

真机会先抬到安全高度再平移（safe-Z），不会贴着台面横飞。这个脚本按帧间线段采样，
与台面上每个耗材的 AABB 做相交测试：

    对每一对相邻帧 (p0, p1)：
        在 p0→p1 上取若干采样点
        对每个耗材 AABB（排除本次移动的起点/终点耗材）：
            若采样点落在 [x, x+dx] × [y, y+dy] × [底面, 顶面] 内，且 z 低于该耗材顶面
            -> 记一条穿越

用法:
    python tools/check_collisions.py                 # 内置协议
    python tools/check_collisions.py --text "…"      # 指定一句话
    python tools/check_collisions.py --top 10        # 只列前 10 条
"""
from __future__ import annotations

import argparse
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
sys.path.insert(0, HERE)

from core import expand, nl, stage  # noqa: E402

DECK = os.path.join(HERE, 'out', 'wt_full.json')
DEFAULT_TEXT = ('源板每孔 300 µL，从 QC_96 Well Flat 取 100 µL 到 '
                'QC_96 Well Flat_2 的 A1:H1，8 通道')
MARGIN = 1.0        # AABB 外扩（mm）
SAMPLES = 8         # 每段采样点数


def boxes(table):
    out = []
    for k, v in table.items():
        x, y, z = v['pos']
        sx, sy, sz = v['size']
        if sx <= 0 or sy <= 0 or sz <= 0:
            continue
        out.append((v['name'], x - MARGIN, x + sx + MARGIN,
                    y - MARGIN, y + sy + MARGIN, z, z + sz))
    return out


def analyse(text, inst, clearance=60.0, dip=15.0):
    rep = nl.parse(text, inst)
    proto, spec = nl.build_protocol(rep, inst)
    proto = expand.expand(proto, spec)
    table, _u = stage.bind(proto, inst)
    frames, events, _m = stage.build(proto, table, clearance, dip)
    bx = boxes(table)

    # 每个事件帧对应的耗材：该帧"有权"处在它的 AABB 内
    ev_frame = {e['frame']: (e.get('labware') or '') for e in events}
    # 事件之后若干帧仍可能在"爬出"该耗材（离开孔位上升），这不算穿越
    ev_sorted = sorted(ev_frame.items())
    hits = []
    for i in range(1, len(frames)):
        p0, p1 = frames[i - 1], frames[i]
        for s in range(SAMPLES + 1):
            u = s / float(SAMPLES)
            x = p0['tx'] + (p1['tx'] - p0['tx']) * u
            y = p0['ty'] + (p1['ty'] - p0['ty']) * u
            z = p0['tz'] + (p1['tz'] - p0['tz']) * u
            for (name, x0, x1, y0, y1, z0, z1) in bx:
                if not (x0 <= x <= x1 and y0 <= y <= y1 and z0 <= z <= z1):
                    continue
                # 允许：该帧属于在"当前耗材"或"上一个耗材"上的作业
                # （离开源孔时还在源板里、进入目标孔时在目标板里，都合理）
                own_now = p1.get('own') or p0.get('own') or ev_frame.get(i) or ''
                own_prev = p0.get('own') or ''
                if own_now and own_now == name:
                    continue
                if own_prev and own_prev == name:
                    continue
                recent = [lab for (fe, lab) in ev_sorted if 0 <= i - fe <= 8]
                if name in recent:
                    continue
                hits.append((i, round(x, 1), round(y, 1), round(z, 1), name))
    return frames, events, hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--text', default=DEFAULT_TEXT)
    ap.add_argument('--top', type=int, default=12)
    a = ap.parse_args()

    if not os.path.exists(DECK):
        print('缺台面树 %s（先跑 tools/run_all.py）' % DECK)
        return 2
    inst = nl.deck_names(DECK)
    frames, events, hits = analyse(a.text, inst)
    print('协议 : %s' % a.text[:60])
    print('帧数 : %d   事件 : %d' % (len(frames), len(events)))
    uniq = {}
    for (i, x, y, z, name) in hits:
        uniq.setdefault(name, []).append(i)
    print('穿越 : %d 处，涉及 %d 个耗材' % (len(hits), len(uniq)))
    for name, fs in sorted(uniq.items(), key=lambda kv: -len(kv[1]))[:a.top]:
        print('   %-6d 帧 %-28s 帧号示例 %s' % (len(fs), name[:28], fs[:6]))
    return 0 if not hits else 1


if __name__ == '__main__':
    sys.exit(main())
