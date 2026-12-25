"""Home toolbar, metadata comparison, queue isolation and stale-result checks."""
import threading
import unittest
from unittest.mock import patch
import engine as e
import inventory as inv
import model_updates as updates
import shelf
import test_views96 as ui

class HomeChecks(unittest.TestCase):
    def setUp(self):
        view=ui.Ui()
        view.setUp()
        self.addCleanup(view.doCleanups)
        self.h=view.helper
        self.app=self.h.app
        self.ev=threading.Event()
        self.spec=e.CAT[1]['repos'][0]
        self.latest='b'*40
        self.old=self.file(self.spec[1],'1'*64)
        self.new=self.file(self.latest,'2'*64)
        for obj,name,result in [(updates.direct101,'index',[self.old]),(e,'query_sources',({'x.safetensors':(42,self.new.digest)},[self.new]))]:
            p=patch.object(obj,name,return_value=result)
            p.start()
            self.addCleanup(p.stop)

    def file(self,sha,digest,name='x.safetensors'):
        repo,_,folder=self.spec
        return e.File(folder+'/'+name,'https://huggingface.co/'+repo+'/resolve/'+sha+'/'+name,42,digest)

    def row(self,tag='02'):
        return next(r for r in self.app.rows if r.tag==tag)

    def wait(self):
        self.h.until(lambda:self.app.release_pending is None)

    def test_toolbar_and_project_coverage(self):
        self.assertEqual({r.tag for r in self.app.rows if not r.checkable},{'01','09','10','19'})
        self.assertEqual(self.app.sync_button.cget('bg'),self.app.pick.cget('bg'))
        with patch('watch_ui.Review') as review:
            self.app.discover_button.cget('command')()
            review.return_value.manual.assert_called_once_with(discover_only=True)

    def test_uninstalled_compare_and_explicit_download(self):
        a=self.app
        with patch.object(e,'download') as download:
            a.check_release(self.row())
            self.wait()
            self.assertTrue(self.row().matches('查新有变化',''))
            self.assertIn('匹配 1/1',self.row().subtitle)
            self.assertIn('查看新版',ui.commands(a.w))
            self.assertFalse(a.lane.jobs)
            download.assert_not_called()
        dialog=a.w.children[-1]
        bar=dialog.children[-1]
        with patch.object(a,'start_next'):
            next(c for c in bar.children if c.cget('text')=='下载新版').cget('command')()
        job=a.lane.jobs[0]
        self.assertEqual(job.item['repos'][0][1],self.latest)
        self.assertTrue(job.item['repos'][0][2].startswith('Versions/'))
        self.assertEqual(self.row().d['repos'][0][1],self.spec[1])

    def test_installed_uses_record_even_when_index_differs(self):
        r=self.row()
        x=r.x
        x.status='校验通过';x.count=1;x.record='saved';x.rows=updates.manifest([self.new])
        self.assertTrue(r.checkable)
        u=updates.probe(r,self.ev)
        self.assertEqual(u['status'],'内容一致')
        updates.direct101.index.assert_not_called()

    def test_document_only_and_unverified_mirror(self):
        e.query_sources.return_value=({},[self.old,self.file(self.spec[1],'3'*40,'README.md')])
        u=updates.probe(self.row(),self.ev)
        self.assertEqual(u['status'],'仅文档变化')
        self.assertIn('待核',u['source'])
        self.assertFalse(self.row().changed)

    def test_mirror_only_counts_matching_sha_and_size(self):
        response=({},[self.new])
        alt=({'x.safetensors':(42,self.new.digest)},None)
        e.query_sources.side_effect=[response,alt,response,({'x.safetensors':(43,self.new.digest)},None)]
        with patch.dict(updates.sources91.EXTRA,{self.spec[0]:('Mirror/Qwen',)}):
            self.assertIn('1/1',updates.probe(self.row(),self.ev)['source'])
            self.assertIn('0/1',updates.probe(self.row(),self.ev)['source'])

    def test_missing_main_baseline_pins_first_observation(self):
        r=self.row('12')
        self.spec=r.d['repos'][0]
        first=self.file('a'*40,'7'*64)
        second=self.file('d'*40,'8'*64)
        updates.direct101.index.return_value=[]
        e.query_sources.return_value=({},[first])
        u=updates.probe(r,self.ev)
        self.assertEqual(u['status'],'首次记录')
        r.x.save(update=u,baseline=inv.stamp([]))
        e.query_sources.return_value=({},[second])
        with patch.object(e,'repository',return_value=[first]) as baseline:
            self.assertEqual(updates.probe(r,self.ev)['status'],'权重有变化')
            baseline.assert_called_once_with(self.spec[0],'a'*40,self.spec[2])

    def test_bad_shard_or_missing_hash_cannot_promote(self):
        for f in [self.file(self.latest,'3'*64,'x-00001-of-00002.safetensors'),
                  self.file(self.latest,'3'*40),self.file(self.latest,'5'*64,'mmproj.gguf')]:
            e.query_sources.return_value=({},[f])
            with self.assertRaises(e.Invalid):updates.probe(self.row(),self.ev)
        self.assertFalse(self.row().update)

    def test_bulk_ignores_search_and_isolates_errors(self):
        a=self.app
        a.query.set('not-a-match')
        a.choices={r.tag:True for r in a.rows if r.tag not in ('01','02','03')}
        a.rebuild()
        with patch.object(updates,'probe',side_effect=lambda r,ev: self.fail_other(r,ev)) as check:
            a.check_all()
            self.wait()
        self.assertEqual({c.args[0].tag for c in check.call_args_list},{'02','03'})
        self.assertTrue(self.row().changed)
        self.assertIn('未完成 1 项',self.h.showinfo.call_args.args[1])
        self.assertFalse(a.lane.jobs)

    def fail_other(self,r,ev):
        if r.tag!='02':raise e.Invalid('来源不可用')
        return self.expected
    @property
    def expected(self):
        return dict(at=inv.today(),status='权重有变化',ids=[self.latest],size=42,detail='已核对')

    def test_cancel_or_replace_entry_ignores_late_response(self):
        a=self.app
        for cancel in (True,False):
            a.check_release(self.row())
            if cancel:a.check_all()
            else:a.items=inv.scan(a.root)[0]
            self.wait()
            self.assertFalse(self.row().update)
        self.assertFalse(a.lane.jobs)

    def test_domestic_decline_never_contacts_hf(self):
        self.app.direct=True
        self.h.askyesno.return_value=False
        self.app.check_release(self.row())
        self.assertIsNone(self.app.release_pending)
        e.query_sources.assert_not_called()
