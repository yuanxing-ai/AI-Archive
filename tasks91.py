"""Pause, archive and restore a single plan. Destructive file cleanup is isolated in cleanup92."""
import time,os,re
from contextlib import contextmanager
from dataclasses import dataclass
import engine as e
import inventory as inv

HISTORY=inv.BASE+'cancelled'
TAG=r'\d\d(?:-v[0-9a-f]{16})?'

@contextmanager
def exclusive(root):
    if not root.is_dir():raise e.Invalid('收藏盘不可用')
    path=e.safe(root,inv.BASE+'download.lock')
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists() and (not path.is_file() or path.stat().st_nlink!=1):raise e.Invalid('下载锁异常')
    with path.open('a+b') as fp:
        if fp.tell()==0:fp.write(b'0');fp.flush()
        fp.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(fp.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(fp,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:raise e.Invalid('另一任务正在操作此收藏盘，请先停止下载。')
        yield

def planrel(tag):
    if not re.fullmatch(TAG,tag):raise e.Invalid('无效的下载任务')
    return inv.BASE+'plan-'+tag+'.json'
def eligible(x):
    return bool(x and x.rows and not x.record and x.status in ('待续传','待完成核对','文件异常'))
def keys(rows):
    out=set()
    for r in rows:
        urls=[r['url']]
        if len(r['digest'])==64:urls.extend([r.get('legacy'),r.get('domestic')])
        for url in urls:
            if url and isinstance(url,str):
                out.add(e.File(r['path'],url,r['bytes'],r['digest']).key()+'.part')
    return out
def signature(p):
    s=p.lstat()
    if not p.is_file() or p.is_symlink() or s.st_nlink!=1:raise e.Invalid('拒绝操作链接或非常规文件。')
    return s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns
def path_for(root,name):
    if not re.fullmatch('[a-f0-9]{64}\\.part',name):raise e.Invalid('断点名称异常')
    return e.safe(root,'_archive_parts/'+name)
@dataclass(frozen=True)
class Preview:
    tag:str
    rootid:tuple
    plan:tuple
    stamp:str
    parts:tuple
    shared:int
    saved:int
    @property
    def size(self):return sum(s[2] for name,s in self.parts)
def preview(root,tag):
    path=e.safe(root,planrel(tag))
    if not path.is_file():raise e.Invalid('没有待取消的下载计划。')
    x=inv.scan(root)[0].get(tag)
    if not eligible(x):raise e.Invalid('仅能取消没有完成记录的下载计划，已收藏模型受保护。')
    other=set()
    for folder in (inv.BASE[:-1],'_archive_records'):
        for rel,_ in inv.tree(root,folder):
            if rel==planrel(tag):continue
            key=rel.casefold()
            if (key.startswith(inv.BASE+'plan-') and key.endswith('.json') or
                key.startswith(HISTORY+'/') and key.endswith('/plan.json') or
                key.startswith('_archive_records/') and key.endswith('.json')):
                others=inv.validate(root,inv.read(root/rel))
                other.update(keys(others))
                for row in others:
                    if row.get('download_url') and len(row['digest'])==64:
                        other.update(keys([dict(row,url=row['download_url'])]))
    from cleanup92 import part_keys,trusted
    allowed=part_keys(x) if all(trusted(x,r) for r in x.rows) else set()
    shared=0;private=[]
    for name in sorted(keys(x.rows)):
        p=path_for(root,name)
        if not p.exists():continue
        if name in other or name not in allowed:shared+=1
        else:private.append((name,signature(p)))
    st=root.stat()
    return Preview(tag,(st.st_dev,st.st_ino),signature(path),inv.stamp(x.rows),tuple(private),shared,x.count)
def cancel(root,snapshot,purge=False):
    with exclusive(root):
        tag=snapshot.tag
        if preview(root,tag)!=snapshot:raise e.Invalid('任务状态已变化，请刷新后重新确认。')
        key=tag+'-'+str(time.time_ns())
        dest=e.safe(root,HISTORY+'/'+key)
        dest.mkdir(exist_ok=False,parents=True)
        plan=e.safe(root,planrel(tag));moved=[]
        try:
            for name,sig in snapshot.parts:
                src=path_for(root,name)
                if signature(src)!=sig:raise e.Invalid('文件已改变，请停止所有下载后重试。')
                target=e.safe(root,HISTORY+'/'+key+'/'+name)
                if target.exists():raise e.Invalid('暂存文件冲突')
                src.rename(target);moved.append((src,target,sig))
            if signature(plan)!=snapshot.plan:raise e.Invalid('计划发生变化')
            plan.rename(dest/'plan.json')
        except Exception:
            for src,target,_ in reversed(moved):
                if not src.exists() and target.exists():target.rename(src)
            raise
        freed=0
        if purge:
            for _,target,sig in moved:
                if signature(target)!=sig:raise e.Invalid('已撤销任务，暂存文件有变化，已停止清理。')
                target.unlink();freed+=sig[2]
        return key,freed
def history(root):
    result=[]
    for rel,_ in inv.tree(root,HISTORY):
        m=re.fullmatch(HISTORY+'/('+TAG+r'-\d+)/plan\.json',rel)
        if m:
            key=m[1];rows=inv.validate(root,inv.read(root/rel))
            size=sum(st.st_size for p,st in inv.tree(root,HISTORY+'/'+key) if p.endswith('.part'))
            result.append((key,size,rows[0]['path'].rsplit('/',1)[0]))
    return sorted(result,key=lambda x:int(x[0].rsplit('-',1)[1]),reverse=True)
def restore(root,key):
    if not re.fullmatch(TAG+r'-\d+',key):raise e.Invalid('取消记录异常')
    with exclusive(root):
        tag=key.rsplit('-',1)[0];dest=e.safe(root,planrel(tag))
        folder=HISTORY+'/'+key;plan=e.safe(root,folder+'/plan.json')
        rows=inv.validate(root,inv.read(plan));signature(plan)
        if dest.exists():raise e.Invalid('此项已有新任务，保留两份记录，不覆盖。')
        if any(re.fullmatch('_archive_records/'+tag+r'-\d+\.json',r) for r,_ in inv.tree(root,'_archive_records')):
            import talk94
            x=inv.scan(root)[0].get(tag) if tag=='20' else None
            if not talk94.can_extend(x) or not talk94.expands(x.d,x.rows,rows):
                raise e.Invalid('此项已有完成记录，保留两份记录，不覆盖。')
        allowed=keys(rows);moves=[]
        for rel,_ in inv.tree(root,folder):
            if rel==folder+'/plan.json':continue
            name=rel[len(folder)+1:]
            if name not in allowed:raise e.Invalid('取消目录含未识别的文件')
            target=path_for(root,name)
            if target.exists():raise e.Invalid('有同名断点，停止恢复，未覆盖。')
            source=e.safe(root,rel);signature(source);moves.append((source,target))
        done=[]
        try:
            for source,target in moves:
                target.parent.mkdir(parents=True,exist_ok=True);source.rename(target);done.append((source,target))
            plan.rename(dest)
        except Exception:
            for source,target in reversed(done):
                if not source.exists():target.rename(source)
            raise
