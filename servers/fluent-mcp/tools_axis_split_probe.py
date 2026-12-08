"""按「最深层轴」给几何分桶，为分离运动学做准备。

现状问题：整块手臂网格一起平移 → 龙门导轨跟着滑，物理上错。
正确做法：每个轴节点只带自己的几何，平移作用在该节点上。

这个脚本量化各层几何的量，判断拆分是否可行。
"""

from __future__ import annotations

import os
import sys
from typing import Dict, List, Optional

import numpy as np
from lxml import etree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core import paths  # noqa: E402

#: 环境变量 FLUENT_META（默认值见 core/paths.py）
META = os.path.join(paths.meta_dir(must_exist=False), "Mca96", "Mca96.x3d")
AXIS_NAMES = {"X_AXIS", "Y_AXIS", "Z_AXIS"}


def tag(el) -> str:
    t = el.tag
    return t.split("}", 1)[1] if isinstance(t, str) and "}" in t else str(t)


def vec3(s, d=(0.0, 0.0, 0.0)):
    if not s:
        return np.array(d, dtype=np.float64)
    p = [x for x in s.replace(",", " ").split() if x]
    try:
        return np.array([float(x) for x in p[:3]], dtype=np.float64)
    except ValueError:
        return np.array(d, dtype=np.float64)


def tm(el) -> np.ndarray:
    t = vec3(el.get("translation"))
    s = vec3(el.get("scale"), (1, 1, 1))
    c = vec3(el.get("center"))
    M = np.eye(4)
    Cm = np.eye(4); Cm[:3, 3] = -c
    Cp = np.eye(4); Cp[:3, 3] = c
    S = np.eye(4); S[0, 0], S[1, 1], S[2, 2] = s
    R = np.eye(4)
    rot = el.get("rotation")
    if rot:
        p = [x for x in rot.replace(",", " ").split() if x]
        if len(p) >= 4:
            ax = np.array([float(x) for x in p[:3]])
            ang = float(p[3])
            n = np.linalg.norm(ax)
            if n > 1e-12:
                ax /= n
                x, y, z = ax
                cs, sn = np.cos(ang), np.sin(ang)
                R[:3, :3] = np.array([
                    [cs + x*x*(1-cs), x*y*(1-cs) - z*sn, x*z*(1-cs) + y*sn],
                    [y*x*(1-cs) + z*sn, cs + y*y*(1-cs), y*z*(1-cs) - x*sn],
                    [z*x*(1-cs) - y*sn, z*y*(1-cs) + x*sn, cs + z*z*(1-cs)],
                ])
    T = np.eye(4); T[:3, 3] = t
    return T @ Cp @ R @ S @ Cm


def ifs_point_count(el) -> int:
    c = el.find("Coordinate")
    if c is None:
        c = el.find(".//Coordinate")
    if c is None:
        return 0
    pts = c.get("point")
    if not pts:
        return 0
    return len([x for x in pts.replace(",", " ").split() if x]) // 3


def walk(el, M, deepest: str, buckets: Dict[str, Dict]):
    t = tag(el)
    if t == "Transform":
        M = M @ tm(el)
        d = el.get("DEF")
        if d in AXIS_NAMES:
            deepest = d
    if t == "IndexedFaceSet":
        n = ifs_point_count(el)
        if n:
            b = buckets.setdefault(deepest, {"count": 0, "nodes": 0})
            b["count"] += n
            b["nodes"] += 1
    for ch in el:
        walk(ch, M, deepest, buckets)


def main():
    if not os.path.exists(META):
        print("找不到", META)
        return 1
    tree = etree.parse(META)
    buckets: Dict[str, Dict] = {}
    walk(tree.getroot(), np.eye(4), "FRAME", buckets)

    total = sum(b["count"] for b in buckets.values())
    print("=" * 66)
    print("按「最深层轴」分桶（几何量）")
    print("=" * 66)
    order = ["FRAME", "X_AXIS", "Y_AXIS", "Z_AXIS"]
    for k in order + [x for x in buckets if x not in order]:
        b = buckets.get(k)
        if not b:
            print(f"  {k:<10} —")
            continue
        pct = b["count"] / total * 100 if total else 0
        print(f"  {k:<10} 顶点 {b['count']:>7} ({pct:5.1f}%)  节点 {b['nodes']}")

    print()
    print("=" * 66)
    print("判断")
    print("=" * 66)
    frame = buckets.get("FRAME", {}).get("count", 0)
    print(f"  不属任何轴的「机架」几何: {frame} 顶点"
          f"{'（没有，说明整机都在轴里）' if frame == 0 else ''}")
    for k in ("X_AXIS", "Y_AXIS", "Z_AXIS"):
        c = buckets.get(k, {}).get("count", 0)
        print(f"  {k} 自有几何: {c} 顶点")

    need_split = any(buckets.get(k, {}).get("count", 0) > 0
                     for k in ("X_AXIS", "Y_AXIS", "Z_AXIS"))
    print()
    if need_split:
        print("  ✅ 可以拆分：每个轴都有自己的几何，按轴分层导出即可让")
        print("     导轨固定、只有滑架/臂/头运动。")
    else:
        print("  ❌ 不可拆：几何全在一层，只能整体平移。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
