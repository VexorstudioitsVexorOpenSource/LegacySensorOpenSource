# Legacy Sensor - Party Master window (PySide6).
# Kept in its own file and imported lazily by the main app, so a problem in here can
# never stop Legacy Sensor from starting. Needs phone_sensor_module.py (step 2 version).
import io
import os
import re
from urllib.parse import urlparse, parse_qs

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap, QImage, QPainter, QPainterPath, QColor
from PySide6.QtWidgets import (
    QApplication, QFrame, QLabel, QPushButton, QVBoxLayout, QHBoxLayout,
    QStackedWidget, QScrollArea, QLineEdit, QWidget, QSizePolicy,
)

AVATAR_DIR = os.path.join("assets", "giftmachine", "rewards", "avatars")
RETURN_URL = "https%3A%2F%2Fitsvexor.github.io%2FLegacySensor%2F"

TAILSCALE_STEPS = (
    "HOW TO PLAY WITH FRIENDS ONLINE (Tailscale, free)\n"
    "1. Install Tailscale on this PC and sign in: tailscale.com/download\n"
    "2. Your friends install Tailscale on their phones and sign in with their own account.\n"
    "3. Open login.tailscale.com/admin/machines, use the \u22ef menu next to this PC and share it "
    "with each friend (or invite them to your tailnet).\n"
    "4. Send them the link above, or let them scan the QR code. They accept the certificate "
    "warning, enter the party code if asked, and appear in a slot.\n"
    "5. When everyone is in, click Start Phone Sensor.\n"
    "Phones on the same Wi-Fi as this PC can use the \u201cSame Wi-Fi\u201d link instead."
)

STYLE = """
QFrame#PartyDialog { background:rgba(250,248,252,247); border:1px solid rgba(255,255,255,225); border-radius:22px; }
QLabel#PartyTitle { color:#26212B; font-size:24px; font-weight:900; }
QLabel#PartyBeta { color:#D92984; font-size:11px; font-weight:900; letter-spacing:1px; }
QLabel#PartyCopy { color:#625B68; font-size:12px; }
QLabel#PartySmall { color:#7A7280; font-size:11px; }
QLabel#PartyError { color:#C0392B; font-size:12px; font-weight:700; }
QFrame#PartyCard { background:white; border:1px solid #E6E0EB; border-radius:16px; }
QLabel#PartyCardTitle { color:#2C2730; font-size:15px; font-weight:900; letter-spacing:1px; }
QLabel#PartyCode { color:#D92984; font-size:34px; font-weight:900; letter-spacing:6px; }
QFrame#PartyRow { background:#F5F2F8; border-radius:12px; }
QLabel#PartySlot { color:#8A8290; font-size:10px; font-weight:900; letter-spacing:1px; }
QLabel#PartyNick { color:#26212B; font-size:14px; font-weight:800; }
QLabel#PartySteps { color:#4E4754; font-size:11px; background:#F5F2F8; border-radius:10px; padding:10px; }
QPushButton#PartyPrimary { background:#FF4FA3; color:white; border:none; border-radius:11px; min-height:42px; font-size:14px; font-weight:900; padding:0 18px; }
QPushButton#PartyPrimary:disabled { background:#E7C3D5; }
QPushButton#PartySecondary { background:white; color:#5B5361; border:1px solid #DCD5E2; border-radius:11px; min-height:42px; font-size:14px; font-weight:800; padding:0 18px; }
QPushButton#PartySmallBtn { background:white; color:#5B5361; border:1px solid #DCD5E2; border-radius:8px; min-height:28px; font-size:12px; font-weight:800; padding:0 12px; }
QPushButton#PartyToggle { background:#F0ECF4; color:#5B5361; border:1px solid #DCD5E2; border-radius:8px; min-height:28px; font-size:12px; font-weight:800; padding:0 12px; }
QPushButton#PartyToggle:checked { background:#2B2730; color:white; border:1px solid #2B2730; }
QPushButton#PartyToggle:disabled { color:#B5AEBB; }
QLineEdit#PartyInput { background:#F5F2F8; border:1px solid #DCD5E2; border-radius:9px; min-height:34px; padding:0 10px; font-size:13px; color:#26212B; }
"""


# ----------------------------------------------------------------------------- pure helpers
def parse_join_input(host_text, code_text):
    """Return (host, code, error). Accepts a bare IP/hostname or a full join link."""
    host_text = (host_text or "").strip()
    code = (code_text or "").strip().upper()
    host = host_text
    if "://" in host_text:
        u = urlparse(host_text)
        q = parse_qs(u.query)
        host = (q.get("bridge") or [u.hostname or ""])[0]
        if not code:
            code = (q.get("party") or [""])[0].strip().upper()
    host = host.split(":")[0].strip("/ ")
    if not host:
        return None, code, "Enter the host's Tailscale IP (100.x.x.x) or paste the link."
    if not re.fullmatch(r"[A-Za-z0-9.\-]+", host):
        return None, code, "That address does not look valid."
    return host, code, None


def build_join_url(host, code, http_port=8766, ws_port=8765):
    url = (f"https://{host}:{http_port}/webapp.html?bridge={host}&bridgePort={ws_port}"
           f"&httpPort={http_port}&return={RETURN_URL}")
    if code:
        url += "&party=" + code
    return url


def qr_pixmap(url, size):
    """QR as QPixmap, or None if the 'qrcode' package is missing."""
    try:
        import qrcode
        qr = qrcode.QRCode(version=None, box_size=7, border=2)
        qr.add_data(url)
        qr.make(fit=True)
        img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        qi = QImage.fromData(buf.getvalue())
        return QPixmap.fromImage(qi).scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    except Exception as e:
        print("[PARTY] QR error:", e)
        return None


def round_pixmap(src, size):
    out = QPixmap(size, size)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath()
    path.addEllipse(0, 0, size, size)
    p.setClipPath(path)
    if src is not None and not src.isNull():
        s = src.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        p.drawPixmap((size - s.width()) // 2, (size - s.height()) // 2, s)
    else:
        p.fillRect(0, 0, size, size, QColor("#D9D3DF"))
        p.setPen(QColor("#8A8290"))
        f = p.font()
        f.setPixelSize(int(size * 0.5))
        f.setBold(True)
        p.setFont(f)
        p.drawText(0, 0, size, size, Qt.AlignCenter, "?")
    p.end()
    return out


def soft_wrap(text):
    """Display-only: lets QLabel break a long URL anywhere sensible (zero-width spaces).
    Never use the result for copying - keep the raw text for that."""
    return re.sub(r"([/?&=.,:%-])", "\\1\u200b", text or "")


def _copy(text, button):
    QApplication.clipboard().setText(text)
    old = button.text()
    button.setText("Copied!")
    QTimer.singleShot(1200, lambda: button.setText(old))


# ----------------------------------------------------------------------------- dialog
class PartyMasterDialog(QFrame):
    def __init__(self, parent, service, asset_path, on_start, on_close, size):
        super().__init__(parent)
        self.setObjectName("PartyDialog")
        self.setStyleSheet(STYLE)
        self.setFixedSize(*size)
        self.service = service
        self._asset = asset_path
        self._on_start = on_start
        self._on_close = on_close
        self._mode = "ts"
        self._roster_sig = None

        root = QVBoxLayout(self)
        root.setContentsMargins(26, 22, 26, 22)
        root.setSpacing(10)

        top = QHBoxLayout()
        title = QLabel("Party Master")
        title.setObjectName("PartyTitle")
        beta = QLabel("v1.7.0 BETA")
        beta.setObjectName("PartyBeta")
        top.addWidget(title)
        top.addStretch()
        top.addWidget(beta, 0, Qt.AlignTop)
        root.addLayout(top)

        copy = QLabel("Play on this PC and your local Wi-Fi: friends join with a code, or add dancing bots with one click.")
        copy.setObjectName("PartyCopy")
        copy.setWordWrap(True)
        root.addWidget(copy)

        cards = QHBoxLayout()
        cards.setSpacing(14)
        cards.addWidget(self._build_create_card(), 1)
        cards.addWidget(self._build_info_card(), 1)
        root.addLayout(cards, 1)

        row = QHBoxLayout()
        row.setSpacing(8)
        close = QPushButton("\u2715  Close")
        close.setObjectName("PartySecondary")
        close.clicked.connect(lambda: self._on_close())
        start = QPushButton("Start Phone Sensor")
        start.setObjectName("PartyPrimary")
        start.clicked.connect(lambda: self._on_start())
        row.addWidget(close, 1)
        row.addWidget(start, 1)
        root.addLayout(row)

        self._timer = QTimer(self)
        self._timer.setInterval(700)
        self._timer.timeout.connect(self._tick)

        if self.service is not None and getattr(self.service, "party_code", None):
            self._show_created()      # reopening the window while a party is running

    # -- show/hide: only poll while visible
    def showEvent(self, e):
        super().showEvent(e)
        self._timer.start()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._timer.stop()

    # ------------------------------------------------------------------ CREATE card
    def _card(self, title):
        card = QFrame()
        card.setObjectName("PartyCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)
        t = QLabel(title)
        t.setObjectName("PartyCardTitle")
        lay.addWidget(t)
        return card, lay

    def _build_create_card(self):
        card, lay = self._card("CREATE PARTY")
        self.create_stack = QStackedWidget()
        lay.addWidget(self.create_stack, 1)

        # page 0: intro
        p0 = QWidget()
        l0 = QVBoxLayout(p0)
        l0.setContentsMargins(0, 0, 0, 0)
        l0.setSpacing(8)
        txt = QLabel("Start a party on this PC. You get a code, a link and a QR code. "
                     "Phones on the same Wi-Fi join with it and each one gets its own slot.")
        txt.setObjectName("PartyCopy")
        txt.setWordWrap(True)
        l0.addWidget(txt)
        self.create_error = QLabel("")
        self.create_error.setObjectName("PartyError")
        self.create_error.setWordWrap(True)
        l0.addWidget(self.create_error)
        l0.addStretch()
        self.create_btn = QPushButton("Create party")
        self.create_btn.setObjectName("PartyPrimary")
        self.create_btn.clicked.connect(self._on_create)
        if self.service is None:
            self.create_btn.setEnabled(False)
            self.create_error.setText("Phone server unavailable. Rebuild with the v1.7.0 BETA package.")
        l0.addWidget(self.create_btn)
        self.create_stack.addWidget(p0)

        # page 1: created party (scrollable)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea{background:transparent;} QWidget#PartyScrollBody{background:transparent;}")
        body = QWidget()
        body.setObjectName("PartyScrollBody")
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, 6, 0)
        bl.setSpacing(8)

        cap = QLabel("PARTY CODE")
        cap.setObjectName("PartySlot")
        bl.addWidget(cap)
        self.code_label = QLabel("")
        self.code_label.setObjectName("PartyCode")
        self.code_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        bl.addWidget(self.code_label)

        toggles = QHBoxLayout()
        toggles.setSpacing(6)
        self.btn_ts = QPushButton("Friends (Tailscale)")
        self.btn_lan = QPushButton("Same Wi-Fi")
        for b, mode in ((self.btn_ts, "ts"), (self.btn_lan, "lan")):
            b.setObjectName("PartyToggle")
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, m=mode: self._set_mode(m))
            toggles.addWidget(b)
        toggles.addStretch()
        # v1.6.1: online (Tailscale) is disabled for now - the toggle row is not shown.

        self.ts_note = QLabel("")
        self.ts_note.setObjectName("PartyError")
        self.ts_note.setWordWrap(True)
        self.ts_note.setMinimumWidth(0)
        self.ts_note.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

        self.qr_label = QLabel()
        self.qr_label.setAlignment(Qt.AlignCenter)
        self.qr_label.setFixedHeight(214)
        bl.addWidget(self.qr_label)
        self.link_label = QLabel("")
        self.link_label.setObjectName("PartySmall")
        self.link_label.setWordWrap(True)
        self.link_label.setMinimumWidth(0)
        self.link_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.link_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        bl.addWidget(self.link_label)
        copy_row = QHBoxLayout()
        self.copy_link_btn = QPushButton("Copy link")
        self.copy_link_btn.setObjectName("PartySmallBtn")
        self.copy_link_btn.clicked.connect(lambda: _copy(self._current_url or "", self.copy_link_btn))
        self.copy_code_btn = QPushButton("Copy code")
        self.copy_code_btn.setObjectName("PartySmallBtn")
        self.copy_code_btn.clicked.connect(
            lambda: _copy(getattr(self.service, "party_code", "") or "", self.copy_code_btn))
        copy_row.addWidget(self.copy_link_btn)
        copy_row.addWidget(self.copy_code_btn)
        copy_row.addStretch()
        bl.addLayout(copy_row)

        steps = QLabel(TAILSCALE_STEPS)
        steps.setObjectName("PartySteps")
        steps.setWordWrap(True)
        steps.setMinimumWidth(0)
        steps.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

        players_cap = QLabel("PLAYERS")
        players_cap.setObjectName("PartySlot")
        bl.addWidget(players_cap)
        self.roster_box = QVBoxLayout()
        self.roster_box.setSpacing(6)
        bl.addLayout(self.roster_box)

        close_party = QPushButton("Close party")
        close_party.setObjectName("PartySmallBtn")
        close_party.clicked.connect(self._on_close_party)
        bl.addWidget(close_party, 0, Qt.AlignLeft)
        bl.addStretch()
        scroll.setWidget(body)
        self.create_stack.addWidget(scroll)

        self._current_url = ""
        return card

    def _on_create(self):
        try:
            self.service.create_party()
        except Exception as e:
            print("[PARTY] create error:", e)
            self.create_error.setText("Could not create the party: " + str(e))
            return
        self._show_created()

    def _on_set_bot_difficulty(self, key):
        # LS_W9_RIVALRY_PRESETS: user controls both new and already-running bots.
        try:
            ok, msg = self.service.set_bot_difficulty(key)
        except Exception as e:
            ok, msg = False, 'Difficulty unavailable: ' + str(e)
        if not ok:
            if getattr(self, 'bot_note', None) is not None: self.bot_note.setText(msg)
            return
        for level, btn in self.bot_difficulty_buttons.items():
            btn.setChecked(level == key)
        descriptions = {
            'easy': 'Easy to Beat: longer delays; each bot reacts at a different tempo.',
            'medium': 'Medium to Beat: balanced competition and individual timing.',
            'hard': 'Hard to Beat: small delays; bots follow Player 1 more closely.',
        }
        self.bot_difficulty_description.setText(descriptions[key])

    def _on_add_bot(self):
        if not getattr(self.service, "party_code", None):
            self._on_create()                  # one click: starts the party first if needed
        try:
            from party_bot_manager import get_manager
            ok, msg = get_manager(self.service).add()
        except Exception as e:
            ok, msg = False, "Bots unavailable: " + str(e)
        self.bot_note.setText(msg)
        self.bot_note.setStyleSheet("" if ok else "color:#C0392B; font-weight:700;")
        self._refresh_roster(force=True)

    def _on_remove_bots(self):
        try:
            from party_bot_manager import get_manager
            get_manager(self.service).remove_all()
            self.bot_note.setText("Bots removed.")
            self.bot_note.setStyleSheet("")
        except Exception as e:
            self.bot_note.setText("Could not remove bots: " + str(e))

    def _on_close_party(self):
        try:
            from party_bot_manager import get_manager
            get_manager(self.service).remove_all()
        except Exception:
            pass
        try:
            self.service.close_party()
        except Exception as e:
            print("[PARTY] close error:", e)
        self._roster_sig = None
        self.create_stack.setCurrentIndex(0)

    def _show_created(self):
        svc = self.service
        self.code_label.setText(getattr(svc, "party_code", "") or "")
        self.btn_ts.setEnabled(False)
        self._mode = "lan"                 # offline only (same Wi-Fi) for now
        self._refresh_link()
        self._refresh_roster(force=True)
        self.create_stack.setCurrentIndex(1)

    def _set_mode(self, mode):
        self._mode = mode
        self._refresh_link()

    def _refresh_link(self):
        svc = self.service
        if self._mode == "ts" and getattr(svc, "tailscale_ip", None):
            url = svc.party_url(svc.tailscale_ip)
        else:
            self._mode = "lan"
            url = svc.party_url(svc.ip)
        self._current_url = url
        self.btn_ts.setChecked(self._mode == "ts")
        self.btn_lan.setChecked(self._mode == "lan")
        pix = qr_pixmap(url, 200)
        if pix is not None:
            self.qr_label.setPixmap(pix)
        else:
            self.qr_label.setText("QR unavailable (install the 'qrcode' package)")
        self.link_label.setText(soft_wrap(url))

    # ------------------------------------------------------------------ roster
    def _avatar_pix(self, filename, size):
        src = None
        if filename:
            path = self._asset(os.path.join(AVATAR_DIR, filename))
            if os.path.exists(path):
                src = QPixmap(path)
        return round_pixmap(src, size)

    def _roster_row(self, p):
        w = QFrame()
        w.setObjectName("PartyRow")
        h = QHBoxLayout(w)
        h.setContentsMargins(8, 6, 8, 6)
        h.setSpacing(10)
        av = QLabel()
        av.setFixedSize(40, 40)
        av.setPixmap(self._avatar_pix(p.get("avatar"), 40))
        h.addWidget(av)
        col = QVBoxLayout()
        col.setSpacing(0)
        slot = QLabel(f"SLOT {p['player']}")
        slot.setObjectName("PartySlot")
        nick = QLabel(p.get("nick") or "Waiting for player\u2026")
        nick.setObjectName("PartyNick")
        nick.setTextFormat(Qt.PlainText)      # nicknames come from other people: never render as HTML
        col.addWidget(slot)
        col.addWidget(nick)
        h.addLayout(col, 1)
        status = QLabel()
        if p.get("connected"):
            status.setText("\u25cf Connected")
            status.setStyleSheet("color:#2E9D55; font-size:11px; font-weight:800;")
        elif p.get("joined"):
            status.setText("\u25cf Joined")
            status.setStyleSheet("color:#E0962B; font-size:11px; font-weight:800;")
        else:
            status.setText("\u25cb Empty")
            status.setStyleSheet("color:#A39BA9; font-size:11px; font-weight:800;")
        h.addWidget(status)
        return w

    def _refresh_roster(self, force=False):
        try:
            players = self.service.players_summary()
        except Exception:
            return
        sig = tuple((p["nick"], p.get("avatar"), p["joined"], p["connected"]) for p in players)
        if not force and sig == self._roster_sig:
            return
        self._roster_sig = sig
        while self.roster_box.count():
            item = self.roster_box.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        for p in players:
            self.roster_box.addWidget(self._roster_row(p))

    def _tick(self):
        if self.create_stack.currentIndex() == 1:
            self._refresh_roster()

    # ------------------------------------------------------------------ JOIN card
    def _build_info_card(self):
        card, lay = self._card("DANCING BOTS")
        txt = QLabel("Create your local rival team. Add up to 5 bots; each imitates Player 1 with unique timing. "
                     "take the next free slots (2-6) and just dance in the game.")
        txt.setObjectName("PartyCopy")
        txt.setWordWrap(True)
        txt.setMinimumWidth(0)
        txt.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        lay.addWidget(txt)
        # LS_W9_RIVALRY_PRESETS: 3 compact selectable difficulty chips.
        diff_label = QLabel('BOT DIFFICULTY')
        diff_label.setObjectName('PartySlot')
        lay.addWidget(diff_label)
        diff_row = QHBoxLayout()
        diff_row.setSpacing(5)
        self.bot_difficulty_buttons = {}
        for key, label in [('easy', 'Easy to Beat'), ('medium', 'Medium to Beat'), ('hard', 'Hard to Beat')]:
            btn = QPushButton(label)
            btn.setObjectName('PartyToggle')
            btn.setCheckable(True)
            btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            btn.clicked.connect(lambda checked=False, k=key: self._on_set_bot_difficulty(k))
            self.bot_difficulty_buttons[key] = btn
            diff_row.addWidget(btn)
        lay.addLayout(diff_row)
        self.bot_difficulty_description = QLabel('Balanced competition; each bot has its own delay.')
        self.bot_difficulty_description.setObjectName('PartySmall')
        self.bot_difficulty_description.setWordWrap(True)
        lay.addWidget(self.bot_difficulty_description)
        selected = getattr(self.service, 'bot_difficulty', 'medium')
        # Apply selection after bot_note exists; avoids crash when service is temporarily unavailable.
        self._initial_bot_difficulty = selected if selected in self.bot_difficulty_buttons else 'medium'
        self.add_bot_btn = QPushButton("+  Add bot")
        self.add_bot_btn.setObjectName("PartyPrimary")
        self.add_bot_btn.clicked.connect(self._on_add_bot)
        lay.addWidget(self.add_bot_btn)
        self.remove_bots_btn = QPushButton("Remove all bots")
        self.remove_bots_btn.setObjectName("PartySecondary")
        self.remove_bots_btn.clicked.connect(self._on_remove_bots)
        lay.addWidget(self.remove_bots_btn)
        self.bot_note = QLabel("Up to 5 bots. Slot 1 always stays free for the first real player; "
                               "bots never replace anyone and cannot use hand gestures. "
                               "In the party monitor they show as BOT instead of a skeleton.")
        self.bot_note.setObjectName("PartySmall")
        self.bot_note.setWordWrap(True)
        self.bot_note.setMinimumWidth(0)
        self.bot_note.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        lay.addWidget(self.bot_note)
        lay.addStretch()
        return card

    def _build_join_card(self):
        card, lay = self._card("JOIN TO PARTY")
        txt = QLabel("Got a code from a friend? Enter their Tailscale address and the code to get a join "
                     "link and QR for your phone.")
        txt.setObjectName("PartyCopy")
        txt.setWordWrap(True)
        lay.addWidget(txt)

        self.join_host = QLineEdit()
        self.join_host.setObjectName("PartyInput")
        self.join_host.setPlaceholderText("Host's Tailscale IP (100.x.x.x) or link")
        lay.addWidget(self.join_host)
        self.join_code = QLineEdit()
        self.join_code.setObjectName("PartyInput")
        self.join_code.setPlaceholderText("Party code")
        self.join_code.setMaxLength(12)
        lay.addWidget(self.join_code)

        self.join_error = QLabel("")
        self.join_error.setObjectName("PartyError")
        self.join_error.setWordWrap(True)
        lay.addWidget(self.join_error)

        btn = QPushButton("Get join link && QR")
        btn.setObjectName("PartyPrimary")
        btn.clicked.connect(self._on_join_build)
        lay.addWidget(btn)

        self.join_qr = QLabel()
        self.join_qr.setAlignment(Qt.AlignCenter)
        self.join_qr.setFixedHeight(214)
        lay.addWidget(self.join_qr)
        self._join_url = ""
        self.join_link = QLabel("")
        self.join_link.setObjectName("PartySmall")
        self.join_link.setWordWrap(True)
        self.join_link.setMinimumWidth(0)
        self.join_link.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.join_link.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.join_link)
        self.join_copy = QPushButton("Copy link")
        self.join_copy.setObjectName("PartySmallBtn")
        self.join_copy.clicked.connect(lambda: _copy(self._join_url, self.join_copy))
        self.join_copy.hide()
        lay.addWidget(self.join_copy, 0, Qt.AlignLeft)

        hint = QLabel("Tailscale must be running on your phone. Friends who only have the link can simply "
                      "open it on their phone, no need to use this window.")
        hint.setObjectName("PartySmall")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        lay.addStretch()
        return card

    def _on_join_build(self):
        host, code, err = parse_join_input(self.join_host.text(), self.join_code.text())
        if err:
            self.join_error.setText(err)
            return
        self.join_error.setText("")
        url = build_join_url(host, code)
        pix = qr_pixmap(url, 200)
        if pix is not None:
            self.join_qr.setPixmap(pix)
        else:
            self.join_qr.setText("QR unavailable (install the 'qrcode' package)")
        self._join_url = url
        self.join_link.setText(soft_wrap(url))
        self.join_copy.show()
