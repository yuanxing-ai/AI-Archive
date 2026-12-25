# SPDX-License-Identifier: GPL-3.0-only
"""Read-only upstream checks. The UI owns persistence and queue admission."""
import re
import community
import direct101
import engine as e
import inventory as inv
import sources91
import track93

WEIGHT=('.safetensors','.bin','.pt','.pth','.ckpt','.gguf','.onnx','.h5','.npz','.onnx_data','.pkl')
SHARD=re.compile(r'(.+)-(\d{5})-of-(\d{5})(\.[^/]+)$')

def manifest(files):
    return [dict(path=f.rel,bytes=f.size,url=f.url,digest=f.digest) for f in files]

def complete(files):
    weights=[f for f in files if f.rel.lower().endswith(WEIGHT)]
    if not any(not f.rel.split('/')[-1].lower().startswith(('mmproj','lora')) for f in weights):
        raise e.Invalid('没有可核对的主权重。')
    groups={}
    for f in weights:
        if not f.size or not re.fullmatch('[a-f0-9]{64}',f.digest):
            raise e.Invalid('权重长度或 SHA-256 不完整。')
        match=SHARD.fullmatch(f.rel)
        if match:
            name,num,total,ext=match.groups()
            key=(name,ext)
            count,parts=groups.setdefault(key,(int(total),set()))
            if int(total)!=count or not 1<=int(num)<=count:raise e.Invalid('分片编号异常。')
            parts.add(int(num))
    if any(len(parts)!=count for count,parts in groups.values()):
        raise e.Invalid('仓库缺少权重分片，保留原版。')

def probe(row,ev):
    x=row.x
    d=community.tracked(row.d)
    mirrors=sources91.primary(d)
    files=[];base=[];indices=[];first=False
    for i,spec in enumerate(d['repos']):
        e.stopcheck(ev)
        repo,pin,folder=spec
        mirror=mirrors[i] if i<len(mirrors) else repo
        ms,latest=e.query_sources(mirror,[repo,'main',folder],ev)
        if not latest:raise e.Invalid('未取得 HF 文件清单，保留原下载选项。')
        files.extend(latest)
        indices.append((folder+'/',mirror,ms))
        if x.rows:continue
        old=direct101.index(spec)
        if not old:
            if pin=='main':
                # A source checkout may not ship a release index. Pin the first
                # observation for later checks without calling it a new release.
                previous=row.update.get('base_ids',[])
                if len(previous)==len(d['repos']) and re.fullmatch('[0-9a-f]{40}',previous[i]):
                    pin=previous[i]
                else:first=True;old=latest
            if not old:
                e.stopcheck(ev)
                old=latest if inv.revisions(dict(repos=[spec]),manifest(latest))==[pin] else e.repository(repo,pin,folder)
        base.extend(old)
    e.stopcheck(ev)
    selected=community.select(d,files)
    matches=0;pending=False
    for prefix,mirror,ms in indices:
        group=[f for f in selected if f.rel.startswith(prefix)]
        complete(group)
        pending |= isinstance(ms,e.UnknownIndex)
        missing=[f for f in group if len(f.digest)==64 and ms.get(f.rel[len(prefix):])!=(f.size,f.digest)]
        matches+=sum(len(f.digest)==64 for f in group)-len(missing)
        for other in sources91.EXTRA.get(mirror,()):
            if not missing:break
            e.stopcheck(ev)
            alt,_=e.query_sources(other,None,ev)
            pending |= isinstance(alt,e.UnknownIndex)
            rest=[f for f in missing if alt.get(f.rel[len(prefix):])!=(f.size,f.digest)]
            matches+=len(missing)-len(rest)
            missing=rest
    baseline=x.rows or manifest(community.select(d,base))
    data=inv.compare_manifest(d,x.root,baseline,files,{})
    data['base_ids']=inv.revisions(d,baseline)
    data['scope']=row.scope
    data['source']='魔搭 SHA-256 匹配 %d/%d 件%s'%(matches,len(selected),' · 有来源待核' if pending else '，其余待核' if matches<len(selected) else '')
    if first:
        data.update(status='首次记录',detail='已记录当前版本，下次可据此比较。')
    return data

def inspect_rows(root,rows,direct,ev,notice):
    changes={};tracked={};errors=[]
    for i,row in enumerate(rows,1):
        e.stopcheck(ev)
        notice('正在检查 %d/%d  ·  %s  %s'%(i,len(rows),row.tag,row.name))
        try:
            if not direct and track93.supports(row.d) and row.state=='未下载':
                track93.check_one(root,row.tag,ev)
                tracked[row.tag]=track93.load(root)['rows'][row.tag]
            else:changes[row.tag]=probe(row,ev)
        except e.Stopped:raise
        except Exception as ex:
            errors.append(row.tag+'  '+(str(ex)[:110] if isinstance(ex,e.Invalid) else '查询未完成 · '+type(ex).__name__))
    e.stopcheck(ev)
    return changes,tracked,errors

def summary(data):
    def versions(ids):
        return ' / '.join(v[:8] for v in ids) or '本地记录'
    return ('%s  ·  %s → %s  ·  %.2f GB\n%s\n%s'%
            (data['status'],versions(data.get('base_ids',[])),versions(data['ids']),
             data['size']/1e9,data['detail'],data.get('source','下载前将重新核对来源。')))
