# SPDX-License-Identifier: GPL-3.0-only
"""ComfyUI Windows packages. Paths and hashes always come from the built-in catalog."""
import re
import engine as e
from monitor import size_text

PACKAGE_LIMIT=3*10**9
# GitHub Comfy-Org/ComfyUI releases/tags/v0.43.0, assets[].digest -> size (bytes).
# Never reuse an old estimate for a newer archive with the same filename.
ARCHIVE_BYTES={
    '9a26c93ce43a6c277deff1d1a0fc69ca8e039430bad9b96134af560bb201e6cb':1656949572,
    '50dd4f7fd8b08c066f29d0b4f9464fbf63014b413b4c00cf81dbe10362aa593c':1472205875,
    '4928f88e6a8407c4574d4f7d92cfeba020d782edba4a076b7d107ecc98955e50':2039673203,
    'd13bbbd8c747e31b8a3f652bf2c2343333b36d5969f79839b473432780e72d90':1875843184,
    '691dcb5295e73594c6530ff7f3fca8dbe7dfb45114b951328c5dd3df0fff6c6b':1930972692,
}

def archive_size(name,x=None):
    if x and x.status=='校验通过' and x.count and not x.issues:
        return x.total
    return ARCHIVE_BYTES.get(catalog()['gpu'][name][2])

def size_range():
    sizes=[archive_size(name) for name in catalog()['gpu']]
    if not all(sizes):return '大小待核'
    return '%.2f–%.2f GB'%(min(sizes)/1e9,max(sizes)/1e9)

def catalog():
    return e.CAT[8]

def tag_for(spec):
    return '09-v'+spec[2][:16]

def package(tag):
    for label,spec in catalog()['gpu'].items():
        if tag_for(spec)==tag:
            return dict(catalog(),edition=tag,gpu={label:spec})
    raise e.Invalid('无法识别此 ComfyUI 安装包，请核对清单版本。')

def identify(tag,rows):
    if len(rows)==1:
        r=rows[0]
        for label,(path,url,digest) in catalog()['gpu'].items():
            if (r['path'],r['url'],r['digest'])==(path,url,digest):
                if tag in ('09',tag_for((path,url,digest))):return label
    raise e.Invalid('ComfyUI 安装包与内置路径、来源或校验值不匹配，已保留原文件。')

def label_of(x):
    if not x or not x.rows:return ''
    return identify(x.tag,x.rows)

def packages(items):
    old=label_of(items.get('09'))
    for name,spec in catalog()['gpu'].items():
        tag='09' if name==old else tag_for(spec)
        yield name,tag,items.get(tag)

def discover(root,items):
    # Never hash multi-GB files during startup or infer completion from a filename.
    from inventory import Entry
    for name,tag,x in packages(items):
        if x:continue
        d=package(tag)
        rel=d['gpu'][name][0]
        try:
            path=e.safe(root,rel)
            if path.is_file():
                items[tag]=Entry(root,d,tag,present=path.stat().st_size,count=1,status='有文件待认领')
        except (OSError,e.Invalid) as err:
            items[tag]=Entry(root,d,tag,status='文件异常',issues=[str(err)])

def local_file(root,item,gpu):
    if item.get('id')!=9 or gpu not in item.get('gpu',{}):return None
    spec=item['gpu'][gpu]
    if spec!=catalog()['gpu'].get(gpu) or item.get('edition','09') not in ('09',tag_for(spec)):
        raise e.Invalid('ComfyUI 安装包清单已变化。')
    rel,url,h=spec
    path=e.safe(root,rel)
    if path.is_file():return e.File(rel,url,path.stat().st_size,h)
    return None

def job(tag,folder,remaining=()):
    from queue95 import Job
    d=package(tag)
    return Job(8,d,next(iter(d['gpu'])),folder,remaining=tuple(remaining))

def check_sequence(tag,remaining):
    if (not tag.startswith('09-v') or not isinstance(remaining,list) or not remaining
            or len(remaining)>=len(catalog()['gpu']) or not all(isinstance(k,str) for k in remaining)
            or len(set([tag]+remaining))!=len(remaining)+1):
        raise e.Invalid('安装包队列异常。')
    for k in remaining:package(k)
    return tuple(remaining)

def release_info(data):
    tag=data.get('tag_name','')
    if not re.fullmatch(r'v\d+\.\d+\.\d+',tag) or data.get('draft') or data.get('prerelease'):
        raise e.Invalid('未取得可识别的正式版。')
    assets={a['name']:a for a in data['assets'] if a.get('state')=='uploaded' and a.get('size',0)>0}
    result=[]
    for label,(rel,_,h) in catalog()['gpu'].items():
        asset=assets.get(rel.split('/')[-1])
        if not asset:state='未列出同名包'
        elif not re.fullmatch('sha256:[0-9a-f]{64}',asset.get('digest') or ''):state='已发布，哈希待核'
        elif asset['digest']=='sha256:'+h:state='与内置包一致'
        else:state='与内置包不同'
        result.append(label+'    '+state+('    '+size_text(asset['size']) if asset else ''))
    return tag,result

def group(rows,items,jobs,active):
    """One shelf card, with independent entries left intact for the collection."""
    import shelf
    rows[:]=[r for r in rows if not r.tag.startswith('09-v')]
    row=next((r for r in rows if r.tag=='09'),None)
    if not row:return
    entries=[x for _,_,x in packages(items) if x]
    complete=[x for x in entries if shelf.available(x)]
    pending=[x for x in entries if not shelf.available(x)]
    invalid=[x for k,x in items.items() if k.startswith('09') and x.status=='记录异常']
    complete.sort(key=lambda x:x.status=='校验通过')
    row.x=next(iter(invalid+pending+complete),row.x)
    row.active=bool(active and active.startswith('09'))
    if pending or invalid or any(j.j==8 for j in jobs):row.hidden=False
    row.d=dict(catalog(),note='已收藏 %d/%d  ·  选择安装包可单独下载、校验或补齐。'%(len(complete),len(catalog()['gpu'])))
    queued=sum(j.j==8 for j in jobs)
    if queued:row.d['note']='已收藏 %d/%d  ·  队列中 %d 个包  ·  可继续追加'%(len(complete),len(catalog()['gpu']),queued)
    row.d['collected']=len(complete)
    row.d['saved_bytes']=sum(x.total for x in complete)

def bundled_version():
    return next(iter(catalog()['gpu'].values()))[0].split('/')[-2]

def update_report(direct):
    try:
        tag,status=latest(direct)
    except Exception as ex:
        return '无法核实最新正式版，请稍后重试。\n'+str(ex)
    return ('GitHub 正式版 '+tag+'  ·  内置 '+bundled_version()+'\n\n'+'\n'.join(status)
            +'\n\n仅核对发布信息，未更改内置版本或本地文件。')

def latest(direct):
    import json
    from urllib.request import build_opener,ProxyHandler,Request
    url='https://api.github.com/repos/Comfy-Org/ComfyUI/releases/latest'
    if direct:
        opener=build_opener(ProxyHandler({}),e.DirectRedirect())
        response=opener.open(Request(url,headers={'User-Agent':'AI-Archive'}),timeout=15)
    else:response=e.request(url)
    with response as r:
        return release_info(json.loads(r.read(2**20)))

def options(items,jobs):
    # Resolve a legacy 09 task by GPU even before its first plan has been written.
    queued={j.tag:(i,j) for i,j in enumerate(jobs,1) if j.j==8}
    for name,tag,x in packages(items):
        pos,task=queued.get(tag,(0,None))
        if not pos:
            pos,task=next(((i,j) for i,j in queued.values() if j.gpu==name),(0,None))
        eligible=not pos and (not x or (not x.record and x.status not in ('记录异常','文件异常','校验异常'))
                             or (x.record and x.rows and not x.count))
        yield name,tag,x,pos,task,bool(eligible)

def selected_jobs(tags,items,lane,folder):
    from queue95 import Job,MAX
    choices={tag:name for name,tag,_,_,_,ok in options(items,lane.jobs) if ok}
    if not tags or len(set(tags))!=len(tags) or any(t not in choices for t in tags):
        raise e.Invalid('安装包状态已变化，请重新选择。')
    free=MAX-len(lane.jobs)
    if len(tags)>free:raise e.Invalid('队列剩余 %d 个位置，请减少选择。'%free)
    return [Job(8,catalog() if tag=='09' else package(tag),choices[tag],folder,approved=PACKAGE_LIMIT)
            for tag in tags]

def show(a):
    import tkinter as tk
    from tkinter import messagebox
    import shelf,views96,tips100 as tips,tasks91,queue95
    w=tk.Toplevel(a.w)
    version=bundled_version()
    w.title('ComfyUI Windows · '+version)
    w.transient(a.w)
    w.config(bg='white',padx=16,pady=14)
    root=a.root
    def close(*_):
        a.refresh_packages=None
        w.destroy()
    def run(fn):
        if a.root!=root or a.scanning or a.warning=='scan' or a.closing:
            return messagebox.showinfo('安装包','目录已变化或正在刷新，请重新选择。',parent=w)
        close()
        fn()
    def line(text):
        tk.Label(w,text=text,bg='white',fg='#103f42',anchor='w').pack(fill='x',pady=3)
    line('ComfyUI Windows   '+version+'    ·    勾选一个或多个安装包')
    line('每包占一个队列位置。按列表顺序下载并自动校验，已有文件先核对 SHA-256。')
    body=tk.Frame(w,bg='white')
    body.pack(fill='x',pady=6)
    summary=tk.Label(w,bg='white',anchor='w')
    summary.pack(fill='x',pady=4)
    footer=tk.Frame(w,bg='white')
    footer.pack(fill='x',pady=(10,0))
    choices={}
    sizes={}
    def total_text(tags):
        if not tags:return ''
        if not all(sizes.get(t) for t in tags):return '（大小待核）'
        return '（%s）'%size_text(sum(sizes[t] for t in tags))
    def selected():
        return [tag for tag,var in choices.items() if var.get()]
    def update():
        free=queue95.MAX-len(a.lane.jobs)
        tags=selected()
        n=len(tags)
        text='已选 %d 个%s   ·   可补齐 %d 个   ·   队列剩余 %d 个位置'%(n,total_text(tags),len(choices),free)
        if n>free:text+='   请减少选择'
        elif len(choices)>free:text+='   请分批选择'
        summary.config(text=text,fg='#92400e' if n>free else '#103f42')
        ready=not a.scanning and not a.closing and a.warning!='scan'
        add.config(state='normal' if ready and 0<n<=free else 'disabled')
        fill.config(state='normal' if ready and 0<len(choices)<=free else 'disabled')
    def submit(tags):
        try:
            folder=queue95.disk(root)
            jobs=selected_jobs(tags,a.items,a.lane,folder)
            names='、'.join(j.gpu for j in jobs)
            msg=names+'\n\n共 %d 个压缩包%s。已有文件在本地核对，缺少的从 GitHub 下载。每包超过 3 GB 或余量不足时再次询问。'%(len(jobs),total_text(tags))
            if not messagebox.askyesno('确认加入队列',msg,parent=w,default='no'):return
            if a.scanning or a.closing or a.root!=root or a.warning=='scan' or folder!=queue95.disk(root):
                raise e.Invalid('保存位置已变化或正在刷新，请重新选择。')
            jobs=selected_jobs(tags,a.items,a.lane,folder)
        except (e.Invalid,OSError) as exc:
            return messagebox.showinfo('无法加入队列',str(exc),parent=w)
        if a.enqueue(jobs):close()
    add=a.button(footer,'加入所选',lambda:submit(selected()))
    tips.note(add,'一次确认全部勾选项，按列表顺序加到队尾。','请勾选可用的安装包，所选数量不能超过剩余位置。')
    add.pack(side='right')
    fill=a.button(footer,'补齐全部',lambda:submit(list(choices)),False)
    tips.note(fill,'加入所有可补齐的包，跳过已收藏和已排队的包。','没有缺少的包，或剩余位置不足。')
    fill.pack(side='right',padx=6)

    def refresh():
        previously=set(selected())
        choices.clear()
        sizes.clear()
        for child in body.winfo_children():child.destroy()
        for name,tag,x,pos,task,eligible in options(a.items,a.lane.jobs):
            active=bool(pos and task.tag==a.active_tag)
            bg='#d7effd' if active else '#eae7fa' if pos else '#e5f6ee' if shelf.available(x) else '#f4f7f7'
            row=tk.Frame(body,bg=bg,padx=7,pady=5)
            row.pack(fill='x',pady=2)
            status=x.status if x else '未下载'
            if status=='有文件待认领':status='待核对收录'
            if active:status='校验中' if a.checking else '下载中'
            elif pos:status='已暂停' if pos==1 else '队列第 %d 位'%pos
            elif x and x.record and eligible:status='缺失可补下载'
            if eligible:
                var=choices[tag]=tk.BooleanVar(value=tag in previously)
                field=tk.Checkbutton(row,text=name,variable=var,command=update,width=21,anchor='w',
                                     bg=bg,activebackground=bg)
            else:
                field=tk.Label(row,text=name,width=24,bg=bg,anchor='w')
            tips.note(field,catalog()['gpu'][name][0]).pack(side='left')
            tk.Label(row,text=status,width=16,bg=bg,anchor='w').pack(side='left')
            n=sizes[tag]=archive_size(name,x)
            size=tk.Label(row,text=size_text(n) if n else '大小待核',width=11,bg=bg,fg='#103f42',anchor='e')
            tips.note(size,('压缩包大小 %s 字节，解压需额外空间。'%format(n,',') if n else '暂无与该版本对应的文件大小。'))
            size.pack(side='right',padx=(4,6))
            def button(label,fn,tip):
                b=a.button(row,label,fn,False)
                tips.note(b,tip)
                b.pack(side='right',padx=3)
                return b
            if pos:
                if not active:button('移出',lambda t=task.tag:a.remove_waiting(t),'仅移出这个安装包，保留进度和其他任务。')
            elif x and x.record:
                if x.count:
                    button('校验',lambda key=name,entry=x:run(lambda:a.begin(8,entry.d,entry.record,gpu_choice=key)),
                           '仅校验此安装包，不下载。')
                button('打开目录',lambda entry=x:views96.open_item(w,entry),'打开此压缩包所在目录。')
            elif x and x.status in ('记录异常','文件异常'):
                button('查看问题',lambda entry=x:messagebox.showinfo('查看问题','\n'.join(entry.issues),parent=w),'显示文件或记录异常。')
            if not pos and tasks91.eligible(x):
                b=button('取消',lambda t=tag:run(lambda:a.drop_task(t)),'仅取消此安装包，可先预览清理范围。')
                if a.busy is not None:b.config(state='disabled')
        update()
    a.refresh_packages=refresh
    refresh()
    w.protocol('WM_DELETE_WINDOW',close)
    w.bind('<Escape>',close)
    w.grab_set()
