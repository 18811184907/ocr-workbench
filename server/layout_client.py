"""契约修订 23：PaddleOCR-VL 产线 /layout-parsing 的请求与结果转换。

产线返回每个区块的像素坐标和内容。这里把它们转换成与模型 grounding 输出相同的带标签文本
（<|ref|>标签<|/ref|><|det|>[[x0,y0,x1,y1]]<|/det|> 后跟内容，坐标按 0–999 归一化），
交给已有的 grounding.render 统一整理文字、计算字符偏移和精确定位框。
"""
import html
import math
import re
from html.parser import HTMLParser

# 页码和页眉页脚里的装饰图不计入正文，与产线自带 Markdown 的默认处理一致。
SKIP_LABELS = {'number', 'header_image', 'footer_image'}
TITLE_LEVELS = {'doc_title': '# ', 'paragraph_title': '## '}
FORMULA_LABELS = {'formula', 'display_formula'}


def request_body(data):
    """页图 data URL → 产线请求体。关闭方向矫正与去弯曲，使返回坐标与原页图一致。"""
    encoded = data['image'].split(';base64,', 1)[1]
    return {'file': encoded, 'fileType': 1, 'useDocOrientationClassify': False, 'useDocUnwarping': False,
            'useLayoutDetection': True, 'prettifyMarkdown': True, 'returnMarkdownImages': False,
            'visualize': False}


class _Table(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows, self.row, self.cell, self.spans = [], None, None, None

    def handle_starttag(self, tag, attrs):
        if tag == 'tr':
            self.row = []
        elif tag in ('td', 'th') and self.row is not None:
            values = dict(attrs)

            def span(name):
                try:
                    return max(1, min(50, int(values.get(name) or 1)))
                except ValueError:
                    return 1
            self.cell, self.spans = [], (span('rowspan'), span('colspan'))
        elif tag == 'br' and self.cell is not None:
            self.cell.append(' ')

    def handle_endtag(self, tag):
        if tag in ('td', 'th') and self.cell is not None and self.row is not None:
            self.row.append((' '.join(''.join(self.cell).split()), self.spans))
            self.cell = None
        elif tag == 'tr' and self.row is not None:
            self.rows.append(self.row)
            self.row = None

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)


def _clean_html(rows):
    """含合并单元格的表格保留为精简 HTML：只留文字和 rowspan/colspan，便于界面按原件合并显示。"""
    def cell(text, spans):
        attrs = ''.join(' {}="{}"'.format(name, value) for name, value in zip(('rowspan', 'colspan'), spans)
                        if value > 1)
        return '<td{}>{}</td>'.format(attrs, html.escape(text, quote=False))
    return '<table>' + ''.join('<tr>' + ''.join(cell(t, s) for t, s in row) + '</tr>' for row in rows if row)         + '</table>'


def html_table(content):
    """HTML 表格 → Markdown 表格；含合并单元格时保留精简 HTML（Markdown 无法表达合并）。解析不出时返回 None。"""
    parser = _Table()
    try:
        parser.feed(content)
        parser.close()
    except Exception:
        return None
    if not any(row for row in parser.rows):
        return None
    if any(spans != (1, 1) for row in parser.rows for _, spans in row):
        return _clean_html(parser.rows)
    grid, pending = [], {}
    for row in parser.rows:
        cells, column = [], 0
        for text, (rowspan, colspan) in row:
            while column in pending:
                cells.append(pending[column][0])
                pending[column][1] -= 1
                if not pending[column][1]:
                    del pending[column]
                column += 1
            for _ in range(colspan):
                cells.append(text)
                if rowspan > 1:
                    pending[column] = [text, rowspan - 1]
                column += 1
        while column in pending:
            cells.append(pending[column][0])
            pending[column][1] -= 1
            if not pending[column][1]:
                del pending[column]
            column += 1
        grid.append(cells)
    grid = [row for row in grid if row]
    if not grid:
        return None
    width = max(len(row) for row in grid)

    def line(row):
        row = row + [''] * (width - len(row))
        return '| ' + ' | '.join(cell.replace('|', '\\|') for cell in row) + ' |'
    return '\n'.join([line(grid[0]), '| ' + ' | '.join(['---'] * width) + ' |'] + [line(row) for row in grid[1:]])


INLINE_MATH = re.compile(r'\$\s*([^$\n]{1,40}?)\s*\$')
SUPERSCRIPT = str.maketrans('0123456789+-', '⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻')
SIMPLE_SYMBOLS = re.compile(r'[0-9*+\-×·%°.,]{1,4}')


def plain_inline_math(text):
    """把正文、表格里被误当公式的单个符号还原为普通字符，如 `$ ^{{*}} $` → `*`、`$ ^{2} $` → `²`。
    只处理去掉上下标记号后剩 1–4 个数字或常见符号的短公式；其余公式原样保留。"""
    def plain(match):
        inner = match.group(1).replace('\\circ', '°').replace('\\%', '%')
        if '\\' in inner:
            return match.group(0)
        value = re.sub(r'[\s{}^_]', '', inner)
        if not SIMPLE_SYMBOLS.fullmatch(value):
            return match.group(0)
        return value.translate(SUPERSCRIPT) if '^' in inner and value.isdigit() else value
    return INLINE_MATH.sub(plain, text)


def _block_text(label, content):
    content = content.strip()
    if not content:
        return ''
    if label not in FORMULA_LABELS:
        content = plain_inline_math(content)
    if '<table' in content.lower():
        return html_table(content) or content
    if label in TITLE_LEVELS and not content.startswith('#'):
        return TITLE_LEVELS[label] + content
    if label in FORMULA_LABELS and not content.startswith('$'):
        return '$$\n' + content + '\n$$'
    return content


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _box(bbox):
    if isinstance(bbox, list) and len(bbox) == 4 and all(_number(n) for n in bbox):
        return list(bbox)
    return None


def _det(bbox, width, height):
    if (not isinstance(bbox, list) or len(bbox) != 4 or not all(_number(n) for n in bbox)
            or not _number(width) or not _number(height) or width <= 0 or height <= 0):
        return '[]'
    x0, y0, x1, y1 = (int(round(max(0.0, min(1.0, v / size)) * 999))
                      for v, size in zip(bbox, (width, height, width, height)))
    return '[[{},{},{},{}]]'.format(x0, y0, x1, y1)


def to_grounded(result):
    """产线返回的 result → 带坐标标签的文本。缺区块列表时退回产线 Markdown（无坐标）。"""
    pages = result.get('layoutParsingResults') if isinstance(result, dict) else None
    if not isinstance(pages, list) or not pages or not isinstance(pages[0], dict):
        raise ValueError('layoutParsingResults missing')
    page = pages[0]
    pruned = page.get('prunedResult') if isinstance(page.get('prunedResult'), dict) else {}
    blocks = pruned.get('parsing_res_list')
    if isinstance(blocks, list) and blocks and all(isinstance(b, dict) for b in blocks):
        # 实测（PaddleOCR-VL 服务，2026-12-03）：列表本身已按阅读顺序排列；表格等区块的
        # block_order 为 None，按它排序会把表格挪到页尾，所以保持列表原顺序。
        # 双栏正文会被并进同组（group_id 相同）的第一块，其余块内容为空：把空块的框并入该块。
        entries, groups = [], {}
        for block in blocks:
            label = block.get('block_label') if isinstance(block.get('block_label'), str) else 'text'
            content = block.get('block_content')
            if label in SKIP_LABELS or not isinstance(content, str):
                continue
            box = _box(block.get('block_bbox'))
            group = block.get('group_id')
            owner = groups.get(group) if _number(group) else None
            if not content.strip():
                if owner is not None and box and owner[1]:
                    owner[1] = [min(owner[1][0], box[0]), min(owner[1][1], box[1]),
                                max(owner[1][2], box[2]), max(owner[1][3], box[3])]
                continue
            entry = [label, box, _block_text(label, content)]
            entries.append(entry)
            if _number(group) and group not in groups:
                groups[group] = entry
        parts = []
        for label, box, text in entries:
            # 标签名只用于可读性，去掉可能干扰标签解析的字符。
            safe = ''.join(c for c in label if c.isalnum() or c == '_') or 'text'
            parts.append('<|ref|>{}<|/ref|><|det|>{}<|/det|>\n{}\n'.format(
                safe, _det(box, pruned.get('width'), pruned.get('height')), text))
        if parts:
            return '\n'.join(parts)
    markdown = page.get('markdown')
    text = markdown.get('text') if isinstance(markdown, dict) else None
    if not isinstance(text, str):
        raise ValueError('markdown text missing')
    # 整页 Markdown 里的表格是 HTML <table>，同样转成 Markdown 表格。
    return re.sub(r'<table.*?</table>', lambda m: html_table(m.group(0)) or m.group(0), text, flags=re.S | re.I)


def mock_result(name):
    """模拟模式下的固定返回，形状与产线一致，供走查和测试使用。"""
    blocks = [
        dict(block_label='doc_title', block_bbox=[75, 40, 900, 90], block_content='模拟复杂版面材料', block_order=1),
        dict(block_label='text', block_bbox=[75, 140, 900, 320], block_order=2,
             block_content='这是一段虚构的模拟正文，经版面分析后逐块识别。'),
        dict(block_label='table', block_bbox=[75, 380, 900, 650], block_order=3,
             block_content='<table><tr><td>项目</td><td>金额（元）</td></tr>'
                           '<tr><td>测试项目甲</td><td>100.00</td></tr></table>'),
        dict(block_label='number', block_bbox=[480, 960, 520, 990], block_content='1', block_order=None),
    ]
    return {'layoutParsingResults': [{'prunedResult': dict(width=1000, height=1000, parsing_res_list=blocks),
                                      'markdown': {'text': '模拟复杂版面材料：' + name}}]}
