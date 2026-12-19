import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import engine
import inventory
import queue95
import shelf
import sources91
import start
import test_lane95 as lane

class FilterTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.items=inventory.scan(self.root)[0]
        self.rows={r.tag:r for r in shelf.rows(self.items,{})}
        self.r=self.rows['01']

    def test_unscanned_and_tracking(self):
        self.assertFalse(shelf.Row('01',self.r.d).matches('未下载',''))
        self.assertTrue(self.r.matches('未下载',''))
        self.assertFalse(self.rows['39'].matches('未下载',''))
        self.assertTrue(self.rows['39'].matches('全部','',group='权重跟踪'))
        self.r.hidden=True
        self.assertFalse(self.r.matches('未下载',''))
        self.assertTrue(self.r.matches('已隐藏',''))

    def test_in_progress(self):
        self.assertFalse(self.r.matches('未下载','',queued=True))
        self.assertTrue(self.r.matches('队列中','',queued=True))
        self.r.active=True
        self.assertTrue(self.r.matches('队列中',''))
        self.assertFalse(self.r.matches('未下载',''))
        self.r.active=False
        self.r.x.partial=11
        self.assertFalse(self.r.matches('未下载',''))
        self.r.x.status='待续传'
        self.r.x.issues=['缺失 file']
        self.assertTrue(self.r.matches('待续传',''))
        self.assertFalse(self.r.matches('有异常',''))

    def test_abnormal(self):
        for state in ('文件异常','校验异常','记录异常','有文件待认领'):
            self.r.x.status=state
            self.assertTrue(self.r.matches('有异常',''))
            self.assertFalse(self.r.matches('未下载',''))

    def test_combined(self):
        r=self.rows['26']
        self.assertTrue(r.matches('未下载','qwen',group='未限制版'))
        self.assertFalse(r.matches('未下载','llama',group='未限制版'))
        self.assertTrue(self.r.matches('未下载','P0',group='P0 优先收藏'))
        self.assertFalse(self.r.matches('未下载','',group='训练备选'))

    def test_sources(self):
        def selected(group,result):
            return self.r.matches('未下载','',group=group,audit={'01':result})
        self.assertFalse(self.r.matches('未下载','',group='魔搭全量'))
        heavy=sources91.summary([('a.gguf',1000000000,True),('b.txt',42,False)])
        self.assertTrue(selected('魔搭大文件',heavy))
        self.assertFalse(selected('魔搭全量',heavy))
        full=sources91.summary([('a.gguf',1000000000,True)])
        self.assertTrue(selected('魔搭全量',full))
        full.uncertain=True
        self.assertFalse(selected('魔搭全量',full))
        full.label='魔搭快照'
        self.assertTrue(selected('魔搭快照',full))
        self.assertFalse(selected('魔搭全量',full))
        self.assertNotIn('魔搭快照',shelf.groups(False))
        self.assertNotIn('魔搭大文件',shelf.groups(True))

    def test_verified_change(self):
        x=self.r.x
        x.count=1;x.record='r';x.rows=[dict(bytes=1)]
        x.status='校验通过'
        for label in ('权重有变化','配置等变化','仅文档变化','内容一致','待人工比对'):
            x.meta=dict(update=dict(status=label,at='2026-12-19'),baseline=inventory.stamp(x.rows))
            self.assertEqual(self.r.matches('查新有变化',''),label in ('权重有变化','配置等变化'))
        x.meta['update']['status']='权重有变化'
        x.rows[0]['bytes']=2
        self.assertFalse(self.r.matches('查新有变化',''))

    def test_ui(self):
        h=lane.Test();h.setUp();self.addCleanup(h.doCleanups)
        a=start.Archive(lane.Widget())
        a.filter.set('未下载');a.refresh()
        self.assertIn('选择保存位置',a.empty.cget('text'))
        a.root=self.root;a.items=self.items;a.rebuild()
        a.condition.set('魔搭全量')
        with patch.object(sources91,'batch') as network:
            a.refresh()
            self.assertIn('检测来源',a.empty.cget('text'))
            a.audit={'01':sources91.summary([('a.gguf',1000000000,True)])}
            a.refresh()
            self.assertTrue(a.count.cget('text').startswith('1 项'))
            network.assert_not_called()
        a.lane.add(queue95.Job(1,self.r.d,'',queue95.disk(self.root)))
        a.rebuild()
        self.assertEqual(a.count.cget('text'),'暂无匹配项目')
        a.filter.set('队列中');a.refresh()
        self.assertTrue(a.count.cget('text').startswith('1 项'))
        a.hidden_view()
        self.assertEqual(a.condition.get(),shelf.ANY)
        a.clear_filters()
        self.assertEqual(a.filter.get(),'全部')
