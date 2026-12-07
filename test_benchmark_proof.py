"""No tests make real upstream requests; the actual HTTP wiring is exercised locally."""
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import benchmark_proof as proof


class BenchmarkProofTest(unittest.TestCase):
    def test_local_cli_and_privacy(self):
        stdout = io.StringIO()
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / 'proof.json'
            with patch.dict(os.environ, {'MIMO_API_KEY':'sensitive-never-forward-in-standalone-mode'}), contextlib.redirect_stdout(stdout):
                rc = proof.main(['--output', str(dest)])
            self.assertEqual(rc, 0)
            report = json.loads(stdout.getvalue())
            self.assertEqual(report, json.loads(dest.read_text(encoding='utf-8')))
            self.assertEqual(report['origem'], 'simulacao_local_nao_xiaomi')
            self.assertIn('não são tokens do Xiaomi', report['medida'])
            self.assertEqual(report['chamadas_planejadas'], 18)
            self.assertTrue(report['respostas_preservadas'])
            self.assertFalse(report['prova_real_xiaomi'])
            for mode in proof.MODES:
                self.assertEqual(report['cenarios'][mode]['respostas_exatas'], 6)
                self.assertEqual(report['cenarios'][mode]['somas']['cached_input_tokens'], 48)
                self.assertGreater(report['cenarios'][mode]['somas']['total_tokens'],
                                   report['cenarios'][mode]['somas']['prompt_tokens'])
            self.assertGreater(report['reducao_pct']['prompt_tokens']['rag_vs_direto'], 0)
            self.assertGreater(report['reducao_pct']['prompt_tokens']['rag_vs_proxy'], 0)
            for secret in (folder, 'sensitive-never-forward', 'params.txt', 'params0.ts', 'Qual o valor',
                           'THRUST_IMPACT_FRAME', 'call_historico', 'fixture-mimo'):
                self.assertNotIn(secret, stdout.getvalue())

    def test_paid_flags_and_credential_required_before_wiring(self):
        for env, args in (
            ({'MIMO_API_KEY':'fake-private-test-key'}, ['--live','--model','test']),
            ({}, ['--live','--confirm-paid','--model','test']),
            ({'MIMO_API_KEY':'bad\nkey'}, ['--live','--confirm-paid','--model','test']),
            ({'MIMO_API_KEY':'fake-private-test-key'}, ['--live','--confirm-paid']),
            ({}, ['--confirm-paid']),
        ):
            stderr = io.StringIO()
            with patch.dict(os.environ, env, clear=True), patch.object(proof, 'measure') as measure, contextlib.redirect_stderr(stderr):
                with self.assertRaises(SystemExit) as exc:
                    proof.main(args)
                self.assertEqual(exc.exception.code, 2)
                measure.assert_not_called()
            self.assertNotIn('fake-private-test-key',stderr.getvalue())

    def test_existing_output_stops_before_wiring(self):
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / 'existing.json'
            dest.write_text('untouched', encoding='utf-8')
            with patch.object(proof,'measure') as measure, contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    proof.main(['--output', str(dest)])
                measure.assert_not_called()
            self.assertEqual(dest.read_text(encoding='utf-8'), 'untouched')

    def test_counterbalance(self):
        self.assertEqual(len(set(proof.SCHEDULE)), 6)
        for idx in range(3):
            for mode in proof.MODES:
                self.assertEqual(sum(row[idx] == mode for row in proof.SCHEDULE), 2)

    def test_lost_or_verbose_exact_answer_disables_claim(self):
        mocked = {mode:[] for mode in proof.MODES}
        for i, mode in enumerate(proof.MODES):
            mocked[mode] = [{'exact':True,'tokens':proof.usage({'usage':{'prompt_tokens':30-i}})} for _ in proof.CASES]
        mocked['proxy'][-1]['exact']=False
        r = proof.summarize(mocked, False)
        self.assertFalse(r['respostas_preservadas'])
        self.assertFalse(r['economia_de_prompt_demonstrada'])
        self.assertIsNone(r['reducao_pct']['prompt_tokens']['rag_vs_proxy'])
        self.assertFalse(proof.exact({'choices':[{'message':{'content':'11 porque sim'}}]}, '11'))
        self.assertFalse(proof.exact({'choices':[{'finish_reason':'length','message':{'content':'11'}}]}, '11'))
        self.assertTrue(proof.exact({'choices':[{'finish_reason':'stop','message':{'content':' 11\n'}}]}, '11'))

    def test_provider_count_shape(self):
        def fields(**u):return proof.usage({'usage':u})
        self.assertIsNone(fields(prompt_tokens=True)['prompt_tokens'])
        self.assertIsNone(fields(prompt_tokens=100)['cached_input_tokens'])
        self.assertEqual(fields(prompt_tokens=100,prompt_tokens_details={'cached_tokens':0})['cached_input_tokens'], 0)
        self.assertEqual(fields(prompt_tokens=100,prompt_cache_hit_tokens=35,prompt_cache_miss_tokens=65)['uncached_input_tokens'], 65)
        self.assertIsNone(fields(prompt_tokens=100,prompt_cache_hit_tokens=35,cached_tokens=90)['cached_input_tokens'])
        self.assertIsNone(fields(prompt_tokens=100,prompt_cache_hit_tokens=101)['uncached_input_tokens'])
        self.assertIsNone(fields(prompt_tokens=100,prompt_cache_hit_tokens=40,prompt_cache_miss_tokens=45)['uncached_input_tokens'])


if __name__ == '__main__':
    unittest.main()
