# -*- coding: utf-8 -*-
"""一句话 -> .gwl -> 轨迹 -> 浏览器场景（端到端，一条命令）。

链路
  text ─core/nl.py→ operations ─core/expand.py→ Protocol(原语)
       ─core/worklist.py→ .gwl ─worklist.to_protocol→ Protocol(回读校验)
       ─core/stage.py→ timeline.json ─→ web/viewer.html?timeline=...

用法
  python tools/nl2anim.py "从 QC_96 Well Flat 取 100 µL 到 QC_96 Well Flat_2 的 A1:H1，8 通道，每次换枪头" \
      --deck out/wt_full.json --gwl out/nl_anim.gwl --timeline out/timeline_nl.json \
      --scene out/scene_nl.json
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
sys.path.insert(0, HERE)

from core import expand, labware as lw, nl, stage, validate, worklist  # noqa: E402


ARM_SCENE = os.path.join(HERE, 'out', 'sc_arm_yup.json')
# 三臂：同一龙门坐标系，只有 X 不同（实测 Y/Z 范围几乎一致，见 docs/15）
ARMS = {
    'mca96': os.path.join(HERE, 'out', 'sc_arm_yup.json'),      # 96 通道
    'liha':  os.path.join(HERE, 'out', 'sc_liha.json'),         # FCA 8 通道
    'cga':   os.path.join(HERE, 'out', 'sc_cga.json'),          # 夹爪
}
ARM_BY_CHANNELS = {1: 'liha', 8: 'liha', 96: 'mca96'}
HIDE_DEFAULT = 'Front Wall,Production Cart,Plexiglas'


def sh(cmd):
    r = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True, encoding='utf-8',
                       errors='replace')
    if r.returncode != 0:
        print('  !! %s' % ' '.join(cmd[:3]))
        print((r.stdout or '')[-600:])
        print((r.stderr or '')[-600:])
    return r.returncode == 0


def pick_arm(channels):
    return ARM_BY_CHANNELS.get(int(channels or 8), 'liha')


DEFAULT_CAMERA_XSCR = os.path.join(HERE, 'tests', 'fixtures', 'refs',
                                   'vendor_script_loadworklist.xscr')


def build_scene(deck_tree, out_scene, hide=HIDE_DEFAULT, x0=0.0, arms=None, animate='mca96',
                software_camera=True):
    """台面场景 + 手臂场景合成一份（手臂节点 label 前缀 arm_，供查看器单独平移）"""
    deck_json = os.path.join(HERE, 'out', 'scene_nl_deck.json')
    ok = sh([sys.executable, os.path.join(HERE, 'tools', 'scene_from_tree.py'),
             deck_tree, deck_json, '--hide', hide])
    if not ok:
        raise SystemExit('scene_from_tree failed')
    deck = json.load(open(deck_json, encoding='utf-8'))
    arms = arms or {'mca96': x0}
    for key, x in arms.items():
        path = ARMS.get(key)
        if not path or not os.path.exists(path):
            continue
        arm = json.load(open(path, encoding='utf-8'))
        for k, v in arm['meshes'].items():
            deck['meshes']['arm_%s_%s' % (key, k)] = v
        for n in arm['nodes']:
            n = dict(n)
            n['mesh'] = 'arm_%s_%s' % (key, n['mesh'])
            # 手臂各部件本来就带 x3d 的真实材质色（0.9 亮灰 / 0.2 深色 / 0.57-0.67 蓝灰）。
            # 以前这里把**非活动臂**整体压暗到 0.72，等于篡改原厂材质；现在原样保留，
            # 哪条臂在动由时间轴帧里的 arm 字段表达（viewer 自己高亮）。
            n['label'] = 'arm_%s_%s' % (key, (n.get('label') or ''))
            n['arm_key'] = key
            n['arm_x0'] = float(x)
            # 语义轴信息（axis / channel / sub_axis / axis_path）随节点原样带过去
            deck['nodes'].append(n)
    deck['meta']['arms'] = {k: float(v) for k, v in arms.items()}
    deck['meta']['animate_arm'] = animate
    deck.setdefault('meta', {})['generator'] = 'nl2anim'
    deck['meta']['hidden_for_view'] = [h for h in hide.split(',') if h]
    deck['meta']['arm_rest_x'] = x0
    deck['meta']['arm_axis'] = 'asis'
    deck['meta']['arm_anchors'] = stage.all_arm_anchors(
        {k: ARMS.get(k) for k in ('mca96', 'liha', 'cga')})
    # 默认就用**软件里存的那个机位**（.xscr 的 vPos/vLook/vUp）：
    # 打开浏览器看到的就是软件里的视角，而不是我自动取景猜的一个角度
    if software_camera and os.path.exists(DEFAULT_CAMERA_XSCR):
        try:
            sys.path.insert(0, os.path.join(HERE, 'tools'))
            import scene_camera as _sc
            cam = _sc.read_camera(DEFAULT_CAMERA_XSCR)
            if cam:
                deck['meta']['camera'] = cam
        except Exception:
            pass
    json.dump(deck, open(out_scene, 'w', encoding='utf-8'), ensure_ascii=False)
    return deck


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('text')
    ap.add_argument('--deck', default=os.path.join(HERE, 'out', 'wt_full.json'))
    ap.add_argument('--gwl', default=os.path.join(HERE, 'out', 'nl_anim.gwl'))
    ap.add_argument('--timeline', default=os.path.join(HERE, 'out', 'timeline_nl.json'))
    ap.add_argument('--scene', default=os.path.join(HERE, 'out', 'scene_nl.json'))
    ap.add_argument('--clearance', type=float, default=60.0)
    ap.add_argument('--dip', type=float, default=15.0)
    ap.add_argument('--hide', default=HIDE_DEFAULT)
    ap.add_argument('--arm', default='', choices=['', 'mca96', 'liha', 'cga'],
                    help='哪条臂执行本协议；留空=按通道数自动选（8/1 通道->liha，96->mca96）')
    ap.add_argument('--liha-x', type=float, default=277.5)  # 实测 FCA:1 归零静止 X
    ap.add_argument('--cga-x', type=float, default=940.5)  # 实测 RGA:1 归零静止 X
    ap.add_argument('--x0', type=float, default=557.3,   # 实测 MCA384:1 归零静止 X
                    help='手臂静姿态沿 X 的安装落位（未定标时保持 0）')
    ap.add_argument('--motion-n-max', default='',
                    help='每段运动的帧数上限：默认不设上限（帧数=真机梯形曲线的帧数，'
                         '任何一帧任何一轴都不会超过 v_max）；传数字则按该上限压缩'
                         '（动画变短、但某段会比真机快，被压过的段一律写进 '
                         'timeline.motion_clips[]，tools/check_animation.py 的速度门禁会 FAIL）')
    a = ap.parse_args()
    if a.motion_n_max:                     # 不传就用 core/stage.py 的默认值（90，来源标 default）
        stage.set_motion_n_max(a.motion_n_max)

    print('=' * 78)
    print('1) 语言  ', a.text)
    inst = nl.deck_names(a.deck)
    rep = nl.parse(a.text, inst)
    print('   ops=%d  volume=%s µL  channels=%s  wells=%s  change_tips=%s'
          % (len(rep['operations']), rep['volume_ul'], rep['channels'], rep['wells'],
             rep['change_tips']))
    for u in rep['unparsed']:
        print('   UNPARSED: %s' % u)
    if not rep['operations']:
        print('   -> 没有可执行操作，停止')
        return 2

    print('=' * 78)
    print('2) 绑定 + 展开')
    proto, spec = nl.build_protocol(rep, inst)
    proto = expand.expand(proto, spec)
    print('   labware=%d  tip_box=%r  waste=%r'
          % (len(proto.labware), spec.get('tip_box'), spec.get('waste')))
    print('   steps=%d' % len(proto.steps))
    vr = validate.validate(proto)
    nerr = sum(1 for i in vr.issues if i.level == 'error')
    print('   validate: ok=%s errors=%d warnings=%d'
          % (vr.ok, nerr, sum(1 for i in vr.issues if i.level == 'warning')))
    for i in vr.issues[:4]:
        print('     [%s] %s %s' % (i.level, i.code, i.message[:80]))

    print('=' * 78)
    print('3) 写 .gwl 并回读')
    info = worklist.write_file(proto, a.gwl)
    print('   %s  %s' % (a.gwl, info))
    back = worklist.to_protocol(a.gwl, name='roundtrip')
    back.meta = dict(proto.meta or {})   # .gwl 不携带 meta（初始液量/注释），回读后补回
    # .gwl 是逐孔记录，回读步数天然 ≠ 原语步数；要比语义
    def counts(p):
        c = {}
        for s in p.steps:
            c[s.op] = c.get(s.op, 0) + 1
        return c
    def well_count(p, op):
        n = 0
        for st in p.steps:
            if st.op == op:
                n += max(1, len(lw.parse_well_list(st.wells)))
        return n

    got, want_src = counts(back), counts(proto)
    want_asp, want_disp = well_count(proto, 'aspirate'), well_count(proto, 'dispense')
    tipmasks = sorted({r.tip_mask for r in worklist.parse_file(a.gwl)[0] if r.tip_mask})
    ok = (got.get('aspirate', 0) == want_asp and got.get('dispense', 0) == want_disp
          and got.get('drop_tips', 0) == 1)
    print('   round-trip: %s  (原语 %s)' % (got, want_src))
    print('   GWL 里取枪头是隐含的（首个 A 记录的 tipmask=%s），所以回读没有 get_tips 记录'
          % (','.join(tipmasks) or '—'))
    print('   round-trip 语义: %s (aspirate %d/%d, dispense %d/%d)'
          % ('OK' if ok else 'MISMATCH', got.get('aspirate', 0), want_asp,
             got.get('dispense', 0), want_disp))

    print('=' * 78)
    print('4) 轨迹')
    # 动画用**完整 IR**（含 mix/wash/move 这些写不进 .gwl 的 Script 级动作）；
    # .gwl 的回读只用于格式对账。
    table, unmatched = stage.bind(proto, inst)
    arm_key = a.arm or pick_arm(rep.get('channels'))
    arm_scene = ARMS.get(arm_key) or ARM_SCENE
    anchor, nhead = stage.head_anchor(arm_scene)
    anchors = stage.all_arm_anchors(ARMS)
    # build_with_meta：帧/事件/搬板 + 每个耗材的真实孔几何 + 逐次吸排/取放头明细
    # instances 传进去：wash 要用它去台面上找**清洗站**（不能落到废液槽）
    built = stage.build_with_meta(proto, table, a.clearance, a.dip, instances=inst)
    frames, events, moves = built['frames'], built['events'], built['moves']
    bad = [f for f in frames if not (0 <= f['tx'] <= stage.DECK_W and 0 <= f['ty'] <= stage.DECK_D)]
    tl = {'meta': {'generator': 'tools/nl2anim.py', 'animation_source': 'ir', 'text': a.text,
                   'gwl': os.path.basename(a.gwl), 'deck': os.path.basename(a.deck),
                   'arm_axis': 'asis', 'arm_executes': arm_key},
          'fps': stage.FPS, 'anchor': anchor, 'anchors': anchors, 'x0': a.x0,
          'frames': frames, 'events': events, 'moves': moves,
          'bindings': table,
          'labware_meta': built['labware_meta'],
          'liquid_ops': built['liquid_ops'],
          'tip_ops': built['tip_ops'],
          # 真机运动参数（system.config 的驱动 MaxSpeed/MaxAcceleration + 出处）：
          # 每帧的 v/a 就是按这套参数出的梯形速度曲线
          'motion_params': built.get('motion_params') or {},
          # 被帧数上限压过的运动段：逐段 (f0,f1,arm,from,to,理论帧数,实际帧数,倍率)。
          # 画面里"某段突然变快"必须能从这份表里查出来，不许静默。
          'motion_clips': built.get('motion_clips') or [],
          # 三臂调度结果：X 先后顺序 / 各自停泊位 / 过渡帧数 / 全程最小 X 净空
          'arm_dispatch': built.get('arm_dispatch') or {},
          'arm_conflict': built.get('arm_conflict') or [],
          'report': {'steps': len(proto.steps), 'gwl_steps': len(back.steps), 'frames': len(frames),
                     'bound': len(table), 'unmatched': unmatched,
                     'head_parts': nhead, 'out_of_envelope': len(bad),
                     'liquid_ops': len(built['liquid_ops']), 'tip_ops': len(built['tip_ops']),
                     'moves': len(moves), 'motion_clips': len(built.get('motion_clips') or []),
                     'arm_order': (built.get('arm_dispatch') or {}).get('order'),
                     'arm_gap_min': (built.get('arm_dispatch') or {}).get('gap_min'),
                     # 换臂避让：延长了多少帧 / 用了几个窗口（并发避让，见 docs/40）
                     'arm_extend_frames': (built.get('arm_dispatch') or {}).get('extend_frames'),
                     'arm_windows': len((built.get('arm_dispatch') or {}).get('windows') or []),
                     'arm_v_bad': len((built.get('arm_dispatch') or {}).get('v_bad') or []),
                     'arm_conflict': built.get('arm_conflict') or [],
                     'tip_box': spec.get('tip_box')}}
    json.dump(tl, open(a.timeline, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('   arm=%s anchor=%s (%d parts)  X0=%s%s'
          % (arm_key, anchor, nhead, a.x0, '' if a.x0 else '  ← 未定标，静姿态按模型原点'))
    print('   anchors（三臂静姿态锚点，asis）: %s' % anchors)
    print('   frames=%d events=%d 越界=%d -> %s'
          % (len(frames), len(events), len(bad), a.timeline))
    print('   labware_meta=%d  liquid_ops=%d  tip_ops=%d  moves=%d'
          % (len(built['labware_meta']), len(built['liquid_ops']), len(built['tip_ops']),
             len(moves)))
    for nm, m in list(built['labware_meta'].items())[:6]:
        print('     %-30s 孔底 z=%-7s 深=%-6s 面径=%-5s 首孔=(%s,%s) row_dir=%s (%s)'
              % (nm[:30], m['z_bottom'], m['well_depth'], m['well_diam'],
                 m['a1_x'], m['a1_y'], m['row_dir'], m['geometry_source']))
    if a.x0:
        # 静姿态整体平移：不动物体，只把 armRoot 的初始位置写进场景元数据
        tl['arm_rest_x'] = a.x0
    for k, v in table.items():
        print('   %-16s -> %-34s %s' % (k, v['name'][:34], v['matched_by']))

    print('=' * 78)
    print('5) 场景')
    arms = {'mca96': float(a.x0), 'liha': float(a.liha_x), 'cga': float(a.cga_x)}
    sc = build_scene(a.deck, a.scene, a.hide, a.x0, arms=arms, animate=arm_key)
    print('   执行的臂: %s（按通道数 %s 选；三臂 X0=%s）'
          % (arm_key, rep.get('channels'), arms))
    print('   nodes=%d meshes=%d -> %s' % (len(sc['nodes']), len(sc['meshes']), a.scene))
    print('=' * 78)
    print('浏览器：python tools\\serve_web.py')
    print('       http://127.0.0.1:8791/web/viewer.html?scene=../%s&timeline=../%s'
          % (os.path.relpath(a.scene, HERE).replace(os.sep, '/'),
             os.path.relpath(a.timeline, HERE).replace(os.sep, '/')))
    return 0


if __name__ == '__main__':
    sys.exit(main())
