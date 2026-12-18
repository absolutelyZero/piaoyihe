#!/usr/bin/env python3
"""
生成 OCR 解析测试用的脱敏合成票据图片

功能描述:
    用 PIL 绘制 7 类票种的合成图片（全部为虚构数据，不含任何真实票据信息），
    输出到 tests/fixtures/ocr/。这些图片仅用于验证「图片 → 本地 OCR → 字段解析」
    链路的字段准确率基线，不替代真实票据样本。

用法:
    python scripts/generate_ocr_fixtures.py
"""

import os
import sys

from PIL import Image, ImageDraw, ImageFont

OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       'tests', 'fixtures', 'ocr')

FONT_CANDIDATES = [
    '/System/Library/Fonts/Hiragino Sans GB.ttc',
    '/System/Library/Fonts/PingFang.ttc',
    '/System/Library/Fonts/STHeiti Medium.ttc',
    '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
    'C:/Windows/Fonts/msyh.ttc',
    'C:/Windows/Fonts/simhei.ttf',
]


def _load_font(size):
    for path in FONT_CANDIDATES:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def render_invoice(filename, lines, size=(1200, 800)):
    """按行绘制票据图片：lines 为 (文本, 字号, 左边距, 上边距) 元组列表"""
    img = Image.new('RGB', size, 'white')
    draw = ImageDraw.Draw(img)
    for text, font_size, x, y in lines:
        draw.text((x, y), text, fill=(20, 20, 20), font=_load_font(font_size))
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, filename)
    img.save(path, 'PNG')
    return path


def build_all():
    paths = []
    # 1. 增值税普通发票（含税/不含税/税额/大写互证）
    paths.append(render_invoice('vat_common.png', [
        ('电子发票（普通发票）', 34, 360, 40),
        ('发票号码：24312000000012345678', 24, 680, 110),
        ('开票日期：2026年03月15日', 24, 680, 150),
        ('购买方信息', 24, 70, 230),
        ('名称：北京星河科技有限公司', 26, 110, 270),
        ('销售方信息', 24, 660, 230),
        ('名称：上海云帆信息技术有限公司', 26, 700, 270),
        ('项目名称', 24, 110, 360),
        ('*信息技术服务*软件服务', 26, 110, 400),
        ('金额', 24, 700, 360),
        ('1000.00', 26, 700, 400),
        ('税率/征收率', 24, 860, 360),
        ('6%', 26, 900, 400),
        ('税额', 24, 1000, 360),
        ('60.00', 26, 1000, 400),
        ('价税合计（大写）', 26, 110, 560),
        ('壹仟零陆拾圆整', 28, 380, 558),
        ('（小写）¥1060.00', 28, 760, 558),
    ]))

    # 2. 铁路电子客票（火车票）
    paths.append(render_invoice('train_ticket.png', [
        ('铁路电子客票', 34, 400, 40),
        ('发票号码：26111000000087654321', 24, 640, 110),
        ('开票日期：2026年04月20日', 24, 640, 150),
        ('北京南站', 32, 120, 280),
        ('G1', 32, 520, 280),
        ('上海虹桥站', 32, 760, 280),
        ('2026年04月20日 08:00开', 24, 120, 360),
        ('票价：¥553.00', 30, 120, 460),
        ('乘车人：张伟', 26, 120, 540),
        ('席位：二等座 05车12A号', 24, 120, 600),
    ], size=(1100, 700)))

    # 3. 航空运输电子客票行程单（飞机票）
    paths.append(render_invoice('flight_ticket.png', [
        ('航空运输电子客票行程单', 32, 300, 40),
        ('发票号码：26121000000011223344', 24, 660, 110),
        ('开票日期：2026年05月08日', 24, 660, 150),
        ('旅客姓名：李娜', 26, 100, 250),
        ('航班号：CA1501', 26, 500, 250),
        ('票价：1200.00', 26, 100, 360),
        ('民航发展基金：50.00', 26, 100, 420),
        ('燃油附加费：0.00', 26, 100, 480),
        ('合计：¥1250.00', 30, 100, 570),
    ], size=(1100, 700)))

    # 4. 出租车发票
    paths.append(render_invoice('taxi_invoice.png', [
        ('出租车发票', 34, 420, 40),
        ('发票号码：26131000000055667788', 24, 640, 110),
        ('开票日期：2026年06月12日', 24, 640, 150),
        ('车牌号：京B12345', 26, 120, 280),
        ('金额：¥36.50', 32, 120, 380),
        ('里程：12.5公里', 24, 120, 470),
    ], size=(1100, 650)))

    # 5. 定额发票
    paths.append(render_invoice('fixed_amount.png', [
        ('定额发票', 34, 460, 40),
        ('发票号码：26141000000099887766', 24, 640, 110),
        ('开票日期：2026年07月01日', 24, 640, 150),
        ('发票金额：¥50.00', 32, 120, 300),
        ('大写：伍拾圆整', 28, 120, 390),
    ], size=(1100, 650)))

    # 6. 通行费发票（含税额与价税合计）
    paths.append(render_invoice('toll_invoice.png', [
        ('通行费发票', 34, 440, 40),
        ('发票号码：26151000000044556677', 24, 640, 110),
        ('开票日期：2026年08月09日', 24, 640, 150),
        ('入口：北京', 26, 120, 260),
        ('出口：天津', 26, 500, 260),
        ('金额：100.00', 26, 120, 360),
        ('税率/征收率：3%', 26, 420, 360),
        ('税额：3.00', 26, 720, 360),
        ('价税合计（大写）：壹佰零叁圆整', 26, 120, 480),
        ('（小写）¥103.00', 30, 720, 478),
    ], size=(1100, 700)))

    # 7. 机动车销售统一发票
    paths.append(render_invoice('vehicle_invoice.png', [
        ('机动车销售统一发票', 34, 360, 40),
        ('发票号码：26161000000033445566', 24, 680, 110),
        ('开票日期：2026年09月10日', 24, 680, 150),
        ('购买方信息', 24, 70, 230),
        ('名称：杭州明远贸易有限公司', 26, 110, 270),
        ('销售方信息', 24, 660, 230),
        ('名称：杭州汽车销售服务有限公司', 26, 700, 270),
        ('金额：120000.00', 26, 110, 400),
        ('税额：15600.00', 26, 110, 460),
        ('价税合计（大写）：壹拾叁万伍仟陆佰圆整', 26, 110, 560),
        ('（小写）¥135600.00', 30, 760, 558),
    ]))

    return paths


if __name__ == '__main__':
    for p in build_all():
        print(p)
