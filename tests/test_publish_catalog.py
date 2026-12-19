"""Offline publisher tests. Git runs only in temporary repositories."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import publish_catalog as pub

NOTE = dict(base=1, priority='P2', advice='已有版本可继续使用。')
SPEC = dict(NOTE, base=0, repo='example/model', commit='c' * 40)
FILES = [pub.e.File('Models/feed/model.gguf', '', 1000000, 'd' * 64),
         pub.e.File('Models/feed/LICENSE', '', 123, 'e' * 40)]


class CatalogPublisher(unittest.TestCase):
    def test_merge_and_no_change(self):
        with patch.object(pub.e, 'repository', return_value=FILES) as index:
            with self.assertRaises(pub.e.Invalid):
                pub.build(None, [SPEC])
            index.assert_not_called()
            original = pub.build(None, [SPEC, NOTE], True)
            index.assert_called_once_with(SPEC['repo'], SPEC['commit'], 'Models/feed')
        self.assertIsNone(pub.build(original, [NOTE]))
        result = pub.catalog.parse(pub.build(original, [dict(NOTE, priority='P0')]))
        self.assertEqual(result['revision'], 2)
        self.assertEqual(result['entries'][0]['files'][0], ['LICENSE', 123, 'e' * 40])
        self.assertEqual(result['entries'][1]['priority'], 'P0')

    def test_reject(self):
        for rows in ([NOTE, NOTE], [dict(NOTE, path='C:/')], [dict(SPEC, commit='main')],
                     [dict(SPEC, repo='../etc')], [dict(NOTE, base=0)]):
            with self.assertRaises(pub.e.Invalid), patch.object(pub.e, 'repository', side_effect=AssertionError):
                pub.build(None, rows, True)
        with patch.object(pub.e, 'repository', return_value=FILES[1:]), self.assertRaises(pub.e.Invalid):
            pub.build(None, [SPEC], True)


@unittest.skipUnless(shutil.which('git'), 'requires Git')
class PublishWorktree(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.feed = self.root / 'feed.json'
        pub.git(self.root, 'init', '-b', 'catalog')
        self.repo = 'example/demo'
        pub.git(self.root, 'remote', 'add', 'origin', 'https://github.com/' + self.repo)

    def test_atomic(self):
        pub.run(self.root, [NOTE], check=True)
        self.assertFalse(self.feed.exists())
        pub.run(self.root, [NOTE])
        original = self.feed.read_bytes()
        with self.assertRaises(OSError), patch.object(pub.e, 'repository', side_effect=OSError):
            pub.run(self.root, [dict(NOTE, priority='P3'), SPEC], True)
        self.assertEqual(original, self.feed.read_bytes())
        pub.git(self.root, 'symbolic-ref', 'HEAD', 'refs/heads/main')
        with self.assertRaises(pub.e.Invalid):
            pub.run(self.root, [NOTE])

    def test_mock_remote(self):
        local = pub.git
        remote = []
        def offline(path, action, *args, **kwargs):
            if action == 'ls-remote':
                return remote[-1] if remote else ''
            if action == 'push':
                self.assertEqual(args[0], '--no-follow-tags')
                sha, ref = args[-1].split(':')
                self.assertEqual(ref, pub.BRANCH)
                if len(remote) == 2:
                    raise subprocess.CalledProcessError(1, 'rejected')
                remote.append(sha)
                return ''
            return local(path, action, *args, **kwargs)
        with patch.object(pub, 'git', side_effect=offline):
            for i in range(2):
                pub.run(self.root, [dict(NOTE, priority='P'+str(i))], target=self.repo)
                self.assertEqual(pub.git(self.root, 'ls-tree', '--name-only', 'HEAD'), 'feed.json')
                self.assertEqual(pub.catalog.parse(self.feed.read_bytes())['revision'], i+1)
            before = self.feed.read_bytes()
            with self.assertRaises(subprocess.CalledProcessError):
                pub.run(self.root, [NOTE], target=self.repo)
            self.assertEqual(before, self.feed.read_bytes())
            self.assertEqual(pub.git(self.root, 'rev-parse', 'HEAD'), remote[-1])
