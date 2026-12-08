import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core import paths  # noqa: E402

sc = json.load(open(os.path.join(paths.repo_root(), "out", "scene.json"), encoding="utf-8"))
tl = sc["timeline"]
print("frames =", tl["frames"])
for i in [0, 20, 40, 60, 100, 150, 200, 260]:
    if i < tl["frames"]:
        print("  f%-4d x=%-7.1f y=%-6.1f h=%-6.1f" % (i, tl["x"][i], tl["y"][i], tl["h"][i]))
ev = tl["events"][:4]
print("首批事件:")
for e in ev:
    print("  frame=%-4d op=%-10s label=%-16s vol=%s" % (e["frame"], e["op"], e.get("label",""), e.get("volume_ul")))
print("\n耗材:")
for o in sc["objects"][:4]:
    print("  %-16s %-18s mesh=%-10s pos=%s" % (o["label"], o["type"][:18], o["mesh"], o["pos"]))
