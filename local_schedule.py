"""Opt-in local Windows scheduled metadata review. This module never starts model downloads."""
import os,sys,subprocess,threading,time
from pathlib import Path
from datetime import datetime,timedelta
from contextlib import contextmanager
import watch as w
import engine as e

SETTINGS='schedule.json'
def config():
    return w.load(w.home(),SETTINGS,{})
def taskname():
    return 'AIArchiveReview-'+w.inv.stamp(str(w.home()))[:12]
def schedule_args(python,script):
    call='"'+str(python)+'"'+(' "'+str(script)+'"' if script else '')+' --tick'
    return ['/Create','/TN',taskname(),'/TR',call,'/SC','HOURLY','/MO','1','/ST','00:00','/IT','/RL','LIMITED','/F']
def sch(args):
    if os.name!='nt':raise e.Invalid('自动任务需在 Windows 上启用。')
    exe=Path(os.environ['SystemRoot'])/'System32'/'schtasks.exe'
    proc=subprocess.run([str(exe),*args],capture_output=True,timeout=25,creationflags=subprocess.CREATE_NO_WINDOW)
    if proc.returncode:raise e.Invalid('任务计划操作失败，请核对 Windows 账户及任务计划程序。'+proc.stderr.decode('mbcs','replace')[:350])

def identity(root):
    s=root.stat()
    return [int(s.st_dev),int(s.st_ino)]
def enable(root,opts,weekday,hour):
    bundled=getattr(sys,'frozen',False)
    py=Path(sys.executable).resolve() if bundled else Path(sys.executable).resolve().with_name('pythonw.exe')
    if not py.is_file():raise e.Invalid('未找到 Windows pythonw.exe。请安装含窗口支持的 Python。')
    opts=dict(opts)
    if opts.get('codex') is True:
        if not w.bridge.find_cli(opts.get('custom')):raise e.Invalid('未找到 Codex CLI，请取消每周附加分析后启用基础查新。')
    else:
        opts.update(codex=False,guidance=False,custom=None)
    old=config()
    conf=dict(options=opts,path=str(root),identity=identity(root),weekday=weekday,hour=hour,
              enabled=True,start=datetime.now().isoformat(),last='',generation=time.time_ns())
    w.put(w.home(),SETTINGS,dict(conf,enabled=False))
    try:
        sch(schedule_args(py,None if bundled else Path(__file__).resolve()))
        w.put(w.home(),SETTINGS,conf)
    except Exception:
        w.put(w.home(),SETTINGS,old);raise
def disable():
    c=config()
    if not c:return
    w.put(w.home(),SETTINGS,dict(c,enabled=False,generation=time.time_ns()))
    sch(['/Delete','/TN',taskname(),'/F'])
def due(c,now):
    if not c.get('enabled'):return False
    target=now.replace(hour=c['hour'],minute=0,second=0,microsecond=0)-timedelta(days=(now.weekday()-c['weekday'])%7)
    if target>now:target-=timedelta(days=7)
    return target>=datetime.fromisoformat(c['start']) and (not c.get('last') or target>datetime.fromisoformat(c['last']))
@contextmanager
def exclusive():
    d=w.home();d.mkdir(parents=True,exist_ok=True)
    with (d/'review.lock').open('a+b') as file:
        if not file.tell():file.write(b'0');file.flush()
        file.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(file.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(file,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:raise e.Invalid('已有查新正在运行，请稍后刷新。')
        yield
def tick():
    with exclusive():
        c=config();now=datetime.now()
        if not due(c,now):return
        root=Path(c['path'])
        try:
            if not root.is_dir() or identity(root)!=c['identity']:
                raise e.Invalid('收藏盘未接入或目录标识变化，稍后将重试。换盘后请重新启用。')
            # Mark this interval before dispatch to avoid repeated paid calls on errors.
            c['last']=now.isoformat()
            w.put(w.home(),SETTINGS,c)
            from monitor import keep_awake
            with keep_awake(True,lambda _:None):
                rep=w.research(root,c['options'],threading.Event())
            msg='完成，候选 %d 项，来源异常 %d 项。'%(len(rep['findings']),len(rep['problems'])) if rep['ai'] else rep['summary']
        except Exception as ex:msg='未完成　'+(str(ex) if isinstance(ex,e.Invalid) else type(ex).__name__)
        w.put(w.home(),'status.json',dict(at=w.inv.today(),msg=msg))
if __name__=='__main__' and sys.argv[1:]==['--tick']:
    tick()
