"""按九类材料生成虚构测试图与标准答案。内容全部虚构，不含真实单位、人员或账号。

每类两张：clean（清晰电子版）与 scan（模拟扫描：轻微旋转、模糊、噪点、JPEG 压缩）。
标准答案按阅读顺序逐行给出；表格每行的单元格以空格分隔。key 为必须识别正确的关键字段。
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONTS = Path('C:/Windows/Fonts')
W, H = 1654, 2339  # A4 @ 200dpi


def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / name), size)


@dataclass
class Page:
    code: str
    name: str
    lines: list[str] = field(default_factory=list)  # 标准答案
    key: list[str] = field(default_factory=list)  # 关键字段
    ignore: list[str] = field(default_factory=list)  # 印章文字：识别出来不扣分
    table: bool = False


class Canvas:
    def __init__(self, page: Page):
        self.page = page
        self.image = Image.new('RGB', (W, H), 'white')
        self.draw = ImageDraw.Draw(self.image)
        self.y = 140

    def text(self, value: str, size: int = 34, face: str = 'simsun.ttc', x: int | None = None,
             center: bool = False, gap: int = 18, record: bool = True) -> None:
        f = font(face, size)
        width = self.draw.textlength(value, font=f)
        left = (W - width) / 2 if center else (x if x is not None else 150)
        self.draw.text((left, self.y), value, fill='black', font=f)
        self.y += size + gap
        if record:
            self.page.lines.append(value)

    def paragraph(self, value: str, size: int = 32, indent: bool = True) -> None:
        """自动换行的段落；答案记整段（评分时去掉空白，换行位置不影响）。"""
        f = font('simsun.ttc', size)
        limit, line, first = W - 300, '', True
        text = ('\u3000\u3000' if indent else '') + value
        rows = []
        for char in text:
            if self.draw.textlength(line + char, font=f) > limit:
                rows.append(line)
                line = ''
            line += char
        rows.append(line)
        for row in rows:
            self.draw.text((150, self.y), row, fill='black', font=f)
            self.y += size + 14
        self.y += 10
        self.page.lines.append(value)
        del first

    def grid(self, rows: list[list[str]], widths: list[int], size: int = 28, height: int = 58,
             header: bool = True, align: list[str] | None = None) -> None:
        f, bold = font('simsun.ttc', size), font('simhei.ttf', size)
        left, top = 120, self.y
        for r, row in enumerate(rows):
            x = left
            for c, (cell, width) in enumerate(zip(row, widths)):
                self.draw.rectangle([x, top, x + width, top + height], outline='black', width=2)
                face = bold if header and r == 0 else f
                tw = self.draw.textlength(cell, font=face)
                side = (align or ['l'] * len(widths))[c]
                tx = x + width - tw - 12 if side == 'r' and r else x + 12 if side == 'l' else x + (width - tw) / 2
                self.draw.text((tx, top + (height - size) / 2 - 2), cell, fill='black', font=face)
                x += width
            top += height
            self.page.lines.append(' '.join(cell for cell in row if cell))
        self.y = top + 30
        self.page.table = True

    def stamp(self, label: str, cx: int, cy: int) -> None:
        """红色圆章（干扰项，不计入答案；识别出来也不扣分）。"""
        self.page.ignore.append(label)
        layer = Image.new('RGBA', (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        d.ellipse([cx - 130, cy - 130, cx + 130, cy + 130], outline=(210, 30, 30, 170), width=8)
        f = font('simhei.ttf', 30)
        d.text((cx - d.textlength(label, font=f) / 2, cy - 18), label, fill=(210, 30, 30, 170), font=f)
        d.text((cx - 20, cy - 90), '★', fill=(210, 30, 30, 170), font=font('simhei.ttf', 44))
        self.image = Image.alpha_composite(self.image.convert('RGBA'), layer).convert('RGB')
        self.draw = ImageDraw.Draw(self.image)


def certificate() -> tuple[Page, Canvas]:
    p = Page('certificate', '证照证件')
    c = Canvas(p)
    c.y = 220
    c.text('营 业 执 照', 72, 'simhei.ttf', center=True, gap=40)
    c.text('（副本）', 36, center=True, gap=60)
    for label, value in [('统一社会信用代码', '91110108MA01XQ7K3N'), ('名称', '北京虚构云图科技有限公司'),
                         ('类型', '有限责任公司（自然人投资或控股）'), ('法定代表人', '林晓舟'),
                         ('经营范围', '技术开发、技术咨询、技术服务；软件开发；数据处理'),
                         ('注册资本', '人民币伍佰万元整'), ('成立日期', '2019年03月18日'),
                         ('营业期限', '2019年03月18日至2049年03月17日'),
                         ('住所', '北京市海淀区虚构路88号3层301室')]:
        c.text(label + '：' + value, 36, gap=34)
    c.y += 80
    c.text('登记机关：北京市虚构区市场监督管理局', 34, x=820)
    c.text('2024年06月30日', 34, x=1060)
    c.stamp('虚构登记专用章', 1200, 1900)
    p.key = ['91110108MA01XQ7K3N', '北京虚构云图科技有限公司', '林晓舟', '人民币伍佰万元整', '2019年03月18日']
    return p, c


def bank_statement() -> tuple[Page, Canvas]:
    p = Page('bank_statement', '银行流水')
    c = Canvas(p)
    c.text('虚构银行 账户交易明细', 52, 'simhei.ttf', center=True, gap=40)
    c.text('户名：上海虚构贸易有限公司    账号：6222 0210 8899 1234 567', 30)
    c.text('币种：人民币    查询期间：2025-01-01 至 2025-01-31', 30, gap=30)
    rows = [['交易日期', '摘要', '收入', '支出', '余额', '对方户名']]
    balance, rnd = 286450.32, random.Random(7)
    names = ['杭州虚构物流有限公司', '虚构电力公司', '南京虚构材料厂', '个人转账-王明', '虚构税务局',
             '深圳虚构电子有限公司', '虚构物业管理处', '苏州虚构包装有限公司', '工资代发', '利息结算',
             '天津虚构机械有限公司', '虚构通信公司']
    memos = ['货款', '电费', '采购款', '往来款', '税款', '货款', '物业费', '包装费', '工资', '结息', '设备款', '话费']
    for i in range(12):
        income = i in (0, 5, 9)
        amount = round(rnd.uniform(800, 60000), 2)
        balance = round(balance + amount if income else balance - amount, 2)
        rows.append(['2025-01-%02d' % (2 + i * 2), memos[i], '{:,.2f}'.format(amount) if income else '',
                     '' if income else '{:,.2f}'.format(amount), '{:,.2f}'.format(balance), names[i]])
    c.grid(rows, [190, 150, 190, 190, 210, 450], align=['c', 'c', 'r', 'r', 'r', 'l'])
    c.text('本页收入合计：{}    本页支出合计：{}'.format(*[
        '{:,.2f}'.format(sum(float(r[k].replace(',', '')) for r in rows[1:] if r[k])) for k in (2, 3)]), 30)
    c.stamp('虚构银行业务章', 1300, 1750)
    p.key = ['6222 0210 8899 1234 567', rows[1][2], rows[6][2], rows[12][4], '杭州虚构物流有限公司']
    return p, c


def voucher() -> tuple[Page, Canvas]:
    p = Page('voucher', '票据凭证')
    c = Canvas(p)
    c.text('虚构省增值税电子普通发票', 50, 'simhei.ttf', center=True, gap=30)
    c.text('发票代码：044031900111    发票号码：28659013    开票日期：2025年02月14日', 28, gap=30)
    c.grid([['购买方', '名称：广州虚构文化传媒有限公司', '纳税人识别号：91440101MA5CQ8R21H'],
            ['销售方', '名称：成都虚构办公用品有限公司', '纳税人识别号：91510100MA6DJ4L90P']],
           [180, 640, 600], header=False)
    rows = [['货物或应税劳务名称', '规格型号', '单位', '数量', '单价', '金额', '税率', '税额'],
            ['*纸制品*复印纸', 'A4 70g', '箱', '20', '115.04', '2300.88', '13%', '299.12'],
            ['*文具*中性笔', '0.5mm', '盒', '50', '17.70', '885.00', '13%', '115.05'],
            ['*办公设备*碎纸机', 'S-208', '台', '2', '619.47', '1238.94', '13%', '161.06']]
    c.grid(rows, [330, 160, 90, 110, 150, 180, 110, 150], size=26, align=['l', 'c', 'c', 'r', 'r', 'r', 'c', 'r'])
    c.text('合计：金额 ¥4424.82    税额 ¥575.23', 30)
    c.text('价税合计（大写）：伍仟圆零伍分    （小写）¥5000.05', 32, gap=30)
    c.text('收款人：周敏    复核：陈立    开票人：赵小雨', 28)
    c.stamp('虚构发票专用章', 1300, 1500)
    p.key = ['28659013', '91440101MA5CQ8R21H', '2300.88', '¥5000.05', '伍仟圆零伍分']
    return p, c


def financial_statement() -> tuple[Page, Canvas]:
    p = Page('financial_statement', '财务报表')
    c = Canvas(p)
    c.text('资产负债表', 54, 'simhei.ttf', center=True, gap=26)
    c.text('编制单位：虚构精密制造股份有限公司    2024年12月31日    单位：元', 28, gap=30)
    rows = [['项目', '行次', '期末余额', '年初余额'],
            ['货币资金', '1', '12,845,630.18', '10,236,415.07'], ['应收票据', '2', '1,350,000.00', '980,000.00'],
            ['应收账款', '3', '8,764,215.40', '7,912,330.66'], ['预付款项', '4', '642,180.00', '533,900.00'],
            ['存货', '5', '15,320,876.92', '14,108,224.35'], ['流动资产合计', '6', '38,922,902.50', '33,770,870.08'],
            ['固定资产', '7', '24,680,331.27', '25,914,002.81'], ['无形资产', '8', '3,215,600.00', '3,480,250.00'],
            ['非流动资产合计', '9', '27,895,931.27', '29,394,252.81'],
            ['资产总计', '10', '66,818,833.77', '63,165,122.89'], ['短期借款', '11', '6,000,000.00', '8,000,000.00'],
            ['应付账款', '12', '9,431,276.55', '8,215,903.12'], ['负债合计', '13', '18,904,118.36', '19,632,550.48'],
            ['所有者权益合计', '14', '47,914,715.41', '43,532,572.41']]
    c.grid(rows, [420, 120, 420, 420], align=['l', 'c', 'r', 'r'])
    c.text('单位负责人：许志远    会计机构负责人：高宁', 28)
    p.key = ['12,845,630.18', '66,818,833.77', '63,165,122.89', '47,914,715.41', '15,320,876.92']
    return p, c


def contract() -> tuple[Page, Canvas]:
    p = Page('contract', '合同协议')
    c = Canvas(p)
    c.text('技术服务合同', 54, 'simhei.ttf', center=True, gap=26)
    c.text('合同编号：XG-JS-2025-0317', 30, x=1000, gap=40)
    c.text('甲方（委托方）：武汉虚构数字科技有限公司', 32)
    c.text('乙方（服务方）：西安虚构信息技术有限公司', 32, gap=30)
    c.paragraph('甲乙双方经友好协商，就甲方委托乙方提供数据平台运维服务事宜，依据《中华人民共和国民法典》'
                '及相关法律法规，签订本合同，以资共同遵守。')
    c.text('第一条 服务内容', 34, 'simhei.ttf')
    c.paragraph('乙方负责甲方数据平台的日常巡检、故障处理、版本升级与安全加固，服务期间每月提交一次运维报告。')
    c.text('第二条 服务期限', 34, 'simhei.ttf')
    c.paragraph('服务期限自2025年4月1日起至2026年3月31日止，共计十二个月。')
    c.text('第三条 服务费用及支付方式', 34, 'simhei.ttf')
    c.paragraph('本合同服务费用总额为人民币叁拾陆万元整（¥360,000.00），甲方按季度支付，每季度支付人民币玖万元整'
                '（¥90,000.00），于每季度首月十日前支付至乙方指定账户。')
    c.text('第四条 违约责任', 34, 'simhei.ttf')
    c.paragraph('任何一方违反本合同约定的，应向守约方支付合同总额百分之五的违约金；造成损失的，还应赔偿相应损失。')
    p.key = ['XG-JS-2025-0317', '武汉虚构数字科技有限公司', '¥360,000.00', '2026年3月31日', '百分之五']
    return p, c


def trade_document() -> tuple[Page, Canvas]:
    p = Page('trade_document', '贸易单据')
    c = Canvas(p)
    c.text('COMMERCIAL INVOICE', 56, 'arial.ttf', center=True, gap=40)
    for value in ['Invoice No.: FIC-2025-0862        Date: Mar. 06, 2025',
                  'Seller: NINGBO FICTIONAL HOME PRODUCTS CO., LTD.',
                  'Buyer: SAMPLE RETAIL TRADING LLC, DUBAI, UAE',
                  'Port of Loading: NINGBO, CHINA    Port of Discharge: JEBEL ALI, UAE',
                  'Terms of Payment: T/T 30% DEPOSIT, 70% BEFORE SHIPMENT    Incoterms: FOB NINGBO']:
        c.text(value, 30, 'arial.ttf', gap=22)
    c.y += 10
    rows = [['Item', 'Description', 'HS Code', 'Qty (PCS)', 'Unit Price (USD)', 'Amount (USD)'],
            ['1', 'Stainless Steel Vacuum Flask 500ml', '9617001100', '2,400', '3.85', '9,240.00'],
            ['2', 'Glass Food Container Set 3pcs', '7013370090', '1,800', '5.20', '9,360.00'],
            ['3', 'Silicone Kitchen Utensil 5pcs', '3924100000', '3,000', '2.65', '7,950.00']]
    c.grid(rows, [90, 520, 190, 170, 220, 220], size=26, align=['c', 'l', 'c', 'r', 'r', 'r'])
    c.text('TOTAL: 7,200 PCS    USD 26,550.00', 32, 'arial.ttf')
    c.text('SAY TOTAL US DOLLARS TWENTY SIX THOUSAND FIVE HUNDRED AND FIFTY ONLY.', 28, 'arial.ttf')
    p.key = ['FIC-2025-0862', '9617001100', '9,360.00', 'USD 26,550.00', 'JEBEL ALI']
    return p, c


def business_form() -> tuple[Page, Canvas]:
    p = Page('business_form', '业务表单')
    c = Canvas(p)
    c.text('单位银行结算账户开户申请书', 50, 'simhei.ttf', center=True, gap=40)
    rows = [['存款人名称', '重庆虚构环保科技有限公司', '电话', '023-6688 1520'],
            ['地址', '重庆市渝北区虚构大道1001号', '邮编', '401120'],
            ['存款人类别', '企业法人', '组织机构代码', 'MA60QX2B-7'],
            ['法定代表人', '郑凯文', '证件种类', '居民身份证'],
            ['证件号码', '500112198807150016', '行业分类', '科学研究和技术服务业'],
            ['注册资金', '人民币贰仟万元', '经营范围', '环保技术开发与咨询'],
            ['账户性质', '基本存款账户', '资金性质', '自有资金'],
            ['开户银行', '虚构银行重庆渝北支行', '申请日期', '2025年05月20日']]
    c.grid(rows, [250, 520, 230, 420], size=27, height=70, header=False)
    c.text('以下栏目由开户银行审核后填写：', 30, gap=24)
    c.text('☑ 资料齐全    ☐ 资料不全    经办人：吴佳    主管：钱宇', 30)
    c.stamp('虚构银行受理章', 1250, 1600)
    p.key = ['重庆虚构环保科技有限公司', '500112198807150016', '023-6688 1520', '基本存款账户', '2025年05月20日']
    return p, c


def general_document() -> tuple[Page, Canvas]:
    p = Page('general_document', '通用文档')
    c = Canvas(p)
    c.text('虚构市数据管理局', 50, 'simhei.ttf', center=True, gap=20)
    c.text('关于开展2025年度公共数据质量评估工作的通知', 40, 'simhei.ttf', center=True, gap=20)
    c.text('虚数〔2025〕17号', 30, center=True, gap=40)
    c.text('各区数据管理部门、市直各单位：', 32)
    c.paragraph('为进一步提升公共数据质量，推动数据资源高效共享，根据《虚构市公共数据管理办法》，'
                '决定在全市范围内开展2025年度公共数据质量评估工作。现将有关事项通知如下。')
    c.text('一、评估范围', 34, 'simhei.ttf')
    c.paragraph('本次评估覆盖市级公共数据目录中已发布的全部数据资源，重点评估数据的完整性、准确性、'
                '一致性和时效性。')
    c.text('二、时间安排', 34, 'simhei.ttf')
    c.paragraph('各单位于2025年7月15日前完成自评并报送评估材料，市数据管理局于8月31日前完成复核并通报结果。')
    c.text('三、联系方式', 34, 'simhei.ttf')
    c.paragraph('联系人：孙一帆，联系电话：0571-8765 4321。')
    c.y += 40
    c.text('虚构市数据管理局', 32, x=1080)
    c.text('2025年6月10日', 32, x=1100)
    c.stamp('虚构市数据管理局', 1250, c.y - 60)
    p.key = ['虚数〔2025〕17号', '2025年7月15日', '8月31日', '孙一帆', '0571-8765 4321']
    return p, c


def other() -> tuple[Page, Canvas]:
    p = Page('other', '其他材料')
    c = Canvas(p)
    c.text('情况说明', 56, 'simkai.ttf', center=True, gap=50)
    for value in ['致虚构银行杭州分行：',
                  '我司因财务人员变动，原预留印鉴需变更，',
                  '特此申请自2025年8月1日起启用新印鉴，',
                  '原印鉴同时作废。由此产生的一切责任由我司承担。',
                  '附件：新印鉴卡一份、营业执照复印件一份。',
                  '经办人：何晓峰    电话：13800001234']:
        c.text(value, 40, 'simkai.ttf', gap=36)
    c.y += 80
    c.text('杭州虚构茶业有限公司', 40, 'simkai.ttf', x=950)
    c.text('二〇二五年七月二十日', 40, 'simkai.ttf', x=980)
    c.stamp('杭州虚构茶业有限公司', 1180, c.y - 80)
    p.key = ['2025年8月1日', '何晓峰', '13800001234', '杭州虚构茶业有限公司', '新印鉴卡一份']
    return p, c


BUILDERS = [certificate, bank_statement, voucher, financial_statement, contract, trade_document,
            business_form, general_document, other]


def scanned(image: Image.Image, seed: int) -> Image.Image:
    rnd = random.Random(seed)
    image = image.rotate(rnd.uniform(-1.2, 1.2), resample=Image.BICUBIC, expand=False, fillcolor='white')
    image = image.filter(ImageFilter.GaussianBlur(0.9))
    noise = Image.effect_noise(image.size, 18).convert('RGB')
    image = Image.blend(image, noise, 0.06)
    tint = Image.new('RGB', image.size, (246, 242, 230))
    return Image.blend(image, tint, 0.18)


def generate(folder: Path) -> list[dict]:
    folder.mkdir(parents=True, exist_ok=True)
    random.seed(20251206)
    items = []
    for index, builder in enumerate(BUILDERS, 1):
        page, canvas = builder()
        for variant in ('clean', 'scan'):
            name = '{:02d}-{}-{}.{}'.format(index, page.code, variant, 'png' if variant == 'clean' else 'jpg')
            image = canvas.image if variant == 'clean' else scanned(canvas.image, index)
            if variant == 'clean':
                image.save(folder / name, optimize=True)
            else:
                image.save(folder / name, quality=82)
            items.append(dict(file=name, code=page.code, category=page.name, variant=variant,
                              table=page.table, key=page.key, ignore=page.ignore, truth='\n'.join(page.lines)))
    return items
