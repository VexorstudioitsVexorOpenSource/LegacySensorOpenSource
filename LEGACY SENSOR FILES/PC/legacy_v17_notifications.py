"""Patch T | Rich Legacy Sensor toast visuals. Presentation only.

The main application still owns notifications, reward eligibility, persisted
IDs, queue ordering, slide-out animation and playing its usual unlock sounds.
"""
from __future__ import annotations

from pathlib import Path
import os

from PySide6.QtCore import Qt, QRect, QRectF, QTimer, QEasingCurve, QPropertyAnimation
from PySide6.QtGui import QColor, QPainter, QPainterPath, QBrush, QPen, QLinearGradient, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QLabel, QSizePolicy, QWidget

ROOT = Path(__file__).resolve().parent
ART = ROOT / "assets" / "ui" / "notifications"

COLORS = {
    "guide": ("#C87FFF", "#FBB9EB", "#A363FF"),
    "locked": ("#FF9B74", "#FFCCAD", "#EA5B9E"),
    "unlock": ("#54E8D9", "#FAAFED", "#83A6FF"),
}


def _pixmap(path):
    try:
        return QPixmap(str(path)) if path and os.path.isfile(str(path)) else QPixmap()
    except Exception:
        return QPixmap()


class NeonToast(QFrame):
    """Paints a rounded gradient rather than a low-resolution stretched PNG."""

    def __init__(self, parent, tint="unlock"):
        super().__init__(parent)
        self.tint = tint
        self.setObjectName("LegacyNeonToast")
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setStyleSheet('QFrame#LegacyNeonToast { background:transparent; border:none; } '
                           'QFrame#LegacyNeonToast QLabel { background:transparent; border:none; }')

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        r = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        path = QPainterPath()
        path.addRoundedRect(r, 21, 21)
        shade = QLinearGradient(r.topLeft(), r.bottomRight())
        shade.setColorAt(0, QColor("#181044"))
        shade.setColorAt(.45, QColor("#31146B"))
        shade.setColorAt(1, QColor("#432084"))
        painter.fillPath(path, QBrush(shade))
        painter.save()
        painter.setClipPath(path)
        # Reference art remains a semi-transparent accent, not a text background.
        bubble = _pixmap(ART / "notification_bubble.png")
        if not bubble.isNull():
            painter.setOpacity(.34)
            painter.drawPixmap(QRectF(0, 8, 150, self.height()-12), bubble, QRectF(bubble.rect()))
        painter.setOpacity(.18)
        accent = QLinearGradient(0, 0, self.width(), 0)
        accent.setColorAt(0, QColor(COLORS[self.tint][0]))
        accent.setColorAt(.6, QColor(255, 255, 255, 0))
        painter.fillRect(QRectF(0, self.height()-8, self.width(), 7), QBrush(accent))
        painter.restore()
        painter.setPen(QPen(QColor(COLORS[self.tint][1]), 1.6))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(path)
        painter.end()


def _image_label(source, size, transparent=True):
    label=QLabel()
    label.setFixedSize(size[0], size[1])
    label.setAlignment(Qt.AlignCenter)
    pix=_pixmap(source)
    if not pix.isNull():
        label.setPixmap(pix.scaled(size[0], size[1], Qt.KeepAspectRatio, Qt.SmoothTransformation))
    if transparent:
        label.setStyleSheet("background:transparent;border:0;")
    return label


def _find_reward(reward_type, reward_index, reward_path, asset_files):
    if reward_path and os.path.isfile(str(reward_path)):
        return str(reward_path)
    if reward_type in ("avatar", "background"):
        files = asset_files("avatars" if reward_type=="avatar" else "backgrounds")
        if files:
            return files[min(max(reward_index,0), len(files)-1)]
    return ""


def show_modern_notification(host, asset_files, guide_complete_sound,
                             locked_sound, unlock_sound):
    """Return True if a toast was displayed; False leaves the old UI as fallback."""
    if getattr(host, "_notification_widget", None) is not None or not host._notification_queue:
        return False
    item = host._notification_queue[0]  # Keep queue untouched until UI is ready.
    reward_type = str(item.get("reward_type", "avatar")).lower()
    reward_index = int(item.get("reward_index", 0) or 0)
    sound = str(item.get("sound", "normal"))
    kind = "locked" if sound == "locked" else "guide" if reward_type == "coach" else "unlock"
    prize = _find_reward(reward_type, reward_index, item.get("reward_path"), asset_files)
    parent = host.centralWidget()
    if parent is None or parent.width() < 520:
        return False

    panel = NeonToast(parent, kind)
    panel.setFixedSize(492, 144)
    layout = QHBoxLayout(panel)
    layout.setContentsMargins(14, 11, 15, 10)
    layout.setSpacing(12)

    coach_art = ("coach_rise.png" if kind == "locked" else
                 "coach_party.png" if sound == "guide_complete" else
                 "coach_explore.png")
    coach = _image_label(ART / coach_art, (95, 118))
    layout.addWidget(coach)

    copy = QVBoxLayout()
    copy.setContentsMargins(0, 3, 0, 1)
    copy.setSpacing(5)

    top_text = ("✦  LEGACY SENSOR GUIDE" if kind == "guide" else
                "✦  COMPLETE THIS CHALLENGE" if kind == "locked" else
                "✦  NEW REWARD UNLOCKED")
    sub = QLabel(top_text)
    sub.setStyleSheet(f"color:{COLORS[kind][0]};font-size:11px;font-weight:900;"
                      "font-family:'Segoe UI Semibold','Segoe UI';")
    copy.addWidget(sub)

    if reward_type == "coach":
        heading = str(item.get("title", "LEGACY SENSOR"))
        message = str(item.get("message", "Let's dance!"))
    else:
        heading = {"avatar":"NEW AVATAR!", "background":"NEW BACKGROUND!",
                   "title":"NEW TITLE!"}.get(reward_type, "CHALLENGE COMPLETE!")
        message = (str(item.get("reward_name", "")) if reward_type=="title" else
                   "Your new reward is ready in your Collection Book.")

    title = QLabel(heading)
    title.setWordWrap(True)
    title.setStyleSheet("font-family:'Bahnschrift','Segoe UI Semibold','Segoe UI';"
                        "color:white;font-size:17px;font-weight:900;")
    copy.addWidget(title)
    body = QLabel(message)
    body.setWordWrap(True)
    body.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
    body.setStyleSheet("font-family:'Segoe UI','Arial';color:#F0DFFC;font-size:12px;font-weight:650;")
    copy.addWidget(body)
    layout.addLayout(copy, 1)

    if reward_type in ("avatar", "background") and prize and kind=="unlock":
        wrap = QFrame()
        wrap.setObjectName("ToastReward")
        wrap.setStyleSheet("QFrame#ToastReward {background:rgba(254,246,255,240);"
                           "border:2px solid #FAB9F8;border-radius:14px;}")
        wrap.setFixedSize(76, 94)
        inner=QVBoxLayout(wrap)
        inner.setContentsMargins(4,4,4,4)
        icon=_image_label(prize,(64,82))
        inner.addWidget(icon)
        layout.addWidget(wrap,0,Qt.AlignVCenter)

    # No signal/asset/profile mutation before panel was built successfully.
    host._notification_queue.popleft()
    host._notification_widget=panel
    end_x = max(14, parent.width()-panel.width()-18)
    y = min(max(94, 94), max(16, parent.height()-panel.height()-12))
    start_x=parent.width()+12
    panel.setGeometry(start_x,y,panel.width(),panel.height())
    panel.show()
    panel.raise_()
    # Preserve original guide/unlock sounds. These are NOT Player Card FX audio.
    try:
        if sound=="guide_complete": guide_complete_sound()
        elif sound=="locked": locked_sound()
        else: unlock_sound()
    except Exception as error:
        print("[Legacy Patch T] Optional notification sound:",error)
    anim=QPropertyAnimation(panel,b"geometry",host)
    anim.setDuration(480)
    anim.setStartValue(QRect(start_x,y,panel.width(),panel.height()))
    anim.setEndValue(QRect(end_x,y,panel.width(),panel.height()))
    anim.setEasingCurve(QEasingCurve.OutCubic)
    host._notification_anim=anim
    anim.start()
    QTimer.singleShot(5400,host._hide_notification)
    return True

# LEGACY PATCH V / MODERN NOTICE RENDERER
# Existing Patch T renderer is intentionally retained as a fallback.
try:
    from legacy_v17_notifications_plus import show_modern_notification
except ImportError as _patch_v_notice_error:
    print('[Legacy Patch V] Falling back to Patch T notice:', _patch_v_notice_error)
