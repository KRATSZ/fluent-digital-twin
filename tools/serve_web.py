# -*- coding: utf-8 -*-
"""Serve the project directory so web/viewer.html can fetch scenes and meshes.

usage:  python tools/serve_web.py [port] [--no-open]
then open the printed URL.

默认场景 `out/scene_nl.json` 是 `tools/nl2anim.py` 用**原厂台面/网格**生成的，
没跑过 run_all、或者这台机器上根本没有原厂数据（`assets/` 为空）时它就不存在。
那种情况下自动回落到 `out/scene_demo_min.json`（`tools/make_demo_scene.py` 生成，
只用 `core/labware.py` 的尺寸表 + 自造代理几何，不碰原厂文件），
**并在启动日志里写清为什么换了场景** —— 不做静默替换。
"""
import functools
import http.server
import os
import socketserver
import sys
import threading
import webbrowser

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 以前指向 out/scene_deck_arm.json —— **没有任何工具生成这个文件**，
# 照 README 打开就是白屏。改成 nl2anim 会生成、且带手臂与时间轴的那份。
DEFAULT_SCENE = "out/scene_nl.json"
# 没有原厂数据时的兜底场景（tools/make_demo_scene.py 生成，不依赖 assets/）
FALLBACK_SCENE = "out/scene_demo_min.json"
FALLBACK_HINT = ("（它由 tools/make_demo_scene.py 生成：只用 core/labware.py 的尺寸表 + "
                 "自造代理几何，不依赖原厂数据；有 FluentControl 时先跑 "
                 "python tools\\extract_assets.py 再跑 python tools\\run_all.py 就能看真实台面）")


def pick_scene():
    """-> (scene 相对路径, 回落原因 or None)。

    回落**不是静默**的：调用方必须把原因打到启动日志里。
    """
    have_default = os.path.exists(os.path.join(ROOT, DEFAULT_SCENE))
    if have_default:
        return DEFAULT_SCENE, None
    if os.path.exists(os.path.join(ROOT, FALLBACK_SCENE)):
        why = ("%s 不存在（还没跑 tools/run_all.py，或者这台机器没有原厂数据 assets/）"
               "→ 自动回落到 %s%s" % (DEFAULT_SCENE, FALLBACK_SCENE, FALLBACK_HINT))
        return FALLBACK_SCENE, why
    why = ("%s 和兜底的 %s 都不存在 → 先跑 python tools\\make_demo_scene.py"
           "（不需要原厂数据），或 python tools\\run_all.py（需要 assets/）"
           % (DEFAULT_SCENE, FALLBACK_SCENE))
    return DEFAULT_SCENE, why


def main():
    port = 8791
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    if args:
        port = int(args[0])
    scene0, _why0 = pick_scene()
    tl0 = scene0.replace('scene_', 'timeline_')
    entry = "/web/viewer.html?scene=../%s" % scene0
    if os.path.exists(os.path.join(ROOT, tl0)):
        entry += "&timeline=../%s" % tl0

    class _RootRedirect(http.server.SimpleHTTPRequestHandler):
        """根路径直接进查看器：新 clone 的仓库 out/ 是空的，给目录列表等于给白屏。"""

        def do_GET(self):                                     # noqa: N802
            if self.path in ('/', '/index.html'):
                self.send_response(302)
                self.send_header('Location', entry)
                self.end_headers()
                return
            super().do_GET()

        def log_message(self, *a, **k):
            return

    handler = functools.partial(_RootRedirect, directory=ROOT)
    # 必须是多线程：一个场景要拉 1900+ 个网格文件，单线程 TCPServer 会把请求全排队，
    # 浏览器侧并发取就会超时（表现为 selftest 里 meshErrors>0 的偶发失败）
    class _Server(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True
        # 浏览器端一次要拉 1900+ 个 .bin（viewer 用 12 路并发）。TCPServer 默认
        # request_queue_size=5，积压队列一满新连接会被直接拒（ERR_CONNECTION_REFUSED），
        # 表现为 console 里成片的网络错误（重试后多能成功，但噪声很大）。
        request_queue_size = 128

    scene, fallback_why = pick_scene()
    if fallback_why:
        print("!! " + fallback_why)

    with _Server(("127.0.0.1", port), handler) as srv:
        url = ("http://127.0.0.1:%d/web/viewer.html?scene=../%s" % (port, scene))
        # 顺带把时间轴也带上，否则打开只有静止场景
        tl = scene.replace('scene_', 'timeline_')
        if os.path.exists(os.path.join(ROOT, tl)):
            url += "&timeline=../%s" % tl
        else:
            print("!! 时间轴 %s 不存在 → 打开后只有静止场景（没有手臂动作）" % tl)
        print("root : %s" % ROOT)
        print("scene: %s%s" % (scene, "（兜底演示场景）" if fallback_why else ""))
        print("open : %s" % url)
        if '--no-open' not in sys.argv:
            threading.Timer(0.6, lambda: webbrowser.open(url)).start()
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            print("\nstopped")
    return 0


if __name__ == '__main__':
    sys.exit(main())
