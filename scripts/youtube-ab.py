#!/usr/bin/env python3
"""YouTube audio-only A/B measurement.

Baseline: play a long video, measure network bytes/sec for the YouTube uid
window plus the live decoder list, then look for the "audio only" setting,
turn it on, reload the video, and measure the same two things again.

Everything measured is written to yt-ab.json and the raw dumps are kept.
"""
import json, os, re, subprocess, time
import xml.etree.ElementTree as ET

OUT = os.environ.get("OUT_DIR", "out")
PKG = os.environ.get("YT_PACKAGE", "com.google.android.youtube")
VIDEO = os.environ.get("YT_VIDEO", "https://www.youtube.com/watch?v=jfKfPfyJRdk")
WINDOW = int(os.environ.get("YT_WINDOW", "60"))

BOT_CHECK = re.compile(r"(confirm you'?re not a bot|sign in to confirm|unusual traffic)", re.I)


def sh(*a):
    return subprocess.run(a, capture_output=True, text=True)


def shb(*a):
    return subprocess.run(a, capture_output=True).stdout


def shot(tag):
    with open(f"{OUT}/ab-{tag}.png", "wb") as f:
        f.write(shb("adb", "exec-out", "screencap", "-p"))


def nodes(tag, save=True):
    sh("adb", "shell", "uiautomator", "dump", "/sdcard/ui.xml")
    p = f"{OUT}/ab-ui-{tag}.xml"
    if save:
        sh("adb", "pull", "/sdcard/ui.xml", p)
    else:
        p = "/tmp/ui.xml"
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
            "cls": n.get("class") or "",
            "clickable": n.get("clickable") == "true",
            "cx": (x1 + x2) // 2, "cy": (y1 + y2) // 2,
        })
    return out


def blob_of(ns):
    return " | ".join(x for x in ((n["text"] or n["desc"]) for n in ns) if x)


def tap(n, log, label=""):
    log.append(f"tap {label} '{(n['text'] or n['desc'])[:40]}' @ {n['cx']},{n['cy']}")
    sh("adb", "shell", "input", "tap", str(n["cx"]), str(n["cy"]))
    time.sleep(4)


def rx_bytes():
    """Total received bytes across non-loopback interfaces."""
    txt = sh("adb", "shell", "cat", "/proc/net/dev").stdout
    total = 0
    for line in txt.splitlines():
        if ":" not in line:
            continue
        iface, rest = line.split(":", 1)
        iface = iface.strip()
        if iface == "lo":
            continue
        parts = rest.split()
        if parts:
            try:
                total += int(parts[0])
            except ValueError:
                pass
    return total


def uid_of(pkg):
    txt = sh("adb", "shell", "dumpsys", "package", pkg).stdout
    m = re.search(r"userId=(\d+)", txt)
    return m.group(1) if m else ""


def measure(tag, seconds, log):
    start = rx_bytes()
    time.sleep(seconds)
    end = rx_bytes()
    delta = end - start
    rate = delta / float(seconds)
    log.append(f"[{tag}] rx delta={delta} bytes over {seconds}s -> {rate/1024:.1f} KiB/s ({rate*8/1e6:.2f} Mbps)")
    shot(tag)
    codec = sh("adb", "shell", "dumpsys", "media.codec").stdout
    with open(f"{OUT}/ab-codec-{tag}.txt", "w") as f:
        f.write(codec)
    decoders = sorted(set(re.findall(r"(c2\.android\.[a-z0-9._-]+|OMX\.[A-Za-z0-9._-]+)", codec)))
    log.append(f"[{tag}] codecs mentioned in dumpsys: {decoders}")
    active = re.findall(r"(?m)^\s*name:\s*(\S+)", codec)
    log.append(f"[{tag}] active codec instances: {sorted(set(active))[:12]}")
    return {"tag": tag, "seconds": seconds, "rx_bytes": delta, "kib_per_s": round(rate / 1024, 1),
            "mbps": round(rate * 8 / 1e6, 2), "codecs": decoders, "active": sorted(set(active))[:12]}


def itags(log):
    txt = sh("adb", "logcat", "-d", "-v", "brief").stdout
    hits = sorted(set(re.findall(r"(?i)itag[ =:](\d{2,3})", txt)))
    sabr = [ln for ln in txt.splitlines() if re.search(r"sabr|videoplayback", ln, re.I)][-15:]
    with open(f"{OUT}/ab-itags.txt", "w") as f:
        f.write("itags: " + ",".join(hits) + "\n\n" + "\n".join(sabr))
    log.append(f"itags seen in logcat: {hits}")
    return hits


def main():
    os.makedirs(OUT, exist_ok=True)
    log = []
    result = {"video": VIDEO, "package": PKG}

    sh("adb", "logcat", "-c")
    time.sleep(2)
    uid = uid_of(PKG)
    result["uid"] = uid
    log.append(f"package {PKG} uid={uid}")

    sh("adb", "shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", VIDEO, PKG)
    time.sleep(15)
    ns = nodes("home")
    shot("home")
    blob = blob_of(ns)
    log.append("[home] " + blob[:700])

    if BOT_CHECK.search(blob):
        log.append("STOP: bot check shown by YouTube")
        result["bot_check"] = True
        with open(f"{OUT}/yt-ab.json", "w") as f:
            json.dump(result, f, indent=2, ensure_ascii=False)
        with open(f"{OUT}/ab-log.txt", "w") as f:
            f.write("\n".join(log))
        return

    # first-run consent
    if re.search(r"before you continue|accept all", blob, re.I):
        rej = next((n for n in ns if re.search(r"reject all|decline|no thanks", (n["text"] + " " + n["desc"]), re.I)), None)
        if rej:
            tap(rej, log, "reject-consent")
            time.sleep(8)
            ns = nodes("after-consent")
            shot("after-consent")
            log.append("[after-consent] " + blob_of(ns)[:500])

    play = next((n for n in ns if re.search(r"^play( video)?$", (n["text"] or n["desc"]).strip(), re.I)), None)
    if play:
        tap(play, log, "play")

    time.sleep(6)
    result["baseline"] = measure("baseline", WINDOW, log)
    result["baseline_itags"] = itags(log)

    # ---- look for the audio-only setting ----
    ns = nodes("before-settings")
    shot("before-settings")
    acct = next((n for n in ns if n["clickable"] and re.search(r"account|avatar|profile", (n["text"] + " " + n["desc"]), re.I)), None)
    if acct:
        tap(acct, log, "account")
        ns = nodes("account")
        shot("account")
        log.append("[account] " + blob_of(ns)[:700])
        st = next((n for n in ns if re.search(r"^settings$", (n["text"] or n["desc"]).strip(), re.I)), None)
        if st:
            tap(st, log, "settings")
            ns = nodes("settings")
            shot("settings")
            log.append("[settings] " + blob_of(ns)[:1200])
    else:
        log.append("no account/avatar button found on the player screen")

    # scan a few settings screens for anything audio-only-ish
    toggle = None
    for step in range(6):
        ns = nodes(f"set{step}")
        shot(f"set{step}")
        blob = blob_of(ns)
        log.append(f"[set{step}] {blob[:900]}")
        cand = next((n for n in ns if n["clickable"] and re.search(r"audio[- ]?only|audio only mode|صوت فقط|صوت بس", (n["text"] + " " + n["desc"]), re.I)), None)
        if cand:
            toggle = cand
            break
        more = next((n for n in ns if n["clickable"] and re.search(r"^(general|morphe|revanced|advanced|playback|player|data|quality)$", (n["text"] or n["desc"]).strip(), re.I)), None)
        if more:
            tap(more, log, f"open-{more['text']}")
            continue
        break

    result["toggle_found"] = bool(toggle)
    if toggle:
        tap(toggle, log, "audio-only-toggle")
        time.sleep(4)
        ns = nodes("after-toggle")
        shot("after-toggle")
        log.append("[after-toggle] " + blob_of(ns)[:700])
        # reload the video from scratch
        sh("adb", "shell", "am", "force-stop", PKG)
        time.sleep(3)
        sh("adb", "shell", "logcat", "-c")
        sh("adb", "shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", VIDEO, PKG)
        time.sleep(15)
        ns = nodes("audioonly-home")
        shot("audioonly-home")
        log.append("[audioonly-home] " + blob_of(ns)[:700])
        play2 = next((n for n in ns if re.search(r"^play( video)?$", (n["text"] or n["desc"]).strip(), re.I)), None)
        if play2:
            tap(play2, log, "play-audioonly")
        time.sleep(6)
        result["audio_only"] = measure("audioonly", WINDOW, log)
        result["audio_only_itags"] = itags(log)
    else:
        log.append("audio-only toggle not found in the screens we could reach")

    with open(f"{OUT}/yt-ab.json", "w") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
    with open(f"{OUT}/ab-log.txt", "w") as f:
        f.write("\n".join(log))
    with open(f"{OUT}/ab-logcat.txt", "wb") as f:
        f.write(shb("adb", "logcat", "-d", "-v", "threadtime"))


if __name__ == "__main__":
    main()
