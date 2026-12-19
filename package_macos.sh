# 切换到脚本所在目录，确保相对路径正确
ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT_DIR" || exit 1

# 删除之前的打包文件
rm -rf dist build

# 激活带 OCR 依赖的虚拟环境并使用其中的 PyInstaller
source .venv313/bin/activate

# 修正 spec 中的硬编码 pathex（与 .github/workflows/build.yml 保持一致）。
# 原因: ui/core 是 code/ 下的顶层包，pathex 缺省 code 目录时 PyInstaller 无法解析，
# 打出的包启动即报 No module named 'ui'。
python scripts/patch_spec.py invoice_tool.spec || { echo "spec 路径修正失败"; exit 1; }
# 使用spec文件打包
python -m PyInstaller -y invoice_tool.spec || { echo "PyInstaller 打包失败"; exit 1; }

# 低风险裁剪：裁剪未使用 Qt 组件、保留 MuPDF 软链、仅 strip 动态库并重签 .app。
# 设置 PRUNE_BUNDLE_DISABLED=1 可关闭裁剪并回滚到旧产物。
echo "裁剪打包产物..."
python scripts/prune_bundle.py \
  --target "dist/票易合" \
  --target "dist/票易合.app" \
  --report "dist/prune-report.json" || { echo "打包产物裁剪/重签验证失败"; exit 1; }

cd dist || exit 1
mkdir -p tmp/dmg
cp -r 票易合.app tmp/dmg/
hdiutil create -volname "票易合" -srcfolder tmp/dmg -ov -format UDZO 票易合.dmg
rm -rf tmp

# 验证 MCP Server 模式与关键依赖
APP="票易合.app/Contents/MacOS/票易合"
echo "验证 MCP Server 模式..."
"$APP" --mcp-server --help || { echo "MCP Server 验证失败"; exit 1; }
echo "验证 MCP Server 关键依赖导入..."
"$APP" --verify-imports || { echo "MCP Server 依赖导入失败"; exit 1; }
echo "验证 OCR 运行时与模型（冒烟识别）..."
"$APP" --ocr-smoke "../tests/fixtures/ocr/vat_common.png" || { echo "OCR 冒烟验证失败"; exit 1; }

# 读取版本号
VERSION=$(python -c "import json; print(json.load(open('../code/version.json'))['version'])")
echo "版本号: $VERSION"

# 压缩为 zip（-y 保留 MuPDF 相对软链）
echo "开始压缩..."
zip -ry "票易合_macos_${VERSION}.zip" "票易合.app"
echo "压缩完成: 票易合_macos_${VERSION}.zip"

case "${PRUNE_BUNDLE_DISABLED:-}" in
  1|true|TRUE|yes|YES|on|ON)
    echo "PRUNE_BUNDLE_DISABLED 已开启，跳过体积门禁"
    ;;
  *)
    echo "校验体积门禁..."
    python "$ROOT_DIR/scripts/check_bundle_size.py" \
      --onedir "票易合" \
      --max-onedir-mib 330 \
      --app "票易合.app" \
      --zip "票易合_macos_${VERSION}.zip" \
      --max-zip-mib 155 \
      --report "size-gate-report.json" || { echo "体积门禁失败"; exit 1; }
    ;;
esac
