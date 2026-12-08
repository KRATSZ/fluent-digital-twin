# -*- coding: utf-8 -*-
"""把一次协议的关键帧渲成一张连续图（contact sheet）。

比单张截图有用：能一眼看出"取枪头有没有下探、平移有没有抬起、吸头落点对不对"。

    python tools/make_strip.py                                  # 默认转移协议
    python tools/make_strip.py --tag s1 --frames 0,26,40,57,84,111
    python tools/make_strip.py --auto 8                          # 自动挑 8 个关键帧

关键帧自动挑选规则：每个事件（取/吸/排/丢）取事件帧，再补一张"事件之间"的移动帧。
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
sys.path.insert(0, HERE)

from core import expand, nl, stage  # noqa: E402

DECK = os.path.join(HERE, 'out', 'wt_full.json')
DEFAULT_TEXT = ('源板每孔 300 µL，从 QC_96 Well Flat 取 100 µL 到 '
                'QC_96 Well Flat_2 的 A1:H1，8 通道')


def pick_frames(events, n_frames, want=8):
    """事件帧 + 事件之间的中点，凑够 want 张。"""
    picks = []
    for e in events:
        f = e['frame']
        if 0 <= f < n_frames:
            picks.append(f)
    # 补充移动中的帧（相邻事件中点）
    mids = []
    for a, b in zip(picks, picks[1:]):
        mids.append((a + b) // 2)
    out = []
    for pair in zip(picks + [None] * len(mids), mids + [None] * len(picks)):
        for x in pair:
            if x is not None:
                out.append(x)
    out = sorted(set(x for x in out if 0 <= x < n_frames))
    if len(out) > want:
        step = (len(out) - 1) / float(want - 1)
        out = [out[int(round(i * step))] for i in range(want)]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--text', default=DEFAULT_TEXT)
    ap.add_argument('--tag', default='strip')
    ap.add_argument('--frames', default='', help='逗号分隔的帧号；不给就自动挑')
    ap.add_argument('--auto', type=int, default=8)
    ap.add_argument('--w', type=int, default=760)
    ap.add_argument('--h', type=int, default=430)
    ap.add_argument('--az', type=float, default=318.0)
    ap.add_argument('--el', type=float, default=22.0)
    ap.add_argument('--dist', type=float, default=260.0, help='每帧对准吸头时的相机距离')
    ap.add_argument('--wide', action='store_true', help='改用"涉及耗材 ROI"的远景')
    a = ap.parse_args()

    if not os.path.exists(DECK):
        print('缺台面树 %s（先跑 tools/run_all.py）' % DECK)
        return 2
    inst = nl.deck_names(DECK)
    rep = nl.parse(a.text, inst)
    proto, spec = nl.build_protocol(rep, inst)
    proto = expand.expand(proto, spec)
    table, _u = stage.bind(proto, inst)
    frames, events, _m = stage.build(proto, table, 60.0, 15.0)

    if a.frames:
        picks = [int(x) for x in a.frames.split(',') if x.strip()]
    else:
        picks = pick_frames(events, len(frames), a.auto)

    # 把选中的帧写成一条"只含这些帧"的时间轴，浏览器/渲染器都能吃
    from core import pipeline
    tl, scene_path = pipeline.run(proto, os.path.join(HERE, 'out'), tree=DECK, tag=a.tag)
    if tl is None:
        print('动画失败：%s' % scene_path)
        return 2

    # 取景：按"这次协议涉及到的耗材"算 ROI，否则整机太远看不清姿态
    names = {e.get('labware') for e in events if e.get('labware')}
    lo = [1e30, 1e30, 1e30]
    hi = [-1e30, -1e30, -1e30]
    for k, v in table.items():
        if v['name'] not in names:
            continue
        for d in range(3):
            lo[d] = min(lo[d], v['pos'][d])
            hi[d] = max(hi[d], v['pos'][d] + v['size'][d])
    if lo[0] > 1e29:
        lo, hi = [0, 0, 0], [1979, 606, 200]
    roi_target = [(lo[d] + hi[d]) / 2 for d in range(3)]
    diag = max(((hi[0] - lo[0]) ** 2 + (hi[1] - lo[1]) ** 2 + (hi[2] - lo[2]) ** 2) ** 0.5, 150.0)
    roi_dist = max(diag * 2.4, 420.0)
    # 默认每帧对准**吸头当前位置**（只看姿态，不看整机）；--wide 则退回 ROI 取景
    target = roi_target
    dist = roi_dist

    tiles = []
    for i, fr in enumerate(picks):
        png = os.path.join(HERE, 'out', '_%s_f%03d.png' % (a.tag, fr))
        fr_data = frames[fr] if fr < len(frames) else None
        if a.wide or fr_data is None:
            tgt_xyz, dst = roi_target, roi_dist
        else:
            tgt_xyz = [fr_data['tx'], fr_data['ty'], fr_data['tz'] - 40.0]
            dst = a.dist
        cmd = [sys.executable, os.path.join(HERE, 'tools', 'render.py'), scene_path, png,
               '--w', str(a.w), '--h', str(a.h), '--ss', '1',
               '--az', str(a.az), '--el', str(a.el),
               '--no-fit', '--target', '%.1f,%.1f,%.1f' % tuple(tgt_xyz),
               '--dist', '%.1f' % dst]
        r = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True, encoding='utf-8',
                           errors='replace')
        if r.returncode != 0:
            print('渲染失败 fr%d: %s' % (fr, (r.stderr or '')[-200:]))
            return 2
        tiles.append((fr, png))

    from PIL import Image, ImageDraw
    ims = [Image.open(p).convert('RGB') for _f, p in tiles]
    pad, bar = 8, 26
    W = ims[0].width * min(2, len(ims)) + pad * (min(2, len(ims)) + 1)
    rows = (len(ims) + 1) // 2
    H = (ims[0].height + bar) * rows + pad * (rows + 1)
    sheet = Image.new('RGB', (W, H), (24, 26, 30))
    d = ImageDraw.Draw(sheet)
    for idx, ((fr, _p), im) in enumerate(zip(tiles, ims)):
        c, r_ = idx % 2, idx // 2
        x = pad + c * (im.width + pad)
        y = pad + r_ * (im.height + bar + pad)
        sheet.paste(im, (x, y))
        ev = next((e for e in events if e['frame'] == fr), None)
        label = 'frame %d' % fr
        if ev:
            label += '  %s  %s' % (ev['op'], (ev.get('labware') or '')[:22])
        d.text((x + 6, y + im.height + 5), label, fill=(220, 224, 230))
        d.rectangle([x - 1, y - 1, x + im.width, y + im.height], outline=(90, 96, 106))
    out = os.path.join(HERE, 'out', '%s_sheet.png' % a.tag)
    sheet.save(out)
    for _f, p in tiles:
        try:
            os.remove(p)
        except OSError:
            pass
    print('取景   : target=(%.0f,%.0f,%.0f) dist=%.0f' % (target[0], target[1], target[2], dist))
    print('帧数   : %d（%s）' % (len(frames), ', '.join(str(f) for f in picks)))
    print('事件   : %s' % ', '.join('%s@%d' % (e['op'], e['frame']) for e in events))
    print('输出   : %s' % out)
    return 0


if __name__ == '__main__':
    sys.exit(main())
