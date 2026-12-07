import os, sqlite3, tempfile, unittest
from pathlib import Path
from context import compact, extract
from bench import fixture, project_text
from rag import rebuild, search

class ContextTest(unittest.TestCase):
    def test_small_live_fixture_can_shrink(self):
        original=fixture('mimo',short=True)
        p,count=compact(original)
        self.assertEqual(count,1)
        self.assertIn('THRUST_IMPACT_FRAME = 11',p['messages'][3]['content'])
    def test_nontext_protected(self):
        p=fixture('mimo')
        p['messages'][3]['content']=[{'type':'text','text':p['messages'][3]['content']},{'type':'image_url','image_url':{'url':'data:image/...'}}]
        self.assertIs(compact(p)[0],p)
    def test_cache_control(self):
        p=fixture('mimo');p['messages'][3]['cache_control']={'type':'ephemeral'}
        self.assertIs(compact(p)[0],p)
    def test_last_parallel_batch_untouched(self):
        p=fixture('mimo')
        del p['messages'][4:]
        self.assertEqual(compact(p)[1],0)
    def test_json_and_diff_untouched(self):
        for data in ('{\n'+project_text('XZYTest','11'),'diff --git a/x b/x\n'+project_text('XZYTest','11')):
            self.assertIsNone(extract(data,'XZYTest',3600,3000))
    def test_output_preserves_source_and_order(self):
        p=fixture('mimo');q,count=compact(p)
        self.assertEqual(p['messages'][:3],q['messages'][:3])
        self.assertEqual(p['messages'][4:],q['messages'][4:])
        self.assertIn('<path>params.txt</path>',q['messages'][3]['content'])
        self.assertIn('</content>',q['messages'][3]['content'])

class RagTest(unittest.TestCase):
    def test_explicit_repo_index_and_exclusions(self):
        with tempfile.TemporaryDirectory() as root:
            home=Path(root);repo=home/'repo';repo.mkdir()
            (repo/'source.gd').write_text('const spear_speed = 24\n',encoding='utf-8')
            (repo/'.env').write_text('SecretSpearsArt=60',encoding='utf-8')
            (repo/'secrets').mkdir()
            (repo/'secrets'/'key.py').write_text('SecretSpearsArt=60',encoding='utf-8')
            (repo/'sensitive.py').write_text('api_key = "fakeverylongpotentialcredential"\nSpearsLeak=100',encoding='utf-8')
            db=home/'index.sqlite'
            stats=rebuild(db,repo,True)
            self.assertEqual(stats['arquivos'],1)
            res=search(db,'spear_speed',3)
            self.assertEqual(res[0]['arquivo'],'source.gd')
            self.assertEqual(res[0]['linha_inicial'],1)
            self.assertEqual(search(db,'SecretSpearsArt SpearsLeak',3),[])
if __name__=='__main__':
    unittest.main(verbosity=2)
