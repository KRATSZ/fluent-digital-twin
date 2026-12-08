# -*- coding: utf-8 -*-
"""清理 out/ 里的中间产物，只留**核心产物**与**交付图**。

分三类：
  核心产物   跑测试要用（wt_full.json / scene_*.json / timeline_nl.json / sc_*.json / nl_anim.gwl）
  交付图     给人看的（*_sheet.png、关键帧）
  其余       一律是临时件（`_` 前缀、试跑留下的 tag、旧版本图）

用法:
    python tools\\clean_out.py            # 只列不删
    python tools\\clean_out.py --apply    # 真删
"""
from __future__ import annotations

import argparse
import os

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, 'out')

KEEP = {
    # 数据层
    'wt_tree.json', 'wt_full.json', 'wt_gv.json', 'wt_sop.json',
    # 手臂场景
    'sc_arm_yup.json', 'sc_liha.json', 'sc_cga.json',
    # 端到端产物
    'scene_nl.json', 'timeline_nl.json', 'scene_deck.json', 'nl_anim.gwl',
    # 模板/演示产物
    'tpl_serial.gwl', 'tpl_mix.gwl', 'tpl_whole.gwl', 'nl_demo.gwl',
}
KEEP_PREFIX = ('_manifest',)          # 需要保留的前缀（当前没有）
KEEP_PATTERNS = ('machine_sheet.png', 'strip4_sheet.png')


def classify(name):
    if name in KEEP:
        return 'keep'
    if any(name.startswith(p) for p in KEEP_PREFIX):
        return 'keep'
    if name in KEEP_PATTERNS:
        return 'keep'
    return 'temp'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true')
    a = ap.parse_args()

    if not os.path.isdir(OUT):
        print('没有 out/ 目录')
        return 0
    files = sorted(os.listdir(OUT))
    temp = [f for f in files if os.path.isfile(os.path.join(OUT, f)) and classify(f) == 'temp']
    keep = [f for f in files if os.path.isfile(os.path.join(OUT, f)) and classify(f) == 'keep']

    print('保留 %d 个：' % len(keep))
    for f in keep:
        print('   %-28s %8.0f KB' % (f, os.path.getsize(os.path.join(OUT, f)) / 1024.0))
    print('待清理 %d 个：' % len(temp))
    for f in temp:
        print('   %-28s %8.0f KB' % (f, os.path.getsize(os.path.join(OUT, f)) / 1024.0))
    if a.apply:
        n = 0
        for f in temp:
            try:
                os.remove(os.path.join(OUT, f))
                n += 1
            except OSError as ex:
                print('   删除失败 %s: %s' % (f, ex))
        print('已删除 %d 个' % n)
    else:
        print('\n（只列出。加 --apply 真删；run_all 会重新生成需要的产物）')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
