#!/usr/bin/env python3
"""
本地 OCR 服务模块

功能描述:
    为图片票据与无文字层 PDF 提供本地、离线、可降级的 OCR 识别能力：
    - 懒加载 OCR 引擎（RapidOCR + ONNX Runtime），缺依赖/缺模型时静默降级；
    - 图像预处理：EXIF 方向修正、长边档位缩放（1280/1920/2800）、对比度增强；
    - PDF 页面渲染（PyMuPDF）与统一结果结构 `{text, lines, img_w, img_h}`；
    - 内存结果缓存（路径 + 大小 + mtime + 档位），避免重复识别；
    - 字段解析委托给 `core.ocr_field_parser`。

离线与隐私:
    识别全程在本机完成，不发起任何网络请求；模型随包分发或从本地目录加载。
"""

from __future__ import annotations

import copy
import io
import json
import logging
import os
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from .ocr_field_parser import DEFAULT_FIELD_CONFIDENCE, parse_ocr_result

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------
DEFAULT_OCR_CONFIG: Dict[str, Any] = {
    'ocr_enabled': False,
    'ocr_precision': 'standard',
    'ocr_min_confidence': 0.3,
}

# 精度档位 -> 长边像素
PRECISION_LONG_EDGE: Dict[str, int] = {
    'fast': 1280,
    'standard': 1920,
    'precise': 2800,
}

# config.json 路径（与 code/ui/main_frame.py 的 CONFIG_FILE 指向同一文件）
OCR_CONFIG_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config.json'
)

# 自定义模型目录（可选）：放入 det/rec/cls 三个 onnx 文件后优先使用
_HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.path.join(os.path.dirname(_HERE), 'res', 'ocr_models')

# 打包后可能的模型目录位置（PyInstaller onedir: _MEIPASS 下）
_MODEL_DIR_CANDIDATES = [
    MODEL_DIR,
    os.path.join(getattr(__import__('sys'), '_MEIPASS', ''), 'code', 'res', 'ocr_models'),
    os.path.join(getattr(__import__('sys'), '_MEIPASS', ''), 'res', 'ocr_models'),
]

# 环境变量覆盖（便于 CI 冒烟与 MCP 场景显式开启）
ENV_ENABLED = 'INVOICE_TOOL_OCR_ENABLED'
ENV_PRECISION = 'INVOICE_TOOL_OCR_PRECISION'
ENV_MODEL_DIR = 'INVOICE_TOOL_OCR_MODEL_DIR'

# 无文字层判断阈值：去空白后有效字符数少于此值视为扫描件/图片 PDF
MIN_USABLE_TEXT_CHARS = 20


def load_ocr_config() -> Dict[str, Any]:
    """
    读取 OCR 配置（兼容旧版 config.json 缺少 OCR 键的情况）

    返回值:
        dict: 合并默认值后的 OCR 配置；文件缺失或损坏时返回默认值
    """
    cfg = dict(DEFAULT_OCR_CONFIG)
    try:
        if os.path.exists(OCR_CONFIG_PATH):
            with open(OCR_CONFIG_PATH, 'r', encoding='utf-8') as f:
                data = json.load(f)
            if isinstance(data, dict):
                for key in DEFAULT_OCR_CONFIG:
                    if key in data:
                        cfg[key] = data[key]
    except Exception as exc:  # pragma: no cover - 配置损坏时静默降级
        logger.warning('读取 OCR 配置失败，使用默认配置: %s', exc)

    env_enabled = os.environ.get(ENV_ENABLED)
    if env_enabled is not None:
        cfg['ocr_enabled'] = env_enabled.strip().lower() in ('1', 'true', 'yes', 'on')
    env_precision = os.environ.get(ENV_PRECISION, '').strip().lower()
    if env_precision in PRECISION_LONG_EDGE:
        cfg['ocr_precision'] = env_precision

    if cfg.get('ocr_precision') not in PRECISION_LONG_EDGE:
        cfg['ocr_precision'] = DEFAULT_OCR_CONFIG['ocr_precision']
    try:
        cfg['ocr_min_confidence'] = float(cfg.get('ocr_min_confidence', 0.3))
    except (TypeError, ValueError):
        cfg['ocr_min_confidence'] = 0.3
    return cfg


def is_ocr_enabled() -> bool:
    """OCR 开关是否开启（默认关闭，兼容旧配置缺省）"""
    return bool(load_ocr_config().get('ocr_enabled'))


def _resolve_model_files(model_dir: Optional[str] = None) -> Dict[str, str]:
    """
    解析自定义模型文件路径

    目录内约定文件名（任一组合满足 det+rec 即启用自定义模型）:
        det: ch_PP-OCRv3_det_infer.onnx / det.onnx / *det*.onnx
        rec: ch_PP-OCRv3_rec_infer.onnx / rec.onnx / *rec*.onnx
        cls: ch_ppocr_mobile_v2.0_cls_infer.onnx / cls.onnx / *cls*.onnx（可选）
    """
    directory = model_dir or os.environ.get(ENV_MODEL_DIR) or ''
    result: Dict[str, str] = {}
    if directory:
        candidates = [directory]
    else:
        candidates = [d for d in _MODEL_DIR_CANDIDATES if d and os.path.isdir(d)]
    if not candidates:
        return result

    def _pick(candidates_files: List[str], keyword: str) -> Optional[str]:
        for name in candidates_files:
            path = os.path.join(candidate_dir, name)
            if os.path.isfile(path):
                return path
        try:
            for name in sorted(os.listdir(candidate_dir)):
                lower = name.lower()
                if lower.endswith('.onnx') and keyword in lower:
                    return os.path.join(candidate_dir, name)
        except OSError:
            pass
        return None

    for candidate_dir in candidates:
        if not os.path.isdir(candidate_dir):
            continue
        det = _pick(['ch_PP-OCRv3_det_infer.onnx', 'det.onnx'], 'det')
        rec = _pick(['ch_PP-OCRv3_rec_infer.onnx', 'rec.onnx'], 'rec')
        cls = _pick(['ch_ppocr_mobile_v2.0_cls_infer.onnx', 'cls.onnx'], 'cls')
        if det and rec:
            result['det'] = det
            result['rec'] = rec
            if cls:
                result['cls'] = cls
            break
    return result


def _import_rapidocr():
    """尝试导入 RapidOCR 运行时；缺依赖返回 None。"""
    try:
        from rapidocr_onnxruntime import RapidOCR  # type: ignore
        return RapidOCR
    except Exception:
        pass
    try:
        from rapidocr import RapidOCR  # type: ignore
        return RapidOCR
    except Exception:
        return None


def is_ocr_available() -> bool:
    """OCR 运行时依赖是否可用（不含是否启用的判断）。"""
    return _import_rapidocr() is not None


# ---------------------------------------------------------------------------
# OCR 服务
# ---------------------------------------------------------------------------
class OCRService:
    """
    OCR 识别服务（单例）

    引擎懒加载且单例串行调用，避免 ONNX Runtime / MNN 多线程并发问题。
    任何异常（缺依赖、缺模型、识别失败）都只记日志并返回 None，不向上抛出。
    """

    _instance: Optional['OCRService'] = None
    _instance_lock = threading.Lock()

    def __init__(self) -> None:
        self._engine = None
        self._engine_error: Optional[str] = None
        self._engine_lock = threading.Lock()
        self._infer_lock = threading.Lock()
        self._cache: Dict[Tuple[Any, ...], Dict[str, Any]] = {}

    # ---- 单例 -----------------------------------------------------------
    @classmethod
    def get_instance(cls) -> 'OCRService':
        if cls._instance is None:
            with cls._instance_lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    @classmethod
    def reset_instance(cls) -> None:
        """重置单例（主要供测试使用）"""
        with cls._instance_lock:
            cls._instance = None

    # ---- 引擎 -----------------------------------------------------------
    def _get_engine(self):
        """懒加载引擎；缺依赖或加载失败返回 None 且不抛异常。"""
        if self._engine is not None:
            return self._engine
        if self._engine_error is not None:
            return None
        with self._engine_lock:
            if self._engine is not None:
                return self._engine
            if self._engine_error is not None:
                return None
            rapid_cls = _import_rapidocr()
            if rapid_cls is None:
                self._engine_error = 'OCR 运行时依赖未安装'
                logger.info('OCR 不可用: %s', self._engine_error)
                return None
            try:
                models = _resolve_model_files()
                kwargs: Dict[str, Any] = {}
                if models:
                    kwargs['det_model_path'] = models['det']
                    kwargs['rec_model_path'] = models['rec']
                    if models.get('cls'):
                        kwargs['cls_model_path'] = models['cls']
                try:
                    self._engine = rapid_cls(**kwargs)
                except TypeError:
                    # rapidocr 新版 API 参数名不同，回退默认初始化
                    self._engine = rapid_cls()
                logger.info('OCR 引擎加载完成（models=%s）', bool(models))
                return self._engine
            except Exception as exc:
                self._engine_error = str(exc)
                logger.warning('OCR 引擎加载失败: %s', exc)
                return None

    def available(self) -> bool:
        """引擎是否可用（会触发一次懒加载）"""
        return self._get_engine() is not None

    # ---- 预处理 ---------------------------------------------------------
    @staticmethod
    def _resize_to_long_edge(img, long_edge: int):
        """把图片按比例缩放到指定长边（Lanczos 重采样）"""
        w, h = img.size
        if w <= 0 or h <= 0:
            return img
        current = max(w, h)
        if current == long_edge:
            return img
        scale = long_edge / float(current)
        new_w = max(1, int(round(w * scale)))
        new_h = max(1, int(round(h * scale)))
        from PIL import Image
        return img.resize((new_w, new_h), Image.Resampling.LANCZOS)

    @staticmethod
    def _enhance_contrast(img):
        """直方图 1% 拉伸增强对比度（可选预处理）"""
        from PIL import ImageOps
        try:
            return ImageOps.autocontrast(img, cutoff=1)
        except Exception:
            return img

    def _recognize_pil(self, img, long_edge: int, enhance: bool = True,
                       min_confidence: float = 0.3,
                       orig_size: Optional[Tuple[int, int]] = None
                       ) -> Optional[Dict[str, Any]]:
        """对 PIL 图片执行识别并输出统一结构（坐标映射回原图空间）"""
        engine = self._get_engine()
        if engine is None or img is None:
            return None
        try:
            from PIL import Image  # noqa: F401
            import numpy as np

            orig_w, orig_h = orig_size if orig_size else img.size
            proc = img.convert('RGB')
            if enhance:
                proc = self._enhance_contrast(proc)
            proc = self._resize_to_long_edge(proc, long_edge)
            proc_w, proc_h = proc.size

            with self._infer_lock:
                raw, _elapse = engine(np.array(proc))

            if not raw:
                return None

            sx = orig_w / float(proc_w) if proc_w else 1.0
            sy = orig_h / float(proc_h) if proc_h else 1.0

            lines: List[Dict[str, Any]] = []
            seen = set()
            for item in raw:
                try:
                    box, text, score = item[0], item[1], item[2]
                    score = float(score)
                    text = str(text).strip()
                except (IndexError, TypeError, ValueError):
                    continue
                if not text or score < min_confidence:
                    continue
                xs = [float(p[0]) for p in box]
                ys = [float(p[1]) for p in box]
                x0 = max(0, min(orig_w, int(round(min(xs) * sx))))
                y0 = max(0, min(orig_h, int(round(min(ys) * sy))))
                x1 = max(0, min(orig_w, int(round(max(xs) * sx))))
                y1 = max(0, min(orig_h, int(round(max(ys) * sy))))
                w = max(0, x1 - x0)
                h = max(0, y1 - y0)
                key = (text, x0 // 4, y0 // 4)
                if key in seen:
                    continue
                seen.add(key)
                lines.append({
                    'words': [{
                        'text': text,
                        'x': x0,
                        'y': y0,
                        'w': w,
                        'h': h,
                        'confidence': round(score, 4),
                    }],
                    'confidence': round(score, 4),
                })

            if not lines:
                return None
            # 按阅读顺序（行 → 列）排序
            line_h = max(8, int(orig_h * 0.012))
            lines.sort(key=lambda ln: (
                ln['words'][0]['y'] // line_h,
                ln['words'][0]['x'],
            ))
            text = '\n'.join(ln['words'][0]['text'] for ln in lines)
            return {
                'text': text,
                'lines': lines,
                'img_w': int(orig_w),
                'img_h': int(orig_h),
            }
        except Exception as exc:
            logger.warning('OCR 识别失败: %s', exc)
            return None

    # ---- 对外接口 -------------------------------------------------------
    def recognize_image(self, image_path: str, precision: Optional[str] = None,
                        enhance: bool = True,
                        min_confidence: Optional[float] = None
                        ) -> Optional[Dict[str, Any]]:
        """识别图片文件（自动修正 EXIF 方向）"""
        try:
            if not image_path or not os.path.isfile(image_path):
                return None
            from PIL import Image, ImageOps
            cfg = load_ocr_config()
            precision = precision or cfg['ocr_precision']
            long_edge = PRECISION_LONG_EDGE.get(precision, PRECISION_LONG_EDGE['standard'])
            if min_confidence is None:
                min_confidence = float(cfg.get('ocr_min_confidence', 0.3))

            with Image.open(image_path) as im:
                im = ImageOps.exif_transpose(im)
                orig_size = im.size
                img = im.convert('RGB')
            return self._recognize_pil(img, long_edge, enhance=enhance,
                                       min_confidence=min_confidence,
                                       orig_size=orig_size)
        except Exception as exc:
            logger.warning('图片 OCR 失败 [%s]: %s', image_path, exc)
            return None

    def recognize_pdf_page(self, pdf_path: str, page_index: int = 0,
                           precision: Optional[str] = None,
                           enhance: bool = True,
                           min_confidence: Optional[float] = None
                           ) -> Optional[Dict[str, Any]]:
        """渲染 PDF 指定页面并识别（默认第一页）"""
        try:
            if not pdf_path or not os.path.isfile(pdf_path):
                return None
            import fitz
            from PIL import Image
            cfg = load_ocr_config()
            precision = precision or cfg['ocr_precision']
            long_edge = PRECISION_LONG_EDGE.get(precision, PRECISION_LONG_EDGE['standard'])
            if min_confidence is None:
                min_confidence = float(cfg.get('ocr_min_confidence', 0.3))

            with fitz.open(pdf_path) as doc:
                if len(doc) == 0:
                    return None
                idx = max(0, min(page_index, len(doc) - 1))
                page = doc[idx]
                rect = page.rect
                side = max(rect.width, rect.height, 1.0)
                zoom = long_edge / float(side)
                pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
                if pix.n == 3:
                    img = Image.frombytes('RGB', (pix.width, pix.height), pix.samples)
                else:
                    img = Image.open(io.BytesIO(pix.tobytes('png'))).convert('RGB')
                orig_size = img.size
            return self._recognize_pil(img, long_edge, enhance=enhance,
                                       min_confidence=min_confidence,
                                       orig_size=orig_size)
        except Exception as exc:
            logger.warning('PDF OCR 失败 [%s]: %s', pdf_path, exc)
            return None

    def recognize_file(self, file_path: str, precision: Optional[str] = None,
                       enhance: bool = True,
                       min_confidence: Optional[float] = None
                       ) -> Optional[Dict[str, Any]]:
        """
        识别文件（图片或 PDF，按扩展名分派），带内存缓存
        """
        try:
            if not file_path or not os.path.isfile(file_path):
                return None
            cfg = load_ocr_config()
            precision = precision or cfg['ocr_precision']
            if precision not in PRECISION_LONG_EDGE:
                precision = DEFAULT_OCR_CONFIG['ocr_precision']
            if min_confidence is None:
                min_confidence = float(cfg.get('ocr_min_confidence', 0.3))
            stat = os.stat(file_path)
            cache_key = (
                os.path.abspath(file_path), stat.st_size, stat.st_mtime_ns,
                precision, bool(enhance), round(float(min_confidence), 4),
            )
            cached = self._cache.get(cache_key)
            if cached is not None:
                return copy.deepcopy(cached)

            ext = os.path.splitext(file_path)[1].lower()
            if ext == '.pdf':
                result = self.recognize_pdf_page(file_path, 0, precision,
                                                 enhance, min_confidence)
            else:
                result = self.recognize_image(file_path, precision,
                                              enhance, min_confidence)
            if result is not None:
                # 简单容量控制：超过 64 条时清空旧缓存
                if len(self._cache) >= 64:
                    self._cache.clear()
                self._cache[cache_key] = copy.deepcopy(result)
            return result
        except Exception as exc:
            logger.warning('OCR 识别文件失败 [%s]: %s', file_path, exc)
            return None

    def extract_invoice_fields(self, file_path: str,
                               precision: Optional[str] = None,
                               min_field_confidence: Optional[float] = None
                               ) -> Optional[Dict[str, Any]]:
        """识别文件并解析为发票字段字典；任何失败返回 None。"""
        try:
            result = self.recognize_file(file_path, precision=precision)
            if result is None:
                return None
            if min_field_confidence is None:
                min_field_confidence = DEFAULT_FIELD_CONFIDENCE
            return parse_ocr_result(result, min_field_confidence=min_field_confidence)
        except Exception as exc:
            logger.warning('OCR 字段解析失败 [%s]: %s', file_path, exc)
            return None


def get_ocr_service() -> OCRService:
    """获取 OCR 服务单例"""
    return OCRService.get_instance()


def extract_invoice_fields_by_ocr(file_path: str,
                                  precision: Optional[str] = None
                                  ) -> Optional[Dict[str, Any]]:
    """便捷函数：按 OCR 提取文件发票字段（调用方需自行判断开关/可用性）"""
    return get_ocr_service().extract_invoice_fields(file_path, precision=precision)


__all__ = [
    'DEFAULT_OCR_CONFIG',
    'PRECISION_LONG_EDGE',
    'OCR_CONFIG_PATH',
    'MODEL_DIR',
    'MIN_USABLE_TEXT_CHARS',
    'load_ocr_config',
    'is_ocr_enabled',
    'is_ocr_available',
    'OCRService',
    'get_ocr_service',
    'extract_invoice_fields_by_ocr',
]
