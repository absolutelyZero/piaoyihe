# Design

## Context

当前打包入口为 `invoice_tool.spec`（macOS，生成 onedir + `.app`）与 `invoice_tool_win.spec`（Windows），由 `package_macos.sh`、`package_win.bat` 和 `.github/workflows/build.yml` 调用。PyInstaller 已开启 `upx=True`、未开启 `strip`；带 OCR 的 macOS 隔离构建真实文件字节约 387.4 MiB（软链不重复计数），其中 PySide6/Qt 约 81.1 MiB、OpenCV 约 86.1 MiB、ONNX Runtime 约 65.2 MiB、PyMuPDF 约 46.3 MiB。现有 `dist/` 是 Python 3.14 的无 OCR 基线，不能作为带 OCR 体积对照。

已实测的低风险收益：

- 裁剪未使用 Qt 框架、翻译与图片格式插件（保留 QtDBus）：约 -29.5 MiB；
- 仅剥离 `.so`/`.dylib` 符号：约 -48.9 MiB；
- `libmupdf.dylib` 已是 PyInstaller 生成的单实体 + 相对软链，去重无额外收益，仅校验与保留；
- 上述组合后 onedir 文件字节实测约 309.2 MiB（387.4 → 309.2，约 -20.2%），`.app` 约 310.3 MiB，现有 zip 实测约 147.8M（165.8 → 147.8，约 -10.8%）；zstd 仅作为可选实验，未纳入默认分发。

## Goals / Non-Goals

**Goals:**

- 在 macOS 上把带 OCR 的打包产物稳定降到约 309 MiB 文件字节（≤ 330 MiB 门禁），并保持现有 zip/dmg 资产格式不变。
- 所有裁剪动作只发生在构建产物层，规则显式、可审计、可关闭、可回滚。
- 不修改 `code/` 源码、依赖版本、OCR 模型、CLI/MCP 接口、配置键和用户可见行为。
- 把体积门禁和功能冒烟纳入打包脚本与 CI，防止后续新增文件把收益吃掉。

**Non-Goals:**

- 不追求把分发 zip 压到现有 1/5；该目标需要自建最小 OpenCV/ONNX Runtime，风险与工程量不属于本变更。
- 不替换 PySide6、OpenCV、ONNX Runtime、PyMuPDF 或 OCR 模型，不改变识别精度与结果。
- 不默认切换分发格式，不默认移除 `cryptography`，不删除字体或做字体子集化。
- 首期不改变 Windows 打包行为；Windows 仅在同等验证通过后按平台清单跟进。

## Decisions

### 1. 用独立裁剪脚本操作构建产物，规则用显式允许清单

新增构建期脚本（例如 `scripts/prune_bundle.py`），接收 `--target <onedir|app>`、`--platform`、`--dry-run`，按白名单删除 Qt 未使用目录/翻译/插件，并对必需项做存在性断言。相比在 spec 里写一堆 `excludes`：

- PyInstaller 的 Qt hook 仍会把 QtQuick/Qml/QtPdf 等框架拷入产物，单靠 spec `excludes` 不可靠；
- 独立脚本可在打包后复核真实产物，便于 dry-run 输出清单和 CI 体积门禁；
- 默认提供 `--no-prune`/环境变量关闭，出问题可直接回滚到旧打包流程。

Qt 允许清单以代码实际 import 与运行时链接关系为准：保留 `QtCore`、`QtGui`、`QtWidgets`、`QtNetwork`、`QtPrintSupport`、`QtSvg`、`QtDBus` 及运行所需 platforms/styles/imageformats（PNG/JPEG/SVG）；删除 `QtQuick`、`QtQml`、`QtQmlModels`、`QtQmlMeta`、`QtQmlWorkerScript`、`QtPdf`、`QtOpenGL`、`QtVirtualKeyboard`、`QtVirtualKeyboardQml`、Qt `translations/` 与未使用的图片格式插件。`QtDBus` 必须保留：实测 macOS 上 `QtGui.framework` 直接链接 `@rpath/QtDBus`，删除后 GUI 启动报 `Library not loaded: @rpath/QtDBus`（`--verify-imports` 与 `--ocr-smoke` 不会加载 QtWidgets，无法暴露该问题）。脚本因此增加 `otool -L` 依赖校验，断言保留的 Qt 框架/插件所有 `@rpath/Qt*` 依赖均存在。任何删除前先检查目标存在，缺失不报错但记录。

### 2. `libmupdf.dylib` 保持 PyInstaller 的单实体 + 相对软链

实测当前 PyInstaller 产物已把 `_internal/libmupdf.dylib` 生成为指向 `pymupdf/libmupdf.dylib` 的相对软链；此前“双副本”是统计软链目标时重复计数。直接删除任一路径都会导致 `ImportError`，因此脚本只校验软链目标存在且可解析；若未来 PyInstaller 版本生成两份实体，则保留 `pymupdf/libmupdf.dylib` 并把顶层路径替换为相对软链。macOS 的 `zip -y`、DMG 和 Finder 均保留软链；打包脚本必须验证解压后仍为软链且 `--verify-imports` 通过。Windows 不假设软链可用，需先确认 DLL 搜索路径，再决定硬链或单副本复制。

### 3. 只 strip 动态库，不 strip 主可执行文件

实测对 `.so`/`.dylib` 执行 `strip -x` 可省约 48.9 MiB；对主可执行文件执行 strip 会破坏 PyInstaller 追加在尾部的 PKG archive，导致 `Could not load PyInstaller's embedded PKG archive`。因此脚本只遍历 `.so`/`.dylib`，显式跳过 `票易合`/`票易合.exe`。strip 只移除调试符号，不改变运行逻辑；代价是崩溃栈符号化能力下降，可通过保留未裁剪构建产物或独立符号文件补偿。

### 4. 修改 `.app` 后必须重新签名

当前 spec `codesign_identity=None`，PyInstaller 使用 ad-hoc 签名。打包后裁剪 `.app` 会破坏原签名，脚本必须执行 `codesign --force --deep --sign -` 并运行 `codesign --verify --deep --strict`；若未来配置 Developer ID 与公证，裁剪必须移到签名之前或使用同一 identity 重签。首期在 `package_macos.sh` 中处理 `.app` 与 onedir，确保 CI 与本地脚本行为一致。

### 5. 体积门禁放在打包脚本与 CI，而不是只看单次构建

以同环境带 OCR 的 macOS 构建为基线设置宽松阈值：onedir 文件字节 ≤ 330 MiB、现有 zip ≤ 155M；脚本记录裁剪前后逐项体积并输出报告。门禁只约束体积不回退，不把具体数值写死在应用代码。Windows 暂不设同等阈值，避免未验证平台误伤。

### 6. 分发压缩与 `cryptography` 保持保守

首期保持 zip/dmg 资产名与格式不变；zstd 仅作为独立可选实验，不改变发布资产。`cryptography` 默认保留，因为 MCP 依赖链存在 PyJWT；只有单独确认本地 stdio/sse 路径不使用 JWT/OAuth 后，才增加显式开关评估移除。

## Risks / Trade-offs

- [Qt 裁剪误删未来或隐式使用的框架] → 以代码 import 与运行时冒烟为准；允许清单集中管理；新增 QML/QtPdf 功能时必须先更新清单。
- [删除 Qt 翻译改变标准对话框语言] → 当前应用未加载 `QTranslator`，标准对话框走系统原生；回归时逐项检查打印/文件对话框与中文文案。
- [PyInstaller 未来版本不再生成 MuPDF 软链] → 脚本检测到双实体时自动改为单实体 + 相对软链；检测到断链时以非零退出并提示回退为双副本。
- [strip 降低崩溃定位能力] → 保留未裁剪产物作为调试符号来源；发布包只 strip 动态库，不 strip 主可执行。
- [修改 `.app` 破坏签名] → 固定执行重签与 `codesign --verify`；未来接入 Developer ID 时把裁剪前移到签名前。
- [Windows 与 macOS 产物结构不同] → 首期只启用 macOS，Windows 复用脚本前先做平台路径与加载验证。
- [体积收益被后续大资源抵消] → CI 体积门禁与裁剪报告随每次打包输出。

## Migration Plan

1. 先加脚本的 dry-run 模式，对当前带 OCR 产物输出“将删除/将保留/预计节省”，人工核对清单。
2. 在 macOS 本地构建启用裁剪，跑 CLI、OCR、MCP 冒烟与 `.app` 重签校验；通过后接入 `package_macos.sh`。
3. 在 CI 的 macOS job 增加裁剪步骤与体积门禁；保留关闭开关，异常时可回滚。
4. Windows 在独立变更或后续阶段按同思路验证后启用；本变更不修改 Windows 默认产物。

## 界面原型影响

本变更只改打包产物，不新增、修改或删除任何界面区块、控件、文案、配色、字体、间距或交互反馈，也不新增/修改 OpenSpec 能力（`skip_specs: true`）。因此 `req/全局界面原型.html` 无需修改，规范矩阵无需新增行；实施任务中保留一次核对，确认原型无差异。

## 决策记录：`cryptography` 默认保留

- **结论**：本变更不裁剪 `cryptography`（含其 Rust 扩展 `_rust.pyd/.so`），默认随包保留。
- **依据**：依赖链中 MCP 相关包引入了 PyJWT，进而依赖 `cryptography`；仅凭静态依赖图无法确认本地 stdio/SSE 路径与未来鉴权扩展完全不使用它，贸然删除属于中高风险改动，不符合本变更“低风险、行为与接口不变”的约束。
- **未来评估条件**：需先单独验证并确认 MCP 本地 stdio/SSE 路径完全不使用 JWT/OAuth（例如运行时导入审计 + 完整 MCP 测试 + 打包产物 `--verify-imports`/`--mcp-server --help` 与全部 9 个 Tool 冒烟），再以独立 OpenSpec 变更加显式开关评估移除，并保留回滚能力。

## Windows 后续验证前置条件

本变更未修改 `invoice_tool_win.spec`、`package_win.bat` 及 Windows CI job，Windows 默认打包行为保持不变。后续若在 Windows 启用同类裁剪，需先满足：

1. 确认 Windows 产物中 PySide6/Qt 目录结构与 macOS 不同（无 `.framework`，DLL 与插件布局需重新盘点），并重新建立 Qt 允许/禁止清单；
2. 确认 `libmupdf.dll`（或对应 DLL）加载路径，Windows 不假设软链可用，需评估单副本复制或硬链方案；
3. 确认 `strip` 等价工具（如 `llvm-strip`）对 PE `.dll` 的可用性与副作用，且不得处理 `票易合.exe` 主程序；
4. 打包后运行 `--verify-imports`、`--ocr-smoke`、MCP 9 个 Tool 冒烟，并实际启动 GUI 验证 Qt 依赖完整（参照本次 QtDBus 教训）；
5. 单独设置 Windows 体积门禁阈值，避免直接套用 macOS 的 330 MiB / 155 MiB。
