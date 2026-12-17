# PiaoYiHe - Invoice PDF Merge & Layout Tool

#### Introduction
PiaoYiHe (票易合) is a cross-platform desktop application built with Python + PySide6 (supporting Windows and macOS), specifically designed for merging and arranging multiple invoice PDF files into specified formats. The software supports various layout modes to meet different invoice merging requirements.

![Interface Preview](req/界面.png)

#### Software Architecture
- **Frontend Framework**: PySide6 (Qt cross-platform GUI framework)
- **PDF Processing**: PyMuPDF (fitz)
- **Programming Language**: Python 3
- **Packaging Tool**: PyInstaller

#### Features
- Drag and drop PDF file import, or click "Add" button to select files
- Multiple layout modes: Vertical 1x2, Vertical 1x3, Vertical 2x4, Horizontal 2x2
- **Dual Processing Modes**: Normal mode (preserves PDF vector information and invoice stamps), Image mode (high-precision image conversion)
- **Print Order**: Support sorting by list order, invoice date, or invoice amount
- **Real-time Preview**: Automatically generates merged preview after adding files, supports mouse wheel zoom
- File list display: File name, amount, invoice date, path, modification date, size
- **File Management**: Support move up/down to adjust order, context menu (open file, show in folder)
- **Adjustable Columns**: Drag header separators to resize ledger columns; widths are remembered across restarts, and right-clicking the header offers "Restore Default Column Widths"
- **Per-invoice Rotation**: Right-click a ledger row to rotate only that invoice (90° clockwise, 90° counter-clockwise, 180°, or reset); preview, merge and print follow the angle without modifying the source file or config
- Support delete selected and delete all operations
- **Batch Rename**: Support custom rules for batch renaming based on invoice fields (invoice type, invoice number, product type, invoice date, buyer name, seller name, amount)
- **In-app Print**: Click "Print" at the right of the output bar to prepare the print content in the background and open the system print dialog; the app prints directly after confirmation without requiring an output path or an external program, and remembers the last printer, copies, duplex and color settings
- **Auto Update Check**: Automatically check for new versions on startup, supports version update notifications
- **MCP Server**: Built-in Model Context Protocol server, allowing AI clients (Claude Desktop, Cursor, etc.) to invoke core capabilities through standard MCP protocol

#### Installation Guide

1. Install Python 3 environment
2. Install dependencies:
   ```bash
   pip install PySide6 PyMuPDF pyinstaller
   ```
3. Clone the project and run:
   ```bash
   python code/main.py
   ```

#### Usage Instructions

1. **Add Files**: Drag PDF invoice files into the window, or click the "Add" button
2. **Correct Orientation**: If an invoice is sideways or upside down, right-click its row and choose "Rotate" (90° clockwise, 90° counter-clockwise, 180°, or reset). The row badge and hover preview follow the angle, and merge/print output respects it.
3. **Select Layout**: Choose the appropriate layout according to your needs
4. **Batch Rename**: Click the "Rename" button, configure rules, and batch rename files
   - Supported fields: Invoice type, Product type, Invoice date, Buyer name, Seller name, Amount
   - Example rule: `{BuyerName}-{InvoiceDate}-{ProductType}`
5. **View Statistics**: The right panel displays file count and amount statistics
6. **Merge Files**: Click the "Merge PDF" button to generate the merged PDF
7. **Print Output**: Click the "Print" button in the output bar, or check "Print after merge"; the in-app system print dialog appears and prints directly after confirmation, with no need to open the merged file or fill in an output path. "Open after merge" only opens the merged output file; "Open after merge" and "Print after merge" are independent and can both be checked

#### MCP Server Usage

PiaoYiHe includes a built-in MCP Server, enabling AI clients such as Claude Desktop and Cursor to invoke core capabilities through the standard MCP protocol.

##### Start Methods

```bash
# stdio standalone mode (recommended for Claude Desktop)
python -m code.mcp_server

# SSE standalone mode
python -m code.mcp_server --transport sse --host 127.0.0.1 --port 8766

# GUI coexistence mode
python code/main.py --mcp-server --transport sse --host 127.0.0.1 --port 8766
```

##### Command Line Arguments

| Argument | Description | Default |
|---|---|---|
| `--transport` | Transport type, `stdio` or `sse` | `stdio` |
| `--host` | SSE listen address | `127.0.0.1` |
| `--port` | SSE listen port | `8765` |
| `--cors-origins` | Allowed CORS origins for SSE | `*` |

##### Environment Variables

| Variable | Description | Default |
|---|---|---|
| `PYYH_LOG_LEVEL` | MCP Server log level (DEBUG/INFO/WARNING/ERROR) | `INFO` |

##### Claude Desktop Configuration Example (stdio)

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

##### Available Tools

| Tool Name | Description |
|-----------|-------------|
| `merge_invoices` | Merge multiple PDF invoices into a specified layout |
| `extract_invoice_info` | Extract all fields from a single invoice |
| `batch_extract_invoice_info` | Extract fields from multiple invoices |
| `batch_rename_invoices` | Batch rename files by rule (supports `dry_run` preview) |
| `export_invoice_list` | Export a constructed invoice list to Excel |
| `export_invoice_list_from_paths` | Export Excel directly from a list of PDF paths |
| `get_supported_layouts` | Get supported layout configurations |
| `get_supported_fields` | Get available fields for renaming rules |
| `get_server_info` | Get server name, version, and tool list |

##### Response Format

All tools return a JSON object containing at least `success` and `message`:

```json
{
  "success": true,
  "message": "Operation completed successfully"
}
```

Additional fields vary by tool, such as `output_path`, `info`, `results`, `renamed_map`, `layouts`, `fields`, etc.

#### Packaging and Distribution

- Windows packaging: `package_win.bat`
- macOS packaging: `package_macos.sh`

#### Version Release

The app checks for updates from a stable GitHub Release asset, so the version manifest must be published together with each Release:

1. Update `version` in `code/version.json` so it matches the new tag (tag `v0.1.17` -> version `0.1.17`).
2. Push a `v*` tag; CI builds the installers, generates `version.json` and uploads both to the same Release.
3. CI verifies the manifest version matches the tag and fails the release on mismatch, so users never get an update pointing at a nonexistent version.

Update check URL: `https://github.com/absolutelyZero/piaoyihe/releases/latest/download/version.json`

Client behavior: the main window appears immediately on launch and the version check runs in the background — when a newer version exists, the version label at the right end of the status bar switches to "Update available" instead of opening a dialog. Clicking that label opens the update dialog, which shows the latest version, the Release URL and the WeChat official account QR code. Users who cannot reach GitHub can scan the QR code instead.

#### Contact Us

If you have any questions, please follow our WeChat official account and send us a message.

![WeChat QR Code](code/res/qrcode.jpg)

#### Contributing

1. Fork this repository
2. Create a new Feat_xxx branch
3. Submit your code
4. Create a new Pull Request
