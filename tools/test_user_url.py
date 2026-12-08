# -*- coding: utf-8 -*-
"""最后一段：`one_shot` 打印的那个 URL，真的能在浏览器里打开并动起来吗？

`test_one_shot` 只检查文件是否生成，`test_viewer` 用的是自己写死的场景路径 ——
**两者之间那一环（打印出来的 URL 是否可用）没人验过**。如果 `one_shot` 打印了错的路径，
用户看到的是白屏，而我们所有门禁都是绿的。

本测试：
  1. 跑 `one_shot` 拿一行 URL
  2. 起服务，按那行 URL 打开无头 Edge，读 `?selftest=1` 摘要
  3. 断言 frames > 0、nodes > 0、meshErrors == 0

用法: python tools/test_user_url.py
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
sys.path.insert(0, os.path.join(HERE, 'tools'))

TAG = '_url_test'
TEXT = '源板每孔 300 µL，从 QC_96 Well Flat 取 100 µL 到 QC_96 Well Flat_2 的 A1:H1，8 通道'


def main():
    import test_viewer as TV

    r = subprocess.run([PY, os.path.join(HERE, 'tools', 'one_shot.py'), TEXT, '--tag', TAG],
                       cwd=HERE, capture_output=True, text=True, encoding='utf-8', errors='replace')
    out = r.stdout or ''
    m = re.search(r'(http://127\.0\.0\.1:\d+/web/viewer\.html\?[^\s]+)', out)
    if not m:
        print('one_shot 没有打印 URL（退出码 %d）' % r.returncode)
        print((out or r.stderr or '')[-300:])
        return 1
    url = m.group(1)
    # 打印出来的端口是默认 8791；测试里换成自己的临时端口，其余路径保持原样
    path = url.split('/', 3)[3] if url.count('/') >= 3 else ''
    port = TV.free_port()
    real = 'http://127.0.0.1:%d/%s' % (port, path)
    print('打印的 URL : %s' % url)
    print('实际测试   : %s' % real)

    srv = subprocess.Popen([PY, os.path.join(HERE, 'tools', 'serve_web.py'), str(port), '--no-open'],
                           cwd=HERE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(2.5)
    ok = True
    try:
        edge = TV.find_edge()
        dom = TV.dump_dom(edge, real + ('&' if '?' in real else '?') + 'selftest=1')
        if dom == '__TIMEOUT__':
            print('%-26s FAIL  页面超时（白屏？）' % 'URL 可打开')
            return 1
        s = TV.parse_selftest(dom) or {}
        frames, nodes, errs = s.get('frames'), s.get('nodes'), s.get('meshErrors')
        good = bool(frames) and bool(nodes) and not errs
        print('%-26s %s  frames=%s nodes=%s meshErrors=%s'
              % ('URL 能打开并出动画', 'PASS' if good else 'FAIL', frames, nodes, errs))
        ok = ok and good
    finally:
        srv.terminate()
        try:
            srv.wait(timeout=5)
        except Exception:
            srv.kill()

    # 第二段：`serve_web.py` 打印的默认 URL（README 让用户直接开的那条）也要能用。
    # 第 115 轮发现它指向一个**没有任何工具生成**的文件，照 README 走是白屏。
    try:
        sys.path.insert(0, os.path.join(HERE, 'tools'))
        import serve_web as SW
        dflt = os.path.join(SW.ROOT, SW.DEFAULT_SCENE)
        good = os.path.exists(dflt)
        print('%-26s %s  %s' % ('默认场景文件存在', 'PASS' if good else 'FAIL', SW.DEFAULT_SCENE))
        ok = ok and good
        if not good:
            return 1
        port2 = TV.free_port()
        srv2 = subprocess.Popen([PY, os.path.join(HERE, 'tools', 'serve_web.py'), str(port2),
                                 '--no-open'], cwd=HERE, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
        time.sleep(2.5)
        try:
            q = SW.DEFAULT_SCENE.replace('out/', '../out/')
            tl2 = q.replace('scene_', 'timeline_')
            u2 = 'http://127.0.0.1:%d/web/viewer.html?scene=%s' % (port2, q)
            if os.path.exists(os.path.join(SW.ROOT, SW.DEFAULT_SCENE.replace('scene_', 'timeline_'))):
                u2 += '&timeline=' + tl2
            dom2 = TV.dump_dom(TV.find_edge(), u2 + '&selftest=1')
            s2 = TV.parse_selftest(dom2) if dom2 != '__TIMEOUT__' else None
            good2 = bool(s2) and bool(s2.get('frames')) and not s2.get('meshErrors')
            print('%-26s %s  frames=%s meshErrors=%s'
                  % ('默认 URL 能打开', 'PASS' if good2 else 'FAIL',
                     (s2 or {}).get('frames'), (s2 or {}).get('meshErrors')))
            ok = ok and good2
        finally:
            srv2.terminate()
            try:
                srv2.wait(timeout=5)
            except Exception:
                srv2.kill()
    finally:
        pass

    print('verdict: %s' % ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
