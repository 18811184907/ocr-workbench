"""Behavior tests use generated documents and fake transports only."""
import contextlib
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from PIL import Image

from qa.bench import bench


class BenchTests(unittest.TestCase):
    def test_reference_aliases_and_page_references(self):
        text = ('## 01-a.png\n```text\n甲乙\n```\n'
                '## 02-b.png\n```text\n丙丁\n```\n'
                '## 03-c.jpg\n```text\n同 01\n```\n'
                '## 04-d.pdf\n```text\n第 1 页同 01，第 2 页同 02\n```\n')
        refs = bench.parse_reference(text)
        self.assertEqual(refs['03-c.jpg'], ['甲乙'])
        self.assertEqual(refs['04-d.pdf'], ['甲乙', '丙丁'])
        for invalid in ('## 01-a.png\n```text\n同 99\n```',
                        '## 01-a.png\n```text\n同 01\n```',
                        '## 01-a.pdf\n```text\n第 2 页同 02\n```\n'
                        '## 02-b.png\n```text\n甲\n```'):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                bench.parse_reference(invalid)

    def test_accuracy_identity_deletion_tables_and_repeated_text(self):
        self.assertEqual(bench.accuracy('甲乙 丙丁', '甲乙\n丙丁')['ratio'], 1.0)
        self.assertEqual(bench.accuracy('甲乙丙丁戊己', '甲乙戊己')['omission_rate'], 2 / 6)
        self.assertEqual(bench.accuracy('|甲|乙|\n|---|---|', '甲乙')['ratio'], 1.0)
        self.assertEqual(bench.accuracy('甲' * 300, '甲' * 240)['omission_rate'], .2)
        self.assertEqual(bench.accuracy('', '')['ratio'], 1.0)
        self.assertEqual(bench.accuracy('甲', '')['omission_rate'], 1.0)

    def test_image_dimensions_formats_alpha_and_orientation(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'a.png'
            Image.new('RGBA', (401, 201), (0, 0, 0, 0)).save(path)
            page = bench.preprocess(path, 500)[0]
            self.assertEqual((page.width, page.height, page.mime), (401, 201, 'image/png'))
            with Image.open(io.BytesIO(page.data)) as image:
                self.assertEqual(image.convert('RGB').getpixel((0, 0)), (255, 255, 255))
            page = bench.preprocess(path, 200)[0]
            self.assertEqual((page.width, page.height, page.mime), (200, 100, 'image/jpeg'))
            path = Path(folder) / 'b.jpg'
            exif = Image.Exif()
            exif[274] = 6
            Image.new('RGB', (80, 40)).save(path, exif=exif)
            page = bench.preprocess(path, 100)[0]
            self.assertEqual((page.width, page.height, page.mime), (40, 80, 'image/jpeg'))

    def test_pdf_dimensions_and_page_count(self):
        import fitz
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'a.pdf'
            with fitz.open() as document:
                document.new_page(width=300, height=500)
                document.new_page(width=500, height=300)
                document.save(path)
            pages = bench.preprocess(path, 100, 200)
            self.assertEqual([(p.width, p.height, p.mime) for p in pages],
                             [(120, 200, 'image/jpeg'), (200, 120, 'image/jpeg')])

    def fixture(self, root):
        Image.new('RGB', (80, 40), 'white').save(root / '01-a.png')
        (root / '00-原文对照.md').write_text('## 01-a.png\n```text\n甲乙\n```', encoding='utf-8')
        db = root / 'ocr.db'
        with contextlib.closing(sqlite3.connect(db)) as conn, conn:
            conn.execute('CREATE TABLE model_profiles (id INTEGER PRIMARY KEY, protocol TEXT, '
                         'base_url TEXT, model TEXT, api_key TEXT, prompt TEXT, max_tokens INTEGER, '
                         'temperature REAL, extra_headers_json TEXT, extra_body_json TEXT)')
            conn.execute('INSERT INTO model_profiles VALUES (1,?,?,?,?,?,?,?,?,?)',
                         ('openai', 'https://invalid.example/v1', 'fake', 'FAKE-SECRET-123',
                          'recognize', 1024, 0, '{"X-Test":"header-secret"}', '{"seed":1}'))
        return ['--input-dir', str(root), '--profile-db', str(db), '--profile-id', '1',
                '--concurrency', '2,4', '--long-edge', '100', '--pause', '0',
                '--output-dir', str(root / 'results')]

    def test_fake_transport_reports_without_secrets_and_applies_tidy(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            args = self.fixture(root)
            calls = []

            def fake(data, size, config):
                calls.append(data)
                self.assertEqual(config.api_url, 'https://invalid.example/v1/chat/completions')
                self.assertEqual((config.timeout_seconds, config.upstream_retries), (120, 0))
                self.assertEqual(config.extra_body, {'seed': 1})
                data.pop('image')  # Real recognize mutates the request.
                return '甲乙', config.api_key, {'completion_tokens': 9}

            with patch.object(bench, 'load_tidy', return_value=(lambda text: text, True)), \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(bench.main(args, recognize_fn=fake), 0)
            self.assertEqual(len(calls), 2)
            report = json.loads(next((root / 'results').glob('*.json')).read_text(encoding='utf-8'))
            self.assertTrue(report['tidy_applied'])
            self.assertEqual(report['combinations'][0]['summary']['ratio'], 1.0)
            for path in (root / 'results').iterdir():
                content = path.read_text(encoding='utf-8')
                for secret in ('FAKE-SECRET-123', 'header-secret', 'data:image', 'base_url', 'api_key'):
                    self.assertNotIn(secret, content)
            self.assertNotIn('FAKE-SECRET-123', output.getvalue())

    def test_429_retry_budget_and_untrusted_error_body(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            args = self.fixture(root) + ['--limit-calls', '3']
            attempts, delays = [], []

            def fake(data, size, config):
                attempts.append(1)
                exc = RuntimeError('FAKE-SECRET-123 upstream body')
                exc.http_status = 429
                raise exc

            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(bench.main(args, recognize_fn=fake, sleep_fn=delays.append), 0)
            report = json.loads(next((root / 'results').glob('*.json')).read_text(encoding='utf-8'))
            self.assertEqual(report['calls_used'], 3)
            self.assertTrue(report['limit_reached'])
            self.assertEqual(delays, [1, 2])
            self.assertEqual(report['combinations'][0]['summary']['http_429'], 3)
            self.assertNotIn('upstream body', json.dumps(report))

    def test_dry_run_never_loads_profile_or_calls_transport(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.fixture(root)
            with patch.object(bench, 'load_profile', side_effect=AssertionError('profile read')), \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(bench.main(['--input-dir', folder, '--dry-run', '--long-edge', '100'],
                                           recognize_fn=lambda *a: self.fail('network called')), 0)
            self.assertIn('80x40', output.getvalue())
            self.assertFalse((root / 'results').exists())

    def test_readonly_profile_missing_db_is_not_created(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'missing.db'
            with self.assertRaises(sqlite3.OperationalError):
                bench.load_profile(path, 1)
            self.assertFalse(path.exists())

    def test_three_429_retries_then_success_or_failure(self):
        for succeeds in (True, False):
            with self.subTest(succeeds=succeeds), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                self.fixture(root)
                config = bench.load_profile(root / 'ocr.db', 1)
                page = bench.preprocess(root / '01-a.png', 100)[0]
                attempts, delays = [], []

                def fake(data, size, cfg):
                    attempts.append(data['image'])
                    data.pop('image')
                    if succeeds and len(attempts) == 4:
                        return '甲乙', 'stop', {'completion_tokens': 2}
                    exc = RuntimeError('secret upstream body')
                    exc.http_status = 429
                    raise exc

                row = bench.run_page(page, '甲乙', config, fake, lambda text: text,
                                     bench.CallBudget(10), delays.append)
                self.assertEqual((row['attempts'], row['retries']), (4, 3))
                self.assertEqual(delays, [1, 2, 4])
                self.assertEqual(row['http_429'], 3 if succeeds else 4)
                self.assertEqual(row['status'], 'ok' if succeeds else 'failed')
                self.assertEqual(row['ratio'], 1.0 if succeeds else 0.0)

    def test_parallel_call_budget_never_exceeds_limit(self):
        from concurrent.futures import ThreadPoolExecutor
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.fixture(root)
            config = bench.load_profile(root / 'ocr.db', 1)
            page = bench.preprocess(root / '01-a.png', 100)[0]
            calls, lock = [], threading.Lock()

            def fake(*args):
                with lock:
                    calls.append(1)
                time.sleep(.01)
                return '甲乙', 'stop', None

            budget = bench.CallBudget(3)
            with ThreadPoolExecutor(max_workers=6) as pool:
                rows = list(pool.map(lambda _: bench.run_page(page, '甲乙', config, fake,
                                 lambda text: text, budget, lambda _: None), range(20)))
            self.assertEqual(len(calls), 3)
            self.assertEqual(sum(row['status'] == 'limit_skipped' for row in rows), 17)
            self.assertTrue(budget.reached)

    def test_reports_sort_flag_accuracy_and_missing_token_usage(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            args = self.fixture(root)
            outputs = iter([('甲乙', 'stop', None), ('甲', 'length', {'completion_tokens': 1})])
            with contextlib.redirect_stdout(io.StringIO()):
                bench.main(args, recognize_fn=lambda *a: next(outputs))
            report = json.loads(next((root / 'results').glob('*.json')).read_text(encoding='utf-8'))
            self.assertEqual(report['combinations'][0]['summary']['token_usage_missing'], 1)
            self.assertEqual(report['combinations'][1]['pages'][0]['omission_rate'], .5)
            md = next((root / 'results').glob('*.md')).read_text(encoding='utf-8')
            self.assertIn('准确率低于最佳至少2个百分点', md)

    def test_non429_failure_is_not_retried_or_leaked(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            args = self.fixture(root)
            calls = []

            def fake(*unused):
                calls.append(1)
                raise RuntimeError('FAKE-SECRET-123')

            with contextlib.redirect_stdout(io.StringIO()):
                bench.main(args, recognize_fn=fake)
            report = json.loads(next((root / 'results').glob('*.json')).read_text(encoding='utf-8'))
            self.assertEqual(len(calls), 2)
            self.assertEqual(report['combinations'][0]['summary']['failures'], 1)
            self.assertNotIn('FAKE-SECRET-123', json.dumps(report))

    def test_page_with_429_and_exhausted_budget_counts_as_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            args = self.fixture(root) + ['--limit-calls', '1']

            def fake(*unused):
                exc = RuntimeError('private')
                exc.http_status = 429
                raise exc

            with contextlib.redirect_stdout(io.StringIO()):
                bench.main(args, recognize_fn=fake)
            report = json.loads(next((root / 'results').glob('*.json')).read_text(encoding='utf-8'))
            summary = report['combinations'][0]['summary']
            self.assertEqual((summary['failures'], summary['skipped']), (1, 0))

    def test_tidy_transformation_precedes_scoring(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            args = self.fixture(root)
            with patch.object(bench, 'load_tidy', return_value=(lambda text: '甲乙', True)), \
                    contextlib.redirect_stdout(io.StringIO()):
                bench.main(args, recognize_fn=lambda *unused: ('引导语甲乙', 'stop', None))
            report = json.loads(next((root / 'results').glob('*.json')).read_text(encoding='utf-8'))
            self.assertEqual(report['combinations'][0]['pages'][0]['ratio'], 1.0)

    def test_report_flags_exactly_two_percentage_points_and_sorts_wall_time(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            args = self.fixture(root)
            with contextlib.redirect_stdout(io.StringIO()):
                bench.main(args, recognize_fn=lambda *unused: ('甲乙', 'stop', None))
            report = json.loads(next((root / 'results').glob('*.json')).read_text(encoding='utf-8'))
            report['combinations'][0]['summary'].update(ratio=1.0, wall_seconds=2.0)
            report['combinations'][1]['summary'].update(ratio=.98, wall_seconds=1.0)
            bench.write_report(report, root / 'sorted', [])
            md = next((root / 'sorted').glob('*.md')).read_text(encoding='utf-8')
            self.assertIn('准确率低于最佳至少2个百分点', md)
            rows = [line for line in md.splitlines() if line.startswith('| 2 ') or line.startswith('| 4 ')]
            self.assertTrue(rows[0].startswith('| 4 '))


if __name__ == '__main__':
    unittest.main()
