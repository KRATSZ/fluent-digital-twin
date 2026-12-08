"""协议中间表示（IR）。

设计原则（来自体验调研）：
  自然语言 → IR（JSON，用户可见可改）→ 硬校验 → .gwl / 预览

IR 必须是人能读、能手改的 JSON，不是二进制。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional

SCHEMA_VERSION = 1


@dataclass
class Labware:
    """台面上的一块耗材。"""
    label: str            # 唯一标签，如 "SourceA[001]"
    ltype: str            # 目录键，如 "96 Well Flat"
    slot: int             # 台面槽位号，1-based
    rotation: int = 0     # 0 / 90 / 180 / 270
    has_lid: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {"label": self.label, "type": self.ltype, "slot": self.slot,
                "rotation": self.rotation, "has_lid": self.has_lid}


@dataclass
class Step:
    """一条动作。op 决定后续字段含义。"""
    op: str                       # get_tips | drop_tips | aspirate | dispense | mix | move
    labware: str = ""             # 目标耗材 label
    wells: str = ""               # "A1,B1,C1" 或 "A1:H1"
    volume_ul: Optional[float] = None
    channels: Optional[int] = None       # 使用几个通道
    tip_indexes: List[int] = field(default_factory=list)
    liquid_class: str = ""
    cycles: int = 0                # mix / wash 的往复次数
    target: str = ""               # move 的目标耗材/位置
    note: str = ""

    def to_dict(self) -> Dict[str, Any]:
        d = {"op": self.op}
        if self.labware:
            d["labware"] = self.labware
        if self.wells:
            d["wells"] = self.wells
        if self.volume_ul is not None:
            d["volume_ul"] = self.volume_ul
        if self.channels is not None:
            d["channels"] = self.channels
        if self.tip_indexes:
            d["tip_indexes"] = self.tip_indexes
        if self.cycles:
            d["cycles"] = self.cycles
        if self.target:
            d["target"] = self.target
        if self.liquid_class:
            d["liquid_class"] = self.liquid_class
        if self.note:
            d["note"] = self.note
        return d


@dataclass
class Protocol:
    name: str = "untitled"
    description: str = ""
    labware: List[Labware] = field(default_factory=list)
    steps: List[Step] = field(default_factory=list)
    meta: Dict[str, Any] = field(default_factory=dict)

    # ---------- 序列化 ----------
    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "name": self.name,
            "description": self.description,
            "labware": [l.to_dict() for l in self.labware],
            "steps": [s.to_dict() for s in self.steps],
            "meta": self.meta,
        }

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Protocol":
        p = cls(
            name=d.get("name", "untitled"),
            description=d.get("description", ""),
            meta=d.get("meta", {}) or {},
        )
        for l in d.get("labware", []) or []:
            p.labware.append(Labware(
                label=l.get("label", ""),
                ltype=l.get("type", l.get("ltype", "")),
                slot=int(l.get("slot", 0)),
                rotation=int(l.get("rotation", 0)),
                has_lid=bool(l.get("has_lid", False)),
            ))
        for s in d.get("steps", []) or []:
            p.steps.append(Step(
                op=s.get("op", ""),
                labware=s.get("labware", ""),
                wells=s.get("wells", ""),
                volume_ul=(float(s["volume_ul"]) if s.get("volume_ul") is not None else None),
                channels=(int(s["channels"]) if s.get("channels") is not None else None),
                tip_indexes=list(s.get("tip_indexes", []) or []),
            cycles=int(s.get("cycles", 0) or 0),
            target=str(s.get("target", "") or ""),
                liquid_class=s.get("liquid_class", ""),
                note=s.get("note", ""),
            ))
        return p

    @classmethod
    def from_json(cls, s: str) -> "Protocol":
        return cls.from_dict(json.loads(s))

    # ---------- 便捷 ----------
    def labware_by_label(self, label: str) -> Optional[Labware]:
        for l in self.labware:
            if l.label == label:
                return l
        return None

    def summary(self) -> str:
        kinds: Dict[str, int] = {}
        for s in self.steps:
            kinds[s.op] = kinds.get(s.op, 0) + 1
        parts = ", ".join(f"{k}×{v}" for k, v in kinds.items())
        return f"{self.name}: {len(self.labware)} 耗材 / {len(self.steps)} 步 ({parts})"


# ---------------- 校验结果 ----------------
@dataclass
class Issue:
    level: str        # 'error' | 'warning'
    code: str
    message: str
    step_index: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        d = {"level": self.level, "code": self.code, "message": self.message}
        if self.step_index is not None:
            d["step_index"] = self.step_index
        return d


@dataclass
class ValidationReport:
    ok: bool = True
    issues: List[Issue] = field(default_factory=list)

    def add(self, level: str, code: str, message: str, step_index: Optional[int] = None) -> None:
        self.issues.append(Issue(level, code, message, step_index))
        if level == "error":
            self.ok = False

    @property
    def errors(self) -> List[Issue]:
        return [i for i in self.issues if i.level == "error"]

    @property
    def warnings(self) -> List[Issue]:
        return [i for i in self.issues if i.level == "warning"]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "error_count": len(self.errors),
            "warning_count": len(self.warnings),
            "issues": [i.to_dict() for i in self.issues],
        }
