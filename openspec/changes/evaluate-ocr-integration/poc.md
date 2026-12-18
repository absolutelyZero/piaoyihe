# OCR 集成可行性验证（PoC）结论

日期：2026-12-18
环境：macOS x86_64（开发机），Python 3.13.12（`.venv313`），rapidocr-onnxruntime 1.2.3，
onnxruntime 1.23.2，PyMuPDF 1.27.2.2，PyInstaller（Python 3.13 环境）。
说明：Windows 实机未在本机执行，Windows 侧由 `.github/workflows/build.yml` 的
Windows 矩阵任务执行同等依赖安装、单测与 `--ocr-smoke` 校验（见任务 4.1）。

## 1. 运行时选型对比（任务 1.1）

按设计 D2 的五项标准对比「方案 A：Python 原生 OCR 栈（rapidocr-onnxruntime +
ONNX Runtime）」与「方案 B：Rust `ocr-rs` sidecar」。

| 标准 | 方案 A：rapidocr-onnxruntime + onnxruntime | 方案 B：Rust `ocr-rs` sidecar |
| --- | --- | --- |
| ① CI 的 Python 3.13、Windows + macOS 可安装并离线运行 | 满足。PyPI 提供 CPython 3.13 的 macOS x64/arm64 与 Windows x64 wheel，安装即用；模型随包内置，运行时零网络。注意：Python 3.14 暂无 onnxruntime wheel，`requirements.txt` 用 `python_version < '3.14'` 跳过并自动降级 | 需为 Win x64 + macOS x64/arm64 维护 Rust 工具链与三套交叉构建产物，并额外实现 subprocess/NDJSON IPC；离线可满足但工程成本高 |
| ② 许可证允许 MIT/Apache 项目再分发 | 满足。rapidocr-onnxruntime 为 Apache-2.0，onnxruntime 为 MIT，OpenCV/NumPy/Shapely/pyclipper/PyYAML/Pillow 均为 Apache-2.0/MIT/BSD 类宽松许可；内置 PP-OCRv3 模型来自 PaddleOCR（Apache-2.0）。已写入仓库根 `NOTICE`，不阻塞项目（Apache-2.0）再分发 | 满足。`ocr-rs` 与 PP-OCRv6 模型同为 Apache-2.0/MIT 类宽松许可，但需额外声明 Rust 依赖树 |
| ③ 包体增量可控（目标 ≤ 150MB，理想 ≤ 80MB） | 实测增量约 **+179MB**（见第 4 节），超过 150MB 目标。主要来自 OpenCV 86MB 与 onnxruntime 65MB；可通过换 `opencv-python-headless`、裁剪 cv2 动态库、提供轻量版/OCR 版双产物或按需模型包缓解 | 复用 `ocr-rs` 与 PP-OCRv6 small MNN 模型，增量预计可压到 80MB 以内，但需额外维护 Rust 构建产物 |
| ④ 单页 1920px 长边 P50 ≤ 3s、P95 ≤ 8s | 满足。实测 P50 1.798s（扫描件 PDF）/ 1.286s（图片），最大 2.375s（含首次模型初始化）；5 次采样 P95 约 2.375s，远低于阈值（见第 2 节） | 参考项目实现，预计同量级或更快；需额外进程启动与 IPC 开销 |
| ⑤ 与现有 PyInstaller 打包兼容 | 满足。`collect_data_files('rapidocr_onnxruntime', include_py_files=True)` 收集运行时与 3 个 ONNX 模型；打包产物 `--ocr-smoke` 冒烟通过（见第 4 节） | 需把 sidecar 可执行文件/动态库按平台打进 `binaries`，并处理签名与子进程权限，存在 macOS 公证与 Windows 杀软误报风险 |

### 结论：推荐方案 A

选择 **方案 A（rapidocr-onnxruntime + onnxruntime，进程内推理）** 作为首期实现：

- 与现有 Python/PySide6 架构零 IPC，接入 `PDFHandler` / `FileListPanel` / MCP 只需一个
  `OCRService` 单例；许可证清晰且已声明于 `NOTICE`；双平台依赖安装与 PyInstaller 打包
  均已验证；性能满足 P50 ≤ 3s 验收。
- 包体增量为唯一超标项（约 +179MB > 150MB 目标），按「OCR 为可选能力」的设计保留
  降级开关（`ocr_enabled` 默认 `false`），并在后续迭代通过以下手段压缩：
  1. 替换为 `opencv-python-headless` 或裁剪 OpenCV 中 OCR 未用到的模块；
  2. 提供「轻量版（无 OCR）」与「OCR 版」双产物，或把模型改为独立可选包；
  3. 若需 PP-OCRv6 小模型，可将本地 ONNX 模型放入 `code/res/ocr_models/` 覆盖内置模型。

### 备选触发条件（切方案 B 或降级）

满足以下任一条件时，评估切换方案 B（Rust `ocr-rs` sidecar）或把 OCR 降级为可选插件：

1. Windows CI 上 onnxruntime / OpenCV 安装失败，或打包产物 `--ocr-smoke` 持续失败；
2. 发布包体积不可接受且裁剪 OpenCV/模型后仍 > 150MB；
3. 项目需要支持 Python 3.14+ 且 onnxruntime 长期无对应 wheel（当前通过
   `python_version < '3.14'` marker 在 3.14 自动跳过 OCR 依赖并降级，不阻塞主程序）；
4. 真实票据样本上字段准确率不达标，需要更强模型而 ONNX 转换成本过高时。

## 2. 离线识别耗时实测（任务 1.2）

最小脚本：`scripts/ocr_smoke.py`（直接调用 `OCRService.recognize_pdf_page` /
`recognize_image`，不经过缓存，标准档长边 1920px，每文件 5 次）。

命令：

```bash
.venv313/bin/python scripts/ocr_smoke.py \
  tests/fixtures/invoices/HbPMdk.pdf tests/fixtures/ocr/vat_common.png \
  --precision standard --runs 5
```

结果：

| 样本 | 类型 | 长边 | 5 次耗时（s） | P50（s） | 输出规模 |
| --- | --- | --- | --- | --- | --- |
| `tests/fixtures/invoices/HbPMdk.pdf` | 无文字层扫描件 PDF | 1920 | 2.375 / 1.789 / 1.767 / 1.798 / 1.809 | **1.798** | 34 行，1920×1280 |
| `tests/fixtures/ocr/vat_common.png` | 合成脱敏增值税普票图片 | 1920 | 1.594 / 1.270 / 1.303 / 1.274 / 1.286 | **1.286** | 18 行，1200×800 |

- 引擎初始化约 1.5–2s（首轮偏高，之后稳定在 1.3–1.8s）；满足 P50 ≤ 3s、P95 ≤ 8s。
- `HbPMdk.pdf` 字段结果：金额 200.00、税额 23.01、日期 2026-07-17、号码
  26337000000673846754、购买方「浙江医药股份有限公司新昌制药厂」、销售方
  「浙江高速石油发展有限公司」、商品类型「汽油」，`_source='ocr'`、`_needs_review=false`。
- `vat_common.png` 字段结果：金额 1060.00、税额 60.00、日期 2026-03-15、号码
  24312000000012345678，买卖方与商品类型均命中，`_needs_review=false`。

## 3. 许可证核对结论（任务 1.3）

- 仓库根 `LICENSE` 为 Apache License 2.0；参考项目 `erma0/fapiao-print` 为 MIT，仅参考其
  `src/ocr.js` 的解析策略并用 Python 重新实现，未复制源码/二进制。
- `rapidocr-onnxruntime` 1.2.3：Apache-2.0；`onnxruntime`：MIT；OpenCV：Apache-2.0/MIT；
  NumPy/Shapely：BSD-3；pyclipper/PyYAML：MIT；Pillow：MIT-CMU。
- 内置模型 `ch_PP-OCRv3_det_infer.onnx`、`ch_PP-OCRv3_rec_infer.onnx`、
  `ch_ppocr_mobile_v2.0_cls_infer.onnx` 来自 PaddleOCR，Apache-2.0；PP-OCRv6 模型同样为
  Apache-2.0，如需使用放入 `code/res/ocr_models/`。
- 结论：全部为宽松许可证，与项目 Apache-2.0 兼容，不阻塞再分发；完整声明已写入
  `NOTICE`。

## 4. PyInstaller 打包验证（任务 1.4）

### 4.1 关键修复

首次打包（`.testtmp/dist_ocr`）产物包含模型，但 `--ocr-smoke` 报
`module 'ch_ppocr_v3_det' has no attribute 'TextDetector'`。原因是 RapidOCR 通过
`importlib.import_module('ch_ppocr_v3_det')` 动态加载子模块，仅 `collect_data_files`
未带 Python 源文件时打包产物缺失这些模块。修正为
`collect_data_files('rapidocr_onnxruntime', include_py_files=True)` 后通过。

### 4.2 产物冒烟

打包命令（macOS，Python 3.13 环境）：

```bash
.venv313/bin/pyinstaller --noconfirm \
  --distpath .testtmp/dist_ocr2 --workpath .testtmp/build_ocr2 invoice_tool.spec
.testtmp/dist_ocr2/票易合.app/Contents/MacOS/票易合 \
  --ocr-smoke tests/fixtures/ocr/vat_common.png
```

结果：退出码 0，耗时约 6.5s（含应用启动与引擎初始化），输出 JSON：

```json
{"amount": 1060.0, "tax_amount": 60.0, "invoice_date": "2026-03-15",
 "invoice_code": "24312000000012345678", "invoice_type_key": "vat_invoice",
 "_source": "ocr", "_needs_review": false}
```

产物内已收集 3 个 ONNX 模型：
`Contents/Resources/rapidocr_onnxruntime/models/ch_PP-OCRv3_det_infer.onnx`（2.3MB）、
`ch_PP-OCRv3_rec_infer.onnx`（10MB）、`ch_ppocr_mobile_v2.0_cls_infer.onnx`（572KB）。

### 4.3 包体增量

- 含 OCR 的 `.app` 总计 **390MB**（`du -sh`）。
- OCR 新增组件实际占用合计 **约 179MB**：OpenCV `cv2` 86.1MB、onnxruntime 65.2MB、
  rapidocr 运行时与 3 个模型 13.1MB、numpy 10.0MB、Shapely 4.1MB、pyclipper 0.35MB、
  PyYAML 0.38MB。据此推算同环境无 OCR 基线约 211MB，增量约 **+179MB**。
- 结论：增量超过 150MB 目标（见第 1 节缓解措施与备选触发条件）。
