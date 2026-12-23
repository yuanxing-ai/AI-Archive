import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch,Mock,MagicMock
import threading
import time
import tkinter as tk
import contextlib
import engine as e
import inventory as inv
import layout
import shelf
import start
import dashboard
import maintenance

class ShelfTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()/'AI-Archive'
        self.root.mkdir()
        self.ev=threading.Event()
        self.d=inv.edition(inv.extra('deepseek-ai/DeepSeek-V4.1-Flash-1214'),['1589ebaad349c28fa53ee02584ff0b48c1728522'])
        self.tag=self.d['edition']
        self.assertEqual(self.tag,shelf.REPLACEMENT)
    def create(self,d,done=True,checked=True):
        tag=d.get('edition','%02d'%d['id'])
        if 'repos' in d:
            repo,rev,folder=d['repos'][0]
            files=[(folder+'/a.txt','https://huggingface.co/'+repo+'/resolve/'+rev+'/a.txt')]
        else:files=[f[:2] for f in d['files']]
        rows=[]
        for path,url in files:
            data=path.encode()
            rows.append(dict(path=path,bytes=len(data),url=url,digest=hashlib.sha256(data).hexdigest()))
            if done:
                p=self.root/path
                p.parent.mkdir(parents=True,exist_ok=True)
                p.write_bytes(data)
        e.store_json(self.root,inv.BASE+'plan-'+tag+'.json',rows)
        if done:
            e.store_json(self.root,'_archive_records/'+tag+'-10.json',rows)
            if checked:inv.verify(self.items()[tag],self.ev,lambda *_:None)
        return tag
    def items(self):return inv.scan(self.root)[0]
    def row(self,tag):return next(r for r in shelf.rows(self.items(),shelf.load(self.root)) if r.tag==tag)
    def hidden(self):return shelf.hidden_tags(self.items(),shelf.load(self.root))
    def test_82_snapshot(self):
        self.create(self.d);self.create(e.CAT[4])
        a,b=layout.LOCATIONS[self.tag];e.store_json(self.root,layout.marker(self.tag),layout.mapping(self.tag))
        (self.root/b).parent.mkdir(parents=True,exist_ok=True)
        os.rename(self.root/a,self.root/b)
        records={p:p.read_bytes() for p in self.root.rglob('*.json')}
        with patch.object(e,'request',side_effect=AssertionError('should not contact network')):
            _,items,_=maintenance.inspect(self.root,30*10**9)
            view=shelf.rows(items,shelf.load(self.root))
        self.assertEqual([(x.tag,x.state,x.action) for x in view[:2]],[(self.tag,'校验通过','打开目录'),('05','校验通过','打开目录')])
        self.assertEqual([x.tag for x in view if x.matches('已隐藏','')],['11'])
        self.assertEqual([x.tag for x in view if x.matches('已收藏','')],[self.tag,'05'])
        self.assertEqual([x.tag for x in view if x.matches('全部','1214')],[self.tag])
        self.assertEqual([x.tag for x in view if x.matches('另存版本','1589EBaa')],[self.tag])
        self.assertEqual(inv.actual_folders(items[self.tag]),[b])
        self.assertEqual(layout.display(items[self.tag])[0],'撤销整理')
        self.assertIn(str(self.root/b),layout.display(items[self.tag])[1])
        self.assertEqual(layout.display(items['05']),('',''))
        self.assertEqual(records,{p:p.read_bytes() for p in self.root.rglob('*.json')})
    def test_organize_button(self):
        self.create(self.d)
        self.assertEqual(layout.display(self.items()[self.tag])[0],'整理目录')
        self.assertEqual(layout.display(self.items()['11'])[0],'')
        self.assertEqual(layout.display(None),('',''))
    def test_empty_drive(self):
        self.assertEqual(len(shelf.rows(self.items(),{})),39)
        self.assertEqual(self.hidden(),set())
    def test_no_auto_hide_when_unverified(self):
        self.create(self.d,checked=False)
        self.assertEqual(self.hidden(),set())
        self.assertEqual(self.row(self.tag).action,'校验')
    def test_1017_present(self):
        self.create(self.d);self.create(e.CAT[10])
        self.assertFalse(self.hidden())
    def test_1017_incomplete(self):
        self.create(self.d);self.create(e.CAT[10],False)
        self.assertFalse(self.hidden())
        with self.assertRaises(e.Invalid):shelf.change(self.root,self.items(),'11',True)
    def test_restore_and_rehide(self):
        self.create(self.d)
        self.assertIn('11',self.hidden())
        shelf.change(self.root,self.items(),'11',False)
        self.assertNotIn('11',self.hidden())
        shelf.change(self.root,self.items(),'11',True)
        self.assertIn('11',self.hidden())
        self.assertFalse(shelf.load(self.root.parent))
    def test_hidden_verified_doesnt_delete(self):
        self.create(e.CAT[4])
        orig=self.items()['05']
        shelf.change(self.root,self.items(),'05',True)
        self.assertTrue(self.row('05').hidden)
        self.assertEqual(self.items()['05'].sig,orig.sig)
        self.assertNotIn('05',shelf.hidden_tags(self.items(),shelf.load(self.root),'05'))
        (self.root/orig.rows[0]['path']).unlink()
        self.assertFalse(self.row('05').hidden)
        self.assertEqual(self.row('05').state,'文件异常')
    def test_multiple_revisions(self):
        v=inv.edition(inv.extra(self.d['repos'][0][0]),['a'*40])
        self.create(self.d);self.create(v)
        shelf.change(self.root,self.items(),v['edition'],True)
        self.assertFalse(self.row(self.tag).hidden)
        self.assertTrue(self.row(v['edition']).hidden)
    def test_resume_by_tag(self):
        for d in (self.d,inv.edition(e.CAT[10],['1'*40])):
            tag=self.create(d,False)
            r=self.row(tag)
            self.assertTrue(r.matches('待续传',''))
            self.assertFalse(r.matches('原有 20 项',''))
            self.assertEqual(r.action,'继续下载')
            app=Mock(busy=None,scanning=False,root=self.root)
            start.Archive.act(app,r)
            app.begin.assert_called_once_with(d['id']-1,r.x.d)
            self.assertEqual(app.begin.call_args.args[1]['edition'],tag)
    def test_live_before_plan(self):
        rows=shelf.rows(self.items(),{},self.tag,self.d)
        self.assertEqual((rows[0].tag,rows[0].state),(self.tag,'下载中'))
        self.assertEqual(sum(r.tag==self.tag for r in rows),1)
        self.create(self.d,False)
        self.assertEqual(sum(r.tag==self.tag for r in shelf.rows(self.items(),{},self.tag,self.d)),1)
    def test_no_repair_on_completed_click(self):
        self.create(self.d)
        app=Mock(busy=None,scanning=False,root=self.root)
        with patch.object(start.views96,'open_item') as open_dir:
            start.Archive.act(app,self.row(self.tag))
            self.assertEqual(open_dir.call_args.args[-1].tag,self.tag)
        app.library.assert_not_called()
        app.begin.assert_not_called()
    def test_bad_pref_does_not_overwrite(self):
        data=dict(schema=1,choices={'11':'hide'})
        e.store_json(self.root,shelf.PREFS,data)
        with self.assertRaises(e.Invalid):shelf.change(self.root,self.items(),'11',False)
        self.assertEqual(inv.read(self.root/shelf.PREFS),data)
    def test_window_flow(self):
        self.create(self.d);self.create(e.CAT[4],checked=False)
        class Var:
            def __init__(self,value=''):self.v=value;self.f=[]
            def trace_add(self,event,fn):self.f.append(fn)
            def get(self):return self.v
            def set(self,v):
                self.v=v
                for f in self.f:f()
        def wait(ui,flag):
            end=time.monotonic()+7
            while getattr(ui,flag) and time.monotonic()<end:
                time.sleep(.01);ui.pump()
            self.assertFalse(getattr(ui,flag))
        with contextlib.ExitStack() as stack:
            for lib,classes in [(tk,'Frame Checkbutton Canvas Button Text Toplevel Label'),(tk.ttk,'Scrollbar Treeview Style Label Combobox Entry Progressbar')]:
                for name in classes.split():stack.enter_context(patch.object(lib,name))
            for name in ['StringVar','BooleanVar']:stack.enter_context(patch.object(tk,name,Var))
            mock=stack.enter_context(patch.object(start.filedialog,'askdirectory',return_value=str(self.root)))
            stack.enter_context(patch.object(dashboard.messagebox,'showinfo'))
            root=MagicMock();root.winfo_screenwidth.return_value=1366;root.winfo_screenheight.return_value=768
            app=start.Archive(root);app.choose()
            wait(app,'scanning')
            self.assertEqual(app.rows[0].tag,self.tag)
            self.assertEqual(app.rows[1].action,'校验')
            app.hidden_view();self.assertEqual(app.filter.get(),'已隐藏')
            app.visibility(next(r for r in app.rows if r.tag=='11'))
            self.assertEqual(app.filter.get(),'全部')
            self.assertFalse(self.hidden())
            tk.Toplevel.return_value.winfo_screenheight.return_value=768;tk.Toplevel.return_value.winfo_screenwidth.return_value=1366;tk.Toplevel.return_value.winfo_fpixels.return_value=96
            ui=dashboard.Dashboard(app,'05',True)
            ui.table.get_children.return_value=('05',self.tag,'11')
            ui.table.selection.return_value=('05',)
            wait(ui,'running')
            self.assertEqual(ui.items['05'].status,'校验通过')
            ui.close();wait(app,'scanning')
            with patch.object(start.messagebox,'askyesno',return_value=True):
                app.visibility(next(r for r in app.rows if r.tag=='05'))
            self.assertIn('05',self.hidden())
            self.assertEqual(next(r for r in app.rows if r.tag=='05').action,'恢复显示')
            other=self.root.parent/'other'/'AI-Archive'
            other.mkdir(parents=True)
            mock.return_value=str(other);app.choose();wait(app,'scanning')
            self.assertFalse(any(r.extra or r.hidden for r in app.rows))
