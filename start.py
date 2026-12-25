# SPDX-License-Identifier: GPL-3.0-only
from version import VERSION
import os,queue,threading,sys,shutil
from pathlib import Path
import tkinter as tk
import tips100 as tips
import direct101
import update_ui,catalog_ui
from software_update import CHANNEL
from tkinter import ttk,filedialog,messagebox
from engine import CAT,run,Stopped,Invalid,DEFAULT_RESERVE_GB,LOW_SPACE_BYTES
from monitor import Meter,awake_task,keep_awake,rate_text,size_text,duration
import time
import shelf,comfy
import model_updates as updates
import inventory as inv
import views96
import talk94
import queue95
import queue_store
import tasks91 as tasks
import sources91 as routes
import community
PRIORITY={'P0':'优先收藏','P1':'项目需要','P2':'按需储备','P3':'暂缓'}
def matches(d,choice,q):
    return shelf.Row(d.get('edition','%02d'%d['id']),d).matches(choice,q)

def ask_text(name,total,required,free,reserve=0):
    text=(name+'\n\n清单总量   %.2f GB\n已有文件及断点   %.2f GB（待核验）\n还需写入   %.2f GB\n当前可用   %.2f GB\n预计下载后剩余   %.2f GB'%
          (total/1e9,(total-required)/1e9,required/1e9,free/1e9,(free-required)/1e9))
    if free-required<reserve:
        text+='\n\n将先下载约 %.2f GB，到 %.0f GB 预留线自动暂停。可迁盘后续传。'%(max(0,free-reserve)/1e9,reserve/1e9)
    elif free-required<LOW_SPACE_BYTES:text+='\n\n余量偏少。建议先确认目标盘，或改选更大的盘。'
    return text+'\n\n继续下载到当前目录吗？'

BG='#f3f6f7'; FG='#17363b'; GREEN='#087161'; MUTED='#50676c'
FONT='Microsoft YaHei UI' if os.name=='nt' else 'Noto Sans CJK SC'
class Archive:
    def __init__(self,w,direct=False,queue_home=None):
        self.direct=direct
        self.routing=direct101.TITLE if direct else queue95.ROUTING
        self.w=w;w.title('AI Archive '+VERSION+'  ·  '+CHANNEL+'  ·  模型下载');w.configure(bg=BG)
        w.geometry('%dx%d'%(min(1090,w.winfo_screenwidth()-55),min(830,w.winfo_screenheight()-100)))
        w.minsize(760,500)
        self.tips=tips.Help(w)
        w.option_add('*Font',(FONT,10))
        self.meter=None;self.watch=0;self.closing=False;self.latest=''
        self.lane=queue95.Lane();self.checking=False
        self.queue_window=None;self.refresh_packages=None
        self.root=None;self.busy=None;self.events=queue.Queue();self.pause=threading.Event()
        self.cards=[];self.actions=[];self.status=[];self.query=tk.StringVar();self.filter=tk.StringVar(value='全部')
        top=tk.Frame(w,bg='#123e41',padx=20,pady=12);top.pack(fill='x')
        tk.Label(top,text='AI Archive   '+VERSION,font=(FONT,17,'bold'),fg='white',bg='#123e41').pack(side='left')
        self.checks=queue.Queue();self.scan_id=0;self.active_tag=None
        self.settings_button=self.button(top,'设置',self.open_settings,False)
        self.settings_button.pack(side='right')
        self.release_pending=None
        self.release_stop=threading.Event()
        self.saved_button=self.button(top,'我的收藏',self.collection)
        self.saved_button.pack(side='right',padx=7)
        self.hint=tk.Label(top,text='选择保存位置后自动巡检',fg='#b4e6d8',bg='#123e41',anchor='e')
        tips.note(self.hint,'齐全为本盘文件齐全的记录数。待办来自维护巡检，紧急是其中优先处理的项目。详情见设置中的维护助手。')
        self.hint.pack(side='right',fill='x',expand=True,padx=12)
        bar=tk.Frame(w,padx=18,pady=10,bg=BG);bar.pack(fill='x')
        self.pick=self.button(bar,'选择保存位置',self.choose);self.pick.pack(side='left')
        self.openbtn=self.button(bar,'打开目录',self.openfolder,False);self.openbtn.pack(side='right')
        self.sync_button=self.button(bar,'同步清单',lambda:self.public.sync())
        self.sync_button.pack(side='right',padx=6)
        self.version_button=self.button(bar,'全部检查更新',self.check_all,False)
        self.version_button.pack(side='right')
        self.discover_button=self.button(bar,'发现新模型',self.discover,False)
        self.discover_button.pack(side='right',padx=6)
        self.audit_btn=self.button(bar,'检测来源',self.sources,False)
        self.audit_btn.pack(side='right')
        if self.direct:tips.note(self.audit_btn,lambda: '只匹配魔搭与内置清单，不访问 HF 官网，不下载权重。' if self.audit_btn.cget('text')=='检测来源' else None)
        self.location=tk.Label(bar,text='选择外置盘或文件夹，自动建立 AI-Archive 目录',anchor='w',bg=BG,fg=FG)
        self.location.pack(side='left',padx=10,fill='x',expand=True)
        bar=tk.Frame(w,padx=18,pady=6,bg='white');bar.pack(fill='x')
        self.condition=tk.StringVar(value=shelf.ANY)
        tips.note(ttk.Combobox(bar,state='readonly',textvariable=self.filter,values=shelf.FILTERS,width=10),
            '按本盘状态筛选。未下载排除排队、断点和跟踪首发项。查新有变化仅显示上次查到的权重或配置等变化。').pack(side='left')
        options=shelf.groups(direct)+[k+' '+v for k,v in PRIORITY.items()]
        tips.note(ttk.Combobox(bar,state='readonly',textvariable=self.condition,values=options,width=12,height=len(options)),
            '可叠加状态和搜索。魔搭条件读取“主列表 → 检测来源”的本次结果。'+
            ('魔搭快照未与 HF 原版核对。' if direct else '魔搭大文件表示大文件全部匹配，其他文件可能需要 HF。')).pack(side='left',padx=(6,0))
        self.audit={};self.audit_q=queue.Queue();self.audit_stop=threading.Event()
        self.audit_running=False;self.audit_size=0;self.audit_id=0;self.cancel_tag=None
        self.reserve=tk.StringVar(value=str(DEFAULT_RESERVE_GB))
        self.queue_store=None;self.queue_folder=None
        self.auto_resume=tk.BooleanVar(value=False)
        self.restore_auto=False;self.restore_wait=False;self.exit_resume=False
        self.confirming_close=False;self.store_error=''
        if queue_home is not None:
            try:
                self.queue_store=queue_store.Store(queue_home)
                self.auto_resume.set(self.queue_store.state['auto'])
            except Exception as ex:self.store_error='无法读取本机队列，保留原文件。'+str(ex)
        self.updates=update_ui.Updates(self,queue_home)
        self.public=catalog_ui.Catalog(self,queue_home)
        views96.build_settings(self)
        self.updates.start()
        tk.Label(bar,text='搜索',bg='white',fg=MUTED).pack(side='left',padx=(16,5))
        search=ttk.Entry(bar,textvariable=self.query,width=15)
        tips.note(search,'搜索名称、编号或优先级。按 Esc 清空搜索并重置两栏筛选。')
        search.bind('<Escape>',self.clear_filters)
        search.pack(side='left')
        tips.note(tk.Label(bar,text=self.routing,bg='#e6f6ef',fg=GREEN,padx=7,pady=3),direct101.INFO if direct else tips.ROUTE).pack(side='right',padx=(6,0))
        self.count=tk.Label(bar,bg='white',fg=MUTED,anchor='e')
        self.count.pack(side='left',fill='x',expand=True)
        lower=tk.Frame(w,padx=18,pady=8,bg='white');lower.pack(side='bottom',fill='x')
        self.queuebar=tk.Frame(lower,bg='white');self.queuebar.pack(fill='x',pady=(0,5))
        line=tk.Frame(lower,bg='white');line.pack(fill='x')
        self.power=tk.Label(line,text='等待任务',font=(FONT,9),fg=MUTED,bg='white')
        self.power.pack(side='right')
        self.traffic=tk.Label(line,text='',font=(FONT,9),fg=GREEN,bg='white')
        self.traffic.pack(side='right',padx=8)
        self.route=tk.Label(line,text='免代理 · 魔搭优先，GitHub 工具直连，缺项会尝试第三方 HF-Mirror。' if direct else '魔搭优先。缺文件由 HF 补齐，传输中断会先重试，换源前请你确认。',font=(FONT,9),anchor='w',bg='white',fg=MUTED)
        self.route.pack(side='left',fill='x',expand=True)
        self.activity=lower=tk.Frame(lower,bg='white')
        cards=tk.Frame(lower,bg='white');cards.pack(fill='x',pady=(6,4))
        self.metrics=[]
        for i,(title,base) in enumerate([('实时速度','0 B/s'),('本次平均','—'),('预计剩余','—'),('还需下载','—'),('当前阶段','待机')]):
            cards.columnconfigure(i,weight=1,uniform='metric')
            bg='#e6f6ef' if i==0 else '#f2f6f7'
            frame=tk.Frame(cards,bg=bg,padx=8,pady=5)
            frame.grid(row=0,column=i,sticky='nsew',padx=(0,5 if i<4 else 0))
            tk.Label(frame,text=title,font=(FONT,9),anchor='w',fg=MUTED,bg=bg).pack(fill='x')
            label=tk.Label(frame,text=base,font=(FONT,13 if i<2 else 11,'bold'),fg=GREEN if i==0 else FG,bg=bg,anchor='w')
            label.pack(fill='both',expand=True);self.metrics.append(label)
        self.stop=self.button(lower,'暂停下载',self.cancel,False);self.stop.pack(side='right',padx=(12,0));self.stop.config(state='disabled')
        self.drop=self.button(lower,'取消下载',self.drop_active,False)
        tips.note(self.drop,disabled=lambda: '正在校验，可暂停队列。' if self.checking else '正在停止当前任务。' if self.busy is not None else tips.WHY['取消下载'])
        self.drop.pack(side='right',padx=(8,0));self.drop.config(state='disabled')
        self.info=tk.Label(lower,text='暂停、读取清单或本地校验时，实时网速显示为 0。',bg='white',fg=FG,anchor='w')
        self.info.pack(fill='x',pady=(0,4));self.progress=ttk.Progressbar(lower,maximum=100);self.progress.pack(fill='x')
        shell=tk.Frame(w,bg=BG);shell.pack(fill='both',expand=True,padx=16,pady=7)
        self.cv=tk.Canvas(shell,bg=BG,highlightthickness=0)
        sb=ttk.Scrollbar(shell,command=self.cv.yview);sb.pack(side='right',fill='y')
        self.cv.pack(side='left',fill='both',expand=True);self.cv.config(yscrollcommand=sb.set)
        body=tk.Frame(self.cv,bg=BG);win=self.cv.create_window((0,0),window=body,anchor='nw')
        body.bind('<Configure>',lambda e:self.cv.configure(scrollregion=self.cv.bbox('all')))
        self.cv.bind('<Configure>',lambda e:self.cv.itemconfig(win,width=e.width))
        w.bind('<MouseWheel>',lambda e:self.cv.yview_scroll(-1 if e.delta>0 else 1,'units'))
        self.talk_key='core'
        self.talk_choice=tk.StringVar(value=talk94.OPTIONS['core'][0])
        self.talk_observed=None
        self.body=body
        self.empty=tk.Label(body,bg=BG,fg=MUTED,wraplength=520,justify='center',pady=38)
        self.items={};self.choices={};self.live=None;self.scanning=False;self.warning=''
        self.rebuild()
        self.query.trace_add('write',self.refresh);self.filter.trace_add('write',self.refresh);self.condition.trace_add('write',self.refresh)
        w.protocol('WM_DELETE_WINDOW',self.close);w.after(120,self.pump)
        if self.store_error:self.route.config(text=self.store_error,fg='#98500f')
        elif self.queue_store:self.reopen_queue()
    def talk_item(self):
        x=self.items.get('20')
        if self.active_tag=='20' and self.live:return self.live
        current=talk94.profile(x.d) if x and x.rows else None
        signature=(current,x.record if x else '',bool(x and x.rows))
        if signature!=self.talk_observed:
            if current or self.talk_observed and self.talk_observed[0]:
                self.talk_key=current or 'core'
                self.audit.pop('20',None)
            self.talk_observed=signature
        available=talk94.choices(x)
        if self.talk_key not in available:self.talk_key=available[0]
        d=talk94.configure(CAT[19],self.talk_key)
        if current and current!=self.talk_key:d['extend94']=current
        return d
    def switch_talk(self,*_):
        key=talk94.CAPTIONS.get(self.talk_choice.get())
        if key==self.talk_key:return
        if not self.audit_running and not self.scanning and not self.lane.position("20") and key in talk94.choices(self.items.get('20')):
            self.talk_key=key;self.audit.pop('20',None)
            self.route.config(text='InfiniteTalk · '+talk94.OPTIONS[key][0]+'   切换方案后可重新检测来源。已保存文件会先校验再复用。')
        pos=self.cv.yview()[0]
        self.rebuild()
        self.w.update_idletasks()
        self.cv.yview_moveto(pos)
    def position(self,tag):
        if tag=='09':return next((i for i,j in enumerate(self.lane.jobs,1) if j.j==8),0)
        return self.lane.position(tag)
    def rebuild(self):
        self.draw_lane()
        self.version_button.config(text='取消检查' if self.release_pending else '全部检查更新')
        for btn in (self.discover_button,self.saved_button):
            btn.config(state='disabled' if self.release_pending else 'normal')
        for c in self.cards:c.destroy()
        self.cards=[];self.actions=[];self.status=[]
        self.rows=shelf.rows(self.items,self.choices,self.active_tag,self.live)
        # Additional editions can be queued before their first plan reaches disk.
        known={r.tag for r in self.rows}
        for job in self.lane.jobs:
            if job.tag not in known:
                self.rows.append(shelf.Row(job.tag,job.item,active=job.tag==self.active_tag))
        comfy.group(self.rows,self.items,self.lane.jobs,self.active_tag)
        catalog_ui.merge(self.rows,self.public.offers)
        locked=self.busy is not None or self.scanning
        for r in self.rows:
            if r.tag=='20':
                r.d=self.talk_item()
                if r.public:r.d=dict(r.d,p=r.public['priority'])
            if self.direct and r.d.get('checked') and r.x and not r.x.rows:r.d=CAT[r.d['id']-1]
            if self.position(r.tag) and r.d.get('focus93'):
                r.d=self.lane.jobs[self.position(r.tag)-1].item
            d=r.d
            pos=self.position(r.tag)
            tone='running' if r.active else 'pending' if pos else queue95.tone(r.x)
            bg=queue95.COLORS[tone]
            row=tk.Frame(self.body,bg=bg,padx=9,pady=8);self.cards.append(row)
            tk.Label(row,text='推荐' if r.offered else '另存' if r.extra else r.tag,bg=bg,fg=GREEN if r.extra else MUTED,width=4).pack(side='left')
            tk.Label(row,text=d['p'],font=(FONT,10,'bold'),bg=bg,fg={'P0':'#107657','P1':'#355aa1','P2':'#915b04','P3':'#675b7d'}[d['p']],width=3).pack(side='left')
            allowed=not r.hidden and r.action not in ('打开目录','查看问题','恢复显示') and (not d.get('waiting') or r.extra)
            caption=r.action or self.caption(d)
            callback=lambda x=r:self.act(x)
            picker=r.tag=='09' and not r.hidden
            if picker:caption='选择安装包'
            elif r.active:caption='自检中' if self.checking else '进行中'
            elif pos:
                caption='移出队列';callback=lambda k=self.lane.jobs[pos-1].tag:self.remove_waiting(k)
            elif len(self.lane.jobs)>=queue95.MAX and allowed:caption='队列已满'
            elif self.lane.jobs and allowed:caption='排队校验' if r.action=='校验' else '加入队列'
            btn=self.button(row,caption,callback,(not pos or r.active) and caption not in ('打开目录','查看问题'))
            if caption=='打开目录':tips.note(btn,tips.HINTS['打开模型目录'])
            if caption.startswith('下载 ') and d.get('id')==19:tips.note(btn,'从 GitHub 下载两个指定文件，可能使用代理流量。下载后自动校验。')
            if self.scanning or self.warning=='scan':tips.note(btn,disabled=self.scan_reason())
            elif not r.active and caption!='队列已满':tips.note(btn,disabled='请先暂停当前任务，或等队列处理完成。')
            btn.config(width=8,padx=6);btn.pack(side='right');self.actions.append(btn)
            if self.scanning or self.warning=='scan' or (not picker and (caption=='队列已满' or r.active or (self.busy is not None and not (allowed or pos or caption in ('打开目录','查看问题'))))):
                btn.config(state='disabled')
            if r.tag!='09' and tasks.eligible(r.x) and not r.active:
                btn=self.button(row,'取消',lambda x=r:self.drop_task(x.tag),False)
                tips.note(btn,'打开此任务的取消选项。可保留进度，或先预览能安全清理的文件。',self.scan_reason())
                btn.config(padx=7,fg='#994321');btn.pack(side='right',padx=(4,5))
                if locked or self.warning=='scan':btn.config(state='disabled')
            if not (r.extra and caption=='查看问题'):
                detail=self.button(row,'详情',lambda x=r:self.describe(x),False)
                detail.config(padx=7);detail.pack(side='right',padx=(3,5))
            if picker or (not r.hidden and not pos and shelf.may_hide(r.x)):
                hide=self.button(row,'隐藏',lambda x=r:self.visibility(x),False)
                hide.config(padx=6);hide.pack(side='right',padx=2)
                if locked or self.warning:hide.config(state='disabled')
                if picker:
                    reason=('请先选择保存位置。' if not self.root else
                            '请先处理队列中的安装包。' if pos else
                            '请先处理待续传、待认领或异常安装包。' if not shelf.may_hide_tag(self.items,'09') else '')
                    if reason:hide.config(state='disabled')
                    tips.note(hide,'在当前收藏盘隐藏 ComfyUI 及其安装包，文件和记录保留。可在「已隐藏」中恢复。',reason or self.scan_reason())
            if picker:
                saved=d.get('saved_bytes')
                amount=tk.Label(row,text=size_text(saved) if saved else comfy.size_range(),bg=bg,fg=FG,width=14)
                tips.note(amount,'已收藏的 ComfyUI 压缩包总大小。' if saved else '单个压缩包的大小范围，点「选择安装包」查看每包大小。')
                amount.pack(side='right')
            if picker or (r.checkable and not pos):
                if r.changed and r.update.get('ids'):
                    check=self.button(row,'查看新版',lambda x=r:self.view_update(x))
                else:
                    check=self.button(row,'检查更新',lambda x=r:self.check_release(x),False)
                if picker:tips.note(check,'对比 GitHub 最新正式版与内置的五个安装包，核对同名文件的 SHA-256，不下载文件。')
                check.config(padx=6);check.pack(side='right',padx=2)
                if pos or locked or self.release_pending or self.warning=='scan':check.config(state='disabled')
                if self.release_pending in ((self.root,r.tag),(self.root,'*')):self.actions[-1].config(state='disabled')
            elif r.tag!='09' and not pos and not r.hidden and not r.active and not community.tracked(d).get('repos'):
                fixed=tk.Label(row,text='固定文件',fg=MUTED,bg=bg,padx=6)
                fixed.pack(side='right',padx=2)
                tips.note(fixed,'此项按固定文件或工具包下载，没有可比对的仓库版本。可点「详情」查看原始发布页。')
            color='#ac4c1d' if r.x and r.x.issues else MUTED if r.state=='未下载' else GREEN
            status='跟踪首发' if d.get('waiting') and not r.extra else r.state
            if r.d.get('checked') and status=='未下载':status='可下载'
            if r.active and self.checking:status='自动校验'
            elif pos and not r.active:status='已暂停' if pos==1 else '队列第 %d'%pos
            state=tk.Label(row,text=status,bg=bg,fg=color,width=9);state.pack(side='right');self.status.append(state)
            if not picker:
                amount=(size_text(r.x.total) if r.x and r.x.rows and not d.get("extend94") else d['size']+' GB' if r.offered else '—' if r.extra or d.get('waiting') else d['size']+' GB')
                if r.tag=='09':amount=size_text(d['saved_bytes']) if d.get('saved_bytes') else comfy.size_range()
                tk.Label(row,text=amount,bg=bg,fg=FG,width=14,anchor='e').pack(side='right')
            if r.tag=='20':
                choices=talk94.choices(r.x)
                self.talk_choice.set(talk94.title(d))
                selector=ttk.Combobox(row,textvariable=self.talk_choice,width=13,values=[talk94.OPTIONS[k][0] for k in choices],
                    state='disabled' if pos or self.scanning or self.audit_running or len(choices)<2 or r.hidden or self.warning=='scan' or r.state=='记录异常' else 'readonly')
                reason=('任务已在队列中。' if pos else '请先停止来源检测。' if self.audit_running else
                        '请先恢复显示。' if r.hidden else '现有计划限制了可选方案，请先核对原记录。' if not self.scanning and self.warning!='scan' else self.scan_reason())
                tips.note(selector,'选择 InfiniteTalk 收藏范围。切换只改变计划，已有文件会先核对再复用。',reason)
                selector.pack(side='right',padx=3);selector.bind('<<ComboboxSelected>>',self.switch_talk)
            label=tk.Frame(row,bg=bg);label.pack(side='left',fill='x',expand=True,padx=7)
            name=r.name
            if r.extra and name.startswith('deepseek-ai/'):name=name.split('/',1)[1]
            tk.Label(label,text=name,anchor='w',font=(FONT,11,'bold'),fg=FG,bg=bg).pack(fill='x')
            sub=tk.Frame(label,bg=bg);sub.pack(fill='x')
            source=('补充 · 待核' if d.get('extend94') and not r.active and r.tag not in self.audit else routes.badge(r,self.audit))
            if self.direct and r.tag not in self.audit and not (r.x and r.x.record) and not r.active:
                source='直连待核' if r.offered else direct101.badge(d)
            tips.note(tk.Label(sub,text=source,padx=5,font=(FONT,9),fg=GREEN if '魔搭' in source and '待核' not in source else '#385977',bg='#e3f3ed' if '魔搭' in source and '待核' not in source else '#edf1f6'),'“已下”表示保存记录中的来源。“预检”是清单匹配结果。“待核”表示尚未确认可用，不能据此判断魔搭缺失。').pack(side='left')
            tk.Label(sub,text=r.subtitle,anchor='w',font=(FONT,9),fg=MUTED,bg=bg).pack(side='left',padx=5,fill='x',expand=True)
        self.refresh()
    def scan_reason(self):
        if self.scanning:return '正在读取本地记录，请稍候。'
        if self.warning=='scan':return '读取失败，请重新选盘或在设置中刷新本地记录。'
        return '请先暂停当前下载。'
    def describe(self,r,original=False):
        if not original and (r.public or r.linked):return self.public.details(r)
        if r.extra and r.x is None:return messagebox.showinfo('准备下载',r.name+'\n正在获取文件清单，写入计划后可查看明细。',parent=self.w)
        if r.extra:
            from dashboard import show_details
            return show_details(self.w,r.x)
        self.details(r.d)
    def visibility(self,r):
        if self.busy is not None or self.scanning:return
        if not self.root:return messagebox.showinfo('显示偏好','请先选择保存位置。')
        if not r.hidden and self.position(r.tag):return
        if not r.hidden and not messagebox.askyesno('隐藏项目',('ComfyUI Windows 及其全部安装包' if r.tag=='09' else r.name)+'\n\n仅在当前收藏目录隐藏。文件和下载记录全部保留，维护检查仍会运行。\n可在「已隐藏」中恢复。',parent=self.w,default='no'):return
        try:self.choices=shelf.change(self.root,self.items,r.tag,not r.hidden)
        except Exception as exc:return messagebox.showerror('未更改显示设置',str(exc),parent=self.w)
        if r.hidden:
            self.clear_filters();self.query.set(r.tag)
        self.rebuild()
        self.route.config(text=('已恢复显示   ' if r.hidden else '已隐藏，可在「已隐藏」恢复   ')+r.name)
    def act(self,r):
        if self.scanning or (r.active and r.tag!='09'):return
        if self.busy is not None and r.hidden:return
        if r.hidden:return self.visibility(r)
        if r.d.get('waiting') and not r.extra:return self.spotlight()
        if not self.root:
            if self.choose():self.route.config(text='请等待本地扫描完成，再点击所需项目。')
            return
        if r.tag=='09':return comfy.show(self)
        if r.extra and r.offered:return self.describe(r)
        if r.action=='打开目录':
            return views96.open_item(self.w,r.x)
        if r.action=='查看问题' or r.state=='记录异常':
            from dashboard import show_details
            return show_details(self.w,r.x)
        if r.action=='校验':
            if r.x and r.x.record:return self.begin(r.d['id']-1,r.x.d,r.x.record)
            return self.describe(r)
        if r.tag=='20':return self.begin(19,r.d)
        if r.extra:
            d=r.x.retry_item() if r.x else None
            if not d or d.get('edition')!=r.tag:return self.describe(r)
            return self.begin(d['id']-1,d)
        if r.d.get('community') and r.state=='未下载':
            detail=('\n版本 '+r.d['repos'][0][1][:8]+' · 仅下载指定的 %d 件'%len(r.d['keep_names']) if r.d.get('focus93') else '')
            if not messagebox.askyesno('确认收藏社区改版',r.name+detail+'   ·   约 '+r.d['size']+' GB\n'+r.d['repos'][0][0]+('\n只下载根目录主模型及配套文件。' if community.scoped(r.d) else '')+'\n'+community.EXPLAIN+'\n\n保存到 '+str(self.root)+'，继续下载吗？',parent=self.w,default='no'):return
        return self.begin(r.d['id']-1,r.d if r.d.get('checked') else None)
    def caption(self,d):
        if d.get('id')==20:return '下载整仓' if talk94.profile(d)=='full' else '下载 %d 件'%len(talk94.names(d))
        if d.get('waiting'):return '查看跟踪'
        if d.get('focus93'):return '下载 %d 件'%len(d['keep_names'])
        if community.scoped(d):return '下载主模型'
        return {1:'下载文件',5:'下载 4 件',9:'选择安装包',10:'下载 3 件',18:'下载两仓',19:'下载 2 件'}.get(d['id'],'下载整仓')
    def button(self,parent,text,func,primary=True):
        return tk.Button(parent,text=text,command=func,padx=11,pady=5,relief='flat',cursor='hand2',
            bg=GREEN if primary else '#dce9e7',fg='white' if primary else FG,activebackground='#bce7dc',activeforeground=FG,disabledforeground='#9dcac1')
    def clear_filters(self,event=None):
        self.condition.set(shelf.ANY);self.query.set('');self.filter.set('全部')
        return 'break'
    def hidden_view(self):
        self.condition.set(shelf.ANY);self.query.set('');self.filter.set('已隐藏')
    def no_match(self,choice,group):
        if self.scanning:return '正在读取本地记录…'
        if choice not in ('全部','队列中'):
            if not self.root:return '请先选择保存位置，按当前收藏盘的记录筛选。'
            if self.warning=='scan':return '本地记录读取失败，请在设置中刷新本地记录。'
        if group=='清单推荐' and not self.public.offers:
            return '本机暂无公共推荐。可点击「同步清单」，或选择「不限条件」浏览内置项目。'
        if group in shelf.SOURCES:
            if self.audit_running:return '正在检测来源，结果会陆续显示。'
            if not self.audit:return '请在「主列表 → 检测来源」中预检，再按魔搭来源筛选。'
            if len(self.audit)<self.audit_size:return '目前没有匹配项。预检尚未覆盖所有项目，可重新检测来源。'
        if group==shelf.ANY and not self.query.get().strip():
            if choice=='查新有变化':return '暂无权重或配置变化记录。可在主列表点击「全部检查更新」。'
            if choice=='队列中':return '队列为空。加入任务后，可在这里查看下载、暂停和等待中的项目。'
        return '暂无匹配项目。可调整筛选条件，或在搜索框中按 Esc 重置。'
    def refresh(self,*args):
        n=0;amount=0;covered=0
        choice=self.filter.get();query=self.query.get();group=self.condition.get()
        self.empty.pack_forget()
        pairs=list(zip(self.rows,self.cards))
        for r,row in pairs:row.pack_forget()
        if choice=='队列中':pairs.sort(key=lambda pair:self.position(pair[0].tag) or 99)
        for r,row in pairs:
            if r.hidden and query.strip() and r.matches('已隐藏',query,group=group,audit=self.audit):covered+=1
            if r.matches(choice,query,queued=bool(self.position(r.tag)),group=group,audit=self.audit):
                row.pack(fill='x',pady=2);n+=1;amount+=r.size
        text='%d 项  ·  约 %.2f GB'%(n,amount) if n else '暂无匹配项目'
        if covered and choice!='已隐藏':text+='  ·  隐藏 %d 项'%covered
        if self.scanning:text='正在读取本地记录…'
        self.count.config(text=text);self.cv.yview_moveto(0)
        if not n:
            self.empty.config(text=self.no_match(choice,group));self.empty.pack(fill='x')
            self.cv.configure(scrollregion=(0,0,0,0))
        else:self.cv.configure(scrollregion=self.cv.bbox('all'))
    def details(self,d):
        import webbrowser
        win=tk.Toplevel(self.w);win.title('收藏评估');win.configure(bg='white')
        def line(s,bold=False):
            tk.Label(win,text=s,bg='white',fg=FG if bold else MUTED,font=(FONT,12,'bold') if bold else (FONT,10),anchor='w',justify='left',wraplength=470).pack(padx=20,pady=7,fill='x')
        line('%02d  ·  %s'%(d['id'],community.badge(d)+d['name']),True)
        if community.badge(d):
            info=community.tracked(d)
            line('底座 '+info['base_model']+'  ·  发布者标注 '+info['license'])
            line(community.EXPLAIN)
            if d.get('focus93') and d.get('keep_names'):line('仅下载以下文件\n'+'\n'.join(d['keep_names']))
            if community.scoped(d):line('下载根目录的 Safetensors 权重和配套资料，跳过其他格式及子目录。')
        line(d['p']+' '+PRIORITY[d['p']]+'    /    '+d['category']+'    /    '+('跟踪中，容量待定' if d.get('waiting') else d['size']+' GB'))
        if d.get('extend94'):line('这是补充方案。已收藏的文件将先校验，原文件不会重复下载。',True)
        result=self.audit.get('%02d'%d['id'])
        if result:line('来源预检   '+result.label+'   '+result.detail,True)
        if d['id']==20:
            line('方案  '+talk94.title(d)+'    ·    实际大小以联网清单为准',True)
            if talk94.names(d):line('\n'.join(talk94.names(d)))
        line(d['note']);line(d['reason'])
        if self.direct:line('免代理启动。此项需要附带原始文件清单的版本。' if direct101.badge(d)=='需发布索引' else direct101.INFO)
        elif d.get('focus93'):line('来源自动匹配。优先使用与原版匹配的魔搭权重，缺少的分片和组件由 HF 补齐。')
        if d['id']==28 and not self.direct:line('魔搭候选为 zero12343 的第三方 BF16 仓。权重按固定原版 SHA-256 逐片核对，未匹配的文件从 HF 下载。')
        import inventory as inv
        x=self.items.get('%02d'%d['id'])
        if x and x.status!='记录异常':
            for folder in inv.actual_folders(x):line('位置  '+folder)
            if x.rows:line('本地记录  '+x.version+'   ·   '+x.status)
        else:
            for repo,rev,folder in d.get('repos',[]):line(folder+'   ·   '+rev[:10])
        if d.get('files'):line('选定文件\n'+'\n'.join(x[0].split('/')[-1] for x in d['files']))
        bar=tk.Frame(win,bg='white');bar.pack(fill='x',padx=18,pady=15)
        if x and x.rows and x.status!='记录异常' and self.busy is None and not d.get('extend94'):
            origin=self.root
            def recheck():
                if origin!=self.root or self.busy is not None or self.scanning:
                    return messagebox.showinfo('暂不可用','请重新选择当前目录中的项目。',parent=win)
                if messagebox.askyesno('核对并补齐',d['name']+'\n将联网获取原清单，读取本地文件并下载缺失内容。继续吗？',default='no',parent=win):
                    win.destroy();self.begin(d['id']-1,x.d if d['id']==20 or x.d.get('checked') else None)
            self.button(bar,'核对并补齐',recheck).pack(side='left',padx=4)
        self.button(bar,'原始仓库',lambda:webbrowser.open(d['source']),False).pack(side='left',padx=3)
        for i,repo in enumerate(routes.candidates(d)):
            self.button(bar,'魔搭候选 '+str(i+1),lambda r=repo:webbrowser.open('https://modelscope.cn/models/'+r),False).pack(side='left',padx=3)
        self.button(bar,'关闭',win.destroy).pack(side='right')
    def save_queue(self,running=False):
        if not self.queue_store:return not self.store_error
        if self.queue_folder is None:return True
        try:
            self.queue_store.save(self.queue_folder,self.lane.jobs,self.direct,running)
            self.store_error=''
            return True
        except Exception as ex:
            self.store_error='未能保存本机队列。'+str(ex)
            self.route.config(text=self.store_error,fg='#98500f')
            return False

    def change_auto_resume(self):
        if not self.queue_store:self.auto_resume.set(False);return
        try:self.queue_store.toggle(self.auto_resume.get())
        except Exception as ex:
            self.auto_resume.set(self.queue_store.state['auto'])
            messagebox.showerror('未保存设置',str(ex),parent=self.settings)

    def reopen_queue(self):
        saved=self.queue_store.last()
        if not saved:return
        try:
            folder=tuple(saved['folder'])
            path=Path(folder[0])
            if not path.is_absolute() or path.name.lower()!='ai-archive' or path.is_symlink() or queue95.disk(path)!=folder:
                raise Invalid('原收藏盘或路径不匹配。')
            free=shutil.disk_usage(path).free
        except (ValueError,OSError,Invalid):
            self.route.config(text='原队列已保留。请接入原收藏盘，再点“选择保存位置”选择原目录。',fg='#98500f')
            self.location.config(text='等待原收藏盘  ·  '+saved['folder'][0])
            return
        self.root=path;self.checked_at=-100
        self.location.config(text='可用 %.1f GB   ·   %s'%(free/1e9,path))
        self.restore_queue(startup=True)
        self.inspect()

    def restore_queue(self,startup=False):
        self.restore_wait=self.restore_auto=False
        if not self.queue_store:return
        try:
            self.queue_folder=queue95.disk(self.root)
            self.lane,auto=self.queue_store.restore(self.queue_folder,self.direct,startup)
        except Exception as ex:
            self.queue_folder=None
            self.route.config(text='旧队列无法安全恢复，请从主列表重新加入。'+str(ex),fg='#98500f')
            return
        if not self.lane.jobs:return
        for job in self.lane.jobs:
            if job.tag=='20':self.talk_key=talk94.profile(job.item)
        self.restore_wait=True
        self.restore_auto=auto
        self.route.config(text='已恢复 %d 项，正在核对原收藏盘和任务记录。'%len(self.lane.jobs),fg=GREEN)

    def queue_ready(self):
        if not self.restore_wait:return
        self.restore_wait=False
        auto=self.restore_auto and not self.warning
        self.restore_auto=False
        if not self.lane.jobs or self.closing:return
        for job in self.lane.jobs:
            x=self.items.get(job.tag)
            if job.j==8 and not job.gpu:
                job.gpu=comfy.label_of(x) or (next(iter(job.item['gpu'])) if job.tag!='09' else '')
            if x and x.record and not job.record and not job.item.get('extend94') and x.status in ('齐全待校验','校验通过','本地一致'):
                # A shutdown after the file record was committed needs only a local check.
                job.record=x.record
            if ((x and x.status in ('记录异常','文件异常','校验异常')) or
                (job.record and (not x or x.record!=job.record)) or job.item['id']==0):
                auto=False
        saved=self.save_queue()
        if auto and saved:
            self.resume_lane()
        elif saved:
            self.route.config(text='已恢复 %d 项。请核对网络和磁盘后点“继续队列”。'%len(self.lane.jobs),fg=GREEN)

    def choose(self):
        if self.lane.jobs:
            messagebox.showinfo('队列已绑定保存位置','请先完成或移出队列中的任务，再切换保存位置。');return False
        val=filedialog.askdirectory(title='选择外置盘或已有 AI-Archive 文件夹',mustexist=True)
        if not val:return False
        try:
            root=Path(val).resolve()
            if root.name.lower()!='ai-archive':root=root/'AI-Archive'
            if root.is_symlink():raise ValueError('请使用普通文件夹')
            app_home=Path(sys.executable if getattr(sys,'frozen',False) else __file__).resolve().parent
            if root.resolve()==app_home or app_home in root.resolve().parents or (root/'catalog.json').is_file() and (root/'start.py').is_file():
                raise ValueError('请选择程序目录以外的位置保存模型，避免把收藏文件提交到代码仓库。')
            root.mkdir(exist_ok=True)
            free=shutil.disk_usage(root).free
        except Exception as e:messagebox.showerror('保存位置不可用',str(e));return False
        if self.root and self.root!=root:
            self.reset_sources()
        if self.root!=root:
            self.meter=None;self.progress['value']=0;self.route.config(text='免代理下载 · 魔搭中断先重试，未匹配文件可尝试第三方 HF-Mirror。' if self.direct else '魔搭中断会先自动重试，仍失败时由你决定是否改用 HF。下载完成后自动校验。',fg=MUTED)
            for label,val in zip(self.metrics,['0 B/s','—','—','—','待机']):label.config(text=val)
            if self.root is not None:self.talk_key='core';self.talk_observed=None
            self.items={};self.choices={};self.warning='';self.live=None
            if self.root is not None:self.clear_filters()
        self.root=root;self.checked_at=-100;self.location.config(text='可用 %.1f GB   ·   %s'%(free/1e9,root))
        self.restore_queue()
        self.inspect();return True
    def badge(self,r):
        if hasattr(self,'center'):
            self.center.config(text='离线保障中心'+(' · '+str(r['off_count']) if r.get('off_count') else ''))
        active=[t for t in r['tasks'] if not t.later]
        red=sum(t.level==0 for t in active)
        self.hint.config(text='齐全 %d  /  待办 %d  /  紧急 %d'%(r['ready'],len(active),red),fg='#ffd0a2' if red else '#b4e6d8')
    def sync_releases(self,tracked):
        import track93
        if self.direct or self.scanning or self.busy is not None:return
        eligible={k:x for k,x in self.items.items() if not self.lane.position(k)}
        changed=track93.apply(eligible,tracked.get('rows',{}))
        if changed:
            self.reset_sources()
            self.rebuild()
            self.route.config(text='已更新主列表  '+'、'.join(changed)+'  ·  点击对应下载按钮后才会下载。',fg=GREEN)

    def locate_model(self,tag):
        self.clear_filters()
        if tag in shelf.hidden_tags(self.items,self.choices,self.active_tag):self.hidden_view()
        self.query.set('09' if tag.startswith('09-v') else tag)
        self.refresh()

    def inspect(self):
        if not self.root:return
        import maintenance as m
        self.scan_id+=1
        key=self.scan_id;root=self.root;floor=int(self.reserve.get())*10**9;tag=self.active_tag
        self.hint.config(text='本地巡检中…')
        self.scanning=True
        self.rebuild()
        @awake_task
        def check():
            try:
                _,items,report=m.inspect(root,floor,busy=tag)
                try:
                    import vault9
                    plans=vault9.plan(root,items)
                    report['off_count']=len({k for a in plans['models'].values() for k in a['missing']})
                except Exception:report['off_count']='需检查'
                try:choices=shelf.load(root);warning=''
                except Exception:choices={};warning='prefs'
                self.checks.put((key,(items,report,choices,warning)))
            except Exception:self.checks.put((key,None))
        threading.Thread(target=check,daemon=True).start()
    def offline(self):
        if self.busy is not None:
            messagebox.showinfo('离线保障中心','请先暂停当前下载或等它完成。');return
        if self.root is None and not self.choose():return
        from offline_ui import Center
        Center(self)
    def spotlight(self):
        if self.busy is not None or self.scanning:return messagebox.showinfo('权重跟踪','请先等扫描完成或暂停下载。')
        if self.root is None:
            if self.choose():self.route.config(text='本地扫描结束后请再次点击「权重跟踪」。')
            return
        from watch_ui import Review
        dialog=Review(self)
        dialog.book.select(dialog.focuspage)
    def research(self):
        if self.root is None and not self.choose():return
        from watch_ui import Review
        Review(self)
    def assistant(self):
        if self.root is None and not self.choose():return
        from assistant_ui import Assistant
        Assistant(self)
    def openfolder(self):
        if self.root is None and not self.choose():return
        try:
            if os.name=='nt':os.startfile(str(self.root))
            else:messagebox.showinfo('保存位置',str(self.root))
        except OSError as ex:messagebox.showerror('目录不可用',str(ex))
    def open_settings(self):
        self.settings.deiconify()
        self.settings.update_idletasks()
        self.settings.lift()
        self.settings.focus_set()
        self.settings.grab_set()
    def collection(self):
        if self.root is None and not self.choose():return
        from dashboard import Dashboard
        return Dashboard(self)

    def discover(self):
        if self.root is None and not self.choose():return
        from watch_ui import Review
        dialog=Review(self)
        try:dialog.manual(discover_only=True)
        except Exception as ex:dialog.error(ex)

    def view_update(self,r):
        if self.release_pending or not r.changed:return
        u=r.update
        try:
            d=inv.edition(inv.base_model(r.d),u['ids'])
            info=updates.summary(u)
            available=not self.direct or all(direct101.index(spec) for spec in d['repos'])
        except (Invalid,KeyError,TypeError,ValueError,IndexError,OSError):
            return self.check_release(r)
        existing=d['edition'] in self.items or self.lane.position(d['edition'])
        box=tk.Toplevel(self.w)
        box.title('查看新版');box.transient(self.w)
        def go(callback):
            box.destroy()
            callback()
        text='保留原收藏，另存到 Versions 目录。' if available else '免代理版尚无此提交的可信清单，请先同步清单或使用 All 版。'
        if existing:text='此版本已在主列表或队列中，无需重复下载。'
        tk.Label(box,text=r.name+'\n\n'+info+'\n\n'+text,justify='left',wraplength=505,padx=20,pady=20).pack()
        bar=tk.Frame(box,padx=16,pady=12);bar.pack(fill='x')
        self.button(bar,'关闭',box.destroy,False).pack(side='right')
        self.button(bar,'检查更新',lambda:go(lambda:self.check_release(r)),False).pack(side='left')
        def download():
            if self.items.get(r.tag) is not r.x or r.x.update!=u or self.position(r.tag):return
            self.begin(d['id']-1,d)
        if existing:self.button(bar,'定位版本',lambda:go(lambda:self.locate_model(d['edition']))).pack(side='right',padx=6)
        elif available:self.button(bar,'下载新版',lambda:go(download)).pack(side='right',padx=6)
        box.grab_set()

    def check_all(self):
        if self.release_pending:
            self.release_stop.set()
            self.route.config(text='正在取消检查…')
            return
        self.check_release(None)

    def check_release(self,r):
        if self.release_pending:return
        if self.scanning or self.busy is not None or self.warning=='scan':
            return messagebox.showinfo('检查更新','请先暂停下载，确认本地目录扫描成功后再检查。',parent=self.w)
        if r and r.tag=='09':
            if r.hidden or self.position('09'):return
            return self.start_release_check(r,[])
        if not self.root:
            if self.choose():self.route.config(text='本地扫描完成后请再点检查更新。')
            return
        targets=[x for x in self.rows if x.x and x.checkable and not self.lane.position(x.tag)
                 and (r is None or x.tag==r.tag)]
        if not targets:return messagebox.showinfo('检查更新','没有可比对的仓库。固定文件、隐藏、排队或未完成项将跳过。',parent=self.w)
        if r is None or self.direct:
            prompt=('检查 %d 项，含已收藏和未下载的仓库，不受筛选影响。跳过隐藏、排队、未完成和固定文件项。'%len(targets)
                    if r is None else '检查 '+r.name)
            if not messagebox.askyesno('检查更新',prompt+'\n将访问魔搭和 HF 公开元数据，可能使用代理流量。不下载权重，不调用 Codex。继续吗？',parent=self.w,default='no'):return
        self.start_release_check(r,targets)

    def start_release_check(self,r,targets):
        root=self.root
        key=self.release_pending=(root,r.tag if r else '*')
        packages=key[1]=='09'
        self.check_targets={x.tag:(x.x,x.scope,inv.stamp(x.x.rows)) for x in targets}
        ev=self.release_stop=threading.Event()
        self.route.config(text='正在核对 ComfyUI 的 GitHub 正式版和安装包…' if packages else '正在核对仓库版本、分片和来源，不下载模型。')
        self.rebuild()
        def work():
            try:
                with keep_awake(True,lambda _:None):
                    if packages:
                        result=comfy.update_report(self.direct)
                    else:
                        result=updates.inspect_rows(root,targets,self.direct,ev,
                            lambda text:self.events.put(('release_progress',key,text)))
            except Stopped:result='检查已取消。'
            except Exception as exc:result=str(exc) or type(exc).__name__
            self.events.put(('release',key,result))
        threading.Thread(target=work,daemon=True).start()

    def finish_release(self,key,result):
        if self.release_pending!=key:return
        self.release_pending=None
        root,tag=key
        self.rebuild()
        if self.closing or root!=self.root:return
        if self.release_stop.is_set():
            self.route.config(text='检查已取消。')
            return
        if tag=='09':
            if self.busy is None:self.route.config(text='ComfyUI  ·  '+result.splitlines()[0])
            return messagebox.showinfo('ComfyUI 更新',result,parent=self.w)
        if isinstance(result,str):return messagebox.showinfo('检查更新',result,parent=self.w)
        if self.busy is not None or self.scanning:
            self.checked_at=-100
            return
        changes,tracked,errors=result
        current={r.tag:r for r in self.rows}
        notes=[];changed=[]
        for k in list(changes)+list(tracked):
            r=current.get(k)
            item,scope,stamp=self.check_targets[k]
            if (not r or r.x is not item or not r.checkable or r.scope!=scope
                    or self.lane.position(k) or inv.stamp(item.rows)!=stamp):
                errors.append(k+' 状态已变化，跳过。')
                tracked.pop(k,None)
                continue
            if k in tracked:
                t=tracked[k]
                checked=t['release']['rev']
                note='%s · %s · %.2f GB · %s'%(k,checked[:8],t['size']/1e9,t['source'])
                if item.d['repos'][0][1]!=checked:changed.append(k+' 下载选项已更新')
            else:
                u=changes[k]
                try:item.save(update=u,baseline=stamp)
                except (OSError,Invalid):
                    errors.append(k+' 未能保存检查结果。')
                    continue
                note=k+'  '+updates.summary(u)
                if r.changed:changed.append(k+' '+u['status'])
            notes.append(note)
        if tracked:self.sync_releases({'rows':tracked})
        self.rebuild()
        if tag!='*' and notes:
            if tag in tracked:
                self.locate_model(tag)
                self.route.config(text=notes[0]+' · 请在主列表确认下载。',fg=GREEN)
                return
            if changed:return self.view_update(current[tag])
            text=notes[0]
        else:
            text='已核对 %d 项，变化 %d 项，未完成 %d 项。'%(len(notes),len(changed),len(errors))
            if changed:text+='\n'+'、'.join(changed)+'\n需要另存的版本可筛选「查新有变化」，点击「查看新版」。'
        if errors:text+='\n'+'\n'.join(errors[:8])+('\n其余 %d 项未完成。'%(len(errors)-8) if len(errors)>8 else '')
        self.route.config(text=text.splitlines()[0],fg=GREEN if not errors else '#98500f')
        messagebox.showinfo('检查更新',text,parent=self.w)

    def draw_lane(self):
        for c in self.queuebar.winfo_children():c.destroy()
        jobs=self.lane.jobs
        if self.queue_window is not None:self.refresh_queue_window()
        if self.refresh_packages:self.refresh_packages()
        if jobs:self.activity.pack(fill='x')
        else:self.activity.pack_forget()
        running=self.busy is not None
        self.pick.config(state='disabled' if jobs else 'normal')
        tk.Label(self.queuebar,text=('队列 %d 项  ·  上限 %d 项'%(len(jobs),queue95.MAX) if jobs else '队列为空  ·  最多 %d 项'%queue95.MAX),bg='white',fg=FG,font=(FONT,10,'bold')).pack(side='left',padx=(0,10))
        if not jobs:
            tk.Label(self.queuebar,text='依次下载并自动校验    ·    绿色 已校验    ·    浅黄 待校验    ·    浅紫 排队',bg='white',fg=MUTED,anchor='w').pack(side='left')
            return
        if not running:
            b=self.button(self.queuebar,'继续队列',self.resume_lane)
            tips.note(b,disabled=self.scan_reason())
            b.config(pady=4,state='disabled' if self.scanning or self.warning=='scan' else 'normal');b.pack(side='right',padx=(5,0))
        else:
            tk.Label(self.queuebar,text='校验后继续' if not self.pause.is_set() else '暂停中',fg=GREEN,bg='white').pack(side='right',padx=6)
        self.button(self.queuebar,'查看队列',self.show_queue,False).pack(side='right',padx=4)
        parent=tk.Frame(self.queuebar,bg='white');parent.pack(side='left',fill='x',expand=True)
        for i,job in enumerate(jobs[:2]):
            active=i==0 and running
            shade=queue95.COLORS['running' if active else 'pending']
            frame=tk.Frame(parent,bg=shade)
            parent.columnconfigure(i,weight=1,uniform='q');frame.grid(row=0,column=i,sticky='ew',padx=3)
            phase=('校验' if self.checking else '下载') if active else ('暂停' if not running and i==0 else '下一项')
            if not active:
                tk.Button(frame,text='移出',fg='#594F80',bg=shade,relief='flat',font=(FONT,9),cursor='hand2',
                          command=lambda tag=job.tag:self.remove_waiting(tag)).pack(side='right')
            line=phase+'   '+job.tag[:2]+'  '+job.title.replace('ComfyUI Windows · ','')
            summary=tk.Label(frame,text=line,anchor='w',width=1,pady=5,padx=6,font=(FONT,9,'bold'),bg=shade,fg=FG)
            tips.note(summary,job.title)
            summary.pack(side='left',fill='x',expand=True)

    def show_queue(self):
        if self.queue_window is not None:
            self.queue_window.lift()
            return
        w=self.queue_window=tk.Toplevel(self.w)
        w.title('下载队列')
        w.transient(self.w)
        w.config(bg='white',padx=14,pady=10)
        def close(*_):
            self.queue_window=None
            w.destroy()
        w.protocol('WM_DELETE_WINDOW',close)
        w.bind('<Escape>',close)
        self.refresh_queue_window()

    def refresh_queue_window(self):
        w=self.queue_window
        for widget in w.winfo_children():widget.destroy()
        jobs=self.lane.jobs
        tk.Label(w,text='下载队列   %d / %d    ·    逐项下载，校验通过后继续'%(len(jobs),queue95.MAX),
                 anchor='w',fg=FG,bg='white',font=(FONT,11,'bold')).pack(fill='x',pady=4)
        for i,job in enumerate(jobs,1):
            current=i==1 and self.busy is not None
            bg=queue95.COLORS['running'] if current else ('#f2f6f7' if i%2 else 'white')
            row=tk.Frame(w,bg=bg,padx=6,pady=2)
            row.pack(fill='x')
            stage=('校验中' if self.checking else '下载中') if current else ('已暂停' if i==1 else '等待')
            tk.Label(row,text='%02d   %s'%(i,stage),anchor='w',width=11,fg=GREEN,bg=bg).pack(side='left')
            if not current:
                b=self.button(row,'移出',lambda t=job.tag:self.remove_waiting(t),False)
                b.config(pady=2,state='disabled' if self.scanning or self.closing else 'normal')
                b.pack(side='right')
            label=tk.Label(row,text=job.title,bg=bg,fg=FG,anchor='w',width=48,pady=4)
            tips.note(label,job.title)
            label.pack(side='left',fill='x',expand=True)
        tk.Label(w,text='移出只取消排队，保留文件和断点。' if jobs else '队列为空。',
                 fg=MUTED,bg='white',anchor='w').pack(fill='x',pady=6)

    def redraw_lane(self):
        old=self.cv.yview()
        self.rebuild()
        if old and len(old)==2:
            self.w.update_idletasks();self.cv.yview_moveto(old[0])
    def remove_waiting(self,tag):
        if self.closing or tag==self.active_tag:return
        pos=self.lane.position(tag)
        if not pos or self.scanning:return
        job=self.lane.remove(tag)
        if not self.save_queue():
            self.lane.jobs.insert(pos-1,job)
            return messagebox.showerror('未移出队列',self.store_error,parent=self.w)
        self.route.config(text='已移出 '+job.title+' · 未删除任何文件、断点或收藏记录。',fg=MUTED)
        self.redraw_lane()

    def enqueue(self,jobs):
        if self.closing or self.scanning or self.warning=='scan':return False
        first=len(self.lane.jobs)
        try:
            self.lane.add_many(jobs)
        except Invalid as ex:
            messagebox.showinfo('无法加入队列',str(ex),parent=self.w)
            return False
        if self.queue_store and self.queue_folder is None:self.queue_folder=jobs[0].folder
        if not self.save_queue():
            del self.lane.jobs[first:]
            messagebox.showerror('未加入队列',self.store_error,parent=self.w)
            return False
        if not first:self.start_next()
        else:
            msg=('已加入第 %d 位  ·  '%(first+1)+jobs[0].title if len(jobs)==1 else '已加入 %d 个安装包，排在第 %d 至 %d 位。'%(len(jobs),first+1,len(self.lane.jobs)))
            self.route.config(text=msg,fg=GREEN)
            self.redraw_lane()
        return True

    def begin(self,j,override=None,verify_record='',gpu_choice=''):
        if self.closing:return
        if j==19 and not override:override=self.talk_item()
        d=override or CAT[j];gpu=gpu_choice
        if 'gpu' in d and not verify_record and gpu not in d['gpu']:
            return messagebox.showinfo('选择安装包','请先在本行选择目标电脑的显卡类型。')
        if self.root is None and not self.choose():return
        if self.warning=='scan':return messagebox.showerror('暂不可用','请刷新并确认本地收藏记录。')
        try:
            job=queue95.Job(j,d,gpu,queue95.disk(self.root),verify_record)
            if self.lane.position(job.tag):raise Invalid('该任务已在队列中。')
            if len(self.lane.jobs)>=queue95.MAX:raise Invalid('队列已满，最多 %d 项，含当前任务。'%queue95.MAX)
            # Request confirmation for large or separately versioned jobs now, while the user is here.
            # Still prompt at execution if the estimate is exceeded or reserve would be tight.
            if self.lane.jobs and not verify_record and (d.get('focus93') or d['id'] in (11,20) or d.get('edition')):
                item=self.items.get(job.tag)
                estimate=item.total/1e9 if item and item.rows and not d.get('extend94') else float(d.get('size','0').split('–')[-1])
                if estimate>0:
                    import math
                    cap=math.ceil(estimate*1.02*10)/10
                    message=job.title+'\n'+d.get('note','')+'\n'+str(self.root)+'\n'+self.routing+' · 约 %.2f GB'%estimate
                    if d['id']==20:message+='\n所选方案不含外部底座和音频编码器。'
                    message+='\n\n确认加入队列？清单不超过 %.1f GB 且空间充足时，轮到此项自动开始。超出时再次询问。'%cap
                    if not messagebox.askyesno('确认排队',message,parent=self.w,default='no'):return
                    job.approved=int(cap*1e9)
        except (Invalid,OSError,ValueError) as ex:
            return messagebox.showinfo('无法加入队列',str(ex),parent=self.w)
        return self.enqueue([job])
    def resume_lane(self):
        if self.closing or self.busy is not None or not self.lane.jobs or self.scanning:return
        if self.warning=='scan':return messagebox.showerror('队列已暂停','请先检查保存位置并刷新。')
        # Restored checkpoints never carry forward a traffic approval. Confirm the set once.
        packages=[j for j in self.lane.jobs if j.j==8 and not j.record and not j.approved]
        if len(packages)>1:
            body='、'.join(j.gpu for j in packages)+'\n\n将按顺序核对和补齐这 %d 个 ComfyUI 安装包，缺失文件从 GitHub 下载。每包超过 3 GB 或空间不足时再次询问。'%len(packages)
            if not messagebox.askyesno('继续安装包队列',body,parent=self.w,default='no'):return
            for j in packages:j.approved=comfy.PACKAGE_LIMIT
        self.start_next()
    def start_next(self):
        if self.busy is not None or not self.lane.jobs or self.closing:return
        job=self.lane.jobs[0];d=job.item;j=job.j;root=self.root
        mode='direct' if self.direct else 'auto'
        if self.audit_running:self.audit_stop.set()
        self.cancel_tag=None;self.checking=bool(job.record)
        self.drop.config(state='disabled' if self.checking else 'normal')
        self.route.config(text=self.routing+' · '+job.title+' · 校验完成后自动继续',fg=MUTED)
        self.limit.config(state='disabled')
        self.floor=floor=int(self.reserve.get())*10**9
        self.alternate=bool(d.get('edition')) and j!=8
        self.meter=meter=Meter()
        self.latest=job.title+' · '+self.routing;self.power.config(text='准备中',fg=MUTED)
        if job.tag=='20':self.talk_key=talk94.profile(d)
        self.busy=j;self.pause=ev=threading.Event()
        self.active_tag=job.tag
        self.scan_id+=1;self.scanning=False
        self.live=d
        self.redraw_lane()
        self.stop.config(state='normal',text='暂停队列')
        self.progress['value']=0;self.info.config(text='准备 '+job.title)
        def confirm(total,required,free):
            if job.accepted(total,required,free,floor):return True
            reply=queue.Queue()
            meter.phase('等待确认')
            self.events.put(('confirm',reply,(total,required,free)))
            while not ev.is_set():
                try:return reply.get(timeout=.15)
                except queue.Empty:pass
            return False
        def decide(rel,size,saved,reason,allow_hf):
            reply=queue.Queue()
            meter.phase('等待选择','魔搭')
            self.events.put(('choose_source',reply,(ev,rel,size,saved,reason,allow_hf)))
            while not ev.is_set():
                try:return reply.get(timeout=.15)
                except queue.Empty:pass
            return 'pause'
        def work():
            try:
                with keep_awake(True,lambda t:self.events.put(('power',0,t))):
                    entry,result=queue95.execute(job,root,mode,ev,self.events.put,meter,confirm,floor,run,on_source=decide)
                meter.finish(entry.status);self.events.put(('done',entry,result))
            except Stopped as ex:
                meter.finish('已暂停');self.events.put(('pause',0,str(ex) or ('校验暂停，继续时仅重新校验。' if job.record else '已暂停，下载进度保留。')))
            except Exception as ex:
                meter.finish('校验未通过' if job.record else '未完成');self.events.put(('error',0,str(ex) or type(ex).__name__))
        threading.Thread(target=work,daemon=True).start()
    def cancel(self):
        if self.busy is None:return
        self.pause.set();self.stop.config(state='disabled');self.drop.config(state='disabled')
        self.info.config(text='正在暂停，等待当前读写完成…')
    def handle_result(self,mode,entry,msg):
        job=self.lane.jobs[0];cancelling=self.cancel_tag;self.cancel_tag=None
        paused=self.pause.is_set()
        self.drop.config(state='disabled');self.stop.config(state='disabled')
        self.active_tag=None;self.live=None;self.busy=None;self.checking=False
        self.limit.config(state='readonly')
        self.info.config(text=msg if mode=='done' else job.title+' · '+msg.split('\n')[0])
        if mode=='done':
            self.items[job.tag]=entry
            self.lane.finish(job)
            self.progress['value']=100
        elif cancelling and not self.closing and not job.record:
            if self.drop_task(cancelling,active=True) or not (self.root/tasks.planrel(cancelling)).exists():
                self.lane.finish(job)
        if self.closing:return
        if not self.save_queue():
            paused=True
            messagebox.showerror('队列暂停',self.store_error,parent=self.w)
        if mode=='done' and self.lane.jobs and not paused:
            self.start_next()
            return
        self.render()
        if self.lane.jobs:
            reason='已保留下载进度。处理提示的问题后可继续队列。'
            self.route.config(text='队列已暂停。'+reason,fg='#975020')
        elif mode=='done':self.route.config(text='队列已完成 · '+msg,fg=GREEN)
        self.inspect()
        if mode=='error' and not cancelling:
            messagebox.showerror('自检未完成' if job.record else '下载未完成',msg+'\n\n队列已暂停。',parent=self.w)
        try:self.location.config(text='可用 %.1f GB   ·   %s'%(shutil.disk_usage(self.root).free/1e9,self.root))
        except OSError:pass
    def reset_sources(self):
        self.audit_stop.set();self.audit_id+=1;self.audit_running=False;self.audit={}
        self.audit_btn.config(text='检测来源')
    def sources(self):
        if self.audit_running:
            self.audit_stop.set();self.audit_btn.config(text='停止检测中');return
        if self.busy is not None or self.scanning:
            messagebox.showinfo('检测来源','请先等本地扫描结束或暂停当前下载。');return
        if not messagebox.askokcancel('来源预检','仅按魔搭清单和内置记录预检，不请求 HF 官网，不下载权重。GitHub 和第三方镜像的实际可达性以下载时为准。' if self.direct else '联网比对主列表和已识别另存版本的公开清单，不下载权重。\n\n魔搭 + HF 表示各自提供部分文件。待核实表示尚未取得可靠清单。\n\n预检可选。点击下载会自动匹配，缺文件时从 HF 补齐。魔搭连接中断时先重试，改用 HF 需要确认。',parent=self.w):return
        entries={'%02d'%d['id']:d for d in CAT}
        entries['20']=self.talk_item()
        entries.update({r.tag:r.d for r in self.rows if r.offered})
        entries.update({tag:x.d for tag,x in self.items.items() if not tag.startswith('09-v') and ('-v' in tag or x.d.get('checked') and not self.direct) and x.status!='记录异常'})
        self.reset_sources();key=self.audit_id;ev=self.audit_stop=threading.Event()
        self.audit_size=len(entries);self.audit_running=True
        self.rebuild()
        self.audit_btn.config(text='停止检测');self.route.config(text='正在核对公开仓库清单，不下载文件。')
        def work():
            try:
                with keep_awake(True,lambda _:None):
                    routes.batch(entries,ev,lambda tag,a:self.audit_q.put((key,tag,a)),direct=self.direct)
            except Stopped:pass
            except Exception:ev.set()
            finally:self.audit_q.put((key,None,ev.is_set()))
        threading.Thread(target=work,daemon=True).start()
    def poll_sources(self):
        change=False
        while not self.audit_q.empty():
            key,tag,a=self.audit_q.get()
            if key!=self.audit_id:continue
            if tag is None:
                self.audit_running=False;self.audit_btn.config(text='检测来源')
                if self.busy is None:
                    self.route.config(text=('预检已停止' if a else '预检完成')+('  %d/%d 项   ·   魔搭匹配或快照 %d   ·   大文件匹配 %d   ·   待核实 %d   ·   详情见各行' if self.direct else '  %d/%d 项   ·   魔搭全量 %d   ·   大文件全匹配 %d   ·   待核实 %d   ·   详情见各行')%(len(self.audit),self.audit_size,sum(x.full for x in self.audit.values()),sum(x.heavy for x in self.audit.values()),sum(x.uncertain for x in self.audit.values())))
                change=True
            else:
                if tag!=self.active_tag:self.audit[tag]=a
                if self.busy is None:self.route.config(text='正在检测来源  %d/%d    %s   %s'%(len(self.audit),self.audit_size,tag,a.label))
                if len(self.audit)%8==0:change=True
        if change and self.busy is None:self.rebuild()
    def drop_active(self):
        if self.busy is None or self.closing or self.checking or self.lane.jobs[0].record:return
        target=self.pause
        if messagebox.askyesno('取消下载','停止当前任务 “'+self.latest+'” ？\n下载线程停止后可选择保留进度或预览本模型的清理范围。',parent=self.w,default='no'):
            if self.busy is None or self.pause is not target or self.checking or self.lane.jobs[0].record:return
            self.cancel_tag=self.active_tag;self.cancel()
    def cleanup_dialog(self,snap,name):
        import cleanup92
        root=self.root
        w=tk.Toplevel(self.w);w.title('核对独占文件  ·  '+snap.tag);w.transient(self.w)
        w.geometry('%dx%d'%(min(970,w.winfo_screenwidth()-80),min(655,w.winfo_screenheight()-110)))
        w.configure(bg=BG);w.grab_set()
        tk.Label(w,text=name+'    任务 '+snap.tag,bg='#123e41',fg='white',font=(FONT,13,'bold'),anchor='w',padx=14,pady=10).pack(fill='x')
        tk.Label(w,text='收藏根目录   '+str(root),bg=BG,fg=FG,padx=12,pady=5,anchor='w').pack(fill='x')
        status=tk.Label(w,bg=BG,fg=GREEN,anchor='w',padx=12,text='正在核对版本、交叉引用和文件哈希…');status.pack(fill='x')
        meter=ttk.Progressbar(w,maximum=100);meter.pack(fill='x',padx=12,pady=5)
        frame=tk.Frame(w,bg=BG);frame.pack(side='bottom',fill='x',padx=12,pady=10)
        consent=tk.BooleanVar(w,value=False);ev=threading.Event();messages=queue.Queue();state={'mode':'check'}
        def close():
            if state['mode']=='delete':return
            if state['mode']=='check':
                ev.set();status.config(text='正在停止校验，任务将继续暂停。');return
            w.destroy()
        def draw():
            checked=state['review'];legacy=consent.get()
            table.delete(*table.get_children())
            def row(remove,rel,size,reason):
                table.insert('','end',values=('将删除' if remove else '保留',size,reason,rel),tags=('delete' if remove else 'keep',))
            for f in checked.files:
                row(not f.legacy or legacy,f.rel,size_text(f.sig[2]),'旧版匹配 · 来源待确认' if f.legacy else '本任务写入 · 校验通过')
            for n,s in checked.parts:row(True,'_archive_parts/'+n,size_text(s[2]),'独占断点')
            for rel,reason in checked.keep:row(False,rel,'—',reason)
            count=len(checked.selected(legacy))+len(checked.parts)
            status.config(text='拟清理 %d 个落盘文件、%d 个独占断点，合计 %s。保留 %d 个文件和 %d 个受保护断点。'%(len(checked.selected(legacy)),len(checked.parts),size_text(checked.size(legacy)),snap.saved-len(checked.selected(legacy)),snap.shared))
            go.config(state='normal' if count else 'disabled')
        def work(fn):
            @awake_task
            def job():
                try:messages.put(('result',fn()))
                except Stopped:messages.put(('stop',None))
                except Exception as exc:messages.put(('error',exc))
            threading.Thread(target=job,daemon=True).start()
        def approve():
            checked=state['review'];legacy=consent.get()
            if not checked.selected(legacy) and not checked.parts:return
            msg='%s\n任务 %s\n%s\n\n永久删除预览中标为“将删除”的 %d 个文件和 %d 个断点，共 %s。'%(name,snap.tag,root,len(checked.selected(legacy)),len(checked.parts),size_text(checked.size(legacy)))
            if legacy:msg+='\n包含已勾选的旧版匹配文件。'
            if not messagebox.askyesno('确认永久删除',msg+'\n不经过回收站。恢复计划无法找回已删除的文件。确认继续吗？',default='no',parent=w):return
            state['mode']='delete';go.config(state='disabled');back.config(state='disabled');check.config(state='disabled')
            status.config(text='正在复核并清理，请不要拔盘或退出程序。')
            work(lambda:cleanup92.commit(root,checked,legacy))
        def poll():
            while not messages.empty():
                kind,val=messages.get()
                if kind=='progress':
                    n,total,rel=val;meter['value']=100*n/max(1,total)
                    status.config(text='校验 %s / %s   %s'%(size_text(n),size_text(total),rel.split('/')[-1]));continue
                if kind=='error':
                    messagebox.showerror('已停止清理',str(val),parent=w);w.destroy();return
                if kind=='stop' or ev.is_set():w.destroy();return
                if state['mode']=='delete':
                    state['result']=val;w.destroy();return
                state['review']=val;state['mode']='ready';meter['value']=100
                old=sum(f.legacy for f in val.files)
                if old:check.config(state='normal',text='我确认这 %d 个旧版匹配文件属于本任务，一并删除（旧版未记录下载前是否已存在）'%old)
                else:check.config(text='无旧版待确认文件。仅清理本任务写入的独占文件和独占断点。')
                draw()
            w.after(100,poll)
        back=self.button(frame,'返回并暂停',close,False);back.pack(side='right')
        go=self.button(frame,'取消并永久清理',approve);go.config(bg='#a63925',state='disabled');go.pack(side='right',padx=10)
        tk.Label(frame,text='名单外的文件保持原样。',bg=BG,fg=FG).pack(side='left')
        check=tk.Checkbutton(w,text='旧版文件默认保留',state='disabled',variable=consent,command=draw,bg=BG,anchor='w',fg='#994321',wraplength=725,justify='left')
        tips.note(go,disabled=lambda:'正在清理，请等待任务完成。' if state['mode']=='delete' else tips.WHY['取消并永久清理'])
        tips.note(check,disabled=lambda:'正在清理，请等待任务完成。' if state['mode']=='delete' else tips.WHY['旧版文件默认保留'])
        check.pack(side='bottom',fill='x',pady=6,padx=10)
        panel=tk.Frame(w);panel.pack(fill='both',expand=True,padx=12,pady=6)
        table=ttk.Treeview(panel,columns=['action','size','why','rel'],show='headings',height=12)
        for col,title,width in [('action','操作',70),('size','大小',92),('why','核对结果',200),('rel','相对路径',700)]:
            table.heading(col,text=title,anchor='w');table.column(col,width=width,anchor='w',stretch=False)
        table.tag_configure('delete',foreground='#9a351b');table.tag_configure('keep',foreground=GREEN)
        sy=ttk.Scrollbar(panel,command=table.yview);sy.pack(side='right',fill='y')
        sx=ttk.Scrollbar(panel,orient='horizontal',command=table.xview);sx.pack(side='bottom',fill='x')
        table.config(yscrollcommand=sy.set,xscrollcommand=sx.set);table.pack(fill='both',expand=True)
        w.protocol('WM_DELETE_WINDOW',close);w.bind('<Escape>',lambda _:close())
        last=[0.0]
        def report(n,total,rel):
            if time.monotonic()-last[0]>.25:
                last[0]=time.monotonic();messages.put(('progress',(n,total,rel)))
        work(lambda:cleanup92.review(root,snap,ev,report));w.after(80,poll)
        self.w.wait_window(w)
        return state.get('result')
    def cancel_options(self,lines,extension=False):
        answer=[]
        w=tk.Toplevel(self.w);w.title('取消下载');w.transient(self.w);w.config(bg='white')
        tk.Label(w,text=lines+('\n\n仅取消补充任务，原收藏和所有已落盘文件均保留。' if extension else '\n\n暂存保留进度。若要删除落盘文件，请先打开清理预览。'),wraplength=520,padx=20,pady=18,justify='left',bg='white',fg=FG).pack(fill='x')
        bar=tk.Frame(w,bg=BG,padx=14,pady=12);bar.pack(fill='x')
        def select(value):
            answer.append(value);w.destroy()
        allfiles=self.button(bar,'预览并清理本模型',lambda:select('full'),False)
        if not extension:allfiles.config(fg='#994321');allfiles.pack(side='left',padx=4)
        self.button(bar,'取消并暂存断点',lambda:select(True)).pack(side='left',padx=4)
        b=self.button(bar,'取消并清除断点',lambda:select(False),False);b.config(fg='#994321');b.pack(side='left',padx=4)
        self.button(bar,'仅暂停',w.destroy,False).pack(side='right',padx=4)
        w.bind('<Escape>',lambda event:w.destroy());w.grab_set();self.w.wait_window(w)
        return answer[0] if answer else None
    def drop_task(self,tag,active=False):
        if self.busy is not None or self.closing or not self.root:return
        try:
            if not (self.root/tasks.planrel(tag)).is_file():
                messagebox.showinfo('任务已停止','尚未写入下载计划，无需清理。',parent=self.w);return
            snap=tasks.preview(self.root,tag)
            name=self.items[tag].label if tag in self.items else self.latest
            lines='取消 '+name+'   '+tag+'\n\n已落盘文件 %d 个。仅“预览并清理本模型”可以删除落盘文件。\n独占断点 %d 个，合计 %s。共享或来源待核的断点 %d 个，始终保留。'%(snap.saved,len(snap.parts),size_text(snap.size),snap.shared)
            purge=False;answer=None
            if snap.parts or snap.saved:
                if tag=='20' and any((self.root/'_archive_records').glob('20-*.json')):
                    answer=self.cancel_options(lines.replace('仅“预览并清理本模型”可以删除落盘文件。','所有已落盘文件受保护。'),True)
                else:answer=self.cancel_options(lines)
                if answer is None:return
                if not answer:
                    if not messagebox.askyesno('永久清除独占断点',lines+'\n\n只删除本项目的独占 .part 文件，已完成的分片不动。清除后断点无法恢复，确定吗？',parent=self.w,default='no'):return
                    purge=True
            elif not active and not messagebox.askyesno('取消下载',lines+'\n\n取消本项下载计划？',parent=self.w,default='no'):return
            if answer=='full':
                result=self.cleanup_dialog(snap,name)
                if result is None:return
                key,freed=result
            else:key,freed=tasks.cancel(self.root,snap,purge)
            self.meter=None;self.progress['value']=0
            for label,val in zip(self.metrics,['0 B/s','—','—','—','已取消']):label.config(text=val)
            self.route.config(text='已取消 '+tag+'   ·   清除 '+size_text(freed)+'   ·   在“设置 → 已取消”中可恢复计划，已清理文件需要重新下载。')
            if not active and isinstance(getattr(self,'lane',None),queue95.Lane) and self.lane.remove(tag):self.save_queue()
            self.info.config(text='任务已取消，清理文件合计 '+size_text(freed)+'。')
            return True
        except Exception as ex:messagebox.showerror('取消未完成',str(ex),parent=self.w)
        finally:
            if not active:self.inspect()
    def cancelled(self):
        if self.busy is not None or self.scanning:return messagebox.showinfo('已取消','请等待任务结束或先暂停。')
        if not self.root:
            self.choose();return
        try:rows=tasks.history(self.root)
        except Exception as ex:return messagebox.showerror('读取取消记录失败',str(ex))
        if not rows:return messagebox.showinfo('已取消','当前收藏盘暂无取消记录。')
        w=tk.Toplevel(self.w);w.title('已取消的任务');w.geometry('760x380');w.transient(self.w);w.grab_set()
        tk.Label(w,text='恢复只放回计划和暂存的断点，之后仍需手动点击继续下载。',anchor='w',padx=12,pady=9).pack(fill='x')
        frame=tk.Frame(w);frame.pack(fill='both',expand=True,padx=12)
        t=ttk.Treeview(frame,columns=['id','when','size','path'],show='headings',selectmode='browse')
        for col,label,width in zip(t['columns'],['任务','取消时间','暂存断点','原目录'],[95,152,95,385]):
            t.heading(col,text=label,anchor='w');t.column(col,width=width,anchor='w')
        sb=ttk.Scrollbar(frame,command=t.yview);sb.pack(side='right',fill='y')
        t.config(yscrollcommand=sb.set);t.pack(fill='both',expand=True)
        for key,size,path in rows:
            tag,ns=key.rsplit('-',1)
            t.insert('','end',iid=key,values=(tag,time.strftime('%Y-%m-%d %H:%M',time.localtime(int(ns)/1e9)),size_text(size),path))
        def undo():
            if not t.selection():return
            try:tasks.restore(self.root,t.selection()[0])
            except Exception as ex:return messagebox.showerror('未恢复',str(ex),parent=w)
            w.destroy();self.clear_filters();self.inspect()
        self.button(w,'恢复选中任务',undo).pack(pady=9)

    def render(self):
        if not self.meter:
            if hasattr(self,'traffic'):self.traffic.config(text='')
            return
        m=self.meter.snapshot()
        if hasattr(self,'traffic'):
            counts=m.get('by_source',{})
            detail='  ·  '.join(k+' '+size_text(counts[k]) for k in ('魔搭','HF-Mirror','HF','GitHub') if counts.get(k))
            self.traffic.config(text=('本次读取  '+detail if detail else ''),fg='#98500f' if counts.get('HF') or counts.get('GitHub') else GREEN)
        eta=duration(m['eta']) if m['phase']=='下载' else '—'
        avg=rate_text(m['avg']) if m['n'] else '—'
        phase=m['phase']
        if self.busy is not None and self.pause.is_set():phase='暂停中'
        elif m['source']:phase=m['source']+' '+phase
        left=size_text(m['left']) if m['left'] is not None else '—'
        for label,val in zip(self.metrics,[rate_text(m['rate']),avg,eta,left,phase]):label.config(text=val)
        now=time.monotonic()
        if self.root and self.busy is not None and now-self.watch>10:
            self.watch=now
            try:self.location.config(text='可用 %.1f GB   ·   %s'%(shutil.disk_usage(self.root).free/1e9,self.root))
            except OSError:pass
    def pump(self):
        self.poll_sources()
        while not self.checks.empty():
            key,result=self.checks.get()
            if key!=self.scan_id:continue
            self.scanning=False
            if result is not None:
                previous=self.items
                self.items,report,self.choices,self.warning=result
                if any(x.d.get('checked')!=getattr(previous.get(tag),'d',{}).get('checked')
                       for tag,x in self.items.items()):self.reset_sources()
                self.badge(report)
                if self.warning:
                    self.hint.config(text='显示偏好异常，请检查记录')
                    self.choices={k:False for k in self.items}
            else:
                self.warning='scan';self.items={};self.choices={}
                self.hint.config(text='巡检失败，请重新选盘或刷新')
            self.rebuild()
            self.queue_ready()
        while not self.events.empty():
            mode,frac,msg=self.events.get();j=self.busy
            if mode=='release_progress':
                if self.release_pending==frac and not self.release_stop.is_set():self.route.config(text=msg)
                continue
            if mode=='release':
                self.finish_release(frac,msg);continue
            if mode=='power':
                self.power.config(text=msg,fg='#ad381e' if '失败' in msg else GREEN)
                continue
            if mode=='choose_source':
                token,*info=msg
                action='pause'
                if token is self.pause and not token.is_set() and not self.closing:
                    self.route.config(text='正在等待选择，尚未改用 HF。',fg='#98500f')
                    self.render()
                    try:action=views96.source_choice(self,*info)
                    except tk.TclError:action='pause'
                    if token is not self.pause or token.is_set() or self.closing:action='pause'
                    if action=='hf':self.route.config(text='仅当前文件已获准使用 HF，下一文件仍优先魔搭。',fg='#98500f')
                    elif action=='retry':self.route.config(text='正在重试魔搭，保留原下载进度。',fg=GREEN)
                frac.put(action)
                continue
            if mode=='confirm':
                self.render()
                if not self.pause.is_set():
                    title=self.latest
                    if j==19 and self.live:
                        title+='\n'+self.live['note']+'\n不包含视频底座、音频编码器或运行环境。'
                        if self.live.get('extend94'):title+='\n本次补充会校验已有文件，只下载缺少的内容。'
                        if talk94.profile(self.live)=='full':title+='\n已选完整仓库，包含多套量化权重。'
                    frac.put(messagebox.askyesno('核对剩余空间',ask_text(title,*msg,self.floor),parent=self.w,**({'default':'no'} if j==19 else {})))
                continue
            if mode=='checking':
                self.checking=True;self.drop.config(state='disabled');self.save_queue()
                self.progress['value']=0;self.info.config(text=msg)
                self.route.config(text='自动校验 · '+self.latest+' · 从磁盘重新读取文件，不消耗下载流量。',fg=GREEN)
                self.redraw_lane();continue
            if mode=='progress':
                self.progress['value']=frac*100
                if msg.startswith('原仓库清单不可用'): self.route.config(text=msg,fg='#945108')
                elif msg.startswith('预计下载') or '已确认改用 HF' in msg or '魔搭清单暂时不可用' in msg:
                    self.route.config(text=msg,fg='#98500f' if 'HF' in msg or 'GitHub' in msg else MUTED)
                elif msg.startswith('魔搭优先') and '原仓库清单不可用' not in self.route.cget('text'):self.route.config(text=msg,fg=MUTED)
                if not self.pause.is_set():self.info.config(text='%s   %.1f%%   %s'%(self.active_tag if self.alternate else '%02d'%(j+1),frac*100,msg))
                continue
            self.handle_result(mode,frac,msg)
        self.render()
        if self.root and time.monotonic()-getattr(self,'checked_at',-100)>30:
            self.checked_at=time.monotonic()
            try:
                import watch
                names=watch.reports(self.root)
                import track93
                tracked=track93.load(self.root)
                unread=len(tracked.get('alerts',[]))
                if not self.scanning and not self.lane.jobs and not self.direct:
                    self.sync_releases(tracked)
                self.updates.badge(unread)
                self.focusbutton.config(text='权重跟踪'+(' · %d'%unread if unread else ''))
                self.radar.config(text='查新报告 '+names[0][4:6]+'/'+names[0][6:8] if names else '自动查新')
            except (OSError,ValueError,AttributeError,TypeError,RuntimeError,Invalid):pass
        self.w.after(200,self.pump)
    def close(self):
        if self.closing or self.confirming_close:return
        if self.busy is not None:
            self.confirming_close=True
            try:
                if not views96.confirm_exit(self):return
            finally:self.confirming_close=False
        self.release_stop.set()
        self.updates.ev.set()
        self.audit_stop.set()
        self.exit_resume=self.busy is not None and not self.pause.is_set() and not self.cancel_tag
        self.closing=True
        if self.busy is not None:
            self.pause.set()
            self.w.withdraw()
        self.finish_close()

    def finish_close(self):
        if self.busy is not None:
            self.w.after(150,self.finish_close)
            return
        if not self.save_queue(running=self.exit_resume) and self.store_error:
            self.w.deiconify()
            if not messagebox.askyesno('队列未保存',self.store_error+'\n原有文件和断点仍会保留。忽略本次队列变化并退出？',parent=self.w,default='no'):
                self.closing=False
                self.inspect()
                return
        self.w.destroy()
if __name__=='__main__':
    if sys.argv[1:]==['--tick']:
        import local_schedule
        local_schedule.tick()
    elif '--smoke' in sys.argv:
        root=tk.Tk();app=Archive(root,direct=CHANNEL=='Domestic')
        root.update();app.open_settings();root.update()
        assert len(app.rows)>=len(CAT) and app.direct==(CHANNEL=='Domestic')
        if len(sys.argv)>2:assert CHANNEL==sys.argv[2]
        assert tips.explain(app.audit_btn)
        assert tips.explain(app.update_btn)
        assert tips.explain(app.limit)
        assert tips.explain(app.actions[0])
        root.destroy()
    else:
        Archive(tk.Tk(),direct=CHANNEL=='Domestic',queue_home=queue_store.home()).w.mainloop()
