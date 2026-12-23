#!/usr/bin/env python3
"""Dependency-only repair for Legacy Sensor V4's selected Python.

This script NEVER changes Legacy Sensor sources, assets, profiles, or build spec.
V4 uses older websocket module names, therefore stick to websockets 16.x.
"""
import importlib.metadata as md
import os
import subprocess
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPORT_DIR = ROOT / 'LS_V4_PYTHON_DIAG'
REPORT_DIR.mkdir(exist_ok=True)
REPORT = REPORT_DIR / 'dependencies_v42.txt'
lines = []

def say(message):
    message = str(message)
    print(message, flush=True)
    lines.append(message)
    REPORT.write_text('\n'.join(lines) + '\n', encoding='utf-8')

def installed_version(name):
    try:
        return md.version(name)
    except md.PackageNotFoundError:
        return None

def check_fresh(code, label):
    run = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True)
    if run.returncode == 0:
        say('[OK] ' + label + (': ' + run.stdout.strip() if run.stdout.strip() else ''))
        return True
    say('[MISSING/ERROR] ' + label + ': ' + (run.stderr.strip() or run.stdout.strip()).splitlines()[-1])
    return False

def pip_install(requirement):
    say('[INSTALL] ' + requirement + ' in ' + sys.executable)
    run = subprocess.run([sys.executable, '-m', 'pip', 'install', requirement])
    if run.returncode:
        say('[STOP] pip installation failed for ' + requirement)
        raise RuntimeError('Could not install ' + requirement)

def main():
    say('[PYTHON] ' + sys.executable)
    say('[VERSION] ' + sys.version.replace('\n', ' '))
    if not (ROOT / 'REPAIR_AND_BUILD_V17_V4.bat').exists():
        raise RuntimeError('Missing original REPAIR_AND_BUILD_V17_V4.bat. Extract into current LegacyWebcamKinect_v3_2 root.')

    check_crypto = "from cryptography import x509; from cryptography.hazmat.primitives.asymmetric import rsa; print('certificates supported')"
    if not check_fresh(check_crypto, 'HTTPS cryptography imports'):
        pip_install('cryptography>=43,<51')
        if not check_fresh(check_crypto, 'HTTPS cryptography imports after repair'):
            raise RuntimeError('cryptography import still fails')

    version = installed_version('websockets')
    say('[WEBSOCKETS] Found: ' + str(version or '(not installed)'))
    # V4 spec still explicitly references websockets.client and websockets.server,
    # aliases removed in 17.x. Pin a Python 3.14-compatible 16.x version.
    if version != '16.1.1':
        pip_install('websockets==16.1.1')
    check_ws = ("import websockets,websockets.client,websockets.server,websockets.asyncio; "
                "from websockets import serve,connect; print('websockets',websockets.__version__)")
    if not check_fresh(check_ws, 'HTTPS/WSS import compatibility'):
        raise RuntimeError('websockets imports still fail. Check the Python environment and pip output.')

    check_other = "import PyInstaller, PySide6, mediapipe, qrcode; print('PyInstaller PySide6 mediapipe qrcode available')"
    if not check_fresh(check_other, 'Existing V4 build prerequisites'):
        raise RuntimeError('A required existing application package is unavailable; no heavy packages installed automatically. See report.')

    say('[READY] Dependencies verified. The ORIGINAL V4 self-test and build can run next.')
    say('[NOTE] This checks imports only; Windows EXE and phone networking still require real testing.')
    return 0

if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        say('[STOP] ' + type(exc).__name__ + ': ' + str(exc))
        traceback.print_exc()
        say('[HELP] ' + str(REPORT))
        sys.exit(1)
