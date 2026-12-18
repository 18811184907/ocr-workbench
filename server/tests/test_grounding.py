"""Grounding parsing, durable coordinates and page projections."""
import json
import unittest
from unittest.mock import patch

from dbfixture import database
from server import grounding
import test_v2 as helpers


def segment(kind, boxes, text):
    return '<|ref|>{}<|/ref|>\n<|det|>{}<|/det|>\n{}'.format(kind, boxes, text)


class RenderTests(unittest.TestCase):
    def test_plain_is_unchanged(self):
        self.assertEqual(grounding.render('  ```md\nplain\n```  '),
                         ('  ```md\nplain\n```  ', None))

    def test_segments_envelope_empty_and_offsets(self):
        raw = segment('title', '[[-5, 10, 500, 100], [20, 30, 1200, 200]]', '# 标题')
        raw += '\n' + segment('image', '[[0,0,999,999]]', '')
        raw += '\n\n\n' + segment('text', '[[0,300,999,600]]', '```md\n以下是识别结果：\n正文  \n```')
        text, regions = grounding.render(raw)
        self.assertEqual(text, '# 标题\n\n正文')
        self.assertEqual(len(regions), 2)
        self.assertEqual(regions[0]['bbox'], [0, 10 / 999, 1, 200 / 999])
        self.assertEqual([text[r['start']:r['end']] for r in regions], ['# 标题', '正文'])

    def test_invalid_coordinates_keep_content(self):
        for boxes in ('[[1,2,3]]', '[["x",0,999,999]]', '[[0,0,0,9]]',
                      '[[0,9,9,0]]', '[[true,0,999,999]]', '[[NaN,0,999,999]]',
                      '[[1000,0,2000,999]]', 'not-json'):
            with self.subTest(boxes=boxes):
                self.assertEqual(grounding.render(segment('text', boxes, '保留正文')), ('保留正文', []))

    def test_tidy_is_per_segment(self):
        raw = segment('text', '[[0,0,999,100]]', '```md\n甲\n```')
        raw += segment('text', '[[0,200,999,300]]', '```text\n乙\n```')
        text, regions = grounding.render(raw)
        self.assertEqual(text, '甲\n\n乙')
        self.assertEqual([(r['start'], r['end']) for r in regions], [(0, 1), (3, 4)])

    def test_large_numeric_bounds_clip_without_overflow(self):
        _, regions = grounding.render(segment('text', '[[0,0,' + '9' * 400 + ',999]]', '正文'))
        self.assertEqual(regions[0]['bbox'], [0, 0, 1, 1])


class PageProjectionTests(unittest.TestCase):
    def test_regions_require_unchanged_text_and_nonempty_array(self):
        from server.documents import Documents
        keys = ('id', 'page_no', 'status', 'finish_reason', 'latency_ms',
                'error_code', 'error_message', 'attempts', 'version', 'model_label',
                'image_path', 'image_purged_at')
        page = dict.fromkeys(keys)
        regions = [dict(bbox=[0, 0, 1, 1], start=0, end=2)]
        page.update(text='正文', model_text='正文', regions=json.dumps(regions))
        self.assertEqual(Documents.project_page(page)['regions'], regions)
        page['text'] = '修改正文'
        self.assertIsNone(Documents.project_page(page)['regions'])
        page['text'] = page['model_text']
        for value in (None, '', '[]', 'null', '{}', 'broken-json'):
            with self.subTest(value=value):
                page['regions'] = value
                self.assertIsNone(Documents.project_page(page)['regions'])


class GroundingAPITests(unittest.TestCase):
    setUp = helpers.V2Test.setUp
    request = helpers.V2Test.request
    login = helpers.V2Test.login
    call = helpers.V2Test.call
    create_document = helpers.V2Test.create_document
    get_document = helpers.V2Test.get_document
    upload = helpers.V2Test.upload
    wait_document = helpers.V2Test.wait_document

    def test_mock_edit_restore_and_split(self):
        import base64
        from test_backend import PNG
        doc = self.create_document('ground-fictional.png')
        with patch('server.ocr_client.time.sleep'):
            self.upload(doc)
            page = self.wait_document(doc)['pages'][0]
        self.assertEqual(len(page['regions']), 3)
        self.assertNotIn('<|', page['text'])
        original = page['regions']
        path = '/api/documents/{}/pages/1/'.format(doc['id'])
        status, value, _ = self.call('PUT', path + 'text', dict(text='人工修改', version=page['version']))
        self.assertEqual(status, 200, value)
        self.assertIsNone(value['page']['regions'])
        status, value, _ = self.call('POST', path + 'restore')
        self.assertEqual(status, 200, value)
        self.assertEqual(value['page']['regions'], original)
        image = 'data:image/png;base64,' + base64.b64encode(PNG).decode('ascii')
        with patch('server.ocr_client.time.sleep'):
            status, value, _ = self.call('POST', path + 'split',
                                        dict(version=value['page']['version'], strips=[image, image]))
        self.assertEqual(status, 200, value)
        self.assertIsNone(value['page']['regions'])
        self.assertIsNone(self.server.db.one('SELECT regions FROM pages WHERE id=?', (page['id'],))['regions'])
        self.assertNotIn('<|', value['page']['text'])

    def test_mock_priority_and_case(self):
        from server.ocr_client import recognize, ServiceError
        from types import SimpleNamespace
        with patch('server.ocr_client.time.sleep'):
            def run(name):
                return recognize(dict(filename=name, page=1, pages=1), 42, SimpleNamespace(), True)
            self.assertEqual(run('blank-ground.png')[0], '')
            self.assertEqual(run('long-ground.png')[1], 'length')
            self.assertNotIn('<|ref|>', run('GROUND.png')[0])
            self.assertIn('<|ref|>table', run('ground-table.png')[0])
            with self.assertRaises(ServiceError):
                run('fail-ground.png')


class MigrationTests(unittest.TestCase):
    def test_version_three_upgrade_and_idempotence(self):
        import tempfile
        from contextlib import closing
        with tempfile.TemporaryDirectory() as folder, closing(database(self, folder)) as db:
            # Build the v3 table without relying on modern SQLite DROP COLUMN.
            from server.db import SCHEMA, MYSQL_SCHEMA
            db.execute('DROP TABLE pages')
            schema = MYSQL_SCHEMA if db.backend == 'mysql' else SCHEMA
            db.execute(next(sql for sql in schema if sql.startswith('CREATE TABLE pages(')))
            if db.backend != 'mysql':
                db.execute('ALTER TABLE pages ADD COLUMN model_label TEXT')
            db.execute("INSERT INTO users(id,username,display_name,role,password_hash,created_at) VALUES(1,'ground','Ground','operator','unused','2026-11-24')")
            db.execute("INSERT INTO batches(id,user_id,status) VALUES(1,1,'open')")
            db.execute("INSERT INTO documents(id,batch_id,user_id,name,page_count) VALUES(1,1,1,'ground',1)")
            db.execute("INSERT INTO pages(id,document_id,page_no,status,text,model_text) VALUES(1,1,1,'done','kept','kept')")
            db.execute('UPDATE schema_version SET version=3')
            db.execute("INSERT INTO settings(`key`,value) VALUES('grounding-migration','kept')")
            db.migrate()
            db.migrate()
            self.assertEqual(db.one('SELECT version FROM schema_version')['version'], 13)
            self.assertEqual(db.one('SELECT text,regions FROM pages WHERE id=1'), dict(text='kept', regions=None))
            value = [dict(bbox=[0, 0, 1, 1], start=0, end=4)]
            db.execute('UPDATE pages SET regions=? WHERE id=1', (json.dumps(value),))
            self.assertEqual(json.loads(db.one('SELECT regions FROM pages WHERE id=1')['regions']), value)
            self.assertEqual(db.one("SELECT value FROM settings WHERE `key`='grounding-migration'")['value'], 'kept')
