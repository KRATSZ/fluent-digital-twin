"""硬校验闸门。

按 goal 的硬约束实现四项必需检查：
  1. 孔位存在
  2. 体积不超孔容
  3. 枪头够用
  4. 源/目标都在台面上

另外做液体守恒跟踪（吸了多少、排了多少、有没有凭空变出来）。
"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from . import labware as lw
from .ir import Protocol, ValidationReport

MAX_SLOT = 32


def validate(p: Protocol) -> ValidationReport:
    r = ValidationReport()

    # ---------- 0. 基本结构 ----------
    if not p.labware:
        r.add("error", "no_labware", "台面上没有任何耗材")
    if not p.steps:
        r.add("error", "no_steps", "没有任何步骤")

    # 标签唯一
    seen: Dict[str, int] = {}
    for l in p.labware:
        if not l.label:
            r.add("error", "labware_no_label", "存在没有标签的耗材")
            continue
        if l.label in seen:
            r.add("error", "labware_dup", f"耗材标签重复：{l.label}")
        seen[l.label] = l.slot

    # 槽位唯一且在范围内
    slots: Dict[int, str] = {}
    for l in p.labware:
        if not (1 <= l.slot <= MAX_SLOT):
            r.add("error", "slot_range", f"{l.label} 的槽位 {l.slot} 超出 1..{MAX_SLOT}")
        if l.slot in slots:
            r.add("error", "slot_dup", f"槽位 {l.slot} 被 {slots[l.slot]} 和 {l.label} 同时占用")
        slots[l.slot] = l.label
        if l.rotation not in (0, 90, 180, 270):
            r.add("error", "rotation", f"{l.label} 的旋转角 {l.rotation} 非法（只允许 0/90/180/270）")

    # 耗材类型必须能识别
    types: Dict[str, lw.LabwareType] = {}
    for l in p.labware:
        t = lw.lookup(l.ltype)
        if t is None:
            r.add("error", "unknown_type",
                  f"未知耗材类型 {l.ltype!r}（可用：{', '.join(sorted(lw.CATALOG))}）")
        else:
            types[l.label] = t

    if not r.ok:
        return r   # 结构都不对，后面没法查

    # ---------- 1. 孔位存在 ----------
    for i, s in enumerate(p.steps):
        if s.op in ("get_tips", "drop_tips", "wash"):
            continue          # wash 是针清洗，不带耗材
        if not s.labware:
            r.add("error", "step_no_labware", f"步骤 {i} ({s.op}) 没有指定耗材", i)
            continue
        if s.labware not in types:
            r.add("error", "labware_not_on_deck",
                  f"步骤 {i} 引用了台面上不存在的耗材 {s.labware!r}", i)
            continue
        if s.op == "move":
            continue          # 搬板按整板移动，不需要孔位
        # 取和放是同一个耗材的同一孔：物理上等于白吸，且污染枪头
        prev = p.steps[i - 1] if i > 0 else None
        if (s.op == 'dispense' and prev is not None and prev.op == 'aspirate'
                and prev.labware == s.labware and prev.wells == s.wells):
            r.add("warning", "same_well_transfer",
                  f"步骤 {i} 把液体排回同一耗材的同一孔（{s.labware} {s.wells}）", i)
        if not s.wells:
            r.add("error", "step_no_wells", f"步骤 {i} ({s.op}) 没有指定孔位", i)
            continue
        t = types[s.labware]
        names = lw.parse_well_list(s.wells)
        if not names:
            r.add("error", "wells_empty", f"步骤 {i} 的孔位列表为空", i)
        for w in names:
            if not t.has_well(w):
                r.add("error", "well_not_exist",
                      f"步骤 {i} 孔位 {w} 不在 {s.labware}({t.name}) 上"
                      f"（有效范围 {t.row_letters[0]}1..{t.row_letters[t.rows-1]}{t.cols}）", i)

    # ---------- 2. 体积不超孔容 & 液体守恒 ----------
    # 默认：所有孔为空（0 µl）。用户通过 meta.initial_volume_ul 声明源液量：
    #   {"StockA[001]": 1500}                  -> 该板每个孔 1500 µl
    #   {"StockA[001]": {"A1": 1500, "B1": 800}} -> 按孔指定
    init: Dict[Tuple[str, str], float] = {}
    declared: Dict[str, bool] = {}
    for lab, t in types.items():
        if t.kind == "tips":
            continue
        declared[lab] = False
        for w in t.well_names():
            init[(lab, w)] = 0.0

    override = (p.meta or {}).get("initial_volume_ul") or {}
    for lab, spec in override.items():
        if lab not in types:
            r.add("warning", "init_volume_unknown_labware",
                  f"meta.initial_volume_ul 里提到台面上没有的耗材 {lab}")
            continue
        t = types[lab]
        if isinstance(spec, dict):
            for w, v in spec.items():
                key = (lab, w.upper())
                if key in init:
                    init[key] = float(v)
                else:
                    r.add("warning", "init_volume_bad_well",
                          f"meta.initial_volume_ul 里 {lab} 的孔 {w} 不存在")
        else:
            v = float(spec)
            for w in t.well_names():
                init[(lab, w)] = v
        declared[lab] = True

    carried = 0.0
    tips_mounted = 0
    warned_undeclared: Dict[str, bool] = {}

    for i, s in enumerate(p.steps):
        if s.op == "get_tips":
            lab = s.labware
            if lab and lab in types:
                t = types[lab]
                if t.kind != "tips":
                    r.add("warning", "nottipbox",
                          f"步骤 {i} 从非枪头盒 {lab} 取枪头", i)
                n = s.channels if s.channels is not None else 8
                if n > t.tip_count:
                    r.add("error", "tips_exhausted",
                          f"步骤 {i} 需要 {n} 个枪头，但 {lab} 只有 {t.tip_count} 个", i)
                tips_mounted += n
            else:
                if not lab:
                    r.add("error", "get_tips_no_labware", f"步骤 {i} 没有指定枪头盒", i)
            carried = 0.0
            continue

        if s.op == "drop_tips":
            tips_mounted = 0
            carried = 0.0
            continue

        if s.op in ("aspirate", "dispense"):
            if s.volume_ul is None:
                r.add("error", "no_volume", f"步骤 {i} ({s.op}) 没有指定体积", i)
                continue
            v = float(s.volume_ul)
            if v <= 0:
                r.add("error", "bad_volume", f"步骤 {i} 体积 {v} 必须 > 0", i)
                continue
            if v > 1000.0:
                r.add("warning", "big_volume",
                      f"步骤 {i} 单次 {v} µl 超过 FCA 1000µl 量程（需分次）", i)

            lab = s.labware
            if lab not in types:
                continue
            t = types[lab]
            names = lw.parse_well_list(s.wells)
            n_wells = max(1, len(names))
            channels = s.channels if s.channels is not None else n_wells
            # 吸液时可能有「多通道共用一个源孔」（如储液槽）：实际抽取量 = 体积 × 通道数
            # 排液时每个孔各自独立，仍按孔数算
            n_draw = max(n_wells, channels) if s.op == "aspirate" else n_wells
            total = v * n_draw

            if t.max_volume_ul > 0 and v > t.max_volume_ul:
                r.add("error", "over_capacity",
                      f"步骤 {i} 体积 {v} µl 超过 {t.name} 单孔建议上限 {t.max_volume_ul} µl", i)

            if s.op == "aspirate":
                if tips_mounted == 0:
                    r.add("error", "no_tips", f"步骤 {i} 吸液前没有装枪头", i)
                if 0 < tips_mounted < channels:
                    r.add("error", "channels_gt_tips",
                          f"步骤 {i} 用 {channels} 通道但只装了 {tips_mounted} 个枪头", i)
                if not declared.get(lab, False) and not warned_undeclared.get(lab):
                    warned_undeclared[lab] = True
                    r.add("warning", "undeclared_source",
                          f"{lab} 没有在 meta.initial_volume_ul 里声明初始液量，"
                          f"按未知液量处理（无法检查是否会吸空）")
                else:
                    # 共用源孔时，那个孔承担 v × 通道数
                    shared = (n_wells == 1 and channels > 1)
                    for w in names:
                        key = (lab, w)
                        if key not in init:
                            continue
                        take = v * channels if shared else v
                        if take > init[key] + 1e-6:
                            r.add("error", "insufficient_liquid",
                                  f"步骤 {i} 从 {lab} {w} 吸 {take:.0f} µl，"
                                  f"但只有 {init[key]:.0f} µl", i)
                        else:
                            init[key] -= take
                carried += total
            else:  # dispense
                if carried + 1e-6 < total:
                    r.add("error", "dispense_gt_carried",
                          f"步骤 {i} 要排 {total:.0f} µl，但枪头里只有 {carried:.0f} µl", i)
                for w in names:
                    key = (lab, w)
                    if key not in init:
                        continue
                    if t.max_volume_ul > 0 and init[key] + v > t.max_volume_ul + 1e-6:
                        r.add("error", "overflow",
                              f"步骤 {i} 往 {lab} {w} 排 {v} µl 会溢出"
                              f"（当前 {init[key]:.0f} + {v:.0f} > {t.max_volume_ul:.0f}）", i)
                    else:
                        init[key] += v
                carried = max(0.0, carried - total)

    # ---------- 3. 枪头够用 ----------
    for lab, t in types.items():
        if t.kind != "tips":
            continue
        used = 0
        for s in p.steps:
            if s.op == "get_tips" and s.labware == lab:
                used += (s.channels if s.channels is not None else 8)
        if used > t.tip_count:
            r.add("error", "tipbox_overuse",
                  f"{lab} 一共 {t.tip_count} 个枪头，协议累计需要 {used} 个")

    # ---------- 4. 源/目标都在台面上 ----------
    referenced = set()
    for s in p.steps:
        if s.labware:
            referenced.add(s.labware)
    for lab in referenced:
        if p.labware_by_label(lab) is None:
            r.add("error", "ref_missing_labware", f"协议引用了台面上没有的耗材 {lab}")
    for l in p.labware:
        if l.label not in referenced:
            r.add("warning", "unused_labware", f"耗材 {l.label} 摆在台面上但没被用到")

    # ---------- 收尾提示 ----------
    steps_without_tips = [i for i, s in enumerate(p.steps)
                          if s.op in ("aspirate", "dispense")]
    if steps_without_tips and not any(s.op == "get_tips" for s in p.steps):
        r.add("warning", "no_get_tips", "整个协议没有任何 get_tips，但存在吸/排液步骤")

    return r


def format_report(r: ValidationReport, limit: int = 12) -> str:
    lines = []
    if r.ok:
        lines.append(f"✅ 校验通过（{len(r.warnings)} 个警告）")
    else:
        lines.append(f"❌ 校验失败：{len(r.errors)} 个错误，{len(r.warnings)} 个警告")
    shown = 0
    for i in r.issues:
        if shown >= limit:
            break
        icon = "❌" if i.level == "error" else "⚠️"
        loc = f" [步骤 {i.step_index}]" if i.step_index is not None else ""
        lines.append(f"  {icon} {i.code}{loc}: {i.message}")
        shown += 1
    rest = len(r.issues) - shown
    if rest > 0:
        lines.append(f"  ...还有 {rest} 条同类问题未显示")
    return "\n".join(lines)


