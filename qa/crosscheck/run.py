"""按材料策略或旧类别核验流水、财务报表。QR_DEMO_CONFIG 指向只读 SQLite 演示配置。"""
import argparse
import json
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from server.config import load_config
from server.documents import document_checks, page_warnings
from server.runtime_settings import RuntimeSettings
from qa.qrcode.compare import Reader


def inspect(config, document_id):
    if config.db_backend != 'sqlite':
        raise ValueError('只支持 SQLite 演示库')
    path = (Path(config.data_dir) / 'ocr.db').resolve()
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as connection:
        db = Reader(connection)
        connection.execute('BEGIN')
        doc = db.one('SELECT category,strategy FROM documents WHERE id=? AND deleted_at IS NULL', (document_id,))
        if not doc:
            raise ValueError('材料不存在或已删除')
        rows = connection.execute('SELECT * FROM pages WHERE document_id=? ORDER BY page_no', (document_id,))
        pages = [dict(row) for row in rows]
        groups = document_checks(db, RuntimeSettings(db, config), doc, pages)
        return [dict(page_no=p['page_no'], status=p['status'],
                     warnings=page_warnings(p['finish_reason'], p['text']) + group)
                for p, group in zip(pages, groups)]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('document_id', type=int)
    args = parser.parse_args()
    if not os.environ.get('QR_DEMO_CONFIG'):
        parser.error('请设置 QR_DEMO_CONFIG')
    result = inspect(load_config(os.environ['QR_DEMO_CONFIG'], environ={}), args.document_id)
    out = HERE / 'out'
    out.mkdir(exist_ok=True)
    target = out / f'{args.document_id}.json'
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(target)
