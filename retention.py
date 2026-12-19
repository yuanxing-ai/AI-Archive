"""Conservative, read-only retention review. No file removal or move operations."""
from datetime import date
from collections import defaultdict
from maintenance import parse,gb
import engine as e
import inventory as inv

def family(d):
    return tuple(r[0].lower() for r in d.get('repos',[])) or ('fixed-'+str(d['id']),)
def good(x):
    return bool(x.record and x.status=='校验通过' and x.test=='已跑通')
def save_primary(x,now=None):
    if not good(x):raise e.Invalid('请先在“收藏管理”完成哈希校验，并把实际试跑成功的版本标为“已跑通”。')
    key=inv.stamp(list(family(x.d)))[:24]
    e.store_json(x.root,inv.BASE+'primary-'+key+'.json',
        dict(tag=x.tag,at=(now or date.today()).isoformat(),baseline=inv.stamp(x.rows)))
def chosen(x):
    path=e.safe(x.root,inv.BASE+'primary-'+inv.stamp(list(family(x.d)))[:24]+'.json')
    return inv.read(path) if path.is_file() else {}

def review(items,now=None):
    today=now or date.today();groups=defaultdict(list);rows=[]
    for x in items.values():
        if x.status!='未下载':groups[family(x.d)].append(x)
    for group in groups.values():
        marker=chosen(group[0])
        p=next((x for x in group if x.tag==marker.get('tag') and good(x) and inv.stamp(x.rows)==marker.get('baseline')),None)
        start=parse(marker.get('at'))
        days=(today-start).days if start else -1
        complete=[x for x in group if x.record]
        for x in group:
            hint='';possible=False
            if p==x:kind='主力版';hint='已人工指定主力，登记于 '+marker['at']+'。'
            elif x.policy=='长期保留':kind='长期保护';hint='收藏策略为长期保留，排除迁出建议。'
            elif not x.record or x.status in ('文件异常','记录异常','校验异常'):
                kind='先核对';hint='未完成、记录或文件异常，保留原件和断点。'
            elif len(complete)<2:kind='保留';hint='同仓库只有一个完成记录。不同仓库之间不自动判断可替代性。'
            elif not p:kind='待定主力';hint='请在收藏管理校验并试跑，再手动指定最适合当前项目的主力版。'
            elif x.status!='校验通过':kind='先校验';hint='先确认旧版完整性，避免迁移损坏的副本。'
            elif days<14:
                kind='观察期';hint='主力刚切换，先保留回退版本，观察期还剩 %d 天。'%max(0,14-days)
            elif not good(x):
                kind='待评估';hint='此版未标记跑通，可能仍在测试。确认无独有用途前保留。'
            else:
                kind='可评估迁出';possible=True
                hint='已有主力并观察至少 14 天。核对项目依赖、长期收藏价值和备份后，可将不用的副本转入冷存储。'
            if len(complete)>=2:hint+=' 已有 %d 个完成版本，新增整仓前先控制副本数。'%len(complete)
            rows.append(dict(tag=x.tag,name=x.label,kind=kind,why=hint,size=x.present,possible=possible,count=len(complete)))
    return sorted(rows,key=lambda r:(not r['possible'],r['tag']))
