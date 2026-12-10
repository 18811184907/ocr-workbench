"""qa/classify/bench.py：指标计算与模拟模式端到端评测。"""
import importlib.util
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from server.config import load_config
from server.db import Database
from server.categories import Categories
from server.runtime_settings import RuntimeSettings
from test_backend import PNG

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('classify_bench', ROOT / 'qa' / 'classify' / 'bench.py')
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


def cand(name, p):
    return [dict(category=name, p=p, reason='r')]


class SummarizeTest(unittest.TestCase):
    def test_metrics_threshold_boundary_and_separation(self):
        results = [dict(truth='A', candidates=cand('A', .8), ms=10),
                   dict(truth='A', candidates=cand('B', .79), ms=20),
                   dict(truth='B', candidates=cand('B', .95), ms=30),
                   dict(truth='B', candidates=[], ms=40, error='JSON 无效')]
        m = bench.summarize(results, 80)
        self.assertEqual((m['total'], m['auto'], m['failed']), (4, 2, 1))
        self.assertEqual(m['accuracy'], .5)
        self.assertEqual(m['auto_accuracy'], 1)
        self.assertEqual(m['ask_rate'], .5)
        self.assertAlmostEqual(m['separation'], (.8 + .95) / 2 - .79)
        self.assertEqual(m['confusion'][('A', 'B')], 1)
        self.assertEqual(m['confusion'][('B', '（失败）')], 1)
        self.assertEqual(m['mean_ms'], 25)
        notes = bench.verdict(m)
        self.assertTrue(any('不足 10 份' in n for n in notes))
        self.assertTrue(any('超过三成' in n for n in notes))

    def test_verdict_flags_overconfident_scores(self):
        results = [dict(truth='A', candidates=cand('B', .9), ms=1)] + \
                  [dict(truth='A', candidates=cand('A', .9), ms=1) for _ in range(10)]
        m = bench.summarize(results, 80)
        notes = bench.verdict(m)
        self.assertTrue(any('低于 95%' in n for n in notes))
        self.assertTrue(any('区分度不足' in n for n in notes))
        self.assertIn('| A | 11 | 10 |', bench.report(m, 'mock'))


class MockRunTest(unittest.TestCase):
    def test_end_to_end_mock_run_is_read_only(self):
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder) / 'data'
            config_path = Path(folder) / 'config.json'
            config_path.write_text(json.dumps({'data_dir': str(data), 'mock': True}), encoding='utf-8')
            base = load_config(str(config_path), environ={})
            db = Database.from_config(base)
            try:
                categories = Categories(RuntimeSettings(db, base))
                categories.save({'name': '对公开户', 'description': '开户申请书'})
                categories.save({'name': '合同', 'description': '借款合同'})
                count = db.one('SELECT COUNT(*) AS n FROM audit_log')['n']
            finally:
                db.close()
            samples = Path(folder) / 'samples'
            for truth, name in [('对公开户', '对公开户-1.png'), ('对公开户', 'cls-ask-2.png'),
                                ('合同', '合同-3.png'), ('合同', 'cls-fail-4.png')]:
                (samples / truth).mkdir(parents=True, exist_ok=True)
                (samples / truth / name).write_bytes(PNG)
            out = Path(folder) / 'out' / 'report.md'
            with redirect_stdout(io.StringIO()):
                self.assertEqual(bench.main(['--samples', str(samples), '--config', str(config_path),
                                             '--out', str(out)]), 0)
            text = out.read_text(encoding='utf-8')
            self.assertIn('样本 4 份', text)
            self.assertIn('| 自动路由份数（概率达到阈值） | 2 |', text)
            self.assertIn('| 分类失败份数 | 1 |', text)
            db = Database.from_config(base)
            try:
                self.assertEqual(db.one('SELECT COUNT(*) AS n FROM audit_log')['n'], count)
                self.assertEqual(db.one('SELECT COUNT(*) AS n FROM documents')['n'], 0)
            finally:
                db.close()
            with tempfile.TemporaryDirectory() as empty_samples:
                bad = Path(empty_samples) / '不存在的类'
                bad.mkdir()
                (bad / 'x.png').write_bytes(PNG)
                with self.assertRaises(SystemExit):
                    bench.main(['--samples', empty_samples, '--config', str(config_path)])


if __name__ == '__main__':
    unittest.main()
