"""高阶 spec 展开自测。"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.expand import build_protocol, ExpandError
from core.validate import validate, format_report
from core import worklist as wl


SPEC = {
    "name": "transfer + dilution demo",
    "description": "一次转移 + 三步梯度稀释",
    "labware": [
        {"label": "TipRack", "type": "FCA, 1000ul", "slot": 1},
        {"label": "Src", "type": "96 Deep Well 2ml", "slot": 2},
        {"label": "DstA", "type": "96 Well Flat", "slot": 3},
        {"label": "DstB", "type": "96 Well Flat", "slot": 4},
        {"label": "Waste", "type": "FCA Thru Deck Waste Chute", "slot": 5},
    ],
    "tip_box": "TipRack",
    "waste": "Waste",
    "initial_volume_ul": {"Src": 1500},
    "operations": [
        {"op": "transfer", "from": "Src", "to": "DstA",
         "wells": "A1:H1", "volume_ul": 100, "channels": 8, "change_tips": True},
    ],
}


def test_transfer():
    print("=" * 70)
    print("测试 1：单次转移展开")
    print("=" * 70)
    p = build_protocol(SPEC)
    print(f"  {p.summary()}")
    for i, s in enumerate(p.steps):
        wells = f" {s.wells}" if s.wells else ""
        vol = f" {s.volume_ul}µl" if s.volume_ul else ""
        ch = f" ch={s.channels}" if s.channels else ""
        print(f"    {i}: {s.op:<10} {s.labware or '':<10}{wells}{vol}{ch}")
    assert [s.op for s in p.steps] == ["get_tips", "aspirate", "dispense", "drop_tips"], \
        [s.op for s in p.steps]
    r = validate(p)
    print("  " + format_report(r).replace("\n", "\n  "))
    assert r.ok, r.to_dict()
    print("  ✅ 展开顺序正确，校验通过")


def test_dilution():
    print()
    print("=" * 70)
    print("测试 2：梯度稀释链展开")
    print("=" * 70)
    spec = dict(SPEC)
    spec["labware"] = SPEC["labware"] + [
        {"label": "DstC", "type": "96 Well Flat", "slot": 6},
    ]
    spec["operations"] = [
        {"op": "dilution_series",
         "chain": ["Src", "DstA", "DstB", "DstC"],
         "wells": "A1:H1", "volume_ul": 100, "channels": 8, "ratio": 1.0},
    ]
    p = build_protocol(spec)
    print(f"  {p.summary()}")
    ops = [s.op for s in p.steps]
    print(f"  序列: {ops}")
    assert ops[0] == "get_tips" and ops[-1] == "drop_tips"
    assert ops.count("aspirate") == 3 and ops.count("dispense") == 3
    r = validate(p)
    print("  " + format_report(r).replace("\n", "\n  "))
    print("  ✅ 链式稀释展开正确")


def test_tip_reuse():
    print()
    print("=" * 70)
    print("测试 3：连续转移时枪头复用（change_tips=false）")
    print("=" * 70)
    spec = dict(SPEC)
    spec["labware"] = SPEC["labware"] + [
        {"label": "DstC", "type": "96 Well Flat", "slot": 6},
    ]
    spec["operations"] = [
        {"op": "transfer", "from": "Src", "to": "DstA", "wells": "A1:H1",
         "volume_ul": 50, "channels": 8, "change_tips": False},
        {"op": "transfer", "from": "Src", "to": "DstB", "wells": "A1:H1",
         "volume_ul": 50, "channels": 8, "change_tips": False},
    ]
    p = build_protocol(spec)
    ops = [s.op for s in p.steps]
    print(f"  序列: {ops}")
    assert ops.count("get_tips") == 1, f"应只取一次枪头，实际 {ops}"
    assert ops.count("aspirate") == 2
    print("  ✅ 枪头复用逻辑正确（只取一次）")


def test_unknown_ref():
    print()
    print("=" * 70)
    print("测试 4：引用不存在的耗材应报错")
    print("=" * 70)
    spec = dict(SPEC)
    spec["operations"] = [{"op": "transfer", "from": "Src", "to": "NoSuchPlate",
                           "wells": "A1", "volume_ul": 10}]
    try:
        build_protocol(spec)
        print("  ❌ 没有报错")
        raise AssertionError("应该报错")
    except ExpandError as e:
        print(f"  ✅ 捕获: {e}")


def test_gwl_from_expanded():
    print()
    print("=" * 70)
    print("测试 5：展开后的协议导出 GWL")
    print("=" * 70)
    p = build_protocol(SPEC)
    lines = wl.emit_records(p, liquid_class="Water Free Single")
    print(f"  生成 {len(lines)} 行，前 6 行：")
    for l in lines[:6]:
        print("   " + l)
    assert lines[0].startswith("C;")
    assert any(x.startswith("A;Src;") for x in lines)
    assert lines[-1] == "W1;"
    print("  ✅ GWL 生成正常")


def main():
    test_transfer()
    test_dilution()
    test_tip_reuse()
    test_unknown_ref()
    test_gwl_from_expanded()
    print()
    print("=" * 70)
    print("高阶展开全部测试通过 ✅")
    print("=" * 70)


if __name__ == "__main__":
    main()

