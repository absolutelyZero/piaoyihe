# Design

## Context

- 当前提取链路：`PDFHandler.extract_all_invoice_info()` → `InvoiceExtractorFactory.get_extractor()` → 各票种 extractor；`InvoiceExtractor.__enter__` 用 `fitz.open()` 读取 `page.get_text(sort="block")`。无文字层的扫描件匹配不到任何票种关键字，返回 `None`。
- 台账加载：`FileListPanel.build_file_info()` 对 `is_image_file()` / `is_ofd_file()` 直接返回空字段；`FileLoadWorker` 在 QThread 中逐个调用。MCP 的 `extract_invoice_info` 直接调用 `extract_all_invoice_info()`。当前实现中 `build_file_info()` 在图片/无文字层 PDF 上同步调用 OCR（首次引擎加载约 1.5–2s，之后每页约 1–2s），`file_loaded` 要等 OCR 结束才 emit，导致拖入多张图片时文件名逐张延迟出现、首屏明显卡顿。
- 依赖现状：Python 3.13 CI（Windows/macOS x64+arm64）、本地 3.14；`requirements.txt` 只有 PyMuPDF/PySide6/Pillow/requests/openpyxl/mcp/ofd2pdf，无 OCR 运行时。PyInstaller spec 已用 `collect_data_files` 处理可选平台依赖（ofd2pdf 先例）。
- 参考项目 `erma0/fapiao-print`（MIT）：Tauri 2 + Rust，OCR 通过 `ocr-rs 2.4`（PP-OCRv6 small 检测/识别 + MNN，模型 `PP-OCRv6_small_det.mnn` / `PP-OCRv6_small_rec.mnn` / `ppocr_keys_v6_small.txt`）实现；默认标准档长边 1920px、快速 1280、精确 2800；最小置信度 0.3；`with_parallel(false)` 避开 MNN 非线程安全；EXIF 修正 + 对比度增强；字段解析在 `src/ocr.js`（文本优先 + 坐标回退、金额/大写金额互证）。其 OCR 仅桌面版启用（`ocr` feature + Windows 构建），Web 版无 OCR；参考代码是 Rust/JS，不能直接 import 到 Python 项目。
- 现有测试夹具：`tests/fixtures/invoices/` 11 个 PDF，其中 `HbPMdk.pdf` 文字层为 0 且含图片，可作为扫描件回退样本；其余多数为文字型 PDF。现有仓库无图片票据样本（`scripts/evaluate_invoice_extraction.py` 提到 14 张图片票据未入库），需补充脱敏图片夹具。

## Goals / Non-Goals

**Goals:**
- 在 Python 桌面应用内落地「文字层优先、OCR 回退」的最小可用链路，覆盖图片与无文字层 PDF。
- 保持文字层/OFD 提取结果与性能不变，OCR 可关闭、可降级，且完全离线。
- 明确跨平台打包（Windows + macOS）与模型体积/许可证/性能/测试验收标准，给出可实施的任务分解。

**Non-Goals:**
- 不替换或重构现有 7 类票种 extractor、合并排版/打印/旋转主流程。
- 不引入云端 OCR、不自动查验发票、不追求参考项目的全部字段（项目名称/备注/医疗明细等）在首期全部覆盖。
- 不在本变更中直接提交 OCR 业务代码或模型二进制（本次是 proposal 规划产物）。

## Decisions

### D1. 触发策略：文字层优先 + 显式回退
- 在统一入口（`PDFHandler.extract_all_invoice_info` 或新增 `OcrInvoiceExtractor` 适配器）判断：PDF 走现有 extractor；若返回 None 且页面无可提取文字，则调用 OCR 服务；图片走 OCR 服务。OFD 维持现状（已有结构化提取）。
- 原因：避免 OCR 覆盖高可信文字层；不改各票种 extractor 的 `can_handle` 逻辑。
- 备选：把 OCR 文本直接塞进现有 extractor（风险：改变文字层行为/性能，且图片需要先渲染）；或所有文件统一 OCR（性能/准确率回退，不可取）。

### D2. 运行时选型（需 PoC 拍板）：推荐 Python 原生 OCR 栈，备选 Rust sidecar
- 方案 A（推荐）：Python 进程内 OCR，例如 `rapidocr-onnxruntime` / `rapidocr`（PP-OCR 模型，ONNX Runtime）+ Pillow/NumPy；或 `paddleocr`（依赖 PaddlePaddle，体积大、Win7 不友好）。优先验证 RapidOCR 对 PP-OCRv6 模型的兼容性与许可证；若模型格式不兼容，评估导出 ONNX 或采用其自带 PP-OCRv4/v5 中文模型。
- 方案 B：仿照参考项目用 Rust + `ocr-rs` 编译 sidecar/动态库，Python 通过 subprocess/NDJSON 调用（项目已有 Java sidecar 经验可借鉴）；优点是复用参考实现和 PP-OCRv6 MNN 模型，缺点是需为 Win x64 + macOS x64/arm64 交叉构建、引入 Rust 工具链与额外 IPC 层。
- 选型标准（PoC 验收）：① 在 CI 的 Python 3.13、Windows + macOS 双平台可安装并离线运行；② 许可证允许 MIT 项目再分发（模型许可证单独确认，PaddleOCR 模型为 Apache-2.0，需核对 PP-OCRv6 模型仓库声明）；③ 包体积增量可控（目标单平台增量 ≤ 150MB，理想 ≤ 80MB）；④ 单页 1920px 长边识别 P50 ≤ 3s、P95 ≤ 8s（CPU 4 线程，参考项目默认标准档）；⑤ 与现有 PyInstaller onefile/onedir 打包兼容。
- 建议先做方案 A 的 1 天 PoC；若 PyInstaller 打包失败或模型不可得，再切方案 B。

### D3. 预处理与识别参数（对齐参考项目）
- PDF 页面用 PyMuPDF 渲染到长边 1920px（标准档，可配置 1280/1920/2800 对应 fast/standard/precise）；图片读取 EXIF 方向后按同规则缩放。
- 复用参考项目的图像增强思路（暗部/亮部 1% 直方图拉伸、可选 USM/Lanczos3 锐化）；灰度/对比度增强做成可开关预处理。
- 输出统一结构：`{text, lines:[{words:[{text,x,y,w,h,confidence}], confidence}], img_w, img_h}`；坐标统一映射回原始页面/图片像素空间，便于坐标回退规则复用。
- 置信度阈值默认 0.3（过滤低置信词），金额/发票号等关键字段额外要求互证；单页失败不抛出到 UI。

### D4. 字段抽取：文本规则 + 坐标回退，首期收敛范围
- 把参考项目 `src/ocr.js` 的提取策略移植为 Python 纯函数模块（不依赖 JS 运行时）：文本正则优先，坐标区域回退（买方左上、销方右上、金额区、备注区）；金额同时识别小写数字与中文大写金额并互证（含税=不含税+税额）。
- 首期字段与现有台账/重命名/MCP 对齐：`amount`、`tax_amount`、`invoice_date`、`invoice_code`、`buyer_name`、`seller_name`、`invoice_type`/`product_type`（能识别则填）。其余扩展字段（项目名称、备注、出发/到达站等）列为后续增量。
- 结果新增内部来源标记（如 `_source: 'ocr'`、`_confidence`、`_needs_review`），不破坏既有键名；UI 以行内小标识/提示展示「OCR」或「需核对」。
- 备选：直接把 JS 逻辑用 Node 子进程执行（引入 Node 运行时，体积与打包复杂度高）；不推荐。

### D5. 接入点与线程模型（两阶段：先入列、后台回填）
- 新增 `code/core/ocr_service.py`（懒加载引擎、模型路径解析、图像预处理、识别、字段解析）与可选配置键（`ocr_enabled` 默认 false/或首次可用时提示开启；`ocr_precision` 默认 standard）。配置放 `code/config.json` 兼容旧配置缺省。
- **阶段 1（快速入列）**：`FileListPanel.build_base_file_info()` 只做 stat 与类型判断；文字型 PDF 保持现有文字层提取（毫秒级）不变；图片与无文字层 PDF 先返回空字段行并附 `_ocr_pending=True`，不调用 OCR。`FileLoadWorker` 立即 emit `file_loaded`，文件名、路径、大小、修改时间马上出现在台账；识别中的行在文件名后显示「OCR 识别中」芯片（`accentTint`/`accentBorder`/`accent`，不新增色值），字段保持空值。
- **阶段 2（后台回填）**：`FileLoadWorker` 在同一后台线程内对 `_ocr_pending` 文件逐个串行调用 OCR（引擎单例串行，不并发）；完成后 emit 新信号 `file_ocr_updated(file_info)`（携带路径、字段、`_source`、`_confidence`、`_needs_review`，并清除 `_ocr_pending`）。主线程 `_on_file_ocr_updated` 调用 `FileListPanel.update_file_info()` 原地更新该行九列字段与芯片：识别成功且无需核对显示「OCR」，需核对显示「需核对」且字段显示 `—`；失败或未识别时清除「OCR 识别中」芯片并保持空字段，不阻断其他文件。回填不重建表格、不改行序、保留当前选中行，并刷新统计与重复检测。
- **进度与完成语义**：`progress` 按「N 个入列 + M 个 OCR 识别」总步数推进，避免进度条回退；`finished` 仍在全部 OCR 结束后发出，保持现有「加载完成」与按钮状态机不变。
- `build_file_info()` 保留同步语义（内部调用基础行构建 + OCR 回填），供 MCP、测试及非 worker 调用方使用，既有接口与返回键名不变。
- MCP `extract_invoice_info`/批量接口复用同一 `PDFHandler` 入口，因此自动获得 OCR 回退；返回结构保持 `info` 字典兼容。
- 批处理并发：OCR 引擎单例串行或小批量（参考项目禁用 rayon 并行，MNN 非线程安全），批内 batch 16；避免多线程同时调用同一 session。

### D6. 可选依赖与打包
- 运行时依赖放入 `requirements.txt` 的可选分组或平台 marker（与 ofd2pdf 的 try/except 先例一致）；模型文件放 `code/res/ocr_models/`（或 `models/`），spec 用 `collect_data_files`/datas 收集；缺失时启动降级，不崩溃。
- CI 矩阵补充 OCR 冒烟任务：安装依赖 → 运行 `tests/test_ocr_extraction.py`（fixture + 断言字段/降级）→ 打包后检查 `dist` 内含模型并执行 `--ocr-smoke` 或调用服务识别一张样例。
- 许可证：参考项目 MIT 可借鉴代码；PP-OCRv6 模型/字符集与所选 OCR 库的许可证需在 PoC 任务中核对并写入 NOTICE。

### D7. 失败与降级语义
- 任何 OCR 异常（缺模型、加载失败、识别空结果、超时）只记录日志并返回 None/空字段，文件继续加入台账并可合并；UI 给出一次性的非阻塞提示。
- 低置信字段留空或标 `needs_review`，不覆盖高可信值；OCR 结果缓存按文件路径+大小+mtime 内存缓存，避免重复识别（可选持久缓存后续再做）。

## Risks / Trade-offs

- [OCR 运行时跨平台/打包失败（尤其 PyInstaller + onnxruntime/Paddle）] → 先做 1 天 PoC 双平台验证；失败则切 Rust sidecar（D2-B），并把 OCR 做成可选 feature。
- [模型体积导致安装包膨胀（PP-OCRv6 small + 运行时约数十~百 MB）] → 用轻量 small 模型；仅桌面端启用；评估安装包/便携版拆分（参考项目分轻量版/OCR 版），必要时提供按需下载但需满足离线/隐私约束（首期建议随包分发）。
- [OCR 误识别导致金额/发票号错误] → 金额互证 + 低置信留空 + 需人工确认标记；不静默覆盖文字层；回归测试覆盖典型错读（如 ¥/1 混淆）。
- [MNN/ONNX 引擎线程安全与 UI 卡顿] → 后台线程 + 单引擎串行/批处理；采用「先入列、后台回填」两阶段加载，文件名等基础信息立即显示并带「OCR 识别中」芯片，OCR 完成后原地更新；回填时按路径定位行（排序开启时以表格行映射为准），不重建表格、不改行序。
- [现有 `image-merge-support` 规范规定图片跳过字段提取，直接实现会与规范冲突] → 本变更已用 MODIFIED 增量更新该 requirement，明确 OCR 启用时回退识别、未启用保持空字段。
- [无图片票据真实样本，准确率无法在仓库内验证] → 需要补充脱敏图片 fixture（至少 5 类票种各 1 张）后再做准确率基线；首期先以 `HbPMdk.pdf`（无文字层 PDF）和人工构造图片样本验证链路。

## 原型同步（全局契约）

按 `AGENTS.md` 与 `openspec/config.yaml` 的全局契约，本变更实施时必须同步维护 `req/全局界面原型.html`：

- **P8 区块**：把 OCR 行的界面落点改为已实现状态（文件名后的 `OCR 识别中` / `OCR` / `需核对` 芯片、失败降级为空字段的行、九列不变），并补上设置中的 OCR 开关示意。
- **原型门禁**：新增「OCR 识别中」行内芯片属于界面新增状态，实施 UI 代码前必须先在 `req/ui.pen` 新建「待审核」帧展示识别中芯片方案（不改动现有主工作台帧），待用户审核通过后再实现。
- **规范矩阵**：把 `ocr-fallback-extraction` 从「待实施」改为「已实现」，条目数保持与 `spec.md` 的 `### Requirement` 数量一致（新增异步回填 Requirement 后为 7 条）。
- **令牌约束**：OCR 相关状态色只能复用 `code/ui/tokens.py` 的既有语义令牌（`accent` 表示 OCR 来源/识别中、`warning` 表示需核对），不得新增色值。

## Migration Plan

1. 保持默认关闭 OCR（配置缺省 false），老用户升级后行为与现状一致；提供设置开关与首次提示。
2. 开启后仅对图片/无文字层 PDF 生效；文字层/OFD 路径不动，可随时关闭回退到旧行为。
3. 回滚：移除 OCR 依赖与模型、关闭配置开关即可恢复；新增字段（来源/置信）均为附加键，旧版读取不受影响。

## Open Questions

- 首期 OCR 运行时最终选 Python 原生库（RapidOCR/ONNX 等）还是 Rust `ocr-rs` sidecar？由 PoC 结果按 D2 标准拍板（不影响 spec/任务分解，只影响任务 1 的选型产物）。
- PP-OCRv6 模型是否可从公开渠道取得并允许随 MIT 项目再分发，需在 PoC 中核实许可证与模型来源。
- 是否需要首期在 UI 提供 OCR 结果人工编辑/确认交互，还是仅展示来源/需核对标记（当前 spec 要求标记与不静默填充，编辑交互可列为后续）。
