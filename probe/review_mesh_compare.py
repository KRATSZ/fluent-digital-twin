# -*- coding: utf-8 -*-
"""对抗审查用：独立解码 vs 作者产物 的逐件比对 + 全量聚合复算。

用法：
  python review_mesh_compare.py all                 # 317 个全量复算（聚合 + 每文件差异）
  python review_mesh_compare.py one <guid> [<guid>] # 指定件（默认 13 件：10 随机 + 3 指定）

所有中间结果写 %TEMP%\\review_mesh_*.json，不写被审目录。
"""

from __future__ import annotations
import os as _os  # 原厂路径：环境变量优先，缺省值与厂商默认安装位一致
def _envpath(var, default):
    return _os.environ.get(var) or default

import glob
import json
import os
import random
import struct
import sys
import tempfile
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import review_mesh_nrbf as NB       # noqa: E402

MESH_SRC = _envpath('FLUENT_MESH_DB', _envpath('FLUENT_MESH_DB', 'C:\\ProgramData\\Tecan\\VisionX\\DataBase\\SystemSpecific\\Worktable\\Meshes'))
ASSETS = r"<repo>\assets\meshes"
THRESHOLD = 3.0                     # 作者的单位阈值（审查对象）

DESIGNATED = ["0b4f4340-55a1-4896-aeb1-e192ef755910"]   # 1080 机架


def obj_stats(path):
    """直接读 .obj（作者产物，作为「声称的几何」落地证据）。"""
    nv = nf = 0
    lo = np.array([np.inf] * 3)
    hi = np.array([-np.inf] * 3)
    bad_face = 0
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith("v "):
                p = line.split()
                if len(p) >= 4:
                    xyz = (float(p[1]), float(p[2]), float(p[3]))
                    nv += 1
                    for k in range(3):
                        lo[k] = min(lo[k], xyz[k])
                        hi[k] = max(hi[k], xyz[k])
            elif line.startswith("f "):
                nf += 1
                idx = [int(t.split("/")[0]) for t in line.split()[1:]]
                if len(set(idx)) < 3:
                    bad_face += 1
    if nv == 0:
        return dict(vertices=0, faces=0, size=[0, 0, 0], lo=[0, 0, 0], hi=[0, 0, 0],
                    degenerate_faces=0)
    return dict(vertices=nv, faces=nf,
                lo=[round(float(x), 4) for x in lo],
                hi=[round(float(x), 4) for x in hi],
                size=[round(float(hi[i] - lo[i]), 4) for i in range(3)],
                degenerate_faces=bad_face)


def classify(R):
    """与作者 classify_rows 不同的实现：只用来判断「哪条数组是位置」的证据。"""
    fin = np.isfinite(R).all(axis=1)
    frac = fin.mean() if len(R) else 0.0
    if frac < 0.95:
        return "sparse", frac, None
    mag = np.linalg.norm(R[fin], axis=1)
    mu = float(mag.mean()) if mag.size else 0.0
    sd = float(mag.std()) if mag.size else 0.0
    unit = abs(mu - 1.0) < 0.05 and sd < 0.1
    return ("normal" if unit else "position"), frac, (round(mu, 4), round(sd, 4))


def _extent(R):
    """有限行的包围盒尺寸（全 NaN 时返回 0）。"""
    if len(R) == 0:
        return [0.0, 0.0, 0.0]
    f = R[np.isfinite(R).all(axis=1)]
    if len(f) == 0:
        return [0.0, 0.0, 0.0]
    return [round(float(x), 6) for x in (f.max(axis=0) - f.min(axis=0))]


def analyse(res):
    """从我的独立解码结果算几何统计 + 候选顶点数组的诊断。"""
    parts = res["parts"]
    raw_rows = 0
    raw_tris = 0
    degen = 0
    oor = 0
    cand_diag = []
    pools = []
    faces = []
    for i, p in enumerate(parts):
        A = p["arrays"]
        V = A.get("vertices")
        T = A.get("triangles")
        if V is None or T is None:
            continue
        Vr = V.reshape(-1, 3)
        Tr = T.reshape(-1, 3) if len(T) % 3 == 0 else None
        # --- 段内所有成对候选（>=9 且 %3==0 的 Single 数组）---
        cands = []
        for nm, arr in A.items():
            if arr.dtype.kind == "f" and len(arr) % 3 == 0 and len(arr) >= 9:
                R = arr.reshape(-1, 3)
                cls, frac, mag = classify(R)
                nv = len(R)
                if Tr is not None:
                    cov = float((Tr >= 0).all() and (Tr < nv).all())
                    cover = float(((Tr >= 0).all(axis=1) & (Tr < nv).all(axis=1)).mean())
                else:
                    cov, cover = 0.0, 0.0
                cands.append(dict(member=nm, rows=nv, cls=cls, finite=round(float(frac), 3),
                                  mag=mag, coverage=round(cover, 4),
                                  size=_extent(R)))
        chosen = cands[0] if cands else None
        # 索引驱动的最佳候选（覆盖越界面最少，其次尺度和最大）
        best = None
        if cands:
            best = max(cands, key=lambda c: (c["coverage"],
                                             -1 if c["cls"] == "normal" else 0))
        cand_diag.append(dict(part=i, candidates=cands,
                              author_rule=([c["member"] for c in cands
                                            if c["cls"] == "position"] or [None])[-1],
                              index_driven=best["member"] if best else None,
                              disagree=bool(best and cands and
                                            ([c["member"] for c in cands
                                              if c["cls"] == "position"] or [None])[-1]
                                            != best["member"])))
        raw_rows += len(Vr)
        pools.append(Vr.tobytes())
        if Tr is None:
            continue
        raw_tris += len(Tr)
        bad = (Tr[:, 0] == Tr[:, 1]) | (Tr[:, 1] == Tr[:, 2]) | (Tr[:, 0] == Tr[:, 2])
        oob = (Tr < 0).any(axis=1) | (Tr >= len(Vr)).any(axis=1)
        degen += int(bad.sum())
        oor += int((oob & ~bad).sum())
        keep = ~(bad | oob)
        if keep.any():
            faces.append(Tr[keep])

    # 顶点池去重（按字节）
    seen = {}
    merged_rows = 0
    for i, p in enumerate(parts):
        if "vertices" not in p["arrays"] or "triangles" not in p["arrays"]:
            continue
        b = p["arrays"]["vertices"].tobytes()
        if b not in seen:
            seen[b] = len(seen)
            merged_rows += len(p["arrays"]["vertices"]) // 3
    V = np.concatenate([p["arrays"]["vertices"].reshape(-1, 3) for p in parts
                        if "vertices" in p["arrays"]], axis=0) if parts else np.zeros((0, 3))
    F = np.concatenate(faces, axis=0) if faces else np.zeros((0, 3), np.int64)
    out = dict(deflate_offset=res["deflate_offset"], payload_bytes=res["payload_bytes"],
               part_count=len(parts), raw_v_rows=raw_rows, unique_pool_rows=merged_rows,
               dedup_rows=raw_rows - merged_rows, raw_triangles=raw_tris,
               degenerate=degen, out_of_range=oor, kept_faces=int(len(F)))
    # 单位判定（作者的规则）
    if merged_rows:
        poolV = []
        for i, p in enumerate(parts):
            if "vertices" in p["arrays"]:
                poolV.append(p["arrays"]["vertices"].reshape(-1, 3))
        # 去重后的顶点（与作者一致：只保留唯一池一次）
        uniq = {}
        for p_ in parts:
            if "vertices" in p_["arrays"]:
                b = p_["arrays"]["vertices"].tobytes()
                uniq.setdefault(b, p_["arrays"]["vertices"].reshape(-1, 3))
        U = np.concatenate(list(uniq.values()), axis=0).astype(np.float64)
        fin = U[np.isfinite(U).all(axis=1)]
        ext = float((fin.max(axis=0) - fin.min(axis=0)).max()) if len(fin) else 0.0
        out["raw_extent_max"] = round(ext, 6)
        scale = 1000.0 if ext < THRESHOLD else 1.0
        out["my_unit"] = "m->mm" if scale == 1000.0 else "mm"
        Smm = U * scale
        out["my_size"] = [round(float(x), 4) for x in (Smm.max(axis=0) - Smm.min(axis=0))]
        out["my_lo"] = [round(float(x), 4) for x in Smm.min(axis=0)]
        out["my_hi"] = [round(float(x), 4) for x in Smm.max(axis=0)]
        out["my_vertices"] = int(len(U))
    out["candidate_diag"] = cand_diag
    out["roundtrip_full_nrbf"] = bool(res["nrbf_ended"])
    out["array_counts"] = res["array_counts"]
    out["class_names"] = res["class_names"]
    out["diag"] = res["diag"]
    return out, F


def compare_one(guid, keep_faces=True):
    src = os.path.join(MESH_SRC, guid + ".xmsh")
    t0 = time.time()
    res = NB.decode(src)
    row = dict(guid=guid, name=res["name"], ok_decode=res["ok"], error=res["error"])
    if not res["ok"]:
        return row
    st, F = analyse(res)
    row.update(st)
    row["seconds"] = round(time.time() - t0, 2)
    # 作者 json
    jp = os.path.join(ASSETS, guid + ".json")
    if os.path.exists(jp):
        J = json.load(open(jp, encoding="utf-8"))
        row["auth"] = dict(vertices=J.get("vertex_count"), faces=J.get("triangle_count"),
                           degenerate=J.get("degenerate_dropped"),
                           out_of_range=J.get("out_of_range_dropped"),
                           dedup=J.get("vertex_pool_dedup"),
                           raw_v=J.get("raw_vertex_count"),
                           raw_t=J.get("raw_triangle_count"),
                           parts=len(J.get("parts") or []),
                           unit=J.get("unit"), size=J.get("size"),
                           bounds_min=J.get("bounds_min"), bounds_max=J.get("bounds_max"),
                           payload_offset=J.get("payload_offset"),
                           payload_bytes=J.get("payload_bytes"),
                           dropped_parts=len(J.get("dropped_parts") or []))
        row["dev"] = dict(
            vertices=(st.get("my_vertices"), J.get("vertex_count")),
            faces=(st.get("kept_faces"), J.get("triangle_count")),
            degenerate=(st.get("degenerate"), J.get("degenerate_dropped")),
            out_of_range=(st.get("out_of_range"), J.get("out_of_range_dropped")),
            dedup=(st.get("dedup_rows"), J.get("vertex_pool_dedup")),
            raw_t=(st.get("raw_triangles"), J.get("raw_triangle_count")),
            parts=(st.get("part_count"), len(J.get("parts") or [])),
            offset=(st.get("deflate_offset"), J.get("payload_offset")),
            payload=(st.get("payload_bytes"), J.get("payload_bytes")),
            size=(st.get("my_size"), J.get("size")),
        )
    op = os.path.join(ASSETS, guid + ".obj")
    if os.path.exists(op):
        row["obj"] = obj_stats(op)
        if "dev" in row:
            row["dev"]["obj_vertices"] = (st.get("my_vertices"), row["obj"]["vertices"])
            row["dev"]["obj_faces"] = (st.get("kept_faces"), row["obj"]["faces"])
            row["dev"]["obj_size"] = (st.get("my_size"), row["obj"]["size"])
    return row


def pick_random(n=10, seed=20251031):
    files = sorted(glob.glob(os.path.join(MESH_SRC, "*.xmsh")))
    guids = [os.path.splitext(os.path.basename(f))[0] for f in files]
    rnd = random.Random(seed)
    return rnd.sample(guids, n)


def main(argv):
    cmd = argv[0] if argv else "all"
    if cmd == "one":
        guids = argv[1:]
        if not guids:
            guids = DESIGNATED + pick_random()
        rows = [compare_one(g) for g in guids]
        tmp = os.path.join(tempfile.gettempdir(), "review_mesh_one.json")
        json.dump(rows, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("wrote", tmp)
        for r in rows:
            print("-" * 100)
            print(r["guid"], r["name"])
            if not r.get("ok_decode"):
                print("  DECODE FAIL:", r.get("error"))
                continue
            print("  my: v=%s f=%s parts=%s degen=%s oor=%s dedup=%s off=%s size=%s unit=%s"
                  % (r.get("my_vertices"), r.get("kept_faces"), r.get("part_count"),
                     r.get("degenerate"), r.get("out_of_range"), r.get("dedup_rows"),
                     r.get("deflate_offset"), r.get("my_size"), r.get("my_unit")))
            a = r.get("auth") or {}
            print("  auth: v=%s f=%s parts=%s degen=%s oor=%s dedup=%s off=%s size=%s unit=%s"
                  % (a.get("vertices"), a.get("faces"), a.get("parts"), a.get("degenerate"),
                     a.get("out_of_range"), a.get("dedup"), a.get("payload_offset"),
                     a.get("size"), a.get("unit")))
            o = r.get("obj") or {}
            print("  obj: v=%s f=%s size=%s degen_faces=%s"
                  % (o.get("vertices"), o.get("faces"), o.get("size"), o.get("degenerate_faces")))
            for k, v in (r.get("dev") or {}).items():
                flag = "" if v[0] == v[1] else "   <== DIFF"
                print("    %-14s mine=%-22s author=%-22s%s" % (k, v[0], v[1], flag))
            dis = [c["part"] for c in r.get("candidate_diag", []) if c["disagree"]]
            if dis:
                print("    !! 候选顶点数组分歧 part:", dis)
        return 0

    files = sorted(glob.glob(os.path.join(MESH_SRC, "*.xmsh")))
    rows = []
    for i, f in enumerate(files):
        g = os.path.splitext(os.path.basename(f))[0]
        r = compare_one(g)
        rows.append(r)
        if (i + 1) % 25 == 0:
            print("  ... %d/%d" % (i + 1, len(files)), flush=True)
    tmp = os.path.join(tempfile.gettempdir(), "review_mesh_all.json")
    json.dump(rows, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    ok = [r for r in rows if r.get("ok_decode")]
    print("\ndecode ok %d / %d" % (len(ok), len(rows)))
    agg = dict(
        parts=sum(r["part_count"] for r in ok),
        raw_v_rows=sum(r["raw_v_rows"] for r in ok),
        unique_pool_rows=sum(r["unique_pool_rows"] for r in ok),
        dedup_rows=sum(r["dedup_rows"] for r in ok),
        raw_triangles=sum(r["raw_triangles"] for r in ok),
        degenerate=sum(r["degenerate"] for r in ok),
        out_of_range=sum(r["out_of_range"] for r in ok),
        kept_faces=sum(r["kept_faces"] for r in ok),
        vertices=sum(r["my_vertices"] for r in ok),
        unit_m=sum(1 for r in ok if r["my_unit"] == "m->mm"),
        unit_mm=sum(1 for r in ok if r["my_unit"] == "mm"),
    )
    print(json.dumps(agg, indent=1))
    print("wrote", tmp)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
