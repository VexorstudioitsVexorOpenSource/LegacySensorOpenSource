"""Legacy Sensor 1.7.0 — local, cosmetic XP / prestige UI.

Reads existing profile XP; DOES NOT grant XP, change rewards, edit profiles,
start sensor workers, or alter Firebase/game scoring. PNGs provided by user.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import Qt, QRectF, QSize
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QWidget, QLabel, QFrame, QDialog, QVBoxLayout, QHBoxLayout,
    QScrollArea, QProgressBar, QPushButton
)

ASSET_DIR = Path(__file__).resolve().parent / 'assets' / 'ui' / 'prestige'
# VISUAL tiers; they do not redefine existing game rewards or progression.
TIERS = (
    (1, 'Bronze', 'PrestigeLevel_Bronze1.png'),
    (10, 'Silver', 'PrestigeLevel_Silver1.png'),
    (20, 'Gold', 'PrestigeLevel_Gold1.png'),
    (30, 'Platinum', 'PrestigeLevel_Platinum1.png'),
    (40, 'Master', 'PrestigeLevel_Master1.png'),
    (50, 'Rainbow I', 'PrestigeLevel_Rainbow01.png'),
    (60, 'Rainbow II', 'PrestigeLevel_Rainbow11.png'),
    (70, 'Rainbow III', 'PrestigeLevel_Rainbow21.png'),
    (80, 'Rainbow IV', 'PrestigeLevel_Rainbow31.png'),
)


def tier_for_level(level):
    level = max(1, int(level or 1))
    current = TIERS[0]
    for entry in TIERS:
        if level >= entry[0]:
            current = entry
        else:
            break
    return current


@lru_cache(maxsize=16)
def _pixmap(filename):
    return QPixmap(str(ASSET_DIR / filename))


def paint_badge(painter, level, area, *, draw_number=True):
    """Paint the user's original badge asset inside an existing QPainter."""
    level = max(1, int(level or 1))
    pix = _pixmap(tier_for_level(level)[2])
    painter.save()
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    if not pix.isNull():
        painter.drawPixmap(area, pix, QRectF(pix.rect()))
    else:  # Safe fallback when user has not copied the level PNGs.
        painter.setPen(QPen(QColor('#FBA5E6'), 2))
        painter.setBrush(QColor('#211046'))
        painter.drawRoundedRect(area.adjusted(4, 4, -4, -4), 12, 12)
    if draw_number:
        font = QFont('Bahnschrift', 17 if level < 100 else 14, QFont.Bold)
        painter.setFont(font)
        painter.setPen(QColor('#FFF5FF'))
        # The original PNG's dark pentagon occupies the central ~75%.
        number_area = QRectF(area.x() + area.width()*.14,
                             area.y() + area.height()*.13,
                             area.width()*.72, area.height()*.66)
        painter.drawText(number_area, Qt.AlignCenter, str(level))
    painter.restore()


class PrestigeBadge(QWidget):
    """Small live level icon for the Player Card summary; no app timers."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self._level = 1
        self.setFixedSize(74, 74)
        self.setToolTip('')

    def set_level(self, level):
        self._level = max(1, int(level or 1))
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        paint_badge(painter, self._level, QRectF(0, 0, self.width(), self.height()))
        painter.end()


class LevelJourneyDialog(QDialog):
    """Read-only progression map. Milestone = cosmetic badge, not inventory."""
    def __init__(self, host, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Legacy Sensor • Level Progression')
        self.resize(570, 610)
        self.setMinimumWidth(430)
        self.setStyleSheet('''
        QDialog { background:#1A0D3B;color:white; }
        QLabel { color:white;background:transparent; }
        QFrame#Milestone { background:#332067;border:1px solid #8B53C3;border-radius:16px; }
        QFrame#Milestone[active="true"] {border:2px solid #FF79CB;background:#542371;}
        QScrollArea { background:transparent;border:none; }
        QScrollArea QWidget#Items {background:transparent;}
        QProgressBar {background:#442567;border:0;border-radius:5px;max-height:9px;min-height:9px;}
        QProgressBar::chunk {background:#F65AB8;border-radius:5px;}
        QPushButton {background:#B344D8;color:white;border-radius:12px;padding:11px;font-weight:bold;}
        ''')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 19, 22, 19)
        layout.setSpacing(12)
        title = QLabel('YOUR DANCER PROGRESSION')
        title.setStyleSheet('font:900 21px "Bahnschrift";color:#FFB2E7')
        layout.addWidget(title)
        total_xp = max(0, int(host.profile.get('xp', 0) or 0))
        try:
            level, xp_in, xp_goal = host._v17_level(total_xp)
        except Exception:
            level, xp_in, xp_goal = 1 + total_xp//500, total_xp%500, 500
        level = max(1,int(level))
        caption = QLabel(f'LEVEL {level}  •  {xp_in} / {xp_goal} XP  •  {tier_for_level(level)[1]}')
        caption.setStyleSheet('font:700 14px "Segoe UI";')
        layout.addWidget(caption)
        progress=QProgressBar()
        progress.setTextVisible(False)
        progress.setRange(0, max(1,int(xp_goal)))
        progress.setValue(min(int(xp_in),max(1,int(xp_goal))))
        layout.addWidget(progress)
        hint=QLabel('Earn XP in Legacy Sensor to reach a new badge tier.\nThis view does not alter your existing collection or rewards.')
        hint.setWordWrap(True)
        hint.setStyleSheet('color:#D9C6F0;font:12px "Segoe UI";')
        layout.addWidget(hint)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner=QWidget()
        inner.setObjectName('Items')
        rows=QVBoxLayout(inner)
        rows.setContentsMargins(2, 4, 8, 4)
        rows.setSpacing(10)
        for min_level, tier_name, icon in TIERS:
            row=QFrame()
            row.setObjectName('Milestone')
            row.setProperty('active', tier_for_level(level)[0] == min_level)
            row_layout=QHBoxLayout(row)
            row_layout.setContentsMargins(12,9,12,9)
            mini=PrestigeBadge(row)
            mini.setFixedSize(61,61)
            mini.set_level(min_level)
            row_layout.addWidget(mini)
            body=QVBoxLayout()
            name=QLabel(f'LEVEL {min_level}  ·  {tier_name}')
            name.setStyleSheet('font:800 15px "Segoe UI"')
            status='Unlocked' if level>=min_level else f'Unlocks at level {min_level}'
            description=QLabel(status)
            description.setStyleSheet('color:#CBB9EB;font:12px "Segoe UI";')
            body.addWidget(name)
            body.addWidget(description)
            row_layout.addLayout(body,1)
            rows.addWidget(row)
        rows.addStretch(1)
        scroll.setWidget(inner)
        layout.addWidget(scroll,1)
        close=QPushButton('Close')
        close.clicked.connect(self.accept)
        layout.addWidget(close)


class ResultsStars(QWidget):
    """Decorative review of tracking confidence; never claims game scoring."""
    def __init__(self, result, parent=None):
        super().__init__(parent)
        row=QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(9)
        icon=QLabel()
        star_asset=_pixmap('SuperStar_LandscapeCursor.png')
        if not star_asset.isNull():
            icon.setPixmap(star_asset.scaled(QSize(76,37), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            icon.setText('✦')
        row.addWidget(icon)
        column=QVBoxLayout()
        try:
            frames=max(0,int(result.get('frames',0) or 0))
            confidence=max(0,min(100,float(result.get('avg_confidence',0) or 0)))
        except (ValueError,TypeError):
            frames,confidence=0,0
        stars=max(0,min(5,int(round(confidence/20.0)))) if frames else 0
        grade=QLabel('★'*stars + '☆'*(5-stars))
        grade.setStyleSheet('color:#FFE17A;font:900 19px "Segoe UI";letter-spacing:2px;')
        column.addWidget(grade)
        detail=QLabel('TRACKING QUALITY · VISUAL ONLY' if frames else 'NO TRACKED FRAMES · NOT RATED')
        detail.setStyleSheet('color:#DFC3EF;font:9px "Segoe UI";')
        column.addWidget(detail)
        row.addLayout(column)
        row.addStretch()
