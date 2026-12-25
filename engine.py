"""AI Archive public model downloader, standard library only. Never loads weights."""
from version import VERSION
import os, re, time, hashlib, json, shutil, threading, http.client
from pathlib import Path
from urllib.parse import quote, urlsplit, unquote
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler
from urllib.error import HTTPError, URLError
from dataclasses import dataclass

CAT=json.loads(Path(__file__).with_name('catalog.json').read_text(encoding='utf-8'))
CHUNK=1024*1024
DEFAULT_RESERVE_GB=10
LOW_SPACE_BYTES=DEFAULT_RESERVE_GB*10**9
class Stopped(Exception): pass
class Invalid(Exception): pass
class SecureRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,hdrs,url):
        host=(urlsplit(url).hostname or '').rstrip('.')
        if urlsplit(req.full_url).hostname!='huggingface.co' and (host=='huggingface.co' or host.endswith('.huggingface.co')):
            raise Invalid('直连请求不能跳转至 HF 官网。')
        if urlsplit(url).scheme!='https': raise Invalid('拒绝非 HTTPS 重定向')
        return super().redirect_request(req,fp,code,msg,hdrs,url)
class DirectRedirect(SecureRedirect):
    def redirect_request(self,req,fp,code,msg,hdrs,url):
        u=urlsplit(url)
        host=u.hostname or ''
        if u.username is not None or u.port not in (None,443) or not any(host==name or host.endswith('.'+name)
                for name in ('github.com','githubusercontent.com','hf-mirror.com')):
            raise SourceError('直连跳转到未确认的站点，已停止。')
        return super().redirect_request(req,fp,code,msg,hdrs,url)

def direct_request(url,start=0,probe=False):
    u=urlsplit(url)
    if u.scheme!='https' or u.netloc not in ('github.com','hf-mirror.com'):
        raise Invalid('仅允许预设直连地址。')
    h={'User-Agent':'AI-Archive/'+VERSION,'Accept-Encoding':'identity'}
    if probe:h['Range']='bytes=0-0'
    elif start:h['Range']='bytes=%d-'%start
    return build_opener(ProxyHandler({}),DirectRedirect()).open(Request(url,headers=h),timeout=15 if probe else 35)

def request(url,start=0,method='GET',probe=False):
    if urlsplit(url).scheme!='https' or urlsplit(url).hostname not in ('huggingface.co','github.com','modelscope.cn','www.modelscope.cn'):
        raise Invalid('非清单来源')
    h={'User-Agent':'AI-Archive/'+VERSION,'Accept-Encoding':'identity'}
    if probe: h['Range']='bytes=0-0'
    elif start: h['Range']='bytes=%d-'%start
    # Keep the proxy policy local to this request, including ModelScope CDN redirects.
    domestic=urlsplit(url).hostname in ('modelscope.cn','www.modelscope.cn')
    opener=build_opener(ProxyHandler({}),SecureRedirect()) if domestic else build_opener(SecureRedirect())
    return opener.open(Request(url,headers=h,method=method),timeout=10 if "/api/models" in url or "/repo/files?" in url else 35)
def safe(root,rel):
    parts=rel.split('/')
    if any(not p or p in ('.','..') or p.endswith((' ','.')) or re.search(r'[<>:"\\|?*\x00-\x1f]',p) or
           re.fullmatch(r'(?i)(con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?',p) for p in parts):
        raise Invalid('目标文件名无法在 Windows 安全保存：'+rel)
    dest=root
    for p in parts:
        dest=dest/p
        # Reject Windows directory junctions even on Python 3.9–3.11.
        reparse=False
        if os.name=='nt':
            try:reparse=bool(getattr(dest.lstat(),'st_file_attributes',0) & 0x400)
            except FileNotFoundError:pass
        if reparse or dest.is_symlink() or (hasattr(dest,'is_junction') and dest.is_junction()):
            raise Invalid('请使用不含链接的独立目录')
    if root.resolve() not in dest.resolve().parents: raise Invalid('路径超出目标目录')
    return dest
@dataclass
class File:
    rel:str
    url:str
    size:int
    digest:str
    domestic:str=''
    verify:str='原仓库'
    used:str=''
    fallback:str=''
    ms_hash:str=''
    legacy_url:str=''
    def key(self):
        return hashlib.sha256((self.url+'|'+self.digest+'|'+str(self.size)).encode()).hexdigest()
def stopcheck(event):
    if event.is_set(): raise Stopped()
def retry(job,event,notice):
    for n in range(5):
        stopcheck(event)
        try: return job()
        except (URLError,TimeoutError,ConnectionError,http.client.HTTPException) as e:
            if isinstance(e,HTTPError):
                msg='HTTP '+str(e.code)
                e.close()
                if e.code not in (408,429,500,502,503,504):
                    raise Invalid(msg+'，请检查网络、仓库版本及公开访问权限') from None
            else: msg='网络中断或超时'
            if n==4: raise Invalid(msg+'，请检查网络后继续') from None
            notice(msg+'，即将重试 '+str(n+1)+'/4')
            if event.wait(2**n): raise Stopped()
def repository(repo,rev,folder,meta=None):
    api='https://huggingface.co/api/models/'+repo+'/revision/'+rev+'?blobs=true'
    with request(api) as response: data=json.load(response)
    if meta is not None:
        card=data.get('cardData') or {}
        base=card.get('base_model')
        if isinstance(base,list) and len(base)==1:card=dict(card,base_model=base[0])
        for k,v in [('类型',data.get('pipeline_tag')),('许可',card.get('license')),('底座',card.get('base_model')),('框架',data.get('library_name'))]:
            if isinstance(v,str) and re.fullmatch(r'[A-Za-z0-9._/-]{1,160}',v):meta[k]=v
    sha=data.get('sha','')
    if not re.fullmatch('[0-9a-f]{40}',sha) or (rev!='main' and rev!=sha):
        raise Invalid('仓库版本不匹配：'+repo)
    files=[]
    for info in data.get('siblings',[]):
        name=info['rfilename']
        lfs=info.get('lfs') or {}
        digest=lfs.get('sha256') if lfs else info.get('blobId')
        size=info.get('size',lfs.get('size'))
        if not isinstance(size,int) or size<0 or not re.fullmatch('[a-f0-9]{64}' if lfs else '[a-f0-9]{40}',digest or ''):
            raise Invalid('未取得完整文件元数据：'+name)
        url='https://huggingface.co/'+repo+'/resolve/'+sha+'/'+quote(name,safe='/')
        files.append(File(folder+'/'+name,url,size,digest))
    if not files: raise Invalid('未取得文件清单：'+repo)
    return sorted(files,key=lambda f:f.size)
def single(spec,direct=False):
    rel,url,digest=spec
    # Open headers only. Some download endpoints handle GET and HEAD differently.
    with (direct_request if direct else request)(url,probe=True) as r:
        size=int(r.headers.get('Content-Range','/0').rsplit('/',1)[-1] if r.status==206 else r.headers.get('Content-Length',0))
        if not size or r.status not in (200,206) or 'text/html' in r.headers.get('Content-Type',''):
            raise Invalid('未取得可靠文件长度：'+rel)
    return File(rel,url,size,digest)
MS='https://modelscope.cn/api/v1/models/'
class SourceError(Invalid): pass
class HashMismatch(SourceError): pass
class UnknownIndex(dict):
    """False like an empty result, but the server never confirmed absence."""
    def __init__(self,repo):
        super().__init__()
        self.repo=repo
        self.resolved=None

MS_DELAYS=(2,5,10)
def choice(callback,event,rel,size,saved,reason,allow_hf=True):
    stopcheck(event)
    action=callback(rel,size,saved,reason,allow_hf) if callback else 'pause'
    stopcheck(event)
    if action=='retry' or (action=='hf' and allow_hf):return action
    raise Stopped('魔搭任务已暂停，保留已有进度。未切换至 HF。')

def lookup(repo,spec,event,notice):
    ms,hf=query_sources(repo,spec,event)
    for i,delay in enumerate(MS_DELAYS,1):
        if not isinstance(ms,UnknownIndex):break
        notice('魔搭清单暂时不可用，%d 秒后重试 %d/%d'%(delay,i,len(MS_DELAYS)))
        if event.wait(delay):raise Stopped()
        ms,_=query_sources(repo,None,event)
    return ms,hf

def resolve_index(ms,event,callback,rel,size=None,saved=0):
    # Only a successful manifest may be shared between files. Never cache consent.
    if ms.resolved is not None:return ms.resolved
    while True:
        if choice(callback,event,rel,size,saved,'魔搭清单未能读取，无法确认是否缺文件。')=='hf':
            return None
        result,_=query_sources(ms.repo,None,event)
        if not isinstance(result,UnknownIndex):
            ms.resolved=result
            return result

NETWORK=(URLError,TimeoutError,ConnectionError,http.client.HTTPException)
META=NETWORK+(Invalid,ValueError,KeyError,TypeError,AttributeError)
def ms_url(repo,name):
    return MS+repo+'/repo?Revision=master&FilePath='+quote(name,safe='')
def ms_index(repo):
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',repo):raise Invalid('魔搭仓库名格式错误')
    url=MS+repo+'/repo/files?Revision=master&Recursive=true'
    with request(url) as r:
        raw=r.read(32*1024*1024+1)
    if len(raw)>32*1024*1024:raise Invalid('魔搭清单超出读取上限')
    obj=json.loads(raw)
    if str(obj.get('Code')) in ('404','410'):return {}
    if obj.get('Success') is False or str(obj.get('Code',200))!='200': raise Invalid('魔搭未提供清单')
    data=obj.get('Data') or {}
    entries=data.get('Files') or []
    if data.get('HasMore') or data.get('NextPageToken') or int(data.get('TotalCount') or 0)>len(entries):
        raise Invalid('魔搭清单未完整返回')
    result={}
    for meta in entries:
        if meta.get('Type') in ('tree','dir','folder'):continue
        name=meta['Path']
        if not name or name in result or name.startswith('/') or '..' in name.split('/'):raise Invalid('魔搭路径不明确')
        size=int(meta['Size'])
        digest=(meta.get('Sha256') or meta.get('SHA256') or '').lower()
        if size<0:raise Invalid('魔搭文件长度无效')
        result[name]=(size,digest if re.fullmatch('[a-f0-9]{64}',digest) else '')
    if not result and data.get('Files')!=[]:raise Invalid('未取得有效魔搭清单')
    return result

def query_sources(mrepo,spec,event):
    # Load the domestic manifest first, race the two small metadata requests.
    data={}
    def get(key,func):
        try:data[key]=func()
        except META as exc:
            if isinstance(exc,HTTPError):exc.close()
            if key=='hf' and isinstance(exc,Invalid):data['invalid_hf']=exc
            missing=isinstance(exc,HTTPError) and exc.code in (404,410)
            if key=='ms':data[key]={} if missing else UnknownIndex(mrepo)
            else:data[key]=None
    jobs=[]
    if mrepo: jobs.append(('ms',lambda:ms_index(mrepo)))
    if spec:
        import direct101
        pinned=direct101.published(spec)
        if pinned:data['hf']=pinned
        else:jobs.append(('hf',lambda:repository(*spec)))
    pool=[threading.Thread(target=get,args=job,daemon=True) for job in jobs]
    for t in pool:t.start()
    deadline=time.monotonic()+13
    while any(t.is_alive() for t in pool) and time.monotonic()<deadline:
        if event.wait(.06): raise Stopped()
    stopcheck(event)
    if data.get('invalid_hf'): raise data['invalid_hf']
    return data.get('ms',UnknownIndex(mrepo) if mrepo else {}),data.get('hf')

def compare(f,repo,name,ms):
    if name not in ms:
        f.fallback='魔搭清单无此文件';return
    size,digest=ms[name]
    f.ms_hash=digest
    if size!=f.size or (len(f.digest)==64 and digest and digest!=f.digest):
        f.fallback='两源大小或哈希不符';return
    # Hash the actual download against the pinned HF checksum, including Git blobs.
    if not digest and size>16*1024*1024:
        f.fallback='魔搭缺少大文件哈希';return
    f.domestic=ms_url(repo,name)
    f.verify='魔搭与原仓库 SHA-256' if digest==f.digest else '原仓库哈希'
def ms_only(item,spec,repo,ms):
    if not item.get('allow_ms_manifest') or not ms:
        raise Invalid('未取得原仓库清单，此项无法仅凭魔搭清单下载。请检查网络后重试。')
    hf,rev,folder=spec
    if not all(digest for size,digest in ms.values()):raise Invalid('魔搭清单缺少校验值，无法离线比对原仓库，请稍后重试。')
    if item.get('shards'):
        count=item['shards']
        need={'model-%05d-of-%05d.safetensors'%(i,count) for i in range(1,count+1)}
        need.update(['model.safetensors.index.json','config.json','tokenizer.json'])
        if need-set(ms):raise Invalid('魔搭缺少预期的权重分片、索引或配置，已暂停。')
    files=[]
    for name,(size,digest) in ms.items():
        url=ms_url(repo,name)
        f=File(folder+'/'+name,url,size,digest,domestic=url,verify='仅魔搭清单',ms_hash=digest)
        if rev!='main':
            # Old LFS partials use the original pinned URL plus SHA-256 and byte length.
            f.legacy_url='https://huggingface.co/'+hf+'/resolve/'+rev+'/'+quote(name,safe='/')
        files.append(f)
    return sorted(files,key=lambda x:x.size)
# Alternative community upload. The trust anchor stays on the exact pinned HF revision.
MIRROR28='zero12343/Huihui-Qwen3.8-27B-BF16'
def is28(item):
    return (item.get('id')==28 and not item.get('edition') and
            [r[:2] for r in item.get('repos',[])]==[['huihui-ai/Huihui-Qwen3.8-27B-abliterated','739e3c5b89849f6c238ce1e5b70008612ae42cdd']])
def plan(item,gpu,event,notice,mode='auto',on_source=None):
    files=[]
    import sources91 as routes
    if item.get('waiting') and not item.get('edition'):
        raise Invalid('待发布项目需先在权重跟踪中核实完整规格，再按提交号另存。')
    if mode=='direct':
        import direct101
        return direct101.plan(item,gpu,event,notice,on_source)
    ids=routes.primary(item) if mode!='original' else []
    strict=mode in ('only','weights')
    if mode=='only' and not ids:raise Invalid('仅魔搭模式缺少国内候选，本次未下载。')
    mirror=bool(ids and is28(item))
    if mirror:ids=[MIRROR28]
    for i,spec in enumerate(item.get('repos',[])):
        stopcheck(event)
        if i>=len(ids):
            files+=retry(lambda:repository(*spec),event,notice);continue
        repo=ids[i]
        notice('正在查询魔搭和原仓库的文件清单…')
        ms,hf=lookup(repo,spec,event,notice)
        if isinstance(ms,UnknownIndex) and mode=='auto':
            if not hf:hf=retry(lambda:repository(*spec),event,notice)
            routes.alternative(repo,spec[2],hf,event,notice if mode=='auto' else None)
            for f in hf:
                if not f.domestic:
                    f.unknown_index=(ms,f.rel[len(spec[2])+1:],mirror)
                    f.fallback='魔搭清单待核实'
            files+=hf
            continue
        if mirror:
            if not hf:hf=retry(lambda:repository(*spec),event,notice)
            for f in hf:
                name=f.rel[len(spec[2])+1:]
                if name.endswith('.safetensors') and (len(f.digest)!=64 or ms.get(name,(-1,''))!=(f.size,f.digest)):
                    f.fallback='第三方权重未匹配原始 SHA-256'
                elif ms:compare(f,repo,name,ms)
                else:f.fallback='魔搭清单不可用'
            files+=hf
            continue
        if hf:
            if ms:
                for f in hf:compare(f,repo,f.rel[len(spec[2])+1:],ms)
            else:
                for f in hf:f.fallback='魔搭仓库无匹配文件'
            routes.alternative(repo,spec[2],hf,event,notice if mode=='auto' else None)
            files+=hf
        elif ms and item.get('allow_ms_manifest'):
            notice('原仓库清单不可用，按魔搭同名仓库的 SHA-256 核验。')
            files+=ms_only(item,spec,repo,ms)
        else:
            notice('准备重试原始仓库…')
            hf=retry(lambda:repository(*spec),event,notice)
            if ms:
                for f in hf:compare(f,repo,f.rel[len(spec[2])+1:],ms)
            routes.alternative(repo,spec[2],hf,event,notice if mode=='auto' else None)
            files+=hf
    import community
    files=community.select(item,files)
    if item.get('repos') and community.badge(item) and community.mixed(files):
        raise Invalid('含多个量化规格，已停止整仓下载。请在发布页核对所需文件。')
    singles=[item['gpu'][gpu]] if 'gpu' in item else item.get('files',[])
    if ids and singles:
        notice('正在匹配魔搭上的指定文件…')
        ms,_=lookup(ids[0],None,event,notice)
    for spec in singles:
        rel,url,digest=spec
        if ids and digest:
            name=unquote(url.split('/resolve/',1)[1].split('/',1)[1])
            listing=ms
            if isinstance(ms,UnknownIndex) and mode=='auto':
                listing=resolve_index(ms,event,on_source,rel)
            if listing and name in listing and listing[name][1]==digest:
                f=File(rel,url,listing[name][0],digest)
                compare(f,ids[0],name,listing)
                files.append(f);continue
        if strict:raise Invalid('仅魔搭或魔搭大文件模式未找到匹配的下载文件，已停止。')
        files.append(retry(lambda:single(spec),event,notice))
    if not files or len({f.rel.casefold() for f in files})!=len(files): raise Invalid('文件列表为空或存在重复路径')
    for f in files:
        f.domestic_only=mode=='only' or (mode=='weights' and routes.weight(f.rel,f.size))
        if f.domestic_only and (len(f.digest)==64 or routes.weight(f.rel,f.size)) and (len(f.digest)!=64 or f.ms_hash!=f.digest):
            f.domestic=''
    n=sum(bool(f.domestic) for f in files)
    pending=sum(hasattr(f,'unknown_index') for f in files)
    if pending:
        notice('魔搭优先 %d 个文件，清单待核实 %d 个文件，原始源 %d 个文件'%(n,pending,len(files)-n-pending))
        return files
    if mirror:
        shards=[f for f in files if f.rel.endswith('.safetensors')]
        hits=sum(bool(f.domestic) for f in shards)
        detail='国内清单不可用' if not ms else '权重 SHA-256 匹配 %d/%d'%(hits,len(shards))
        notice('魔搭优先 %d 个文件，原始源 %d 个文件  ·  %s  ·  zero12343'%(n,len(files)-n,detail))
        return files
    notice(('魔搭优先 %d 个文件，原始源 %d 个文件'%(n,len(files)-n)) if mode!='original' else '原始源 · 共 %d 个文件'%len(files))
    return files

def paths(root,f):
    from layout import model_path
    dst=model_path(root,f.rel)
    keys=[f.key()]
    for url in [getattr(f,'legacy_url',''),f.domestic]:
        if url and url!=f.url and len(f.digest)==64:
            keys.append(File(f.rel,url,f.size,f.digest).key())
    parts=[safe(root,'_archive_parts/'+k+'.part') for k in keys]
    return dst,max(parts,key=lambda p:p.stat().st_size if p.exists() else -1)
def makehash(f):
    if len(f.digest)==40: return hashlib.sha1(('blob %d\0'%f.size).encode())
    return hashlib.sha256()
def phase(progress,label,src=''):
    meter=getattr(progress,'meter',None)
    if meter:meter.phase(label,src)

def read_existing(path,f,event,progress):
    phase(progress,'本地校验')
    h=makehash(f)
    size=0
    if path.exists():
        with path.open('rb') as fd:
            while True:
                stopcheck(event)
                data=fd.read(CHUNK)
                if not data: break
                h.update(data);size+=len(data)
                progress(size,'校验')
    return h,size
def download(f,tmp,url,source,event,progress,opener=None):
    h,n=read_existing(tmp,f,event,progress)
    if n>f.size: raise Invalid('临时文件过长，请检查 '+str(tmp))
    stopcheck(event)
    if n<f.size:
        phase(progress,'连接中',source)
        if n:progress(n,source+' 正在续传')
        with (opener or request)(url,n) as r:
            offset=n
            if r.status==206:
                cr=r.headers.get('Content-Range','')
                if not re.fullmatch(r'bytes %d-%d/%d'%(n,f.size-1,f.size),cr):
                    raise SourceError('续传区间不正确')
            elif r.status==200:offset=0
            else:raise SourceError('下载响应无效')
            length=r.headers.get('Content-Length')
            if length is not None and (not str(length).isdigit() or int(length)!=f.size-offset):
                raise SourceError('文件长度改变')
            if 'text/html' in r.headers.get('Content-Type',''):raise SourceError('返回了网页')
            if n and offset==0:
                # Never truncate an old partial when a server ignores a Range header.
                if f.domestic and url==f.domestic and url!=f.url:
                    raise SourceError('魔搭未支持本次续传')
                phase(progress,'比对断点',source)
                verify=makehash(f);checked=0
                while checked<n:
                    stopcheck(event)
                    data=r.read(min(CHUNK,n-checked))
                    if not data:raise ConnectionError('提前结束')
                    if getattr(progress,'meter',None):progress.meter.add(len(data),stored=False)
                    checked+=len(data);verify.update(data);progress(n,source+' 对照已有部分')
                if verify.digest()!=h.digest():raise SourceError('已有片段与远端不同，保留原件')
            meter=getattr(progress,'meter',None)
            phase(progress,'下载',source)
            read=getattr(r,'read1',r.read)
            mark=time.monotonic();base=n;rate=0.0
            reserve=getattr(progress,'reserve',0)
            allowance=0
            with tmp.open('ab') as out:
                if out.tell()!=n:raise Invalid('临时文件已被其他程序改动')
                while n<f.size:
                    stopcheck(event)
                    data=read(min(256*1024,f.size-n))
                    if not data:raise ConnectionError('提前结束')
                    if reserve:
                        if allowance<len(data):
                            allowance=min(8*1024*1024,shutil.disk_usage(tmp.parent).free-reserve)
                            if allowance<len(data):
                                raise Stopped('已到 %.1f GB 预留线，断点已保留。请换盘或调整预留空间。'%(reserve/1e9))
                        allowance-=len(data)
                    out.write(data);h.update(data);n+=len(data)
                    if meter:meter.add(len(data))
                    now=time.monotonic()
                    if now-mark>=.55 or n==f.size:
                        rate=(n-base)/max(.001,now-mark)/1e6
                        base=n;mark=now
                    progress(n,source+' 下载中' if meter else source+('  %.2f MB/s'%rate if rate else '  下载中'))
    elif f.size==0:tmp.touch(exist_ok=True)
    stopcheck(event)
    if f.digest and h.hexdigest()!=f.digest:
        bad=tmp.with_suffix('.bad.'+str(time.time_ns()))
        tmp.rename(bad)
        if getattr(progress,'meter',None):progress.meter.restore(f.size)
        raise HashMismatch('哈希不符，已隔离该分片：'+f.rel)
    return h.hexdigest()

def from_modelscope(root,f,tmp,event,progress,on_source):
    # A transport failure says nothing about the presence of a matched file.
    # Only ask for this one file. A retry always stays on ModelScope.
    failures=0
    while True:
        stopcheck(event)
        try:
            digest=download(f,tmp,f.domestic,'魔搭',event,progress)
            f.used='魔搭'
            return digest
        except NETWORK+(SourceError,) as err:
            if isinstance(err,HTTPError):
                reason='魔搭返回 HTTP %d'%err.code
                err.close()
            elif isinstance(err,SourceError):reason=str(err)
            else:reason='魔搭连接超时或传输中断'
            stopcheck(event)
            if isinstance(err,HashMismatch) and shutil.disk_usage(root).free<f.size+getattr(progress,'reserve',0):
                raise Invalid('错误分片已隔离，磁盘余量不足，请先检查空间。')
            transient=not isinstance(err,SourceError) and (not isinstance(err,HTTPError) or err.code in (408,429,500,502,503,504))
            saved=tmp.stat().st_size if tmp.exists() else 0
            if transient and failures<len(MS_DELAYS):
                delay=MS_DELAYS[failures]
                failures+=1
                phase(progress,'重试等待','魔搭')
                progress(saved,'魔搭中断，%d 秒后重试 %d/%d'%(delay,failures,len(MS_DELAYS)))
                if event.wait(delay):raise Stopped()
                continue
            allow_hf=not getattr(f,'domestic_only',False) and f.domestic!=f.url and urlsplit(f.url).hostname=='huggingface.co'
            if not allow_hf and not on_source:raise Invalid(reason+'，没有可用的备用来源。')
            if failures:reason+='（已重试 %d 次）'%failures
            phase(progress,'等待选择','魔搭')
            action=choice(on_source,event,f.rel,f.size,saved,reason,allow_hf)
            if action=='retry':
                failures=0
                continue
            f.fallback=reason+'，用户选择仅本文件使用 HF'
            f.legacy_url=f.domestic
            f.domestic=''
            f.verify='原仓库哈希'
            break
    progress(saved,'本文件已确认改用 HF')
    result=download(f,tmp,f.url,'HF',event,progress)
    f.used='HF'
    return result

def transfer(root,f,event,progress,on_source=None):
    dst,tmp=paths(root,f)
    dst.parent.mkdir(parents=True,exist_ok=True)
    tmp.parent.mkdir(parents=True,exist_ok=True)
    if dst.exists():
        if dst.stat().st_size!=f.size: raise Invalid('已有同名文件大小不符，已保留。请另选目录或移走该文件：'+f.rel)
        h,n=read_existing(dst,f,event,progress)
        if f.digest and h.hexdigest()!=f.digest: raise Invalid('已有文件校验不符，已保留：'+f.rel)
        f.used='本地'
        return h.hexdigest()
    if getattr(f,'domestic_only',False) and not f.domestic:
        raise Invalid('所选模式仅允许魔搭，未匹配 '+f.rel)
    source='GitHub' if urlsplit(f.url).hostname=='github.com' else 'HF'
    if hasattr(f,'unknown_index'):
        pending,name,mirror=f.unknown_index
        saved=tmp.stat().st_size if tmp.exists() else 0
        if saved<f.size:
            phase(progress,'等待选择','魔搭')
            listing=resolve_index(pending,event,on_source,f.rel,f.size,saved)
            if listing is None:
                f.fallback='魔搭清单无法读取，用户选择仅本文件使用 HF'
            elif (mirror=='alternative' or mirror and name.endswith('.safetensors')) and (len(f.digest)!=64 or listing.get(name)!=(f.size,f.digest)):
                f.fallback='第三方权重未匹配原始 SHA-256'
            else:
                f.fallback=''
                compare(f,pending.repo,name,listing)
        del f.unknown_index
    if getattr(f,'direct_source',''):
        source=f.direct_source
        digest=download(f,tmp,f.direct_link,source,event,progress,opener=direct_request)
        f.used=source
    elif f.domestic:
        digest=from_modelscope(root,f,tmp,event,progress,on_source)
    else:
        digest=download(f,tmp,f.url,source,event,progress)
        f.used=source
    if dst.exists(): raise Invalid('目标被其他任务占用')
    phase(progress,'写入完成')
    if os.name=='nt': tmp.rename(dst)
    else:
        os.link(tmp,dst)
        tmp.unlink()
    return digest
def store_json(root,rel,data):
    dest=safe(root,rel)
    dest.parent.mkdir(exist_ok=True,parents=True)
    tmp=dest.with_name(dest.name+'.'+str(time.time_ns())+'.tmp')
    with tmp.open('x',encoding='utf-8') as fp:
        json.dump(data,fp,ensure_ascii=False,indent=1)
        fp.flush()
        os.fsync(fp.fileno())
    os.replace(tmp,dest)

def run(root,item,gpu,event,update,mode="auto",meter=None,preflight=None,reserve=0,postcheck=None,on_source=None):
    import tasks91
    root=Path(root).resolve()
    if not root.is_dir(): raise Invalid('目标磁盘不可用')
    completed=0;total=0
    def notify(t):
        if meter:meter.phase('重试等待' if '重试' in t else '读取清单')
        update(completed/total if total else 0,t)
    notify('正在获取文件清单…')
    from inventory import lock_existing
    tag=item.get('edition') or '%02d'%item['id']
    current=safe(root,tasks91.planrel(tag))
    before=tasks91.signature(current) if current.exists() else None
    item=lock_existing(root,item)
    import comfy
    local=comfy.local_file(root,item,gpu)
    files=[local] if local else plan(item,gpu,event,notify,mode,on_source=on_source)
    if item.get('checked'):
        import track93
        if track93.candidate(item,item['repos'][0][1],files)!=item['checked']:
            raise Invalid('文件与核对结果不一致，请重新检查更新。未开始下载。')
    if tag in ('35','36','37','38','39'):
        import track93
        duplicate=track93.same_edition(root,tag,files,event)
        if duplicate:
            raise Invalid('另存项目 '+duplicate+' 已有相同权重或断点。请从主列表查看该版本，避免重复下载。')
    if item.get('extend94') and tag=='20':
        import inventory as inv,talk94
        x=inv.scan(root,event)[0]['20']
        rows=[dict(path=f.rel,url=f.url,bytes=f.size,digest=f.digest) for f in files]
        if not talk94.can_extend(x) or not talk94.expands(item,x.rows,rows):
            raise Invalid('原收藏与补充方案不一致，请刷新并校验后再试。')
    required=0;blocked=[];forecast={}
    for f in files:
        dst,tmp=paths(root,f)
        stopcheck(event)
        if dst.exists():
            if dst.stat().st_size!=f.size:raise Invalid('已有同名文件大小不符，已保留：'+f.rel)
        else:
            if getattr(f,'domestic_only',False) and not f.domestic:blocked.append(f)
            prior=tmp.stat().st_size if tmp.exists() else 0
            if prior>f.size:raise Invalid('临时分片长度异常，已保留：'+str(tmp))
            required+=f.size-prior
            channel=getattr(f,'direct_source','') or ('待核实' if hasattr(f,'unknown_index') else '魔搭' if f.domestic else ('GitHub' if urlsplit(f.url).hostname=='github.com' else 'HF'))
            forecast[channel]=forecast.get(channel,0)+f.size-prior
    if blocked:
        from sources91 import weight
        heavy=sum(weight(f.rel,f.size) for f in blocked)
        detail='、'.join(f.rel.split('/')[-1] for f in blocked[:10])+(' 等' if len(blocked)>10 else '')
        tip='有 %d 个权重或大文件未匹配，已阻止走原始源。'%heavy if heavy else '如仅缺少小文件，可改选“魔搭大文件”。'
        raise Invalid('有 %d 个所需文件未匹配魔搭，尚未下载。合计约 %.2f MB。\n%s\n%s'%(len(blocked),sum(f.size for f in blocked)/1e6,detail,tip))
    free=shutil.disk_usage(root).free
    if required>free and not (reserve and preflight and free>reserve): raise Invalid('空间不足，还需 %.2f GB，当前可用 %.2f GB'%(required/1e9,free/1e9))
    total=sum(f.size for f in files)
    if not total:raise Invalid('仓库为空')
    if meter:meter.budget(total,required)
    if mode in ('auto','direct'):
        from monitor import size_text
        breakdown='  ·  '.join(k+' '+size_text(forecast[k]) for k in ('魔搭','待核实','HF-Mirror','HF','GitHub') if forecast.get(k))
        if breakdown:notify('预计下载  '+breakdown+('  ·  仅魔搭清单' if any(f.verify=='仅魔搭清单' for f in files) else ''))
    if preflight and required and (item.get('focus93') or item['id'] in (11,20) or free-required<max(LOW_SPACE_BYTES,reserve) or item.get('edition')):
        if not preflight(total,required,free):raise Stopped()
    stopcheck(event)
    tag=item.get('edition') or '%02d'%item['id']
    if required and reserve and free<=reserve:raise Stopped('磁盘已到预留线，暂停下载。请换盘或调整预留空间。')
    with tasks91.exclusive(root):
        stopcheck(event)
        if before!=(tasks91.signature(current) if current.exists() else None):
            raise Invalid('清单准备期间任务已变更，请刷新再试。')
        import cleanup92
        tracking=cleanup92.plan_rows(root,tag,files)
        store_json(root,tasks91.planrel(tag),tracking)
        done=0;last=0;manifest=[];sources={}
        for idx,f in enumerate(files,1):
            stopcheck(event)
            def show(n,phase):
                nonlocal last,completed
                now=time.monotonic()
                if now-last<.22 and n!=f.size and n!=0 and '重试' not in phase and '改用 HF' not in phase:return
                last=now
                completed=done+n
                update(completed/total,'%s %d/%d  ·  %.2f / %.2f GB  ·  %s'%(phase,idx,len(files),(done+n)/1e9,total/1e9,f.rel.split('/')[-1]))
            show.meter=meter
            show.reserve=reserve
            show(0,('魔搭待核' if hasattr(f,'unknown_index') else '魔搭' if f.domestic else 'GitHub' if 'github.com/' in f.url else 'HF')+' · 准备')
            digest=retry(lambda:transfer(root,f,event,show,on_source),event,notify)
            cleanup92.published(root,tag,tracking,idx-1,f,digest)
            sources[f.used]=sources.get(f.used,0)+1
            manifest.append(dict(path=f.rel,bytes=f.size,url=f.url,source=f.used,download_url=f.domestic if f.used=='魔搭' else getattr(f,'direct_link',f.url) if f.used!='本地' else None,verification=f.verify,fallback=f.fallback,modelscope_sha256=f.ms_hash,algorithm='Git SHA-1' if len(f.digest)==40 else 'SHA-256',digest=digest,checked_against_source=bool(f.digest)))
            done+=f.size
            completed=done
        record='%s-%d.json'%(tag,time.time_ns())
        store_json(root,'_archive_records/'+record,manifest)
        if postcheck:postcheck(record)
        stats=' / '.join(k+' '+str(v) for k,v in sources.items())
        verdict='哈希通过' if all(f.digest for f in files) else '长度通过，已记本地哈希'
        if any(f.verify=='仅魔搭清单' for f in files): verdict+='（仅魔搭清单）'
        return '%.3f GB · %s · %s'%(done/1e9,stats,verdict)
