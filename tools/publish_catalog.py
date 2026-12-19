"""Build a public feed from reviewed deltas. Never reads a local model library."""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import engine as e
import inventory
import public_catalog as catalog

ADVICE = {'base', 'priority', 'advice'}
BRANCH = 'refs/heads/catalog'


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise e.Invalid('审核输入含重复字段。')
    return obj


def key(row):
    return row['base'] or row['repo'].lower()


def build(previous, changes, approved=False):
    old = catalog.parse(previous) if previous is not None else {'entries': [], 'revision': 0}
    entries = {key(row): row for row in old['entries']}
    if type(changes) is not list or len(changes) > 256:
        raise e.Invalid('审核输入应为至多 256 个对象组成的数组。')
    seen = set()
    for row in changes:
        if type(row) is not dict or set(row) not in (ADVICE, ADVICE | {'repo', 'commit'}):
            raise e.Invalid('仅接受建议或带仓库及完整提交号的审核条目。')
        if 'repo' in row:
            if not approved:
                raise e.Invalid('下载规格需人工复核后加 --approve-downloads。')
            if (type(row['repo']) is not str or type(row['commit']) is not str
                    or not re.fullmatch('[0-9a-f]{40}', row['commit'])):
                raise e.Invalid('仓库或提交号无效。')
            inventory.extra(row['repo'])  # validate before issuing any request
            folder = 'Models/feed'
            files = e.repository(row['repo'], row['commit'], folder)
            row = dict(row, files=sorted([[f.rel[len(folder)+1:], f.size, f.digest] for f in files]))
        else:
            catalog.validate_entry(row)
            row = {**entries.get(row['base'], {}), **row}
        catalog.validate_entry(row)
        k = key(row)
        if k in seen:
            raise e.Invalid('同一批次内模型重复。')
        entries[k] = row
        seen.add(k)
    if list(entries.values()) == old['entries']:
        return None
    today = datetime.now(timezone(timedelta(hours=8))).date().isoformat()
    data = dict(schema=1, revision=old['revision'] + 1, updated=today, entries=list(entries.values()))
    raw = (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode()
    catalog.parse(raw)
    return raw


def git(path, *args, data=None, env=None):
    result = subprocess.run(['git', '-C', str(path), *args], input=data, capture_output=True,
                            check=True, timeout=120, env=env)
    return result.stdout.decode('utf-8').strip()


def push(path, raw, repo):
    if not re.fullmatch(r'[a-zA-Z0-9-]+/[a-zA-Z0-9._-]+', repo):
        raise e.Invalid('--push 需要指定 GitHub 用户名/仓库名。')
    remote = git(path, 'remote', 'get-url', '--push', '--all', 'origin')
    if remote not in {prefix + repo + ext for prefix in ('https://github.com/', 'git@github.com:')
                      for ext in ('', '.git')}:
        raise e.Invalid('origin 推送地址与指定的 GitHub 仓库不符。')
    ref = git(path, 'ls-remote', '--heads', remote, BRANCH)
    parent = git(path, 'for-each-ref', '--format=%(objectname)', BRANCH)
    if ((ref.split()[0] if ref else '') != parent or git(path, 'status', '--porcelain')
            or (parent and git(path, 'ls-tree', '--name-only', parent) != 'feed.json')):
        raise e.Invalid('请先同步独立 catalog 分支并确保工作区干净。')
    if not parent and (path / 'feed.json').exists():
        raise e.Invalid('首次推送须从空白 catalog 分支开始。')
    # Build a one-file commit off-branch. A rejected push leaves the old checkout intact.
    blob = git(path, 'hash-object', '-w', '--stdin', data=raw)
    tree = git(path, 'mktree', data=f'100644 blob {blob}\tfeed.json\n'.encode())
    identity = dict(os.environ)
    for role in ('AUTHOR', 'COMMITTER'):
        identity[f'GIT_{role}_NAME'] = 'AI Archive Catalog'
        identity[f'GIT_{role}_EMAIL'] = 'catalog@users.noreply.github.com'
    rev = catalog.parse(raw)['revision']
    args = ['-p', parent] if parent else []
    commit = git(path, 'commit-tree', tree, *args, '-m', f'Catalog r{rev}', env=identity)
    git(path, 'push', '--no-follow-tags', remote, commit + ':' + BRANCH)
    print('远端已接收清单，请在本地同步失败时核查远端。')
    git(path, 'merge', '--ff-only', commit)


def run(path, changes, approved=False, target=None, check=False):
    path = Path(path).resolve()
    if git(path, 'rev-parse', '--show-prefix') or git(path, 'symbolic-ref', 'HEAD') != BRANCH:
        raise e.Invalid('请指定独立 catalog 分支的工作树根目录。')
    feed = path / 'feed.json'
    if feed.is_symlink():
        raise e.Invalid('拒绝写入符号链接。')
    previous = feed.read_bytes() if feed.exists() else None
    raw = build(previous, changes, approved)
    if raw is None:
        return '无变化。'
    if previous != (feed.read_bytes() if feed.exists() else None):
        raise e.Invalid('清单已被其他进程修改，请刷新后重试。')
    if check:
        return raw.decode()
    if target is not None:
        push(path, raw, target)
    else:
        with tempfile.NamedTemporaryFile(dir=path, delete=False) as tmp:
            name = Path(tmp.name)
        try:
            name.write_bytes(raw)
            os.replace(name, feed)
        finally:
            name.unlink(missing_ok=True)
    return '已更新清单 r' + str(catalog.parse(raw)['revision'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('worktree', type=Path)
    parser.add_argument('changes', type=Path)
    parser.add_argument('--approve-downloads', action='store_true')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--check', action='store_true', help='仅预览完整清单')
    mode.add_argument('--push', metavar='OWNER/REPO', help='直接发布至指定 GitHub 仓库')
    args = parser.parse_args()
    try:
        rows = json.loads(args.changes.read_text('utf-8-sig'), object_pairs_hook=unique)
        print(run(args.worktree, rows, args.approve_downloads, args.push, args.check))
    except (e.Invalid, OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, (str(exc) if isinstance(exc, e.Invalid) else
                        '执行失败，请核查输入文件、网络、Git 权限及分支状态。') + '\n')


if __name__ == '__main__':
    main()
