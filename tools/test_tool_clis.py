# -*- coding: utf-8 -*-
"""工具链 CLI 冒烟：每个命令行工具至少能被调用、`--help` 能出、关键路径能跑完。

为什么需要：本项目多次出现过**参数名写错、步骤顺序错、路径拼接错**这类问题，
它们不影响核心库，只影响"用起来的那一层"，而且往往要等真跑才发现：

  · `protocol2anim` 里 `a.linha_x` 拼错（第一次运行直接 AttributeError）
  · `one_shot` 的"套用相机"写在场景生成之前（永远不执行）
  · `make_views` 默认取了不含手臂的场景
  · `scene_camera` 的 `--from-xscr` 路径分不清相对/绝对

判据很轻：`--help` 退出码 0 + 若干只读调用退出码 0。**不产生副作用**（写操作一律指向临时目录）。

用法: python tools/test_tool_clis.py
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable

# (标签, 参数, 说明)  —— 全部只读或写临时目录
CLIS = [
    ('nl2gwl', ['--help'], '自然语言 -> gwl'),
    ('nl2anim', ['--help'], '自然语言 -> 动画'),
    ('nl_template', ['list'], '模板列表'),
    ('nl_template', ['lint'], '模板 lint'),
    ('one_shot', ['--help'], '一站式入口'),
    ('protocol2anim', ['--help'], 'IR -> 动画'),
    ('gwl_dialect', ['--help'], '方言转换'),
    ('rack_map', ['--top', '3'], '机架编号候选'),
    ('xscr_info', ['--cameras', '--limit', '3'], '脚本信息'),
    ('xscr_info', ['tests/fixtures/refs/vendor_script_loadworklist.xscr'], '单个脚本详情'),
    ('instrument_config', ['--map', '--device', 'MCA'], '模块映射'),
    ('liquidclass_info', ['Water Free Single'], '液体类别参数'),
    ('clean_out', ['--help'], '产物清理'),
    ('make_views', ['--help'], '多视图'),
    ('scene_camera', ['--help'], '场景相机'),
    ('check_animation', ['--json'], '动画几何'),
    ('check_collisions', ['--top', '3'], '路径碰撞'),
    ('check_bounds', ['out/wt_full.json'], '尺寸逐轴'),
    ('acceptance', ['--help'], '验收清单'),
    ('check_artifacts', ['--auto'], '三件产物一致性'),
    ('csv2gwl', ['--help'], 'CSV -> GWL'),
    ('texture_palette', ['--grep', 'SIAT'], '贴图调色板'),
    ('make_xscr_devices', ['--self-test'], '设备直连脚本'),
    ('xscr2anim', ['tests/fixtures/refs/vendor_script_devices.xscr', '--list'],
     '脚本 -> 语句列表'),
    ('gwl2anim', ['tests/fixtures/refs/vendor_SOP03_loaded.gwl', '--tag', '_g2a',
                  '--map', '8=QC_96 Well Flat,10=QC_96 Well Flat_2,9=QC_96 Well Flat'],
     '已有 gwl -> 动画'),
]

# 需要真实产物才跑得动的，产物不存在就跳过
NEEDS_OUT = {'out/wt_full.json': True}


def main():
    missing = [p for p in NEEDS_OUT if not os.path.exists(os.path.join(HERE, p))]
    rows, ok = [], True
    for name, args, desc in CLIS:
        if missing and name in ('check_animation', 'check_collisions', 'check_bounds',
                                'xscr_info'):
            rows.append((name, 'SKIP', '缺少 %s' % missing))
            continue
        cmd = [PY, os.path.join(HERE, 'tools', name + '.py')] + args
        r = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True,
                           encoding='utf-8', errors='replace', timeout=300)
        good = r.returncode == 0
        detail = '' if good else (r.stderr or r.stdout or '').strip().splitlines()[-1:] or ['']
        rows.append((name, 'PASS' if good else 'FAIL', desc if good else str(detail)[:90]))
        ok = ok and good

    # scene_camera 的写路径：拷一份场景到临时目录再改，不碰真实产物
    src = os.path.join(HERE, 'out', 'scene_deck.json')
    fx = os.path.join(HERE, 'tests', 'fixtures', 'refs', 'vendor_script_loadworklist.xscr')
    if os.path.exists(src) and os.path.exists(fx):
        tmp = os.path.join(tempfile.mkdtemp(prefix='sc_'), 'scene.json')
        shutil.copy(src, tmp)
        r1 = subprocess.run([PY, os.path.join(HERE, 'tools', 'scene_camera.py'), tmp,
                             '--from-xscr', fx], cwd=HERE, capture_output=True, text=True,
                            encoding='utf-8', errors='replace')
        r2 = subprocess.run([PY, os.path.join(HERE, 'tools', 'scene_camera.py'), tmp, '--clear'],
                            cwd=HERE, capture_output=True, text=True, encoding='utf-8',
                            errors='replace')
        good = r1.returncode == 0 and r2.returncode == 0
        rows.append(('scene_camera(写)', 'PASS' if good else 'FAIL',
                     '写入相机 + 清除' if good else (r1.stderr or r2.stderr or '')[-90:]))
        ok = ok and good
        shutil.rmtree(os.path.dirname(tmp), ignore_errors=True)
    else:
        rows.append(('scene_camera(写)', 'SKIP', '缺场景或夹具'))

    print('%-20s %-6s %s' % ('tool', 'verdict', '说明'))
    print('-' * 84)
    for name, verdict, detail in rows:
        print('%-20s %-6s %s' % (name, verdict, detail))
    print('-' * 84)
    n_pass = sum(1 for _, v, _ in rows if v == 'PASS')
    n_fail = sum(1 for _, v, _ in rows if v == 'FAIL')
    print('%d 通过 / %d 失败 / %d 跳过' % (n_pass, n_fail, len(rows) - n_pass - n_fail))
    print('verdict: %s' % ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
