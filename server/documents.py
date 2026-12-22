"""Ownership, document projections and editable resource operations."""
import json
import difflib
import re

from . import account, audit, checks, excel_export, ledger
from .db import now
from .ocr_client import ServiceError


ABNORMAL_STATES = ('failed', 'truncated', 'empty', 'cancelled')
# Both projections and history filtering execute this same aggregate expression.
RECOGNITION_SQL = (
    "CASE WHEN COUNT(*)=0 OR SUM(status='waiting')=COUNT(*) THEN 'waiting' "
    "WHEN SUM(status IN ('waiting','queued','recognizing'))>0 THEN 'running' "
    "WHEN SUM(status IN {})>0 THEN 'needs' ELSE 'done' END".format(ABNORMAL_STATES))
KIND_SQL = "CASE WHEN lower(substr(d.name,-4))='.pdf' THEN 'pdf' ELSE 'image' END"


def load_strategy(doc):
    """契约修订 24：材料取得类别时固定的识别策略；旧材料没有时返回 None，按当前类别配置识别。"""
    raw = doc.get('strategy')
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def apply_override(db, doc_id, strategy, layout=None):
    """管理员指定了识别模型时，策略改用该模型及其自带提示词（类别提示词是按类别模型调的，换模型不适用）。
    指定的模型已删除则回到类别配置。layout 为 None 表示复杂版面取类别默认值：此时指定的模型优先，
    关掉类别默认的版面分析；只有上传或重识别时明确勾选的复杂版面才压过指定模型。"""
    row = db.one('SELECT model_override FROM documents WHERE id=?', (doc_id,))
    model_id = row and row['model_override']
    if strategy is None or model_id is None:
        return strategy
    profile = db.one('SELECT protocol FROM model_profiles WHERE id=?', (model_id,)) if model_id else {'protocol': None}
    if not profile or profile['protocol'] == 'paddlex_layout':
        return strategy
    result = dict(strategy, model_id=model_id, prompt='', model_source='admin')
    if layout is None:
        result.update(layout=False, layout_model_id=-1)
    return result


def save_strategy(db, settings, doc_id, category, layout=None):
    from .categories import Categories
    strategy = apply_override(db, doc_id, Categories(settings).strategy(category, layout), layout)
    db.execute('UPDATE documents SET strategy=? WHERE id=?',
               (json.dumps(strategy, ensure_ascii=False) if strategy else None, doc_id))
    return strategy


def layout_state(db, doc):
    """契约修订 23：本材料实际所用模式。用户设定优先，否则取当前类别的默认值（智能识别分类后自然跟随新类别）。"""
    strategy = load_strategy(doc)
    if strategy is not None:
        return dict(layout_mode=bool(strategy.get('layout')),
                    layout_source='user' if doc.get('layout_source') == 'user' else 'category')
    if doc.get('layout_source') == 'user' and doc.get('layout_mode') is not None:
        return dict(layout_mode=bool(doc['layout_mode']), layout_source='user')
    row = db.one('SELECT layout_mode FROM categories WHERE name=? AND enabled=1', (doc.get('category'),))
    return dict(layout_mode=bool(row and row['layout_mode']), layout_source='category')


# 契约修订 26：结果需复核的原因，供导出 JSON 与外部接口使用（参照主流文档解析服务的 warnings 列表）。
PAGE_WARNINGS = {
    'length': '模型输出达到长度上限，内容可能不完整',
    'near_limit': '模型输出接近长度上限，内容可能不完整',
    'repetition': '模型输出出现重复循环，已压缩，内容可能不完整',
    'loop_fallback': '原模型输出重复循环，本页已改用备用模型识别',
    'table_sparse': '表格内容疑似缺失，请对照原件核对或重新识别',
    'layout_fallback': '版面分析失败，本页已按常规识别',
    'band_split': '整页输出过长或循环，本页已自动分条带识别并拼接，请留意切缝处',
    'band_partial': '分条带识别后仍有部分条带不完整，请对照原件核对',
    'empty_merged_cell': '表格有空的合并单元格，请对照原件核对',
}


# 修订 26：表格里跨行或跨列的空单元格。实测（第 23 号材料第 1 页）版面分析偶尔把有字的合并格识别为空，
# 结构也随之错位；按当前正文判断，人工补上内容后提示随之消失。
EMPTY_MERGED_CELL = re.compile(r'<td\b[^>]*\b(?:rowspan|colspan)\s*=\s*"?0*(?:[2-9]|[1-9]\d+)\b[^>]*>\s*</td>', re.I)


def _has_empty_merged_cell(text):
    """表格首行的空合并格不算：真实材料里几乎都是跨页续表，左列标题在上一页（2026-12-07 实测 11 处中 9 处）。"""
    lower = text.lower()
    for match in EMPTY_MERGED_CELL.finditer(text):
        table = lower.rfind('<table', 0, match.start())
        row = lower.rfind('<tr', 0, match.start())
        if table < 0 or row < 0 or lower.find('<tr', table) != row:
            return True
    return False


def page_warnings(finish_reason, text=None):
    codes = ['length', 'repetition'] if finish_reason == 'length_repetition' else [finish_reason]
    if text and _has_empty_merged_cell(text):
        codes.append('empty_merged_cell')
    return [dict(code=code, message=PAGE_WARNINGS[code]) for code in codes if code in PAGE_WARNINGS]


def category_code(db, doc):
    strategy = load_strategy(doc)
    if strategy is None:
        strategy = db.one('SELECT code FROM categories WHERE name=?', (doc['category'],)) or {}
    return strategy.get('code')


def check_options(db, config, doc):
    """→ (流水核验, 财务报表核验, 表格合计核对)，次序同 checks.evaluate。"""
    strategy = load_strategy(doc)
    if strategy is None:
        strategy = db.one('SELECT code FROM categories WHERE name=?', (doc['category'],)) or {}
    bank = strategy.get('code') == 'bank_statement' and getattr(config, 'statement_check', True)
    enabled = getattr(config, 'financial_check', True)
    return bank, strategy.get('code') == 'financial_statement' and enabled, strategy.get('code') != 'bank_statement' and enabled


# 契约修订 41：一次合并导出的总页数上限，防止文件过大、生成过久。
MERGE_PAGES = 2000
FILE_HASH = re.compile(r'[0-9a-f]{64}')
DUPLICATE_FILES = 500      # 一次最多查这么多个文件


def document_checks(db, config, doc, pages):
    return checks.evaluate(pages, *check_options(db, config, doc))


def fail(code='BAD_REQUEST', message='请求参数无效', status=400):
    raise ServiceError(code, message, status)


class Documents:
    def __init__(self, db, worker):
        self.db, self.worker = db, worker

    def get(self, document_id, user, edit=False):
        doc = self.db.one('SELECT d.*,b.status AS batch_status,u.username,u.display_name FROM documents d '
                          'JOIN batches b ON b.id=d.batch_id JOIN users u ON u.id=d.user_id '
                          'WHERE d.id=? AND d.deleted_at IS NULL', (document_id,))
        if not doc or (doc['user_id'] != user['id'] and user['role'] != 'admin'):
            fail('NOT_FOUND', '材料不存在', 404)
        doc['editable'] = doc['user_id'] == user['id'] and not doc['deleted_at']
        if edit and not doc['editable']:
            fail('FORBIDDEN', '材料只读，不能修改', 403)
        return doc

    def page(self, doc, number):
        page = self.db.one('SELECT * FROM pages WHERE document_id=? AND page_no=?', (doc['id'], number))
        if not page:
            fail('NOT_FOUND', '页不存在', 404)
        return page

    def summary(self, doc, user, detail=False):
        from .classify import projection
        pages = self.db.query('SELECT * FROM pages WHERE document_id=? ORDER BY page_no', (doc['id'],))
        states = [p['status'] for p in pages]
        recognition = self.db.one('SELECT ' + RECOGNITION_SQL + ' recognition FROM pages WHERE document_id=?',
                                  (doc['id'],))['recognition']
        keys = ('id', 'batch_id', 'name', 'category', 'page_count', 'review_status', 'export_count',
                'created_at', 'updated_at', 'version', 'username', 'display_name', 'batch_status')
        result = {key: doc[key] for key in keys if key in doc}
        result.update(recognition=recognition, classification=projection(doc, getattr(self.worker, 'config', None)),
                      favorite=self.db.one('SELECT 1 FROM favorites WHERE user_id=? AND document_id=?',
                                           (user['id'], doc['id'])) is not None,
                      kind='pdf' if doc['name'].lower().endswith('.pdf') else 'image',
                      pages_done=states.count('done'), pages_failed=sum(s in ABNORMAL_STATES for s in states),
                      split_status=doc.get('split_status'), split_done=doc.get('split_done', 0),
                      split_error=doc.get('split_error'),
                      **layout_state(self.db, doc),
                      image_purged=any(p['image_purged_at'] for p in pages),
                      ledger=category_code(self.db, doc) == 'bank_statement',
                      editable=doc['user_id'] == user['id'] and not doc['deleted_at'])
        if detail:
            warnings = document_checks(self.db, self.worker.config, doc, pages)
            if result['ledger']:
                result['account'] = account.extract(pages)
            result.update(fields=json.loads(doc['fields_json']), checklist=json.loads(doc['checklist_json']),
                          pages=[self.project_page(p, w) for p, w in zip(pages, warnings)])
        return result

    def ledger(self, doc):
        """契约修订 32：银行流水跨页合并（只读，按当前正文计算）。"""
        if category_code(self.db, doc) != 'bank_statement':
            fail('NOT_SUPPORTED', '只有银行流水类材料可以合并交易明细', 409)
        pages = self.db.query('SELECT page_no,text,status FROM pages WHERE document_id=? ORDER BY page_no', (doc['id'],))
        return ledger.merge(pages)

    def workbook(self, document_id, user):
        """契约修订 38：按当前正文生成 Excel。权限同查看材料。"""
        with self.db.lock:
            source = self._workbook_source(self.get(document_id, user))
        return excel_export.build(*self._with_warnings(*source), now()[:19].replace('T', ' '))

    def _workbook_source(self, doc):
        pages = self.db.query('SELECT page_no,text,compare_text,status,finish_reason FROM pages '
                              'WHERE document_id=? ORDER BY page_no', (doc['id'],))
        return (doc, pages, check_options(self.db, self.worker.config, doc),
                category_code(self.db, doc) == 'bank_statement')

    @staticmethod
    def _with_warnings(doc, pages, options, bank):
        warnings = [page_warnings(page['finish_reason'], page['text']) + found
                    for page, found in zip(pages, checks.evaluate(pages, *options))]
        return doc, pages, warnings, bank

    def merge_documents(self, ids, user):
        """契约修订 41：合并导出的材料（按所给次序）。份数、权限和识别状态不符时整体拒绝。"""
        limit = getattr(self.worker.config, 'export_merge_limit', 20)
        if len(set(ids)) != len(ids) or len(ids) < 2:
            fail('BAD_REQUEST', '请选择两份以上的材料')
        if len(ids) > limit:
            fail('TOO_LARGE', '一次最多合并 {} 份材料'.format(limit), 413)
        chosen = []
        for document_id in ids:
            try:
                doc = self.get(document_id, user)
            except ServiceError:
                fail('NOT_FOUND', '所选材料中有已删除或无权查看的，请刷新后重新选择', 404)
            state = self.db.one('SELECT ' + RECOGNITION_SQL + ' recognition FROM pages WHERE document_id=?', (doc['id'],))
            if state['recognition'] in ('waiting', 'running'):
                fail('NOT_READY', '“{}”还没有识别完，请稍后再合并导出'.format(doc['name']), 409)
            chosen.append(doc)
        if sum(doc['page_count'] or 0 for doc in chosen) > MERGE_PAGES:
            fail('TOO_LARGE', '所选材料合计超过 {} 页，请分次导出'.format(MERGE_PAGES), 413)
        return chosen

    def _merge_materials(self, ids, user):
        with self.db.lock:
            sources = [self._workbook_source(doc) for doc in self.merge_documents(ids, user)]
        return excel_export.collect([self._with_warnings(*source) for source in sources])

    def merge_check(self, ids, user):
        """导出前的提醒：未核对、有疑点、未完整识别的材料和疑似重复的交易。"""
        return excel_export.merge_summary(self._merge_materials(ids, user))

    def merged_workbook(self, ids, user):
        return excel_export.build_merged(self._merge_materials(ids, user), now()[:19].replace('T', ' '))

    def page_detail(self, page):
        doc = self.db.one('SELECT category,strategy FROM documents WHERE id=?', (page['document_id'],))
        bank, financial, totals = check_options(self.db, self.worker.config, doc)
        # 合计提示记在合计所在页，本页没有合计行就不必取全部页。
        totals = totals and bool(re.search(r'[合总]\s*计', page['text'] or ''))
        if financial or totals:
            pages = self.db.query('SELECT page_no,text,status FROM pages WHERE document_id=? AND page_no<>?',
                                  (page['document_id'], page['page_no']))
            pages = sorted([*pages, page], key=lambda p: p['page_no'])
            groups = checks.evaluate(pages, bank, financial, totals)
            return self.project_page(page, groups[pages.index(page)])
        previous = self.db.one('SELECT page_no,text,status FROM pages WHERE document_id=? AND page_no=?',
                               (page['document_id'], page['page_no'] - 1))
        pages = [previous, page] if previous else [page]
        return self.project_page(page, checks.evaluate(pages, bank)[-1])

    @staticmethod
    def project_page(page, warnings=()):
        keys = ('id', 'page_no', 'status', 'finish_reason', 'latency_ms', 'error_code', 'error_message', 'attempts', 'version', 'model_label')
        result = {key: page[key] for key in keys}
        result['warnings'] = page_warnings(page['finish_reason'], page['text']) + list(warnings)
        regions = None
        if page['text'] == page['model_text'] and page.get('regions'):
            try:
                stored = json.loads(page['regions'])
            except (ValueError, TypeError):
                stored = None
            if isinstance(stored, list) and stored:
                regions = stored
        result.update(text=page['text'] or '', model_text=page['model_text'] or '',
                      regions=regions,
                      model_text_changed=(page['text'] or '') != (page['model_text'] or ''),
                      image_url='/api/pages/{}/image'.format(page['id']) if page['image_path'] else None,
                      image_purged=bool(page['image_purged_at']))
        return result

    def current(self, user, ip, stamp=None):
        stamp = stamp or now()
        batch = self.db.one("SELECT * FROM batches WHERE user_id=? AND status='open' ORDER BY id DESC LIMIT 1", (user['id'],))
        if batch and user.get('kind') == 'service' and batch['created_at'][:10] != stamp[:10]:
            self.db.execute("UPDATE batches SET status='closed',closed_at=? WHERE id=?", (stamp, batch['id']))
            audit.write(self.db, 'batch_close', user, ip, batch_id=batch['id'])
            batch = None
        if not batch:
            cursor = self.db.execute("INSERT INTO batches(user_id,status,created_at) VALUES(?,'open',?)", (user['id'], stamp))
            batch = self.db.one('SELECT * FROM batches WHERE id=?', (cursor.lastrowid,))
            audit.write(self.db, 'batch_open', user, ip, batch_id=batch['id'])
        return batch

    def event(self, action, doc, user, ip, page=None, detail=None):
        # 这些事件与重识别请求或分段结果在同一事务内提交。
        if action == 'recognize_request':
            self.db.execute("UPDATE pages SET compare_text=NULL,compare_label=NULL "
                            "WHERE document_id=? AND status='queued'", (doc['id'],))
        elif action == 'recognize_split':
            self.db.execute('UPDATE pages SET compare_text=NULL,compare_label=NULL WHERE id=?', (page['id'],))
        audit.write(self.db, action, user, ip, batch_id=doc['batch_id'], document_id=doc['id'],
                    page_no=page['page_no'] if page else None, detail=detail)

    def check_version(self, data, resource, doc, user):
        if type(data.get('version')) is not int:
            fail()
        if data['version'] != resource['version']:
            error = ServiceError('CONFLICT', '版本冲突，请读取最新材料', 409)
            error.document = self.summary(self.get(doc['id'], user), user, True)
            raise error

    def touch(self, doc):
        self.db.execute('UPDATE documents SET version=version+1,updated_at=? WHERE id=?', (now(), doc['id']))

    def reset_review(self, doc, user, ip, touch=True):
        if doc['review_status'] == 'reviewed':
            changed = self.db.execute("UPDATE documents SET review_status='pending',reviewed_at=NULL "
                                      "WHERE id=? AND review_status='reviewed'", (doc['id'],)).rowcount
            if not changed:
                return
            self.event('review_reset', doc, user, ip)
            if touch:
                self.touch(doc)

    def store_page(self, doc, page, raw_size, mime, staged, storage, user, ip):
        temporary, path, sha = staged
        routed = doc['category_status'] in (None, 'routed')
        if doc['category_status'] == 'awaiting' and page['page_no'] == 1 and sha != page['image_sha256']:
            self.db.execute("UPDATE documents SET category_status='classifying',classify_result=NULL,"
                            "version=version+1,updated_at=? WHERE id=?", (now(), doc['id']))
            doc['category_status'] = 'classifying'
        self.db.execute("UPDATE pages SET image_path=?,image_mime=?,image_bytes=?,image_sha256=?,image_purged_at=NULL,compare_text=NULL,compare_label=NULL,"
                        "status=?,version=version+1,updated_at=? WHERE id=?",
                        (path, mime, raw_size, sha, 'queued' if routed else 'waiting', now(), page['id']))
        self.reset_review(doc, user, ip)
        self.event('page_upload', doc, user, ip, page)
        storage.commit(temporary, path)
        return routed

    def duplicates(self, hashes, user):
        """契约修订 46：本人未删除、内容与这些文件相同的材料，每个文件给最近一份。没传上原件的不算。"""
        if (not isinstance(hashes, list) or not 1 <= len(hashes) <= DUPLICATE_FILES or
                not all(isinstance(h, str) and FILE_HASH.fullmatch(h) for h in hashes)):
            fail()
        found = []
        for file_hash in dict.fromkeys(hashes):
            rows = self.db.query(
                "SELECT id,name,category,page_count,review_status,created_at FROM documents d WHERE user_id=? AND file_sha256=? "
                "AND deleted_at IS NULL AND (split_status IN ('queued','splitting') OR EXISTS(SELECT 1 FROM pages p "
                'WHERE p.document_id=d.id AND (p.image_path IS NOT NULL OR p.image_purged_at IS NOT NULL))) ORDER BY id DESC',
                (user['id'], file_hash))
            if rows:
                state = self.db.one('SELECT ' + RECOGNITION_SQL + ' recognition FROM pages WHERE document_id=?', (rows[0]['id'],))
                found.append(dict(sha256=file_hash, count=len(rows), document=dict(rows[0], recognition=state['recognition'])))
        return found

    def create(self, data, user, ip, config, api_client_id=None, external_id=None):
        if hasattr(config, 'snapshot'):
            config = config.snapshot()
        count = data.get('page_count')
        # 契约修订 20：server_split 时先建材料，页数在服务器收到整份 PDF 后确定。
        server_split = data.get('server_split') is True
        if server_split:
            from . import pdf_render
            if not pdf_render.available():
                fail('PDF_NOT_SUPPORTED', '服务器未安装 PDF 拆分组件')
            if count is not None and (type(count) is not int or count < 1):
                fail()
        elif type(count) is not int or count < 1:
            fail()
        if count is not None and count > config.max_pages:
            fail('TOO_LARGE', '页数超过限制', 413)
        if server_split:
            count = 0
        name, category = data.get('name'), data.get('category', '未分类')
        if not isinstance(name, str) or not name.strip() or len(name) > 1024 or not isinstance(category, str) or len(category) > 256:
            fail()
        file_hash = data.get('file_sha256')
        if file_hash is not None and not (isinstance(file_hash, str) and FILE_HASH.fullmatch(file_hash)):
            fail()
        note = data.get('note', '')
        if not isinstance(note, str) or len(note.strip()) > 200:
            fail('BAD_REQUEST', '补充说明最多 200 字')
        # 契约修订 23：layout 省略时跟随类别默认值（识别时按当时类别判断），显式给出则固定为用户设定。
        layout = data.get('layout')
        if layout is not None and type(layout) is not bool:
            fail()
        # 只有管理员可指定识别模型（0 为内置模型）；经办人、对外接口一律按类别。
        model_override = data.get('model_id')
        if model_override is not None:
            if user.get('role') != 'admin' or user.get('kind', 'person') != 'person':
                fail('FORBIDDEN', '只有管理员可以指定识别模型', 403)
            if type(model_override) is not int or model_override < 0:
                fail()
            if model_override:
                row = self.db.one('SELECT protocol FROM model_profiles WHERE id=?', (model_override,))
                if not row or row['protocol'] == 'paddlex_layout':
                    fail('BAD_REQUEST', '所选识别模型不存在')
        category_status = 'routed'
        if category == '智能识别':
            if config.classify_enabled and self.db.one('SELECT id FROM categories WHERE enabled=1 LIMIT 1'):
                category_status = 'classifying'
            else:
                category = data.get('file_category') or '未分类'
                if not isinstance(category, str) or not category.strip() or len(category) > 256 or category == '智能识别':
                    fail()
        stamp = now()
        batch = self.current(user, ip, stamp)
        if user.get('kind') != 'service':
            usage = self.db.one('SELECT COUNT(*) n,COALESCE(SUM(page_count),0) pages FROM documents '
                                'WHERE user_id=? AND substr(created_at,1,10)=? AND deleted_at IS NULL',
                                (user['id'], stamp[:10]))
            if usage['n'] >= config.max_documents_per_batch or usage['pages'] + count > config.max_pages_per_batch:
                fail('QUOTA_EXCEEDED', '今日新建材料份数或页数超过限制，请明日重试或联系管理员', 413)
        cursor = self.db.execute('INSERT INTO documents(batch_id,user_id,name,category,page_count,created_at,updated_at,'
                                 'category_status,category_source,user_note,api_client_id,external_id,split_status,layout_mode,layout_source,'
                                 'model_override,file_sha256) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                                 (batch['id'], user['id'], name, category, count, stamp, stamp, category_status,
                                  'user' if category_status == 'routed' else None, note.strip() or None, api_client_id, external_id,
                                  'uploading' if server_split else None,
                                  None if layout is None else int(layout), None if layout is None else 'user',
                                  model_override, file_hash))
        document_id = cursor.lastrowid
        if category_status == 'routed':
            save_strategy(self.db, self.worker.config, document_id, category, layout)
        for number in range(1, count + 1):
            self.db.execute("INSERT INTO pages(document_id,page_no,status,updated_at) VALUES(?,?,'waiting',?)",
                            (document_id, number, stamp))
        doc = self.get(document_id, user)
        self.event('api_job_create' if api_client_id is not None else 'document_create', doc, user, ip)
        if api_client_id is not None:
            return doc
        return self.summary(doc, user, True)

    def update(self, doc, data, user, ip):
        self.check_version(data, doc, doc, user)
        changed = False
        for key, column in [('name', 'name'), ('category', 'category'), ('fields', 'fields_json'), ('checklist', 'checklist_json')]:
            if key not in data:
                continue
            value = data[key]
            if key in ('name', 'category'):
                if not isinstance(value, str) or not value.strip() or len(value) > 1024:
                    fail()
            else:
                if not isinstance(value, list) or len(value) > (200 if key == 'fields' else 50):
                    fail()
                for item in value:
                    if key == 'checklist':
                        # 契约修订 5：核对清单为已勾选项名称的字符串数组。
                        if not isinstance(item, str) or len(item) > 64:
                            fail()
                        continue
                    if not isinstance(item, dict):
                        fail()
                    for field, limit in (('key', 64), ('label', 64), ('value', 2000)):
                        if field in item and (not isinstance(item[field], str) or len(item[field]) > limit):
                            fail()
                value = json.dumps(value, ensure_ascii=False)
            if value == doc[column]:
                continue
            if key == 'category':
                self.require_routed(doc)
                if value == '智能识别':
                    fail()
                # 智能判断或问答确认的类别被人工改掉时留痕，供运行状态统计改正率。
                if doc.get('category_source') in ('model', 'answered'):
                    self.event('classify_corrected', doc, user, ip,
                               detail=dict(source=doc['category_source'], from_category=doc['category'], to=value))
                self.db.execute("UPDATE documents SET category_source='user',classify_result=NULL WHERE id=?",
                                (doc['id'],))
            changed = True
            # Column is selected exclusively from the literal whitelist above.
            self.db.execute('UPDATE documents SET ' + column + '=? WHERE id=?', (value, doc['id']))
            if key == 'category':
                user_layout = bool(doc['layout_mode']) if doc.get('layout_source') == 'user' else None
                save_strategy(self.db, self.worker.config, doc['id'], value, user_layout)
                self.event('category_change', doc, user, ip)
            if key in ('fields', 'checklist'):
                changes = []
                before = json.loads(doc[column])
                if key == 'fields':
                    def entries(items):
                        return {str(item.get('name', item.get('key', index))): item.get('value', '')
                                for index, item in enumerate(items) if isinstance(item, dict)}
                    old, new = entries(before), entries(data[key])
                    for name in sorted(set(old) | set(new)):
                        if old.get(name) != new.get(name):
                            changes.append({'name': name[:64], 'old': str(old.get(name, ''))[:6] + '…',
                                            'new': str(new.get(name, ''))[:6] + '…'})
                self.event('fields_update', doc, user, ip, detail={'kind': key, 'count': len(data[key]), 'changes': changes})
                # The material update below increments once, including a review reset.
                self.reset_review(doc, user, ip, touch=False)
        if changed:
            self.touch(doc)
        return self.summary(self.get(doc['id'], user), user, True)

    @staticmethod
    def require_routed(doc):
        if doc.get('category_status') not in (None, 'routed'):
            fail('CONFLICT', '请先确认材料类别', 409)

    def save_text(self, doc, page, text, user, ip, restore=False):
        if not isinstance(text, str):
            fail()
        old = page['text'] or ''
        self.db.execute('UPDATE pages SET text=?,version=version+1,updated_at=? WHERE id=?', (text, now(), page['id']))
        self.reset_review(doc, user, ip)
        added, removed = 0, 0
        for tag, left, right, new_left, new_right in difflib.SequenceMatcher(
                a=old.splitlines(), b=text.splitlines(), autojunk=False).get_opcodes():
            if tag in ('replace', 'delete'):
                removed += right - left
            if tag in ('replace', 'insert'):
                added += new_right - new_left
        self.event('text_restore' if restore else 'text_edit', doc, user, ip, page,
                   {'before_chars': len(old), 'after_chars': len(text),
                    'added_lines': added, 'removed_lines': removed})
        return self.page_detail(self.page(doc, page['page_no']))

    def reorder(self, doc, data, user, ip):
        self.require_routed(doc)
        self.check_version(data, doc, doc, user)
        ids = data.get('page_ids')
        pages = self.db.query('SELECT id,page_no FROM pages WHERE document_id=?', (doc['id'],))
        if (not isinstance(ids, list) or any(type(value) is not int for value in ids)
                or len(ids) != len(pages) or set(ids) != {p['id'] for p in pages}):
            fail()
        if ids == [p['id'] for p in sorted(pages, key=lambda p: p['page_no'])]:
            return self.summary(doc, user, True)
        # Move every row out of the positive range before assigning the permutation.
        # The surrounding transaction preserves the UNIQUE(document_id,page_no) key.
        self.db.execute('UPDATE pages SET page_no=-page_no WHERE document_id=?', (doc['id'],))
        for number, page_id in enumerate(ids, 1):
            self.db.execute('UPDATE pages SET page_no=?,version=version+1,updated_at=? WHERE id=?',
                            (number, now(), page_id))
        self.reset_review(doc, user, ip, touch=False)
        self.touch(doc)
        self.event('page_reorder', doc, user, ip)
        return self.summary(self.get(doc['id'], user), user, True)
