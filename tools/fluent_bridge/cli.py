# -*- coding: utf-8 -*-
"""一句中文 -> 工作单 -> FluentControl -> 审计回读。

入口见 tools/fluent_run.py。这个模块负责：
  * 读取台面 profile（默认 guv）
  * 从 FluentControl 载体方法自动发现工作单路径和工作区并做一致性校验
  * 生成/归一化 GWL，必要时自动拉起仿真软件
  * 调用 drive.ps1 执行并读回证据
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PKG_DIR = Path(__file__).resolve().parent
MCP_DIR = ROOT / 'servers' / 'fluent-mcp'
BASE_PROFILES_PATH = PKG_DIR / 'profiles.json'
LOCAL_PROFILES_PATH = PKG_DIR / 'profiles.local.json'
EXAMPLE_PROFILES_PATH = PKG_DIR / 'profiles.example.json'
DRIVE_PS1 = PKG_DIR / 'drive.ps1'
START_SIM_PS1 = PKG_DIR / 'ensure_sim.ps1'
DEFAULT_OUT_DIR = ROOT / 'out' / 'fluent_bridge'
DEFAULT_DB_DIR = Path(r'C:\ProgramData\Tecan\VisionX\DataBase\UserSpecific')
ONE_SHOT = ROOT / 'tools' / 'one_shot.py'

REF_RE = re.compile(r'<Reference>(.*?)</Reference>', re.S)


class BridgeError(RuntimeError):
    def __init__(self, stage: str, message: str):
        self.stage = stage
        super().__init__(message)


@dataclass
class Carrier:
    method: str
    method_file: str
    script_guid: str
    script_file: str
    workspace_name: str | None
    worklist_path: str | None
    use_legacy: bool
    has_load: bool
    has_execute: bool


def _read_text(path: Path) -> str:
    return path.read_text(encoding='utf-8-sig', errors='replace')


def _first_tag(text: str, tag: str):
    m = re.search(r'<' + re.escape(tag) + r'>(.*?)</' + re.escape(tag) + r'>', text, re.S)
    return m.group(1) if m else None


def _parse_references(text: str):
    out = []
    for block in REF_RE.findall(text):
        out.append({
            'guid': (_first_tag(block, 'Guid') or '').strip(),
            'type': (_first_tag(block, 'TypeId') or '').strip(),
            'name': (_first_tag(block, 'ObjectName') or '').strip(),
        })
    return out


def discover_carrier(method_name: str, db_dir: str | Path | None = None) -> Carrier:
    db = Path(db_dir) if db_dir else DEFAULT_DB_DIR
    if not db.is_dir():
        raise BridgeError('carrier', 'FluentControl 方法数据库不存在：%s' % db)
    hits = []
    for path in sorted(db.glob('*.xmth')):
        try:
            text = _read_text(path)
        except OSError:
            continue
        name = (_first_tag(text, 'ObjectName') or '').strip()
        if name == method_name:
            hits.append((path, text))
    if not hits:
        raise BridgeError(
            'carrier',
            '载体方法 %r 不在 %s 中。请先在 FluentControl 中建立并提交该方法。' % (method_name, db),
        )
    if len(hits) > 1:
        files = '; '.join(str(p) for p, _ in hits)
        raise BridgeError('carrier', '载体方法名 %r 对应多个文件，拒绝猜测：%s' % (method_name, files))
    method_file, method_text = hits[0]
    refs = _parse_references(method_text)
    script_ref = next((r for r in refs if r['type'].lower() == 'script'), None)
    if not script_ref or not script_ref['guid']:
        raise BridgeError('carrier', '方法 %r 没有 Script 引用：%s' % (method_name, method_file))
    script_file = db / (script_ref['guid'] + '.xscr')
    if not script_file.is_file():
        raise BridgeError('carrier', '方法引用的脚本文件不存在：%s' % script_file)
    script_text = _read_text(script_file)
    ws_ref = next((r for r in _parse_references(script_text) if r['type'].lower() == 'worktableworkspace'), None)
    wl_raw = _first_tag(script_text, 'WorklistPath')
    wl_path = None
    if wl_raw:
        wl_path = html.unescape(wl_raw).strip().strip('"\' ')
        if not wl_path:
            wl_path = None
    legacy = (_first_tag(script_text, 'UseLegacyGwlFileFormat') or '').strip().lower() == 'true'
    return Carrier(
        method=method_name,
        method_file=str(method_file),
        script_guid=script_ref['guid'],
        script_file=str(script_file),
        workspace_name=ws_ref['name'] if ws_ref else None,
        worklist_path=wl_path,
        use_legacy=legacy,
        has_load=bool(re.search(r'LoadWorklistStatementData', script_text)),
        has_execute=bool(re.search(r'ExecuteWorklistStatementData', script_text)),
    )


def validate_carrier(carrier: Carrier, deck_data: dict) -> list[str]:
    warnings = []
    if not carrier.has_load or not carrier.has_execute:
        raise BridgeError(
            'validation',
            '载体脚本 %s 需要同时包含 Load Worklist 和 Execute Worklist 语句。' % carrier.script_file,
        )
    if not carrier.use_legacy:
        raise BridgeError(
            'validation',
            '载体脚本 %s 的 UseLegacyGwlFileFormat 不是 True；当前生成器输出数字孔位，'
            '不能直接交给字母孔位解析器。' % carrier.script_file,
        )
    if not carrier.worklist_path:
        raise BridgeError('validation', '载体脚本没有可用的 WorklistPath：%s' % carrier.script_file)
    target = Path(carrier.worklist_path)
    if not target.is_absolute():
        raise BridgeError('validation', 'WorklistPath 不是绝对路径：%s' % target)
    if not target.parent.is_dir():
        raise BridgeError('validation', 'WorklistPath 的目录不存在：%s' % target.parent)
    deck_ws = (deck_data.get('meta') or {}).get('workspace_name')
    if deck_ws and carrier.workspace_name:
        if str(deck_ws).strip().lower() != carrier.workspace_name.strip().lower():
            raise BridgeError(
                'validation',
                '台面工作区不匹配：deck JSON 是 %r，载体方法绑定的是 %r。请换用对应 profile 或重新生成台面 JSON。'
                % (deck_ws, carrier.workspace_name),
            )
    elif not deck_ws:
        warnings.append('deck JSON 没有 meta.workspace_name，工作区一致性校验已跳过')
    elif not carrier.workspace_name:
        warnings.append('载体脚本没有 WorktableWorkspace 引用，工作区一致性校验已跳过')
    return warnings


def load_profiles() -> tuple[dict, str]:
    profiles = {}
    default = None
    sources = []
    for path in (BASE_PROFILES_PATH, LOCAL_PROFILES_PATH):
        if not path.is_file():
            continue
        sources.append(path)
        try:
            data = json.loads(_read_text(path))
        except Exception as ex:
            raise BridgeError('config', 'profile 文件解析失败：%s：%s' % (path, ex))
        part = data.get('profiles') or {}
        if not isinstance(part, dict):
            raise BridgeError('config', 'profile 文件里的 profiles 不是对象：%s' % path)
        profiles.update(part)
        if data.get('default'):
            default = str(data['default'])
    if not sources:
        raise BridgeError(
            'config',
            '找不到 profile 配置。请复制 %s 为 %s，填写自己的 deck 和 method。'
            % (EXAMPLE_PROFILES_PATH.name, LOCAL_PROFILES_PATH.name),
        )
    if not profiles:
        raise BridgeError('config', 'profile 配置里没有 profiles 定义：%s' % '; '.join(str(p) for p in sources))
    if default is not None and default not in profiles:
        raise BridgeError('config', '默认 profile %r 不存在；可用：%s' % (default, ', '.join(profiles)))
    if default is None:
        default = next(iter(profiles))
    return profiles, default


def normalize_rack_types(gwl_path: Path, deck_path: Path):
    """把 A/D 行的 RackType 改成目标工作区真实耗材模板名。"""
    if str(MCP_DIR) not in sys.path:
        sys.path.insert(0, str(MCP_DIR))
    from core import nl, labware  # noqa: E402

    instances = nl.deck_names(str(deck_path))
    mapping = {}
    for inst in instances:
        if not inst.get('labware'):
            continue
        model = labware.model_for_instance(inst)
        if model:
            actual = model.get('object_name') or model.get('name')
            if actual:
                mapping[inst['name']] = actual
    notes = []
    out = []
    for line_no, line in enumerate(_read_text(gwl_path).splitlines(), 1):
        if not line or line.startswith('#'):
            out.append(line)
            continue
        fields = line.split(';')
        if fields[0] in ('A', 'D') and len(fields) >= 4:
            label = fields[1].strip().strip('"')
            actual = mapping.get(label)
            if not actual:
                raise BridgeError(
                    'normalize',
                    '工作单第 %d 行引用了台面上不存在的耗材实例：%r' % (line_no, label),
                )
            if fields[3] != actual:
                notes.append('RackType %r -> %r' % (fields[3], actual))
                fields[3] = actual
            out.append(';'.join(fields))
        else:
            out.append(line)
    return out, notes


def _env() -> dict:
    env = os.environ.copy()
    env['PYTHONUTF8'] = '1'
    env['PYTHONIOENCODING'] = 'utf-8'
    return env


def _tail(text: str, n: int = 20) -> str:
    lines = [x for x in (text or '').splitlines() if x.strip()]
    return '\n'.join(lines[-n:])


def _tail_file(path: Path, n: int = 20) -> str:
    try:
        return _tail(_read_text(path), n)
    except OSError:
        return ''


def generate_worklist(text: str, deck_path: Path, run_dir: Path):
    tag = 'nlrun'
    cmd = [
        sys.executable, str(ONE_SHOT), text,
        '--deck', str(deck_path), '--no-anim', '--out-dir', str(run_dir), '--tag', tag,
    ]
    try:
        r = subprocess.run(
            cmd, cwd=str(ROOT), env=_env(), text=True, capture_output=True,
            encoding='utf-8', errors='replace', timeout=120,
        )
    except subprocess.TimeoutExpired as ex:
        raise BridgeError('generate', '工作单生成超时（120s）：%s' % ex)
    combined = (r.stdout or '') + (r.stderr or '')
    (run_dir / 'one_shot.log').write_text(combined, encoding='utf-8')
    if r.returncode != 0:
        raise BridgeError('generate', '自然语言解析/校验未通过（exit %d）\n%s' % (r.returncode, _tail(combined, 30)))
    gwl = run_dir / (tag + '.gwl')
    ir_path = run_dir / ('ir_' + tag + '.json')
    if not gwl.is_file() or not ir_path.is_file():
        raise BridgeError('generate', 'one_shot 未生成预期产物：%s / %s' % (gwl, ir_path))
    ir = json.loads(_read_text(ir_path))
    report = ir.get('report') or {}
    summary = {
        'source': report.get('source'),
        'dest': report.get('dest'),
        'volume_ul': report.get('volume_ul'),
        'wells': report.get('wells'),
        'channels': report.get('channels'),
        'change_tips': report.get('change_tips'),
        'operations': report.get('operations') or [],
    }
    return gwl, ir_path, summary


def _unique_run_dir(parent: Path) -> Path:
    base = time.strftime('%Y%m%d-%H%M%S')
    candidate = parent / base
    i = 2
    while candidate.exists():
        candidate = parent / ('%s-%d' % (base, i))
        i += 1
    candidate.mkdir(parents=True)
    return candidate


def _run_ps(script: Path, args: list[str], timeout: int | None = None):
    cmd = ['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(script)] + args
    return subprocess.run(
        cmd, cwd=str(ROOT), env=_env(), text=True, capture_output=True,
        encoding='utf-8', errors='replace', timeout=timeout,
    )


def fluent_process_running() -> bool:
    r = subprocess.run(
        ['powershell.exe', '-NoProfile', '-Command',
         'if (Get-Process SystemSW -ErrorAction SilentlyContinue) { exit 0 } else { exit 1 }'],
        cwd=str(ROOT), env=_env(), text=True, capture_output=True,
        encoding='utf-8', errors='replace', timeout=20,
    )
    return r.returncode == 0


def ensure_sim(run_dir: Path) -> Path:
    log = run_dir / 'ensure_sim.log'
    r = _run_ps(
        START_SIM_PS1,
        ['-LogPath', str(log), '-TimeoutSec', '180'],
        timeout=220,
    )
    if r.returncode != 0:
        detail = _tail_file(log) or _tail((r.stdout or '') + (r.stderr or ''), 20)
        raise BridgeError('start', 'FluentControl 仿真启动/就绪失败。\n%s' % detail)
    return log


def _state_sequence(evidence: dict) -> list[str]:
    out = []
    for item in evidence.get('states') or []:
        if isinstance(item, dict):
            s = item.get('state')
            if s and (not out or out[-1] != s):
                out.append(str(s))
    return out


def _key_audit_lines(lines) -> list[str]:
    out = []
    for item in lines or []:
        line = str(item).strip()
        if not line:
            continue
        if re.fullmatch(r'[0-9A-Fa-f]{64,}', line):
            continue  # 审计文件末尾的签名行
        out.append(line)
    return out


def _emit(result: dict, as_json: bool):
    run_dir = result.get('run_dir')
    if run_dir:
        try:
            (Path(run_dir) / 'result.json').write_text(
                json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        except OSError:
            pass
    if as_json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        _print_human(result)


def _print_human(result: dict) -> None:
    if result.get('ok'):
        print('输入:', result.get('text', ''))
        summary = result.get('summary') or {}
        if summary.get('source') and summary.get('dest'):
            print('理解: %s -> %s | %s µL | 孔位 %s | %s 通道' % (
                summary.get('source'), summary.get('dest'),
                summary.get('volume_ul'), summary.get('wells'), summary.get('channels')))
        elif summary.get('operations'):
            print('操作:', ', '.join(str(op.get('op')) for op in summary['operations'] if isinstance(op, dict)))
        print('配置: profile=%s method=%s workspace=%s mode=%s' % (
            result.get('profile'), result.get('method'), result.get('workspace'), result.get('mode')))
        if result.get('dry_run'):
            print('工作单预览: %s' % result.get('worklist_preview'))
            print('dry-run：没有写载体工作单路径，也没有启动 FluentControl。')
        else:
            print('工作单: %s' % result.get('worklist_target'))
        lines = result.get('worklist_lines') or []
        if lines:
            for line in lines[:30]:
                print('  ' + line)
            if len(lines) > 30:
                print('  ...（共 %d 行，完整内容见预览文件）' % len(lines))
        if not result.get('dry_run'):
            run = result.get('run') or {}
            if run.get('run_clicked'):
                warns = '（有警告）' if run.get('run_finished_with_warnings') else ''
                print('运行: 成功%s | 最终状态 %s' % (warns, run.get('final_state')))
                seq = result.get('state_sequence') or []
                if seq:
                    print('状态: %s' % ' -> '.join(seq))
                for line in result.get('audit_lines') or []:
                    print('审计:', line)
            else:
                print('运行: 未完成 | 最终状态 %s' % run.get('final_state'))
        if result.get('evidence'):
            print('证据: %s' % result.get('evidence'))
        if result.get('request'):
            print('请求: %s' % result.get('request'))
        if result.get('start_log'):
            print('启动日志: %s' % result.get('start_log'))
        for w in result.get('warnings') or []:
            print('提示:', w)
    else:
        print('失败: 阶段=%s 原因=%s' % (result.get('stage'), result.get('error')))
        if result.get('text'):
            print('输入:', result.get('text'))
        if result.get('profile'):
            print('配置: profile=%s method=%s mode=%s' % (
                result.get('profile'), result.get('method'), result.get('mode')))
        preview = result.get('worklist_preview')
        if preview and Path(preview).is_file():
            print('工作单预览: %s' % preview)
        if result.get('evidence'):
            print('证据: %s' % result.get('evidence'))
        if result.get('run_dir'):
            print('运行目录: %s' % result.get('run_dir'))
        if result.get('start_log'):
            print('启动日志: %s' % result.get('start_log'))


def build_parser() -> argparse.ArgumentParser:
    epilog = (
        '示例：\n'
        '  python tools\\fluent_run.py "从 300ml SBS[001] 取 25 µL 到 96 Deep Well 2mL U bottom[001] 的 A1，1 通道"\n'
        '  python tools\\fluent_run.py "..." --mode real\n'
        '  python tools\\fluent_run.py "..." --dry-run\n'
        '  python tools\\fluent_run.py --list-profiles\n'
    )
    ap = argparse.ArgumentParser(
        description='一句中文 -> FluentControl 工作单 -> 载体方法 -> 运行 -> 审计回读。',
        epilog=epilog,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument('text', nargs='?', help='受控句式的一句中文')
    ap.add_argument('--profile', help='台面 profile 名称（默认取 profiles.json 中的 default）')
    ap.add_argument('--deck', help='覆盖 profile 里的台面 JSON 路径')
    ap.add_argument('--method', help='覆盖 profile 里的载体方法名')
    ap.add_argument('--mode', choices=['sim', 'real'], help='sim 或 real（默认取 profile 的 mode）')
    ap.add_argument('--dry-run', action='store_true', help='只生成并校验工作单，不动 FluentControl')
    ap.add_argument('--no-start', action='store_true', help='仿真模式下不自动启动 FluentControl')
    ap.add_argument('--json', action='store_true', help='只向 stdout 输出一个 JSON 结果（过程信息走 stderr）')
    ap.add_argument('--timeout', type=int, default=300, help='驱动每一步的超时时间（秒，默认 300）')
    ap.add_argument('--out-dir', default=str(DEFAULT_OUT_DIR), help='每次运行的证据目录根')
    ap.add_argument('--list-profiles', action='store_true', help='列出可用 profile 后退出')
    return ap


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass
    ap = build_parser()
    args = ap.parse_args(argv)

    def say(msg: str):
        print(msg, file=sys.stderr if args.json else sys.stdout)

    # 先处理 profile 列表，此时不需要 text。
    if args.list_profiles:
        try:
            profiles, default = load_profiles()
        except BridgeError as ex:
            print('失败: %s' % ex, file=sys.stderr)
            return 2
        for name, p in profiles.items():
            mark = '*' if name == default else ' '
            print('%s %-10s %s' % (mark, name, (p or {}).get('description', '')))
            print('            deck=%s' % (p or {}).get('deck'))
            print('            method=%s mode=%s' % ((p or {}).get('method'), (p or {}).get('mode', 'sim')))
        return 0
    if not args.text:
        ap.error('缺少中文指令；如果只想看 profile，用 --list-profiles。')

    result = {
        'ok': False,
        'dry_run': bool(args.dry_run),
        'stage': 'init',
        'error': None,
        'profile': None,
        'mode': None,
        'method': None,
        'workspace': None,
        'deck': None,
        'text': args.text,
        'worklist_target': None,
        'worklist_preview': None,
        'worklist_lines': [],
        'run_dir': None,
        'request': None,
        'evidence': None,
        'start_log': None,
        'summary': {},
        'audit_lines': [],
        'state_sequence': [],
        'run': {},
        'warnings': [],
    }
    run_dir = None
    try:
        profiles, default_name = load_profiles()
        pname = args.profile or default_name
        if pname not in profiles:
            raise BridgeError('config', 'profile %r 不存在；可用：%s' % (pname, ', '.join(profiles)))
        profile = profiles[pname] or {}
        deck_raw = args.deck or profile.get('deck')
        method = args.method or profile.get('method')
        mode = args.mode or profile.get('mode') or 'sim'
        if not deck_raw:
            raise BridgeError('config', 'profile %r 没有 deck 路径' % pname)
        if not method:
            raise BridgeError('config', 'profile %r 没有 method' % pname)
        deck_path = Path(deck_raw)
        if not deck_path.is_absolute():
            deck_path = (ROOT / deck_path).resolve()
        if not deck_path.is_file():
            raise BridgeError('config', '台面 JSON 不存在：%s' % deck_path)
        result.update(profile=pname, method=method, mode=mode, deck=str(deck_path))
        try:
            deck_data = json.loads(_read_text(deck_path))
        except Exception as ex:
            raise BridgeError('config', '台面 JSON 解析失败：%s' % ex)

        carrier = discover_carrier(method)
        notes = validate_carrier(carrier, deck_data)
        result.update(workspace=carrier.workspace_name, warnings=notes)
        target = Path(carrier.worklist_path)

        run_dir = _unique_run_dir(Path(args.out_dir))
        result['run_dir'] = str(run_dir)
        result['request'] = str(run_dir / 'request.json')
        result['worklist_preview'] = str(run_dir / 'nlrun_normalized.gwl')
        result['worklist_target'] = str(target)
        request = {
            'created_at': time.strftime('%Y-%m-%dT%H:%M:%S'),
            'text': args.text,
            'profile': pname,
            'deck': str(deck_path),
            'method': method,
            'mode': mode,
            'workspace': carrier.workspace_name,
            'worklist_target': str(target),
            'dry_run': bool(args.dry_run),
            'carrier': {
                'method_file': carrier.method_file,
                'script_file': carrier.script_file,
                'script_guid': carrier.script_guid,
                'use_legacy_gwl': carrier.use_legacy,
                'has_load_worklist': carrier.has_load,
                'has_execute_worklist': carrier.has_execute,
            },
        }
        (run_dir / 'request.json').write_text(
            json.dumps(request, ensure_ascii=False, indent=2), encoding='utf-8')

        say('[1/3] 生成工作单...')
        gwl, ir_path, summary = generate_worklist(args.text, deck_path, run_dir)
        result['summary'] = summary
        norm_lines, notes = normalize_rack_types(gwl, deck_path)
        result['warnings'].extend(notes)
        preview = run_dir / 'nlrun_normalized.gwl'
        preview.write_text('\n'.join(norm_lines) + '\n', encoding='utf-8', newline='\n')
        result['worklist_lines'] = norm_lines

        if args.dry_run:
            result.update(ok=True, stage='dry-run', error=None)
            _emit(result, args.json)
            return 0

        say('[2/3] 检查 FluentControl 状态...')
        if mode == 'sim' and not args.no_start:
            say('      确保仿真软件已启动并就绪...')
            result['start_log'] = str(ensure_sim(run_dir))
        else:
            if not fluent_process_running():
                hint = '先启动 FluentControl，或在仿真模式下去掉 --no-start。'
                if mode == 'real':
                    hint = '真机模式需要先在已连接仪器的 FluentControl 主机上启动并切到 real 模式；本命令不会自动启动真机软件。'
                raise BridgeError('preflight', 'FluentControl 未运行。' + hint)

        if target.exists():
            prev = run_dir / 'previous_worklist.gwl'
            shutil.copyfile(target, prev)
        target.write_text('\n'.join(norm_lines) + '\n', encoding='utf-8', newline='\n')
        say('      工作单写入 %s' % target)

        say('[3/3] 准备并执行载体方法 %s（mode=%s）...' % (method, mode))
        evidence = run_dir / 'evidence.json'
        ps = _run_ps(
            DRIVE_PS1,
            ['-MethodName', method, '-Mode', mode, '-EvidencePath', str(evidence),
             '-TimeoutSec', str(args.timeout), '-WorklistPath', str(target)],
            timeout=max(60, args.timeout + 120),
        )
        (run_dir / 'driver.log').write_text(
            (ps.stdout or '') + (ps.stderr or ''), encoding='utf-8')
        if not evidence.is_file():
            raise BridgeError(
                'run',
                '驱动没有生成证据文件（exit %s）。\n%s'
                % (ps.returncode, _tail((ps.stdout or '') + (ps.stderr or ''), 20)),
            )
        try:
            data = json.loads(_read_text(evidence))
        except Exception as ex:
            raise BridgeError('evidence', '证据 JSON 无法解析：%s' % ex)
        result['evidence'] = str(evidence)
        result['run'] = {
            'method': data.get('method'),
            'mode_expected': data.get('mode_expected'),
            'instrument_mode_ui': data.get('instrument_mode_ui'),
            'final_state': data.get('final_state'),
            'run_clicked': data.get('run_clicked'),
            'run_finished': data.get('run_finished'),
            'run_finished_with_warnings': data.get('run_finished_with_warnings'),
            'states': data.get('states') or [],
            'dialogs': data.get('dialogs') or [],
        }
        result['audit_lines'] = _key_audit_lines(data.get('audit_new_lines') or [])
        result['state_sequence'] = _state_sequence(data)
        result['audit_file'] = data.get('audit_file')
        if data.get('ok'):
            result.update(ok=True, stage='done', error=None)
            _emit(result, args.json)
            return 0
        result.update(
            ok=False,
            stage=(data.get('stage') or 'run'),
            error=(data.get('error') or 'FluentControl 运行未成功'),
        )
        _emit(result, args.json)
        return 1
    except BridgeError as ex:
        result.update(ok=False, stage=ex.stage, error=str(ex))
        _emit(result, args.json)
        return 2
    except Exception as ex:  # 保底：不让 CLI 直接吐 traceback
        result.update(ok=False, stage='internal', error='%s: %s' % (type(ex).__name__, ex))
        _emit(result, args.json)
        return 3


if __name__ == '__main__':
    raise SystemExit(main())
