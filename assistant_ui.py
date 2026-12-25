"""Maintenance inbox, optional Codex adviser and portable audit history."""
import os,queue,threading
from datetime import date
import tkinter as tk
import tips100 as tips
from tkinter import ttk,filedialog,messagebox
import engine as e
import maintenance as m
import codex_bridge as bridge

FG='#153c40';BG='#f2f6f6';GREEN='#087161'
FONT='Microsoft YaHei UI' if os.name=='nt' else 'Noto Sans CJK SC'

def textview(parent,height=10):
    f=tk.Frame(parent,bg='white');f.pack(fill='both',expand=True,padx=10,pady=6)
    sb=ttk.Scrollbar(f);sb.pack(side='right',fill='y')
    view=tk.Text(f,height=height,width=40,state='disabled',fg=FG,wrap='word',relief='flat',
                 padx=12,pady=10,spacing3=5,yscrollcommand=sb.set,font=(FONT,10))
    view.pack(fill='both',expand=True);sb.config(command=view.yview)
    return view

def display(view,s):
    view.config(state='normal');view.delete('1.0','end');view.insert('1.0',s);view.config(state='disabled')

class Assistant:
    def __init__(self,owner):
        self.owner=owner;self.root=owner.root;self.floor=int(owner.reserve.get())*m.GB
        self.jobs=queue.Queue();self.ev=threading.Event();self.working=False;self.closing=False
        self.result=None;self.answer='';self.buttons=[]
        try:self.cli=bridge.find_cli(getattr(owner,'codex_path',None))
        except (OSError,ValueError,e.Invalid):self.cli=[]
        self.w=w=tk.Toplevel(owner.w);w.title('维护助手  ·  '+str(self.root));w.transient(owner.w)
        w.geometry('%dx%d'%(min(1070,w.winfo_screenwidth()-50),min(728,w.winfo_screenheight()-95)))
        w.minsize(745,490);w.config(bg=BG)
        head=tk.Frame(w,bg='#123e41',padx=14,pady=13);head.pack(fill='x')
        tk.Label(head,text='维护助手',font=(FONT,15,'bold'),bg='#123e41',fg='white').pack(side='left')
        self.summary=tk.Label(head,text='正在读取本盘清单…',fg='#c6eee5',bg='#123e41');self.summary.pack(side='right')
        foot=self.line(w,'bottom')
        self.stop=owner.button(foot,'取消任务',self.ev.set,False);self.stop.pack(side='right')
        self.button(foot,'保存巡检报告',self.save_report,True,'right')
        self.button(foot,'刷新巡检',self.refresh,False,'right')
        self.status=tk.Label(foot,anchor='w',fg=FG,bg=BG);self.status.pack(side='left',fill='x',expand=True)
        book=self.book=ttk.Notebook(w);book.pack(fill='both',expand=True,padx=10,pady=(10,0))
        inbox,ai,history,config=[tk.Frame(book,bg=BG) for _ in range(4)]
        for page,label in zip((inbox,ai,history,config),('今日待办','问 Codex','维护档案','维护偏好')):
            book.add(page,text='   '+label+'   ')
        self.diff=tk.Label(inbox,anchor='w',fg=FG,bg='#e4f1ed',padx=12,pady=8)
        self.diff.pack(fill='x')
        line=self.line(inbox,'bottom')
        self.button(line,'查看明细',self.goto,True)
        self.defer_btn=self.button(line,'7 天后提醒',self.defer)
        self.button(line,'请 Codex 分析这项',self.ask_item)
        self.detail=tk.Label(inbox,bg='white',fg=FG,height=3,anchor='w',justify='left',wraplength=700,padx=12,pady=8)
        self.detail.pack(side='bottom',fill='x',padx=10)
        pane=self.line(inbox,expand=True)
        self.table=tree=ttk.Treeview(pane,columns=['priority','name','issue','evidence'],show='headings',selectmode='browse',height=9)
        style=ttk.Style(w);style.configure('Tasks.Treeview',rowheight=max(33,int(w.winfo_fpixels('1i')*.32)),font=(FONT,10))
        tree.config(style='Tasks.Treeview')
        for c,title,width in [('priority','优先级',104),('name','项目',217),('issue','维护事项',173),('evidence','依据',445)]:
            tree.heading(c,text=title,anchor='w');tree.column(c,width=width,minwidth=width,stretch=c=='evidence')
        hs=ttk.Scrollbar(pane,orient='horizontal',command=tree.xview);hs.pack(side='bottom',fill='x')
        vs=ttk.Scrollbar(pane,command=tree.yview);vs.pack(side='right',fill='y')
        tree.config(xscrollcommand=hs.set,yscrollcommand=vs.set);tree.pack(fill='both',expand=True)
        for i,color in enumerate(('#ad3e22',FG,GREEN,'#667580')):tree.tag_configure('p'+str(i),foreground=color)
        tree.tag_configure('stripe',background='#f5f8f8')
        tree.bind('<<TreeviewSelect>>',self.detail_view);tree.bind('<Double-1>',lambda _:self.goto())
        self.cli_status=tk.Label(ai,anchor='w',bg=BG,fg=FG,pady=6,padx=12)
        self.cli_status.pack(fill='x');self.cli_label()
        self.question=tk.StringVar(value='结合剩余容量和我的维护目标，现在最应该做什么？哪些模型可以先不更新？')
        ttk.Entry(ai,textvariable=self.question).pack(fill='x',padx=12,pady=5)
        line=self.line(ai)
        self.button(line,'预览并请求分析',self.preview,True)
        self.button(line,'复制分析请求',self.copy)
        self.button(line,'选择 Codex 程序',self.select_cli)
        self.include=tk.BooleanVar(value=False)
        tk.Checkbutton(ai,bg=BG,fg=FG,variable=self.include,text='本次附上已保存的维护约定（可在维护偏好填写）').pack(anchor='w',padx=9)
        self.answer_box=textview(ai)
        display(self.answer_box,'可直接问“这次权重变化值得多占一份空间吗？”或“迁盘前先做哪几项？”\n\n'
            '只分析当前快照。点击预览后还需确认才发送。调用本机 CLI 可能使用云端服务和额度。默认不传文件路径、个人备注和文件内容。请勿在问题中输入敏感信息。')
        line=self.line(history)
        self.past=tk.StringVar()
        self.listing=ttk.Combobox(line,textvariable=self.past,state='readonly',width=35);tips.note(self.listing,'选择之前保存的巡检报告。');self.listing.pack(side='left',padx=3)
        self.listing.bind('<<ComboboxSelected>>',self.history)
        self.button(line,'查看存档',self.history)
        self.past_box=textview(history)
        self.pref={}
        for k,label,choices in [('goal','分析偏好',m.GOALS),('review','跟踪更新间隔（天）',[7,14,30,60,90]),
                          ('verify','完整性复核间隔（天）',[30,60,90,180,365]),('backup','独立备份确认间隔（天）',[30,60,90,180,365])]:
            line=self.line(config);tk.Label(line,bg=BG,fg=FG,anchor='w',text=label,width=26).pack(side='left')
            v=self.pref[k]=tk.StringVar()
            tips.note(ttk.Combobox(line,textvariable=v,values=choices,state='readonly',width=21),'选择'+label+'，点击“保存偏好”后记录。').pack(side='left')
        line=self.line(config)
        tk.Label(line,text='长期维护约定',fg=FG,bg=BG,width=14,anchor='w').pack(side='left')
        self.guidance=tk.StringVar()
        ttk.Entry(line,textvariable=self.guidance).pack(side='left',fill='x',expand=True)
        line=self.line(config)
        self.button(line,'保存偏好',self.save_pref,True)
        self.button(line,'登记今天已核实独立备份',self.backup)
        self.setting_note=tk.Label(config,anchor='nw',justify='left',bg=BG,fg=FG,padx=14,pady=10,wraplength=670)
        self.setting_note.pack(fill='x')
        w.protocol('WM_DELETE_WINDOW',self.close);w.update_idletasks();w.grab_set();w.after(120,self.pump);self.refresh()
    def line(self,parent,side='top',expand=False):
        f=tk.Frame(parent,bg=BG,padx=10,pady=6)
        f.pack(side=side,fill='both' if expand else 'x',expand=expand);return f
    def button(self,p,label,cmd,primary=False,side='left'):
        b=self.owner.button(p,label,cmd,primary);b.pack(side=side,padx=3);self.buttons.append(b);return b
    def error(self,s):messagebox.showerror('操作未完成',str(s),parent=self.w)
    def cli_label(self):
        self.cli_status.config(text='本机 CLI  ·  '+'  '.join(self.cli) if self.cli else '未发现 Codex CLI，可选择 codex.exe 或复制请求到 Codex。')
    def select_cli(self):
        p=filedialog.askopenfilename(parent=self.w,title='选择已安装、可信的 Codex CLI',filetypes=[('Codex','codex.exe' if os.name=='nt' else 'codex')])
        if p:
            try:self.cli=bridge.find_cli(p);self.owner.codex_path=p;self.cli_label()
            except Exception as ex:self.error(ex)
    def request(self):
        return bridge.prompt(self.result,self.question.get(),self.cfg['guidance'] if self.include.get() else '')
    def copy(self):
        if not self.result:return
        self.w.clipboard_clear();self.w.clipboard_append(self.request());self.status.config(text='已复制请求，未调用 Codex。')
    def preview(self):
        if not self.result:return
        text=self.request()
        top=tk.Toplevel(self.w);top.transient(self.w);top.title('确认发送给 Codex 的内容')
        top.geometry('700x485')
        tk.Label(top,bg='#fff3db',fg='#754318',justify='left',wraplength=650,padx=15,pady=9,
            text='以下请求会交给本机 Codex CLI，可能联网并消耗额度。本次使用 CLI 登录，忽略用户的自定义配置。只返回建议，不自动执行。').pack(fill='x')
        line=self.line(top,'bottom')
        def finish(send=False):
            top.destroy();self.w.grab_set()
            if send:
                self.pending_question=self.question.get();self.include.set(False)
                self.task('ai','Codex 分析中，可随时取消…',lambda:bridge.analyze(self.cli,text,self.ev))
        self.owner.button(line,'确认发送',lambda:finish(True)).pack(side='right')
        self.owner.button(line,'取消',finish,False).pack(side='right',padx=6)
        display(textview(top),text);top.protocol('WM_DELETE_WINDOW',finish);top.grab_set()
    def chosen(self):
        sel=self.table.selection()
        return self.result['tasks'][int(sel[0])] if sel and self.result else None
    def detail_view(self,*_):
        t=self.chosen()
        if not t:
            self.detail.config(text='本次没有待办。首次使用请确认已选对 AI-Archive 文件夹，随后可保存基准报告。')
        else:
            self.detail.config(text=t.why+'\n建议　'+t.action+('　下次提醒 '+t.later if t.later else ''))
        tips.note(self.defer_btn,disabled=lambda: '正在处理，请稍候。' if self.working else tips.WHY['7 天后提醒'])
        self.defer_btn.config(text='恢复提醒' if t and t.later else '7 天后提醒',state='normal' if not self.working and t and t.level else 'disabled')
    def defer(self):
        t=self.chosen()
        if t and t.level:self.persist(m.postpone(self.cfg,t,0 if t.later else 7))
    def ask_item(self):
        t=self.chosen()
        if t:self.question.set('请重点分析 '+t.tag+' '+t.title+'。现在应该做什么，怎样降低风险？')
        self.book.select(1)
    def goto(self):
        if self.working:return
        from dashboard import show_details
        t=self.chosen()
        if t and t.tag:show_details(self.w,self.items.get(t.tag))
        elif t:messagebox.showinfo('收藏盘待办',t.why+'\n'+t.action,parent=self.w)
    def history(self,*_):
        try:
            name=self.past.get()
            if not name or name not in m.histories(self.root):return display(self.past_box,'此盘还没有保存的巡检报告。')
            path=e.safe(self.root,m.LOG+'/'+name)
            with path.open('r',encoding='utf-8-sig') as fp:display(self.past_box,fp.read(512000))
        except Exception as ex:self.error(ex)
    def backup(self):
        if self.result and messagebox.askyesno('登记备份','已核实另一独立介质能恢复关键文件吗？此操作只登记日期，不会创建备份。',parent=self.w):
            self.persist(dict(self.cfg,backup_at=date.today().isoformat()))
    def save_pref(self):
        if self.result:self.persist({**self.cfg,'guidance':self.guidance.get()[:600],**{k:v.get() if k=='goal' else int(v.get()) for k,v in self.pref.items()}})
    def persist(self,cfg):
        try:m.save(self.root,cfg);self.refresh()
        except Exception as ex:self.error(ex)
    def save_report(self):
        if not self.result:return
        try:
            include=self.answer and messagebox.askyesno('保存巡检报告','同时保存当前 Codex 问题和建议吗？点击“否”只保存离线报告。',parent=self.w)
            path=m.report(self.root,self.cfg,self.result,self.answer if include else '')
            self.cfg['baseline']=self.result['stats'];self.listing.config(values=m.histories(self.root));self.past.set(path.name)
            self.book.select(2);self.history();self.status.config(text='已保存报告，并设为下次对比基准。')
        except Exception as ex:self.error(ex)
    def draw(self):
        r=self.result
        self.summary.config(text=m.summary(r));self.diff.config(text=r['changes'])
        self.table.delete(*self.table.get_children())
        for j,t in enumerate(r['tasks']):
            label=self.items[t.tag].label if t.tag else '整个收藏盘'
            values=('已推迟' if t.later else m.LEVELS[t.level],label,t.title,t.why)
            self.table.insert('','end',iid=str(j),values=values,tags=('p'+str(3 if t.later else t.level),'stripe' if j%2 else 'plain'))
        if r['tasks']:self.table.selection_set('0')
        self.detail_view()
        for k,v in self.pref.items():v.set(str(self.cfg[k]))
        self.guidance.set(self.cfg['guidance'])
        self.setting_note.config(text='约定可记录硬盘规划、要保留的版本和主要用途，最多 600 字。仅勾选后随问题发送。\n最近手动确认独立备份　'+(self.cfg['backup_at'] or '未登记')+
            '\n\n选盘、下载结束及进入助手时会本地巡检。提醒间隔按当前电脑日期计算。后台不会定时联网、调用 Codex、下载或删除。分析偏好供 Codex 参考，紧急风险始终优先。'
            '\n\n报告、偏好和延后记录跟随当前收藏盘。迁盘清单制作完成后，先完成复制核对，再改资料或存报告。')
        history=m.histories(self.root);self.listing.config(values=history);self.past.set(history[0] if history else '');self.history()
        self.owner.badge(r)
    def refresh(self):
        if self.working:return
        busy=self.owner.active_tag
        self.task('scan','正在巡检…',lambda:m.inspect(self.root,self.floor,self.ev,busy))
    def task(self,kind,hint,job):
        if self.working:return
        self.working=True;self.ev.clear();self.status.config(text=hint);self.stop.config(state='normal')
        for b in self.buttons:b.config(state='disabled')
        from monitor import awake_task
        @awake_task
        def run():
            try:self.jobs.put((kind,job()))
            except e.Stopped:self.jobs.put(('stop',None))
            except Exception as ex:self.jobs.put(('error',str(ex) or type(ex).__name__))
        threading.Thread(target=run,daemon=True).start()
    def close(self):
        if self.working:self.ev.set();self.closing=True;return
        self.w.destroy()
    def pump(self):
        if not self.jobs.empty():
            kind,data=self.jobs.get();self.working=False
            if self.closing:self.close();return
            self.stop.config(state='disabled')
            for b in self.buttons:b.config(state='normal')
            try:
                if kind=='scan':
                    if self.answer:display(self.answer_box,'库存已刷新，可重新分析。之前保存的建议见维护档案。')
                    self.answer='';self.cfg,self.items,self.result=data;self.draw()
                    self.status.config(text='离线巡检完成。保存报告后可比较长期变化。')
                elif kind=='ai':
                    self.answer='问题　'+self.pending_question[:1500]+'\n\n'+data
                    display(self.answer_box,self.answer);self.status.config(text='已返回建议，未执行任何操作。')
                elif kind=='error':self.status.config(text='操作未完成');self.error(data)
                else:self.status.config(text='已取消。')
                self.detail_view()
            except Exception as ex:self.error(ex)
        self.w.after(120,self.pump)
