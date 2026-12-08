"""脚本 XML 格式解析（FluentControl 内部脚本导出的那种）。

样本长这样（实测于开发机的一份 demo16.gwl，不在本仓库内）：
    B;<ScriptGroup><Objects><Object Type="Tecan.Core.Scripting.Worktable.Data.AddLabwareDataV1">
        <AddLabwareDataV1><LabwareType>96 Well Flat</LabwareType>
        <LabwareLable>SourceA[001]</LabwareLable><Location>Nest61mm_Pos</Location><Position>1</Position>
    B;<ScriptGroup><Objects><Object Type="...LihaGetTipsScriptCommandDataV3">
    B;<ScriptGroup><Objects><Object Type="...LihaAspirateScriptCommandDataV5">
        <LabwareName>SourceA[001]</LabwareName>
        <SelectedWellsString>A1,B1,C1,D1,E1,F1,G1,H1</SelectedWellsString>
        <Volumes><Object Type="System.String"><string>120</string></Object>...
    B;<ScriptGroup><Objects><Object Type="...LihaDispenseScriptCommandDataV6">
    B;<ScriptGroup><Objects><Object Type="...LihaDropTipsScriptCommandDataV2">

注意：这不是工作列表格式，不能直接导进软件当 GWL 用。
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from . import labware as lw
from .ir import Protocol, Labware, Step


def _first(pattern: str, s: str, default: str = "") -> str:
    m = re.search(pattern, s)
    return m.group(1).strip() if m else default


def parse_raw(path: str) -> Tuple[List[Dict], Dict[str, Dict]]:
    """返回 (命令列表, 耗材表)。"""
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        text = fh.read()

    cmds: List[Dict] = []
    labware: Dict[str, Dict] = {}

    for chunk in text.split("\nB;<ScriptGroup>"):
        if "AddLabwareDataV1" in chunk:
            label = _first(r"<LabwareLable>([^<]*)</LabwareLable>", chunk)
            ltype = _first(r"<LabwareType>([^<]*)</LabwareType>", chunk)
            pos = _first(r"<Position>(\d+)</Position>", chunk, "0")
            if label:
                labware[label] = {"type": ltype, "slot": int(pos) if pos.isdigit() else 0}
            continue

        m = re.search(r'Object Type="([^"]+)"', chunk)
        if not m:
            continue
        t = m.group(1)
        if "GetTips" in t:
            cmds.append({"op": "get_tips", "labware": "", "wells": "", "vol": None})
        elif "DropTips" in t:
            cmds.append({"op": "drop_tips",
                         "labware": _first(r"<LabwareName>([^<]*)</LabwareName>", chunk),
                         "wells": "", "vol": None})
        elif "Aspirate" in t or "Dispense" in t:
            cmds.append({
                "op": "aspirate" if "Aspirate" in t else "dispense",
                "labware": _first(r"<LabwareName>([^<]*)</LabwareName>", chunk),
                "wells": _first(r"<SelectedWellsString>([^<]*)</SelectedWellsString>", chunk),
                "vol": _first(r"<string>([\d.]+)</string>", chunk, "0"),
            })
    return cmds, labware


def to_protocol(path: str, name: str = "") -> Protocol:
    cmds, labware = parse_raw(path)
    p = Protocol(name=name or "script-xml")
    slots_used = set()
    for label, info in labware.items():
        t = lw.lookup(info["type"])
        slot = info["slot"] if info["slot"] > 0 else (len(slots_used) + 1)
        while slot in slots_used:
            slot += 1
        slots_used.add(slot)
        p.labware.append(Labware(
            label=label,
            ltype=(t.name if t else info["type"]),
            slot=slot,
        ))
    for c in cmds:
        vol = None
        if c.get("vol") not in (None, ""):
            try:
                vol = float(c["vol"])
            except ValueError:
                vol = None
        p.steps.append(Step(
            op=c["op"],
            labware=c.get("labware", "") or "",
            wells=c.get("wells", "") or "",
            volume_ul=vol,
        ))
    return p


def describe(path: str) -> str:
    cmds, labware = parse_raw(path)
    kinds: Dict[str, int] = {}
    for c in cmds:
        kinds[c["op"]] = kinds.get(c["op"], 0) + 1
    lines = [f"文件: {path}",
             f"耗材 {len(labware)} 个，命令 {len(cmds)} 条",
             "命令统计: " + ", ".join(f"{k}×{v}" for k, v in sorted(kinds.items()))]
    for label, info in list(labware.items())[:6]:
        lines.append(f"  {label:<22} {info['type']:<24} slot={info['slot']}")
    return "\n".join(lines)
