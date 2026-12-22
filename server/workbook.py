"""契约修订 38：用标准库写 xlsx（zip + XML）。只写值、不写公式；文本一律按字符串写入，不会被当成公式执行。"""
import datetime
import io
import re
import zipfile
from decimal import Decimal
from xml.sax.saxutils import escape, quoteattr

MAIN = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
PACKAGE = 'http://schemas.openxmlformats.org/package/2006/relationships'
CONTENT = 'application/vnd.openxmlformats-officedocument.spreadsheetml.'
MIME = CONTENT + 'sheet'
# XML 1.0 不允许的字符；Excel 遇到会报文件损坏。
ILLEGAL = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]')
EPOCH = datetime.date(1899, 12, 30)
MAX_TEXT = 32767
FILLS = {'head': 'FFD9E2EC', 'warn': 'FFFFF2CC', 'error': 'FFF8CBAD'}


class Cell:
    """value：None、str、int、Decimal、date；fmt 为数字格式；tone 为底色（head、warn、error）；link 为跳转的工作表名。"""
    __slots__ = ('value', 'fmt', 'tone', 'link')

    def __init__(self, value=None, fmt=None, tone=None, link=None):
        self.value, self.fmt, self.tone, self.link = value, fmt, tone, link


def column_name(index):
    name = ''
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        name = chr(65 + rest) + name
    return name


def sheet_name(name, used):
    """工作表名：去掉不允许的字符，至多 31 字，不与已有的重名（不分大小写）。"""
    base = re.sub(r'[\[\]:*?/\\]', ' ', ILLEGAL.sub('', name)).strip().strip("'")[:31] or '工作表'
    result, number = base, 2
    while result.lower() in used:
        tail = '({})'.format(number)
        result, number = base[:31 - len(tail)] + tail, number + 1
    used.add(result.lower())
    return result


class _Styles:
    def __init__(self):
        self.formats, self.styles = {}, {(None, None, False): 0}

    def index(self, cell):
        if cell.fmt and cell.fmt not in self.formats:
            self.formats[cell.fmt] = 164 + len(self.formats)
        return self.styles.setdefault((cell.fmt, cell.tone, bool(cell.link)), len(self.styles))

    def xml(self):
        tones = list(FILLS)
        numbers = ''.join('<numFmt numFmtId="{}" formatCode={}/>'.format(i, quoteattr(f)) for f, i in self.formats.items())
        fills = ''.join('<fill><patternFill patternType="solid"><fgColor rgb="{}"/><bgColor indexed="64"/></patternFill></fill>'
                        .format(FILLS[tone]) for tone in tones)
        formats = ''.join(
            '<xf numFmtId="{}" fontId="{}" fillId="{}" borderId="{}" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1" '
            'applyBorder="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>'.format(
                self.formats.get(fmt, 0), 1 if tone == 'head' else 2 if link else 0,
                tones.index(tone) + 2 if tone else 0, 1 if tone else 0)
            for fmt, tone, link in self.styles)
        side = ''.join('<{0} style="thin"><color rgb="FFBFC7D1"/></{0}>'.format(s) for s in ('left', 'right', 'top', 'bottom'))
        font = '<sz val="11"/>{}<name val="等线"/><family val="2"/>'
        return ('<styleSheet xmlns="{}">'.format(MAIN) +
                ('<numFmts count="{}">{}</numFmts>'.format(len(self.formats), numbers) if numbers else '') +
                '<fonts count="3"><font>' + font.format('') + '</font><font><b/>' + font.format('') + '</font><font><u/>' +
                font.format('<color rgb="FF0563C1"/>') + '</font></fonts>'
                '<fills count="{}"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>{}</fills>'
                .format(len(tones) + 2, fills) +
                '<borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border><border>' + side +
                '<diagonal/></border></borders>'
                '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
                '<cellXfs count="{}">{}</cellXfs>'.format(len(self.styles), formats) +
                '<cellStyles count="1"><cellStyle name="常规" xfId="0" builtinId="0"/></cellStyles></styleSheet>')


def _cell_xml(reference, cell, style):
    value = cell.value
    if value is None or value == '':
        return '<c r="{}" s="{}"/>'.format(reference, style) if style else ''
    if isinstance(value, datetime.date):
        value = (value - EPOCH).days
    if isinstance(value, (int, Decimal)):
        return '<c r="{}" s="{}"><v>{}</v></c>'.format(reference, style, format(value, 'f') if isinstance(value, Decimal) else value)
    text = ILLEGAL.sub('', str(value))[:MAX_TEXT]
    # Excel 把文本里的 _x0041_ 当转义，原样文字须先转义下划线。
    text = re.sub(r'_(?=x[0-9A-Fa-f]{4}_)', '_x005F_', text)
    return '<c r="{}" s="{}" t="inlineStr"><is><t xml:space="preserve">{}</t></is></c>'.format(reference, style, escape(text))


def _width(value):
    text = max(str(value if value is not None else '').split('\n'), key=len)
    return sum(2 if ord(ch) > 0x2e7f else 1 for ch in text)


def _sheet_xml(sheet, styles, first):
    rows, widths, links, body = sheet['rows'], {}, [], []
    for number, row in enumerate(rows, 1):
        cells = []
        for index, cell in enumerate(row):
            if cell is None:
                continue
            reference = column_name(index) + str(number)
            cells.append(_cell_xml(reference, cell, styles.index(cell)))
            widths[index] = max(widths.get(index, 0), _width(cell.value) + (2 if isinstance(cell.value, Decimal) else 0))
            if cell.link:
                links.append((reference, cell.link))
        body.append('<row r="{}">{}</row>'.format(number, ''.join(cells)))
    columns = ''.join('<col min="{0}" max="{0}" width="{1}" customWidth="1"/>'.format(i + 1, min(48, max(8, w + 3)))
                      for i, w in sorted(widths.items()))
    head = sheet.get('head', 0)
    pane = ('<pane ySplit="{0}" topLeftCell="A{1}" activePane="bottomLeft" state="frozen"/>'.format(head, head + 1)
            if head and len(rows) > head else '')
    out = ['<worksheet xmlns="{}" xmlns:r="{}"><sheetViews><sheetView workbookViewId="0"{}>{}</sheetView></sheetViews>'.format(
        MAIN, REL, ' tabSelected="1"' if first else '', pane)]
    if columns:
        out.append('<cols>' + columns + '</cols>')
    out.append('<sheetData>' + ''.join(body) + '</sheetData>')
    if sheet.get('filter') and widths:
        out.append('<autoFilter ref="A{}:{}{}"/>'.format(head, column_name(max(widths)), len(rows)))
    if sheet.get('merges'):
        out.append('<mergeCells count="{}">{}</mergeCells>'.format(len(sheet['merges']), ''.join(
            '<mergeCell ref="{}{}:{}{}"/>'.format(column_name(c0), r0 + 1, column_name(c1), r1 + 1)
            for r0, c0, r1, c1 in sheet['merges'])))
    if links:
        out.append('<hyperlinks>' + ''.join('<hyperlink ref="{}" location={} display={}/>'.format(
            ref, quoteattr("'" + target.replace("'", "''") + "'!A1"), quoteattr(target)) for ref, target in links) + '</hyperlinks>')
    return ''.join(out) + '</worksheet>'


def write(sheets):
    """sheets：[dict(name, rows=[[Cell 或 None]], head=表头行数, filter=是否加筛选, merges=[(行, 列, 末行, 末列)])]，
    name 须已由 sheet_name 处理。返回 xlsx 字节。"""
    declaration = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    styles, output = _Styles(), io.BytesIO()
    parts = {'xl/worksheets/sheet{}.xml'.format(i): _sheet_xml(sheet, styles, i == 1) for i, sheet in enumerate(sheets, 1)}
    # 筛选范围须同时登记为隐藏名称，否则部分版本的 Excel 会提示修复。
    names = ''.join('<definedName name="_xlnm._FilterDatabase" localSheetId="{}" hidden="1">{}</definedName>'.format(
        i, escape("'{}'!$A${}:${}${}".format(s['name'].replace("'", "''"), s.get('head', 0),
                                             column_name(max(len(r) for r in s['rows']) - 1), len(s['rows']))))
        for i, s in enumerate(sheets) if s.get('filter') and s['rows'])
    parts['xl/workbook.xml'] = '<workbook xmlns="{}" xmlns:r="{}"><sheets>{}</sheets>{}</workbook>'.format(
        MAIN, REL, ''.join('<sheet name={} sheetId="{}" r:id="rId{}"/>'.format(quoteattr(s['name']), i, i)
                           for i, s in enumerate(sheets, 1)), '<definedNames>' + names + '</definedNames>' if names else '')
    parts['xl/_rels/workbook.xml.rels'] = '<Relationships xmlns="{}">{}<Relationship Id="rId{}" Type="{}/styles" Target="styles.xml"/></Relationships>'.format(
        PACKAGE, ''.join('<Relationship Id="rId{0}" Type="{1}/worksheet" Target="worksheets/sheet{0}.xml"/>'.format(i, REL)
                         for i in range(1, len(sheets) + 1)), len(sheets) + 1, REL)
    parts['xl/styles.xml'] = styles.xml()
    parts['_rels/.rels'] = '<Relationships xmlns="{}"><Relationship Id="rId1" Type="{}/officeDocument" Target="xl/workbook.xml"/></Relationships>'.format(PACKAGE, REL)
    overrides = [('xl/workbook.xml', 'sheet.main+xml'), ('xl/styles.xml', 'styles+xml')] + [
        (name, 'worksheet+xml') for name in parts if name.startswith('xl/worksheets/')]
    types = ('<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
             '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
             '<Default Extension="xml" ContentType="application/xml"/>' +
             ''.join('<Override PartName="/{}" ContentType="{}{}"/>'.format(name, CONTENT, kind) for name, kind in overrides) + '</Types>')
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('[Content_Types].xml', declaration + types)
        for name, body in parts.items():
            archive.writestr(name, (declaration + body).encode('utf-8'))
    return output.getvalue()
