中文：v0.3.0-preview 预览版

本次变更：新增本地 OCR 回退（RapidOCR / ONNX Runtime，离线识别，默认关闭，可在 code/config.json 或通过 INVOICE_TOOL_OCR_ENABLED 开启）；图片与无文字层扫描件 PDF 在后台异步识别，文件先入列并显示「OCR 识别中」，完成后回填字段与「OCR」/「需核对」标记，失败则降级为空字段且不阻断其他文件；台账九列结构保持不变。此版本为预览版，用于收集反馈，不建议作为稳定版使用。

English: v0.3.0-preview (pre-release)

What's new: local OCR fallback powered by RapidOCR / ONNX Runtime (offline, disabled by default; enable via code/config.json or INVOICE_TOOL_OCR_ENABLED). Images and scanned PDFs without a text layer are now queued immediately with an "OCR in progress" marker and recognized asynchronously in the background; fields are backfilled with "OCR" / "Needs review" markers, while failures degrade to empty fields without blocking other files. The nine-column ledger layout is unchanged. This is a preview build for feedback and is not recommended as a stable release.
