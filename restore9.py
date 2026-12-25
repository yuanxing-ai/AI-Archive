"""Write a versioned recovery recipe. Model data stays in its managed folder."""
from version import VERSION
import time,platform,json,os,sys
from pathlib import Path
import engine as e
import inventory as inv
import layout,vault9 as v

def export(root,tag,reserve,ev,report):
    with v.lock(root):
        p=v.plan(root,inv.scan(root,ev)[0],ev)
        m=p['models'][tag];x=m['x'];db=p['db'];files=[];lines=[];boot=''
        rows=[dict(path=layout.physical_rel(root,r['path']),bytes=r['bytes'],digest=r['digest'],url=r['url']) for r in x.rows]
        for i,key in enumerate(m['reqs'],1):
            req=p['needs'][key]
            if key in m['missing']:
                lines.append('待补   '+req.title+'  '+req.page);continue
            rec=v.active(db,key,m['model'])
            lines.append('%02d  %s   %s'%(i,req.title,rec['version']))
            for f in rec['files']:
                files.append(dict(f,restore='component-%02d/'%i+f['name'],key=key,version=rec['version']))
                if key.startswith('py.') and f['name'].lower().endswith('.exe'):
                    boot='如尚未安装 Python，可将收藏根目录下的 '+v.blob(root,f['sha']).relative_to(root).as_posix()+' 复制到工作盘，改名为 '+f['name']+'，核实签名后安装并保留 Tcl/Tk。'
        test=db['tests'].get(m['model']) if m['tested'] else None
        data=dict(schema=1,at=inv.today(),name=x.label,tag=tag,files=files,models=rows,missing=m['missing'],profile=db['profile'],state=m['state'],test=test,platform=platform.platform(),python=sys.version.split()[0],kind=m['kind'])
        details='请核对项目说明中的系统、依赖、附加权重和许可证。按留存的项目步骤在独立环境启动。'
        if m['kind']=='gguf':
            main=sorted(r['path'] for r in rows if r['path'].lower().endswith('.gguf') and 'lora' not in Path(r['path']).name.lower() and 'mmproj' not in Path(r['path']).name.lower())
            details='解压同一构建的 llama.cpp 与配套运行库，检查驱动。断网后可以在原恢复单目录双击 Test-GGUF.cmd 并选中已核实的 llama-cli.exe。也可手动执行。在收藏根目录打开终端，按实际路径替换程序名。\nllama-cli.exe -m "'+main[0]+'" -c 2048 -p "你好"\n分片保留在同一目录。需要修复适配器的模型按原说明附加 --lora 参数。视觉投影文件仅按项目要求加载。'
        elif m['kind']=='hf':
            details='根据实际系统安装对应 Python 并新建独立虚拟环境。在激活的环境中使用以下命令，把 WHEELS 替换为含 .whl 的目录。先核对来源。\npython -m pip install --no-index --find-links="WHEELS" '+next(p['needs'][k].spec for k in m['reqs'] if k.startswith('wheels.'))+'\n使用本地模型目录，设置 HF_HUB_OFFLINE=1 和 local_files_only=True。请核实具体架构的加载方式。'
        elif m['kind']=='deepseek':
            details='需要另行验证 Linux 多卡服务器、显存、GPU 驱动和推理内核。参考模型目录中 inference/README.md、requirements.txt 及配套部署记录。对可信的完整 Docker 镜像可在目标服务器使用 docker image load -i IMAGE.tar，核对实际版本能否处理该架构后再按部署记录使用本地路径运行。'
        guide='\n'.join(['AI Archive '+VERSION+'    '+x.label,'生成于 '+data['at']+'   '+m['state'],'本单是当前快照。请保留整份 AI-Archive 和程序压缩包，目录整理或更新后重新生成。','仅有本目录无法恢复。双击 Restore.cmd，选择收藏目录外的新位置。程序使用 Python 3.9 以上及 Tk，复制并校验已存组件。模型留在原位置。',boot,'恢复前使用管理器完整校验模型和保障文件。组件文件夹按下面的序号命名。待补项目不包含在本次恢复中。','',*lines,'','模型路径相对收藏根目录','\n'.join(inv.actual_folders(x)),'',details,'','实测记录由使用者填写，仅适用于当时环境。',test['note'] if test else '尚未登记匹配的断网实测。','保留独立备份。签名、授权和程序来源需要另行核实。'])
        return write(root,tag,data,guide,reserve,ev)

def shared(root,keys,reserve,ev,version=None):
    with v.lock(root):
        db=v.read(root);files=[];lines=[]
        for i,key in enumerate(keys,1):
            r=db["history"][key][version] if version else v.active(db,key)
            if not v.valid(root,r):raise e.Invalid('请只选择已归档的组件。')
            lines.append('%02d   %s    %s'%(i,r['title'],r['version']))
            for f in r['files']:
                files.append(dict(f,restore='component-%02d/'%i+f['name'],key=key,version=r['version']))
                if key.startswith('py.') and f['name'].lower().endswith('.exe'):
                    lines.append('没有 Python 时，可先从收藏根目录复制 '+v.blob(root,f['sha']).relative_to(root).as_posix()+' 到工作盘并改名为 '+f['name']+'，核实签名后安装并保留 Tcl/Tk。')
        data=dict(schema=1,at=inv.today(),name='共享组件',files=files,models=[])
        guide='保留整个收藏库。双击 Restore.cmd，使用 Python 3.9 以上及 Tk 恢复到工作盘。不会自动安装。请复核适用环境和签名。\n'+'\n'.join(lines)
        return write(root,'shared',data,guide,reserve,ev)

def write(root,tag,data,guide,reserve,ev):
        target='Offline/Restore/'+tag+'/'+str(time.time_ns())+'/'
        payload={'manifest.json':json.dumps(data,indent=2,ensure_ascii=False).encode(),'恢复指南.txt':guide.replace('\n','\r\n').encode('utf-8-sig'),'restore.py':Path(__file__).with_name('rescue9.py').read_bytes(),'Restore.cmd':b'@echo off\r\npushd "%~dp0"\r\npy -3 -I -c "import tkinter" >nul 2>&1\r\nif errorlevel 1 (python -I restore.py) else (py -3 -I restore.py)\r\npause\r\npopd\r\n'}
        if data.get('kind')=='gguf':
            payload['test.py']=Path(__file__).with_name('demo9.py').read_bytes()
            payload['Test-GGUF.cmd']=payload['Restore.cmd'].replace(b'restore.py',b'test.py')
        # Save one portable copy of the manager per build, without credentials or local preferences.
        import io,zipfile,hashlib
        folder=Path(__file__).resolve().parent
        buf=io.BytesIO()
        names='Start.cmd edition.txt version.py queue_store.py update_ui.py catalog_ui.py catalog_store.py public_catalog.py software_update.py direct101.py model_updates.py comfy.py start.py tips100.py views96.py offline_ui.py vault9.py rescue9.py demo9.py restore9.py providers9.py assistant_ui.py dashboard.py engine.py sources91.py tasks91.py cleanup92.py community.py inventory.py layout.py local_schedule.py maintenance.py monitor.py watch.py watch_ui.py shelf.py retention.py codex_bridge.py catalog.json 39项来源核对表.txt track93.py talk94.py queue95.py 使用说明.txt 社区模型来源与取舍.txt README.md CHANGELOG.md LICENSE NOTICE THIRD_PARTY_NOTICES.md DISCLAIMER.md CONTRIBUTING.md CODE_OF_CONDUCT.md SECURITY.md 05-收藏凭据.txt'.split()
        if (folder/'release-index.json').is_file():names.append('release-index.json')
        with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
            for name in names:
                z.writestr(zipfile.ZipInfo('AI-Archive-v'+VERSION+'/'+name),(folder/name).read_bytes(),compress_type=zipfile.ZIP_DEFLATED)
        raw=buf.getvalue();h=hashlib.sha256(raw).hexdigest()
        copy=e.safe(root,'Offline/Tools/AI-Archive-'+VERSION+'-'+h[:16]+'.zip')
        v.budget(root,sum(map(len,payload.values()))+300+(0 if copy.exists() else len(raw)),reserve,ev)
        if not copy.exists():
            copy.parent.mkdir(parents=True,exist_ok=True)
            with copy.open('xb') as f:f.write(raw)
        elif v.checksum(copy,ev,report=lambda *_:None)!=h:raise e.Invalid('管理器备份异常，请保留并检查 '+str(copy))
        payload['恢复指南.txt']+=('\r\n管理器副本存放在 Offline/Tools/'+copy.name+'  SHA-256 '+h).encode('utf8')
        e.stopcheck(ev)
        out=e.safe(root,target[:-1]);out.mkdir(parents=True)
        for name,b in payload.items():
            with (out/name).open('xb') as f:f.write(b)
        return out
