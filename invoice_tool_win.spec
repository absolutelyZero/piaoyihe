# -*- mode: python ; coding: utf-8 -*-
"""
票易合 - Windows 打包配置
优化版本：剔除未使用的依赖包，减小打包体积
"""

import os
import sys

from PyInstaller.utils.hooks import collect_data_files

# ofd2pdf 内置的 ofd-cli 可执行文件（OFD 渲染依赖）
try:
    import ofd2pdf  # noqa: F401
    ofd2pdf_datas = collect_data_files('ofd2pdf')
    ofd2pdf_hiddenimports = ['ofd2pdf', 'ofd2pdf.ofd_cli', 'ofd2pdf.converter']
except Exception:
    ofd2pdf_datas = []
    ofd2pdf_hiddenimports = []

# 本地 OCR 运行时（可选）：rapidocr-onnxruntime 及其内置 ONNX 模型
try:
    import rapidocr_onnxruntime  # noqa: F401
    ocr_datas = collect_data_files('rapidocr_onnxruntime', include_py_files=True)
    ocr_hiddenimports = [
        'rapidocr_onnxruntime',
        'rapidocr_onnxruntime.rapid_ocr_api',
        'rapidocr_onnxruntime.utils',
        'onnxruntime',
        'cv2',
        'numpy',
        'shapely',
        'pyclipper',
        'yaml',
        'six',
    ]
except Exception:
    ocr_datas = []
    ocr_hiddenimports = []

# 自定义 OCR 模型目录（可选）：code\res\ocr_models 下存在 onnx 模型时随包收集
_ocr_model_dir = os.path.join(os.getcwd(), 'code', 'res', 'ocr_models')
if os.path.isdir(_ocr_model_dir):
    for _name in sorted(os.listdir(_ocr_model_dir)):
        _path = os.path.join(_ocr_model_dir, _name)
        if os.path.isfile(_path):
            ocr_datas.append((_path, os.path.join('res', 'ocr_models')))

block_cipher = None

# 分析项目依赖
a = Analysis(
    ['code\\main.py'],
    # pathex 由 scripts/patch_spec.py 在打包前写入当前仓库的绝对路径
    # （ui/core 是 code/ 下的顶层包，缺少 code 目录会打出 No module named 'ui'）
    pathex=[r'D:\minipro\piaoyihe\piaoyihe', r'D:\minipro\piaoyihe\piaoyihe\code'],
    binaries=[],
    datas=[
        ('code\\res\\logo3.png', 'res'),
        ('code\\res\\logo3.ico', 'res'),
        ('code\\res\\qrcode.jpg', 'res'),
        # 设计稿同款字体（SIL OFL 1.1）：随程序分发，QSS / 财务列不再依赖系统字体
        ('code\\res\\fonts\\Inter-VF.ttf', 'res\\fonts'),
        ('code\\res\\fonts\\NotoSansSC-VF.ttf', 'res\\fonts'),
        ('code\\res\\fonts\\OFL-1.1.txt', 'res\\fonts'),
        # 图标整目录打包：代码按文件名引用，避免新增图标漏打包
        ('code\\res\\icons', 'res\\icons'),
        # 赞赏作者收款码整目录打包
        ('code\\res\\qrcode', 'res\\qrcode'),
        ('code\\version.json', 'code'),
        ('code\\config.json', 'code'),
        *ofd2pdf_datas,
        *ocr_datas,
    ],
    # 隐藏导入：包含实际使用的模块及其依赖
    hiddenimports=[
        'fitz',                    # PyMuPDF - PDF处理核心
        'PIL.Image',               # Pillow - 图像处理（用于PDF旋转）
        'PIL.PngImagePlugin',      # PNG图像支持
        'PIL.JpegImagePlugin',     # JPEG图像支持
        'PIL.BmpImagePlugin',      # BMP图像支持
        'PIL.GifImagePlugin',      # GIF图像支持
        'shiboken6',               # PySide6底层绑定库
        'shiboken6.Shiboken',      # Shiboken核心
        'PySide6.QtCore',          # Qt核心模块
        'PySide6.QtGui',           # Qt GUI模块
        'PySide6.QtWidgets',       # Qt控件模块
        'PySide6.QtNetwork',       # Qt网络模块（用于更新检查）
        'PySide6.QtPrintSupport',   # 应用内系统打印对话框与打印机输出

        # MCP Server 相关模块（显式列出，避免 collect_submodules 静默失败）
        'mcp',
        'mcp.server.fastmcp',
        'mcp.server.sse',
        'mcp.server.stdio',
        'mcp_server',
        'mcp_server.config',
        'mcp_server.server',
        'mcp_server.tools',
        'mcp_server.__main__',
        'core',
        'core.pdf_handler',
        'core.update_checker',
        'core.invoice_extractors',
        'core.invoice_extractors.base',
        'core.invoice_extractors.factory',
        'core.invoice_extractors.common_invoice',
        'core.invoice_extractors.train_ticket',
        'core.invoice_extractors.flight_ticket',
        'core.invoice_extractors.vehicle_invoice',
        'core.invoice_extractors.taxi_invoice',
        'core.invoice_extractors.fixed_amount_invoice',
        'core.invoice_extractors.toll_invoice',
        'core.invoice_service',
        'core.ofd_converter',
        'core.ocr_service',
        'core.ocr_field_parser',
        'core.app_paths',

        # OFD 渲染依赖（ofd2pdf 及其内置 ofd-cli），仅平台可用时打包
        *ofd2pdf_hiddenimports,

        # 本地 OCR 运行时（可选），仅安装时打包
        *ocr_hiddenimports,

        # GUI 界面模块（namespace 包无法被自动收集，必须显式列出）
        'ui',
        'ui.main_frame',
        'ui.file_list',
        'ui.rename_dialog',
        'ui.merge_worker',
        'ui.print_flow',
        'ui.file_load_worker',
        'ui.theme',

        # SSE 传输依赖
        'uvicorn',
        'uvicorn.protocols.http',
        'uvicorn.protocols.http.auto',
        'uvicorn.lifespan.on',
        'click',                  # uvicorn CLI 依赖
        'starlette',
        'starlette.middleware.cors',
        'anyio',

        # MCP 底层 HTTP 依赖
        'httpx',
        'httpx._transports.default',
        'httpx_sse',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # 排除未使用的依赖包（谨慎排除，避免排除标准库和必要模块）
    excludes=[
        # GUI框架（未使用）
        'tkinter',
        'matplotlib',
        'wx',
        'wxPython',
        'PyQt5',
        'PyQt6',
        'PyQt4',

        # 数据库（未使用）
        'sqlalchemy',
        'pymongo',
        'psycopg2',
        'mysql',

        # 科学计算（未使用）
        # numpy 为 OCR 运行时依赖，不能排除
        'scipy',
        'pandas',
        'sklearn',
        'scikit-learn',

        # 网络请求（项目使用标准库urllib）
        'requests',
        'urllib3',
        # 'certifi',  # httpx 依赖，保留
        'chardet',
        # 'idna',     # httpx 依赖，保留
        'charset_normalizer',

        # Web框架（未使用）
        'flask',
        'django',
        'tornado',
        'fastapi',

        # 测试相关（未使用）
        'pytest',

        # 开发工具（未使用）
        'setuptools',
        'pkg_resources',
        'distutils',
        'pip',
        'wheel',

        # 其他未使用的库
        'jinja2',
        'markupsafe',
        'werkzeug',
        'itsdangerous',
        'blinker',
        'colorama',
        'pygments',
        'docutils',
        'sphinx',

        # Pillow中未使用的图像格式插件
        'PIL.ImageQt',
        'PIL.PdfImagePlugin',
        'PIL.TiffImagePlugin',
        'PIL.WebPImagePlugin',
        'PIL.Jpeg2KImagePlugin',
        'PIL.MpegImagePlugin',
        'PIL.FpxImagePlugin',
        'PIL.FliImagePlugin',
        'PIL.ImImagePlugin',
        'PIL.PcxImagePlugin',
        'PIL.PsdImagePlugin',
        'PIL.SgiImagePlugin',
        'PIL.TgaImagePlugin',
        'PIL.XpmImagePlugin',
        'PIL.XbmImagePlugin',
        'PIL.ImtImagePlugin',
        'PIL.IptcImagePlugin',
        'PIL.McIdasImagePlugin',
        'PIL.MicImagePlugin',
        'PIL.MspImagePlugin',
        'PIL.PalmImagePlugin',
        'PIL.PcdImagePlugin',
        'PIL.PixarImagePlugin',
        'PIL.PpmImagePlugin',
        'PIL.SunImagePlugin',
        'PIL.WmfImagePlugin',
        'PIL.XVThumbImagePlugin',

        # 异步框架（未使用）
        'aiohttp',

        # 加密库（未使用）
        'cryptography',

        # XML/HTML解析库（未使用）
        'lxml',
        'html5lib',
        'beautifulsoup4',
        'bs4',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)


# 排除 Windows API-MS-Win 和 UCRT DLL，依赖系统已安装的运行时
excluded_dlls = [
    'api-ms-win-core-console-l1-1-0.dll',
    'api-ms-win-core-datetime-l1-1-0.dll',
    'api-ms-win-core-debug-l1-1-0.dll',
    'api-ms-win-core-errorhandling-l1-1-0.dll',
    'api-ms-win-core-file-l1-1-0.dll',
    'api-ms-win-core-file-l1-2-0.dll',
    'api-ms-win-core-file-l2-1-0.dll',
    'api-ms-win-core-handle-l1-1-0.dll',
    'api-ms-win-core-heap-l1-1-0.dll',
    'api-ms-win-core-interlocked-l1-1-0.dll',
    'api-ms-win-core-libraryloader-l1-1-0.dll',
    'api-ms-win-core-localization-l1-2-0.dll',
    'api-ms-win-core-memory-l1-1-0.dll',
    'api-ms-win-core-namedpipe-l1-1-0.dll',
    'api-ms-win-core-processenvironment-l1-1-0.dll',
    'api-ms-win-core-processthreads-l1-1-0.dll',
    'api-ms-win-core-processthreads-l1-1-1.dll',
    'api-ms-win-core-profile-l1-1-0.dll',
    'api-ms-win-core-rtlsupport-l1-1-0.dll',
    'api-ms-win-core-string-l1-1-0.dll',
    'api-ms-win-core-synch-l1-1-0.dll',
    'api-ms-win-core-synch-l1-2-0.dll',
    'api-ms-win-core-sysinfo-l1-1-0.dll',
    'api-ms-win-core-timezone-l1-1-0.dll',
    'api-ms-win-core-util-l1-1-0.dll',
    'api-ms-win-crt-conio-l1-1-0.dll',
    'api-ms-win-crt-convert-l1-1-0.dll',
    'api-ms-win-crt-environment-l1-1-0.dll',
    'api-ms-win-crt-filesystem-l1-1-0.dll',
    'api-ms-win-crt-heap-l1-1-0.dll',
    'api-ms-win-crt-locale-l1-1-0.dll',
    'api-ms-win-crt-math-l1-1-0.dll',
    'api-ms-win-crt-multibyte-l1-1-0.dll',
    'api-ms-win-crt-private-l1-1-0.dll',
    'api-ms-win-crt-process-l1-1-0.dll',
    'api-ms-win-crt-runtime-l1-1-0.dll',
    'api-ms-win-crt-stdio-l1-1-0.dll',
    'api-ms-win-crt-string-l1-1-0.dll',
    'api-ms-win-crt-time-l1-1-0.dll',
    'api-ms-win-crt-utility-l1-1-0.dll',
    'ucrtbase.dll',
]

a.binaries = [x for x in a.binaries if x[0] not in excluded_dlls]
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='票易合',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='code\\res\\logo3.ico',
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='票易合',
)
