# -*- coding: utf-8 -*-
"""一句话 -> 全部产物：IR + .gwl（两套方言）+ 时间轴 + 3D 场景 + 校验报告。

比 nl2gwl / nl2anim 多做的事只有一件：**一次跑完并给一张汇总表**，
省得用户记"先跑这个再跑那个"。所有实际逻辑都在 core/ 里，这里只编排。

    python tools/one_shot.py "从 QC_96 Well Flat 取 100 µL 到 QC_96 Well Flat_2 的 A1:H1，8 通道"
    python tools/one_shot.py "…" --rack-map "QC_96 Well Flat=8,QC_96 Well Flat_2=10"
    python tools/one_shot.py "…" --tag demo      # 产物前缀

产物（默认在 out/ 下）：
    ir_<tag>.json        协议 IR（可改，再喂给 protocol2anim.py）
    <tag>.gwl            名字+孔序号方言（默认）
    <tag>_index.gwl      索引+孔名方言（给了 --rack-map 才生成）
    timeline_<tag>.json  时间轴（帧/事件/搬板）
    scene_<tag>.json     3D 场景（台面 + 三臂）
"""
from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
sys.path.insert(0, HERE)

from core import expand, nl, validate, worklist  # noqa: E402

DECK = os.path.join(HERE, 'out', 'wt_full.json')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('text')
    ap.add_argument('--deck', default=DECK)
    ap.add_argument('--out-dir', default=os.path.join(HERE, 'out'))
    ap.add_argument('--tag', default='oneshot')
    ap.add_argument('--rack-map', default='', help='给了就额外生成索引方言（名字=索引，逗号分隔）')
    ap.add_argument('--no-anim', action='store_true', help='只出 gwl，不生成动画')
    ap.add_argument('--xscr', action='store_true',
                    help='额外生成 .xscr 脚本（可在软件里打开并 Load Worklist）')

    ap.add_argument('--liha-x', type=float, default=277.5)  # 实测
    ap.add_argument('--cga-x', type=float, default=940.5)   # 实测
    a = ap.parse_args()

    os.makedirs(a.out_dir, exist_ok=True)
    print('=' * 92)
    print('输入 : %s' % a.text)

    # 1) 语言
    if not os.path.exists(a.deck):
        print('缺台面树 %s（先跑 tools/run_all.py）' % a.deck)
        return 2
    inst = nl.deck_names(a.deck)
    rep = nl.parse(a.text, inst)
    if not rep['operations']:
        print('没能解析出操作：%s' % rep['unparsed'])
        return 2
    for n in rep.get('notes') or []:
        print('提示 : %s' % n)
    # 把"理解成了什么"摊开给用户看：哪些是原话给的，哪些是默认值
    def eff(val, default):
        """显示**实际会用**的值；只有真的是"默认值"才标 ←默认。"""
        if val in (None, '', []):
            return ('%s  ←默认' % default) if default is not None else '—（缺！）'
        if isinstance(val, bool):
            return '是' if val else '否'
        return str(val)
    print('理解 : 源=%s  目标=%s' % (eff(rep.get('source'), None), eff(rep.get('dest'), None)))
    print('       体积=%s  孔位=%s  通道=%s  换枪头=%s'
          % (eff(rep.get('volume_ul'), None),
             eff(rep.get('wells'), 'A1'),
             eff(rep.get('channels'), 8),
             eff(rep.get('change_tips'), '是')))
    print('操作 : %s' % [o['op'] for o in rep['operations']])

    # 2) 绑定 + 展开 + 校验
    proto, spec = nl.build_protocol(rep, inst)
    try:
        proto = expand.expand(proto, spec)
    except Exception as ex:
        print('展开失败：%s' % ex)
        return 2
    vr = validate.validate(proto)
    errs = [i for i in vr.issues if i.level == 'error']
    print('校验 : %s（%d 步，%d 错误 / %d 警告）'
          % ('通过' if vr.ok else '不通过', len(proto.steps), len(errs),
             len([i for i in vr.issues if i.level == 'warning'])))
    for i in errs[:5]:
        print('   ✗ %s %s' % (i.code, i.message[:88]))
    if not vr.ok:
        print('校验没过就不往下走了（可用 nl2anim/nl2gwl 单独调试）')
        return 1

    # 3) 产物
    ir_path = os.path.join(a.out_dir, 'ir_%s.json' % a.tag)
    with open(ir_path, 'w', encoding='utf-8') as fh:
        json.dump({'protocol': proto.to_dict(), 'report': rep}, fh, ensure_ascii=False, indent=1)
    gwl = os.path.join(a.out_dir, a.tag + '.gwl')
    worklist.write_file(proto, gwl)
    recs, meta = worklist.parse_file(gwl)
    n_act = sum(1 for r in recs if r.kind in ('A', 'D'))
    if n_act == 0:
        # 只有注释行的 .gwl 是废文件（混匀/洗针/搬板这类 Script 级动作）
        os.remove(gwl)
        gwl = None
        print('gwl  : 未生成 —— 本协议没有 pipetting 记录（只有 Script 级动作），动画照常')
    else:
        print('gwl  : %s（%d 条动作记录 %s）' % (os.path.basename(gwl), n_act, meta))

    idx_gwl = None
    if a.rack_map and gwl:
        from tools import gwl_dialect
        rack = gwl_dialect.parse_map(a.rack_map)
        lines, unknown, _m = gwl_dialect.convert(gwl, rack)
        idx_gwl = os.path.join(a.out_dir, a.tag + '_index.gwl')
        with open(idx_gwl, 'w', encoding='utf-8', newline='\n') as fh:
            fh.write('\n'.join(lines) + '\n')
        print('gwl(索引): %s（%d 行%s）'
              % (os.path.basename(idx_gwl), len(lines),
                 '，未给索引：%s' % sorted(unknown) if unknown else ''))

    # 3.5) 脚本
    if a.xscr and gwl:
        import subprocess as _sp
        xscr = os.path.join(a.out_dir, a.tag + '.xscr')
        r = _sp.run([sys.executable, os.path.join(HERE, 'tools', 'make_xscr.py'), gwl,
                     '--name', 'LabscriptAI ' + a.tag, '--deck', a.deck,
                     '--out', xscr],
                    cwd=HERE, capture_output=True, text=True, encoding='utf-8', errors='replace')
        if r.returncode == 0:
            print('xscr : %s（工作区跟台面走）' % os.path.basename(xscr))

        else:
            print('xscr : 生成失败 %s' % (r.stderr or '')[-160:])
        # 三件产物一致性（耗材在台面上 / 工作区一致 / 引用对得上）
        import subprocess as _sp3
        r3 = _sp3.run([sys.executable, os.path.join(HERE, 'tools', 'check_artifacts.py'),
                       gwl, xscr, '--deck', a.deck, '--ir', ir_path], cwd=HERE,
                      capture_output=True, text=True, encoding='utf-8', errors='replace')
        print('一致性: %s' % ('通过' if r3.returncode == 0 else
                              '不通过 -> ' + (r3.stdout or '').strip().splitlines()[-1]))

    # 3.6) 通道数 >8 时，工作单表达不了（TipMask 只到 128）-> 额外生成设备直连脚本
    from core import worklist as _wl
    over = _wl.over_channel_steps(proto)
    if over:
        import subprocess as _sp4
        dev = os.path.join(a.out_dir, a.tag + '.dev.xscr')
        r4 = _sp4.run([sys.executable, os.path.join(HERE, 'tools', 'make_xscr_devices.py'),
                       ir_path, dev], cwd=HERE, capture_output=True, text=True,
                      encoding='utf-8', errors='replace')
        if r4.returncode == 0:
            print('xscr(设备): %s —— 步骤 %s 通道数 >8，工作单表达不了，改用 Mca384* 语句'
                  % (os.path.basename(dev), ','.join(str(i) for i in over[:4])))
        else:
            print('xscr(设备): 生成失败 %s' % (r4.stderr or '')[-140:])

    # 4) 动画
    if not a.no_anim:
        from core import pipeline
        tl, info = pipeline.run(proto, a.out_dir, tree=a.deck, tag=a.tag,
                                liha_x=a.liha_x, cga_x=a.cga_x)
        if tl is None:
            print('动画失败：%s' % info)
            return 2
        print('动画 : %d 帧 / %d 事件 / 搬板 %d 件，臂=%s'
              % (len(tl['frames']), len(tl['events']), len(tl.get('moves') or []),
                 (tl.get('meta') or {}).get('arm')))
        print('场景 : %s' % os.path.basename(info))
        # 把脚本里的工作台相机写进场景，浏览器打开即软件视角（场景是上一步才生成的，所以放这里）
        if a.xscr and os.path.exists(info):
            import subprocess as _sp2
            r2 = _sp2.run([sys.executable, os.path.join(HERE, 'tools', 'scene_camera.py'),
                           info, '--from-xscr', os.path.join(a.out_dir, a.tag + '.xscr')],
                          cwd=HERE, capture_output=True, text=True, encoding='utf-8', errors='replace')
            if r2.returncode == 0:
                print('视角 : 已套用脚本里的工作台相机（vPos/vLook/vUp）')

    # 5) 自验收：语法 + 产物清单
    if gwl:
        import subprocess as _sp5
        r5 = _sp5.run([sys.executable, os.path.join(HERE, 'tools', 'check_gwl_grammar.py'), gwl],
                      cwd=HERE, capture_output=True, text=True, encoding='utf-8', errors='replace')
        first = [l for l in (r5.stdout or '').splitlines() if l.startswith('语法')]
        print('语法 : %s' % (first[0] if first else ('不通过 -> ' + (r5.stdout or '')[-90:])))

    files = []
    for name in (a.tag + '.gwl', a.tag + '_index.gwl', a.tag + '.xscr', a.tag + '.dev.xscr',
                 'timeline_%s.json' % a.tag, 'scene_%s.json' % a.tag, 'ir_%s.json' % a.tag):
        fp = os.path.join(a.out_dir, name)
        if os.path.exists(fp):
            files.append((name, os.path.getsize(fp)))
    if files:
        print('产物 : %d 个文件，共 %.1f MB' % (len(files), sum(sz for _n, sz in files) / 1048576.0))
        for name, sz in files:
            print('        %-24s %8.1f KB' % (name, sz / 1024.0))

    print('-' * 92)
    print('下一步：python tools\\serve_web.py 然后打开')
    print('   http://127.0.0.1:8791/web/viewer.html?scene=../out/scene_%s.json'
          '&timeline=../out/timeline_%s.json' % (a.tag, a.tag))
    return 0


if __name__ == '__main__':
    sys.exit(main())
