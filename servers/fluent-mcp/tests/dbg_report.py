import sys, os, json
sys.path.insert(0, os.getcwd())
from core.ir import Protocol, Labware, Step
from core.validate import validate
p = Protocol(name="short", meta={"initial_volume_ul": {"Trough": 100}})
p.labware = [Labware("Tips","FCA, 1000ul",1), Labware("Trough","300ml SBS",2), Labware("P1","96 Well Flat",3)]
p.steps = [
  Step("get_tips", labware="Tips", channels=8, tip_indexes=list(range(8))),
  Step("aspirate", labware="Trough", wells="A1", volume_ul=40, channels=8, tip_indexes=list(range(8))),
  Step("dispense", labware="P1", wells="A1:H1", volume_ul=40, channels=8, tip_indexes=list(range(8))),
]
r = validate(p)
d = r.to_dict()
print("to_dict keys:", list(d.keys()))
print(json.dumps(d, ensure_ascii=False, indent=1)[:900])
print()
print("has attrs:", [a for a in dir(r) if not a.startswith("_")])
