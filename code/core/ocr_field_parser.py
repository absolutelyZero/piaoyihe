#!/usr/bin/env python3
"""
OCR 发票字段解析模块（纯函数）

功能描述:
    把本地 OCR 识别结果（文本 + 带坐标/置信度的词块）解析为既有发票字段：
    金额、税额、开票日期、发票号码、买方名称、销方名称、票种等。
    采用「文本正则优先 + 坐标区域回退」策略，并对金额做一致性校验
    （含税 = 不含税 + 税额、中文大写金额互证）。

设计约束:
    - 本模块只做纯计算，不依赖 Qt / 网络 / 文件系统，便于单元测试。
    - 不修改既有文字层 extractor 的行为，结果仅通过附加键
      `_source` / `_confidence` / `_needs_review` / `_ocr_evidence` 暴露可信度。
    - 参考项目 erma0/fapiao-print 的 src/ocr.js 思路（MIT），以 Python 重写。
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from .invoice_extractors.base import iter_company_names


# 置信度低于该阈值的关键字段视为不可信：留空并标记需核对
DEFAULT_FIELD_CONFIDENCE = 0.5

# 金额一致性校验容差（元）
AMOUNT_TOLERANCE = 0.02

# 常见有效税率（用于反算校验）
VALID_RATES = (0.0, 0.01, 0.03, 0.05, 0.06, 0.09, 0.13)

# 中文大写金额字符
_CN_DIGITS = {
    '零': 0, '〇': 0, '一': 1, '壹': 1, '二': 2, '贰': 2, '两': 2, '三': 3,
    '叁': 3, '四': 4, '肆': 4, '五': 5, '伍': 5, '六': 6, '陆': 6, '七': 7,
    '柒': 7, '八': 8, '捌': 8, '九': 9, '玖': 9,
}
_CN_UNITS = {'十': 10, '拾': 10, '百': 100, '佰': 100, '千': 1000, '仟': 1000}
_CN_BIG = {'万': 10000, '萬': 10000, '亿': 100000000, '億': 100000000}
_CN_DIGIT_CHARS = ''.join(_CN_DIGITS)
_CN_CHARS = _CN_DIGIT_CHARS + ''.join(_CN_UNITS) + ''.join(_CN_BIG) + '圆元角分整正'

# 公司名后缀（用于坐标回退时判断词块是否像公司名）
_COMPANY_SUFFIX_RE = re.compile(
    r'(?:股份有限公司|有限责任公司|有限公司|分公司|旅行社|集团公司|集团|'
    r'宾馆|酒店|饭店|经营部|租赁部|合作社|事务所|研究院|医院|中心|厂|店)$'
)

# 不应被当作公司名的文本
_NAME_EXCLUDE = (
    '发票', '税务局', '监制', '银行', '支行', '分行', '信用社', '信用代码',
    '识别号', '校验码', '机器编号', '密码区', '下载', '查验', '打印次数',
)

# 标签截断：公司名后面紧跟着这些标签时截断
_NAME_STOP_RE = re.compile(
    r'(?:销售方|购买方|名称|统一社会信用代码|纳税人识别号|地址|电话|开户行|'
    r'账号|备注|开票人|收款人|复核)'
)


def _fullwidth_to_halfwidth(text: str) -> str:
    """全角数字/字母转半角，并归一化常见全角标点。"""
    out = []
    for ch in text:
        code = ord(ch)
        if 0xFF10 <= code <= 0xFF19 or 0xFF21 <= code <= 0xFF3A or 0xFF41 <= code <= 0xFF5A:
            out.append(chr(code - 0xFEE0))
        elif ch == '％':
            out.append('%')
        elif ch == '．':
            out.append('.')
        elif ch == '￥':
            out.append('¥')
        else:
            out.append(ch)
    return ''.join(out)


def normalize_currency(text: str) -> str:
    """
    修正 OCR 对货币符号的常见错读

    例如 `¥¥72.68`、`1¥72.68`、`价税合计1317.00`（¥ 被读成 1）。
    """
    if not text:
        return ''
    text = text.replace('￥', '¥')
    # 连续多个 ¥ 合并为一个
    text = re.sub(r'¥\s*¥+', '¥', text)
    # 1¥72.68 → ¥172.68
    text = re.sub(r'(?<![\d.])1\s*¥\s*(\d{2,3}\.\d{2})', r'¥1\1', text)
    # 价税合计1317.00 → 价税合计¥317.00（仅在 ¥ 丢失且为 1 + 3 位以上整数 + 两位小数时纠正）
    text = re.sub(
        r'(价税合计\s*(?:[（(]?\s*小写\s*[)）]?\s*)?[:：]?\s*)1(\d{3,}\.\d{2})',
        r'\1¥\2', text,
    )
    return text


def normalize_text(text: str) -> str:
    """
    归一化 OCR 文本：全角转半角、合并汉字/数字间多余空白与换行、修复小数点空格。
    """
    if not text:
        return ''
    text = _fullwidth_to_halfwidth(text)
    text = normalize_currency(text)

    # 修复数字内空格/换行：`176. 99` → `176.99`、`1 234.56` → `1234.56`
    for _ in range(3):
        text = re.sub(r'(?<=\d)\.\s+(?=\d)', '.', text)
        text = re.sub(r'(?<=\d)\s*\.\s*(?=\d)', '.', text)
        text = re.sub(r'(?<=\d)\s*,\s*(?=\d{3}(?:\D|$))', ',', text)

    # 折叠汉字之间的空白（同一行内；保留换行，供按行匹配）
    for _ in range(5):
        new = re.sub(r'(?<=[\u4e00-\u9fff])[ \t\u3000]+(?=[\u4e00-\u9fff])', '', text)
        if new == text:
            break
        text = new

    # 折叠数字/金额符号/大写金额字符之间的换行
    for _ in range(10):
        new = re.sub(r'(?<=[\d.,¥])[\r\n]+(?=[\d.,¥])', '', text)
        new = re.sub(rf'(?<=[{_CN_CHARS}])[\r\n]+(?=[{_CN_CHARS}])', '', new)
        if new == text:
            break
        text = new

    # 金额与紧随的税率粘连：`176.9913%` → `176.99 13%`
    text = re.sub(r'(\d\.\d{2})(\d{1,2}\s*%)', r'\1 \2', text)

    return text


def parse_amount(raw: Any) -> Optional[float]:
    """
    解析阿拉伯数字金额字符串

    支持千分位、¥ 前缀、负号；非法或非数字返回 None。
    """
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    s = str(raw).strip().replace(',', '').replace('¥', '').replace('￥', '').replace('元', '')
    s = s.replace(' ', '')
    m = re.search(r'-?\d+(?:\.\d+)?', s)
    if not m:
        return None
    try:
        value = float(m.group(0))
    except ValueError:
        return None
    return round(value, 2)


def parse_chinese_amount(text: str) -> Optional[float]:
    """
    解析中文大写金额（如「贰佰圆整」→ 200.00、「壹仟贰佰叁拾肆元伍角陆分」→ 1234.56）

    支持「壹贰叁…」与「一二三…」两套数字，以及 万/亿、角/分、整/正。
    解析不到有效金额时返回 None。
    """
    if not text:
        return None
    s = re.sub(r'\s+', '', str(text))
    if not s:
        return None
    # 只保留大写金额字符，避免混入其它文本
    cleaned = ''.join(ch for ch in s if ch in _CN_CHARS)
    if not cleaned:
        return None

    # 拆分整数部分与小数（角/分）部分
    yuan_split = re.split(r'[圆元]', cleaned, maxsplit=1)
    integer_part = yuan_split[0]
    fraction_part = yuan_split[1] if len(yuan_split) > 1 else ''
    has_yuan = len(yuan_split) > 1

    def _parse_integer(part: str) -> int:
        total = 0
        section = 0
        number = 0
        for ch in part:
            if ch in _CN_DIGITS:
                number = _CN_DIGITS[ch]
            elif ch in _CN_UNITS:
                if number == 0:
                    number = 1
                section += number * _CN_UNITS[ch]
                number = 0
            elif ch in _CN_BIG:
                section += number
                number = 0
                unit = _CN_BIG[ch]
                if unit >= 100000000:
                    total = (total + section) * unit
                else:
                    total += section * unit
                section = 0
        return total + section + number

    if has_yuan:
        integer_value = _parse_integer(integer_part)
        # 角 / 分
        jiao = 0
        fen = 0
        m = re.search(rf'([{_CN_DIGIT_CHARS}])角', fraction_part)
        if m:
            jiao = _CN_DIGITS[m.group(1)]
        m = re.search(rf'([{_CN_DIGIT_CHARS}])分', fraction_part)
        if m:
            fen = _CN_DIGITS[m.group(1)]
        if integer_value == 0 and jiao == 0 and fen == 0:
            return None
        return round(integer_value + jiao / 10.0 + fen / 100.0, 2)

    # 没有「圆/元」：可能整串是「伍角陆分」或纯整数「贰佰」
    if '角' in cleaned or '分' in cleaned:
        jiao = 0
        fen = 0
        m = re.search(rf'([{_CN_DIGIT_CHARS}])角', cleaned)
        if m:
            jiao = _CN_DIGITS[m.group(1)]
        m = re.search(rf'([{_CN_DIGIT_CHARS}])分', cleaned)
        if m:
            fen = _CN_DIGITS[m.group(1)]
        if jiao == 0 and fen == 0:
            return None
        return round(jiao / 10.0 + fen / 100.0, 2)

    value = _parse_integer(cleaned)
    if value == 0 and not any(ch in _CN_DIGITS and _CN_DIGITS[ch] == 0 for ch in cleaned):
        return None
    if value == 0:
        return None
    return round(float(value), 2)


def detect_invoice_type(text: str) -> Tuple[str, str]:
    """
    根据票面文本识别票种

    返回值:
        (invoice_type 展示值, invoice_type_key 票种标识)
    """
    t = text or ''
    if any(k in t for k in ('航空运输电子客票行程单', '电子客票行程单')) or (
        '民航发展基金' in t and '电子客票号' in t
    ):
        return '飞机票', 'flight_ticket'
    if any(k in t for k in ('铁路电子客票', '火车票', '中国铁路', '铁路客票')):
        return '火车票', 'train_ticket'
    if any(k in t for k in ('出租车', '出租汽车', '的士')):
        return '出租车发票', 'taxi_invoice'
    if '二手车销售统一发票' in t or '二手车发票' in t:
        return '二手车发票', 'vehicle_invoice'
    if any(k in t for k in ('机动车销售统一发票', '机动车发票', '车辆销售')):
        return '机动车发票', 'vehicle_invoice'
    if '定额发票' in t:
        return '定额发票', 'fixed_amount_invoice'
    if any(k in t for k in ('通行费', '收费公路', 'ETC', '过路费')):
        return '通行费发票', 'toll_invoice'
    if any(k in t for k in ('增值税专用发票', '电子专用发票', '专用发票')):
        return '专票', 'vat_invoice'
    return '普票', 'vat_invoice'


def parse_invoice_code(text: str) -> Tuple[str, str]:
    """
    提取发票号码

    返回值:
        (发票号码, 命中的原始片段)
    """
    if not text:
        return '', ''
    # 1) 标签在前：发票号码：26337000000673846754（允许数字间空格）
    m = re.search(r'发票号码\s*[:：]?\s*([0-9][0-9\s]{7,24}[0-9])', text)
    if m:
        digits = re.sub(r'\s+', '', m.group(1))
        if 8 <= len(digits) <= 20:
            return digits, m.group(0)
    # 2) 号码在标签左侧（右对齐版式）
    m = re.search(r'(?<!\d)(\d{8,20})(?!\d)[^\n]{0,40}发票号码', text)
    if m:
        return m.group(1), m.group(0)
    # 3) 逐行扫描 20 位数字，排除识别号/银行账号等干扰
    excluded = ('银行', '开户', '纳税人识别号', '统一社会信用代码', '信用代码')
    for line in text.splitlines():
        if any(k in line for k in excluded):
            continue
        m = re.search(r'(?<!\d)(\d{20})(?!\d)', line)
        if m:
            return m.group(1), line
    return '', ''


def parse_invoice_date(text: str) -> Tuple[str, str]:
    """
    提取开票日期，返回 (YYYY-MM-DD, 命中的原始片段)
    """
    if not text:
        return '', ''

    def _valid(y: int, mth: int, day: int) -> bool:
        return 2018 <= y <= 2035 and 1 <= mth <= 12 and 1 <= day <= 31

    # 优先「开票日期」标签附近
    label_pat = r'开票日期\s*[:：]?\s*(\d{4})\s*[年\-/.]\s*(\d{1,2})\s*[月\-/.]\s*(\d{1,2})\s*日?'
    m = re.search(label_pat, text)
    if m:
        y, mth, day = (int(x) for x in m.groups())
        if _valid(y, mth, day):
            return f'{y:04d}-{mth:02d}-{day:02d}', m.group(0)

    # 任意位置日期
    patterns = [
        r'(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日?',
        r'(\d{4})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*(\d{1,2})',
    ]
    for pat in patterns:
        for m in re.finditer(pat, text):
            y, mth, day = (int(x) for x in m.groups())
            if _valid(y, mth, day):
                return f'{y:04d}-{mth:02d}-{day:02d}', m.group(0)
    return '', ''


def parse_product_type(text: str) -> str:
    """提取商品类型/服务名称（与既有 extractor 口径一致）。"""
    if not text:
        return ''
    # 星号包裹的税收分类（如 *汽油*95号…）最可靠
    m = re.search(r'\*([^*\n]{1,20})\*', text)
    if m:
        value = m.group(1).strip()
        if len(value) > 1:
            return value[:20]
    patterns = [
        r'货物或应税劳务.*?名\s*称\s*[:：]\s*([^\n]+)',
        r'项目名称\s*[:：]\s*([^\n]+)',
        r'商品名称\s*[:：]\s*([^\n]+)',
        r'服务名称\s*[:：]\s*([^\n]+)',
    ]
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            value = m.group(1).strip().replace('*', '').strip()
            if value:
                return value[:20]
    return ''


def _clean_name(raw: str) -> str:
    """清洗公司名候选：截断标签/信用代码/日期，过滤非公司名文本。"""
    if not raw:
        return ''
    s = re.sub(r'\s+', '', str(raw))
    s = s.lstrip(':：')
    # 去掉前导标签残余
    for prefix in ('购买方信息', '销售方信息', '购买方名称', '销售方名称', '购买方', '销售方', '名称'):
        if s.startswith(prefix) and len(s) > len(prefix):
            s = s[len(prefix):]
            s = s.lstrip(':：')
    # 截断到下一个标签
    m = _NAME_STOP_RE.search(s)
    if m and m.start() >= 2:
        s = s[:m.start()]
    # 截断尾部 15~20 位信用代码/数字
    s = re.sub(r'[0-9A-Za-z]{15,20}$', '', s)
    # 去掉尾部日期
    s = re.sub(r'\d{4}[-年./]\d{1,2}[-月./]\d{1,2}日?$', '', s)
    s = s.strip('：:，,。.、')
    if len(s) < 4 or len(s) > 60:
        return ''
    if any(tok in s for tok in _NAME_EXCLUDE):
        return ''
    if not _COMPANY_SUFFIX_RE.search(s):
        return ''
    return s


def _extract_words(result: Dict[str, Any]) -> List[Dict[str, Any]]:
    """把 OCR 结果中的 lines/words 展平为词块列表。"""
    words: List[Dict[str, Any]] = []
    for line in result.get('lines', []) or []:
        line_conf = float(line.get('confidence', 0.0) or 0.0)
        for w in line.get('words', []) or []:
            text = str(w.get('text', '') or '').strip()
            if not text:
                continue
            words.append({
                'text': text,
                'x': float(w.get('x', 0) or 0),
                'y': float(w.get('y', 0) or 0),
                'w': float(w.get('w', 0) or 0),
                'h': float(w.get('h', 0) or 0),
                'confidence': float(w.get('confidence', line_conf) or line_conf),
            })
    return words


def _words_region_text(words: List[Dict[str, Any]], region: str,
                       img_w: float, img_h: float) -> str:
    """按坐标区域筛选词块并按行拼接为文本。"""
    if not words or img_w <= 0 or img_h <= 0:
        return ''
    selected = []
    for w in words:
        nx = (w['x'] + w['w'] / 2) / img_w
        ny = (w['y'] + w['h'] / 2) / img_h
        if region == 'buyer' and ny < 0.6 and nx < 0.5:
            selected.append(w)
        elif region == 'seller' and ny < 0.6 and nx >= 0.5:
            selected.append(w)
        elif region == 'amount' and 0.55 <= ny <= 0.95:
            selected.append(w)
    selected.sort(key=lambda w: (round(w['y'] / 12), w['x']))
    return '\n'.join(w['text'] for w in selected)


def _extract_names(text: str, words: List[Dict[str, Any]],
                   img_w: float, img_h: float) -> Tuple[str, str]:
    """
    提取购买方与销售方名称

    文本优先：收集「名称：xxx」/ 公司名出现顺序；坐标回退：按左右分栏归属。
    """
    buyer = ''
    seller = ''

    # 1) 显式「名称：」行，按出现顺序配对
    labeled = []
    for m in re.finditer(r'名\s*称\s*[:：]\s*([^\n]+)', text):
        name = _clean_name(m.group(1))
        if name and name not in labeled:
            labeled.append(name)
    if labeled:
        buyer = labeled[0]
        if len(labeled) >= 2:
            seller = labeled[1]

    # 2) 文本中的公司名按出现顺序兜底
    companies = iter_company_names(text)
    cleaned_companies = []
    for c in companies:
        cc = _clean_name(c)
        if cc and cc not in cleaned_companies:
            cleaned_companies.append(cc)
    if not buyer and cleaned_companies:
        buyer = cleaned_companies[0]
    if not seller:
        for c in cleaned_companies:
            if c != buyer:
                seller = c
                break

    # 3) 坐标回退：用表头位置确定左右分界，再取「名称」词块
    if (not buyer or not seller) and words:
        buyer_hdr = None
        seller_hdr = None
        for w in words:
            wt = w['text']
            if '购买方' in wt and buyer_hdr is None:
                buyer_hdr = w
            if '销售方' in wt and seller_hdr is None:
                seller_hdr = w
        if buyer_hdr and seller_hdr:
            boundary = ((buyer_hdr['x'] + buyer_hdr['w'] / 2) +
                        (seller_hdr['x'] + seller_hdr['w'] / 2)) / 2
        else:
            boundary = img_w / 2 if img_w > 0 else 0
        coord_buyer = ''
        coord_seller = ''
        for w in words:
            wt = w['text']
            m = re.search(r'名\s*称\s*[:：]\s*(.+)', wt)
            cand = m.group(1) if m else wt
            name = _clean_name(cand)
            if not name:
                continue
            cx = w['x'] + w['w'] / 2
            if cx < boundary and not coord_buyer:
                coord_buyer = name
            elif cx >= boundary and not coord_seller:
                coord_seller = name
        if not buyer and coord_buyer:
            buyer = coord_buyer
        if not seller and coord_seller:
            seller = coord_seller
        if not seller and coord_buyer and coord_buyer != buyer:
            seller = coord_buyer

    return buyer, seller


def _collect_amounts(text: str, words: List[Dict[str, Any]],
                     img_w: float, img_h: float) -> Dict[str, Any]:
    """
    收集金额相关候选并做一致性校验

    返回字典包含 total / pretax / tax / uppercase / rate / conflict / reasons / raw。
    """
    info: Dict[str, Any] = {
        'total': None, 'pretax': None, 'tax': None, 'uppercase': None,
        'rate': None, 'conflict': False, 'reasons': [], 'raw': {},
    }

    # 1) 价税合计（小写）总额
    total_patterns = [
        r'[（(]\s*小写\s*[)）][\s\S]{0,60}?¥\s*(-?\d[\d,]*(?:\.\d{1,2})?)',
        r'价税合计[^\n]{0,40}?¥\s*(-?\d[\d,]*(?:\.\d{1,2})?)',
        r'价税合计\s*[:：]?\s*(-?\d[\d,]*(?:\.\d{1,2})?)',
    ]
    for pat in total_patterns:
        m = re.search(pat, text)
        if m:
            val = parse_amount(m.group(1))
            if val is not None and val > 0:
                info['total'] = val
                info['raw']['total'] = m.group(0)
                break

    # 2) 大写金额
    upper_patterns = [
        rf'[（(]\s*大写\s*[)）]\s*[:：]?\s*([{_CN_CHARS}]+)',
        rf'大写\s*[:：]?\s*([{_CN_CHARS}]+)',
    ]
    for pat in upper_patterns:
        m = re.search(pat, text)
        if m:
            val = parse_chinese_amount(m.group(1))
            if val is not None and val > 0:
                info['uppercase'] = val
                info['raw']['uppercase'] = m.group(0)
                break

    # 3) 税率与税额（如 13% 23.01）；税率取整数百分比，避免粘连数字误匹配
    rate_tax = re.search(r'(?<!\d)(\d{1,2})\s*%\s*¥?\s*(-?\d[\d,]*\.\d{1,2})', text)
    if rate_tax:
        try:
            info['rate'] = float(rate_tax.group(1)) / 100.0
        except ValueError:
            info['rate'] = None
        tax_val = parse_amount(rate_tax.group(2))
        if tax_val is not None:
            info['tax'] = abs(tax_val)
            info['raw']['tax'] = rate_tax.group(0)

    # 3b) 独立税率标签（如「税率/征收率：3%」）
    if info['rate'] is None:
        m = re.search(r'(?:税率|征收率)[^%\n]{0,12}?(\d{1,2})\s*%', text)
        if m:
            try:
                info['rate'] = float(m.group(1)) / 100.0
            except ValueError:
                pass

    # 3c) 独立税额标签（如「税额：3.00」「税额：15600.00」）
    if info['tax'] is None:
        m = re.search(r'税\s*额\s*[:：]\s*¥?\s*(-?\d[\d,]*\.\d{1,2})', text)
        if m:
            tax_val = parse_amount(m.group(1))
            if tax_val is not None:
                info['tax'] = abs(tax_val)
                info['raw']['tax'] = m.group(0)

    # 3d) 独立不含税金额标签（如「金额：1000.00」；「价税合计」不命中）
    if info['pretax'] is None:
        m = re.search(r'(?:不含税金额|金额)\s*[:：]\s*¥?\s*(-?\d[\d,]*(?:\.\d{1,2})?)', text)
        if m:
            pre = parse_amount(m.group(1))
            if pre is not None and pre > 0:
                info['pretax'] = pre
                info['raw']['pretax'] = m.group(0)

    # 4) 合计行：合计 ¥176.99 ¥23.01（不含税 + 税额）
    if info['pretax'] is None or info['tax'] is None:
        m = re.search(
            r'合\s*计[^\n]*?¥\s*(-?\d[\d,]*(?:\.\d{1,2})?)[^\n]*?¥\s*(-?\d[\d,]*(?:\.\d{1,2})?)',
            text,
        )
        if m:
            pre = parse_amount(m.group(1))
            tax = parse_amount(m.group(2))
            if pre is not None and pre > 0:
                info['pretax'] = pre
                info['raw']['pretax'] = m.group(0)
            if tax is not None and info['tax'] is None:
                info['tax'] = abs(tax)
                info['raw']['tax'] = m.group(0)

    # 4b) 价税合计（大写）后无小写时：用大写作为总额（优先于通用标签兜底）
    if info['total'] is None and info['uppercase'] is not None:
        info['total'] = info['uppercase']
        info['raw']['total'] = 'uppercase'

    # 4c) 非增值税票种的总额标签（合计/总金额 → 票价/票款 → 金额），仅在总额缺失时兜底
    if info['total'] is None:
        for pat in (
            r'(?:合计|总金额)\s*[:：]\s*¥?\s*(-?\d[\d,]*(?:\.\d{1,2})?)',
            r'(?:合计|总金额)\s*¥\s*(-?\d[\d,]*(?:\.\d{1,2})?)',
            r'(?:票价|票款)\s*[:：]\s*¥?\s*(-?\d[\d,]*(?:\.\d{1,2})?)',
            r'(?:票价|票款)\s*¥\s*(-?\d[\d,]*(?:\.\d{1,2})?)',
            r'(?:金额)\s*[:：]\s*¥?\s*(-?\d[\d,]*(?:\.\d{1,2})?)',
        ):
            m = re.search(pat, text)
            if m:
                val = parse_amount(m.group(1))
                if val is not None and val > 0:
                    info['total'] = val
                    info['raw']['total'] = m.group(0)
                    break

    # 6) 由总额与税额反推不含税金额
    if info['pretax'] is None and info['total'] is not None and info['tax'] is not None:
        derived = round(info['total'] - info['tax'], 2)
        if derived >= 0:
            info['pretax'] = derived
            info['raw']['pretax'] = 'derived(total-tax)'

    # 7) 由总额与不含税金额反推税额
    if info['tax'] is None and info['total'] is not None and info['pretax'] is not None:
        derived_tax = round(info['total'] - info['pretax'], 2)
        if derived_tax >= 0:
            info['tax'] = derived_tax
            info['raw']['tax'] = 'derived(total-pretax)'

    # 8) 一致性校验
    reasons: List[str] = []
    if (info['total'] is not None and info['pretax'] is not None
            and info['tax'] is not None):
        if abs(info['total'] - (info['pretax'] + info['tax'])) > AMOUNT_TOLERANCE:
            reasons.append(
                f"含税金额 {info['total']:.2f} != 不含税 {info['pretax']:.2f} + 税额 {info['tax']:.2f}"
            )
    if info['total'] is not None and info['uppercase'] is not None:
        if abs(info['total'] - info['uppercase']) > AMOUNT_TOLERANCE:
            reasons.append(
                f"小写金额 {info['total']:.2f} 与大写金额 {info['uppercase']:.2f} 不一致"
            )
    # 税率校验（存在明确税率时）
    if (info['rate'] is not None and info['pretax'] and info['tax'] is not None
            and info['pretax'] > 0 and info['rate'] in VALID_RATES):
        expected = round(info['pretax'] * info['rate'], 2)
        if abs(info['tax'] - expected) > max(0.05, info['pretax'] * 0.005):
            reasons.append(
                f"税额 {info['tax']:.2f} 与税率 {info['rate'] * 100:.0f}% 计算值 {expected:.2f} 不符"
            )

    if reasons:
        info['conflict'] = True
        info['reasons'] = reasons
    return info


def _confidence_for(result: Dict[str, Any], needle: str,
                    default: float = 0.0) -> float:
    """在 OCR 结果中查找包含 needle 的词块，返回其最高置信度。"""
    if not needle:
        return default
    compact = re.sub(r'\s+', '', needle)
    best = None
    for line in result.get('lines', []) or []:
        line_conf = float(line.get('confidence', 0.0) or 0.0)
        for w in line.get('words', []) or []:
            wt = re.sub(r'\s+', '', str(w.get('text', '') or ''))
            if not wt:
                continue
            if compact and (compact in wt or wt in compact):
                conf = float(w.get('confidence', line_conf) or line_conf)
                best = conf if best is None else max(best, conf)
    if best is None:
        return default
    return best


def parse_ocr_result(result: Optional[Dict[str, Any]],
                     min_field_confidence: float = DEFAULT_FIELD_CONFIDENCE
                     ) -> Optional[Dict[str, Any]]:
    """
    解析 OCR 识别结果，输出发票字段字典

    参数:
        result: OCR 服务输出 `{text, lines, img_w, img_h}`
        min_field_confidence: 关键字段最低置信度，低于该值视为不可信

    返回值:
        dict or None: 识别不到任何可用字段时返回 None；否则返回字段字典，
        并附带 `_source='ocr'`、`_confidence`、`_needs_review`、`_ocr_evidence`。
    """
    if not isinstance(result, dict):
        return None
    raw_text = str(result.get('text', '') or '')
    text = normalize_text(raw_text)
    if not text.strip():
        return None

    words = _extract_words(result)
    img_w = float(result.get('img_w', 0) or 0)
    img_h = float(result.get('img_h', 0) or 0)

    # 全局平均置信度（作为字段置信度的兜底）
    confidences = [float(l.get('confidence', 0.0) or 0.0)
                   for l in result.get('lines', []) or []]
    overall_conf = round(sum(confidences) / len(confidences), 4) if confidences else 0.0

    invoice_type, type_key = detect_invoice_type(text)
    invoice_code, code_raw = parse_invoice_code(text)
    invoice_date, date_raw = parse_invoice_date(text)
    product_type = parse_product_type(text)

    # 名称：文本 + 坐标
    buyer_name, seller_name = _extract_names(text, words, img_w, img_h)

    # 金额
    amounts = _collect_amounts(text, words, img_w, img_h)

    evidence: Dict[str, Any] = {
        'invoice_code': code_raw,
        'invoice_date': date_raw,
        'amounts': amounts.get('raw', {}),
        'conflict_reasons': amounts.get('reasons', []),
        'text_excerpt': text[:500],
    }
    needs_review = False

    # 字段置信度
    field_conf: Dict[str, float] = {}
    if code_raw:
        field_conf['invoice_code'] = round(_confidence_for(result, invoice_code, overall_conf), 4)
    if date_raw:
        field_conf['invoice_date'] = round(_confidence_for(result, date_raw, overall_conf), 4)
    for key in ('total', 'pretax', 'tax', 'uppercase'):
        raw = amounts.get('raw', {}).get(key)
        if raw and not str(raw).startswith('derived'):
            field_conf[key] = round(_confidence_for(result, raw, overall_conf), 4)
    if buyer_name:
        field_conf['buyer_name'] = round(_confidence_for(result, buyer_name, overall_conf), 4)
    if seller_name:
        field_conf['seller_name'] = round(_confidence_for(result, seller_name, overall_conf), 4)

    # 低置信度字段留空/标记待确认
    if invoice_code and field_conf.get('invoice_code', 1.0) < min_field_confidence:
        needs_review = True
        evidence['low_confidence_fields'] = evidence.get('low_confidence_fields', [])
        evidence['low_confidence_fields'].append('invoice_code')
        invoice_code = ''
    if invoice_date and field_conf.get('invoice_date', 1.0) < min_field_confidence:
        needs_review = True
        evidence['low_confidence_fields'] = evidence.get('low_confidence_fields', [])
        evidence['low_confidence_fields'].append('invoice_date')
        invoice_date = ''

    amount = 0.0
    tax_amount = 0.0
    if amounts['conflict']:
        # 冲突：不写入单一金额，保留证据并标记需人工确认
        needs_review = True
        amount = 0.0
        tax_amount = 0.0
    else:
        if amounts['total'] is not None:
            total_conf = field_conf.get('total', overall_conf)
            if total_conf < min_field_confidence:
                needs_review = True
                evidence['low_confidence_fields'] = evidence.get('low_confidence_fields', [])
                evidence['low_confidence_fields'].append('amount')
            else:
                amount = round(float(amounts['total']), 2)
        if amounts['tax'] is not None:
            tax_conf = field_conf.get('tax', field_conf.get('total', overall_conf))
            if tax_conf < min_field_confidence:
                needs_review = True
                evidence['low_confidence_fields'] = evidence.get('low_confidence_fields', [])
                evidence['low_confidence_fields'].append('tax_amount')
            else:
                tax_amount = round(float(amounts['tax']), 2)

    # 完全没有任何可用字段 → 若因低置信度被清空则返回空字段+需核对标记，否则视为识别失败
    has_any = bool(
        amount > 0 or tax_amount > 0 or invoice_code or invoice_date
        or buyer_name or seller_name or product_type
    )
    if not has_any:
        if not evidence.get('low_confidence_fields'):
            return None
        needs_review = True

    # 没有任何关键字段命中时也标记需核对
    if not (invoice_code or invoice_date or amount > 0):
        needs_review = True

    info: Dict[str, Any] = {
        'amount': amount,
        'invoice_date': invoice_date,
        'invoice_type': invoice_type,
        'product_type': product_type,
        'buyer_name': buyer_name,
        'seller_name': seller_name,
        'invoice_code': invoice_code,
        'tax_amount': tax_amount,
        'invoice_type_key': type_key,
        '_source': 'ocr',
        '_confidence': field_conf,
        '_needs_review': bool(needs_review),
        '_ocr_evidence': evidence,
    }
    return info


__all__ = [
    'DEFAULT_FIELD_CONFIDENCE',
    'normalize_text',
    'normalize_currency',
    'parse_amount',
    'parse_chinese_amount',
    'detect_invoice_type',
    'parse_invoice_code',
    'parse_invoice_date',
    'parse_product_type',
    'parse_ocr_result',
]
