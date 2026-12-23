"""Legacy Sensor v1.7.0: app-only custom cursor from the saved dancer avatar.

Uses the *approved* transparent frame; never modifies the artwork or profile.
The source artwork remains in the existing local NOWE ASSESTY.zip.
Qt-only: no WebEngine, internet, Pillow or tracking dependencies.
"""
from __future__ import annotations

import os
import sys
import zipfile
from pathlib import Path

from PySide6.QtCore import QObject, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parent
FRAME = ROOT / "assets" / "ui" / "cursor" / "legacy_cursor_approved.png"


def _asset_archive():
    """The 385MB artwork ZIP remains external, not bundled into the EXE."""
    roots = [Path(sys.executable).resolve().parent, ROOT, Path.cwd()]
    for root in roots:
        for item in (root / "NOWE ASSESTY.zip", root / "assets" / "NOWE ASSESTY.zip"):
            if item.is_file():
                return item
    return None


def _portrait_pixmap(profile, profile_assets):
    look = profile.get("v17_preview_cosmetics", {})
    if not isinstance(look, dict):
        look = {}
    selected = str(look.get("Avatars") or "")
    archive = _asset_archive()
    if selected and archive:
        candidates = [
            selected.replace("_DancerCard.png", "_Square.png"),
            selected.replace("_DancerCard.png", "_Portrait.png"),
            selected,
        ]
        # Never allow a ZIP member to escape its logical asset namespace.
        try:
            with zipfile.ZipFile(archive) as z:
                for path in dict.fromkeys(candidates):
                    if not path.startswith("avatary/") or ".." in Path(path).parts:
                        continue
                    try:
                        meta = z.getinfo(path)
                        if meta.file_size > 12 * 1024 * 1024:
                            continue
                        pm = QPixmap()
                        if pm.loadFromData(z.read(meta), "PNG") and not pm.isNull():
                            return pm
                    except (KeyError, OSError):
                        continue
        except (zipfile.BadZipFile, OSError) as exc:
            print("[Legacy Cursor] Optional avatar archive unavailable:", exc)

    # Original player profile avatars (also handle the case where the big ZIP is absent).
    try:
        files = profile_assets("avatars", profile)
        if files:
            index = max(0, min(int(profile.get("selected_avatar", 0) or 0), len(files)-1))
            pm = QPixmap(str(files[index]))
            if not pm.isNull():
                return pm
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return QPixmap()


def _compose_cursor(profile, profile_assets, size):
    frame = QPixmap(str(FRAME))
    if frame.isNull():
        return None
    canvas = QPixmap(512, 512)
    canvas.fill(Qt.transparent)
    p = QPainter(canvas)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    # Keep the approved silhouette exactly. Fill only its transparent circular center.
    inner = QRectF(110, 116, 280, 283)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#FFFFFF"))
    p.drawEllipse(inner)
    portrait = _portrait_pixmap(profile, profile_assets)
    if not portrait.isNull():
        p.save()
        clip = QPainterPath()
        clip.addEllipse(inner.adjusted(8, 8, -8, -8))
        p.setClipPath(clip)
        # For the game's 512-square source: show head/upper body, not tiny full pose.
        # The portrait crop is an approximation; unusual character poses may differ.
        sw, sh = portrait.width(), portrait.height()
        src = QRectF(sw * .16, sh * .015, sw * .68, sh * .54)
        if sw < 200 and sh > sw:  # Some Portrait textures use 192x256.
            src = QRectF(sw * .08, sh * .025, sw * .84, sh * .55)
        p.drawPixmap(inner, portrait, src)
        p.restore()
    p.drawPixmap(0, 0, frame)
    p.end()
    return QCursor(canvas.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation), 2, 2)


class LegacyCursorController(QObject):
    def __init__(self, host, load_profile, profile_assets):
        super().__init__(host)
        self.host = host
        self.load_profile = load_profile
        self.profile_assets = profile_assets
        self._key = None
        self._active = False
        self._cursor = None
        self.timer = QTimer(self)
        self.timer.setInterval(1300)
        self.timer.timeout.connect(self.refresh)
        self.refresh()
        self.timer.start()

    def refresh(self):
        if not FRAME.exists():
            return
        try:
            profile = self.load_profile()
            look = profile.get("v17_preview_cosmetics", {})
            selected = look.get("Avatars", "") if isinstance(look, dict) else ""
            legacy_id = profile.get("selected_avatar", 0)
            size = max(40, min(80, int(self.host.cfg.get("legacy_cursor_size", 58))))
            archive = _asset_archive()
            key = (selected, legacy_id, size, str(archive), archive.stat().st_mtime_ns if archive else None)
            if key == self._key:
                return
            cursor = _compose_cursor(profile, self.profile_assets, size)
            if cursor is None:
                return
            app = QApplication.instance()
            if app is None:
                return
            if self._active:
                app.changeOverrideCursor(cursor)
            else:
                app.setOverrideCursor(cursor)
                self._active = True
            self._cursor = cursor
            self._key = key
        except Exception as exc:
            print("[Legacy Cursor] Keeping the previous pointer:", exc)

    def shutdown(self):
        self.timer.stop()
        if self._active:
            try:
                app = QApplication.instance()
                if app is not None:
                    app.restoreOverrideCursor()
            except Exception:
                pass
            self._active = False


def _install_nav_palette(host, draw_nav_icon):
    """Color current navigation icons without requiring identical source literals.

    Skip guide-locked controls (which must show a lock instead of their normal icon).
    Run on real Qt UI changes only, never in the camera/video loop.
    """
    if draw_nav_icon is None or getattr(host, "_legacy_nav_palette_installed", False):
        return
    host._legacy_nav_palette_installed = True

    def recolor():
        try:
            for button in getattr(host, "nav", {}).values():
                if bool(button.property("guideLocked")):
                    continue
                kind = button.property("navKind")
                if not kind:
                    continue
                selected = bool(button.property("active"))
                button.setIcon(draw_nav_icon(kind, "#FFFFFF" if selected else "#EBDEFF"))
        except (AttributeError, RuntimeError, TypeError) as exc:
            print("[Legacy Cursor] Sidebar palette skipped:", exc)

    def schedule_recolor(*unused):
        QTimer.singleShot(0, recolor)

    for button in getattr(host, "nav", {}).values():
        button.clicked.connect(schedule_recolor)
    stack = getattr(host, "stack", None)
    if stack is not None:
        stack.currentChanged.connect(schedule_recolor)
    schedule_recolor()


def install_cursor(host, load_profile, profile_assets, draw_nav_icon=None):
    _install_nav_palette(host, draw_nav_icon)
    if getattr(host, "_legacy_cursor_controller", None):
        return
    host._legacy_cursor_controller = LegacyCursorController(host, load_profile, profile_assets)


def stop_cursor(host):
    controller = getattr(host, "_legacy_cursor_controller", None)
    if controller is not None:
        controller.shutdown()


def set_launcher_confetti(host, enabled, save_config, save_user_settings):
    """One launcher-only toggle; tracking's own frame processing is untouched."""
    enabled = bool(enabled)
    host.cfg["confetti_background"] = enabled
    root = host.centralWidget()
    if root is not None and hasattr(root, "set_confetti"):
        root.set_confetti(enabled)
    save_config(host.cfg)
    save_user_settings(host.cfg)
