# Legacy Sensor Phone Sensor v1.5.0 BETA  (+ multi-phone slots + Party Master)
import asyncio, json, mmap, os, re, secrets, socket, ssl, struct, subprocess, threading, time, ipaddress
from datetime import datetime, timedelta
from pathlib import Path
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse



# [LEGACY W3 LOCAL ACCOUNT BRIDGE - ADDITIVE PATCH]
def _ls_w3_url(url):
    from legacy_profile_sync import attach_pairing_key
    return attach_pairing_key(url)


def _portable_shared_mmap(name, size):
    """Windows named mmap; Linux file-backed mmap in /dev/shm (fallback /tmp)."""
    if os.name == "nt":
        return mmap.mmap(-1, size, tagname=name)
    import re
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(name)).strip("_") or "LegacySensor"
    root = "/dev/shm" if os.path.isdir("/dev/shm") and os.access("/dev/shm", os.W_OK) else "/tmp"
    path = os.path.join(root, safe + ".mmap")
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        os.ftruncate(fd, size)
        mm = mmap.mmap(fd, size, access=mmap.ACCESS_WRITE)
    finally:
        os.close(fd)
    return mm

SHARED_NAME = r"Local\LegacyWebcamKinectPose"
MAGIC = 0x3150444A
VERSION = 1
JOINT_COUNT = 20
HEADER_FMT = '<IIIIQ'
JOINT_FMT = '<ffff'
SHARED_SIZE = struct.calcsize(HEADER_FMT) + JOINT_COUNT * struct.calcsize(JOINT_FMT)

# Coach-selection bridge. This is deliberately separate from the pose map:
# the phone scoring conversion in Kinect10.dll recenters the pose around Hip,
# so a pre-conversion X translation would be cancelled out. The old Legacy
# Sensor coach-slot behavior is therefore sent as a tiny side-channel and
# applied AFTER the phone pose has been converted to Kinect sensor space.
COACH_SHARED_NAME = r"Local\LegacyWebcamKinectCoachX"
COACH_MAGIC = 0x3143584A
COACH_VERSION = 1
COACH_HEADER_FMT = "<IIIIfQ"  # magic, version, seq, enabled, x, timestampMs
COACH_SHARED_SIZE = struct.calcsize(COACH_HEADER_FMT)

# Image bridge: lets Kinect10.dll draw the yellow player-silhouette outline
# in the game's camera preview, exactly like the webcam path already does.
# Same shared-memory contract as LegacySensor_v1_5_0_BETA_PHONE_SENSOR.py's
# SharedImageWriter - duplicated here (not imported) so this module stays a
# standalone drop-in, the same pattern already used for PhoneSharedWriter.
IMAGE_SHARED_NAME = r"Local\LegacyWebcamKinectImage"
IMAGE_MAGIC = 0x31494D4A
IMAGE_VERSION = 1
IMAGE_W = 640
IMAGE_H = 480
MASK_W = 320
MASK_H = 240
IMAGE_HEADER_FMT = "<IIIIIIQ"  # magic, version, seq, tracked, width, height, timestampMs
IMAGE_HEADER_SIZE = struct.calcsize(IMAGE_HEADER_FMT)
IMAGE_BGRA_SIZE = IMAGE_W * IMAGE_H * 4
IMAGE_MASK_SIZE = MASK_W * MASK_H
IMAGE_SHARED_SIZE = IMAGE_HEADER_SIZE + IMAGE_BGRA_SIZE + IMAGE_MASK_SIZE


# v1.6.1: the PC camera path gives the game a MIRRORED picture and silhouette (cv2.flip(raw, 1), like a
# user-facing camera) and a RAW skeleton. The WebApp sends raw frame + raw mask, so they are mirrored
# here to match it. (env LEGACY_MIRROR_GAME=0 turns this off; there is no setting for it.)
MIRROR_GAME_VIEW = os.environ.get('LEGACY_MIRROR_GAME', '1').strip() != '0'


def _flip_mask_horizontal(mask320):
    if not MIRROR_GAME_VIEW:
        return mask320
    # Phone WebApp preview is mirrored for the player. The Kinect10 image
    # stream consumes the shared mask in the opposite horizontal orientation,
    # so flip ONLY the visual mask here. Pose/world landmarks stay untouched.
    if mask320 is None:
        return None
    try:
        import numpy as np
        arr = np.frombuffer(mask320, dtype=np.uint8).reshape(MASK_H, MASK_W)
        return np.ascontiguousarray(arr[:, ::-1]).tobytes()
    except Exception:
        return mask320


class PhoneImageWriter:
    """Writes an (empty) BGRA frame + a 320x240 player mask so Kinect10.dll's
    existing FillFromWebcam()/SnapshotImage() path has something to read.

    Phone Sensor mode does not need to send the real camera picture back to
    the PC (the phone is the camera), so the BGRA plane is always kept
    black; only the mask (the actual silhouette shape) matters for the
    in-game preview.
    """

    def __init__(self):
        self.mm = _portable_shared_mmap(IMAGE_SHARED_NAME, IMAGE_SHARED_SIZE)
        self.seq = 0
        self.lock = threading.Lock()
        self._blank_bgra = b"\x00" * IMAGE_BGRA_SIZE
        self.write(None, False)

    def write(self, mask320, tracked, bgra=None):
        with self.lock:
            self.seq += 1
            if not (self.seq & 1):
                self.seq += 1
            ts_ms = int(time.time() * 1000)
            self.mm.seek(0)
            self.mm.write(struct.pack(
                IMAGE_HEADER_FMT,
                IMAGE_MAGIC, IMAGE_VERSION, self.seq,
                1 if tracked else 0,
                IMAGE_W, IMAGE_H, ts_ms
            ))
            if bgra is None:
                self.mm.write(self._blank_bgra)
            else:
                try:
                    import numpy as np
                    arr = np.ascontiguousarray(bgra, dtype=np.uint8)
                    if arr.shape == (IMAGE_H, IMAGE_W, 4):
                        self.mm.write(arr.tobytes())
                    else:
                        self.mm.write(self._blank_bgra)
                except Exception:
                    self.mm.write(self._blank_bgra)
            if mask320 is None:
                self.mm.write(b"\x00" * IMAGE_MASK_SIZE)
            else:
                self.mm.write(_flip_mask_horizontal(mask320))
            self.seq += 1
            self.mm.seek(8)
            self.mm.write(struct.pack('<I', self.seq))

    def close(self):
        try:
            self.mm.close()
        except Exception:
            pass



class CoachXWriter:
    """Publishes the Legacy coach-slot X offset in Kinect-space metres."""
    def __init__(self):
        self.mm = _portable_shared_mmap(COACH_SHARED_NAME, COACH_SHARED_SIZE)
        self.seq = 0
        self.lock = threading.Lock()
        self.write(0.0, False)

    def write(self, x, enabled=True):
        with self.lock:
            self.seq += 1
            if not (self.seq & 1):
                self.seq += 1
            self.mm.seek(0)
            self.mm.write(struct.pack(
                COACH_HEADER_FMT,
                COACH_MAGIC, COACH_VERSION, self.seq,
                1 if enabled else 0, float(x), int(time.time()*1000)
            ))
            self.seq += 1
            self.mm.seek(8)
            self.mm.write(struct.pack('<I', self.seq))

    def close(self):
        try:
            self.mm.close()
        except Exception:
            pass


# V10.7/V9.3 coach-slot settings retained from the older Legacy Sensor path.
COACH_CFG = {
    "camera_x_slot_tracking": True,
    "camera_x_reverse_for_coach_selection": True,
    "camera_x_range_m": 2.20,
    "camera_x_deadzone": 0.025,
    "camera_x_smoothing": 0.42,
    "coach_assist_enabled": True,
    "coach_assist_multiplier": 1.35,
    "coach_assist_max_m": 1.35,
    "slot_snap_enabled": True,
    "slot_snap_gain": 1.35,
    "slot_snap_deadzone": 0.06,
}


class CameraSpaceXTracker:
    """Exact old coach-slot X behavior, adapted to WebApp norm dictionaries."""
    LEFT_HIP = 23
    RIGHT_HIP = 24

    def __init__(self, cfg=None):
        self.cfg = dict(COACH_CFG if cfg is None else cfg)
        self.offset = 0.0
        self.valid = False

    def reset(self):
        self.offset = 0.0
        self.valid = False

    def update(self, norm):
        if norm is None or not self.cfg.get("camera_x_slot_tracking", True):
            return 0.0
        try:
            cam_x = (
                float(norm[self.LEFT_HIP].get("x", 0.5)) +
                float(norm[self.RIGHT_HIP].get("x", 0.5))
            ) * 0.5
        except Exception:
            return self.offset if self.valid else 0.0

        if self.cfg.get("camera_x_reverse_for_coach_selection", True):
            centered = 0.5 - cam_x
        else:
            centered = cam_x - 0.5

        dz = float(self.cfg.get("camera_x_deadzone", 0.025))
        if abs(centered) < dz:
            centered = 0.0
        else:
            centered = (abs(centered) - dz) * (1.0 if centered > 0 else -1.0)

        target = centered * float(self.cfg.get("camera_x_range_m", 2.20))

        if self.cfg.get("coach_assist_enabled", True):
            target *= float(self.cfg.get("coach_assist_multiplier", 1.35))
            max_m = float(self.cfg.get("coach_assist_max_m", 1.35))
            target = max(-max_m, min(max_m, target))

        alpha = max(0.05, min(1.0, float(
            self.cfg.get("camera_x_smoothing", 0.42)
        )))
        if not self.valid:
            self.offset = target
            self.valid = True
        else:
            self.offset = self.offset * (1.0 - alpha) + target * alpha
        return self.offset

# ---------------------------------------------------------------------------
# Multi-phone support (experimental). Each phone gets a slot (0..N-1).
# Slot 0 keeps feeding the proven V1 maps exactly as before; the V2 maps
# (same layout the PC camera 2-player mode uses) are only created once a
# SECOND phone joins, so single-phone use is unchanged.
# ---------------------------------------------------------------------------
# ---- v1.6.1 BETA: Party Master dancing bots (run inside the service, no network, no extra script) ----
BOT_TOKENS = set()          # tokens of bot slots (the PC party monitor hides their skeletons)
BOT_MAX = 5                 # slot 1 is always kept free for the real first player
# Faces from twarze_dla_avatarow.zip, cropped to assets/giftmachine/rewards/avatars/bot_<name>.png
BOT_FACES = (('Clementine', 'bot_clementine.png'), ('Kassy', 'bot_kassy.png'), ('Lyra', 'bot_lyra.png'),
             ('Oneeka', 'bot_oneeka.png'), ('Brandy', 'bot_brandy.png'), ('ToyNest', 'bot_toynest.png'))
_BOT_BASE = [(0,-.70,0),(-.04,-.72,0),(-.06,-.72,0),(-.08,-.71,0),(.04,-.72,0),(.06,-.72,0),(.08,-.71,0),(-.13,-.68,0),(.13,-.68,0),(-.04,-.64,-.08),(.04,-.64,-.08),(-.22,-.44,0),(.22,-.44,0),(-.36,-.17,0),(.36,-.17,0),(-.42,.06,0),(.42,.06,0),(-.44,.08,0),(.44,.08,0),(-.45,.10,0),(.45,.10,0),(-.41,.08,0),(.41,.08,0),(-.13,.02,0),(.13,.02,0),(-.14,.45,0),(.14,.45,0),(-.14,.89,0),(.14,.89,0),(-.14,.94,-.07),(.14,.94,-.07),(-.14,.96,-.14),(.14,.96,-.14)]

def _bot_pose(t, mode='dance'):
    """Synthetic MediaPipe-style pose (same math as party_dance_bot.py)."""
    import math
    beat = math.sin(t * 3.5)
    pts = []
    for i, (x, y, z) in enumerate(_BOT_BASE):
        if i in (12, 14, 16, 18, 20, 22):
            y -= .20 + .20 * math.sin(t * 4); x += .09 * math.sin(t * 2.5)
        if mode == 'dance' and i in (11, 13, 15, 17, 19, 21):
            y -= .16 + .14 * math.sin(t * 4 + math.pi)
        if mode == 'dance':
            x += .055 * beat
        pts.append([round(x, 4), round(y, 4), round(z, 4)])
    norm = [{'x': round(.5 + p[0] * .65, 4), 'y': round(.45 + p[1] * .45, 4), 'visibility': 1, 'presence': 1} for p in pts]
    return {'type': 'pose', 'world': pts, 'norm': norm}

MAX_PHONE_PLAYERS = 6          # Party Master: up to 6 phones, one slot each (needs Kinect10 V10.8+)
MULTI_V2_PLAYERS = 2           # legacy V2 map keeps its 2-body layout so an older Kinect10 still works
MULTI_V3_PLAYERS = 6           # V10.8 six-player pose map
SLOT_TIMEOUT = 2.5             # seconds without poses -> slot counts as not connected
SLOT_FREE_AFTER = 30.0         # seconds of silence before a slot can be given away
MULTI_SHARED_NAME = r"Local\LegacyWebcamKinectPoseV2"
MULTI_MAGIC = 0x3250444A
MULTI_VERSION = 2
MULTI_SHARED_SIZE = struct.calcsize(HEADER_FMT) + MULTI_V2_PLAYERS * JOINT_COUNT * struct.calcsize(JOINT_FMT)
MULTI3_SHARED_NAME = r"Local\LegacyWebcamKinectPoseV3"
MULTI3_MAGIC = 0x3350444A
MULTI3_VERSION = 3
MULTI_IMAGE_SHARED_NAME = r"Local\LegacyWebcamKinectImageV2"
MULTI_IMAGE_MAGIC = 0x32494D4A
MULTI_IMAGE_VERSION = 2


class PhoneMultiPoseWriter:
    """Same layout as SharedMultiWriter in the main app (V2 pose map).
    Default = the 2-body V2 map. PhoneMultiPoseWriter(MULTI3_SHARED_NAME, MULTI3_MAGIC,
    MULTI3_VERSION, MULTI_V3_PLAYERS) = the 6-body V3 map read by Kinect10 V10.8."""
    def __init__(self, name=MULTI_SHARED_NAME, magic=MULTI_MAGIC, version=MULTI_VERSION,
                 players=MULTI_V2_PLAYERS):
        self.players = players
        self.magic = magic
        self.version = version
        size = struct.calcsize(HEADER_FMT) + players * JOINT_COUNT * struct.calcsize(JOINT_FMT)
        self.mm = _portable_shared_mmap(name, size)
        self.seq = 0
        self.lock = threading.Lock()
        self.write([None] * players)

    def write(self, players):
        with self.lock:
            bodies = list(players[:self.players])
            while len(bodies) < self.players:
                bodies.append(None)
            tracked_mask = sum((1 << i) for i, j in enumerate(bodies) if j is not None)
            self.seq += 1
            if not (self.seq & 1):
                self.seq += 1
            self.mm.seek(0)
            self.mm.write(struct.pack(HEADER_FMT, self.magic, self.version, self.seq,
                                      tracked_mask, int(time.time() * 1000)))
            for joints in bodies:
                if joints is None:
                    for _ in range(JOINT_COUNT):
                        self.mm.write(struct.pack(JOINT_FMT, 0, 0, 0, 0))
                else:
                    for joint in joints[:JOINT_COUNT]:
                        self.mm.write(struct.pack(JOINT_FMT, *joint))
            self.seq += 1
            self.mm.seek(8)
            self.mm.write(struct.pack('<I', self.seq))

    def close(self):
        try: self.mm.close()
        except Exception: pass


class PhoneMultiImageWriter:
    """V2 image map: black BGRA + byte-valued player-index mask (0 = none, 1..6 = P1..P6)."""
    def __init__(self):
        self.mm = _portable_shared_mmap(MULTI_IMAGE_SHARED_NAME, IMAGE_SHARED_SIZE)
        self.seq = 0
        self.lock = threading.Lock()
        self._blank_bgra = b"\x00" * IMAGE_BGRA_SIZE
        self.write(None, None, 0)

    def write(self, bgra, index_mask320, tracked_mask):
        with self.lock:
            self.seq += 1
            if not (self.seq & 1):
                self.seq += 1
            self.mm.seek(0)
            self.mm.write(struct.pack(IMAGE_HEADER_FMT, MULTI_IMAGE_MAGIC, MULTI_IMAGE_VERSION, self.seq,
                                      int(tracked_mask) & 0x3F, IMAGE_W, IMAGE_H, int(time.time() * 1000)))
            ok = False
            if bgra is not None:
                try:
                    import numpy as np
                    arr = np.ascontiguousarray(bgra, dtype=np.uint8)
                    if arr.shape == (IMAGE_H, IMAGE_W, 4):
                        self.mm.write(arr.tobytes()); ok = True
                except Exception:
                    pass
            if not ok:
                self.mm.write(self._blank_bgra)
            self.mm.write(index_mask320 if index_mask320 is not None else b"\x00" * IMAGE_MASK_SIZE)
            self.seq += 1
            self.mm.seek(8)
            self.mm.write(struct.pack('<I', self.seq))

    def close(self):
        try: self.mm.close()
        except Exception: pass


def _clean_nick(nick):
    nick = ''.join(ch for ch in str(nick or '') if ch.isprintable()).strip()
    return nick[:16] or 'Player'


def _clean_avatar(name):
    """Only a plain PNG file name from assets/giftmachine/rewards/avatars is accepted."""
    name = os.path.basename(str(name or ''))
    return name if re.fullmatch(r'[A-Za-z0-9_.\-]{1,64}\.png', name) else ''


def _clean_flag(flag):
    flag = ''.join(ch for ch in str(flag or '') if ch.isprintable()).strip()
    return flag[:8]


def _find_tailscale_ip():
    """Tailscale IPv4 of this PC (100.64.0.0/10) or None. Override with LEGACY_PUBLIC_IP."""
    forced = os.environ.get('LEGACY_PUBLIC_IP', '').strip()
    cands = []
    if forced:
        cands.append(forced)
    for exe in ('tailscale', r'C:\Program Files\Tailscale\tailscale.exe', '/usr/bin/tailscale', '/usr/local/bin/tailscale'):
        try:
            out = subprocess.run([exe, 'ip', '-4'], capture_output=True, text=True, timeout=3).stdout
            cands += out.split()
            if out.strip():
                break
        except Exception:
            continue
    net = ipaddress.ip_network('100.64.0.0/10')
    for c in cands:
        try:
            a = ipaddress.ip_address(c.strip())
            if forced and c == forced:
                return str(a)
            if a in net:
                return str(a)
        except Exception:
            continue
    return None


def _tailscale_exes():
    return ('tailscale', r'C:\Program Files\Tailscale\tailscale.exe', '/usr/bin/tailscale', '/usr/local/bin/tailscale')


def _tailscale_run(args, timeout=60):
    """Run the tailscale CLI (no console window on Windows). Returns (ok, stdout, stderr)."""
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0
    for exe in _tailscale_exes():
        try:
            r = subprocess.run([exe] + list(args), capture_output=True, text=True, timeout=timeout, creationflags=flags)
            return r.returncode == 0, r.stdout, r.stderr
        except Exception:
            continue
    return False, '', 'tailscale not found'


def _find_tailscale_dns():
    """MagicDNS name of this PC (e.g. pc.tail1234.ts.net) or None."""
    try:
        ok, out, _ = _tailscale_run(['status', '--json'], timeout=8)
        if not ok:
            return None
        j = json.loads(out)
        # CertDomains = names Tailscale will actually issue a certificate for (most reliable).
        for d in (j.get('CertDomains') or []):
            d = (d or '').strip().rstrip('.')
            if d.endswith('.ts.net'):
                return d
        name = (j.get('Self') or {}).get('DNSName', '') or ''
        name = name.strip().rstrip('.')
        return name if name.endswith('.ts.net') else None
    except Exception:
        return None


def _decode_frame(frame_b64):
    """Base64 JPEG/PNG from the iPhone -> fixed 640x480 BGRA frame."""
    if not frame_b64:
        return None
    try:
        import base64
        import numpy as np
        import cv2
        raw=base64.b64decode(frame_b64)
        arr=np.frombuffer(raw,dtype=np.uint8)
        bgr=cv2.imdecode(arr,cv2.IMREAD_COLOR)
        if bgr is None:
            return None
        if bgr.shape[1] != IMAGE_W or bgr.shape[0] != IMAGE_H:
            bgr=cv2.resize(bgr,(IMAGE_W,IMAGE_H),interpolation=cv2.INTER_LINEAR)
        return cv2.cvtColor(bgr,cv2.COLOR_BGR2BGRA)
    except Exception as e:
        print('[PHONE SENSOR] frame decode warning:',e)
        return None

def _decode_mask(mask_b64, mask_w, mask_h):
    """Base64 -> raw 320x240x1 bytes matching MASK_W x MASK_H, or None."""
    if not mask_b64:
        return None
    try:
        import base64
        raw = base64.b64decode(mask_b64)
        if int(mask_w) == MASK_W and int(mask_h) == MASK_H and len(raw) == IMAGE_MASK_SIZE:
            return raw
        # Defensive resize path in case the phone ever sends a different
        # resolution (e.g. a future WebApp build) - avoid corrupting the
        # shared memory layout, which Kinect10.dll assumes is fixed-size.
        import numpy as np
        arr = np.frombuffer(raw, dtype=np.uint8).reshape(int(mask_h), int(mask_w))
        if arr.shape != (MASK_H, MASK_W):
            try:
                import cv2
                arr = cv2.resize(arr, (MASK_W, MASK_H), interpolation=cv2.INTER_NEAREST)
            except Exception:
                return None
        return arr.tobytes()
    except Exception as e:
        print('[PHONE SENSOR] mask decode warning:', e)
        return None

class PhoneSharedWriter:
    def __init__(self):
        self.mm = _portable_shared_mmap(SHARED_NAME, SHARED_SIZE)
        self.seq = 0
        self.lock = threading.Lock()
        self.write(None)
    def write(self, joints):
        with self.lock:
            tracked = 1 if joints is not None else 0
            self.seq += 1
            if not (self.seq & 1): self.seq += 1
            self.mm.seek(0)
            self.mm.write(struct.pack(HEADER_FMT, MAGIC, VERSION, self.seq, tracked, int(time.time()*1000)))
            if joints is None:
                joints = [(0.0,0.0,0.0,0.0)] * JOINT_COUNT
            for j in joints[:JOINT_COUNT]:
                self.mm.write(struct.pack(JOINT_FMT, *j))
            self.seq += 1
            self.mm.seek(8)
            self.mm.write(struct.pack('<I', self.seq))
    def close(self):
        try: self.mm.close()
        except Exception: pass

def _avg(a,b): return tuple((a[i]+b[i])*0.5 for i in range(4))
def _lerp(a,b,t): return tuple(a[i]+(b[i]-a[i])*t for i in range(4))

def _raw_kinect(world, norm):
    if not isinstance(world,list) or not isinstance(norm,list) or len(world)<33 or len(norm)<33: return None
    def p(i):
        w=world[i]; n=norm[i]
        c=min(float(n.get('visibility',1)), float(n.get('presence',1)))
        return (float(w[0]),float(w[1]),float(w[2]),max(0,min(1,c)))
    lh,rh,ls,rs=p(23),p(24),p(11),p(12)
    hip=_avg(lh,rh); sh=_avg(ls,rs); spine=_lerp(hip,sh,.52)
    ear=_avg(p(7),p(8)); nose=p(0)
    head=((ear[0]+nose[0])*.5,(ear[1]+nose[1])*.5,(ear[2]+nose[2])*.5,min(ear[3],nose[3]))
    return [hip,spine,sh,head,ls,p(13),p(15),p(19),rs,p(14),p(16),p(20),lh,p(25),p(27),p(31),rh,p(26),p(28),p(32)]

def _shift_mask(mask, px):
    try:
        import numpy as np
        a = np.frombuffer(mask, dtype=np.uint8).reshape(MASK_H, MASK_W)
        out = np.zeros_like(a)
        if px > 0:
            out[:, px:] = a[:, :-px]
        elif px < 0:
            out[:, :px] = a[:, -px:]
        else:
            out = a.copy()
        return out.tobytes()
    except Exception:
        return mask


def _synth_mask(world, px):
    """Simple body silhouette (so the game sees a depth 'player' for every bot)."""
    try:
        import numpy as np
        import cv2
        m = np.zeros((MASK_H, MASK_W), dtype=np.uint8)
        pt = lambda i: (int(160 + world[i][0] * 110 + px), int(120 + world[i][1] * 85))
        for a, b in ((11,12),(11,13),(13,15),(12,14),(14,16),(11,23),(12,24),(23,24),(23,25),(25,27),(24,26),(26,28)):
            cv2.line(m, pt(a), pt(b), 255, 14)
        cv2.circle(m, pt(0), 15, 255, -1)
        return m.tobytes()
    except Exception:
        return None


_BOT_OFFSETS = (0.6, -0.6, 1.2, -1.2, 1.8)    # metres: every bot stands at its own place
# Rivalry: every bot has its own skill (timing delay, wobble, and now and then a slip) so they score
# a bit worse than the real player: (delay s, noise m, slips per second)
# LS_W9_RIVALRY_PRESETS: five unique skills per difficulty; (delay sec, metres wobble, slip events/sec).
# Longer delay makes it easier to beat a bot, while Hard imitates P1 more closely.
# These are intentionally varied across bots; a shuffled skill tier is assigned on join.
_BOT_SKILL_PRESETS = {
    'easy': ((.78, .017, .30), (.91, .020, .39), (1.05, .023, .47), (1.19, .027, .55), (1.32, .030, .64)),
    'medium': ((.34, .008, .08), (.42, .010, .11), (.50, .012, .15), (.60, .014, .20), (.69, .017, .26)),
    'hard': ((.12, .003, .015), (.16, .004, .023), (.19, .005, .035), (.23, .006, .045), (.27, .007, .060)),
}
_BOT_SKILL = _BOT_SKILL_PRESETS['medium']  # compatibility with existing tier/shuffle logic

def bot_skill_for(difficulty, tier):
    return _BOT_SKILL_PRESETS.get(str(difficulty or 'medium').lower(), _BOT_SKILL)[int(tier) % BOT_MAX]



_BADGE_R = 44
_FACE_CACHE = {}


def _portraits_on():
    """Round bot portraits in the game picture are OFF by default. set LEGACY_BOT_PORTRAITS=1 to enable them
    (needs the bot_*.png files; folder can be set with LEGACY_ASSETS_DIR)."""
    return os.environ.get('LEGACY_BOT_PORTRAITS', '0').strip() == '1'


def _bot_badge_xy(idx):
    """Where the bot's portrait sits in the final 640x480 game picture."""
    off = _BOT_OFFSETS[(idx - 1) % len(_BOT_OFFSETS)]
    return int(320 + off * 150), 130


def _bot_face(avatar):
    import numpy as np
    import cv2
    img = _FACE_CACHE.get(avatar)
    if img is not None:
        return img
    d = _BADGE_R * 2
    try:
        raw = None
        base = os.path.dirname(os.path.abspath(__file__))
        for root in (os.environ.get('LEGACY_ASSETS_DIR', ''), os.path.join(base, 'assets'), os.path.join(os.getcwd(), 'assets')):
            if not root:
                continue
            p = os.path.join(root, 'giftmachine', 'rewards', 'avatars', avatar)
            if os.path.isfile(p):
                raw = cv2.imread(p, cv2.IMREAD_UNCHANGED)
                break
        if raw is not None:
            if raw.ndim == 2:
                raw = cv2.cvtColor(raw, cv2.COLOR_GRAY2BGR)
            if raw.shape[2] == 3:
                raw = cv2.cvtColor(raw, cv2.COLOR_BGR2BGRA)
            img = cv2.resize(raw, (d, d), interpolation=cv2.INTER_AREA)
    except Exception:
        img = None
    if img is None:
        img = np.zeros((d, d, 4), np.uint8)
        img[:] = (180, 60, 200, 255)
    yy, xx = np.ogrid[:d, :d]
    circ = ((xx - d / 2.0) ** 2 + (yy - d / 2.0) ** 2) <= (d / 2.0 - 3) ** 2
    img[:, :, 3] = np.minimum(img[:, :, 3], np.where(circ, 255, 0).astype(np.uint8))
    _FACE_CACHE[avatar] = img
    return img


def _draw_bot_badges(frame, bots):
    """Paint round bot portraits into the BGRA game picture (the game cuts its player PiPs out of it)."""
    import numpy as np
    import cv2
    out = frame.copy() if frame is not None else np.full((IMAGE_H, IMAGE_W, 4), (40, 28, 24, 255), np.uint8)
    for idx, avatar in bots:
        cx, cy = _bot_badge_xy(idx)
        face = _bot_face(avatar)
        d = face.shape[0]
        x0, y0 = cx - d // 2, cy - d // 2
        x1, y1 = min(IMAGE_W, x0 + d), min(IMAGE_H, y0 + d)
        fx0, fy0 = max(0, -x0), max(0, -y0)
        x0, y0 = max(0, x0), max(0, y0)
        if x1 <= x0 or y1 <= y0:
            continue
        f = face[fy0:fy0 + (y1 - y0), fx0:fx0 + (x1 - x0)]
        a = f[:, :, 3:4].astype(np.float32) / 255.0
        reg = out[y0:y1, x0:x1]
        reg[:, :, :3] = (f[:, :, :3].astype(np.float32) * a + reg[:, :, :3].astype(np.float32) * (1 - a)).astype(np.uint8)
        reg[:, :, 3] = 255
        cv2.circle(out, (cx, cy), _BADGE_R, (255, 255, 255, 255), 4)
    return out


def _bot_badge_mask(idx):
    """Player-index silhouette of a bot = a disc exactly under its portrait (pre-flipped, the writers mirror masks)."""
    if not _portraits_on():
        return _bot_blob(idx)               # default: only a tiny hidden marker, no visible body
    try:
        import numpy as np
        import cv2
        cx, cy = _bot_badge_xy(idx)
        mx, my = cx // 2, cy // 2
        if MIRROR_GAME_VIEW:
            mx = MASK_W - 1 - mx
        m = np.zeros((MASK_H, MASK_W), dtype=np.uint8)
        cv2.circle(m, (mx, my), _BADGE_R // 2, 255, -1)
        return m.tobytes()
    except Exception:
        return None


def _bot_blob(k):
    """Bots are NOT drawn in the game picture: their 'player' in the depth image is only a tiny
    8x8 marker at the bottom edge (so the game still detects them as a dancer, but nobody sees a body).
    env LEGACY_BOT_BLOB=0 -> no marker at all."""
    try:
        n = int(os.environ.get('LEGACY_BOT_BLOB', '8'))
        if n <= 0:
            return None
        import numpy as np
        m = np.zeros((MASK_H, MASK_W), dtype=np.uint8)
        x = 6 + k * (n + 4)
        m[MASK_H - n - 2:MASK_H - 2, x:x + n] = 255
        return m.tobytes()
    except Exception:
        return None

WEBAPP_REMOTE_URL = os.environ.get('LEGACY_WEBAPP_URL', '').strip()
if WEBAPP_REMOTE_URL.lower() == 'local':
    WEBAPP_REMOTE_URL = ''


_FW_RULES = (('Legacy Sensor HTTPS 8766', '8766'), ('Legacy Sensor WSS 8765', '8765'))
_fw_checked = False

def _fw_dir():
    d = os.path.join(os.environ.get('LOCALAPPDATA', '') or os.path.expanduser('~'), 'LegacySensorByItsVexor')
    try: os.makedirs(d, exist_ok=True)
    except Exception: pass
    return d

def _fw_log(msg):
    try:
        with open(os.path.join(_fw_dir(), 'phone_fw.log'), 'a', encoding='utf-8') as f:
            f.write(time.strftime('%Y-%m-%d %H:%M:%S ') + msg + '\n')
    except Exception:
        pass
    try: print('[PHONE SENSOR][firewall]', msg)
    except Exception: pass

def _ensure_firewall_rules():
    """v1.6.1 FIX: Windows Firewall silently drops phone connections to this PC (TCP 8766 page / 8765 WSS), so the QR
    page never loads on the phone. The app opens its own ports + its own program, LOCAL SUBNET ONLY, and removes inbound
    BLOCK rules Windows created for this very program (a block rule beats every allow rule). Checks first (no admin
    needed) and asks for ONE Windows UAC prompt only when something is missing. Log: %LOCALAPPDATA%\\LegacySensorByItsVexor\\phone_fw.log.
    Never raises; no-op off Windows."""
    global _fw_checked
    if os.name != 'nt' or _fw_checked:
        return
    _fw_checked = True
    try:
        import ctypes, hashlib, sys as _sys
        NOWIN = 0x08000000  # CREATE_NO_WINDOW
        exe = os.path.abspath(_sys.executable)
        app_rule = 'Legacy Sensor App ' + hashlib.md5(exe.lower().encode('utf-8', 'ignore')).hexdigest()[:8]

        def rule_exists(nm):
            r = subprocess.run(['netsh', 'advfirewall', 'firewall', 'show', 'rule', 'name=' + nm],
                               stdin=subprocess.DEVNULL, capture_output=True, creationflags=NOWIN, timeout=20)
            return r.returncode == 0

        missing_ports = [(nm, port) for nm, port in _FW_RULES if not rule_exists(nm)]
        app_missing = not rule_exists(app_rule)
        if not missing_ports and not app_missing:
            _fw_log('firewall rules already present - nothing to do (%s)' % app_rule)
            return

        def q(x): return "'" + str(x).replace("'", "''") + "'"
        logp = os.path.join(_fw_dir(), 'phone_fw.log')
        ps = ["$ErrorActionPreference = 'SilentlyContinue'",
              "$exe = %s" % q(exe), "$log = %s" % q(logp), "$removed = 0",
              # a BLOCK rule for this program overrides all allow rules -> remove those (only for this exact program)
              "Get-NetFirewallRule -Direction Inbound -Action Block | ForEach-Object { $p = ($_ | Get-NetFirewallApplicationFilter).Program; "
              "if ($p -and ($p -ieq $exe)) { Remove-NetFirewallRule -Name $_.Name; $removed++ } }"]
        for nm, port in _FW_RULES:
            ps.append("Remove-NetFirewallRule -DisplayName %s" % q(nm))
            ps.append("New-NetFirewallRule -DisplayName %s -Direction Inbound -Action Allow -Protocol TCP -LocalPort %s "
                      "-RemoteAddress LocalSubnet -Profile Any | Out-Null" % (q(nm), port))
        ps.append("Remove-NetFirewallRule -DisplayName %s" % q(app_rule))
        ps.append("New-NetFirewallRule -DisplayName %s -Direction Inbound -Action Allow -Program $exe -Protocol TCP "
                  "-RemoteAddress LocalSubnet -Profile Any | Out-Null" % q(app_rule))
        ps.append("Add-Content -Path $log -Value ((Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + ' firewall script finished: removed ' + $removed + ' block rule(s), allow rules set for ports 8765/8766 and ' + $exe)")
        script = os.path.join(_fw_dir(), 'phone_fw_setup.ps1')
        with open(script, 'w', encoding='utf-8-sig') as f:
            f.write('\r\n'.join(ps) + '\r\n')
        args = '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%s"' % script
        try: is_admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception: is_admin = False
        if is_admin:
            subprocess.run(['powershell.exe'] + args.split(' ')[:-2] + ['-File', script], stdin=subprocess.DEVNULL,
                           capture_output=True, creationflags=NOWIN, timeout=90)
            _fw_log('firewall script run directly (administrator)')
        else:
            rc = ctypes.windll.shell32.ShellExecuteW(None, 'runas', 'powershell.exe', args, None, 0)   # one UAC prompt
            _fw_log('UAC prompt requested (ShellExecute result %s; >32 = started, 5 = declined)' % rc)
    except Exception as e:
        _fw_log('firewall rule step failed: %r' % (e,))


class PhoneSensorService:
    def __init__(self, web_root):
        self.web_root = os.path.abspath(web_root)
        self.writer = PhoneSharedWriter()
        self.image_writer = PhoneImageWriter()
        self.coach_writer = CoachXWriter()
        self.coach_tracker = CameraSpaceXTracker()
        self.httpd = None
        self.ws_loop = None
        self.ws_server = None
        self.http_thread = None
        self.ws_thread = None
        self.client_count = 0
        self.last_joints = None
        self.last_norm = None    # raw iPhone landmarks (for motion menu)
        self.last_world = None
        self.last_bgra = None
        self.last_fps = 0.0
        self._count = 0
        self._last_fps_t = time.perf_counter()
        self.last_seen = 0.0
        self.last_transport = ''
        self.lock = threading.RLock()
        self.slots = [self._empty_slot() for _ in range(MAX_PHONE_PLAYERS)]
        self.multi_writer = None
        self.multi6_writer = None
        self.multi_image_writer = None
        self._multi_alive_mask = 0
        self.party_code = None
        self.bot_difficulty = 'medium'  # LS_W9_RIVALRY_PRESETS default; changes also affect active bots
        self.tailscale_ip = None
        self.remote_url = None
        self._stopped = threading.Event()
        self._started = False
        self.ip = self._get_ip()
        self.http_port = 8766
        self.ws_port = 8765
        self.cert = os.path.join(self.web_root,'phone_cert.pem')
        self.key = os.path.join(self.web_root,'phone_key.pem')
        # Trusted HTTPS certificate issued by Tailscale (no browser warning for friends).
        self.ts_host = None
        self.ts_cert = os.path.join(self.web_root,'tailscale_cert.pem')
        self.ts_key = os.path.join(self.web_root,'tailscale_key.pem')

    # ---- multi-phone slots -------------------------------------------------
    @staticmethod
    def _empty_slot():
        return {'token': None, 'nick': '', 'avatar': '', 'flag': '', 'joined_at': 0.0, 'last_seen': 0.0,
                'joints': None, 'norm': None, 'world': None, 'mask': None,
                'fps': 0.0, '_fps_n': 0, '_fps_t': time.perf_counter()}

    def _slot_alive(self, i, now=None):
        now = time.perf_counter() if now is None else now
        s = self.slots[i]
        return s['joints'] is not None and (now - s['last_seen']) < SLOT_TIMEOUT

    def join(self, nick='', token=None, avatar='', flag='', code=None, bot=False):
        """Give a phone a slot. Returns (slot, token) or (None, error).
        v1.6.1: bot=True (Party Master dancing bots) may only take a COMPLETELY EMPTY slot 2..6 and
        and slot 1 always stays free for the first real player - a bot never becomes P1 and never replaces anyone."""
        nick = _clean_nick(nick); avatar = _clean_avatar(avatar); flag = _clean_flag(flag)
        with self.lock:
            now = time.perf_counter()
            if token:
                for i, s in enumerate(self.slots):
                    if s['token'] == token:
                        s.update({'nick': nick, 'avatar': avatar, 'flag': flag})
                        return i, token
            if self.party_code and str(code or '').strip().upper() != self.party_code:
                return None, ('party code required' if not code else 'wrong party code')
            for i, s in enumerate(self.slots):
                if bot and (i == 0 or s['token'] is not None):
                    continue
                idle = now - max(s['last_seen'], s['joined_at'])
                if s['token'] is None or idle > SLOT_FREE_AFTER:
                    self.slots[i] = self._empty_slot()
                    self.slots[i].update({'token': secrets.token_hex(8), 'nick': nick, 'avatar': avatar, 'flag': flag, 'joined_at': now})
                    if i >= 1:
                        self._ensure_multi()
                    print(f'[PHONE SENSOR] {nick} joined as Player {i+1}')
                    return i, self.slots[i]['token']
        return None, 'lobby full'

    # ---- v1.6.1 BETA: dancing bots -------------------------------------------
    def set_bot_difficulty(self, value):
        # Applies to already-running bots on their next pose update; never touches real player slots.
        level = str(value or '').strip().lower()
        if level not in _BOT_SKILL_PRESETS:
            return False, 'Unknown bot difficulty'
        with self.lock:
            self.bot_difficulty = level
        return True, 'Bot difficulty: ' + level.title() + ' to Beat'

    def bot_count(self):
        return sum(1 for t in list(BOT_TOKENS) if any(sl['token'] == t for sl in self.slots))

    def add_bot(self):
        """One click: a dancing bot takes the next empty slot (2..6). Returns (ok, message)."""
        with self.lock:
            if not self.party_code:
                return False, 'Create the party first.'
            if self.bot_count() >= BOT_MAX:
                return False, 'Maximum %d bots.' % BOT_MAX
            n = getattr(self, '_bot_serial', 0) + 1
            self._bot_serial = n
            face_name, face_png = BOT_FACES[(n - 1) % len(BOT_FACES)]
            slot, tok = self.join('BOT ' + face_name, None, face_png,
                                  '\U0001F916', self.party_code, bot=True)
            if slot is None:
                return False, ('All slots are taken.' if tok == 'lobby full' else str(tok))
            BOT_TOKENS.add(tok)
            if getattr(self, '_bot_order', None) is None:           # who is better changes every party
                import random
                self._bot_order = list(range(len(_BOT_SKILL)))
                random.shuffle(self._bot_order)
            tier = self._bot_order[(n - 1) % len(self._bot_order)]
            if not hasattr(self, '_bot_stops'):
                self._bot_stops = {}
            stop = threading.Event()
            self._bot_stops[tok] = stop
        threading.Thread(target=self._bot_loop, args=(tok, stop, n, tier), daemon=True).start()
        wt = getattr(self, '_bot_writer_t', None)
        if wt is None or not wt.is_alive():
            self._bot_writer_t = threading.Thread(target=self._bot_writer_loop, daemon=True)
            self._bot_writer_t.start()
        return True, 'BOT %s joined as Player %d - it only dances.' % (face_name, slot + 1)

    def _frame_with_bots(self, frame):
        """Camera picture + round bot portraits (cached; recomputed only when the frame or the bots change)."""
        try:
            if not _portraits_on():
                return frame
            bots = [(i, sl.get('avatar') or '') for i, sl in enumerate(self.slots) if i >= 1 and sl['token'] in BOT_TOKENS]
            if not bots:
                return frame
            key = (id(frame) if frame is not None else 0, tuple(bots))
            c = getattr(self, '_bot_comp', None)
            if c and c[0] == key:
                return c[1]
            out = _draw_bot_badges(frame, bots)
            self._bot_comp = (key, out, frame)
            return out
        except Exception as e:
            print('[PHONE SENSOR] bot portraits warning:', e)
            return frame

    def _bot_writer_loop(self):
        while not self._stopped.is_set() and BOT_TOKENS:
            try:
                with self.lock:
                    self._write_multi()
            except Exception as e:
                print('[PHONE SENSOR] bot writer warning:', e)
            time.sleep(1.0 / 20)

    def _bot_loop(self, tok, stop, n, tier=None):
        """Bots copy the real Player 1 with their own skill level (delay + wobble + occasional slips),
        so they dance well but a bit worse than the player. They have no visible body in the game
        picture (tiny marker only). Without Player 1 they do a synthetic dance."""
        import random
        rnd = random.Random(n * 977)
        mode = ('dance', 'wave', 'dance')[(n - 1) % 3]
        t0 = time.monotonic() - n * 0.7
        tier_index = (tier if tier is not None else n - 1) % BOT_MAX
        phase = rnd.uniform(0, 6.28)
        slip_until = 0.0
        frozen = None
        while not stop.is_set() and not self._stopped.is_set():
            tick = time.monotonic()
            try:
                with self.lock:
                    idx = next((i for i, sl in enumerate(self.slots) if sl['token'] == tok), None)
                    hist = list(getattr(self, '_p1_hist', None) or ())
                    p1_alive = self._slot_alive(0, time.perf_counter())
                    difficulty = getattr(self, 'bot_difficulty', 'medium')
                base_delay, noise, slips = bot_skill_for(difficulty, tier_index)
                if idx is None:
                    break
                off = _BOT_OFFSETS[(idx - 1) % len(_BOT_OFFSETS)]
                joints = None
                nowp = time.perf_counter()
                if nowp < slip_until and frozen is not None:
                    joints = frozen                                  # a slip: the bot loses the beat for a moment
                elif p1_alive and hist and (nowp - hist[-1][0]) < 0.5:
                    # the 'form' of a bot drifts: sometimes a bit tighter, sometimes sloppier (like a real player)
                    import math
                    # Small per-bot variation, much smaller than the difficulty gap.
                    variation = {'easy': .055, 'medium': .040, 'hard': .022}.get(difficulty, .040)
                    delay = max(.08, base_delay + variation * math.sin(tick / (5.0 + n) + phase) + rnd.uniform(-.016, .016))
                    sample = hist[0]
                    for h in reversed(hist):
                        if h[0] <= nowp - delay:
                            sample = h
                            break
                    pj = sample[1]
                    if pj:
                        joints = [(x + off + rnd.uniform(-noise, noise), y + rnd.uniform(-noise, noise), z, c)
                                  for (x, y, z, c) in pj]
                        if slips and rnd.random() < slips / 30.0:
                            frozen = joints
                            slip_until = nowp + rnd.uniform(0.35, 0.7)
                if joints is None:
                    pkt = _bot_pose(tick - t0, mode)
                    j = _raw_kinect(pkt['world'], pkt['norm'])
                    joints = [(x + off, y, z, c) for (x, y, z, c) in j]
                with self.lock:
                    idx = next((i for i, sl in enumerate(self.slots) if sl['token'] == tok), None)
                    if idx is None:
                        break
                    self.slots[idx].update({'joints': joints, 'norm': None, 'world': None,
                                            'mask': _bot_badge_mask(idx), 'last_seen': time.perf_counter()})
            except Exception as e:
                print('[PHONE SENSOR] bot stopped:', e)
                break
            stop.wait(max(0.0, 1.0 / 30 - (time.monotonic() - tick)))
        BOT_TOKENS.discard(tok)

    def remove_bots(self):
        stops = getattr(self, '_bot_stops', {})
        toks = list(stops.keys())
        for t in toks:
            stops[t].set()
        self._bot_stops = {}
        self._bot_order = None
        self._bot_serial = 0
        for t in toks:
            self.release(t)
        return len(toks)

    def release(self, token):
        """v1.6.1: free the slot of a bot that left (never touches slot 1 / real players)."""
        with self.lock:
            for i, sl in enumerate(self.slots):
                if i >= 1 and token and sl['token'] == token:
                    self.slots[i] = self._empty_slot()
            if self.multi_writer is not None:
                self._write_multi()

    def players_summary(self):
        with self.lock:
            now = time.perf_counter()
            return [{'slot': i, 'player': i + 1, 'nick': s['nick'], 'avatar': s['avatar'], 'flag': s['flag'],
                     'joined': s['token'] is not None, 'connected': self._slot_alive(i, now),
                     'fps': round(s.get('fps', 0.0), 1) if self._slot_alive(i, now) else 0.0,
                     'age_ms': int((now - s['last_seen']) * 1000) if s['last_seen'] else None}
                    for i, s in enumerate(self.slots)]

    # ---- Party Master ------------------------------------------------------
    def create_party(self):
        """Start a party: phones must now join with this code. Frees every slot."""
        alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'   # no 0/O/1/I
        self.remove_bots()
        with self.lock:
            self.party_code = ''.join(secrets.choice(alphabet) for _ in range(6))
            self.slots = [self._empty_slot() for _ in range(MAX_PHONE_PLAYERS)]
            if self.multi_writer is not None:
                self._write_multi()
        print('[PHONE SENSOR] Party created, code:', self.party_code)
        return self.party_code

    def close_party(self):
        self.remove_bots()
        with self.lock:
            self.party_code = None
            self.slots = [self._empty_slot() for _ in range(MAX_PHONE_PLAYERS)]
            if self.multi_writer is not None:
                self._write_multi()
        print('[PHONE SENSOR] Party closed')

    def party_url(self, host=None):
        """Join link. Opens THIS PC first (so the phone accepts its certificate), which then
        forwards to the web app with the same parameters, including the party code."""
        host = host or self.ip
        if self.ts_host and self.tailscale_ip and host == self.tailscale_ip:
            host = self.ts_host  # trusted Tailscale certificate -> friends see no warning
        url = (f'https://{host}:{self.http_port}/webapp.html?bridge={host}&bridgePort={self.ws_port}'
               f'&httpPort={self.http_port}&return=https%3A%2F%2Fitsvexor.github.io%2FLegacySensor%2F')
        if self.party_code:
            url += '&party=' + self.party_code
        return _ls_w3_url(url)

    def _ensure_multi(self):
        if self.multi_writer is not None:
            return
        try:
            self.multi_writer = PhoneMultiPoseWriter()
            self.multi6_writer = PhoneMultiPoseWriter(MULTI3_SHARED_NAME, MULTI3_MAGIC,
                                                      MULTI3_VERSION, MULTI_V3_PLAYERS)
            self.multi_image_writer = PhoneMultiImageWriter()
            print('[PHONE SENSOR] 2nd phone joined: V2 + six-player V3 maps enabled')
        except Exception as e:
            self.multi_writer = None; self.multi6_writer = None; self.multi_image_writer = None
            print('[PHONE SENSOR] could not create V2 maps:', e)

    def _write_multi(self):
        """Caller holds self.lock. Writes all slots to the V3 (6 bodies) + V2 (first 2) pose maps and the image map."""
        if self.multi_writer is None:
            return
        now = time.perf_counter()
        bodies, alive = [], 0
        label = None
        try:
            import numpy as np
            label = np.zeros((MASK_H, MASK_W), dtype=np.uint8)
        except Exception:
            pass
        for i, s in enumerate(self.slots):
            if self._slot_alive(i, now):
                bodies.append(s['joints']); alive |= (1 << i)
                if label is not None and s['mask'] is not None and len(s['mask']) == IMAGE_MASK_SIZE:
                    m = np.frombuffer(s['mask'], dtype=np.uint8).reshape(MASK_H, MASK_W)
                    # Same horizontal flip as the single-phone path (_flip_mask_horizontal):
                    # Kinect10 reads the shared mask in the opposite orientation, so without
                    # this the in-game silhouette was mirrored whenever a party was running.
                    label[(m[:, ::-1] if MIRROR_GAME_VIEW else m) > 0] = i + 1
            else:
                bodies.append(None)
        self._multi_alive_mask = alive
        self.multi_writer.write(bodies[:MULTI_V2_PLAYERS])
        if self.multi6_writer is not None:
            self.multi6_writer.write(bodies)
        if self.multi_image_writer is not None:
            self.multi_image_writer.write(self._frame_with_bots(self.last_bgra), label.tobytes() if label is not None else None, alive)

    def _reaper_loop(self):
        while not self._stopped.is_set():
            time.sleep(0.5)
            try:
                with self.lock:
                    if self.multi_writer is None:
                        continue
                    now = time.perf_counter()
                    alive = sum((1 << i) for i in range(len(self.slots)) if self._slot_alive(i, now))
                    if alive != self._multi_alive_mask:
                        self._write_multi()
            except Exception as e:
                print('[PHONE SENSOR] reaper warning:', e)

    def _handle_pose(self, data, transport, bound_token=None):
        """One pose packet from any phone (HTTP or WSS). Raises ValueError on bad input."""
        token = data.get('token') or bound_token
        idx = 0
        if self.party_code and not token:
            raise ValueError('join the party first - rejoin')
        if token:
            with self.lock:
                idx = next((i for i, s in enumerate(self.slots) if s['token'] == token), None)
            if idx is None:
                raise ValueError('unknown token - rejoin')
        joints = _raw_kinect(data.get('world'), data.get('norm'))
        if not joints:
            raise ValueError('invalid pose')
        norm_use = data.get('norm')
        mask = _decode_mask(data.get('mask'), data.get('maskW', MASK_W), data.get('maskH', MASK_H))
        frame = _decode_frame(data.get('frame')) if idx == 0 else None
        if MIRROR_GAME_VIEW and frame is not None:      # game picture mirrored like the PC camera path
            try:
                import numpy as np
                frame = np.ascontiguousarray(frame[:, ::-1])
            except Exception:
                pass
        with self.lock:
            now = time.perf_counter()
            s = self.slots[idx]
            if mask is None:
                mask = s.get('mask')          # phone sends the silhouette every 2nd frame only
            s.update({'joints': joints, 'norm': norm_use, 'world': data.get('world'),
                      'mask': mask, 'last_seen': now})
            s['_fps_n'] = s.get('_fps_n', 0) + 1
            _elapsed = now - s.get('_fps_t', now)
            if _elapsed >= 1.0:
                s['fps'] = s['_fps_n'] / _elapsed
                s['_fps_n'] = 0
                s['_fps_t'] = now
            if idx == 0:
                coach_x = self.coach_tracker.update(norm_use)
                self.coach_writer.write(coach_x, True)
                self.last_joints = joints; self.last_norm = norm_use; self.last_world = data.get('world')
                if transport != 'BOT':
                    from collections import deque
                    if getattr(self, '_p1_hist', None) is None:
                        self._p1_hist = deque(maxlen=90)
                    self._p1_hist.append((now, joints, mask))
                self.writer.write(joints)
                if frame is not None:
                    self.last_bgra = frame
                self.image_writer.write(mask, True, self._frame_with_bots(self.last_bgra))
            if transport == 'BOT':
                return                      # bots: slot data only; _bot_writer_loop writes the maps at 20 Hz
            self.last_seen = now
            self.last_transport = transport
            if transport == 'HTTP':
                self.client_count = max(self.client_count, 1)
            self._count += 1
            if now - self._last_fps_t >= 1:
                self.last_fps = self._count / (now - self._last_fps_t); self._count = 0; self._last_fps_t = now
            self._write_multi()

    @staticmethod
    def _get_ip():
        s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
        try:
            s.connect(('8.8.8.8',80)); return s.getsockname()[0]
        except Exception: return '127.0.0.1'
        finally: s.close()

    def _ensure_cert(self):
        if os.path.exists(self.cert) and os.path.exists(self.key):
            if not self.tailscale_ip: return
            try:
                from cryptography import x509
                c0 = x509.load_pem_x509_certificate(Path(self.cert).read_bytes())
                san = c0.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
                if ipaddress.ip_address(self.tailscale_ip) in san.get_values_for_type(x509.IPAddress): return
            except Exception:
                pass  # cannot verify -> regenerate below
        from cryptography import x509
        from cryptography.x509.oid import NameOID
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.hazmat.primitives.serialization import Encoding, PrivateFormat, NoEncryption
        k=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,self.ip)])
        c=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(k.public_key())
           .serial_number(x509.random_serial_number()).not_valid_before(datetime.utcnow()-timedelta(minutes=1))
           .not_valid_after(datetime.utcnow()+timedelta(days=30))
           .add_extension(x509.SubjectAlternativeName([x509.DNSName('localhost'),x509.IPAddress(ipaddress.ip_address(self.ip))]+([x509.IPAddress(ipaddress.ip_address(self.tailscale_ip))] if self.tailscale_ip and self.tailscale_ip!=self.ip else [])),critical=False)
           .sign(k,hashes.SHA256()))
        Path(self.cert).write_bytes(c.public_bytes(Encoding.PEM))
        Path(self.key).write_bytes(k.private_bytes(Encoding.PEM,PrivateFormat.TraditionalOpenSSL,NoEncryption()))

    def _ensure_tailscale_cert(self):
        """Ask Tailscale for a real HTTPS certificate for this PC's MagicDNS name.
        Needs 'MagicDNS' + 'HTTPS Certificates' enabled in the Tailscale admin DNS page.
        On any failure we silently keep the old self-signed certificate (same-Wi-Fi keeps working)."""
        self.ts_host = None
        if not self.tailscale_ip:
            return
        name = _find_tailscale_dns()
        if not name:
            print('[PHONE SENSOR] Tailscale MagicDNS name not found - using self-signed certificate')
            return
        ok, _, err = _tailscale_run(['cert', '--cert-file', self.ts_cert, '--key-file', self.ts_key, name], timeout=90)
        if not ok:
            # Tailscale tells us the valid name: 'must be one of ["host.tailXXXX.ts.net"]' -> retry with it.
            m = re.search(r'must be one of \[\s*"([^"]+\.ts\.net)"', err or '')
            if m:
                name = m.group(1).rstrip('.')
                ok, _, err = _tailscale_run(['cert', '--cert-file', self.ts_cert, '--key-file', self.ts_key, name], timeout=90)
        if ok and os.path.exists(self.ts_cert) and os.path.exists(self.ts_key):
            self.ts_host = name
            print('[PHONE SENSOR] Trusted Tailscale certificate ready for', name)
        else:
            print('[PHONE SENSOR] Tailscale certificate unavailable (enable HTTPS Certificates in the Tailscale admin DNS page):', (err or '').strip()[:200])

    def _make_ssl_ctx(self):
        """Default = self-signed cert (IP / same Wi-Fi). If the phone connects using the Tailscale
        MagicDNS name (SNI), serve the trusted Tailscale certificate instead."""
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain(self.cert, self.key)
        if self.ts_host:
            try:
                ts_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ts_ctx.load_cert_chain(self.ts_cert, self.ts_key)
                want = self.ts_host.lower()
                def _sni(sock, server_name, _ctx):
                    try:
                        if server_name and server_name.lower() == want:
                            sock.context = ts_ctx
                    except Exception:
                        pass
                ctx.sni_callback = _sni
            except Exception as e:
                print('[PHONE SENSOR] Tailscale certificate could not be loaded:', e)
        return ctx

    def start(self):
        if self._started:
            return getattr(self, 'phone_service_url', f'https://{self.ip}:{self.http_port}/webapp.html')
        self._stopped.clear()
        self.tailscale_ip = _find_tailscale_ip()
        threading.Thread(target=_ensure_firewall_rules, daemon=True).start()
        self._ensure_cert()
        try: self._ensure_tailscale_cert()
        except Exception as e: print('[PHONE SENSOR] Tailscale certificate step failed:', e)
        self.http_thread=threading.Thread(target=self._http_loop,daemon=True); self.http_thread.start()
        self.ws_thread=threading.Thread(target=self._ws_loop_thread,daemon=True); self.ws_thread.start()
        self.phone_service_url = f'https://{self.ip}:{self.http_port}/webapp.html?bridge={self.ip}&bridgePort={self.ws_port}&httpPort={self.http_port}&return=https%3A%2F%2Fitsvexor.github.io%2FLegacySensor%2F'
        self.phone_service_url = _ls_w3_url(self.phone_service_url)
        if self.tailscale_ip:
            tip = self.ts_host or self.tailscale_ip
            self.remote_url = f'https://{tip}:{self.http_port}/webapp.html?bridge={tip}&bridgePort={self.ws_port}&httpPort={self.http_port}&return=https%3A%2F%2Fitsvexor.github.io%2FLegacySensor%2F'
            print('[PHONE SENSOR] Tailscale link for friends (they need Tailscale):', self.remote_url)
        threading.Thread(target=self._reaper_loop, daemon=True).start()
        self._started = True
        return self.phone_service_url

    def _http_loop(self):
        # LS_V4_NO_GLOBAL_CHDIR: keep Qt application cwd unchanged.
        service=self
        class Handler(SimpleHTTPRequestHandler):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, directory=service.web_root, **kwargs)
            def log_message(self,*args): pass
            def _json(self, code, obj):
                raw=json.dumps(obj).encode('utf-8')
                self.send_response(code); self.send_header('Content-Type','application/json')
                self.send_header('Access-Control-Allow-Origin','*')
                self.send_header('Access-Control-Allow-Methods','GET,POST,OPTIONS')
                self.send_header('Access-Control-Allow-Headers','Content-Type, Cache-Control, Pragma, Accept'); self.send_header('Access-Control-Allow-Private-Network','true'); self.send_header('Access-Control-Max-Age','600')
                self.send_header('Content-Length',str(len(raw))); self.send_header('Cache-Control','no-store')
                self.end_headers(); self.wfile.write(raw)
            def do_OPTIONS(self):
                self.send_response(204); self.send_header('Access-Control-Allow-Origin','*')
                self.send_header('Access-Control-Allow-Methods','GET,POST,OPTIONS')
                self.send_header('Access-Control-Allow-Headers','Content-Type, Cache-Control, Pragma, Accept'); self.send_header('Access-Control-Allow-Private-Network','true'); self.send_header('Access-Control-Max-Age','600')
                self.end_headers()
            def do_GET(self):
                _route=self.path.split('?',1)[0]
                if _route.startswith('/ls-profile/v3/'):
                    from legacy_profile_w5 import handle_request as w5_handle
                    if w5_handle(self, 'GET'): return
                if _route.startswith('/ls-profile/v2/'):
                    from legacy_profile_w4 import handle_request as w4_handle
                    if w4_handle(self, 'GET'): return
                if _route.startswith('/ls-profile/v1/'):
                    from legacy_profile_sync import handle_request
                    if handle_request(self, 'GET'): return
                if _route not in ('/status','/ping','/lobby'): print('[PHONE SENSOR] GET', _route, 'from', self.client_address[0])
                # Tailscale visitors: serve the web app from THIS PC (same origin as the bridge), so the phone
                # only has to accept the certificate once and the bridge calls are never cross-origin.
                # Same-Wi-Fi visitors keep the old behaviour (redirect to the newest GitHub Pages build).
                _host=(self.headers.get('Host','') or '').split(':')[0].lower()
                _via_ts=_host.endswith('.ts.net') or _host.startswith('100.')
                _local_path=None
                for _d in (service.web_root, os.path.dirname(os.path.abspath(__file__)), os.getcwd()):
                    _c=os.path.join(_d,'webapp_local.html')  # unique name: never picks up an old webapp.html
                    if os.path.isfile(_c): _local_path=_c; break
                if _route in ('/', '/webapp.html'):
                    print('[PHONE SENSOR] page request: host=%s via_tailscale=%s local_webapp=%s web_root=%s' % (_host, _via_ts, _local_path, service.web_root))
                if _via_ts and _local_path and _route in ('/', '/webapp.html'):
                    try:
                        _raw=open(_local_path,'rb').read()
                        if WEBAPP_REMOTE_URL:
                            # Load assets (seasonal theme, images, sounds, scripts) from the same place as the
                            # GitHub Pages version, so the page looks exactly like it. Bridge calls stay on this PC
                            # because the web app uses absolute bridge URLs.
                            _base=WEBAPP_REMOTE_URL.rsplit('/',1)[0]+'/'
                            _m=re.search(rb'<head[^>]*>', _raw, re.I)
                            if _m:
                                _raw=_raw[:_m.end()]+('<base href="%s">' % _base).encode('utf-8')+_raw[_m.end():]
                        self.send_response(200); self.send_header('Content-Type','text/html; charset=utf-8')
                        self.send_header('Content-Length',str(len(_raw))); self.send_header('Cache-Control','no-store')
                        self.end_headers(); self.wfile.write(_raw)
                        return
                    except Exception as _e:
                        print('[PHONE SENSOR] could not serve local webapp.html:', _e)
                if WEBAPP_REMOTE_URL and _route in ('/', '/webapp.html'):
                    # The QR still opens the PC first (so Safari accepts the bridge
                    # certificate), then instantly forwards to the NEWEST web app on
                    # GitHub Pages with the same bridge parameters. No stale local copy.
                    page=("<!doctype html><html><head><meta charset='utf-8'>"
                          "<meta name='viewport' content='width=device-width,initial-scale=1'>"
                          "<meta name='theme-color' content='#101014'><title>Legacy Sensor</title></head>"
                          "<body style='margin:0;background:#101014;color:#fff;font:16px system-ui,sans-serif;"
                          "display:grid;place-items:center;min-height:100vh'><div>Opening Legacy Sensor...</div>"
                          "<script>var q=location.search||'';q+=(q?'&':'?')+'_cb='+Date.now();"
                          "location.replace("+json.dumps(WEBAPP_REMOTE_URL)+"+q);</script></body></html>").encode('utf-8')
                    self.send_response(200); self.send_header('Content-Type','text/html; charset=utf-8')
                    self.send_header('Content-Length',str(len(page))); self.send_header('Cache-Control','no-store')
                    self.end_headers(); self.wfile.write(page)
                    return
                if _route in ('/status','/ping'):
                    alive=(time.perf_counter()-service.last_seen) < 2.5
                    self._json(200, {'ok':True,'connected':alive,'fps':service.last_fps,'port':service.http_port,'transport':service.last_transport,'players':service.players_summary(),'max':MAX_PHONE_PLAYERS,'party':bool(service.party_code),'bots':service.bot_count()})
                    return
                if _route == '/lobby':
                    self._json(200, {'ok':True,'players':service.players_summary(),'max':MAX_PHONE_PLAYERS,'party':bool(service.party_code),'bots':service.bot_count()})
                    return
                return super().do_GET()
            def do_POST(self):
                _route=self.path.split('?',1)[0]
                if _route.startswith('/ls-profile/v3/'):
                    from legacy_profile_w5 import handle_request as w5_handle
                    if w5_handle(self, 'POST'): return
                if _route.startswith('/ls-profile/v2/'):
                    from legacy_profile_w4 import handle_request as w4_handle
                    if w4_handle(self, 'POST'): return
                if _route.startswith('/ls-profile/v1/'):
                    from legacy_profile_sync import handle_request
                    if handle_request(self, 'POST'): return
                if _route not in ('/pose','/join','/bot'):
                    self.send_error(404); return
                try:
                    n=int(self.headers.get('Content-Length','0')); raw=self.rfile.read(n)
                    data=json.loads(raw.decode('utf-8') or '{}')
                    if _route == '/join':
                        slot, tok = service.join(data.get('nick'), data.get('token'), data.get('avatar'), data.get('flag'), data.get('code'), bot=bool(data.get('bot')))
                        if slot is None:
                            self._json(200, {'ok':False,'error':tok,'need_code':tok.startswith(('party code','wrong party'))}); return
                        self._json(200, {'ok':True,'slot':slot,'player':slot+1,'token':tok,'nick':service.slots[slot]['nick'],'max':MAX_PHONE_PLAYERS}); return
                    if _route == '/bot':
                        # WebApp / PC: add or remove dancing bots (needs the party code or a joined slot token)
                        with service.lock:
                            allowed = bool(service.party_code) and (str(data.get('code') or '').strip().upper() == service.party_code
                                      or any(sl['token'] and sl['token'] == data.get('token') for sl in service.slots))
                        if not allowed:
                            self._json(200, {'ok':False,'error':'join the party first'}); return
                        if data.get('action') == 'remove':
                            n = service.remove_bots(); self._json(200, {'ok':True,'message':'%d bot(s) removed' % n,'bots':0}); return
                        ok, msg = service.add_bot()
                        self._json(200, {'ok':ok,'message':msg,'bots':service.bot_count()}); return
                    service._handle_pose(data, 'HTTP')
                    self._json(200, {'ok':True})
                except Exception as e:
                    self._json(400, {'ok':False,'error':str(e)})
        ctx=self._make_ssl_ctx()
        # FIX v1.6.1: the TLS handshake used to run inside accept() on the single listening thread. Phones (iOS Safari,
        # Chrome) open idle "pre-connect" sockets and sit on them, which froze the whole server -> page never loaded
        # after scanning the QR. Now accept() returns a raw socket and every connection does its handshake in its own
        # thread with a timeout. Also prints what happens to each connection (helps to see firewall / certificate problems).
        class _TLSServer(ThreadingHTTPServer):
            daemon_threads = True
            request_queue_size = 64
            # Windows: SO_REUSEADDR lets a SECOND instance bind the same port while an old (hung) one keeps receiving all
            # connections -> new server sees nothing. Disable it on Windows so a clash is reported instead of hidden.
            allow_reuse_address = (os.name != 'nt')
            def process_request_thread(self, request, client_address):
                ip = client_address[0] if client_address else '?'
                try:
                    request.settimeout(10)
                    request = ctx.wrap_socket(request, server_side=True)
                    request.settimeout(30)
                except Exception as e:
                    print('[PHONE SENSOR] TLS handshake with %s failed: %s' % (ip, e))
                    try: request.close()
                    except Exception: pass
                    return
                ThreadingHTTPServer.process_request_thread(self, request, client_address)
        try:
            self.httpd=_TLSServer(('0.0.0.0',self.http_port),Handler)
        except OSError as e:
            print('[PHONE SENSOR] !!! PORT %d IS ALREADY USED BY ANOTHER PROGRAM (old Legacy Sensor / python window?). '
                  'Close it and start again. (%s)' % (self.http_port, e))
            return
        print('[PHONE SENSOR] HTTPS server listening on 0.0.0.0:%d' % self.http_port)
        self.httpd.serve_forever()

    def _ws_loop_thread(self):
        asyncio.run(self._ws_main())

    async def _ws_main(self):
        import websockets
        self.ws_loop=asyncio.get_running_loop()
        ctx=self._make_ssl_ctx()
        async with websockets.serve(self._ws_handler,'0.0.0.0',self.ws_port,max_size=4*2**20,ping_interval=10,ping_timeout=10,ssl=ctx):
            # The test WebApp currently opens WSS on port 8765.
            while not self._stopped.is_set(): await asyncio.sleep(.25)

    async def _ws_handler(self, websocket):
        self.client_count += 1
        self.last_seen = time.perf_counter()
        print('[PHONE SENSOR] Phone connected:', websocket.remote_address)
        bound_token=None
        try:
            async for msg in websocket:
                try:
                    data=json.loads(msg.decode('utf-8') if isinstance(msg,(bytes,bytearray)) else msg)
                    if data.get('type')=='join':
                        slot, tok = self.join(data.get('nick'), data.get('token'), data.get('avatar'), data.get('flag'), data.get('code'))
                        if slot is None:
                            await websocket.send(json.dumps({'type':'joined','ok':False,'error':tok,'need_code':tok.startswith(('party code','wrong party'))}))
                        else:
                            bound_token=tok
                            await websocket.send(json.dumps({'type':'joined','ok':True,'slot':slot,'player':slot+1,'token':tok}))
                        continue
                    if data.get('type')!='pose': continue
                    self._handle_pose(data, 'WSS', bound_token)
                except Exception as e:
                    print('[PHONE SENSOR] pose warning:',e)
        except Exception as e:
            print('[PHONE SENSOR] disconnected:',e)
        finally:
            self.client_count=max(0,self.client_count-1)
            if bound_token:
                with self.lock:
                    for i,sl in enumerate(self.slots):
                        if sl['token']==bound_token:
                            sl['joints']=None; sl['mask']=None; sl['last_seen']=0.0
                    self._write_multi()
            if self.client_count==0:
                self.last_joints=None; self.last_norm=None; self.last_world=None; self.last_bgra=None; self.writer.write(None)
                self.coach_tracker.reset(); self.coach_writer.write(0.0, False)
                self.image_writer.write(None, False)
            print('[PHONE SENSOR] Phone disconnected')

    def stop(self):
        self._stopped.set()
        self._started = False
        try:
            if self.httpd: self.httpd.shutdown()
        except Exception: pass
        try: self.writer.write(None); self.writer.close()
        except Exception: pass
        try: self.image_writer.write(None, False); self.image_writer.close()
        except Exception: pass
        try: self.coach_writer.write(0.0, False); self.coach_writer.close()
        except Exception: pass
        for _w in (self.multi_writer, self.multi6_writer, self.multi_image_writer):
            try:
                if _w: _w.close()
            except Exception: pass
        self.multi_writer = None; self.multi6_writer = None; self.multi_image_writer = None
