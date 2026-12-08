# -*- coding: utf-8 -*-
"""Tecan ``.xmsh`` 网格解码（Worktable/Meshes）。

链路（实测结论，317 个文件全量验证，详见 probe/FINDINGS_mesh_library.md，
第三方对抗审查与返工记录见 probe/REVIEW_mesh.md、probe/FIX_mesh.md）
-------------------------------------------------------------------
1. ``.xmsh`` 是 UTF-8 XML，根 ``sd:VxData``：
   ``Payload/ObjectName`` 是资产的可读名字，
   ``Payload/PayloadData/WorktableMesh/Mesh`` 里是 base64。

2. base64 → 外层 ``.NET BinaryFormatter``(MS-NRBF) 流：
   ``00 01 00 00 00 | FF FF FF FF | 01 00 00 00 | 00 00 00 00``
   接着是 ``BinaryLibrary`` 记录（Tecan.VisionX.Worktable.Core.WorktableBase …），
   **然后 raw-deflate 字节直接贴在头部后面，没有长度前缀**，所以只能靠
   “解出来是不是合法的内层 NRBF 流”自证起点（``find_payload``）。
   注意：这套 deflate 流**没有 BFINAL 结束块**（``decompressobj.eof`` 恒为 False、
   ``unused_data`` 为空），所以别拿 ``eof`` 当校验，要靠“整条 NRBF 流解析到
   ``MessageEnd`` 且正好耗尽”自证。

3. raw deflate → 内层 ``BinaryFormatter`` 流：``MeshArchiveGraph{ mesh: Mesh3D }``。
   ``Mesh3D`` 的成员顺序是固定的（12 个）：

   ``children addendums color material vertices textureCoords normals
   triangles smoothness triangleStrips triangleFans triangleIsles``

   几何是 ``ArraySinglePrimitive`` 记录：

   ``[0x0F][objectId i32][count i32][primitiveType u8][count * 元素字节]``

   实测只用两种 primitiveType：``0x0B(11)`` = float32(Single)、``0x08(8)`` = int32。
   **这两个是 MS-NRBF 的规范原值**（``PrimitiveTypeEnumeration``：Single=11=0x0B、
   Int32=8=0x08），不是“规范 +1”的私有枚举 —— 旧文档写成「规范里 Single=10 /
   Int32=7，Tecan 整体 +1」是读错了表（0x07 是 Int16）。

4. **顶点表按 NRBF 成员名取，不按数组长度/模长猜**（P0-1 返工点）。
   早期实现用「段内最大的位置型 float32 数组」（位置/法线靠“模长是否≈1”区分），
   在存在 ``textureCoords``（UV，取值 0~1）的表上必然选错：
   ``34d75692``（``30187789part_``）的 vertices 只有 575 行、textureCoords 却有
   2292 行，于是产物变成 1000×1000×1000 mm 的 UV 点云；``f8660fb6`` 同理。
   而且选错后 ``max(index) < nv`` 恒成立，**任何只查计数/索引的自检都发现不了**。

   现在的做法（``NrbfStream`` + ``parts_from_nrbf``）：
   * 真正解析 MS-NRBF 记录流（``ClassWithMembersAndTypes`` / ``ClassWithId`` /
     ``MemberReference`` / ``ArraySinglePrimitive`` / ``BinaryLibrary`` …），
     并记录每条 ``ArraySinglePrimitive`` 的 objectId；
   * 对每个 ``Mesh3D`` 类记录，按 **ClassInfo 里的成员声明顺序** 逐成员取成员值：
     成员值是 ``MemberReference`` 时按 idRef 解引用到真正的数组记录；
   * 于是 3 条 float32 数组按声明顺序落到 ``vertices`` / ``textureCoords`` /
     ``normals``，int32 落到 ``triangles`` —— 完全确定，不猜。

   **降级判据（两条，缺一不可）**：若某个 ``Mesh3D`` 拿不到 ``vertices`` 成员
   （成员缺失或不是 float32 数组），退化为按三角形索引反推候选池：
     ① 顶点数 = ``max(int32 索引) + 1`` 必须 ≤ 候选数组长度/3（不然该池根本容不下索引）；
     ② 满足 ① 的候选里，``triangles`` 的索引覆盖率（`0 <= idx < nv` 的面占比）最高者优先；
        覆盖率并列时取 **顶点数最小** 的候选（UV 表的行数总是 ≥ 顶点数，取小者能避开 UV 表）。
   这两条判据同时写进 ``_pick_by_index`` 的注释里。

5. 一个 ``.xmsh`` 通常由多个 ``Mesh3D`` 组成（父 mesh + children 集合）。
   **真实 Mesh3D 节点 6,552 个**（旧文档的“6502 个 part”是“数组三元组数量”，
   差 50 来自 3 个文件里 50 个 Mesh3D 通过 ``MemberReference`` 复用了别处已定义的数组），
   最多一个文件 560 个（TeachTool90）。

6. 三角形数组里约 28% 是退化填充面（``(a,a,b)`` / ``(0,0,0)``），导出时剔除。
   另有部分文件的 ``vertices`` 成员被**上游截断**（索引范围超过顶点表长度），
   这类越界面无法恢复 —— 现在**不再静默当“清洗”**：
   ``ok`` 仍为 true，但同时写出 ``geometry_incomplete`` / ``faces_dropped_by_truncation``
   / ``coverage = kept/real``，并在 ``_manifest.json`` 里汇总（P1-1 返工点）。

7. 顶点池合并做了三级压缩（P1-4 返工点）：
   ① 整池内容去重（同一份顶点池被序列化 N 次，最多 ×237）；
   ② 池内**先剔未被任何三角形引用的顶点**；
   ③ **全局**按坐标**内容去重**（重复常常跨池）。会被坐标合并压成退化面的那些行
   保留私有槽位，面数与面积一律不变 —— 宁可多几个顶点，也不许少一个面。

单位
----
网格自带单位混用：耗材/机架多是米（96 孔板 0.127 m、1080 机架 1.98 m），
台面段/导轨多是毫米（583.5 mm）。317 个文件实测的原始最大边长分布是双峰的：
``0.03 ~ 2.16``（米）和 ``4.33 ~ 1422``（毫米）之间是**空档**，
因此阈值取 3.0（``UNIT_METER_THRESHOLD``，落在空档 2.16~4.33 内），比仓库早期用的
5.0 更安全（5.0 会把 raw 4.331 的 TeachTool90 误判成米 → 4331 mm）。
证据：1080 机架 raw 包围盒 1.98 × 0.607 × 0.137，×1000 = 1980 × 607 × 137 mm，
与 VisionX ``Dimension`` 的 1979 × 606.5 × 137 一致。

轴序提示（只提示、不改几何）
--------------------------
``axis_permutation_hint`` 把网格 bbox 与组件 ``.xcmp`` 声明的 ``Dimension`` 比对：
同轴命中 → ``"xyz"``；仅排序后命中 → 给出 ``"yxz"`` 之类的轴置换 + 绕哪根轴转多少度
（例：``c8c85f2f plexiglasscheibe1`` 网格 423×4×363、Dimension 4×423.4×363.3）。
"""

from __future__ import annotations

import base64
import glob
import hashlib
import json
import os
import struct
import sys
import zlib
from typing import Dict, List, Optional, Tuple

import numpy as np
import xml.etree.ElementTree as ET

try:                                        # 作为包导入（正常用法）
    from . import meshbin, paths
except ImportError:                         # 直接 python core/xmsh.py 运行
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import meshbin                           # type: ignore
    import paths                             # type: ignore

VX_NS = "{http://www.tecan.com/TSCC/VisionX/VX/DataStore/VxData}"

#: 网格库与耗材定义库的路径（环境变量 FLUENT_MESH_DB / FLUENT_COMPONENTS）。
#: 模块级常量只是**快照**；需要"缺失时给中文提示"的调用方请直接调
#: ``paths.meshes_db()`` / ``paths.components_db()``（见 :mod:`core.paths`）。
MESH_DIR = paths.meshes_db(must_exist=False)
CMP_DIR = paths.components_db(must_exist=False)

# 内层 NRBF 流的固定前缀，用来确认 deflate 起点找对了
NRBF_HEADER = bytes.fromhex("0001000000ffffffff01000000")

# --------------------------------------------------------------------------- #
# MS-NRBF 记录类型 / primitiveType（规范原值，见 MS-NRBF 2.1.2.1 / 2.1.2.2）
# --------------------------------------------------------------------------- #
RT_SERIALIZED_STREAM_HEADER = 0x00
RT_CLASS_WITH_ID = 0x01
RT_SYSTEM_CLASS_WITH_MEMBERS = 0x02
RT_CLASS_WITH_MEMBERS = 0x03
RT_SYSTEM_CLASS_WITH_MEMBERS_AND_TYPES = 0x04
RT_CLASS_WITH_MEMBERS_AND_TYPES = 0x05
RT_BINARY_OBJECT_STRING = 0x06
RT_BINARY_ARRAY = 0x07
RT_MEMBER_PRIMITIVE_TYPED = 0x08
RT_MEMBER_REFERENCE = 0x09
RT_OBJECT_NULL = 0x0A
RT_MESSAGE_END = 0x0B
RT_BINARY_LIBRARY = 0x0C
RT_OBJECT_NULL_MULTIPLE_256 = 0x0D
RT_OBJECT_NULL_MULTIPLE = 0x0E
RT_ARRAY_SINGLE_PRIMITIVE = 0x0F
RT_ARRAY_SINGLE_OBJECT = 0x10
RT_ARRAY_SINGLE_STRING = 0x11

# PrimitiveTypeEnumeration（规范原值）：Single=11=0x0B、Int32=8=0x08
PT_BOOLEAN = 1
PT_BYTE = 2
PT_CHAR = 3
PT_DECIMAL = 5
PT_DOUBLE = 6
PT_INT16 = 7
PT_INT32 = 8
PT_INT64 = 9
PT_SBYTE = 10
PT_SINGLE = 11
PT_TIMESPAN = 12
PT_DATETIME = 13
PT_UINT16 = 14
PT_UINT32 = 15
PT_UINT64 = 16
PT_NULL = 17
PT_STRING = 18

#: primitiveType → 定长字节数；-1 = 变长（Char/String，本数据集不出现）
PRIM_SIZE = {PT_BOOLEAN: 1, PT_BYTE: 1, PT_CHAR: -1, PT_DECIMAL: 16, PT_DOUBLE: 8,
             PT_INT16: 2, PT_INT32: 4, PT_INT64: 8, PT_SBYTE: 1, PT_SINGLE: 4,
             PT_TIMESPAN: 8, PT_DATETIME: 8, PT_UINT16: 2, PT_UINT32: 4,
             PT_UINT64: 8, PT_NULL: 0, PT_STRING: -1}
PRIM_NAME = {PT_BOOLEAN: "Boolean", PT_BYTE: "Byte", PT_CHAR: "Char",
             PT_DECIMAL: "Decimal", PT_DOUBLE: "Double", PT_INT16: "Int16",
             PT_INT32: "Int32", PT_INT64: "Int64", PT_SBYTE: "SByte",
             PT_SINGLE: "Single", PT_TIMESPAN: "TimeSpan", PT_DATETIME: "DateTime",
             PT_UINT16: "UInt16", PT_UINT32: "UInt32", PT_UINT64: "UInt64",
             PT_NULL: "Null", PT_STRING: "String"}

#: BinaryTypeEnumeration
BT_PRIMITIVE = 0
BT_STRING = 1
BT_OBJECT = 2
BT_SYSTEM_CLASS = 3
BT_CLASS = 4
BT_OBJECT_ARRAY = 5
BT_STRING_ARRAY = 6
BT_PRIMITIVE_ARRAY = 7
BT_NAME = {BT_PRIMITIVE: "Primitive", BT_STRING: "String", BT_OBJECT: "Object",
           BT_SYSTEM_CLASS: "SystemClass", BT_CLASS: "Class",
           BT_OBJECT_ARRAY: "ObjectArray", BT_STRING_ARRAY: "StringArray",
           BT_PRIMITIVE_ARRAY: "PrimitiveArray"}

#: ``Mesh3D`` 的 12 个成员（声明顺序固定）。顶点/UV/法线/三角形都在这里。
MESH3D_MEMBERS = ("children", "addendums", "color", "material", "vertices",
                  "textureCoords", "normals", "triangles", "smoothness",
                  "triangleStrips", "triangleFans", "triangleIsles")
#: 可能的三角形成员（实测只有 triangles）
TRIANGLE_MEMBERS = ("triangles", "triangleStrips", "triangleFans", "triangleIsles")

ARRAY_SCAN_LIMIT = 40_000_000          # 单数组元素上限，防跑飞
PAYLOAD_SCAN_LIMIT = 8192              # deflate 起点搜索上限（实测 ≤ 1500）
NRBF_MAX_MEMBERS = 4096                # 单个类的成员数上限（防跑飞）

UNIT_METER_THRESHOLD = 3.0             # 最大原始边长 < 3 判为米（阈值落在实测空档 2.16~4.33）
UNIT_SCALE_TO_MM = 1000.0

#: 覆盖率低于它就标 geometry_incomplete（P1-1：上游 vertices 截断造成的丢面）
COVERAGE_COMPLETE = 0.98

#: 轴序提示的尺寸容差（网格 bbox vs .xcmp Dimension，单轴相对偏差）
AXIS_TOL = 0.05
#: 轴序判定的整体容差：最优置换的最大单轴偏差 ≤ 它才算“对得上”
MAX_AXIS_TOL_DEV = 0.10

DEFAULT_COLOR = [0.74, 0.76, 0.80]


# --------------------------------------------------------------------------- #
# XML 层
# --------------------------------------------------------------------------- #
def read_xmsh(path: str) -> Dict:
    """读 ``.xmsh`` 的 XML 外壳，返回 ObjectName / 属性 / base64 解出的 blob。"""
    raw = open(path, "rb").read()
    root = ET.fromstring(raw.decode("utf-8-sig"))
    wm = root.find(".//WorktableMesh")
    mesh_el = wm.find("Mesh") if wm is not None else None
    b64 = (mesh_el.text or "").strip() if mesh_el is not None else ""
    name = (root.findtext(f".//{VX_NS}ObjectName")
            or root.findtext(".//ObjectName") or "")
    return dict(
        path=path,
        guid=os.path.splitext(os.path.basename(path))[0],
        object_name=name.strip(),
        data_store_version=str(root.get("dataStoreVersion") or ""),
        worktable_attrs=dict(wm.attrib) if wm is not None else {},
        blob=base64.b64decode(b64) if b64 else b"",
    )


# --------------------------------------------------------------------------- #
# MS-NRBF 记录流解析
# --------------------------------------------------------------------------- #
class NrbfError(Exception):
    """NRBF 结构不合法（用于把“假 deflate 起点”筛掉）。"""


def _lpstr(buf: bytes, i: int) -> Tuple[str, int]:
    """7-bit 长度前缀字符串（``LengthPrefixedString``）。"""
    n = 0
    shift = 0
    while True:
        if i >= len(buf):
            raise NrbfError("字符串长度越过流尾 @%d" % i)
        b = buf[i]
        i += 1
        n |= (b & 0x7F) << shift
        if not (b & 0x80):
            break
        shift += 7
        if shift > 28:
            raise NrbfError("字符串长度 7bit 溢出 @%d" % i)
    if n > len(buf) - i:
        raise NrbfError("字符串长度 %d 越过流尾 @%d" % (n, i))
    return buf[i:i + n].decode("utf-8", "replace"), i + n


class NrbfRecord(object):
    """一条 NRBF 记录。

    ``array`` 仅对 ``ArraySinglePrimitive`` 有效：``(data_offset, count, pt)``。
    ``values`` 仅对类记录有效：``values[k]`` = 第 k 个成员的成员值区间内新产生的记录。
    """

    __slots__ = ("rt", "offset", "end", "oid", "name", "members", "btypes",
                 "addinfos", "values", "ref", "array", "library_id")

    def __init__(self, rt: int, offset: int):
        self.rt = rt
        self.offset = offset
        self.end = offset
        self.oid = None
        self.name = None
        self.members = None            # 成员名（声明顺序）
        self.btypes = None             # 成员 BinaryTypeEnum
        self.addinfos = None
        self.values = None             # 每个成员的成员值记录
        self.ref = None                # MemberReference 的 idRef
        self.array = None              # (data_offset, count, primitiveType)
        self.library_id = None

    def short_name(self) -> str:
        return (self.name or "").split(",")[0].split(".")[-1]

    def __repr__(self) -> str:                                  # pragma: no cover
        return "NrbfRecord(rt=0x%02X,off=%d,oid=%s,name=%r)" % (
            self.rt, self.offset, self.oid, self.short_name())


class NrbfStream(object):
    """最小但严格的 MS-NRBF 记录流解析器。

    解析到 ``MessageEnd`` 为止；``ended`` 表示确实读到结束记录，
    ``consumed_all`` 表示恰好耗尽整条流 —— 两者同时为真才算“真流”
    （``find_payload`` 用它做 deflate 起点的语义自证）。
    """

    def __init__(self, buf: bytes):
        self.buf = buf
        self.i = 0
        self.records: List[NrbfRecord] = []
        self.objects: Dict[int, NrbfRecord] = {}
        self.class_meta: Dict[int, Tuple[str, List[str], List[int], List[object]]] = {}
        self.libraries: Dict[int, str] = {}
        self.ended = False
        self.error: Optional[str] = None

    # ---- 基础读 ----------------------------------------------------------- #
    def _u8(self) -> int:
        if self.i >= len(self.buf):
            raise NrbfError("读 u8 越过流尾 @%d" % self.i)
        v = self.buf[self.i]
        self.i += 1
        return v

    def _i32(self) -> int:
        if self.i + 4 > len(self.buf):
            raise NrbfError("读 i32 越过流尾 @%d" % self.i)
        v = struct.unpack_from("<i", self.buf, self.i)[0]
        self.i += 4
        return v

    def _skip(self, n: int) -> None:
        if n < 0 or self.i + n > len(self.buf):
            raise NrbfError("跳过 %d 字节越过流尾 @%d" % (n, self.i))
        self.i += n

    def _string(self) -> str:
        s, self.i = _lpstr(self.buf, self.i)
        return s

    def _skip_primitive(self, pt: int) -> None:
        if pt not in PRIM_SIZE:
            raise NrbfError("未知 primitiveType=%d @%d" % (pt, self.i))
        if pt == PT_CHAR:                       # 变长 UTF-8；本数据集不出现
            self._skip(1)
        elif pt == PT_STRING:
            self._string()
        else:
            self._skip(PRIM_SIZE[pt])

    # ---- 成员值 ----------------------------------------------------------- #
    def _member_value(self, btype: int, addinfo) -> None:
        if btype == BT_PRIMITIVE:               # 裸值，没有记录头
            self._skip_primitive(addinfo)
        else:                                   # 其余都是一个子记录
            self._record()

    # ---- 主循环 ----------------------------------------------------------- #
    def parse(self) -> "NrbfStream":
        if len(self.buf) < len(NRBF_HEADER):
            raise NrbfError("流太短")
        rt = self._u8()
        if rt != RT_SERIALIZED_STREAM_HEADER:
            raise NrbfError("首记录不是 SerializedStreamHeader (0x%02X)" % rt)
        rec = NrbfRecord(rt, 0)
        self._i32()
        self._i32()
        self._i32()
        self._i32()
        rec.end = self.i
        self.records.append(rec)
        while self.i < len(self.buf):
            start = self.i
            rec = self._record()
            if rec is not None and rec.rt == RT_MESSAGE_END:
                self.ended = True
                break
            if self.i == start:
                raise NrbfError("记录未前进 @%d" % start)
        return self

    @property
    def consumed_all(self) -> bool:
        return self.ended and self.i == len(self.buf)

    # ---- 单条记录 --------------------------------------------------------- #
    def _class_members(self, n: int) -> Tuple[List[str], List[int], List[object], Optional[int]]:
        """读 MemberTypeInfo。注意实际字节顺序是 ClassInfo → MemberTypeInfo → LibraryId。"""
        names = [self._string() for _ in range(n)]
        btypes = [self._u8() for _ in range(n)]
        for bt in btypes:
            if bt not in BT_NAME:
                raise NrbfError("BinaryTypeEnum=%d 非法 @%d" % (bt, self.i))
        addinfos: List[object] = []
        for bt in btypes:
            if bt == BT_PRIMITIVE or bt == BT_PRIMITIVE_ARRAY:
                addinfos.append(self._u8())          # primitiveType
            elif bt == BT_SYSTEM_CLASS:
                addinfos.append(self._string())      # ClassTypeName（无 libraryId）
            elif bt == BT_CLASS:
                name = self._string()                # ClassTypeInfo = TypeName + LibraryId
                addinfos.append((name, self._i32()))
            else:
                addinfos.append(None)
        return names, btypes, addinfos, None

    def _read_class_info(self) -> Tuple[int, str, int]:
        oid = self._i32()
        name = self._string()
        n = self._i32()
        if n < 0 or n > NRBF_MAX_MEMBERS:
            raise NrbfError("成员数 %d 不合理 @%d" % (n, self.i))
        return oid, name, n

    def _record(self) -> Optional[NrbfRecord]:
        start = self.i
        rt = self._u8()
        rec = NrbfRecord(rt, start)

        if rt in (RT_CLASS_WITH_MEMBERS_AND_TYPES, RT_SYSTEM_CLASS_WITH_MEMBERS_AND_TYPES):
            oid, name, n = self._read_class_info()
            names, btypes, addinfos, _ = self._class_members(n)
            if rt == RT_CLASS_WITH_MEMBERS_AND_TYPES:
                rec.library_id = self._i32()        # LibraryId 在 MemberTypeInfo 之后
            rec.oid, rec.name = oid, name
            rec.members, rec.btypes, rec.addinfos = names, btypes, addinfos
            self.class_meta[oid] = (name, names, btypes, addinfos)
            rec.values = []
            for k in range(n):
                s0 = len(self.records)
                self._member_value(btypes[k], addinfos[k])
                rec.values.append(self.records[s0:])

        elif rt == RT_CLASS_WITH_ID:
            oid = self._i32()
            mid = self._i32()
            rec.oid = oid
            if mid not in self.class_meta:
                raise NrbfError("ClassWithId 引用未知 metadataId=%d @%d" % (mid, self.i))
            name, names, btypes, addinfos = self.class_meta[mid]
            rec.name = name
            rec.members, rec.btypes, rec.addinfos = names, btypes, addinfos
            rec.values = []
            for k in range(len(names)):
                s0 = len(self.records)
                self._member_value(btypes[k], addinfos[k])
                rec.values.append(self.records[s0:])

        elif rt in (RT_CLASS_WITH_MEMBERS, RT_SYSTEM_CLASS_WITH_MEMBERS):
            oid, name, n = self._read_class_info()
            names = [self._string() for _ in range(n)]
            if rt == RT_CLASS_WITH_MEMBERS:
                rec.library_id = self._i32()
            btypes = [BT_OBJECT] * n                # 无类型表 → 全部按 Object
            addinfos: List[object] = [None] * n
            rec.oid, rec.name = oid, name
            rec.members, rec.btypes, rec.addinfos = names, btypes, addinfos
            self.class_meta[oid] = (name, names, btypes, addinfos)
            rec.values = []
            for k in range(n):
                s0 = len(self.records)
                self._member_value(btypes[k], addinfos[k])
                rec.values.append(self.records[s0:])

        elif rt == RT_BINARY_LIBRARY:
            libid = self._i32()
            self.libraries[libid] = self._string()

        elif rt == RT_BINARY_OBJECT_STRING:
            rec.oid = self._i32()
            rec.name = self._string()

        elif rt == RT_MEMBER_REFERENCE:
            rec.ref = self._i32()

        elif rt == RT_OBJECT_NULL:
            pass

        elif rt == RT_OBJECT_NULL_MULTIPLE_256:
            self._u8()

        elif rt == RT_OBJECT_NULL_MULTIPLE:
            self._i32()

        elif rt == RT_MEMBER_PRIMITIVE_TYPED:
            self._skip_primitive(self._u8())

        elif rt == RT_ARRAY_SINGLE_PRIMITIVE:
            oid = self._i32()
            count = self._i32()
            pt = self._u8()
            if pt not in PRIM_SIZE:
                raise NrbfError("数组 primitiveType=%d 非法 @%d" % (pt, self.i))
            size = PRIM_SIZE[pt]
            if size < 0:
                raise NrbfError("数组元素类型 %s 变长，本实现不支持" % PRIM_NAME.get(pt, pt))
            if count < 0 or count > ARRAY_SCAN_LIMIT:
                raise NrbfError("数组 count=%d 不合理 @%d" % (count, self.i))
            data_off = self.i
            self._skip(count * size)
            rec.oid = oid
            rec.array = (data_off, count, pt)

        elif rt in (RT_ARRAY_SINGLE_OBJECT, RT_ARRAY_SINGLE_STRING):
            oid = self._i32()
            count = self._i32()
            if count < 0 or count > ARRAY_SCAN_LIMIT:
                raise NrbfError("数组 count=%d 不合理 @%d" % (count, self.i))
            rec.oid = oid
            for _ in range(count):
                nrt = self.buf[self.i] if self.i < len(self.buf) else None
                if nrt == RT_OBJECT_NULL_MULTIPLE_256:
                    self.i += 2
                elif nrt == RT_OBJECT_NULL_MULTIPLE:
                    self.i += 5
                else:
                    self._record()

        elif rt == RT_BINARY_ARRAY:
            raise NrbfError("BinaryArray 记录本实现不支持")

        elif rt == RT_MESSAGE_END:
            pass

        else:
            raise NrbfError("未知记录类型 0x%02X @%d" % (rt, start))

        rec.end = self.i
        self.records.append(rec)
        if rec.oid is not None and rt != RT_MEMBER_REFERENCE:
            self.objects[rec.oid] = rec
        return rec

    # ---- 成员值 → 数组 --------------------------------------------------- #
    def deref(self, rec: Optional[NrbfRecord], depth: int = 0) -> Optional[NrbfRecord]:
        """把 ``MemberReference`` 链解到真正的对象记录（数组 / 类）。"""
        while rec is not None and rec.rt == RT_MEMBER_REFERENCE and depth < 8:
            rec = self.objects.get(rec.ref)
            depth += 1
        return rec

    def member_array(self, rec: NrbfRecord, member: str,
                     want_pt: Optional[int] = None) -> Optional[NrbfRecord]:
        """按成员名取该成员的数组记录（成员值可能是 MemberReference，也可能内联）。"""
        if not rec.members or member not in rec.members:
            return None
        k = rec.members.index(member)
        for val in rec.values[k]:
            real = self.deref(val)
            if real is None or real.array is None:
                continue
            if want_pt is not None and real.array[2] != want_pt:
                continue
            return real
        return None


def load_nrbf(payload: bytes) -> NrbfStream:
    """解析整条内层 NRBF 流；失败抛 ``NrbfError``。"""
    return NrbfStream(payload).parse()


# --------------------------------------------------------------------------- #
# deflate 定位
# --------------------------------------------------------------------------- #
def find_payload(blob: bytes, scan_limit: int = PAYLOAD_SCAN_LIMIT,
                 validate: bool = True) -> Tuple[Optional[int], Optional[bytes], Dict]:
    """在外层 BinaryFormatter 流里找 raw-deflate 起点并解压。

    返回 ``(offset, payload, diag)``；找不到返回 ``(None, None, diag)``。

    筛选分两步：
      1. 便宜的筛：解压成功 + 以 12 字节 MS-NRBF 头开头 + 前 512B 含 ``Tecan.VisionX``
         （只靠这一步就能排除“随便某处解出 116 个 0xC8”的假成功）；
      2. ``validate=True`` 时做语义自证：整条流必须解析到 ``MessageEnd`` 且**正好耗尽**。
         实测这套 deflate **没有 BFINAL 结束块**，``decompressobj.eof`` 恒为 False，
         所以不能拿 eof 当判据。
    """
    diag: Dict = dict(header_ok=0, validated=0, eof_false=0, chosen=None, rejected=[])
    if not blob:
        return None, None, diag
    limit = min(len(blob) - 12, scan_limit)
    first_ok: Optional[Tuple[int, bytes]] = None
    for off in range(0, max(limit, 0)):
        d = zlib.decompressobj(-15)
        try:
            out = d.decompress(blob[off:]) + d.flush()
        except zlib.error:
            continue
        if len(out) <= 64 or not out.startswith(NRBF_HEADER):
            continue
        if b"Tecan.VisionX" not in out[:512]:
            continue
        diag["header_ok"] += 1
        if not d.eof:
            diag["eof_false"] += 1
        if first_ok is None:
            first_ok = (off, out)
        if not validate:
            diag["chosen"] = dict(offset=off, payload_bytes=len(out), validated=False)
            return off, out, diag
        diag["validated"] += 1
        try:
            st = load_nrbf(out)
        except NrbfError as exc:
            diag["rejected"].append("off=%d: %s" % (off, exc))
            continue
        if not st.consumed_all:
            diag["rejected"].append("off=%d: NRBF 未恰好耗尽" % off)
            continue
        diag["chosen"] = dict(offset=off, payload_bytes=len(out), validated=True)
        return off, out, diag
    if first_ok is not None:                     # 自证全挂时退回“便宜筛”的第一个候选
        diag["chosen"] = dict(offset=first_ok[0], payload_bytes=len(first_ok[1]),
                             validated=False)
        return first_ok[0], first_ok[1], diag
    return None, None, diag


# --------------------------------------------------------------------------- #
# 几何数组扫描（仅用作降级路径与交叉诊断）
# --------------------------------------------------------------------------- #
def scan_arrays(payload: bytes) -> List[Dict]:
    """扫出所有几何数组记录（float32 / int32）。

    几何数组在流里是背靠背排列的：一条记录结束的位置通常就是下一条的 ``0x0F``。
    因此优先按“链式”走（快且不会误判），链断了再逐字节重新找起点，
    并且只接受 primitiveType ∈ {0x0B, 0x08} 的记录 —— 这一步把
    类名/成员名里偶然出现的 0x0F 全部过滤掉。

    注意：这是**降级路径**用的启发式（NRBF 成员对位失败时才会走到）。
    """
    out: List[Dict] = []
    n = len(payload)
    i = 0
    while i < n - 10:
        if payload[i] != RT_ARRAY_SINGLE_PRIMITIVE:
            i += 1
            continue
        oid = struct.unpack_from("<i", payload, i + 1)[0]
        count = struct.unpack_from("<i", payload, i + 5)[0]
        pt = payload[i + 9]
        size = {PT_SINGLE: 4, PT_INT32: 4}.get(pt)
        if (size is None or count <= 0 or count > ARRAY_SCAN_LIMIT
                or i + 10 + count * size > n):
            i += 1
            continue
        out.append(dict(offset=i, oid=oid, count=count, pt=pt,
                        kind="f32" if pt == PT_SINGLE else "i32",
                        data_offset=i + 10, end=i + 10 + count * size))
        i += 10 + count * size          # 链式前进
    return out


def _floats(payload: bytes, rec: Dict) -> np.ndarray:
    return np.frombuffer(payload, dtype="<f4", count=rec["count"],
                         offset=rec["data_offset"])


def _ints(payload: bytes, rec: Dict) -> np.ndarray:
    return np.frombuffer(payload, dtype="<i4", count=rec["count"],
                         offset=rec["data_offset"])


def segment_arrays(arrays: List[Dict]) -> List[List[Dict]]:
    """按 int32（三角形）数组切段：每段 = 一个 Mesh3D 的几何字段（降级路径）。"""
    segs: List[List[Dict]] = []
    cur: List[Dict] = []
    for a in arrays:
        cur.append(a)
        if a["kind"] == "i32":
            segs.append(cur)
            cur = []
    if cur:
        segs.append(cur)
    return segs


# --------------------------------------------------------------------------- #
# part 组装：主路径（NRBF 成员名对齐）
# --------------------------------------------------------------------------- #
def _face_stats(T: np.ndarray, nv: int) -> Dict:
    """三角形统计：退化面 / 越界面 / 负索引 / 覆盖率。

    两个越界口径都记：
      * ``out_of_range``：**非退化**且越界的面 —— 这才是“真实几何丢失”的口径；
      * ``out_of_range_any``：**任何**越界的面（含退化填充面）—— 审查报告
        （probe/REVIEW_mesh.md P2-4）用的就是这个口径（全量 200,862 面 / 38 文件）。
    两者的差 = ``out_of_range_only_degenerate``：越界索引只出现在 ``(64,64,64)``
    这类填充面里，对几何没有影响（``600mlTrough`` 的“19 面越界”就是这一类）。
    """
    if len(T) == 0:
        return dict(raw_triangles=0, degenerate=0, out_of_range=0, negative_index=0,
                    kept=0, real=0, coverage=1.0, max_index=-1, required_vertices=0,
                    out_of_range_any=0, out_of_range_only_degenerate=0)
    bad = (T[:, 0] == T[:, 1]) | (T[:, 1] == T[:, 2]) | (T[:, 0] == T[:, 2])
    neg = (T < 0).any(axis=1)
    oor_any = (T >= nv).any(axis=1)
    oor = (~neg) & oor_any
    keep = ~(bad | neg | oor)
    real = int((~bad).sum())                     # 真实面 = 原始面 − 退化填充面
    kept = int(keep.sum())
    return dict(raw_triangles=int(len(T)),
                degenerate=int(bad.sum()),
                out_of_range=int((oor & ~bad).sum()),
                negative_index=int((neg & ~bad).sum()),
                kept=kept,
                real=real,
                coverage=(kept / real) if real else 1.0,
                max_index=int(T[~neg].max()) if (~neg).any() else -1,
                required_vertices=int(T[~neg].max()) + 1 if (~neg).any() else 0,
                out_of_range_any=int(oor_any.sum()),
                out_of_range_only_degenerate=int((oor_any & bad).sum()))


def _array_rows(stream: NrbfStream, rec: Optional[NrbfRecord]) -> Optional[np.ndarray]:
    if rec is None or rec.array is None:
        return None
    data_off, count, pt = rec.array
    if pt == PT_SINGLE:
        return np.frombuffer(stream.buf, dtype="<f4", count=count, offset=data_off)
    if pt == PT_INT32:
        return np.frombuffer(stream.buf, dtype="<i4", count=count, offset=data_off)
    return None


def _rows3(arr: Optional[np.ndarray]) -> int:
    """float 数组 → 行数（按 3 个分量一组）；不可用返回 0。"""
    if arr is None or len(arr) % 3:
        return 0
    return int(len(arr) // 3)


def _pick_by_index(stream: NrbfStream, mesh: NrbfRecord, tri: NrbfRecord) -> Tuple[Optional[NrbfRecord], str]:
    """降级判据：``vertices`` 成员缺失时，按三角形索引反推顶点数组。

    两条判据（缺一不可，顺序即优先级）：
      ① **边界判据**：``max(int32 索引) + 1 <= 候选数组长度 / 3`` ——
         候选池必须至少容得下索引引用到的最大顶点，否则它不可能是顶点表；
      ② **覆盖率判据**：满足 ① 的候选里，``triangles`` 的索引覆盖率
         （``0 <= idx < nv`` 的面占比）最高者优先；覆盖率并列时取**顶点数最小**者
         （UV 表的行数总是 ≥ 真实顶点数，取小者能避开 textureCoords）。
    """
    T = _array_rows(stream, tri)
    if T is None or len(T) == 0:
        return None, "三角形数组不可读"
    T = T.reshape(-1, 3).astype(np.int64)
    total = len(T)
    neg = (T < 0).any(axis=1)
    max_index = int(T[~neg].max()) + 1 if (~neg).any() else 0
    cands: List[Tuple[float, int, NrbfRecord, str]] = []
    for name in mesh.members or ():
        if name not in ("vertices", "textureCoords", "normals") and \
                name not in TRIANGLE_MEMBERS:
            continue
        rec = stream.member_array(mesh, name, PT_SINGLE)
        arr = _array_rows(stream, rec)
        if arr is None or len(arr) % 3 != 0 or len(arr) < 9:
            continue
        nv = len(arr) // 3
        if max_index > nv:                       # ① 边界判据不过
            continue
        cover = float(((T >= 0) & (T < nv)).all(axis=1).sum()) / float(total) \
            if total else 0.0                # ② 覆盖率
        cands.append((cover, nv, rec, name))
    if not cands:
        return None, "没有通过边界判据的 float32 候选池"
    # 覆盖率最高 → 顶点数最小
    cands.sort(key=lambda c: (-c[0], c[1]))
    cover, nv, rec, name = cands[0]
    return rec, "fallback:%s(%d 行, 覆盖率 %.4f, max_index=%d)" % (name, nv, cover, max_index)


def parts_from_nrbf(stream: NrbfStream) -> Tuple[List[Dict], List[Dict], Dict]:
    """把 NRBF 流里的每个 ``Mesh3D`` 还原成一个 part（按成员名对位）。

    返回 ``(parts, dropped, diag)``。
    """
    parts: List[Dict] = []
    dropped: List[Dict] = []
    diag: Dict = dict(mesh3d_nodes=0, aligned=0, fallback=0, missing_vertices=0,
                      array_counts={}, class_names=[])

    class_names = sorted({r.short_name() for r in stream.records if r.name})
    diag["class_names"] = class_names
    ac: Dict[str, int] = {}
    for r in stream.records:
        if r.array is not None:
            nm = PRIM_NAME.get(r.array[2], str(r.array[2]))
            ac[nm] = ac.get(nm, 0) + 1
    diag["array_counts"] = ac

    idx = 0
    for mesh in stream.records:
        if mesh.name is None or mesh.short_name() != "Mesh3D":
            continue
        diag["mesh3d_nodes"] += 1
        seg = idx
        idx += 1

        tri_rec = None
        tri_member = None
        for nm in TRIANGLE_MEMBERS:
            rec = stream.member_array(mesh, nm, PT_INT32)
            if rec is not None:
                tri_rec, tri_member = rec, nm
                break
        if tri_rec is None:
            dropped.append(dict(segment=seg, mesh_object_id=mesh.oid,
                                reason="Mesh3D 没有可读的 int32 三角形数组",
                                members=list(mesh.members or ())))
            continue

        T_flat = _array_rows(stream, tri_rec)
        if T_flat is None or len(T_flat) % 3 != 0:
            dropped.append(dict(segment=seg, mesh_object_id=mesh.oid,
                                reason="三角形数组长度不是 3 的倍数",
                                i32_count=0 if T_flat is None else int(len(T_flat))))
            continue

        v_rec = stream.member_array(mesh, "vertices", PT_SINGLE)
        source = "member:vertices"
        if v_rec is None or _array_rows(stream, v_rec) is None:
            diag["missing_vertices"] += 1
            v_rec, why = _pick_by_index(stream, mesh, tri_rec)
            if v_rec is None:
                dropped.append(dict(segment=seg, mesh_object_id=mesh.oid,
                                    reason="拿不到 vertices 成员，降级判据也失败：%s" % why,
                                    members=list(mesh.members or ())))
                continue
            source = why
            diag["fallback"] += 1
        else:
            diag["aligned"] += 1

        V = _array_rows(stream, v_rec)
        if V is None or len(V) % 3 != 0 or len(V) < 3:
            dropped.append(dict(segment=seg, mesh_object_id=mesh.oid,
                                reason="顶点数组长度不是 3 的倍数或太短",
                                v_count=0 if V is None else int(len(V))))
            continue
        V = V.reshape(-1, 3).astype(np.float32)
        T = T_flat.reshape(-1, 3).astype(np.int64)
        st = _face_stats(T, len(V))
        keep = ~(
            (T[:, 0] == T[:, 1]) | (T[:, 1] == T[:, 2]) | (T[:, 0] == T[:, 2])
            | (T < 0).any(axis=1) | (T >= len(V)).any(axis=1))

        uv_rec = stream.member_array(mesh, "textureCoords", PT_SINGLE)
        n_rec = stream.member_array(mesh, "normals", PT_SINGLE)
        uv_rows = _rows3(_array_rows(stream, uv_rec))
        n_rows = _rows3(_array_rows(stream, n_rec))
        parts.append(dict(
            segment=seg,
            mesh_object_id=mesh.oid,
            class_name=mesh.short_name(),
            member_names=list(mesh.members or ()),
            V=V,
            F=T[keep].astype(np.uint32),
            vertex_source=source,
            vertex_rows=int(len(V)),
            texture_coords_rows=uv_rows,
            normals_rows=n_rows,
            triangles_member=tri_member,
            **{k: st[k] for k in ("raw_triangles", "degenerate", "out_of_range",
                                  "negative_index", "kept", "real", "coverage",
                                  "max_index", "required_vertices",
                                  "out_of_range_any",
                                  "out_of_range_only_degenerate")},
        ))
    return parts, dropped, diag


# --------------------------------------------------------------------------- #
# part 组装：降级路径（数组切段 + 位置/法线分类）
# --------------------------------------------------------------------------- #
def classify_rows(R: np.ndarray) -> str:
    """判定一个 float32 数组是「位置」还是「法线」——**仅降级路径使用**。

    主路径按 NRBF 成员名取 vertices（``parts_from_nrbf``），不依赖这条启发式。
    这条规则的历史坑（保留作教训）：
      * ``textureCoords``（UV，取值 0~1）既不是单位向量也不是 NaN 稀疏，
        会被判成 position，且行数往往比顶点多 → “更大者胜”直接选错（P0-1）；
      * 小尺寸模型（TeachTool90，整件 raw 最大边长 4.331 mm）的**真实顶点**
        模长也≈1，会被判成 normal 而整段丢弃（P1-2）。
    """
    if len(R) == 0:
        return "empty"
    fin = np.isfinite(R).all(axis=1)
    if fin.mean() < 0.95:
        return "sparse"                      # 大量 NaN：法线占位
    mag = np.linalg.norm(R[fin], axis=1)
    if mag.size and abs(float(mag.mean()) - 1.0) < 0.05 and float(mag.std()) < 0.1:
        return "normal"
    return "position"


def pick_parts(payload: bytes, arrays: List[Dict]) -> Tuple[List[Dict], List[Dict]]:
    """降级路径：把数组段还原成 part 列表（NRBF 解析整体失败时才会用到）。

    段 = ``[float32 顶点][(可选 float32 纹理坐标 / 法线)][int32 三角形]``；
    顶点表取段内**最大的「位置型」float32 数组**（见 ``classify_rows``）。
    """
    parts: List[Dict] = []
    dropped: List[Dict] = []
    for si, seg in enumerate(segment_arrays(arrays)):
        f32 = [a for a in seg if a["kind"] == "f32"]
        i32 = [a for a in seg if a["kind"] == "i32"]
        counts = [a["count"] for a in f32]
        if not i32:
            dropped.append(dict(segment=si, reason="段内没有 int32 三角形数组",
                                f32_counts=counts))
            continue
        if i32[0]["count"] % 3 != 0:
            dropped.append(dict(segment=si, reason="三角形数组长度不是 3 的倍数",
                                i32_count=i32[0]["count"]))
            continue
        best_rec, best_rows, kind_seen = None, 0, []
        for a in f32:
            if a["count"] % 3 != 0 or a["count"] < 9:
                continue
            R = _floats(payload, a).reshape(-1, 3)
            kind = classify_rows(R)
            kind_seen.append("%s:%d" % (kind, len(R)))
            if kind == "position" and len(R) > best_rows:
                best_rec, best_rows = a, len(R)
        if best_rec is None:
            dropped.append(dict(segment=si, reason="段内没有「位置型」float32 顶点数组",
                                f32_kinds=kind_seen))
            continue
        V = _floats(payload, best_rec).reshape(-1, 3).astype(np.float32)
        T = _ints(payload, i32[0]).reshape(-1, 3).astype(np.int64)
        st = _face_stats(T, len(V))
        keep = ~(
            (T[:, 0] == T[:, 1]) | (T[:, 1] == T[:, 2]) | (T[:, 0] == T[:, 2])
            | (T < 0).any(axis=1) | (T >= len(V)).any(axis=1))
        others = [a for a in f32 if a is not best_rec]
        parts.append(dict(
            segment=si,
            mesh_object_id=None,
            class_name="",
            member_names=[],
            V=V,
            F=T[keep].astype(np.uint32),
            vertex_source="heuristic:max-position(%d 行)" % len(V),
            vertex_rows=int(len(V)),
            texture_coords_rows=0,
            normals_rows=int(max((a["count"] for a in others), default=0) // 3),
            triangles_member="triangles(heuristic)",
            f32_kinds=kind_seen,
            **{k: st[k] for k in ("raw_triangles", "degenerate", "out_of_range",
                                  "negative_index", "kept", "real", "coverage",
                                  "max_index", "required_vertices",
                                  "out_of_range_any",
                                  "out_of_range_only_degenerate")},
        ))
    return parts, dropped


# --------------------------------------------------------------------------- #
# 顶点池合并 + 两级去重（P1-4）
# --------------------------------------------------------------------------- #
def clean_faces(F: np.ndarray) -> Tuple[np.ndarray, int]:
    """剔除退化面（三个索引里有任意两个相同），返回 (F, 被剔除的面数)。"""
    if len(F) == 0:
        return F, 0
    bad = (F[:, 0] == F[:, 1]) | (F[:, 1] == F[:, 2]) | (F[:, 0] == F[:, 2])
    return F[~bad], int(bad.sum())


def _pool_key(V: np.ndarray) -> Tuple[int, bytes]:
    return (len(V), hashlib.blake2b(V.tobytes(), digest_size=16).digest())


def merge_parts(parts: List[Dict]) -> Tuple[np.ndarray, np.ndarray, List[int], List[int], Dict]:
    """把所有 part 拼成一份几何（两级去重）。

    返回 ``(V, F, 顶点偏移表, 三角形偏移表, dedup 报告)``。

    Tecan 序列化时**每个 Mesh3D 子件都自带一整份顶点池**（``Diti_halter_mit_loch``
    的 3152 行顶点池被重复写了 237 次 ≈ 9 MB）。压缩分三步：
      ① 整池内容去重（字节相同 = 同一个池）；
      ② 池内**先剔未被任何三角形引用的顶点**（``fixtip96_short`` 5 个 part 共享
         10,272 行的池、其中 9,752 行没人引用）；
      ③ **全局**按坐标内容去重（重复常常跨池：``fca_standard_gripper`` 的两个池
         各自含同样的 3,665 个坐标，一个写 12 遍、一个写 24 遍）。
    ③ 会把“三点里两点同坐标”的面压成退化面，所以被卷进这种面的**行**各留一个
    私有槽位（不合并，记进 ``faces_needing_vertex_split`` / ``extra_vertices_for_split``）：
    任何面里同坐标的两点都拿到不同槽位 → 面数/面积不变；
    最终顶点数 = 用到的坐标类数 + 私有槽位数 ≤ 整池去重行数（**绝不会膨胀**）。
    只许多几个顶点，不许少一个面。
    """
    empty = (np.zeros((0, 3), np.float32), np.zeros((0, 3), np.uint32), [], [],
             dict(rows_raw=0, rows_pool_dedup=0, pool_dedup_dropped=0,
                  unreferenced_dropped=0, rows_after_unreferenced=0,
                  coordinate_dedup_dropped=0, faces_needing_vertex_split=0,
                  extra_vertices_for_split=0, rows_final=0, reduction=0.0,
                  pools_raw=0, pools_final=0,
                  bounds_pool_dedup_raw=dict(bounds_min=None, bounds_max=None, size=None)))
    used = [p for p in parts if len(p["F"])]
    if not used:
        return empty

    # ① 按整池字节内容分组
    pools: List[Dict] = []
    pool_of: Dict[int, int] = {}
    key_of: Dict[Tuple[int, bytes], int] = {}
    rows_raw = 0
    for p in used:
        rows_raw += len(p["V"])
        k = _pool_key(p["V"])
        pid = key_of.get(k)
        if pid is None:
            pid = len(pools)
            key_of[k] = pid
            pools.append(dict(V=p["V"], parts=[]))
        pools[pid]["parts"].append(p)
        pool_of[id(p)] = pid
    rows_pool = sum(len(q["V"]) for q in pools)
    # 整池去重后的顶点（未剔未引用）—— 这个 bbox 用来和独立解码器逐件对账，
    # 因为它的口径就是“唯一顶点池的全部行”，不含后面两步压缩。
    pool_all = np.vstack([q["V"] for q in pools]) if pools else np.zeros((0, 3), np.float32)
    pool_lo = pool_hi = pool_size = None
    if len(pool_all):
        fin = np.asarray(pool_all, dtype=np.float64)
        fin = fin[np.isfinite(fin).all(axis=1)]
        if len(fin):
            l = fin.min(axis=0)
            h = fin.max(axis=0)
            pool_lo, pool_hi = l, h
            pool_size = h - l

    # ② 每个池：先剔掉没有任何三角形引用的顶点
    stats = dict(unreferenced_dropped=0, rows_after_unreferenced=0,
                 coordinate_dedup_dropped=0, faces_needing_vertex_split=0,
                 extra_vertices_for_split=0)
    compact_V: List[np.ndarray] = []
    compact_map: List[np.ndarray] = []        # 池内旧索引 → 压缩后池内序号
    pool_start: List[int] = []                # 池在 Vcat 里的起始行
    base = 0
    for q in pools:
        Vpool = q["V"]
        nv = len(Vpool)
        idx_all = np.concatenate([p["F"].reshape(-1) for p in q["parts"]])
        mask = np.zeros(nv, dtype=bool)
        mask[idx_all[idx_all < nv]] = True
        keep_idx = np.flatnonzero(mask)
        stats["unreferenced_dropped"] += int(nv - len(keep_idx))
        remap = np.full(nv, -1, dtype=np.int64)
        remap[keep_idx] = np.arange(len(keep_idx), dtype=np.int64)
        Vc = Vpool[keep_idx]
        stats["rows_after_unreferenced"] += len(Vc)
        pool_start.append(base)
        base += len(Vc)
        compact_V.append(Vc)
        compact_map.append(remap)

    # ③ 拼出「Vcat 行号」的面，再全局按坐标内容去重（重复常常是**跨池**的：
    #    fca_standard_gripper 的两个池各自含同样的 3,665 个坐标，一个写 12 遍、
    #    一个写 24 遍）
    Fcat: List[np.ndarray] = []
    f_off: List[int] = []
    fbase = 0
    for p in used:
        pid = pool_of[id(p)]
        local = compact_map[pid][p["F"]].astype(np.int64)
        Fcat.append(local + pool_start[pid])
        f_off.append(fbase)
        fbase += len(p["F"])
    Fc = np.vstack(Fcat).astype(np.int64) if Fcat else np.zeros((0, 3), np.int64)

    Vcat = np.vstack(compact_V).astype(np.float32) if compact_V \
        else np.zeros((0, 3), np.float32)
    if len(Vcat):
        uniq, idx_first, inv = np.unique(Vcat, axis=0, return_index=True,
                                        return_inverse=True)
        inv = inv.reshape(-1).astype(np.int64)          # Vcat 行 → 坐标类
        stats["coordinate_dedup_dropped"] = int(len(Vcat) - len(uniq))
    else:
        uniq = np.zeros((0, 3), np.float32)
        inv = np.zeros(0, np.int64)
        idx_first = np.zeros(0, np.int64)

    # ④ 坐标合并会把“三点里两点同坐标”的面压成退化面。被卷进这种面的**行**各给一个
    #    私有槽位（不合并）；其余行合并到所属坐标类的类槽位（没有非碰撞行的类不给槽位）。
    #    这样：最终顶点数 = 用到的坐标类数 + 被卷进塌陷面的行数 ≤ 整池去重行数
    #    （绝不会比“只做整池去重”更差），且任何面里同坐标的两点必然拿到不同槽位
    #    → 面数/面积/索引范围一律不变。
    hit = np.zeros(len(Vcat), dtype=bool)
    n_collide = 0
    if len(Fc) and len(Vcat):
        c0, c1, c2 = inv[Fc[:, 0]], inv[Fc[:, 1]], inv[Fc[:, 2]]
        for a, b, m in ((0, 1, c0 == c1), (1, 2, c1 == c2), (0, 2, c0 == c2)):
            if m.any():
                hit[Fc[m, a]] = True
                hit[Fc[m, b]] = True
        n_collide = int(hit.sum())
        stats["faces_needing_vertex_split"] = int(
            ((c0 == c1) | (c1 == c2) | (c0 == c2)).sum())
        stats["extra_vertices_for_split"] = n_collide

    if len(uniq):
        used_cls = np.zeros(len(uniq), dtype=bool)
        if len(hit):
            used_cls[inv[~hit]] = True
        else:
            used_cls[:] = True
        sel = np.flatnonzero(used_cls)
        o = np.argsort(idx_first[sel], kind="stable")    # 按首次出现 → 类按池聚合
        sel_sorted = sel[o]
        pos = np.full(len(uniq), -1, dtype=np.int64)
        pos[sel_sorted] = np.arange(len(sel_sorted), dtype=np.int64)
        Vfinal = uniq[sel_sorted].astype(np.float32)
        sorted_first = idx_first[sel_sorted]
        pool_base = [int(np.searchsorted(sorted_first, s)) for s in pool_start]
        final_index = pos[inv]
        free = np.flatnonzero(~hit)
        final_index[free] = pos[inv[free]]               # 非碰撞行 → 类槽位
        if n_collide:
            split_rows = np.flatnonzero(hit)
            final_index[split_rows] = len(sel_sorted) + np.arange(n_collide, dtype=np.int64)
            Vfinal = np.vstack([Vfinal, Vcat[split_rows]]).astype(np.float32)
        F = final_index[Fc].astype(np.int64)
    else:
        Vfinal = np.zeros((0, 3), np.float32)
        pool_base = [0] * len(pools)
        F = np.zeros((0, 3), np.int64)

    v_off = [pool_base[pool_of[id(p)]] for p in used]
    F, dropped = clean_faces(F)
    report = dict(
        rows_raw=int(rows_raw),
        rows_pool_dedup=int(rows_pool),
        pool_dedup_dropped=int(rows_raw - rows_pool),
        unreferenced_dropped=int(stats["unreferenced_dropped"]),
        rows_after_unreferenced=int(stats["rows_after_unreferenced"]),
        coordinate_dedup_dropped=int(stats["coordinate_dedup_dropped"]),
        faces_needing_vertex_split=int(stats["faces_needing_vertex_split"]),
        extra_vertices_for_split=int(stats["extra_vertices_for_split"]),
        rows_final=int(len(Vfinal)),
        reduction=round(1.0 - (len(Vfinal) / rows_raw), 6) if rows_raw else 0.0,
        pools_raw=int(len(pools)),
        pools_final=int(len(pools)),
        bounds_pool_dedup_raw=dict(
            bounds_min=None if pool_lo is None else [float(x) for x in pool_lo],
            bounds_max=None if pool_hi is None else [float(x) for x in pool_hi],
            size=None if pool_size is None else [float(x) for x in pool_size]),
        faces_degenerate_after_merge=int(dropped),
    )
    return Vfinal, F.astype(np.uint32), v_off, f_off, report


def normalize_units(V: np.ndarray) -> Tuple[np.ndarray, str, float, str]:
    """按“最大边长 < 3.0 判为米”统一到毫米。返回 (V, unit, scale, basis)。

    阈值就是 ``UNIT_METER_THRESHOLD = 3.0``（实测空档 2.16~4.33 内），
    不是早期文档写的 5.0：5.0 会把 raw 4.331 的 TeachTool90 误判成米。
    """
    if len(V) == 0:
        return V, "mm", 1.0, "空网格，按毫米处理"
    finite = V[np.isfinite(V).all(axis=1)]
    if len(finite) == 0:
        return V, "mm", 1.0, "顶点全部非有限，按毫米处理"
    ext = float(np.float64(finite.max(axis=0) - finite.min(axis=0)).max())
    if ext < UNIT_METER_THRESHOLD:
        return (V * UNIT_SCALE_TO_MM).astype(np.float32), "m->mm", UNIT_SCALE_TO_MM, \
            "最大边长 %.6g < %g，判为米并 ×1000" % (ext, UNIT_METER_THRESHOLD)
    return V, "mm", 1.0, "最大边长 %.6g ≥ %g，按毫米" % (ext, UNIT_METER_THRESHOLD)


def _bounds(V: np.ndarray, scale: float = 1.0) -> Tuple[List[float], List[float], List[float]]:
    """包围盒（毫米）。用 float64 求极值再乘 scale，避免 float32 累加误差。"""
    if len(V) == 0:
        return [0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
    W = np.asarray(V, dtype=np.float64)
    finite = W[np.isfinite(W).all(axis=1)]
    if len(finite) == 0:
        return [0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
    lo = finite.min(axis=0) * scale
    hi = finite.max(axis=0) * scale
    return ([round(float(x), 4) for x in lo],
            [round(float(x), 4) for x in hi],
            [round(float(hi[i] - lo[i]), 4) for i in range(3)])


# --------------------------------------------------------------------------- #
# 轴序提示（网格 bbox vs .xcmp Dimension）
# --------------------------------------------------------------------------- #
_DIM_CACHE: Dict[str, Dict[str, Dict]] = {}


def _local(tag: str) -> str:
    return tag.split("}")[-1]


def component_dimensions(cmp_dir: str = "") -> Dict[str, Dict]:
    """扫 ``.xcmp``：``{mesh_guid: {dims: [...], names: [...]}}``（进程内缓存）。

    只取 ``CarrierOrLabwareTemplate`` 作用域里的 ``Dimension``（毫米），
    引用关系取文档里任意 ``Reference``（``TypeId`` = ``WorktableMesh``）。

    ``cmp_dir`` 不传就用 ``paths.components_db()``（环境变量 ``FLUENT_COMPONENTS``）。
    """
    if not cmp_dir:
        cmp_dir = paths.components_db(must_exist=False)
    if cmp_dir in _DIM_CACHE:
        return _DIM_CACHE[cmp_dir]
    out: Dict[str, Dict] = {}
    files = glob.glob(os.path.join(cmp_dir, "*.xcmp"))
    for path in files:
        try:
            root = ET.parse(path).getroot()
        except Exception:                                     # noqa: BLE001
            continue
        template = None
        for el in root.iter():
            if _local(el.tag) == "CarrierOrLabwareTemplate" and template is None:
                template = el
                break
        dim = None
        scope = template if template is not None else root
        for el in scope.iter():
            if _local(el.tag) != "Dimension":
                continue
            d = {_local(c.tag): float((c.text or "0").strip() or 0) for c in el}
            if {"X", "Y", "Z"} <= set(d):
                dim = [d["X"], d["Y"], d["Z"]]
                break
        name = ""
        for el in root.iter():
            if _local(el.tag) == "ObjectName":
                name = (el.text or "").strip()
                break
        if not dim:
            continue
        for el in root.iter():
            if _local(el.tag) != "Reference":
                continue
            g = ty = None
            for c in el:
                ct = _local(c.tag)
                if ct == "Guid":
                    g = (c.text or "").strip()
                elif ct == "TypeId":
                    ty = (c.text or "").strip()
            if not g or (ty or "").lower() != "worktablemesh":
                continue
            e = out.setdefault(g, dict(dims=[], names=[]))
            if tuple(dim) not in [tuple(x) for x in e["dims"]]:
                e["dims"].append(list(dim))
            if name:
                e["names"].append(name)
    for g, e in out.items():
        e["names"] = sorted(set(e["names"]))[:5]
    _DIM_CACHE[cmp_dir] = out
    return out


_PERMS = [(0, 1, 2), (1, 0, 2), (0, 2, 1), (2, 1, 0), (1, 2, 0), (2, 0, 1)]
#: 轴置换 → (绕哪根轴, 角度)。单轴对调 = 90°，循环置换 = 120°。
_PERM_ROT = {(0, 1, 2): (None, 0), (1, 0, 2): ("Z", 90), (0, 2, 1): ("X", 90),
             (2, 1, 0): ("Y", 90), (1, 2, 0): ("(1,1,1)", 120),
             (2, 0, 1): ("(1,1,1)", 120)}


def axis_permutation_hint(size: List[float], dims: Optional[List[List[float]]]) -> Dict:
    """比对网格 bbox 与组件声明 Dimension，给轴序提示（**只提示，不改几何**）。

    判据：找出让 ``size[p[i]] ≈ dim[i]`` 成立的轴置换 p（相对偏差 ≤ ``AXIS_TOL``）；
    恒等置换 → ``"xyz"``，其余 → ``"yxz"`` 之类的置换串 + 绕哪根轴转多少度。
    """
    hint = dict(perm=None, angle_deg=None, about=None, mesh_size=size,
                declared_dimension=None, max_deviation=None, note=None)
    if not dims:
        hint["note"] = "没有 .xcmp 组件引用该网格，无法交叉验证轴序"
        return hint
    if len(dims) > 1:
        hint["note"] = ("该网格被 %d 个声明尺寸不同的组件引用（%s…），轴序不可判"
                        % (len(dims), " / ".join(str(d) for d in dims[:3])))
        return hint
    dim = dims[0]
    hint["declared_dimension"] = [round(float(x), 4) for x in dim]
    if not any(size):
        hint["note"] = "网格 bbox 为 0，无法比对"
        return hint
    best = None
    for p in _PERMS:
        devs = []
        for i in range(3):
            base = dim[i] if abs(dim[i]) > 1e-9 else 1e-9
            devs.append(abs(size[p[i]] - dim[i]) / base)
        worst = max(devs)
        if best is None or worst < best[0]:
            best = (worst, p, devs)
    worst, p, devs = best
    hint["max_deviation"] = round(float(worst), 4)
    if worst > MAX_AXIS_TOL_DEV:
        hint["note"] = ("与声明尺寸 %s mm 任何轴序都对不上（最小偏差 %.1f%%），"
                        "不算轴序问题" % (hint["declared_dimension"], worst * 100))
        return hint
    about, angle = _PERM_ROT[p]
    hint["perm"] = "".join("xyz"[j] for j in p)
    hint["angle_deg"] = angle
    hint["about"] = about
    hint["note"] = ("网格 bbox %s 与组件声明 Dimension %s 在轴序 %s 上吻合（最大偏差 %.2f%%）"
                    % (size, hint["declared_dimension"], hint["perm"], worst * 100)
                    + ("；即网格需要绕 %s 轴旋转 %d° 才与声明尺寸同轴"
                       % (about, angle) if angle else ""))
    return hint


# --------------------------------------------------------------------------- #
# 主解码
# --------------------------------------------------------------------------- #
def decode(xmsh_path: str) -> Tuple[np.ndarray, np.ndarray, Dict]:
    """解码一个 ``.xmsh`` → ``(V float32[N,3], F uint32[M,3], meta)``。

    失败时不抛异常：返回空数组 + ``meta["ok"] is False`` + ``meta["error"]``，
    方便批量跑的时候每个文件都有结论（317 个文件不允许静默跳过）。
    ``V`` 已按单位规则统一到毫米。
    """
    meta: Dict = dict(
        guid=os.path.splitext(os.path.basename(xmsh_path))[0],
        source=os.path.basename(xmsh_path),
        path=xmsh_path,
        name="",
        ok=False,
        error=None,
        data_store_version="",
        decoder="nrbf-member-align",
        payload_offset=None,
        payload_bytes=0,
        nrbf={},
        arrays=dict(f32=0, i32=0),
        mesh3d_nodes=0,
        parts=[],
        parts_without_faces=[],
        dropped_parts=[],
        vertex_count=0,
        triangle_count=0,
        raw_vertex_count=0,
        vertex_rows_pool_dedup=0,
        vertex_count_table=0,
        vertex_pool_dedup=0,
        dedup={},
        degenerate_dropped=0,
        out_of_range_dropped=0,
        faces_dropped_by_truncation=0,
        geometry_incomplete=False,
        coverage=1.0,
        truncated_parts=[],
        unit="mm",
        unit_scale=1.0,
        unit_basis="",
        bounds_min=[0.0, 0.0, 0.0],
        bounds_max=[0.0, 0.0, 0.0],
        size=[0.0, 0.0, 0.0],
        axis_permutation_hint=None,
        note=None,
    )
    empty = np.zeros((0, 3), np.float32), np.zeros((0, 3), np.uint32)

    try:
        shell = read_xmsh(xmsh_path)
    except Exception as exc:                                   # noqa: BLE001
        meta["error"] = "XML 解析失败：%s: %s" % (type(exc).__name__, exc)
        return empty[0], empty[1], meta

    meta["name"] = shell["object_name"]
    meta["data_store_version"] = shell["data_store_version"]
    if not shell["blob"]:
        meta["error"] = "XML 里没有 Mesh base64 数据（PayloadData/WorktableMesh/Mesh 为空）"
        return empty[0], empty[1], meta

    off, payload, pdiag = find_payload(shell["blob"])
    if payload is None:
        meta["error"] = ("外层 BinaryFormatter 流里找不到 raw-deflate 段"
                         "（blob %d 字节，前 %d 字节逐偏移试解压都拿不到合法内层 NRBF 头）"
                         % (len(shell["blob"]), PAYLOAD_SCAN_LIMIT))
        return empty[0], empty[1], meta
    meta["payload_offset"] = off
    meta["payload_bytes"] = len(payload)
    meta["nrbf_payload"] = pdiag.get("chosen")

    # ---- 主路径：NRBF 成员名对齐 --------------------------------------- #
    parts: List[Dict] = []
    dropped: List[Dict] = []
    stream = None
    try:
        stream = load_nrbf(payload)
        parts, dropped, ndiag = parts_from_nrbf(stream)
        meta["nrbf"] = dict(records=len(stream.records), ended=stream.ended,
                            consumed_all=stream.consumed_all,
                            class_names=ndiag["class_names"],
                            array_counts=ndiag["array_counts"],
                            mesh3d_nodes=ndiag["mesh3d_nodes"],
                            aligned=ndiag["aligned"], fallback=ndiag["fallback"],
                            missing_vertices_member=ndiag["missing_vertices"])
        meta["mesh3d_nodes"] = ndiag["mesh3d_nodes"]
        meta["decoder"] = "nrbf-member-align" if not ndiag["fallback"] \
            else "nrbf-member-align+index-fallback"
    except NrbfError as exc:
        stream = None
        meta["decoder"] = "heuristic-fallback"
        meta["nrbf"] = dict(error=str(exc))

    arrays = scan_arrays(payload)
    meta["arrays"] = dict(f32=sum(1 for a in arrays if a["kind"] == "f32"),
                          i32=sum(1 for a in arrays if a["kind"] == "i32"),
                          total=len(arrays))
    if not parts and meta["decoder"] == "heuristic-fallback":
        parts, dropped = pick_parts(payload, arrays)

    meta["dropped_parts"] = [
        dict(d) for d in dropped]
    if not parts:
        if dropped:
            reasons = "；".join("%s (段%d)" % (d.get("reason", "?"), d.get("segment", -1))
                                for d in dropped[:3])
            meta["error"] = ("找不到「顶点数组 + 三角形数组」的合法配对：%s。"
                             "payload %d 字节，几何数组 f32=%d i32=%d"
                             % (reasons, len(payload), meta["arrays"]["f32"],
                                meta["arrays"]["i32"]))
        else:
            meta["error"] = ("payload %d 字节里没有任何 Mesh3D 几何记录"
                             "（该 xmsh 不含几何，空占位资产）" % len(payload))
        return empty[0], empty[1], meta

    # ---- 统计（口径：真实面 = 原始面 − 退化填充面） ---------------------- #
    raw_v = sum(p["vertex_rows"] for p in parts)
    raw_f = sum(p["raw_triangles"] for p in parts)
    degenerate = sum(p["degenerate"] for p in parts)
    out_of_range = sum(p["out_of_range"] for p in parts)
    negative = sum(p["negative_index"] for p in parts)
    real = sum(p["real"] for p in parts)
    kept = sum(p["kept"] for p in parts)
    trunc_faces = sum(p["out_of_range"] for p in parts)
    oo_any = sum(p["out_of_range_any"] for p in parts)
    oo_degen = sum(p["out_of_range_only_degenerate"] for p in parts)
    with_faces = [p for p in parts if len(p["F"])]
    without = [p for p in parts if not len(p["F"])]

    V, F, v_off, f_off, dedup = merge_parts(with_faces)
    meta["degenerate_dropped"] = int(degenerate)
    meta["out_of_range_dropped"] = int(out_of_range)
    meta["out_of_range_faces_any_criterion"] = int(oo_any)
    meta["out_of_range_only_degenerate"] = int(oo_degen)
    meta["negative_index_dropped"] = int(negative)
    meta["raw_vertex_count"] = int(raw_v)
    meta["raw_triangle_count"] = int(raw_f)
    meta["real_triangle_count"] = int(real)
    meta["vertex_rows_pool_dedup"] = int(dedup["rows_pool_dedup"])
    # 「顶点表行数」= 整池去重后的行数，这是与独立解码器逐件对账的口径
    # （P0-1 的真值 575 / 69,871 说的是它）；`vertex_count` 是压缩后写进 .bin 的数。
    meta["vertex_count_table"] = int(dedup["rows_pool_dedup"])
    meta["vertex_pool_dedup"] = int(dedup["pool_dedup_dropped"])
    meta["dedup"] = dedup
    meta["faces_dropped_by_truncation"] = int(trunc_faces)
    meta["coverage"] = round(float(kept) / float(real), 6) if real else 1.0
    meta["geometry_incomplete"] = bool(real and meta["coverage"] < COVERAGE_COMPLETE)
    meta["truncated_parts"] = [
        dict(index=i, segment=p["segment"], mesh_object_id=p["mesh_object_id"],
             vertices_available=p["vertex_rows"], required_vertices=p["required_vertices"],
             max_index=p["max_index"], faces_dropped=p["out_of_range"])
        for i, p in enumerate(with_faces) if p["out_of_range"]]

    V, unit, scale, basis = normalize_units(V)
    meta["unit"] = unit
    meta["unit_scale"] = scale
    meta["unit_basis"] = basis
    meta["vertex_count"] = int(len(V))
    meta["triangle_count"] = int(len(F))

    part_meta = []
    for i, p in enumerate(with_faces):
        lo_p, hi_p, size_p = _bounds(p["V"], scale)
        part_meta.append(dict(
            index=i,
            segment=p["segment"],
            mesh_object_id=p["mesh_object_id"],
            vertex_source=p["vertex_source"],
            vertex_offset=int(v_off[i]),
            vertex_count=int(len(p["V"])),
            vertex_referenced=int(len(np.unique(p["F"]))) if len(p["F"]) else 0,
            triangle_offset=int(f_off[i]),
            triangle_count=int(len(p["F"])),
            triangles_raw=int(p["raw_triangles"]),
            triangles_degenerate_dropped=int(p["degenerate"]),
            triangles_out_of_range_dropped=int(p["out_of_range"]),
            triangles_out_of_range_any=int(p["out_of_range_any"]),
            triangles_out_of_range_only_degenerate=int(p["out_of_range_only_degenerate"]),
            triangles_negative_index_dropped=int(p["negative_index"]),
            real_triangles=int(p["real"]),
            coverage=round(float(p["coverage"]), 6),
            vertices_available=int(p["vertex_rows"]),
            required_vertices=int(p["required_vertices"]),
            truncated=bool(p["out_of_range"]),
            texture_coords_rows=int(p["texture_coords_rows"]),
            normals_rows=int(p["normals_rows"]),
            bounds_min=lo_p, bounds_max=hi_p, size=size_p))
    meta["parts"] = part_meta
    meta["parts_without_faces"] = [
        dict(segment=p["segment"], mesh_object_id=p["mesh_object_id"],
             raw_triangles=p["raw_triangles"], degenerate=p["degenerate"],
             out_of_range=p["out_of_range"]) for p in without]

    lo, hi, size = _bounds(V)
    meta["bounds_min"], meta["bounds_max"], meta["size"] = lo, hi, size
    # 整池去重后（未剔未引用）的 bbox：与独立解码器的口径一致，便于逐件对账
    praw = dedup.get("bounds_pool_dedup_raw") or {}
    if praw.get("size"):
        meta["bounds_pool_dedup"] = dict(
            bounds_min=[round(float(x) * scale, 4) for x in praw["bounds_min"]],
            bounds_max=[round(float(x) * scale, 4) for x in praw["bounds_max"]],
            size=[round(float(x) * scale, 4) for x in praw["size"]])
    else:
        meta["bounds_pool_dedup"] = None

    # ---- 轴序提示（P1-4b：只提示，不改几何） --------------------------- #
    try:
        dims = component_dimensions().get(meta["guid"], {}).get("dims")
    except Exception:                                          # noqa: BLE001
        dims = None
    meta["axis_permutation_hint"] = axis_permutation_hint(size, dims)

    # ---- note（P1-3：把“丢面是解码问题还是文件本身缺数据”写清楚） ------- #
    notes: List[str] = []
    if meta["geometry_incomplete"]:
        notes.append(
            "几何不完整：%d 个真实面因索引超出顶点表被丢弃（coverage=%.4f，"
            "kept=%d/real=%d）。根因是文件里 vertices 成员被上游截断"
            "（例如 part%d 需要 %d 个顶点、成员里只有 %d 行），字节流里没有"
            "缺失顶点的坐标，解码侧无法恢复 —— 这不是解码丢面。"
            % (trunc_faces, meta["coverage"], kept, real,
               (meta["truncated_parts"][0]["index"] if meta["truncated_parts"] else -1),
               (meta["truncated_parts"][0]["required_vertices"]
                if meta["truncated_parts"] else 0),
               (meta["truncated_parts"][0]["vertices_available"]
                if meta["truncated_parts"] else 0)))
    if oo_degen:
        notes.append(
            "另有 %d 个「索引越界」只出现在退化填充面里（形如 (64,64,64) 的填充计数，"
            "三个索引相同），**没有丢掉任何真实面**（faces_dropped_by_truncation=%d）；"
            "审查报告按“任何越界面”口径统计时会把这类算进去，两个口径都在 json 里"
            "（out_of_range_faces_any_criterion=%d / out_of_range_only_degenerate=%d）。"
            % (oo_degen, trunc_faces, oo_any, oo_degen))
    hint = meta["axis_permutation_hint"] or {}
    if hint.get("perm") and hint["perm"] != "xyz":
        notes.append("轴序提示：" + (hint.get("note") or ""))
    if dims and len(dims) == 1 and hint.get("max_deviation") is not None \
            and hint["max_deviation"] > MAX_AXIS_TOL_DEV:
        dim = hint["declared_dimension"]
        devs = [((size[i] - dim[i]) / dim[i] if abs(dim[i]) > 1e-9 else 0.0) for i in range(3)]
        notes.append(
            "网格 bbox %s mm 与组件声明 Dimension %s mm 不符（X %+.1f%% / Y %+.1f%% / Z %+.1f%%，"
            "最优轴序仍差 %.1f%%）。解码侧没有丢任何真实面（coverage=%.4f），"
            "所以这个差异是文件里的顶点表本身就只有这么多，不是解码丢面："
            "声明尺寸描述的是站位/外廓，网格可能是内衬或含凸出件。"
            % (size, dim, devs[0] * 100, devs[1] * 100, devs[2] * 100,
               hint["max_deviation"] * 100, meta["coverage"]))
    meta["note"] = "；".join(notes) if notes else None
    meta["ok"] = True
    return V, F, meta


# --------------------------------------------------------------------------- #
# 导出
# --------------------------------------------------------------------------- #
def to_obj(V: np.ndarray, F: np.ndarray, dst: str, meta: Optional[Dict] = None) -> str:
    """写 OBJ（毫米，索引 1 基）。"""
    os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
    meta = meta or {}
    lines = [
        "# Tecan xmsh -> obj",
        "# guid: %s" % meta.get("guid", os.path.splitext(os.path.basename(dst))[0]),
        "# name: %s" % (meta.get("name") or ""),
        "# source: %s" % (meta.get("source") or ""),
        "# unit: %s (scale %s) | %s" % (meta.get("unit"), meta.get("unit_scale"),
                                        meta.get("unit_basis")),
        "# vertices %d triangles %d parts %d degenerate_dropped %d"
        % (len(V), len(F), len(meta.get("parts") or []), meta.get("degenerate_dropped", 0)),
        "o %s" % (meta.get("guid") or os.path.splitext(os.path.basename(dst))[0]),
    ]
    if meta.get("geometry_incomplete"):
        lines.insert(6, "# geometry_incomplete coverage=%s faces_dropped_by_truncation=%s"
                        % (meta.get("coverage"), meta.get("faces_dropped_by_truncation")))
    np_ = np.asarray(V, dtype=np.float64)
    lines.extend("v %.6f %.6f %.6f" % (p[0], p[1], p[2]) for p in np_)
    npf = np.asarray(F, dtype=np.int64) + 1
    lines.extend("f %d %d %d" % (t[0], t[1], t[2]) for t in npf)
    with open(dst, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")
    return dst


def to_bin(V: np.ndarray, F: np.ndarray, dst: str) -> int:
    """写二进制网格（复用 ``core/meshbin.py`` 的格式：MAGIC'MSH' + nv,nf + 位置 + 索引）。"""
    return meshbin.write_bin(dst, np.asarray(V, np.float32),
                             np.asarray(F, np.uint32).reshape(-1))


def export_one(xmsh_path: str, out_dir: str, write_obj: bool = False) -> Dict:
    """解码一个 xmsh 并写出 ``<guid>.bin`` + ``<guid>.json``（可选 ``.obj``）。"""
    V, F, meta = decode(xmsh_path)
    os.makedirs(out_dir, exist_ok=True)
    guid = meta["guid"]
    meta["bin"] = None
    meta["json"] = None
    meta["obj"] = None
    meta["bytes"] = 0
    if meta["ok"]:
        bin_path = os.path.join(out_dir, guid + ".bin")
        meta["bytes"] = to_bin(V, F, bin_path)
        meta["bin"] = os.path.basename(bin_path)
        if write_obj:
            meta["obj"] = os.path.basename(to_obj(
                V, F, os.path.join(out_dir, guid + ".obj"), meta))
    meta["meta"] = None
    json_path = os.path.join(out_dir, guid + ".json")
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=1)
    meta["meta"] = os.path.basename(json_path)
    return meta


def export_all(mesh_dir: str, out_dir: str, verbose: bool = True,
               write_obj: bool = False) -> Dict:
    """解码目录下全部 ``.xmsh``，返回总表（也写成 ``_manifest.json``）。"""
    files = sorted(glob.glob(os.path.join(mesh_dir, "*.xmsh")))
    os.makedirs(out_dir, exist_ok=True)
    rows: List[Dict] = []
    for path in files:
        m = export_one(path, out_dir, write_obj=write_obj)
        rows.append(m)
        if verbose:
            flag = " PARTIAL" if m["geometry_incomplete"] else ""
            if m["ok"]:
                print("OK   %-40s %-40s v=%-7d f=%-7d %s cov=%.3f%s"
                      % (m["guid"], (m["name"] or "")[:40], m["vertex_count"],
                         m["triangle_count"], m["unit"], m["coverage"], flag))
            else:
                print("FAIL %-40s %-40s %s" % (m["guid"], (m["name"] or "")[:40], m["error"]))
    ok = [r for r in rows if r["ok"]]
    fail = [r for r in rows if not r["ok"]]
    incomplete = [r for r in ok if r["geometry_incomplete"]]
    manifest = dict(
        generated_by="core/xmsh.py",
        decoder="nrbf-member-align（按 Mesh3D 成员名取 vertices/normals/triangles）",
        source_dir=mesh_dir,
        out_dir=out_dir,
        total=len(rows),
        ok_count=len(ok),
        fail_count=len(fail),
        total_bytes=sum(r["bytes"] for r in ok),
        total_vertices=sum(r["vertex_count"] for r in ok),
        total_triangles=sum(r["triangle_count"] for r in ok),
        total_mesh3d_nodes=sum(r["mesh3d_nodes"] for r in ok),
        total_raw_vertices=sum(r["raw_vertex_count"] for r in ok),
        total_real_triangles=sum(r["real_triangle_count"] for r in ok),
        total_degenerate_dropped=sum(r["degenerate_dropped"] for r in ok),
        total_out_of_range_dropped=sum(r["out_of_range_dropped"] for r in ok),
        geometry_complete_count=len(ok) - len(incomplete),
        geometry_incomplete_count=len(incomplete),
        faces_dropped_by_truncation_total=sum(r["faces_dropped_by_truncation"] for r in ok),
        incomplete={r["guid"]: dict(name=r["name"],
                                   coverage=r["coverage"],
                                   kept=r["triangle_count"],
                                   real=r["real_triangle_count"],
                                   faces_dropped_by_truncation=r["faces_dropped_by_truncation"],
                                   truncated_parts=len(r["truncated_parts"]))
                    for r in incomplete},
        unit_counts=_count_by(ok, "unit"),
        axis_permutation_counts=_count_by(
            [dict(perm=(r.get("axis_permutation_hint") or {}).get("perm")) for r in ok],
            "perm"),
        meshes={r["guid"]: dict(
            name=r["name"], bin=r["bin"], json=r["json"],
            vertex_count=r["vertex_count"], triangle_count=r["triangle_count"],
            bounds_min=r["bounds_min"], bounds_max=r["bounds_max"], size=r["size"],
            unit=r["unit"], parts=len(r["parts"]), source=r["source"],
            mesh3d_nodes=r["mesh3d_nodes"],
            raw_vertex_count=r["raw_vertex_count"],
            vertex_rows_pool_dedup=r["vertex_rows_pool_dedup"],
            vertex_count_table=r["vertex_count_table"],
            dedup_reduction=r["dedup"].get("reduction"),
            coverage=r["coverage"],
            geometry_incomplete=r["geometry_incomplete"],
            faces_dropped_by_truncation=r["faces_dropped_by_truncation"],
            axis_permutation_hint=r.get("axis_permutation_hint"),
            note=r.get("note"),
            bytes=r["bytes"]) for r in ok},
        failed={r["guid"]: dict(name=r["name"], source=r["source"], error=r["error"])
                for r in fail},
    )
    with open(os.path.join(out_dir, "_manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=1)
    if verbose:
        print("\n%d/%d 成功，%d 失败，合计 %.2f MB / %d 顶点 / %d 面"
              % (len(ok), len(rows), len(fail), manifest["total_bytes"] / 1048576.0,
                 manifest["total_vertices"], manifest["total_triangles"]))
        print("几何完整 %d 个，不完整（上游顶点表截断）%d 个，被截断丢弃的真实面合计 %d"
              % (manifest["geometry_complete_count"],
                 manifest["geometry_incomplete_count"],
                 manifest["faces_dropped_by_truncation_total"]))
    return manifest


def _count_by(rows: List[Dict], key: str) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for r in rows:
        k = str(r.get(key))
        out[k] = out.get(k, 0) + 1
    return out


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print("""用法:
  python core/xmsh.py all <out_dir> [--src <mesh_dir>] [--obj]
  python core/xmsh.py one <xmsh> <out_dir> [--obj]

  all  解码网格库下全部 .xmsh（默认 %s；用环境变量 FLUENT_MESH_DB 覆盖）
       输出 <out_dir>/<guid>.bin + <guid>.json + _manifest.json
""" % paths.meshes_db(must_exist=False))
        return 0
    cmd = argv.pop(0)
    src = paths.meshes_db()
    if "--src" in argv:
        i = argv.index("--src")
        src = argv[i + 1]
        del argv[i:i + 2]
    want_obj = "--obj" in argv
    if want_obj:
        argv.remove("--obj")
    if cmd == "all":
        out = argv[0] if argv else os.path.join("assets", "meshes")
        export_all(src, out, write_obj=want_obj)
        return 0
    if cmd == "one":
        if len(argv) < 2:
            print("需要 <xmsh> <out_dir>")
            return 2
        m = export_one(argv[0], argv[1], write_obj=want_obj)
        print(json.dumps({k: m[k] for k in ("guid", "name", "ok", "error", "vertex_count",
                                            "triangle_count", "unit", "size", "coverage",
                                            "geometry_incomplete", "decoder")},
                         ensure_ascii=False, indent=1))
        return 0 if m["ok"] else 1
    print("未知子命令：%s" % cmd)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
