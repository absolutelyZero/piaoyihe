# Proposal

## Why

票易合目前只从 PDF 文字层与 OFD 元数据提取字段：图片文件被有意跳过字段提取，扫描件 PDF（无文字层）在工厂里匹配不到提取器，台账金额/税额/日期为空，批量重命名与 MCP 提取也无法覆盖这些票据。用户需要先把纸质发票拍照或扫描后参与合并打印、重命名与统计；参考项目 `erma0/fapiao-print` 已用本地 PP-OCRv6 模型证明「文字层优先、OCR 回退」的桌面端方案可行。本次先做可行性评估并给出可实施的接入方案，不在本变更中直接改业务代码。

## What Changes

- 评估并记录接入 OCR 的可行性结论、方案对比（Python 原生 OCR 运行时 vs 复用参考项目 Rust `ocr-rs` 引擎）、推荐路线与待验证风险。
- 规划「文字层优先、OCR 回退」的字段提取链路：现有 PDF/OFD 提取保持不变；仅在无可用文字层或图片文件时触发本地 OCR，不联网、不上传票据。
- 新增 OCR 识别能力：按页渲染、方向与 EXIF 修正、置信度过滤、字段抽取与金额交叉校验；把 OCR 结果以「需人工确认」的置信/来源标记呈现，不静默覆盖高可信文字层结果。
- OCR 加载采用「先入列、后台回填」两阶段：拖入图片或扫描件时先把文件名等基础信息加入台账，识别中在文件名后显示「OCR 识别中」状态芯片；识别完成后原地回填字段并把芯片更新为「OCR」或「需核对」，失败/未识别时清除芯片并保持空字段，不阻塞界面与后续文件加载。
- 规划跨平台（Windows/macOS）与打包、模型体积/许可证/隐私/性能的验收标准，并给出分阶段任务与回归测试范围。

## Capabilities

### New Capabilities

- `ocr-fallback-extraction`: 图片与无文字层 PDF 的本地 OCR 回退提取，包括触发条件、字段输出与置信标记、金额校验、失败降级、离线与隐私约束、跨平台运行和打包要求。

### Modified Capabilities

- `image-merge-support`: 「图片文件跳过字段提取」的行为需要从「始终跳过」调整为「默认仍可跳过，启用 OCR 后回退识别并在台账显示结果」——现有 spec 明确写了图片不提取字段，因此必须走增量修改而不是新能力覆盖。

## Impact

- 代码：`code/core/pdf_handler.py`、`code/core/invoice_extractors/`（或新增 OCR 适配层）、`code/ui/file_list.py` 的 `build_file_info` 与台账行回填、`code/ui/file_load_worker.py` 的两阶段加载、`code/ui/main_frame.py` 的回填信号接入与统计刷新、`code/mcp_server/tools.py` 的提取入口；不改合并排版与打印主流程。
- 依赖与分发：需新增本地 OCR 运行时与模型文件（PP-OCRv6 small 检测/识别模型与字符集），并更新 `requirements.txt`、`invoice_tool.spec`、`invoice_tool_win.spec`、`package_macos.sh`、`package_win.bat` 与 CI 打包配置。
- 兼容性：保留现有 PDF 文字层与 OFD 提取路径与 MCP 返回结构；OCR 为可选/可关闭能力，不改变无 OCR 环境下的既有行为。
- 参考：`https://github.com/erma0/fapiao-print`（MIT，Tauri/Rust，`ocr-rs 2.4` + PP-OCRv6 + MNN，仅 Windows 桌面 OCR 版提供识别；其 OCR 逻辑可借鉴，不能直接作为 Python 依赖复用）。
