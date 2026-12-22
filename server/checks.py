"""只读核验。输入按页码升序，返回同序的逐页警告。"""
import re
from datetime import datetime
from decimal import Decimal, localcontext
from difflib import SequenceMatcher
from html import unescape
from itertools import islice, zip_longest

AMOUNT = r'[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}(?!\d)'
MONEY = re.compile(r'(?<![\d.])' + AMOUNT)
NUMBER = re.compile(r'\d{4}[-/]\d{1,2}[-/]\d{1,2}|' + AMOUNT + r'|\d{4,}')
ODD = re.compile('[\u0530-\u074f\u0750-\u077f\u0780-\u08ff\ue000-\uf8ff'
                 '\ufb13-\ufdff\ufe70-\ufefc\ufffd\U000f0000-\U000ffffd\U00100000-\U0010fffd]')
TOTAL = re.compile(r'(支出|收入)\s*(笔数|算数合计)\s*[:：|]?\s*([+-]?\d[\d,]*(?:\.\d{2})?)')


def visible(text):
    text = re.sub(r'>\s+<', '><', text)
    text = re.sub(r'</?tr\b[^>]*>|<br\s*/?>', '\n', text, flags=re.I)
    text = re.sub(r'</t[dh]>', '|', text, flags=re.I)
    return unescape(re.sub(r'</?(?:table|tbody|thead|t[dh])\b[^>]*>', '', text, flags=re.I))


ROW_START = re.compile(r'\d{5,8}(?:\s+\d{6})?')


def _rows(text):
    """逐行返回；纯文本里一字段一行的交易（2026-12-16 千问实测）先拼回一行，到下一个日期行为止。"""
    pending = None
    for line in text.splitlines():
        bare = line.strip()
        if '|' in bare:
            if pending is not None:
                yield pending
                pending = None
            yield line
        elif ROW_START.fullmatch(bare):
            if pending is not None:
                yield pending
            pending = bare
        elif pending is not None and bare and not re.match(r'\d{5,8}\s+\d{6}\s', bare):
            pending += ' ' + bare
        else:
            if pending is not None:
                yield pending
                pending = None
            yield line
    if pending is not None:
        yield pending


def transactions(text, state=None):
    """逐笔给出 (日期, 时间, 交易金额, 余额)。带“交易金额”列的按列读，读不出时取行内前两个金额；收入、支出分列的，
    以及日期带分隔符的，按流水合并的规则读（契约修订 35）。state 供续页沿用表头（mapping）和上一笔余额（previous）。"""
    from . import ledger      # ledger 依赖本模块，只能在用时导入
    state = {} if state is None else state
    mapping, before, columns = state.get('mapping'), state.get('previous'), None
    for line in ledger.lines(text):
        raw_cells = ledger._cells(line)
        found = ledger._header(raw_cells)
        if found:
            mapping = state['mapping'] = found
            if ledger.by_columns(found):
                columns = None
                continue
        date_like = re.match(r'\s*\|?\s*\d{4}[-/.年]', line)
        if not found and mapping and (ledger.by_columns(mapping) or date_like):
            row = ledger._transaction(ledger._align(raw_cells, line, mapping), line, mapping)
            if row:
                ledger.settle(row, before)
                before = row['balance']
                state['side'] = {'income': '收入', 'expense': '支出'}.get(row.get('side'))
                yield (re.sub(r'\D', '', row['date']), re.sub(r'\D', '', row['time']) or None,
                       row['amount'], row['balance'])
            continue
        line = line.strip().strip('|').strip()
        cells = [c.strip() for c in line.split('|')] if '|' in line else line.split()
        if not cells:
            continue
        if '交易金额' in line and '余额' in line:
            columns = (next(i for i, c in enumerate(cells) if '交易金额' in c),
                       next((i for i, c in enumerate(cells) if '本次余额' in c),
                            next(i for i, c in enumerate(cells) if '余额' in c)))
            continue
        date = re.fullmatch(r'(\d{5,8})(?:\s*(\d{6}))?', cells[0])
        if not date:
            continue
        day, clock = date.groups()
        if not clock and len(cells) > 1 and re.fullmatch(r'\d{6}', cells[1]):
            clock = cells[1]
        amounts = []
        if columns and max(columns) < len(cells):
            amounts = [MONEY.search(cells[i]) for i in columns]
        if not amounts or not all(amounts):
            amounts = list(islice(MONEY.finditer(line), 2))
        if len(amounts) == 2:
            amount, balance = (Decimal(m.group().replace(',', '')) for m in amounts)
            before = balance
            state['side'] = None
            yield day, clock, amount, balance


def statement(text, previous, warn, state=None):
    state = {} if state is None else state
    state['previous'] = previous
    totals = {'收入': [0, Decimal(0)], '支出': [0, Decimal(0)]}
    # 金额为 0 的行（如利息税 0.00）银行可能计入收入或支出笔数（2026-12-16 材料 57 第 8 页），两边都容许。
    zeros = 0
    last = None
    dates = {}
    for day, clock, amount, balance in transactions(text, state):
        when = day + (' ' + clock if clock else '')
        if len(day) != 8:
            dates.setdefault('日期不完整，可能被扫描边缘截去或漏识别', []).append(when)
        else:
            try:
                datetime.strptime(day, '%Y%m%d')
            except ValueError:
                dates.setdefault('日期不合法', []).append(when)
        if clock and (int(clock[:2]) >= 24 or int(clock[2:4]) >= 60 or int(clock[4:]) >= 60):
            dates.setdefault('时间不合法', []).append(when)
        if previous is not None and previous + amount != balance:
            warn('check_balance', f'{when} 余额不连续，上笔余额 {previous}，本笔金额 {amount}，本次余额 {balance}，应为 {previous + amount}')
        previous = last = balance
        if amount:
            pair = totals[state.get('side') or ('收入' if amount > 0 else '支出')]     # 冲正记在原来的一栏，抵减合计
            pair[0] += 1
            pair[1] += amount
        else:
            zeros += 1
    for problem, lines in dates.items():
        warn('check_date', f'{len(lines)} 行{problem}（如 {lines[0]}）', detail=lines)
    for side, field, value in TOTAL.findall(text):
        index = int(field != '笔数')
        actual = totals[side][index]
        expected = Decimal(value.replace(',', ''))
        if not index and actual <= expected <= actual + zeros:
            continue
        if (abs(expected) if index and side == '支出' else expected) != (abs(actual) if index else actual):
            warn('check_sum' if index else 'check_count', f'{side}{field}不符，表头为 {value}，明细为 {actual}')
    return last


def compare(text, other, warn):
    a, b = NUMBER.findall(text), NUMBER.findall(visible(other))
    for op, i, j, k, end in SequenceMatcher(None, a, b).get_opcodes():
        if op != 'equal':
            for left, right in zip_longest(a[i:j], b[k:end], fillvalue='（缺失）'):
                warn('check_compare', f'识别为 {left}，比对模型为 {right}')


FINANCIAL_RULES = (
    ('资产总计', ('流动资产合计', '非流动资产合计'), ()),
    ('负债合计', ('流动负债合计', '非流动负债合计'), ()),
    ('负债和所有者权益总计', ('负债合计', '所有者权益合计'), ()),
    ('负债和所有者权益总计', ('资产总计',), ()),
    ('净利润', ('利润总额',), ('所得税费用',)),
    ('利润总额', ('营业利润', '营业外收入'), ('营业外支出',)),
) + tuple((kind + '活动产生的现金流量净额', (kind + '活动现金流入小计',), (kind + '活动现金流出小计',))
          for kind in ('经营', '投资', '筹资')) + (
    ('期末现金及现金等价物余额', ('现金及现金等价物净增加额', '期初现金及现金等价物余额'), ()),
)
REPORT_TITLE = re.compile(r'^(?:合并|母公司|企业)?(?:资产负债表|利润表|现金流量表)(?:[（(].*?[）)])?$')
VALUE = re.compile(r'[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?')


def _cells(line):
    """一行拆成 [(内容, 起, 止)]，起止为行内偏移。表格按竖线拆；其余按空白拆，两个汉字之间的空白不拆、并入名称。"""
    if '|' in line:
        cells, start = [], 0
        for part in line.split('|'):
            cells.append((part, start, start + len(part)))
            start += len(part) + 1
        if not cells[-1][0]:
            cells.pop()
        return cells
    cells = []
    for match in re.finditer(r'\S+', line):
        if cells and re.match(r'[\u3400-\u9fff]', match.group()) and re.search(r'[\u3400-\u9fff]$', cells[-1][0]):
            cells[-1] = (cells[-1][0] + match.group(), cells[-1][1], match.end())
        else:
            cells.append((match.group(), match.start(), match.end()))
    return cells


def normalize_name(cell):
    """报表项目名归一：去符号、空白、序号前缀和“（或股本）”类注释，统一同义写法。"""
    name = re.sub(r'[△▲☆#*\s:：]', '', cell)
    name = re.sub(r'[（(]或[^）)]*[）)]', '', name)
    name = re.sub(r'^(?:其中|[一二三四五六七八九十]+、|加|减)', '', name)
    name = name.replace('股东权益', '所有者权益')
    name = re.sub(r'^负债[和及与]所有者权益(?:合计|总计)$', '负债和所有者权益总计', name)
    return re.sub(r'^(?:实收资本净额|股本)$', '实收资本', name)


def financial_rows(text, headers=False):
    """逐个项目返回 dict(name, row, values, spans, group, sub)：row 为行次（无则 None），values 为期末、期初等金额，
    spans 为各金额在 text 中的 (起, 止)。保留空金额的位置，防止期初值移入期末列。group 为项目名所在的
    单元格序号（左右两栏并排的表格，两栏的 group 不同），sub 表示“其中：”明细。headers 为真时也返回
    没有金额的行（如“流动资产：”这类分段标题）。"""
    offset = 0
    for raw in text.splitlines(True):
        line = raw.rstrip('\r\n')
        base = offset + len(line) - len(line.lstrip())
        offset += len(raw)
        line = line.strip()
        entry = None
        names = 0
        for index, (cell, start, end) in enumerate(_cells(line)):
            stripped = cell.strip()
            lead = len(cell) - len(cell.lstrip())
            # Markdown 粗体（备用模型常给合计行加 **）不算内容，改金额时也不动星号。
            bold = len(stripped) - len(stripped.lstrip('*'))
            if bold and stripped.endswith('*' * bold) and len(stripped) > 2 * bold:
                stripped, lead = stripped[bold:-bold].strip(), lead + bold
                lead += len(cell.strip()[bold:-bold]) - len(cell.strip()[bold:-bold].lstrip())
            span = (base + start + lead, base + start + lead + len(stripped))
            if re.search(r'[\u3400-\u9fff]', stripped):
                if entry and (headers or any(v is not None for v in entry['values'])):
                    yield entry
                # 表格按单元格序号分栏；空白分隔的文本空格数不定，按本行第几个项目分栏。
                entry = dict(name=normalize_name(stripped), row=None, values=[], spans=[],
                             group=index if '|' in line else names,
                             sub=bool(re.match(r'[\s△▲☆#*]*其中', stripped)))
                names += 1
            elif entry:
                if re.fullmatch(r'\d{1,3}', stripped):
                    entry['row'] = int(stripped)
                    continue
                if stripped in ('-', '—'):
                    entry['values'].append(Decimal(0))
                elif VALUE.fullmatch(stripped):
                    entry['values'].append(Decimal(stripped.replace(',', '')))
                else:
                    entry['values'].append(None)
                entry['spans'].append(span)
                # 行次空白且后面还有两列金额时，第一格不占期末列。
                if len(entry['values']) == 3 and entry['values'][0] is None:
                    entry['values'].pop(0)
                    entry['spans'].pop(0)
        if entry and (headers or any(v is not None for v in entry['values'])):
            yield entry


PERIOD_CELL = re.compile(r'期末|年末|期初|年初|本期|上期|本年|上年|本月|上月|累计')
PERIODS = ('期末', '期初')


def periods(text, default=PERIODS):
    """报表前两列金额各是什么期间（契约修订 39）：取第一行含两个期间列名的表头，期末、期初类写法归一，
    其余（如本月数、本年累计数）用原列名。没有这样的表头时沿用 default（续页取上一页的）。"""
    for line in text.splitlines():
        names = []
        for cell, _, _ in _cells(line.strip()):
            name = re.sub(r'[\s*]', '', cell)
            if len(name) > 12 or not PERIOD_CELL.search(name):
                continue
            for word, label in (('期末', '期末'), ('年末', '期末'), ('期初', '期初'), ('年初', '年初')):
                if word in name:
                    name = label
                    break
            names.append(name)
        if len(names) >= 2 and names[0] != names[1]:
            return names[0], names[1]
    return default


def end_column(labels):
    """期末金额在第几列：表头写明期初（年初、上期）在前时为 1，否则为 0。"""
    return 1 if re.search('期初|年初|上期|上年', labels[0]) and not re.search('期初|年初|上期|上年', labels[1]) else 0


def financial_items(text):
    """按项目分组，返回 (项目名, 金额列表)。"""
    for entry in financial_rows(text):
        yield entry['name'], entry['values']


def replace_value(text, name, col, value, row=None):
    """把项目 name 第 col 列金额改为 value，返回 (新文本, 起, 原长, 新长)；找不到返回 None。
    有行次 row 且有同行次的该项目时改那一处，否则改核验所用的第一处（该列有值的第一次出现）。"""
    found = [entry for entry in financial_rows(text)
             if entry['name'] == name and len(entry['values']) > col and entry['values'][col] is not None]
    if not found:
        return None
    target = next((entry for entry in found if row is not None and entry['row'] == row), found[0])
    start, end = target['spans'][col]
    old = text[start:end]
    new = ('{:,.2f}' if ',' in old else '{:.2f}').format(value)
    if old in ('-', '—') and value == 0:
        new = old
    return text[:start] + new + text[end:], start, end - start, len(new)


CASH_INCREASE = '现金及现金等价物净增加额'
FX_EFFECT = '汇率变动对现金及现金等价物的影响'
EQUITY_PARTS = ('实收资本', '资本公积', '盈余公积', '未分配利润')
EQUITY_OPTIONAL = ('其他权益工具', '其他综合收益', '专项储备', '一般风险准备')
PARENT_EQUITY = '归属于母公司所有者权益合计'


def financial_rules(items):
    """适用的勾稽等式：固定规则加所有者权益构成（契约修订 30）。构成规则要求实收资本、资本公积、盈余公积、
    未分配利润都在，其余组成项有则计入；合并报表核到归属于母公司所有者权益合计。"""
    rules = list(FINANCIAL_RULES)
    rules.append(('所有者权益合计', (PARENT_EQUITY, '少数所有者权益'), ()))
    nets = tuple(kind + '活动产生的现金流量净额' for kind in ('经营', '投资', '筹资'))
    rules.append((CASH_INCREASE, nets + tuple(name for name in (FX_EFFECT,) if name in items), ()))
    if all(name in items for name in EQUITY_PARTS):
        target = PARENT_EQUITY if PARENT_EQUITY in items else '所有者权益合计'
        positive = EQUITY_PARTS + tuple(name for name in EQUITY_OPTIONAL if name in items)
        rules.append((target, positive, ('库存股',) if '库存股' in items else ()))
    return rules


def financial_warnings(items, results, labels=None):
    for target, positive, negative in financial_rules(items):
        names = positive + negative + (target,)
        if not all(name in items for name in names):
            continue
        for col in (0, 1):
            operands = [items[name].get(col) for name in names]
            if not all(operands):
                continue
            values, numbers, indices = zip(*operands)
            total = _rule_total(values, len(positive))
            if total == values[-1]:
                continue
            period = (labels[indices[-1]] if labels else PERIODS)[col]
            formula = '＋'.join(positive) + ''.join('－' + term for term in negative)
            pages = '、'.join(f'第 {n} 页' for n in sorted(set(numbers)))
            message = f'{pages}：{formula}{period} {total:,.2f} ≠ {target} {values[-1]:,.2f}'
            results[indices[-1]].append(dict(code='check_financial', message=message))


def _rule_total(values, positive):
    """勾稽等式左边：前 positive 项相加，其余（最后一项为目标）相减。"""
    with localcontext() as ctx:
        ctx.prec = max(28, max(len(v.as_tuple().digits) for v in values) + 4)
        return sum(values[:positive]) - sum(values[positive:-1])


# 契约修订 29：识别出标题的报表应有的合计项，用于判断单页关键字段是否齐全。
REPORT_KEYS = (
    ('资产负债表', ('流动资产合计', '非流动资产合计', '资产总计', '流动负债合计', '负债合计',
                '所有者权益合计', '负债和所有者权益总计')),
    ('利润表', ('营业利润', '利润总额', '净利润')),
    ('现金流量表', tuple(kind + '活动产生的现金流量净额' for kind in ('经营', '投资', '筹资'))),
)


def financial_score(text, details=False):
    """单页财务报表识别质量（契约修订 29，增强图重识别择优用）。
    expected/keys：标题对应报表应有的合计项数与取得金额的项数；executed：期末、期初两列中
    运算项齐全、算得出的勾稽数，passed/failed 为其中相符与不符的数目。缺项的勾稽不计入通过。
    details 为真时另含 failures：不符的等式（names 为加项、减项、目标，col 为 0 期末 / 1 期初）。"""
    text = visible(text or '')
    items = {}
    for name, values in financial_items(text):
        columns = items.setdefault(name, {})
        for col, value in enumerate(values[:2]):
            if value is not None:
                columns.setdefault(col, value)
    titles = [re.sub(r'[\s#*|]', '', line) for line in text.splitlines()]
    expected = set()
    for title, keys in REPORT_KEYS:
        if any(REPORT_TITLE.fullmatch(line) and title in line for line in titles):
            expected.update(keys)
    executed = passed = 0
    failures = []
    for target, positive, negative in financial_rules(items):
        names = positive + negative + (target,)
        for col in (0, 1):
            values = [items.get(name, {}).get(col) for name in names]
            if any(value is None for value in values):
                continue
            executed += 1
            if _rule_total(values, len(positive)) == values[-1]:
                passed += 1
            else:
                failures.append(dict(names=list(names), col=col))
    score = dict(expected=len(expected), keys=sum(1 for key in expected if items.get(key)),
                 executed=executed, passed=passed, failed=executed - passed)
    if details:
        score['failures'] = failures
    return score


RULE_NAMES = {name for target, positive, negative in FINANCIAL_RULES for name in positive + negative + (target,)}
RULE_NAMES.update(EQUITY_PARTS + EQUITY_OPTIONAL + (PARENT_EQUITY, '所有者权益合计', '少数所有者权益', '库存股',
                                                    CASH_INCREASE, FX_EFFECT))

# 契约修订 31：明细加总。分段合计 ← 段首标志（分段标题或上一个合计）。
SEGMENTS = (
    ('流动资产合计', ('流动资产',)),
    ('非流动资产合计', ('非流动资产', '流动资产合计')),
    ('流动负债合计', ('流动负债',)),
    ('非流动负债合计', ('非流动负债', '流动负债合计')),
) + tuple(segment for kind in ('经营', '投资', '筹资') for segment in (
    (kind + '活动现金流入小计', (kind + '活动产生的现金流量',)),
    (kind + '活动现金流出小计', (kind + '活动现金流入小计',)),
))
SUBTOTAL = re.compile(r'(?:合计|总计|小计)$')


def _footing_ok(details, col, total):
    """明细之和等于合计即相符。“其中：”后未标注的下属明细无法识别，允许把紧跟其后的 1–3 行一并剔除再核。"""
    values = [d['values'][col] if len(d['values']) > col and d['values'][col] is not None else Decimal(0)
              for d in details]
    with localcontext() as ctx:
        ctx.prec = 40
        if sum(values) == total:
            return True, sum(values)
        for k, d in enumerate(details):
            if d.get('after_sub'):
                for m in range(1, 4):
                    if sum(values[:k]) + sum(values[k + m:]) == total:
                        return True, total
        return False, sum(values)


def footing_warning(text, warn, labels=PERIODS):
    """单页明细加总（契约修订 31）：分段标题（或上一合计）与分段合计之间各明细之和应等于该合计。
    左右两栏并排的表按单元格位置分栏后逐栏核；找不到段首（如合计跨页）不核；“其中：”明细不计入。"""
    columns = {}
    for entry in financial_rows(text, headers=True):
        columns.setdefault(entry['group'], []).append(entry)
    starts = dict(SEGMENTS)
    for entries in columns.values():
        for i, entry in enumerate(entries):
            if entry['name'] not in starts:
                continue
            details, sub, found = [], False, False
            for prior in reversed(entries[:i]):
                if prior['name'] in starts[entry['name']]:
                    found = True
                    break
                if SUBTOTAL.search(prior['name']) or prior['name'] in starts:
                    break
                details.append(prior)
            if not found:
                continue
            details.reverse()
            kept, after_sub = [], False
            for d in details:
                if d['sub']:
                    after_sub = True
                    continue
                if any(v is not None for v in d['values']):
                    kept.append(dict(d, after_sub=after_sub))
                    after_sub = False
            if len(kept) < 2:
                continue
            for col, period in enumerate(labels):
                total = entry['values'][col] if len(entry['values']) > col else None
                if total is None or not any(len(d['values']) > col and d['values'][col] is not None for d in kept):
                    continue
                ok, got = _footing_ok(kept, col, total)
                if not ok:
                    warn('check_footing', f'{entry["name"]}{period}：明细之和 {got:,.2f} ≠ {total:,.2f}'
                         f'（差 {got - total:,.2f}），请核对明细金额或是否漏行')


# 契约修订 31：跨报表一致性。两边只差一位数字时多为识别错误；差额较大多因受限资金等口径差异，不提示。
CROSS_PAIRS = (
    ('货币资金', '期末现金及现金等价物余额', '资产负债表货币资金', '现金流量表期末现金及现金等价物余额'),
)


def _one_digit_apart(a, b):
    x, y = f'{a:.2f}', f'{b:.2f}'
    return len(x) == len(y) and sum(p != q for p, q in zip(x, y)) == 1


def cross_warnings(items, results, labels=None):
    def closing(name):
        for col, value in items.get(name, {}).items():
            if col == end_column(labels[value[2]] if labels else PERIODS):
                return value
        return None

    for left, right, left_label, right_label in CROSS_PAIRS:
        a, b = closing(left), closing(right)
        if not a or not b or a[0] == b[0] or not _one_digit_apart(a[0], b[0]):
            continue
        pages = '、'.join(f'第 {n} 页' for n in sorted({a[1], b[1]}))
        message = (f'{pages}：{left_label}期末 {a[0]:,.2f} 与{right_label} {b[0]:,.2f} 只差一位数字，'
                   '疑似识别错误，请对照原件')
        results[b[2]].append(dict(code='check_cross', message=message))


def duplicate_warning(text, warn):
    """同页同一合计项出现多次且金额不同：多为模型在空白区虚构行或整行错位（契约修订 30）。"""
    seen = {}
    for entry in financial_rows(text):
        if entry['name'] in RULE_NAMES:
            seen.setdefault(entry['name'], []).append(entry)
    for name, entries in seen.items():
        for col in (0, 1):
            values = {e['values'][col] for e in entries if len(e['values']) > col and e['values'][col] is not None}
            if len(values) > 1:
                rows = '、'.join(str(e['row']) for e in entries if e['row'] is not None)
                warn('check_duplicate', f'「{name}」出现 {len(entries)} 次且金额不同' +
                     (f'（行次 {rows}）' if rows else '') + '，可能有错位或虚构的行，请对照原件')
                break


GAP_CELL = re.compile(r'<td\b[^>]*\bcolspan\s*=\s*"?0*(?:[2-9]|[1-9]\d+)\b[^>]*>\s*[-+¥￥]?[\d,.]*\s*</td>', re.I)


def table_issues(text, financial=False):
    """单页表格的异常信号（契约修订 39）：gaps 为横向合并却为空或只有一个数的单元格数（多为几格被并成一格、
    金额丢失），issues 为单页勾稽、明细加总、重复项目的提示数，values 为页内不同的非零金额，amounts 为金额个数。"""
    shown = visible(text or '')
    found = MONEY.findall(shown)
    result = dict(gaps=len(GAP_CELL.findall(text or '')), issues=0, amounts=len(found),
                  values={v for v in found if re.search('[1-9]', v)})
    if financial:
        notes = []
        duplicate_warning(shown, lambda *args: notes.append(args))
        footing_warning(shown, lambda *args: notes.append(args))
        score = financial_score(text)
        result.update(issues=len(notes) + score['failed'], keys=score['keys'], executed=score['executed'])
    return result


def evaluate(pages, bank, financial=False, totals=False):
    """totals：核对各表“合计”行（契约修订 48）。"""
    from . import footing, ledger      # 二者依赖本模块，只能在用时导入
    results = []
    items, labels = {}, []
    previous = last_no = None
    state = {}
    for page in pages:
        no = page['page_no']
        text = visible(page.get('text') or '')
        warnings = []
        results.append(warnings)

        def warn(code, message, **extra):
            warnings.append(dict(code=code, message=f'第 {no} 页：{message}', **extra))

        for line in text.splitlines():
            match = ODD.search(line)
            if match:
                offset = match.start()
                warn('check_char', '发现异常字符，请核对「' + line[max(0, offset-16):offset+17] + '」')
        if bank:
            if last_no != no - 1:
                previous, state = None, {}
            with localcontext() as ctx:
                ctx.prec = max(28, len(text) + 2)
                previous = statement(ledger.prepare(page.get('text') or ''), previous, warn, state)
            if page.get('status') != 'done':
                previous, state = None, {}
            last_no = no
        labels.append(periods(text, labels[-1] if labels else PERIODS) if financial else PERIODS)
        if financial:
            duplicate_warning(text, warn)
            footing_warning(text, warn, labels[-1])
            found = set()
            for name, values in financial_items(text):
                found.add(name)
                columns = items.setdefault(name, {})
                for col, value in enumerate(values[:2]):
                    if value is not None:
                        columns.setdefault(col, (value, no, len(results)-1))
            if len(found) < 5 and any(REPORT_TITLE.fullmatch(re.sub(r'[\s#*|]', '', line))
                                      for line in text.splitlines()):
                warn('check_missing', '报表数据疑似缺失')
        if page.get('compare_text') is not None and page.get('status') in ('done', 'truncated'):
            compare(text, page['compare_text'], warn)
    if financial:
        financial_warnings(items, results, labels)
        cross_warnings(items, results, labels)
    if totals:
        index = {page['page_no']: i for i, page in enumerate(pages)}
        for no, message in footing.warnings(pages):
            results[index[no]].append(dict(code='check_footing', message=message))
    return results
