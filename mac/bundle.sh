#!/bin/bash
# Setzt aus dem gebauten Programm (build.sh) das App-Bündel zusammen, noch ohne Signatur.
# Aufruf: bash mac/bundle.sh <Ziel.app>
set -euo pipefail

app="$1"
case "$app" in /*) ;; *) app="$PWD/$app" ;; esac
cd "$(dirname "$0")"
[ -d /Applications/Xcode.app/Contents/Developer ] && export DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer

rm -rf "$app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
cp .build/biangbiang-quick "$app/Contents/MacOS/biangbiang-quick"
cp Support/Info.plist "$app/Contents/Info.plist"
# Übersetzungsfenster: Seite samt eingebundener Dateien (TranslatePage in TranslatePanel.swift)
mkdir "$app/Contents/Resources/web"
cp ../static/translate.html "$app/Contents/Resources/web/"
grep -oE '"/static/[^"]+\.(js|css)"' ../static/translate.html | tr -d '"' | while read -r file; do
  cp "..$file" "$app/Contents/Resources/web/"
done
iconset="$(mktemp -d)/AppIcon.iconset"
mkdir -p "$iconset"
swift Support/make_icon.swift "$iconset/icon_512x512@2x.png" ../static/icons/app-icon.svg >/dev/null
for s in 16 32 128 256 512; do
  sips -z $s $s "$iconset/icon_512x512@2x.png" --out "$iconset/icon_${s}x${s}.png" >/dev/null
  sips -z $((s*2)) $((s*2)) "$iconset/icon_512x512@2x.png" --out "$iconset/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$iconset" -o "$app/Contents/Resources/AppIcon.icns"
