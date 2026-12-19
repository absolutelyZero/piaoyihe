# 基线报告：macOS 带 OCR 产物

- 构建环境：Python 3.13（`.venv313`），PyInstaller 6.22.3
- 产物：`/tmp/ocr-dist/票易合`（onedir）与 `/tmp/ocr-dist/票易合.app`
- 统计口径：文件字节合计，**软链按链接本身计数，不重复计算目标文件**；因此与早期把软链目标重复计算得到的 540 MiB 不同。

## 总体积

| 项目 | 字节 | 显示体积 |
|---|---:|---:|
| onedir 文件字节 | 406,240,215 | 387.42 MiB |
| `.app` 文件字节 | 407,817,605 | 388.93 MiB |
| 现有 zip（`withocr_app.zip`） | 173,795,791 | 165.75 MiB |
| 可选 zstd（`withocr_app.tar.zst`） | 137,162,715 | 130.81 MiB |

## onedir `_internal` 主要目录

| 目录/文件 | 体积（MiB） | 占比 |
|---|---:|---:|
| cv2 | 86.07 | 22.2% |
| PySide6 | 81.12 | 20.9% |
| onnxruntime | 65.22 | 16.8% |
| pymupdf | 46.31 | 12.0% |
| res | 18.45 | 4.8% |
| libpython3.13.dylib | 17.41 | 4.5% |
| rapidocr_onnxruntime | 13.12 | 3.4% |
| cryptography | 11.66 | 3.0% |
| PIL | 11.64 | 3.0% |
| numpy | 10.03 | 2.6% |
| pydantic_core | 5.00 | 1.3% |
| shapely | 4.12 | 1.1% |

## OCR 模型

| 模型 | 字节 | 体积（MiB） |
|---|---:|---:|
| ch_PP-OCRv3_det_infer.onnx | 2,432,880 | 2.32 |
| ch_PP-OCRv3_rec_infer.onnx | 10,690,752 | 10.20 |
| ch_ppocr_mobile_v2.0_cls_infer.onnx | 585,532 | 0.56 |

## 软链说明

基线 onedir 内共有 67 个软链，其中 `_internal/libmupdf.dylib` 已是指向 `pymupdf/libmupdf.dylib` 的相对软链；早期统计把软链目标重复计数，导致 540 MiB 的错误基线。当前真实基线为 387.42 MiB。

## 基线 CLI / OCR 冒烟输出

保存于 `/tmp/baseline_cli.txt`：

- `--verify-imports` → `mcp deps ok`
- `--mcp-server --help` → 正常输出帮助
- `--ocr-smoke tests/fixtures/ocr/vat_common.png` →
  `{"amount": 1060.0, "tax_amount": 60.0, "invoice_date": "2026-03-15", "invoice_code": "24312000000012345678", "invoice_type_key": "vat_invoice", "_source": "ocr", "_needs_review": false}`

## 优化后实测（Python 3.13.12 + rapidocr-onnxruntime 1.2.3，保留 QtDBus）

完整执行 `package_macos.sh`（退出码 0）：

| 指标 | 优化前 | 优化后 | 变化 |
|---|---:|---:|---:|
| onedir 文件字节（软链不重复计数） | 387.42 MiB | 309.07 MiB | -78.35 MiB（-20.2%） |
| `.app` 文件字节 | 388.93 MiB | 316.60 MiB | -72.33 MiB（-18.6%） |
| 分发 zip | 165.75 MiB | 149.66 MiB | -16.09 MiB（-9.7%） |

- Qt 裁剪：29 项，预计节省 29.48 MiB（onedir）/ 23.06 MiB（.app）。
- strip：92 个 `.so`/`.dylib` 候选，实测节省 48.88 MiB；主可执行文件未 strip。
- MuPDF：保持相对软链 `libmupdf.dylib -> pymupdf/libmupdf.dylib`。
- 裁剪后 `.app` 断链 0，`codesign --verify --deep --strict` 通过。
- 体积门禁：onedir 309.07 ≤ 330 MiB，zip 149.66 ≤ 155 MiB，通过。

### 关键回归发现

首次裁剪把 `QtDBus` 列入删除清单，导致 `--verify-imports` / `--ocr-smoke` 通过但 GUI 启动报
`Library not loaded: @rpath/QtDBus`（`QtGui.framework` 在 macOS 上直接链接 QtDBus）。
已将 `QtDBus` 移入必需保留清单，并在 `prune_bundle.py` 增加基于 `otool -L` 的
`@rpath/Qt*` 依赖完整性校验，防止再次误删。

### 优化后冒烟结果

- `--verify-imports` → `mcp deps ok`
- `--mcp-server --help` → 与基线输出完全一致
- `--ocr-smoke tests/fixtures/ocr/vat_common.png` → JSON 与基线逐字节一致
- 打包产物 MCP stdio：`tools/list` 返回 9 个 Tool
- zip 解压后：`libmupdf.dylib` 仍为相对软链、`codesign` 通过、`--verify-imports` 与 `--ocr-smoke` 通过
- 回归测试：`test_ocr_extraction.py test_mcp_tools.py test_in_app_print.py test_update_checker.py` 135 passed


## 后续修正：Qt 中文翻译与打印对话框本地化

- 复核打印功能：QtPrintSupport/QtWidgets/QtGui、platforms/styles 插件均保留，`test_in_app_print.py` 全部通过；裁剪未删除打印链路所需文件，打印功能无回归。
- 发现 `.app` 的 `Contents/Resources/PySide6/Qt/translations` 与 `Contents/Frameworks/...` 存在两份真实拷贝，旧裁剪仅处理 Frameworks 路径，Resources 仍残留 6.7 MiB 全语言翻译。
- 修正 `scripts/prune_bundle.py`：两处 translations 均只保留 `qtbase_zh_CN.qm` / `qt_zh_CN.qm`，并断言必需中文翻译存在。
- 打印对话框为 macOS 原生 NSPrintPanel，此前因应用包未声明中文本地化而显示英文；已在 `invoice_tool.spec` 的 Info.plist 增加 `CFBundleDevelopmentRegion=zh_CN` 与 `CFBundleLocalizations=[zh_CN, zh-Hans, en]`，并在 `code/main.py` 启动时加载 Qt 中文翻译。
- 修正后体积：onedir 309.21 MiB、`.app` 310.28 MiB（原 316.60）、zip 147.82 MiB；体积门禁通过，签名校验通过，CLI/OCR/窗口启动正常。
