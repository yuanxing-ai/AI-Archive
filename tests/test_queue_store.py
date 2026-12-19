"""Use fresh local storage and fake Tk objects. Never access the user's queue."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch,Mock

import engine as e
import inventory as inv
import queue95 as q
import queue_store as qs
import talk94
import test_lane95 as dummy
import start


class Checkpoints(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name).resolve()
        self.profile=self.base/'profile'
        self.root=self.base/'AI-Archive'
        self.root.mkdir()
        self.folder=q.disk(self.root)
        self.s=qs.Store(self.profile)

    def job(self,d,gpu='',record=''):
        return q.Job(d['id']-1,d,gpu,self.folder,record,approved=10**12)

    def test_order_and_details(self):
        gpu=next(iter(e.CAT[8]['gpu']))
        talk=talk94.configure(e.CAT[19],'fp8')
        talk['extend94']='core'
        d=inv.edition(inv.extra('Sample/Thing'),['f'*40])
        jobs=[self.job(e.CAT[8],gpu),self.job(talk),self.job(d)]
        self.s.save(self.folder,jobs,True,True)
        lane,auto=qs.Store(self.profile).restore(self.folder,True,True)
        self.assertFalse(auto)
        self.assertEqual([j.tag for j in lane.jobs],[j.tag for j in jobs])
        self.assertEqual(lane.jobs[0].gpu,gpu)
        self.assertEqual(lane.jobs[1].item['talk94'],'fp8')
        self.assertEqual(lane.jobs[1].item['extend94'],'core')
        self.assertEqual(lane.jobs[2].item['repos'],d['repos'])
        self.assertFalse(any(j.approved for j in lane.jobs))
        content=(self.profile/'queues.json').read_text()
        self.assertNotIn('https://',content)
        self.assertNotIn('approved',content)

    def test_rebuild_catalog_and_editions(self):
        for d in e.CAT:
            if d.get('waiting'):continue
            gpu=next(iter(d['gpu'])) if d.get('gpu') else ''
            job=self.job(d,gpu)
            rebuilt=qs.unpack(qs.pack(job),self.folder)
            self.assertEqual(rebuilt.tag,job.tag)
            if d.get('repos'):
                alt=inv.edition(d,['a'*40]*len(d['repos']))
                self.assertEqual(qs.unpack(qs.pack(self.job(alt)),self.folder).item['repos'],alt['repos'])
        for d in [e.CAT[4],inv.base_model(e.CAT[4])]:
            self.assertEqual(qs.unpack(qs.pack(self.job(d,record='05-1.json')),self.folder).record,'05-1.json')

    def test_auto_resume_requires_same_mode_and_clean_exit(self):
        self.s.toggle(True)
        jobs=[self.job(e.CAT[0])]
        self.s.save(self.folder,jobs,True,True)
        self.assertTrue(self.s.restore(self.folder,True,True)[1])
        self.assertFalse(self.s.restore(self.folder,False,True)[1])
        self.assertFalse(self.s.restore(self.folder,True,False)[1])
        self.s.save(self.folder,jobs,True)
        self.assertFalse(self.s.restore(self.folder,True,True)[1])

    def test_disk_isolation(self):
        folder2=(*self.folder[:2],self.folder[2]+1)
        self.s.save(self.folder,[self.job(e.CAT[1])],False)
        self.assertFalse(self.s.restore(folder2,False,True)[0].jobs)
        self.s.save(folder2,[q.Job(2,e.CAT[2],'',folder2)],False)
        self.assertEqual(len(self.s.state['lanes']),2)
        self.s.save(folder2,[],False)
        self.assertEqual(self.s.last()['folder'],list(self.folder))

    def test_wrong_tag_and_changed_catalog(self):
        row=qs.pack(self.job(e.CAT[0]))
        with self.assertRaises(e.Invalid):qs.unpack(dict(row,record='../a.json'),self.folder)
        with self.assertRaises(e.Invalid):qs.unpack(dict(row,tag='04'),self.folder)
        with self.assertRaises(e.Invalid):qs.unpack(dict(row,url='file:///x'),self.folder)
        with self.assertRaises(e.Invalid):qs.unpack(dict(row,digest='f'*64),self.folder)

    def test_faults_keep_old_queue(self):
        self.s.save(self.folder,[self.job(e.CAT[1])],False)
        with patch.object(e.os,'replace',side_effect=OSError('readonly')):
            with self.assertRaises(OSError):self.s.save(self.folder,[],False)
        self.assertEqual(qs.Store(self.profile).last()['jobs'][0]['tag'],'02')
        stale=qs.Store(self.profile)
        self.s.save(self.folder,[],False)
        with self.assertRaises(e.Invalid):stale.toggle(True)
        self.assertFalse(qs.Store(self.profile).last())

    def test_corrupt_records(self):
        self.profile.mkdir()
        f=self.profile/'queues.json'
        f.write_text('not-json')
        with self.assertRaises(ValueError):qs.Store(self.profile)
        self.assertEqual(f.read_text(),'not-json')


class Startup(unittest.TestCase):
    def setUp(self):
        self.helper=h=dummy.Test()
        h.setUp()
        self.addCleanup(h.doCleanups)
        self.profile=h.root/'local'
        self.root=h.root/'AI-Archive'
        self.root.mkdir()
        self.folder=q.disk(self.root)
        self.s=qs.Store(self.profile)

    def reopen(self,direct=False):
        self.helper.app=a=start.Archive(dummy.Widget(),direct,queue_home=self.profile)
        a.reserve.set("0")
        return a

    def store(self,active=False,autosave=False):
        self.s.toggle(autosave)
        jobs=[q.Job(i,e.CAT[i],'',self.folder) for i in (1,2)]
        self.s.save(self.folder,jobs,False,active)

    def test_paused_reopens_and_finishes(self):
        self.store()
        a=self.reopen()
        self.helper.idle()
        self.assertEqual(self.helper.net.call_count,0)
        self.assertEqual([j.tag for j in a.lane.jobs],['02','03'])
        a.remove_waiting('03')
        a.close()
        a=self.reopen()
        self.helper.idle()
        self.assertEqual([j.tag for j in a.lane.jobs],['02'])
        a.resume_lane()
        self.helper.idle()
        self.assertEqual(self.helper.net.call_count,1)
        self.assertFalse(qs.Store(self.profile).last())

    def test_no_disk_then_select(self):
        self.store(True,True)
        moved=self.root.rename(self.root.parent/'external')
        a=self.reopen()
        self.assertFalse(a.root)
        self.assertFalse(self.root.exists())
        self.assertTrue(qs.Store(self.profile).last())
        moved.rename(self.root)
        with patch.object(start.filedialog,'askdirectory',return_value=str(self.root)):a.choose()
        self.helper.idle()
        self.assertEqual([j.tag for j in a.lane.jobs],['02','03'])
        self.assertFalse(self.helper.net.called)

    def test_active_reopens_auto(self):
        self.store(True,True)
        a=self.reopen()
        self.helper.idle()
        self.assertEqual(self.helper.net.call_count,2)
        self.assertFalse(a.lane.jobs)
        self.assertFalse(qs.Store(self.profile).last())

    def test_verify_resumes_without_network(self):
        import threading
        e.run(self.root,e.CAT[1],None,threading.Event(),lambda *args:None,mode='only')
        self.helper.net.reset_mock()
        self.s.save(self.folder,[q.Job(1,e.CAT[1],'',self.folder)],False)
        a=self.reopen()
        self.helper.idle()
        self.assertTrue(a.lane.jobs[0].record)
        a.resume_lane()
        self.helper.idle()
        self.assertEqual(a.items['02'].status,'校验通过')
        self.assertFalse(self.helper.net.called)

    def test_exit_respects_decline_and_keeps_state(self):
        self.store()
        a=self.reopen()
        self.helper.idle()
        a.busy=1
        with patch.object(start.views96,'confirm_exit',return_value=False):
            a.close()
        self.assertFalse(a.pause.is_set())
        self.assertFalse(a.closing)
        with patch.object(start.views96,'confirm_exit',return_value=True):
            a.close()
        self.assertTrue(a.pause.is_set())
        self.assertTrue(a.closing)
        a.busy=None
        a.finish_close()
        self.assertEqual(len(qs.Store(self.profile).last()['jobs']),2)
