# -*- coding: utf-8 -*-
"""提取液体类别（`.xlqc`）里的移液运动参数。

`.xlqc` 是 XML（`sd:VxData` v4），每个文件是一个液体类别（如 `Water Free Single`），
里面按"移液器件子类"（FCA / MCA …）各存一套参数：

    吸/排速度、加速度、柱塞速度、**移动速度 MoveSpeed**、延时、
    前后气隙体积、浸入深度表达式、回吸（SniffBack）参数 …

其中吸液速度是**按体积的公式**，例如：

    if(volume<5,30,round((5/(1+403*exp(-1.2*volume)))+10,2))

—— 这正是"速度不在 .gwl 里，而在液体类别里"的实证。

用法:
    python tools/liquidclass_info.py                       # 列出所有液体类别
    python tools/liquidclass_info.py "Water Free Single"    # 看某个类别的参数
    python tools/liquidclass_info.py --json out/lc.json     # 导出到文件
"""
from __future__ import annotations

import argparse
import glob
import html
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
from core import paths  # noqa: E402

#: 环境变量 FLUENT_LIQUIDCLASSES（默认 ...\DataBase\SystemSpecific\LiquidClasses）
LC_DIR = paths.liquidclasses_db()
KEYS = (
    'AspiratePipettingSpeed', 'AspiratePipettingSpeedMin', 'AspiratePipettingSpeedMax',
    'DispensePipettingSpeed', 'DispensePipettingAcceleration',
    'PlungerSpeed', 'PlungerAcceleration', 'MoveSpeed', 'SearchSpeed',
    'AspirationDelay', 'DelayAfterAspiration', 'Delay',
    'LeadingAirgapVolumeFormular', 'TrailingAirgapVolumeFormular',
    'Submerge', 'SniffBackSpeed', 'SniffBackVolume', 'SniffBackAcceleration',
    'PipettingDeviceType', 'DeviceType',
)


def name_of(path):
    t = open(path, encoding='utf-8-sig', errors='replace').read(4000)
    m = re.search(r'<ObjectName>([^<]*)</ObjectName>', t)
    return m.group(1).strip() if m else ''


def split_subclasses(t):
    """按 <Tecan.Core.Pipetting.LiquidSubClass>…</…> 切块，逐块取器件类型与参数。"""
    blocks = re.findall(r'<Tecan\.Core\.Pipetting\.LiquidSubClass>(.*?)'
                        r'</Tecan\.Core\.Pipetting\.LiquidSubClass>', t, re.S)
    return blocks or [t]


def extract(path):
    t = open(path, encoding='utf-8-sig', errors='replace').read()
    out = {'file': os.path.basename(path), 'name': name_of(path),
           'comment': (re.search(r'<Comment>([^<]*)</Comment>', t) or [None, ''])[1]
           if re.search(r'<Comment>([^<]*)</Comment>', t) else '',
           'device_types': sorted(set(re.findall(r'<PipettingDeviceType>([^<]*)</PipettingDeviceType>', t))),
           'params': {}}
    # 按器件子类分组：{器件类型: {参数: 值}}
    out['by_device'] = {}
    for blk in split_subclasses(t):
        dt = re.search(r'<PipettingDeviceType>([^<]*)</PipettingDeviceType>', blk)
        dev = dt.group(1).strip() if dt else '(未标注)'
        d = out['by_device'].setdefault(dev, {})
        for k in KEYS:
            vals = re.findall(r'<%s>([^<]*)</%s>' % (k, k), blk)
            vals = [html.unescape(v).strip() for v in vals if v.strip()]
            if vals:
                uniq = sorted(set(vals))
                d[k] = uniq if len(uniq) > 1 else vals[0]
        for k, v in d.items():
            out['params'].setdefault(k, [])
            if v not in out['params'][k] if isinstance(out['params'].get(k), list) else True:
                pass
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('name', nargs='?', default='')
    ap.add_argument('--json', default='')
    a = ap.parse_args()

    files = glob.glob(os.path.join(LC_DIR, '*.xlqc'))
    if not files:
        print('没找到 .xlqc（目录 %s）' % LC_DIR)
        return 2

    if a.json:
        data = [extract(p) for p in files]
        os.makedirs(os.path.dirname(os.path.abspath(a.json)) or '.', exist_ok=True)
        with open(a.json, 'w', encoding='utf-8') as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
        print('已导出 %d 个液体类别 -> %s' % (len(data), a.json))
        return 0

    if not a.name:
        names = sorted((name_of(p), p) for p in files)
        print('共 %d 个液体类别：' % len(files))
        for nm, p in names[:40]:
            print('   %-46s %s' % (nm[:46], os.path.basename(p)[:8]))
        return 0

    hit = [p for p in files if name_of(p) == a.name]
    if not hit:
        print('没有名为 %r 的液体类别' % a.name)
        return 2
    d = extract(hit[0])
    print('类别   : %s' % d['name'])
    print('文件   : %s' % d['file'])
    if d['comment']:
        print('注释   : %s' % d['comment'])
    print('器件   : %s' % (', '.join(d['device_types']) or '-'))
    for dev, params in (d.get('by_device') or {}).items():
        print('\n[器件 %s]' % dev)
        for k in KEYS:
            if k not in params:
                continue
            v = params[k]
            if isinstance(v, list):
                print('   %-32s %s' % (k, ' | '.join(x[:56] for x in v[:3]) + (' …' if len(v) > 3 else '')))
            else:
                print('   %-32s %s' % (k, str(v)[:70]))
    return 0


if __name__ == '__main__':
    sys.exit(main())
