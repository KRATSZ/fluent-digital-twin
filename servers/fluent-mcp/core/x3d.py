# -*- coding: utf-8 -*-
"""Tecan ``.x3d``（X3D / VRML97 文本）仪器模块解析。

实测位置
--------
``%FLUENT_META%``（默认值见 :mod:`core.paths`）
下的 ``Instrument`` / ``Mca96`` / ``Mca384`` / ``Liha`` / ``Cga`` / ``Grippers``。
路径统一由 :mod:`core.paths` 提供（环境变量 ``FLUENT_META``）。

结构
----
* 几何节点只有一种：``IndexedFaceSet``（``coordIndex`` 用 ``-1`` 分隔多边形，
  三角形直接就是三元组）。部分模型零件文件（``Grippers\\*.x3d``）只有
  ``Metadata``（``AxisConfig`` / ``CenterOffset`` / ``SpreadOffset`` …），**不含几何**。
* 层级靠 ``Transform`` 的 ``DEF`` 名字：``X_AXIS > Y_AXIS > Z_AXIS > HEAD``。
  实测三个轴的 ``translation`` 全是 ``0 0 0``（静止姿态），真实运动由软件驱动，
  所以这里导出的是「文件里写死的世界矩阵」，不做任何摆位/运动学推断。
* 单位是**米**。``parse()`` 返回的 ``V`` 已 ×1000 换成毫米，
  配套的 ``matrix`` 也已经把 1000 倍缩放并进旋转/平移里
  （``M_mm = S(1000) · M · S(1/1000)`` —— 即 ``S @ M @ Si``：旋转不变、
  平移分量乘 1000；所以 ``world = V_mm · Rᵀ + 1000·t``）。
* 颜色取 ``Appearance/Material/@diffuseColor``，没有就用默认灰 ``[0.74,0.76,0.80]``。
* **``USE`` 必须解析**（P0-2 返工点）。X3D/VRML97 里 ``DEF`` + ``USE`` 是节点复用：
  ``Shape`` / ``IndexedFaceSet`` / ``Transform`` / ``Group`` / ``Coordinate`` /
  ``Material`` / ``Normal`` 上都可能出现 ``USE="ID"``。早期实现只解元素级 ``USE``，
  漏了 ``<Coordinate USE="…"/>``，于是 ``Mca96.x3d`` 少 6 个 part / 106,384 个三角形
  （HEAD 从 640 面变成应有 107,024 面）、``liha_boxed`` 少 900 个 Shape
  （11 个模块合计 5,151 part / 120,293 面，真实值 6,347 part / 341,176 面）。
  实现要点（这个坑踩过一次，写在这里防回归）：
  **``xml.etree.ElementTree`` 的 Element 在没有子节点时布尔值为 ``False``**，
  所以 ``resolve(x) or x`` 会把已经解析到的 DEF 元素（空元素，如
  ``<Coordinate point="…"/>``）又换回 USE 占位符 —— 必须写成
  ``r = resolve(x); if r is None: r = x``。

用法
----
::

    from core import x3d
    parts = x3d.parse(r"...\\Mca96\\Mca96.x3d")
    parts[0].node_path      # 'X_AXIS/Y_AXIS/Z_AXIS/HEAD'
    parts[0].matrix         # 4x4，mm 空间
    parts[0].V, parts[0].F  # 顶点(mm) / 三角形
    parts[0].axis           # 'X_AXIS'（最外层已知轴）/ 'FRAME'

命令行::

    python core/x3d.py all <out_dir>            # 全部 x3d -> bin + json
    python core/x3d.py one <x3d> <out_dir>
"""

from __future__ import annotations

import glob
import json
import os
import sys
import xml.etree.ElementTree as ET
from typing import Dict, List, Optional, Tuple

import numpy as np

try:                                        # 作为包导入（正常用法）
    from . import meshbin, paths
except ImportError:                         # 直接 python core/x3d.py 运行
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import meshbin                           # type: ignore
    import paths                             # type: ignore

UNIT_SCALE_TO_MM = 1000.0                   # x3d 用米，导出统一毫米
DEFAULT_COLOR = [0.74, 0.76, 0.80]

#: 已知轴层级名（大小写不敏感）。顺序 = 由外到内的典型嵌套顺序。
AXIS_NAMES = ("X_AXIS", "Y_AXIS", "Z_AXIS", "HEAD")

#: 会携带子节点、但不改坐标系的容器
CONTAINER_TAGS = {"Group", "StaticGroup", "Anchor", "Collision", "Billboard",
                  "Switch", "LOD", "Scene", "X3D", "ProtoInstance", "Metadata"}


# --------------------------------------------------------------------------- #
# 数学
# --------------------------------------------------------------------------- #
def rotation_matrix(axis, angle: float) -> np.ndarray:
    """X3D ``rotation="x y z a"`` → 4×4（右手、弧度）。"""
    a = np.asarray(axis, dtype=np.float64)
    n = float(np.linalg.norm(a))
    if n < 1e-12:
        return np.eye(4)
    x, y, z = a / n
    c, s = float(np.cos(angle)), float(np.sin(angle))
    R = np.eye(4)
    R[:3, :3] = [[c + x * x * (1 - c), x * y * (1 - c) - z * s, x * z * (1 - c) + y * s],
                 [y * x * (1 - c) + z * s, c + y * y * (1 - c), y * z * (1 - c) - x * s],
                 [z * x * (1 - c) - y * s, z * y * (1 - c) + x * s, c + z * z * (1 - c)]]
    return R


def _floats(text: str, n: int) -> Optional[List[float]]:
    try:
        v = [float(x) for x in text.replace(",", " ").split()]
    except ValueError:
        return None
    return v if len(v) >= n else None


def node_matrix(node: ET.Element) -> np.ndarray:
    """X3D ``Transform`` 的局部矩阵：``T · Tc · R · S · Tc⁻¹``（center 默认 0）。

    注意 X3D 规定顺序就是先缩放、再旋转、最后平移；``translation`` 不受缩放影响。
    """
    t = node.get("translation")
    r = node.get("rotation")
    s = node.get("scale")
    c = node.get("center")
    M = np.eye(4)
    if t:
        v = _floats(t, 3)
        if v:
            M[:3, 3] = v[:3]
    center = np.zeros(3)
    if c:
        v = _floats(c, 3)
        if v:
            center = np.array(v[:3])
    R = np.eye(4)
    if r:
        v = _floats(r, 4)
        if v:
            R[:3, :3] = rotation_matrix(v[:3], v[3])[:3, :3]
    S = np.eye(4)
    if s:
        v = _floats(s, 3)
        if v:
            S[0, 0], S[1, 1], S[2, 2] = v[:3]
    if np.any(center):
        Tc = np.eye(4)
        Tc[:3, 3] = center
        Tci = np.eye(4)
        Tci[:3, 3] = -center
        return M @ Tc @ R @ S @ Tci
    return M @ R @ S


def local(tag: str) -> str:
    return tag.split("}")[-1]


# --------------------------------------------------------------------------- #
# Part
# --------------------------------------------------------------------------- #
class Part:
    """一个 Shape 解析出的几何 + 它在文件里的位置。

    属性
    ----
    node_path : str       DEF 名路径，如 ``'X_AXIS/Y_AXIS/Z_AXIS/HEAD'``
    def_name  : str       几何节点自身 DEF（没有则空串）
    matrix    : (4,4)     mm 空间世界矩阵（``V`` 已是 mm，可直接 ``V @ R.T + t``）
    V         : (N,3) f32 毫米
    F         : (M,3) u32 三角形
    color     : list[3]   diffuseColor
    axis      : str       最外层已知轴（X_AXIS/Y_AXIS/Z_AXIS/HEAD），否则 'FRAME'
    head      : bool      路径里是否出现 HEAD
    """

    __slots__ = ("node_path", "def_name", "matrix", "V", "F", "color", "axis",
                 "root_axis", "axis_path", "head", "geom_type", "polygons",
                 "normal_rows")

    def __init__(self, node_path: str, def_name: str, matrix: np.ndarray,
                 V: np.ndarray, F: np.ndarray, color: List[float],
                 geom_type: str = "IndexedFaceSet", polygons: int = 0,
                 normal_rows: int = 0):
        self.node_path = node_path
        self.def_name = def_name
        self.matrix = matrix
        self.V = V
        self.F = F
        self.color = color
        self.geom_type = geom_type
        self.polygons = polygons
        self.normal_rows = normal_rows
        names = [p.upper() for p in node_path.split("/") if p]
        hits = [n for n in names if n in AXIS_NAMES]
        # axis = 路径里**最深**的已知轴（X_AXIS 是整机根，Y/Z 才是各运动层），
        # root_axis = 最外层已知轴，axis_path = 经过的全部轴名。
        self.axis = hits[-1] if hits else "FRAME"
        self.root_axis = hits[0] if hits else "FRAME"
        self.axis_path = hits
        self.head = "HEAD" in names

    # -- 便捷量 --------------------------------------------------------- #
    @property
    def kind(self) -> str:
        """所属轴（与 ``axis`` 同值，任务书里的字段名是 ``kind``）。"""
        return self.axis

    @property
    def vertex_count(self) -> int:
        return int(len(self.V))

    @property
    def triangle_count(self) -> int:
        return int(len(self.F))

    def world(self) -> np.ndarray:
        """世界坐标顶点（毫米）。"""
        M = self.matrix
        return (self.V.astype(np.float64) @ M[:3, :3].T) + M[:3, 3]

    def bounds(self) -> Tuple[List[float], List[float], List[float]]:
        return _bounds(self.world())

    def node_path_parts(self) -> List[str]:
        return [p for p in self.node_path.split("/") if p]

    def to_json(self) -> Dict:
        lo, hi, size = self.bounds()
        return dict(node_path=self.node_path,
                    def_name=self.def_name,
                    axis=self.axis,
                    kind=self.axis,
                    root_axis=self.root_axis,
                    axis_path=self.axis_path,
                    head=self.head,
                    geom_type=self.geom_type,
                    color=[round(float(x), 4) for x in self.color],
                    matrix=[[round(float(x), 6) for x in row] for row in self.matrix],
                    vertex_count=self.vertex_count,
                    triangle_count=self.triangle_count,
                    bounds_min=lo, bounds_max=hi, size=size)

    def __repr__(self) -> str:                                  # pragma: no cover
        return "Part(%s v=%d t=%d axis=%s)" % (self.node_path or "<root>",
                                               self.vertex_count, self.triangle_count,
                                               self.axis)


def _bounds(V: np.ndarray) -> Tuple[List[float], List[float], List[float]]:
    if len(V) == 0:
        return [0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
    fin = V[np.isfinite(V).all(axis=1)]
    if len(fin) == 0:
        return [0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
    lo = fin.min(axis=0)
    hi = fin.max(axis=0)
    return ([round(float(x), 4) for x in lo], [round(float(x), 4) for x in hi],
            [round(float(hi[i] - lo[i]), 4) for i in range(3)])


# --------------------------------------------------------------------------- #
# 几何读取
# --------------------------------------------------------------------------- #
def collect_defs(root: ET.Element) -> Dict[str, ET.Element]:
    """``DEF`` 名 → 元素（全文档，X3D 允许跨场景图 ``USE``）。"""
    defs: Dict[str, ET.Element] = {}
    for el in root.iter():
        d = el.get("DEF")
        if d:
            defs[d] = el
    return defs


def resolve(el: Optional[ET.Element], defs: Dict[str, ET.Element],
            depth: int = 0) -> Optional[ET.Element]:
    """顺着 ``USE`` 解到 ``DEF`` 的元素；解不到返回 ``None``。

    **不要**写 ``resolve(x) or x``：``ElementTree`` 的空 Element（没有子节点，
    例如 ``<Coordinate point="…"/>``）布尔值为 ``False``，会把解出来的真元素
    又换回 USE 占位符 → 几何照样丢（这正是 P0-2 第一次没修干净的原因）。
    """
    if el is None or depth > 40:
        return None
    use = el.get("USE")
    if not use:
        return el
    target = defs.get(use)
    if target is None:
        return None
    return resolve(target, defs, depth + 1)


def _points(coord_node: Optional[ET.Element], defs: Optional[Dict[str, ET.Element]] = None,
            cache: Optional[Dict[int, Optional[np.ndarray]]] = None) -> Optional[np.ndarray]:
    """``Coordinate`` 节点 → (N,3) float64。支持 ``USE`` 引用（走 defs 解引用）。

    ``cache`` 按元素 id 缓存解析结果：``Mca96.x3d`` 里那张 52,553 点的共享坐标表
    会被几十个 ``<Coordinate USE="ID…"/>`` 复用，不缓存就要重复解析几十遍。
    """
    if coord_node is None:
        return None
    if defs is not None:
        r = resolve(coord_node, defs)          # 注意：这里不能写 `or coord_node`
        coord_node = r                          # 解不到就保持 None，由调用方计数
        if coord_node is None:
            return None
    key = id(coord_node)
    if cache is not None and key in cache:
        return cache[key]
    pts = coord_node.get("point")
    out: Optional[np.ndarray] = None
    if pts:
        arr = np.array([float(x) for x in pts.replace(",", " ").split()], dtype=np.float64)
        if len(arr) >= 9 and len(arr) % 3 == 0:
            out = arr.reshape(-1, 3)
    if cache is not None:
        cache[key] = out
    return out


def _fan(poly: List[int]) -> List[Tuple[int, int, int]]:
    return [(poly[0], poly[i], poly[i + 1]) for i in range(1, len(poly) - 1)]


def _triangles_from_coord_index(text: str) -> Tuple[np.ndarray, int]:
    """``coordIndex`` → (M,3) 三角形；``-1`` 分隔多边形，按扇形三角化。"""
    idx = [int(x) for x in text.replace(",", " ").split()]
    tris: List[Tuple[int, int, int]] = []
    poly: List[int] = []
    polys = 0
    for k in idx:
        if k < 0:
            if len(poly) >= 3:
                tris.extend(_fan(poly))
                polys += 1
            poly = []
        else:
            poly.append(k)
    if len(poly) >= 3:
        tris.extend(_fan(poly))
        polys += 1
    return np.array(tris, dtype=np.int64).reshape(-1, 3), polys


def _triangles_from_index(text: str, mode: str = "triangles") -> Tuple[np.ndarray, int]:
    """``index`` → (M,3)。支持 IndexedTriangleSet / *FanSet / *StripSet。"""
    idx = [int(x) for x in text.replace(",", " ").split()]
    if mode == "triangles":
        n = len(idx) // 3 * 3
        return np.array(idx[:n], dtype=np.int64).reshape(-1, 3), n // 3
    if mode == "fan":
        return np.array(_fan(idx), dtype=np.int64).reshape(-1, 3), max(len(idx) - 2, 0)
    if mode == "strip":
        tris = [(idx[i], idx[i + 1], idx[i + 2]) for i in range(len(idx) - 2)]
        return np.array(tris, dtype=np.int64).reshape(-1, 3), len(tris)
    return np.zeros((0, 3), dtype=np.int64), 0


def _normals_count(ifs: ET.Element, defs: Dict[str, ET.Element], stats: Dict) -> int:
    """``IndexedFaceSet/Normal`` 的行数（支持 ``USE``）。只用于统计与证据留痕。"""
    for sub in ifs:
        if local(sub.tag) != "Normal":
            continue
        node = sub
        if node.get("USE"):
            stats["normal_use_seen"] = stats.get("normal_use_seen", 0) + 1
            real = resolve(node, defs)
            if real is None:
                stats["normal_use_unresolved"] = stats.get("normal_use_unresolved", 0) + 1
                return 0
            node = real
            stats["normal_use_resolved"] = stats.get("normal_use_resolved", 0) + 1
        vec = node.get("vector")
        if not vec:
            return 0
        try:
            n = len([float(x) for x in vec.replace(",", " ").split()])
        except ValueError:
            return 0
        return n // 3
    return 0


def _shape_geometry(shape: ET.Element, stats: Dict, defs: Dict[str, ET.Element],
                    cache: Dict[int, Optional[np.ndarray]]) -> Optional[Dict]:
    """从一个 Shape 里取几何，返回 ``dict(V, F, geom_type, polygons, normal_rows)``。

    所有 ``USE`` 都在这里解掉：``Shape`` 的几何子节点（``IndexedFaceSet`` 等）、
    ``Coordinate``、``Normal``。解不到就计数并跳过（``coordinate_missing`` 现在
    只在真解不到时才会涨 —— 以前 ``<Coordinate USE="…"/>`` 全被当成缺失）。
    """
    for ch in shape:
        node = ch
        if node.get("USE"):
            real = resolve(node, defs)
            if real is None:
                stats["unresolved_use"] = stats.get("unresolved_use", 0) + 1
                continue
            node = real
        gt = local(node.tag)
        if gt == "Appearance":
            continue
        if gt in ("IndexedFaceSet", "IndexedTriangleSet",
                  "IndexedTriangleFanSet", "IndexedTriangleStripSet"):
            pts = None
            coord_use = coord_unresolved = 0
            for sub in node:
                if local(sub.tag) != "Coordinate":
                    continue
                if sub.get("USE"):
                    coord_use += 1
                    if resolve(sub, defs) is None:
                        coord_unresolved += 1
                        continue
                got = _points(sub, defs, cache)
                if got is not None:
                    pts = got
            if pts is None:
                if coord_use:
                    stats["coordinate_missing"] += 1
                if coord_unresolved:
                    stats["coordinate_use_unresolved"] = \
                        stats.get("coordinate_use_unresolved", 0) + 1
                key = "indexed_face_set_no_coordinate" if gt == "IndexedFaceSet" \
                    else "indexed_triangle_set_no_coordinate"
                stats[key] += 1
                return None
            if coord_use:
                stats["coordinate_use_resolved"] = \
                    stats.get("coordinate_use_resolved", 0) + coord_use
            normal_rows = _normals_count(node, defs, stats)
            if gt == "IndexedFaceSet":
                ci = node.get("coordIndex")
                if not ci:
                    stats["indexed_face_set_no_index"] += 1
                    return None
                F, polys = _triangles_from_coord_index(ci)
            else:
                ix = node.get("index")
                if not ix:
                    stats["indexed_triangle_set_no_index"] += 1
                    return None
                mode = {"IndexedTriangleSet": "triangles",
                        "IndexedTriangleFanSet": "fan",
                        "IndexedTriangleStripSet": "strip"}[gt]
                F, polys = _triangles_from_index(ix, mode)
            return dict(V=pts, F=F, geom_type=gt, polygons=polys,
                        normal_rows=normal_rows)
        if gt in ("TriangleSet", "TriangleFanSet", "TriangleStripSet"):
            stats["non_indexed_set"] += 1
            return None
        if gt in ("Box", "Sphere", "Cylinder", "Cone", "ElevationGrid", "Extrusion",
                  "IndexedLineSet", "PointSet", "Text", "Inline"):
            stats["unsupported_geometry:" + gt] = stats.get("unsupported_geometry:" + gt, 0) + 1
    stats["shape_without_geometry"] += 1
    return None


def _shape_color(shape: ET.Element, defs: Optional[Dict[str, ET.Element]] = None) -> List[float]:
    """``Appearance/Material/@diffuseColor``（``Appearance`` 与 ``Material`` 的 ``USE`` 都解）。"""
    for ch in shape:
        node = ch
        if node.get("USE") and defs is not None:
            real = resolve(node, defs)
            if real is None:
                continue
            node = real
        if local(node.tag) != "Appearance":
            continue
        for m in node.iter():
            if local(m.tag) != "Material":
                continue
            mat = m
            if mat.get("USE") and defs is not None:
                real = resolve(mat, defs)
                if real is None:
                    continue
                mat = real
            dc = mat.get("diffuseColor")
            if dc:
                v = _floats(dc, 3)
                if v:
                    return [float(x) for x in v[:3]]
    return list(DEFAULT_COLOR)


# --------------------------------------------------------------------------- #
# 主解析
# --------------------------------------------------------------------------- #
def parse(x3d_path: str, stats: Optional[Dict] = None) -> List[Part]:
    """解析一个 ``.x3d``，返回 ``Part`` 列表（世界矩阵已算好、坐标已换毫米）。

    ``stats`` 可选：传入 dict，会被填入 ``defs`` / ``use_resolved`` /
    ``shape_total`` / 各种跳过的计数，便于排查“为什么这个文件没有几何”。
    """
    if stats is None:
        stats = {}
    for key in ("shape_total", "shape_with_geometry", "coordinate_missing",
                "indexed_face_set_no_coordinate", "indexed_face_set_no_index",
                "indexed_triangle_set_no_coordinate", "indexed_triangle_set_no_index",
                "non_indexed_set", "shape_without_geometry", "use_resolved",
                "use_missing", "empty_triangles", "out_of_range_triangles",
                "coordinate_use_resolved", "coordinate_use_unresolved",
                "normal_use_resolved", "normal_use_unresolved"):
        stats.setdefault(key, 0)

    root = ET.parse(x3d_path).getroot()
    defs = collect_defs(root)
    stats["defs"] = len(defs)
    pt_cache: Dict[int, Optional[np.ndarray]] = {}

    parts: List[Part] = []
    # V 已经是毫米，所以世界矩阵要写成「毫米空间」的：M_mm = S(1000) · M · S(1/1000)
    # 这样 R 不变、平移分量变成 M 的 1000 倍，world = V_mm·Rᵀ + t_mm。
    S = np.diag([UNIT_SCALE_TO_MM] * 3 + [1.0])
    Si = np.diag([1.0 / UNIT_SCALE_TO_MM] * 3 + [1.0])

    def walk(node: ET.Element, M: np.ndarray, path: str, depth: int = 0) -> None:
        if depth > 64:                                   # 防御：杜绝 USE 自引用死循环
            stats["depth_limit"] = stats.get("depth_limit", 0) + 1
            return
        for ch in node:
            if ch.get("USE"):
                src = resolve(ch, defs)
                if src is not None:
                    stats["use_resolved"] += 1
                    walk_one(src, M, path, depth, from_use=True)
                else:
                    stats["use_missing"] += 1
                continue
            walk_one(ch, M, path, depth)

    def walk_one(node: ET.Element, M: np.ndarray, path: str, depth: int,
                 from_use: bool = False) -> None:
        tag = local(node.tag)
        if tag == "Transform":
            name = node.get("DEF") or ""
            sub = path + "/" + name if name else path
            walk(node, M @ node_matrix(node), sub, depth + 1)
        elif tag in CONTAINER_TAGS:
            if tag == "X3D":
                walk(node, M, path, depth + 1)
            elif tag == "Switch":
                which = node.get("whichChoice")
                kids = [c for c in node]
                if which is not None and which.strip().lstrip("-").isdigit():
                    k = int(which)
                    if 0 <= k < len(kids):
                        walk(_Wrap([kids[k]]), M, path, depth + 1)
                    elif k < 0:
                        pass
                else:
                    walk(node, M, path, depth + 1)
            elif tag == "LOD":
                kids = [c for c in node]
                if kids:
                    walk(_Wrap([kids[0]]), M, path, depth + 1)
            else:
                walk(node, M, path, depth + 1)
        elif tag == "Shape":
            stats["shape_total"] += 1
            geo = _shape_geometry(node, stats, defs, pt_cache)
            if geo is None:
                return
            V, F, gtype, polys = geo["V"], geo["F"], geo["geom_type"], geo["polygons"]
            if len(F) == 0:
                stats["empty_triangles"] += 1
                return
            nv = len(V)
            ok = (F >= 0).all() and (F < nv).all()
            if not ok:
                bad = ((F < 0) | (F >= nv)).any(axis=1)
                stats["out_of_range_triangles"] += int(bad.sum())
                F = F[~bad]
                if len(F) == 0:
                    stats["empty_triangles"] += 1
                    return
            parts.append(Part(node_path=path.lstrip("/"),
                              def_name=node.get("DEF") or "",
                              matrix=S @ M @ Si,
                              V=(V * UNIT_SCALE_TO_MM).astype(np.float32),
                              F=F.astype(np.uint32),
                              color=_shape_color(node, defs),
                              geom_type=gtype,
                              polygons=polys,
                              normal_rows=int(geo.get("normal_rows") or 0)))
            stats["shape_with_geometry"] += 1
        else:
            walk(node, M, path, depth + 1)

    class _Wrap(list):                               # 让 walk() 接受「单个子节点」
        pass

    walk(root, np.eye(4), "")
    return parts


# --------------------------------------------------------------------------- #
# 导出
# --------------------------------------------------------------------------- #
def axis_summary(parts: List[Part]) -> Dict[str, Dict]:
    """按轴合并包围盒：{axis: {parts, vertices, triangles, bounds_min/max/size}}。"""
    out: Dict[str, Dict] = {}
    for p in parts:
        W = p.world()
        key = p.axis
        e = out.setdefault(key, dict(parts=0, vertices=0, triangles=0,
                                     bounds_min=[float("inf")] * 3,
                                     bounds_max=[float("-inf")] * 3))
        e["parts"] += 1
        e["vertices"] += p.vertex_count
        e["triangles"] += p.triangle_count
        if len(W):
            lo = W.min(axis=0)
            hi = W.max(axis=0)
            e["bounds_min"] = [min(e["bounds_min"][i], float(lo[i])) for i in range(3)]
            e["bounds_max"] = [max(e["bounds_max"][i], float(hi[i])) for i in range(3)]
    for key, e in out.items():
        e["bounds_min"] = [round(x, 4) for x in e["bounds_min"]]
        e["bounds_max"] = [round(x, 4) for x in e["bounds_max"]]
        e["size"] = [round(e["bounds_max"][i] - e["bounds_min"][i], 4) for i in range(3)]
    return out


def merge_parts(parts: List[Part]) -> Tuple[np.ndarray, np.ndarray, List[Dict]]:
    """把所有 part 的世界坐标几何拼成一份，返回 (V, F, part 偏移表)。"""
    table: List[Dict] = []
    Vs, Fs, base_v, base_f = [], [], 0, 0
    for i, p in enumerate(parts):
        W = p.world().astype(np.float32)
        F = p.F.astype(np.int64) + base_v
        Vs.append(W)
        Fs.append(F)
        table.append(dict(index=i,
                          node_path=p.node_path,
                          def_name=p.def_name,
                          axis=p.axis,
                          kind=p.axis,
                          root_axis=p.root_axis,
                          axis_path=p.axis_path,
                          head=p.head,
                          geom_type=p.geom_type,
                          color=[round(float(x), 4) for x in p.color],
                          matrix=[[round(float(x), 6) for x in row] for row in p.matrix],
                          vertex_offset=base_v,
                          vertex_count=int(len(W)),
                          index_offset=base_f,
                          index_count=int(F.size),
                          triangle_count=int(len(p.F)),
                          bounds_min=_bounds(W)[0],
                          bounds_max=_bounds(W)[1],
                          size=_bounds(W)[2]))
        base_v += len(W)
        base_f += F.size
    if not Vs:
        return np.zeros((0, 3), np.float32), np.zeros((0, 3), np.uint32), table
    return (np.vstack(Vs).astype(np.float32),
            np.vstack(Fs).astype(np.uint32),
            table)


def export_one(x3d_path: str, out_dir: str, name: Optional[str] = None,
               verbose: bool = True) -> Dict:
    """解析一个 x3d 并写出 ``<name>.bin`` + ``<name>.json``。"""
    os.makedirs(out_dir, exist_ok=True)
    stem = name or os.path.splitext(os.path.basename(x3d_path))[0].lower()
    stats: Dict = {}
    parts = parse(x3d_path, stats)
    V, F, table = merge_parts(parts)
    meta: Dict = dict(
        name=stem,
        source=os.path.basename(x3d_path),
        path=x3d_path,
        unit="m->mm",
        unit_scale=UNIT_SCALE_TO_MM,
        unit_basis="x3d 用米；V/matrix 已 ×1000 换成毫米（M_mm = S(1000)·T·R·S）",
        part_count=len(parts),
        vertex_count=int(len(V)),
        triangle_count=int(len(F)),
        axis_summary=axis_summary(parts),
        parse_stats=stats,
        parts=table,
        bin=None,
        bytes=0,
        ok=len(parts) > 0,
        note=None,
    )
    if len(parts) == 0:
        meta["note"] = ("该 x3d 不含几何（只有 Metadata/Transform）："
                        "shape_total=%d，无 IndexedFaceSet 坐标" % stats.get("shape_total", 0))
    else:
        bin_path = os.path.join(out_dir, stem + ".bin")
        meta["bytes"] = meshbin.write_bin(bin_path, V, F.reshape(-1))
        meta["bin"] = os.path.basename(bin_path)
        lo, hi, size = _bounds(V)
        meta["bounds_min"], meta["bounds_max"], meta["size"] = lo, hi, size
    with open(os.path.join(out_dir, stem + ".json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=1)
    if verbose:
        print("%-4s %-24s parts=%-4d v=%-7d t=%-7d %s"
              % ("OK" if meta["ok"] else "--", stem, len(parts), meta["vertex_count"],
                 meta["triangle_count"],
                 ("%.0f x %.0f x %.0f mm" % tuple(meta.get("size", [0, 0, 0]))) if meta["ok"] else meta["note"]))
    return meta


def find_x3d(meta_dir: Optional[str] = None) -> List[str]:
    """``meta_dir`` 下全部 ``*.x3d``；不传就用 ``paths.meta_dir()``（环境变量 FLUENT_META）。"""
    meta_dir = meta_dir or paths.meta_dir()
    return sorted(glob.glob(os.path.join(meta_dir, "**", "*.x3d"), recursive=True))


def export_all(meta_dir: str, out_dir: str) -> Dict:
    """导出 ``meta_dir`` 下全部 x3d，返回（并写出）``_manifest.json``。"""
    files = find_x3d(meta_dir)
    os.makedirs(out_dir, exist_ok=True)
    rows = []
    for path in files:
        rel = os.path.relpath(path, meta_dir)
        name = os.path.splitext(rel.replace(os.sep, "_"))[0].lower()
        stem = os.path.splitext(os.path.basename(path))[0].lower()
        # 目录内文件重名时带上目录前缀（当前数据没有重名，留个保险）
        taken = {r["name"] for r in rows}
        rows.append(export_one(path, out_dir, name if stem in taken else stem))
        rows[-1]["rel_path"] = rel
    ok = [r for r in rows if r["ok"]]
    manifest = dict(
        generated_by="core/x3d.py",
        source_dir=meta_dir,
        out_dir=out_dir,
        total=len(rows),
        ok_count=len(ok),
        empty_count=len(rows) - len(ok),
        total_bytes=sum(r["bytes"] for r in ok),
        total_vertices=sum(r["vertex_count"] for r in ok),
        total_triangles=sum(r["triangle_count"] for r in ok),
        modules={r["name"]: dict(
            source=r["source"], rel_path=r["rel_path"], bin=r["bin"],
            part_count=r["part_count"], vertex_count=r["vertex_count"],
            triangle_count=r["triangle_count"], bounds_min=r.get("bounds_min"),
            bounds_max=r.get("bounds_max"), size=r.get("size"),
            axis_summary={k: dict(parts=v["parts"], triangles=v["triangles"],
                                  bounds_min=v["bounds_min"], bounds_max=v["bounds_max"],
                                  size=v["size"])
                          for k, v in r["axis_summary"].items()},
            note=r["note"]) for r in rows},
    )
    with open(os.path.join(out_dir, "_manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=1)
    print("\n%d/%d 有几何，%d 个纯 Metadata，合计 %.2f MB / %d 面"
          % (len(ok), len(rows), len(rows) - len(ok), manifest["total_bytes"] / 1048576.0,
             manifest["total_triangles"]))
    return manifest


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print("""用法:
  python core/x3d.py all <out_dir> [--src <meta_dir>]
  python core/x3d.py one <x3d> <out_dir>
  python core/x3d.py list [<x3d>]

  all   导出 meta 目录（默认 %s；用环境变量 FLUENT_META 覆盖）下全部 x3d
        -> <out_dir>/<name>.bin + .json + _manifest.json
  list  打印某个 x3d 的 part 清单（node_path / axis / 面数 / 包围盒）
""" % paths.meta_dir(must_exist=False))
        return 0
    cmd = argv.pop(0)
    src = paths.meta_dir()
    if "--src" in argv:
        i = argv.index("--src")
        src = argv[i + 1]
        del argv[i:i + 2]
    if cmd == "all":
        export_all(src, argv[0] if argv else os.path.join("assets", "modules"))
        return 0
    if cmd == "one":
        if len(argv) < 2:
            print("需要 <x3d> <out_dir>")
            return 2
        m = export_one(argv[0], argv[1])
        return 0 if m["ok"] else 1
    if cmd == "list":
        files = [argv[0]] if argv else find_x3d(src)
        for f in files:
            stats: Dict = {}
            parts = parse(f, stats)
            print("=" * 100)
            print(os.path.relpath(f, src), " parts=%d  stats=%s"
                  % (len(parts), {k: v for k, v in stats.items() if v}))
            for i, p in enumerate(parts):
                lo, hi, size = p.bounds()
                print("  [%02d] %-42s %-8s v=%-6d t=%-6d size=%.1f x %.1f x %.1f  color=%s"
                      % (i, p.node_path or "<root>", p.axis, p.vertex_count,
                         p.triangle_count, size[0], size[1], size[2], p.color))
            for k, v in axis_summary(parts).items():
                print("  axis %-8s parts=%-3d tris=%-7d size=%.1f x %.1f x %.1f"
                      % (k, v["parts"], v["triangles"], v["size"][0], v["size"][1], v["size"][2]))
        return 0
    print("未知子命令：%s" % cmd)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
