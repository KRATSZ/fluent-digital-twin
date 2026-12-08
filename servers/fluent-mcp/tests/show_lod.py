import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core import paths  # noqa: E402

sc = json.load(open(os.path.join(paths.repo_root(), "out", "scene.json"), encoding="utf-8"))
print("meshes_lod 档位:", list(sc.get("meshes_lod", {}).keys()))
for k, v in sc.get("meshes_lod", {}).items():
    print(f"  cells={k}: {len(v)} 个网格 -> {list(v.keys())[:4]}")
