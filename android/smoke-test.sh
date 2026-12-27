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
echo "== colours behind the system bars"
# A bar at the bottom of the page: the strip under the gesture bar must take its colour.
python3 -m venv /tmp/pic && /tmp/pic/bin/pip install -q pillow websocket-client
adb forward tcp:9222 "localabstract:webview_devtools_remote_$(adb shell pidof "$PKG" | tr -d '\r')"
/tmp/pic/bin/python - <<'PY'
import json, urllib.request, websocket
pages = json.load(urllib.request.urlopen("http://localhost:9222/json"))
socket = websocket.create_connection(pages[0]["webSocketDebuggerUrl"], suppress_origin=True)
script = """document.body.insertAdjacentHTML('beforeend',
  '<div id="bar" style="position:fixed;left:0;right:0;bottom:0;height:56px;background:#336699"></div>')"""
socket.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {"expression": script}}))
print(socket.recv())
PY
sleep 3
adb exec-out screencap -p > bars.png
/tmp/pic/bin/python - <<'PY'
from PIL import Image
image = Image.open("bars.png").convert("RGB")
top = image.getpixel((image.width // 20, 2))
bottom = image.getpixel((image.width // 20, image.height - 2))
print("top", top, "bottom", bottom)
if max(abs(a - b) for a, b in zip(bottom, (0x33, 0x66, 0x99))) > 3 or top == bottom:
    raise SystemExit("The strip under the gesture bar does not have the colour of the bottom bar")
PY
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
echo "== look up selected text"
# Output goes into variables first: grep may stop early and break the pipe (pipefail).
for action in PROCESS_TEXT SEND; do
  found=$(adb shell cmd package query-activities --brief -a "android.intent.action.$action" -t text/plain)
  grep "$PKG/" <<<"$found"
done
found=$(adb shell cmd package query-activities --brief -a android.intent.action.TRANSLATE)
grep "$PKG/" <<<"$found"
lookup_resumed() {
  local activities
  activities=$(adb shell dumpsys activity activities)
  grep -E "(topResumedActivity|mResumedActivity|ResumedActivity).*LookupActivity" <<<"$activities"
}
adb shell am start -W -a android.settings.SETTINGS; sleep 3
adb shell am start -W -a android.intent.action.PROCESS_TEXT -t text/plain \
  --es android.intent.extra.PROCESS_TEXT "调整" -n "$PKG/eu.danielschreiber.biang.LookupActivity"
sleep 12
lookup_resumed
adb exec-out screencap -p > lookup.png
# A tap above the sheet closes it.
adb shell input tap 500 200; sleep 2
if lookup_resumed; then
  echo "LookupActivity is still open after tapping above it"
  exit 1
fi
adb logcat -d > logcat.txt
grep -E " Biang +:|chromium.*CONSOLE" logcat.txt | tail -20 || true
# Only crashes of this app count: `uiautomator dump` above sometimes crashes in its own process.
grep -A25 "FATAL EXCEPTION" logcat.txt || true
if grep -E "AndroidRuntime: Process: ${PKG//./\\.}[,:]" logcat.txt; then exit 1; fi
adb shell pidof "$PKG"
# Artifacts cannot be opened from cloud sessions, so a small picture goes into the log.
echo "== bars.png and lookup.png"
/tmp/pic/bin/python - <<'PY' || true
import base64, io
from PIL import Image
for name in ("bars.png", "lookup.png"):
    image = Image.open(name).convert("RGB")
    image.thumbnail((400, 900))
    out = io.BytesIO()
    image.save(out, "JPEG", quality=60)
    print("JPEG " + base64.b64encode(out.getvalue()).decode())
PY
