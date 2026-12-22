"""OCR workers with per-owner round-robin; the database is the durable source of truth."""
import queue
import threading
import time
import logging
import json
from collections import OrderedDict, deque
from contextlib import contextmanager, nullcontext
from concurrent.futures import ThreadPoolExecutor

from . import audit, bands, checks, image_trim, pdf_render, qr_codes, recheck, statement_boundary, statement_recheck
from .db import now, OperationalError, is_busy
from .ocr_client import ServiceError, recognize
from .tidy import tidy, join_strips
from .layout_client import plain_inline_math
from .repeats import collapse_repeats
from .grounding import render
from .categories import Categories, suggested_prompt
from .documents import check_options, layout_state, load_strategy
from .model_profiles import ModelProfiles
from .config import MAX_CONCURRENCY


NEAR_LIMIT_RATIO = 0.85
TRUNCATED_REASONS = ('length', 'repetition', 'length_repetition', 'table_sparse')


class DynamicSlots:
    """Admission uses the current limit; lowering never interrupts active calls."""
    def __init__(self, config, key):
        self.config, self.key = config, key
        self.condition = threading.Condition()
        self.used = 0

    def acquire(self, blocking=True, timeout=None):
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            db = getattr(self.config, 'db', None)
            # Always DB -> admission lock, matching settings update transaction order.
            with db.lock if db is not None else nullcontext():
                limit = getattr(self.config, self.key)
                with self.condition:
                    if self.used < limit:
                        self.used += 1
                        return True
            if not blocking or deadline is not None and time.monotonic() >= deadline:
                return False
            with self.condition:
                self.condition.wait(.05 if deadline is None else min(.05, max(0, deadline - time.monotonic())))

    def release(self):
        with self.condition:
            if self.used <= 0:
                raise ValueError('slot released without admission')
            self.used -= 1
            self.condition.notify_all()


class FairQueue:
    """按提交人轮流出页：一个人的大文件不再挡住其他人（2026-12-10 压测后改，原为先来先排）。

    同一提交人内部仍按入队顺序；接口与 queue.Queue 中工作线程用到的部分一致。"""
    def __init__(self, owner_of):
        self.owner_of = owner_of
        self.condition = threading.Condition()
        self.lanes = OrderedDict()
        self.size = 0

    def put(self, item):
        owner = self.owner_of(item)  # 查库放在锁外，避免和数据库锁交叉
        with self.condition:
            self.lanes.setdefault(owner, deque()).append(item)
            self.size += 1
            self.condition.notify()

    def _pop(self):
        owner, lane = next(iter(self.lanes.items()))
        item = lane.popleft()
        del self.lanes[owner]
        if lane:
            self.lanes[owner] = lane  # 还有页的提交人排到队尾
        self.size -= 1
        return item

    def get(self, block=True, timeout=None, admit=None):
        """admit 为名额对象时，只在拿到名额后出页（调用方负责归还）；拿名额时不持有队列锁，
        因为名额检查要取数据库锁，而入队方可能正持有数据库锁。"""
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            with self.condition:
                while not self.size:
                    remaining = None if deadline is None else deadline - time.monotonic()
                    if not block or remaining is not None and remaining <= 0:
                        raise queue.Empty
                    self.condition.wait(remaining)
                if admit is None:
                    return self._pop()
            if admit.acquire(blocking=False):
                with self.condition:
                    if self.size:
                        return self._pop()
                admit.release()
            remaining = None if deadline is None else deadline - time.monotonic()
            if not block or remaining is not None and remaining <= 0:
                raise queue.Empty
            with self.condition:
                self.condition.wait(.05 if remaining is None else min(.05, remaining))

    def get_nowait(self):
        return self.get(False)

    def task_done(self):
        pass

    def qsize(self):
        return self.size

    def empty(self):
        return not self.size


class ModelSlots:
    """Per-model in-flight counts (契约修订 22); the limit comes from each call's config, so edits apply at once."""
    def __init__(self):
        self.condition = threading.Condition()
        self.used = {}

    def acquire(self, model_id, limit, timeout=0):
        deadline = time.monotonic() + timeout
        with self.condition:
            while True:
                if not limit or self.used.get(model_id, 0) < limit:
                    self.used[model_id] = self.used.get(model_id, 0) + 1
                    return True
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self.condition.wait(min(.05, remaining))

    def release(self, model_id):
        with self.condition:
            count = self.used.get(model_id, 0) - 1
            if count < 0:
                raise ValueError('model slot released without admission')
            if count:
                self.used[model_id] = count
            else:
                self.used.pop(model_id, None)
            self.condition.notify_all()


def model_key(config):
    return getattr(config, 'active_model_id', None), getattr(config, 'model_concurrency', None)


def keep_seals(first, second):
    """淡化红章后印章文字读不出来：把原结果的印章段落（及定位）接到重读结果末尾（契约修订 39）。"""
    text, finish, status, regions = second
    if '（印章）' in text:
        return second
    regions = list(regions or [])
    for region in first[3] or []:
        seal = first[0][region['start']:region['end']]
        if seal.startswith('（印章）'):
            start = len(text) + 2
            text += '\n\n' + seal
            regions.append(dict(region, start=start, end=start + len(seal)))
    return text, finish, status, regions or None


def _recheck_change(change):
    """局部复核改动的简述：财报为“项目期末 旧→新”，流水为“日期 金额|余额 旧→新”或“补行 日期”。"""
    if 'item' in change:
        period = change.get('period') or checks.PERIODS[change['col']]
        return '{}{} {}→{}'.format(change['item'], period, change['before'], change['after'])
    if change['field'] == 'insert':
        return '补漏行 ' + change['after'].split(' | ')[0]
    return '{} {} {}→{}'.format(change['row'], {'amount': '金额', 'balance': '余额'}[change['field']],
                                change['before'], change['after'])


class QueueWorker:
    def __init__(self, db, storage, config):
        self.db, self.storage, self.config = db, storage, config
        self.queue = FairQueue(self._owner)
        # Access under db.lock so a completion cannot race a deferred claim.
        self.deferred = {}
        self.reservations = {}
        self.next_deferred_check = 0.0
        self.stopping = threading.Event()
        self.closed = threading.Event()
        self.threads = []
        self.slots = DynamicSlots(config, 'max_concurrency')
        self.region_slots = DynamicSlots(config, 'max_region_concurrency')
        # 某模型满额时，用它的页暂存在这里，不占全局名额，其他模型的页照常派发。
        self.model_slots = ModelSlots()
        self.model_waiting = {}
        self.model_lock = threading.Lock()
        self.next_model_check = 0.0
        # 版面分析测得的转正角度，供跨页复核取其他页原图时使用；只在内存，重启后按未转正处理。
        self.angles = OrderedDict()
        self.region_users = set()
        self.recovering = set()
        self.lock_failures = {}
        self.activity = threading.Condition()
        self.active = 0
        self.last_ok_at, self.last_error = None, None

    def start(self):
        with self.db.transaction():
            self.db.execute("UPDATE pages SET status='queued' WHERE status='recognizing'")
            pending = self.db.query("SELECT p.id FROM pages p JOIN documents d ON d.id=p.document_id "
                                    "WHERE p.status='queued' "
                                    "AND COALESCE(d.category_status,'routed')='routed' AND d.deleted_at IS NULL ORDER BY p.id")
            for item in pending:
                self.enqueue(item['id'])
        # 工作线程数等于并发上限；实际同时识别页数由 max_concurrency 名额控制。
        for number in range(MAX_CONCURRENCY):
            thread = threading.Thread(target=self.run, name='ocr-worker-' + str(number), daemon=True)
            self.threads.append(thread)
            thread.start()

    def _owner(self, page_id):
        try:
            row = self.db.one('SELECT d.user_id FROM pages p JOIN documents d ON d.id=p.document_id WHERE p.id=?',
                              (page_id,))
        except OperationalError:
            return None
        return row['user_id'] if row else None

    def enqueue(self, page_id):
        if not self.stopping.is_set():
            self.queue.put(page_id)

    def _client_capacity(self, client_id):
        client = self.db.one('SELECT max_inflight_pages FROM api_clients WHERE id=?', (client_id,))
        limit = client['max_inflight_pages'] or max(1, self.config.max_concurrency // 2)
        active = self.db.one("SELECT COUNT(*) n FROM pages p JOIN documents d ON d.id=p.document_id "
                             "WHERE d.api_client_id=? AND p.status='recognizing'", (client_id,))
        reserved = sum(owner == client_id for owner in self.reservations.values())
        return limit - active['n'] - reserved

    def _release_deferred(self, client_id):
        pending = self.deferred.get(client_id)
        if pending:
            for _ in range(min(len(pending), self._client_capacity(client_id))):
                page_id = pending.popleft()
                # Another worker may already hold a newer page from this client.
                self.reservations[page_id] = client_id
                self.enqueue(page_id)
            if not pending:
                del self.deferred[client_id]

    def stop(self, timeout=10):
        self.stopping.set()
        deadline = time.monotonic() + timeout
        for thread in self.threads:
            thread.join(max(0, deadline - time.monotonic()))
        with self.activity:
            while self.active and time.monotonic() < deadline:
                self.activity.wait(max(0, deadline - time.monotonic()))
        with self.db.lock:
            self.closed.set()

    def cancel(self, document_id):
        self.db.execute("UPDATE pages SET status='cancelled',version=version+1,updated_at=? "
                        "WHERE document_id=? AND status IN ('waiting','queued','recognizing')", (now(), document_id))

    def region(self, data, size, user_id=None):
        with self.activity:
            if user_id in self.region_users:
                raise ServiceError('BUSY', '已有局部识别正在进行，请稍后重试', 429, True)
            self.region_users.add(user_id)
        try:
            return self._recognize(data, size, self.region_slots)
        finally:
            with self.activity:
                self.region_users.discard(user_id)

    def split(self, payloads, sizes, config):
        """Each strip competes for the same admission slots as whole pages."""
        def one(item):
            data, size = item
            return self._recognize(data, size, self.slots, config=config)
        # map preserves strip order and the context waits for all calls on failure.
        with ThreadPoolExecutor(max_workers=len(payloads)) as pool:
            results = list(pool.map(one, zip(payloads, sizes)))
        text = join_strips([item[0] for item in results])
        finish = 'split'
        if any(item[1] == 'length' for item in results):
            finish = 'length'
        elif not config.mock and any(
                isinstance(usage, dict) and type(usage.get('completion_tokens')) in (int, float) and
                usage['completion_tokens'] >= NEAR_LIMIT_RATIO * config.max_tokens
                for _, _, usage in results):
            finish = 'near_limit'
        # 契约修订 26：分段结果与整页常规识别做同样的重复压缩和公式还原。
        text, repeated = collapse_repeats(text)
        if repeated and finish in ('split', 'length'):
            finish = 'repetition' if finish == 'split' else 'length_repetition'
        text = plain_inline_math(text)
        status = 'empty' if not text else ('truncated' if finish != 'split' else 'done')
        return text, finish, status

    def _recognize(self, data, size, slots, admitted=False, config=None, raw=False):
        deadline = time.monotonic() + self.config.queue_wait_seconds
        config = config or (self.config.snapshot() if hasattr(self.config, 'snapshot') else self.config)
        model_id, model_limit = model_key(config)
        # Wait for the model's own cap first so a full model never holds a global slot while waiting.
        while not admitted:
            if self.stopping.is_set():
                raise ServiceError('BUSY', '服务正在关闭', 503, True)
            if self.model_slots.acquire(model_id, model_limit, timeout=min(0.1, max(0, deadline - time.monotonic()))):
                break
            if time.monotonic() >= deadline:
                raise ServiceError('BUSY', '识别服务繁忙，请稍后重试', 429, True)
        while not admitted:
            if self.stopping.is_set():
                self._release_model(model_id)
                raise ServiceError('BUSY', '服务正在关闭', 503, True)
            if slots.acquire(timeout=min(0.1, max(0, deadline - time.monotonic()))):
                break
            if time.monotonic() >= deadline:
                self._release_model(model_id)
                raise ServiceError('BUSY', '识别服务繁忙，请稍后重试', 429, True)
        with self.activity:
            if self.stopping.is_set():
                if not admitted:
                    slots.release()
                    self._release_model(model_id)
                raise ServiceError('BUSY', '服务正在关闭', 503, True)
            self.active += 1
        try:
            # Classification shares this method with raw=True and has no OCR metadata.
            if not raw and not config.mock:
                data, size, boxes = qr_codes.prepare_region(data, size)
            else:
                boxes = data.get('_qr_boxes', [])
            ordinary = (not raw or '_qr_boxes' in data) and getattr(config, 'protocol', '') != 'paddlex_layout'
            if ordinary:
                config = qr_codes.ordinary_config(config)
            text, finish, usage = recognize(data, size, config, config.mock)
            if ordinary:
                text = qr_codes.restore(text, len(boxes), data.get('request_id'))
            if not raw:
                text, regions = render(text)
                if regions is None and not config.mock:
                    text = tidy(text)
            return text, finish, usage
        except ServiceError as exc:
            self.last_error = dict(code=exc.code, time=now())
            raise ServiceError(exc.code, '识别失败，请重试或联系管理员', exc.status, exc.retryable) from None
        finally:
            if not admitted:
                slots.release()
                self._release_model(model_id)
            with self.activity:
                self.active -= 1
                self.activity.notify_all()

    def run(self):
        while not self.stopping.is_set():
            if self.model_waiting and time.monotonic() >= self.next_model_check:
                self.next_model_check = time.monotonic() + .5
                self._requeue_model_waiting()
            # 取页同时拿识别名额：没名额的页留在队列里按人轮流，而不是被上百个工作线程提前取走。
            try:
                page_id = self.queue.get(timeout=0.1, admit=self.slots)
            except queue.Empty:
                if self.deferred and time.monotonic() >= self.next_deferred_check:
                    with self.db.lock:
                        if time.monotonic() >= self.next_deferred_check:
                            self.next_deferred_check = time.monotonic() + .5
                            try:
                                for client_id in list(self.deferred):
                                    self._release_deferred(client_id)
                            except OperationalError:
                                pass  # A subsequent pass retries the durable queued pages.
                continue
            terminal_only = self.lock_failures.get(page_id, 0) >= 5
            slot = True
            try:
                if terminal_only:
                    self._fail_internal(page_id)
                else:
                    try:
                        self._process(page_id)
                    finally:
                        self.slots.release()
                        slot = False
                self.lock_failures.pop(page_id, None)
            except Exception as exc:
                if slot:
                    self.slots.release()  # 退避等待期间不占识别名额
                    slot = False
                # Never log exception messages: upstream/database details may contain data.
                logging.getLogger('ocr.worker').error('worker_failure page_id=%s type=%s', page_id, type(exc).__name__)
                self.last_error = dict(code='INTERNAL', time=now())
                retry = is_busy(exc)
                count = self.lock_failures.get(page_id, 0) + 1
                if retry:
                    self.lock_failures[page_id] = count
                if retry and terminal_only:
                    # Persist the terminal state after recovery, without another model call.
                    self.stopping.wait(min(10, .5 * (2 ** min(count - 1, 5))))
                    self.enqueue(page_id)
                    continue
                try:
                    if retry and count < 5:
                        with self.db.transaction():
                            self.db.execute("UPDATE pages SET status='queued' WHERE id=? AND status='recognizing'", (page_id,))
                        self.stopping.wait(min(10, .5 * (2 ** min(count - 1, 5))))
                        self.enqueue(page_id)
                    else:
                        self._fail_internal(page_id)
                        self.lock_failures.pop(page_id, None)
                except OperationalError:
                    # Claim may have succeeded before a transient database lock.
                    # Queue recovery handles recognizing on the next pass as well.
                    with self.activity:
                        self.recovering.add(page_id)
                    self.stopping.wait(min(10, .5 * (2 ** min(count - 1, 5))))
                    self.enqueue(page_id)
            finally:
                if slot:
                    self.slots.release()
                self.queue.task_done()

    def _fail_internal(self, page_id):
        with self.db.transaction():
            self.reservations.pop(page_id, None)
            page = self.db.one('SELECT p.*,d.user_id,d.batch_id FROM pages p '
                               'JOIN documents d ON d.id=p.document_id WHERE p.id=?', (page_id,))
            if not page or page['status'] not in ('queued', 'recognizing'):
                return
            self.db.execute("UPDATE pages SET regions=NULL,status='failed',error_code='INTERNAL',"
                            "error_message='识别处理失败',version=version+1,updated_at=? WHERE id=?", (now(), page_id))
            owner = self.db.one('SELECT * FROM users WHERE id=?', (page['user_id'],))
            audit.write(self.db, 'recognize_failed', owner, batch_id=page['batch_id'],
                        document_id=page['document_id'], page_no=page['page_no'], detail={'code': 'INTERNAL'})
        with self.activity:
            self.recovering.discard(page_id)

    def process(self, page_id):
        # Keep waiting pages queued until they have capacity to actually start.
        while not self.stopping.is_set():
            if self.slots.acquire(timeout=.1):
                try:
                    return self._process(page_id)
                finally:
                    self.slots.release()

    def _release_model(self, model_id):
        self.model_slots.release(model_id)
        with self.model_lock:
            waiting = self.model_waiting.get(model_id)
            page_id = waiting.popleft() if waiting else None
            if waiting is not None and not waiting:
                del self.model_waiting[model_id]
        if page_id is not None:
            self.enqueue(page_id)

    def _requeue_model_waiting(self):
        """Periodic pass: a raised limit or a freed slot from classify/region calls admits parked pages."""
        with self.model_lock:
            pages = [page_id for waiting in self.model_waiting.values() for page_id in waiting]
            self.model_waiting.clear()
        for page_id in pages:
            self.enqueue(page_id)

    def _process(self, page_id):
        held = []
        try:
            return self._process_page(page_id, held)
        finally:
            for model_id in held:
                self._release_model(model_id)

    def _process_page(self, page_id, held):
        with self.db.transaction():
            reserved_client = self.reservations.pop(page_id, None)
            with self.activity:
                if page_id in self.recovering:
                    self.db.execute("UPDATE pages SET status='queued' WHERE id=? AND status='recognizing'", (page_id,))
                    self.recovering.discard(page_id)
            page = self.db.one('SELECT p.*,d.name,d.page_count,d.user_id,d.batch_id,d.category,d.api_client_id,'
                               'd.layout_mode,d.layout_source,d.strategy FROM pages p '
                               'JOIN documents d ON d.id=p.document_id '
                               "WHERE p.id=? AND p.status='queued' AND d.deleted_at IS NULL "
                               "AND COALESCE(d.category_status,'routed')='routed'",
                               (page_id,))
            if not page:
                self._release_deferred(reserved_client)
                return
            client_id = page['api_client_id']
            if client_id is not None and self._client_capacity(client_id) <= 0:
                self.deferred.setdefault(client_id, deque()).append(page_id)
                return
            # 契约修订 24：按材料取得类别时固定的策略选模型、提示词和版面分析；旧材料按当前类别配置。
            strategy = load_strategy(page) if hasattr(self.config, 'snapshot') else None
            unavailable = None
            if strategy is not None:
                try:
                    config = Categories(self.config).route_strategy(strategy)
                except ServiceError as exc:
                    config, unavailable = Categories(self.config).route(page['category']), exc
            else:
                config = Categories(self.config).route(page['category'])
            try:
                fallback = None if unavailable else self._layout_config(page, config, strategy)
            except ServiceError as exc:
                fallback, unavailable = None, exc
            if fallback is not None:
                config, fallback = fallback, config
            compare_id = strategy.get('compare_model_id') if strategy else None
            if strategy is None and hasattr(self.config, 'snapshot'):
                category = self.db.one('SELECT compare_model_id FROM categories WHERE name=? AND enabled=1',
                                       (page['category'],))
                compare_id = category and category['compare_model_id']
            loop_id = getattr(config, 'loop_fallback_model_id', -1)
            # 契约修订 29：备用、比对模型沿用类别提示词；类别未填时用该类别的建议提示词，
            # 否则通用提示词会让流水等两行一笔的表格被逐字段换行输出。
            extra_prompt = (strategy.get('prompt') or suggested_prompt(strategy.get('code'))
                            if strategy else None)
            bank, financial = check_options(self.db, self.config, page)[:2] if hasattr(self.config, 'snapshot') else (False, False)
            model_id, model_limit = model_key(config)
            if not self.model_slots.acquire(model_id, model_limit):
                with self.model_lock:
                    self.model_waiting.setdefault(model_id, deque()).append(page_id)
                if reserved_client is not None:
                    self.reservations[page_id] = reserved_client
                return
            held.append(model_id)
            label = getattr(config, 'model_label', '模拟模式' if config.mock else '默认模型 · ' + config.model)
            self.db.execute('UPDATE pages SET compare_text=NULL,compare_label=NULL,model_label=? WHERE id=?', (label, page_id))
            self.db.execute("UPDATE pages SET status='recognizing',attempts=attempts+1,updated_at=? WHERE id=?",
                            (now(), page_id))
            attempt = page['attempts'] + 1
        started = time.monotonic()
        error = None
        new_label = compare_text = compare_label = trail = review = band_trail = stamp_trail = None
        try:
            raw = self.storage.read(page['image_path'])
            backup = {} if fallback and (getattr(config, 'layout_fallback', False) or
                                         loop_id >= 0 or compare_id is not None) else None
            raw, mime, frame, boxes = qr_codes.prepare(
                raw, page['image_mime'], trim=not str(page['name']).lower().endswith('.pdf'),
                mask=getattr(config, 'protocol', '') != 'paddlex_layout', mock=config.mock, fallback=backup)
            data = dict(image=qr_codes.data_url(raw, mime), _qr_boxes=boxes,
                        filename=page['name'], page=page['page_no'], pages=page['page_count'], request_id=str(page_id))
            try:
                if unavailable is not None:
                    raise unavailable
                text, finish, usage = self._recognize(dict(data), len(raw), self.slots, admitted=True,
                                                      config=config, raw=True)
            except ServiceError:
                if unavailable is not None or fallback is None or not getattr(config, 'layout_fallback', False):
                    raise
                # 契约修订 23：版面分析失败时本页改用常规识别一次，并在结束原因中留下标记。
                config, fallback = fallback, None
                if backup and 'masked' in backup:
                    raw, mime = backup['masked']
                    data['image'] = qr_codes.data_url(raw, mime)
                text, finish, usage = self._fallback_recognize(dict(data), len(raw), config, page_id)
            angle = usage.get('angle') if isinstance(usage, dict) else None
            if bank:
                self._remember_angle(page_id, angle)
            text, finish, status, regions = self._page_result(text, finish, usage, config, frame)
            if getattr(config, 'protocol', '') == 'paddlex_layout' and not config.mock:
                (text, finish, status, regions), trail = self._table_retry(
                    page_id, config, data, raw, frame, (text, finish, status, regions), financial)
                if trail and trail['chosen'] != 'original':
                    new_label = label + '（原图表格识别不完整，已改用增强图：' + trail['chosen_label'] + '）'
                refined = self._stamp_retry(page_id, config, data, raw, frame, (text, finish, status, regions), financial)
                if refined:
                    (text, finish, status, regions), stamp_trail = refined
                    if stamp_trail['chosen'] == 'stamp':
                        new_label = label + '（红章遮挡处识别有误，已改用淡化红章的图重读）'
            elif finish in bands.TRIGGERS and not config.mock:
                banded = self._band_retry(page_id, config, data, raw, (text, finish, status, regions))
                if banded:
                    (text, finish, status, regions), band_trail = banded
            # 附加调用只持有目标模型的槽，避免两份材料交叉等待。
            if fallback and backup and 'masked' in backup:
                raw, mime = backup['masked']
                data['image'] = qr_codes.data_url(raw, mime)
            # 增强图已重试过的页不再叠加备用模型，避免同一页多重重试。
            if finish in ('repetition', 'length_repetition') and not (trail and trail['tries']):
                rescue = self._extra_page(loop_id, config, held, data, len(raw), frame, extra_prompt)
                if rescue:
                    extra, result = rescue
                    if result[1:3] == ('stop', 'done'):
                        config = extra
                        text, _, status, regions = result
                        finish = 'loop_fallback'
                        new_label = extra.model_label + '（原模型重复循环，已改用备用模型）'
                    else:
                        logging.warning('loop_fallback_incomplete page_id=%s', page_id)
            if (financial or bank) and status in ('done', 'truncated') and not config.mock:
                checked = self._recheck(page_id, held, raw, angle, text, regions,
                                        recheck if financial else statement_recheck)
                if checked:
                    text, regions, review = checked
                    if review['result'] == 'corrected':
                        changes = '；'.join(_recheck_change(c) for c in review['applied'][:3])
                        new_label = (new_label or label) + '（局部复核修正：' + changes + (
                            ' 等' if len(review['applied']) > 3 else '') + '）'
            if status in ('done', 'truncated'):
                compared = self._extra_page(compare_id, config, held, data, len(raw), frame, extra_prompt)
                if compared:
                    extra, result = compared
                    compare_text, compare_label = result[0], extra.model_label
        except ServiceError as exc:
            error = exc
        except Exception:
            error = ServiceError('INTERNAL', '识别处理失败', 500)

        def conclude():
            if self.closed.is_set():
                # A timed-out shutdown leaves recognizing rows for next-start recovery.
                return
            self.finish(page_id, page, attempt, started, error, text if not error else None,
                        finish if not error else None, status if not error else None,
                        regions if not error else None, new_label, compare_text, compare_label, trail, review,
                        band_trail, across, stamp_trail)
            self._release_deferred(page['api_client_id'])

        across = None
        if bank and not config.mock and self._recheck_enabled():
            with self.db.lock:
                last = not self.closed.is_set() and self._last_page(page_id, page['document_id'])
                if not last:
                    conclude()
            if not last:
                return
            # 契约修订 34：本页是材料最后识别完的一页，写入前先核对各相邻页的余额衔接。
            begun = time.monotonic()
            own = dict(status='failed') if error else dict(status=status, text=text, regions=regions)
            across, own = self._cross_recheck(page_id, attempt, page['document_id'], own, held)
            if not error:
                text, regions = own['text'], own['regions']
                if own.get('note'):
                    new_label = (new_label or label) + own['note']
            started += time.monotonic() - begun      # 复核其他页的时间不计入本页耗时
        with self.db.lock:
            conclude()

    @staticmethod
    def _page_result(text, finish, usage, config, frame):
        text, regions = render(text)
        regions = image_trim.map_regions(regions, frame)
        if regions is None and not config.mock:
            text = tidy(text)
            # 契约修订 25：常规识别的重复循环同样压缩（版面分析已在 layout_client 中按区块处理）。
            text, repeated = collapse_repeats(text)
            if repeated:
                # 契约修订 26：循环到长度上限时两个原因都保留（length_repetition），仍按 length 自动分段。
                finish = 'length_repetition' if finish == 'length' else 'repetition'
            # 契约修订 26：常规识别也还原被误当公式的数字与符号（含 \( \)、\[ \] 定界符）。
            text = plain_inline_math(text)
        status = 'truncated' if finish in TRUNCATED_REASONS else ('empty' if not text.strip() else 'done')
        completion_tokens = usage.get('completion_tokens') if isinstance(usage, dict) else None
        if (not config.mock and finish not in TRUNCATED_REASONS and status != 'empty' and
                type(completion_tokens) in (int, float) and
                completion_tokens >= NEAR_LIMIT_RATIO * config.max_tokens):
            status, finish = 'truncated', 'near_limit'
        if not config.mock and not text and finish != 'table_sparse':
            status = 'empty'
        return text, finish, status, regions

    def _table_retry(self, page_id, config, data, raw, frame, first, financial):
        """契约修订 29/30：版面分析表格缺失时，用增强图（只发给模型，原件不动）
        重识别并择优。返回 (选中的页结果, 记录)；未触发时记录为 None。"""
        def measure(variant, label, result, started):
            entry = dict(variant=variant, label=label, finish=result[1],
                         amounts=len(checks.MONEY.findall(checks.visible(result[0] or ''))),
                         ms=int((time.monotonic() - started) * 1000))
            if financial:
                entry.update(checks.financial_score(result[0]))
            return entry

        def complete(entry):
            if entry['finish'] == 'table_sparse':
                return False
            return not financial or (entry['executed'] > 0 and entry['failed'] == 0
                                     and entry['keys'] == entry['expected'])

        def rank(entry):
            # 依次比：表格结构完整、勾稽可执行且全部相符、关键字段数、相符减不符、可执行数、金额数。
            structure = entry['finish'] != 'table_sparse'
            if not financial:
                return structure, entry['amounts']
            verified = entry['executed'] > 0 and entry['failed'] == 0
            return (structure, verified, entry['keys'], entry['passed'] - entry['failed'],
                    entry['executed'], entry['amounts'])

        entries = [measure('original', '原图', first, time.monotonic())]
        entries[0]['ms'] = None
        # 契约修订 30：勾稽不符改由局部复核处理，整页增强只用于表格缺失。
        limit = getattr(config, 'table_retry_limit', 3)
        if first[1] != 'table_sparse' or type(limit) is not int or limit <= 0:
            return first, None
        trail = dict(trigger='table_sparse', limit=limit, tries=0)
        results = [first]
        for kind, label in pdf_render.ENHANCEMENTS[:limit]:
            image = pdf_render.enhance(raw, kind)
            if image is None:
                continue
            started = time.monotonic()
            trail['tries'] += 1
            try:
                reply = self._recognize(dict(data, image=qr_codes.data_url(image, 'image/jpeg')), len(image),
                                        self.slots, admitted=True, config=config, raw=True)
            except ServiceError as exc:
                # 服务出错不再继续增强重试，保留已有结果，也不触发版面分析失败回退。
                entries.append(dict(variant=kind, label=label, error=exc.code,
                                    ms=int((time.monotonic() - started) * 1000)))
                break
            results.append(self._page_result(*reply, config, frame))
            entries.append(measure(kind, label, results[-1], started))
            if complete(entries[-1]):
                break
        scored = [(entry, result) for entry, result in zip([e for e in entries if 'error' not in e], results)]
        best, chosen = max(scored, key=lambda pair: rank(pair[0]))
        if trail['tries'] == 0:
            reason = '缺少图像处理组件或图片无法增强，未重试'
        elif best['variant'] == 'original':
            reason = '增强图均未优于原图，保留原图结果'
        elif complete(best):
            reason = ('表格完整、关键字段齐全、勾稽 {passed}/{executed} 项相符'.format(**best)
                      if financial else '表格完整') + ('，提前结束' if best is entries[-1] else '')
        else:
            reason = '均未完全通过，按结构、关键字段与勾稽结果择优'
        trail.update(attempts=entries, chosen=best['variant'], chosen_label=best['label'], reason=reason)
        logging.info('table_retry page_id=%s %s', page_id, json.dumps(trail, ensure_ascii=False))
        return chosen, trail

    def _stamp_retry(self, page_id, config, data, raw, frame, first, financial):
        """契约修订 39：表格有异常且页面有红章时，用淡化红章的图重读一次（只发给模型，原件不动），确有改善才采用。
        返回 (选中的页结果, 记录)；未触发返回 None。"""
        limit = getattr(config, 'table_retry_limit', 3)
        if first[2] != 'done' or type(limit) is not int or limit <= 0:
            return None
        before = checks.table_issues(first[0], financial)
        # 没有金额的表格（票据、证照等）无从判断重读是否更好，不处理。
        if not before['amounts'] or not (before['gaps'] or before['issues']) or not pdf_render.has_red(raw):
            return None
        image = pdf_render.enhance(raw, 'stamp')
        if image is None:
            return None
        started = time.monotonic()

        def brief(found):
            return {key: value for key, value in found.items() if key != 'values'}

        trail = dict(before=brief(before), chosen='original')
        chosen = first
        try:
            reply = self._recognize(dict(data, image=qr_codes.data_url(image, 'image/jpeg')), len(image),
                                    self.slots, admitted=True, config=config, raw=True)
        except ServiceError as exc:
            trail.update(error=exc.code, reason='重读出错，保留原结果')
        else:
            second = self._page_result(*reply, config, frame)
            after = checks.table_issues(second[0], financial)
            trail['after'] = brief(after)
            better = (second[2] == 'done' and after['gaps'] <= before['gaps'] and after['issues'] <= before['issues'] and
                      after['gaps'] + after['issues'] < before['gaps'] + before['issues'] and
                      after['amounts'] >= before['amounts'] + (after['issues'] == before['issues']) and after.get('keys', 0) >= before.get('keys', 0))
            # 红色字迹（如红字负数）会随红章一起变淡：原有金额不见了的，只有勾稽全部相符才采用。
            missing = len(before['values'] - after['values'])
            verified = after.get('executed', 0) > 0 and not after['gaps'] and not after['issues']
            if better and (not missing or verified):
                chosen = keep_seals(first, second)
                trail.update(chosen='stamp', reason='表格异常减少，采用重读结果')
            else:
                trail['reason'] = '重读后少了原有金额，保留原结果' if better else '重读没有改善，保留原结果'
            trail['missing'] = missing
        trail['ms'] = int((time.monotonic() - started) * 1000)
        logging.info('stamp_retry page_id=%s %s', page_id, json.dumps(trail, ensure_ascii=False))
        return chosen, trail

    def _band_retry(self, page_id, config, data, raw, first):
        """契约修订 31：常规识别输出过长或循环时按条带重识别。返回 (选中的页结果, 记录)；未启用返回 None。
        第一条带用本页已占的名额；空闲名额能拿到几个就并行几路，拿不到就依次识别，不挤占排队的其他页。"""
        depth = getattr(config, 'band_retry_depth', 2)
        if type(depth) is not int or depth <= 0 or getattr(config, 'protocol', '') == 'paddlex_layout':
            return None
        trail = dict(trigger=first[1], depth=depth)
        ink = pdf_render.ink_rows(raw)
        if ink is None:
            trail.update(chosen='original', reason='缺少图像处理组件或图片无法读取，未分条带')
            logging.info('band_retry page_id=%s %s', page_id, json.dumps(trail, ensure_ascii=False))
            return first, trail
        model_id, model_limit = model_key(config)
        strip_config = bands.band_config(config)
        extra = 0
        try:
            while extra < bands.parts_for(first[1]) - 1:
                if not self.slots.acquire(blocking=False):
                    break
                if not self.model_slots.acquire(model_id, model_limit, timeout=0):
                    self.slots.release()
                    break
                extra += 1

            def call(image):
                payload = dict(data, image=qr_codes.data_url(image, 'image/jpeg'))
                payload.pop('_qr_boxes', None)
                return self._recognize(payload, len(image), self.slots, admitted=True, config=strip_config)

            def mapper(function, items):
                if extra == 0 or len(items) == 1:
                    return [function(item) for item in items]
                with ThreadPoolExecutor(max_workers=min(extra + 1, len(items))) as pool:
                    return list(pool.map(function, items))
            try:
                outcome = bands.run(raw, ink, first[1], depth, call, mapper, config.max_tokens)
            except Exception as exc:  # 条带出错不影响原结果
                logging.warning('band_retry_failed page_id=%s error=%s', page_id, type(exc).__name__)
                trail.update(chosen='original', reason='分条带识别出错，保留原结果')
                return first, trail
        finally:
            for _ in range(extra):
                self.slots.release()
                self._release_model(model_id)
        text = plain_inline_math(outcome['text'])
        trail.update(calls=outcome['calls'], lanes=extra + 1, segments=outcome['segments'],
                     attempts=outcome['attempts'], complete=outcome['complete'])
        if outcome['complete'] and text.strip():
            chosen, reason = (text, 'band_split', 'done', None), '各条带均完整识别'
        elif bands.content_lines(text) > bands.content_lines(first[0]):
            chosen, reason = (text, 'band_partial', 'truncated', None), '部分条带仍不完整，但内容多于原结果'
        else:
            chosen, reason = first, '条带结果不比原结果完整，保留原结果'
        trail.update(chosen='bands' if chosen is not first else 'original', reason=reason)
        logging.info('band_retry page_id=%s %s', page_id, json.dumps(trail, ensure_ascii=False))
        return chosen, trail

    @contextmanager
    def _recheck_model(self, page_id, held):
        """占用复核模型名额期间给出 (call, 模型标签)；未启用或模型不可用时给出 None。"""
        target = getattr(self.config, 'recheck_model_id', -1)
        config = None
        try:
            with self.db.lock:
                profile = ModelProfiles(self.config).get(target)
                if profile['protocol'] != 'paddlex_layout':
                    config = self.config.snapshot(profile)
            if config is not None:
                if held:
                    self._release_model(held.pop())
                if not self.model_slots.acquire(target, config.model_concurrency, timeout=config.queue_wait_seconds):
                    raise ServiceError('BUSY', '模型繁忙', 429)
        except Exception as exc:
            logging.warning('recheck_unavailable page_id=%s error=%s', page_id, type(exc).__name__)
            config = None
        if config is None:
            yield None
            return

        def call(question, image, max_tokens):
            config.prompt, config.max_tokens = question, max_tokens
            data = dict(image=qr_codes.data_url(image, 'image/jpeg'), filename='recheck', page=1, pages=1,
                        request_id=str(page_id))
            return self._recognize(data, len(image), self.slots, admitted=True, config=config, raw=True)[0]
        try:
            yield call, config.model_label
        finally:
            self._release_model(target)

    def _recheck(self, page_id, held, raw, angle, text, regions, module=recheck):
        """契约修订 30、33：勾稽不符或流水余额断开时用复核模型局部重读。未启用、无不符或模型不可用时返回 None。"""
        needed = (recheck.targets(text)[0] if module is recheck else
                  statement_recheck.breaks(statement_recheck.parse(text)))
        if not self._recheck_enabled() or not needed:
            return None
        with self._recheck_model(page_id, held) as model:
            if model is None:
                return None
            try:
                text, regions, review = module.run(text, regions, raw, angle, model[0])
            except Exception as exc:
                logging.warning('recheck_failed page_id=%s error=%s', page_id, type(exc).__name__)
                return None
            review['model'] = model[1]
        logging.info('recheck page_id=%s %s', page_id, json.dumps(review, ensure_ascii=False))
        return text, regions, review

    def _recheck_enabled(self):
        target = getattr(self.config, 'recheck_model_id', -1)
        return type(target) is int and target >= 0

    def _remember_angle(self, page_id, angle):
        with self.activity:
            self.angles.pop(page_id, None)
            if angle:
                self.angles[page_id] = angle
                if len(self.angles) > 5000:
                    self.angles.popitem(last=False)

    def _last_page(self, page_id, document_id):
        return not self.db.one("SELECT COUNT(*) n FROM pages WHERE document_id=? AND id<>? "
                               "AND status IN ('waiting','queued','recognizing')", (document_id, page_id))['n']

    def _cross_recheck(self, page_id, attempt, document_id, own, held):
        """契约修订 34：核对材料各相邻页的余额衔接，断开处重读。own 为尚未写入的本页结果；
        其他页直接写库（期间被改动过的不写）。返回 (记录列表或 None, 本页结果)。任何出错都不影响本页。"""
        records = []
        try:
            items = self.db.query('SELECT p.id,p.page_no,p.status,p.text,p.model_text,p.regions,p.version,p.image_path,'
                                  'p.image_mime,p.model_label,d.name FROM pages p JOIN documents d ON d.id=p.document_id '
                                  'WHERE p.document_id=? ORDER BY p.page_no', (document_id,))
            items = [dict(item) for item in items]
            for item in items:
                item['edited'] = item['text'] is not None and item['text'] != item['model_text']
                item['regions'] = json.loads(item['regions']) if item['regions'] else None
                item['angle'] = self.angles.get(item['id'])
                item['load'] = lambda item=item: self._page_image(item)
                if item['id'] == page_id:
                    item['status'] = own['status']
                    if not item['edited']:
                        item.update(text=own.get('text'), regions=own.get('regions'))
            statement_boundary.scan(items)
            broken = statement_boundary.targets(items)
            if not broken:
                return None, own
            with self._recheck_model(page_id, held) as model:
                if model is None:
                    return None, own
                for i in broken[:statement_boundary.MAX_BOUNDARIES]:
                    state = self.db.one('SELECT status,attempts FROM pages WHERE id=?', (page_id,))
                    if self.stopping.is_set() or state['status'] != 'recognizing' or state['attempts'] != attempt:
                        break      # 服务关闭、材料取消或本页已重新识别
                    pair = items[i:i + 2]
                    try:
                        results, record = statement_boundary.run(*pair, model[0])
                    except Exception as exc:
                        logging.warning('boundary_recheck_failed page_id=%s error=%s', page_id, type(exc).__name__)
                        break
                    record.update(model=model[1], breaks=len(broken))
                    if results and not self._save_boundary(page_id, attempt, pair, results, record, own):
                        record.update(result='conflict', reason='复核期间页面已被修改，未写回', applied=[])
                    elif results:
                        statement_boundary.scan(items)
                    records.append(record)
                    logging.info('boundary_recheck page_id=%s %s', page_id, json.dumps(record, ensure_ascii=False))
        except Exception as exc:
            logging.warning('boundary_recheck_failed page_id=%s error=%s', page_id, type(exc).__name__)
        return records or None, own

    def _page_image(self, item):
        """与识别时相同的页图（图片材料去白边），不遮二维码。"""
        return qr_codes.prepare(self.storage.read(item['image_path']), item['image_mime'],
                                trim=not str(item['name']).lower().endswith('.pdf'), mask=False)[0]

    def _save_boundary(self, page_id, attempt, pair, results, record, own):
        """两页一起写回：任一页已被人工修改、重新识别或取消时都不写，返回 False。"""
        changed = []
        for item, (text, regions) in zip(pair, results):
            if text != item['text']:
                changes = [c for c in record['applied'] if c['page'] == item['page_no']]
                note = '（跨页复核修正：' + '；'.join(_recheck_change(c) for c in changes[:3]) + (
                    ' 等' if len(changes) > 3 else '') + '）'
                changed.append((item, text, regions, note))
        with self.db.transaction():
            current = self.db.one('SELECT status,attempts,version FROM pages WHERE id=?', (page_id,))
            if self.closed.is_set() or current['status'] != 'recognizing' or current['attempts'] != attempt:
                return False
            for item in pair:
                row = self.db.one('SELECT version,status FROM pages WHERE id=?', (item['id'],))
                if row['version'] != item['version'] or item['id'] != page_id and row['status'] != item['status']:
                    return False
            for item, text, regions, note in changed:
                if item['id'] != page_id:
                    self.db.execute('UPDATE pages SET model_text=?,text=?,regions=?,model_label=?,version=version+1,'
                                    'updated_at=? WHERE id=?',
                                    (text, text, json.dumps(regions, ensure_ascii=False) if regions else None,
                                     (item['model_label'] or '') + note, now(), item['id']))
        for item, text, regions, note in changed:
            item.update(text=text, regions=regions)
            if item['id'] == page_id:
                own.update(text=text, regions=regions, note=own.get('note', '') + note)
            else:
                item.update(version=item['version'] + 1, model_label=(item['model_label'] or '') + note)
        return True

    def _extra_page(self, target, current, held, data, size, frame, prompt=None):
        if type(target) is not int or target < 0 or target == model_key(current)[0]:
            return None
        try:
            with self.db.lock:
                profile = ModelProfiles(self.config).get(target)
                if profile['protocol'] == 'paddlex_layout':
                    return None
                config = self.config.snapshot(profile)
            if (prompt or '').strip():
                config.prompt = prompt
            if held:
                self._release_model(held.pop())
            if not self.model_slots.acquire(target, config.model_concurrency, timeout=config.queue_wait_seconds):
                raise ServiceError('BUSY', '模型繁忙', 429)
            try:
                result = self._recognize(dict(data), size, self.slots, admitted=True, config=config, raw=True)
            finally:
                self._release_model(target)
            return config, self._page_result(*result, config, frame)
        except Exception as exc:
            logging.warning('extra_ocr_failed page_id=%s model_id=%s error=%s',
                            data['request_id'], target, type(exc).__name__)
            return None

    def _layout_config(self, page, routed, strategy=None):
        """复杂版面材料的调用配置；材料不走复杂版面或未配置服务时返回 None。
        按固定策略走版面分析而服务已被删除时明确报错，不静默改为常规识别（契约修订 24）。"""
        if not hasattr(self.config, 'snapshot'):
            return None
        if strategy is not None:
            if not strategy.get('layout'):
                return None
            layout_id = strategy.get('layout_model_id', -1)
        else:
            if not layout_state(self.db, page)['layout_mode']:
                return None
            layout_id = getattr(routed, 'layout_model_id', -1)
        if layout_id in (-1, None):
            return None
        try:
            profile = ModelProfiles(self.config).get(layout_id)
        except ServiceError:
            profile = None
        if not profile or profile['protocol'] != 'paddlex_layout':
            if strategy is not None:
                raise ServiceError('MODEL_UNAVAILABLE', '该材料所用版面分析服务已删除，请联系管理员', 409)
            return None
        config = self.config.snapshot(profile)
        config.model_label = '版面分析 · ' + profile['name'] if not config.mock else '模拟模式 · 版面分析'
        return config

    def _fallback_recognize(self, data, size, config, page_id):
        model_id, model_limit = model_key(config)
        if not self.model_slots.acquire(model_id, model_limit, timeout=self.config.queue_wait_seconds):
            raise ServiceError('BUSY', '识别服务繁忙，请稍后重试', 429, True)
        try:
            label = getattr(config, 'model_label', '默认模型 · ' + config.model) + '（版面分析失败，已按常规识别）'
            with self.db.transaction():
                self.db.execute('UPDATE pages SET model_label=? WHERE id=?', (label, page_id))
            text, finish, usage = self._recognize(data, size, self.slots, admitted=True, config=config, raw=True)
        finally:
            self._release_model(model_id)
        return text, 'layout_fallback' if finish == 'stop' else finish, usage

    def finish(self, page_id, page, attempt, started, error, text, finish, status, regions=None,
               new_label=None, compare_text=None, compare_label=None, trail=None, review=None, band_trail=None, across=None,
               stamp_trail=None):
        with self.db.transaction():
            current = self.db.one('SELECT * FROM pages WHERE id=?', (page_id,))
            if current['status'] != 'recognizing' or current['attempts'] != attempt:
                return
            latency = int((time.monotonic() - started) * 1000)
            if error:
                self.last_error = dict(code=error.code, time=now())
                self.db.execute("UPDATE pages SET regions=NULL,status='failed',error_code=?,error_message=?,latency_ms=?,"
                                'version=version+1,updated_at=? WHERE id=?',
                                (error.code, '识别失败，请重试或联系管理员', latency, now(), page_id))
            else:
                self.last_ok_at, self.last_error = now(), None
                unchanged = current['text'] == current['model_text'] or current['text'] is None
                self.db.execute('UPDATE pages SET model_label=COALESCE(?,model_label),compare_text=?,compare_label=?,'
                                'regions=?,status=?,model_text=?,text=?,finish_reason=?,latency_ms=?, '
                                'error_code=NULL,error_message=NULL,version=version+1,updated_at=? WHERE id=?',
                                (new_label, compare_text, compare_label, json.dumps(regions, ensure_ascii=False) if regions else None,
                                 status, text, text if unchanged else current['text'], finish, latency, now(), page_id))
            self.db.execute('UPDATE documents SET updated_at=? WHERE id=?',
                            (now(), page['document_id']))
            owner = self.db.one('SELECT * FROM users WHERE id=?', (page['user_id'],))
            audit.write(self.db, 'recognize_failed' if error else 'recognize_done', owner,
                        batch_id=page['batch_id'], document_id=page['document_id'], page_no=current['page_no'],
                        detail=dict({'code': error.code}, **({'boundary_recheck': across} if across else {})) if error else
                        dict({'status': status}, **({'table_retry': trail} if trail else {}),
                             **({'stamp_retry': stamp_trail} if stamp_trail else {}),
                             **({'recheck': review} if review else {}),
                             **({'band_retry': band_trail} if band_trail else {}),
                             **({'boundary_recheck': across} if across else {})))
