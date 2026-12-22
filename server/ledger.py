"""契约修订 32：银行流水跨页合并。

把各页识别正文里的交易明细合成一张表：表头按含义归到统一列（日期、时间、摘要、收入、支出、余额、
对方信息），续页没有表头时沿用上一页；没有日期的续行（附言、对方账号户名）并入上一笔；单列带符号的
交易金额拆成收入、支出；逐笔核对余额是否连续。只读，不改正文。
"""
import re
from decimal import Decimal, InvalidOperation

from . import account, checks

DATE = re.compile(r'(\d{4})[-/.年]?(\d{1,2})[-/.月]?(\d{1,2})日?')
CLOCK = re.compile(r'(\d{1,2}):?(\d{2}):?(\d{2})?')
# 纯数字日期允许 5–7 位：扫描件左边缘常截去年份开头（2026-12-17 实测 20230125 识别为 230125），
# 合并时再按前后完整日期补全。
STAMP = re.compile(r'(?P<date>\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}日?|\d{5,8})'
                   r'(?:[\sT]*(?P<clock>\d{1,2}:\d{2}(?::\d{2})?|\d{6}))?(?=\s|$)')
NUMBER = re.compile(r'[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?')
# 按先后匹配，先命中的含义优先；“对方”类放在金额前，避免“对方账号”之类被误归。
FIELDS = (
    ('balance', ('余额',)),
    ('counterparty', ('对方', '交易对手', '收款人', '付款人')),
    ('income', ('收入', '贷方', '存入', '转入')),
    ('expense', ('支出', '借方', '支取', '转出')),
    ('amount', ('交易金额', '发生额', '金额')),
    ('date', ('日期',)),
    ('time', ('时间',)),
    ('summary', ('摘要', '用途', '附言', '备注', '交易类型')),
)
LABELS = dict(page='页码', date='交易日期', time='交易时间', summary='摘要', income='收入', expense='支出',
              balance='余额', counterparty='对方信息', check='核对说明')
EXTRA_LABEL = '附言及对方信息'
# “借贷标志”一类的列：金额不带符号，由这一列说明收支方向。
DIRECTION = re.compile(r'(?:交易)?(?:(?:借/?贷|贷/?借|收/?支|收/?付|存/?取|借或贷)(?:标志|标识|标记|方向|别|类型|符号)?|方向)'
                       r'|D/?C|C/?D|DR/?CR|CR/?DR', re.I)
SIDES = {'借': 'expense', '贷': 'income', '支': 'expense', '收': 'income'}
OUT = ('借', '借方', '支', '支出', '付', '付出', '取', '支取', '出', '转出', 'D', 'DR', '-')
IN = ('贷', '贷方', '收', '收入', '存', '存入', '入', '进', '转入', 'C', 'CR', '+')


def _cells(line):
    line = line.strip()
    if '|' in line:
        # 首尾只各去一个竖线：HTML 行尾的空单元格也是连续竖线，全去掉会少列。
        line = line[1:] if line.startswith('|') else line
        line = line[:-1] if line.endswith('|') else line
        return [cell.strip() for cell in line.split('|')]
    return line.split()


def _field(cell):
    text = re.sub(r'[\s*]', '', cell)
    if not text or len(text) > 16 or re.search(r'笔数|合计|\d', text):
        return None
    if DIRECTION.fullmatch(re.sub(r'[（(].*?[)）]', '', text)):
        return 'direction'
    if '余额' in text and '方向' in text:
        return None      # “余额方向”既不是余额也不是本笔的收支方向
    if not any(word in text for word in FIELDS[0][1] + FIELDS[1][1]) and \
            all(any(word in text for word in words) for _, words in FIELDS[2:4]):
        return 'amount'      # “收入/支出金额”合在一列，按带符号的交易金额读
    for field, words in FIELDS:
        if any(word in text for word in words):
            return field
    return None


def _header(cells):
    """表头行 → {列序: 含义或原列名}；不像表头时返回 None。"""
    fields = [_field(cell) for cell in cells]
    combined = [i for i, f in enumerate(fields) if f == 'amount' and '额' not in cells[i]]
    if combined and fields.count('amount') > len(combined):
        for i in combined:      # “收入/支出”之外另有金额列时，它是方向列
            fields[i] = 'direction'
    known = {f for f in fields if f}
    if 'date' not in known or not known & {'balance', 'amount', 'income', 'expense'} or len(known) < 3:
        return None
    mapping, used = {}, set()
    for index, (cell, field) in enumerate(zip(cells, fields)):
        name = re.sub(r'\s+', '', cell)
        if field and field not in used:
            mapping[index] = field
            used.add(field)
        elif name:
            mapping[index] = name
    return mapping


def is_split(mapping):
    """收入、支出（贷方、借方）分列，没有带符号的交易金额列。"""
    fields = set((mapping or {}).values())
    return bool(fields & {'income', 'expense'}) and 'amount' not in fields


def by_columns(mapping):
    """收支方向靠列位置（收支分列）或方向列（借贷标志）判断的流水，不能只取行内前两个金额。"""
    fields = set((mapping or {}).values())
    return is_split(mapping) or {'amount', 'direction'} <= fields


def _sign(cell):
    text = re.sub(r'\s', '', cell or '').upper()
    return -1 if text in OUT else 1 if text in IN else 0


SPAN = re.compile(r'\b(col|row)span\s*=\s*["\']?(\d{1,2})', re.I)
TR = re.compile(r'<tr\b[^>]*>(.*?)</tr>', re.I | re.S)
TD = re.compile(r'<t[dh]\b([^>]*)>(.*?)</t[dh]>', re.I | re.S)


def _expand_spans(table):
    """表头各行（第一笔交易之前）的合并单元格补成空格子，使上下两行表头、表头与数据行列数对齐。"""
    source, out, position, below = table.group(), [], 0, {}
    for row in TR.finditer(source):
        cells = TD.findall(row.group(1))
        if any(_stamp(checks.visible(body)) for _, body in cells[:3]):
            break
        line, column = [], 0
        for attributes, body in cells:
            while below.get(column):
                below[column] -= 1
                line.append('')
                column += 1
            spans = {kind.lower(): max(1, int(size)) for kind, size in SPAN.findall(attributes)}
            for offset in range(spans.get('col', 1)):
                line.append('' if offset else body)
                below[column] = spans.get('row', 1) - 1
                column += 1
        while below.get(column):
            below[column] -= 1
            line.append('')
            column += 1
        out += [source[position:row.start()], '<tr>', *('<td>' + body + '</td>' for body in line), '</tr>']
        position = row.end()
    return ''.join(out) + source[position:]


def prepare(text):
    """识别正文 → 供逐行读取的可见文本，HTML 表头的合并单元格已补齐。"""
    if SPAN.search(text):
        text = re.sub(r'<table\b.*?</table>', _expand_spans, text, flags=re.I | re.S)
    return checks.visible(text)


def _join_header(upper, lower):
    """“发生额”下一行再分借方、贷方的两行表头 → 合成一行的各列名；不是这种表头返回 None。"""
    group = next((i for i, cell in enumerate(upper) if _field(cell) == 'amount'), None)
    sides = [SIDES.get(re.sub(r'\s', '', cell)) or _field(cell) for cell in lower]
    if group is None or not {'income', 'expense'} <= set(sides):
        return None
    lower = [cell + '方' if cell in ('借', '贷') else {'收': '收入', '支': '支出'}.get(cell, cell) for cell in lower]
    if len(upper) == len(lower) and sides[group] in ('income', 'expense'):
        names, parent = [], ''
        for top, bottom, side in zip(upper, lower, sides):
            parent = top or parent
            names.append(bottom if side in ('income', 'expense') else (parent if bottom and not top else top) + bottom)
        return names
    names = [cell for cell in lower if cell]
    if len(names) != 2:
        return None
    # 下一行没有和上一行对齐：直接用两个列名替换“发生额”（其后留有空格子的一并占用）。
    after = group + (2 if upper[group + 1:group + 2] == [''] else 1)
    return upper[:group] + names + upper[after:]


def lines(text):
    """prepare 过的文本逐行给出（纯文本一字段一行的已拼回），两行表头合成一行。"""
    held = []      # 可能是上半截的表头行，及其后的分隔行
    for line in checks._rows(text):
        if held and (not line.strip() or re.fullmatch(r'[\s|:\-]+', line)):
            held.append(line)
            continue
        cells = _cells(line)
        if held:
            names = _join_header(_cells(held[0]), cells)
            if names:
                yield '| ' + ' | '.join(names) + ' |' if '|' in line else ' '.join(names)
                held = []
                continue
            yield from held
            held = []
        mapping = _header(cells)
        if mapping and 'amount' in mapping.values() and 'direction' not in mapping.values():
            held = [line]
        else:
            yield line
    yield from held


def _money(cell):
    text = re.sub(r'[\s¥￥元]', '', cell or '').replace('－', '-').replace('＋', '+')
    if not text or text in ('-', '—', '--'):
        return None
    if not NUMBER.fullmatch(text):
        return None
    try:
        return Decimal(text.replace(',', ''))
    except InvalidOperation:
        return None


def _stamp(text):
    """单元格开头的日期（和时间）→ (YYYY-MM-DD 或原样, HH:MM:SS 或 '')；不是日期返回 None。"""
    match = STAMP.match((text or '').strip())
    if not match:
        return None
    raw = match.group('date')
    parts = DATE.fullmatch(raw)
    day = raw
    if parts and len(raw) >= 8:
        y, m, d = (int(v) for v in parts.groups())
        if 1 <= m <= 12 and 1 <= d <= 31:
            day = f'{y:04d}-{m:02d}-{d:02d}'
    clock = ''
    if match.group('clock'):
        c = CLOCK.fullmatch(match.group('clock'))
        if c:
            h, mi, s = c.group(1), c.group(2), c.group(3) or '00'
            clock = f'{int(h):02d}:{mi}:{s}'
    return day, clock


def _plain(line, mapping):
    """无表头或列数对不上时的兜底：按出现顺序取前两个金额为交易金额、余额。"""
    amounts = list(checks.MONEY.finditer(line))
    if len(amounts) < 2:
        return None
    first, second = (Decimal(m.group().replace(',', '')) for m in amounts[:2])
    rest = checks.MONEY.sub('', line).replace('|', ' ').strip()
    rest = STAMP.sub('', rest, count=1)
    summary = ' '.join(rest.split())
    found = dict(amount=first, balance=second, summary=summary, raw=(amounts[0].group(), amounts[1].group()))
    if is_split(mapping):
        order = [f for _, f in sorted(mapping.items()) if f in ('income', 'expense', 'balance')]
        values = dict(zip(order, (Decimal(m.group().replace(',', '')) for m in amounts)))
        raws = dict(zip(order, (m.group() for m in amounts)))
        if len(order) == 3 == len(amounts) and not (values['income'] and values['expense']):
            # 没有发生的一列印成 0.00，三个金额与三列一一对应。
            side = 'expense' if values['expense'] else 'income'
            found.update(amount=values['income'] - abs(values['expense']), balance=values['balance'], side=side,
                         red=values['expense'] < 0, raw=(raws[side], raws['balance']))
        else:
            # 空格子丢了，看不出在哪一列：先不定方向，由 settle 按余额判断。
            if order[0] == 'balance':
                found.update(amount=second, balance=first, raw=found['raw'][::-1])
            found.update(amount=abs(found['amount']), unsigned=bool(found['amount']), minus=found['amount'] < 0)
    elif by_columns(mapping):
        signs = [_sign(part) for part in summary.split() if part not in ('-', '+') and _sign(part)]
        if len(signs) == 1:
            found.update(amount=signs[0] * first if first > 0 else first, side='expense' if signs[0] < 0 else 'income',
                         red=signs[0] < 0 and first < 0)
        else:
            found.update(unsigned=first > 0)
    return found


def settle(row, previous):
    """收支方向未定的交易按上一笔余额定方向；两个方向都接不上时保持未定。
    支出印成负数的（red）也走这里：多数是支出本身带负号，余额反而增加的是红字冲正。"""
    if row.get('unsigned') and previous is not None:
        for amount in (row['amount'], -row['amount']):
            if previous + amount == row['balance']:
                row.update(amount=amount, unsigned=False)
                break


def _align(cells, line, mapping):
    """纯文本行按空白拆开后，“日期 时间”会成两格；表头没有单独的时间列时合回一格，使各格与表头对齐。"""
    if ('|' not in line and len(cells) > 1 and re.fullmatch(r'\d{5,8}', cells[0]) and
            re.fullmatch(r'\d{6}', cells[1]) and (mapping or {}).get(1) != 'time'):
        return [cells[0] + ' ' + cells[1]] + cells[2:]
    return cells


def _aligned(cells, line, mapping):
    """各格能否按表头列读。纯文本丢了空格子就会错列，须金额类和余额所在格都是两位小数金额才可信。"""
    if not mapping:
        return False
    width = max(mapping) + 1
    index = {field: i for i, field in mapping.items()}
    if '|' in line:
        size = len(cells)
        while size > width and not cells[size - 1]:
            size -= 1
        if abs(size - width) > 1:
            return False
        if not by_columns(mapping):
            return True
        if not is_split(mapping):
            return size >= width or all(index.get(f, width) < len(cells) and checks.MONEY.fullmatch(cells[index[f]])
                                        for f in ('amount', 'balance'))
        # 收支分列最怕错列：收入、支出不能同时有数；少一格时余额格须是两位小数金额。
        sides = [_money(cells[i]) for f, i in index.items() if f in ('income', 'expense') and i < len(cells)]
        balance = index.get('balance', width)
        return not (len(sides) == 2 and all(sides)) and \
            (size >= width or balance < len(cells) and bool(checks.MONEY.fullmatch(cells[balance])))
    if is_split(mapping):
        # 纯文本里空格子会丢，只有收入、支出、余额三格都印了金额时才按列读。
        needed = [index.get(f) for f in ('income', 'expense', 'balance')]
        return all(i is not None and i < len(cells) and checks.MONEY.fullmatch(cells[i]) for i in needed) and \
            not all(_money(cells[i]) for i in needed[:2])
    needed = [index.get('amount'), index.get('balance')]
    return all(i is not None and i < len(cells) and checks.MONEY.fullmatch(cells[i]) for i in needed)


def _transaction(cells, line, mapping):
    """一行交易 → dict；不是交易行返回 None。"""
    date_col = next((i for i, f in (mapping or {}).items() if f == 'date'), None)
    start = date_col if date_col is not None and date_col < len(cells) and cells[date_col] else 0
    stamp = _stamp(cells[start]) if cells else None
    # 日期和时间分在两格（纯文本按空白拆开，或表格两列）时合起来读。
    if (stamp is None or not stamp[1]) and start + 1 < len(cells) and re.fullmatch(r'\d{6}', cells[start + 1]) and \
            (mapping is None or mapping.get(start + 1) == 'time'):
        stamp = _stamp(cells[start] + ' ' + cells[start + 1]) or stamp
    if stamp is None:
        return None
    # 5–7 位纯数字又没有时间的（如截边后的“短信费”行），只在按表头读得出金额和余额时才算交易。
    weak = stamp[0].isdigit() and len(stamp[0]) < 8 and not stamp[1]
    row = dict(date=stamp[0], time=stamp[1], others={}, extra=[])
    values, sign, side, red = {}, 0, None, False
    if _aligned(cells, line, mapping):
        for index, cell in enumerate(cells):
            field = mapping.get(index)
            if field is None or not cell or index == start:
                continue
            if field == 'time':
                clock = _stamp('2000-01-01 ' + cell)
                row['time'] = row['time'] or (clock[1] if clock else cell)
            elif field in ('amount', 'income', 'expense', 'balance'):
                values[field] = _money(cell)
            elif field in ('summary', 'counterparty'):
                row[field] = cell
            elif field == 'direction':
                sign = _sign(cell)
            else:
                row['others'][field] = cell
    if values.get('balance') is None or all(values.get(k) is None for k in ('amount', 'income', 'expense')):
        fallback = None if weak else _plain(line, mapping)
        if fallback is None:
            return None
        values = dict(amount=fallback['amount'], balance=fallback['balance'])
        row.update(_raw=fallback['raw'], unsigned=fallback.get('unsigned', False), minus=fallback.get('minus', False))
        side, red = fallback.get('side'), fallback.get('red', False)
        row.setdefault('summary', fallback['summary'])
    if values.get('amount') is not None:
        amount = values['amount']
        if by_columns(mapping) and '_raw' not in row:
            if amount > 0:      # 金额自带负号的，以负号为准
                amount = sign * amount if sign else amount
                row['unsigned'] = not sign
            side = {-1: 'expense', 1: 'income'}.get(sign)
            red = side == 'expense' and values['amount'] < 0
    else:
        income, expense = values.get('income') or 0, values.get('expense') or 0
        amount = income - abs(expense)
        side, red = 'expense' if expense else 'income', expense < 0
    row['side'] = side
    if red:
        row.update(red=True, unsigned=True)
    row.update(amount=Decimal(amount), balance=values['balance'])
    if '|' not in line and _aligned(cells, line, mapping):
        # 一字段一行的页，附言会接在本行末尾；反之行尾几列也可能落到下一行（见 _continue_plain）。
        row['_missing'] = [mapping.get(i) for i in range(len(cells), max(mapping) + 1)]
        if cells[max(mapping) + 1:]:
            row['extra'].append(' '.join(cells[max(mapping) + 1:]))
    return row


def _continue_plain(row, cells):
    """交易行之后紧跟的纯文本行：先补齐本笔缺的末尾几列，其余作附言。"""
    names, row['_missing'] = row.get('_missing') or [], []
    for name, cell in zip(names, cells):
        if name in ('summary', 'counterparty'):
            row[name] = cell
        elif name:
            row['others'][name] = cell
    if cells[len(names):]:
        row['extra'].append(' '.join(cells[len(names):]))


def _expected_count(text):
    """页眉“本页支出笔数、收入笔数”之和；两项不全时返回 None。"""
    found = {side: value for side, field, value in checks.TOTAL.findall(text) if field == '笔数'}
    if len(found) < 2:
        return None
    return sum(int(Decimal(value.replace(',', ''))) for value in found.values())


def merge(pages):
    """pages 按页码升序，每项含 page_no、text、status。返回 dict(columns, rows, summary, account)。"""
    rows, mapping, extra_label = [], None, None
    previous_no = None
    seen_others, issues = [], []
    for page in pages:
        no, text = page['page_no'], prepare(page.get('text') or '')
        if previous_no is not None and no != previous_no + 1:
            mapping = None
        previous_no = no
        last = None
        after_header, first = False, len(rows)
        for line in lines(text):
            if not line.strip() or re.fullmatch(r'[\s|:\-]+', line):
                continue
            cells = _cells(line)
            header = _header(cells)
            if header:
                mapping, after_header = header, True
                continue
            cells = _align(cells, line, mapping)
            row = _transaction(cells, line, mapping)
            if row:
                after_header = False
                row['page'] = no
                rows.append(row)
                last, plain_next = row, '|' not in line
                continue
            filled = [cell for cell in cells if cell]
            if after_header and filled and '|' in line:
                # 表头下紧跟的无日期行是第二行表头（如“对方账号户名/附言”），给续行命名。
                extra_label = extra_label or ' '.join(filled)
                after_header = False
            elif last is not None and filled and '|' in line:
                last['extra'].append(' '.join(filled))
            elif last is not None and filled and plain_next:
                _continue_plain(last, filled)      # 只接一行，避免把页脚、印章文字并进来
                last = None
            else:
                last = None
        for row in rows[first:]:
            for name in row['others']:
                if name not in seen_others:
                    seen_others.append(name)
        issue = _page_issue(no, page.get('status'), rows[first:], _expected_count(text))
        if issue:
            issues.append(issue)
        if page.get('status') != 'done':
            mapping = None
    result = _finish(rows, seen_others, extra_label or EXTRA_LABEL, issues)
    result['account'] = account.extract(pages)
    _check_period(rows, result['account'])
    return result


def _check_period(rows, owner):
    """交易日期落在账单起止日期之外的，提示核对（多为日期或起止日期识别有误）。"""
    if not owner['start']:
        return
    outside = [r for r in rows if re.fullmatch(r'\d{4}-\d{2}-\d{2}', r['date']) and not owner['start'] <= r['date'] <= owner['end']]
    if outside:
        owner['notes'].append(dict(page=outside[0]['page'], message='有 {} 笔交易的日期不在起止日期（{} 至 {}）内，第一笔为 {}'.format(
            len(outside), owner['start'], owner['end'], outside[0]['date'])))


def _page_issue(no, status, rows, expected):
    """没取出交易、笔数与页眉不符或识别未完成的页 → dict(page, count, expected, message)。"""
    count, moved = len(rows), sum(1 for row in rows if row['amount'])
    if expected is not None and not moved <= expected <= count:     # 金额为 0 的行，银行可能不计笔数
        message = f'取出 {count} 笔，页眉为 {expected} 笔'
    elif not count and expected != 0:
        message = '没有取出交易'
    elif status != 'done':
        message = '识别未完成或不完整'
    else:
        return None
    return dict(page=no, count=count, expected=expected, message=message)


def _complete_dates(rows):
    """5–7 位的残缺日期按最近一笔完整日期的年份开头补全；补全后须是合法日期且不早于前一笔。"""
    full = [i for i, r in enumerate(rows) if re.fullmatch(r'\d{4}-\d{2}-\d{2}', r['date'])]
    for i, row in enumerate(rows):
        raw = row['date']
        if not (raw.isdigit() and len(raw) < 8):
            continue
        before = [j for j in full if j < i]
        after = [j for j in full if j > i]
        ref = rows[before[-1]]['date'] if before else rows[after[0]]['date'] if after else None
        if not ref:
            continue
        compact = ref.replace('-', '')
        for candidate in (compact[:8 - len(raw)] + raw, str(int(compact[:4]) + 1)[:8 - len(raw)] + raw):
            parts = DATE.fullmatch(candidate)
            if not parts:
                continue
            y, m, d = (int(v) for v in parts.groups())
            day = f'{y:04d}-{m:02d}-{d:02d}'
            if 1 <= m <= 12 and 1 <= d <= 31 and (not before or day >= rows[before[-1]]['date']):
                row['date'], row['note'] = day, f'日期按前后补全（原为 {raw}）'
                break
        else:
            row['note'] = f'日期不完整（原为 {raw}）'


def _guess_red(row, rows):
    """没有上一笔余额可比的负数支出：别处支出都印正数的按冲正，都印负数的按支出，只此一笔时存疑。"""
    expenses = [r for r in rows if r.get('side') == 'expense' and r['amount']]
    if any(not r.get('red') for r in expenses):
        row.update(amount=abs(row['amount']), unsigned=False)
    elif len(expenses) > 1:
        row['unsigned'] = False


def _side(row):
    """本笔列在收入还是支出：有列或借贷标志的照原位置（冲正因此为负数），否则看正负号。"""
    if row.get('side'):
        return row['side']
    return 'income' if row['amount'] > 0 and not row.get('minus') else 'expense'


def _finish(rows, others, extra_label, issues):
    _complete_dates(rows)
    kept, dropped, breaks = [], 0, []
    previous = None
    for row in rows:
        amount = abs(row['amount']) if row.get('unsigned') else row['amount']
        key = (row['date'], row['time'], amount, row['balance'])
        if kept and kept[-1]['page'] != row['page'] and (key == kept[-1]['_key'] or row.get('unsigned') and
                                                         key == kept[-1]['_key'][:2] + (abs(kept[-1]['amount']), kept[-1]['balance'])):
            dropped += 1          # 跨页重复（上页末行在本页开头又出现）
            continue
        if previous is not None and kept[-1]['page'] + 1 >= row['page']:
            settle(row, previous['balance'])
        if row.get('unsigned') and row.get('red'):
            _guess_red(row, rows)
        note = None
        if row.get('unsigned'):
            note = '支出为负数，可能是冲正，暂按支出计' if row.get('red') else '收入、支出未能区分，暂计为收入'
        elif row['amount'] and (_side(row) == 'income') != (row['amount'] > 0):
            note = '红字冲正'
        row['note'] = '；'.join(filter(None, (row.get('note'), note)))
        row['_key'] = (row['date'], row['time'], row['amount'], row['balance'])
        if previous is None or kept[-1]['page'] + 1 < row['page']:
            row['check'] = '' if previous is None else '与上一笔之间有缺页，余额未核对'
        elif previous['balance'] + row['amount'] == row['balance']:
            row['check'] = '余额连续'
        else:
            row['check'] = f'余额不连续，应为 {previous["balance"] + row["amount"]:.2f}'
            breaks.append(dict(page=row['page'], date=row['date'], time=row['time'],
                               expected=str(previous['balance'] + row['amount']), balance=str(row['balance'])))
        previous = row
        kept.append(row)
    has_counterparty = any(row.get('counterparty') for row in kept)
    has_extra = any(row['extra'] for row in kept)
    columns = [LABELS[k] for k in ('page', 'date', 'time', 'summary', 'income', 'expense', 'balance')]
    if has_counterparty:
        columns.append(LABELS['counterparty'])
    if has_extra:
        columns.append(extra_label)
    columns += others + [LABELS['check']]
    out = []
    income = [r['amount'] for r in kept if r['amount'] and _side(r) == 'income']
    expense = [-r['amount'] for r in kept if r['amount'] and _side(r) == 'expense']
    pending = list(issues)
    for row in kept:
        # 缺交易的页没有自己的行，提示写在其后第一笔上；末尾的页由 summary.issues 提示。
        notes = [f'第 {i["page"]} 页{i["message"]}' for i in pending if i['page'] <= row['page']]
        pending = [i for i in pending if i['page'] > row['page']]
        amount, side = row['amount'], _side(row) if row['amount'] else ''
        values = [row['page'], row['date'], row['time'], row.get('summary', ''),
                  f'{amount:.2f}' if side == 'income' else '', f'{-amount:.2f}' if side == 'expense' else '',
                  f'{row["balance"]:.2f}']
        if has_counterparty:
            values.append(row.get('counterparty', ''))
        if has_extra:
            values.append(' '.join(row['extra']))
        note = '；'.join(part for part in (row['check'], row.get('note'), *notes) if part)
        values += [row['others'].get(name, '') for name in others] + [note]
        out.append(values)
    summary = dict(count=len(kept), pages=len({r['page'] for r in kept}), duplicates=dropped,
                   income_count=len(income), income_total=f'{sum(income, Decimal(0)):.2f}',
                   expense_count=len(expense), expense_total=f'{sum(expense, Decimal(0)):.2f}',
                   breaks=breaks, issues=issues)
    if kept:
        first, final = kept[0], kept[-1]
        summary.update(start=first['date'], end=final['date'],
                       opening=f'{first["balance"] - first["amount"]:.2f}', closing=f'{final["balance"]:.2f}')
    return dict(columns=columns, rows=out, summary=summary)
