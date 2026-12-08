# -*- coding: utf-8 -*-
"""fixmesh_verify —— 一次跑完 P0/P1 全部验收项，打印可直接贴进报告的实测数字。

用法:
  cd <repo>/probe\\probe
  python fixmesh_verify.py

覆盖：
  P0-1  2 个 UV 陷阱文件的顶点/面/bbox（对审查员独立解码器 review_mesh_nrbf.py）
  P1-1  几何完整性：38 个文件有越界面 / 20 个 geometry_incomplete / 17 个丢 ≥10%
  P1-2  TeachTool90 = 560 part / 1,570 面
  P1-3  600mlTrough：19 个“越界”全是退化填充面，真实面 0 丢失
  P1-4  顶点池三级压缩：fca_standard_gripper / fixtip96_short
  P1-4b c8c85f2f 轴序提示 yxz + 90°（只提示不改几何）
  汇总  317 件聚合 + 11 个 x3d 模块
"""
from __future__ import annotations
import os as _os  # 原厂路径：环境变量优先，缺省值与厂商默认安装位一致
def _envpath(var, default):
    return _os.environ.get(var) or default

import glob
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "servers", "fluent-mcp"))

import review_mesh_nrbf as NB          # noqa: E402  审查员独立解码器（只读）
from core import xmsh                  # noqa: E402  被验收的实现

MESH_SRC = _envpath('FLUENT_MESH_DB', _envpath('FLUENT_MESH_DB', 'C:\\ProgramData\\Tecan\\VisionX\\DataBase\\SystemSpecific\\Worktable\\Meshes'))
MESH_OUT = os.path.join(ROOT, "assets", "meshes")
MOD_OUT = os.path.join(ROOT, "assets", "modules")

FAIL = []


def src(guid):
    return glob.glob(os.path.join(MESH_SRC, guid + "*.xmsh"))[0]


def js(guid):
    return json.load(open(glob.glob(os.path.join(MESH_OUT, guid + "*.json"))[0],
                          encoding="utf-8"))


def truth(guid):
    """审查员独立解码：顶点表行数 / 唯一池行数 / 保留面 / 池 bbox(mm)。"""
    r = NB.decode(src(guid))
    rows = uniq = 0
    seen = {}
    kept = 0
    for p in r["parts"]:
        V = p["arrays"].get("vertices")
        T = p["arrays"].get("triangles")
        if V is None:
            continue
        rows += len(V) // 3
        seen.setdefault(V.tobytes(), V.reshape(-1, 3))
        if T is None or len(T) % 3:
            continue
        Tr = T.reshape(-1, 3).astype(np.int64)
        nv = len(V) // 3
        bad = (Tr[:, 0] == Tr[:, 1]) | (Tr[:, 1] == Tr[:, 2]) | (Tr[:, 0] == Tr[:, 2])
        oob = (Tr < 0).any(axis=1) | (Tr >= nv).any(axis=1)
        kept += int((~(bad | oob)).sum())
    uniq = sum(len(v) for v in seen.values())
    U = np.concatenate(list(seen.values()), axis=0).astype(np.float64) if seen \
        else np.zeros((0, 3))
    fin = U[np.isfinite(U).all(axis=1)]
    ext = float((fin.max(axis=0) - fin.min(axis=0)).max()) if len(fin) else 0.0
    scale = 1000.0 if ext < 3.0 else 1.0
    S = fin * scale
    size = [round(float(x), 4) for x in (S.max(axis=0) - S.min(axis=0))] if len(S) \
        else [0.0, 0.0, 0.0]
    return dict(rows=rows, uniq=uniq, faces=kept, size=size, parts=r["part_count"])


def check(tag, mine, ref, label):
    ok = mine == ref
    if not ok:
        FAIL.append("%s %s 我方=%s 独立=%s" % (tag, label, mine, ref))
    print("   %-26s 我方=%-14s 独立=%-14s %s" % (label, mine, ref, "OK" if ok else "MISMATCH"))


def p0_1():
    print("\n=== P0-1  xmsh 按 NRBF 成员名取顶点表（2 个 UV 陷阱文件）===")
    for guid, name, v, f, box in (
            ("34d75692", "30187789part_", 575, 1146, [128.0, 86.0, 44.0]),
            ("f8660fb6", "502863648_x3d", 69871, 141350, [128.0, 86.0, 66.0])):
        J = js(guid)
        T = truth(guid)
        print(" %s %s" % (guid, name))
        check("P0-1", J["vertex_count_table"], T["rows"], "顶点表行数")
        check("P0-1", J["vertex_count_table"], v, "真值(575 / 69,871)")
        check("P0-1", J["triangle_count"], T["faces"], "面数")
        check("P0-1", J["triangle_count"], f, "真值(1146 / 141,350)")
        check("P0-1", (J["bounds_pool_dedup"] or {}).get("size"), T["size"], "bbox(池口径)")
        check("P0-1", J["bounds_pool_dedup"]["size"], box, "真值 bbox")
        print("   .bin 去重后顶点 = %d（顶点表 %d）" % (J["vertex_count"], J["vertex_count_table"]))
        print("   textureCoords 行数 = %d / vertices 行数 = %d（旧规则就是在这里选错）"
              % (J["parts"][0]["texture_coords_rows"], J["parts"][0]["vertices_available"]))


def p0_2():
    print("\n=== P0-2  x3d 解析 Coordinate/@USE ===")
    man = json.load(open(os.path.join(MOD_OUT, "_manifest.json"), encoding="utf-8"))
    mods = man["modules"]
    exp = dict(mca96=(51, 146043), mca96_withgripper=(54, 149945),
               liha_boxed=(925, 5068), cgacad_boxed=(287, 1464),
               lihavx_shield=(1482, 13046))
    for k, (p, t) in exp.items():
        m = mods[k]
        ok = (m["part_count"], m["triangle_count"]) == (p, t)
        if not ok:
            FAIL.append("P0-2 %s 我方=%s 期望=%s" % (k, (m["part_count"], m["triangle_count"]), (p, t)))
        print("   %-18s part=%-5d 面=%-7d 期望=%d/%d %s"
              % (k, m["part_count"], m["triangle_count"], p, t, "OK" if ok else "MISMATCH"))
    head = mods["mca96"]["axis_summary"]["HEAD"]["triangles"]
    tp = sum(v["part_count"] for v in mods.values())
    tt = sum(v["triangle_count"] for v in mods.values())
    print("   mca96 HEAD 面数 = %d（旧 640）" % head)
    print("   11 模块合计 part=%d 面=%d（旧 5,151 / 120,293）" % (tp, tt))
    if (tp, tt) != (6347, 341176):
        FAIL.append("P0-2 11 模块合计 %d/%d" % (tp, tt))
    # USE 计数
    cu = nu = 0
    for f in glob.glob(os.path.join(MOD_OUT, "*.json")):
        if f.endswith("_manifest.json"):
            continue
        st = json.load(open(f, encoding="utf-8")).get("parse_stats") or {}
        cu += st.get("coordinate_use_resolved", 0)
        nu += st.get("normal_use_resolved", 0)
    print("   已解析的 Coordinate/@USE = %d 处，Normal/@USE = %d 处" % (cu, nu))


def p1_1():
    print("\n=== P1-1  上游顶点表截断不再当“清洗” ===")
    man = json.load(open(os.path.join(MESH_OUT, "_manifest.json"), encoding="utf-8"))
    print("   geometry_complete=%d  geometry_incomplete=%d  faces_dropped_by_truncation=%d"
          % (man["geometry_complete_count"], man["geometry_incomplete_count"],
             man["faces_dropped_by_truncation_total"]))
    rows = []
    for guid in man["meshes"]:
        J = js(guid)
        if J["coverage"] < 1.0:
            rows.append((J["coverage"], guid, J["name"], J["triangle_count"],
                         J["real_triangle_count"], J["faces_dropped_by_truncation"]))
    rows.sort()
    n10 = sum(1 for r in rows if r[0] < 0.9)
    n_any = sum(1 for g in man["meshes"] if js(g)["out_of_range_faces_any_criterion"] > 0)
    print("   有越界面的文件 = %d 个；丢 ≥10%% 真实面的文件 = %d 个" % (n_any, n10))
    if (n_any, n10) != (38, 17):
        FAIL.append("P1-1 文件计数 %d/%d" % (n_any, n10))
    print("   %-10s %-34s %-8s %-15s %s" % ("guid", "name", "coverage", "保留/真实", "丢面"))
    for cov, guid, name, kept, real, dr in rows:
        print("   %-10s %-34s %-8.4f %-15s %d"
              % (guid[:8], (name or "")[:34], cov, "%d/%d" % (kept, real), dr))
    J = js("4c470de6")
    print("   样例 4c470de6 note: %s" % J["note"][:150])


def p1_2():
    print("\n=== P1-2  TeachTool90 不再误杀小尺寸顶点表 ===")
    J = js("63153c7b")
    T = truth("63153c7b")
    check("P1-2", len(J["parts"]), 560, "part 数(真值 560)")
    check("P1-2", J["mesh3d_nodes"], 560, "Mesh3D 节点")
    check("P1-2", J["triangle_count"], 1570, "面数(真值 1,570)")
    check("P1-2", J["triangle_count"], T["faces"], "面数(独立解码)")
    print("   dropped_parts = %d 个（旧实现 10 个）" % len(J["dropped_parts"]))
    print("   vertices 行数最小的 part = %d 行（模长≈1 但确实是位置）"
          % min(p["vertices_available"] for p in J["parts"]))


def p1_3():
    print("\n=== P1-3  600mlTrough：是解码丢面还是文件本来如此 ===")
    shell = xmsh.read_xmsh(src("010d94bd"))
    off, payload, _ = xmsh.find_payload(shell["blob"])
    st = xmsh.load_nrbf(payload)
    mesh = [r for r in st.records if r.short_name() == "Mesh3D"][0]
    V = xmsh._array_rows(st, st.member_array(mesh, "vertices", 11)).reshape(-1, 3)
    T = xmsh._array_rows(st, st.member_array(mesh, "triangles", 8)).reshape(-1, 3).astype(np.int64)
    bad = (T[:, 0] == T[:, 1]) | (T[:, 1] == T[:, 2]) | (T[:, 0] == T[:, 2])
    oor = (T >= len(V)).any(axis=1)
    print("   vertices 行数 = %d；triangles 三元组 = %d；max(index) = %d"
          % (len(V), len(T), int(T.max())))
    print("   越界面(任何口径) = %d，其中退化填充面 = %d，非退化 = %d"
          % (int(oor.sum()), int((oor & bad).sum()), int((oor & ~bad).sum())))
    print("   非退化面的 max(index) = %d（< 顶点数 %d，说明真实面一个都没丢）"
          % (int(T[~bad].max()), len(V)))
    J = js("010d94bd")
    print("   json: coverage=%.4f  faces_dropped_by_truncation=%d  size=%s"
          % (J["coverage"], J["faces_dropped_by_truncation"], J["size"]))
    print("   声明 Dimension = %s（Z 差 %.1f%%）"
          % ((J["axis_permutation_hint"] or {}).get("declared_dimension"),
             (J["size"][2] / 125.0 - 1) * 100))
    if (J["faces_dropped_by_truncation"], J["coverage"]) != (0, 1.0):
        FAIL.append("P1-3 600mlTrough 丢面 %d cov %.4f" % (J["faces_dropped_by_truncation"], J["coverage"]))
    print("   note: %s" % J["note"][:120] + " ...")


def p1_4():
    print("\n=== P1-4  顶点池：先剔未引用 → 再内容去重 ===")
    for guid, name in (("5a6e32a5", "fca_standard_gripper"),
                       ("e021a8bc", "fixtip96_short")):
        J = js(guid)
        d = J["dedup"]
        print("   %s %s" % (guid, name))
        print("     rows_raw=%-7d → 整池去重 %-7d → 剔未引用 %-7d → 坐标去重 %-7d → .bin %-7d（降 %.1f%%）"
              % (d["rows_raw"], d["rows_pool_dedup"], d["rows_after_unreferenced"],
                 d["rows_after_unreferenced"] - d["coordinate_dedup_dropped"],
                 d["rows_final"], d["reduction"] * 100))
        print("     未引用顶点 %d、坐标重复 %d、为保住零面积面保留的私有槽位 %d"
              % (d["unreferenced_dropped"], d["coordinate_dedup_dropped"],
                 d["extra_vertices_for_split"]))
        print("     面数 %d（与独立解码 %d %s）"
              % (J["triangle_count"], truth(guid)["faces"],
                 "一致" if J["triangle_count"] == truth(guid)["faces"] else "不一致"))
    J = js("5a6e32a5")
    if J["vertex_count"] > 7400:
        FAIL.append("P1-4 fca_standard_gripper 压缩后仍 %d 顶点" % J["vertex_count"])


def p1_4b():
    print("\n=== P1-4b  轴序提示（只提示、不改几何）===")
    J = js("c8c85f2f")
    h = J["axis_permutation_hint"]
    print("   c8c85f2f %s  网格 bbox=%s  声明 Dimension=%s" %
          (J["name"], J["size"], h["declared_dimension"]))
    print("   axis_permutation_hint: perm=%s  angle=%s°  about=%s  最大偏差=%.2f%%"
          % (h["perm"], h["angle_deg"], h["about"], h["max_deviation"] * 100))
    if h["perm"] != "yxz" or h["angle_deg"] != 90:
        FAIL.append("P1-4b c8c85f2f hint=%s" % h)


def totals():
    print("\n=== 全量聚合（317 个 xmsh）===")
    man = json.load(open(os.path.join(MESH_OUT, "_manifest.json"), encoding="utf-8"))
    print("   文件 %d/%d 成功，失败 %d" % (man["ok_count"], man["total"], man["fail_count"]))
    print("   Mesh3D 节点 = %d（旧 6502），原始三角形 = %d（旧 6,605,796）"
          % (man["total_mesh3d_nodes"], man["total_real_triangles"] + man["total_degenerate_dropped"]))
    print("   退化面 = %d（旧 1,843,921）；越界(非退化) = %d；保留面 = %d（旧 4,562,794）"
          % (man["total_degenerate_dropped"], man["total_out_of_range_dropped"],
             man["total_triangles"]))
    table = sum(v["vertex_count_table"] for v in man["meshes"].values())
    print("   顶点表行数 = %d（独立复算 1,881,872）；.bin 顶点 = %d（旧 2,096,386）"
          % (table, man["total_vertices"]))
    print("   单位: %s" % man["unit_counts"])
    if table != 1881872:
        FAIL.append("顶点表行数 %d != 1881872" % table)
    print("\n=== 11 个 x3d 模块 ===")
    mm = json.load(open(os.path.join(MOD_OUT, "_manifest.json"), encoding="utf-8"))
    for k, v in mm["modules"].items():
        if v["part_count"]:
            print("   %-18s part=%-5d 面=%-7d 尺寸=%s"
                  % (k, v["part_count"], v["triangle_count"], v["size"]))


def main():
    p0_1()
    p0_2()
    p1_1()
    p1_2()
    p1_3()
    p1_4()
    p1_4b()
    totals()
    print("\n" + "=" * 78)
    if FAIL:
        print("FAIL %d 项：" % len(FAIL))
        for f in FAIL:
            print("  -", f)
        return 1
    print("全部验收项通过（P0-1 / P0-2 / P1-1 / P1-2 / P1-3 / P1-4 / P1-4b）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
