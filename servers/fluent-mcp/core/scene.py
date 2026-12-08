"""IR 协议 -> 预览场景 JSON（供浏览器 Three.js 使用）。

输出结构：

    meta      描述（名称、生成时间、布局说明）
    world     单位与基准（毫米，deck_y 为台面高度）
    meshes    网格清单（引用 assets/meshes_bin 下的 .bin/.json）
    objects   台面上的耗材实例（位置/旋转/孔位信息，供点选）
    arm       机械臂（网格 + 轴行程）
    timeline  逐帧轴值 + 事件（供时间轴拖动）

关于台面布局：[修订] 这段描述对应的是**最初那版**示意网格，已被推翻。
真实摆位从 `.xwsp/.xcmp/.xsit/.xcon` 的 DataContract 树算出（`core/worktable.py`），
渲染走 `tools/scene_from_tree.py`；本模块的示意网格**不再是任何产物的来源**。


【已退役 · 2026-11-01 第二十八轮】
本模块的 build() 是**早期动画实现**（单臂平移、目标点只取 wells[0]、无液面、无 moves），
并且依赖已被删除的 assets/meshes_bin / assets/meshes_lod。
现在动画统一走 core/pipeline.run() -> tools/protocol2anim.py -> core/stage.build + tools/scene_from_tree。
保留本文件只为兼容旧的导入语句，**不要再往这里加新逻辑**。

"""

from __future__ import annotations

import json
import os
import time
from typing import Dict, List, Optional, Tuple

from . import labware as lw
from .ir import Protocol

_MODULE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_MODULE_DIR)))

DECK_Y = 100.0          # 台面高度（mm）
SLOT_W = 130.0          # 槽间距 X（mm）
SLOT_D = 180.0          # 槽间距 Y（mm）
COLS = 8                # 每行排几个

MESH_BY_KIND = {"plate": "plate96", "tips": "tips200", "trough": "trough250"}
COLOR_BY_KIND = {"plate": "#a8b4d0", "tips": "#d8c48a", "trough": "#93c4a2"}

FPS = 24
TRAVEL_H = 120.0        # 移动时抬升至台面上方 mm
ASPIRATE_DEPTH = 110.0  # 下降深度 mm
MOVE_FRAMES = 8
DIP_FRAMES = 4


def slot_position(index: int) -> Tuple[float, float]:
    """规则网格：第 index 个槽的 (x, y)，单位 mm。"""
    col, row = index % COLS, index // COLS
    return (col * SLOT_W, row * SLOT_D)


def build(protocol: Protocol, mesh_meta: Optional[Dict] = None,
          lod_meta: Optional[Dict] = None) -> Dict:
    mesh_meta = mesh_meta or {}
    lod_meta = lod_meta or {}
    objects: List[Dict] = []

    for i, l in enumerate(protocol.labware):
        t = lw.lookup(l.ltype)
        kind = t.kind if t else "plate"
        x, y = slot_position(i)
        obj = {
            "id": f"obj{i}",
            "label": l.label,
            "type": l.ltype,
            "kind": kind,
            "mesh": MESH_BY_KIND.get(kind, "plate96"),
            "pos": [round(x, 2), DECK_Y, round(y, 2)],
            "rot": l.rotation,
            "color": COLOR_BY_KIND.get(kind, "#a8b4d0"),
            "slot": l.slot,
        }
        if t is not None and kind != "tips":
            obj["wells"] = {
                "rows": t.rows,
                "cols": t.cols,
                "row_letters": t.row_letters,
                "pitch_x": t.pitch_x,
                "pitch_y": t.pitch_y,
                "a1_x": t.a1_x,
                "a1_y": t.a1_y,
                "capacity_ul": t.max_volume_ul,
                "width": t.width,
                "depth": t.depth,
            }
        elif t is not None:
            obj["wells"] = {"rows": t.rows, "cols": t.cols, "row_letters": t.row_letters,
                            "pitch_x": t.pitch_x, "pitch_y": t.pitch_y,
                            "a1_x": t.a1_x, "a1_y": t.a1_y,
                            "capacity_ul": 0, "width": t.width, "depth": t.depth}
        objects.append(obj)

    by_label = {o["label"]: o for o in objects}

    # ---------- 轨迹 ----------
    tx: List[float] = []
    ty: List[float] = []
    th: List[float] = []
    events: List[Dict] = []
    cur = (0.0, 0.0)
    frame = 0

    def emit(x: float, y: float, height: float) -> None:
        """x/y = 台面平面坐标(mm)，height = 台面上方高度(mm)"""
        nonlocal frame
        tx.append(round(x, 1))
        ty.append(round(y, 1))
        th.append(round(height, 1))
        frame += 1

    # 先抬到安全高度
    for _ in range(MOVE_FRAMES):
        emit(cur[0], cur[1], TRAVEL_H)

    for si, s in enumerate(protocol.steps):
        if s.op in ("get_tips", "drop_tips"):
            lab = by_label.get(s.labware) if s.labware else None
            if lab:
                target = (lab["pos"][0], lab["pos"][2])
            else:
                target = (slot_position(len(objects))[0], slot_position(len(objects))[1])
            for k in range(1, MOVE_FRAMES + 1):
                u = k / MOVE_FRAMES
                ue = u * u * (3 - 2 * u)
                emit(cur[0] + (target[0] - cur[0]) * ue,
                     cur[1] + (target[1] - cur[1]) * ue, TRAVEL_H)
            for k in range(1, DIP_FRAMES + 1):
                emit(target[0], target[1], TRAVEL_H - (TRAVEL_H - 20) * k / DIP_FRAMES)
            for k in range(1, DIP_FRAMES + 1):
                emit(target[0], target[1], 20 + (TRAVEL_H - 20) * k / DIP_FRAMES)
            events.append({"frame": frame - 1, "op": s.op, "label": s.labware or "",
                           "step": si})
            cur = target
            continue

        lab = by_label.get(s.labware) if s.labware else None
        if lab is None:
            continue
        wells = lw.parse_well_list(s.wells)
        if not wells:
            continue
        w0 = wells[0]
        t = lw.lookup(lab["type"])
        wx, wy = (t.well_xy(w0) if t else (0.0, 0.0)) or (0.0, 0.0)
        target = (lab["pos"][0] + wx, lab["pos"][2] + wy)

        # 横移到目标孔
        for k in range(1, MOVE_FRAMES + 1):
            u = k / MOVE_FRAMES
            ue = u * u * (3 - 2 * u)
            emit(cur[0] + (target[0] - cur[0]) * ue,
                 cur[1] + (target[1] - cur[1]) * ue, TRAVEL_H)
        # 下降
        for k in range(1, DIP_FRAMES + 1):
            emit(target[0], target[1], TRAVEL_H - (TRAVEL_H - ASPIRATE_DEPTH) * k / DIP_FRAMES)
        # 抬起
        for k in range(1, DIP_FRAMES + 1):
            emit(target[0], target[1], ASPIRATE_DEPTH + (TRAVEL_H - ASPIRATE_DEPTH) * k / DIP_FRAMES)

        events.append({
            "frame": frame - 1,
            "op": s.op,
            "label": s.labware,
            "wells": wells,
            "volume_ul": s.volume_ul,
            "step": si,
        })
        cur = target

    return {
        "meta": {
            "name": protocol.name,
            "description": protocol.description,
            "generated": time.strftime("%Y-%m-%d %H:%M:%S"),
            "deck_layout": "schematic-grid",
            "deck_layout_note": "台面摆位为示意性规则网格；真实摆位需软件运行时求值",
            "step_count": len(protocol.steps),
            "object_count": len(objects),
        },
        "world": {
            "unit": "mm",
            "scale_to_m": 0.001,
            "deck_y": DECK_Y,
            "travel_height": TRAVEL_H,
            "aspirate_depth": ASPIRATE_DEPTH,
        },
        # 初始液量，供预览算液面（{耗材label: 每孔µl} 或 {耗材label: {孔: µl}}）
        "initial_volume": (protocol.meta or {}).get("initial_volume_ul", {}),
        "meshes": mesh_meta,
        "meshes_lod": lod_meta,
        "objects": objects,
        "arm": {
            "mesh": "mca96",
            "axis": {"x": "along_deck", "y": "vertical"},
            # 分层机械臂（按 X/Y/Z_AXIS 拆开，几何已按根坐标烘焙）
            "parts": _arm_parts(mesh_meta),
        },
        "timeline": {
            "fps": FPS,
            "frames": len(tx),
            "duration_s": round(len(tx) / FPS, 2),
            "x": tx,
            "y": ty,
            "h": th,
            "events": events,
        },
    }


def build_from_file(ir_path: str, mesh_meta: Optional[Dict] = None,
                    lod_meta: Optional[Dict] = None) -> Dict:
    with open(ir_path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    p = Protocol.from_dict(data)
    return build(p, mesh_meta, lod_meta)


ARM_PART_KEYS = ("mca_x", "mca_y", "mca_z")
ARM_PART_AXIS = {"mca_x": "X_AXIS", "mca_y": "Y_AXIS", "mca_z": "Z_AXIS"}
ARM_MOVES = {"mca_x": "depth", "mca_y": "height", "mca_z": "along_deck"}


def _arm_parts(mesh_meta: Dict) -> Optional[Dict]:
    """如果三个轴网格都在，返回分层装配信息；否则 None（退回整体网格）。"""
    have = [k for k in ARM_PART_KEYS if k in mesh_meta]
    if len(have) != 3:
        return None
    anchor = mesh_meta.get("mca_z", {}).get("anchor") or {}
    if not anchor:
        # 锚点存在 mca96_parts.json 里
        p = os.path.join(ROOT, "assets", "meshes_bin", "mca96_parts.json")
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as fh:
                    anchor = json.load(fh).get("anchor", {})
            except Exception:
                anchor = {}
    return {
        "order": ["mca_x", "mca_y", "mca_z"],
        "axis": {k: ARM_PART_AXIS[k] for k in ARM_PART_KEYS},
        "moves": {k: ARM_MOVES[k] for k in ARM_PART_KEYS},
        "anchor": anchor,
    }


def collect_lod_meta(lod_dir: str) -> Dict[str, Dict]:
    """收集 LOD 网格，按 cells 档位分组：{cells: {name: meta}}"""
    out: Dict[str, Dict[str, Dict]] = {}
    if not os.path.isdir(lod_dir):
        return out
    for f in sorted(os.listdir(lod_dir)):
        if not f.endswith(".json"):
            continue
        try:
            with open(os.path.join(lod_dir, f), "r", encoding="utf-8") as fh:
                m = json.load(fh)
        except Exception:
            continue
        cells = str(m.get("cells"))
        out.setdefault(cells, {})[m["name"]] = m
    return out


def collect_mesh_meta(bin_dir: str) -> Dict[str, Dict]:
    """扫描 meshes_bin 目录，收集所有网格元数据。"""
    out: Dict[str, Dict] = {}
    if not os.path.isdir(bin_dir):
        return out
    for f in sorted(os.listdir(bin_dir)):
        if not f.endswith(".json"):
            continue
        try:
            with open(os.path.join(bin_dir, f), "r", encoding="utf-8") as fh:
                m = json.load(fh)
            out[m["name"]] = m
        except Exception:
            continue
    return out


if __name__ == "__main__":
    import sys
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    root = os.path.dirname(os.path.dirname(here))
    ir = os.path.join(root, "protocols", "serial_dilution_4step.json")
    bin_dir = os.path.join(root, "assets", "meshes_bin")
    if not os.path.exists(ir):
        print("找不到 IR:", ir)
        sys.exit(1)
    meta = collect_mesh_meta(bin_dir)
    lod = collect_lod_meta(os.path.join(root, "assets", "meshes_lod"))
    sc = build_from_file(ir, meta, lod)
    out = os.path.join(root, "out", "scene.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(sc, fh, ensure_ascii=False, indent=1)
    print(f"场景已生成: {out}")
    print(f"  耗材 {sc['meta']['object_count']} 个 / 步骤 {sc['meta']['step_count']} 条")
    print(f"  时间轴 {sc['timeline']['frames']} 帧 = {sc['timeline']['duration_s']} 秒 @ {sc['timeline']['fps']}fps")
    print(f"  事件 {len(sc['timeline']['events'])} 个")
    print(f"  网格 {len(sc['meshes'])} 个")
    for k, v in sc["meshes"].items():
        print(f"    {k:<12} {v['triangle_count']:>7} 面  {v['bytes'] / 1024:>7.1f} KB")
    xs = sc["timeline"]["x"]
    ys = sc["timeline"]["y"]
    hs = sc["timeline"]["h"]
    print(f"  X {min(xs):.0f}..{max(xs):.0f} mm   Y {min(ys):.0f}..{max(ys):.0f} mm   高度 {min(hs):.0f}..{max(hs):.0f} mm")






