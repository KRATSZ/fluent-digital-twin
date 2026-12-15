# -*- coding: utf-8 -*-
"""FluentControl 桥接的快速离线自检。

不启动 FluentControl、不运行方法。检查示例 profile、载体方法发现、工作区校验、
dry-run CLI 和非法自然语言拒绝。
    python tools/test_fluent_bridge.py

首次使用先在 tools/fluent_bridge/profiles.local.json 配好 deck/method（可复制
profiles.example.json）并把一个可用配方放进 profile 的 smoke_tests。
没有配置时本脚本跳过依赖本机数据的检查（仍然退出 0），方便在无机器的环境运行。
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from fluent_bridge import cli  # noqa: E402


def main() -> int:
    failures = []
    skipped = []

    def finish():
        print('-' * 72)
        print('offline bridge: %d failed, %d skipped' % (len(failures), len(skipped)))
        return 1 if failures else 0

    def check(name, ok, detail=''):
        print('%-4s %-42s %s' % ('PASS' if ok else 'FAIL', name, detail))
        if not ok:
            failures.append(name)

    def skip(name, why):
        print('%-4s %-42s %s' % ('SKIP', name, why))
        skipped.append(name)

    check('bridge entry files exist',
          all(p.is_file() for p in (cli.DRIVE_PS1, cli.START_SIM_PS1, cli.PKG_DIR / 'prepare_call.ps1')),
          'drive/start/prepare scripts')
    if cli.EXAMPLE_PROFILES_PATH.is_file():
        try:
            ex = json.loads(cli._read_text(cli.EXAMPLE_PROFILES_PATH))
            ok = isinstance(ex.get('profiles'), dict) and bool(ex['profiles'])
            check('profiles.example.json parses', ok)
        except Exception as ex:
            check('profiles.example.json parses', False, str(ex))
    else:
        check('profiles.example.json exists', False, str(cli.EXAMPLE_PROFILES_PATH))

    try:
        profiles, default = cli.load_profiles()
    except cli.BridgeError as ex:
        skip('profile configuration', str(ex))
        return finish()
    check('default profile exists', default in profiles, default)
    if default not in profiles:
        return finish()
    profile = profiles[default] or {}

    deck_raw = profile.get('deck')
    if not deck_raw:
        skip('profile deck', 'profile has no deck field')
        return finish()
    deck_path = Path(deck_raw)
    if not deck_path.is_absolute():
        deck_path = (ROOT / deck_path).resolve()
    if not deck_path.is_file():
        check('profile deck exists', False, str(deck_path))
        return finish()
    try:
        deck = json.loads(cli._read_text(deck_path))
    except Exception as ex:
        check('profile deck JSON parses', False, str(ex))
        return finish()
    workspace = (deck.get('meta') or {}).get('workspace_name')
    check('deck declares workspace', bool(workspace), str(workspace))

    carrier = None
    method_name = profile.get('method')
    if not method_name:
        skip('carrier discovery', 'profile has no method field')
    elif not cli.DEFAULT_DB_DIR.is_dir():
        skip('carrier discovery', 'FluentControl DB not found')
    else:
        try:
            carrier = cli.discover_carrier(method_name)
        except cli.BridgeError as ex:
            check('carrier method discovered', False, str(ex))
    if carrier:
        check('carrier method discovered', carrier.method == method_name, carrier.method_file)
        check('carrier worklist path', bool(carrier.worklist_path) and
              carrier.worklist_path.lower().endswith('.gwl'), carrier.worklist_path or '')
        check('carrier has load + execute', carrier.has_load and carrier.has_execute)
        check('carrier uses legacy numeric wells', carrier.use_legacy)
        try:
            notes = cli.validate_carrier(carrier, deck)
            check('deck/carrier workspace match', True, '; '.join(notes))
        except cli.BridgeError as ex:
            check('deck/carrier workspace match', False, str(ex))
        bad = json.loads(json.dumps(deck))
        bad.setdefault('meta', {})['workspace_name'] = '__wrong__'
        try:
            cli.validate_carrier(carrier, bad)
            check('wrong workspace rejected', False)
        except cli.BridgeError as ex:
            check('wrong workspace rejected', True, str(ex)[:90])

    smoke_tests = profile.get('smoke_tests') or []
    if not smoke_tests:
        skip('CLI dry-run', 'profile has no smoke_tests')
        return finish()
    case = smoke_tests[0]
    text = case.get('text') if isinstance(case, dict) else None
    if not text:
        skip('CLI dry-run', 'first smoke_test has no text')
        return finish()
    if carrier is None:
        skip('CLI dry-run', 'carrier not available')
        return finish()

    with tempfile.TemporaryDirectory(prefix='fluent_bridge_test_') as td:
        td = Path(td)
        target = Path(carrier.worklist_path)
        target_before = target.read_bytes() if target.exists() else None
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main([text, '--profile', default, '--dry-run', '--json', '--out-dir', str(td / 'out')])
        try:
            data = json.loads(out.getvalue())
        except Exception as ex:
            data = {}
            check('CLI dry-run JSON', False, str(ex))
        else:
            check('CLI dry-run JSON', True)
        check('CLI dry-run rc=0', rc == 0, str(rc))
        check('CLI dry-run ok', data.get('ok') is True and data.get('dry_run') is True)
        check('CLI uses discovered worklist target', data.get('worklist_target') == carrier.worklist_path,
              str(data.get('worklist_target')))
        summary = data.get('summary') or {}
        if case.get('volume_ul') is not None:
            check('CLI dry-run volume', summary.get('volume_ul') == case.get('volume_ul'), str(summary.get('volume_ul')))
        if case.get('source') is not None:
            check('CLI dry-run source', summary.get('source') == case.get('source'), str(summary.get('source')))
        if case.get('dest') is not None:
            check('CLI dry-run dest', summary.get('dest') == case.get('dest'), str(summary.get('dest')))
        check('CLI dry-run did not claim evidence', data.get('evidence') is None)
        preview = Path(data.get('worklist_preview', ''))
        check('CLI preview file written', preview.is_file())
        target_after = target.read_bytes() if target.exists() else None
        check('CLI dry-run did not touch target', target_before == target_after)

        # 非法自然语言必须在生成阶段被拒。只有 smoke test 给了源/目标实例名时才构造。
        if case.get('source') and case.get('dest'):
            bad_text = '从 %s 取 -5 µL 到 %s 的 A1，1 通道' % (case['source'], case['dest'])
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = cli.main([bad_text, '--profile', default, '--dry-run', '--json',
                               '--out-dir', str(td / 'out_bad')])
            try:
                data = json.loads(out.getvalue())
            except Exception:
                data = {}
            check('invalid NL rejected', rc != 0 and data.get('stage') == 'generate', str(data.get('stage')))

    return finish()


if __name__ == '__main__':
    if any(a in ('-h', '--help') for a in sys.argv[1:]):
        print(__doc__)
        raise SystemExit(0)
    raise SystemExit(main())
