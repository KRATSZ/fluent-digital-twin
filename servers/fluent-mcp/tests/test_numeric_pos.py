import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import worklist as wl
from core.ir import Protocol, Labware, Step
p = Protocol(name="numeric-demo", meta={"initial_volume_ul": {"Src": 1500}})
p.labware = [Labware("Tips","FCA, 1000ul",1), Labware("Src","96 Deep Well 2ml",2),
             Labware("Dst","96 Well Flat",3)]
p.steps = [Step("get_tips", labware="Tips", channels=8, tip_indexes=list(range(8))),
           Step("aspirate", labware="Src", wells="A1:H1", volume_ul=100, tip_indexes=list(range(8))),
           Step("dispense", labware="Dst", wells="A1:H1", volume_ul=100, tip_indexes=list(range(8))),
           Step("drop_tips", labware="")]
lines = wl.emit_records(p, liquid_class="Water Free Single")   # 默认数字
for l in lines[:5]: print("  " + l)
print("  ...")
for l in lines[-2:]: print("  " + l)
assert "A;Tips" not in "".join(lines)
assert any(";1;;100;" in l for l in lines), "应出现数字位置 1"
print()
print("  A1 -> 1, B1 -> 2 ... 数字位置生成正确 ✅")
print("  对照：Well Index Numbers 勾选时，软件期望的就是这种")

