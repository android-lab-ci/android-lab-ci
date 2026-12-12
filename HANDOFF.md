# Android lab — handoff

Self-serve Android test rig on GitHub Actions. Built to stop the user from having
to install every APK by hand.

Repo: https://github.com/android-lab-ci/android-lab-ci (public, code only, no APKs,
no releases). Account: android-lab-ci / jan25tahrer+gh@gmail.com.
Classic PAT: saved in the vault as "GitHub token (android lab CI)" and kept at
`/downloads/.ghtoken` (workspace box) and `~/.ghtoken` (tools box).

## What works

`.github/workflows/apk-lab.yml` boots a headless emulator, installs the APK,
launches it, and uploads screenshots + logcat + dumpsys as the `apk-evidence`
artifact.

Proven runs:

| run | what it proved |
| --- | --- |
| 48706546138 | emulator boots on ubuntu-latest with the KVM udev step |
| 48708116151 | API 30 installs and launches an arm-only APK via ARM translation |
| 48708555027 | API 33 runs a multi-ABI build |
| 48810135137 | microG 7.4.0 + modded YouTube reach the app UI |
| 48812808908 | the same build reaches the video player screen |
| 48894623947 | API 30 refuses a minSdk 32 APK: INSTALL_FAILED_OLDER_SDK |
| 48895295453 | API 33 installs it, then it dies: UnsatisfiedLinkError libelements.so |
| 48898150531 | a small APK with resources.arsc installs and renders |

## Running it

```bash
TOKEN=$(cat /downloads/.ghtoken)
curl -s -X POST -H "Authorization: Bearer $TOKEN" -H "Accept: application/vnd.github+json" \
  https://api.github.com/repos/android-lab-ci/android-lab-ci/actions/workflows/apk-lab.yml/dispatches \
  -d '{"ref":"main","inputs":{"apk_url":"https://host/file.apk","apk_md5":"<md5>","apk_size":"<bytes>","package_name":"<pkg>","wait_seconds":"45","walk":"diag","api_level":"33","target":"google_apis"}}'
```

Inputs:

- `apk_url` (required) — direct GET URL. `temp.sh` URLs are fetched with POST
  automatically. gofile does not work from this account.
- `apk_b64` — base64 of a small APK (< ~48 KB), used instead of downloading.
  Good for tiny test builds when no host is available.
- `apk_md5`, `apk_size` — verified before the emulator boots; a mismatch fails fast.
- `package_name` — package to launch.
- `walk` — `diag` (find the installed package, launch, screenshot, pull crash
  logcat), `login` / `skip` / `youtube` / `ytab` (older flows), `false` (just
  install + launch + capture).
- `api_level` — 30 (has ARM translation) or 33 (needs x86_64 libs).
- `target` — `google_apis` (has GMS) or `default` (AOSP, for microG).
- `microg_url` — optional MicroG APK installed before the main one; the script
  uninstalls any previous `app.revanced.android.gms` first.

Results: `GET /actions/runs/<id>/artifacts` then
`GET /actions/artifacts/<artifact_id>/zip`.

## Limits, confirmed the hard way

- No YouTube playback: Google answers with "Sign in to confirm you're not a bot"
  from GitHub's datacenter IPs. Two videos, same result. Do not try to route
  around it.
- No accounts of any kind: no Google sign-in, no phone verification.
- No ARM emulator: macOS runners are never provisioned for this account (two
  attempts ended cancelled with zero steps and no runner assigned).
- arm-only APKs only install on API 30 through ARM translation, and native code
  can hit an unimplemented instruction (libndk_translation SIGILL) — the modded
  YouTube build did exactly that before a multi-ABI build existed.
- No audible audio (`-noaudio`), no persistent device, every run starts clean.
- Uploading from this sandbox: gofile is blocked, litterbox/catbox reject the
  upload ("Invalid uploader"), tmpfiles caps at 100 MB and its `/dl/` link served
  an HTML page instead of the file. Ask the parent agent to host, or use base64
  for tiny files.

## Open items

- Real-device verification is unsolved. `scripts/device-verify.py` runs the whole
  audio-only check over adb (install microG + APK, open a video, screenshot with
  the switch off, flip it, screenshot again, record 10 s) but it needs a phone
  attached to some machine — it cannot run from this sandbox.
- The repo is shared: another agent once pushed a workflow with its indentation
  stripped, which silently disabled `workflow_dispatch` (commit aee7224, fixed in
  aea.../74abba0). Always parse the YAML before pushing.
