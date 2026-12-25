"""Local queue checkpoints. Restore typed references, never executable paths or file URLs."""
from pathlib import Path
import json
import os
import re
import copy

import engine as e
import inventory as inv
import queue95 as q
import tasks91
import talk94


def home():
    return Path(os.getenv('LOCALAPPDATA') or str(Path.home()/'.local'/'share')) / 'AI-Archive'


def identity(folder):
    return inv.stamp([os.path.normcase(folder[0]), *folder[1:]])


def fingerprint(d):
    # Ignore display name, priority and editorial changes between releases.
    return inv.stamp({k:d.get(k) for k in (
        'id','edition','repos','modelscope','files','gpu','shards','allow_ms_manifest',
        'talk94','extend94','weight_scope','focus93','keep_names','waiting')})


def pack(job):
    d=job.item
    alt=d.get('edition')
    record=job.record
    extra_state={'checked':d['checked']} if d.get('checked') and not alt else {}
    if job.remaining:extra_state['remaining']=list(job.remaining)
    return dict(**extra_state,tag=job.tag, pin=[s[1] for s in d.get('repos',[])] if alt else [],
                extra=d['repos'][0][0] if d['id']==0 else '',
                talk=d.get('talk94',''), extend=d.get('extend94',''),
                gpu=job.gpu if 'gpu' in d and not record else '',
                record=record, digest=fingerprint(d))


def unpack(row,folder):
    tag=row['tag']
    if not re.fullmatch(tasks91.TAG,tag):raise e.Invalid('队列标识无效。')
    model=int(tag[:2])
    if model>len(e.CAT) or (not model and '-v' not in tag):raise e.Invalid('项目已不在清单中。')
    d=e.CAT[model-1] if model else inv.extra(row['extra'])
    if d['id']!=model:raise e.Invalid('清单编号已变化。')
    if model==20:
        d=talk94.configure(d,row['talk'])
        if row['extend']:
            if row['extend'] not in talk94.OPTIONS:raise e.Invalid('补充方案已变化。')
            d['extend94']=row['extend']
    if tag.startswith('09-v'):
        import comfy
        d=comfy.package(tag)
    elif '-v' in tag:
        if not isinstance(row['pin'],list):raise e.Invalid('版本无效。')
        d=inv.edition(d,row['pin'])
    elif 'checked' in row:
        import track93
        d=track93.resolve(d,row['checked'])
    elif d.get('waiting'):raise e.Invalid('该项目仅跟踪发布。')
    record=row['record']
    if not isinstance(record,str) or record and not re.fullmatch(re.escape(tag)+r'-\d+\.json',record):
        raise e.Invalid('校验记录标识无效。')
    if 'gpu' in d and not record and row['gpu'] not in d['gpu']:raise e.Invalid('安装包选项已变化。')
    # Inventory stores #05 as a scoped repo only when verifying an existing record.
    if model==5 and record and '-v' not in tag and row['digest']!=fingerprint(d):
        d=inv.base_model(d)
    restored=q.Job(model-1,d,row['gpu'],folder,record)
    if 'remaining' in row:
        import comfy
        restored.remaining=comfy.check_sequence(tag,row['remaining'])
    if pack(restored)!=row:raise e.Invalid('任务版本或文件范围已变化。')
    return restored


class Store:
    def __init__(self,directory):
        self.directory=Path(directory)
        self.state=self._read()

    def _read(self):
        path=self.directory/'queues.json'
        if not path.exists():return dict(schema=1,auto=False,lanes={})
        if path.is_symlink() or path.stat().st_size>1024**2:raise e.Invalid('队列文件无效。')
        value=json.loads(path.read_text('utf-8'))
        if (not isinstance(value,dict) or value.get('schema')!=1 or type(value.get('auto'))!=bool
                or not isinstance(value.get('lanes'),dict)):raise e.Invalid('队列格式不兼容。')
        for key,lane in value['lanes'].items():
            folder=lane['folder']
            if (not isinstance(folder,list) or len(folder)!=3 or not isinstance(folder[0],str)
                    or any(type(n)!=int for n in folder[1:]) or identity(folder)!=key
                    or not isinstance(lane['jobs'],list) or not 1<=len(lane['jobs'])<=q.MAX):
                raise e.Invalid('队列记录无效。')
        return value

    def _write(self,value):
        if value==self.state:return
        self.directory.mkdir(parents=True,exist_ok=True)
        # Same user, multiple running windows: never clobber a newer queue.
        with tasks91.exclusive(self.directory):
            if self._read()!=self.state:raise e.Invalid('其他窗口已修改队列，请关闭其他窗口并重新打开程序。')
            e.store_json(self.directory,'queues.json',value)
        self.state=value

    def toggle(self,auto):
        self._write(dict(self.state,auto=bool(auto)))

    def last(self):
        lanes=self.state['lanes']
        if lanes:return lanes[next(reversed(lanes))]

    def save(self,folder,jobs,direct,running=False):
        value=copy.deepcopy(self.state)
        key=identity(folder)
        value['lanes'].pop(key,None)
        if jobs:
            if len(jobs)>q.MAX:raise e.Invalid('任务超出队列上限。')
            if any(j.folder!=folder for j in jobs):raise e.Invalid('队列的磁盘身份不一致。')
            value['lanes'][key]=dict(folder=list(folder),jobs=[pack(j) for j in jobs],
                                     direct=bool(direct),resume=bool(running and value['auto']))
        self._write(value)

    def restore(self,folder,direct,startup):
        lane=q.Lane()
        saved=self.state['lanes'].get(identity(folder))
        if not saved:return lane,False
        if tuple(saved['folder'])!=folder:raise e.Invalid('原收藏盘标识已变化。')
        for row in saved['jobs']:lane.add(unpack(row,folder))
        auto=bool(startup and saved.get('resume') is True and self.state['auto']
                  and saved.get('direct') is direct and folder[2]!=0)
        return lane,auto
