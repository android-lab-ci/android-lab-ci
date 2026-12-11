#!/usr/bin/env python3
"""Walk the Truecaller first-run wizard without entering any personal data.

Taps only navigation buttons (Get started / English / Continue / Allow / Next),
stops and screenshots at the first phone-number or sign-in screen, and stops
before accepting any terms/consent screen.
"""
import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

OUT = os.environ.get("OUT_DIR", "out")
PKG = os.environ.get("PACKAGE_NAME", "com.truecaller")
MAX_STEPS = int(os.environ.get("WALK_STEPS", "8"))

STOP_PATTERNS = [
    r"phone number", r"enter your phone", r"your phone number", r"sign in",
    r"verify your number", r"we'll send", r"enter the code", r"verification code",
]
CONSENT_PATTERNS = [r"\bagree\b", r"accept", r"i consent", r"terms of service"]
TAP_PRIORITY = [
    "get started", "english", "continue", "next", "got it", "allow",
    "allow all", "ok", "skip",
]


def sh(*args):
    return subprocess.run(args, capture_output=True, text=True)


def dump_ui(tag):
    sh("adb", "shell", "uiautomator", "dump", "/sdcard/ui.xml")
    sh("adb", "pull", "/sdcard/ui.xml", os.path.join(OUT, f"ui-{tag}.xml"))
    path = os.path.join(OUT, f"ui-{tag}.xml")
    if not os.path.exists(path):
        return []
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError:
        return []
    nodes = []
    for n in root.iter("node"):
        text = (n.get("text") or "").strip()
        desc = (n.get("content-desc") or "").strip()
        label = text or desc
        bounds = n.get("bounds") or ""
        m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", bounds)
        if not m:
            continue
        x1, y1, x2, y2 = map(int, m.groups())
        nodes.append({"label": label, "cx": (x1 + x2) // 2, "cy": (y1 + y2) // 2,
                      "pkg": n.get("package"), "clickable": n.get("clickable") == "true"})
    return nodes


def screen(tag):
    with open(os.path.join(OUT, f"walk-{tag}.png"), "wb") as f:
        f.write(sh("adb", "exec-out", "screencap", "-p").stdout.encode("latin-1", "ignore"))


def main():
    os.makedirs(OUT, exist_ok=True)
    sh("adb", "shell", "monkey", "-p", PKG, "-c", "android.intent.category.LAUNCHER", "1")
    time.sleep(12)
    log = []

    for step in range(MAX_STEPS):
        tag = f"{step:02d}"
        nodes = dump_ui(tag)
        texts = [n["label"] for n in nodes if n["label"]]
        joined = " | ".join(texts).lower()
        screen(tag)
        log.append(f"--- step {tag} ---\n{joined[:1500]}")

        if any(re.search(p, joined) for p in CONSENT_PATTERNS):
            log.append("STOP: consent/terms screen detected, not accepting")
            break
        if any(re.search(p, joined) for p in STOP_PATTERNS):
            log.append("STOP: phone number / sign-in screen detected")
            break

        target = None
        for want in TAP_PRIORITY:
            for n in nodes:
                if n["label"] and want == n["label"].strip().lower():
                    target = n
                    break
            if target:
                break
        if target is None:
            for want in TAP_PRIORITY:
                for n in nodes:
                    if n["label"] and want in n["label"].strip().lower():
                        target = n
                        break
                if target:
                    break
        if target is None:
            log.append("no known button found; stopping")
            break

        log.append(f"tap '{target['label']}' at {target['cx']},{target['cy']}")
        sh("adb", "shell", "input", "tap", str(target["cx"]), str(target["cy"]))
        time.sleep(6)

    with open(os.path.join(OUT, "walk-log.txt"), "w") as f:
        f.write("\n".join(log))
    sh("adb", "shell", "dumpsys", "activity", "top")
    with open(os.path.join(OUT, "walk-dumpsys-top.txt"), "wb") as f:
        f.write(sh("adb", "shell", "dumpsys", "activity", "top").stdout.encode())
    with open(os.path.join(OUT, "logcat.txt"), "wb") as f:
        f.write(sh("adb", "logcat", "-d", "-v", "threadtime").stdout.encode())


if __name__ == "__main__":
    main()
