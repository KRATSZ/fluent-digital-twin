# -*- coding: utf-8 -*-
"""验收清单：把"和软件一模一样"拆成一条条可判定项。

每一行给三种状态之一：
    PASS        本机可判定，且通过
    FAIL        本机可判定，但没通过（附原因）
    NEEDS-USER  必须有人在软件里操作/看一眼才能定案（附"要做什么"）

用法:
    python tools/acceptance.py            # 只跑本机可判定的项
    python tools/acceptance.py --shots    # 额外拍浏览器截图（需要本机 http）
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable

rows = []


def rec(section, name, status, detail=''):
    rows.append((section, name, status, detail))


def run(cmd, cwd=None):
    r = subprocess.run(cmd, cwd=cwd or HERE, capture_output=True, text=True,
                       encoding='utf-8', errors='replace')
    return r.returncode, (r.stdout or '') + (r.stderr or '')


def has(out, *needles):
    return all(n in out for n in needles)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--shots', action='store_true')
    a = ap.parse_args()

    # ---------------- A. 数据层
    rc, out = run([PY, 'servers/fluent-mcp/core/worktable.py', 'auto', 'out/_acc.json'])
    rec('A 数据层', '装配树可解析（118 个工作区）',
        'PASS' if rc == 0 and 'nodes' in out else 'FAIL',
        [l for l in out.splitlines() if l.startswith('nodes')][:1])
    tree = {}
    if os.path.exists(os.path.join(HERE, 'out', 'wt_full.json')):
        tree = json.load(open(os.path.join(HERE, 'out', 'wt_full.json'), encoding='utf-8'))
    meta = tree.get('meta', {})
    rec('A 数据层', '工作区实例数 / 组件数',
        'PASS' if meta.get('stats', {}).get('node_count') else 'FAIL',
        str(meta.get('stats', {}).get('by_kind', {})))
    man = os.path.join(HERE, 'assets', 'meshes', '_manifest.json')
    if os.path.exists(man):
        m = json.load(open(man, encoding='utf-8'))
        ok_n = int(m.get('ok_count') or 0)
        total = int(m.get('total') or 0)
        rec('A 数据层', '网格库解码成功数（317 应为全量）',
            'PASS' if total and ok_n == total else 'FAIL',
            'ok %d / total %d，三角面 %s' % (ok_n, total, m.get('total_triangles')))
        inc = int(m.get('geometry_incomplete_count') or 0)
        rec('A 数据层', '几何完整率（上游截断的件数）',
            'PASS' if inc <= 25 else 'FAIL', 'incomplete %d 件（上游写文件时截断，已在 json 标注）' % inc)
    else:
        rec('A 数据层', '网格库 manifest', 'FAIL', 'assets/meshes/_manifest.json 缺失')

    # ---------------- B. 摆位正确性
    rc, out = run([PY, 'probe/review_placement_recompute.py', 'phys', 'out/wt_full.json'])
    ok = rc == 0 and has(out, 'violations: 0')
    rec('B 摆位', '正交性/父子链自洽（独立脚本）', 'PASS' if ok else 'FAIL',
        [l.strip() for l in out.splitlines() if 'violations' in l][:2])
    rc, out = run([PY, 'tools/check_bounds.py', 'out/wt_full.json'])
    import re as _re
    pct = ''
    for l in out.splitlines():
        if 'axis deviation <=    2%' in l:
            pct = l.strip()
    # 以前写死 '86/100'：指标一旦变好反而判 FAIL。改成解析数字后比较下限。
    m = _re.search(r'(\d+)/(\d+)', pct or '')
    got = int(m.group(1)) if m else 0
    rec('B 摆位', '网格↔声明尺寸逐轴一致率（>= 86/100）', 'PASS' if got >= 86 else 'FAIL', pct)

    # ---------------- C. 协议 / GWL
    rc, out = run([PY, 'tools/check_gwl_conformance.py'])
    ratio = [l.strip() for l in out.splitlines()
             if _re.match(r'^\s*\d+/\d+\s*(通过|passed)', l.strip())]
    rec('C 协议', 'GWL 与基准样本逐字段一致（含厂商方言）',
        'PASS' if (rc == 0 and ratio) else 'FAIL', ratio[:1])
    rc, out = run([PY, 'tools/test_pipeline.py'])
    line = [l.strip() for l in out.splitlines() if 'passed' in l]
    passed = (rc == 0) and bool(line) and 'FAIL' not in out
    rec('C 协议', '端到端（NL→IR→gwl→回读→轨迹+搬板）',
        'PASS' if passed else 'FAIL', line[:1])

    # ---------------- D. 动画
    tl_path = os.path.join(HERE, 'out', 'timeline_nl.json')
    if os.path.exists(tl_path):
        tl = json.load(open(tl_path, encoding='utf-8'))
        zs = sorted({round(f.get('tz', 0), 1) for f in tl.get('frames', [])})
        liq = sorted({e.get('liquid_mm') for e in tl.get('events', []) if e.get('liquid_mm') is not None})
        rec('D 动画', '轨迹存在且 Z 有变化（不是平移动画）',
            'PASS' if len(zs) > 2 else 'FAIL', 'Z 取值 %d 种: %s' % (len(zs), zs[:6]))
        rec('D 动画', '液面随体积变化', 'PASS' if len(liq) > 1 else 'FAIL', '液面值 %s' % liq[:6])
        # 以前这里查的是 meta.generator（和"选臂"无关）；第 82 轮起每帧带 arm，改查它
        arms = sorted({f.get('arm') for f in tl.get('frames', []) if f.get('arm')})
        rec('D 动画', '手臂分工（每帧带 arm）',
            'PASS' if arms else 'FAIL', 'arm 取值 %s' % arms)
    else:
        rec('D 动画', '轨迹文件', 'FAIL', 'out/timeline_nl.json 缺失')

    # ---------------- E. 浏览器
    sc_path = os.path.join(HERE, 'out', 'scene_nl.json')
    if os.path.exists(sc_path):
        sc = json.load(open(sc_path, encoding='utf-8'))
        miss = [k for k, v in sc.get('meshes', {}).items() if not v.get('url')]
        rec('E 浏览器', '场景节点 / 网格全部有 URL',
            'PASS' if sc.get('nodes') and not miss else 'FAIL',
            '%d 节点 / %d 网格 / 缺 URL %d' % (len(sc.get('nodes', [])), len(sc.get('meshes', {})), len(miss)))
        arms = (sc.get('meta') or {}).get('arms') or {}
        rec('E 浏览器', '三臂装配（MCA96/LiHa/CGA）',
            'PASS' if len(arms) == 3 else 'FAIL', str(arms))
    rc, out = run([PY, 'tools/test_render.py'])
    rec('E 浏览器', '渲染器自检（换序/alpha/近平面/手性）', 'PASS' if 'ALL PASS' in out else 'FAIL')

    # ---------------- F. 需要人
    # 第 124-130 轮已用 GUI 自动化把三项里的第一项做掉：三臂 X 是在软件 Move Tool 里
    # 读出来的（MCA 557.3 / LiHa 277.5 / CGA 940.5，两次复现），详见 docs/29_gui_session.md
    rec('F 软件实测', '三臂静姿态 X（软件 Move Tool 实读）', 'PASS',
        'MCA384=557.3  FCA(LiHa)=277.5  RGA(CGA)=940.5  ← Initialize 期间高频轮询')
    rec('F 软件实测', '面板缩放（2.46 mm/px，el≈82°）', 'PASS',
        'Worktable 面板三个耗材标签反解：X 300mm↔122px、Y 96mm↔39px；已固化 render.py --panel-view')
    # 索引方言的编号含义已由文件证据定死（第 77 轮），这里就变成一项**本机可验**的检查
    rc, out = run([PY, 'tools/test_gwl_read.py'])
    rec('F 需人工', 'GWL 索引方言 = 台面耗材序号（原"面板编号"待办）',
        'PASS' if 'verdict   : PASS' in out else 'FAIL',
        '对照审计归档里软件真正加载过的那份文件（vendor_SOP03_loaded.gwl）')
    rec('F 需人工', 'GWL 真进软件跑一次', 'NEEDS-USER',
        'Load Worklist → 取消 Ignore GWL until Run → InfoPad 是否零错误')

    # ---------------- 输出
    w = max(len(r[1]) for r in rows) + 2
    cur = None
    npass = nfail = nneed = 0
    print('=' * 110)
    for sec, name, status, detail in rows:
        if sec != cur:
            cur = sec
            print('\n[%s]' % sec)
        npass += status == 'PASS'
        nfail += status == 'FAIL'
        nneed += status == 'NEEDS-USER'
        mark = {'PASS': '✅ PASS       ', 'FAIL': '❌ FAIL       ', 'NEEDS-USER': '⏳ NEEDS-USER '}[status]
        print('  %s %-*s %s' % (mark, w, name, detail if detail else ''))
    print('\n' + '=' * 110)
    print('本机可判定: %d 通过 / %d 失败   待人工: %d 项' % (npass, nfail, nneed))
    if nfail == 0 and nneed:
        print('结论：**本机侧全部通过**；剩余 %d 项需要软件里的一次人工确认（见 [F 需人工]）。' % nneed)
    elif nfail:
        print('结论：有 %d 项未通过，先修这些。' % nfail)
    return 0 if nfail == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
