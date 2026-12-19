"""Explicit direct launch. Never obtain a trust anchor from the payload mirror."""
import json
import re
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit
import engine as e

TITLE='免代理 · 魔搭优先'
INFO='魔搭优先，工具包直连 GitHub。缺项可由第三方 HF-Mirror 按可信清单补齐。主列表下载和检测不请求 HF 官网，其他联网工具独立。'
PUBLIC=None
INDEX=Path(__file__).with_name('release-index.json')
MIRROR='hf-mirror.com'
HF='https://huggingface.co/'
def mirror_url(url):
    if not url.startswith(HF) or '/resolve/' not in url:
        raise e.Invalid('无法确定原始文件地址。')
    return 'https://'+MIRROR+'/'+url[len(HF):]

def published(spec):
    repo,rev,folder=spec
    if PUBLIC is None or not folder.startswith('Versions/') or not re.fullmatch('[a-f0-9]{40}',rev):
        return []
    entry=PUBLIC.index(repo,rev)
    if not entry:return []
    return [e.File(folder+'/'+name,HF+repo+'/resolve/'+rev+'/'+quote(name,safe='/'),size,h)
            for name,size,h in entry['files']]

def index(spec):
    """Rebuild URLs from catalog entries only. Never accept arbitrary source URLs."""
    repo,revision,folder=spec
    public=published(spec)
    if public:return public
    if not INDEX.is_file():return []
    if INDEX.stat().st_size>32*1024**2:raise e.Invalid('发布清单过大。')
    payload=json.loads(INDEX.read_text('utf-8'))
    if payload.get('schema')!=1:raise e.Invalid('未知的发布清单格式。')
    entry=payload['repos'].get(repo)
    if not entry:return []
    commit=entry['commit']
    if not re.fullmatch('[a-f0-9]{40}',commit):raise e.Invalid('发布清单缺少有效提交号。')
    if revision not in ('main',commit):return []
    result=[]
    for name,size,h in entry['files']:
        if not name or any(p in ('','.','..') for p in name.split('/')) or '\\' in name or type(size)!=int or size<0:
            raise e.Invalid('发布清单含无效路径或长度。')
        if not re.fullmatch('[a-f0-9]{40}(?:[a-f0-9]{24})?',h):
            raise e.Invalid('发布清单缺少文件校验值。')
        url=HF+repo+'/resolve/'+commit+'/'+quote(name,safe='/')
        result.append(e.File(folder+'/'+name,url,size,h))
    if not result:raise e.Invalid('发布清单为空。')
    return result

def domestic(repo,ev,notice,callback,preview):
    if not repo:return {}
    while True:
        ms,_=e.query_sources(repo,None,ev) if preview else e.lookup(repo,None,ev,notice)
        if not isinstance(ms,e.UnknownIndex):return ms
        if preview:raise e.Invalid('魔搭未返回清单，请稍后重查。')
        e.choice(callback,ev,repo,None,0,'魔搭清单暂不可用，尚未确认缺项。',False)

def apply(f,repo,name,ms):
    import sources91
    # An absent/different weight hash cannot establish that a mirror holds the pinned file.
    large=sources91.weight(name,f.size)
    if name in ms and (not large or len(f.digest)==64 and ms[name]==(f.size,f.digest)):
        e.compare(f,repo,name,ms)

def attach(f):
    import sources91
    if f.domestic:
        f.domestic_only=True
        return
    if urlsplit(f.url).hostname=='github.com':
        f.direct_source='GitHub';f.direct_link=f.url
        return
    if len(f.digest)!=64 and (len(f.digest)!=40 or sources91.weight(f.rel,f.size)):
        raise e.Invalid('缺少可信的文件校验值，无法用镜像下载 '+f.rel)
    f.direct_source='HF-Mirror'
    f.direct_link=mirror_url(f.url)
    f.verify='第三方镜像 · 原清单哈希'
    f.fallback='魔搭无匹配项，按原始校验值直连镜像'

def plan(d,gpu,ev,notice,callback=None,preview=False):
    import sources91 as routes,community
    if d.get('waiting') and not d.get('edition'):raise e.Invalid('仅跟踪发布，尚未选定权重。')
    ids=routes.primary(d)
    files=[]
    for i,spec in enumerate(d.get('repos',[])):
        e.stopcheck(ev)
        repo=ids[i] if i<len(ids) else None
        snapshot=index(spec)
        if not snapshot and (not d.get('allow_ms_manifest') or not repo or d.get('edition')):
            raise e.Invalid('该版本需要原仓库文件清单。请使用含对应发布清单的版本，或改用普通启动。未请求 HF 官网。')
        notice('正在直连魔搭核对文件清单…')
        ms=domestic(repo,ev,notice,callback,preview)
        if not snapshot:
            if not ms:raise e.Invalid('没有可核实的魔搭清单。未请求 HF 官网。')
            part=e.ms_only(d,spec,repo,ms)
            if not any(f.size>0 and f.rel.lower().endswith(('.safetensors','.gguf','.bin','.pt','.pth','.onnx','.ckpt')) for f in part):
                raise e.Invalid('魔搭仓库未发现模型权重，跳过下载。')
            for name in ms:
                m=re.fullmatch(r'(.+)-(\d{5})-of-(\d{5})(\.(?:gguf|safetensors|bin))',name,re.I)
                if m:
                    prefix,num,n,suffix=m.groups()
                    if not 1<=int(num)<=int(n)<=len(ms) or any((f'{prefix}-{j:05d}-of-{n}{suffix}' not in ms or not ms[f'{prefix}-{j:05d}-of-{n}{suffix}'][0]) for j in range(1,int(n)+1)):
                        raise e.Invalid('魔搭权重分片不齐，已暂停。')
            notice('仅按魔搭当前快照校验，未与 HF 比对版本。')
        else:
            part=snapshot
            for f in part:apply(f,repo,f.rel[len(spec[2])+1:],ms)
            for other in routes.EXTRA.get(repo,()):
                need=[f for f in part if not f.domestic and len(f.digest)==64]
                if not need:break
                extra=domestic(other,ev,notice,callback,preview)
                for f in need:
                    name=f.rel[len(spec[2])+1:]
                    if extra.get(name)==(f.size,f.digest):apply(f,other,name,extra)
        files+=part
    files=community.select(d,files)
    if community.badge(d) and community.mixed(files):raise e.Invalid('多个量化规格，请核对后再下载。')
    singles=[d['gpu'][gpu]] if 'gpu' in d else d.get('files',[])
    listing=domestic(ids[0],ev,notice,callback,preview) if singles and ids else {}
    for rel,url,h in singles:
        e.stopcheck(ev)
        if url.startswith('https://github.com/'):
            f=e.single((rel,url,h),direct=True)
        else:
            if not re.fullmatch('[0-9a-f]{64}',h):raise e.Invalid('缺少固定 SHA-256。')
            name=unquote(url.split('/resolve/',1)[1].split('/',1)[1])
            size,sha=listing.get(name,(0,''))
            if size>0 and sha==h:
                f=e.File(rel,url,size,h)
                e.compare(f,ids[0],name,listing)
            else:
                if preview:
                    f=e.File(rel,url,0,h)
                else:
                    notice('魔搭无匹配哈希，正在直连第三方 HF-Mirror 查询文件大小…')
                    f=e.single((rel,mirror_url(url),h),direct=True)
                    f.url=url
        files.append(f)
    if not files or len({f.rel.casefold() for f in files})!=len(files):
        raise e.Invalid('文件为空或存在重复路径。')
    for f in files:attach(f)
    return files

def scan(d,ev):
    from sources91 import Result,original
    if d.get('waiting') and not d.get('edition'):return Result('等待权重','请在权重跟踪中检查。',uncertain=True)
    if original(d)=='GitHub':return Result('GitHub 直连','只使用项目原始 GitHub 发布地址，未测试网络可达性。',uncertain=True)
    try:files=plan(d,None,ev,lambda _:None,preview=True)
    except e.Invalid as exc:return Result('待核实',str(exc),uncertain=True)
    hit=sum(bool(f.domestic) for f in files)
    snapshot=any(f.verify=='仅魔搭清单' for f in files)
    if hit==len(files):
        return Result('魔搭快照' if snapshot else '魔搭匹配',
                      '按魔搭清单核验，未比对 HF 版本。' if snapshot else '所有文件均有魔搭候选，完成后再校验实际内容。',True,True,True,snapshot)
    return Result('魔搭 + 镜像待核' if hit else '镜像待核','魔搭匹配 %d/%d。缺项可尝试第三方 HF-Mirror，未核实镜像可达性。'%(hit,len(files)),any_ms=bool(hit),uncertain=True)

def badge(d):
    import sources91
    if d.get('waiting') and not d.get('edition'):return '跟踪首发'
    if sources91.original(d)=='GitHub':return 'GitHub 直连'
    if d.get('files'):return '魔搭 / 镜像待核'
    if d.get('edition') and d.get('repos') and published(d['repos'][0]):return '直连待核'
    if not INDEX.is_file():
        if d.get('allow_ms_manifest') and not d.get('edition'):return '魔搭快照待核'
        return '需发布索引'
    return '直连待核'
