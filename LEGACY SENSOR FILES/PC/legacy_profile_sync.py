"""Legacy Sensor W3 local profile bridge.

Read-only PC progression over QR-authenticated local HTTPS. Mobile cosmetic choices
are saved to a *separate* inbox; never write or replace player_profile.json.
No imports from the sensor, camera, scoring or tracking pipeline.
"""
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit, urlunsplit

_LOCK = threading.RLock()
_PROFILE_DIR = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'LegacySensorByItsVexor'
_SECRET_PATH = _PROFILE_DIR / 'webapp_local_pairing_token.txt'
_PROFILE_PATH = _PROFILE_DIR / 'player_profile.json'
_MOBILE_LOOK_PATH = _PROFILE_DIR / 'mobile_look_inbox_w3.json'


def _pairing_key():
    with _LOCK:
        _PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        if _SECRET_PATH.is_file():
            key = _SECRET_PATH.read_text(encoding='ascii').strip()
            if len(key) == 64 and all(c in '0123456789abcdef' for c in key):
                return key
        key = secrets.token_hex(32)
        # The existing per-user application profile directory is the storage owner.
        fd = os.open(str(_SECRET_PATH), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w', encoding='ascii') as f:
            f.write(key)
        return key


def attach_pairing_key(url):
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != 'lsSyncKey']
    query.append(('lsSyncKey', _pairing_key()))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


def _authorized(handler):
    params = parse_qs(urlsplit(handler.path).query)
    provided = params.get('lsSyncKey', [''])[0]
    return len(provided) == 64 and hmac.compare_digest(provided, _pairing_key())


def _send(handler, code, payload):
    blob = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    handler.send_response(code)
    handler.send_header('Content-Type', 'application/json; charset=utf-8')
    handler.send_header('Content-Length', str(len(blob)))
    handler.send_header('Cache-Control', 'no-store, private')
    handler.send_header('Referrer-Policy', 'no-referrer')
    handler.send_header('X-Content-Type-Options', 'nosniff')
    handler.end_headers()
    handler.wfile.write(blob)


def _num(v, default=0, low=0, high=100000000):
    try:
        n = float(v)
        if not (low <= n <= high): return default
        return int(n)
    except (TypeError, ValueError, OverflowError):
        return default


def snapshot():
    try:
        if _PROFILE_PATH.stat().st_size > 2_000_000:
            raise ValueError('profile too large')
        with _PROFILE_PATH.open(encoding='utf-8') as f:
            p = json.load(f)
        if not isinstance(p, dict): p = {}
    except (OSError, ValueError, json.JSONDecodeError):
        p = {}
    xp = _num(p.get('xp'))
    level = 1 + xp // 500  # same progression formula as Windows _level_from_xp
    nickname = str(p.get('nickname') or 'Dancer').strip()[:24]
    # Explicitly limit returned fields: no private settings, no verification info.
    return {
        'schema': 1, 'source': 'Legacy Sensor PC (local)',
        'nickname': nickname, 'title': str(p.get('title') or 'Legacy Dancer!')[:80],
        'xp': xp, 'level': level, 'xpInLevel': xp % 500, 'xpGoal': 500,
        'legacyCoins': _num(p.get('legacy_coins')), 'sessions': _num(p.get('sessions')),
        'danceSeconds': _num(p.get('dance_seconds'), high=315360000),
        'bestConfidence': _num(p.get('best_confidence'), high=100),
        'selectedAvatarIndex': _num(p.get('selected_avatar'), high=10000),
        'selectedBackgroundIndex': _num(p.get('selected_background'), high=10000),
        'giftUnlockedCount': sum(len(p.get(k, [])) for k in (
            'gift_unlocked_avatars', 'gift_unlocked_backgrounds',
            'gift_unlocked_titles', 'gift_unlocked_stickers') if isinstance(p.get(k), list)),
    }


def _save_mobile_look(data):
    if not isinstance(data, dict):
        return False
    allowed = ('nickname','avatar','background','border','badge','alias','effect')
    payload = {k: str(data.get(k) or '')[:96] for k in allowed}
    payload['updatedAt'] = int(time.time())
    payload['source'] = 'WebApp W3 (not yet applied to Windows Player Card)'
    blob = json.dumps(payload, ensure_ascii=False, indent=2).encode('utf-8')
    with _LOCK:
        _PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = _MOBILE_LOOK_PATH.with_suffix('.tmp')
        tmp.write_bytes(blob)
        os.replace(tmp, _MOBILE_LOOK_PATH)
    return True


def handle_request(handler, method):
    """Return True only for W3 endpoints, preserving all old routes byte-for-byte."""
    path = urlsplit(handler.path).path
    if not path.startswith('/ls-profile/v1/'):
        return False
    if not _authorized(handler):
        _send(handler, 403, {'ok': False, 'error': 'Pair using a fresh QR from Legacy Sensor on the PC.'})
        return True
    if method == 'GET' and path == '/ls-profile/v1/profile':
        _send(handler, 200, {'ok': True, 'profile': snapshot()})
        return True
    if method == 'POST' and path == '/ls-profile/v1/mobile-look':
        try:
            n = int(handler.headers.get('Content-Length', '0'))
            if n < 2 or n > 8192:
                _send(handler, 413, {'ok': False, 'error': 'Invalid look size'})
                return True
            data = json.loads(handler.rfile.read(n).decode('utf-8'))
            if not _save_mobile_look(data):
                _send(handler, 400, {'ok': False, 'error': 'Invalid look'})
                return True
            _send(handler, 200, {'ok': True, 'saved': 'mobile-look-inbox', 'pcProgressUnchanged': True})
        except (OSError, ValueError, UnicodeError):
            _send(handler, 400, {'ok': False, 'error': 'Invalid JSON'})
        return True
    _send(handler, 404, {'ok': False, 'error': 'Unknown endpoint'})
    return True
