"""Reversible, in-place folder organization. Manifests retain canonical paths."""
import json
import os
from dataclasses import dataclass
import engine as e

# Only layouts with a known archive identity may be moved. The sidecar cannot
# redirect a file to an arbitrary destination, even if it is manually edited.
LOCATIONS = {
    '11': ('Models/DeepSeek-V4.1-Flash-1017', 'Models/DeepSeek/V4.1-Flash-1017'),
    '00-vdc9c57c13b367e84': (
        'Versions/00-vdc9c57c13b367e84/Models/deepseek-ai/DeepSeek-V4.1-Flash-1214',
        'Models/DeepSeek/V4.1-Flash-1214'),
}

def marker(tag):
    return '_archive_manager/layout-' + tag + '.json'

def mapping(tag):
    old,new=LOCATIONS[tag]
    return dict(schema=1,tag=tag,original=old,organized=new)

def physical_rel(root,rel):
    for tag,(old,new) in LOCATIONS.items():
        if rel!=old and not rel.startswith(old+'/'):
            continue
        ref=e.safe(root,marker(tag))
        if not ref.exists():
            if not e.safe(root,old).exists() and e.safe(root,new).exists():
                raise e.Invalid('整理目录已存在，但缺少路径记录。请恢复 _archive_manager 后刷新。')
            return rel
        if (not ref.is_file() or ref.stat().st_size>2048 or
                json.loads(ref.read_text(encoding='utf-8-sig'))!=mapping(tag)):
            raise e.Invalid('目录映射异常，请检查 '+str(ref))
        a,b=e.safe(root,old),e.safe(root,new)
        if a.is_dir() and not b.exists():return rel
        if b.is_dir() and not a.exists():return new+rel[len(old):]
        raise e.Invalid('原目录和整理目录同时存在或均不可用。请检查并保留两处数据，暂停续传。')
    return rel

def model_path(root,rel):
    return e.safe(root,physical_rel(root,rel))

@dataclass(frozen=True)
class Plan:
    tag:str
    source:str
    target:str
    record:str
    signature:str
    operation:str

def preview(x):
    import inventory as inv
    if not x or x.tag not in LOCATIONS:
        raise e.Invalid('当前仅支持清单第 11 项 1017 和查新提交 1589ebaa 的 1214。')
    if not x.record or x.issues or x.status not in ('齐全待校验','校验通过','本地一致') or x.count!=len(x.rows):
        raise e.Invalid('需要下载完成记录，且文件齐全、无异常。请先完成下载或核对，再刷新。')
    old,new=LOCATIONS[x.tag]
    if inv.folders(x.d)!=[old]:raise e.Invalid('项目与登记目录不匹配。')
    src=physical_rel(x.root,old)
    dst=new if src==old else old
    if not e.safe(x.root,src).is_dir():raise e.Invalid('原目录不可用。')
    if e.safe(x.root,dst).exists():raise e.Invalid('目标已存在，无法合并或覆盖。请保留原目录。')
    return Plan(x.tag,src,dst,x.record,x.sig,'整理目录' if src==old else '撤销整理')

def display(x):
    if not x or x.tag not in LOCATIONS:return '',''
    if not x.record:return '',''
    try:
        plan=preview(x)
        prefix='已整理' if plan.operation=='撤销整理' else '当前位置'
        return plan.operation,prefix+'  ·  '+str(e.safe(x.root,plan.source))
    except (e.Invalid,OSError,ValueError) as err:
        return '','暂不能整理  ·  '+str(err)

def snapshot(x,folder,ev):
    import inventory as inv
    prefix=LOCATIONS[x.tag][0]+'/'
    sizes={r['path'][len(prefix):]:r['bytes'] for r in x.rows if r['path'].startswith(prefix)}
    required={'model-%05d-of-00048.safetensors'%i for i in range(1,49)}
    required.update(['config.json','model.safetensors.index.json'])
    if len(sizes)!=len(x.rows) or any(sizes.get(name,0)<=0 for name in required):
        raise e.Invalid('完成清单缺少 48 个权重分片、配置或索引，已停止。')
    files={rel[len(folder)+1:]:(s.st_size,s.st_mtime_ns) for rel,s in inv.tree(x.root,folder,ev)}
    if sizes!={name:stat[0] for name,stat in files.items()}:
        raise e.Invalid('目录中有额外文件、缺失文件或大小变化。请先核对原目录。')
    return files

def apply(root,plan,ev):
    import inventory as inv
    e.stopcheck(ev)
    x=inv.scan(root,ev)[0].get(plan.tag)
    if preview(x)!=plan:raise e.Invalid('预览后目录或清单发生变化，请刷新。')
    previous=e.safe(root,inv.BASE+'plan-'+plan.tag+'.json')
    if previous.is_file():
        def basis(rows):
            return sorted((r['path'],r['bytes'],r['url']) for r in rows)
        if basis(inv.validate(root,inv.read(previous)))!=basis(x.rows):
            raise e.Invalid('下载计划与完成记录不一致，请先核对该版本。')
    before=snapshot(x,plan.source,ev)
    src=e.safe(root,plan.source)
    dst=e.safe(root,plan.target)
    dst.parent.mkdir(parents=True,exist_ok=True)
    identity=src.stat()
    if identity.st_dev!=dst.parent.stat().st_dev:
        raise e.Invalid('仅支持同一磁盘分区内整理。')
    e.stopcheck(ev)
    # Persist both possible locations before the one rename. Recovery depends on
    # which folder exists, so no second write is needed to commit or undo.
    if not e.safe(root,marker(plan.tag)).exists():
        e.store_json(root,marker(plan.tag),mapping(plan.tag))
    if preview(x)!=plan or dst.exists() or not os.path.samestat(identity,src.stat()):raise e.Invalid('目标目录已变化，请刷新。')
    e.stopcheck(ev)
    os.rename(src,dst)
    try:
        if not os.path.samestat(identity,dst.stat()):raise e.Invalid('目录标识发生变化。')
        after=snapshot(x,plan.target,None)
        current=inv.scan(root)[0].get(plan.tag)
        if (before!=after or not current or current.sig!=plan.signature or
                current.record!=plan.record or preview(current).source!=plan.target):
            raise e.Invalid('移动后目录核对失败。')
    except Exception as exc:
        try:
            if src.exists() or not dst.is_dir() or not os.path.samestat(identity,dst.stat()):raise e.Invalid('目录有冲突')
            os.rename(dst,src)
        except Exception as problem:
            raise e.Invalid('核对及回退未完成，请保留两处并检查。\n%s\n%s\n%s'%(src,dst,problem)) from exc
        raise e.Invalid('已移回原目录。请刷新后检查。\n'+str(exc)) from exc
    return '%s完成，已核对 %d 个文件的名称、大小和修改时间。\n%s\n\n如需恢复原位置，可选中同一行，按顶部按钮并确认反向操作。'%(plan.operation,len(before),dst)
