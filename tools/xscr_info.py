# -*- coding: utf-8 -*-
"""读软件自己的脚本（`.xscr`）并打印里面可用的信息。

`.xscr` 是 XML（`sd:VxData` 根，dataStoreVersion=4），不是二进制。里面存着：

    Reference/WorktableWorkspace      这个脚本跑在哪个工作区（GUID + 名字）
    Reference/LiquidClass             用到的液体类别
    FileReference                     引用的 .gwl 文件
    Properties/VxWorkspaceData/BaseWorkspaceName   工作区 GUID
    Properties/VxWorkspaceData/CameraView          **工作台 3D 视图的相机**
        vPos  : 相机位置（mm，与我们的场景同一坐标系）
        vLook : 视线方向（单位向量）
        vUp   : 上方向
    Commands/ScriptGroup/Objects      语句列表（Object Type="…LoadWorklistStatementDataV4" 等）

用法:
    python tools/xscr_info.py                # 扫全部脚本，按工作区汇总
    python tools/xscr_info.py <file.xscr>    # 看单条
    python tools/xscr_info.py --cameras      # 只列相机
"""
from __future__ import annotations

import argparse
import glob
import html
import os
import re
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
from core import paths  # noqa: E402

#: 环境变量 FLUENT_VX_DB（默认值见 core/paths.py）
ROOT = paths.vx_db()


def parse(path):
    t = open(path, encoding="utf-8-sig", errors="replace").read()
    out = {"file": os.path.basename(path), "size": len(t)}

    def first(tag):
        m = re.search(r"<%s>(.*?)</%s>" % (tag, tag), t, re.S)
        return html.unescape(m.group(1)).strip() if m else ""

    out["name"] = first("ObjectName")
    out["comment"] = first("Comment")
    out["workspace_guid"] = first("BaseWorkspaceName")

    # Reference 块：工作区 / 液体类别
    refs = re.findall(r"<Reference>\s*<Guid>(.*?)</Guid>\s*<TypeId>(.*?)</TypeId>"
                      r"\s*<ObjectName>(.*?)</ObjectName>", t, re.S)
    out["refs"] = [(g.strip(), ty.strip(), html.unescape(nm).strip()) for g, ty, nm in refs]
    out["workspaces"] = [nm for _g, ty, nm in out["refs"] if ty == "WorktableWorkspace"]
    out["liquid_classes"] = [nm for _g, ty, nm in out["refs"] if ty == "LiquidClass"]

    fr = re.search(r"<FileReference>\s*<File>(.*?)</File>", t, re.S)
    out["gwl"] = html.unescape(fr.group(1)).strip() if fr else ""

    # 相机
    m = re.search(r"<CameraView>(.*?)</CameraView>", t, re.S)
    out["camera"] = None
    if m:
        cam = html.unescape(m.group(1))
        def xyz(tag):
            mm = re.search(r"<%s[^>]*>(.*?)</%s>" % (tag, tag), cam, re.S)
            if not mm:
                return None
            d = {k: float(v) for k, v in
                 re.findall(r"<d2p1:_([xyz])>([-\d.eE]+)</d2p1:_\1>", mm.group(1))}
            return [d.get("x"), d.get("y"), d.get("z")]
        out["camera"] = {"pos": xyz("vPos"), "look": xyz("vLook"), "up": xyz("vUp")}

    # 语句类型
    types = re.findall(r'<Object Type="([^"]+)"', t)
    out["statements"] = types
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('file', nargs='?', default='')
    ap.add_argument('--cameras', action='store_true')
    ap.add_argument('--limit', type=int, default=0)
    a = ap.parse_args()

    files = [a.file] if a.file else sorted(
        glob.glob(os.path.join(ROOT, '**', '*.xscr'), recursive=True),
        key=os.path.getmtime, reverse=True)
    if not files:
        print('没找到 .xscr')
        return 2

    if a.file:
        d = parse(files[0])
        print('文件      : %s (%d 字节)' % (d['file'], d['size']))
        print('脚本名    : %s  注释: %s' % (d['name'], d['comment'] or '-'))
        print('工作区    : %s (%s)' % (', '.join(d['workspaces']) or '-', d['workspace_guid'][:8]))
        print('液体类别  : %s' % (', '.join(d['liquid_classes']) or '-'))
        print('引用 gwl  : %s' % (d['gwl'] or '-'))
        if d['camera']:
            c = d['camera']
            print('相机 vPos : %s' % c['pos'])
            print('相机 vLook: %s   vUp: %s' % (c['look'], c['up']))
        print('语句 %d 条：' % len(d['statements']))
        for t in d['statements']:
            print('   %s' % t.split('.')[-1])
        return 0

    rows = [parse(f) for f in files]
    if a.limit:
        rows = rows[:a.limit]
    if a.cameras:
        print('%-16s %-34s %-40s' % ('脚本', '工作区', '相机 vPos（mm）'))
        print('-' * 94)
        for d in rows:
            c = d['camera'] or {}
            print('%-16s %-34s %s' % (d['name'][:16], (d['workspaces'][0] if d['workspaces'] else '-')[:34],
                                      c.get('pos')))
        return 0

    ws = {}
    for d in rows:
        key = d['workspaces'][0] if d['workspaces'] else '(无)'
        ws.setdefault(key, []).append(d)
    print('共 %d 个脚本，涉及 %d 个工作区' % (len(rows), len(ws)))
    for k, ds in sorted(ws.items(), key=lambda kv: -len(kv[1]))[:15]:
        print('  %-36s %2d 个脚本' % (k[:36], len(ds)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
