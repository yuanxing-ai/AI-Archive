import unittest, tempfile, hashlib, threading, json
from pathlib import Path
from unittest.mock import patch,Mock
from urllib.error import URLError,HTTPError
from urllib.request import ProxyHandler
import engine as selected_engine
import test_lane95 as lane
import engine as e
from monitor import Meter
from check51 import Response

def sha(b):return hashlib.sha256(b).hexdigest()
class Adaptive(unittest.TestCase):
 def setUp(self):
  p=patch.object(e,'MS_DELAYS',(0,0,0));p.start();self.addCleanup(p.stop)
  t=tempfile.TemporaryDirectory()
  self.addCleanup(t.cleanup)
  self.root=Path(t.name)
  self.assertTrue(hasattr(lane.q,"ROUTING") and selected_engine is e)
  self.ev=threading.Event()
  self.m=Meter()
  self.d=e.CAT[3]
  self.org,self.rev,self.sub=self.d['repos'][0]
  self.data=b'1234567890'*44000
  def progress(n,t):self.msg.append(t)
  self.msg=[]
  self.progress=progress
  self.progress.meter=self.m
 def file(self,n='weights.safetensors'):
  return e.File(self.sub+'/'+n,'https://huggingface.co/'+self.org+'/resolve/'+self.rev+'/'+n,len(self.data),sha(self.data),domestic=e.ms_url(self.org,n))
 def test_direct_ms_only(self):
  with patch.object(e,'build_opener') as op:
   e.request(e.ms_url(self.org,'a'))
   handlers=op.call_args.args
   self.assertIsInstance(handlers[0],ProxyHandler)
   self.assertEqual(handlers[0].proxies,{})
   self.assertIsInstance(handlers[1],e.SecureRedirect)
   for u in ['https://github.com/foo/bar','https://huggingface.co/foo/bar']:
    e.request(u)
    self.assertFalse(any(isinstance(i,ProxyHandler) for i in op.call_args.args))
 def test_ms_partial_hf_range(self):
  f=self.file()
  class Interrupted(Response):
   def read1(self,n):
    if self.tell()>0:raise URLError('disconnect')
    return self.read(131072)
  def get(url,n):
   if 'modelscope' in url:
    if n:raise URLError('still down')
    return Interrupted(self.data,n)
   return Response(self.data,n)
  with patch.object(e,'request',side_effect=get) as req:
   self.assertEqual(e.transfer(self.root,f,self.ev,self.progress,on_source=lambda *args:"hf"),sha(self.data))
   self.assertEqual(req.call_args.args,(f.url,131072))
  self.assertEqual(self.m.snapshot()['by_source'],{'魔搭':131072,'HF':len(self.data)-131072})
  self.assertEqual(e.paths(self.root,f)[0].read_bytes(),self.data)
  self.assertTrue(any('本文件已确认改用 HF' in s for s in self.msg))
 def test_transient_domestic_retry_before_hf(self):
  self.data=b'z'*(16*1024**2)
  f=self.file()
  with patch.object(self.ev,'wait',return_value=False),patch.object(e,'request',side_effect=[TimeoutError(),Response(self.data)]) as req:
   e.transfer(self.root,f,self.ev,self.progress,on_source=lambda *args:"hf")
   self.assertEqual([i.args[0] for i in req.call_args_list],[f.domestic,f.domestic])
   self.assertEqual(f.used,'魔搭')
 def test_ignore_range_meter(self):
  f=self.file()
  dst,tmp=e.paths(self.root,f)
  tmp.parent.mkdir();tmp.write_bytes(self.data[:255])
  self.m.budget(len(self.data),len(self.data)-255)
  with patch.object(e,'request',side_effect=lambda url,n:Response(self.data)):
   e.transfer(self.root,f,self.ev,self.progress,on_source=lambda *args:"hf")
  state=self.m.snapshot()
  self.assertEqual(state['by_source'],{'HF':len(self.data)})
  self.assertEqual(state['left'],0)
  self.assertEqual(dst.read_bytes(),self.data)
 def test_missing_single_and_return_to_ms(self):
  d=dict(e.CAT[4])
  d['files']=[(p,u,sha(self.data)) for p,u,_ in d['files']]
  names=[e.unquote(u.split('/resolve/')[1].split('/',1)[1]) for _,u,_ in d['files']]
  ms={n:(len(self.data),sha(self.data)) for i,n in enumerate(names) if i!=1}
  with patch.object(e,'query_sources',return_value=(ms,None)),patch.object(e,'request',side_effect=lambda url,n=0,probe=False:Response(self.data,n,probe)):
   e.run(self.root,d,None,self.ev,self.progress,meter=self.m)
  rows=json.loads(next((self.root/'_archive_records').glob('*.json')).read_text())
  self.assertEqual([r['source'] for r in rows],['魔搭','HF','魔搭','魔搭'])
  self.assertTrue(any('预计下载' in s and '魔搭' in s and 'HF' in s for s in self.msg))
 def test_pause_never_falls_back(self):
  f=self.file()
  def fail(*a):
   self.ev.set()
   raise URLError('timeout')
  with patch.object(e,'request',side_effect=fail) as r:
   self.assertRaises(e.Stopped,e.transfer,self.root,f,self.ev,self.progress)
   self.assertEqual(r.call_count,1)
 def test_queue_missing_and_404_then_ms(self):
  h=lane.Test()
  h.setUp()
  self.addCleanup(h.doCleanups)
  a=h.app
  seen=[]
  def get_data(repo,spec,event):
   files=[];ms={}
   for name in ('first.bin','LICENSE','third.bin','last.bin'):
    url='https://huggingface.co/'+spec[0]+'/resolve/'+spec[1]+'/'+name
    f=e.File(spec[2]+'/'+name,url,len(self.data),sha(self.data))
    if name!='LICENSE':ms[name]=(len(self.data),sha(self.data))
    files.append(f)
   return ms,files
  def fetch(u,n=0):
   seen.append(u)
   if 'modelscope' in u and 'third.bin' in u:raise HTTPError(u,404,'missing',{},None)
   return Response(self.data,n)
  with patch.object(lane.start.views96,'source_choice',return_value='hf') as ask,patch.object(e,'query_sources',side_effect=get_data),patch.object(e,'request',side_effect=fetch):
   h.click('04');h.click('03');h.idle()
  self.assertFalse(h.showerror.called,h.showerror.call_args)
  self.assertEqual(len(a.lane.jobs),0)
  for tag in ('04','03'):
   self.assertEqual(a.items[tag].status,'校验通过')
   self.assertEqual([r['source'] for r in a.items[tag].rows],['魔搭','HF','HF','魔搭'])
  self.assertEqual(ask.call_count,2)
  self.assertEqual(len(seen),10)
  self.assertIn('HF',a.traffic.cget('text'))
  self.assertIn('魔搭',a.traffic.cget('text'))
 def test_single_without_ms_is_hf_and_autochecked(self):
  h=lane.Test();h.setUp();self.addCleanup(h.doCleanups)
  a=h.app
  d=dict(e.CAT[0]);rel,url,_=d['files'][0]
  d['files']=[(rel,url,sha(self.data))]
  with patch.object(e,'query_sources',return_value=({'another':(500,'a'*64)},None)),patch.object(e,'request',side_effect=lambda u,n=0,probe=False:Response(self.data,n,probe)) as r:
   a.begin(0,d);h.idle()
  self.assertFalse(h.showerror.called,h.showerror.call_args)
  self.assertEqual(a.items['01'].status,'校验通过')
  self.assertEqual(a.items['01'].rows[0]['source'],'HF')
  self.assertTrue(all(i.args[0]==url for i in r.call_args_list))
