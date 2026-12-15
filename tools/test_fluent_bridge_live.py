# -*- coding: utf-8 -*-
"""FluentControl 仿真 live 回归：按当前 profile 的 smoke_tests 跑几条最小配方。

只允许 Simulated 模式；CLI 会在软件未启动时自动拉起仿真。
    python tools/test_fluent_bridge_live.py

先在 tools/fluent_bridge/profiles.local.json 的当前 profile 里配置 smoke_tests，例如：
    "smoke_tests": [
      {"name": "water_10ul",
       "text": "从 你的源耗材[001] 取 10 µL 到 你的目标耗材[001] 的 A1，1 通道",
       "volume_ul": 10.0, "source": "你的源耗材[001]", "dest": "你的目标耗材[001]"}
    ]

每条有效配方都检查：CLI 返回 0、evidence 为 ok、运行到 RunModeRunFinished 并回 EditMode、
审计出现 LoadWorklist、生成的工作单体积/源/目标与 smoke_tests 一致。
最后跑一次 --mode real 保护测试：界面仍是 Simulated 时必须在 mode 阶段拒绝执行。
没有 profile 配置或 smoke_tests 时本脚本直接 SKIP（退出 0），方便公开仓库在无机器的环境里使用。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / 'tools'
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from fluent_bridge import cli  # noqa: E402

CLI = TOOLS / 'fluent_run.py'
REPORT = ROOT / 'out' / 'fluent_bridge' / 'live_test_report.json'


def _run_cli(args: list[str], timeout: int = 480):
    env = os.environ.copy()
    env['PYTHONUTF8'] = '1'
    env['PYTHONIOENCODING'] = 'utf-8'
    cmd = [sys.executable, str(CLI)] + args
    r = subprocess.run(cmd, cwd=str(ROOT), env=env, text=True, capture_output=True,
                       encoding='utf-8', errors='replace', timeout=timeout)
    data = None
    try:
        data = json.loads(r.stdout)
    except Exception:
        pass
    return r, data


def _check_case(case, r, data):
    errs = []
    if r.returncode != 0:
        errs.append('exit=%d' % r.returncode)
    if not isinstance(data, dict):
        errs.append('stdout 不是 JSON')
        return errs
    if data.get('ok') is not True:
        errs.append('ok=%r stage=%r error=%r' % (data.get('ok'), data.get('stage'), data.get('error')))
    run = data.get('run') or {}
    if run.get('run_finished') is not True:
        errs.append('run_finished=%r' % run.get('run_finished'))
    if run.get('final_state') != 'RunModeRunFinished':
        errs.append('final_state=%r' % run.get('final_state'))
    if 'Simulated' not in str(run.get('instrument_mode_ui')):
        errs.append('instrument_mode_ui=%r' % run.get('instrument_mode_ui'))
    seq = data.get('state_sequence') or []
    if not seq or seq[0] != 'EditMode' or seq[-1] != 'EditMode':
        errs.append('state_sequence=%r' % seq)
    summary = data.get('summary') or {}
    if case.get('volume_ul') is not None and summary.get('volume_ul') != case.get('volume_ul'):
        errs.append('volume=%r' % summary.get('volume_ul'))
    if case.get('source') is not None and summary.get('source') != case.get('source'):
        errs.append('source=%r' % summary.get('source'))
    if case.get('dest') is not None and summary.get('dest') != case.get('dest'):
        errs.append('dest=%r' % summary.get('dest'))
    if not any('LoadWorklist' in x for x in (data.get('audit_lines') or [])):
        errs.append('audit has no LoadWorklist')
    if not data.get('evidence') or not Path(data['evidence']).is_file():
        errs.append('evidence missing')
    return errs


def main() -> int:
    try:
        profiles, profile_name = cli.load_profiles()
    except cli.BridgeError as ex:
        print('SKIP: no usable profile configuration:', ex)
        return 0
    profile = profiles.get(profile_name) or {}
    cases = profile.get('smoke_tests') or []
    if not cases:
        print('SKIP: profile %r has no smoke_tests; configure them before running the live smoke test.' % profile_name)
        return 0

    report = {'started_at': time.strftime('%Y-%m-%dT%H:%M:%S'), 'profile': profile_name, 'cases': []}
    failures = 0
    last_valid = None
    for c in cases:
        print('=' * 78)
        print('CASE', c.get('name') or c.get('text', '')[:40])
        t0 = time.time()
        r, data = _run_cli([c['text'], '--profile', profile_name, '--mode', 'sim', '--json'])
        dt = time.time() - t0
        if data is None:
            print('FAIL stdout:', r.stdout[-2000:])
            print('stderr:', r.stderr[-3000:])
            report['cases'].append({'name': c.get('name'), 'ok': False, 'seconds': round(dt, 1),
                                    'error': 'stdout is not JSON'})
            failures += 1
            break
        errs = _check_case(c, r, data)
        ok = not errs
        print('%-4s %-26s %.1fs  evidence=%s' % ('PASS' if ok else 'FAIL', c.get('name'), dt, data.get('evidence')))
        if not ok:
            print('     ', '; '.join(errs))
            if r.stderr.strip():
                print('     stderr tail:', r.stderr.strip().splitlines()[-2:])
            failures += 1
            report['cases'].append({'name': c.get('name'), 'ok': False, 'seconds': round(dt, 1), 'errors': errs,
                                    'run_dir': data.get('run_dir')})
            break
        report['cases'].append({
            'name': c.get('name'), 'ok': True, 'seconds': round(dt, 1),
            'volume_ul': (data.get('summary') or {}).get('volume_ul'),
            'warnings': (data.get('run') or {}).get('run_finished_with_warnings'),
            'state_sequence': data.get('state_sequence'),
            'worklist': data.get('worklist_target'),
            'evidence': data.get('evidence'),
            'run_dir': data.get('run_dir'),
        })
        last_valid = data

    if failures == 0:
        # 上一条仿真运行成功，说明界面仍是 Simulated；此时 --mode real 必须在 mode gate 被挡住。
        print('=' * 78)
        print('CASE real_mode_guard')
        guard_text = cases[0]['text']
        r, data = _run_cli([guard_text, '--profile', profile_name, '--mode', 'real', '--json'])
        errs = []
        if r.returncode == 0:
            errs.append('guard exited 0')
        if not isinstance(data, dict):
            errs.append('stdout is not JSON')
        else:
            if data.get('ok') is not False:
                errs.append('guard ok=%r' % data.get('ok'))
            if data.get('stage') != 'mode':
                errs.append('stage=%r' % data.get('stage'))
            run = data.get('run') or {}
            if run.get('run_clicked') is not False:
                errs.append('run_clicked=%r' % run.get('run_clicked'))
            if not data.get('evidence') or not Path(data['evidence']).is_file():
                errs.append('evidence missing')
        ok = not errs
        print('%-4s %-26s %s' % ('PASS' if ok else 'FAIL', 'real_mode_guard', '; '.join(errs) or 'blocked before run'))
        report['real_mode_guard'] = {'ok': ok, 'errors': errs, 'result': data,
                                     'stderr_tail': r.stderr.strip().splitlines()[-2:] if r.stderr.strip() else []}
        if not ok:
            failures += 1
        # 保护测试没有执行方法，但会写工作单；放回最后一个有效工作单，保持载体路径和上次运行一致。
        try:
            if last_valid and last_valid.get('worklist_preview') and last_valid.get('worklist_target'):
                shutil.copyfile(last_valid['worklist_preview'], last_valid['worklist_target'])
                report['worklist_restored_from'] = last_valid['worklist_preview']
        except OSError as ex:
            report['worklist_restore_error'] = str(ex)

    report['finished_at'] = time.strftime('%Y-%m-%dT%H:%M:%S')
    report['failures'] = failures
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('=' * 78)
    print('report:', REPORT)
    print('LIVE RESULT:', 'PASS' if failures == 0 else 'FAIL', '(%d failures)' % failures)
    return 1 if failures else 0


if __name__ == '__main__':
    if any(a in ('-h', '--help') for a in sys.argv[1:]):
        print(__doc__)
        raise SystemExit(0)
    raise SystemExit(main())
