"""Local component inventory. Planning/inspection never downloads or changes the model store."""
import json,os,sys,shutil,re,hashlib,time,platform
from pathlib import Path
from dataclasses import dataclass
from contextlib import contextmanager
import engine as e
import inventory as inv
import shelf,layout
from monitor import size_text

GB=10**9
LIMIT=150*GB
HEADROOM=2_000_000
BASE='Offline/'
INDEX=BASE+'index-v1.json'
PLATFORM='win-arm64' if platform.machine().lower() in ('arm64','aarch64') else ('win-x64' if sys.maxsize>2**32 else 'win-x86')
PY='cp%d%d'%sys.version_info[:2]
PYVER=platform.python_version()
GPU=('cpu','vulkan','cuda')
GFX={'cpu':'CPU','vulkan':'Vulkan','cuda':'NVIDIA CUDA'}

@dataclass(frozen=True)
class Need:
    key:str
    title:str
    kind:str
    spec:str=''
    page:str=''
    optional:bool=False

def need(key,title,kind='local',spec='',page='',optional=False):
    return Need(key,title,kind,spec,page,optional)

def source(repo):
    return need('src.'+repo.replace('/','.'),'源码 · '+repo,'source',repo,'https://github.com/'+repo)
def wheels(spec):
    return need('wheels.'+PLATFORM+'.'+PY+'.'+inv.stamp(spec)[:12],
           'Python 依赖 · '+spec+' · '+PLATFORM+' '+PY,'wheels',spec,'https://pypi.org/')
def python_runtime():
    return need('py.'+PLATFORM+'.'+PYVER,'Python '+PYVER+' · '+PLATFORM,'python',PYVER,'https://www.python.org/downloads/windows/')
def vc():
    return need('vc.'+PLATFORM,'Visual C++ 运行库 · '+PLATFORM,'vc',PLATFORM,'https://learn.microsoft.com/cpp/windows/latest-supported-vc-redist')
def local(key,title,page='',optional=False):
    return need(key,title,'local','',page,optional)
def llama(profile):
    return need('llama.'+PLATFORM+'.'+profile,'llama.cpp · '+PLATFORM+' '+GFX[profile],'llama',profile,'https://github.com/ggml-org/llama.cpp/releases')
def common(profile):
    return [python_runtime(),vc(),llama('cpu'),source('ggml-org/llama.cpp'),
            wheels('torch transformers safetensors accelerate sentencepiece protobuf'),
            source('huggingface/transformers'),source('vllm-project/vllm'),source('sgl-project/sglang')]+([llama(profile)] if profile!='cpu' else [])
def extras():
    return [
        local('host.windows.'+PLATFORM,'Windows 安装介质 · '+PLATFORM,'https://www.microsoft.com/software-download/windows11',True),
        local('host.linux.x64','Linux 安装介质 · x86_64','https://ubuntu.com/download/server',True),
        local('dev.tools.'+PLATFORM,'编译工具离线布局 · '+PLATFORM,'https://learn.microsoft.com/visualstudio/install/create-an-offline-installation-of-visual-studio',True),
        local('host.driver.'+PLATFORM,'本机显卡驱动 · '+PLATFORM,'https://www.nvidia.com/drivers/',True),
        local('host.cuda.'+PLATFORM,'CUDA Toolkit · '+PLATFORM,'https://developer.nvidia.com/cuda-toolkit-archive',True),
        local('host.cudnn.'+PLATFORM,'cuDNN · '+PLATFORM,'https://developer.nvidia.com/cudnn',True),
        local('host.docker.linux','Docker 离线安装包 · Linux x64','https://docs.docker.com/engine/install/',True),
        local('host.nvidia.linux','NVIDIA 驱动和容器工具 · Linux x64','https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html',True),
        local('image.vllm.linux.x64','vLLM 完整镜像 tar · Linux x64','https://hub.docker.com/r/vllm/vllm-openai/tags',True),
        local('image.sglang.linux.x64','SGLang 完整镜像 tar · Linux x64','https://hub.docker.com/r/lmsysorg/sglang/tags',True)]
# These repositories are hints for preserving the inference project, not a promise of compatibility.
PROJECTS={6:'index-tts/index-tts',7:'OpenBMB/VoxCPM',8:'k2-fsa/OmniVoice',10:'Wan-Video/Wan2.1',
 12:'SYSTRAN/faster-whisper',14:'Tencent-Hunyuan/Hunyuan3D-2.1',15:'ace-step/ACE-Step-1.5',
 16:'KlingTeam/LivePortrait',17:'opendatalab/MinerU',18:'FlagOpen/FlagEmbedding',
 19:'xinntao/Real-ESRGAN',20:'MeiGen-AI/InfiniteTalk'}
def identity(x):
    # Unaffected by physical layout changes, disk letter, note or test edits.
    return inv.stamp([x.tag,sorted((r['path'],r['bytes'],r['digest'],r['url']) for r in x.rows)])
def names(x):return [r['path'].split('/')[-1].lower() for r in x.rows]
def kind(x):
    nameset=names(x)
    repos=' '.join(r[0].lower() for r in x.d.get('repos',[]))
    if 'deepseek-ai/deepseek-v4' in repos:return 'deepseek'
    if x.d['id'] in range(6,21) and x.d['id']!=11:return 'special'
    gg=any(n.endswith('.gguf') and 'lora' not in n and not n.startswith('mmproj') for n in nameset)
    st=any(n.endswith('.safetensors') for n in nameset)
    if gg and not st:return 'gguf'
    if st and not gg and 'config.json' in nameset and (x.d['id'] or re.search('qwen|llama|gemma|deepseek|mistral|gpt-oss|dolphin',repos)):return 'hf'
    return 'unknown'
KIND={'gguf':'GGUF','hf':'Transformers 候选','deepseek':'DeepSeek 多卡','special':'专用项目','unknown':'需指定环境'}
def upstream(x):
    m=re.fullmatch(r'https://huggingface\.co/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/resolve/([a-f0-9]{40})/.+',x.rows[0]['url'])
    return m.groups() if m else ()
def requirements(x,profile):
    k=kind(x);base=x.d['id'];sig=identity(x)[:16];out=[python_runtime()]
    if not any(n.startswith('readme') for n in names(x)) and upstream(x):
        repo,rev=upstream(x)
        out.append(need('card.'+inv.stamp([repo,rev])[:24],'发布说明 · '+repo,'card',repo+'@'+rev,'https://huggingface.co/'+repo+'/tree/'+rev))
    if k=='gguf':
        out+=[llama(profile),vc(),source('ggml-org/llama.cpp')]
        if profile in ('cuda','vulkan'):out.append(next(i for i in extras() if i.key=='host.driver.'+PLATFORM))
    elif k=='deepseek':
        out.extend(i for i in extras() if i.key in ('host.docker.linux','host.nvidia.linux','image.vllm.linux.x64'))
        out+=[source('vllm-project/vllm'),local('deployment.'+sig,'多卡部署参数与离线依赖 · '+x.version,'https://docs.vllm.ai/')]
        if 'requirements.txt' not in names(x):out.append(local('reference.'+sig,'补存推理源码与依赖说明'))
    elif k=='hf':
        out.extend([vc(),wheels('torch transformers safetensors accelerate sentencepiece protobuf'),source('huggingface/transformers')])
        if base==30:out.append(local('mxfp4.'+sig,'MXFP4 硬件支持及适配包'))
    elif k=='special':
        if base==9:out.append(vc())
        else:
            if base in PROJECTS:out.append(source(PROJECTS[base]))
            if base==20:
                out.append(local('wan21.i2v14b.480p','InfiniteTalk 底座 · Wan2.1-I2V-14B-480P（非 1.3B）','https://huggingface.co/Wan-AI/Wan2.1-I2V-14B-480P'))
                out.append(local('audio.zh.wav2vec2','InfiniteTalk 音频编码器 · chinese-wav2vec2-base（含配套权重）','https://huggingface.co/TencentGameMate/chinese-wav2vec2-base'))
            if base==19:out.append(source('TencentARC/GFPGAN'))
            if base==12:out+=[wheels('faster-whisper')]
            elif base==18:out+=[wheels('torch transformers sentence-transformers')]
            else:out.append(local('project.'+sig,'项目配套环境和启动文件 · '+x.label))
    else:out.append(local('custom.'+sig,'专用离线环境 · '+x.label))
    return out

def read(root):
    p=e.safe(root,INDEX)
    if not p.exists():return dict(schema=1,profile='cpu',history={},active={},tests={},bindings={})
    d=inv.read(p)
    if not isinstance(d,dict) or d.get('schema')!=1 or d.get('profile') not in GPU or not all(isinstance(d.get(k),dict) for k in ('history','active','tests','bindings')):
        raise e.Invalid('离线索引格式异常，已停止写入。请保留 Offline 整个目录。')
    for key,versions in d['history'].items():
        if not versions or not isinstance(versions,dict) or d['active'].get(key) not in versions:raise e.Invalid('组件版本记录异常')
        for ver,rec in versions.items():
            if not re.fullmatch('[a-f0-9]{64}',ver) or not rec['files'] or not isinstance(rec['version'],str):raise e.Invalid('版本号异常')
            for f in rec['files']:
                if not re.fullmatch('[a-f0-9]{64}',f['sha']) or type(f['size'])!=int or f['size']<=0:raise e.Invalid('离线文件记录异常')
                e.safe(root,BASE+'check/'+f['name'])
            if version_id(rec)!=ver:raise e.Invalid('离线索引校验失败，请恢复备份。')
    return d
def version_id(rec):
    return inv.stamp([rec['version'],sorted((f['name'],f['size'],f['sha']) for f in rec['files'])])
def blob(root,sha):
    if not re.fullmatch('[a-f0-9]{64}',sha):raise e.Invalid('无效的对象标识')
    return e.safe(root,BASE+'objects/'+sha[:2]+'/'+sha)
def usage(root,ev=None):
    return sum(s.st_size for _,s in inv.tree(root,'Offline',ev))
def budget(root,extra,reserve,ev=None):
    if extra+usage(root,ev)+HEADROOM>LIMIT:raise e.Invalid('超出 150 GB 保障预算（含历史和断点）。本次未开始写入。')
    if extra+reserve+HEADROOM>shutil.disk_usage(root).free:raise e.Invalid('实际剩余空间不足，已保护主界面设置的磁盘预留。')
def save(root,d,reserve=0):
    budget(root,len(json.dumps(d,ensure_ascii=False).encode('utf8'))*2,reserve)
    e.store_json(root,INDEX,d)
@contextmanager
def lock(root):
    if not root.is_dir():raise e.Invalid('收藏盘未接入')
    path=e.safe(root,BASE+'writer.lock');path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('a+b') as fp:
        if fp.tell()==0:fp.write(b'0');fp.flush()
        fp.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(fp.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(fp,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:raise e.Invalid('另一份程序正在维护该收藏盘，请稍后重试。')
        yield

def checksum(p,ev,report=lambda *a:None):
    h=hashlib.sha256();before=p.stat();n=0;last=0
    with p.open('rb') as fp:
        while True:
            e.stopcheck(ev);b=fp.read(2**20)
            if not b:break
            h.update(b);n+=len(b)
            if time.monotonic()-last>.4:
                last=time.monotonic();report(n,before.st_size,'SHA-256 · '+p.name[:28])
    after=p.stat()
    if n!=before.st_size or before.st_mtime_ns!=after.st_mtime_ns:raise e.Invalid('文件正在变化，请暂停写入后再试。')
    return h.hexdigest()
def active(d,key,model=None):
    value=d['bindings'].get(model,{}).get(key,d['active'].get(key))
    return d['history'].get(key,{}).get(value)
def valid(root,rec):
    if not rec:return False
    for f in rec['files']:
        p=blob(root,f['sha'])
        if not p.is_file():return False
        s=p.stat()
        if s.st_size!=f['size'] or s.st_mtime_ns!=f.get('mtime') or f.get('damaged'):return False
    return True
def plan(root,items,ev=None):
    d=read(root);needs={};users={};models={};states={}
    for tag,x in items.items():
        if ev:e.stopcheck(ev)
        if not shelf.available(x):continue
        model=identity(x);reqs=requirements(x,d['profile']);missing=[];pins={}
        # Keep previously tested CPython and wheel builds together even after a host Python upgrade.
        locked=d['bindings'].get(model,{})
        for i,n in enumerate(reqs):
            if n.kind not in ('python','wheels') or n.key in locked:continue
            previous=next((k for k in locked if (n.kind=='python' and k.startswith('py.')) or
                           (n.kind=='wheels' and k.startswith('wheels.') and k.split('.')[-1]==n.key.split('.')[-1])),None)
            if previous:
                rec=active(d,previous,model)
                if rec:reqs[i]=need(previous,rec['title']+' · 实测留存','local',n.spec,n.page)
        for req in reqs:
            needs[req.key]=req;users.setdefault(req.key,[]).append(tag)
            rec=active(d,req.key,model)
            if valid(root,rec):pins[req.key]=version_id(rec)
            else:missing.append(req.key)
        test=d['tests'].get(model,{})
        tested=bool(test and not missing and test.get('model_sig')==x.sig and test.get('pins')==pins and (kind(x)!='gguf' or test.get('profile')==d['profile']))
        if x.status not in ('校验通过','本地一致'):state='先校验模型'
        elif missing:state='待补 %d 项'%len(missing)
        elif tested:state='已登记实测'
        else:state='组件已存 · 待试跑'
        models[tag]=dict(x=x,model=model,reqs=[a.key for a in reqs],missing=missing,pins=pins,state=state,tested=tested,kind=kind(x))
    for a in common(d['profile'])+[llama(k) for k in GPU]+extras():needs.setdefault(a.key,a)
    for key,req in needs.items():
        rec=active(d,key)
        states[key]='已归档' if valid(root,rec) else ('需复核' if rec else '待补齐' if key in users else '可选')
    return dict(models=models,needs=needs,users=users,states=states,db=d,used=usage(root,ev))
def summary(p):
    miss=set(k for m in p['models'].values() for k in m['missing'])
    shared=sum(len(tags)>1 for tags in p['users'].values())
    return '模型 %d  ·  共用组件 %d  ·  待补 %d  ·  已用 %s / 150 GB'%(len(p['models']),shared,len(miss),size_text(p['used']))

def verify(root,ev,report,reserve=0):
    with lock(root):
        d=read(root);cache={};bad=[]
        for versions in d['history'].values():
            for rec in versions.values():
                for f in rec['files']:
                    h=f['sha'];p=blob(root,h)
                    if h not in cache:
                        ok=p.is_file() and p.stat().st_size==f['size'] and checksum(p,ev,report)==h
                        cache[h]=ok
                        if not ok:bad.append(h[:12])
                    f['damaged']=not cache[h]
                    if cache[h]:f['mtime']=p.stat().st_mtime_ns
        e.stopcheck(ev)
        save(root,d,reserve)
        return '复核 %d 个唯一文件，异常 %d。%s'%(len(cache),len(bad),' '.join(bad[:10]))
def update(root,reserve,action,key,value):
    with lock(root):
        d=read(root)
        if action=='profile':
            if value not in GPU:raise e.Invalid('平台选项无效')
            d['profile']=value
        elif action=='switch':
            if not valid(root,d['history'][key][value]):raise e.Invalid('该版本文件异常，无法启用。')
            d['active'][key]=value
        elif action in ('test','unpin'):
            m=plan(root,inv.scan(root)[0])['models'][key]
            mid=m['model']
            if action=='test':
                if m['missing'] or m['x'].status not in ('校验通过','本地一致') or not value.strip():raise e.Invalid('请先校验模型、补齐组件并填写实测说明。')
                d['bindings'][mid]=m['pins']
                d['tests'][mid]=dict(pins=m['pins'],profile=d['profile'],date=inv.today(),model_sig=m['x'].sig,note=value[:600])
            else:d['bindings'].pop(mid,None);d['tests'].pop(mid,None)
        else:raise e.Invalid('未知操作')
        save(root,d,reserve)
