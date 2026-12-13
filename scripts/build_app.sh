#!/bin/zsh
# Build GitHub账号切换器.app from source into ./dist/
set -e

ROOT="${0:A:h:h}"
SRC="$ROOT/src"
OUT="$ROOT/dist/GitHub 账号切换器.app"
ICONSET="$ROOT/build/AppIcon.iconset"
ICNS="$ROOT/build/AppIcon.icns"

echo "==> Compiling menu bar app"
swiftc "$SRC/menu_bar_app.swift" -o "$ROOT/build/GitHub账号切换器"
echo "==> Generating icon"
swiftc "$SRC/make_icon.swift" -o "$ROOT/build/make_icon"
"$ROOT/build/make_icon" "$ICONSET"   # optional arg: output dir
if [ ! -d "$ICONSET" ]; then ICONSET="/tmp/ghswitcher.iconset"; fi
iconutil -c icns "$ICONSET" -o "$ICNS"

echo "==> Assembling app bundle"
rm -rf "$OUT"
mkdir -p "$OUT/Contents/MacOS" "$OUT/Contents/Resources"
cp "$ROOT/build/GitHub账号切换器" "$OUT/Contents/MacOS/GitHub账号切换器"
cp "$SRC/gh_account_switcher.py" "$OUT/Contents/Resources/gh_account_switcher.py"
cp "$ICNS" "$OUT/Contents/Resources/AppIcon.icns"
chmod +x "$OUT/Contents/MacOS/GitHub账号切换器"

cat > "$OUT/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>GitHub 账号切换器</string>
  <key>CFBundleDisplayName</key><string>GitHub 账号切换器</string>
  <key>CFBundleIdentifier</key><string>com.guoymai.gh-account-switcher</string>
  <key>CFBundleVersion</key><string>1.0.0</string>
  <key>CFBundleShortVersionString</key><string>1.0.0</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleExecutable</key><string>GitHub账号切换器</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>LSMinimumSystemVersion</key><string>10.15</string>
  <key>LSUIElement</key><true/>
</dict></plist>
PLIST

plutil -lint "$OUT/Contents/Info.plist"
echo "==> Done: $OUT"
