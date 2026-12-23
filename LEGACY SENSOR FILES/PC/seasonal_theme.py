# -*- coding: utf-8 -*-
"""
Legacy Sensor - seasonal UI (v1.6.1 BETA)

Halloween : every day from 1 to 31 October
Christmas : every day from 1 to 31 December
Other days: nothing is changed, the normal UI is untouched.

What it does
  * Background : the seasonal picture with a SMALL blur, drawn behind the UI.
  * Theme      : sidebar, cards, buttons are re-coloured (Halloween purple/orange,
                 Christmas red/green) through one extra style sheet on the root widget.
  * Decoration : cobwebs in the corners + hanging spiders (Halloween), snow/leaves/mini
                 sprites, and a small pumpkin/gift badge in the header.

Why it does not lag
  The moving parts (particles, spiders, badge animation) are painted in a SEPARATE
  transparent, click-through window that lies above the launcher. The launcher itself
  is not repainted for them, so the cards with drop-shadow effects are never re-rendered.
  Earlier build drew the particles inside the launcher, which forced Qt to re-render
  every shadowed card 30x per second.

Safety
  Runs only in the launcher window (it closes on "Start Sensor"), so camera, tracking and
  game output are never touched. Pauses when minimized / inactive, hides during the
  intro and the phone QR dialog, slows down or stops if the UI thread is busy.
  Every public call is wrapped; a failure simply leaves the normal UI.

Optional keys in LegacySensor_settings.json
  "seasonal_theme"       : "auto" (default) | "off" | "halloween" | "christmas"
  "seasonal_animations"  : true (default) | false  (false = no moving effects)
  "seasonal_tiles"       : true (default) | false  (false = keep the normal colours)
  "seasonal_webs"        : true (default) | false  (cobwebs + spiders)
  "seasonal_bg_opacity"  : 0.0 - 1.0 (default 0.95)
  "seasonal_audio"       : true (default) | false  (false = normal menu music, no seasonal sounds)
The theme, music, effects and cobwebs are changed live from Settings -> Appearance & Themes (v1.6.1).
Test override: environment variable LEGACYSENSOR_SEASON=halloween|christmas|off
"""
import datetime
import importlib
import math
import os
import random
import sys
import time

# ----------------------------------------------------------------------------------
# Season selection (pure python)
# ----------------------------------------------------------------------------------
SEASON_HALLOWEEN = "halloween"
SEASON_CHRISTMAS = "christmas"

_OFF_WORDS = ("off", "none", "false", "0", "disabled", "disable", "normal")


def season_for_date(day):
    """Halloween = whole of October, Christmas = whole of December."""
    if day.month == 10:
        return SEASON_HALLOWEEN
    if day.month == 12:
        return SEASON_CHRISTMAS
    return None


def active_season(cfg=None, today=None):
    mode = os.environ.get("LEGACYSENSOR_SEASON")
    if not mode:
        mode = (cfg or {}).get("seasonal_theme", "auto")
    mode = str(mode).strip().lower()
    if mode in _OFF_WORDS:
        return None
    if mode in (SEASON_HALLOWEEN, SEASON_CHRISTMAS):
        return mode
    return season_for_date(today or datetime.date.today())


# "QWidget " in front of every selector raises specificity by one, so these rules win over
# the application's own style sheet no matter which one Qt applies first.
_FADE_L = "qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 rgba(24,8,48,175), stop:1 rgba(24,8,48,0))"

_QSS_TEMPLATE = """
QWidget #Sidebar { background: qlineargradient(x1:0,y1:0,x2:0,y2:1,
    stop:0 rgba(%(side_a)s,248), stop:0.55 rgba(%(side_b)s,248), stop:1 rgba(%(side_c)s,248));
    border-right: 2px solid rgba(%(b1)s,210); }
QWidget #Version { color:%(version)s; }
QWidget QPushButton#Nav { color:%(nav_text)s; }
QWidget QPushButton#Nav:hover { background:rgba(%(b1)s,80); }
QWidget QPushButton#Nav[active="true"] { background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
    stop:0 %(nav_a)s, stop:1 %(nav_b)s); color:%(nav_active_text)s; font-weight:700; border:1px solid %(acc)s; }
QWidget #HeaderTitle { color:%(hdr1)s; background:%(fade)s; border-radius:8px; padding:2px 8px; }
QWidget #HeaderSub { color:%(hdr2)s; background:%(fade)s; border-radius:8px; padding:1px 8px; }
QWidget #Card { background: qlineargradient(x1:0,y1:0,x2:1,y2:1,
    stop:0 rgba(%(card_a)s,250), stop:1 rgba(%(card_b)s,250));
    border:1px solid rgba(%(b1)s,175); border-radius:16px; }
QWidget #SoftCard { background:rgba(%(card_a)s,250); border:1px solid rgba(%(b2)s,175); border-radius:13px; }
QWidget #DailyTaskCard { background:rgba(%(card_a)s,238); border:1px solid rgba(%(b1)s,150); border-radius:14px; }
QWidget #StatCard { background:rgba(%(card_a)s,238); border:1px solid rgba(%(b1)s,150); border-radius:13px; }
QWidget #MiniNavCard { background:rgba(%(card_a)s,242); border:1px solid rgba(%(b1)s,150); border-radius:14px; }
QWidget #PhotoDrawer { background:rgba(%(card_a)s,238); border:1px solid rgba(%(b1)s,140); border-radius:16px; }
QWidget QPushButton#Preset { background:rgba(%(card_a)s,250); border:1px solid %(preset_border)s; color:%(preset_text)s; }
QWidget QPushButton#Preset:hover { border-color:%(acc)s; background:%(hover_bg)s; }
QWidget QPushButton#Preset[active="true"] { background:%(acc)s; border:1px solid %(acc)s; color:white; }
QWidget QPushButton#Start { background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 %(acc)s, stop:1 %(acc2)s); }
QWidget QPushButton#Start:hover { background:%(acc_dark)s; }
QWidget QPushButton#Save { background:%(save_bg)s; color:%(save_text)s; border:1px solid %(preset_border)s; }
QWidget QPushButton#Save:hover { background:%(hover_bg)s; }
QWidget QPushButton#Action { background:%(acc)s; }
QWidget QPushButton#Secondary { background:%(save_bg)s; border:1px solid %(preset_border)s; }
QWidget QPushButton#ShareButton { color:%(save_text)s; }
QWidget #StatusPanel { background:%(status_bg)s; border:1px solid %(acc)s; }
QWidget QPushButton#AssetTile { background:rgba(%(card_b)s,222); border:1px solid rgba(%(b1)s,150); }
QWidget QPushButton#AssetTile:hover { background:rgba(%(card_a)s,245); border:1px solid %(acc)s; }
QWidget QPushButton#AssetTile[selected="true"] { background:%(hover_bg)s; border:2px solid %(acc)s; }
QWidget QPushButton#PhotoTab[active="true"] { background:%(hover_bg)s; border:1px solid %(acc)s; color:%(nav_active_text)s; }
QWidget QProgressBar#XPBar::chunk { background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 %(acc)s, stop:1 %(acc2)s); }
QWidget QProgressBar#ChallengeBar::chunk { background:%(acc)s; border-radius:4px; }
QWidget #PurpleBadge { background:%(badge1_bg)s; color:%(badge1_fg)s; border-radius:9px; padding:7px 9px; font-weight:700; }
QWidget #PinkBadge { background:%(badge2_bg)s; color:%(badge2_fg)s; border-radius:9px; padding:7px 9px; font-weight:700; }
QWidget QScrollBar::handle:vertical { background:rgba(%(b1)s,175); }
QWidget QScrollBar::handle:vertical:hover { background:rgba(%(b1)s,235); }
QWidget QLineEdit:focus { border:1px solid %(acc)s; }
"""

_PAL_HALLOWEEN = dict(
    fade=_FADE_L,
    side_a="236,220,255", side_b="246,232,255", side_c="255,220,182",
    b1="255,138,31", b2="190,140,240",
    version="#7A3FC0", nav_text="#33145E", nav_a="#FFB45E", nav_b="#E3C0FF",
    nav_active_text="#3B0F6B", acc="#FF7A1A", acc2="#FFA04A", acc_dark="#F06A0A",
    hdr1="#FFF3E0", hdr2="#EADCFF",
    card_a="255,249,240", card_b="244,233,255",
    preset_border="#F0A860", preset_text="#4A1D80", hover_bg="#FFEBD2",
    save_bg="#FFF6EC", save_text="#6B36C9", status_bg="#1B0F2E",
    badge1_bg="#EBDDFF", badge1_fg="#5B25B8", badge2_bg="#FFE2C2", badge2_fg="#B54D00",
)

_PAL_CHRISTMAS = dict(
    fade=_FADE_L,
    side_a="255,236,238", side_b="255,246,244", side_c="226,247,232",
    b1="214,48,66", b2="70,160,100",
    version="#B02A3E", nav_text="#4A1620", nav_a="#FFC2C8", nav_b="#BFE9C9",
    nav_active_text="#7A1020", acc="#D63042", acc2="#F0556A", acc_dark="#BE2436",
    hdr1="#FFF6E6", hdr2="#FFE6E6",
    card_a="255,250,250", card_b="238,250,241",
    preset_border="#E9A0A8", preset_text="#5A1A24", hover_bg="#FFE8E8",
    save_bg="#F4FBF6", save_text="#1F7A44", status_bg="#0F2418",
    badge1_bg="#DDF3E4", badge1_fg="#1F7A44", badge2_bg="#FFE0E3", badge2_fg="#B02A3E",
)

_QSS_HALLOWEEN = _QSS_TEMPLATE % _PAL_HALLOWEEN
_QSS_CHRISTMAS = _QSS_TEMPLATE % _PAL_CHRISTMAS

SEASONS = {
    SEASON_HALLOWEEN: dict(
        folder="halloween",
        glow=(255, 140, 40),
        scrim=26,                 # very light dark tint over the picture (0-255)
        qss=_QSS_HALLOWEEN,
        webs=True,
        badge=["pumpkins_1.png", "pumpkins_2.png"],
        minis=["pumpkins_2.png"],
        music="music_halloween_ambience.mp3",            # replaces the menu music, loops
        sfx=["sfx_halloween_01.mp3", "sfx_halloween_03.mp3"],   # wolf howl etc., now and then
        particles=[("leaf", 14), ("ember", 10), ("mini", 3)],
        # (anchor mode, value, rope min, rope max, speed)  anchor: left px / right px / fraction of width
        spiders=[("left", 15, 18, 34, 0.55), ("frac", 0.62, 14, 26, 0.80), ("right", 15, 20, 36, 0.65)],
    ),
    SEASON_CHRISTMAS: dict(
        folder="christmas",
        glow=(255, 95, 110),
        scrim=18,
        qss=_QSS_CHRISTMAS,
        webs=False,
        badge=["gift_1.png", "gift_2.png"],
        minis=["gift_1.png", "gift_2.png"],
        music="music_last_christmas_instrumental.mp3",   # replaces the menu music, loops
        sfx=["sfx_christmas_02.mp3", "sfx_christmas_03.mp3", "sfx_christmas_06.mp3"],  # "ho-ho-ho"
        particles=[("snow", 36), ("flake", 7), ("mini", 3)],
        spiders=[],
    ),
}

_RUNTIME_CFG = {}          # settings dict, filled by attach(); used by menu_music_relpath()


def menu_music_relpath(cfg=None):
    """Relative asset path of the seasonal menu track (it replaces the normal menu music and is
    looped by the application's own player), or None when the normal track should play."""
    cfg = cfg if cfg is not None else _RUNTIME_CFG
    if not bool(cfg.get("seasonal_audio", True)):
        return None
    season = active_season(cfg)
    if season is None:
        return None
    name = SEASONS[season].get("music")
    if not name:
        return None
    return os.path.join("assets", "seasonal", SEASONS[season]["folder"], name)


def next_sfx_delay(rnd=random):
    """Seconds until the next seasonal sound effect (rare enough to stay a pleasant surprise)."""
    return rnd.uniform(50.0, 110.0)


def pick_sfx(names, last=None, rnd=random):
    """Random sound, never the same one twice in a row (when there is a choice)."""
    if not names:
        return None
    pool = [n for n in names if n != last] or list(names)
    return rnd.choice(pool)


# nominal pixel size of each particle kind (before the per-particle size factor)
_BASE_PX = {"leaf": 26, "ember": 18, "snow": 12, "flake": 24, "mini": 48}


# ----------------------------------------------------------------------------------
# Particle simulation (pure python, no Qt - unit-testable)
# ----------------------------------------------------------------------------------
class Particle(object):
    __slots__ = ("kind", "x", "y", "x0", "vx", "vy", "amp", "freq", "phase", "rot", "vrot",
                 "size", "base_alpha", "a", "var", "r", "box", "flick")

    def __init__(self):
        self.box = None
        self.rot = 0.0
        self.vrot = 0.0
        self.a = 0.0


class ParticleField(object):
    def __init__(self, spec, w, h, scale=1.0, seed=None):
        self.rnd = random.Random(seed)
        self.w = max(1, int(w))
        self.h = max(1, int(h))
        self.t = 0.0
        self.items = []
        for kind, count in spec:
            n = max(1, int(round(count * scale)))
            for _ in range(n):
                self.items.append(self._make(kind, True))

    @staticmethod
    def scale_for(w, h):
        """More particles on big windows, fewer on small ones (kept subtle)."""
        ref = math.sqrt(1280.0 * 760.0)
        return max(0.6, min(1.5, math.sqrt(max(1, w) * max(1, h)) / ref))

    def resize(self, w, h):
        self.w = max(1, int(w))
        self.h = max(1, int(h))
        for p in self.items:
            if p.x0 > self.w + 40:
                p.x0 = self.rnd.uniform(0, self.w)

    def _make(self, kind, initial=False):
        r = self.rnd
        p = Particle()
        p.kind = kind
        p.phase = r.uniform(0, 6.2832)
        p.var = r.randint(0, 7)
        p.flick = r.uniform(2.0, 5.0)
        if kind == "leaf":
            p.size = r.uniform(0.75, 1.15)
            p.vy = r.uniform(34, 64)
            p.vx = r.uniform(-6, 10)
            p.amp = r.uniform(18, 46)
            p.freq = r.uniform(0.5, 1.1)
            p.rot = r.uniform(0, 360)
            p.vrot = r.choice((-1, 1)) * r.uniform(35, 95)
            p.base_alpha = r.uniform(0.5, 0.8)
        elif kind == "ember":
            p.size = r.uniform(0.5, 1.1)
            p.vy = -r.uniform(12, 30)
            p.vx = r.uniform(-5, 5)
            p.amp = r.uniform(14, 30)
            p.freq = r.uniform(0.8, 1.6)
            p.base_alpha = r.uniform(0.35, 0.75)
        elif kind == "snow":
            p.size = r.uniform(0.35, 0.9)
            p.vy = r.uniform(26, 60) * (0.6 + p.size)
            p.vx = r.uniform(-8, 4)
            p.amp = r.uniform(8, 22)
            p.freq = r.uniform(0.4, 1.0)
            p.base_alpha = r.uniform(0.5, 0.9)
        elif kind == "flake":
            p.size = r.uniform(0.55, 1.0)
            p.vy = r.uniform(20, 40)
            p.vx = r.uniform(-6, 3)
            p.amp = r.uniform(10, 26)
            p.freq = r.uniform(0.4, 0.9)
            p.rot = r.uniform(0, 360)
            p.vrot = r.choice((-1, 1)) * r.uniform(10, 35)
            p.base_alpha = r.uniform(0.6, 0.9)
        else:  # "mini" decorative sprite (small pumpkin / gift)
            p.size = r.uniform(0.85, 1.15)
            p.vy = r.uniform(18, 30)
            p.vx = r.uniform(-3, 3)
            p.amp = r.uniform(24, 48)
            p.freq = r.uniform(0.35, 0.7)
            p.base_alpha = r.uniform(0.62, 0.8)
        p.r = _BASE_PX.get(kind, 24) * p.size * 0.8 + 2.0
        m = p.r + 10
        p.x0 = r.uniform(0, self.w)
        if initial:
            p.y = r.uniform(-m, self.h + m)
        else:
            p.y = -m if p.vy > 0 else self.h + m
        p.x = p.x0
        p.a = p.base_alpha
        return p

    def step(self, dt):
        dt = max(0.0, min(dt, 0.1))
        self.t += dt
        t = self.t
        for p in self.items:
            p.x0 += p.vx * dt
            p.y += p.vy * dt
            p.x = p.x0 + math.sin(t * p.freq + p.phase) * p.amp
            if p.kind == "mini":
                p.rot = math.sin(t * p.freq * 1.3 + p.phase) * 14.0
            elif p.vrot:
                p.rot += p.vrot * dt
            if p.kind == "ember":
                p.a = p.base_alpha * (0.65 + 0.35 * math.sin(t * p.flick + p.phase * 2.0))
            m = p.r + 10
            if p.vy > 0 and p.y > self.h + m:
                p.y = -m
                p.x0 = self.rnd.uniform(0, self.w)
            elif p.vy < 0 and p.y < -m:
                p.y = self.h + m
                p.x0 = self.rnd.uniform(0, self.w)
            if p.x0 < -m - p.amp:
                p.x0 = self.w + m
            elif p.x0 > self.w + m + p.amp:
                p.x0 = -m


class SpiderSwing(object):
    """A spider hanging on a thread from the top edge: rope length bobs, body swings."""

    def __init__(self, mode, value, rope_min, rope_max, speed, phase):
        self.mode = mode
        self.value = value
        self.rope_min = float(rope_min)
        self.rope_max = float(rope_max)
        self.speed = float(speed)
        self.phase = float(phase)

    def anchor_x(self, w):
        if self.mode == "left":
            return float(self.value)
        if self.mode == "right":
            return float(w - self.value)
        return float(self.value) * w

    def state(self, t, w):
        """-> (anchor_x, end_x, end_y, angle_deg). The rope runs anchor -> end."""
        mid = (self.rope_min + self.rope_max) / 2.0
        amp = (self.rope_max - self.rope_min) / 2.0
        rope = mid + amp * math.sin(t * self.speed + self.phase)
        ang = 7.0 * math.sin(t * self.speed * 1.9 + self.phase * 1.7)
        ax = self.anchor_x(w)
        rad = math.radians(ang)
        return ax, ax + rope * math.sin(rad), rope * math.cos(rad), ang


# ----------------------------------------------------------------------------------
# Qt part (PySide6 for the normal build, PySide2 for the Win8.1 build)
# ----------------------------------------------------------------------------------
def _import_qt():
    order = ("PySide6", "PySide2")
    if "PySide2.QtWidgets" in sys.modules and "PySide6.QtWidgets" not in sys.modules:
        order = ("PySide2", "PySide6")
    last = None
    for name in order:
        try:
            core = importlib.import_module(name + ".QtCore")
            gui = importlib.import_module(name + ".QtGui")
            widgets = importlib.import_module(name + ".QtWidgets")
            return core, gui, widgets
        except Exception as e:  # pragma: no cover
            last = e
    raise ImportError("No Qt binding available: %s" % last)


_QtCore, _QtGui, _QtWidgets = _import_qt()
Qt = _QtCore.Qt
QObject = _QtCore.QObject
QTimer = _QtCore.QTimer
QRect = _QtCore.QRect
QPoint = _QtCore.QPoint
QPointF = _QtCore.QPointF
QEvent = _QtCore.QEvent
QEasingCurve = _QtCore.QEasingCurve
QVariantAnimation = _QtCore.QVariantAnimation
QColor = _QtGui.QColor
QPainter = _QtGui.QPainter
QPixmap = _QtGui.QPixmap
QImage = _QtGui.QImage
QPen = _QtGui.QPen
QBrush = _QtGui.QBrush
QPainterPath = _QtGui.QPainterPath
QLinearGradient = _QtGui.QLinearGradient
QRadialGradient = _QtGui.QRadialGradient
QTransform = _QtGui.QTransform
QWidget = _QtWidgets.QWidget

_LEAF_COLORS = [(214, 110, 30), (234, 152, 42), (176, 78, 24), (198, 64, 40)]


def _new_image(w, h):
    img = QImage(int(w), int(h), QImage.Format_ARGB32_Premultiplied)
    img.fill(0)
    return img


def _make_leaf(color):
    img = _new_image(28, 28)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    path = QPainterPath()
    path.moveTo(14, 2)
    path.cubicTo(25, 7, 26, 20, 14, 26)
    path.cubicTo(2, 20, 3, 7, 14, 2)
    p.setPen(QPen(QColor(90, 40, 10, 150), 1.0))
    p.setBrush(QBrush(QColor(color[0], color[1], color[2], 235)))
    p.drawPath(path)
    p.setPen(QPen(QColor(90, 40, 10, 170), 1.1, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(14, 3, 14, 27)
    p.drawLine(14, 12, 9, 8)
    p.drawLine(14, 12, 19, 8)
    p.drawLine(14, 18, 9, 14)
    p.drawLine(14, 18, 19, 14)
    p.end()
    return QPixmap.fromImage(img)


def _make_glow(color, size=20):
    img = _new_image(size, size)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    c = size / 2.0
    g = QRadialGradient(c, c, c)
    g.setColorAt(0.0, QColor(255, 235, 170, 255))
    g.setColorAt(0.25, QColor(color[0], color[1], color[2], 210))
    g.setColorAt(1.0, QColor(color[0], color[1], color[2], 0))
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(g))
    p.drawEllipse(0, 0, size, size)
    p.end()
    return QPixmap.fromImage(img)


def _make_snow_dot(size=14):
    img = _new_image(size, size)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    c = size / 2.0
    g = QRadialGradient(c, c, c)
    g.setColorAt(0.0, QColor(255, 255, 255, 255))
    g.setColorAt(0.55, QColor(255, 255, 255, 190))
    g.setColorAt(1.0, QColor(255, 255, 255, 0))
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(g))
    p.drawEllipse(0, 0, size, size)
    p.end()
    return QPixmap.fromImage(img)


def _make_flake(size=26):
    img = _new_image(size, size)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.translate(size / 2.0, size / 2.0)
    p.setPen(QPen(QColor(255, 255, 255, 235), 1.6, Qt.SolidLine, Qt.RoundCap))
    arm = size / 2.0 - 2.0
    for i in range(6):
        p.save()
        p.rotate(i * 60.0)
        p.drawLine(QPointF(0, 0), QPointF(0, -arm))
        p.drawLine(QPointF(0, -arm * 0.55), QPointF(-arm * 0.22, -arm * 0.8))
        p.drawLine(QPointF(0, -arm * 0.55), QPointF(arm * 0.22, -arm * 0.8))
        p.restore()
    p.end()
    return QPixmap.fromImage(img)


def _make_web(radius):
    """Corner cobweb for the TOP-LEFT corner (the other corners are mirrored copies)."""
    r = int(radius)
    img = _new_image(r, r)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(238, 228, 255, 185), 1.0))
    angles = [0.0, 22.5, 45.0, 67.5, 90.0]
    reach = r - 2.0

    def pt(rad, deg):
        a = math.radians(deg)
        return QPointF(rad * math.cos(a), rad * math.sin(a))

    for a in angles:
        p.drawLine(QPointF(0, 0), pt(reach, a))
    for ring in (0.22, 0.42, 0.62, 0.82, 1.0):
        rr = reach * ring
        path = QPainterPath()
        path.moveTo(pt(rr, angles[0]))
        for i in range(len(angles) - 1):
            mid = (angles[i] + angles[i + 1]) / 2.0
            path.quadTo(pt(rr * 0.86, mid), pt(rr, angles[i + 1]))
        p.drawPath(path)
    # fade out away from the corner
    p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
    g = QRadialGradient(0, 0, r)
    g.setColorAt(0.0, QColor(0, 0, 0, 255))
    g.setColorAt(0.65, QColor(0, 0, 0, 215))
    g.setColorAt(1.0, QColor(0, 0, 0, 0))
    p.fillRect(0, 0, r, r, QBrush(g))
    p.end()
    return QPixmap.fromImage(img)


_SPIDER_C = 22          # centre of the 44x44 spider pixmap
_SPIDER_HEAD_TOP = 11   # distance from centre to the point where the thread attaches


def _make_spider(size=44):
    img = _new_image(size, size)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    c = size / 2.0
    dark = QColor(26, 14, 38)
    rim = QColor(200, 150, 255, 190)
    # legs: rim first (slightly thicker), then the dark leg on top
    for pen in (QPen(rim, 3.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin),
                QPen(dark, 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)):
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        for side in (-1, 1):
            for dy, reach, lift in ((-5, 15, -9), (-1, 18, -3), (3, 18, 5), (7, 14, 11)):
                path = QPainterPath()
                path.moveTo(c + side * 3, c + dy * 0.5 + 2)
                path.lineTo(c + side * reach * 0.55, c + dy - 7)
                path.lineTo(c + side * reach, c + dy + lift)
                p.drawPath(path)
    p.setPen(QPen(rim, 1.2))
    p.setBrush(QBrush(dark))
    p.drawEllipse(QPointF(c, c + 5), 7.5, 9.0)       # abdomen
    p.drawEllipse(QPointF(c, c - 6), 5.0, 5.0)       # head
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(QColor(170, 110, 230, 120)))
    p.drawEllipse(QPointF(c - 2.5, c + 2.5), 2.4, 3.2)   # gloss
    p.setBrush(QBrush(QColor(255, 150, 40)))
    p.drawEllipse(QPointF(c - 2.0, c - 7.0), 1.4, 1.4)   # eyes
    p.drawEllipse(QPointF(c + 2.0, c - 7.0), 1.4, 1.4)
    p.end()
    return QPixmap.fromImage(img)


def _compose_background(path, max_w=1280):
    """Sharp picture + a SMALL blur halo (soft layer under the sharp one). Done once per season."""
    img = QImage(path)
    if img.isNull():
        return None
    if img.width() > max_w:
        img = img.scaledToWidth(max_w, Qt.SmoothTransformation)
    small = img.scaledToWidth(max(96, img.width() // 4), Qt.SmoothTransformation)
    soft = small.scaledToWidth(img.width(), Qt.SmoothTransformation)
    out = _new_image(img.width(), img.height())
    p = QPainter(out)
    p.drawImage(0, 0, soft)
    p.setOpacity(0.55)
    p.drawImage(0, 0, img)
    p.end()
    return out


class _OverlayWindow(QWidget):
    """Transparent, click-through window that lies above the launcher and paints the animations.

    It is a separate top-level window (owned by the launcher), so painting here never makes the
    launcher re-render its widgets or drop-shadow effects."""

    def __init__(self, ctl, owner):
        flags = (Qt.Window | Qt.FramelessWindowHint | Qt.WindowTransparentForInput
                 | Qt.WindowDoesNotAcceptFocus | Qt.NoDropShadowWindowHint)
        QWidget.__init__(self, owner, flags)
        self._ctl = ctl
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.NoFocus)

    def paintEvent(self, event):
        try:
            self._ctl.paint_overlay(self, event.rect())
        except Exception:
            pass


class _Badge(QWidget):
    """Header decoration. It only RESERVES space inside the header layout (so it can never cover a
    button). The animated sprites are painted by the overlay window; if the overlay window is not
    available the badge paints itself, static."""

    def __init__(self, ctl):
        QWidget.__init__(self)
        self._ctl = ctl
        self.pms = []
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setFixedHeight(60)
        self.hide()

    def refresh(self):
        pms = self._ctl.badge_pixmaps(46)
        self.pms = pms
        if not pms:
            self.hide()
            return
        width = sum(pm.width() for pm in pms) + 6 * (len(pms) - 1) + 24
        self.setFixedWidth(min(190, width))
        self.show()

    def paintEvent(self, event):
        try:
            ctl = self._ctl
            if ctl.overlay_ok or not self.pms or ctl.fade <= 0.01:
                return
            p = QPainter(self)
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            p.setOpacity(min(1.0, ctl.fade))
            x = 12.0
            for pm in self.pms:
                p.drawPixmap(QPointF(x, (self.height() - pm.height()) / 2.0), pm)
                x += pm.width() + 6
            p.end()
        except Exception:
            pass


class SeasonalController(QObject):
    def __init__(self, root, asset_resolver, cfg, sfx_player=None, music_restart=None):
        QObject.__init__(self, root)
        self.root = root
        self.win = root.window()
        self.cfg = cfg if isinstance(cfg, dict) else {}
        self._asset = asset_resolver
        self.season = None
        self.spec = None
        self.glow = (255, 140, 40)
        self.fade = 0.0
        self.t = 0.0
        self.field = None
        self.spiders = []
        self.bg_img = None
        self._bg_cache = (None, None)
        self._webs_cache = (None, [])
        self._orig = {}
        self._mini = {}
        self._pm = {}
        self._spider_pm = None
        self._sprite_names = ([], [])
        self.badges = []
        self._anim = None
        self._pending = None
        self._qss_applied = False
        self._last = time.perf_counter()
        self._ema = 0.033
        self._particles_on = True
        self._ov_shown_at = 0.0
        self._ov_was_visible = False
        self._sfx_player = sfx_player          # callable(relative_asset_path, mci_alias)
        self._music_restart = music_restart    # callable() -> restarts the menu music
        self._sfx_last = None
        self._first_apply = True

        self.overlay_ok = False
        self.ow = None
        want_overlay = bool(self.cfg.get("seasonal_overlay", True)) and not bool(self.cfg.get("performance_mode", False))
        if want_overlay:
            try:
                self.ow = _OverlayWindow(self, self.win)
                self.overlay_ok = True
            except Exception as e:
                print("[SEASONAL] overlay window unavailable (static look only):", e)
                self.ow = None
                self.overlay_ok = False

        root.installEventFilter(self)
        if self.win is not None:
            self.win.installEventFilter(self)

        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self._tick)

        self.sync_timer = QTimer(self)
        self.sync_timer.setInterval(400)
        self.sync_timer.timeout.connect(self._sync_overlay)

        self.check_timer = QTimer(self)
        self.check_timer.setInterval(10 * 60 * 1000)
        self.check_timer.timeout.connect(self._check_season)

        self.sfx_timer = QTimer(self)
        self.sfx_timer.setSingleShot(True)
        self.sfx_timer.timeout.connect(self._sfx_fire)

    # -------------------------------------------------------------- public API
    def start(self):
        self.check_timer.start()
        self.sync_timer.start()
        self._apply_season(active_season(self.cfg), animate=False)
        if self.season is None:
            self._set_qss(self._base_qss())      # no season today -> v1.6.1 site look (or classic)
            self.root.update()

    # ---------------------------------------------------- v1.6.1 base look + live refresh
    def _base_qss(self):
        return ""            # no season -> the normal (classic) UI, untouched

    def refresh(self):
        """Re-read the settings (Settings -> Appearance & Themes) and apply them immediately:
        UI style, seasonal theme on/off/forced, effects, cobwebs, music. No restart needed."""
        try:
            before_music = menu_music_relpath(self.cfg)
            want = active_season(self.cfg)
            self._particles_on = bool(self.cfg.get("seasonal_animations", True))
            self._pending = None
            if want != self.season:
                self._apply_season(want, animate=True)
            else:
                self._switch(self.season, False, restart_music=False)
            if self.season is None and self.fade <= 0.0:
                self._set_qss(self._base_qss())
            after_music = menu_music_relpath(self.cfg)
            if after_music != before_music and self._music_restart is not None:
                self._music_restart()          # normal <-> seasonal track
            self.root.update()
            for b in self.badges:
                b.refresh()
        except Exception as e:
            print("[SEASONAL] refresh failed:", e)

    def make_header_badge(self):
        badge = _Badge(self)
        self.badges.append(badge)
        badge.refresh()
        return badge

    def shutdown(self):
        for t in (self.timer, self.sync_timer, self.check_timer, self.sfx_timer):
            try:
                t.stop()
            except Exception:
                pass
        try:
            if self._anim is not None:
                self._anim.stop()
        except Exception:
            pass
        try:
            if self.ow is not None:
                self.ow.hide()
                self.ow.deleteLater()
                self.ow = None
                self.overlay_ok = False
        except Exception:
            pass

    # ------------------------------------------------------------ season logic
    def _check_season(self):
        try:
            wanted = active_season(self.cfg)
            if wanted != self.season and self._pending is None:
                self._apply_season(wanted, animate=True)
        except Exception as e:
            print("[SEASONAL] season check failed:", e)

    def _apply_season(self, season, animate=True):
        if season == self.season:
            return
        if animate and self.season is not None and self.fade > 0.02:
            self._pending = season
            self._animate(0.0, self._after_fade_out)
        else:
            self._switch(season, animate)

    def _after_fade_out(self):
        season, self._pending = self._pending, None
        self._switch(season, True)

    def _set_qss(self, text):
        try:
            if text:
                self.root.setStyleSheet(text)
                self._qss_applied = True
            elif self._qss_applied:
                self.root.setStyleSheet("")
                self._qss_applied = False
        except Exception as e:
            print("[SEASONAL] theme style failed:", e)

    def _switch(self, season, animate, restart_music=True):
        self.timer.stop()
        self.sfx_timer.stop()
        first = self._first_apply
        self._first_apply = False
        self.season = season
        self._bg_cache = (None, None)
        self._webs_cache = (None, [])
        if season is None:
            self.fade = 0.0
            self.field = None
            self.spiders = []
            self.bg_img = None
            self.spec = None
            self._set_qss(self._base_qss())
            for b in self.badges:
                b.refresh()
            self._sync_overlay()
            self.root.update()
            if not first and restart_music:
                self._restart_music()
            return
        spec = SEASONS[season]
        self.spec = spec
        self.glow = spec["glow"]
        self._load_resources(spec)
        self._set_qss(spec["qss"] if bool(self.cfg.get("seasonal_tiles", True)) else self._base_qss())
        w, h = max(1, self.root.width()), max(1, self.root.height())
        self.field = ParticleField(spec["particles"], w, h, ParticleField.scale_for(w, h))
        rnd = random.Random(7)
        self.spiders = []
        if bool(self.cfg.get("seasonal_webs", True)):
            for (mode, val, rmin, rmax, spd) in spec.get("spiders", []):
                self.spiders.append(SpiderSwing(mode, val, rmin, rmax, spd, rnd.uniform(0, 6.28)))
        self._particles_on = bool(self.cfg.get("seasonal_animations", True))
        for b in self.badges:
            b.refresh()
        self._last = time.perf_counter()
        self._ema = 0.033
        self.timer.setInterval(self._base_interval())
        if self._particles_on and self.overlay_ok:
            self.timer.start()
        self._sync_overlay()
        self.fade = 0.0
        self._animate(1.0, None, 1400 if not animate else 1100)
        if not first and restart_music:
            self._restart_music()
        self._schedule_sfx(first=True)

    def _base_interval(self):
        try:
            area = max(1, self.root.width()) * max(1, self.root.height())
        except Exception:
            area = 1000000
        return 33 if area < 2200000 else 50

    def _load_resources(self, spec):
        folder = spec["folder"]

        def path(name):
            return self._asset(os.path.join("assets", "seasonal", folder, name))

        self.bg_img = None
        for name in ("background.jpg", "background.png"):
            try:
                p = path(name)
                if os.path.exists(p):
                    self.bg_img = _compose_background(p)
                    if self.bg_img is not None:
                        break
            except Exception as e:
                print("[SEASONAL] background load failed:", e)
        self._orig = {}
        self._mini = {}
        for name in set(spec["badge"]) | set(spec["minis"]):
            try:
                p = path(name)
                if os.path.exists(p):
                    pm = QPixmap(p)
                    if not pm.isNull():
                        self._orig[name] = pm
                        self._mini[name] = pm.scaledToHeight(48, Qt.SmoothTransformation)
            except Exception as e:
                print("[SEASONAL] sprite load failed:", e)
        self._sprite_names = (list(spec["badge"]), list(spec["minis"]))
        self._spider_pm = _make_spider() if spec.get("spiders") else None
        self._pm = {
            "leaf": [_make_leaf(c) for c in _LEAF_COLORS],
            "ember": [_make_glow(self.glow)],
            "snow": [_make_snow_dot()],
            "flake": [_make_flake()],
            "mini": [self._mini[n] for n in spec["minis"] if n in self._mini],
        }

    def badge_pixmaps(self, height):
        if self.season is None:
            return []
        out = []
        for name in self._sprite_names[0]:
            pm = self._orig.get(name)
            if pm is not None:
                out.append(pm.scaledToHeight(height, Qt.SmoothTransformation))
        return out

    # ------------------------------------------------------------------- audio
    def _audio_on(self):
        return bool(self.cfg.get("seasonal_audio", True))

    def _restart_music(self):
        """The season changed while the app was open: swap the menu track (normal <-> seasonal)."""
        if self._music_restart is None or not self._audio_on():
            return
        try:
            self._music_restart()
        except Exception as e:
            print("[SEASONAL] music restart failed:", e)

    def _schedule_sfx(self, first=False, retry=False):
        names = (self.spec or {}).get("sfx") or []
        if (self._sfx_player is None or not names or not self._audio_on() or self.season is None):
            return
        if retry:
            delay = random.uniform(8.0, 15.0)
        elif first:
            delay = random.uniform(18.0, 32.0)
        else:
            delay = next_sfx_delay()
        self.sfx_timer.start(int(delay * 1000))

    def _sfx_fire(self):
        """Plays one seasonal sound ("ho-ho-ho" ...) now and then. Only while the launcher is
        really in use: visible, not minimized, active, no intro and no phone QR dialog."""
        try:
            if self.season is None or not self._audio_on() or self._sfx_player is None:
                return
            win = self.win
            if (not win.isVisible()) or win.isMinimized() or (not win.isActiveWindow()) \
                    or self._overlay_blocked():
                self._schedule_sfx(retry=True)
                return
            names = (self.spec or {}).get("sfx") or []
            name = pick_sfx(names, self._sfx_last)
            if name:
                self._sfx_last = name
                rel = os.path.join("assets", "seasonal", self.spec["folder"], name)
                self._sfx_player(rel, "legacysensor_season_sfx_qt")
        except Exception as e:
            print("[SEASONAL] sound effect failed:", e)
        self._schedule_sfx()

    # ------------------------------------------------------- overlay window sync
    def _overlay_blocked(self):
        win = self.win
        try:
            if getattr(win, "_startup_overlay", None) is not None:
                return True            # intro / title screen is playing
            dlg = getattr(win, "_phone_dialog", None)
            if dlg is not None and dlg.isVisible():
                return True            # keep the QR code clean
        except Exception:
            pass
        return False

    def _sync_overlay(self):
        """Show / hide the overlay window and keep it exactly on top of the launcher content."""
        ow = self.ow
        if ow is None:
            return
        try:
            win = self.win
            want = (self.season is not None and win.isVisible() and not win.isMinimized()
                    and not self._overlay_blocked() and self.root.width() > 50)
            if want:
                tl = self.root.mapToGlobal(QPoint(0, 0))
                geo = QRect(tl.x(), tl.y(), self.root.width(), self.root.height())
                if ow.geometry() != geo:
                    ow.setGeometry(geo)
                if not ow.isVisible():
                    ow.show()
                    self._ov_shown_at = time.perf_counter()
            elif ow.isVisible():
                ow.hide()
        except Exception as e:
            print("[SEASONAL] overlay sync failed:", e)

    def _overlay_alpha(self):
        """0..1 ramp after the overlay window (re)appears, so nothing pops in."""
        if self._ov_shown_at <= 0.0:
            return 1.0
        return max(0.0, min(1.0, (time.perf_counter() - self._ov_shown_at) / 0.7))

    # --------------------------------------------------------------- animation
    def _animate(self, target, on_done=None, duration=900):
        try:
            if self._anim is not None:
                self._anim.stop()
        except Exception:
            pass
        anim = QVariantAnimation(self)
        anim.setDuration(duration)
        anim.setStartValue(float(self.fade))
        anim.setEndValue(float(target))
        anim.setEasingCurve(QEasingCurve.InOutSine)
        anim.valueChanged.connect(self._set_fade)
        if on_done is not None:
            anim.finished.connect(on_done)
        self._anim = anim
        anim.start()

    def _set_fade(self, value):
        try:
            self.fade = float(value)
        except Exception:
            return
        self.root.update()
        if self.ow is not None and self.ow.isVisible():
            self.ow.update()

    def _tick(self):
        try:
            now = time.perf_counter()
            dt = now - self._last
            self._last = now
            if dt > 0.25:
                dt = 0.033
            win = self.win
            if (not win.isVisible()) or win.isMinimized() or (not win.isActiveWindow()):
                return
            ow = self.ow
            if ow is None or not ow.isVisible():
                return
            # self-protection: UI thread busy -> slow down, then stop animating
            self._ema = self._ema * 0.92 + dt * 0.08
            interval = self.timer.interval()
            base = self._base_interval()
            if interval <= base and self._ema > base / 1000.0 * 1.9:
                self.timer.setInterval(base * 2)
                self._ema = base * 2 / 1000.0
            elif interval > base and self._ema > base / 1000.0 * 4.2:
                self.timer.stop()
                self._particles_on = False
                ow.update()
                return
            self.t += dt
            field = self.field
            if field is not None:
                field.step(dt)
            fully = self._overlay_alpha() < 1.0
            if fully:
                ow.update()
                return
            if field is not None:
                for p in field.items:
                    r = int(p.r) + 1
                    x0, y0 = int(p.x) - r, int(p.y) - r
                    x1, y1 = x0 + 2 * r, y0 + 2 * r
                    if p.box is not None:
                        ox0, oy0, ox1, oy1 = p.box
                        ux0, uy0 = min(x0, ox0), min(y0, oy0)
                        ux1, uy1 = max(x1, ox1), max(y1, oy1)
                    else:
                        ux0, uy0, ux1, uy1 = x0, y0, x1, y1
                    p.box = (x0, y0, x1, y1)
                    ow.update(QRect(ux0, uy0, ux1 - ux0, uy1 - uy0))
            w = self.root.width()
            for sp in self.spiders:
                ax = int(sp.anchor_x(w))
                ow.update(QRect(ax - 32, 0, 64, 58))
            for b in self.badges:
                if b.isVisible() and b.pms:
                    pos = b.mapTo(self.root, QPoint(0, 0))
                    ow.update(QRect(pos.x() - 10, pos.y() - 10, b.width() + 20, b.height() + 20))
        except Exception as e:
            print("[SEASONAL] tick failed, animation stopped:", e)
            self.timer.stop()
            self._particles_on = False

    # ---------------------------------------------------------------- painting
    def _bg_for(self, size):
        src = self.bg_img
        if src is None or src.isNull():
            return None
        key = (size.width(), size.height(), self.season)
        if self._bg_cache[0] == key:
            return self._bg_cache[1]
        sw, sh = size.width(), size.height()
        scaled = src.scaled(size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        x = max(0, (scaled.width() - sw) // 2)
        y = max(0, (scaled.height() - sh) // 2)
        img = scaled.copy(x, y, sw, sh).convertToFormat(QImage.Format_ARGB32_Premultiplied)
        p = QPainter(img)
        scrim = int((self.spec or {}).get("scrim", 0))
        if scrim > 0:
            p.fillRect(0, 0, sw, sh, QColor(12, 4, 28, scrim))
        r, g, b = self.glow
        top = int(sh * 0.78)
        grad = QLinearGradient(0, top, 0, sh)
        grad.setColorAt(0.0, QColor(r, g, b, 0))
        grad.setColorAt(1.0, QColor(r, g, b, 70))
        p.fillRect(QRect(0, top, sw, sh - top), QBrush(grad))
        p.end()
        pm = QPixmap.fromImage(img)
        self._bg_cache = (key, pm)
        return pm

    def paint_background(self, p, rect):
        """Called from DanceBackground.paintEvent, i.e. BEHIND every widget (static, cached)."""
        if self.season is None or self.fade <= 0.01:
            return
        pm = self._bg_for(rect.size())
        if pm is None:
            return
        try:
            opacity = float(self.cfg.get("seasonal_bg_opacity", 0.95))
        except Exception:
            opacity = 0.95
        p.setOpacity(max(0.0, min(1.0, opacity)) * min(1.0, self.fade))
        p.drawPixmap(0, 0, pm)
        p.setOpacity(1.0)

    def _webs_for(self, w, h):
        key = (w, h, self.season)
        if self._webs_cache[0] == key:
            return self._webs_cache[1]
        items = []
        if self.spec and self.spec.get("webs") and bool(self.cfg.get("seasonal_webs", True)):
            big = int(max(90, min(130, w * 0.095)))
            small = int(big * 0.62)
            tl_big, tl_small = _make_web(big), _make_web(small)
            fh = QTransform().scale(-1, 1)
            fv = QTransform().scale(1, -1)
            fb = QTransform().scale(-1, -1)
            items.append((tl_big, 0, 0))
            items.append((tl_big.transformed(fh), w - big, 0))
            items.append((tl_small.transformed(fv), 0, h - small))
            items.append((tl_small.transformed(fb), w - small, h - small))
        self._webs_cache = (key, items)
        return items

    def paint_overlay(self, widget, clip):
        if self.season is None or self.fade <= 0.01:
            return
        p = QPainter(widget)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = widget.width(), widget.height()
        left, top, right, bottom = clip.left(), clip.top(), clip.right(), clip.bottom()
        gate = min(1.0, self.fade) * self._overlay_alpha()

        # 1) cobwebs in the corners (static)
        for pm, x, y in self._webs_for(w, h):
            if x > right or x + pm.width() < left or y > bottom or y + pm.height() < top:
                continue
            p.setOpacity(gate)
            p.drawPixmap(x, y, pm)

        # 2) header badge sprites with a soft pulsing glow
        gr, gg, gb = self.glow
        for b in self.badges:
            if not (b.isVisible() and b.pms):
                continue
            pos = b.mapTo(self.root, QPoint(0, 0))
            bx, by = pos.x(), pos.y()
            if bx - 20 > right or bx + b.width() + 20 < left or by - 20 > bottom or by + b.height() + 20 < top:
                continue
            pulse = 0.5 + 0.5 * math.sin(self.t * 1.6)
            cx, cy = bx + b.width() / 2.0, by + b.height() / 2.0
            rad = max(b.width(), b.height()) * 0.62
            grad = QRadialGradient(cx, cy, rad)
            grad.setColorAt(0.0, QColor(gr, gg, gb, int((60 + 45 * pulse) * gate)))
            grad.setColorAt(1.0, QColor(gr, gg, gb, 0))
            p.setOpacity(1.0)
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(grad))
            p.drawEllipse(QPointF(cx, cy), rad, rad * 0.8)
            p.setOpacity(gate)
            x = bx + 12.0
            for i, pm in enumerate(b.pms):
                dy = math.sin(self.t * 1.7 + i * 1.3) * 2.0
                p.drawPixmap(QPointF(x, by + (b.height() - pm.height()) / 2.0 + dy), pm)
                x += pm.width() + 6

        # 3) hanging spiders
        if self.spiders and self._spider_pm is not None:
            spm = self._spider_pm
            for sp in self.spiders:
                ax, ex, ey, ang = sp.state(self.t, w)
                if ax - 32 > right or ax + 32 < left or top > 60:
                    continue
                p.setOpacity(gate)
                p.setPen(QPen(QColor(238, 228, 255, 175), 1.0))
                p.drawLine(QPointF(ax, 0.0), QPointF(ex, ey))
                p.save()
                p.translate(ex, ey)
                p.rotate(-ang)
                p.scale(0.5, 0.5)
                p.drawPixmap(QPointF(-_SPIDER_C, -(_SPIDER_C - _SPIDER_HEAD_TOP)), spm)
                p.restore()

        # 4) particles
        field = self.field
        if field is not None and self._particles_on:
            for pt in field.items:
                r = pt.r
                if pt.x + r < left or pt.x - r > right or pt.y + r < top or pt.y - r > bottom:
                    continue
                lst = self._pm.get(pt.kind)
                if not lst:
                    continue
                pm = lst[pt.var % len(lst)]
                p.save()
                p.setOpacity(max(0.0, min(1.0, pt.a * gate)))
                p.translate(pt.x, pt.y)
                if pt.rot:
                    p.rotate(pt.rot)
                if pt.kind == "mini":
                    s = pt.size
                else:
                    s = pt.size * _BASE_PX.get(pt.kind, 24) / float(max(1, pm.width()))
                p.scale(s, s)
                p.drawPixmap(QPointF(-pm.width() / 2.0, -pm.height() / 2.0), pm)
                p.restore()
        p.end()

    # ------------------------------------------------------------ event filter
    def eventFilter(self, obj, event):
        try:
            et = event.type()
            if obj is self.root and et == QEvent.Resize:
                if self.field is not None:
                    self.field.resize(self.root.width(), self.root.height())
                self._sync_overlay()
            elif obj is self.win and et in (QEvent.Move, QEvent.Resize, QEvent.Show, QEvent.Hide,
                                            QEvent.WindowStateChange):
                self._sync_overlay()
        except Exception:
            pass
        return False


def attach(root, asset_resolver, cfg=None, sfx_player=None, music_restart=None):
    """Create the seasonal layer for `root` (the DanceBackground widget).

    sfx_player(relative_asset_path, alias)  : the app's own one-shot sound player (_qt_play_sfx)
    music_restart()                          : restarts the app's menu music (_qt_start_menu_music)"""
    global _RUNTIME_CFG
    _RUNTIME_CFG = cfg if isinstance(cfg, dict) else {}
    ctl = SeasonalController(root, asset_resolver, cfg or {}, sfx_player, music_restart)
    root.season_layer = ctl
    ctl.start()
    return ctl
