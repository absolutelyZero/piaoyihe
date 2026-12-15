---
AIGC:
  Label: "1"
  ContentProducer: 001191340100MA8QP9WJ5400000
  ProduceID: 02123c03-b11f-49a5-9780-fa7746f958f3:ebd8c669-2b71-40f9-8b9a-ffe005b5cef0
  ReservedCode1: ""
  ContentPropagator: 001191340100MA8QP9WJ5400000
  PropagateID: 02123c03-b11f-49a5-9780-fa7746f958f3:ebd8c669-2b71-40f9-8b9a-ffe005b5cef0
  ReservedCode2: ""
---
# Design

## Context

台账数据在 `code/ui/file_list.py` 的 `FileListPanel.files` 中，每行一个字典（由 `build_file_info` 构造，`add_file_info` 插入表格），`_update_table` 在移动/排序后整表重建；右键菜单在 `_show_context_menu`，悬浮预览在 `PreviewPopup.show_preview` 与 `_show_preview_popup`。主窗口的右侧预览 `_generate_preview_images`、合并 `_on_merge_all`、打印 `_on_print` 都只通过 `get_all_files` / `get_sorted_files` 拿到**路径列表**，再交给 `PDFHandler.merge_pdfs`；`MergeWorker` 只是把该列表原样转给 `merge_pdfs`。

`merge_pdfs` 目前只认路径字符串，旋转来自布局字典的全局 `rotate`，且只对 90° 做了宽高互换；普通模式用 `show_pdf_page(rotate=...)` 并额外把 Stamp 注释渲染成图片手工换算坐标，图像模式用 PIL `Image.rotate(90)`（逆时针）后插入。UI 里 `_get_current_layout()` 把 `rotate` 固定写 0，所以用户当前没有任何单张纠偏手段。

约束：`feature-preservation` 要求 `code/core/` 公开行为与 MCP 9 个 Tool 不变、纯路径调用输出不变；`finance-ui-design-system` 要求图标与配色取自 `ui.tokens`；`invoice-ledger-ui` 要求九列结构、列宽与既有四项右键操作不变。

## Goals / Non-Goals

**Goals:**
- 每张发票独立保存 0/90/180/270 的顺时针角度，随行移动、排序、重命名保持绑定，删除即清除。
- 右键「旋转」子菜单四个入口，只作用于右键行；行内角标 + tooltip + 悬浮预览实时反映角度。
- 合并、打印、右侧实时预览四处方向一致；PDF / 图片 / OFD 都支持。
- 纯路径调用与既有布局 `rotate` 的输出保持原样，MCP / CLI 零改动。

**Non-Goals:**
- 不改写源文件（不做「另存为旋转后的 PDF」），不引入任意角度（如 17°）或拖拽旋转。
- 不新增台账列、不改 Excel 导出字段、不写 `config.json`。
- 不改变布局参数里全局 `rotate` 的既有语义（MCP 仍可用它统一旋转）。
- 不做批量旋转（台账本身是单行选择）。

## Decisions

### 决策 1：角度存进每行的 `file_info`，不入配置文件、不碰源文件

新增 `file_info['rotation']`（int，0/90/180/270，顺时针），`build_file_info` 统一写 0，读取处一律用 `.get('rotation', 0)` 兜底，避免旧数据结构或外部构造的字典报 KeyError。旋转只是渲染指令，`_open_file_at_row` 打开的仍是原文件。

否决方案：把旋转直接写进源 PDF（`page.set_rotation`）。不可逆、改坏原件、破坏审计，且图片与 OFD 无法统一处理。

否决方案：写入 `config.json`。文件列表本身不持久化，配置里只有路径字符串，重命名后无法稳定对应；无主键的旋转映射会在下次启动时错配到别的发票。

### 决策 2：新增渲染条目接口，保留「纯路径」接口

`FileListPanel` 增加 `get_render_items(sort_by='list')`，返回 `[{'path': str, 'rotation': int}, ...]`，排序规则与 `get_all_files` 完全一致（list/date/amount）。`get_all_files` / `get_sorted_files` 继续只返回路径，供批量重命名、导出、统计使用——它们不需要角度，也不应被迫解包字典。

主窗口的预览、合并、打印改用 `get_render_items`；「一式两份」复制时用 `dict(item)` 复制条目，避免两个副本共享同一个可变字典。

否决方案：让 `get_all_files` 直接返回字典。会波及重命名、导出、统计、MCP 等十余处调用，收益为零。

### 决策 3：`merge_pdfs` 同时接受字符串与条目，单张角度优先

`merge_pdfs` 入口用 `_normalize_render_items`（调用 `core.pdf_handler.normalize_rotation`）把入参统一成 `(path, rotation)`：字符串 → 角度 0；字典 → 取 `path` 与 `rotation`；角度按 `% 360` 归一到 {0,90,180,270}，非 90 倍数按 0 处理。分批切片、进度总数都基于规范化后的条目。

有效角度 = 单张角度非 0 时取单张角度，否则取布局 `rotate`。纯路径调用因此等价于「所有条目角度 0」→ 完全走旧逻辑，输出与改动前一致，MCP `merge_invoices` 不需要改 schema。

否决方案：新增必填的 `rotations` 平行数组。调用方要维护下标对齐，图片/OFD 一页变多页时极易错位，且破坏「纯路径调用不变」。

### 决策 4：单张旋转走独立渲染分支，不触碰全局 `rotate` 的旧分支

单张角度非 0 时：

- **普通模式**：先对源文档执行 `Document.bake()` 把注释（监制章）烘进页面内容，再 `show_pdf_page(target_rect, doc, i, rotate=(360-angle) % 360)`（PyMuPDF 的 `rotate` 以逆时针为正，这里换算成顺时针），并跳过原先手工换算注释坐标的循环。这样注释与页面一起旋转，避免为 180/270 另写一套坐标变换（旧代码只处理 90，且方向换算本身与 `show_pdf_page` 的顺时针并不一致）。若运行环境的 PyMuPDF 没有 `bake()`（`requirements.txt` 只锁 ≥1.24，个别旧版本可能缺），回退为整页 300 DPI 栅格化后顺时针旋转插入，保证输出方向正确。
- **图像模式**：整页 `get_pixmap(dpi=150)`（注释已在渲染结果内）→ 顺时针旋转 → 插入，跳过重复注释插入。
- **图片 / OFD**：图片用 PIL 整图顺时针旋转；OFD 逐页渲染后逐页旋转。
- 尺寸计算按旋转后的宽高（90/270 交换）缩放居中，保证不裁切。

单张角度为 0 时，沿用现有 `rotate` 分支（含旧注释坐标逻辑），不改一行旧行为。

否决方案：把全局 `rotate` 也统一成顺时针并重写注释处理。会改变 MCP 用户现有 `rotate=90` 的输出，违反 feature-preservation；修复历史方向问题不在本次范围。

否决方案：单张旋转直接叠加到全局 `rotate` 上。用户手册里「单张角度」是「这张发票最终朝哪边」，叠加会让 90+90 意外变成倒置；采用「优先」语义更可解释。

### 决策 5：顺时针语义在三条渲染路径上的落地

用户可见角度统一为顺时针：PyMuPDF 的 `show_pdf_page(rotate=a)` 实测以**逆时针**为正，故传入 `(360 - a) % 360` 才是顺时针；PIL 的 `rotate` 正值同样是逆时针，统一用 `pil.rotate(-a, expand=True)`；Qt 预览用 `QTransform().rotate(a)`（y 轴向下的坐标系里正角为顺时针）。三条路径同一数字得到同一朝向，避免「预览是正的、打印是倒的」。实现时已用 90° 的合成 PDF/PNG 逐像素核对了两端。

### 决策 6：行内角标复用「刷新」图标着色叠加，眼睛固定居中，tooltip 写角度

首列只有 36px，放不下文字。用 `code/res/icons/刷新_refresh.svg` 缩小到 8px、以主题 `accent` 着色（并在渲染前把 `stroke-width` 由 4 加粗到 6，否则 8px 下描边不足 1px、发虚看不出形状）后叠在眼睛图标右下角作为「已旋转」角标；tooltip 写成「悬停查看预览 · 已顺时针旋转 90°」。`apply_theme` 时重绘首列图标，保证深色模式角标颜色跟随令牌。

几何约束是本决策的关键：图标画布固定为 24px（`PREVIEW_ICON_SIZE`），眼睛固定渲染 16px 并**始终居中**（`PREVIEW_EYE_OFFSET = (24-16)//2 = 4`），角标只占用右下角 8px 的留白（`PREVIEW_BADGE_OFFSET = 24-8-1 = 15`）。因为眼睛的像素位置不随角标移动，已旋转行与未旋转行的眼睛在单元格里落点完全一致，台账首列不会出现「加了角标的行整体歪一点」；角标也不再压住眼睛图形或顶到画布边缘。表格 `setIconSize(24, 24)` 与画布同尺寸，Qt 不做二次缩放。

首版实现只有 16px 画布、眼睛铺满、角标 10px 画在 (6,6)，实测角标盖住了眼睛右半、且超出画布右下边缘、整枚图标看起来偏右下——即「角标不对齐」。改为上述 24px 画布方案后，`test_badge_keeps_eye_aligned` 用像素包围盒守住「眼睛不位移」。

否决方案：新增第十列或旋转角度文字列——与九列契约冲突。

否决方案：直接旋转眼睛图标本身——看起来像图标坏了，无法区分「预览」与「方向」。

### 决策 7：旋转后只刷新预览，不写配置、不动统计

`FileListPanel` 新增 `rotation_changed` 信号，主窗口捕获后用既有的 `preview_timer` 去抖（300ms）调用 `_update_preview`，不调用 `_on_config_changed`（那会顺带 `_save_config`，而旋转本就不入配置）。预览重建期间按钮与统计保持原样，避免「转一下金额变了」的误解。

### 决策 8：角度归一化收敛为一个纯函数

`normalize_rotation(angle)` 放在 `code/core/pdf_handler.py`（core 不依赖 Qt，UI 侧直接导入复用，保持单一来源），规则：任意整数 `% 360` 后取最近的 90 倍数；无法解析（None、非数字）按 0。菜单、累加、渲染条目、合并入参全部调用它，杜绝「270 + 90 = 360 显示 360°」这类边界。

### 决策 9：菜单入口统一走 `IconMenuAction` 行控件，子菜单用 `setMenu` 挂载

右键菜单里「打开文件 / 在文件夹中显示 / 删除 / 导出列表」四项是 `IconMenuAction`（QWidgetAction 承载 QWidget：左内边距 10 + 图标 18 + 间距 10 → 文字起点固定在行内 38px）。首版「旋转」用 `QMenu::addMenu()` 交出一行原生条目，它的图标/文字落点由 `QStyleSheetStyle` 按自己的度量绘制（图标贴着条目左缘、文字比行控件早 6px），于是这一行明显比其余四项左移——即用户看到的「旋转按钮没对齐」。

修法是让入口也由同一个 `IconMenuAction` 构造：文字与当前角度写在同一行的 QLabel 里，右侧补一个 `›`（`QLabel#menuChevron`，次级灰）提示还有下一级；子菜单通过 `QWidgetAction.setMenu()` 挂到该 action 上，悬停、点击、方向键仍由 `QMenu` 原生处理，不自己模拟。`QWidgetAction::setMenu()` 会把 action 的 `text()` 复制成子菜单标题，所以 action 必须 `setText()`（同时满足辅助技术朗读），否则子菜单标题会被清空。

对齐由构造保证而非靠调数值：五项共用同一套内边距/图标尺寸/间距，`test_rotate_row_aligns_with_other_items` 断言五行的图标列与文字列坐标集合只有一个元素。

## Risks / Trade-offs

- **[注释烘焙的版本依赖]** `Document.bake()` 在 PyMuPDF 1.24+ 可用，但打包环境若被降级可能缺失；设计用「探测 `hasattr` → 否则 300 DPI 栅格化」兜底，保证方向正确，代价是旧环境下旋转发票文字不可选中。
- **[栅格化质量]** 栅格化仅发生在图像模式或 bake 缺失的回退路径，且按 150/300 DPI 输出；普通模式在正常环境仍是矢量，打印清晰度不受影响。
- **[旋转后单张变小]** 90/270 旋转会交换宽高，长边贴住单元格短边时发票会缩小。这是「完整显示不裁切」的必然结果，spec 已明确优先保证完整可见。
- **[JPEG EXIF 方向]** 手机照片可能自带 EXIF Orientation，当前渲染链路不读取 EXIF；本次不处理，用户可先旋转 90° 校正。后续如需支持，应在加载时 `ImageOps.exif_transpose`，属独立变更。
- **[预览性能]** 每次旋转都会重建右侧第一页预览；用 300ms 去抖 + 只预览第一页，避免连续点击时卡顿。

## Migration Plan

1. 先落数据与 UI（角度字段、菜单、角标），此时合并仍不识别条目，功能处于「只记录不生效」的安全中间态。
2. 再扩 `merge_pdfs` 入参与渲染分支，主窗口切到 `get_render_items`；纯路径调用不受影响，可随时回退。
3. 最后补测试与文档；不涉及数据迁移，旧配置与旧 MCP 调用直接可用。

回退方式：主窗口改回 `get_all_files` 即可让旋转不参与合并；`merge_pdfs` 对字符串入参的分支保持原样，无破坏性变更。

## Open Questions

- 是否需要「跟随源文件持久化旋转」？（当前判定不需要：列表本身不持久化，且会引入路径映射问题。）
- 是否要把单张角度带给 MCP（例如 `merge_invoices` 支持 `rotations` 映射）？本次不做，纯路径兼容优先。
- 角标是否需要显示具体角度数字？36px 列宽下判定只保留角标 + tooltip，避免挤压图标。