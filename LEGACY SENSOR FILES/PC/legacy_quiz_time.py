# -*- coding: utf-8 -*-
"""Quiz Time W8.1 — mouse-only, offline, isolated Legacy Sensor widget.

Does not access camera, tracking, bot, WebApp or network internals.  UI timers
stop on tab switch; rewards are awarded only at a completed round and saved
atomically into the existing local Legacy Sensor player profile.
"""
from __future__ import annotations

import json
import math
import os
import random
import sys
import time
from datetime import date
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QWidget

W, H = 1120.0, 542.0
LEFT = QRectF(132, 217, 240, 223)
RIGHT = QRectF(748, 217, 240, 223)
GO = QRectF(821, 447, 214, 57)
DIFFICULTY_NEXT = QRectF(818, 448, 245, 56)
DIFFICULTY_BACK = QRectF(38, 27, 142, 40)
DIFFICULTY_CHOICES = [("Easy", QRectF(485, 147, 152, 157)),
                      ("Medium", QRectF(692, 147, 152, 157)),
                      ("Hard", QRectF(899, 147, 152, 157))]
AGAIN = QRectF(374, 435, 200, 53)
CHANGE = QRectF(599, 435, 206, 53)
BACK = QRectF(949, 17, 125, 37)
PAUSE = QRectF(954, 72, 116, 34)
RESUME = QRectF(376, 291, 181, 57)
RESTART = QRectF(576, 291, 191, 57)
QUESTION_SECONDS = {"Easy": 14.0, "Medium": 10.0, "Hard": 7.0}
REWARDS = {"Easy": (2, 1, 5, 3, 5, 3),
           "Medium": (3, 2, 8, 5, 8, 5),
           "Hard": (5, 3, 12, 8, 12, 8)}
DAILY_REWARDED_ROUNDS = 8

# year, label, category, theme, difficulty weight (1 easiest; 3 hardest)
QUESTION_POOL = [
    (1977, 'Star Wars premieres', '70s', 'Cinema', 1),
    (1977, 'Disco fever goes global', '70s', 'Music', 1),
    (1978, 'Space Invaders arrives', '70s', 'Arcade', 1),
    (1979, 'Sony Walkman launches', '70s', 'Technology', 1),
    (1972, 'Pong hits arcades', '70s', 'Arcade', 1),
    (1974, 'ABBA wins Eurovision', '70s', 'Music', 1),
    (1970, 'First Earth Day', '70s', 'Culture', 2),
    (1972, 'The Godfather premieres', '70s', 'Cinema', 2),
    (1975, 'Jaws changes cinema', '70s', 'Cinema', 2),
    (1977, 'Voyager 1 launches', '70s', 'Science', 2),
    (1973, 'Dark Side of the Moon', '70s', 'Music', 3),
    (1976, 'Apple Computer founded', '70s', 'Technology', 3),
    (1976, 'Concorde enters service', '70s', 'Technology', 3),
    (1978, 'First Garfield comic', '70s', 'Culture', 3),
    (1980, 'Pac-Man released', '80s', 'Arcade', 1),
    (1981, 'MTV launches', '80s', 'Music TV', 1),
    (1984, 'Tetris appears', '80s', 'Arcade', 1),
    (1989, 'Nintendo Game Boy', '80s', 'Gaming', 1),
    (1985, 'Back to the Future', '80s', 'Cinema', 1),
    (1982, 'Thriller album', '80s', 'Music', 1),
    (1985, 'Live Aid concerts', '80s', 'Music', 2),
    (1984, 'Portable CD players', '80s', 'Technology', 2),
    (1986, 'The Legend of Zelda', '80s', 'Gaming', 2),
    (1987, 'Dirty Dancing film', '80s', 'Cinema', 2),
    (1983, 'Nintendo Famicom', '80s', 'Gaming', 3),
    (1988, 'Sega Mega Drive', '80s', 'Gaming', 3),
    (1986, 'Chernobyl disaster', '80s', 'History', 3),
    (1989, 'World Wide Web proposed', '80s', 'Technology', 3),
]




class _QuizAudio:
    """Dedicated WinMM audio owner. No changes to the main app or global mixer.

    Only calls the existing menu music functions while entering/leaving Quiz.
    Honours main Settings: Music / SFX / Master volume. No network, no threads.
    """
    ALIAS = 'legacysensor_quiz_theme_w82'
    FX_ALIAS = 'legacysensor_quiz_effect_w82'

    def __init__(self, owner, asset_dir):
        self.owner = owner
        self.asset_dir = asset_dir
        self.opened = False
        self.active = False
        self.volume = 0
        self.target = 0
        self._last_target = None
        self._restore_pending = False
        self._fade = QTimer(owner)
        self._fade.setInterval(40)
        self._fade.timeout.connect(self._step)

    def _app_module(self):
        root = self.owner.parent()
        while root is not None and not hasattr(root, '_go'):
            root = root.parent()
        return sys.modules.get(type(root).__module__) if root is not None else None

    def _settings(self):
        module = self._app_module()
        cfg = getattr(module, '_RUNTIME_AUDIO', {}) if module else {}
        master = max(0., min(1., float(cfg.get('master_volume', 70)) / 100.))
        return module, master, bool(cfg.get('music_enabled', True)), bool(cfg.get('sfx_enabled', True))

    @staticmethod
    def _mci(command):
        if os.name != 'nt':
            return -1
        try:
            import ctypes
            return ctypes.windll.winmm.mciSendStringW(command, None, 0, None)
        except Exception:
            return -1

    def _ensure_open(self):
        if self.opened: return True
        track = self.asset_dir / 'Quiz_Time_Theme.mp3'
        if os.name != 'nt' or not track.is_file(): return False
        self._mci('close ' + self.ALIAS)
        rc=self._mci(f'open "{track}" type mpegvideo alias {self.ALIAS}')
        self.opened = rc == 0
        if not self.opened:
            print('[QUIZ W8.2] MP3 nie otworzono (WinMM code):',rc)
        return self.opened

    def play(self, factor=.52):
        self._restore_pending = False
        module, master, enabled, _ = self._settings()
        if not enabled or master<=0 or os.name != 'nt':
            self.stop()
            return
        if module:
            fn=getattr(module, '_qt_stop_menu_music', None)
            if callable(fn): fn()   # never overlay menu music with quiz music
        if not self._ensure_open(): return
        if not self.active:
            self.volume=0
            self._mci(f'setaudio {self.ALIAS} volume to 0')
            rc=self._mci(f'play {self.ALIAS} repeat')
            if rc != 0:
                print('[QUIZ W8.2] MP3 play failed:',rc)
                self.stop(); return
            self.active=True
        self.target=int(min(1000,max(0, master*factor*1000)))
        self._fade.start()

    def _step(self):
        if not self.opened: self._fade.stop();return
        if self.volume == self.target:
            self._fade.stop()
            if self.target == 0 and self._restore_pending:
                self._restore_menu()
            return
        diff=self.target-self.volume
        step=max(7, math.ceil(abs(diff)*.24))
        self.volume+=max(-step,min(step,diff))
        self._mci(f'setaudio {self.ALIAS} volume to {self.volume}')
        if self.volume == 0 and self._restore_pending:
            self._restore_menu()

    def sync(self, factor):
        if not self.active: return
        module, master, enabled, _ = self._settings()
        if not enabled or master<=0:
            self.stop(); return
        newtarget=int(min(1000,max(0,master*factor*1000)))
        if newtarget != self.target:
            self.target=newtarget;self._fade.start()

    def effect(self, name):
        module, master, _, enabled = self._settings()
        if os.name!='nt' or not enabled or master<=0: return
        # All quiz FX use the same exclusive alias: no sound pileups.
        file = self.asset_dir/'sfx'/(name+'.wav')
        if not file.is_file(): return
        self._mci('close '+self.FX_ALIAS)
        if self._mci(f'open "{file}" type waveaudio alias {self.FX_ALIAS}') != 0: return
        self._mci(f'setaudio {self.FX_ALIAS} volume to {int(master*720)}')
        self._mci('play '+self.FX_ALIAS)

    def stop(self):
        self._fade.stop()
        self._mci('stop '+self.ALIAS)
        self._mci('close '+self.ALIAS)
        self._mci('close '+self.FX_ALIAS)
        self.opened=False;self.active=False;self.volume=0;self.target=0
        self._restore_pending=False

    def _restore_menu(self):
        self.stop()
        module,_,_,_=self._settings()
        if module is not None:
            start=getattr(module, '_qt_start_menu_music', None)
            if callable(start):
                # Main menu starts only after quiz MP3 volume reached 0.
                start()

    def leave(self):
        if not self.opened or not self.active or self.volume <= 0:
            self._restore_menu()
            return
        self.target=0
        self._restore_pending=True
        self._fade.start()

class QuizTimeWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(560, 325)
        self.setMouseTracking(True)
        self.setCursor(Qt.ArrowCursor)
        base = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent))
        asset_dir = base / 'assets' / 'quiztime'
        names = {
            'bg': 'DecadeModeMenuBackground.png',
            'game_bg': 'DecadeModeButtonAdventureModeBackgroundBig.png',
            'panel': 'DecadeModeQuizQuestionBackground.png',
            'prof': 'DecadeModeProfCoachPosingPortraitIllustration.png',
            'lyra': 'Lyra_Smoothed_768.png',
            'logo': 'DecadeModeQuizLogoV1.png',
            'tiles': 'DecadeModeQuizSortingTile.png',
            'result_icons': 'DecadeModeQuizResultsIconsXL.png',
            'difficulty': 'DecadeModeDifficultySelector.png',
            'speech': 'DecadeModeFooterBubbleMenu.png',
            'footer': 'DecadeModeFooter.png',
            'indicator': 'DecadeModeDifficultyIndicatorBubble.png',
        }
        self.images = {key: QPixmap(str(asset_dir / fn)) for key, fn in names.items()}
        self._audio = _QuizAudio(self, asset_dir)
        self._last_tick_second = None
        self._last_audio_sync = 0.0
        self._select_at = time.monotonic()
        self.state = 'intro'
        self.difficulty = 'Medium'
        self.cards = []
        self.index = 0
        self.correct = 0
        self.answers = []
        self.answer = None
        self.remaining = QUESTION_SECONDS[self.difficulty]
        self.count_num = 3
        self._last = time.monotonic()
        self._entered_at = time.monotonic()
        self._hover = None
        self._reward = (0, 0)
        self._reward_message = ''
        self._reward_paid = False
        self._paused_from = None
        self._paused_timer_ms = 0

        self._visual = QTimer(self)
        self._visual.setInterval(33)
        self._visual.timeout.connect(self._animate)
        self._countdown = QTimer(self)
        self._countdown.setInterval(800)
        self._countdown.timeout.connect(self._count_step)
        self._finish_delay = QTimer(self)
        self._finish_delay.setSingleShot(True)
        self._finish_delay.timeout.connect(self._after_answer)
        self._ticker = QTimer(self)
        self._ticker.setInterval(60)
        self._ticker.timeout.connect(self._tick)
        # Start visual animation only while the page is visible.


    def _music_factor(self):
        if self.state == 'difficulty': return .60
        if self.state in ('countdown', 'play'): return .40
        if self.state == 'feedback': return .23
        if self.state == 'results': return .30
        return 0.0

    def _animate(self):
        now=time.monotonic()
        if now-self._last_audio_sync>=.28:
            self._last_audio_sync=now
            self._audio.sync(self._music_factor())
        self.update()

    def _music_state_changed(self):
        factor=self._music_factor()
        if factor:
            self._audio.play(factor)
        elif self.state == 'intro' and self._audio.active:
            self._audio.leave()
        else:
            self._audio.stop()

    def _visual_elapsed(self):
        # Cosmetic animations use this clock, reset on screen transition.
        return max(0.,time.monotonic()-self._entered_at)

    def showEvent(self, event):
        super().showEvent(event)
        self._entered_at = time.monotonic()
        self._visual.start()
        self._music_state_changed()
        # Tab return intentionally stays paused: user must click RESUME.
        self.update()

    def hideEvent(self, event):
        # Hidden QWidget can otherwise keep playing in the stacked page.
        if self.state in ('play', 'countdown', 'feedback'):
            self._pause()
        self._visual.stop()
        self._audio.leave()
        super().hideEvent(event)

    def closeEvent(self, event):
        self._stop_timers()
        self._visual.stop()
        self._audio.stop()
        super().closeEvent(event)

    def _stop_timers(self):
        self._ticker.stop()
        self._countdown.stop()
        self._finish_delay.stop()

    def _transition(self, next_state):
        self.state = next_state
        self._entered_at = time.monotonic()
        self._music_state_changed()
        self.update()

    def _difficulty_pool(self, category):
        threshold = {'Easy': 1, 'Medium': 2, 'Hard': 3}[self.difficulty]
        preferred = [item for item in QUESTION_POOL if item[2] == category and item[4] == threshold]
        extras = [item for item in QUESTION_POOL if item[2] == category and item not in preferred]
        random.shuffle(preferred)
        random.shuffle(extras)
        return (preferred + extras)[:4]

    def _new_round(self):
        self._stop_timers()
        self.cards = self._difficulty_pool('70s') + self._difficulty_pool('80s')
        random.shuffle(self.cards)
        self.index, self.correct, self.count_num = 0, 0, 3
        self.answers, self.answer = [], None
        self._reward = (0, 0)
        self._reward_message = ''
        self._reward_paid = False
        self._paused_from = None
        self._transition('countdown')
        self._countdown.start(800)
        self._audio.effect('count')

    def _count_step(self):
        if self.state != 'countdown':
            self._countdown.stop()
            return
        self.count_num -= 1
        if self.count_num > 0: self._audio.effect('count')
        elif self.count_num == 0: self._audio.effect('go')
        if self.count_num < 0:
            self._countdown.stop()
            self._start_question()
        else:
            self.update()

    def _start_question(self):
        self.answer = None
        self.remaining = QUESTION_SECONDS[self.difficulty]
        self._last_tick_second = None
        self._last = time.monotonic()
        self._transition('play')
        self._ticker.start()

    def _tick(self):
        if self.state != 'play':
            self._ticker.stop()
            return
        now = time.monotonic()
        self.remaining = max(0.0, self.remaining - max(0.0, min(0.5, now - self._last)))
        self._last = now
        tick_second = int(math.ceil(self.remaining))
        if 0 < tick_second <= 5 and tick_second != self._last_tick_second:
            self._last_tick_second = tick_second
            self._audio.effect('urgent' if tick_second <= 3 else 'tick')
        if self.remaining <= 0.0:
            self._choose(None)
        self.update()

    def _choose(self, category):
        if self.state != 'play':
            return
        self._ticker.stop()
        expected = self.cards[self.index][2]
        ok = category == expected
        self.answers.append(ok)
        self.correct += int(ok)
        self.answer = (category, ok, expected)
        self._transition('feedback')
        self._audio.effect('timeup' if category is None else 'correct' if ok else 'wrong')
        self._finish_delay.start(1250)

    def _after_answer(self):
        if self.state != 'feedback':
            return
        self.index += 1
        if self.index >= len(self.cards):
            self._stop_timers()
            self._finish_round()
            self._transition('results')
            self._audio.effect('reward')
        else:
            self._start_question()

    def _pause(self):
        if self.state not in ('play', 'countdown', 'feedback'):
            return
        self._paused_from = self.state
        if self.state == 'countdown':
            self._paused_timer_ms = max(1, self._countdown.remainingTime())
        elif self.state == 'feedback':
            self._paused_timer_ms = max(1, self._finish_delay.remainingTime())
        else:
            self._paused_timer_ms = 0
        self._stop_timers()
        self._transition('paused')

    def _resume(self):
        if self.state != 'paused' or not self._paused_from:
            return
        phase = self._paused_from
        self._paused_from = None
        self._transition(phase)
        if phase == 'countdown':
            self._countdown.start(self._paused_timer_ms)
        elif phase == 'feedback':
            self._finish_delay.start(self._paused_timer_ms)
        elif phase == 'play':
            self._last = time.monotonic()
            self._ticker.start()

    def _to_intro(self):
        self._stop_timers()
        self._paused_from = None
        self._transition('intro')

    def _to_difficulty(self):
        self._stop_timers()
        self._paused_from = None
        self._transition('difficulty')

    def _finish_round(self):
        if self._reward_paid:
            return
        self._reward_paid = True
        root = self.parent()
        while root is not None and not hasattr(root, 'profile'):
            root = root.parent()
        if root is None:
            self._reward_message = 'Profile unavailable — rewards not saved.'
            return
        module = sys.modules.get(type(root).__module__)
        loader = getattr(module, '_load_profile', None)
        path = getattr(module, 'PROFILE_PATH', None)
        if not callable(loader) or not path:
            self._reward_message = 'Profile storage unavailable — rewards not saved.'
            return
        try:
            profile = loader()  # always read latest profile; don't overwrite recent changes
            today = date.today().isoformat()
            completed = int(profile.get('quiz_rewards_count', 0)) if profile.get('quiz_rewards_date') == today else 0
            xp, coins = 0, 0
            if completed < DAILY_REWARDED_ROUNDS:
                per_xp, per_coin, bonus_xp, bonus_coin, perfect_xp, perfect_coin = REWARDS[self.difficulty]
                xp = per_xp * self.correct + bonus_xp
                coins = per_coin * self.correct + bonus_coin
                if self.correct == len(self.cards):
                    xp += perfect_xp
                    coins += perfect_coin
            profile['quiz_rewards_date'] = today
            profile['quiz_rewards_count'] = completed + (1 if completed < DAILY_REWARDED_ROUNDS else 0)
            profile['quiz_sessions'] = int(profile.get('quiz_sessions', 0)) + 1
            profile['quiz_best_score'] = max(self.correct, int(profile.get('quiz_best_score', 0)))
            profile['xp'] = int(profile.get('xp', 0)) + xp
            profile['legacy_coins'] = int(profile.get('legacy_coins', 300)) + coins
            # Atomic replace: preserve original if serialization/write fails.
            target = Path(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(target.name + '.quiz_w81.tmp')
            try:
                tmp.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding='utf-8')
                os.replace(tmp, target)
            finally:
                tmp.unlink(missing_ok=True)
            root.profile = profile
            self._reward = (xp, coins)
            if completed >= DAILY_REWARDED_ROUNDS:
                self._reward_message = 'Daily reward limit reached (8 rounds). Play for fun!'
            else:
                self._reward_message = 'Saved to your local Player Card.'
            # Refresh any existing display in case player switches to Player Card.
            refresh = getattr(root, '_refresh_player_card', None)
            if callable(refresh):
                try:
                    refresh()
                except Exception:
                    pass
        except Exception as exc:
            print('[QUIZ W8.1] reward save failed:', exc)
            self._reward_message = 'Could not save rewards; your existing profile is unchanged.'

    def _geometry(self):
        # Fill the entire available central game area instead of letterboxing a
        # tiny 920x520 canvas. Images may adapt slightly on unusual window sizes.
        sx, sy = max(0.001, self.width() / W), max(0.001, self.height() / H)
        return sx, sy

    def _point(self, pt):
        sx, sy = self._geometry()
        return QPointF(pt.x() / sx, pt.y() / sy)

    def _actions(self):
        if self.state == 'intro':
            return [(GO, self._to_difficulty)]
        if self.state == 'difficulty':
            actions = [(DIFFICULTY_BACK, self._to_intro), (DIFFICULTY_NEXT, self._new_round)]
            actions += [(r, lambda d=d: self._select(d)) for d, r in DIFFICULTY_CHOICES]
            return actions
        if self.state == 'play':
            return [(LEFT, lambda: self._choose('70s')), (RIGHT, lambda: self._choose('80s')),
                    (BACK, self._to_difficulty), (PAUSE, self._pause)]
        if self.state == 'feedback' or self.state == 'countdown':
            return [(BACK, self._to_difficulty), (PAUSE, self._pause)]
        if self.state == 'paused':
            return [(RESUME, self._resume), (RESTART, self._new_round), (BACK, self._to_difficulty)]
        if self.state == 'results':
            return [(AGAIN, self._new_round), (CHANGE, self._to_difficulty), (BACK, self._to_intro)]
        return []

    def _select(self, difficulty):
        self.difficulty = difficulty
        self._select_at = time.monotonic()
        self._audio.effect('select')
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            pt = self._point(event.position())
            for rect, action in self._actions():
                if rect.contains(pt):
                    action()
                    event.accept()
                    return
        super().mouseReleaseEvent(event)

    def mouseMoveEvent(self, event):
        pt = self._point(event.position())
        self._hover = next((r for r, _ in self._actions() if r.contains(pt)), None)
        self.setCursor(Qt.PointingHandCursor if self._hover else Qt.ArrowCursor)
        super().mouseMoveEvent(event)

    @staticmethod
    def _font(sz, bold=False):
        f = QFont('Segoe UI', max(8, int(sz)))
        f.setBold(bold)
        return f

    def _text(self, p, r, text, sz, color='#FFFFFF', bold=False, flags=Qt.AlignCenter):
        p.setFont(self._font(sz, bold))
        p.setPen(QColor(color))
        p.drawText(r, int(flags | Qt.TextWordWrap), str(text))

    def _box(self, p, r, color, radius=0, stroke=None, stroke_width=1.0):
        p.setPen(QPen(QColor(stroke), stroke_width) if stroke else Qt.NoPen)
        p.setBrush(QColor(color))
        p.drawRoundedRect(r, radius, radius)

    def _img(self, p, key, r, src=None):
        pix = self.images.get(key)
        if pix is None or pix.isNull():
            return
        source = src if src is not None else QRectF(0, 0, pix.width(), pix.height())
        p.drawPixmap(r, pix, source)

    def _btn(self, p, rect, text, subtle=False):
        selected = self._hover == rect
        top = '#5333B1' if subtle else '#FFED8D'
        bottom = '#7C31D4' if subtle else '#FF9F22'
        if selected:
            top = '#9E5CEF' if subtle else '#FFF6AD'
            bottom = '#D94BAE' if subtle else '#FFBB4C'
        grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
        grad.setColorAt(0, QColor(top)); grad.setColorAt(1, QColor(bottom))
        p.setPen(QPen(QColor('#7AF9FF' if selected else '#FFE5A2'), 3.2))
        p.setBrush(grad)
        p.drawRoundedRect(rect, 19, 19)
        self._text(p, rect, text, 18, '#FFFFFF' if subtle else '#402376', True)

    def _bg(self, p, game=False):
        key = 'game_bg' if game else 'bg'
        self._img(p, key, QRectF(0, 0, W, H))
        self._box(p, QRectF(0, 0, W, H), QColor(14, 20, 64, 105), 0)
        # Mood lighting and a soft bottom band, all drawn in a single canvas.
        grad = QLinearGradient(0, 245, 0, H)
        grad.setColorAt(0, QColor(30, 14, 86, 2))
        grad.setColorAt(1, QColor(32, 12, 84, 178))
        p.fillRect(QRectF(0, 240, W, H - 240), grad)

    def _panel(self, p, x=30, y=108, w=1060, h=412):
        r = QRectF(x, y, w, h)
        grad = QLinearGradient(r.topLeft(), r.bottomRight())
        grad.setColorAt(0, QColor(67, 14, 137, 238))
        grad.setColorAt(0.55, QColor(28, 47, 157, 237))
        grad.setColorAt(1, QColor(48, 17, 110, 244))
        p.setPen(QPen(QColor('#55DFFF'), 2))
        p.setBrush(grad)
        p.drawRoundedRect(r, 26, 26)
        p.save()
        p.setOpacity(0.15)
        self._img(p, 'panel', r)

        p.restore()
        # Sparse, low-cost animated light flecks (purely cosmetic).
        now=time.monotonic()
        p.save()
        for i in range(13):
            xx=x + 15 + ((i*97 + 3) % max(1, int(w-30)))
            yy=y + 12 + ((i*53 + 9) % max(1, int(h-24)))
            glow=.5+.5*math.sin(now*(1.05+(i%3)*.37)+i*2)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(122,245,255,int(15+37*glow)))
            p.drawEllipse(QPointF(xx,yy),1.2+glow*1.5,1.2+glow*1.5)
        p.restore()

    def _logo(self, p, rect):
        self._img(p, 'logo', rect)

    def _intro(self, p):
        self._bg(p)
        self._panel(p, 32, 101, 1058, 409)
        motion = math.sin(time.monotonic() * 1.7) * 4.0
        self._img(p, 'prof', QRectF(55, 126 + motion, 390, 365))
        self._logo(p, QRectF(650, 94 - motion * 0.7, 135, 140))
        self._img(p, 'speech', QRectF(337, 19, 358, 108))
        self._text(p, QRectF(385, 31, 264, 56), 'Time to sort!', 28, '#322063', True)
        self._text(p, QRectF(445, 236, 584, 61), 'GET READY PEOPLE!', 39, '#FFFFFF', True)
        self._text(p, QRectF(497, 300, 476, 100), '8 cards. 2 decades. 1 challenge.\nChoose your difficulty, then sort by clicking!', 19, '#ECE7FF')
        self._btn(p, GO, 'LET\'S GO!')
        self._text(p, QRectF(495, 460, 272, 30), 'MOUSE ONLY   •   OFFLINE', 13, '#BCEFFC', True)

    def _difficulty_screen(self, p):
        self._bg(p)
        self._img(p, 'footer', QRectF(0, 433, W, 111))
        self._img(p, 'lyra', QRectF(23, 124 + math.sin(time.monotonic()*1.35)*3.5, 291, 388))
        self._img(p, 'speech', QRectF(290, 15, 405, 112))
        self._text(p, QRectF(343, 24, 297, 76), 'Choose your difficulty!', 24, '#35266F', True)
        self._text(p, QRectF(415, 107, 660, 35), 'Pick a level', 20, '#FFFFFF', True)
        now = time.monotonic()
        for idx, (label, box) in enumerate(DIFFICULTY_CHOICES):
            selected = label == self.difficulty
            amp = {'Easy': 0.022, 'Medium': 0.045, 'Hard': 0.075}[label]
            hz = {'Easy': 1.2, 'Medium': 2.0, 'Hard': 3.1}[label]
            pulse = math.sin(now * 2 * math.pi * hz)
            expansion = 1.0 + amp * pulse
            r = QRectF(box.center().x()-box.width()*expansion/2,
                       box.center().y()-box.height()*expansion/2,
                       box.width()*expansion, box.height()*expansion)
            p.save()
            # Animated rhythm ring and extra hover emphasis; amplitude increases
            # independently for Easy/Medium/Hard (not dependent on music playback).
            hover=self._hover == box
            ring_alpha=int(45+(70 if selected else 24)+(36*abs(pulse)))
            ring_radius=5+int(3*idx+2*abs(pulse))
            p.setPen(QPen(QColor(127,248,255,ring_alpha),2.0+idx*.65))
            p.setBrush(Qt.NoBrush)
            ring=box.adjusted(-ring_radius,-ring_radius,ring_radius,ring_radius)
            p.drawEllipse(ring)
            if selected or hover:
                p.setPen(QPen(QColor(255,226,115,int(75+70*abs(pulse))),2.1))
                p.drawArc(box.adjusted(-15,-15,15,15),int(now*92*(1+idx*.38)*16)%5760,140*16)
            if not selected:
                p.setOpacity(0.82)
            if selected:
                self._box(p, QRectF(box.x()-6, box.y()-8, box.width()+12, box.height()+18),
                          QColor(255, 231, 115, 32), 83, '#91F4FF', 2)
            # All three supplied bass-wave sprites continuously vibrate.
            # Easy is subtle, Medium stronger, Hard the strongest, independent
            # of which icon is selected. Waves are behind the faces.
            wave_source = [QRectF(0, 417, 366, 227), QRectF(350, 321, 370, 358), QRectF(660, 320, 360, 363)][idx]
            wave_scale = 1.0 + amp * 1.9 * pulse
            wave_box = QRectF(box.center().x() - (box.width()+34)*wave_scale/2,
                              box.center().y() - (box.height()+34)*wave_scale/2,
                              (box.width()+34)*wave_scale, (box.height()+34)*wave_scale)
            p.setOpacity((0.22 + 0.11*idx) + (0.17 if selected else 0.07) * (pulse+1)/2)
            self._img(p, 'difficulty', wave_box, wave_source)
            p.setOpacity(1.0 if selected else 0.87)
            sources = [QRectF(49, 27, 251, 287), QRectF(386, 27, 249, 287), QRectF(721, 27, 257, 287)]
            self._img(p, 'difficulty', r, sources[idx])
            p.restore()
            self._text(p, QRectF(box.x()-2, 312, box.width()+4, 31), label.upper(), 18, '#FFEFA0' if selected else '#FFFFFF', True)
            if selected:
                self._text(p, QRectF(box.x()-24, 344, box.width()+48, 28), '● SELECTED', 12, '#8CF9F5', True)
        descriptions = {
            'Easy': ('EASY', '14 seconds per question  •  Easier questions  •  +2 XP / +1 coin per correct'),
            'Medium': ('MEDIUM', '10 seconds per question  •  Normal questions  •  +3 XP / +2 coins per correct'),
            'Hard': ('HARD', '7 seconds per question  •  Harder questions  •  +5 XP / +3 coins per correct'),
        }
        title, line = descriptions[self.difficulty]
        self._box(p, QRectF(385, 380, 680, 61), '#FFEFC5', 27, '#FFBA46', 4)
        self._text(p, QRectF(400, 386, 649, 24), title, 16, '#4A296F', True)
        self._text(p, QRectF(400, 411, 649, 22), line, 12, '#4D327E')
        self._btn(p, DIFFICULTY_NEXT, 'START QUIZ')
        self._btn(p, DIFFICULTY_BACK, '← BACK', True)

    def _hud(self, p):
        self._text(p, QRectF(53, 15, 260, 48), 'FAST SORTING', 24, '#FFFFFF', True, Qt.AlignVCenter | Qt.AlignLeft)
        self._text(p, QRectF(767, 16, 180, 45), f'CARD  {min(self.index+1,8)} / 8', 20, '#FFFFFF', True)
        self._logo(p, QRectF(503, 2, 114, 100))
        self._box(p, QRectF(52, 111, 1016, 9), '#271459', 6)
        fraction = max(0.0, min(1.0, self.remaining / QUESTION_SECONDS[self.difficulty]))
        width = 1016*fraction
        if width > 0.1:
            gradient = QLinearGradient(52, 111, 52+width, 111)
            gradient.setColorAt(0, QColor('#45EBFA'))
            gradient.setColorAt(1, QColor('#A8FFFC'))
            p.setBrush(gradient);p.setPen(Qt.NoPen)
            p.drawRoundedRect(QRectF(52, 111, width, 9), 6, 6)
        self._text(p, QRectF(50, 130, 620, 31), 'Sort the card into the correct decade!', 19, '#E9E9FF')
        self._text(p, QRectF(750, 130, 170, 31), self.difficulty.upper(), 15, '#D3C5FF', True)
        self._btn(p, BACK, '← BACK', True)
        self._btn(p, PAUSE, 'Ⅱ PAUSE', True)

    def _category(self, p, r, decade, years, first, second, is_selected):
        active = self._hover == r and self.state == 'play'
        if active:
            rr = r.adjusted(-5,-5,5,5)
        else:
            rr = r
        grad = QLinearGradient(rr.topLeft(),rr.bottomRight())
        grad.setColorAt(0,QColor(first));grad.setColorAt(1,QColor(second))
        p.setPen(QPen(QColor('#FFFF9A' if active else '#FFE788'), 4))
        p.setBrush(grad)
        p.drawRoundedRect(rr, 22, 22)
        self._box(p, QRectF(rr.x()+20,rr.y()+16,rr.width()-40,22), QColor(255,255,255,36), 12)
        self._text(p,QRectF(rr.x()+5,rr.y()+66,rr.width()-10,83),decade,67,'#FFFFFF',True)
        self._text(p,QRectF(rr.x()+8,rr.y()+157,rr.width()-16,39),years,21,'#FFFBFE',True)
        if is_selected is not None:
            self._text(p,QRectF(rr.x()+82,rr.bottom()-32,74,70),'✓' if is_selected else '✕',45,
                       '#67FF9B' if is_selected else '#FF6079',True)

    def _card(self,p):
        q = self.cards[self.index]
        elapsed = max(0, time.monotonic()-self._entered_at)
        ease = (1.0 - max(0.0, min(1.0, elapsed/.34)))**3
        slide = ease*48 if self.state == 'play' else 0
        rr = QRectF(437, 216+slide, 246, 231)
        self._box(p,QRectF(447,225+slide,225,206),'#FFF6F9',14)
        self._img(p,'tiles',rr,QRectF(409,0,207,205))
        self._text(p,QRectF(463,266+slide,190,77),q[1],21,'#482D85',True)
        # On Hard, omit the explicit year: otherwise it would reveal the answer.
        subtitle = f'{q[3]}  •  {q[0]}' if self.difficulty=='Easy' else q[3]
        self._text(p,QRectF(456,363+slide,200,45),subtitle,13,'#A42AA6',True)
        if self.state=='feedback':
            ok=self.answer[1]
            self._box(p,rr,QColor(26,231,119,35) if ok else QColor(255,55,98,50),14,
                      '#57FFC3' if ok else '#FF537C',4)

    def _game(self,p):
        self._bg(p,game=True)
        self._panel(p,31,159,1058,358)
        self._hud(p)
        self._category(p,LEFT,'70s','1970 – 1979','#ED3953','#B325A2',
                       self.answer[1] if self.answer and self.answer[0]=='70s' else None)
        self._category(p,RIGHT,'80s','1980 – 1989','#2451B6','#6436D4',
                       self.answer[1] if self.answer and self.answer[0]=='80s' else None)
        self._text(p,QRectF(367,285,65,63),'❮',53,'#FFE268',True)
        self._text(p,QRectF(689,285,65,63),'❯',53,'#FFE268',True)
        self._card(p)
        if self.state == 'feedback':
            success=self.answer[1]
            message='PERFECT!' if success else 'TIME UP!' if self.answer[0] is None else 'NOT QUITE!'
            subtitle='' if success else 'Correct decade: '+self.answer[2]
            self._box(p,QRectF(393,449,340,61), '#116B58' if success else '#7C2958',16,'#FFFFFF',2)
            self._text(p,QRectF(401,450,325,29),message,24,'#FFFFFF',True)
            p.setPen(QPen(QColor('#93FFE5' if success else '#FF8EB4'),2.5))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(388,444,350,71),18,18)
            self._text(p,QRectF(401,481,325,20),subtitle,12,'#F1E9FF')
        else:
            self._text(p,QRectF(404,459,311,36),'CLICK THE DECADE!',17,'#E7DCFC',True)

    def _countdown_screen(self,p):
        self._game_back_for_countdown(p)
        self._box(p,QRectF(0,0,W,H),QColor(12,10,70,206),0)
        text = str(self.count_num) if self.count_num>0 else 'GOOO!'
        phase = (time.monotonic()-self._entered_at)
        scale = 1.0 + .07 * math.sin(phase*9)
        center = QRectF(335,137,450,268)
        p.save();p.translate(center.center());p.scale(scale,scale);p.translate(-center.center())
        for radius,alpha in ((10,28),(6,38),(3,65)):
            glow=QRectF(center.x()-radius,center.y()-radius,center.width()+2*radius,center.height()+2*radius)
            self._text(p,glow,text,154 if self.count_num>0 else 100,QColor(95,250,252,alpha),True)
        self._text(p,center,text,154 if self.count_num>0 else 100,'#FFFFFF',True)
        p.restore()
        self._text(p,QRectF(300,388,520,60),f'{self.difficulty.upper()} • GET READY!',22,'#81FFF3',True)

    def _game_back_for_countdown(self,p):
        self._bg(p,game=True)
        self._panel(p,35,140,1050,370)
        self._logo(p,QRectF(483,32,160,153))
        self._text(p,QRectF(333,290,460,55),'GET READY PEOPLE!',35,'#FFFFFF',True)

    def _results_screen(self,p):
        self._bg(p,game=True)
        self._panel(p,71,114,978,409)
        self._logo(p,QRectF(108,125,122,120))
        elapsed=self._visual_elapsed()
        if elapsed < 3.3:
            p.save()
            for i in range(26):
                xx=120+((i*127)%870)
                yy=130+((i*61 + elapsed*(47+i%4*15)) % 355)
                colors=('#FFC74B','#FF5FD0','#74EAFD','#D9FF8B')
                p.setBrush(QColor(colors[i%4]));p.setPen(Qt.NoPen)
                p.save();p.translate(xx,yy);p.rotate((i*27+elapsed*87)%360)
                p.drawRoundedRect(QRectF(-3,-6,6,12),2,2)
                p.restore()
            p.restore()
        self._text(p,QRectF(315,154,540,47),'ROUND COMPLETE!',35,'#FFFFFF',True)
        self._text(p,QRectF(370,207,380,62),f'{self.correct} / {len(self.cards)}  CORRECT',35,'#75FAEF',True)
        percent=round(self.correct/max(1,len(self.cards))*100)
        self._text(p,QRectF(419,274,282,39),f'ACCURACY  {percent}%',21,'#ECE4FF',True)
        for i, passed in enumerate(self.answers):
            rr=QRectF(312 + i*61,324,43,43)
            self._box(p,rr,'#117F6D' if passed else '#AA2D62',23,'#DAEFFF',1)
            self._text(p,rr,'✓' if passed else '✕',24,'#FFFFFF',True)
        self._box(p,QRectF(385,378,350,44),'#24145F',16,'#9676F9',2)
        self._text(p,QRectF(398,381,323,37),f'+{self._reward[0]} XP     ✦ +{self._reward[1]} COINS',20,'#FFE68A',True)
        self._btn(p,AGAIN,'PLAY AGAIN')
        self._btn(p,CHANGE,'CHANGE LEVEL',True)
        self._text(p, QRectF(214,491,695,22),self._reward_message,12,'#CEE5FF')
        self._btn(p,BACK,'← BACK',True)

    def _paused_screen(self,p):
        phase=self._paused_from or 'play'
        if phase in ('play','feedback') and self.cards:
            self._game(p)
        elif phase=='countdown':
            self._game_back_for_countdown(p)
        else:
            self._intro(p)
        self._box(p,QRectF(0,0,W,H),QColor(13,9,57,196),0)
        self._box(p,QRectF(296,167,527,245),'#29125E',25,'#68EFFF',3)
        self._text(p,QRectF(330,188,453,54),'QUIZ PAUSED',37,'#FFFFFF',True)
        self._text(p,QRectF(345,245,430,34),'Your round is safely frozen.',18,'#CFD5FF')
        self._btn(p,RESUME,'RESUME')
        self._btn(p,RESTART,'RESTART',True)
        self._btn(p,BACK,'← BACK',True)

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing,True)
        p.setRenderHint(QPainter.SmoothPixmapTransform,True)
        p.fillRect(self.rect(), QColor('#171036'))
        sx,sy=self._geometry()
        p.scale(sx,sy)
        if self.state=='intro':self._intro(p)
        elif self.state=='difficulty':self._difficulty_screen(p)
        elif self.state=='countdown':self._countdown_screen(p)
        elif self.state in ('play','feedback'):self._game(p)
        elif self.state=='paused':self._paused_screen(p)
        elif self.state=='results':self._results_screen(p)
        # Short fade-in on page changes, independent of game logic.
        passed=time.monotonic()-self._entered_at
        if passed<0.27:
            alpha=int(55*(1-passed/0.27))
            self._box(p,QRectF(0,0,W,H),QColor(25,12,87,alpha),0)
        p.end()
