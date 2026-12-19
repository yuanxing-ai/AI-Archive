"""InfiniteTalk profiles. No remote data can add a file to a curated profile."""
import re
import engine as e

CORE=('single/infinitetalk.safetensors','multi/infinitetalk.safetensors',
      'comfyui/infinitetalk_single.safetensors','comfyui/infinitetalk_multi.safetensors')
FP8=tuple('quant_models/infinitetalk_'+role+'_fp8.'+fmt for role in ('single','multi') for fmt in ('safetensors','json'))
OPTIONS={'core':('精选 4 件','25.32',CORE),'fp8':('精选 + FP8','64.32',CORE+FP8),'full':('完整仓库','169',())}
CAPTIONS={v[0]:k for k,v in OPTIONS.items()}
GUIDE='仅收藏 InfiniteTalk 组件。官方推理还需 Wan2.1-I2V-14B-480P、中文 wav2vec2、推理代码和环境。第 10 项不能替代该底座。'
def profile(d):
    key=d.get('talk94','core')
    if key not in OPTIONS:raise e.Invalid('未知的 InfiniteTalk 收藏方案，已停止。')
    return key
def configure(d,key):
    if key not in OPTIONS:raise e.Invalid('未知的 InfiniteTalk 收藏方案，已停止。')
    caption,size,names=OPTIONS[key]
    reason={'core':'单人、多人原版及 ComfyUI 两种权重。','fp8':'含精选、单人和多人 FP8 权重及对应 JSON。','full':'包含多种重复用途的量化版与其他附件，按当前版本全部保存。'}[key]
    return dict(d,talk94=key,size=size,note=reason,reason=GUIDE)
def names(d):
    return OPTIONS[profile(d)][2]
def title(d):
    return OPTIONS[profile(d)][0]
def select(d,files):
    expected=names(d)
    if not expected:return files
    prefix=d['repos'][0][2]+'/'
    keep={prefix+n for n in expected}
    chosen=[f for f in files if f.rel in keep]
    if len(chosen)!=len(keep) or {f.rel for f in chosen}!=keep:
        missing=sorted(keep-{f.rel for f in chosen})
        raise e.Invalid('InfiniteTalk 指定文件缺失、改名或重复。不会改下整仓。'+(' 缺少 '+missing[0] if missing else ''))
    for f in chosen:
        pattern='[a-f0-9]{64}' if f.rel.endswith('.safetensors') else '(?:[a-f0-9]{40}|[a-f0-9]{64})'
        if f.size<=0 or not re.fullmatch(pattern,f.digest or ''):
            raise e.Invalid('InfiniteTalk 文件为空或缺少校验值，已停止。'+f.rel)
    return chosen

def identify(d,rows):
    prefix=d['repos'][0][2]+'/'
    found={row['path'] for row in rows}
    if len(found)!=len(rows) or not all(n.startswith(prefix) for n in found):
        raise e.Invalid('InfiniteTalk 本地记录异常。')
    for key in ('core','fp8'):
        if found=={prefix+n for n in OPTIONS[key][2]}:return key
    # Legacy downloads always fetched the whole repository. Require evidence of
    # that tree, so malformed curated records cannot silently expand to full.
    if prefix+'README.md' in found and any(n.startswith(prefix+'quant_models/') for n in found) and any(n.startswith(prefix+'single/') for n in found):
        return 'full'
    raise e.Invalid('无法确认 InfiniteTalk 原下载范围，已保留记录，禁止自动切换整仓。')

def expands(d,old,new):
    a=identify(d,old);b=identify(d,new)
    def sig(rows):return {(r['path'],r['bytes'],r['digest'],r['url']) for r in rows}
    return list(OPTIONS).index(b)>list(OPTIONS).index(a) and sig(old)<sig(new)

def effective(d,completed,planned):
    if completed and planned and expands(d,completed,planned):return planned
    return completed or planned

def can_extend(x):
    return bool(x and x.record and x.status in ('齐全待校验','校验通过','本地一致') and not x.issues and profile(x.d)!='full')
def choices(x):
    if not x or not x.rows:return list(OPTIONS)
    key=profile(x.d)
    return list(OPTIONS)[list(OPTIONS).index(key):] if can_extend(x) else [key]
