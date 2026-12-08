import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core import paths  # noqa: E402

sc = json.load(open(os.path.join(paths.repo_root(), "out", "scene.json"), encoding="utf-8"))
arm = sc.get("arm", {})
print("arm.parts =", json.dumps(arm.get("parts"), ensure_ascii=False)[:300])
