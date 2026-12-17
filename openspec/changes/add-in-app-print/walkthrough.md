# 离屏走查记录（6.3）

环境：macOS，`QT_QPA_PLATFORM=offscreen`，`clean_venv/bin/python`（PySide6 + PyMuPDF），
3 份合成发票 PDF（红 / 绿 / 蓝整页填充），布局默认横向 1×1，处理模式「普通」，
输出路径输入框预填一个不存在的 `should_not_exist.pdf`。

走查结果（2026-12-17）：

1. 空台账：`print_btn.isHidden() == False`，`isEnabled() == False`，tooltip 为
   「请先添加发票文件后再打印」。
2. 添加 3 份文件后：`print_btn` 可见且可用，`objectName() == "primaryButton"`，
   位于「合并 PDF」右侧。
3. 点击输出条「打印」（`MainWindow._on_print()`）：
   - 后台准备线程合并出 `piaoyihe_print_*/print.pdf`，主线程弹出 fake 打印对话框并接受；
   - `print_finished` 收到 `(True, "打印完成")`。
4. 打印输出（`QPrinter.PdfFormat` 捕获）：1 页，842×595 pt（横向 A4），含栅格图像内容。
5. 同参数直接 `PDFHandler.merge_pdfs`：1 页，842×595 pt，页数与页面尺寸一致。
6. 输出路径输入框指向的 `should_not_exist.pdf` 未被创建；专用临时目录在任务结束后被删除，
   无 `piaoyihe_print_*` 残留。
7. 打印偏好仅写入 QSettings INI 文件，应用 `config.json` 键集合不变。

自动化覆盖：`QT_QPA_PLATFORM=offscreen clean_venv/bin/python -m unittest tests.test_in_app_print`
（39 项全通过）。
