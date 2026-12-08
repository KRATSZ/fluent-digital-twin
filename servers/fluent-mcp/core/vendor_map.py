# -*- coding: utf-8 -*-
"""原厂耗材名 <-> 本机台面名 的映射层。

为什么要单独一层
----------------
上游（leylabmpi/pyTecanFluent）的工作单里，耗材写的是**它那套台面**上的名字，
形如 "96 Well[008]"、"100ml_2"、"96 Well Skirted PCR[003]"：

  - 名字后面的 [NNN] 是同一个耗材的**第几个实例**，
    依据 pyTecanFluent/Labware.py 的
    labware_name = '{0}[{1:0>3}]'.format(labware_type, i + 1)  （代码级证据）
  - 哪些名字合法、各自有多少孔、液体上限是多少、该落在哪种巢位上，
    依据 pyTecanFluent/database/labware.json（28 个型号，每个带 target_location）
  - target_location 的取值（Nest7mm_Pos / Nest61mm_Pos / Trough_100ml_3 ...）是
    **上游台面与原厂台面之间的公共锚点**：本机台面上也有 7mm/61mm 巢位、
    试剂槽、管位。所以映射走"名字 -> target_location -> 本机同组实例"这条路，
    而不是拿名字做模糊字符串匹配（那会把 384 孔板匹配到 96 孔位上）。

三条硬规则
----------
1. 认不出就是认不出：返回 status='gap' 并给出原因，不猜一个"最像"的。
2. 一个锚点上有多实例时把候选全部列出（status='mapped*' 的 ambiguous 情况），
   由人挑，不静默取第一个。
3. 每个结论带证据等级：实测 / 代码级 / 推测。
"""
from __future__ import annotations

import json
import os
import re
from typing import Dict, List, Optional, Tuple

_THIS = os.path.abspath(__file__)
# servers/fluent-mcp/core/vendor_map.py -> 仓库根（三层 dirname 只到 servers，少一层）
HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(_THIS))))
VENDOR_DIR = os.path.join(HERE, 'tests', 'fixtures', 'vendor_refs')
VENDOR_LABWARE = os.path.join(VENDOR_DIR, 'database', 'labware.json')
MAP_JSON = os.path.join(HERE, 'templates', 'vendor_labware_map.json')
DECK = os.path.join(HERE, 'out', 'wt_full.json')

INDEX_RE = re.compile(r'^(.*?)\[(\d{1,3})\]$')
CAP_RE = re.compile(r'(\d+(?:\.\d+)?)\s*(ul|µl|uL|ml|mL)', re.IGNORECASE)

# 臂上下文：200 µl 枪头盒本机有两种，按臂选，不二选一也不猜。
#   8 通道 / LiHa   -> Labware.FCA DiTi     （本机 QC_FCA 200ul / QC_FCA 10ul ...）
#   96 通道 / MCA96 -> Labware.MCA96 DiTi   （本机 QC_MCA96 200ul SBS / 1000ul SBS ...）
# 上下文缺失（只看一份 gwl 无法判断臂，gwl 里没有臂字段 —— 实测）时：
#   **保持 ambiguous 并给出提示**，不静默挑一个。
ARM_GROUPS = {
    'liha': ('Labware.FCA DiTi',),
    'mca96': ('Labware.MCA96 DiTi',),
}
ARM_ALIASES = {
    'liha': 'liha', 'fca': 'liha', '8ch': 'liha', '8': 'liha', 'eight': 'liha',
    'mca96': 'mca96', 'mca': 'mca96', '96ch': 'mca96', '96': 'mca96',
}
ARM_CN = {'liha': 'LiHa / 8 通道', 'mca96': 'MCA96 / 96 通道'}
ARM_HINT = ('只看工作单无法判断是哪条臂（.gwl 里没有臂字段）；'
            '给 --arm liha 或 --arm mca96 可以定下来')

TUBE_CAP_JSON = os.path.join(HERE, 'templates', 'tube_capacity.json')
TUBE_NAME_RE = re.compile(r'g\s*(\d{1,2})\s*x\s*(\d{2,3})\s*mm', re.IGNORECASE)


def normalize_arm(arm):
    if arm is None or arm == '':
        return None
    key = str(arm).strip().lower()
    if key not in ARM_ALIASES:
        raise SystemExit('臂参数只认 %s，收到 %r'
                         % ('/'.join(sorted(ARM_ALIASES)), arm))
    return ARM_ALIASES[key]


def load_tube_capacity(path: str = None):
    """读 templates/tube_capacity.json（由 tools/tube_capacity.py emit 生成）。"""
    p = path or TUBE_CAP_JSON
    if not os.path.exists(p):
        return {}
    with open(p, encoding='utf-8') as fh:
        tb = json.load(fh)
    return {t['name']: t for t in (tb.get('tubes') or [])}


def tube_cap_ul(name: str, table=None):
    """台面管位实例名 -> 估算容积（µl）。换算规则：G16x100mm -> tube_16x100。

    换算与 tools/tube_capacity.py::volume_for_instance 是同一条规则（那边是权威，
    这里只做查表）；容量本身来自网格几何，标 推测（几何近似 + 壁厚假设）。
    """
    m = TUBE_NAME_RE.search(name or '')
    if not m:
        return None
    key = 'tube_%sx%s' % (m.group(1), m.group(2))
    tb = table if table is not None else load_tube_capacity()
    hit = tb.get(key)
    if not hit:
        return None
    return float(hit['volume_ul'])

# 锚点：上游 target_location -> 本机台面上哪些功能组的实例算同一种落位
#   groups 来自本机装配树里组件的 FunctionalGroup 字段（代码级）
#   hints  只在同一锚点内做次级排序用（不是判定依据）
ANCHORS = {
    'Nest7mm_Pos': {
        'groups': ['Carrier.Nest', 'Labware.FCA DiTi', 'Labware.MCA96 DiTi'],
        'hints': ['diti', '7mm'],
        'note': '7mm 巢位：96 孔板/深孔板与 DiTi 枪头盒都落在这类巢位上',
    },
    'Nest61mm_Pos': {
        'groups': ['Carrier.Nest', 'Labware.Microplate'],
        'hints': ['61mm'],
        'note': '61mm 巢位：PCR 板 / 深孔板',
    },
    'Trough_100ml_3': {
        'groups': ['Labware.Trough'],
        'hints': ['100ml', '25ml', '300ml', '60ml', 'wxs205'],
        'note': '100ml 试剂槽位（本机对应 QC_100ml / QC_25ml / QC_300ml SBS 一类）',
    },
    'Trough_100ml_Wash_1': {
        'groups': ['Carrier.Nest', 'Labware.Trough', 'Labware.Wash and Waste'],
        'hints': ['wash station trough nest', '25ml', '100ml', 'wash'],
        'note': '洗站槽位：本机上是一整个 Wash Station Trough Nest',
    },
    'eppendorf': {
        'groups': ['Labware.Tube'],
        'hints': ['eppendorf', 'g16x100mm'],
        'note': '单管位（1.5ml / 2ml Eppendorf）',
    },
    'eppendorf_5ml': {
        'groups': ['Labware.Tube'],
        'hints': ['eppendorf', '5ml'],
        'note': '单管位（5ml）',
    },
    'Falcon10_Pos_1': {
        'groups': ['Labware.Tube'],
        'hints': ['falcon', '10ml'],
        'note': 'Falcon 10ml 管位',
    },
}

# 上游 tests/data 里出现、但上游 database/labware.json 里**没有**的耗材名。
# 上游的测试样本用的是另一套（测试用）台面配置，所以这些名字在上游也没有权威条目，
# 只能逐条登记并注明证据等级。
SAMPLE_ONLY = {
    '96 Well': {'category': 'plate', 'wells': 96, 'max_volume': 300,
                'local': 'QC_96 Well Flat', 'evidence': '推测',
                'note': '上游测试台面里的 96 孔平底板；本机同类只有 QC_96 Well Flat'},
    '96 Well Skirted PCR': {'category': 'plate', 'wells': 96, 'max_volume': 200,
                            'local': 'QC_96 Well Flat', 'evidence': '推测',
                            'note': '半裙边 PCR 板；本机没有 PCR 裙边板型，只有平底板'},
    '384 Well': {'category': 'plate', 'wells': 384, 'max_volume': 40,
                 'local': None, 'evidence': '实测',
                 'note': '本机台面上没有任何 384 孔耗材/适配器'},
    'micro15': {'category': 'tube', 'wells': 1, 'max_volume': 1500,
                'local': None, 'evidence': '推测',
                'note': '上游测试台面的 15ml 管架；本机只有 1x16 16x100mm 管架，口径对不上'},
}


# ---------------------------------------------------------------- 载入
def load_vendor_labware(path: str = None) -> Dict[str, dict]:
    """上游 database/labware.json（28 个型号，每个带 target_location / 孔数 / 上限）。"""
    p = path or VENDOR_LABWARE
    if not os.path.exists(p):
        raise SystemExit('缺上游耗材表：%s（先跑 python tools/fetch_vendor_refs.py）' % p)
    with open(p, encoding='utf-8') as fh:
        return json.load(fh)


def load_deck(tree: str = None) -> List[dict]:
    """本机台面实例（worktable.py 解析出的装配树）。"""
    p = tree or DECK
    if not os.path.exists(p):
        raise SystemExit('缺本机装配树：%s（先跑 python tools/run_all.py 或 '
                         'servers/fluent-mcp/core/worktable.py auto out/wt_full.json）' % p)
    import sys
    root = os.path.join(HERE, 'servers', 'fluent-mcp')
    if root not in sys.path:
        sys.path.insert(0, root)
    from core import stage
    inst, _meta = stage.load_instances(p)
    return inst


def split_index(label: str) -> Tuple[str, Optional[int]]:
    """"96 Well[008]" -> ("96 Well", 8)。[NNN] 是实例序号，不是名字的一部分。"""
    m = INDEX_RE.match((label or '').strip())
    if not m:
        return (label or '').strip(), None
    return m.group(1).strip(), int(m.group(2))


def _cap_of(name: str) -> str:
    """名字里的容量标记：'QC_100ml' -> '100ml'，'QC_FCA 200ul_2' -> '200ul'。"""
    m = CAP_RE.search(name or '')
    if not m:
        return ''
    return (m.group(1) + m.group(2)).lower().replace(' ', '')


def _want_caps(max_volume) -> List[str]:
    """100000 -> ['100000ul', '100ml']；200 -> ['200ul']。"""
    try:
        v = float(max_volume)
    except (TypeError, ValueError):
        return []
    out = ['%dul' % int(v)]
    if v >= 1000 and v % 1000 == 0:
        out.append('%dml' % int(v // 1000))
    return out


def classify(name: str, vendor: Dict[str, dict]) -> Dict[str, object]:
    """耗材名 -> 成色/孔数/上限/锚点。名字去掉 [NNN] 后再查。"""
    base, idx = split_index(name)
    if base in vendor:
        v = vendor[base]
        return {'vendor': base, 'index': idx, 'known': True,
                'category': v.get('category'), 'wells': v.get('wells'),
                'max_volume': v.get('max_volume'),
                'target_location': list(v.get('target_location') or []),
                'evidence': '代码级'}
    if base in SAMPLE_ONLY:
        s = SAMPLE_ONLY[base]
        return {'vendor': base, 'index': idx, 'known': True,
                'category': s['category'], 'wells': s['wells'],
                'max_volume': s['max_volume'], 'target_location': [],
                'evidence': s['evidence'], 'note': s['note'],
                'fixed_local': s.get('local')}
    return {'vendor': base, 'index': idx, 'known': False,
            'category': None, 'wells': None, 'max_volume': None,
            'target_location': [], 'evidence': '',
            'note': '上游 database/labware.json 与本地登记表里都没有这个名字'}


# ---------------------------------------------------------------- 映射
CATEGORY_GROUPS = {
    'plate': ('Labware.Microplate',),
    'tip': ('Labware.FCA DiTi', 'Labware.MCA96 DiTi'),
    'trough': ('Labware.Trough',),
    'tube': ('Labware.Tube',),
}
SUFFIX_RE = re.compile(r'_\d+$')


def type_key(name: str) -> str:
    """把"同型号的第几个实例"折成同一个型号键。

    'QC_FCA 10ul' / 'QC_FCA 10ul_2' / 'FCA 200ul[005]' ->
    'fca 10ul' / 'fca 10ul' / 'fca 200ul'
    为什么要它：同一个枪头盒放两盒不是"两种选择"，而是"选哪一盒"；
    以前把这算成 ambiguous，覆盖率被算低，缺口清单也就没法用了。
    """
    base, _idx = split_index(name)
    base = SUFFIX_RE.sub('', base.strip())
    base = base.lower().replace('qc_', '').strip()
    return re.sub(r'\s+', ' ', base)


def slots_of(target_location: str, deck: List[dict]) -> List[str]:
    """锚点 -> 本机同功能的巢位/载体名（只是位置，不代表上面有耗材）。"""
    a = ANCHORS.get(target_location)
    if not a:
        return []
    out = [i for i in deck if str(i.get('functional_group') or '') in a['groups']]

    def rank(i):
        nm = (i.get('name') or '').lower()
        return (-sum(1 for h in a['hints'] if h.lower() in nm), len(nm))
    return [i['name'] for i in sorted(out, key=rank)]


def candidates(target_location: str, deck: List[dict], category: str, arm: str = None) -> List[str]:
    """锚点+类别 -> 本机功能组对得上的**耗材实例**名（不含巢位本身）。

    arm 给出时，枪头只看该臂的功能组（LiHa 的 FCA 盒 / MCA96 的 SBS 盒）。
    """
    want = CATEGORY_GROUPS.get(category or '', ())
    if category == 'tip' and arm in ARM_GROUPS:
        want = ARM_GROUPS[arm]
    if not want:
        return []
    return [i['name'] for i in deck if str(i.get('functional_group') or '') in want]


def _cap_ul(name: str):
    """名字里的容量 -> µl。'QC_100ml' -> 100000.0，'QC_FCA 200ul' -> 200.0；认不出返回 None。"""
    m = CAP_RE.search(name or '')
    if not m:
        return None
    v = float(m.group(1))
    return v * 1000.0 if m.group(2).lower() in ('ml',) else v


def _wells_of(name: str):
    """名字里的孔数。'QC_96 Well Flat' -> 96；'96 Deep Well 2ml' 里的 2ml 不当孔数。"""
    m = re.search(r'(\d{1,4})\s*(?:well|孔)', name or '', re.IGNORECASE)
    return int(m.group(1)) if m else None


def narrow(pool: List[str], category: str, max_volume, wells, cap_ul=None,
           strict_tip=False):
    """按类别挑候选，返回 (候选, 说明, 是否"容量没法确认")。

    cap_ul(name) -> µl | None。默认从名字里读（_cap_ul 的规则）；
    管位会传一个"先读名字、读不到再查网格估算表"的函数，见 resolve。

    规则（每条都能说清为什么）：
      枪头   容量必须**相等**：200 µl 的枪头接不了 1000 µl 的活。
      孔板   孔数必须**相等**：384 孔板不可能落在 96 孔的板型上（以前这里
             会把 384 孔型号判成 mapped 到 96 孔平底板，是假阳性）；
             容量只要不小于上游上限，取最小的那个（最贴）。
      槽/管  容量只要不小于上游上限即可（大槽能装小体积），取最小的那个。
    """
    cap_ul = cap_ul or _cap_ul
    if category == 'tip':
        want = _want_caps(max_volume)
        got = [n for n in pool if _cap_of(n).startswith(tuple(want))] if want else pool
        if got:
            return got, ('容量 %s' % want), False
        if strict_tip:
            # 已经限定了臂：该臂上没有这个容量的盒就是 gap，不许退回"同类的别的盒"
            return [], '该臂上没有 %s 的枪头盒' % (want or max_volume), False
        return pool, ('容量 %s' % want), False
    if category == 'plate':
        got = pool
        if wells:
            same = [n for n in got if _wells_of(n) == wells]
            if not same:
                return [], '本机没有 %s 孔板' % wells, False
            got = same
        caps = [(cap_ul(n), n) for n in got]
        caps = [(c, n) for c, n in caps if c is not None]
        if caps and max_volume is not None:
            big = [(c, n) for c, n in caps if c >= float(max_volume)]
            if big:
                lo = min(c for c, _n in big)
                got = [n for c, n in big if c == lo]
        return got, '孔数 %s' % wells, False
    if category in ('trough', 'tube'):
        caps = [(cap_ul(n), n) for n in pool]
        caps = [(c, n) for c, n in caps if c is not None]
        if caps and max_volume is not None:
            big = [(c, n) for c, n in caps if c >= float(max_volume)]
            if big:
                lo = min(c for c, _n in big)
                return [n for c, n in big if c == lo], '容量不小于 %s' % max_volume, False
            # 有容量，但本机这类耗材都装不下上游要的量 -> 不能算对上
            return [], '本机同类耗材的最大容量 %.0f µl 装不下 %.0f µl' % (
                max(c for c, _n in caps), float(max_volume)), False
        # 容量既不在名字里、网格估算表里也没有：没法判断能不能装下，
        # 就不给 mapped —— 只报"型号对得上但容量待核"。
        return pool, ('容量既不在实例名里、也不在网格估算表里，能否装下 %s µl 待核'
                      % max_volume), True
    return pool, '', False


def resolve(name: str, vendor: Dict[str, dict], deck: List[dict],
            arm: str = None, tube_table=None) -> Dict[str, object]:
    """一个上游耗材名 -> 本机台面上的落位。

    status:
      mapped     本机有同类同容量的耗材（多个实例算同一个型号，实例名全部列出）
      ambiguous  本机有多个**不同型号**都能承接，或缺少臂上下文，需要人挑
      gap        本机没有能承接的耗材（附原因；空巢位会连巢位名一起报）
      unknown    上游表与本地登记表都不认识这个名字

    arm: None / 'liha' / 'mca96'。只看工作单判断不出臂（.gwl 里没有臂字段），
    所以缺上下文时**保持 ambiguous 并给出提示**，不静默挑一个。
    """
    arm = normalize_arm(arm)
    info = classify(name, vendor)
    res = {'vendor': info['vendor'], 'index': info['index'],
           'category': info['category'], 'wells': info['wells'],
           'max_volume': info['max_volume'],
           'target_location': info['target_location'], 'arm': arm,
           'evidence': info['evidence'], 'local': [], 'slots': [], 'status': 'unknown',
           'why': info.get('note') or ''}
    if not info['known']:
        return res

    # 1) 登记表直接指定的（上游 labware.json 里没有的样本专用名字）
    if 'fixed_local' in info:
        fixed = info.get('fixed_local')
        if fixed is None:
            res['status'] = 'gap'
            res['why'] = info.get('note') or '本机没有对应落位'
            return res
        exist = [i['name'] for i in deck if i['name'] == fixed]
        res['local'] = exist
        res['status'] = 'mapped' if exist else 'gap'
        if not exist:
            res['why'] = '登记表指定 %r，但本机台面上没有这个实例' % fixed
        return res

    # 2) 走锚点 -> 类别（+ 臂）-> 容量
    pool: List[str] = []
    for tl in info['target_location']:
        res['slots'].extend(slots_of(tl, deck))
        pool.extend(candidates(tl, deck, info['category'], arm))

    # 枪头：把两条臂各自能承接的型号都算出来（信息量 + 缺上下文时的提示依据）
    if info['category'] == 'tip':
        per_arm = {}
        want_a = _want_caps(info['max_volume'])
        for a in ARM_GROUPS:
            cand = [n for tl in info['target_location']
                    for n in candidates(tl, deck, info['category'], a)]
            if want_a:
                cand = [n for n in cand if _cap_of(n).startswith(tuple(want_a))]
            keys_a = sorted({type_key(n) for n in cand})
            per_arm[a] = keys_a          # 该臂上没有就写空列表：这是有效信息，不是缺失
        res['by_arm'] = per_arm

    if not pool:
        res['status'] = 'gap'
        if arm:
            res['why'] = ('该臂（%s）上没有这种耗材，锚点 %s'
                          % (ARM_CN.get(arm, arm), info['target_location']))
        else:
            res['why'] = ('锚点 %s 在本机没有同类耗材，巢位 %d 个'
                          % (info['target_location'], len(res['slots'])))
        return res

    # 管位：名字里常常没有容量（G16x100mm），用网格估算表兜底
    tbl = tube_table if tube_table is not None else load_tube_capacity()

    def cap_ul(nm):
        v = _cap_ul(nm)
        if v is None:
            v = tube_cap_ul(nm, tbl)
        return v

    pool, narrowed_why, weak = narrow(pool, info['category'], info['max_volume'],
                                      info['wells'], cap_ul=cap_ul,
                                      strict_tip=arm is not None)
    if not pool:
        res['status'] = 'gap'
        res['why'] = ((res['why'] + '；') if res['why'] else '') + (narrowed_why or '没有候选')
        return res

    keys = {}
    for n in pool:
        keys.setdefault(type_key(n), []).append(n)
    res['local'] = pool[:8]
    if len(keys) == 1 and not weak:
        res['status'] = 'mapped'
    else:
        res['status'] = 'ambiguous'
        tail = ('本机有 %d 种不同型号能承接：%s' % (len(keys), sorted(keys)[:4])
                if len(keys) > 1 else narrowed_why)
        if info['category'] == 'tip' and arm is None and len(keys) > 1:
            tail = ARM_HINT
        res['why'] = ((res['why'] + '；') if res['why'] else '') + tail
    return res


def coverage(vendor: Dict[str, dict], deck: List[dict], arm: str = None) -> Dict[str, object]:
    """28 个上游型号的覆盖率 + 缺口清单（可指定臂上下文）。"""
    arm = normalize_arm(arm)
    tbl = load_tube_capacity()
    rows = []
    for name in sorted(vendor):
        r = resolve(name, vendor, deck, arm=arm, tube_table=tbl)
        r['name'] = name
        rows.append(r)
    n_mapped = sum(1 for r in rows if r['status'] == 'mapped')
    n_amb = sum(1 for r in rows if r['status'] == 'ambiguous')
    n_gap = sum(1 for r in rows if r['status'] == 'gap')
    return {'total': len(rows), 'mapped': n_mapped, 'ambiguous': n_amb, 'gap': n_gap,
            'arm': arm, 'rows': rows,
            'gaps': [r for r in rows if r['status'] != 'mapped']}


def sample_names(path: str) -> List[str]:
    """一份 gwl 里出现过的耗材名（去重保序）：A/D 的 rack_label + R 的源/目标。"""
    import sys
    root = os.path.join(HERE, 'servers', 'fluent-mcp')
    if root not in sys.path:
        sys.path.insert(0, root)
    from core import worklist as W
    recs, _stats, _info = W.scan_file(path)
    seen, out = set(), []
    for r in recs:
        names = []
        if r.kind in (W.ASPIRATE, W.DISPENSE):
            names = [r.rack_label or r.rack_type]
        elif r.kind == W.REAGENT_DIST and r.named:
            names = [r.named.get('SrcRackLabel'), r.named.get('DestRackLabel')]
        for nm in names:
            if nm and nm not in seen:
                seen.add(nm)
                out.append(nm)
    return out


def check_worklist(path: str, vendor: Dict[str, dict], deck: List[dict],
                   arm: str = None) -> Dict[str, object]:
    """给一份 gwl，报出哪些耗材名在本机台面上找不到。

    arm 可以不传：传了就按该臂解析枪头盒，不传则枪头那两条保持 ambiguous 并提示。
    """
    arm = normalize_arm(arm)
    names = sample_names(path)
    tbl = load_tube_capacity()
    rows = [resolve(nm, vendor, deck, arm=arm, tube_table=tbl) for nm in names]
    return {'path': path, 'arm': arm, 'names': len(names), 'rows': rows,
            'unresolved': [r for r in rows if r['status'] in ('gap', 'unknown')],
            'ambiguous': [r for r in rows if r['status'] == 'ambiguous']}


def mapping_table(vendor: Dict[str, dict], deck: List[dict],
                  arm: str = None) -> Dict[str, object]:
    """给 templates/vendor_labware_map.json 的内容（可复跑、可比对漂移）。

    两条臂各算一遍，写进 by_arm：只看工作单判断不出臂，所以默认口径（arm=None）
    会把两条臂的结论并列，而不是挑一个。
    """
    arm = normalize_arm(arm)
    cov = coverage(vendor, deck, arm=arm)
    per_arm = {}
    for a in ARM_GROUPS:
        c = coverage(vendor, deck, arm=a)
        per_arm[a] = {'mapped': c['mapped'], 'ambiguous': c['ambiguous'],
                      'gap': c['gap'],
                      'tip_entries': {r['name']: r['status'] for r in c['rows']
                                      if r['category'] == 'tip'}}
    return {
        'version': 2,
        'note': ('原厂名 -> 本机台面名 映射表。由 tools/vendor_map.py emit 生成，'
                 '不要手改；改了会被 tools/test_vendor_map.py 的漂移检查抓出来。'),
        'source': {'vendor_labware': 'tests/fixtures/vendor_refs/database/labware.json',
                   'deck': 'out/wt_full.json',
                   'tube_capacity': 'templates/tube_capacity.json（由网格几何算出）',
                   'anchors': 'core/vendor_map.py::ANCHORS'},
        'arm_context': {'given': arm, 'rule': {k: list(v) for k, v in ARM_GROUPS.items()},
                        'hint': ARM_HINT},
        'anchors': ANCHORS,
        'sample_only': SAMPLE_ONLY,
        'stats': {'total': cov['total'], 'mapped': cov['mapped'],
                  'ambiguous': cov['ambiguous'], 'gap': cov['gap']},
        'by_arm': per_arm,
        'entries': [{'vendor': r['name'], 'category': r['category'],
                     'wells': r['wells'], 'max_volume': r['max_volume'],
                     'target_location': r['target_location'],
                     'local': r['local'], 'status': r['status'],
                     'by_arm': r.get('by_arm'),
                     'evidence': r['evidence'], 'why': r['why']}
                    for r in cov['rows']],
    }
