"""Tk interface for the portable archive."""
from version import VERSION
import os, queue, threading, time, shutil
import tkinter as tk
import tips100 as tips
from tkinter import ttk,messagebox
import engine as e
import inventory as inv
import layout
import shelf
import queue95
import community
from monitor import keep_awake,size_text

GREEN='#087161'; FG='#153c40'; BG='#f2f6f6'
FONT='Microsoft YaHei UI' if os.name=='nt' else 'Noto Sans CJK SC'
def show_details(parent,x):
    if not x:return
    if x.status=='记录异常':
        return messagebox.showinfo('记录异常',x.tag+'  ·  '+x.label+'\n'+'\n'.join(x.issues),parent=parent)
    try:
        folders=inv.actual_folders(x)
        versions=inv.revisions(x.d,x.rows) if x.rows else []
        paths=[layout.physical_rel(x.root,r['path']) for r in x.rows]
    except (OSError,ValueError,KeyError,e.Invalid) as ex:
        return messagebox.showerror('明细不可用',str(ex),parent=parent)
    previous=parent.grab_current()
    win=tk.Toplevel(parent);win.title(x.label);win.geometry('740x445');win.transient(parent)
    sb=ttk.Scrollbar(win);sb.pack(side='right',fill='y')
    text=tk.Text(win,wrap='word',font=(FONT,10),padx=14,pady=10,yscrollcommand=sb.set)
    text.pack(fill='both',expand=True);sb.config(command=text.yview)
    u=x.update
    lines=[x.label+'  ·  '+x.status,'目录  '+'  /  '.join(folders),'记录  '+(x.record or '尚无完成记录'),
           '策略  '+x.policy+'    '+x.test+'    '+x.meta.get('note',''),'上次校验  '+x.meta.get('verified','—')+' '+x.meta.get('verdict',''),
           '本地版本  '+('  '.join(versions) or x.version),x.d['reason'],x.d['source'],'']+x.issues
    if u:lines+=['上次检查  '+u['at']+'  '+u['status'],u['detail'],'远端版本  '+'  '.join(u['ids'])]+['变化  '+s for s in u['changes']]+['不可比  '+s for s in u['unknown']]
    lines+=['','清单文件  ·  '+size_text(x.total)]+[size_text(r['bytes'])+'   '+r.get('source','计划')+'   '+path for path,r in zip(paths,x.rows)]
    text.insert('end','\n'.join(lines));text.config(state='disabled')
    win.grab_set()
    def close():
        win.destroy()
        if previous and previous.winfo_exists():previous.grab_set()
    win.protocol('WM_DELETE_WINDOW',close)
    win.bind('<Escape>',lambda _:close())

class Dashboard:
    def __init__(self,owner,focus='',verify=False):
        self.focus=focus
        self.verify_tag=focus if verify else ''
        self.choices={};self.hidden=set();self.prefs_error=False
        self.owner=owner;self.root=owner.root;self.items={};self.parts=0
        self.readonly=owner.busy is not None
        self.ev=threading.Event();self.events=queue.Queue();self.running=False;self.closing=False
        w=self.w=tk.Toplevel(owner.w)
        w.title('收藏管理  ·  '+str(self.root))
        w.geometry('%dx%d'%(min(1160,w.winfo_screenwidth()-45),min(775,w.winfo_screenheight()-90)))
        w.minsize(760,510);w.configure(bg=BG);w.transient(owner.w)
        self.buttons=[]
        def strip(color=BG,side='top',pad=5):
            f=tk.Frame(w,bg=color,padx=12,pady=pad);f.pack(fill='x',side=side);return f
        def b(bar,title,cmd,primary=False,readonly=False):
            btn=owner.button(bar,title,cmd,primary)
            btn.configure(padx=7,pady=4)
            btn.pack(side='left',padx=3)
            if self.readonly and not readonly:btn.config(state='disabled')
            else:self.buttons.append(btn)
            return btn
        head=strip('#123e41',pad=10)
        tk.Label(head,text='收藏管理',fg='white',bg='#123e41',font=(FONT,15,'bold')).pack(side='left',padx=5)
        self.more_btn=b(head,'更多操作',self.more,True)
        self.stats=tk.Label(head,fg='#c3eee2',bg='#123e41',anchor='e')
        self.stats.pack(side='right',padx=4,fill='x',expand=True)
        line=strip()
        self.view=tk.StringVar(value='已有内容')
        self.query=tk.StringVar()
        tips.note(ttk.Combobox(line,textvariable=self.view,state='readonly',width=12,
            values=['全部','已有内容','需处理',community.FILTER,'另存版本','已隐藏']+inv.POLICY),'筛选本盘记录。选“全部”可管理未下载项，选“已隐藏”可恢复显示。').pack(side='left')
        ttk.Label(line,text='搜索').pack(side='left',padx=(10,3))
        ttk.Entry(line,textvariable=self.query,width=17).pack(side='left',padx=(0,5))
        b(line,'刷新',self.refresh,readonly=True)
        self.detail_btn=b(line,'查看明细',self.details,readonly=True)
        self.verify_btn=b(line,'校验选中',self.verify,True)
        self.check_btn=b(line,'检查更新',self.check)
        if self.readonly:
            self.notice=tk.Label(w,text='任务运行中，仅可浏览和刷新。请回首页暂停队列后再操作。',bg='#fff3db',fg='#965000')
            self.notice.pack(fill='x')
        foot=strip(side='bottom')
        self.stop=owner.button(foot,'取消任务',self.ev.set,False)
        self.stop.config(pady=3)
        self.msg=tk.Label(foot,bg=BG,fg=FG,anchor='w')
        self.msg.pack(fill='x')
        self.progress=ttk.Progressbar(foot,maximum=100)
        self.policy=tk.StringVar();self.test=tk.StringVar();self.note=tk.StringVar()
        self.info=tk.Label(w,text='',anchor='w',justify='left',bg='#e3f1ee',fg=FG,padx=16,pady=7)
        self.info.pack(side='bottom',fill='x')
        pane=tk.Frame(w,bg=BG);pane.pack(fill='both',expand=True,padx=13,pady=(0,5))
        cols=[('收藏项目',262),('本地状态',109),('已存文件',98),('已存容量',101),('收藏策略',93),('版本',110),('上次更新检查',124),('试用',82)]
        table=self.table=ttk.Treeview(pane,show='headings',selectmode='browse',columns=['c'+str(j) for j in range(len(cols))],height=10)
        for i,(title,width) in enumerate(cols):
            table.heading(i,text=title,anchor='w')
            table.column(i,width=width,minwidth=width,stretch=i==0)
        style=ttk.Style(w)
        style.configure('Stock.Treeview',rowheight=max(29,int(w.winfo_fpixels('1i')*.29)),font=(FONT,10))
        table.config(style='Stock.Treeview')
        for key,color in [('ok',GREEN),('warn','#9f4219'),('empty','#687c80'),('normal',FG)]:table.tag_configure(key,foreground=color)
        table.tag_configure('stripe',background='#f4f8f8')
        for key,bg in queue95.COLORS.items():table.tag_configure('bg_'+key,background=bg)
        vs=ttk.Scrollbar(pane,command=table.yview);hs=ttk.Scrollbar(pane,orient='horizontal',command=table.xview)
        vs.pack(side='right',fill='y');hs.pack(side='bottom',fill='x')
        table.config(yscrollcommand=vs.set,xscrollcommand=hs.set);table.pack(fill='both',expand=True)
        table.bind('<<TreeviewSelect>>',self.show)
        table.bind('<Double-1>',lambda event:self.details())
        for v in (self.view,self.query):v.trace_add('write',self.fill)
        w.protocol('WM_DELETE_WINDOW',self.close)
        w.update_idletasks();w.grab_set();w.after(120,self.pump);self.refresh()
    def close(self):
        if self.running:
            self.ev.set();self.closing=True;self.msg.config(text='正在结束任务，请稍候…')
        else:
            self.w.destroy()
            self.owner.inspect()
    def selected(self):
        sel=self.table.selection()
        return self.items.get(sel[0]) if sel else None
    def fill(self,*_):
        old=self.table.selection()
        self.table.delete(*self.table.get_children())
        view=self.view.get();query=self.query.get().lower().strip()
        n=0
        self.hidden=shelf.hidden_tags(self.items,self.choices,self.owner.active_tag)
        for tag,x in self.items.items():
            if (tag in self.hidden)!=(view=='已隐藏'):continue
            if query not in (x.label+' '+tag+' '+x.meta.get('note','')).lower():continue
            if view==community.FILTER and not community.badge(x.d):continue
            if view=='已有内容' and x.status=='未下载':continue
            if view=='需处理' and x.status in ('未下载','校验通过','本地一致') and x.update.get('status','内容一致')=='内容一致':continue
            if view=='另存版本' and '-v' not in tag:continue
            if view in inv.POLICY and x.policy!=view:continue
            color='empty' if x.status=='未下载' else 'warn' if x.issues else 'ok' if x.status in ('校验通过','本地一致') else 'normal'
            shade=queue95.tone(x)
            tint='bg_'+shade if shade!='plain' else ('stripe' if n%2 else 'plain')
            self.table.insert('','end',iid=tag,tags=(color,tint),
                values=(tag[:2]+'  '+x.label,x.status,str(x.count)+('/'+str(len(x.rows)) if x.rows else ''),
                        size_text(x.present),x.policy,x.version,x.update.get('status','—'),x.test))
            n+=1
        keys=self.table.get_children()
        if keys:
            preferred=next((k for k in keys if self.items[k].status!='未下载'),keys[0])
            k=self.focus if self.focus in keys else old[0] if old and old[0] in keys else preferred
            self.focus=''
            self.table.selection_set(k);self.table.see(k)
        self.show()
    def show(self,*_):
        x=self.selected()
        self.policy.set(x.policy if x else '');self.test.set(x.test if x else '')
        self.note.set(x.meta.get('note','') if x else '')
        self.controls(x)
        operation,location=layout.display(x)
        if not x:self.info.config(text='当前筛选下没有项目。切换到「全部」可管理未下载项目，切换到「已隐藏」可恢复显示。\n');return
        u=x.update
        tip='上次检查 '+u['at']+'  ·  '+u['detail']+'  ·  另存约 %.2f GB'%(u['size']/1e9) if u else x.d['reason']
        if location:tip=location
        if x.status in ('待续传','待完成核对'):tip='请在首页筛选「待续传」，点击对应项目的「继续下载」。'
        elif x.issues:tip=x.issues[0]
        self.info.config(text='%s   ·   %s   ·   匹配断点 %s   ·   上次校验 %s\n%s'%(x.label,x.d['p'],size_text(x.partial),x.meta.get('verified','未执行'),tip))
    def controls(self,x):
        free=not self.running and not self.readonly
        self.detail_btn.config(state='normal' if x and not self.running else 'disabled')
        self.verify_btn.config(state='normal' if free and x and x.rows and x.status!='记录异常' else 'disabled')
        self.check_btn.config(state='normal' if free and x and x.record and x.d.get('repos') and x.status!='记录异常' else 'disabled')
        self.more_btn.config(state='normal' if free else 'disabled')
        busy='正在处理管理任务，请等待结束。' if self.running else ''
        lock=busy or ('下载期间管理窗口只供浏览，请暂停下载后重新打开。' if self.readonly else '')
        selection='请先选中一个项目。' if not x else ''
        why=lock or selection or ('本地记录异常，请先查看明细。' if x.status=='记录异常' else '')
        tips.note(self.detail_btn,disabled=busy or selection)
        tips.note(self.more_btn,disabled=lock)
        tips.note(self.verify_btn,disabled=why or '还没有可以校验的文件清单。')
        tips.note(self.check_btn,disabled=why or ('尚无下载完成记录。' if not x.record else '此项不支持整仓查新，可在详情查看发布页。'))

    def actions(self,x):
        # The popup is rebuilt for the selection, so inapplicable actions stay out.
        groups=[]
        if x:
            items=[]
            if x.status!='记录异常':items.append(('编辑资料',self.edit))
            if not self.prefs_error and shelf.may_hide(x):
                items.append(('恢复显示' if x.tag in self.hidden else '隐藏选中',self.visibility))
            operation,_=layout.display(x)
            if operation:items.append((operation,self.organize))
            if x.record and x.d.get('repos') and x.update.get('ids') and x.update.get('status') not in (None,'内容一致'):
                items.append(('另存新版',self.stage))
            if items:groups.append(('当前项目',items))
        group=[]
        if any(it.record for it in self.items.values()):group.append(('全部校验',lambda:self.batch(False)))
        if any(it.record and it.d.get('repos') for it in self.items.values()):group.append(('批量查新',lambda:self.batch(True)))
        group.append(('查询新模型',lambda:self.task('查询 DeepSeek 和 Qwen 发布账号',lambda:('release',inv.releases(self.ev)))))
        groups.append(('批量与查新',group))
        groups.append(('库存与迁盘',[('导出库存',self.export),('查重复',self.find_dups),('制作迁盘清单',lambda:self.migrate(True)),('核对迁盘',lambda:self.migrate(False))]))
        return groups

    def dialog(self,title):
        win=tk.Toplevel(self.w)
        win.title(title);win.transient(self.w);win.config(bg=BG,padx=15,pady=12)
        def close(*_):
            win.destroy()
            self.w.grab_set()
        win.protocol('WM_DELETE_WINDOW',close)
        win.bind('<Escape>',close)
        win.grab_set()
        return win,close

    def more(self):
        if self.readonly or self.running:return
        x=self.selected()
        win,close=self.dialog('更多操作')
        if x:tk.Label(win,text=x.tag[:2]+'  '+x.label,bg=BG,fg=FG,wraplength=480,justify='left',font=(FONT,11,'bold')).pack(anchor='w')
        def launch(fn):
            close()
            if self.readonly or self.running or x is not self.selected():return
            fn()
        for title,entries in self.actions(x):
            group=tk.Frame(win,bg='white',padx=12,pady=9);group.pack(fill='x',pady=(9,0))
            tk.Label(group,text=title,bg='white',fg=GREEN,font=(FONT,10,'bold')).pack(anchor='w')
            row=tk.Frame(group,bg='white');row.pack(fill='x',pady=(6,0))
            for label,fn in entries:
                btn=self.owner.button(row,label,lambda action=fn:launch(action),False)
                btn.config(padx=9)
                btn.pack(side='left',padx=(0,5))
        self.owner.button(win,'关闭',close,False).pack(anchor='e',pady=(10,0))

    def edit(self):
        x=self.selected()
        if not x or self.running or self.readonly or x.status=='记录异常':return
        win,close=self.dialog('编辑资料')
        tk.Label(win,text=x.label,bg=BG,fg=FG,font=(FONT,11,'bold'),wraplength=460).pack(anchor='w')
        self.policy.set(x.policy);self.test.set(x.test);self.note.set(x.meta.get('note',''))
        for title,var,values in [('收藏策略',self.policy,inv.POLICY),('试用状态',self.test,inv.TEST),('备注',self.note,None)]:
            row=tk.Frame(win,bg=BG);row.pack(fill='x',pady=(10,0))
            tk.Label(row,text=title,bg=BG,fg=FG,width=9,anchor='w').pack(side='left')
            field=ttk.Combobox(row,state='readonly',textvariable=var,values=values,width=16) if values else ttk.Entry(row,textvariable=var,width=36)
            if values:tips.note(field,'决定本项的长期保留和更新偏好。' if var is self.policy else '记录实际试用结果，不会运行模型。')
            field.pack(side='left',fill='x',expand=True)
        row=tk.Frame(win,bg=BG);row.pack(fill='x',pady=(14,0))
        def commit():
            if x is not self.selected():return
            if self.save(win):close()
        self.owner.button(row,'保存资料',commit).pack(side='right')
        self.owner.button(row,'取消',close,False).pack(side='right',padx=7)

    def alert(self,s):messagebox.showinfo('收藏管理',s,parent=self.w)
    def confirm(self,s):return messagebox.askyesno('收藏管理',s,parent=self.w)
    def visibility(self):
        x=self.selected()
        if not x or self.running or self.readonly or self.prefs_error:return
        hide=x.tag not in self.hidden
        if hide and not self.confirm(x.label+'\n仅隐藏当前收藏盘的列表项，保留文件、记录和维护提醒。确定隐藏吗？'):return
        try:self.choices=shelf.change(self.root,self.items,x.tag,hide)
        except Exception as exc:return self.alert(str(exc))
        if not hide:
            self.query.set('')
            self.focus=x.tag
            self.view.set('全部')
        self.fill()
        self.msg.config(text='已隐藏，切换到「已隐藏」即可恢复。' if hide else '已恢复显示。')
    def organize(self):
        if self.readonly or self.running or self.owner.busy is not None:return
        x=self.selected()
        if not x:return self.alert('请先选中要整理的版本。')
        try:
            plan=layout.preview(x)
            detail=('%s\n\n当前位置\n%s\n\n目标位置\n%s\n\n'
                    '%d 个文件，共 %s。同盘移动，不合并、不覆盖。\n'
                    '请先关闭旧版和占用这些文件的程序。移动后请使用 '+VERSION+' 管理。\n'
                    '会核对文件名、大小和修改时间。完整哈希校验请另点「校验选中」。\n\n确认%s吗？')%(
                    x.label,e.safe(self.root,plan.source),e.safe(self.root,plan.target),
                    x.count,size_text(x.present),plan.operation)
            if messagebox.askyesno(plan.operation+' · 预览',detail,parent=self.w,default='no'):
                self.task(plan.operation,lambda:layout.apply(self.root,plan,self.ev),organizing=True)
        except Exception as exc:self.alert(str(exc))
    def save(self,parent=None):
        if self.running or self.readonly:return False
        x=self.selected()
        if x is None:return
        if x.status=='记录异常':return self.alert('请先查看记录异常。')
        try:
            x.save(policy=self.policy.get(),test=self.test.get(),note=self.note.get()[:2000],edited=inv.today())
            self.fill();self.msg.config(text='已保存到当前收藏目录');return True
        except Exception as ex:messagebox.showerror('未能保存',str(ex),parent=parent or self.w);return False
    def find_dups(self):
        def work():
            data=inv.duplicates(self.items)
            if not data:return '已有记录中未发现相同哈希且大于等于 10 MB 的重复文件。'
            return ('dups',data)
        self.task('查找可能重复的大文件',work)
    def report_window(self,msg):
        import webbrowser
        kind,data=msg
        win=tk.Toplevel(self.w);win.geometry('730x470');win.transient(self.w)
        win.title('新模型 · 发布账号' if kind=='release' else '疑似重复的大文件')
        def close():
            win.destroy();self.w.grab_set()
        win.protocol('WM_DELETE_WINDOW',close);win.grab_set()
        bar=ttk.Frame(win,padding=8);bar.pack(fill='x',side='bottom')
        self.owner.button(bar,'关闭',close,False).pack(side='right')
        if kind=='release':
            rows,problems=data
            tk.Label(win,text='每个账号最多 20 项。创建日期仅作参考，候选项目尚未做收藏评估。\n'+
                     ('\n'.join(problems) if problems else '双击查看仓库。不会自动下载或替换收藏。'),anchor='w',justify='left',padx=10,pady=7).pack(fill='x')
            for org in inv.PUBLISHERS:
                self.owner.button(bar,org+' 主页',lambda o=org:webbrowser.open('https://huggingface.co/'+o),False).pack(side='left',padx=3)
            t=ttk.Treeview(win,columns=('repo','date','status'),show='headings',selectmode='browse',style='Stock.Treeview')
            for k,head,w in [('repo','发布账号 / 仓库',460),('date','创建日期',110),('status','收藏清单',98)]:
                t.heading(k,text=head);t.column(k,width=w)
            scroll=ttk.Scrollbar(win,command=t.yview);scroll.pack(side='right',fill='y');t.config(yscrollcommand=scroll.set)
            t.pack(fill='both',expand=True)
            for j,row in enumerate(rows):t.insert('','end',iid=str(j),values=row)
            def open_selected(event=None):
                if t.selection():webbrowser.open('https://huggingface.co/'+rows[int(t.selection()[0])][0])
            t.bind('<Double-1>',open_selected)
            self.owner.button(bar,'打开所选仓库',open_selected).pack(side='left',padx=5)
        else:
            text=tk.Text(win,wrap='word',font=(FONT,10),padx=12,pady=10)
            sb=ttk.Scrollbar(win,command=text.yview);sb.pack(side='right',fill='y');text.config(yscrollcommand=sb.set)
            text.pack(fill='both',expand=True)
            text.insert('end','仅按记录哈希和现有大小筛选 ≥10 MB 文件。不同版本可能都依赖这些文件，请保留原件。\n')
            for n,paths in data:text.insert('end','\n'+size_text(n)+' × '+str(len(paths))+'\n'+'\n'.join(paths)+'\n')
            text.config(state='disabled')
    def details(self):
        x=self.selected()
        if not x:return
        show_details(self.w,x)
    def export(self):
        try:self.alert('已导出全部项目\n'+str(inv.export(self.root,self.items)))
        except Exception as ex:self.alert(str(ex))
    def migrate(self,create):
        hint=('原盘制作清单，完成后请退出并复制整个 AI-Archive。会更新上一次迁盘清单。' if create else '请在新盘复制完成、尚未续传时进行核对。')
        if self.confirm(hint+'\n\n将逐个读取所有文件，包括未完成分片，可能耗时数小时。现在开始吗？'):
            self.task('制作迁盘清单' if create else '迁盘核对',lambda:inv.move_check(self.root,create,self.ev,self.report))
    def verify(self):
        x=self.selected()
        if x:self.task('本地校验',lambda:inv.verify(x,self.ev,self.report))
    def check(self):
        x=self.selected()
        if x:self.task('正在查询原仓库',lambda:inv.check_update(x,self.ev))
    def batch(self,online):
        targets=[x for x in self.items.values() if x.record and (not online or x.d.get('repos'))]
        if not targets:return self.alert('没有符合条件的完成记录。')
        s='联网查询同一仓库的 main 分支' if online else '完整读取待核对文件，合计 '+size_text(sum(x.total for x in targets))
        if self.hidden.intersection(x.tag for x in targets):s+='（包括已隐藏项目）'
        if not self.confirm('共 %d 项。'%len(targets)+s+'，继续吗？'):return
        def work():
            failed=[];counts=inv.Counter()
            for i,x in enumerate(targets,1):
                e.stopcheck(self.ev);self.events.put(('progress',100*(i-1)/len(targets),'%d/%d  '%(i,len(targets))+x.label))
                try:
                    if online:inv.check_update(x,self.ev);counts[x.update['status']]+=1
                    else:inv.verify(x,self.ev,self.report);counts[x.meta['verdict']]+=1
                except e.Stopped:raise
                except Exception as ex:failed.append(x.label+'  '+str(ex))
            return '  ·  '.join(k+' '+str(v) for k,v in counts.items())+'\n失败 %d 项\n'%len(failed)+'\n'.join(failed[:6])
        self.task('批量检查',work)
    def stage(self):
        x=self.selected()
        if not x:return
        u=x.update
        if not u or u['status']=='内容一致':return self.alert('请先检查更新。内容一致时无需另存。')
        d=inv.edition(inv.base_model(x.d),u['ids'])
        if d['edition'] in self.items:
            self.view.set('已隐藏' if d['edition'] in self.hidden else '全部');self.query.set('');self.table.selection_set(d['edition']);self.table.see(d['edition'])
            return self.alert('该版本已在库存中。如未完成，请在首页筛选「待续传」后点「继续下载」。')
        if self.confirm('按 '+u['at']+' 检查到的提交另存对应文件，约 %.2f GB。\n原收藏会保留。继续吗？'%(u['size']/1e9)):
            self.launch(d)
    def launch(self,d):
        self.w.destroy();self.owner.begin(d['id']-1,d)
    def report(self,n,total,rel):
        now=time.monotonic()
        if now-self.last<.2:return
        self.last=now
        self.events.put(('progress',n*100/max(total,1),'%.1f%%   %s / %s   ·   %s'%(100*n/max(total,1),size_text(n),size_text(total),rel.rsplit('/',1)[-1])))
    def refresh(self):self.task('扫描本地目录',lambda:'')
    def lock(self,active):
        for b in self.buttons:b.config(state='disabled' if active else 'normal')
        if active:
            self.stop.pack(side='right',before=self.msg,padx=5)
            self.progress.pack(fill='x',pady=(3,0))
        else:
            self.stop.pack_forget()
            self.progress.pack_forget()
        self.controls(self.selected())
    def task(self,label,func,organizing=False):
        if self.running:return
        self.running=True;self.lock(True);self.ev.clear();self.last=0;self.msg.config(text=label)
        self.progress['value']=0;protect=self.owner.protect.get() and not self.readonly
        def work():
            try:
                with keep_awake(protect,lambda _:None):
                    result=func()
                    if not organizing:e.stopcheck(self.ev)
                    items,parts=inv.scan(self.root,None if organizing else self.ev)
                    free=shutil.disk_usage(self.root).free
                    self.events.put(('done',(items,parts,free),result))
            except e.Stopped:self.events.put(('cancel',0,'已取消，已完成的记录保留。'))
            except Exception as ex:self.events.put(('error',0,str(ex) or type(ex).__name__))
        threading.Thread(target=work,daemon=True).start()
    def pump(self):
        while not self.events.empty():
            kind,data,msg=self.events.get()
            if kind=='progress':
                self.progress['value']=data;self.msg.config(text=msg);continue
            self.running=False
            if self.closing:self.w.destroy();self.owner.inspect();return
            self.lock(False)
            if kind=='done':
                self.items,self.parts,free=data
                try:
                    self.choices=shelf.load(self.root);self.prefs_error=False
                except Exception:
                    self.choices={k:False for k in self.items};self.prefs_error=True
                if self.focus and self.focus in shelf.hidden_tags(self.items,self.choices,self.owner.active_tag):
                    self.view.set('已隐藏')
                elif self.focus in self.items and self.items[self.focus].status=='未下载':
                    self.view.set('全部')
                self.fill()
                self.stats.config(text='完成 %d 项   ·   已识别 %s   ·   断点 %s   ·   可用 %s'%(
                    sum(bool(x.record) for x in self.items.values()),size_text(sum(x.present for x in self.items.values())),size_text(self.parts),size_text(free)))
                self.progress['value']=100
                self.msg.config(text='双击查看文件明细。编辑资料、整理目录和迁盘工具在「更多操作」中。')
                if self.prefs_error:self.msg.config(text='显示偏好异常，暂时列出全部项目。请检查 _archive_manager/list-visibility.json')
                if self.verify_tag:
                    tag,self.verify_tag=self.verify_tag,''
                    x=self.items.get(tag)
                    if not self.readonly and x and x.status=='齐全待校验' and shelf.available(x):
                        self.task('本地校验 · '+x.label,lambda entry=x:inv.verify(entry,self.ev,self.report))
                    else:self.alert('记录已变化，请检查该项目的最新状态。')
                if isinstance(msg,tuple):self.report_window(msg)
                elif msg:self.alert(msg)
            else:
                self.verify_tag='';self.show()
                self.msg.config(text=msg)
                if kind=='error':messagebox.showerror('操作未完成',msg,parent=self.w)
        self.w.after(130,self.pump)
