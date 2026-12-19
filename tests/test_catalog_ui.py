import json, threading, time, unittest
from unittest.mock import patch
import catalog_ui, catalog_store, public_catalog, direct101, queue95, queue_store
import engine as e
import test_lane95 as widgets
from test_public_catalog import file, item, payload

class CatalogIntegration(unittest.TestCase):
    def setUp(self):
        self.query=e.query_sources
        self.h=h=widgets.Test()
        h.setUp()
        self.addCleanup(h.doCleanups)
        self.a=a=h.app
        self.addCleanup(setattr,direct101,'PUBLIC',None)
        a.updates.repo='demo/AI-Archive'
        import tempfile
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        a.public.home=temp.name
        with patch.object(catalog_store.sw,'REPOSITORY',''):
            a.public.bind()
        self.entry=dict(item(), files=[file('demo.gguf',len(h.data),h.sha)])
        self.note=dict(base=1,priority='P3',advice='有同类可暂缓。')
    def fill(self, revision, *entries):
        a=self.a
        a.public.store.install(json.dumps(dict(payload(*entries),revision=revision)).encode())
        a.updates.catalog_auto.set(False)
        a.public.sync(False)
        for _ in range(100):
            a.public.poll()
            if not a.public.running:break
            time.sleep(.01)
        self.assertFalse(a.public.running)
    def test_overlay(self):
        a=self.a
        self.fill(1,self.entry,self.note)
        self.assertEqual(len(a.rows),40)
        picked=[r for r in a.rows if r.matches('未下载','',group='清单推荐')]
        self.assertEqual(len(picked),2)
        self.assertEqual(e.CAT[0]['p'],'P0')
        self.assertEqual(next(r for r in picked if r.tag=='01').d['p'],'P3')
        for r in picked:a.describe(r)
        self.assertFalse(a.lane.jobs)
        self.h.net.assert_not_called()
        self.fill(2)
        self.assertEqual(len(a.rows),39)
    def test_old_job_keeps_files(self):
        self.fill(1,self.entry)
        a=self.a
        row=next(r for r in a.rows if r.offered)
        folder=queue95.disk(a.root)
        job=queue95.Job(-1,row.d,'',folder)
        saved=queue_store.pack(job)
        a.lane.jobs.append(job)
        self.fill(2,dict(self.entry,commit='b'*40,files=[file()]))
        self.assertEqual(len([r for r in a.rows if r.tag==row.tag]),1)
        old=queue_store.unpack(saved,folder)
        self.assertEqual(old.item['repos'],row.d['repos'])
        with patch.object(e,'query_sources',self.query),patch.object(e,'ms_index',return_value={}),patch.object(e,'repository',side_effect=AssertionError):
            for mode in ('direct','auto'):
                f,=e.plan(old.item,'',threading.Event(),lambda *_:None,mode)
                self.assertEqual(f.digest,self.h.sha)
                self.assertIn('a'*40,f.url)
    def test_verify_and_remain_in_library(self):
        self.fill(1,self.entry)
        a=self.a
        row=next(r for r in a.rows if r.offered)
        with patch.object(e,'query_sources',self.query),patch.object(e,'ms_index',return_value={'demo.gguf':(len(self.h.data),self.h.sha)}):
            a.begin(-1,row.d)
            self.h.idle()
        self.assertFalse(self.h.showerror.called,self.h.showerror.call_args)
        self.assertEqual(a.items[row.tag].status,'校验通过')
        self.fill(2)
        saved=next(r for r in a.rows if r.tag==row.tag)
        self.assertEqual(saved.action,'打开目录')
        self.assertFalse(saved.offered)
    def test_existing_base(self):
        self.fill(1,item(2))
        a=self.a
        r=next(r for r in a.rows if r.tag=='02')
        self.assertTrue(r.linked)
        self.assertFalse(r.extra)
        a.describe(r)
        self.assertEqual(next(v for v in a.rows if v.tag==r.linked).action,'查看推荐')
    def test_update_offline_and_defer_while_busy(self):
        a=self.a
        self.fill(1,self.entry)
        with patch.object(a.public.store,'sync',side_effect=TimeoutError('timeout')):
            a.public.sync()
            for _ in range(100):
                a.public.poll()
                if not a.public.running:break
                time.sleep(.01)
        self.assertIn('保留',a.route.cget('text'))
        self.assertEqual(a.public.feed['revision'],1)
        a.busy=3
        a.public.pending.put((a.public.store,dict(payload(),revision=2),'',True))
        a.public.poll()
        self.assertEqual(a.public.feed['revision'],1)
        a.busy=None
        a.public.poll()
        self.assertEqual(a.public.feed['revision'],2)
        self.assertFalse(a.lane.jobs)
    def test_optional_analysis_opens_only_after_click(self):
        self.fill(1,self.entry)
        a=self.a
        r=next(r for r in a.rows if r.offered)
        with patch('assistant_ui.Assistant') as ui:
            a.describe(r)
            ui.assert_not_called()
            win=a.w.children[-1]
            btn=next(b for b in win.children[-1].children if b.cget('text')=='问本机 Codex')
            btn.cget('command')()
            ui.assert_called_once_with(a)
            question=ui.return_value.question.set.call_args.args[0]
            self.assertIn(self.entry['repo'],question)
            self.assertNotIn(self.entry['advice'],question)
            ui.return_value.book.select.assert_called_once_with(1)
        self.assertFalse(a.lane.jobs)
