"""契约修订 23：复杂版面模式（版面分析服务、类别默认值、回退与迁移）。只连本机桩服务。"""
import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

import test_v2
from dbfixture import database, sqlite_only
from test_models import upstream
from server import layout_client
from server.grounding import render
from server.ocr_client import ServiceError, recognize


def layout_reply(blocks=None, width=1000, height=2000, error=0):
    blocks = blocks if blocks is not None else [
        dict(block_label='doc_title', block_bbox=[100, 100, 900, 200], block_order=1, block_content='虚构标题'),
        # 正常小表占页 14%，大表少行的重试另见 test_crosscheck_r2。
        dict(block_label='table', block_bbox=[100, 1000, 800, 1400], block_order=None,
             block_content='<table><tr><th>项目</th><th>金额</th></tr><tr><td>甲</td><td>1.00</td></tr></table>'),
        dict(block_label='number', block_bbox=[480, 1950, 520, 1990], block_order=None, block_content='3'),
    ]
    return dict(logId='x', errorCode=error, errorMsg='Success' if not error else 'bad',
                result=dict(layoutParsingResults=[dict(
                    prunedResult=dict(width=width, height=height, parsing_res_list=blocks),
                    markdown=dict(text='产线 Markdown', images={}))]))


class LayoutConversionTest(unittest.TestCase):
    def test_blocks_order_tables_titles_and_regions(self):
        text, regions = render(layout_client.to_grounded(layout_reply()['result']))
        self.assertEqual(text, '# 虚构标题\n\n| 项目 | 金额 |\n| --- | --- |\n| 甲 | 1.00 |')
        self.assertNotIn('3', text)
        self.assertEqual(len(regions), 2)
        self.assertEqual(text[regions[0]['start']:regions[0]['end']], '# 虚构标题')
        self.assertAlmostEqual(regions[0]['bbox'][1], round(100 / 2000 * 999) / 999)
        self.assertAlmostEqual(regions[1]['bbox'][3], round(1400 / 2000 * 999) / 999)

    def test_qr_code_glyphs_become_a_mark_and_regions_still_match(self):
        reply = layout_reply([
            dict(block_label='text', block_bbox=[100, 100, 300, 300], block_content='█' * 8),
            dict(block_label='text', block_bbox=[100, 400, 900, 500], block_content='登记机关 ☐ 是 ☐ 否'),
            # 2026-12-14 实测营业执照：二维码区块只剩一个「☐」。
            dict(block_label='image', block_bbox=[100, 600, 300, 800], block_content=' ☐\n'),
            dict(block_label='text', block_bbox=[100, 900, 300, 950], block_content='☐'),
        ])
        text, regions = render(layout_client.to_grounded(reply['result']))
        self.assertEqual(text, '（二维码）\n\n登记机关 ☐ 是 ☐ 否\n\n☐\n\n☐')
        self.assertEqual(text[regions[0]['start']:regions[0]['end']], '（二维码）')
        self.assertEqual(text[regions[1]['start']:regions[1]['end']], '登记机关 ☐ 是 ☐ 否')

    def test_invalid_box_keeps_text_and_missing_blocks_use_markdown(self):
        reply = layout_reply([dict(block_label='text', block_bbox=[1, 2], block_content='无坐标文字')])
        text, regions = render(layout_client.to_grounded(reply['result']))
        self.assertEqual((text, regions or None), ('无坐标文字', None))
        reply = layout_reply([])
        self.assertEqual(layout_client.to_grounded(reply['result']), '产线 Markdown')
        reply['result']['layoutParsingResults'][0]['markdown']['text'] = (
            '前文\n\n<table border=1><tr><td>甲</td><td>乙</td></tr></table>\n\n后文')
        self.assertEqual(layout_client.to_grounded(reply['result']), '前文\n\n| 甲 | 乙 |\n| --- | --- |\n\n后文')
        with self.assertRaises(ValueError):
            layout_client.to_grounded({})

    def test_real_service_sample(self):
        # 2026-12-03 用真实服务对虚构样页抓取的返回（不含密钥）：表格 block_order 为 None，
        # 双栏正文并入同组首块、右栏块内容为空。
        sample = Path(__file__).with_name('fixtures') / 'layout-parsing.json'
        reply = json.loads(sample.read_text(encoding='utf-8'))
        text, regions = render(layout_client.to_grounded(reply['result']))
        order = ['# 虚构单位', '## 一、', '右栏为第二段', '## 二、', '<table><tr><td rowspan="2">账户类型</td><td colspan="2">币种</td>',
                 '<td>基本存款账户</td><td>是</td><td>否</td><td>虚构</td>', '## 三、', 'E = mc^2']
        positions = [text.find(part) for part in order]
        self.assertTrue(all(p >= 0 for p in positions), positions)
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(len(regions), 8)
        located = {text[r['start']:r['end']].split('\n')[0][:6]: r['bbox'] for r in regions}
        # 双栏块的框合并到右栏右边界（1152/1220）。
        self.assertGreater(located['本页全部内容'][2], 0.9)
        self.assertAlmostEqual(located['<table'][1], round(327 / 1000 * 999) / 999)

    def test_orientation_switch_and_rotated_page_maps_back(self):
        # 2026-12-07：横躺小图漏行。方向分类由开关控制、去弯曲始终关闭。
        # 转正过的页：返回框和宽高在转正图上（转正图 = 原页图逆时针转 angle 度），换回原页图坐标。
        data = dict(image='data:image/png;base64,QUJD')
        self.assertFalse(layout_client.request_body(data)['useDocOrientationClassify'])
        body = layout_client.request_body(data, True)
        self.assertTrue(body['useDocOrientationClassify'])
        self.assertFalse(body['useDocUnwarping'])
        blocks = [dict(block_label='text', block_bbox=[10, 10, 200, 40], block_content='此卡不记名')]
        page = lambda angle: {'layoutParsingResults': [{'prunedResult': dict(
            width=300, height=600, parsing_res_list=blocks, doc_preprocessor_res=dict(angle=angle))}]}
        expected = {-1: '[[33,17,666,67]]', 0: '[[33,17,666,67]]', 90: '[[932,33,982,666]]',
                    180: '[[333,932,966,982]]', 270: '[[17,333,67,966]]'}
        for angle, det in expected.items():
            grounded = layout_client.to_grounded(page(angle))
            self.assertIn('<|det|>' + det + '<|/det|>', grounded, angle)
            text, regions = render(grounded)
            self.assertIn('此卡不记名', text)
            self.assertTrue(regions, angle)

    def test_seal_and_image_text_switches(self):
        # 2026-12-07 实测：印章识别能认出被印章压住的表格标签，嵌图文字能认出；两者默认开，可关。
        from server.config import DEFAULTS
        self.assertTrue(DEFAULTS['layout_seal'] and DEFAULTS['layout_image_ocr'])
        data = dict(image='data:image/png;base64,QUJD')
        body = layout_client.request_body(data, seal=True, image_ocr=True)
        self.assertTrue(body['useSealRecognition'] and body['useOcrForImageBlock'])
        body = layout_client.request_body(data)
        self.assertFalse(body['useSealRecognition'] or body['useOcrForImageBlock'])
        # 印章文字单独成段并标注；未开识别时印章块内容为空，不输出。
        blocks = [dict(block_label='text', block_bbox=[10, 10, 200, 40], block_content='河北银行股份有限公司'),
                  dict(block_label='seal', block_bbox=[150, 30, 260, 140], block_content='河北银行股份有限公司\n1301080105182'),
                  dict(block_label='seal', block_bbox=[150, 300, 260, 400], block_content='')]
        result = {'layoutParsingResults': [{'prunedResult': dict(width=300, height=600, parsing_res_list=blocks)}]}
        text, regions = render(layout_client.to_grounded(result))
        self.assertIn('（印章）河北银行股份有限公司 1301080105182', text)
        self.assertEqual(text.count('（印章）'), 1)
        self.assertEqual(len(regions), 2)

    def test_inline_math_symbols_become_plain_text(self):
        # 2026-12-06 实测：发票商品名的星号被版面分析服务输出为 $ ^{{*}} $，界面显示成乱码。
        clean = layout_client.plain_inline_math
        self.assertEqual(clean('$ ^{{*}} $纸制品$ ^{{*}} $复印纸'), '*纸制品*复印纸')
        self.assertEqual(clean('面积 100m$^{2}$，温度 25$^{\\circ}$C，费率 $ 5\\% $'), '面积 100m²，温度 25°C，费率 5%')
        for kept in ('$E=mc^2$', '$x_{1}$', '$\\alpha$', '价格 $5 和 $6 元'):
            self.assertEqual(clean(kept), kept)
        reply = layout_reply([dict(block_label='table', block_bbox=[10, 10, 500, 200],
                                   block_content='<table><tr><td>$ ^{{*}} $文具</td><td>1</td></tr>'
                                                 '<tr><td>a</td><td>b</td></tr></table>'),
                              dict(block_label='formula', block_bbox=[10, 300, 500, 400], block_content='x^{2}')])
        text, _ = render(layout_client.to_grounded(reply['result']))
        self.assertIn('| *文具 | 1 |', text)
        self.assertIn('$$\nx^{2}\n$$', text)  # 公式区块不处理

    def test_empty_merged_cell_warning(self):
        # 修订 26：跨行或跨列的空单元格提示核对；普通空格、有内容的合并格不提示。
        from server.documents import page_warnings
        codes = lambda text, finish='stop': [w['code'] for w in page_warnings(finish, text)]
        self.assertEqual(codes('<table><tr><td>机构信息 2</td><td>甲</td></tr>'
                               '<tr><td rowspan="4"></td><td>统一社会信用代码</td></tr></table>'),
                         ['empty_merged_cell'])
        # 表格首行的空合并格多为跨页续表（左列标题在上一页），不提示；同页后面另一张表的首行也一样。
        self.assertEqual(codes('<table><tr><td rowspan="9"></td><td>机构名称</td></tr><tr><td>乙</td></tr></table>'
                               '<p>正文</p><TABLE><TR><td colspan="2"></td></TR></TABLE>'), [])
        self.assertEqual(codes('<td colspan=2> </td>', 'repetition'), ['repetition', 'empty_merged_cell'])
        self.assertEqual(codes('<td rowspan="17">x</td>'), [])
        for text in ('<td rowspan="12">创新应用</td><td></td>', '<td rowspan="1"></td>', '| | |', '', None):
            self.assertEqual(codes(text), [], text)

    def test_low_score_looping_block_dropped(self):
        # 透印误检块：置信度低且陷入循环 → 丢弃；置信度低但内容正常的标题、置信度高的循环块都保留。
        def block(box, content, label='text'):
            return dict(block_label=label, block_bbox=box, block_content=content)
        looping = '高工工下及相线' + '印' * 200
        blocks = [block([10, 10, 300, 40], '附件：1. ___'), block([10, 60, 900, 300], looping),
                  block([10, 320, 600, 350], '第五条 提款先决条件', 'paragraph_title'),
                  block([10, 400, 900, 500], looping)]
        det = {'boxes': [dict(coordinate=[10.0, 10.0, 300.0, 40.0], score=0.73),
                         dict(coordinate=[10.0, 60.0, 900.0, 300.0], score=0.33),
                         dict(coordinate=[10.0, 320.0, 600.0, 350.0], score=0.36),
                         dict(coordinate=[10.0, 400.0, 900.0, 500.0], score=0.9)]}
        result = {'layoutParsingResults': [{'prunedResult': dict(width=1000, height=1000, parsing_res_list=blocks,
                                                                   layout_det_res=det)}]}
        flags = []
        text = layout_client.to_grounded(result, flags)
        self.assertEqual(text.count('高工工下及相线'), 1)
        self.assertIn('[[10,400,899,500]]', text)
        self.assertIn('第五条 提款先决条件', text)
        self.assertEqual(flags, ['repetition'])

    def test_real_material_fixes(self):
        # 2026-12-06 真实材料实测：单元格里的字面 \n、尺寸算式公式、背面透字区块的重复循环。
        table = layout_client.html_table('<table><tr><td rowspan="2">甲</td><td>牌照：许可证\\n编码：B01</td></tr>'
                                         '<tr><td>a<br/>b</td></tr></table>')
        self.assertEqual(table, '<table><tr><td rowspan="2">甲</td><td>牌照：许可证<br>编码：B01</td></tr>'
                                '<tr><td>a<br>b</td></tr></table>')
        self.assertEqual(layout_client.html_table('<table><tr><td>x\\ny</td></tr><tr><td>1</td></tr></table>'),
                         '| x y |\n| --- |\n| 1 |')
        clean = layout_client.plain_inline_math
        self.assertEqual(clean('外框 $ 320 \\times 1716 $，下划线 $ \\underline{3} $'), '外框 320×1716，下划线 3')
        long_prose = '（①是②不是）甲方在乙方处开立的专门贷款发放账户，办理借款的发放、支付及归还本息业务'
        self.assertEqual(clean('该账户 $ \\underline{' + long_prose + '} $'), '该账户 ' + long_prose)
        # 整段带下划线的正文可超过 200 字（第 30 号材料第 37 页一段 234 字）。
        self.assertEqual(clean('$ \\underline{\\text{' + long_prose * 6 + '}} $'), long_prose * 6)
        # JSON 抽查发现的漏网：嵌套包装、圈号、空填空线；真公式与美元金额不动。
        self.assertEqual(clean('$ \\underline{\\text{（BP）。在贷款期限内利率保持不变。}} $'), '（BP）。在贷款期限内利率保持不变。')
        self.assertEqual(clean('选 $ \\underline{②} $，填 $ \\underline{\\text{}} $ 和 $ \\underline{ } $'), '选 ②，填 ___ 和 ___')
        for kept in ('$ E = mc^2 $', '$ \\{f\\}_{0} = 1, f = 1, \\forall l $', '价格 $5 和 $6'):
            self.assertEqual(clean(kept), kept)
        text = layout_client.to_grounded({'layoutParsingResults': [{'prunedResult': dict(
            width=100, height=100, parsing_res_list=[dict(block_label='text', block_bbox=[1, 1, 50, 50],
                                                          block_content='安全感。\\n8. 社会责任。')])}]})
        self.assertIn('安全感。\n8. 社会责任。', text)
        self.assertEqual(clean('$ \\frac{1}{2} $'), '$ \\frac{1}{2} $')
        flags = []
        reply = layout_reply([dict(block_label='text', block_bbox=[10, 10, 500, 60], block_content='附件：1. ___'),
                              dict(block_label='text', block_bbox=[10, 100, 500, 900],
                                   block_content='高工工下及相线' + '印' * 400)])
        text, regions = render(layout_client.to_grounded(reply['result'], flags))
        self.assertEqual(flags, ['repetition'])
        self.assertIn('高工工下及相线印', text)
        self.assertNotIn('印印', text)
        self.assertEqual(len(regions), 2)
        flags = []
        layout_client.to_grounded(layout_reply()['result'], flags)
        self.assertEqual(flags, [])

    def test_merged_cells_keep_html(self):
        # 合并单元格不再展开重复，保留精简 HTML：只留文字与跨行跨列，其他属性丢弃，文字转义。
        table = layout_client.html_table('<table><tr><td rowspan="2" style="x" onclick="y">甲</td>'
                                         '<td colspan="2">乙&lt;b&gt;</td></tr><tr><td>丁</td><td>戊</td></tr></table>')
        self.assertEqual(table, '<table><tr><td rowspan="2">甲</td><td colspan="2">乙&lt;b&gt;</td></tr>'
                                '<tr><td>丁</td><td>戊</td></tr></table>')
        plain = layout_client.html_table('<table><tr><td>a|b</td><td>c</td></tr><tr><td>1</td><td>2</td></tr></table>')
        self.assertEqual(plain, '| a\\|b | c |\n| --- | --- |\n| 1 | 2 |')

    def test_transport_body_and_service_error(self):
        image = 'data:image/png;base64,' + __import__('base64').b64encode(test_v2.PNG).decode('ascii')
        config = SimpleNamespace(api_url='', api_key='k-fictional', model='x', prompt='OCR:', max_tokens=64,
                                 timeout_seconds=5, upstream_retries=0, protocol='paddlex_layout',
                                 temperature=0, extra_headers={}, extra_body={'layoutThreshold': .4, 'file': 'x'})
        with upstream(message=layout_reply()) as (url, calls):
            config.api_url = url + '/layout-parsing'
            text, finish, usage = recognize(dict(image=image, filename='a.png', page=1, pages=1), 10, config)
        path, headers, body = calls[0]
        self.assertEqual(path, '/layout-parsing')
        self.assertEqual(headers['Authorization'], 'Bearer k-fictional')
        self.assertEqual((body['fileType'], body['useDocUnwarping'], body['layoutThreshold']), (1, False, .4))
        self.assertNotIn('messages', body)
        self.assertNotIn('temperature', body)
        self.assertNotEqual(body['file'], 'x')
        self.assertIn('<|det|>', text)
        self.assertEqual((finish, usage), ('stop', None))
        with upstream(message=layout_reply(error=500)) as (url, calls):
            config.api_url = url + '/layout-parsing'
            with self.assertRaises(ServiceError) as caught:
                recognize(dict(image=image, filename='a.png', page=1, pages=1), 10, config)
        self.assertEqual(caught.exception.code, 'UPSTREAM_BAD_RESPONSE')

    def test_rotated_page_checked_against_unrotated(self):
        # 2026-12-07 实测：透字严重、正文很少的正立页被误判倒置，转后输出乱码。转正过的页再不转正识别一次，
        # 不转正那次的版面检测平均置信度高出 ORIENTATION_MARGIN 才改用它（实测误转页高 0.16，该转的页最多高 0.024）。
        image = 'data:image/png;base64,' + __import__('base64').b64encode(test_v2.PNG).decode('ascii')

        def reply(content, scores, angle=None):
            blocks = [dict(block_label='text', block_bbox=[10, 10 + 60 * i, 500, 60 + 60 * i], block_content=content)
                      for i in range(len(scores))]
            body = layout_reply(blocks)
            pruned = body['result']['layoutParsingResults'][0]['prunedResult']
            pruned['layout_det_res'] = dict(boxes=[dict(label='text', score=s, coordinate=b['block_bbox'])
                                                   for s, b in zip(scores, blocks)])
            if angle:
                pruned['doc_preprocessor_res'] = dict(angle=angle)
            return body

        misrotated = reply('国家税务总局和地方税务局', [0.66, 0.52, 0.41, 0.33, 0.32], 180)  # 均值 0.448
        upright = reply('附件：1. ___', [0.73, 0.72, 0.68, 0.3])  # 均值 0.608
        self.assertEqual(layout_client.rotated_angle(misrotated['result']), 180)
        self.assertIsNone(layout_client.rotated_angle(upright['result']))
        self.assertAlmostEqual(layout_client.det_confidence(misrotated['result']), 0.448)
        self.assertEqual(layout_client.det_confidence(layout_reply()['result']), 0.0)
        config = SimpleNamespace(api_url='', api_key='', model='x', prompt='', max_tokens=64, timeout_seconds=5,
                                 upstream_retries=0, protocol='paddlex_layout', temperature=0, extra_headers={},
                                 extra_body={}, layout_orientation=True)
        page = dict(image=image, filename='a.png', page=1, pages=1)

        def run(on, off):
            with upstream(message=lambda body: on if body['useDocOrientationClassify'] else off) as (url, calls):
                config.api_url = url
                text = recognize(dict(page), 10, config)[0]
            return text, [c[2]['useDocOrientationClassify'] for c in calls]

        text, sent = run(misrotated, upright)  # 不转正明显更可信：用不转正的结果
        self.assertEqual(sent, [True, False])
        self.assertIn('附件', text)
        self.assertNotIn('税务局', text)
        self.assertTrue(config.layout_orientation)  # 不改调用方的配置
        # 真横躺的页：转正更可信，保留转正结果
        text, sent = run(reply('1. 此卡不记名', [0.73, 0.72, 0.72], 90), reply('乱', [0.56, 0.45]))
        self.assertEqual(sent, [True, False])
        self.assertIn('此卡不记名', text)
        # 差距在余量内（实测倒置合同页不转正只高 0.024）：保留转正结果
        text, _ = run(reply('该转的页', [0.98, 0.88, 0.74, 0.57], 180), reply('不转正', [0.98, 0.79, 0.69]))
        self.assertIn('该转的页', text)
        # 复核请求失败：保留转正结果
        with upstream(message=lambda body: misrotated if body['useDocOrientationClassify'] else layout_reply(error=500)) as (url, calls):
            config.api_url = url
            self.assertIn('税务局', recognize(dict(page), 10, config)[0])
        # 未转正的页、开关关闭时：只调一次
        text, sent = run(upright, upright)
        self.assertEqual(sent, [True])
        config.layout_orientation = False
        text, sent = run(misrotated, upright)
        self.assertEqual(sent, [False])

    def test_header_footer_number_switches(self):
        # 2026-12-08：页眉、页脚、页码各一个开关，默认保留页眉页脚、去掉页码；页眉页脚图片始终去掉，脚注、旁注始终保留。
        from server.config import DEFAULTS
        self.assertEqual((DEFAULTS['layout_keep_header'], DEFAULTS['layout_keep_footer'],
                          DEFAULTS['layout_keep_number']), (True, True, False))
        blocks = [dict(block_label='header', block_bbox=[10, 10, 500, 40], block_content='虚构页眉'),
                  dict(block_label='header_image', block_bbox=[600, 10, 900, 40], block_content='标志'),
                  dict(block_label='text', block_bbox=[10, 100, 900, 400], block_content='虚构正文'),
                  dict(block_label='footnote', block_bbox=[10, 1700, 900, 1750], block_content='虚构脚注'),
                  dict(block_label='aside_text', block_bbox=[950, 100, 990, 900], block_content='虚构旁注'),
                  dict(block_label='footer', block_bbox=[10, 1900, 900, 1940], block_content='虚构页脚'),
                  dict(block_label='footer_image', block_bbox=[10, 1950, 200, 1990], block_content='装饰'),
                  dict(block_label='number', block_bbox=[480, 1950, 520, 1990], block_content='7')]
        result = layout_reply(blocks)['result']

        def kept(**switches):
            text = render(layout_client.to_grounded(result, None, layout_client.skip_labels(
                SimpleNamespace(**switches) if switches else None)))[0]
            return [w for w in ('虚构页眉', '标志', '虚构正文', '虚构脚注', '虚构旁注', '虚构页脚', '装饰', '7')
                    if w in text]

        self.assertEqual(kept(), ['虚构页眉', '虚构正文', '虚构脚注', '虚构旁注', '虚构页脚'])
        self.assertEqual(kept(layout_keep_header=False, layout_keep_footer=False, layout_keep_number=True),
                         ['虚构正文', '虚构脚注', '虚构旁注', '7'])
        self.assertEqual(kept(layout_keep_header=True, layout_keep_footer=False, layout_keep_number=False),
                         ['虚构页眉', '虚构正文', '虚构脚注', '虚构旁注'])

    def test_orientation_default_on_and_unsupported_service_falls_back(self):
        # 2026-12-08 起自动转正默认开；服务端未开方向分类时带该参数报 500，改用不转正识别，不整页失败。
        from server.config import DEFAULTS
        self.assertIs(DEFAULTS['layout_orientation'], True)
        image = 'data:image/png;base64,' + __import__('base64').b64encode(test_v2.PNG).decode('ascii')
        config = SimpleNamespace(api_url='', api_key='', model='x', prompt='', max_tokens=64, timeout_seconds=5,
                                 upstream_retries=2, protocol='paddlex_layout', temperature=0, extra_headers={},
                                 extra_body={}, layout_orientation=True)
        status = lambda body: 500 if body['useDocOrientationClassify'] else 200
        with upstream(status=status, message=layout_reply()) as (url, calls):
            config.api_url = url
            text, finish, _ = recognize(dict(image=image, filename='a.png', page=1, pages=1), 10, config)
        # 转正请求 500 后不再重试转正，直接不转正一次
        self.assertEqual([c[2]['useDocOrientationClassify'] for c in calls], [True, False])
        self.assertIn('虚构标题', text)
        self.assertTrue(config.layout_orientation)
        config.layout_orientation = False  # 不转正请求的 500 照常重试后报错
        with upstream(status=500, message=layout_reply()) as (url, calls):
            config.api_url = url
            with self.assertRaises(ServiceError):
                recognize(dict(image=image, filename='a.png', page=1, pages=1), 10, config)
        self.assertEqual(len(calls), 3)


class LayoutHTTPTest(unittest.TestCase):
    request = test_v2.V2Test.request
    login = test_v2.V2Test.login
    call = test_v2.V2Test.call
    get_document = test_v2.V2Test.get_document
    upload = test_v2.V2Test.upload

    def setUp(self):
        test_v2.V2Test.setUp(self)
        self.admin_cookie = self.login('admin')

    def adm(self, method, path, data=None, expect=200):
        status, body, _ = self.call(method, path, data, cookie=self.admin_cookie)
        self.assertEqual(status, expect, body)
        return body

    def register(self, layout_url, ocr_url):
        layout = self.adm('POST', '/api/admin/models', dict(
            name='版面分析服务', protocol='paddlex_layout', base_url=layout_url, model='PaddleOCR-VL-1.6'))['model']
        self.assertTrue(layout['endpoint'].endswith('/layout-parsing'))
        normal = self.adm('POST', '/api/admin/models', dict(
            name='常规模型', protocol='openai', base_url=ocr_url, model='fictional'))['model']
        self.adm('PUT', '/api/admin/models/active', dict(id=normal['id']))
        self.adm('PUT', '/api/admin/settings', dict(values=dict(layout_model_id=layout['id']), reset=[]))
        self.adm('POST', '/api/admin/categories', dict(name='报表', layout_mode=True))
        self.adm('POST', '/api/admin/categories', dict(name='证件'))
        self.server.application.config.base.mock = False
        return layout, normal

    def create(self, name, category, **extra):
        status, body, _ = self.call('POST', '/api/documents', dict(name=name, category=category, page_count=1, **extra))
        self.assertEqual(status, 200, body)
        return body['document']

    def settle(self, doc):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            doc = self.get_document(doc)
            if doc['pages'][0]['status'] not in ('waiting', 'queued', 'recognizing'):
                return doc
            time.sleep(.03)
        self.fail(doc['pages'])

    def test_category_default_user_override_and_regions(self):
        with upstream(message=layout_reply()) as (layout_url, layout_calls), upstream() as (ocr_url, ocr_calls):
            layout, _ = self.register(layout_url, ocr_url)
            listing = self.adm('GET', '/api/admin/models')
            self.assertEqual(listing['layout_model_id'], layout['id'])
            self.assertEqual([i['id'] for i in listing['items'] if i['layout']], [layout['id']])
            public = self.call('GET', '/api/categories')[1]['items']
            self.assertEqual({c['name']: c['layout_mode'] for c in public}, {'报表': True, '证件': False})

            report = self.create('report.png', '报表')
            self.assertEqual((report['layout_mode'], report['layout_source']), (True, 'category'))
            self.upload(report)
            report = self.settle(report)
            page = report['pages'][0]
            self.assertEqual(page['status'], 'done', page)
            self.assertTrue(page['model_label'].startswith('版面分析 · '))
            self.assertEqual(len(page['regions']), 2)
            self.assertEqual(len(layout_calls), 1)
            self.assertEqual(len(ocr_calls), 0)

            plain = self.create('plain.png', '报表', layout=False)
            forced = self.create('forced.png', '证件', layout=True)
            self.assertEqual((plain['layout_mode'], plain['layout_source']), (False, 'user'))
            self.assertEqual((forced['layout_mode'], forced['layout_source']), (True, 'user'))
            for doc, status in ((plain, 'truncated'), (forced, 'done')):  # 常规桩返回 length
                self.upload(doc)
                self.assertEqual(self.settle(doc)['pages'][0]['status'], status)
            self.assertEqual(self.settle(forced)['pages'][0]['model_label'][:4], '版面分析')
            self.assertEqual((len(layout_calls), len(ocr_calls)), (2, 1))
            self.assertEqual(self.call('POST', '/api/documents', dict(name='x.png', category='报表', page_count=1,
                                                                    layout='yes'))[0], 400)

    def test_qr_layout_and_masked_fallback(self):
        import base64
        import io
        from server import pdf_render, qr_detect
        from server.tests import test_qr_detect
        if not pdf_render.available():
            self.skipTest('image adapter unavailable')
        fixture = test_qr_detect.QRTests()
        fixture.setUp()
        stream = io.BytesIO()
        fixture.code().save(stream, 'PNG')
        raw = stream.getvalue()
        reply = dict(choices=[dict(message=dict(content='[QRCODE]'), finish_reason='stop')])
        layout = layout_reply([dict(block_label='image', block_bbox=[0, 0, 1000, 2000], block_content='图')])
        responses = iter([layout, layout_reply(error=1)])
        with upstream(message=lambda _: next(responses)) as (url, calls), upstream(message=reply) as (ocr, plain):
            self.register(url, ocr)
            self.adm('PUT', '/api/admin/settings', dict(values=dict(layout_fallback=True), reset=[]))
            for name, reason in [('layout.png', 'stop'), ('retry.png', 'layout_fallback'), ('page.pdf', 'stop')]:
                doc = self.create(name, '证件' if name.endswith('pdf') else '报表')
                path = '/api/documents/{}/pages/1/image'.format(doc['id'])
                self.assertEqual(self.call('PUT', path, raw=raw, mime='image/png')[0], 200)
                page = self.settle(doc)['pages'][0]
                self.assertEqual((page['text'], page['finish_reason']), ('（二维码）', reason))
                self.assertEqual(self.call('GET', '/api/pages/{}/image'.format(page['id']))[1], raw)
            self.assertEqual((len(calls), len(plain)), (2, 2))
            for _, _, body in calls:
                self.assertEqual(base64.b64decode(body['file']), raw)
                self.assertNotIn('_qr_boxes', body)
                self.assertNotIn('messages', body)
            for _, _, body in plain:
                image, prompt = body['messages'][0]['content']
                self.assertEqual(prompt['text'].count('QRCODE'), 1)
                self.assertFalse(qr_detect.detect_bytes(base64.b64decode(image['image_url']['url'].split(',')[1])))

    def test_fallback_and_disabled_fallback(self):
        with upstream(status=500, message={'errorCode': 500, 'errorMsg': 'down'}) as (layout_url, layout_calls), \
                upstream() as (ocr_url, ocr_calls):
            self.register(layout_url, ocr_url)
            # 契约修订 24：默认不回退（失败即标记异常）；管理员打开回退时才改用常规识别。
            self.adm('PUT', '/api/admin/settings', dict(values=dict(layout_fallback=True), reset=[]))
            doc = self.create('fallback.png', '报表')
            self.upload(doc)
            page = self.settle(doc)['pages'][0]
            self.assertEqual((page['status'], page['finish_reason']), ('truncated', 'length'))
            self.assertIn('版面分析失败，已按常规识别', page['model_label'])
            self.adm('PUT', '/api/admin/settings', dict(values=dict(layout_fallback=False), reset=[]))
            doc = self.create('strict.png', '报表')
            self.upload(doc)
            page = self.settle(doc)['pages'][0]
            self.assertEqual((page['status'], page['error_code']), ('failed', 'UPSTREAM_HTTP'))
            self.assertEqual(len(ocr_calls), 1)

    def test_guards(self):
        with upstream(message=layout_reply()) as (layout_url, _), upstream() as (ocr_url, _):
            layout, normal = self.register(layout_url, ocr_url)
            self.adm('PUT', '/api/admin/models/active', dict(id=layout['id']), expect=400)
            self.adm('PUT', '/api/admin/settings', dict(values=dict(classify_model_id=layout['id']), reset=[]),
                       expect=400)
            self.adm('PUT', '/api/admin/settings', dict(values=dict(layout_model_id=normal['id']), reset=[]),
                       expect=400)
            self.adm('POST', '/api/admin/categories', dict(name='错配', model_id=layout['id']), expect=400)
            self.adm('PUT', '/api/admin/models/{}'.format(layout['id']), dict(protocol='openai'), expect=400)
            self.adm('PUT', '/api/admin/models/{}'.format(normal['id']), dict(protocol='paddlex_layout'),
                       expect=400)
            body = self.adm('DELETE', '/api/admin/models/{}'.format(layout['id']), expect=409)
            self.assertEqual(body['error']['code'], 'MODEL_IN_USE')
            self.adm('PUT', '/api/admin/settings', dict(values=dict(layout_model_id=-1), reset=[]))
            self.adm('DELETE', '/api/admin/models/{}'.format(layout['id']))

    def test_recognize_again_with_layout(self):
        # 契约修订 25：已识别材料改用版面分析重新识别，不必重传；可只识别一页。
        with upstream(message=layout_reply()) as (layout_url, layout_calls), upstream() as (ocr_url, ocr_calls):
            self.register(layout_url, ocr_url)
            doc = self.create('plain.png', '证件')
            self.upload(doc)
            self.assertEqual(self.settle(doc)['pages'][0]['status'], 'truncated')
            path = '/api/documents/{}/recognize'.format(doc['id'])
            for body in (dict(scope='page'), dict(scope='page', page_no=0), dict(scope='all', layout='yes')):
                self.assertEqual(self.call('POST', path, body)[0], 400, body)
            self.assertEqual(self.call('POST', path, dict(scope='page', page_no=9))[0], 404)
            status, body, _ = self.call('POST', path, dict(scope='page', page_no=1, layout=True))
            self.assertEqual(status, 200, body)
            self.assertEqual((body['document']['layout_mode'], body['document']['layout_source']), (True, 'user'))
            page = self.settle(doc)['pages'][0]
            self.assertEqual((page['status'], len(page['regions'])), ('done', 2))
            self.assertTrue(page['model_label'].startswith('版面分析'))
            self.assertEqual((len(layout_calls), len(ocr_calls)), (1, 1))
            events = self.server.application.db.query(
                "SELECT detail_json FROM audit_log WHERE action='recognize_request' ORDER BY id")
            self.assertTrue(json.loads(events[-1]['detail_json'])['layout'])
            # 改回常规识别；未配置版面分析服务时明确报错，不静默改用常规识别。
            self.assertEqual(self.call('POST', path, dict(scope='all', layout=False))[0], 200)
            self.assertEqual(self.settle(doc)['pages'][0]['status'], 'truncated')
            self.assertEqual(len(ocr_calls), 2)
            self.adm('PUT', '/api/admin/settings', dict(values=dict(layout_model_id=-1), reset=[]))
            self.adm('PUT', '/api/admin/categories/{}'.format(
                self.adm('GET', '/api/admin/categories')['items'][0]['id']), dict(layout_mode=False))
            status, body, _ = self.call('POST', path, dict(scope='all', layout=True))
            self.assertEqual((status, body['error']['code']), (409, 'LAYOUT_UNAVAILABLE'))
            self.assertFalse(self.get_document(doc)['layout_mode'])

    def test_repetition_marks_page_truncated(self):
        # 契约修订 25：两条流程压缩过重复循环的页都记为「可能截断」，finish_reason 为 repetition。
        loop = dict(choices=[dict(message=dict(content='正文\n' + '前沿直段 3073\n' * 30), finish_reason='stop')])
        noisy = layout_reply([dict(block_label='text', block_bbox=[10, 10, 900, 900],
                                   block_content='附件' + '印' * 200)])
        with upstream(message=noisy) as (layout_url, _), upstream(message=loop) as (ocr_url, _):
            self.register(layout_url, ocr_url)
            for name, category in (('loop-layout.png', '报表'), ('loop-plain.png', '证件')):
                doc = self.create(name, category)
                self.upload(doc)
                page = self.settle(doc)['pages'][0]
                self.assertEqual((page['status'], page['finish_reason']), ('truncated', 'repetition'), name)
                self.assertLess(len(page['text']), 40, page['text'])
                # 契约修订 26：页详情带 warnings，供导出 JSON 使用。
                self.assertEqual([w['code'] for w in page['warnings']], ['repetition'])

    def test_regular_length_loop_keeps_both_reasons_and_cleans_math(self):
        # 契约修订 26：常规识别循环到长度上限 → length_repetition，两条提示；\( \) 公式还原。
        content = '立面 \\(3133 \\times 625\\)\n' + '前沿直段 3073\n' * 30
        reply = dict(choices=[dict(message=dict(content=content), finish_reason='length')])
        with upstream(message=reply) as (ocr_url, _):
            self.register('http://127.0.0.1:9', ocr_url)  # 证件走常规识别，不会调用版面分析服务
            doc = self.create('loop-length.png', '证件')
            self.upload(doc)
            page = self.settle(doc)['pages'][0]
        self.assertEqual((page['status'], page['finish_reason']), ('truncated', 'length_repetition'))
        self.assertEqual([w['code'] for w in page['warnings']], ['length', 'repetition'])
        self.assertIn('立面 3133×625', page['text'])
        self.assertEqual(page['text'].count('前沿直段 3073'), 1)

    def test_mock_mode_layout(self):
        layout = self.adm('POST', '/api/admin/models', dict(
            name='版面分析服务', protocol='paddlex_layout', base_url='http://127.0.0.1:9', model='x'))['model']
        self.adm('PUT', '/api/admin/settings', dict(values=dict(layout_model_id=layout['id']), reset=[]))
        doc = self.create('mock.png', '未分类', layout=True)
        self.upload(doc)
        page = self.settle(doc)['pages'][0]
        self.assertEqual(page['model_label'], '模拟模式 · 版面分析')
        self.assertEqual(len(page['regions']), 3)


class LayoutMigrationTest(unittest.TestCase):
    @sqlite_only
    def test_v9_sqlite_rebuilds_protocol_check_and_keeps_rows(self):
        with tempfile.TemporaryDirectory() as folder:
            database(self, folder).close()
            conn = sqlite3.connect(str(Path(folder) / 'ocr.db'))
            sql = conn.execute("SELECT sql FROM sqlite_master WHERE name='model_profiles'").fetchone()[0]
            old = sql.replace("'anthropic','paddlex_layout'", "'anthropic'").replace('model_profiles', 'mp_old', 1)
            conn.execute(old)
            conn.execute('DROP TABLE model_profiles')
            conn.execute('ALTER TABLE mp_old RENAME TO model_profiles')
            for table, column in (('categories', 'layout_mode'), ('documents', 'layout_mode'),
                                  ('documents', 'layout_source')):
                conn.execute('ALTER TABLE {} DROP COLUMN {}'.format(table, column))
            conn.execute("INSERT INTO model_profiles(id,name,protocol,base_url,model,prompt,max_tokens) "
                         "VALUES(7,'旧模型','openai','http://127.0.0.1:1','m','p',64)")
            conn.execute('UPDATE schema_version SET version=9')
            conn.commit()
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("UPDATE model_profiles SET protocol='paddlex_layout' WHERE id=7")
            conn.close()
            for _ in range(2):
                db = database(self, folder)
                try:
                    self.assertEqual(db.one('SELECT version FROM schema_version')['version'], 13)
                    self.assertEqual(db.one('SELECT name FROM model_profiles WHERE id=7')['name'], '旧模型')
                    db.execute("UPDATE model_profiles SET protocol='paddlex_layout' WHERE id=7")
                    db.execute("UPDATE model_profiles SET protocol='openai' WHERE id=7")
                    self.assertIn('layout_mode', {r['name'] for r in db.query('PRAGMA table_info(categories)')})
                finally:
                    db.close()


if __name__ == '__main__':
    unittest.main()
