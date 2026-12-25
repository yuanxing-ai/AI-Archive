"""Preview and retire individual files of ONE interrupted download. No directory deletion."""
from dataclasses import dataclass
import os,re,time,threading,unicodedata
from urllib.parse import quote
import engine as e
import inventory as inv
import layout
import tasks91 as tasks

def plan_rows(root,tag,files):
    """Pre-existing files are protected. Carry forward ownership only within this exact task."""
    p=e.safe(root,tasks.planrel(tag))
    old={r['path']:r for r in inv.validate(root,inv.read(p))} if p.exists() else {}
    rows=[]
    for f in files:
        r=dict(path=f.rel,bytes=f.size,url=f.url,digest=f.digest,domestic=f.domestic,legacy=f.legacy_url,origin92='pending')
        dst=layout.model_path(root,f.rel)
        if dst.exists():
            r['origin92']='existing'
            prev=old.get(f.rel)
            if prev and all(prev[k]==r[k] for k in ('url','bytes','digest')):
                if 'origin92' not in prev:r['origin92']='legacy'
                elif prev['origin92']=='legacy':r['origin92']='legacy'
                elif prev['origin92']=='created' and prev.get('signature92')==list(tasks.signature(dst)):
                    r.update(origin92='created',signature92=prev['signature92'],hash92=prev.get('hash92',''))
        rows.append(r)
    return rows

def published(root,tag,rows,idx,f,digest):
    r=rows[idx]
    if f.used=='本地' or r['origin92']!='pending':return
    dst=layout.model_path(root,r['path'])
    r.update(origin92='created',signature92=list(tasks.signature(dst)),hash92=digest)
    e.store_json(root,tasks.planrel(tag),rows)

def norm(rel):
    return unicodedata.normalize('NFC',rel).casefold()
def trusted(x,r):
    # Bind the path to its catalog entry, repository, revision, and relative filename.
    d=e.CAT[int(x.tag)-1] if '-v' not in x.tag else x.d
    name=r['path'];url=r['url']
    for path,link,h in d.get('files',list(d.get('gpu',{}).values())):
        if path==name:return url==link and h==r['digest']
    for i,(repo,rev,folder) in enumerate(d.get('repos',[])):
        if not name.startswith(folder+'/'):continue
        sub=name[len(folder)+1:]
        if d.get('id')==20:
            import talk94
            expected=talk94.names(x.d)
            if expected and sub not in expected:return False
        if d.get('focus93'):
            from track93 import allowed
            if not allowed(d,sub):return False
        elif d.get('keep_names') and sub not in d['keep_names']:return False
        if d.get('allow_ms_manifest') and i<len(d.get('modelscope',[])):
            if url==e.ms_url(d['modelscope'][i],sub):return len(r['digest'])==64
        prefix='https://huggingface.co/'+repo+'/resolve/'
        if not url.startswith(prefix):return False
        sha,_,suffix=url[len(prefix):].partition('/')
        return bool(re.fullmatch(r'[a-f0-9]{40}',sha)) and rev in (sha,'main') and suffix==quote(sub,safe='/')
    return False

def part_keys(x):
    # Auxiliary URLs can only address the same repository filename on a listed mirror.
    from sources91 import candidates
    tag=x.tag
    allowed=set()
    for r in x.rows:
        allowed.update(tasks.keys([dict(r,legacy='',domestic='')]))
        spec=e.CAT[int(tag)-1] if '-v' not in tag else x.d
        for repo,rev,folder in spec.get('repos',[]):
            if not r['path'].startswith(folder+'/'):continue
            name=r['path'][len(folder)+1:]
            safe_urls={e.ms_url(m,name) for m in candidates(spec)}
            if rev!='main':safe_urls.add('https://huggingface.co/'+repo+'/resolve/'+rev+'/'+quote(name,safe='/'))
            for link in (r.get('domestic'),r.get('legacy')):
                if link and link in safe_urls:
                    allowed.update(tasks.keys([dict(r,url=link,domestic='',legacy='')]))
    return allowed

def references(root,tag):
    paths=set();identities=set();parts=set();docs=[]
    def protect(rel):
        paths.add(norm(rel))
        p=e.safe(root,rel)
        if p.exists():
            s=p.stat()
            if s.st_ino:identities.add((s.st_dev,s.st_ino))
    for base in (inv.BASE[:-1],'_archive_records'):
        for name,_ in inv.tree(root,base):
            if name==tasks.planrel(tag):continue
            n=name.casefold()
            if n.startswith('_archive_records/') and n.endswith('.json'):
                if re.fullmatch('_archive_records/'+tag+r'-\d+\.json',n):raise e.Invalid('此版本已有完成记录，禁止清理。')
            elif n.startswith(inv.BASE+'plan-') and n.endswith('.json'):pass
            elif n.startswith(tasks.HISTORY+'/') and n.endswith('/plan.json'):pass
            else:continue
            rows=inv.validate(root,inv.read(root/name))
            docs.append((name,inv.stamp(rows)))
            parts.update(tasks.keys(rows))
            for r in rows:
                protect(r['path']);protect(layout.physical_rel(root,r['path']))
    for name,_ in inv.tree(root,'Offline/Restore'):
        if name.casefold().endswith('/manifest.json'):
            m=inv.read(root/name)
            if not isinstance(m.get('models'),list):raise e.Invalid('无法核实旧恢复单，已停止清理。')
            docs.append((name,inv.stamp(m['models'])))
            for r in m['models']:protect(r['path'])
    return paths,identities,parts,inv.stamp(sorted(docs))

@dataclass(frozen=True)
class File:
    rel:str
    sig:tuple
    legacy:bool
    digest:str
    changed:int

@dataclass(frozen=True)
class Review:
    snap:tasks.Preview
    files:tuple
    keep:tuple
    refs:str
    parts:tuple
    def selected(self,legacy):
        return tuple(f for f in self.files if legacy or not f.legacy)
    def size(self,legacy):
        return sum(f.sig[2] for f in self.selected(legacy))+sum(s[2] for n,s in self.parts)

def inspect(root,snap,ev,report,prior=None):
    tag=snap.tag
    e.stopcheck(ev)
    if tasks.preview(root,tag)!=snap:raise e.Invalid('任务已变化，请重新预览。')
    x=inv.scan(root,ev)[0][tag]
    if not tasks.eligible(x) or inv.stamp(x.rows)!=snap.stamp:raise e.Invalid('计划发生变化。')
    if x.meta.get('verdict') in ('校验通过','本地一致') or x.meta.get('verified'):
        raise e.Invalid('该版本有收藏校验历史，不能按临时任务清理。')
    if tag in layout.LOCATIONS and e.safe(root,layout.marker(tag)).exists():
        raise e.Invalid('本项有已整理的模型目录记录，已保护。')
    if not all(trusted(x,r) for r in x.rows):
        raise e.Invalid('文件与指定模型、版本或仓库不匹配，已停止清理。')
    paths,ids,parts,stamp=references(root,tag)
    other_folders=[norm(folder)+'/' for d in e.CAT if tag!='%02d'%d['id'] and not (tag.startswith('09-v') and d['id']==9) for folder in inv.folders(d)]
    # Refuse redirectable paths; never operate on the archive root or an entire folder.
    if root.is_symlink() or root.resolve()!=root or getattr(root.lstat(),'st_file_attributes',0)&0x400:
        raise e.Invalid('收藏根目录不能是链接。')
    keep=[];files=[];todo=[];private=[]
    allowed=part_keys(x)
    for name,sig in snap.parts:
        if name not in allowed:keep.append(('_archive_parts/'+name,'来源无法确认'))
        elif name in parts:keep.append(('_archive_parts/'+name,'另有历史引用'))
        else:private.append((name,sig))
    for r in x.rows:
        e.stopcheck(ev)
        rel=r['path'];p=e.safe(root,rel)
        if not p.exists():continue
        st=p.lstat();key=norm(rel);origin=r.get('origin92','legacy')
        if layout.physical_rel(root,rel)!=rel or any(key.startswith(pref) for pref in other_folders):
            keep.append((rel,'目录属于其他项目或已经整理'));continue
        if key in paths or (st.st_dev,st.st_ino) in ids:
            keep.append((rel,'其他任务、收藏或恢复单引用'));continue
        if st.st_nlink!=1 or not p.is_file() or st.st_dev!=snap.rootid[0]:
            keep.append((rel,'链接或跨卷文件'));continue
        if origin not in ('legacy','created'):
            keep.append((rel,'下载前已有或未确认写入'));continue
        sig=tasks.signature(p)
        if origin=='created' and list(sig)!=r.get('signature92'):
            keep.append((rel,'文件身份或时间已变'));continue
        digest=r['digest'] or (r.get('hash92') if origin=='created' else '')
        if not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}',digest or '') or sig[2]!=r['bytes']:
            keep.append((rel,'长度异常或缺少校验值'));continue
        if origin=='created' and r.get('hash92')!=digest:
            keep.append((rel,'写入凭据不匹配'));continue
        todo.append(File(rel,sig,origin=='legacy',digest,st.st_ctime_ns))
    total=sum(f.sig[2] for f in todo);done=0
    for f in todo:
        e.stopcheck(ev)
        if prior is not None:
            if f in prior.files:files.append(f)
            elif (f.rel,'内容哈希不符') in prior.keep:keep.append((f.rel,'内容哈希不符'))
            else:raise e.Invalid('预览后的文件已变更，请重新核对。')
            continue
        digest=inv.checksum(root,f.rel,f.digest,ev,lambda n:report(done+n,total,f.rel))
        if tasks.signature(e.safe(root,f.rel))!=f.sig or e.safe(root,f.rel).stat().st_ctime_ns!=f.changed:raise e.Invalid('核对期间文件改变。')
        if digest==f.digest:files.append(f)
        else:keep.append((f.rel,'内容哈希不符'))
        done+=f.sig[2]
    e.stopcheck(ev)
    return Review(snap,tuple(files),tuple(sorted(keep)),stamp,tuple(private))

def review(root,snap,ev,report):
    with tasks.exclusive(root):
        return inspect(root,snap,ev,report)

def commit(root,checked,legacy=False):
    # Never consume paths from a dialog or from a deletion log. Re-derive them under the writer lock.
    with tasks.exclusive(root):
        snap=checked.snap;tag=snap.tag
        now=inspect(root,snap,threading.Event(),None,checked)
        if now!=checked:raise e.Invalid('文件或其他收藏的引用已改变，请重新核对。')
        chosen=now.selected(legacy)
        if not chosen and not now.parts:raise e.Invalid('没有可清理的独占文件。')
        key=tag+'-'+str(time.time_ns());base=tasks.HISTORY+'/'+key
        dest=e.safe(root,base);dest.mkdir(parents=True,exist_ok=False)
        records=[(f.rel,'object-%06d.pending'%i,f.sig) for i,f in enumerate(chosen)]
        records.extend(('_archive_parts/'+name,name,sig) for name,sig in now.parts)
        journal=inv.BASE+'cleanup/'+key+'.json'
        data=dict(schema=1,tag=tag,plan=snap.stamp,created=inv.today(),files=records,
                  kept=list(now.keep)+[(f.rel,'没有授权清理旧版文件') for f in now.files if f.legacy and not legacy],
                  state='准备',freed=0)
        e.store_json(root,journal,data)
        moved=[];plan=e.safe(root,tasks.planrel(tag));archived=e.safe(root,base+'/plan.json')
        try:
            for rel,name,sig in records:
                src=e.safe(root,rel);dst=e.safe(root,base+'/'+name)
                if dst.exists() or tasks.signature(src)!=sig:raise e.Invalid('文件被替换或暂存区冲突，停止清理。')
                src.rename(dst);moved.append((rel,name,sig))
                if tasks.signature(dst)!=sig:raise e.Invalid('暂存文件身份改变。')
            if tasks.signature(plan)!=snap.plan or inv.stamp(inv.read(plan))!=snap.stamp:raise e.Invalid('任务计划已变更。')
            if references(root,tag)[3]!=checked.refs:raise e.Invalid('其他任务的文件引用发生变化。')
            if archived.exists():raise e.Invalid('计划暂存冲突。')
            plan.rename(archived)
            data['state']='清理中';e.store_json(root,journal,data)
            for rel,name,sig in moved:
                dst=e.safe(root,base+'/'+name)
                if tasks.signature(dst)!=sig:raise e.Invalid('暂存文件发生变化，停止清理。')
                dst.unlink();data['freed']+=sig[2]
        except Exception as ex:
            # On an I/O failure put back every remaining file we can without overwriting anything.
            for rel,name,sig in reversed(moved):
                try:
                    src=e.safe(root,rel);dst=e.safe(root,base+'/'+name)
                    if dst.exists() and not src.exists() and tasks.signature(dst)==sig:dst.rename(src)
                except Exception:pass
            try:
                if archived.exists() and not plan.exists() and tasks.signature(archived)==snap.plan:archived.rename(plan)
                data['state']='中断';e.store_json(root,journal,data)
            except Exception:pass
            raise e.Invalid('清理中断，已删除 %d 字节。已尝试放回未删除项。请核对 %s 和 %s。\n%s'%(data['freed'],journal,base,ex)) from ex
        data['state']='完成'
        try:e.store_json(root,journal,data)
        except OSError:raise e.Invalid('清理已执行，日志未能更新状态，请刷新本盘。')
        return key,data['freed']
