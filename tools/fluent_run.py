# -*- coding: utf-8 -*-
"""兼容入口：一句中文 -> FluentControl 载体方法 -> 运行 -> 审计回读。

实际实现已收敛到 tools/fluent_bridge/。示例：

    python tools\fluent_run.py "从 300ml SBS[001] 取 25 µL 到 96 Deep Well 2mL U bottom[001] 的 A1，1 通道"

默认 profile 来自 tools/fluent_bridge/profiles.json，默认模式为仿真；加 --mode real 切真机，
加 --dry-run 只预览工作单，加 --help 查看全部参数。
"""
from __future__ import annotations

import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from fluent_bridge.cli import main  # noqa: E402

if __name__ == '__main__':
    raise SystemExit(main())
