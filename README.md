# android-lab-ci

A small CI harness that boots an Android emulator on GitHub Actions, optionally
installs an APK, launches it, and uploads the evidence (logcat, screenshots,
dumpsys output, UI dump) as a build artifact.

## What it runs

- `ubuntu-latest` runner with `/dev/kvm` enabled (udev rule)
- `reactivecircus/android-emulator-runner` with API 33, `google_apis`, `x86_64`, Pixel 5 profile
- `scripts/capture.sh`, which waits for boot, installs the APK if one is given,
  launches the package, takes screenshots, and writes dumpsys + logcat files to `out/`
- `out/` is uploaded as the `emulator-evidence` artifact

## Trigger it

Actions -> `android-emulator` -> Run workflow.

- `apk_url`: optional public URL of an APK to install
- `package_name`: package to launch after install (default `io.appium.android.apis`)

## Artifact contents

| File | What it is |
| --- | --- |
| `logcat.txt` | full threadtime logcat captured after launch |
| `screen-before.png`, `screen-after.png` | screenshots before install and after launch |
| `ui.xml` | uiautomator dump of the visible hierarchy |
| `dumpsys-activity.txt`, `dumpsys-window.txt`, `dumpsys-windows.txt` | activity/window state |
| `dumpsys-package.txt` | package manager state for the launched package |
| `dumpsys-meminfo.txt`, `getprop.txt`, `wm-size.txt` | device facts |
| `install.txt`, `launch.txt` | install and launch output |
