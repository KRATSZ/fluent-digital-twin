"""核心层自测：IR + 硬校验闸门。"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.ir import Protocol, Labware, Step
from core.validate import validate, format_report
from core import labware as lw


def serial_dilution(n_transfers=4, volume=100.0) -> Protocol:
    """4 步梯度稀释：Stock -> A -> B -> C -> D，8 通道。"""
    p = Protocol(name="4-step serial dilution",
                 description="从 StockA 起，依次 1:1 稀释到 AssayA",
                 meta={"initial_volume_ul": {"StockA[001]": 1500,
                                             "DestA[001]": 0, "DestB[001]": 0,
                                             "DestC[001]": 0, "AssayA[001]": 0}})
    p.labware = [
        Labware("TipRack1[001]", "FCA, 1000ul", 1),
        Labware("StockA[001]", "96 Deep Well 2ml", 2),
        Labware("DestA[001]", "96 Well Flat", 3),
        Labware("DestB[001]", "96 Well Flat", 4),
        Labware("DestC[001]", "96 Well Flat", 5),
        Labware("AssayA[001]", "96 Well Flat", 6),
        Labware("TroughA[001]", "300ml SBS", 7),
        Labware("Waste[001]", "FCA Thru Deck Waste Chute", 8),
    ]
    chain = ["StockA[001]", "DestA[001]", "DestB[001]", "DestC[001]", "AssayA[001]"]
    tips = [0, 1, 2, 3, 4, 5, 6, 7]
    p.steps.append(Step("get_tips", labware="TipRack1[001]", channels=8))

    for i in range(n_transfers):
        src, dst = chain[i], chain[i + 1]
        p.steps.append(Step("aspirate", labware=src, wells="A1:H1",
                            volume_ul=volume, channels=8, tip_indexes=tips))
        p.steps.append(Step("dispense", labware=dst, wells="A1:H1",
                            volume_ul=volume, channels=8, tip_indexes=tips))
        if i < n_transfers - 1:
            # 换枪头（模拟真实做法）
            p.steps.append(Step("drop_tips", labware="Waste[001]"))
            p.steps.append(Step("get_tips", labware="TipRack1[001]", channels=8))
    p.steps.append(Step("drop_tips", labware="Waste[001]"))
    return p


def main():
    print("=" * 70)
    print("测试 1：正常协议应通过")
    print("=" * 70)
    p = serial_dilution()
    print(p.summary())
    r = validate(p)
    print(format_report(r))
    assert r.ok, "正常协议不该失败"

    print()
    print("=" * 70)
    print("测试 2：孔位不存在")
    print("=" * 70)
    p2 = serial_dilution()
    p2.steps[1].wells = "A1,Z9"
    r2 = validate(p2)
    print(format_report(r2))
    assert not r2.ok and any(i.code == "well_not_exist" for i in r2.errors)

    print()
    print("=" * 70)
    print("测试 3：体积超孔容")
    print("=" * 70)
    p3 = serial_dilution(volume=500.0)
    for s in p3.steps:
        if s.op == "dispense":
            s.volume_ul = 500.0
    r3 = validate(p3)
    print(format_report(r3))
    assert not r3.ok and any(i.code in ("over_capacity", "overflow") for i in r3.errors)

    print()
    print("=" * 70)
    print("测试 4：源目标不在台面上")
    print("=" * 70)
    p4 = serial_dilution()
    p4.labware = [l for l in p4.labware if l.label != "DestB[001]"]
    for s in p4.steps:
        if s.labware == "DestB[001]":
            s.labware = "DestX[001]"
    r4 = validate(p4)
    print(format_report(r4))
    assert not r4.ok

    print()
    print("=" * 70)
    print("测试 5：枪头不够")
    print("=" * 70)
    p5 = serial_dilution()
    for l in p5.labware:
        if l.label == "TipRack1[001]":
            l.slot = 1
    # 每个 get_tips 用 8 个，但有 4 个 get_tips = 32 个，一个盒子 96 个，够
    # 改成通道 96 > 96 不触发，改成多次取头
    for _ in range(20):
        p5.steps.append(Step("get_tips", labware="TipRack1[001]", channels=8))
        p5.steps.append(Step("drop_tips", labware="Waste[001]"))
    r5 = validate(p5)
    print(format_report(r5))
    assert any(i.code in ("tipbox_overuse", "tips_exhausted") for i in r5.errors)

    print()
    print("=" * 70)
    print("测试 6：没装枪头就吸液")
    print("=" * 70)
    p6 = serial_dilution()
    p6.steps = [s for s in p6.steps if s.op != "get_tips"]
    r6 = validate(p6)
    print(format_report(r6))
    assert any(i.code in ("no_tips", "dispense_gt_carried") for i in r6.errors)

    print()
    print("=" * 70)
    print("测试 7：JSON 往返")
    print("=" * 70)
    js = p.to_json()
    p7 = Protocol.from_json(js)
    assert p7.name == p.name and len(p7.steps) == len(p.steps)
    print(f"  JSON 长度 {len(js)} 字符，往返一致 ✅")
    print()
    print(js[:600] + ("\n  ...(截断)" if len(js) > 600 else ""))

    print()
    print("=" * 70)
    print("全部测试通过 ✅")
    print("=" * 70)

    # 保存示例
    ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))))
    outp = os.path.join(ROOT, "protocols", "serial_dilution_4step.json")
    with open(outp, "w", encoding="utf-8") as f:
        f.write(p.to_json())
    print("示例已保存: " + outp)


if __name__ == "__main__":
    main()


