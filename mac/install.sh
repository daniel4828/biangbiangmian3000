#!/bin/bash
# Baut und installiert "Biangbiang Quick" nach /Applications.
set -euo pipefail

cd "$(dirname "$0")"
app="/Applications/Biangbiang Quick.app"
bundle_id="eu.danielschreiber.biangbiang.quick"

echo "== 步骤 1/4：编译（首次约 1-2 分钟） =="
bash build.sh

echo "== 步骤 2/4：退出正在运行的旧版本 =="
osascript -e "tell application id \"$bundle_id\" to quit" >/dev/null 2>&1 || true
for _ in $(seq 1 20); do
  pgrep -x biangbiang-quick >/dev/null 2>&1 || break
  sleep 0.5
done

echo "== 步骤 3/4：组装并签名 ${app} =="
rm -rf "$app"
mkdir -p "$app/Contents/MacOS"
cp .build/biangbiang-quick "$app/Contents/MacOS/biangbiang-quick"
cp Support/Info.plist "$app/Contents/Info.plist"
mkdir -p "$app/Contents/Resources"
iconset="$(mktemp -d)/AppIcon.iconset"
mkdir -p "$iconset"
[ -d /Applications/Xcode.app/Contents/Developer ] && export DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer
swift Support/make_icon.swift "$iconset/icon_512x512@2x.png" >/dev/null
for s in 16 32 128 256 512; do
  sips -z $s $s "$iconset/icon_512x512@2x.png" --out "$iconset/icon_${s}x${s}.png" >/dev/null
  sips -z $((s*2)) $((s*2)) "$iconset/icon_512x512@2x.png" --out "$iconset/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$iconset" -o "$app/Contents/Resources/AppIcon.icns"
# 有开发者证书就用它签名（系统权限在更新后保留），否则 ad-hoc。
identity="$(security find-identity -v -p codesigning | grep -E '"(Apple Development|Developer ID Application)' | head -n 1 | awk '{print $2}')" || true
if [ -n "$identity" ] && codesign --force --deep -s "$identity" "$app"; then
  echo "已用开发者证书签名，系统权限在更新后保留。"
else
  codesign --force --deep -s - "$app"
  tccutil reset Accessibility "$bundle_id" || true
  tccutil reset ScreenCapture "$bundle_id" || true
  echo "使用 ad-hoc 签名：旧的系统权限已重置，本次更新后需要重新授权一次。"
fi

touch "$app"
echo "== 步骤 4/4：启动 =="
open "$app"

echo "完成。快捷键：⌥⇧K 词典，⌥⇧D 翻译选中文字，⌥⇧S 截图翻译，⌥⇧O 截图识别并复制文字。第一次需要在面板里登录一次。"
echo "需要两项权限（系统设置 → 隐私与安全性）：辅助功能（划词翻译）、屏幕录制（截图 OCR）。"
echo "把以上全部输出发给 Claude"
