"""Legacy Sensor v1.7.0 Beta: non-invasive visual design system (Patch N).

Qt style sheets & UI-only wording. No file/network access or camera/tracking
logic. Uses installed Windows fonts (Bahnschrift / Segoe UI) with fallbacks.
"""
from __future__ import annotations

# The shared app stylesheet is appended AFTER the existing style and the
# Locker Room skin. Scoped object selectors avoid touching game/tracking UI.
APP_QSS = r"""
/* PATCH N / DESIGN TOKENS | No layout or event-loop changes. */
QWidget { font-family: "Segoe UI"; }
QLabel#HeaderTitle, QLabel#CardTitle, QLabel#Brand,
QLabel#Version, QLabel#CardTitle, QLabel#LegacyAccountBadge {
  font-family: "Bahnschrift", "Segoe UI Semibold", "Segoe UI";
}
QLabel#HeaderTitle {
  color:#FFFAFF; font-size:30px; font-weight:900;
}
QLabel#HeaderSub { color:#E9CFEC; font-size:12px; font-weight:600; }
QLabel#Version { color:#FFACDF; font-size:12px; font-weight:850; }
QFrame#Sidebar {
  background:qlineargradient(x1:0,y1:0,x2:0,y2:1,
     stop:0 rgba(23,12,45,251),stop:.55 rgba(38,18,70,250),stop:1 rgba(36,20,76,251));
  border-right:1px solid rgba(224,121,247,106);
}
QPushButton#Nav {
  color:#EEE6FF; background:rgba(71,34,118,0);
  font-family:"Segoe UI Semibold", "Segoe UI"; font-size:13px; font-weight:750;
  border:1px solid transparent; border-radius:14px;
  padding:10px 10px; text-align:left;
}
QPushButton#Nav:hover {
  color:#FFFFFF; background:rgba(155,85,211,73);
  border:1px solid rgba(255,178,244,92);
}
QPushButton#Nav[active="true"] {
  color:#FFFFFF; font-weight:850;
  background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #F64FA4,stop:1 #AC49DB);
  border:1px solid rgba(255,185,229,215); border-radius:14px;
}
QFrame#Card {
  background:qlineargradient(x1:0,y1:0,x2:1,y2:1,
    stop:0 rgba(254,249,255,246),stop:.52 rgba(246,233,255,244),stop:1 rgba(229,215,248,245));
  border:1px solid rgba(245,199,252,198); border-radius:27px;
}
QFrame#SoftCard {
  background:qlineargradient(x1:0,y1:0,x2:1,y2:1,
    stop:0 rgba(255,246,254,238),stop:1 rgba(231,223,251,234));
  border:1px solid rgba(238,196,251,196); border-radius:24px;
}
QFrame#DailyTaskCard {
  background:qlineargradient(x1:0,y1:0,x2:1,y2:1,
    stop:0 rgba(255,250,255,247),stop:1 rgba(240,231,255,245));
  border:1px solid rgba(234,200,253,201); border-radius:21px;
}
QLabel#CardTitle {
  color:#30194D; font-family:"Bahnschrift", "Segoe UI Semibold", "Segoe UI";
  font-size:17px; font-weight:850;
}
QLabel#CardDesc { color:#655675; font-size:12px; }
QLabel#Muted { color:#71647F; }
QPushButton#Preset {
  background:rgba(255,251,255,248); color:#3A2553;
  font-family:"Segoe UI Semibold", "Segoe UI"; font-weight:850;
  border:1px solid rgba(205,156,236,166); border-radius:17px;
}
QPushButton#Preset:hover { background:#FFF5FC; border:1px solid #C585E6; }
QPushButton#Preset[active="true"] {
  color:white; border:1px solid #FF81C9;
  background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #F43B9B,stop:1 #B644D9);
}
QPushButton#Start {
  font-family:"Bahnschrift", "Segoe UI Semibold", "Segoe UI";
  color:white; font-weight:900; font-size:16px; border:none; border-radius:17px;
  background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #F551A7,stop:.6 #D54CC8,stop:1 #AD50E8);
}
QPushButton#Start:hover {background:#F03EA2;}
QPushButton#Save {
  font-family:"Segoe UI Semibold", "Segoe UI";font-weight:850;
  background:#FFF9FF;color:#6A32B2;border:1px solid rgba(212,175,244,220);border-radius:17px;
}
QPushButton#Save:hover {background:#FFEFFD;border:1px solid #D28DF2;}
QPushButton#OneClick {
  font-family:"Segoe UI Semibold", "Segoe UI";font-weight:850;
  color:white;border:1px solid rgba(255,190,236,100);border-radius:14px;
  background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #FC4CB2,stop:1 #A94DE2);
}
QPushButton#Action {
  font-family:"Segoe UI Semibold", "Segoe UI";font-weight:850;
  background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #F44BA2,stop:1 #DB4EBF);
  color:white;border:1px solid rgba(255,180,224,145);border-radius:13px;padding:10px 17px;
}
QPushButton#Action:hover {background:#E837A0;border-color:#FFA6D8;}
QPushButton#Secondary {
  color:#4F3769; font-weight:800; border-radius:13px;
  border:1px solid rgba(199,163,228,207); background:rgba(255,250,255,249);
  padding:10px 17px;
}
QPushButton#Secondary:hover {background:#FFF0FB;border-color:#BB79DD;}
QPushButton#AssetTile {
  border:1px solid rgba(195,163,219,175);border-radius:21px;
  background:rgba(247,241,252,227);padding:6px;
}
QPushButton#AssetTile:hover {border:2px solid #D58EEB;background:#FFF5FB;}
QPushButton#AssetTile[selected="true"] {border:2px solid #F768B4;background:#FFDEFA;}
QPushButton#TitleTile {border-radius:15px;}
QPushButton#TitleTile[selected="true"] {border-radius:15px;}
QFrame#MiniNavCard,QFrame#StatCard {
  background:rgba(255,251,255,243); border:1px solid rgba(220,186,245,194); border-radius:19px;
}
QFrame#PhotoDrawer {background:rgba(249,242,255,239);border:1px solid #DDBCF1;border-radius:20px;}
QPushButton#PhotoTool {border-radius:13px;color:#3A2855;font-weight:800;}
QPushButton#PhotoTab {border-radius:13px;font-weight:800;}
QPushButton#PhotoTab[active="true"] {border:1px solid #FE7FC9;background:#FFDEFA;}
QLabel#PurpleBadge {color:#7B34CB;background:#EEE1FD;border-radius:12px;font-weight:850;}
QLabel#PinkBadge {color:#BD277C;background:#FFE0F3;border-radius:12px;font-weight:850;}
QLabel#GreenBadge {color:#168151;background:#DDF9E9;border-radius:12px;font-weight:850;}
QLineEdit {
  background:rgba(250,245,255,232);color:#281C3B;
  border:1px solid rgba(177,145,211,130);border-radius:13px;
  selection-background-color:#C24ABD;
}
QLineEdit:focus {border:2px solid #BF79E2;background:white;}
QProgressBar {border-radius:6px;background:rgba(111,85,149,43);border:0;}
QProgressBar::chunk {
  background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #FF63AB,stop:1 #A75BEC);
  border-radius:6px;
}
QProgressBar#ChallengeBar::chunk {background:#B55ADE;border-radius:4px;}
QScrollBar:vertical {background:rgba(99,59,152,18);width:9px;border:0;border-radius:4px;}
QScrollBar::handle:vertical {background:rgba(167,99,213,140);border-radius:4px;min-height:36px;}
QScrollBar::handle:vertical:hover {background:rgba(211,113,228,215);}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0px;border:0;}
QScrollBar:horizontal {background:rgba(99,59,152,18);height:8px;border:0;border-radius:4px;}
QScrollBar::handle:horizontal {background:rgba(167,99,213,140);border-radius:4px;min-width:36px;}
QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal {width:0px;border:0;}
QLabel#LegacyAccountBadge {
  color:#FCE7FF;background:rgba(149,70,181,84);
  border:1px solid rgba(255,166,231,139);border-radius:15px;
}
QFrame#StatusPanel {background:#170D32;border:1px solid rgba(204,140,234,110);border-radius:16px;}
QLabel#PhotoHint {border-radius:13px;}
"""

# The Locker Room has its own locally-applied style sheet; app-only QSS
# cannot reliably override it. Add scoped refinements at its source.
STUDIO_QSS = r"""
/* PATCH N / Locker Room: style only, no gallery selection logic touched. */
QLabel#V17Heading,QLabel#V17Mega {
  color:#FFF9FF;font-family:"Bahnschrift", "Segoe UI Semibold", "Segoe UI";font-weight:900;
}
QLabel#V17Heading {font-size:24px;}
QLabel#V17Mega {font-size:30px;}
QLabel#V17Label {font-family:"Segoe UI Semibold", "Segoe UI";font-size:11px;color:#FDB7E9;}
QLabel#V17Muted {color:#E5D3F7;font-size:12px;}
QFrame#V17Panel {border-radius:28px;border:1px solid rgba(242,165,253,115);}
QFrame#V17Side {border-radius:26px;border:1px solid rgba(242,165,253,135);}
QToolButton#V17Tile {border-radius:19px;}
QToolButton#V17Tile:hover {border:2px solid rgba(248,162,255,220);}
QPushButton#V17Tab {border-radius:16px;font-family:"Segoe UI Semibold", "Segoe UI";font-weight:850;}
QPushButton#V17Action {
  border-radius:15px;font-family:"Segoe UI Semibold", "Segoe UI";font-weight:900;
}
QPushButton#V17Secondary {border-radius:14px;font-family:"Segoe UI Semibold", "Segoe UI";font-weight:850;}
QLineEdit#V17Input {border-radius:14px;}
"""

# Keep text short enough for 1366x768 with a standard 196px sidebar.
SECTION_COPY = {
 "Settings": ("LEGACY SENSOR", "v1.7.0 Beta  ·  Set up your dance space."),
 "Camera": ("CAMERA PREVIEW", "Find your best angle before you dance."),
 "Tracking": ("TRACKING", "Check your pose, calibration and tracking setup."),
 "Photo Booth": ("PHOTO BOOTH", "Capture moments and decorate your photos."),
 "Player Card": ("PLAYER CARD", "Your dancer identity, progress and favorite look."),
 "Customize": ("LOCKER ROOM", "Build your style. Make your dancer card yours."),
 "Challenges": ("CHALLENGES", "Keep moving. Earn XP and Legacy Coins."),
 "Gift Machine": ("GIFT MACHINE", "Spend Legacy Coins and unlock new rewards."),
 "Collection Book": ("COLLECTION BOOK", "Every reward, every unlock, all in one place."),
 "Results": ("SESSION RESULTS", "Your latest dance session, at a glance."),
 "About": ("ABOUT LEGACY SENSOR", "Everything you need to get started."),
}

def enhance_ui(window):
    """Only adjusts text/font family on existing GUI widgets; no new signals."""
    from PySide6.QtGui import QFont
    from PySide6.QtWidgets import QLabel
    for w in window.findChildren(QLabel):
        name=w.objectName()
        if name not in ('HeaderTitle','CardTitle','V17Heading','V17Mega'):
            continue
        f=w.font()
        f.setFamily('Bahnschrift')
        w.setFont(f)

def screen_copy(name, title, subtitle):
    return SECTION_COPY.get(name,(title,subtitle))
