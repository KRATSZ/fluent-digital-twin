import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core import paths  # noqa: E402

sc = json.load(open(os.path.join(paths.repo_root(), "out", "scene.json"), encoding="utf-8"))
print("initial_volume =", sc.get("initial_volume"))
print("objects 有孔位的:", sum(1 for o in sc["objects"] if o.get("wells") and o["wells"]["rows"] >= 4))
