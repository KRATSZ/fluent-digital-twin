# -*- coding: utf-8 -*-
"""用组件声明尺寸 .xcmp 的 CarrierOrLabwareTemplate/Dimension（毫米）交叉验证网格 bbox。

  python review_mesh_units.py [N]     # N=0 -> 全量唯一尺寸网格；默认 20（种子固定）

重要前提（本脚本第一步就会打印）：同一个 mesh guid 可能被**多个尺寸不同**的组件
引用（实际数据里 ff476730 被 9 个不同尺寸的组件引用），这时「Dimension ↔ 网格
bbox」根本不可判。所以只在「该网格所有引用组件声明同一尺寸」时才比。

比对口径：
  * 同轴：mesh.size[i] 对 dim[i]
  * 三边排序：容忍轴序不同（导出轴置换）
容差 ±3%。另做「单位错」假设检验（差 1000 倍 / 1/1000）。
"""

from __future__ import annotations

import glob
import json
import os
import random
import sys
import tempfile
import xml.etree.ElementTree as ET

CMP_DIR = r"C:\ProgramData\Tecan\VisionX\DataBase\SystemSpecific\Worktable\Components"
ASSETS = r"D:\RE\fluentai-ot\assets\meshes"
TOL = 0.03


def loc(tag):
    return tag.split("}")[-1]


def parse_xcmp(path):
    try:
        root = ET.parse(path).getroot()
    except Exception:                                           # noqa: BLE001
        return None
    out = dict(path=path, object_name=None, dim=None, renderer=None, refs=[])
    template = None
    for el in root.iter():
        if loc(el.tag) == "CarrierOrLabwareTemplate" and template is None:
            template = el
    scope = template if template is not None else root
    for el in scope.iter():
        t = loc(el.tag)
        if t == "Dimension" and out["dim"] is None:
            d = {}
            for c in el:
                d[loc(c.tag)] = float((c.text or "0").strip() or 0)
            if {"X", "Y", "Z"} <= set(d):
                out["dim"] = [d["X"], d["Y"], d["Z"]]
        elif t == "Renderer" and out["renderer"] is None:
            out["renderer"] = (el.text or "").strip()
    for el in root.iter():                       # ObjectName 在 Payload 层
        if loc(el.tag) == "ObjectName":
            out["object_name"] = (el.text or "").strip()
            break
    # Reference 是 Payload 的直接子节点（在 CarrierOrLabwareTemplate 之外），
    # 所以引用要在整个文档里收；尺寸/名字只在模板作用域里取。
    for el in root.iter():
        if loc(el.tag) != "Reference":
            continue
        g = ty = nm = None
        for c in el:
            ct = loc(c.tag)
            if ct == "Guid":
                g = (c.text or "").strip()
            elif ct == "TypeId":
                ty = (c.text or "").strip()
            elif ct == "ObjectName":
                nm = (c.text or "").strip()
        if g and (ty, g, nm) not in out["refs"]:
            out["refs"].append((ty, g, nm))
    return out


def axis_cmp(a, b):
    dev = []
    for i in range(3):
        base = b[i] if abs(b[i]) > 1e-9 else 1e-9
        dev.append((a[i] - b[i]) / base)
    return dev, all(abs(x) <= TOL for x in dev)


def main(argv):
    limit = int(argv[0]) if argv else 20
    cmps = [c for c in (parse_xcmp(f) for f in
                        sorted(glob.glob(os.path.join(CMP_DIR, "*.xcmp")))) if c]
    mesh_comp = {}
    n_refs = 0
    for c in cmps:
        for ty, g, nm in c["refs"]:
            if (ty or "").lower() == "worktablemesh":
                mesh_comp.setdefault(g, []).append(c)
                n_refs += 1
    print("xcmp=%d，WorktableMesh 引用=%d，被引用网格=%d"
          % (len(cmps), n_refs, len(mesh_comp)))

    uni, amb = {}, {}
    for g, v in mesh_comp.items():
        dims = {tuple(c["dim"]) for c in v if c["dim"]}
        if not dims:
            continue
        if len(dims) == 1:
            uni[g] = (list(next(iter(dims))), v)
        else:
            amb[g] = (sorted(dims), v)
    print("尺寸声明唯一（可判）的网格=%d，被多种尺寸复用（不可判）的网格=%d"
          % (len(uni), len(amb)))

    mine = {}
    tmp_all = os.path.join(tempfile.gettempdir(), "review_mesh_all.json")
    if os.path.exists(tmp_all):
        for r in json.load(open(tmp_all, encoding="utf-8")):
            if r.get("my_size"):
                mine[r["guid"]] = dict(size=r["my_size"], unit=r["my_unit"],
                                       raw_extent=r.get("raw_extent_max"))

    guids = sorted(uni)
    rnd = random.Random(20251031)
    pick = guids if (limit == 0 or limit >= len(guids)) else rnd.sample(guids, limit)
    rows = []
    for g in pick:
        jp = os.path.join(ASSETS, g + ".json")
        J = json.load(open(jp, encoding="utf-8")) if os.path.exists(jp) else {}
        auth_size = J.get("size")
        dim, comps = uni[g]
        rec = dict(guid=g, mesh_name=J.get("name"), dim=dim, auth_size=auth_size,
                   my_size=(mine.get(g) or {}).get("size"),
                   unit=J.get("unit"), raw_extent=(mine.get(g) or {}).get("raw_extent"),
                   n_comp=len(comps),
                   comp_names=[c["object_name"] for c in comps][:3],
                   renderers=sorted({c["renderer"] for c in comps})[:3])
        if auth_size:
            dev, ok = axis_cmp(auth_size, dim)
            rec["auth_dev"] = [round(x, 4) for x in dev]
            rec["auth_ok"] = ok
            rec["auth_sorted"] = [round(x, 4) for x in
                                  axis_cmp(sorted(auth_size), sorted(dim))[0]]
            rec["auth_sorted_ok"] = all(abs(x) <= TOL for x in rec["auth_sorted"])
        if rec.get("my_size"):
            dev2, ok2 = axis_cmp(rec["my_size"], dim)
            rec["my_dev"] = [round(x, 4) for x in dev2]
            rec["my_ok"] = ok2
        rows.append(rec)
        print("%s %-32s dim=%-22s mesh=%-22s mine=%-22s dev=%s %s"
              % (g[:8], (rec["mesh_name"] or "")[:32], dim, auth_size,
                 rec.get("my_size"), [round(x, 3) for x in rec.get("auth_dev", [0, 0, 0])],
                 "OK" if rec.get("auth_ok") else "<== 不符"))

    tmp = os.path.join(tempfile.gettempdir(), "review_mesh_units.json")
    json.dump(rows, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    okn = sum(1 for r in rows if r.get("auth_ok"))
    sok = sum(1 for r in rows if r.get("auth_sorted_ok") and not r.get("auth_ok"))
    bad = [r for r in rows if not r.get("auth_ok")]
    print("\n同轴 ±3%% 命中 %d/%d，仅排序后 ±3%% 命中 %d，不符 %d"
          % (okn, len(rows), sok, len(bad)))
    for r in bad:
        print("  BAD %s %-30s dim=%s mesh=%s dev=%s"
              % (r["guid"][:8], (r["mesh_name"] or "")[:30], r["dim"], r["auth_size"],
                 r.get("auth_dev")))
    print("单位错假设检验（差 1000 倍 / 1/1000）：")
    hits = 0
    for r in bad:
        if not r.get("auth_size"):
            continue
        a, d = r["auth_size"], r["dim"]
        for k in (1000.0, 0.001):
            if all(abs(a[i] / max(d[i], 1e-9) - k) < k * TOL for i in range(3)):
                print("  %s 疑似单位错 ×%g" % (r["guid"][:8], k))
                hits += 1
    print("  -> %d 件" % hits)
    print("wrote", tmp)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
