# -*- coding: utf-8 -*-
"""整机多视图对照图（给"第一步：整机渲染确认"用）。

输出一张四宫格：等轴 / 正视 / 俯视 / 侧视，每格标注视角与相机参数。
用 `--scene` 指定场景（默认 out/scene_deck.json，即台面 + 三臂）。

    python tools/make_views.py                      # 默认：台面+三臂
    python tools/make_views.py --scene out/scene_nl.json --tag nl
    python tools/make_views.py --hide-arms          # 只看台面

注意：`--dist` 在第三十八轮之前是空转的（没给 --eye 就强制自动取景），
所以早期那些"特写"其实都是全景；这版由 Auto fit 决定距离，四视图各有各的取景。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
RENDER = os.path.join(HERE, 'tools', 'render.py')

# 标签用 ASCII：PIL 默认字体没有中文字形，中文会渲染成方块
VIEWS = [
    ('ISO  az320 el28', ['--az', '320', '--el', '28']),
    ('FRONT az270 el3', ['--az', '270', '--el', '3']),
    ('TOP   az270 el88', ['--az', '270', '--el', '88']),
    ('RIGHT az10 el6', ['--az', '10', '--el', '6']),
]


def main():
    ap = argparse.ArgumentParser()
    # 默认优先用带三臂的场景（scene_deck 只有台面）
    _nl = os.path.join(HERE, 'out', 'scene_nl.json')
    _deck = os.path.join(HERE, 'out', 'scene_deck.json')
    ap.add_argument('--scene', default=_nl if os.path.exists(_nl) else _deck)
    ap.add_argument('--tag', default='views')
    ap.add_argument('--w', type=int, default=900)
    ap.add_argument('--h', type=int, default=560)
    ap.add_argument('--ss', type=int, default=2)
    ap.add_argument('--limit', type=int, default=0, help='只渲染前 N 个视角（冒烟用）')
    ap.add_argument('--xscr-camera', default='',
                    help='额外渲一格"软件相机"视角：从 .xscr 里读 vPos/vLook/vUp')
    a = ap.parse_args()

    if not os.path.exists(a.scene):
        print('缺场景 %s（先跑 tools/run_all.py）' % a.scene)
        return 2

    views = list(VIEWS[:a.limit] if a.limit else VIEWS)
    if a.xscr_camera:
        import html
        import re as _re
        t = open(a.xscr_camera, encoding='utf-8-sig', errors='replace').read()
        m = _re.search(r'<CameraView>(.*?)</CameraView>', t, _re.S)
        if m:
            cam = html.unescape(m.group(1))
            def xyz(tag):
                mm = _re.search(r'<%s[^>]*>(.*?)</%s>' % (tag, tag), cam, _re.S)
                d = {k: float(v) for k, v in
                     _re.findall(r'<d2p1:_([xyz])>([-\d.eE]+)</d2p1:_\1>', mm.group(1))}
                return [d['x'], d['y'], d['z']]
            pos, look, up = xyz('vPos'), xyz('vLook'), xyz('vUp')
            tgt = [pos[i] + look[i] * 1000.0 for i in range(3)]
            views.append(('SOFTWARE CAMERA (from .xscr)',
                          ['--no-fit', '--eye', '%.3f,%.3f,%.3f' % tuple(pos),
                           '--target', '%.3f,%.3f,%.3f' % tuple(tgt),
                           '--up', '%.4f,%.4f,%.4f' % tuple(up)]))
        else:
            print('（这个 .xscr 里没有 CameraView，跳过软件相机视角）')

    tiles = []
    for name, extra in views:
        png = os.path.join(HERE, 'out', '_%s_%s.png' % (a.tag, extra[1]))
        cmd = [PY, RENDER, a.scene, png, '--w', str(a.w), '--h', str(a.h),
               '--ss', str(a.ss)] + extra
        r = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True, encoding='utf-8',
                           errors='replace')
        if r.returncode != 0:
            print('渲染失败 %s: %s' % (name, (r.stderr or '')[-200:]))
            return 2
        tiles.append((name, png))

    ims = [Image.open(p).convert('RGB') for _n, p in tiles]
    pad, bar = 10, 28
    cols = 2
    rows = (len(ims) + cols - 1) // cols
    W = ims[0].width * cols + pad * (cols + 1)
    H = (ims[0].height + bar) * rows + pad * (rows + 1) + 22
    sheet = Image.new('RGB', (W, H), (22, 24, 28))
    d = ImageDraw.Draw(sheet)
    for idx, ((name, _p), im) in enumerate(zip(tiles, ims)):
        c, r_ = idx % cols, idx // cols
        x = pad + c * (im.width + pad)
        y = 22 + pad + r_ * (im.height + bar + pad)
        sheet.paste(im, (x, y))
        d.rectangle([x - 1, y - 1, x + im.width, y + im.height], outline=(88, 94, 104))
        d.text((x + 8, y + im.height + 7), name, fill=(224, 228, 234))
    out = os.path.join(HERE, 'out', '%s_sheet.png' % a.tag)
    sheet.save(out)
    for _n, p in tiles:
        try:
            os.remove(p)
        except OSError:
            pass
    # 图上标出手臂 X 的当前取值：这三个数是**占位**，看的人要知道该改哪儿
    try:
        sc = json.load(open(a.scene, encoding='utf-8'))
        arms = (sc.get('meta') or {}).get('arms') or {}
    except Exception:
        arms = {}
    caption = ''
    if arms:
        caption = ('arm X (PLACEHOLDER, not calibrated): ' +
                   '  '.join('%s=%.0f' % (k, v) for k, v in sorted(arms.items())) +
                   '   -> set with --x0/--liha-x/--cga-x')
        d.text((12, 6), caption, fill=(255, 210, 120))
        sheet.save(out)
    print('场景 : %s' % os.path.relpath(a.scene, HERE))
    print('输出 : %s' % out)
    print('尺寸 : %dx%d' % sheet.size)
    return 0


if __name__ == '__main__':
    sys.exit(main())
