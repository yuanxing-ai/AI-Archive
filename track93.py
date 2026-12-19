"""Read-only remote checks for curated selections. Persist observations outside the archive."""
import re
from collections import defaultdict
import engine as e
import community
import inventory as inv
import sources91 as sources

TAGS=(39,35,36,37,38,5,28)
STATE='focus93.json'
class Waiting(e.Invalid):pass
# Only the exact HF repository configured in the catalog is trusted for item 39.
# Do not let names supplied by the network expand the local directory tree.
SHARD=re.compile(r'(.+)-(\d{5})-of-(\d{5})\.gguf$',re.I)
ZH=re.compile(r'(?i)(?:Q4_K_M/)?(?:Huihui-)?Qwen4-35B-A3B-ZhStyle-MLFix-Merged(?:-abliterated)?-Q4_K_M(?:-\d{5}-of-\d{5})?\.gguf')
def valid(f):
    return f.size>0 and bool(re.fullmatch(r'[0-9a-f]{64}',f.digest or ''))
def allowed(d,name):
    return bool(ZH.fullmatch(name)) if d.get('waiting') else name in d['keep_names']
def groups(d,files):
    prefix=d['repos'][0][2]+'/'
    parts=defaultdict(list);out=[]
    for f in files:
        if not f.rel.startswith(prefix):continue
        name=f.rel[len(prefix):];base=name.split('/')[-1].lower()
        if not base.endswith('.gguf') or any(x in base for x in ('mmproj','projector','lora','adapter','patch')):continue
        m=SHARD.fullmatch(name)
        if m:parts[m[1]].append((int(m[2]),int(m[3]),f))
        elif '-of-' not in base and valid(f) and f.size>=10**9:out.append([f])
    for g in parts.values():
        n=g[0][1]
        if 1<=n<=64 and len(g)==n and {j for j,k,f in g if k==n and valid(f)}==set(range(1,n+1)) and sum(f.size for _,_,f in g)>=10**9:
            out.append([f for j,k,f in sorted(g,key=lambda row:row[0])])
    return out
def select(d,files):
    prefix=d['repos'][0][2]+'/'
    if d.get('waiting'):
        allgroups=groups(d,files)
        exact=[g for g in allgroups if all(allowed(d,f.rel[len(prefix):]) for f in g)]
        if len(exact)!=1:
            if allgroups:raise Waiting('有其他完整规格或多种候选，需人工核对，不会整仓下载。')
            raise Waiting('等待完整主权重，当前仅有资料、附件或分片尚未齐全。')
        return exact[0]
    expected={prefix+n for n in d['keep_names']}
    result=[f for f in files if f.rel in expected]
    if not expected or len(result)!=len(expected) or {f.rel for f in result}!=expected or not all(map(valid,result)):
        raise e.Invalid('指定 GGUF 文件缺失、改名或缺少 SHA-256。已停止，不会整仓下载。')
    return result

def load(root):
    import watch
    data=watch.load(watch.bucket(root),STATE,{})
    if not (isinstance(data,dict) and isinstance(data.get('rows',{}),dict)
            and all(isinstance(v,dict) and (not v.get('current') or isinstance(v.get('rev'),str)) for v in data.get('rows',{}).values())
            and isinstance(data.get('alerts',[]),list) and all(isinstance(a,str) for a in data.get('alerts',[]))):
        raise e.Invalid('本地权重跟踪记录格式异常，已保留原文件。')
    return data
def identity(files,folder):
    return inv.stamp(sorted((f.rel[len(folder)+1:],f.size,f.digest) for f in files))
def probe(d,prev,ev):
    d=community.tracked(d)
    repo,pin,folder=d['repos'][0]
    mirror=sources.primary(d)[0]
    ms,head=e.query_sources(mirror,[repo,'main',folder],ev)
    e.stopcheck(ev)
    if not head:raise e.Invalid('HF 清单不可读，未判断为缺权重。')
    revision=inv.revisions(d,[dict(url=f.url,path=f.rel) for f in head])
    if not revision:raise e.Invalid('未取得唯一提交号')
    rev=revision[0]
    data=dict(prev,rev=rev,at=inv.today(),current=True,ready=False,size=0,files=[],source='待核实')
    events=[]
    try:chosen=community.select(d,head)
    except Waiting as ex:
        data.update(status='等待权重',detail=str(ex),source='待核实')
        if groups(d,head):
            data.update(status='其他规格',source='HF 待选',detail=str(ex))
            signature=identity([f for g in groups(d,head) for f in g],folder)
            if signature!=prev.get('other'):events.append('已有完整 GGUF，需核对规格')
            data['other']=signature
        return data,events
    def weights(rows):
        return [f for f in rows if f.rel.lower().endswith(('.gguf','.safetensors','.bin','.pt','.pth','.onnx','.ckpt'))]
    payload=weights(chosen)
    if not payload or not all(map(valid,payload)):raise e.Invalid('缺少可验证的权重')
    def sig(rows):
        return identity([f for f in rows if f.rel.lower().endswith(('.gguf','.safetensors','.bin','.pt','.pth','.onnx','.ckpt','.json','.jinja','.tiktoken','.model'))],folder)
    digest=sig(chosen)
    old=prev.get('fingerprint')
    if d.get('waiting') and not old:events.append('Q4_K_M 权重已齐')
    elif not old and rev!=pin:
        e.stopcheck(ev)
        old=sig(community.select(d,e.repository(repo,pin,folder)))
    if old and old!=digest:events.append('权重或运行配置变化')
    matches=[]
    for f in payload:
        n=f.rel[len(folder)+1:]
        if ms.get(n)==(f.size,f.digest):matches.append(n)
    if ms:
        bucket=inv.stamp(sorted(matches))
        complete=len(matches)==len(payload)
        if matches and bucket!=prev.get('coverage') and len(matches)>=prev.get('hits',0):
            if not (d['id']==28 and 'coverage' not in prev):
                events.append('魔搭权重已齐' if complete else '魔搭新增匹配文件')
        data.update(coverage=bucket,hits=len(matches),source='魔搭权重 %d/%d'%(len(matches),len(payload)) if matches else '仅 HF 匹配')
    else:data['source']='HF · 魔搭待核'
    data.update(ready=True,status='主权重已齐',fingerprint=digest,size=sum(f.size for f in chosen),
        files=[f.rel[len(folder)+1:] for f in payload],detail='仅核对仓库清单。下载时再次核验，配套文件另查。')
    return data,events

def run(root,ev,notice=lambda s:None):
    import watch
    state=load(root)
    rows=state.get('rows',{}).copy()
    alerts=list(state.get('alerts',[]));fresh=[]
    for num in TAGS:
        e.stopcheck(ev)
        tag='%02d'%num;d=e.CAT[num-1];prev=rows.get(tag,{})
        notice('核对权重和魔搭  '+tag+'  '+d['name'])
        try:row,events=probe(d,prev,ev)
        except e.Stopped:raise
        except Exception as ex:
            rows[tag]=dict(prev,current=False,ready=False,status='查询未完成',at=inv.today(),source='待核实',
                detail=str(ex)[:100] if isinstance(ex,e.Invalid) else type(ex).__name__)
            continue
        rows[tag]=row
        if events:fresh.append(tag+'  '+'、'.join(events)+'  '+row['rev'][:8]+'  '+row['at'])
    e.stopcheck(ev)
    result=dict(at=inv.today(),rows=rows,alerts=(fresh+alerts)[:40],new=fresh)
    watch.put(watch.bucket(root),STATE,result)
    return result
