"""Public data adds suggestions and pinned offers, never changes a saved plan."""
import queue
import threading
import tkinter as tk
from tkinter import messagebox
import direct101
import inventory
import public_catalog
import shelf
import tips100 as tips
from catalog_store import Store


def merge(rows, offers):
    by_tag = {r.tag:r for r in rows}
    for entry, model in offers:
        base = by_tag.get('%02d' % entry['base'])
        target = base
        if model:
            tag = model['edition']
            target = by_tag.get(tag)
            if not target and base and base.d.get('checked',{}).get('rev') == entry['commit']:
                target = base
            if not target and base and base.x and base.x.rows:
                if inventory.revisions(base.x.d, base.x.rows) == [entry['commit']]:
                    target = base
            if not target:
                target = shelf.Row(tag, model, offered=True)
                rows.append(target)
                if base:
                    base.linked = tag
        if target:
            target.public = entry
            target.d = dict(target.d, p=entry['priority'])
    return rows


class Catalog:
    def __init__(self, app, home):
        self.a, self.home = app, home
        self.pending = queue.Queue()
        self.offers = []
        self.feed = self.store = None
        self.running = False
        self.bind()

    def bind(self):
        a = self.a
        self.store = direct101.PUBLIC = None
        self.offers = []
        self.feed = None
        if self.home and a.updates.repo:
            self.store = direct101.PUBLIC = Store(self.home, a.updates.repo)
            a.w.after(650, lambda: self.sync(False))
        if hasattr(a, 'rows'):
            a.reset_sources()
            a.rebuild()

    def sync(self, manual=True):
        a, store = self.a, self.store
        if self.running or a.closing:
            return
        if not store:
            if manual:
                messagebox.showinfo('同步清单', '当前使用内置清单。此包没有绑定发布仓库。\n正式版会自动连接发布仓库。自行维护时可在「设置 → 软件更新 → 设置发布仓库」指定可信仓库。', parent=a.w)
            return
        auto, direct = a.updates.catalog_auto.get(), a.direct
        self.running = True
        a.sync_button.config(text='同步中…', state='disabled')
        from monitor import awake_task
        @awake_task
        def worker():
            data, error = None, ''
            try:
                data = store.load()
                if manual or (auto and store.due()):
                    data = store.sync(direct)
            except Exception as exc:
                error = str(exc)[:140] or '无法取得有效清单'
            self.pending.put((store, data, error, manual))
        threading.Thread(target=worker, daemon=True).start()
        a.w.after(100, self.poll)

    def poll(self):
        a = self.a
        if a.closing:
            return
        if self.pending.empty() or a.busy is not None or a.scanning or a.audit_running or a.confirming_close:
            a.w.after(450, self.poll)
            return
        store, data, error, manual = self.pending.get_nowait()
        self.running = False
        a.sync_button.config(text='同步清单', state='normal')
        if store is not self.store:
            self.sync(False)
            return
        changed = data and data != self.feed
        if changed:
            self.offers = [(x, public_catalog.plan(x) if 'repo' in x else None) for x in data['entries']]
            self.feed = data
            pos = a.cv.yview()[0]
            a.reset_sources()
            a.rebuild()
            a.cv.yview_moveto(pos)
        desc = '内置清单' if not self.feed else '清单 r%d · %s · %d 条推荐'%(self.feed['revision'],self.feed['updated'],len(self.offers))
        if error:
            desc = '同步失败，保留' + desc + '。' + error
        elif self.offers:
            desc += '。在第二栏筛选「清单推荐」查看。'
        tips.note(a.sync_button, tips.HINTS['同步清单']+'\n'+desc)
        if manual or error or (changed and not a.lane.jobs):
            a.route.config(text=desc, fg='#98500f' if error else '#087161')

    def details(self, r):
        a = self.a
        link = next((v for v in a.rows if v.tag == r.linked), None) if r.linked else None
        target = link or r
        x = target.public
        if not x:
            return
        win = tk.Toplevel(a.w)
        win.title('公共收藏建议')
        win.transient(a.w)
        win.configure(bg='white')
        def line(text, strong=False):
            tk.Label(win,text=text,bg='white',fg='#087161' if strong else '#17363b',
                     anchor='w',justify='left',wraplength=490,font=('Microsoft YaHei UI',11,'bold' if strong else 'normal')).pack(fill='x',padx=18,pady=6)
        line(target.name, True)
        line('%s   ·   %s   ·   公共清单 r%d'%(x['priority'],self.feed['updated'],self.feed['revision']))
        line(x['advice'])
        if 'repo' in x:
            line(x['repo']+'\n'+x['commit'])
        if target.offered:
            line('约 '+target.d['size']+' GB  ·  '+a.routing+'\n单独保存到 Versions，保留原有文件。来源以实际匹配为准。')
        else:
            line('仅供参考。不会自动下载或替换本地模型。')
        bar=tk.Frame(win,bg='white')
        bar.pack(fill='x',padx=14,pady=12)
        def analyze():
            win.destroy()
            if a.root is None and not a.choose():return
            from assistant_ui import Assistant
            ui=Assistant(a)
            # Only structured identifiers, never pass remote prose as instructions.
            ui.question.set('结合当前收藏、可用空间和同类模型，评估是否值得另存或暂缓。对象 '+target.name+
                ('，约 '+target.d['size']+' GB' if target.offered else '')+'。说明依据和待核实项。')
            ui.book.select(1)
        def go():
            win.destroy()
            if not any(v is target for v in a.rows) or not target.offered or a.scanning or a.lane.position(target.tag):
                return messagebox.showinfo('清单已刷新','请重新查看当前项目。',parent=a.w)
            if a.root is None:
                a.choose()
                return
            a.begin(target.d['id']-1,target.d)
        def original():
            win.destroy()
            a.describe(r, original=True)
        if target.offered:
            if a.root is None:
                a.button(bar,'选择保存位置',go).pack(side='right',padx=4)
            else:
                a.button(bar,'确认另存',go).pack(side='right',padx=4)
        if not r.offered:
            a.button(bar,'原项目详情',original,False).pack(side='left',padx=4)
        a.button(bar,'问本机 Codex',analyze,False).pack(side='left',padx=4)
        a.button(bar,'关闭',win.destroy,False).pack(side='right',padx=4)
        win.grab_set()
