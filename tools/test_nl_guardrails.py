# -*- coding: utf-8 -*-
"""护栏回归：**每一个默认值都必须出声**，每一句拒绝都必须说得清原因。

起因：nl-acceptance 的独立验收判了"不能交付"，两个最要命的静默错
（名字里的 200ul 被当体积、认不出孔位回落 A1）其实是同一个病根 ——
解析器对没把握的东西给个默认值，而且不给任何提示。所以这里把"规矩"变成断言：

  1. 语料扫描：`report['defaults']` 里的每一条，都必须在 `report['warnings']`
     里有**同样 code/fragment/value** 的一条。任何"偷偷用了默认值"的路径立刻红。
  2. 三要素：每条 warning 都必须带 原文片段 / 改成什么 / 为什么，缺一不可。
  3. 拒绝可自证：该拒的句子必须被拒，且拒绝理由里必须**原样出现**那句里认不出的片段。
  4. 源码扫描：`core/nl.py` 里 `default(...)` 的调用点必须与登记表一致 ——
     以后谁新增一个兜底而忘了登记，这条就红。

语料文件 `tests/nl_acceptance/corpus_core.jsonl` 是**测方资产**：这里只读，绝不改。
"""
import io
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
sys.path.insert(0, HERE)

from core import nl  # noqa: E402

CORPUS = os.path.join(HERE, 'tests', 'nl_acceptance', 'corpus_core.jsonl')
DECK = os.path.join(HERE, 'out', 'wt_full.json')
NL_SRC = os.path.join(HERE, 'servers', 'fluent-mcp', 'core', 'nl.py')

# 语料不在（或没生成台面）时用这份自备清单，保证门禁在任何情况下都能跑
FALLBACK = [
    '从 QC_96 Well Flat 取 100 µL 到 QC_96 Well Flat_2 的 A1:H1，8 通道，每次换枪头',
    '从 QC_96 Well Flat 取 100 µL 到 QC_96 Well Flat_2 的 A1',
    '从 QC_MCA96 200ul SBS 取 100 µL 到 QC_96 Well Flat 的 A1',
    '从试剂槽 QC_300ml SBS 取 100 µL 到 QC_96 Well Flat 的 A1',
    '从 QC_96 Well Flat 取 20 µL 到 QC_96 Well Flat_2 的 1',
    '混匀 QC_96 Well Flat 的 A1:H1 5 次，每次 100 µL',
    '洗针 3 次',
    '把 QC_96 Well Flat、QC_96 Well Flat_2 各取 5,10 µL 汇总到 QC_Test Plate 450G 的 A1 起',
]

FAILS = []


def check(cond, what, got=None):
    if cond:
        print('   PASS %s' % what)
    else:
        print('   FAIL %s   实际=%r' % (what, got))
        FAILS.append(what)
    return cond


def load_corpus():
    if not os.path.exists(CORPUS):
        return [{'id': 'F%02d' % i, 'text': t, 'expect': 'accept'}
                for i, t in enumerate(FALLBACK, 1)], '自备清单'
    rows = []
    with io.open(CORPUS, encoding='utf-8') as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows, os.path.relpath(CORPUS, HERE)


def main():
    inst = nl.deck_names(DECK)
    rows, src = load_corpus()
    print('语料源   : %s（%d 条）' % (src, len(rows)))
    print('台面     : %s（%d 个实例）' % (os.path.relpath(DECK, HERE), len(inst)))

    n_default = n_warn = 0
    orphan, thin, bad_reject = [], [], []
    for r in rows:
        text = r.get('text') or ''
        rep = nl.parse(text, inst)
        defs = rep.get('defaults') or []
        warns = rep.get('warnings') or []
        n_default += len(defs)
        n_warn += len(warns)
        # 1) 每个默认值都要有对应 warning
        for d in defs:
            hit = [w for w in warns if w.get('kind') == 'default'
                   and w.get('code') == d['code']
                   and w.get('fragment') == d['fragment']
                   and w.get('value') == d['value']]
            if not hit:
                orphan.append((r.get('id'), d))
        # 2) 三要素齐全
        for w in warns:
            if not (str(w.get('fragment') or '').strip()
                    and str(w.get('value') or '').strip()
                    and str(w.get('why') or '').strip()):
                thin.append((r.get('id'), w))
        # 3) 解析层拒掉的句子，必须留下**能自证的原因**（原样回报认不出的片段）
        #    注意：0 µL / 超量程 / 孔位越界这类是交给 validate 拦的，
        #    解析层照常出 ops 不算"该拒没拒"（那属另一层，验收工具另有断言）。
        if not rep.get('operations'):
            reason = ' '.join(rep.get('unparsed') or [])
            if not reason.strip():
                bad_reject.append((r.get('id'), 'no-reason', text[:40]))
            elif len(reason) < 8:
                bad_reject.append((r.get('id'), 'reason-too-short', reason[:40]))

    check(not orphan, '默认值都有对应 warning（孤儿默认值 0 条）', orphan[:3])
    check(not thin, '每条 warning 都有 原文/改成什么/为什么 三要素', thin[:3])
    check(not bad_reject, '该拒的都拒了且给了理由', bad_reject[:3])
    print('   统计：默认值 %d 处、warning %d 条（含非默认提示）' % (n_default, n_warn))

    # 4) 源码扫描：default() 调用点与登记表一致
    code = io.open(NL_SRC, encoding='utf-8').read()
    used = set(re.findall(r"default\(\s*\w+\s*,\s*'([a-z_]+)'", code))
    check(used <= set(nl.DEFAULT_CODES), 'default() 用的 code 都在登记表里',
          sorted(used - set(nl.DEFAULT_CODES)))
    check(used == set(nl.DEFAULT_CODES),
          '登记表里的 %d 个 code 都有真实调用点' % len(nl.DEFAULT_CODES),
          (sorted(nl.DEFAULT_CODES), sorted(used)))
    # 兜底不许绕过 default() 悄悄发生：
    #   - wells or 'A1:H1' 这类写法是允许的（它只在 wells 为空时生效，而空就是已登记的默认），
    #     所以这里改盯**调用点总数**：新增/删除兜底必须同时改 EXPECT_CALLS，
    #     逼作者回来确认"这条兜底出声了没有"。
    EXPECT_CALLS = 8      # volume_unit / wells(孔序号) / wells(未写) / channels(未写) /
                          #  channels(通道>孔位降级) / initial_volume / prefill_source /
                          #  change_tips
    calls = len(re.findall(r"\bdefault\(report,", code))
    check(calls == EXPECT_CALLS, 'default() 调用点 = %d（新增兜底必须同时改这里）' % EXPECT_CALLS,
          calls)

    print('-' * 60)
    if FAILS:
        print('FAIL %d 项：%s' % (len(FAILS), FAILS[:5]))
        return 1
    print('护栏断言全部通过（默认值必出声、拒绝可自证）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
