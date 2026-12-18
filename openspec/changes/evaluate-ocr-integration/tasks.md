# Tasks

## 1. 可行性验证与选型（PoC）

- [x] 1.1 对比 Python 原生 OCR 栈（RapidOCR/ONNX Runtime 等）与 Rust `ocr-rs` sidecar 的安装/许可证/模型可得性，按设计 D2 的五项标准记录结论到 `openspec/changes/evaluate-ocr-integration/poc.md`，验收：给出明确推荐方案与备选触发条件
- [x] 1.2 在 Windows 与 macOS（至少当前开发机）各跑通一次离线识别最小脚本：输入一张发票图片与 `tests/fixtures/invoices/HbPMdk.pdf`（无文字层），输出带坐标/置信度的文本，验收：单页标准档 1920px 长边 P50 ≤ 3s 并记录实测耗时
- [x] 1.3 核对所选 OCR 库与 PP-OCRv6 模型/字符集的许可证及再分发条款，在 `NOTICE` 或设计文档补记录，验收：许可证结论明确且不阻塞 MIT 分发
- [x] 1.4 验证 PyInstaller 打包（`invoice_tool.spec` / `invoice_tool_win.spec`）能收集 OCR 运行时与模型并启动识别，验收：打包产物冒烟识别成功，记录包体增量（目标 ≤ 150MB）

## 2. OCR 服务与字段解析核心

- [x] 2.1 新增 `code/core/ocr_service.py`：懒加载引擎、模型路径解析、缺失时降级，验收：缺模型/缺依赖时返回 None 且不抛异常（单元测试）
- [x] 2.2 实现图像预处理与识别封装（EXIF 方向修正、PDF 页面渲染、长边 1280/1920/2800 档位、对比度增强、置信度过滤），输出统一 `{text, lines, img_w, img_h}`，验收：对 `HbPMdk.pdf` 能返回非空文本且坐标在图像范围内
- [x] 2.3 移植参考项目 `src/ocr.js` 的文本优先 + 坐标回退字段解析为 Python 纯函数模块（金额、税额、开票日期、发票号码、买方、销方、票种），验收：单元测试覆盖至少 6 类票种样例与常见 OCR 错读（¥/1 混淆、中文大写金额）
- [x] 2.4 实现金额一致性校验（含税=不含税+税额、大写金额互证）与 `_source='ocr'`、`_confidence`、`_needs_review` 标记，验收：冲突样例被标记待确认且不静默写入单一金额
- [x] 2.5 为解析模块补充单元测试与脱敏图片 fixture（至少 5 类票种各 1 张 + 1 张无文字层 PDF），验收：`pytest tests/test_ocr_extraction.py` 全部通过并记录字段准确率基线

## 3. 提取链路与 UI/MCP 接入

- [x] 3.1 在 `PDFHandler.extract_all_invoice_info()` 实现文字层优先 + OCR 回退（仅图片/无可用文字层 PDF），验收：文字型 PDF 回归测试 OCR 调用次数为 0，`HbPMdk.pdf` 与图片样本能返回 OCR 字段
- [x] 3.2 在 `code/config.json` 增加可选 OCR 配置（默认关闭/或可用时提示开启）并兼容旧配置缺省，验收：旧配置加载不报错，关闭时行为与现状一致
- [x] 3.3 接入 `FileListPanel.build_file_info()` 与 `FileLoadWorker`：后台线程识别、进度可见、失败降级为空字段，验收：批量加载多张图片时 UI 不冻结且单个失败不影响其他文件
- [x] 3.4 在台账展示 OCR 来源/需核对标记（不改九列结构），验收：UI 测试或手工验证 OCR 字段行有可辨识标记且空字段行行为不变
- [x] 3.5 验证 MCP `extract_invoice_info` / `batch_extract_invoice_info` 自动走 OCR 回退且返回结构兼容，验收：MCP 工具测试覆盖扫描件与文字型 PDF 两类

## 4. 打包、文档与回归

- [x] 4.1 更新 `requirements.txt`（可选依赖/平台 marker）、`invoice_tool.spec`、`invoice_tool_win.spec`、`package_macos.sh`、`package_win.bat` 与 `.github/workflows/build.yml` 收集 OCR 运行时与模型，验收：双平台 CI 打包成功且产物含模型文件
- [x] 4.2 更新 `README.md` / `README_EN.md` 说明 OCR 能力、开关、离线隐私与体积说明，验收：文档命令与实际行为一致
- [x] 4.3 运行既有回归测试（`pytest tests/`）确认文字层/OFD/合并/重命名/MCP 无回退，验收：全部既有测试通过
- [x] 4.4 端到端验收：用混合列表（文字 PDF + 扫描件 PDF + 图片）完成加载、台账统计、重命名预览、合并打印，验收：文字型结果与改造前一致，OCR 文件字段可用且失败文件不阻断流程

## 5. 原型同步（全局契约）

- [x] 5.1 更新 `req/全局界面原型.html`：把 P8「OCR 回退（规划态）」区块改为已实现状态（OCR / 需核对 芯片、失败降级行、设置开关），验收：浏览器打开原型可见该区块状态已切换为「已实现」
- [x] 5.2 在原型「规范矩阵」表把 `ocr-fallback-extraction` 的状态由「待实施」改为「已实现」，并核对条目数与 `openspec/specs/ocr-fallback-extraction/spec.md` 一致，验收：矩阵条目数 = spec 中 `### Requirement` 数量
- [x] 5.3 核对原型新增区块的色值/字号/圆角/间距全部取自 `code/ui/tokens.py`，验收：原型 CSS 变量与 `tokens.py` 的 LIGHT/DARK 键值逐项一致，无自造令牌

## 6. OCR 异步回填优化（增量）

- [x] 6.1 拆分 `FileListPanel` 快速基础行构建与 OCR 回填接口（`build_base_file_info` / `update_file_info`，保留 `build_file_info` 同步语义），验收：现有 OCR 与台账测试不回归
- [x] 6.2 `FileLoadWorker` 两阶段加载：先 emit 基础行 `file_loaded`，再后台串行 OCR 并 emit `file_ocr_updated`，进度覆盖入列与识别两阶段，失败降级清除识别中标记，验收：批量拖入多张图片时文件名立即出现，OCR 逐个回填且界面不冻结
- [x] 6.3 `MainWindow` 接入 `file_ocr_updated` 原地更新台账行、统计与重复标记，保持行序与当前选中行，验收：回填后合计金额、统计、重命名预览同步更新
- [x] 6.4 UI 门禁：先在 `req/ui.pen` 新建「待审核」帧展示「OCR 识别中」芯片（`accent` 令牌），获用户审核通过后再实现台账芯片绘制，验收：审核通过记录
- [x] 6.5 补充异步回填测试（信号顺序、字段与芯片回填、失败保持空字段、统计刷新）并运行全量回归与混合列表端到端验收，验收：pytest 通过且无新增失败
- [x] 6.6 同步 `req/全局界面原型.html` P8 区块（「OCR 识别中」芯片说明）与规范矩阵条目数（7 条），验收：矩阵条目数 = spec 中 `### Requirement` 数量

## Workflow follow-up

- 评审通过后按 `openspec-apply-change` 进入实施。
- 实施完成并验证后归档变更。
