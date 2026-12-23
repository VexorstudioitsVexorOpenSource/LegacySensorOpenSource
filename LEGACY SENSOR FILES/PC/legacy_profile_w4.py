"""Legacy Sensor W4: read-only unified profile/collection for QR-paired WebApp.

Only GET /ls-profile/v2/profile. The existing W3 secret is required.
No writes to PC profile, sensor, tracking, scoring, camera, Kinect or FPS.
"""
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from legacy_profile_sync import _authorized, _send, _PROFILE_PATH, snapshot

ROOT = Path(__file__).resolve().parent
FILE_RE = re.compile(r'^[^/\\\x00-\x1f]{1,120}\.(?:png|jpg|jpeg|webp)$', re.I)
CATEGORIES = ('avatars', 'backgrounds', 'titles', 'stickers')


def _load_profile():
    try:
        if _PROFILE_PATH.stat().st_size > 2_000_000:
            return {}
        with _PROFILE_PATH.open('r', encoding='utf-8') as fp:
            data = json.load(fp)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _names(seq, image_only=False):
    if not isinstance(seq, list):
        return []
    out, seen = [], set()
    for item in seq[:2000]:
        if not isinstance(item, str):
            continue
        name = item.strip()
        if len(name) > 120 or not name or '/' in name or '\\' in name:
            continue
        if image_only and not FILE_RE.fullmatch(name):
            continue
        if not image_only and any(ord(c) < 32 for c in name):
            continue
        if name.casefold() not in seen:
            seen.add(name.casefold())
            out.append(name)
    return out


def _asset_filenames(folder):
    try:
        return sorted((p.name for p in folder.iterdir()
                       if p.is_file() and FILE_RE.fullmatch(p.name)), key=str.casefold)
    except OSError:
        return []


def _selected_pc_asset(kind, index, gifted):
    # Desktop concatenates basic assets first and gift-unlocked files afterwards.
    # Return *names* as hints. Never assume W2 IDs equal desktop file indexes.
    base = _asset_filenames(ROOT / 'assets' / kind)
    extras = [x for x in gifted if x.casefold() not in {b.casefold() for b in base}]
    all_names = base + extras
    try:
        i = max(0, int(index))
    except (ValueError, TypeError, OverflowError):
        i = 0
    return all_names[i] if 0 <= i < len(all_names) else ''


def unified_snapshot():
    pc = snapshot()  # W3 computes canonical Windows XP / level / coins.
    p = _load_profile()
    rewards = {}
    counts = {}
    for category in CATEGORIES:
        names = _names(p.get('gift_unlocked_' + category), image_only=category != 'titles')
        if category == 'titles':
            counts[category] = {'unlocked': len(names), 'total': None}
        else:
            available = _asset_filenames(ROOT / 'assets' / 'giftmachine' / 'rewards' / category)
            allow = {s.casefold() for s in available}
            names = [s for s in names if s.casefold() in allow]
            counts[category] = {'unlocked': len(names), 'total': len(available)}
        rewards[category] = names
    pc['schema'] = 2
    pc['authority'] = 'pc-local'
    pc['selectedAvatarAsset'] = _selected_pc_asset('avatars', p.get('selected_avatar', 0), rewards['avatars'])
    pc['selectedBackgroundAsset'] = _selected_pc_asset('backgrounds', p.get('selected_background', 0), rewards['backgrounds'])
    pc['collection'] = counts
    pc['unlockedGiftRewards'] = rewards
    pc['giftUnlockedCount'] = sum(v['unlocked'] for v in counts.values())
    pc['cloudAccountConnected'] = False
    pc['leaderboardSource'] = 'phone-local-until-verified-account'
    return pc


def handle_request(handler, method):
    if urlsplit(handler.path).path != '/ls-profile/v2/profile':
        return False
    if method != 'GET':
        _send(handler, 405, {'ok': False, 'error': 'Read-only endpoint'})
        return True
    if not _authorized(handler):
        _send(handler, 403, {'ok': False, 'error': 'Scan a new QR code from the PC.'})
        return True
    _send(handler, 200, {'ok': True, 'profile': unified_snapshot(), 'readonly': True})
    return True
