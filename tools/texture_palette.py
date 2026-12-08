# -*- coding: utf-8 -*-
"""提取工作台贴图（`.xtx`）里的位图与平均色。

软件给耗材"上色"用的不是材质参数，而是**贴图**：

    DataBase\\SystemSpecific\\Worktable\\Textures\\*.xtx      （68 个）
    每个是 XML（`WorktableTexture`），内含
        <ObjectName>200ul SIATBoxs_Front</ObjectName>
        <Bitmap>   ← base64 的 **JPEG**（不是 BMP，尽管标签叫 Bitmap）
        <Checksum>…

本工具把它们解出来：尺寸、平均色，可选导出 JPEG 原图。

    python tools/texture_palette.py                      # 列表 + 平均色
    python tools/texture_palette.py --json out/tex.json  # 导出
    python tools/texture_palette.py --dump out/tex       # 同时导出 JPEG

**已知限制**：耗材网格（`.xmsh`）里没有 UV 坐标（每个 part 只有顶点/法线 + 三角索引），
所以贴图不能直接铺到我们的几何上；平均色只能当"近似主色"用。
"""
from __future__ import annotations

import argparse
import base64
import glob
import io
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
from core import paths  # noqa: E402

#: 环境变量 FLUENT_TEXTURES（默认 ...\Worktable\Textures）
TEX_DIR = paths.textures_db()


def read_one(path):
    from PIL import Image, ImageFile
    ImageFile.LOAD_TRUNCATED_IMAGES = True     # 部分 Jpeg 尾部略短，容忍
    t = open(path, encoding='utf-8-sig', errors='replace').read()
    nm = re.search(r'<ObjectName>([^<]*)</ObjectName>', t)
    b64 = re.search(r'<Bitmap>([^<]+)</Bitmap>', t)
    if not (nm and b64):
        return None
    rec = {'file': os.path.basename(path), 'name': (nm.group(1) or '').strip()}
    try:
        raw = base64.b64decode(b64.group(1).strip() + '===')
        im = Image.open(io.BytesIO(raw)).convert('RGB')
        rec['size'] = list(im.size)
        rec['mean'] = list(im.resize((1, 1), Image.LANCZOS).getpixel((0, 0)))
        rec['_image'] = im
    except Exception as ex:
        rec['error'] = str(ex)[:60]
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', default='')
    ap.add_argument('--dump', default='', help='把每张贴图导出成 JPEG（目录）')
    ap.add_argument('--grep', default='', help='按名字过滤')
    a = ap.parse_args()

    files = sorted(glob.glob(os.path.join(TEX_DIR, '*.xtx')))
    if not files:
        print('没找到 .xtx（目录 %s）' % TEX_DIR)
        return 2
    rows = []
    for p in files:
        r = read_one(p)
        if r:
            rows.append(r)
    ok = [r for r in rows if 'mean' in r]
    print('贴图 %d 个，解码成功 %d' % (len(rows), len(ok)))

    if a.dump:
        os.makedirs(a.dump, exist_ok=True)
        for r in ok:
            fn = re.sub(r'[^A-Za-z0-9_.-]+', '_', r['name']) + '.jpg'
            r['_image'].save(os.path.join(a.dump, fn), quality=92)
        print('已导出 JPEG 到 %s' % a.dump)

    if a.json:
        for r in rows:
            r.pop('_image', None)
        os.makedirs(os.path.dirname(os.path.abspath(a.json)) or '.', exist_ok=True)
        json.dump(rows, open(a.json, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print('已导出 %s' % a.json)

    show = [r for r in ok if not a.grep or a.grep.lower() in r['name'].lower()]
    for r in show[:24]:
        print('   %-34s %-10s mean=%s' % (r['name'][:34], 'x'.join(map(str, r['size'])), r['mean']))
    return 0


if __name__ == '__main__':
    sys.exit(main())
