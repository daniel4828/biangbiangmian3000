#!/usr/bin/env bash
# CI: start the debug app on an emulator and fail if it crashes.
set -euo pipefail
PKG=eu.danielschreiber.biang.debug
adb install -r app/build/outputs/apk/debug/app-debug.apk
adb logcat -c
adb shell am start -W -n "$PKG/eu.danielschreiber.biang.MainActivity"
sleep 25
echo "== visible texts"
adb shell uiautomator dump /sdcard/ui.xml >/dev/null || true
adb shell cat /sdcard/ui.xml | grep -oE '(text|hint)="[^"]+"' | sort -u || true
adb exec-out screencap -p > start.png
echo "== reminder job"
adb shell cmd jobscheduler run -f "$PKG" 1
echo "== rotate, leave, return"
adb shell settings put system accelerometer_rotation 0
adb shell settings put system user_rotation 1; sleep 3
adb shell settings put system user_rotation 0; sleep 3
adb shell input keyevent KEYCODE_HOME; sleep 3
adb shell cmd jobscheduler run -f "$PKG" 1; sleep 5
adb shell am start -W -n "$PKG/eu.danielschreiber.biang.MainActivity"; sleep 3
adb shell input keyevent KEYCODE_BACK; sleep 2
adb logcat -d > logcat.txt
grep -E " Biang +:|chromium.*CONSOLE" logcat.txt | tail -20 || true
if grep -A25 "FATAL EXCEPTION" logcat.txt; then exit 1; fi
adb shell pidof "$PKG"
