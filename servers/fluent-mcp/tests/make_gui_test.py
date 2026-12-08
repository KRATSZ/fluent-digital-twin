import sys, os
sys.path.insert(0, os.getcwd())
from core import worklist as wl
from core.ir import Protocol, Labware, Step
from core.validate import validate
p = Protocol(name="gui-import-test", meta={"initial_volume_ul": {"Src": 1500}})
p.labware = [Labware("Tips","FCA, 1000ul",1), Labware("Src","96 Deep Well 2ml",2),
             Labware("Dst","96 Well Flat",3)]
p.steps = [Step("get_tips", labware="Tips", channels=8, tip_indexes=list(range(8))),
           Step("aspirate", labware="Src", wells="A1:H1", volume_ul=100, tip_indexes=list(range(8))),
           Step("dispense", labware="Dst", wells="A1:H1", volume_ul=100, tip_indexes=list(range(8))),
           Step("drop_tips", labware="")]
r = validate(p)
print("校验:", "通过" if r.ok else "失败")
lines = wl.emit_records(p, liquid_class="Water Free Single")   # 默认数字序号
from core import paths as _paths
_out_dir = os.path.join(_paths.repo_root(), "out")
os.makedirs(_out_dir, exist_ok=True)
out = os.path.join(_out_dir, "gui_test.gwl")
open(out, "w", encoding="utf-8", newline="\n").write("\n".join(lines) + "\n")
print("已写出:", out)
for l in lines[:4]: print("  " + l)
