# -*- coding: utf-8 -*-
"""自然语言层独立验收跑分器（只读被测代码，不改它）。

用法：
  python tools\nl_acceptance.py                 # 跑全量语料 + 打分
  python tools\nl_acceptance.py --only H01,E02  # 只跑几条
  python tools\nl_acceptance.py --e2e 10        # 另外跑 10 条端到端（NL->gwl->三维->校验）
  python tools\nl_acceptance.py --json out\acc\scores.json

判分口径（与 docs/33 一致）：
  通过率   = PASS / 总数
  误放率   = 该拒却过 / 该拒数        ← 最重要
  误拒率   = 该过却拒(or 崩) / 该过数
  静默改写 = 产物字段 != 用户原话，且 stdout 里没有任何提示行说明这个改动

证据全部落盘：out\acc\nl\<id>.out.txt（原始 stdout）、out\acc\nl\<id>.gwl（产物）。
"""
from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORPUS = os.path.join(ROOT, "tests", "nl_acceptance", "corpus_core.jsonl")
OUTDIR = os.path.join(ROOT, "out", "acc", "nl")
PY = sys.executable

FIELDS = ("volume", "ops", "labware", "steps", "validate", "gwl")
RE_HDR = re.compile(r"^(volume|ops|labware|steps|validate|gwl|re-parse)\s*:\s*(.*)$")
RE_VALIDATE = re.compile(r"ok=(\w+)\s+errors=(\d+)\s+warnings=(\d+)")
RE_ERRCODE = re.compile(r"(?:❌|⚠️?)\s*([a-z_]+)\s*\[")
RE_STEP = re.compile(r"^\s+(\d\d)\s+(\w+)\s+(.*)$")
RE_OPJSON = re.compile(r"^\s{4}(\{.*\})\s*$")
RE_TIPMASK = re.compile(r"^[ADW]\d?;.*$")


def _decode(b: bytes) -> str:
    for enc in ("utf-8", "gbk", "cp1252"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    return b.decode("utf-8", "replace")


def load_corpus(path=CORPUS):
    rows = []
    with io.open(path, encoding="utf-8-sig") as f:
        for ln, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as e:
                raise SystemExit("语料第 %d 行不是合法 JSON：%s" % (ln, e))
    return rows


def run_nl2gwl(text: str, gwl_path: str):
    """跑被测系统的 CLI 入口，返回 (stdout, stderr, returncode)。"""
    cmd = [PY, "-X", "utf8", os.path.join(ROOT, "tools", "nl2gwl.py"), text, "--out", gwl_path]
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, env=env, timeout=300)
    return _decode(p.stdout), _decode(p.stderr), p.returncode

def parse_out(stdout: str, stderr: str, rc: int):
    """把 nl2gwl 的 stdout 拆成结构化结果。"""
    r = {
        "rc": rc,
        "crash": ("Traceback (most recent call last)" in stdout + stderr),
        "crash_msg": "",
        "ops": [],
        "steps": [],
        "step_count": None,
        "ok": None,
        "errors": None,
        "warnings": None,
        "err_codes": [],
        "notes": [],
        "unparsed": [],
        "disclosure": [],
        "volume_hdr": None,
        "channels_hdr": None,
        "wells_hdr": None,
        "change_tips_hdr": None,
        "gwl_lines": [],
        "tip_boxes": [],
    }
    if r["crash"]:
        m = re.findall(r"^\w*(?:Error|Exception):.*$", stdout + stderr, re.M)
        r["crash_msg"] = m[-1].strip() if m else "?"
    in_ops = False
    for raw in stdout.splitlines():
        line = raw.rstrip()
        if line.startswith("ops "):
            in_ops = True
            continue
        if in_ops:
            m = RE_OPJSON.match(line)
            if m:
                try:
                    r["ops"].append(json.loads(m.group(1)))
                    continue
                except json.JSONDecodeError:
                    pass
            if line.strip():
                in_ops = False
        if line.startswith("volume "):
            body = line.split(":", 1)[1]
            r["volume_hdr"] = body.strip()
            m = re.search(r"channels=(\d+)", body)
            if m:
                r["channels_hdr"] = int(m.group(1))
            m = re.search(r"wells=(\S*)", body)
            if m:
                r["wells_hdr"] = m.group(1)
            m = re.search(r"change_tips=(\w+)", body)
            if m:
                r["change_tips_hdr"] = m.group(1)
        if line.startswith("steps "):
            m = re.search(r":\s*(\d+)\s*$", line)
            if m:
                r["step_count"] = int(m.group(1))
        if line.startswith("validate "):
            m = RE_VALIDATE.search(line)
            if m:
                r["ok"] = (m.group(1) == "True")
                r["errors"] = int(m.group(2))
                r["warnings"] = int(m.group(3))
        for m in RE_ERRCODE.finditer(line):
            r["err_codes"].append(m.group(1))
        st = RE_STEP.match(raw)
        if st:
            r["steps"].append(st.group(2))
        if line.startswith("note "):
            txt = line.split(":", 1)[1].strip()
            r["notes"].append(txt)
            r["disclosure"].append(txt)
        elif line.startswith("UNPARSED "):
            txt = line.split(":", 1)[1].strip()
            r["unparsed"].append(txt)
            r["disclosure"].append(txt)
        elif line.strip().startswith("⚠") or line.strip().startswith("❌"):
            r["disclosure"].append(line.strip())
        elif line.strip().startswith("注意"):
            r["disclosure"].append(line.strip())
        elif "提示 :" in line:
            r["disclosure"].append(line.strip())
        m = re.search(r"tip_box='([^']*)'", line)
        if m:
            r["tip_boxes"].append(m.group(1))
    # 有些提示（例如「注意：TipMask 只到 128」）走的是 stderr，
    # 提示信息必须两路都收，否则会把「已明示」误判成「静默」。
    for raw in stderr.splitlines():
        line = raw.strip()
        if not line:
            continue
        if (line.startswith("注意") or line.startswith("⚠")
                or line.startswith("❌") or "提示 :" in line):
            r["disclosure"].append(line)
            r["stderr_notice"] = r.get("stderr_notice", 0) + 1
    r["disclosure_text"] = "\n".join(r["disclosure"])
    return r


def read_gwl(path):
    if not os.path.exists(path):
        return []
    with io.open(path, encoding="utf-8-sig") as f:
        return [ln.rstrip("\r\n") for ln in f if ln.strip()]


def gwl_facts(lines):
    """统计 gwl 记录与 tipmask。"""
    rec = {"C": 0, "A": 0, "D": 0, "W": 0, "F": 0, "other": 0}
    masks = []
    for ln in lines:
        head = ln[0]
        if head in rec:
            rec[head] += 1
        else:
            rec["other"] += 1
        if head in "AD":
            parts = ln.split(";")
            if len(parts) >= 10:
                try:
                    masks.append(int(parts[-2]))
                except ValueError:
                    pass
    rec["total"] = sum(rec.values())
    rec["masks"] = masks
    rec["max_mask"] = max(masks) if masks else None
    return rec

# ---------------------------------------------------------------- 判分
def check_asserts(case, res, gwl, facts):
    """返回 (failed_list, detail_dict)。failed_list 空 = 交付语义正确。"""
    a = case.get("assert") or {}
    good, bad = {}, []

    def take(key, value):
        good[key] = value

    ops = res["ops"]
    if "n_ops" in a:
        take("n_ops", len(ops))
        if len(ops) != a["n_ops"]:
            bad.append("n_ops: 期望 %d，实际 %d" % (a["n_ops"], len(ops)))
    if "op_types" in a:
        got = [o.get("op") for o in ops]
        take("op_types", got)
        if got != a["op_types"]:
            bad.append("op_types: 期望 %s，实际 %s" % (a["op_types"], got))
    if "op_wells" in a:
        got = [o.get("wells") for o in ops]
        take("op_wells", got)
        exp = a["op_wells"]
        for i, e in enumerate(exp):
            if e is None:
                continue
            if i >= len(got) or got[i] != e:
                bad.append("op_wells[%d]: 期望 %s，实际 %s"
                           % (i, e, got[i] if i < len(got) else "(缺)"))
    if "op_vols" in a:
        got = [o.get("volume_ul") for o in ops]
        take("op_vols", got)
        for i, e in enumerate(a["op_vols"]):
            if i >= len(got) or got[i] is None or abs(float(got[i]) - float(e)) > 1e-6:
                bad.append("op_vols[%d]: 期望 %s，实际 %s"
                           % (i, e, got[i] if i < len(got) else "(缺)"))
    if "op_channels" in a:
        got = [o.get("channels") for o in ops]
        take("op_channels", got)
        for i, e in enumerate(a["op_channels"]):
            if i >= len(got) or got[i] != e:
                bad.append("op_channels[%d]: 期望 %s，实际 %s"
                           % (i, e, got[i] if i < len(got) else "(缺)"))
    if "op_cycles" in a:
        got = [o.get("cycles") for o in ops]
        take("op_cycles", got)
        for i, e in enumerate(a["op_cycles"]):
            if i >= len(got) or got[i] != e:
                bad.append("op_cycles[%d]: 期望 %s，实际 %s"
                           % (i, e, got[i] if i < len(got) else "(缺)"))
    if "op_levels" in a:
        got = [o.get("levels") for o in ops]
        take("op_levels", got)
        for i, e in enumerate(a["op_levels"]):
            if i >= len(got) or got[i] != e:
                bad.append("op_levels[%d]: 期望 %s，实际 %s"
                           % (i, e, got[i] if i < len(got) else "(缺)"))
    if "op_prefill" in a:
        got = [o.get("prefill") or o.get("prefill_ul") for o in ops]
        take("op_prefill", got)
        for i, e in enumerate(a["op_prefill"]):
            if i >= len(got) or got[i] != e:
                bad.append("op_prefill[%d]: 期望 %s，实际 %s"
                           % (i, e, got[i] if i < len(got) else "(缺)"))
    if "op_change_tips" in a:
        got = [o.get("change_tips") for o in ops]
        take("op_change_tips", got)
        for i, e in enumerate(a["op_change_tips"]):
            if i >= len(got) or got[i] != e:
                bad.append("op_change_tips[%d]: 期望 %s，实际 %s"
                           % (i, e, got[i] if i < len(got) else "(缺)"))
    if a.get("op_same_dest"):
        dests = [(o.get("to"), o.get("wells")) for o in ops]
        take("op_dests", dests)
        if len(set(dests)) > 1:
            bad.append("op_same_dest: 「汇总」应进同一目标孔，实际 %s" % (dests,))
    if "gwl_records" in a:
        take("gwl_records", facts["total"])
        if facts["total"] != a["gwl_records"]:
            bad.append("gwl_records: 期望 %d，实际 %d" % (a["gwl_records"], facts["total"]))
    if "max_tipmask" in a:
        take("max_tipmask", facts["max_mask"])
        if facts["max_mask"] is None or facts["max_mask"] > a["max_tipmask"]:
            bad.append("max_tipmask: 上限 %d，实际 %s" % (a["max_tipmask"], facts["max_mask"]))
    if "steps_eq" in a:
        take("steps_eq", res["step_count"])
        if res["step_count"] != a["steps_eq"]:
            bad.append("steps_eq(IR 语句数): 期望 %d，实际 %s" % (a["steps_eq"], res["step_count"]))
    if "wells_cover" in a:
        nch = 8
        for o in ops:
            if o.get("channels"):
                nch = int(o["channels"])
                break
        covered = set()
        for ln in gwl:
            if ln[:1] in "AD":
                parts = ln.split(";")
                try:
                    w0 = int(parts[4])
                except (IndexError, ValueError):
                    continue
                for k in range(nch):
                    covered.add(w0 + k)
        take("wells_cover", len(covered))
        if len(covered) != a["wells_cover"]:
            bad.append("wells_cover(实际覆盖孔数): 期望 %d，实际 %d"
                       % (a["wells_cover"], len(covered)))
    if a.get("ad_wells_align"):
        last_a = None
        bad_pairs = []
        for ln in gwl:
            h = ln[:1]
            parts = ln.split(";")
            if h == "A" and len(parts) > 4:
                last_a = parts[4]
            elif h == "D" and len(parts) > 4:
                if last_a is not None and parts[4] != last_a:
                    bad_pairs.append((last_a, parts[4]))
                last_a = None
            elif h == "W":
                last_a = None
        take("ad_pairs_mismatch", bad_pairs)
        if bad_pairs:
            bad.append("ad_wells_align: A/D 首孔不一致 %s" % (bad_pairs[:3],))
    if "gwl_has" in a:
        blob = "\n".join(gwl)
        for s in a["gwl_has"]:
            if s not in blob:
                bad.append("gwl_has: 产物里找不到 %r" % s)
    if "gwl_not" in a:
        blob = "\n".join(gwl)
        for s in a["gwl_not"]:
            if s in blob:
                bad.append("gwl_not: 产物里不该出现 %r" % s)
    if "error_codes_any" in a:
        take("err_codes", res["err_codes"])
        if not (set(a["error_codes_any"]) & set(res["err_codes"])):
            bad.append("error_codes_any: 期望含 %s 之一，实际 %s"
                       % (a["error_codes_any"], res["err_codes"]))
    if "must_mention" in a:
        for s in a["must_mention"]:
            if s not in res["disclosure_text"]:
                bad.append("must_mention: 提示里必须出现 %r" % s)
    return bad, good


def silent_rewrites(case, res, facts):
    """产物字段 != 用户原话，且没有任何提示行说明 → 静默改写。"""
    d = case.get("declared") or {}
    if not d:
        return []
    if res["ok"] is not True or not res["ops"]:
        return []
    ops = res["ops"]
    dis = res["disclosure_text"]
    out = []

    def disclosed(val, field=None):
        # 「未指定孔位/未指定通道数」这类提示与用户原话冲突时不算披露：
        # 用户明明写了孔位，系统却说「未指定」，等于把静默回落伪装成合理默认。
        lie = {"wells": "未指定孔位", "channels": "未指定通道数"}.get(field)
        if lie and lie in dis:
            return False
        for form in (str(val), str(val).rstrip("0").rstrip(".") if isinstance(val, float) else str(val)):
            if form and form in dis:
                return True
        return False

    if d.get("vol_ul") is not None:
        vols = [o.get("volume_ul") for o in ops]
        if not any(v is not None and abs(float(v) - float(d["vol_ul"])) < 1e-6 for v in vols):
            if not any(disclosed(v) for v in vols if v is not None):
                out.append("体积：原话 %s µL → 产物 %s µL，无提示" % (d["vol_ul"], vols))
    if d.get("wells") is not None:
        got = [o.get("wells") for o in ops]
        if got and all(g != d["wells"] for g in got):
            if not any(disclosed(g, "wells") for g in got):
                out.append("孔位：原话 %r → 产物 %s，无提示" % (d["wells"], got))
    if d.get("channels") is not None:
        got = [o.get("channels") for o in ops]
        if got and all(g != d["channels"] for g in got):
            if not any(disclosed(g, "channels") for g in got):
                out.append("通道：原话 %s → 产物 %s，无提示" % (d["channels"], got))
    if d.get("n_ops") is not None and len(ops) != d["n_ops"]:
        if not disclosed(len(ops)):
            out.append("操作数：原话 %s 个 → 产物 %d 个，无提示" % (d["n_ops"], len(ops)))
    if d.get("change_tips") is not None:
        got = [o.get("change_tips") for o in ops]
        if got and all(g != d["change_tips"] for g in got):
            if not disclosed(d["change_tips"]):
                out.append("换枪头：原话 %s → 产物 %s，无提示" % (d["change_tips"], got))
    return out

# ---------------------------------------------------------------- 单条判分
def grade_row(case, res, gwl, facts):
    exp = case["expect"]
    accepted = (res["ok"] is True) and bool(res["ops"]) and not res["crash"]
    bad, good = check_asserts(case, res, gwl, facts)
    silent = silent_rewrites(case, res, facts)
    row = {
        "id": case["id"],
        "tier": case["tier"],
        "layer": case["layer"],
        "lang": case["lang"],
        "text": case["text"],
        "expect": exp,
        "accepted": accepted,
        "crash": res["crash"],
        "crash_msg": res["crash_msg"],
        "errors": res["errors"],
        "warnings": res["warnings"],
        "n_ops": len(res["ops"]),
        "op_types": [o.get("op") for o in res["ops"]],
        "op_wells": [o.get("wells") for o in res["ops"]],
        "op_vols": [o.get("volume_ul") for o in res["ops"]],
        "op_channels": [o.get("channels") for o in res["ops"]],
        "gwl_records": facts["total"],
        "max_tipmask": facts["max_mask"],
        "err_codes": res["err_codes"],
        "silent": silent,
        "assert_fails": bad,
        "detail": good,
        "note": case.get("note", ""),
    }
    if exp == "accept":
        if accepted:
            row["status"] = "PASS" if not bad else "SEM_FAIL"
        else:
            row["status"] = "FALSE_REJECT"
    else:
        if accepted:
            row["status"] = "FALSE_PASS"
        else:
            row["status"] = "PASS"
    row["reject_mode"] = ""
    if row["status"] == "PASS" and exp == "reject":
        row["reject_mode"] = "CRASH" if res["crash"] else "NORMAL"
        if bad:
            row["reject_mode"] += "+原因不符"
    if row["status"] == "FALSE_REJECT" and res["crash"]:
        row["reject_mode"] = "CRASH"
    return row


STATUS_CN = {
    "PASS": "通过",
    "SEM_FAIL": "过但意思错",
    "FALSE_PASS": "误放",
    "FALSE_REJECT": "误拒",
}


def run_corpus(cases):
    os.makedirs(OUTDIR, exist_ok=True)
    rows = []
    for c in cases:
        cid = c["id"]
        gwl_path = os.path.join(OUTDIR, cid + ".gwl")
        if os.path.exists(gwl_path):
            os.remove(gwl_path)
        out, err, rc = run_nl2gwl(c["text"], gwl_path)
        io.open(os.path.join(OUTDIR, cid + ".out.txt"), "w", encoding="utf-8").write(
            "$ python tools\\nl2gwl.py %r --out %s\n[rc=%d]\n--- STDOUT ---\n%s\n--- STDERR ---\n%s"
            % (c["text"], gwl_path, rc, out, err))
        res = parse_out(out, err, rc)
        gwl = read_gwl(gwl_path)
        facts = gwl_facts(gwl)
        rows.append(grade_row(c, res, gwl, facts))
    return rows


def summarize(rows):
    total = len(rows)
    exp_acc = [r for r in rows if r["expect"] == "accept"]
    exp_rej = [r for r in rows if r["expect"] == "reject"]
    cnt = {}
    for r in rows:
        cnt[r["status"]] = cnt.get(r["status"], 0) + 1
    silent_rows = [r for r in rows if r["silent"]]
    crash_rows = [r for r in rows if r["crash"]]
    s = {
        "total": total,
        "expect_accept": len(exp_acc),
        "expect_reject": len(exp_rej),
        "PASS": cnt.get("PASS", 0),
        "SEM_FAIL": cnt.get("SEM_FAIL", 0),
        "FALSE_PASS": cnt.get("FALSE_PASS", 0),
        "FALSE_REJECT": cnt.get("FALSE_REJECT", 0),
        "pass_rate": round(cnt.get("PASS", 0) / total, 4) if total else 0,
        "false_pass_rate": round(cnt.get("FALSE_PASS", 0) / len(exp_rej), 4) if exp_rej else 0,
        "false_reject_rate": round(cnt.get("FALSE_REJECT", 0) / len(exp_acc), 4) if exp_acc else 0,
        "sem_fail_rate": round(cnt.get("SEM_FAIL", 0) / len(exp_acc), 4) if exp_acc else 0,
        "silent_rows": len(silent_rows),
        "silent_events": sum(len(r["silent"]) for r in rows),
        "crash_rows": len(crash_rows),
        "crash_ids": [r["id"] for r in crash_rows],
    }
    by_layer = {}
    by_tier = {}
    for r in rows:
        for key, bucket in (("layer", by_layer), ("tier", by_tier)):
            k = r[key]
            b = bucket.setdefault(k, {"n": 0, "PASS": 0, "SEM_FAIL": 0,
                                      "FALSE_PASS": 0, "FALSE_REJECT": 0, "silent": 0})
            b["n"] += 1
            b[r["status"]] = b.get(r["status"], 0) + 1
            if r["silent"]:
                b["silent"] += 1
    s["by_layer"] = by_layer
    s["by_tier"] = by_tier
    return s


def print_table(rows, s):
    print("=" * 108)
    print("自然语言层验收：%d 条语料（该过 %d / 该拒 %d）"
          % (s["total"], s["expect_accept"], s["expect_reject"]))
    print("=" * 108)
    print("%-6s %-10s %-8s %-4s %-4s %-6s %-6s %s"
          % ("id", "分类", "判定", "ops", "步数", "校验", "静默", "说明"))
    print("-" * 108)
    for r in rows:
        mark = {"PASS": "  OK", "SEM_FAIL": " 语义", "FALSE_PASS": " 误放",
                "FALSE_REJECT": " 误拒"}[r["status"]]
        why = ""
        if r["assert_fails"]:
            why = r["assert_fails"][0][:60]
        elif r["silent"]:
            why = r["silent"][0][:60]
        elif r["reject_mode"]:
            why = "拒绝方式=" + r["reject_mode"]
        print("%-6s %-10s %-6s %-4d %-4s %-6s %-6s %s"
              % (r["id"], r["tier"], mark, r["n_ops"],
                 r["gwl_records"], ("ok" if r["accepted"] else "拒"),
                 ("静默%d" % len(r["silent"])) if r["silent"] else "-", why))
    print("-" * 108)
    print("通过率      %.1f%%   (%d/%d)" % (s["pass_rate"] * 100, s["PASS"], s["total"]))
    print("误放率      %.1f%%   (%d/%d)  ← 该拒却过" % (s["false_pass_rate"] * 100, s["FALSE_PASS"], s["expect_reject"]))
    print("误拒率      %.1f%%   (%d/%d)  ← 该过却拒" % (s["false_reject_rate"] * 100, s["FALSE_REJECT"], s["expect_accept"]))
    print("过但意思错  %.1f%%   (%d/%d)" % (s["sem_fail_rate"] * 100, s["SEM_FAIL"], s["expect_accept"]))
    print("静默改写    %d 条 / %d 处" % (s["silent_rows"], s["silent_events"]))
    print("崩溃        %d 条  %s" % (s["crash_rows"], ", ".join(s["crash_ids"])))

# ---------------------------------------------------------------- 端到端抽查
E2E_IDS = ["A01", "D04", "D05", "D08", "E01", "E05", "H02", "I01", "J01", "G01"]


def run_one_shot(cid, text):
    d = os.path.join(ROOT, "out", "acc", "e2e", cid)
    os.makedirs(d, exist_ok=True)
    cmd = [PY, "-X", "utf8", os.path.join(ROOT, "tools", "one_shot.py"), text,
           "--out-dir", d, "--tag", cid]
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    try:
        p = subprocess.run(cmd, cwd=ROOT, capture_output=True, env=env, timeout=600)
    except subprocess.TimeoutExpired:
        return {"id": cid, "error": "timeout", "out": "", "gwl": []}
    out = _decode(p.stdout)
    err = _decode(p.stderr)
    gwl = read_gwl(os.path.join(d, cid + ".gwl"))
    r = {"id": cid, "text": text, "rc": p.returncode, "out": out, "err": err,
         "gwl": gwl, "dir": d}
    m = re.search(r"操作\s*:\s*(\[.*?\])", out)
    r["ops"] = m.group(1) if m else ""
    m = re.search(r"校验\s*:\s*(\S+?（[^）]*）)", out)
    r["validate"] = m.group(1) if m else ""
    m = re.search(r"动画\s*:\s*(\d+)\s*帧\s*/\s*(\d+)\s*事件\s*/\s*搬板\s*(\d+)\s*件，臂=(\w+)", out)
    if m:
        r["frames"], r["events"], r["moves"], r["arm"] = (
            int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4))
    else:
        r["frames"] = r["events"] = r["moves"] = None
        r["arm"] = ""
    r["grammar_ok"] = ("语法: PASS" in out)
    r["records"] = gwl_facts(gwl)["total"]
    return r


def e2e_report(cases):
    by_id = {c["id"]: c for c in cases}
    rows = []
    for cid in E2E_IDS:
        c = by_id.get(cid)
        if not c:
            continue
        r = run_one_shot(cid, c["text"])
        ref = os.path.join(OUTDIR, cid + ".gwl")
        ref_lines = read_gwl(ref)
        if not ref_lines:
            r["same_as_cli"] = "CLI无产物"
        elif ref_lines == r.get("gwl", []):
            r["same_as_cli"] = "一致"
        else:
            r["same_as_cli"] = "不一致"
        r["expect"] = c["expect"]
        r["note"] = c.get("note", "")
        io.open(os.path.join(OUTDIR, "e2e_" + cid + ".out.txt"), "w", encoding="utf-8").write(
            r.get("out", "") + "\n--- STDERR ---\n" + r.get("err", ""))
        rows.append(r)
    return rows


def xcheck(cases):
    """与厂商资产/校验器交叉核对（真实仪器执行 N/A）。"""
    by_id = {c["id"]: c for c in cases}
    out = []
    for cid in ("A01", "D05", "H02"):
        ref = os.path.join(OUTDIR, cid + ".gwl")
        if not os.path.exists(ref):
            continue
        item = {"id": cid, "gwl": ref, "checks": []}
        for tool, args in (("check_gwl_grammar.py", [ref]), ("check_gwl_conformance.py", [ref])):
            cmd = [PY, "-X", "utf8", os.path.join(ROOT, "tools", tool)] + args
            env = dict(os.environ, PYTHONIOENCODING="utf-8")
            try:
                p = subprocess.run(cmd, cwd=ROOT, capture_output=True, env=env, timeout=180)
                item["checks"].append({
                    "tool": tool, "rc": p.returncode,
                    "out": (_decode(p.stdout) + _decode(p.stderr)).strip()[-500:]})
            except subprocess.TimeoutExpired:
                item["checks"].append({"tool": tool, "rc": -1, "out": "timeout"})
        out.append(item)
    return out


def write_md(s, rows, e2e, xc, path):
    L = []
    A = L.append
    A("# 自然语言层独立验收报告（docs/33）")
    A("")
    A("> 复核命令：`python tools\\nl_acceptance.py`　语料：`tests\\nl_acceptance\\corpus_core.jsonl`")
    A("> 原始输出：`out\\acc\\nl\\<id>.out.txt`　产物：`out\\acc\\nl\\<id>.gwl`")
    A("")
    A("## 一、分数")
    A("")
    A("| 指标 | 值 | 分子/分母 |")
    A("|---|---|---|")
    A("| 通过率 | %.1f%% | %d / %d |" % (s["pass_rate"] * 100, s["PASS"], s["total"]))
    A("| **误放率** | %.1f%% | %d / %d |" % (s["false_pass_rate"] * 100, s["FALSE_PASS"], s["expect_reject"]))
    A("| 误拒率 | %.1f%% | %d / %d |" % (s["false_reject_rate"] * 100, s["FALSE_REJECT"], s["expect_accept"]))
    A("| 过但意思错 | %.1f%% | %d / %d |" % (s["sem_fail_rate"] * 100, s["SEM_FAIL"], s["expect_accept"]))
    A("| 静默改写 | %d 条 / %d 处 | — |" % (s["silent_rows"], s["silent_events"]))
    A("| 崩溃 | %d 条 | %s |" % (s["crash_rows"], ", ".join(s["crash_ids"])))
    A("")
    A("## 二、按层归因")
    A("")
    A("| 层 | 条数 | 通过 | 过但意思错 | 误放 | 误拒 | 静默改写 |")
    A("|---|---|---|---|---|---|---|")
    for k, b in sorted(s["by_layer"].items()):
        A("| %s | %d | %d | %d | %d | %d | %d |" % (
            k, b["n"], b.get("PASS", 0), b.get("SEM_FAIL", 0),
            b.get("FALSE_PASS", 0), b.get("FALSE_REJECT", 0), b["silent"]))
    A("")
    A("## 三、按语料分类")
    A("")
    A("| 分类 | 条数 | 通过 | 过但意思错 | 误放 | 误拒 | 静默改写 |")
    A("|---|---|---|---|---|---|---|")
    for k, b in sorted(s["by_tier"].items()):
        A("| %s | %d | %d | %d | %d | %d | %d |" % (
            k, b["n"], b.get("PASS", 0), b.get("SEM_FAIL", 0),
            b.get("FALSE_PASS", 0), b.get("FALSE_REJECT", 0), b["silent"]))
    A("")
    A("## 四、逐条结果")
    A("")
    A("| id | 分类 | 期望 | 判定 | ops | 步数 | 校验 | 静默 | 说明 |")
    A("|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        why = ""
        if r["assert_fails"]:
            why = r["assert_fails"][0]
        elif r["silent"]:
            why = r["silent"][0]
        elif r["reject_mode"]:
            why = "拒绝方式=" + r["reject_mode"]
        A("| %s | %s | %s | %s | %d | %s | %s | %s | %s |" % (
            r["id"], r["tier"], r["expect"], STATUS_CN[r["status"]], r["n_ops"],
            r["gwl_records"], "ok" if r["accepted"] else "拒",
            ("%d" % len(r["silent"])) if r["silent"] else "-",
            why.replace("|", "/")[:110]))
    A("")
    A("## 五、端到端抽查（NL → gwl → 三维 → 校验）")
    A("")
    A("| id | 操作 | gwl记录 | 步/事件 | 臂 | 语法 | 与CLI产物一致 | 校验 |")
    A("|---|---|---|---|---|---|---|---|")
    for r in e2e:
        A("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
            r["id"], r.get("ops", ""), r.get("records", ""),
            "%s/%s" % (r.get("frames"), r.get("events")), r.get("arm", ""),
            "PASS" if r.get("grammar_ok") else "FAIL",
            r.get("same_as_cli", "?"), r.get("validate", "")))
    A("")
    A("## 六、交叉核对")
    A("")
    for it in xc:
        A("### %s" % it["id"])
        for c in it["checks"]:
            A("- `%s` rc=%s：%s" % (c["tool"], c["rc"], c["out"].replace("\n", " ")[:300]))
        A("")
    io.open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def main(argv):
    only = None
    want_e2e = False
    md_path = os.path.join(ROOT, "out", "acc", "nl_scores.md")
    json_path = os.path.join(ROOT, "out", "acc", "nl_scores.json")
    for i, a in enumerate(argv):
        if a == "--only" and i + 1 < len(argv):
            only = set(x.strip() for x in argv[i + 1].split(",") if x.strip())
        if a == "--e2e":
            want_e2e = True
        if a == "--json" and i + 1 < len(argv):
            json_path = argv[i + 1]
        if a == "--md" and i + 1 < len(argv):
            md_path = argv[i + 1]
    corpus_path = CORPUS
    for i, a2 in enumerate(argv):
        if a2 == "--corpus" and i + 1 < len(argv):
            corpus_path = argv[i + 1]
    cases = load_corpus(corpus_path)
    if only:
        cases = [c for c in cases if c["id"] in only]
    rows = run_corpus(cases)
    s = summarize(rows)
    print_table(rows, s)
    e2e, xc = [], []
    if want_e2e:
        print("")
        print("端到端抽查 %d 条……" % len(E2E_IDS))
        e2e = e2e_report(load_corpus(corpus_path))
        xc = xcheck(load_corpus(corpus_path))
        print("%-6s %-24s %-8s %-10s %-6s %-6s %s"
              % ("id", "操作", "记录", "步/事件", "臂", "语法", "与CLI一致"))
        for r in e2e:
            print("%-6s %-24s %-8s %-10s %-6s %-6s %s"
                  % (r["id"], str(r.get("ops", ""))[:24], r.get("records", ""),
                     "%s/%s" % (r.get("frames"), r.get("events")), r.get("arm", ""),
                     "PASS" if r.get("grammar_ok") else "FAIL",
                     r.get("same_as_cli", "?")))
    os.makedirs(os.path.dirname(json_path) or ".", exist_ok=True)
    payload = {"summary": s, "rows": rows, "e2e": [
        {k: v for k, v in r.items() if k not in ("out", "err", "gwl")} for r in e2e],
        "xcheck": xc}
    io.open(json_path, "w", encoding="utf-8").write(
        json.dumps(payload, ensure_ascii=False, indent=1))
    write_md(s, rows, e2e, xc, md_path)
    print("")
    print("明细 JSON : %s" % json_path)
    print("Markdown  : %s" % md_path)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
