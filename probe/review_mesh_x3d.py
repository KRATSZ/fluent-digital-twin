# -*- coding: utf-8 -*-
"""独立解析 .x3d（不复用 core/x3d.py），核对 part 数 / 三角形数 / 轴归属，
并验证「12 个纯 metadata 文件」到底有没有被解析器漏掉的几何节点。

与 core/x3d.py 的差异（本脚本更强）：
  * 支持元素级 USE（DEF 子树重放）
  * **支持 Coordinate/@USE**（作者代码里 900 个 Shape 因此被跳过）
  * 统计 IndexedFaceSet 多边形三角化丢面、-1 分隔异常

  python review_mesh_x3d.py [--file <path>] [--verbose]
"""

from __future__ import annotations
import os as _os  # 原厂路径：环境变量优先，缺省值与厂商默认安装位一致
def _envpath(var, default):
    return _os.environ.get(var) or default

import glob
import json
import os
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter

META_DIR = _envpath('FLUENT_META', _envpath('FLUENT_META', 'C:\\Program Files (x86)\\Common Files\\Tecan\\Core\\Recent\\Data\\meta'))
MOD_ASSETS = r"<repo>\assets\modules"
AXES = ("X_AXIS", "Y_AXIS", "Z_AXIS", "HEAD")
GEOM_TAGS = ("IndexedFaceSet", "IndexedTriangleSet", "IndexedTriangleFanSet",
             "IndexedTriangleStripSet", "TriangleSet", "TriangleFanSet",
             "TriangleStripSet", "Box", "Sphere", "Cylinder", "Cone", "Extrusion",
             "ElevationGrid", "PointSet", "IndexedLineSet", "Inline", "Text")


def loc(t):
    return t.split("}")[-1]


def nums(text):
    return [float(x) for x in text.replace(",", " ").split()]


def tri_from_coordindex(text):
    idx = [int(x) for x in text.replace(",", " ").split()]
    tris, poly = [], []
    polys = dropped = 0

    def flush(p):
        nonlocal polys, dropped
        if len(p) >= 3:
            for k in range(1, len(p) - 1):
                tris.append((p[0], p[k], p[k + 1]))
            polys += 1
        elif p:
            dropped += 1

    for k in idx:
        if k < 0:
            flush(poly)
            poly = []
        else:
            poly.append(k)
    flush(poly)
    return tris, polys, dropped


def coord_points(geo, defs, stats):
    """取几何节点的 Coordinate/@point，支持 Coordinate/@USE。"""
    pts = None
    for sub in geo:
        if loc(sub.tag) != "Coordinate":
            continue
        use = sub.get("USE")
        if use:
            src = defs.get(use)
            if src is not None and src.get("point"):
                stats["coord_use_resolved"] += 1
                a = nums(src.get("point"))
                if len(a) % 3 == 0 and len(a) >= 9:
                    pts = [tuple(a[i:i + 3]) for i in range(0, len(a), 3)]
            else:
                stats["coord_use_missing"] += 1
        p = sub.get("point")
        if p:
            a = nums(p)
            if len(a) % 3 == 0 and len(a) >= 9:
                pts = [tuple(a[i:i + 3]) for i in range(0, len(a), 3)]
    return pts


def walk(node, path, out, stats, defs, depth=0):
    if depth > 200:
        stats["depth_limit"] += 1
        return
    for ch in node:
        use = ch.get("USE")
        if use:
            src = defs.get(use)
            if src is not None:
                stats["elem_use_resolved"] += 1
                walk_wrap(src, path, out, stats, defs, depth + 1)
            else:
                stats["elem_use_missing"] += 1
            continue
        walk_wrap(ch, path, out, stats, defs, depth)
    return


def walk_wrap(node, path, out, stats, defs, depth):
    tag = loc(node.tag)
    if tag == "Transform":
        name = (node.get("DEF") or "").strip()
        walk(node, path + "/" + name if name else path, out, stats, defs, depth + 1)
        return
    if tag == "Shape":
        stats["shapes"] += 1
        geo = None
        for sub in node:
            if loc(sub.tag) in GEOM_TAGS:
                geo = sub
                break
        if geo is None:
            stats["shape_without_geom"] += 1
            return
        gtag = loc(geo.tag)
        stats["geom:" + gtag] += 1
        if gtag == "IndexedFaceSet":
            pts = coord_points(geo, defs, stats)
            if pts is None:
                stats["ifs_no_coord"] += 1
                return
            ci = geo.get("coordIndex")
            if not ci:
                stats["ifs_no_index"] += 1
                return
            tris, polys, dropped = tri_from_coordindex(ci)
            stats["polys_dropped_lt3"] += dropped
            if not tris:
                stats["ifs_empty"] += 1
                return
            out.append(dict(path=path.lstrip("/"), tag=gtag, nv=len(pts),
                            ntri=len(tris), polys=polys))
        elif gtag.startswith("IndexedTriangle"):
            a = coord_points(geo, defs, stats)
            ix = geo.get("index")
            if a is None or not ix:
                stats["its_missing"] += 1
                return
            idx = [int(x) for x in ix.replace(",", " ").split()]
            ntri = len(idx) // 3 if gtag == "IndexedTriangleSet" else max(len(idx) - 2, 0)
            out.append(dict(path=path.lstrip("/"), tag=gtag, nv=len(a), ntri=ntri, polys=0))
        elif gtag == "Inline":
            stats["inline"] += 1
        else:
            stats["other_geom:" + gtag] += 1
        return
    walk(node, path, out, stats, defs, depth + 1)


def parse_file(path):
    root = ET.parse(path).getroot()
    stats = Counter()
    defs = {}
    for el in root.iter():
        d = el.get("DEF")
        if d:
            defs[d] = el
    stats["defs"] = len(defs)
    parts = []
    walk(root, "", parts, stats, defs)
    for p in parts:
        names = [x.upper() for x in p["path"].split("/") if x]
        hits = [x for x in names if x in AXES]
        p["axis"] = hits[-1] if hits else "FRAME"
        p["root_axis"] = hits[0] if hits else "FRAME"
    return parts, stats, root


def main(argv):
    only = None
    verbose = "--verbose" in argv
    if "--file" in argv:
        only = argv[argv.index("--file") + 1]
    files = [only] if only else sorted(glob.glob(os.path.join(META_DIR, "**", "*.x3d"),
                                                  recursive=True))
    rows = []
    for f in files:
        parts, stats, root = parse_file(f)
        stem = os.path.splitext(os.path.basename(f))[0].lower()
        tot = sum(p["ntri"] for p in parts)
        by_axis = Counter()
        for p in parts:
            by_axis[p["axis"]] += p["ntri"]
        row = dict(name=stem, rel=os.path.relpath(f, META_DIR), parts=len(parts),
                   triangles=tot, by_axis=dict(by_axis), stats=dict(stats))
        rows.append(row)
        print("%-24s parts=%-5d tris=%-7d %s" % (stem, len(parts), tot,
                                                 dict(by_axis) if parts else ""))
        if verbose or not parts:
            interesting = {k: v for k, v in stats.items()
                           if k.startswith(("geom:", "other_geom", "inline", "ifs_",
                                            "its_", "use_", "coord_", "shape_"))}
            print("    stats:", interesting)
            if not parts:
                tags = Counter(loc(el.tag) for el in root.iter())
                print("    nodes:", dict(tags))
                print("    attrs:", sorted({loc(k) for el in root.iter() for k in el.keys()}))
    out = os.path.join(tempfile.gettempdir(), "review_mesh_x3d.json")
    json.dump(rows, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("wrote", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
