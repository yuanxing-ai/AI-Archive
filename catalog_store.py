"""Public catalog cache. Downloaded weights and user inventory are never touched."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

import engine as e
import public_catalog as catalog
import software_update as sw
import tasks91


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # urllib raises HTTPError when this handler declines a redirect.
        return None


def _read(path, limit):
    try:
        with path.open('rb') as fp:
            return fp.read(limit + 1)
    except FileNotFoundError:
        return None


def _write(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with temp:
            temp.write(raw)
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def _key(repo, commit):
    return hashlib.sha256((repo + '\n' + commit).encode()).hexdigest()


class Store:
    def __init__(self, home, repo):
        self.home = Path(home)
        self.repo = sw.trusted(repo)
        self._pins = (None, {})
        self._folder = 'catalog-cache/' + hashlib.sha256(self.repo.lower().encode()).hexdigest()

    def _path(self, name):
        return e.safe(self.home, self._folder + '/' + name)

    def _current(self):
        raw = _read(self._path('feed.json'), catalog.MAX_BYTES)
        return catalog.parse(raw) if raw is not None else None

    def load(self):
        try:
            return self._current()
        except (e.Invalid, OSError):
            return None

    def due(self):
        try:
            stamp = _read(self._path('attempt'), 24)
            if not stamp or len(stamp) > 24 or not stamp.isdigit():
                return True
            return not 0 <= time.time() - int(stamp) < sw.DAY
        except (OSError, e.Invalid):
            return True

    def sync(self, direct: bool):
        """Called by a worker. Count failed attempts too, including timeouts."""
        url = 'https://raw.githubusercontent.com/' + sw.trusted(self.repo) + '/catalog/feed.json'
        req = Request(url, headers={'User-Agent': 'AI-Archive/' + sw.VERSION,
                                   'Accept': 'application/json', 'Accept-Encoding': 'identity'})
        handlers = [_NoRedirect()]
        if direct or sw.CHANNEL == 'Domestic':
            handlers.insert(0, ProxyHandler({}))
        _write(self._path('attempt'), str(int(time.time())).encode('ascii'))
        try:
            with build_opener(*handlers).open(req, timeout=12) as resp:
                if resp.status != 200:
                    raise e.Invalid('公共清单响应不完整。')
                length = resp.headers.get('Content-Length')
                if length is not None and not 0 < int(length) <= catalog.MAX_BYTES:
                    raise e.Invalid('公共清单为空或过大。')
                raw = resp.read(catalog.MAX_BYTES + 1)
                if length is not None and len(raw) != int(length):
                    raise e.Invalid('公共清单长度不一致。')
        except HTTPError as exc:
            exc.close()
            raise e.Invalid('公共清单请求失败，HTTP ' + str(exc.code) + '。') from exc
        except (OSError, URLError, http.client.HTTPException, ValueError) as exc:
            raise e.Invalid('暂时无法获取公共清单，请稍后重试。') from exc
        return self.install(raw)

    def _past(self, repo, commit):
        raw = _read(self._path('history/' + _key(repo, commit) + '.json'), catalog.MAX_BYTES)
        if raw is not None:
            entries = catalog.parse(raw)['entries']
            if len(entries) == 1 and (entries[0].get('repo'), entries[0].get('commit')) == (repo, commit):
                return entries[0]
            raise e.Invalid('历史清单与所选版本不符。')

    def index(self, repo, commit):
        """Get the exact version used by a saved queue item, even after delisting."""
        if not repo or not commit:
            return None
        # A redraw may request a pin for every visible row. Parse each file once.
        try:
            st = self._path('feed.json').stat()
            key = (st.st_ino, st.st_mtime_ns, st.st_size)
            stamp, pins = self._pins
            if stamp != key:
                pins = {(r['repo'], r['commit']): r for r in (self.load() or {}).get('entries', []) if 'repo' in r}
                self._pins = (key, pins)
            if (repo, commit) in pins:
                return pins[repo, commit]
        except (OSError, e.Invalid):
            pass
        try:
            return self._past(repo, commit)
        except (OSError, e.Invalid):
            return None

    def install(self, raw: bytes):
        new = catalog.parse(raw)
        path = self._path('feed.json')
        path.parent.mkdir(parents=True, exist_ok=True)
        # Separate from the archive drive's lock. Never hold this during network I/O.
        with tasks91.exclusive(path.parent):
            old = self._current()
            if old and new['revision'] <= old['revision']:
                if new == old:
                    return old
                raise e.Invalid('公共清单版本倒退或同一修订号内容不同，已保留本地清单。')
            previous = {(r['repo'], r['commit']): r for r in (old or {}).get('entries', []) if 'repo' in r}
            for row in new['entries']:
                if 'repo' in row:
                    key = row['repo'], row['commit']
                    known = previous.pop(key, None) or self._past(*key)
                    if known and (known['base'] != row['base'] or sorted(known['files']) != sorted(row['files'])):
                        raise e.Invalid('同一仓库提交的文件清单不一致，已保留本地清单。')
            # Archive only superseded pins, once per commit, before swapping the current file.
            for key, row in previous.items():
                snapshot = dict(old, entries=[row])
                data = json.dumps(snapshot, ensure_ascii=False, separators=(',', ':')).encode()
                _write(self._path('history/' + _key(*key) + '.json'), data)
            _write(path, raw)
        return new
