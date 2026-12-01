# Design

## Context

启动路径当前是：`MainWindow.__init__` 里 `_check_update_status()`（`code/ui/main_frame.py:101`）先同步跑一次 `check_for_updates()`（阻塞，`urlopen` 超时 10s），随后 `code/main.py:202` 的 `QTimer.singleShot(500, delayed_check_update)` 再走一次 `check_updates_on_start()`，后者内部又 `singleShot(2000)`。发现新版本时 `show_update_dialog()` 调 `dialog.exec()`（`code/core/update_checker.py:566`），模态挡住主界面。

已具备的可复用件：`UpdateCheckWorker(QThread)`（`code/core/update_checker.py:271`，信号 `checked(object)` / `failed(str)`）、`read_local_version()`、`UpdateChecker.last_error`、状态栏 `version_label`（`code/ui/shell.py:709`，objectName `versionLabel`，QSS 在 `code/ui/tokens.py:565` 给出 accent chip 样式）。手动检查路径（`open_update_dialog` + worker + `dialog.open()`）已经是「先弹窗后异步填充」，本次不动。

约束：状态栏固定高 32px，四个文字项必须同为 22px 行高（`tests/test_ui_shell.py:504-524` 断言）；状态栏是全窗口唯一承载全局状态的区域。

## Goals / Non-Goals

**Goals:**

- 启动时版本检查完全脱离主线程与主界面显示路径，且**任何结果都不开窗**。
- 新版本信息以最小视觉代价落在既有版本号位置，不新增控件、不改状态栏几何。
- 点击该位置的行为与现状完全一致（仍走「先弹窗、异步填充」）。
- 忽略语义与既有 `ignored_version` 保持一致，忽略后文案复原。

**Non-Goals:**

- 不改手动检查弹窗的任何内容与交互。
- 不改版本清单的发布方式、地址、比较算法。
- 不新增「有新版本」的通知气泡、托盘图标或系统通知。
- 不改状态栏其他文案与布局。

## Decisions

### 决策 1：自动检查复用 `UpdateCheckWorker`，但以 `ignore_ignored_version=False` 运行

`UpdateCheckWorker.run()` 目前硬编码 `check_for_updates(ignore_ignored_version=True)`（`code/core/update_checker.py:291`），这是为手动检查服务的（手动要无视忽略）。自动检查必须尊重 `ignored_version`，否则用户忽略过的版本每次启动都会把状态栏翻成「存在新版本」。

做法：给 `UpdateCheckWorker.__init__` 增加 `ignore_ignored_version: bool = True` 参数并透传给 `check_for_updates`，默认值保持 True 以免影响手动路径。

否决方案：另写一个 `StartupCheckWorker`。两个线程类只差一个布尔，重复维护信号与异常分支没有收益。

### 决策 2：自动检查的入口从「模块函数开窗」改为「回传结果给调用方」

`check_updates_on_start(parent, local_version_file, config_file)` 现在的职责是「检查 + 自己开窗」。改为只负责「起一个 worker、把 `checked` / `failed` 连到调用方给的槽」，不再构造 `UpdateDialog`。`show_update_dialog()` 保留，但只被手动路径与「点击状态栏后再次检查」使用。

否决方案：保留 `check_updates_on_start` 签名、在内部把 `exec()` 换成 `open()`。那仍会弹窗，与「不打扰启动」的目标相反。

### 决策 3：状态栏文案由 `MainWindow` 持有唯一状态，用一个方法切换

新增 `MainWindow._set_version_hint(has_update: bool)`：`has_update` 为真时 `version_label.setText("存在新版本")`，为假时恢复 `f"票易合 {self._get_version()}"`；两态都保持 `objectName = "versionLabel"` 与既有 tooltip。状态存于 `self._has_new_version`，避免重复设置文本导致的闪烁与布局抖动。

不选「替换 `version_label` 控件」或「加角标」：前者会破坏 `create_status_bar` 建立的控件引用与测试断言，后者要新增控件并重新平衡 32px 栏高内的行高一致性。

### 决策 4：文案用「存在新版本」，不带版本号

状态栏宽度有限，右侧已有「配置自动保存」「赞赏作者」「使用帮助」。带版本号（如「存在新版本 0.2.2」）会把该 chip 撑宽约 40px，在 1400 最小宽度下挤压左侧常驻状态。具体版本号在弹窗里已有，状态栏只承担「有件事需要你注意」的职责。

### 决策 5：`_get_version()` 的结果缓存一次，供文案复原使用

`create_status_bar` 已经调用过 `window._get_version()`（`code/ui/shell.py:706`）。复原文案时再读一次文件是浪费且可能读到不一致值。做法：`create_status_bar` 把读到的版本存到 `window._app_version`，`_set_version_hint` 用它拼接。读失败时保持原有 `""` 兜底。

### 决策 6：启动路径只保留一次检查，删掉 `MainWindow.__init__` 里的同步那次

`main_frame.py:101` 的 `_check_update_status()` 在窗口显示前同步阻塞（最长 10s），且与 `main.py` 的延迟检查重复。改为：构造函数不再调用；`main.py` 保留 `singleShot(500)` 后触发一次后台检查。这样启动阶段网络请求数从 2 次降到 1 次，且完全离开显示路径。

风险点：若有外部代码依赖「构造函数结束时已知道有无新版本」，会失效。全仓检索确认只有 `_check_update_status` 自身与测试引用，无此依赖。

### 决策 7：检查结果只在 `checked` 分支改变文案，`failed` 分支什么都不做

失败时状态栏保持「票易合 {版本号}」，不显示「检查失败」之类的字样 —— 启动阶段用户没有主动发起检查，报错只会制造噪音。这也让「无更新」与「检查失败」在视觉上完全一致，符合 `update-distribution` 的静默降级要求。

## Risks / Trade-offs

- **用户可能永远注意不到有新版本** → 缓解：状态栏 chip 由常规 accent 底色变为提示态时仍用同一套 accent chip 样式，视觉上与原文案等宽等高，靠文字本身传达；同时手动点击入口不变，且 README 与发布说明里引导用户点版本号检查。
- **`_set_version_hint` 在 worker 回调里被调用，而 worker 在子线程** → 缓解：`checked` / `failed` 是跨线程信号，Qt 默认 `AutoConnection` 会排队到接收者所在线程（主线程）执行，槽内直接改控件是安全的；不额外引入 `QMetaObject.invokeMethod`。
- **worker 生命周期** → 缓解：`MainWindow` 持有 `self._startup_check_worker` 引用直到回调触发；`QThread` 的 parent 设为 `MainWindow`，窗口销毁时随之清理。不调用 `terminate()`。
- **删掉构造函数里的同步检查后，若 `main.py` 的定时器未执行（例如嵌入其他入口）则完全没有启动检查** → 缓解：把后台检查封装成 `MainWindow.start_background_update_check()` 方法，`main.py` 与将来的其他入口都调它，不依赖构造函数副作用。
- **忽略后文案复原的时机** → 缓解：`UpdateDialog._ignore_version()` 关闭弹窗后，`MainWindow` 在 `_update_dialog` 关闭信号里读一次 `ignored_version` 并刷新文案；若读到的忽略版本不低于远程版本则复原。

## Migration Plan

1. 先改 `update_checker.py`（worker 参数 + 自动检查入口不再开窗），保持 `show_update_dialog` 可用。
2. 再改 `main_frame.py`（新增 `start_background_update_check` 与 `_set_version_hint`，删除构造函数里的同步调用）。
3. 再改 `shell.py`（缓存 `_app_version`，tooltip 保持「点击检查更新」）。
4. 最后改 `main.py` 的启动回调与测试。
5. 回滚策略：三处改动互不依赖数据迁移，`git revert` 单个提交即可恢复原「启动弹窗」行为；`ignored_version` 字段格式不变，无需清理配置。

## Open Questions

无。
