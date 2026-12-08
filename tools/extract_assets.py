# -*- coding: utf-8 -*-
"""一条命令：把本机 FluentControl 安装里的原厂数据提取成本项目要用的 `assets/`。

## 为什么需要它

`assets/meshes/`（317 件 `.xmsh` → `.obj` + `.bin` + 索引 json，209 MB）和
`assets/modules/`（23 个 `.x3d` → `.bin` + 索引 json，32 MB）都**不会进公开仓库**
（版权原因，见 `.gitignore`）。没有这两块数据，clone 下来只能看 `out/scene_demo_min.json`
那种纯自造场景，跑不了真实台面。所以把"提取"这一步固化成一条命令：

    python tools\\extract_assets.py                  # 全量提取（幂等，已存在就跳过）
    python tools\\extract_assets.py --limit 5        # 小样本自测：每类只做 5 件
    python tools\\extract_assets.py --dry-run        # **不写任何文件**，只校验已提取的 assets
    python tools\\extract_assets.py --force          # 忽略已存在，全部重解一遍

## 数据来源（优先顺序）

    1. 命令行 --mesh-db / --meta
    2. 环境变量 FLUENT_MESH_DB / FLUENT_META
    3. servers/fluent-mcp/core/paths.py（如果已落地：读它暴露的 meta / mesh 目录）
    4. 本文件内置的 FluentControl 默认安装路径（见 MESH_DB_DEFAULT / META_DEFAULT）

## 做三件事

    ① `<mesh-db>/*.xmsh`  → `assets/meshes/<guid>.bin` + `<guid>.obj` + `<guid>.json`
       解码器**直接复用 core/xmsh.py**（nrbf-member-align），本文件不重写任何字节解析。
    ② `<meta>/**/*.x3d`   → `assets/modules/<name>.bin` + `<name>.json`
       复用 core/x3d.py（按 X_AXIS/Y_AXIS/Z_AXIS/HEAD… 分段，手臂装配靠它）。
       注：`tools/x3d2bin.py` 是同一个 x3d 解析的"单文件薄封装"，只写 bin、不带
       per-part 的轴线分组，**不能**替代这里 —— 场景里的手臂按 axis 分层挂进
       viewer 的 rig（xAxis/yAxis/zAxis），丢了 axis 信息手臂就装不上。
    ③ `assets/meshes/_manifest.json`（+ `assets/modules/_manifest.json`）
       字段与 `core/xmsh.py::export_all` / `core/x3d.py::export_all` 写出来的**完全同构**，
       多件/缺件/失败件都在里面，供 `--dry-run` 与后续工具交叉校验。

## 幂等 + 可续

  * 某件三个产物（`.bin` + `.json`，网格还要 `.obj`）都已存在 → **跳过**，不重新解码；
    跳过件的 manifest 行直接从磁盘上的 `<guid>.json` 读回来，所以跳过不会让 manifest 变瘦。
  * 单件解码失败 → 记进 `failed{}`、继续下一件，最后汇总（成功 / 跳过 / 失败）。
  * `--limit N` 只对"本次要做的件"生效（也受跳过规则影响），用于小样本自测。

## 退出码

    0  全部成功（或 --dry-run 校验一致）
    1  有失败件，或 --dry-run 发现 assets 与 manifest 不一致
    2  参数 / 环境问题（目录不存在等）
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))

from core import xmsh  # noqa: E402

try:                                        # x3d 解析（机械臂/整机模型）按需导入
    from core import x3d as x3dmod
except Exception:                           # pragma: no cover - 只在库缺失时发生
    x3dmod = None

# FluentControl 的默认安装位置（换机台时用 --meta / --mesh-db 或环境变量覆盖）
MESH_DB_DEFAULT = os.path.join(
    r'C:\ProgramData\Tecan\VisionX\DataBase\SystemSpecific\Worktable\Meshes')
META_DEFAULT = os.path.join(
    r'C:\Program Files (x86)\Common Files\Tecan\Core\Recent\Data\meta')

ENV_MESH = 'FLUENT_MESH_DB'
ENV_META = 'FLUENT_META'

# core/paths.py 里对应的解析函数（按优先级；它自己就实现了"环境变量 -> 默认值"）
PATHS_ATTRS = {
    'mesh': ('meshes_db', 'mesh_db', 'MESH_DB', 'mesh_dir'),
    'meta': ('meta_dir', 'META_DIR', 'meta', 'META'),
}


# --------------------------------------------------------------------------- #
# 路径解析
# --------------------------------------------------------------------------- #
def _probe_paths_module(kind):
    """从 core/paths.py 取目录；模块没落地/没这个属性都只是"没取到"，不算错误。

    必须传 ``must_exist=False``：``core/paths.py`` 的默认口径是"不存在就抛
    ``PathConfigError``"，而 ``PathConfigError`` 继承 ``SystemExit``（不是 Exception），
    直接调用会把本脚本整个打断 —— 这里要的是"我自己判断在不在、自己给提示"。
    """
    try:
        from core import paths as _p                    # noqa: WPS433
    except Exception:
        return None, 'core/paths.py 尚未落地'
    for attr in PATHS_ATTRS[kind]:
        fn = getattr(_p, attr, None)
        if fn is None:
            continue
        try:
            val = fn(must_exist=False) if callable(fn) else fn
        except SystemExit:                              # PathConfigError
            continue
        except Exception:
            continue
        if isinstance(val, str) and val:
            return val, 'core/paths.py:%s' % attr
    return None, 'core/paths.py 存在但没暴露 %s 目录' % kind


def resolve_dir(kind, cli_value, env_name, default):
    """返回 (目录, 来源说明)。命令行 > 环境变量 > core/paths.py > 内置默认。"""
    if cli_value:
        return cli_value, '命令行'
    env = os.environ.get(env_name)
    if env:
        return env, '环境变量 %s' % env_name
    got, why = _probe_paths_module(kind)
    if got:
        return got, why
    return default, '内置默认（%s）' % why


def default_out_root():
    """默认输出根目录：优先问 core/paths.py 的 assets_dir()（同一个出处，免得两套口径）。"""
    try:
        from core import paths as _p                    # noqa: WPS433
        return _p.assets_dir(must_exist=False)
    except Exception:
        return os.path.join(HERE, 'assets')


def _missing_dir_hint(kind, path, env_name):
    """目录不存在时给出**可操作**的中文提示，而不是抛裸异常。"""
    if kind == 'mesh':
        what = '耗材网格库（*.xmsh）'
        flag = '--mesh-db'
        default = MESH_DB_DEFAULT
    else:
        what = '手臂/整机模型（*.x3d）'
        flag = '--meta'
        default = META_DEFAULT
    lines = [
        '',
        '=' * 78,
        '找不到%s目录：' % what,
        '    %s' % path,
        '',
        '这个目录来自 FluentControl 安装，本机没有（或装在别处）。三选一：',
        '  1) 设环境变量后重跑（推荐，一次设好以后都省事）：',
        '       setx %s "D:\\path\\to\\%s"     # 新开的窗口才生效' % (
            env_name, 'Meshes' if kind == 'mesh' else 'meta'),
        '       当前窗口临时用：',
        '       $env:%s = "D:\\path\\to\\%s"' % (
            env_name, 'Meshes' if kind == 'mesh' else 'meta'),
        '  2) 命令行直接指定：',
        '       python tools\\extract_assets.py %s "D:\\path\\to\\..."' % flag,
        '  3) 只跑能跑的那一半：',
        '       python tools\\extract_assets.py --only %s' % (
            'modules' if kind == 'mesh' else 'meshes'),
        '',
        '没有原厂数据也能看演示场景：python tools\\make_demo_scene.py',
        '（它只用 core/labware.py 的尺寸表 + 自造代理几何，不碰原厂文件）',
        '内置默认路径是 %s' % default,
        '=' * 78,
        '',
    ]
    print('\n'.join(lines))


# --------------------------------------------------------------------------- #
# ① .xmsh -> assets/meshes/
# --------------------------------------------------------------------------- #
def _mesh_products(out_dir, guid):
    return (os.path.join(out_dir, guid + '.bin'),
            os.path.join(out_dir, guid + '.obj'),
            os.path.join(out_dir, guid + '.json'))


def _load_json(path):
    with open(path, 'r', encoding='utf-8') as fh:
        return json.load(fh)


def _collect_existing(out_dir, rows):
    """把输出目录里**已经在磁盘上**的索引 json 补进 rows。

    为什么需要：`--limit`/`--force` 只处理一部分件，若 manifest 只写"本次处理的"，
    那它就不在描述这个目录了（--dry-run 会报"磁盘上有 .bin 不在 manifest 里"）。
    这里让 manifest 始终等于"输出目录的真实内容"，本次的成败只是其中一部分。
    """
    have = {str(r.get('guid') or r.get('name') or '').lower() for r in rows}
    added = 0
    for p in sorted(glob.glob(os.path.join(out_dir, '*.json'))):
        base = os.path.basename(p)
        if base.startswith('_'):
            continue
        key = os.path.splitext(base)[0].lower()
        if key in have:
            continue
        try:
            rows.append(_load_json(p))
            have.add(key)
            added += 1
        except Exception:
            continue
    return added


def extract_meshes(mesh_db, out_dir, force=False, limit=0, verbose=True):
    """按件提取 .xmsh，返回 (rows, 统计)。rows 是 manifest 的明细行。"""
    files = sorted(glob.glob(os.path.join(mesh_db, '*.xmsh')))
    os.makedirs(out_dir, exist_ok=True)
    todo = files if not limit else files[:limit]
    rows, ok_n, skip_n, fail_n = [], 0, 0, 0
    failed = {}
    t0 = time.time()
    for i, path in enumerate(todo, 1):
        guid = os.path.splitext(os.path.basename(path))[0].lower()
        bin_p, obj_p, json_p = _mesh_products(out_dir, guid)
        if not force and os.path.exists(bin_p) and os.path.exists(json_p):
            try:
                rows.append(_load_json(json_p))
                skip_n += 1
                continue
            except Exception:
                pass                                   # 索引坏了就当没有，重解一遍
        try:
            m = xmsh.export_one(path, out_dir, write_obj=True)
        except Exception as exc:                       # 解码失败：记下来，不中断
            fail_n += 1
            failed[guid] = dict(name=None, source=os.path.basename(path),
                                error='%s: %s' % (type(exc).__name__, exc))
            if verbose:
                print('FAIL %-40s %s' % (guid, str(exc)[:90]))
            continue
        rows.append(m)
        if m.get('ok'):
            ok_n += 1
            if verbose:
                print('OK   %-40s %-38s v=%-7d f=%-7d %s (%d B)'
                      % (guid, (m.get('name') or '')[:38], m.get('vertex_count') or 0,
                         m.get('triangle_count') or 0, m.get('unit'),
                         m.get('bytes') or 0))
        else:
            fail_n += 1
            failed[guid] = dict(name=m.get('name'), source=m.get('source'),
                                error=m.get('error') or 'decode ok=False')
            if verbose:
                print('FAIL %-40s %s' % (guid, str(m.get('error'))[:90]))
        if verbose and i % 25 == 0:
            print('   ... %d/%d（%.1f s）' % (i, len(todo), time.time() - t0))
    n_extra = _collect_existing(out_dir, rows)
    if verbose and n_extra:
        print('   （另外把磁盘上已有的 %d 件索引也并进 manifest，保证索引与目录一致）' % n_extra)
    return rows, dict(total=len(todo), ok=ok_n, skip=skip_n, fail=fail_n,
                      failed=failed, source_total=len(files))


def _count_by(rows, key):
    out = {}
    for r in rows:
        k = str(r.get(key))
        out[k] = out.get(k, 0) + 1
    return out


def _manifest(rows, failed, mesh_db, out_dir):
    """与 core/xmsh.py::export_all 写出的 _manifest.json **字段完全同构**。

    唯一有意不同的是 `generated_by`（写真正动手的那个工具）与 `out_dir`（存相对仓库根
    的路径，换机器/换盘符也读得懂）；其余键名与取值口径逐条对齐。
    """
    ok = [r for r in rows if r.get('ok')]
    fail = [r for r in rows if not r.get('ok')]
    incomplete = [r for r in ok if r.get('geometry_incomplete')]
    fail_ids = {r['guid'] for r in fail}
    extra_failed = {g: v for g, v in failed.items() if g not in fail_ids}
    return dict(
        generated_by='tools/extract_assets.py',
        decoder='nrbf-member-align（按 Mesh3D 成员名取 vertices/normals/triangles）',
        source_dir=mesh_db,
        out_dir=out_dir,
        total=len(rows) + len(extra_failed),
        ok_count=len(ok),
        fail_count=len(fail),
        total_bytes=sum(r.get('bytes') or 0 for r in ok),
        total_vertices=sum(r.get('vertex_count') or 0 for r in ok),
        total_triangles=sum(r.get('triangle_count') or 0 for r in ok),
        total_mesh3d_nodes=sum(r.get('mesh3d_nodes') or 0 for r in ok),
        total_raw_vertices=sum(r.get('raw_vertex_count') or 0 for r in ok),
        total_real_triangles=sum(r.get('real_triangle_count') or 0 for r in ok),
        total_degenerate_dropped=sum(r.get('degenerate_dropped') or 0 for r in ok),
        total_out_of_range_dropped=sum(r.get('out_of_range_dropped') or 0 for r in ok),
        geometry_complete_count=len(ok) - len(incomplete),
        geometry_incomplete_count=len(incomplete),
        faces_dropped_by_truncation_total=sum(
            r.get('faces_dropped_by_truncation') or 0 for r in ok),
        incomplete={r['guid']: dict(name=r.get('name'),
                                    coverage=r.get('coverage'),
                                    kept=r.get('triangle_count'),
                                    real=r.get('real_triangle_count'),
                                    faces_dropped_by_truncation=r.get('faces_dropped_by_truncation'),
                                    truncated_parts=len(r.get('truncated_parts') or []))
                    for r in incomplete},
        unit_counts=_count_by(ok, 'unit'),
        axis_permutation_counts=_count_by(
            [dict(perm=(r.get('axis_permutation_hint') or {}).get('perm')) for r in ok],
            'perm'),
        meshes={r['guid']: dict(
            name=r.get('name'),
            bin=r.get('bin') or (r['guid'] + '.bin'),
            json=r.get('json') or (r['guid'] + '.json'),
            obj=r.get('obj') or (r['guid'] + '.obj'),
            vertex_count=r.get('vertex_count'), triangle_count=r.get('triangle_count'),
            bounds_min=r.get('bounds_min'), bounds_max=r.get('bounds_max'),
            size=r.get('size'), unit=r.get('unit'), parts=len(r.get('parts') or []),
            source=r.get('source'), mesh3d_nodes=r.get('mesh3d_nodes'),
            raw_vertex_count=r.get('raw_vertex_count'),
            vertex_rows_pool_dedup=r.get('vertex_rows_pool_dedup'),
            vertex_count_table=r.get('vertex_count_table'),
            dedup_reduction=(r.get('dedup') or {}).get('reduction'),
            coverage=r.get('coverage'),
            geometry_incomplete=r.get('geometry_incomplete'),
            faces_dropped_by_truncation=r.get('faces_dropped_by_truncation'),
            axis_permutation_hint=r.get('axis_permutation_hint'),
            note=r.get('note'), bytes=r.get('bytes')) for r in ok},
        failed={**{r['guid']: dict(name=r.get('name'), source=r.get('source'),
                                   error=r.get('error')) for r in fail},
                **extra_failed},
    )


# --------------------------------------------------------------------------- #
# ② .x3d -> assets/modules/
# --------------------------------------------------------------------------- #
def extract_modules(meta_dir, out_dir, force=False, limit=0, verbose=True):
    if x3dmod is None:
        print('!! core/x3d.py 不可用（numpy 缺失？），跳过机械臂模块提取')
        return [], dict(total=0, ok=0, skip=0, fail=1, failed={}, source_total=0)
    files = x3dmod.find_x3d(meta_dir)
    os.makedirs(out_dir, exist_ok=True)
    todo = files if not limit else files[:limit]
    rows, ok_n, skip_n, fail_n = [], 0, 0, 0
    failed = {}
    taken = set()
    for path in todo:
        rel = os.path.relpath(path, meta_dir)
        stem = os.path.splitext(os.path.basename(path))[0].lower()
        name = os.path.splitext(rel.replace(os.sep, '_'))[0].lower()
        if stem in taken:                       # 目录内重名时带目录前缀（同 core/x3d.py）
            use = name
        else:
            use = stem
        taken.add(use)
        bin_p = os.path.join(out_dir, use + '.bin')
        json_p = os.path.join(out_dir, use + '.json')
        if not force and os.path.exists(json_p) and (
                os.path.exists(bin_p) or not _x3d_has_geometry(json_p)):
            try:
                row = _load_json(json_p)
                row.setdefault('rel_path', rel)
                rows.append(row)
                skip_n += 1
                continue
            except Exception:
                pass
        try:
            row = x3dmod.export_one(path, out_dir, use, verbose=False)
        except Exception as exc:
            fail_n += 1
            failed[use] = dict(source=os.path.basename(path), rel_path=rel,
                               error='%s: %s' % (type(exc).__name__, exc))
            if verbose:
                print('FAIL %-24s %s' % (use, str(exc)[:90]))
            continue
        row['rel_path'] = rel
        rows.append(row)
        if row.get('ok'):
            ok_n += 1
            if verbose:
                print('OK   %-24s parts=%-4d v=%-7d t=%-7d %.0f x %.0f x %.0f mm'
                      % (use, row.get('part_count') or 0, row.get('vertex_count') or 0,
                         row.get('triangle_count') or 0, *(row.get('size') or [0, 0, 0])))
        else:
            skip_n += 1                          # 只有 Metadata 的 x3d：不算失败
            if verbose:
                print('--   %-24s %s' % (use, (row.get('note') or '')[:80]))
    n_extra = _collect_existing(out_dir, rows)
    if verbose and n_extra:
        print('   （另外把磁盘上已有的 %d 件索引也并进 manifest）' % n_extra)
    return rows, dict(total=len(todo), ok=ok_n, skip=skip_n, fail=fail_n,
                      failed=failed, source_total=len(files))


def _x3d_has_geometry(json_path):
    """索引里记着 bin 名 → 该件应该有几何；否则是纯 Metadata 的 x3d。"""
    try:
        return bool(_load_json(json_path).get('bin'))
    except Exception:
        return False


def _modules_manifest(rows, failed, meta_dir, out_dir):
    """与 core/x3d.py::export_all 写出的 _manifest.json 字段同构。"""
    ok = [r for r in rows if r.get('ok')]
    fail_ids = {r.get('name') for r in rows if not r.get('ok')}
    extra_failed = {g: v for g, v in failed.items() if g not in fail_ids}
    return dict(
        generated_by='tools/extract_assets.py',
        source_dir=meta_dir,
        out_dir=out_dir,
        total=len(rows) + len(extra_failed),
        ok_count=len(ok),
        empty_count=len(rows) - len(ok),
        total_bytes=sum(r.get('bytes') or 0 for r in ok),
        total_vertices=sum(r.get('vertex_count') or 0 for r in ok),
        total_triangles=sum(r.get('triangle_count') or 0 for r in ok),
        modules={r['name']: dict(
            source=r.get('source'), rel_path=r.get('rel_path'), bin=r.get('bin'),
            part_count=r.get('part_count'), vertex_count=r.get('vertex_count'),
            triangle_count=r.get('triangle_count'), bounds_min=r.get('bounds_min'),
            bounds_max=r.get('bounds_max'), size=r.get('size'),
            axis_summary={k: dict(parts=v['parts'], triangles=v['triangles'],
                                  bounds_min=v['bounds_min'], bounds_max=v['bounds_max'],
                                  size=v['size'])
                          for k, v in (r.get('axis_summary') or {}).items()},
            note=r.get('note')) for r in rows},
        failed=extra_failed,
    )


# --------------------------------------------------------------------------- #
# ③ --dry-run：只校验，不写盘
# --------------------------------------------------------------------------- #
def verify(assets, parts, verbose=True):
    """把已存在的 assets 与 manifest 对一遍，一个问题都不放过，一个字节都不写。"""
    problems, notes = [], []
    n_checked = 0

    if 'meshes' in parts:
        md = os.path.join(assets, 'meshes')
        mf_p = os.path.join(md, '_manifest.json')
        if not os.path.isdir(md):
            problems.append('缺目录 %s（还没提取过）' % md)
        elif not os.path.exists(mf_p):
            problems.append('缺 %s（提取过但没写索引？重跑不带 --dry-run 即可补）' % mf_p)
        else:
            mf = _load_json(mf_p)
            entries = mf.get('meshes') or {}
            bins = set(glob.glob(os.path.join(md, '*.bin')))
            want_bins = set()
            for guid, e in entries.items():
                names = [e.get('bin') or (guid + '.bin'),
                         e.get('json') or (guid + '.json'),
                         e.get('obj') or (guid + '.obj')]
                want_bins.add(os.path.join(md, names[0]))
                for fname in names:
                    p = os.path.join(md, fname)
                    n_checked += 1
                    if not os.path.exists(p):
                        problems.append('缺件 %s' % p)
                bp = os.path.join(md, names[0])
                if os.path.exists(bp) and e.get('bytes'):
                    got = os.path.getsize(bp)
                    if got != e['bytes']:
                        problems.append('大小不符 %s：磁盘 %d B / 索引 %d B'
                                        % (names[0], got, e['bytes']))
            extra = sorted(bins - want_bins)
            # assets/meshes 里还有 tools/make_proxy_mesh.py 自造的 proxy 网格（软件本体没有
            # 这几件的网格），它们注册在 _proxy.json 里、本就不该出现在原厂 manifest 中。
            proxies = set()
            proxy_p = os.path.join(md, '_proxy.json')
            if os.path.exists(proxy_p):
                try:
                    for guid, e in (_load_json(proxy_p).get('proxies') or {}).items():
                        proxies.add(os.path.join(md, e.get('bin') or (guid + '.bin')))
                except Exception:
                    proxies = set()
            n_proxy = len([x for x in extra if x in proxies])
            if n_proxy:
                notes.append('%d 个 proxy 网格（tools/make_proxy_mesh.py 自造，见 _proxy.json）'
                             '不在原厂 manifest 里 —— 正常，不算问题' % n_proxy)
            extra = [x for x in extra if x not in proxies]
            if extra:
                problems.append('磁盘上有 %d 个 .bin 不在 manifest 里（例子：%s）'
                                % (len(extra), ', '.join(os.path.basename(x) for x in extra[:3])))
            if mf.get('total') != len(entries) + len(mf.get('failed') or {}):
                problems.append('manifest 自相矛盾：total=%s，条目 %d + 失败 %d'
                                % (mf.get('total'), len(entries),
                                   len(mf.get('failed') or {})))
            if verbose:
                print('  meshes : manifest 记 %d 件（ok %s / fail %s），磁盘 %d 个 .bin'
                      % (len(entries), mf.get('ok_count'), mf.get('fail_count'), len(bins)))

    if 'modules' in parts:
        md = os.path.join(assets, 'modules')
        mf_p = os.path.join(md, '_manifest.json')
        if not os.path.isdir(md):
            problems.append('缺目录 %s（还没提取过）' % md)
        elif not os.path.exists(mf_p):
            problems.append('缺 %s' % mf_p)
        else:
            mf = _load_json(mf_p)
            mods = mf.get('modules') or {}
            for name, e in mods.items():
                if e.get('bin'):
                    p = os.path.join(md, e['bin'])
                    n_checked += 1
                    if not os.path.exists(p):
                        problems.append('缺件 %s' % p)
            if verbose:
                print('  modules: manifest 记 %d 件（其中有几何 %s）'
                      % (len(mods), mf.get('ok_count')))
    return problems, notes, n_checked


def scan_source(mesh_db, meta_dir, parts, out_root=None):
    """报告源目录里有多少件、按当前 assets 还需要补多少（dry-run 用）。"""
    out = {}
    out_root = out_root or default_out_root()
    if 'meshes' in parts and os.path.isdir(mesh_db):
        files = sorted(glob.glob(os.path.join(mesh_db, '*.xmsh')))
        md = os.path.join(out_root, 'meshes')
        miss = [f for f in files
                if not (os.path.exists(os.path.join(md, os.path.splitext(
                    os.path.basename(f))[0].lower() + '.bin')))]
        out['meshes'] = (len(files), len(miss))
    if 'modules' in parts and x3dmod is not None and os.path.isdir(meta_dir):
        files = x3dmod.find_x3d(meta_dir)
        md = os.path.join(out_root, 'modules')
        miss = [f for f in files
                if not os.path.exists(os.path.join(
                    md, os.path.splitext(os.path.basename(f))[0].lower() + '.json'))]
        out['modules'] = (len(files), len(miss))
    return out


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def main(argv=None):
    ap = argparse.ArgumentParser(
        prog='extract_assets.py',
        description='把本机 FluentControl 的原厂网格/模型提取成本项目能用的 assets/（幂等、可续）')
    ap.add_argument('--meta', default='', help='手臂/整机模型目录（*.x3d），默认读 $%s' % ENV_META)
    ap.add_argument('--mesh-db', default='', help='耗材网格库目录（*.xmsh），默认读 $%s' % ENV_MESH)
    ap.add_argument('--out', default=default_out_root(),
                    help='输出根目录（默认 <repo>/assets，取自 core/paths.py 的 assets_dir）')
    ap.add_argument('--force', action='store_true', help='忽略已存在，全部重解')
    ap.add_argument('--limit', type=int, default=0, help='每类最多做 N 件（小样本自测）')
    ap.add_argument('--dry-run', action='store_true',
                    help='只校验已提取的 assets 与 manifest 是否一致，不写任何文件')
    ap.add_argument('--only', default='all', choices=['all', 'meshes', 'modules'])
    ap.add_argument('--quiet', action='store_true', help='只打汇总')
    a = ap.parse_args(argv)

    verbose = not a.quiet
    parts = {'all': ['meshes', 'modules'], 'meshes': ['meshes'],
             'modules': ['modules']}[a.only]
    mesh_db, mesh_src = resolve_dir('mesh', a.mesh_db, ENV_MESH, MESH_DB_DEFAULT)
    meta_dir, meta_src = resolve_dir('meta', a.meta, ENV_META, META_DEFAULT)
    out_root = os.path.abspath(a.out)

    print('=' * 78)
    print('原厂数据提取：%s -> %s' % ('/'.join(parts), out_root))
    if 'meshes' in parts:
        print('  mesh-db : %s  (来自%s)' % (mesh_db, mesh_src))
    if 'modules' in parts:
        print('  meta    : %s  (来自%s)' % (meta_dir, meta_src))
    print('=' * 78)

    # ---------------- dry-run：只校验 ----------------
    if a.dry_run:
        print('\n--dry-run：只校验、不写盘\n')
        problems, notes, n = verify(out_root, parts, verbose=verbose)
        scan = scan_source(mesh_db, meta_dir, parts, out_root)
        for k, (total, miss) in scan.items():
            print('  源 %-8s 共 %d 件，assets 里还差 %d 件%s'
                  % (k, total, miss, '（跑不带 --dry-run 的那条命令补）' if miss else ' ✓'))
        for k in parts:
            if k in ('meshes', 'modules') and k not in scan:
                print('  源 %-8s 不可读（%s）—— 只校验了已提取的部分'
                      % (k, '目录不存在' if not os.path.isdir(
                          mesh_db if k == 'meshes' else meta_dir) else 'core 库不可用'))
        print()
        if notes and verbose:
            for m in notes[:10]:
                print('  note: %s' % m)
            if len(notes) > 10:
                print('  note: …… 另 %d 条' % (len(notes) - 10))
        if problems:
            print('校验 FAIL：%d 个问题' % len(problems))
            for m in problems[:20]:
                print('  - %s' % m)
            if len(problems) > 20:
                print('  …… 另 %d 条' % (len(problems) - 20))
            return 1
        print('校验 OK：检查 %d 个文件，assets 与 manifest 一致' % n)
        return 0

    # ---------------- 真提取 ----------------
    rc = 0
    t0 = time.time()
    if 'meshes' in parts:
        if not os.path.isdir(mesh_db):
            _missing_dir_hint('mesh', mesh_db, ENV_MESH)
            rc = 2
        else:
            print('\n① .xmsh -> %s' % os.path.join(out_root, 'meshes'))
            rows, st = extract_meshes(mesh_db, os.path.join(out_root, 'meshes'),
                                      force=a.force, limit=a.limit, verbose=verbose)
            mf = _manifest(rows, st['failed'], mesh_db,
                           os.path.join('assets', 'meshes'))
            mf_p = os.path.join(out_root, 'meshes', '_manifest.json')
            with open(mf_p, 'w', encoding='utf-8') as fh:
                json.dump(mf, fh, ensure_ascii=False, indent=1)
            print('  本次：新解 %d、跳过（已存在）%d、失败 %d；源目录共 %d 件'
                  % (st['ok'], st['skip'], st['fail'], st['source_total']))
            print('  目录汇总：manifest 记 ok=%d / fail=%d，%.2f MB / %d 面 -> %s'
                  % (mf['ok_count'], mf['fail_count'], mf['total_bytes'] / 1048576.0,
                     mf['total_triangles'], mf_p))
            if st['fail']:
                rc = 1
                for g, e in list(st['failed'].items())[:5]:
                    print('    !! %s：%s' % (g, str(e.get('error'))[:100]))

    if 'modules' in parts:
        if not os.path.isdir(meta_dir):
            _missing_dir_hint('meta', meta_dir, ENV_META)
            rc = 2
        else:
            print('\n② .x3d -> %s' % os.path.join(out_root, 'modules'))
            rows, st = extract_modules(meta_dir, os.path.join(out_root, 'modules'),
                                       force=a.force, limit=a.limit, verbose=verbose)
            mf = _modules_manifest(rows, st['failed'], meta_dir,
                                  os.path.join('assets', 'modules'))
            mf_p = os.path.join(out_root, 'modules', '_manifest.json')
            with open(mf_p, 'w', encoding='utf-8') as fh:
                json.dump(mf, fh, ensure_ascii=False, indent=1)
            print('  本次：新解 %d、跳过（已存在）%d、失败 %d；源目录共 %d 个 x3d'
                  % (st['ok'], st['skip'], st['fail'], st['source_total']))
            print('  目录汇总：manifest 记 ok=%d / 无几何 %d，%.2f MB / %d 面 -> %s'
                  % (mf['ok_count'], mf['empty_count'], mf['total_bytes'] / 1048576.0,
                     mf['total_triangles'], mf_p))
            if st['fail']:
                rc = 1

    print('\n用时 %.1f s。' % (time.time() - t0))
    if rc == 0:
        print('提取完成。下一步：python tools\\check_deps.py 或 python tools\\run_all.py')
    return rc


if __name__ == '__main__':
    sys.exit(main())
