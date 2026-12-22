"""契约修订 38：把一份材料导出为 Excel。

银行流水出一张合并明细；其他材料每个表格一张工作表。金额、百分比和日期转成数字、日期单元格，
账号、流水号等编号保留为文本；核验有问题的行加底色。只读，按当前正文计算。
"""
import datetime
import re
from decimal import Decimal
from html import unescape

from . import checks, ledger
from .workbook import Cell, sheet_name, write

NUMBER = re.compile(r'(?P<open>[(（])?(?P<sign>[+-])?(?P<currency>[¥￥$])?(?P<body>\d{1,3}(?:,\d{3})+|0|[1-9]\d*)'
                    r'(?P<fraction>\.\d+)?(?P<percent>%)?(?P<close>[)）])?')
DATE = re.compile(r'(\d{4})(?:-(\d{1,2})-(\d{1,2})|/(\d{1,2})/(\d{1,2})|\.(\d{1,2})\.(\d{1,2})|年(\d{1,2})月(\d{1,2})日)')
# 这些列或标签下的整数是编号，不能当数字（会丢前导零或变成科学计数）。
CODE = re.compile(r'号|编码|代码|邮编|电话|手机|证件|日期|时间|年份|年度')
QUANTITY = re.compile(r'额|数|价|值|合计')
TABLE = re.compile(r'<table\b[^>]*>(.*?)</table>', re.I | re.S)
SEPARATOR = re.compile(r'\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?\s*')
STATUS = {'done': '已识别', 'truncated': '可能不完整', 'empty': '空白页', 'failed': '识别失败', 'cancelled': '已取消'}
DATE_FORMAT = 'yyyy-mm-dd'


def typed(text, label=''):
    """单元格文字 → Cell。label 为所在列的表头和左侧标签，用来区分编号与数值。"""
    text = text.strip()
    compact = re.sub(r'\s+', '', text).replace('－', '-').replace('−', '-').replace('，', ',')
    match = DATE.fullmatch(compact)
    if not match and '日期' in label:
        match = re.fullmatch(r'(\d{4})(\d{2})(\d{2})', compact)
    if match:
        try:
            day = datetime.date(*(int(v) for v in match.groups() if v))
        except ValueError:
            return Cell(text)
        # Excel 的日期从 1900 年起，且误把 1900 年当闰年，1900-03-01 之前会差一天。
        return Cell(day, DATE_FORMAT) if day >= datetime.date(1900, 3, 1) else Cell(text)
    match = NUMBER.fullmatch(compact)
    if not match or bool(match['open']) != bool(match['close']) or match['open'] and match['sign']:
        return Cell(text)
    grouped, fraction = ',' in match['body'], match['fraction'] or ''
    digits = (match['body'].replace(',', '') + fraction).replace('.', '').lstrip('0')
    plain = not (grouped or fraction or match['percent'] or match['currency'])
    if len(digits) > 15 or match['open'] and plain or plain and (len(digits) > 9 or CODE.search(label) and not QUANTITY.search(label)):
        return Cell(text)      # Excel 只有 15 位有效数字；(1) 之类是序号
    value = Decimal(match['body'].replace(',', '') + fraction)
    if match['open'] or match['sign'] == '-':
        value = -value
    places = len(fraction) - 1 if fraction else 0
    form = ('#,##0' if grouped else '0') + ('.' + '0' * places if places else '')
    if match['percent']:
        return Cell(value / 100, form + '%')
    if match['currency']:
        form = '"{}"{}'.format(match['currency'], form)
    if match['open']:
        form = '{0};({0})'.format(form)
    return Cell(value, form)


def _plain(body):
    text = re.sub(r'<br\s*/?>', '\n', body, flags=re.I)
    text = unescape(re.sub(r'</?[a-zA-Z][^>]*>', '', text)).strip()
    bold = re.fullmatch(r'\*\*(.+?)\*\*', text, re.S)
    return bold.group(1).strip() if bold else text


def _html_table(body):
    """→ (行列表, 合并区域)。colspan、rowspan 展开到网格，被合并的格为空串。"""
    grid, merges = {}, []
    height = width = 0
    for r, row in enumerate(ledger.TR.findall(body)):
        column = 0
        height = max(height, r + 1)
        for attributes, content in ledger.TD.findall(row):
            while (r, column) in grid:
                column += 1
            spans = {kind.lower(): max(1, int(size)) for kind, size in ledger.SPAN.findall(attributes)}
            across, down = spans.get('col', 1), spans.get('row', 1)
            for dr in range(down):
                for dc in range(across):
                    grid.setdefault((r + dr, column + dc), '')
            grid[r, column] = _plain(content)
            if across > 1 or down > 1:
                merges.append((r, column, r + down - 1, column + across - 1))
            column += across
            width = max(width, column)
    # rowspan 写得比实际行数大时截到表尾；截后只剩一格的不算合并。
    merges = [(r0, c0, min(r1, height - 1), c1) for r0, c0, r1, c1 in merges]
    return ([[grid.get((r, c), '') for c in range(width)] for r in range(height)],
            _separate([m for m in merges if (m[0], m[1]) != (m[2], m[3])]))


def _separate(merges):
    """重叠的合并区域会让 Excel 报文件损坏，后出现的不合并。"""
    taken, kept = set(), []
    for r0, c0, r1, c1 in merges:
        area = {(r, c) for r in range(r0, r1 + 1) for c in range(c0, c1 + 1)}
        if not area & taken:
            taken |= area
            kept.append((r0, c0, r1, c1))
    return kept


def _markdown_cells(line):
    line = line.strip()
    line = line[1:] if line.startswith('|') else line
    line = line[:-1] if line.endswith('|') and not line.endswith('\\|') else line
    return [_plain(cell.replace('\\|', '|')) for cell in re.split(r'(?<!\\)\|', line)]


def tables(text):
    """一页正文 → ([dict(rows, merges, title)], [表格以外的各行文字])。title 为表格前最近的一行文字。"""
    found, outside, last = [], [], ''

    def words(part):
        nonlocal last
        pending = []

        def flush():
            nonlocal last
            rows = [_markdown_cells(line) for line in pending if not SEPARATOR.fullmatch(line)]
            if len(rows) > 1 or any(SEPARATOR.fullmatch(line) for line in pending):
                width = max(len(row) for row in rows) if rows else 0
                if rows:
                    found.append(dict(rows=[row + [''] * (width - len(row)) for row in rows], merges=[], title=last))
                    last = ''
            else:
                outside.extend(' '.join(cell for cell in row if cell) for row in rows)
            pending.clear()
        for line in part.splitlines():
            if len(re.findall(r'(?<!\\)\|', line)) > 1 or pending and SEPARATOR.fullmatch(line) and '|' in line:
                pending.append(line)
                continue
            if pending:
                flush()
            line = _plain(re.sub(r'^\s*#{1,6}\s+', '', line))
            if line and not line.startswith('```'):
                outside.append(line)
                last = line
        if pending:
            flush()
    position = 0
    for match in TABLE.finditer(text):
        words(text[position:match.start()])
        position = match.end()
        rows, merges = _html_table(match.group(1))
        if any(any(row) for row in rows):
            found.append(dict(rows=rows, merges=merges, title=last))
            last = ''
    words(text[position:])
    return found, outside


def _head_rows(table):
    """表头行数：第一行加被其纵向合并盖住的行，遇到有数字的行为止；第一行就有数字（键值表、无表头续表）时为 0。"""
    rows = table['rows']
    limit = min(len(rows), max([1] + [r1 + 1 for r0, _, r1, _ in table['merges'] if r0 == 0]))
    return next((r for r in range(limit) if any(isinstance(typed(cell).value, (Decimal, datetime.date)) for cell in rows[r])),
                limit)


def _marked(rows, messages):
    """核验提示中点到的报表项目所在行号。先认长名称，避免“负债合计”误配“流动负债合计”。"""
    names = {}
    for index, row in enumerate(rows):
        for cell in row:
            name = checks.normalize_name(cell) if re.search('[\u3400-\u9fff]', cell) else ''
            if len(name) > 2:
                names.setdefault(name, set()).add(index)
    found = set()
    for message in messages:
        for name in sorted(names, key=len, reverse=True):
            if name in message:
                found |= names[name]
                message = message.replace(name, ' ')
    return found


def _table_sheet(table, messages):
    head, marked = _head_rows(table), _marked(table['rows'], messages)
    titles = [' '.join(row[c] for row in table['rows'][:head]) for c in range(len(table['rows'][0]))]
    rows = []
    for r, row in enumerate(table['rows']):
        if r < head:
            rows.append([Cell(cell, tone='head') for cell in row])
            continue
        cells, label = [], ''
        for c, text in enumerate(row):
            cell = typed(text, titles[c] + ' ' + label)
            cell.tone = 'warn' if r in marked else None
            cells.append(cell)
            if isinstance(cell.value, str) and re.search('[\u3400-\u9fff]', text):
                label = text
            elif text:
                label = ''
        rows.append(cells)
    return dict(rows=rows, head=head, merges=table['merges'], filter=False)


def _ledger_sheets(merged):
    columns, summary = merged['columns'], merged['summary']
    amounts = {ledger.LABELS[k] for k in ('income', 'expense', 'balance')}
    rows = [[Cell(name, tone='head') for name in columns]]
    for source in merged['rows']:
        note = source[-1]
        tone = 'error' if '余额不连续' in note else 'warn' if note not in ('', '余额连续') else None
        cells = []
        for name, value in zip(columns, source):
            if name in amounts and value != '':
                cell = Cell(Decimal(value), '#,##0.00')
            elif name == ledger.LABELS['date']:
                cell = typed(value, name)
            elif isinstance(value, int):
                cell = Cell(value)
            else:
                cell = Cell(value)      # 流水号、账号等其余列保持文本
            cell.tone = tone
            cells.append(cell)
        rows.append(cells)
    money = lambda key: Cell(Decimal(summary[key]), '#,##0.00')
    info = [('交易笔数', Cell(summary['count'])), ('有交易的页数', Cell(summary['pages'])),
            ('起始日期', typed(summary['start'], '日期')), ('截止日期', typed(summary['end'], '日期')),
            ('期初余额', money('opening')), ('收入笔数', Cell(summary['income_count'])), ('收入合计', money('income_total')),
            ('支出笔数', Cell(summary['expense_count'])), ('支出合计', money('expense_total')), ('期末余额', money('closing')),
            ('余额不连续', Cell(len(summary['breaks']), tone='error' if summary['breaks'] else None)),
            ('可能漏笔的页', Cell(len(summary['issues']), tone='warn' if summary['issues'] else None))]
    if summary['duplicates']:
        info.append(('跨页重复已去除', Cell(summary['duplicates'])))
    return [('流水明细', dict(rows=rows, head=1, filter=True))], [[Cell(name), cell] for name, cell in info]


def build(doc, pages, warnings, bank, exported_at):
    """doc：name、category、review_status；pages：page_no、text、status；warnings 与 pages 同序。返回 xlsx 字节。"""
    sheets, extra, used, outside = [], [], set(), []
    merged = ledger.merge(pages) if bank else None
    if merged and merged['summary']['count']:
        sheets, extra = _ledger_sheets(merged)
        extra_notes = [[Cell(i['page']), Cell(i['message'])] for i in merged['summary']['issues']]
    else:
        extra_notes, index = [], []
        for page, notes in zip(pages, warnings):
            found, others = tables(page['text'] or '')
            outside += [[Cell(page['page_no']), Cell(line)] for line in others]
            messages = [w['message'] for w in notes if w['code'].startswith('check_')]
            for number, table in enumerate(found, 1):
                name = '第{}页'.format(page['page_no']) + ('-{}'.format(number) if len(found) > 1 else '')
                sheets.append((name, _table_sheet(table, messages)))
                index.append([Cell(name, link=name), Cell(page['page_no']), Cell(table['title']), Cell(len(table['rows'])),
                              Cell(len(table['rows'][0]))])
        if len(sheets) > 1:
            head = [Cell(name, tone='head') for name in ('工作表', '页码', '表格前的文字', '行数', '列数')]
            sheets.insert(0, ('目录', dict(rows=[head] + index, head=1)))
        if outside:
            sheets.append(('表格外文字' if sheets else '全文', dict(
                rows=[[Cell('页码', tone='head'), Cell('内容', tone='head')]] + outside, head=1)))
    notes = extra_notes + [[Cell(page['page_no']), Cell(re.sub(r'^第 \d+ 页：', '', w['message']))]
                           for page, found in zip(pages, warnings) for w in found if w.get('message')]
    notes.sort(key=lambda row: row[0].value)
    if notes:
        sheets.append(('核验提示', dict(rows=[[Cell('页码', tone='head'), Cell('提示', tone='head')]] + notes, head=1)))
    abnormal = [p for p in pages if p['status'] != 'done']
    info = [('材料', Cell(doc['name'])), ('类别', Cell(doc['category'] or '')), ('页数', Cell(len(pages))),
            ('未完整识别的页', Cell('；'.join('第 {} 页{}'.format(p['page_no'], STATUS.get(p['status'], '识别中')) for p in abnormal) or '无',
                             tone='warn' if abnormal else None)),
            ('人工核对', Cell('已核对' if doc['review_status'] == 'reviewed' else '未核对')), ('导出时间', Cell(exported_at))]
    sheets.append(('说明', dict(rows=[[Cell('项目', tone='head'), Cell('内容', tone='head')]] +
                              [[Cell(name), cell] for name, cell in info] + extra, head=1)))
    return write([dict(sheet, name=sheet_name(name, used)) for name, sheet in sheets])
