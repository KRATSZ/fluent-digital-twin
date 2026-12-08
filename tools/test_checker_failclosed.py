# -*- coding: utf-8 -*-
"""检查器必须 **fail-closed**：退化输入要判失败，不能"看着通过"。

起因（第 107/108 轮）：`color_parity` 的面板掩码判据写错，样本恒为空，
它却输出 `TV = 0.5` 这种合理数字；`check_gwl_grammar` 对**空工作单**报"语法 PASS"；
`check_gwl_conformance` 把 SKIP（方言认不出）算成通过。都是"输入退化 → 静默通过"。

本回归给每个检查器喂退化输入，要求它**返回非 0**。

用法: python tools/test_checker_failclosed.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
DEG = os.path.join(HERE, 'out', '_degenerate')


def prep():
    os.makedirs(DEG, exist_ok=True)
    open(os.path.join(DEG, 'empty.gwl'), 'w', encoding='utf-8').write('')
    open(os.path.join(DEG, 'comment_only.gwl'), 'w', encoding='utf-8').write('C;hi\n')
    json.dump({'meta': {}, 'meshes': {}, 'nodes': []},
              open(os.path.join(DEG, 'empty_scene.json'), 'w', encoding='utf-8'))


CASES = [
    ('check_gwl_grammar 空文件', ['tools/check_gwl_grammar.py', 'out/_degenerate/empty.gwl']),
    ('check_gwl_grammar 只有注释', ['tools/check_gwl_grammar.py',
                                    'out/_degenerate/comment_only.gwl']),
    ('check_gwl_conformance 空文件', ['tools/check_gwl_conformance.py',
                                      'out/_degenerate/empty.gwl']),
    ('check_scene_colors 空场景', ['tools/check_scene_colors.py',
                                   'out/_degenerate/empty_scene.json']),
    ('check_artifacts 空工作单', ['tools/check_artifacts.py',
                                 'out/_degenerate/empty.gwl']),
    ('check_bounds 空树', ['tools/check_bounds.py', 'out/_degenerate/empty_scene.json']),
    ('check_types 空树', ['tools/check_types.py', 'out/_degenerate/empty_scene.json']),
]


def main():
    prep()
    ok = True
    for name, argv in CASES:
        r = subprocess.run([PY] + [os.path.join(HERE, a) if i == 0 else a
                                   for i, a in enumerate(argv)],
                           cwd=HERE, capture_output=True, text=True,
                           encoding='utf-8', errors='replace', timeout=300)
        good = r.returncode != 0
        print('%-30s %s  退出码 %d' % (name, 'PASS(fail-closed)' if good else 'FAIL(静默通过)',
                                       r.returncode))
        ok = ok and good
    print('verdict: %s' % ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
