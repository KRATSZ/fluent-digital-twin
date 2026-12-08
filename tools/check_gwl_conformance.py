# -*- coding: utf-8 -*-
"""GWL 格式一致性检查：拿"早期已被软件接受过"的样本当基准，比对新生成的文件。

软件那边我们有实测证据的只有一件事：**坏文件报 VX_WKLST_002_009，我们的不报**
（见 probe/FINDINGS_gwl_import_VERIFIED.md）。所以这里不重复做结论，只做**静态对齐**：

  1. 记录种类（A/D/W1/C…）是否只在基准里出现过
  2. 每种记录的字段数是否与基准一致
  3. 基准里**每条都非空**的字段，我们是否也非空（例如液体类别）
  4. 数值字段是否能解析（体积、孔序号、tipmask 0..255）

用法:
  python tools/check_gwl_conformance.py                 # 检查 out/ 下我们生成的所有 gwl
  python tools/check_gwl_conformance.py file1.gwl ...   # 指定文件
"""
from __future__ import annotations

import glob
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, 'out')

# 只有这批是"早期经软件 GUI 验证过"的（见 probe/FINDINGS_gwl_import_VERIFIED.md）
# 基准文件放 tests/fixtures/refs（历史产物，不该在 out/ 里 —— 清空 out 后测试会失效）
REF_DIRS = [os.path.join(HERE, 'tests', 'fixtures', 'refs'), OUT]
REFS = ['roundtrip.gwl', 'gui_test.gwl', '4-step_serial_dilution.gwl',
        'serial_dilution_4_levels.gwl', 'mcp_demo.gwl']
REF_SKIP = {'bad_test.gwl'}


def read_records(path):
    recs = []
    with open(path, encoding='utf-8', errors='replace') as fh:
        for line in fh:
            line = line.rstrip('\r\n')
            if not line.strip():
                continue
            parts = line.split(';')
            recs.append((parts[0], parts))
    return recs


VENDOR = os.path.join(HERE, 'tests', 'fixtures', 'vendor_SOP03.gwl')


def dialect_of(path):
    """两套方言：厂商自己写的是 索引+孔名（f1 数字、f4 孔名）；
    我们写的是 名字+孔序号+液体类别+tipmask（f1 文本、f4 数字）。"""
    recs = read_records(path)
    ad = [p for k, p in recs if k in ('A', 'D')]
    if not ad:
        return 'unknown'
    f1_num = sum(1 for p in ad if len(p) > 1 and p[1].strip().isdigit())
    f4_name = sum(1 for p in ad if len(p) > 4 and p[4].strip()
                  and p[4].strip()[0].isalpha() and p[4].strip()[1:].isdigit())
    if f1_num > len(ad) * 0.8 and f4_name > len(ad) * 0.8:
        return 'index+wellname'
    return 'label+wellindex'


def build_schema(paths):
    schema = {}
    for p in paths:
        for kind, parts in read_records(p):
            s = schema.setdefault(kind, {'nfields': {}, 'nonempty': {}, 'count': 0})
            n = len(parts)
            s['nfields'][n] = s['nfields'].get(n, 0) + 1
            s['count'] += 1
            for i, v in enumerate(parts):
                if v.strip():
                    s['nonempty'][i] = s['nonempty'].get(i, 0) + 1
    return schema


def check(path, schema):
    issues = []
    recs = read_records(path)
    if not recs:
        return ['空文件或没有可识别的记录']
    if not any(k in ('A', 'D') for k, _p in recs):
        return ['没有 A/D 动作记录（不算合法工作单）']
    for kind, parts in recs:
        # F / B / S 是解析器认的记录（F=序列终止符，B=断点，S=选头，见 Parser.dll 报错文案），
        # 基准文件里没出现过，所以不做字段比对，只认类型
        if kind in ('F', 'B', 'S'):
            continue
        s = schema.get(kind)
        if s is None:
            issues.append('未知记录类型 %r' % kind)
            continue
        if len(parts) not in s['nfields']:
            issues.append('%s 记录字段数 %d 不在基准 %s 里' % (kind, len(parts), sorted(s['nfields'])))
        # 基准里"每条都非空"的字段，我们也必须非空
        for i, cnt in s['nonempty'].items():
            if cnt == s['count'] and i < len(parts) and not parts[i].strip():
                issues.append('%s 第 %d 字段（基准恒非空，通常是液体类别）我们为空' % (kind, i))
        # 数值字段
        if kind in ('A', 'D'):
            # 孔位有两种合法写法：孔序号（数字）或孔名（A1）；软件有 "uses Well Index Numbers" 开关
            if len(parts) > 4 and parts[4].strip():
                v = parts[4]
                ok = v.lstrip('-').replace('.', '', 1).isdigit() or \
                     (len(v) >= 2 and v[0].isalpha() and v[1:].isdigit())
                if not ok:
                    issues.append('%s 孔位既不是序号也不是孔名: %r' % (kind, v))
            if len(parts) > 6 and parts[6].strip():
                try:
                    float(parts[6])
                except ValueError:
                    issues.append('%s 体积不是数字: %r' % (kind, parts[6]))
            if len(parts) > 9 and parts[9].strip():
                try:
                    tm = int(parts[9])
                    if not (0 <= tm <= 255):
                        issues.append('%s tipmask 越界: %d' % (kind, tm))
                except ValueError:
                    issues.append('%s tipmask 不是整数: %r' % (kind, parts[9]))
        # W1 = 丢枪头/清洗记录，格式上不带耗材名；C = 注释
        if kind not in ('C', 'W1', 'W') and len(parts) > 1 and not parts[1].strip():
            issues.append('%s 缺少耗材名（第 1 字段）' % kind)
    return issues


def main(argv):
    if any(x in ('-h', '--help') for x in argv[1:]):
        print('用法: python tools/check_gwl_conformance.py [文件.gwl ...]\n\n'
              '不给文件时自动扫 out/*.gwl、out/nl/*.gwl 与厂商样本，按方言比对字段模式。')
        return 0
    # 传进来的路径必须存在：以前会一路走到 open() 抛 traceback，看不出是"路径错了"
    bad = [x for x in argv[1:] if not os.path.exists(x)]
    if bad:
        print('这些路径不存在：%s' % bad[:4])
        return 2
    refs = []
    for n in REFS:
        for d in REF_DIRS:
            if os.path.exists(os.path.join(d, n)):
                refs.append(os.path.join(d, n))
                break
    if os.path.exists(VENDOR):
        refs.append(VENDOR)      # 厂商自己生成的那份，单独成一个方言基准
    if not refs:
        print('找不到基准 GWL')
        return 2
    print('\n基准文件与方言：')
    by_dialect = {}
    for p in refs:
        d = dialect_of(p)
        by_dialect.setdefault(d, []).append(p)
        print('   %-28s %s' % (os.path.basename(p), d))
    schemas = {d: build_schema(ps) for d, ps in by_dialect.items()}
    schema = build_schema([p for p in refs if dialect_of(p) == 'label+wellindex'])
    print('基准文件 %d 个：' % len(refs))
    for p in refs:
        print('   ', os.path.basename(p))
    print('基准记录类型：%s' % {k: (sorted(v['nfields']), v['count']) for k, v in schema.items()})

    explicit = bool(argv[1:])          # 明确点名的文件不能静默跳过
    targets = argv[1:] or sorted(
        [p for p in glob.glob(os.path.join(OUT, '*.gwl')) if os.path.basename(p) not in REF_SKIP]
        + glob.glob(os.path.join(OUT, 'nl', '*.gwl'))
        + ([VENDOR] if os.path.exists(VENDOR) else []))
    print('\n检查 %d 个文件：' % len(targets))
    bad = 0
    skipped = 0
    for p in targets:
        d = dialect_of(p)
        sch = schemas.get(d)
        if sch is None:
            print('  SKIP %-40s 未知方言 %r（没有同方言基准）' % (os.path.relpath(p, HERE), d))
            skipped += 1
            continue
        issues = check(p, sch)
        name = os.path.relpath(p, HERE)
        if issues:
            bad += 1
            print('  FAIL %-40s [%s] %s' % (name, d, issues[:3]))
        else:
            print('  ok   %-40s [%s]' % (name, d))
    print('\n%d/%d 通过%s' % (len(targets) - bad, len(targets),
                              ('，跳过 %d' % skipped) if skipped else ''))
    if skipped and explicit:
        # 明确要求检查的文件却"跳过"（方言认不出 -> 多半是空文件/坏文件），
        # 以前会把 SKIP 算成通过，等于 fail-open。
        # 自动扫描时跳过是允许的：out/nl/nonpip_*.gwl 这类"非移液协议"本来就没有 A/D 记录。
        print('  !! 点名的 %d 个文件被跳过，按失败计' % skipped)
        return 1
    return 0 if bad == 0 else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv))
