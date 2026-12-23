#!/usr/bin/env python3
"""Small-dependency repair for Legacy Sensor V4; does not touch app code.

Uses the exact Python interpreter selected by the invoking .bat, matching V4.
Installs only small local-phone/QR packages when missing; refuses to silently
install large tracking/UI stacks or change their versions.
"""
from __future__ import annotations

import importlib.metadata as metadata
import subprocess
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIAG = ROOT / 'LS_V4_PYTHON_DIAG'
REPORT = DIAG / 'dependencies_v43.txt'
LOG: list[str] = []


def line(message: str):
    message = str(message)
    print(message, flush=True)
    LOG.append(message)
    DIAG.mkdir(parents=True, exist_ok=True)
    REPORT.write_text('\n'.join(LOG) + '\n', encoding='utf-8')


def check(label: str, source: str, timeout: int = 45) -> bool:
    try:
        result = subprocess.run([sys.executable, '-c', source],
                                capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        line(f'[MISSING/ERROR] {label}: {exc}')
        return False
    if result.returncode == 0:
        extra = result.stdout.strip().splitlines()
        line(f'[OK] {label}' + (f': {extra[-1]}' if extra else ''))
        return True
    tail = (result.stderr.strip() or result.stdout.strip() or f'exit {result.returncode}').splitlines()
    line(f'[MISSING/ERROR] {label}: {tail[-1]}')
    return False


def install(requirement: str):
    line(f'[INSTALL] {requirement} into {sys.executable}')
    try:
        result = subprocess.run([sys.executable, '-m', 'pip', 'install',
                                 '--disable-pip-version-check', '--no-input', requirement],
                                check=False)
    except OSError as exc:
        raise RuntimeError(f'Could not launch pip: {exc}') from exc
    if result.returncode:
        raise RuntimeError(f'pip could not install {requirement}. Check internet connection / disk space.')


def package_version(distribution: str) -> str:
    try:
        return metadata.version(distribution)
    except metadata.PackageNotFoundError:
        return '(not installed)'


def require_or_install(label: str, code: str, requirement: str):
    if check(label, code):
        return
    install(requirement)
    if not check(label + ' after installation', code):
        raise RuntimeError(f'{label} still fails after installing {requirement}.')


def main() -> int:
    DIAG.mkdir(parents=True, exist_ok=True)
    REPORT.write_text('', encoding='utf-8')
    line('[LEGACY SENSOR V4.3] Preflight and safe small-dependency repair')
    line('[PYTHON] ' + sys.executable)
    line('[VERSION] ' + sys.version.replace('\n', ' '))
    line('[PREFIX] ' + sys.prefix)
    for name in ('REPAIR_AND_BUILD_V17_V4.bat',
                 'legacy_repair_v4.py', 'legacy_phone_v4.py'):
        if not (ROOT / name).is_file():
            raise RuntimeError(f'Cannot find {name}. Extract V4.3 directly into the V4 project root.')

    # This calls into the actual Pillow-backed image factory used by the app.
    qr_test = (
        'import io, qrcode, qrcode.image.pil; from PIL import Image; '
        'stream=io.BytesIO(); '
        'qrcode.make("Legacy Sensor", image_factory=qrcode.image.pil.PilImage)'
        '.save(stream, format="PNG"); '
        'assert stream.tell()>100; print("QR + Pillow PNG generation works")'
    )
    line('[CURRENT] qrcode=' + package_version('qrcode') +
         ', Pillow=' + package_version('Pillow'))
    require_or_install('QR code and Pillow image factory', qr_test, 'qrcode[pil]>=7.4,<9')

    tls_test = ('from cryptography import x509; '
                'from cryptography.hazmat.primitives.asymmetric import rsa; '
                'print("TLS certificate X.509 imports work")')
    require_or_install('HTTPS cryptography', tls_test, 'cryptography>=43,<51')

    ws_test = ('import websockets, websockets.client, websockets.server, websockets.asyncio; '
               'from websockets import connect, serve; '
               'print("websockets", websockets.__version__)')
    require_or_install('WebSocket server and legacy aliases', ws_test, 'websockets==16.1.1')

    # Report ALL other runtime/build modules independently instead of making
    # the user discover one missing package per new build attempt.
    checks = [
        ('PyInstaller builder', 'import PyInstaller; from PyInstaller.archive.readers import CArchiveReader; print("PyInstaller loaded")'),
        ('PySide6 interface and multimedia', 'from PySide6.QtWidgets import QWidget; from PySide6.QtMultimedia import QMediaPlayer; from PySide6.QtMultimediaWidgets import QVideoWidget; print("Qt widgets/audio/video imports work")'),
        ('MediaPipe tracking', 'import mediapipe; print("mediapipe loaded")'),
        ('NumPy processing', 'import numpy; print("NumPy loaded")'),
        ('OpenCV camera', 'import cv2; print("OpenCV loaded")'),
    ]
    missing = []
    for label, code in checks:
        if not check(label, code, timeout=90):
            missing.append(label)
    if missing:
        line('[STOP] Some large/critical project dependencies need attention: ' + ', '.join(missing))
        line('[SAFETY] Did not auto-install/reinstall PySide6, mediapipe, NumPy, OpenCV or PyInstaller.')
        line('[REPORT] ' + str(REPORT))
        return 1
    line('[READY] All expected V4 imports passed in this exact Python environment.')
    line('[NEXT] Original V4 self-test and PyInstaller build will run next.')
    line('[NOTE] Successful imports do not prove a working EXE, QR scan, Wi-Fi or camera.')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        line(f'[STOP] {type(exc).__name__}: {exc}')
        traceback.print_exc()
        line('[REPORT] ' + str(REPORT))
        sys.exit(1)
