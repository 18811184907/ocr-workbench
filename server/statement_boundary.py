"""契约修订 34：银行流水跨页余额断开时的局部复核。

相邻两页“前页末笔余额＋后页首笔金额≠后页首笔余额”时，先重读后页开头，仍接不上再重读前页末尾。
候选改动为改首末笔的金额或余额、补后页首笔之前或前页末笔之后的漏行；只采用能让这处接上、
且两页页内断开处和核验提示都不增加的最少改动，否则不改正文。
"""
import itertools
import re
import time

from . import ledger, pdf_render
from . import statement_recheck as sr

MAX_BOUNDARIES = 5
MAX_CANDIDATES = 12
EDGE = .4          # 每次重读最多取的页高
READABLE = ('done', 'truncated')


def scan(items):
    """items 按页码升序（page_no、status、text）。逐页解析并沿用上一页表头（规则同修订 32），写入 rows、inherited。"""
    header, previous = None, None
    for item in items:
        if previous is None or item['page_no'] != previous['page_no'] + 1 or previous['status'] != 'done':
            header = None
        item['inherited'] = header
        item['rows'], header = sr.scan(item['text'] or '', header) if item['status'] in READABLE else ([], None)
        previous = item
    return items


def _same(a, b):
    return (a['key'], a['amount'], a['balance']) == (b['key'], b['amount'], b['balance'])


def first_break(before, after):
    """后页中与前页末笔接不上的那一笔的序号；接得上或无从核对时返回 None。后页首笔与前页末笔重复时看下一笔。"""
    if not before or not after:
        return None
    first = 1 if _same(before[-1], after[0]) else 0
    if first >= len(after) or before[-1]['balance'] + after[first]['amount'] == after[first]['balance']:
        return None
    return first


def _running(before, after):
    """两页内的余额是否大体逐笔递推；倒序排列等不适用的流水不逐处重读。"""
    pairs = max(0, len(before) - 1) + max(0, len(after) - 1)
    return 2 * (len(sr.breaks(before)) + len(sr.breaks(after))) <= pairs


def targets(items):
    """需要重读的相邻页 → [序号 i]，表示 items[i] 与 items[i+1] 之间断开。人工改过的页不处理。"""
    found = []
    for i, (before, after) in enumerate(zip(items, items[1:])):
        if after['page_no'] == before['page_no'] + 1 and not before['edited'] and not after['edited'] and \
                first_break(before['rows'], after['rows']) is not None and _running(before['rows'], after['rows']):
            found.append(i)
    return found


def _read(item, index, tail, call):
    """重读首笔及其以上（tail 为假）或末笔及其以下。返回 (交易行, 出错说明)。"""
    row = item['rows'][index]
    raw = item['load']()
    page = pdf_render.upright_jpeg(raw, item['angle'])
    if page is None:
        return [], '缺少图像处理组件或图片无法处理'
    label = sr._label(row)
    box = sr._boxes(call(sr.GROUND_PROMPT.format(items=label), page[0], 1024), [label]).get(label)
    if box is None:
        return [], '未定位'
    top, bottom = (box[1], min(1.0, box[1] + EDGE)) if tail else (max(0.0, box[3] - EDGE), box[3])
    image = pdf_render.band_jpeg(raw, item['angle'], [0.0, top, 1.0, bottom], band=(bottom - top) / 2 + .03)
    if image is None:
        return [], '图片无法处理'
    return sr.reread_rows(call(sr.ROWS_PROMPT.format(header=' | '.join(row['header'])), image, 2048), row['header']), None


def candidates(rows, index, tail, reread):
    """重读行与原识别比对 → 候选改动（格式同 statement_recheck._apply）。
    同一秒可能有多笔交易，金额、余额都不同的不当作误读，按漏行处理。"""
    anchor = rows[index]
    position = next((i for i, r in enumerate(reread) if _same(r, anchor)), None)
    found = []
    if position is None:
        position = next((i for i, r in enumerate(reread) if r['key'] == anchor['key'] and
                         (r['amount'] == anchor['amount']) != (r['balance'] == anchor['balance'])), None)
        if position is not None:
            field = 'balance' if reread[position]['amount'] == anchor['amount'] else 'amount'
            found.append(('value', index, field, reread[position][field + '_raw']))
    if position is None:
        outside = reread
    else:
        outside = reread[position + 1:] if tail else reread[:position]
    width = len(anchor['cells'])
    for row in outside:
        if not any(_same(row, known) for known in rows):
            found.append(('append' if tail else 'insert', index, (row['cells'] + [''] * width)[:width]))
    return found


def _try(before, after, picked):
    """在两页上试用一组改动；接上且不带来新问题时返回两页的 [(正文, 定位), …]，否则 None。"""
    results, rows = [], []
    for side, item in enumerate((before, after)):
        changes = [change for where, change in picked if where == side]
        if not changes:
            results.append((item['text'], item['regions']))
            rows.append(item['rows'])
            continue
        applied = sr._apply(item['text'], item['regions'], item['rows'], changes)
        if applied is None:
            return None
        new = sr.parse(applied[0], item['inherited'])
        if len(new) != len(item['rows']) + sum(change[0] != 'value' for change in changes) or \
                len(sr.breaks(new)) > len(sr.breaks(item['rows'])) or sr.score(applied[0]) > sr.score(item['text']):
            return None
        results.append(applied)
        rows.append(new)
    return results if first_break(*rows) is None else None


def _solve(before, after, found):
    groups = []
    if len(found) <= MAX_CANDIDATES:
        groups = [group for size in range(1, min(len(found), sr.MAX_CHANGES) + 1)
                  for group in itertools.combinations(found, size)]
    # 整段漏读的行数可能超过逐个组合的上限，另试一次全部补回。
    missing = tuple(item for item in found if item[1][0] != 'value')
    if len(missing) > sr.MAX_CHANGES or missing and not groups:
        groups.append(missing)
    for group in groups:
        results = _try(before, after, group)
        if results:
            return group, results
    return None


def run(before, after, call):
    """before、after 为 scan 过的相邻两页，另含 regions、angle、load（取原图）。
    返回 (两页的 [(正文, 定位)] 或 None, 记录)；记录 result 含义同修订 30。"""
    started = time.monotonic()
    record = dict(kind='statement_boundary', pages=[before['page_no'], after['page_no']], reads=[], applied=[])

    def done(result, reason, results=None):
        record.update(result=result, reason=reason, ms=int((time.monotonic() - started) * 1000))
        return results, record

    found, read = [], 0
    for side, item in ((1, after), (0, before)):
        index = len(item['rows']) - 1 if side == 0 else first_break(before['rows'], after['rows'])
        reread, error = _read(item, index, side == 0, call)
        record['reads'].append(dict(page=item['page_no'], **(dict(error=error) if error else dict(rows=len(reread)))))
        read += bool(reread)
        fresh = [(side, change) for change in candidates(item['rows'], index, side == 0, reread)]
        found += fresh
        solved = _solve(before, after, found) if fresh else None
        if solved:
            group, results = solved
            for where, change in group:
                entry = sr._describe((before, after)[where]['rows'], change)
                record['applied'].append(dict(entry, page=(before, after)[where]['page_no']))
            return done('corrected', '按复核重读修正 {} 处后两页余额接上'.format(len(group)), results)
    if not read:
        return done('failed', '复核模型未能定位或重读交易行')
    if not found:
        return done('unchanged', '重读结果与原识别一致，可能是原件缺页、换账户或扫描缺损，请人工核对')
    return done('unresolved', '重读值无法使两页余额接上，保留原识别结果，请人工核对')
