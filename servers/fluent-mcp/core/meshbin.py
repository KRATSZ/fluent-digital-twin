"""网格格式转换：OBJ -> 紧凑二进制（Three.js 可直接喂 BufferGeometry）。

OBJ 是文本，一个顶点一行，同样几何体积是二进制的 3~4 倍。
转换后输出：
    <name>.bin   头部 16 字节: [u32 vertexCount][u32 indexCount][u32 0][u32 0]
                 随后: vertexCount * 3 * float32 位置
                 随后: indexCount  * uint32 索引
    <name>.json  元数据（bounds / 来源 / 计数）
"""

from __future__ import annotations

import json
import os
import struct
from typing import Dict, List, Optional, Tuple

import numpy as np

MAGIC = 0x4D455348  # 'MESH'


def read_obj(path: str) -> Tuple[np.ndarray, np.ndarray]:
    """读 OBJ，返回 (positions float32 N×3, indices uint32 M)。"""
    verts: List[Tuple[float, float, float]] = []
    tris: List[int] = []
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith("v "):
                p = line.split()
                if len(p) >= 4:
                    verts.append((float(p[1]), float(p[2]), float(p[3])))
            elif line.startswith("f "):
                p = line.split()[1:]
                idx = []
                for tok in p:
                    idx.append(int(tok.split("/")[0]) - 1)
                for k in range(1, len(idx) - 1):
                    tris.extend((idx[0], idx[k], idx[k + 1]))
    V = np.array(verts, dtype=np.float32)
    F = np.array(tris, dtype=np.uint32)
    return V, F


def write_bin(dst: str, V: np.ndarray, F: np.ndarray) -> int:
    os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
    header = struct.pack("<IIII", MAGIC, len(V), len(F), 0)
    with open(dst, "wb") as fh:
        fh.write(header)
        fh.write(V.astype(np.float32).tobytes())
        fh.write(F.astype(np.uint32).tobytes())
    return os.path.getsize(dst)


def convert_mesh(obj_path: str, out_dir: str, name: str,
                 to_mm: bool = True) -> Optional[Dict]:
    """把单个 OBJ 转成 bin + json，返回元数据。

    Tecan 的网格单位不统一：有的用米（96 孔板 0.127），有的用毫米（板架 124.8）。
    to_mm=True 时统一归一到毫米（最大边长 < 5 判定为米，乘 1000）。
    """
    if not os.path.exists(obj_path):
        return None
    V, F = read_obj(obj_path)
    if len(V) == 0 or len(F) < 3:
        return None
    unit = "mm"
    if to_mm:
        ext = float((V.max(axis=0) - V.min(axis=0)).max())
        if ext < 5.0:
            V = V * 1000.0
            unit = "m->mm"
    bin_path = os.path.join(out_dir, name + ".bin")
    size = write_bin(bin_path, V, F)
    lo = V.min(axis=0).tolist()
    hi = V.max(axis=0).tolist()
    meta = {
        "name": name,
        "bin": name + ".bin",
        "source": os.path.basename(obj_path),
        "unit": unit,
        "vertex_count": int(len(V)),
        "index_count": int(len(F)),
        "triangle_count": int(len(F) // 3),
        "bounds_min": [round(x, 3) for x in lo],
        "bounds_max": [round(x, 3) for x in hi],
        "size": [round(hi[i] - lo[i], 3) for i in range(3)],
        "bytes": size,
    }
    with open(os.path.join(out_dir, name + ".json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=1)
    return meta


def convert_many(mapping: Dict[str, str], out_dir: str, verbose: bool = True) -> Dict[str, Dict]:
    """mapping: {逻辑名: obj 路径} -> 转换并返回元数据字典。"""
    out: Dict[str, Dict] = {}
    for name, obj in mapping.items():
        m = convert_mesh(obj, out_dir, name)
        if m is None:
            if verbose:
                print(f"  跳过 {name}（{obj} 不可用）")
            continue
        out[name] = m
        if verbose:
            print(f"  {name:<18} {m['vertex_count']:>7} 顶点 {m['triangle_count']:>7} 面 "
                  f"{m['bytes'] / 1024:>8.1f} KB  尺寸 {m['size']}")
    return out


# ---------------- 演示用的一次性脚本 ----------------
# 这一段只服务于"从原始 OBJ 重新生成 assets/meshes_bin"的开发流程，仓库运行时
# 没有任何代码调用它。源目录是**开发期临时目录**，没有默认值：
#   * 设置了 MESH_CLEAN_DIR 且目录存在 -> 按下面的 pick 表转换
#   * 没设置 / 目录不存在              -> 一行中文提示 + 非 0 退出（不打堆栈）
if __name__ == "__main__":
    try:                                    # 作为包导入 / 直接运行两种方式都支持
        from . import paths
    except ImportError:
        import paths                        # type: ignore

    src = paths.mesh_clean_dir(must_exist=True)
    dst = os.path.join(paths.repo_root(), "assets", "meshes_bin")
    os.makedirs(dst, exist_ok=True)
    # 演示：转换几个关键网格
    pick = {
        "plate96": "8e908924",
        "tips200": "7c50137c",
        "trough250": "dd3f5049",
        "hotel4": "af4712d0",
        "deckplate": "bb11560a",
    }
    mapping = {}
    for name, prefix in pick.items():
        for f in os.listdir(src):
            if f.startswith(prefix) and f.endswith(".obj"):
                mapping[name] = os.path.join(src, f)
                break
    print("转换网格 ->", dst)
    metas = convert_many(mapping, dst)
    total = sum(m["bytes"] for m in metas.values())
    print(f"合计 {len(metas)} 个，{total / 1024 / 1024:.2f} MB")

