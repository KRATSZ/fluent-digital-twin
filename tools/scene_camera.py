# -*- coding: utf-8 -*-
"""把软件脚本（`.xscr`）里的工作台相机写进场景 JSON，让查看器默认就用这个视角。

场景 JSON 里加：

    "meta": { ..., "camera": {"pos": [x,y,z], "target": [x,y,z], "up": [x,y,z]} }

查看器读到 `meta.camera` 就用它摆相机（不再自动取景），于是**打开就是软件里那个视角**。

    python tools/scene_camera.py out/scene_nl.json --from-xscr tests/fixtures/refs/vendor_script_loadworklist.xscr
    python tools/scene_camera.py out/scene_nl.json --clear        # 去掉，回到自动取景
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read_camera(path):
    t = open(path, encoding='utf-8-sig', errors='replace').read()
    m = re.search(r'<CameraView>(.*?)</CameraView>', t, re.S)
    if not m:
        return None
    cam = html.unescape(m.group(1))

    def xyz(tag):
        mm = re.search(r'<%s[^>]*>(.*?)</%s>' % (tag, tag), cam, re.S)
        if not mm:
            return None
        d = {k: float(v) for k, v in
             re.findall(r'<d2p1:_([xyz])>([-\d.eE]+)</d2p1:_\1>', mm.group(1))}
        return [d.get('x'), d.get('y'), d.get('z')]

    pos, look, up = xyz('vPos'), xyz('vLook'), xyz('vUp')
    if not pos or not look:
        return None
    target = [round(pos[i] + look[i] * 1000.0, 3) for i in range(3)]
    return {'pos': pos, 'target': target, 'up': up or [0.0, 1.0, 0.0],
            'look': look, 'source': os.path.basename(path)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('scene')
    ap.add_argument('--from-xscr', default='')
    ap.add_argument('--clear', action='store_true')
    a = ap.parse_args()

    if not os.path.exists(a.scene):
        print('缺场景 %s' % a.scene)
        return 2
    doc = json.load(open(a.scene, encoding='utf-8'))
    doc.setdefault('meta', {})

    if a.clear:
        doc['meta'].pop('camera', None)
        json.dump(doc, open(a.scene, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print('已清除相机（查看器回到自动取景）')
        return 0

    if not a.from_xscr or not os.path.exists(a.from_xscr):
        print('要指定 --from-xscr <file.xscr>')
        return 2
    cam = read_camera(a.from_xscr)
    if cam is None:
        print('这个 .xscr 里没有 CameraView')
        return 2
    doc['meta']['camera'] = cam
    json.dump(doc, open(a.scene, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('相机已写入 %s' % os.path.basename(a.scene))
    print('  pos    = %s' % cam['pos'])
    print('  target = %s（= pos + look×1000）' % cam['target'])
    print('  up     = %s' % cam['up'])
    print('  来源   = %s' % cam['source'])
    return 0


if __name__ == '__main__':
    sys.exit(main())
