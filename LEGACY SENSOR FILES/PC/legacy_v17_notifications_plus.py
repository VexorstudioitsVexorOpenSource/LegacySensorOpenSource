"""Legacy Sensor Patch V: crisp, non-blocking neon notification panels.

Retains the original first-run guide flow, queue, stored notifications,
reward semantics and existing optional notification sound callbacks.
Only the presentation of T's popup notification is replaced.
"""
from __future__ import annotations

from pathlib import Path
import os

from PySide6.QtCore import Qt, QRect, QRectF, QTimer, QEasingCurve, QPropertyAnimation
from PySide6.QtGui import QColor, QPainter, QPainterPath, QBrush, QPen, QLinearGradient, QPixmap, QRadialGradient, QFont
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QLabel, QSizePolicy, QWidget

ROOT = Path(__file__).resolve().parent
ART = ROOT / 'assets' / 'ui' / 'notifications'

KINDS = {
    'guide': {'edge':'#AF85FF', 'bright':'#E9C2FF', 'eyebrow':'FIRST STEPS', 'icon':'✧'},
    'locked': {'edge':'#F7A16A', 'bright':'#FFDBB9', 'eyebrow':'REWARD LOCKED', 'icon':'◇'},
    'unlock': {'edge':'#67E9D8', 'bright':'#CBFFF5', 'eyebrow':'NEW REWARD', 'icon':'✦'},
}


def _pixmap(path):
    try:
        return QPixmap(str(path)) if path and os.path.isfile(str(path)) else QPixmap()
    except (OSError, RuntimeError):
        return QPixmap()


def _art_path(item, asset_files):
    reward_type = str(item.get('reward_type','avatar')).lower()
    raw = item.get('reward_path')
    if raw and os.path.isfile(str(raw)):
        return str(raw)
    if reward_type in ('avatar','background'):
        try:
            files=asset_files('avatars' if reward_type=='avatar' else 'backgrounds')
            idx=max(0,int(item.get('reward_index',0) or 0))
            if files and idx<len(files):return str(files[idx])
        except (ValueError,TypeError,AttributeError):pass
    return ''


class GlassNotice(QFrame):
    def __init__(self, parent, kind):
        super().__init__(parent)
        self.kind=kind
        self.setObjectName('LegacyNeonToastV')
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        # Critical: the first-launch guide must NOT block navigation / Save Profile.
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setStyleSheet('QFrame#LegacyNeonToastV {border:0;background:transparent;} '
                           'QFrame#LegacyNeonToastV QLabel {border:0;background:transparent;}')

    def paintEvent(self, event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing,True)
        p.setRenderHint(QPainter.SmoothPixmapTransform,True)
        w,h=self.width(),self.height()
        bounds=QRectF(3,3,w-6,h-6)
        rounder=QPainterPath();rounder.addRoundedRect(bounds,21,21)
        p.save();p.setClipPath(rounder)
        gradient=QLinearGradient(0,0,w,h)
        gradient.setColorAt(0,QColor('#180C39'))
        gradient.setColorAt(.58,QColor('#29135E'))
        gradient.setColorAt(1,QColor('#3A1D7C'))
        p.fillPath(rounder,QBrush(gradient))
        glow=QRadialGradient(w-100,32,165)
        main=QColor(KINDS[self.kind]['edge']);main.setAlpha(76)
        glow.setColorAt(0,main)
        glow.setColorAt(1,QColor(70,40,140,0))
        p.fillRect(bounds,QBrush(glow))
        leftbar=QLinearGradient(0,0,0,h)
        leftbar.setColorAt(0,QColor(KINDS[self.kind]['bright']))
        leftbar.setColorAt(1,QColor(KINDS[self.kind]['edge']))
        p.fillRect(QRectF(4,9,5,h-18),QBrush(leftbar))
        # Tiny glow points; all vector drawn, no blurry stretched PNGs.
        p.setPen(Qt.NoPen)
        for x,y,rad in ((w-44,23,3),(w-70,42,2),(w-33,67,2),(w-91,h-20,2)):
            dot=QColor(KINDS[self.kind]['bright']);dot.setAlpha(135)
            p.setBrush(dot);p.drawEllipse(QRectF(x-rad,y-rad,rad*2,rad*2))
        p.restore()
        p.setPen(QPen(QColor(KINDS[self.kind]['edge']),1.5))
        p.setBrush(Qt.NoBrush);p.drawPath(rounder)
        p.end()


def _reward_image(source, size=(91,98)):
    cover=QFrame();cover.setObjectName('LegacyRewardThumb')
    cover.setFixedSize(size[0],size[1])
    cover.setStyleSheet('QFrame#LegacyRewardThumb{background:#412579;border:1px solid #9870D7;'
                        'border-radius:15px;}')
    lay=QVBoxLayout(cover);lay.setContentsMargins(5,5,5,5)
    icon=QLabel();icon.setFixedSize(size[0]-10,size[1]-10)
    icon.setAlignment(Qt.AlignCenter)
    img=_pixmap(source)
    if not img.isNull():
        icon.setPixmap(img.scaled(icon.size(),Qt.KeepAspectRatio,Qt.SmoothTransformation))
    else:
        icon.setText('✦')
        icon.setStyleSheet('color:#EFC9FF;font-size:31px;')
    lay.addWidget(icon)
    return cover


def show_modern_notification(host, asset_files, guide_complete_sound,
                             locked_sound, unlock_sound):
    if getattr(host,'_notification_widget',None) is not None or not host._notification_queue:
        return False
    parent=host.centralWidget()
    if parent is None or parent.width()<520 or parent.height()<240:
        return False
    item=host._notification_queue[0]
    reward_type=str(item.get('reward_type','avatar')).lower()
    sound=str(item.get('sound','normal'))
    kind='locked' if sound=='locked' else ('guide' if reward_type=='coach' else 'unlock')
    labels=KINDS[kind]
    # First-run guide copy is longer; allow an extra line without clipping.
    height=158 if reward_type=='coach' else 132
    width=min(468,max(355,parent.width()-60))
    panel=GlassNotice(parent,kind)
    panel.setFixedSize(width,height)
    row=QHBoxLayout(panel);row.setContentsMargins(17,13,15,13);row.setSpacing(12)
    if reward_type=='coach':
        coach=('coach_rise.png' if kind=='locked' else
               'coach_party.png' if sound=='guide_complete' else 'coach_explore.png')
        art=ART/coach
    else:
        art=_art_path(item,asset_files)
    row.addWidget(_reward_image(art,(90,height-28)),0,Qt.AlignVCenter)
    copy=QVBoxLayout();copy.setContentsMargins(0,1,0,0);copy.setSpacing(5)
    eyebrow=QLabel(f"{labels['icon']}  {labels['eyebrow']}")
    eyebrow.setStyleSheet(f"color:{labels['edge']};font:800 10px 'Segoe UI Semibold';letter-spacing:.8px;")
    copy.addWidget(eyebrow)
    if reward_type=='coach':
        heading=str(item.get('title') or 'WELCOME, DANCER!')
        message=str(item.get('message') or 'Get ready to dance!')
    elif kind=='locked':
        heading=str(item.get('title') or 'NOT UNLOCKED YET')
        message=str(item.get('message') or 'Complete its Challenge to unlock this reward.')
    else:
        heading={'avatar':'AVATAR UNLOCKED!', 'background':'BACKGROUND UNLOCKED!',
                 'border':'BORDER UNLOCKED!', 'title':'NEW TITLE!'} .get(reward_type,'CHALLENGE COMPLETE!')
        message=str(item.get('reward_name') or 'Open your Collection Book to use your reward.')
    title=QLabel(heading)
    title.setWordWrap(True)
    title.setStyleSheet("font:900 18px 'Bahnschrift','Segoe UI';color:#FFFFFF;")
    copy.addWidget(title)
    body=QLabel(message)
    body.setWordWrap(True)
    body.setAlignment(Qt.AlignTop|Qt.AlignLeft)
    body.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
    body.setStyleSheet("font:12px 'Segoe UI';color:#E8D9FC;")
    copy.addWidget(body,1)
    row.addLayout(copy,1)

    # Leave the source queue intact if anything went wrong constructing UI.
    host._notification_queue.popleft()
    host._notification_widget=panel
    end_x=max(12,parent.width()-width-17)
    # Below header buttons, entirely click-through. Does not trap intro guide.
    y=min(max(103,105),max(14,parent.height()-height-86))
    start_x=parent.width()+10
    panel.setGeometry(start_x,y,width,height)
    panel.show();panel.raise_()
    try:
        if sound=='guide_complete':guide_complete_sound()
        elif sound=='locked':locked_sound()
        else:unlock_sound()
    except Exception as exc:
        print('[Legacy Patch V] Optional notification sound:',exc)
    anim=QPropertyAnimation(panel,b'geometry',host)
    anim.setDuration(360)
    anim.setStartValue(QRect(start_x,y,width,height))
    anim.setEndValue(QRect(end_x,y,width,height))
    anim.setEasingCurve(QEasingCurve.OutCubic)
    host._notification_anim=anim;anim.start()
    QTimer.singleShot(5200,host._hide_notification)
    return True
