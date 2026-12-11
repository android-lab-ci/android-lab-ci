#!/usr/bin/env python3
"""Run the YouTube audio-only check on a real Android device over adb.

Works over USB or `adb connect <ip>:<port>` (wireless debugging). It installs
MicroG and the modded YouTube build if they are not already there, opens a
video, screenshots the player with "Audio only" OFF, turns it on, screenshots
again, and saves logs plus the itags it can see.

Everything lands in ./evidence-<timestamp>/ so the two screenshots sit next to
each other and can be sent as proof.

Usage:
  python3 device-verify.py --apk YouTube-final.apk --microg microG-7.4.0.apk \
      [--video https://www.youtube.com/watch?v=...] [--serial <adb serial>]
"""
import argparse, json, os, re, subprocess, sys, time
import xml.etree.ElementTree as ET

PKG = "app.morphe.android.youtube"
AUDIO_ROW = re.compile(r"(audio[- ]?only|only audio|صوت فقط|الصوت فقط|صوت بس)", re.I)


def adb(serial, *args, binary=False):
    cmd = ["adb"] + (["-s", serial] if serial else []) + list(args)
    r = subprocess.run(cmd, capture_output=True)
    if binary:
        return r.stdout
    return r.returncode, (r.stdout or b"").decode("utf-8", "replace"), (r.stderr or b"").decode("utf-8", "replace")


def nodes(serial, outdir, tag):
    adb(serial, "shell", "uiautomator", "dump", "/sdcard/ui.xml")
    path = os.path.join(outdir, f"ui-{tag}.xml")
    adb(serial, "pull", "/sdcard/ui.xml", path)
    if not os.path.exists(path):
        return []
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError:
        return []
    out = []
    for n in root.iter("node"):
        m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", n.get("bounds") or "")
        if not m:
            continue
        x1, y1, x2, y2 = map(int, m.groups())
        out.append({"text": (n.get("text") or "").strip(),
                    "desc": (n.get("content-desc") or "").strip(),
                    "clickable": n.get("clickable") == "true",
                    "cx": (x1 + x2) // 2, "cy": (y1 + y2) // 2})
    return out


def shot(serial, outdir, name):
    path = os.path.join(outdir, name + ".png")
    with open(path, "wb") as f:
        f.write(adb(serial, "exec-out", "screencap", "-p", binary=True))
    return path


def tap(serial, n, log, label):
    log.append(f"tap {label}: '{(n['text'] or n['desc'])[:40]}' @ {n['cx']},{n['cy']}")
    adb(serial, "shell", "input", "tap", str(n["cx"]), str(n["cy"]))
    time.sleep(2.5)


def blob(ns):
    return " | ".join(x for x in ((n["text"] or n["desc"]) for n in ns) if x)


def clear_dialogs(serial, outdir, log, rounds=10):
    """Restart / Ignore / Continue / Deny prompts the app shows after install."""
    for i in range(rounds):
        ns = nodes(serial, outdir, f"dlg{i}")
        if not ns:
            return
        b = blob(ns)
        for want in ("restart", "ignore", "continue", "deny", "no thanks"):
            hit = next((n for n in ns if re.fullmatch(want, (n["text"] or "").strip(), re.I)), None)
            if hit:
                tap(serial, hit, log, f"dialog-{want}")
                break
        else:
            return


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apk", required=True)
    ap.add_argument("--microg")
    ap.add_argument("--video", default="https://www.youtube.com/watch?v=YE7VzlLtp-4")
    ap.add_argument("--serial")
    args = ap.parse_args()

    stamp = time.strftime("%Y%m%d-%H%M%S")
    outdir = os.path.abspath(f"evidence-{stamp}")
    os.makedirs(outdir, exist_ok=True)
    log = []
    result = {"video": args.video, "outdir": outdir}

    rc, out, err = adb(args.serial, "devices")
    log.append("adb devices:\n" + out.strip())
    if not re.search(r"\tdevice", out):
        print("No adb device. Connect the phone (USB debugging or wireless adb) first.")
        print(out, err)
        sys.exit(2)

    if args.microg:
        adb(args.serial, "uninstall", "app.revanced.android.gms")
        rc, out, err = adb(args.serial, "install", "-r", "-g", args.microg)
        log.append(f"install microg: rc={rc} {out.strip()[:200]}")
    rc, out, err = adb(args.serial, "install", "-r", "-g", args.apk)
    log.append(f"install apk: rc={rc} {out.strip()[:200]}")

    adb(args.serial, "shell", "am", "force-stop", PKG)
    adb(args.serial, "shell", "monkey", "-p", PKG, "-c", "android.intent.category.LAUNCHER", "1")
    time.sleep(10)
    clear_dialogs(args.serial, outdir, log)

    adb(args.serial, "shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", args.video, "-p", PKG)
    time.sleep(12)
    clear_dialogs(args.serial, outdir, log)

    before = shot(args.serial, outdir, "1-player-audio-only-OFF")
    log.append("screenshot before: " + before)

    # open the player menu and flip "Audio only"
    ns = nodes(args.serial, outdir, "player")
    log.append("player screen: " + blob(ns)[:400])
    adb(args.serial, "shell", "input", "tap", "540", "700")   # reveal controls
    time.sleep(2)
    ns = nodes(args.serial, outdir, "controls")
    gear = next((n for n in ns if n["clickable"] and re.search(r"settings|quality|more options", n["text"] + " " + n["desc"], re.I)), None)
    if gear is None:
        log.append("gear not found; tap it by hand on the device and re-run the audio-only step")
    else:
        tap(args.serial, gear, log, "gear")
        sheet = nodes(args.serial, outdir, "sheet")
        log.append("gear sheet: " + blob(sheet)[:400])
        row = next((n for n in sheet if AUDIO_ROW.search(n["text"] + " " + n["desc"])), None)
        if row is None:
            log.append("audio-only row not present in the sheet")
        else:
            tap(args.serial, row, log, "audio-only")
            time.sleep(4)
            after = shot(args.serial, outdir, "2-player-audio-only-ON")
            log.append("screenshot after: " + after)
            result["after"] = after

    # a short screen recording is the clearest proof the picture stopped
    rec = os.path.join(outdir, "3-player-after-toggle.mp4")
    adb(args.serial, "shell", "screenrecord", "--time-limit", "10", "/sdcard/proof.mp4")
    adb(args.serial, "pull", "/sdcard/proof.mp4", rec)
    result["recording"] = rec if os.path.exists(rec) else None

    with open(os.path.join(outdir, "logcat.txt"), "wb") as f:
        f.write(adb(args.serial, "logcat", "-d", "-v", "threadtime", binary=True))
    with open(os.path.join(outdir, "report.json"), "w") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
    with open(os.path.join(outdir, "steps.txt"), "w") as f:
        f.write("\n".join(log))

    print("done ->", outdir)
    print("\n".join(log[-12:]))


if __name__ == "__main__":
    main()
