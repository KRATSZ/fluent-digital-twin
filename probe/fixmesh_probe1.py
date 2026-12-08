# -*- coding: utf-8 -*-
"""fixmesh_probe1 —— 摸清 Mesh3D 成员与 ArraySinglePrimitive 的对位关系。

用审查员独立实现 review_mesh_nrbf.py（只读、不改它）打印：
  * 每个文件的 Mesh3D 记录数、成员名列表、每个成员的值类型（primitive / MemberReference / null）
  * 有数组的成员的 count/pt
用法:
  python fixmesh_probe1.py <guid> [<guid> ...]
"""
import glob
import os as _os  # 原厂路径：环境变量优先，缺省值与厂商默认安装位一致
def _envpath(var, default):
    return _os.environ.get(var) or default
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import review_mesh_nrbf as NB

MESH_DIR = _envpath('FLUENT_MESH_DB', _envpath('FLUENT_MESH_DB', 'C:\\ProgramData\\Tecan\\VisionX\\DataBase\\SystemSpecific\\Worktable\\Meshes'))


def find(guid):
    hits = glob.glob(os.path.join(MESH_DIR, guid + "*.xmsh"))
    if not hits:
        raise SystemExit("找不到 " + guid)
    return hits[0]


def main(argv):
    guids = argv or ["34d75692", "f8660fb6", "63153c7b", "010d94bd", "e65e83ba"]
    for g in guids:
        path = find(g)
        r = NB.decode(path)
        print("=" * 110)
        print("%-12s %-28s parts=%d offset=%s payload=%d recs=%d prim=%s"
              % (g, r["name"][:28], r["part_count"], r["deflate_offset"],
                 r["payload_bytes"], r["nrbf_records"], r["array_counts"]))
        print("class_names:", r["class_names"])
        for i, p in enumerate(r["parts"][:4]):
            print(" part[%d] class=%s oid=%s members=%s" %
                  (i, p["class_name"], p["object_id"], p["members"]))
            print("   member_types=%s" % p["member_types"])
            print("   refs=%s" % p["refs"])
            print("   specs=%s" % p["specs"])
            print("   nonarray=%s" % p["nonarray_members"])
        if r["part_count"] > 4:
            print("  ... 共 %d 个 part" % r["part_count"])
            # 统计：有没有 part 缺 vertices / 有 textureCoords
            miss = [i for i, p in enumerate(r["parts"]) if "vertices" not in p["arrays"]]
            uvs = [i for i, p in enumerate(r["parts"]) if "textureCoords" in p["arrays"]]
            print("  缺 vertices 的 part: %s" % (miss[:10],))
            print("  有 textureCoords 的 part: %s" % (uvs[:10],))


if __name__ == "__main__":
    main(sys.argv[1:])
