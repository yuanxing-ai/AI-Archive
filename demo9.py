"""User-initiated GGUF smoke test for a trusted local llama-cli.exe."""
from pathlib import Path
import os,subprocess,json,tkinter as tk
from tkinter import filedialog,messagebox

def launch():
    folder=Path(__file__).resolve().parent
    root=folder.parents[3]
    data=json.loads((folder/'manifest.json').read_text(encoding='utf8'))
    files=[r for r in data['models'] if r['path'].lower().endswith('.gguf')]
    main=sorted((r for r in files if 'lora' not in Path(r['path']).name.lower() and 'mmproj' not in Path(r['path']).name.lower()),key=lambda r:r['path'])
    adapter=[r for r in files if 'lora' in Path(r['path']).name.lower()]
    def get(r):
        path=(root/r['path']).resolve()
        if root not in path.parents or path.stat().st_size!=r['bytes']:raise ValueError('模型路径或大小不符')
        return str(path)
    for r in files:get(r)
    exe=filedialog.askopenfilename(title='选择已解压并核实来源的 llama-cli.exe',filetypes=[('llama-cli','llama-cli.exe')])
    if not exe:return
    exe=Path(exe).resolve()
    if exe.name.lower()!='llama-cli.exe':raise ValueError('请选择 llama-cli.exe')
    args=[str(exe),'-m',get(main[0]),'-c','2048','-n','96','-p','请只用一句中文介绍你自己。']
    if len(adapter)==1 and messagebox.askyesno('可选适配器','要加载 '+Path(adapter[0]['path']).name+' 吗？',default='no'):
        args+=['--lora',get(adapter[0])]
    if not messagebox.askyesno('本地试跑','请先断网并核实可执行文件及依赖。确认启动？\n'+str(exe)+'\n'+args[2],default='no'):return
    result=subprocess.run(args,cwd=exe.parent,env=dict(os.environ,HF_HUB_OFFLINE='1'))
    print('进程退出码',result.returncode,'。请人工判断实际输出。不会自动登记实测。')
if __name__=='__main__':
    tk.Tk().withdraw()
    try:launch()
    except Exception as ex:messagebox.showerror('试跑未完成',str(ex))
