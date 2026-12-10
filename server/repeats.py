"""模型重复循环的压缩（契约修订 25）。

识别模型偶尔陷入循环，把同一行或同一小段字反复输出数百次（实测：背面透字的空白页、密集表格页）。
这里把明显的循环压回一份，并返回是否压缩过，调用方据此把页标为「可能截断」提醒核对。

- 行：连续出现 5 次以上的同一行或同一组行（每组至多 20 行，空行不计）只保留第一组。
  只含符号、没有文字或数字的行（如表格空行、分隔线）不处理。
- 行内：1–10 个字符的片段连续重复 10 次以上时只保留一次。片段须含文字（汉字或字母）；
  纯数字片段要连续重复 30 次以上才处理，避免误伤长串的 0；下划线、点、横线等填空线不处理。
"""
import re

MIN_LINE_REPEATS = 5
# 实测：第 23 号材料第 8 页一段 15 行的「机构投诉」循环 30 次（2026-12-06），组长上限由 8 提到 20。
MAX_GROUP = 20
WORD = re.compile(r'[^\W_]')
LETTER = re.compile(r'[^\W\d_]')
INLINE = re.compile(r'(.{1,10}?)\1{9,}')


def _inline(line):
    hit = False

    def shorten(match):
        nonlocal hit
        unit = match.group(1)
        count = len(match.group(0)) // len(unit)
        if LETTER.search(unit) or (unit.strip().isdigit() and count >= 30):
            hit = True
            return unit
        return match.group(0)
    return INLINE.sub(shorten, line), hit


def collapse_repeats(text):
    """返回 (压缩后文本, 是否压缩过)。"""
    if not text:
        return text, False
    lines = text.split('\n')
    index = [i for i, line in enumerate(lines) if line.strip()]
    keys = [lines[i].strip() for i in index]
    drop, hit, position = set(), False, 0
    while position < len(keys):
        found = None
        for size in range(1, MAX_GROUP + 1):
            if position + size * MIN_LINE_REPEATS > len(keys):
                break
            unit = keys[position:position + size]
            if not any(WORD.search(line) for line in unit):
                continue
            count = 1
            while keys[position + count * size:position + (count + 1) * size] == unit:
                count += 1
            if count >= MIN_LINE_REPEATS:
                found = (size, count)
                break
        if found:
            size, count = found
            drop.update(index[j] for j in range(position + size, position + size * count))
            hit, position = True, position + size * count
        else:
            position += 1
    kept = []
    for i, line in enumerate(lines):
        if i in drop:
            continue
        line, changed = _inline(line)
        hit = hit or changed
        kept.append(line)
    result = '\n'.join(kept)
    if drop:
        result = re.sub(r'\n{3,}', '\n\n', result)
    return result, hit
