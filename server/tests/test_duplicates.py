"""契约修订 46：重复上传提醒。"""
import unittest

import test_model_concurrency
from server.api import route_exists
from server.documents import Documents
from server.ocr_client import ServiceError

HASH, OTHER = 'a' * 64, 'b' * 64


class Duplicates(unittest.TestCase):
    def setUp(self):
        test_model_concurrency.ModelConcurrencyTests.setUp(self)
        self.docs, self.user = Documents(self.db, self.worker), dict(id=1, role='operator')

    def found(self, *hashes, user=None):
        return [(d['sha256'], d['count'], d['document']['id']) for d in self.docs.duplicates(list(hashes), user or self.user)]

    def add(self, uploaded=True, **columns):
        row = self.db.one('SELECT * FROM documents WHERE id=1')
        row.update(columns)
        names = [c for c in row if c != 'id' and row[c] is not None]
        new = self.db.execute('INSERT INTO documents({}) VALUES({})'.format(','.join(names), ','.join('?' * len(names))),
                              tuple(row[c] for c in names)).lastrowid
        self.db.execute("INSERT INTO pages(document_id,page_no,status,image_path) VALUES(?,1,'done',?)",
                        (new, 'x.jpg' if uploaded else None))
        return new

    def test_latest_own_live_material_is_returned(self):
        self.assertTrue(route_exists('POST', '/api/documents/duplicates'))
        self.assertEqual(self.found(HASH), [])
        self.add(file_sha256=HASH)
        last = self.add(file_sha256=HASH)
        self.assertEqual(self.found(HASH, OTHER, HASH), [(HASH, 2, last)])
        self.assertEqual(self.docs.duplicates([HASH], self.user)[0]['document']['recognition'], 'done')
        self.assertEqual(self.found(HASH, user=dict(id=2, role='admin')), [])      # 不透露别人传过
        self.db.execute("UPDATE documents SET deleted_at='2026-12-21' WHERE id=?", (last,))
        self.assertEqual(self.found(HASH)[0][1], 1)

    def test_material_without_original_is_ignored(self):
        self.add(uploaded=False, file_sha256=HASH)
        self.assertEqual(self.found(HASH), [])
        purged = self.add(uploaded=False, file_sha256=HASH)
        self.db.execute("UPDATE pages SET image_purged_at='2026-12-21' WHERE document_id=?", (purged,))
        self.assertEqual(self.found(HASH), [(HASH, 1, purged)])
        waiting = self.add(uploaded=False, file_sha256=OTHER, split_status='uploading')
        self.assertEqual(self.found(OTHER), [])
        self.db.execute("UPDATE documents SET split_status='queued' WHERE id=?", (waiting,))
        self.assertEqual(self.found(OTHER), [(OTHER, 1, waiting)])

    def test_bad_hashes_are_rejected(self):
        for value in (None, [], 'a' * 64, ['A' * 64], ['a' * 63], [1], [HASH] * 501):
            with self.subTest(value=str(value)[:20]), self.assertRaises(ServiceError):
                self.docs.duplicates(value, self.user)


if __name__ == '__main__':
    unittest.main()
