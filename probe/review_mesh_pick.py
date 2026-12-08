# -*- coding: utf-8 -*-
"""根因定位：作者的顶点数组选择规则 vs NRBF 成员语义。

作者规则（core/xmsh.py:217 `pick_parts`）：
  「段内**最大的「位置型」float32 数组**」= 顶点表。
判据 `classify_rows`（core/xmsh.py:196）：有限行 ≥95% 且模长均值不离 1 → position。

本脚本逐个 part 复算该规则，并与 NRBF 里真正的 `vertices` 成员比对，
统计有多少 part 会被规则选错、选到了哪个成员（通常是 textureCoords）。

  python review_mesh_pick.py [--verbose]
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

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import review_mesh_nrbf as NB            # noqa: E402

MESH_SRC = _envpath('FLUENT_MESH_DB', _envpath('FLUENT_MESH_DB', 'C:\\ProgramData\\Tecan\\VisionX\\DataBase\\SystemSpecific\\Worktable\\Meshes'))


def classify_like_author(R):
    """逐行照抄 core/xmsh.py:196 classify_rows 的判据（用于复现其选择结果）。"""
    if len(R) == 0:
        return "empty"
    fin = np.isfinite(R).all(axis=1)
    if fin.mean() < 0.95:
        return "sparse"
    mag = np.linalg.norm(R[fin], axis=1)
    if mag.size and abs(float(mag.mean()) - 1.0) < 0.05 and float(mag.std()) < 0.1:
        return "normal"
    return "position"


def author_pick(part):
    """返回作者会选中的成员名（rules: count%3==0, count>=9, 位置型里行数最大）。"""
    best, best_rows = None, 0
    for nm, arr in part["arrays"].items():
        if arr.dtype.kind != "f":
            continue
        if len(arr) % 3 or len(arr) < 9:
            continue
        kind = classify_like_author(arr.reshape(-1, 3))
        if kind == "position" and len(arr) // 3 > best_rows:
            best, best_rows = nm, len(arr) // 3
    return best, best_rows


def main(argv):
    verbose = "--verbose" in argv
    files = sorted(glob.glob(os.path.join(MESH_SRC, "*.xmsh")))
    bad_parts = []
    n_parts = 0
    per_file = {}
    for i, f in enumerate(files):
        res = NB.decode(f)
        if not res["ok"]:
            continue
        for k, p in enumerate(res["parts"]):
            if "triangles" not in p["arrays"]:
                continue
            n_parts += 1
            pick, rows = author_pick(p)
            true_rows = (len(p["arrays"]["vertices"]) // 3
                         if "vertices" in p["arrays"] else 0)
            if pick != "vertices":
                bad_parts.append(dict(guid=res["guid"], name=res["name"], part=k,
                                      picked=pick, picked_rows=rows,
                                      true_rows=true_rows,
                                      members={nm: (len(a) // 3 if a.dtype.kind == "f"
                                                    else len(a))
                                               for nm, a in p["arrays"].items()}))
                per_file.setdefault(res["guid"], []).append(k)
        if (i + 1) % 50 == 0:
            print("  ...%d/%d" % (i + 1, len(files)), flush=True)

    print("扫描 %d 个 xmsh，%d 个含三角形的 part" % (len(files), n_parts))
    print("作者规则选错的 part：%d，分布在 %d 个文件" % (len(bad_parts), len(per_file)))
    for g, ks in per_file.items():
        nm = next((b["name"] for b in bad_parts if b["guid"] == g), "")
        print("  %s %-34s 选错 part=%s" % (g[:8], (nm or "")[:34], ks[:12]))
    if verbose:
        for b in bad_parts[:40]:
            print("   ", b)
    tmp = os.path.join(tempfile.gettempdir(), "review_mesh_pick.json")
    json.dump(bad_parts, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("wrote", tmp)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
