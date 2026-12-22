"""契约修订 38：把一份材料导出为 Excel。

契约修订 41：把多份材料合并导出为一个 Excel。

银行流水出一张合并明细；其他材料每个表格一张工作表。金额、百分比和日期转成数字、日期单元格，
账号、流水号等编号保留为文本；核验有问题的行加底色。只读，按当前正文计算。
"""
import datetime
import re
from decimal import Decimal
from html import unescape

from . import account, checks, continued, ledger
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
OWNER = (('name', '户名'), ('number', '账号'), ('bank', '开户行'), ('issuer', '出具银行'), ('currency', '币种'))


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
    """一页正文 → ([dict(rows, merges, title, at)], [表格以外的各行文字])。title 为表格前最近的一行文字，at 为表格前共有几行。"""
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
                    found.append(dict(rows=[row + [''] * (width - len(row)) for row in rows], merges=[], title=last,
                                      at=len(outside)))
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
            found.append(dict(rows=rows, merges=merges, title=last, at=len(outside)))
            last = ''
    words(text[position:])
    return found, outside


def _head_rows(table):
    """表头行数：第一行加被其纵向合并盖住的行，遇到有数字的行为止；第一行就有数字（键值表、无表头续表）时为 0。
    有纵向合并的多行表头里可以有日期（如“2024.12.31”下分账面余额、跌价准备）。"""
    rows = table['rows']
    limit = min(len(rows), max([1] + [r1 + 1 for r0, _, r1, _ in table['merges'] if r0 == 0]))
    kinds = (Decimal,) if limit > 1 else (Decimal, datetime.date)
    return next((r for r in range(limit) if any(isinstance(typed(cell).value, kinds) for cell in rows[r])),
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


def _table_sheet(item):
    """跨页接成的表在最右加一列原件页码；核验提示只标提示所在页的行。"""
    table, sources = item['table'], item['sources']
    head, marked = table['head'], set()
    for page_no, messages in item['messages'].items():
        own = [r for r, source in enumerate(sources) if source == page_no]
        marked |= {own[i] for i in _marked([table['rows'][r] for r in own], messages)}
    joined = item['last'] != item['page']
    titles = [' '.join(row[c] for row in table['rows'][:head]) for c in range(len(table['rows'][0]))]
    rows = []
    for r, row in enumerate(table['rows']):
        if r < head:
            rows.append([Cell(cell, tone='head') for cell in row])
            if joined:
                rows[-1].append(Cell('' if r else '原件页码', tone='head'))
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
        if joined:
            cells.append(Cell(sources[r], tone='warn' if r in marked else None))
        rows.append(cells)
    return dict(rows=rows, head=head, merges=table['merges'], filter=False)


def _ledger_rows(merged):
    columns, result = merged['columns'], []
    amounts = {ledger.LABELS[k] for k in ('income', 'expense', 'balance')}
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
        result.append(cells)
    return result


def _ledger_sheets(merged):
    summary = merged['summary']
    rows = [[Cell(name, tone='head') for name in merged['columns']]] + _ledger_rows(merged)
    money = lambda key: Cell(Decimal(summary[key]), '#,##0.00')
    info = [('交易笔数', Cell(summary['count'])), ('有交易的页数', Cell(summary['pages'])),
            ('起始日期', typed(summary['start'], '日期')), ('截止日期', typed(summary['end'], '日期')),
            ('期初余额', money('opening')), ('收入笔数', Cell(summary['income_count'])), ('收入合计', money('income_total')),
            ('支出笔数', Cell(summary['expense_count'])), ('支出合计', money('expense_total')), ('期末余额', money('closing')),
            ('余额不连续', Cell(len(summary['breaks']), tone='error' if summary['breaks'] else None)),
            ('可能漏笔的页', Cell(len(summary['issues']), tone='warn' if summary['issues'] else None))]
    owner = merged['account']
    known = [(name, Cell(owner[key])) for key, name in OWNER if owner[key]]
    known += [(name, typed(owner[key], '日期')) for key, name in (('start', '账单起始日期'), ('end', '账单截止日期')) if owner[key]]
    info = known + info
    if summary['duplicates']:
        info.append(('跨页重复已去除', Cell(summary['duplicates'])))
    return [('流水明细', dict(rows=rows, head=1, filter=True))], [[Cell(name), cell] for name, cell in info]


def joined_tables(pages):
    """→ ([表格], [(页码, 表格以外的一行文字)])。跨页的同一个表已接成一个，见 continued.join。"""
    parts, outside = [], []
    for page in pages:
        part, others = tables(page['text'] or '')
        outside += [(page['page_no'], line) for line in others]
        parts.append(dict(no=page['page_no'], complete=page['status'] == 'done', outside=others,
                          tables=[dict(table, head=_head_rows(table)) for table in part]))
    return continued.join(parts), outside


def _page_tables(pages, warnings):
    """同 joined_tables，每个表另有 last（末页）、span（页码文字）、name（工作表名）、messages（页码 → 核验提示）。"""
    found, outside = joined_tables(pages)
    messages = {page['page_no']: [w['message'] for w in notes if w['code'].startswith('check_')]
                for page, notes in zip(pages, warnings)}
    for item in found:
        item['last'] = max(item['sources'][-1:] + [item['page']])
        item['span'] = str(item['page']) + ('-{}'.format(item['last']) if item['last'] != item['page'] else '')
        item['name'] = '第{}页'.format(item['span']) + ('-{}'.format(item['number']) if item['count'] > 1 else '')
        item['messages'] = {no: messages[no] for no in set(item['sources'])}
    return found, outside


def _index_row(name, item):
    joined = item['last'] != item['page']
    remark = '跨页合并' + ('，去掉重印的 {} 行'.format(item['reprinted']) if item['reprinted'] else '') if joined else ''
    return [Cell(name, link=name), Cell(item['span'] if joined else item['page']), Cell(item['table']['title']),
            Cell(len(item['table']['rows'])), Cell(len(item['table']['rows'][0])), Cell(remark)]


def _notes(merged, pages, warnings):
    """→ 按页码排序的 [(页码, 提示)]；merged 为流水合并结果，没有时为 None。"""
    notes = [(i['page'], i['message']) for i in merged['summary']['issues'] + merged['account']['notes']] if merged else []
    notes += [(page['page_no'], re.sub(r'^第 \d+ 页：', '', w['message']))
              for page, found in zip(pages, warnings) for w in found if w.get('message')]
    return sorted(notes, key=lambda note: note[0])


def _incomplete(pages):
    return '；'.join('第 {} 页{}'.format(p['page_no'], STATUS.get(p['status'], '识别中')) for p in pages if p['status'] != 'done')


def build(doc, pages, warnings, bank, exported_at):
    """doc：name、category、review_status；pages：page_no、text、status；warnings 与 pages 同序。返回 xlsx 字节。"""
    sheets, extra, used = [], [], set()
    merged = ledger.merge(pages) if bank else None
    if merged and merged['summary']['count']:
        sheets, extra = _ledger_sheets(merged)
    else:
        merged, index = None, []
        found, outside = _page_tables(pages, warnings)
        for item in found:
            sheets.append((item['name'], _table_sheet(item)))
            index.append(_index_row(item['name'], item))
        if len(sheets) > 1 or any(item['last'] != item['page'] for item in found):
            head = [Cell(name, tone='head') for name in ('工作表', '页码', '表格前的文字', '行数', '列数', '备注')]
            sheets.insert(0, ('目录', dict(rows=[head] + index, head=1)))
        if outside:
            sheets.append(('表格外文字' if sheets else '全文', dict(
                rows=[[Cell('页码', tone='head'), Cell('内容', tone='head')]] + [[Cell(no), Cell(line)] for no, line in outside], head=1)))
    notes = [[Cell(no), Cell(message)] for no, message in _notes(merged, pages, warnings)]
    if notes:
        sheets.append(('核验提示', dict(rows=[[Cell('页码', tone='head'), Cell('提示', tone='head')]] + notes, head=1)))
    abnormal = _incomplete(pages)
    info = [('材料', Cell(doc['name'])), ('类别', Cell(doc['category'] or '')), ('页数', Cell(len(pages))),
            ('未完整识别的页', Cell(abnormal or '无', tone='warn' if abnormal else None)),
            ('人工核对', Cell('已核对' if doc['review_status'] == 'reviewed' else '未核对')), ('导出时间', Cell(exported_at))]
    sheets.append(('说明', dict(rows=[[Cell('项目', tone='head'), Cell('内容', tone='head')]] +
                              [[Cell(name), cell] for name, cell in info] + extra, head=1)))
    return write([dict(sheet, name=sheet_name(name, used)) for name, sheet in sheets])


def collect(sources):
    """sources：[(doc, pages, warnings, bank)] → 各份材料的导出内容。label 为来源文件名，同名的加序号区分。"""
    names = [source[0]['name'] for source in sources]
    result, seen = [], {}
    for order, (doc, pages, warnings, bank) in enumerate(sources, 1):
        merged = ledger.merge(pages) if bank else None
        merged = merged if merged and merged['summary']['count'] else None
        label = doc['name'] + ('（序号 {}）'.format(order) if names.count(doc['name']) > 1 else '')
        item = dict(order=order, doc=doc, label=label, pages=pages, warnings=warnings, merged=merged,
                    notes=_notes(merged, pages, warnings), incomplete=_incomplete(pages), repeats={})
        if merged:
            _mark_repeats(item, seen)
        result.append(item)
    return result


def _mark_repeats(item, seen):
    """与前面材料日期、收支金额、余额都相同（时间也相同，或有一方没有时间）的交易记入 repeats：{行号: 说明}。"""
    columns, own = item['merged']['columns'], []
    where = {key: columns.index(ledger.LABELS[key]) for key in ('page', 'date', 'time', 'income', 'expense', 'balance')}
    for index, row in enumerate(item['merged']['rows']):
        date, income, expense, balance = (row[where[key]] for key in ('date', 'income', 'expense', 'balance'))
        if not date or not (income or expense):
            continue
        key, clock = (date, income, expense, balance), row[where['time']]
        match = next((old for old in seen.get(key, ()) if not clock or not old[0] or clock == old[0]), None)
        if match:
            item['repeats'][index] = '疑似与“{}”第 {} 页重复'.format(*match[1:])
        own.append((key, (clock, item['label'], row[where['page']])))
    for key, value in own:      # 同一份材料内的不互相比较
        seen.setdefault(key, []).append(value)


def _accounts(items):
    """流水按账号（币种都有的，币种也须相同）归组，组内按日期排序 → [dict(items, notes)]；没读到账号的各自一组。"""
    groups = []
    for item in items:
        if not item['merged']:
            continue
        own = item['merged']['account']
        group = next((g for g in groups if account.same_number(g['number'], own['number']) and
                      (not g['currency'] or not own['currency'] or g['currency'] == own['currency'])), None)
        if group is None:
            groups.append(dict(name=own['name'], number=own['number'], bank=own['bank'] or own['issuer'], currency=own['currency'],
                               items=[item], notes=[]))
            continue
        group['items'].append(item)
        if own['name'] and group['name'] and own['name'] != group['name']:
            group['notes'].append('“{}”的户名为“{}”，与同账号的其他材料不同'.format(item['label'], own['name']))
        if '*' in group['number']:
            group['number'] = own['number']
        for key, value in (('name', own['name']), ('bank', own['bank'] or own['issuer']), ('currency', own['currency'])):
            group[key] = group[key] or value
    for group in groups:
        group['items'].sort(key=lambda item: _span(item))
        gaps = _gaps(group['items'])
        group.update(_totals(group['items']))
        balanced = group['opening'] + group['income'] - group['expense'] == group['closing']
        group['notes'] += gaps + ([] if balanced or any('接不上' in note for note in gaps) else
                                  ['期初余额加收入减支出不等于期末余额，可能有漏笔、错识或未去除的重复'])
    return groups


def _totals(items):
    """一个账户的期初、收支合计、期末和笔数。只扣除本账户内各份之间重复的交易。"""
    seen, total, count = {}, {'income': Decimal(0), 'expense': Decimal(0)}, 0
    for item in items:
        own = dict(item, repeats={})
        _mark_repeats(own, seen)
        where = {key: item['merged']['columns'].index(ledger.LABELS[key]) for key in total}
        kept = [row for index, row in enumerate(item['merged']['rows']) if index not in own['repeats']]
        count += len(kept)
        for key, column in where.items():
            total[key] += sum((Decimal(row[column]) for row in kept if row[column]), Decimal(0))
    last = max(items, key=lambda item: _span(item)[1])
    return dict(total, count=count, opening=Decimal(items[0]['merged']['summary']['opening']),
                closing=Decimal(last['merged']['summary']['closing']))


def _span(item):
    """材料覆盖的日期：取账单起止日期与首末笔交易日期中较宽的。"""
    own, summary = item['merged']['account'], item['merged']['summary']
    days = [day for day in (own['start'], own['end'], summary['start'], summary['end']) if re.fullmatch(r'\d{4}-\d{2}-\d{2}', day)]
    return (min(days), max(days)) if days else (summary['start'], summary['end'])      # 没能补全的残缺日期不参与比较


def _gaps(items):
    """同一账户前后两份流水接不上的地方。日期有重叠的不比余额，由重复提示处理。"""
    notes, before = [], items[0]
    for item in items[1:]:
        (_, end), (start, stop) = _span(before), _span(item)
        opening, closing = item['merged']['summary']['opening'], before['merged']['summary']['closing']
        if start <= end:
            notes.append('“{}”与“{}”日期有重叠'.format(before['label'], item['label']))
        elif Decimal(opening) != Decimal(closing):
            notes.append('“{}”期末（{}）余额 {}，“{}”期初（{}）余额 {}，接不上，中间可能缺流水'.format(
                before['label'], end, closing, item['label'], start, opening))
        if stop >= end:
            before = item
    return notes


def _account_sheet(groups):
    rows = [_head('户名', '账号', '银行', '币种', '材料份数', '来源文件', '起始日期', '截止日期', '期初余额', '收入合计', '支出合计', '期末余额',
                  '交易笔数', '衔接提示')]
    for group in groups:
        first, last = group['items'][0], max(group['items'], key=lambda item: _span(item)[1])
        money = lambda key: Cell(group[key], '#,##0.00')
        notes = group['notes'] + ([] if group['number'] else ['没有读到账号，未与其他材料归在一起'])
        rows.append([Cell(group['name'] or '未识别'), Cell(group['number'] or '未识别'), Cell(group['bank']), Cell(group['currency']),
                     Cell(len(group['items'])), Cell('、'.join(item['label'] for item in group['items'])),
                     typed(_span(first)[0], '日期'), typed(_span(last)[1], '日期'), money('opening'),
                     money('income'), money('expense'), money('closing'), Cell(group['count']),
                     Cell('；'.join(notes), tone='warn' if notes else None)])
    return dict(rows=rows, head=1)


def merge_summary(items):
    accounts = [dict(name=group['name'], number=group['number'], currency=group['currency'],
                     documents=[item['doc']['id'] for item in group['items']], notes=group['notes']) for group in _accounts(items)]
    return dict(accounts=accounts, documents=[dict(id=item['doc']['id'], name=item['label'], reviewed=item['doc']['review_status'] == 'reviewed',
                                notes=len(item['notes']), incomplete=bool(item['incomplete']),
                                transactions=item['merged']['summary']['count'] if item['merged'] else 0,
                                repeats=len(item['repeats'])) for item in items])


def _head(*names):
    return [Cell(name, tone='head') for name in names]


def _all_transactions(items):
    """各份流水的列按名称对齐：共有的列在前，核对说明和重复提示在最后。"""
    last = ledger.LABELS['check']
    keyed, columns = [], []
    for item in items:
        keys, count = [], {}
        for name in item['merged']['columns']:
            count[name] = count.get(name, 0) + 1
            keys.append((name, count[name]))      # 同一份里重名的列分开放
        keyed.append(keys)
        columns += [key for key in keys if key not in columns and key != (last, 1)]
    columns.append((last, 1))
    rows = [_head('来源文件', '户名', '账号', *(name for name, _ in columns), '重复提示')]
    for item, keys in zip(items, keyed):
        for index, cells in enumerate(_ledger_rows(item['merged'])):
            tone, repeat = cells[0].tone, item['repeats'].get(index)
            found = dict(zip(keys, cells))
            owner = item['merged']['account']
            row = [Cell(item['label']), Cell(owner['name']), Cell(owner['number'])] + [found.get(key) or Cell('') for key in columns] + [Cell(repeat or '')]
            for cell in row:
                cell.tone = tone or ('warn' if repeat else None)
            rows.append(row)
    return dict(rows=rows, head=1, filter=True)


def _material_row(item, target):
    summary = item['merged']['summary'] if item['merged'] else None
    money = lambda key: Cell(Decimal(summary[key]), '#,##0.00') if summary else Cell('')
    day = lambda key: typed(summary[key], '日期') if summary else Cell('')
    doc, notes, repeats = item['doc'], len(item['notes']), len(item['repeats'])
    reviewed = doc['review_status'] == 'reviewed'
    return [Cell(item['order']), Cell(item['label']), Cell(doc['category'] or ''), Cell(len(item['pages'])),
            Cell('已核对' if reviewed else '未核对', tone=None if reviewed else 'warn'),
            Cell(notes, tone='warn' if notes else None),
            Cell(item['incomplete'] or '无', tone='warn' if item['incomplete'] else None),
            Cell(target, link=target) if target else Cell('无内容'),
            Cell(summary['count']) if summary else Cell(''), day('start'), day('end'), money('opening'), money('income_total'),
            money('expense_total'), money('closing'),
            Cell(repeats, tone='warn' if repeats else None) if summary else Cell('')]


def build_merged(items, exported_at):
    """items 由 collect 得到。返回 xlsx 字节：材料清单、账户汇总、流水汇总、其他材料的表格、表格外文字、核验提示。"""
    used, sheets, targets, index, outside = set(), [], {}, [], []
    material_name, account_name, ledger_name, outside_name, note_name, index_name = (
        sheet_name(name, used) for name in ('材料清单', '账户汇总', '流水汇总', '表格外文字', '核验提示', '表格目录'))
    statements = [item for item in items if item['merged']]
    if statements:
        sheets.append((account_name, _account_sheet(_accounts(statements))))
        sheets.append((ledger_name, _all_transactions(statements)))
        targets.update((item['order'], ledger_name) for item in statements)
    table_sheets = []
    for item in items:
        if item['merged']:
            continue
        found, others = _page_tables(item['pages'], item['warnings'])
        outside += [[Cell(item['label']), Cell(no), Cell(line)] for no, line in others]
        if others:
            targets[item['order']] = outside_name
        stem = re.sub(r'\.[^.]+$', '', item['doc']['name'])
        for position, table in enumerate(found):
            tail = ' ' + table['name']
            name = sheet_name('{}.{}'.format(item['order'], stem)[:31 - len(tail)] + tail, used)
            if not position:
                targets[item['order']] = name
            table_sheets.append((name, _table_sheet(table)))
            row = _index_row(name, table)
            index.append(row[:1] + [Cell(item['label'])] + row[1:])
    if len(index) > 1 or any(row[-1].value for row in index):
        sheets.append((index_name, dict(rows=[_head('工作表', '来源文件', '页码', '表格前的文字', '行数', '列数', '备注')] + index, head=1)))
    sheets += table_sheets
    if outside:
        sheets.append((outside_name, dict(rows=[_head('来源文件', '页码', '内容')] + outside, head=1, filter=True)))
    notes = [[Cell(item['label']), Cell(no), Cell(message)] for item in items for no, message in item['notes']]
    if notes:
        sheets.append((note_name, dict(rows=[_head('来源文件', '页码', '提示')] + notes, head=1, filter=True)))
    head = _head('序号', '来源文件', '类别', '页数', '人工核对', '疑点数', '未完整识别的页', '内容所在工作表', '交易笔数', '起始日期',
                 '截止日期', '期初余额', '收入合计', '支出合计', '期末余额', '疑似重复笔数')
    materials = [head] + [_material_row(item, targets.get(item['order'])) for item in items]
    materials += [[], [None, Cell('导出时间：' + exported_at)]]
    sheets.insert(0, (material_name, dict(rows=materials, head=1)))
    return write([dict(sheet, name=name) for name, sheet in sheets])
