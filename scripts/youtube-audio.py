#!/usr/bin/env python3
"""YouTube audio diagnostic.

Opens a video, plays it for ~30s, and captures what the media stack does:
which decoder/codec is selected, whether AudioTrack is created, and any
audio errors in logcat. Read-only: nothing is rebuilt or patched.
"""
import os, re, subprocess, time
import xml.etree.ElementTree as ET

OUT = os.environ.get("OUT_DIR", "out")
PKG = os.environ.get("YT_PACKAGE", "com.google.android.youtube")
VIDEO = os.environ.get("YT_VIDEO", "https://www.youtube.com/watch?v=aqz-KE-bpKQ")

AUDIO_GREP = ("audiotrack|audiomanager|audiofocus|audio_focus|mediaaudioplayer|mediacodec|media_codec|"
              "omx|c2\\.|ccodec|decoder|opus|vorbis|aac|mp4a|exoplayer|media3|"
              "audioflinger|audio_hw|audiopolicy|sabr|videoplayback|playback")
ERR_GREP = "error|fail|exception|unable|cannot|no audio|not supported|unsupported|fallback|retry"


def sh(*a):
    return subprocess.run(a, capture_output=True, text=True)


def shb(*a):
    return subprocess.run(a, capture_output=True).stdout


def shot(tag):
    with open(f"{OUT}/yt-{tag}.png", "wb") as f:
        f.write(shb("adb", "exec-out", "screencap", "-p"))


def nodes(tag):
    sh("adb", "shell", "uiautomator", "dump", "/sdcard/ui.xml")
    sh("adb", "pull", "/sdcard/ui.xml", f"{OUT}/yt-ui-{tag}.xml")
    p = f"{OUT}/yt-ui-{tag}.xml"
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
        })
    return out


def blob_of(ns):
    return " | ".join(x for x in ((n["text"] or n["desc"]) for n in ns) if x)


def tap(n, log, label="", pause=4):
    log.append(f"tap {label} '{n['text'] or n['desc']}' @ {n['cx']},{n['cy']}")
    sh("adb", "shell", "input", "tap", str(n["cx"]), str(n["cy"]))
    time.sleep(pause)


def main():
    os.makedirs(OUT, exist_ok=True)
    log = []
    sh("adb", "logcat", "-c")
    time.sleep(2)
    log.append("opening " + VIDEO)
    sh("adb", "shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", VIDEO, PKG)
    time.sleep(12)

    ns = nodes("s00")
    shot("s00")
    blob = blob_of(ns)
    log.append("[s00] " + blob[:800])

    # first-run consent screen: reject rather than accept
    if re.search(r"before you continue|accept all|reject all", blob, re.I):
        rej = next((n for n in ns if re.search(r"reject all|no thanks|decline", n["text"] + " " + n["desc"], re.I)), None)
        if rej:
            tap(rej, log, "reject-consent", pause=8)
            ns = nodes("s01")
            shot("s01")
            log.append("[s01] " + blob_of(ns)[:800])
        else:
            log.append("consent screen without a reject option")

    # if a play button is visible, press it
    play = next((n for n in ns if re.search(r"^(play|play video)$", (n["text"] or n["desc"]).strip(), re.I)), None)
    if play:
        tap(play, log, "play", pause=5)

    # let it play and sample the media stack
    for i, wait in enumerate([8, 8, 8, 8]):
        time.sleep(wait)
        tag = f"play{i}"
        shot(tag)
        log.append(f"[{tag}] screen: " + blob_of(nodes(tag))[:300])
        d = sh("adb", "shell", "dumpsys", "media.player").stdout
        with open(f"{OUT}/yt-mediaplayer-{tag}.txt", "w") as f:
            f.write(d)
        tracks = re.findall(r"(AudioTrack[^\n]*|audio/[^\s,]*|codec[^\n]{0,80})", d)
        log.append(f"[{tag}] media.player hits: {len(tracks)}")

    # audio-focused logcat
    full = sh("adb", "logcat", "-d", "-v", "threadtime").stdout
    with open(f"{OUT}/yt-logcat-full.txt", "w") as f:
        f.write(full)
    lines = [ln for ln in full.splitlines() if re.search(AUDIO_GREP, ln, re.I)]
    with open(f"{OUT}/yt-logcat-audio.txt", "w") as f:
        f.write("\n".join(lines))
    errs = [ln for ln in lines if re.search(ERR_GREP, ln, re.I)]
    with open(f"{OUT}/yt-logcat-audio-errors.txt", "w") as f:
        f.write("\n".join(errs))
    log.append(f"audio-related log lines: {len(lines)}; of those error-ish: {len(errs)}")

    for name, cmd in (("audio_flinger", ["dumpsys", "media.audio_flinger"]),
                      ("audio", ["dumpsys", "audio"]),
                      ("media_codec", ["dumpsys", "media.codec"]),
                      ("media_metrics", ["dumpsys", "media.metrics"])):
        with open(f"{OUT}/yt-dumpsys-{name}.txt", "wb") as f:
            f.write(shb("adb", "shell", *cmd))

    with open(f"{OUT}/yt-log.txt", "w") as f:
        f.write("\n".join(log))
    with open(f"{OUT}/yt-final-ui.txt", "w") as f:
        f.write(blob_of(nodes("final")))
    shot("final")


if __name__ == "__main__":
    main()
