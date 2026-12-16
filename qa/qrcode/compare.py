"""Compare local OCR pipelines. --stub never opens a network connection."""
import argparse
import difflib
import json
import os
import sqlite3
import sys
import threading
import time
from contextlib import ExitStack, closing
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'dist/OCR-Workbench/lib')]
from server import image_trim, layout_client, ocr_client, pdf_render, qr_codes, tidy
from server.config import load_config
from server.grounding import render
from server.model_profiles import ModelProfiles
from server.repeats import collapse_repeats
from server.runtime_settings import RuntimeSettings

CONFIG = Path(os.environ.get('QR_DEMO_CONFIG', HERE / 'samples/config.json'))
OUT = HERE / 'out/compare'
MIMES = {'.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png', '.webp': 'image/webp'}


class Reader:
    _depth = 0
    lock = threading.RLock()

    def __init__(self, connection):
        self.connection = connection
        connection.row_factory = sqlite3.Row

    def one(self, sql, args=()):
        row = self.connection.execute(sql, args).fetchone()
        return dict(row) if row else None

    def query(self, sql):
        return [dict(row) for row in self.connection.execute(sql)]


def profiles(path, ids):
    base = load_config(str(path), environ={})
    db = (Path(base.data_dir) / 'ocr.db').resolve()
    with closing(sqlite3.connect(db.as_uri() + '?mode=ro', uri=True)) as connection:
        settings = RuntimeSettings(Reader(connection), base)
        models = ModelProfiles(settings)
        return [(i, settings.snapshot(models.get(i))) for i in ids]


def run(raw, mime, cfg, enabled, stub):
    start = time.perf_counter()
    layout = cfg.protocol == 'paddlex_layout'
    boxes = []
    if enabled:
        raw, mime, _, boxes = qr_codes.prepare(raw, mime, mask=not layout)
        if not layout:
            cfg = qr_codes.ordinary_config(cfg)
    else:
        trimmed = image_trim.trim(raw, mime)
        if trimmed:
            raw, mime, _ = trimmed
    data = dict(image=qr_codes.data_url(raw, mime), filename='compare', page=1, pages=1, _qr_boxes=boxes)
    with ExitStack() as stack:
        if not enabled:
            for module in (tidy, layout_client):
                stack.enter_context(patch.object(module, 'mark_codes', lambda s: s))
        if stub:
            opener = stack.enter_context(patch.object(ocr_client, 'build_opener'))
            block = dict(block_label='text', block_bbox=[0, 0, 1000, 1000], block_content='样例')
            page = dict(prunedResult=dict(width=1000, height=1000, parsing_res_list=[block]))
            reply = dict(result=dict(layoutParsingResults=[page]), choices=[dict(
                message=dict(content='样例 [QRCODE]' if boxes else '样例'), finish_reason='stop')])
            opener.return_value.open.return_value.__enter__.return_value.read.return_value = json.dumps(reply).encode()
        text, _, _ = ocr_client.recognize(data, len(raw), cfg)
        if enabled and not layout:
            text = qr_codes.restore(text, len(boxes), 'compare')
        text, regions = render(text)
        if regions is None:
            text = layout_client.plain_inline_math(collapse_repeats(tidy.tidy(text))[0])
    return text, round((time.perf_counter()-start)*1000), len(boxes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('images', nargs='+', type=Path)
    parser.add_argument('--config', type=Path, default=CONFIG)
    parser.add_argument('--models', nargs='+', type=int, choices=(0, 1, 3, 4), default=[0, 1, 3, 4])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--stub', action='store_true')
    mode.add_argument('--live', action='store_true', help='Send images to the selected model endpoints')
    args = parser.parse_args()
    if not pdf_render.available():
        parser.error('Run with the bundled Python and image libraries')
    configs = profiles(args.config, args.models)
    OUT.mkdir(parents=True, exist_ok=True)
    failed = False
    for i, path in enumerate(args.images, 1):
        raw, mime = path.read_bytes(), MIMES[path.suffix.lower()]
        for model, cfg in configs:
            key = '{}-{:03d}-model-{}'.format('stub' if args.stub else 'live', i, model)
            try:
                before, t1, _ = run(raw, mime, cfg, False, args.stub)
                after, t2, count = run(raw, mime, cfg, True, args.stub)
                diff = difflib.unified_diff(before.splitlines(), after.splitlines(), 'before', 'after', lineterm='')
                report = 'before_ms={} after_ms={} codes={}\n'.format(t1, t2, count) + '\n'.join(diff)
            except ocr_client.ServiceError as exc:
                failed = True
                report = 'error=' + exc.code
            (OUT / (key + '.diff')).write_text(report + '\n', encoding='utf-8')
            print(key, report.splitlines()[0])
    return int(failed)


if __name__ == '__main__':
    sys.exit(main())
