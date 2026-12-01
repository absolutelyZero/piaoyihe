# Design

## Context

见 proposal.md - Why。当前台账列宽完全由代码固定：`code/ui/file_list.py:364` 的 `fixed_widths = {0: 33, 1: 162, 2: 191, 3: 88, 4: 83, 5: 89, 7: 95, 8: 84}` 逐列 `setColumnWidth`，:365-370 把除第 6 列（路径）外的列设为 `QHeaderView.ResizeMode.Fixed`，路径列设为 `Stretch` 以吸收剩余宽度；:387 已设 `header.setMinimumSectionSize(36)`；:383-385 已启用 `ledgerTable` 的 `ScrollBarAsNeeded` 横向滚动。

配置侧：`code/ui/main_frame.py:1792` 的 `_save_config()` 采用「先读现有 config.json、再逐键覆盖」的增量写法（:1801-1819），新增键不会冲掉 `ignored_version` 等他人维护的字段；加载在 `_load_config()`（:1660 附近），`layout_config`、`mode`、`sort_by` 等都从这里取。

约束：`feature-preservation` 要求 `code/core/` 与 config.json 既有键名不变；`finance-ui-design-system` 要求表头字号与配色由 `ui.tokens` 单一来源提供，不得在组件里写内联字体。

## Goals / Non-Goals

**Goals:**
- 让八列从 `Fixed` 变为用户可拖拽，同时保留路径列的余量语义（改为初始值而非强制 Stretch）。
- 列宽写入 config.json 并在启动时还原，坏数据静默回落。
- 提供恢复默认入口，默认值与设计稿实测值完全一致。

**Non-Goals:**
- 不改九列结构、列序、排序与任何单元格渲染逻辑。
- 不引入列宽预设方案（如「宽/窄/自动」多套模板）。
- 不改左右分栏分隔条（`content_splitter` 已可拖动，且不属于本次请求）。

## Decisions

### 决策 1：用 `Interactive` 取代 `Fixed`，路径列一并改为 `Interactive`

`QHeaderView.ResizeMode.Interactive` 是 Qt 原生的「用户可拖、程序可设」模式，配合 `setColumnWidth` 设初值即可，无需自绘分隔线或重写 `mouseMoveEvent`。

否决方案：自己实现拖拽命中判定与绘制——`QHeaderView` 已提供该能力，自绘会与既有 QSS 的 `QHeaderView::section` 样式冲突，且要额外处理双击自适应等边界。

路径列（第 6 列）原先用 `Stretch` 吸收余量，改为 `Interactive` 后余量无处吸收。选择「保留末列右侧留白」而非继续拉伸某一列：用户既然手动定了宽度，再让某列偷偷变宽会让人怀疑自己没拖准。窗口变宽时右侧出现空白区，是表格类控件的常规表现。

### 决策 2：默认列宽抽成模块级常量，作为唯一来源

把 `fixed_widths` 提升为模块级 `DEFAULT_COLUMN_WIDTHS`（9 个值，含路径列初值 148），供初始化、恢复默认、坏数据回落三处共用。避免「默认值写在三处、改一处漏两处」。

否决方案：把默认值写进 config.json 的出厂配置——配置文件是用户态数据，出厂值应在代码里，否则用户删掉配置就没了默认值。

### 决策 3：持久化用 `column_widths` 数组，长度必须为 9

`config.json` 新增 `"column_widths": [36, 162, ...]`，九个整数按列序排列（首列是 36 而非设计稿的 33：`header.setMinimumSectionSize(36)` 对已设宽度有追溯钳制，写 33 实际仍是 36，常量直接写钳制后的值才能与界面一致）。读取时校验：类型为 list、长度为 9、每项为可转 int 的正数，任一不满足即整体回落到 `DEFAULT_COLUMN_WIDTHS`（不做「部分采用」——半新半旧的宽度组合会让布局看起来随机）。

否决方案：用字典按列名存——列名是中文表头，改名就会失配；数组按列序更稳，且列序由 spec 固定。

写盘时机再收一道：只有用户真的调整过（拖动去抖回调或「恢复默认列宽」）才写 `column_widths`，用一个 `_column_widths_dirty` 标记控制；`_save_config()` 本身会被布局、边距等操作频繁调用，若每次都把当前宽度写回，旧配置一启动就会被塞进默认值，等于凭空改动用户配置。

否决方案：用 `QHeaderView.saveState()` 存二进制 blob——它把宽度与排序状态混在一起，且 Qt 版本间不保证兼容，配置可读性也差。

### 决策 4：只在拖拽结束时写盘，用 `QTimer` 去抖

`sectionResized` 信号在拖动过程中会高频触发（每像素一次），直接写盘会造成大量磁盘 IO。用 300ms 单次 `QTimer` 去抖：每次收到信号重置计时器，静默 300ms 后才落盘一次。

否决方案：在 `sectionResized` 里同步写——拖动一列会产生上百次写入。

否决方案：只在窗口关闭时写——应用崩溃或强杀会丢失本次调整。

### 决策 5：恢复默认入口放在台账表头的右键菜单

`QHeaderView` 已有 `customContextMenuRequested` 可用，右键表头弹出「恢复默认列宽」。这是表格类应用的通行位置（Excel、Numbers 同位置）。

否决方案：放状态栏或列表操作条——操作条已有七个入口，再加一个会稀释「添加文件/合并」的主次关系；状态栏承载全局状态，列宽是台账局部设置，不匹配。

### 决策 6：`file_list.py` 通过构造参数接收列宽，不直接读配置文件

`FileListPanel` 不 import config.json，由 `main_frame` 在构造后调用 `apply_column_widths(widths)` 注入；列宽变化时通过信号回调给 `main_frame`，由它写盘。保持 `file_list.py` 目前「只依赖 `ui.theme`/`ui.tokens` 与 `core` 服务」的分层，也便于测试直接注入任意宽度。

否决方案：让 `file_list.py` 自己读写 config.json——会把配置路径耦合进 UI 组件，且与 `main_frame` 已有的 `CONFIG_FILE` 常量形成两个真相来源。

## Risks / Trade-offs

- [列总宽小于视口时右侧出现空白] → 属预期表现；若日后用户反馈强烈，可在末列之后追加一个占位空列吸收余量，但那会破坏「仅九列」的约束，故本次不做。
- [用户把某列拖得极宽导致其余列被挤出视口] → 已有 `ScrollBarAsNeeded` 横向滚动兜底，且「恢复默认列宽」可一键回到可用状态。
- [`sectionResized` 去抖定时器在面板销毁后触发写盘] → 定时器 parent 设为面板自身，随面板析构自动销毁；写盘前判断对象是否仍有效。
- [空态投放带依赖列宽计算铺满区域] → `file_list.py:503` 已有「视口尺寸变化时重新铺满投放带」的处理，`sectionResized` 也应触发一次同样的重排，否则空态下调整列宽会让投放带错位。
- [旧配置文件无 `column_widths` 键] → 按默认值渲染，不写回，直到用户首次调整列宽才落盘，避免无意义地改动用户配置。

## Migration Plan

1. 发布后首次启动：配置无 `column_widths`，按 `DEFAULT_COLUMN_WIDTHS` 渲染，界面与当前版本完全一致，用户无感知。
2. 用户首次拖动列宽：300ms 后写入 `column_widths`，此后每次启动按保存值还原。
3. 回滚：删除 `column_widths` 键即回到默认布局；旧版本读到未知键会忽略，不报错。

## Open Questions

无。
