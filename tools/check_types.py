# -*- coding: utf-8 -*-
"""型号判定体检：台面上每个耗材实例，按外形贴合到目录型号，打印残差。

为什么要做这个：FluentControl 的孔板**孔网格不在文件数据里**（`.xcmp` 只有一个"整板孔位站点"，
`.xsit` 是盖子站点，`.xlqc` 是液体类别没有 Pitch/Rows）。所以型号只能靠"台面声明的外形 vs
型号的真实外形"去贴合。这个脚本把每一步的残差打出来，贴不上就明确报 no-fit。

第 39 轮起候选池分成两层（见 docs/39_model_fidelity.md）：
  1) `labware.xcmp_models()` —— 软件数据库里 609 个真实组件模板（own/name/outline 三种匹配）；
  2) `labware.CATALOG` —— 手写 11 条通用型号，兜底（.gwl 里的型号串仍用它，输出契约不变）。
所以每行有两列型号：
  * `判定型号` = `nl.catalogue_fit()` 选出的型号（下游校验/输出用的串）；
  * `真实模板` = `labware.model_for_instance()` 直接给出的 .xcmp 模板名 + 真实孔阵列。
两列都对得上，才算"这个实例的型号是软件数据库里有据可查的"。

用法: python tools/check_types.py [out/wt_full.json]
"""
from __future__ import annotations

import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
sys.path.insert(0, HERE)

from core import labware as lw, nl, stage  # noqa: E402

LIMIT = 0.12


def main(tree='out/wt_full.json'):
    if not os.path.exists(os.path.join(HERE, tree)):
        print('找不到装配树文件：%s' % os.path.join(HERE, tree))
        print('先跑 python tools\\run_all.py 生成 out/wt_full.json，'
              '或用参数指定：python tools\\check_types.py out/wt_full.json')
        return 2
    inst, _meta = stage.load_instances(os.path.join(HERE, tree))
    inst = [i for i in inst]
    rows, ok, n_xcmp = [], 0, 0
    for i in inst:
        fg = (i.get('functional_group') or '')
        if not fg.startswith('Labware.'):
            continue                      # 只看耗材，载架/侧墙/运输车不在型号判定范围
        own = lw.model_for_instance(i)
        if own:
            tpl = '%s %s' % (own.get('name'), lw.model_grid(own))
            if own.get('n_cavities'):
                tpl += ' cav%d' % own['n_cavities']
        else:
            tpl = '-'
        fits = nl.catalogue_fit(i)
        if not fits:
            rows.append((i['name'], i['size'], '-', '-', tpl, 9.9, 'no catalogue', 'no catalogue'))
            continue
        r, name, why = fits[0]
        src = ('xcmp' if why.startswith('xcmp') else 'catalog')
        n_xcmp += 1 if src == 'xcmp' else 0
        t = lw.lookup(name)
        grid = '%dx%d @%g/%g' % (t.rows, t.cols, t.pitch_x, t.pitch_y) if t else '-'
        good = r <= LIMIT
        ok += 1 if good else 0
        rows.append((i['name'], i['size'], '%s %s' % (name, grid), why, tpl, r,
                     'ok' if good else 'NO-FIT', src))
    rows.sort(key=lambda r: -r[5])
    print('%-38s %-24s %-26s %-22s %-24s %-7s %s'
          % ('instance', 'size (mm)', '判定型号 / grid', '判定依据', '真实模板(.xcmp) / grid',
             'resid', 'verdict'))
    print('-' * 160)
    for name, size, typ, why, tpl, r, verdict, _src in rows:
        print('%-38s %-24s %-26s %-22s %-24s %-7.3f %s'
              % ((name or '')[:38], str([round(x, 1) for x in size]),
                 typ[:26], (why or '')[:22], (tpl or '')[:24], r, verdict))
    print('-' * 160)
    if not rows:
        # 空树/读错文件时不能"通过"：一条都没量到
        print('  !! 台面上没有任何耗材实例（空树或读错文件），判失败')
        return 1
    n_same = sum(1 for r in rows
                 if r[4] != '-' and r[2] != '-' and r[4].split(' ')[0] in r[2])
    print('%d/%d 贴合（残差 <= %.2f）；其中 %d 条由 .xcmp 真实模板判定、%d 条退回 CATALOG；'
          '%d 条判定型号与 .xcmp 模板名一致'
          % (ok, len(rows), LIMIT, n_xcmp, len(rows) - n_xcmp, n_same))
    print('注：实例 Dimension 本身取自它自己那份 .xcmp（own 匹配残差必然是 0），'
          '所以残差 0 的含义是"与软件模板同源数据自洽"，不是独立测量；'
          '有信息量的是"真实模板"列与"判定型号"列是否指向同一个型号。')
    # 这是体检指标，不是通过/失败门禁：目录扩充前不贴合的项本来就存在
    json.dump([dict(name=r[0], size=r[1], type=r[2], why=r[3], template=r[4],
                    resid=r[5], verdict=r[6], source=r[7]) for r in rows],
              open(os.path.join(HERE, 'out', 'types_check.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
    return 0


if __name__ == '__main__':
    import argparse

    _ap = argparse.ArgumentParser(
        description='耗材型号判定体检（.xcmp 真实模板优先，其次 CATALOG）。这是体检指标，不是门禁。')
    _ap.add_argument('tree', nargs='?', default='out/wt_full.json',
                     help='装配树 JSON（默认 out/wt_full.json）')
    sys.exit(main(_ap.parse_args().tree))
