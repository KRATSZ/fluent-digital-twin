"""共用源孔（多通道吸一个孔）与内置例子的回归测试。

修过的 bug：校验器用 total = 体积 × 孔数 记账，
但 8 通道从一个储液槽孔吸液时槽只有 1 个孔，实际抽取量应是 体积 × 通道数。
"""

import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import expand
from core.ir import Protocol, Labware, Step
from core.validate import validate


def test_shared_source_aspirate():
    print("=" * 70)
    print("测试 1：8 通道从 1 个储液槽孔吸液")
    print("=" * 70)
    spec = {
        "name": "shared-source",
        "labware": [
            {"label": "Tips", "type": "FCA, 1000ul", "slot": 1},
            {"label": "Trough", "type": "300ml SBS", "slot": 2},
            {"label": "P1", "type": "96 Well Flat", "slot": 3},
        ],
        "tip_box": "Tips",
        "initial_volume_ul": {"Trough": 20000},
        "operations": [
            {"op": "dispense_series", "from": "Trough",
             "wells": "A1", "volume_ul": 40, "channels": 8,
             "targets": [{"labware": "P1", "wells": "A1:H1"}]},
        ],
    }
    p = expand.build_protocol(spec)
    print(f"  {p.summary()}")
    for i, s in enumerate(p.steps):
        print(f"    {i}: {s.op:<10} {s.labware:<8} {s.wells or '':<8} "
              f"{s.volume_ul if s.volume_ul is not None else ''}")
    r = validate(p)
    print(f"  校验: {'通过' if r.ok else '失败'}")
    for e in r.to_dict().get("issues", []):
        if e.get("level") == "error":
            print("    " + e.get("message", ""))
    assert r.ok, r.to_dict()
    print("  ✅ 8 通道吸 1 个孔不再误报 dispense_gt_carried")


def test_insufficient_shared_source():
    print()
    print("=" * 70)
    print("测试 2：共用源孔液量不够时应报错")
    print("=" * 70)
    p = Protocol(name="short", meta={"initial_volume_ul": {"Trough": 100}})
    p.labware = [
        Labware("Tips", "FCA, 1000ul", 1),
        Labware("Trough", "300ml SBS", 2),
        Labware("P1", "96 Well Flat", 3),
    ]
    p.steps = [
        Step("get_tips", labware="Tips", channels=8, tip_indexes=list(range(8))),
        # 8 通道各 40µl = 需 320µl，但槽里只有 100
        Step("aspirate", labware="Trough", wells="A1", volume_ul=40,
             channels=8, tip_indexes=list(range(8))),
        Step("dispense", labware="P1", wells="A1:H1", volume_ul=40,
             channels=8, tip_indexes=list(range(8))),
    ]
    r = validate(p)
    print(f"  校验: {'通过' if r.ok else '失败'}")
    codes = [e.get("code") for e in r.to_dict().get("issues", [])
             if e.get("level") == "error"]
    print(f"  错误码: {codes}")
    assert not r.ok, "应该报错"
    assert "insufficient_liquid" in codes, codes
    print("  ✅ 正确报出 insufficient_liquid（需 320，只有 100）")


def test_normal_aspirate_unaffected():
    print()
    print("=" * 70)
    print("测试 3：正常逐孔吸液不受影响")
    print("=" * 70)
    p = Protocol(name="normal", meta={"initial_volume_ul": {"Src": 500}})
    p.labware = [
        Labware("Tips", "FCA, 1000ul", 1),
        Labware("Src", "96 Well Flat", 2),
        Labware("Dst", "96 Well Flat", 3),
    ]
    p.steps = [
        Step("get_tips", labware="Tips", channels=8, tip_indexes=list(range(8))),
        Step("aspirate", labware="Src", wells="A1:H1", volume_ul=50,
             channels=8, tip_indexes=list(range(8))),
        Step("dispense", labware="Dst", wells="A1:H1", volume_ul=50,
             channels=8, tip_indexes=list(range(8))),
    ]
    r = validate(p)
    print(f"  校验: {'通过' if r.ok else '失败'}")
    assert r.ok, r.to_dict()
    print("  ✅ 8 个孔各吸 50µl，正常通过")


def test_builtin_examples():
    print()
    print("=" * 70)
    print("测试 4：demo.py 的内置例子全部能通过校验")
    print("=" * 70)
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import demo
    for key, spec in sorted(demo.BUILTIN.items()):
        p = expand.build_protocol(spec)
        r = validate(p)
        status = "PASS" if r.ok else "FAIL"
        print(f"  {status}  {key:<10} {p.summary()}")
        if not r.ok:
            for e in r.to_dict().get("issues", []):
                if e.get("level") == "error":
                    print("        " + e.get("message", ""))
        assert r.ok, f"{key} 校验失败"
    print(f"  ✅ {len(demo.BUILTIN)} 个例子全部通过")


def main():
    test_shared_source_aspirate()
    test_insufficient_shared_source()
    test_normal_aspirate_unaffected()
    test_builtin_examples()
    print()
    print("=" * 70)
    print("共用源孔测试通过 ✅")
    print("=" * 70)


if __name__ == "__main__":
    main()

