"""Public stable GitHub Releases only. No extraction, execution or silent install."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from version import VERSION, REPOSITORY

CHANNEL=Path(__file__).with_name('edition.txt').read_text('ascii').strip()
if CHANNEL not in ('All','Domestic'):raise RuntimeError('版本标识无效，请重新完整解压程序。')
MAX_PACKAGE=512*1024**2
MAX_META=2*1024**2
DAY=86400

class UpdateError(Exception):pass
class Cancelled(UpdateError):pass

def number(v):
    if not isinstance(v,str) or not re.fullmatch(r'(?:0|[1-9][0-9]{0,7})(?:\.(?:0|[1-9][0-9]{0,7})){2}',v):
        raise UpdateError('版本号必须符合 X.Y.Z。')
    return tuple(map(int,v.split('.')))

def repository(value):
    if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?/[a-zA-Z0-9._-]{1,100}',value) or value.split('/')[-1] in ('.','..'):
        raise UpdateError('请填写 GitHub 账号名/仓库名，不含网址、分支或令牌。')
    return value

def trusted(value):
    if REPOSITORY and value!=REPOSITORY:
        raise UpdateError('更新仓库与本次发布绑定的仓库不符。')
    return repository(value)

def homepage(repo):
    return 'https://github.com/'+trusted(repo)+'/releases'

def filename(v,channel):
    number(v)
    if channel not in ('All','Domestic'):raise UpdateError('未知的软件包类型。')
    return 'AI-Archive-'+v+'-'+channel+'.zip'

@dataclass(frozen=True)
class Release:
    repo:str
    version:str
    channel:str
    size:int
    sha256:str
    published:str
    notes:str
    @property
    def name(self):return filename(self.version,self.channel)
    @property
    def url(self):return homepage(self.repo)+'/download/v'+self.version+'/'+self.name

def parse(data,repo,channel=CHANNEL,current=VERSION):
    base=homepage(repo)
    if not isinstance(data,dict) or data.get('draft') is not False or data.get('prerelease') is not False:
        raise UpdateError('未找到可确认的正式版。')
    tag=data.get('tag_name')
    if not isinstance(tag,str) or not tag.startswith('v'):raise UpdateError('发布标签必须使用 vX.Y.Z。')
    v=tag[1:]
    if number(v)<=number(current):return None
    if data.get('html_url')!=base+'/tag/'+tag:
        raise UpdateError('发布页与绑定仓库或标签不符。')
    name=filename(v,channel)
    assets=data.get('assets')
    matches=[a for a in assets if isinstance(a,dict) and a.get('name')==name] if isinstance(assets,list) else []
    if len(matches)!=1 or matches[0].get('state')!='uploaded':
        raise UpdateError('发现 '+tag+'，暂未提供唯一可用的 '+channel+' 正式包。请查看发布页。')
    a=matches[0]
    size=a.get('size')
    digest=a.get('digest')
    if type(size)!=int or not 0<size<=MAX_PACKAGE:
        raise UpdateError('软件包大小无效或超过 512 MiB。')
    if not isinstance(digest,str) or not re.fullmatch(r'sha256:[a-f0-9]{64}',digest):
        raise UpdateError('GitHub 未提供有效 SHA-256，已阻止下载。')
    notes=re.sub(r'[\x00-\x08\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069]','',str(data.get('body') or ''))[:6000]
    release=Release(repo,v,channel,size,digest[7:],str(data.get('published_at') or '')[:10],notes)
    if a.get('browser_download_url')!=release.url:raise UpdateError('资产链接与仓库、版本或渠道不符。')
    return release

class Redirects(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,hdrs,url):
        # Don't silently follow a renamed repository or third-party redirector.
        parsed=urlsplit(url)
        if (urlsplit(req.full_url).hostname=='api.github.com' or parsed.scheme!='https' or
            parsed.netloc not in ('release-assets.githubusercontent.com','objects.githubusercontent.com',
                                  'github-releases.githubusercontent.com')):
            raise UpdateError('更新请求跳转到未批准的地址，请核对发布仓库。')
        return super().redirect_request(req,fp,code,msg,hdrs,url)

def fetch(url,direct,metadata=False):
    headers={'User-Agent':'AI-Archive/'+VERSION,'Accept-Encoding':'identity',
             'Accept':'application/vnd.github+json' if metadata else 'application/octet-stream'}
    handlers=[Redirects()]
    if direct:handlers.insert(0,ProxyHandler({}))
    try:
        return build_opener(*handlers).open(Request(url,headers=headers),timeout=12 if metadata else 25)
    except HTTPError as exc:
        exc.close()
        if exc.code==404:raise UpdateError('未找到公开正式版，请检查仓库和发布状态。') from None
        if exc.code in (403,429):raise UpdateError('GitHub 拒绝请求或访问过于频繁，请稍后重试。') from None
        raise UpdateError('GitHub 请求失败，HTTP '+str(exc.code)) from None
    except (OSError,URLError,http.client.HTTPException):
        raise UpdateError('连接 GitHub 失败，请检查网络后重试。') from None

def check(repo,direct=False):
    api='https://api.github.com/repos/'+trusted(repo)+'/releases/latest'
    with fetch(api,direct,True) as res:
        if res.status!=200:raise UpdateError('GitHub 没有返回正式版信息。')
        raw=res.read(MAX_META+1)
    if len(raw)>MAX_META:raise UpdateError('发布信息过大。')
    try:return parse(json.loads(raw),repo)
    except (ValueError,RecursionError):raise UpdateError('无法解析 GitHub 返回的发布信息。') from None

def stopped(ev):
    if ev.is_set():raise Cancelled('已取消本次更新下载，原程序和收藏未改变。')

def digest_stream(stream,release,ev,progress,out=None):
    size=0
    h=hashlib.sha256()
    while True:
        stopped(ev)
        b=stream.read(min(256*1024,release.size-size+1))
        if not b:break
        size+=len(b)
        if size>release.size:raise UpdateError('文件超过 GitHub 标注的大小，已停止。')
        h.update(b)
        if out is not None:out.write(b)
        progress(size,release.size)
    if size!=release.size or h.hexdigest()!=release.sha256:
        raise UpdateError('更新包长度或 SHA-256 不符，未使用该文件。')

def verify_zip(path,release):
    prefix=release.name[:-4]+'/'
    required={'Start.cmd'}
    seen=set()
    try:
        with zipfile.ZipFile(path) as z:
            if len(z.infolist())>15000 or sum(i.file_size for i in z.infolist())>2*1024**3:
                raise UpdateError('压缩包内容大小异常。')
            for i in z.infolist():
                n=i.filename
                parts=n.rstrip('/').split('/')
                if (not n.startswith(prefix) or i.orig_filename!=n or '\\' in n or ':' in n or
                    any(not part or part.endswith((' ','.')) for part in parts) or
                    stat.S_ISLNK(i.external_attr>>16) or i.flag_bits&1 or n.casefold() in seen):
                    raise UpdateError('压缩包中存在不安全的路径或重复文件。')
                seen.add(n.casefold())
                if not i.is_dir() and i.file_size>0:required.discard(n[len(prefix):])
            portable=prefix+'AI-Archive.exe' in z.namelist()
            base=prefix+('_internal/' if portable else '')
            for name in [base+'start.py',base+'version.py',base+'edition.txt']+([prefix+'AI-Archive.exe'] if portable else []):
                if name not in z.namelist() or z.getinfo(name).file_size<=0:required.add(name)
            if not required:
                marker=z.getinfo(base+'edition.txt')
                if marker.file_size>32 or z.read(marker).strip()!=release.channel.encode('ascii'):
                    raise UpdateError('更新包的下载模式不符，请重新检查版本。')
            if required:raise UpdateError('更新包缺少相应版本的程序入口。')
    except (zipfile.BadZipFile,ValueError,NotImplementedError):
        raise UpdateError('更新包不是有效的 ZIP 文件。') from None

def download(release,directory,ev,progress,direct=False):
    trusted(release.repo)
    if (number(release.version)<=number(VERSION) or release.channel!=CHANNEL or
        type(release.size)!=int or not 0<release.size<=MAX_PACKAGE or not re.fullmatch('[a-f0-9]{64}',release.sha256)):
        raise UpdateError('下载目标与当前渠道或版本不匹配。')
    stopped(ev)
    folder=Path(directory).resolve(strict=True)
    dst=folder/release.name
    if dst.is_symlink():raise UpdateError('同名链接已存在，请选择其他目录。')
    if dst.exists():
        if not dst.is_file() or dst.stat().st_size!=release.size:raise UpdateError('同名文件已存在，未覆盖。请另选目录。')
        with dst.open('rb') as stream:digest_stream(stream,release,ev,progress)
        verify_zip(dst,release)
        return dst
    if shutil.disk_usage(folder).free<release.size+8*1024**2:raise UpdateError('当前目录所在磁盘空间不足。')
    out=tempfile.NamedTemporaryFile(prefix='.ai-update-',suffix='.part',dir=folder,delete=False)
    tmp=Path(out.name)
    try:
        with out, fetch(release.url,direct) as response:
            if response.status!=200 or 'html' in response.headers.get('Content-Type','').lower():
                raise UpdateError('GitHub 未返回完整的软件包。')
            length=response.headers.get('Content-Length')
            if length is not None and length!=str(release.size):raise UpdateError('GitHub 返回的文件长度有变化，请重新检查。')
            digest_stream(response,release,ev,progress,out)
            out.flush();os.fsync(out.fileno())
        with tmp.open('rb') as saved:
            digest_stream(saved,release,ev,lambda *_:None)
        verify_zip(tmp,release)
        stopped(ev)
        if os.name=='nt':tmp.rename(dst)
        else:os.link(tmp,dst)
        return dst
    finally:
        tmp.unlink(missing_ok=True)
