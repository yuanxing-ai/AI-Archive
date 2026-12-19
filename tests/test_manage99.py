import time, unittest
from unittest.mock import patch
import engine as e
import inventory as inv
import test_views96 as ui
import test_lane95 as lane
import start, queue95, dashboard, shelf

def click(parent,text):
    q=[parent]
    while q:
        btn=q.pop(0)
        if btn.cget('text')==text and btn.cget('command'):
            assert btn.cget('state')!='disabled'
            return btn.cget('command')()
        q.extend(btn.children)
    raise AssertionError(text)

class Management(unittest.TestCase):
    def setUp(self):
        self.ui=ui.Ui()
        self.ui.setUp()
        self.addCleanup(self.ui.doCleanups)
        self.h=self.ui.helper
        self.a=self.ui.a
    def manage(self):
        m=dashboard.Dashboard(self.a)
        limit=time.monotonic()+5
        while m.running and time.monotonic()<limit:
            m.pump();time.sleep(.003)
        self.assertFalse(m.running)
        return m
    def test_only_one_management_button(self):
        self.h.click('04');self.h.idle()
        self.a.collection();self.h.idle()
        self.assertEqual(ui.commands(self.a.w).count('管理'),1)
        self.assertNotIn('管理',ui.commands(self.a.body))
        self.assertEqual(set(ui.commands(self.a.saved_view.w)),{'校验','打开模型目录'})
        self.assertEqual(next(b for r,b in zip(self.a.rows,self.a.actions) if r.tag=='04').cget('text'),'打开目录')
    def test_reserve_and_forecast(self):
        a=start.Archive(lane.Widget())
        self.assertEqual(a.reserve.get(),'10')
        self.assertIs(a.limit.cget('textvariable'),a.reserve)
        self.assertEqual(e.LOW_SPACE_BYTES,10**10)
        job=queue95.Job(0,e.CAT[0],'',(),approved=10**9)
        self.assertTrue(job.accepted(10**9,10**9,11*10**9,10**10))
        self.assertFalse(job.accepted(10**9,10**9,11*10**9-1,10**10))
        self.assertFalse(job.accepted(10**9,10**9,15*10**9,20*10**9))
        self.assertIn('10 GB 预留线',start.ask_text('x',10**9,10**9,10**10,10**10))
        self.assertNotIn('余量偏少',start.ask_text('x',10**9,10**9,20*10**9,10**10))
        self.assertTrue(any('队列为空' in str(c.cget('text')) for c in a.queuebar.children))
    def test_primary_and_advanced(self):
        self.h.click('04');self.h.idle()
        m=self.manage()
        self.assertEqual(m.selected().tag,'04')
        self.assertEqual(set(ui.commands(m.w))-{'取消任务'},{'刷新','查看明细','校验选中','检查更新','更多操作'})
        self.assertEqual(m.check_btn.cget('state'),'normal')
        m.more()
        pop=m.w.children[-1]
        actions=set(ui.commands(pop))
        self.assertTrue({'批量查新','查询新模型','核对迁盘','制作迁盘清单','全部校验','编辑资料','导出库存','查重复','隐藏选中'}<=actions)
        self.assertFalse({'续传另存版','另存新版','整理目录'}&actions)
        click(pop,'编辑资料')
        edit=m.w.children[-1]
        m.note.set('保留原版做对照')
        m.test.set('已跑通')
        click(edit,'保存资料')
        x=inv.scan(self.a.root)[0]['04']
        self.assertEqual(x.meta['note'],'保留原版做对照')
        self.assertEqual(x.test,'已跑通')
        m.close();self.h.idle()
    def test_empty_selection(self):
        m=self.manage()
        self.assertIsNone(m.selected())
        for btn in (m.detail_btn,m.check_btn,m.verify_btn):self.assertEqual(btn.cget('state'),'disabled')
        self.assertEqual(m.more_btn.cget('state'),'normal')
        self.assertEqual([name for name,group in m.actions(None)],['批量与查新','库存与迁盘'])
        m.close();self.h.idle()
    def test_disallow_writes_during_download(self):
        self.h.click('04');self.h.idle()
        self.a.busy=1
        m=self.manage()
        self.assertEqual(m.detail_btn.cget('state'),'normal')
        for btn in (m.more_btn,m.check_btn,m.verify_btn):self.assertEqual(btn.cget('state'),'disabled')
        self.assertFalse(m.save())
        self.a.busy=None
        m.close();self.h.idle()
    def test_context_actions(self):
        self.h.click('04');self.h.idle()
        m=self.manage()
        x=m.selected()
        x.meta['update']=dict(status='权重有变化',ids=['f'*40])
        x.meta['baseline']=inv.stamp(x.rows)
        with patch.object(dashboard.layout,'display',return_value=('整理目录','')):
            self.assertIn('整理目录',dict(m.actions(x)[0][1]))
            self.assertIn('另存新版',dict(m.actions(x)[0][1]))
        m.hidden.add(x.tag)
        self.assertIn('恢复显示',dict(m.actions(x)[0][1]))
        m.close();self.h.idle()
    def test_issues_not_new_download(self):
        x=self.a.items['04'];x.status='文件异常';x.issues=['缺少文件']
        r=shelf.Row('04',x.d,x)
        self.assertEqual(r.action,'查看问题')
        with patch.object(dashboard,'show_details') as show,patch.object(self.a,'begin') as begin,patch.object(self.a,'library') as lib:
            self.a.act(r)
            show.assert_called_once_with(self.a.w,x)
            begin.assert_not_called();lib.assert_not_called()
