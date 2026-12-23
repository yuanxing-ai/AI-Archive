"""Offline public catalog fixtures. Neither downloads weights nor reads a cache."""
from copy import deepcopy
import json
import unittest

import community
import engine as e
import inventory
import public_catalog as pc


def file(name='demo.Q4_K_M.gguf', n=2_000_000_000, digest='c' * 64):
    return [name, n, digest]


def item(base=0):
    repo = community.tracked(e.CAT[base-1])['repos'][0][0] if base else 'demo/Model'
    return dict(base=base, priority='P1', advice='按需收藏。', repo=repo,
                commit='a' * 40, files=[file()])


def payload(*entries):
    return dict(schema=1, revision=11, updated='2026-12-19', entries=list(entries))


def load(obj):
    return pc.parse(json.dumps(obj, ensure_ascii=False).encode())


class PublicCatalog(unittest.TestCase):
    def test_identity(self):
        original = deepcopy(e.CAT)
        advice = dict(base=20, priority='P3', advice='暂缓。')
        data = payload(advice, item())
        self.assertEqual(load(data), data)
        with self.assertRaises(e.Invalid):
            pc.plan(advice)
        d = pc.plan(item())
        pinned = inventory.edition(inventory.extra('demo/Model'), ['a' * 40])
        for field in ('repos', 'edition', 'name'):
            self.assertEqual(d[field], pinned[field])
        self.assertEqual(d['size'], '2')
        self.assertEqual(d['source'], 'https://huggingface.co/demo/Model/tree/' + 'a'*40)
        self.assertNotIn('files', d)
        self.assertEqual(e.CAT, original)

    def test_shape(self):
        for raw in (b'', b'\xff', b'{}' * (pc.MAX_BYTES//2+1), b'[' * 2000,
                    b'{"schema":1,"schema":1,"revision":1,"updated":"2026-02-01","entries":[]}'):
            with self.assertRaises(e.Invalid):
                pc.parse(raw)
        for values in [dict(revision=True), dict(schema=True), dict(revision=0),
                       dict(updated='2026-02-29'), dict(entries={}), dict(url='x')]:
            with self.assertRaises(e.Invalid):
                load(dict(payload(), **values))
        for values in [dict(base=False), dict(base=40), dict(priority='P4'), dict(advice='空\n行'),
                       dict(repo='a/NUL'), dict(repo='abc/../other'), dict(commit='main'),
                       dict(files=[]), dict(extra='bad'), dict(files=[file()]*2049)]:
            with self.assertRaises(e.Invalid):
                pc.validate_entry(dict(item(), **values))

    def test_conflicts(self):
        for x in [item(18), item(20), dict(item(5), repo='other/repo'),
                  dict(item(39), base=0), dict(item(), repo='qwen/qwen3-4b-GGUF'),
                  dict(item(), repo='Comfy-Org/Wan-2.1')]:
            with self.assertRaises(e.Invalid):
                pc.validate_entry(x)
        for pair in [(item(), dict(item(), repo='DEMO/MODEL')),
                     (item(4), dict(base=4, priority='P2', advice='测试'))]:
            with self.assertRaises(e.Invalid):
                load(payload(*pair))

    def test_paths_hashes(self):
        bad = ['../x.gguf', 'AUX.json', 'con./x.gguf', '/x.gguf', 'z:\\x.gguf', 'x:stream.gguf',
               'x .gguf', '.git/x.gguf', 'unsafe.py', 'bad.pkl', 'bad.exe', 'LPT1.txt', 'x\u202egguf']
        for row in [file(name) for name in bad] + [file(n=True), file(n=0), file(digest='a'*40),
                  file('README.md', 100_000_000, 'a'*40), file('demo.Q4_K_M.GGUF'),
                  file('demo.Q4_K_M.gguf/a.json')]:
            with self.subTest(row=row), self.assertRaises(e.Invalid):
                pc.validate_entry(dict(item(), files=[file(), row]))

    def test_new_model(self):
        shards = [file('x-%05d-of-00002.gguf' % n) for n in (1, 2)]
        self.assertEqual(pc.plan(dict(item(), files=shards))['size'], '4')
        config = [file(x, 12, 'e'*40) for x in ('config.json','tokenizer.json','model.safetensors.index.json')]
        weights = [file('model-%05d-of-00002.safetensors' % n) for n in (1, 2)]
        pc.validate_entry(dict(item(), files=config+weights))
        for rows in [shards[:1], config, weights, config+weights[:1], config[:-1]+weights,
                     [file(), file('q8.gguf')], [file('mmproj.gguf')], [file(), *weights]]:
            with self.assertRaises(e.Invalid):
                pc.validate_entry(dict(item(), files=rows))

    def test_curated(self):
        for i in (5, 35, 36, 37, 38, 39):
            x = item(i)
            names = community.tracked(e.CAT[i-1])['keep_names']
            x['files'] = [file(n) for n in names] + [file('other.gguf')]
            self.assertEqual(pc.plan(x)['size'], str(2 * len(names)))
            x['files'].pop(0)
            with self.assertRaises(e.Invalid):
                pc.validate_entry(x)
        x = item(39)
        with self.assertRaises(e.Invalid):
            pc.plan(x)
        x['files'].append(file('Huihui-Qwen4-35B-A3B-ZhStyle-MLFix-Merged-abliterated-Q4_K_M.gguf'))
        with self.assertRaises(e.Invalid):pc.plan(x)


if __name__ == '__main__':
    unittest.main()
