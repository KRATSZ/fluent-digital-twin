# -*- coding: utf-8 -*-
"""临时探针：读 Grippers\\*.x3d 的 GripPosition 与 bbox 描述，判定 CenterOffset 的语义。

只读，不写任何文件（输出到 stdout）。
"""
import glob
import os
import re

DIR = r'C:\Program Files (x86)\Common Files\Tecan\Core\Recent\Data\meta\Grippers'


def grab(tag, s):
    m = re.search(r'<%s>([^<]*)</%s>' % (tag, tag), s)
    return m.group(1).strip() if m else None


rows = []
for p in sorted(glob.glob(os.path.join(DIR, '*.x3d'))):
    s = open(p, encoding='utf-8', errors='replace').read()
    boxes = re.findall(r'bboxSize="([^"]+)"\s+bboxCenter="([^"]+)"', s)
    zmin = None
    ymin = ymax = None
    for sz, ct in boxes:
        S = [float(x) for x in sz.split()]
        C = [float(x) for x in ct.split()]
        lo_z = C[2] - S[2] / 2.0
        zmin = lo_z if zmin is None else min(zmin, lo_z)
        y0, y1 = C[1] - S[1] / 2.0, C[1] + S[1] / 2.0
        ymin = y0 if ymin is None else min(ymin, y0)
        ymax = y1 if ymax is None else max(ymax, y1)
    co = grab('CenterOffset', s)
    zo = grab('ZOffset', s)
    so = grab('SpreadOffset', s)
    rows.append((os.path.basename(p), co, zo, so,
                 None if zmin is None else round(zmin * 1000, 2),
                 None if ymin is None else (round(ymin * 1000, 1), round(ymax * 1000, 1))))

print('%-28s %-12s %-10s %-8s %-14s %s'
      % ('file', 'CenterOffset', 'ZOffset', 'Spread', 'lowest_box_z_mm', 'finger_y_span_mm'))
for r in rows:
    print('%-28s %-12s %-10s %-8s %-14s %s' % r)

print()
print('相关性检查（CenterOffset 是否是"指片在 Y 方向的偏心量"）：')
for name, co, zo, so, zmin, yspan in rows:
    if co is None or yspan is None:
        continue
    c = float(co) * 1000.0
    # 候选 1：指片组的 Y 中心（=|ymin+ymax|/2 或最大 |y|）
    cand1 = max(abs(yspan[0]), abs(yspan[1]))
    cand2 = abs(yspan[0] + yspan[1]) / 2.0
    cand3 = abs(yspan[0])
    print('%-28s Center=%8.2f   max|y|=%8.2f (%+7.2f)   |y_ctr|=%8.2f (%+7.2f)   |y_min|=%8.2f (%+7.2f)'
          % (name, c, cand1, c - cand1, cand2, c - cand2, cand3, c - cand3))
