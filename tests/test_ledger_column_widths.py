#!/usr/bin/env python3
"""
台账列宽可调与持久化的离屏回归测试

覆盖三件事：默认列宽是唯一来源、配置文件里的列宽能被正确应用且坏数据
整体回落、拖动后的回调经去抖只触发一次。不依赖真实发票样本，也不改写
项目 config.json（用 .testtmp 下的临时配置）。
"""

import json
import os
import sys
import tempfile
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (os.path.join(_ROOT, "code"), os.path.join(_ROOT, ".pylibs")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


def _pump(ms):
    """跑事件循环 ms 毫秒，用于等待去抖定时器。"""
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


class ColumnWidthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        from core.pdf_handler import PDFHandler
        from ui.file_list import FileListPanel

        cls.FileListPanel = FileListPanel
        cls.pdf_handler = PDFHandler()

    def _panel(self):
        panel = self.FileListPanel(self.pdf_handler)
        panel.resize(976, 500)
        self.app.processEvents()
        self.addCleanup(panel.deleteLater)
        return panel

    # ---- 默认值 ----

    def test_01_default_widths_match_constant(self):
        """未注入任何列宽时，九列宽度等于模块常量。"""
        from ui.file_list import DEFAULT_COLUMN_WIDTHS

        panel = self._panel()
        self.assertEqual(len(DEFAULT_COLUMN_WIDTHS), 9)
        self.assertEqual(panel.current_column_widths(), list(DEFAULT_COLUMN_WIDTHS))

    def test_02_every_column_is_user_resizable(self):
        """九列都是 Interactive：用户能拖，路径列不再被 Stretch 接管。"""
        from PySide6.QtWidgets import QHeaderView

        panel = self._panel()
        header = panel.table.horizontalHeader()
        for column in range(9):
            self.assertEqual(
                header.sectionResizeMode(column),
                QHeaderView.ResizeMode.Interactive,
                column,
            )

    # ---- 应用配置值 ----

    def test_03_apply_valid_widths(self):
        """合法配置被整体采用。"""
        panel = self._panel()
        wanted = [40, 170, 200, 90, 90, 90, 160, 100, 90]
        self.assertTrue(panel.apply_column_widths(wanted))
        self.assertEqual(panel.current_column_widths(), wanted)

    def test_04_apply_rejects_bad_length(self):
        """列数不匹配时整体回落到默认值。"""
        from ui.file_list import DEFAULT_COLUMN_WIDTHS

        panel = self._panel()
        self.assertFalse(panel.apply_column_widths([40, 170, 200]))
        self.assertEqual(panel.current_column_widths(), list(DEFAULT_COLUMN_WIDTHS))

    def test_05_apply_rejects_bad_type(self):
        """含非数字项时整体回落，不做部分采用。"""
        from ui.file_list import DEFAULT_COLUMN_WIDTHS

        panel = self._panel()
        self.assertFalse(
            panel.apply_column_widths([40, 170, "x", 90, 90, 90, 160, 100, 90])
        )
        self.assertEqual(panel.current_column_widths(), list(DEFAULT_COLUMN_WIDTHS))

    def test_06_apply_tolerates_missing_field(self):
        """配置里没有该键（None）时静默使用默认值。"""
        from ui.file_list import DEFAULT_COLUMN_WIDTHS

        panel = self._panel()
        self.assertFalse(panel.apply_column_widths(None))
        self.assertEqual(panel.current_column_widths(), list(DEFAULT_COLUMN_WIDTHS))

    # ---- 去抖回调 ----

    def test_07_resize_emits_once_after_debounce(self):
        """连续拖动只在静默后回调一次，且宽度是最终值。"""
        panel = self._panel()
        seen = []
        panel.column_widths_changed.connect(seen.append)

        for width in (170, 180, 190, 200):
            panel.table.setColumnWidth(1, width)
        self.assertEqual(seen, [])

        _pump(600)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][1], 200)

    def test_08_programmatic_apply_does_not_echo(self):
        """程序注入列宽不应反向触发写盘回调。"""
        panel = self._panel()
        seen = []
        panel.column_widths_changed.connect(seen.append)
        panel.apply_column_widths([40, 170, 200, 90, 90, 90, 160, 100, 90])
        _pump(600)
        self.assertEqual(seen, [])

    def test_09_restore_default_emits_once(self):
        """恢复默认后宽度等于常量，并立即回调一次供上层持久化。"""
        from ui.file_list import DEFAULT_COLUMN_WIDTHS

        panel = self._panel()
        panel.apply_column_widths([40, 170, 200, 90, 90, 90, 160, 100, 90])
        seen = []
        panel.column_widths_changed.connect(seen.append)
        panel.restore_default_column_widths()
        self.assertEqual(panel.current_column_widths(), list(DEFAULT_COLUMN_WIDTHS))
        self.assertEqual(len(seen), 1)

    def test_10_header_has_restore_menu(self):
        """表头启用了自定义右键菜单（数据区菜单保持原样）。"""
        from PySide6.QtCore import Qt

        panel = self._panel()
        self.assertEqual(
            panel.table.horizontalHeader().contextMenuPolicy(),
            Qt.ContextMenuPolicy.CustomContextMenu,
        )
        self.assertEqual(
            panel.table.contextMenuPolicy(),
            Qt.ContextMenuPolicy.CustomContextMenu,
        )

    # ---- 空态与滚动 ----

    def test_15_resize_keeps_empty_overlay_filled(self):
        """空态下调整列宽，投放带仍铺满视口。"""
        from PySide6.QtWidgets import QFrame

        panel = self._panel()
        overlay = QFrame()
        panel.set_empty_overlay(overlay)
        self.app.processEvents()
        before = overlay.geometry()
        self.assertGreater(before.width(), 0)

        panel.table.setColumnWidth(1, 260)
        self.app.processEvents()
        after = overlay.geometry()
        self.assertEqual(after.width(), before.width())
        self.assertEqual(after.height(), before.height())

    def test_16_horizontal_scrollbar_follows_total_width(self):
        """列总宽超过视口时横向滚动条可用，各列保持设定宽度。"""
        panel = self._panel()
        panel.resize(600, 400)
        panel.show()
        self.app.processEvents()
        scrollbar = panel.table.horizontalScrollBar()
        self.assertGreater(scrollbar.maximum(), 0)

        panel.table.setColumnWidth(1, 400)
        self.app.processEvents()
        self.assertEqual(panel.table.columnWidth(1), 400)
        self.assertGreater(scrollbar.maximum(), 0)


class ColumnWidthPersistenceTests(unittest.TestCase):
    """经 MainWindow 的读写链路验证 config.json 往返。"""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        from ui.tokens import apply_application_style

        apply_application_style(cls.app)

    def setUp(self):
        import ui.main_frame as mf

        self.mf = mf
        self._orig_config = mf.CONFIG_FILE
        self._tmp_dir = tempfile.mkdtemp(
            prefix="piaoyihe_cw_", dir=os.path.join(_ROOT, ".testtmp")
        )
        self.tmp_config = os.path.join(self._tmp_dir, "config.json")
        self._write_config({"ignored_version": "0.0.1", "mode": "图像"})
        mf.CONFIG_FILE = self.tmp_config
        self._windows = []

    def tearDown(self):
        # 必须先关窗再恢复 CONFIG_FILE：closeEvent 会调用 _save_config()，
        # 顺序反了就会把测试里的列宽写进项目真实的 config.json。
        for window in self._windows:
            window.close()
        self._windows = []
        self.mf.CONFIG_FILE = self._orig_config

    def _write_config(self, payload):
        with open(self.tmp_config, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False)

    def _read_config(self):
        with open(self.tmp_config, "r", encoding="utf-8") as fh:
            return json.load(fh)

    def _window(self):
        window = self.mf.MainWindow()
        self._windows.append(window)
        return window

    def test_11_saved_widths_restored_on_startup(self):
        """重启后按配置里的列宽还原。"""
        wanted = [40, 170, 200, 90, 90, 90, 160, 100, 90]
        self._write_config({"column_widths": wanted})
        window = self._window()
        self.assertEqual(window.file_list.current_column_widths(), wanted)

    def test_12_resize_persists_without_clobbering_other_keys(self):
        """拖动后写盘，且 ignored_version 等既有键保持原值。"""
        window = self._window()
        window.file_list.table.setColumnWidth(1, 200)
        _pump(600)
        saved = self._read_config()
        self.assertEqual(len(saved.get("column_widths", [])), 9)
        self.assertEqual(saved["column_widths"][1], 200)
        self.assertEqual(saved.get("ignored_version"), "0.0.1")

    def test_13_missing_key_falls_back_without_writing(self):
        """旧配置没有列宽字段时按默认值渲染，且不主动写回该键。"""
        from ui.file_list import DEFAULT_COLUMN_WIDTHS

        window = self._window()
        self.assertEqual(
            window.file_list.current_column_widths(), list(DEFAULT_COLUMN_WIDTHS)
        )
        self.assertNotIn("column_widths", self._read_config())

    def test_14_corrupt_value_falls_back(self):
        """配置里的列宽损坏时回落默认值，启动不报错。"""
        from ui.file_list import DEFAULT_COLUMN_WIDTHS

        self._write_config({"column_widths": ["a", "b", "c"]})
        window = self._window()
        self.assertEqual(
            window.file_list.current_column_widths(), list(DEFAULT_COLUMN_WIDTHS)
        )


if __name__ == "__main__":
    unittest.main()
