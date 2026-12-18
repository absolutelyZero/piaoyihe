#!/usr/bin/env python3
"""
OCR 离线最小验证脚本（PoC / CI 冒烟）

功能描述:
    对指定图片或 PDF（无文字层）执行本地 OCR，输出带坐标/置信度的文本与
    解析后的发票字段，并记录单页识别耗时（用于验收 P50 ≤ 3s）。

用法:
    python scripts/ocr_smoke.py tests/fixtures/invoices/HbPMdk.pdf tests/fixtures/ocr/vat_common.png
    python scripts/ocr_smoke.py --precision standard --runs 5 <file>
"""

import argparse
import json
import os
import statistics
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'code'))

from core.ocr_service import OCRService, PRECISION_LONG_EDGE  # noqa: E402
from core.ocr_field_parser import parse_ocr_result  # noqa: E402


def run_once(service, path, precision):
    """执行一次识别（不走缓存），返回 (result, 耗时秒)"""
    ext = os.path.splitext(path)[1].lower()
    t0 = time.perf_counter()
    if ext == '.pdf':
        result = service.recognize_pdf_page(path, 0, precision=precision)
    else:
        result = service.recognize_image(path, precision=precision)
    elapsed = time.perf_counter() - t0
    return result, elapsed


def main():
    parser = argparse.ArgumentParser(description='OCR 离线最小验证脚本')
    parser.add_argument('files', nargs='+', help='图片或 PDF 文件路径')
    parser.add_argument('--precision', default='standard',
                        choices=list(PRECISION_LONG_EDGE.keys()))
    parser.add_argument('--runs', type=int, default=1, help='每个文件重复识别次数')
    parser.add_argument('--show-lines', action='store_true', help='打印全部词块坐标与置信度')
    args = parser.parse_args()

    service = OCRService.get_instance()
    if not service.available():
        print('OCR 运行时不可用（未安装 rapidocr-onnxruntime / onnxruntime）')
        return 2

    exit_code = 0
    for path in args.files:
        if not os.path.isfile(path):
            print(f'文件不存在: {path}')
            exit_code = 1
            continue
        timings = []
        result = None
        for _ in range(max(1, args.runs)):
            result, elapsed = run_once(service, path, args.precision)
            timings.append(elapsed)
        p50 = statistics.median(timings)
        summary = {
            'file': os.path.basename(path),
            'precision': args.precision,
            'long_edge': PRECISION_LONG_EDGE[args.precision],
            'runs': len(timings),
            'elapsed_s': [round(t, 3) for t in timings],
            'p50_s': round(p50, 3),
            'lines': len(result['lines']) if result else 0,
            'img_size': [result['img_w'], result['img_h']] if result else None,
        }
        if args.show_lines and result:
            summary['items'] = [
                {
                    'text': w['text'],
                    'box': [w['x'], w['y'], w['w'], w['h']],
                    'confidence': w['confidence'],
                }
                for line in result['lines'] for w in line['words']
            ]
        info = parse_ocr_result(result) if result else None
        summary['fields'] = {
            k: v for k, v in (info or {}).items()
            if k in ('amount', 'tax_amount', 'invoice_date', 'invoice_code',
                     'invoice_type', 'invoice_type_key', 'buyer_name',
                     'seller_name', 'product_type', '_source', '_needs_review')
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    return exit_code


if __name__ == '__main__':
    sys.exit(main())
