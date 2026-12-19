"""Build a self-contained Windows application in a clean checkout only."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

if __package__:
    from .release import ROOT, DOCS, digest, runtime_files
else:
    from release import ROOT, DOCS, digest, runtime_files


def append_runtime_license(target, prefix):
    """Include the actual Windows Python distribution's bundled notices."""
    raw = (Path(prefix) / 'LICENSE.txt').read_bytes()
    try:
        terms = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        terms = raw.decode('cp1252')
    if 'PYTHON SOFTWARE FOUNDATION LICENSE' not in terms.upper():
        raise ValueError('Unexpected Python runtime license')
    notice = target / 'THIRD_PARTY_NOTICES.md'
    if not notice.is_file():
        raise FileNotFoundError(notice)
    with notice.open('ab') as out:
        out.write(b'\n## Windows Python runtime LICENSE.txt\n\n```text\n')
        out.write(terms.rstrip().encode('utf-8') + b'\n```\n')


def main():
    if sys.platform != 'win32':
        raise SystemExit('Run on Windows')
    os.chdir(ROOT)
    target = ROOT / 'dist' / 'AI-Archive'
    if target.exists():
        raise SystemExit('Use a fresh build directory.')
    args = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--windowed',
            '--onedir', '--name', 'AI-Archive', '--noupx']
    for name in runtime_files(ROOT):
        args += ['--add-data', name + ':.']
    subprocess.run(args + ['start.py'], check=True)
    for name in DOCS:
        shutil.copy2(name, target / name)
    append_runtime_license(target, sys.base_prefix)
    (target / 'Start.cmd').write_bytes(
        b'@echo off\r\nstart "" "%~dp0AI-Archive.exe"\r\n')
    marker=target/'_internal'/'edition.txt'
    original=marker.read_bytes()
    try:
        for edition in ('All','Domestic'):
            marker.write_bytes((edition+'\n').encode('ascii'))
            subprocess.run([str(target / 'AI-Archive.exe'), '--smoke',edition], check=True, timeout=60)
    finally:
        marker.write_bytes(original)
    hashes = ''.join(digest(p) + '  ' + p.relative_to(target).as_posix() + '\n'
                     for p in sorted(target.rglob('*')) if p.is_file())
    (target / 'SHA256SUMS.txt').write_bytes(hashes.encode('utf-8'))


if __name__ == '__main__':
    main()
