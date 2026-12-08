# -*- coding: utf-8 -*-
"""一站式入口的冒烟回归：一句话必须能产出 gwl + 时间轴 + 场景，且校验/文件一致。"""
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
TAG = '_smoke_oneshot'


def main():
    ok = True
    text = '源板每孔 300 µL，从 QC_96 Well Flat 取 100 µL 到 QC_96 Well Flat_2 的 A1:H1，8 通道'
    r = subprocess.run([PY, os.path.join(HERE, 'tools', 'one_shot.py'), text,
                        '--tag', TAG, '--rack-map', 'QC_96 Well Flat=8,QC_96 Well Flat_2=10'],
                       cwd=HERE, capture_output=True, text=True, encoding='utf-8', errors='replace')
    out = (r.stdout or '') + (r.stderr or '')
    print(out.strip()[:600])
    if r.returncode != 0:
        print('!! one_shot 退出码 %d' % r.returncode)
        return 1
    need = {'ir_%s.json' % TAG: None, TAG + '.gwl': None, TAG + '_index.gwl': None,
            'timeline_%s.json' % TAG: None, 'scene_%s.json' % TAG: None}
    for name in need:
        p = os.path.join(HERE, 'out', name)
        need[name] = os.path.exists(p)
        print('%-26s %s' % (name, 'OK' if need[name] else 'MISSING'))
        ok = ok and need[name]
    if need['timeline_%s.json' % TAG]:
        tl = json.load(open(os.path.join(HERE, 'out', 'timeline_%s.json' % TAG), encoding='utf-8'))
        good = len(tl['frames']) > 0 and 'moves' in tl
        print('timeline frames=%d events=%d moves=%d' % (len(tl['frames']), len(tl['events']),
                                                        len(tl.get('moves') or [])))
        ok = ok and good
    # one_shot 写的 ir_*.json 是 {protocol, report}，必须能被 protocol2anim 直接吃
    ir_path = os.path.join(HERE, 'out', 'ir_%s.json' % TAG)
    if os.path.exists(ir_path):
        r2 = subprocess.run([sys.executable, os.path.join(HERE, 'tools', 'protocol2anim.py'),
                             ir_path, '--tag', '_smoke_p2a'],
                            cwd=HERE, capture_output=True, text=True, encoding='utf-8', errors='replace')
        m = re.search(r'steps\s*:\s*(\d+)', r2.stdout or '')
        steps = int(m.group(1)) if m else 0
        good = steps > 0
        print('ir -> protocol2anim 复用: steps=%d %s' % (steps, 'OK' if good else 'FAIL'))
        ok = ok and good

    if need[TAG + '_index.gwl']:
        first = open(os.path.join(HERE, 'out', TAG + '_index.gwl'), encoding='utf-8').readline().strip()
        good = first.startswith('A;8;;;') or first.startswith('D;')
        print('index gwl 首行: %s' % first)
        ok = ok and good
    print('verdict: %s' % ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
