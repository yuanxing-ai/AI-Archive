import hashlib
import io
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.request import Request,ProxyHandler
import zipfile
import software_update as s
import update_ui as ui
import test_lane95 as lane
import start

class Reply(io.BytesIO):
    status=200
    headers={}

class Updates(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path=Path(temp.name).resolve()
        self.repo='samples/ai-archive'
        def mock(target,name,value):
            p=patch.object(target,name,value);p.start();self.addCleanup(p.stop)
        mock(s,'REPOSITORY',self.repo)
        self.ev=threading.Event()
        self.ver='100.0.0'
        self.other='All' if s.CHANNEL=='Domestic' else 'Domestic'
        self.name=s.filename(self.ver,s.CHANNEL)
        self.base=s.homepage(self.repo)
        self.url=self.base+'/download/v'+self.ver+'/'+self.name
        self.data=self.bundle()
        self.sha=hashlib.sha256(self.data).hexdigest()
        self.asset=dict(state='uploaded',size=len(self.data),name=self.name,digest='sha256:'+self.sha,browser_download_url=self.url)
        self.meta=dict(html_url=self.base+'/tag/v'+self.ver,draft=False,prerelease=False,tag_name='v'+self.ver,
                       assets=[self.asset],published_at='2026-01-01T00:00:00Z',body='Whats new')
        self.r=s.parse(self.meta,self.repo)

    def bundle(self,extra=''):
        f=io.BytesIO()
        with zipfile.ZipFile(f,'w') as z:
            z.writestr(self.name[:-4]+'/edition.txt',s.CHANNEL.encode())
            for n in ['Start.cmd','version.py','start.py']+([extra] if extra else []):
                z.writestr(self.name[:-4]+'/'+n,b'fake')
        return f.getvalue()

    def run_download(self,raw,release=None):
        with patch.object(s,'fetch',return_value=Reply(raw)) as source:
            dest=s.download(release or self.r,self.path,self.ev,lambda *a:None,True)
            source.assert_called_once_with(self.url,True)
            return dest

    def test_numeric(self):
        self.assertGreater(s.number('10.10.0'),s.number('10.9.99'))
        for current in ('100.0.0','100.0.1','1000.1.0'):
            self.assertIsNone(s.parse(self.meta,self.repo,current=current))
        for tag in ('v01.3.4','v1.0.0-rc.1','v1','v.','v1.2.3/other','v1.2.3\n'):
            with self.assertRaises(s.UpdateError):s.parse(dict(self.meta,tag_name=tag),self.repo)

    def test_latest(self):
        with patch.object(s,'fetch',return_value=Reply(json.dumps(self.meta).encode())) as get:
            self.assertEqual(s.check(self.repo,True),self.r)
            get.assert_called_once_with('https://api.github.com/repos/'+self.repo+'/releases/latest',True,True)
        self.assertIn('Whats new',self.r.notes)

    def test_repository(self):
        for bad in ('../other','owner/repo/oauth','owner/.','owner/a%b','owner/..','https://github.com/o/r','o/a?token=x',''):
            with self.assertRaises(s.UpdateError):s.repository(bad)
        with patch.object(s,'fetch') as get:
            with self.assertRaises(s.UpdateError):s.check('spoof/repo')
            get.assert_not_called()

    def test_reject_metadata(self):
        for value in [dict(draft=True),dict(prerelease=True),dict(html_url='https://other.site'),
                      dict(assets=[]),dict(assets=[self.asset]*2)]:
            with self.assertRaises(s.UpdateError):s.parse(dict(self.meta,**value),self.repo)
        for value in [dict(size=True),dict(size=0),dict(size=2**32),dict(name=self.name+'.exe'),
                      dict(digest=''),dict(digest='sha1:'+'0'*40),dict(digest=None),dict(state='new'),
                      dict(browser_download_url=self.url+'?spoof')]:
            with self.assertRaises(s.UpdateError):s.parse(dict(self.meta,assets=[dict(self.asset,**value)]),self.repo)
        with self.assertRaises(s.UpdateError):s.parse(self.meta,self.repo,self.other)

    def test_other_edition(self):
        name=s.filename(self.ver,self.other)
        asset=dict(self.asset,name=name,browser_download_url=self.url.replace(self.name,name))
        r=s.parse(dict(self.meta,assets=[asset]),self.repo,self.other)
        self.assertEqual(r.name,name)
        with self.assertRaises(s.UpdateError):self.run_download(self.data,r)

    def test_edition_mismatch(self):
        with patch.object(s,'CHANNEL',self.other):
            raw=self.bundle()
        with self.assertRaises(s.UpdateError):s.verify_zip(io.BytesIO(raw),self.r)

    def test_download_and_reuse(self):
        f=self.run_download(self.data)
        self.assertEqual(f.read_bytes(),self.data)
        with patch.object(s,'fetch') as get:
            self.assertEqual(s.download(self.r,self.path,self.ev,lambda *args:None),f)
            get.assert_not_called()
        f.write_bytes(b'X'*len(self.data))
        with self.assertRaises(s.UpdateError):self.run_download(self.data)
        self.assertEqual(f.read_bytes(),b'X'*len(self.data))

    def test_wrong_digest_partial_oversized(self):
        for raw in (self.data[:-1],self.data+b'!',b'!'*len(self.data)):
            with self.assertRaises(s.UpdateError):self.run_download(raw)
            self.assertFalse(list(self.path.iterdir()))

    def test_unsafe_zip_even_with_matching_digest(self):
        for raw in (self.bundle('../file.exe'),self.bundle('foo\\..\\evil'),b'wrong format'):
            asset=dict(self.asset,size=len(raw),digest='sha256:'+hashlib.sha256(raw).hexdigest())
            r=s.parse(dict(self.meta,assets=[asset]),self.repo)
            with self.assertRaises(s.UpdateError):self.run_download(raw,r)
            self.assertFalse(list(self.path.iterdir()))

    def test_cancel_preserves_other_files(self):
        other=self.path/'other.part'
        other.write_bytes(b'model')
        with patch.object(s,'fetch',return_value=Reply(self.data)),self.assertRaises(s.Cancelled):
            s.download(self.r,self.path,self.ev,lambda *a:self.ev.set())
        self.assertEqual(list(self.path.iterdir()),[other])

    def test_no_redirect(self):
        for source,target in [(self.url,'https://hf-mirror.com/a'),(self.url,'http://release-assets.githubusercontent.com/a'),
                              (self.url,'https://objects.githubusercontent.com.evil.com/a'),
                              ('https://api.github.com/repos/o/r/releases/latest','https://objects.githubusercontent.com/a')]:
            with self.assertRaises(s.UpdateError):s.Redirects().redirect_request(Request(source),None,302,'',{},target)
        ok='https://release-assets.githubusercontent.com/download?sig=example'
        self.assertEqual(s.Redirects().redirect_request(Request(self.url),None,302,'',{},ok).full_url,ok)

    def test_direct_no_tokens(self):
        with patch.object(s,'build_opener') as op:
            s.fetch(self.url,True)
            self.assertTrue(isinstance(op.call_args.args[0],ProxyHandler))
            self.assertEqual(op.call_args.args[0].proxies,{})
            self.assertFalse(op.return_value.open.call_args.args[0].has_header('Authorization'))

    def test_state(self):
        path=self.path/'state.json'
        state=dict(repo=self.repo,channel=s.CHANNEL,auto=True,new=self.ver,last=12)
        ui.save(path,state)
        self.assertEqual(ui.load(path)['new'],self.ver)
        ui.save(path,dict(state,repo='other/repo'))
        self.assertFalse(ui.load(path))
        path.write_text('invalid')
        self.assertFalse(ui.load(path))

    def test_ui_and_daily(self):
        h=lane.Test()
        h.setUp();self.addCleanup(h.doCleanups)
        a=start.Archive(lane.Widget(),direct=True,queue_home=self.path)
        a.updates.badge(3)
        with patch.object(s,'check',return_value=self.r) as check:
            a.updates.daily()
            end=time.monotonic()+3
            while a.updates.busy and time.monotonic()<end:
                a.updates.poll();time.sleep(.01)
            self.assertEqual(a.settings_button.cget('text'),'设置 · 3 · 新版')
            a.updates.show()
            a.updates.daily()
            check.assert_called_once_with(self.repo,True)
            self.assertEqual(a.updates.get.cget('state'),'normal')
            self.assertFalse(a.lane.jobs)
            self.assertFalse((self.path/self.name).exists())

    def test_unbound(self):
        h=lane.Test();h.setUp();self.addCleanup(h.doCleanups)
        with patch.object(s,'REPOSITORY',''),patch.object(s,'check') as fn:
            a=start.Archive(lane.Widget(),queue_home=self.path)
            a.updates.daily();a.updates.show()
            self.assertEqual(a.updates.get.cget('state'),'disabled')
            fn.assert_not_called()

    def test_confirm_and_choose_non_archive_folder(self):
        h=lane.Test();h.setUp();self.addCleanup(h.doCleanups)
        a=start.Archive(lane.Widget(),direct=True,queue_home=self.path)
        a.root=self.path/'archive'
        a.root.mkdir()
        u=a.updates
        u.release=self.r
        u.show()
        with patch.object(ui.messagebox,'askyesno',side_effect=[False,True,True]), \
             patch.object(ui.filedialog,'askdirectory',side_effect=[str(a.root),str(self.path)]) as choose, \
             patch.object(ui.messagebox,'showinfo') as info, \
             patch.object(s,'fetch',return_value=Reply(self.data)) as source:
            u.download()
            choose.assert_not_called()
            u.download()
            info.assert_called_once()
            source.assert_not_called()
            u.download()
            end=time.monotonic()+3
            while u.busy and time.monotonic()<end:
                u.poll();time.sleep(.01)
            source.assert_called_once_with(self.url,True)
            self.assertEqual(u.file,self.path/self.name)
            self.assertEqual(u.file.read_bytes(),self.data)
            self.assertFalse(list(a.root.iterdir()))

    def test_internal_cache_does_not_announce_a_downgrade(self):
        h=lane.Test();h.setUp();self.addCleanup(h.doCleanups)
        old=self.path/'software-update.json'
        ui.save(old,dict(repo=self.repo,channel=s.CHANNEL,auto=False,new='10.2.2',last=42))
        original=old.read_bytes()
        a=start.Archive(lane.Widget(),queue_home=self.path)
        self.assertFalse(a.updates.new)
        self.assertFalse(a.updates.auto.get())
        self.assertEqual(a.updates.last,0)
        a.updates.persist()
        self.assertEqual(old.read_bytes(),original)

    def test_first_public_release_and_next_patch(self):
        for version, newer in [('1.0.0',False),('0.9.9',False),('1.0.1',True),('1.1.0',True),('2.0.0',True)]:
            name=s.filename(version,s.CHANNEL)
            asset=dict(self.asset,name=name,browser_download_url=self.base+'/download/v'+version+'/'+name)
            meta=dict(self.meta,tag_name='v'+version,html_url=self.base+'/tag/v'+version,assets=[asset])
            self.assertEqual(bool(s.parse(meta,self.repo,current='1.0.0')),newer)
