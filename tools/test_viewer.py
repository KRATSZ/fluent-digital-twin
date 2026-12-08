# -*- coding: utf-8 -*-
"""浏览器端回归：用无头 Edge 读 viewer.html 的 `?selftest=1` 摘要并断言。

为什么需要它：`web/viewer.html` 以前只有"截图看起来对"，上一轮改场景加载器时出现过**白屏**
（节点数显示 "—"），是靠人眼看出来的。这里把关键状态变成可断言的数字：

    ok / nodes / tris / meshErrors / arms / armsSplit / fingers / frames / events / moves / animated

用法:
    python tools/test_viewer.py           # 台面+三臂场景 与 纯台面场景 各跑一次
    python tools/test_viewer.py --keep    # 保留临时 port 与日志
"""
from __future__ import annotations

import argparse
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
from core import paths  # noqa: E402

PY = sys.executable


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


def find_edge():
    """定位 msedge.exe：环境变量 MSEDGE_PATH → 注册表 → 常见安装位。

    找不到不报错（本门禁对"没有浏览器的机器"是**跳过**而不是失败）。
    """
    return paths.edge_path(must_exist=False) or None


def dump_dom(edge, url, budget_ms=60000):
    """把渲染后的页面内容取回来（供 parse_selftest 解析）。

    第 4 轮：Edge 138 的 `--dump-dom` **任何页面都返回 0 字节**（退出码 0、无 stderr），
    门禁因此全线"没拿到 selftest 摘要"，而页面本身是好的（Playwright 渲染正常：
    1975 节点 / 186 帧）。所以优先走 Playwright（用已安装的 msedge），失败再退回旧路径。
    """
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        sync_playwright = None
    if sync_playwright is not None:
        try:
            with sync_playwright() as pw:
                br = pw.chromium.launch(channel='msedge', headless=True,
                                        args=['--disable-gpu', '--enable-unsafe-swiftshader'])
                try:
                    pg = br.new_page()
                    pg.goto(url, wait_until='load', timeout=budget_ms + 60000)
                    pg.wait_for_timeout(min(budget_ms, 25000))
                    return pg.content()
                finally:
                    br.close()
        except Exception as e:
            sys.stderr.write('playwright 取页失败，退回 Edge dump-dom：%s\n' % str(e)[:120])

    # 配置目录也放项目里：C 盘满的时候 Edge 连 profile 都建不出来（静默 0 字节）
    _base = os.path.join(HERE, 'out', '_viewer')
    os.makedirs(_base, exist_ok=True)
    prof = tempfile.mkdtemp(prefix='edge_selftest_', dir=_base)
    cmd = [edge, '--headless=new', '--disable-gpu', '--enable-unsafe-swiftshader',
           '--no-first-run', '--disable-extensions', '--user-data-dir=' + prof,
           '--virtual-time-budget=%d' % budget_ms, '--dump-dom', url]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace',
                           timeout=budget_ms / 1000.0 + 60)
        return r.stdout or ''
    except subprocess.TimeoutExpired:
        return '__TIMEOUT__'


def parse_selftest(dom):
    m = re.search(r'<pre id="selftest"[^>]*>(.*?)</pre>', dom, re.S)
    if not m:
        return None
    txt = m.group(1)
    txt = txt.replace('&quot;', '"').replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>')
    try:
        return json.loads(txt)
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--keep', action='store_true')
    a = ap.parse_args()

    edge = find_edge()
    if edge is None:
        print('跳过：找不到 msedge.exe（设 MSEDGE_PATH 指过去即可启用本门禁）')
        return 0
    need = [os.path.join(HERE, 'out', 'scene_nl.json'),
            os.path.join(HERE, 'out', 'timeline_nl.json'),
            os.path.join(HERE, 'out', 'scene_deck.json')]
    missing = [p for p in need if not os.path.exists(p)]
    if missing:
        print('缺少产物（先跑 tools/run_all.py）：%s' % missing)
        return 2

    port = free_port()
    srv = subprocess.Popen([PY, os.path.join(HERE, 'tools', 'serve_web.py'), str(port), '--no-open'],
                           cwd=HERE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(2.5)
    rows, ok = [], True
    try:
        cases = [
            ('三臂场景', 'scene=../out/scene_nl.json&timeline=../out/timeline_nl.json',
             dict(arms=3, needFrames=True)),
            ('纯台面场景', 'scene=../out/scene_deck.json', dict(arms=0, needFrames=False)),
            ('带 focus 参数', 'scene=../out/scene_nl.json&timeline=../out/timeline_nl.json&focus=cga:head',
             dict(arms=3, needFrames=True)),
        ]
        for name, query, exp in cases:
            url = 'http://127.0.0.1:%d/web/viewer.html?%s&selftest=1' % (port, query)
            # 无头 Edge 在机器忙时会慢或**部分网格没加载完**（1907 个 part 走 24 并发）。
            # 这类抖动重试两次；只有连续三次都失败才算真失败。
            s = None
            note = ''
            for attempt in (1, 2, 3):
                dom = dump_dom(edge, url)
                if dom == '__TIMEOUT__':
                    note = '无头浏览器超时（第 %d 次）' % attempt
                    continue
                cand = parse_selftest(dom)
                if cand is None:
                    note = '没拿到 selftest 摘要（页面可能白屏/报错）'
                    continue
                if cand.get('meshErrors') or not cand.get('nodes'):
                    note = '部分网格未加载（meshErrors=%s nodes=%s，第 %d 次）' % (
                        cand.get('meshErrors'), cand.get('nodes'), attempt)
                    s = cand          # 留作第二次仍失败时的证据
                    continue
                s = cand
                note = ''
                break
            if s is None:
                rows.append((name, False, note))
                ok = False
                continue
            if note and (s.get('meshErrors') or not s.get('nodes')):
                rows.append((name, False, note))
                ok = False
                continue
            problems = []
            if not s.get('ok'):
                problems.append('ok=false')
            if s.get('meshErrors'):
                problems.append('meshErrors=%s' % s['meshErrors'])
            if not s.get('nodes'):
                problems.append('nodes=0')
            if not s.get('tris'):
                problems.append('tris=0')
            if s.get('arms') and len(s['arms']) != exp['arms']:
                problems.append('arms=%d 期望 %d' % (len(s['arms']), exp['arms']))
            if not s.get('arms') and exp['arms']:
                problems.append('没有手臂分组')
            if exp['needFrames'] and not s.get('frames'):
                problems.append('frames=0')
            if not s.get('box'):
                problems.append('包围盒为空')
            # ---- Task3 parity：把「渲染对齐」的三条钉死，改回去就红 ----
            if s.get('wpf'):
                if abs(float(s.get('fovHorizDeg') or 0) - 75.0) > 1e-9:
                    problems.append('水平 FOV 不是 75°（%s）' % s.get('fovHorizDeg'))
                if s.get('toneMapping') not in (0, '0'):
                    problems.append('toneMapping 不是 NoToneMapping（%s）' % s.get('toneMapping'))
                lights = s.get('lights') or {}
                if lights.get('AmbientLight'):
                    problems.append('不该有环境光（%s）' % lights)
                n_dir = sum(v for k, v in lights.items() if k != 'AmbientLight')
                if n_dir != 1:
                    problems.append('光源数不是 1（%s）' % lights)
                if s.get('shadowMap'):
                    problems.append('阴影贴图不该开')
                if abs(float(s.get('near') or 0) - 100) > 1e-6 or abs(float(s.get('far') or 0) - 15000) > 1e-6:
                    problems.append('near/far 不是 100/15000（%s/%s）' % (s.get('near'), s.get('far')))
                if not s.get('shell'):
                    problems.append('真实外壳没加载（web/shell/Myrius1080.bin）')
            rows.append((name, not problems,
                         'nodes=%s tris=%s arms=%s split=%s frames=%s moves=%s %s'
                         % (s.get('nodes'), s.get('tris'), len(s.get('arms') or []),
                            s.get('armsSplit'), s.get('frames'), s.get('moves'),
                            '; '.join(problems))))
            ok = ok and not problems

        # 时间轴是否真的驱动了手臂：换帧必须让**画面**发生变化（像素判据，不依赖 JS 内省）
        import tempfile as _tf
        def shot(fr):
            img = os.path.join(_tf.gettempdir(), 'vw_f%d.png' % fr)
            url = ('http://127.0.0.1:%d/web/viewer.html?scene=../out/scene_nl.json'
                   '&timeline=../out/timeline_nl.json&frame=%d' % (port, fr))
            # 第 4 轮：Edge 138 的 --screenshot / --dump-dom 都退化成 0 字节，
            # 门禁会误报"画面没有变化"。改用 Playwright 驱动同一个 msedge。
            try:
                from playwright.sync_api import sync_playwright as _sp
                with _sp() as _pw:
                    _br = _pw.chromium.launch(channel='msedge', headless=True,
                                              args=['--disable-gpu',
                                                    '--enable-unsafe-swiftshader'])
                    try:
                        _pg = _br.new_page(viewport={'width': 1280, 'height': 720})
                        _pg.goto(url, wait_until='load', timeout=120000)
                        _pg.wait_for_timeout(12000)
                        _pg.screenshot(path=img)
                        return img
                    finally:
                        _br.close()
            except Exception as _e:
                sys.stderr.write('playwright 截图失败，退回 Edge：%s\n' % str(_e)[:120])
            _sd = os.path.join(HERE, 'out', '_viewer')
            os.makedirs(_sd, exist_ok=True)
            prof = _tf.mkdtemp(prefix='edge_shot_', dir=_sd)
            cmd = [edge, '--headless=new', '--disable-gpu', '--enable-unsafe-swiftshader',
                   '--hide-scrollbars', '--user-data-dir=' + prof, '--window-size=900,600',
                   '--virtual-time-budget=45000', '--screenshot=' + img, url]
            try:
                subprocess.run(cmd, capture_output=True, timeout=120)
            except subprocess.TimeoutExpired:
                return None
            return img if os.path.exists(img) else None

        from PIL import Image
        import numpy as _np
        i0, i1 = shot(0), shot(70)
        if not i0 or not i1:
            rows.append(('时间轴驱动手臂', False, '截图失败 %s %s' % (i0, i1)))
            ok = False
        else:
            a0 = _np.asarray(Image.open(i0).convert('RGB')).astype(int)
            a1 = _np.asarray(Image.open(i1).convert('RGB')).astype(int)
            if a0.shape != a1.shape:
                rows.append(('时间轴驱动手臂', False, '尺寸不同'))
                ok = False
            else:
                n = int((_np.abs(a0 - a1).sum(axis=2) > 8).sum())
                good = n > 500
                rows.append(('时间轴驱动手臂', good,
                             '帧 0 与帧 70 画面差异 %d 像素' % n))
                ok = ok and good

    finally:
        srv.terminate()
        if a.keep:
            print('保留 port=%d' % port)

    print('%-16s %-6s %s' % ('case', 'verdict', 'detail'))
    print('-' * 96)
    for name, good, detail in rows:
        print('%-16s %-6s %s' % (name, 'PASS' if good else 'FAIL', detail))
    print('-' * 96)
    print('verdict: %s' % ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
