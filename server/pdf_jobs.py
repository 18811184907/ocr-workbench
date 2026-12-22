"""Server-side PDF splitting (契约修订 20).

The browser (or an API client) uploads the whole PDF.  The page count is read in a child
process, page rows are created, and a background scheduler splits the file page by page in
another child process.  Every finished page is stored and queued exactly like an uploaded
page image, so recognition starts before the whole file is split.  The database is the
queue: documents with split_status queued/splitting resume after a restart.
"""
import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
import uuid

from . import audit, pdf_render
from .db import now
from .documents import fail
from .ocr_client import ServiceError

LOG = logging.getLogger('ocr.pdf')
ROOT = Path(__file__).resolve().parent.parent
ACTIVE = ('queued', 'splitting')
POLL_SECONDS = 0.3
COUNT_TIMEOUT = 120


def launch_args(*args):
    """Command line for pdf_split.py that works for the embedded runtime (python38._pth
    ignores the current directory and PYTHONPATH) as well as a regular interpreter."""
    code = ('import sys;sys.path[:0]=[{!r},{!r}];from server.pdf_split import main;'
            'sys.exit(main())').format(str(ROOT / 'lib'), str(ROOT))
    return [sys.executable, '-c', code] + [str(a) for a in args]


def child_options():
    options = dict(stdin=subprocess.DEVNULL, cwd=str(ROOT))
    if os.name == 'nt':
        options['creationflags'] = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    return options


class PdfUpload:
    """A request body already streamed to disk by the HTTP handler."""
    def __init__(self, path, size):
        self.path, self.size = Path(path), size

    def discard(self):
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass


class PdfSplitter:
    def __init__(self, app):
        self.app, self.db, self.config = app, app.db, app.config
        self.root = Path(app.config.data_dir).resolve() / 'pdf'
        self.root.mkdir(parents=True, exist_ok=True)
        self.wake = threading.Event()
        self.stopping = threading.Event()
        self.lock = threading.Lock()
        self.running = {}  # document id -> child process (None while starting)
        self.threads = []

    # ---- lifecycle -------------------------------------------------------------------

    def start(self):
        for leftover in self.root.glob('*.part'):
            self._unlink(leftover)
        thread = threading.Thread(name='pdf-split', target=self._loop, daemon=True)
        self.threads.append(thread)
        thread.start()
        self.wake.set()

    def stop(self, timeout=10):
        self.stopping.set()
        self.wake.set()
        with self.lock:
            children = [child for child in self.running.values() if child]
        for child in children:
            self._kill(child)
        deadline = time.monotonic() + timeout
        for thread in list(self.threads):
            thread.join(max(0, deadline - time.monotonic()))

    @staticmethod
    def available():
        return pdf_render.available()

    def new_upload(self):
        return self.root / '{}.part'.format(uuid.uuid4().hex)

    # ---- accepting an upload -----------------------------------------------------------

    def count_pages(self, path):
        try:
            done = subprocess.run(launch_args('count', path), stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, timeout=COUNT_TIMEOUT, **child_options())
            result = json.loads(done.stdout.decode('ascii') or '{}')
        except subprocess.TimeoutExpired:
            fail('PDF_INVALID', 'PDF 解析超时，文件可能已损坏')
        except (ValueError, UnicodeError):
            result = {}
        if result.get('ok') and type(result.get('page_count')) is int:
            return result['page_count']
        if result.get('error_code') == 'PDF_ENCRYPTED':
            fail('PDF_ENCRYPTED', 'PDF 已加密，请先解除密码保护')
        fail('PDF_INVALID', 'PDF 文件已损坏或格式不受支持')

    def check_upload(self, upload, config):
        if upload.size > config.max_file_bytes:
            fail('TOO_LARGE', '文件超过大小限制', 413)
        with upload.path.open('rb') as handle:
            head = handle.read(1024)
        if b'%PDF-' not in head:
            fail('BAD_REQUEST', '文件不是有效的 PDF')
        if shutil.disk_usage(str(self.root)).free < config.min_free_disk_mb * 1024 * 1024:
            fail('DISK_FULL', '数据目录可用空间不足，请联系管理员', 507)
        digest = hashlib.sha256()
        with upload.path.open('rb') as handle:
            for block in iter(lambda: handle.read(1 << 20), b''):
                digest.update(block)
        upload.sha256 = digest.hexdigest()
        count = self.count_pages(upload.path)
        if count < 1:
            fail('PDF_INVALID', 'PDF 没有页面')
        if count > config.max_pages:
            fail('TOO_LARGE', 'PDF 共 {} 页，超过页数上限 {} 页'.format(count, config.max_pages), 413)
        return count

    def attach(self, doc, upload, count, user, ip, config, charge=None):
        """Inside the caller's transaction: create the page rows and queue the split."""
        if doc.get('split_status') != 'uploading':
            fail('CONFLICT', '材料不在等待上传 PDF 的状态', 409)
        if user.get('kind') != 'service':
            used = self.db.one('SELECT COALESCE(SUM(page_count),0) pages FROM documents WHERE user_id=? '
                               'AND substr(created_at,1,10)=? AND deleted_at IS NULL AND id<>?',
                               (user['id'], now()[:10], doc['id']))['pages']
            if used + count > config.max_pages_per_batch:
                fail('QUOTA_EXCEEDED', '今日新建材料页数超过限制，请明日重试或联系管理员', 413)
        if charge:
            charge(count)
        name = '{}.pdf'.format(doc['id'])
        stamp = now()
        self.db.execute('UPDATE documents SET page_count=?,split_status=?,split_done=0,split_error=NULL,'
                        'pdf_path=?,file_sha256=?,updated_at=?,version=version+1 WHERE id=?',
                        (count, 'queued', name, upload.sha256, stamp, doc['id']))
        for number in range(1, count + 1):
            self.db.execute("INSERT INTO pages(document_id,page_no,status,updated_at) VALUES(?,?,'waiting',?)",
                            (doc['id'], number, stamp))
        os.replace(str(upload.path), str(self.root / name))
        self.app.documents.event('pdf_upload', doc, user, ip, detail=dict(pages=count, bytes=upload.size))

    def upload(self, document_id, upload, user, ip):
        """POST /api/documents/{id}/pdf from the web page."""
        config = self.config.snapshot()
        try:
            if not self.available():
                fail('PDF_NOT_SUPPORTED', '服务器未安装 PDF 拆分组件', 400)
            with self.db.lock:
                self.app.documents.get(document_id, user, True)
            count = self.check_upload(upload, config)
            with self.db.transaction():
                doc = self.app.documents.get(document_id, user, True)
                self.attach(doc, upload, count, user, ip, config)
                result = self.app.documents.summary(self.app.documents.get(document_id, user), user, True)
        finally:
            upload.discard()
        self.wake.set()
        return dict(ok=True, document=result)

    # ---- scheduler -----------------------------------------------------------------------

    def _loop(self):
        while not self.stopping.is_set():
            self.wake.wait(1.0)
            self.wake.clear()
            try:
                self._schedule()
            except Exception as exc:
                LOG.error('pdf_schedule_error type=%s', type(exc).__name__)

    def _schedule(self):
        for row in self.db.query("SELECT id FROM documents WHERE split_status IN ('queued','splitting') "
                                 'AND deleted_at IS NOT NULL'):
            with self.lock:
                busy = row['id'] in self.running
            if not busy:
                self._finish(row['id'], 'cancelled')
        limit = max(1, int(self.config.pdf_split_concurrency))
        with self.lock:
            free = limit - len(self.running)
            busy = set(self.running)
        if free <= 0 or self.stopping.is_set():
            return
        rows = self.db.query("SELECT id FROM documents WHERE split_status IN ('queued','splitting') "
                             'AND deleted_at IS NULL ORDER BY id')
        for row in rows:
            if free <= 0:
                break
            if row['id'] in busy:
                continue
            with self.lock:
                self.running[row['id']] = None
            free -= 1
            thread = threading.Thread(name='pdf-split-{}'.format(row['id']), target=self._run, args=(row['id'],),
                                      daemon=True)
            self.threads = [t for t in self.threads if t.is_alive()] + [thread]
            thread.start()

    def _run(self, document_id):
        try:
            self._split(document_id)
        except Exception as exc:
            LOG.error('pdf_split_error document_id=%s type=%s', document_id, type(exc).__name__)
            if not self.stopping.is_set():
                self._finish(document_id, 'failed', 'PDF_SPLIT_FAILED', '拆页时发生内部错误')
        finally:
            with self.lock:
                self.running.pop(document_id, None)
            self.wake.set()

    def _split(self, document_id):
        doc = self.db.one('SELECT * FROM documents WHERE id=?', (document_id,))
        if not doc or doc['split_status'] not in ACTIVE:
            return
        output = self.root / str(document_id)
        pdf = self.root / (doc['pdf_path'] or '')
        if not doc['pdf_path'] or not pdf.is_file():
            self._finish(document_id, 'failed', 'PDF_SPLIT_FAILED', 'PDF 原文件丢失，请重新上传')
            return
        number, count = doc['split_done'] + 1, doc['page_count']
        if self._cancelled(document_id, number):
            self._finish(document_id, 'cancelled')
            return
        output.mkdir(parents=True, exist_ok=True)
        for stale in output.iterdir():
            self._unlink(stale)
        self.db.execute("UPDATE documents SET split_status='splitting' WHERE id=?", (document_id,))
        config = self.config.snapshot()
        with (output / 'stderr.log').open('wb') as errors:
            child = subprocess.Popen(launch_args('split', pdf, output, config.pdf_long_edge, config.max_image_bytes,
                                                 number), stdout=subprocess.DEVNULL, stderr=errors, **child_options())
        with self.lock:
            self.running[document_id] = child
        deadline = time.monotonic() + self.timeout_for(count - number + 1)
        try:
            while True:
                exited = child.poll() is not None
                while number <= count and (output / '{}.jpg'.format(number)).is_file():
                    if not self._ingest(document_id, number, output / '{}.jpg'.format(number)):
                        self._finish(document_id, 'cancelled')
                        return
                    number += 1
                if exited:
                    break
                if self.stopping.is_set():
                    return  # stays 'splitting'; the next start resumes after split_done
                if self._cancelled(document_id, number):
                    self._finish(document_id, 'cancelled')
                    return
                if time.monotonic() > deadline:
                    self._finish(document_id, 'failed', 'PDF_SPLIT_TIMEOUT',
                                 '第 {} 页拆分超时'.format(number))
                    return
                time.sleep(POLL_SECONDS)
        finally:
            self._kill(child)
        try:
            result = json.loads((output / 'result.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            result = dict(ok=False, error_code='PDF_SPLIT_FAILED', error_message='拆页进程异常退出')
        if result.get('ok') and number > count:
            self._finish(document_id, 'done')
        else:
            message = result.get('error_message') or '拆页失败'
            self._finish(document_id, 'failed', result.get('error_code') or 'PDF_SPLIT_FAILED',
                         '第 {} 页：{}'.format(number, message))

    @staticmethod
    def timeout_for(pages):
        return 60 + 10 * pages

    def _cancelled(self, document_id, number):
        doc = self.db.one('SELECT deleted_at,split_status FROM documents WHERE id=?', (document_id,))
        if not doc or doc['deleted_at'] or doc['split_status'] not in ACTIVE:
            return True
        return self.db.one("SELECT 1 FROM pages WHERE document_id=? AND page_no>=? AND status='cancelled' LIMIT 1",
                           (document_id, number)) is not None

    def _ingest(self, document_id, number, path):
        raw = path.read_bytes()
        storage = self.app.storage
        temporary, relative, sha = storage.stage(raw, 'image/jpeg')
        committed, routed, page_id, classify = False, False, None, False
        try:
            with self.db.transaction():
                doc = self.db.one('SELECT * FROM documents WHERE id=? AND deleted_at IS NULL', (document_id,))
                if not doc or doc['split_status'] not in ACTIVE:
                    return False
                page = self.db.one('SELECT * FROM pages WHERE document_id=? AND page_no=?', (document_id, number))
                if not page or page['status'] == 'cancelled':
                    return False
                if page['status'] == 'waiting' and not page['image_path']:
                    routed = doc['category_status'] in (None, 'routed')
                    self.db.execute("UPDATE pages SET image_path=?,image_mime='image/jpeg',image_bytes=?,image_sha256=?,"
                                    'image_purged_at=NULL,status=?,version=version+1,updated_at=? WHERE id=?',
                                    (relative, len(raw), sha, 'queued' if routed else 'waiting', now(), page['id']))
                    storage.commit(temporary, relative)
                    committed, page_id = True, page['id']
                    classify = number == 1 and doc['category_status'] == 'classifying'
                self.db.execute('UPDATE documents SET split_done=? WHERE id=?', (number, document_id))
        finally:
            storage.discard(temporary)
            if not committed:
                storage.delete(relative)
        self._unlink(path)
        if routed:
            self.app.worker.enqueue(page_id)
        elif classify:
            self.app.classifier.submit(document_id)
        return True

    def _finish(self, document_id, state, code=None, message=None):
        with self.db.transaction():
            doc = self.db.one('SELECT * FROM documents WHERE id=?', (document_id,))
            if not doc:
                return
            if state == 'failed':
                self.db.execute("UPDATE pages SET status='failed',error_code=?,error_message=?,version=version+1,"
                                "updated_at=? WHERE document_id=? AND status='waiting' AND image_path IS NULL",
                                (code, message, now(), document_id))
            self.db.execute('UPDATE documents SET split_status=?,split_error=?,pdf_path=NULL WHERE id=?',
                            (state, message if state == 'failed' else None, document_id))
            if state == 'failed':
                owner = self.db.one('SELECT id,username FROM users WHERE id=?', (doc['user_id'],))
                audit.write(self.db, 'pdf_split_failed', owner, '', batch_id=doc['batch_id'],
                            document_id=document_id, detail=dict(code=code, split_done=doc['split_done']))
        if doc['pdf_path']:
            self._unlink(self.root / doc['pdf_path'])
        shutil.rmtree(str(self.root / str(document_id)), ignore_errors=True)

    @staticmethod
    def _kill(child):
        if child.poll() is None:
            child.kill()
            try:
                child.wait(5)
            except subprocess.TimeoutExpired:
                pass

    @staticmethod
    def _unlink(path):
        try:
            Path(path).unlink()
        except (FileNotFoundError, IsADirectoryError, PermissionError):
            pass

    def status(self):
        with self.lock:
            running = len(self.running)
        return dict(available=self.available(), versions=pdf_render.versions(), running=running,
                    queued=self.db.one("SELECT COUNT(*) n FROM documents WHERE split_status IN ('queued','splitting') "
                                       'AND deleted_at IS NULL')['n'])


def receive(read, size, target, max_bytes):
    """Stream exactly `size` bytes from read(n) to `target` without holding them in memory."""
    if size > max_bytes:
        raise ServiceError('TOO_LARGE', '文件超过大小限制', 413)
    received = 0
    try:
        with open(str(target), 'wb') as output:
            while received < size:
                chunk = read(min(1 << 20, size - received))
                if not chunk:
                    break
                output.write(chunk)
                received += len(chunk)
    except BaseException:
        PdfUpload(target, 0).discard()
        raise
    if received != size:
        PdfUpload(target, 0).discard()
        raise ServiceError('BAD_REQUEST', '请求体未完整接收', 400)
    return PdfUpload(target, size)
