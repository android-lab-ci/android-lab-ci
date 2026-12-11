#!/usr/bin/env python3
"""No-login probe: can we reach the call log without an account?

Never taps "Verify my number" and never starts a verification attempt.
Flow: welcome -> Get started -> decline default-dialer dialog -> dismiss the
"not a valid mobile number" notice -> on the phone-number screen look for a
way out (Skip / Later / Not now / close / back) -> then look at whatever the
app shows and report whether the seeded contacts appear as names.
"""
import os, re, subprocess, time
import xml.etree.ElementTree as ET

OUT = os.environ.get("OUT_DIR", "out")
PKG = os.environ.get("PACKAGE_NAME", "com.truecaller")

SEED_NAMES = ["Ahmed Mohamed", "Mona Said", "شركة النور", "Khaled Adel", "فاطمة علي"]

DEFAULT_Q = re.compile(r"(as your default|default caller id|default phone app)", re.I)
DECLINE_BTN = re.compile(r"^(no|not now|cancel|deny|no thanks|skip)$", re.I)
SKIP_RE = re.compile(r"^(skip|skip for now|later|maybe later|not now|remind me later|continue without|"
                     r"do it later|log in later|no thanks)$", re.I)
CLOSE_DESC = re.compile(r"(close|navigate up|back|dismiss|clear)", re.I)
NOTICE_OK = re.compile(r"^(ok|got it|dismiss)$", re.I)
CALLS_Q = re.compile(r"(calls|call log|recent|spam|blocklist|contacts)", re.I)


def sh(*a):
    return subprocess.run(a, capture_output=True, text=True)


def shb(*a):
    return subprocess.run(a, capture_output=True).stdout


def shot(tag):
    with open(f"{OUT}/skip-{tag}.png", "wb") as f:
        f.write(shb("adb", "exec-out", "screencap", "-p"))


def nodes(tag):
    sh("adb", "shell", "uiautomator", "dump", "/sdcard/ui.xml")
    sh("adb", "pull", "/sdcard/ui.xml", f"{OUT}/skip-ui-{tag}.xml")
    p = f"{OUT}/skip-ui-{tag}.xml"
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
            "pkg": n.get("package") or "",
            "clickable": n.get("clickable") == "true",
            "cx": (x1 + x2) // 2, "cy": (y1 + y2) // 2,
        })
    return out


def blob_of(ns):
    return " | ".join(x for x in ((n["text"] or n["desc"]) for n in ns) if x)


def tap(n, log, label="", pause=5):
    log.append(f"tap {label or ''} '{n['text'] or n['desc'] or n['cls']}' @ {n['cx']},{n['cy']}")
    sh("adb", "shell", "input", "tap", str(n["cx"]), str(n["cy"]))
    time.sleep(pause)


def main():
    os.makedirs(OUT, exist_ok=True)
    log = []
    sh("adb", "shell", "monkey", "-p", PKG, "-c", "android.intent.category.LAUNCHER", "1")
    time.sleep(15)

    reached_number_screen = False
    escaped = False

    for step in range(14):
        tag = f"s{step:02d}"
        ns = nodes(tag)
        shot(tag)
        blob = blob_of(ns)
        log.append(f"[{tag}] {blob[:800]}")

        # system default-app dialog -> decline
        if DEFAULT_Q.search(blob):
            neg = next((n for n in ns if n["clickable"] and DECLINE_BTN.match((n["text"] or n["desc"]).strip())), None)
            if neg:
                tap(neg, log, "decline-default", pause=4)
                continue
            sh("adb", "shell", "input", "keyevent", "4")
            log.append("default dialog: pressed BACK")
            time.sleep(3)
            continue

        # "not a valid mobile number" style notice -> dismiss, never retry
        if re.search(r"not a valid|invalid number|something went wrong", blob, re.I):
            ok = next((n for n in ns if n["clickable"] and NOTICE_OK.match((n["text"] or "").strip())), None)
            if ok:
                tap(ok, log, "dismiss-notice", pause=4)
                continue
            log.append("notice with no OK button; pressing BACK")
            sh("adb", "shell", "input", "keyevent", "4")
            time.sleep(3)
            continue

        on_number_screen = any(n["rid"].endswith("phoneNumberEditText") for n in ns)
        if on_number_screen:
            reached_number_screen = True
            # look for a way out that is NOT "Verify my number"
            cands = [n for n in ns if n["clickable"] and SKIP_RE.match((n["text"] or n["desc"]).strip())]
            cands += [n for n in ns if n["clickable"] and CLOSE_DESC.search(n["desc"] or "") and n["pkg"].startswith(PKG)]
            cands = [c for c in cands if "verify" not in ((c["text"] or "") + (c["desc"] or "")).lower()]
            log.append(f"phone screen: {len(cands)} possible exits -> " +
                       "; ".join(f"{(c['text'] or c['desc'])}@{c['cx']},{c['cy']}" for c in cands))
            if not cands:
                log.append("NO skip/close/back affordance on the phone-number screen")
                # last cheap check: does BACK get us anywhere, or does the app just close?
                for i in range(2):
                    sh("adb", "shell", "input", "keyevent", "4")
                    time.sleep(4)
                    nsi = nodes(f"back{i}")
                    shot(f"back{i}")
                    log.append(f"[back{i}] {blob_of(nsi)[:600]}")
                top = sh("adb", "shell", "dumpsys", "activity", "top").stdout
                m = re.search(r"ACTIVITY (\S+)", top)
                log.append("top activity after BACK: " + (m.group(1) if m else "unknown"))
                break
            tap(cands[0], log, "escape-number-screen", pause=8)
            ns = nodes(f"{tag}-after")
            shot(f"{tag}-after")
            log.append(f"[{tag}-after] {blob_of(ns)[:800]}")
            escaped = True
            break

        # generic forward navigation
        moved = False
        for want in ["get started", "allow", "allow all", "while using the app", "ok", "got it", "continue", "next"]:
            for n in ns:
                lab = (n["text"] or n["desc"]).strip().lower()
                if n["clickable"] and (lab == want or lab.startswith(want)):
                    tap(n, log, f"{tag}-nav", pause=5)
                    moved = True
                    break
            if moved:
                break
        if not moved:
            log.append("no known action on this screen")
            break

    # let whatever screen we landed on settle, then look for the call log
    time.sleep(5)
    for extra in range(3):
        ns = nodes(f"post{extra}")
        shot(f"post{extra}")
        blob = blob_of(ns)
        log.append(f"[post{extra}] {blob[:900]}")
        found = [nm for nm in SEED_NAMES if nm in blob]
        log.append(f"[post{extra}] seeded names visible: {found}")
        # try opening a Calls tab if one is offered
        tab = next((n for n in ns if n["clickable"] and re.match(r"^(calls|call log|recent)$",
                                                                (n["text"] or "").strip(), re.I)), None)
        if tab:
            tap(tab, log, "open-calls", pause=6)
            continue
        break

    ns = nodes("final")
    shot("final")
    final = blob_of(ns)
    log.append(f"reached_number_screen={reached_number_screen} escaped={escaped}")
    log.append("seeded names in final screen: " + ", ".join([nm for nm in SEED_NAMES if nm in final]))
    with open(f"{OUT}/skip-log.txt", "w") as f:
        f.write("\n".join(log))
    with open(f"{OUT}/skip-final-ui.txt", "w") as f:
        f.write(final)
    with open(f"{OUT}/logcat.txt", "wb") as f:
        f.write(sh("adb", "logcat", "-d", "-v", "threadtime").stdout.encode())


if __name__ == "__main__":
    main()
