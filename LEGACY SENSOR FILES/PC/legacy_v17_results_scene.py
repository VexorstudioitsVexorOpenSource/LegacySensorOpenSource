"""Results-only immersive Qt view for Legacy Sensor v1.7.0 BETA (Patch O).

Everything scenic in this module is used ONLY by Session Results.  Images,
selected cosmetics, XP, tracking state and gameplay routines are read-only.
"""
from __future__ import annotations

import math
import time

from PySide6.QtCore import Qt, QRectF, QTimer
from PySide6.QtGui import (
    QColor, QPainter, QPainterPath, QLinearGradient, QRadialGradient,
    QPen, QBrush, QPixmap,
)
from PySide6.QtWidgets import (
    QWidget, QFrame, QLabel, QVBoxLayout, QHBoxLayout, QGridLayout,
    QPushButton, QSizePolicy,
)

# Only imported when a Results page with a result is opened.
from legacy_v17_studio import chosen, choices, draw_image, fx_shapes
# LEGACY PATCH P / FULL-BODY RESULTS AVATAR
from legacy_v17_avatar_fit import draw_full_avatar

RESULTS_STYLE = r"""
QFrame#LSOResultsPanel {
 background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 rgba(37,14,80,239),stop:.55 rgba(42,19,95,235),stop:1 rgba(27,13,69,245));
 border:1px solid rgba(242,165,252,185);border-radius:28px;
}
QLabel#LSOResultsEyebrow {font:900 12px "Segoe UI Semibold";color:#FFB8ED;letter-spacing:1px;background:transparent;}
QLabel#LSOResultsRank {font:900 27px "Bahnschrift";color:#FF95DD;background:transparent;}
QLabel#LSOResultsName {font:800 14px "Segoe UI";color:#FFFFFF;background:transparent;}
QFrame#LSOResultStat {
 background:rgba(101,55,158,155);border:1px solid rgba(215,158,251,135);border-radius:15px;
}
QLabel#LSOStatValue {font:900 21px "Bahnschrift";color:#FFFFFF;background:transparent;}
QLabel#LSOStatCaption {font:650 11px "Segoe UI";color:#E3CFF4;background:transparent;}
QFrame#LSOResultsQuality {background:rgba(94,39,144,157);border:1px solid rgba(217,162,255,132);border-radius:17px;}
QLabel#LSOResultsQualityTitle {font:800 11px "Segoe UI";color:#F0DBFF;background:transparent;}
QLabel#LSOResultsQualityValue {font:900 20px "Bahnschrift";color:#93F5C4;background:transparent;}
QPushButton#LSOResultsPrimary {font:900 14px "Segoe UI Semibold";color:#FFFFFF;border:1px solid #FF9FE6;border-radius:15px;
 background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #FA4EA6,stop:1 #BA45E7);min-height:42px;}
QPushButton#LSOResultsPrimary:hover {background:#F541AD;}
QPushButton#LSOResultsSecondary {font:800 14px "Segoe UI Semibold";color:#FFFFFF;border:1px solid rgba(240,189,255,165);border-radius:15px;
 background:rgba(92,52,146,205);min-height:42px;}
QPushButton#LSOResultsSecondary:hover {background:rgba(130,65,190,235);}
"""


def _n(res, key, default=0.0):
    try:
        return float(res.get(key, default) or 0.0)
    except (TypeError, ValueError, OverflowError):
        return float(default)


def _label(text, name, wordwrap=False):
    x = QLabel(str(text))
    x.setObjectName(name)
    x.setWordWrap(wordwrap)
    x.setTextFormat(Qt.PlainText)
    return x


def _fallback_art(host, kind):
    """Use the existing offline profile art if a newer cosmetic was not set."""
    try:
        paths = host._v17_existing_assets('avatars' if kind == 'Avatars' else 'backgrounds')
        ix = int(host.profile.get('selected_avatar' if kind == 'Avatars' else 'selected_background', 0))
        if 0 <= ix < len(paths):
            return paths[ix]
    except (AttributeError, ValueError, TypeError, IndexError):
        pass
    return None


class ResultsScene(QWidget):
    """Owns just the Results background, enlarged dancer and selected FX.

    Does not alter the application's global wallpaper, Player Card, camera,
    tracking or running sensor. A 10fps timer is active only while visible.
    """
    def __init__(self, host, catalog, res):
        super().__init__()
        self.host = host
        self.catalog = catalog
        self.res = dict(res)
        self.profile = dict(host.profile)
        self.background_path = chosen(self.profile, 'Backgrounds', catalog) or _fallback_art(host, 'Backgrounds')
        self.avatar_path = chosen(self.profile, 'Avatars', catalog) or _fallback_art(host, 'Avatars')
        self.effect_name = choices(self.profile).get('Effects', '')
        self.started = time.monotonic()
        self._bg_original = catalog.image(self.background_path, (1300, 850)) if self.background_path else QPixmap()
        self._bg_soft = QPixmap()
        self._bg_size = (0, 0)
        self.setObjectName('LSOResultsScene')
        self.setMinimumHeight(520)
        self.setMinimumWidth(600)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setAttribute(Qt.WA_StyledBackground, False)

        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(20, 18, 20, 18)
        self.lay.setSpacing(12)
        self.lay.addStretch(10)  # Full-body avatar is painted in this free area.
        self.panel = self._build_panel()
        self.lay.addWidget(self.panel, 9)

        self._ticker = QTimer(self)
        self._ticker.setInterval(100)
        self._ticker.timeout.connect(self._animate)

    def showEvent(self, ev):
        super().showEvent(ev)
        if self.avatar_path or self.effect_name:
            self._ticker.start()

    def hideEvent(self, ev):
        self._ticker.stop()
        super().hideEvent(ev)

    def _animate(self):
        if self.isVisible() and not self.window().isMinimized():
            self.update()

    def resizeEvent(self, ev):
        self._bg_size = (0, 0)  # Re-render soft background only on resize.
        super().resizeEvent(ev)

    def _soft_background(self, size):
        """Native Qt soft-focus with graceful fallback; cached per stage size."""
        if self._bg_original.isNull():
            return QPixmap()
        w = min(1180, max(1, size.width()))
        h = min(800, max(1, size.height()))
        if self._bg_size == (w, h) and not self._bg_soft.isNull():
            return self._bg_soft
        # A low-res intermediate softened with SmoothTransformation creates
        # the ambient focus backdrop without requiring Pillow or WebEngine.
        img = self._bg_original.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        down = img.scaled(max(48, w // 16), max(36, h // 16), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        self._bg_soft = down.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        self._bg_size = (w, h)
        return self._bg_soft

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        w = float(self.width())
        h = float(self.height())
        if w < 20 or h < 20:
            p.end()
            return
        rect = QRectF(1, 1, w - 2, h - 2)
        path = QPainterPath()
        path.addRoundedRect(rect, 28, 28)
        p.setClipPath(path)
        grad = QLinearGradient(0, 0, w, h)
        grad.setColorAt(0, QColor('#332073'))
        grad.setColorAt(.56, QColor('#27165E'))
        grad.setColorAt(1, QColor('#170D36'))
        p.fillRect(rect, QBrush(grad))
        soft = self._soft_background(self.size())
        if not soft.isNull():
            p.setOpacity(.70)
            p.drawPixmap(rect, soft, QRectF(soft.rect()))
            p.setOpacity(1)
        veil = QLinearGradient(0, 0, w, h)
        veil.setColorAt(0, QColor(36, 10, 94, 125))
        veil.setColorAt(.46, QColor(38, 15, 86, 75))
        veil.setColorAt(1, QColor(19, 9, 53, 191))
        p.fillRect(rect, QBrush(veil))

        # Soft ambient halos (Results only), kept away from panel text.
        for cx,cy,r,color in ((.28,.48,.36,'#FD5CBF'),(.60,.13,.28,'#68B8FF'),(.36,.93,.22,'#8F4DFF')):
            g = QRadialGradient(w*cx,h*cy,w*r)
            c=QColor(color);c.setAlpha(74);g.setColorAt(0,c)
            c.setAlpha(0);g.setColorAt(1,c)
            p.setPen(Qt.NoPen);p.setBrush(g)
            p.drawEllipse(QRectF(w*(cx-r),h*(cy-r),w*r*2,w*r*2))

        left_w=max(170, w*.50)
        avatar_area=QRectF(10,h*.04,max(140,left_w-20),h*.91)
        if self.avatar_path:
            # Image is fully contained; avoid the old cropped full-body avatar.
            t=time.monotonic()-self.started
            p.save()
            dx=1.5*math.sin(t*1.5);dy=3.1*math.sin(t*1.8)
            p.translate(dx,dy)
            # Match the full-body drawing already used by Player Card.
            # '_DancerCard' artwork can be precropped; '_Full' is not.
            draw_full_avatar(self.catalog,p,self.avatar_path,avatar_area,draw_image)
            p.restore()
        else:
            p.setPen(QColor('#FCE7FF'))
            p.drawText(avatar_area, Qt.AlignCenter, 'Your dancer')

        if self.effect_name:
            p.save()
            # Original FX renderer paints in a 318x448 canvas. Scale it only
            # around the full-body hero, never over the session-stat panel.
            scale=min((left_w-12)/318.,(h-14)/448.)
            scale=max(.1,scale)
            p.translate((left_w-318*scale)/2,(h-448*scale)/2)
            p.scale(scale,scale)
            fx_shapes(p,self.effect_name,t=time.monotonic()-self.started)
            p.restore()
        p.setClipping(False)
        p.setPen(QPen(QColor(247,172,255,117),1.6))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        p.end()

    def _build_panel(self):
        f = QFrame()
        f.setObjectName('LSOResultsPanel')
        f.setStyleSheet(RESULTS_STYLE)
        lay=QVBoxLayout(f)
        lay.setContentsMargins(19,16,19,16)
        lay.setSpacing(9)
        head=_label('✦   YOUR SESSION', 'LSOResultsEyebrow')
        lay.addWidget(head)
        rank=str(self.res.get('rank','SESSION COMPLETE'))
        rank_label=_label(rank, 'LSOResultsRank',True)
        lay.addWidget(rank_label)
        # LEGACY PATCH Q / RESULTS STARS (visual confidence, NOT game score)
        from legacy_v17_levels import ResultsStars
        lay.addWidget(ResultsStars(self.res, f))
        name=str(self.profile.get('nickname','Legacy Dancer'))[:24]
        lay.addWidget(_label(name+'  ·  Latest session', 'LSOResultsName'))
        sec=max(0,int(_n(self.res,'seconds')))
        mm,ss=divmod(sec,60)
        vals=[
            ('Tracking Time',f'{mm:02d}:{ss:02d}'),
            ('Average Confidence',f"{_n(self.res,'avg_confidence'):.0f}%"),
            ('Best Confidence',f"{_n(self.res,'best_confidence'):.0f}%"),
            ('Tracking Losses',str(max(0,int(_n(self.res,'losses'))))),
            ('Frames Tracked',f"{max(0,int(_n(self.res,'frames'))):,}"),
            ('XP Earned',f"+{max(0,int(_n(self.res,'xp_earned')))} XP"),
        ]
        grid=QGridLayout();grid.setHorizontalSpacing(8);grid.setVerticalSpacing(8)
        for i,(caption,value) in enumerate(vals):
            stat=QFrame();stat.setObjectName('LSOResultStat')
            column=QVBoxLayout(stat);column.setContentsMargins(11,8,11,8);column.setSpacing(2)
            column.addWidget(_label(value,'LSOStatValue'))
            column.addWidget(_label(caption,'LSOStatCaption',True))
            grid.addWidget(stat,i//2,i%2)
        lay.addLayout(grid)
        coins=max(0,int(_n(self.res,'coins_earned')))
        if coins:
            coin_line=_label(f'✦   +{coins} LEGACY COINS','LSOResultsEyebrow')
            lay.addWidget(coin_line)
        quality=QFrame();quality.setObjectName('LSOResultsQuality')
        ql=QVBoxLayout(quality);ql.setContentsMargins(13,8,13,8);ql.setSpacing(3)
        ql.addWidget(_label('SESSION QUALITY','LSOResultsQualityTitle'))
        ql.addWidget(_label(rank,'LSOResultsQualityValue',True))
        lay.addWidget(quality)
        lay.addStretch(1)
        actions=QHBoxLayout();actions.setSpacing(9)
        share=QPushButton('✧   Share Result');share.setObjectName('LSOResultsPrimary')
        share.clicked.connect(self.host._share_results)
        done=QPushButton('Done');done.setObjectName('LSOResultsSecondary')
        done.clicked.connect(lambda:self.host._go('Player Card'))
        actions.addWidget(share,1);actions.addWidget(done,1)
        lay.addLayout(actions)
        return f


def build_results_page(host, catalog, result):
    """Called only by the existing MainWindow._results_page()."""
    content=QWidget()
    content.setStyleSheet('QWidget#LSOResultsContainer {background:transparent;}')
    content.setObjectName('LSOResultsContainer')
    lay=QVBoxLayout(content);lay.setContentsMargins(2,2,2,2);lay.setSpacing(0)
    scene=ResultsScene(host,catalog,result)
    lay.addWidget(scene,1)
    host.results_share_target=scene
    return content
