# -*- coding: utf-8 -*-
"""fixmesh_compare —— 拿审查员的**独立解码器**（probe/review_mesh_nrbf.py）逐件对账。

比对项（全部要求误差 0）：
  * Mesh3D 节点数         我 json: mesh3d_nodes        vs 独立解码: len(parts)
  * 顶点行数（原始）      我 json: raw_vertex_count    vs 独立解码: sum(vertices 成员行数)
  * 顶点行数（整池去重）  我 json: vertex_rows_pool_dedup vs 独立解码: 唯一顶点池行数
  * 面数                  我 json: triangle_count      vs 独立解码: 独立过滤后的保留面
  * bbox                 我 json: bounds_pool_dedup     vs 独立解码: 唯一池顶点 bbox ×1000
  * 退化面/越界面         我 json: degenerate_dropped/out_of_range_dropped
  * deflate offset        我 json: payload_offset       vs 独立解码: find_deflate

用法：
  python fixmesh_compare.py                 # 10 个随机(seed=20251031) + 2 个 UV 文件
  python fixmesh_compare.py --all           # 317 件全量（约 4 min）
  python fixmesh_compare.py <guid> [...]
"""
from __future__ import annotations
import os as _os  # 原厂路径：环境变量优先，缺省值与厂商默认安装位一致
def _envpath(var, default):
    return _os.environ.get(var) or default

import glob
import json
import os
import random
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import review_mesh_nrbf as NB          # noqa: E402  审查员的独立实现（只读、不改）

MESH_SRC = _envpath('FLUENT_MESH_DB', _envpath('FLUENT_MESH_DB', 'C:\\ProgramData\\Tecan\\VisionX\\DataBase\\SystemSpecific\\Worktable\\Meshes'))
ASSETS = r"<repo>\assets\meshes"
THRESHOLD = 3.0                        # 单位阈值（与被审实现一致，便于比 bbox）
UV_FILES = ["34d75692-f67b-4f9b-82d1-8bc9cfa2f2c6",   # 30187789part_  (textureCoords 陷阱)
            "f8660fb6-4e58-4309-b95c-598c7612936c"]   # 502863648_x3d  (同上)


def truth(guid):
    """审查员独立解码器的口径（不 import 被审 core/xmsh.py）。"""
    res = NB.decode(os.path.join(MESH_SRC, guid + ".xmsh"))
    out = dict(ok=res["ok"], error=res["error"], parts=res["part_count"],
               offset=res["deflate_offset"])
    raw_rows = 0
    uniq_rows = 0
    uniq = {}
    kept = 0
    degen = 0
    oor = 0
    for p in res["parts"]:
        A = p["arrays"]
        V = A.get("vertices")
        T = A.get("triangles")
        if V is None:
            continue
        raw_rows += len(V) // 3
        b = V.tobytes()
        if b not in uniq:
            uniq[b] = V.reshape(-1, 3)
        if T is None or len(T) % 3:
            continue
        Tr = T.reshape(-1, 3).astype(np.int64)
        nv = len(V) // 3
        bad = (Tr[:, 0] == Tr[:, 1]) | (Tr[:, 1] == Tr[:, 2]) | (Tr[:, 0] == Tr[:, 2])
        oob = (Tr < 0).any(axis=1) | (Tr >= nv).any(axis=1)
        degen += int(bad.sum())
        oor += int((oob & ~bad).sum())
        kept += int((~(bad | oob)).sum())
    uniq_rows = sum(len(v) for v in uniq.values())
    U = np.concatenate(list(uniq.values()), axis=0).astype(np.float64) if uniq \
        else np.zeros((0, 3))
    if len(U):
        fin = U[np.isfinite(U).all(axis=1)]
        ext = float((fin.max(axis=0) - fin.min(axis=0)).max()) if len(fin) else 0.0
        scale = 1000.0 if ext < THRESHOLD else 1.0
        S = fin * scale
        size = [round(float(x), 4) for x in (S.max(axis=0) - S.min(axis=0))]
    else:
        size = [0.0, 0.0, 0.0]
        scale = 1.0
    out.update(raw_rows=raw_rows, uniq_rows=uniq_rows, faces=kept,
               degenerate=degen, out_of_range=oor, size=size,
               unit="m->mm" if scale == 1000.0 else "mm")
    return out


def mine(guid):
    J = json.load(open(os.path.join(ASSETS, guid + ".json"), encoding="utf-8"))
    return dict(parts=J["mesh3d_nodes"], raw_rows=J["raw_vertex_count"],
                uniq_rows=J["vertex_rows_pool_dedup"], faces=J["triangle_count"],
                degenerate=J["degenerate_dropped"],
                out_of_range=J["out_of_range_dropped"],
                size=(J.get("bounds_pool_dedup") or {}).get("size"),
                offset=J["payload_offset"], name=J["name"])


def main(argv):
    if argv and argv[0] == "--all":
        guids = [os.path.splitext(os.path.basename(f))[0]
                 for f in sorted(glob.glob(os.path.join(MESH_SRC, "*.xmsh")))]
    elif argv:
        guids = argv
    else:
        files = sorted(glob.glob(os.path.join(MESH_SRC, "*.xmsh")))
        allg = [os.path.splitext(os.path.basename(f))[0] for f in files]
        guids = UV_FILES + [g for g in random.Random(20251031).sample(allg, 10)
                            if g not in UV_FILES]

    bad = []
    print("%-38s %-26s %-21s %-21s %-15s %s"
          % ("guid", "name", "顶点行(raw/pool)", "面数", "bbox(mm)", "判定"))
    for g in guids:
        t = truth(g)
        m = mine(g)
        checks = [
            ("parts", m["parts"], t["parts"]),
            ("raw_rows", m["raw_rows"], t["raw_rows"]),
            ("uniq_rows", m["uniq_rows"], t["uniq_rows"]),
            ("faces", m["faces"], t["faces"]),
            ("degenerate", m["degenerate"], t["degenerate"]),
            ("oor", m["out_of_range"], t["out_of_range"]),
            ("size", m["size"], t["size"]),
            ("offset", m["offset"], t["offset"]),
        ]
        diffs = [c for c in checks if c[1] != c[2]]
        flag = "OK" if not diffs else "DIFF:" + ",".join(c[0] for c in diffs)
        if diffs:
            bad.append((g, diffs))
        print("%-38s %-26s %-9s/%-9s %-9s/%-9s %-15s %s"
              % (g[:38], (m["name"] or "")[:26], m["raw_rows"], t["raw_rows"],
                 "%d" % m["faces"], "%d" % t["faces"],
                 "%.1fx%.1fx%.1f" % tuple(m["size"] or [0, 0, 0]), flag))
        if diffs:
            for c in diffs:
                print("      !! %s: 我=%s 独立=%s" % c)
    print("\n%d/%d 件全部字段误差 0；不一致 %d 件"
          % (len(guids) - len(bad), len(guids), len(bad)))
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
