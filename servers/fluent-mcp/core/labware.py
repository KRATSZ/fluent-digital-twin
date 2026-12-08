"""耗材目录与孔位数学。

尺寸来源：Tecan 工作台文件里的 Labware 定义（.xsit / .xcmp 的 Dimension 字段），
以及 ANSI/SLAS 标准板尺寸。96 孔板 A1 起点按 ANSI 标准 (14.38, 11.24) mm。

坐标约定（Tecan 毫米，Z-up）：
    X = 沿台面（板的长边）
    Y = 台面纵深（板的短边）
    Z = 高度
"""

from __future__ import annotations

import glob
import math
import os
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

try:                                        # 作为包导入（正常用法）
    from . import paths
except ImportError:                         # 直接 python core/labware.py 运行
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import paths                             # type: ignore

ROWS_8 = "ABCDEFGH"
ROWS_4 = "ABCD"
ROWS_16 = "ABCDEFGHIJKLMNOP"

# 组件模板目录（.xcmp）。优先级：旧变量 TECAN_XCMP_DIR → FLUENT_COMPONENTS
# （见 core/paths.py）→ Tecan 安装默认值。**允许不存在**：本模块只做 glob，
# 目录缺失时退化成"没有模板"，不会打断纯几何/语言层功能。
XCMP_DIR = (os.environ.get('TECAN_XCMP_DIR')
            or paths.components_db(must_exist=False))


@dataclass(frozen=True)
class Well:
    row: int          # 0-based
    col: int          # 0-based
    name: str
    dx: float         # 相对板原点的 mm
    dy: float
    capacity_ul: float


@dataclass(frozen=True)
class LabwareType:
    name: str
    kind: str                 # 'plate' | 'tips' | 'trough'
    rows: int
    cols: int
    pitch_x: float            # mm
    pitch_y: float
    a1_x: float               # A1 中心相对板原点的 mm
    a1_y: float
    width: float              # 外形 mm
    depth: float
    height: float
    capacity_ul: float
    max_volume_ul: float      # 安全上限（建议值，非孔容）
    tip_count: int = 0
    row_letters: str = ROWS_8

    # ---------- 孔位 ----------
    def well_names(self) -> List[str]:
        out = []
        for r in range(self.rows):
            for c in range(self.cols):
                out.append(f"{self.row_letters[r]}{c + 1}")
        return out

    def has_well(self, name: str) -> bool:
        return self.parse_well(name) is not None

    def parse_well(self, name: str) -> Tuple[int, int] | None:
        name = (name or "").strip().upper()
        if not name:
            return None
        letter = name[0]
        digits = name[1:]
        if letter not in self.row_letters or not digits.isdigit():
            return None
        r = self.row_letters.index(letter)
        c = int(digits) - 1
        if r >= self.rows or c < 0 or c >= self.cols:
            return None
        return (r, c)

    def well_xy(self, name: str) -> Tuple[float, float] | None:
        rc = self.parse_well(name)
        if rc is None:
            return None
        r, c = rc
        return (self.a1_x + c * self.pitch_x, self.a1_y + r * self.pitch_y)

    @property
    def well_count(self) -> int:
        return self.rows * self.cols


# ---------------- 目录 ----------------
# 尺寸来自 Tecan .xcmp 的 Dimension 字段；孔容/建议容量按常见规格
CATALOG: Dict[str, LabwareType] = {
    "96 Well Flat": LabwareType(
        name="96 Well Flat", kind="plate", rows=8, cols=12,
        pitch_x=9.0, pitch_y=9.0, a1_x=14.38, a1_y=11.24,
        width=127.76, depth=85.48, height=14.0,
        capacity_ul=360.0, max_volume_ul=300.0),
    "96 Well Skirted PCR": LabwareType(
        name="96 Well Skirted PCR", kind="plate", rows=8, cols=12,
        pitch_x=9.0, pitch_y=9.0, a1_x=14.38, a1_y=11.24,
        width=127.76, depth=85.48, height=16.0,
        capacity_ul=200.0, max_volume_ul=180.0),
    "96 Deep Well 2ml": LabwareType(
        name="96 Deep Well 2ml", kind="plate", rows=8, cols=12,
        pitch_x=9.0, pitch_y=9.0, a1_x=14.38, a1_y=11.24,
        width=127.76, depth=85.48, height=44.0,
        capacity_ul=2000.0, max_volume_ul=1800.0),
    "96 Deep Well 0.5ml": LabwareType(
        name="96 Deep Well 0.5ml", kind="plate", rows=8, cols=12,
        pitch_x=9.0, pitch_y=9.0, a1_x=14.38, a1_y=11.24,
        width=127.0, depth=85.0, height=15.0,
        capacity_ul=500.0, max_volume_ul=450.0),
    "384 Well": LabwareType(
        name="384 Well", kind="plate", rows=16, cols=24,
        pitch_x=4.5, pitch_y=4.5, a1_x=12.13, a1_y=8.99,
        width=127.76, depth=85.48, height=14.0,
        capacity_ul=120.0, max_volume_ul=100.0, row_letters=ROWS_16),
    "24 Well Flat": LabwareType(
        name="24 Well Flat", kind="plate", rows=4, cols=6,
        pitch_x=19.3, pitch_y=19.3, a1_x=18.0, a1_y=17.0,
        width=127.8, depth=85.5, height=14.0,
        capacity_ul=3400.0, max_volume_ul=3000.0, row_letters=ROWS_4),
    "FCA, 1000ul": LabwareType(
        name="FCA, 1000ul", kind="tips", rows=8, cols=12,
        pitch_x=9.0, pitch_y=9.0, a1_x=14.38, a1_y=11.24,
        width=128.0, depth=88.0, height=16.0,
        capacity_ul=0.0, max_volume_ul=1000.0, tip_count=96),
    "FCA, 200ul Filtered": LabwareType(
        name="FCA, 200ul Filtered", kind="tips", rows=8, cols=12,
        pitch_x=9.0, pitch_y=9.0, a1_x=14.38, a1_y=11.24,
        width=128.0, depth=88.0, height=16.0,
        capacity_ul=0.0, max_volume_ul=200.0, tip_count=96),
    "300ml SBS": LabwareType(
        name="300ml SBS", kind="trough", rows=1, cols=1,
        pitch_x=0.0, pitch_y=0.0, a1_x=0.0, a1_y=0.0,
        width=130.0, depth=92.0, height=43.0,
        capacity_ul=300000.0, max_volume_ul=250000.0, row_letters="A"),
    "FCA Thru Deck Waste Chute": LabwareType(
        name="FCA Thru Deck Waste Chute", kind="trough", rows=1, cols=1,
        pitch_x=0.0, pitch_y=0.0, a1_x=0.0, a1_y=0.0,
        width=32.0, depth=80.0, height=265.0,
        capacity_ul=0.0, max_volume_ul=0.0, row_letters="A"),
}

# 别名：.gwl 里常见的写法 -> 目录键
ALIASES = {
    "96 well flat": "96 Well Flat",
    "96 flat": "96 Well Flat",
    "96 well skirted pcr": "96 Well Skirted PCR",
    "96 pcr": "96 Well Skirted PCR",
    "96 deep well 2ml": "96 Deep Well 2ml",
    "96 deep well 0.5ml": "96 Deep Well 0.5ml",
    "384 well": "384 Well",
    "24 well flat": "24 Well Flat",
    "fca, 1000ul": "FCA, 1000ul",
    "fca 1000ul": "FCA, 1000ul",
    "fca, 200ul": "FCA, 200ul Filtered",
    "fca, 200ul filtered": "FCA, 200ul Filtered",
    "300ml sbs": "300ml SBS",
    "fca thru deck waste chute": "FCA Thru Deck Waste Chute",
}


def lookup(name: str) -> LabwareType | None:
    """型号名 -> LabwareType。

    顺序（**向后兼容优先**）：
      1) CATALOG 精确 / ALIASES / 前缀 / 别名包含 —— 与以前逐字相同，
         保证孔位数学（a1/pitch/rows/cols）不会因为下面的真实模板而静默变化；
      2) 真实组件模板（`.xcmp`）按名字解析 —— 只对**以前返回 None** 的名字生效。
    为什么不在第 1 步之前插真实模板：真实 `.xcmp` 的 `PositionOfFirstWell` 用
    **带符号** YSpacing（Row A 在 Y=74.24，Row H 在 Y=11.24），而本项目的
    `well_xy()` 一直按"最小 Y = 第 0 行"递增。直接换源会整体翻面所有孔位，
    `test_nl` / `wishlist` 的 A1:H1 语义与前端已消费的坐标都会变。真实模板里
    与 CATALOG 不冲突的部分（外形/孔数/孔距/腔体）由 `model_*` 系列函数提供，
    型号推断（`nl.catalogue_fit`）优先用它们。
    """
    if not name:
        return None
    if name in CATALOG:
        return CATALOG[name]
    key = name.strip().lower()
    if key in ALIASES:
        return CATALOG[ALIASES[key]]
    # 宽松匹配：取前缀
    for k, v in CATALOG.items():
        if key.startswith(k.lower()):
            return v
    for a, target in ALIASES.items():
        if a in key:
            return CATALOG[target]
    # ---- 兜底扩展：软件数据库里的真实组件模板（609 个 .xcmp） ----
    return lookup_xcmp(name)


def parse_well_list(s: str) -> List[str]:
    """'A1,B1,C1' -> ['A1','B1','C1']；也支持 'A1:H1' 这种区间。"""
    out: List[str] = []
    for part in (s or "").split(","):
        part = part.strip().upper()
        if not part:
            continue
        if "-" in part and part.count("-") == 1 and part[0].isalpha():
            part = part.replace("-", ":")
        if ":" in part:
            a, b = part.split(":", 1)
            a, b = a.strip(), b.strip()
            ok = (len(a) >= 2 and len(b) >= 2
                  and a[0].isalpha() and b[0].isalpha()
                  and a[1:].isdigit() and b[1:].isdigit())
            if ok:
                la, lb = a[0], b[0]
                da, db = int(a[1:]), int(b[1:])
                if la == lb:                      # A1:A12 -> 同一行的列区间
                    step = 1 if db >= da else -1
                    for c in range(da, db + step, step):
                        out.append(f"{la}{c}")
                    continue
                if da == db:                      # A1:H1 -> 同一列的 行区间
                    ia, ib = ROWS_16.index(la), ROWS_16.index(lb)
                    step = 1 if ib >= ia else -1
                    for c in range(ia, ib + step, step):
                        out.append(f"{ROWS_16[c]}{da}")
                    continue
                # 矩形区间（A1:H12）：按行列展开，行优先
                if la in ROWS_16 and lb in ROWS_16:
                    ia, ib = ROWS_16.index(la), ROWS_16.index(lb)
                    step_r = 1 if ib >= ia else -1
                    step_c = 1 if db >= da else -1
                    for r in range(ia, ib + step_r, step_r):
                        for c in range(da, db + step_c, step_c):
                            out.append(f"{ROWS_16[r]}{c}")
                    continue
        out.append(part)
    return out

# ======================================================================
# 真实孔几何：.xcmp 组件模板
# ======================================================================
# 孔网格不在 .xmsh 里，而是在组件模板 Components/<guid>.xcmp 的
# CarrierOrLabwareTemplate/Pipettable/Compartments/Cavity 下：
#   CavityDefinition/ShapeList/CavityShape   腔体形状（可多段叠加）
#   ZHeights{ZTravel,ZStart,ZDispense,ZMax,ZBottom}  插入/排液/孔底高度
#   Pipettable/PositionOfFirstWell + X/YNumberOfWells + X/YSpacing  孔阵列
# 96 Well Flat 实测：PositionOfFirstWell=(14.38, 74.24)、YSpacing=-9、
#   ZBottom=3.5、TruncatedCone(H=10.9, d0=6.58, d1=6.96)
# 注意 Row A 在**后排**（Y=74.24），Row H 在前排（Y=11.24）—— 以前按
# a1_y=11.24 递增排，孔名对得上但"第几排"的语义是反的。

_XCMP_CACHE: Dict[str, Optional[dict]] = {}


def _lname(tag: str) -> str:
    return tag.split('}')[-1]


def _kids(e, name: str) -> List:
    return [c for c in e if _lname(c.tag) == name]


def _kid(e, name: str):
    for c in e:
        if _lname(c.tag) == name:
            return c
    return None


def _text(e, name: str, default=None):
    if e is None:
        return default
    c = _kid(e, name)
    if c is None or c.text is None:
        return default
    return c.text.strip()


def _num(e, name: str, default=None):
    v = _text(e, name, None)
    if v is None or v == '':
        return default
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _xyz(e) -> Optional[dict]:
    """<d2p1:X>1</d2p1:X><d2p1:Y>2</d2p1:Y><d2p1:Z>3</d2p1:Z> -> {'x','y','z'}"""
    if e is None:
        return None
    return {'x': _num(e, 'X', 0.0), 'y': _num(e, 'Y', 0.0), 'z': _num(e, 'Z', 0.0)}


def _zv(e) -> Dict[str, float]:
    """ZHeights -> {'ZTravel':..., 'ZStart':..., 'ZDispense':..., 'ZMax':..., 'ZBottom':...}"""
    out: Dict[str, float] = {}
    for kv in e if e is not None else []:
        k = _text(kv, 'Key')
        v = _num(kv, 'Value')
        if k is not None and v is not None:
            out[k] = v
    return out


def _shape(e) -> Optional[dict]:
    """CavityShape -> {'type', 'height', ...}（字段名按实测的 6 种型别取）"""
    ty = ''
    for k, v in e.attrib.items():
        if _lname(k) == 'type':
            ty = v.split(':')[-1]
    h = _num(e, 'Height', 0.0) or 0.0
    d = {'type': ty or 'Unknown', 'height': h}
    if ty == 'TruncatedCone':
        d['d_bottom'] = _num(e, 'DiameterBottom', 0.0) or 0.0
        d['d_top'] = _num(e, 'DiameterTop', 0.0) or 0.0
    elif ty in ('Cylinder', 'PartialSphere'):
        d['diameter'] = _num(e, 'Diameter', 0.0) or 0.0
    elif ty in ('Cuboid', 'Trapezoid'):
        d['length'] = _num(e, 'Length', 0.0) or 0.0
        d['width_base'] = _num(e, 'WidthBase', _num(e, 'Width', 0.0)) or 0.0
        d['width_top'] = _num(e, 'WidthTop', d['width_base']) or 0.0
        if ty == 'Cuboid':
            d['width_base'] = d['width_top'] = _num(e, 'Width', d['width_base']) or 0.0
    elif ty == 'TruncatedPyramid':
        d['area_bottom'] = _num(e, 'AreaBottom', 0.0) or 0.0
        d['area_top'] = _num(e, 'AreaTop', d['area_bottom']) or 0.0
    elif ty == 'UserDefined':
        vt = _kid(e, 'VolumeTable')
        pts = []
        for it in vt if vt is not None else []:
            z = _num(it, 'Height', _num(it, 'Z', None))
            v = _num(it, 'Volume', None)
            if z is not None and v is not None:
                pts.append((z, v))
        d['volume_table'] = sorted(pts)
    return d


def xcmp_path(component_guid: str) -> str:
    return os.path.join(XCMP_DIR, ('%s.xcmp' % (component_guid or '')).lower())


def load_xcmp_geometry(component_guid: str, use_cache: bool = True) -> Optional[dict]:
    """读 `Components/<guid>.xcmp` 的真实孔几何；文件不存在返回 None（不猜）。

    返回
      {
        'guid', 'name', 'dimension': {x,y,z},
        'first_well': {x,y,z}, 'n_wells': {x,y}, 'spacing': {x,y},
        'cavities': [{'shapes': [...], 'z_heights': {...}, 'offset': {...}, 'tips_per_well': int}],
        'shapes': [...], 'z_heights': {...},          # = cavities[0] 的快捷方式
      }
    """
    gid = (component_guid or '').strip().lower()
    if not gid:
        return None
    if use_cache and gid in _XCMP_CACHE:
        return _XCMP_CACHE[gid]
    path = xcmp_path(gid)
    if not os.path.exists(path):
        _XCMP_CACHE[gid] = None
        return None
    try:
        root = ET.parse(path).getroot()
    except Exception:
        _XCMP_CACHE[gid] = None
        return None
    clt = None
    for e in root.iter():
        if _lname(e.tag) == 'CarrierOrLabwareTemplate':
            clt = e
            break
    if clt is None:
        _XCMP_CACHE[gid] = None
        return None
    geo = {
        'guid': gid,
        'path': path,
        'name': (_text(clt, 'Name') or ''),
        'functional_group': (_text(clt, 'FunctionalGroup') or ''),
        'dimension': _xyz(_kid(clt, 'Dimension')) or {},
        'first_well': None,
        'n_wells': {'x': 0, 'y': 0},
        'spacing': {'x': 0.0, 'y': 0.0},
        'cavities': [],
        'shapes': [],
        'z_heights': {},
    }
    pip = _kid(clt, 'Pipettable')
    # 孔板：Pipettable/PositionOfFirstWell + Compartments/Cavity
    # 枪头盒：Pipettable 是空壳，真实数据在**同级**的 PipettingTool 下
    #         （PositionOfFirstTool / XNumberOfTools / ZHeights）
    tool = _kid(pip, 'PipettingTool') if pip is not None else None
    if tool is None:
        tool = _kid(clt, 'PipettingTool')
    if pip is not None or tool is not None:
        first = _kid(pip, 'PositionOfFirstWell') if pip is not None else None
        if first is None and tool is not None:
            first = _kid(tool, 'PositionOfFirstTool')
        geo['first_well'] = _xyz(first)
        nx = _num(pip, 'XNumberOfWells', None)
        ny = _num(pip, 'YNumberOfWells', None)
        sx = _num(pip, 'XSpacing', None)
        sy = _num(pip, 'YSpacing', None)
        if tool is not None:
            if nx is None:
                nx = _num(tool, 'XNumberOfTools', None)
            if ny is None:
                ny = _num(tool, 'YNumberOfTools', None)
            if sx is None:
                sx = _num(tool, 'XSpacing', None)
            if sy is None:
                sy = _num(tool, 'YSpacing', None)
        geo['n_wells'] = {'x': int(nx or 0), 'y': int(ny or 0)}
        geo['spacing'] = {'x': sx or 0.0, 'y': sy or 0.0}
        comps = _kid(pip, 'Compartments') if pip is not None else None
        for cav in (_kids(comps, 'Cavity') if comps is not None else []):
            cd = _kid(cav, 'CavityDefinition')
            shapes = []
            sl = _kid(cd, 'ShapeList') if cd is not None else None
            for sh in (_kids(sl, 'CavityShape') if sl is not None else []):
                s = _shape(sh)
                if s:
                    shapes.append(s)
            geo['cavities'].append({
                'shapes': shapes,
                'z_heights': _zv(_kid(cav, 'ZHeights')),
                'offset': _xyz(_kid(cav, 'OffsetToMain')) or {'x': 0.0, 'y': 0.0, 'z': 0.0},
                'tips_per_well': int(_num(cav, 'TipsPerWell', 1) or 1),
            })
        if not geo['cavities']:
            # 枪头盒这类"没有腔体"的耗材：ZHeights 直接挂在 Pipettable（或 PipettingTool）下。
            # ZMax = 枪头插入深度（1000ul 盒 ZBottom=87 / ZMax=92.2），取头要用到它。
            zh = _zv(_kid(pip, 'ZHeights')) or (
                _zv(_kid(tool, 'ZHeights')) if tool is not None else {})
            if zh:
                geo['z_heights'] = zh
    if geo['cavities']:
        geo['shapes'] = geo['cavities'][0]['shapes']
        if geo['cavities'][0]['z_heights']:
            geo['z_heights'] = geo['cavities'][0]['z_heights']
    if use_cache:
        _XCMP_CACHE[gid] = geo
    return geo


# ---------------- 腔体体积数学 ----------------
def _shape_volume(s: dict, z: float) -> float:
    """单个腔体形状从底部算起、高 z 的容积（mm³ = µL）。0 <= z <= height。"""
    h = float(s.get('height') or 0.0)
    if z <= 0 or h <= 0:
        return 0.0
    z = min(z, h)
    ty = s.get('type')
    if ty == 'TruncatedCone':
        r0 = float(s.get('d_bottom') or 0.0) / 2.0
        r1 = float(s.get('d_top') or 0.0) / 2.0
        r = r0 + (r1 - r0) * z / h
        return math.pi / 3.0 * z * (r0 * r0 + r0 * r + r * r)
    if ty == 'Cylinder':
        r = float(s.get('diameter') or 0.0) / 2.0
        return math.pi * r * r * z
    if ty == 'PartialSphere':
        r = float(s.get('diameter') or 0.0) / 2.0
        if r <= 0:
            return 0.0
        if z <= r:
            return math.pi * z * z * (3.0 * r - z) / 3.0
        # 超过半球：整球减去顶部球缺
        full = 4.0 / 3.0 * math.pi * r ** 3
        t = max(0.0, 2.0 * r - z)
        return full - math.pi * t * t * (3.0 * r - t) / 3.0
    if ty == 'Cuboid':
        return float(s.get('length') or 0.0) * float(s.get('width_base') or 0.0) * z
    if ty == 'Trapezoid':
        L = float(s.get('length') or 0.0)
        wb = float(s.get('width_base') or 0.0)
        wt = float(s.get('width_top') or wb)
        w = wb + (wt - wb) * z / h
        return L * z * (wb + w) / 2.0
    if ty == 'TruncatedPyramid':
        a0 = float(s.get('area_bottom') or 0.0)
        a1 = float(s.get('area_top') or a0)
        sa = math.sqrt(max(a0, 0.0)) + (math.sqrt(max(a1, 0.0)) - math.sqrt(max(a0, 0.0))) * z / h
        a = sa * sa
        return z / 3.0 * (a0 + a + math.sqrt(max(a0, 0.0) * max(a, 0.0)))
    if ty == 'UserDefined':
        pts = s.get('volume_table') or []
        if not pts:
            return 0.0
        prev_z, prev_v = 0.0, 0.0
        for (pz, pv) in pts:
            if z <= pz:
                if pz <= prev_z:
                    return pv
                return prev_v + (pv - prev_v) * (z - prev_z) / (pz - prev_z)
            prev_z, prev_v = pz, pv
        return prev_v
    return 0.0


def cavity_volume_at_h(h: float, shapes: List[dict]) -> float:
    """液面高 h（mm，相对腔体底）-> 容积（µL）。支持多段腔体自下而上叠加。"""
    h = max(0.0, float(h or 0.0))
    total = 0.0
    for s in shapes or []:
        sh = float(s.get('height') or 0.0)
        if h <= 0 or sh <= 0:
            continue
        if h >= sh:
            total += _shape_volume(s, sh)
            h -= sh
        else:
            total += _shape_volume(s, h)
            break
    return total


def cavity_total_volume(shapes: List[dict]) -> float:
    return cavity_volume_at_h(sum(float(s.get('height') or 0.0) for s in shapes or []), shapes)


def height_for_volume(vol_ul: float, shapes: List[dict], fallback_area: float = 25.0,
                      max_depth: float = 12.0) -> float:
    """给定体积（µL = mm³）求液面高（mm，相对腔体底）。

    没有腔体形状时退回"体积 / 名义截面积"（fallback_area），并夹到 max_depth。
    有形状时二分法求逆，精度 1e-6 mm（远优于要求的 1e-4）。
    """
    v = max(0.0, float(vol_ul or 0.0))
    if v <= 0.0:
        return 0.0
    total_h = sum(float(s.get('height') or 0.0) for s in shapes or [])
    if not shapes or total_h <= 0.0:
        return round(min(float(max_depth or 0.0), v / max(float(fallback_area or 1.0), 1e-6)), 4)
    if cavity_volume_at_h(total_h, shapes) <= v:
        return round(total_h, 4)
    lo, hi = 0.0, total_h
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if cavity_volume_at_h(mid, shapes) < v:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-6:
            break
    return round(hi, 6)


def well_diam_from_shapes(shapes: List[dict]) -> float:
    """代表性孔口直径（mm）：取各段里最大的开口直径，供前端画孔内液柱。"""
    best = 0.0
    for s in shapes or []:
        ty = s.get('type')
        d = 0.0
        if ty == 'TruncatedCone':
            d = max(float(s.get('d_bottom') or 0.0), float(s.get('d_top') or 0.0))
        elif ty in ('Cylinder', 'PartialSphere'):
            d = float(s.get('diameter') or 0.0)
        elif ty == 'Cuboid':
            L = float(s.get('length') or 0.0)
            W = float(s.get('width_base') or 0.0)
            d = 2.0 * math.sqrt(max(L * W, 0.0) / math.pi)
        elif ty == 'Trapezoid':
            L = float(s.get('length') or 0.0)
            W = float(s.get('width_top') or s.get('width_base') or 0.0)
            d = 2.0 * math.sqrt(max(L * W, 0.0) / math.pi)
        elif ty == 'TruncatedPyramid':
            a = float(s.get('area_top') or s.get('area_bottom') or 0.0)
            d = 2.0 * math.sqrt(max(a, 0.0) / math.pi)
        best = max(best, d)
    return round(best, 4)


# ======================================================================
# 真实组件模板模型表：609 个 .xcmp -> {guid: model}
# ======================================================================
# 为什么要这一层：`CATALOG` 是手写的 11 条通用型号（96 Well Flat / 300ml SBS …），
# 台面上真正存在的 43 个耗材实例里有一半贴不上它（试管、清洗站、60ml 槽、废液槽…）。
# 而软件数据库里**每个组件模板都有自己的 Dimension / 孔阵列 / 腔体形状**，
# 这些是软件自己的数据，比手写目录可信。所以型号推断先查这一层，CATALOG 只做兜底。
#
# 约定（与 CATALOG / well_xy 一致，**不改孔位数学**）：
#   .xcmp 的 PositionOfFirstWell 配**带符号** YSpacing（96 孔板 Row A 在 Y=74.24、
#   Row H 在 Y=11.24）。本项目的 well_xy() = a1 + r*pitch（pitch 取正）且
#   "第 0 行在最小 Y"。所以这里把首孔换算到最小 Y：a1_y = first.y + (rows-1)*spacing_y。
#   这样真实模板与 CATALOG 的孔位**逐孔一致**，只是外形/容量/腔体用了真实数据。

_XCMP_MODELS: Optional[Dict[str, dict]] = None
_XCMP_NAME_INDEX: Optional[Dict[str, List[str]]] = None

KIND_BY_FG_KEYWORD = (
    ('diti', 'tips'),
    ('tip', 'tips'),
    ('wash and waste', 'trough'),
    ('trough', 'trough'),
)


def _model_name_key(name: str) -> str:
    """型号名归一化：'QC_96 Well Flat_2' -> '96wellflat'；'MCA96, 1000ul SBS' -> 'mca961000ulsbs'"""
    s = (name or '').strip().lower()
    for pre in ('qc_', 'qc ', 'qc'):
        if s.startswith(pre):
            s = s[len(pre):]
            break
    # 实例名尾部带副本序号：_2 / _1 / [003]
    while True:
        t = re.sub(r'(_\d+|\[\d+\])$', '', s)
        if t == s:
            break
        s = t
    return ''.join(ch for ch in s if ch.isalnum())


def _ul_token(name: str) -> float:
    m = re.search(r'(\d+)\s*ul', (name or '').lower())
    return float(m.group(1)) if m else 0.0


def _kind_from(fg: str, name: str, rows: int, cols: int,
               pitch_x: float, pitch_y: float) -> str:
    key = ((fg or '') + ' ' + (name or '')).lower()
    for tok, kind in KIND_BY_FG_KEYWORD:
        if tok in key:
            return kind
    if rows * cols >= 4 and pitch_x > 0 and pitch_y > 0:
        return 'plate'
    return 'trough'


def model_from_geo(guid: str, geo: dict) -> Optional[dict]:
    """load_xcmp_geometry() 的结果 -> 型号模型（外形 + 真实孔阵列 + 腔体）。"""
    if not geo:
        return None
    dim = geo.get('dimension') or {}
    w = float(dim.get('x') or 0.0)
    d = float(dim.get('y') or 0.0)
    h = float(dim.get('z') or 0.0)
    if max(w, d, h) <= 0:
        return None
    first = geo.get('first_well') or None
    n = geo.get('n_wells') or {}
    sp = geo.get('spacing') or {}
    nx = int(n.get('x') or 0)
    ny = int(n.get('y') or 0)
    sx = float(sp.get('x') or 0.0)
    sy = float(sp.get('y') or 0.0)
    rows = max(ny, 1)
    cols = max(nx, 1)
    pitch_x = abs(sx)
    pitch_y = abs(sy)
    if first is not None:
        # 首孔换算到"最小 Y / 最小 X"约定（见文件头注释）；spacing 带符号
        fx = float(first.get('x') or 0.0)
        fy = float(first.get('y') or 0.0)
        a1_x = fx + (cols - 1) * sx if sx < 0 else fx
        a1_y = fy + (rows - 1) * sy if sy < 0 else fy
    else:
        a1_x = a1_y = 0.0
    shapes = list(geo.get('shapes') or [])
    cap = cavity_total_volume(shapes) if shapes else 0.0
    fg = geo.get('functional_group') or ''
    name = geo.get('name') or ''
    kind = _kind_from(fg, name, rows, cols, pitch_x, pitch_y)
    vol = _ul_token(name)
    if kind == 'tips':
        max_vol = vol if vol > 0 else 0.0
        cap = 0.0
    else:
        max_vol = round(cap * 0.9, 1) if cap > 0 else (vol or 0.0)
    return dict(guid=geo.get('guid') or guid, name=name or (guid or ''),
                object_name=name, functional_group=fg, kind=kind,
                width=round(w, 3), depth=round(d, 3), height=round(h, 3),
                rows=rows, cols=cols, pitch_x=round(pitch_x, 4), pitch_y=round(pitch_y, 4),
                a1_x=round(a1_x, 4), a1_y=round(a1_y, 4),
                a1_y_raw=(round(float((first or {}).get('y') or 0.0), 4) if first else None),
                spacing_y_raw=sy, n_wells={'x': nx, 'y': ny},
                capacity_ul=round(cap, 3), max_volume_ul=round(max_vol, 3),
                shapes=shapes, z_heights=dict(geo.get('z_heights') or {}),
                tips_per_well=(geo['cavities'][0].get('tips_per_well') if geo.get('cavities') else None),
                n_cavities=len(geo.get('cavities') or []))


def xcmp_models(refresh: bool = False) -> Dict[str, dict]:
    """全库扫描 `.xcmp` -> {component_guid: model}（609 个约 1.5 s，进程内缓存）。"""
    global _XCMP_MODELS
    if _XCMP_MODELS is not None and not refresh:
        return _XCMP_MODELS
    out: Dict[str, dict] = {}
    for path in sorted(glob.glob(os.path.join(XCMP_DIR, '*.xcmp'))):
        gid = os.path.basename(path)[:-len('.xcmp')].lower()
        geo = load_xcmp_geometry(gid)
        m = model_from_geo(gid, geo) if geo else None
        if m:
            out[gid] = m
    _XCMP_MODELS = out
    return out


def _xcmp_name_index() -> Dict[str, List[str]]:
    global _XCMP_NAME_INDEX
    if _XCMP_NAME_INDEX is None:
        idx: Dict[str, List[str]] = {}
        for gid, m in xcmp_models().items():
            k = _model_name_key(m.get('name') or '')
            if k:
                idx.setdefault(k, []).append(gid)
        # 同名模板（不同工作区副本）按 guid 排序，保证每次解析结果一致（test_determinism）
        for k in idx:
            idx[k].sort()
        _XCMP_NAME_INDEX = idx
    return _XCMP_NAME_INDEX


def xcmp_models_for(name: str) -> List[dict]:
    """按型号名（归一化）取所有同名的真实模板；无则空列表。"""
    key = _model_name_key(name)
    if not key:
        return []
    models = xcmp_models()
    return [models[g] for g in _xcmp_name_index().get(key, []) if g in models]


def model_by_component(component_guid: str) -> Optional[dict]:
    gid = (component_guid or '').strip().lower()
    if not gid:
        return None
    m = xcmp_models().get(gid)
    if m:
        return m
    geo = load_xcmp_geometry(gid)
    return model_from_geo(gid, geo) if geo else None


def model_for_instance(inst: dict) -> Optional[dict]:
    """台面实例 -> 真实模板模型。先按 component_guid（唯一真值），再按名字。"""
    if not inst:
        return None
    m = model_by_component(inst.get('component_guid'))
    if m:
        return dict(m, match='component_guid')
    cands = xcmp_models_for(inst.get('name') or '')
    if not cands:
        return None
    size = [float(x or 0.0) for x in (inst.get('size') or [0, 0, 0])[:3]]
    while len(size) < 3:
        size.append(0.0)
    if len(cands) > 1 and max(size) > 0:
        # 同名多模板：取外形最接近的那个（实例 Dimension 来自它自己的 .xcmp）
        cands = sorted(cands, key=lambda c: sum(abs(size[i] - c[k]) / max(c[k], 1.0)
                                                for i, k in enumerate(('width', 'depth', 'height'))))
    return dict(cands[0], match='name')


def model_as_type(m: dict) -> LabwareType:
    """真实模板模型 -> LabwareType（供 stage/expand/validate 这些按型号取孔位的调用点用）。"""
    return LabwareType(
        name=m.get('name') or '', kind=m.get('kind') or 'plate',
        rows=int(m.get('rows') or 1), cols=int(m.get('cols') or 1),
        pitch_x=float(m.get('pitch_x') or 0.0), pitch_y=float(m.get('pitch_y') or 0.0),
        a1_x=float(m.get('a1_x') or 0.0), a1_y=float(m.get('a1_y') or 0.0),
        width=float(m.get('width') or 0.0), depth=float(m.get('depth') or 0.0),
        height=float(m.get('height') or 0.0),
        capacity_ul=float(m.get('capacity_ul') or 0.0),
        max_volume_ul=float(m.get('max_volume_ul') or 0.0),
        tip_count=(int(m.get('rows') or 1) * int(m.get('cols') or 1)
                   if m.get('kind') == 'tips' else 0),
        row_letters=(ROWS_16 if int(m.get('rows') or 1) > 8 else ROWS_8))


def lookup_xcmp(name: str) -> Optional[LabwareType]:
    """按名字在真实模板库里查型号（找不到返回 None，不猜）。"""
    cands = xcmp_models_for(name)
    if not cands:
        return None
    if len(cands) > 1:
        # 同名的多个模板：优先有腔体形状的那个（孔几何更完整）
        cands = sorted(cands, key=lambda c: (-len(c.get('shapes') or []), c.get('guid') or ''))
    return model_as_type(cands[0])


def model_grid(m: dict) -> str:
    """调试/体检用的网格描述：'8x12 @9/9 A1=(14.38,11.24)'"""
    if not m:
        return '-'
    return '%dx%d @%g/%g' % (int(m.get('rows') or 0), int(m.get('cols') or 0),
                             float(m.get('pitch_x') or 0.0), float(m.get('pitch_y') or 0.0))
