# -*- coding: utf-8 -*-
"""fixmesh_x3d_compare —— 用审查员独立 X3D 解析器（review_mesh_x3d.py）对账 core/x3d.py。

比对项（误差 0）：每个模块的 part 数、三角形数、按轴的三角形分布。
用法：python fixmesh_x3d_compare.py [--verbose]
"""
from __future__ import annotations

import glob
import json
import os
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import review_mesh_x3d as RX      # noqa: E402  审查员独立实现（只读）

META_DIR = RX.META_DIR
MANIFEST = r"D:\RE\fluentai-ot\assets\modules\_manifest.json"


def main(argv):
    verbose = "--verbose" in argv
    man = json.load(open(MANIFEST, encoding="utf-8"))
    mine = man["modules"]
    files = sorted(glob.glob(os.path.join(META_DIR, "**", "*.x3d"), recursive=True))
    bad = 0
    tp = tt = 0
    print("%-24s %-13s %-13s %-11s %s" % ("module", "part 我/独立", "tri 我/独立", "轴分布", "判定"))
    for f in files:
        stem = os.path.splitext(os.path.basename(f))[0].lower()
        parts, stats, _root = RX.parse_file(f)
        n = len(parts)
        t = sum(p["ntri"] for p in parts)
        by_axis = Counter()
        for p in parts:
            by_axis[p["axis"]] += p["ntri"]
        m = mine.get(stem) or {}
        mp = m.get("part_count", 0)
        mt = m.get("triangle_count", 0)
        m_axis = {k: v["triangles"] for k, v in (m.get("axis_summary") or {}).items()}
        diffs = []
        if n != mp:
            diffs.append("parts")
        if t != mt:
            diffs.append("tris")
        if dict(by_axis) != m_axis:
            diffs.append("axis")
        flag = "OK" if not diffs else "DIFF:" + ",".join(diffs)
        bad += bool(diffs)
        tp += mp
        tt += mt
        print("%-24s %-13s %-13s %-11s %s"
              % (stem, "%d/%d" % (mp, n), "%d/%d" % (mt, t),
                 ",".join("%s:%d" % (k, v) for k, v in sorted(by_axis.items()))[:40],
                 flag))
        if diffs and verbose:
            print("   我 axis=%s\n   独立 axis=%s" % (m_axis, dict(by_axis)))
            print("   stats=%s" % {k: v for k, v in stats.items()
                                   if k.startswith(("coord_", "elem_use", "ifs_", "shape"))})
    print("\n%d 个文件里 %d 个不一致；我合计 %d part / %d 面"
          % (len(files), bad, tp, tt))
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
