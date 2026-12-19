import tempfile,threading,time,unittest,hashlib,contextlib
from pathlib import Path
from unittest.mock import patch,Mock
from check51 import Response
import engine as e,inventory as inv,start,queue95 as q,tasks91,monitor
class Widget:
 def __init__(self,*args,**kw):
  self.props=dict(kw);self.children=[];self.v=kw.get('value','')
  if args and isinstance(args[0],Widget):args[0].children.append(self)
 def __getattr__(self,key):return lambda *a,**kw:None
 def __setitem__(self,k,v):self.props[k]=v
 def config(self,**kw):self.props.update(kw)
 def winfo_children(self):return self.children[:]
 def destroy(self):self.children.clear()
 def cget(self,k):return self.props.get(k)
 def get(self):return self.v
 def set(self,v):self.v=v
 def yview(self):return (0,.5)
 def winfo_screenwidth(self):return 1366
 def winfo_screenheight(self):return 850
class Test(unittest.TestCase):
 def setUp(self):
  stack=contextlib.ExitStack();self.addCleanup(stack.close)
  self.root=Path(stack.enter_context(tempfile.TemporaryDirectory()))
  for lib,classes in [(start.tk,'Frame Button Checkbutton Text Canvas Label Toplevel StringVar BooleanVar'),(start.ttk,'Label Scrollbar Treeview Style Entry Progressbar Combobox')]:
   for c in classes.split():stack.enter_context(patch.object(lib,c,Widget))
  for name in ['showerror','showinfo','askyesno']:
   setattr(self,name,stack.enter_context(patch.object(start.messagebox,name,return_value=True)))
  self.order=[];self.data=b'abcde'*11000
  self.sha=hashlib.sha256(self.data).hexdigest()
  def entries(repo,spec,ev):
   self.order.append(('plan',repo))
   url='https://huggingface.co/'+repo+'/resolve/'+spec[1]+'/x.safetensors'
   return {'x.safetensors':(len(self.data),self.sha)},[e.File(spec[2]+'/x.safetensors',url,len(self.data),self.sha)]
  stack.enter_context(patch.object(e,'query_sources',side_effect=entries))
  self.net=stack.enter_context(patch.object(e,'request',side_effect=lambda url,n=0,**kwargs:Response(self.data,n)))
  self.app=a=start.Archive(Widget());a.root=self.root;a.items=inv.scan(self.root)[0]
  a.protect.set(False);a.reserve.set('0');a.rebuild()
  self.app.cv.yview()
 def click(self,tag):
  a=self.app;i=next(i for i,r in enumerate(a.rows) if r.tag==tag)
  b=a.actions[i];self.assertNotEqual(b.cget('state'),'disabled');b.cget('command')()
 def color(self,tag):
  a=self.app;i=next(i for i,r in enumerate(a.rows) if r.tag==tag)
  return a.cards[i].cget('bg')
 def until(self,condition):
  limit=time.monotonic()+6
  while time.monotonic()<limit:
   self.app.pump()
   if condition():return
   time.sleep(.006)
  self.fail((self.app.info.props,self.app.busy,self.showerror.call_args))
 def idle(self):self.until(lambda:self.app.busy is None and not self.app.scanning)
 def test_three_no_overlap(self):
  a=self.app
  old=inv.verify
  def verify(x,ev,report):
   self.order.append(('verify',x.tag));return old(x,ev,report)
  with patch.object(inv,'verify',side_effect=verify):
   self.click('02');self.click('03');self.click('04')
   self.assertEqual(self.color('03'),q.COLORS['pending'])
   self.assertEqual(self.color('02'),q.COLORS['running'])
   i=next(i for i,r in enumerate(a.rows) if r.tag=='06');self.assertEqual(a.actions[i].cget('state'),'disabled')
   a.begin(5);self.assertEqual(len(a.lane.jobs),3);self.assertTrue(self.showinfo.called)
   self.idle()
  self.assertFalse(self.showerror.called,self.showerror.call_args)
  self.assertEqual([k for k,v in self.order],['plan','verify']*3)
  self.assertEqual([v for k,v in self.order if k=='verify'],['02','03','04'])
  self.assertEqual(self.net.call_count,3);self.assertEqual(a.lane.jobs,[])
  for key in ['02','03','04']:
   self.assertEqual(self.color(key),q.COLORS['ok'])
   self.assertEqual(a.items[key].status,'校验通过');self.assertTrue(a.items[key].meta['verified'])
  self.assertEqual(self.color('06'),'white')
 def test_pause_verify_continue(self):
  gate=threading.Event();a=self.app
  def pause(x,ev,report):
   gate.set()
   if not ev.wait(5):raise RuntimeError('timeout')
   e.stopcheck(ev)
  with patch.object(inv,'verify',side_effect=pause):
   self.click('02');self.click('03')
   self.until(lambda:a.checking and gate.is_set())
   self.assertEqual(a.drop.cget('state'),'disabled')
   a.cancel();self.idle()
  self.assertEqual(self.net.call_count,1)
  self.assertEqual(len(a.lane.jobs),2)
  self.assertEqual(a.items['02'].status,'齐全待校验')
  a.resume_lane();self.idle()
  self.assertEqual(self.net.call_count,2)
  self.assertEqual(a.items['03'].status,'校验通过')
 def test_damage_holds_queue(self):
  old=inv.verify;a=self.app
  def damage(x,ev,report):
   (self.root/x.rows[0]['path']).write_bytes(b'z'*len(self.data))
   return old(x,ev,report)
  with patch.object(inv,'verify',side_effect=damage):
   self.click('02');self.click('04');self.idle()
  self.assertEqual(len(a.lane.jobs),2);self.assertTrue(self.showerror.called)
  self.assertEqual(a.items['02'].status,'校验异常')
  self.assertEqual(self.net.call_count,1)
  a.remove_waiting('02');self.assertEqual(self.color('02'),q.COLORS['bad'])
  self.assertTrue((self.root/a.items['02'].rows[0]['path']).exists())
  a.resume_lane();self.idle()
  self.assertEqual(a.items['04'].status,'校验通过')
 def test_waiting_remove_and_duplicate(self):
  a=self.app;self.click('02');self.click('03')
  a.begin(2);self.assertTrue(self.showinfo.called);self.assertEqual(len(a.lane.jobs),2)
  self.click('03');self.assertEqual(len(a.lane.jobs),1)
  self.click('04');a.remove_waiting('02')
  self.idle();self.assertEqual(self.net.call_count,2)
  self.assertFalse((self.root/tasks91.planrel('03')).exists())
 def test_pause_source_then_recover(self):
  with patch.object(e,'plan',side_effect=e.Invalid('来源异常')):
   self.click('02');self.click('03');self.idle()
  self.assertEqual(self.net.call_count,0)
  self.assertEqual(len(self.app.lane.jobs),2)
  self.app.resume_lane();self.idle()
  self.assertEqual(self.net.call_count,2)
 def test_verify_only_job(self):
  a=self.app
  e.run(self.root,e.CAT[1],None,threading.Event(),lambda *x:None,mode='only')
  a.items=inv.scan(self.root)[0];a.rebuild()
  self.assertEqual(self.color('02'),q.COLORS['check'])
  self.click('03');self.click('02');self.idle()
  self.assertEqual(self.net.call_count,2)
  self.assertEqual(self.color('02'),q.COLORS['ok'])
 def test_wrong_volume(self):
  a=self.app
  self.click('02');self.click('03')
  a.lane.jobs[-1].folder=('other',1,1);self.idle()
  self.assertEqual(self.net.call_count,1);self.assertTrue(self.showerror.called)
  self.assertEqual(a.lane.jobs[0].tag,'03')
 def test_budget_and_choices(self):
  d=dict(e.CAT[19]);job=q.Job(19,d,'gpu',q.disk(self.root),approved=1000)
  lane=q.Lane();lane.add(job);d['talk94']='full'
  self.assertEqual(lane.jobs[0].item['talk94'],'core')
  self.assertTrue(job.accepted(990,990,40e9,30e9));self.assertFalse(job.accepted(1111,500,40e9,30e9))
  self.assertFalse(job.accepted(999,999,30e9,30e9))
 def test_stale_record(self):
  self.app.begin(1,None,'02-123456789.json');self.idle()
  self.assertTrue(self.showerror.called);self.assertEqual(self.net.call_count,0)
 def test_verified_local_only(self):
  with patch.object(e,'plan',return_value=[e.File('Models/Qwen4-35B-A3B/x.bin','https://huggingface.co/model/resolve/abc/x.bin',len(self.data),'')]):
   self.click('02');self.idle()
  self.assertEqual(self.app.items['02'].status,'本地一致')
  self.assertEqual(self.color('02'),q.COLORS['local'])
 def test_error_four_files(self):
  files=[e.File('Models/abc/'+k,'https://huggingface.co/x/'+k,5,'a'*40) for k in ('LICENSE','.gitattributes','tokenizer_config.json','README.md')]
  for f in files:f.domestic_only=True
  with patch.object(e,'plan',return_value=files),self.assertRaisesRegex(e.Invalid,'README.md'):
   e.run(self.root,e.CAT[3],None,threading.Event(),lambda *x:None)
 def test_late_cancel_cannot_target_successor(self):
  a=self.app
  a.busy=1;a.active_tag='02';a.latest='first'
  a.lane.add(q.Job(1,e.CAT[1],'',q.disk(self.root)))
  a.lane.add(q.Job(2,e.CAT[2],'',q.disk(self.root)))
  def advance(*args,**kw):
   a.lane.remove('02');a.pause=threading.Event();a.active_tag='03';a.busy=2
   return True
  self.askyesno.side_effect=advance
  a.drop_active()
  self.assertIsNone(a.cancel_tag);self.assertFalse(a.pause.is_set())
 def test_queued_edition_and_matching_manifest(self):
  d=inv.edition(e.CAT[1],['a'*40]);a=self.app
  self.click('04');a.begin(1,d);self.idle()
  self.assertEqual(a.items[d['edition']].status,'校验通过')
  self.assertEqual(a.items['02'].status,'未下载')
  self.assertFalse(self.showerror.called)
