"""Offline fixtures. Do not contact real services in tests."""
import hashlib,json,threading,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, ProxyHandler
from urllib.error import URLError
from check51 import Response
import direct101 as d,engine as e,sources91 as routes,inventory as inv
from tools.make_index import collect

class Direct(unittest.TestCase):
 def setUp(self):
    self.ev=threading.Event()
    tmp=tempfile.TemporaryDirectory()
    self.addCleanup(tmp.cleanup)
    self.root=Path(tmp.name)
    self.data=b'hello weights'
    self.sha=hashlib.sha256(self.data).hexdigest()
    self.ms={}
    self.urls=[]
    self.other=[]
    self.item=e.CAT[3]
    self.spec=self.item['repos'][0]
    self.single=dict(e.CAT[0],files=[[*e.CAT[0]['files'][0][:2],self.sha]])
    def native(url,n=0,**kw):
        self.urls.append(url)
        self.assertTrue(url.startswith(e.MS),url)
        if '/repo/files?' in url:
            payload=[dict(Path=k,Size=v[0],Sha256=v[1]) for k,v in self.ms.items()]
            return Response(json.dumps({'Data':{'Files':payload}}).encode())
        return Response(self.data,n)
    def direct(url,n=0,probe=False):
        self.other.append(url)
        self.assertIn(e.urlsplit(url).hostname,('github.com','hf-mirror.com'))
        return Response(self.data,n,probe)
    self.idx=self.root/'release-index.json'
    for obj,name,kw in [(d,'INDEX',dict(new=self.idx)),(e,'request',dict(side_effect=native)),(e,'direct_request',dict(side_effect=direct)),(e,'MS_DELAYS',dict(new=()))]:
        p=patch.object(obj,name,**kw);p.start();self.addCleanup(p.stop)
 def execute(self,item):
    e.run(self.root,item,'',self.ev,lambda *args:None,'direct',preflight=lambda *args:True,on_source=lambda *args:'pause')
    return json.loads(next((self.root/'_archive_records').glob('*.json')).read_text())
 def state(self):
    self.ms['model.safetensors']=(len(self.data),self.sha)
 def publish(self):
    def fetch(repo,rev,folder):
        return [e.File(folder+'/model.safetensors',d.HF+repo+'/resolve/'+rev+'/model.safetensors',len(self.data),self.sha)]
    data=collect([self.item],fetch)
    self.idx.write_text(json.dumps(data))
    return data
 def test_badges(self):
    labels=routes.Counter(map(d.badge,e.CAT))
    self.assertEqual(labels['需发布索引'],25)
    self.assertEqual(labels['魔搭快照待核'],9)
    self.assertEqual(labels['魔搭 / 镜像待核'],3)
    self.assertEqual(labels['GitHub 直连'],2)
    self.assertEqual(labels['跟踪首发'],0)
 def test_ms_only(self):
    self.state()
    self.assertEqual(d.scan(self.item,self.ev).label,'魔搭快照')
    result=self.execute(self.item)[0]
    self.assertEqual((result['source'],result['verification']),('魔搭','仅魔搭清单'))
    self.assertFalse(self.other)
 def test_pinned_ms(self):
    self.state();self.publish()
    r=self.execute(self.item)[0]
    self.assertEqual(r['source'],'魔搭')
    self.assertEqual(r['url'].split('/')[-2],self.spec[1])
    self.assertFalse(self.other)
 def test_mirror_and_record(self):
    self.publish()
    self.assertIn('待核',d.scan(self.item,self.ev).label)
    self.assertFalse(self.other)
    result=self.execute(self.item)
    self.assertEqual(result[0]['source'],'HF-Mirror')
    self.assertTrue(result[0]['download_url'].startswith('https://hf-mirror.com/'))
    self.assertEqual(inv.revisions(self.item,result),[self.spec[1]])
    self.assertEqual(routes.describe(routes.Counter({'HF-Mirror':1})),'HF-Mirror')
 def test_single_match(self):
    self.ms['Qwen3-4B-Q4_K_M.gguf']=(len(self.data),self.sha)
    self.assertEqual(self.execute(self.single)[0]['source'],'魔搭')
    self.assertFalse(self.other)
 def test_single_mirror(self):
    self.assertEqual(self.execute(self.single)[0]['source'],'HF-Mirror')
 def test_github(self):
    r=self.execute(e.CAT[18])
    self.assertEqual([f['source'] for f in r],['GitHub','GitHub'])
    self.assertFalse(self.urls)
    self.assertTrue(all(url.startswith('https://github.com/') for url in self.other))
 def test_unknown_index(self):
    with patch.object(e,'request',side_effect=URLError('timeout')):
        with self.assertRaises(e.Stopped):self.execute(self.single)
    self.assertFalse(self.other)
 def test_untrusted_data(self):
    self.single['files'][0][-1]='a'*64
    with self.assertRaises(e.HashMismatch):self.execute(self.single)
    self.assertFalse((self.root/self.single['files'][0][0]).exists())
 def test_no_hf_for_community(self):
    with self.assertRaisesRegex(e.Invalid,'原仓库'):self.execute(e.CAT[27])
    self.assertFalse(self.urls or self.other)
 def test_index_revision(self):
    data=self.publish()
    data['repos'][self.spec[0]]['commit']='0'*40
    self.idx.write_text(json.dumps(data))
    self.assertFalse(d.index(self.spec))
 def test_missing_shards(self):
    self.state()
    with self.assertRaises(e.Invalid):self.execute(e.CAT[1])
 def test_metadata_only(self):
    results={}
    routes.batch({'01':self.single,'04':self.item,'09':e.CAT[8],'39':e.CAT[38]},self.ev,lambda k,v:results.update({k:v}),direct=True)
    self.assertEqual(len(results),4)
    self.assertFalse(self.other)
    self.assertTrue(all('/repo/files?' in url for url in self.urls))
    self.assertFalse(any(self.root.iterdir()))
 def test_block_hf_redirect(self):
    with self.assertRaises(e.Invalid):e.DirectRedirect().redirect_request(Request('https://hf-mirror.com/a'),None,302,'',{},'https://huggingface.co/a')
 def test_metadata_is_not_a_model(self):
    self.ms['README.md']=(100,self.sha)
    with self.assertRaises(e.Invalid):self.execute(self.item)
 def test_interrupted_ms(self):
    self.state()
    with patch.object(e,'download',side_effect=URLError('down')),self.assertRaises(e.Stopped):
        self.execute(self.item)
    self.assertFalse(self.other)

class Network(unittest.TestCase):
 def test_hosts_and_proxy(self):
    with patch.object(e,'build_opener') as op:
        for url in ['https://github.com/org/repo','https://hf-mirror.com/org/name']:
            e.direct_request(url,12)
            self.assertIsInstance(op.call_args.args[0],ProxyHandler)
            self.assertEqual(op.call_args.args[0].proxies,{})
            self.assertEqual(op.return_value.open.call_args.args[0].get_header('Range'),'bytes=12-')
        for url in ['https://huggingface.co/a','http://github.com/a','https://example.org/a']:
            with self.assertRaises(e.Invalid):e.direct_request(url)
