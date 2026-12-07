from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from repo_rag import find,index,safe_relative
from mcp_rag import handle

class RepoTest(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.home=Path(self.temp.name)
        self.repo=self.home/'repo';self.repo.mkdir()
        self.f=self.repo/'combat.gd'
        self.f.write_text('const THRUST_IMPACT_FRAME = 11\n'+('var alpha = 21\n'*180),encoding='utf-8')
        (self.repo/'env.js').write_text('const EVASION_TEST_secret = "no"\n',encoding='utf-8')
        (self.repo/'leak.py').write_text('api_key = "example-secretnotreal-1232"\nSWORD_MAP_KEY=0',encoding='utf-8')
        self.db=self.home/'repo.sqlite'
        out=index(self.db,self.repo,True)
        self.assertEqual(out['arquivos'],1)
    def test_symbol_hits(self):
        found=find(self.db,'THRUST_IMPACT_FRAME',500)
        self.assertIn('1: const THRUST_IMPACT_FRAME = 11',found)
        self.assertIn('combat.gd:1-',found)
        self.assertLessEqual(len(found),500)
    def test_missing_symbol_no_false_match(self):
        self.assertIn('exato não encontrado',find(self.db,'THRUST_IMPACT_FRAMES_OTHER'))
    def test_stale_excluded(self):
        self.f.write_text('const THRUST_IMPACT_FRAME = 211\n',encoding='utf-8')
        found=find(self.db,'THRUST_IMPACT_FRAME')
        self.assertNotIn('const THRUST_IMPACT_FRAME',found)
        self.assertIn('alterado',found)
    def test_scope(self):
        self.assertIsNone(safe_relative(self.repo,'../external.py'))
        self.assertNotIn('SWORD_MAP_KEY=0',find(self.db,'SWORD_MAP_KEY'))
    def test_mcp(self):
        env={'jsonrpc':'2.0','id':1}
        self.assertEqual(handle({**env,'method':'tools/list'},self.db,500)['result']['tools'][0]['name'],'buscar')
        r=handle({**env,'method':'tools/call','params':{'name':'buscar','arguments':{'query':'THRUST_IMPACT_FRAME'}}},self.db,500)
        self.assertIn('= 11',r['result']['content'][0]['text'])
        bad=handle({**env,'method':'tools/call','params':{'name':'buscar','arguments':{'query':'THRUST_IMPACT_FRAME','db':'fake'}}},self.db,500)
        self.assertIn('error',bad)

if __name__=='__main__':unittest.main(verbosity=2)
