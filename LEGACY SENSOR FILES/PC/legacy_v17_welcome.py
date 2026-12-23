# -*- coding: utf-8 -*-
"""Legacy Sensor v1.7.0 Beta / independent Qt welcome + Firebase Auth gateway.

This module is intentionally detached from the game's MediaPipe/Kinect code.
It never reads browser cookies, saves passwords, or writes auth tokens to disk.
The existing offline mode is always available.
"""
import json
import os
import threading
import urllib.error
import urllib.request

from PySide6.QtCore import Qt, Signal, QObject, QEvent, QPoint, QTimer
from PySide6.QtGui import QColor, QPainter, QLinearGradient, QBrush, QPixmap, QFont
from PySide6.QtWidgets import (
    QWidget, QFrame, QLabel, QPushButton, QLineEdit,
    QVBoxLayout, QHBoxLayout, QStackedWidget, QSizePolicy, QGraphicsDropShadowEffect,
)

# The Firebase Web API key identifies a Firebase project; it is NOT a secret.
# Reuses the key already shipped by the Legacy Sensor GitHub Pages client.
FIREBASE_WEB_KEY = os.getenv(
    "LEGACY_FIREBASE_API_KEY", "AIzaSyAE67NrHZnEW8Y-yZkOSB8LEr1Wh2VEB2s"
)
_AUTH_URL = "https://identitytoolkit.googleapis.com/v1/accounts:"


def _auth_request(action, payload):
    url = _AUTH_URL + action + "?key=" + FIREBASE_WEB_KEY
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=18) as response:
            return json.loads(response.read(256 * 1024).decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            err = json.loads(exc.read(8192).decode("utf-8"))
            code = str(err.get("error", {}).get("message", "AUTH_ERROR"))
        except Exception:
            code = "AUTH_ERROR"
        friendly = {
            "EMAIL_EXISTS": "This email already has a Legacy Account. Try Login.",
            "INVALID_EMAIL": "Please enter a valid email address.",
            "WEAK_PASSWORD": "Choose a stronger password (at least 6 characters).",
            "INVALID_LOGIN_CREDENTIALS": "Incorrect email or password.",
            "EMAIL_NOT_FOUND": "Incorrect email or password.",
            "INVALID_PASSWORD": "Incorrect email or password.",
            "TOO_MANY_ATTEMPTS_TRY_LATER": "Too many attempts. Try again later.",
            "USER_DISABLED": "This account is disabled.",
        }
        message = friendly.get(code.split(" : ", 1)[0], "Firebase rejected this request. Please try again.")
        raise ValueError(message) from None
    except urllib.error.URLError as exc:
        raise ConnectionError("Unable to reach Firebase. Check your internet connection or continue offline.") from None


class _AuthSignals(QObject):
    completed = Signal(object)
    failed = Signal(str)


class _WelcomeBackground(QWidget):
    def __init__(self, parent=None, picture=None):
        super().__init__(parent)
        self.pm = QPixmap(picture) if picture and os.path.isfile(picture) else QPixmap()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        gr = QLinearGradient(0, 0, self.width(), max(1, self.height()))
        gr.setColorAt(0.0, QColor("#4A154E"))
        gr.setColorAt(.50, QColor("#1A0D2E"))
        gr.setColorAt(1.0, QColor("#2D245D"))
        p.fillRect(self.rect(), QBrush(gr))
        if not self.pm.isNull():
            img = self.pm.scaled(self.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            p.setOpacity(.46)
            p.drawPixmap((self.width()-img.width())//2, (self.height()-img.height())//2, img)
            p.setOpacity(1.0)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(243, 82, 181, 24))
        p.drawEllipse(-self.width() // 3, -self.height() // 2, self.width(), self.height())
        p.setBrush(QColor(114, 86, 236, 24))
        p.drawEllipse(self.width() // 2, self.height() // 3, self.width() // 2, self.height())
        p.end()


class LegacyWelcomeOverlay(_WelcomeBackground):
    """Frameless *child* overlay on the existing Qt app window; not a second app.

    `accepted` carries only an in-memory display name/email (or None for offline).
    """
    accepted = Signal(object)

    def __init__(self, host_window, resolve_asset, cfg):
        self.host_window = host_window
        self.resolve_asset = resolve_asset
        self.cfg = cfg
        season = None
        try:
            import seasonal_theme
            season = seasonal_theme.active_season(cfg)
        except Exception:
            pass
        bg = None
        if season:
            bg = resolve_asset(os.path.join("assets", "seasonal", season, "background.jpg"))
        super().__init__(host_window.centralWidget(), picture=bg)
        self.setObjectName("LegacyWelcomeV17")
        self.setFocusPolicy(Qt.StrongFocus)
        self._active_request = False
        self._disposed = False
        self._id_token = None
        self._pending_email = None
        self._account_name = None
        self._bridge = _AuthSignals(self)
        self._bridge.completed.connect(self._on_success)
        self._bridge.failed.connect(self._on_error)
        self.host_window.centralWidget().installEventFilter(self)
        self.setStyleSheet('''
            QWidget#LegacyWelcomeV17 { color:white; }
            QFrame#WelcomePanel { background:rgba(27,13,47,242);
                border:1px solid rgba(249,162,228,110); border-radius:28px; }
            QFrame#WelcomeLeft { background:qlineargradient(x1:0,y1:0,x2:1,y2:1,
                stop:0 rgba(117,27,117,230),stop:.52 rgba(73,26,112,228),stop:1 rgba(55,43,136,210));
                border:1px solid rgba(255,186,230,100); border-radius:24px; }
            QFrame#WelcomeRight { background:transparent; border:none; }
            QLabel { color:#FFFFFF; background:transparent; border:none; }
            QLabel#Overline { color:#FCA8DB; font-size:11px; font-weight:900; }
            QLabel#HeroWhite { color:#FFFFFF; font-size:40px; font-weight:900; }
            QLabel#HeroPink { color:#FF70BC; font-size:40px; font-weight:900; }
            QLabel#Heading { color:#FFFFFF; font-size:25px; font-weight:900; }
            QLabel#MutedCopy { color:#D9C9E7; font-size:13px; }
            QLabel#FieldLabel { color:#F5E6FF; font-size:12px; font-weight:800; }
            QLabel#Status { color:#FFB5D7; font-size:12px; }
            QLineEdit { background:rgba(241,233,255,32); color:white;
                border:1px solid rgba(239,195,253,115); border-radius:12px;
                padding:12px 15px; font-size:14px; min-height:22px; }
            QLineEdit:focus { border:2px solid #F96FC2; }
            QPushButton { min-height:40px; border-radius:13px;
                padding:6px 16px; font-weight:900; font-size:13px; }
            QPushButton#Primary { background:qlineargradient(x1:0,y1:0,x2:1,y2:0,
                stop:0 #F55CAD,stop:1 #B84FE6); color:white; border:none; }
            QPushButton#Primary:hover { background:#E958D0; }
            QPushButton#Secondary { background:rgba(252,240,255,32); color:white;
                border:1px solid rgba(254,198,243,112); }
            QPushButton#Secondary:hover { background:rgba(252,240,255,70); }
            QPushButton#Quiet { color:#F8BBE9; background:transparent; border:none; }
            QPushButton:disabled { background:#635372; color:#D5C3DB; }
        ''')
        self._build_ui(season)

    def _build_ui(self, season):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(34, 28, 34, 28)
        outer.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.panel = QFrame()
        self.panel.setObjectName("WelcomePanel")
        self.panel.setMaximumWidth(980)
        self.panel.setMinimumHeight(575)
        glow = QGraphicsDropShadowEffect(self.panel)
        glow.setBlurRadius(50)
        glow.setOffset(0, 12)
        glow.setColor(QColor(11, 3, 29, 150))
        self.panel.setGraphicsEffect(glow)
        panel_l = QHBoxLayout(self.panel)
        panel_l.setContentsMargins(17, 17, 17, 17)
        panel_l.setSpacing(23)

        left = QFrame()
        left.setObjectName("WelcomeLeft")
        left.setMinimumWidth(350)
        left.setMaximumWidth(420)
        lc = QVBoxLayout(left)
        lc.setContentsMargins(26, 23, 26, 24)
        lc.setSpacing(12)
        logo = QLabel()
        logo.setFixedHeight(116)
        logo.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        pix = QPixmap(self.resolve_asset(os.path.join("assets", "watermark", "watermark.png")))
        if not pix.isNull():
            logo.setPixmap(pix.scaled(145, 107, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        lc.addWidget(logo)
        brand = QLabel("✦  LEGACY SENSOR  /  v1.7.0 BETA")
        brand.setObjectName("Overline")
        lc.addWidget(brand)
        lc.addSpacing(24)
        a = QLabel("YOUR DANCE.")
        a.setObjectName("HeroWhite")
        b = QLabel("YOUR LEGACY.")
        b.setObjectName("HeroPink")
        lc.addWidget(a)
        lc.addWidget(b)
        line = QLabel("Create your dancer identity and keep it with you.")
        line.setObjectName("MutedCopy")
        line.setWordWrap(True)
        lc.addWidget(line)
        lc.addStretch(1)
        tag = "🎃 HALLOWEEN EDITION" if season == "halloween" else ("❄ CHRISTMAS EDITION" if season == "christmas" else "✦  YOUR DANCE SPACE")
        season_label = QLabel(tag)
        season_label.setObjectName("Overline")
        lc.addWidget(season_label)
        note = QLabel("Your existing offline tracking, game bridge and Party Master are preserved.")
        note.setObjectName("MutedCopy")
        note.setWordWrap(True)
        lc.addWidget(note)
        panel_l.addWidget(left, 0)

        right = QFrame()
        right.setObjectName("WelcomeRight")
        rc = QVBoxLayout(right)
        rc.setContentsMargins(12, 17, 14, 16)
        rc.setSpacing(10)
        self.heading = QLabel("Welcome back ✦")
        self.heading.setObjectName("Heading")
        rc.addWidget(self.heading)
        self.explain = QLabel("Sign in to your verified Legacy Account or create a new one.")
        self.explain.setObjectName("MutedCopy")
        self.explain.setWordWrap(True)
        rc.addWidget(self.explain)
        rc.addSpacing(12)
        self.fields = QStackedWidget()
        self.login_page, self.login_email, self.login_password = self._make_fields("login")
        self.register_page, self.register_email, self.register_password = self._make_fields("register")
        self.verify_page = self._make_verify_page()
        self.fields.addWidget(self.login_page)
        self.fields.addWidget(self.register_page)
        self.fields.addWidget(self.verify_page)
        rc.addWidget(self.fields)
        self.status = QLabel("")
        self.status.setObjectName("Status")
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(43)
        rc.addWidget(self.status)
        offline = QPushButton("Continue offline  →")
        offline.setObjectName("Secondary")
        offline.clicked.connect(self._continue_offline)
        rc.addWidget(offline)
        footer = QLabel("Online is optional. Your camera and local modes still work without an account.")
        footer.setWordWrap(True)
        footer.setObjectName("MutedCopy")
        footer.setAlignment(Qt.AlignCenter)
        rc.addWidget(footer)
        panel_l.addWidget(right, 1)
        row.addWidget(self.panel)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(1)
        self.login_email.setFocus()

    def _label(self, text):
        label = QLabel(text)
        label.setObjectName("FieldLabel")
        return label

    def _make_fields(self, mode):
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(9)
        if mode == "register":
            col.addWidget(self._label("Dancer nickname"))
            self.nickname = QLineEdit()
            self.nickname.setPlaceholderText("Your dancer name")
            self.nickname.setMaxLength(32)
            col.addWidget(self.nickname)
        email = QLineEdit()
        email.setPlaceholderText("you@example.com")
        password = QLineEdit()
        password.setEchoMode(QLineEdit.Password)
        password.setPlaceholderText("At least 6 characters")
        col.addWidget(self._label("Email address"))
        col.addWidget(email)
        col.addWidget(self._label("Password"))
        col.addWidget(password)
        col.addSpacing(11)
        if mode == "login":
            self.submit_login = QPushButton("Login to Legacy Sensor  →")
            self.submit_login.setObjectName("Primary")
            self.submit_login.clicked.connect(self._do_login)
            col.addWidget(self.submit_login)
            swap = QPushButton("Create a Legacy Account")
            swap.setObjectName("Quiet")
            swap.clicked.connect(lambda: self._show_page("register"))
        else:
            self.submit_register = QPushButton("Register & send verification email  →")
            self.submit_register.setObjectName("Primary")
            self.submit_register.clicked.connect(self._do_register)
            col.addWidget(self.submit_register)
            swap = QPushButton("I already have an account")
            swap.setObjectName("Quiet")
            swap.clicked.connect(lambda: self._show_page("login"))
        col.addWidget(swap)
        col.addStretch(1)
        password.returnPressed.connect(self._do_login if mode == "login" else self._do_register)
        return page, email, password

    def _make_verify_page(self):
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 12, 0, 0)
        col.setSpacing(13)
        self.verify_copy = QLabel("A Firebase verification link was sent to your email.\nOpen it and confirm your address.")
        self.verify_copy.setObjectName("MutedCopy")
        self.verify_copy.setWordWrap(True)
        col.addWidget(self.verify_copy)
        check = QPushButton("I've verified my email  ✓")
        check.setObjectName("Primary")
        check.clicked.connect(self._do_check)
        col.addWidget(check)
        resend = QPushButton("Resend verification email")
        resend.setObjectName("Secondary")
        resend.clicked.connect(self._do_resend)
        col.addWidget(resend)
        back = QPushButton("Back to Login")
        back.setObjectName("Quiet")
        back.clicked.connect(lambda: self._show_page("login"))
        col.addWidget(back)
        col.addStretch(1)
        return page

    def _show_page(self, name):
        i = {"login": 0, "register": 1, "verify": 2}[name]
        self.fields.setCurrentIndex(i)
        self.status.setText("")
        self.heading.setText({"login": "Welcome back ✦", "register": "Create your Legacy Account", "verify": "Check your email ✉"}[name])
        self.explain.setText({"login": "Sign in to continue your dance journey.", "register": "One account across the Legacy Sensor experience.", "verify": "Complete verification to continue online."}[name])

    def _request(self, mode, **data):
        if self._active_request:
            return
        self._active_request = True
        self.submit_login.setEnabled(False)
        self.submit_register.setEnabled(False)
        self.status.setText("Connecting securely to Firebase...")

        def task():
            try:
                if mode == "login":
                    reply = _auth_request("signInWithPassword", {
                        "email": data["email"], "password": data["password"],
                        "returnSecureToken": True,
                    })
                    lookup = _auth_request("lookup", {"idToken": reply["idToken"]})
                    person = (lookup.get("users") or [{}])[0]
                    result = {"kind": "login", "token": reply["idToken"], "verified": bool(person.get("emailVerified")),
                              "email": reply.get("email", data["email"]),
                              "displayName": person.get("displayName") or ""}
                elif mode == "register":
                    reply = _auth_request("signUp", {
                        "email": data["email"], "password": data["password"],
                        "returnSecureToken": True,
                    })
                    token = reply["idToken"]
                    nickname = data.get("nickname", "").strip()
                    if nickname:
                        updated = _auth_request("update", {"idToken": token, "displayName": nickname, "returnSecureToken": True})
                        token = updated.get("idToken", token)
                    _auth_request("sendOobCode", {"requestType": "VERIFY_EMAIL", "idToken": token})
                    result = {"kind": "register", "token": token, "verified": False,
                              "email": data["email"], "displayName": nickname}
                elif mode == "check":
                    lookup = _auth_request("lookup", {"idToken": self._id_token})
                    person = (lookup.get("users") or [{}])[0]
                    result = {"kind": "check", "verified": bool(person.get("emailVerified")),
                              "email": person.get("email", self._pending_email or ""),
                              "displayName": person.get("displayName") or self._account_name or ""}
                elif mode == "resend":
                    _auth_request("sendOobCode", {"requestType": "VERIFY_EMAIL", "idToken": self._id_token})
                    result = {"kind": "resend"}
                else:
                    raise ValueError("Unknown authentication operation")
                self._bridge.completed.emit(result)
            except (ValueError, ConnectionError, KeyError) as exc:
                self._bridge.failed.emit(str(exc) if not isinstance(exc, KeyError) else "Unexpected Firebase response.")
            except Exception:
                self._bridge.failed.emit("Unable to finish sign-in. Check your connection and try again.")

        threading.Thread(target=task, name="legacy-auth", daemon=True).start()

    def _do_login(self):
        email = self.login_email.text().strip()
        pw = self.login_password.text()
        if "@" not in email or not pw:
            self.status.setText("Enter your email and password first.")
            return
        self._request("login", email=email, password=pw)

    def _do_register(self):
        email = self.register_email.text().strip()
        pw = self.register_password.text()
        nick = self.nickname.text().strip()
        if "@" not in email or len(pw) < 6 or len(nick) < 2:
            self.status.setText("Enter a nickname (2+ chars), valid email, and password (6+ chars).")
            return
        self._request("register", email=email, password=pw, nickname=nick)

    def _do_check(self):
        if self._id_token:
            self._request("check")
        else:
            self._show_page("login")

    def _do_resend(self):
        if self._id_token:
            self._request("resend")
        else:
            self._show_page("login")

    def _on_success(self, data):
        if self._disposed:
            return
        self._active_request = False
        self.submit_login.setEnabled(True)
        self.submit_register.setEnabled(True)
        kind = data.get("kind")
        if kind in ("login", "register"):
            self._id_token = data.get("token")
            self._pending_email = data.get("email")
            self._account_name = data.get("displayName")
        if kind in ("login", "check") and data.get("verified"):
            self.status.setText("✓ Verified account. Loading your Legacy intro...")
            info = {"email": data.get("email"), "displayName": data.get("displayName")}
            # No token or password handed to tracking/game code.
            self._id_token = None
            self.login_password.clear()
            self.register_password.clear()
            QTimer.singleShot(100, lambda: self.accepted.emit(info))
        elif kind in ("login", "register", "check"):
            self._show_page("verify")
            self.verify_copy.setText("Check " + str(self._pending_email or "your inbox") +
                " for your Firebase verification link. Confirm it, then click I've verified my email.")
            if kind == "check":
                self.status.setText("Not verified yet. Confirm the link in your email, then retry.")
            elif kind == "register":
                self.status.setText("Verification email sent. Check your inbox or spam folder.")
        elif kind == "resend":
            self.status.setText("Verification email sent again. Check your inbox.")

    def _on_error(self, text):
        if self._disposed:
            return
        self._active_request = False
        self.submit_login.setEnabled(True)
        self.submit_register.setEnabled(True)
        self.status.setText(text)

    def _continue_offline(self):
        # In-flight requests may finish later; ignore their results after offline selection.
        self._disposed = True
        try:
            self._bridge.completed.disconnect(self._on_success)
            self._bridge.failed.disconnect(self._on_error)
        except (RuntimeError, TypeError):
            pass
        self._id_token = None
        self.login_password.clear()
        self.register_password.clear()
        self.accepted.emit(None)

    def start(self):
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self.setFocus()

    def eventFilter(self, obj, event):
        if obj is self.parentWidget() and event.type() in (QEvent.Resize, QEvent.Show):
            QTimer.singleShot(0, self._sync)
        return False

    def _sync(self):
        if self.parentWidget() is not None and self.isVisible():
            self.setGeometry(self.parentWidget().rect())
            self.raise_()

    def closeEvent(self, event):
        try:
            self.parentWidget().removeEventFilter(self)
        except Exception:
            pass
        super().closeEvent(event)
