# -*- coding: utf-8 -*-
"""W7-B: one-shot release notification. No tracking, camera or scoring imports.

Retrieves public release metadata in a background daemon thread. The Qt UI never
blocks on the network. W7-B only opens GitHub Release; it NEVER runs remote ZIPs.
"""
import json
import re
import threading
import urllib.request
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QPixmap, QDesktopServices
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTextEdit,
)

DB = 'https://legacy-sensor-default-rtdb.europe-west1.firebasedatabase.app'
CURRENT = '1.7.0'


def _github_link(url):
    try:
        u = urlsplit(str(url or ''))
        return (u.scheme == 'https' and u.netloc == 'github.com'
                and bool(re.match(r'^/[\w.-]+/[\w.-]+/releases/', u.path)))
    except (ValueError, TypeError):
        return False


def _github_image(url):
    try:
        u = urlsplit(str(url or ''))
        return u.scheme == 'https' and u.netloc in {
            'github.com', 'raw.githubusercontent.com', 'user-images.githubusercontent.com',
            'github-production-user-asset-6210df.s3.amazonaws.com'
        }
    except (ValueError, TypeError):
        return False


def _version(ver):
    seq = re.findall(r'\d+', str(ver or '').lstrip('vV'))[:3]
    return tuple(int(x) for x in (seq + ['0'] * (3 - len(seq))))


def fetch_release(channel='beta'):
    if channel not in ('stable', 'beta'):
        raise ValueError('Bad release channel')
    url = DB + '/public/releases/' + channel + '.json'
    req = urllib.request.Request(url, headers={'User-Agent': 'LegacySensor/1.7.0 W7-B', 'Accept': 'application/json'})
    with urllib.request.urlopen(req, timeout=7) as resp:
        payload = resp.read(50_001)
    if len(payload) > 50_000:
        return None
    data = json.loads(payload)
    if not isinstance(data, dict) or not _github_link(data.get('releaseUrl')):
        return None
    ver = str(data.get('version') or '')[:30]
    if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(?:[-.][A-Za-z0-9.-]+)?', ver):
        return None
    if _version(ver) <= _version(CURRENT):
        return None
    image_blob = b''
    if _github_image(data.get('imageUrl')):
        try:
            image_req = urllib.request.Request(data['imageUrl'], headers={'User-Agent':'LegacySensor/1.7.0 W7-B'})
            with urllib.request.urlopen(image_req, timeout=5) as pic:
                if str(pic.headers.get('Content-Type','')).lower().startswith('image/') or str(data['imageUrl']).lower().split('?')[0].endswith(('.png','.webp','.jpg','.jpeg')):
                    image_blob = pic.read(2_000_001)
                    if len(image_blob) > 2_000_000: image_blob = b''
        except (OSError, ValueError):
            pass
    return {
        'bannerBytes': image_blob,
        'version': ver,
        'title': str(data.get('title') or 'Legacy Sensor update')[:110],
        'notes': str(data.get('notes') or '')[:3500],
        'releaseUrl': data['releaseUrl'],
        'imageUrl': str(data.get('imageUrl') or '') if _github_image(data.get('imageUrl')) else '',
        'mandatory': data.get('mandatory') is True,
        'channel': channel,
    }


class _Events(QObject):
    update_ready = Signal(object)


def _show_release(window, record):
    if not record or not window.isVisible():
        return
    d = QDialog(window)
    d.setObjectName('LegacyUpdateW7')
    d.setWindowTitle('Legacy Sensor — New update')
    d.resize(510, 480)
    d.setMinimumWidth(340)
    d.setModal(False)
    d.setStyleSheet('''
      QDialog#LegacyUpdateW7 {background:#24152f; color:white; border:1px solid #c16fbb;}
      QLabel {color:#fef2ff; font-family:Segoe UI;}
      QLabel#Heading {font-size:24px;font-weight:900;color:#ffb5dd;}
      QLabel#Subtitle {font-size:13px;color:#e4c6ed;}
      QTextEdit {background:#342540; color:white; border:1px solid #79528f;
          border-radius:12px; padding:12px; font-size:13px;}
      QPushButton {border-radius:12px; min-height:39px; padding:6px 12px;
          background:#8f397f; color:white; font-size:13px; font-weight:bold;}
      QPushButton#Primary {background:#e64eab; color:white;}
    ''')
    col = QVBoxLayout(d)
    col.setContentsMargins(24, 23, 24, 23)
    col.setSpacing(13)
    top = QLabel('✦  LEGACY SENSOR · NEW RELEASE')
    top.setObjectName('Subtitle')
    col.addWidget(top)
    if record.get('bannerBytes'):
        banner = QPixmap()
        if banner.loadFromData(record['bannerBytes']):
            img = QLabel()
            img.setPixmap(banner.scaledToWidth(455, Qt.SmoothTransformation))
            img.setAlignment(Qt.AlignCenter)
            col.addWidget(img)
    heading = QLabel(record['title']); heading.setObjectName('Heading')
    heading.setWordWrap(True)
    heading.setTextFormat(Qt.PlainText)
    col.addWidget(heading)
    sub = QLabel('Version ' + record['version'] + ' · ' + record['channel'].upper())
    sub.setObjectName('Subtitle')
    sub.setTextFormat(Qt.PlainText)
    col.addWidget(sub)
    if record['mandatory']:
        warn = QLabel('Important update. Offline sensor remains available.')
        warn.setStyleSheet('color:#ffd59b;font-weight:bold;')
        warn.setWordWrap(True)
        col.addWidget(warn)
    notes = QTextEdit()
    notes.setPlainText(record['notes'] or 'A new update is available.')
    notes.setReadOnly(True)
    col.addWidget(notes, 1)
    bottom = QHBoxLayout()
    view = QPushButton('View / Download on GitHub')
    view.setObjectName('Primary')
    view.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(record['releaseUrl'])))
    bottom.addWidget(view)
    later = QPushButton('Remind me later')
    later.clicked.connect(d.close)
    bottom.addWidget(later)
    col.addLayout(bottom)
    window._legacy_w7_update_dialog = d  # retain reference until the user closes it
    d.show()


def schedule_check(window, channel='beta'):
    """Call on the Qt GUI thread after the existing intro completes."""
    if getattr(window, '_legacy_w7_check_scheduled', False):
        return
    window._legacy_w7_check_scheduled = True
    bridge = _Events(window)
    window._legacy_w7_events = bridge
    bridge.update_ready.connect(lambda result: _show_release(window, result))

    def work():
        try:
            result = fetch_release(channel)
        except Exception:
            result = None  # offline or private/locked feed: no intrusive warning
        bridge.update_ready.emit(result)

    threading.Thread(target=work, daemon=True, name='legacy-w7-release-check').start()
