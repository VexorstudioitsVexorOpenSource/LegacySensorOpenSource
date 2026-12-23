"""Legacy Sensor W5: safe local binding to a verified Firebase email account.

Standalone QR-protected profile-link API. It does not change player progression,
scoring, camera/pose, frame scheduling or Kinect. No passwords or Firebase tokens
are persisted in the Windows profile.
"""
import base64
import json
import os
import re
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from legacy_profile_sync import _authorized, _send, _PROFILE_DIR, snapshot

_LOCK = threading.RLock()
_STATE = _PROFILE_DIR / 'w5_account_link.json'
_BOARD_CACHE = _PROFILE_DIR / 'w5_leaderboard_preview.json'
_FIREBASE_PROJECT = 'legacy-sensor'
# Firebase Web API key is a public project identifier, not a service-account secret.
_API_KEY = 'AIzaSyAE67NrHZnEW8Y-yZkOSB8LEr1Wh2VEB2s'


def _load():
    try:
        if _STATE.stat().st_size > 4096: return {}
        x = json.loads(_STATE.read_text(encoding='utf-8'))
        return x if isinstance(x, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _json_body(h, max_bytes=8192):
    try:
        size = int(h.headers.get('Content-Length', '0'))
        if size < 2 or size > max_bytes: return None
        raw = h.rfile.read(size)
        x = json.loads(raw.decode('utf-8'))
        return x if isinstance(x, dict) else None
    except (OSError, ValueError, UnicodeError):
        return None


def _verify_id_token(id_token):
    """Use Google's account lookup; never trust a JWT payload without verification."""
    if not isinstance(id_token, str) or len(id_token) < 50 or len(id_token) > 6000:
        return None, 'Invalid authentication token'
    try:
        parts = id_token.split('.')
        if len(parts) != 3: return None, 'Invalid token format'
        payload = json.loads(base64.urlsafe_b64decode(parts[1] + '=' * (-len(parts[1]) % 4)))
        if payload.get('aud') != _FIREBASE_PROJECT or payload.get('iss') != f'https://securetoken.google.com/{_FIREBASE_PROJECT}':
            return None, 'Wrong Firebase project'
        req = Request(
            'https://identitytoolkit.googleapis.com/v1/accounts:lookup?key=' + _API_KEY,
            data=json.dumps({'idToken': id_token}).encode('utf-8'),
            headers={'Content-Type': 'application/json', 'Accept': 'application/json'},
            method='POST',
        )
        with urlopen(req, timeout=8) as resp:
            data = resp.read(12288)
        result = json.loads(data)
        users = result.get('users') or []
        u = users[0] if len(users) == 1 else None
        if not u or not isinstance(u.get('localId'), str) or not u.get('localId'):
            return None, 'Firebase account not found'
        if not bool(u.get('emailVerified', False)):
            return None, 'Verify your email in Firebase first'
        email = str(u.get('email') or '')[:256]
        return {'uid': u['localId'][:128], 'email': email, 'linkedAt': int(time.time()), 'emailVerified': True}, None
    except (ValueError, IndexError, TypeError, UnicodeError):
        return None, 'Invalid account response'
    except (HTTPError, URLError, TimeoutError, OSError):
        return None, 'Firebase could not verify the login. Check your Internet and Firebase settings.'


def handle_request(h, method):
    route = urlsplit(h.path).path
    if not route.startswith('/ls-profile/v3/'):
        return False
    if method not in ('GET', 'POST'):
        _send(h, 405, {'ok': False, 'error': 'Unsupported method'})
        return True
    if not _authorized(h):
        _send(h, 403, {'ok': False, 'error': 'Pair WebApp using a fresh QR from your Windows app'})
        return True
    if method == 'GET' and route == '/ls-profile/v3/account':
        x = _load()
        _send(h, 200, {'ok': True, 'linked': bool(x.get('uid')), 'emailVerified': bool(x.get('emailVerified')),
                       'email': x.get('email', ''), 'linkedAt': x.get('linkedAt', 0),
                       'source': 'local-pc', 'cloudProgressSync': False})
        return True
    if method == 'POST' and route == '/ls-profile/v3/board-preview':
        # Display-only cache received from paired WebApp after its Firestore read.
        # The PC does not trust this snapshot for XP or rewards, or for cloud writes.
        data = _json_body(h, 16384)
        linked = _load()
        if not data or not linked.get('uid') or data.get('uid') != linked['uid']:
            _send(h, 403, {'ok': False, 'error': 'Link the verified Firebase account first'})
            return True
        rows = data.get('rows')
        if not isinstance(rows, list) or len(rows) > 50:
            _send(h, 400, {'ok': False, 'error': 'Invalid ranking size'})
            return True
        clean=[]
        for item in rows:
            if not isinstance(item,dict):
                _send(h,400,{'ok':False,'error':'Invalid ranking entry'});return True
            nickname=str(item.get('nickname') or 'Dancer').strip()[:30]
            try:
                xp=int(item.get('xp',0));level=int(item.get('level',1))
            except (ValueError,TypeError,OverflowError):
                _send(h,400,{'ok':False,'error':'Invalid ranking values'});return True
            if not 0 <= xp <= 1000000000 or not 1 <= level <= 1000000:
                _send(h,400,{'ok':False,'error':'Invalid ranking range'});return True
            clean.append({'nickname':nickname,'xp':xp,'level':level})
        blob={'uid':linked['uid'],'rows':clean,'savedAt':int(time.time()),
              'source':'paired-webapp-preview-only','cloudPublishedByPC':False}
        with _LOCK:
            _PROFILE_DIR.mkdir(parents=True,exist_ok=True)
            tmp=_BOARD_CACHE.with_name(_BOARD_CACHE.name+'.tmp')
            try:
                tmp.write_text(json.dumps(blob,ensure_ascii=False),encoding='utf-8')
                os.replace(tmp,_BOARD_CACHE)
            finally:tmp.unlink(missing_ok=True)
        _send(h,200,{'ok':True,'cached':len(clean),'readOnly':True})
        return True
    if method == 'POST' and route == '/ls-profile/v3/link':
        data = _json_body(h)
        if not data:
            _send(h, 400, {'ok': False, 'error': 'Invalid request'})
            return True
        account, err = _verify_id_token(data.get('idToken'))
        if err:
            _send(h, 403, {'ok': False, 'error': err})
            return True
        with _LOCK:
            previous = _load()
            # Never switch from one Firebase UID to another without an explicit unlink.
            if previous.get('uid') and previous.get('uid') != account['uid']:
                _send(h, 409, {'ok': False, 'error': 'PC is linked to a different account. Unlink it first.'})
                return True
            _PROFILE_DIR.mkdir(parents=True, exist_ok=True)
            tmp = _STATE.with_name(_STATE.name + '.tmp')
            try:
                with tmp.open('w', encoding='utf-8') as fp:
                    json.dump(account, fp, ensure_ascii=False)
                os.replace(tmp, _STATE)
            finally:
                tmp.unlink(missing_ok=True)
        _send(h, 200, {'ok': True, 'linked': True, 'emailVerified': True,
                       'email': account['email'], 'cloudProgressSync': False})
        return True
    if method == 'POST' and route == '/ls-profile/v3/unlink':
        if _json_body(h) is None:
            _send(h, 400, {'ok': False, 'error': 'Invalid request'})
            return True
        with _LOCK:
            _STATE.unlink(missing_ok=True)
            _BOARD_CACHE.unlink(missing_ok=True)
        _send(h, 200, {'ok': True, 'linked': False})
        return True
    _send(h, 404, {'ok': False, 'error': 'Unknown W5 endpoint'})
    return True
