#!/usr/bin/env bash
# Seeds contacts + call log, installs the APK, launches it, waits, captures evidence.
set -uo pipefail

OUT="${OUT_DIR:-out}"
PKG="${PACKAGE_NAME:-com.truecaller}"
APK="${APK_PATH:-apk/app.apk}"
WAIT="${WAIT_SECONDS:-45}"

mkdir -p "$OUT"

echo "== wait for boot =="
adb wait-for-device
adb shell 'while [ "$(getprop sys.boot_completed)" != "1" ]; do sleep 1; done' || true
sleep 8
adb shell input keyevent 82 || true
sleep 2

# ---- seed contacts ----
CONTACTS=("Ahmed Mohamed|+201001234567" "Mona Said|+201112223344" "شركة النور|+201555667788" "Khaled Adel|+201099887766" "فاطمة علي|+201222334455")

echo "== seed contacts =="
: > "$OUT/seed-contacts.txt"
for c in "${CONTACTS[@]}"; do
  NAME="${c%%|*}"; NUM="${c##*|}"
  adb shell content insert --uri content://com.android.contacts/raw_contacts --bind account_type:s:com.google --bind account_name:s:lab@example.com 2>>"$OUT/seed-contacts.txt"
  RID=$(adb shell content query --uri content://com.android.contacts/raw_contacts --projection _id 2>/dev/null | tail -1 | grep -oE '_id=[0-9]+' | cut -d= -f2)
  if [ -z "$RID" ]; then echo "no raw contact id for $NAME" >> "$OUT/seed-contacts.txt"; continue; fi
  adb shell "content insert --uri content://com.android.contacts/data --bind raw_contact_id:i:$RID --bind mimetype:s:vnd.android.cursor.item/name --bind 'data1:s:$NAME'" 2>>"$OUT/seed-contacts.txt"
  adb shell "content insert --uri content://com.android.contacts/data --bind raw_contact_id:i:$RID --bind mimetype:s:vnd.android.cursor.item/phone_v2 --bind 'data1:s:$NUM' --bind data2:i:2" 2>>"$OUT/seed-contacts.txt"
  echo "seeded $NAME $NUM (raw_contact_id=$RID)" >> "$OUT/seed-contacts.txt"
  sleep 1
done

# ---- seed call log ----
echo "== seed call log =="
: > "$OUT/seed-calls.txt"
NOW=$(date +%s)
i=0
for c in "${CONTACTS[@]}"; do
  NAME="${c%%|*}"; NUM="${c##*|}"
  case $i in
    0) TYPE=1;;  # incoming
    1) TYPE=2;;  # outgoing
    2) TYPE=3;;  # missed
    3) TYPE=1;;
    *) TYPE=2;;
  esac
  TS=$(( (NOW - (i*1800)) * 1000 ))
  adb shell "content insert --uri content://call_log/calls --bind number:s:$NUM --bind date:l:$TS --bind duration:i:$((20+i*7)) --bind type:i:$TYPE --bind new:i:1 --bind 'name:s:$NAME'" 2>>"$OUT/seed-calls.txt"
  echo "seeded call type=$TYPE $NAME $NUM" >> "$OUT/seed-calls.txt"
  i=$((i+1))
  sleep 1
done
adb shell content query --uri content://call_log/calls --projection number:type:name 2>/dev/null | head -20 > "$OUT/call-log-query.txt"
adb shell content query --uri content://com.android.contacts/data --projection data1:mimetype 2>/dev/null | head -30 > "$OUT/contacts-query.txt"

# ---- install microg first when supplied ----
if [ -n "${MICROG_APK:-}" ] && [ -f "${MICROG_APK}" ]; then
  echo "== install microg =="
  adb uninstall app.revanced.android.gms >> "$OUT/install-microg.txt" 2>&1 || true
  adb uninstall com.microg.re >> "$OUT/install-microg.txt" 2>&1 || true
  adb install -r -g "$MICROG_APK" > "$OUT/install-microg.txt" 2>&1
  echo "microg install exit code: $?" >> "$OUT/install-microg.txt"
  adb shell pm list packages | grep -iE "microg|gms" >> "$OUT/install-microg.txt" 2>&1
fi

# ---- install ----
echo "== install apk =="
adb logcat -c || true
adb install -r -g "$APK" > "$OUT/install.txt" 2>&1
echo "install exit code: $?" >> "$OUT/install.txt"
adb shell dumpsys package "$PKG" > "$OUT/dumpsys-package.txt" 2>&1

# ---- launch ----
echo "== launch =="
adb shell monkey -p "$PKG" -c android.intent.category.LAUNCHER 1 > "$OUT/launch.txt" 2>&1

for s in 10 25 "$WAIT"; do
  sleep $(( s == 10 ? 10 : (s == 25 ? 15 : WAIT-25) ))
  adb exec-out screencap -p > "$OUT/screen-${s}s.png" 2>/dev/null
  adb shell dumpsys activity top > "$OUT/dumpsys-top-${s}s.txt" 2>&1
  echo "captured at ${s}s"
done

if [ "${WALK:-false}" = "login" ]; then
  echo "== login flow: wizard -> number -> SMS -> stop at code entry =="
  python3 ./scripts/truecaller-login.py >> "$OUT/login-stdout.txt" 2>&1
fi

if [ "${WALK:-false}" = "diag" ]; then
  echo "== install-and-observe diagnostic =="
  python3 ./scripts/diag.py >> "$OUT/diag-stdout.txt" 2>&1
fi

if [ "${WALK:-false}" = "ytab" ]; then
  echo "== youtube audio-only A/B measurement =="
  python3 ./scripts/youtube-ab.py >> "$OUT/ab-stdout.txt" 2>&1
fi

if [ "${WALK:-false}" = "youtube" ]; then
  echo "== youtube audio diagnostic =="
  python3 ./scripts/youtube-audio.py >> "$OUT/yt-stdout.txt" 2>&1
fi

if [ "${WALK:-false}" = "skip" ]; then
  echo "== no-login probe: is there a way past the number screen? =="
  python3 ./scripts/truecaller-skip.py >> "$OUT/skip-stdout.txt" 2>&1
fi

if [ "${WALK:-false}" = "true" ]; then
  echo "== walking the first-run wizard =="
  python3 ./scripts/truecaller-walk.py >> "$OUT/walk-stdout.txt" 2>&1
fi

adb shell uiautomator dump /sdcard/ui.xml > /dev/null 2>&1
adb pull /sdcard/ui.xml "$OUT/ui.xml" > /dev/null 2>&1
adb shell dumpsys activity activities > "$OUT/dumpsys-activity.txt" 2>&1
adb shell dumpsys window windows > "$OUT/dumpsys-windows.txt" 2>&1
adb logcat -d -v threadtime > "$OUT/logcat.txt" 2>&1
adb shell getprop > "$OUT/getprop.txt" 2>&1

echo "== collected =="
ls -la "$OUT"
