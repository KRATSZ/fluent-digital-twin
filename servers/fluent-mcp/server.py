#!/usr/bin/env python3
"""LabscriptAI-fluent 本地服务。

只依赖 Python 标准库（http.server），不装任何 web 框架。

    python server.py [--port 8787] [--no-browser]

端点：
    GET  /                     浏览器预览界面
    GET  /app.js /vendor/*     前端静态资源
    GET  /assets/meshes_bin/*  网格二进制
    GET  /api/scene            当前场景 JSON（供 Three.js）
    GET  /api/protocol         当前协议 IR
    POST /api/protocol         替换当前协议 IR（并重新校验 + 重建场景）
    POST /api/validate         校验一份 IR
    POST /api/emit_gwl         生成 .gwl，返回文本内容
    POST /api/load             从文件路径载入协议（支持工作列表 / 脚本 XML）
    GET  /api/health           健康检查
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))          # 仓库根（按 __file__ 推算）
VIEWER = os.path.join(ROOT, "viewer")
ASSETS = os.path.join(ROOT, "assets")
OUT = os.path.join(ROOT, "out")
PROTOCOLS = os.path.join(ROOT, "protocols")

sys.path.insert(0, HERE)

from core import formats, labware as lw, meshbin, paths, scene as scenebuilder, worklist
from core.ir import Protocol, ValidationReport
from core.validate import validate, format_report

MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".bin": "application/octet-stream",
    ".ico": "image/x-icon",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".svg": "image/svg+xml",
}

# ---------------- 全局状态 ----------------
STATE: Dict[str, Any] = {
    "protocol": None,
    "scene": None,
    "scene_path": "",
    "report": None,
    "source": "",
    "lock": threading.Lock(),
}


def _run_pipeline(protocol: Protocol):
    """统一走 core/pipeline.run（内部调 tools/protocol2anim.py）。"""
    from core import pipeline
    tl, info = pipeline.run(protocol, OUT, tag="srv")
    if tl is None:
        print(info, file=sys.stderr)
        return None, ""
    return tl, info


def refresh(protocol: Protocol, source: str = "") -> None:
    with STATE["lock"]:
        STATE["protocol"] = protocol
        STATE["source"] = source
        STATE["report"] = validate(protocol)
        STATE["scene"], STATE["scene_path"] = _run_pipeline(protocol)
        _dump("protocol.json", protocol.to_dict())
        _dump("validation.json", STATE["report"].to_dict())
        if STATE["scene"] is not None:
            _dump("timeline.json", STATE["scene"])


def _dump(name: str, data: Any) -> None:
    try:
        os.makedirs(OUT, exist_ok=True)
        with open(os.path.join(OUT, name), "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
    except Exception:
        pass


def load_default() -> None:
    cand = os.path.join(PROTOCOLS, "serial_dilution_4step.json")
    if os.path.exists(cand):
        with open(cand, "r", encoding="utf-8") as fh:
            refresh(Protocol.from_dict(json.load(fh)), cand)
        print(f"[init] 已载入默认协议: {cand}")
        return
    # 退而求其次：从真实工作列表反推（目录来自环境变量 FLUENT_AUDITTRAIL）
    real = os.path.join(paths.audittrail_dir(must_exist=False),
                        "SOP03_WHT_2026-03-26_16-16-09-660.gwl")
    if os.path.exists(real):
        p, fmt = formats.load_protocol(real)
        refresh(p, real)
        print(f"[init] 已从真实工作列表载入: {real} ({fmt})")


# ---------------- HTTP ----------------
class Handler(BaseHTTPRequestHandler):
    server_version = "LabscriptAI-fluent/0.1"

    def log_message(self, fmt, *args):
        if "--verbose" in sys.argv:
            sys.stderr.write("[http] " + (fmt % args) + "\n")

    # ---- 工具 ----
    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except BrokenPipeError:
            pass

    def _json(self, obj: Any, code: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send(code, body, MIME[".json"])

    def _err(self, code: int, msg: str) -> None:
        self._json({"ok": False, "error": msg}, code)

    def _file(self, path: str) -> None:
        if not os.path.isfile(path):
            self._err(404, "not found: " + os.path.basename(path))
            return
        ext = os.path.splitext(path)[1].lower()
        with open(path, "rb") as fh:
            body = fh.read()
        self._send(200, body, MIME.get(ext, "application/octet-stream"))

    def _body(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n > 0 else b""

    def _safe_join(self, base: str, rel: str) -> Optional[str]:
        rel = rel.replace("\\", "/").lstrip("/")
        if ".." in rel.split("/"):
            return None
        p = os.path.abspath(os.path.join(base, rel))
        if not p.startswith(os.path.abspath(base)):
            return None
        return p

    # ---- 路由 ----
    def do_GET(self):
        try:
            path = self.path.split("?")[0]
            if path == "/" or path == "/index.html":
                self._file(os.path.join(VIEWER, "index.html"))
                return
            if path == "/solo" or path == "/solo.html":
                self._file(os.path.join(VIEWER, "solo.html"))
                return
            if path == "/api/health":
                self._json({"ok": True, "time": time.strftime("%H:%M:%S"),
                            "has_protocol": STATE["protocol"] is not None})
                return
            if path == "/api/scene":
                if STATE["scene"] is None:
                    self._err(503, "场景尚未就绪")
                else:
                    self._json(STATE["scene"])
                return
            if path == "/api/protocol":
                if STATE["protocol"] is None:
                    self._err(503, "协议尚未就绪")
                else:
                    self._json(STATE["protocol"].to_dict())
                return
            if path == "/api/validation":
                if STATE["report"] is None:
                    self._err(503, "尚未校验")
                else:
                    r = STATE["report"]
                    self._json({**r.to_dict(), "text": format_report(r, limit=50)})
                return
            if path == "/api/labware":
                self._json({k: {
                    "kind": v.kind, "rows": v.rows, "cols": v.cols,
                    "width": v.width, "depth": v.depth, "height": v.height,
                    "capacity_ul": v.capacity_ul, "max_volume_ul": v.max_volume_ul,
                } for k, v in lw.CATALOG.items()})
                return

            # 静态
            for prefix, base in (("/vendor/", os.path.join(VIEWER, "vendor")),
                                 ("/assets/", ASSETS),
                                 ("/out/", OUT)):
                if path.startswith(prefix):
                    rel = path[len(prefix):]
                    p = self._safe_join(base, rel)
                    if p is None:
                        self._err(403, "forbidden")
                    else:
                        self._file(p)
                    return
            # viewer 根下的 js
            if path.endswith(".js") or path.endswith(".css"):
                p = self._safe_join(VIEWER, path)
                if p:
                    self._file(p)
                    return
            self._err(404, "not found")
        except Exception:
            traceback.print_exc()
            self._err(500, "internal error")

    def do_POST(self):
        try:
            path = self.path.split("?")[0]
            raw = self._body()

            if path == "/api/validate":
                data = json.loads(raw.decode("utf-8") or "{}")
                p = (Protocol.from_dict(data) if "steps" in data
                     else (STATE["protocol"] if STATE["protocol"] else None))
                if p is None:
                    self._err(400, "没有可校验的协议")
                    return
                r = validate(p)
                self._json({**r.to_dict(), "text": format_report(r, limit=50)})
                return

            if path == "/api/protocol":
                data = json.loads(raw.decode("utf-8") or "{}")
                p = Protocol.from_dict(data)
                refresh(p, STATE.get("source", ""))
                r = STATE["report"]
                self._json({"ok": r.ok, "validation": r.to_dict(),
                            "scene": STATE["scene"]})
                return

            if path == "/api/emit_gwl":
                data = json.loads(raw.decode("utf-8") or "{}")
                p = (Protocol.from_dict(data) if data.get("steps")
                     else STATE["protocol"])
                if p is None:
                    self._err(400, "没有可导出的协议")
                    return
                r = validate(p)
                if not r.ok:
                    self._json({"ok": False, "error": "校验未通过，拒绝导出",
                                "validation": r.to_dict(),
                                "text": format_report(r)}, 422)
                    return
                lines = worklist.emit_records(
                    p,
                    liquid_class=data.get("liquid_class", ""),
                    use_position_numbers=bool(data.get("use_position_numbers", False)),
                )
                text = "\n".join(lines) + "\n"
                out_name = data.get("filename") or (p.name.replace(" ", "_") + ".gwl")
                out_path = os.path.join(OUT, out_name)
                os.makedirs(OUT, exist_ok=True)
                with open(out_path, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(text)
                self._json({"ok": True, "path": out_path, "lines": len(lines),
                            "text": text})
                return

            if path == "/api/load":
                data = json.loads(raw.decode("utf-8") or "{}")
                src = data.get("path", "")
                if not src or not os.path.exists(src):
                    self._err(400, "文件不存在: " + str(src))
                    return
                p, fmt = formats.load_protocol(src)
                refresh(p, src)
                self._json({"ok": True, "format": fmt, "source": src,
                            "summary": p.summary(),
                            "validation": STATE["report"].to_dict()})
                return

            self._err(404, "not found")
        except Exception as e:
            traceback.print_exc()
            self._err(500, f"{type(e).__name__}: {e}")


def main(argv=None):
    ap = argparse.ArgumentParser(description="LabscriptAI-fluent 本地服务")
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args(argv)

    load_default()

    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    url = f"http://{a.host}:{a.port}/"
    print("=" * 60)
    print("  LabscriptAI-fluent")
    print("=" * 60)
    print(f"  预览地址: {url}")
    print(f"  协议来源: {STATE.get('source') or '(内置)'}")
    if STATE.get("report"):
        print("  " + format_report(STATE["report"]).replace("\n", "\n  "))
    print("  Ctrl+C 停止")
    print("=" * 60)

    if not a.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()

    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[stop] 已停止")
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()


