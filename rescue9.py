"""Standalone offline restore tool. No network or execution of archived components."""
import hashlib,os,shutil,sys,json,re
from pathlib import Path

def checked(parent,rel):
    parts=rel.split('/')
    for seg in parts:
        if not seg or seg[-1] in ' .' or re.search(r'[<>:"\\|?*\x00-\x1f]',seg) or re.match(r'(?i)^(aux|prn|con|nul|com\d|lpt\d)(\.|$)',seg):
            raise ValueError('路径异常')
        p=parent/seg
        if p.is_symlink() or (p.exists() and getattr(p.lstat(),'st_file_attributes',0)&0x400):raise ValueError('请勿使用链接')
        parent=p
    return parent

def restore(folder,dest):
    data=json.loads((folder/'manifest.json').read_text(encoding='utf8'))
    root=folder.parents[3]
    if root==dest or root in dest.parents or dest.exists():raise ValueError('请在收藏目录外选择新的恢复目录，避免覆盖。')
    if shutil.disk_usage(dest.parent).free<sum(f['size'] for f in data['files']):raise ValueError('目标盘空间不足')
    dest.mkdir()
    for f in data['files']:
        h=f['sha']
        if not re.fullmatch(r'[0-9a-f]{64}',h):raise ValueError('无效校验码')
        src=checked(root,'Offline/objects/'+h[:2]+'/'+h)
        out=checked(dest,f['restore']);out.parent.mkdir(exist_ok=True,parents=True)
        print('正在还原',out.name)
        digest=hashlib.sha256()
        with src.open('rb') as i,out.open('xb') as o:
            for block in iter(lambda:i.read(2**20),b''):
                digest.update(block);o.write(block)
        if digest.hexdigest()!=h or out.stat().st_size!=f['size']:
            out.unlink()
            raise ValueError('内容校验失败，停止恢复。请复核保障库。')
    for r in data['models']:
        p=checked(root,r['path'])
        if not p.is_file() or p.stat().st_size!=r['bytes']:raise ValueError('模型路径或长度发生变化，请在管理器中重新校验和生成恢复单。')
    shutil.copyfile(folder/'manifest.json',dest/'manifest.json')
    shutil.copyfile(folder/'恢复指南.txt',dest/'恢复指南.txt')
    print('组件已还原。权重留在原盘，仅核对文件长度。请按恢复指南操作。')
if __name__=='__main__':
    from tkinter import Tk,filedialog,messagebox
    w=Tk();w.withdraw()
    try:
        path=filedialog.askdirectory(title='选择工作目录，程序将在其中新建 AI-Restored 子目录')
        if path:
            dest=Path(path).resolve()/'AI-Restored'
            restore(Path(__file__).resolve().parent,dest)
            messagebox.showinfo('离线恢复','组件校验完成，未执行任何安装。\n'+str(dest))
    except Exception as ex:
        messagebox.showerror('恢复未完成','请勿使用未完成的副本。\n'+str(ex));sys.exit(1)
