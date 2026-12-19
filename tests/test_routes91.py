import unittest,hashlib,tempfile,threading,os,json
from pathlib import Path
from unittest.mock import patch,MagicMock
from urllib.error import URLError
from check51 import Response
import engine as e, inventory as inv, tasks91 as tasks, sources91 as routes, shelf,start
noop=lambda *a:None
class Tests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.root=Path(t.name).resolve()
        self.ev=threading.Event();self.d=e.CAT[27];self.tag='28'
        repo,rev,sub=self.d['repos'][0];self.folder=sub
        self.data=b'a'*100;sha=hashlib.sha256(self.data).hexdigest()
        self.shard='model-00001-of-00018.safetensors'
        self.files=[e.File(sub+'/'+f,'https://huggingface.co/'+repo+'/resolve/'+rev+'/'+f,len(self.data),sha) for f in ('config.json',self.shard)]
        self.ms={self.shard:(100,sha)}
    def create(self):
        rows=[dict(path=f.rel,url=f.url,bytes=f.size,digest=f.digest) for f in self.files]
        e.store_json(self.root,tasks.planrel(self.tag),rows)
        self.model=self.root/self.files[0].rel;self.model.parent.mkdir(parents=True);self.model.write_bytes(self.data)
        self.part=e.paths(self.root,self.files[1])[1];self.part.parent.mkdir();self.part.write_bytes(self.data[:45])
        return rows
    def test_save_cancel(self):
        self.create();snap=tasks.preview(self.root,self.tag)
        self.assertEqual((snap.size,snap.saved),(45,1))
        key,freed=tasks.cancel(self.root,snap)
        self.assertFalse(self.part.exists());self.assertEqual(freed,0)
        self.assertEqual(self.model.read_bytes(),self.data)
        self.assertEqual(tasks.history(self.root)[0][0],key)
        self.assertNotEqual(inv.scan(self.root)[0]['28'].status,'待续传')
        tasks.restore(self.root,key)
        self.assertEqual(self.part.stat().st_size,45)
        self.assertEqual(inv.scan(self.root)[0]['28'].status,'待续传')
    def test_delete_only_partial(self):
        self.create();extra=self.part.with_name('a'*64+'.part');extra.write_bytes(b'stays')
        snap=tasks.preview(self.root,'28');key,freed=tasks.cancel(self.root,snap,True)
        self.assertEqual(freed,45);self.assertEqual(extra.read_bytes(),b'stays')
        self.assertTrue(self.model.exists());self.assertFalse(self.part.exists())
        tasks.restore(self.root,key);self.assertFalse(self.part.exists())
    def test_completed(self):
        rows=self.create();e.store_json(self.root,'_archive_records/28-123.json',rows)
        self.assertRaises(e.Invalid,tasks.preview,self.root,'28')
    def test_shared(self):
        rows=self.create();e.store_json(self.root,tasks.planrel('27'),rows)
        snap=tasks.preview(self.root,'28')
        self.assertEqual(snap.shared,1);self.assertEqual(snap.size,0)
        tasks.cancel(self.root,snap,True);self.assertTrue(self.part.exists())
    def test_concurrent(self):
        self.create();snap=tasks.preview(self.root,'28')
        with tasks.exclusive(self.root):self.assertRaises(e.Invalid,tasks.cancel,self.root,snap,True)
        self.part.write_bytes(self.data[:50])
        self.assertRaises(e.Invalid,tasks.cancel,self.root,snap,True)
        self.assertTrue(self.part.exists())
    def test_restore_conflict(self):
        rows=self.create();key,_=tasks.cancel(self.root,tasks.preview(self.root,'28'))
        e.store_json(self.root,tasks.planrel('28'),rows)
        self.assertRaises(e.Invalid,tasks.restore,self.root,key)
    def test_protect_link(self):
        self.create();os.link(self.part,self.root/'linked');self.assertRaises(e.Invalid,tasks.preview,self.root,'28')
        self.assertRaises(e.Invalid,tasks.preview,self.root,'../../protected')
    def test_28_mixed(self):
        with patch.object(e,'query_sources',return_value=(self.ms,self.files)),patch.object(e,'download') as dl:
            res=routes.scan(self.d,self.ev)
            self.assertEqual(res.label,'魔搭 + HF');self.assertTrue(res.heavy);self.assertFalse(res.full)
            dl.assert_not_called()
    def test_28_block(self):
        with patch.object(e,'query_sources',return_value=(self.ms,self.files)),patch.object(e,'request') as req:
            self.assertRaises(e.Invalid,e.run,self.root,self.d,None,self.ev,noop,'only')
            req.assert_not_called();self.assertFalse(list(self.root.iterdir()))
    def test_28_weights(self):
        with patch.object(e,'query_sources',return_value=(self.ms,self.files)),patch.object(e,'request',side_effect=lambda *a:Response(self.data)) as req:
            msg=e.run(self.root,self.d,None,self.ev,noop,'weights')
            self.assertIn('HF 1',msg);self.assertIn('魔搭 1',msg)
            self.assertIn(e.MIRROR28,req.call_args_list[1].args[0])
    def test_only_no_fallback(self):
        self.ms['config.json']=self.ms[self.shard]
        with patch.object(e,'query_sources',return_value=(self.ms,self.files)),patch.object(e,'request',side_effect=URLError('timeout')) as req:
            with patch.object(e,'MS_DELAYS',(0,0,0)):
                self.assertRaises(e.Invalid,e.run,self.root,self.d,None,self.ev,noop,'only')
            self.assertEqual(req.call_count,4)
            self.assertTrue(all('modelscope.cn' in call.args[0] for call in req.call_args_list))
    def test_weights_mismatch(self):
        self.ms[self.shard]=(100,'1'*64)
        with patch.object(e,'query_sources',return_value=(self.ms,self.files)),patch.object(e,'request') as req:
            self.assertRaises(e.Invalid,e.run,self.root,self.d,None,self.ev,noop,'weights')
            req.assert_not_called()
    def test_28_preexisting(self):
        self.create()
        with patch.object(e,'query_sources',return_value=(self.ms,self.files)),patch.object(e,'request',side_effect=lambda u,n:Response(self.data,n)) as req:
            e.run(self.root,self.d,None,self.ev,noop,'only')
            self.assertEqual(req.call_count,1);self.assertEqual(req.call_args.args[1],45)
    def test_alt(self):
        repo='Systran/faster-whisper-large-v3'
        with patch.object(e,'query_sources',return_value=(self.ms,None)) as req:
            self.assertTrue(routes.alternative(repo,self.folder,self.files,self.ev))
            self.assertIn('keepitsimple/',self.files[1].domestic)
            self.assertFalse(self.files[0].domestic)
    def test_no_wrong_alt(self):
        self.ms[self.shard]=(99,'d'*64)
        with patch.object(e,'query_sources',return_value=(self.ms,None)):
            routes.alternative('KlingTeam/LivePortrait',self.folder,self.files,self.ev)
            self.assertFalse(self.files[1].domestic)
    def test_all34(self):
        entries={'%02d'%d['id']:d for d in e.CAT};out={}
        with patch.object(e,'query_sources',return_value=({},None)),patch.object(e,'download') as dl,patch.object(e,'single') as single:
            routes.batch(entries,self.ev,lambda tag,val:out.update({tag:val}))
            self.assertEqual(len(out),39);dl.assert_not_called();single.assert_not_called()
            self.assertEqual(out['19'].label,'GitHub');self.assertEqual(out['09'].label,'GitHub')
            self.assertTrue(out['28'].uncertain)
    def test_05(self):
        self.assertIn('Uncensored',routes.primary(e.CAT[4])[0])
        with patch.object(e,'query_sources',return_value=({},None)),patch.object(e,'single') as s:
            self.assertRaises(e.Invalid,e.plan,e.CAT[4],None,self.ev,noop,'only');s.assert_not_called()
    def test_filter(self):
        r=shelf.Row('28',self.d);d={'28':routes.summary([('foo.txt',22,False),('a.safetensors',33,True)])}
        self.assertTrue(routes.match(r,d,'魔搭可用'));self.assertTrue(routes.match(r,d,'魔搭大文件'));self.assertFalse(routes.match(r,d,'魔搭全量'))
        self.assertIn('魔搭 + HF',routes.badge(r,d))
    def test_partial_dialog_keep(self):
        self.create();a=MagicMock();a.busy=None;a.root=self.root;a.closing=False;a.cancel_options.return_value=True;a.items={}
        start.Archive.drop_task(a,'28');self.assertTrue(tasks.history(self.root))
        self.assertTrue(self.model.exists())
    def test_partial_dialog_abort(self):
        self.create();a=MagicMock();a.busy=None;a.root=self.root;a.closing=False;a.cancel_options.return_value=False;a.items={}
        with patch.object(start.messagebox,'askyesno',return_value=False):start.Archive.drop_task(a,'28')
        self.assertFalse(tasks.history(self.root));self.assertTrue(self.part.exists())
