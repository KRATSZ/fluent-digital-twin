# -*- coding: utf-8 -*-
"""x3d -> viewer 用的 .bin（MAGIC|nv|nf|0|float32 pos|uint32 idx）。

    python tools\x3d2bin.py --x3d "<...>\Myrius1080.x3d" --out web\shell\Myrius1080.bin
    python tools\x3d2bin.py --all-shells        # 顺手把 LiHa 护罩也导出来

`--all-shells` 的源目录来自环境变量 FLUENT_CID_META（默认值见 core/paths.py）。

只处理这些件用到的节点：Transform / Shape / IndexedFaceSet / Coordinate / Group / Inline（DEF/USE）。
输出与 `core/meshbin.py` 同格式，viewer.html 的 loadBin 直接能读。
"""
from __future__ import annotations
import argparse, os, struct, sys
import numpy as np
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
from core import paths  # noqa: E402

MAGIC = 0x4D455348


def sn(t):
    return t.split('}')[-1]


def rot(axis, th):
    ax = np.array(axis, float)
    n = np.linalg.norm(ax)
    if n == 0:
        return np.eye(3)
    ax /= n
    c, s = np.cos(th), np.sin(th)
    K = np.array([[0, -ax[2], ax[1]], [ax[2], 0, -ax[0]], [-ax[1], ax[0], 0]])
    return np.eye(3) + s * K + (1 - c) * (K @ K)


def mat_of(el):
    tr = [float(x) for x in (el.get('translation') or '0 0 0').replace(',', ' ').split()]
    sc = [float(x) for x in (el.get('scale') or '1 1 1').replace(',', ' ').split()]
    R = np.eye(3)
    ro = el.get('rotation')
    if ro:
        v = [float(x) for x in ro.replace(',', ' ').split()]
        R = rot(v[:3], v[3])
    M = np.eye(4)
    M[:3, :3] = R @ np.diag(sc)
    M[:3, 3] = tr
    return M


def convert(x3d, out, scale=1000.0):
    root = ET.parse(x3d).getroot()
    defs = {}
    for el in root.iter():
        d = el.get('DEF')
        if d:
            defs[d] = el
    V, F, base = [], [], 0

    def walk(el, M):
        nonlocal base
        t = sn(el.tag)
        M2 = M @ mat_of(el) if t == 'Transform' else M
        if t == 'Shape':
            coord = faces = None
            for sub in el.iter():
                if sn(sub.tag) == 'Coordinate' and coord is None:
                    coord = sub
                if sn(sub.tag) == 'IndexedFaceSet' and faces is None:
                    faces = sub
            if coord is not None and coord.get('USE'):
                coord = defs.get(coord.get('USE'))
            if faces is not None and faces.get('USE'):
                faces = defs.get(faces.get('USE'))
            if coord is not None and coord.get('point') and faces is not None:
                pts = np.array([float(x) for x in coord.get('point').replace(',', ' ').split()]).reshape(-1, 3)
                pts = (M2[:3, :3] @ pts.T).T + M2[:3, 3]
                tris, cur = [], []
                for k in [int(x) for x in (faces.get('coordIndex') or '').replace(',', ' ').split()]:
                    if k < 0:
                        for j in range(1, len(cur) - 1):
                            tris.append([cur[0], cur[j], cur[j + 1]])
                        cur = []
                    else:
                        cur.append(k)
                if tris:
                    V.append(pts)
                    F.append(np.array(tris, np.int64) + base)
                    base += len(pts)
            return
        for c in el:
            walk(c, M2)

    walk(root, np.eye(4))
    if not V:
        raise SystemExit('没有几何: %s' % x3d)
    P = np.vstack(V) * scale
    T = np.vstack(F)
    os.makedirs(os.path.dirname(out) or '.', exist_ok=True)
    with open(out, 'wb') as f:
        f.write(struct.pack('<IIII', MAGIC, len(P), T.size, 0))
        f.write(P.astype(np.float32).tobytes())
        f.write(T.astype(np.uint32).tobytes())
    print('%-34s %6d 顶点 %6d 三角形  %6.1f KB  bbox %.0f x %.0f x %.0f mm'
          % (os.path.basename(out), len(P), len(T), os.path.getsize(out) / 1024,
             np.ptp(P[:, 0]), np.ptp(P[:, 1]), np.ptp(P[:, 2])))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--x3d', default='')
    ap.add_argument('--out', default=r'web\shell\Myrius1080.bin')
    ap.add_argument('--all-shells', action='store_true')
    a = ap.parse_args()
    if a.all_shells:
        meta = paths.cid_meta_dir()
        jobs = [(os.path.join(meta, 'Instrument', 'Myrius1080.x3d'), r'web\shell\Myrius1080.bin'),
                (os.path.join(meta, 'Liha', 'LiHaVx_Shield.x3d'), r'web\shell\LiHaVx_Shield.bin')]
        for x, o in jobs:
            if os.path.exists(x):
                convert(x, o)
        return 0
    if not a.x3d:
        raise SystemExit('要么 --x3d，要么 --all-shells')
    convert(a.x3d, a.out)
    return 0


if __name__ == '__main__':
    sys.exit(main())
