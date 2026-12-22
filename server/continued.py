"""契约修订 47：判断相邻两页的表格是不是同一个表，是则接成一个。

只看版面结构，不看材料类型。宁可不并：并错了会把两个表的数混在一起，不并只是分成两张工作表。
"""
import re
from difflib import SequenceMatcher

SPACE = re.compile(r'\s+')
HALF = str.maketrans('，－−（）％：', ',--()%:')
SEAL = re.compile(r'[（(](?:印章|公章|签章|签名|二维码|条形码|水印)[）)]')
PAGE_NO = re.compile(r'第?\d+页?[/／,，]?共\d+页|第\d+页|page\d+(?:of\d+)?|\d+[/／]\d+|[-—–·]*\d{1,4}[-—–·]*', re.I)
CONTINUED = re.compile(r'[（(]?(?:续表|续上表|接上表|接上页|上接第?\d*页|转下页|下转第?\d*页|未完待续|续)[）)]?[:：]?')
SUFFIX = re.compile(r'[（(]续(?:表|\d+|[一二三四五六七八九十]+)?[）)]$|续表$')
NUMERAL = re.compile(r'\d+|[一二三四五六七八九十百]+')
VALUE = re.compile(r'[(（]?[+-]?[¥￥$]?\d[\d,]*(?:\.\d+)?%?[)）]?|\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}日?')
TOTAL = re.compile(r'(?:合计|总计|总合计)[:：]?')


def _squash(text):
    return SPACE.sub('', text).translate(HALF)


def _value(cell):
    return bool(VALUE.fullmatch(_squash(cell)))


def _blank(cell):
    return _squash(cell).strip('-—–/') == ''


def _same_line(left, right):
    """同一行页眉在不同页可能有个别字认错；编号、日期不同的不算同一行（表 1、表 2 是两个表）。"""
    if left == right:
        return True
    return (min(len(left), len(right)) >= 8 and NUMERAL.findall(left) == NUMERAL.findall(right)
            and _alike(left, right, .9))


def _alike(left, right, least):
    matcher = SequenceMatcher(None, left, right, autojunk=False)
    return matcher.real_quick_ratio() >= least and matcher.quick_ratio() >= least and matcher.ratio() >= least


def _between(lines):
    """两表之间的文字去掉页码、印章和“续表”字样。→ (剩下的行, 有没有“续表”字样)"""
    rest, marked = [], False
    for line in map(_squash, lines):
        if SEAL.match(line) or PAGE_NO.fullmatch(line):
            continue
        if CONTINUED.fullmatch(line):
            marked = True
            continue
        name = SUFFIX.sub('', line)
        marked = marked or name != line
        rest.append(name)
    return rest, marked


def _furniture(lines, neighbour, pages):
    """每一行都是页眉页脚：在相邻那页也有，或在至少 3 页且三分之一以上的页里有。

    后一条照顾首页没有页眉的材料；不能只要求“别的页也有”，合并报表与母公司报表的标题就会各出现一次。"""
    for line in lines:
        if any(_same_line(line, other) for other in neighbour):
            continue
        count = sum(any(_same_line(line, other) for other in page) for page in pages)
        if count < 3 or count * 3 < len(pages):
            return False
    return True


def _same_row(left, right):
    left, right = [_squash(c) for c in left], [_squash(c) for c in right]
    return left == right or (any(left) and [bool(c) for c in left] == [bool(c) for c in right]
                             and [NUMERAL.findall(c) for c in left] == [NUMERAL.findall(c) for c in right]
                             and _alike('|'.join(left), '|'.join(right), .92))


def _repeated_head(upper, lower):
    """下页重复了上页表头的行数；没有重复为 0。表头有多行时须全部重复。"""
    size = max(1, upper['head'])
    if len(lower['rows']) < size:
        return 0
    return size if all(_same_row(a, b) for a, b in zip(upper['rows'][:size], lower['rows'][:size])) else 0


def _reprinted(upper, lower, size):
    """Word 的“重复标题行”有时设到了数据行：下页表头后又印一遍表开头的几行数据。→ 这样的行数。"""
    count = 0
    for old, new in zip(upper['rows'][size:], lower['rows'][size:]):
        row = [_squash(c) for c in new]
        if row != [_squash(c) for c in old] or sum(map(bool, row)) < 2 or not any(map(_value, new)):
            break
        count += 1
    return count


def _fits(upper, lower, marked):
    """下页没有表头时，第一行能不能接在上页各列下面。"""
    if not upper['head']:
        return False            # 上页自己也没有表头（键值表等），无从核对
    body, first = upper['rows'][upper['head']:], lower['rows'][0]
    matched = 0
    for column, cell in enumerate(first):
        if _blank(cell):
            continue
        known = [row[column] for row in body if not _blank(row[column])]
        values = sum(_value(k) for k in known)
        if _value(cell):
            if len(known) > 1 and not values:
                return False    # 上页整列是文字，这里却是数
            if values and all('.' in k for k in known if _value(k)) and '.' not in cell and _squash(cell) != '0':
                return False    # 上页整列是带小数的金额，这里是编号之类的整数
            matched += 1
        elif len(known) > 1 and values == len(known) and column:
            return False        # 上页整列是数，这里却是文字：多半是另一个表的表头
    return bool(matched) or marked


def _joins(upper, lower, tail, head, pages, index):
    """upper、lower 为相邻两页的末表和首表；tail、head 为其间的文字；index 为上页序号。→ 应去掉的重复表头行数，不能接为 None。"""
    if len(upper['rows'][0]) != len(lower['rows'][0]):
        return None
    last = next((_squash(c) for c in upper['rows'][-1] if c.strip()), '')
    if len(upper['rows']) > max(1, upper['head']) and TOTAL.fullmatch(last):
        return None             # 已经合计，表到此为止
    (tail, ended), (head, begun) = _between(tail), _between(head)
    if not _furniture(tail, pages[index + 1], pages) or not _furniture(head, pages[index], pages):
        return None
    size = _repeated_head(upper, lower)
    return size if size or _fits(upper, lower, ended or begun) else None


def join(pages):
    """pages 每项 no（页码）、complete（已完整识别）、tables、outside。

    table 含 rows、merges、title、head（表头行数）、at（表前有几行表外文字）。→ 每个表 {page, number, count, table, sources}；
    sources 为各行所在页码，接上的表 number、count 按起始页计；reprinted 为去掉的重印数据行数；
    partial 表示可能是上一页某个表的后半截，但没能接上。"""
    lines = [_between(p['outside'])[0] for p in pages]
    result, latest = [], None
    for index, page in enumerate(pages):
        opened = None
        for number, table in enumerate(page['tables'], 1):
            before, partial = pages[index - 1] if index else None, False
            if number == 1 and latest and before['no'] + 1 == page['no'] and before['complete'] and page['complete']:
                target = latest['table']
                size = _joins(target, table, before['outside'][before['tables'][-1]['at']:], page['outside'][:table['at']],
                              lines, index - 1)
                if size is not None:
                    again = _reprinted(target, table, size) if size else 0
                    latest['reprinted'] += again
                    size += again
                    shift = len(target['rows']) - size
                    target['rows'] += table['rows'][size:]
                    target['merges'] += [(r0 + shift, c0, r1 + shift, c1) for r0, c0, r1, c1 in table['merges'] if r0 >= size]
                    latest['sources'] += [page['no']] * (len(table['rows']) - size)
                    opened = latest
                    continue
            if number == 1 and _furniture(_between(page['outside'][:table['at']])[0], lines[index - 1] if index else [], lines):
                # 前面没有自己的标题：上一页以表格结束，或上一页缺失、没识别完整时，这里可能不是表的开头。
                partial = not (index and before['no'] + 1 == page['no'] and before['complete']) and page['no'] > 1 or bool(
                    latest and _furniture(_between(before['outside'][before['tables'][-1]['at']:])[0], lines[index], lines))
            opened = dict(page=page['no'], reprinted=0, partial=partial, number=number, count=len(page['tables']), sources=[page['no']] * len(table['rows']),
                          table=dict(table, rows=list(table['rows']), merges=list(table['merges'])))
            result.append(opened)
        latest = opened
    return result
