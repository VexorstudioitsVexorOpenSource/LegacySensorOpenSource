"""Legacy Sensor - PARTY TEST BOTS (fake phones, no real phone needed).

Every bot behaves like a phone running the WebApp: it joins the party with the code,
gets its own slot + token, then sends a moving 33-landmark body + silhouette mask at 30 FPS
over the same HTTPS bridge the WebApp uses.  Use it to test 2-6 players in the game.

    py party_bots.py CODE            -> 5 bots (slots 2-6; start your real phone first for slot 1)
    py party_bots.py CODE -n 3       -> 3 bots
    py party_bots.py CODE --host 100.x.y.z    -> bots connect to a host over Tailscale / another network

Stop with Ctrl+C (the slots free themselves a few seconds later).
"""
import argparse
import base64
import http.client
import json
import math
import ssl
import sys
import threading
import time

try:
    import numpy as np
except Exception:          # numpy is only needed for the nicer silhouette
    np = None
try:
    import cv2
except Exception:
    cv2 = None

MASK_W, MASK_H, FPS = 320, 240, 30
NAMES = ['Bot Anna', 'Bot Max', 'Bot Zoe', 'Bot Leo', 'Bot Mia', 'Bot Sam']
STYLES = ['wave', 'jumping jacks', 'clap overhead', 'sway + arms', 'squat', 'disco point']
ALPHABET_BAD = set('IO01')


def build_pose(t, style, phase, cx):
    """Return (world[33][3] in metres, hip-origin, y down, MediaPipe style; norm[33] image coords)."""
    s = math.sin
    w = t * 2 * math.pi + phase
    sway, spread, bend = 0.0, 0.05, 0.0
    la, ra = 15.0, 15.0                       # arm angle from "hanging down", degrees, outward positive
    if style == 0:                            # wave
        ra = 110 + 60 * s(w * 1.2); la = 15 + 8 * s(w * 0.6)
    elif style == 1:                          # jumping jacks
        k = 0.5 + 0.5 * s(w); la = ra = 15 + 150 * k; spread = 0.05 + 0.35 * k
    elif style == 2:                          # clap overhead
        k = 0.5 + 0.5 * s(w * 1.5); la = ra = 150 + 28 * k
    elif style == 3:                          # sway + alternating arms
        sway = 0.12 * s(w * 0.8); la = 60 + 70 * s(w * 1.6); ra = 60 + 70 * s(w * 1.6 + math.pi)
    elif style == 4:                          # squat, hands forward
        k = 0.5 + 0.5 * s(w); bend = 0.35 * k; la = ra = 70 + 20 * k
    else:                                     # disco point
        ra = 60 + 100 * max(0.0, s(w)); la = 30 + 40 * s(w * 0.5); sway = 0.05 * s(w)

    P = [[0.0, 0.0, 0.0] for _ in range(33)]

    def put(i, x, y, z=0.0):
        P[i] = [x, y, z]

    def direction(theta_deg, side):
        a = math.radians(theta_deg)
        return side * math.sin(a), math.cos(a)

    put(23, -0.10, 0.0); put(24, 0.10, 0.0)
    put(11, -0.20, -0.50); put(12, 0.20, -0.50)
    put(0, 0.0, -0.75, -0.05); put(7, -0.08, -0.74); put(8, 0.08, -0.74)
    for a, b, off in ((1, 0, -0.03), (2, 0, -0.06), (4, 0, 0.03), (5, 0, 0.06), (3, 0, -0.1), (6, 0, 0.1),
                      (9, 0, -0.03), (10, 0, 0.03)):
        put(a, off, -0.76, -0.05)
    for side, sh, el, wr, idx, ang, extra in ((-1, 11, 13, 15, 19, la, (17, 21)), (1, 12, 14, 16, 20, ra, (18, 22))):
        sx, sy, _ = P[sh]
        dx, dy = direction(ang, side)
        ex, ey = sx + 0.28 * dx, sy + 0.28 * dy
        dx2, dy2 = direction(ang + 20, side)
        wx, wy = ex + 0.25 * dx2, ey + 0.25 * dy2
        put(el, ex, ey, -0.04); put(wr, wx, wy, -0.05)
        put(idx, wx + 0.08 * dx2, wy + 0.08 * dy2, -0.05)
        put(extra[0], wx + 0.07 * dx2, wy + 0.07 * dy2, -0.05)
        put(extra[1], wx + 0.04 * dx2, wy + 0.04 * dy2, -0.05)
    for side, kn, an, hl, ft in ((-1, 25, 27, 29, 31), (1, 26, 28, 30, 32)):
        put(kn, side * (0.10 + 0.6 * spread), 0.45 - 0.25 * bend, -0.35 * bend)
        put(an, side * (0.10 + 1.1 * spread), 0.90 - 0.45 * bend, 0.0)
        put(hl, side * (0.10 + 1.1 * spread), 0.93 - 0.45 * bend, 0.02)
        put(ft, side * (0.10 + 1.1 * spread), 0.97 - 0.45 * bend, -0.10)
    if sway:                                  # lean the upper body, hips stay put
        for p in P:
            if p[1] < 0:
                p[0] += sway * min(1.0, -p[1] * 2.0)
    norm = [{'x': cx + p[0] * 0.45, 'y': 0.55 + p[1] * 0.40, 'visibility': 0.96, 'presence': 0.96} for p in P]
    return P, norm


_static_mask = None


def build_mask(norm):
    """320x240 body silhouette (one byte per pixel, 255 = person) from the landmarks."""
    global _static_mask
    if np is None or cv2 is None:
        if _static_mask is None:
            m = bytearray(MASK_W * MASK_H)
            for y in range(40, 200):
                for x in range(110, 210):
                    m[y * MASK_W + x] = 255
            _static_mask = bytes(m)
        return _static_mask
    pt = lambda i: (int(norm[i]['x'] * MASK_W), int(norm[i]['y'] * MASK_H))
    m = np.zeros((MASK_H, MASK_W), np.uint8)
    cv2.fillConvexPoly(m, np.array([pt(11), pt(12), pt(24), pt(23)], np.int32), 255)
    for a, b in ((11, 13), (13, 15), (12, 14), (14, 16), (23, 25), (25, 27), (24, 26), (26, 28), (27, 31), (28, 32)):
        cv2.line(m, pt(a), pt(b), 255, 11)
    cv2.circle(m, pt(0), 13, 255, -1)
    return m.tobytes()


class Bot(threading.Thread):
    def __init__(self, idx, host, port, code, stop):
        super().__init__(daemon=True)
        self.idx, self.host, self.port, self.code, self.stop_evt = idx, host, port, code, stop
        self.name_ = NAMES[idx % len(NAMES)]
        self.style = idx % len(STYLES)
        self.phase = idx * 1.3
        self.cx = 0.5
        self.token, self.slot, self.sent, self.errors, self.status = None, None, 0, 0, 'starting'
        self.ctx = ssl.create_default_context()
        self.ctx.check_hostname = False
        self.ctx.verify_mode = ssl.CERT_NONE   # the PC uses a self-signed certificate, same as the phones accept
        self.c = None

    def post(self, path, obj):
        if self.c is None:
            self.c = http.client.HTTPSConnection(self.host, self.port, timeout=6, context=self.ctx)
        try:
            self.c.request('POST', path, json.dumps(obj), {'Content-Type': 'application/json'})
            r = self.c.getresponse()
            raw = r.read()
        except Exception:
            try:
                self.c.close()
            except Exception:
                pass
            self.c = None
            raise
        try:
            return json.loads(raw or b'{}')
        except Exception:
            return {'ok': False, 'error': 'bad reply'}

    def join(self):
        j = self.post('/join', {'nick': self.name_, 'avatar': '', 'flag': '', 'code': self.code,
                                'token': self.token})
        if j.get('ok'):
            self.token, self.slot = j.get('token'), j.get('slot')
            self.status = f"joined as Player {j.get('player')} ({STYLES[self.style]})"
            return True
        self.status = 'join failed: ' + str(j.get('error'))
        return False

    def run(self):
        seq, t0, nxt = 0, time.perf_counter(), time.perf_counter()
        while not self.stop_evt.is_set():
            try:
                if not self.token and not self.join():
                    self.stop_evt.wait(1.5)
                    continue
                t = time.perf_counter() - t0
                world, norm = build_pose(t, self.style, self.phase, self.cx)
                seq += 1
                j = self.post('/pose', {'type': 'pose', 'seq': seq, 'token': self.token, 'world': world, 'norm': norm,
                                        'mask': base64.b64encode(build_mask(norm)).decode(),
                                        'maskW': MASK_W, 'maskH': MASK_H})
                if j.get('ok'):
                    self.sent += 1
                else:
                    self.errors += 1
                    e = str(j.get('error'))
                    self.status = 'PC said: ' + e
                    if 'token' in e or 'join' in e:
                        self.token = None
            except Exception as e:
                self.errors += 1
                self.status = 'connection problem: ' + type(e).__name__
                self.stop_evt.wait(1.0)
                continue
            nxt += 1.0 / FPS
            delay = nxt - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            elif delay < -0.25:
                nxt = time.perf_counter()


def main():
    ap = argparse.ArgumentParser(description='Fake WebApp phones for Legacy Sensor Party Master')
    ap.add_argument('code', help='party code shown in Party Master / on the phone')
    ap.add_argument('-n', '--count', type=int, default=5, help='number of bots (1-6, default 5)')
    ap.add_argument('--host', default='127.0.0.1', help='PC running Legacy Sensor (default: this PC)')
    ap.add_argument('--port', type=int, default=8766, help='HTTPS bridge port (default 8766)')
    a = ap.parse_args()
    code = ''.join(ch for ch in a.code.upper() if ch.isalnum())
    n = max(1, min(6, a.count))
    stop = threading.Event()
    bots = [Bot(i, a.host, a.port, code, stop) for i in range(n)]
    print(f'[BOTS] starting {n} bot(s) -> https://{a.host}:{a.port}  code {code}.  Ctrl+C to stop.')
    for b in bots:
        b.start()
        time.sleep(0.4)                      # one after another so slots are taken in order
    last = [0] * n
    try:
        while True:
            time.sleep(5)
            for i, b in enumerate(bots):
                print(f'  {b.name_:<9} slot {("-" if b.slot is None else b.slot + 1)}  {(b.sent - last[i]) / 5:4.1f} poses/s  '
                      f'errors {b.errors}  {b.status}')
                last[i] = b.sent
            print()
    except KeyboardInterrupt:
        pass
    stop.set()
    time.sleep(0.3)
    print('[BOTS] stopped.')


if __name__ == '__main__':
    main()
