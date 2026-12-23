"""Patch R UI-only refinements for Legacy Sensor 1.7.0 Beta.

Scoped colors: Settings and Challenges, no gameplay/worker/bridge hooks.
"""

SETTINGS_STYLE = r'''
QWidget#LegacySettingsHub QFrame#Card {
  background:qlineargradient(x1:0,y1:0,x2:1,y2:1,
    stop:0 rgba(255,249,255,248),stop:.5 rgba(240,226,255,247),stop:1 rgba(223,208,251,247));
  border:1px solid rgba(225,164,248,214);border-radius:26px;
}
QWidget#LegacySettingsHub QLabel#CardTitle {
  font-family:'Bahnschrift','Segoe UI Semibold','Segoe UI';font-size:17px;
  color:#311453;font-weight:850;
}
QWidget#LegacySettingsHub QLabel#CardDesc {color:#645078;font-size:12px;}
QWidget#LegacySettingsHub QPushButton#Preset {border-radius:19px;}
QWidget#LegacySettingsHub QPushButton#Preset[active='true'] {
  background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #F444A6,stop:1 #9D48DF);
  border:1px solid #FFB7E5;color:#FFFFFF;
}
'''

CHALLENGES_STYLE = r'''
/* Changes only the challenges container. Other app cards stay untouched. */
QWidget#LegacyChallengesHub QFrame#Card {
  background:qlineargradient(x1:0,y1:0,x2:1,y2:1,
    stop:0 rgba(42,19,97,248),stop:.55 rgba(61,29,128,244),stop:1 rgba(46,23,105,249));
  border:1px solid rgba(174,125,247,213);border-radius:24px;
}
QWidget#LegacyChallengesHub QFrame#DailyTaskCard {
  background:qlineargradient(x1:0,y1:0,x2:1,y2:0,
    stop:0 rgba(64,32,139,245),stop:1 rgba(75,41,151,243));
  border:1px solid rgba(162,121,243,155);border-radius:21px;
}
QWidget#LegacyChallengesHub QLabel#CardTitle {
  color:#FFFFFF;font-family:'Bahnschrift','Segoe UI Semibold','Segoe UI';
  font-size:17px;font-weight:850;
}
QWidget#LegacyChallengesHub QLabel#CardDesc {color:#DDCFF5;font-size:12px;}
QWidget#LegacyChallengesHub QLabel#PurpleBadge {
  background:rgba(140,89,229,96);color:#FBE9FF;
  border:1px solid rgba(195,155,252,96);border-radius:12px;
}
QWidget#LegacyChallengesHub QProgressBar#ChallengeBar {
  background:rgba(16,8,50,194);border:0;border-radius:5px;
}
QWidget#LegacyChallengesHub QProgressBar#ChallengeBar::chunk {
  background:qlineargradient(x1:0,y1:0,x2:1,y2:0,
    stop:0 #FF64B8,stop:.6 #B452F0,stop:1 #7B77FF);
  border-radius:5px;
}
QWidget#LegacyChallengesHub QPushButton#Secondary {
  background:rgba(249,238,255,244);color:#411877;
  border:1px solid rgba(214,176,255,222);border-radius:12px;
}
QWidget#LegacyChallengesHub QPushButton#Secondary:disabled {
  background:rgba(207,190,238,110);color:#DFD3EB;
  border:1px solid rgba(205,162,255,69);
}
'''


def challenge_progress_panel(host):
    """Read-only level/XP ribbon; all claimed rewards and existing challenges stay intact."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QFrame,QLabel,QProgressBar,QHBoxLayout,QVBoxLayout,QPushButton
    from legacy_v17_levels import PrestigeBadge, tier_for_level, LevelJourneyDialog
    xp_total=max(0,int(host.profile.get('xp',0) or 0))
    level, xp, goal = host._v17_level(xp_total)
    level=int(level); xp=max(0,int(xp)); goal=max(1,int(goal))
    frame=QFrame();frame.setObjectName('LegacyProgressRibbon')
    frame.setStyleSheet('''
       QFrame#LegacyProgressRibbon {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,
          stop:0 #372081,stop:1 #642FAD);border:1px solid #AE78F1;border-radius:23px;}
       QFrame#LegacyProgressRibbon QLabel {color:white;background:transparent;border:0;}
       QFrame#LegacyProgressRibbon QProgressBar {background:#241052;border:0;border-radius:6px;max-height:10px;min-height:10px;}
       QFrame#LegacyProgressRibbon QProgressBar::chunk {background:qlineargradient(x1:0,y1:0,x2:1,y2:0,
          stop:0 #FF6DBD,stop:1 #BE5FF0);border-radius:6px;}
       QFrame#LegacyProgressRibbon QPushButton {background:#AA42DF;color:white;border:1px solid #F3A8F0;
          border-radius:13px;padding:11px 13px;font-weight:900;}
       QFrame#LegacyProgressRibbon QPushButton:hover {background:#D14BC9;}
    ''')
    main=QHBoxLayout(frame);main.setContentsMargins(18,15,18,15);main.setSpacing(15)
    badge=PrestigeBadge(frame);badge.set_level(level);main.addWidget(badge,0,Qt.AlignVCenter)
    center=QVBoxLayout();center.setSpacing(5)
    eyebrow=QLabel('✦ YOUR DANCER PROGRESSION')
    eyebrow.setStyleSheet('font-size:11px;font-weight:900;color:#FFC3F0;letter-spacing:1px;')
    center.addWidget(eyebrow)
    title=QLabel(f'LEVEL {level}  ·  {tier_for_level(level)[1]}')
    title.setStyleSheet('font-family:Bahnschrift;font-size:22px;font-weight:900;')
    center.addWidget(title)
    bar=QProgressBar();bar.setTextVisible(False);bar.setRange(0,goal);bar.setValue(min(goal,xp))
    center.addWidget(bar)
    sub=QLabel(f'{xp} / {goal} XP  ·  Complete challenges to keep building your dancer legacy')
    sub.setStyleSheet('color:#E8D5FF;font-size:11px;');sub.setWordWrap(True)
    center.addWidget(sub)
    main.addLayout(center,1)
    open_button=QPushButton('LEVEL REWARDS  ›')
    open_button.setCursor(Qt.PointingHandCursor)
    open_button.clicked.connect(lambda:LevelJourneyDialog(host,host).exec())
    main.addWidget(open_button,0,Qt.AlignVCenter)
    return frame
