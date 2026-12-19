"""Pure validation of the public catalog. No URLs or local destinations from JSON."""
from datetime import date
import json
import re
from urllib.parse import quote

import community
import engine as e
import inventory
import sources91

MAX_BYTES = 8 * 1024 * 1024
_ADVICE = {'base', 'priority', 'advice'}
_DOWNLOAD = _ADVICE | {'repo', 'commit', 'files'}
_DEVICE = re.compile(r'(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?', re.I)
_SHARD = re.compile(r'(.+)-(\d{5})-of-(\d{5})(\.(?:gguf|safetensors))', re.I)
_WEIGHTS = ('.gguf', '.safetensors')
_DOCS = ('.json', '.txt', '.md', '.model', '.tiktoken', '.jinja', '.yaml', '.yml')
_BASES = {d['id']: community.tracked(d) for d in e.CAT if 1 <= d['id'] <= 39}
_RESERVED = {r[0].lower() for d in _BASES.values() for r in d.get('repos', [])}
_RESERVED.update(r.lower() for d in _BASES.values() for r in sources91.candidates(d))
_RESERVED.update(url.split('/resolve/')[0][len('https://huggingface.co/'):].lower()
                 for d in _BASES.values() for _, url, _ in d.get('files', [])
                 if url.startswith('https://huggingface.co/'))


def _require(ok, detail):
    if not ok:
        raise e.Invalid('公共清单异常，' + detail)


def _unique(pairs):
    obj = {}
    for key, value in pairs:
        _require(key not in obj, '存在重复字段。')
        obj[key] = value
    return obj


def _part(value):
    # Restrict to a portable alphabet. This also excludes ADS, 8.3 aliases,
    # control characters, invisible direction marks and superscript devices.
    return (re.fullmatch(r'[A-Za-z0-9_+\-\u4e00-\u9fff][A-Za-z0-9_+.\-\u4e00-\u9fff]{0,159}', value)
            and not value.endswith('.') and not _DEVICE.fullmatch(value))


def _snapshot(d, rows):
    _require(type(rows) is list and 1 <= len(rows) <= 2048, '文件数超出范围。')
    repo, rev, folder = d['repos'][0]
    files, paths, dirs = [], set(), set()
    for row in rows:
        _require(type(row) is list and len(row) == 3, '文件行应包含名称、字节数、哈希。')
        name, size, digest = row
        _require(type(name) is str and 0 < len(name) <= 180 and len(folder) + len(name) <= 220,
                 '文件路径过长或为空。')
        parts = name.split('/')
        _require(len(parts) <= 8 and (name == '.gitattributes' or all(map(_part, parts))),
                 '文件路径不适合在 Windows 保存。')
        leaf = parts[-1].lower()
        _require(leaf in ('license', 'notice', '.gitattributes') or leaf.endswith(_DOCS + _WEIGHTS),
                 '含不支持的文件类型。')
        key = name.casefold()
        parents = {'/'.join(parts[:i]).casefold() for i in range(1, len(parts))}
        _require(key not in paths and key not in dirs and not paths.intersection(parents),
                 '存在重复路径或文件与目录冲突。')
        paths.add(key)
        dirs.update(parents)
        _require(type(size) is int and 0 <= size <= 10**13, '文件大小无效。')
        heavy = sources91.weight(name, size)
        _require(not heavy or size > 0, '权重为空。')
        _require(type(digest) is str and re.fullmatch('[a-f0-9]{64}' if heavy else
                 '[a-f0-9]{40}(?:[a-f0-9]{24})?', digest), '权重须有 SHA-256，小文件须有 Git 或 SHA-256 校验值。')
        url = 'https://huggingface.co/' + repo + '/resolve/' + rev + '/' + quote(name, safe='/')
        files.append(e.File(folder + '/' + name, url, size, digest))
    return files


def _weights(d, selected):
    prefix = d['repos'][0][2] + '/'
    names = [f.rel[len(prefix):] for f in selected if f.rel.lower().endswith(_WEIGHTS)]
    _require(names and not community.mixed(selected), '缺少主权重或混有多个规格。')
    if d.get('focus93') or d.get('keep_names') or community.scoped(d):
        return  # community.select has already enforced this model's exact scope.
    if not d['id'] and not any(n.lower().endswith('.gguf') for n in names):
        kept = community.root_model(d, selected)
        _require(len(kept) == len(selected), '新仓仅支持标准根目录模型。')
        return
    groups = {}
    for name in names:
        match = _SHARD.fullmatch(name)
        if match:
            stem, part, count, ext = match.groups()
            _require(1 <= int(part) <= int(count) <= len(names), '分片编号异常。')
            groups.setdefault((stem, count, ext), set()).add(int(part))
        else:
            _require('-of-' not in name.rsplit('/', 1)[-1].lower(), '分片命名异常。')
    _require(all(len(parts) == int(k[1]) for k, parts in groups.items()), '分片不齐。')
    if not d['id']:
        _require(all(n.lower().endswith('.gguf') and not re.search(
            r'mmproj|projector|lora|adapter|patch|repair', n.rsplit('/', 1)[-1], re.I) for n in names)
            and (len(names) == 1 or any(len(parts) == len(names) for parts in groups.values())),
            '新仓仅支持一套完整 GGUF 主权重。')


def _validate(entry):
    _require(type(entry) is dict and set(entry) in (_ADVICE, _DOWNLOAD), '条目字段不符合约定。')
    base, priority, advice = entry['base'], entry['priority'], entry['advice']
    _require(type(base) is int and (base in _BASES or base == 0 and 'repo' in entry), '模型编号无效。')
    _require(priority in ('P0', 'P1', 'P2', 'P3'), '优先级无效。')
    _require(type(advice) is str and 1 <= len(advice) <= 240 and advice.isprintable()
             and re.search(r'[\u4e00-\u9fff]', advice), '建议应为简短的单行中文。')
    if 'repo' not in entry:
        return None
    repo, commit = entry['repo'], entry['commit']
    _require(type(repo) is str and len(repo) <= 193 and all(_part(x) for x in repo.split('/'))
             and '..' not in repo and '--' not in repo and not repo.lower().endswith('.git'), '仓库名无效。')
    _require(type(commit) is str and re.fullmatch('[0-9a-f]{40}', commit), '缺少固定提交号。')
    if base:
        model = _BASES[base]
        specs = model.get('repos', [])
        _require(base != 20 and len(specs) == 1 and specs[0][0] == repo, '该项不能改仓或使用自定义方案。')
        _require(specs[0][1] != commit, '提交号与内置版本相同。')
    else:
        _require(repo.lower() not in _RESERVED, '内置仓库须沿用原编号。')
        model = inventory.extra(repo)
    d = inventory.edition(model, [commit])
    selected = community.select(d, _snapshot(d, entry['files']))
    _weights(d, selected)
    total = sum(f.size for f in selected)
    d.update(p=priority, size=('{:.9f}'.format(total / 10**9)).rstrip('0').rstrip('.'),
             note=advice, reason=advice, category=d.get('category', '新增模型'),
             source='https://huggingface.co/' + repo + '/tree/' + commit)
    return d


def validate_entry(entry):
    """Validate one draft using the same checks as the reader."""
    _validate(entry)


def plan(entry):
    """Return a separate pinned edition. Never modify the built-in catalog."""
    d = _validate(entry)
    _require(d is not None, '建议条目没有下载文件。')
    return d


def parse(raw):
    """Return the original, validated JSON. The cache enforces revision ordering."""
    _require(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES, '内容为空或过大。')
    try:
        obj = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique)
        _require(type(obj) is dict and set(obj) == {'schema', 'revision', 'updated', 'entries'},
                 '顶层字段异常。')
        _require(type(obj['schema']) is int and obj['schema'] == 1, '不支持此格式版本。')
        _require(type(obj['revision']) is int and 0 < obj['revision'] < 2**63, '修订号无效。')
        updated = obj['updated']
        _require(type(updated) is str and len(updated) == 10 and date.fromisoformat(updated).isoformat() == updated,
                 '发布日期无效。')
        _require(type(obj['entries']) is list and len(obj['entries']) <= 256, '条目数量异常。')
        seen = set()
        for entry in obj['entries']:
            validate_entry(entry)
            key = entry['base'] or entry['repo'].lower()
            _require(key not in seen, '同一模型出现多次。')
            seen.add(key)
        return obj
    except (ValueError, RecursionError, OverflowError) as exc:
        raise e.Invalid('公共清单 JSON 或日期无效。') from exc
