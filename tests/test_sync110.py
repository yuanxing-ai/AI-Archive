"""Offline fixtures for metadata-only promotion and pinned queue/partial state."""
import unittest,threading,time,tempfile
from pathlib import Path
from unittest.mock import patch
import engine as e, inventory as inv, watch, track93 as t, shelf
import test_views96 as ui, queue_store as qs

class Sync(unittest.TestCase):
    def setUp(self):
        self.ui=ui.Ui()
        self.ui.setUp()
        self.addCleanup(self.ui.doCleanups)
        self.h=self.ui.helper
        self.root=self.h.root
        self.a=self.h.app
        self.ev=threading.Event()
        self.base=e.CAT[38]
        self.repo,_,self.folder=self.base['repos'][0]
        self.rev='1'*40
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p=patch.object(watch,'home',return_value=Path(self.tmp.name))
        p.start()
        self.addCleanup(p.stop)
    def payload(self,rev=None,d=None):
        d=d or self.base
        repo,_,folder=d['repos'][0]
        return [e.File(folder+'/'+n,'https://huggingface.co/'+repo+'/resolve/'+(rev or self.rev)+'/'+n,
                       2000000000+i,'b'*64) for i,n in enumerate(d['keep_names'])]
    def mocks(self,files):
        return patch.object(e,'query_sources',return_value=({},files))
    def wait(self,m):
        until=time.monotonic()+4
        while m.running and time.monotonic()<until:m.pump();time.sleep(.004)
        self.assertFalse(m.running)
    def test_legacy_waiting_to_download(self):
        d=dict(self.base,waiting=True,keep_names=[],size='0')
        with patch.object(e,'CAT',e.CAT[:38]+[d]),self.mocks(self.payload()):
            items=inv.scan(self.root)[0]
            self.assertTrue(items['39'].d['waiting'])
            t.check_one(self.root,'39',self.ev)
            self.assertEqual(t.apply(items,t.saved(self.root)),['39'])
            r=next(z for z in shelf.rows(items,{}) if z.tag=='39')
            self.assertTrue(r.matches('未下载',''))
            self.assertEqual(self.a.caption(r.d),'下载 2 件')
            self.assertTrue(d['waiting'])
    def test_home_to_queue(self):
        m=self.a.collection()
        self.wait(m)
        self.assertNotIn('39',m.entries)
        m.close();self.h.idle()
        with self.mocks(self.payload()),patch.object(e,'repository',return_value=self.payload('a'*40)):
            i=next(i for i,r in enumerate(self.a.rows) if r.tag=='39')
            next(w for w in self.a.cards[i].children if w.cget('text')=='检查更新').cget('command')()
            self.h.until(lambda:self.a.release_pending is None)
        self.assertEqual(self.a.query.get(),'39')
        self.assertFalse(self.a.lane.jobs)
        self.assertFalse(list(self.root.rglob('*.gguf')))
        self.assertEqual(self.a.items['39'].d['repos'][0][1],self.rev)
        with patch.object(self.a,'start_next'):
            self.h.click('39')
        job=self.a.lane.jobs[0]
        self.assertEqual(job.item['repos'][0][1],self.rev)
        restored=qs.unpack(qs.pack(job),job.folder)
        self.assertEqual(job.item,restored.item)
        with self.mocks(self.payload()[:1]),self.assertRaises(e.Invalid):
            t.check_one(self.root,'39',self.ev)
        self.assertEqual(inv.scan(self.root)[0]['39'].d['repos'][0][1],self.rev)
        self.assertFalse(inv.scan(self.root/'other')[0]['39'].d.get('checked'))
    def test_do_not_install_unverified_or_cross_repo(self):
        files=self.payload()
        for bad in [files[:1],files+files,[],[e.File(self.folder+'/README.md','',500,'f'*64)]]:
            with self.assertRaises(e.Invalid):t.resolve(self.base,t.candidate(self.base,self.rev,bad))
        s=t.candidate(self.base,self.rev,files)
        for k,v in [('repo','wrong/other'),('rev','main'),('parts',[['../x',123,'b'*64]])]:
            with self.assertRaises(e.Invalid):t.resolve(self.base,dict(s,**{k:v}))
        files[0].digest=''
        with self.assertRaises(e.Invalid):t.resolve(self.base,t.candidate(self.base,self.rev,files))
    def test_all_scopes(self):
        for d in e.CAT[34:39]:
            files=self.payload(d=d)
            resolved=t.resolve(d,t.candidate(d,self.rev,files))
            self.assertEqual(set(resolved['keep_names']),set(d['keep_names']))
    def test_file_drift_rejected_before_write(self):
        files=self.payload()
        d=t.resolve(self.base,t.candidate(self.base,self.rev,files))
        files[0].digest='a'*64
        with self.mocks(files),self.assertRaisesRegex(e.Invalid,'核对结果不一致'):
            e.run(self.root,d,'',self.ev,lambda *args:None)
        self.assertFalse(any(self.root.rglob('*.gguf')))
    def test_preserve_resume(self):
        fs=self.payload()
        e.store_json(self.root,'_archive_manager/plan-39.json',
                     [dict(path=f.rel,url=f.url,bytes=f.size,digest=f.digest) for f in fs])
        with self.mocks(self.payload('f'*40)),patch.object(e,'repository',return_value=fs):
            t.check_one(self.root,'39',self.ev)
        x=inv.scan(self.root)[0]['39']
        self.assertEqual(x.status,'待续传')
        self.assertEqual(x.d['repos'][0][1],self.rev)
    def test_duplicate_and_changed_hash(self):
        fs=self.payload()
        tag='39-v'+'1'*16
        rows=[dict(path='Versions/'+tag+'/'+f.rel,url=f.url,bytes=f.size,digest=f.digest) for f in fs]
        e.store_json(self.root,'_archive_manager/plan-'+tag+'.json',rows)
        self.assertEqual(t.same_edition(self.root,'39',fs,self.ev),tag)
        fs[0].digest='a'*64
        self.assertFalse(t.same_edition(self.root,'39',fs,self.ev))
    def test_batch(self):
        def fixture(repo,spec,ev):
            d=next(d for d in e.CAT[34:] if d['repos'][0][0]==repo)
            return {},self.payload(d['repos'][0][1],d)
        with patch.object(e,'query_sources',side_effect=fixture),patch.object(e,'download') as dl:
            data=t.run(self.root,self.ev,tags=(35,36,37,38,39))
            self.a.sync_releases(data)
            dl.assert_not_called()
        self.assertTrue(all(self.a.items[str(i)].d.get('checked') for i in range(35,40)))
    def test_periodic(self):
        with self.mocks(self.payload()),patch.object(e,'repository',return_value=self.payload('c'*40)):
            t.run(self.root,self.ev,tags=(39,))
        self.a.checked_at=-100
        self.a.pump()
        self.assertEqual(self.a.items['39'].d['repos'][0][1],self.rev)
        self.assertFalse(self.a.lane.jobs)

    def test_preserve_queued_and_ignore_other_disk(self):
        snap=t.candidate(self.base,self.rev,self.payload())
        result={'rows':{'39':{'release':snap}}}
        with patch.object(self.a,'start_next'):
            self.h.click('39')
        self.a.sync_releases(result)
        self.assertEqual(self.a.lane.jobs[0].item['repos'],self.base['repos'])
        self.assertNotIn('checked',self.a.items['39'].d)
        self.a.lane.jobs.clear()
        key=(self.root/'other','39')
        self.a.release_pending=key
        self.a.finish_release(key,result)
        self.assertNotIn('checked',self.a.items['39'].d)

    def test_saved_record_pins_repair(self):
        fs=self.payload()
        rows=[dict(path=f.rel,url=f.url,bytes=f.size,digest=f.digest) for f in fs]
        e.store_json(self.root,'_archive_records/39-1.json',rows)
        x=inv.scan(self.root)[0]['39']
        self.assertEqual(x.status,'文件异常')
        self.assertEqual(x.d['checked'],t.candidate(self.base,self.rev,fs))
        newer=t.candidate(self.base,'a'*40,self.payload('a'*40))
        self.assertEqual(t.apply({'39':x},{'39':{'release':newer}}),[])
        self.assertEqual(x.d['repos'][0][1],self.rev)

    def test_public_offer_deduplicated_after_tracking(self):
        import catalog_ui, public_catalog
        snap=t.candidate(self.base,self.rev,self.payload())
        self.a.sync_releases({'rows':{'39':{'release':snap}}})
        entry=dict(base=39,priority='P1',advice='测试',repo=self.repo,commit=self.rev,files=snap['parts'])
        rows=shelf.rows(self.a.items,{})
        catalog_ui.merge(rows,[(entry,public_catalog.plan(entry))])
        self.assertEqual([r.tag for r in rows if r.public],['39'])
        self.assertFalse(any(r.offered for r in rows))

    def test_no_download_on_invalid_manifest(self):
        r=next(x for x in self.a.rows if x.tag=='39')
        with self.mocks(self.payload()[:1]),patch.object(e,'download') as dl:
            self.a.check_release(r)
            self.h.until(lambda:self.a.release_pending is None)
            dl.assert_not_called()
        self.assertNotIn('checked',self.a.items['39'].d)
        self.assertFalse(self.a.lane.jobs)
        self.assertTrue(self.h.showinfo.called)
