"""Offline, side-effect-free triage. All assistant writes use explicit actions."""
from datetime import date,timedelta
from dataclasses import dataclass
import time,shutil,re
import engine as e
import inventory as inv

STATE=inv.BASE+'assistant-v1.json'
LOG=inv.BASE+'reports'
GB=10**9
LEVELS=('立即处理','近期安排','有空再做')
DEFAULTS={'review':30,'verify':90,'backup':90,'backup_at':'','later':{},'baseline':{},'goal':'稳定可用','guidance':''}
GOALS=('稳定可用','优先节省空间','优先保留历史','优先训练实验')
def parse(s):
    try:return date.fromisoformat(s[:10])
    except (ValueError,TypeError,AttributeError):return None

def settings(root):
    path=e.safe(root,STATE)
    raw=inv.read(path) if path.is_file() else {}
    if not isinstance(raw,dict) or raw.get('format',1)!=1:raise e.Invalid('维护设置版本不兼容，原文件保留。')
    cfg={**DEFAULTS,**raw}
    for k in ('review','verify','backup'):
        if type(cfg[k])!=int or not 1<=cfg[k]<=3650:raise e.Invalid('巡检间隔无效，请检查 '+STATE)
    if not isinstance(cfg['guidance'],str) or len(cfg['guidance'])>600:raise e.Invalid('维护约定无效')
    if cfg['goal'] not in GOALS or not isinstance(cfg['later'],dict) or not isinstance(cfg['baseline'],dict):
        raise e.Invalid('维护设置无效，请检查 '+STATE)
    if cfg['backup_at'] and not parse(cfg['backup_at']):raise e.Invalid('备份日期无效')
    if cfg['backup_at']:cfg['backup_at']=parse(cfg['backup_at']).isoformat()
    cfg['later']=dict(cfg['later'])
    return cfg

def save(root,cfg):
    e.store_json(root,STATE,dict(cfg,format=1))

def due(s,days,today):
    when=parse(s)
    return not when or when>today or (today-when).days>=days

@dataclass(frozen=True)
class Task:
    level:int
    code:str
    tag:str
    title:str
    why:str
    action:str
    key:str
    later:str=''

def gb(n):
    return '%.2f GB'%(n/GB)
def compare_last(base,stats):
    if not base:return '尚无历史基准。保存一次巡检报告，下次可查看变化。'
    try:
        added=sorted(set(stats['records'])-set(base['records']))
        gone=sorted(set(base['records'])-set(stats['records']))
        changed=sorted(k for k in stats['records'] if k in base['records'] and stats['records'][k]!=base['records'][k])
        return ('对比 %s，已识别文件量 %+.2f GB，断点 %+.2f GB。'%(base['day'],(stats['size']-base['size'])/GB,(stats['parts']-base['parts'])/GB)
                +' 新增记录 '+('、'.join(added) or '无')+'，不再识别 '+('、'.join(gone) or '无')+'，清单变化 '+('、'.join(changed) or '无'))
    except (TypeError,KeyError,ValueError):return '上次基准异常，请重新保存巡检报告。'

def evaluate(items,parts,free,reserve,cfg,today=None,busy=None):
    today=today or date.today()
    stats=dict(day=today.isoformat(),size=sum(x.present for x in items.values()),parts=parts,free=free,reserve=reserve,
        records={k:inv.stamp([(r['path'],r['digest'],r['bytes']) for r in x.rows]) for k,x in items.items() if x.record})
    tasks=[];remaining=0;ready=0;rows=[]
    def add(level,code,title,why,action,tag='',signature=''):
        key=inv.stamp([code,tag,signature])
        until=parse(cfg['later'].get(key,''))
        later=until.isoformat() if level>0 and until and until>today else ''
        tasks.append(Task(level,code,tag,title,why,action,key,later))
    limit=max(0,free-reserve)
    if free<=reserve or free<GB:
        add(0,'space','先处理磁盘空间','当前可用 '+gb(free)+'，预留 '+gb(reserve)+'。','暂停大文件下载。换盘前先制作迁盘清单，验证新盘后再续传。')
    known=set()
    for x in items.values():
        if x.record:
            ids=inv.revisions(x.d,x.rows)
            if ids:known.add((x.d['id'],tuple(ids)))
    for tag,x in items.items():
        if x.status=='未下载':continue
        upd=x.update
        verified=str(parse(x.meta.get('verified','')) or '')
        rows.append(dict(编号=tag,项目=x.label,策略=x.policy if x.policy in inv.POLICY else '未知',状态=x.status if x.status in ('校验通过','本地一致','记录异常','文件异常','校验异常','待续传','待完成核对','有文件待认领','齐全待校验') else '未知',
                         已存GB=round(x.present/GB,3),匹配断点GB=round(x.partial/GB,3),
                         清单GB=round(x.total/GB,3),试用=x.test if x.test in inv.TEST else '未知',
                         上次校验=str(parse(verified) or '无'),上次查新=str(parse(upd.get('at')) or '无'),
                         仓库变化=upd.get('status','未查') if upd.get('status') in ('未查','权重有变化','内容一致','配置等变化','仅文档变化','待人工比对') else '未查'))
        mark=stats['records'].get(tag,tag)
        if x.status in ('记录异常','文件异常','校验异常'):
            add(0,'damaged',x.status,'检测到 %d 项异常，先保留现有文件和断点。'%len(x.issues),'在主列表筛选“有异常”并查看问题。先排查盘符和连接，再校验或从备份补回。',tag)
            continue
        if x.status in ('待续传','待完成核对','有文件待认领'):
            need=max(0,x.total-x.present-x.partial)
            remaining+=need
            if x.total and need>limit:
                add(0,'migrate','当前盘难以完成','本项估计还需 '+gb(need)+'，扣除预留后可写 '+gb(limit)+'，差 '+gb(need-limit)+'。','在预留线前暂停，制作迁盘清单，再复制整个 AI-Archive。',tag)
            elif tag!=busy:
                add(1,'resume','核对未完成项目','预计还需 '+gb(need)+'。' if x.total else '旧文件没有匹配的完成记录，不能确认是否完整。',
                    '选择对应另存版本续传。' if '-v' in tag else '主列表选择同一项目，自动匹配来源并续传。',tag,[x.present,x.partial])
            continue
        ready+=1
        if x.status not in ('校验通过','本地一致') or due(verified,cfg['verify'],today):
            add(1,'verify','安排完整性校验','上次维护校验 '+(verified or '未记录')+'，本次将读取 '+gb(x.total)+'。','空闲时运行“校验选中”。下载时的哈希检查与定期复核分开记录。',tag,[mark,verified,x.status])
        if x.test=='有问题':
            add(1,'failed','试用未通过','已标记“有问题”。','先保留旧版，记录运行环境和错误，再小范围复测。',tag,mark)
        elif x.test=='未试用':
            add(2,'test','验证实际可用性','尚未记录成功试用。','用固定样例试跑，记录硬件、运行工具版本和结果。',tag,mark)
        if not x.d.get('repos'):continue
        stale=due(upd.get('at'),cfg['review'],today)
        if x.policy=='跟踪更新' and stale:
            add(1,'review','检查上游变化','上次成功查新 '+str(parse(upd.get('at')) or '未记录')+'。','点击“检查更新”刷新同仓库清单。新系列另看“新模型”。',tag,[mark,upd.get('at')])
        if not stale and upd.get('status') in ('权重有变化','配置等变化','待人工比对'):
            ids=upd.get('ids',[])
            if (x.d['id'],tuple(ids)) in known:continue
            size=upd['size']
            advice='空间不足，先不要另存。' if size>limit else '先读变更说明，确认用途、许可和硬件适配后再决定是否另存。'
            add(1 if x.policy=='跟踪更新' else 2,'update',upd['status'],'整仓另存约 '+gb(size)+'。不代表新版效果更好。',advice,tag,ids)
    if remaining>limit and not any(t.code in ('migrate','space') for t in tasks):
        add(0,'combined','多项续传合计超出可用量','合计还需约 '+gb(remaining)+'，预留后可用 '+gb(limit)+'。','优先完成最需要的项目，其他项目迁盘后再继续。')
    unmatched=max(0,parts-sum(x.partial for x in items.values()))
    if unmatched:
        add(1,'parts','有未归项的断点',gb(unmatched)+' 暂时无法对应到清单。','不要清理 _archive_parts。先核对原下载源和下载版本。',signature=unmatched)
    if (rows or parts) and due(cfg['backup_at'],cfg['backup'],today):
        add(1,'backup','确认独立备份','上次手动确认 '+(cfg['backup_at'] or '未记录')+'。迁盘核对只能说明复制当时一致。','确认另一个独立介质能恢复关键文件后，再登记备份日期。',signature=cfg['backup_at'])
    tasks.sort(key=lambda t:(bool(t.later),t.level,t.tag,t.code))
    delta={}
    base=cfg['baseline']
    if base and parse(base.get('day')) and isinstance(base.get('records'),dict) and all(type(base.get(k))==int for k in ('parts','size')):
        keys=set(stats['records']);old=set(base['records'])
        delta=dict(日期=parse(base['day']).isoformat(),新增记录数=len(keys-old),不再识别数=len(old-keys),
            清单变化数=sum(stats['records'][k]!=base['records'][k] for k in keys&old),
            文件量变化=gb(stats['size']-base['size']),断点变化=gb(stats['parts']-base['parts']))
    return dict(delta=delta,stats=stats,tasks=tasks,rows=rows,changes=compare_last(cfg['baseline'],stats),goal=cfg['goal'],ready=ready,busy=busy)

def inspect(root,reserve,ev=None,busy=None):
    cfg=settings(root)
    items,parts=inv.scan(root,ev)
    return cfg,items,evaluate(items,parts,shutil.disk_usage(root).free,reserve,cfg,busy=busy)

def summary(result):
    s=result['stats'];active=[t for t in result['tasks'] if not t.later]
    return '文件齐全 %d 项   ·   可用 %s   ·   立即处理 %d   ·   近期 %d   ·   稍后 %d'%(result['ready'],gb(s['free']),
            sum(t.level==0 for t in active),sum(t.level==1 for t in active),sum(bool(t.later) for t in result['tasks']))
def postpone(cfg,t,days=7,today=None):
    if t.level==0:raise e.Invalid('紧急事项需先处理，不能隐藏。')
    now=today or date.today()
    later={k:v for k,v in cfg['later'].items() if parse(v) and parse(v)>now}
    if days:later[t.key]=(now+timedelta(days=days)).isoformat()
    else:later.pop(t.key,None)
    return dict(cfg,later=later)
def histories(root):
    folder=e.safe(root,LOG)
    if not folder.is_dir():return []
    return sorted((f.name for f in folder.iterdir() if re.fullmatch(r'\d{8}-\d{6}-\d{9}\.md',f.name)),reverse=True)
def report(root,cfg,result,analysis=''):
    s=result['stats']
    lines=['# AI 收藏维护记录　'+inv.today(),'',summary(result),'',result['changes'],'',
           '维护目标为'+cfg['goal']+'。磁盘预留 '+gb(s['reserve'])+'，已识别文件 '+gb(s['size'])+'，断点 '+gb(s['parts'])+'。',
           '最近独立备份确认日期为 '+(cfg['backup_at'] or '未登记')+'。','', '## 维护事项','']
    for t in result['tasks']:
        lines+=['- '+LEVELS[t.level]+'　'+t.tag+' '+t.title+('　已推迟到 '+t.later if t.later else ''),'  '+t.why+' '+t.action]
    if not result['tasks']:lines.append('本次未发现待办。')
    lines+=['','## 当前库存','']
    for r in result['rows']:lines.append('- '+'　'.join(str(k)+' '+str(v) for k,v in r.items()))
    if analysis:
        # Model output is plain text, never interpreted as active Markdown or commands.
        lines+=['','## Codex 建议（未经执行）','']+['    '+s for s in analysis.splitlines()]
    name=time.strftime('%Y%m%d-%H%M%S-')+('%09d'%(time.time_ns()%10**9))+'.md'
    path=e.safe(root,LOG+'/'+name);path.parent.mkdir(exist_ok=True,parents=True)
    with path.open('x',encoding='utf-8-sig') as fp:fp.write('\n'.join(lines)+'\n')
    save(root,dict(cfg,baseline=s))
    return path
