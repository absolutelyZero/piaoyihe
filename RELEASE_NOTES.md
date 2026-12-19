中文：v0.3.0 正式版

本次正式版同时提供 macOS Apple Silicon（arm64）、macOS Intel（x64）与 Windows 安装包。

新增：
- 单张发票旋转：在台账行右键可顺时针 90°、逆时针 90°、旋转 180° 或恢复原方向；行内角标与悬浮预览同步更新，合并与打印按该方向输出，不修改源文件、不写入配置。
- 应用内打印：输出提交条新增与「合并 PDF」并列的主按钮「打印」，无需填写输出路径或打开外部程序；后台准备本次打印专用临时 PDF 并弹出系统打印对话框，支持打印机、份数、单双面、颜色与页码范围，自动预填上次成功使用的设置，按份数逐份输出并在打印机能力不足时降级提示；「合并后打开」与「合并后打印」可同时勾选、互不替代。
- 本地 OCR 回退（RapidOCR + ONNX Runtime，离线运行）：文字层优先，仅图片票据（.png/.jpg/.jpeg）与无可用文字层的扫描件 PDF 在启用后回退本地 OCR；文件先入列并显示「OCR 识别中」，后台异步识别完成后回填字段并标记「OCR」或「需核对」，低置信度或金额互证冲突的字段不静默填入；识别失败或缺少依赖/模型时降级为空字段，不影响合并与打印，也不阻断其他文件加载。随包默认配置启用 OCR，可通过配置文件 ocr_enabled=false 或环境变量 INVOICE_TOOL_OCR_ENABLED=0 关闭。

变更：
- 打包版配置改为保存在用户可写目录：macOS 为 ~/Library/Application Support/票易合/config.json，Windows 为 %APPDATA%\票易合\config.json，首次启动从随包默认配置生成；仍可用 INVOICE_TOOL_CONFIG_PATH 指定路径。
- macOS 打包流程新增低风险体积优化与门禁：裁剪未使用的 Qt 组件、仅保留中文 Qt 翻译、校验 MuPDF 单实体软链、strip 动态库并重签应用；onedir ≤ 330 MiB、zip ≤ 155 MiB 超限即构建失败，实测 zip 约 148 MiB（较未优化预览版缩减约 24%）。
- 新增应用内打印与 OCR 回退规范文档，补充 OCR 配置、环境变量、离线隐私与打包说明；macOS Intel（x64）安装包恢复发布。

修复：
- 修复打包版（.app 与 Windows 安装包）读不到随包配置导致 OCR 开关不生效的问题；同时避免向已签名的应用包内写入配置。
- 修复 macOS 打印、打开、保存等原生对话框显示英文的问题（声明中文本地化并加载 Qt 中文翻译）。
- 修复 Windows 无控制台打包版执行 OCR 冒烟校验时因缺少标准输出而失败的问题。
- 修复 Windows 打包版未携带默认配置文件、首次启动未初始化用户配置的问题。
- 加固打包裁剪流程：保留 QtDBus 等运行依赖并增加动态库依赖完整性校验，避免裁剪后应用无法启动。

English: v0.3.0 stable release

This stable release ships macOS Apple Silicon (arm64), macOS Intel (x64), and Windows packages.

What's new:
- Per-invoice rotation: right-click a ledger row to rotate only that invoice 90° clockwise, 90° counter-clockwise, 180°, or reset. The row badge and hover preview follow the angle, and merge/print output respects it without modifying source files or writing to config.
- In-app printing: the output bar now has a primary "Print" button next to "Merge PDF". No output path or external program is required; the app prepares a temporary PDF in the background and opens the system print dialog with printer, copies, duplex, color, and page-range options, pre-filling the last successful settings, repeating copies per the selected count, and falling back with a notice when a printer lacks a capability. "Open after merge" and "Print after merge" can both be enabled and are independent.
- Local OCR fallback (RapidOCR + ONNX Runtime, fully offline): text layer first. Only image invoices (.png/.jpg/.jpeg) and scanned PDFs without a usable text layer fall back to local OCR when enabled. Files are added to the ledger immediately with an "OCR in progress" marker and recognized asynchronously in the background; fields are backfilled and marked "OCR" or "Needs review". Low-confidence fields or amounts failing cross-validation are not silently filled. Recognition failures or missing runtime/models degrade to empty fields without blocking merge, print, or other files. OCR is enabled by the bundled default config and can be turned off via ocr_enabled=false or INVOICE_TOOL_OCR_ENABLED=0.

Changes:
- Packaged apps now store config in a user-writable location: ~/Library/Application Support/票易合/config.json on macOS and %APPDATA%\票易合\config.json on Windows, seeded from the bundled default on first launch; INVOICE_TOOL_CONFIG_PATH is still supported.
- The macOS packaging pipeline adds low-risk size optimization and gates: unused Qt components are pruned, only Chinese Qt translations are kept, MuPDF is kept as a single real file with a relative symlink, dylibs are stripped, and the app is re-signed. Builds fail if onedir exceeds 330 MiB or zip exceeds 155 MiB; the measured zip is about 148 MiB (about 24% smaller than the unoptimized preview build).
- Added specifications for in-app printing and OCR fallback, plus documentation for OCR configuration, environment variables, offline privacy, and packaging. macOS Intel (x64) packages are available again.

Fixes:
- Fixed packaged builds (.app and Windows) failing to read the bundled config, which left the OCR switch ineffective; config is no longer written into the signed app bundle.
- Fixed macOS native print/open/save dialogs appearing in English (declared Chinese localization and loaded Qt Chinese translations).
- Fixed Windows console-less builds failing the OCR smoke check due to missing stdout.
- Fixed Windows packages missing the bundled default config, so first launch now initializes user config consistently.
- Hardened bundle pruning by keeping runtime dependencies such as QtDBus and validating dynamic library linkage, preventing startup failures after pruning.
