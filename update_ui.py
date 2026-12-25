"""Tk controller independent of model tasks. Worker events never call Tk."""
import json
import os
from pathlib import Path
import queue
import tempfile
import threading
import time
import tkinter as tk
from tkinter import ttk,messagebox,filedialog,simpledialog
import webbrowser
import software_update as sw
import tips100 as tips

GREEN='#087161'
BG='#f3f6f7'
FG='#17363b'

def load(path):
    if not path:return {}
    try:
        if path.stat().st_size>4096:return {}
        obj=json.loads(path.read_text('utf-8'))
        if not isinstance(obj,dict):return {}
        repo=sw.trusted(obj.get('repo'))
        when=obj.get('last',0)
        if type(when)!=int or when<0 or when>time.time():when=0
        newer=obj.get('new','')
        if newer and sw.number(newer)<=sw.number(sw.VERSION):newer=''
        if obj.get('channel')!=sw.CHANNEL:newer='';when=0
        return dict(repo=repo,last=when,auto=obj.get('auto') is True,new=newer,catalog_auto=obj.get('catalog_auto') is True)
    except (ValueError,OSError,sw.UpdateError,RecursionError):return {}

def save(path,settings):
    if not path:return
    path.parent.mkdir(exist_ok=True,parents=True)
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,delete=False) as f:
            tmp=Path(f.name)
            json.dump(settings,f)
            f.flush();os.fsync(f.fileno())
        tmp.replace(path)
    finally:
        if tmp is not None:tmp.unlink(missing_ok=True)

class Updates:
    def __init__(self,owner,home):
        self.app=owner
        # Public versions have their own update cache. Never import an internal
        # release number, custom repository, or last check into a public build.
        self.path=Path(home)/('software-public-'+sw.CHANNEL+'.json') if home else None
        s=load(self.path)
        if self.path and not self.path.exists():
            old=load(Path(home)/'software-update.json')
            if old.get('auto') is False:s['auto']=False
        self.repo=sw.REPOSITORY or s.get('repo','')
        self.last=s.get('last',0)
        self.new=s.get('new','')
        self.auto=tk.BooleanVar(value=s.get('auto',bool(sw.REPOSITORY)))
        self.catalog_auto=tk.BooleanVar(value=s.get('catalog_auto',bool(sw.REPOSITORY)))
        self.unread=0
        self.win=None
        self.events=queue.Queue()
        self.busy=''
        self.file=None
        self.release=None
        self.text=''
        self.warning=''
        self.ev=threading.Event()

    def persist(self):
        try:
            save(self.path,dict(repo=self.repo,channel=sw.CHANNEL,auto=self.auto.get(),
                                last=self.last,new=self.new,catalog_auto=self.catalog_auto.get()))
            self.warning=''
        except OSError:self.warning='本机无法保存更新设置，本次选择仅本次有效。'

    def start(self):
        self.badge()
        if self.path:
            self.app.w.after(5000,self.daily)
            self.app.w.bind('<Destroy>',self.stop,add='+')

    def stop(self,event):
        if event.widget is self.app.w:self.ev.set()

    def daily(self):
        if self.app.closing:return
        if self.repo and self.auto.get() and not self.busy and time.time()-self.last>=sw.DAY:
            self.check()
        self.app.w.after(3600000,self.daily)

    def badge(self,count=None):
        if count is not None:self.unread=count
        txt='设置'+(' · %d'%self.unread if self.unread else '')+(' · 新版' if self.new else '')
        self.app.settings_button.config(text=txt)
        self.app.update_btn.config(text='软件更新'+(' · '+self.new if self.new else ''))

    def bind(self):
        if sw.REPOSITORY or self.busy:return
        value=simpledialog.askstring('指定公开仓库','仅填写你信任的 GitHub 账号名/仓库名。不要输入密码或令牌。\n留空可解除本机设置。',initialvalue=self.repo,parent=self.win)
        if value is None:return
        value=value.strip()
        if value:
            try:sw.repository(value)
            except sw.UpdateError as exc:return messagebox.showerror('地址格式错误',str(exc),parent=self.win)
            if not messagebox.askyesno('确认更新来源','只信任已核实的维护者。软件包、清单建议和下载文件索引将共用该仓库。确认设为\n'+sw.homepage(value)+' ？',default='no',parent=self.win):return
        self.repo=value;self.new='';self.text='';self.last=0;self.file=None;self.release=None
        self.catalog_auto.set(False);self.auto.set(False);self.persist();self.render()
        if hasattr(self.app,'public'):self.app.public.bind()
        if value:self.check()

    def show(self):
        if self.win is not None:
            self.win.lift();return
        w=self.win=tk.Toplevel(self.app.w)
        w.title('软件更新  ·  AI Archive')
        w.transient(self.app.w)
        w.configure(bg=BG)
        w.protocol('WM_DELETE_WINDOW',self.close)
        w.bind('<Escape>',lambda _:self.close())
        top=tk.Frame(w,bg='#123e41',padx=16,pady=13);top.pack(fill='x')
        tk.Label(top,text='AI Archive  '+sw.VERSION,bg='#123e41',fg='white',font=('Microsoft YaHei UI',14,'bold')).pack(side='left')
        tk.Label(top,text=sw.CHANNEL+'  ·  正式版',bg='#123e41',fg='#d2efec').pack(side='right')
        box=tk.Frame(w,bg=BG,padx=16,pady=12);box.pack(fill='both',expand=True)
        def row():
            r=tk.Frame(box,bg=BG);r.pack(fill='x',pady=3);return r
        def label(color=FG):
            l=tk.Label(box,bg=BG,anchor='w',justify='left',wraplength=510,fg=color)
            l.pack(fill='x',pady=3);return l
        self.origin=label()
        bar=row()
        self.test=self.app.button(bar,'检查软件更新',self.check,True);self.test.pack(side='left')
        self.page=self.app.button(bar,'GitHub 发布页',self.web,False);self.page.pack(side='left',padx=6)
        if not sw.REPOSITORY:
            self.setup=self.app.button(bar,'设置发布仓库',self.bind,False);self.setup.pack(side='left')
        self.switch=tk.Checkbutton(box,text='每天自动检查正式版，仅提醒，不自动下载',bg=BG,fg=FG,
                                    variable=self.auto,command=self.toggle,activebackground=BG)
        self.switch.pack(anchor='w',pady=5)
        tips.note(tk.Checkbutton(box,text='启动时同步公共清单（每天最多一次）',bg=BG,fg=FG,
            variable=self.catalog_auto,command=self.persist,activebackground=BG),
            '只同步模型信息和通用建议。关闭后仍可在首页手动同步。').pack(anchor='w')
        self.status=label(GREEN)
        self.log=tk.Text(box,bg='white',fg=FG,height=7,width=57,padx=10,pady=7,wrap='word',relief='flat')
        self.log.pack(fill='both',expand=True)
        self.gauge=ttk.Progressbar(box,maximum=100);self.gauge.pack(fill='x',pady=6)
        self.note=label('#53666b')
        bottom=row()
        self.get=self.app.button(bottom,'下载更新包',self.download,True);self.get.pack(side='left')
        self.cancel=self.app.button(bottom,'停止下载更新',self.ev.set,False);self.cancel.pack(side='left',padx=5)
        self.app.button(bottom,'关闭',self.close,False).pack(side='right')
        self.render()
        if self.repo and not self.busy and not self.release and (not self.last or self.new):self.check()

    def web(self):
        if self.repo:webbrowser.open(sw.homepage(self.repo))

    def toggle(self):
        self.persist()
        if self.auto.get() and not self.busy and time.time()-self.last>=sw.DAY:self.check()
        self.render()

    def close(self):
        if self.busy=='download' and not messagebox.askyesno('取消更新下载','关闭将停止本次软件包下载，模型队列不受影响。确定关闭？',default='no',parent=self.win):return
        if self.busy=='download':self.ev.set()
        self.win.destroy();self.win=None

    def render(self):
        self.badge()
        if self.win is None:return
        repo=self.repo
        self.origin.config(text=('GitHub   '+repo+('  ·  直连' if self.app.direct else '')) if repo else '当前包尚未绑定 GitHub 发布仓库。')
        unavailable='正在处理软件更新，请稍候。' if self.busy else '请先设置可信的发布仓库。'
        for b in (self.test,self.page,self.switch):
            b.config(state='normal' if repo and not self.busy else 'disabled')
            tips.note(b,disabled=unavailable)
        if not sw.REPOSITORY:self.setup.config(state='disabled' if self.busy else 'normal')
        self.cancel.config(state='normal' if self.busy=='download' else 'disabled')
        tips.note(self.cancel,disabled='当前没有正在下载的软件包。')
        self.get.config(state='normal' if self.release and not self.busy else 'disabled')
        tips.note(self.get,disabled=unavailable if self.busy or not repo else '需要先查到适合本机的新正式版。')
        r=self.release
        if r:
            body='v'+r.version+'    '+r.published+'    %.2f MiB\n%s\n\n%s\n\nSHA-256\n%s'%(r.size/1048576,r.name,r.notes or '发布者未填写更新说明。',r.sha256)
        elif not repo:
            body='公开发布前可以照常使用下载和收藏功能。\n\n发布时由 GitHub 构建流程自动绑定仓库。本机测试时可点“设置发布仓库”指定你信任的公开项目。'
        else:body='这里仅检查 AI Archive 程序版本。模型查新、权重跟踪、离线组件更新独立运行。'
        self.log.config(state='normal');self.log.delete('1.0','end');self.log.insert('end',body);self.log.config(state='disabled')
        when=time.strftime('%Y-%m-%d %H:%M',time.localtime(self.last)) if self.last else ''
        self.status.config(text=self.text or ('上次检查 '+when if when else '尚未检查'))
        self.note.config(text=self.warning or ('请解压到新目录。退出旧版再启动新版，按需重新启用每周模型查新。' if self.file else '只保存经 GitHub SHA-256 核对的 ZIP，不会自动运行、覆盖程序或改动模型。'))

    def check(self):
        if not self.repo or self.busy:return
        repo,direct=self.repo,self.app.direct
        self.file=None;self.release=None
        self.text='正在检查 GitHub 正式版…'
        self.work('check',lambda:sw.check(repo,direct))

    def download(self):
        r=self.release
        if not r or self.busy:return
        if not messagebox.askyesno('下载软件更新','从 '+r.repo+' 下载\n'+r.name+'   %.2f MiB\n仅下载 ZIP 并校验，确定继续？'%(r.size/1048576),default='no',parent=self.win):return
        folder=filedialog.askdirectory(parent=self.win,title='选择更新包保存位置',mustexist=True)
        if not folder:return
        folder=Path(folder).resolve()
        root=self.app.root
        if root and (root==folder or root in folder.parents):
            return messagebox.showinfo('请另选目录','请将软件更新包放到收藏目录之外，例如“下载”文件夹。',parent=self.win)
        self.text='正在下载并核对更新包…'
        direct=self.app.direct
        def progress(n,total):self.events.put(('progress',n*100/total))
        self.work('download',lambda:sw.download(r,folder,self.ev,progress,direct))

    def work(self,kind,fn):
        self.busy=kind;self.ev.clear()
        if self.win is not None:self.gauge.config(value=0)
        self.render()
        from monitor import awake_task
        @awake_task
        def task():
            try:self.events.put((kind,fn()))
            except sw.UpdateError as exc:self.events.put(('error',str(exc)))
            except Exception as exc:self.events.put(('error','更新未完成，请检查网络及保存位置。'+type(exc).__name__))
        threading.Thread(target=task,daemon=kind=='check').start()
        self.app.w.after(100,self.poll)

    def poll(self):
        while not self.events.empty():
            kind,value=self.events.get_nowait()
            if kind=='progress':
                if self.win is not None:self.gauge.config(value=value)
                continue
            if self.busy=='check':
                self.last=int(time.time())
                if kind=='check':
                    self.release=value
                    self.new=value.version if value else ''
                self.persist()
            self.busy=''
            if kind=='error':self.text=value
            elif kind=='check':
                self.text='发现新版 v'+self.new if self.new else '当前已是最新正式版或高于发布版。'
            else:
                self.file=value
                self.text='校验通过，已保存到 '+str(value)
            self.render()
        if self.busy:self.app.w.after(100,self.poll)
