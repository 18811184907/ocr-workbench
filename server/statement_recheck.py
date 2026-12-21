"""契约修订 33：银行流水余额不连续时的局部复核。

对本页内余额断开处（上一笔余额＋本笔金额≠本笔余额）：复核模型先在转正整页图上定位断点前后两笔所在的行，
裁出这一段放大，按原表列名重抄其中的交易行。重抄结果与原识别比对，得到候选改动（改金额、改余额、补漏行），
取能让本页余额全部接上、且笔数合计等核验提示不增加的最少改动写回；找不到时不改正文，交人工核对。
"""
import itertools
import json
import re
import time
from html import unescape

from . import checks, ledger, pdf_render

MAX_BREAKS = 3
MAX_CHANGES = 4
CODES = ('check_balance', 'check_sum', 'check_count')
GROUND_PROMPT = ('在图中的银行流水表格里找出下列交易行（以日期时间和后一列内容标识），返回 JSON 数组，'
                 '每项形如 {{"item":标识,"bbox_2d":[x1,y1,x2,y2]}}，bbox 覆盖该行整行，坐标按 0–1000 相对图片宽高。'
                 '交易行：{items}。只输出 JSON。')
ROWS_PROMPT = ('图中是银行流水表格的一段。请按下列列名，用 Markdown 表格（含表头）逐行抄写图中所有以日期开头的交易行：'
               '{header}。{split}忽略交易行下方的附言、对方户名等续行；金额照原样抄写，保留正负号；看不清的格留空。只输出表格。')

SPLIT_NOTE = '收入、支出（贷方、借方）分列的，金额写在原来所在的列，另一列留空，不要移位。'
DIRECTION_NOTE = '表示收支方向的列（如借贷标志）照原样抄写，不要遗漏。'


def rows_prompt(header):
    mapping = ledger._header(header)
    note = SPLIT_NOTE if ledger.is_split(mapping) else DIRECTION_NOTE if ledger.by_columns(mapping) else ''
    return ROWS_PROMPT.format(header=' | '.join(header), split=note)


def parse(text, inherited=None):
    return scan(text, inherited)[0]


def scan(text, inherited=None):
    """返回 (本页交易行, 页末有效的表头)；inherited 为续页沿用的表头。交易行 → [dict(date_cell, key, amount, balance, amount_raw, balance_raw, header, cells)]，按出现顺序。"""
    rows = []
    mapping, header = inherited or (None, None)
    for line in ledger.lines(ledger.prepare(text)):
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
        extra = {}
        if ledger.by_columns(mapping) and 'balance' in index:
            if '_raw' in row:      # 错列或丢了空格子，只有金额原文，没有可靠的列
                amount_raw, balance_raw = row['_raw']
                extra = dict(unsigned=row['unsigned'])
            elif not ledger.is_split(mapping):
                sides = {f: index[f] for f in ('direction', 'amount')}
                if max(index['balance'], *sides.values()) >= len(cells):
                    continue
                amount_raw, balance_raw = cells[index['amount']], cells[index['balance']]
                extra = dict(sides=sides, unsigned=row.get('unsigned', False))
            else:
                sides = {f: index[f] for f in ('income', 'expense') if index.get(f, len(cells)) < len(cells)}
                side = row['side'] if row['side'] in sides else next(iter(sides))
                amount_raw, balance_raw = cells[sides[side]], cells[index['balance']]
                extra = dict(sides=sides, unsigned=row.get('unsigned', False))
            if rows and extra.get('unsigned'):
                ledger.settle(row, rows[-1]['balance'])
                extra.update(unsigned=row['unsigned'])
        elif 'balance' in index and 'amount' in index and max(index['balance'], index['amount']) < len(cells):
            amount_raw, balance_raw = cells[index['amount']], cells[index['balance']]
        else:
            continue
        rows.append(dict(cells=cells, header=header, date_cell=cells[index.get('date', 0)],
                         second=cells[index.get('date', 0) + 1] if index.get('date', 0) + 1 < len(cells) else '',
                         key=_key(row), amount=row['amount'], balance=row['balance'],
                         amount_raw=amount_raw, balance_raw=balance_raw, **extra))
    return rows, (mapping, header) if mapping else None


def _key(row):
    """页内比对用：时间加日期末四位（月日），扫描截边时日期前几位可能缺失。"""
    digits = re.sub(r'\D', '', row['date'])
    return digits[-4:], row['time']


def breaks(rows):
    return [i for i in range(1, len(rows)) if not follows(rows[i - 1]['balance'], rows[i])]


def follows(previous, row):
    """上一笔余额能否接上本笔；收支方向未定的（见 ledger.settle）两个方向都算。"""
    return previous + row['amount'] == row['balance'] or \
        bool(row.get('unsigned')) and previous - row['amount'] == row['balance']


def _printed(row):
    """收入格、支出格或标志、金额格上印的内容，“-50.00”与“50.00”视为不同。"""
    return {side: ledger._sign(row['cells'][column]) if side == 'direction' else ledger._money(row['cells'][column]) or 0
            for side, column in row['sides'].items()}


def same_amount(a, b):
    if 'sides' in a and 'sides' in b:
        return _printed(a) == _printed(b)
    return a['amount'] == b['amount'] or \
        bool(a.get('unsigned') or b.get('unsigned')) and abs(a['amount']) == abs(b['amount'])


def score(text, inherited=None):
    if inherited:      # 续页没有表头，补上沿用的表头才能按列核验
        text = '| ' + ' | '.join(inherited[1]) + ' |\n' + text
    groups = checks.evaluate([dict(page_no=1, text=text, status='done')], True)
    return sum(w['code'] in CODES for w in groups[0])


def value_change(rows, index, field, new):
    """按重抄行 new 改 rows[index] 的金额或余额。收支分列的金额连同所在列、有借贷标志的连同标志一起改。"""
    raw = new[field + '_raw']
    if field == 'balance' or 'sides' not in rows[index]:
        return ('value', index, field, raw) if raw else None
    if 'sides' not in new:
        return None      # 重抄行自身错列，不知道金额该在哪一列
    cells = tuple((column, new['cells'][new['sides'][side]] if side in new['sides'] else '')
                  for side, column in rows[index]['sides'].items())
    return ('value', index, field, raw, cells) if raw else None


def fit(cells, row):
    """补行的列数与同页其他行一致。"""
    width = max(len(row['cells']), len(row['header']))
    return (list(cells) + [''] * width)[:width]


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
    """row 在原文中的 (起, 止)：日期格到该行结束。页眉的起止日期也可能与日期格相同，只数行内有本笔余额的，取第 nth 个。"""
    pattern = re.compile(r'(?<![\d])' + re.escape(row['date_cell']) + r'(?![\d])')
    spans = [(m.start(), _row_end(text, m.start())) for m in pattern.finditer(text)]
    # 一字段一行的页，日期所在行没有余额，仍按日期格找。
    spans = [span for span in spans if row['balance_raw'] in text[slice(*span)]] or spans
    return spans[nth] if nth < len(spans) else None


def _row_end(text, start):
    ends = [p for p in (text.find('\n', start), text.lower().find('</tr>', start)) if p >= 0]
    return min(ends) if ends else len(text)


def _nth(rows, index):
    """同一日期格、行内又含本笔余额原文的前面几行（余额相同，或金额恰等于本笔余额）。"""
    row = rows[index]
    return sum(1 for r in rows[:index] if r['date_cell'] == row['date_cell'] and
               any(row['balance_raw'] in cell for cell in r['cells']))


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


def _cell_spans(text, start, end):
    """交易行各单元格内容在原文中的 [(起, 止)]，序号与 ledger._cells 一致；不是表格行返回空列表。"""
    if text[end:end + 5].lower() == '</tr>':
        begin = text.lower().rfind('<tr', 0, start)
        cells = [m.span(1) for m in re.finditer(r'<t[dh]\b[^>]*>(.*?)</t[dh]>', text[begin:end], re.I | re.S)]
        cells = [(begin + a, begin + b) for a, b in cells]
        return cells[1:] if cells and cells[0][0] == cells[0][1] else cells
    begin = text.rfind('\n', 0, start) + 1
    bars = [m.start() for m in re.finditer(r'\|', text[begin:end])]
    if len(bars) < 2:
        return []
    line = text[begin:end]
    edges = ([] if line.lstrip().startswith('|') else [-1]) + bars + ([] if line.rstrip().endswith('|') else [len(line)])
    spans = []
    for left, right in zip(edges, edges[1:]):
        body = line[left + 1:right]
        lead = len(body) - len(body.lstrip()) if body.strip() else min(1, len(body))
        size = len(body.strip())
        spans.append((begin + left + 1 + lead, begin + left + 1 + lead + size))
    return spans


def _html_row(cells):
    return '<tr>' + ''.join('<td>{}</td>'.format(c.replace('<', '&lt;')) for c in cells) + '</tr>'


def _after_row(text, start, end):
    """交易行及其后附言行（合计行之前）的结束位置；不是表格行返回 None。"""
    if text[end:end + 5].lower() == '</tr>':
        at, following = end + 5, re.compile(r'\s*<tr\b.*?</tr>', re.I | re.S)
    elif text[text.rfind('\n', 0, start) + 1:end].count('|') > 1:
        at, following = min(end + 1, len(text)), re.compile(r'[^\n|]*\|[^\n]*\|[^\n]*(?:\n|$)')
    else:
        return None
    while True:
        match = following.match(text, at)
        if not match or re.search(r'合计|总计|小计|笔数|承前|过次', match.group()):
            return at
        at = match.end()


def _apply(text, regions, rows, changes):
    """changes：('value', 行号, 'amount'|'balance', 新原文[, ((列, 新原文), …)])（末项用于收支分列）或 ('insert', 行号, 单元格列表)（插在该行之前），
    或 ('append', 行号, 单元格列表)（插在该行及其附言行之后，只支持表格）。
    按原文位置从后往前改，同一行先改值再插行；同处插多行时保持给出的顺序。任一处找不到返回 None。"""
    located = []
    for order, change in enumerate(changes):
        index = change[1]
        span = _row_span(text, rows[index], _nth(rows, index))
        if span is None:
            return None
        # 末尾补行每次都落在已补的行之后，按给出的顺序补；行前插行位置不变，须倒着插。
        rank = order if change[0] == 'append' else -order
        located.append((-span[0], ('value', 'append', 'insert').index(change[0]), rank, change))
    for start, _, _, change in sorted(located, key=lambda item: item[:3]):
        start = -start
        end = _row_end(text, start)      # 同一行前一处改动可能已改变行长
        row = rows[change[1]]
        if len(change) > 4:
            spans = _cell_spans(text, start, end)
            for column, new in sorted(change[4], reverse=True):
                if column >= len(spans) or _compact(unescape(text[slice(*spans[column])])) != _compact(row['cells'][column]):
                    return None
                text, regions = _splice(text, regions, *spans[column], new.replace('<', '&lt;'))
        elif change[0] == 'value':
            field, new = change[2], change[3]
            old = row[field + '_raw']
            hits = [m for m in re.finditer(r'(?<![\d.,])' + re.escape(old) + r'(?![\d.,])', text[start:end])]
            if not hits:
                return None
            other = row['balance_raw' if field == 'amount' else 'amount_raw']
            pick = hits[-1] if field == 'balance' and other == old and len(hits) > 1 else hits[0]
            text, regions = _splice(text, regions, start + pick.start(), start + pick.end(), new)
        elif change[0] == 'append':
            at = _after_row(text, start, end)
            if at is None:
                return None
            new = _html_row(change[2]) if text[:at].lower().endswith('</tr>') else \
                ('' if text[:at].endswith('\n') else '\n') + '| ' + ' | '.join(change[2]) + ' |\n'
            text, regions = _splice(text, regions, at, at, new)
        else:
            cells = change[2]
            lower = text.lower()
            tr = lower.rfind('<tr', 0, start)
            if tr >= 0 and lower.find('</tr>', tr) >= start:
                text, regions = _splice(text, regions, tr, tr, _html_row(cells))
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
                same = same_amount(row, rows[index]) if field == 'amount' else row[field] == rows[index][field]
                change = None if same else value_change(rows, index, field, row)
                if change:
                    found.append(change)
            continue
        # 重抄出原识别没有的交易：插在重抄顺序里下一笔已知交易之前。
        later = [original[r['key']] for r in reread[position + 1:] if r['key'] in original]
        if later:
            found.append(('insert', later[0], fit(row['cells'], rows[later[0]])))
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
        reread = reread_rows(call(rows_prompt(rows[i]['header']), image, 1024),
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
    if len(change) > 4:
        before = {column: cell for column, cell in enumerate(row['cells'])}
        names = {row['sides'][side]: name for side, name in (('income', '收入'), ('expense', '支出')) if side in row['sides']}

        def show(cells):
            if 'direction' in row['sides']:
                return ' '.join(filter(None, (cells[row['sides'][side]] for side in ('direction', 'amount'))))
            return ' '.join(names[c] + ' ' + cells[c] for c in sorted(names) if ledger._money(cells[c])) or '空'
        return dict(row=row['date_cell'], field='amount', before=show(before), after=show(dict(change[4])))
    if change[0] == 'value':
        return dict(row=row['date_cell'], field=change[2], before=row[change[2] + '_raw'], after=change[3])
    return dict(row=row['date_cell'], field='insert', before='', after=' | '.join(change[2]))
