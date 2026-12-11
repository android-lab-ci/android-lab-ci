#!/usr/bin/env python3
"""Drive Truecaller's first-run wizard to the phone-number screen, enter the
given number with country code +20, request SMS verification, and STOP at the
code-entry screen. Never types a code, never accepts terms."""
import os, re, subprocess, time
import xml.etree.ElementTree as ET

OUT = os.environ.get("OUT_DIR", "out")
PKG = os.environ.get("PACKAGE_NAME", "com.truecaller")
PHONE = os.environ.get("PHONE_NATIONAL", "1201353906")
COUNTRY = os.environ.get("PHONE_COUNTRY", "Egypt")

STOP_RE = [r"enter the code", r"verification code", r"we sent", r"enter code",
           r"6-digit", r"digits"]
CONSENT_RE = [r"\bagree\b", r"\baccept\b", r"i consent", r"terms of service"]


def sh(*a):
    return subprocess.run(a, capture_output=True, text=True)


def shb(*a):
    return subprocess.run(a, capture_output=True).stdout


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
        b = n.get("bounds") or ""
        m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", b)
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


def shot(tag):
    with open(f"{OUT}/login-{tag}.png", "wb") as f:
        f.write(shb("adb", "exec-out", "screencap", "-p"))


def tap(n, log, tag, pause=4):
    log.append(f"tap {n['text'] or n['desc'] or n['cls']} @ {n['cx']},{n['cy']}")
    sh("adb", "shell", "input", "tap", str(n["cx"]), str(n["cy"]))
    time.sleep(pause)


def main():
    os.makedirs(OUT, exist_ok=True)
    log = []
    sh("adb", "shell", "monkey", "-p", PKG, "-c", "android.intent.category.LAUNCHER", "1")
    time.sleep(12)

    # Phase 1: wizard
    for step in range(8):
        ns = nodes(f"w{step}")
        blob = " | ".join((n["text"] or n["desc"]) for n in ns).lower()
        shot(f"w{step}")
        log.append(f"[wizard {step}] {blob[:800]}")
        if any(re.search(p, blob) for p in CONSENT_RE):
            log.append("STOP: consent screen in wizard")
            break
        if "phone" in blob or "sign in" in blob:
            log.append("reached phone/sign-in area")
            break
        moved = False
        for want in ["get started", "english", "continue", "next", "got it", "allow"]:
            for n in ns:
                lab = (n["text"] or n["desc"]).strip().lower()
                if lab == want:
                    tap(n, log, f"w{step}"); moved = True; break
            if moved:
                break
        if not moved:
            log.append("no wizard button; stopping phase 1")
            break

    # Phase 2: country
    ns = nodes("p0")
    blob = " | ".join((n["text"] or n["desc"]) for n in ns).lower()
    log.append(f"[phone screen] {blob[:800]}")
    shot("p0")

    cc = [n for n in ns if n["clickable"] and re.match(r"^(\+\d{1,4}|[A-Z]{2})$", (n["text"] or "").strip())]
    if cc:
        tap(cc[0], log, "cc")
        time.sleep(2)
        ns2 = nodes("cc-list")
        blob2 = " | ".join((n["text"] or n["desc"]) for n in ns2).lower()
        log.append(f"[country list] {blob2[:600]}")
        shot("cc-list")
        search = [n for n in ns2 if "edittext" in n["cls"].lower()]
        if search:
            tap(search[0], log, "cc-search", pause=2)
            sh("adb", "shell", "input", "text", COUNTRY)
            time.sleep(3)
            ns3 = nodes("cc-search")
            shot("cc-search")
            pick = [n for n in ns3 if (n["text"] or "").lower().startswith(COUNTRY.lower())]
            if pick:
                tap(pick[0], log, "cc-pick")
            else:
                log.append("no Egypt row after search")
        else:
            log.append("no search field in country list")
    else:
        log.append("no country selector found; assuming default")

    # Phase 3: number field
    ns = nodes("p1")
    shot("p1")
    blob = " | ".join((n["text"] or n["desc"]) for n in ns).lower()
    log.append(f"[after country] {blob[:600]}")
    fields = [n for n in ns if "edittext" in n["cls"].lower()]
    if fields:
        tap(fields[0], log, "num-field", pause=2)
        sh("adb", "shell", "input", "text", PHONE)
        time.sleep(3)
        shot("num-entered")
        log.append(f"typed national number {PHONE}")
    else:
        log.append("no edit field found for the number")

    # Phase 4: submit
    ns = nodes("p2")
    shot("p2")
    btn = None
    for want in ["continue", "next", "verify", "get started", "send", "confirm"]:
        for n in ns:
            lab = (n["text"] or n["desc"]).strip().lower()
            if lab == want or lab.startswith(want):
                btn = n; break
        if btn:
            break
    if btn:
        tap(btn, log, "submit", pause=8)
    else:
        log.append("no submit button found")

    # Phase 5: SMS choice if offered
    ns = nodes("p3")
    shot("p3")
    blob = " | ".join((n["text"] or n["desc"]) for n in ns).lower()
    log.append(f"[after submit] {blob[:800]}")
    if "sms" in blob and ("call" in blob or "voice" in blob):
        for n in ns:
            lab = (n["text"] or n["desc"]).lower()
            if "sms" in lab or "text message" in lab:
                tap(n, log, "sms-choice", pause=6); break

    # Phase 6: final state
    ns = nodes("final")
    shot("final")
    blob = " | ".join((n["text"] or n["desc"]) for n in ns if (n["text"] or n["desc"]))
    log.append(f"[final] {blob[:1200]}")

    with open(f"{OUT}/login-log.txt", "w") as f:
        f.write("\n".join(log))
    with open(f"{OUT}/login-final-ui.txt", "w") as f:
        f.write(blob)
    with open(f"{OUT}/login-dumpsys-top.txt", "wb") as f:
        f.write(sh("adb", "shell", "dumpsys", "activity", "top").stdout.encode())
    with open(f"{OUT}/logcat.txt", "wb") as f:
        f.write(sh("adb", "logcat", "-d", "-v", "threadtime").stdout.encode())


if __name__ == "__main__":
    main()
