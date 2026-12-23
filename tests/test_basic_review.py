"""Basic reports work without any CLI. No real services or Windows tasks used."""
import hashlib
import json
import sys
import tempfile
import threading
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

from check51 import Response
import engine as e
import local_schedule as schedule
import watch
import watch_ui


class BasicReview(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)/'AI-Archive'
        self.root.mkdir()
        self.ev=threading.Event()
        self.opts=dict(authors=['Qwen'],floor=0)
        def stub(obj,attr,**kw):
            p=patch.object(obj,attr,**kw)
            self.addCleanup(p.stop)
            return p.start()
        stub(watch,'home',return_value=self.root.parent/'review')
        stub(e,'request',side_effect=self.net)
        self.cli=stub(watch.bridge,'find_cli',return_value=[])
        self.ai=stub(watch.bridge,'analyze',side_effect=AssertionError('unexpected AI request'))
        self.download=stub(e,'run',side_effect=AssertionError('unexpected download'))

    def net(self,url,*args,**kwargs):
        if '/api/models?' in url:
            data=[dict(id='Qwen/Test',createdAt=date.today().isoformat())]
        elif '/revision/' in url:
            data=dict(sha='b'*40,cardData={'license':'mit'},siblings=[
                dict(rfilename='model.safetensors',size=7,lfs={'sha256':hashlib.sha256(b'example').hexdigest()})])
        else:raise AssertionError('unexpected download '+url)
        return Response(json.dumps(data).encode())

    def test_basic_legacy_missing_or_nonboolean_preference(self):
        for opts in [self.opts,dict(self.opts,codex=False),dict(self.opts,codex='true')]:
            r=watch.research(self.root,opts,self.ev)
            self.assertEqual(r['mode'],'basic')
            self.assertFalse(r['ai'])
            self.assertEqual(r['findings'][0]['repos'],['Qwen/Test'])
            self.assertNotIn('失败',r['summary'])
        self.cli.assert_not_called()
        self.ai.assert_not_called()
        self.download.assert_not_called()
        self.assertEqual(len(watch.reports(self.root)),3)

    def test_discovery_skips_catalog_and_version_comparisons(self):
        known=e.CAT[1]['repos'][0][0]
        with patch.object(watch,'public',return_value=[(known,'2026-12-01'),('Qwen/Test','2026-12-02')]), \
             patch.object(watch.inv,'check_update') as compare,patch.object(watch,'catalog_changes') as compare_catalog:
            r=watch.research(self.root,dict(self.opts,discover_only=True),self.ev)
        self.assertTrue(r['discover_only'])
        self.assertEqual([f['repos'] for f in r['findings']],[['Qwen/Test']])
        compare.assert_not_called()
        compare_catalog.assert_not_called()
        self.cli.assert_not_called()
        self.download.assert_not_called()

    def test_classification_and_minimal_copy(self):
        r=watch.research(self.root,self.opts,self.ev)
        f=r['findings'][0]
        f.update(meta={'变化':'权重有变化','敏感':'PRIVATE'},detail='PRIVATE',reason='PRIVATE')
        r.update(notes='PRIVATE',free=13213521)
        watch.basic(r)
        self.assertEqual(f['rating'],'权重有变化')
        self.assertIn('Qwen/Test@bbbbbbbbbbbb',watch.brief(r))
        self.assertNotIn('PRIVATE',watch.brief(r))
        self.assertNotIn('13213521',watch.brief(r))
        f['space']=False
        watch.basic(r)
        self.assertEqual(f['rating'],'空间不足')
        f['repos']=['Qwen/Test\nPRIVATE']
        with self.assertRaises(e.Invalid):watch.brief(r)

    def test_manual_does_not_inherit_weekly_consent(self):
        ui=Mock()
        ui.authors.get.return_value='Qwen'
        ui.guide.get.return_value=ui.weekly_ai.get.return_value=True
        ui.owner.reserve.get.return_value='10'
        ui.custom='example'
        self.assertTrue(watch_ui.Review.opts(ui,weekly=True)['codex'])
        opts=watch_ui.Review.opts(ui)
        self.assertFalse(opts['codex'] or opts['guidance'] or opts['custom'])
        watch_ui.Review.consent(ui,False,opts)
        self.assertIn('不调用 Codex',ui.ask.call_args.args[0])
        ui.current=watch.research(self.root,self.opts,self.ev)
        ui.ask.return_value=False
        watch_ui.Review.copy_brief(ui)
        ui.p.clipboard_append.assert_not_called()
        self.cli.assert_not_called()

    def test_weekly_without_cli(self):
        with patch.object(sys,'frozen',True,create=True),patch.object(schedule,'sch') as register:
            schedule.enable(self.root,dict(self.opts,custom='private',guidance=True),1,8)
            register.assert_called_once()
        c=schedule.config()
        self.assertFalse(c['options']['codex'] or c['options']['guidance'] or c['options']['custom'])
        c['start']='2020-01-01T00:00:00'
        watch.put(watch.home(),schedule.SETTINGS,c)
        schedule.tick();schedule.tick()
        self.cli.assert_not_called()
        self.ai.assert_not_called()
        self.download.assert_not_called()
        self.assertEqual(len(watch.reports(self.root)),1)
        msg=watch.load(watch.home(),'status.json',{})['msg']
        self.assertIn('候选 1 项',msg)

    def test_opt_in_without_cli_does_not_replace_plan(self):
        with patch.object(sys,'frozen',True,create=True),patch.object(schedule,'sch') as register:
            with self.assertRaises(e.Invalid):schedule.enable(self.root,dict(self.opts,codex=True),1,8)
            register.assert_not_called()
        self.assertFalse(schedule.config())

    def test_opt_in_fallback(self):
        self.ai.side_effect=PermissionError('denied')
        r=watch.research(self.root,dict(self.opts,codex=True),self.ev)
        self.ai.assert_called_once()
        self.assertEqual(r['mode'],'fallback')
        self.assertIn('已保留基础',r['summary'])
        self.assertEqual(len(r['findings']),1)
        self.download.assert_not_called()

    def test_bad_ai_preserves_space_warning(self):
        self.ai.side_effect=None
        self.ai.return_value='not valid JSON'
        r=watch.research(self.root,dict(self.opts,codex=True,floor=10**24),self.ev)
        self.assertFalse(r['ai'])
        self.assertEqual(r['mode'],'fallback')
        self.assertEqual(r['findings'][0]['rating'],'空间不足')

    def test_confirmed_ai_reuses_prior_report(self):
        watch.research(self.root,self.opts,self.ev)
        prev=watch.reports(self.root)[0]
        path=watch.bucket(self.root)/prev
        raw=path.read_bytes()
        self.ai.side_effect=None
        self.ai.return_value=json.dumps(dict(summary='ok',results=[dict(id=1,rating='继续观察',reason='test')]))
        out=watch.retry_analysis(self.root,prev,self.opts,self.ev)
        self.ai.assert_called_once()
        self.assertEqual(out['mode'],'codex')
        self.assertTrue(out['ai'])
        self.assertEqual(path.read_bytes(),raw)
        self.download.assert_not_called()
