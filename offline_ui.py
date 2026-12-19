"""Offline center, main-thread Tk, explicit two-step review for all transfers."""
from version import VERSION
import os,threading,queue,time,webbrowser
import tkinter as tk
import tips100 as tips
from tkinter import ttk,filedialog,messagebox,simpledialog
from assistant_ui import BG,FG,FONT,GREEN,display,textview
from monitor import keep_awake,size_text
import engine as e
import inventory as inv
import vault9 as v
import providers9 as src
import restore9

def pending(p,tag=None):
    keys=dict.fromkeys(k for t,m in p['models'].items() if tag in (None,t) for k in m['missing'])
    return [p['needs'][k] for k in keys if p['states'][k]!='已归档']
def prepare(root,reqs,ev,report):
    bundles=[];skip=[];db=v.read(root)
    for req in reqs:
        e.stopcheck(ev)
        if req.kind=='local':skip.append('手动导入   '+req.title);continue
        try:
            b=src.resolve(req,ev,report)
            rec=v.active(db,req.key)
            if (req.kind in ('source','card','llama') and v.valid(root,rec) and rec['version']==b.version
                and sorted((a.name,a.url,a.digest) for a in b.files)==sorted((f['name'],f['origin'],f.get('expected','')) for f in rec['files'])):
                skip.append('同一发布已存   '+req.title)
            else:bundles.append(b)
        except e.Stopped:raise
        except Exception as ex:skip.append('未解析   '+req.title+'   '+str(ex)[:160])
    return bundles,skip

class Center:
    def __init__(self,owner):
        self.owner=owner;self.root=owner.root;self.reserve=int(owner.reserve.get())*v.GB
        self.q=queue.Queue();self.ev=threading.Event();self.busy=False;self.data=None;self.buttons=[]
        w=self.w=tk.Toplevel(owner.w);w.title('离线保障中心 '+VERSION+'    '+str(self.root));w.config(bg=BG)
        w.geometry('%dx%d'%(min(1090,w.winfo_screenwidth()-40),min(780,w.winfo_screenheight()-85)))
        w.minsize(780,520);w.transient(owner.w);w.protocol('WM_DELETE_WINDOW',self.close)
        bar=tk.Frame(w,bg='#123e41',padx=14,pady=10);bar.pack(fill='x')
        tk.Label(bar,text='离线保障中心',font=(FONT,15,'bold'),fg='white',bg='#123e41').pack(side='left')
        self.total=tk.Label(bar,text='读取本盘…',bg='#123e41',fg='#ccf7ed',font=(FONT,10))
        self.total.pack(side='right')
        row=self.row(w)
        self.btn(row,'刷新',self.refresh);self.btn(row,'补齐全盘缺项',self.all,True);self.btn(row,'预备通用环境',self.common)
        self.btn(row,'复核组件',lambda:self.work(lambda:v.verify(self.root,self.ev,self.report,self.reserve)))
        self.btn(row,'检查更新',self.check)
        tk.Label(row,text='  GGUF 平台',bg=BG,fg=FG).pack(side='left')
        self.profile=ttk.Combobox(row,values=list(v.GFX.values()),width=13,state='readonly');tips.note(self.profile,'选择全盘 GGUF 离线运行的目标平台。调整后需重新核对组件并试跑。');self.profile.pack(side='left',padx=4)
        self.profile.bind('<<ComboboxSelected>>',self.change)
        self.btn(row,'使用说明',self.help)
        foot=self.row(w,'bottom')
        self.stop=ttk.Button(foot,text='停止',command=self.cancel,state='disabled',width=7);self.stop.pack(side='right')
        self.gauge=ttk.Progressbar(foot,length=136);self.gauge.pack(side='right',padx=8)
        self.state=tk.Label(foot,bg=BG,fg=FG,anchor='w');self.state.pack(side='left',fill='x',expand=True)
        self.book=ttk.Notebook(w);self.book.pack(fill='both',expand=True,padx=10,pady=4)
        models,parts,history,log=[tk.Frame(self.book,bg=BG) for _ in range(4)]
        for page,title in zip((models,parts,history,log),('  我的模型  ','  共享组件  ','  版本与回退  ','  更新建议  ')):self.book.add(page,text=title)
        row=self.row(models)
        self.btn(row,'补齐所选模型',self.one,True);self.btn(row,'生成恢复单',self.export)
        self.btn(row,'登记断网实测',self.test);self.btn(row,'解除版本锁',self.unlock)
        self.models=self.table(models,[('已归档模型',350),('建议环境',140),('组件覆盖',98),('实测锁定',95),('保障状态',170)])
        self.info=textview(models,5);self.models.bind('<<TreeviewSelect>>',self.inspect)
        row=self.row(parts)
        self.btn(row,'准备下载 / 更新',self.selected,True);self.btn(row,'导入文件',lambda:self.local(False))
        self.btn(row,'导入目录',lambda:self.local(True));self.btn(row,'发布页',self.page);self.btn(row,'生成组件恢复单',self.export_shared)
        tk.Label(row,text='   可按 Ctrl 多选下载',fg=FG,bg=BG).pack(side='left')
        self.parts=self.table(parts,[('组件及适用环境',335),('默认版本',142),('需要它的模型',110),('文件大小',95),('状态',98),('来源',98)],True)
        self.detail=textview(parts,4);self.parts.bind('<<TreeviewSelect>>',self.describe)
        row=self.row(history)
        self.btn(row,'设为默认版本',self.switch,True);self.btn(row,'恢复此版本',self.restore_old)
        tk.Label(row,text=' 已实测锁定的模型继续使用原组合，版本切换只影响未锁定项。',bg=BG,fg=FG).pack(side='left')
        self.hist=self.table(history,[('组件',300),('版本',170),('归档时间',155),('当前默认',82),('锁定数',74),('内容标识',120)])
        self.hinfo=textview(history,4);self.hist.bind('<<TreeviewSelect>>',self.describe_history)
        row=self.row(log);self.btn(row,'联网检查',self.check);self.btn(row,'读取查新报告',self.last)
        self.preview=[];self.confirm=tk.Button(row,text='确认归档',bg=GREEN,fg='white',relief='flat',padx=14,pady=6,command=self.approve,state='disabled');tips.note(self.confirm,disabled=lambda:'正在处理，请稍候。' if self.busy else tips.WHY['确认归档']);self.confirm.pack(side='right');self.log=textview(log);display(self.log,'本地库存随选盘、下载完成和刷新自动重算。定期检查请在“设置”中的“自动查新”中重新启用。')
        w.grab_set();self.refresh();w.after(80,self.poll)
    def row(self,p,side='top'):
        f=tk.Frame(p,bg=BG);f.pack(side=side,fill='x',padx=8,pady=5);return f
    def btn(self,row,label,fn,primary=False):
        def run():
            if self.busy:return
            try:fn()
            except Exception as ex:self.error(ex)
        b=tk.Button(row,text=label,command=run,bg=GREEN if primary else '#dce9e7',fg='white' if primary else FG,relief='flat',padx=10,pady=6)
        b.pack(side='left',padx=3)
        if label=='检查更新':tips.note(b,tips.HINTS['联网检查'])
        if label=='刷新':tips.note(b,'重新读取本盘离线组件与模型对应的缺项，不联网。')
        self.buttons.append(b)
    def table(self,p,cols,multi=False):
        f=tk.Frame(p);f.pack(fill='both',expand=True,padx=10)
        t=ttk.Treeview(f,columns=list(range(len(cols))),show='headings',height=9,selectmode='extended' if multi else 'browse')
        y=ttk.Scrollbar(f,command=t.yview);y.pack(side='right',fill='y')
        x=ttk.Scrollbar(f,orient='horizontal',command=t.xview);x.pack(side='bottom',fill='x')
        t.config(xscrollcommand=x.set,yscrollcommand=y.set)
        for i,(title,width) in enumerate(cols):t.heading(i,text=title,anchor='w');t.column(i,width=width,minwidth=width//2,anchor='w')
        t.tag_configure('ok',foreground=GREEN);t.tag_configure('wait',foreground='#995409')
        t.pack(fill='both',expand=True);return t
    def pick(self,t):
        if not t.selection():raise e.Invalid('请先选中一行。')
        return t.selection()[0]
    def ask(self,msg):return messagebox.askyesno('请确认',msg,parent=self.w,default='no')
    def error(self,ex):messagebox.showerror('未完成',str(ex) or type(ex).__name__,parent=self.w)
    def help(self):
        messagebox.showinfo('操作顺序','① 先在“收藏管理”校验模型。缺少记录的文件夹不会自动归类。\n② 补齐只处理缺项。系统盘、显卡驱动、容器镜像等请在共享组件中手动导入。可选项目按需保存。\n③ 复核组件并生成恢复单。断网后在干净环境按恢复指南还原，完成实际推理后再登记并锁定。\n④ 库和历史版本合计上限 150 GB。相同内容只存一份。请另做异盘备份。',parent=self.w)
    def refresh(self):
        def scan():
            if not self.root.is_dir():raise e.Invalid('未检测到收藏根目录。请重新接入原盘。')
            return v.plan(self.root,inv.scan(self.root,self.ev)[0],self.ev)
        self.work(scan,self.render)
    def render(self,p):
        self.data=p;db=p['db'];self.total.config(text=v.summary(p));self.profile.set(v.GFX[db['profile']])
        old=[t.selection() for t in (self.models,self.parts,self.hist)]
        for t in (self.models,self.parts,self.hist):t.delete(*t.get_children())
        for t,m in p['models'].items():
            self.models.insert('','end',iid=t,values=(m['x'].label,v.KIND[m['kind']],'%d / %d'%(len(m['pins']),len(m['reqs'])),'已锁' if m['model'] in db['bindings'] else '—',m['state']),tags=('ok' if m['tested'] else 'wait',))
        for k,n in p['needs'].items():
            r=v.active(db,k);users=p['users'].get(k,[])
            self.parts.insert('','end',iid=k,values=(n.title,r['version'][:19] if r else '—',len(users) or '可选',size_text(sum(f['size'] for f in r['files'])) if r else '—',p['states'][k],'手动导入' if n.kind=='local' else '可联网'),tags=('ok' if p['states'][k]=='已归档' else 'wait' if users else '',))
        self.versions={}
        for k,history in db['history'].items():
            for h,r in reversed(list(history.items())):
                iid=k+'-'+h;self.versions[iid]=(k,h)
                self.hist.insert('','end',iid=iid,values=(r['title'],r['version'],r['at'],'是' if db['active'][k]==h else '—',sum(b.get(k)==h for b in db['bindings'].values()),h[:12]))
        for t,before in zip((self.models,self.parts,self.hist),old):
            if t.get_children():
                item=before[0] if before and t.exists(before[0]) else t.get_children()[0];t.selection_set(item);t.see(item)
        display(self.info,'请先下载模型或选中有完整下载记录的收藏根目录。')
        self.inspect();self.describe();self.describe_history()
    def inspect(self,*_):
        if not self.models.selection() or not self.data:return
        p=self.data;t=self.pick(self.models);m=p['models'][t];d=p['db'];test=d['tests'].get(m['model'])
        lines=[m['x'].label+'    '+m['state']+'    '+t]
        for k in m['reqs']:
            n=p['needs'][k];rec=v.active(d,k,m['model'])
            lines.append(('待补 · '+('导入' if n.kind=='local' else '联网') if k in m['missing'] else '已存 · '+rec['version'][:35])+'    '+n.title+'    '+str(len(p['users'][k]))+' 个模型需要')
        if test:lines.append('曾登记 '+test['date']+'    '+test['note'])
        display(self.info,'\n'.join(lines))
    def describe(self,*_):
        if not self.parts.selection():return
        p=self.data;k=self.pick(self.parts);n=p['needs'][k];r=v.active(p['db'],k)
        display(self.detail,n.title+'    '+n.page+'\n关联模型   '+('、'.join(p['models'][t]['x'].label for t in p['users'].get(k,[])) or '可选扩展')+'\n'+('当前默认   '+r['version'] if r else '仅归档组件，具体版本和硬件支持还需验证。')+'\n如已锁定，以模型详情内的版本为准。')
    def describe_history(self,*_):
        if not self.hist.selection():return
        k,h=self.versions[self.pick(self.hist)];r=self.data['db']['history'][k][h]
        display(self.hinfo,r['version']+'\n'+'\n'.join(f['name']+'   '+f['sha']+'   '+f['origin'] for f in r['files']))
    def common(self):
        p=self.data
        self.prepare([r for r in v.common(p['db']['profile']) if p['states'][r.key]!='已归档'])
    def all(self):self.prepare(pending(self.data))
    def one(self):self.prepare(pending(self.data,self.pick(self.models)))
    def selected(self):
        self.pick(self.parts);self.prepare([self.data['needs'][k] for k in self.parts.selection()])
    def prepare(self,reqs):
        if not reqs:raise e.Invalid('没有待补的默认组件。若锁定版本异常，请复核对应文件或解除锁定。')
        note='将联网获取发布清单。组件使用官方源，大小确认后才写入保障库。'
        if any(r.kind=='wheels' for r in reqs):note+='\n将运行本机 pip 的只解析模式。临时目录可能下载依赖并占用系统盘空间，不会安装。'
        if any(r.kind!='local' for r in reqs) and not self.ask(note):return
        self.work(lambda:prepare(self.root,reqs,self.ev,self.report),self.review)
    def review(self,result):
        bundles,skip=result
        n,shared=src.estimate(self.root,bundles)
        lines=['新增最多 '+size_text(n)+'    可复用 '+size_text(shared)+'    磁盘预留 '+size_text(self.reserve)]
        for b in bundles:
            lines.append('\n'+b.req.title+'    '+b.version+'    '+size_text(sum(f.size for f in b.files)))
            for a in b.files:lines.append('   '+a.name+'   '+size_text(a.size)+(' 上限' if a.bounded else '')+'   '+('手动导入' if a.path else '上游哈希' if a.digest else '仅本地哈希'))
        lines+=['',*skip]
        display(self.log,'\n'.join(lines));self.book.select(3)
        if not bundles:return
        v.budget(self.root,n,self.reserve)
        # Permit reading long previews before a decision.
        self.preview=bundles;self.confirm.config(state='normal')
        self.state.config(text='核对列表后点“确认归档”。暂不操作不会下载。')
    def approve(self):
        if not self.preview:return
        bundles=self.preview
        if self.ask('归档所列 %d 个组件并设为默认版本？\n\n旧版保留。手动导入需自行核实来源、版本和完整性。'%(len(bundles))):
            self.work(lambda:src.install(self.root,bundles,self.reserve,self.ev,self.report))
    def local(self,folder):
        n=self.data['needs'][self.pick(self.parts)]
        path=(filedialog.askdirectory if folder else filedialog.askopenfilename)(parent=self.w,title='选择可信文件 · '+n.title)
        if not path:return
        ver=simpledialog.askstring('导入 '+n.title,'请输入已确认的版本及适用平台。目录会按整套组件导入。',parent=self.w)
        if not ver or not ver.strip():return
        self.work(lambda:([src.local_bundle(self.root,n,ver,path,self.ev,self.report)],[]),self.review)
    def page(self):
        link=self.data['needs'][self.pick(self.parts)].page
        if not link:raise e.Invalid('请根据模型原始说明准备此项。')
        webbrowser.open(link)
    def change(self,*_):
        if not self.data or self.busy:return
        key=v.GPU[self.profile.current()]
        if self.ask('切换全盘 GGUF 目标平台？旧文件保留，新平台需重新核对并试跑。'):self.write('profile','',key)
        else:self.profile.set(v.GFX[self.data['db']['profile']])
    def restore_old(self):
        k,h=self.versions[self.pick(self.hist)]
        self.work(lambda:restore9.shared(self.root,[k],self.reserve,self.ev,version=h),self.open_dir)
    def switch(self):
        k,h=self.versions[self.pick(self.hist)]
        if self.ask('切换默认组件？已锁定的实测环境保留。'):self.write('switch',k,h)
    def write(self,action,key,value):
        self.work(lambda:v.update(self.root,self.reserve,action,key,value))
    def unlock(self):
        t=self.pick(self.models)
        if self.ask('解除所选模型的版本锁并清除本次实测标识？先前生成的恢复单保留。'):self.write('unpin',t,'')
    def test(self):
        t=self.pick(self.models);model=self.data['models'][t]
        if model['missing']:raise e.Invalid('请先补齐组件。')
        note=simpledialog.askstring('登记断网实测','仅在已断网恢复并完成实际推理后填写。记录系统、显卡、启动参数和结果。',parent=self.w)
        if note and self.ask('确认本人已经断网实测通过，锁定当前组件组合？'):self.write('test',t,note)
    def export_shared(self):
        self.pick(self.parts);keys=tuple(self.parts.selection())
        self.work(lambda:restore9.shared(self.root,keys,self.reserve,self.ev),self.open_dir)
    def export(self):
        t=self.pick(self.models)
        if self.data['models'][t]['missing'] and not self.ask('尚有缺项，仍生成带缺项说明的恢复单？'):return
        self.work(lambda:restore9.export(self.root,t,self.reserve,self.ev,self.report),self.open_dir)
    def open_dir(self,out):
        if os.name=='nt':os.startfile(str(out))
        messagebox.showinfo('恢复单已保存','请保留整份收藏目录。恢复单只引用原文件。\n'+str(out),parent=self.w);self.refresh()
    def check(self):
        if self.ask('联网检查已存组件的发布元数据？不安装，不自动更新。'):
            self.work(lambda:src.check(self.data,self.ev,lambda s:self.report(0,1,s)),self.show)
    def show(self,text):
        self.book.select(3);display(self.log,text)
    def last(self):
        import watch
        hits=[]
        for name in watch.reports(self.root)[:15]:
            r=watch.load(watch.bucket(self.root),name,{})
            if r.get('offline'):hits.append(r['at']+'\n'+r['offline'])
        self.preview=[];self.confirm.config(state='disabled')
        self.show('\n\n'.join(hits) or '尚无保障报告。请在自动查新中启用离线组件检查。')
    def report(self,n,total,msg):
        if time.monotonic()-self.clock>.18 or n==total:
            self.clock=time.monotonic();self.q.put(('progress',(n,total,msg)))
    def work(self,fn,callback=None):
        if self.busy:return
        self.busy=True;self.preview=[];self.confirm.config(state='disabled')
        self.clock=0;self.cb=callback;self.ev.clear();self.stop.config(state='normal')
        for b in self.buttons:b.config(state='disabled')
        self.profile.config(state='disabled');self.state.config(text='处理中…');protect=self.owner.protect.get()
        def job():
            try:
                with keep_awake(protect,lambda s:None):r=fn()
                self.q.put(('ok',r))
            except e.Stopped as ex:self.q.put(('stop',str(ex)))
            except Exception as ex:self.q.put(('error',ex))
        threading.Thread(target=job,daemon=True).start()
    def cancel(self):
        self.ev.set();self.state.config(text='正在停止，请等待当前文件或连接释放…')
    def poll(self):
        while not self.q.empty():
            kind,r=self.q.get()
            if kind=='progress':
                n,total,msg=r;self.gauge['value']=100*n/max(total,1)
                self.state.config(text=(size_text(n)+' / '+size_text(total)+'   ' if total>1 else '')+msg);continue
            self.busy=False;self.stop.config(state='disabled');self.profile.config(state='readonly')
            for b in self.buttons:b.config(state='normal')
            self.gauge['value']=0;self.state.config(text='扫描核对文件属性，完整内容请点“复核组件”。')
            try:
                if kind=='error':self.error(r)
                elif kind=='stop':self.state.config(text=r or '已停止')
                elif self.cb:self.cb(r)
                elif r:messagebox.showinfo('完成',r,parent=self.w)
                if self.cb is None:self.refresh()
            except Exception as ex:self.error(ex)
        self.w.after(100,self.poll)
    def close(self):
        if self.busy:self.cancel();return
        self.w.destroy();self.owner.inspect()
