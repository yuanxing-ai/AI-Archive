import sys,io,threading,json,hashlib,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import engine as e
class Response(io.BytesIO):
 def __init__(self,data,n=0,probe=False):
  super().__init__(data[n:]);self.status=206 if n or probe else 200
  self.headers={'Content-Length':str(len(data)-n),'Content-Range':f'bytes {n}-{len(data)-1}/{len(data)}'}
class Check(unittest.TestCase):
 def setUp(self):
  self.ev=threading.Event();self.d=tempfile.TemporaryDirectory();self.root=Path(self.d.name)
  self.data=b'b'*(2*e.CHUNK+25);self.records=[]
  self.f=e.File('Models/Test/1.bin','https://huggingface.co/foo/bar/resolve/main/1.bin',len(self.data),hashlib.sha256(self.data).hexdigest())
  self.paths=e.paths(self.root,self.f)
  def net(url,n=0,probe=False):
   self.records.append((url,n))
   if 'modelscope.cn' in url:return Response(b'{"Code":404}')
   if '/api/models/' in url:
    sha=url.split('?')[0].split('/')[-1]
    if sha=='main':sha='f'*40
    return Response(json.dumps({'sha':sha,'siblings':[dict(rfilename='1.bin',size=self.f.size,lfs=dict(sha256=self.f.digest)),dict(rfilename='dir/config.json',size=2,blobId=hashlib.sha1(b'blob 2\x00{}').hexdigest())]}).encode())
   return Response(b'{}' if url.endswith('config.json') else self.data,n,probe)
  self.mock=patch.object(e,'request',side_effect=net);self.mock.start()
 def tearDown(self):self.mock.stop();self.d.cleanup()
 def go(self,fn=lambda *args:None):return e.transfer(self.root,self.f,self.ev,fn)
 def test_20_plans(self):
  self.assertEqual(len(e.CAT),39)
  for d in e.CAT[:20]:
   if d['id']==20:d=dict(d,talk94='full')
   fs=e.plan(d,'NVIDIA x64',self.ev,lambda *x:None)
   self.assertEqual(len(fs),{1:1,5:4,9:1,10:3,18:4,19:2}.get(d['id'],2))
   for f in fs:e.paths(self.root,f)
 def test_repository(self):
  d=e.CAT[1];e.run(self.root,d,None,self.ev,lambda *a:None)
  self.assertEqual((self.root/'Models/Qwen4-35B-A3B/1.bin').read_bytes(),self.data)
  self.assertTrue((self.root/'Models/Qwen4-35B-A3B/dir/config.json').exists())
  self.assertEqual(len(list((self.root/'_archive_records').glob('*.json'))),1)
 def test_resume(self):
  with self.assertRaises(e.Stopped):self.go(lambda *a:self.ev.set())
  self.assertEqual(self.paths[1].stat().st_size,256*1024)
  self.ev.clear();self.go();self.assertEqual(self.records[-1][1],256*1024);self.assertEqual(self.paths[0].read_bytes(),self.data)
 def test_existing(self):
  self.go();self.go();self.assertEqual(len(self.records),1)
  self.paths[0].write_bytes(b'other')
  with self.assertRaises(e.Invalid):self.go()
  self.assertEqual(self.paths[0].read_bytes(),b'other')
 def test_corrupt(self):
  self.f.digest='e'*64
  with self.assertRaises(e.Invalid):self.go()
  self.assertFalse(self.paths[0].exists())
 def test_ignored_range(self):
  with self.assertRaises(e.Stopped):self.go(lambda *a:self.ev.set())
  self.ev.clear()
  with patch.object(e,'request',return_value=Response(self.data)):self.go()
  self.assertEqual(self.paths[0].read_bytes(),self.data)
 def test_incorrect_range(self):
  with patch.object(e,'request',return_value=Response(self.data,166)):
   with self.assertRaises(e.Invalid):self.go()
 def test_low_space(self):
  with patch('shutil.disk_usage') as usage:
   usage.return_value.free=100
   with self.assertRaises(e.Invalid):e.run(self.root,e.CAT[2],None,self.ev,lambda *a:None)
 def test_bad_path(self):
  for rel in ['../file','sub/../file','X:/root','CON','a\\b','file:xyz','/abs']:
   with self.assertRaises(e.Invalid):e.safe(self.root,rel)
 def test_unpinned(self):
  self.assertIn('/'+'f'*40+'/',e.plan(e.CAT[11],None,self.ev,lambda *x:None)[0].url)
 def test_pair(self):
  e.run(self.root,e.CAT[17],None,self.ev,lambda *a:None)
  self.assertEqual(len(list(self.root.rglob('1.bin'))),2)
 def test_versions(self):
  self.assertEqual(sum(len(i.get("repos",[])) for i in e.CAT[:20]),16)
  self.assertEqual(sum(1 for i in e.CAT[:20] for r in i.get('repos',[]) if len(r[1])==40),7)
  self.assertEqual(len(e.CAT[8]['gpu']),5)
if __name__=='__main__':unittest.main()
