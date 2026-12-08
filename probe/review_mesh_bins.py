# -*- coding: utf-8 -*-
"""读回作者产出的 .bin，独立验证「索引全在范围内、退化面 0」这类自检，
并统计三角形面积分布，找「面积全 0 / 异常巨大」的可疑件。

用法：
  python review_mesh_bins.py [N]     # N=0 -> 全部 317；默认 0
"""

from __future__ import annotations

import glob
import json
import os
import struct
import sys
import tempfile

import numpy as np

ASSETS = r"D:\RE\fluentai-ot\assets\meshes"
MAGIC = 0x4D455348


def read_bin(path):
    raw = open(path, "rb").read()
    magic, nv, nf, _pad = struct.unpack("<IIII", raw[:16])
    if magic != MAGIC:
        raise ValueError("magic 不符：%s" % path)
    off = 16
    V = np.frombuffer(raw, dtype=np.float32, count=nv * 3, offset=off).reshape(nv, 3)
    off += nv * 3 * 4
    F = np.frombuffer(raw, dtype=np.uint32, count=nf, offset=off).reshape(-1, 3)
    tail = len(raw) - (off + nf * 4)
    return V, F, dict(nv=nv, nf=nf, bytes=len(raw), tail_bytes=tail)


def area_stats(V, F):
    """三角面积（mm²），V/F 可能为空。"""
    if len(F) == 0 or len(V) == 0:
        return dict(n=0)
    A = V[F[:, 0]].astype(np.float64)
    B = V[F[:, 1]].astype(np.float64)
    C = V[F[:, 2]].astype(np.float64)
    cr = np.cross(B - A, C - A)
    ar = 0.5 * np.linalg.norm(cr, axis=1)
    diag = float(np.linalg.norm(V.max(axis=0) - V.min(axis=0)))
    return dict(n=int(len(ar)),
                zero=int((ar <= 1e-12).sum()),
                tiny=int((ar <= 1e-6).sum()),
                p50=float(np.percentile(ar, 50)),
                p99=float(np.percentile(ar, 99)),
                vmax=float(ar.max()),
                vmin=float(ar.min()),
                mean=float(ar.mean()),
                huge=int((ar > max(diag, 1e-9) ** 2).sum()),
                diag=diag)


def main(argv):
    limit = int(argv[0]) if argv else 0
    metas = sorted(glob.glob(os.path.join(ASSETS, "*.json")))
    metas = [m for m in metas if not os.path.basename(m).startswith("_")]
    import random
    rnd = random.Random(7)
    if limit and limit < len(metas):
        metas = rnd.sample(metas, limit)
    rows = []
    for i, mp in enumerate(metas):
        J = json.load(open(mp, encoding="utf-8"))
        g = J.get("guid")
        bp = os.path.join(ASSETS, g + ".bin")
        if not os.path.exists(bp):
            rows.append(dict(guid=g, ok=False, why="bin 缺失"))
            continue
        V, F, hdr = read_bin(bp)
        nv = len(V)
        oob = int(((F >= nv).any(axis=1)).sum()) if len(F) else 0
        nb = int(((F[:, 0] == F[:, 1]) | (F[:, 1] == F[:, 2]) |
                  (F[:, 0] == F[:, 2])).sum()) if len(F) else 0
        uniq = len(np.unique(V.view([("x", np.float32), ("y", np.float32),
                                     ("z", np.float32)]))) if nv else 0
        used = np.zeros(nv, dtype=bool)
        if len(F):
            used[np.unique(F)] = True
        a = area_stats(V, F)
        rows.append(dict(guid=g, name=J.get("name"), nv=nv, nf=len(F),
                         json_nv=J.get("vertex_count"), json_nf=J.get("triangle_count"),
                         hdr_nv=hdr["nv"], hdr_nf=hdr["nf"], tail=hdr["tail_bytes"],
                         oob=oob, degenerate=nb,
                         uniq_v=uniq, dup_ratio=round(1 - uniq / nv, 4) if nv else 0,
                         unused_v=int(nv - used.sum()),
                         area=a,
                         size=J.get("size")))
        if (i + 1) % 40 == 0:
            print("  ... %d/%d" % (i + 1, len(metas)), flush=True)

    tmp = os.path.join(tempfile.gettempdir(), "review_mesh_bins.json")
    json.dump(rows, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("wrote", tmp, "n=", len(rows))

    bad_oob = [r for r in rows if r.get("oob")]
    bad_deg = [r for r in rows if r.get("degenerate")]
    mismatch = [r for r in rows if r.get("nv") != r.get("json_nv") or
                r.get("nf") != r.get("json_nf")]
    tail = [r for r in rows if r.get("tail")]
    print("索引越界: %d 件" % len(bad_oob))
    print("退化面:   %d 件" % len(bad_deg))
    print("bin/json 计数不符: %d 件" % len(mismatch))
    print("bin 尾部有多余字节: %d 件" % len(tail))
    zero = [r for r in rows if r.get("area", {}).get("n") and
            r["area"]["zero"] == r["area"]["n"]]
    print("面积全为 0: %d 件 %s" % (len(zero), [r["guid"][:8] for r in zero][:10]))
    huge = [(r["guid"][:8], r["name"], r["area"]["huge"]) for r in rows
            if r.get("area", {}).get("huge")]
    print("面积 > bbox对角线² 的面: %d 件" % len(huge))
    for h in huge[:15]:
        print("   ", h)
    big = sorted([r for r in rows if r.get("area", {}).get("n")],
                 key=lambda r: -r["area"]["vmax"])[:8]
    print("最大三角形面积 top8:")
    for r in big:
        print("   %s %-32s max=%.3f mm²  p99=%.4f  n=%d  diag=%.1f"
              % (r["guid"][:8], (r.get("name") or "")[:32], r["area"]["vmax"],
                 r["area"]["p99"], r["area"]["n"], r["area"]["diag"]))
    print("去重后仍有重复顶点行 top8:")
    for r in sorted([r for r in rows if r.get("nv")], key=lambda r: -r["dup_ratio"])[:8]:
        print("   %s %-32s nv=%-6d uniq=%-6d dup=%.3f unused=%d"
              % (r["guid"][:8], (r.get("name") or "")[:32], r["nv"], r["uniq_v"],
                 r["dup_ratio"], r["unused_v"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
