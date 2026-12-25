"""Prepare an isolated CI checkout and assemble the two public release assets."""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
SEMVER = r'(?:0|[1-9][0-9]{0,7})'
TAG = re.compile('v' + r'\.'.join([SEMVER] * 3))
SLUG = re.compile(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?/[A-Za-z0-9_.-]{1,100}')
# Keep an explicit allow-list. Never glob a developer's project for files to publish.
APP = tuple('''
    Start.cmd edition.txt model_updates.py comfy.py direct101.py start.py tips100.py views96.py
    offline_ui.py vault9.py rescue9.py demo9.py restore9.py providers9.py
    assistant_ui.py dashboard.py engine.py sources91.py tasks91.py cleanup92.py
    community.py inventory.py layout.py local_schedule.py maintenance.py monitor.py
    watch.py watch_ui.py shelf.py retention.py codex_bridge.py catalog.json
    track93.py talk94.py queue95.py version.py software_update.py update_ui.py catalog_ui.py catalog_store.py public_catalog.py queue_store.py
'''.split())
DOCS = ('LICENSE', 'NOTICE', 'THIRD_PARTY_NOTICES.md', 'DISCLAIMER.md',
        'CONTRIBUTING.md', 'CODE_OF_CONDUCT.md', 'SECURITY.md',
        'README.md', 'CHANGELOG.md', '使用说明.txt', '39项来源核对表.txt',
        '社区模型来源与取舍.txt', '05-收藏凭据.txt')
INDEX = 'release-index.json'
EDITIONS = ('All','Domestic')


def validate_repository(repo):
    if not SLUG.fullmatch(repo) or repo.split('/')[-1] in ('.', '..'):
        raise ValueError('Expected a GitHub owner/repository name')
    return repo


def identity(root):
    # Read the two constants without executing application code or using a stale .pyc.
    source = root / 'version.py'
    if source.is_symlink():
        raise ValueError('Unexpected version.py link')
    values = {}
    for node in ast.parse(source.read_text('utf-8')).body:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            continue
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1 and
                isinstance(node.targets[0], ast.Name)):
            raise ValueError('version.py must contain literal constants only')
        name = node.targets[0].id
        if name not in ('VERSION', 'REPOSITORY') or name in values:
            raise ValueError('Unexpected or duplicate version constant')
        values[name] = ast.literal_eval(node.value)
    version, repo = values['VERSION'], values['REPOSITORY']
    if not isinstance(version, str) or not TAG.fullmatch('v' + version):
        raise ValueError('VERSION must be a stable major.minor.patch')
    if repo != '':
        validate_repository(repo)
    return version, repo


def validate_tag(version, tag):
    if not TAG.fullmatch(tag) or tag != 'v' + version:
        raise ValueError('Tag must match VERSION exactly, expected v' + version)


def bind(root, repository, tag=None):
    """Stamp only the ephemeral CI checkout, never push code back to the repository."""
    repo = validate_repository(repository)
    version, previous = identity(root)
    if tag is not None:
        validate_tag(version, tag)
    if previous and previous.lower() != repo.lower():
        raise ValueError('Clear the old repository binding before building a fork')
    text = f'"""Release identity stamped during packaging."""\nVERSION = {version!r}\nREPOSITORY = {repo!r}\n'
    (root / 'version.py').write_text(text, encoding='utf-8')
    return version


def digest(path):
    result = hashlib.sha256()
    with path.open('rb') as source:
        for block in iter(lambda: source.read(1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def regular(path):
    if path.is_symlink() or getattr(path.lstat(), 'st_file_attributes', 0) & 0x400:
        raise ValueError(f'Unexpected linked file: {path.name}')
    if not path.is_file():
        raise ValueError(f'Expected regular file: {path.name}')


def runtime_files(root):
    names = list(APP + DOCS)
    if (root / INDEX).exists():
        regular(root / INDEX)
        raw = (root / INDEX).read_bytes()
        data = json.loads(raw)
        if (len(raw) > 32 * 1024 * 1024 or data.get('schema') != 1 or
                not isinstance(data.get('repos'), dict) or not data['repos'] or
                set(data) != {'schema', 'repos', 'missing'} or
                any(type(item) is not int for item in data['missing'])):
            raise ValueError('Invalid generated release index')
        names.append(INDEX)
    for name in names:
        regular(root / name)
    return names


def windows_files(path, expected_version):
    if path.is_symlink() or not path.is_dir():
        raise ValueError('Expected fresh Windows build output')
    permitted = {'AI-Archive.exe', 'Start.cmd', 'SHA256SUMS.txt', *DOCS}
    names = []
    for base, folders, files in os.walk(path, followlinks=False):
        parent = Path(base)
        if parent == path and set(folders) != {'_internal'}:
            raise ValueError('Unexpected Windows output directory')
        for folder in folders:
            child = parent / folder
            if (child.is_symlink() or getattr(child.lstat(), 'st_file_attributes', 0) & 0x400
                    or folder.lower().startswith(('_archive', '.git', '.env'))):
                raise ValueError('Unexpected Windows directory')
        for name in files:
            current = parent / name
            regular(current)
            if parent == path and name not in permitted:
                raise ValueError('Unexpected Windows top-level file')
            if (current.suffix.lower() in {'.gguf', '.safetensors', '.part', '.pt', '.ckpt', '.onnx', '.log'}
                    or name.lower().startswith(('.env', 'credentials.'))):
                raise ValueError('Unexpected data in Windows build')
            names.append(current.relative_to(path).as_posix())
    if not permitted.issubset(names) or identity(path / '_internal') != expected_version:
        raise ValueError('Incomplete build or Windows version differs from source')
    return sorted(names)


def archive(path, base, names, edition=None):
    if edition is not None and edition not in EDITIONS: raise ValueError("Unexpected edition")
    with ZipFile(path, 'x', compression=ZIP_DEFLATED, compresslevel=9) as out:
        for name in names:
            regular(base / name)
            dest = path.stem + '/' + name
            if edition and name == 'edition.txt':
                out.writestr(dest, (edition+'\n').encode('ascii'))
            else:
                out.write(base / name, dest)
    with ZipFile(path) as check:
        if check.testzip() is not None:
            raise ValueError('ZIP verification failed')


def package(root, repository):
    version, owner = identity(root)
    if owner != validate_repository(repository):
        raise ValueError('Build repository mismatch')
    release = root / 'dist' / 'release'
    win = root / 'dist' / 'AI-Archive'
    source_names = runtime_files(root)
    win_names = windows_files(win, (version, owner))
    for name in source_names:
        if name in DOCS:
            expected, actual = (root / name).read_bytes(), (win / name).read_bytes()
            if name == 'THIRD_PARTY_NOTICES.md':
                matches = (actual.startswith(expected)
                           and b'PYTHON SOFTWARE FOUNDATION LICENSE' in actual[len(expected):].upper())
            else:
                matches = actual == expected
            if not expected or not matches:
                raise ValueError('Bundled document differs from source: ' + name)
            continue
        bundled = win / '_internal' / name
        if digest(root / name) != digest(bundled):
            raise ValueError('Bundled file differs from source: ' + name)
    release.mkdir(exist_ok=False)
    outputs = []
    marker = win / '_internal' / 'edition.txt'
    original = marker.read_bytes()
    manifest = win / 'SHA256SUMS.txt'
    before = manifest.read_bytes()
    try:
        for edition in EDITIONS:
            marker.write_bytes((edition+'\n').encode('ascii'))
            hashes = ''.join(digest(win / n) + '  ' + n + '\n' for n in win_names if n!='SHA256SUMS.txt')
            manifest.write_bytes(hashes.encode('utf-8'))
            out = release / f'AI-Archive-{version}-{edition}.zip'
            archive(out, win, win_names)
            outputs.append(out)
    finally:
        marker.write_bytes(original)
        manifest.write_bytes(before)
    sums = release / 'SHA256SUMS.txt'
    sums.write_bytes(''.join(f'{digest(p)}  {p.name}\n' for p in outputs).encode('ascii'))
    return sums


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=['prepare', 'package'])
    args = parser.parse_args()
    repository = os.environ['GITHUB_REPOSITORY']
    event = os.environ['GITHUB_EVENT_NAME']
    if event not in ('push', 'workflow_dispatch'):
        raise SystemExit('Unexpected workflow event')
    tag = None
    if event == 'push' or os.environ.get('GITHUB_REF_TYPE') == 'tag':
        if os.environ.get('GITHUB_REF_TYPE') != 'tag':
            raise SystemExit('Expected a version tag')
        tag = os.environ['GITHUB_REF_NAME']
    if args.command == 'prepare':
        version = bind(ROOT, repository, tag)
        print(f'Building v{version} for {repository}')
        key, value = 'version', version
    else:
        version, _ = identity(ROOT)
        if tag is not None:
            validate_tag(version, tag)
        sums = package(ROOT, repository)
        key, value = 'checksums', digest(sums)
        print(sums.read_text('ascii'))
    with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='ascii') as fp:
        print(f'{key}={value}', file=fp)


if __name__ == '__main__':
    main()
