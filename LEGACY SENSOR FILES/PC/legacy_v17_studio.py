"""Legacy Sensor v1.7.0 Beta — Locker Room art-gallery polish (Patch A, UI layer).

Uses the user's existing NOWE ASSESTY.zip read-only. No imports or changes
from the tracking / camera / phone bridge code. Existing unlocks preserved.
Spine playback removed; optional subtle image-only idle movement on selected card.
"""
from __future__ import annotations

import os
import sys
import zipfile
import math
import time
import hashlib
from collections import OrderedDict

from PySide6.QtCore import Qt, QRect, QRectF, QPointF, QSize, QByteArray, QBuffer, QIODevice, QPropertyAnimation, QEasingCurve, QTimer
from PySide6.QtGui import (
    QBrush, QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath,
    QPen, QPixmap, QRadialGradient, QImageReader, QFontMetrics,
)
from PySide6.QtWidgets import (
    QWidget, QFrame, QLabel, QPushButton, QToolButton, QAbstractButton, QVBoxLayout,
    QHBoxLayout, QGridLayout, QScrollArea, QLineEdit, QProgressBar,
    QSizePolicy, QGraphicsOpacityEffect,
)

STYLE = """
QWidget#V17Hub { background:transparent; }
QFrame#V17Panel { background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 rgba(37,14,84,242),stop:.62 rgba(45,19,97,234),stop:1 rgba(59,22,106,238));border:1px solid rgba(244,182,255,96);border-radius:26px; }
QFrame#V17Side { background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 rgba(55,23,114,244),stop:1 rgba(36,16,83,239));border:1px solid rgba(255,186,239,103);border-radius:24px; }
QFrame#V17Inset { background:rgba(84,34,143,115);border:1px solid rgba(236,171,253,83);border-radius:15px; }
QLabel#V17Heading {color:#FFFFFF;font-family:'Segoe UI';font-size:23px;font-weight:900;background:transparent;}
QLabel#V17Mega {color:#FFFFFF;font-family:'Segoe UI';font-size:28px;font-weight:900;background:transparent;}
QLabel#V17Label {color:#FFB4E6;font-size:11px;font-weight:900;letter-spacing:1px;background:transparent;}
QLabel#V17Muted {color:#D9C2EE;font-size:12px;background:transparent;}
QLabel#V17White {color:#FFFFFF;font-size:13px;font-weight:800;background:transparent;}
QLabel#V17Counter {color:#E9D6FF;font-size:12px;font-weight:700;background:transparent;}
QLabel#V17Good {color:#9FFFD5;font-size:11px;font-weight:800;background:transparent;}
QPushButton#V17Tab {background:rgba(65,29,127,216);color:#F9EDFF;border:1px solid rgba(192,133,248,88);border-radius:15px;padding:10px 13px;font-size:12px;font-weight:800;text-align:left;}
QPushButton#V17Tab:hover {background:rgba(114,44,173,240);border:1px solid #E08AFF;}
QPushButton#V17Tab[active='true'] {background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #F1429F,stop:1 #A637D4);border:1px solid #FFACDF;color:white;}
QToolButton#V17Tile {background:rgba(54,24,110,219);color:#FAF1FF;border:2px solid rgba(192,136,238,36);border-radius:14px;font-size:10px;font-weight:700;padding:4px;}
QToolButton#V17Tile:hover {background:rgba(103,42,155,240);border:2px solid #C588FE;}
QToolButton#V17Tile[active='true'] {background:rgba(145,38,157,230);border:2px solid #FF91DC;}
QPushButton#V17Alias {background:rgba(52,23,112,229);color:white;border:1px solid rgba(202,160,241,71);border-radius:10px;padding:10px 13px;text-align:left;font-weight:750;}
QPushButton#V17Alias:hover {border-color:#E6A3FD;background:rgba(103,44,170,230);}
QPushButton#V17Alias[active='true'] {border:2px solid #FF84CF;background:rgba(174,42,146,230);}
QPushButton#V17Action {background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #FF5BA9,stop:1 #B844E9);border:0;border-radius:13px;padding:11px;color:white;font-weight:900;}
QPushButton#V17Action:hover {background:#F438AA;}
QPushButton#V17Secondary {background:rgba(86,42,146,161);border:1px solid rgba(246,177,255,112);border-radius:12px;padding:9px;color:#FFFFFF;font-weight:800;}
QPushButton#V17Secondary:hover {background:rgba(143,61,174,209);}
QLineEdit#V17Input {background:rgba(80,45,122,226);border:1px solid rgba(225,180,245,129);border-radius:11px;padding:10px 12px;color:#FFFFFF;selection-background-color:#D94DBB;}
QLineEdit#V17Input:focus {border:2px solid #FF94DB;}
QProgressBar#V17XP {background:rgba(115,74,164,180);border-radius:6px;border:none;min-height:12px;max-height:12px;}
QProgressBar#V17XP::chunk {background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #FF6DB6,stop:1 #AA5FF0);border-radius:6px;}
QScrollArea#V17Scroll {border:none;background:transparent;}
QScrollArea#V17Scroll QWidget#V17ScrollContents {background:transparent;}

/* UI POLISH K: non-destructive, same widgets and layout. */
QLabel#V17Heading {font-size:24px;font-weight:900;color:#FFF5FF;}
QLabel#V17Mega {font-size:29px;font-weight:900;color:#FFFFFF;}
QLabel#V17Muted {font-size:12px;color:#DECBF2;}
QFrame#V17Panel {border-radius:27px;border:1px solid rgba(244,182,255,110);}
QPushButton#V17Tab {border-radius:16px;padding:10px 12px;}
QPushButton#V17Secondary {border-radius:14px;padding:10px;}
QPushButton#V17Action {border-radius:15px;padding:12px;}
QLineEdit#V17Input {border-radius:14px;}
/* Shared Legacy Sensor cards: make Settings, Tracking, Challenges, About
   more polished, without changing their interaction or camera widgets. */
QFrame#Card {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 rgba(254,247,255,244),stop:1 rgba(233,219,250,239));border:1px solid rgba(250,197,247,166);border-radius:29px;}
QFrame#SoftCard {background:rgba(247,235,255,231);border:1px solid rgba(223,178,255,169);border-radius:25px;}
QFrame#DailyTaskCard {border-radius:24px;}
QLabel#CardTitle {font-size:16px;font-weight:900;color:#2E174D;}
QLabel#CardDesc {font-size:12px;color:#62546E;}
QPushButton#Preset {border-radius:17px;}
QPushButton#Action {border-radius:12px;font-weight:800;}
QPushButton#Secondary {border-radius:12px;font-weight:800;}
QPushButton#Nav {border-radius:15px;}
QPushButton#AssetTile {border-radius:20px;}
QPushButton#PhotoTool {border-radius:13px;}
QLineEdit {border-radius:14px;}
QScrollBar::handle:vertical {background:rgba(178,128,213,125);border-radius:4px;}
QScrollBar::handle:vertical:hover {background:rgba(213,119,226,180);}
"""


# LEGACY PATCH N / DESIGN SYSTEM: local Locker Room stylesheet override.
try:
    from legacy_v17_design_system import STUDIO_QSS
    STYLE += "\n" + STUDIO_QSS
except Exception:
    pass


def label(text, name='V17White', *, wrap=False):
    x=QLabel(str(text));x.setObjectName(name);x.setWordWrap(wrap);return x


def box(name='V17Panel', margins=(16,14,16,14), gap=9):
    x=QFrame();x.setObjectName(name)
    y=QVBoxLayout(x);y.setContentsMargins(*margins);y.setSpacing(gap)
    return x,y


def btn(text, kind='V17Secondary'):
    x=QPushButton(text);x.setObjectName(kind);x.setCursor(Qt.PointingHandCursor);return x


def scroll(widget):
    x=QScrollArea();x.setObjectName('V17Scroll');x.setWidgetResizable(True)
    x.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    x.setWidget(widget);return x


def active(widget, enabled):
    widget.setProperty('active',bool(enabled))
    widget.style().unpolish(widget);widget.style().polish(widget);widget.update()


def pretty(name):
    return str(name).replace('_',' ').replace('Base ','').strip() or 'Unknown'


class StudioBackdrop(QWidget):
    """Low-cost decorative circles/diagonal lights. Painted only on update."""
    def __init__(self, parent=None):
        super().__init__(parent);self.setObjectName('V17Hub');self.setStyleSheet(STYLE)

    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing)
        # The large studio canvas used to paint as a square behind the rounded
        # Locker Room panels. Clip the entire page background to soft corners.
        bounds=QRectF(self.rect()).adjusted(.75,.75,-.75,-.75)
        if bounds.width()<6 or bounds.height()<6:
            p.end();return
        outer=QPainterPath();outer.addRoundedRect(bounds,28,28)
        p.setClipPath(outer)
        w=float(max(self.width(),1));h=float(max(self.height(),1))
        g=QLinearGradient(0,0,w,h)
        g.setColorAt(0,QColor('#67218F'));g.setColorAt(.35,QColor('#4E228C'))
        g.setColorAt(.72,QColor('#29165F'));g.setColorAt(1,QColor('#171136'))
        p.fillRect(self.rect(),QBrush(g))
        for x,y,r,c in ((.12,.16,.30,'#FF77D0'),(.88,.18,.26,'#9C66FF'),(.65,.88,.38,'#4B63E5'),(.07,.96,.25,'#FD64C6')):
            rad=QRadialGradient(w*x,h*y,w*r)
            base=QColor(c);base.setAlpha(62)
            rad.setColorAt(0,base);base.setAlpha(0);rad.setColorAt(1,base)
            p.setPen(Qt.NoPen);p.setBrush(QBrush(rad))
            p.drawEllipse(QRectF(w*x-w*r,h*y-w*r,2*w*r,2*w*r))
        p.save();p.setOpacity(.12);p.setPen(QPen(QColor('#F6D5FF'),2))
        for i in range(-3,9):
            x=i*w/5.5
            p.drawLine(int(x),int(h),int(x+h*.66),0)
        p.restore()
        p.setPen(Qt.NoPen)
        for x,y,r in ((.26,.19,36),(.81,.52,58),(.49,.74,26),(.06,.63,25),(.96,.09,16)):
            c=QColor('#F8ACFF');c.setAlpha(26)
            p.setBrush(c);p.drawEllipse(QRectF(x*w-r,y*h-r,r*2,r*2))
        p.setClipping(False)
        p.setPen(QPen(QColor(245,177,255,85),1.4))
        p.setBrush(Qt.NoBrush)
        p.drawPath(outer)
        p.end()


# LS_V3_ASSETS_DIRECTORY_READER: read assets/new assest/ within a frozen EXE.
# AssetCatalog previously expected only NOWE ASSESTY.zip, so all packed folders
# displayed as empty galleries. Keep the original ZIP path as a fallback.
from pathlib import Path as _LSV3Path
from types import SimpleNamespace as _LSV3Info
class _LSV3DirectoryArchive:
    def __init__(self, folder):
        self.root=_LSV3Path(folder).resolve()
        if not self.root.is_dir():raise FileNotFoundError(str(self.root))
    def _path(self, member):
        name=getattr(member,'filename',member)
        name=str(name).replace(chr(92),'/')
        p=(self.root/name).resolve()
        if not p.is_relative_to(self.root) or not p.is_file():raise KeyError(name)
        return p
    def namelist(self):
        return [p.relative_to(self.root).as_posix() for p in self.root.rglob('*')
                if p.is_file() and not p.is_symlink()]
    def getinfo(self, member):
        p=self._path(member)
        return _LSV3Info(filename=p.relative_to(self.root).as_posix(),file_size=p.stat().st_size)
    def read(self, member):
        return self._path(member).read_bytes()
    def close(self):pass

class AssetCatalog:
    """Reads supplied ZIP only. Large images are decoded at bounded preview size."""
    def __init__(self,base_dir):
        exe_dir=os.path.dirname(os.path.abspath(sys.executable))
        candidates=[os.path.join(base_dir,'NOWE ASSESTY.zip'),os.path.join(exe_dir,'NOWE ASSESTY.zip'),
                    os.path.join(os.path.dirname(base_dir),'NOWE ASSESTY.zip'),
                    os.path.join(base_dir,'assets','NOWE ASSESTY.zip')]
                # LS V3: prefer the packaged 2357 ORIGINAL files over an external ZIP.
        candidates=[os.path.join(base_dir,'assets','new assest'),
                    os.path.join(exe_dir,'assets','new assest')]+candidates
        self.path=next((x for x in candidates if os.path.isdir(x) or os.path.isfile(x)),None)
        self.zip=None;self.pictures={};self.border_alias={};self.animated=set();self._cache=OrderedDict();self._cache_bytes=0
        if not self.path:return
        try:
            self.zip=(_LSV3DirectoryArchive(self.path) if os.path.isdir(self.path)
                      else zipfile.ZipFile(self.path,'r'))
            names={n for n in self.zip.namelist() if not n.endswith('/')}
            avatars=[];styles=[]
            rigs={n.split('/')[1] for n in names if n.startswith('avatary/') and n.endswith('.skel.avataranim')}
            self.animated=rigs
            for path in sorted(names):
                if path.startswith('avatary/') and '/StaticTextures/' in path and path.endswith('_DancerCard.png'):
                    short=os.path.basename(path).replace('_DancerCard.png','')
                    thumb=path.replace('_DancerCard.png','_Square.png')
                    entry=(pretty(short),path,thumb if thumb in names else path)
                    if short.endswith('_Base'):avatars.append(entry)
                    else:styles.append(entry)
            # Some assets have no *_Base variants. Keep them accessible.
            self.pictures['Avatars']=avatars or styles
            self.pictures['Avatar styles']=styles
            backgrounds=[]
            for path in sorted(names):
                if path.startswith('Backgrounds/') and path.endswith('_Portrait.png'):
                    nm=os.path.basename(path).replace('Background_','').replace('_Portrait.png','')
                    thumb=path.replace('_Portrait.png','_Square.png')
                    backgrounds.append((pretty(nm),path,thumb if thumb in names else path))
            self.pictures['Backgrounds']=backgrounds
            # Remove truly identical border PNGs from the visible gallery.
            # Keep old saved selections valid by canonicalizing duplicate paths.
            self.border_alias={}
            border_seen={};borders=[]
            for n in sorted(names):
                if not (n.startswith('Borders/Border_') and n.lower().endswith('.png')):
                    continue
                data=self.zip.read(n)
                fingerprint=hashlib.sha256(data).digest()
                if fingerprint in border_seen:
                    self.border_alias[n]=border_seen[fingerprint]
                else:
                    border_seen[fingerprint]=n
                    borders.append((pretty(os.path.basename(n)[7:-4]),n,n))
            self.pictures['Borders']=borders
            self.pictures['Effects']=[(name,key,rarity) for name,key,_,rarity in FX_PRESETS]
            # No avatar/FX original assets are overwritten or redistributed.
            self.pictures['Badges']=[(pretty(os.path.basename(n)[:-4]),n,n) for n in sorted(names)
                                     if n.startswith('Badges/') and n.lower().endswith('.png')]
        except (zipfile.BadZipFile,OSError):
            self.zip=None;self.pictures={}

    def entries(self,cat):return self.pictures.get(cat,[])

    def has_rig(self, path):
        s=str(path or '').split('/')
        return len(s)>1 and s[0]=='avatary' and s[1] in self.animated

    def image(self,path,size=None):
        if not path:return QPixmap()
        target=(int(size[0]),int(size[1])) if size else (850,1100)
        key=(str(path),target)
        if key in self._cache:
            self._cache.move_to_end(key);return self._cache[key][0]
        pm=QPixmap()
        try:
            if os.path.isfile(path):
                # Local legacy profile art also receives a decoding size bound.
                reader=QImageReader(str(path))
                if os.path.getsize(path)>16*1024*1024:return pm
                buffer=None
            else:
                if not self.zip:return pm
                info=self.zip.getinfo(path)
                if info.file_size>16*1024*1024:return pm
                raw=self.zip.read(info)
                buffer=QBuffer();buffer.setData(QByteArray(raw));buffer.open(QIODevice.ReadOnly)
                reader=QImageReader(buffer)
            reader.setAutoTransform(True)
            dim=reader.size()
            if dim.isValid():
                if dim.width()>12000 or dim.height()>12000:return pm
                scaled=dim.scaled(QSize(*target),Qt.KeepAspectRatio)
                # LEGACY PATCH R / decode downsizes only; keep native pixels for small PNGs
                if (scaled.width()>0 and scaled.height()>0 and
                        scaled.width()<dim.width() and scaled.height()<dim.height()):
                    reader.setScaledSize(scaled)
            img=reader.read()
            if not img.isNull():
                pm=QPixmap.fromImage(img)
                # LEGACY PATCH R / cache one HQ Qt-resampled copy per tiny
                # DancerCard/Full avatar asset. No interpolation during each repaint.
                # Existing 576x1024 sources stay at their original detail.
                if (str(path).endswith(('_DancerCard.png','_Full.png')) and
                    pm.width() < 260 and pm.height() < 400 and
                    target[0] > pm.width() and target[1] > pm.height()):
                    upper=pm.scaled(QSize(*target),Qt.KeepAspectRatio,Qt.SmoothTransformation)
                    if not upper.isNull() and upper.width()*upper.height() <= 1400000:
                        pm=upper
            if buffer is not None:buffer.close()
        except (OSError,KeyError,RuntimeError,ValueError):pass
        cost=pm.width()*pm.height()*4
        if not pm.isNull() and cost<22*1024*1024:
            self._cache[key]=(pm,cost);self._cache_bytes+=cost
            while self._cache_bytes>60*1024*1024 and len(self._cache)>1:
                _,(_,n)=self._cache.popitem(last=False);self._cache_bytes-=n
        return pm


def choices(profile):
    value=profile.get('v17_preview_cosmetics',{})
    return value if isinstance(value,dict) else {}


def to_cosmetic_key(category):
    return 'Avatars' if category=='Avatar styles' else category


def chosen(profile,cat,catalog):
    key=to_cosmetic_key(cat)
    path=choices(profile).get(key,'')
    if key=='Borders':path=catalog.border_alias.get(path,path)
    # Avatar styles refer to the same selected cosmetic key as ordinary avatars.
    entries=catalog.entries('Avatars')+catalog.entries('Avatar styles') if key=='Avatars' else catalog.entries(key)
    return path if path in {e[1] for e in entries} else ''


def draw_image(catalog,p,img_path,area,cover=False):
    if not img_path:return
    pm=catalog.image(img_path,(int(max(area.width(),1)*2),int(max(area.height(),1)*2)))
    if pm.isNull():return
    if cover:
        k=max(area.width()/pm.width(),area.height()/pm.height())
    else:k=min(area.width()/pm.width(),area.height()/pm.height())
    w=pm.width()*k;h=pm.height()*k
    # LEGACY PATCH R / high-quality texture filtering on cards and Results.
    p.setRenderHint(QPainter.SmoothPixmapTransform,True)
    p.drawPixmap(QRectF(area.center().x()-w/2,area.center().y()-h/2,w,h),pm,QRectF(pm.rect()))



FX_PRESETS = [('Cartoon Pop', 'fx:VVFX_AbstractCartoonShapes_Common', None, 'Common'), ('Burning Hearts', 'fx:VVFX_BurningHearts_Rare', None, 'Rare'), ('Butterflies', 'fx:VVFX_Buterfly_Rare', None, 'Rare'), ('Spotlight', 'fx:VVFX_CelebrationSpotlight', None, 'Legendary'), ('Cool Traveler', 'fx:VVFX_CoolTraveler', None, 'Common'), ('Dove & Laurel', 'fx:VVFX_DoveLaurel', None, 'Rare'), ('EDM Lights', 'fx:VVFX_EDM_Legendary', None, 'Legendary'), ('Confetti', 'fx:VVFX_FestiveConfetti', None, 'Rare'), ('Fireworks', 'fx:VVFX_Firework_Rare', None, 'Rare'), ('Blooming Flowers', 'fx:VVFX_Flower_Common', None, 'Common'), ('Ghostly Glow', 'fx:VVFX_Ghost_Common', None, 'Common'), ('Hand-drawn', 'fx:VVFX_Handdraw_Common', None, 'Common'), ('Frost', 'fx:VVFX_Ice_Common', None, 'Common'), ('Lantern Lights', 'fx:VVFX_Lantern_Rare', None, 'Rare'), ('Magic Light', 'fx:VVFX_MagicLight_Legendary', None, 'Legendary'), ('Mystic Magic', 'fx:VVFX_Magic_Rare', None, 'Rare'), ('Neon Pulse', 'fx:VVFX_Neon_Common', None, 'Common'), ('Pixel Spark', 'fx:VVFX_Pixelate_Rare', None, 'Rare'), ('Rainbow', 'fx:VVFX_Rainbow_Common', None, 'Common'), ('Rose Petals', 'fx:VVFX_RosesAndThorns_Legendary', None, 'Legendary'), ('Cosmic', 'fx:VVFX_Space_Common', None, 'Common'), ('Wild West', 'fx:VVFX_Wildwest_Common', None, 'Common'), ('Zodiac', 'fx:VVFX_Zodiac_Rare', None, 'Rare')]

# Light-weight Qt interpretation of the 23 named Victory FX themes.
# These are NOT the original Unity particle prefabs, sounds, or their animations.
# No Unity runtime, WebEngine, network or tracking dependencies.
FX_FAMILY = {
    'BurningHearts_Rare':('hearts','#FF5E97'),
    'Buterfly_Rare':('butterfly','#F8A1FF'),
    'FestiveConfetti':('confetti','#FFDB71'),
    'Firework_Rare':('stars','#FFCE6B'),
    'Flower_Common':('petals','#FFA4D8'),
    'Ice_Common':('snow','#A3F1FF'),
    'Neon_Common':('rings','#65F4EE'),
    'Rainbow_Common':('rings','#FA8DFE'),
    'RosesAndThorns_Legendary':('petals','#FF668F'),
    'Space_Common':('stars','#A9B9FF'),
    'Zodiac_Rare':('stars','#C6A9FF'),
    'MagicLight_Legendary':('stars','#FFECBA'),
    'EDM_Legendary':('confetti','#69DAFF'),
    'Magic_Rare':('rings','#DB9AFF'),
    'CelebrationSpotlight':('rays','#FFD8F4'),
    'DoveLaurel':('petals','#E2FFCE'),
    'Lantern_Rare':('orbs','#FFDC96'),
    'Pixelate_Rare':('confetti','#9BF2FF'),
    'Ghost_Common':('orbs','#C4BAFF'),
    'Handdraw_Common':('stars','#F5B8FF'),
    'Wildwest_Common':('stars','#FFB889'),
    'AbstractCartoonShapes_Common':('confetti','#FA86DE'),
    'CoolTraveler':('rings','#8CEFFF'),
}


def fx_info(path):
    if not isinstance(path,str) or not path.startswith('fx:VVFX_'):
        return None
    name=path[8:]
    return FX_FAMILY.get(name, ('stars','#FFB8EC'))


def paint_card_fireworks(p, t=0.0, thumbnail=False):
    """Staggered colored launches -> radial bursts -> fading embers.

    Uses only QPainter, no external audio or engine. Static FX gallery
    thumbnails pass t=0 and show two preview bursts. The selected card
    uses a repeating 7.2-second timeline, with four independent launches.
    """
    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    if thumbnail:
        sequence = [(31,29,0,'#FF66F4'), (70,31,0,'#6BEBFF')]
        radius_scale=0.39
        w,h=100.0,70.0
    else:
        sequence = [(68,106,0.30,'#FF66D7'),
                    (250,84,1.63,'#FFD66E'),
                    (238,233,3.08,'#65DFFF'),
                    (76,250,4.55,'#B28BFF')]
        radius_scale=1.0
        w,h=318.0,448.0
    loop=6.90
    for k,(cx,cy,start,colorhex) in enumerate(sequence):
        life=0.85 if thumbnail else ((t-start) % loop)
        color=QColor(colorhex)
        if not thumbnail and life < 0.48:
            # Moving upward trail. Only selected-card firework launches.
            z=life/0.48
            launch_y=h-78 + (cy-(h-78))*z*z*(3-2*z)
            p.setPen(QPen(QColor(color.red(),color.green(),color.blue(),int(150*z)),2.5,Qt.SolidLine,Qt.RoundCap))
            p.drawLine(QPointF(cx,launch_y+18),QPointF(cx,launch_y))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255,249,220,int(220*z)))
            p.drawEllipse(QPointF(cx,launch_y),3.1,3.1)
            continue
        if not thumbnail and life >= 2.10:
            continue
        phase=0.47 if thumbnail else (life-0.48)/1.62
        if phase < 0:continue
        fade=max(0.0,1-phase)**1.18
        bloom=(19+66*min(phase*2.5,1.0))*radius_scale
        # Soft halo underneath the individual colored glowing trails.
        grad=QRadialGradient(cx,cy,bloom*1.15)
        glow=QColor(color);glow.setAlpha(int(74*fade))
        grad.setColorAt(0,glow)
        glow.setAlpha(int(23*fade));grad.setColorAt(.4,glow)
        glow.setAlpha(0);grad.setColorAt(1,glow)
        p.setPen(Qt.NoPen);p.setBrush(QBrush(grad))
        p.drawEllipse(QRectF(cx-bloom*1.15,cy-bloom*1.15,bloom*2.3,bloom*2.3))
        rays=18 if thumbnail else 30
        for i in range(rays):
            angle=2*math.pi*i/rays + k*0.46
            variation=0.77+0.24*math.sin(i*12.9+k*3.4)
            r=bloom*variation
            ex=cx+math.cos(angle)*r
            ey=cy+math.sin(angle)*(r*.92)+phase*phase*22*radius_scale
            sx=cx+math.cos(angle)*r*.43
            sy=cy+math.sin(angle)*r*.40+phase*phase*11*radius_scale
            col=QColor(color)
            col.setAlpha(max(0,min(255,int((165 if i%3 else 235)*fade))))
            p.setPen(QPen(col,1.3 if thumbnail else (2.15 if i%3 else 2.7),Qt.SolidLine,Qt.RoundCap))
            p.drawLine(QPointF(sx,sy),QPointF(ex,ey))
            if i%3==0:
                sparkle=QColor('#FFF5DC');sparkle.setAlpha(int(225*fade))
                p.setBrush(sparkle);p.setPen(Qt.NoPen)
                p.drawEllipse(QPointF(ex,ey),1.5 if thumbnail else 2.5,1.5 if thumbnail else 2.5)
        # Brief bright flash that dies away before the spark trails do.
        flash=max(0.0,1-phase*5)
        if flash>0:
            p.setPen(Qt.NoPen);p.setBrush(QColor(255,250,230,int(185*flash)))
            p.drawEllipse(QPointF(cx,cy),4.7*radius_scale,4.7*radius_scale)
    p.restore()


def fx_shapes(p, effect, t=0.0, thumbnail=False):
    """Render a tiny, bounded set of deterministic, purely cosmetic shapes.

    The QPainter coordinates are 318 x 448 for a full card, 100 x 70 for
    each *static* FX gallery preview. No random generators or image decoding.
    """
    info=fx_info(effect)
    if info is None:return
    if effect == 'fx:VVFX_Firework_Rare':
        paint_card_fireworks(p,t=t,thumbnail=thumbnail)
        return
    kind,hex_color=info
    w,h=(100.0,70.0) if thumbnail else (318.0,448.0)
    origin=QColor(hex_color)
    n=6 if thumbnail else 13
    p.save()
    p.setRenderHint(QPainter.Antialiasing,True)
    for i in range(n):
        angle=i*2.39996
        nx=((i*47+19)%101)/101.0
        ny=((i*79+17)%103)/103.0
        # Keep most particles near the edges, so the avatar stays readable.
        if not thumbnail and i%3!=0:
            nx=(0.07+nx*0.21) if i%2 else (0.72+nx*0.21)
        wobble=0.0 if thumbnail else math.sin(t*1.13+i*0.77)*0.019
        x=(nx+wobble)*w
        y=(ny+(0 if thumbnail else 0.016*math.sin(t*0.9+i)))*h
        a=(0.55 if thumbnail else (0.45+0.24*math.sin(t*1.4+i)))
        c=QColor(origin);c.setAlpha(int(255*max(0.15,min(0.82,a))))
        rad=4.2 if thumbnail else 5.6
        if kind=='rays':
            p.setPen(QPen(c,1.8 if thumbnail else 2.2,Qt.SolidLine,Qt.RoundCap))
            p.drawLine(QPointF(x-rad*2,y+rad*3),QPointF(x+rad,y-rad*3))
        elif kind in ('rings','orbs','snow'):
            p.setPen(QPen(c,1.4))
            p.setBrush(Qt.NoBrush if kind=='rings' else c)
            rr=rad*(0.7+(i%3)*0.22)
            p.drawEllipse(QPointF(x,y),rr,rr)
            if kind=='snow':
                p.drawLine(QPointF(x-rr*1.4,y),QPointF(x+rr*1.4,y))
                p.drawLine(QPointF(x,y-rr*1.4),QPointF(x,y+rr*1.4))
        elif kind=='hearts':
            rr=rad*1.55
            heart=QPainterPath();heart.moveTo(x,y+rr)
            heart.cubicTo(x-rr*2,y-rr*.24,x-rr*.8,y-rr*1.6,x,y-rr*.6)
            heart.cubicTo(x+rr*.8,y-rr*1.6,x+rr*2,y-rr*.24,x,y+rr)
            p.setPen(Qt.NoPen);p.setBrush(c);p.drawPath(heart)
        elif kind in ('petals','butterfly'):
            p.save();p.translate(x,y);p.rotate((i*31)+(0 if thumbnail else 12*math.sin(t+i)))
            p.setBrush(c);p.setPen(Qt.NoPen)
            p.drawEllipse(QRectF(-rad*.6,-rad*1.6,rad*1.2,rad*3))
            if kind=='butterfly':p.drawEllipse(QRectF(-rad*1.6,-rad*.8,rad*3.2,rad*1.3))
            p.restore()
        elif kind=='confetti':
            p.save();p.translate(x,y);p.rotate(i*37 + (0 if thumbnail else t*22))
            p.setPen(Qt.NoPen);p.setBrush(c);p.drawRoundedRect(QRectF(-rad,-rad*.5,rad*2,rad),1,1)
            p.restore()
        else:
            # Four-point sparkle: softer on top of the card than a huge burst.
            path=QPainterPath();path.moveTo(x,y-rad*1.6)
            path.lineTo(x+rad*.35,y-rad*.34)
            path.lineTo(x+rad*1.6,y)
            path.lineTo(x+rad*.35,y+rad*.34)
            path.lineTo(x,y+rad*1.6)
            path.lineTo(x-rad*.35,y+rad*.34)
            path.lineTo(x-rad*1.6,y)
            path.lineTo(x-rad*.35,y-rad*.34);path.closeSubpath()
            p.setPen(Qt.NoPen);p.setBrush(c);p.drawPath(path)
    p.restore()


# LEGACY PATCH M: original silent, individually designed FX (23 themes)
from legacy_v17_fx_pro import render_fx as fx_shapes
from legacy_v17_avatar_fit import draw_full_avatar

class FxGalleryTile(QAbstractButton):
    """A preview of our *interpretation* of a Victory FX, not original Unity VFX."""
    def __init__(self,title,key,rarity,selected=False,parent=None):
        super().__init__(parent)
        self.title=title;self.key=key;self.rarity=rarity
        self.setCheckable(True);self.setChecked(selected)
        self.setFixedHeight(106);self.setMinimumWidth(77)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(title)
        self.setToolTip('')
        self.setFocusPolicy(Qt.StrongFocus)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)

    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing)
        r=QRectF(self.rect()).adjusted(2,2,-2,-2)
        bg=QLinearGradient(r.topLeft(),r.bottomRight())
        bg.setColorAt(0,QColor('#9232A7') if self.isChecked() else QColor('#482585'))
        bg.setColorAt(1,QColor('#3A1B78'))
        path=QPainterPath();path.addRoundedRect(r,19,19)
        p.fillPath(path,QBrush(bg))
        p.save();p.translate(r.left()+r.width()/2-50,r.top()+6)
        fx_shapes(p,self.key,thumbnail=True)
        p.restore()
        p.setPen(QColor('#FFFFFF'));p.setFont(QFont('Segoe UI',8,QFont.DemiBold))
        f=QFontMetrics(p.font())
        txt=f.elidedText(self.title,Qt.ElideRight,int(r.width())-10)
        p.drawText(QRectF(r.left()+5,r.bottom()-22,r.width()-10,19),Qt.AlignCenter,txt)
        color=QColor('#FFA7DB') if self.isChecked() else QColor('#9070C5')
        p.setBrush(Qt.NoBrush);p.setPen(QPen(color,2.3 if self.isChecked() else 1.1))
        p.drawRoundedRect(r.adjusted(1,1,-1,-1),18,18)
        if self.isChecked():
            p.setBrush(QColor('#FF9BDA'));p.setPen(Qt.NoPen)
            spot=QRectF(r.right()-24,r.top()+7,17,17);p.drawEllipse(spot)
            p.setPen(QColor('#4C1865'));p.setFont(QFont('Segoe UI',10,QFont.Bold))
            p.drawText(spot,Qt.AlignCenter,'✓')
        p.end()


class ArtGalleryTile(QAbstractButton):
    """Image-first art tile. Names remain only in accessibility metadata, not tooltips.

    No timers or moving animations: the preview is repainted only for selection/hover.
    This is intentionally separate from a future licensed Spine animation renderer.
    """
    def __init__(self, title, pic, kind, *, selected=False, rig=False, show_label=False, parent=None):
        super().__init__(parent)
        self.title=str(title)
        self.pic=pic
        self.kind=kind
        self.show_label=bool(show_label)
        self.rig=bool(rig)
        self.setCheckable(True)
        self.setChecked(bool(selected))
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(self.title)
        self.setAccessibleDescription('Selected' if selected else 'Choose '+self.title)
        # No hover popup showing coach names or internal asset filenames.
        # Accessibility labels remain available to screen readers.
        self.setToolTip('')
        self.setMinimumSize(77,104 if not self.show_label else 114)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        self.setFixedHeight(106 if not self.show_label else 116)

    def enterEvent(self,event):
        super().enterEvent(event);self.update()

    def leaveEvent(self,event):
        super().leaveEvent(event);self.update()

    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform,True) # LEGACY PATCH R / gallery anti-alias
        r=QRectF(self.rect()).adjusted(2.5,2.5,-2.5,-2.5)
        if r.width()<=4 or r.height()<=4:return
        selected=self.isChecked()
        hovered=self.underMouse()
        radius=min(22.,r.width()*.23)
        path=QPainterPath();path.addRoundedRect(r,radius,radius)
        p.setPen(Qt.NoPen)
        base=QLinearGradient(r.left(),r.top(),r.right(),r.bottom())
        base.setColorAt(0,QColor('#6134AC') if selected else QColor('#43217F'))
        base.setColorAt(1,QColor('#BD3FAC') if selected else QColor('#281653'))
        p.fillPath(path,QBrush(base))
        # Subtle lighting bloom without moving particles or GPU-intensive effects.
        glow=QRadialGradient(r.center().x(),r.top()+r.height()*.17,r.width()*.79)
        glow.setColorAt(0,QColor(255,165,237,85 if selected else 40))
        glow.setColorAt(1,QColor(255,165,237,0))
        p.fillPath(path,QBrush(glow))
        image_area=r.adjusted(7,7,-7,-(24 if self.show_label else 7))
        if not self.pic.isNull() and image_area.width()>4 and image_area.height()>4:
            p.save()
            clip=QPainterPath();clip.addRoundedRect(image_area, min(15.,radius), min(15.,radius))
            p.setClipPath(clip)
            # Photos/backgrounds fill their tile, avatars stay fully visible.
            cover=self.kind=='Backgrounds'
            factor=(max if cover else min)(image_area.width()/self.pic.width(),image_area.height()/self.pic.height())
            draw_w=self.pic.width()*factor;draw_h=self.pic.height()*factor
            rect=QRectF(image_area.center().x()-draw_w/2,image_area.center().y()-draw_h/2,draw_w,draw_h)
            p.drawPixmap(rect,self.pic,QRectF(self.pic.rect()))
            p.restore()
        if self.show_label:
            foot=QRectF(r.left()+4,r.bottom()-23,r.width()-8,18)
            fm=QFontMetrics(QFont('Segoe UI',9,QFont.DemiBold))
            short=fm.elidedText(self.title,Qt.ElideRight,int(foot.width())-3)
            p.setPen(QColor('#F5E9FF'));p.setFont(QFont('Segoe UI',9,QFont.DemiBold))
            p.drawText(foot,Qt.AlignCenter,short)
        if selected:
            p.setPen(QPen(QColor('#FFB2EA'),2.8));p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r.adjusted(1.5,1.5,-1.5,-1.5),max(1,radius-1),max(1,radius-1))
            mark=QRectF(r.right()-25,r.top()+6,19,19)
            p.setPen(Qt.NoPen);p.setBrush(QColor('#FF82CD'));p.drawEllipse(mark)
            p.setPen(QColor('#391157'));f=QFont('Segoe UI',11,QFont.Bold);p.setFont(f)
            p.drawText(mark,Qt.AlignCenter,'✓')
        elif hovered:
            p.setPen(QPen(QColor(226,170,255,198),2));p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r.adjusted(1,1,-1,-1),radius,radius)
        else:
            p.setPen(QPen(QColor(209,160,248,86),1.2));p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r.adjusted(.5,.5,-.5,-.5),radius,radius)
        if self.hasFocus():
            p.setPen(QPen(QColor('#FFFFFF'),1.5,Qt.DashLine));p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r.adjusted(5,5,-5,-5),max(4,radius-4),max(4,radius-4))
        p.end()


class LivePlayerCard(QWidget):
    """Classic Qt-painted Dancer Card, restored after Spine experiments.

    No QWebEngineView, no external network, no skeleton parser, no separate
    window, no white overlays. Gallery tiles are always static. Only the
    selected full-size avatar gets optional gentle image-only idle motion.
    """
    def __init__(self,host,catalog,parent=None,profile_provider=None):
        super().__init__(parent)
        self.host=host
        self.catalog=catalog
        self.profile_provider=profile_provider or (lambda:host.profile)
        self._current_profile=None
        self.setToolTip('')
        self.setMinimumSize(205,235)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
        self._motion_enabled=str(os.getenv('LEGACY_AVATAR_MOTION','1')).lower() not in ('0','false','off','no')
        self._fx_enabled=str(os.getenv('LEGACY_CARD_FX','1')).lower() not in ('0','false','off','no')
        self._motion_started=time.monotonic()
        self._motion_timer=QTimer(self)
        self._motion_timer.setInterval(60)   # ~16fps, only when card is visible
        self._motion_timer.timeout.connect(self._animate_frame)

    def _animate_frame(self):
        if self.isVisible() and not self.window().isMinimized():
            self.update()

    def _refresh_card_timer(self):
        prof=self._current_profile or self.profile_provider()
        fx_on=bool(choices(prof).get('Effects','')) and self._fx_enabled
        if self.isVisible() and (self._motion_enabled or fx_on):
            self._motion_timer.setInterval(42 if choices(prof).get('Effects')=='fx:VVFX_Firework_Rare' else 60)
            self._motion_timer.start()
        else:
            self._motion_timer.stop()

    def showEvent(self,event):
        super().showEvent(event)
        self._motion_started=time.monotonic()
        self._refresh_card_timer()
        self.update()

    def hideEvent(self,event):
        self._motion_timer.stop()
        super().hideEvent(event)

    def set_look(self,profile=None):
        self._current_profile=dict(profile or self.profile_provider())
        self._refresh_card_timer()
        self.update()

    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform,True) # LEGACY PATCH R / card anti-alias
        w=float(max(1,self.width()));h=float(max(1,self.height()))
        ratio=min((w-15)/318.,(h-10)/448.)
        if ratio<=0:return
        dx=(w-318*ratio)/2;dy=(h-448*ratio)/2
        p.save();p.translate(dx,dy);p.scale(ratio,ratio)
        prof=self._current_profile or self.profile_provider()
        rect=QRectF(0,0,318,448)
        shadow=QColor('#FC75CB');shadow.setAlpha(48)
        p.setBrush(shadow);p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(-4,3,326,447),26,26)
        path=QPainterPath();path.addRoundedRect(rect,24,24)
        p.setClipPath(path)
        g=QLinearGradient(0,0,318,448)
        g.setColorAt(0,QColor('#BE3FD7'));g.setColorAt(.44,QColor('#6A3BBB'));g.setColorAt(1,QColor('#23115B'))
        p.fillRect(rect,QBrush(g))
        bg=chosen(prof,'Backgrounds',self.catalog)
        if not bg:
            try:
                existing=self.host._v17_existing_assets('backgrounds')
                ix=int(prof.get('selected_background',0))
                if 0<=ix<len(existing):bg=existing[ix]
            except Exception:pass
        if bg:draw_image(self.catalog,p,bg,rect,cover=True)
        avatar=chosen(prof,'Avatars',self.catalog)
        if not avatar:
            try:
                existing=self.host._v17_existing_assets('avatars')
                ix=int(prof.get('selected_avatar',0))
                if 0<=ix<len(existing):avatar=existing[ix]
            except Exception:pass
        if avatar:
            avatar_area=QRectF(17,47,284,314)
            # Low-cost cosmetic motion of a *single static PNG*, NOT Spine.
            # Background, border, level, XP, nickname and alias do not move.
            if self._motion_enabled and self.isVisible():
                t=time.monotonic()-self._motion_started
                offset_x=1.5*math.sin(t*1.55)
                offset_y=3.0*math.sin(t*2.05)
                angle=0.75*math.sin(t*1.40)
                cx=avatar_area.center().x();cy=avatar_area.center().y()
                p.save()
                p.translate(cx,cy);p.rotate(angle);p.translate(-cx,-cy)
                draw_full_avatar(self.catalog,p,avatar,avatar_area.translated(offset_x,offset_y),draw_image)
                p.restore()
            else:
                draw_full_avatar(self.catalog,p,avatar,avatar_area,draw_image)
        else:
            p.setPen(QColor('white'));p.setFont(QFont('Segoe UI',23,QFont.Bold))
            p.drawText(QRectF(16,120,286,50),Qt.AlignCenter,'LEGACY SENSOR')
        bottom=QLinearGradient(0,276,0,448)
        bottom.setColorAt(0,QColor(22,9,49,0));bottom.setColorAt(.35,QColor(17,6,41,115))
        bottom.setColorAt(1,QColor(15,6,36,248));p.fillRect(QRectF(0,275,318,173),QBrush(bottom))
        p.setClipping(False)
        border=chosen(prof,'Borders',self.catalog)
        if border:
            # LEGACY PATCH O / FULL HEIGHT CARD BORDER
            try:
                from legacy_v17_border_fit import draw_full_bleed_border
                draw_full_bleed_border(self.catalog,p,border,QRectF(0,0,318,448))
            except Exception:
                draw_image(self.catalog,p,border,QRectF(0,0,318,448))
        badge=chosen(prof,'Badges',self.catalog)
        if badge:draw_image(self.catalog,p,badge,QRectF(233,332,73,70))
        # Selected cosmetic effect: only on full Dancer Card, never gallery.
        # Keep it beneath the readable player-name and level text.
        effect=choices(prof).get('Effects','')
        if self._fx_enabled:
            elapsed=time.monotonic()-self._motion_started if self.isVisible() else 0.0
            p.save()
            p.setClipPath(path)  # FX never leaks outside the rounded Dancer Card.
            fx_shapes(p,effect,t=elapsed)
            p.restore()
        # LEGACY PATCH Q / PRESTIGE LEVEL ICON AND PROGRESSION
        # Paint a local PNG pentagon + the real XP-derived level, not the old pill.
        from legacy_v17_levels import paint_badge
        try:level=int(self.host._v17_level(prof.get('xp',0))[0])
        except Exception:level=1
        paint_badge(p, level, QRectF(10,7,69,69))
        # LEGACY PATCH P / SAFE DANCER CARD FOOTER
        # Central readable nickname + alias above all frame decorations.
        from legacy_v17_card_footer import paint_card_footer
        paint_card_footer(p, prof)
        p.setBrush(Qt.NoBrush);p.setPen(QPen(QColor('#FFA8EA'),2))
        p.drawRoundedRect(QRectF(2,2,314,444),24,24)
        p.restore();p.end()


class PlayerCardPage(StudioBackdrop):
    def __init__(self,host,catalog):
        super().__init__();self.host=host;self.catalog=catalog
        row=QHBoxLayout(self);row.setContentsMargins(8,8,8,8);row.setSpacing(14)
        left,lv=box('V17Panel',(20,17,20,18),12)
        lv.addWidget(label('✦  YOUR DANCER IDENTITY','V17Label'))
        lv.addWidget(label('Your dance. Your legacy.','V17Mega'))
        lv.addWidget(label('Make your profile shine with your favorite look and effects.','V17Muted',wrap=True))
        lv.addSpacing(9)
        self.nickname=label('','V17Heading');lv.addWidget(self.nickname)
        self.alias=label('','V17Muted');lv.addWidget(self.alias)
        # LEGACY PATCH Q / PLAYER CARD LEVEL ROW
        from legacy_v17_levels import PrestigeBadge
        icon_row=QHBoxLayout()
        self.prestige_icon=PrestigeBadge(self)
        icon_row.addWidget(self.prestige_icon)
        level_copy=QVBoxLayout()
        self.level=label('','V17White');level_copy.addWidget(self.level)
        tier_name=label('','V17Muted');self.prestige_tier=tier_name;level_copy.addWidget(tier_name)
        icon_row.addLayout(level_copy,1)
        lv.addLayout(icon_row)
        self.xp=QProgressBar();self.xp.setObjectName('V17XP');self.xp.setTextVisible(False);lv.addWidget(self.xp)
        self.xp_detail=label('','V17Muted');lv.addWidget(self.xp_detail)
        lv.addSpacing(5)
        stats,sv=box('V17Inset',(13,11,13,11),7)
        # LEGACY PATCH T / STAT CLIPPING: reserve enough height for the second line.
        stats.setMinimumHeight(68)
        sv.setContentsMargins(13,8,13,8)
        sv.addWidget(label('YOUR DANCE JOURNEY','V17Label'))
        self.stats=label('','V17White',wrap=True);sv.addWidget(self.stats)
        self.stats.setMinimumHeight(26)
        lv.addWidget(stats)
        from legacy_v17_levels import LevelJourneyDialog
        levels_button=btn('✦  LEVEL REWARDS & PROGRESSION','V17Secondary')
        levels_button.clicked.connect(lambda: LevelJourneyDialog(self.host,self).exec())
        lv.addWidget(levels_button)
        lv.addStretch(1)
        go=btn('✦  Enter Locker Room','V17Action');go.clicked.connect(lambda:host._go('Customize'))
        lv.addWidget(go)
        share=btn('Share my Player Card','V17Secondary');share.clicked.connect(host._share_player_card)
        lv.addWidget(share)
        row.addWidget(left,11)
        right,rv=box('V17Panel',(15,13,15,13),7)
        rv.addWidget(label('LIVE PLAYER CARD  •  CURRENT LOOK','V17Label'))
        self.preview=LivePlayerCard(host,catalog);rv.addWidget(self.preview,1)
        rv.addWidget(label('Your saved look, your dancer identity.','V17Muted',wrap=True))
        row.addWidget(right,10)
        self.refresh()

    def refresh(self):
        prof=self.host.profile
        level,xp,goal=self.host._v17_level(prof.get('xp',0))
        self.nickname.setText(str(prof.get('nickname','Legacy Dancer')))
        self.alias.setText('✦  '+str(prof.get('title','Legacy Dancer!')))
        # LEGACY PATCH Q / LIVE LEVEL STATUS
        from legacy_v17_levels import tier_for_level
        self.prestige_icon.set_level(level)
        self.prestige_tier.setText(tier_for_level(level)[1]+'  •  Badge tier')
        self.level.setText('LEVEL %s   •   %s XP TO NEXT'% (level,max(0,int(goal)-int(xp))))
        self.xp.setRange(0,max(1,int(goal)));self.xp.setValue(min(int(xp),int(goal)))
        self.xp_detail.setText('%s / %s XP'% (xp,goal))
        self.stats.setText('%s sessions    •    %.1f h dancing    •    %.0f%% best confidence'%(
            int(prof.get('sessions',0)),float(prof.get('dance_seconds',0))/3600,
            float(prof.get('best_confidence',0))))
        self.preview.set_look(prof)


class LockerRoom(StudioBackdrop):
    ITEMS_PER_PAGE=16
    def __init__(self,host,catalog):
        super().__init__();self.host=host;self.catalog=catalog
        self.category='Avatars';self.page=0;self.tab_buttons=[];self.tile_widgets=[]
        self.draft=dict(choices(host.profile));self.draft_title=str(host.profile.get('title','Legacy Dancer!'))
        self._classic=None;self._classic_return=None
        host.avatar_buttons=[];host.background_buttons=[];host.title_buttons=[];host.sticker_reward_buttons=[]
        outer=QVBoxLayout(self);outer.setContentsMargins(7,7,7,7);outer.setSpacing(8)
        self.hub=QWidget();self.hub.setObjectName('V17Hub');outer.addWidget(self.hub,1)
        row=QHBoxLayout(self.hub);row.setContentsMargins(0,0,0,0);row.setSpacing(11)
        sidebar,sl=box('V17Side',(10,12,10,12),7);sidebar.setFixedWidth(175)
        sl.addWidget(label('✦  LOCKER ROOM','V17Label'))
        sl.addWidget(label('Customize','V17Heading'))
        for cat,title in [('Avatars','Avatars'),('Avatar styles','Avatar styles'),
                          ('Backgrounds','Backgrounds'),('Borders','Borders'),
                          ('Aliases','Aliases'),('Badges','Badges'),('Effects','Effects')]:
            b=btn(title,'V17Tab');b.clicked.connect(lambda _=False,c=cat:self.show_category(c))
            sl.addWidget(b);self.tab_buttons.append((cat,b))
        sl.addStretch(1)
        original=btn('↶  Original collection','V17Secondary')
        original.setToolTip('Existing unlocked rewards, stickers and Legacy Sensor collection')
        original.clicked.connect(self.show_classic);sl.addWidget(original)
        row.addWidget(sidebar)
        center,cl=box('V17Panel',(14,13,14,12),8)
        center.setMinimumWidth(338)
        cl.addWidget(label('MAKE IT YOURS','V17Label'))
        self.category_title=label('AVATARS','V17Heading');cl.addWidget(self.category_title)
        self.count=label('','V17Counter');cl.addWidget(self.count)
        self.tiles=QWidget();self.tiles.setObjectName('V17ScrollContents')
        self.grid=QGridLayout(self.tiles);self.grid.setHorizontalSpacing(10);self.grid.setVerticalSpacing(11);self.grid.setContentsMargins(3,3,3,3)
        for col in range(4):self.grid.setColumnStretch(col,1)
        self.grid.setAlignment(Qt.AlignTop)
        self.grid_opacity=QGraphicsOpacityEffect(self.tiles)
        self.grid_opacity.setOpacity(1.0)
        self.tiles.setGraphicsEffect(self.grid_opacity)
        self.gallery_fade=QPropertyAnimation(self.grid_opacity,b'opacity',self)
        self.gallery_fade.setDuration(170)
        self.gallery_fade.setEasingCurve(QEasingCurve.OutCubic)
        cl.addWidget(scroll(self.tiles),1)
        nav=QHBoxLayout();nav.setSpacing(8)
        self.prev=btn('‹  Previous','V17Secondary');self.next=btn('Next  ›','V17Secondary')
        self.page_label=label('','V17Muted');self.page_label.setAlignment(Qt.AlignCenter)
        self.prev.clicked.connect(lambda:self.change_page(-1));self.next.clicked.connect(lambda:self.change_page(1))
        nav.addWidget(self.prev);nav.addWidget(self.page_label,1);nav.addWidget(self.next)
        cl.addLayout(nav)
        row.addWidget(center,5)
        right,rl=box('V17Panel',(12,13,12,11),7);right.setMinimumWidth(254)
        rl.addWidget(label('✦  YOUR PLAYER CARD','V17Label'))
        self.preview=LivePlayerCard(host,catalog,profile_provider=self.preview_profile)
        rl.addWidget(self.preview,1)
        self.name=QLineEdit(host.profile.get('nickname','Legacy Dancer'))
        self.name.setObjectName('V17Input');self.name.setPlaceholderText('Your dancer nickname')
        self.name.setMaxLength(24);self.name.textChanged.connect(self.update_preview)
        rl.addWidget(self.name)
        self.pending=label('Preview only • Save to keep this look','V17Muted');rl.addWidget(self.pending)
        self.save=btn('✓  Save my look','V17Action');self.save.clicked.connect(self.save_profile)
        rl.addWidget(self.save)
        reset=btn('↺  Reset preview','V17Secondary');reset.clicked.connect(self.reset_preview)
        rl.addWidget(reset)
        row.addWidget(right,4)
        # UI compatibility with the pre-existing first-run guide and profile routines.
        host.nick_edit=self.name;host.save_profile_button=self.save
        self.show_category('Avatars')

    def preview_profile(self):
        prof=dict(self.host.profile)
        prof['v17_preview_cosmetics']=dict(self.draft)
        prof['title']=self.draft_title
        prof['nickname']=(self.name.text().strip() or 'Legacy Dancer')[:24]
        return prof

    def update_preview(self,*_):
        self.preview.set_look(self.preview_profile())
        if hasattr(self,'pending'):
            self.pending.setText('✦  Preview changes • Click Save to keep them')

    def show_classic(self):
        if self._classic is None:
            self._classic=self.host._legacy_customize_page()
            # The original view is used only on demand, without replacing this hub.
            self._classic.setParent(self)
            self._classic.hide()
            self._classic_return=btn('← Back to Locker Room','V17Secondary')
            self._classic_return.setParent(self)
            self._classic_return.clicked.connect(self.hide_classic)
        self.hub.hide();self._classic.setGeometry(self.rect().adjusted(7,48,-7,-7))
        self._classic_return.setGeometry(14,9,225,34)
        self._classic.show();self._classic.raise_();self._classic_return.show();self._classic_return.raise_()
        try:
            self.host._refresh_customize_selection()
            self.host._refresh_sticker_customize_selection()
        except Exception:pass

    def hide_classic(self):
        if self._classic:self._classic.hide()
        if self._classic_return:self._classic_return.hide()
        self.host.nick_edit=self.name;self.host.save_profile_button=self.save
        self.hub.show();self.update_preview()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if self._classic and self._classic.isVisible():
            self._classic.setGeometry(self.rect().adjusted(7,48,-7,-7))

    def change_page(self,delta):
        self.page=max(0,self.page+int(delta));self.populate()

    def show_category(self,category):
        self.category=category;self.page=0
        for cat,b in self.tab_buttons:active(b,cat==category)
        self.category_title.setText(category.upper())
        self.populate()
        self.gallery_fade.stop()
        self.gallery_fade.setStartValue(.35);self.gallery_fade.setEndValue(1.0)
        self.gallery_fade.start()

    def entries(self):
        if self.category=='Effects':
            return [('No effect','',None,True)]+[(nm,key,rarity,True) for nm,key,rarity in self.catalog.entries('Effects')]
        if self.category!='Aliases':return [(nm,path,thumb,True) for nm,path,thumb in self.catalog.entries(self.category)]
        entries=[];seen=set()
        for entry in getattr(self.host,'_v17_titles',[]):
            try:title,kind,goal=entry[:3]
            except (TypeError,ValueError):continue
            title=str(title)
            if title in seen:continue
            seen.add(title)
            if kind=='gift':unlocked=title in self.host.profile.get('gift_unlocked_titles',[])
            else:
                try:unlocked=bool(self.host._v17_is_title_unlocked(title))
                except Exception:unlocked=False
            entries.append((title,title,None,unlocked))
        return entries

    def populate(self):
        while self.grid.count():
            item=self.grid.takeAt(0)
            w=item.widget()
            if w is not None:w.deleteLater()
        rows=self.entries();total=len(rows)
        start=self.page*self.ITEMS_PER_PAGE
        if start>=total and self.page:self.page=0;start=0
        end=min(total,start+self.ITEMS_PER_PAGE)
        cat=self.category
        for i,(nm,path,thumb,unlocked) in enumerate(rows[start:end]):
            if cat=='Aliases':
                tile=btn(('✓  ' if path==self.draft_title else '   ')+nm if unlocked else ('🔒  '+nm),'V17Alias')
                tile.setEnabled(unlocked);tile.setMinimumHeight(34)
                active(tile,path==self.draft_title)
                tile.clicked.connect(lambda checked=False,chosen=path:self.select('Aliases',chosen))
                self.grid.addWidget(tile,i,0,1,4)
            elif cat=='Effects':
                tile=FxGalleryTile(nm,path,thumb,selected=(path==self.draft.get('Effects','')))
                tile.clicked.connect(lambda checked=False,value=path:self.select('Effects',value))
                self.grid.addWidget(tile,i//4,i%4)
            else:
                # Avatars and backgrounds remain static and have no coach-name tooltips.
                show_label=cat in ('Borders','Badges')
                pic=self.catalog.image(thumb,(172,172))
                key=to_cosmetic_key(cat)
                selected=(path==self.catalog.border_alias.get(self.draft.get(key,''),self.draft.get(key,''))) if cat=='Borders' else (path==self.draft.get(key))
                tile=ArtGalleryTile(nm,pic,cat,selected=selected,
                                    rig=self.catalog.has_rig(path),show_label=show_label)
                tile.clicked.connect(lambda checked=False,c=cat,v=path:self.select(c,v))
                self.grid.addWidget(tile,i//4,i%4)
        if not total:
            t=label('No assets for this category yet. Keep NOWE ASSESTY.zip next to your application.','V17Muted',wrap=True)
            self.grid.addWidget(t,0,0,1,4)
        count_text='%s items  •  page %s of %s'% (total,self.page+1,max(1,(total+self.ITEMS_PER_PAGE-1)//self.ITEMS_PER_PAGE))
        if cat=='Effects':count_text='%s FX styles  •  page %s of %s'% (max(0,total-1),self.page+1,max(1,(total+self.ITEMS_PER_PAGE-1)//self.ITEMS_PER_PAGE))
        self.count.setText(count_text)
        self.page_label.setText('%s / %s'% (self.page+1,max(1,(total+self.ITEMS_PER_PAGE-1)//self.ITEMS_PER_PAGE)))
        self.prev.setEnabled(self.page>0);self.next.setEnabled(end<total)

    def select(self,category,path):
        old_fx=self.draft.get('Effects','')
        if category=='Aliases':self.draft_title=path
        else:self.draft[to_cosmetic_key(category)]=path
        self.update_preview();self.populate()


    def reset_preview(self):
        self.draft=dict(choices(self.host.profile))
        self.draft_title=str(self.host.profile.get('title','Legacy Dancer!'))
        self.name.setText(str(self.host.profile.get('nickname','Legacy Dancer')))
        self.pending.setText('Saved look restored in preview')
        self.update_preview();self.populate()

    def save_profile(self):
        host=self.host
        new_name=(self.name.text().strip() or 'Legacy Dancer')[:24]
        old_title=str(host.profile.get('title','Legacy Dancer!'))
        host.profile['nickname']=new_name
        host.profile['v17_preview_cosmetics']=dict(self.draft)
        host.profile['title']=self.draft_title
        if self.draft_title!=old_title:
            host.profile['title_changes']=int(host.profile.get('title_changes',0))+1
        host._v17_save_profile(host.profile)
        try:host._finish_first_launch_guide()
        except Exception:pass
        try:host._refresh_player_card()
        except Exception:pass
        try:host.status.set_state('Player Card saved','Your new look is ready!')
        except Exception:pass
        self.pending.setText('✓  Saved to your local Legacy profile')
        self.update_preview()


def build_player(host,catalog):
    x=PlayerCardPage(host,catalog)
    host._v17_player_page=x
    host.player_share_target=x.preview
    return x


def build_customize(host,catalog):
    x=LockerRoom(host,catalog)
    host._v17_locker_page=x
    return x
