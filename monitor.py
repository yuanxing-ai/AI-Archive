"""Task-scoped Windows idle prevention, time-based download metrics."""
from collections import deque
from contextlib import contextmanager
from threading import Lock
import os,time,ctypes
CONTINUOUS=0x80000000
SYSTEM_REQUIRED=1

def set_power(flags):
    if os.name!='nt':return False
    api=ctypes.WinDLL('kernel32',use_last_error=True).SetThreadExecutionState
    api.argtypes=[ctypes.c_uint32]
    api.restype=ctypes.c_uint32
    return bool(api(flags))

@contextmanager
def keep_awake(enabled,notify,api=set_power):
    # Both Windows calls must run in the same worker thread. Do not hold the screen on.
    held=False
    try:
        if enabled:
            try:held=bool(api(CONTINUOUS|SYSTEM_REQUIRED))
            except (OSError,AttributeError):pass
        notify('已请求防睡眠' if held else '防睡眠请求失败' if enabled else '防睡眠已关闭')
        yield
    finally:
        if held:
            try:ok=api(CONTINUOUS)
            except (OSError,AttributeError):ok=False
            notify('已恢复电源策略' if ok else '防睡眠释放失败')

def awake_task(fn):
    # ContextDecorator acquires and releases on the worker, including error paths.
    return keep_awake(True,lambda _:None)(fn)

def rate_text(speed):
    if speed<1:return '0 B/s'
    if speed<1000:return '%d B/s'%speed
    if speed<1e6:return '%.1f KB/s'%(speed/1000)
    return '%.2f MB/s'%(speed/1e6)
def duration(sec):
    if sec is None:return '估算中'
    sec=max(0,round(sec))
    h,rem=divmod(sec,3600);m,s=divmod(rem,60)
    return ('%d 天 %d 小时'%(h//24,h%24) if h>=24 else '%d 时 %02d 分'%(h,m) if h else '%d 分 %02d 秒'%(m,s) if m else '%d 秒'%s)
def size_text(n):
    if n>=1e9:return '%.2f GB'%(n/1e9)
    if n>=1e6:return '%.1f MB'%(n/1e6)
    if n>=1000:return '%.1f KB'%(n/1e3)
    return '%d B'%n

class Meter:
    """Count response bytes, never file hashes, seek positions, or previously stored data."""
    def __init__(self,clock=time.monotonic):
        self.lock=Lock();self.clock=clock;self.start=None
        self.parts=deque();self.downloaded=0;self.last=None;self.active=False
        self.left=None;self.total=None;self.origin='准备';self.source='';self.prior=0
        self.last_avg=0;self.end=None;self.by_source={}
    def budget(self,total,remaining):
        with self.lock:
            self.left=remaining;self.total=total;self.prior=total-remaining
    def phase(self,label,source=''):
        with self.lock:
            self.origin=label;self.source=source
            if label=='下载' and not self.active:
                t=self.clock()
                if self.start is None:self.start=t
                self.parts.clear();self.parts.append((t,self.downloaded))
                self.last=None
            self.active=label=='下载'
    def add(self,delta,stored=True):
        with self.lock:
            t=self.clock();self.last=t;self.downloaded+=delta
            if self.source:
                self.by_source[self.source]=self.by_source.get(self.source,0)+delta
            if stored and self.left is not None:self.left=max(0,self.left-delta)
            if not self.parts or t-self.parts[-1][0]>=.12:
                self.parts.append((t,self.downloaded))
            while len(self.parts)>1 and self.parts[1][0]<=t-5:self.parts.popleft()
    def restore(self,delta):
        with self.lock:
            if self.left is not None:self.left=min(self.total,self.left+delta)
    def finish(self,phase):
        with self.lock:
            self.end=self.clock();self.origin=phase;self.active=False;self.source=''
    def snapshot(self):
        with self.lock:
            now=self.clock() if self.end is None else self.end
            rate=0;avg=0;eta=None;status=self.origin
            if self.start is not None and now>self.start:
                avg=self.downloaded/max(.25,now-self.start)
            if self.active and self.parts:
                before,count=self.parts[0]
                if self.last is not None and now-self.last<5:
                    rate=(self.downloaded-count)/max(.25,now-before)
                if now-(self.last if self.last is not None else before)>=5:status='等待数据'
                if self.left and avg and rate and now-self.start>=3:eta=self.left/avg
            return dict(by_source=dict(self.by_source),rate=rate,avg=avg,eta=eta,left=self.left,total=self.total,n=self.downloaded,phase=status,source=self.source,prior=self.prior)
