#!/usr/bin/env bash
set -euo pipefail

# Build script for APEX Desktop on macOS (Apple Silicon arm64 / Intel x86_64)
# Must be executed on macOS with Python 3.11+ and Xcode Command Line Tools.

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "This script must run on macOS (Darwin)." >&2
  exit 1
fi

ROOT_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
VERSION="$(tr -d '[:space:]' < "$ROOT_DIR/VERSION")"
ARCH="$(uname -m)"
DIST_DIR="$ROOT_DIR/dist"
BUILD_DIR="$ROOT_DIR/build/mac_pyinstaller"
APP_BUNDLE="$DIST_DIR/APEX.app"
DMG_STAGE="$BUILD_DIR/dmg_stage"
DMG_OUT="$DIST_DIR/APEX-${VERSION}-macos-${ARCH}.dmg"
VENV_DIR="$ROOT_DIR/.venv-mac"

mkdir -p "$DIST_DIR" "$BUILD_DIR"
rm -rf "$APP_BUNDLE" "$DIST_DIR/APEX" "$DMG_STAGE" "$DMG_OUT"

if [[ ! -x "$VENV_DIR/bin/python" ]]; then
  python3 -m venv "$VENV_DIR"
fi
"$VENV_DIR/bin/python" -m pip install --upgrade pip
"$VENV_DIR/bin/pip" install -r "$ROOT_DIR/requirements.txt" pyinstaller

# Generate native macOS .icns icon from assets/apex_icon.png
ICNS_PATH="$BUILD_DIR/APEX.icns"
ICON_SRC="$ROOT_DIR/assets/apex_icon.png"
if [[ -f "$ICON_SRC" ]] && command -v sips >/dev/null 2>&1 && command -v iconutil >/dev/null 2>&1; then
  ICONSET="$BUILD_DIR/APEX.iconset"
  rm -rf "$ICONSET"
  mkdir -p "$ICONSET"
  sips -z 16 16     "$ICON_SRC" --out "$ICONSET/icon_16x16.png" >/dev/null
  sips -z 32 32     "$ICON_SRC" --out "$ICONSET/icon_16x16@2x.png" >/dev/null
  sips -z 32 32     "$ICON_SRC" --out "$ICONSET/icon_32x32.png" >/dev/null
  sips -z 64 64     "$ICON_SRC" --out "$ICONSET/icon_32x32@2x.png" >/dev/null
  sips -z 128 128   "$ICON_SRC" --out "$ICONSET/icon_128x128.png" >/dev/null
  sips -z 256 256   "$ICON_SRC" --out "$ICONSET/icon_128x128@2x.png" >/dev/null
  sips -z 256 256   "$ICON_SRC" --out "$ICONSET/icon_256x256.png" >/dev/null
  sips -z 512 512   "$ICON_SRC" --out "$ICONSET/icon_256x256@2x.png" >/dev/null
  sips -z 512 512   "$ICON_SRC" --out "$ICONSET/icon_512x512.png" >/dev/null
  sips -z 1024 1024 "$ICON_SRC" --out "$ICONSET/icon_512x512@2x.png" >/dev/null 2>&1 || cp "$ICON_SRC" "$ICONSET/icon_512x512@2x.png"
  iconutil -c icns "$ICONSET" -o "$ICNS_PATH" || true
fi

PYI_ARGS=(
  --noconfirm
  --windowed
  --name "APEX"
  --osx-bundle-identifier "com.linuxsujith.apex"
  --add-data "$ROOT_DIR/assets:assets"
  --add-data "$ROOT_DIR/VERSION:."
  --hidden-import "platform_adapters"
  --hidden-import "platform_adapters.macos_adapter"
  --hidden-import "keyring.backends.macOS"
  --hidden-import "pydantic_settings"
  --hidden-import "sounddevice"
  --hidden-import "google.genai"
  --hidden-import "websockets"
  --hidden-import "cryptography"
  --hidden-import "qrcode"
  --hidden-import "PIL"
  --collect-submodules "platform_adapters"
  --collect-data "tzdata"
  --exclude-module "PySide6.QtWebEngineCore"
  --exclude-module "PySide6.QtWebEngineWidgets"
  --distpath "$DIST_DIR"
  --workpath "$BUILD_DIR"
)
if [[ -f "$ICNS_PATH" ]]; then
  PYI_ARGS+=(--icon "$ICNS_PATH")
fi

"$VENV_DIR/bin/pyinstaller" "${PYI_ARGS[@]}" "$ROOT_DIR/main.py"

if [[ ! -d "$APP_BUNDLE" ]]; then
  echo "Expected app bundle not produced at $APP_BUNDLE" >&2
  exit 1
fi

# Add complete macOS metadata & TCC privacy usage descriptions to Info.plist
PLIST="$APP_BUNDLE/Contents/Info.plist"
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $VERSION" "$PLIST" 2>/dev/null || /usr/libexec/PlistBuddy -c "Add :CFBundleShortVersionString string $VERSION" "$PLIST"
/usr/libexec/PlistBuddy -c "Set :CFBundleVersion $VERSION" "$PLIST" 2>/dev/null || /usr/libexec/PlistBuddy -c "Add :CFBundleVersion string $VERSION" "$PLIST"
/usr/libexec/PlistBuddy -c "Set :CFBundleDisplayName APEX" "$PLIST" 2>/dev/null || /usr/libexec/PlistBuddy -c "Add :CFBundleDisplayName string APEX" "$PLIST"
/usr/libexec/PlistBuddy -c "Add :NSMicrophoneUsageDescription string 'APEX requires microphone access for local wake-word and voice command recognition.'" "$PLIST" || true
/usr/libexec/PlistBuddy -c "Add :NSCameraUsageDescription string 'APEX only accesses the camera when an authorized security snapshot or live stream is explicitly requested.'" "$PLIST" || true
/usr/libexec/PlistBuddy -c "Add :NSScreenCaptureUsageDescription string 'APEX uses screen capture only when Screen Vision is explicitly triggered.'" "$PLIST" || true
/usr/libexec/PlistBuddy -c "Add :NSAppleEventsUsageDescription string 'APEX uses Apple Events to launch, focus, and manage desktop applications when requested.'" "$PLIST" || true
/usr/libexec/PlistBuddy -c "Add :NSLocalNetworkUsageDescription string 'APEX uses local network discovery to pair securely with APEX Remote on your Android device.'" "$PLIST" || true
/usr/libexec/PlistBuddy -c "Add :NSHighResolutionCapable bool true" "$PLIST" || true

# Code-sign cleanly: Developer ID if configured in CI secrets, else ad-hoc local signature
if [[ -n "${APPLE_SIGN_IDENTITY:-}" ]]; then
  codesign --force --deep --options runtime --timestamp --sign "$APPLE_SIGN_IDENTITY" "$APP_BUNDLE"
else
  codesign --force --deep --sign - "$APP_BUNDLE"
fi

# Stage DMG with Applications drag-install symlink
mkdir -p "$DMG_STAGE"
cp -R "$APP_BUNDLE" "$DMG_STAGE/APEX.app"
ln -s /Applications "$DMG_STAGE/Applications"

hdiutil create -volname "APEX $VERSION" -srcfolder "$DMG_STAGE" -ov -format UDZO "$DMG_OUT"
echo "Created $DMG_OUT"
