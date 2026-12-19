"""Offline tests for every public catalog cache and transport operation."""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import catalog_store as cs
import engine as e

REPO = 'samples/AI-Archive'
MODEL = 'samples/Demo'


def feed(revision=1, pin='a', advice='建议收藏', digest='c'):
    rows = [] if not pin else [
        dict(base=0, priority='P1', advice=advice, repo=MODEL,
             commit=pin * 40, files=[['demo.gguf', 123, digest * 64]])]
    return json.dumps(dict(schema=1, revision=revision, updated='2026-12-18', entries=rows)).encode()


class Reply(io.BytesIO):
    status = 200

    def __init__(self, raw, **headers):
        super().__init__(raw)
        self.headers = headers


class CatalogStore(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        allow = patch.object(cs.sw, 'REPOSITORY', '')
        allow.start()
        self.addCleanup(allow.stop)
        self.store = cs.Store(self.home, REPO)

    def test_offline_history_and_repository_boundary(self):
        self.assertIsNone(self.store.load())
        self.assertTrue(self.store.due())
        initial = self.store.install(feed())
        self.store.install(feed(2, 'b'))
        self.store.install(feed(3, None))
        reopened = cs.Store(self.home, REPO)
        self.assertEqual(reopened.load()['entries'], [])
        self.assertEqual(reopened.index(MODEL, 'a' * 40), initial['entries'][0])
        self.assertEqual(reopened.index(MODEL, 'b' * 40)['commit'], 'b' * 40)
        self.assertIsNone(reopened.index('other/Demo', 'a' * 40))
        other = cs.Store(self.home, 'other/AI-Archive')
        self.assertIsNone(other.load())
        self.assertIsNone(other.index(MODEL, 'a' * 40))
        with patch.object(cs.sw, 'REPOSITORY', REPO), self.assertRaises(cs.sw.UpdateError):
            cs.Store(self.home, 'other/AI-Archive')

    def test_reject_conflicts_and_preserve_previous(self):
        initial = self.store.install(feed(2))
        self.assertEqual(self.store.install(feed(2) + b'\n'), initial)
        for bad in (feed(1), feed(2, 'b'), b'{}', feed(3, digest='d')):
            with self.assertRaises(e.Invalid):
                self.store.install(bad)
            self.assertEqual(self.store.load(), initial)
        self.store.install(feed(3, advice='按需收藏'))
        self.store.install(feed(4, None))
        with self.assertRaises(e.Invalid):
            self.store.install(feed(5, digest='d'))

    def test_atomic_replace_failure(self):
        old = self.store.install(feed())
        with patch.object(cs.os, 'replace', side_effect=OSError), self.assertRaises(OSError):
            self.store.install(feed(2, advice='按需收藏'))
        self.assertEqual(self.store.load(), old)

    @patch('catalog_store.build_opener')
    def test_sync_direct_and_redirect_handler(self, opener):
        for channel, direct in [('Domestic', False), ('All', True), ('All', False)]:
            with patch.object(cs.sw, 'CHANNEL', channel):
                opener.return_value.open.return_value = Reply(feed())
                self.assertEqual(self.store.sync(direct), self.store.load())
                args = opener.call_args.args
                self.assertIsNone(args[-1].redirect_request(None, None, 302, '', {}, 'https://example.org/'))
                if direct or channel == 'Domestic':
                    self.assertEqual(args[0].proxies, {})
                else:
                    self.assertEqual(len(args), 1)
                call = opener.return_value.open.call_args
                self.assertEqual(call.args[0].full_url,
                                 'https://raw.githubusercontent.com/samples/AI-Archive/catalog/feed.json')
                self.assertEqual(call.kwargs['timeout'], 12)

    @patch('catalog_store.build_opener')
    def test_timeouts_and_attempt_interval(self, opener):
        old = self.store.install(feed())
        opener.return_value.open.side_effect = TimeoutError()
        with patch('catalog_store.time.time', return_value=100), self.assertRaises(e.Invalid):
            self.store.sync(True)
        self.assertEqual(self.store.load(), old)
        for now, due in [(99, True), (100, False), (86499, False), (86500, True)]:
            with patch('catalog_store.time.time', return_value=now):
                self.assertEqual(self.store.due(), due)

    @patch('catalog_store.build_opener')
    def test_transport_rejections(self, opener):
        old = self.store.install(feed())
        partial = Reply(feed(2))
        partial.status = 206
        for response in [HTTPError('test', 302, 'redirect', {}, None), partial, Reply(b'not JSON'),
                         Reply(feed(2), **{'Content-Length': '23'}), Reply(feed(2) + b' ' * 1024)]:
            opener.return_value.open.side_effect = [response]
            with patch.object(cs.catalog, 'MAX_BYTES', 1024), self.assertRaises(e.Invalid):
                self.store.sync(True)
            self.assertEqual(self.store.load(), old)
