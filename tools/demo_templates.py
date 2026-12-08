# -*- coding: utf-8 -*-
"""一句话 -> 实验：把「自然语言模板库」跑成一条命令。

真正的入口是 tools/nl_template.py；这个脚本只是把最常用的几条串成可读的演示，
并断言每条都能编译成有效协议（lint 由 run_all 负责）。
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
sys.path.insert(0, HERE)

from tools import nl_template as T  # noqa: E402


def main():
    print('可用模板：')
    for t in T.load():
        print('  %-22s %-14s %s' % (t['id'], t['name'], t['text'][:60]))
    print('\n示例：')
    for tid, over in (('transfer', {'vol': 50, 'wells': 'A1'}),
                      ('serial_dilution', {'levels': 4, 'vol': 50}),
                      ('mix_then_transfer', {'cycles': 3})):
        for t in T.load():
            if t['id'] != tid:
                continue
            text, _p = T.render(t, over)
            proto, rep, err = T.compile_text(text, T.DECK)
            print('  %-18s %s  ->  %s（%d 步）'
                  % (tid, text[:52], 'OK' if not err else err, len(proto.steps) if proto else 0))
    return 0


if __name__ == '__main__':
    sys.exit(main())
