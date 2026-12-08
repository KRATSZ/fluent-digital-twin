# -*- coding: utf-8 -*-
"""自然语言 -> 执行过程（IR）。用户要的「第一件事」。

设计原则
--------
1. **不做自由发挥**：只认一组明确句式，认出来的写进 IR，认不出来的进 `unparsed`
   原样回报给用户（绝不猜）。
2. **名字必须落在真台面上**：耗材名先和 `wt_*.json` 里的实例名精确/规范化匹配，
   绑不上就报 `unbound`，不编造 label。
3. 输出直接喂给 `core/expand.py`（高阶操作 → 原语）再喂 `core/worklist.py`（→ .gwl）。

支持的句式（中英混写都行，关键词不区分大小写）
------------------------------------------------
    从 <Src> 取 100 µL 到 <Dst> 的 A1:H1
    把 100 µL 从 <Src> 移到 <Dst> A1        /  transfer 100 uL from <Src> to <Dst>
    梯度稀释 4 级，每次 100 µL：<Src> -> <Dst1> -> <Dst2>
    分装 50 µL 从 <Src> 到 <Dst1>, <Dst2>   (一处吸、多处排)
    每次换枪头 / 不换枪头 / change tips
    8 通道 / 单通道 / 1 channel
    整板 / A1:H12 / A1-A12 / A1,H1
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from . import labware as lw
from .ir import Labware, Protocol, Step

# ------------------------------------------------------------------ 词法
# 末尾不能写 \b：'100微升到' 里 '升' 和 '到' 都是 \w，\b 不成立，
# 于是"数字紧贴单位"这种最常见的手打写法会整句抽不到体积（验收 B07）。
VOL_RE = re.compile(r'(\d+(?:[.,]\d+)?)\s*(µl|μl|ul|uL|毫升|ml|mL|微升|l)(?![A-Za-z])',
                    re.IGNORECASE)
# 数字紧贴动词但没单位：按 µL，但必须出声（不许静默）
BARE_VOL_RE = re.compile(r'(?:取|吸|加|转移|移液|分注|打进|放到|移到|挪到|量取)\s*'
                         r'(\d+(?:[.,]\d+)?)\s*(?![.\d])')
# "每孔 60 µL" 这类初始液量（源板/目标板都算）
INIT_RE = re.compile(r'(?:每孔|per\s*well|initial)\s*(\d+(?:[.,]\d+)?)\s*'
                     r'(µl|μl|ul|uL|ml|mL|微升|毫升)', re.IGNORECASE)
# 纯数字孔序号（Tecan 列优先编号）：只认"的 12"这种带上下文的，且不能是通道/级/次
WELL_INDEX_RE = re.compile(r'的\s*(\d{1,2})(?![\d.]|\s*(?:通道|级|次|个|列|行|µL|ul|微升))')
CHAN_RE = re.compile(r'(\d+)\s*(?:通道|channel|ch\b)', re.IGNORECASE)
LEVELS_RE = re.compile(r'(\d+)\s*(?:级|个梯度|levels?)', re.IGNORECASE)
# 行字母放宽到 A-Z：以前只认 A-H，像 I1 这种非法孔位会被**静默丢弃并回落成 A1**
# （给出"看起来正常但错"的答案，比报错更坏）。越界由 validate 的 well_not_exist 负责。
# 区间只认冒号/连字符（'A1:H1'、'A1-H1'）。'A1到H1' / 'A1..H1' 走 BAD_WELL_PATTERNS 拒掉，
# 以前它们不匹配任何规则 -> 静默回落成 A1（8 孔做成 1 孔还报 ok）。
WELL_RANGE_RE = re.compile(r'\b([A-Za-z]\d{1,2})\s*(?:[:：~-])\s*([A-Za-z]\d{1,2})\b')
WELL_LIST_RE = re.compile(r'\b([A-Za-z]\d{1,2}(?:\s*[,，]\s*[A-Za-z]\d{1,2})+)\b')
WELL_ONE_RE = re.compile(r'\b([A-Za-z]\d{1,2})\b')
WHOLE_RE = re.compile(r'整板|全板|whole plate|all wells', re.IGNORECASE)
# 中文数字也要认：「再重复三次」以前只当 1 次，静默少做两遍
REPEAT_RE = re.compile(r'重复\s*(\d+|[一二两三四五六七八九十]+)\s*(?:次|遍)'
                       r'|repeat\s*(\d+)\s*(?:times|×)', re.IGNORECASE)
# "目标板/接收板每孔 50 µL" —— 目标孔里本来就有液体（稀释剂），影响液面与容量校验
DEST_INIT_RE = re.compile(r'(?:目标板|接收板|目标孔板|目标|接收|dest(?:ination)?)'
                          r'\s*每孔\s*([\d.]+)\s*(?:µL|uL|μL|ul)', re.IGNORECASE)
# "从 X 取…到 Y" 这类转移句的特征（用于检测"一句里混了多个动作"）
# 负体积/负数：正则里的 [\d.]+ 会把 "-50 µL" 的负号吃掉，变成 +50 —— 必须显式拦
NEG_NUM_RE = re.compile(r'-\s*\d+(?:\.\d+)?\s*(?:µL|uL|ul|μL|ml|mL)', re.IGNORECASE)
TRANSFER_HINT_RE = re.compile(r'取\s*[\d.]+\s*(?:µL|uL|ul|μL)?.*?到|from\s+.*?\s+to\s+',
                               re.IGNORECASE)
MIX_RE = re.compile(r'混匀|混合|振荡混匀|mix|resuspend', re.IGNORECASE)
# 英文里"move X to Y"就是搬板（第 119 轮实测：只写 move plate 时，move A to B 会被当成转移）
MOVE_RE = re.compile(r'搬(?:运|板|到)|移板|移动耗材|move plate|transfer plate|gripper'
                     r'|\bmove\b(?!\s*\d+(?:\.\d+)?\s*(?:u?l|µl|ml)\b)', re.IGNORECASE)
WASH_RE = re.compile(r'洗针|清洗针|\bwash\b|wash tips|wash needles', re.IGNORECASE)
CYCLE_RE = re.compile(r'(\d+)\s*(?:次|cycles?|times?)', re.IGNORECASE)
# 注意顺序：先判"不换枪头"，否则否定式会被"换枪头"匹配成 True
NO_TIPS_RE = re.compile(r'不换枪头|不换新枪头|不更换枪头|同一组枪头|no new tips|reuse tips', re.IGNORECASE)
TIPS_RE = re.compile(r'每次换枪头|换枪头|新枪头|change tips|new tips', re.IGNORECASE)
NOTIPS_RE = re.compile(r'不换枪头|同一(?:组)?枪头|reuse tips|no tip change', re.IGNORECASE)
# 口语动词也要认：挪/打进/放到/加到（验收 A02「挪」被判误拒）
TRANSFER_RE = re.compile(r'转移|移液|取|吸|挪|打进|打到|放到|放到|加到|注到|注入'
                         r'|transfer|pipette', re.IGNORECASE)
DIL_RE = re.compile(r'梯度稀释|连续稀释|serial dilution|dilution series', re.IGNORECASE)
DIST_RE = re.compile(r'分装|dispense series|aliquot', re.IGNORECASE)
ARROW_RE = re.compile(r'->|→|=>|依次到')
FROM_RE = re.compile(r'(?:从|自|from)\s*([^\s,，。;；]+)')
# 多句切分：'，再' 后面必须跟动词才算切分，否则 '再重复 3 次' 会被切开
CLAUSE_SPLIT = (r'然后|接着|之后|最后|最终|;|；|\bthen\b'
                r'|，\s*再(?=搬|取|从|把|混|洗|转|移|加)')
TO_RE = re.compile(r'(?:到|至|to|into)\s*([^\s,，。;；]+)')

# 汇总/池化：pyTecanFluent/Pool.py 的 add_dest 语义
#   目标孔从 dest_start 起**顺序偏移**（cur_pos += 1，超过孔数换下一块板），
#   每个源的体积可以不同（Pool.py 按 df 里的 volume 列逐行取）。
POOL_RE = re.compile(r'汇总|池化|合并到|pooling|\bpool\b', re.IGNORECASE)
VOLS_RE = re.compile(r'(\d+(?:\.\d+)?(?:\s*[,、]\s*\d+(?:\.\d+)?)+)\s*(?:µl|μl|ul|uL)',
                     re.IGNORECASE)


def offset_well(start: str, k: int, t):
    """孔位顺序偏移 k 格（列优先，与 GWL 的 position 递增同序）。

    **越界返回 None，绝不静默回绕 A1。** 以前这里是 `% t.well_count`，
    于是"汇总到 H12 起"的第二个孔会变成 A1：工作单合法、validate 通过、零提示，
    是典型的静默错。上游 Pool.py::add_dest 的做法是"换下一块板"（cur_pos > 孔数
    就 cur_pos = 1 且 dest_plate_cnt += 1），我们一次汇总只声明一块目标板，
    表达不了换板，所以只能明确报错。
    目标板型号认不出（t is None）也返回 None：不猜孔名。
    """
    if t is None:
        return None
    rc = t.parse_well(start or 'A1')
    if rc is None:
        return None
    r, c = rc
    idx = c * t.rows + r + k
    if idx < 0 or idx >= t.well_count:
        return None
    c2, r2 = divmod(idx, t.rows)
    return "%s%d" % (t.row_letters[r2], c2 + 1)


KIND_BY_SIZE = [
    # (name-substring hints, x-range, y-range, z-range, catalogue type)
    (('diti', 'tip', 'sbs'), (120, 132), (80, 92), (14, 110), None),      # 由 rows/cols 决定
    (('plate', 'well flat', 'flat'), (120, 132), (80, 92), (10, 25), '96 Well Flat'),
    (('deep', '2ml'), (120, 132), (80, 92), (40, 50), '96 Deep Well 2ml'),
    (('trough', '300ml', '100ml'), (20, 60), (300, 400), (40, 100), '300ml SBS'),
]


# ------------------------------------------------------------------ 台面
def deck_names(tree_path: str) -> List[Dict]:
    """Reuse stage.load_instances: real component instances of a worktable tree."""
    import json
    import os
    import sys
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sys.path.insert(0, root)
    from core import stage  # local import to avoid a cycle at module import time
    inst, _meta = stage.load_instances(tree_path)
    return inst


def _norm(s: str) -> str:
    return ''.join(ch for ch in (s or '').lower() if ch.isalnum())


def match_name(token: str, instances: List[Dict]) -> Optional[Dict]:
    """token -> instance (exact, then containment, then best token overlap)."""
    if not token:
        return None
    nt = _norm(token)
    for i in instances:
        if _norm(i['name']) == nt:
            return i
    cands = [i for i in instances if nt and (nt in _norm(i['name']) or _norm(i['name']) in nt)]
    if cands:
        return sorted(cands, key=lambda i: len(i['name']))[0]
    return None


def _outline_resid(size, w, d, h):
    """外形残差：宽/深各占 1、高占 0.6（与 CATALOG 老算法同一口径，便于前后对比）"""
    W, D, H = [float(x or 0.0) for x in size[:3]]
    return (abs(W - float(w)) / max(float(w), 1.0)
            + abs(D - float(d)) / max(float(d), 1.0)
            + 0.6 * abs(H - float(h)) / max(float(h), 10.0))


def catalogue_fit(inst: Dict) -> List[Tuple[float, str, str]]:
    """按外形（长/宽/高）在所有型号里找最贴合的，返回 (残差, 型号, 依据)。

    候选池现在是**两层**：
      1) `labware.xcmp_models()` —— 软件数据库里 609 个真实组件模板的 Dimension 与
         孔阵列（.xcmp 的 own/name/outline 三种匹配方式）。实例自己那份模板残差为 0
         （实例 Dimension 与模板 Dimension 是同源数据，见 docs/39）；
      2) `labware.CATALOG` —— 手写的 11 条通用型号，**兜底**（老逻辑逐字保留）。

    枪头盒仍然走 functional_group 直接判定、型号串固定为 `FCA, 1000ul`：
    这个串会写进 .gwl 的 R/A/D 记录（`96 Well Flat` 那一列），改动等于改输出契约，
    本轮的保真度修改不碰它。真实模板名（如 `MCA96, 1000ul SBS`）由
    `labware.model_for_instance()` 单独给出，tools/check_types.py 两列都打印。
    """
    W, D, H = [float(x or 0.0) for x in (inst['size'] + [0, 0, 0])[:3]]
    size = [W, D, H]
    out = []
    nm = (inst['name'] or '').lower()
    fg = (inst.get('functional_group') or '').lower()
    # FunctionalGroup 来自组件定义，是软件自己的分类，拿来限定候选类别
    want = None
    if fg.startswith('labware.'):
        tail = fg.split('.', 1)[1]
        if 'trough' in tail:
            want = 'trough'
        elif 'microplate' in tail or 'plate' in tail:
            want = 'plate'
        elif 'tube' in tail:
            want = 'tube'
        elif 'diti' in tail or 'tip' in tail:
            return [(0.0, 'FCA, 1000ul', 'functional_group=%s' % fg)]
    # ---- 1) 真实组件模板 ----
    own = lw.model_for_instance(inst)
    own_guid = own.get('guid') if own else None
    if own and max(W, D, H) > 0:
        out.append((_outline_resid(size, own['width'], own['depth'], own['height']),
                    own['name'], 'xcmp-own(%s)' % (own.get('match') or '?')))
    for m in lw.xcmp_models_for(inst.get('name') or ''):
        if own_guid and m.get('guid') == own_guid:
            continue
        out.append((_outline_resid(size, m['width'], m['depth'], m['height']),
                    m['name'], 'xcmp-name'))
    for m in lw.xcmp_models().values():
        if m.get('kind') == 'tips':
            continue                       # 枪头盒不参与"孔板/槽"的外形贴合
        if want and m.get('kind') != want:
            continue
        out.append((_outline_resid(size, m['width'], m['depth'], m['height']),
                    m['name'], 'xcmp-outline'))
    # ---- 2) CATALOG 兜底（老逻辑） ----
    for name, t in lw.CATALOG.items():
        if t.kind == 'tips':
            continue
        if want and t.kind != want:
            continue
        dw = abs(W - t.width) / max(t.width, 1.0)
        dd = abs(D - t.depth) / max(t.depth, 1.0)
        dh = abs(H - t.height) / max(t.height, 10.0)
        r = dw + dd + 0.6 * dh
        hint = ''
        if t.kind == 'trough' and ('trough' in nm or 'sbs' in nm or '槽' in nm):
            r -= 0.05
            hint = '+name'
        if t.kind == 'plate' and 'plate' in nm:
            r -= 0.02
            hint = '+name'
        # 外形相同（96 与 384 的 127.76x85.48 完全一样），只能靠名字里的孔数消歧
        cells = t.rows * t.cols
        if any(tok == str(cells) for tok in re.findall(r'\d+', nm)):
            r -= 0.06
            hint += '~%d' % cells
        out.append((r, name, 'catalog-fit%s' % hint))
    # 同名候选只留最优的一条；残差相同的候选按**来源可信度**排序：
    #   own(实例自己的 .xcmp) > name(同名模板) > outline(全库外形) > catalog(手写兜底)
    # 为什么需要这条：Wash Station Shallow/Deep Cleaner 的外形完全相同
    # （15×78×100），只比残差时字母序会让 "Deep" 抢走 "Shallow" 的判定。
    def _rank(why):
        if why.startswith('xcmp-own'):
            return 0
        if why.startswith('xcmp-name'):
            return 1
        if why.startswith('xcmp'):
            return 2
        return 3

    # 孔位可用性：真实模板里有一批**没有孔阵列**的件（`Test Plate 450G` /
    # `Reference Plate` 这类 Tool.Service 教学板，或者只画了贴图的盒），它们的
    # PositionOfFirstWell 是 1×1。若让它们凭"残差 0"顶掉能给出 8×12 的型号，
    # 台面上的板就只剩 A1 一个孔可用 —— `test_pipeline` 的稀释/分装两条用例
    # 立刻变成 well_not_exist（本轮实测就是这个）。
    # 但**单腔耗材**（试剂槽/试管/清洗站）本来就该是 1×1，不能罚。
    flat_ok = want in ('trough', 'tube') or 'wash' in fg or 'trough' in fg

    def _grid_penalty(name):
        if flat_ok:
            return 0
        t = lw.lookup(name)
        if t is None:
            return 0
        return 0 if (t.rows > 1 and t.cols > 1) else 1

    best = {}
    for r, name, why in out:
        # 孔位可用性是**第一关键字**：能给出孔阵列的型号永远优先于 1×1 的
        # 贴图/教学板模板（flat_ok 的单腔耗材不受影响，罚分恒为 0）
        key = (_grid_penalty(name), round(float(r), 9), _rank(why))
        cur = best.get(name)
        if cur is None or key < cur[0]:
            best[name] = (key, (r, name, why))
    return [v[1] for v in sorted(best.values(), key=lambda kv: (kv[0], kv[1][1]))]


def guess_type(inst: Dict) -> Tuple[str, str]:
    """instance -> (catalogue type name, why)；先看名字是不是枪头盒，再按外形贴合。"""
    nm = (inst['name'] or '').lower()
    sz = inst['size']
    if ('diti' in nm or 'tip' in nm or 'sbs' in nm) and 55 <= sz[2] <= 110:
        return 'FCA, 1000ul', 'name+height'
    fits = catalogue_fit(inst)
    if not fits:
        return '96 Well Flat', 'fallback(no catalogue)'
    r, name, why = fits[0]
    if r <= 0.12:
        # 只有 1 个候选时不要访问 fits[1]（曾在这里 IndexError，导致 9 个 FCA 枪头盒推断失败）
        nxt = ('next %s %.3f' % (fits[1][1], fits[1][0])) if len(fits) > 1 else 'only candidate'
        return name, 'outline %s (residual %.3f, %s)' % (why, r, nxt)
    return '96 Well Flat', 'no-fit (best %s %.3f) -> fallback' % (name, r)


# ------------------------------------------------------------------ 解析
def parse(text: str, instances: List[Dict]) -> Dict:
    """一句话 -> 操作列表。外层负责"重复 N 次"，其余交给 _parse_impl。"""
    rep = _parse_impl(text, instances)
    m = REPEAT_RE.search(text or '')
    if m and rep.get('operations'):
        n = _repeat_count(m)
        if n > 1:
            base = rep['operations']
            rep['operations'] = [dict(o) for _ in range(n) for o in base]
            rep.setdefault('notes', []).append('整段操作重复 %d 次' % n)
            rep['repeat'] = n
    return rep


CN_NUM = {'零': 0, '一': 1, '两': 2, '二': 2, '三': 3, '四': 4, '五': 5,
          '六': 6, '七': 7, '八': 8, '九': 9, '十': 10}


def _repeat_count(m) -> int:
    tok = m.group(1) or m.group(2) or '1'
    if tok.isdigit():
        return int(tok)
    if tok in CN_NUM:
        return CN_NUM[tok]
    if tok.startswith('十') and len(tok) == 2:      # 十三
        return 10 + CN_NUM.get(tok[1], 0)
    if len(tok) == 2 and tok[1] == '十':            # 三十
        return CN_NUM.get(tok[0], 0) * 10
    return 1


def _blank(report: Dict) -> Dict:
    """把汇报字典的键与顺序**一次定死**。

    以前 `_parse_impl` 在"空输入/认不出"等早退路径上没有写 volume_ul 等键，
    下游 `nl2gwl.py` 直接 `rep['volume_ul']` → KeyError（验收里 F01 的崩溃就是这么来的）。
    """
    report.update({
        'text': report.get('text', ''),
        'notes': report.setdefault('notes', []),
        'unparsed': report.setdefault('unparsed', []),
        'operations': report.setdefault('operations', []),
        'warnings': report.setdefault('warnings', []),
        'defaults': report.setdefault('defaults', []),
        'volume_ul': None,
        'channels': None,
        'wells': '',
        'change_tips': None,
        'source': None,
        'dest': None,
        'initial_volume_ul': None,
    })
    return report


# 默认值登记表：**解析路径上每一个兜底都必须在这里**，并同时产生一条 warning。
# 这是"不许静默给默认值"的门禁：tools/test_nl_guardrails.py 会
#   1) 扫全量语料，断言 defaults 里的每一条都能在 warnings 里找到对应项；
#   2) 扫 core/nl.py，断言 `default(` 的调用点数量与这张表一致（加了新兜底就必须登记）。
DEFAULT_CODES = ('channels', 'wells', 'volume_unit', 'initial_volume',
                 'prefill_source', 'change_tips')


def default(report: Dict, code: str, fragment: str, value, why: str) -> None:
    """记一个"给默认值"的动作：既进 defaults，也进 warnings（同一个入口，不可能只在一边）。"""
    assert code in DEFAULT_CODES, code
    item = {'code': code, 'fragment': fragment, 'value': value, 'why': why}
    report['defaults'].append(item)
    report['warnings'].append(dict(item, kind='default'))


def warn(report: Dict, code: str, fragment: str, value, why: str) -> None:
    """非默认值的提示（例如"这句里的动作只解析了第一个"）。"""
    report['warnings'].append({'kind': 'note', 'code': code, 'fragment': fragment,
                               'value': value, 'why': why})


# 认不出的孔位写法：**必须拒**，不许回落 A1（回落等于把 8 孔做成 1 孔还报 ok）
BAD_WELL_PATTERNS = (
    ('well_range_dao', re.compile(r'[A-Za-z]\d{1,2}\s*(?:到|至)\s*[A-Za-z]\d{1,2}'),
     '孔位区间「%s」不支持：区间只认 A1:H1 或 A1-H1（冒号/连字符）'),
    ('well_range_dots', re.compile(r'[A-Za-z]\d{1,2}\s*\.\.\s*[A-Za-z]\d{1,2}'),
     '孔位区间「%s」不支持：区间只认 A1:H1 或 A1-H1'),
    ('well_column', re.compile(r'第\s*\d+\s*(?:-\s*\d+\s*)?(?:列|行)'),
     '孔位写法「%s」不支持（第 N 列 / 第 N-M 列 未实现）：请写成 A1:H1 这类区间'),
    ('well_ordinal', re.compile(r'第\s*\d+\s*个\s*孔'),
     '孔位写法「%s」不支持（第 N 个孔）：请直接写孔名，例如 A1'),
    ('well_list', re.compile(r'[A-Za-z]\d{1,2}\s*(?:[,，、]|和|与|以及|\band\b)\s*'
                             r'[A-Za-z]\d{1,2}'),
     '孔位「%s」是多孔列举，未实现：请写成 A1:H1 这类区间'),
)

# 预加稀释液的来源：「稀释液从 X」「从 X 预加」
PREFILL_SRC_RE = re.compile(r'(?:稀释液|稀释剂)\s*(?:从|来自|取自)\s*([^\s,，。;；]+)'
                            r'|从\s*([^\s,，。;；]+)\s*预加')

# 需要"上一步/上下文"的说法：本工具没有上下文栈，必须拒
CONTEXT_RE = re.compile(r'反过来|反着来|同上|如上|减半|翻倍|前一?步|上一条', re.IGNORECASE)


def _vol_of(m):
    v = float(m.group(1).replace(',', '.'))
    return v * 1000.0 if m.group(2).lower() in ('ml', '毫升') else v


def _norm_with_map(s: str):
    """归一化文本 + 每个保留字符回指原文的下标（英文/带空格写法的兜底匹配用）。"""
    out, idx = [], []
    for i, ch in enumerate(s or ''):
        if ch.isalnum():
            out.append(ch.lower())
            idx.append(i)
    return ''.join(out), idx


def _scan_mentions(t: str, instances: List[Dict]):
    """在句子里找台面实例名。先精确子串，再归一化兜底（"the 96 well flat 2" 这种）。

    返回 [(start, end, instance)]，按出现位置排序、互不重叠、长的优先。
    """
    low = (t or '').lower()
    cand = []
    for inst in instances or []:
        nm = inst.get('name') or ''
        if len(nm) < 3:
            continue
        i = low.find(nm.lower())
        while i >= 0:
            cand.append((i, i + len(nm), inst))
            i = low.find(nm.lower(), i + 1)
    norm_t, idx_map = _norm_with_map(t)
    for inst in instances or []:
        nm = inst.get('name') or ''
        key = ''.join(ch for ch in nm.lower() if ch.isalnum())
        if len(key) < 5:
            continue
        keys = [key] + ([key[2:]] if key.startswith('qc') else [])
        for k in keys:
            if len(k) < 4:
                continue
            j = norm_t.find(k)
            while j >= 0:
                cand.append((idx_map[j], idx_map[j + len(k) - 1] + 1, inst))
                j = norm_t.find(k, j + 1)
    cand.sort(key=lambda h: (h[0], -(h[1] - h[0])))
    picked, last = [], -1
    for s, e, inst in cand:
        if s < last:
            continue
        picked.append((s, e, inst))
        last = e
    return picked


def _mask(t: str, spans) -> str:
    """把实例名整段替换成 §（等长），这样名字里的 200ul / 300ml 不会被当成体积。

    长度不变 ⇒ 正则匹配到的 span 可以原样拿去切原文，报错时能**回显原话**。
    """
    if not spans:
        return t
    buf = list(t)
    for s, e in spans:
        for i in range(max(0, s), min(len(buf), e)):
            buf[i] = '§'
    return ''.join(buf)


def _parse_wells(masked: str, original: str):
    """孔位解析：认得的四种写法 + 认不出就拒（返回 (wells, 错误话术)）。"""
    for code, rx, msg in BAD_WELL_PATTERNS:
        m = rx.search(masked)
        if m:
            return '', msg % original[m.start():m.end()]
    m = WELL_RANGE_RE.search(masked)
    if m:
        return '%s:%s' % (m.group(1).upper(), m.group(2).upper()), None
    m = WELL_ONE_RE.search(masked)
    if m:
        return m.group(1).upper(), None
    if WHOLE_RE.search(masked):
        return 'A1:H12', None
    return '', None



class SpanLedger:
    """显式记账：哪些 span 已经被哪个短语吃掉，剩余文本是什么。

    解析是逐条正则扫同一段文本，谁先匹配到谁就把数字拿走。两次踩的都是同一个坑：

      R2：「QC_MCA96 200ul SBS」里的 200 被当成体积
      R3：「目标板每孔 60 µL」里的 60 被当成体积（用户明说的是 40）

    本质是：**上一个短语消费掉的数字，被下一个短语当成了自己的答案**。
    所以把"消费"做成显式动作：consume() 之后这段文本在后续匹配里变成 §，
    remaining() 给出还剩什么，ledger() 给出谁吃了哪段（可随 IR 一起输出，便于复盘）。
    以后新增短语只要 consume() 自己的 span，就不会第三次踩。
    """

    def __init__(self, text: str):
        self.text = text
        self.buf = list(text)
        self.taken = []          # [(phrase, (s, e), why)]

    def consume(self, phrase: str, span, why: str = '') -> None:
        s, e = span
        for i in range(max(0, s), min(len(self.buf), e)):
            self.buf[i] = '§'
        self.taken.append((phrase, (s, e), why))

    def remaining(self) -> str:
        return ''.join(self.buf)

    def ledger(self):
        return [{'phrase': n, 'start': s[0], 'end': s[1], 'why': w,
                 'text': self.text[s[0]:s[1]]} for n, s, w in self.taken]


VOL_VERB_RE = re.compile(r'取|吸|加|转移|移液|分注|打进|放到|移到|挪到|量取|注入|每次')


def _pick_volume(led: 'SpanLedger', original: str, report: Dict):
    """体积只在**台账剩余文本**里找；多个候选时优先动作短语旁边的那个。"""
    rest = led.remaining()
    cands = list(VOL_RE.finditer(rest))
    if not cands:
        m = BARE_VOL_RE.search(rest)
        if m:
            v = float(m.group(1).replace(',', '.'))
            frag = original[m.start():m.end()]
            led.consume('volume', m.span(), '无单位体积')
            default(report, 'volume_unit', frag, v, '数字后面没有单位，按 µL 处理')
            return v, frag
        return None, ''
    if len(cands) > 1:
        def near(m):
            head = rest[max(0, m.start() - 8):m.start()]
            return 0 if VOL_VERB_RE.search(head) else 1
        cands.sort(key=lambda m: (near(m), m.start()))
        if near(cands[0]) > 0:
            warn(report, 'volume_ambiguous', original[cands[0].start():cands[0].end()],
                 _vol_of(cands[0]),
                 '这句里剩下 %d 个体积候选，按第一个执行' % len(cands))
    m = cands[0]
    led.consume('volume', m.span(), '转移体积')
    return _vol_of(m), original[m.start():m.end()]


def _parse_impl(text: str, instances: List[Dict]) -> Dict:
    """单段解析。多句切分后每段仍调 parse，所以"重复"按段生效。"""
    t = (text or '').strip()
    report = _blank({'text': t})
    if not t:
        report['unparsed'].append(
            '（空输入）没有可解析的内容；请写成「从 <耗材> 取 <体积> 到 <耗材> 的 <孔位>」')
        return report

    # 0) 需要上下文栈的说法：直接拒，不许"只做前半句当没事"
    m = CONTEXT_RE.search(t)
    if m:
        report['unparsed'].append(
            '这句话依赖上一步的上下文（出现「%s」），本工具没有上下文栈，拒绝执行。原文：%s'
            % (m.group(0), t))
        return report

    # 1) 多句组合
    clauses = [c for c in re.split(CLAUSE_SPLIT, t) if c and c.strip()]
    if len(clauses) > 1:
        for c in clauses:
            sub = parse(c, instances)
            for k in ('operations', 'notes', 'unparsed', 'warnings', 'defaults'):
                report[k].extend(sub.get(k) or [])
            for k in ('channels', 'change_tips', 'initial_volume_ul'):
                if report.get(k) is None and sub.get(k) is not None:
                    report[k] = sub[k]
            for k in ('wells', 'source', 'dest', 'volume_ul'):
                if not report.get(k) and sub.get(k):
                    report[k] = sub[k]
        return report

    # 2) 认名 -> 屏蔽名字 -> 再抽体积（名字里的 200ul / 300ml 不是体积）
    hits = _scan_mentions(t, instances)
    masked = _mask(t, [(s, e) for s, e, _ in hits])
    mentioned = [inst for _s, _e, inst in hits]

    # 3) 台账：名字已屏蔽；再把**每一处**「每孔 X µL」整段消费掉
    #    它们只是液量/预加量，不是本句的转移体积。
    #    以前只屏蔽了第一个「每孔」，于是"源板每孔 300，目标板每孔 60，取 40"里的 60
    #    接管了 volume_ul —— 用户明说的 40 被顶掉，还 ok=True 零提示。
    led = SpanLedger(masked)
    dest_spans = [(m.start(), m.end()) for m in DEST_INIT_RE.finditer(masked)]
    src_inits, dest_inits = [], []
    for m in INIT_RE.finditer(masked):
        is_dest = any(s <= m.start() < e for s, e in dest_spans)
        (dest_inits if is_dest else src_inits).append(_vol_of(m))
        led.consume('init', m.span(), '每孔液量/预加量')
    report['initial_volume_ul'] = src_inits[0] if src_inits else None
    report['dest_initial_ul'] = dest_inits[0] if dest_inits else None

    # 4) 体积：只在台账剩余文本里找（动作短语优先）
    vol, vol_frag = _pick_volume(led, t, report)
    report['span_ledger'] = led.ledger()

    # 4) 通道 / 枪头
    chan, chan_explicit = 8, False
    m = CHAN_RE.search(masked)
    if m:
        chan, chan_explicit = int(m.group(1)), True
    elif re.search(r'单通道|single.?channel', masked, re.IGNORECASE):
        chan, chan_explicit = 1, True
    tips = None
    if NO_TIPS_RE.search(masked):
        tips = False
    elif TIPS_RE.search(masked):
        tips = True

    # 5) 孔位（认不出就拒）
    wells, well_err = _parse_wells(masked, t)
    if well_err:
        report['unparsed'].append(well_err)
        return report

    if not wells and not well_err:
        m = WELL_INDEX_RE.search(masked)
        if m:
            idx = int(m.group(1))
            if 1 <= idx <= 96:
                c, r = divmod(idx - 1, 8)
                wells = '%s%d' % ('ABCDEFGH'[r], c + 1)
                default(report, 'wells', t[m.start():m.end()], wells,
                        '孔位是纯数字序号，按 96 孔板列优先换算成孔名')

    # 6) 源 / 目标
    src = mentioned[0] if mentioned else None
    dst = mentioned[1] if len(mentioned) >= 2 else None
    src_tok = dst_tok = ''
    m_from = FROM_RE.search(masked)
    if m_from:
        src_tok = m_from.group(1)
    m_to = TO_RE.search(masked)
    if m_to:
        dst_tok = m_to.group(1)
    if not mentioned:
        if src_tok:
            src = match_name(src_tok, instances)
        if dst_tok:
            dst = match_name(dst_tok, instances)
    elif len(mentioned) == 1:
        # 只认出一个名字时，按它在句中的位置判断是源还是目标；
        # 否则「从 <不存在的板> 取 … 到 <真板>」会把两边都当成没认出（归因就错了）
        inst = mentioned[0]
        pos = next((s for s, _e, i in hits if i is inst), 0)
        if m_to is not None and pos >= m_to.start():
            dst = inst
            src = match_name(src_tok, instances) if src_tok else None
        else:
            src = inst
            dst = match_name(dst_tok, instances) if dst_tok else None

    def op(kind, **kw):
        d = {'op': kind, 'channels': chan, 'change_tips': tips}
        d.update({k: v for k, v in kw.items() if v is not None})
        report['operations'].append(d)
        return d

    uses_wells = False
    if WASH_RE.search(masked):
        m = CYCLE_RE.search(masked)
        cyc = int(m.group(1)) if m else 3
        op('wash', cycles=cyc)
        report['notes'].append('洗针 %s 次（原语级，不改变枪头状态）' % cyc)
    elif MIX_RE.search(masked):
        m = CYCLE_RE.search(masked)
        if src is None:
            report['unparsed'].append('混匀需要指定耗材（"混匀 <耗材> 的 A1:H1 5 次"）')
        else:
            uses_wells = True
            op('mix', labware=src['name'], wells=wells or 'A1:H1',
               cycles=int(m.group(1)) if m else 5, volume_ul=vol)
    elif MOVE_RE.search(masked):
        if src is None or dst is None:
            report['unparsed'].append('搬板需要同时认出源和目标（"把 X 搬到 Y"）')
        else:
            op('move', to=dst['name'])
            report['operations'][-1]['from'] = src['name']
    elif DIL_RE.search(masked):
        levels = 3
        m = LEVELS_RE.search(masked)
        if m:
            levels = int(m.group(1))
        chain = mentioned if len(mentioned) >= 2 else ([src] if src else [])
        if len(chain) < 2:
            report['unparsed'].append('梯度稀释需要一条至少两站的链路（用 -> 连接）')
        else:
            uses_wells = True
            kw = {'chain': [c['name'] for c in chain], 'wells': wells or 'A1:H1',
                  'volume_ul': vol, 'levels': levels}
            pre = report.get('dest_initial_ul')
            if pre:
                # 「目标板每孔 X µL」= 目标孔先加稀释液（Dilute.py 的 pip_dilutant）。
                # 以前它只活在 IR 里、产物里一次都不出现 —— 浓度全错还不吭声。
                kw['prefill'] = pre
                kw['prefill_target'] = chain[-1]['name']
                pm = PREFILL_SRC_RE.search(masked)
                cand = None
                for g in (pm.groups() if pm else ()):
                    if g:
                        cand = match_name(g, instances)
                        break
                if cand is not None:
                    kw['prefill_from'] = cand['name']
                    report['notes'].append('预加稀释液：从 %s 取 %s µL 预加到 %s'
                                           % (cand['name'], pre, chain[-1]['name']))
                else:
                    kw['prefill_from'] = chain[0]['name']
                    default(report, 'prefill_source', '（整句未写稀释液来源）',
                            chain[0]['name'],
                            '预加稀释液的来源没写，按链首 %s 取 %s µL 预加到 %s；'
                            '如果稀释液在别的耗材，请写成「稀释液从 <耗材>」'
                            % (chain[0]['name'], pre, chain[-1]['name']))
            # 梯度稀释复用同一组枪头会带液串孔：没写就按"每跳换头"执行并出声
            if tips is None:
                tips = True
                default(report, 'change_tips', '（整句未写换枪头）', True,
                        '梯度稀释默认每一跳都换枪头（复用会带液串孔）；要复用请写「不换枪头」')
            elif tips is False:
                warn(report, 'tip_reuse_series', t, '不换枪头',
                     '梯度稀释整条链复用同一组枪头会带液串孔；如确需复用请确认')
            op('dilution_series', **kw)
            report['notes'].append('梯度稀释：链上 %d 块板 = %d 次转移（级别 %d 为标注）'
                                   % (len(chain), len(chain) - 1, levels))
    elif DIST_RE.search(masked):
        chain = mentioned if mentioned else ([src] if src else [])
        if src is None or len(chain) < 2:
            report['unparsed'].append('分装需要 源 + 至少两个目标（用逗号或 -> 连接）')
        else:
            uses_wells = True
            op('dispense_series', **{
                'from': src['name'],
                'targets': [{'labware': c['name'], 'wells': wells or 'A1:H1'}
                            for c in chain[1:]],
                'wells': wells or 'A1:H1', 'volume_ul': vol})
    elif POOL_RE.search(masked):
        uses_wells = True
        srcs = mentioned[:-1] if len(mentioned) >= 2 else []
        dest = mentioned[-1] if mentioned else None
        if not srcs or dest is None:
            report['unparsed'].append('汇总需要 至少两个源 + 一个目标（用 、 或 -> 连接）')
        else:
            vols = []
            vm = VOLS_RE.search(masked)
            if vm:
                vols = [float(x.strip().replace(',', '.'))
                        for x in re.split(r'[,、]', vm.group(1)) if x.strip()]
            start = (wells.split(':')[0] if wells else 'A1') or 'A1'
            lt = lw.lookup(guess_type(dest)[0])
            planned, err = [], None
            for i, s in enumerate(srcs):
                # 边界检查：每个源从 start 起依次占一个孔位（上游 Pool.py 的 cur_pos 递增）；
                # 越界就报错 —— 越界回绕 A1 等于把样本倒进另一个孔还不报错。
                w = offset_well(start, i, lt)
                if w is None:
                    err = ('汇总的目标孔越界：从 %s 起第 %d 个孔超出目标板孔数'
                           '（或目标板型号认不出）。原文：%s' % (start, i + 1, t))
                    break
                v = vols[i] if i < len(vols) else vol
                planned.append((s['name'], v))
            if err:
                report['unparsed'].append(err)
            else:
                # 池化：所有源都排进**同一个目标孔/同一段孔位**（PyTecanFluent
                # Pool.py::add_dest：同名样本进同一孔），不是每源一个新孔。
                for nm, v in planned:
                    op('transfer', **{'from': nm, 'to': dest['name'],
                                      'wells': wells or 'A1', 'volume_ul': v})
                report['notes'].append(
                    '汇总 %d 个源到 %s 的 %s（同一个孔，累计 %s µL）'
                    % (len(planned), dest['name'], wells or 'A1',
                       ('%g' % sum(v for _nm, v in planned if v is not None))
                       if all(v is not None for _nm, v in planned) else '?'))
    elif TRANSFER_RE.search(masked) or (src and dst):
        uses_wells = True
        if src is None or dst is None:
            avail = [i['name'] for i in (instances or [])
                     if str(i.get('functional_group') or '').startswith('Labware.')][:6]
            # 归因要指向**根因**："名字写出来了但台面上没有"和"压根没写"是两回事
            miss = []
            if src is None and src_tok:
                miss.append('源 %r' % src_tok)
            if dst is None and dst_tok:
                miss.append('目标 %r' % dst_tok)
            if miss:
                msg = ('耗材绑不上台面：%s 在台面上找不到（可用耗材例如：%s）'
                       % ('、'.join(miss), '、'.join(avail) if avail else '（未提供台面）'))
            else:
                msg = ('转移需要同时认出源和目标（"从 X ... 到 Y"）；'
                       '台面上可用的耗材例如：%s'
                       % ('、'.join(avail) if avail else '（未提供台面）'))
            report['unparsed'].append(msg)
        elif src['name'] == dst['name']:
            report['unparsed'].append(
                '源和目标绑到了同一块耗材（%s）：吸了再排回同一孔等于没做，拒绝生成'
                % src['name'])
        else:
            op('transfer', **{'from': src['name'], 'to': dst['name'],
                              'wells': wells or 'A1', 'volume_ul': vol})
    else:
        report['unparsed'].append(
            '没认出操作类型。支持：转移 / 梯度稀释 / 分装 / 汇总 / 混匀 / 搬板 / 洗针；'
            '可以这样说：「从 QC_96 Well Flat 取 100 µL 到 QC_96 Well Flat_2 的 A1:H1，8 通道」')

    # 7) 兜底：孔位/通道没写但这条操作确实要用
    if report['operations'] and uses_wells and not wells:
        op_wells = report['operations'][0].get('wells') or 'A1'
        report['operations'][0]['wells'] = op_wells
        wells = op_wells          # 报告头也要一致，别头说 wells= 空、产物却有孔位
        default(report, 'wells', '（整句未写孔位）', op_wells, '未写孔位，按 A1 处理')
    # 只有"真的用到通道"的操作才提示通道默认值：洗针/搬板跟通道数无关，
    # 在那儿提示等于制造噪音（验收 D02 明确点了这条）
    uses_chan = any(o['op'] in ('transfer', 'dilution_series', 'dispense_series', 'mix')
                    for o in report['operations'])
    if report['operations'] and uses_chan and not chan_explicit:
        default(report, 'channels', '（整句未写通道数）', chan, '未写通道数，按 8 通道处理')

    # 8 通道盖 1 个孔：8 个通道吸同一个孔物理上不成立，执行层会降成 1 通道。
    # 以前这句解释只躺在 meta.notes 里（stdout 零提示）→ 现在走统一入口出声。
    # op 里的 channels 保留用户原话（8），产物按孔位数降级，两者都有据可查。
    for o in report['operations']:
        w = o.get('wells') or ''
        n_wells = len(lw.parse_well_list(w)) if w else 0
        if n_wells and (o.get('channels') or 1) > n_wells:
            default(report, 'channels', w, n_wells,
                    '这句写了 %d 通道但只有 %d 个孔，执行时按 %d 通道'
                    '（8 个通道吸同一个孔不成立）'
                    % (o.get('channels'), n_wells, n_wells))
            break

    report['volume_ul'] = vol
    report['channels'] = chan
    report['wells'] = wells
    report['change_tips'] = tips
    report['source'] = src['name'] if src else None
    report['dest'] = dst['name'] if dst else None

    if NEG_NUM_RE.search(t):
        report['unparsed'].append(
            '体积不能为负：原话里出现了负数量（%s），拒绝生成'
            % NEG_NUM_RE.search(t).group(0).strip())
        report['operations'] = []

    if len(report['operations']) == 1:
        hits2 = [nm for nm, rx in (('洗针', WASH_RE), ('混匀', MIX_RE), ('搬板', MOVE_RE),
                                   ('梯度稀释', DIL_RE), ('分装', DIST_RE),
                                   ('汇总', POOL_RE), ('转移', TRANSFER_HINT_RE))
                 if rx.search(masked)]
        if len(hits2) > 1:
            warn(report, 'multi_action', t, report['operations'][0]['op'],
                 '这一句里同时出现 %s，只解析了 %s；请用「然后 / 最后 / ；」分隔'
                 % ('、'.join(hits2), report['operations'][0]['op']))
    return report


# ------------------------------------------------------------------ 组装

def _capacity_token(name):
    """"QC_MCA96 1000ul SBS_2" -> "1000ul"（用于判断两个枪头盒是不是同一型号）。"""
    m = re.search(r"(\d+)\s*(?:ul|µl|uL|ml|mL)", name or "", re.I)
    return m.group(0).lower().replace(" ", "") if m else ""


def _sibling_tip_boxes(instances, primary_name):
    """与 primary 同功能组、同容量的**其它**枪头盒（换盒时用）。

    为什么要这个：混用 8 通道 / 96 通道时，一个 96 位盒先被 8 通道那步用掉几个位，
    再接 96 通道就不够（真实约束），得能换到同型号的第二盒。
    """
    prim = next((i for i in instances or [] if i.get("name") == primary_name), None)
    if prim is None:
        return []
    fg = str(prim.get("functional_group") or "")
    cap = _capacity_token(primary_name)
    out = []
    for i in instances or []:
        nm = i.get("name") or ""
        if not nm or nm == primary_name:
            continue
        if str(i.get("functional_group") or "") != fg:
            continue
        if cap and _capacity_token(nm) != cap:
            continue
        out.append(nm)
    return out


def build_protocol(report: Dict, instances: List[Dict], name: str = '') -> Tuple[Protocol, Dict]:
    """expand-spec -> Protocol（含 labware 声明），可直接写 .gwl。"""
    used: List[Dict] = []
    seen = set()

    def touch(nm):
        inst = match_name(nm, instances)
        if inst is None:
            return None
        if inst['uid'] not in seen:
            seen.add(inst['uid'])
            used.append(inst)
        return inst['name']

    for o in report['operations']:
        if o.get('from'):
            touch(o['from'])
        to = o.get('to')
        if isinstance(to, list):
            for x in to:
                touch(x[0] if isinstance(x, list) else x)
        elif to:
            touch(to)
        for nm in (o.get('chain') or []):
            touch(nm)
        if o.get('labware'):          # mix 之类直接挂耗材名的操作
            touch(o['labware'])
        for t in (o.get('targets') or []):
            touch(t.get('labware'))

    p = Protocol(name=name or 'from natural language', description=report['text'])
    slot = 1
    assumed = {}
    for inst in used:
        ltype, why = guess_type(inst)
        assumed[inst['name']] = dict(type=ltype, why=why, size=inst['size'])
        p.labware.append(Labware(label=inst['name'], ltype=ltype, slot=slot, rotation=0))
        slot += 1

    def pick(pred, why):
        for i in used:
            if pred(i):
                return i['name'], 'mentioned'
        for i in instances:
            if pred(i):
                # auto-added to the protocol below
                if i['uid'] not in seen:
                    seen.add(i['uid'])
                    used.append(i)
                    assumed[i['name']] = dict(type=guess_type(i)[0], why=guess_type(i)[1] + ' (auto)',
                                              size=i['size'])
                    p.labware.append(Labware(label=i['name'], ltype=guess_type(i)[0],
                                             slot=len(p.labware) + 1, rotation=0))
                return i['name'], 'auto'
        return '', 'missing'

    NOT_A_BOX = ('nest', 'segment', 'runner', 'plate', 'hotel', 'trough', 'chute',
                 'stack', 'waste', 'adapter')

    # ---------------- 枪头盒：按 functional_group 判定，按执行臂 + 容量匹配 ----------------
    # 历史 bug：以前用 `55 <= size[2] <= 110`（盒**高**）筛枪头盒。FCA 枪头盒
    # （`QC_FCA 200ul` 等）只有 16.3 mm 高 —— 它坐在 94 mm 高的 FCA DiTi Nest 上 ——
    # 被这个高度条件全过滤掉了，只剩 MCA96 的 106 mm 大盒。于是 8 通道 LiHa 被绑到
    # `QC_MCA96 1000ul SBS`，而该实例 mesh_guid 为空、场景里**没有几何**，
    # 画面上就是"吸头插进空气里"。
    FG_FCA, FG_MCA = 'Labware.FCA DiTi', 'Labware.MCA96 DiTi'

    def is_tip(i):
        nm = i['name'].lower()
        if any(w in nm for w in NOT_A_BOX):
            return False
        fg = str(i.get('functional_group') or '')
        if fg:
            return fg in (FG_FCA, FG_MCA)
        # 老 IR / 没有 functional_group：退回"名字 + 能被目录识别成 tips 型号"
        if not ('diti' in nm or 'tip' in nm or 'sbs' in nm):
            return False
        t = lw.lookup(guess_type(i)[0] or '')
        return bool(t is not None and t.kind == 'tips')

    def cap_ul(i):
        m = re.match(r'(\d+)\s*(?:ul|µl|ml)', _capacity_token(i['name']) or '')
        if not m:
            return 0.0
        v = float(m.group(1))
        return v * 1000.0 if 'ml' in (_capacity_token(i['name']) or '').lower() else v

    chan = int(report.get('channels') or 8)
    vol = float(report.get('volume_ul') or 0.0)
    want_fg = FG_MCA if chan >= 96 else FG_FCA
    boxes = [i for i in instances if is_tip(i)]

    def tip_score(i):
        fg = str(i.get('functional_group') or '')
        family = 0 if fg == want_fg else 1          # 执行臂匹配：8/1 通道 -> FCA，96 -> MCA96
        geom = 0 if i.get('mesh_guid') else 1        # 有几何才画得出来
        c = cap_ul(i)
        if family == 0 and fg == FG_MCA:
            # MCA96 的盒子按"盒型"匹配而不是按体积：本工作区只有两盒同型号 1000 µL
            # 96 位盒（`...1000ul SBS` / `..._2`），换盒重试的语义依赖这两盒成对存在
            # （tools/test_pipeline.py 的"换盒/超量"两条用例就是钉这个）。
            return (family, geom, 0, -c, -i['size'][2])
        # 装得下的里面取最小的；装不下就取最大的
        return (family, geom, 0 if (c and c >= vol) else 1,
                c if (c and c >= vol) else -c, -i['size'][2])

    ranked = sorted(boxes, key=tip_score)
    tip_box, tip_why = '', 'missing'
    if ranked:
        best = ranked[0]
        fg_best = str(best.get('functional_group') or '')
        noshape = [i for i in ranked if str(i.get('functional_group') or '') == fg_best
                   and not i.get('mesh_guid')]
        if not best.get('mesh_guid') and noshape:
            # 场景里这条臂的枪头盒全部没有几何（MCA96 盒就是这样）：只能退回去，
            # 但**必须出声**——不然又变成"吸头插进空气里"。
            warn(report, 'tip_box_no_geometry', best['name'], best['name'],
                 '场景里没有 %s 的几何（mesh_guid 为空），取枪头会画在盒子外面；'
                 '请补该组件的网格' % fg_best)
            report['tip_box_note'] = 'no-geometry fallback: %s' % best['name']
        # 走 pick()：它负责把实例登记进 protocol.labware（直接赋值会漏声明）
        tip_box, tip_why = pick(lambda i, _n=best['name']: i['name'] == _n, 'tip box')
    else:
        report['tip_box_note'] = 'no tip box found'

    def is_waste(i):
        nm = i['name'].lower()
        return ('chute' in nm or 'waste' in nm) and i['size'][2] >= 40

    # ---- 废液/丢头目标：**必须**是「丢枪头槽」，不能随便挑一个叫 waste 的
    # 台面上同时有 `QC_FCA Thru Deck Waste Chute`（高 265，穿透台面的滑槽，
    # xcmp cavities 里 tips_per_well=8，就是设计用来丢枪头的）和
    # `QC_Wash Station Waste`（高 100，清洗站的废液盒）。两者都满足 size[2]>=40，
    # 先前是"instances 里谁先出现就用谁"—— 靠列表顺序，不可解释。现在给出排序规则：
    #   1) label 含 'chute' 优先（Tecan 管丢枪头槽叫 Waste Chute）；
    #   2) 离**作业区**（本协议已用到的耗材中心的中位数）更近的优先；
    #   3) 名字兜底，保证同一句话每次选同一个（test_determinism 依赖）。
    def _waste_cands():
        return [i for i in instances if is_waste(i)]

    def _work_center():
        pts = [[float(i['pos'][0]) + float(i['size'][0]) / 2.0,
                float(i['pos'][1]) + float(i['size'][1]) / 2.0]
               for i in used if i.get('size') and float(i['size'][0]) > 0]
        if not pts:
            return None
        xs = sorted(p[0] for p in pts)
        ys = sorted(p[1] for p in pts)
        return xs[len(xs) // 2], ys[len(ys) // 2]

    def waste_score(i):
        nm = i['name'].lower()
        cx = float(i['pos'][0]) + float(i['size'][0]) / 2.0
        cy = float(i['pos'][1]) + float(i['size'][1]) / 2.0
        wc = _work_center()
        dist = (((cx - wc[0]) ** 2 + (cy - wc[1]) ** 2) ** 0.5) if wc else 0.0
        return (0 if 'chute' in nm else 1, round(dist, 1), nm)

    _wc = [i for i in _waste_cands()]
    _wc.sort(key=waste_score)
    waste, waste_why = pick(
        (lambda i, _n=_wc[0]['name']: i['name'] == _n) if _wc else is_waste, 'waste')
    report['waste_candidates'] = [
        {'name': i['name'], 'rank': waste_score(i), 'size': i['size'],
         'why': 'chute' if 'chute' in i['name'].lower() else 'waste'}
        for i in _wc]
    report['tip_box_source'] = tip_why
    report['waste_source'] = waste_why
    spec = dict(operations=report['operations'], tip_box=tip_box, waste=waste,
                drop_tips_at_end=True)
    # 把同型号的**其它**枪头盒也声明进协议：混用 8/96 通道时一个盒不够，expand 会换盒重试
    prim = next((l for l in p.labware if l.label == tip_box), None)
    if prim is not None:
        slot = max((l.slot or 0) for l in p.labware) if p.labware else 0
        for nm in _sibling_tip_boxes(instances, tip_box):
            if p.labware_by_label(nm) is None:
                slot = (slot % 32) + 1
                p.labware.append(type(prim)(label=nm, ltype=prim.ltype, slot=slot, rotation=0))
    if report.get('dest_initial_ul'):
        dst = report.get('dest')
        if dst:
            d = p.meta.setdefault('initial_volume_ul', {})
            d[dst] = float(report['dest_initial_ul'])
    if report.get('initial_volume_ul'):
        src = report.get('source')
        if src:
            d = p.meta.setdefault('initial_volume_ul', {})
            d[src] = float(report['initial_volume_ul'])
    elif report.get('source') and any(
            o['op'] in ('transfer', 'dilution_series', 'dispense_series')
            for o in (report.get('operations') or [])):
        # 没给源板每孔液量：以前等于按 0 µL 处理 -> validate 报 insufficient_liquid，
        # 整板转移被整批误拒（验收 C10/D06/I01/J02）。现在按该型号孔容量上限兜底，
        # 但**必须出声**（这是默认值，不是测量值）。
        src = report['source']
        inst = match_name(src, instances)
        ltype = guess_type(inst)[0] if inst else ''
        lt = lw.lookup(ltype)
        if lt is not None and lt.capacity_ul:
            d = p.meta.setdefault('initial_volume_ul', {})
            d[src] = float(lt.capacity_ul)
            default(report, 'initial_volume', '（整句未写源板每孔液量）',
                    lt.capacity_ul,
                    '未给源板初始液量，按 %s 的孔容量上限 %.0f µL 估算'
                    % (ltype, lt.capacity_ul))
    # 统一的提示通道：谁改了什么、原文哪段、改成什么，全部随 IR 一起带走
    p.meta['nl_warnings'] = list(report.get('warnings') or [])
    p.meta['nl_unparsed'] = list(report.get('unparsed') or [])
    report['assumed_types'] = assumed
    report['tip_box'] = tip_box
    report['waste'] = waste
    return p, spec
