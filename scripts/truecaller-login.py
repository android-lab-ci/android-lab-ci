#!/usr/bin/env python3
"""Wizard -> country Egypt -> phone number -> SMS -> STOP at code entry.

Rules baked in:
  * The welcome-screen footer ("By tapping 'Get started', you accept our
    Terms...") is caption text, NOT a consent gate. We tap Get started past it.
  * The system dialog "Set Truecaller as your default caller ID & spam app?"
    is DECLINED (No / Not now / Cancel, else BACK). The emulator's default
    dialer is never changed.
  * A real in-app consent button (Agree / Accept / I agree) is never tapped:
    we stop and log it instead.
  * No verification code is ever typed.
"""
import os, re, subprocess, time
import xml.etree.ElementTree as ET

OUT = os.environ.get("OUT_DIR", "out")
PKG = os.environ.get("PACKAGE_NAME", "com.truecaller")
PHONE = os.environ.get("PHONE_NATIONAL", "1201353906")
COUNTRY = os.environ.get("PHONE_COUNTRY", "Egypt")

# a genuine code-entry screen: asks for the code / offers a resend
CODE_SCREEN = re.compile(r"(enter the \d+[- ]?digit code|enter the code|enter code|"
                         r"resend (code|sms)|didn'?t get the code|\d-digit code)", re.I)
CONSENT_BTN = re.compile(r"^(i agree|agree|accept|accept all|i accept)$", re.I)
# system default-app dialog
DEFAULT_Q = re.compile(r"(as your default|default caller id|default phone app)", re.I)
DECLINE_BTN = re.compile(r"^(no|not now|cancel|deny|no thanks|no, thanks|skip)$", re.I)
AFFIRM_BTN = re.compile(r"^(set as default|ok|yes|allow|set)$", re.I)

TAP_LABELS = ["get started", "english (united states)", "english",
              "continue", "next", "allow", "allow all", "got it",
              "while using the app", "yes", "ok",
              "verify another way", "choose another method", "another way",
              "try another way", "more options", "use sms", "verify via sms"]
SUBMIT = re.compile(r"^(continue|next|verify|verify my number|send|send code|confirm|done)$", re.I)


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


def tap(n, log, label="", pause=4):
    log.append(f"tap {label or ''} '{n['text'] or n['desc'] or n['cls']}' @ {n['cx']},{n['cy']}")
    sh("adb", "shell", "input", "tap", str(n["cx"]), str(n["cy"]))
    time.sleep(pause)


def type_slow(s, log):
    log.append(f"typing {len(s)} chars one by one")
    for ch in s:
        sh("adb", "shell", "input", "text", ch)
        time.sleep(0.35)
    time.sleep(1)


def dismiss_default_dialog(ns, log):
    """If the system 'set as default caller ID' dialog is up, decline it."""
    blob = blob_of(ns)
    if not DEFAULT_Q.search(blob):
        return False
    neg = next((n for n in ns if n["clickable"] and DECLINE_BTN.match((n["text"] or n["desc"]).strip())), None)
    if neg:
        tap(neg, log, "decline-default", pause=4)
    else:
        log.append("default-app dialog has no negative button; pressing BACK")
        sh("adb", "shell", "input", "keyevent", "4")
        time.sleep(3)
    return True


def main():
    os.makedirs(OUT, exist_ok=True)
    log = []
    number_entered = False
    sh("adb", "shell", "monkey", "-p", PKG, "-c", "android.intent.category.LAUNCHER", "1")
    time.sleep(15)

    idle = 0
    for step in range(30):
        tag = f"s{step:02d}"
        ns = nodes(tag)
        shot(tag)
        blob = blob_of(ns)
        log.append(f"[{tag}] {blob[:800]}")

        # 1. system default-app dialog -> always decline
        if dismiss_default_dialog(ns, log):
            continue

        # 2. genuine code-entry screen -> stop here
        if CODE_SCREEN.search(blob):
            log.append("STOP: code-entry screen reached")
            break

        # 3. real consent button -> stop, never accept
        cons = [n for n in ns if n["clickable"] and CONSENT_BTN.match((n["text"] or n["desc"]).strip())]
        if cons:
            log.append("STOP: in-app consent button present, not tapping it: " + (cons[0]["text"] or cons[0]["desc"]))
            break

        has_edit = any("edittext" in n["cls"].lower() for n in ns)
        lowered = blob.lower()

        # 4. phone-number screen
        phone_field = next((n for n in ns if n["rid"].endswith("phoneNumberEditText")), None)
        if phone_field and not number_entered:
            # a) country -> Egypt
            cc = next((n for n in ns if n["rid"].endswith("countryText")), None)
            if cc is not None and "egypt" not in (cc["text"] or "").lower():
                tap(cc, log, "country-selector", pause=5)
                ns2 = nodes(f"{tag}-cc")
                shot(f"{tag}-cc")
                log.append(f"[{tag}-cc] {blob_of(ns2)[:600]}")
                row = next((n for n in ns2 if n["clickable"] and "egypt" in (n["text"] or "").lower()
                            and "(+20)" in (n["text"] or "")), None)
                if row is None:
                    # try the search box
                    sb = next((n for n in ns2 if "search" in n["rid"].lower() and n["clickable"]), None)
                    if sb is not None:
                        tap(sb, log, "cc-search", pause=3)
                        type_slow(COUNTRY, log)
                        ns2 = nodes(f"{tag}-cc2")
                        shot(f"{tag}-cc2")
                        log.append(f"[{tag}-cc2] {blob_of(ns2)[:600]}")
                        row = next((n for n in ns2 if "egypt" in (n["text"] or "").lower()), None)
                if row is None:
                    log.append("Egypt row not found in country list; stopping")
                    break
                tap(row, log, "pick-egypt", pause=5)
                ns = nodes(f"{tag}-back")
                shot(f"{tag}-back")
                log.append(f"[{tag}-back] {blob_of(ns)[:600]}")

            # b) the number itself
            phone_field = next((n for n in ns if n["rid"].endswith("phoneNumberEditText")), None)
            if phone_field is None:
                log.append("number field gone after country step; stopping")
                break
            tap(phone_field, log, "number-field", pause=3)
            sh("adb", "shell", "input", "keyevent", "123")   # move to end
            for _ in range(24):
                sh("adb", "shell", "input", "keyevent", "67")  # delete anything prefilled
            time.sleep(1)
            type_slow(PHONE, log)
            number_entered = True
            shot(f"{tag}-typed")
            log.append(f"typed national number {PHONE}")
            ns = nodes(f"{tag}-after-type")
            shot(f"{tag}-after-type")
            log.append(f"[{tag}-after-type] {blob_of(ns)[:600]}")
            btn = next((n for n in ns if n["rid"].endswith("nextButton")), None)
            if btn is None:
                btn = next((n for n in ns if n["clickable"] and SUBMIT.match((n["text"] or n["desc"]).strip())), None)
            if btn is not None:
                tap(btn, log, "submit-number", pause=12)
            else:
                log.append("no submit button after typing; stopping")
                break
            continue

        # 5. SMS vs voice call -> always SMS (only on a real verification screen)
        on_verify_screen = ("verif" in lowered or "one-time" in lowered) and "get started" not in lowered
        sms_btn = None
        if on_verify_screen:
            cands = [n for n in ns
                     if n["clickable"]
                     and re.search(r"\bsms\b", ((n["text"] or "") + " " + (n["desc"] or "")).lower())
                     and len((n["text"] or n["desc"])) <= 40]
            sms_btn = cands[0] if cands else None
        if sms_btn:
            tap(sms_btn, log, "choose-sms", pause=10)
            continue
        if on_verify_screen and ("call" in lowered or "voice" in lowered):
            log.append("verification screen shows a voice-call option; SMS button not found, not tapping the call option")

        # 6. generic forward navigation
        moved = False
        for want in TAP_LABELS:
            for n in ns:
                lab = (n["text"] or n["desc"]).strip().lower()
                if n["clickable"] and (lab == want or lab.startswith(want)):
                    tap(n, log, f"{tag}-nav", pause=5)
                    moved = True
                    break
            if moved:
                break
        if not moved:
            # waiting screen (e.g. automatic missed-call check): wait it out, don't give up
            idle += 1
            if idle > 8:
                log.append("no known action after 8 waits; stopping")
                break
            log.append(f"nothing tappable yet (wait {idle}/8); waiting 12s")
            time.sleep(12)

    time.sleep(3)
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
