# -*- coding: utf-8 -*-
"""验证「旧产物 D:\\RE\\mesh_clean3 是错的」这条指控 —— 只读比对，不改任何产物。

  python review_mesh_legacy.py

比对：mesh_clean3/<guid>.obj  vs  assets/meshes/<guid>.obj
      顶点数、面数、bbox（注意旧产物可能没做 mm 归一，比 scale 时按最大边长比值判断）
"""

from __future__ import annotations

import glob
import json
import os
import sys

import numpy as np

LEGACY = r"D:\RE\mesh_clean3"
ASSETS = r"D:\RE\fluentai-ot\assets\meshes"
NAMES = ["600mlTrough", "100mL Trough", "300mL Trough", "PositionCarrier_Small2",
         "Carousel Left Std"]


def obj_stats(path, cap=4_000_000):
    nv = nf = 0
    lo = np.full(3, np.inf)
    hi = np.full(3, -np.inf)
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith("v "):
                p = line.split()
                if len(p) >= 4:
                    try:
                        xyz = (float(p[1]), float(p[2]), float(p[3]))
                    except ValueError:
                        continue
                    nv += 1
                    for k in range(3):
                        if xyz[k] < lo[k]:
                            lo[k] = xyz[k]
                        if xyz[k] > hi[k]:
                            hi[k] = xyz[k]
            elif line.startswith("f "):
                nf += 1
    if nv == 0:
        return dict(vertices=0, faces=nf, size=[0, 0, 0])
    return dict(vertices=nv, faces=nf,
                size=[round(float(hi[i] - lo[i]), 4) for i in range(3)])


def main(argv):
    names = {}
    guids = []
    for jp in glob.glob(os.path.join(ASSETS, "*.json")):
        if os.path.basename(jp).startswith("_"):
            continue
        J = json.load(open(jp, encoding="utf-8"))
        names[J["guid"]] = J.get("name") or ""
        guids.append(J["guid"])

    legacy = {os.path.splitext(os.path.basename(p))[0]: p
              for p in glob.glob(os.path.join(LEGACY, "*.obj"))}
    print("assets 网格 %d，mesh_clean3 obj %d" % (len(guids), len(legacy)))

    rows = []
    missing = [g for g in guids if g not in legacy]
    for g in guids:
        if g not in legacy:
            continue
        lp = legacy[g]
        ap = os.path.join(ASSETS, g + ".obj")
        if not os.path.exists(ap):
            continue
        L = obj_stats(lp)
        A = obj_stats(ap)
        # 尺度比（判断旧产物有没有做 mm 归一）
        sl = max(L["size"]) or 1e-9
        sa = max(A["size"]) or 1e-9
        rows.append(dict(guid=g, name=names.get(g), legacy=L, assets=A,
                         ratio=round(sa / sl, 4),
                         face_equal=L["faces"] == A["faces"]))
    print("可比对 %d 件（assets 缺少 mesh_clean3 对应件：%d）" % (len(rows), len(missing)))

    face_diff = [r for r in rows if not r["face_equal"]]
    print("面数不一致：%d / %d" % (len(face_diff), len(rows)))
    scale_off = [r for r in rows if not (0.999 < r["ratio"] < 1.001)]
    print("尺度不一致（旧产物未归一/单位不同）：%d 件，比值分布 top:" % len(scale_off))
    from collections import Counter
    cnt = Counter(round(r["ratio"], 3) for r in scale_off)
    for k, v in cnt.most_common(8):
        print("   ratio≈%s : %d 件" % (k, v))

    print("\n按名字找「单位立方体」指控的样本：")
    for want in NAMES:
        hit = [r for r in rows if want.lower().replace(" ", "") in
               (r["name"] or "").lower().replace(" ", "")]
        for r in hit:
            L, A = r["legacy"], r["assets"]
            print("  %-24s %s" % (want, r["guid"][:8]))
            print("     legacy v=%-6d f=%-6d size=%s" % (L["vertices"], L["faces"], L["size"]))
            print("     assets v=%-6d f=%-6d size=%s  ratio=%.3f"
                  % (A["vertices"], A["faces"], A["size"], r["ratio"]))
        if not hit:
            print("  %-24s 未在 assets 里找到同名网格" % want)

    # 旧产物里 size 恰好是 2.0/2000 的（单位立方体特征）
    cube = [r for r in rows if all(abs(x - 2.0) < 0.01 or abs(x - 2000.0) < 1.0
                                   for x in r["legacy"]["size"])
            and max(r["legacy"]["size"]) > 1]
    print("\nmesh_clean3 里 bbox 恰为 2×2×2 或 2000³ 的件：%d" % len(cube))
    for r in cube[:20]:
        print("   %s %-30s legacy=%s assets=%s" % (r["guid"][:8], (r["name"] or "")[:30],
                                                   r["legacy"]["size"], r["assets"]["size"]))

    out = os.path.join(os.environ.get("TEMP", "."), "review_mesh_legacy.json")
    json.dump(rows, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("\nwrote", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
