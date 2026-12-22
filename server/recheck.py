"""契约修订 30：财务报表勾稽不符时的局部复核。

对不符等式涉及的项目：复核模型先在转正整页图上定位各项目所在行，再把每行上下留足余量裁成条带、放大，
让复核模型只读该项目那一行。重读值与原值不同的，取能让全部不符等式变为相符、且不引入新不符的最少改动写回；
找不到这样的改动时不改正文，由核验提示交人工判断（例如原件印刷残缺，重读与原读一致）。
"""
import itertools
import json
import re
import time
from decimal import Decimal

from . import checks, pdf_render

MAX_ITEMS = 6
GROUND_PROMPT = ('在图中找出下列项目名称所在的表格行，返回 JSON 数组，每项形如 {{"item":项目名,"bbox_2d":[x1,y1,x2,y2]}}，'
                 'bbox 覆盖该行从项目名到最右侧金额的整行，坐标按 0–1000 相对图片宽高。项目：{items}。只输出 JSON。')
ROW_PROMPT = ('在图中表格里找到项目“{item}”所在的那一行，只输出这一行：项目|行次|{first}|{second}。'
              '金额照原样抄写，空白写“-”。找不到输出“无”。')


def targets(text):
    """不符等式涉及的项目（按等式顺序去重，最多 MAX_ITEMS 个）和单页评分。"""
    score = checks.financial_score(text, details=True)
    names = []
    for failure in score['failures']:
        for name in failure['names']:
            if name not in names:
                names.append(name)
    return names[:MAX_ITEMS], score


def _boxes(reply, names):
    match = re.search(r'\[.*\]', reply or '', re.S)
    if not match:
        return {}
    try:
        items = json.loads(match.group(0))
    except ValueError:
        return {}
    found = {}
    for item in items if isinstance(items, list) else []:
        box = item.get('bbox_2d') if isinstance(item, dict) else None
        if (not isinstance(box, list) or len(box) != 4 or
                not all(type(v) in (int, float) and 0 <= v <= 1000 for v in box) or box[2] <= box[0] or box[3] <= box[1]):
            continue
        name = checks.normalize_name(str(item.get('item', '')))
        if name in names and name not in found:
            found[name] = [v / 1000.0 for v in box]
    return found


def parse_row(reply, name):
    """复核模型返回的一行 → (行次, [期末, 期初])；项目名对不上或读不出金额时返回 None。"""
    for line in (reply or '').splitlines():
        cells = [cell.strip() for cell in line.strip().strip('|').split('|')]
        if len(cells) < 3 or checks.normalize_name(cells[0]) != name:
            continue
        row, values = None, []
        for cell in cells[1:]:
            if row is None and not values and re.fullmatch(r'\d{1,3}', cell):
                row = int(cell)
            elif cell in ('-', '—', ''):
                values.append(Decimal(0) if cell else None)
            elif checks.VALUE.fullmatch(cell):
                values.append(Decimal(cell.replace(',', '')))
            else:
                values.append(None)
        if any(value is not None for value in values[:2]):
            return row, values[:2]
    return None


def _apply(text, regions, changes):
    """按 changes 改金额，同步平移原件定位的字符偏移；任一处找不到返回 None。"""
    regions = [dict(region) for region in regions] if regions else regions
    for name, col, value, row in changes:
        result = checks.replace_value(text, name, col, value, row)
        if result is None:
            return None
        text, start, old, new = result
        delta = new - old
        for region in regions or ():
            if region['start'] >= start + old:
                region['start'] += delta
            if region['end'] >= start + old:
                region['end'] += delta
            elif region['end'] > start:
                region['end'] = max(region['start'], region['end'] + delta)
    return text, regions


def run(text, regions, raw, angle, call):
    """call(prompt, jpeg, max_tokens) → 模型回复文本，出错抛 ServiceError。
    返回 (正文, 定位, 记录)；记录 result 为 corrected、unresolved（重读后仍无法消除不符）、
    unchanged（重读与原读一致）或 failed（无法定位或调用失败）。"""
    started = time.monotonic()
    names, score = targets(text)
    record = dict(items=names, failed_rules=score['failed'], reads=[], applied=[])

    def done(result, reason, text=text, regions=regions):
        record.update(result=result, reason=reason, ms=int((time.monotonic() - started) * 1000))
        return text, regions, record

    page = pdf_render.upright_jpeg(raw, angle)
    if not names or page is None:
        return done('failed', '缺少图像处理组件或图片无法处理' if names else '没有需要复核的项目')
    labels = checks.periods(checks.visible(text))
    columns = dict(first='本期金额', second='上期金额') if labels == checks.PERIODS else dict(first=labels[0], second=labels[1])
    reply = call(GROUND_PROMPT.format(items='、'.join(names)), page[0], 1024)
    boxes = _boxes(reply, names)
    record['located'] = len(boxes)
    if not boxes:
        return done('failed', '复核模型未能定位项目')
    current = {entry['name']: entry for entry in reversed(list(checks.financial_rows(text)))}
    candidates = []
    for name in names:
        if name not in boxes:
            record['reads'].append(dict(item=name, error='未定位'))
            continue
        image = pdf_render.band_jpeg(raw, angle, boxes[name])
        parsed = parse_row(call(ROW_PROMPT.format(item=name, **columns), image, 256), name) if image else None
        if parsed is None:
            record['reads'].append(dict(item=name, error='未读出'))
            continue
        row, values = parsed
        record['reads'].append(dict(item=name, row=row, values=[None if v is None else str(v) for v in values]))
        old = current.get(name, {}).get('values', [])
        for col, value in enumerate(values):
            if value is not None and col < len(old) and old[col] is not None and old[col] != value:
                candidates.append((name, col, value, row))
    if not candidates:
        return done('unchanged', '重读结果与原识别一致，可能是原件印刷或扫描缺损，请人工核对')
    # 取最少改动：能让本页勾稽全部相符，且可执行等式不减少。
    for size in range(1, len(candidates) + 1):
        for changes in itertools.combinations(candidates, size):
            applied = _apply(text, regions, changes)
            if applied is None:
                continue
            after = checks.financial_score(applied[0])
            if after['failed'] == 0 and after['executed'] >= score['executed']:
                record['applied'] = [dict(item=name, col=col, period=labels[col], before=str(current[name]['values'][col]),
                                          after=str(value)) for name, col, value, _ in changes]
                return done('corrected', '按复核重读修正 {} 处金额后本页勾稽全部相符'.format(size), *applied)
    return done('unresolved', '重读值无法使勾稽相符，保留原识别结果，请人工核对')
