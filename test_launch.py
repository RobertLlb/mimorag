import io
import os
from contextlib import redirect_stderr
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import shutil
from launch import check_key_plan, cleanup_session, cli

class LauncherTest(unittest.TestCase):
    def test_sorted_endpoint_keys(self):
        check_key_plan('tp-fixture','token-sgp')
        check_key_plan('ttp-fixture','token-ams')
        check_key_plan('sk-fixture','api')
        with self.assertRaises(ValueError):check_key_plan('tp-fixture','api')
        with self.assertRaises(ValueError):check_key_plan('sk-fixture','token-cn')

    def test_temporary_sqlite_lock_retries(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/'session';p.mkdir()
            (p/'repo.sqlite').touch()
            config=p/'mimorag.json';config.write_text('{}')
            old=shutil.rmtree
            calls=[]
            def sim(folder):
                self.assertFalse(config.exists())
                calls.append(folder)
                if len(calls)<3:
                    raise PermissionError(32,'WinError 32 simulado',str(p/'repo.sqlite'))
                old(folder)
            with patch('launch.shutil.rmtree',side_effect=sim),patch('launch.time.sleep'):
                self.assertTrue(cleanup_session(p))
            self.assertEqual(len(calls),3)
            self.assertFalse(p.exists())

    def test_persistent_lock_warns_but_preserves_exit_code(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/'session';p.mkdir()
            out=io.StringIO()
            class StubProxy:
                def __init__(self,*_):pass
                def __enter__(self):return self
                def __exit__(self,*_):pass
                def serve_forever(self):pass
                def shutdown(self):pass
            def check_args(args,env):
                self.assertEqual(args[-2:],['-s','ses_fixture'])
                self.assertNotIn('MIMO_API_KEY',env)
                return 0
            args=['launch.py','start','--model','mimo-v2.6-pro','--session','ses_fixture']
            with patch.dict(os.environ,{'MIMO_API_KEY':'fixture-key'},clear=False), patch('sys.argv',args), \
                patch('launch.shutil.which',return_value='mimo'),patch('launch.Proxy',StubProxy), \
                patch('launch.tempfile.mkdtemp',return_value=str(p)), \
                patch('launch.subprocess.call',side_effect=check_args), \
                patch('launch.shutil.rmtree',side_effect=PermissionError(32,'WinError 32 simulado')), \
                patch('launch.time.sleep'), redirect_stderr(out):
                self.assertEqual(cli(),0)
            self.assertIn('arquivo temporário',out.getvalue())
            self.assertFalse((p/'mimorag.json').exists())

if __name__=='__main__':unittest.main(verbosity=2)
