#!/usr/bin/env python3
"""Install-and-observe diagnostic for any freshly installed APK.

Finds the third-party package that looks like the app under test, launches it,
screenshots whatever appears, and saves every FATAL / AndroidRuntime / package
line from logcat. No accounts, no playback, no guessing.
"""
import os, re, subprocess, sys, time

OUT = os.environ.get("OUT_DIR", "out")
HINT = os.environ.get("PKG_HINT", "music")          # substring to find the package
PKG = os.environ.get("PACKAGE_NAME", "").strip()


def sh(*a):
    r = subprocess.run(a, capture_output=True)
    return (r.stdout or b"").decode("utf-8", "replace"), (r.stderr or b"").decode("utf-8", "replace"), r.returncode


def shb(*a):
    return subprocess.run(a, capture_output=True).stdout


def shot(tag):
    p = f"{OUT}/diag-{tag}.png"
    with open(p, "wb") as f:
        f.write(shb("adb", "exec-out", "screencap", "-p"))
    return p


def main():
    os.makedirs(OUT, exist_ok=True)
    log = []

    out, _, _ = sh("adb", "shell", "pm", "list", "packages", "-3", "-f")
    log.append("third-party packages:\n" + out.strip()[:2000])
    pkgs = []
    for line in out.splitlines():
        m = re.match(r"package:(.+)=(\S+)", line.strip())
        if m:
            pkgs.append((m.group(2), m.group(1)))
    cand = [p for p, _ in pkgs if HINT.lower() in p.lower()] if HINT else []
    if not cand and PKG:
        cand = [PKG]
    if not cand and pkgs:
        cand = [pkgs[-1][0]]
    if not cand:
        log.append("no candidate package found")
        with open(f"{OUT}/diag-log.txt", "w") as f:
            f.write("\n".join(log))
        return
    pkg = cand[0]
    log.append(f"package under test: {pkg}")

    out, _, _ = sh("adb", "shell", "dumpsys", "package", pkg)
    with open(f"{OUT}/diag-dumpsys-package.txt", "w") as f:
        f.write(out)
    for pat in (r"versionName=(\S+)", r"versionCode=(\d+)"):
        m = re.search(pat, out)
        log.append(f"{pat}: {m.group(1) if m else '?'}")

    sh("adb", "logcat", "-c")
    time.sleep(2)
    shot("before-launch")
    out, err, rc = sh("adb", "shell", "monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1")
    log.append(f"monkey rc={rc}\n{out.strip()[:500]}\n{err.strip()[:500]}")
    time.sleep(12)
    p1 = shot("after-launch")
    log.append("screenshot: " + p1)

    out, _, _ = sh("adb", "shell", "dumpsys", "activity", "top")
    m = re.search(r"ACTIVITY (\S+)", out)
    log.append("top activity: " + (m.group(1) if m else "unknown"))

    for i, wait in enumerate([10, 15]):
        time.sleep(wait)
        shot(f"after-{i}")

    full, _, _ = sh("adb", "logcat", "-d", "-v", "threadtime")
    with open(f"{OUT}/diag-logcat-full.txt", "w") as f:
        f.write(full)
    keep = [ln for ln in full.splitlines()
            if re.search(r"FATAL EXCEPTION|AndroidRuntime|E ActivityManager|Force finishing|"
                         + re.escape(pkg.split(".")[-1]), ln, re.I)]
    with open(f"{OUT}/diag-logcat-crash.txt", "w") as f:
        f.write("\n".join(keep))
    log.append(f"crash-ish logcat lines: {len(keep)}")
    log.append("\n".join(keep[:40]))

    out, _, _ = sh("adb", "shell", "dumpsys", "activity", "activities")
    with open(f"{OUT}/diag-activities.txt", "w") as f:
        f.write(out)

    with open(f"{OUT}/diag-log.txt", "w") as f:
        f.write("\n".join(log))
    print("\n".join(log[-15:]))


if __name__ == "__main__":
    main()
