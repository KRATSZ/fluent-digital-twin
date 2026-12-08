# -*- coding: utf-8 -*-
"""生成 `.xscr`（软件可打开的脚本）：基于厂商参考脚本做**最小替换**。

为什么用模板而不是从零拼 XML：参考脚本里有几十个字段我们并不完全理解
（`VxWorkspaceData` / `WorkspaceDeltas` / `VariableDeclarations` / 各语句的必填项），
从零拼必然漏。**保留原结构、只改该改的四处**，风险最小：

    1. <ObjectName>            脚本名
    2. WorktableWorkspace 引用  工作区 GUID + 名字
    3. <BaseWorkspaceName>      工作区 GUID
    4. <FileReference><File>    要加载的 .gwl 路径
    （可选）<CameraView>        工作台 3D 相机

用法:
    python tools/make_xscr.py out/demo.gwl --name DemoScript --out out/demo.xscr
    python tools/make_xscr.py out/demo.gwl --workspace "20260129_GUVwxl-Copy 1" \
           --guid 4094aecb-2036-4666-980d-f795c90044c5 --out out/demo.xscr
    python tools/make_xscr.py --list-workspaces        # 看有哪些工作区可绑

校验：写完会用 tools/xscr_info.py 的解析器读回来，逐项核对（结构 + 替换是否生效）。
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
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'tools'))
from core import paths  # noqa: E402

TEMPLATE = os.path.join(HERE, 'tests', 'fixtures', 'refs', 'vendor_script_loadworklist.xscr')
#: 环境变量 FLUENT_WORKSPACES（默认 ...\Worktable\Workspaces）
WS_DIR = paths.workspaces_db()


def list_workspaces(limit=20):
    """从 .xwsp 里读出 ObjectName（工作区名），返回 [(name, guid)]。"""
    import xml.etree.ElementTree as ET
    out = []
    for p in glob.glob(os.path.join(WS_DIR, '*.xwsp')):
        try:
            root = ET.parse(p).getroot()
        except Exception:
            continue
        name = ''
        for e in root.iter():
            if e.tag.split('}')[-1] == 'ObjectName':
                name = (e.text or '').strip()
                break
        if name:
            out.append((name, os.path.splitext(os.path.basename(p))[0]))
    out.sort()
    return out[:limit] if limit else out


def make(gwl_path, name, ws_name, ws_guid, out_path, camera=None, missing='stop'):
    t = open(TEMPLATE, encoding='utf-8-sig').read()
    orig_len = len(t)

    old_name = re.search(r'<ObjectName>(.*?)</ObjectName>', t).group(1)
    t = t.replace('<ObjectName>%s</ObjectName>' % old_name,
                  '<ObjectName>%s</ObjectName>' % name, 1)

    # WorktableWorkspace 引用：GUID 与名字
    m = re.search(r'<Reference>\s*<Guid>([0-9a-fA-F-]+)</Guid>\s*'
                  r'<TypeId>WorktableWorkspace</TypeId>\s*'
                  r'<ObjectName>(.*?)</ObjectName>', t, re.S)
    if not m:
        raise SystemExit('模板里没找到 WorktableWorkspace 引用')
    t = t[:m.start()] + m.group(0).replace(m.group(1), ws_guid).replace(m.group(2), ws_name) + t[m.end():]

    # BaseWorkspaceName
    t = re.sub(r'<BaseWorkspaceName>[^<]*</BaseWorkspaceName>',
               '<BaseWorkspaceName>%s</BaseWorkspaceName>' % ws_guid, t, count=1)

    # 缺耗材时的行为：厂商脚本里两种取值都有
    #   SkipWithoutWarning(21) / StopWithError(4)
    # 我们默认 **StopWithError** —— 名字对不上就报错，别静默跳过整段实验
    enum = 'StopWithError' if missing != 'skip' else 'SkipWithoutWarning'
    t, n_sub = re.subn(r'<HandleMissingLabwareOptionEnum>[^<]*</HandleMissingLabwareOptionEnum>',
                       '<HandleMissingLabwareOptionEnum>%s</HandleMissingLabwareOptionEnum>' % enum, t)

    # 引用的 gwl（用切片替换，避免路径里的反斜杠被当成正则转义）
    m_file = re.search(r'(<FileReference>\s*<File>)([^<]*)(</File>)', t, re.S)
    if not m_file:
        raise SystemExit('模板里没找到 FileReference')
    t = t[:m_file.start()] + m_file.group(1) + gwl_path + m_file.group(3) + t[m_file.end():]

    if camera:
        pos, look, up = camera
        def block(tag, vals):
            return ('<%s><d2p1:_x>%s</d2p1:_x><d2p1:_y>%s</d2p1:_y>'
                    '<d2p1:_z>%s</d2p1:_z></%s>' % (tag, vals[0], vals[1], vals[2], tag))
        # 相机是 HTML 转义后存的，替换转义形式
        import html
        for tag, vals in (('vPos', pos), ('vLook', look), ('vUp', up)):
            m2 = re.search(r'&lt;%s[^&]*?&gt;.*?&lt;/%s&gt;' % (tag, tag), t, re.S)
            if m2:
                t = t[:m2.start()] + html.escape(block(tag, vals), quote=False) + t[m2.end():]

    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or '.', exist_ok=True)
    with open(out_path, 'w', encoding='utf-8-sig', newline='\n') as fh:
        fh.write(t)
    return orig_len, len(t)


def verify(out_path, name, ws_name, ws_guid, gwl_path):
    """读回来核对：解析器能读、替换项都生效、语句结构还在。"""
    import xscr_info
    d = xscr_info.parse(out_path)
    problems = []
    if d['name'] != name:
        problems.append('脚本名 %r != %r' % (d['name'], name))
    if ws_guid[:8] not in (d['workspace_guid'] or ''):
        problems.append('BaseWorkspaceName=%r' % (d['workspace_guid'],))
    if ws_name not in (d['workspaces'] or [''])[0]:
        problems.append('工作区引用=%s' % (d['workspaces'],))
    if os.path.basename(d['gwl'] or '') != os.path.basename(gwl_path):
        problems.append('引用 gwl=%r' % (d['gwl'],))
    if not any('LoadWorklist' in s for s in d['statements']):
        problems.append('没有 LoadWorklist 语句')
    return d, problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('gwl', nargs='?', default='')
    ap.add_argument('--name', default='LabscriptAI Demo')
    ap.add_argument('--deck', default=os.path.join(HERE, 'out', 'wt_full.json'),
                    help='从这棵装配树推导工作区（默认 out/wt_full.json）')
    ap.add_argument('--workspace', default='',
                    help='工作区名；留空=取装配树里记的那个')
    ap.add_argument('--guid', default='', help='工作区 GUID；留空=取装配树里记的那个')
    ap.add_argument('--out', default='')
    ap.add_argument('--missing-labware', default='stop', choices=['stop', 'skip'],
                    help='工作单引用了台面上没有的耗材时：stop=报错停止（默认），skip=静默跳过')
    ap.add_argument('--list-workspaces', action='store_true')
    a = ap.parse_args()

    if a.list_workspaces:
        for name, guid in list_workspaces():
            print('%-40s %s' % (name[:40], guid))
        return 0
    if not a.gwl:
        print('要指定一个 .gwl（或 --list-workspaces 看看能绑哪些工作区）')
        return 2
    if not os.path.exists(a.gwl):
        print('找不到 %s' % a.gwl)
        return 2
    ws_name, ws_guid = a.workspace, a.guid
    if (not ws_name or not ws_guid) and os.path.exists(a.deck):
        meta = (json.load(open(a.deck, encoding='utf-8')).get('meta') or {})
        ws_name = ws_name or (meta.get('workspace_name') or '')
        if not ws_guid:
            wf = meta.get('workspace_file') or ''
            ws_guid = os.path.splitext(os.path.basename(wf))[0] or ''
        print('工作区 : 取自 %s -> %s (%s)'
              % (os.path.basename(a.deck), ws_name or '?', (ws_guid or '?')[:8]))
    ws_name = ws_name or '20260129_GUVwxl-Copy 1'
    ws_guid = ws_guid or '4094aecb-2036-4666-980d-f795c90044c5'

    out = a.out or (os.path.splitext(a.gwl)[0] + '.xscr')
    gwl_abs = os.path.abspath(a.gwl)
    l0, l1 = make(gwl_abs, a.name, ws_name, ws_guid, out, missing=a.missing_labware)
    print('模板 : %s' % os.path.relpath(TEMPLATE, HERE))
    print('输出 : %s（%d -> %d 字节）' % (out, l0, l1))
    d, problems = verify(out, a.name, ws_name, ws_guid, gwl_abs)
    print('读回 : 脚本名=%s 工作区=%s' % (d['name'], (d['workspaces'] or ['-'])[0]))
    print('       gwl=%s' % d['gwl'])
    print('       语句 %d 条，相机 %s' % (len(d['statements']),
                                       '有' if d['camera'] else '无'))
    import re as _re
    mm = _re.search(r'<HandleMissingLabwareOptionEnum>([^<]*)<', open(out, encoding='utf-8-sig').read())
    print('       缺耗材时 = %s' % (mm.group(1) if mm else '?'))
    if problems:
        print('校验失败：')
        for p in problems:
            print('   ✗ %s' % p)
        return 1
    print('校验 : 通过（结构保留、替换生效）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
