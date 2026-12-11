"""Conservative formatting cleanup for model OCR output."""
import re
from typing import List


def _cells(line: str) -> List[str]:
    cells = line.strip().split('|')
    if not cells[0].strip():
        cells.pop(0)
    if cells and not cells[-1].strip():
        cells.pop()
    return [cell.strip() for cell in cells]


def _repair_tables(lines: List[str]) -> List[str]:
    result = []
    columns, blanks = 0, 0
    fence = None
    for line in lines:
        marker = re.match(r'^\s*(`{3,}|~{3,})', line)
        if fence:
            result.append(line)
            if re.fullmatch(r'\s*' + re.escape(fence[0]) + '{' + str(len(fence)) + r',}\s*', line):
                fence = None
            continue
        if marker:
            fence = marker.group(1)
            columns, blanks = 0, 0
            result.append(line)
            continue
        if not line.strip():
            blanks += 1
            if blanks > 1:
                columns = 0
            result.append(line)
            continue
        cells = _cells(line) if '|' in line else []
        if (cells and result and '|' in result[-1] and
                len(cells) == len(_cells(result[-1])) and
                all(re.fullmatch(r':?-{3,}:?', cell) for cell in cells)):
            columns = len(cells)
        elif columns and len(cells) == columns:
            if blanks:
                del result[-blanks:]
            # Keep existing valid rows byte-for-byte except trailing whitespace.
            if blanks or not (line.strip().startswith('|') and line.endswith('|')):
                line = '| ' + ' | '.join(cells) + ' |'
        else:
            columns = 0
        blanks = 0
        result.append(line)
    return result


# 模型会把二维码、条码的黑白格抄成一串方框或色块字符（☐□■█▀ 等），这串字符不含信息。
# 连续 6 个以上（中间可隔空格）换成「（二维码）」，与「（印章）」写法一致；零散的勾选框「☐ 是 ☐ 否」不受影响。
_GLYPH = '[▀-▟■-▯◻-◾☐-☒⬛⬜]'
_CODE_RUN = re.compile(_GLYPH + '(?: ?' + _GLYPH + '){5,}')
CODE_MARK = '（二维码）'


def _mark_codes(lines: List[str]) -> List[str]:
    result = []
    for line in lines:
        line = _CODE_RUN.sub(CODE_MARK, line)
        # 二维码常被抄成多行方框，合成一个标注。
        if line.strip() == CODE_MARK and result and result[-1].strip() == CODE_MARK:
            continue
        result.append(line)
    return result


def mark_codes(text: str) -> str:
    """只做二维码标注，不动其他格式；给不经过 tidy 的复杂版面区块用。"""
    return '\n'.join(_mark_codes(text.split('\n')))


def tidy(text: str) -> str:
    """Return OCR text with formatting repaired without rewriting its content."""
    lines = [line.rstrip() for line in text.strip().split('\n')]
    if (len(lines) >= 2 and lines[0] in ('```markdown', '```md', '```text', '```')
            and lines[-1] == '```' and
            not any(re.match(r'^\s*`{3,}', line) for line in lines[1:-1])):
        lines = lines[1:-1]
    first = next((index for index, line in enumerate(lines) if line.strip()), None)
    if first is not None:
        intro = lines[first].strip()
        # 只删模型自述的引导语；「具体要求如下：」这类正文首行必须保留，所以要求同时提到识别或图片。
        if (len(intro) <= 30 and intro.endswith(('：', ':')) and
                any(word in intro for word in ('以下是', '如下', '识别结果')) and
                any(word in intro for word in ('识别', '图片', '图中', '图像', '提取'))):
            del lines[first]
    return re.sub(r'\n{3,}', '\n\n', '\n'.join(_repair_tables(_mark_codes(lines)))).strip()


def join_strips(texts: List[str]) -> str:
    """Join ordered OCR strips, preserving continuation rows of Markdown tables."""
    result = []
    for text in texts:
        lines = tidy(text).splitlines()
        if not lines:
            continue
        tail = len(result)
        while tail and '|' in result[tail - 1]:
            tail -= 1
        table = result[tail:]
        separator = next((i for i, line in enumerate(table) if i > 0 and
                          all(re.fullmatch(r':?-{3,}:?', cell) for cell in _cells(line))), None)
        columns = len(_cells(table[separator])) if separator is not None else 0
        # Only a confirmed trailing table can consume a leading continuation.
        if (columns and '|' in lines[0] and len(_cells(lines[0])) == columns and
                all(len(_cells(line)) == columns for line in table)):
            if (len(lines) > 1 and '|' in lines[1] and len(_cells(lines[1])) == columns and
                    all(re.fullmatch(r':?-{3,}:?', cell) for cell in _cells(lines[1]))):
                if _cells(lines[0]) == _cells(table[separator - 1]):
                    lines = lines[2:]
                else:
                    lines = [lines[0]] + lines[2:]
        elif result:
            result.append('')
        result.extend(lines)
    return tidy('\n'.join(result))
