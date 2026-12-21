"""契约修订 33：银行流水余额不连续时的局部复核。

对本页内余额断开处（上一笔余额＋本笔金额≠本笔余额）：复核模型先在转正整页图上定位断点前后两笔所在的行，
裁出这一段放大，按原表列名重抄其中的交易行。重抄结果与原识别比对，得到候选改动（改金额、改余额、补漏行），
取能让本页余额全部接上、且笔数合计等核验提示不增加的最少改动写回；找不到时不改正文，交人工核对。
"""
import itertools
import json
import re
import time

from . import checks, ledger, pdf_render

MAX_BREAKS = 3
MAX_CHANGES = 4
CODES = ('check_balance', 'check_sum', 'check_count')
GROUND_PROMPT = ('在图中的银行流水表格里找出下列交易行（以日期时间和后一列内容标识），返回 JSON 数组，'
                 '每项形如 {{"item":标识,"bbox_2d":[x1,y1,x2,y2]}}，bbox 覆盖该行整行，坐标按 0–1000 相对图片宽高。'
                 '交易行：{items}。只输出 JSON。')
ROWS_PROMPT = ('图中是银行流水表格的一段。请按下列列名，用 Markdown 表格（含表头）逐行抄写图中所有以日期开头的交易行：'
               '{header}。忽略交易行下方的附言、对方户名等续行；金额照原样抄写，保留正负号；看不清的格留空。只输出表格。')


def parse(text):
    """本页交易行 → [dict(date_cell, key, amount, balance, amount_raw, balance_raw, header, cells)]，按出现顺序。"""
    rows, mapping, header = [], None, None
    for line in checks._rows(checks.visible(text)):
        if not line.strip() or re.fullmatch(r'[\s|:\-]+', line):
            continue
        cells = ledger._cells(line)
        found = ledger._header(cells)
        if found:
            mapping, header = found, [c for c in cells]
            continue
        cells = ledger._align(cells, line, mapping)
        row = ledger._transaction(cells, line, mapping)
        if not row or mapping is None:
            continue
        index = {field: i for i, field in mapping.items()}
        if 'balance' not in index or 'amount' not in index or max(index['balance'], index['amount']) >= len(cells):
            continue
        rows.append(dict(cells=cells, header=header, date_cell=cells[index.get('date', 0)],
                         second=cells[index.get('date', 0) + 1] if index.get('date', 0) + 1 < len(cells) else '',
                         key=_key(row), amount=row['amount'], balance=row['balance'],
                         amount_raw=cells[index['amount']], balance_raw=cells[index['balance']]))
    return rows


def _key(row):
    """页内比对用：时间加日期末四位（月日），扫描截边时日期前几位可能缺失。"""
    digits = re.sub(r'\D', '', row['date'])
    return digits[-4:], row['time']


def breaks(rows):
    return [i for i in range(1, len(rows)) if rows[i - 1]['balance'] + rows[i]['amount'] != rows[i]['balance']]


def score(text):
    groups = checks.evaluate([dict(page_no=1, text=text, status='done')], True)
    return sum(w['code'] in CODES for w in groups[0])


def _label(row):
    return ' '.join(part for part in (row['date_cell'], row['second']) if part)


def _compact(value):
    return re.sub(r'\s+', '', str(value))


def _boxes(reply, labels):
    """复核模型的定位结果 → {标识: [x0,y0,x1,y1]}，按标识文字对应；模型抄错标识时按返回顺序对应。"""
    match = re.search(r'\[.*\]', reply or '', re.S)
    if not match:
        return {}
    try:
        items = json.loads(match.group(0))
    except ValueError:
        return {}
    found, ordered = {}, []
    for item in items if isinstance(items, list) else []:
        box = item.get('bbox_2d') if isinstance(item, dict) else None
        if not (isinstance(box, list) and len(box) == 4 and all(type(v) in (int, float) and 0 <= v <= 1000 for v in box)
                and box[2] > box[0] and box[3] > box[1]):
            continue
        box = [v / 1000.0 for v in box]
        ordered.append(box)
        name = _compact(item.get('item', ''))
        label = next((l for l in labels if l not in found and name and (_compact(l) in name or name in _compact(l))),
                     None)
        if label:
            found[label] = box
    if not found and len(ordered) == len(labels):
        found = dict(zip(labels, ordered))
    return found


def reread_rows(reply, header):
    """重抄结果按原表头解析，返回交易行（同 parse 的结构，cells 为模型抄写的单元格）。"""
    lines = [line for line in (reply or '').splitlines() if '|' in line]
    if not lines:
        return []
    if not ledger._header(ledger._cells(lines[0])):
        lines.insert(0, '| ' + ' | '.join(header) + ' |')
    return parse('\n'.join(lines))


def _row_span(text, row, nth):
    """row 在原文中的 (起, 止)：第 nth 次出现的日期格到该行结束（换行或 </tr>）。"""
    start = -1
    pattern = re.compile(r'(?<![\d])' + re.escape(row['date_cell']) + r'(?![\d])')
    for count, match in enumerate(pattern.finditer(text)):
        if count == nth:
            start = match.start()
            break
    if start < 0:
        return None
    ends = [p for p in (text.find('\n', start), text.lower().find('</tr>', start)) if p >= 0]
    return start, min(ends) if ends else len(text)


def _nth(rows, index):
    return sum(1 for r in rows[:index] if r['date_cell'] == rows[index]['date_cell'])


def _splice(text, regions, start, end, new):
    """把 text[start:end] 换成 new，原件定位的字符偏移随之平移。"""
    delta = len(new) - (end - start)
    if regions:
        regions = [dict(region) for region in regions]
        for region in regions:
            if region['start'] >= end:
                region['start'] += delta
            elif region['start'] > start:
                region['start'] = start
            if region['end'] >= end:
                region['end'] += delta
            elif region['end'] > start:
                region['end'] = start + len(new)
    return text[:start] + new + text[end:], regions


def _apply(text, regions, rows, changes):
    """changes：('value', 行号, 'amount'|'balance', 新原文) 或 ('insert', 行号, 单元格列表)（插在该行之前）。
    按原文位置从后往前改；任一处找不到返回 None。"""
    located = []
    for change in changes:
        index = change[1]
        span = _row_span(text, rows[index], _nth(rows, index))
        if span is None:
            return None
        located.append((span, change))
    for (start, end), change in sorted(located, key=lambda item: -item[0][0]):
        row = rows[change[1]]
        if change[0] == 'value':
            field, new = change[2], change[3]
            old = row[field + '_raw']
            hits = [m for m in re.finditer(r'(?<![\d.,])' + re.escape(old) + r'(?![\d.,])', text[start:end])]
            if not hits:
                return None
            other = row['balance_raw' if field == 'amount' else 'amount_raw']
            pick = hits[-1] if field == 'balance' and other == old and len(hits) > 1 else hits[0]
            text, regions = _splice(text, regions, start + pick.start(), start + pick.end(), new)
        else:
            cells = change[2]
            lower = text.lower()
            tr = lower.rfind('<tr', 0, start)
            if tr >= 0 and lower.find('</tr>', tr) >= start:
                new = '<tr>' + ''.join('<td>{}</td>'.format(c.replace('<', '&lt;')) for c in cells) + '</tr>'
                text, regions = _splice(text, regions, tr, tr, new)
            else:
                line_start = text.rfind('\n', 0, start) + 1
                new = ('| ' + ' | '.join(cells) + ' |\n') if text[line_start:start].lstrip().startswith('|') or \
                    text[line_start:end].count('|') > 1 else ' '.join(cells) + '\n'
                text, regions = _splice(text, regions, line_start, line_start, new)
    return text, regions


def _candidates(rows, first, last, reread):
    """原识别 rows[first..last] 与重抄行比对 → 候选改动。"""
    found = []
    original = {rows[i]['key']: i for i in range(first, last + 1)}
    for position, row in enumerate(reread):
        index = original.get(row['key'])
        if index is not None:
            for field in ('amount', 'balance'):
                if row[field] != rows[index][field] and row[field + '_raw']:
                    found.append(('value', index, field, row[field + '_raw']))
            continue
        # 重抄出原识别没有的交易：插在重抄顺序里下一笔已知交易之前。
        later = [original[r['key']] for r in reread[position + 1:] if r['key'] in original]
        if later:
            cells = list(row['cells']) + [''] * max(0, len(rows[later[0]]['cells']) - len(row['cells']))
            found.append(('insert', later[0], cells[:len(rows[later[0]]['cells'])]))
    return found


def run(text, regions, raw, angle, call):
    """call(prompt, jpeg, max_tokens) → 模型回复文本。返回 (正文, 定位, 记录)；记录 result 为 corrected、
    unresolved（重读后仍无法接上）、unchanged（重读与原读一致）或 failed（无法定位或调用失败）。"""
    started = time.monotonic()
    rows = parse(text)
    targets = breaks(rows)[:MAX_BREAKS]
    before = score(text)
    record = dict(kind='statement', breaks=len(breaks(rows)), score=before, reads=[], applied=[])

    def done(result, reason, text=text, regions=regions):
        record.update(result=result, reason=reason, ms=int((time.monotonic() - started) * 1000))
        return text, regions, record

    page = pdf_render.upright_jpeg(raw, angle) if targets else None
    if not targets or page is None:
        return done('failed', '缺少图像处理组件或图片无法处理' if targets else '本页余额没有断开处')
    labels = []
    for i in targets:
        for j in (i - 1, i):
            if _label(rows[j]) not in labels:
                labels.append(_label(rows[j]))
    reply = call(GROUND_PROMPT.format(items='；'.join(labels)), page[0], 1024)
    boxes = _boxes(reply, labels)
    record['located'] = len(boxes)
    if not boxes:
        return done('failed', '复核模型未能定位交易行')
    candidates = []
    for i in targets:
        # 每处断点裁出覆盖其前后两笔的一段（只定位到一笔时以它为中心上下留余量）。
        picked = [boxes[_label(rows[j])] for j in (i - 1, i) if _label(rows[j]) in boxes]
        if not picked:
            record['reads'].append(dict(row=i, error='未定位'))
            continue
        top, bottom = min(b[1] for b in picked), max(b[3] for b in picked)
        box = [0.0, top, 1.0, bottom]
        image = pdf_render.band_jpeg(raw, angle, box, band=(bottom - top) / 2 + .03)
        reread = reread_rows(call(ROWS_PROMPT.format(header=' | '.join(rows[i]['header'])), image, 1024),
                             rows[i]['header']) if image else []
        record['reads'].append(dict(row=i, rows=len(reread)))
        if reread:
            for change in _candidates(rows, i - 1, i, reread):
                if change not in candidates:
                    candidates.append(change)
    if not candidates:
        return done('unchanged', '重读结果与原识别一致，可能是原件印刷或扫描缺损，请人工核对')
    # 取断点最少、其次改动最少的组合；须减少断点且核验提示不增加。
    best, total = None, len(breaks(rows))
    for size in range(1, min(len(candidates), MAX_CHANGES) + 1):
        for changes in itertools.combinations(candidates, size):
            applied = _apply(text, regions, rows, changes)
            if applied is None:
                continue
            left = len(breaks(parse(applied[0])))
            if left < total and score(applied[0]) < before and (best is None or left < best[0]):
                best = (left, changes, applied)
        if best and best[0] == 0:
            break
    if best is None:
        return done('unresolved', '重读值无法使余额接上，保留原识别结果，请人工核对')
    left, changes, applied = best
    record['applied'] = [_describe(rows, change) for change in changes]
    record['breaks_after'] = left
    return done('corrected', '按复核重读修正 {} 处后本页余额'.format(len(changes)) +
                ('全部连续' if not left else '仍有 {} 处断开'.format(left)), *applied)


def _describe(rows, change):
    row = rows[change[1]]
    if change[0] == 'value':
        return dict(row=row['date_cell'], field=change[2], before=row[change[2] + '_raw'], after=change[3])
    return dict(row=row['date_cell'], field='insert', before='', after=' | '.join(change[2]))
