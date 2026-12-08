#!/usr/bin/env python3
"""LabscriptAI-fluent 端到端演示。

一条命令走完：自然语言描述的实验 spec -> 协议 IR -> 硬校验 -> 3D 预览 -> .gwl

    python demo.py                     # 用内置的梯度稀释例子
    python demo.py --spec my.json      # 用你自己的 spec
    python demo.py --list              # 看内置例子有哪些
    python demo.py --no-browser        # 不自动开浏览器
    python demo.py --port 8787         # 指定预览端口

spec 格式见 skills/fluent-protocol/SKILL.md 或下方 BUILTIN。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import webbrowser
from typing import Any, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)

from core import expand, scene as scenebuilder, worklist
from core.ir import Protocol
from core.validate import format_report, validate

OUT = os.path.join(ROOT, "out")
ASSETS = os.path.join(ROOT, "assets")

# ============ 内置例子 ============
BUILTIN: Dict[str, Dict[str, Any]] = {
    "dilution": {
        "name": "serial dilution 4 levels",
        "description": "从 Stock 起 4 级梯度稀释（Stock -> A -> B -> C -> D），8 通道，每步 100 µl",
        "labware": [
            {"label": "Tips", "type": "FCA, 1000ul", "slot": 1},
            {"label": "StockA", "type": "96 Deep Well 2ml", "slot": 2},
            {"label": "DestA", "type": "96 Well Flat", "slot": 3},
            {"label": "DestB", "type": "96 Well Flat", "slot": 4},
            {"label": "DestC", "type": "96 Well Flat", "slot": 5},
            {"label": "DestD", "type": "96 Well Flat", "slot": 6},
            {"label": "Waste", "type": "FCA Thru Deck Waste Chute", "slot": 7},
        ],
        "tip_box": "Tips",
        "waste": "Waste",
        "initial_volume_ul": {
            "StockA": 1500, "DestA": 0, "DestB": 0, "DestC": 0, "DestD": 0,
        },
        "operations": [
            {"op": "dilution_series",
             "chain": ["StockA", "DestA", "DestB", "DestC", "DestD"],
             "wells": "A1:H1", "volume_ul": 100, "channels": 8, "ratio": 1.0},
        ],
    },
    "twostep": {
        "name": "two transfers",
        "description": "两次独立转移，每次换枪头",
        "labware": [
            {"label": "Tips", "type": "FCA, 1000ul", "slot": 1},
            {"label": "StockA", "type": "96 Deep Well 2ml", "slot": 2},
            {"label": "DestA", "type": "96 Well Flat", "slot": 3},
            {"label": "DestB", "type": "96 Well Flat", "slot": 4},
            {"label": "Waste", "type": "FCA Thru Deck Waste Chute", "slot": 5},
        ],
        "tip_box": "Tips",
        "waste": "Waste",
        "initial_volume_ul": {"StockA": 1500, "DestA": 0, "DestB": 0},
        "operations": [
            {"op": "transfer", "from": "StockA", "to": "DestA",
             "wells": "A1:H1", "volume_ul": 100, "channels": 8},
            {"op": "transfer", "from": "StockA", "to": "DestB",
             "wells": "A1:H1", "volume_ul": 50, "channels": 8},
        ],
    },
    "simple": {
        "name": "single transfer",
        "description": "最小例子：从一块板转移一列到另一块板",
        "labware": [
            {"label": "Tips", "type": "FCA, 200ul Filtered", "slot": 1},
            {"label": "Src", "type": "96 Well Flat", "slot": 2},
            {"label": "Dst", "type": "96 Well Flat", "slot": 3},
        ],
        "tip_box": "Tips",
        "initial_volume_ul": {"Src": 200},
        "operations": [
            {"op": "transfer", "from": "Src", "to": "Dst",
             "wells": "A1:H1", "volume_ul": 80, "channels": 8},
        ],
    },
    "reagent": {
        "name": "reagent dispense",
        "description": "从储液槽分装到两块板",
        "labware": [
            {"label": "Tips", "type": "FCA, 1000ul", "slot": 1},
            {"label": "Trough", "type": "300ml SBS", "slot": 2},
            {"label": "Plate1", "type": "96 Well Flat", "slot": 3},
            {"label": "Plate2", "type": "96 Well Flat", "slot": 4},
        ],
        "tip_box": "Tips",
        "initial_volume_ul": {"Trough": 20000},
        "operations": [
            {"op": "dispense_series", "from": "Trough",
             "wells": "A1", "volume_ul": 40, "channels": 8,
             "targets": [
                 {"labware": "Plate1", "wells": "A1:H1"},
                 {"labware": "Plate2", "wells": "A1:H1"},
             ]},
        ],
    },
}


# ============ 步骤 ============
def say(step: int, title: str) -> None:
    print()
    print("─" * 72)
    print(f"  [{step}] {title}")
    print("─" * 72)


def mesh_meta():
    return scenebuilder.collect_mesh_meta(os.path.join(ASSETS, "meshes_bin"))


def lod_meta():
    return scenebuilder.collect_lod_meta(os.path.join(ASSETS, "meshes_lod"))


def run(spec: Dict, port: int, open_browser: bool, emit: bool) -> int:
    t0 = time.time()

    # ---- 1. 展开 ----
    say(1, "解析 spec -> 协议 IR")
    print(f"  名称: {spec.get('name', '(未命名)')}")
    print(f"  说明: {spec.get('description', '')}")
    p = expand.build_protocol(spec)
    print(f"  结果: {p.summary()}")
    print()
    print("  展开后的步骤序列:")
    for i, s in enumerate(p.steps):
        bits = [s.op]
        if s.labware:
            bits.append(s.labware)
        if s.wells:
            bits.append(s.wells)
        if s.volume_ul is not None:
            bits.append(f"{s.volume_ul}µl")
        if s.channels:
            bits.append(f"ch={s.channels}")
        print(f"    {i:>2}. " + "  ".join(bits))

    # ---- 2. 硬校验 ----
    say(2, "硬校验（孔位 / 孔容 / 枪头 / 台面引用 / 液体守恒）")
    r = validate(p)
    print(format_report(r, limit=60))
    if not r.ok:
        print()
        print("  ✗ 校验未通过，后续步骤中止。请按上面列出的错误修改 spec。")
        return 2

    # ---- 3. 场景 ----
    say(3, "生成 3D 场景")
    from core import pipeline
    tl, info = pipeline.run(p, OUT, tag="demo")
    if tl is None:
        print("动画生成失败：", info)
        return 1
    sc = tl
    os.makedirs(OUT, exist_ok=True)
    scene_path = os.path.join(OUT, "scene.json")
    with open(scene_path, "w", encoding="utf-8") as fh:
        json.dump(sc, fh, ensure_ascii=False, indent=1)
    tl = sc["timeline"]
    print(f"  耗材 {sc['meta']['object_count']} 个 / 事件 {len(tl['events'])} 个")
    print(f"  时间轴 {tl['frames']} 帧 = {tl['duration_s']} 秒 @ {tl['fps']}fps")
    print(f"  网格 {len(sc['meshes'])} 个（LOD 档位 {len(sc.get('meshes_lod', {}))} 组）")
    print(f"  已写出 {scene_path}")

    # ---- 4. 预览 ----
    say(4, "启动本地预览")
    print(f"  地址: http://127.0.0.1:{port}/")
    print(f"  参数: ?lod=96 省流量 · ?frame=N 定位 · ?hidecol=1 隐藏立柱")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(f"http://127.0.0.1:{port}/")).start()
        print("  浏览器将自动打开（服务在前台运行，Ctrl+C 停止）")
    else:
        print("  另开一个终端运行: python server.py")

    # ---- 5. 导出 ----
    if emit:
        say(5, "导出 Tecan 工作列表 (.gwl)")
        # 先刷新协议文件
        ir_path = os.path.join(ROOT, "protocols",
                               (spec.get("name") or "protocol").replace(" ", "_") + ".json")
        os.makedirs(os.path.dirname(ir_path), exist_ok=True)
        with open(ir_path, "w", encoding="utf-8") as fh:
            json.dump(p.to_dict(), fh, ensure_ascii=False, indent=1)
        print(f"  协议 IR: {ir_path}")

        lines = worklist.emit_records(p, liquid_class="Water Free Single")
        gwl_path = os.path.join(OUT, (spec.get("name") or "protocol").replace(" ", "_") + ".gwl")
        with open(gwl_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(lines) + "\n")
        print(f"  工作列表: {gwl_path}  ({len(lines)} 行)")
        print()
        print("  前 6 行:")
        for l in lines[:6]:
            print("    " + l)
        if len(lines) > 6:
            print(f"    … 共 {len(lines)} 行")
        print()
        print("  注意：此格式按 FluentControl 3.7 手册 p.386-388 生成，")
        print("        与官方序列化器对齐，但**尚未在软件里实际导入验证过**。")
        print("        导入需要脚本里放 Load Worklist + Execute Worklist（见 docs/03）。")

    print()
    print("─" * 72)
    print(f"  完成，用时 {time.time() - t0:.1f} 秒")
    print("─" * 72)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="LabscriptAI-fluent 端到端演示：spec -> IR -> 校验 -> 预览 -> gwl")
    ap.add_argument("--spec", help="spec JSON 文件路径")
    ap.add_argument("--example", choices=sorted(BUILTIN), help="用内置例子")
    ap.add_argument("--list", action="store_true", help="列出内置例子")
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--no-emit", action="store_true", help="不导出 .gwl")
    ap.add_argument("--serve", action="store_true", help="预览后启动服务（阻塞）")
    a = ap.parse_args(argv)

    if a.list:
        print("内置例子：")
        for k, v in sorted(BUILTIN.items()):
            print(f"  {k:<10} {v['name']}")
            print(f"             {v['description']}")
        return 0

    if a.spec:
        if not os.path.exists(a.spec):
            print(f"找不到 spec 文件: {a.spec}")
            return 1
        with open(a.spec, "r", encoding="utf-8") as fh:
            spec = json.load(fh)
    else:
        key = a.example or "dilution"
        spec = BUILTIN[key]
        print(f"使用内置例子: {key}")

    rc = run(spec, a.port, not a.no_browser, not a.no_emit)
    if rc != 0:
        return rc

    if a.serve:
        from server import main as server_main
        server_main(["--port", str(a.port), "--no-browser"] if a.no_browser
                    else ["--port", str(a.port)])
    return 0


if __name__ == "__main__":
    sys.exit(main())

