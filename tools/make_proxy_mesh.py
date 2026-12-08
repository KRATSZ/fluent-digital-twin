# -*- coding: utf-8 -*-
"""为一类"软件本体没有网格"的耗材生成**参数化替代几何（proxy）**。

## 为什么需要这个

`out/wt_full.json` 里三个 MCA96 枪头盒（`QC_MCA96 1000ul SBS` /
`QC_MCA96 200ul SBS` / `QC_MCA96 50ul Filtered SBS`）的 `mesh_guid` 是空的，
场景里**没有几何** —— 96 通道取/放枪头在画面上等于从空气里取。

## 为什么是 proxy 而不是"找到了正确的网格"

`.xcmp` 里写得很清楚：这三个组件模板的 `Payload/Reference` 只有
`WorktableConnector` 和 `WorktableTexture`（5 个面贴图 `1000ul DiTis_Top/
Right/Left/Front/Back`），**一个 `WorktableMesh` 都没有**；自定义数据里的
`TipMeshFile` 也是空串。也就是说软件自己画这三件时用的是"贴图盒子"，
数据库里根本不存在对应网格（`assets/meshes/_manifest.json` 的 317 件里也没有
127.76×85.5×106 的枪头盒；最接近的 `30054428_DitiBox` 是 131×86×94）。
所以只能给**参数化替代几何**，并且必须标明 `proxy: true`。

## 几何是怎么来的（全部取自 `.xcmp`，不手填尺寸）

  * 外形：`CarrierOrLabwareTemplate/Dimension`（127.76 × 85.5 × 106）
  * 枪头阵列：`PipettingTool/PositionOfFirstTool` + `XNumberOfTools`(12) /
    `YNumberOfTools`(8) + `XSpacing`(9) / `YSpacing`(-9) —— 与 `labware.load_xcmp_geometry`
    读出来的一致
  * 枪头长度：`core.stage.TIP_LEN_MM`（1000ul=95 / 200ul=51 / 50ul=51，同一份常量，
    动画里取头时的枪头模型也用它）
  * 座面高度：`ZHeights/ZBottom`（87 / 46 / 46）—— 托住枪头的隔板高度

## 输出

  * `assets/meshes/<component_guid>.bin` —— meshbin（magic 'MESH' + 顶点 + 索引），
    和 317 个真实网格同格式，渲染器/前端无需改。
  * `assets/meshes/_proxy.json` —— 注册表：哪个 component_guid 是 proxy、依据是什么。
    `core/worktable.py` 读它，把 mesh_guid 补上。
  * `out/proxy_meshes.json` —— 同一份信息的报告副本（给交接/前端看）。

用法:
    python tools/make_proxy_mesh.py                 # 按 out/wt_full.json 里缺几何的枪头盒生成
    python tools/make_proxy_mesh.py --check         # 只检查注册表与 bin 是否都在（CI 用）
"""
from __future__ import annotations

import argparse
import json
import math
import os
import struct
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))

from core import labware as lw, stage  # noqa: E402
import numpy as np  # noqa: E402

MESH_DIR = os.path.join(HERE, 'assets', 'meshes')
REGISTRY = os.path.join(MESH_DIR, '_proxy.json')
REPORT = os.path.join(HERE, 'out', 'proxy_meshes.json')
MAGIC = 0x4D455348

WALL = 1.5          # 外壳壁厚 mm（塑料盒）
FLOOR = 2.0         # 底板厚 mm
SEG = 8             # 枪头用的棱柱边数（8 边形，够看又省三角）


# ------------------------------------------------------------------ 基础体
def box(lo, hi, V, F):
    """轴向盒 -> 追加 8 顶点 / 12 三角"""
    x0, y0, z0 = lo
    x1, y1, z1 = hi
    b = len(V)
    V.extend([(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
              (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)])
    q = [(0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5),
         (2, 3, 7, 6), (3, 0, 4, 7)]
    for a, b2, c, d in q:
        F.extend([b + a, b + b2, b + c, b + a, b + c, b + d])


def frustum(cx, cy, z0, r0, z1, r1, V, F, seg=SEG):
    """竖直圆台（用 seg 边形近似）：枪头本体"""
    b = len(V)
    for z, r in ((z0, r0), (z1, r1)):
        for k in range(seg):
            a = 2.0 * math.pi * k / seg
            V.append((cx + r * math.cos(a), cy + r * math.sin(a), z))
    for k in range(seg):
        k2 = (k + 1) % seg
        F.extend([b + k, b + k2, b + seg + k2, b + k, b + seg + k2, b + seg + k])
    # 上下封口（扇形）
    for k in range(1, seg - 1):
        F.extend([b, b + k, b + k + 1])                       # 底面
        F.extend([b + seg, b + seg + k + 1, b + seg + k])     # 顶面


# ------------------------------------------------------------------ 盒体
def tip_box_mesh(m: dict, tip_len: float) -> tuple:
    """按 .xcmp 模型生成枪头盒 proxy：外壳（4 壁 + 底板）+ 托板 + 96 根枪头。"""
    W, D, H = m['width'], m['depth'], m['height']
    rows, cols = int(m['rows']), int(m['cols'])
    px, py = m['pitch_x'], m['pitch_y']
    fx = (m.get('a1_x') if m.get('a1_x') else m['width'] / 2.0)
    # a1_y 在 labware 里已换算成"最小 Y"；这里要还原 .xcmp 的原始首孔 Y（最远排）
    fy = m.get('a1_y_raw')
    if fy is None:
        fy = (m.get('a1_y') or m['depth'] / 2.0)
    sy = m.get('spacing_y_raw') or 0.0
    if sy == 0.0:
        sy = -py if rows > 1 else 0.0
    zb_shelf = float(m.get('z_heights', {}).get('ZBottom') or (H - 19.0))
    V, F = [], []
    w, f = WALL, FLOOR
    # 底板
    box((0, 0, 0), (W, D, f), V, F)
    # 四壁
    box((0, 0, f), (w, D, H), V, F)
    box((W - w, 0, f), (W, D, H), V, F)
    box((w, 0, f), (W - w, w, H), V, F)
    box((w, D - w, f), (W - w, D, H), V, F)
    # 托板（枪头座面）：留出孔位太复杂，这里做成一圈**边框**，中间留空给枪头看
    #   —— 一块实心板会把 96 根枪头全遮住，等于没画。
    if H - 2.0 > zb_shelf > f + 0.5:
        rim = 3.0
        box((w, w, zb_shelf - 1.2), (W - w, w + rim, zb_shelf), V, F)
        box((w, D - w - rim, zb_shelf - 1.2), (W - w, D - w, zb_shelf), V, F)
        box((w, w + rim, zb_shelf - 1.2), (w + rim, D - w - rim, zb_shelf), V, F)
        box((W - w - rim, w + rim, zb_shelf - 1.2), (W - w, D - w - rim, zb_shelf), V, F)
    # 枪头：尖端在下，帽口在上；长度取 TIP_LEN_MM，顶部与盒口齐平
    top = H
    bot = max(f + 0.5, top - float(tip_len))
    r_tip, r_mid, r_top = 1.1, 2.3, 4.3
    z_mid0 = bot + 0.55 * (top - bot)
    z_mid1 = bot + 0.80 * (top - bot)
    for r in range(rows):
        for c in range(cols):
            cx = fx + c * px
            cy = fy + r * sy
            frustum(cx, cy, bot, r_tip, z_mid0, r_mid, V, F)
            frustum(cx, cy, z_mid0, r_mid, z_mid1, r_mid, V, F)
            frustum(cx, cy, z_mid1, r_mid, top, r_top, V, F)
    return np.asarray(V, dtype=np.float32), np.asarray(F, dtype=np.uint32)


def write_bin(path: str, V, F) -> int:
    with open(path, 'wb') as fh:
        fh.write(struct.pack('<IIII', MAGIC, len(V), len(F), 0))
        fh.write(V.astype(np.float32).tobytes())
        fh.write(F.astype(np.uint32).tobytes())
    return os.path.getsize(path)


# ------------------------------------------------------------------ 选件/生成
def targets(tree_path: str) -> list:
    """缺几何、但 .xcmp 给了真实尺寸与枪头阵列的耗材（当前=三个 MCA96 枪头盒）。"""
    inst, _meta = stage.load_instances(tree_path)
    out = []
    for i in inst:
        if i.get('mesh_guid'):
            continue
        m = lw.model_for_instance(i)
        if not m:
            continue
        if m.get('kind') != 'tips':
            continue
        if not (int(m['rows']) > 1 and int(m['cols']) > 1):
            continue
        out.append((i, m))
    return out


def gen(tree_path='out/wt_full.json', check=False):
    if not os.path.isdir(MESH_DIR):
        os.makedirs(MESH_DIR, exist_ok=True)
    reg = {}
    if os.path.exists(REGISTRY):
        try:
            reg = json.load(open(REGISTRY, encoding='utf-8')).get('proxies') or {}
        except Exception:
            reg = {}
    rows = []
    for inst, m in targets(os.path.join(HERE, tree_path)):
        gid = (inst.get('component_guid') or '').lower()
        if not gid:
            continue
        tip_len = stage.tip_len_for(inst['name'])
        V, F = tip_box_mesh(m, tip_len)
        dst = os.path.join(MESH_DIR, gid + '.bin')
        entry = {
            'proxy': True,
            'reason': ('软件数据库里这件组件模板没有 WorktableMesh 引用（只有 '
                       'WorktableConnector + WorktableTexture 五个面贴图，TipMeshFile 为空），'
                       '所以场景里没有网格；这里按 .xcmp 的 Dimension + PipettingTool 的'
                       '枪头阵列生成参数化替代几何，尺寸与 .xcmp 完全一致'),
            'component_guid': gid,
            'component_name': inst['name'],
            'template_name': m.get('name'),
            'dimension': [m['width'], m['depth'], m['height']],
            'mesh_grid': {'rows': m['rows'], 'cols': m['cols'],
                          'pitch_x': m['pitch_x'], 'pitch_y': m['pitch_y'],
                          'first_tool': [m.get('a1_x'), m.get('a1_y_raw')],
                          'spacing_y_raw': m.get('spacing_y_raw')},
            'shelf_z': m.get('z_heights', {}).get('ZBottom'),
            'tip_len_mm': tip_len,
            'bin': os.path.basename(dst),
            'vertex_count': int(len(V)),
            'triangle_count': int(len(F) // 3),
            'evidence': {
                'xcmp': m.get('guid'),
                'reference_types': ['WorktableConnector', 'WorktableTexture'],
                'textures': '见 .xcmp TextureCollection（1000ul/200ul/50ul DiTis_{Top,Front,Back,Left,Right}）',
                'no_mesh_in_manifest': ('assets/meshes/_manifest.json 317 件里没有 '
                                        '127.76x85.5x106 的枪头盒'),
            },
        }
        if check:
            ok = os.path.exists(dst)
            rows.append(dict(entry, bin_present=ok))
            if not ok:
                print('!! 缺 proxy 网格 %s（跑 python tools/make_proxy_mesh.py）' % dst)
            continue
        nbytes = write_bin(dst, V, F)
        entry['bytes'] = nbytes
        reg[gid] = entry
        rows.append(dict(entry, bin_present=True))
        print('  proxy %-28s %-22s %sx%s  %d 顶点 / %d 三角 -> %s (%d B)'
              % (inst['name'], m.get('name'), m['rows'], m['cols'],
                 len(V), len(F) // 3, os.path.basename(dst), nbytes))
    if not check:
        json.dump({'generated_by': 'tools/make_proxy_mesh.py',
                   'note': ('proxy=true 的网格**不是**软件本体网格，是按 .xcmp 尺寸生成的'
                            '参数化替代几何；前端会当普通网格渲染，尺寸与 .xcmp 一致'),
                   'proxies': reg},
                  open(REGISTRY, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        os.makedirs(os.path.dirname(REPORT), exist_ok=True)
        json.dump({'count': len(rows), 'proxies': rows},
                  open(REPORT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print('  注册表 -> %s' % REGISTRY)
        print('  报告   -> %s' % REPORT)
    else:
        print('  --check：%d 件 proxy，全部命中 = %s'
              % (len(rows), all(r['bin_present'] for r in rows)))
    return 0 if all(r['bin_present'] for r in rows) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tree', default='out/wt_full.json')
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()
    print('proxy 几何生成（MCA96 枪头盒：软件本体无网格 -> 按 .xcmp 参数化）')
    return gen(a.tree, a.check)


if __name__ == '__main__':
    sys.exit(main())
