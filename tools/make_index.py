"""Maintainer-only: collect public HF metadata, never model bytes or credentials."""
from pathlib import Path
import json,sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import engine as e
import community

def collect(entries,fetch):
    repos={}
    failed=[]
    for d in entries:
        if d.get('waiting') or not d.get('repos'):continue
        staged={}
        try:
            merged=[]
            for repo,revision,folder in d['repos']:
                files=fetch(repo,revision,folder)
                rows=[dict(path=f.rel,url=f.url) for f in files]
                import inventory
                commits=inventory.revisions({'repos':[[repo,revision,folder]]},rows)
                if not commits or revision not in (commits[0],'main'):raise e.Invalid('版本不符')
                if any(not f.rel.startswith(folder+'/') for f in files):raise e.Invalid('目录不符')
                out=[[f.rel[len(folder)+1:],f.size,f.digest] for f in files]
                if len({n.casefold() for n,_,_ in out})!=len(out):raise e.Invalid('路径冲突')
                if not any(f.size>0 and len(f.digest)==64 and f.rel.lower().endswith(('.bin','.pth','.pt','.gguf','.safetensors','.onnx','.ckpt')) for f in files):
                    raise e.Invalid('未取得权重')
                staged[repo]=dict(commit=commits[0],files=out)
                merged.extend(files)
            selected=community.select(d,merged)
            if community.badge(d) and community.mixed(selected):raise e.Invalid('规格不明确')
            repos.update(staged)
        except (e.Invalid,OSError,ValueError,KeyError,TypeError,e.http.client.HTTPException) as ex:
            failed.append(d['id'])
            print('Unavailable: %02d (%s)'%(d['id'],type(ex).__name__))
    return dict(schema=1,repos=repos,missing=failed)

if __name__=='__main__':
    data=collect(e.CAT,e.repository)
    if not data['repos']:raise SystemExit('No confirmed public repositories. Check network access.')
    raw=json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
    if len(raw)>32*1024**2:raise SystemExit('Index too large')
    (ROOT/'release-index.json').write_bytes(raw)
    print('Indexed repositories:',len(data['repos']),'Missing item IDs:',data['missing'])
