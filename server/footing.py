"""契约修订 48：带“合计”行的表格，核对各行明细之和是否等于合计；跨页的表接起来再核。

只核结构清楚的表。分不清层次的（有小计、层层嵌套等）不核，宁可漏报也不误报。
"""
import re
from decimal import Decimal, localcontext
from itertools import product

SPACE = re.compile(r'\s+')
TOTAL = re.compile(r'(?:合计|总计|总合计)(?:[（(][^（）()]*[）)])?[:：]?')
NESTED = re.compile(r'小计|合计|总计|累计|净额|净值|价值|余额$')
# 这些列相加没有意义。
SKIP = re.compile(r'比例|比率|占比|百分|率|%|％|单价|均价|价格|日期|时间|年限|账龄|期限|序号|编号|行次|号码|账号|页码')
AMOUNT = re.compile(r'(?P<open>\()?(?P<sign>[+-])?[¥￥$]?(?P<body>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?P<close>\))?(?:元|万元)?')
HALF = str.maketrans('，－−—–（）', ',----()')
GROUP = re.compile(r'[一二三四五六七八九十]+、')
INCLUDED = re.compile(r'(?:其中|包括|含)[:：]')


def _squash(text):
    return SPACE.sub('', text)


def _number(cell):
    """→ Decimal；空格和横线为 0；读不成数的为 None。"""
    text = _squash(cell).translate(HALF)
    if not text.strip('-/'):
        return Decimal(0)
    match = AMOUNT.fullmatch(text)
    if not match or bool(match['open']) != bool(match['close']):
        return None
    value = Decimal(match['body'].replace(',', ''))
    return -value if match['open'] or match['sign'] == '-' else value


def _readings(names):
    """明细的几种合理取法，每种为 [(行, 正负)]。任何一种相符即算相符。

    “其中：”行不计；其后可能还有没标注的下属明细，1–3 行也试着剔除。各行有的带“一、二、”编号时，也试只加带编号的行。"""
    signs = [(-1 if re.match(r'减[:：]', name) else 1) for name in names]
    starts = [i for i, name in enumerate(names) if INCLUDED.match(name)]
    for extra in product(range(4), repeat=min(len(starts), 4)):
        dropped = set(starts)
        for start, more in zip(starts, extra):
            dropped |= set(range(start, start + more + 1))
        yield [(i, sign) for i, sign in enumerate(signs) if i not in dropped]
    numbered = [i for i, name in enumerate(names) if GROUP.match(name)]
    if 1 < len(numbered) < len(names):
        yield [(i, signs[i]) for i in numbered]


def _label(row):
    return next((_squash(cell) for cell in row if cell.strip()), '')


def _differences(table):
    """→ (合计行号, 明细起始行号, [(列名, 明细之和, 合计)])；无从核对为 None。只核表中唯一的一行合计。"""
    rows, head = table['rows'], table['head']
    totals = [r for r in range(head, len(rows)) if TOTAL.fullmatch(_label(rows[r]))]
    if not head or len(totals) != 1 or totals[0] == head:
        return None
    last = totals[0]
    details = [(r, _label(rows[r])) for r in range(head, last) if any(cell.strip() for cell in rows[r])]
    names = [name for _, name in details]
    if any(NESTED.search(name) for name in names):
        return None
    titles = [_squash(''.join(row[c] for row in rows[:head])) for c in range(len(rows[0]))]
    found = []
    for column in range(1, len(rows[0])):
        cells = [rows[r][column] for r, _ in details]
        values, total = [_number(cell) for cell in cells], _number(rows[last][column])
        if (SKIP.search(titles[column]) or total is None or not rows[last][column].strip(' -—–/') or None in values
                or not any(values)):
            continue
        with localcontext() as context:
            context.prec = 60
            sums = [sum((values[i] * sign for i, sign in reading), Decimal(0)) for reading in _readings(names)]
        if total not in sums:
            found.append((titles[column], sums[0], total))
    return last, head, found


def warnings(pages):
    """→ [(合计所在页, 提示)]。"""
    if not any(re.search(r'[合总]\s*计', page.get('text') or '') for page in pages):
        return []
    from . import excel_export      # excel_export 依赖 checks，只能在用时导入
    status = {page['page_no']: page.get('status') for page in pages}
    result = []
    for item in excel_export.joined_tables([dict(p, status=p.get('status')) for p in pages])[0]:
        sources = item['sources']
        if item['partial'] or any(status[no] != 'done' for no in sources):
            continue
        checked = _differences(item['table'])
        if not checked or not checked[2]:
            continue
        last, first, found = checked
        span = sorted(set(sources[first:last + 1]))
        name = '「{}」'.format(item['table']['title'][:30]) if item['table']['title'] else '表格'
        parts = ['{} {:,} ≠ {:,}（差 {:,}）'.format(title or '金额', got, total, got - total) for title, got, total in found[:3]]
        more = '等 {} 列'.format(len(found)) if len(found) > 3 else ''
        result.append((sources[last], '{}：{}明细之和与合计不符：{}{}，请核对明细金额或是否漏行'.format(
            '、'.join('第 {} 页'.format(no) for no in span), name, '；'.join(parts), more)))
    return result
