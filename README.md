# 票易合 - 发票PDF合并排版工具

#### 介绍
票易合是一款基于 Python + PySide6 开发的跨平台桌面应用程序(支持Windows和MacOS)，专门用于将多张发票 PDF 文件合并排版成指定格式。软件支持多种布局方式，可满足不同场景下的发票合并需求。

![界面预览](req/界面.png)

> **全局界面原型**：[`req/全局界面原型.html`](req/全局界面原型.html) —— 单文件、离线可开、支持浅色/深色切换，覆盖主工作台、票据台账、排版与输出、状态与反馈、批量重命名、辅助弹窗与「规范矩阵」。**每次新增或修改 OpenSpec 能力时必须同步更新该原型**（契约见 [`AGENTS.md`](AGENTS.md) 与 `openspec/config.yaml` 的 `context`/`rules`）。
>
> v2 UI 完整设计稿见 [`req/ui/`](req/ui/)：[设计说明与设计系统](req/ui/00-设计说明与设计系统.png)、[主工作台](req/ui/01-主工作台-完整界面.png)、[批量重命名规则](req/ui/02-批量重命名规则.png)、[状态与辅助界面](req/ui/03-状态与辅助界面.png)、[深色模式](req/ui/04-深色模式.png)。

#### 界面设计（v2）

- **页面结构**：〔左：票据台账 60% ｜ 右：合并预览 + 排版参数 40%〕→ 输出提交条 → 状态栏，三段式固定布局；输出提交条右端的「合并 PDF」与「打印」为并列主按钮，其余区域至多一个主按钮。全局状态与入口（就绪/运行状态、处理模式、布局摘要、文件数量、配置保存状态、使用帮助、版本号）全部集中在底部状态栏，版本号即「检查更新」入口；拖放入口说明由台账空态投放带承担。
- **财务一致性**：台账 9 列（发票号码、文件名、金额、税额、开票日期、路径、修改日期、大小）一列不减；金额等宽右对齐；重复发票用琥珀状态标记 + 计数，导出 Excel 仍黄色高亮。
- **视觉系统**：单一主色 `#1A56A8` + 中性灰蓝基底，中文 Noto Sans SC、数字 Inter（启用 `tnum` 等宽数字），四级按钮与统一间距刻度；浅色/深色两套令牌集中在 `code/ui/tokens.py`，由 `code/ui/shell.py` 装配、`code/ui/components.py` 提供可复用组件。设计稿同款可变字体 `Inter-VF.ttf` / `NotoSansSC-VF.ttf`（SIL OFL 1.1）随程序打包并在启动时注册，不依赖系统是否安装、不联网加载。
- **状态可审计**：加载进度、预览空态、告警、成功/失败回执，以及使用帮助、检查更新、变量说明弹窗共用同一套组件。
- **功能零删减**：改造只重排信息架构与视觉系统，业务算法、MCP Tools、CLI 参数与 `config.json` 键名保持不变；51 项功能基线见设计说明页的保留矩阵。

#### 软件架构
- **前端框架**: PySide6 (Qt 跨平台 GUI 框架)
- **PDF 处理**: PyMuPDF (fitz)
- **编程语言**: Python 3
- **打包工具**: PyInstaller
- **MCP 协议**: 官方 `mcp` Python SDK + FastMCP

#### 功能特性
- 支持拖拽导入 PDF 文件，亦可点击"添加"按钮选择文件
- **布局自定义**：可以从1x1到10x10的范围内自由选择排版布局
- **双模式处理**：普通模式（保留PDF矢量信息和发票监制章）、图像模式（高精度图片转换）
- **打印顺序**：支持按列表顺序、开票日期、开票金额三种方式排序打印
- **实时预览**：添加文件后自动生成合并预览图，支持滚轮缩放查看
- 文件列表显示：文件名、金额、开票日期、路径、修改日期、大小
- **文件管理**：支持上移/下移调整顺序、右键菜单（打开文件、在文件夹中显示）
- **列宽可调**：台账列宽可拖动表头分隔线调整，调整结果自动记住并在下次启动还原；右键表头可「恢复默认列宽」
- **单张旋转**：台账行右键可「顺时针 90°/逆时针 90°/180°/恢复原方向」，只影响该张发票的预览、合并与打印，不改源文件、不写配置
- 支持删除选中、删除全部操作
- **批量重命名**：支持根据发票字段（发票类型、发票号码、商品类型、开票日期、买方名字、销方名字、金额）自定义规则批量重命名文件
- **应用内打印**：点击输出条右端的「打印」即可按当前排版在后台准备并弹出系统打印对话框，确认后由应用直接驱动打印机；无需先填写输出路径或打开外部程序，并记住上次使用的打印机、份数、双面与颜色
- **本地 OCR 回退（可选）**：文字层优先——文字型 PDF / OFD 提取结果与性能保持不变；仅图片票据（`.png`/`.jpg`/`.jpeg`）与无文字层扫描件 PDF 才在启用后调用本地 OCR（RapidOCR + ONNX Runtime）识别金额、税额、开票日期、发票号码、买卖方与票种。识别全程离线、不上传票据；金额做含税=不含税+税额与中文大写互证，冲突或低置信度字段不静默填入并标记「需核对」；缺依赖/缺模型时自动降级为空字段，不影响合并打印。OCR 为可选能力，默认关闭（详见下方「OCR 回退能力」）
- **重复发票检查** ：合并前检查是否有重复发票，避免重复打印
- **导出列表**：支持导出当前文件列表为Excel文件，方便后续处理
- **一式两份**：支持合并后打印一式两份发票，方便抵扣和存档
- **Win7兼容** ：搭配VxKex Next可在Win7下正常使用


#### 安装教程

1. 安装 Python 3 环境（推荐 Python 3.13；本地 OCR 依赖 `onnxruntime` 当前不提供 Python 3.14 官方 wheel，Python 3.14 下会自动跳过 OCR 并降级为既有行为）
2. 安装依赖包：
   ```bash
   pip install -r requirements.txt
   ```
   （仅需基础功能时也可 `pip install PySide6 PyMuPDF pyinstaller`；OCR 依赖为 `rapidocr-onnxruntime` 与 `onnxruntime`，随 `requirements.txt` 在 Python < 3.14 时自动安装）
3. 克隆项目后运行：
   ```bash
   python code/main.py
   ```

#### 使用说明

1. **添加文件**：将 PDF 发票文件拖入窗口，或点击"添加"按钮
2. **纠正方向**：某张发票方向不对时，在该行右键 →「旋转」，可顺时针 90°、逆时针 90°、旋转 180° 或恢复原方向；行内角标与悬浮预览会同步显示，合并与打印按该方向输出
3. **选择布局**：根据需要选择合适的排版布局
4. **批量重命名**：点击"重命名"按钮，配置规则后批量重命名文件
   - 支持字段：发票类型、商品类型、开票日期、买方名字、销方名字、金额
   - 示例规则：`{买方名字}-{开票日期}-{商品类型}`
5. **查看统计**：右侧面板显示文件数量和金额统计
6. **合并文件**：点击"合并PDF"按钮生成合并后的 PDF
7. **打印输出**：点击输出条中的「打印」按钮，或在输出选项勾选「合并后打印」，应用内会弹出系统打印对话框，确认后直接打印；无需先打开合并文件或填写输出路径。勾选「合并后打开」只打开合并输出文件，「合并后打开」与「合并后打印」互不替代、可同时勾选

#### OCR 回退能力（图片 / 扫描件 PDF）

- **触发策略**：文字层优先。文字型 PDF 与 OFD 仍走既有提取路径，不调用 OCR；仅图片文件与无可用文字层的扫描件 PDF 在启用后回退到本地 OCR。
- **开关与配置**（`code/config.json`，旧配置缺少这些键时按默认值处理）：
  - **配置文件位置**：源码态读写 `code/config.json`；打包产物首次启动会把随包的 `code/config.json` 复制到用户可写目录（macOS：`~/Library/Application Support/票易合/config.json`，Windows：`%APPDATA%\票易合\config.json`，Linux：`$XDG_CONFIG_HOME/票易合/config.json` 或 `~/.config/票易合/config.json`），之后统一读写该文件；可用环境变量 `INVOICE_TOOL_CONFIG_PATH` 指定其他路径。这样打包应用也能正确读取 `ocr_enabled` 等开关，且不会改写 `.app` 包内已签名资源。
  - `ocr_enabled`：是否启用 OCR 回退，默认 `false`（关闭时行为与改造前一致）
  - `ocr_precision`：识别精度档位 `fast`（长边 1280）/ `standard`（1920，默认）/ `precise`（2800）
  - `ocr_min_confidence`：词块最低置信度，默认 `0.3`；关键字段额外要求置信度，低于阈值留空并标记「需核对」
- **环境变量覆盖**（适合 MCP / CLI / CI 冒烟）：
  - `INVOICE_TOOL_OCR_ENABLED=1` 临时开启 OCR（`0` 关闭，覆盖配置文件）
  - `INVOICE_TOOL_OCR_PRECISION=standard` 覆盖精度档位
  - `INVOICE_TOOL_OCR_MODEL_DIR=/path/to/models` 指定自定义模型目录
- **自定义模型**：把 `det` / `rec` / `cls` 三个 ONNX 模型放入 `code/res/ocr_models/`（如 `det.onnx`、`rec.onnx`、`cls.onnx`），应用优先加载该目录；否则使用 `rapidocr-onnxruntime` 随包内置的 PP-OCRv3 ONNX 模型。
- **离线与隐私**：识别在本机完成，不发起任何网络请求，不上传票据图像或识别文本；模型随应用分发或从本地目录加载。
- **降级语义**：OCR 依赖或模型缺失、识别失败、识别不到字段时返回空字段，文件仍可加入台账、参与合并与打印，不阻断其他文件；OCR 结果附带 `_source='ocr'`、`_confidence`、`_needs_review` 标记，不破坏既有字段键名与 MCP 返回结构。
- **体积说明**：随包收集 OCR 运行时与模型后，单平台安装包体积增量约 170–180MB（主要来自 onnxruntime 与 OpenCV），打包产物包含 `rapidocr_onnxruntime/models/*.onnx`。
- **验证命令**：
  ```bash
  # 源码态冒烟识别（输出字段与单页耗时）
  python scripts/ocr_smoke.py tests/fixtures/ocr/vat_common.png
  # 打包产物冒烟识别（macOS 示例）
  dist/票易合.app/Contents/MacOS/票易合 --ocr-smoke tests/fixtures/ocr/vat_common.png
  # OCR 单元测试
  cd tests && python -m pytest test_ocr_extraction.py -q
  ```
- **许可证**：OCR 运行时与模型均为宽松许可证（Apache-2.0 / MIT / BSD），详见仓库根目录 [`NOTICE`](NOTICE)。

#### MCP Server 使用

票易合已内置 MCP Server，支持 Claude Desktop、Cursor、Cherry Studio 等 AI 客户端通过标准 MCP 协议调用核心能力。

##### 启动方式

```bash
# stdio 独立模式（推荐用于 Claude Desktop）
python -m code.mcp_server

# SSE 独立模式
python -m code.mcp_server --transport sse --host 127.0.0.1 --port 8766

# GUI 共存模式
python code/main.py --mcp-server --transport sse --host 127.0.0.1 --port 8766
```

##### 命令行参数

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--transport` | 传输方式，`stdio` 或 `sse` | `stdio` |
| `--host` | SSE 模式监听地址 | `127.0.0.1` |
| `--port` | SSE 模式监听端口 | `8765` |
| `--cors-origins` | SSE 模式允许的 CORS 来源列表 | `*` |

##### 环境变量

| 变量名 | 说明 | 默认值 |
|---|---|---|
| `PYYH_LOG_LEVEL` | MCP Server 日志级别（DEBUG/INFO/WARNING/ERROR） | `INFO` |
| `INVOICE_TOOL_OCR_ENABLED` | 是否启用本地 OCR 回退（`1`/`0`，覆盖 `config.json`） | 跟随配置（默认关闭） |
| `INVOICE_TOOL_OCR_PRECISION` | OCR 精度档位（`fast`/`standard`/`precise`） | 跟随配置（`standard`） |
| `INVOICE_TOOL_OCR_MODEL_DIR` | 自定义 OCR 模型目录 | `code/res/ocr_models`（存在时） |

##### Claude Desktop 配置示例（stdio）

```json
{
  "mcpServers": {
    "piaoyihe": {
      "command": "python",
      "args": ["-m", "code.mcp_server"],
      "cwd": "D:\\minipro\\piaoyihe\\piaoyihe"
    }
  }
}
```

##### Cursor / Cherry Studio 配置示例（SSE）

若使用 SSE 模式，在支持 SSE 的客户端中填写：

```
http://127.0.0.1:8766/sse
```

启动命令：

```bash
python -m code.mcp_server --transport sse --host 127.0.0.1 --port 8766
```

##### 可用 Tools

| Tool 名称 | 功能 |
|-----------|------|
| `merge_invoices` | 合并多个 PDF 发票为指定布局 |
| `extract_invoice_info` | 提取单张发票全部字段 |
| `batch_extract_invoice_info` | 批量提取多张发票字段 |
| `batch_rename_invoices` | 按规则批量重命名文件（支持 `dry_run` 预览） |
| `export_invoice_list` | 将构造好的发票信息列表导出为 Excel |
| `export_invoice_list_from_paths` | 按 PDF 路径列表直接导出 Excel |
| `get_supported_layouts` | 获取支持的布局配置 |
| `get_supported_fields` | 获取重命名可用字段 |
| `get_server_info` | 获取服务名称、版本和 Tools 列表 |

##### 返回结构说明

所有 Tool 统一返回 JSON 对象，至少包含 `success` 和 `message` 字段：

```json
{
  "success": true,
  "message": "操作成功提示"
}
```

常见附加字段：

- `merge_invoices`：`output_path`（合并后的文件路径）
- `extract_invoice_info`：`info`（发票字段字典）
- `batch_extract_invoice_info`：`results`（结果列表）
- `batch_rename_invoices`：`renamed_count`、`failed_count`、`unrecognized_files`、`renamed_map`、`dry_run`
- `export_invoice_list` / `export_invoice_list_from_paths`：`output_path`
- `get_supported_layouts`：`layouts`
- `get_supported_fields`：`fields`
- `get_server_info`：`name`、`version`、`tools`

##### 常见错误与排查

| 现象 | 原因 | 解决 |
|---|---|---|
| `文件不存在: xxx` | 传入的 PDF 路径错误或文件已被移动 | 检查路径是否为绝对路径或相对当前工作目录的正确路径 |
| `仅支持 PDF 文件: xxx` | 文件后缀不是 `.pdf` | 确认传入文件为 PDF 格式 |
| `无法创建输出目录: xxx` | 输出目录父目录不存在或无写入权限 | 选择可写目录，或先手动创建父目录 |
| `无法识别该发票类型` | PDF 为图片格式或暂不支持的发票版式 | 尝试使用图像模式合并，或检查 PDF 是否可正常打开 |
| SSE 端口被占用 | 上次服务未完全退出 | 更换 `--port` 或结束占用该端口的进程 |

#### 打包发布

- Windows 打包：`package_win.bat`（默认行为不变，暂未启用体积裁剪）
- macOS 打包：`package_macos.sh`（需在含 OCR 依赖的 Python 3.13 虚拟环境 `.venv313` 中执行）

macOS 打包流程会自动执行低风险体积优化与门禁：

1. `scripts/patch_spec.py invoice_tool.spec` 修正 spec 路径后执行 PyInstaller；
2. `scripts/prune_bundle.py` 对 `dist/票易合`（onedir）与 `dist/票易合.app` 同时裁剪：
   - 删除未使用的 Qt 组件（QtQuick/Qml/QtPdf/QtOpenGL/QtVirtualKeyboard 与未使用图片格式插件），Qt 翻译仅保留中文（`qtbase_zh_CN.qm`、`qt_zh_CN.qm`），保留 QtCore/QtGui/QtWidgets/QtNetwork/QtPrintSupport/QtSvg/QtDBus（macOS 上 QtGui 依赖 QtDBus）及 JPEG/SVG/PNG；
   - 校验 `libmupdf.dylib` 保持单实体 + 相对软链（若出现重复实体则去重）；
   - 仅对 `.so`/`.dylib` 执行 `strip -x`，跳过主可执行文件；
   - 清理裁剪产生的断链并 ad-hoc 重签 `.app`，随后 `codesign --verify --deep --strict` 校验；
   - 输出 `dist/prune-report.json`。设置 `PRUNE_BUNDLE_DISABLED=1` 可关闭裁剪并回滚到旧产物；
3. 生成 DMG 与 zip（`zip -ry` 保留软链）；
4. 校验 `--mcp-server --help`、`--verify-imports`、`--ocr-smoke tests/fixtures/ocr/vat_common.png`；
5. `scripts/check_bundle_size.py` 体积门禁：onedir 文件字节（软链不重复计数）≤ 330 MiB、zip ≤ 155 MiB，输出 `dist/size-gate-report.json`，超限则打包失败。设置 `PRUNE_BUNDLE_DISABLED=1` 时跳过门禁。

补充说明：

- 默认发布资产仍为 zip 与 dmg；zstd 压缩仅作为后续可选实验，不改变当前分发方式。
- 体积统计以 `lstat` 为准（软链不跟随、不重复计数），不要用 `du` 跟随软链的数值做对比。
- CI 的 macOS job 已接入同一裁剪脚本与体积门禁，并将 `prune-report.json` / `size-gate-report.json` 作为独立 artifact 上传（不进入 Release 资产）。
- `cryptography` 依赖默认保留：MCP 当前未使用 JWT/OAuth，但移除需单独变更评估与验证。

#### 版本发布

发布新版本时，客户端从 GitHub Release 的稳定地址检查更新，因此版本清单必须随 Release 一起发布：

1. 修改 `code/version.json` 的 `version` 字段，使其与新标签一致（例如标签 `v0.1.17` 对应版本号 `0.1.17`）。
2. 推送 `v*` 标签，CI 会自动构建安装包、生成 `version.json` 并上传到同一个 Release。
3. CI 会校验清单版本号与标签一致，不一致时发布失败，避免用户收到指向不存在版本的更新提示。

检查地址：`https://github.com/absolutelyZero/piaoyihe/releases/latest/download/version.json`

客户端行为：应用启动后主界面立即显示，版本检查在后台异步进行 —— 发现新版本时状态栏右端的版本号会变成「存在新版本」，不弹出任何窗口；点击该文字才打开检查更新弹窗，弹窗里给出最新版本号、Release 地址与公众号二维码。无法访问 GitHub 的用户可扫码获取更新方式。

#### 联系我们

如果有问题，欢迎关注公众号并私信

![公众号二维码](code/res/qrcode.jpg)


#### 参与贡献

1. Fork 本仓库
2. 新建 Feat_xxx 分支
3. 提交代码
4. 新建 Pull Request
