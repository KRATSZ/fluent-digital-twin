# -*- coding: utf-8 -*-
"""越界面计数的口径复算：作者把「既退化又越界」的面只算进 degenerate，
于是 FINDINGS 里的「越界面 199,081」是**下界**。这里给出两个口径的真实值。

  python review_mesh_oor.py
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


def main(argv):
    files = sorted(glob.glob(os.path.join(MESH_SRC, "*.xmsh")))
    tot_raw = tot_degen = tot_oor_any = tot_oor_only = 0
    files_oor = 0
    max_parts = (0, "")
    per_file = []
    for i, f in enumerate(files):
        res = NB.decode(f)
        if not res["ok"]:
            continue
        nparts = len(res["parts"])
        if nparts > max_parts[0]:
            max_parts = (nparts, res["guid"])
        raw = deg = oor_any = oor_only = 0
        for p in res["parts"]:
            T = p["arrays"].get("triangles")
            V = p["arrays"].get("vertices")
            if T is None or V is None or len(T) % 3:
                continue
            Tr = T.reshape(-1, 3)
            nv = len(V) // 3
            raw += len(Tr)
            bad = ((Tr[:, 0] == Tr[:, 1]) | (Tr[:, 1] == Tr[:, 2]) |
                   (Tr[:, 0] == Tr[:, 2]))
            oob = (Tr < 0).any(axis=1) | (Tr >= nv).any(axis=1)
            deg += int(bad.sum())
            oor_any += int(oob.sum())
            oor_only += int((oob & ~bad).sum())
        tot_raw += raw
        tot_degen += deg
        tot_oor_any += oor_any
        tot_oor_only += oor_only
        if oor_any:
            files_oor += 1
            per_file.append((res["guid"], res["name"], raw, deg, oor_any, oor_only))
        if (i + 1) % 50 == 0:
            print("  ...%d/%d" % (i + 1, len(files)), flush=True)
    out = dict(raw_faces=tot_raw, degenerate=tot_degen,
               out_of_range_any=tot_oor_any, out_of_range_only=tot_oor_only,
               files_with_oor=files_oor, max_parts=max_parts,
               per_file=per_file)
    print(json.dumps({k: v for k, v in out.items() if k != "per_file"}, indent=1))
    print("越界出现最多的 8 个文件：")
    for r in sorted(per_file, key=lambda x: -x[4])[:8]:
        print("  %s %-30s raw=%-7d degen=%-7d oor_any=%-7d oor_only=%-7d"
              % (r[0][:8], (r[1] or "")[:30], r[2], r[3], r[4], r[5]))
    tmp = os.path.join(tempfile.gettempdir(), "review_mesh_oor.json")
    json.dump(out, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("wrote", tmp)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
