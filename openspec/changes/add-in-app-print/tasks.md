# Tasks

## 0. 界面原型审核门禁（硬性，先于任何 UI 代码）

- [x] 0.1 建立 `req/ui.pen` 原型基线：用 pencil MCP 按当前真实界面（1440×900）创建 `01 主工作台 · 浅色` 与 `02 主工作台 · 深色` 两帧，颜色变量（`$bg`、`$surface`、`$accent`、`$textPrimary` 等 26 个）与 `code/ui/tokens.py` 的 LIGHT / DARK 一一对应；验证：pencil MCP `get_app_state` 列出两帧，导出 PNG 与 `clean_venv` 离屏截图逐区比对（9 列台账、右侧预览 + 参数卡、输出提交条、状态栏、四级按钮）。
- [x] 0.2 在 `req/ui.pen` 新增独立「待审核」帧 `03 打印功能 · 待审核（主窗口）`：输出提交条中「打印」按钮恢复可见，置于「合并 PDF」右侧，样式与「合并 PDF」按钮一致（同为主按钮样式：`$accent` 填充、白色 14px 700 文字、152×40、圆角 6），回执文案改为「打印待审核 · 点「打印」不再打开外部程序，直接弹出系统打印对话框」；验证：pencil MCP 导出该帧 PNG 核对，`openspec validate add-in-app-print --strict` 通过。
- [x] 0.3 向用户展示待审核帧截图与变更点清单，**等待用户明确审核通过**；审核通过前不得开始或勾选第 4 组的任何 UI 代码任务（`code/ui/*.py`、界面文案、tooltip、状态反馈），也不得改动 `code/ui/tokens.py`；验证：用户明确回复同意。
- [x] 0.4 用户审核通过后，把待审核帧的改动合并回 `01 主工作台 · 浅色` 与 `02 主工作台 · 深色`，并删除「待审核」帧；验证：pencil MCP `get_app_state` 顶层只剩两个基线帧，导出图与实现后的真实界面一致。
- [x] 0.5 若实现中必须偏离已批准原型，先在 `req/ui.pen` 更新对应帧并重新送审；实现完成后再回写 `req/ui.pen` 作为下一次改动基线；验证：每次偏离前都有一次用户确认记录，最终 `req/ui.pen` 与真实界面一致。

## 1. 打印渲染与偏好基础（新模块，先不接线）

- [x] 1.1 新建 `code/ui/print_flow.py`，实现 `render_pdf_to_printer(pdf_path, printer, page_range=None, progress_callback=None) -> None`：用 PyMuPDF 按 `dpi = max(150, min(printer.resolution(), 600))` 逐页 `get_pixmap(alpha=False)` → `QImage.Format.Format_RGB888`，在 `printer.pageRect(QPrinter.Unit.DevicePixel)` 内按 `scale = min(rect_w / pix_w, rect_h / pix_h)` 等比居中绘制，不加页眉页脚、不拉伸不裁切；验证：`tests/test_in_app_print.py::RenderTests` 用 `QPrinter` 的 `PdfFormat` + 临时输出文件写入 2 页不同文本的合成 PDF，fitz 读回断言 2 页、页面方向与内容非空。
- [x] 1.2 在 `render_pdf_to_printer` 中实现页码范围与份数：`printer.printRange() == QPrinter.PrintRange.PageRange` 时按 1 基 `fromPage()`/`toPage()` 夹取并校验 `from <= to`，否则全部页；对话框后取 `copies = max(1, printer.copyCount())` 并立即 `printer.setCopyCount(1)`，由应用按「份在外、页在内」循环绘制、同页 QImage 份间复用；验证：`RenderTests.test_page_range_only_selected_pages`（3 页选 1–1 输出 1 页）与 `test_copies_repeat_page_sequence`（2 页 × 2 份 → 输出 4 页且页序为 A,B,A,B，不依赖驱动多份）。
- [x] 1.3 实现双面/颜色能力回退：确认后读取 `printer.duplex()` / `printer.colorMode()`，不在 `QPrinterInfo(printer).supportedDuplexModes()` / `supportedColorModes()` 内则设 `QPrinter.DuplexMode.DuplexNone` / `QPrinter.ColorMode.Color` 并通过返回值告知调用方降级说明；验证：`RenderTests.test_unsupported_duplex_falls_back_and_reports` 用 mock 的 `QPrinterInfo` 覆盖。
- [x] 1.4 实现 `PrintPreferences`（`QSettings` 薄封装，显式 `QSettings.Format.IniFormat` + `QSettings.Scope.UserScope`，组织/应用名 `piaoyihe` / `print-preferences`，键 `printer`、`copies`、`duplex`（`none|long|short`）、`color`（`color|grayscale`））：首次返回系统默认打印机 `QPrinterInfo.defaultPrinterName()`、1 份、`DuplexNone`、`Color`；`save(printer_name, copies, duplex, color)` 写回；读取时打印机不在 `QPrinterInfo.availablePrinterNames()` 则回落默认、份数夹到 `1..99`、非法值取默认；验证：`PrintPreferencesTests` 用注入的临时 INI 文件覆盖首次默认、保存后重读、未知打印机回落、非法份数夹取，并断言测试后不留下真实用户配置（构造参数支持注入 QSettings）。
- [x] 1.5 实现 `PrintPreferences` 不触碰 `config.json`：验证 `tests/test_in_app_print.py::PrintPreferencesTests.test_does_not_touch_app_config` 保存偏好前后 `code/config.json` 与临时 `CONFIG_FILE` 的字节内容不变；确认模块内不 import `main_frame`、不读写 `config.json`。
- [x] 1.6 在 `code/ui/print_flow.py` 实现 `build_print_job(entries, layout, mode, pdf_path) -> dict` 纯函数（只装配 `entries` 的浅拷贝、布局字典、模式、临时文件路径），并确认 `ui/merge_worker.py`、`core/pdf_handler.py` 未改动；验证：`python -m py_compile code/ui/print_flow.py` 通过、`PrintJobTests.test_build_print_job_copies_inputs` 断言修改入参列表不影响已构建 job。

## 2. 后台打印准备与临时文件生命周期

- [x] 2.1 在 `code/ui/print_flow.py` 实现 `PrintPrepareWorker(QThread)`，信号 `progress(int, int)`、`finished(bool, str)`、`error(str)`，在 `run()` 中调用 `PDFHandler.merge_pdfs(entries, temp_pdf, layout, mode=mode, batch_size=50, progress_callback=...)`，构造参数与 `MergeWorker` 同风格（`pdf_handler`、`entries`、`output_path`、`layout`、`mode`、`batch_size`）；验证：`PrepareWorkerTests.test_worker_writes_temp_pdf_and_emits_finished` 用真实合成 PDF 与 `QSignalSpy` 断言信号与输出文件页数。
- [x] 2.2 准备失败（源文件损坏、`merge_pdfs` 返回 False、抛异常）时 worker 发出 `finished(False, …)` 或 `error(str)` 且不留下可用的半成品：验证 `PrepareWorkerTests.test_worker_failure_emits_error`（patch `merge_pdfs` 抛 `RuntimeError('boom')`，断言 `error` 收到 `'boom'`、未发 `finished(True, …)`）。
- [x] 2.3 在 `PrintController`（同模块，`QObject`）中实现临时目录生命周期：每次任务 `tempfile.mkdtemp(prefix="piaoyihe_print_")` 建 `print.pdf`；成功、取消、失败、下一次任务开始前、以及主窗口关闭时调用 `shutil.rmtree(dir, ignore_errors=True)`；来源为合并输出文件时只清理临时目录、不删除输出文件；验证：`PrintControllerTests.test_temp_dir_cleaned_after_success_cancel_and_error` 与 `test_merged_source_file_is_kept`。
- [x] 2.4 实现 `PrintController.start_from_snapshot(entries, layout, mode)` 与 `start_from_file(pdf_path, layout)` 两个入口及状态属性 `busy`；`start_from_file` 不启动 `PrintPrepareWorker`，直接进入对话框阶段；验证：`PrintControllerTests.test_start_from_file_does_not_merge` patch `PDFHandler.merge_pdfs` 断言调用次数为 0。
- [x] 2.5 实现 `PrintController` 的信号 `prepare_progress(int, int)`、`prepare_finished(bool, str)`、`print_finished(bool, str)`、`state_changed(bool)`，并保证 `busy` 在任务结束后必为 False（含异常路径）；验证：`PrintControllerTests.test_busy_flag_resets_on_all_paths` 覆盖成功、取消、准备失败、打印异常四种路径。
- [x] 2.6 在 `tests/test_in_app_print.py` 为上述组补一个离屏 fixture（`QT_QPA_PLATFORM=offscreen`，复用 `tests/test_ui_shell.py` 的 `QApplication` 单例与 `.testtmp` 临时目录约定）并运行 `QT_QPA_PLATFORM=offscreen clean_venv/bin/python -m unittest tests.test_in_app_print` 全部通过；确认测试不修改 `code/config.json`（`git diff --stat code/config.json` 为空）。

## 3. 打印控制器：对话框、预填与输出

- [x] 3.1 在 `PrintController` 中封装 `_create_dialog(printer)`，默认返回 `QPrintDialog(printer)` 且不启用 `PrintToFile` 选项；准备完成后在主线程调用：先用 `PrintPreferences` 读取并预填打印机、份数、双面、颜色，再设置 `printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))` 与 `setPageOrientation(Landscape|Portrait)`（取 `layout['orientation']`），`setFullPage(False)`；验证：`PrintControllerTests.test_dialog_prefill_first_run_and_after_save` 用 fake dialog 捕获传入的 QPrinter 属性并断言与偏好一致。
- [x] 3.2 无可用打印机保护：`QPrinterInfo.availablePrinterNames()` 为空、默认打印机为 `''` 或构造的 `QPrinter` `isValid()` 为 False 时，不调用对话框、发出 `print_finished(False, '当前没有可用打印机…')` 并清理临时文件；验证：`PrintControllerTests.test_no_printer_reports_error_without_dialog` patch `QPrinterInfo.availablePrinters` 为空。
- [x] 3.3 对话框拒绝（取消 / 关闭）时：不绘制、不写偏好、清理临时文件、发出取消回执并复位 `busy`；验证：`PrintControllerTests.test_cancel_does_not_print_or_save_preferences` 断言 `render_pdf_to_printer` 未被调用、偏好文件字节不变。
- [x] 3.4 对话框接受后：按 `printer` 当前状态调用 `render_pdf_to_printer`，正常结束后把对话框最终值写回 `PrintPreferences`（含回退后的实际双面/颜色），发出成功回执（如发生能力降级则追加说明），并清理临时文件；验证：`PrintControllerTests.test_accept_prints_and_persists_final_values`。
- [x] 3.5 打印阶段异常（模拟 `render_pdf_to_printer` 抛异常或 `printer.isValid()` 中途失效）：调用 `printer.abort()`（若可用）、发出 `print_finished(False, '打印失败：…')`，仍清理临时文件并复位状态，不向上抛未捕获异常；验证：`PrintControllerTests.test_render_error_is_reported_and_cleaned`。
- [x] 3.6 为 `PrintController` 的对话框与渲染注入点写清楚文档注释（docstring 说明测试如何替换 `_create_dialog` 与 `render_pdf_to_printer`），并在 `tests/test_in_app_print.py` 中至少有一处用 patch 替换它们完成整条控制器链路测试；验证：`unittest tests.test_in_app_print` 通过且无真实弹窗/出纸。

## 4. 主窗口接线、按钮状态与帮助文案

- [x] 4.1 在 `MainWindow` 增加 `_collect_render_snapshot()`：返回 `(entries, layout, mode)`，`entries = file_list.get_render_items(_get_current_sort_by())`，勾选「一式两份」时 `[dict(item) for item in entries for _ in range(2)]`，`layout = _get_current_layout()`，`mode = mode_combo.currentText()`；让 `_generate_preview_images` 与 `_on_merge_all` 改用它且行为不变；验证：既有 `tests/test_invoice_rotation.py` 中 `test_preview_passes_render_items_and_duplicates_dicts`、`test_merge_all_uses_render_items` 仍通过，且新增 `test_collect_snapshot_matches_merge_inputs`。
- [x] 4.2 重写 `MainWindow._on_print(source='ledger')`：无文件时 `QMessageBox.warning(self, '警告', '请先添加PDF文件')` 并返回；合并或打印 busy 时提示「任务正在进行中，请稍候」并返回；台账来源用 `_collect_render_snapshot()` 启动 `PrintController.start_from_snapshot(...)`；不读取、不校验 `path_edit` 文本；不调用 `QDesktopServices.openUrl`、`tempfile.NamedTemporaryFile`；验证：`tests/test_in_app_print.py::MainWindowPrintTests.test_print_without_output_path_starts_snapshot_job`（`path_edit` 为空，fake controller 捕获参数）与 `test_print_empty_ledger_warns`。
- [x] 4.3 在 `MainWindow.__init__` 创建 `self._print_controller = PrintController(self)` 并连接其 `prepare_progress` → `_on_print_prepare_progress`（进度条 `setValue` + `_show_feedback('正在准备打印内容…', 'info')`）、`print_finished` → `_on_print_finished`（`_show_feedback` 与 `_update_button_states`）、`state_changed` → `_set_busy_for_print`；验证：`MainWindowPrintTests.test_signals_update_progress_and_feedback`。
- [x] 4.4 实现 `_set_busy_for_print(busy)`：busy 时禁用 `merge_btn`、`print_btn`、`print_checkbox`、`print_after_checkbox` 并显示进度条；结束时恢复并调用 `_update_button_states()`；`_on_merge_all` 的并发守卫同时检查 `self._print_controller.busy`，`_on_print` 同时检查合并 `self.worker.isRunning()`；验证：`MainWindowPrintTests.test_print_disables_merge_and_restores`、`test_merge_blocked_while_printing`。
- [x] 4.5 在 `code/ui/shell.py` 让 `window.print_btn` 可见（删除 `setVisible(False)`），并把它从 `secondary_button("打印")` 改为与「合并 PDF」同级的 `primary_button("打印")`（objectName `primaryButton`），固定尺寸与 `merge_btn` 一致（152×40）、加在 `merge_btn` 之后，使「打印」位于「合并 PDF」右侧且同样式；tooltip 改为「按当前排版准备并直接打印，无需先生成输出文件」；`_update_button_states()` 增加 `self.print_btn.setEnabled(has_files and not busy)` 与空列表 tooltip「请先添加发票文件后再打印」；验证：`tests/test_ui_shell.py` 中 `test_16_feature_matrix_entries_present` 仍通过，`test_04_button_hierarchy` 更新为断言 `primaryButton` 集合为 `{"合并 PDF", "打印"}` 且 `merge_btn` 与 `print_btn` 同在 `output_bar`、`print_btn` 在 `merge_btn` 之后，新增 `MainWindowPrintTests.test_print_button_visible_and_enabled_with_files` 与 `test_print_button_disabled_when_empty`（`isHidden()` 为 False、`isEnabled()` 断言）。
- [x] 4.6 修正合并完成接线：`_on_merge_finished(success=True)` 时 `print_checkbox.isChecked()` → `_on_open_output()`，`print_after_checkbox.isChecked()` → `_on_print(source='merged')`，两者独立；删除成功分支的模态 `QMessageBox.information`，改用 `_show_feedback` 回执（保留失败分支的 `QMessageBox.warning`）；验证：`MainWindowPrintTests.test_merge_finished_open_only_does_not_print`、`test_merge_finished_print_after_uses_output_file_without_remerge`、`test_merge_finished_both_actions_fire_once_each`、`test_merge_failure_triggers_neither`。
- [x] 4.7 更新 `code/ui/main_frame.py` 使用帮助 HTML 中「合并后打印」错误文案（现为「勾选后合并完成自动打开文件」），改为「合并完成后直接弹出打印对话框；无需先生成输出文件，点击输出条『打印』即可」，并补一句「打印与打开互不替代，可同时勾选」；验证：离屏构造 `HelpDialog` 后 `toPlainText()` 或 HTML 包含新文案、不含旧句；`tests/test_ui_shell.py` 相关弹窗结构测试仍通过。
- [x] 4.8 在 `MainWindow.closeEvent` 中若 `_print_controller.busy` 则调用其清理方法（停止/等待准备线程并删除临时目录），并确保原有 `_save_config()` 仍执行；验证：`MainWindowPrintTests.test_close_event_cleans_print_temp`。

## 5. 打包与使用文档

- [x] 5.1 在 `invoice_tool.spec` 与 `invoice_tool_win.spec` 的 `hiddenimports` 增加 `'PySide6.QtPrintSupport'`，并确认两个 spec 的 `excludes` 未排除 Qt 打印模块；验证：`grep -n 'QtPrintSupport' invoice_tool.spec invoice_tool_win.spec` 各命中一次，`clean_venv/bin/python -c "from PySide6.QtPrintSupport import QPrintDialog, QPrinter"` 退出码 0，`requirements.txt` 无新增行。
- [x] 5.2 更新 `README.md` 功能特性与使用说明的打印步骤：改为「点击输出条『打印』或勾选『合并后打印』后，应用内弹出系统打印对话框，确认后直接打印；无需先打开合并文件或填写输出路径」，并说明「合并后打开」只打开输出文件；验证：`grep -n '打印' README.md` 核对旧步骤「可勾选『合并后打印』复选框直接打印」已替换为准确描述。
- [x] 5.3 同步更新 `README_EN.md` 与 `说明文档.md` 中对应的打印说明（「Print Output」小节与打印相关段落），中英文描述一致；验证：`grep -n -i 'print' README_EN.md | head` 与 `grep -n '打印' 说明文档.md` 检查旧表述「合并后直接调用系统打印」「Print after merge to print directly」已更新，且不引入「需先打开合并文件」的说法。
- [x] 5.4 在 `openspec/changes/add-in-app-print/tasks.md` 之外不写实现细节；核对 `openspec validate add-in-app-print --strict` 通过，且 `git diff --stat` 仅包含本变更目录的规划文件（实现阶段开始前）；验证：命令退出码 0。

## 6. 集成回归与验收

- [x] 6.1 运行既有离屏回归：`QT_QPA_PLATFORM=offscreen clean_venv/bin/python -m unittest tests.test_ui_shell tests.test_invoice_rotation tests.test_ui_merge_behavior tests.test_ledger_column_widths`，确认 `test_12_config_keys_unchanged`（配置键不变）与全部打印相关 UI 断言通过、无新增失败。
- [x] 6.2 运行新增测试 `QT_QPA_PLATFORM=offscreen clean_venv/bin/python -m unittest tests.test_in_app_print` 全绿，并复核 `git diff --stat code/config.json` 为空、`git status --short` 中无遗留临时 PDF 或偏好文件。
- [x] 6.3 用合成 PDF / PNG 在离屏环境手工走查：空台账禁用 → 添加文件后「打印」可见可用 → 点击后后台准备并弹出（fake）对话框 → 确认后以 `PdfFormat` 输出到临时文件并检查页数 / 内容与同参数合并 PDF 一致 → 完成后临时目录已删除、输出路径未被写入；验证：走查脚本或记录附于变更目录或测试注释中。
- [ ] 6.4 在真实桌面（Windows 或 macOS）用实际打印机走查一次：首次默认打印机与 A4 方向预填 → 改为 2 份 / 双面 / 黑白并成功打印 → 再次点击「打印」确认预选上次设置 → 取消不打印 → 勾选「合并后打开」与「合并后打印」各一次及同时勾选，确认行为符合 `in-app-print` 与 `merge-configuration-ui` 的 Scenario；验证：把走查结果（含平台、打印机、是否降级）记录到 `openspec/changes/add-in-app-print/verification.md` 或变更说明中。
- [x] 6.5 回归 MCP / CLI 未受影响：`clean_venv/bin/python -m unittest tests.test_mcp_tools` 通过，`python code/main.py --help` 参数列表与改动前一致；验证：命令输出与 `git diff -- code/mcp_server code/main.py` 为空。

## Workflow follow-up

- 实现完成、全部任务勾选后，按项目既有流程验证并归档 `add-in-app-print`。
- 归档后确认 `openspec/specs/in-app-print/spec.md` 已生成，`merge-configuration-ui` 的两条 MODIFIED 需求已合并，且 `openspec list --specs` 能查到 `in-app-print`。
- 发版前按项目发布流程（`invoice-tool-release` skill）确认打包产物包含 `PySide6.QtPrintSupport` 且版本号按 `version.json` / CI tag 契约更新。
