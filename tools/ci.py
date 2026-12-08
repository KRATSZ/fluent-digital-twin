# -*- coding: utf-8 -*-
"""旧的总门禁入口，现已**改为转发** `tools/run_all.py`。

历史原因：这个脚本原本自己拼一套检查（资产存在性 / 9 个单元套 / demo 四例 / 产物生成），
其中：
  - 资产检查等的是 `assets/meshes_bin`、`assets/meshes_lod`（已按用户要求删除）
  - demo 检查等的是旧场景格式（`scene["timeline"]`），而动画已改走 `core/stage.py`

所以它长期是红的，红久了就没人看了 —— 这正是"两套实现并行、只有一套更新"的后果。
现在唯一的总门禁是 `tools/run_all.py`（从零重建也能全绿）。保留这个文件名只为兼容习惯。

    python tools/ci.py            # 等价于 python tools/run_all.py
    python tools/ci.py --shots    # 参数原样转发
"""
from __future__ import annotations

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def main(argv=None):
    print('tools/ci.py 已改为转发 tools/run_all.py（旧检查已失效，见文件头说明）\n')
    cmd = [sys.executable, os.path.join(HERE, 'run_all.py')] + list(argv or [])
    return subprocess.run(cmd, cwd=ROOT).returncode


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
