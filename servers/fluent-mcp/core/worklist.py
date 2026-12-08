"""Tecan GWL 工作列表格式：读 / 写。

格式依据：FluentControl 3.7 Application Software Manual, 399935, V2.7, p.386-388

    Aspirate: A;RackLabel;RackID;RackType;Position;TubeID;Volume;LiquidClass;TipType;TipMask;ForcedRackType
    Dispense: D;RackLabel;RackID;RackType;Position;TubeID;Volume;LiquidClass;TipType;TipMask;ForcedRackType
    Wash Tip/Replace DiTi: W;

参数要点（手册原文）：
  - Position      1..孔数；位置从 1 开始，由后到前、由左到右递增
                  （实测软件写出的文件里也用 "A1" 这种孔名，两种都接受）
  - Volume        0..7158278  μl
  - LiquidClass   可选，覆盖 Worklist 命令里的设置
  - TipType       保留，必须留空
  - TipMask       1..128，位编码：Tip1=1, Tip2=2, Tip3=4, Tip4=8 ...
  - ForcedRackType 被 FluentControl 忽略

注意：软件 AuditTrail 里落盘的文件末尾会多一行 `F<512 hex>`，那是审计签名，
不是工作列表内容的一部分。本模块读取时识别并跳过，写出时不生成。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from . import labware as lw
from .ir import Protocol, Labware, Step

ASPIRATE = "A"
DISPENSE = "D"
WASH = "W"
COMMENT = "C"
BREAK = "B"
FLUSH = "F"
SET_DITI = "S"

# 以下 5 种是后来从 Tecan.Core.Worklist.Parser 反射出来的（v2）
DECON_WASH = "WD"          # DecontaminationWash
REAGENT_DIST = "R"         # ReagentDistribution
SAMPLE_TRANSFER = "T"      # SampleTransfer
SET_TIMER = "TS"           # SetTimer
WAIT_TIMER = "TW"          # WaitTimer

# 记录类型 -> (展示名, 官方 RecordTypeRegex)
# 来源：实例化 Tecan.Core.Worklist.Parser.Records.* 后读 RecordTypeRegex 属性
RECORD_TYPES = {
    "A":  ("A",  r"^[A]{1,1}$"),
    "D":  ("D",  r"^[D]{1,1}$"),
    "W":  ("W",  r"^[W]$"),            # 实际含方案号，如 W1;
    "WD": ("WD", r"^[W]{1,1}[D]{1,1}$"),
    "B":  ("B",  r"^[B]{1,1}$"),
    "C":  ("C",  r"^[C]{1,1}$"),
    "F":  ("F",  r"^[F]{1,1}$"),
    "R":  ("R",  r"^[R]{1,1}$"),
    "T":  ("T",  r"^[T]{1,1}$"),
    "TS": ("TS", r"^[T]{1,1}[S]{1,1}$"),
    "TW": ("TW", r"^[T]{1,1}[W]{1,1}$"),
    "S":  ("S",  r"^[S]{1,1}$"),
}

# 多字符标识必须先匹配，否则 "TS;" 会被当成 SampleTransfer
MULTI_CHAR_KINDS = ("WD", "TS", "TW")

# 孔位字段的两条官方正则（WorklistRecordBase 里的常量）
#   勾选 "GWL file uses Well Index Numbers"   -> 数字
#   不勾选                                     -> 孔名
REGEX_ALPHANUMERIC_WELLNUMBER_POSITION = r"^[a-zA-Z]{1,2}[1-9]\d*$"
REGEX_NUMERIC_WELLNUMBER_POSITION = r"^[1-9]\d*$"

SIGNATURE_RE = re.compile(r"^F[0-9A-Fa-f]{64,}$")


# ---------------- 孔位 ↔ 序号 ----------------
def well_to_position(well: str, t: lw.LabwareType) -> Optional[int]:
    """按手册定义：由后到前、由左到右递增（列优先）。"""
    rc = t.parse_well(well)
    if rc is None:
        return None
    r, c = rc
    return c * t.rows + r + 1


def position_to_well(pos: int, t: lw.LabwareType) -> Optional[str]:
    if pos < 1 or pos > t.well_count:
        return None
    idx = pos - 1
    c, r = divmod(idx, t.rows)
    return f"{t.row_letters[r]}{c + 1}"


# ---------------- 记录 ----------------
@dataclass
class WlRecord:
    kind: str                       # 'A' | 'D' | 'W' | 'C' | ...
    rack_label: str = ""
    rack_id: str = ""
    rack_type: str = ""
    position: str = ""
    tube_id: str = ""
    volume: str = ""
    liquid_class: str = ""
    tip_type: str = ""
    tip_mask: str = ""
    forced_rack_type: str = ""
    raw: str = ""
    raw_kind: str = ""          # 原样记录标识（"W" / "W1" / "R"），回写时保持原样
    n_fields: int = 0           # 本行分号段数（含记录标识）
    dialect: str = ""           # canonical11 / legacy10 / paramsN / rdist16 / rdist17 / ...
    named: Dict[str, str] = field(default_factory=dict)   # R 等复合记录的分名字段

    def to_line(self) -> str:
        if self.kind in (ASPIRATE, DISPENSE):
            f = [self.kind, self.rack_label, self.rack_id, self.rack_type,
                 self.position, self.tube_id, self.volume, self.liquid_class,
                 self.tip_type, self.tip_mask, self.forced_rack_type]
            return ";".join(f)
        if self.kind == WASH:
            # 读进来是 "W;" 就回写 "W;"，是 "W1;" 就回写 "W1;"。
            # 以前一律变成 "W1;"，legacy 样本的往返比对永远对不上，方言差异也被掩盖了。
            if self.raw_kind:
                return self.raw_kind + ";"
            scheme = self.rack_label.strip() or "1"
            return f"{WASH}{scheme};"
        if self.kind == REAGENT_DIST and self.named:
            # 读进来 16 段的，就回写 16 段（上游 R 样例没有 ExcludedDestWell）；
            # 以前固定按 16 个字段拼，回写出去会多一个分号，与原始行对不上。
            take = (self.n_fields - 1) if self.n_fields else len(REAGENT_FIELDS)
            vals = [self.kind] + [self.named.get(k, "") for k in REAGENT_FIELDS[:take]]
            return ";".join(vals)
        return f"{self.kind};"


REAGENT_FIELDS = (
    "SrcRackLabel", "SrcRackID", "SrcRackType", "SrcPosStart", "SrcPosEnd",
    "DestRackLabel", "DestRackID", "DestRackType", "DestPosStart", "DestPosEnd",
    "Volume", "LiquidClass", "NoOfDiTiReuses", "NoOfMultiDisp", "Direction",
    "ExcludedDestWell",
)
# 依据：pyTecanFluent/Fluent.py 的 Reagent_distribution.key_order（_ID + 16 个字段）。
# 上游自己注释里的 R 样例只有 15 段（ExcludedDestWell 省掉），所以 15/16 段都要认。

AD_FIELDS = ("rack_label", "rack_id", "rack_type", "position", "tube_id", "volume",
             "liquid_class", "tip_type", "tip_mask", "forced_rack_type")


def parse_line(line: str) -> Optional[WlRecord]:
    """解析一行；**方言差异记录在 rec.dialect / rec.n_fields 上**，不静默归并。

    已确认的方言（依据 tests/fixtures/vendor_refs/source/Fluent.py）：

      canonical11  A/D 十个字段（记录标识 + 10），上游现版 asp_disp.field_order
      legacy10     A/D 九个字段（少了末尾 ForcedRackType），上游 tests/data 的样本
      rdist17      R 十六个字段（完整），上游 key_order
      rdist16      R 十五个字段（少了 ExcludedDestWell）—— 上游 R 样例就是这个形状

    孔位的两种写法（数字序号 / 孔名 A1）由字段内容决定，与方言正交。
    以前 A/D 补空位时把 9 段补齐再用，字段能对上，但**方言本身没留痕**，
    所以"解析不报错"被当成了"解析正确"。
    """
    s = line.rstrip("\r\n")
    if not s.strip():
        return None
    if SIGNATURE_RE.match(s.strip()):
        return WlRecord(kind="__SIGNATURE__", raw=s, n_fields=1)
    parts = s.split(";")
    token = parts[0].strip().upper()
    params = parts[1:]
    rec = WlRecord(kind=token, raw=s, n_fields=len(parts), raw_kind=token)

    # "W" / "W1" / "W2" 都是 Wash（官方 Wash.ToString() = "W1;"）；"W;3" 这种写法也认
    if token == WASH or (token.startswith("W") and token[1:].isdigit()):
        scheme = token[1:]
        rec.kind = WASH
        if scheme:
            rec.rack_label, rec.raw_kind = scheme, token
        elif params and params[0].strip():
            rec.rack_label, rec.raw_kind = params[0].strip(), ""   # "W;3" -> 回写 "W3;"
        else:
            rec.rack_label, rec.raw_kind = "1", token              # 裸 "W;" -> 原样回写
        rec.dialect = "wash_numbered" if scheme else "wash_bare"
        return rec

    if rec.kind in (ASPIRATE, DISPENSE):
        f = params + [""] * 10
        for i, name in enumerate(AD_FIELDS):
            setattr(rec, name, f[i].strip())
        rec.dialect = {10: "canonical11",
                       9: "legacy10"}.get(len(params), "params_%d" % len(params))
        return rec

    if rec.kind == REAGENT_DIST:
        # R 记录 = 源(5) + 目标(5) + 其它(6)。
        # **以前整行只留下 kind，字段全丢**：reagent_dispense.gwl 看着"解析成功"，
        # 实际一条有效信息都没取到。
        vals = params + [""] * len(REAGENT_FIELDS)
        rec.named = {k: vals[i].strip() for i, k in enumerate(REAGENT_FIELDS)}
        rec.rack_label = rec.named["SrcRackLabel"]
        rec.rack_type = rec.named["SrcRackType"]
        rec.position = rec.named["SrcPosStart"]
        rec.volume = rec.named["Volume"]
        rec.liquid_class = rec.named["LiquidClass"]
        rec.dialect = {16: "rdist17",
                       15: "rdist16"}.get(len(params), "rdist_%d" % len(params))
        return rec

    if rec.kind == COMMENT:
        rec.rack_label = ";".join(params)
    return rec


def parse_file(path: str) -> Tuple[List[WlRecord], Dict[str, int]]:
    """返回 (记录列表, 记录种类统计)。签名行单独标记（kind=__SIGNATURE__），也计入统计。"""
    recs, stats, _info = scan_file(path)
    return recs, stats


def scan_file(path: str) -> Tuple[List[WlRecord], Dict[str, int], Dict[str, object]]:
    """返回 (记录列表, 种类统计, 文件级信息)。

    文件级信息包含：换行方式（CRLF / LF / mixed）、BOM、各记录方言的计数。

    为什么必须报出来：厂商样本里 basic_96well_win.gwl 是 CRLF，legacy 样本是
    9 参数（少一个 ForcedRackType）。"能读通"和"读对了"是两件事，换了行尾或
    方言之后如果只看"没抛异常"，就会得到一份看着正常但字段错位的记录。
    """
    with open(path, "rb") as fh:
        raw = fh.read()
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig", errors="replace")
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    cr = text.count("\r") - crlf
    if crlf and not lf and not cr:
        newline = "CRLF"
    elif lf and not crlf and not cr:
        newline = "LF"
    elif not crlf and not lf and not cr:
        newline = "none"
    else:
        newline = "mixed"
    recs: List[WlRecord] = []
    stats: Dict[str, int] = {}
    dialects: Dict[str, int] = {}
    for line in text.splitlines():
        r = parse_line(line)
        if r is None:
            continue
        stats[r.kind] = stats.get(r.kind, 0) + 1
        if r.dialect:
            dialects[r.dialect] = dialects.get(r.dialect, 0) + 1
        recs.append(r)
    info = {"newline": newline, "crlf": crlf, "lf": lf, "cr": cr,
            "bom": bom, "dialects": dialects,
            "bytes": len(raw), "lines": len(text.splitlines())}
    return recs, stats, info


# ---------------- 生成 ----------------
def tipmask_of(channel_indexes: List[int]) -> str:
    """[0,1,2] -> 7   （Tip1=1, Tip2=2, Tip3=4 ...，规格上 TipMask 只到 128 = 8 通道）

    注意：**GWL 的 TipMask 只有 8 位**。96 通道（MCA96）的动作在这个方言里表达不出来 ——
    以前这里静默把 index>=8 的通道丢掉，看着像成功了。现在由 write_file 报 warning。
    """
    # 先把手里的"盒内位号"折成"通道号"：TipMask 是**8 个通道**的位掩码，不是盒里第几根头。
    # 8 通道整板转移时，第 2 列拿到的是盒内 9..16 号，沿用绝对位号会让 >=8 的位被丢掉，
    # 于是第 2–12 组的 tipmask 全是空 —— grammar 能过，真机行为未知（验收 tipmask 项）。
    idx = [i % 8 for i in channel_indexes] if any(i >= 8 for i in channel_indexes) \
        else list(channel_indexes)
    m = 0
    for i in idx:
        if 0 <= i < 8:
            m |= (1 << i)
    return str(m) if m else ""


_GWL_OPS = {'get_tips', 'drop_tips', 'aspirate', 'dispense'}
DEFAULT_LIQUID_CLASS = "Water Free Single"   # 经软件接受过的样本里就是这个值


def over_channel_steps(p: Protocol) -> List[int]:
    """通道数 > 8 的步骤序号（这些步骤的 TipMask 无法在 GWL 里表达）。"""
    return [i for i, s in enumerate(p.steps) if (getattr(s, 'channels', 0) or 0) > 8]


def emit_records(p: Protocol, tip_mask: str = "", liquid_class: str = DEFAULT_LIQUID_CLASS,
                 use_position_numbers: bool = True) -> List[str]:
    """把 IR 转成 GWL 行。

    IR 里 get_tips/drop_tips 是脚本层概念，工作列表里没有对应记录：
      - get_tips  -> 不产生记录（取头由 Worklist 命令的 Tip Selection 控制）
      - drop_tips -> 产生 W1;（洗头/换 DiTi）

    use_position_numbers 默认 True：FluentControl 的 Load Worklist 命令里
    「GWL file uses Well Index Numbers」**默认是勾选的**，即默认期望数字序号 1..N。
    这一点是在软件 GUI 里实际看到的（第 6 轮验证）。
    """
    lines: List[str] = []
    lines.append("C;Generated by LabscriptAI-fluent")

    for s in p.steps:
        if s.op == "get_tips":
            mask = tipmask_of(s.tip_indexes) if s.tip_indexes else ""
            if mask:
                tip_mask = mask
            continue

        if s.op == "drop_tips":
            lines.append("W1;")      # 与官方 Wash.ToString() 一致
            continue

        if s.op not in ("aspirate", "dispense"):
            continue

        lab = p.labware_by_label(s.labware)
        if lab is None:
            continue
        t = lw.lookup(lab.ltype)
        if t is None:
            continue

        kind = ASPIRATE if s.op == "aspirate" else DISPENSE
        lc = s.liquid_class or liquid_class
        wells = lw.parse_well_list(s.wells)
        mask = tipmask_of(s.tip_indexes) if s.tip_indexes else tip_mask
        vol = s.volume_ul if s.volume_ul is not None else 0

        # 多通道一步盖多孔时，工作单写**一条**记录：位置取该组第一孔、tipmask 标通道
        # （厂商样例 `A;8;;;A1;;20;;;;` 就是一条记录对应一次动作；逐孔重复会变成"8 通道做了 8 次"）
        anchor_group = (len(wells) == (s.channels or 1)) and len(wells) > 1
        emit_wells = wells[:1] if anchor_group else wells
        for w in emit_wells:
            if use_position_numbers:
                pos = well_to_position(w, t)
                pos_str = str(pos) if pos else w
            else:
                pos_str = w
            f = [kind, lab.label, "", lab.ltype, pos_str, "",
                 _fmt_vol(vol), lc, "", mask, ""]
            lines.append(";".join(f))

    return lines


def _fmt_vol(v: float) -> str:
    if v == int(v):
        return str(int(v))
    return f"{v:.3f}".rstrip("0").rstrip(".")


def write_file(p: Protocol, path: str, **kw) -> Dict[str, object]:
    kw.setdefault('liquid_class', DEFAULT_LIQUID_CLASS)
    lines = emit_records(p, **kw)
    dropped = sorted({s.op for s in p.steps if s.op not in _GWL_OPS})
    if dropped:
        # .gwl 只能表达吸/排/丢枪头；混匀、搬板、洗针属于 Script 命令，不能写进工作单
        import sys as _sys
        print('  注意：%s 不能写进 .gwl（工作单只表达 pipetting），已跳过' % ', '.join(dropped),
              file=_sys.stderr)
    over = over_channel_steps(p)
    if over:
        # GWL 的 TipMask 只到 128（8 通道），96 通道动作无法表达；必须说清，
        # 而不是把 >=8 的通道静默丢掉后交出一个"看着成功"的文件
        import sys as _sys
        print('  注意：步骤 %s 的通道数 >8，GWL 的 TipMask 只到 128（8 通道），'
              '这些动作在工作单里表达不完整' % (','.join(str(i) for i in over[:6])), file=_sys.stderr)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")
    return {"path": path, "lines": len(lines)}


# ---------------- 反向：GWL → IR ----------------
def to_protocol(path: str, name: str = "") -> Protocol:
    """把工作列表读成 IR（用于预览）。需要提供台面耗材映射。"""
    recs, _ = parse_file(path)
    p = Protocol(name=name or path.split("\\")[-1])
    seen_rack: Dict[str, Labware] = {}
    slots = 1
    pending: Optional[WlRecord] = None

    for r in recs:
        if r.kind in (ASPIRATE, DISPENSE):
            label = r.rack_label or r.rack_type
            if label and label not in seen_rack:
                t = lw.lookup(r.rack_type) if r.rack_type else None
                lt = Labware(label=label, ltype=(t.name if t else r.rack_type), slot=slots)
                seen_rack[label] = lt
                p.labware.append(lt)
                slots += 1
            t = lw.lookup(seen_rack[label].ltype) if label in seen_rack else None
            well = r.position
            if t is not None and well.isdigit():
                well = position_to_well(int(well), t) or well
            p.steps.append(Step(
                op="aspirate" if r.kind == ASPIRATE else "dispense",
                labware=label,
                wells=well,
                volume_ul=float(r.volume) if r.volume else 0.0,
                liquid_class=r.liquid_class,
            ))
        elif r.kind == WASH:
            p.steps.append(Step(op="drop_tips", labware=""))
    return p


def describe(path: str) -> str:
    recs, stats = parse_file(path)
    lines = [f"文件: {path}"]
    kinds = {k: v for k, v in stats.items() if k != "__SIGNATURE__"}
    lines.append("记录统计: " + ", ".join(f"{k}×{v}" for k, v in sorted(kinds.items())))
    if stats.get("__SIGNATURE__"):
        lines.append("末尾含审计签名（F<hex>），已识别并跳过")
    n = 0
    for r in recs:
        if r.kind == "__SIGNATURE__":
            continue
        if n >= 8:
            lines.append("  ...")
            break
        if r.kind in (ASPIRATE, DISPENSE):
            lines.append(f"  {r.kind}  {r.rack_label or r.rack_type or '?'}  "
                         f"{r.position}  {r.volume} µl  lc={r.liquid_class or '-'}  tm={r.tip_mask or '-'}")
        else:
            lines.append(f"  {r.kind}")
        n += 1
    return "\n".join(lines)



