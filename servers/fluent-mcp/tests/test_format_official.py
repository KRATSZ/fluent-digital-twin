import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import worklist as wl, formats, paths
from core.ir import Protocol, Labware, Step

# 1) 我们生成的：Wash 应为 W1;
p = Protocol(name="fmt-check", meta={"initial_volume_ul": {"Src": 1500}})
p.labware = [Labware("Tips","FCA, 1000ul",1), Labware("Src","96 Deep Well 2ml",2),
             Labware("Dst","96 Well Flat",3)]
p.steps = [Step("get_tips", labware="Tips", channels=8, tip_indexes=list(range(8))),
           Step("aspirate", labware="Src", wells="A1:H1", volume_ul=100, tip_indexes=list(range(8))),
           Step("dispense", labware="Dst", wells="A1:H1", volume_ul=100, tip_indexes=list(range(8))),
           Step("drop_tips", labware="")]
lines = wl.emit_records(p, liquid_class="Water Free Single")
print("=== 我们生成的（修正后）===")
for l in lines[:3]: print("  " + l)
print("  ...")
for l in lines[-3:]: print("  " + l)

# 2) 官方 serializer 的两类记录形状对照
print()
print("=== 与官方 ToString() 对照 ===")
print("  官方 Aspirate.ToString() = 'A;;;0;;0;;;;;'   11 段")
print("  官方 Wash.ToString()     = 'W1;'")
ours_a = [l for l in lines if l.startswith("A;")][0]
ours_w = [l for l in lines if l.startswith("W")][0]
print(f"  我们吸液行段数 = {len(ours_a.split(';'))}   我们洗头行 = {ours_w!r}")
assert len(ours_a.split(";")) == 11
assert ours_w == "W1;"

# 3) 重新解析软件真实产出的文件（含 W; 无方案号）
REAL = os.path.join(paths.audittrail_dir(),
                    "SOP03_WHT_2026-03-26_16-16-09-660.gwl")
recs, stats = wl.parse_file(REAL)
print()
print("=== 解析软件真实文件 ===")
print("  统计:", stats)
assert stats.get("W") == 8, stats          # W; 也要归一到 W
assert stats.get("__SIGNATURE__") == 1
print("  ✅ 'W;' 与 'W1;' 都能识别为 Wash")
print()
print("格式校验通过 ✅")

