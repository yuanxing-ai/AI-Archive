"""Lightweight download settings and an inventory-only collection view."""
import os
import tkinter as tk
import tips100 as tips
import direct101
from tkinter import ttk, messagebox

import engine
import inventory
import queue95
import shelf
from monitor import size_text

BG='#f3f6f7'
FG='#17363b'
GREEN='#087161'
MUTED='#50676c'
FONT='Microsoft YaHei UI' if os.name=='nt' else 'Noto Sans CJK SC'


def build_settings(a):
    # Reuse one window. Source detection, reports and jobs update its controls
    # even while it is closed. Variables belong to the main application.
    w=a.settings=tk.Toplevel(a.w)
    w.withdraw()
    w.title('设置  ·  AI Archive')
    w.transient(a.w)
    w.configure(bg=BG)
    w.resizable(False,False)

    def close(*_):
        w.grab_release()
        w.withdraw()
        a.w.focus_set()

    def launch(fn):
        close()
        fn()

    def action(parent,label,fn):
        b=a.button(parent,label,lambda:launch(fn),False)
        b.config(padx=9,pady=6)
        b.pack(side='left',padx=(0,7))
        return b

    def group(title):
        box=tk.Frame(w,bg='white',padx=16,pady=10)
        box.pack(fill='x',padx=14,pady=(10,0))
        tk.Label(box,bg='white',fg=FG,text=title,font=(FONT,11,'bold')).pack(anchor='w')
        return box

    def line(parent):
        row=tk.Frame(parent,bg='white')
        row.pack(fill='x',pady=(7,0))
        return row

    w.protocol('WM_DELETE_WINDOW',close)
    w.bind('<Escape>',close)
    box=group('下载设置')
    bar=line(box)
    tips.note(tk.Label(bar,text=a.routing,fg=GREEN,bg='#e6f6ef',padx=7,pady=3),direct101.INFO if a.direct else tips.ROUTE).pack(side='left',padx=(0,18))
    tk.Label(bar,text='磁盘预留 GB',bg='white',fg=MUTED).pack(side='left')
    a.limit=ttk.Combobox(bar,width=6,textvariable=a.reserve,values=['0','10','20','30','50','100'],state='readonly')
    tips.note(a.limit,tips.RESERVE,'请先暂停队列或等待任务完成。')
    a.limit.pack(side='left',padx=(8,0))
    a.limit.bind('<<ComboboxSelected>>',lambda _:a.inspect())
    bar=line(box)
    a.keep=tk.Checkbutton(bar,text='下载和校验时防止自动睡眠',bg='white',fg=FG,variable=a.protect,activebackground='white')
    tips.note(a.keep,disabled='任务执行期间已锁定，请先暂停队列。')
    a.keep.pack(side='left')
    a.audit_btn=action(bar,'检测来源',a.sources)
    if a.direct:tips.note(a.audit_btn,lambda: '只匹配魔搭与内置清单，不访问 HF 官网，不下载权重。' if a.audit_btn.cget('text')=='检测来源' else None)
    tk.Label(box,wraplength=398,justify='left',text=direct101.INFO if a.direct else '魔搭优先直连。缺文件由 HF 补齐，中断后先重试，改用 HF 前询问。',fg=MUTED,bg='white',font=(FONT,9)).pack(anchor='w',pady=(6,0))
    tk.Checkbutton(box,text='启动时自动继续上次运行中的任务',variable=a.auto_resume,
                   command=a.change_auto_resume,bg='white',fg=FG,activebackground='white').pack(anchor='w',pady=(5,0))
    bar=line(group('查新与维护'))
    a.radar=action(bar,'自动查新',a.research)
    a.focusbutton=action(bar,'权重跟踪',a.spotlight)
    a.helper=action(bar,'维护助手',a.assistant)
    a.center=action(bar,'离线保障中心',a.offline)
    bar=line(group('本地记录与任务'))
    action(bar,'刷新本地记录',a.inspect)
    action(bar,'已取消',a.cancelled)
    a.update_btn=action(bar,'软件更新',a.updates.show)
    bottom=tk.Frame(w,bg=BG)
    bottom.pack(fill='x',padx=14,pady=10)
    tk.Label(bottom,text='鼠标停在按钮上可查看说明，灰色按钮也可以。',bg=BG,fg=MUTED,font=(FONT,9)).pack(side='left')
    a.button(bottom,'完成',close).pack(side='right')


def complete(owner,query=''):
    hidden=shelf.hidden_tags(owner.items,owner.choices)
    term=query.strip().casefold()
    return {tag:x for tag,x in owner.items.items()
            if tag not in hidden and tag!=owner.active_tag and x.root==owner.root
            and shelf.available(x)
            and term in (' '.join((tag,x.label,x.version))).casefold()}


def directories(x):
    folders=[engine.safe(x.root,rel) for rel in inventory.actual_folders(x)]
    folders=[p for p in folders if p.is_dir()]
    if not folders:raise engine.Invalid('未找到模型目录，请检查盘符，在设置中刷新本地记录。')
    return folders


def open_item(parent,x):
    try:
        paths=directories(x)
        if os.name=='nt':
            for p in paths:os.startfile(str(p))
        else:messagebox.showinfo('模型目录','\n'.join(map(str,paths)),parent=parent)
    except (OSError,ValueError,engine.Invalid) as exc:
        messagebox.showerror('无法打开模型目录',str(exc),parent=parent)

class Collection:
    def __init__(self,owner):
        self.owner=owner
        self.root=owner.root
        self.signature=None
        self.entries={}
        w=self.w=tk.Toplevel(owner.w)
        w.title('我的收藏  ·  '+str(self.root))
        w.transient(owner.w)
        w.configure(bg=BG)
        w.geometry('%dx%d'%(min(930,w.winfo_screenwidth()-50),min(590,w.winfo_screenheight()-100)))
        w.minsize(645,360)
        header=tk.Frame(w,bg='#123e41',padx=18,pady=13)
        header.pack(fill='x')
        tk.Label(header,text='我的收藏',font=(FONT,15,'bold'),fg='white',bg='#123e41').pack(side='left')
        self.stats=tk.Label(header,fg='#c3eee2',bg='#123e41')
        self.stats.pack(side='right')
        bar=tk.Frame(w,bg=BG,padx=16,pady=10)
        bar.pack(fill='x')
        tk.Label(bar,text='搜索',fg=MUTED,bg=BG).pack(side='left',padx=(0,6))
        self.query=tk.StringVar()
        search=ttk.Entry(bar,textvariable=self.query,width=19)
        search.pack(side='left')
        self.verify=owner.button(bar,'校验',self.check,False)
        self.open=owner.button(bar,'打开模型目录',self.folder)
        for b in (self.verify,self.open):b.pack(side='right',padx=(6,0))
        self.tip=tk.Label(w,fg=MUTED,bg=BG,anchor='w',padx=16,pady=10)
        self.tip.pack(side='bottom',fill='x')
        pane=tk.Frame(w,bg='white')
        pane.pack(fill='both',expand=True,padx=15)
        columns=[('name','收藏项目',350),('size','占用空间',108),('status','校验状态',118),('version','版本',116),('date','上次校验',130)]
        style=ttk.Style(w)
        style.configure('Saved.Treeview',font=(FONT,10),rowheight=max(35,int(w.winfo_fpixels('1i')*.34)))
        t=self.table=ttk.Treeview(pane,show='headings',columns=[k for k,_,_ in columns],selectmode='browse',style='Saved.Treeview')
        for k,title,width in columns:
            t.heading(k,text=title,anchor='w')
            t.column(k,width=width,minwidth=220 if k=='name' else width,stretch=k=='name',anchor='w')
        for tone in ('ok','local','check'):
            t.tag_configure(tone,background=queue95.COLORS[tone],foreground=FG)
        vs=ttk.Scrollbar(pane,command=t.yview)
        hs=ttk.Scrollbar(pane,orient='horizontal',command=t.xview)
        vs.pack(side='right',fill='y')
        hs.pack(side='bottom',fill='x')
        t.config(yscrollcommand=vs.set,xscrollcommand=hs.set)
        t.pack(fill='both',expand=True)
        self.empty=tk.Label(pane,bg='white',fg=MUTED,justify='center',pady=10)
        self.trace=self.query.trace_add('write',self.fill)
        t.bind('<Double-1>',lambda ev:self.folder() if t.identify_row(ev.y) else None)
        t.bind('<Return>',lambda _:self.folder())
        t.bind('<<TreeviewSelect>>',self.controls)
        w.protocol('WM_DELETE_WINDOW',self.close)
        w.bind('<Escape>',self.close)
        self.sync()
        search.focus_set()

    def close(self,*_):
        self.owner.saved_view=None
        self.query.trace_remove('write',self.trace)
        self.w.destroy()

    def sync(self):
        a=self.owner
        # A completed queue entry can replace a single value in-place.
        sig=(id(a.items),tuple((k,id(x),x.status) for k,x in a.items.items()),
             tuple(a.choices.items()),a.active_tag,a.scanning,a.warning,tuple(j.tag for j in a.lane.jobs))
        if sig!=self.signature:
            self.signature=sig
            self.fill()

    def fill(self,*_):
        a=self.owner
        old=self.table.selection()
        self.table.delete(*self.table.get_children())
        term=self.query.get().strip()
        self.entries={} if a.scanning or a.warning=='scan' else complete(a,term)
        for tag,x in self.entries.items():
            name=x.label.removeprefix('deepseek-ai/')
            values=(tag[:2]+'   '+name,size_text(x.present),x.status,x.version,x.meta.get('verified','')[:10] or '—')
            self.table.insert('','end',iid=tag,values=values,tags=(queue95.tone(x),))
        if self.entries:
            self.empty.place_forget()
            tag=old[0] if old and old[0] in self.entries else next(iter(self.entries))
            self.table.selection_set(tag)
            self.table.see(tag)
        else:
            msg=('正在读取本地记录…' if a.scanning else '读取失败，请重新选择保存位置。' if a.warning=='scan'
                 else '没有匹配的收藏，请尝试其他关键词。' if term else '当前目录暂无可显示的完整收藏。\n下载完成后会自动加入这里。')
            self.empty.config(text=msg)
            self.empty.place(relx=.5,rely=.5,anchor='center')
        self.stats.config(text='读取中…' if a.scanning else '读取失败' if a.warning=='scan' else ('匹配 ' if term else '')+'%d 项  ·  %s'%(len(self.entries),size_text(sum(x.present for x in self.entries.values()))))
        self.controls()

    def selected(self):
        sel=self.table.selection()
        return self.entries.get(sel[0]) if sel else None

    def controls(self,*_):
        a=self.owner
        x=self.selected()
        self.open.config(state='normal' if x else 'disabled')
        can_check=x and not a.scanning and not a.lane.position(x.tag) and len(a.lane.jobs)<queue95.MAX
        reason=('请先选中一个已下载的项目。' if not x else '正在读取本地记录。' if a.scanning else
                '此项已在队列中。' if a.lane.position(x.tag) else tips.WHY['队列已满'])
        tips.note(self.verify,disabled=reason)
        self.verify.config(state='normal' if can_check else 'disabled',text='排队校验' if a.lane.jobs else '校验')
        self.tip.config(text='双击打开模型目录。续传请回主列表，异常或隐藏项目请到首页右上角「管理」查看。')

    def folder(self):
        x=self.selected()
        if not x:return
        open_item(self.w,x)

    def check(self):
        a=self.owner
        x=self.selected()
        if not x or not x.record or a.scanning:return
        if complete(a).get(x.tag) is not x:
            self.fill()
            return
        self.close()
        a.begin(x.d['id']-1,x.d,x.record)


def source_choice(owner,rel,size,saved,reason,allow_hf):
    """No timer or default key may approve overseas traffic."""
    parent=owner.w
    w=tk.Toplevel(parent)
    w.title('魔搭下载遇到问题')
    w.configure(bg=BG)
    w.transient(parent)
    result='pause'
    def finish(action):
        nonlocal result
        result=action
        w.destroy()
    w.protocol('WM_DELETE_WINDOW',lambda:finish('pause'))
    w.bind('<Escape>',lambda _:finish('pause'))
    head=tk.Frame(w,bg='#123e41',padx=18,pady=12)
    head.pack(fill='x')
    tk.Label(head,text='魔搭下载遇到问题',font=(FONT,13,'bold'),fg='white',bg='#123e41').pack(anchor='w')
    box=tk.Frame(w,bg=BG,padx=18,pady=14)
    box.pack(fill='both',expand=True)
    def line(text,color=FG):
        tk.Label(box,text=text,fg=color,bg=BG,justify='left',wraplength=495,anchor='w').pack(fill='x',pady=(0,7))
    line(rel)
    if size is not None:
        line('文件大小 '+size_text(size)+'    已保存断点 '+size_text(saved)+'    剩余约 '+size_text(max(0,size-saved)),MUTED)
    line(reason,'#984419')
    line('可继续重试魔搭，或暂停队列保留进度。关闭窗口也会暂停。')
    if allow_hf:
        line('仅本文件可改用 HF，可能消耗代理流量。若不支持断点续传，可能需要重新传输整个文件。下一个文件仍优先魔搭。',MUTED)
    else:
        line('免代理下载不会切换到 HF。' if getattr(owner,'direct',False) else '当前清单没有可核实的 HF 地址。',MUTED)
    row=tk.Frame(box,bg=BG)
    row.pack(fill='x',pady=(5,0))
    retry=owner.button(row,'重试魔搭',lambda:finish('retry'))
    retry.pack(side='left')
    owner.button(row,'暂停队列',lambda:finish('pause'),False).pack(side='left',padx=8)
    if allow_hf:owner.button(row,'仅此文件用 HF',lambda:finish('hf'),False).pack(side='right')
    previous=parent.grab_current()
    try:
        w.update_idletasks()
        w.grab_set()
        retry.focus_set()
        parent.wait_window(w)
    finally:
        if w.winfo_exists():w.destroy()
        if previous and previous.winfo_exists():previous.grab_set()
    return result


def confirm_exit(owner):
    win=tk.Toplevel(owner.w)
    win.title('退出下载器')
    win.transient(owner.w)
    win.config(bg='white',padx=18,pady=14)
    win.resizable(False,False)
    accepted=False
    def finish(value=False):
        nonlocal accepted
        accepted=value
        win.destroy()
    win.protocol('WM_DELETE_WINDOW',finish)
    win.bind('<Escape>',lambda _:finish())
    tk.Label(win,text='当前队列有 %d 个任务'%len(owner.lane.jobs),bg='white',fg=FG,font=(FONT,12,'bold')).pack(anchor='w')
    detail='下次启动将尝试继续运行中的任务。' if owner.auto_resume.get() else '下次打开后点“继续队列”即可恢复。'
    tk.Label(win,text='退出时将暂停当前任务，保留下载进度和队列。\n'+detail,justify='left',fg=FG,bg='white').pack(anchor='w',pady=10)
    bar=tk.Frame(win,bg='white')
    bar.pack(fill='x')
    stay=owner.button(bar,'继续下载',finish,False)
    stay.pack(side='right')
    owner.button(bar,'保存并退出',lambda:finish(True)).pack(side='right',padx=8)
    stay.focus_set()
    win.grab_set()
    owner.w.wait_window(win)
    return accepted
