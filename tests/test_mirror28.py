import unittest,threading,tempfile,hashlib
from unittest.mock import patch
from pathlib import Path
from check51 import Response
import engine as e
class Mirror(unittest.TestCase):
 def setUp(self):
    self.d=e.CAT[27];self.repo,self.rev,self.path=self.d['repos'][0];self.ev=threading.Event()
    self.content=b'weights for test';self.digest=hashlib.sha256(self.content).hexdigest()
    self.name='model-00001-of-00018.safetensors';self.ms={self.name:(len(self.content),self.digest)}
    self.f=e.File(self.path+'/'+self.name,'https://huggingface.co/'+self.repo+'/resolve/'+self.rev+'/'+self.name,len(self.content),self.digest)
    self.msg=[]
 def plan(self):
    with patch.object(e,'query_sources',return_value=(self.ms,[self.f])) as q:
        out=e.plan(self.d,'',self.ev,self.msg.append)
        self.assertEqual(q.call_args.args[0],e.MIRROR28);return out[0]
 def test_match(self):
    f=self.plan();self.assertIn(e.MIRROR28,f.domestic);self.assertIn('1/1',self.msg[-1])
 def test_changed(self):
    self.ms[self.name]=(len(self.content),'0'*64);self.assertFalse(self.plan().domestic)
 def test_missing_sha(self):
    self.ms[self.name]=(len(self.content),'');self.assertFalse(self.plan().domestic)
 def test_no_list(self):
    self.ms={};self.assertFalse(self.plan().domestic);self.assertIn('清单不可用',self.msg[-1])
 def test_resume(self):
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp);dst,tmp=e.paths(root,self.f);tmp.parent.mkdir();tmp.write_bytes(self.content[:4])
        f=self.plan()
        with patch.object(e,'request',side_effect=lambda u,n:Response(self.content,n)) as req:
            self.assertEqual(e.transfer(root,f,self.ev,lambda *_:None),self.digest)
            req.assert_called_once_with(f.domestic,4);self.assertEqual(dst.read_bytes(),self.content)
 def test_wrong_data(self):
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp);f=self.plan()
        with patch.object(e,'request',side_effect=lambda u,n:Response(self.content if u==self.f.url else b'x'*len(self.content),n)):
            choices=[]
            e.transfer(root,f,self.ev,lambda *_:None,on_source=lambda *args:choices.append(args) or 'hf')
            self.assertEqual(len(choices),1)
            self.assertIn('哈希不符',choices[0][3])
            self.assertEqual(f.used,'HF')
            self.assertEqual(e.paths(root,f)[0].read_bytes(),self.content)
 def test_original(self):
    with patch.object(e,'repository',return_value=[self.f]),patch.object(e,'query_sources') as q:
        self.assertFalse(e.plan(self.d,'',self.ev,self.msg.append,'original')[0].domestic);q.assert_not_called()
 def test_only28(self):
    for d in e.CAT:self.assertEqual(e.is28(d),d['id']==28)
    self.assertFalse(e.is28(dict(self.d,edition='28-test')))
