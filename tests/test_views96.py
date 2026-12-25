import unittest, contextlib, os
from unittest.mock import patch,Mock
from types import SimpleNamespace
import test_shelf as fixtures
import test_lane95 as lane
import shelf, views96, engine, inventory, layout, start, dashboard

class TestCollection(unittest.TestCase):
    def setUp(self):
        self.fix=f=fixtures.ShelfTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.a=SimpleNamespace(items=f.items(),root=f.root,choices={},active_tag=None)

    def test_record_file_and_status(self):
        f=self.fix
        self.assertFalse(views96.complete(self.a))
        f.create(engine.CAT[4],checked=False)
        f.create(engine.CAT[2],done=False)
        f.create(engine.CAT[3])
        f.create(f.d)
        self.a.items=f.items()
        self.assertEqual(set(views96.complete(self.a)),{'05','04',f.tag})
        self.assertEqual(views96.complete(self.a)['05'].status,'齐全待校验')
        self.assertEqual(list(views96.complete(self.a,'1214')),[f.tag])
        self.a.items['05'].status='本地一致'
        self.assertIn('05',views96.complete(self.a))
        self.a.items['05'].status='校验异常'
        self.assertNotIn('05',views96.complete(self.a))
        self.a.items['05'].status='校验通过'
        self.a.items['05'].record=''
        self.assertNotIn('05',views96.complete(self.a))
        (f.root/self.a.items['04'].rows[0]['path']).unlink()
        self.a.items=f.items()
        self.assertNotIn('04',views96.complete(self.a))
        self.a.active_tag='05'
        self.assertNotIn('05',views96.complete(self.a))
        self.a.active_tag=None
        self.a.choices={'05':True}
        self.assertNotIn('05',views96.complete(self.a))
        self.a.root=f.root.parent
        self.assertFalse(views96.complete(self.a))

    def test_moved_edition(self):
        f=self.fix
        f.create(f.d)
        a,b=layout.LOCATIONS[f.tag]
        self.assertEqual(views96.directories(f.items()[f.tag]),[f.root/a])
        engine.store_json(f.root,layout.marker(f.tag),layout.mapping(f.tag))
        (f.root/b).parent.mkdir(parents=True,exist_ok=True)
        (f.root/a).rename(f.root/b)
        self.a.items=f.items()
        x=views96.complete(self.a)[f.tag]
        self.assertEqual(views96.directories(x),[f.root/b])
        (f.root/a).mkdir()
        with self.assertRaises(engine.Invalid):views96.directories(x)

class Tree(lane.Widget):
    def __init__(self,*a,**kw):
        super().__init__(*a,**kw)
        self.rows={}
        self.sel=()
    def selection(self):return self.sel
    def selection_set(self,k):self.sel=(k,)
    def get_children(self):return list(self.rows)
    def insert(self,*a,iid,**kw):self.rows[iid]=kw
    def delete(self,*args):
        for k in args:del self.rows[k]
        self.sel=()

def commands(widget,skip=()):
    if widget in skip:return []
    return ([widget.cget('text')] if 'command' in widget.props and widget.cget('text') else [])+sum((commands(x,skip) for x in widget.children),[])

class Ui(unittest.TestCase):
    def setUp(self):
        self.helper=h=lane.Test()
        h.setUp()
        self.addCleanup(h.doCleanups)
        self.a=h.app
        patcher=patch.object(start.ttk,'Treeview',Tree)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher=patch.object(lane.Widget,'winfo_fpixels',return_value=96,create=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_navigation(self):
        a=self.a
        self.assertEqual(set(commands(a.w,skip=(a.settings,a.body,a.activity))),{'设置','打开目录','选择保存位置','我的收藏','同步清单','检测来源','发现新模型','全部检查更新'})
        self.assertTrue({'自动查新','维护助手','离线保障中心','权重跟踪','已隐藏','已取消','刷新本地记录'} <= set(commands(a.settings)))
        self.assertNotIn("检测来源",commands(a.settings))
        self.assertFalse(hasattr(a,"protect"))
        nav=commands(a.w,skip=(a.settings,a.body,a.activity))
        self.assertEqual(nav.index('检测来源'),nav.index('发现新模型')+1)
        self.assertFalse(set(commands(a.settings)) & {'优先保存 05','管理 05','定位 05','查看隐藏 05'})
        a.settings_button.cget('command')()
        self.assertFalse(hasattr(a,'mode'))
        self.assertFalse(hasattr(a,'sourcebox'))
        with patch.object(dashboard,'Dashboard') as run:
            a.saved_button.cget('command')()
            run.assert_called_once_with(a)

    def wait(self,v):
        import time
        limit=time.monotonic()+5
        while v.running and time.monotonic()<limit:
            v.pump()
            time.sleep(.005)
        self.assertFalse(v.running)

    def test_open_then_add_and_recheck(self):
        a=self.a
        h=self.helper
        v=a.collection()
        self.wait(v)
        self.assertFalse(v.table.rows)
        self.assertEqual(v.open_btn.cget('state'),'disabled')
        v.close();h.idle()
        h.click('02');h.idle()
        v=a.collection()
        self.wait(v)
        self.assertEqual(list(v.table.rows),['02'])
        self.assertEqual(v.table.rows['02']['values'][1],'校验通过')
        self.assertEqual(h.net.call_count,1)
        v.query.set('xyzzy')
        v.fill()
        self.assertFalse(v.entries)
        v.query.set('02')
        v.fill()
        self.assertEqual(v.selected().tag,'02')
        dict(v.item_actions(v.selected()))['校验选中']()
        self.wait(v)
        v.close();h.idle()
        self.assertEqual(h.net.call_count,1)
        self.assertEqual(a.items['02'].status,'校验通过')

    def test_action_column(self):
        h=self.helper
        h.click('04');h.idle()
        v=self.a.collection()
        self.wait(v)
        v.table.identify_column=lambda _: '#6'
        v.table.identify_row=lambda _: '04'
        with patch.object(v,'check') as check,patch.object(v,'stage') as stage:
            event=SimpleNamespace(x=10,y=20)
            v.click(event)
            check.assert_called_once()
            x=v.selected()
            x.meta.update(update=dict(status='配置等变化',ids=['b'*40]),baseline=inventory.stamp(x.rows))
            v.click(event)
            stage.assert_called_once()
            v.readonly=True
            v.click(event)
            stage.assert_called_once()
        v.close();h.idle()
