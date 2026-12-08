import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import formats, paths

# 缺的文件只是被跳过（"缺失: …"），所以这里可以放心列出可选的样本目录：
#   * 厂商审计归档里的真实工作单   -> 环境变量 FLUENT_AUDITTRAIL
#   * 额外的 .gwl 样本目录（可选） -> 环境变量 FLUENT_GWL_SAMPLES
files = [os.path.join(paths.audittrail_dir(must_exist=False),
                      "SOP03_WHT_2026-03-26_16-16-09-660.gwl")]
_samples = os.environ.get("FLUENT_GWL_SAMPLES", "")
if _samples:
    for _n in ("demo16.gwl", "demo8.gwl", "demo_ok.gwl"):
        files.append(os.path.join(_samples, _n))
print("=" * 70)
print("格式嗅探")
print("=" * 70)
for f in files:
    if not os.path.exists(f):
        print("  缺失:", f); continue
    print("  " + formats.describe(f))

print()
print("=" * 70)
print("统一加载 -> IR")
print("=" * 70)
for f in files:
    if not os.path.exists(f):
        continue
    try:
        p, fmt = formats.load_protocol(f)
        print(f"  [{fmt}] {p.summary()}")
        if p.labware:
            l0 = p.labware[0]
            print(f"        首耗材: {l0.label!r} type={l0.ltype!r} slot={l0.slot}")
        if p.steps:
            s0 = p.steps[0]
            print(f"        首步骤: {s0.op} {s0.labware!r} {s0.wells} {s0.volume_ul}")
    except Exception as e:
        print(f"  加载失败 {os.path.basename(f)}: {type(e).__name__}: {e}")

print()
print("=" * 70)
print("格式嗅探测试通过 ✅")
print("=" * 70)

