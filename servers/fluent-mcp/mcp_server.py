#!/usr/bin/env python3
"""LabscriptAI-fluent · MCP 服务（stdio 传输）

把核心能力暴露成 4 个工具，供 Claude Code / Cursor / Codex 这类客户端调用：

    fluent_parse      高阶 spec（或自然语言拆出的结构化描述） -> 协议 IR + 校验
    fluent_validate   协议 IR -> 硬校验报告
    fluent_preview    协议 IR -> 3D 场景（写出 scene.json，返回预览地址）
    fluent_emit_gwl   协议 IR -> Tecan 工作列表（.gwl 文本）

传输：stdio，每行一个 JSON-RPC 2.0 消息（MCP 标准 stdio 传输）。

自测：
    python mcp_server.py --selftest
"""

from __future__ import annotations

import json
import os
import sys
import traceback
from typing import Any, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)

from core import formats, expand, labware as lw, scene as scenebuilder, worklist
from core.ir import Protocol
from core.validate import validate, format_report

OUT = os.path.join(ROOT, "out")
ASSETS = os.path.join(ROOT, "assets")
PROTOCOLS = os.path.join(ROOT, "protocols")

SERVER_NAME = "labscriptai-fluent"
SERVER_VERSION = "0.2.0"
PROTOCOL_VERSION = "2024-11-05"

# 当前协议（工具之间传递状态；也可由客户端每次完整传入）
_CURRENT: Dict[str, Any] = {"protocol": None}


# ============ 工具实现 ============
def _mesh_meta() -> Dict[str, Dict]:
    return scenebuilder.collect_mesh_meta(os.path.join(ASSETS, "meshes_bin"))


def tool_parse(args: Dict) -> Dict:
    """高阶 spec -> 协议 IR。"""
    spec = args.get("spec")
    if spec is None and args.get("path"):
        # 直接载入已有文件（工作列表或脚本 XML）
        path = args["path"]
        if not os.path.exists(path):
            return {"ok": False, "error": f"文件不存在: {path}"}
        p, fmt = formats.load_protocol(path)
        _CURRENT["protocol"] = p
        r = validate(p)
        return {"ok": r.ok, "format": fmt, "protocol": p.to_dict(),
                "validation": r.to_dict(), "text": format_report(r),
                "summary": p.summary()}

    if not isinstance(spec, dict):
        return {"ok": False, "error": "需要 spec（对象）或 path（已有文件路径）"}

    p = expand.build_protocol(spec)
    _CURRENT["protocol"] = p
    r = validate(p)
    return {"ok": r.ok, "protocol": p.to_dict(), "validation": r.to_dict(),
            "text": format_report(r), "summary": p.summary()}


def tool_validate(args: Dict) -> Dict:
    p = _protocol_from(args)
    if p is None:
        return {"ok": False, "error": "没有可校验的协议"}
    r = validate(p)
    return {"ok": r.ok, **r.to_dict(), "text": format_report(r, limit=80)}


def tool_preview(args: Dict) -> Dict:
    p = _protocol_from(args)
    if p is None:
        return {"ok": False, "error": "没有可预览的协议"}
    r = validate(p)
    if not r.ok and not args.get("force"):
        return {"ok": False,
                "error": "校验未通过，拒绝生成预览（可加 force=true 强制）",
                "validation": r.to_dict(), "text": format_report(r)}

    # 走**已验证的新管线**（core/stage + tools/scene_from_tree），不再用旧的 core/scene 播放器
    import subprocess
    os.makedirs(OUT, exist_ok=True)
    ir_path = os.path.join(OUT, "_mcp_protocol.json")
    with open(ir_path, "w", encoding="utf-8") as fh:
        json.dump(p.to_dict(), fh, ensure_ascii=False, indent=1)
    tree = args.get("deck_tree") or os.path.join(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))), "out", "wt_full.json")
    tool = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))), "tools", "protocol2anim.py")
    r = subprocess.run([sys.executable, tool, ir_path, "--tree", tree,
                        "--out-dir", OUT, "--tag", "mcp"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        return {"ok": False, "error": "动画生成失败", "log": (r.stderr or r.stdout)[-800:],
                "text": (r.stderr or r.stdout)[-800:]}
    tl_path = os.path.join(OUT, "timeline_mcp.json")
    sc_path = os.path.join(OUT, "scene_mcp.json")
    tl = json.load(open(tl_path, encoding="utf-8"))
    port = int(args.get("port") or 8791)
    url = (f"http://127.0.0.1:{port}/web/viewer.html?scene=../out/scene_mcp.json"
           f"&timeline=../out/timeline_mcp.json")
    return {
        "ok": True,
        "scene_path": sc_path,
        "timeline_path": tl_path,
        "viewer_url": url,
        "frames": len(tl["frames"]),
        "duration_s": round(len(tl["frames"]) / tl["fps"], 2),
        "events": len(tl["events"]),
        "moves": len(tl.get("moves") or []),
        "arm": (tl.get("meta") or {}).get("arm"),
        "note": "启动 tools/serve_web.py 后打开 viewer_url。",
        "text": (f"场景已生成：{len(tl['frames'])} 帧 / {len(tl['events'])} 个事件 / "
                 f"搬板 {len(tl.get('moves') or [])} 件\n预览地址：{url}"),
    }


def tool_emit_gwl(args: Dict) -> Dict:
    p = _protocol_from(args)
    if p is None:
        return {"ok": False, "error": "没有可导出的协议"}
    r = validate(p)
    if not r.ok and not args.get("force"):
        return {"ok": False,
                "error": "校验未通过，拒绝导出（可加 force=true 强制）",
                "validation": r.to_dict(), "text": format_report(r)}

    lines = worklist.emit_records(
        p,
        liquid_class=args.get("liquid_class") or "",
        use_position_numbers=bool(args.get("use_position_numbers") or False),
    )
    text = "\n".join(lines) + "\n"
    name = args.get("filename") or (p.name.replace(" ", "_") + ".gwl")
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, name)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return {
        "ok": True,
        "path": path,
        "lines": len(lines),
        "text": text,
        "warning": ("此 GWL 按 FluentControl 3.7 手册 p.386-388 生成，"
                    "但**尚未在软件中实际导入验证过**。"
                    "导入需要脚本里放 Load Worklist + Execute Worklist 两个命令。"),
    }


def _protocol_from(args: Dict) -> Optional[Protocol]:
    if isinstance(args.get("protocol"), dict):
        return Protocol.from_dict(args["protocol"])
    return _CURRENT.get("protocol")


# ============ 工具清单 ============
TOOLS: List[Dict[str, Any]] = [
    {
        "name": "fluent_parse",
        "description": (
            "把高阶实验描述解析成 FluentControl 协议 IR（JSON），并立刻做硬校验。\n"
            "支持的高阶操作：transfer（单次转移）、dilution_series（梯度稀释链）、"
            "dispense_series（分装）。会自动展开成 get_tips/aspirate/dispense/drop_tips，"
            "并管理枪头复用。\n"
            "也可以传 path 直接读取已有的 .gwl（工作列表）或脚本 XML。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "spec": {
                    "type": "object",
                    "description": "高阶实验描述",
                    "properties": {
                        "name": {"type": "string"},
                        "description": {"type": "string"},
                        "labware": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "label": {"type": "string"},
                                    "type": {"type": "string",
                                             "description": "耗材类型，如 96 Well Flat"},
                                    "slot": {"type": "integer"},
                                },
                                "required": ["label", "type"],
                            },
                        },
                        "tip_box": {"type": "string", "description": "枪头盒的 label"},
                        "waste": {"type": "string", "description": "废液位置 label"},
                        "initial_volume_ul": {
                            "type": "object",
                            "description": "{耗材label: 每孔初始体积µl}",
                        },
                        "operations": {"type": "array", "items": {"type": "object"}},
                    },
                    "required": ["labware", "operations"],
                },
                "path": {"type": "string", "description": "已有文件路径（.gwl / 脚本 XML）"},
            },
        },
    },
    {
        "name": "fluent_validate",
        "description": (
            "对协议 IR 做硬校验。检查：孔位是否存在、体积是否超孔容、枪头是否够用、"
            "源/目标是否都在台面上，另外跟踪液体守恒（吸多少排多少）。"
            "返回 ok / errors / warnings 明细。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "protocol": {"type": "object", "description": "协议 IR（省略则用上一次 parse 的结果）"},
            },
        },
    },
    {
        "name": "fluent_preview",
        "description": (
            "生成浏览器可看的 3D 预览场景。几何来自 FluentControl 软件本体"
            "（.xmsh 解码网格 + X3D 机械臂模型），不是手绘示意。"
            "返回预览地址、帧数、时长。校验不通过时默认拒绝生成。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "protocol": {"type": "object"},
                "port": {"type": "integer", "description": "本地服务端口，默认 8787"},
                "force": {"type": "boolean", "description": "校验失败也强制生成"},
            },
        },
    },
    {
        "name": "fluent_emit_gwl",
        "description": (
            "导出 Tecan 工作列表（.gwl），格式遵循 FluentControl 3.7 手册 p.386-388。"
            "生成的记录类型为 Aspirate(A) / Dispense(D) / Wash(W)。"
            "校验不通过时默认拒绝导出。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "protocol": {"type": "object"},
                "liquid_class": {"type": "string", "description": "如 Water Free Single"},
                "use_position_numbers": {
                    "type": "boolean",
                    "description": "用位置序号(1..N)代替孔名(A1)；默认用孔名",
                },
                "filename": {"type": "string"},
                "force": {"type": "boolean"},
            },
        },
    },
]

HANDLERS = {
    "fluent_parse": tool_parse,
    "fluent_validate": tool_validate,
    "fluent_preview": tool_preview,
    "fluent_emit_gwl": tool_emit_gwl,
}


# ============ JSON-RPC ============
def handle(msg: Dict) -> Optional[Dict]:
    method = msg.get("method")
    mid = msg.get("id")
    params = msg.get("params") or {}

    if method == "initialize":
        return _ok(mid, {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        })

    if method == "notifications/initialized" or method == "initialized":
        return None

    if method == "ping":
        return _ok(mid, {})

    if method == "tools/list":
        return _ok(mid, {"tools": TOOLS})

    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        fn = HANDLERS.get(name)
        if fn is None:
            return _err(mid, -32601, f"未知工具: {name}")
        try:
            result = fn(args)
        except Exception as e:
            tb = traceback.format_exc(limit=4)
            return _ok(mid, {
                "content": [{"type": "text", "text": f"工具执行异常: {type(e).__name__}: {e}\n{tb}"}],
                "isError": True,
            })
        text = result.get("text") or json.dumps(
            {k: v for k, v in result.items() if k not in ("protocol", "text")},
            ensure_ascii=False, indent=1)
        payload = {
            "content": [
                {"type": "text", "text": text},
                {"type": "text", "text": json.dumps(
                    {k: v for k, v in result.items() if k != "text"},
                    ensure_ascii=False, indent=1)},
            ],
            "isError": not bool(result.get("ok", True)),
        }
        return _ok(mid, payload)

    if mid is None:
        return None          # 通知类消息，不回
    return _err(mid, -32601, f"未知方法: {method}")


def _ok(mid, result) -> Dict:
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def _err(mid, code, message) -> Dict:
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


def serve() -> None:
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        try:
            resp = handle(msg)
        except Exception:
            traceback.print_exc(file=sys.stderr)
            continue
        if resp is not None:
            out.write(json.dumps(resp, ensure_ascii=False) + "\n")
            out.flush()


# ============ 自测 ============
def selftest() -> int:
    print("=" * 70)
    print("MCP 自测")
    print("=" * 70)

    print("\n[1] initialize")
    r = handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    print("  " + json.dumps(r["result"]["serverInfo"], ensure_ascii=False))
    assert r["result"]["protocolVersion"]

    print("\n[2] tools/list")
    r = handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    names = [t["name"] for t in r["result"]["tools"]]
    print(f"  {len(names)} 个工具: {names}")
    assert names == ["fluent_parse", "fluent_validate", "fluent_preview", "fluent_emit_gwl"]

    print("\n[3] fluent_parse（高阶 spec）")
    spec = {
        "name": "mcp demo",
        "labware": [
            {"label": "Tips", "type": "FCA, 1000ul", "slot": 1},
            {"label": "Src", "type": "96 Deep Well 2ml", "slot": 2},
            {"label": "Dst", "type": "96 Well Flat", "slot": 3},
            {"label": "Waste", "type": "FCA Thru Deck Waste Chute", "slot": 4},
        ],
        "tip_box": "Tips",
        "waste": "Waste",
        "initial_volume_ul": {"Src": 1500},
        "operations": [
            {"op": "transfer", "from": "Src", "to": "Dst",
             "wells": "A1:H1", "volume_ul": 100, "channels": 8},
        ],
    }
    r = handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                "params": {"name": "fluent_parse", "arguments": {"spec": spec}}})
    res = json.loads(r["result"]["content"][1]["text"])
    print("  " + r["result"]["content"][0]["text"].replace("\n", "\n  "))
    assert res["ok"], res
    print(f"  summary: {res['summary']}")

    print("\n[4] fluent_validate")
    r = handle({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                "params": {"name": "fluent_validate", "arguments": {}}})
    res = json.loads(r["result"]["content"][1]["text"])
    print(f"  ok={res['ok']} errors={res['error_count']} warnings={res['warning_count']}")
    assert res["ok"]

    print("\n[5] fluent_preview")
    r = handle({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                "params": {"name": "fluent_preview", "arguments": {}}})
    res = json.loads(r["result"]["content"][1]["text"])
    print(f"  ok={res['ok']} frames={res.get('frames')} dur={res.get('duration_s')}s")
    print(f"  viewer: {res.get('viewer_url')}")
    assert res["ok"] and res["frames"] > 0

    print("\n[6] fluent_emit_gwl")
    r = handle({"jsonrpc": "2.0", "id": 6, "method": "tools/call",
                "params": {"name": "fluent_emit_gwl",
                           "arguments": {"liquid_class": "Water Free Single"}}})
    gwl_text = r["result"]["content"][0]["text"]
    res = json.loads(r["result"]["content"][1]["text"])
    print(f"  ok={res['ok']} lines={res['lines']}  path={res['path']}")
    print("  前 4 行：")
    for l in gwl_text.splitlines()[:4]:
        print("   " + l)
    assert res["ok"]

    print("\n[7] 拒绝未通过校验的导出")
    bad = dict(spec)
    bad["operations"] = [{"op": "transfer", "from": "Src", "to": "Dst",
                          "wells": "Z99", "volume_ul": 100}]
    handle({"jsonrpc": "2.0", "id": 7, "method": "tools/call",
            "params": {"name": "fluent_parse", "arguments": {"spec": bad}}})
    r = handle({"jsonrpc": "2.0", "id": 8, "method": "tools/call",
                "params": {"name": "fluent_emit_gwl", "arguments": {}}})
    assert r["result"]["isError"], "未通过校验时应拒绝导出"
    print("  ✅ 已按预期拒绝")

    print()
    print("=" * 70)
    print("MCP 自测全部通过 ✅")
    print("=" * 70)
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    serve()


