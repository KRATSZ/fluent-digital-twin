# -*- coding: utf-8 -*-
"""一条命令重建全部产物并跑完全部回归。

    python tools/run_all.py                # 重建场景/轨迹 + 跑测试
    python tools/run_all.py --shots        # 额外用无头 Edge 截图（需要能起本地 http）
    python tools/run_all.py --meshes       # 连网格也重解（26s，一般不需要）
    python tools/run_all.py --x0 106.0     # 覆盖手臂静姿态落位（默认 0 -> 用实测归零 X
                                           #   557.3 / liha 277.5 / cga 940.5）

输出的每一条都带"通过/失败 + 关键数字"，失败会以非 0 退出。
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
from core import paths  # noqa: E402

PY = sys.executable


def run(cmd, cwd=None, quiet=True):
    t0 = time.time()
    r = subprocess.run(cmd, cwd=cwd or HERE, capture_output=True, text=True,
                       encoding='utf-8', errors='replace')
    dt = time.time() - t0
    out = (r.stdout or '') + (r.stderr or '')
    return r.returncode, out, dt


def tail(out, n=3):
    lines = [l for l in (out or '').splitlines() if l.strip()]
    return lines[-n:] if lines else []


def step(name, cmd, note=''):
    rc, out, dt = run(cmd)
    ok = rc == 0
    print('%-42s %s  %5.1fs  %s' % (name, 'OK  ' if ok else 'FAIL', dt, note))
    if not ok:
        for l in tail(out, 6):
            print('      | %s' % l)
    return ok, out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--shots', action='store_true')
    ap.add_argument('--meshes', action='store_true')
    ap.add_argument('--x0', type=float, default=0.0)
    a = ap.parse_args()

    results = []
    print('=' * 100)
    print('0) 外部依赖体检（换机器最先看这个）')
    results.append(step('外部依赖（软件数据是否都在）', [PY, 'tools/check_deps.py']))

    print('=' * 100)
    print('1) 数据层')
    if a.meshes:
        results.append(step('xmsh 全解 (317)',
                            [PY, 'servers/fluent-mcp/core/xmsh.py', 'all', 'assets/meshes', '--obj']))
        results.append(step('x3d 全解 (11 模块)',
                            [PY, 'servers/fluent-mcp/core/x3d.py', 'all', 'assets/modules']))
    results.append(step('装配树 auto -> out/wt_tree.json（当前工作区）',
                        [PY, 'servers/fluent-mcp/core/worktable.py', 'auto', 'out/wt_tree.json']))
    # 演示用台面是**指定工作区**，不是 auto 挑出来的那个。
    # 以前 wt_full.json 是手工生成的，于是"从零重建"会缺文件（第二十九轮发现）。
    WS = paths.workspaces_db(must_exist=False)   # 环境变量 FLUENT_WORKSPACES
    demo_ws = os.path.join(WS, '5508f783-2f47-4d9d-b4f0-d8b1d8604c3f.xwsp')   # 1080_RGA_MCA96Gripper_FCA
    if os.path.exists(demo_ws):
        results.append(step('装配树 指定台面 -> out/wt_full.json',
                            [PY, 'servers/fluent-mcp/core/worktable.py', demo_ws, 'out/wt_full.json']))
    else:
        # 没有那台机器时退回 auto，但明确记一笔
        results.append(step('装配树 指定台面缺失，退回 auto -> out/wt_full.json',
                            [PY, 'servers/fluent-mcp/core/worktable.py', 'auto', 'out/wt_full.json']))
    gv_ws = os.path.join(WS, '4094aecb-2036-4666-980d-f795c90044c5.xwsp')      # 20260129_GUVwxl-Copy 1
    if os.path.exists(gv_ws):
        results.append(step('装配树 对照台面 -> out/wt_gv.json',
                            [PY, 'servers/fluent-mcp/core/worktable.py', gv_ws, 'out/wt_gv.json']))

    print('=' * 100)
    print('2) 场景 + 轨迹')
    # 材质色：场景生成器要读这份表；不先生成的话，从零重建后所有颜色会**无声退回默认灰**
    results.append(step('网格材质色 (xmsh -> mesh_colors.json)',
                        [PY, 'tools/mesh_colors.py', '--all', '--json', 'out/mesh_colors.json']))
    results.append(step('台面场景 (wt_full -> scene_deck)',
                        [PY, 'tools/scene_from_tree.py', 'out/wt_full.json', 'out/scene_deck.json',
                         '--hide', 'Front Wall,Production Cart,Plexiglas']))
    meta = paths.meta_dir()      # 环境变量 FLUENT_META
    # Tecan 现代 X3D 本身就是**台面坐标系**（Z 向上、X 沿台面、Y 进深），
    # 用 --axis asis 原样导出。以前这里写 --axis yup，把三条臂绕 X 翻倒 90°：
    # 水平龙门横梁竖起来、竖直 Z 杆平着穿出机箱前缘（docs/31 实测）。
    results.append(step('手臂场景 MCA96', [PY, 'tools/x3d_quick.py',
                        meta + r'\Mca96\Mca96.x3d', '--out', 'out/sc_arm_yup.json', '--axis', 'asis']))
    results.append(step('手臂场景 LiHa (8 通道)', [PY, 'tools/x3d_quick.py',
                        meta + r'\Liha\LiHaVx.x3d', '--out', 'out/sc_liha.json', '--axis', 'asis']))
    results.append(step('手臂场景 CGA (夹爪)', [PY, 'tools/x3d_quick.py',
                        meta + r'\Cga\CgaVx.x3d', '--out', 'out/sc_cga.json', '--axis', 'asis']))
    # 三条臂沿 X 的静姿态落位：实测归零静止 X（MCA384:1=557.3 / FCA:1=277.5 / RGA:1=940.5）
    x0 = a.x0 or 557.3
    results.append(step('端到端 NL -> gwl -> 轨迹 + 场景',
                        [PY, 'tools/nl2anim.py',
                         '源板每孔 250 \u00b5L，从 QC_96 Well Flat 取 100 \u00b5L 到 '
                         'QC_96 Well Flat_2 的 A1:H1，8 通道，每次换枪头',
                         '--x0', str(x0), '--liha-x', '277.5', '--cga-x', '940.5']))

    print('=' * 100)
    print('3) 回归')
    checks = [
        ('端到端 (解析/展开/validate/gwl/轨迹)', [PY, 'tools/test_pipeline.py']),
        ('语言层 8 用例', [PY, 'tools/test_nl.py']),
        ('语言层护栏（默认值必出声 / 拒绝可自证）',
         [PY, 'tools/test_nl_guardrails.py']),
        ('GWL 格式一致性', [PY, 'tools/check_gwl_conformance.py']),
        ('渲染器自检', [PY, 'tools/test_render.py']),
        ('网格解码验收', [PY, 'probe/fixmesh_verify.py']),
        ('型号判定体检', [PY, 'tools/check_types.py']),
        ('网格尺寸逐轴比对', [PY, 'tools/check_bounds.py', 'out/wt_full.json']),
        ('场景带材质色(run_all 断言)', [PY, 'tools/check_scene_colors.py', 'out/scene_nl.json']),
        ('GWL 读取（厂商样例）', [PY, 'tools/test_gwl_read.py']),
        ('GWL 厂商方言（legacy10/CRLF/R 记录，逐字段）',
         [PY, 'tools/test_gwl_vendor_dialect.py']),
        ('上游夹具完整性（commit+sha256，离线）',
         [PY, 'tools/fetch_vendor_refs.py', '--check']),
        ('原厂名 -> 本机台面 映射层', [PY, 'tools/test_vendor_map.py']),
        ('管位容积（网格几何 -> tube_capacity.json，防漂移）',
         [PY, 'tools/tube_capacity.py', '--check']),
        ('GWL 索引方言输出', [PY, 'tools/test_gwl_dialect.py']),
        ('脚本 .xscr 生成（结构等价）', [PY, 'tools/test_xscr.py']),
        ('自然语言模板库（9 条）', [PY, 'tools/nl_template.py', 'lint']),
        ('状态卫生（重复构建一致性）', [PY, 'tools/test_determinism.py']),
        ('MCP 场景工具（新管线）', [PY, 'tools/test_mcp_preview.py']),
        ('工具链 CLI 冒烟（21 项）', [PY, 'tools/test_tool_clis.py']),
        ('CSV -> GWL 复现软件产物', [PY, 'tools/test_csv2gwl.py']),
        ('检查器 fail-closed（退化输入）', [PY, 'tools/test_checker_failclosed.py']),
        ('用户 URL 端到端（one_shot 打印的那行）', [PY, 'tools/test_user_url.py']),
        ('文档里的命令都能跑', [PY, 'tools/check_doc_commands.py']),
        ('文档里的数字没漂', [PY, 'tools/check_doc_numbers.py']),
        ('安装脚本体检 (-CheckOnly)', ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass',
                                        '-File', 'install.ps1', '-CheckOnly', '-SkipDeps']),
        ('设备直连脚本（Mca384*）', [PY, 'tools/make_xscr_devices.py', '--self-test']),

        ('浏览器端（无头 Edge 断言）', [PY, 'tools/test_viewer.py']),
        ('一站式入口（一句话出全套产物）', [PY, 'tools/test_one_shot.py']),
        ('FluentControl 桥接离线自检', [PY, 'tools/test_fluent_bridge.py']),
        # 顺序很重要：这个文件由上面那条用例产生；以前它排在前面，靠 out/ 里的**残留文件**才"通过"
        ('GWL 语法（按解析器报错文案）', [PY, 'tools/check_gwl_grammar.py',
                                          'out/_smoke_oneshot_index.gwl']),
        ('三臂速度限值（每轴 |Δ|×fps / v_max <= 1.05）', [PY, 'tools/check_motion_speed.py']),
        ('动画几何（吸头是否落在耗材内）', [PY, 'tools/check_animation.py']),
        ('动画路径（是否穿过其它耗材）', [PY, 'tools/check_collisions.py']),
        # MuJoCo 刚体碰撞门禁：整条臂 / 被搬的板 / 夹爪 / 枪头盒 / 机箱外壳，逐帧读接触
        ('刚体穿模（MuJoCo 逐帧接触）', [PY, 'tools/check_mujoco.py']),
        # 冒烟用小尺寸；要交付图单独跑 tools/make_views.py（默认 900x560 / ss2）
        ('整机四视图（渲染冒烟）', [PY, 'tools/make_views.py', '--tag', 'machine_smoke',
                                  '--w', '420', '--h', '260', '--ss', '1', '--limit', '2']),
        ('验收清单（本机侧）', [PY, 'tools/acceptance.py']),
    ]
    outs = {}
    for name, cmd in checks:
        ok, out = step(name, cmd)
        results.append(ok)
        outs[name] = out

    if a.shots:
        print('=' * 100)
        print('4) 浏览器截图（无头 Edge）')
        edge = paths.edge_path(must_exist=False)     # 环境变量 MSEDGE_PATH
        if not edge:
            print('  跳过：找不到 msedge.exe（设 MSEDGE_PATH 指过去即可启用）')
        else:
            srv = subprocess.Popen([PY, 'tools/serve_web.py', '8791', '--no-open'],
                                   cwd=HERE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(2.5)
            try:
                for fr in (0, 84):
                    shot = os.path.join(HERE, 'out', 'shot_f%d.png' % fr)
                    url = ('http://127.0.0.1:8791/web/viewer.html?scene=../out/scene_nl.json'
                           '&timeline=../out/timeline_nl.json&frame=%d' % fr)
                    rc, out, dt = run([edge, '--headless=new', '--disable-gpu',
                                       '--enable-unsafe-swiftshader', '--hide-scrollbars',
                                       '--window-size=1500,900', '--virtual-time-budget=15000',
                                       '--screenshot=' + shot, url])
                    ok = rc == 0 and os.path.exists(shot)
                    results.append(ok)
                    print('%-42s %s  %5.1fs  %s' % ('浏览器第 %d 帧' % fr,
                                                    'OK  ' if ok else 'FAIL', dt, shot))
            finally:
                srv.terminate()

    print('=' * 100)
    good = sum(1 for r in results if r)
    print('总计 %d/%d 通过' % (good, len(results)))
    # 关键数字
    for key, pat in (('端到端 (解析/展开/validate/gwl/轨迹)', 'passed'),
                     ('语言层 8 用例', 'passed'),
                     ('GWL 格式一致性', '通过'),
                     ('型号判定体检', '贴合'),
                     ('网格尺寸逐轴比对', 'axis deviation <=    2%')):
        for line in (outs.get(key) or '').splitlines():
            if pat in line:
                print('  %-34s %s' % (key, line.strip()))
                break
    return 0 if good == len(results) else 1


if __name__ == '__main__':
    sys.exit(main())
