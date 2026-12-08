"""X3D 层级解析：找出各命名轴，以及吸头在模型坐标里的真实位置。

不合并所有顶点，而是按 Transform 树累积变换，分别算出每个轴的包围盒，
再从「MCA 头」那一段几何里定位吸头。

用法：
    python tools_axis_anchor.py
"""

from __future__ import annotations

import json
import os
import sys
from typing import Dict, List, Optional, Tuple

import numpy as np
from lxml import etree

#: 模型路径由 core.paths 统一提供（环境变量 FLUENT_META / FLUENT_MESH_DB …）
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core import paths  # noqa: E402

#: 环境变量 FLUENT_META（默认值见 core/paths.py）
#: 这里用 must_exist=False：下面 main() 里对"模型缺失"有专门的提示分支。
META = os.path.join(paths.meta_dir(must_exist=False), "Mca96", "Mca96.x3d")
#: 输出目录 = 仓库内 out/（按 __file__ 推算）
OUT = os.path.join(paths.repo_root(), "out")

NS = {"x": "http://www.web3d.org/specifications/x3d-namespace"}


def tag(el) -> str:
    t = el.tag
    if isinstance(t, str) and "}" in t:
        return t.split("}", 1)[1]
    return str(t)


def parse_vec3(s: Optional[str], default=(0.0, 0.0, 0.0)):
    if not s:
        return np.array(default, dtype=np.float64)
    parts = [p for p in s.replace(",", " ").split() if p]
    try:
        return np.array([float(x) for x in parts[:3]], dtype=np.float64)
    except ValueError:
        return np.array(default, dtype=np.float64)


def transform_matrix(el) -> np.ndarray:
    """把 Transform 节点转成 4x4 矩阵（translation / rotation / scale / center）。"""
    t = parse_vec3(el.get("translation"))
    s = parse_vec3(el.get("scale"), (1, 1, 1))
    rot = el.get("rotation")
    center = parse_vec3(el.get("center"))
    M = np.eye(4)
    # center 补偿
    C = np.eye(4); C[:3, 3] = -center
    Ci = np.eye(4); Ci[:3, 3] = center
    # scale
    Sc = np.eye(4); Sc[0, 0], Sc[1, 1], Sc[2, 2] = s
    # rotation (axis-angle)
    R = np.eye(4)
    if rot:
        parts = [p for p in rot.replace(",", " ").split() if p]
        if len(parts) >= 4:
            ax = np.array([float(x) for x in parts[:3]])
            ang = float(parts[3])
            n = np.linalg.norm(ax)
            if n > 1e-12:
                ax = ax / n
                x, y, z = ax
                c, sn = np.cos(ang), np.sin(ang)
                R[:3, :3] = np.array([
                    [c + x*x*(1-c), x*y*(1-c) - z*sn, x*z*(1-c) + y*sn],
                    [y*x*(1-c) + z*sn, c + y*y*(1-c), y*z*(1-c) - x*sn],
                    [z*x*(1-c) - y*sn, z*y*(1-c) + x*sn, c + z*z*(1-c)],
                ])
    T = np.eye(4); T[:3, 3] = t
    return T @ Ci @ R @ Sc @ C


def read_indexed_face_set(el) -> Optional[Tuple[np.ndarray, np.ndarray]]:
    """从一个 IndexedFaceSet 里取顶点与三角形（顶点可能在同级 Coordinate 里）。"""
    # 这个文件没有默认命名空间，用无前缀查找；再兜底试带前缀的
    coord = el.find("Coordinate")
    if coord is None:
        coord = el.find(".//Coordinate")
    if coord is None:
        coord = el.find("x:Coordinate", NS)
    if coord is None:
        coord = el.find(".//x:Coordinate", NS)
    if coord is None:
        return None
    pts = coord.get("point")
    if not pts:
        return None
    vals = [float(x) for x in pts.replace(",", " ").split() if x]
    if len(vals) < 9:
        return None
    V = np.array(vals, dtype=np.float64).reshape(-1, 3)
    idx = el.get("coordIndex")
    if not idx:
        return None
    tri: List[int] = []
    cur: List[int] = []
    for tok in idx.replace(",", " ").split():
        try:
            i = int(tok)
        except ValueError:
            continue
        if i < 0:
            if len(cur) >= 3:
                for k in range(1, len(cur) - 1):
                    tri.extend((cur[0], cur[k], cur[k + 1]))
            cur = []
        else:
            cur.append(i)
    if len(cur) >= 3:
        for k in range(1, len(cur) - 1):
            tri.extend((cur[0], cur[k], cur[k + 1]))
    if not tri:
        return None
    return V, np.array(tri, dtype=np.int64)


def walk(el, M, axes: Dict[str, Dict], allpts: List[np.ndarray], depth=0):
    """递归遍历，累积变换，记录每个命名轴的几何包围盒。"""
    t = tag(el)

    if t == "Transform":
        M = M @ transform_matrix(el)
        name = el.get("DEF")
        if name:
            entry = axes.setdefault(name, {"pts": [], "depth": depth, "nodes": 0})
            entry["depth"] = min(entry["depth"], depth)

    if t == "IndexedFaceSet":
        got = read_indexed_face_set(el)
        if got is not None:
            V, F = got
            # 只取被引用的顶点
            used = np.unique(F)
            P = V[used]
            # 变换到世界
            Ph = np.hstack([P, np.ones((len(P), 1))]) @ M.T
            Pw = Ph[:, :3]
            if len(Pw):
                allpts.append(Pw)
                for name, entry in axes.items():
                    entry["pts"].append(Pw)
                    entry["nodes"] += 1

    for child in el:
        walk(child, M, axes, allpts, depth + 1)


def main():
    if not os.path.exists(META):
        print("找不到 X3D:", META)
        return 1
    print(f"解析 {META}")
    tree = etree.parse(META)
    root = tree.getroot()
    print(f"  根节点: {tag(root)}")

    axes: Dict[str, Dict] = {}
    allpts: List[np.ndarray] = []
    walk(root, np.eye(4), axes, allpts)

    if not allpts:
        print("  没有解析到几何")
        return 1
    P = np.vstack(allpts)
    print(f"\n总顶点 {len(P)}")
    print(f"  整体包围盒 min={np.round(P.min(axis=0), 3)} max={np.round(P.max(axis=0), 3)}")
    print(f"  尺寸 {np.round(P.max(axis=0) - P.min(axis=0), 3)} (米)")

    print("\n=== 命名轴 ===")
    for name in sorted(axes):
        e = axes[name]
        if e["nodes"] == 0:
            print(f"  {name:<12} depth={e['depth']:<3} 无几何")
            continue
        Q = np.vstack(e["pts"])
        lo, hi = Q.min(axis=0), Q.max(axis=0)
        print(f"  {name:<12} depth={e['depth']:<3} 顶点{len(Q):>7}  "
              f"min={np.round(lo,3)}  max={np.round(hi,3)}  尺寸={np.round(hi-lo,3)}")

    # ---- 找吸头：整体几何里最靠下的那一簇 ----
    # 排除明显的杂散几何：先看 Y 分布
    y = P[:, 1]
    print(f"\n=== Y（垂直）分布 ===")
    for q in (0, 1, 5, 25, 50, 75, 95, 99, 100):
        print(f"  {q:>3}% = {np.percentile(y, q):+.3f}")

    hist, edges = np.histogram(y, bins=80)
    top = np.argsort(hist)[-6:][::-1]
    print("\n=== Y 直方图最密的 6 个区间 ===")
    for i in top:
        print(f"  [{edges[i]:+.3f}, {edges[i+1]:+.3f}]  {hist[i]:>6} 顶点")

    # 取「主体」：Y 在 1%~99% 分位之间
    lo_p, hi_p = np.percentile(y, 1), np.percentile(y, 99)
    sel = (y >= lo_p) & (y <= hi_p)
    body = P[sel]
    print(f"\n=== 主体（Y 1%~99%，去掉杂散）===")
    print(f"  顶点 {len(body)} / {len(P)}")
    lo, hi = body.min(axis=0), body.max(axis=0)
    print(f"  min={np.round(lo,3)}  max={np.round(hi,3)}  尺寸={np.round(hi-lo,3)}")

    # 吸头锚点：主体最低处的中心
    bottom = body[np.argsort(body[:, 1])[: max(50, len(body) // 200)]]
    anchor = {
        "x": float(bottom[:, 0].mean()),
        "y": float(body[:, 1].min()),
        "z": float(bottom[:, 2].mean()),
    }
    print(f"\n=== 吸头锚点（主体最低点中心）===")
    print(f"  x={anchor['x']:+.4f}  y={anchor['y']:+.4f}  z={anchor['z']:+.4f} (米)")
    print(f"  = {anchor['x']*1000:+.1f}  {anchor['y']*1000:+.1f}  {anchor['z']*1000:+.1f} (毫米)")

    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "axis_anchor.json"), "w", encoding="utf-8") as fh:
        json.dump({
            "source": META,
            "unit": "m in file",
            "overall": {"min": P.min(axis=0).tolist(), "max": P.max(axis=0).tolist()},
            "body": {"min": lo.tolist(), "max": hi.tolist()},
            "anchor_m": anchor,
            "anchor_mm": {k: v * 1000 for k, v in anchor.items()},
            "axes": {
                k: {
                    "depth": v["depth"],
                    "nodes": v["nodes"],
                    "min": (np.vstack(v["pts"]).min(axis=0).tolist() if v["nodes"] else None),
                    "max": (np.vstack(v["pts"]).max(axis=0).tolist() if v["nodes"] else None),
                } for k, v in axes.items()
            },
        }, fh, ensure_ascii=False, indent=1)
    print(f"\n已写出 {os.path.join(OUT, 'axis_anchor.json')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

