import unittest, tempfile, hashlib, threading, json, os
from pathlib import Path
from unittest.mock import patch,Mock,MagicMock
import engine as e, inventory as inv, tasks91 as t, cleanup92 as c, start
from check51 import Response
noop=lambda *a:None
class CleanupTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup)
        self.root=Path(d.name).resolve();self.tag='28';self.ev=threading.Event()
        self.item=e.CAT[27];self.rows=[];self.paths=[]
        self.data=b'simulation-only'
        self.digest=hashlib.sha256(self.data).hexdigest()
        self.prep(self.item)
    def prep(self,item):
        repo,rev,folder=item['repos'][0];self.tag=item.get('edition','28')
        self.rows=[];self.paths=[]
        for i in range(15):
            f='config.json' if i==0 else 'model-%05d-of-00018.safetensors'%i
            rel=folder+'/'+f
            self.paths.append(self.root/rel)
            url='https://huggingface.co/'+repo+'/resolve/'+rev+'/'+f
            self.rows.append(dict(path=rel,bytes=len(self.data),url=url,digest=self.digest))
        self.plan=t.planrel(self.tag)
        self.part=t.path_for(self.root,next(iter(t.keys(self.rows[-1:]))))
    def legacy(self):
        self.paths[0].parent.mkdir(parents=True,exist_ok=True)
        for p in self.paths[:-1]:p.write_bytes(self.data)
        self.part.parent.mkdir(exist_ok=True);self.part.write_bytes(b'part')
        e.store_json(self.root,self.plan,self.rows)
    def scan(self):
        return c.review(self.root,t.preview(self.root,self.tag),self.ev,noop)
    def test_legacy_14_is_opt_in(self):
        self.legacy();m=self.scan()
        self.assertEqual(len(m.files),14);self.assertEqual(len(m.selected(False)),0)
        key,n=c.commit(self.root,m);self.assertEqual(n,4)
        self.assertTrue(all(p.exists() for p in self.paths[:-1]))
        t.restore(self.root,key)
        self.assertTrue((self.root/self.plan).exists());self.assertFalse(self.part.exists())
    def test_legacy_only_tag28(self):
        self.legacy()
        keep=[self.paths[0].with_name('notes.txt'),self.root/'Offline/objects/33/hash',self.root/'Models/DeepSeek/V4.1-Flash-1214/config.json',self.root/'Models/AtomicChat-v6-IQ2_XXS/config.json',self.root/'Models/Qwen3.8-27B/config.json',self.root/'Versions/28-v3456789012345678/Models/Community/config.json']
        for p in keep:p.parent.mkdir(exist_ok=True,parents=True);p.write_bytes(self.data)
        key,n=c.commit(self.root,self.scan(),True)
        self.assertEqual(n,14*len(self.data)+4)
        self.assertTrue(all(p.read_bytes()==self.data for p in keep))
        self.assertFalse(any(p.exists() for p in self.paths))
        self.assertFalse(self.part.exists());self.assertEqual(t.history(self.root)[0][0],key)
        self.assertEqual(inv.read(self.root/inv.BASE/'cleanup'/(key+'.json'))['state'],'完成')
    def test_protect_other_references(self):
        self.legacy()
        for i,path in enumerate(['_archive_records/03-12.json',t.planrel('27'),t.HISTORY+'/27-123/plan.json']):
            e.store_json(self.root,path,[self.rows[i]])
        e.store_json(self.root,'Offline/Restore/foo/1/manifest.json',dict(models=self.rows[3:4]))
        e.store_json(self.root,'_archive_records/01-32.json',[dict(self.rows[4],path=self.rows[4]['path'].upper())])
        m=self.scan();self.assertEqual(len(m.keep),5)
        c.commit(self.root,m,True);self.assertTrue(all(p.exists() for p in self.paths[:5]))
    def test_other_records_and_shared_part(self):
        self.legacy();e.store_json(self.root,t.planrel('27'),[self.rows[-1]])
        m=self.scan();self.assertFalse(m.parts);c.commit(self.root,m,True)
        self.assertTrue(self.part.exists())
    def test_no_other_version(self):
        self.prep(inv.edition(self.item,['8'*40]));self.legacy()
        x=self.root/self.item['repos'][0][2]/'config.json';x.parent.mkdir(parents=True);x.write_bytes(self.data)
        c.commit(self.root,self.scan(),True);self.assertEqual(x.read_bytes(),self.data)
    def test_protect_preexisting_new_files(self):
        self.paths[0].parent.mkdir(parents=True);self.paths[0].write_bytes(self.data)
        def attempt():
            files=[e.File(i['path'],i['url'],i['bytes'],i['digest']) for i in self.rows]
            def fetch(u,n):
                if self.rows[-1]['url']==u:raise e.Stopped()
                return Response(self.data,n)
            with patch.object(e,'plan',return_value=files),patch.object(e,'request',side_effect=fetch):
                self.assertRaises(e.Stopped,e.run,self.root,self.item,None,self.ev,noop)
        attempt();attempt()
        m=self.scan();self.assertEqual(len(m.selected(False)),13)
        c.commit(self.root,m,True);self.assertEqual(self.paths[0].read_bytes(),self.data)
        self.assertFalse(self.paths[1].exists())
    def test_changed_file_same_size(self):
        self.legacy();self.paths[1].write_bytes(b'A'*len(self.data))
        m=self.scan();self.assertEqual(len(m.keep),1)
        c.commit(self.root,m,True);self.assertTrue(self.paths[1].exists())
    def test_refuse_after_completion(self):
        self.legacy();m=self.scan();e.store_json(self.root,'_archive_records/28-123.json',self.rows)
        self.assertRaises(e.Invalid,c.commit,self.root,m,True);self.assertTrue(self.paths[0].exists())
    def test_after_preview_changed_refs(self):
        self.legacy();m=self.scan();e.store_json(self.root,t.planrel('31'),self.rows[:1])
        self.assertRaises(e.Invalid,c.commit,self.root,m,True);self.assertTrue(self.paths[1].exists())
    def test_after_preview_replaced(self):
        self.legacy();m=self.scan();self.paths[1].write_bytes(b'changed')
        self.assertRaises(e.Invalid,c.commit,self.root,m,True);self.assertTrue(self.paths[0].exists())
    def test_reject_foreign(self):
        self.legacy();self.rows[0]['path']='Models/DeepSeek/test'
        e.store_json(self.root,self.plan,self.rows);self.assertRaises(e.Invalid,self.scan)
    def test_reject_bad_source(self):
        self.legacy();self.rows[0]['url']=self.rows[0]['url'].replace('huihui-ai/','other/')
        e.store_json(self.root,self.plan,self.rows);self.assertRaises(e.Invalid,self.scan)
    def test_reject_link(self):
        self.legacy();p=self.paths[1];p.unlink();p.symlink_to(self.paths[0])
        self.assertRaises(e.Invalid,self.scan);self.assertTrue(self.paths[0].exists())
    def test_keep_hardlink(self):
        self.legacy();p=self.paths[2];os.link(p,self.root/'shared')
        c.commit(self.root,self.scan(),True);self.assertEqual(p.read_bytes(),self.data)
    def test_cancel_preview(self):
        self.legacy();self.ev.set();self.assertRaises(e.Stopped,self.scan);self.assertTrue(self.paths[0].exists())
    def test_failed_move_no_deletes(self):
        self.legacy();m=self.scan();old=Path.rename
        def deny(src,dst):
            if src==self.paths[4]:raise PermissionError('busy')
            return old(src,dst)
        with patch.object(Path,'rename',new=deny):self.assertRaises(e.Invalid,c.commit,self.root,m,True)
        self.assertTrue(all(p.exists() for p in self.paths[:-1]));self.assertTrue(self.part.exists())
        self.assertTrue((self.root/self.plan).exists())
    def test_git_blob_digest(self):
        self.legacy();self.rows[0]['digest']=hashlib.sha1(('blob %d\0'%len(self.data)).encode()+self.data).hexdigest()
        e.store_json(self.root,self.plan,self.rows);self.assertEqual(len(self.scan().files),14)
    def test_dialog_abort(self):
        self.legacy();a=MagicMock();a.root=self.root;a.closing=False;a.busy=None;a.items={}
        a.cancel_options.return_value='full';a.cleanup_dialog.return_value=None
        start.Archive.drop_task(a,'28');self.assertTrue(self.part.exists());self.assertTrue(self.paths[0].exists())
    def test_unregistered_part_alias_not_deleted(self):
        self.rows[14]['legacy']='https://example.com/other-model.bin'
        self.legacy()
        other=t.path_for(self.root,e.File('other',self.rows[14]['legacy'],len(self.data),self.digest).key()+'.part')
        other.write_bytes(b'shared')
        m=self.scan();c.commit(self.root,m,True);self.assertEqual(other.read_bytes(),b'shared')
    def test_old_cancelled_references(self):
        self.legacy()
        e.store_json(self.root,t.HISTORY+'/27-12345/plan.json',self.rows[13:])
        m=self.scan();self.assertEqual(m.snap.shared,1)
        c.commit(self.root,m,True);self.assertTrue(self.part.exists());self.assertTrue(self.paths[13].exists())
    def test_protect_old_verification(self):
        self.legacy();e.store_json(self.root,inv.BASE+'item-28.json',dict(verified='2026-12-16'))
        self.assertRaises(e.Invalid,self.scan)
    def test_modified_plan_after_preview(self):
        self.legacy();m=self.scan();self.rows[0]['path']='Models/DeepSeek/other-file'
        e.store_json(self.root,self.plan,self.rows)
        self.assertRaises(e.Invalid,c.commit,self.root,m,True)
        self.assertTrue(all(f.exists() for f in self.paths[:-1]))
    def test_retire_without_part(self):
        self.legacy();self.part.unlink()
        m=self.scan();self.assertRaises(e.Invalid,c.commit,self.root,m)
        c.commit(self.root,m,True);self.assertFalse(self.paths[0].exists())
