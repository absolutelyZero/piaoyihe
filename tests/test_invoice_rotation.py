#!/usr/bin/env python3
"""
单张发票旋转的离屏回归测试

覆盖：角度归一化、行内状态与信号、菜单结构、首列角标与 tooltip、
悬浮预览方向、渲染条目排序、合并与打印使用的条目、PDF / 图片 / OFD
按顺时针角度渲染，以及纯路径调用的兼容性。不依赖真实发票样本，
也不改写项目 config.json。
"""

import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (os.path.join(_ROOT, "code"), os.path.join(_ROOT, ".pylibs")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# 注意：必须先导入 PySide6 再导入 fitz（本机 PyMuPDF/Qt 在 offscreen 下
# 反序导入会触发原生段错误）。
from PySide6.QtCore import QPoint, QSize, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QMenu  # noqa: E402

import fitz  # noqa: E402

_APP = QApplication.instance() or QApplication([])


def _layout(**overrides):
    config = {
        "orientation": "landscape",
        "rows": 1,
        "cols": 1,
        "rotate": 0,
        "margins": {"top": 0, "bottom": 0, "left": 0, "right": 0},
        "show_crop_marks": False,
        "crop_mark_left": 0,
        "crop_mark_right": 0,
    }
    config.update(overrides)
    return config


def _file_info(path, name, amount=0.0, invoice_date="2026-01-01", code=""):
    return {
        "name": name,
        "amount": amount,
        "invoice_date": invoice_date,
        "invoice_code": code,
        "tax_amount": 0.0,
        "path": path,
        "mod_time": "2026-01-01 00:00:00",
        "size": "1.00 KB",
        "rotation": 0,
    }


class RotationModelTests(unittest.TestCase):
    def test_normalize_rotation(self):
        from ui.file_list import normalize_rotation

        cases = {
            0: 0,
            360: 0,
            450: 90,
            -90: 270,
            None: 0,
            "abc": 0,
            90: 90,
            180: 180,
            270: 270,
        }
        for raw, expected in cases.items():
            self.assertEqual(normalize_rotation(raw), expected, raw)


class RotationPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from core.pdf_handler import PDFHandler
        from ui.file_list import FileListPanel

        cls.FileListPanel = FileListPanel
        cls.pdf_handler = PDFHandler()

    def setUp(self):
        self.tmp = tempfile.mkdtemp(
            prefix="piaoyihe_rotation_", dir=os.path.join(_ROOT, ".testtmp")
        )
        self.addCleanup(self._cleanup)
        self.paths = []
        for idx, name in enumerate(("a.pdf", "b.pdf", "c.pdf")):
            path = os.path.join(self.tmp, name)
            doc = fitz.open()
            page = doc.new_page(width=595, height=842)
            page.insert_text((72, 100), name, fontsize=12)
            doc.save(path)
            doc.close()
            self.paths.append(path)

    def _cleanup(self):
        import shutil

        shutil.rmtree(self.tmp, ignore_errors=True)

    def _panel(self):
        panel = self.FileListPanel(self.pdf_handler)
        panel.resize(976, 500)
        for idx, path in enumerate(self.paths):
            panel.add_file_info(
                _file_info(
                    path,
                    os.path.basename(path),
                    amount=(idx + 1) * 10.0,
                    invoice_date=f"2026-01-0{idx + 1}",
                )
            )
        _APP.processEvents()
        self.addCleanup(panel.deleteLater)
        return panel

    # ---- 1.x 行内状态 ----
    def test_get_set_rotation_and_signal(self):
        panel = self._panel()
        emitted = []
        panel.rotation_changed.connect(lambda: emitted.append(True))

        self.assertTrue(panel.set_file_rotation(1, 90))
        self.assertEqual(panel.get_file_rotation(1), 90)
        self.assertEqual(panel.files[1]["rotation"], 90)
        self.assertEqual(len(emitted), 1)

        self.assertTrue(panel.set_file_rotation(1, 90))
        self.assertEqual(len(emitted), 1, "同一角度重复设置不应再发信号")

        self.assertTrue(panel.set_file_rotation(1, 180))
        self.assertEqual(len(emitted), 2)

        self.assertFalse(panel.set_file_rotation(-1, 90))
        self.assertFalse(panel.set_file_rotation(99, 90))

    def test_legacy_file_info_without_rotation(self):
        panel = self._panel()
        info = _file_info(self.paths[0] + ".missing", "legacy.pdf")
        info.pop("rotation")
        panel.add_file_info(info)
        _APP.processEvents()
        row = len(panel.files) - 1
        self.assertEqual(panel.get_file_rotation(row), 0)
        self.assertEqual(panel.table.item(row, 0).toolTip(), "悬停查看预览")

    # ---- 1.5 角度随行绑定 ----
    def test_rotation_follows_move_sort_rename_and_delete(self):
        panel = self._panel()
        panel.set_file_rotation(1, 90)  # b.pdf

        panel.table.selectRow(1)
        self.assertTrue(panel.move_up())
        items = panel.get_render_items()
        self.assertEqual(items[0]["path"], self.paths[1])
        self.assertEqual(items[0]["rotation"], 90)

        # 按金额排序（get_render_items 与 get_all_files 一样按升序取键），
        # b 的角度仍绑定在自己身上，不随排序丢失
        panel._on_sort_changed(3, Qt.SortOrder.DescendingOrder)
        items = panel.get_render_items("amount")
        b_items = [item for item in items if item["path"] == self.paths[1]]
        self.assertEqual(len(b_items), 1)
        self.assertEqual(b_items[0]["rotation"], 90)
        self.assertEqual(items[0]["path"], self.paths[0])

        panel.update_file_path(self.paths[1], self.paths[1] + ".renamed")
        renamed = [
            item for item in panel.get_render_items("amount")
            if item["path"].endswith(".renamed")
        ]
        self.assertEqual(len(renamed), 1)
        self.assertEqual(renamed[0]["rotation"], 90)

        panel._on_sort_changed(3, Qt.SortOrder.AscendingOrder)
        idx = next(i for i, f in enumerate(panel.files) if f["path"].endswith(".renamed"))
        panel.table.selectRow(idx)
        panel.delete_selected()
        self.assertFalse(any(f["path"].endswith(".renamed") for f in panel.files))

    # ---- 2.x 右键菜单 ----
    @staticmethod
    def _rotate_submenu(menu):
        for action in menu.actions():
            if action.menu() is not None:
                return action.menu()
        return None

    def test_menu_structure_and_state(self):
        panel = self._panel()
        menu = QMenu()
        panel._populate_context_menu(menu, 1)
        from ui.file_list import IconMenuAction

        def _action_text(action):
            if isinstance(action, IconMenuAction):
                return [
                    label.text()
                    for label in action.defaultWidget().findChildren(QLabel)
                    if label.objectName() in ("iconMenuLabel", "dangerMenuLabel")
                ]
            return [action.text()] if action.text() else []

        texts = []
        for action in menu.actions():
            texts.extend(_action_text(action))
        for expected in ("打开文件", "在文件夹中显示", "导出列表"):
            self.assertIn(expected, texts)
        danger = [
            a for a in menu.actions()
            if isinstance(a, IconMenuAction)
            and a.defaultWidget().objectName() == "dangerMenuRow"
        ]
        self.assertEqual(len(danger), 1)
        self.assertEqual(_action_text(danger[0]), ["删除"])

        submenu = self._rotate_submenu(menu)
        self.assertIsNotNone(submenu)
        self.assertEqual(submenu.title(), "旋转")
        submenu_texts = []
        for action in submenu.actions():
            submenu_texts.extend(_action_text(action))
        self.assertEqual(
            submenu_texts,
            ["顺时针旋转 90°", "逆时针旋转 90°", "旋转 180°", "恢复原方向"],
        )
        self.assertFalse(submenu.actions()[-1].isEnabled())

        panel.set_file_rotation(1, 90)
        menu2 = QMenu()
        panel._populate_context_menu(menu2, 1)
        submenu2 = self._rotate_submenu(menu2)
        # 角度写在入口行文字里，子菜单标题随之同步（QWidgetAction::setMenu 行为）
        rotate_row = [a for a in menu2.actions() if a.menu() is submenu2][0]
        self.assertIn("90", " ".join(_action_text(rotate_row)))
        self.assertIn("90", submenu2.title())
        self.assertTrue(submenu2.actions()[-1].isEnabled())

    def test_rotate_row_aligns_with_other_items(self):
        """「旋转」入口与其他条目同构：图标列与文字列逐像素对齐，并带子菜单提示。"""
        panel = self._panel()
        menu = QMenu()
        panel._populate_context_menu(menu, 1)
        menu.adjustSize()
        menu.show()
        _APP.processEvents()
        from ui.file_list import IconMenuAction

        def row_geometry(action):
            widget = action.defaultWidget()
            row = menu.actionGeometry(action)
            labels = widget.findChildren(QLabel)
            icon = [lbl for lbl in labels if lbl.objectName() not in
                    ("iconMenuLabel", "dangerMenuLabel", "menuChevron")][0]
            caption = [lbl for lbl in labels if lbl.objectName() in
                       ("iconMenuLabel", "dangerMenuLabel")][0]
            chevron = [lbl for lbl in labels if lbl.objectName() == "menuChevron"]
            return (row.x() + icon.x(), row.x() + caption.x(), bool(chevron))

        rows = [a for a in menu.actions() if isinstance(a, IconMenuAction)]
        self.assertEqual(len(rows), 5)
        geometry = [row_geometry(a) for a in rows]
        self.assertEqual(len({(icon_x, caption_x) for icon_x, caption_x, _ in geometry}), 1)
        # 只有「旋转」这一行带下一级菜单提示
        self.assertEqual([has_chevron for _, _, has_chevron in geometry],
                         [False, False, True, False, False])
        menu.hide()

    def test_rotate_row_click_opens_submenu(self):
        """点击「旋转」行弹出子菜单；选完一项后父子菜单一并关闭。"""
        from PySide6.QtCore import QEventLoop, QPointF, QTimer
        from PySide6.QtGui import QMouseEvent
        from ui.file_list import IconMenuAction

        panel = self._panel()
        menu = QMenu()
        panel._populate_context_menu(menu, 1)
        menu.adjustSize()
        menu.show()
        _APP.processEvents()

        row = [a for a in menu.actions() if a.menu() is not None][0]
        widget = row.defaultWidget()
        press = QMouseEvent(
            QMouseEvent.Type.MouseButtonPress,
            QPointF(10, 10),
            widget.mapToGlobal(QPoint(10, 10)),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(widget, press)
        loop = QEventLoop()
        QTimer.singleShot(150, loop.quit)
        loop.exec()
        submenu = row.menu()
        self.assertTrue(submenu.isVisible())
        # 子菜单贴在入口行右侧，不遮住父菜单条目
        row_right = menu.pos().x() + menu.actionGeometry(row).right()
        self.assertGreaterEqual(submenu.pos().x(), row_right)

        submenu.actions()[0].trigger()  # 顺时针 90
        _APP.processEvents()
        self.assertEqual(panel.get_file_rotation(1), 90)
        self.assertFalse(submenu.isVisible())
        self.assertFalse(menu.isVisible())

    def test_menu_actions_only_touch_selected_row(self):
        panel = self._panel()
        menu = QMenu()
        panel._populate_context_menu(menu, 1)
        submenu = self._rotate_submenu(menu)

        submenu.actions()[0].trigger()  # 顺时针 90
        self.assertEqual(panel.get_file_rotation(0), 0)
        self.assertEqual(panel.get_file_rotation(1), 90)
        self.assertEqual(panel.get_file_rotation(2), 0)

        panel.set_file_rotation(1, 270)
        menu = QMenu()
        panel._populate_context_menu(menu, 1)
        submenu = self._rotate_submenu(menu)
        submenu.actions()[1].trigger()  # 逆时针 90
        self.assertEqual(panel.get_file_rotation(1), 180)

        menu = QMenu()
        panel._populate_context_menu(menu, 1)
        submenu = self._rotate_submenu(menu)
        submenu.actions()[2].trigger()  # 180
        self.assertEqual(panel.get_file_rotation(1), 0)
        submenu.actions()[3].trigger()  # 恢复原方向
        self.assertEqual(panel.get_file_rotation(1), 0)

    # ---- 3.2 角标 ----
    def test_badge_and_tooltip(self):
        from ui.file_list import PREVIEW_ICON_SIZE

        panel = self._panel()
        size = QSize(PREVIEW_ICON_SIZE, PREVIEW_ICON_SIZE)
        img0 = panel.table.item(0, 0).icon().pixmap(size).toImage()
        panel.set_file_rotation(1, 90)
        panel.set_file_rotation(2, 180)
        img1 = panel.table.item(1, 0).icon().pixmap(size).toImage()
        img2 = panel.table.item(2, 0).icon().pixmap(size).toImage()
        self.assertNotEqual(bytes(img0.constBits()), bytes(img1.constBits()))
        self.assertNotEqual(bytes(img0.constBits()), bytes(img2.constBits()))
        self.assertIn("90°", panel.table.item(1, 0).toolTip())
        self.assertIn("180°", panel.table.item(2, 0).toolTip())
        self.assertNotIn("旋转", panel.table.item(0, 0).toolTip())

    def test_badge_keeps_eye_aligned(self):
        """加角标不得移动眼睛：已旋转行的眼睛像素包围盒与未旋转行完全一致。"""
        from ui.file_list import PREVIEW_ICON_SIZE

        panel = self._panel()
        size = QSize(PREVIEW_ICON_SIZE, PREVIEW_ICON_SIZE)
        plain = panel.table.item(0, 0).icon().pixmap(size).toImage()
        panel.set_file_rotation(1, 90)
        rotated = panel.table.item(1, 0).icon().pixmap(size).toImage()

        def eye_bbox(image, skip_accent=False):
            xs, ys = [], []
            for y in range(image.height()):
                for x in range(image.width()):
                    color = image.pixelColor(x, y)
                    if color.alpha() < 20:
                        continue
                    # 角标是主色蓝，跳过它只量眼睛（深灰描边）
                    if skip_accent and color.blue() - color.red() > 40:
                        continue
                    xs.append(x)
                    ys.append(y)
            return (min(xs), min(ys), max(xs), max(ys))

        self.assertEqual(eye_bbox(plain), eye_bbox(rotated, skip_accent=True))
        # 画布尺寸与表格图标尺寸一致，Qt 不会二次缩放
        self.assertEqual(panel.table.iconSize(), QSize(PREVIEW_ICON_SIZE, PREVIEW_ICON_SIZE))

    def test_badge_follows_theme_accent(self):
        from ui.theme import AppTheme

        from ui.file_list import PREVIEW_ICON_SIZE

        panel = self._panel()
        panel.set_file_rotation(1, 90)
        for dark in (False, True):
            panel.apply_theme(dark)
            image = panel.table.item(1, 0).icon().pixmap(
                QSize(PREVIEW_ICON_SIZE, PREVIEW_ICON_SIZE)
            ).toImage()
            accent = QColor(AppTheme(dark).tokens["accent"])
            # 角标是 8px 细描边，抗锯齿会产生大量混合色，允许小幅偏差
            near_accent = any(
                abs(image.pixelColor(x, y).red() - accent.red()) <= 8
                and abs(image.pixelColor(x, y).green() - accent.green()) <= 8
                and abs(image.pixelColor(x, y).blue() - accent.blue()) <= 8
                for y in range(image.height())
                for x in range(image.width())
            )
            self.assertTrue(near_accent, f"dark={dark}")

    # ---- 4.1 渲染条目 ----
    def test_render_items_follow_sorting(self):
        panel = self._panel()
        panel.set_file_rotation(2, 270)
        for sort_by in ("list", "date", "amount"):
            paths = [item["path"] for item in panel.get_render_items(sort_by)]
            self.assertEqual(paths, panel.get_all_files(sort_by))
        items = panel.get_render_items("list")
        self.assertEqual(items[2]["rotation"], 270)
        self.assertEqual(items[0]["rotation"], 0)
        # 每项都是独立字典
        self.assertIsNot(items[0], items[1])


class RotationPreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from core.pdf_handler import PDFHandler
        from ui.file_list import FileListPanel

        cls.FileListPanel = FileListPanel
        cls.pdf_handler = PDFHandler()

    def setUp(self):
        self.tmp = tempfile.mkdtemp(
            prefix="piaoyihe_preview_", dir=os.path.join(_ROOT, ".testtmp")
        )
        self.addCleanup(self._cleanup_image)
        self.image_path = os.path.join(self.tmp, "half.png")
        image = QImage(100, 200, QImage.Format.Format_RGB32)
        image.fill(QColor("blue"))
        for y in range(100):
            for x in range(100):
                image.setPixelColor(x, y, QColor("red"))
        image.save(self.image_path)

    def _cleanup_image(self):
        import shutil

        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_preview_rotates_clockwise(self):
        panel = self.FileListPanel(self.pdf_handler)
        self.addCleanup(panel.deleteLater)
        popup = panel.preview_popup

        popup.show_preview(self.image_path, QPoint(10, 10), 90)
        _APP.processEvents()
        pixmap = popup.image_label.pixmap()
        self.assertLessEqual(pixmap.width(), 780)
        self.assertLessEqual(pixmap.height(), 980)
        image = pixmap.toImage()
        right = image.pixelColor(int(image.width() * 0.8), image.height() // 2)
        left = image.pixelColor(int(image.width() * 0.2), image.height() // 2)
        self.assertEqual(right.name(), "#ff0000")
        self.assertEqual(left.name(), "#0000ff")

        popup.show_preview(self.image_path, QPoint(10, 10), 0)
        _APP.processEvents()
        image = popup.image_label.pixmap().toImage()
        top = image.pixelColor(image.width() // 2, int(image.height() * 0.2))
        bottom = image.pixelColor(image.width() // 2, int(image.height() * 0.8))
        self.assertEqual(top.name(), "#ff0000")
        self.assertEqual(bottom.name(), "#0000ff")
        popup.hide_preview()


class MergeRotationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(
            prefix="piaoyihe_merge_rotation_", dir=os.path.join(_ROOT, ".testtmp")
        )
        self.addCleanup(self._cleanup)
        self.handler = None

    def _cleanup(self):
        import shutil

        shutil.rmtree(self.tmp, ignore_errors=True)

    def _handler(self):
        from core.pdf_handler import PDFHandler

        return PDFHandler()

    def _make_pdf(self, name="src.pdf", width=595, height=842):
        path = os.path.join(self.tmp, name)
        doc = fitz.open()
        page = doc.new_page(width=width, height=height)
        page.insert_text((72, 100), "MARKER", fontsize=14)
        page.draw_rect(fitz.Rect(50, 50, 150, 150), color=None, fill=(1, 0, 0))
        doc.save(path)
        doc.close()
        return path

    def _make_png(self, name="half.png"):
        path = os.path.join(self.tmp, name)
        image = QImage(100, 200, QImage.Format.Format_RGB32)
        image.fill(QColor("blue"))
        for y in range(100):
            for x in range(100):
                image.setPixelColor(x, y, QColor("red"))
        image.save(path)
        return path

    @staticmethod
    def _red_bbox(pix):
        xs, ys = [], []
        for y in range(0, pix.height, 4):
            for x in range(0, pix.width, 4):
                r, g, b = pix.pixel(x, y)[:3]
                if r > 200 and g < 80 and b < 80:
                    xs.append(x)
                    ys.append(y)
        if not xs:
            return None
        return min(xs), min(ys), max(xs), max(ys)

    def _merged_page(self, entries, mode="普通", layout=None):
        from core.pdf_handler import PDFHandler

        handler = self._handler()
        out = os.path.join(self.tmp, f"out_{mode}.pdf")
        self.assertTrue(
            handler.merge_pdfs(entries, out, layout or _layout(), mode=mode)
        )
        doc = fitz.open(out)
        self.addCleanup(doc.close)
        self.assertEqual(len(doc), 1)
        return doc[0]

    def test_normalize_render_items(self):
        from core.pdf_handler import PDFHandler

        handler = PDFHandler()
        items = handler._normalize_render_items(
            [
                "/tmp/a.pdf",
                {"path": "/tmp/b.pdf", "rotation": 90},
                {"path": "/tmp/c.pdf", "rotation": 45},
                {"rotation": 90},
                None,
            ]
        )
        self.assertEqual(
            items,
            [("/tmp/a.pdf", 0), ("/tmp/b.pdf", 90), ("/tmp/c.pdf", 0)],
        )

    def test_pdf_rotates_clockwise_in_both_modes(self):
        src = self._make_pdf()
        for mode in ("普通", "图像"):
            page = self._merged_page([{"path": src, "rotation": 90}], mode=mode)
            width, height = page.rect.width, page.rect.height
            bbox = self._red_bbox(page.get_pixmap(dpi=72))
            self.assertIsNotNone(bbox)
            x0, y0, x1, y1 = bbox
            self.assertGreater(x0, width * 0.5, mode)
            self.assertLess(y1, height * 0.5, mode)
            # 内容完整落在页面内
            self.assertGreaterEqual(x0, 0)
            self.assertGreaterEqual(y0, 0)
            self.assertLessEqual(x1, width)
            self.assertLessEqual(y1, height)
            if mode == "普通":
                words = page.get_text("words")
                self.assertTrue(words)
                self.assertGreater(words[0][0], width * 0.5)
                self.assertLess(words[0][1], height * 0.5)

    def test_layout_rotate_legacy_and_override_priority(self):
        src_a = self._make_pdf("a.pdf")
        src_b = self._make_pdf("b.pdf")
        layout = _layout(rows=1, cols=2, rotate=90)
        page = self._merged_page(
            [
                src_a,
                {"path": src_b, "rotation": 180},
            ],
            layout=layout,
        )
        width = page.rect.width
        pix = page.get_pixmap(dpi=72)
        bboxes = [self._red_bbox(pix)]
        self.assertIsNotNone(bboxes[0])

        # 第二张单独 180°：源左上角应落在单元格右下区域
        words = [w for w in page.get_text("words")]
        self.assertTrue(words)
        right_cell_words = [w for w in words if w[0] > width / 2]
        self.assertTrue(right_cell_words)
        self.assertGreater(right_cell_words[0][0], width * 0.75)
        self.assertGreater(right_cell_words[0][1], page.rect.height * 0.5)

    def test_pure_paths_stay_unrotated(self):
        src = self._make_pdf()
        page = self._merged_page([src])
        pix = page.get_pixmap(dpi=72)
        bbox = self._red_bbox(pix)
        self.assertIsNotNone(bbox)
        x0, y0, _x1, y1 = bbox
        self.assertLess(x0, page.rect.width * 0.5)
        self.assertLess(y0, page.rect.height * 0.5)

    def test_png_rotates_clockwise(self):
        png = self._make_png()
        page = self._merged_page([{"path": png, "rotation": 90}])
        pix = page.get_pixmap(dpi=72)
        bbox = self._red_bbox(pix)
        self.assertIsNotNone(bbox)
        x0, y0, _x1, _y1 = bbox
        self.assertGreater(x0, page.rect.width * 0.5)
        self.assertLess(y0, page.rect.height * 0.5)

    def test_ofd_pages_rotate(self):
        png = self._make_png()
        with patch("core.pdf_handler.render_ofd_pages", return_value=[png]) as mocked:
            page = self._merged_page([{"path": "invoice.ofd", "rotation": 90}])
        mocked.assert_called_once()
        pix = page.get_pixmap(dpi=72)
        bbox = self._red_bbox(pix)
        self.assertIsNotNone(bbox)
        self.assertGreater(bbox[0], page.rect.width * 0.5)

    def test_rotated_pdf_keeps_stamp_annotation(self):
        path = os.path.join(self.tmp, "stamp.pdf")
        doc = fitz.open()
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 100), "STAMP", fontsize=12)
        stamp = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 80, 80), 0)
        stamp.set_rect(fitz.IRect(0, 0, 80, 80), (1, 0, 0))
        annot = page.add_stamp_annot(fitz.Rect(300, 500, 380, 580), stamp=stamp)
        annot.update()
        doc.save(path)
        doc.close()

        for mode in ("普通", "图像"):
            out_page = self._merged_page(
                [{"path": path, "rotation": 90}], mode=mode
            )
            pix = out_page.get_pixmap(dpi=72)
            red = sum(
                1
                for y in range(0, pix.height, 4)
                for x in range(0, pix.width, 4)
                if pix.pixel(x, y)[0] > 0.8 and pix.pixel(x, y)[1] < 0.2
            )
            self.assertGreater(red, 0, f"监制章在 {mode} 模式下应保留")

    def test_small_cell_keeps_invoice_inside(self):
        src = self._make_pdf()
        layout = _layout(rows=2, cols=2, rotate=0)
        page = self._merged_page([{"path": src, "rotation": 90}], layout=layout)
        cell_w = page.rect.width / 2
        cell_h = page.rect.height / 2
        bbox = self._red_bbox(page.get_pixmap(dpi=72))
        self.assertIsNotNone(bbox)
        x0, y0, x1, y1 = bbox
        self.assertGreaterEqual(x0, 0)
        self.assertGreaterEqual(y0, 0)
        self.assertLessEqual(x1, cell_w)
        self.assertLessEqual(y1, cell_h)


class _SignalStub:
    """无参信号占位：DummyWorker 只用于断言合并入参，不真正发信号。"""

    def connect(self, _slot):
        return None


class RotationMainFrameTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui.tokens import apply_application_style

        apply_application_style(_APP)
        import ui.main_frame as mf

        cls.mf = mf
        cls._orig_config = mf.CONFIG_FILE
        cls.tmp = tempfile.mkdtemp(
            prefix="piaoyihe_rotation_ui_", dir=os.path.join(_ROOT, ".testtmp")
        )
        cls.config_path = os.path.join(cls.tmp, "config.json")
        with open(cls.config_path, "w", encoding="utf-8") as fh:
            json.dump({"preview_enabled": False}, fh)
        mf.CONFIG_FILE = cls.config_path
        cls.window = mf.MainWindow()
        # 构造时 _update_stats() 会排一个 500ms 预览定时器；测试里先停掉，
        # 避免它和旋转去抖混淆（否则会统计到额外的刷新调用）。
        if cls.window.preview_timer:
            cls.window.preview_timer.stop()
        cls.window.preview_timer = None

    @classmethod
    def tearDownClass(cls):
        cls.window.close()
        cls.mf.CONFIG_FILE = cls._orig_config
        import shutil

        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.window.file_list.clear()
        self.tmp_files = tempfile.mkdtemp(
            prefix="piaoyihe_rotation_ui_files_", dir=os.path.join(_ROOT, ".testtmp")
        )
        self.addCleanup(self._cleanup_files)
        self.paths = []
        for idx, name in enumerate(("a.pdf", "b.pdf")):
            path = os.path.join(self.tmp_files, name)
            doc = fitz.open()
            doc.new_page(width=595, height=842)
            doc.save(path)
            doc.close()
            self.paths.append(path)
            self.window.file_list.add_file_info(
                _file_info(path, name, amount=(idx + 1) * 10.0)
            )
        _APP.processEvents()

    def _cleanup_files(self):
        import shutil

        shutil.rmtree(self.tmp_files, ignore_errors=True)

    def tearDown(self):
        if self.window.preview_timer:
            self.window.preview_timer.stop()
        self.window.preview_timer = None
        self.window.worker = None

    def test_preview_passes_render_items_and_duplicates_dicts(self):
        panel = self.window.file_list
        panel.set_file_rotation(1, 90)
        self.window.duplicate_copy_checkbox.setChecked(True)
        captured = {}

        def fake_merge(entries, *args, **kwargs):
            captured["entries"] = entries
            return False

        with patch.object(self.window.pdf_handler, "merge_pdfs", side_effect=fake_merge):
            self.window._generate_preview_images(viewport_width=600, max_pages=1)

        entries = captured["entries"]
        self.assertEqual(len(entries), 4)
        self.assertTrue(all(isinstance(item, dict) for item in entries))
        self.assertEqual([item["rotation"] for item in entries], [0, 0, 90, 90])
        self.assertIsNot(entries[0], entries[2])

    def test_merge_all_uses_render_items(self):
        panel = self.window.file_list
        panel.set_file_rotation(1, 180)
        self.window.duplicate_copy_checkbox.setChecked(False)
        output = os.path.join(self.tmp_files, "out.pdf")
        self.window.path_edit.setText(output)

        captured = {}

        class _DummyWorker:
            progress = _SignalStub()
            finished = _SignalStub()
            error = _SignalStub()

            def __init__(self, **kwargs):
                captured.update(kwargs)

            def isRunning(self):
                return False

            def start(self):
                captured["started"] = True

        with patch.object(self.mf, "MergeWorker", _DummyWorker):
            self.window._on_merge_all()

        self.assertTrue(captured.get("started"))
        entries = captured["pdf_paths"]
        self.assertEqual([item["rotation"] for item in entries], [0, 180])
        self.window.worker = None

    def test_rotation_debounces_preview_without_saving_config(self):
        if self.window.preview_timer:
            self.window.preview_timer.stop()
        self.window.preview_timer = None
        calls = []
        self.window._update_preview = lambda: calls.append(True)
        before = os.path.getmtime(self.config_path)
        self.window.file_list.set_file_rotation(0, 90)
        _pump(100)
        self.assertEqual(calls, [])
        _pump(400)
        self.assertEqual(len(calls), 1)
        self.assertEqual(os.path.getmtime(self.config_path), before)


def _pump(ms):
    from PySide6.QtCore import QEventLoop, QTimer

    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


if __name__ == "__main__":
    unittest.main()