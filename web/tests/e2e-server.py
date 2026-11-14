"""Run the real mock app with a test-only upstream transport fault fixture.

The PDF page-two case calls the real live-client retry loop against an in-memory
HTTP transport: 504, 504, then success on manual retry. No product code is patched
on disk and no external model or account is contacted.
"""
import copy
import io
import json
import os
from pathlib import Path
import sys
import threading
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from server import app, ocr_client, queue_worker

original = ocr_client.recognize
lock = threading.Lock()
local = threading.local()
attempts = 0
active = 0


def record(data):
    with open(os.environ['OCR_E2E_FAULT_LOG'], 'a', encoding='utf-8') as stream:
        stream.write(json.dumps(data) + '\n')


class Transport:
    def open(self, request, timeout=None):
        global attempts
        with lock:
            attempts += 1
            record(dict(filename='three-pages.pdf', page=2, attempt=attempts))
            fail = attempts <= 2
        if fail:
            raise HTTPError('http://fixture.invalid', 504, 'fixture', {}, io.BytesIO(b''))
        return io.BytesIO(json.dumps({'choices': [{'message': {'content': local.text},
                                                  'finish_reason': 'stop'}]}).encode())


def recognize(data, size, config, mock=False):
    global active
    special = data['filename'] == 'three-pages.pdf' and data['page'] == 2
    with lock:
        active += 1
        record(dict(active=active))
        if not special:
            record(dict(filename=data['filename'], page=data['page']))
    try:
        if special:
            local.text = '【模拟识别结果，非模型输出】\n页码：2/3'
            fixture = copy.copy(config)
            fixture.api_url = 'http://fixture.invalid'
            fixture.upstream_retries = 1
            return original(data, size, fixture, False)
        return original(data, size, config, mock)
    finally:
        with lock:
            active -= 1
            record(dict(active=active))


if __name__ == '__main__':
    ocr_client.build_opener = lambda *args: Transport()
    queue_worker.recognize = recognize
    app.main()
