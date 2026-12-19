# Proposal

## Why

票易合接入本地 OCR 后，macOS 带 OCR 的 onedir 产物文件字节约 387.4 MiB（`du` 约 388M；早期 540 MiB 统计把包内软链目标重复计数），其中存在大量未使用 Qt 框架和未剥离符号，显著增加下载、安装与更新成本。可在不改业务源码、界面、CLI、MCP、配置和 OCR 行为的前提下，仅通过打包流水线裁剪与剥离降低体积。

## What Changes

- **仅调整打包/发布流水线**：修改 PyInstaller spec、macOS/Windows 打包脚本与 CI 校验；不修改 `code/` 下任何业务源码、UI、CLI、MCP Tool、`config.json` 键名、依赖版本或 OCR 模型/算法。
- 打包后按**显式允许清单**裁剪未使用的 Qt 组件：移除 QtQuick/Qml/QtPdf/QtOpenGL/QtVirtualKeyboard 等框架、Qt 翻译文件，以及未使用的图片格式插件；保留应用实际使用的 QtCore/QtGui/QtWidgets/QtNetwork/QtPrintSupport/QtSvg/QtDBus（QtGui 在 macOS 上链接 QtDBus）与 PNG/JPEG/SVG 支持。
- 保持 PyInstaller 已生成的 `libmupdf.dylib` 相对软链（当前产物已是单实体 + 软链，无额外去重收益）；脚本校验软链有效性，若未来出现双实体则改为单实体 + 相对软链。
- 打包后仅对 `.so`/`.dylib` 执行 `strip -x`，**不剥离主可执行文件**，避免破坏 PyInstaller 尾部 PKG archive。
- 分发压缩作为可选优化：保持现有 zip/dmg 资产与格式不变，另行评估 zstd 高压缩包；不把格式切换作为本变更的默认行为。
- 保留 `cryptography` 为默认项；仅当验证确认 MCP 本地 stdio/sse 不依赖 JWT/OAuth 后，才作为独立开关评估移除，避免影响未来鉴权路径。
- 不采用自建最小 OpenCV / 最小 ONNX Runtime 等高改造方案；这些不满足“低风险”约束。

## Capabilities

本变更是纯构建/打包工具变更，不改变任何系统行为或对外接口，因此不新增、不修改 OpenSpec 能力，`.openspec.yaml` 设置 `skip_specs: true`。不涉及界面与可观察交互，无需修改 `req/全局界面原型.html` 的界面区块或规范矩阵；实施时在任务中保留原型影响核对项。

### New Capabilities

无。

### Modified Capabilities

无。

## Impact

- 打包配置：`invoice_tool.spec`、`invoice_tool_win.spec`、`package_macos.sh`、`package_win.bat`、`.github/workflows/build.yml`。
- 新增构建期脚本：打包后裁剪/去重/剥离与体积门禁脚本（仅操作构建产物，不进入应用运行时）。
- 产物：macOS 带 OCR onedir 文件字节由约 387.4 MiB 降至约 309.2 MiB（约 -20%）；`.app` 约 310.3 MiB；现有 zip 由约 166M 降至约 147.8M（约 -11%）；zstd 仅作为可选实验，不纳入默认分发。Windows 需按同等清单单独验证后启用。
- 兼容性：应用功能、界面、CLI 参数、MCP 9 个 Tool、`config.json`、OCR 输出与离线能力均保持不变。
