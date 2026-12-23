# -*- mode: python ; coding: utf-8 -*-
"""Legacy Sensor by ItsVexor v1.7.0 BETA - ONEFILE spec (everything embedded).

Fixes compared with the v1.6.0 spec:
  * icon: accepts legacy_sensor.ico / LegacySensor.ico (the old build looked for LegacySensor.ico only and silently
    built WITHOUT an icon when the file was called legacy_sensor.ico). The icon is also bundled as a runtime file.
  * add_file() produced (DEST, SRC) instead of (SRC, DEST) -> ico / dance_bg / menu music / tracker_config were wrong.
  * collect_all() already returns (SRC, DEST) tuples; the old toc_to_analysis() swapped them again.
  * data folders are walked with os.walk (no Tree()), __pycache__/*.pyc are skipped.
"""
import os, shutil
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_submodules

APP_NAME = "Legacy Sensor by ItsVexor v1.7.0 BETA"
ENTRY    = "LegacySensor_v1_7_0_BETA_PHONE_SENSOR.py"
VERSION  = "version_info_v1_7_0.py"

ROOT = Path(SPECPATH).resolve()

# Folders embedded recursively (SRC folder -> same folder name inside the exe, i.e. sys._MEIPASS/<name>).
TREES = ["assets", "phone_sensor_webapp", "models"]
# Add more folders here if you create them (e.g. "fonts").
EXTRA_TREES = []

# Loose runtime files in the project root that are embedded next to the code (.ico is handled separately below).
ROOT_FILE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".mp3", ".wav", ".ogg", ".mp4",
                 ".json", ".html", ".css", ".js", ".ttf", ".otf", ".woff", ".woff2", ".task"}
ROOT_FILE_SKIP = {"requirements_v1_6_0_phone.txt", "requirements_v1_7_0_phone.txt", "version_info_v1_6_0.py"}

SKIP_DIRS = {"__pycache__", ".git", ".vs", ".idea"}
SKIP_EXT  = {".pyc", ".pyo"}

# Set LS_SLIM=1 in the environment to skip collect_all("PySide6") (smaller/faster exe, rely on PyInstaller's own Qt hooks).
SLIM = os.environ.get("LS_SLIM", "") == "1"

def find_icon():
    for cand in ("legacy_sensor.ico", "LegacySensor.ico", "legacysensor.ico"):
        for f in ROOT.iterdir():
            if f.is_file() and f.name.lower() == cand.lower():
                return f
    return None

def walk_tree(folder, prefix):
    out = []
    base = ROOT / folder
    if not base.is_dir():
        return out
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        rel = os.path.relpath(dirpath, base)
        dest = prefix if rel == "." else os.path.join(prefix, rel)
        for fn in filenames:
            if os.path.splitext(fn)[1].lower() in (SKIP_EXT | {".pem", ".key", ".p12", ".pfx"}):
                continue  # Never embed portable TLS private keys or certificates
            out.append((str(Path(dirpath) / fn), dest))
    return out

datas = []
for t in TREES + EXTRA_TREES:
    got = walk_tree(t, t)
    print("[SPEC] %-22s %5d files%s" % (t, len(got), "" if got else "   (folder missing or empty)"))
    datas += got

# loose root files (webapp.html, webapp_local.html, tracker_config.json, dance bg, menu music, ...)
root_files = []
for f in sorted(ROOT.iterdir()):
    if f.is_file() and f.suffix.lower() in ROOT_FILE_EXT and f.name not in ROOT_FILE_SKIP:
        datas.append((str(f), "."))
        root_files.append(f.name)
print("[SPEC] root files embedded:", ", ".join(root_files) or "(none)")

# application icon: exe icon + runtime file under BOTH names the code may ask for
ICON = find_icon()
if ICON is None:
    raise SystemExit("[SPEC] ERROR: no icon found. Put legacy_sensor.ico (or LegacySensor.ico) next to this spec.")
alias_dir = ROOT / "build_v17" / "_icon_alias"
alias_dir.mkdir(parents=True, exist_ok=True)
for alias in ("LegacySensor.ico", "legacy_sensor.ico"):
    shutil.copyfile(str(ICON), str(alias_dir / alias))
    datas.append((str(alias_dir / alias), "."))
print("[SPEC] icon:", ICON.name)

# sanity check of the files the app needs at runtime (warnings only; the app has fallbacks for some of them)
for must in ("assets/startup/videoplayback.mp4", "assets/startup/TitleScreen.png", "webapp_local.html", "tracker_config.json"):
    if not (ROOT / must).exists():
        print("[SPEC] WARNING: missing", must)

# de-duplicate (SRC, DEST)
seen, uniq = set(), []
for d in datas:
    if d not in seen:
        seen.add(d); uniq.append(d)
datas = uniq

# third-party packages: collect_all() returns ready (SRC, DEST) tuples - do NOT swap them
binaries, hidden = [], []
pkgs = ["mediapipe"] + ([] if SLIM else ["PySide6"])
for pkg in pkgs:
    d, b, h = collect_all(pkg)
    datas += d; binaries += b; hidden += h

hidden += [
    # the project's own modules (some are imported lazily inside functions)
    "phone_sensor_module", "seasonal_theme", "legacy_v17_welcome", "legacy_v17_studio", "party_master_ui", "party_bot_manager", "party_sensor_monitor",
    # libraries imported lazily
    "qrcode", "qrcode.image.pil", "PIL", "PIL.Image",
    "websockets", "websockets.client", "websockets.server", "websockets.asyncio", "websockets.asyncio.server",
    "cryptography", "cryptography.x509", "cryptography.x509.oid",
    "cryptography.hazmat.primitives.hashes", "cryptography.hazmat.primitives.serialization",
    "cryptography.hazmat.primitives.asymmetric.rsa",
    "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets",
    "mediapipe.tasks", "mediapipe.tasks.python", "mediapipe.tasks.python.vision",
    "mediapipe.tasks.python.core", "mediapipe.tasks.python.core.mediapipe_c_bindings",
    "cv2", "numpy",
]
hidden = sorted(set(hidden))


# LS_V17_BUILD_ASSETS_FIX_20261113 - include ALL current project resources in onefile EXE.
from pathlib import Path as _ls_Path
_ls_root = _ls_Path(SPECPATH).resolve()
_ls_excluded_dirs = {'__pycache__', '.git', '.venv', 'venv', 'env', 'build', 'dist'}
_ls_secret_ext = {'.key','.pem','.p12','.pfx','.jks','.keystore','.sqlite','.sqlite3','.db'}
_ls_secret_names = {'.env','.env.local','.env.production','serviceaccount.json','service-account.json','firebase-adminsdk.json','private_key.json','credentials.json','token.json'}
_ls_added = 0
for _ls_dir in ('assets','phone_sensor_webapp','models'):
    _ls_base = _ls_root / _ls_dir
    if not _ls_base.is_dir():
        raise RuntimeError('Missing required resource folder: '+_ls_dir)
    for _ls_f in _ls_base.rglob('*'):
        if not _ls_f.is_file() or any(_ls_p in _ls_excluded_dirs for _ls_p in _ls_f.relative_to(_ls_base).parts):
            continue
        if _ls_f.name.lower() in _ls_secret_names or _ls_f.suffix.lower() in _ls_secret_ext:
            continue  # never ship private keys / local databases
        _ls_dest = str(_ls_f.parent.relative_to(_ls_root))
        datas.append((str(_ls_f), _ls_dest))
        _ls_added += 1
# Existing spec may have included private keys recursively. Remove project-local secrets there too.
_ls_clean_datas=[]
for _ls_item in datas:
    try:
        _ls_f=_ls_Path(_ls_item[0])
        _ls_local=_ls_f.is_relative_to(_ls_root)
        if _ls_local and (_ls_f.name.lower() in _ls_secret_names or _ls_f.suffix.lower() in _ls_secret_ext):
            continue
    except (TypeError,ValueError,AttributeError):
        pass
    _ls_clean_datas.append(_ls_item)
datas=_ls_clean_datas
if 'hidden' in globals():
    for _ls_mod in ('legacy_quiz_time','legacy_updates_w7','phone_sensor_module','party_master_ui','party_bot_manager','party_sensor_monitor','seasonal_theme'):
        if (_ls_root/(_ls_mod+'.py')).is_file() and _ls_mod not in hidden:
            hidden.append(_ls_mod)
if 'hiddenimports' in globals() and isinstance(hiddenimports,list):
    for _ls_mod in ('legacy_quiz_time','legacy_updates_w7'):
        if (_ls_root/(_ls_mod+'.py')).is_file() and _ls_mod not in hiddenimports:
            hiddenimports.append(_ls_mod)
print('[LS FIX] Additional resource files:', _ls_added, 'private keys excluded')
# END LS_V17_BUILD_ASSETS_FIX_20261113

a = Analysis(
    [str(ROOT / ENTRY)],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=str(ICON),
    version=str(ROOT / VERSION),
)
