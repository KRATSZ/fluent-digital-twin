"""工作列表（GWL）读写自测。"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.ir import Protocol, Labware, Step
from core import worklist as wl
from core import labware as lw, paths

# 厂商真实工作单（目录来自环境变量 FLUENT_AUDITTRAIL），输出到仓库内 out/
REAL = os.path.join(paths.audittrail_dir(must_exist=False),
                    "SOP03_WHT_2026-03-26_16-16-09-660.gwl")
OUTDIR = os.path.join(paths.repo_root(), "out")


def test_parse_real():
    print("=" * 70)
    print("测试 A：解析软件自己写出的真实 GWL")
    print("=" * 70)
    if not os.path.exists(REAL):
        print("  跳过（文件不存在）")
        return None
    recs, stats = wl.parse_file(REAL)
    print(wl.describe(REAL))
    print()
    print("  统计明细:", stats)
    assert stats.get("A", 0) == 8, "应有 8 条吸液"
    assert stats.get("D", 0) == 8, "应有 8 条排液"
    assert stats.get("W", 0) == 8, "应有 8 条洗头"
    assert stats.get("__SIGNATURE__", 0) == 1, "应识别出 1 行审计签名"
    print("  ✅ 记录数与预期一致（8 A / 8 D / 8 W / 1 签名）")

    # 看字段解析是否正确
    first = [r for r in recs if r.kind == "A"][0]
    print(f"  首条吸液字段: label={first.rack_label!r} pos={first.position!r} "
          f"vol={first.volume!r} lc={first.liquid_class!r} tipmask={first.tip_mask!r}")
    assert first.position == "A1" and first.volume == "20"
    print("  ✅ 字段切分正确")
    return recs


def test_roundtrip():
    print()
    print("=" * 70)
    print("测试 B：IR → GWL → 重新解析（往返）")
    print("=" * 70)
    p = Protocol(name="roundtrip-demo",
                 meta={"initial_volume_ul": {"Src[001]": 1500}})
    p.labware = [
        Labware("Tips[001]", "FCA, 1000ul", 1),
        Labware("Src[001]", "96 Deep Well 2ml", 2),
        Labware("Dst[001]", "96 Well Flat", 3),
    ]
    p.steps = [
        Step("get_tips", labware="Tips[001]", channels=8, tip_indexes=list(range(8))),
        Step("aspirate", labware="Src[001]", wells="A1:H1", volume_ul=100, tip_indexes=list(range(8))),
        Step("dispense", labware="Dst[001]", wells="A1:H1", volume_ul=100, tip_indexes=list(range(8))),
        Step("drop_tips", labware=""),
    ]
    os.makedirs(OUTDIR, exist_ok=True)
    path = os.path.join(OUTDIR, "roundtrip.gwl")
    info = wl.write_file(p, path, liquid_class="Water Free Single")
    print(f"  写出: {info['path']}  {info['lines']} 行")
    print("  --- 内容 ---")
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            print("   " + line.rstrip())

    recs, stats = wl.parse_file(path)
    assert stats.get("A", 0) == 8, stats
    assert stats.get("D", 0) == 8, stats
    assert stats.get("W", 0) == 1, stats
    assert [r for r in recs if r.kind == "W"][0].raw.strip() == "W1;", "应为 W1;"
    print(f"  ✅ 往返一致: A×{stats.get('A')} D×{stats.get('D')} W×{stats.get('W')}")

    # 检查字段完整性（11 个分号段）
    a = [r for r in recs if r.kind == "A"][0]
    n_fields = len(a.raw.split(";"))
    print(f"  吸液行分号段数 = {n_fields}（1 类型 + 10 参数 = 11）")
    assert n_fields == 11, f"字段数不对: {n_fields}"
    assert a.liquid_class == "Water Free Single"
    assert a.tip_type == "", "TipType 必须留空（手册要求）"
    assert a.forced_rack_type == "", "ForcedRackType 应为空"
    print("  ✅ TipType 留空 / LiquidClass 正确 / 字段数正确")
    return path


def test_position_numbers():
    print()
    print("=" * 70)
    print("测试 C：孔名 ↔ 位置序号（手册定义：列优先，由后到前由左到右）")
    print("=" * 70)
    t = lw.lookup("96 Well Flat")
    cases = [("A1", 1), ("B1", 2), ("H1", 8), ("A2", 9), ("H12", 96)]
    ok = True
    for well, expect in cases:
        got = wl.well_to_position(well, t)
        back = wl.position_to_well(expect, t)
        good = (got == expect and back == well)
        ok = ok and good
        print(f"  {well:>4} -> {got:>3}  -> {back:>4}   {'✅' if good else '❌'}")
    assert ok
    print("  ✅ 双向映射一致")


def test_reverse_ir():
    print()
    print("=" * 70)
    print("测试 D：真实 GWL → IR（用于预览）")
    print("=" * 70)
    if not os.path.exists(REAL):
        print("  跳过")
        return
    p = wl.to_protocol(REAL, name="SOP03")
    print(f"  {p.summary()}")
    for l in p.labware:
        print(f"    耗材: {l.label!r}  type={l.ltype!r}  slot={l.slot}")
    for i, s in enumerate(p.steps[:6]):
        print(f"    步骤{i}: {s.op} {s.labware!r} {s.wells} {s.volume_ul}")
    assert len(p.steps) > 0
    print("  ✅ 反向解析可用")


def main():
    test_parse_real()
    test_roundtrip()
    test_position_numbers()
    test_reverse_ir()
    print()
    print("=" * 70)
    print("GWL 模块全部测试通过 ✅")
    print("=" * 70)


if __name__ == "__main__":
    main()

