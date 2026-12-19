"""Public metadata resolution, explicit review, then immutable asset ingestion."""
from version import VERSION
import re,os,sys,json,hashlib,shutil,zipfile,tempfile,subprocess,time,platform
from pathlib import Path
from urllib.parse import urlsplit,unquote
from urllib.request import Request,build_opener
from dataclasses import dataclass
import vault9 as v
import inventory as inv
import engine as e
from monitor import size_text

@dataclass
class Asset:
    name:str
    url:str
    size:int
    digest:str=''
    path:object=None
    bounded:bool=False
@dataclass
class Bundle:
    req:v.Need
    version:str
    files:list

def request(url,start=0,probe=False):
    u=urlsplit(url)
    if u.scheme!='https' or u.netloc not in ('github.com','api.github.com','codeload.github.com','huggingface.co','aka.ms','www.python.org','files.pythonhosted.org','pypi.org'):
        raise e.Invalid('离线组件来源不在支持列表中')
    h={'User-Agent':'AI-Archive/'+VERSION,'Accept-Encoding':'identity'}
    if probe:h['Range']='bytes=0-0'
    elif start:h['Range']='bytes=%d-'%start
    return build_opener(e.SecureRedirect()).open(Request(url,headers=h),timeout=25)
def meta(url):
    with request(url) as r:return json.loads(r.read(12*1024**2))
def probe(name,url,sha=''):
    with request(url,probe=True) as r:
        if 'html' in r.headers.get('Content-Type',''):raise e.Invalid('来源返回了网页')
        n=r.headers.get('Content-Range','').split('/')[-1] if r.status==206 else r.headers.get('Content-Length','')
        if not n.isdigit() or int(n)<=0:raise e.Invalid('未获得文件大小，请从发布页手动导入。')
        return Asset(name,url,int(n),sha)
def github(req):
    if req.kind=='source':
        rev=meta('https://api.github.com/repos/'+req.spec+'/commits/HEAD')['sha']
        if not re.fullmatch('[a-f0-9]{40}',rev):raise e.Invalid('源码提交无效')
        return Bundle(req,rev,[Asset(req.spec.split('/')[-1]+'-'+rev[:12]+'.zip','https://codeload.github.com/'+req.spec+'/zip/'+rev,512*1024**2,bounded=True)])
    r=meta('https://api.github.com/repos/ggml-org/llama.cpp/releases/latest')
    ver=r['tag_name']
    if not re.fullmatch('[a-zA-Z0-9._-]{1,60}',ver):raise e.Invalid('发布标记异常')
    arch=v.PLATFORM.split('-')[1]
    pattern=r'llama-'+re.escape(ver)+'-bin-win-'+(r'cuda-[0-9.]+(?:-x64)?' if req.spec=='cuda' and arch=='x64' else req.spec+'-'+arch)+r'\.zip'
    pool=r['assets']
    matched=[a for a in pool if re.fullmatch(pattern,a['name'])]
    if req.spec=='cuda':
        # Prefer the CUDA 12 build when several are offered. Couple the corresponding runtime.
        matched.sort(key=lambda a:('cuda-12.' not in a['name'],a['name']))
    if not matched:raise e.Invalid('本次发布没有匹配的 Windows 构建，请检查发布页。')
    selected=matched[:1]
    if req.spec=='cuda':
        suffix=selected[0]['name'].split('bin-win-')[-1]
        rt=[a for a in pool if a['name']=='cudart-llama-bin-win-'+suffix]
        if len(rt)!=1:raise e.Invalid('缺少同版本 CUDA 运行库，请手动导入整套构建。')
        selected+=rt
    files=[]
    for a in selected:
        url=a['browser_download_url']
        if url!='https://github.com/ggml-org/llama.cpp/releases/download/'+ver+'/'+a['name']:raise e.Invalid('发布来源异常')
        dig=(a.get('digest') or '').removeprefix('sha256:')
        files.append(Asset(a['name'],url,int(a['size']),dig))
    return Bundle(req,ver,files)
def pip_report(req,ev):
    if getattr(sys,'frozen',False):raise e.Invalid('解析 Python 依赖需要完整版 Python。请运行源码版或手动导入完整 wheel 目录。')
    if os.name!='nt' or platform.python_implementation()!='CPython':raise e.Invalid('请在目标 Windows 的 CPython 环境中解析。')
    with tempfile.TemporaryDirectory() as tmp:
        dest=Path(tmp)/'report.json'
        args=[sys.executable,'-I','-m','pip','--isolated','--disable-pip-version-check','--no-cache-dir','--no-input','install','--dry-run','--ignore-installed','--only-binary=:all:','--index-url','https://pypi.org/simple','--report',str(dest)]+req.spec.split()
        env={k:s for k,s in os.environ.items() if not k.upper().startswith('PIP_')}
        env.update(PIP_CONFIG_FILE=os.devnull,TEMP=tmp,TMP=tmp)
        with subprocess.Popen(args,cwd=tmp,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) as p:
            end=time.monotonic()+480
            try:
                while p.poll() is None:
                    if ev.wait(.25):raise e.Stopped()
                    if time.monotonic()>end:raise e.Invalid('pip 解析超时')
            finally:
                if p.poll() is None:p.kill();p.wait()
            if p.returncode:raise e.Invalid('pip 无法解析 Windows 全套二进制包，请核对网络、pip 和 Python 版本，或手动导入完整 wheel 目录。')
        return inv.read(dest)['install']
def resolve(req,ev,report):
    e.stopcheck(ev);report(0,1,'获取清单 · '+req.title)
    if req.kind in ('llama','source'):return github(req)
    if req.kind=='card':
        repo,rev=req.spec.split('@')
        files=[Asset(f.rel[4:],f.url,f.size,f.digest) for f in e.repository(repo,rev,'doc') if f.size and f.size<=20*1024**2 and re.fullmatch(r'(?i)doc/(readme|licen[cs]e|notice|usage_policy)(\.[a-z]+)?',f.rel)]
        if not files:raise e.Invalid('该提交未提供标准说明文件。')
        return Bundle(req,rev,files)
    if req.kind=='python':
        name='python-'+req.spec+{'win-x64':'-amd64','win-arm64':'-arm64','win-x86':''}[v.PLATFORM]+'.exe'
        return Bundle(req,req.spec,[probe(name,'https://www.python.org/ftp/python/'+req.spec+'/'+name)])
    if req.kind=='vc':
        name='vc_redist.'+v.PLATFORM[4:]+'.exe'
        return Bundle(req,inv.today(),[probe(name,'https://aka.ms/vs/17/release/'+name)])
    if req.kind=='wheels':
        rows=pip_report(req,ev);files=[];names=[]
        for i,row in enumerate(rows):
            e.stopcheck(ev)
            a=row['download_info'];url=a['url'];u=urlsplit(url);name=unquote(u.path.split('/')[-1])
            if u.netloc!='files.pythonhosted.org' or u.scheme!='https' or not re.fullmatch('[a-zA-Z0-9.+_-]+\\.whl',name):raise e.Invalid('需要 PyPI 的二进制 wheel 文件')
            report(i,len(rows),'核对大小 · '+name)
            h=a['archive_info']['hashes']['sha256']
            if not re.fullmatch('[a-f0-9]{64}',h):raise e.Invalid('缺少 wheel 哈希')
            files.append(probe(name,url,h))
            if row.get('requested'):names.append(row['metadata']['name']+'=='+row['metadata']['version'])
        return Bundle(req,' '.join(sorted(names)),files)
    raise e.Invalid('此项需手动导入')
def local_bundle(root,req,version,path,ev,report):
    path=Path(path)
    if path.is_symlink() or getattr(path.lstat(),'st_file_attributes',0)&0x400:raise e.Invalid('不接受链接')
    path=path.resolve()
    if path in root.resolve().parents or root.resolve()==path or root.resolve() in path.parents:raise e.Invalid('请从收藏目录以外导入，避免重复收藏模型。')
    files=[]
    for name,st in (inv.tree(path,ev=ev) if path.is_dir() else [(path.name,path.stat())]):
        if not st.st_size:continue
        p=path/name if path.is_dir() else path
        if not p.is_file() or st.st_nlink>1:raise e.Invalid('请使用独立的常规文件')
        files.append(Asset(name,'local',st.st_size,v.checksum(p,ev,report),p))
    return Bundle(req,version.strip(),files)
def part(root,a):
    return e.safe(root,'Offline/parts/'+inv.stamp([a.url,a.size,a.digest])+'.part')
def old(root,a):
    if len(a.digest)==64:
        p=v.blob(root,a.digest)
        if p.exists() and p.stat().st_size==a.size:return p
def estimate(root,bundles):
    total=0;shared=0;seen=set()
    for b in bundles:
        if not b.files or not b.version:raise e.Invalid('组件内容或版本为空')
        names=set()
        for a in b.files:
            e.safe(root,'Offline/names/'+a.name)
            if a.name.casefold() in names or not a.size>0 or (a.digest and not re.fullmatch('[a-f0-9]{40}|[a-f0-9]{64}',a.digest)):raise e.Invalid('文件列表冲突或缺少有效参数')
            names.add(a.name.casefold())
            if a.digest and (a.digest in seen or old(root,a)):
                shared+=a.size;continue
            seen.add(a.digest)
            tmp=part(root,a)
            total+=max(0,a.size-(tmp.stat().st_size if tmp.exists() and not a.bounded and a.digest and not a.path else 0))
    return total,shared
def copy_stream(src,tmp,a,ev,progress,reserve):
    n=0;h=hashlib.sha256()
    try:
        with tmp.open('xb') as out:
            while True:
                e.stopcheck(ev);data=src.read(1024**2)
                if not data:break
                n+=len(data)
                if n>a.size or shutil.disk_usage(tmp.parent).free<reserve+len(data):raise e.Invalid('超过文件上限或磁盘预留线')
                out.write(data);h.update(data);progress(n,'写入')
            out.flush();os.fsync(out.fileno())
        if not n or (not a.bounded and n!=a.size) or (a.digest and h.hexdigest()!=a.digest):raise e.Invalid('文件长度或内容变化，请重新准备')
        return h.hexdigest()
    except BaseException:
        if tmp.exists():tmp.unlink()
        raise
def acquire(root,a,reserve,ev,report,cache):
    def progress(n,label):report(n,a.size,label+' · '+a.name)
    progress.reserve=reserve
    p=old(root,a)
    if p:
        if a.digest not in cache and v.checksum(p,ev,report)!=a.digest:raise e.Invalid('共享文件内容损坏，请先复核并从可信备份恢复。')
        sha=a.digest
    else:
        tmp=part(root,a);tmp.parent.mkdir(exist_ok=True,parents=True)
        if a.path or a.bounded or not a.digest:tmp=tmp.with_suffix('.'+str(time.time_ns())+'.tmp')
        try:
            if tmp.exists() and tmp.stat().st_nlink>1:raise e.Invalid('临时文件链接异常')
            if a.path:
                with a.path.open('rb') as f:sha=copy_stream(f,tmp,a,ev,progress,reserve)
            elif a.bounded:
                with request(a.url) as r:
                    if r.status!=200:raise e.Invalid('源码下载失败')
                    sha=copy_stream(r,tmp,a,ev,progress,reserve)
            else:
                sha=e.download(e.File(a.name,a.url,a.size,a.digest),tmp,a.url,'官方源',ev,progress,opener=request)
                if len(sha)!=64:sha=v.checksum(tmp,ev,report)
            if not a.path:
                if a.name.endswith(('.whl','.zip')) and not zipfile.is_zipfile(tmp):raise e.Invalid('压缩包格式异常')
                if a.name.endswith('.exe'):
                    with tmp.open('rb') as src:
                        if src.read(2)!=b'MZ':raise e.Invalid('安装包格式异常')
            p=v.blob(root,sha);p.parent.mkdir(exist_ok=True,parents=True)
            if p.exists():
                if v.checksum(p,ev,report)!=sha:raise e.Invalid('对象损坏，保留原件，请从备份恢复。')
                tmp.unlink()
            else:tmp.rename(p)
        finally:
            if tmp.suffix=='.tmp' and tmp.exists():tmp.unlink()
    cache.add(sha);st=p.stat()
    return dict(name=a.name,size=st.st_size,mtime=st.st_mtime_ns,sha=sha,origin=a.url,expected=a.digest)
def install(root,bundles,reserve,ev,report):
    with v.lock(root):
        d=v.read(root);cache=set();done=0
        v.budget(root,estimate(root,bundles)[0],reserve,ev)
        for b in bundles:
            key=b.req.key;files=[]
            for i,a in enumerate(b.files):
                e.stopcheck(ev)
                report(0,a.size,'%d/%d · '%(i+1,len(b.files))+a.name)
                files.append(acquire(root,a,reserve,ev,report,cache))
            rec=dict(version=b.version,files=files,at=inv.today(),title=b.req.title)
            ver=v.version_id(rec)
            d['history'].setdefault(key,{})[ver]=rec
            d['active'][key]=ver
            v.save(root,d,reserve);done+=1
        return '已归档 %d 项。已锁定的模型继续用实测版本。'%done
def check(p,ev,notice):
    lines=[v.summary(p)]
    for key,req in p['needs'].items():
        e.stopcheck(ev)
        rec=v.active(p['db'],key)
        if not rec or req.kind not in ('llama','source','wheels'):continue
        notice('检查组件 · '+req.title)
        try:
            if req.kind=='wheels':
                for pkg in req.spec.split():
                    e.stopcheck(ev);ver=meta('https://pypi.org/pypi/'+pkg+'/json')['info']['version']
                    if not re.fullmatch('[A-Za-z0-9.+_-]{1,60}',ver):raise e.Invalid('版本格式异常')
                    if (pkg+'=='+ver).lower() not in rec['version'].lower().split():lines.append(pkg+' 发布版本 '+ver+'，请重新解析兼容性')
            else:
                b=github(req)
                if b.version!=rec['version']:lines.append(req.title+' 有不同版本 '+b.version[:24])
        except e.Stopped:raise
        except Exception:lines.append(req.title+' 查询失败')
    return '\n'.join(lines+['仅比较已存的 llama.cpp、源码和直接 Python 依赖。驱动、容器和专用环境请手动复查。'])
