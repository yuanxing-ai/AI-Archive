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
import views96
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
        self.choices={};self.prefs_error=False
        self.owner=owner;self.root=owner.root;self.items={};self.entries={};self.parts=0
        self.readonly=owner.busy is not None
        self.ev=threading.Event();self.events=queue.Queue();self.running=False;self.closing=False
        w=self.w=tk.Toplevel(owner.w)
        w.title('我的收藏  ·  '+str(self.root))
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
        tk.Label(head,text='我的收藏',fg='white',bg='#123e41',font=(FONT,15,'bold')).pack(side='left',padx=5)
        self.check_btn=b(head,'批量查新',lambda:self.batch(True),True)
        self.verify_btn=b(head,'全部校验',lambda:self.batch(False))
        self.tools_btn=b(head,'工具',self.tools)
        self.stats=tk.Label(head,fg='#c3eee2',bg='#123e41',anchor='e')
        self.stats.pack(side='right',padx=4,fill='x',expand=True)
        line=strip()
        self.query=tk.StringVar()
        ttk.Label(line,text='搜索').pack(side='left',padx=(10,3))
        ttk.Entry(line,textvariable=self.query,width=17).pack(side='left',padx=(0,5))
        b(line,'刷新',self.refresh,readonly=True)
        self.detail_btn=b(line,'查看明细',self.details,readonly=True)
        self.open_btn=b(line,'打开模型目录',self.folder,True,readonly=True)
        ttk.Label(line,text='双击打开目录，右键校验或编辑资料').pack(side='right')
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
        cols=[('收藏项目',270),('本地状态',110),('容量',98),('本地版本',110),('检查结果',125),('操作',104)]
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
        table.bind('<Double-1>',self.double_click)
        table.bind('<ButtonRelease-1>',self.click)
        table.bind('<Button-3>',self.context)
        table.bind('<Return>',lambda _:self.folder())
        table.bind('<Shift-F10>',self.context)
        self.query.trace_add('write',self.fill)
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
        self.active_tag=self.owner.active_tag
        self.entries=views96.complete(self,self.query.get())
        for n,(tag,x) in enumerate(self.entries.items()):
            color='ok' if x.status in ('校验通过','本地一致') else 'normal'
            shade=queue95.tone(x)
            tint='bg_'+shade if shade!='plain' else ('stripe' if n%2 else 'plain')
            self.table.insert('','end',iid=tag,tags=(color,tint),
                values=(tag[:2]+'  '+x.label,x.status,size_text(x.present),x.version,
                        x.update.get('status','未检查') if x.d.get('repos') else '—',self.action_label(x)))
        keys=self.table.get_children()
        if keys:
            k=self.focus if self.focus in keys else old[0] if old and old[0] in keys else keys[0]
            self.focus=''
            self.table.selection_set(k);self.table.see(k)
        self.show()
    def show(self,*_):
        x=self.selected()
        self.policy.set(x.policy if x else '');self.test.set(x.test if x else '')
        self.note.set(x.meta.get('note','') if x else '')
        self.controls(x)
        operation,location=layout.display(x)
        if not x:self.info.config(text='没有匹配的收藏。未下载、待续传和异常项请查看主列表。');return
        u=x.update
        tip='上次检查 '+u['at']+'  ·  '+u['detail']+'  ·  另存约 %.2f GB'%(u['size']/1e9) if u else x.d['reason']
        if location:tip=location
        if x.status in ('待续传','待完成核对'):tip='请在首页筛选「待续传」，点击对应项目的「继续下载」。'
        elif x.issues:tip=x.issues[0]
        self.info.config(text='%s   ·   %s   ·   匹配断点 %s   ·   上次校验 %s\n%s'%(x.label,x.d['p'],size_text(x.partial),x.meta.get('verified','未执行'),tip))
    def controls(self,x):
        free=not self.running and not self.readonly
        self.detail_btn.config(state='normal' if x and not self.running else 'disabled')
        self.open_btn.config(state='normal' if x and not self.running else 'disabled')
        self.verify_btn.config(state='normal' if free and self.saved() else 'disabled')
        self.check_btn.config(state='normal' if free and any(x.d.get('repos') for x in self.saved()) else 'disabled')
        self.tools_btn.config(state='normal' if free else 'disabled')
        reason='任务运行中，我的收藏只供浏览。' if not free else '没有适用的已下载项目。'
        for btn in (self.verify_btn,self.check_btn,self.tools_btn):tips.note(btn,disabled=reason)
        for btn in (self.detail_btn,self.open_btn):tips.note(btn,disabled='请先选中已下载的收藏。')

    def saved(self):
        self.active_tag=self.owner.active_tag
        return list(views96.complete(self).values())

    def action_label(self,x):
        if not x or not x.d.get('repos') or self.readonly:return '—'
        if x.update.get('ids') and x.update.get('status') in ('权重有变化','配置等变化'):
            return '下载新版'
        return '检查更新'

    def folder(self):
        x=self.selected()
        if x and not self.running:views96.open_item(self.w,x)

    def click(self,event):
        if self.running or self.readonly or self.table.identify_column(event.x)!='#6':return
        tag=self.table.identify_row(event.y)
        if tag not in self.entries:return
        self.table.selection_set(tag)
        label=self.action_label(self.entries[tag])
        if label=='下载新版':self.stage()
        elif label=='检查更新':self.check()

    def double_click(self,event):
        if self.table.identify_column(event.x)!='#6' and self.table.identify_row(event.y):self.folder()

    def item_actions(self,x):
        if not x or self.readonly or self.running:return []
        actions=[('校验选中',self.verify),('编辑资料',self.edit)]
        if x.d.get('repos'):actions.append(('检查更新',self.check))
        operation,_=layout.display(x)
        if operation:actions.append((operation,self.organize))
        return actions

    def tool_actions(self):
        return [('导出库存',self.export),('查重复',self.find_dups),
                ('制作迁盘清单',lambda:self.migrate(True)),('核对迁盘',lambda:self.migrate(False)),
                ('查询新模型',lambda:self.task('查询 DeepSeek 和 Qwen 发布账号',lambda:('release',inv.releases(self.ev))))]

    def menu(self,actions,x,y):
        if self.running or self.readonly or not actions:return
        if hasattr(self,'popup'):self.popup.destroy()
        menu=self.popup=tk.Menu(self.w,tearoff=False)
        for title,fn in actions:menu.add_command(label=title,command=fn)
        try:menu.tk_popup(x,y)
        finally:
            if self.w.winfo_exists() and self.w.grab_current() in (None,menu):self.w.grab_set()

    def tools(self):
        b=self.tools_btn
        self.menu(self.tool_actions(),b.winfo_rootx(),b.winfo_rooty()+b.winfo_height())

    def context(self,event):
        if event.num==3:
            tag=self.table.identify_row(event.y)
            if tag not in self.entries:return
            self.table.selection_set(tag)
        self.menu(self.item_actions(self.selected()),event.x_root,event.y_root)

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

    def alert(self,s):messagebox.showinfo('我的收藏',s,parent=self.w)
    def confirm(self,s):return messagebox.askyesno('我的收藏',s,parent=self.w,default='no')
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
        targets=[x for x in self.saved() if not online or x.d.get('repos')]
        if not targets:return self.alert('没有符合条件的完成记录。')
        s='联网查询同一仓库的 main 分支' if online else '完整读取待核对文件，合计 '+size_text(sum(x.total for x in targets))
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
        if self.running or self.action_label(x)!='下载新版':return
        u=x.update
        try:d=inv.edition(inv.base_model(x.d),u['ids'])
        except (e.Invalid,TypeError,ValueError):return self.alert('版本记录不完整，请右键重新检查更新。')
        if d['edition'] in self.items:
            self.alert('该版本已有记录。请在主列表查看或继续下载。')
            self.close()
            return self.owner.locate_model(d['edition'])
        if self.confirm(x.label+'  ·  '+u['ids'][0][:8]+'\n按 '+u['at']+' 检查到的提交另存对应文件，约 %.2f GB。\n原收藏会保留。继续吗？'%(u['size']/1e9)):
            self.launch(d)
    def launch(self,d):
        self.w.destroy();self.owner.begin(d['id']-1,d)
    def report(self,n,total,rel):
        now=time.monotonic()
        if now-self.last<.2:return
        self.last=now
        self.events.put(('progress',n*100/max(total,1),'%.1f%%   %s / %s   ·   %s'%(100*n/max(total,1),size_text(n),size_text(total),rel.rsplit('/',1)[-1])))
    def refresh(self):self.task('扫描本地目录',lambda:'',scanning=True)
    def lock(self,active):
        for b in self.buttons:b.config(state='disabled' if active else 'normal')
        if active:
            self.stop.pack(side='right',before=self.msg,padx=5)
            self.progress.pack(fill='x',pady=(3,0))
        else:
            self.stop.pack_forget()
            self.progress.pack_forget()
        self.controls(self.selected())
    def task(self,label,func,organizing=False,scanning=False):
        if self.running or (self.readonly and not scanning):return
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
                self.fill()
                saved=self.saved()
                self.stats.config(text='已收藏 %d 项   ·   %s   ·   可用 %s'%(
                    len(saved),size_text(sum(x.present for x in saved)),size_text(free)))
                self.progress['value']=100
                self.msg.config(text='单击操作列检查更新或另存新版。迁盘和导出在「工具」中。')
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
