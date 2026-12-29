# Build and release Hue Sync BLE

The desktop client is written in Python with PySide6, Bleak and PyWinRT. A small Go launcher unpacks a private Python runtime into a versioned folder under LocalAppData. Building requires no previous Hue Sync BLE installation.

## Run from source

Use 64-bit Windows 10/11 and CPython 3.14 x64. From the repository root in PowerShell, run

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -B main.py
```

The packaged application and source share the same Community preferences. Exit the running copy before starting another. Earlier private versions use a different data directory. The shared instance guard also prevents concurrent control by the older desktop client.

## Build a standalone EXE

Use Go 1.24 or newer and CPython 3.14 x64. Start from a clean checkout. The runtime builder expects a fresh build/runtime directory, verifies the embedded Python and each wheel against pinned SHA-256 values, and extracts only the required Qt modules.

```powershell
go install github.com/akavel/rsrc@v0.10.2
New-Item -ItemType Directory -Force build/wheels | Out-Null
Invoke-WebRequest -Uri https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip -OutFile build/python.zip
py -3.14 -m pip download --only-binary=:all: --no-deps -r requirements.txt -d build/wheels
py -3.14 pack/runtime.py build/python.zip build/wheels build
py -3.14 pack/build.py build dist/HueSyncBLE.exe
py -3.14 pack/bundle.py
```

For a GUI smoke test, close any running instance. Set `QT_QPA_PLATFORM=offscreen` in the test session and run `dist/HueSyncBLE.exe --self-check`. Check the latest entry for “Self-check OK” in the Community log. This exercises the packaged GUI without opening Bluetooth or starting sync. Unset the variable before using the graphical app normally.

## Prepare a GitHub Release

Use a **new repository** for the public tree. Never import private commit history, runtime directories, settings, photos of personal information or device logs. Keep the third-party notices. The project owner chooses distribution terms for the original application code separately.

Commit the tree including `docs/screenshots`. Use the release tag **v1.6.0**. GitHub Releases needs public image URLs. After choosing a repository, generate a ready-to-paste bilingual description with

```powershell
py -3.14 pack/notes.py OWNER/REPOSITORY
```

Replace OWNER/REPOSITORY with the GitHub slug. The script writes `dist/release.md` locally. Its image URLs resolve once that tag and the screenshots are public. The optional GitHub Actions workflow prepares these URLs from the repository name automatically. It only creates a downloadable artifact.

Use the body from `dist/release.md`, attach **HueSyncBLE-1.6.0.zip** with its matching **SHA256SUMS.txt**, and mark as a pre-release until other devices are verified. No executable, split parts or build directory are needed in Git history.

## Hardware checks before claiming support

1. Confirm that two nearby lights with identical names are listed separately. Select by address. No write should occur on scan or first connection.
2. Check pairing failures, model, capabilities and power. Test a low brightness first. On white lights, confirm that RGB and gradient controls are unavailable.
3. Test Stop and the three Exit choices. Disconnect mid-session, reconnect to the same light and verify recovery. Switching devices must never apply a different light's snapshot.
4. Check startup in the tray after Windows sign-in and disable startup again. Test local and online solar times with a known city and daylight-saving transition.
5. For gradient devices, keep a backup in Hue. Report exact model and firmware before enabling new profiles.

## Implementation notes

The BLE worker serializes all operations. The selected address must match the advertisement, the client and the WinRT requester. A paired device with a unique Hue service and readable, writable power is required. Manufacturer is checked when exposed. The app probes optional fields and targets the actual characteristic objects in the current connection.

The generic path splits a logical update into supported brightness and color operations. It rejects gradient payloads before writing. A color bulb receives a representative scene tone. Only the known LCX004 can use the multi-point encoder. The meter checks the firmware, characteristic set, gradient window, capability bits and MTU again before streaming. Optical latency and segment size cannot be established from GATT readback.

The user settings, recovery snapshots and log belong to the current Windows user. Sign-in startup is opt-in and uses the current user's Windows Run key with the quoted program path and --tray.
