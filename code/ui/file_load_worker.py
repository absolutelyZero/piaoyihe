#!/usr/bin/env python3
"""
PDF 文件加载后台工作线程

该模块提供在后台线程中批量加载 PDF 文件信息的功能，
避免一次性拖入大量文件时阻塞主界面，并通过信号报告进度和结果。
"""

import os
import time

from PySide6.QtCore import QThread, Signal


class FileLoadWorker(QThread):
    """
    PDF 文件加载后台工作线程

    两阶段加载：
    1. 快速入列：逐个构建文件基础信息（不执行 OCR）并 emit `file_loaded`，
       需要 OCR 的图片/扫描件先以空字段行显示；
    2. 后台回填：对需要 OCR 的文件逐个串行识别，完成后 emit `file_ocr_updated`，
       主线程原地更新字段与状态标记。

    属性:
        progress: 进度信号，参数为 (current, total)
        file_loaded: 单个文件基础信息就绪信号，参数为 file_info 字典
        file_ocr_updated: 单个文件 OCR 回填信号，参数为 file_info 字典
        finished: 全部加载完成信号，参数为 (success, message)
        error: 错误信号，参数为 error_message
    """

    progress = Signal(int, int)
    file_loaded = Signal(dict)
    file_ocr_updated = Signal(dict)
    finished = Signal(bool, str)
    error = Signal(str)

    def __init__(self, pdf_handler, file_paths, file_list_panel, parent=None):
        """
        初始化文件加载工作线程

        参数:
            pdf_handler: PDFHandler 实例，用于提取发票字段
            file_paths: 待加载的 PDF 文件路径列表
            file_list_panel: FileListPanel 实例，用于调用基础信息构建与 OCR 回填
            parent: 父对象，用于 Qt 对象生命周期管理
        """
        super().__init__(parent)
        self.pdf_handler = pdf_handler
        self.file_paths = file_paths
        self.file_list_panel = file_list_panel

    def _fallback_file_info(self, file_path):
        """单文件加载异常时的降级信息：空字段行，保证文件仍可加入台账"""
        try:
            if not os.path.exists(file_path):
                return None
            file_size = os.path.getsize(file_path) / 1024
            mod_time = os.path.getmtime(file_path)
            mod_time_str = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(mod_time))
            return {
                'name': os.path.basename(file_path),
                'amount': 0.0,
                'invoice_date': '',
                'invoice_code': '',
                'tax_amount': 0.0,
                'path': file_path,
                'mod_time': mod_time_str,
                'size': f"{file_size:.2f} KB",
                'rotation': 0
            }
        except Exception:
            return None

    def _build_base(self, file_path):
        """阶段 1：构建文件基础信息（兼容仅实现 build_file_info 的面板）"""
        builder = getattr(self.file_list_panel, 'build_base_file_info', None)
        if callable(builder):
            info = builder(self.pdf_handler, file_path)
            if isinstance(info, dict):
                return info
        return self.file_list_panel.build_file_info(self.pdf_handler, file_path)

    def _extract_ocr(self, file_path):
        """阶段 2：调用面板的 OCR 提取入口（未实现或失败返回 None）"""
        extractor = getattr(self.file_list_panel, '_extract_ocr_fields', None)
        if not callable(extractor):
            return None
        return extractor(file_path)

    def _merge_ocr(self, base_info, ocr_info):
        """把 OCR 结果合并进基础行（优先复用面板的合并逻辑）"""
        updated = dict(base_info)
        applier = getattr(self.file_list_panel, '_apply_ocr_fields', None)
        if callable(applier):
            merged = applier(updated, ocr_info)
            if isinstance(merged, dict):
                updated = dict(merged)
        else:
            updated['amount'] = float(ocr_info.get('amount') or 0.0)
            updated['tax_amount'] = float(ocr_info.get('tax_amount') or 0.0)
            updated['invoice_date'] = ocr_info.get('invoice_date') or ''
            updated['invoice_code'] = ocr_info.get('invoice_code') or ''
            updated['_source'] = ocr_info.get('_source', 'ocr')
            updated['_confidence'] = ocr_info.get('_confidence', 0.0)
            updated['_needs_review'] = bool(ocr_info.get('_needs_review', False))
        updated.pop('_ocr_pending', None)
        return updated

    def run(self):
        """
        执行两阶段文件加载任务

        阶段 1 先 emit 全部文件的基础行（文件名等立即显示），阶段 2 再在后台
        逐个串行 OCR 并 emit 回填结果；进度按「入列 + 识别」步数单调推进。
        单个文件失败时降级为空字段并继续处理后续文件。
        """
        try:
            total = len(self.file_paths)
            total_steps = total
            done = 0
            pending = []  # [(file_path, base_info), ...]

            # 阶段 1：快速入列
            for file_path in self.file_paths:
                try:
                    file_info = self._build_base(file_path)
                    if file_info:
                        self.file_loaded.emit(file_info)
                        if file_info.get('_ocr_pending'):
                            pending.append((file_path, file_info))
                            total_steps += 1
                except Exception as e:
                    print(f"加载文件失败 [{file_path}]: {str(e)}")
                    fallback = self._fallback_file_info(file_path)
                    if fallback:
                        self.file_loaded.emit(fallback)

                done += 1
                self.progress.emit(done, total_steps)

            # 阶段 2：后台串行 OCR 回填
            for file_path, base_info in pending:
                try:
                    ocr_info = self._extract_ocr(file_path)
                    if ocr_info:
                        self.file_ocr_updated.emit(self._merge_ocr(base_info, ocr_info))
                    else:
                        self.file_ocr_updated.emit({'path': file_path, '_ocr_pending': False})
                except Exception as e:
                    print(f"OCR 识别失败 [{file_path}]: {str(e)}")
                    self.file_ocr_updated.emit({'path': file_path, '_ocr_pending': False})

                done += 1
                self.progress.emit(done, total_steps)

            self.finished.emit(True, f"已加载 {total} 个文件")

        except Exception as e:
            self.error.emit(str(e))
