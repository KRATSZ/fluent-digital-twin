# -*- coding: utf-8 -*-
"""协议 -> 时间轴 + 场景 的唯一入口（供 MCP / HTTP / demo 共用）。

历史包袱：`core/scene.py` 是早期的动画实现（单臂平移、只取第一个孔、依赖已删除的
assets/meshes_bin|meshes_lod）。现在动画统一走：

    IR -> core/stage.bind -> core/stage.build -> 时间轴
       -> tools/scene_from_tree.py -> 3D 场景 JSON

本模块只是把这套流程包成一个函数，避免每个入口各写一遍（之前就是因为各写一遍才跑偏）。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))   # core -> fluent-mcp -> servers -> 仓库根
TOOL = os.path.join(ROOT, 'tools', 'protocol2anim.py')
DEFAULT_TREE = os.path.join(ROOT, 'out', 'wt_full.json')


def run(protocol, out_dir, tree=None, tag='anim', **kw):
    """生成时间轴与场景，返回 (timeline dict | None, scene_path)。

    kw 透传给 tools/protocol2anim.py（arm / x0 / liha_x / cga_x / clearance / dip）。
    """
    os.makedirs(out_dir, exist_ok=True)
    ir_path = os.path.join(out_dir, '_pipeline_%s.json' % tag)
    with open(ir_path, 'w', encoding='utf-8') as fh:
        json.dump(protocol.to_dict(), fh, ensure_ascii=False, indent=1)
    cmd = [sys.executable, TOOL, ir_path,
           '--tree', tree or DEFAULT_TREE, '--out-dir', out_dir, '--tag', tag]
    for k, v in kw.items():
        if v is None:
            continue
        cmd += ['--%s' % k.replace('_', '-'), str(v)]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace')
    tl_path = os.path.join(out_dir, 'timeline_%s.json' % tag)
    sc_path = os.path.join(out_dir, 'scene_%s.json' % tag)
    if r.returncode != 0 or not os.path.exists(tl_path):
        return None, (r.stderr or r.stdout or '')[-600:]
    with open(tl_path, encoding='utf-8') as fh:
        return json.load(fh), sc_path
