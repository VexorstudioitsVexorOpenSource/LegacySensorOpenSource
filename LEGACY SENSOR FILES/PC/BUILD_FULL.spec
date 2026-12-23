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


# LS_V17_RUNTIME_SPEC_V3: preserve existing source build; recover missing packaged files.
from pathlib import Path as _lsPath
_ls_root = _lsPath(SPECPATH).resolve()
_ls_pack_excl = {'__pycache__','.git','build','dist','node_modules','.venv','venv','env'}
_ls_secret_ext = {'.key','.pem','.p12','.pfx','.jks','.keystore','.sqlite','.db','.pyc','.pyo'}
_ls_secret_names = {'.env','.env.local','.env.production','serviceaccount.json','credentials.json','token.json','private_key.json'}
# Append all current resources, preserving relative directory names including 'new assest'.
_ls_added=0
for _ls_folder in ('assets','phone_sensor_webapp','models'):
    _ls_base = _ls_root/_ls_folder
    if not _ls_base.is_dir(): raise RuntimeError('Missing resource tree '+_ls_folder)
    for _ls_f in _ls_base.rglob('*'):
        if not _ls_f.is_file() or any(part in _ls_pack_excl for part in _ls_f.relative_to(_ls_base).parts): continue
        if _ls_f.name.lower() in _ls_secret_names or _ls_f.suffix.lower() in _ls_secret_ext:continue
        _ls_dest = str(_ls_f.parent.relative_to(_ls_root))
        _ls_tuple = (str(_ls_f),_ls_dest)
        if _ls_tuple not in datas:
            datas.append(_ls_tuple);_ls_added+=1
# If old datas included secrets in assets directory, remove them.
_ls_clean=[]
for _ls_item in datas:
    _ls_p=_lsPath(_ls_item[0])
    if _ls_p.name.lower() in _ls_secret_names or _ls_p.suffix.lower() in _ls_secret_ext: continue
    _ls_clean.append(_ls_item)
datas=_ls_clean
# Avoid embedding user-generated settings, logs and credentials.
import re
_private = re.compile(r'(settings|credentials|service.?account|token|session|cookie|private.?key|profile_cache|\.env)', re.I)
datas = [(src,dst) for src,dst in datas if not _private.search(Path(src).name) and Path(src).suffix.lower() not in {'.log','.db','.sqlite','.pem','.key','.pfx','.p12'}]

for _ls_mod in ('party_master_ui','phone_sensor_module','party_bot_manager','party_sensor_monitor','legacy_quiz_time','legacy_profile_w4','legacy_updates_w7','legacy_v17_studio','legacy_v17_avatar_fit','legacy_v17_spine_preview','legacy_v17_fx_pro','legacy_v17_qr_art','legacy_v17_fx_sounds','legacy_v17_cursor','legacy_v17_notifications_plus','legacy_v17_reward_plus','legacy_profile_sync'):
    if (_ls_root/(_ls_mod+'.py')).is_file() and 'hidden' in globals() and _ls_mod not in hidden:hidden.append(_ls_mod)
print('[LS V3 SPEC] Extra resource files:',_ls_added)
# end LS_V17_RUNTIME_SPEC_V3

for required in (ENTRY, VERSION, 'ls_v17_frozen_hook_v3.py', 'legacy_phone_v4.py', 'phone_sensor_webapp/webapp.html'):
    if not (ROOT / required).is_file():
        raise SystemExit('Missing required build file: ' + required)
a = Analysis(
    [str(ROOT / ENTRY)],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden + ['legacy_phone_v4'],  # LS_V4_PHONE_BRIDGE
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[str(_ls_root / "ls_v17_frozen_hook_v3.py")],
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
