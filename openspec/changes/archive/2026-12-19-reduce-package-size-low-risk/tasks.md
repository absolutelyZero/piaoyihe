# Tasks

## 1. 基线与安全护栏

- [x] 1.1 在 Python 3.13 同环境构建一份带 OCR 的 macOS 基线包，记录 onedir 文件字节（软链不重复计数）、zip 体积、各一级目录体积与模型体积；验收：生成基线报告，数值与 387.4 MiB / 166M 基线一致，并说明早期 540 MiB 是软链重复计数
- [x] 1.2 新增构建期脚本 `scripts/prune_bundle.py` 的 dry-run 模式，输出“将删除/将保留/预计节省”清单但不修改产物；验收：对基线产物执行 `--dry-run` 成功，报告列出 Qt 未使用框架、翻译、图片插件、重复 MuPDF 库与可 strip 动态库
- [x] 1.3 为脚本增加关闭开关（如 `--no-prune` 或环境变量）与必需文件断言；验收：关闭开关时产物哈希与未启用脚本的构建一致，缺少必需文件时脚本以非零退出并给出明确原因

## 2. macOS 裁剪实现

- [x] 2.1 按允许清单裁剪 Qt：删除 QtQuick/Qml/QtPdf/QtOpenGL/QtVirtualKeyboard、Qt translations 与未使用图片格式插件，保留 QtCore/QtGui/QtWidgets/QtNetwork/QtPrintSupport/QtSvg/QtDBus（QtGui 依赖 QtDBus）与 PNG/JPEG/SVG；验收：裁剪后脚本断言必需项存在与 Qt 链接依赖完整，产物不再包含被删框架且 `--verify-imports` 通过
- [x] 2.2 校验并保持 `libmupdf.dylib` 的单实体 + 相对软链（当前 PyInstaller 已生成软链，若出现双实体则自动去重）；验收：两个加载路径均可解析，软链目标存在，`--verify-imports` 与 `--ocr-smoke tests/fixtures/ocr/vat_common.png` 通过
- [x] 2.3 仅对 `.so`/`.dylib` 执行 `strip -x`，显式跳过主可执行文件；验收：主可执行文件哈希与大小不变，`--verify-imports`、`--ocr-smoke` 通过，且 `codesign` 校验前记录动态库体积下降
- [x] 2.4 裁剪 `.app` 后执行 ad-hoc 重签并校验；验收：`codesign --verify --deep --strict` 通过，应用可正常启动
- [x] 2.5 将脚本接入 `package_macos.sh`，同时处理 onedir 与 `.app`，保留关闭开关；验收：从脚本完整执行一次打包，产物同时包含 onedir 与 `.app`，脚本退出码为 0
- [x] 2.6 保持 Windows 打包默认行为不变；验收：`invoice_tool_win.spec`、`package_win.bat` 无功能改动，记录 Windows 后续按同清单验证的前置条件

## 3. CI 与体积门禁

- [x] 3.1 在 `.github/workflows/build.yml` 的 macOS job 接入裁剪与体积门禁：onedir 文件字节 ≤ 330 MiB、现有 zip ≤ 155M；验收：CI 输出裁剪报告并在超阈值时失败，未超阈值时通过
- [x] 3.2 将裁剪脚本与体积报告接入本地打包说明，明确 zstd 仅为可选实验、默认发布资产仍为 zip/dmg；验收：按文档执行本地打包可复现同一体积门禁结果

## 4. 功能与接口无回归验证

- [x] 4.1 对比优化前后 CLI/MCP 冒烟输出：`--verify-imports`、`--mcp-server --help`、`--ocr-smoke tests/fixtures/ocr/vat_common.png`；验收：输出与基线一致，OCR 返回字段 JSON 完全一致
- [x] 4.2 运行现有回归测试：`cd tests && python -m pytest test_ocr_extraction.py test_mcp_tools.py test_in_app_print.py test_update_checker.py -q`；验收：全部通过，无新增跳过或失败
- [x] 4.3 进行 GUI 冒烟：启动 `.app`，检查浅色/深色主题、字体/图标/SVG 渲染，导入 PDF/OFD/图片，切换 OCR 开关，执行合并、导出、重命名、打印与更新检查；验收：所有功能可用，关键界面截图与基线无可见差异
- [x] 4.4 验证分发链路：从生成的 zip 解压后确认 `libmupdf.dylib` 仍为软链、应用可启动、签名校验通过、OCR 冒烟通过；验收：解压产物与直接构建产物行为一致
- [x] 4.5 核对界面原型影响：打开 `req/全局界面原型.html` 确认本变更不新增/修改界面区块与规范矩阵（`skip_specs: true`），记录无差异结论；验收：原型打开后界面与矩阵与基线一致
- [x] 4.6 核对原型现有色值/字号/间距仍与 `code/ui/tokens.py` 一致，未引入第二套令牌；验收：差异检查无新增/修改项
- [x] 4.7 记录 `cryptography` 默认保留的结论与未来评估条件（确认 MCP 不使用 JWT/OAuth 后再单独开变更）；验收：变更文档中可查到该决策记录

## Workflow follow-up

- 评审通过后按 apply 流程实施，并在归档前完成上述验证。
- 归档后复核 `openspec/specs/` 与 `req/全局界面原型.html` 无需变更。
