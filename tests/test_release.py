"""Exercise the release contract with synthetic artifacts only."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

from tools import build_windows, release as r


class PackageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = 'demo-owner/AI-Archive'
        self.version = self.root / 'version.py'
        self.version.write_text("VERSION = '1.0.0'\nREPOSITORY = ''\n")

    def build(self):
        r.bind(self.root, self.repo, 'v1.0.0')
        win = self.root / 'dist' / 'AI-Archive'
        inner = win / '_internal'
        inner.mkdir(parents=True)
        for fname in r.APP + r.DOCS:
            original = self.root / fname
            if not original.exists():
                original.write_text('fixture', encoding='utf-8')
            (inner / fname).write_bytes(original.read_bytes())
        for fname in ('AI-Archive.exe', 'Start.cmd', 'SHA256SUMS.txt', *r.DOCS):
            (win / fname).write_bytes(b'fixture')
        (self.root / 'LICENSE.txt').write_bytes(b'PYTHON SOFTWARE FOUNDATION LICENSE VERSION 2')
        build_windows.append_runtime_license(win, self.root)
        return win

    def test_reject_damaged_notices(self):
        win = self.build()
        for name in ('LICENSE', 'THIRD_PARTY_NOTICES.md'):
            with self.subTest(name=name):
                original = (win / name).read_bytes()
                (win / name).write_bytes(b'')
                with self.assertRaises(ValueError):
                    r.package(self.root, self.repo)
                (win / name).write_bytes(original)

    def test_tag(self):
        for tag in ('1.0.0', 'v1.0.1', 'v1.00.0', 'v1.0', 'v1.0.0-rc1',
                    'v1.0.0\n', 'v1.0.0;echo', 'V1.0.0'):
            with self.assertRaises(ValueError):
                r.bind(self.root, self.repo, tag)
        self.assertEqual(r.identity(self.root), ('1.0.0', ''))

    def test_invalid_repository(self):
        for name in ('', '../name', 'one/two/three', 'a/..', 'a/b?x', 'a/b\n', 'a/abc"'):
            with self.assertRaises(ValueError):
                r.bind(self.root, name)
        r.bind(self.root, self.repo)
        with self.assertRaises(ValueError):
            r.bind(self.root, 'fork/archive')

    def test_prepare(self):
        out = self.root / 'output.txt'
        tools = self.root / 'tools'
        tools.mkdir()
        entry = tools / 'release.py'
        entry.write_bytes(Path(r.__file__).read_bytes())
        env = dict(os.environ, GITHUB_REPOSITORY=self.repo, GITHUB_EVENT_NAME='push',
                   GITHUB_REF_TYPE='tag', GITHUB_REF_NAME='v1.0.0', GITHUB_OUTPUT=str(out))
        subprocess.run([sys.executable, '-B', str(entry), 'prepare'], check=True,
                       env=env, capture_output=True)
        self.assertEqual(out.read_text(), 'version=1.0.0\n')
        self.assertEqual(r.identity(self.root), ('1.0.0', self.repo))

    def test_packages_and_digests(self):
        self.build()
        (self.root / 'secret.token').write_text('private')
        (self.root / '_archive_records').mkdir()
        (self.root / '_archive_records' / 'private.json').write_text('{}')
        sums = r.package(self.root, self.repo)
        self.assertEqual(sums.name, 'SHA256SUMS.txt')
        rows = sums.read_text().splitlines()
        self.assertEqual(len(rows), 2)
        for kind, row in zip(('All', 'Domestic'), rows):
            name = f'AI-Archive-1.0.0-{kind}.zip'
            p = sums.parent / name
            self.assertEqual(row, hashlib.sha256(p.read_bytes()).hexdigest() + '  ' + name)
            with ZipFile(p) as z:
                self.assertIsNone(z.testzip())
                self.assertTrue(all(n.startswith(p.stem + '/') for n in z.namelist()))
                self.assertNotIn('secret.token', ''.join(z.namelist()))
                self.assertNotIn('private.json', ''.join(z.namelist()))
                for f in ('update_ui.py', 'software_update.py', 'queue_store.py', 'version.py'):
                    prefix = '_internal/'
                    self.assertIn(p.stem + '/' + prefix + f, z.namelist())
                for doc in r.DOCS:
                    self.assertIn(p.stem + '/' + doc, z.namelist())
                self.assertEqual(z.read(p.stem+'/_internal/edition.txt').strip(),kind.encode())
                checks=z.read(p.stem+'/SHA256SUMS.txt').decode().splitlines()
                for line in checks:
                    sha, rel=line.split('  ',1)
                    self.assertEqual(hashlib.sha256(z.read(p.stem+'/'+rel)).hexdigest(),sha)
        with self.assertRaises(FileExistsError):
            r.package(self.root, self.repo)

    def test_extra_windows_data(self):
        win = self.build()
        (win / 'private.json').write_bytes(b'{}')
        with self.assertRaises(ValueError):
            r.package(self.root, self.repo)

    def test_different_build(self):
        win = self.build()
        (win / '_internal' / 'version.py').write_text("VERSION='1.0.0'\nREPOSITORY='elsewhere/archive'")
        with self.assertRaises(ValueError):
            r.package(self.root, self.repo)

    def test_index(self):
        win = self.build()
        index = self.root / r.INDEX
        index.write_text(json.dumps(dict(schema=1, repos={'repo': {}}, missing=[])))
        (win / '_internal' / r.INDEX).write_bytes(index.read_bytes())
        sums = r.package(self.root, self.repo)
        for path in sums.parent.glob('*.zip'):
            with ZipFile(path) as z:
                self.assertTrue(any(n.endswith('/release-index.json') for n in z.namelist()))

    def test_role_separation(self):
        workflow = (r.ROOT / '.github/workflows/windows.yml').read_text('utf-8')
        draft = workflow.split('  draft:\n')[1]
        self.assertEqual(workflow.count('contents: write'), 1)
        self.assertIn('contents: write', draft)
        self.assertIn('--verify-tag --draft', draft)
        self.assertIn("github.event_name == 'push'", draft)
        self.assertNotIn('actions/checkout', draft)
        self.assertNotIn('--clobber', draft)
        self.assertIn('.digest == $h', draft)
        for action in re.findall(r'uses:\s+(\S+)', workflow):
            self.assertRegex(action, r'^actions/[\w-]+@[0-9a-f]{40}$')

    def test_release_documents_match_build(self):
        current, _ = r.identity(r.ROOT)
        notes = (r.ROOT / 'CHANGELOG.md').read_text('utf-8')
        self.assertEqual(re.search(r'^## v(\d+\.\d+\.\d+)\b', notes, re.M)[1], current)
        for name in ('使用说明.txt', '39项来源核对表.txt'):
            heading = (r.ROOT / name).read_text('utf-8-sig').splitlines()[0]
            self.assertEqual(heading.split()[2], current)
