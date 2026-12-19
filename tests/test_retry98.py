import unittest,tempfile,threading,hashlib,contextlib
from pathlib import Path
from unittest.mock import patch,Mock
from urllib.error import URLError, HTTPError
import engine as e
import views96
import test_lane95 as lane
from check51 import Response

def nop(*a):pass
class PreferMS(unittest.TestCase):
 def setUp(self):
  self.s=s=contextlib.ExitStack()
  self.addCleanup(s.close)
  self.ev=threading.Event()
  self.wait=s.enter_context(patch.object(self.ev,'wait',return_value=False))
  self.root=Path(s.enter_context(tempfile.TemporaryDirectory()))
  self.data=b'abcdef'*100
  self.d=e.CAT[3]
  self.repo,self.rev,self.folder=self.d['repos'][0]
  self.sha=hashlib.sha256(self.data).hexdigest()
  self.f=self.file('a.bin')
 def file(self,name):
  return e.File(self.folder+'/'+name,'https://huggingface.co/'+self.repo+'/resolve/'+self.rev+'/'+name,len(self.data),self.sha,domestic=e.ms_url(self.repo,name))
 def test_retry_exhausted_no_consent(self):
  with patch.object(e,'request',side_effect=URLError('down')) as req:
   with self.assertRaises(e.Stopped):e.transfer(self.root,self.f,self.ev,nop)
   self.assertEqual([c.args[0] for c in req.call_args_list],[self.f.domestic]*4)
   self.assertEqual([c.args[0] for c in self.wait.call_args_list],[2,5,10])
 def test_resume_existing_and_manual_retry(self):
  dst,part=e.paths(self.root,self.f);part.parent.mkdir();part.write_bytes(self.data[:50])
  callback=Mock(return_value='retry')
  with patch.object(e,'request',side_effect=[TimeoutError()]*4+[Response(self.data,50)]) as req:
   e.transfer(self.root,self.f,self.ev,nop,callback)
   self.assertEqual([c.args for c in req.call_args_list],[(self.f.domestic,50)]*5)
   self.assertEqual(callback.call_count,1)
   self.assertEqual(callback.call_args.args[2],50)
   self.assertEqual(dst.read_bytes(),self.data)
   self.assertEqual(self.f.used,'魔搭')
 def test_stop_during_countdown(self):
  self.wait.return_value=True
  with patch.object(e,'request',side_effect=TimeoutError()) as req:
   cb=Mock(return_value='hf')
   with self.assertRaises(e.Stopped):e.transfer(self.root,self.f,self.ev,nop,cb)
   cb.assert_not_called();self.assertEqual(req.call_count,1)
 def test_metadata_timeout_then_recovers(self):
  f=self.f;f.domestic=''
  unknown=e.UnknownIndex(self.repo)
  with patch.object(e,'query_sources',side_effect=[(unknown,[f])]+[(unknown,None)]*3+[({'a.bin':(len(self.data),self.sha)},None)]) as qs,patch.object(e,'request',return_value=Response(self.data)) as req:
   e.run(self.root,self.d,None,self.ev,nop,on_source=lambda *args:'retry')
   self.assertEqual(qs.call_count,5)
   self.assertIn('modelscope.cn',req.call_args.args[0])
 def test_metadata_timeout_not_absence(self):
  self.ev=threading.Event()
  with patch.object(e,'ms_index',side_effect=TimeoutError()):
   self.assertIsInstance(e.query_sources(self.repo,None,self.ev)[0],e.UnknownIndex)
  with patch.object(e,'ms_index',side_effect=HTTPError('https://modelscope.cn',404,'missing',{},None)):
   self.assertIs(type(e.query_sources(self.repo,None,self.ev)[0]),dict)
 def test_unknown_approval_is_per_file(self):
  a,b=self.f,self.file('b.bin')
  a.domestic=b.domestic=''
  unknown=e.UnknownIndex(self.repo)
  decision=Mock(side_effect=['hf','pause'])
  with patch.object(e,'query_sources',return_value=(unknown,[a,b])),patch.object(e,'request',return_value=Response(self.data)) as req:
   with self.assertRaises(e.Stopped):e.run(self.root,self.d,None,self.ev,nop,on_source=decision)
   self.assertEqual(req.call_count,1)
   self.assertEqual(req.call_args.args[0],a.url)
   self.assertEqual(decision.call_count,2)
 def test_hf_only_after_consent(self):
  f=self.f;ms=f.domestic
  cb=Mock(side_effect=['retry','hf'])
  with patch.object(e,'request',side_effect=[TimeoutError()]*8+[Response(self.data)]) as req:
   e.transfer(self.root,f,self.ev,nop,cb)
   self.assertEqual([call.args[0] for call in req.call_args_list],[ms]*8+[f.url])
   self.assertEqual(f.used,'HF')
 def test_missing_auto_unchanged(self):
  f=self.f;f.domestic=''
  cb=Mock(return_value='pause')
  with patch.object(e,'query_sources',return_value=({'another.bin':(3,self.sha)},[f])),patch.object(e,'request',return_value=Response(self.data)) as req:
   e.run(self.root,self.d,None,self.ev,nop,on_source=cb)
   cb.assert_not_called()
   self.assertEqual(req.call_args.args[0],f.url)
 def test_no_hf_url(self):
  self.f.url=self.f.domestic
  cb=Mock(return_value='hf')
  with patch.object(e,'request',side_effect=TimeoutError()) as req:
   with self.assertRaises(e.Stopped):e.transfer(self.root,self.f,self.ev,nop,cb)
   self.assertFalse(cb.call_args.args[-1])
   self.assertEqual(req.call_count,4)
 def test_local_reuse_no_choice(self):
  dst,tmp=e.paths(self.root,self.f);dst.parent.mkdir(parents=True);dst.write_bytes(self.data)
  with patch.object(e,'request') as req:
   cb=Mock()
   e.transfer(self.root,self.f,self.ev,nop,cb)
   req.assert_not_called();cb.assert_not_called()
 def test_queue_pause_and_resume(self):
  h=lane.Test()
  h.setUp();self.addCleanup(h.doCleanups)
  a=h.app
  h.net.side_effect=TimeoutError()
  with patch.object(e,'MS_DELAYS',(0,0,0)),patch.object(views96,'source_choice',return_value='pause') as cb:
   h.click('04');h.click('03');h.idle()
   self.assertEqual(len(a.lane.jobs),2)
   self.assertEqual(cb.call_count,1)
   self.assertEqual(h.net.call_count,4)
   self.assertTrue(all('modelscope.cn' in c.args[0] for c in h.net.call_args_list))
   h.net.side_effect=lambda u,n=0:Response(h.data,n)
   a.resume_lane();h.idle()
   self.assertEqual(a.lane.jobs,[])
   self.assertEqual(a.items['04'].status,'校验通过')
   self.assertEqual(a.items['03'].status,'校验通过')
   self.assertFalse(h.showerror.called)
 def test_dialog_choices_close_pause(self):
  h=lane.Test()
  h.setUp();self.addCleanup(h.doCleanups)
  a=h.app
  for name,expect in [('重试魔搭','retry'),('暂停队列','pause'),('仅此文件用 HF','hf'),(None,'pause')]:
   def wait(dialog):
    row=dialog.children[1].children[-1]
    if name:next(b for b in row.children if b.cget('text')==name).cget('command')()
   a.w.wait_window=wait
   self.assertEqual(views96.source_choice(a,'shard',100,40,'网络异常',True),expect)
