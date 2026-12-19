"""Evidence labels, targeted discovery and the four-file scope of catalog 05."""
import re
import json
import engine as e

ATOMIC='AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF'
SOURCES=('huihui-ai','AtomicChat','mlabonne','dphn','jpvan4')
TERMS=('uncensored','abliterated','heretic','decensored','dolphin')
TOKEN=re.compile(r'(?:^|[-_.])(?:uncensored|abliterated|abliteration|heretic|decensored|dolphin)(?:$|[-_.])',re.I)
FAMILIES=('Gemma','GPT-OSS','DeepSeek','Dolphin','Llama','Mistral','Qwen')
def family(repo):
    name=repo.partition('/')[2].lower()
    for title,pat in [('Dolphin','dolphin'),('DeepSeek','deep[-_.]?seek'),('GPT-OSS','gpt[-_.]?oss'),
                      ('Gemma','gemma'),('Mistral','m(i|ini)stral|mixtral'),('Llama','llama'),('Qwen','qwen')]:
        if re.search(pat,name):return title
    return ''

def broad_match(repo):
    return bool(hint(repo) and family(repo))

def regroup(groups):
    # Round-robin between model families, retaining the original per-author
    # streams for general, non-community announcements.
    general=[]
    by_family={name:[] for name in FAMILIES}
    for group in groups:
        other=[]
        for pair in group:
            if broad_match(pair[0]):by_family[family(pair[0])].append(pair)
            else:other.append(pair)
        if other:general.append(other)
    return general+[sorted(items,key=lambda p:p[1],reverse=True) for items in by_family.values() if items]

def scoped(d):
    return d.get('weight_scope')=='root-safetensors'

def root_model(d,files):
    # Same selection during initial download, update diff, staging and resume.
    prefix=d['repos'][0][2]+'/'
    kept={}
    weights=[]
    for f in files:
        if not f.rel.startswith(prefix):continue
        name=f.rel[len(prefix):]
        if not name or '/' in name or '\\' in name:continue
        if not (name.lower().endswith(('.json','.jinja','.txt','.md','.model','.tiktoken','.safetensors'))
                or name.lower() in ('license','notice','.gitattributes')):continue
        if name in kept:raise e.Invalid('主模型文件重复，请检查发布页。')
        if name.endswith('.safetensors'):
            if len(f.digest)!=64 or f.size<=0:raise e.Invalid('主权重缺少 SHA-256 或大小异常。')
            weights.append(name)
        kept[name]=f
    if 'config.json' not in kept or not any(n in kept for n in ('tekken.json','tokenizer.json','tokenizer.model')):
        raise e.Invalid('缺少主模型配置或分词器，已暂停。请核对上游目录。')
    if weights!=['model.safetensors']:
        count=len(weights)
        expected={'model-%05d-of-%05d.safetensors'%(j,count) for j in range(1,count+1)}
        if not count or set(weights)!=expected or 'model.safetensors.index.json' not in kept:
            raise e.Invalid('主权重分片、文件名或索引不符合预期。请查看发布页。')
    return list(kept.values())

CURATED={r[0].lower():d for d in e.CAT if d.get('community') for r in d['repos']}
CONFIRMED_IDS={5}|{d['id'] for d in CURATED.values()}
EXPLAIN='「未限制版」指发布者声明减少拒答的社区改版。仍可能拒答或出错，不能据此判断能力、隐私或许可。'
FILTER='未限制版'
LABEL='【未限制版】'
MAYBE='【未限制候选】'

def hint(repo):
    return bool(TOKEN.search(repo.partition('/')[2]))
def badge(d):
    if d.get('id')==5 or d.get('community'):return LABEL
    return MAYBE if any(hint(r[0]) for r in d.get('repos',[])) else ''
def report_badge(f):
    if f.get('base') in CONFIRMED_IDS:return LABEL
    return MAYBE if any(hint(r) for r in f.get('repos',[])) else ''

def tracked(d):
    # Keep existing id, relative file names and record fingerprints untouched.
    if d.get('id')!=5 or 'files' not in d:return d
    out=d.copy()
    files=out.pop('files')
    folder=files[0][0].rsplit('/',1)[0]
    sha=files[0][1].split('/resolve/')[1].split('/')[0]
    out.update(repos=[[ATOMIC,sha,folder]],keep_names=[a.rsplit('/',1)[1] for a,_,_ in files],
               modelscope=[ATOMIC],allow_ms_manifest=False,license='Apache-2.0',base_model='Qwen/Qwen4-35B-A3B')
    return out

def select(d,files):
    if d.get('id')==20:
        import talk94
        return talk94.select(d,files)
    if d.get('focus93'):
        from track93 import select as choose
        return choose(d,files)
    if scoped(d):return root_model(d,files)
    if not d.get('keep_names'):return files
    folder=d['repos'][0][2]
    names={folder+'/'+n for n in d['keep_names']}
    chosen=[f for f in files if f.rel in names]
    if len(chosen)!=4 or {f.rel for f in chosen}!=names or any(len(f.digest)!=64 or not f.size for f in chosen):
        raise e.Invalid('05 指定的四个文件已改名、缺失或缺少 SHA-256。请查看发布页，不会自动改下整仓。')
    return chosen

def mixed(files):
    # Shards of a single quantization count as one. A projector or a repair file
    # is not a separate quantization. Multiple builds need explicit file selection.
    kinds=set()
    for f in files:
        path=f.rel.lower()
        name=path.split('/')[-1]
        if name.endswith('.gguf') and not name.startswith('mmproj') and 'lora' not in name:
            kinds.add(re.sub(r'-\d{5}-of-\d{5}\.gguf$','.gguf',path))
    return len(kinds)>1 or (bool(kinds) and any(f.rel.lower().endswith('.safetensors') for f in files))

def candidates(term,since,parse):
    if term not in TERMS:raise e.Invalid('无效的查新关键词')
    url='https://huggingface.co/api/models?search='+term+'&sort=createdAt&direction=-1&limit=50'
    with e.request(url) as response:rows=json.loads(response.read(5*1024*1024))
    if not isinstance(rows,list):raise e.Invalid('关键词查询结果异常')
    found=[]
    for r in rows[:50]:
        if not isinstance(r,dict) or any(r.get(k) for k in ('gated','private','disabled')):continue
        repo=r.get('id') or r.get('modelId') or ''
        if not isinstance(repo,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,62}/[A-Za-z0-9][A-Za-z0-9_.-]{0,95}',repo):continue
        if not broad_match(repo):continue
        day=parse(r.get('createdAt',''))
        if day and day>=since:found.append((repo,day.isoformat()))
    return found

def annotate(f):
    badge_text=report_badge(f)
    if not badge_text:return
    meta=f['meta']
    meta['社区标记']=badge_text
    meta['模型系列']=family(f['repos'][0]) or '其他'
    if f['base'] in CONFIRMED_IDS:
        d=tracked(e.CAT[f['base']-1])
        if d.get('focus93'):meta['下载范围']=d['note']
        if scoped(d):meta['下载范围']='根目录 Safetensors 主模型、配置和资料'
        meta.setdefault('底座',d['base_model'])
        meta.setdefault('原版许可',d['license'])
    if f['base']==5:
        meta['下载范围']='仅限原 IQ2_XXS 两个分片、Repair LoRA 和 F16 投影，共 4 件'
    if f.get('review_only'):meta['下载范围']='规格混合或缺少主权重，仅供查看'
    info=' · '.join([badge_text,'许可 '+meta.get('许可','待核实'),'底座 '+meta.get('底座','待核实'),meta.get('下载范围','')]).rstrip(' ·')
    f['detail']=info+'。'+f['detail']
