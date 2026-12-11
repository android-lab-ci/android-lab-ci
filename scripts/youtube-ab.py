#!/usr/bin/env python3
"""YouTube audio-only A/B/A measurement.

The audio-only control lives in the PLAYER's gear sheet (top-left of the
video), not in app settings. Sequence:

  1. open the video, let it settle, measure 60s   -> baseline
  2. gear -> "Audio only" -> force-stop -> reopen -> measure 60s
  3. gear -> "Audio only" (off) -> force-stop -> reopen -> measure 60s

Each measurement records network bytes/sec from /proc/net/dev plus the live
decoder list from dumpsys media.codec, and the itags seen in logcat.
"""
import json, os, re, subprocess, time
import xml.etree.ElementTree as ET

OUT = os.environ.get("OUT_DIR", "out")
PKG = os.environ.get("YT_PACKAGE", "app.morphe.android.youtube")
VIDEO = os.environ.get("YT_VIDEO", "https://www.youtube.com/watch?v=aqz-KE-bpKQ")
WINDOW = int(os.environ.get("YT_WINDOW", "60"))

BOT_CHECK = re.compile(r"(confirm you'?re not a bot|sign in to confirm|unusual traffic)", re.I)
AUDIO_ROW = re.compile(r"(audio[- ]?only|only audio|صوت فقط|الصوت فقط|صوت بس)", re.I)
GEAR = re.compile(r"(settings|quality|more options|gear|خيارات)", re.I)


def sh(*a):
    r = subprocess.run(a, capture_output=True)
    return subprocess.CompletedProcess(
        r.args, r.returncode,
        (r.stdout or b"").decode("utf-8", "replace"),
        (r.stderr or b"").decode("utf-8", "replace"))


def shb(*a):
    return subprocess.run(a, capture_output=True).stdout


def shot(tag):
    with open(f"{OUT}/ab-{tag}.png", "wb") as f:
        f.write(shb("adb", "exec-out", "screencap", "-p"))


def nodes(tag):
    sh("adb", "shell", "uiautomator", "dump", "/sdcard/ui.xml")
    p = f"{OUT}/ab-ui-{tag}.xml"
    sh("adb", "pull", "/sdcard/ui.xml", p)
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
            "rid": n.get("resource-id") or "",
            "clickable": n.get("clickable") == "true",
            "cx": (x1 + x2) // 2, "cy": (y1 + y2) // 2,
            "y1": y1, "x1": x1,
        })
    return out


def blob_of(ns):
    return " | ".join(x for x in ((n["text"] or n["desc"]) for n in ns) if x)


def tap_at(x, y, log, label):
    log.append(f"tap {label} @ {x},{y}")
    sh("adb", "shell", "input", "tap", str(x), str(y))
    time.sleep(3)


def tap_node(n, log, label):
    tap_at(n["cx"], n["cy"], log, f"{label} '{(n['text'] or n['desc'])[:30]}'")


def rx_bytes():
    txt = sh("adb", "shell", "cat", "/proc/net/dev").stdout
    total = 0
    for line in txt.splitlines():
        if ":" not in line:
            continue
        iface, rest = line.split(":", 1)
        if iface.strip() == "lo":
            continue
        parts = rest.split()
        if parts:
            try:
                total += int(parts[0])
            except ValueError:
                pass
    return total


def measure(tag, seconds, log):
    start = rx_bytes()
    time.sleep(seconds)
    end = rx_bytes()
    delta = end - start
    rate = delta / float(seconds)
    log.append(f"[{tag}] rx delta={delta} over {seconds}s -> {rate/1024:.1f} KiB/s ({rate*8/1e6:.2f} Mbps)")
    shot(tag)
    codec = sh("adb", "shell", "dumpsys", "media.codec").stdout
    with open(f"{OUT}/ab-codec-{tag}.txt", "w") as f:
        f.write(codec)
    active = sorted(set(re.findall(r"(?m)^\s*name:\s*(\S+)", codec)))
    log.append(f"[{tag}] codec instances: {active[:12]}")
    return {"tag": tag, "seconds": seconds, "rx_bytes": delta,
            "kib_per_s": round(rate / 1024, 1), "mbps": round(rate * 8 / 1e6, 2),
            "codecs": active[:12]}


def itags(tag, log):
    txt = sh("adb", "logcat", "-d", "-v", "brief").stdout
    hits = sorted(set(re.findall(r"(?i)itag[ =:\"'](\d{2,3})", txt)))
    with open(f"{OUT}/ab-itags-{tag}.txt", "w") as f:
        f.write("itags: " + ",".join(hits) + "\n\n")
        f.write("\n".join([ln for ln in txt.splitlines() if re.search(r"sabr|videoplayback|itag", ln, re.I)][-40:]))
    log.append(f"[{tag}] itags: {hits}")
    return hits


def open_video(log, tag):
    # launch the app itself first, then hand it the deep link restricted to the package
    sh("adb", "shell", "monkey", "-p", PKG, "-c", "android.intent.category.LAUNCHER", "1")
    time.sleep(8)
    sh("adb", "shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", VIDEO, "-p", PKG)
    time.sleep(14)
    ns = nodes(tag)
    shot(tag)
    blob = blob_of(ns)
    log.append(f"[{tag}] {blob[:500]}")
    if BOT_CHECK.search(blob):
        return "bot", ns
    if re.search(r"before you continue|accept all", blob, re.I):
        rej = next((n for n in ns if re.search(r"reject all|decline|no thanks", n["text"] + " " + n["desc"], re.I)), None)
        if rej:
            tap_node(rej, log, "reject-consent")
            time.sleep(6)
            ns = nodes(tag + "-consent")
            shot(tag + "-consent")
    # the app fires a morphe.software intent on start which hands the screen to Chrome;
    # clear Chrome's first run once, shove Chrome away, then bring the player back
    for guard in range(6):
        top = sh("adb", "shell", "dumpsys", "activity", "activities").stdout
        m = re.search(r"mResumedActivity.*?(\S+/\S+)", top)
        current = m.group(1) if m else "unknown"
        log.append(f"foreground after launch: {current}")
        if PKG in current:
            break
        if "chrome" in current.lower():
            cn = nodes(tag + f"-chrome{guard}")
            shot(tag + f"-chrome{guard}")
            log.append(f"[chrome{guard}] " + blob_of(cn)[:300])
            acc = next((n for n in cn if re.search(
                r"accept & continue|accept and continue|use without an account|no thanks|not now|skip|got it",
                n["text"], re.I)), None)
            if acc:
                tap_node(acc, log, "chrome-dismiss")
                time.sleep(6)
                continue
            sh("adb", "shell", "am", "force-stop", "com.android.chrome")
            time.sleep(2)
        sh("adb", "shell", "input", "keyevent", "4")
        time.sleep(2)
        sh("adb", "shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", VIDEO, "-p", PKG)
        time.sleep(10)
        ns = nodes(tag + f"-regain{guard}")
        shot(tag + f"-regain{guard}")

    play = next((n for n in ns if re.search(r"^play( video)?$", (n["text"] or n["desc"]).strip(), re.I)), None)
    if play:
        tap_node(play, log, "play")
        time.sleep(4)
    return "ok", ns


def open_gear(log, tag):
    """Tap the video to show controls, then tap the gear; return the sheet nodes."""
    tap_at(540, 700, log, "show-controls")
    time.sleep(2)
    ns = nodes(tag + "-controls")
    shot(tag + "-controls")
    log.append(f"[{tag}-controls] {blob_of(ns)[:600]}")
    log.append(f"[{tag}-controls] clickable: " +
               "; ".join(f"{(n['text'] or n['desc'])[:22]}@{n['cx']},{n['cy']}"
                         for n in ns if n["clickable"])[:600])
    gear = next((n for n in ns if n["clickable"] and GEAR.search(n["text"] + " " + n["desc"])
                 and n["cy"] < 600 and n["cx"] < 600), None)
    if gear is None:
        gear = next((n for n in ns if n["clickable"] and GEAR.search(n["text"] + " " + n["desc"])), None)
    if gear is None:
        log.append("gear icon not found in the control overlay")
        return []
    tap_node(gear, log, "gear")
    time.sleep(3)
    sheet = nodes(tag + "-sheet")
    shot(tag + "-sheet")
    log.append(f"[{tag}-sheet] {blob_of(sheet)[:700]}")
    return sheet


def tap_audio_row(sheet, log):
    row = next((n for n in sheet if AUDIO_ROW.search(n["text"] + " " + n["desc"])), None)
    if row is None:
        log.append("audio-only row not present in the gear sheet")
        return False
    tap_node(row, log, "audio-only-row")
    time.sleep(4)
    return True


def main():
    os.makedirs(OUT, exist_ok=True)
    log = []
    res = {"video": VIDEO, "package": PKG, "window": WINDOW}

    # the modded build ships as app.morphe.android.youtube; the google_apis image
    # also carries a stock com.google.android.youtube that must not swallow the link
    sh("adb", "shell", "pm", "disable-user", "--user", "0", "com.google.android.youtube")
    log.append("disabled stock com.google.android.youtube")
    # Chrome stays installed: the app fires a morphe.software intent on start and
    # needs a handler. We dismiss Chrome's first run once, then push it out of the way.
    sh("adb", "shell", "pm", "enable", "com.android.chrome")
    log.append("chrome left enabled")
    # network must actually work before we measure anything
    net_ok = False
    for attempt in range(3):
        probe = sh("adb", "shell",
                   "toybox wget -q -O - http://clients3.google.com/generate_204 2>&1 | head -c 200")
        out = (probe.stdout or "").strip()
        log.append(f"http probe attempt {attempt + 1}: rc={probe.returncode} out={out[:120]!r}")
        if probe.returncode == 0 and ("204" in out or out == ""):
            net_ok = True
            break
        sh("adb", "shell", "svc", "wifi", "enable")
        time.sleep(10)
    if not net_ok:
        nc = sh("adb", "shell",
                "printf 'GET /generate_204 HTTP/1.0\\r\\nHost: clients3.google.com\\r\\n\\r\\n' | nc clients3.google.com 80")
        log.append("nc fallback: " + (nc.stdout or nc.stderr or "")[:200].replace("\n", " "))
        net_ok = "204" in (nc.stdout or "")
    log.append(f"network_ok={net_ok}")
    log.append("ip route: " + sh("adb", "shell", "ip", "route").stdout.replace("\n", " ")[:300])
    if not net_ok:
        with open(f"{OUT}/yt-ab.json", "w") as f:
            json.dump({"network_ok": False, "note": "no working HTTP from the emulator"}, f, indent=2)
        with open(f"{OUT}/ab-log.txt", "w") as f:
            f.write("\n".join(log))
        return

    sh("adb", "logcat", "-c")
    time.sleep(2)

    state, ns = open_video(log, "home")
    if state == "bot":
        res["bot_check"] = True
        log.append("STOP: YouTube showed a bot check; not attempting to get around it")
        with open(f"{OUT}/yt-ab.json", "w") as f:
            json.dump(res, f, indent=2, ensure_ascii=False)
        with open(f"{OUT}/ab-log.txt", "w") as f:
            f.write("\n".join(log))
        return

    # post-install dialogs ("Restart required") and anything else that blocks the player
    for settle in range(8):
        sn = nodes(f"settle{settle}")
        shot(f"settle{settle}")
        log.append(f"[settle{settle}] " + blob_of(sn)[:300])
        rst = next((n for n in sn if re.fullmatch(r"restart", (n["text"] or "").strip(), re.I)), None)
        ign = next((n for n in sn if re.fullmatch(r"ignore", (n["text"] or "").strip(), re.I)), None)
        cont = next((n for n in sn if re.fullmatch(r"continue", (n["text"] or "").strip(), re.I)
                     and re.search(r"battery|optimiz", blob_of(sn), re.I)), None)
        if cont:
            tap_node(cont, log, "allow-battery-optimization-change")
            time.sleep(6)
            continue
        deny = next((n for n in sn if re.fullmatch(r"deny|don'?t allow|no thanks", (n["text"] or "").strip(), re.I)), None)
        if deny:
            tap_node(deny, log, "deny-background-prompt")
            time.sleep(6)
            continue
        if ign:
            tap_node(ign, log, "ignore-microg-warning")
            time.sleep(6)
            continue
        if rst:
            tap_node(rst, log, "restart-app")
            time.sleep(14)
            continue
        break

    for redo in range(2):
        sh("adb", "shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", VIDEO, "-p", PKG)
        time.sleep(12)
        rn = nodes(f"deeplink{redo}")
        shot(f"deeplink{redo}")
        rb = blob_of(rn)
        log.append(f"[deeplink{redo}] " + rb[:400])
        if not re.search(r"shorts.*subscriptions|home.*shorts", rb, re.I | re.S):
            break

    top = sh("adb", "shell", "dumpsys", "activity", "activities").stdout
    m = re.search(r"mResumedActivity.*?(\S+/\S+)", top)
    if not m or PKG not in m.group(1):
        log.append(f"ABORT: player never reached the foreground (top={m.group(1) if m else 'unknown'})")
        with open(f"{OUT}/ab-logcat-at-abort.txt", "wb") as f:
            f.write(shb("adb", "logcat", "-d", "-v", "threadtime"))
        with open(f"{OUT}/ab-log.txt", "w") as f:
            f.write("\n".join(log))
        with open(f"{OUT}/yt-ab.json", "w") as f:
            json.dump({"player_foreground": False, "log": log[-6:]}, f, indent=2)
        return

    time.sleep(8)
    res["baseline"] = measure("baseline", WINDOW, log)
    res["baseline_itags"] = itags("baseline", log)

    # --- switch audio only ON ---
    sheet = open_gear(log, "on")
    turned_on = tap_audio_row(sheet, log) if sheet else False
    res["turned_on"] = turned_on
    if turned_on:
        ns2 = nodes("on-after")
        shot("on-after")
        log.append("[on-after] " + blob_of(ns2)[:400])
        sh("adb", "shell", "am", "force-stop", PKG)
        time.sleep(3)
        sh("adb", "shell", "logcat", "-c")
        open_video(log, "audioonly")
        time.sleep(8)
        res["audio_only"] = measure("audioonly", WINDOW, log)
        res["audio_only_itags"] = itags("audioonly", log)

        # --- switch audio only OFF again (control run) ---
        sheet2 = open_gear(log, "off")
        turned_off = tap_audio_row(sheet2, log) if sheet2 else False
        res["turned_off"] = turned_off
        if turned_off:
            sh("adb", "shell", "am", "force-stop", PKG)
            time.sleep(3)
            sh("adb", "shell", "logcat", "-c")
            open_video(log, "restored")
            time.sleep(8)
            res["restored"] = measure("restored", WINDOW, log)
            res["restored_itags"] = itags("restored", log)

    with open(f"{OUT}/yt-ab.json", "w") as f:
        json.dump(res, f, indent=2, ensure_ascii=False)
    with open(f"{OUT}/ab-log.txt", "w") as f:
        f.write("\n".join(log))
    with open(f"{OUT}/ab-logcat.txt", "wb") as f:
        f.write(shb("adb", "logcat", "-d", "-v", "threadtime"))


if __name__ == "__main__":
    main()
