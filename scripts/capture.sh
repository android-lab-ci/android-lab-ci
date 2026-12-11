#!/usr/bin/env bash
# Runs on the runner host once the emulator has booted.
# Collects: device props, optional APK install, app launch, screenshots,
# UI dump, dumpsys snapshots and a full logcat.
set -uo pipefail

OUT="${OUT_DIR:-out}"
PKG="${PACKAGE_NAME:-io.appium.android.apis}"
APK="${APK_PATH:-}"

mkdir -p "$OUT"
echo "package: $PKG"
echo "apk: ${APK:-<none>}"

echo "== waiting for device =="
adb wait-for-device
adb shell 'while [ "$(getprop sys.boot_completed)" != "1" ]; do sleep 1; done' || true
sleep 5

adb shell getprop > "$OUT/getprop.txt" 2>&1
adb shell wm size > "$OUT/wm-size.txt" 2>&1
adb shell wm density > "$OUT/wm-density.txt" 2>&1
adb shell dumpsys window displays > "$OUT/dumpsys-window.txt" 2>&1
adb exec-out screencap -p > "$OUT/screen-before.png" 2>/dev/null

echo "== install =="
if [ -n "$APK" ] && [ -f "$APK" ]; then
  adb install -r -g "$APK" > "$OUT/install.txt" 2>&1
  echo "install exit code: $?" >> "$OUT/install.txt"
else
  echo "no apk supplied; skipping install" > "$OUT/install.txt"
fi

adb logcat -c || true

echo "== launch =="
adb shell monkey -p "$PKG" -c android.intent.category.LAUNCHER 1 > "$OUT/launch.txt" 2>&1
sleep 10

adb exec-out screencap -p > "$OUT/screen-after.png" 2>/dev/null
adb shell uiautomator dump /sdcard/ui.xml > /dev/null 2>&1
adb pull /sdcard/ui.xml "$OUT/ui.xml" > /dev/null 2>&1

adb shell dumpsys activity activities > "$OUT/dumpsys-activity.txt" 2>&1
adb shell dumpsys package "$PKG" > "$OUT/dumpsys-package.txt" 2>&1
adb shell dumpsys meminfo > "$OUT/dumpsys-meminfo.txt" 2>&1
adb shell dumpsys window windows > "$OUT/dumpsys-windows.txt" 2>&1
adb logcat -d -v threadtime > "$OUT/logcat.txt" 2>&1

echo "== collected =="
ls -la "$OUT"
