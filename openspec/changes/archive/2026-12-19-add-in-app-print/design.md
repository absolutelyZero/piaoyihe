# Design

## Context

见 `proposal.md` 的 Why。与设计直接相关的现状（`code/ui/main_frame.py`、`code/ui/shell.py`）：

- `_on_print()`（`main_frame.py:1318` 起）在 UI 线程同步调用 `pdf_handler.merge_pdfs(..., mode="普通")` 生成 `tempfile.NamedTemporaryFile(delete=False)` 的临时 PDF，再 `QDesktopServices.openUrl` 交给系统默认程序；临时文件从不删除，未传当前处理模式，也不含进度或并发保护。
- `shell.py:629-634` 创建了 `window.print_btn` 但 `setVisible(False)`；`print_checkbox` 文本是「合并后打开」，`_on_merge_finished` 却在它勾选时调用 `_on_print()`；真正名为「合并后打印」的 `print_after_checkbox` 没有任何读取方。
- `_generate_preview_images`、`_on_merge_all`、`_on_print` 三处各自重复「`get_render_items(sort_by)` + 一式两份复制字典」的快照逻辑；`MergeWorker`（`ui/merge_worker.py`）只封装 `merge_pdfs`，无取消能力。
- 排版参数统一由 `_get_current_layout()` 生成，固定 A4（横向 842×595 pt / 竖向 595×842 pt），页边距单位 mm；`PDFHandler.merge_pdfs` 已能按条目旋转、混合 PDF/图片/OFD 与两种模式输出 A4 页。
- 依赖为 PySide6 6.11.2（自带 `QtPrintSupport`）与 PyMuPDF；`invoice_tool.spec` / `invoice_tool_win.spec` 的 `hiddenimports` 只列了 QtCore/QtGui/QtWidgets/QtNetwork，没有 `PySide6.QtPrintSupport`。仓库未使用 `QSettings`，也无 `setOrganizationName`。
- `config.json` 键集合被 `merge-configuration-ui` 规范锁定；测试 `tests/test_ui_shell.py::test_12_config_keys_unchanged` 断言不得新增字段。

## Goals / Non-Goals

**Goals:**
- 一次点击 → 后台准备临时 PDF → 主线程弹出应用内 `QPrintDialog` → 确认后由本应用直接驱动打印机；全程不打开外部程序。
- 打印内容与同参数合并 PDF 逐页一致，复用唯一一份快照构造逻辑。
- 打印偏好不落入 `config.json`，跨平台（Windows / macOS）与打包产物可用。

**Non-Goals:**
- 不做无对话框的静默直打、不做自绘打印预览窗口、不做自定义纸张或手动缩放倍率。
- 不改 `PDFHandler.merge_pdfs`、`MergeWorker` 的公开签名与 MCP / CLI 行为，不改 `config.json` 键。
- 不处理真实打印机驱动的平台差异（如 Windows 打印后台处理程序队列状态轮询）；以 `QPrinter` 的返回与异常为准。

## Decisions

### 决策 1：一个入口 `_on_print()`，两条来源，共用同一套打印控制器

新增 `code/ui/print_flow.py`，包含：

- `build_print_job(...) -> dict`：纯函数，输入渲染条目、布局字典、模式、临时文件路径；只做数据装配。
- `PrintPrepareWorker(QThread)`：在后台调用 `PDFHandler.merge_pdfs(entries, temp_pdf, layout, mode=mode, batch_size=50, progress_callback=...)`，信号 `progress(int,int)` / `finished(bool,str)` / `error(str)`；与 `MergeWorker` 结构相同但输出到专用临时目录。
- `PrintPreferences`：`QSettings` 的薄封装，键见决策 5。
- `render_pdf_to_printer(pdf_path, printer, page_range, progress_callback=None) -> None`：用 PyMuPDF 逐页渲染并 `QPainter` 画到 `QPrinter`，逐份重复、处理页码范围与份数、支持进度回调与中断。
- `PrintController(QObject)`：持有当前 worker、临时目录与上次布局，负责「准备 → 弹框 → 打印 → 清理 → 信号回传给 MainWindow」。对外信号：`prepare_progress`、`prepare_finished`、`printing_progress`、`print_finished(ok, message)`、`state_changed(busy)`。

`MainWindow._on_print(source='ledger')` 是唯一入口：

1. 台账来源：用 `_collect_render_snapshot()`（决策 2）取得快照 → `PrintController.start_from_snapshot(...)`。
2. 合并后打印来源：`_on_merge_finished` 成功时调用 `PrintController.start_from_file(output_path, layout_at_merge_start, ...)`，**不再合并**，直接把刚生成的输出文件交给 `render_pdf_to_printer`；该文件不属于临时文件，清理时不得删除。
3. `_on_merge_finished` 的接线改为：`print_checkbox`（合并后打开）→ `_on_open_output()`；`print_after_checkbox`（合并后打印）→ `_on_print(source='merged')`；两者独立判断。

否决：为合并后打印再起一个 `MergeWorker`。既浪费一次合并，也会因为列表在合并期间被改动而与刚保存的文件不一致。

### 决策 2：快照构造收敛到 `_collect_render_snapshot()`

在 `MainWindow` 新增 `_collect_render_snapshot()`，返回 `(entries, layout, mode)`：`entries = file_list.get_render_items(_get_current_sort_by())`，若「一式两份」勾选则 `[dict(item) for item in entries for _ in range(2)]`，`layout = _get_current_layout()`，`mode = mode_combo.currentText()`。`_on_merge_all`、`_generate_preview_images`、`_on_print` 全部改用它（预览仍只取前几页），消除三份重复。打印点击那一刻同步调用并保存为本次任务不可变快照，后续列表变化不影响本次任务。

否决：把快照留在 `FileListPanel` 或 worker 里再读界面。界面对象跨线程读取不安全，且会把「当前状态」误当成「点击时状态」。

### 决策 3：用 PyMuPDF 栅格化 + `QPainter` 绘制到 `QPrinter`，不引入 QtPdf

`QPrintDialog` 接受一个已配置的 `QPrinter`，对话框关闭后同一对象即带上了用户选择的打印机、份数、双面、颜色、页码范围。打印实现：

1. `QPrinter(QPrinter.PrinterMode.HighResolution)`；`setPageSize(QPageSize(A4))`；按快照 `layout['orientation']` 设 `Landscape`/`Portrait`；`setFullPage(False)`。纸张大小与方向由工具排版决定（合并 PDF 已是 A4 页面），对话框中的纸张选项只作为系统对话框展示，不在打印时重新排版。
2. 逐页：`doc = fitz.open(temp_pdf)`；`pix = doc[page_index].get_pixmap(matrix=fitz.Matrix(dpi/72, dpi/72), alpha=False)`；`QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()`。`dpi = max(150, min(printer.resolution(), 600))`——300/600 dpi 对发票足够清晰，1200 dpi 会把单页内存放大 16 倍。
3. 目标矩形：取 `printer.pageRect(QPrinter.Unit.DevicePixel)` 的宽高（`fullPage(False)` 下原点在可打印区左上角）；`scale = min(rect_w / pix_w, rect_h / pix_h)`，`target = QSizeF(pix_w*scale, pix_h*scale)` 居中 `painter.drawImage(QRectF(...), image)`。保持比例、不裁切；源页与可打印区同为横向 A4 时即 1:1 铺满。
4. 页码范围：`printer.printRange() == QPrinter.PrintRange.PageRange` 时取 `fromPage()` / `toPage()`（1 基）并夹到 `[1, pageCount]`，`from > to` 视为错误并中止；`AllPages` 或其它值按全部页。
5. 份数：对话框后读取 `copies = max(1, printer.copyCount())`，随即 `printer.setCopyCount(1)`，由应用按「份在外、页在内」循环 `copies` 次绘制；这样无论驱动是否支持原生多份（`supportsMultipleCopies()` 在 macOS/PDF 输出下不可靠，实测 `PdfFormat` + `copyCount=2` 只产出一页）都精确输出 N 份，避免漏印或重印。同一页的 QImage 在份间复用，只渲染一次。
6. 双面/颜色：用户可在对话框改，确认后以 `printer.duplex()` / `printer.colorMode()` 为准；若该值不在 `QPrinterInfo(printer).supportedDuplexModes()` / `supportedColorModes()` 内，回退 `DuplexNone` / `Color` 并在完成回执里追加降级说明。

否决：`QPdfDocument.render()`。它只能渲染成 QImage，同样不保留矢量，且要新增 `PySide6.QtPdf` 打包项；PyMuPDF 已在依赖与打包清单中。
否决：把 `QPrinter` 交给 `QPrintDialog` 之外的 `QPdfWriter` 或外部 `lp`/`lpr`。前者不会出纸，后者绕过系统对话框与权限模型、在 Windows 不可用。

### 决策 4：线程边界——准备在 worker，弹框与出纸在主线程逐页让出事件循环

`QPrintDialog` 与 `QPrinter` 的绘制都必须在 GUI 线程；`merge_pdfs` 计算密集且现状会卡界面，因此只有「临时 PDF 合并」放进 `PrintPrepareWorker`。准备完成信号回到主线程后再构造对话框。出纸阶段每页 `QPainter` 之间调用 `QCoreApplication.processEvents(QEventLoop.ExcludeUserInputEvents)` 并更新进度条，按钮与复选框已禁用所以不存在重入；`QPainter.end()` 即提交打印任务。若绘制抛异常，调用 `printer.abort()`（`QPrinter.abort()` 在 Qt6 存在）并回执失败。

否决：把打印也放进 QThread。macOS 的 `QPrintDialog` 与部分平台驱动不支持非 GUI 线程使用 `QPrinter`，失败模式不可控。

### 决策 5：偏好放 `QSettings`，不碰 `config.json`

`PrintPreferences` 包装 `QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, "piaoyihe", "print-preferences")`（显式 INI 便于跨平台路径可控、可测试，不依赖 QApplication 的 organizationName），键：`printer`（字符串，打印机名）、`copies`（int，≥1）、`duplex`（`none|long|short`）、`color`（`color|grayscale`）。首次使用无键：默认打印机 `QPrinterInfo.defaultPrinterName()`、1 份、`DuplexNone`、`Color`。保存时机：打印任务正常结束后写回对话框最终值（不是准备阶段，也不在取消时写）。下次预填时若 `printer` 不在 `QPrinterInfo.availablePrinterNames()` 内则回退默认打印机，份数夹到 `1..99`，非法值取默认。测试通过 `PrintPreferences(settings=QSettings(tmp_ini, QSettings.IniFormat))` 注入隔离文件。

否决：写入 `config.json` 的 `print_checkbox` 旁边。`merge-configuration-ui` 明确禁止新增键，且 `test_12_config_keys_unchanged` 会失败。

### 决策 6：状态、按钮与合并成功回执

- `shell.py` 中删除 `window.print_btn.setVisible(False)`；按用户审核意见，`print_btn` 由 `secondary_button("打印")` 改为 `primary_button("打印")`（objectName `primaryButton`，与 `merge_btn` 同一外观），固定尺寸同为 152×40，添加顺序在 `merge_btn` 之后（位于「合并 PDF」右侧）；tooltip 改为「按当前排版准备并直接打印，无需先生成输出文件」。`_update_button_states()` 增加 `print_btn.setEnabled(has_files and not self._print_controller.busy)`，tooltip 在空列表时改为「请先添加发票文件后再打印」。`finance-ui-design-system` 的「四级按钮层级」与 `workspace-structure` 的「单一主操作位置固定」由本变更一并修改：输出提交条允许这两个并列主按钮，其它区域仍至多一个主按钮。
- `MainWindow` 新增 `_set_busy_for_print(busy)`：`busy=True` 时禁用 `merge_btn`、`print_btn`、`print_checkbox`、`print_after_checkbox`，显示进度条；结束时恢复并调用 `_update_button_states()`。复用 `worker.isRunning()` 的合并守卫一并检查 `_print_controller.busy`，反之打印入口也检查合并 worker。
- 回执文案：「正在准备打印内容…」→（用户确认后）「正在打印 N 页…」→「打印完成」/「已取消打印」/「打印失败：原因」/「当前没有可用打印机」。沿用 `_show_feedback(text, state)` 与 `_show_progress`；不新增弹窗。
- 合并成功后的模态 `QMessageBox.information` 移除，改为输出条回执「合并完成 · 已保存至 …」+ 原有 `_show_feedback`，避免「合并成功」弹框挡住紧接着的打印对话框；失败仍用 `QMessageBox.warning`/`critical`。现有测试未断言成功弹窗。
- 临时目录：`tempfile.mkdtemp(prefix="piaoyihe_print_")` 下放 `print.pdf`；`PrintController._cleanup()` 在成功、取消、错误、`MainWindow.closeEvent` 与下一次任务开始前调用 `shutil.rmtree(dir, ignore_errors=True)`。来源为合并输出文件时只删临时目录，不动输出文件。

### 决策 7：打包与依赖

两个 spec 的 `hiddenimports` 增加 `PySide6.QtPrintSupport`（macOS spec 同时检查 `excludes` 未排除 Qt 打印模块）。不新增 pip 依赖，不打包 `QtPdf`。验证：`clean_venv/bin/python -c "from PySide6.QtPrintSupport import QPrintDialog, QPrinter"`；打包后启动点击「打印」不出现 ModuleNotFoundError。

## Risks / Trade-offs

- **[硬件不可打印边距]** 打印机物理边距（常见 3–5 mm）内的内容无法出纸。缓解：`fullPage(False)` 下按可打印区等比缩放居中（整页等比略缩，不裁切、不拉伸）；打印对话框确认页由驱动给出预览。
- **[栅格化内存/耗时]** 每页 600 dpi 的 A4 图像约 34 MB，逐页渲染并立即释放；`dpi` 上限 600，典型 2×2 布局只有 1–2 页。极端 10×10 大批量时准备阶段耗时在后台线程，出纸阶段逐页让出事件循环并显示进度。
- **[平台打印对话框差异]** macOS 的 `QPrintDialog` 由系统面板呈现，纸张/方向可能显示为只读或跟随驱动；预填值以 `QPrinter` 为准，若用户在对话框中改动纸张，打印仍按 `printer.pageRect` 适配当前页，不重新排版。双面/颜色在部分驱动上不可用，已按 `QPrinterInfo` 能力回退并提示。
- **[无打印机环境]** `QPrinterInfo.availablePrinters()` 为空或 `printer.isValid()` 为 False 时在弹框前就给出提示并清理临时文件，不调用 `exec()`。
- **[测试无法点真实打印对话框]** 把 `QPrintDialog` 的构造封装为 `PrintController._create_dialog(printer)` 以便测试 patch 返回接受/拒绝；打印逻辑 `render_pdf_to_printer` 接受任意 `QPrinter`，测试用 `setOutputFormat(PdfFormat)` + `setOutputFileName(tmp)` 捕获输出并用 fitz 检查页数与内容。
- **[既有测试约束]** `test_12_config_keys_unchanged` 断言配置不含 `ui_theme` 等新键；打印偏好不写配置即可保持通过。`test_16_feature_matrix_entries_present` 只检查属性存在，`print_btn` 可见不影响。

## Migration Plan

1. 先新增 `ui/print_flow.py`（快照/worker/偏好/渲染）与单元测试，此时未接入 UI，现有行为不变。
2. 再改 `shell.py` 让 `print_btn` 可见，改 `main_frame.py` 的 `_on_print`、`_on_merge_finished` 与 `_update_button_states`；旧 `QDesktopServices.openUrl` 打印路径删除。
3. 最后更新打包 spec、README / 说明文档 / 使用帮助文案并做离屏与手工验证。

回退：把 `_on_print` 恢复为旧实现、隐藏 `print_btn` 并还原 `_on_merge_finished` 判断即可；不涉及数据迁移。首次运行无偏好文件，自动用默认值。
