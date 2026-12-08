import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import labware as lw
official = ["FCA, 10ul","FCA, 10ul Filtered","FCA, 10ul Filtered Nested","FCA, 10ul Filtered SBS",
"FCA, 10ul Nested","FCA, 10ul SBS","FCA 1000µl","FCA, 1000ul","FCA, 1000ul Clear",
"FCA, 1000ul Filtered","FCA, 1000ul Filtered Clear","FCA, 1000ul Filtered SBS",
"FCA, 1000ul Filtered Wide Bore","FCA, 1000ul Filtered Wide Bore SBS","FCA, 1000ul SBS",
"FCA,200µl","FCA, 200ul","FCA, 200ul Box_SIAT","FCA, 200ul Clear","FCA, 200ul Filtered",
"FCA, 200ul Filtered Clear","FCA, 200ul Filtered SBS","FCA, 200ul SBS","FCA, 200µl",
"FCA, 350ul Nested","FCA,50µl","FCA, 50ul","FCA, 50ul Box_SIAT","FCA, 50ul Clear",
"FCA, 50ul Filtered","FCA, 50ul Filtered Clear","FCA, 50ul Filtered SBS","FCA, 50ul SBS",
"FCA, 5000ul Filtered SBS","FCA, 5000ul SBS","FCA, 50ul Filtered Short",
"FCA, Transfer Tool","Dynamic DiTi"]
print("我们的 CATALOG:")
ok = True
for name, t in lw.CATALOG.items():
    if t.kind == "tips":
        hit = name in official
        ok = ok and hit
        print(f"  {name:<24} {'✅ 官方一致' if hit else '❌ 官方清单里没有'}")
print()
print("结论:", "全部匹配 ✅" if ok else "存在不匹配 ❌")

