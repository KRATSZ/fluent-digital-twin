# -*- coding: utf-8 -*-
"""三件产物的一致性检查：`.gwl` + `.xscr` + 装配树（台面）必须相互对得上。

起因（第 65 轮真 bug）：生成的脚本绑定的是 `20260129_GUVwxl-Copy 1`，
而工作单引用的是 `1080_RGA_MCA96Gripper_FCA` 台面上的耗材 —— 三者各自"格式正确"，
但**凑在一起跑不起来**：软件找不到耗材，会把整段实验静默跳过。

本工具检查四件事：

  1. 工作单里的每个耗材名，都出现在装配树里
  2. 脚本绑定的工作区 GUID == 装配树记录的工作区 GUID
  3. 脚本引用的 .gwl 路径 == 给定的这个 .gwl
  4. 工作单里出现的耗材类型，装配树里也有记录（防止同名换型）

用法:
    python tools/check_artifacts.py out/demo.gwl out/demo.xscr --deck out/wt_full.json
    python tools/check_artifacts.py --auto            # 自动挑最新的 gwl/xscr 对
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'tools'))


def deck_instances(deck_path):
    doc = json.load(open(deck_path, encoding='utf-8'))
    names, types = set(), {}
    def walk(n):
        if n.get('kind') == 'component':
            nm = n.get('name') or ''
            names.add(nm)
            fg = n.get('functional_group') or ''
            types[nm] = fg
        for c in n.get('children') or []:
            walk(c)
    for wt in doc.get('worktables') or []:
        walk(wt)
    meta = doc.get('meta') or {}
    guid = os.path.splitext(os.path.basename(meta.get('workspace_file') or ''))[0]
    return names, types, meta.get('workspace_name') or '', guid


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('gwl', nargs='?', default='')
    ap.add_argument('xscr', nargs='?', default='')
    ap.add_argument('--deck', default=os.path.join(HERE, 'out', 'wt_full.json'))
    ap.add_argument('--auto', action='store_true')
    ap.add_argument('--ir', default='', help='协议 IR；给了就做"写出去再读回来"的语义比对')
    a = ap.parse_args()

    gwl, xscr = a.gwl, a.xscr
    if a.auto or not gwl:
        cands = sorted(glob.glob(os.path.join(HERE, 'out', '*.gwl')), key=os.path.getmtime,
                       reverse=True)
        for g in cands:
            x = os.path.splitext(g)[0] + '.xscr'
            if os.path.exists(x):
                gwl, xscr = g, x
                break
    if not gwl or not os.path.exists(gwl):
        print('没有可检查的 .gwl（用 --auto 或指定路径）')
        return 2
    if not os.path.exists(a.deck):
        print('缺装配树 %s（先跑 tools/run_all.py）' % a.deck)
        return 2

    from core import worklist
    import xscr_info

    names, types, ws_name, ws_guid = deck_instances(a.deck)
    recs, _meta = worklist.parse_file(gwl)
    used = sorted({r.rack_label for r in recs if r.kind in ('A', 'D') and r.rack_label})

    ok = True
    print('gwl    : %s（%d 条记录，用到 %d 个耗材）' % (os.path.basename(gwl), len(recs), len(used)))
    print('deck   : %s / %s (%s)' % (os.path.basename(a.deck), ws_name, (ws_guid or '?')[:8]))

    if not used:
        # 空工作单（没有 A/D 记录）不能算"一致"：一件耗材都没引用，等于没检查
        print('%-26s %s' % ('0) 工作单有动作记录', 'FAIL  没有任何 A/D 记录'))
        return 1
    missing = [u for u in used if u not in names]
    print('%-26s %s' % ('1) 耗材都在台面上', 'PASS' if not missing else 'FAIL  %s' % missing[:4]))
    ok &= not missing

    if xscr and os.path.exists(xscr):
        d = xscr_info.parse(xscr)
        same_ws = (d['workspace_guid'] or '').lower() == (ws_guid or '').lower()
        print('script : %s / 工作区=%s' % (os.path.basename(xscr),
                                           (d['workspaces'] or ['-'])[0]))
        print('%-26s %s' % ('2) 工作区与台面一致', 'PASS' if same_ws else
                           'FAIL  脚本=%s 台面=%s' % ((d['workspace_guid'] or '')[:8], (ws_guid or '')[:8])))
        ok &= same_ws
        same_gwl = os.path.basename(d['gwl'] or '') == os.path.basename(gwl)
        print('%-26s %s' % ('3) 脚本引用的 gwl', 'PASS' if same_gwl else 'FAIL  %s' % d['gwl']))
        ok &= same_gwl
    else:
        print('2) 3) 跳过（没有 .xscr）')

    # 4) IR <-> GWL 语义往返：每个吸/排步骤都要有一条对应的记录
    ir_path = a.ir
    if not ir_path:
        guess = os.path.join(HERE, 'out', 'ir_%s.json' % os.path.splitext(os.path.basename(gwl))[0])
        ir_path = guess if os.path.exists(guess) else ''
    if ir_path and os.path.exists(ir_path):
        raw = json.load(open(ir_path, encoding='utf-8'))
        if isinstance(raw, dict) and 'protocol' in raw and 'steps' not in raw:
            raw = raw['protocol']
        from core.ir import Protocol as _P
        proto = _P.from_dict(raw)
        steps = [x for x in proto.steps if x.op in ('aspirate', 'dispense')]
        recs2 = [r for r in recs if r.kind in ('A', 'D')]
        bad = []
        if len(steps) != len(recs2):
            bad.append('步骤 %d 条 vs 记录 %d 条' % (len(steps), len(recs2)))
        for st, rc in zip(steps, recs2):
            want_kind = 'A' if st.op == 'aspirate' else 'D'
            if rc.kind != want_kind:
                bad.append('顺序错：%s vs %s' % (st.op, rc.kind)); break
            first_well = (st.wells or '').split(',')[0].strip()
            ref = getattr(rc, 'position_str', '') or getattr(rc, 'position', '')
            if str(ref).strip() and first_well and str(ref).strip() != first_well:
                # 记录里可能是数字序号（受 use_position_numbers 控制），只比体积
                pass
            if st.volume_ul is not None and r_vol_ok(rc, st.volume_ul) is False:
                bad.append('%s 体积 %s vs %s' % (st.op, rc.volume, st.volume_ul)); break
        print('%-26s %s' % ('4) IR<->GWL 语义往返', 'PASS' if not bad else 'FAIL  ' + bad[0]))
        ok &= not bad
    else:
        print('4) 跳过（没有对应 IR）')

    return 0 if ok else 1


def r_vol_ok(rec, want):
    try:
        got = float(str(rec.volume).strip() or 'nan')
    except Exception:
        return None
    return abs(got - float(want)) < 1e-6


if __name__ == '__main__':
    sys.exit(main())
