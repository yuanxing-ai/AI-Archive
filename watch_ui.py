"""UI for manual approval, retention and local scheduling."""
import queue,threading,os,webbrowser
import queue95
import tkinter as tk
import tips100 as tips
from tkinter import ttk,filedialog,messagebox
import watch as w
import local_schedule as sched
import retention
import engine as e
import inventory as inv
import community
import track93
from assistant_ui import FG,BG,FONT,textview,display
from maintenance import gb

DAYS=['周一','周二','周三','周四','周五','周六','周日']
class Review:
    def __init__(self,owner):
        self.owner=owner;self.root=owner.root
        self.ev=threading.Event();self.q=queue.Queue();self.busy=False;self.exiting=False
        self.actions=[];self.findings=[];self.rows=[];self.items={}
        p=self.p=tk.Toplevel(owner.w);p.title('自动查新与版本管理  ·  '+str(self.root))
        p.geometry('%dx%d'%(min(1050,p.winfo_screenwidth()-40),min(715,p.winfo_screenheight()-90)))
        p.minsize(735,500);p.transient(owner.w);p.config(bg=BG)
        bar=self.line(p)
        tk.Label(bar,text='收藏评审',font=(FONT,15,'bold'),fg=FG,bg=BG).pack(side='left')
        self.stop=owner.button(bar,'取消检查',self.ev.set,False);self.stop.pack(side='right');self.stop.config(state='disabled')
        self.btn(bar,'立即检查',self.manual,True,'right')
        self.status=tk.Label(bar,fg=FG,bg=BG,anchor='w');self.status.pack(side='left',expand=True,fill='x',padx=10)
        self.book=ttk.Notebook(p);self.book.pack(fill='both',expand=True,padx=9,pady=6)
        inbox,older,prefs=[tk.Frame(self.book,bg=BG) for _ in range(3)]
        for page,title in zip([inbox,older,prefs],['查新报告与确认下载','旧版管理','定期检查设置']):
            self.book.add(page,text='  '+title+'  ')
        self.focuspage=fp=tk.Frame(self.book,bg=BG)
        self.book.add(fp,text='  权重跟踪  ')
        line=self.line(fp)
        self.btn(line,'立即核对权重和魔搭',self.focuscheck,True)
        self.btn(line,'刷新记录',self.focusload)
        self.btn(line,'标为已读',self.focusread)
        self.btn(line,'打开文件页',self.focusweb)
        self.btn(line,'查看或收藏所选',self.focusget,True)
        self.focusintro=textview(fp,4);self.focusintro.master.pack_configure(expand=False)
        self.focusdetail=self.label(fp)
        self.focustable=self.table(fp,[('编号',55),('跟踪项目',287),('权重状态',117),('来源',150),('容量',95),('提交',92),('检查时间',152)])
        self.focustable.bind('<<TreeviewSelect>>',self.focuswhy)
        self.focusload()
        line=self.line(inbox);self.log=tk.StringVar()
        self.combo=ttk.Combobox(line,textvariable=self.log,state='readonly',width=27)
        tips.note(self.combo,'选择已保存的查新报告，查看当时发现的候选版本。')
        self.combo.pack(side='left');self.combo.bind('<<ComboboxSelected>>',self.load)
        self.btn(line,'复制摘要',self.copy_brief);self.btn(line,'Codex 分析',self.retry)
        self.btn(line,'刷新报告',self.refresh);self.btn(line,'覆盖范围',self.coverage)
        self.intro=textview(inbox,4);self.intro.master.pack_configure(expand=False)
        line=self.line(inbox,'bottom')
        self.btn(line,'确认下载所选版本',self.approve,True)
        self.btn(line,'查看发布页',self.source);self.btn(line,'忽略／恢复此提交',self.ignore)
        self.details=self.label(inbox)
        self.candidates=self.table(inbox,[('来源',100),('建议',115),('模型仓库',360),('本次容量',110),('提交',140)])
        self.candidates.bind('<<TreeviewSelect>>',self.why)
        line=self.line(older)
        self.btn(line,'刷新本盘',self.inventory);self.btn(line,'设为主力',self.promote,True)
        self.btn(line,'查看明细',self.goto)
        self.usage=tk.Label(line,fg=FG,bg=BG);self.usage.pack(side='left',padx=5)
        self.oldinfo=self.label(older)
        self.versions=self.table(older,[('项目',270),('处置建议',128),('当前占用',118),('版本',126),('试用',105),('完整性',121)])
        self.versions.bind('<<TreeviewSelect>>',self.oldwhy)
        saved=sched.config();options=saved.get('options',{})
        self.custom=getattr(owner,'codex_path',options.get('custom'))
        self.day=tk.StringVar(value=DAYS[saved.get('weekday',6)])
        self.hour=tk.StringVar(value='%02d:00'%saved.get('hour',10))
        self.authors=tk.StringVar(value=','.join(options.get('authors',[])) or w.DEFAULT)
        self.offline=tk.BooleanVar(value=options.get("offline",True))
        self.community=tk.BooleanVar(value=options.get('community',True))
        self.weekly_ai=tk.BooleanVar(value=options.get('codex') is True and bool(saved.get('enabled')))
        self.guide=tk.BooleanVar(value=options.get('guidance',False))
        self.schedinfo=tk.Label(prefs,bg='#e3f1ee',fg=FG,padx=12,pady=7,wraplength=680,anchor='w',justify='left')
        self.schedinfo.pack(fill='x')
        line=self.line(prefs)
        for v,choices in [(self.day,DAYS),(self.hour,['%02d:00'%n for n in range(24)])]:
            tips.note(ttk.Combobox(line,textvariable=v,values=choices,state='readonly',width=10),'选择每周检查的星期。需点击“启用／更新每周检查”。' if v is self.day else '按本机时间选择运行时刻。需点击“启用／更新每周检查”。').pack(side='left',padx=5)
        self.btn(line,'启用／更新每周检查',self.enable,True);self.btn(line,'停用计划',self.disable)
        line=self.line(prefs)
        tk.Label(line,text='发布账号',bg=BG,fg=FG).pack(side='left')
        ttk.Entry(line,textvariable=self.authors).pack(side='left',expand=True,fill='x',padx=6)
        line=self.line(prefs)
        tk.Checkbutton(line,text='每周附加 Codex 分析',variable=self.weekly_ai,bg=BG).pack(side='left',padx=4)
        self.btn(line,'选择 Codex 程序',self.executable)
        self.btn(line,'恢复自动检测',self.auto_cli)
        self.btn(line,'Codex 自检',self.diagnose)
        line=self.line(prefs)
        tk.Checkbutton(line,text='附带维护约定（默认关闭）',variable=self.guide,bg=BG).pack(side='left',padx=4)
        tk.Checkbutton(line,text='发现未限制版候选（七个系列）',variable=self.community,bg=BG).pack(side='left',padx=5)
        tk.Checkbutton(line,text='检查离线组件更新（GitHub、PyPI）',variable=self.offline,bg=BG).pack(side='left',padx=5)
        view=textview(prefs,6)
        display(view,'社区扩展涵盖 '+ '、'.join(community.FAMILIES)+'。按系列轮流核对容量和提交，名称匹配只列为候选。\n\n每周一次，按电脑本地时间。请把程序放在固定的本机目录，选择收藏盘后再启用。修改账号、偏好开关、盘符或路径后请重新点启用。每台电脑当前用户只绑定一处目录。\n\n账号之间用逗号分隔。查询 Hugging Face 公开仓库近 30 天创建的候选及本盘已完成仓库和 05 指定四件的更新。每账号取最近 50 条，每轮新仓最多评估 24 个。创建时间不代表正式发布日期。\n\n计划任务每小时仅检查是否到期。登录状态、任务计划及供电条件允许时可在关闭界面后工作。错过的计划只补最近一期。未接盘则等待；实际查询或分析失败后请点立即检查，避免重复扣额度。\n\n默认只做基础查新。仅在勾选每周附加分析并更新计划后，才会定期通过本机 Codex CLI 发送摘要并可能消耗额度。不会自动下载、更新、迁移或删除。')
        self.schedule_status();self.refresh()
        p.protocol('WM_DELETE_WINDOW',self.close);p.update_idletasks();p.grab_set();p.after(150,self.pump)
        self.book.bind('<<NotebookTabChanged>>',self.tab)
    def focusload(self):
        try:data=track93.load(self.root)
        except (ValueError,OSError,e.Invalid):
            data=dict(alerts=['本机跟踪记录读取失败，请检查本机权限或跟踪记录文件。其他收藏功能仍可使用。'])
        self.focusdata=data
        self.owner.sync_releases(data)
        self.focustable.delete(*self.focustable.get_children())
        for n in track93.TAGS:
            tag='%02d'%n;d=e.CAT[n-1];r=data.get('rows',{}).get(tag,{})
            now=r.get('current')
            self.focustable.insert('','end',iid=tag,values=(tag,d['name'],r.get('status','等待权重' if d.get('waiting') else '未检查'),
                r.get('source','待核实'),gb(r['size']) if now and r.get('size') else '—',r['rev'][:8] if now else '—',r.get('at','—')))
        display(self.focusintro,'仅核对公开文件清单，不调用 Codex，不下载权重。每周查新包含本页。下方数字为已匹配的权重文件数。\n'+
             ('\n'.join(data.get('alerts',[])) or '暂无未读提醒。35–39 未下载项核对通过后可在主列表下载。'))
        self.focustable.selection_set('39')
        self.focuswhy()
        self.owner.checked_at=-100
    def focusrow(self):
        item=self.focustable.selection()
        if item:
            tag=item[0]
            return e.CAT[int(tag)-1],self.focusdata.get('rows',{}).get(tag,{})
        return None,{}
    def focuswhy(self,*_):
        d,r=self.focusrow()
        if not d:return
        self.focusdetail.config(text=community.tracked(d)['repos'][0][0]+'\n'+r.get('detail',d['note'])+'\n'+
            ('、'.join(r.get('files',[])[:3]) if r.get('current') else '请点击「立即核对权重和魔搭」获取最新清单。'))
    def focusweb(self):
        d,r=self.focusrow()
        if d:webbrowser.open('https://huggingface.co/'+community.tracked(d)['repos'][0][0]+'/tree/main')
    def focusread(self):
        with sched.exclusive():
            state=track93.load(self.root)
            state['alerts']=[a for a in state.get('alerts',[]) if a not in self.focusdata.get('alerts',[])]
            w.put(w.bucket(self.root),track93.STATE,state)
        self.focusload()
    def focuscheck(self):
        def run():
            with sched.exclusive():return track93.run(self.root,self.ev,lambda s:self.q.put(('progress',s)))
        self.work('focus',run)
    def focusget(self):
        d,r=self.focusrow()
        if not d or not r.get('ready') or not r.get('current'):raise e.Invalid('尚无完整的指定规格，请先核对。')
        if self.owner.busy is not None or self.owner.scanning or self.owner.root!=self.root:raise e.Invalid('请先完成当前任务，确认保存目录。')
        base=community.tracked(d)
        repo,pin,folder=base['repos'][0]
        rev=r['rev']
        version=inv.edition(base,[rev])
        items,_=inv.scan(self.root)
        for x in items.values():
            if not x.rows or retention.family(x.d)!=retention.family(base):continue
            tracked=community.tracked(x.d)
            if inv.revisions(tracked,x.rows)==[rev] or (x.record and x.d['id']==d['id'] and inv.stamp(sorted(
                (v['path'][len(tracked['repos'][0][2])+1:],v['bytes'],v['digest']) for v in x.rows
                if v['path'].lower().endswith(('.gguf','.safetensors','.bin','.pt','.pth','.onnx','.ckpt','.json','.jinja','.tiktoken','.model'))))==r.get('fingerprint')):
                raise e.Invalid('库存或断点已包含该版本或相同权重，请从主列表校验或续传。')
        if version['edition'] in items:raise e.Invalid('另存记录已存在，请先核对。')
        current=items.get('%02d'%d['id'])
        if (track93.supports(d) and current and current.status=='未下载' and
                current.d.get('checked') and not self.owner.direct):
            self.close()
            self.owner.sync_releases(self.focusdata)
            self.owner.locate_model(current.tag)
            return
        first=rev==pin and not d.get('waiting')
        if first and items['%02d'%d['id']].status!='未下载':raise e.Invalid('本项已有文件，请先从主列表核对。')
        if not self.ask(community.badge(d)+d['name']+'\n'+repo+'  '+rev[:12]+'\n'+d['note']+'  约 '+gb(r['size'])+
            '\n模式  '+getattr(self.owner,'routing',queue95.ROUTING)+'  ·  '+r['source']+'\n'+('保存到主列表原目录' if first else '另存至 Versions/'+version['edition'])+
            '\n'+community.EXPLAIN+'\n确认继续？'):return
        self.close();self.owner.begin(d['id']-1,None if first else version)
    def tab(self,*_):
        if self.book.index('current')==1 and not self.busy:self.inventory()
    def line(self,p,side='top'):
        f=tk.Frame(p,bg=BG,padx=10,pady=6);f.pack(fill='x',side=side);return f
    def btn(self,p,text,fn,prime=False,side='left'):
        def call():
            try:fn()
            except Exception as ex:self.error(ex)
        b=self.owner.button(p,text,call,prime);b.pack(side=side,padx=3);self.actions.append(b)
    def label(self,p):
        label=tk.Label(p,bg='white',fg=FG,justify='left',anchor='w',wraplength=696,padx=10,pady=6,height=4)
        label.pack(fill='x',side='bottom',padx=9);return label
    def table(self,p,cols):
        box=tk.Frame(p);box.pack(fill='both',expand=True,padx=10,pady=6)
        ttk.Style(self.p).configure('Review.Treeview',rowheight=32,font=(FONT,10))
        tree=ttk.Treeview(box,columns=[a for a,b in cols],height=7,show='headings',selectmode='browse',style='Review.Treeview')
        for name,width in cols:
            tree.heading(name,text=name,anchor='w');tree.column(name,width=width,minwidth=width,anchor='w')
        for orient,side,fill in [('horizontal','bottom','x'),('vertical','right','y')]:
            sb=ttk.Scrollbar(box,orient=orient,command=tree.xview if fill=='x' else tree.yview)
            sb.pack(side=side,fill=fill);tree.configure(**{fill+'scrollcommand':sb.set})
        tree.pack(fill='both',expand=True);return tree
    def error(self,ex):messagebox.showerror('操作未完成',str(ex),parent=self.p)
    def ask(self,s):return messagebox.askyesno('请确认',s,parent=self.p,default='no')
    def opts(self,weekly=False):
        use=weekly and bool(self.weekly_ai.get())
        return dict(spotlight=True,codex=use,offline=bool(self.offline.get()),community=bool(self.community.get()),authors=w.accounts(self.authors.get()),custom=self.custom if use else None,guidance=use and bool(self.guide.get()),floor=int(self.owner.reserve.get())*10**9)
    def executable(self):
        s=filedialog.askopenfilename(parent=self.p,title='选择可信的 codex.exe',filetypes=[('Codex','codex.exe')])
        if s:w.bridge.find_cli(s);self.custom=s;self.owner.codex_path=s;self.schedule_status()
    def auto_cli(self):
        self.custom=None;self.owner.codex_path=None;self.schedule_status()
        self.diagnose()
    def diagnose(self):
        custom=self.custom
        self.work('diagnostic',lambda:w.bridge.diagnose(custom,self.ev))
    def copy_brief(self):
        if not self.current:raise e.Invalid('请先选择一份查新报告。')
        text=w.brief(self.current)
        if self.ask('将复制本报告中的公开仓库名、版本、体积和变化类型。候选列表可能透露个人兴趣，请检查后再分享。不会自动发送。\n\n'+text[:300]+('…' if len(text)>300 else '')+'\n\n确认复制到剪贴板吗？'):
            self.p.clipboard_clear();self.p.clipboard_append(text)
            self.status.config(text='摘要已复制，未发送。')
    def retry(self):
        if not self.current or self.current.get('ai') is not False:raise e.Invalid('请选择一份尚无 Codex 结论的基础报告。')
        name=self.log.get()
        opts=dict(custom=self.custom,guidance=bool(self.guide.get()),floor=int(self.owner.reserve.get())*10**9)
        if not self.ask('复用 '+self.current.get('source_at',self.current['at'])+' 的候选数据，不重新查询仓库。将按当前库存与磁盘空间分析，跳过已收藏或已忽略的版本。'
                        '\n\n通过本机 Codex CLI 发送库存摘要、候选元数据'+('和维护约定' if opts['guidance'] else '')+'。可能联网并消耗额度。原报告保留，不会下载。确认调用一次 Codex 吗？'):return
        def run():
            with sched.exclusive():return w.retry_analysis(self.root,name,opts,self.ev,lambda s:self.q.put(('progress',s)))
        self.work('review',run)
    def schedule_status(self):
        c=sched.config();last=w.load(w.home(),'status.json',{})
        state=('已配置　%s %02d:00　%s'%(DAYS[c['weekday']],c['hour'],c['path'])) if c.get('enabled') else '尚未启用每周检查'
        self.status.config(text=state)
        mode='基础查新 + Codex' if c.get('enabled') and c.get('options',{}).get('codex') is True else '基础查新（无需 Codex）'
        self.schedinfo.config(text=state+'  ·  '+mode+'\n修改后请重新启用计划。最近计划运行　'+last.get('at','暂无')+' '+last.get('msg',''))
    def consent(self,auto,opts):
        title=('创建每%s %s 的 Windows 查新计划，替换当前用户的原计划。'%(self.day.get(),self.hour.get()) if auto else '立即进行一次基础查新。')
        details=title+'\n将联网查询 HF、魔搭等公开清单，含 05、28、35–39 权重跟踪。即使使用 Domestic，查新也可能访问 HF 官网。'
        details+='\n收藏目录　'+str(self.root)+'\n发布账号　'+', '.join(opts['authors'])
        if opts.get('community'):details+='\n包含社区系列搜索和 26–38 项版本比对。'
        if opts.get('offline'):details+='\n包含离线组件公开版本查询。'
        if opts.get('codex') is True:
            details+='\n\n每周附加 Codex 分析，会通过本机 CLI 发送模型名、维护目标、容量、试用与版本状态、候选元数据'
            if opts.get('offline'):details+='、离线组件摘要'
            if opts.get('guidance'):details+='、维护约定'
            details+='。可能消耗云端额度。'
        else:
            details+='\n\n仅生成本地基础报告，不调用 Codex，也不向 AI 服务发送库存摘要。'
        return self.ask(details+'\n不会自动下载、替换或删除模型。确认继续吗？')
    def enable(self):
        opts=self.opts(weekly=True)
        if self.consent(True,opts):
            sched.enable(self.root,opts,DAYS.index(self.day.get()),int(self.hour.get()[:2]));self.schedule_status()
    def disable(self):
        if self.ask('停用本机的每周查新？历史报告保留，已经开始的分析可能仍会完成。'):
            try:sched.disable()
            finally:self.schedule_status()
    def manual(self,discover_only=False):
        opts=self.opts()
        if discover_only:
            opts.update(discover_only=True,spotlight=False,offline=False,codex=False)
            scope='、'.join(opts['authors'])+(' 和社区关键词' if opts['community'] else '')
            if not self.ask('在 Hugging Face 查找近 30 天发布、尚未列入清单或收藏的模型。\n范围包括 '+scope+
                            '。可在「定期检查设置」调整。\n只查公开元数据，可能使用代理流量。不调用 Codex，不下载模型。开始吗？'):return
        elif not self.consent(False,opts):return
        def run():
            with sched.exclusive():return w.research(self.root,opts,self.ev,lambda s:self.q.put(('progress',s)))
        self.work('review',run)
    def refresh(self):
        names=w.reports(self.root);self.combo.config(values=names);self.log.set(names[0] if names else '');self.load()
        self.schedule_status()
    def load(self,*_):
        self.candidates.delete(*self.candidates.get_children());self.findings=[];self.details.config(text='');self.current={}
        if not self.log.get():
            display(self.intro,'暂无报告。可点“立即检查”试跑，或在“定期检查设置”中启用每周基础查新。\n所有候选均需单独确认。');return
        try:
            r=self.current=w.load(w.bucket(self.root),self.log.get(),{})
            self.findings=r['findings'];self.ignored=w.load(w.bucket(self.root),'ignored.json',{})
            label=r['at']+('（复用 '+r['source_at']+'）' if r.get('source_at') else '')
            display(self.intro,'%s　已比对 %d 份记录　来源异常 %d 项　%s\n%s'%(label,r['checked'],len(r['problems']),'Codex 已分析' if r['ai'] else '新模型发现' if r.get('discover_only') else '基础查新' if r.get('mode')=='basic' else '基础报告 · AI 未完成',r['summary']+'\n'+r.get('offline','')+'\n'+'\n'.join(r.get('warnings',[]))))
            for j,f in enumerate(self.findings):
                self.candidates.insert('','end',iid=str(j),values=(f['kind'],'已忽略' if w.key(f) in self.ignored else f['rating'],
                     community.report_badge(f)+' + '.join(f['repos']),gb(f['size']),'+'.join(x[:9] for x in f['ids'])))
            if self.findings:self.candidates.selection_set('0')
            self.why()
        except Exception as ex:self.error(ex)
    def coverage(self):
        r=self.current
        if r:messagebox.showinfo('覆盖范围','对比了 %d 项尚未下载的社区清单。\n'%r.get('community_tracked',0)+'社区扩展查询成功 %d 次，去重后命中 %d 个名称候选。\n'%(r.get('community_searches',0),r.get('community_hits',0))+'成功读取 %d / %d 个账号。受上限影响另有 %d 项未展开。\n未自动检查的文件包　%s\n%s'%(r['success'],len(r['authors']),r['extra'],'、'.join(r['skipped']) or '无','\n'.join(r['problems'][:16])),parent=self.p)
    def selected(self):
        sel=self.candidates.selection()
        return self.findings[int(sel[0])] if sel else None
    def why(self,*_):
        f=self.selected()
        if f:self.details.config(text=('上期已出现　' if f.get('previous') else '')+f['detail']+'　'+('当时空间允许' if f['space'] else '当时空间不足')+'\n'+f['reason'][:180])
    def source(self):
        f=self.selected()
        if f:
            w.plan_for_review(f)
            for r,h in zip(f['repos'],f['ids']):webbrowser.open('https://huggingface.co/'+r+'/tree/'+h)
    def ignore(self):
        f=self.selected()
        if f:
            k=w.key(f)
            if k in self.ignored:self.ignored.pop(k)
            else:self.ignored[k]=inv.today()
            w.put(w.bucket(self.root),'ignored.json',self.ignored);self.load()
    def approve(self):
        f=self.selected()
        if not f:return
        if f.get('review_only'):raise e.Invalid('规格混合或缺少主权重，请先查看发布页。不会下载整个仓库。')
        if self.owner.busy is not None:raise e.Invalid('请先在主窗口暂停当前下载。')
        if w.key(f) in self.ignored:raise e.Invalid('请先恢复这项建议。')
        d=w.plan_for_review(f)
        items,_=inv.scan(self.root)
        if d['edition'] in items or any(x.record and retention.family(x.d)==retention.family(d) and inv.revisions(x.d,x.rows)==f['ids'] for x in items.values()):
            raise e.Invalid('该版本已有记录或断点。请在主列表核对记录，需续传时回首页筛选「待续传」。')
        current=items.get('%02d'%d['id'])
        if (current and current.status=='未下载' and current.d.get('checked')
                and current.d['checked']['rev']==f['ids'][0] and not self.owner.direct):
            self.close()
            self.owner.inspect()
            self.owner.locate_model(current.tag)
            return
        count=sum(bool(x.record) and retention.family(x.d)==retention.family(d) for x in items.values())
        scope='确认另存 InfiniteTalk · '+d['note'] if d.get('id')==20 else '确认仅另存 '+d['note']+'？' if d.get('focus93') else '确认另存 05 的四个指定文件？' if d.get('keep_names') else '确认另存根目录 Safetensors 主模型及配套文件？' if community.scoped(d) else '确认另存整个仓库？'
        if community.report_badge(f):scope+='\n'+community.EXPLAIN
        if self.ask(scope+'\n\n'+'\n'.join(r+'　'+h[:12] for r,h in zip(f['repos'],f['ids']))+
                    '\n报告估计 '+gb(f['size'])+'，当前同仓已有 %d 版。'%count+('\n已有至少两版，建议先评估旧版。' if count>=2 else '')+
                    '\n下载到 '+str(self.root/'Versions'/d['edition'])+'\n保留原版，获取清单后将再次确认容量。'):
            self.close();self.owner.begin(d['id']-1,d)
    def inventory(self):
        def run():
            items,_=inv.scan(self.root,self.ev)
            return items,retention.review(items)
        self.work('versions',run)
    def selected_old(self):
        s=self.versions.selection()
        return self.rows[int(s[0])] if s else None
    def oldwhy(self,*_):
        r=self.selected_old()
        if r:self.oldinfo.config(text=r['why']+'\n迁出前核对依赖和备份。这里仅展示建议，不执行删除。')
    def promote(self):
        r=self.selected_old()
        if not r:return
        if self.owner.busy is not None:raise e.Invalid('请先暂停下载。')
        if self.ask('将 '+r['name']+' 设为该仓库主力版？今天起重新计算 14 天观察期。'):
            retention.save_primary(inv.scan(self.root)[0][r['tag']]);self.inventory()
    def goto(self):
        if self.busy:return
        from dashboard import show_details
        r=self.selected_old()
        if r:show_details(self.p,self.items.get(r['tag']))
    def work(self,kind,fn):
        if self.busy:return
        self.ev.clear();self.busy=True;self.status.config(text='正在核对…');self.stop.config(state='normal')
        for b in self.actions:b.config(state='disabled')
        from monitor import awake_task
        @awake_task
        def job():
            try:self.q.put((kind,fn()))
            except e.Stopped:self.q.put(('cancel',None))
            except Exception as ex:self.q.put(('error',str(ex)))
        threading.Thread(target=job,daemon=True).start()
    def close(self):
        if self.busy:self.ev.set();self.exiting=True
        else:self.p.destroy()
    def pump(self):
        while not self.q.empty():
            kind,data=self.q.get()
            if kind=='progress':self.status.config(text=data);continue
            self.busy=False
            if self.exiting:self.close();return
            self.stop.config(state='disabled')
            for b in self.actions:b.config(state='normal')
            self.status.config(text='已完成' if kind in ('review','versions') else '未完成')
            if kind=='error':self.error(data)
            elif kind=='diagnostic':
                self.status.config(text='本机自检结束')
                messagebox.showinfo('Codex 自检结果',data,parent=self.p)
            elif kind=='focus':
                self.focusload()
                self.status.config(text='核对完成  ·  新提醒 %d  ·  查询未完成 %d'%(len(data['new']),sum(not r.get('current') for r in data['rows'].values())))
            elif kind=='review':self.book.select(0);self.refresh();self.focusload()
            elif kind=='versions':
                self.items,self.rows=data;self.versions.delete(*self.versions.get_children());self.oldinfo.config(text='')
                for j,r in enumerate(self.rows):
                    x=self.items[r['tag']]
                    self.versions.insert('','end',iid=str(j),values=(x.label,r['kind'],gb(r['size']),x.version,x.test,x.status))
                if self.rows:self.versions.selection_set('0')
                self.usage.config(text='可评估迁出项共 '+gb(sum(r['size'] for r in self.rows if r['possible'])))
        self.p.after(150,self.pump)
