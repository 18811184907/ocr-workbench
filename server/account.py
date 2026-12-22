"""契约修订 45：银行流水账户信息提取。

只读每页交易明细之前的页眉：户名、账号、开户行、币种、起止日期，以及标题或印章里的银行名称。逐页读取后取
多数页一致的写法，与之不同的页给出提示。对方账号、对方户名不算。只读，不改正文，读不到的留空。
"""
import datetime
import re
from collections import Counter

from . import ledger

FIELDS = ('name', 'number', 'bank', 'issuer', 'currency', 'start', 'end')
OTHER = r'(?:对方|对手|交易对手|收款|付款|出票|收付|关联|原)[\u4e00-\u9fff]{0,4}?'
LABELS = (
    ('other', OTHER + r'(?:账号|帐号|卡号|户名|账户名称|名称|开户行|开户银行|行名)'),
    ('number', r'(?:客户|本方|银行|查询|借记卡|存折|对公|结算|活期)?(?:账/?卡号|[账帐]号(?:/卡号)?|卡号(?:/[账帐]号)?|[账帐]户(?:号码|[账帐]号|号))'),
    ('name', r'户名|[账帐]户名称?|(?:客户|单位|存款人)(?:名称|姓名)|持卡人(?:姓名)?|姓名'),
    ('bank', r'开户(?:银行|行|机构|网点|支行)(?:名称)?'),
    ('currency', r'币种|币别|货币'),
    ('start', r'(?:起始|开始)日期?'),
    ('end', r'(?:截止|终止|结束)日期?'),
    ('period', r'起止(?:日期|时间)|(?:查询|交易|对账|账单)(?:日期|时间)?(?:期间|时段|区间|范围|周期|起止日期?)|查询日期'),
)
LABEL = re.compile('|'.join('(?P<{}>{})'.format(*item) for item in LABELS))
BOUNDARY = re.compile(r'(?:^|(?<=[\s　]))[\u4e00-\u9fffA-Za-z/()（）]{1,12}[ 　]*[:：]')
ACCOUNT = re.compile(r'[\d*xX＊][\d*xX＊ \-]{5,38}[\d*xX＊]')
SPACED = re.compile(r'户[ 　]+名|[账帐][ 　]+号|币[ 　]+种|卡[ 　]+号')      # 为对齐而拉开的标签
BOLD = re.compile(r'(?<![^\s|>：:])\*\*(?=\S)([^*|\n]+)(?<=\S)\*\*')
DAY = r'(\d{4})[-/.年]?(\d{1,2})[-/.月]?(\d{1,2})日?'
PERIOD = re.compile(r'(?<!\d)' + DAY + r'\s*(?:-|—|–|~|～|－|至|到)+\s*' + DAY + r'(?!\d)')
CURRENCY = re.compile(r'人民币|美元|欧元|港币|港元|日元|英镑|澳元|加元|新加坡元|瑞士法郎|CNY|RMB|USD|EUR|HKD|JPY|GBP|AUD|CAD|SGD|CHF')
SAME = {'CNY': '人民币', 'RMB': '人民币', 'USD': '美元', 'EUR': '欧元', 'HKD': '港币', '港元': '港币', 'JPY': '日元', 'GBP': '英镑',
        'AUD': '澳元', 'CAD': '加元', 'SGD': '新加坡元', 'CHF': '瑞士法郎'}
BANK = re.compile(r'[\u4e00-\u9fff]{2,12}?(?:银行|信用社|信用合作联社)(?:股份有限公司|有限责任公司)?')
TITLES = {'name': '户名', 'number': '账号', 'currency': '币种', 'period': '起止日期'}


def _day(parts):
    try:
        return datetime.date(*(int(v) for v in parts)).isoformat()
    except ValueError:
        return None


def _number(text):
    match = ACCOUNT.match(text)
    if not match:
        return None
    value = re.sub(r'[ \-]', '', match.group()).replace('＊', '*').replace('x', '*').replace('X', '*')
    return value if 8 <= len(value) <= 32 and sum(c.isdigit() for c in value) >= 4 else None


def _name(text):
    text = re.split(r'\s{2,}|[|:：]|[（(]印章', text)[0]
    text = re.sub(r'(?<=[\u4e00-\u9fff]) +(?=[\u4e00-\u9fff])', '', text.replace('＊', '*').strip(' _　,，;；'))
    if re.fullmatch(r'[（(].*[)）]', text) or re.search(r'_{3}|(?:日期|时间|币种|序号|账号|户名)$', text):
        return None
    return text if 2 <= len(text) <= 60 and re.search(r'[\u4e00-\u9fffA-Za-z]', text) else None


def _value(field, text):
    """标签后面的文字 → 该项的值；不像的返回 None。"""
    text = text.strip()
    if field == 'number':
        return _number(text)
    if field in ('name', 'bank'):
        return _name(text)
    if field == 'currency':
        match = CURRENCY.match(text)
        return SAME.get(match.group(), match.group()) if match else None
    if field == 'period':
        match = PERIOD.match(text)
        return _period(match) if match else None
    match = re.match(DAY + r'(?!\d)', text)
    return _day(match.groups()) if match else None


def _period(match):
    start, end = _day(match.groups()[:3]), _day(match.groups()[3:])
    return (start, end) if start and end and start <= end else None


def _labels(text):
    """一段文字里的标签 → [(含义, 起, 止, 有无冒号)]。前面还粘着别的字、又不是上一项的值的不算。"""
    found, ready = [], 0
    for match in LABEL.finditer(text):
        colon = re.match(r'[ 　]*[:：]', text[match.end():])
        before = re.search(r'[\u4e00-\u9fff]*$', text[ready:match.start()]).group()
        glued = bool(before) and not (found and text[ready:match.start()].strip() == before)
        spaced = colon or match.end() == len(text) or re.match(r'[\s　\d]', text[match.end():])
        if glued or not spaced or before and not colon:
            continue
        ready = match.end() + (colon.end() if colon else 0)
        found.append((match.lastgroup, match.start(), ready))
    return found


def _head(text):
    """交易明细之前的各行（最多 40 行）。"""
    text = BOLD.sub(r'\1', text).replace('*', '＊')      # 星号是遮盖，不能当成加粗标记去掉
    for line in ledger.prepare(text).splitlines()[:40]:
        line = SPACED.sub(lambda m: re.sub(r'\s', '', m.group()), line)
        cells = ledger._cells(line)
        if not cells or re.fullmatch(r'[\s|:\-]*', line):
            continue
        if ledger._header(cells) or ledger._stamp(cells[0]) and not re.fullmatch(r'\d{14}', line.strip()) or re.match(r'\W*(?:交易|记账)(?:日期|时间)\W*$', cells[0]):
            return
        yield re.sub(r'^\s*#+\s*', '', line).strip()


def _read(text):
    """一页 → {含义: 值}，同一项以先出现的为准。"""
    found, waiting, titles, plain = {}, None, None, []

    def put(field, value):
        if value and field != 'other':
            found.setdefault(field, value)

    for line in _head(text):
        cells = [c.strip() for c in ledger._cells(line)] if '|' in line else [line]
        kinds = [_only_label(c) for c in cells]
        if waiting and not any(_labels(c) for c in cells):      # 标签单独一行，值在下一行
            if not re.search(r'[:：]|印章|专用章', line) and (waiting == 'bank' or not BANK.search(line)):
                put(waiting, _value(waiting, line))
        waiting = kinds[0] if len(cells) == 1 else None
        if titles and len(cells) > 1 and not any(kinds):      # 上一行全是列名，这一行是对应的值
            for field, cell in zip(titles, cells):
                if field:
                    put(field, _value(field, cell))
        titles = kinds if len(cells) > 1 and sum(map(bool, kinds)) > 1 and \
            not any(c and not k and re.search(r'\d', c) for c, k in zip(cells, kinds)) else None
        labelled = False
        for index, cell in enumerate(cells):
            labels = _labels(cell)
            labelled = labelled or bool(labels)
            if kinds[index]:
                following = next((c for c in cells[index + 1:] if c), '')
                if following and not _labels(following):
                    put(kinds[index], _value(kinds[index], following))
                continue
            for (field, _, start), stop in zip(labels, [item[1] for item in labels[1:]] + [len(cell)]):
                part = cell[start:stop]
                edge = BOUNDARY.search(part, 1)
                put(field, _value(field, part[:edge.start()] if edge else part))
        if not labelled:
            plain.append(line)
    if 'period' not in found and found.get('start') and found.get('end', '') >= found['start']:
        found['period'] = (found['start'], found['end'])
    for line in plain:
        period, bank = PERIOD.search(line), BANK.search(re.sub(r'^\W*印章\W*', '', line))
        if period:
            put('period', _period(period))
        if bank and len(line) <= 60:
            put('issuer', bank.group())
    return found


def _only_label(cell):
    """整格只有一个标签时 → 其含义。"""
    match = LABEL.fullmatch(re.sub(r'[ 　]*[:：]?[ 　]*$', '', cell))
    return match.lastgroup if match else None


def same_number(a, b):
    """账号相同；一方有星号遮盖时，位数和未遮盖的数字须一致。"""
    return bool(a and b) and len(a) == len(b) and all(x == y or '*' in (x, y) for x, y in zip(a, b))


def _alike(field, a, b):
    return same_number(a, b) if field == 'number' else a == b


def _listed(numbers):
    return '、'.join(str(n) for n in numbers[:5]) + ('等 {} '.format(len(numbers)) if len(numbers) > 5 else ' ')


def extract(pages):
    """pages 按页码升序，每项含 page_no、text → dict(FIELDS 各项, notes=[dict(page, message)])。"""
    read = [(page['page_no'], _read(page.get('text') or '')) for page in pages]
    result, notes = {}, []
    for field in ('name', 'number', 'bank', 'issuer', 'currency', 'period'):
        seen = [(no, found[field]) for no, found in read if found.get(field)]
        counts = Counter(value for _, value in seen)
        # 并列时取先出现的；遮盖了几位的账号不如完整的。
        order = {value: i for i, value in reversed(list(enumerate(v for _, v in seen)))}
        best = min(counts, key=lambda v: (-counts[v], '*' in v, order[v])) if counts else None
        if field == 'number' and best and '*' in best:
            best = next((v for v in counts if '*' not in v and same_number(v, best)), best)
        if field == 'period' and best and counts[best] * 2 <= len(seen) and len(counts) > 1:
            # 每页（每月）各有起止日期的，合起来算。
            result[field] = (min(v[0] for v in counts), max(v[1] for v in counts))
            continue
        result[field] = best
        others = {}
        for no, value in seen:
            if field in TITLES and not _alike(field, value, best):
                others.setdefault(value, []).append(no)
        for value, numbers in others.items():
            text = ' 至 '.join(value) if field == 'period' else value
            notes.append(dict(page=numbers[0], message='第 {}页{}为“{}”，与多数页不同，可能识别有误或含多个账户'.format(
                _listed(numbers), TITLES[field], text)))
    start, end = result.pop('period') or ('', '')
    result.update(start=start, end=end)
    return dict({field: result.get(field) or '' for field in FIELDS}, notes=sorted(notes, key=lambda n: n['page']))
