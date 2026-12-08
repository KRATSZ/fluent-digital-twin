# -*- coding: utf-8 -*-
"""自然语言模板库：列出 / 渲染 / 一键跑成 .gwl 与轨迹。

    python tools/nl_template.py list
    python tools/nl_template.py show serial_dilution
    python tools/nl_template.py run serial_dilution --set vol=50 --set levels=4 \\
           --deck out/wt_full.json --out out/tpl.gwl
    python tools/nl_template.py lint            # 所有模板必须能解析+展开+校验

模板 = 一句带占位符的中文；渲染后交给 core/nl.py，和手写句子走同一条链。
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

LIB = os.path.join(HERE, 'templates', 'nl_library.json')
DECK = os.path.join(HERE, 'out', 'wt_full.json')


def load():
    return json.load(open(LIB, encoding='utf-8'))['templates']


def render(tpl, overrides):
    params = dict(tpl.get('params') or {})
    params.update(overrides)
    try:
        text = tpl['text'].format(**params)
    except KeyError as ex:
        raise SystemExit('模板 %s 缺少参数 %s' % (tpl['id'], ex))
    return text, params


def compile_text(text, deck=DECK, out_gwl=None):
    inst = nl.deck_names(deck)
    rep = nl.parse(text, inst)
    if not rep['operations']:
        return None, rep, 'no operation: %s' % rep['unparsed']
    proto, spec = nl.build_protocol(rep, inst)
    try:
        proto = expand.expand(proto, spec)
    except Exception as ex:
        return None, rep, 'expand: %s' % ex
    vr = validate.validate(proto)
    if not vr.ok:
        return proto, rep, 'validate: %s' % [i.message for i in vr.issues if i.level == 'error'][:2]
    if out_gwl:
        worklist.write_file(proto, out_gwl)
    return proto, rep, None


def cmd_list(_a):
    for t in load():
        print('%-22s %s' % (t['id'], t['name']))
        print('   %s' % t['text'])
        print('   参数: %s' % json.dumps(t.get('params') or {}, ensure_ascii=False))
    return 0


def cmd_show(a):
    for t in load():
        if t['id'] == a.id:
            text, params = render(t, {})
            print('id      : %s (%s)' % (t['id'], t['name']))
            print('说明    : %s' % t.get('说明', ''))
            print('模板    : %s' % t['text'])
            print('渲染    : %s' % text)
            print('参数    : %s' % json.dumps(params, ensure_ascii=False))
            return 0
    print('没有这个模板：%s' % a.id)
    return 2


def cmd_run(a):
    over = {}
    for kv in (a.set or []):
        if '=' not in kv:
            raise SystemExit('--set 要写成 key=value：%r' % kv)
        k, v = kv.split('=', 1)
        try:
            v = int(v)
        except ValueError:
            pass
        over[k.strip()] = v
    for t in load():
        if t['id'] == a.id:
            text, params = render(t, over)
            print('模板 : %s' % t['id'])
            print('句子 : %s' % text)
            proto, rep, err = compile_text(text, a.deck, a.out)
            if err:
                print('失败 : %s' % err)
                return 2
            print('操作 : %s' % [o['op'] for o in rep['operations']])
            print('步骤 : %d' % len(proto.steps))
            print('gwl  : %s' % a.out)
            return 0
    print('没有这个模板：%s' % a.id)
    return 2


def cmd_lint(_a):
    inst = nl.deck_names(DECK)
    bad = 0
    print('%-22s %-6s %-26s %s' % ('template', 'verdict', 'ops', 'detail'))
    print('-' * 96)
    for t in load():
        text, params = render(t, {})
        proto, rep, err = compile_text(text, DECK)
        ops = [o['op'] for o in rep.get('operations', [])]
        expect = t.get('expect')
        ok = (err is None) and (expect in ops)
        bad += 0 if ok else 1
        print('%-22s %-6s %-26s %s' % (t['id'], 'PASS' if ok else 'FAIL', ','.join(ops) or '-',
                                       err or ('%d 步' % len(proto.steps))))
    print('-' * 96)
    print('%d/%d 模板可编译' % (len(load()) - bad, len(load())))
    return 0 if bad == 0 else 1


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)

    p = sub.add_parser('list'); p.set_defaults(func=cmd_list)
    p = sub.add_parser('show'); p.add_argument('id'); p.set_defaults(func=cmd_show)
    p = sub.add_parser('run'); p.add_argument('id'); p.add_argument('--set', action='append')
    p.add_argument('--deck', default=DECK)
    p.add_argument('--out', default=os.path.join(HERE, 'out', 'tpl.gwl'))
    p.set_defaults(func=cmd_run)
    p = sub.add_parser('lint'); p.set_defaults(func=cmd_lint)

    a = ap.parse_args()
    return a.func(a)


if __name__ == '__main__':
    sys.exit(main())
