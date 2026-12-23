import unittest,ast
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import tips100 as t
import start,engine,inventory

class Widget:
 def __init__(self,*args,**kw):
  self.kw=kw
  self.visible=True
  self.events={}
  self.pending={}
  self.key=0
  self.gone=False
 def winfo_class(self):return self.kw.get('kind','Button')
 def cget(self,key):return self.kw.get(key,'')
 def config(self,**kw):self.kw.update(kw)
 def winfo_pointerxy(self):return 1364,764
 def winfo_viewable(self):return self.visible
 def winfo_containing(self,x,y):return self
 def winfo_toplevel(self):return self
 def winfo_screenwidth(self):return 1366
 def winfo_screenheight(self):return 768
 def winfo_reqwidth(self):return 360
 def winfo_reqheight(self):return 70
 def destroy(self):self.gone=True
 def nop(self,*args,**kw):pass
 withdraw=overrideredirect=attributes=pack=update_idletasks=deiconify=nop
 def geometry(self,arg):self.geo=arg
 def after(self,ms,fn):
  self.key+=1
  self.pending[self.key]=(ms,fn)
  return self.key
 def after_cancel(self,key):self.pending.pop(key,None)
 def fire(self):
  delay,fn=self.pending.pop(next(iter(self.pending)))
  fn()
 def bind_all(self,evt,fn,add):assert add=='+';self.events[evt]=fn
 def event(self,key,w):self.events['<'+key+'>'](SimpleNamespace(widget=w))

class HelpTests(unittest.TestCase):
 def setUp(self):
  self.root=r=Widget()
  self.h=t.Help(r)
  for k in ('Toplevel','Label'):
   p=patch.object(t.tk,k,Widget);p.start();self.addCleanup(p.stop)
 def test_hover_dynamic_disabled(self):
  r,h=self.root,self.h
  w=Widget(text='检测来源',command=lambda:self.fail('invoked'))
  r.event('Enter',w)
  self.assertIsNone(h.popup)
  self.assertEqual(r.pending[h.timer][0],450)
  r.fire()
  self.assertIn('不下载权重',h.body.cget('text'))
  w.config(text='停止检测')
  r.fire()
  self.assertIn('停止来源',h.body.cget('text'))
  w.config(text='队列已满',state='disabled')
  r.fire()
  self.assertIn('暂不可用',h.body.cget('text'))
  self.assertIn('移出',h.body.cget('text'))
  w.visible=False;r.fire()
  self.assertFalse(r.pending);self.assertIsNone(h.popup)
 def test_leave_stale_and_cancel(self):
  for e in ('Leave','Destroy','Unmap','KeyPress','ButtonPress','MouseWheel'):
   r,h=self.root,self.h
   w=Widget(text='取消并永久清理',command=lambda:self.fail('deleted'))
   r.event('Enter',w)
   stale=r.pending[h.timer][1];r.event(e,w);self.assertFalse(r.pending)
   r.event('Enter',w);stale();self.assertIsNone(h.popup)
   r.fire()
   self.assertIn('永久',h.body.cget('text'))
   old=h.popup
   r.event(e,w);self.assertTrue(old.gone);self.assertFalse(r.pending)
 def test_empty_and_modal(self):
  r=self.root
  for w in (Widget(kind='Label',text='无关'),Widget(kind='Canvas'),'.native'):
   r.event('Enter',w)
   self.assertFalse(r.pending)
  w=t.note(Widget(kind='TCombobox',state='disabled'),t.RESERVE,lambda:'正在校验')
  r.event('Enter',w);r.fire()
  self.assertIn('10 GB',self.h.body.cget('text'))
  self.assertIn('正在校验',self.h.body.cget('text'))
  r.event('Destroy',Widget())
  self.assertIsNotNone(self.h.popup)
 def test_position(self):
  for l,top,rt,btm in [(0,0,1366,768),(-1920,0,0,1080),(0,-1080,1920,0)]:
   for x in (l,l+20,rt-1):
    for y in (top,top+54,btm-1):
     px,py=t.position(x,y,366,90,(l,top,rt,btm))
     self.assertTrue(l<=px<rt-366 and top<=py<btm-90)
     self.assertFalse(px<=x<=px+366 and py<=y<=py+90)
 def test_all_controls(self):
  labels=set()
  for name in ('dashboard','start','views96','watch_ui','offline_ui','assistant_ui','update_ui'):
   p=Path(t.__file__).parent/(name+'.py')
   for c in ast.walk(ast.parse(p.read_text())):
    if not isinstance(c,ast.Call):continue
    key=getattr(c.func,'attr',getattr(c.func,'id',None))
    if key in ('button','btn','action','b') and len(c.args)>1:arg=c.args[1]
    elif key in ('Button','Checkbutton'):
     arg=next(a.value for a in c.keywords if a.arg=='text')
    elif key=='append' and c.args and isinstance(c.args[0],ast.Tuple) and getattr(c.func.value,'id','') in ('group','items'):
     arg=c.args[0].elts[0]
    else:continue
    if isinstance(arg,ast.Constant) and isinstance(arg.value,str):labels.add(arg.value)
  self.assertGreater(len(labels),85)
  for d in engine.CAT:labels.add(start.Archive.caption(None,d))
  labels.update('隐藏选中 恢复显示 整理目录 撤销整理 导出库存 查重复 制作迁盘清单 核对迁盘 移出队列 加入队列 队列已满 进行中 自检中 继续下载 补充下载 排队校验 查看问题 恢复提醒 停止检测 停止检测中 暂停队列'.split())
  labels.update(['设置 · 2','查新报告 12/14','权重跟踪 · 3','离线保障中心 · 22','魔搭候选 4','我确认这 3 个旧版匹配文件','无旧版待确认文件。'])
  for org in inventory.PUBLISHERS:labels.add(org+' 主页')
  self.assertFalse([s for s in labels if not t.meaning(s)])
  for label in labels:
   self.assertIn('暂不可用',t.explain(Widget(text=label,state='disabled')))
 def test_quick_paths(self):
  self.assertIn('去重',t.meaning('离线保障中心 · 22'))
  self.assertIn('月/日',t.meaning('查新报告 12/14'))
  self.assertIn('未读',t.meaning('权重跟踪 · 3'))
  self.assertIn('代理',t.explain(Widget(kind='Label',text='自动选源 · 魔搭优先')))
  self.assertNotEqual(t.explain(t.note(Widget(text='打开目录'),t.HINTS['打开模型目录'])),t.meaning('打开目录'))
  self.assertEqual(engine.DEFAULT_RESERVE_GB,10)
 def test_management_reason(self):
  import dashboard
  dlg=SimpleNamespace(readonly=True,running=False,detail_btn=Widget(text='查看明细'),verify_btn=Widget(text='校验选中'),tools_btn=Widget(text='工具'),open_btn=Widget(text='打开模型目录'),saved=lambda:[item],check_btn=Widget(text='检查更新'))
  dashboard.Dashboard.controls(dlg,None)
  self.assertIn('只供浏览',t.explain(dlg.tools_btn))
  self.assertIn('先选中',t.explain(dlg.detail_btn))
  dlg.readonly=False
  item=SimpleNamespace(d={},rows=[1],record=True,status='校验通过')
  dashboard.Dashboard.controls(dlg,item)
  self.assertIn('没有适用',t.explain(dlg.check_btn))
  self.assertNotIn('暂不可用',t.explain(dlg.verify_btn))
  item.d['repos']=['Test']
  dashboard.Dashboard.controls(dlg,item)
  self.assertNotIn('暂不可用',t.explain(dlg.check_btn))
