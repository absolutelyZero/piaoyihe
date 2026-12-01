# Tasks

## 1. 默认列宽与常量收敛

- [x] 1.1 在 `code/ui/file_list.py` 顶部新增模块级常量 `DEFAULT_COLUMN_WIDTHS`（9 个值：36/162/191/88/83/89/148/95/84，首列取 36 是因为 `setMinimumSectionSize(36)` 会把设计稿的 33 钳到 36），替换 `_init_ui` 内的局部 `fixed_widths`；验证：`python3 -m py_compile code/ui/file_list.py` 通过，界面列宽与改动前逐像素一致。
- [x] 1.2 把除路径列外的 `QHeaderView.ResizeMode.Fixed` 改为 `Interactive`，路径列由 `Stretch` 改为 `Interactive` 并以 `DEFAULT_COLUMN_WIDTHS[6]` 设初值；验证：手动拖动任一列分隔线，列宽跟随变化且九列标题与顺序不变。

## 2. 列宽的读取与应用

- [x] 2.1 在 `code/ui/file_list.py` 增加 `apply_column_widths(widths)`：校验长度为 9、每项为正整数，不合法时整体使用 `DEFAULT_COLUMN_WIDTHS`，逐列 `setColumnWidth`；验证：分别注入合法数组、长度不足数组、含字符串数组，前两者正确应用，后者回落到默认值。
- [x] 2.2 在 `code/ui/main_frame.py` 的 `_load_config()` 中读取 `column_widths`，在台账面板构造完成后调用 `apply_column_widths`；验证：把 config.json 的 `column_widths` 改成一组可辨识的宽度后启动，界面按该宽度渲染。
- [x] 2.3 在 `_load_config()` 里对 `column_widths` 做缺失/类型/长度容错，异常时静默使用默认值且不弹错误框；验证：删除该键、置为 `null`、置为 8 个元素三种情况启动均正常，无弹窗。

## 3. 调整后持久化

- [x] 3.1 在 `FileListPanel` 中连接 `horizontalHeader().sectionResized`，用 300ms 单次 `QTimer` 去抖，静默后通过信号 `column_widths_changed` 把当前九列宽度回调给上层；验证：拖动一列后在 300ms 内不触发回调，静默后只触发一次。
- [x] 3.2 在 `code/ui/main_frame.py` 连接该信号，把宽度写入 config.json 的 `column_widths`，沿用 `_save_config()` 的增量读写方式，不覆盖 `ignored_version` 等既有键；验证：调整列宽后 `config.json` 中 `ignored_version` 等原有键保持不变，`column_widths` 为 9 个整数。
- [x] 3.3 确认 `sectionResized` 去抖定时器以面板为 parent，并在面板析构后不再写盘；验证：构造面板、调整列宽后立即销毁，进程无异常输出。

## 4. 恢复默认列宽

- [x] 4.1 为台账表头启用 `customContextMenuRequested`，弹出仅含「恢复默认列宽」的右键菜单；验证：右键表头出现该菜单项，右键数据区仍是原有的四项菜单。
- [x] 4.2 实现恢复逻辑：点击后把九列宽度还原为 `DEFAULT_COLUMN_WIDTHS` 并触发一次持久化；验证：任意调整后点击恢复，九列回到默认宽度，重启后仍为默认宽度。

## 5. 空态与滚动回归

- [x] 5.1 在 `sectionResized` 中触发空态投放带的重新铺满，避免空态下调整列宽导致投放带错位；验证：空列表状态下调整列宽，投放带始终紧贴表头下方并铺满剩余区域。
- [x] 5.2 确认列总宽超过视口时横向滚动条正常出现、各列不被压缩；验证：把窗口缩窄到小于九列总宽，滚动条出现且每列保持设定宽度。

## 6. 测试与文档

- [x] 6.1 新增 `tests/test_ledger_column_widths.py`：覆盖默认值应用、合法配置还原、缺失/非法配置回落、恢复默认后宽度等于常量、`sectionResized` 去抖只回调一次；验证：`python3 -m unittest tests.test_ledger_column_widths` 全部通过。
- [x] 6.2 跑既有回归：`python3 -m unittest tests.test_ui_shell tests.test_font_alignment tests.test_ledger_column_widths`，确认失败集合与改动前基线一致；验证：无新增失败。
- [x] 6.3 在 `README.md` 与 `README_EN.md` 的使用说明中补一句「台账列宽可拖动调整，右键表头可恢复默认」；验证：中英文两处描述一致。
