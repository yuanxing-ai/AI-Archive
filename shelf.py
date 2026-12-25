"""Per-archive presentation of built-ins and downloaded editions, keyed by inventory tag."""
import re
from dataclasses import dataclass
import engine as e
import inventory as inv
import community

PREFS=inv.BASE+'list-visibility.json'
REPLACEMENT='00-vdc9c57c13b367e84'
READY=('校验通过','本地一致','齐全待校验')
FILTERS=['全部','未下载','队列中','待续传','待校验','已收藏','有异常','查新有变化','已隐藏']
ANY='不限条件'
SOURCES=('魔搭全量','魔搭大文件','魔搭快照')
def groups(direct):
    return [ANY,'清单推荐',community.FILTER,'魔搭全量','魔搭快照' if direct else '魔搭大文件',
            '权重跟踪','另存版本','训练备选','原有 20 项']

def load(root):
    path=e.safe(root,PREFS)
    if not path.exists():return {}
    if not path.is_file() or path.stat().st_size>1048576:raise e.Invalid('显示偏好文件异常')
    data=inv.read(path)
    if not isinstance(data,dict) or data.get('schema')!=1 or not isinstance(data.get('choices'),dict):
        raise e.Invalid('显示偏好格式不受支持')
    choices=data['choices']
    if any(not re.fullmatch(r'\d\d(?:-v[a-f0-9]{16})?',key) or type(val) is not bool for key,val in choices.items()):
        raise e.Invalid('隐藏设置中有无法识别的项目')
    return choices

def available(x):
    return bool(x and x.record and x.status in READY and not x.issues and x.count==len(x.rows) and x.count)

def may_hide(x):
    return bool(x and (available(x) or (x.status=='未下载' and not (x.count or x.partial or x.record or x.rows or x.issues))))

def may_hide_tag(items,tag):
    if not may_hide(items.get(tag)):return False
    if tag=='09':
        return all(may_hide(x) for key,x in items.items() if key.startswith('09-v'))
    return True

def hidden_tags(items,choices,active=None):
    # The known 1017 -> 1214 transition is deliberately narrow. Other families
    # require an explicit preference. A newly detected issue overrides hiding.
    newer=items.get(REPLACEMENT)
    auto=available(newer) and newer.status=='校验通过'
    hidden={key for key,x in items.items() if key!=active and may_hide(x) and
            choices.get(key,auto and key=='11' and x.status=='未下载')}
    # All ComfyUI packages share one visibility preference on the current disk.
    if '09' in hidden:
        if (active and active.startswith('09-v')) or not may_hide_tag(items,'09'):
            hidden.discard('09')
        else:
            hidden.update(key for key in items if key.startswith('09-v'))
    return hidden

def change(root,items,tag,hide):
    x=items.get(tag)
    if not x or x.root!=root or not root.is_dir():raise e.Invalid('收藏盘已变化，请重新选择保存位置。')
    if hide and not may_hide_tag(items,tag):raise e.Invalid('有待续传或异常文件，暂时保留在列表中。')
    choices=load(root)
    choices[tag]=hide
    e.store_json(root,PREFS,dict(schema=1,choices=choices))
    return choices

@dataclass
class Row:
    tag:str
    d:dict
    x:object=None
    hidden:bool=False
    active:bool=False
    offered:bool=False
    public:object=None
    linked:str=''
    @property
    def extra(self):return '-v' in self.tag
    @property
    def name(self):
        if self.x and self.x.status=='记录异常' and self.extra:return '版本记录异常 · '+self.tag
        return community.badge(self.d)+self.d['name']
    @property
    def state(self):
        if self.active:return '下载中'
        return self.x.status if self.x else ('未下载' if self.offered else '')
    @property
    def size(self):
        if self.offered or self.d.get('extend94'):return float(self.d['size'])
        if self.d.get('saved_bytes'):return self.d['saved_bytes']/1e9
        if self.x and self.x.rows:return self.x.total/1e9
        return 0 if self.extra else float(self.d['size'].split('–')[-1])
    @property
    def checkable(self):
        return (not (self.offered or self.hidden or self.active or self.d.get('extend94'))
                and bool(community.tracked(self.d).get('repos'))
                and (not self.x or may_hide(self.x)))
    @property
    def scope(self):
        d=community.tracked(self.d)
        return inv.stamp([d.get('repos'),d.get('keep_names'),d.get('talk94')])
    @property
    def update(self):
        if not self.x or not (available(self.x) or self.state=='未下载'):return {}
        u=self.x.update
        return u if 'scope' not in u or u['scope']==self.scope else {}
    @property
    def changed(self):
        return self.update.get('status') in ('权重有变化','配置等变化')
    @property
    def subtitle(self):
        if 'collected' in self.d:return self.d['note']
        if self.changed and self.update.get('ids'):
            u=self.update
            return '%s · %s · %.2f GB  %s'%(u['status'],u['ids'][0][:8],u['size']/1e9,u.get('source',''))

        if self.linked:return '另有清单推荐版本 · 点详情查看'
        if self.public:return ('推荐另存 · ' if self.offered else '公共建议 · ')+self.public['advice']
        if self.extra and self.state=='记录异常':return '点「查看问题」检查版本记录'
        if self.d.get('extend94'):return '补充到所选方案 · 复用原收藏'
        if self.x and self.x.rows:
            note='%d/%d 文件  ·  %s'%(self.x.count,len(self.x.rows),self.x.policy)
            if self.x.meta.get('update') and available(self.x):
                update=self.x.update
                if update.get('status') in ('权重有变化','配置等变化'):
                    return update['status']+' · '+update.get('at','')[:10]+'  ·  '+note
            if self.x.meta.get('verified'):note+='  ·  上次校验 '+self.x.meta['verified'][:10]
            return note
        return self.d.get('note','查新另存  ·  '+self.tag)
    @property
    def action(self):
        if self.active:return '进行中'
        if self.hidden:return '恢复显示'
        if self.offered:return '查看推荐'
        if self.d.get('extend94'):return '补充下载'
        if self.state=='齐全待校验':return '校验'
        if self.state in ('待续传','待完成核对'):return '继续下载'
        if available(self.x):return '打开目录'
        if self.extra or self.state not in ('','未下载','有文件待认领'):return '查看问题'
        return ''
    def condition(self,group,audit):
        if group==ANY:return True
        if group=='清单推荐':return bool(self.public)
        if group in SOURCES:
            a=audit.get(self.tag) if audit else None
            if not a or self.d.get('waiting') and not self.extra:return False
            if group=='魔搭快照':return a.full and a.label=='魔搭快照'
            if a.uncertain:return False
            return a.full if group=='魔搭全量' else a.heavy
        if group==community.FILTER:return bool(community.badge(self.d))
        if group=='权重跟踪':return self.d['id'] in (5,28,35,36,37,38,39)
        if group=='另存版本':return self.extra
        if group=='原有 20 项':return not self.extra and 1<=self.d['id']<=20
        if group=='训练备选':return self.d.get('optional',False)
        return group.startswith(self.d['p'])

    def matches(self,choice,query,*,queued=False,group=ANY,audit=None):
        if self.hidden!=(choice=='已隐藏'):return False
        if choice in ('全部','已隐藏'):ok=True
        elif choice=='未下载':
            ok=(not queued and not self.active and not self.extra and not self.d.get('waiting')
                and self.state=='未下载' and may_hide(self.x) and not self.x.present)
            ok=ok or (self.offered and not queued and not self.active)
        elif choice=='队列中':ok=self.active or queued
        elif choice=='已收藏':ok=available(self.x)
        elif choice=='待续传':ok=self.state in ('待续传','待完成核对')
        elif choice=='待校验':ok=self.state in ('齐全待校验','待校验')
        elif choice=='有异常':ok=self.state in ('记录异常','文件异常','校验异常','有文件待认领')
        elif choice=='查新有变化':
            ok=self.changed
        else:ok=self.condition(choice,audit)
        if ok and not self.condition(group,audit):return False
        if not ok:return False
        fields=[self.tag,self.name,self.d['p'],community.FILTER if community.badge(self.d) else '',self.state,self.d.get('category',''),self.d.get('note',''),self.d.get('reason','')]
        if community.badge(self.d):
            fields.extend([self.d.get('base_model',''),self.d.get('license','')])
            for repo,_,_ in self.d.get('repos',[]):fields.extend([repo,community.family(repo)])
        if self.public:fields.extend([self.public['advice'],self.public.get('repo',''),self.public.get('commit','')])
        if self.x:fields.extend([self.x.version,self.x.meta.get('note','')])
        return query.strip().casefold() in ' '.join(fields).casefold()

def rows(items,choices,active=None,live=None):
    hidden=hidden_tags(items,choices,active)
    source={'%02d'%d['id']:d for d in e.CAT}
    source.update({k:x.d for k,x in items.items() if '-v' in k or x.d.get('checked')})
    if live and live.get('edition')==active:source[active]=live
    out=[Row(k,d,items.get(k),k in hidden,k==active) for k,d in source.items()]
    def order(row):
        if row.active:return 0
        if row.state in ('待续传','待完成核对'):return 1
        if row.x and row.x.issues:return 2
        if row.extra:return 3
        if available(row.x):return 4
        return 5
    return sorted(out,key=order)
