"""Offline checks for contribution entry points and distributed notices."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from zipfile import ZipFile

import restore9
from tools import build_windows, release

ROOT = release.ROOT


class CommunityTests(unittest.TestCase):
    def test_license_and_guides(self):
        docs = {'LICENSE', 'NOTICE', 'THIRD_PARTY_NOTICES.md', 'DISCLAIMER.md',
                'CONTRIBUTING.md', 'CODE_OF_CONDUCT.md', 'SECURITY.md'}
        self.assertTrue(docs.issubset(release.DOCS))
        license_text = (ROOT / 'LICENSE').read_text('utf-8')
        self.assertIn('Version 3, 29 June 2007', license_text)
        self.assertIn('END OF TERMS AND CONDITIONS', license_text)
        for name in ('NOTICE', 'README.md', 'CONTRIBUTING.md'):
            self.assertIn('GPL-3.0-only', (ROOT / name).read_text('utf-8'))
        for name in ('README.md', 'CONTRIBUTING.md'):
            text = (ROOT / name).read_text('utf-8')
            for form in ('model.yml', 'source.yml', 'bug.yml'):
                self.assertIn('?template=' + form, text)
                self.assertTrue((ROOT / '.github/ISSUE_TEMPLATE' / form).is_file())

    def test_pr_workflow_independent(self):
        workflow = (ROOT / '.github/workflows/pr-checks.yml').read_text('utf-8')
        for expected in ('pull_request:', 'contents: read', 'persist-credentials: false',
                         'unittest discover'):
            self.assertIn(expected, workflow)
        for forbidden in ('pull_request_target', ': write', 'secrets.', 'gh release', 'release.py'):
            self.assertNotIn(forbidden, workflow)
        self.assertNotIn('pull_request', (ROOT / '.github/workflows/windows.yml').read_text('utf-8'))

    def test_runtime_license(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            notice = folder / 'THIRD_PARTY_NOTICES.md'
            notice.write_bytes(b'Existing notices\n')
            with self.assertRaises(FileNotFoundError):
                build_windows.append_runtime_license(folder, folder)
            source = folder / 'LICENSE.txt'
            source.write_bytes(b'not a valid runtime notice')
            with self.assertRaises(ValueError):
                build_windows.append_runtime_license(folder, folder)
            self.assertEqual(notice.read_bytes(), b'Existing notices\n')
            source.write_bytes(b'PYTHON SOFTWARE FOUNDATION LICENSE VERSION 2\r\nOther terms')
            build_windows.append_runtime_license(folder, folder)
            self.assertIn(source.read_bytes(), notice.read_bytes())

    def test_offline_manager_includes_all_docs(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            restore9.write(root, 'shared', {}, 'test', 0, Event())
            backup, = (root / 'Offline/Tools').glob('*.zip')
            with ZipFile(backup) as z:
                self.assertIsNone(z.testzip())
                for name in release.runtime_files(ROOT):
                    path = 'AI-Archive-v' + restore9.VERSION + '/' + name
                    self.assertEqual(z.read(path), (ROOT / name).read_bytes())
