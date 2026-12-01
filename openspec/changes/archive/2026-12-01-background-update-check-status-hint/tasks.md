# Tasks

## 1. 检查模块：后台化与结果回传

- [x] 1.1 给 `UpdateCheckWorker.__init__` 增加 `ignore_ignored_version: bool = True` 参数，并在 `run()` 中透传给 `check_for_updates()`；验证：`python3 -m py_compile code/core/update_checker.py` 通过，手动检查路径（`open_update_dialog`）行为不变
- [x] 1.2 改造 `check_updates_on_start()`：不再构造 `UpdateDialog`、不再调用 `exec()`/open()，改为接收 `on_update` 回调（`Callable[[UpdateInfo], None]`）并在 `checked` 分支把非空结果回调出去；验证：函数体内不再出现 `show_update_dialog`、`UpdateDialog`、`exec` 字样
- [x] 1.3 保留 `show_update_dialog()` 供手动路径与再次检查使用，确认其签名与行为零改动；验证：`grep -n "def show_update_dialog" code/core/update_checker.py` 与改动前一致
- [x] 1.4 在 `check_updates_on_start()` 内保存 worker 引用（返回值或调用方持有），避免线程被提前回收；验证：离屏脚本启动后 3 秒内 `checked` 回调必然触发一次

## 2. 主窗口：启动检查入口与状态栏文案

- [x] 2.1 新增 `MainWindow.start_background_update_check()`：创建 `UpdateCheckWorker(ignore_ignored_version=False)`，连接 `checked` 到 `_on_startup_check_done`、`failed` 到空实现，持有 `self._startup_check_worker` 后 `start()`；验证：方法存在且只发起一次请求
- [x] 2.2 新增 `MainWindow._on_startup_check_done(update_info)`：`update_info` 非空时调 `self._set_version_hint(True)`，为空时不动文案；验证：单元测试中打桩回调，文案按预期切换
- [x] 2.3 新增 `MainWindow._set_version_hint(has_update: bool)`：切换 `self.version_label` 文案为「存在新版本」/「票易合 {版本}」，维持 objectName 与 tooltip，并记录 `self._has_new_version`；验证：连续调用两次同一值不产生重复 `setText`
- [x] 2.4 删除 `MainWindow.__init__` 中对 `self._check_update_status()` 的同步调用（`code/ui/main_frame.py:101`）；验证：构造函数返回时不再发起任何网络请求（打桩 `UpdateChecker.check_for_updates` 断言零调用）
- [x] 2.5 让 `_check_update_status(force_check=True)` 与「存在新版本」文案共存：点击后仍走 `open_update_dialog`，并确认手动检查拿到新版本时不改写状态栏文案（保持「存在新版本」直到忽略）；验证：`tests/test_ui_shell.py` 的手动检查用例仍通过
- [x] 2.6 在 `UpdateDialog` 关闭后刷新文案：`MainWindow` 连接 `self._update_dialog.finished`，重新读取 `ignored_version`，若其不低于远程版本则 `_set_version_hint(False)`；验证：模拟忽略后文案复原为「票易合 {版本}」

## 3. 状态栏外壳：缓存版本号

- [x] 3.1 `create_status_bar()` 把 `window._get_version()` 的结果缓存到 `window._app_version`，初始文案仍为 `f"票易合 {version}"`；验证：`version_label.text()` 与改动前一致
- [x] 3.2 确认 `versionLabel` 的 QSS 与 22px 行高未变，「存在新版本」四字在同一 chip 内不换行、不改变状态栏高度；验证：离屏渲染下 `version_label.sizeHint().height()` 与原文案相同，状态栏高度仍为 32

## 4. 启动接线

- [x] 4.1 `code/main.py` 的 `delayed_check_update()` 改为调用 `window.start_background_update_check()`，保留 `QTimer.singleShot(500, ...)`；验证：`main.py` 中不再出现 `check_updates_on_start` 的直接开窗路径
- [x] 4.2 确认启动顺序仍是「`window.show()` → 定时器 → 事件循环」，检查不进入显示路径；验证：离屏脚本记录 `window.isVisible()` 时间早于 worker 启动时间

## 5. 测试与回归

- [x] 5.1 `tests/test_update_checker.py` 增加用例：`check_updates_on_start` 在发现新版本时**不**调用任何对话框构造，只回调一次 `on_update`；验证：`python3 -m unittest tests.test_update_checker` 通过
- [x] 5.2 `tests/test_update_checker.py` 增加用例：`UpdateCheckWorker(ignore_ignored_version=False)` 在配置含 `ignored_version` 时返回 None；验证：同上
- [x] 5.3 `tests/test_ui_shell.py` 增加用例：启动检查回调非空后 `version_label.text() == "存在新版本"`，且 objectName、tooltip、高度不变；验证：`python3 -m unittest tests.test_ui_shell` 中该用例通过
- [x] 5.4 `tests/test_ui_shell.py` 增加用例：构造 `MainWindow` 不触发网络请求；验证：打桩 `core.update_checker.UpdateChecker.check_for_updates` 后断言未被调用
- [x] 5.5 全量回归：`python3 -m unittest discover -s tests -p 'test_*.py'` 的失败集合与改动前基线完全一致（`test_20_appreciation_dialog`、`test_invoice_extraction_regression` 5 项、`TestGroundTruthIntegrity` setUpClass）
- [x] 5.6 联网离屏探针：启动后主窗口先可见，2.5 秒后状态栏文案变为「存在新版本」，点击后弹窗显示当前版本与最新版本链接；验证：探针输出四行断言全部为真

## 6. 文档

- [x] 6.1 更新 `README.md` 与 `README_EN.md` 中「检查更新」相关说明：启动不再弹窗，新版本通过状态栏版本号提示；验证：两处文案一致且无「启动弹窗」旧描述
- [x] 6.2 `openspec validate background-update-check-status-hint --strict` 通过；验证：命令输出 `is valid`