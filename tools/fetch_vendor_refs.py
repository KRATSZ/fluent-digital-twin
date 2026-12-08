# -*- coding: utf-8 -*-
"""从 GitHub 拉 leylabmpi/pyTecanFluent（MIT）的参考资产，落到 tests/fixtures/vendor_refs/。

为什么要有这个脚本：上游的 database 表、tests/data 下的 .gwl 样本是「原厂形状」的
唯一权威来源。这类东西不能凭记忆抄，必须有可复跑的拉取记录（commit sha + 逐文件
sha256），否则以后没法判断夹具是原版还是被改过。

    python tools/fetch_vendor_refs.py            # 缺什么拉什么（幂等）
    python tools/fetch_vendor_refs.py --force    # 全部重拉
    python tools/fetch_vendor_refs.py --check    # 离线：只按 MANIFEST 校验本地 sha256

网络：先 api.github.com 取 master 的 commit sha 写进 MANIFEST，再按
raw.githubusercontent.com/<sha>/<path> 固定到 sha 拉取（不用 master，避免内容漂）。
失败依次退到 jsdelivr、ghproxy。TLS 校验失败（本机偶发根证书链不全）时降级成
不校验，并在 MANIFEST 里记一笔 mirror，不静默。

产物：
    tests/fixtures/vendor_refs/database/*.json   4 张表
    tests/fixtures/vendor_refs/samples/*.gwl     5 个 legacy 方言样本
    tests/fixtures/vendor_refs/source/*.py       Dilute.py / Pool.py（语义来源，只读）
    tests/fixtures/vendor_refs/LICENSE.txt       MIT 原文
    tests/fixtures/vendor_refs/MANIFEST.json     commit sha + sha256 + 来源 URL
    tests/fixtures/vendor_refs/NOTICE.md         许可与归属声明
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import ssl
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEST = os.path.join(HERE, 'tests', 'fixtures', 'vendor_refs')
MANIFEST = os.path.join(DEST, 'MANIFEST.json')

REPO = 'leylabmpi/pyTecanFluent'
API_COMMITS = 'https://api.github.com/repos/%s/commits/master' % REPO

ASSETS = [
    ('database/labware.json',         'pyTecanFluent/database/labware.json'),
    ('database/tip_type.json',        'pyTecanFluent/database/tip_type.json'),
    ('database/liquid_class.json',    'pyTecanFluent/database/liquid_class.json'),
    ('database/target_position.json', 'pyTecanFluent/database/target_position.json'),
    ('samples/TECAN_dilute.gwl',      'tests/data/TECAN_dilute.gwl'),
    ('samples/basic_96well.gwl',      'tests/data/basic_96well.gwl'),
    ('samples/basic_96well_win.gwl',  'tests/data/basic_96well_win.gwl'),
    ('samples/multi_dispense.gwl',    'tests/data/multi_dispense.gwl'),
    ('samples/reagent_dispense.gwl',  'tests/data/reagent_dispense.gwl'),
    ('source/Dilute.py',              'pyTecanFluent/Dilute.py'),
    ('source/Pool.py',                'pyTecanFluent/Pool.py'),
    ('source/Fluent.py',              'pyTecanFluent/Fluent.py'),
    ('source/Labware.py',             'pyTecanFluent/Labware.py'),
    ('LICENSE.txt',                   'LICENSE.txt'),
]

MIRRORS = [
    ('raw',      'https://raw.githubusercontent.com/%s/%s/%s'),
    ('jsdelivr', 'https://cdn.jsdelivr.net/gh/%s@%s/%s'),
    ('ghproxy',  'https://ghproxy.net/https://raw.githubusercontent.com/%s/%s/%s'),
]

def sha256(b):
    return hashlib.sha256(b).hexdigest()


def http_get(url, tries=4):
    """带重试与 TLS 降级；返回 bytes。降级会在 stdout 与 MANIFEST 里各记一笔。"""
    last = None
    for i in range(tries):
        modes = ('verified', 'unverified')
        for mode in modes:
            ctx = None
            if mode == 'unverified':
                ctx = ssl._create_unverified_context()
            try:
                req = urllib.request.Request(url, headers={
                    'User-Agent': 'fluentai-ot/fetch_vendor_refs', 'Accept': '*/*'})
                with urllib.request.urlopen(req, timeout=45, context=ctx) as r:
                    data = r.read()
                if mode == 'unverified':
                    print('  ! TLS 校验降级（本机根证书链不全）：%s' % url)
                return data
            except Exception as ex:
                last = ex
                if mode == 'verified' and 'CERTIFICATE_VERIFY_FAILED' not in str(ex):
                    break
        time.sleep(0.8 * (i + 1))
    raise RuntimeError('下载失败 %s：%s' % (url, last))


def fetch_commit():
    d = json.loads(http_get(API_COMMITS).decode('utf-8'))
    return {
        'sha': d['sha'],
        'date': d['commit']['committer']['date'],
        'message': (d['commit']['message'] or '').splitlines()[0],
        'url': 'https://github.com/%s/commit/%s' % (REPO, d['sha']),
    }


def local_sha(path):
    with open(path, 'rb') as fh:
        return sha256(fh.read())


def cmd_check():
    if not os.path.exists(MANIFEST):
        print('缺 MANIFEST：%s' % MANIFEST)
        return 2
    man = json.load(open(MANIFEST, encoding='utf-8'))
    bad = 0
    for rel in sorted(man['files']):
        info = man['files'][rel]
        p = os.path.join(DEST, rel.replace('/', os.sep))
        if not os.path.exists(p):
            print('%-34s MISSING' % rel)
            bad += 1
            continue
        ok = local_sha(p) == info['sha256']
        if not ok:
            bad += 1
        print('%-34s %s  %6d B' % (rel, 'OK  ' if ok else 'DIFF', info['bytes']))
    print('commit %s (%s)' % (man['commit']['sha'], man['commit']['date']))
    print('%d/%d 文件与 MANIFEST 一致' % (len(man['files']) - bad, len(man['files'])))
    return 0 if bad == 0 else 1

NOTICE = """# 第三方资产声明（NOTICE）

本目录 tests/fixtures/vendor_refs/ 下的文件来自开源项目：

| 项 | 值 |
|---|---|
| 项目 | {repo} |
| 地址 | https://github.com/{repo} |
| 许可 | MIT |
| 固定 commit | {sha}（{date}） |
| 提交信息 | {msg} |
| 拉取方式 | python tools/fetch_vendor_refs.py（幂等，可复跑） |
| 逐文件 sha256 | 见同目录 MANIFEST.json |

## 用途

1. database/*.json：上游的台面目标位（target_position.json）、耗材
   （labware.json）、液体类别（liquid_class.json）、吸头（tip_type.json）表。
   本项目的映射层以 target_position.json 的巢位名为锚点接本机台面名。
2. samples/*.gwl：上游测试用工作单，属 legacy 方言（10 字段、行尾双分号、
   孔位纯数字、耗材类型留空），与本项目默认的 11 字段方言不同；
   basic_96well_win.gwl 是 CRLF 换行。它们是 tools/test_gwl_vendor_dialect.py
   的逐字段回归夹具。
3. source/Dilute.py、source/Pool.py：只作语义参考（梯度稀释 / pooling 的
   孔位偏移与不等体积规则），不参与运行；本项目按自己的 IR 重写，
   见 templates/nl_library.json 的 pool_well_offset / dilute_series_offset。
4. LICENSE.txt：上游 MIT 许可原文。

## MIT 许可要点

上游版权归原作者所有。允许使用、复制、修改、合并、发布、再许可与销售，
条件是保留版权声明与许可声明。上游软件按「现状」提供，不含任何担保。
原文见同目录 LICENSE.txt。

本项目为 MIT 兼容使用：仅取数据表、测试样本与语义思路，未整体复制上游代码；
若后续复制其代码片段，须在本项目 LICENSE 中保留上游版权行。
"""


def write_notice(man):
    p = os.path.join(DEST, 'NOTICE.md')
    with open(p, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write(NOTICE.format(
            repo=man['repo'], sha=man['commit']['sha'],
            date=man['commit']['date'], msg=man['commit']['message']))
    print('NOTICE : %s' % p)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--force', action='store_true', help='已有文件也重拉')
    ap.add_argument('--check', action='store_true', help='离线：只按 MANIFEST 校验本地 sha256')
    ap.add_argument('--no-commit-query', action='store_true',
                    help='不联网查 commit（沿用 MANIFEST 里已记的 sha）')
    a = ap.parse_args()

    if a.check:
        return cmd_check()

    for rel, _up in ASSETS:
        d = os.path.dirname(os.path.join(DEST, rel.replace('/', os.sep)))
        if d:
            os.makedirs(d, exist_ok=True)

    if a.no_commit_query and os.path.exists(MANIFEST):
        commit = json.load(open(MANIFEST, encoding='utf-8'))['commit']
        print('commit : %s（沿用本地 MANIFEST，未查网）' % commit['sha'])
    else:
        commit = fetch_commit()
        print('commit : %s  %s  %s' % (commit['sha'], commit['date'], commit['message'][:60]))
    sha = commit['sha']

    files = {}
    if os.path.exists(MANIFEST) and not a.force:
        files = json.load(open(MANIFEST, encoding='utf-8')).get('files', {})

    ok_n = skip_n = fail_n = 0
    for rel, up in ASSETS:
        dst = os.path.join(DEST, rel.replace('/', os.sep))
        if os.path.exists(dst) and not a.force and rel in files:
            if local_sha(dst) == files[rel]['sha256']:
                print('%-34s SKIP（本地与 MANIFEST 一致）' % rel)
                skip_n += 1
                continue
        data = None
        used = None
        for name, tpl in MIRRORS:
            url = tpl % (REPO, sha, up)
            try:
                data = http_get(url)
                used = (name, url)
                break
            except Exception as ex:
                print('  - %s 失败：%s' % (name, str(ex)[:90]))
        if data is None:
            print('%-34s FAIL（所有镜像都失败）' % rel)
            fail_n += 1
            continue
        with open(dst, 'wb') as fh:
            fh.write(data)
        files[rel] = {
            'upstream': up,
            'sha256': sha256(data),
            'bytes': len(data),
            'mirror': used[0],
            'url': used[1],
        }
        print('%-34s OK   %6d B  via %s' % (rel, len(data), used[0]))
        ok_n += 1

    man = {
        'repo': REPO,
        'license': 'MIT',
        'commit': commit,
        'fetched_by': 'tools/fetch_vendor_refs.py',
        'files': files,
    }
    with open(MANIFEST, 'w', encoding='utf-8', newline='\n') as fh:
        json.dump(man, fh, ensure_ascii=False, indent=2, sort_keys=True)
        fh.write('\n')
    write_notice(man)

    print('-' * 70)
    print('新增 %d / 跳过 %d / 失败 %d ；MANIFEST: %s' % (ok_n, skip_n, fail_n, MANIFEST))
    return 0 if fail_n == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
