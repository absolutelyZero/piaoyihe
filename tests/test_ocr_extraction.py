#!/usr/bin/env python3
"""
OCR 回退提取单元测试

覆盖范围:
- 纯函数解析（金额/中文大写/日期/发票号码/票种/商品类型）；
- 金额一致性校验（含税=不含税+税额、大写互证）与冲突标记；
- 低置信度字段不静默填充；
- OCR 服务缺依赖/缺模型/引擎异常时的静默降级；
- 真实 OCR 链路（合成脱敏图片 fixture + 无文字层扫描 PDF；本地可用真实扫描件，
  CI 检出不含真实票据时自动生成同字段基线的合成扫描 PDF）；
- 文字层优先：文字型 PDF 不触发 OCR；
- 配置兼容与关闭 OCR 行为；
- MCP extract_invoice_info / batch_extract_invoice_info 的 OCR 回退与结构兼容。

字段准确率基线（2026-12-18，macOS x86_64，RapidOCR 1.2.3 / ONNX Runtime 1.23.2，
标准档长边 1920px）:
- tests/fixtures/ocr/ 下 7 张合成脱敏图片（增值税普票 / 火车票 / 飞机票 / 出租车 /
  定额 / 通行费 / 机动车）：票种、金额、税额、日期、发票号码、买卖方名称均 100% 命中；
- 无文字层扫描件（本地 HbPMdk.pdf，或 CI 由 scan_pdf_source.png 合成）：金额 200.00、
  税额 23.01、日期 2026-07-17、号码 26337000000673846754、商品类型「汽油」均命中。
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'code'))

from core import ocr_service
from core.ocr_field_parser import (
    normalize_text,
    normalize_currency,
    parse_amount,
    parse_chinese_amount,
    parse_invoice_code,
    parse_invoice_date,
    parse_product_type,
    detect_invoice_type,
    parse_ocr_result,
)
from core.ocr_service import OCRService, _resolve_model_files
from core.pdf_handler import PDFHandler


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INVOICE_DIR = os.path.join(ROOT, 'tests', 'fixtures', 'invoices')
OCR_FIXTURE_DIR = os.path.join(ROOT, 'tests', 'fixtures', 'ocr')
TEXT_PDF = os.path.join(INVOICE_DIR, '2026-04-01-郑州衡量科技股份有限-24.27.pdf')
SCAN_PDF = os.path.join(INVOICE_DIR, 'HbPMdk.pdf')


def _ensure_pdf_fixtures():
    """CI 检出不含真实发票；按需生成脱敏合成 PDF，保证测试可独立运行。

    设置 INVOICE_TOOL_TEST_GENERATED=1 可强制使用合成 fixture（本地自测用）。
    """
    global TEXT_PDF, SCAN_PDF
    force_generated = os.environ.get('INVOICE_TOOL_TEST_GENERATED') == '1'
    if not force_generated and os.path.exists(TEXT_PDF) and os.path.exists(SCAN_PDF):
        return

    import fitz
    generated_dir = os.path.join(INVOICE_DIR, '_generated')
    os.makedirs(generated_dir, exist_ok=True)

    if force_generated or not os.path.exists(TEXT_PDF):
        text_path = os.path.join(generated_dir, 'text_invoice.pdf')
        doc = fitz.open()
        page = doc.new_page(width=595, height=842)
        lines = [
            '电子发票（普通发票）',
            '合   计   ¥24.03   ¥0.24',
            '价税合计（小写）¥24.27',
            '开票日期：2026年04月01日',
            '发票号码：26952000001331049211',
        ]
        for idx, line in enumerate(lines):
            page.insert_text((50, 80 + idx * 30), line, fontname='china-s', fontsize=12)
        doc.save(text_path)
        doc.close()
        TEXT_PDF = text_path

    if force_generated or not os.path.exists(SCAN_PDF):
        source = os.path.join(OCR_FIXTURE_DIR, 'scan_pdf_source.png')
        if not os.path.exists(source):
            sys.path.insert(0, os.path.join(ROOT, 'scripts'))
            from generate_ocr_fixtures import build_all
            build_all()
        scan_path = os.path.join(generated_dir, 'scan_invoice.pdf')
        doc = fitz.open()
        page = doc.new_page(width=1200, height=800)
        page.insert_image(page.rect, filename=source)
        doc.save(scan_path)
        doc.close()
        SCAN_PDF = scan_path


_ensure_pdf_fixtures()

OCR_AVAILABLE = ocr_service.is_ocr_available()


def _make_result(text, img_w=1000, img_h=700, conf=0.9, words=None):
    """构造最小 OCR 结果字典（用于纯解析测试）"""
    if words is None:
        words = [{
            'text': text, 'x': 10, 'y': 10, 'w': max(10, len(text) * 8),
            'h': 20, 'confidence': conf,
        }]
    return {
        'text': text,
        'lines': [{'words': [w], 'confidence': w.get('confidence', conf)} for w in words],
        'img_w': img_w,
        'img_h': img_h,
    }


class TestParserPureFunctions(unittest.TestCase):
    """纯函数解析测试（不依赖 OCR 运行时）"""

    def test_parse_amount(self):
        self.assertEqual(parse_amount('¥1,234.50'), 1234.5)
        self.assertEqual(parse_amount('¥176. 99'), 176.99)
        self.assertEqual(parse_amount('200.00元'), 200.0)
        self.assertIsNone(parse_amount('abc'))
        self.assertIsNone(parse_amount(None))

    def test_parse_chinese_amount(self):
        self.assertEqual(parse_chinese_amount('贰佰圆整'), 200.0)
        self.assertEqual(parse_chinese_amount('壹仟零陆拾圆整'), 1060.0)
        self.assertEqual(parse_chinese_amount('壹拾叁万伍仟陆佰圆整'), 135600.0)
        self.assertEqual(parse_chinese_amount('壹佰零叁圆整'), 103.0)
        self.assertEqual(parse_chinese_amount('伍拾圆整'), 50.0)
        self.assertEqual(parse_chinese_amount('壹仟贰佰叁拾肆元伍角陆分'), 1234.56)
        self.assertEqual(parse_chinese_amount('伍角陆分'), 0.56)
        self.assertIsNone(parse_chinese_amount('无'))

    def test_normalize_currency_ocr_confusion(self):
        self.assertEqual(normalize_currency('¥¥72.68'), '¥72.68')
        self.assertEqual(normalize_currency('￥72.68'), '¥72.68')
        self.assertEqual(normalize_currency('1¥72.68'), '¥172.68')
        self.assertEqual(normalize_currency('价税合计1317.00'), '价税合计¥317.00')

    def test_normalize_text_fixes_spaces_and_keeps_newlines(self):
        text = '金额\n176. 99\n税率/征收率\n13%\n名称：浙江医药股份有限公司'
        normalized = normalize_text(text)
        self.assertIn('176.99', normalized)
        self.assertIn('名称：浙江医药股份有限公司', normalized)
        self.assertIn('\n', normalized)

    def test_parse_invoice_code_and_date(self):
        text = '发票号码：26337000000673846754\n开票日期：2026年07月17日'
        self.assertEqual(parse_invoice_code(text)[0], '26337000000673846754')
        self.assertEqual(parse_invoice_date(text)[0], '2026-07-17')

    def test_detect_invoice_type_all_kinds(self):
        cases = [
            ('电子发票（普通发票）', ('普票', 'vat_invoice')),
            ('增值税专用发票', ('专票', 'vat_invoice')),
            ('铁路电子客票', ('火车票', 'train_ticket')),
            ('航空运输电子客票行程单', ('飞机票', 'flight_ticket')),
            ('出租车发票', ('出租车发票', 'taxi_invoice')),
            ('定额发票', ('定额发票', 'fixed_amount_invoice')),
            ('通行费发票', ('通行费发票', 'toll_invoice')),
            ('机动车销售统一发票', ('机动车发票', 'vehicle_invoice')),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(detect_invoice_type(text), expected)

    def test_parse_product_type(self):
        self.assertEqual(parse_product_type('*汽油*95号车用汽油'), '汽油')
        self.assertEqual(parse_product_type('项目名称：办公用品'), '办公用品')


class TestAmountValidation(unittest.TestCase):
    """金额一致性校验与可信度标记测试"""

    def test_amount_consistency_pass(self):
        text = (
            '电子发票（普通发票）\n发票号码：24312000000012345678\n'
            '开票日期：2026年03月15日\n金额：1000.00\n税率/征收率：6%\n税额：60.00\n'
            '价税合计（大写）：壹仟零陆拾圆整\n（小写）¥1060.00'
        )
        info = parse_ocr_result(_make_result(text))
        self.assertIsNotNone(info)
        self.assertEqual(info['amount'], 1060.0)
        self.assertEqual(info['tax_amount'], 60.0)
        self.assertEqual(info['_source'], 'ocr')
        self.assertFalse(info['_needs_review'])
        self.assertEqual(info['_ocr_evidence']['conflict_reasons'], [])

    def test_amount_conflict_marks_review_and_keeps_evidence(self):
        # 小写 120.00 与大写 壹佰圆整（100.00）冲突，且 100+5 != 120
        text = (
            '电子发票（普通发票）\n发票号码：24312000000012345678\n'
            '开票日期：2026年03月15日\n金额：100.00\n税额：5.00\n'
            '价税合计（大写）：壹佰圆整\n（小写）¥120.00'
        )
        info = parse_ocr_result(_make_result(text))
        self.assertIsNotNone(info)
        self.assertTrue(info['_needs_review'])
        # 冲突时不写入单一结论金额
        self.assertEqual(info['amount'], 0.0)
        self.assertEqual(info['tax_amount'], 0.0)
        evidence = info['_ocr_evidence']
        self.assertTrue(evidence['conflict_reasons'])
        self.assertIn('total', evidence['amounts'])
        self.assertIn('uppercase', evidence['amounts'])

    def test_amount_sum_conflict_without_uppercase(self):
        text = (
            '发票号码：24312000000012345678\n开票日期：2026年03月15日\n'
            '价税合计（小写）¥110.00\n金额：100.00\n税额：20.00'
        )
        info = parse_ocr_result(_make_result(text))
        self.assertIsNotNone(info)
        self.assertTrue(info['_needs_review'])
        self.assertEqual(info['amount'], 0.0)
        self.assertTrue(any('不含税' in r or '含税' in r
                            for r in info['_ocr_evidence']['conflict_reasons']))

    def test_low_confidence_fields_not_silently_filled(self):
        text = (
            '发票号码：24312000000012345678\n开票日期：2026年03月15日\n'
            '价税合计（大写）：壹仟零陆拾圆整\n（小写）¥1060.00'
        )
        info = parse_ocr_result(_make_result(text, conf=0.2))
        self.assertIsNotNone(info)
        self.assertTrue(info['_needs_review'])
        self.assertEqual(info['invoice_code'], '')
        self.assertEqual(info['invoice_date'], '')
        self.assertEqual(info['amount'], 0.0)
        self.assertIn('low_confidence_fields', info['_ocr_evidence'])

    def test_no_usable_fields_returns_none(self):
        self.assertIsNone(parse_ocr_result(_make_result('这不是一张发票')))
        self.assertIsNone(parse_ocr_result({'text': '', 'lines': [], 'img_w': 0, 'img_h': 0}))

    def test_six_invoice_kinds_text_parsing(self):
        """至少 6 类票种样例（文本级）解析校验"""
        samples = [
            # 增值税普票
            (
                '电子发票（普通发票）\n发票号码：24312000000012345678\n开票日期：2026年03月15日\n'
                '名称：北京星河科技有限公司\n名称：上海云帆信息技术有限公司\n'
                '*信息技术服务*软件服务\n价税合计（大写）：壹仟零陆拾圆整\n（小写）¥1060.00',
                {'invoice_type_key': 'vat_invoice', 'amount': 1060.0,
                 'invoice_code': '24312000000012345678', 'invoice_date': '2026-03-15',
                 'buyer_name': '北京星河科技有限公司', 'seller_name': '上海云帆信息技术有限公司'},
            ),
            # 火车票
            (
                '铁路电子客票\n发票号码：26111000000087654321\n开票日期：2026年04月20日\n票价：¥553.00',
                {'invoice_type_key': 'train_ticket', 'amount': 553.0,
                 'invoice_date': '2026-04-20'},
            ),
            # 飞机票
            (
                '航空运输电子客票行程单\n发票号码：26121000000011223344\n开票日期：2026年05月08日\n'
                '票价：1200.00\n民航发展基金：50.00\n合计：¥1250.00',
                {'invoice_type_key': 'flight_ticket', 'amount': 1250.0,
                 'invoice_date': '2026-05-08'},
            ),
            # 出租车发票
            (
                '出租车发票\n发票号码：26131000000055667788\n开票日期：2026年06月12日\n金额：¥36.50',
                {'invoice_type_key': 'taxi_invoice', 'amount': 36.5,
                 'invoice_date': '2026-06-12'},
            ),
            # 定额发票
            (
                '定额发票\n发票号码：26141000000099887766\n开票日期：2026年07月01日\n'
                '发票金额：¥50.00\n大写：伍拾圆整',
                {'invoice_type_key': 'fixed_amount_invoice', 'amount': 50.0,
                 'invoice_date': '2026-07-01'},
            ),
            # 通行费发票
            (
                '通行费发票\n发票号码：26151000000044556677\n开票日期：2026年08月09日\n'
                '金额：100.00\n税率/征收率：3%\n税额：3.00\n价税合计（大写）：壹佰零叁圆整\n（小写）¥103.00',
                {'invoice_type_key': 'toll_invoice', 'amount': 103.0, 'tax_amount': 3.0,
                 'invoice_date': '2026-08-09'},
            ),
            # 机动车发票
            (
                '机动车销售统一发票\n发票号码：26161000000033445566\n开票日期：2026年09月10日\n'
                '名称：杭州明远贸易有限公司\n名称：杭州汽车销售服务有限公司\n'
                '金额：120000.00\n税额：15600.00\n（小写）¥135600.00',
                {'invoice_type_key': 'vehicle_invoice', 'amount': 135600.0,
                 'tax_amount': 15600.0, 'invoice_date': '2026-09-10'},
            ),
        ]
        for text, expected in samples:
            with self.subTest(expected=expected.get('invoice_type_key')):
                info = parse_ocr_result(_make_result(text))
                self.assertIsNotNone(info)
                for key, value in expected.items():
                    self.assertEqual(info[key], value, f'{key} mismatch')

    def test_coordinate_fallback_names(self):
        """文本无法配对时按坐标左右分栏归属买卖方"""
        words = [
            {'text': '购买方信息', 'x': 20, 'y': 100, 'w': 60, 'h': 20, 'confidence': 0.9},
            {'text': '销售方信息', 'x': 600, 'y': 100, 'w': 60, 'h': 20, 'confidence': 0.9},
            {'text': '名称：甲有限公司', 'x': 100, 'y': 160, 'w': 160, 'h': 20, 'confidence': 0.9},
            {'text': '名称：乙有限公司', 'x': 650, 'y': 160, 'w': 160, 'h': 20, 'confidence': 0.9},
            {'text': '价税合计（大写）：壹佰圆整', 'x': 100, 'y': 400, 'w': 260, 'h': 20, 'confidence': 0.9},
        ]
        result = _make_result('', words=words)
        result['text'] = '发票号码：24312000000012345678\n开票日期：2026年03月15日'
        info = parse_ocr_result(result)
        self.assertIsNotNone(info)
        self.assertEqual(info['buyer_name'], '甲有限公司')
        self.assertEqual(info['seller_name'], '乙有限公司')


class TestOcrServiceDegradation(unittest.TestCase):
    """OCR 服务降级与配置兼容测试"""

    def setUp(self):
        OCRService.reset_instance()

    def tearDown(self):
        OCRService.reset_instance()

    def test_missing_runtime_returns_none_without_exception(self):
        with patch.object(ocr_service, '_import_rapidocr', return_value=None):
            svc = OCRService.get_instance()
            self.assertFalse(svc.available())
            self.assertIsNone(svc.extract_invoice_fields(SCAN_PDF))
            self.assertIsNone(svc.recognize_file(SCAN_PDF))

    def test_engine_init_failure_returns_none_without_exception(self):
        class _Broken:
            def __init__(self, **kwargs):
                raise RuntimeError('boom')
        with patch.object(ocr_service, '_import_rapidocr', return_value=_Broken):
            svc = OCRService.get_instance()
            self.assertFalse(svc.available())
            self.assertIsNone(svc.extract_invoice_fields(SCAN_PDF))

    def test_missing_model_dir_returns_empty(self):
        self.assertEqual(_resolve_model_files('/path/not/exist'), {})

    def test_old_config_without_ocr_keys_uses_defaults(self):
        with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8') as f:
            json.dump({'layout': '横向2x2', 'mode': '普通'}, f)
            path = f.name
        try:
            with patch.object(ocr_service, 'OCR_CONFIG_PATH', path), \
                    patch.dict(os.environ, {ocr_service.ENV_ENABLED: ''}, clear=False):
                os.environ.pop(ocr_service.ENV_ENABLED, None)
                cfg = ocr_service.load_ocr_config()
                self.assertFalse(cfg['ocr_enabled'])
                self.assertEqual(cfg['ocr_precision'], 'standard')
                self.assertFalse(ocr_service.is_ocr_enabled())
        finally:
            os.unlink(path)

    def test_corrupt_config_does_not_raise(self):
        with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8') as f:
            f.write('{broken json')
            path = f.name
        try:
            with patch.object(ocr_service, 'OCR_CONFIG_PATH', path):
                os.environ.pop(ocr_service.ENV_ENABLED, None)
                cfg = ocr_service.load_ocr_config()
                self.assertFalse(cfg['ocr_enabled'])
        finally:
            os.unlink(path)


class TestPdfHandlerFallback(unittest.TestCase):
    """PDFHandler 文字层优先 + OCR 回退测试"""

    def setUp(self):
        self.handler = PDFHandler()

    def test_text_pdf_does_not_call_ocr(self):
        with patch.dict(os.environ, {ocr_service.ENV_ENABLED: '1'}):
            with patch.object(OCRService, 'extract_invoice_fields',
                              side_effect=AssertionError('OCR 不应被调用')) as mocked:
                info = self.handler.extract_all_invoice_info(TEXT_PDF)
        self.assertIsNotNone(info)
        self.assertAlmostEqual(info['amount'], 24.27, places=2)
        self.assertAlmostEqual(info['tax_amount'], 0.24, places=2)
        self.assertNotIn('_source', info)
        self.assertEqual(mocked.call_count, 0)

    def test_disabled_ocr_keeps_scan_pdf_empty(self):
        with patch.dict(os.environ, {ocr_service.ENV_ENABLED: '0'}):
            self.assertIsNone(self.handler.extract_all_invoice_info(SCAN_PDF))

    @unittest.skipUnless(OCR_AVAILABLE, 'OCR 运行时未安装，跳过真实识别测试')
    def test_scan_pdf_falls_back_to_ocr_when_enabled(self):
        with patch.dict(os.environ, {ocr_service.ENV_ENABLED: '1'}):
            info = self.handler.extract_all_invoice_info(SCAN_PDF)
        self.assertIsNotNone(info)
        self.assertEqual(info.get('_source'), 'ocr')
        self.assertAlmostEqual(info['amount'], 200.0, places=2)
        self.assertAlmostEqual(info['tax_amount'], 23.01, places=2)
        self.assertEqual(info['invoice_date'], '2026-07-17')
        self.assertEqual(info['invoice_code'], '26337000000673846754')


@unittest.skipUnless(OCR_AVAILABLE, 'OCR 运行时未安装，跳过真实识别测试')
class TestRealOcrRecognition(unittest.TestCase):
    """真实 OCR 识别测试（依赖 RapidOCR + ONNX Runtime 与合成 fixture）"""

    @classmethod
    def setUpClass(cls):
        OCRService.reset_instance()
        cls.service = OCRService.get_instance()

    @classmethod
    def tearDownClass(cls):
        OCRService.reset_instance()

    def test_scan_pdf_result_structure_and_coordinates(self):
        result = self.service.recognize_file(SCAN_PDF)
        self.assertIsNotNone(result)
        self.assertTrue(result['text'].strip())
        self.assertGreater(result['img_w'], 0)
        self.assertGreater(result['img_h'], 0)
        self.assertTrue(result['lines'])
        for line in result['lines']:
            for w in line['words']:
                self.assertGreaterEqual(w['x'], 0)
                self.assertGreaterEqual(w['y'], 0)
                self.assertLessEqual(w['x'] + w['w'], result['img_w'] + 1)
                self.assertLessEqual(w['y'] + w['h'], result['img_h'] + 1)
                self.assertGreater(w['confidence'], 0)

    def test_fixture_images_field_accuracy_baseline(self):
        """7 类票种合成图片 fixture 字段准确率基线"""
        expected_map = {
            'vat_common.png': {
                'invoice_type_key': 'vat_invoice', 'amount': 1060.0, 'tax_amount': 60.0,
                'invoice_date': '2026-03-15', 'invoice_code': '24312000000012345678',
                'buyer_name': '北京星河科技有限公司', 'seller_name': '上海云帆信息技术有限公司',
                'product_type': '信息技术服务',
            },
            'train_ticket.png': {
                'invoice_type_key': 'train_ticket', 'amount': 553.0, 'tax_amount': 0.0,
                'invoice_date': '2026-04-20', 'invoice_code': '26111000000087654321',
            },
            'flight_ticket.png': {
                'invoice_type_key': 'flight_ticket', 'amount': 1250.0, 'tax_amount': 0.0,
                'invoice_date': '2026-05-08', 'invoice_code': '26121000000011223344',
            },
            'taxi_invoice.png': {
                'invoice_type_key': 'taxi_invoice', 'amount': 36.5, 'tax_amount': 0.0,
                'invoice_date': '2026-06-12', 'invoice_code': '26131000000055667788',
            },
            'fixed_amount.png': {
                'invoice_type_key': 'fixed_amount_invoice', 'amount': 50.0, 'tax_amount': 0.0,
                'invoice_date': '2026-07-01', 'invoice_code': '26141000000099887766',
            },
            'toll_invoice.png': {
                'invoice_type_key': 'toll_invoice', 'amount': 103.0, 'tax_amount': 3.0,
                'invoice_date': '2026-08-09', 'invoice_code': '26151000000044556677',
            },
            'vehicle_invoice.png': {
                'invoice_type_key': 'vehicle_invoice', 'amount': 135600.0, 'tax_amount': 15600.0,
                'invoice_date': '2026-09-10', 'invoice_code': '26161000000033445566',
                'buyer_name': '杭州明远贸易有限公司', 'seller_name': '杭州汽车销售服务有限公司',
            },
        }
        for filename, expected in expected_map.items():
            path = os.path.join(OCR_FIXTURE_DIR, filename)
            with self.subTest(fixture=filename):
                self.assertTrue(os.path.exists(path), f'缺少 fixture: {path}')
                info = self.service.extract_invoice_fields(path)
                self.assertIsNotNone(info)
                self.assertEqual(info.get('_source'), 'ocr')
                for key, value in expected.items():
                    self.assertEqual(info.get(key), value, f'{filename} 字段 {key} 不符')
                self.assertFalse(info.get('_needs_review'), f'{filename} 不应标记需核对')


@unittest.skipUnless(OCR_AVAILABLE, 'OCR 运行时未安装，跳过 MCP 集成测试')
class TestMcpOcrFallback(unittest.TestCase):
    """MCP 工具 OCR 回退与返回结构兼容测试"""

    def setUp(self):
        OCRService.reset_instance()

    def tearDown(self):
        OCRService.reset_instance()

    def test_extract_invoice_info_text_pdf(self):
        from mcp_server.tools import handle_extract_invoice_info
        with patch.dict(os.environ, {ocr_service.ENV_ENABLED: '1'}):
            result = handle_extract_invoice_info(TEXT_PDF)
        self.assertTrue(result['success'], result.get('message'))
        self.assertIsInstance(result['info'], dict)
        self.assertAlmostEqual(result['info']['amount'], 24.27, places=2)
        self.assertNotIn('_source', result['info'])

    def test_extract_invoice_info_scanned_pdf_uses_ocr(self):
        from mcp_server.tools import handle_extract_invoice_info
        with patch.dict(os.environ, {ocr_service.ENV_ENABLED: '1'}):
            result = handle_extract_invoice_info(SCAN_PDF)
        self.assertTrue(result['success'], result.get('message'))
        info = result['info']
        self.assertIsInstance(info, dict)
        self.assertEqual(info.get('_source'), 'ocr')
        self.assertAlmostEqual(info['amount'], 200.0, places=2)
        # 既有键名保持兼容
        for key in ('amount', 'invoice_date', 'invoice_type', 'product_type',
                    'buyer_name', 'seller_name', 'invoice_code', 'tax_amount',
                    'invoice_type_key'):
            self.assertIn(key, info)

    def test_batch_extract_mixed_pdfs(self):
        from mcp_server.tools import handle_batch_extract_invoice_info
        with patch.dict(os.environ, {ocr_service.ENV_ENABLED: '1'}):
            result = handle_batch_extract_invoice_info([TEXT_PDF, SCAN_PDF])
        self.assertTrue(result['success'], result.get('message'))
        self.assertEqual(len(result['results']), 2)
        text_info = result['results'][0]['info']
        scan_info = result['results'][1]['info']
        self.assertAlmostEqual(text_info['amount'], 24.27, places=2)
        self.assertEqual(scan_info.get('_source'), 'ocr')
        self.assertAlmostEqual(scan_info['amount'], 200.0, places=2)


class TestFileListBuildFileInfo(unittest.TestCase):
    """台账加载 build_file_info 的 OCR 回退与降级测试"""

    def _mock_ocr_service(self, fields):
        service = unittest.mock.MagicMock()
        service.available.return_value = True
        service.extract_invoice_fields.return_value = fields
        return service

    def test_image_disabled_ocr_returns_empty_fields(self):
        from ui.file_list import FileListPanel
        image_path = os.path.join(OCR_FIXTURE_DIR, 'vat_common.png')
        handler = unittest.mock.Mock()
        with patch.dict(os.environ, {ocr_service.ENV_ENABLED: '0'}):
            file_info = FileListPanel.build_file_info(handler, image_path)
        self.assertEqual(file_info['amount'], 0.0)
        self.assertEqual(file_info['invoice_code'], '')
        self.assertEqual(file_info['invoice_date'], '')
        self.assertNotIn('_source', file_info)
        handler.extract_amount.assert_not_called()

    def test_image_enabled_ocr_uses_ocr_fields(self):
        from ui.file_list import FileListPanel
        image_path = os.path.join(OCR_FIXTURE_DIR, 'vat_common.png')
        handler = unittest.mock.Mock()
        fields = {
            'amount': 176.99, 'tax_amount': 20.37,
            'invoice_date': '2026-12-17', 'invoice_code': '26337000000673846754',
            '_source': 'ocr', '_confidence': 0.93, '_needs_review': False,
        }
        service = self._mock_ocr_service(fields)
        with patch.dict(os.environ, {ocr_service.ENV_ENABLED: '1'}), \
                patch('core.ocr_service.get_ocr_service', return_value=service):
            file_info = FileListPanel.build_file_info(handler, image_path)
        self.assertAlmostEqual(file_info['amount'], 176.99, places=2)
        self.assertAlmostEqual(file_info['tax_amount'], 20.37, places=2)
        self.assertEqual(file_info['invoice_date'], '2026-12-17')
        self.assertEqual(file_info['invoice_code'], '26337000000673846754')
        self.assertEqual(file_info['_source'], 'ocr')
        self.assertFalse(file_info['_needs_review'])
        service.extract_invoice_fields.assert_called_once_with(image_path)
        handler.extract_amount.assert_not_called()

    def test_image_ocr_failure_degrades_to_empty_fields(self):
        from ui.file_list import FileListPanel
        image_path = os.path.join(OCR_FIXTURE_DIR, 'vat_common.png')
        handler = unittest.mock.Mock()
        service = unittest.mock.MagicMock()
        service.available.return_value = True
        service.extract_invoice_fields.side_effect = RuntimeError('boom')
        with patch.dict(os.environ, {ocr_service.ENV_ENABLED: '1'}), \
                patch('core.ocr_service.get_ocr_service', return_value=service):
            file_info = FileListPanel.build_file_info(handler, image_path)
        self.assertEqual(file_info['name'], 'vat_common.png')
        self.assertEqual(file_info['amount'], 0.0)
        self.assertEqual(file_info['invoice_code'], '')
        self.assertNotIn('_source', file_info)

    def test_text_pdf_does_not_call_ocr_in_build_file_info(self):
        from ui.file_list import FileListPanel
        handler = unittest.mock.Mock()
        handler.extract_amount.return_value = 24.27
        handler.extract_invoice_date.return_value = '2026-04-01'
        handler.extract_invoice_code.return_value = '26337000000673846754'
        handler.extract_tax_amount.return_value = 0.24
        service = self._mock_ocr_service({'amount': 999.0, '_source': 'ocr'})
        with patch.dict(os.environ, {ocr_service.ENV_ENABLED: '1'}), \
                patch('core.ocr_service.get_ocr_service', return_value=service):
            file_info = FileListPanel.build_file_info(handler, TEXT_PDF)
        self.assertAlmostEqual(file_info['amount'], 24.27, places=2)
        self.assertNotIn('_source', file_info)
        service.extract_invoice_fields.assert_not_called()

    def test_scanned_pdf_enabled_ocr_uses_ocr_fields(self):
        from ui.file_list import FileListPanel
        handler = unittest.mock.Mock()
        fields = {
            'amount': 200.0, 'tax_amount': 23.01,
            'invoice_date': '2026-07-17', 'invoice_code': '26337000000673846754',
            '_source': 'ocr', '_confidence': 0.9, '_needs_review': False,
        }
        service = self._mock_ocr_service(fields)
        with patch.dict(os.environ, {ocr_service.ENV_ENABLED: '1'}), \
                patch('core.ocr_service.get_ocr_service', return_value=service):
            file_info = FileListPanel.build_file_info(handler, SCAN_PDF)
        self.assertEqual(file_info['_source'], 'ocr')
        self.assertAlmostEqual(file_info['amount'], 200.0, places=2)
        service.extract_invoice_fields.assert_called_once_with(SCAN_PDF)
        handler.extract_amount.assert_not_called()

    def test_file_load_worker_single_failure_does_not_block_others(self):
        from ui.file_load_worker import FileLoadWorker
        tmp_dir = tempfile.mkdtemp()
        try:
            good_a = os.path.join(tmp_dir, 'a.png')
            bad = os.path.join(tmp_dir, 'b.png')
            good_c = os.path.join(tmp_dir, 'c.png')
            for path in (good_a, bad, good_c):
                with open(path, 'wb') as f:
                    f.write(b'fake')
            missing = os.path.join(tmp_dir, 'missing.png')

            panel = unittest.mock.Mock()

            def build(handler, path):
                if path == bad:
                    raise RuntimeError('single file failure')
                if path == missing:
                    raise RuntimeError('missing file')
                return {
                    'name': os.path.basename(path), 'amount': 0.0,
                    'invoice_date': '', 'invoice_code': '', 'tax_amount': 0.0,
                    'path': path, 'mod_time': '', 'size': '0.00 KB', 'rotation': 0,
                }

            panel.build_file_info.side_effect = build
            worker = FileLoadWorker(unittest.mock.Mock(), [good_a, bad, missing, good_c], panel)
            loaded, progress, finished = [], [], []
            worker.file_loaded.connect(loaded.append)
            worker.progress.connect(lambda cur, total: progress.append((cur, total)))
            worker.finished.connect(lambda ok, msg: finished.append((ok, msg)))
            worker.run()

            names = [info['name'] for info in loaded]
            self.assertEqual(names, ['a.png', 'b.png', 'c.png'])
            self.assertEqual(progress, [(1, 4), (2, 4), (3, 4), (4, 4)])
            self.assertEqual(finished, [(True, '已加载 4 个文件')])
            self.assertEqual(loaded[1]['amount'], 0.0)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


class TestLedgerOcrMarker(unittest.TestCase):
    """台账文件名列 OCR / 需核对 标记测试（九列不变）"""

    def setUp(self):
        from PySide6.QtWidgets import QApplication
        from ui.file_list import FileListPanel
        from core.pdf_handler import PDFHandler
        self._app = QApplication.instance() or QApplication([])
        self.panel = FileListPanel(PDFHandler())

    def _info(self, name, **extra):
        info = {
            'name': name, 'amount': 0.0, 'invoice_date': '',
            'invoice_code': '', 'tax_amount': 0.0, 'path': f'/tmp/{name}',
            'mod_time': '2026-12-18 10:00:00', 'size': '1.00 KB', 'rotation': 0,
        }
        info.update(extra)
        return info

    def test_ocr_marker_roles_and_nine_columns(self):
        from ui.file_list import OCR_MARKER_ROLE, FileNameDelegate
        rows = [
            self._info('ocr_ok.png', amount=1060.0, _source='ocr', _needs_review=False),
            self._info('ocr_review.png', _source='ocr', _needs_review=True),
            self._info('text.pdf', amount=24.27, invoice_code='26952000001331049211'),
            self._info('empty.png'),
        ]
        for info in rows:
            self.panel.add_file_info(info)
        table = self.panel.table
        self.assertEqual(table.columnCount(), 9)
        self.assertEqual(table.rowCount(), 4)
        self.assertIsInstance(table.itemDelegateForColumn(2), FileNameDelegate)
        self.assertEqual(table.item(0, 2).data(OCR_MARKER_ROLE), 'OCR')
        self.assertEqual(table.item(1, 2).data(OCR_MARKER_ROLE), '需核对')
        self.assertIsNone(table.item(2, 2).data(OCR_MARKER_ROLE))
        self.assertIsNone(table.item(3, 2).data(OCR_MARKER_ROLE))
        # item 文本仍是原始文件名，排序/重复后缀逻辑不受影响
        self.assertEqual(table.item(0, 2).text(), 'ocr_ok.png')
        self.assertEqual(table.item(1, 2).text(), 'ocr_review.png')
        # 需核对行按原型显示占位符 —；OCR 成功行与普通行保持数值
        self.assertEqual(table.item(0, 3).text(), '1,060.00')
        self.assertEqual(table.item(1, 1).text(), '—')
        self.assertEqual(table.item(1, 3).text(), '—')
        self.assertEqual(table.item(1, 4).text(), '—')
        self.assertEqual(table.item(1, 5).text(), '—')
        self.assertEqual(table.item(2, 3).text(), '24.27')
        # 空字段行行为不变（既有 0.00 展示）
        self.assertEqual(table.item(3, 3).text(), '0.00')
        self.assertIsNone(table.item(3, 2).data(OCR_MARKER_ROLE))

    def test_duplicate_suffix_keeps_ocr_marker(self):
        from ui.file_list import OCR_MARKER_ROLE
        self.panel.add_file_info(self._info(
            'scan_a.png', _source='ocr', _needs_review=False, invoice_code='CODE-X'))
        self.panel.add_file_info(self._info(
            'scan_b.png', _source='ocr', _needs_review=False, invoice_code='CODE-X'))
        self.panel._update_duplicate_display({'CODE-X'})
        self.assertEqual(self.panel.table.item(0, 2).text(), 'scan_a.png')
        self.assertEqual(self.panel.table.item(1, 2).text(), 'scan_b.png · 重复')
        self.assertEqual(self.panel.table.item(1, 2).data(OCR_MARKER_ROLE), 'OCR')
        self.panel._update_duplicate_display(set())
        self.assertEqual(self.panel.table.item(1, 2).text(), 'scan_b.png')
        self.assertEqual(self.panel.table.item(1, 2).data(OCR_MARKER_ROLE), 'OCR')

    def test_delegate_paints_ocr_and_review_rows(self):
        from PySide6.QtGui import QPixmap
        for info in (
            self._info('scan_ok.png', amount=1060.0, _source='ocr', _needs_review=False),
            self._info('scan_review.png', _source='ocr', _needs_review=True),
            self._info('normal.pdf', amount=24.27),
        ):
            self.panel.add_file_info(info)
        self.panel.resize(1000, 300)
        pixmap = QPixmap(1000, 300)
        self.panel.table.render(pixmap)
        self.assertFalse(pixmap.isNull())


class TestAsyncOcrBackfill(unittest.TestCase):
    """「先入列、后台回填」两阶段 OCR 测试"""

    def setUp(self):
        from PySide6.QtWidgets import QApplication
        from ui.file_list import FileListPanel
        self._app = QApplication.instance() or QApplication([])
        self.panel = FileListPanel(PDFHandler())

    def _info(self, name, **extra):
        info = {
            'name': name, 'amount': 0.0, 'invoice_date': '',
            'invoice_code': '', 'tax_amount': 0.0, 'path': f'/tmp/{name}',
            'mod_time': '2026-12-18 10:00:00', 'size': '1.00 KB', 'rotation': 0,
        }
        info.update(extra)
        return info

    def test_build_base_marks_pending_without_calling_ocr(self):
        from ui.file_list import FileListPanel
        handler = unittest.mock.Mock()
        service = unittest.mock.Mock()
        image_path = os.path.join(OCR_FIXTURE_DIR, 'vat_common.png')
        with patch.dict(os.environ, {ocr_service.ENV_ENABLED: '1'}), \
                patch('core.ocr_service.get_ocr_service', return_value=service):
            image_info = FileListPanel.build_base_file_info(handler, image_path)
            scan_info = FileListPanel.build_base_file_info(handler, SCAN_PDF)
            text_info = FileListPanel.build_base_file_info(handler, TEXT_PDF)
        self.assertTrue(image_info.get('_ocr_pending'))
        self.assertTrue(scan_info.get('_ocr_pending'))
        self.assertNotIn('_ocr_pending', text_info)
        self.assertEqual(image_info['amount'], 0.0)
        self.assertEqual(scan_info['amount'], 0.0)
        service.extract_invoice_fields.assert_not_called()
        # 文字型 PDF 仍走既有文字层提取
        handler.extract_amount.assert_called()

    def test_build_base_no_pending_when_ocr_disabled(self):
        from ui.file_list import FileListPanel
        handler = unittest.mock.Mock()
        image_path = os.path.join(OCR_FIXTURE_DIR, 'vat_common.png')
        with patch.dict(os.environ, {ocr_service.ENV_ENABLED: '0'}):
            info = FileListPanel.build_base_file_info(handler, image_path)
        self.assertNotIn('_ocr_pending', info)
        self.assertEqual(info['amount'], 0.0)

    def test_file_load_worker_two_phase_signal_order(self):
        from ui.file_load_worker import FileLoadWorker
        panel = unittest.mock.Mock()

        def build_base(handler, path):
            info = self._info(os.path.basename(path), path=path)
            if path.endswith('.png'):
                info['_ocr_pending'] = True
            return dict(info)

        def extract_ocr(path):
            return {
                'amount': 1060.0, 'tax_amount': 61.13,
                'invoice_date': '2026-12-01', 'invoice_code': 'CODE-OCR',
                '_source': 'ocr', '_confidence': 0.9, '_needs_review': False,
            }

        panel.build_base_file_info.side_effect = build_base
        panel._extract_ocr_fields.side_effect = extract_ocr
        panel._apply_ocr_fields.side_effect = lambda info, ocr: {**info, **ocr}

        files = ['/tmp/text.pdf', '/tmp/scan_a.png', '/tmp/scan_b.png']
        worker = FileLoadWorker(unittest.mock.Mock(), files, panel)
        events = []
        worker.file_loaded.connect(
            lambda info: events.append(('loaded', info['path'], bool(info.get('_ocr_pending')))))
        worker.file_ocr_updated.connect(
            lambda info: events.append(('updated', info['path'], info.get('_source'), info.get('_ocr_pending'))))
        progress = []
        worker.progress.connect(lambda cur, total: progress.append((cur, total)))
        finished = []
        worker.finished.connect(lambda ok, msg: finished.append((ok, msg)))
        worker.run()

        # 所有基础行先入列，再逐个回填 OCR
        self.assertEqual([e[0] for e in events],
                         ['loaded', 'loaded', 'loaded', 'updated', 'updated'])
        loaded = {e[1]: e[2] for e in events if e[0] == 'loaded'}
        self.assertFalse(loaded['/tmp/text.pdf'])
        self.assertTrue(loaded['/tmp/scan_a.png'])
        self.assertTrue(loaded['/tmp/scan_b.png'])
        updated = [e for e in events if e[0] == 'updated']
        self.assertEqual([e[1] for e in updated], ['/tmp/scan_a.png', '/tmp/scan_b.png'])
        self.assertEqual([e[2] for e in updated], ['ocr', 'ocr'])
        self.assertEqual([e[3] for e in updated], [None, None])
        # 进度覆盖入列与识别两阶段且单调推进（3 入列 + 2 识别 = 5 步）
        self.assertEqual(progress[-1], (5, 5))
        self.assertTrue(all(progress[i][0] <= progress[i + 1][0] for i in range(len(progress) - 1)))
        self.assertTrue(all(cur <= total for cur, total in progress))
        self.assertEqual(finished, [(True, '已加载 3 个文件')])

    def test_file_load_worker_ocr_failure_emits_clear_signal(self):
        from ui.file_load_worker import FileLoadWorker
        panel = unittest.mock.Mock()
        panel.build_base_file_info.side_effect = (
            lambda h, p: self._info(os.path.basename(p), path=p, _ocr_pending=True))
        panel._extract_ocr_fields.side_effect = [
            None,
            {'amount': 50.0, '_source': 'ocr', '_needs_review': False},
        ]
        panel._apply_ocr_fields.side_effect = lambda info, ocr: {**info, **ocr}
        worker = FileLoadWorker(unittest.mock.Mock(), ['/tmp/bad.png', '/tmp/good.png'], panel)
        updated = []
        worker.file_ocr_updated.connect(updated.append)
        worker.run()
        self.assertEqual(updated[0], {'path': '/tmp/bad.png', '_ocr_pending': False})
        self.assertEqual(updated[1]['path'], '/tmp/good.png')
        self.assertEqual(updated[1]['_source'], 'ocr')
        self.assertNotIn('_ocr_pending', updated[1])

    def test_update_file_info_updates_row_marker_and_keeps_selection(self):
        from ui.file_list import OCR_MARKER_ROLE
        self.panel.add_file_info(self._info(
            'text.pdf', path='/tmp/text.pdf', amount=100.0, invoice_code='CODE1'))
        self.panel.add_file_info(self._info(
            'scan.png', path='/tmp/scan.png', _ocr_pending=True))
        self.panel.table.selectRow(0)
        self.assertEqual(self.panel.table.item(1, 2).data(OCR_MARKER_ROLE), 'OCR 识别中')
        self.assertEqual(self.panel.table.item(1, 3).text(), '0.00')

        ok = self.panel.update_file_info({
            'path': '/tmp/scan.png', 'amount': 200.0, 'tax_amount': 23.01,
            'invoice_date': '2026-07-17', 'invoice_code': 'CODE2',
            '_source': 'ocr', '_confidence': 0.9, '_needs_review': False,
        })
        self.assertTrue(ok)
        self.assertEqual(self.panel.table.item(1, 2).data(OCR_MARKER_ROLE), 'OCR')
        self.assertEqual(self.panel.table.item(1, 1).text(), 'CODE2')
        self.assertEqual(self.panel.table.item(1, 3).text(), '200.00')
        self.assertEqual(self.panel.table.item(1, 4).text(), '23.01')
        self.assertEqual(self.panel.table.item(1, 5).text(), '2026-07-17')
        self.assertEqual(self.panel.get_selected_file(), '/tmp/text.pdf')
        self.assertEqual([f['name'] for f in self.panel.files], ['text.pdf', 'scan.png'])
        self.assertNotIn('_ocr_pending', self.panel.files[1])

        # 回填失败：清除识别中标记并保持空字段
        self.panel.add_file_info(self._info(
            'bad.png', path='/tmp/bad.png', _ocr_pending=True))
        self.panel.update_file_info({'path': '/tmp/bad.png', '_ocr_pending': False})
        self.assertIsNone(self.panel.table.item(2, 2).data(OCR_MARKER_ROLE))
        self.assertEqual(self.panel.table.item(2, 3).text(), '0.00')
        self.assertEqual(self.panel.files[2]['amount'], 0.0)
        self.assertNotIn('_ocr_pending', self.panel.files[2])

    def test_main_window_ocr_updated_refreshes_stats(self):
        from ui.main_frame import MainWindow
        window = MainWindow()
        try:
            window.file_list.clear()
            window.file_list.add_file_info(self._info(
                'text.pdf', path='/tmp/text.pdf', amount=100.0, invoice_code='CODE1'))
            window.file_list.add_file_info(self._info(
                'scan.png', path='/tmp/scan.png', _ocr_pending=True))
            window._update_stats()
            self.assertEqual(window.ledger_total_label.text(), '¥100.00')
            window._on_file_ocr_updated({
                'path': '/tmp/scan.png', 'amount': 200.0, 'tax_amount': 23.01,
                'invoice_date': '2026-07-17', 'invoice_code': 'CODE2',
                '_source': 'ocr', '_confidence': 0.9, '_needs_review': False,
            })
            self.assertEqual(window.ledger_total_label.text(), '¥300.00')
            self.assertEqual(window.file_list.table.item(1, 3).text(), '200.00')
            self.assertEqual(window.file_list.get_all_files(),
                             ['/tmp/text.pdf', '/tmp/scan.png'])
        finally:
            window.close()
            window.deleteLater()


if __name__ == '__main__':
    unittest.main()
