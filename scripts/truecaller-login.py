#!/usr/bin/env python3
"""Wizard -> country Egypt -> phone number -> SMS -> STOP at code entry.

Taps only navigation/system buttons. Never types a code, never accepts a
consent checkbox. Every step is screenshotted and its UI text logged.
"""
import os, re, subprocess, time
import xml.etree.ElementTree as ET

OUT = os.environ.get("OUT_DIR", "out")
PKG = os.environ.get("PACKAGE_NAME", "com.truecaller")
PHONE = os.environ.get("PHONE_NATIONAL", "1201353906")
COUNTRY = os.environ.get("PHONE_COUNTRY", "Egypt")

CODE_RE = re.compile(r"(enter the code|verification code|we sent|enter code|resend|\d-digit|digit code)", re.I)
CONSENT_BTN = re.compile(r"^(i agree|agree|accept|accept all|i accept)$", re.I)
TAP_LABELS = ["get started", "english", "english (united states)", "set as default",
              "continue", "next", "allow", "allow all", "got it", "ok", "while using the app"]
SUBMIT = re.compile(r"^(continue|next|verify|send|confirm|done)$", re.I)


def sh(*a):
    return subprocess.run(a, capture_output=True, text=True)


def shb(*a):
    return subprocess.run(a, capture_output=True).stdout


def shot(tag):
    with open(f"{OUT}/login-{tag}.png", "wb") as f:
        f.write(shb("adb", "exec-out", "screencap", "-p"))


def nodes(tag):
    sh("adb", "shell", "uiautomator", "dump", "/sdcard/ui.xml")
    sh("adb", "pull", "/sdcard/ui.xml", f"{OUT}/ui-{tag}.xml")
    p = f"{OUT}/ui-{tag}.xml"
    if not os.path.exists(p):
        return []
    try:
        root = ET.parse(p).getroot()
    except ET.ParseError:
        return []
    out = []
    for n in root.iter("node"):
        m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", n.get("bounds") or "")
        if not m:
            continue
        x1, y1, x2, y2 = map(int, m.groups())
        out.append({
            "text": (n.get("text") or "").strip(),
            "desc": (n.get("content-desc") or "").strip(),
            "cls": n.get("class") or "",
            "rid": n.get("resource-id") or "",
            "clickable": n.get("clickable") == "true",
            "cx": (x1 + x2) // 2, "cy": (y1 + y2) // 2,
        })
    return out


def blob_of(ns):
    return " | ".join(x for x in ((n["text"] or n["desc"]) for n in ns) if x)


def tap(n, log, pause=4):
    log.append(f"tap '{n['text'] or n['desc'] or n['cls']}' @ {n['cx']},{n['cy']}")
    sh("adb", "shell", "input", "tap", str(n["cx"]), str(n["cy"]))
    time.sleep(pause)


def main():
    os.makedirs(OUT, exist_ok=True)
    log = []
    number_entered = False
    sh("adb", "shell", "monkey", "-p", PKG, "-c", "android.intent.category.LAUNCHER", "1")
    time.sleep(12)

    for step in range(16):
        tag = f"s{step:02d}"
        ns = nodes(tag)
        shot(tag)
        blob = blob_of(ns)
        log.append(f"[{tag}] {blob[:700]}")

        if CODE_RE.search(blob):
            log.append("STOP: code-entry screen reached")
            break

        # consent button present -> stop, never accept
        cons = [n for n in ns if n["clickable"] and CONSENT_BTN.match((n["text"] or n["desc"]).strip())]
        if cons:
            log.append("STOP: consent button present, not tapping it")
            break

        has_edit = any("edittext" in n["cls"].lower() for n in ns)
        lowered = blob.lower()

        # phone screen with an empty number field
        if has_edit and not number_entered and ("phone" in lowered or "number" in lowered or "continue" in lowered):
            # country selector first
            cc = [n for n in ns if n["clickable"] and re.match(r"^(\+\d{1,4}|[A-Z]{2})$", (n["text"] or "").strip())]
            if cc and "+20" not in (cc[0]["text"] or ""):
                tap(cc[0], log, "cc", pause=3)
                ns2 = nodes(f"{tag}-cc")
                shot(f"{tag}-cc")
                log.append(f"[{tag}-cc] {blob_of(ns2)[:400]}")
                search = [n for n in ns2 if "edittext" in n["cls"].lower()]
                if search:
                    tap(search[0], log, "cc-search", pause=2)
                    sh("adb", "shell", "input", "text", COUNTRY)
                    time.sleep(3)
                    ns3 = nodes(f"{tag}-cc2")
                    shot(f"{tag}-cc2")
                    pick = [n for n in ns3 if (n["text"] or "").lower().startswith(COUNTRY.lower())]
                    if pick:
                        tap(pick[0], log, "cc-pick", pause=3)
                    else:
                        log.append("country row not found after search")
                        break
                else:
                    log.append("no search box in country list")
                    break
                ns = nodes(f"{tag}-back")
                shot(f"{tag}-back")
                log.append(f"[{tag}-back] {blob_of(ns)[:400]}")

            fields = [n for n in ns if "edittext" in n["cls"].lower()]
            if not fields:
                log.append("no number field after country step")
                break
            tap(fields[0], log, "num-field", pause=2)
            sh("adb", "shell", "input", "text", PHONE)
            number_entered = True
            time.sleep(3)
            shot(f"{tag}-typed")
            log.append(f"typed national number {PHONE}")
            ns = nodes(f"{tag}-after-type")
            shot(f"{tag}-after-type")
            log.append(f"[{tag}-after-type] {blob_of(ns)[:500]}")
            btn = next((n for n in ns if n["clickable"] and SUBMIT.match((n["text"] or n["desc"]).strip())), None)
            if btn:
                tap(btn, log, "submit", pause=8)
            else:
                log.append("no submit button after typing")
                break
            continue

        # SMS vs voice choice
        if "sms" in lowered and ("call" in lowered or "voice" in lowered):
            pick = next((n for n in ns if "sms" in ((n["text"] or n["desc"]).lower())), None)
            if pick:
                tap(pick, log, "sms", pause=6)
                continue

        # generic navigation
        moved = False
        for want in TAP_LABELS:
            for n in ns:
                lab = (n["text"] or n["desc"]).strip().lower()
                if n["clickable"] and (lab == want or lab.startswith(want)):
                    tap(n, log, f"{tag}-tap")
                    moved = True
                    break
            if moved:
                break
        if not moved:
            log.append("no known action; stopping")
            break

    ns = nodes("final")
    shot("final")
    final = blob_of(ns)
    with open(f"{OUT}/login-log.txt", "w") as f:
        f.write("\n".join(log))
    with open(f"{OUT}/login-final-ui.txt", "w") as f:
        f.write(final)
    with open(f"{OUT}/login-dumpsys-top.txt", "wb") as f:
        f.write(sh("adb", "shell", "dumpsys", "activity", "top").stdout.encode())
    with open(f"{OUT}/logcat.txt", "wb") as f:
        f.write(sh("adb", "logcat", "-d", "-v", "threadtime").stdout.encode())


if __name__ == "__main__":
    main()
