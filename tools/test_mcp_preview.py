# -*- coding: utf-8 -*-
"""MCP 场景工具的回归：必须走新管线（stage + scene_from_tree），不能再退回旧播放器。

判据：tool_preview 返回 ok=True，帧数 > 0，且产出 timeline/scene 两个文件，
timeline 里有 frames/events/moves 三个键（旧格式没有 moves）。
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
sys.path.insert(0, HERE)

import mcp_server as M  # noqa: E402

PROTO = {
    'name': 'mcp_probe',
    'labware': [{'label': 'QC_96 Well Flat', 'ltype': '96 Well Flat', 'slot': 1},
                {'label': 'QC_96 Well Flat_2', 'ltype': '96 Well Flat', 'slot': 2}],
    'steps': [{'op': 'get_tips', 'labware': 'QC_96 Well Flat'},
              {'op': 'aspirate', 'labware': 'QC_96 Well Flat', 'wells': 'A1', 'volume_ul': 50},
              {'op': 'dispense', 'labware': 'QC_96 Well Flat_2', 'wells': 'A1', 'volume_ul': 50},
              {'op': 'drop_tips'}],
}


def main():
    r = M.tool_preview({'force': True, 'protocol': PROTO})
    ok = bool(r.get('ok'))
    print('ok        :', ok)
    print('frames    :', r.get('frames'), ' events:', r.get('events'), ' arm:', r.get('arm'))
    if not ok:
        print('error     :', str(r.get('error'))[:300])
        print('log       :', str(r.get('log'))[:300])
        return 1
    tl_path = r['timeline_path']
    sc_path = r['scene_path']
    for p in (tl_path, sc_path):
        if not os.path.exists(p):
            print('!! 缺少文件', p)
            ok = False
    tl = json.load(open(tl_path, encoding='utf-8'))
    need = all(k in tl for k in ('frames', 'events', 'moves'))
    print('timeline  : frames=%d events=%d moves=%d (keys ok=%s)'
          % (len(tl['frames']), len(tl['events']), len(tl.get('moves') or []), need))
    sc = json.load(open(sc_path, encoding='utf-8'))
    print('scene     : nodes=%d meshes=%d' % (len(sc['nodes']), len(sc['meshes'])))
    ok = ok and need and len(tl['frames']) > 0 and len(sc['nodes']) > 0

    # HTTP 服务（server.py）的 refresh() 也必须走新管线
    sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
    import server as SV
    from core import ir
    SV.refresh(ir.Protocol.from_dict(PROTO), 'regression')
    tl2 = SV.STATE['scene']
    sp2 = SV.STATE['scene_path']
    ok2 = bool(tl2) and ('moves' in tl2) and len(tl2['frames']) > 0 and os.path.exists(sp2)
    print('server    : ok=%s frames=%s scene=%s'
          % (bool(tl2), len(tl2['frames']) if tl2 else 0, os.path.basename(sp2) if sp2 else '-'))
    ok = ok and ok2
    print('verdict   :', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
