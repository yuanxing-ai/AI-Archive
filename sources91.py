"""ModelScope routes and metadata-only coverage checks, independent of the download queue."""
from collections import Counter
from dataclasses import dataclass
from urllib.parse import unquote
import time
import engine as e
import community

# Public model pages are leads, never an authority for a third-party payload.
EXTRA={
    'Systran/faster-whisper-large-v3':('keepitsimple/faster-whisper-large-v3',),
    'ACE-Music/Ace-Step1.5':('ACE-Step/Ace-Step1.5',),
    'KlingTeam/LivePortrait':('AI-ModelScope/LivePortrait','KwaiVGI/KlingTeam-LivePortrait'),
    'BAAI/bge-reranker-v2-m3':('AI-ModelScope/bge-reranker-v2-m3',),
}
def primary(d):
    if e.is28(d):return [e.MIRROR28]
    if d.get('id')==5:return [community.ATOMIC]
    if d.get('id')==25:return ['allenai/OLMo-7B']
    return list(d.get('modelscope',[]))
def candidates(d):
    out=[]
    for repo in primary(d):out.extend([repo,*EXTRA.get(repo,())])
    return list(dict.fromkeys(out))
def alternative(repo,folder,files,ev,notice=None):
    # Do not replace an already manifest-matched domestic file, or alter HF resume keys.
    found=False
    for other in EXTRA.get(repo,()):
        wanted=[f for f in files if not f.domestic or f.verify!='魔搭与原仓库 SHA-256' and len(f.digest)==64]
        if not wanted:break
        e.stopcheck(ev)
        ms,_=e.lookup(other,None,ev,notice) if notice else e.query_sources(other,None,ev)
        if notice and isinstance(ms,e.UnknownIndex):
            for f in wanted:
                if len(f.digest)==64 and not f.domestic and not hasattr(f,'unknown_index'):
                    f.unknown_index=(ms,f.rel[len(folder)+1:],'alternative')
                    f.fallback='魔搭备用清单待核实'
        if not ms:continue
        found=True
        for f in wanted:
            name=f.rel[len(folder)+1:]
            if len(f.digest)==64 and ms.get(name)==(f.size,f.digest):
                e.compare(f,other,name,ms)
                if hasattr(f,'unknown_index'):del f.unknown_index
                f.fallback=''
    return found

def original(d):
    return 'GitHub' if 'gpu' in d or d.get('id')==19 else 'HF'
def weight(path,n):
    return n>=16*1024**2 or path.lower().endswith(('.gguf','.safetensors','.bin','.pt','.onnx','.pth','.ckpt','.sft'))
def describe(counts):
    return ' + '.join(k for k in ('魔搭','HF','HF-Mirror','GitHub') if counts[k]) or '本地'
@dataclass
class Result:
    label:str
    detail:str
    full:bool=False
    any_ms:bool=False
    heavy:bool=False
    uncertain:bool=False
def summary(rows,uncertain=False):
    n=len(rows);dom=sum(ok for path,size,ok in rows)
    big=[ok for path,size,ok in rows if weight(path,size)]
    label='魔搭' if dom==n and n else '魔搭 + HF' if dom else 'HF'
    if uncertain and not dom:label='HF · 魔搭待核'
    detail='魔搭匹配 %d/%d 个文件，权重及大文件 %d/%d。'%(dom,n,sum(big),len(big))
    if uncertain:detail+='部分国内清单不可用，未确认的文件按原始源显示。'
    if 0<dom<n and big and all(big):detail+='大文件全部匹配，另有配套文件要从 HF 获取。'
    if 0<dom<n:
        detail+='\n未匹配示例  '+'、'.join(p.split('/')[-1] for p,s,ok in rows if not ok)[:160]
    return Result(label,detail,dom==n and bool(n),bool(dom),bool(big) and all(big),uncertain)
def scan(d,ev):
    if d.get('waiting') and not d.get('edition'):
        from track93 import Waiting
        try:return scan(dict(d,edition='preview',repos=[[a,'main',b] for a,_,b in d['repos']]),ev)
        except Waiting as ex:return Result('待核对规格' if '其他' in str(ex) else '等待权重',str(ex),uncertain=True)
    e.stopcheck(ev)
    if original(d)=='GitHub':return Result('GitHub','此项使用 GitHub 发布文件。')
    ids=primary(d);rows=[];unknown=False
    if not ids:return Result('HF','没有已配置的魔搭候选。')
    if d.get('files'):
        ms,_=e.query_sources(ids[0],None,ev)
        for rel,url,h in d['files']:
            name=unquote(url.split('/resolve/',1)[1].split('/',1)[1])
            size,sha=ms.get(name,(0,''))
            rows.append((rel,size,bool(size and h and sha==h)))
        return summary(rows,not ms)
    for i,spec in enumerate(d['repos']):
        e.stopcheck(ev)
        if i>=len(ids):return Result('待核实','缺少候选路径。',uncertain=True)
        repo=ids[i];ms,hf=e.query_sources(repo,spec,ev)
        if not hf:
            if ms and d.get('allow_ms_manifest'):
                e.ms_only(d,spec,repo,ms)
                return Result('魔搭待核','魔搭清单可读，未能比对 HF 原始清单。',uncertain=True)
            return Result('待核实','未能取得固定版本清单，稍后重试。',uncertain=True)
        hf=community.select(d,hf)
        if community.badge(d) and community.mixed(hf):raise e.Invalid('多种量化规格需人工核实。')
        for f in hf:
            name=f.rel[len(spec[2])+1:]
            if ms:e.compare(f,repo,name,ms)
        alt=alternative(repo,spec[2],hf,ev)
        if not ms and not alt:unknown=True
        for f in hf:
            ok=bool(f.domestic)
            if weight(f.rel,f.size) or len(f.digest)==64:ok=ok and len(f.digest)==64 and f.ms_hash==f.digest
            rows.append((f.rel,f.size,ok))
    return summary(rows,unknown)
def batch(entries,ev,notify,direct=False):
    from concurrent.futures import ThreadPoolExecutor,as_completed
    def inspect(d):
        try:
            if direct:
                import direct101
                return direct101.scan(d,ev)
            return scan(d,ev)
        except e.Stopped:raise
        except Exception as ex:return Result('待核实','清单请求或校验失败 · '+type(ex).__name__,uncertain=True)
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs={pool.submit(inspect,d):tag for tag,d in entries.items()}
        try:
            for job in as_completed(jobs):
                e.stopcheck(ev);notify(jobs[job],job.result())
        finally:
            for j in jobs:j.cancel()
PAGES={1,2,3,4,6,7,8,10,11,12,14,15,16,17,18,20,21,22,23,24,28}
def badge(r,results):
    if r.active:return '本次 '+('见下方进度')
    if r.tag in results and not (r.x and r.x.record):
        a=results[r.tag]
        return '预检 '+a.label
    if r.x and r.x.rows:
        if r.x.record:
            counts=Counter(f.get('source') for f in r.x.rows)
            if any(counts[k] for k in ('HF','HF-Mirror','GitHub','魔搭')):return '已下 '+describe(counts)
            if counts['本地']:return '本地复用'
        elif any(f.get('domestic') for f in r.x.rows):
            return '计划 '+('魔搭' if all(f.get('domestic') for f in r.x.rows) else '魔搭 + HF')
    if r.d.get('waiting') and not r.extra:return '跟踪首发'
    if original(r.d)=='GitHub':return 'GitHub'
    if (not r.extra and r.d['id'] in PAGES) or r.tag=='00-vdc9c57c13b367e84':return '魔搭候选 / HF'
    return 'HF · 魔搭待核' if primary(r.d) else 'HF'
def match(r,results,choice):
    a=results.get(r.tag)
    if choice=='全部来源':return True
    if choice=='GitHub':return original(r.d)=='GitHub'
    if choice=='待核实':return original(r.d)!='GitHub' and (not a or a.uncertain)
    if not a:return False
    return {'魔搭全量':a.full,'魔搭大文件':a.heavy,'魔搭可用':a.any_ms,'魔搭 + HF':a.any_ms and not a.full,'HF':a.label=='HF'}.get(choice,False)
