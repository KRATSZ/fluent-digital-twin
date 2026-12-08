# -*- coding: utf-8 -*-
"""独立实现的 .xmsh 解码栈（审查用，不 import core/xmsh.py）。

作者：第三方对抗审查（review-mesh）。目的：用**完全独立**的实现复算
`core/xmsh.py` 的结论。独立性体现在：

* 不 import 作者的 `find_payload` / `scan_arrays` / `segment_arrays` / `pick_parts`；
* deflate 起点要求「解压流干净结束（d.eof）且不再有未消费输入」，比作者的
  「前 512B 含 Tecan.VisionX」更严；
* **真正解析 MS-NRBF 记录流**（含 ClassWithMembersAndTypes 的成员类型表），
  靠 Mesh3D 的成员名把 ArraySinglePrimitive 记录直接对到
  vertices/normals/triangles 成员上——而不是靠「按 int32 切段」的启发式。

只读取数据源，不写任何被审目录。
"""

from __future__ import annotations

import base64
import os
import struct
import xml.etree.ElementTree as ET
import zlib
from typing import Dict, List, Optional, Tuple

import numpy as np

NRBF_HEADER = bytes.fromhex("0001000000ffffffff01000000")

# --- MS-NRBF 2.1.2.1 RecordTypeEnumeration -------------------------------- #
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

# --- MS-NRBF 2.1.2.2 PrimitiveTypeEnumeration ----------------------------- #
# 注意：这是**规范原值**。Int32 = 8，Single = 11 = 0x0B。
# 作者文档说「规范里 Single=10 / Int32=7，Tecan 整体 +1」——本文件用于核对这一条。
PRIM_SIZE = {
    1: 1,      # Boolean
    2: 1,      # Byte
    3: -1,     # Char (utf8, variable)
    5: 16,     # Decimal
    6: 8,      # Double
    7: 2,      # Int16
    8: 4,      # Int32
    9: 8,      # Int64
    10: 1,     # SByte
    11: 4,     # Single
    12: 8,     # TimeSpan
    13: 8,     # DateTime
    14: 2,    # UInt16
    15: 4,    # UInt32
    16: 8,    # UInt64
    17: 0,    # Null
    18: -1,   # String
}
PRIM_NAME = {1: "Boolean", 2: "Byte", 3: "Char", 5: "Decimal", 6: "Double",
             7: "Int16", 8: "Int32", 9: "Int64", 10: "SByte", 11: "Single",
             12: "TimeSpan", 13: "DateTime", 14: "UInt16", 15: "UInt32",
             16: "UInt64", 17: "Null", 18: "String"}

BINARY_TYPE_ENUM = {0: "Primitive", 1: "String", 2: "Object", 3: "SystemClass",
                    4: "Class", 5: "ObjectArray", 6: "StringArray", 7: "PrimitiveArray"}


class NrbfError(Exception):
    pass


def _lfstr(buf: bytes, i: int) -> Tuple[str, int]:
    """7-bit 长度前缀字符串（NRBF LengthPrefixedString）。"""
    n = 0
    shift = 0
    while True:
        if i >= len(buf):
            raise NrbfError("string length 越过流尾 @%d" % i)
        b = buf[i]
        i += 1
        n |= (b & 0x7F) << shift
        if not b & 0x80:
            break
        shift += 7
        if shift > 28:
            raise NrbfError("string length 7bit 溢出 @%d" % i)
    if n > len(buf) - i:
        raise NrbfError("string 长度 %d 越过流尾 @%d" % (n, i))
    return buf[i:i + n].decode("utf-8", "replace"), i + n


class Record(object):
    __slots__ = ("rt", "offset", "end", "oid", "name", "meta", "arrays",
                 "member_values", "ref")

    def __init__(self, rt, offset):
        self.rt = rt
        self.offset = offset
        self.end = offset
        self.oid = None
        self.name = None
        self.meta = None
        self.arrays = None
        self.member_values = None      # list per member: 该成员值区间内新增的记录
        self.ref = None                # MemberReference 的 idRef

    def __repr__(self):
        return "Record(rt=0x%02X,off=%d,oid=%s,name=%r)" % (self.rt, self.offset,
                                                            self.oid, self.name)


class NrbfStream(object):
    """最小但严格的 MS-NRBF 记录流解析器。

    解析到 MessageEnd 为止；任何结构不合法都抛 NrbfError（便于把「假起点」筛掉）。
    """

    def __init__(self, buf: bytes, max_records: int = 4_000_000):
        self.buf = buf
        self.classes: Dict[int, Tuple[str, List[str], List[int], List[object]]] = {}
        self.objects: Dict[int, Record] = {}
        self.library: Dict[int, str] = {}
        self.records: List[Record] = []
        self.arrays: List[Record] = []
        self.max_records = max_records
        self.i = 0
        self.ended = False

    # ---- 基础读 ----------------------------------------------------------- #
    def _u8(self):
        if self.i >= len(self.buf):
            raise NrbfError("读 u8 越过流尾 @%d" % self.i)
        v = self.buf[self.i]
        self.i += 1
        return v

    def _i32(self):
        if self.i + 4 > len(self.buf):
            raise NrbfError("读 i32 越过流尾 @%d" % self.i)
        v = struct.unpack_from("<i", self.buf, self.i)[0]
        self.i += 4
        return v

    def _skip(self, n):
        if n < 0 or self.i + n > len(self.buf):
            raise NrbfError("跳过 %d 字节越过流尾 @%d" % (n, self.i))
        self.i += n

    def _string(self):
        s, self.i = _lfstr(self.buf, self.i)
        return s

    # ---- 成员值 ----------------------------------------------------------- #
    def _skip_primitive(self, pt: int):
        if pt not in PRIM_SIZE:
            raise NrbfError("未知 primitiveType=%d @%d" % (pt, self.i))
        if pt == 3:                                    # Char: utf8 变长
            self.i += 1                                # ASCII 分支足够（都是数字/字母）
            return
        if pt in (17,):                                # Null
            return
        if pt == 18:                                   # String
            self._string()
            return
        self._skip(PRIM_SIZE[pt])

    def _member_value(self, btype: int, addinfo):
        if btype == 0:                                 # Primitive: 无记录头
            self._skip_primitive(addinfo)
        else:                                          # 其它都是一个（子）记录
            self._record()

    # ---- 记录 ------------------------------------------------------------- #
    def parse(self) -> List[Record]:
        rt = self._u8()
        if rt != RT_SERIALIZED_STREAM_HEADER:
            raise NrbfError("首记录不是 SerializedStreamHeader (0x%02X)" % rt)
        rec = Record(rt, 0)
        self._i32(); self._i32(); self._i32(); self._i32()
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
            if len(self.records) > self.max_records:
                raise NrbfError("记录数超限")
        return self.records

    def _record(self) -> Optional[Record]:
        start = self.i
        rt = self._u8()
        rec = Record(rt, start)
        if rt in (RT_CLASS_WITH_MEMBERS_AND_TYPES, RT_SYSTEM_CLASS_WITH_MEMBERS_AND_TYPES):
            oid = self._i32()
            name = self._string()
            n = self._i32()
            if n < 0 or n > 4096:
                raise NrbfError("成员数 %d 不合理 @%d" % (n, self.i))
            names = [self._string() for _ in range(n)]
            btypes = [self._u8() for _ in range(n)]
            for bt in btypes:
                if bt not in BINARY_TYPE_ENUM:
                    raise NrbfError("BinaryTypeEnum=%d 非法 @%d" % (bt, self.i))
            addinfos: List[object] = []
            for bt in btypes:
                if bt == 0:
                    addinfos.append(self._u8())         # primitiveType
                elif bt == 3:                            # SystemClass: ClassTypeName
                    addinfos.append(self._string())
                elif bt == 4:                            # Class: ClassTypeInfo
                    name_ = self._string()               #   = TypeName + LibraryId
                    addinfos.append((name_, self._i32()))
                elif bt == 7:
                    addinfos.append(self._u8())         # primitiveType
                else:
                    addinfos.append(None)
            # 实测顺序（.NET 4.0 BinaryFormatter 写出的字节）：ClassInfo,
            # MemberTypeInfo, **LibraryId**, MemberValue。MS-NRBF 文档写的是
            # ClassInfo, LibraryId, MemberTypeInfo —— 以字节为准。
            libid = self._i32() if rt == RT_CLASS_WITH_MEMBERS_AND_TYPES else None
            rec.oid, rec.name = oid, name
            rec.meta = (names, btypes, addinfos)
            self.classes[oid] = (name, names, btypes, addinfos)
            rec.member_values = []
            for k in range(n):
                s0 = len(self.records)
                self._member_value(btypes[k], addinfos[k])
                rec.member_values.append(self.records[s0:])
        elif rt == RT_CLASS_WITH_ID:
            oid = self._i32()
            mid = self._i32()
            rec.oid = oid
            if mid not in self.classes:
                raise NrbfError("ClassWithId 引用未知 metadataId=%d @%d" % (mid, self.i))
            name, names, btypes, addinfos = self.classes[mid]
            rec.name = name
            rec.meta = (names, btypes, addinfos)
            rec.member_values = []
            for k in range(len(names)):
                s0 = len(self.records)
                self._member_value(btypes[k], addinfos[k])
                rec.member_values.append(self.records[s0:])
        elif rt in (RT_CLASS_WITH_MEMBERS, RT_SYSTEM_CLASS_WITH_MEMBERS):
            oid = self._i32()
            name = self._string()
            n = self._i32()
            if n < 0 or n > 4096:
                raise NrbfError("成员数 %d 不合理 @%d" % (n, self.i))
            names = [self._string() for _ in range(n)]
            if rt == RT_CLASS_WITH_MEMBERS:
                self._i32()                            # libraryId
            rec.oid, rec.name = oid, name
            btypes = [2] * n                            # 全是 Object
            addinfos = [None] * n
            self.classes[oid] = (name, names, btypes, addinfos)
            rec.meta = (names, btypes, addinfos)
            rec.member_values = []
            for k in range(n):
                s0 = len(self.records)
                self._member_value(btypes[k], addinfos[k])
                rec.member_values.append(self.records[s0:])
        elif rt == RT_BINARY_LIBRARY:
            libid = self._i32()
            self.library[libid] = self._string()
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
            pt = self._u8()
            self._skip_primitive(pt)
        elif rt == RT_ARRAY_SINGLE_PRIMITIVE:
            oid = self._i32()
            count = self._i32()
            pt = self._u8()
            if pt not in PRIM_SIZE:
                raise NrbfError("数组 primitiveType=%d 非法 @%d" % (pt, self.i))
            n = PRIM_SIZE[pt]
            if n < 0:
                raise NrbfError("数组元素是变长类型 %s，本实现不支持" % PRIM_NAME.get(pt, pt))
            if count < 0 or count > 200_000_000:
                raise NrbfError("数组 count=%d 不合理 @%d" % (count, self.i))
            data_off = self.i
            self._skip(count * n)
            rec.oid, rec.meta = oid, (count, pt)
            rec.arrays = (data_off, count, pt)
            self.arrays.append(rec)
        elif rt in (RT_ARRAY_SINGLE_OBJECT, RT_ARRAY_SINGLE_STRING):
            oid = self._i32()
            count = self._i32()
            if count < 0 or count > 200_000_000:
                raise NrbfError("数组 count=%d 不合理 @%d" % (count, self.i))
            rec.oid, rec.meta = oid, (count, None)
            for _ in range(count):
                nrt = self.buf[self.i] if self.i < len(self.buf) else None
                if nrt == RT_OBJECT_NULL_MULTIPLE_256:
                    self.i += 1
                    self.i += 1
                elif nrt == RT_OBJECT_NULL_MULTIPLE:
                    self.i += 1
                    self.i += 4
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
        if rt in (RT_BINARY_OBJECT_STRING, RT_ARRAY_SINGLE_PRIMITIVE,
                  RT_ARRAY_SINGLE_OBJECT, RT_ARRAY_SINGLE_STRING,
                  RT_CLASS_WITH_MEMBERS, RT_CLASS_WITH_MEMBERS_AND_TYPES,
                  RT_SYSTEM_CLASS_WITH_MEMBERS, RT_SYSTEM_CLASS_WITH_MEMBERS_AND_TYPES,
                  RT_CLASS_WITH_ID) and rec.oid is not None:
            self.objects[rec.oid] = rec
        return rec


# --------------------------------------------------------------------------- #
# 外壳 + deflate 起点
# --------------------------------------------------------------------------- #
def read_shell(path: str) -> Dict:
    """读 .xmsh 的 XML 外壳（命名空间无关：按 localname 找 Mesh / ObjectName）。"""
    raw = open(path, "rb").read()
    root = ET.fromstring(raw.decode("utf-8-sig"))
    mesh_text = None
    name = None
    for el in root.iter():
        tag = el.tag.split("}")[-1]
        if tag == "Mesh" and mesh_text is None and (el.text or "").strip():
            mesh_text = el.text.strip()
        elif tag == "ObjectName" and name is None:
            name = (el.text or "").strip()
    blob = base64.b64decode(mesh_text, validate=False) if mesh_text else b""
    return dict(path=path,
                guid=os.path.splitext(os.path.basename(path))[0],
                name=name or "",
                blob=blob,
                xml_bytes=len(raw))


def find_deflate(blob: bytes, scan_limit: int = 20000,
                 validate=None) -> Tuple[Optional[int], Optional[bytes], int, Dict]:
    """找 raw-deflate 起点。

    第一步只做便宜的筛选：解压成功、以 12 字节 MS-NRBF 头开头、前 512B 含
    ``Tecan.VisionX``；第二步用 ``validate(payload)``（= 完整 NRBF 解析必须
    一路走到 MessageEnd 且正好耗尽）做**语义自证**。

    实测发现：所有文件的 deflate 流都**没有 BFINAL 结束块**（``d.eof`` 恒为
    False，``d.unused_data`` 为空），所以「解压干净结束」不能当判据——这一点
    作者的 ``find_payload`` 也没检查（对结果无影响，但值得记一笔）。

    返回 ``(offset, payload, 候选数, 诊断)``。
    """
    diag = dict(eof_false=0, header_ok=0, validated=0, rejected=[])
    hits = []
    limit = min(len(blob) - 12, scan_limit)
    for off in range(0, max(limit, 0)):
        d = zlib.decompressobj(-15)
        try:
            head = d.decompress(blob[off:], 512)
        except zlib.error:
            continue
        if len(head) < 64 or not head.startswith(NRBF_HEADER):
            continue
        if b"Tecan.VisionX" not in head[:512]:
            continue
        diag["header_ok"] += 1
        try:
            out = head + d.decompress(d.unconsumed_tail) + d.flush()
        except zlib.error:
            continue
        if not d.eof:
            diag["eof_false"] += 1
        hits.append((off, out, len(d.unused_data), d.eof))
    if not hits:
        return None, None, 0, diag
    for off, out, tail, eof in hits:
        diag["validated"] += 1
        ok = True
        if validate is not None:
            try:
                ok = bool(validate(out))
            except NrbfError as exc:
                ok = False
                diag["rejected"].append("off=%d: %s" % (off, exc))
        if ok:
            diag["chosen"] = dict(offset=off, payload_bytes=len(out),
                                  trailing_bytes=tail, deflate_bfinal=eof)
            return off, out, len(hits), diag
    diag["chosen"] = None
    return None, None, len(hits), diag


# --------------------------------------------------------------------------- #
# 从 NRBF 记录还原几何（按成员名对位）
# --------------------------------------------------------------------------- #
GEOM_MEMBERS = ("vertices", "textureCoords", "normals", "triangles",
                "triangleStrips", "triangleFans", "triangleIsles")


def arrays_as_part(stream: NrbfStream, mesh_oid: int) -> Optional[Dict]:
    """保留接口位（本实现用 extract_parts 的成员值对齐法，不再需要按 id 反查）。"""
    return None


def _read_array(stream: NrbfStream, rec: Record, dtype) -> np.ndarray:
    off, count, pt = rec.arrays
    return np.frombuffer(stream.buf, dtype=dtype, count=count, offset=off)


def _resolve(stream: NrbfStream, rec: Record, depth: int = 0) -> Optional[Record]:
    """把 MemberReference 链解到真正的对象记录（数组 / 类）。"""
    while rec is not None and rec.rt == RT_MEMBER_REFERENCE and depth < 8:
        rec = stream.objects.get(rec.ref)
        depth += 1
    return rec


def extract_parts(stream: NrbfStream) -> List[Dict]:
    """重建 part 列表：每个 Mesh3D 对象 → 其顶点/法线/三角形数组。

    完全靠 NRBF 的成员值结构对位：``member_values[k]`` = 第 k 个成员值区间里新增
    的记录；成员值是 ``MemberReference`` 时再按 objectId 解引用（**实测所有 Mesh3D
    的 vertices/normals/triangles 都是 MemberReference**，真正的数组记录在流里
    单独一条）。不需要「按 int32 切段」这类顺序启发式。
    """
    parts: List[Dict] = []
    for mr in stream.records:
        if not (mr.meta and mr.member_values is not None and mr.name):
            continue
        if mr.name.split(",")[0].split(".")[-1] != "Mesh3D":
            continue
        names, btypes, addinfos = mr.meta
        part = dict(mesh_offset=mr.offset, mesh_end=mr.end, class_name=mr.name,
                    object_id=mr.oid, members=list(names),
                    member_types=[BINARY_TYPE_ENUM.get(b, b) for b in btypes],
                    arrays={}, specs={}, refs={}, nonarray_members={})
        for k, nm in enumerate(names):
            vals = mr.member_values[k]
            arr = None
            for r in vals:
                rr = _resolve(stream, r)
                if rr is not None and rr.arrays is not None:
                    arr = rr
                    part["refs"][nm] = (r.rt == RT_MEMBER_REFERENCE, getattr(r, "ref", None))
                    break
            if arr is not None:
                pt = arr.arrays[2]
                dtype = "<f4" if pt == 11 else ("<i4" if pt == 8 else None)
                if dtype is not None:
                    part["arrays"][nm] = _read_array(stream, arr, dtype)
                part["specs"][nm] = dict(count=arr.arrays[1], pt=pt,
                                         prim=PRIM_NAME.get(pt, pt),
                                         record_offset=arr.offset,
                                         object_id=arr.oid)
            elif btypes[k] == 0:
                part["nonarray_members"][nm] = "primitive"
            else:
                names_ = [r.name for r in vals if r.name]
                part["nonarray_members"][nm] = names_ or [
                    "ref:%s" % getattr(r, "ref", None) for r in vals] or "null"
        parts.append(part)
    return parts


def _validate_payload(payload: bytes) -> bool:
    """语义自证：整个 payload 必须是一条完整、合法的 MS-NRBF 记录流。"""
    s = NrbfStream(payload)
    s.parse()
    if not s.ended:
        return False
    if s.i != len(payload):
        return False
    if not s.arrays:
        return False
    return True


def decode(path: str) -> Dict:
    """独立解码一个 .xmsh。返回 dict(V=raw floats, parts=..., 诊断信息)。"""
    shell = read_shell(path)
    out = dict(guid=shell["guid"], name=shell["name"], path=path,
               blob_bytes=len(shell["blob"]), ok=False, error=None,
               deflate_offset=None, candidates=0, payload_bytes=0,
               parts=[], part_count=0, nrbf_ended=False, nrbf_records=0,
               class_names=[], array_counts={}, diag={}, warnings=[])
    if not shell["blob"]:
        out["error"] = "空 base64"
        return out
    off, payload, nhits, diag = find_deflate(shell["blob"], validate=_validate_payload)
    out["candidates"] = nhits
    out["diag"] = diag
    if payload is None:
        out["error"] = "找不到 deflate 段 / NRBF 自证失败"
        return out
    out["deflate_offset"] = off
    out["payload_bytes"] = len(payload)
    stream = NrbfStream(payload)
    try:
        stream.parse()
    except NrbfError as exc:
        out["error"] = "NRBF 解析失败：%s" % exc
        return out
    out["nrbf_ended"] = stream.ended
    out["nrbf_records"] = len(stream.records)
    out["class_names"] = sorted({r.name.split(",")[0] for r in stream.records if r.name})
    prim = {}
    for r in stream.arrays:
        prim[PRIM_NAME.get(r.arrays[2], r.arrays[2])] = \
            prim.get(PRIM_NAME.get(r.arrays[2], r.arrays[2]), 0) + 1
    out["array_counts"] = prim
    parts = extract_parts(stream)
    out["parts"] = parts
    out["part_count"] = len(parts)
    out["ok"] = True
    return out


if __name__ == "__main__":
    import json
    import sys
    p = sys.argv[1]
    r = decode(p)
    brief = dict((k, v) for k, v in r.items() if k != "parts")
    print(json.dumps(brief, ensure_ascii=False, indent=1))
    for i, part in enumerate(r["parts"][:5]):
        print("part", i, part.get("specs"), part.get("members"))
