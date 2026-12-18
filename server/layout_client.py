"""契约修订 23：PaddleOCR-VL 产线 /layout-parsing 的请求与结果转换。

产线返回每个区块的像素坐标和内容。这里把它们转换成与模型 grounding 输出相同的带标签文本
（<|ref|>标签<|/ref|><|det|>[[x0,y0,x1,y1]]<|/det|> 后跟内容，坐标按 0–999 归一化），
交给已有的 grounding.render 统一整理文字、计算字符偏移和精确定位框。
"""
import html
import math
import unicodedata
import re
from html.parser import HTMLParser

if __package__:
    from .repeats import collapse_repeats
    from .tidy import mark_codes
else:
    from repeats import collapse_repeats
    from tidy import mark_codes

# 页眉页脚里的装饰图（单位标志、装饰线）始终不计入正文。页眉、页脚、页码由管理员开关决定（2026-12-08），
# 默认保留页眉页脚、去掉页码；脚注、旁注文本始终保留。
SKIP_LABELS = {'number', 'header_image', 'footer_image'}
AUXILIARY_SWITCHES = (('layout_keep_header', 'header'), ('layout_keep_footer', 'footer'), ('layout_keep_number', 'number'))


def skip_labels(config=None):
    """按运行参数算出不计入正文的区块类别。缺参数时用默认：保留页眉页脚、去掉页码。"""
    skip = {'header_image', 'footer_image'}
    defaults = {'layout_keep_header': True, 'layout_keep_footer': True, 'layout_keep_number': False}
    for key, label in AUXILIARY_SWITCHES:
        if getattr(config, key, defaults[key]) is not True:
            skip.add(label)
    return skip
TITLE_LEVELS = {'doc_title': '# ', 'paragraph_title': '## '}
FORMULA_LABELS = {'formula', 'display_formula'}


def request_body(data, orientation=False, seal=False, image_ocr=False):
    """页图 data URL → 产线请求体。去弯曲始终关闭（会扭曲坐标）。
    方向分类由管理员开关 layout_orientation 控制（2026-12-07，横躺小图漏行）：服务端须在产线配置中
    use_doc_preprocessor: True，否则请求报 500（应用收到 500 会改用不转正识别）。默认开（2026-12-08）。
    印章识别、图片内文字识别（2026-12-07 真实材料实测）：印章压住的表格标签能认出、印章文字准确；
    嵌图里的尺寸标注能认出。两者默认开，管理员可关。"""
    encoded = data['image'].split(';base64,', 1)[1]
    return {'file': encoded, 'fileType': 1, 'useDocOrientationClassify': bool(orientation), 'useDocUnwarping': False,
            'useSealRecognition': bool(seal), 'useOcrForImageBlock': bool(image_ocr), 'useLayoutDetection': True,
            'prettifyMarkdown': True, 'returnMarkdownImages': False, 'visualize': False}


class _Table(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows, self.row, self.cell, self.spans = [], None, None, None
        self.repeated = False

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
            self.cell.append('\n')

    def handle_endtag(self, tag):
        if tag in ('td', 'th') and self.cell is not None and self.row is not None:
            # 实测（2026-12-06）：服务会在单元格里输出字面的 \n 表示换行；与 <br> 一样保留为换行。
            raw = ''.join(self.cell).replace('\\n', '\n')
            lines = [' '.join(part.split()) for part in raw.split('\n')]
            text, repeated = collapse_repeats('\n'.join(line for line in lines if line))
            self.repeated = self.repeated or repeated
            self.row.append((text, self.spans))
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
        return '<td{}>{}</td>'.format(attrs, '<br>'.join(html.escape(part, quote=False) for part in text.split('\n')))
    body = ''.join('<tr>' + ''.join(cell(t, s) for t, s in row) + '</tr>' for row in rows if row)
    return '<table>' + body + '</table>'


def html_table(content, flags=None):
    """HTML 表格 → Markdown 表格；含合并单元格时保留精简 HTML（Markdown 无法表达合并）。解析不出时返回 None。
    单元格内容出现重复循环时压缩，并在 flags（列表）里记一笔。"""
    parser = _Table()
    try:
        parser.feed(content)
        parser.close()
    except Exception:
        return None
    if parser.repeated and flags is not None:
        flags.append('repetition')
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
        return '| ' + ' | '.join(cell.replace('|', '\\|').replace('\n', ' ') for cell in row) + ' |'
    return '\n'.join([line(grid[0]), '| ' + ' | '.join(['---'] * width) + ' |'] + [line(row) for row in grid[1:]])


# 长度放到 2000 是为了整段带下划线的正文（2026-12-07 实测第 30 号材料第 37 页一段 234 字）；
# 超过 60 字的只做去壳，不做符号还原；去壳后仍有命令的原样保留，所以放宽不会误改普通公式。
# 常规识别常用 \( … \) 与 \[ … \] 作公式定界符，规则相同（2026-12-06 实测第 14 号材料）。
INLINE_MATH = re.compile(r'\$\s*([^$\n]{1,2000}?)\s*\$|\\\(\s*([^\n]{1,2000}?)\s*\\\)|\\\[\s*([^\n]{1,2000}?)\s*\\\]')
SUPERSCRIPT = str.maketrans('0123456789+-', '⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻')
SIMPLE_SYMBOLS = re.compile(r'[0-9*+\-×·%°.,]{1,4}')
# 只含数字与运算符号的短算式，如尺寸 3133×625、1400+316。
ARITHMETIC = re.compile(r'[0-9.,]+(?:[×÷±+\-*/=·][0-9.,]+)*[%°]?')
SYMBOL_COMMANDS = (('\\times', '×'), ('\\div', '÷'), ('\\pm', '±'), ('\\cdot', '·'), ('\\circ', '°'), ('\\%', '%'))
WRAPPER_COMMAND = re.compile(r'\\(?:underline|text|mathrm)\s*\{([^{}]*)\}')


def plain_inline_math(text):
    """把正文、表格里被误当公式的符号还原为普通字符：`$ ^{{*}} $` → `*`、`m$^{2}$` → `m²`、
    `$ 3133 \\times 625 $` → `3133×625`、`$ \\underline{3} $` → `3`。
    只处理去掉上下标记号后剩 1–4 个数字或常见符号，或只含数字与运算符号的算式；其余公式原样保留。"""
    def plain(match):
        source = next(g for g in match.groups() if g is not None)
        inner, wrapped = source, False
        while True:  # 可能嵌套：\underline{\text{…}}
            unwrapped = WRAPPER_COMMAND.sub(lambda m: m.group(1), inner)
            if unwrapped == inner:
                break
            inner, wrapped = unwrapped, True
        for command, symbol in SYMBOL_COMMANDS:
            inner = inner.replace(command, symbol)
        if '\\' in inner:
            return match.group(0)
        if wrapped:  # 带下划线的正文、填空：去壳留字，空的留作填空线
            return inner.strip() or '___'
        if len(source) > 60:
            return match.group(0)
        value = re.sub(r'[\s{}^_]', '', inner)
        if '^' in inner and value.isdigit() and len(value) <= 3:
            return value.translate(SUPERSCRIPT)
        if SIMPLE_SYMBOLS.fullmatch(value) or ARITHMETIC.fullmatch(value):
            return value
        return match.group(0)
    return INLINE_MATH.sub(plain, text)


def _block_text(label, content, flags=None):
    content = content.strip()
    if not content:
        return ''
    if label not in FORMULA_LABELS:
        # 实测正文块里也会出现字面 \n（2026-12-06，第 23 号材料第 12 页），还原为换行。
        content = plain_inline_math(content.replace('\\n', '\n'))
    if '<table' in content.lower():
        return html_table(content, flags) or content
    if label not in FORMULA_LABELS:
        content, repeated = collapse_repeats(content)
        if repeated and flags is not None:
            flags.append('repetition')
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


# 实测（真实材料 19 页，2026-12-06）：正常文字块检测置信度最低 0.36，透印误检块 0.33 且识别陷入
# 重复循环。单看置信度会误删正常标题，所以只丢「置信度低于此值且出现重复循环」的块。
GHOST_SCORE = 0.5


def _unrotate(box, angle, width, height):
    """方向分类转正过的页：返回的框和宽高都在转正图上，转正图 = 原页图逆时针转 angle 度。
    换回原页图上的框和原页图宽高。实测（2026-12-07，横躺卡片 90/180/270 三种角度）裁图核对一致。"""
    if angle not in (90, 180, 270) or not box or not _number(width) or not _number(height):
        return box, width, height
    x0, y0, x1, y1 = box
    if angle == 90:
        return [height - y1, x0, height - y0, x1], height, width
    if angle == 180:
        return [width - x1, height - y1, width - x0, height - y0], width, height
    return [y0, width - x1, y1, width - x0], height, width


# 方向分类偶尔把正立页误判为倒置（实测：透字严重、正文只有两行的扫描页）。转正过的页再不转正识别一次，
# 不转正那次的版面检测平均置信度高出此值才改用它。实测（2026-12-07，12 例）：误转页不转正高 0.16；
# 该转的页里不转正最多高 0.024（倒置合同页），其余都是转正更高。
ORIENTATION_MARGIN = 0.1


def _pruned(result):
    pages = result.get('layoutParsingResults') if isinstance(result, dict) else None
    page = pages[0] if isinstance(pages, list) and pages and isinstance(pages[0], dict) else {}
    return page.get('prunedResult') if isinstance(page.get('prunedResult'), dict) else {}


def rotated_angle(result):
    """方向分类转正的角度（90/180/270），未转正或未开分类返回 None。"""
    pre = _pruned(result).get('doc_preprocessor_res')
    angle = pre.get('angle') if isinstance(pre, dict) else None
    return angle if angle in (90, 180, 270) else None


def det_confidence(result):
    """版面检测框的平均置信度；没有检测框时为 0。"""
    det = _pruned(result).get('layout_det_res')
    boxes = det.get('boxes') if isinstance(det, dict) else None
    scores = [b['score'] for b in boxes if isinstance(b, dict) and _number(b.get('score'))] \
        if isinstance(boxes, list) else []
    return sum(scores) / len(scores) if scores else 0.0


def _key(box):
    return tuple(int(round(v)) for v in box) if box else None


def _det_scores(pruned):
    """layout_det_res 里各检测框的置信度，按取整坐标索引；与 parsing_res_list 的 block_bbox 对应。"""
    det = pruned.get('layout_det_res')
    boxes = det.get('boxes') if isinstance(det, dict) else None
    scores = {}
    for item in boxes if isinstance(boxes, list) else []:
        if isinstance(item, dict) and _number(item.get('score')) and _box(item.get('coordinate')):
            scores[_key(item['coordinate'])] = item['score']
    return scores


_PICTURES = {'image', 'header_image', 'footer_image', 'chart', 'figure'}
_SQUARES = re.compile(r'[▀-▟■-▯◻-◾☐-☒⬛⬜](?:[ \t]*[▀-▟■-▯◻-◾☐-☒⬛⬜])+')


def _qr_block(box):
    return dict(block_label='qr', block_content='（二维码）', block_bbox=box)


def _with_codes(blocks, codes, width, height, angle, skip):
    if not codes or not all(_number(v) and v > 0 for v in (width, height)):
        return blocks
    # Compare in the upright reading frame. The normal output path undoes rotation.
    sizes = (width, height, width, height)
    rects = []
    for block in blocks:
        box = _box(block.get('block_bbox'))
        rects.append([v/n for v, n in zip(box, sizes)] if box else None)
    upright = [_unrotate(q, (360-angle) % 360 if angle in (90, 180, 270) else 0, 1, 1)[0]
               for q in codes]
    inserts, replacements, matched = {}, {}, set()
    for q in sorted(upright, key=lambda b: (b[1], b[0])):
        x, y, r, b = q
        cy = (y+b)/2
        candidates = []
        for i, rect in enumerate(rects):
            label = blocks[i].get('block_label')
            if not isinstance(label, str):
                label = 'text'
            if not rect or label == 'seal' or (label in skip and label not in _PICTURES):
                continue
            l, t, right, bottom = rect
            overlap = max(0, min(r, right)-max(x, l)) * max(0, min(b, bottom)-max(y, t))
            if not overlap:
                continue
            cq = overlap/((r-x)*(b-y))
            cb = overlap/((right-l)*(bottom-t))
            if cq + 1e-12 < .6:
                continue
            content = blocks[i].get('block_content') or ''
            if not isinstance(content, str):
                continue
            residual = re.sub(r'[▀-▟■-▯◻-◾☐-☒⬛⬜\s]', '', content)
            empty = all(unicodedata.category(ch).startswith('P') for ch in residual)
            whole = cb + 1e-12 >= .4 and (label in _PICTURES or empty)
            matched.add(i)
            candidates.append((whole, cb, cq, -i))
        if candidates:
            whole, _, _, neg = max(candidates)
            i = -neg
            if whole and i not in replacements:
                replacements[i] = _qr_block(blocks[i]['block_bbox'])
                continue
            index = i if cy < (rects[i][1]+rects[i][3])/2 else i+1
        else:
            index = next((i for i, rect in enumerate(rects) if rect and rect[1] > cy), len(blocks))
        inserts.setdefault(index, []).append(_qr_block([v*n for v, n in zip(q, sizes)]))
    result = []
    for i, block in enumerate(blocks):
        result.extend(inserts.get(i, ()))
        # Nested text and image blocks can describe the same code. Only the
        # chosen owner emits a marker, even if another block contains a grid.
        if i in matched and i not in replacements:
            content = block.get('block_content') or ''
            block = dict(block, block_content=_SQUARES.sub('', content).replace('（二维码）', ''))
        result.append(replacements.get(i, block))
    result.extend(inserts.get(len(blocks), ()))
    return result


def _check_table(content, text, box, width, height, flags, stats):
    # 合并单元格保留 HTML，只数行内可见数字，忽略 colspan 等属性。
    rows = re.sub(r'</tr\s*>', '\n', text, flags=re.I)
    rows = re.sub(r'<[^>]*>', '', rows)
    count = sum(bool(re.search(r'\d', line)) for line in rows.splitlines())
    if stats is not None:
        stats['table_rows'] = stats.get('table_rows', 0) + count
    large = (box and _number(width) and _number(height) and width > 0 and height > 0
             and max(0, box[2]-box[0]) * max(0, box[3]-box[1]) >= width * height * .15)
    if (large and count <= 2) or re.search(r'<nl\s*/?>', content, re.I):
        if 'table_sparse' not in flags:
            flags.append('table_sparse')


def to_grounded(result, flags=None, skip=None, qr_boxes=None, stats=None):
    """产线返回的 result → 带坐标标签的文本。缺区块列表时退回产线 Markdown（无坐标）。
    flags 收集重复循环与疑似缺表标记，stats 记录全页表格数据行数。"""
    pages = result.get('layoutParsingResults') if isinstance(result, dict) else None
    if not isinstance(pages, list) or not pages or not isinstance(pages[0], dict):
        raise ValueError('layoutParsingResults missing')
    page = pages[0]
    pruned = page.get('prunedResult') if isinstance(page.get('prunedResult'), dict) else {}
    blocks = pruned.get('parsing_res_list')
    markdown = page.get('markdown')
    has_markdown = isinstance(markdown, dict) and bool(markdown.get('text'))
    if (isinstance(blocks, list) and (blocks or (qr_boxes and not has_markdown))
            and all(isinstance(b, dict) for b in blocks)):
        # 实测（PaddleOCR-VL 服务，2026-12-03）：列表本身已按阅读顺序排列；表格等区块的
        # block_order 为 None，按它排序会把表格挪到页尾，所以保持列表原顺序。
        # 双栏正文会被并进同组（group_id 相同）的第一块，其余块内容为空：把空块的框并入该块。
        entries, groups = [], {}
        scores = _det_scores(pruned)
        # 页被方向分类转正过（角度 90/180/270）时，坐标换回原页图，原件定位照常可用。
        preprocess = pruned.get('doc_preprocessor_res')
        angle = preprocess.get('angle') if isinstance(preprocess, dict) else None
        width, height = pruned.get('width'), pruned.get('height')
        blocks = _with_codes(blocks, qr_boxes, width, height, angle, SKIP_LABELS if skip is None else skip)
        for block in blocks:
            label = block.get('block_label') if isinstance(block.get('block_label'), str) else 'text'
            content = block.get('block_content')
            if label in (SKIP_LABELS if skip is None else skip) or not isinstance(content, str):
                continue
            box = _box(block.get('block_bbox'))
            group = block.get('group_id')
            owner = groups.get(group) if _number(group) else None
            if not content.strip():
                if label == 'table' and flags is not None:
                    _check_table(content, '', box, width, height, flags, stats)
                if owner is not None and box and owner[1]:
                    owner[1] = [min(owner[1][0], box[0]), min(owner[1][1], box[1]),
                                max(owner[1][2], box[2]), max(owner[1][3], box[3])]
                continue
            block_flags = []
            entry = [label, box, mark_codes(_block_text(label, content, block_flags))]
            if label == 'seal':  # 印章文字单独成段并标注，免得与正文落款混在一起
                entry[2] = '（印章）' + ' '.join(entry[2].split())
            if block_flags and scores.get(_key(box), 1.0) < GHOST_SCORE:
                continue  # 透印、底纹等误检块：检测置信度低且识别陷入重复循环，整块丢弃
            if flags is not None:
                flags.extend(block_flags)
                if label == 'table':
                    _check_table(content, entry[2], box, width, height, flags, stats)
            entries.append(entry)
            if _number(group) and group not in groups:
                groups[group] = entry
        parts = []
        for label, box, text in entries:
            # 标签名只用于可读性，去掉可能干扰标签解析的字符。
            safe = ''.join(c for c in label if c.isalnum() or c == '_') or 'text'
            parts.append('<|ref|>{}<|/ref|><|det|>{}<|/det|>\n{}\n'.format(
                safe, _det(*_unrotate(box, angle, width, height)), text))
        if parts:
            return '\n'.join(parts)
        if not has_markdown and flags is not None and 'table_sparse' in flags:
            return ''
    text = markdown.get('text') if isinstance(markdown, dict) else None
    if not isinstance(text, str):
        raise ValueError('markdown text missing')
    # 整页 Markdown 里的表格是 HTML <table>，同样转成 Markdown 表格。
    text = re.sub(r'<table.*?</table>', lambda m: html_table(m.group(0), flags) or m.group(0), text, flags=re.S | re.I)
    text, repeated = collapse_repeats(mark_codes(text))
    if repeated and flags is not None:
        flags.append('repetition')
    return text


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
