"""Patch V for Legacy Sensor. Optional local avatar and border quest unlocks.

No tracking/scoring, existing gift inventories, camera or WebApp changes.
All reward conditions derive from the already saved player-profile counters.
"""
from __future__ import annotations
from pathlib import Path
import os
import sys

ROOT = Path(__file__).resolve().parent
ART = ROOT / 'assets' / 'ui' / 'reward_quests' / 'borders'
AVATAR_ART = ROOT / 'assets' / 'ui' / 'reward_quests' / 'avatars'

# These eight extra original-profile avatars follow the 30 existing quest avatars.
# Real unlock checks are handled by Legacy Sensor's existing _unlock_for_index.
BONUS_AVATARS = (
    ('neon_rookie', 'Neon Rookie', 'Use Legacy Sensor 40 times.', 'sessions', 40),
    ('spotlight_mover', 'Spotlight Mover', 'Reach 65% Best Confidence.', 'confidence', 65),
    ('camera_memories', 'Camera Memories', 'Save 12 Photo Booth pictures.', 'photos', 12),
    ('dance_marathon', 'Dance Marathon', 'Track for 4 hours in total.', 'hours', 4),
    ('neon_challenger', 'Neon Challenger', 'Earn 2,500 XP.', 'xp', 2500),
    ('photo_star', 'Photo Star', 'Save 20 Photo Booth pictures.', 'photos', 20),
    ('legacy_legend', 'Legacy Legend', 'Use Legacy Sensor 75 times.', 'sessions', 75),
    ('stage_master', 'Stage Master', 'Track for 8 hours in total.', 'hours', 8),
    ('last_encore', 'Last Encore', 'Earn 5,000 XP.', 'xp', 5000),
    ('silver_camera', 'Silver Camera', 'Save 30 Photo Booth pictures.', 'photos', 30),
    ('dance_royalty', 'Dance Royalty', 'Use Legacy Sensor 100 times.', 'sessions', 100),
    ('perfect_moment', 'Perfect Moment', 'Reach 95% Best Confidence.', 'confidence', 95),
)

# Deliberately limit the *newly gated* subset. Existing saved border stays available.
# Each cosmetic identifier corresponds to exactly one user-supplied ZIP member.
BORDER_GOALS = (
    ('Autumn', 'Autumn Glow', 'EXPLORE', 'sessions', 12),
    ('Alchemy', 'Alchemist', 'PARTY', 'xp', 1200),
    ('Angel', 'Angel Wings', 'SHINE', 'photos', 8),
    ('AphroditeShell', 'Aphrodite Shell', 'WORKOUT', 'hours', 3),
    ('BBFForever', 'Best Friends Forever', 'EXPLORE', 'sessions', 25),
    ('Butterfly', 'Butterfly Dreams', 'SHINE', 'photos', 16),
    ('Cyber', 'Cyber Star', 'WORKOUT', 'confidence', 75),
    ('Firework', 'Firework Night', 'PARTY', 'sessions', 35),
    ('Jungle', 'Jungle Explorer', 'RISE', 'hours', 5),
    ('Gold', 'Golden Moment', 'RISE', 'xp', 3200),
)
BORDER_RULES = {f'Borders/Border_{name}.png': (title, group, kind, float(goal))
                for name, title, group, kind, goal in BORDER_GOALS}



# A handful of animated Dancer Card looks from NOWE ASSESTY.zip now have
# real permanent goals. Normal gallery thumbnails stay static as requested.
COACH_AVATAR_GOALS = (
    ('AllTheGoodGirlsPhoenix', 'AllTheGoodGirlsPhoenix_Base', 'Phoenix Rising', 'EXPLORE', 'sessions', 18),
    ('AlwaysLookOnCthylla', 'AlwaysLookOnCthylla_Cthulhu', 'Deep Sea Dreams', 'WORKOUT', 'hours', 2),
    ('EuphoriaCrystal', 'EuphoriaCrystal_Base', 'Crystal Spotlight', 'SHINE', 'photos', 6),
    ('HowYouLikeThatKassy', 'HowYouLikeThatKassy_Base', 'Kassy On Stage', 'PARTY', 'xp', 1300),
    ('BoombayahSo', 'BoombayahSo_RedPanda', 'Red Panda Power', 'SHINE', 'photos', 14),
    ('ButtonsOnyx', 'ButtonsOnyx_Genie', 'Genie Energy', 'RISE', 'xp', 2400),
    ('HotNColdTheBride', 'HotNColdTheBride_Base', 'Hot & Cold', 'EXPLORE', 'sessions', 36),
    ('Gigavolt', 'Gigavolt_Thinking', 'Gigavolt Master', 'WORKOUT', 'confidence', 82),
)
AVATAR_RULES = {
    'avatary/'+folder+'/StaticTextures/'+name+'_DancerCard.png':
        (title, group, kind, float(goal))
    for folder,name,title,group,kind,goal in COACH_AVATAR_GOALS
}


def cosmetic_state(category, path, profile):
    if category == 'Borders':
        return border_state(path, profile)
    if category not in ('Avatars','Avatar styles'):
        return True, '', ''
    rule = AVATAR_RULES.get(str(path))
    if not rule:
        return True, '', ''
    title,_,kind,goal=rule
    current=profile.get('v17_preview_cosmetics',{}) or {}
    saved=(current.get('Avatars') or current.get('Avatar styles')) if isinstance(current,dict) else ''
    if str(saved)==str(path):
        return True,title,description(kind,goal)
    return metric(profile,kind)>=goal,title,description(kind,goal)

def _number(profile, key):
    try:
        return max(0.0, float(profile.get(key, 0) or 0))
    except (TypeError, ValueError):
        return 0.0


def metric(profile, kind):
    if kind == 'sessions': return _number(profile, 'sessions')
    if kind == 'photos': return _number(profile, 'photo_count')
    if kind == 'xp': return _number(profile, 'xp')
    if kind == 'confidence': return _number(profile, 'best_confidence')
    if kind == 'hours': return _number(profile, 'dance_seconds')/3600.0
    return 0.0


def description(kind, goal):
    n = int(goal)
    return {
        'sessions': f'Complete {n} Legacy Sensor sessions.',
        'photos': f'Save {n} Photo Booth photos.',
        'xp': f'Earn {n:,} XP.',
        'confidence': f'Reach {n}% Best Confidence.',
        'hours': f'Dance for {n} hours in total.',
    }.get(kind, 'Complete this challenge.')


def border_state(path, profile):
    """Return (eligible, title, detail). Never lock the currently saved border."""
    rule = BORDER_RULES.get(str(path))
    if not rule:
        return True, '', ''
    title, _, kind, goal = rule
    cosmetic = profile.get('v17_preview_cosmetics', {}) or {}
    saved = cosmetic.get('Borders', '') if isinstance(cosmetic, dict) else ''
    if str(saved) == str(path):
        return True, title, description(kind, goal)
    return metric(profile, kind) >= goal, title, description(kind, goal)


def extra_border_steps(host, profile):
    result = []
    archive = None
    try:
        import zipfile
        # Only check names, never load 400 MB of textures into memory.
        candidate = getattr(getattr(host, '_v17_asset_catalog', None), 'path', None)
        for loc in (candidate, ROOT/'NOWE ASSESTY.zip', ROOT/'assets'/'NOWE ASSESTY.zip',
                    Path(sys.executable).resolve().parent/'NOWE ASSESTY.zip'):
            if loc and os.path.isfile(str(loc)):
                archive = str(loc)
                break
        if not archive:
            return []
        with zipfile.ZipFile(archive) as z:
            names = set(z.namelist())
    except (OSError, ValueError, ImportError):
        return []
    for path, (title, group, kind, goal) in BORDER_RULES.items():
        if path not in names:
            continue
        owned, _, _ = border_state(path, profile)
        value = max(goal, metric(profile,kind)) if owned else metric(profile,kind)
        name = path.rsplit('/', 1)[-1]
        art = ART/name
        result.append(dict(key='border:'+name, title=title,
                           detail=description(kind,goal), group=group,
                           value=value, goal=goal, reward_type='border',
                           art=str(art) if art.is_file() else ''))
    for path,(title,group,kind,goal) in AVATAR_RULES.items():
        if path not in names: continue
        owned,_,_=cosmetic_state('Avatars',path,profile)
        value=max(goal,metric(profile,kind)) if owned else metric(profile,kind)
        art=AVATAR_ART/(path.rsplit('/',1)[-1].replace('_DancerCard.png','_Square.png'))
        result.append(dict(key='dancer:'+path, title=title,
                           detail=description(kind,goal),group=group,
                           value=value,goal=goal,reward_type='avatar',
                           art=str(art) if art.is_file() else ''))
    return result


def _patch_studio():
    """Enforce border quests in the gallery, never changing selected cosmetics."""
    try:
        import legacy_v17_studio as studio
        from PySide6.QtCore import Qt, QRectF
        from PySide6.QtGui import QPainter, QColor, QPen, QFont
    except ImportError as error:
        print('[Legacy Patch V] Gallery overlay unavailable:', error)
        return
    if getattr(studio.LockerRoom, '_legacy_v_quest_patch', False):
        return
    orig_select = studio.LockerRoom.select
    orig_populate = studio.LockerRoom.populate
    orig_paint = studio.ArtGalleryTile.paintEvent

    def guarded_select(self, category, path):
        if category in ('Borders','Avatars','Avatar styles'):
            profile = dict(self.host.profile)
            # If progress changed while the Locker Room was open, read live profile.
            try:
                profile = self.host._v17_load_profile()
            except (AttributeError, TypeError, OSError):
                pass
            enabled, title, detail = cosmetic_state(category,path, profile)
            if not enabled:
                try:
                    self.host._queue_coach_toast('REWARD LOCKED',
                        f'{title}: {detail}', sound='locked')
                except Exception:
                    pass
                return
        return orig_select(self, category, path)

    def marked_populate(self):
        out = orig_populate(self)
        if self.category not in ('Borders','Avatars','Avatar styles'):
            return out
        try:
            profile = dict(self.host.profile)
            try: profile = self.host._v17_load_profile()
            except (AttributeError, TypeError, OSError): pass
            entries = self.entries()
            start = self.page * self.ITEMS_PER_PAGE
            for i, entry in enumerate(entries[start:start+self.ITEMS_PER_PAGE]):
                item = self.grid.itemAtPosition(i//4, i%4)
                widget = item.widget() if item else None
                if widget is None: continue
                unlocked, _, _ = cosmetic_state(self.category,entry[1],profile)
                widget._legacy_v_locked = not unlocked
                # A locked item remains clickable to show its unlock requirement.
                widget.update()
        except Exception as error:
            print('[Legacy Patch V] Border gallery fallback:', error)
        return out

    def painted_tile(self, event):
        orig_paint(self, event)
        if not getattr(self, '_legacy_v_locked', False):
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        bounds = QRectF(self.rect()).adjusted(3,3,-3,-3)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(14,5,40,158))
        p.drawRoundedRect(bounds, 15,15)
        p.setPen(QPen(QColor('#EBC8FF'),1.5))
        p.setFont(QFont('Segoe UI', 13, QFont.Bold))
        p.drawText(bounds, Qt.AlignCenter, '🔒')
        p.end()

    studio.LockerRoom.select = guarded_select
    studio.LockerRoom.populate = marked_populate
    studio.ArtGalleryTile.paintEvent = painted_tile
    studio.LockerRoom._legacy_v_quest_patch = True


def install_reward_extensions(host):
    """Run exactly once while the main UI is constructed."""
    try:
        module = sys.modules.get(type(host).__module__)
        original = getattr(module, '_challenge_definitions', None)
        if callable(original) and not getattr(original, '_legacy_v_wrapped', False):
            def plus_definitions():
                old = original()
                used = {int(x['reward_index']) for x in old}
                next_index = max(used or {0}) + 1
                count = len(module._asset_files('avatars'))
                bonus = []
                for off, (ident, title, desc, kind, goal) in enumerate(BONUS_AVATARS):
                    idx = next_index + off
                    if idx >= count:
                        break
                    bonus.append({'id':'v_'+ident, 'title':title, 'desc':desc,
                                  'type':kind, 'goal':goal, 'reward_index':idx})
                return old + bonus
            plus_definitions._legacy_v_wrapped = True
            module._challenge_definitions = plus_definitions
        _patch_studio()
        print('[Legacy Patch V] Avatar and border quests ready.')
    except Exception as exc:
        # Cosmetics and UI should never stop sensor startup.
        print('[Legacy Patch V] Non-critical challenge extension fallback:', exc)
