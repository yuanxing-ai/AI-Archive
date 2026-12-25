import hashlib, threading, unittest
from unittest.mock import patch
import comfy, engine as e, inventory as inv, tasks91, cleanup92, queue95, queue_store, views96
import test_lane95 as fixture
from check51 import Response

class Packages(unittest.TestCase):
    def setUp(self):
        self.helper=h=fixture.Test()
        h.setUp()
        self.addCleanup(h.doCleanups)
        self.app=a=h.app
        self.root=h.root
        self.original_gpu=e.CAT[8]['gpu']
        self.gpu={};self.data={}
        for label,(rel,url,_) in e.CAT[8]['gpu'].items():
            raw=label.encode()*200
            self.gpu[label]=[rel,url,hashlib.sha256(raw).hexdigest()]
            self.data[url]=raw
        overlay=patch.dict(e.CAT[8],gpu=self.gpu)
        overlay.start()
        self.addCleanup(overlay.stop)
        self.tags=[comfy.tag_for(spec) for spec in self.gpu.values()]
        h.net.side_effect=lambda url,n=0,probe=False:Response(self.data[url],n,probe)
        self.legacy='NVIDIA x64 CU126'
        self.refresh()

    def refresh(self):
        self.app.items=inv.scan(self.root)[0]
        self.app.rebuild()

    def add_old(self):
        self.app.begin(8,gpu_choice=self.legacy)
        self.helper.idle()
        self.assertEqual(self.app.items['09'].status,'校验通过',self.helper.showerror.call_args)
        return self.app.items['09'].record

    def test_legacy_four_more_and_verify(self):
        a=self.app
        old=self.add_old()
        self.helper.net.reset_mock()
        self.helper.click('09')
        def find(widget,label):
            if widget.cget('text')==label:return widget
            for child in widget.children:
                hit=find(child,label)
                if hit:return hit
        dialog=a.w.children[-1]
        find(dialog,'补齐全部').cget('command')()
        self.helper.idle()
        self.assertEqual(a.items['09'].record,old)
        self.assertFalse(self.helper.showerror.called,self.helper.showerror.call_args)
        self.assertEqual(len([r for r in a.rows if r.d['id']==9]),1)
        self.assertEqual(next(r for r in a.rows if r.tag=='09').d['collected'],5)
        self.assertEqual(len(views96.complete(a)),5)
        self.assertTrue(all(x.status=='校验通过' for x in views96.complete(a).values()))
        self.assertNotIn(self.gpu[self.legacy][1],[c.args[0] for c in self.helper.net.call_args_list])
        self.helper.net.reset_mock()
        x=a.items[self.tags[1]]
        a.begin(8,x.d,x.record,gpu_choice='AMD x64')
        self.helper.idle()
        self.helper.net.assert_not_called()
        self.assertEqual(a.items[self.tags[1]].status,'校验通过')

    def test_manual_local_only(self):
        a=self.app
        for label,(path,url,digest) in self.gpu.items():
            p=self.root/path
            p.parent.mkdir(parents=True,exist_ok=True)
            p.write_bytes(self.data[url])
        self.refresh()
        self.assertFalse(views96.complete(a))
        self.assertEqual(a.items['09'].count,0)
        self.assertEqual(len([x for x in a.items.values() if x.count]),5)
        a.enqueue(comfy.selected_jobs(self.tags,a.items,a.lane,queue95.disk(self.root)))
        self.helper.idle()
        self.helper.net.assert_not_called()
        self.assertEqual(len(views96.complete(a)),5)

    def test_corrupt_manual_is_preserved(self):
        rel=self.gpu['Intel x64'][0];p=self.root/rel
        p.parent.mkdir(parents=True)
        p.write_bytes(b'bad')
        self.refresh()
        with self.assertRaises(e.Invalid):
            e.run(self.root,comfy.package(self.tags[2]),'Intel x64',threading.Event(),lambda *_:None)
        self.helper.net.assert_not_called()
        self.assertEqual(p.read_bytes(),b'bad')
        self.assertFalse(inv.scan(self.root)[0][self.tags[2]].record)

    def test_queue_and_invalid_options(self):
        folder=queue95.disk(self.root)
        job=comfy.job(self.tags[0],folder,self.tags[1:])
        raw=queue_store.pack(job)
        restored=queue_store.unpack(raw,folder)
        self.assertEqual(restored.remaining,tuple(self.tags[1:]))
        self.assertEqual(restored.tag,job.tag)
        for bad in [['09'],[job.tag],['09-v'+'0'*16],['../../other'],self.tags*3]:
            with self.assertRaises(e.Invalid):queue_store.unpack(dict(raw,remaining=bad),folder)

    def test_cancel_only_one_package(self):
        self.add_old()
        name='AMD x64';tag=self.tags[1]
        rel,url,h=self.gpu[name];data=self.data[url]
        f=e.File(rel,url,len(data),h)
        plan=cleanup92.plan_rows(self.root,tag,[f])
        e.store_json(self.root,tasks91.planrel(tag),plan)
        dst,tmp=e.paths(self.root,f)
        tmp.parent.mkdir(parents=True,exist_ok=True)
        tmp.write_bytes(data[:100])
        preview=tasks91.preview(self.root,tag)
        checked=cleanup92.review(self.root,preview,threading.Event(),lambda *_:None)
        cleanup92.commit(self.root,checked)
        self.assertFalse(tmp.exists())
        self.refresh()
        self.assertEqual(self.app.items['09'].status,'校验通过')
        self.assertNotIn(tag,self.app.items)

    def test_metadata_only(self):
        assets=[dict(name=p.split('/')[-1],size=20,state='uploaded',digest='sha256:'+h)
                for p,u,h in self.gpu.values()]
        assets[1]['digest']=None
        assets[2]['digest']='sha256:'+'a'*64
        tag,rows=comfy.release_info(dict(tag_name='v0.50.0',assets=assets[:-1]))
        self.assertIn('一致',rows[0])
        self.assertIn('20 B',rows[0])
        self.assertIn('待核',rows[1])
        self.assertIn('不同',rows[2])
        self.assertIn('未列出',rows[-1])
        self.assertNotIn('20 B',rows[-1])

    def test_domestic_uses_direct_github(self):
        a=self.app
        a.direct=True
        with patch.object(e,'direct_request',side_effect=self.helper.net.side_effect) as direct:
            a.begin(8,comfy.package(self.tags[1]),gpu_choice='AMD x64')
            self.helper.idle()
        self.assertTrue(direct.called)
        self.helper.net.assert_not_called()
        self.assertEqual(a.items[self.tags[1]].status,'校验通过')

    def test_bad_first_package_stops_the_sequence(self):
        a=self.app
        self.add_old()
        prior=self.root/self.gpu[self.legacy][0]
        data=prior.read_bytes()
        self.helper.net.reset_mock()
        self.helper.net.side_effect=lambda url,n=0,probe=False:Response(b'x'*300,n,probe)
        a.enqueue(comfy.selected_jobs(self.tags[:-1],a.items,a.lane,queue95.disk(self.root)))
        self.helper.idle()
        self.assertEqual(prior.read_bytes(),data)
        self.assertEqual([j.tag for j in a.lane.jobs],self.tags[:-1])
        self.assertTrue(all(c.args[0]==self.gpu['NVIDIA x64'][1] for c in self.helper.net.call_args_list))

    def test_mismatched_record_cannot_claim_another_archive(self):
        name='AMD x64';p,u,h=self.gpu[name]
        e.store_json(self.root,tasks91.planrel(self.tags[0]),[dict(path=p,url=u,digest=h,bytes=10)])
        self.refresh()
        self.assertEqual(self.app.items[self.tags[0]].status,'记录异常')
        self.assertRaises(e.Invalid,tasks91.preview,self.root,self.tags[0])

    def test_power_cleanup(self):
        import monitor
        for error in (None,e.Stopped,e.Invalid):
            calls=[]
            def api(value):
                calls.append((threading.get_ident(),value))
                return True
            def work():
                with monitor.keep_awake(True,lambda _:None,api=api):
                    if error:raise error()
            if error:self.assertRaises(error,work)
            else:work()
            self.assertEqual([x[1] for x in calls],[monitor.CONTINUOUS|monitor.SYSTEM_REQUIRED,monitor.CONTINUOUS])
            self.assertEqual(calls[0][0],calls[1][0])

    def widget(self,window,text):
        if window.cget('text')==text:return window
        for child in reversed(window.children):
            hit=self.widget(child,text)
            if hit:return hit

    def pick(self,*labels):
        self.helper.click('09')
        window=self.app.w.children[-1]
        for label in labels:
            box=self.widget(window,label)
            box.cget('variable').set(True)
            box.cget('command')()
        submit=self.widget(window,'加入所选')
        self.assertEqual(submit.cget('state'),'normal')
        submit.cget('command')()

    def test_choose_then_append_during_download(self):
        a=self.app
        self.add_old()
        self.helper.askyesno.reset_mock()
        self.pick('Intel x64','AMD x64')
        self.assertEqual(a.active_tag,self.tags[1])
        first=a.lane.jobs[0]
        self.pick('NVIDIA ARM64')
        self.assertIs(a.lane.jobs[0],first)
        self.assertEqual([j.tag for j in a.lane.jobs],self.tags[1:4])
        self.assertEqual(self.helper.askyesno.call_count,2)
        a.show_queue()
        self.assertIsNotNone(self.widget(a.queue_window,'ComfyUI Windows · NVIDIA ARM64'))
        a.remove_waiting(self.tags[1])
        self.assertIs(a.lane.jobs[0],first)
        a.remove_waiting(self.tags[2])
        self.assertEqual([j.tag for j in a.lane.jobs],self.tags[1:4:2])
        self.helper.idle()
        self.assertFalse(self.helper.showerror.called,self.helper.showerror.call_args)
        self.assertEqual(set(views96.complete(a)),{'09',self.tags[1],self.tags[3]})
        self.assertFalse((self.root/self.gpu['Intel x64'][0]).exists())
        self.assertIsNotNone(self.widget(a.queue_window,'队列为空。'))

    def test_fill_during_download_skips_queued_and_legacy(self):
        self.add_old()
        a=self.app
        self.pick('Intel x64')
        self.helper.click('09')
        self.widget(a.w.children[-1],'补齐全部').cget('command')()
        self.assertEqual([j.tag for j in a.lane.jobs],[self.tags[i] for i in (2,0,1,3)])
        self.helper.idle()
        self.assertEqual(len(views96.complete(a)),5)

    def test_legacy_batch_migration(self):
        folder=queue95.disk(self.root)
        old=comfy.job(self.tags[0],folder,self.tags[1:])
        store=queue_store.Store(self.root/'profile')
        store.save(folder,[old],False)
        restored,_=store.restore(folder,False,False)
        self.assertEqual([j.tag for j in restored.jobs],self.tags)
        self.assertTrue(all(not j.remaining for j in restored.jobs))
        restored.remove(self.tags[2])
        store.save(folder,restored.jobs,False)
        self.assertNotIn('remaining',(self.root/'profile/queues.json').read_text())

    def test_ten_limit_atomic_and_restore(self):
        a=self.app
        self.assertEqual(queue95.MAX,10)
        folder=queue95.disk(self.root)
        ordinary=[queue95.Job(i,e.CAT[i],'',folder) for i in (0,1,2,3,4,5,6,7,9)]
        a.lane.add_many(ordinary)
        a.rebuild()
        self.helper.click('09')
        w=a.w.children[-1]
        self.assertEqual(self.widget(w,'补齐全部').cget('state'),'disabled')
        self.assertRaises(e.Invalid,comfy.selected_jobs,self.tags,a.items,a.lane,folder)
        self.assertRaises(e.Invalid,a.lane.add_many,[comfy.job(t,folder) for t in self.tags[:2]])
        self.assertEqual(a.lane.jobs,ordinary)
        a.enqueue([comfy.job(self.tags[0],folder)])
        self.assertIsNone(a.busy)
        self.assertEqual(len(a.lane.jobs),10)
        self.assertRaises(e.Invalid,a.lane.add,comfy.job(self.tags[1],folder))
        store=queue_store.Store(self.root/'profile')
        store.save(folder,a.lane.jobs,False)
        restored,_=queue_store.Store(self.root/'profile').restore(folder,False,False)
        self.assertEqual([j.tag for j in restored.jobs],[j.tag for j in a.lane.jobs])
        self.assertEqual(self.widget(a.queuebar,'查看队列').cget('text'),'查看队列')
        self.assertEqual(next(button.cget('text') for r,button in zip(a.rows,a.actions) if r.tag=='12'),'队列已满')

    def test_no_partial_add_or_remove_if_save_fails(self):
        a=self.app
        folder=queue95.disk(self.root)
        a.lane.add(comfy.job(self.tags[4],folder))
        with patch.object(a,'save_queue',return_value=False):
            self.assertFalse(a.enqueue([comfy.job(t,folder) for t in self.tags[:2]]))
            a.remove_waiting(self.tags[4])
        self.assertEqual([j.tag for j in a.lane.jobs],[self.tags[4]])

    def test_ten_execute_in_order(self):
        h=self.helper
        a=self.app
        a.direct=False
        folder=queue95.disk(self.root)
        original=h.net.side_effect
        h.net.side_effect=lambda url,n=0,probe=False:original(url,n,probe) if url in self.data else Response(h.data,n,probe)
        jobs=comfy.selected_jobs(self.tags,a.items,a.lane,folder)
        jobs.extend(queue95.Job(i,e.CAT[i],'',folder) for i in (1,2,3,5,6))
        sequence=[]
        original_verify=inv.verify
        def verify(x,ev,report):
            result=original_verify(x,ev,report)
            sequence.append(x.tag)
            return result
        with patch.object(inv,'verify',side_effect=verify):
            self.assertTrue(a.enqueue(jobs))
            h.idle()
        self.assertFalse(h.showerror.called,h.showerror.call_args)
        self.assertEqual(sequence,[j.tag for j in jobs])
        self.assertEqual(len(views96.complete(a)),10)

    def test_restore_confirms_the_group_once(self):
        a=self.app
        folder=queue95.disk(self.root)
        a.lane.add(comfy.job(self.tags[0],folder,self.tags[1:]))
        self.helper.askyesno.return_value=False
        a.resume_lane()
        self.assertIsNone(a.busy)
        self.assertFalse(any(j.approved for j in a.lane.jobs))
        self.helper.askyesno.reset_mock()
        self.helper.askyesno.return_value=True
        with patch('shutil.disk_usage',return_value=type('Disk',(),dict(free=100*10**9))()):
            a.resume_lane()
            self.helper.idle()
        self.assertEqual(self.helper.askyesno.call_count,1)
        self.assertEqual(len(views96.complete(a)),5)

    def card(self):
        return next(c for r,c in zip(self.app.rows,self.app.cards) if r.tag=='09')

    def test_size_per_archive_and_selected_total_offline(self):
        with patch.dict(e.CAT[8],gpu=self.original_gpu):
            self.refresh()
            self.assertIsNotNone(self.widget(self.card(),'1.47–2.04 GB'))
            self.helper.click('09')
            popup=self.app.w.children[-1]
            for label,amount in zip(self.original_gpu,['2.04 GB','1.66 GB','1.47 GB','1.88 GB','1.93 GB']):
                row=next(row for body in popup.children for row in body.children
                         if any(child.cget('text')==label for child in row.children))
                self.assertIsNotNone(self.widget(row,amount))
                box=self.widget(row,label)
                box.cget('variable').set(True)
                box.cget('command')()
            self.assertTrue(any('已选 5 个（8.98 GB）' in (c.cget('text') or '') for c in popup.children))
            self.helper.askyesno.return_value=False
            self.widget(popup,'补齐全部').cget('command')()
            self.assertIn('8.98 GB',self.helper.askyesno.call_args.args[1])
            self.helper.net.assert_not_called()

    def test_unknown_hash_and_verified_local_sizes(self):
        from monitor import size_text
        self.assertIsNone(comfy.archive_size(self.legacy))
        self.add_old()
        amount=size_text(self.app.items['09'].total)
        self.assertIsNotNone(self.widget(self.card(),amount))
        self.helper.click('09')
        popup=self.app.w.children[-1]
        for text in (amount,'大小待核','校验','打开目录'):
            self.assertIsNotNone(self.widget(popup,text))

    def test_toolbar_and_simplified_picker(self):
        from test_views96 import commands
        a=self.app
        self.assertEqual(commands(self.card()),['选择安装包','详情','隐藏','检查更新'])
        self.widget(self.card(),'详情').cget('command')()
        with patch('webbrowser.open') as publish:
            self.widget(a.w.children[-1],'原始仓库').cget('command')()
            publish.assert_called_once_with('https://github.com/Comfy-Org/ComfyUI/releases')
        self.helper.click('09')
        popup=a.w.children[-1]
        self.assertIsNone(self.widget(popup,'检查更新'))
        self.assertIsNone(self.widget(popup,'发布页'))
        self.assertIsNotNone(self.widget(popup,'加入所选'))

    def test_row_checks_github_only(self):
        a=self.app
        for direct in (True,False):
            a.direct=direct
            a.rebuild()
            with patch.object(comfy,'latest',return_value=('v0.52.0',['NVIDIA x64    与内置包不同'])) as api:
                self.widget(self.card(),'检查更新').cget('command')()
                self.assertEqual(a.release_pending,(self.root,'09'))
                self.helper.until(lambda:a.release_pending is None)
                api.assert_called_once_with(direct)
                text=self.helper.showinfo.call_args.args[1]
                self.assertIn('v0.52.0',text)
                self.assertIn(comfy.bundled_version(),text)
                self.assertIn('NVIDIA x64',text)
                self.assertFalse(a.lane.jobs)
                self.helper.net.assert_not_called()

    def test_cancel_and_failure_unlock_row(self):
        a=self.app
        with patch.object(comfy,'latest',side_effect=OSError('offline')):
            self.widget(self.card(),'检查更新').cget('command')()
            a.check_all()
            self.helper.until(lambda:a.release_pending is None)
            self.helper.showinfo.assert_not_called()
            self.widget(self.card(),'检查更新').cget('command')()
            self.helper.until(lambda:a.release_pending is None)
            self.assertIn('无法核实',self.helper.showinfo.call_args.args[1])
            self.assertNotEqual(self.widget(self.card(),'检查更新').cget('state'),'disabled')

    def test_hide_restore_whole_group(self):
        import shelf
        a=self.app
        self.add_old()
        self.pick('AMD x64','Intel x64')
        self.helper.idle()
        before=views96.complete(a)
        self.assertEqual(len(before),3)
        self.widget(self.card(),'隐藏').cget('command')()
        a.choices=shelf.load(self.root)
        self.refresh()
        self.assertTrue(next(r for r in a.rows if r.tag=='09').hidden)
        self.assertFalse(views96.complete(a))
        a.hidden_view()
        self.widget(self.card(),'恢复显示').cget('command')()
        self.assertFalse(shelf.load(self.root)['09'])
        self.assertEqual(set(views96.complete(a)),set(before))
        for tag,x in before.items():
            self.assertEqual(a.items[tag].record,x.record)
            self.assertEqual(a.items[tag].status,'校验通过')

    def test_queued_and_unclaimed_are_protected(self):
        import shelf
        a=self.app
        self.pick('Intel x64')
        self.assertEqual(self.widget(self.card(),'隐藏').cget('state'),'disabled')
        self.assertEqual(self.widget(self.card(),'检查更新').cget('state'),'disabled')
        self.assertNotEqual(self.widget(self.card(),'选择安装包').cget('state'),'disabled')
        self.helper.idle()
        self.widget(self.card(),'隐藏').cget('command')()
        p=self.root/self.gpu['AMD x64'][0]
        p.write_bytes(b'partial')
        self.refresh()
        self.assertFalse(next(r for r in a.rows if r.tag=='09').hidden)
        self.assertEqual(self.widget(self.card(),'隐藏').cget('state'),'disabled')
        self.assertRaises(e.Invalid,shelf.change,self.root,a.items,'09',True)
