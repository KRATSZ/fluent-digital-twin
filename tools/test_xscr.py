# -*- coding: utf-8 -*-
"""`.xscr` 生成的结构回归。

判据（都不依赖"在软件里打开"）：
  1. **能当 XML 解析**（ElementTree）
  2. **元素序列与厂商参考脚本完全一致** —— 我们只改值、不改结构
  3. 替换项生效：脚本名 / 工作区 GUID / 引用的 .gwl
  4. 关键语句还在：`LoadWorklistStatementDataV4`，且 `SelectedTips` 仍是 0..7
  5. 相机块还在

用法: python tools/test_xscr.py
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'tools'))

REF = os.path.join(HERE, 'tests', 'fixtures', 'refs', 'vendor_script_loadworklist.xscr')
GWL = os.path.join(HERE, 'out', '_xscr_test.gwl')
OUT = os.path.join(HERE, 'out', '_xscr_test.xscr')
NAME = 'LabscriptAI Test'
# 工作区**必须与装配树一致**：跨工作区的脚本会把实验全部跳过（第 65 轮修）
DECK = os.path.join(HERE, 'out', 'wt_full.json')


def tag_sequence(path):
    """文档顺序的全部元素名（去掉命名空间前缀），用于结构比对。"""
    root = ET.parse(path).getroot()
    seq = []
    def walk(e):
        seq.append(e.tag.split('}')[-1])
        for c in list(e):
            walk(c)
    walk(root)
    return seq


def main():
    ok = True
    if not os.path.exists(REF):
        print('缺参考脚本 %s' % REF)
        return 2
    # 造一个 gwl 作为引用目标
    src = os.path.join(HERE, 'out', 'tpl_whole.gwl')
    if not os.path.exists(src):
        r = subprocess.run([sys.executable, os.path.join(HERE, 'tools', 'one_shot.py'),
                            '源板每孔 100 uL，从 QC_96 Well Flat 取 20 uL 到 QC_96 Well Flat_2 的 A1:H1，8 通道',
                            '--tag', '_xscr_test', '--no-anim'],
                           cwd=HERE, capture_output=True, text=True, encoding='utf-8', errors='replace')
        src = os.path.join(HERE, 'out', '_xscr_test.gwl')
    if not os.path.exists(src):
        print('没有可用的 .gwl')
        return 2

    import json as _json
    meta = (_json.load(open(DECK, encoding='utf-8')).get('meta') or {}) if os.path.exists(DECK) else {}
    ws_name = meta.get('workspace_name') or ''
    ws_guid = os.path.splitext(os.path.basename(meta.get('workspace_file') or ''))[0]
    r = subprocess.run([sys.executable, os.path.join(HERE, 'tools', 'make_xscr.py'),
                        src, '--name', NAME, '--deck', DECK, '--out', OUT],
                       cwd=HERE, capture_output=True, text=True, encoding='utf-8', errors='replace')
    print(r.stdout.strip()[:400])
    if r.returncode != 0:
        print('生成失败：', (r.stderr or '')[-300:])
        return 1

    # 1) XML 可解析
    try:
        ET.parse(OUT)
        print('%-22s PASS' % 'XML 可解析')
    except Exception as ex:
        print('%-22s FAIL  %s' % ('XML 可解析', ex))
        return 1

    # 2) 元素序列一致
    a, b = tag_sequence(REF), tag_sequence(OUT)
    same = a == b
    print('%-22s %s  元素 %d 个%s' % ('结构序列一致', 'PASS' if same else 'FAIL', len(a),
                                     '' if same else '（差异首个位置 %d）' %
                                     next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), -1)))
    ok &= same

    # 3) 替换项
    t = open(OUT, encoding='utf-8-sig').read()
    checks = [
        ('脚本名', '<ObjectName>%s</ObjectName>' % NAME in t),
        ('工作区 GUID=台面', (not ws_guid) or ('<BaseWorkspaceName>%s</BaseWorkspaceName>' % ws_guid in t)),
        ('工作区名=台面', (not ws_name) or (ws_name in t)),
        ('引用 gwl', os.path.basename(src) in t),
    ]
    for nm, good in checks:
        print('%-22s %s' % (nm, 'PASS' if good else 'FAIL'))
        ok &= good

    # 4) 关键语句与参数
    st = re.findall(r'<Object Type="([^"]+)"', t)
    has_lw = any('LoadWorklistStatementDataV4' in s for s in st)
    tips = re.findall(r'<SelectedTips>.*?</SelectedTips>', t, re.S)
    tips_ok = bool(tips) and len(re.findall(r'<int>\d+</int>', tips[0])) == 8
    print('%-22s %s  语句 %d 条' % ('LoadWorklist 语句', 'PASS' if has_lw else 'FAIL', len(st)))
    print('%-22s %s' % ('SelectedTips 8 通道', 'PASS' if tips_ok else 'FAIL'))
    ok &= has_lw and tips_ok

    # 4.5) 缺耗材策略：必须是我们默认的 StopWithError（静默跳过会少做实验）
    strict = '<HandleMissingLabwareOptionEnum>StopWithError</HandleMissingLabwareOptionEnum>' in t
    print('%-22s %s' % ('缺耗材=StopWithError', 'PASS' if strict else 'FAIL'))
    ok &= strict

    # 4.6) 厂商的移液默认参数必须原样保留（我们从 71 个脚本里统计出来的稳定值）
    def val(tag):
        mm = re.search(r'<%s>([^<]*)</%s>' % (tag, tag), t)
        return mm.group(1) if mm else None
    # 注意：只断言**本模板里存在**的参数；BlowoutAirgap 出现在别的脚本里，这份模板没有
    dflt = [('AirgapSpeed', '70'), ('AirgapVolume', '10'), ('CleanerVolume', '4')]
    for tag, want in dflt:
        got = val(tag)
        if got is None:
            print('%-22s SKIP  %s 不在本模板中' % ('默认参数 %s' % tag, tag))
            continue
        good = abs(float(got) - float(want)) < 1e-9
        print('%-22s %s  %s=%s' % ('默认参数 %s' % tag, 'PASS' if good else 'FAIL', tag, got))
        ok &= good

    # 5) 相机块
    cam = 'vPos' in t and 'vLook' in t
    print('%-22s %s' % ('相机块保留', 'PASS' if cam else 'FAIL'))
    ok &= cam

    print('verdict: %s' % ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
