"""One worker and up to two waiting jobs. Queue mutations run on the Tk thread."""
from dataclasses import dataclass
from copy import deepcopy
import re,time
import engine as e
import inventory as inv
import tasks91
from monitor import size_text,rate_text,duration

MAX=3
ROUTING='自动选源 · 魔搭优先'
COLORS={'ok':'#D9F3E6','local':'#E1F3ED','check':'#FFF1CC','bad':'#FCE4DE',
        'running':'#D7EFFD','pending':'#EAE7FA','plain':'white'}
def tone(x):
    if x is None:return 'plain'
    if x.status=='校验通过':return 'ok'
    if x.status=='本地一致':return 'local'
    if x.status in ('齐全待校验','待完成核对'):return 'check'
    if x.status in ('校验异常','记录异常','文件异常'):return 'bad'
    return 'plain'
def disk(root):
    s=root.stat()
    if not root.is_dir():raise e.Invalid('保存目录已失效。')
    return (str(root.resolve()),s.st_dev,s.st_ino)
@dataclass
class Job:
    j:int
    item:dict
    gpu:str
    folder:tuple
    record:str=''
    approved:int=0
    @property
    def tag(self):return self.item.get('edition') or '%02d'%self.item['id']
    @property
    def title(self):
        d=self.item
        if 'gpu' in d:return d['name']+' · '+self.gpu
        if d['id']==20:
            import talk94
            return d['name']+' · '+talk94.title(d)
        return d['name']
    def valid(self,root):
        if disk(root)!=self.folder:raise e.Invalid('保存目录或磁盘身份变化，队列已暂停。请重新选择原磁盘。')
    def accepted(self,total,need,free,reserve):
        return 0<total<=self.approved and free-need>=max(e.LOW_SPACE_BYTES,reserve)
class Lane:
    def __init__(self):
        self.jobs=[]
    def position(self,tag):
        return next((i for i,x in enumerate(self.jobs,1) if x.tag==tag),0)
    def add(self,job):
        if self.position(job.tag):raise e.Invalid('此项已在队列中。')
        if len(self.jobs)>=MAX:raise e.Invalid('队列已满，最多 3 项，含当前任务。')
        if self.jobs and self.jobs[0].folder!=job.folder:raise e.Invalid('待执行项目和原队列的磁盘不一致。')
        self.jobs.append(deepcopy(job))
    def remove(self,tag):
        i=self.position(tag)
        if i:return self.jobs.pop(i-1)
    def finish(self,job):
        if not self.jobs or self.jobs[0] is not job:raise e.Invalid('任务顺序发生变化，已停止。')
        return self.jobs.pop(0)

def verify(job,root,ev,emit,meter):
    # Run under the download lock. Re-read the just-written manifest and files.
    job.valid(root)
    if not re.fullmatch(re.escape(job.tag)+r'-\d+\.json',job.record):raise e.Invalid('缺少本次下载完成记录。')
    e.stopcheck(ev)
    meter.phase('自动校验')
    emit(('checking',0,'下载已完成，正在读取磁盘文件…'))
    x=inv.scan(root,ev)[0].get(job.tag)
    if not x or x.record!=job.record or not x.rows:raise e.Invalid('完成记录已变化，暂停队列。请刷新库存。')
    last=0;began=time.monotonic()
    def progress(n,total,path):
        nonlocal last
        now=time.monotonic()
        if now-last<.18 and n!=total:return
        last=now
        speed=n/max(now-began,.01)
        stat=('  ·  读取 '+rate_text(speed)+'  ·  约剩 '+duration((total-n)/speed)) if speed and now-began>=1 else ''
        emit(('progress',n/max(total,1),'自动校验  '+size_text(n)+' / '+size_text(total)+stat+'  ·  '+path.split('/')[-1]))
    result=inv.verify(x,ev,progress)
    verdict=x.meta.get('verdict')
    if verdict not in ('校验通过','本地一致'):raise e.Invalid(result+'\n队列已暂停，已保留下载文件。')
    x.status=verdict
    x.sig=x.meta['sig']
    x.issues=[]
    if verdict=='本地一致':result+='（部分文件没有来源哈希）'
    return x,result

def execute(job,root,mode,ev,emit,meter,preflight,reserve,download,on_source=None):
    job.valid(root)
    checked=[]
    def after(record):
        job.record=record
        checked.append(verify(job,root,ev,emit,meter))
    if job.record:
        with tasks91.exclusive(root):after(job.record)
    else:
        download(root,job.item,job.gpu,ev,lambda a,b:emit(('progress',a,b)),mode,meter,preflight,reserve,postcheck=after,on_source=on_source)
    if len(checked)!=1:raise e.Invalid('未获得本次自检结果，已暂停队列。')
    return checked[0]
