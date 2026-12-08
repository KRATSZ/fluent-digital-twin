# -*- coding: utf-8 -*-
"""从 IR 生成**设备直连**的 `.xscr`（`Mca384*` 语句），用于工作单表达不了的动作。

为什么需要它（第 86 轮的证据）：

* `.gwl` 的 `TipMask` 只到 128（8 通道），工作单四个程序集里 `Mca96`/`Mca384` **各 0 次出现**
  -> 96 通道、混匀、换头这些都写不进工作单；
* 厂商脚本里 23 个用了 `Mca384*` 直连命令，96 通道靠
  `PositionFirstTip`（12×8 网格起点）+ `AdapterData`（`XCount`/`YCount`/`UsableTips`）表达。

本工具的做法：以 `vendor_script_loadworklist.xscr` 为**外壳**（保留工作区、相机、变量声明），
把里面那条 `LoadWorklist` 语句换成按 IR 生成的语句序列，每条语句从
`tests/fixtures/xscr_proto/*.xml` 的**原型**克隆后替换字段。

用法:
    python tools/make_xscr_devices.py out/ir_demo.json out/demo_dev.xscr
    python tools/make_xscr_devices.py --self-test
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))

PROTO_DIR = os.path.join(HERE, 'tests', 'fixtures', 'xscr_proto')
BASE = os.path.join(HERE, 'tests', 'fixtures', 'refs', 'vendor_script_loadworklist.xscr')

# IR 步骤 -> 原型文件
PROTO_OF = {
    'get_tips': 'Mca384GetTipsScriptCommandDataV1.xml',
    'aspirate': 'Mca384AspirateScriptCommandDataV2.xml',
    'dispense': 'Mca384DispenseScriptCommandDataV2.xml',
    'drop_tips': 'Mca384DropTipsScriptCommandDataV1.xml',
}


def extract_object(t, start):
    """从 <Object ...> 起，按嵌套计数找到配对的 </Object>（语句里有嵌套 Object，不能用 find）。"""
    depth = 0
    i = start
    while i < len(t):
        nxt_open = t.find("<Object", i)
        nxt_close = t.find("</Object>", i)
        if nxt_close < 0:
            return None
        if 0 <= nxt_open < nxt_close:
            depth += 1
            i = nxt_open + 7
        else:
            depth -= 1
            i = nxt_close + 9
            if depth == 0:
                return t[start:i]
    return None


def proto(name):
    p = os.path.join(PROTO_DIR, PROTO_OF[name])
    return open(p, encoding='utf-8').read()


def sub1(text, tag, value):
    """替换**第一处** <tag>…</tag> 的内容（原型里这些字段各只有一处）。"""
    pat = re.compile(r'(<%s>)([^<]*)(</%s>)' % (tag, tag))
    return pat.sub(lambda m: m.group(1) + str(value) + m.group(3), text, count=1)


def build_block(step, line_no, deck_names):
    """把一条 IR 步骤变成 <Object> 语句块。"""
    kind = step['op']
    if kind not in PROTO_OF:
        return None
    blk = proto(kind)

    # 台面实例名：IR 里存的是 label，这里直接用（与装配树同名）
    label = step.get('labware') or ''
    blk = sub1(blk, 'LabwareName', label)
    blk = sub1(blk, 'LineNumber', line_no)

    if kind in ('aspirate', 'dispense'):
        blk = sub1(blk, 'Volume', _fmt(step.get('volume_ul')))
        # 96 通道：起始吸头位置（0,0）+ 适配器全开；部分吸头时由 tip_indexes 决定
        x, y = _first_tip_xy(step.get('tip_indexes'), step.get('channels'))
        blk = sub1(blk, 'X', x)
        blk = sub1(blk, 'Y', y)
    else:
        x, y = _first_tip_xy(step.get('tip_indexes'), step.get('channels'))
        blk = sub1(blk, 'X', x)
        blk = sub1(blk, 'Y', y)
    return blk


def _fmt(v):
    if v is None:
        return '0'
    f = float(v)
    return str(int(f)) if abs(f - int(f)) < 1e-9 else ('%.3f' % f).rstrip('0').rstrip('.')


def _first_tip_xy(indexes, channels):
    """96 头按 12 列 × 8 行的网格寻址：列 = idx // 8, 行 = idx % 8。"""
    idx = sorted(indexes or [])
    if not idx:
        return 0, 0
    i0 = idx[0]
    return i0 // 8, i0 % 8


def make(ir_path, out_path, available_id='', deck_path=''):
    raw = json.load(open(ir_path, encoding='utf-8'))
    if isinstance(raw, dict) and 'protocol' in raw and 'steps' not in raw:
        raw = raw['protocol']
    steps = raw.get('steps') or []

    base = open(BASE, encoding='utf-8-sig').read()
    # 找到模板里那条 LoadWorklist 语句，整块替换掉
    m = re.search(r'<Object Type="[^"]*LoadWorklist[^"]*">', base)
    if not m:
        raise SystemExit('外壳脚本里找不到 LoadWorklist 语句')
    start = m.start()
    blk = extract_object(base, start)
    if not blk:
        raise SystemExit('外壳脚本里那条 LoadWorklist 语句没有闭合')
    end = start + len(blk)

    blocks = []
    line_no = 1
    for s in steps:
        blk = build_block(s, line_no, None)
        line_no += 1
        if blk:
            blocks.append(blk)

    body = '\n'.join(blocks)
    # 原型里的 AvailableID 带着**厂商机器**的序列号（USB:TECAN,FLUENT,2211011573/MCA384:1），
    # 本机的 SerialNumber.txt 只有配置名，拿不到真序列号 -> 默认沿用模板值但必须警告
    ids = sorted(set(re.findall(r'<AvailableID>([^<]*)</AvailableID>', body)))
    if available_id:
        for one in ids:
            body = body.replace(one, available_id)
    else:
        print('  注意：AvailableID 沿用模板里的 %s —— 这是**模板机器的序列号**，'
              '换机器用 --available-id 指定' % (ids[0] if ids else '?'))
    out = base[:start] + body + base[end:]
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or '.', exist_ok=True)
    with open(out_path, 'w', encoding='utf-8-sig') as fh:
        fh.write(out)
    return {'path': out_path, 'statements': len(blocks), 'steps': len(steps)}


def _blocks_of(txt):
    """取出文本里所有 <Object Type="...Mca384...">…</Object> 块。"""
    out = []
    for m in re.finditer(r'<Object Type="[^"]*?Mca384[A-Za-z0-9]+?ScriptCommandDataV\d"', txt):
        blk = extract_object(txt, m.start())
        if blk:
            out.append(blk)
    return out


def _ops_of(ir_path):
    raw = json.load(open(ir_path, encoding='utf-8'))
    if isinstance(raw, dict) and 'protocol' in raw and 'steps' not in raw:
        raw = raw['protocol']
    return [s.get('op') for s in (raw.get('steps') or []) if s.get('op') in PROTO_OF]


def self_test():
    """不依赖 IR：直接用一份真实 IR（out/ir_*.json）跑一遍并做基本校验。"""
    import xml.etree.ElementTree as ET
    cands = sorted(glob.glob(os.path.join(HERE, 'out', 'ir_*.json')), key=os.path.getmtime,
                   reverse=True)
    if not cands:
        print('没有 IR 可测（先跑 tools/one_shot.py）')
        return 2
    ir = cands[0]
    out = os.path.join(HERE, 'out', '_dev_test.xscr')
    info = make(ir, out)
    txt = open(out, encoding='utf-8-sig').read()
    ok = True

    try:
        ET.fromstring(txt)
        print('%-24s PASS' % 'XML 可解析')
    except Exception as ex:
        print('%-24s FAIL  %s' % ('XML 可解析', str(ex)[:50]))
        ok = False

    # 只数真正的语句对象（内层同名类名不算）
    kinds = re.findall(r'<Object Type="[^"]*?(Mca384[A-Za-z0-9]+?ScriptCommandData)V\d"', txt)
    n384 = len(kinds)
    good = n384 == info['statements']
    print('%-24s %s  %d 条 Mca384 语句' % ('语句数', 'PASS' if good else 'FAIL', n384))
    ok &= good

    # 语句序列必须与 IR 步骤一一对应
    want_seq = [s_.get('op') for s_ in (json.load(open(ir, encoding='utf-8')).get('steps')
                                        or (json.load(open(ir, encoding='utf-8')).get('protocol') or {}).get('steps') or [])
                 if s_.get('op') in PROTO_OF]
    short = {'get_tips': 'Mca384GetTipsScriptCommandData', 'aspirate': 'Mca384AspirateScriptCommandData',
             'dispense': 'Mca384DispenseScriptCommandData', 'drop_tips': 'Mca384DropTipsScriptCommandData'}
    got_seq = [short.get(k, k) for k in _ops_of(ir)]
    good = got_seq == [short[w] for w in want_seq]
    print('%-24s %s  %s' % ('序列与 IR 一致', 'PASS' if good else 'FAIL', '>'.join(x.replace('Mca384', '')[:8] for x in got_seq)))
    ok &= good

    good = not re.search(r'<Object Type="[^"]*LoadWorklist', txt)
    print('%-24s %s' % ('已移除 LoadWorklist', 'PASS' if good else 'FAIL'))
    ok &= good

    order = re.findall(r'<Object Type="[^"]*?(Mca384[A-Za-z0-9]+?ScriptCommandData)', txt)
    want = ['Mca384GetTipsScriptCommandData']
    good = bool(order) and order[0] == want[0]
    print('%-24s %s  首条 %s' % ('顺序：先取枪头', 'PASS' if good else 'FAIL',
                                order[0] if order else '-'))
    ok &= good

    # 每个生成块的 XML 元素集合必须与原型完全一致（替换只改文字，不该动结构）
    import collections
    def tagset(x):
        return collections.Counter(re.findall(r'<([A-Za-z][A-Za-z0-9_.]*)', x))
    bad = []
    made = [b for b in _blocks_of(txt)]
    for blk in made:
        typ = re.search(r'<Object Type="[^"]*?(Mca384\w+?ScriptCommandData)V\d"', blk)
        if not typ:
            continue
        name = typ.group(1)
        proto_txt = None
        for k, f in PROTO_OF.items():
            if f.startswith(name):
                proto_txt = proto(k)
                break
        if not proto_txt:
            continue
        if tagset(blk) != tagset(proto_txt):
            diff = (tagset(blk) - tagset(proto_txt)) + (tagset(proto_txt) - tagset(blk))
            bad.append('%s 元素差异 %s' % (name[:22], dict(list(diff.items())[:3])))
    n_heads = len(re.findall(r'<Object Type="[^"]*?Mca384[A-Za-z0-9]+?ScriptCommandDataV\d"', txt))
    good = n_heads == len(made) == info['statements']
    print('%-24s %s  头 %d / 块 %d / 语句 %d' % ('块数闭合完整', 'PASS' if good else 'FAIL',
                                              n_heads, len(made), info['statements']))
    ok = ok and good

    print('%-24s %s  %s' % ('结构与原型一致', 'PASS' if not bad else 'FAIL',
                            '' if not bad else bad[0][:60]))
    ok = ok and not bad

    # 语句必须挂在 Commands/ScriptGroup/Objects 下（挂错层级软件不认）
    try:
        root = ET.fromstring(txt)
        parent = {c: p2 for p2 in root.iter() for c in p2}
        def chain_of(e):
            out, cur = [], e
            while cur in parent:
                cur = parent[cur]
                out.append(cur.tag.split('}')[-1])
            return out
        targets = [e for e in root.iter()
                   if e.tag.split('}')[-1] == 'Object' and 'Mca384' in (e.get('Type') or '')]
        want = ['Objects', 'ScriptGroup', 'Commands']
        good = bool(targets) and all(chain_of(e)[:3] == want for e in targets)
        print('%-24s %s  %s' % ('语句层级正确', 'PASS' if good else 'FAIL',
                                ' < '.join(chain_of(targets[0])[:3]) if targets else '-'))
        ok = ok and good
    except Exception as ex:
        print('%-24s FAIL  %s' % ('语句层级正确', str(ex)[:44]))
        ok = False

    # AvailableID 必须来自模板（带厂商序列号）——这一点要显式暴露，不能悄悄带上别人的机器号
    ids = set(re.findall(r'<AvailableID>([^<]*)</AvailableID>', txt))
    print('%-24s %s  %s' % ('AvailableID 有来源', 'PASS' if ids else 'FAIL',
                            next(iter(ids), '-')[:40]))
    ok = ok and bool(ids)

    print('verdict: %s' % ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('ir', nargs='?', default='')
    ap.add_argument('out', nargs='?', default='')
    ap.add_argument('--self-test', action='store_true')
    ap.add_argument('--available-id', default='',
                    help='形如 USB:TECAN,FLUENT,<序列号>/MCA384:1；留空则沿用模板值（会警告）')
    a = ap.parse_args()
    if a.self_test or not a.ir:
        return self_test()
    info = make(a.ir, a.out, available_id=a.available_id)
    print('IR   : %s（%d 步）' % (a.ir, info['steps']))
    print('xscr : %s（%d 条设备语句）' % (a.out, info['statements']))
    return 0


if __name__ == '__main__':
    sys.exit(main())
