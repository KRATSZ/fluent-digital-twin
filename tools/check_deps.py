# -*- coding: utf-8 -*-
"""外部依赖体检：这份工具依赖的软件数据是否都在。

换台机器 / 重装软件之后最先要跑的就是它 —— 缺什么直接说清，而不是等某个门禁
在几百行输出之后报一个费解的错。

检查项（都来自 FluentControl 本体的安装与数据目录）：

    meta/*.x3d            手臂与整机模型
    Worktable/Meshes/*.xmsh    耗材网格
    Worktable/Workspaces/*.xwsp  台面摆位
    Worktable/Textures/*.xtx     贴图（可选）
    LiquidClasses/*.xlqc    液体类别（移液速度公式）
    Worklists/*.gwl         现存工作单
    system.config           仪器配置
    AuditTrail/*.csv        审计日志（可选，用于对照证据）

用法:
    python tools/check_deps.py            # 全量
    python tools/check_deps.py --quiet    # 只报失败项
"""
from __future__ import annotations

import argparse
import glob
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'servers', 'fluent-mcp'))
from core import paths                       # noqa: E402

# 依赖体检工具：目录缺失是「要报告的结果」，不是「要中止的错误」，所以一律 must_exist=False
PROGRAM_DATA = paths.vx_root(must_exist=False)
TECAN_X86 = os.path.dirname(paths.meta_dir(must_exist=False))

# (标签, 是否必需, glob, 说明)
CHECKS = [
    ('整机/手臂模型', True, os.path.join(TECAN_X86, 'meta', '**', '*.x3d'),
     'Myrius1080.x3d + Mca96/Liha/Cga 等'),
    ('耗材网格', True, os.path.join(PROGRAM_DATA, 'DataBase', 'SystemSpecific',
                                'Worktable', 'Meshes', '*.xmsh'), '每份含多个 Mesh3D 部件'),
    ('台面摆位', True, os.path.join(PROGRAM_DATA, 'DataBase', 'SystemSpecific',
                                'Worktable', 'Workspaces', '*.xwsp'), 'DataContract XML'),
    ('站点/连接器', False, os.path.join(PROGRAM_DATA, 'DataBase', 'SystemSpecific',
                                  'Worktable', 'Sites', '*.xsit'), '摆位求值要用'),
    ('耗材定义', False, os.path.join(PROGRAM_DATA, 'DataBase', 'SystemSpecific',
                                 'Worktable', 'Components', '*.xcmp'), '外形/网格引用'),
    ('贴图', False, os.path.join(PROGRAM_DATA, 'DataBase', 'SystemSpecific',
                              'Worktable', 'Textures', '*.xtx'), '2D 线稿，非 3D 材质'),
    ('液体类别', True, os.path.join(PROGRAM_DATA, 'DataBase', 'SystemSpecific',
                                'LiquidClasses', '*.xlqc'), '吸排速度公式在这里'),
    ('仪器配置', True, os.path.join(PROGRAM_DATA, 'InstrumentInformation',
                                'InstrumentConfiguration', 'system.config'), '模块/轴/DiTi 速度'),
    ('现存工作单', False, os.path.join(PROGRAM_DATA, 'Worklists', '*.gwl'), '参考样本'),
    ('脚本', False, os.path.join(PROGRAM_DATA, 'DataBase', '**', '*.xscr'), '方法/相机/语句'),
    ('审计日志', False, os.path.join(PROGRAM_DATA, 'AuditTrail', '*.csv'),
     '对照证据（如"某文件被 LoadWorklist 执行过"）'),
]


PY_MODULES = [('numpy', 'numpy'), ('PIL', 'Pillow')]


def check_python_modules():
    """只打印**缺失的 pip 包名**（空格分隔），给 install.ps1 直接 install 用。

    第 120 轮：install.ps1 一直是这么调用的，而我第 112 轮重写本脚本时把输出改成了
    中文数据体检 -> 它把"项目"当成包名去 pip install，直接报 Invalid requirement。
    """
    import importlib
    missing = []
    for mod, pkg in PY_MODULES:
        try:
            importlib.import_module(mod)
        except Exception:
            missing.append(pkg)
    print(' '.join(missing))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--quiet', action='store_true', help='只打印失败项')
    ap.add_argument('--python', action='store_true',
                    help='只检查 Python 依赖并打印缺失的包名（给安装脚本用）')
    a = ap.parse_args()
    if a.python:
        check_python_modules()
        return 0

    ok = True
    rows = []
    for label, required, pattern, note in CHECKS:
        n = len(glob.glob(pattern, recursive=True))
        good = n > 0 or not required
        rows.append((label, n, required, good, note))
        if required and n == 0:
            ok = False

    if not a.quiet:
        print('%-14s %-6s %-6s %s' % ('项目', '数量', '必需', '说明'))
        print('-' * 78)
    for label, n, required, good, note in rows:
        if a.quiet and good:
            continue
        mark = 'OK  ' if good else '缺！'
        print('%-14s %-6d %-6s %s  %s' % (label, n, '是' if required else '否', mark, note))

    missing = [r[0] for r in rows if not r[3]]
    if missing:
        print('\n缺少必需数据：%s' % '、'.join(missing))
        print('这些都在 FluentControl 的安装目录与 %s 下；换机器时要一并具备。' % PROGRAM_DATA)
    print('\nverdict: %s' % ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
