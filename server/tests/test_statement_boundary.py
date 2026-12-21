"""契约修订 34：流水跨页余额断开时的局部复核。交易数据全部自造，模型用假回复。"""
import io
import json
import unittest
from unittest.mock import patch

import test_model_concurrency
from server import pdf_render, statement_boundary as sb, statement_recheck as sr
from server.config import load_config
from server.model_profiles import ModelProfiles
from server.runtime_settings import RuntimeSettings

HEAD = '| 日期时间 | 流水号 | 摘要 | 交易金额 | 本次余额 |\n| --- | --- | --- | --- | --- |\n'
A1 = '| 20240501 101500 | 1001 | 转入 | 100.00 | 600.00 |\n'
A2 = '| 20240502 090000 | 1002 | 消费 | -50.00 | 550.00 |\n'
NOTE = '|  | 某某 附言 |  |  |  |\n'
M1 = '| 20240503 080000 | 1003 | 消费 | -10.00 | 540.00 |\n'
M2 = '| 20240503 080000 | 1004 | 手续费 | -1.00 | 539.00 |\n'
B1 = '| 20240504 120000 | 1005 | 消费 | -39.00 | 500.00 |\n'
B2 = '| 20240505 120000 | 1006 | 转入 | 20.00 | 520.00 |\n'
A2X = A2.replace('550.00', '539.00').replace('-50.00', '-61.00')      # 之后无漏行时的前页末笔


def ground(label):
    return json.dumps([{'item': label, 'bbox_2d': [0, 300, 1000, 320]}])


GROUND_A, GROUND_B = ground('20240502 090000 1002'), ground('20240504 120000 1005')


def fake(replies):
    calls = []

    def call(prompt, image, max_tokens):
        calls.append(prompt)
        return replies.pop(0)
    return call, calls


def items(*texts, **extra):
    return sb.scan([dict(page_no=i + 1, status='done', text=text, regions=None, angle=None, edited=False,
                         load=lambda: b'raw', **extra) for i, text in enumerate(texts)])


class Targets(unittest.TestCase):
    def test_finds_break_and_carries_header(self):
        pages = items(HEAD + A1 + A2, B1 + B2)
        self.assertEqual(len(pages[1]['rows']), 2)      # 续页没有表头
        self.assertEqual(sb.targets(pages), [0])
        self.assertEqual(sb.targets(items(HEAD + A1 + A2X, B1 + B2)), [])

    def test_repeated_row_at_page_start_is_not_a_break(self):
        self.assertEqual(sb.targets(items(HEAD + A1 + A2X, HEAD + A2X + B1 + B2)), [])

    def test_edited_gap_and_reversed_pages_are_skipped(self):
        pages = items(HEAD + A1 + A2, HEAD + B1 + B2)
        pages[0]['edited'] = True
        self.assertEqual(sb.targets(pages), [])
        pages = items(HEAD + A1 + A2, HEAD + B1 + B2)
        pages[1]['page_no'] = 3
        self.assertEqual(sb.targets(pages), [])
        self.assertEqual(sb.targets(items(HEAD + B2 + B1, HEAD + A2 + A1)), [])      # 倒序流水


@patch.object(pdf_render, 'upright_jpeg', lambda raw, angle: (b'page', 100, 100))
@patch.object(pdf_render, 'band_jpeg', lambda raw, angle, box, band=0.06, scale=2: b'band')
class Run(unittest.TestCase):
    def run_pair(self, before, after, replies):
        call, calls = fake(replies)
        results, record = sb.run(*items(before, after), call)
        return results, record, calls

    def test_corrects_first_amount_from_next_page_only(self):
        wrong = B1.replace('-39.00', '-89.00')
        results, record, calls = self.run_pair(HEAD + A1 + A2X, HEAD + wrong + B2, [GROUND_B, B1])
        self.assertEqual((record['result'], len(calls)), ('corrected', 2))
        self.assertEqual(results[1][0], HEAD + B1 + B2)
        self.assertEqual(record['applied'], [dict(row='20240504 120000', field='amount', before='-89.00',
                                                  after='-39.00', page=2)])

    def test_inserts_several_missing_rows_at_page_start_in_order(self):
        results, record, _ = self.run_pair(HEAD + A1 + A2, B1 + B2, [GROUND_B, M1 + M2 + B1])
        self.assertEqual(record['result'], 'corrected')
        self.assertEqual(results[1][0], M1 + M2 + B1 + B2)

    def test_appends_missing_rows_after_note_and_before_total(self):
        total = '| 本页支出笔数 | 4 |  |  |  |\n'
        results, record, calls = self.run_pair(HEAD + A1 + A2 + NOTE + total, HEAD + B1 + B2,
                                               [GROUND_B, B1, GROUND_A, A2 + M1 + M2])
        self.assertEqual((record['result'], len(calls)), ('corrected', 4))
        self.assertEqual(results[0][0], HEAD + A1 + A2 + NOTE + M1 + M2 + total)
        self.assertEqual([c['page'] for c in record['applied']], [1, 1])

    def test_missing_rows_split_across_both_pages(self):
        results, record, _ = self.run_pair(HEAD + A1 + A2, HEAD + B1 + B2, [GROUND_B, M2 + B1, GROUND_A, A2 + M1])
        self.assertEqual(record['result'], 'corrected')
        self.assertEqual((results[0][0], results[1][0]), (HEAD + A1 + A2 + M1, HEAD + M2 + B1 + B2))

    def test_appends_to_html_table(self):
        html = lambda *rows: '<table>' + ''.join('<tr>' + ''.join(
            '<td>{}</td>'.format(c.strip()) for c in row.strip().strip('|').split('|')) + '</tr>' for row in rows) + '</table>'
        head = HEAD.split('\n')[0]
        results, record, _ = self.run_pair(html(head, A1, A2, NOTE), HEAD + B1 + B2, [GROUND_B, B1, GROUND_A, M1 + M2])
        self.assertEqual(record['result'], 'corrected')
        self.assertEqual(results[0][0], html(head, A1, A2, NOTE, M1, M2))

    def test_more_missing_rows_than_single_combinations(self):
        extra = ''.join('| 2024050{} 080000 | 2{} | 消费 | -1.00 | {}.00 |\n'.format(3, i, 549 - i) for i in range(6))
        first = '| 20240504 120000 | 1005 | 消费 | -44.00 | 500.00 |\n'
        results, record, _ = self.run_pair(HEAD + A1 + A2, HEAD + first + B2, [GROUND_B, extra + first])
        self.assertEqual((record['result'], len(record['applied'])), ('corrected', 6))
        self.assertEqual(results[1][0], HEAD + extra + first + B2)

    def test_unchanged_unresolved_and_failed_keep_text(self):
        pair = HEAD + A1 + A2, HEAD + B1 + B2
        for replies, expected in (([GROUND_B, B1, GROUND_A, A2], 'unchanged'),
                                  ([GROUND_B, M2 + B1, GROUND_A, A2], 'unresolved'),
                                  (['没有', '没有'], 'failed')):
            results, record, _ = self.run_pair(*pair, replies)
            self.assertEqual((results, record['result']), (None, expected))

    def test_same_second_transaction_does_not_replace_single_row(self):
        # 后页只有一笔时，不能把漏掉的同一秒另一笔当成它的正确读法。
        only = '| 20240503 080000 | 1004 | 手续费 | -1.00 | 539.00 |\n'
        results, record, _ = self.run_pair(HEAD + A1 + A2, HEAD + only, [GROUND_B.replace('20240504 120000 1005',
                                           '20240503 080000 1004'), M1 + only])
        self.assertEqual(results[1][0], HEAD + M1 + only)


class ConsecutiveInsert(unittest.TestCase):
    def test_apply_keeps_order_and_value_change_on_same_row(self):
        text = '起止日期 20240504 | 20240505\n' + HEAD + '| 20240504 | 1 | 消费 | -89.00 | 500.00 |\n'
        rows = sr.parse(text)
        fixed, _ = sr._apply(text, None, rows, [('insert', 0, ['a'] * 5), ('insert', 0, ['b'] * 5),
                                                ('value', 0, 'amount', '-39.00'), ('value', 0, 'balance', '1,500.00')])
        self.assertTrue(fixed.endswith('| a | a | a | a | a |\n| b | b | b | b | b |\n'
                                       '| 20240504 | 1 | 消费 | -39.00 | 1,500.00 |\n'))


class Worker(unittest.TestCase):
    def setUp(self):
        test_model_concurrency.ModelConcurrencyTests.setUp(self)
        self.settings = self.worker.config = RuntimeSettings(self.db, load_config(environ={}))
        models = ModelProfiles(self.settings)
        self.main, self.vision = [models.save(dict(name=n, protocol='openai', base_url='http://localhost',
                                                   model=n))['model']['id'] for n in ('main', 'vision')]
        self.settings.base.recheck_model_id = self.vision
        self.db.execute('UPDATE documents SET strategy=? WHERE id=1',
                        (json.dumps(dict(code='bank_statement', model_id=self.main, layout=False)),))

    def process(self, order, texts, replies, during=None):
        self.prompts = []

        def respond(request, *args, **kwargs):
            body = json.loads(request.data.decode())
            if body['model'] == 'main':
                value = texts[self.current]
            else:
                self.prompts.append(dict(self.worker.model_slots.used))
                self.states = [r['status'] for r in self.db.query('SELECT status FROM pages ORDER BY id')]
                if during:
                    during()
                value = replies.pop(0)
            return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=value),
                                                            finish_reason='stop')])).encode())
        with patch('server.ocr_client.build_opener') as opener, \
                patch.object(pdf_render, 'upright_jpeg', lambda raw, angle=None: (b'page', 10, 10)), \
                patch.object(pdf_render, 'band_jpeg', lambda *a, **k: b'band'):
            opener.return_value.open.side_effect = respond
            for self.current in order:
                self.worker.process(self.current)
        self.assertFalse(self.worker.model_slots.used)
        self.assertEqual(self.worker.slots.used, 0)
        audit = self.db.one("SELECT detail_json FROM audit_log WHERE action LIKE 'recognize_%' ORDER BY id DESC LIMIT 1")
        return ([dict(r) for r in self.db.query('SELECT * FROM pages ORDER BY id')],
                json.loads(audit['detail_json']).get('boundary_recheck'))

    def test_last_finished_page_repairs_the_other_page(self):
        texts = {1: HEAD + A1 + A2, 2: HEAD + B1 + B2}
        pages, record = self.process([1, 2], texts, [GROUND_B, B1, GROUND_A, A2 + M1 + M2])
        self.assertEqual(self.states, ['done', 'recognizing'])      # 复核期间材料仍在识别中
        self.assertTrue(all(used == {self.vision: 1} for used in self.prompts))
        self.assertEqual([p['status'] for p in pages], ['done', 'done'])
        self.assertIn('| 1004 |', pages[0]['text'])
        self.assertEqual(pages[0]['text'], pages[0]['model_text'])
        self.assertEqual(pages[0]['version'], 3)
        self.assertIn('（跨页复核修正：补漏行 20240503 080000；补漏行 20240503 080000）', pages[0]['model_label'])
        self.assertNotIn('跨页复核', pages[1]['model_label'])
        self.assertEqual((record[0]['result'], record[0]['pages']), ('corrected', [1, 2]))

    def test_own_page_is_repaired_whatever_the_order(self):
        texts = {1: HEAD + A1 + A2, 2: HEAD + B1 + B2}
        pages, _ = self.process([2, 1], texts, [GROUND_B, B1, GROUND_A, A2 + M1 + M2])
        self.assertIn('| 1004 |', pages[0]['text'])
        self.assertIn('跨页复核修正', pages[0]['model_label'])
        self.assertEqual(pages[0]['version'], 2)

    def test_page_edited_during_recheck_is_not_overwritten(self):
        texts = {1: HEAD + A1 + A2, 2: HEAD + B1 + B2}

        def edit():
            self.db.execute("UPDATE pages SET text='人工修改',version=version+1 WHERE id=1")
        pages, record = self.process([1, 2], texts, [GROUND_B, B1, GROUND_A, A2 + M1 + M2], edit)
        self.assertEqual((pages[0]['text'], pages[1]['status']), ('人工修改', 'done'))
        self.assertEqual((record[0]['result'], record[0]['applied']), ('conflict', []))

    def test_no_calls_when_continuous_disabled_or_check_off(self):
        good = {1: HEAD + A1 + A2X, 2: HEAD + B1 + B2}
        pages, record = self.process([1, 2], good, [])
        self.assertEqual((self.prompts, record), ([], None))
        for key, value in (('recheck_model_id', -1), ('statement_check', False)):
            self.settings.base.recheck_model_id, self.settings.base.statement_check = self.vision, True
            setattr(self.settings.base, key, value)
            self.db.execute("UPDATE pages SET status='queued',text=NULL,model_text=NULL")
            pages, record = self.process([1, 2], {1: HEAD + A1 + A2, 2: HEAD + B1 + B2}, [])
            self.assertEqual((self.prompts, record), ([], None))

    def test_recheck_error_keeps_result(self):
        pages, record = self.process([1, 2], {1: HEAD + A1 + A2, 2: HEAD + B1 + B2}, [])      # 复核调用直接出错
        self.assertEqual([p['status'] for p in pages], ['done', 'done'])
        self.assertIsNone(record)


if __name__ == '__main__':
    unittest.main()
