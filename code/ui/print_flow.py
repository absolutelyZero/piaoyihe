#!/usr/bin/env python3
"""应用内打印流程

把「按当前排版打印」拆成四个可测试的部分：

* ``build_print_job``：纯函数，装配一次打印任务的数据快照；
* ``PrintPrepareWorker``：后台线程里调用 ``PDFHandler.merge_pdfs`` 生成打印用临时 PDF；
* ``render_pdf_to_printer``：用 PyMuPDF 逐页栅格化并绘制到 QPrinter（页码、份数、等比居中）；
* ``PrintController``：串起「准备 → 打印对话框 → 输出 → 清理」并对外发信号；
* ``PrintPreferences``：把上次打印机 / 份数 / 双面 / 颜色保存到 QSettings（不写 config.json）。

线程约定：``QPrintDialog``、``QPrinter`` 的绘制都只能在 GUI 线程执行；
只有临时 PDF 的合并在 ``PrintPrepareWorker`` 中进行。
"""

from __future__ import annotations

import os
import shutil
import tempfile

import fitz
from PySide6.QtCore import QCoreApplication, QEventLoop, QObject, QSettings, QThread, Signal
from PySide6.QtGui import QImage, QPageLayout, QPageSize, QPainter
from PySide6.QtPrintSupport import QAbstractPrintDialog, QPrintDialog, QPrinter, QPrinterInfo
from PySide6.QtWidgets import QDialog


# ---------------------------------------------------------------------------
# 任务快照
# ---------------------------------------------------------------------------
def build_print_job(entries, layout, mode, pdf_path):
    """装配一次打印任务的数据快照。

    ``entries`` 逐项浅拷贝成独立字典，之后界面修改列表不会影响已启动的任务；
    ``layout`` 也做一层浅拷贝。本函数不触碰磁盘与 Qt 对象。
    """
    copied_entries = [dict(item) if isinstance(item, dict) else item for item in (entries or [])]
    return {
        "entries": copied_entries,
        "layout": dict(layout or {}),
        "mode": mode,
        "pdf_path": pdf_path,
    }


# ---------------------------------------------------------------------------
# 后台准备：临时 PDF
# ---------------------------------------------------------------------------
class PrintPrepareWorker(QThread):
    """在后台把打印快照合并成临时 PDF。

    信号与 ``MergeWorker`` 同风格：``progress(current, total)``、
    ``finished(success, message)``、``error(error_message)``。
    """

    progress = Signal(int, int)
    finished = Signal(bool, str)
    error = Signal(str)

    def __init__(self, pdf_handler, entries, output_path, layout, mode,
                 batch_size=50, parent=None):
        super().__init__(parent)
        self.pdf_handler = pdf_handler
        self.entries = entries
        self.output_path = output_path
        self.layout = layout
        self.mode = mode
        self.batch_size = batch_size

    def run(self):
        try:
            def on_progress(current, total):
                self.progress.emit(current, total)

            result = self.pdf_handler.merge_pdfs(
                self.entries,
                self.output_path,
                self.layout,
                mode=self.mode,
                batch_size=self.batch_size,
                progress_callback=on_progress,
            )
            if result:
                self.finished.emit(True, "打印内容准备完成")
            else:
                self.finished.emit(False, "打印内容准备失败，请检查文件或日志")
        except Exception as e:  # noqa: BLE001 - 线程内异常必须转成信号
            self.error.emit(str(e))


# ---------------------------------------------------------------------------
# 打印偏好（QSettings，不写 config.json）
# ---------------------------------------------------------------------------
class PrintPreferences:
    """上次成功打印的打印机 / 份数 / 双面 / 颜色。

    默认使用显式 INI 格式的用户级 QSettings（组织 ``piaoyihe``，应用
    ``print-preferences``）；测试可注入 ``QSettings(临时文件, IniFormat)``。
    """

    ORGANIZATION = "piaoyihe"
    APPLICATION = "print-preferences"

    _DUPLEX_FROM_KEY = {
        "none": QPrinter.DuplexMode.DuplexNone,
        "long": QPrinter.DuplexMode.DuplexLongSide,
        "short": QPrinter.DuplexMode.DuplexShortSide,
    }
    _DUPLEX_TO_KEY = {v: k for k, v in _DUPLEX_FROM_KEY.items()}

    def __init__(self, settings=None):
        if settings is not None:
            self._settings = settings
        else:
            self._settings = QSettings(
                QSettings.Format.IniFormat,
                QSettings.Scope.UserScope,
                self.ORGANIZATION,
                self.APPLICATION,
            )

    @classmethod
    def _normalize_duplex(cls, value):
        if isinstance(value, QPrinter.DuplexMode):
            return value if value in cls._DUPLEX_TO_KEY else QPrinter.DuplexMode.DuplexNone
        return cls._DUPLEX_FROM_KEY.get(str(value or "").lower(), QPrinter.DuplexMode.DuplexNone)

    def load(self):
        """读取偏好；无记录或记录失效时回落到安全默认值。"""
        printer_name = self._settings.value("printer", "") or ""
        printer_name = str(printer_name)
        try:
            available = list(QPrinterInfo.availablePrinterNames() or [])
        except Exception:  # noqa: BLE001 - 没有打印服务时按不可用处理
            available = []
        if not printer_name or (available and printer_name not in available):
            try:
                printer_name = QPrinterInfo.defaultPrinterName() or ""
            except Exception:  # noqa: BLE001
                printer_name = ""

        raw_copies = self._settings.value("copies", 1)
        try:
            copies = int(raw_copies)
        except (TypeError, ValueError):
            copies = 1
        copies = max(1, min(99, copies))

        duplex = self._normalize_duplex(self._settings.value("duplex", "none"))
        color_raw = str(self._settings.value("color", "color") or "color").lower()
        color = (
            QPrinter.ColorMode.GrayScale
            if color_raw == "grayscale"
            else QPrinter.ColorMode.Color
        )
        return {
            "printer": printer_name,
            "copies": copies,
            "duplex": duplex,
            "color": color,
        }

    def save(self, printer_name, copies, duplex, color):
        """保存成功打印后的最终值（含能力回退后的双面 / 颜色）。"""
        try:
            copies = max(1, min(99, int(copies)))
        except (TypeError, ValueError):
            copies = 1
        self._settings.setValue("printer", str(printer_name or ""))
        self._settings.setValue("copies", copies)
        self._settings.setValue("duplex", self._DUPLEX_TO_KEY.get(duplex, "none"))
        self._settings.setValue(
            "color",
            "grayscale" if color == QPrinter.ColorMode.GrayScale else "color",
        )
        try:
            self._settings.sync()
        except Exception:  # noqa: BLE001
            pass


# ---------------------------------------------------------------------------
# 打印机能力回退
# ---------------------------------------------------------------------------
def apply_printer_capabilities(printer):
    """按打印机支持的能力校正双面 / 颜色，返回需要告知用户的降级说明。

    在打印对话框确认之后调用：若用户选择的能力不在 ``QPrinterInfo`` 报告的
    支持列表里，则回退到单面 / 彩色，并返回中文说明列表。
    """
    notes = []
    try:
        info = QPrinterInfo(printer)
    except Exception:  # noqa: BLE001
        return notes

    try:
        supported_duplex = list(info.supportedDuplexModes() or [])
    except Exception:  # noqa: BLE001
        supported_duplex = []
    try:
        current_duplex = printer.duplex()
        if (
            supported_duplex
            and current_duplex != QPrinter.DuplexMode.DuplexNone
            and current_duplex not in supported_duplex
        ):
            printer.setDuplex(QPrinter.DuplexMode.DuplexNone)
            notes.append("当前打印机不支持所选双面方式，已改为单面打印")
    except Exception:  # noqa: BLE001
        pass

    try:
        supported_colors = list(info.supportedColorModes() or [])
    except Exception:  # noqa: BLE001
        supported_colors = []
    try:
        current_color = printer.colorMode()
        if (
            supported_colors
            and current_color == QPrinter.ColorMode.GrayScale
            and current_color not in supported_colors
        ):
            printer.setColorMode(QPrinter.ColorMode.Color)
            notes.append("当前打印机不支持黑白打印，已改为彩色打印")
    except Exception:  # noqa: BLE001
        pass

    return notes


# ---------------------------------------------------------------------------
# 逐页绘制到 QPrinter
# ---------------------------------------------------------------------------
def _resolve_page_indices(page_count, printer, page_range=None):
    """把页码范围解析为 0 基页下标列表（1 基闭区间，自动夹取）。"""
    if page_count <= 0:
        return []
    if page_range is not None:
        start, end = page_range
    elif printer.printRange() == QPrinter.PrintRange.PageRange:
        start, end = printer.fromPage(), printer.toPage()
    else:
        return list(range(page_count))
    try:
        start = int(start)
        end = int(end)
    except (TypeError, ValueError):
        return list(range(page_count))
    start = max(1, start)
    end = min(page_count, end)
    if start > end:
        raise ValueError(f"页码范围无效: {start}-{end}（共 {page_count} 页）")
    return list(range(start - 1, end))


def render_pdf_to_printer(pdf_path, printer, page_range=None, progress_callback=None):
    """把 PDF 逐页等比居中绘制到 ``printer`` 的当前页面。

    * 图像按 ``dpi = max(150, min(printer.resolution(), 600))`` 栅格化；
    * 内容完整放入 ``printer.pageRect(DevicePixel)``，等比缩放居中，不裁切；
    * 页码：``printer.printRange() == PageRange`` 时用 ``fromPage()/toPage()``
      （1 基），``page_range=(start, end)`` 可显式指定；其它范围按全部页；
    * 份数：读取 ``printer.copyCount()`` 后立即 ``setCopyCount(1)``，由本函数
      按「份在外、页在内」循环绘制，同页图像在各份之间复用。
    """
    doc = fitz.open(pdf_path)
    try:
        page_count = len(doc)
        page_indices = _resolve_page_indices(page_count, printer, page_range)
        if not page_indices:
            raise ValueError("没有可打印的页面")

        copies = max(1, int(printer.copyCount() or 1))
        printer.setCopyCount(1)

        try:
            resolution = int(printer.resolution() or 300)
        except Exception:  # noqa: BLE001
            resolution = 300
        dpi = max(150, min(resolution, 600))
        zoom = dpi / 72.0

        cache = {} if copies > 1 else None

        def get_image(index):
            if cache is not None and index in cache:
                return cache[index]
            page = doc[index]
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
            image = QImage(
                pix.samples,
                pix.width,
                pix.height,
                pix.stride,
                QImage.Format.Format_RGB888,
            ).copy()
            if cache is not None:
                cache[index] = image
            return image

        painter = QPainter()
        total = copies * len(page_indices)
        done = 0
        try:
            if not painter.begin(printer):
                raise RuntimeError("无法开始打印绘制")
            first_page = True
            for _copy in range(copies):
                for index in page_indices:
                    if not first_page:
                        printer.newPage()
                    first_page = False
                    image = get_image(index)
                    rect = printer.pageRect(QPrinter.Unit.DevicePixel)
                    rect_w = float(rect.width())
                    rect_h = float(rect.height())
                    if rect_w <= 0 or rect_h <= 0:
                        raise RuntimeError("打印可绘制区域无效")
                    scale = min(rect_w / image.width(), rect_h / image.height())
                    draw_w = image.width() * scale
                    draw_h = image.height() * scale
                    draw_x = float(rect.x()) + (rect_w - draw_w) / 2.0
                    draw_y = float(rect.y()) + (rect_h - draw_h) / 2.0
                    painter.drawImage(
                        _qrectf(draw_x, draw_y, draw_w, draw_h),
                        image,
                    )
                    done += 1
                    if progress_callback is not None:
                        progress_callback(done, total)
                    QCoreApplication.processEvents(
                        QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents
                    )
        finally:
            if painter.isActive():
                painter.end()
    finally:
        doc.close()


def _qrectf(x, y, width, height):
    from PySide6.QtCore import QRectF
    return QRectF(x, y, width, height)


# ---------------------------------------------------------------------------
# 打印控制器
# ---------------------------------------------------------------------------
class PrintController(QObject):
    """一次打印任务的完整状态机：准备 → 对话框 → 输出 → 清理。

    信号：
      * ``prepare_progress(int, int)`` 准备临时 PDF 的进度；
      * ``prepare_finished(bool, str)`` 准备结束；
      * ``printing_progress(int, int)`` 已绘制的页数 / 总页数；
      * ``print_finished(bool, str)`` 最终回执（取消时 ok=False 且 message 以「已取消」开头）；
      * ``state_changed(bool)`` busy 变化。

    测试注入点：
      * ``_create_dialog(printer)``：默认返回 ``QPrintDialog(printer)``；patch 它返回
        带 ``exec()`` 的假对象（返回 1/True 表示接受、0 表示取消）即可免弹窗；
      * 模块级 ``render_pdf_to_printer``：patch 它可跳过真实绘制；
      * 构造参数 ``preferences`` 可注入使用临时 INI 文件的 ``PrintPreferences``。
    """

    prepare_progress = Signal(int, int)
    prepare_finished = Signal(bool, str)
    printing_progress = Signal(int, int)
    print_finished = Signal(bool, str)
    state_changed = Signal(bool)

    def __init__(self, parent=None, pdf_handler=None, preferences=None):
        super().__init__(parent)
        if pdf_handler is None:
            from core.pdf_handler import PDFHandler
            pdf_handler = PDFHandler()
        self._pdf_handler = pdf_handler
        self._preferences = preferences if preferences is not None else PrintPreferences()
        self._busy = False
        self._worker = None
        self._temp_dir = None
        self._temp_pdf = None
        self._layout = {}

    # ---- 状态 ----
    @property
    def busy(self):
        return bool(self._busy)

    def _set_busy(self, busy):
        busy = bool(busy)
        if self._busy != busy:
            self._busy = busy
            self.state_changed.emit(busy)

    # ---- 临时目录 ----
    def _remove_temp(self):
        temp_dir = self._temp_dir
        self._temp_dir = None
        self._temp_pdf = None
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def _new_temp_pdf(self):
        temp_dir = tempfile.mkdtemp(prefix="piaoyihe_print_")
        self._temp_dir = temp_dir
        self._temp_pdf = os.path.join(temp_dir, "print.pdf")
        return self._temp_pdf

    def cleanup(self):
        """等待仍在运行的准备线程并删除临时目录（窗口关闭时调用）。"""
        worker = self._worker
        self._worker = None
        if worker is not None:
            try:
                if worker.isRunning():
                    worker.wait(5000)
            except Exception:  # noqa: BLE001
                pass
        self._remove_temp()
        self._busy = False

    # ---- 入口 ----
    def start_from_snapshot(self, entries, layout, mode):
        """台账来源：后台合并临时 PDF，完成后进入打印对话框。"""
        if self._busy:
            return False
        self._remove_temp()
        pdf_path = self._new_temp_pdf()
        job = build_print_job(entries, layout, mode, pdf_path)
        self._layout = job["layout"]
        self._set_busy(True)
        worker = PrintPrepareWorker(
            pdf_handler=self._pdf_handler,
            entries=job["entries"],
            output_path=pdf_path,
            layout=job["layout"],
            mode=job["mode"],
            batch_size=50,
        )
        self._worker = worker
        worker.progress.connect(self.prepare_progress.emit)
        worker.finished.connect(self._on_prepare_finished)
        worker.error.connect(self._on_prepare_error)
        worker.start()
        return True

    def start_from_file(self, pdf_path, layout):
        """合并输出文件来源：不再合并，直接进入打印对话框。"""
        if self._busy:
            return False
        self._remove_temp()
        self._temp_pdf = pdf_path
        self._layout = dict(layout or {})
        self._set_busy(True)
        self._begin_dialog()
        return True

    # ---- 准备阶段 ----
    def _on_prepare_finished(self, success, message):
        self._worker = None
        if not success:
            self.prepare_finished.emit(False, message)
            self._finish(False, f"打印准备失败：{message}")
            return
        self.prepare_finished.emit(True, message)
        self._begin_dialog()

    def _on_prepare_error(self, error_message):
        self._worker = None
        self.prepare_finished.emit(False, error_message)
        self._finish(False, f"打印准备失败：{error_message}")

    # ---- 对话框与输出 ----
    def _create_dialog(self, printer):
        """默认创建系统打印对话框；测试可 patch 本方法返回假对话框。"""
        dialog = QPrintDialog(printer, self.parent())
        try:
            dialog.setOption(QAbstractPrintDialog.PrintDialogOption.PrintToFile, False)
        except Exception:  # noqa: BLE001
            pass
        return dialog

    def _begin_dialog(self):
        pdf_path = self._temp_pdf
        if not pdf_path or not os.path.exists(pdf_path):
            self._finish(False, "打印准备失败：没有可打印的内容")
            return
        try:
            names = list(QPrinterInfo.availablePrinterNames() or [])
            default_name = QPrinterInfo.defaultPrinterName() or ""
        except Exception:  # noqa: BLE001
            names, default_name = [], ""
        if not names or not default_name:
            self._finish(False, "当前没有可用打印机，请先安装或连接打印机")
            return

        try:
            prefs = self._preferences.load()
            printer = QPrinter(QPrinter.PrinterMode.HighResolution)
            printer_name = prefs.get("printer") or default_name
            if printer_name:
                printer.setPrinterName(printer_name)
            if not printer.isValid():
                self._finish(False, "当前没有可用打印机，请先安装或连接打印机")
                return
            printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
            landscape = str(self._layout.get("orientation", "portrait")) == "landscape"
            printer.setPageOrientation(
                QPageLayout.Orientation.Landscape
                if landscape
                else QPageLayout.Orientation.Portrait,
            )
            printer.setFullPage(False)
            printer.setCopyCount(int(prefs.get("copies", 1) or 1))
            printer.setDuplex(prefs.get("duplex", QPrinter.DuplexMode.DuplexNone))
            printer.setColorMode(prefs.get("color", QPrinter.ColorMode.Color))
        except Exception as e:  # noqa: BLE001
            self._finish(False, f"打印失败：{e}")
            return

        try:
            dialog = self._create_dialog(printer)
        except Exception as e:  # noqa: BLE001
            self._finish(False, f"打印失败：{e}")
            return

        try:
            accepted = dialog.exec()
        except Exception as e:  # noqa: BLE001
            self._finish(False, f"打印失败：{e}")
            return
        try:
            accepted = int(accepted) == int(QDialog.DialogCode.Accepted)
        except (TypeError, ValueError):
            accepted = bool(accepted)
        if not accepted:
            self._finish(False, "已取消打印")
            return

        try:
            copies = max(1, int(printer.copyCount() or 1))
            notes = apply_printer_capabilities(printer)
            try:
                render_pdf_to_printer(
                    pdf_path,
                    printer,
                    progress_callback=lambda current, total: self.printing_progress.emit(current, total),
                )
            except Exception as e:  # noqa: BLE001
                try:
                    printer.abort()
                except Exception:  # noqa: BLE001
                    pass
                self._finish(False, f"打印失败：{e}")
                return
            try:
                self._preferences.save(
                    printer.printerName(),
                    copies,
                    printer.duplex(),
                    printer.colorMode(),
                )
            except Exception:  # noqa: BLE001
                pass
            message = "打印完成"
            if notes:
                message += "　·　" + "；".join(notes)
            self._finish(True, message)
        except Exception as e:  # noqa: BLE001
            try:
                printer.abort()
            except Exception:  # noqa: BLE001
                pass
            self._finish(False, f"打印失败：{e}")

    def _finish(self, ok, message):
        self._remove_temp()
        self._worker = None
        self._set_busy(False)
        self.print_finished.emit(bool(ok), str(message))

