"""Legacy Sensor v1.7.0 beta: Neon Challenges Journey (Patch S).

Presentation only. Reads existing challenge definitions and profile progress supplied
by the launcher. Rewards, profiles, daily timers and the sensor pipeline retain their
original implementations. The daily-coin screen uses the existing claim UI.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import os

from PySide6.QtCore import Qt, QRectF, QSize, Signal
from PySide6.QtGui import (
    QBrush, QColor, QFont, QLinearGradient, QPainter, QPainterPath,
    QPen, QPixmap, QRadialGradient,
)
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QProgressBar, QPushButton,
    QScrollArea, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

try:
    from legacy_v17_levels import PrestigeBadge, paint_badge, tier_for_level
except ImportError:
    PrestigeBadge = None
    paint_badge = None
    def tier_for_level(level):
        return (1, 'Dancer', '')


# The five real-world progression groups match the five navigation panels in
# the supplied reference. These are FILTERS of existing goals, not new unlocks.
GROUPS = (
    ('EXPLORE', 'Explore', '#56DBFF', '✧', 'Sessions & getting started'),
    ('SHINE', 'Shine', '#FF76EA', '◇', 'Photos & creativity'),
    ('PARTY', 'Party', '#E68BFF', '♫', 'Experience & achievements'),
    ('WORKOUT', 'Workout', '#FFE14A', '♡', 'Tracking & confidence'),
    ('RISE', 'Rise', '#42EDCF', '↑', 'Exclusive looks & titles'),
)


@dataclass
class RewardStep:
    key: str
    title: str
    detail: str
    group: str
    value: float
    goal: float
    reward_type: str
    art: str = ''

    @property
    def unlocked(self):
        return self.value >= self.goal


STYLE = r'''
QWidget#LegacyJourney {background:transparent;color:#FFFFFF;font-family:'Segoe UI','Bahnschrift';}
QWidget#LegacyJourney QLabel {color:#FFFFFF;background:transparent;}
QWidget#LegacyJourney QFrame#JourneyGroupPanel,
QWidget#LegacyJourney QFrame#JourneyDetailPanel {
    border:1px solid rgba(176,113,255,173);border-radius:21px;
    background:qlineargradient(x1:0,y1:0,x2:1,y2:1,
      stop:0 #301169,stop:0.55 #311370,stop:1 #211046);
}
QWidget#LegacyJourney QFrame#JourneyLevel {
    background:qlineargradient(x1:0,y1:0,x2:1,y2:1,
      stop:0 #461BC1,stop:0.55 #4017A7,stop:1 #251270);
    border:1px solid #8953F5;border-radius:16px;
}
QWidget#LegacyJourney QPushButton#JourneyCategory {
    background:qlineargradient(x1:0,y1:0,x2:1,y2:1,
      stop:0 #4526C9,stop:1 #30209A);
    border:1px solid #6942D8;border-radius:13px;
    color:white;font-weight:800;text-align:left;
    padding:6px 10px;min-height:31px;
}
QWidget#LegacyJourney QPushButton#JourneyCategory:hover {
    border:1px solid #F6A2FF;background:#5333D5;
}
QWidget#LegacyJourney QPushButton#JourneyCategory:checked {
    background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #5A35E3,stop:1 #6739F0);
    border:2px solid #F7B6FF;
}
QWidget#LegacyJourney QPushButton#JourneyDaily {
    background:rgba(99,53,185,170);border:1px solid #9560EE;
    border-radius:12px;color:#FFF0FF;padding:10px;font-weight:800;
}
QWidget#LegacyJourney QPushButton#JourneyDaily:checked,
QWidget#LegacyJourney QPushButton#JourneyDaily:hover {
    background:#BB47CD;border:1px solid #FFC7F3;
}
QWidget#LegacyJourney QPushButton#JourneyRow {
    background:qlineargradient(x1:0,y1:0,x2:1,y2:0,
       stop:0 #4020B1,stop:1 #481CC4);
    border:1px solid #6E47E9;border-radius:11px;text-align:left;
    color:white;padding:5px 12px;
}
QWidget#LegacyJourney QPushButton#JourneyRow:hover {background:#4E2ACE;border:1px solid #CB9BFF;}
QWidget#LegacyJourney QPushButton#JourneyRow:checked {
    background:qlineargradient(x1:0,y1:0,x2:1,y2:0,
       stop:0 #293F9E,stop:.50 #4555C3,stop:1 #3929B2);
    border:2px solid #F8D0FF;
}
QWidget#LegacyJourney QProgressBar#JourneyProgress {
    border:0;border-radius:5px;background:#281061;min-height:9px;max-height:9px;
}
QWidget#LegacyJourney QProgressBar#JourneyProgress::chunk {
    background:qlineargradient(x1:0,y1:0,x2:1,y2:0,
       stop:0 #FFE100,stop:1 #FFA831);border-radius:5px;
}
QWidget#LegacyJourney QScrollArea,
QWidget#LegacyJourney QScrollArea QWidget#JourneyScrollContent {
    background:transparent;border:0;
}
QWidget#LegacyJourney QScrollBar:vertical {background:#291354;width:9px;margin:0;border:0;}
QWidget#LegacyJourney QScrollBar::handle:vertical {background:#8552D7;border-radius:4px;min-height:20px;}
QWidget#LegacyJourney QScrollBar::add-line:vertical,
QWidget#LegacyJourney QScrollBar::sub-line:vertical {height:0px;}
/* Daily Coin screen uses the exact existing claim buttons, now with a matching palette. */
QWidget#LegacyJourney QFrame#Card {
    background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #34136E,stop:1 #4D229C);
    border:1px solid #8D55E2;border-radius:20px;
}
QWidget#LegacyJourney QFrame#DailyTaskCard {
    background:#45248B;border:1px solid #A06DEC;border-radius:14px;
}
QWidget#LegacyJourney QLabel#CardTitle {color:#FFFFFF;font-size:15px;font-weight:800;}
QWidget#LegacyJourney QLabel#CardDesc {color:#E2D2F2;font-size:11px;}
QWidget#LegacyJourney QLabel#PurpleBadge {
    background:#6631B5;color:#F8E8FF;border:1px solid #A575ED;
    border-radius:9px;
}
QWidget#LegacyJourney QProgressBar#ChallengeBar {
    background:#27104F;border:0;border-radius:4px;
}
QWidget#LegacyJourney QProgressBar#ChallengeBar::chunk {
    background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #F943BD,stop:1 #987CFF);
    border-radius:4px;
}
QWidget#LegacyJourney QPushButton#Secondary {
    background:#5834A4;color:#FFFFFF;border:1px solid #B184FF;border-radius:11px;
    padding:6px 10px;
}
QWidget#LegacyJourney QPushButton#Secondary:disabled {
    background:#48266B;color:#D9C9E3;border:1px solid #684E90;
}
QWidget#LegacyJourney QPushButton#Action {
    background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #F94BA7,stop:1 #B347DD);
    color:white;border:1px solid #FC97D1;border-radius:11px;padding:6px 10px;
}
QWidget#LegacyJourney QLabel#JourneyRewardTitle {
    color:white;font:800 21px 'Bahnschrift','Segoe UI';
}
QWidget#LegacyJourney QLabel#JourneySmall {
    color:#DCCBF5;font-size:11px;
}
QWidget#LegacyJourney QLabel#JourneyCategoryTitle {
    color:white;font:800 16px 'Bahnschrift','Segoe UI';
}
QWidget#LegacyJourney QLabel#JourneyHint {
    color:#E8D6FE;font-size:12px;
}
QWidget#LegacyJourney QPushButton#JourneyBack {
    background:#6730B3;border:1px solid #AA7BEA;border-radius:11px;
    color:white;padding:7px 15px;font-weight:700;
}
QWidget#LegacyJourney QPushButton#JourneyBack:hover {background:#8844D0;}
'''


@lru_cache(maxsize=96)
def _load_png(path):
    if not path or not os.path.isfile(path):
        return QPixmap()
    return QPixmap(path)


def _image_label(path, bounds=(61, 65)):
    label = QLabel()
    label.setFixedSize(*bounds)
    label.setAlignment(Qt.AlignCenter)
    label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
    pm = _load_png(path)
    if not pm.isNull():
        label.setPixmap(pm.scaled(QSize(*bounds), Qt.KeepAspectRatio, Qt.SmoothTransformation))
    return label


class MilestoneBadge(QWidget):
    """Authentic badge graphic supplied with Patch Q, numbered by goal position."""
    def __init__(self, ordinal, parent=None):
        super().__init__(parent)
        self.ordinal = ordinal
        self.setFixedSize(57, 57)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        if paint_badge:
            paint_badge(p, 1, QRectF(1, 1, 55, 55), draw_number=False)
        else:
            p.setPen(QPen(QColor('#FFB447'), 2))
            p.setBrush(QColor('#160C35'))
            p.drawRoundedRect(QRectF(5, 5, 47, 47), 12, 12)
        p.setFont(QFont('Segoe UI', 16, QFont.Bold))
        p.setPen(QColor('#FFC879'))
        p.drawText(QRectF(7, 6, 43, 42), Qt.AlignCenter, str(self.ordinal))
        p.end()


class RewardIllustration(QWidget):
    """High-DPI, aspect-preserving real-art preview; no hard crop of avatars."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.step = None
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumHeight(210)

    def set_step(self, step):
        self.step = step
        self.update()

    def paintEvent(self, event):
        w = float(self.width()); h = float(self.height())
        if w < 2 or h < 2:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        outer = QRectF(8, 7, w-16, h-14)
        clip = QPainterPath(); clip.addRoundedRect(outer, 17, 17)
        p.setClipPath(clip)
        backdrop = QLinearGradient(0, 0, w, h)
        backdrop.setColorAt(0, QColor('#101043'))
        backdrop.setColorAt(.5, QColor('#421B8F'))
        backdrop.setColorAt(1, QColor('#22115C'))
        p.fillRect(outer, QBrush(backdrop))
        glow = QRadialGradient(w*.54, h*.44, max(w,h)*.56)
        glow.setColorAt(0,QColor(104,75,255,108))
        glow.setColorAt(1,QColor(142,29,230,0))
        p.fillRect(outer,QBrush(glow))
        p.setPen(QPen(QColor(173,105,255,32), 1))
        for x in range(-3, 9):
            p.drawLine(int(x*54),int(h),int(x*54+h*.70),0)
        pm = _load_png(self.step.art) if self.step else QPixmap()
        if not pm.isNull():
            if self.step.reward_type in ('background',):
                size = pm.size().scaled(QSize(int(outer.width()),int(outer.height())), Qt.KeepAspectRatioByExpanding)
            else:
                size = pm.size().scaled(QSize(max(1,int(outer.width()*.94)),
                                                  max(1,int(outer.height()*.91))), Qt.KeepAspectRatio)
            x = outer.center().x()-size.width()/2
            y = outer.center().y()-size.height()/2
            # Avatar silhouettes always use contain, preventing cropped limbs.
            p.drawPixmap(QRectF(x,y,size.width(),size.height()),pm,QRectF(pm.rect()))
        elif self.step and self.step.reward_type == 'title':
            p.setPen(QColor('#FFF1FF'))
            p.setFont(QFont('Segoe UI',max(12,min(21,int(w/16))),QFont.Bold))
            p.drawText(outer.adjusted(12,18,-12,-18),Qt.AlignCenter|Qt.TextWordWrap,self.step.title)
        else:
            p.setPen(QColor('#BD97FF'))
            p.setFont(QFont('Segoe UI',36,QFont.Bold))
            p.drawText(outer,Qt.AlignCenter,'✦')
        if self.step and not self.step.unlocked:
            p.fillRect(outer,QColor(15,6,49,66))
        p.setClipping(False)
        p.setPen(QPen(QColor('#D8B1FF'),1.5))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(outer,17,17)
        p.end()


class JourneyPage(QWidget):
    """Three-column navigation inspired by the supplied challenge references."""
    def __init__(self, host, definitions, challenge_value, avatars,
                 backgrounds, background_rule, title_rewards,
                 requirement_value, requirement_desc, parent=None):
        super().__init__(parent)
        self.setObjectName('LegacyJourney')
        self.host = host
        self.setStyleSheet(STYLE)
        self.profile = dict(host.profile)
        self.steps = []
        self.buttons = []
        self.categories = {}
        self._make_steps(definitions,challenge_value,avatars,backgrounds,
                         background_rule,title_rewards,requirement_value,requirement_desc)
        self._build()
        self.setMinimumWidth(815)

    def _make_steps(self,definitions,value_fn,avatars,backgrounds,background_rule,
                    titles,requirement_value,requirement_desc):
        kinds={'sessions':'EXPLORE','photos':'SHINE',
               'xp':'PARTY','minutes':'WORKOUT','hours':'WORKOUT',
               'confidence':'WORKOUT'}
        for ch in definitions:
            idx=int(ch.get('reward_index',-1))
            if idx < 0 or idx >= len(avatars):
                continue
            self.steps.append(RewardStep(
                'avatar:'+str(ch.get('id',idx)),ch.get('title','Avatar reward'),
                ch.get('desc','Complete this goal.'),kinds.get(ch.get('type'),'EXPLORE'),
                float(value_fn(self.profile,ch)),max(1.0,float(ch.get('goal',1))),
                'avatar',str(avatars[idx])))
        for path in backgrounds:
            rule=background_rule(path)
            if not rule: continue
            kind,goal,title=rule
            self.steps.append(RewardStep(
                'background:'+path,title,requirement_desc(kind,goal),'RISE',
                float(requirement_value(self.profile,kind)),max(1.0,float(goal)),
                'background',str(path)))
        for title,kind,goal in titles:
            if kind=='free':continue
            self.steps.append(RewardStep(
                'title:'+title,title,requirement_desc(kind,goal),'RISE',
                float(requirement_value(self.profile,kind)),max(1.0,float(goal)),
                'title'))
        for group,_,_,_,_ in GROUPS:
            self.categories[group]=[s for s in self.steps if s.group==group]

    def _build(self):
        outer=QHBoxLayout(self)
        outer.setContentsMargins(3,2,3,2)
        outer.setSpacing(12)

        # Left: level XP summary and five challenge category buttons.
        side=QFrame(); side.setObjectName('JourneyGroupPanel')
        side.setMinimumWidth(211);side.setMaximumWidth(249)
        left=QVBoxLayout(side);left.setContentsMargins(12,9,12,9);left.setSpacing(4)
        self._level_card(left)
        over=QLabel('COMPLETE GOALS TO')
        over.setAlignment(Qt.AlignCenter)
        over.setStyleSheet('font-size:13px;color:#F1E4FF;')
        left.addWidget(over)
        sub=QLabel('EARN ✧ XP & REWARDS')
        sub.setAlignment(Qt.AlignCenter)
        sub.setStyleSheet('font-size:12px;color:#FFD63A;font-weight:900;')
        left.addWidget(sub)
        left.addSpacing(2)
        for group,title,accent,symbol,description in GROUPS:
            done=sum(s.unlocked for s in self.categories[group]); total=len(self.categories[group]);
            b=QPushButton(f'  {symbol}   {title.upper()}')
            b.setObjectName('JourneyCategory')
            b.setCheckable(True)
            b.setFixedHeight(43)
            b.setToolTip(description)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda checked=False,k=group:self._select_group(k))
            left.addWidget(b)
            self.buttons.append((group,b))
            bar=QProgressBar();bar.setObjectName('JourneyProgress')
            bar.setRange(0,max(1,total));bar.setValue(done)
            bar.setFixedHeight(5)
            bar.setStyleSheet('QProgressBar#JourneyProgress::chunk {background:'+accent+';border-radius:3px;}')
            left.addWidget(bar)
        left.addStretch(1)
        daily=QPushButton('✦  DAILY COINS  ·  CLAIM REWARDS')
        daily.setObjectName('JourneyDaily');daily.setCheckable(True)
        daily.clicked.connect(lambda:self._select_group('DAILY'))
        daily.setCursor(Qt.PointingHandCursor)
        daily.setFixedHeight(37)
        left.addWidget(daily)
        self.daily_button=daily
        outer.addWidget(side,0)

        # Center + right are a single stack so daily tasks can reuse their old UI.
        self.content_stack=QStackedWidget()
        roadmap=QWidget();roadmap.setObjectName('JourneyRoadmap')
        rlayout=QHBoxLayout(roadmap);rlayout.setContentsMargins(0,0,0,0);rlayout.setSpacing(12)
        center=QFrame();center.setObjectName('JourneyGroupPanel')
        middle=QVBoxLayout(center);middle.setContentsMargins(13,10,10,9);middle.setSpacing(5)
        center_head=QLabel('YOUR REWARD JOURNEY')
        center_head.setStyleSheet('font:800 17px "Bahnschrift","Segoe UI";color:#FFE3FE;')
        middle.addWidget(center_head)
        self.center_sub=QLabel('Every reward has a real goal')
        self.center_sub.setObjectName('JourneySmall')
        middle.addWidget(self.center_sub)
        self.list_area=QScrollArea()
        self.list_area.setWidgetResizable(True)
        self.list_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list_area.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        middle.addWidget(self.list_area,1)
        rlayout.addWidget(center,5)

        info=QFrame();info.setObjectName('JourneyDetailPanel');info.setMinimumWidth(235)
        right=QVBoxLayout(info);right.setContentsMargins(14,14,14,16);right.setSpacing(7)
        self.art=RewardIllustration()
        right.addWidget(self.art,1)
        self.name=QLabel('')
        self.name.setObjectName('JourneyRewardTitle')
        self.name.setWordWrap(True)
        right.addWidget(self.name)
        self.kind=QLabel('');self.kind.setObjectName('JourneySmall')
        right.addWidget(self.kind)
        self.detail=QLabel('');self.detail.setObjectName('JourneyHint')
        self.detail.setWordWrap(True)
        right.addWidget(self.detail)
        self.state=QLabel('');self.state.setWordWrap(True)
        self.state.setStyleSheet('color:#FFDD70;font-size:11px;font-weight:700;')
        right.addWidget(self.state)
        rlayout.addWidget(info,4)
        self.content_stack.addWidget(roadmap)
        # Original daily system is kept intact: claim buttons call the old handler.
        daily_wrap=QWidget();daily_wrap.setObjectName('JourneyDailyBody')
        daily_layout=QVBoxLayout(daily_wrap)
        daily_layout.setContentsMargins(2,0,2,0)
        daily_layout.setSpacing(8)
        dtop=QHBoxLayout()
        dlabel=QLabel('DAILY COIN CHALLENGES')
        dlabel.setStyleSheet('font:800 19px "Bahnschrift","Segoe UI";')
        dtop.addWidget(dlabel);dtop.addStretch()
        back=QPushButton('← REWARD JOURNEY')
        back.setObjectName('JourneyBack')
        back.clicked.connect(lambda:self._select_group('EXPLORE'))
        dtop.addWidget(back)
        daily_layout.addLayout(dtop)
        daily_scroll=QScrollArea();daily_scroll.setWidgetResizable(True)
        daily_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        original=QWidget();original.setObjectName('JourneyScrollContent')
        orig_layout=QVBoxLayout(original);orig_layout.setContentsMargins(0,0,8,5)
        orig_layout.addWidget(self.host._daily_challenges_section())
        orig_layout.addStretch(1)
        daily_scroll.setWidget(original)
        daily_layout.addWidget(daily_scroll,1)
        self.content_stack.addWidget(daily_wrap)
        outer.addWidget(self.content_stack,1)
        self._select_group('EXPLORE')

    def _level_card(self,layout):
        frame=QFrame();frame.setObjectName('JourneyLevel')
        col=QVBoxLayout(frame);col.setContentsMargins(10,8,10,8);col.setSpacing(3)
        total_xp=max(0,int(self.profile.get('xp',0) or 0))
        try:level,xp,goal=self.host._v17_level(total_xp)
        except Exception:level,xp,goal=1+total_xp//500,total_xp%500,500
        level=max(1,int(level));xp=max(0,int(xp));goal=max(1,int(goal))
        if PrestigeBadge:
            badge=PrestigeBadge(frame);badge.set_level(level);badge.setFixedSize(61,61)
            col.addWidget(badge,0,Qt.AlignHCenter)
        else:
            mark=QLabel(str(level));mark.setAlignment(Qt.AlignCenter)
            mark.setStyleSheet('font-size:32px;font-weight:900;')
            col.addWidget(mark)
        progress=QProgressBar();progress.setObjectName('JourneyProgress')
        progress.setTextVisible(False);progress.setRange(0,goal)
        progress.setValue(min(xp,goal));col.addWidget(progress)
        xp_text=QLabel(f'LVL {level}   ·   {xp} / {goal} XP')
        xp_text.setAlignment(Qt.AlignCenter)
        xp_text.setStyleSheet('color:#EEDBFF;font-size:10px;')
        col.addWidget(xp_text)
        layout.addWidget(frame)

    def _select_group(self,group):
        self.daily_button.setChecked(group=='DAILY')
        for key,btn in self.buttons:
            btn.setChecked(key==group)
        if group=='DAILY':
            self.content_stack.setCurrentIndex(1)
            return
        self.content_stack.setCurrentIndex(0)
        steps=self.categories.get(group,[])
        self.center_sub.setText(f'{len(steps)} goals  •  Select a reward to inspect it')
        content=QWidget();content.setObjectName('JourneyScrollContent')
        column=QVBoxLayout(content);column.setContentsMargins(2,3,8,6);column.setSpacing(3)
        self.row_buttons=[]
        for i,step in enumerate(steps,1):
            row=QPushButton();row.setObjectName('JourneyRow')
            row.setCheckable(True);row.setMinimumHeight(79)
            row.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
            row.setCursor(Qt.PointingHandCursor)
            hl=QHBoxLayout(row);hl.setContentsMargins(9,6,9,6);hl.setSpacing(10)
            hl.addWidget(MilestoneBadge(i,row))
            if step.art:
                hl.addWidget(_image_label(step.art,(52,58)))
            else:
                label=QLabel('✦');label.setFixedSize(52,58)
                label.setAlignment(Qt.AlignCenter)
                label.setStyleSheet('font-size:24px;color:#FDAEFF;')
                label.setAttribute(Qt.WA_TransparentForMouseEvents,True)
                hl.addWidget(label)
            text=QVBoxLayout();text.setSpacing(2)
            title=QLabel(step.title)
            title.setWordWrap(True)
            title.setAttribute(Qt.WA_TransparentForMouseEvents,True)
            title.setStyleSheet('color:'+('#FFFFFF' if step.unlocked else '#C8B1E9')+';font:700 13px "Segoe UI";')
            text.addWidget(title)
            status=QLabel('UNLOCKED' if step.unlocked else 'LOCKED  ·  GOAL IN PROGRESS')
            status.setAttribute(Qt.WA_TransparentForMouseEvents,True)
            status.setStyleSheet('color:'+('#78F6CC' if step.unlocked else '#C3A6DC')+';font-size:10px;')
            text.addWidget(status)
            hl.addLayout(text,1)
            if not step.unlocked:
                lock=QLabel('🔒');lock.setFixedSize(24,24)
                lock.setAttribute(Qt.WA_TransparentForMouseEvents,True)
                hl.addWidget(lock)
            row.clicked.connect(lambda checked=False,s=step:self._choose_step(s))
            column.addWidget(row)
            self.row_buttons.append((step,row))
            if i!=len(steps):
                arrow=QLabel('▼')
                arrow.setAlignment(Qt.AlignCenter)
                arrow.setFixedHeight(15)
                arrow.setStyleSheet('color:#FFDA24;font-size:12px;')
                column.addWidget(arrow)
        column.addStretch(1)
        # Ownership: QScrollArea safely discards the old content widget.
        self.list_area.setWidget(content)
        first=next((s for s in steps if not s.unlocked),steps[0] if steps else None)
        self._choose_step(first)
        self.list_area.verticalScrollBar().setValue(0)

    def _choose_step(self,step):
        for entry,btn in self.row_buttons:
            btn.setChecked(entry is step)
        self.art.set_step(step)
        if step is None:
            self.name.setText('YOUR NEXT REWARD')
            self.kind.setText('')
            self.detail.setText('Keep dancing to explore new goals.')
            self.state.setText('')
            return
        self.name.setText(step.title)
        self.kind.setText(step.reward_type.upper()+'   ·   PERMANENT GOAL')
        self.detail.setText(step.detail)
        if step.unlocked:
            self.state.setText('✦ UNLOCKED  ·  Available through your existing collection')
        else:
            self.state.setText('🔒 IN PROGRESS  ·  '+f'{min(step.value,step.goal):g} / {step.goal:g}')


def build_challenge_journey(host,definitions,challenge_value,avatars,
                            backgrounds,background_rule,title_rewards,
                            requirement_value,requirement_desc):
    return JourneyPage(host,definitions,challenge_value,avatars,backgrounds,
                       background_rule,title_rewards,requirement_value,
                       requirement_desc)


# LEGACY PATCH V / EXTRA AVATAR AND BORDER QUESTS
# Add presentation of real additional goals without modifying old claim timers.
_original_v_make_steps = JourneyPage._make_steps

def _make_steps_with_quest_borders(self, *args, **kwargs):
    _original_v_make_steps(self, *args, **kwargs)
    try:
        from legacy_v17_reward_plus import extra_border_steps
        for data in extra_border_steps(self.host, self.profile):
            self.steps.append(RewardStep(**data))
        for group, _, _, _, _ in GROUPS:
            self.categories[group] = [step for step in self.steps if step.group == group]
    except Exception as exc:
        print('[Legacy Patch V] Border goal list fallback:', exc)

JourneyPage._make_steps = _make_steps_with_quest_borders

