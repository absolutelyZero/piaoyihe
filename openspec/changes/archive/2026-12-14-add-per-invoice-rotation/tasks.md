---
AIGC:
  Label: "1"
  ContentProducer: 001191340100MA8QP9WJ5400000
  ProduceID: 02123c03-b11f-49a5-9780-fa7746f958f3:bbd9b8e9-286e-404e-8bc9-b1e561e88211
  ReservedCode1: ""
  ContentPropagator: 001191340100MA8QP9WJ5400000
  PropagateID: 02123c03-b11f-49a5-9780-fa7746f958f3:bbd9b8e9-286e-404e-8bc9-b1e561e88211
  ReservedCode2: ""
---
# Tasks

## 1. 单张角度模型与行内状态

- [x] 1.1 在 `code/ui/file_list.py` 增加模块级 `normalize_rotation(angle)`：任意输入归一到 {0, 90, 180, 270}（`% 360` 后取 90 的倍数，非法值按 0），并增加 `ROTATION_STEP = 90`、`ROTATION_ANGLES = (0, 90, 180, 270)` 常量；验证：`python -m py_compile code/ui/file_list.py` 通过，`tests/test_invoice_rotation.py::RotationModelTests` 覆盖 0/360/450/-90/None/'abc' 六种输入。
- [x] 1.2 `build_file_info` 的两个返回分支都写入 `'rotation': 0`；`add_file_info`、`_update_table`、`refresh_display` 读取时统一用 `file_info.get('rotation', 0)`，确保旧字典不抛 KeyError；验证：用不含 `rotation` 键的字典调用 `add_file_info`，界面正常且 `files[0]['rotation']` 读作 0。
- [x] 1.3 实现 `FileListPanel.get_file_rotation(row)` 与 `set_file_rotation(row, angle)`：校验行号范围，归一化后写回 `files[row]['rotation']`，越界返回 False 并静默不改动；验证：对空列表与越界行调用返回 False、无异常；合法行写入 90 后读取为 90。
- [x] 1.4 `set_file_rotation` 在角度实际变化时发出新增信号 `rotation_changed`（无参数），并刷新该行的首列单元格；验证：同一角度重复设置不触发信号，90→180 触发一次，90→90 触发零次。
- [x] 1.5 保证角度随行绑定：`move_up` / `move_down` / 列头排序 / `update_file_path` 后，`get_render_items()` 中该路径仍带原角度，删除该行后角度随之消失；验证：`tests/test_invoice_rotation.py::RotationBindingTests` 覆盖上移、按金额排序、重命名与删除四种情况。

## 2. 右键「旋转」子菜单

- [x] 2.1 在 `_show_context_menu` 中于「在文件夹中显示」之后插入 `QMenu("旋转")` 子菜单，含「顺时针旋转 90°」「逆时针旋转 90°」「旋转 180°」「恢复原方向」四项，图标复用 `刷新_refresh.svg`，样式沿用菜单既有 QSS；验证：离屏构造面板并展开菜单，四项文本齐全，子菜单位于「在文件夹中显示」与「删除」之间。
- [x] 2.2 四个入口分别调用 `set_file_rotation(row, (当前 + 90) % 360)`、`(当前 - 90) % 360`、`(当前 + 180) % 360`、`0`，且只作用于右键定位到的 `data_row`，不影响其他行；验证：`tests/test_invoice_rotation.py::RotationMenuTests` 断言第 2 行旋转后第 1、3 行角度不变，270° 再逆时针为 180°、顺时针为 0°。
- [x] 2.3 「恢复原方向」在角度为 0 时 `setEnabled(False)`，非 0 时可用；子菜单标题附带当前角度提示（如「旋转（当前 90°）」）以便核对；验证：对 0° 行打开菜单该项禁用，对 90° 行可用且标题包含 90°。
- [x] 2.4 确认原有四项（打开文件、在文件夹中显示、删除、导出列表）的文本、图标、危险级样式与槽函数不变，`test_ui_shell.py::test_10_context_menu_danger_action` 继续通过；验证：`python -m unittest tests.test_ui_shell` 无新增失败。

- [x] 2.5 「旋转」入口改为 `IconMenuAction` 行控件（同内边距/图标/间距）+ 右侧 `›` 提示，子菜单用 `setMenu` 挂载由 Qt 原生打开；action 补 `setText` 以免 `setMenu` 清空子菜单标题。验证：`test_rotate_row_aligns_with_other_items` 断言五行图标列/文字列坐标唯一，`test_rotate_row_click_opens_submenu` 覆盖点击弹出与选完即收起父子菜单，浅深主题截图核对对齐。

## 3. 行内角标与悬浮预览

- [x] 3.1 抽出 `_build_preview_item(file_info)` 统一生成首列单元格（图标、居中、tooltip），`add_file_info` 与 `_update_table` 复用它；验证：两处生成的单元格 tooltip 与图标一致，重复导入不出现两套逻辑。
- [x] 3.2 已旋转行使用 `_rotation_preview_icon()`：眼睛图标右下角叠加 10px 的 `刷新_refresh.svg` 着色角标（颜色取 `theme.tokens['accent']`），tooltip 追加「已顺时针旋转 X°」；0° 行保持原图标与原 tooltip；验证：`tests/test_invoice_rotation.py::RotationBadgeTests` 断言 90°/180° 行图标 `cacheKey()` 与 0° 行不同，tooltip 含对应角度，0° 行 tooltip 不含「旋转」。
- [x] 3.3 `apply_theme` 触发首列图标重绘，深浅主题下角标颜色跟随 `accent` 令牌；验证：切换 `apply_theme(True/False)` 后角标像素主色等于对应主题 accent，不残留上一主题颜色。


- [x] 3.6 首列图标改为 24px 画布：眼睛固定 16px 居中、角标 8px 落在右下角留白，并给表格设置同尺寸 `iconSize`；角标描边加粗到 6 以便 8px 下仍可辨认。验证：`test_badge_keeps_eye_aligned` 断言未旋转行与已旋转行的眼睛像素包围盒完全一致、`table.iconSize()` 为 24×24，浅色/深色截图逐行核对首列图标落点一致。
- [x] 3.4 `PreviewPopup.show_preview` 增加 `rotation=0` 参数，在缩放前对 PDF / 图片 / OFD 的首页 pixmap 应用 `QTransform().rotate(rotation)`（正角顺时针）；`_show_preview_popup` 传入该行当前角度；验证：`tests/test_invoice_rotation.py::RotationPreviewTests` 用 100×200 的合成图片（上半红下半蓝）验证 90° 后红色区域位于右侧，且浮窗尺寸不超过 780×980。
- [x] 3.5 确认旋转后九列数量、列标题、`DEFAULT_COLUMN_WIDTHS` 与表头排序行为不变；验证：`python -m unittest tests.test_ledger_column_widths` 全部通过。

## 4. 渲染条目与主窗口链路

- [x] 4.1 在 `FileListPanel` 新增 `get_render_items(sort_by='list')`，返回按 list/date/amount 排序的 `[{'path', 'rotation'}]`，排序键与 `get_all_files` 完全一致；验证：`RotationRenderItemsTests` 断言列表顺序、金额排序、日期排序下的路径序与 `get_all_files` 相同，且每项 rotation 与行状态一致。
- [x] 4.2 `main_frame._generate_preview_images` 改用 `get_render_items`，删除对 `get_all_files`/`get_sorted_files` 的重复排序分支，一式两份处用 `dict(item)` 复制；验证：补丁 `pdf_handler.merge_pdfs` 捕获入参，开启一式两份时入参为 2N 个独立字典且角度正确。
- [x] 4.3 `_on_merge_all` 与 `_on_print` 同样改用渲染条目，空列表判断仍基于 `get_all_files`；`MergeWorker` 接口保持不变；验证：离屏调用 `_on_merge_all`（输出到 `.testtmp`）后，`MergeWorker.pdf_paths` 为字典条目，合并成功。
- [x] 4.4 在 `main_frame._init_ui` 连接 `file_list.rotation_changed` 到新的 `_on_rotation_changed`：用 300ms 单次定时器去抖调用 `_update_preview`，不调用 `_save_config`；验证：旋转一次后 300ms 内不刷新，静默后刷新一次，`config.json` 的 mtime 不变。

## 5. PDFHandler 按单张角度渲染

- [x] 5.1 在 `code/core/pdf_handler.py` 增加 `_normalize_render_items(pdf_paths)`：字符串→(path, 0)，字典→(path, 归一化 rotation)，非法条目跳过；`merge_pdfs` 用它规范化后再分批，`total_files`/进度按条目计数；验证：`tests/test_invoice_rotation.py::MergeRotationTests` 断言纯路径、字典、混合三种入参都被正确规范化。
- [x] 5.2 `_merge_files_into_doc` 接收条目列表，单张角度非 0 时进入新分支：普通模式先 `Document.bake()`（`hasattr(doc, 'bake')` 为真时）再 `show_pdf_page(rotate=angle)`，并跳过原注释循环；无 `bake` 时整页 300 DPI 栅格化后顺时针旋转插入；验证：合成长文本 PDF，90° 合并后输出文字包围盒落在单元格右上区域，方向为顺时针。
- [x] 5.3 图像模式：单张角度非 0 时整页 `get_pixmap(dpi=150)` → `pil.rotate(-angle, expand=True)` → 插入，跳过重复注释插入；未旋转时保持原逻辑；验证：同一 PDF 在普通模式与图像模式下合并，采样文字/图形位置得到同一朝向。
- [x] 5.4 图片与 OFD：`_open_image_pixmap` 增加顺时针旋转 helper，PNG/JPG 与 OFD 每页按单张角度旋转后插入；验证：合成上半红下半蓝的 PNG，90° 合并后红色在右侧；OFD 用 `tests/data` 样本验证每页朝向一致。
- [x] 5.5 尺寸与居中：旋转后按交换的宽高计算缩放，90/270 交换、180 不变，保证发票四边完整落在单元格内且居中；验证：长边大于单元格短边的发票旋转 90° 后，输出包围盒四边都在单元格内且上下留白差 ≤1pt。
- [x] 5.6 有效角度与兼容：单张角度非 0 时覆盖布局 `rotate`，为 0 时沿用布局 `rotate`；纯路径调用与布局 `rotate=0/90` 的输出与改动前逐页一致；验证：既有 `python -m unittest tests.test_ui_merge_behavior tests.test_divider_visibility tests.test_ofd_support tests.test_mcp_tools` 全部通过。

## 6. 集成回归与文档

- [x] 6.1 新增 `tests/test_invoice_rotation.py` 汇总上述用例（角度归一化、行内状态、菜单、角标与 tooltip、悬浮预览方向、渲染条目排序、合并方向、纯路径兼容），运行 `python -m unittest tests.test_invoice_rotation` 全部通过。
- [x] 6.2 跑 UI 与配置回归 `python -m unittest tests.test_ui_shell tests.test_font_alignment tests.test_ledger_column_widths`，确认无新增失败，且 `config.json` 键集合与改动前一致。
- [x] 6.3 用一组横竖混排的 PDF + PNG + OFD 手工走查：右键旋转单张 → 角标与 tooltip 更新 → 悬浮预览方向正确 → 右侧预览刷新 → 合并与打印方向一致；在浅色与深色主题各做一次。
- [x] 6.4 在 `README.md` 与 `README_EN.md` 的使用说明各补一句「台账行右键可旋转单张发票（顺时针 90°/逆时针 90°/180°/恢复原方向），仅影响预览、合并与打印，不改源文件」；验证：中英文描述一致，`openspec validate add-per-invoice-rotation --strict` 通过。

## Workflow follow-up

- 实施完成、全部任务勾选后，运行 `openspec archive add-per-invoice-rotation -y` 归档。
- 归档后确认 `openspec/specs/invoice-rotation/spec.md` 已生成、`invoice-ledger-ui` 的两条 MODIFIED 需求已合并，且 `openspec list --specs` 能查到新能力。