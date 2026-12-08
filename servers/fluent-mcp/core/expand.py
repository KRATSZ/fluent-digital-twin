"""高阶操作展开：把「我要做一次转移」翻译成底层原语序列。

AI 不需要拼 get_tips/aspirate/dispense/drop_tips，只要说：

    {"op": "transfer", "from": "Src", "to": "Dst", "wells": "A1:H1",
     "volume_ul": 100, "channels": 8, "change_tips": true}

我们负责展开成正确的原语序列，并处理好枪头状态。

支持的高阶操作：
    transfer          单次转移（吸一处、排一处）
    dilution_series   梯度稀释链（Src -> A -> B -> C，可指定比例）
    dispense_series   一处吸、多处排（如分装）
"""

from __future__ import annotations

from typing import Dict, List, Optional

from . import labware as lw
from .ir import Protocol, Labware, Step


class ExpandError(ValueError):
    pass


# ---------------- 枪头记账 ----------------
class TipState:
    """跟踪当前装了几个枪头、用的是哪个盒子、丢头丢到哪儿。

    丢头去向（第 83 轮）：
      * **废弃**（换头流程里的每一次丢、以及复用流程跑完的丢）→ 废液槽 ``waste``
        （Tecan 的 "Tip Chute"）。以前一律 ``labware=self.box``（"放回枪头盒"），
        画面上枪头是在盒子上方**原地消失**，不是掉进槽里。
      * **放回**（复用枪头 + 运行结束 + 明确要放回 = Tecan 的 "Set Tips Back"）→ 枪头盒。
      这一条由 ``set_tips_back_at_end()`` 决定，见下。
    """

    def __init__(self, waste: str = "") -> None:
        self.mounted = 0
        self.box: Optional[str] = None
        self.waste = waste or ""
        self.used_from_box: Dict[str, int] = {}
        self.indexes: List[int] = []

    @property
    def can_pipette(self) -> bool:
        return self.mounted > 0

    def _drop_to(self, to_box: bool) -> str:
        """丢头的目标耗材：默认废液槽；没有废液槽 / 明确要放回 -> 枪头盒。"""
        if to_box or not self.waste:
            return self.box or ""
        return self.waste

    def get(self, box: str, n: int, capacity: int = 0) -> List[Step]:
        out: List[Step] = []
        if self.mounted == n and self.box == box:
            return out                      # 已经装好同样的枪头，不用再取
        if self.mounted:
            # 换盒前把旧枪头丢掉：这是**废弃**，去废液槽
            out.append(Step(op="drop_tips", labware=self._drop_to(False)))
            self.mounted = 0
        start = self.used_from_box.get(box, 0)
        if capacity and start + n > capacity:
            # 枪头盒用完必须报错：以前会静默给出超出盒子的序号（192 根从 96 位盒里拿）
            raise ExpandError(
                "枪头不够：盒子 %r 只有 %d 个位，已用 %d，这次还要 %d"
                % (box, capacity, start, n))
        idx = list(range(start, start + n))
        self.used_from_box[box] = start + n
        out.append(Step(op="get_tips", labware=box, channels=n, tip_indexes=idx))
        self.mounted = n
        self.box = box
        self.indexes = idx
        return out

    def drop(self, to_box: bool = False) -> List[Step]:
        """丢头。``to_box=True`` = 放回枪头盒（Set Tips Back），否则进废液槽。"""
        if not self.mounted:
            return []
        # 丢头步骤带上**丢之前挂着几个**（channels）：stage.build() 用它兜底判断
        # 「这条臂到底有没有枪头」。96 通道的丢头以前不带 channels，被误判成 LiHa。
        n = self.mounted
        self.mounted = 0
        return [Step(op="drop_tips", labware=self._drop_to(to_box), channels=n)]


def _reuse_only(ops: List[Dict]) -> bool:
    """整份协议是不是「只复用一组枪头」：所有 transfer/dilution 都显式 change_tips=False。"""
    saw = False
    for op in ops:
        kind = (op.get("op") or "").strip().lower()
        if kind in ("transfer", "dilution_series"):
            saw = True
            if op.get("change_tips") is not False:
                return False
    return saw


def set_tips_back_at_end(spec: Dict) -> bool:
    """运行结束时那一次丢头，是「放回枪头盒」还是「丢进废液槽」。

    * spec 里显式给了 ``set_tips_back``（别名 ``put_tips_back``）就听它的；
    * 没给时：**复用枪头 + 运行结束** = Tecan 的 Set Tips Back -> 放回盒；
      换头流程（任何一步 change_tips 为真/缺省）-> 全部丢进废液槽。
    """
    for key in ("set_tips_back", "put_tips_back", "return_tips"):
        if spec.get(key) is not None:
            return bool(spec[key])
    return _reuse_only(spec.get("operations") or [])


# ---------------- 展开 ----------------
def expand(protocol: Protocol, spec: Dict) -> Protocol:
    """在已声明 labware 的 protocol 上，按 spec 追加展开后的原语步骤。

    spec:
        {
          "tip_box": "TipRack1[001]",
          "waste": "Waste[001]",
          "operations": [ {...}, ... ]
        }
    """
    ops = spec.get("operations") or []
    tip_box = spec.get("tip_box") or _guess_tip_box(protocol)
    waste = spec.get("waste") or ""

    tips = TipState(waste=waste)
    steps: List[Step] = protocol.steps
    # 运行结束那一次丢头去哪儿：换头流程 -> 废液槽；复用枪头 + 结束 -> 放回盒
    back_at_end = set_tips_back_at_end(spec)
    protocol.meta["drop_targets"] = {
        "discard": ('waste:%s' % waste) if waste else ('tip_box:%s' % tip_box),
        "set_tips_back_at_end": bool(back_at_end),
    }

    for i, op in enumerate(ops):
        kind = (op.get("op") or "").strip().lower()
        if kind == "transfer":
            steps.extend(_transfer(protocol, tips, op, tip_box, waste, i))
        elif kind == "dilution_series":
            steps.extend(_dilution(protocol, tips, op, tip_box, waste, i))
        elif kind == "dispense_series":
            steps.extend(_dispense_series(protocol, tips, op, tip_box, waste, i))
        elif kind in ("get_tips", "drop_tips", "aspirate", "dispense",
                      "mix", "move", "wash"):
            if kind == "move" and tips.mounted:
                # 搬板前先丢掉头上的枪头：夹爪搬板期间头上挂着枪头既不合规程，
                # 动画里也会出现"搬板时 LiHa 还插着枪头"的穿模。
                # 去向按协议模式：换头流程 -> 废液槽；复用枪头 -> 放回盒（Set Tips Back）。
                steps.extend(tips.drop(to_box=back_at_end))
            steps.append(_passthrough(op))
        else:
            raise ExpandError(
                f"未知操作 {kind!r}（支持：transfer / dilution_series / dispense_series / "
                f"get_tips / drop_tips / aspirate / dispense / mix / move / wash）")

    if op_ends_with_tips(spec):
        # 结束时的丢头：复用枪头 -> 放回盒（Set Tips Back）；否则进废液槽
        steps.extend(tips.drop(to_box=back_at_end))
    protocol.steps = steps
    return protocol


def op_ends_with_tips(spec: Dict) -> bool:
    return bool(spec.get("drop_tips_at_end", True))


def _guess_tip_box(p: Protocol) -> str:
    for l in p.labware:
        t = lw.lookup(l.ltype)
        if t is not None and t.kind == "tips":
            return l.label
    raise ExpandError("协议里没有枪头盒，请在 spec 里指定 tip_box")


def _chan(op: Dict) -> int:
    return int(op.get("channels") or 8)


def _wells(op: Dict) -> str:
    w = op.get("wells") or ""
    if not w:
        raise ExpandError(f"操作 {op.get('op')!r} 缺少 wells")
    return w


def _tip_boxes(p, channels, default):
    """按通道数给出**候选枪头盒**（同型的多个盒子都算），优先匹配器件类型。"""
    want_mca = (channels or 0) >= 96
    preferred, others = [], []
    for lab in p.labware:
        t = lw.lookup(lab.ltype or '')
        name = (t.name if t else '') + ' ' + (lab.ltype or '')
        is_mca = 'MCA96 DiTi' in name
        is_fca = ('FCA' in name) and not is_mca
        if is_mca or is_fca:
            (preferred if (want_mca == is_mca) else others).append(lab.label)
    out = preferred + others
    # 与默认盒**同型号**的优先（1000ul 用完了先试另一盒 1000ul，而不是换成 200ul）
    if default:
        dl = None
        for lab in p.labware:
            if lab.label == default:
                dl = lab.ltype
                break
        if dl:
            out.sort(key=lambda lb: 0 if any(
                l.label == lb and l.ltype == dl for l in p.labware) else 1)
        if default not in out:
            out.append(default)
    return out


def _get_tips(p, tips, n, default_box):
    """取枪头；当前盒子不够就换同型盒子再试，全都不够才报错。"""
    errors = []
    for box in _tip_boxes(p, n, default_box):
        try:
            return tips.get(box, n, _box_capacity(p, box))
        except ExpandError as ex:
            errors.append(str(ex))
    raise ExpandError(errors[0] if errors else '没有可用的枪头盒')


def _box_capacity(p, box_label):
    """枪头盒容量：从耗材类型的标称孔数推（拿不到就给 0，表示不检查）。"""
    lab = p.labware_by_label(box_label) if box_label else None
    if lab is None:
        return 0
    t = lw.lookup(lab.ltype or '')
    if t is None:
        return 0
    try:
        return int(t.well_count or 0)
    except Exception:
        return 0


def split_by_channels(wells: str, n: int) -> List[str]:
    """按"整列"分组，再把**若干列**并成一步，使一步的孔数不超过通道数 n。

    历史：8 通道一次最多盖一列（A1..H1），整板 A1:H12 应当生成 12 步而不是 96 条逐孔记录。

    第 83 轮修：以前只按列切、且每步仍按 `n` 根取枪头 —— 96 通道整板时
    每列只有 8 孔，却要取 96 根，永远"枪头不够"。正确规则是**按列合并**：
    一个 96 通道头同时盖 12 列，应合成 **1 步 96 孔**。
    """
    names = lw.parse_well_list(wells)
    if not names or n <= 0:
        return [wells]
    cols: Dict[str, List[str]] = {}
    order: List[str] = []
    for w in names:
        m = ''.join(ch for ch in w if ch.isdigit())
        if m not in cols:
            cols[m] = []
            order.append(m)
        cols[m].append(w)

    per_step = max(1, n // 8)          # 8 通道头 = 1 列/步；96 通道头 = 12 列/步
    groups: List[str] = []
    for i in range(0, len(order), per_step):
        chunk: List[str] = []
        for c in order[i:i + per_step]:
            chunk.extend(cols[c])
        # 按 n 切块（**不能截断**：以前 chunk[:n] 会把 1 通道时的 7 个孔悄悄丢掉）
        for j in range(0, len(chunk), n):
            groups.append(','.join(chunk[j:j + n]))
    return groups or [wells]


def _transfer(p: Protocol, tips: TipState, op: Dict, tip_box: str,
              waste: str, idx: int) -> List[Step]:
    src, dst = op.get("from"), op.get("to")
    if not src or not dst:
        raise ExpandError(f"transfer 缺少 from/to（第 {idx} 个操作）")
    for lab in (src, dst):
        if p.labware_by_label(lab) is None:
            raise ExpandError(f"transfer 引用了台面上不存在的耗材 {lab!r}")

    n = _chan(op)
    vol = float(op.get("volume_ul") or 0)
    wells = _wells(op)
    # 通道数不能多于孔位数：8 通道盖 1 个孔等于让 8 个通道吸同一个孔，物理上不成立
    # （也会让校验算出 8 倍体积而误报"液体不足"）
    n_wells = len(lw.parse_well_list(wells)) if wells else 0
    if n_wells and n > n_wells:
        p.meta.setdefault('notes', []).append(
            '通道数 %d 超过孔位数 %d，按 %d 通道执行' % (n, n_wells, n_wells))
        n = n_wells
    out: List[Step] = []

    change = op.get("change_tips")
    if change is None:
        change = True                     # 默认每次转移换枪头（最安全）

    dst_wells = op.get("to_wells") or wells
    src_groups = split_by_channels(wells, n)
    dst_groups = split_by_channels(dst_wells, n)
    if len(dst_groups) != len(src_groups):
        dst_groups = (dst_groups + [dst_groups[-1]] * len(src_groups))[:len(src_groups)]

    if not change:
        # 不换枪头：整段只取一次，后面所有列复用同一组枪头
        if not tips.can_pipette:
            out.extend(_get_tips(p, tips, n, tip_box))
        for sg, dg in zip(src_groups, dst_groups):
            out.append(Step(op="aspirate", labware=src, wells=sg,
                            volume_ul=vol, channels=n, tip_indexes=list(tips.indexes)))
            out.append(Step(op="dispense", labware=dst, wells=dg,
                            volume_ul=vol, channels=n, tip_indexes=list(tips.indexes)))
        return out

    # 换枪头：**每一列都要单独取/丢**（第三轮之前把取/丢放在循环外，整板 12 列只取了 1 次枪头）
    for sg, dg in zip(src_groups, dst_groups):
        out.extend(_get_tips(p, tips, n, tip_box))
        out.append(Step(op="aspirate", labware=src, wells=sg,
                        volume_ul=vol, channels=n, tip_indexes=list(tips.indexes)))
        out.append(Step(op="dispense", labware=dst, wells=dg,
                        volume_ul=vol, channels=n, tip_indexes=list(tips.indexes)))
        if waste:
            out.extend(tips.drop())
    return out


def _dilution(p: Protocol, tips: TipState, op: Dict, tip_box: str,
              waste: str, idx: int) -> List[Step]:
    """chain: ["Src","A","B","C"]，每步从上一处吸、下一处排。

    prefill: 目标孔先加稀释液（Dilute.py 的 pip_dilutant 语义）。
    prefill_from: 稀释液从哪吸。**必须由调用方给出或明确假设**，这里不猜。
    change_tips: False = 整条链复用一组枪头；否则**每跳换头**。
    """
    chain = op.get("chain") or []
    if len(chain) < 2:
        raise ExpandError("dilution_series 的 chain 至少要两段")
    n = _chan(op)
    vol = float(op.get("volume_ul") or 0)
    wells = _wells(op)
    ratio = float(op.get("ratio") or 1.0)      # 1.0 = 1:1
    reuse = op.get("change_tips") is False
    out: List[Step] = []

    # ① 预加稀释液：目标孔先排 60 µL（以前 prefill 只活在 IR 里，产物里一次都不出现）
    pre = op.get("prefill")
    if pre:
        src_pre = op.get("prefill_from") or chain[0]
        dst_pre = op.get("prefill_target") or chain[-1]
        for lab in (src_pre, dst_pre):
            if p.labware_by_label(lab) is None:
                raise ExpandError("预加稀释液引用了不存在的耗材 %r" % lab)
        out.extend(_get_tips(p, tips, n, tip_box))
        out.append(Step(op="aspirate", labware=src_pre, wells=wells,
                        volume_ul=float(pre), channels=n,
                        tip_indexes=list(tips.indexes)))
        out.append(Step(op="dispense", labware=dst_pre, wells=wells,
                        volume_ul=float(pre), channels=n,
                        tip_indexes=list(tips.indexes)))
        if not reuse:
            out.extend(tips.drop())

    out.extend(_get_tips(p, tips, n, tip_box))
    for i in range(len(chain) - 1):
        src, dst = chain[i], chain[i + 1]
        for lab in (src, dst):
            if p.labware_by_label(lab) is None:
                raise ExpandError(f"dilution_series 引用了不存在的耗材 {lab!r}")
        if i > 0 and not reuse:
            # 两跳之间必须换头：同一组枪头从 A 排到 B 再吸 B 会带液串孔（验收 D04）
            out.extend(tips.drop())
            out.extend(_get_tips(p, tips, n, tip_box))
        out.append(Step(op="aspirate", labware=src, wells=wells, volume_ul=vol,
                        channels=n, tip_indexes=list(tips.indexes)))
        out.append(Step(op="dispense", labware=dst, wells=wells, volume_ul=vol * ratio,
                        channels=n, tip_indexes=list(tips.indexes)))
    if waste:
        out.extend(tips.drop())
    return out


def _dispense_series(p: Protocol, tips: TipState, op: Dict, tip_box: str,
                     waste: str, idx: int) -> List[Step]:
    """一处吸、多处排（分装）。targets: [{"labware":..,"wells":..}, ...]"""
    src = op.get("from")
    targets = op.get("targets") or []
    if not src or not targets:
        raise ExpandError("dispense_series 需要 from 和 targets")
    n = _chan(op)
    vol = float(op.get("volume_ul") or 0)
    wells = _wells(op)
    # 通道数不能多于孔位数：8 通道盖 1 个孔等于让 8 个通道吸同一个孔，物理上不成立
    # （也会让校验算出 8 倍体积而误报"液体不足"）
    n_wells = len(lw.parse_well_list(wells)) if wells else 0
    if n_wells and n > n_wells:
        p.meta.setdefault('notes', []).append(
            '通道数 %d 超过孔位数 %d，按 %d 通道执行' % (n, n_wells, n_wells))
        n = n_wells
    out: List[Step] = []

    out.extend(_get_tips(p, tips, n, tip_box))
    out.append(Step(op="aspirate", labware=src, wells=wells,
                    volume_ul=vol * len(targets), channels=n,
                    tip_indexes=list(tips.indexes)))
    for t in targets:
        lab = t.get("labware")
        if p.labware_by_label(lab) is None:
            raise ExpandError(f"dispense_series 目标是台面上不存在的 {lab!r}")
        out.append(Step(op="dispense", labware=lab, wells=t.get("wells") or wells,
                        volume_ul=vol, channels=n, tip_indexes=list(tips.indexes)))
    if waste:
        out.extend(tips.drop())
    return out


def _passthrough(op: Dict) -> Step:
    return Step(
        op=op["op"].strip().lower(),
        labware=op.get("labware") or op.get("from") or "",
        wells=op.get("wells") or "",
        volume_ul=(float(op["volume_ul"]) if op.get("volume_ul") is not None else None),
        channels=(int(op["channels"]) if op.get("channels") is not None else None),
        tip_indexes=list(op.get("tip_indexes") or []),
        liquid_class=op.get("liquid_class") or "",
        cycles=int(op.get("cycles") or 0),
        target=str(op.get("to") or ""),
    )


def build_protocol(spec: Dict) -> Protocol:
    """从一份高阶 spec 直接构造完整 Protocol。

    spec:
        {
          "name": "my protocol",
          "description": "...",
          "labware": [{"label": "Src", "type": "96 Deep Well 2ml", "slot": 1}, ...],
          "tip_box": "Tips",
          "waste": "Waste",
          "initial_volume_ul": {"Src": 1500},
          "operations": [...]
        }
    """
    p = Protocol(name=spec.get("name") or "untitled",
                 description=spec.get("description") or "")
    meta = {}
    if spec.get("initial_volume_ul"):
        meta["initial_volume_ul"] = spec["initial_volume_ul"]
    if meta:
        p.meta = meta

    for i, l in enumerate(spec.get("labware") or []):
        p.labware.append(Labware(
            label=l["label"],
            ltype=l.get("type") or "",
            slot=int(l.get("slot") or (i + 1)),
            rotation=int(l.get("rotation") or 0),
            has_lid=bool(l.get("has_lid") or False),
        ))

    expand(p, spec)
    return p
