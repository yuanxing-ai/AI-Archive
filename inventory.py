"""Portable local archive inventory. Only catalog entries may initiate downloads."""
import csv, hashlib, json, os, re, time
from pathlib import Path
from collections import Counter
from dataclasses import dataclass,field
import engine as e
import layout
import community
import talk94

BASE='_archive_manager/'
MOVE=BASE+'migration.json'
POLICY=['长期保留','跟踪更新','项目按需','实验备选']
TEST=['未试用','已跑通','有问题']
def default_policy(d):
    if d.get('focus93'):return POLICY[1]
    if d['id']==5:return POLICY[0]
    if d['id']==0:return POLICY[1]
    if d.get('optional'):return POLICY[3]
    if d['id'] in (2,3,11):return POLICY[1]
    return POLICY[0] if d['p']=='P0' else POLICY[2]
def today():
    return time.strftime('%Y-%m-%d %H:%M')
def read(p):
    if p.stat().st_size>64*1024**2:raise e.Invalid('清单过大 '+p.name)
    return json.loads(p.read_text(encoding='utf-8-sig'))
def stamp(a):
    return hashlib.sha256(json.dumps(a,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
def revisions(d,rows):
    result=[]
    for repo,_,folder in d.get('repos',[]):
        urls=[r['url'] for r in rows if r['path'].startswith(folder+'/')]
        prefix='https://huggingface.co/'+repo+'/resolve/'
        ids={u[len(prefix):].split('/')[0] if u.startswith(prefix) else '' for u in urls}
        if len(ids)!=1 or not re.fullmatch('[a-f0-9]{40}',next(iter(ids))):return []
        result.append(ids.pop())
    return result
def extra(repo):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,95}/[A-Za-z0-9][A-Za-z0-9._-]{0,95}',repo) or repo.endswith('.'):
        raise e.Invalid('无效的公开仓库标识')
    return dict(id=0,name=repo,p='P1',source='https://huggingface.co/'+repo,
        reason='经查新确认后另存的独立模型。',repos=[[repo,'main','Models/'+repo]],
        modelscope=[repo],allow_ms_manifest=False)
def base_model(d):
    if d.get('id')==20:return talk94.configure(e.CAT[19],talk94.profile(d))
    return community.tracked(e.CAT[d['id']-1]) if d['id'] else extra(d['repos'][0][0])
def edition(d,ids):
    d=community.tracked(d)
    if not ids or len(ids)!=len(d.get('repos',[])) or not all(re.fullmatch('[0-9a-f]{40}',x) for x in ids):
        raise e.Invalid('没有可锁定的仓库版本')
    tag='%02d-v%s'%(d['id'],stamp(ids if d['id'] else [d['repos'][0][0],*ids])[:16])
    if 'checked' in d:
        d=base_model(d)
    return dict(d,edition=tag,name=d['name']+' · '+ids[0][:8],allow_ms_manifest=False,
                repos=[[repo,sha,'Versions/'+tag+'/'+folder] for (repo,_,folder),sha in zip(d['repos'],ids)])
def validate(root,rows):
    used=set()
    if not isinstance(rows,list) or not rows:raise e.Invalid('空记录')
    for r in rows:
        rel=r['path']
        if rel.casefold() in used or type(r['bytes'])!=int or r['bytes']<0 or not isinstance(r['url'],str):
            raise e.Invalid('清单数据异常')
        e.safe(root,rel)
        used.add(rel.casefold())
        if not re.fullmatch('(?:[0-9a-f]{40}|[0-9a-f]{64})?',r['digest']):raise e.Invalid('哈希格式错误')
    return rows

def tree(root,folder='',ev=None):
    p=e.safe(root,folder) if folder else root
    if not p.exists():return
    if not p.is_dir():raise e.Invalid('需要文件夹 '+str(p))
    def fail(error):raise error
    for parent,dirs,files in os.walk(p,onerror=fail):
        if ev:e.stopcheck(ev)
        for name in dirs+files:
            rel=(Path(parent)/name).relative_to(root).as_posix()
            obj=e.safe(root,rel)
            if name in files:
                if not obj.is_file():raise e.Invalid('需要常规文件 '+rel)
                yield rel,obj.stat()

def folders(d):
    paths=[r[2] for r in d.get('repos',[])]
    for rel,*_ in d.get('files',list(d.get('gpu',{}).values())):
        paths.append(rel.rsplit('/',1)[0])
    return sorted(set(paths))
def actual_folders(x):
    return [layout.physical_rel(x.root,f) for f in folders(x.d)]
def fingerprint(root,rows):
    facts=[]
    for r in rows:
        path=layout.model_path(root,r['path'])
        if path.is_file():
            info=path.stat()
            facts.append((r['path'],info.st_size,info.st_mtime_ns))
        else:facts.append((r['path'],-1,0))
    return stamp([rows,facts])
@dataclass
class Entry:
    root:Path
    d:dict
    tag:str
    rows:list=field(default_factory=list)
    record:str=''
    meta:dict=field(default_factory=dict)
    present:int=0
    partial:int=0
    count:int=0
    status:str='未下载'
    version:str='—'
    issues:list=field(default_factory=list)
    sig:str=''
    @property
    def policy(self):return self.meta.get('policy',default_policy(self.d))
    @property
    def test(self):return self.meta.get('test',TEST[0])
    @property
    def total(self):return sum(r['bytes'] for r in self.rows)
    @property
    def update(self):
        return self.meta.get('update',{}) if self.meta.get('baseline')==stamp(self.rows) else {}
    @property
    def label(self):return community.badge(self.d)+self.d['name']
    def save(self,**values):
        new=dict(self.meta,**values)
        e.store_json(self.root,BASE+'item-'+self.tag+'.json',new)
        self.meta=new
    def retry_item(self):
        if 'edition' not in self.d:return None
        return self.d

def load_entry(root,d,tag,record):
    d=community.tracked(d)
    x=Entry(root,d,tag)
    info=e.safe(root,BASE+'item-'+tag+'.json')
    if info.is_file():
        x.meta=read(info)
        if not isinstance(x.meta,dict) or any(not isinstance(x.meta.get(k,''),str) for k in ('policy','test','note','verified','verdict')):
            raise e.Invalid('管理资料异常')
        if 'update' in x.meta and (not isinstance(x.meta['update'],dict) or
                any(not isinstance(x.meta['update'].get(k),str) for k in ('at','detail','status')) or
                not isinstance(x.meta['update'].get('size'),int)):
            raise e.Invalid('版本检查资料异常')
    plan=e.safe(root,BASE+'plan-'+tag+'.json')
    if record:
        x.record=record.name
        x.rows=validate(root,read(record))
    elif plan.is_file():x.rows=validate(root,read(plan))
    if '-v' in tag:
        if tag.startswith('00-'):
            match=re.match(r'https://huggingface\.co/([^/]+/[^/]+)/resolve/',x.rows[0]['url'])
            if not match:raise e.Invalid('新收藏来源记录异常')
            d=extra(match[1])
        skeleton=dict(d,repos=[[a,b,'Versions/'+tag+'/'+c] for a,b,c in d['repos']])
        x.d=edition(d,revisions(skeleton,x.rows))
        if x.d['edition']!=tag:raise e.Invalid('另存版本标识不一致')
    if d.get('id')==20 and x.rows:
        if tag=='20' and record and plan.is_file():
            pending=validate(root,read(plan))
            if talk94.expands(x.d,x.rows,pending):
                x.rows=pending;x.record=''
        x.d=talk94.configure(x.d,talk94.identify(x.d,x.rows))
        x.d['name']+=' · '+talk94.title(x.d)
    scope=folders(x.d)
    if not x.rows:
        for folder in actual_folders(x):
            for rel,s in tree(root,folder):
                x.present+=s.st_size;x.count+=1
        if x.count:x.status='有文件待认领'
        return x
    ids=revisions(x.d,x.rows)
    if ids and '-v' not in tag:
        import track93
        if track93.supports(d) and (d.get('waiting') or ids[0]!=d['repos'][0][1]):
            files=[e.File(r['path'],r['url'],r['bytes'],r['digest']) for r in x.rows]
            x.d=track93.resolve(d,track93.candidate(d,ids[0],files))
    x.version=' + '.join(a[:8] for a in ids) or ('魔搭快照' if x.d.get('repos') else '指定文件')
    for r in x.rows:
        rel=r['path']
        if not any(rel.startswith(folder+'/') for folder in scope):raise e.Invalid('记录与模型路径不符')
        path=layout.model_path(root,rel)
        if path.is_file():
            n=path.stat().st_size
            x.present+=n;x.count+=1
            if n!=r['bytes']:x.issues.append('大小异常 '+rel)
        else:
            x.issues.append('缺失 '+rel)
            f=e.File(rel,r['url'],r['bytes'],r['digest'],r.get('domestic',''),legacy_url=r.get('legacy',''))
            tmp=e.paths(root,f)[1]
            if tmp.is_file():x.partial+=tmp.stat().st_size
    x.sig=fingerprint(root,x.rows)
    if x.issues:
        x.status='待续传' if not x.record and not any(i.startswith('大小') for i in x.issues) else '文件异常'
    elif x.meta.get('sig')==x.sig:
        x.status=x.meta.get('verdict','待校验')
        x.issues=x.meta.get('issues',[])
    else:x.status='齐全待校验' if x.record else '待完成核对'
    return x

def scan(root,ev=None):
    records={};tags={'%02d'%d['id'] for d in e.CAT}
    for rel,_ in tree(root,'_archive_records',ev):
        m=re.fullmatch(r'_archive_records/(\d\d(?:-v[a-f0-9]{16})?)-(\d+)\.json',rel)
        if m:
            tag=m[1];tags.add(tag)
            if int(m[2])>records.get(tag,(-1,))[0]:records[tag]=(int(m[2]),root/rel)
    for rel,_ in tree(root,BASE[:-1],ev):
        m=re.fullmatch(r'_archive_manager/plan-(\d\d-v[a-f0-9]{16})\.json',rel)
        if m:tags.add(m[1])
    result={}
    for tag in sorted(tags):
        if ev:e.stopcheck(ev)
        if tag.startswith('00-v'):d=extra('unknown/unknown')
        elif 1<=int(tag[:2])<=len(e.CAT):d=e.CAT[int(tag[:2])-1]
        else:continue
        try:result[tag]=load_entry(root,d,tag,records.get(tag,(0,None))[1])
        except (OSError,e.Invalid,ValueError,KeyError,TypeError,AttributeError,IndexError) as ex:
            result[tag]=Entry(root,d,tag,status='记录异常',issues=[str(ex)])
    import track93
    track93.apply(result,track93.saved(root))
    parts=sum(s.st_size for rel,s in tree(root,'_archive_parts',ev) if rel.endswith('.part'))
    return result,parts

def checksum(root,rel,digest,ev,progress):
    path=e.safe(root,rel)
    before=path.stat()
    f=e.File(rel,'',before.st_size,digest)
    h,n=e.read_existing(path,f,ev,lambda n,_:progress(n))
    after=path.stat()
    if n!=before.st_size or after.st_mtime_ns!=before.st_mtime_ns or n!=after.st_size:
        raise e.Invalid('校验时文件发生变化，请暂停下载后重试 '+rel)
    return h.hexdigest()

def verify(x,ev,report):
    if not x.rows:raise e.Invalid('没有可用清单。可先用主列表核对或续传。')
    errors=[];done=0
    initial=fingerprint(x.root,x.rows)
    for r in x.rows:
        e.stopcheck(ev)
        rel=layout.physical_rel(x.root,r['path']);path=e.safe(x.root,rel)
        if not path.is_file():errors.append('缺失 '+rel)
        elif path.stat().st_size!=r['bytes']:errors.append('大小不符 '+rel)
        elif not r['digest']:errors.append('缺少基准 '+rel)
        elif checksum(x.root,rel,r['digest'],ev,lambda n:report(done+n,x.total,rel))!=r['digest']:
            errors.append('哈希不符 '+rel)
        done+=r['bytes']
    e.stopcheck(ev)
    if initial!=fingerprint(x.root,x.rows):raise e.Invalid('文件已变化，请重新校验')
    verdict='校验异常' if errors else '本地一致' if any(r.get('checked_against_source') is False for r in x.rows) else '校验通过'
    x.save(sig=initial,verified=today(),verdict=verdict,issues=errors)
    return verdict+' · '+x.label+('\n'+'\n'.join(errors[:8]) if errors else '')

def check_update(x,ev,persist=True):
    d=x.d
    if not d.get('repos'):raise e.Invalid('指定文件或工具包请通过「详情」查看原始发布页。')
    if not x.record:raise e.Invalid('请先完成一次下载或核对，生成版本记录。')
    files=[];meta={}
    for spec in d['repos']:
        e.stopcheck(ev)
        if community.badge(d):files+=e.repository(spec[0],'main',spec[2],meta=meta)
        else:files+=e.repository(spec[0],'main',spec[2])
    e.stopcheck(ev)
    files=community.select(d,files)
    if community.badge(d) and community.mixed(files):raise e.Invalid('上游含多个量化规格，请查看发布页逐项评估。')
    remote=validate(x.root,[dict(path=f.rel,bytes=f.size,url=f.url,digest=f.digest) for f in files])
    ids=revisions(d,remote)
    if not ids:raise e.Invalid('未取得可靠的版本号')
    old={r['path']:r for r in x.rows};new={r['path']:r for r in remote}
    changed=[];unknown=[]
    for k in sorted(set(old)|set(new)):
        a,b=old.get(k),new.get(k)
        if a and b and a['bytes']==b['bytes']:
            if a['digest']==b['digest']:continue
            if len(a['digest'])!=len(b['digest']):
                unknown.append(k);continue
        changed.append(k)
    def kind(path):
        name=path.split('/')[-1].lower()
        if name.endswith(('.safetensors','.bin','.pt','.pth','.ckpt','.gguf','.onnx','.h5','.npz')):return '权重'
        if name.endswith(('.md','.rst')) or name in ('license','license.txt','notice'):return '文档'
        return '其他'
    counts=Counter(map(kind,changed))
    if not changed:status='待人工比对' if unknown else '内容一致'
    elif counts['权重']:status='权重有变化'
    elif counts['其他'] or unknown:status='配置等变化'
    else:status='仅文档变化'
    detail='新增 %d，改动 %d，移除 %d，哈希不可比 %d'%(len(new.keys()-old.keys()),len(changed)-len(set(new)^set(old)),len(old.keys()-new.keys()),len(unknown))
    if d['id']==20:detail=talk94.title(d)+' · '+detail
    elif d.get('focus93'):detail='只比对选定规格。'+detail
    elif d.get('keep_names'):detail='仅比对 05 指定的 4 件。'+detail
    data=dict(at=today(),status=status,detail=detail,ids=ids,size=sum(f.size for f in files),
              changes=changed,unknown=unknown,meta=meta)
    if not persist:return data
    x.save(update=data,baseline=stamp(x.rows))
    return x.label+' · '+status+'\n'+detail+'\n本次另存约 %.2f GB'%(data['size']/1e9)

def move_check(root,create,ev,report):
    index=e.safe(root,MOVE)
    if not create and not index.is_file():raise e.Invalid('找不到迁盘清单，请在原盘制作后复制整个 AI-Archive。')
    def files():
        return {k:(s.st_size,s.st_mtime_ns) for k,s in tree(root,ev=ev) if k!=MOVE and k not in ('desktop.ini','Thumbs.db')}
    before=files()
    if create:
        if not before:raise e.Invalid('当前目录为空。')
        records={k:[v[0],''] for k,v in before.items()}
    else:
        records=read(index)['files']
        if not isinstance(records,dict) or not records:raise e.Invalid('迁盘清单无效')
        for k,row in records.items():
            e.safe(root,k)
            if type(row[0])!=int or row[0]<0 or not re.fullmatch('[a-f0-9]{64}',row[1]):raise e.Invalid('迁盘清单无效')
    total=sum(v[0] for v in records.values());done=0;errors=[]
    for k,(n,h) in records.items():
        e.stopcheck(ev)
        if k not in before:errors.append('未复制 '+k)
        elif before[k][0]!=n:errors.append('大小异常 '+k)
        else:
            actual=checksum(root,k,'',ev,lambda size:report(done+size,total,k))
            if create:records[k][1]=actual
            elif h!=actual:errors.append('哈希不符 '+k)
        done+=n
    if before!=files():raise e.Invalid('期间目录有变化，请停止写入后重试。')
    e.stopcheck(ev)
    if errors:return '迁盘核对失败，保留原件。异常 %d 项\n'%len(errors)+'\n'.join(errors[:12])
    if create:e.store_json(root,MOVE,dict(at=today(),files=records))
    return ('已生成清单，请关闭程序并复制整个 AI-Archive 到新盘。' if create else '清单文件全部一致。额外文件 %d 个，未做删除。'%len(before.keys()-records.keys()))+'\n%d 个文件 · %.3f GB'%(len(records),total/1e9)

def export(root,items):
    def clean(s):
        return "'"+s if isinstance(s,str) and s.lstrip().startswith(('=','-','+','@')) else s
    dest=e.safe(root,BASE+'库存-'+str(time.time_ns())+'.csv')
    dest.parent.mkdir(exist_ok=True)
    with dest.open('x',encoding='utf-8-sig',newline='') as fp:
        writer=csv.writer(fp)
        writer.writerow('编号 名称 优先级 策略 状态 已存字节 匹配断点字节 清单字节 版本 上次校验 上次结果 使用情况 更新检查时间 上次检查结果 仓库提交 备注 相对位置 记录 文件问题'.split())
        for x in items.values():
            writer.writerow(map(clean,[x.tag,x.label,x.d['p'],x.policy,x.status,x.present,x.partial,x.total,x.version,
                x.meta.get('verified',''),x.meta.get('verdict',''),x.test,x.update.get('at',''),x.update.get('status',''),
                ' '.join(revisions(x.d,x.rows)),x.meta.get('note',''),' | '.join(actual_folders(x)),x.record,' | '.join(x.issues)]))
    return dest

PUBLISHERS=('deepseek-ai','Qwen')
def releases(ev):
    """Small manual query. Only return validated public repository names."""
    found=[];problems=[]
    known={a.lower() for d in e.CAT for a,_,_ in d.get('repos',[])}
    for org in PUBLISHERS:
        e.stopcheck(ev)
        try:
            with e.request('https://huggingface.co/api/models?author='+org+'&sort=createdAt&direction=-1&limit=20') as fp:
                data=json.loads(fp.read(4*1024**2))
            if not isinstance(data,list):raise ValueError('响应不是仓库列表')
            count=0
            for r in data[:20]:
                if not isinstance(r,dict):continue
                repo=str(r.get('id') or r.get('modelId') or '')
                if not re.fullmatch(re.escape(org)+r'/[A-Za-z0-9][A-Za-z0-9._-]{0,95}',repo,re.I):continue
                created=str(r.get('createdAt',''))[:10]
                found.append((repo,created if re.fullmatch(r'\d{4}-\d{2}-\d{2}',created) else '—','清单已有' if repo.lower() in known else '候选'))
                count+=1
            if not count:problems.append(org+' 无结果')
        except (ValueError,OSError,e.Invalid,e.http.client.HTTPException) as ex:
            problems.append(org+' 获取失败 '+str(ex)[:70])
    return found,problems

def duplicates(items):
    groups={}
    for x in items.values():
        for r in x.rows:
            if r['bytes']<10**7 or not r['digest']:continue
            p=layout.model_path(x.root,r['path'])
            if p.is_file() and p.stat().st_size==r['bytes']:
                groups.setdefault((r['bytes'],r['digest']),set()).add(p.relative_to(x.root).as_posix())
    return sorted([(size,sorted(paths)) for (size,h),paths in groups.items() if len(paths)>1],reverse=True)


def lock_existing(root,d):
    # Once a floating revision has been resolved, keep that commit for resume.
    # Only accept commit IDs from the catalog repository; never import hosts.
    if d.get('edition') or not any(rev=='main' for _,rev,_ in d.get('repos',[])):return d
    tag='%02d'%d['id']
    history=[]
    for rel,_ in tree(root,'_archive_records'):
        m=re.fullmatch(r'_archive_records/'+tag+r'-(\d+)\.json',rel)
        if m:history.append((int(m[1]),root/rel))
    source=max(history)[1] if history else e.safe(root,BASE+'plan-'+tag+'.json')
    if not source.is_file():return d
    rows=validate(root,read(source))
    if d['id']==20:
        plan=e.safe(root,BASE+'plan-20.json')
        pending=validate(root,read(plan)) if plan.is_file() else []
        active=talk94.effective(d,rows if history else [],pending)
        prior=talk94.identify(d,active)
        requested=talk94.profile(d)
        if prior!=requested:
            if not history or active is pending or d.get('extend94')!=prior or list(talk94.OPTIONS).index(requested)<=list(talk94.OPTIONS).index(prior):
                raise e.Invalid('InfiniteTalk 原方案为「'+talk94.OPTIONS[prior][0]+'」。请刷新并按原方案续传。')
        rows=active
    ids=revisions(d,rows)
    if d['id']==20 and not ids:raise e.Invalid('未能锁定 InfiniteTalk 原版本，已停止。')
    if not ids:return d
    return dict(d,repos=[[org,sha,path] for (org,_,path),sha in zip(d['repos'],ids)],allow_ms_manifest=False)
