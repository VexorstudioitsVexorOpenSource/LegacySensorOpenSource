"""W5 Windows leaderboard page. Qt presentation only, never edits progress.

Reads Windows profile and an untrusted, display-only leaderboard snapshot sent
by paired WebApp after its authenticated Firestore read. Real rankings need a
trusted cloud publisher; a screenshot/snapshot is NOT proof of server ranking.
"""
import json
import time
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget, QFrame, QLabel, QVBoxLayout, QHBoxLayout, QScrollArea, QPushButton, QSizePolicy
from legacy_profile_sync import snapshot, _PROFILE_DIR

_CACHE = _PROFILE_DIR / 'w5_leaderboard_preview.json'
_ACCOUNT = _PROFILE_DIR / 'w5_account_link.json'


def _label(text, style=None, wrap=False):
    w = QLabel(str(text))
    w.setWordWrap(wrap)
    if style: w.setStyleSheet(style)
    return w


def _panel(name=''):
    p = QFrame()
    p.setObjectName(name)
    p.setStyleSheet('QFrame { background:rgba(52,24,104,236); border:1px solid #8554c5; border-radius:22px; }')
    return p


def _read_json(path, limit=45000):
    try:
        if path.stat().st_size > limit: return {}
        data=json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data,dict) else {}
    except (OSError,UnicodeError,ValueError,TypeError):
        return {}


def _format_time(secs):
    if secs<=0:return 'Brak zapisanego podglądu'
    return time.strftime('%Y-%m-%d %H:%M', time.localtime(secs))


def _clear_layout(layout):
    while layout.count():
        it=layout.takeAt(0)
        w=it.widget()
        if w: w.deleteLater()
        elif it.layout(): _clear_layout(it.layout())


def build_leaderboard_page(host):
    root = QScrollArea()
    root.setObjectName('W5LeaderboardScroll')
    root.setWidgetResizable(True)
    root.setFrameShape(QFrame.NoFrame)
    root.setStyleSheet('QScrollArea {background:transparent;border:0;} QScrollArea > QWidget > QWidget {background:transparent;}')
    content=QWidget()
    body=QVBoxLayout(content)
    body.setContentsMargins(4,4,10,18)
    body.setSpacing(14)

    top=_panel('W5MyScore')
    tl=QVBoxLayout(top);tl.setContentsMargins(22,18,22,18);tl.setSpacing(7)
    tl.addWidget(_label('✦  TWÓJ LEGACY ACCOUNT · WINDOWS + WEBAPP','color:#F5B9E8;font-size:12px;font-weight:900;letter-spacing:1px'))
    my_name=_label('Dancer','font-size:28px;font-weight:950;color:#FFFFFF')
    tl.addWidget(my_name)
    my_info=_label('LVL 1  ·  0 XP','color:#FFF;font-size:17px;font-weight:800')
    tl.addWidget(my_info)
    my_sub=_label('Źródło: profil Windows. Nie kopiujemy telefonicznego XP.','color:#D8C9E9;font-size:12px',True)
    tl.addWidget(my_sub)
    body.addWidget(top)

    card=_panel('W5BoardCard')
    cl=QVBoxLayout(card);cl.setContentsMargins(20,18,20,18);cl.setSpacing(10)
    row=QHBoxLayout()
    hdr=_label('GLOBAL LEADERBOARD','color:#FFF;font-size:20px;font-weight:900')
    row.addWidget(hdr,1)
    btn=QPushButton('↻  Odśwież')
    btn.setMinimumHeight(38)
    btn.setCursor(Qt.PointingHandCursor)
    btn.setStyleSheet('QPushButton{background:#C43ED7;color:white;border:1px solid #EE97EC;border-radius:14px;padding:7px 16px;font-size:13px;font-weight:800;} QPushButton:hover{background:#E44AB5;}')
    row.addWidget(btn)
    cl.addLayout(row)
    info=_label('Ranking online: tylko odczyt; PC nie wysyła jeszcze XP do chmury.','color:#E8D4FF;font-size:12px',True)
    cl.addWidget(info)
    status=_label('Wczytywanie…','color:#FFDB8B;font-size:12px',True)
    cl.addWidget(status)
    data_holder=QWidget()
    dlay=QVBoxLayout(data_holder);dlay.setContentsMargins(0,0,0,0);dlay.setSpacing(7)
    cl.addWidget(data_holder)
    disclaimer=_label('To jest podgląd listy pobranej przez sparowany WebApp. Pozycje są wyświetlane z cache, nie stanowią potwierdzenia wyniku. Globalna publikacja wymaga zabezpieczonego backendu.','color:#CDB8E5;font-size:11px',True)
    cl.addWidget(disclaimer)
    body.addWidget(card)
    body.addStretch(1)
    root.setWidget(content)

    def refresh():
        p=snapshot();account=_read_json(_ACCOUNT,4096);data=_read_json(_CACHE)
        name=str(p.get('nickname') or 'Dancer')
        my_name.setText(name)
        my_info.setText(f"LVL {int(p.get('level',1))}   •   {int(p.get('xp',0)):,} XP   •   {int(p.get('sessions',0))} sesji")
        _clear_layout(dlay)
        if not account.get('uid'):
            status.setText('Połącz zweryfikowany Legacy Account przez WebApp → Profile → Leaderboard.')
            return
        if data.get('uid') != account.get('uid'):
            status.setText('Konto połączone. Brak pobranego rankingu — otwórz Leaderboard w WebApp na telefonie.')
            return
        rows=data.get('rows')
        if not isinstance(rows,list) or not rows:
            status.setText('Brak opublikowanych rekordów. PC XP pozostaje lokalne, aż uruchomimy bezpieczny backend.')
            return
        status.setText(f"Podgląd z WebApp • {_format_time(int(data.get('savedAt',0) or 0))} • {len(rows)} profili")
        for i,x in enumerate(rows[:50],1):
            if not isinstance(x,dict):continue
            item=QFrame();item.setStyleSheet('QFrame{background:#4B2690;border:1px solid #8054C7;border-radius:13px;}')
            il=QHBoxLayout(item);il.setContentsMargins(14,10,14,10);il.setSpacing(10)
            il.addWidget(_label('#'+str(i),'color:#FFE26A;font-size:17px;font-weight:900;min-width:34px'))
            person=_label(x.get('nickname','Dancer'),'color:#FFFFFF;font-size:15px;font-weight:800',True)
            il.addWidget(person,1)
            xp=int(x.get('xp',0) or 0);level=int(x.get('level',1) or 1)
            il.addWidget(_label(f'LVL {level}  ·  {xp:,} XP','color:#EAC9FF;font-size:13px;font-weight:750'))
            dlay.addWidget(item)

    host._w5_board_refresh=refresh
    btn.clicked.connect(refresh)
    return root
