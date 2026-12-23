import argparse
import json
import mmap
import os
import math
import random
import re
import struct
import sys
import subprocess
import time
import threading
import urllib.request
import ctypes
from collections import deque

# --- v1.6.0 startup speed ---------------------------------------------------------------
# Media Foundation webcam opens can take 10-60 s on many PCs because of "hardware
# transforms". Must be set BEFORE cv2 is imported.
os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")

from PySide6.QtCore import Qt, QTimer, QSize, QPoint, QPointF, QRect, QRectF, QEasingCurve, QPropertyAnimation, Property, QUrl, Signal, QEventLoop, QEvent
from PySide6.QtGui import QIcon, QPixmap, QImage, QColor, QPainter, QPen, QBrush, QPolygon, QPolygonF, QFont, QFontMetrics, QTransform, QLinearGradient, QRadialGradient
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QFrame, QLabel, QPushButton, QComboBox,
    QCheckBox, QVBoxLayout, QHBoxLayout, QStackedWidget, QScrollArea,
    QGraphicsDropShadowEffect, QGraphicsBlurEffect, QGridLayout, QLineEdit, QProgressBar, QFileDialog,
    QSizePolicy, QSlider
)

from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
from PySide6.QtMultimediaWidgets import QVideoWidget

import cv2
import numpy as np


class _LazyModule:
    """Import a heavy module on first use (MediaPipe takes seconds to import).

    The window now opens first; MediaPipe is preloaded in the background a moment later
    and tracking waits for it only if it is not ready yet.
    """
    def __init__(self, name):
        object.__setattr__(self, "_name", name)
        object.__setattr__(self, "_mod", None)

    def _load(self):
        mod = object.__getattribute__(self, "_mod")
        if mod is None:
            import importlib
            mod = importlib.import_module(object.__getattribute__(self, "_name"))
            object.__setattr__(self, "_mod", mod)
        return mod

    def __getattr__(self, item):
        return getattr(self._load(), item)


mp = _LazyModule("mediapipe")

if os.environ.get("LEGACYSENSOR_NEVER_SET_THIS") == "1":
    import mediapipe  # noqa: F401  (never runs; lets PyInstaller see the dependency)


def _preload_mediapipe_async():
    def run():
        try:
            mp._load()
        except Exception as e:
            print("[WARN] MediaPipe preload failed:", e)
    threading.Thread(target=run, daemon=True, name="mediapipe-preload").start()

try:
    from legacy_phone_v4 import ReliablePhoneSensorService as PhoneSensorService  # LS_V4_PHONE_BRIDGE
except Exception:
    PhoneSensorService = None


# v1.6.0 FIX6: seasonal UI overlays (Halloween 1-31 Oct, Christmas 1-31 Dec).
# Optional: if the module is missing or fails, the app simply keeps the normal UI.
try:
    import seasonal_theme
except Exception as _seasonal_err:
    seasonal_theme = None
    print("[SEASONAL] disabled:", _seasonal_err)

try:
    # MediaPipe already uses its own workers; extra OpenCV workers can fight
    # with it on weaker dual/quad-core laptops.
    cv2.setNumThreads(1)
except Exception:
    pass


try:
    # OpenCV internal OpenCL can sometimes add contention with the game GPU.
    cv2.ocl.setUseOpenCL(False)
except Exception:
    pass


def boost_process_priority():
    """
    Set THIS Legacy Sensor process to Windows HIGH priority and verify it.
    Returns True only when GetPriorityClass confirms HIGH_PRIORITY_CLASS.
    Does not request Realtime priority.
    """
    if os.name != "nt":
        return False
    try:
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        HIGH_PRIORITY_CLASS = 0x00000080

        kernel32.GetCurrentProcess.argtypes = []
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE

        kernel32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.SetPriorityClass.restype = wintypes.BOOL

        kernel32.GetPriorityClass.argtypes = [wintypes.HANDLE]
        kernel32.GetPriorityClass.restype = wintypes.DWORD

        handle = kernel32.GetCurrentProcess()

        ctypes.set_last_error(0)
        ok = kernel32.SetPriorityClass(handle, HIGH_PRIORITY_CLASS)
        if not ok:
            err = ctypes.get_last_error()
            print(f"[WARN] Could not set HIGH process priority. WinError={err}")
            return False

        current = kernel32.GetPriorityClass(handle)
        verified = (current == HIGH_PRIORITY_CLASS)

        if verified:
            print("[INFO] Windows process priority verified: HIGH")
        else:
            print(f"[WARN] Priority request succeeded but verification returned 0x{current:08X}")

        return verified
    except Exception as e:
        print("[WARN] Priority Boost error:", e)
        return False


def get_process_priority_name():
    """Return a readable Windows priority name for diagnostics."""
    if os.name != "nt":
        return "Unsupported"
    try:
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.GetPriorityClass.argtypes = [wintypes.HANDLE]
        kernel32.GetPriorityClass.restype = wintypes.DWORD
        value = int(kernel32.GetPriorityClass(kernel32.GetCurrentProcess()))
        names = {
            0x00000040: "IDLE",
            0x00004000: "BELOW NORMAL",
            0x00000020: "NORMAL",
            0x00008000: "ABOVE NORMAL",
            0x00000080: "HIGH",
            0x00000100: "REALTIME",
        }
        return names.get(value, f"0x{value:08X}")
    except Exception:
        return "UNKNOWN"


def boost_current_thread_priority(highest=False):
    """Boost the Python thread that calls this function."""
    if os.name != "nt":
        return False
    try:
        kernel32 = ctypes.windll.kernel32
        THREAD_PRIORITY_ABOVE_NORMAL = 1
        THREAD_PRIORITY_HIGHEST = 2
        priority = THREAD_PRIORITY_HIGHEST if highest else THREAD_PRIORITY_ABOVE_NORMAL
        thread = kernel32.GetCurrentThread()
        ok = kernel32.SetThreadPriority(thread, priority)
        return bool(ok)
    except Exception:
        return False


def begin_high_resolution_timer():
    if os.name != "nt":
        return False
    try:
        winmm = ctypes.windll.winmm
        return winmm.timeBeginPeriod(1) == 0
    except Exception:
        return False


def end_high_resolution_timer():
    if os.name != "nt":
        return
    try:
        ctypes.windll.winmm.timeEndPeriod(1)
    except Exception:
        pass

SHARED_NAME = "Local\\LegacyWebcamKinectPose"
MAGIC = 0x3150444A
VERSION = 1
JOINT_COUNT = 20

# Kinect-style 20-joint skeleton connections used by the Phone Sensor
# preview. Keep this ordering identical to _raw_kinect()/shared memory.
EDGES = [
    (0, 1), (1, 2), (2, 3),
    (2, 4), (4, 5), (5, 6), (6, 7),
    (2, 8), (8, 9), (9, 10), (10, 11),
    (0, 12), (12, 13), (13, 14), (14, 15),
    (0, 16), (16, 17), (17, 18), (18, 19),
]

HEADER_FMT = "<IIIIQ"
JOINT_FMT = "<ffff"
SHARED_SIZE = struct.calcsize(HEADER_FMT) + JOINT_COUNT * struct.calcsize(JOINT_FMT)

# V10.7 multi-player bridge. The original V1 map remains active so an older
# Kinect10.dll and the proven 1 Player path keep working. The new DLL prefers
# this V2 map and exposes both bodies in Kinect skeleton slots 0 and 1.
MULTI_SHARED_NAME = "Local\\LegacyWebcamKinectPoseV2"
MULTI_MAGIC = 0x3250444A
MULTI_VERSION = 2
MAX_PLAYERS = 2
MULTI_SHARED_SIZE = (
    struct.calcsize(HEADER_FMT)
    + MAX_PLAYERS * JOINT_COUNT * struct.calcsize(JOINT_FMT)
)

# Native Kinect image-stream bridge used by FakeKinect10 v8.
IMAGE_SHARED_NAME = "Local\\LegacyWebcamKinectImage"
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

# V2 image bridge keeps the same BGRA frame but stores player labels 0/1/2 in
# the mask, allowing Legacy to distinguish both silhouettes.
MULTI_IMAGE_SHARED_NAME = "Local\\LegacyWebcamKinectImageV2"
MULTI_IMAGE_MAGIC = 0x32494D4A
MULTI_IMAGE_VERSION = 2
MULTI_IMAGE_SHARED_SIZE = IMAGE_SHARED_SIZE

def _user_data_dir():
    """Per-user writable folder that survives restarts (PyInstaller --onefile unpacks the
    program into a temp folder that is deleted on exit, so nothing may be stored there)."""
    root = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    p = os.path.join(root, "LegacySensorByItsVexor")
    try:
        os.makedirs(p, exist_ok=True)
    except Exception:
        pass
    return p


BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))  # LS_V17_BUILD_ASSETS_FIX_20261113
_BUNDLED_MODEL = os.path.join(BASE_DIR, "models", "pose_landmarker_lite.task")
if getattr(sys, "frozen", False) and not os.path.exists(_BUNDLED_MODEL):
    # Packaged exe without a bundled model: keep ONE persistent copy instead of
    # downloading it again into a fresh temp folder at every start.
    MODEL_PATH = os.path.join(_user_data_dir(), "models", "pose_landmarker_lite.task")
else:
    MODEL_PATH = _BUNDLED_MODEL
CONFIG_PATH = os.path.join(BASE_DIR, "tracker_config.json")
DEBUG_PATH = os.path.join(BASE_DIR, "tracker_debug.csv")
if getattr(sys, "frozen", False):
    # v1.6.1 BUILD FIX: in a --onefile exe BASE_DIR is a temp folder that is DELETED on exit, so the tracker config
    # (and debug csv) written there was lost every run. Keep them in the per-user folder; seed from the bundled copy.
    _bundled_cfg = CONFIG_PATH
    CONFIG_PATH = os.path.join(_user_data_dir(), "tracker_config.json")
    DEBUG_PATH = os.path.join(_user_data_dir(), "tracker_debug.csv")
    try:
        if not os.path.exists(CONFIG_PATH) and os.path.exists(_bundled_cfg):
            import shutil as _shutil_seed
            _shutil_seed.copyfile(_bundled_cfg, CONFIG_PATH)
    except Exception as _e_seed:
        print("[WARN] could not seed tracker_config.json:", _e_seed)

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/"
    "pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task"
)

# MediaPipe landmarks
NOSE = 0
LEFT_EAR = 7
RIGHT_EAR = 8
LEFT_SHOULDER = 11
RIGHT_SHOULDER = 12
LEFT_ELBOW = 13
RIGHT_ELBOW = 14
LEFT_WRIST = 15
RIGHT_WRIST = 16
LEFT_INDEX = 19
RIGHT_INDEX = 20
LEFT_HIP = 23
RIGHT_HIP = 24
LEFT_KNEE = 25
RIGHT_KNEE = 26
LEFT_ANKLE = 27
RIGHT_ANKLE = 28
LEFT_FOOT_INDEX = 31
RIGHT_FOOT_INDEX = 32

KINECT_CONNECTIONS = [
    (0, 1), (1, 2), (2, 3),
    (2, 4), (4, 5), (5, 6), (6, 7),
    (2, 8), (8, 9), (9, 10), (10, 11),
    (0, 12), (12, 13), (13, 14), (14, 15),
    (0, 16), (16, 17), (17, 18), (18, 19),
]

DEFAULT_CONFIG = {
    "target_height_m": 1.72,
    "hip_height_m": 1.00,
    "baseline_z_m": 2.20,
    "depth_gain": 0.65,
    "smooth_alpha": 0.58,
    "smooth_alpha_fast": 0.93,
    "smooth_speed_threshold": 0.18,
    "debug_csv": False,
    "confidence_tracked": 0.45,
    "confidence_inferred": 0.20,
    "x_manual_flip": False,
    "y_manual_flip": False,
    "slot_snap_enabled": True,
    "slot_snap_gain": 1.35,
    "slot_snap_deadzone": 0.06,
    "face_follow_enabled": True,
    "face_follow_zoom": 1.22,
    "face_follow_smoothing": 0.20,
    "face_follow_y_bias": 0.08,

    # Coach switching only: use real camera-space left/right movement.
    "camera_x_slot_tracking": True,
    "camera_x_reverse_for_coach_selection": True,
    "camera_x_range_m": 2.20,
    "camera_x_deadzone": 0.025,
    "camera_x_smoothing": 0.42,

    # v1.1 TEST2: performance mode only changes MediaPipe processing resolution.
    # BALANCED keeps the exact v1.0/v1.1 tracking path.
    "performance_mode": True,
    "performance_width": 320,
    "performance_height": 240,

    # TEST3 - easier coach selection. This affects only camera-space X translation.
    "coach_assist_enabled": True,
    "coach_assist_multiplier": 1.35,
    "coach_assist_max_m": 1.35,

    # TEST6 - motion feel + brief confidence-drop protection.
    "motion_smoothing_mode": "Balanced",
    "scoring_stability_enabled": True,
    "scoring_hold_frames": 4,
    "scoring_low_conf": 0.18,
    "scoring_prev_conf": 0.30,
    "flexible_calibration_enabled": True,
    "flexible_calibration_delay_sec": 4.0,

    # TEST8 - optimization / diagnostics
    "preview_mode": "Status Only",  # Full / Low / Status Only
    "camera_mjpg": True,
    # V10.4: rotate a physically vertical/upside-down camera before every use.
    # Applied consistently to Camera Test, Photo Booth and Sensor tracking.
    "camera_rotation": 0,  # 0 / 90 / 180 / 270 degrees clockwise
    # v1.4 DEV9: camera capture request only. This does NOT change scoring or
    # MediaPipe tracking cadence; it only asks compatible cameras for 30/60 FPS.
    # 0 = Auto / camera default.
    "camera_fps": 0,
    "camera_width": 640,
    "camera_height": 480,
    "hand_anchor_enabled": True,
    "extremity_responsive": True,

    # V10.7: one player keeps the exact V10.6 pipeline. Two players receive
    # independent calibration, smoothing, stability and coach-X tracking.
    "player_count": 1,

    # V10.6: one saved audio panel controls the complete launcher experience.
    # Music covers intro/title/menu. SFX covers Start, Guide and rewards.
    "music_enabled": True,
    "sfx_enabled": True,
    "master_volume": 70,

    # TEST9: aggressive high-FPS path for weak PCs.
    # Keeps the same pose model, but feeds it a much smaller image.
    "high_fps_mode": True,
    "high_fps_width": 256,
    "high_fps_height": 144,
    "high_fps_disable_segmentation": True,

    # TEST10 - scheduler rescue while a heavy game is running.
    "priority_boost_enabled": True,

    # v1.6.0 - optional experimental hands-free menu navigation.
    "motion_menu_control_enabled": False,
    "high_fps_fast_masks": True,
    "target_tracking_fps": 30,
    "pipelined_inference": True,
    "high_res_timer": True,
    "preview_max_fps": 20,
    "motion_menu_dance_lock": True,
    "infer_keep_aspect": True,
    "skeleton_interpolation": True,
    "skeleton_output_hz": "auto",
    "seg_mask_scale": 0.5,
    "motion_menu_esc_hold_sec": 2.0,
    "confetti_background": True,
}

def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception as e:
            print("[WARN] config read failed:", e)
    return cfg

def save_config(cfg):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)

CAMERA_RESOLUTIONS = (
    (640, 480, "640 × 480 — Recommended"),
    (800, 600, "800 × 600"),
    (1280, 720, "1280 × 720 — HD (cropped to 4:3)"),
    (1920, 1080, "1920 × 1080 — Full HD (heavy, cropped to 4:3)"),
)
CAMERA_NEGOTIATION_CACHE_FILE = os.path.join(_user_data_dir(), "camera_negotiation_cache.json")


def _camera_resolution_request(cfg):
    try:
        wh = (int(cfg.get("camera_width", 640)), int(cfg.get("camera_height", 480)))
    except Exception:
        return 640, 480
    return wh if any(wh == (w, h) for w, h, _ in CAMERA_RESOLUTIONS) else (640, 480)


def _fourcc_to_text(value):
    try:
        v = int(value)
        s = "".join(chr((v >> (8 * i)) & 0xFF) for i in range(4))
        return s.strip("\x00 ") or "?"
    except Exception:
        return "?"


def _read_capture_state(cap):
    def g(prop):
        try:
            return float(cap.get(prop) or 0.0)
        except Exception:
            return 0.0
    return (int(g(cv2.CAP_PROP_FRAME_WIDTH)), int(g(cv2.CAP_PROP_FRAME_HEIGHT)),
            g(cv2.CAP_PROP_FPS), _fourcc_to_text(g(cv2.CAP_PROP_FOURCC)))


def _apply_capture_params(cap, width, height, fps, mjpg):
    # Order matters on DirectShow: pixel format first, then size, then frame rate.
    try:
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    except Exception:
        pass
    if mjpg:
        try:
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        except Exception:
            pass
    try:
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, int(width))
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, int(height))
        if fps:
            cap.set(cv2.CAP_PROP_FPS, float(fps))
    except Exception:
        pass


def _measure_capture_fps(cap, warmup=0.30, seconds=0.80):
    """Real frames per second the camera delivers (not the number it claims)."""
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < warmup:
        cap.read()
    frames = 0
    t1 = time.perf_counter()
    while time.perf_counter() - t1 < seconds:
        ok, _ = cap.read()
        if ok:
            frames += 1
    return frames / max(1e-3, time.perf_counter() - t1)


def _load_negotiation_cache():
    try:
        with open(CAMERA_NEGOTIATION_CACHE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _store_negotiation(key, plan):
    if not key:
        return
    try:
        data = _load_negotiation_cache()
        data[key] = list(plan)
        with open(CAMERA_NEGOTIATION_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception:
        pass


def negotiate_camera(cap, width, height, fps, mjpg=True, measure=True, cache_key=None):
    """Apply capture settings AND verify what the camera really delivers.

    Webcams silently ignore settings they do not support (typically 60 FPS above 640x480,
    or a size/format combination). cap.set() returns True anyway, so the old code could not
    tell. Here the settings are applied, read back and (for non-default requests) timed;
    if the camera cannot do what was asked, the next best mode is tried automatically
    (same size @ lower FPS, then 640x480) so tracking always starts in a working mode.
    """
    width, height, fps = int(width), int(height), int(fps or 30)
    plan = [(width, height, fps, bool(mjpg))]
    if fps >= 50:
        if (width, height) != (640, 480):
            plan.append((640, 480, fps, True))
        plan.append((width, height, 30, True))
    if (width, height) != (640, 480):
        plan.append((640, 480, 30, True))
    plan.append((640, 480, 30, bool(mjpg)))

    cached = None
    if cache_key:
        c = _load_negotiation_cache().get(cache_key)
        if isinstance(c, (list, tuple)) and len(c) == 4:
            cached = (int(c[0]), int(c[1]), int(c[2]), bool(c[3]))
            plan.insert(0, cached)
    seen, ordered = set(), []
    for p in plan:
        if p not in seen:
            seen.add(p)
            ordered.append(p)

    tried = []
    chosen = None
    for (w, h, f, mj) in ordered:
        _apply_capture_params(cap, w, h, f, mj)
        gw, gh, nominal, fourcc = _read_capture_state(cap)
        fps_m = _measure_capture_fps(cap) if measure else (nominal if nominal > 1 else float(f))
        entry = {"req": (w, h, f, mj), "w": gw or w, "h": gh or h, "nominal": nominal,
                 "fps": fps_m, "fourcc": fourcc}
        tried.append(entry)
        if (not measure) or fps_m >= 0.85 * f:
            chosen = entry
            break
    if chosen is None:
        chosen = max(tried, key=lambda e: (e["fps"], e["req"][0]))
        _apply_capture_params(cap, *chosen["req"])      # leave the best mode applied
    fell_back = chosen["req"][:3] != (width, height, fps)
    if chosen["req"] != cached:
        _store_negotiation(cache_key, chosen["req"])
    asked = f"{width}×{height} @ {fps} FPS"
    got = f"{chosen['w']}×{chosen['h']} @ {chosen['fps']:.0f} FPS ({chosen['fourcc']})"
    info = {
        "width": chosen["w"], "height": chosen["h"], "fps": chosen["fps"], "fourcc": chosen["fourcc"],
        "requested": (width, height, fps), "fell_back": fell_back, "measured": bool(measure),
        "short": f"{chosen['w']}x{chosen['h']}@{chosen['fps']:.0f}" + ("*" if fell_back else ""),
        "summary": f"Requested {asked} → Active {got}" + (" — camera cannot do the request, using the closest mode" if fell_back else ""),
    }
    return info


def _normalize_camera_frame(frame, width=IMAGE_W, height=IMAGE_H):
    """Any webcam resolution/aspect -> exactly the Kinect 640x480 (4:3) frame Legacy expects.

    A higher camera resolution only gives a cleaner picture after down-scaling; the cost of
    tracking, masks and the shared-memory image stays identical to the 640x480 default.
    16:9 modes are centre-cropped (never stretched) so body proportions stay correct.
    """
    if frame is None:
        return frame
    h, w = frame.shape[:2]
    if w == width and h == height:
        return frame
    target = width / float(height)
    cur = w / float(h)
    if abs(cur - target) > 0.01:
        if cur > target:
            nw = int(round(h * target))
            x0 = (w - nw) // 2
            frame = frame[:, x0:x0 + nw]
        else:
            nh = int(round(w / target))
            y0 = (h - nh) // 2
            frame = frame[y0:y0 + nh, :]
    interp = cv2.INTER_AREA if frame.shape[1] > width else cv2.INTER_LINEAR
    return cv2.resize(frame, (width, height), interpolation=interp)


def _camera_fps_request(cfg):
    """Return requested capture FPS without changing the tracking/scoring core."""
    try:
        fps=int(cfg.get("camera_fps",0))
    except Exception:
        fps=0
    return fps if fps in (30,60) else 0

def apply_camera_rotation(frame, rotation):
    """Rotate a physical camera frame before preview, tracking or capture.

    Keeping this transformation in one helper guarantees that Camera Test,
    Photo Booth and the Kinect output all see the same orientation.
    """
    if frame is None:
        return frame
    try:
        rotation = int(rotation) % 360
    except (TypeError, ValueError):
        rotation = 0
    if rotation == 90:
        return cv2.rotate(frame, cv2.ROTATE_90_CLOCKWISE)
    if rotation == 180:
        return cv2.rotate(frame, cv2.ROTATE_180)
    if rotation == 270:
        return cv2.rotate(frame, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return frame

def fit_portrait_sensor_frame(frame, rotation, width=IMAGE_W, height=IMAGE_H):
    """Fit a rotated portrait camera into Kinect's fixed 640x480 frame.

    A vertical webcam must keep its aspect ratio. V10.4 rotated correctly but
    the later Kinect resize stretched the portrait image across 4:3. Letterbox
    bars keep the person upright and undistorted, while preserving the exact
    Kinect image dimensions required by Legacy.
    """
    if frame is None:
        return frame
    try:
        rotation = int(rotation) % 360
    except (TypeError, ValueError):
        rotation = 0
    if rotation not in (90, 270):
        return frame

    src_h, src_w = frame.shape[:2]
    if src_w <= 0 or src_h <= 0:
        return frame
    scale = min(float(width) / src_w, float(height) / src_h)
    new_w = max(1, int(round(src_w * scale)))
    new_h = max(1, int(round(src_h * scale)))
    interpolation = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
    resized = cv2.resize(frame, (new_w, new_h), interpolation=interpolation)
    canvas = np.zeros((height, width, frame.shape[2]), dtype=frame.dtype)
    x0 = (width - new_w) // 2
    y0 = (height - new_h) // 2
    canvas[y0:y0 + new_h, x0:x0 + new_w] = resized
    return canvas

def ensure_model():
    """Make sure the MediaPipe model exists. Downloaded once, with a timeout, and only
    when tracking actually starts (never before the window is shown)."""
    try:
        if os.path.exists(MODEL_PATH) and os.path.getsize(MODEL_PATH) > 100000:
            return True
    except Exception:
        pass
    tmp = MODEL_PATH + ".part"
    try:
        os.makedirs(os.path.dirname(MODEL_PATH), exist_ok=True)
        print("[SETUP] Pobieram model MediaPipe (tylko za pierwszym razem)...")
        with urllib.request.urlopen(MODEL_URL, timeout=25) as resp, open(tmp, "wb") as out:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                out.write(chunk)
        os.replace(tmp, MODEL_PATH)
        return True
    except Exception as e:
        print("[ERROR] Could not download the MediaPipe model:", e)
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
        return False


def _fatal_message(title, text):
    print("[ERROR]", text)
    try:
        if os.name == "nt":
            ctypes.windll.user32.MessageBoxW(0, str(text), str(title), 0x10)
    except Exception:
        pass

# ---------------------------------------------------------------------------
# v1.7.0 BETA - Experimental motion menu control
# ---------------------------------------------------------------------------
# This uses Win32 SendInput directly, so it has no extra keyboard-control
# dependency and works on Windows 8.1/10/11. It is OFF by default.
VK_UP = 0x26
VK_DOWN = 0x28
VK_LEFT = 0x25
VK_RIGHT = 0x27
VK_RETURN = 0x0D
VK_ESCAPE = 0x1B
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008

# Hardware scan codes (set 1). Games that read DirectInput / raw keyboard
# ignore plain virtual-key events, so we send scan codes first.
_SCAN_CODES = {VK_UP: 0x48, VK_DOWN: 0x50, VK_LEFT: 0x4B, VK_RIGHT: 0x4D, VK_RETURN: 0x1C, VK_ESCAPE: 0x01}
_EXTENDED_KEYS = {VK_UP, VK_DOWN, VK_LEFT, VK_RIGHT}
_SENDINPUT = None


def _init_sendinput():
    """Build the REAL Win32 INPUT structure.

    v1.7.0 BETA bug: the INPUT union contained only KEYBDINPUT, so on 64-bit
    Windows sizeof(INPUT) was 32 instead of 40 and SendInput() silently
    returned 0 -> no key was ever delivered. The union must also contain
    MOUSEINPUT (the largest member) to get the correct size.
    """
    global _SENDINPUT
    if _SENDINPUT is not None:
        return _SENDINPUT
    from ctypes import wintypes
    ulong_ptr = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [('dx', wintypes.LONG), ('dy', wintypes.LONG),
                    ('mouseData', wintypes.DWORD), ('dwFlags', wintypes.DWORD),
                    ('time', wintypes.DWORD), ('dwExtraInfo', ulong_ptr)]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [('wVk', wintypes.WORD), ('wScan', wintypes.WORD),
                    ('dwFlags', wintypes.DWORD), ('time', wintypes.DWORD),
                    ('dwExtraInfo', ulong_ptr)]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [('uMsg', wintypes.DWORD), ('wParamL', wintypes.WORD),
                    ('wParamH', wintypes.WORD)]

    class _INPUT_UNION(ctypes.Union):
        _fields_ = [('mi', MOUSEINPUT), ('ki', KEYBDINPUT), ('hi', HARDWAREINPUT)]

    class INPUT(ctypes.Structure):
        _anonymous_ = ('u',)
        _fields_ = [('type', wintypes.DWORD), ('u', _INPUT_UNION)]

    user32 = ctypes.WinDLL('user32', use_last_error=True)
    user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
    user32.SendInput.restype = wintypes.UINT
    _SENDINPUT = (user32, INPUT, KEYBDINPUT)
    return _SENDINPUT


def _send_key_event(vk, key_up, use_scancode):
    user32, INPUT, KEYBDINPUT = _init_sendinput()
    flags = KEYEVENTF_KEYUP if key_up else 0
    if use_scancode:
        flags |= KEYEVENTF_SCANCODE
        if vk in _EXTENDED_KEYS:
            flags |= KEYEVENTF_EXTENDEDKEY
        wvk, wscan = 0, _SCAN_CODES.get(vk, 0)
    else:
        wvk, wscan = vk, 0
    inp = INPUT()
    inp.type = 1  # INPUT_KEYBOARD
    inp.ki = KEYBDINPUT(wvk, wscan, flags, 0, 0)
    return int(user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))) == 1


def _send_vk(vk):
    """Press a key; the key-up is sent ~45 ms later from a timer thread so the
    tracking loop is never blocked (a sleep here would drop camera frames)."""
    if os.name != 'nt':
        return False
    try:
        for use_scancode in (True, False):
            if _send_key_event(vk, False, use_scancode):
                threading.Timer(0.045, _send_key_event, args=(vk, True, use_scancode)).start()
                return True
        print('[MOTION MENU] SendInput failed, WinError =', ctypes.get_last_error())
        return False
    except Exception as e:
        print('[MOTION MENU] SendInput error:', e)
        return False


def _mm_pt(seq, idx):
    """(x, y, z, visibility) from MediaPipe objects, phone dicts or [x,y,z] lists."""
    try:
        p = seq[idx]
        if isinstance(p, dict):
            vis = min(float(p.get('visibility', 1.0)), float(p.get('presence', 1.0)))
            return float(p['x']), float(p['y']), float(p.get('z', 0.0)), vis
        if isinstance(p, (list, tuple)):
            return float(p[0]), float(p[1]), float(p[2]) if len(p) > 2 else 0.0, 1.0
        vis = min(float(getattr(p, 'visibility', 1.0)), float(getattr(p, 'presence', 1.0)))
        return float(p.x), float(p.y), float(getattr(p, 'z', 0.0)), vis
    except Exception:
        return None


class MotionMenuController:
    """Hands-free Legacy menu navigation (v1.7.0 BETA).

    Gestures (seen like in a mirror, i.e. YOUR right hand = right side):
      right hand raised up ........ UP          left  hand raised up ........ DOWN
      right arm out to the right .. RIGHT       left  arm out to the left ... LEFT
      right hand pushed to camera . ENTER       left  hand pushed to camera . ESC
      (forward gestures: hold 2 s)

    Reliability: wrist values are smoothed, thresholds have hysteresis (an active
    gesture is easier to keep than to start), short tracking drop-outs (0.3 s) do
    not reset the hold timer and the vertical axis is corrected for the image
    aspect ratio, so the same movement works for webcam and iPhone.

    DANCE LOCK: while you dance, gestures are ignored (sustained big movement of
    both arms, or arm + body). It unlocks a few seconds after the song.
    Key G in the tracking window pauses/resumes gestures manually.
    """
    HOLD_KEYS = {'ENTER': 'VK_RETURN', 'ESC': 'VK_ESCAPE'}

    def __init__(self, enabled=False, cfg=None):
        cfg = cfg or {}
        self.enabled = bool(enabled) and os.name == 'nt'
        self.active = None
        self.active_since = 0.0
        self.last_seen = 0.0
        self.next_fire = 0.0
        self.cooldown_until = 0.0
        self.hold_fired = False
        self.last_action = ''
        self.last_action_time = 0.0
        self.direction_hold = 0.22     # s hand must stay in pose before the first key
        self.repeat_interval = 0.60    # s between repeats while the pose is held
        self.enter_hold = float(cfg.get("motion_menu_enter_hold_sec", 2.0))
        self.esc_hold = float(cfg.get("motion_menu_esc_hold_sec", 2.0))
        self.grace = 0.30              # s of tracking noise tolerated mid-gesture
        self.switch_debounce = 0.08    # s a different gesture must persist before switching
        self.cooldown = 0.35
        self.min_vis = 0.35            # shoulders
        self.min_vis_wrist = 0.25
        self.smooth = 0.55             # EMA weight of the newest wrist measurement
        self.debug = bool(cfg.get("motion_menu_debug", False))
        self._dbg_t = 0.0
        self._cand = None
        self._cand_since = 0.0
        self._sm = {True: None, False: None}
        # --- dance lock ---
        self.dance_lock_enabled = bool(cfg.get("motion_menu_dance_lock", True))
        self.lock_threshold = float(cfg.get("motion_menu_lock_threshold", 3.0))      # shoulder-widths / s (both wrists)
        self.lock_after = float(cfg.get("motion_menu_lock_after_sec", 2.5))
        self.unlock_threshold = float(cfg.get("motion_menu_unlock_threshold", 1.0))
        self.unlock_after = float(cfg.get("motion_menu_unlock_after_sec", 3.0))
        self.locked = False
        self.manual_pause = False
        self.activity = 0.0     # both wrists, shoulder-widths / s
        self.arm_r = 0.0
        self.arm_l = 0.0
        self.body = 0.0         # hips / legs movement
        self._hist = deque()
        self._act_t = None
        self._hi_since = None
        self._lo_since = None
        self.debug_text = 'MOTION OFF' if not self.enabled else 'MOTION READY'

    def toggle_pause(self):
        self.manual_pause = not self.manual_pause
        self._reset_gesture()
        print('[MOTION MENU] manual', 'PAUSED' if self.manual_pause else 'RESUMED')
        return self.manual_pause

    def _reset_gesture(self):
        self.active = None
        self.active_since = 0.0
        self.hold_fired = False
        self._cand = None
        self._sm = {True: None, False: None}

    # ---- dance detection -------------------------------------------------
    @staticmethod
    def _ema(cur, val, dt):
        # rises with tau 1.2 s, falls faster (0.6 s) so the lock releases soon after the song
        tau = 1.2 if val > cur else 0.6
        return cur + (val - cur) * (1.0 - math.exp(-dt / tau))

    def _update_activity(self, norm, now):
        """Arm + body movement in shoulder-widths per second (camera distance independent)."""
        dt = 0.033 if self._act_t is None else min(0.5, max(0.0, now - self._act_t))
        self._act_t = now
        v_r = v_l = v_b = 0.0
        try:
            rs, ls = _mm_pt(norm, RIGHT_SHOULDER), _mm_pt(norm, LEFT_SHOULDER)
            rw, lw = _mm_pt(norm, RIGHT_WRIST), _mm_pt(norm, LEFT_WRIST)
            sw = abs(ls[0] - rs[0])
            if sw >= 0.04 and rw[3] >= 0.25 and lw[3] >= 0.25:
                cx, cy = (rs[0] + ls[0]) * 0.5, (rs[1] + ls[1]) * 0.5
                rh, lh = _mm_pt(norm, 24), _mm_pt(norm, 23)
                hip = None
                legs = None
                if rh and lh and min(rh[3], lh[3]) >= 0.25:
                    hip = ((rh[0] + lh[0]) * 0.5 / sw, (rh[1] + lh[1]) * 0.5 / sw)
                    ra, la = _mm_pt(norm, 28), _mm_pt(norm, 27)
                    if ra and la and min(ra[3], la[3]) >= 0.25:
                        legs = ((ra[0] - rh[0]) / sw, (ra[1] - rh[1]) / sw,
                                (la[0] - lh[0]) / sw, (la[1] - lh[1]) / sw)
                self._hist.append((now, ((rw[0] - cx) / sw, (rw[1] - cy) / sw),
                                   ((lw[0] - cx) / sw, (lw[1] - cy) / sw), hip, legs))
                while self._hist and now - self._hist[0][0] > 0.5:
                    self._hist.popleft()
                t0, pr0, pl0, hip0, legs0 = self._hist[0]
                cur = self._hist[-1]
                span = now - t0
                if span >= 0.25:
                    v_r = math.hypot(cur[1][0] - pr0[0], cur[1][1] - pr0[1]) / span
                    v_l = math.hypot(cur[2][0] - pl0[0], cur[2][1] - pl0[1]) / span
                    if hip is not None and hip0 is not None:
                        v_b = math.hypot(hip[0] - hip0[0], hip[1] - hip0[1]) / span
                    if legs is not None and legs0 is not None:
                        v_b += 0.5 * (math.hypot(legs[0] - legs0[0], legs[1] - legs0[1]) +
                                      math.hypot(legs[2] - legs0[2], legs[3] - legs0[3])) / span
            else:
                self._hist.clear()
        except Exception:
            self._hist.clear()
        self.arm_r = self._ema(self.arm_r, v_r, dt)
        self.arm_l = self._ema(self.arm_l, v_l, dt)
        self.body = self._ema(self.body, v_b, dt)
        self.activity = self.arm_r + self.arm_l

    def _dance_like(self):
        # Dancing = big movement of BOTH arms, or a big arm movement together with body
        # (hips/legs) movement. Operating the menu with ONE hand is never "dancing".
        if self.activity <= self.lock_threshold:
            return False
        return min(self.arm_r, self.arm_l) > 0.35 * self.lock_threshold or self.body > 0.6

    def _calm(self):
        return self.activity < self.unlock_threshold and self.body < 0.5

    def _update_lock(self, now):
        if not self.dance_lock_enabled:
            self.locked = False
            return
        if not self.locked:
            if self._dance_like():
                if self._hi_since is None:
                    self._hi_since = now
                elif now - self._hi_since >= self.lock_after:
                    self.locked = True
                    self._lo_since = None
                    self._reset_gesture()
                    print('[MOTION MENU] LOCKED (dancing) - gestures ignored')
            else:
                self._hi_since = None
        else:
            if self._calm():
                if self._lo_since is None:
                    self._lo_since = now
                elif now - self._lo_since >= self.unlock_after:
                    self.locked = False
                    self._hi_since = None
                    self._reset_gesture()
                    print('[MOTION MENU] UNLOCKED - gestures active again')
            else:
                self._lo_since = None

    # ---- gestures --------------------------------------------------------
    @staticmethod
    def _classify(out, up, fwd, hyst, vertical_name, side_name, forward_name):
        # hyst < 1 loosens every threshold while a gesture is already active.
        # Hand pushed toward the camera at roughly chest/shoulder height.
        if fwd > 0.65 * hyst and abs(up) < 0.8 / hyst and out < 0.9 / hyst:
            return forward_name
        # Hand raised well above the shoulder, mostly vertical.
        if up > 0.7 * hyst and out < up * 0.8:
            return vertical_name
        # Arm extended sideways at about shoulder height.
        if out > 0.9 * hyst and abs(up) < 0.65 / hyst:
            return side_name
        return None

    def _gesture(self, norm, world, aspect):
        if norm is None:
            self.debug_text = 'MOTION: NO POSE'
            return None
        rs, ls = _mm_pt(norm, RIGHT_SHOULDER), _mm_pt(norm, LEFT_SHOULDER)
        rw, lw = _mm_pt(norm, RIGHT_WRIST), _mm_pt(norm, LEFT_WRIST)
        if rs is None or ls is None or min(rs[3], ls[3]) < self.min_vis:
            self.debug_text = 'MOTION: NO SHOULDERS'
            return None
        sw = abs(ls[0] - rs[0])
        if sw < 0.04:
            self.debug_text = 'MOTION: FACE CAMERA'
            return None
        # Self-orienting: facing the camera, the person's right shoulder has the
        # smaller x in the raw (un-mirrored) frame. Flip if the feed is mirrored.
        s = 1.0 if ls[0] > rs[0] else -1.0

        # Vertical axis in "shoulder-width units": y is a fraction of the image HEIGHT,
        # x of the image WIDTH, so y must be scaled by height/width (0.75 for 4:3).
        if aspect:
            ky = float(aspect)
        else:
            ky = 0.75
            rh, lh = _mm_pt(norm, 24), _mm_pt(norm, 23)
            if rh and lh and min(rh[3], lh[3]) >= 0.3:
                torso = abs((rh[1] + lh[1]) * 0.5 - (rs[1] + ls[1]) * 0.5)
                if torso > 0.05:   # torso is ~1.25 shoulder widths long
                    ky = min(1.6, max(0.5, 1.25 * sw / torso))

        # Depth: prefer metric world landmarks, fall back to normalized z.
        sz = sw
        wrs = wls = wrw = wlw = None
        if world is not None:
            wrs, wls = _mm_pt(world, RIGHT_SHOULDER), _mm_pt(world, LEFT_SHOULDER)
            wrw, wlw = _mm_pt(world, RIGHT_WRIST), _mm_pt(world, LEFT_WRIST)
        use_world = all(v is not None for v in (wrs, wls, wrw, wlw)) and abs(wls[0] - wrs[0]) > 0.05
        if use_world:
            sz = abs(wls[0] - wrs[0])

        hyst = 0.8 if self.active is not None else 1.0
        results = []
        detail = []
        for is_right in (True, False):
            sh, wr = (rs, rw) if is_right else (ls, lw)
            if wr is None or wr[3] < self.min_vis_wrist:
                self._sm[is_right] = None
                results.append(None)
                continue
            out = (s * (sh[0] - wr[0]) if is_right else s * (wr[0] - sh[0])) / sw
            up = (sh[1] - wr[1]) * ky / sw
            if use_world:
                fwd = ((wrs[2] - wrw[2]) if is_right else (wls[2] - wlw[2])) / sz
            else:
                fwd = (sh[2] - wr[2]) / sz
            prev = self._sm[is_right]
            if prev is None:
                cur = (out, up, fwd)
            else:
                a = self.smooth
                cur = (prev[0] + a * (out - prev[0]), prev[1] + a * (up - prev[1]), prev[2] + a * (fwd - prev[2]))
            self._sm[is_right] = cur
            detail.append('%s out%+.2f up%+.2f fwd%+.2f' % ('R' if is_right else 'L', cur[0], cur[1], cur[2]))
            results.append(self._classify(cur[0], cur[1], cur[2], hyst,
                                          'UP' if is_right else 'DOWN',
                                          'RIGHT' if is_right else 'LEFT',
                                          'ENTER' if is_right else 'ESC'))
        if self.debug:
            now = time.perf_counter()
            if now - self._dbg_t > 1.0:
                self._dbg_t = now
                print('[MOTION DEBUG] ky=%.2f %s -> %s' % (ky, ' | '.join(detail), results))
        right_g, left_g = results
        fw = [g for g in (right_g, left_g) if g in ('ENTER', 'ESC')]
        if len(fw) == 2:
            return None          # both hands forward: ambiguous, do nothing
        if fw:
            return fw[0]
        return right_g or left_g

    def update(self, norm, world=None, aspect=None):
        if not self.enabled:
            return None
        now = time.perf_counter()

        self._update_activity(norm, now)
        self._update_lock(now)
        if self.manual_pause:
            self.debug_text = 'MOTION: PAUSED (G)'
            return None
        if self.locked:
            self.debug_text = 'MOTION: LOCKED (dancing) %.1f' % self.activity
            return None

        gesture = self._gesture(norm, world, aspect)
        if gesture is None:
            self._cand = None
            if self.active is not None and (now - self.last_seen) < self.grace:
                return None  # short tracking hiccup: keep the hold timer
            self._reset_gesture()
            if not self.debug_text.startswith('MOTION: NO') and 'FACE' not in self.debug_text:
                self.debug_text = 'MOTION READY'
            return None
        self.last_seen = now

        if gesture != self.active:
            # A different gesture must persist briefly before it replaces the current one,
            # so a single noisy frame can never restart a 2 s hold.
            if self.active is not None:
                if self._cand != gesture:
                    self._cand = gesture
                    self._cand_since = now
                    return None
                if now - self._cand_since < self.switch_debounce:
                    return None
            self._cand = None
            self.active = gesture
            self.active_since = now
            self.next_fire = now + self.direction_hold
            self.hold_fired = False
            self.debug_text = 'MOTION: ' + gesture
            return None
        self._cand = None

        held = now - self.active_since
        if gesture in ('ENTER', 'ESC'):
            need = self.enter_hold if gesture == 'ENTER' else self.esc_hold
            self.debug_text = 'MOTION: %s %d%%' % (gesture, int(min(1.0, held / need) * 100))
        else:
            self.debug_text = 'MOTION: ' + gesture
        if now < self.cooldown_until:
            return None

        if gesture in ('ENTER', 'ESC'):
            need = self.enter_hold if gesture == 'ENTER' else self.esc_hold
            if held < need or self.hold_fired:
                return None
            if _send_vk(VK_RETURN if gesture == 'ENTER' else VK_ESCAPE):
                self.hold_fired = True
                self.cooldown_until = now + self.cooldown
                self.last_action = gesture
                self.last_action_time = now
                self.debug_text = 'MOTION: %s SENT' % gesture
                return gesture
            return None

        if now >= self.next_fire:
            vk = {'UP': VK_UP, 'DOWN': VK_DOWN, 'LEFT': VK_LEFT, 'RIGHT': VK_RIGHT}[gesture]
            if _send_vk(vk):
                self.next_fire = now + self.repeat_interval
                self.cooldown_until = now + self.cooldown
                self.last_action = gesture
                self.last_action_time = now
                self.debug_text = 'MOTION: ' + gesture + ' SENT'
                return gesture
        return None


def avg(a, b):
    return tuple((a[i] + b[i]) * 0.5 for i in range(4))

def lerp(a, b, t):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(4))

def lm_tuple(world, norm, idx):
    w = world[idx]
    n = norm[idx]
    vis = float(getattr(n, "visibility", 1.0))
    pres = float(getattr(n, "presence", 1.0))
    return (float(w.x), float(w.y), float(w.z), max(0.0, min(1.0, min(vis, pres))))

def raw_kinect_order(result, pose_index=0):
    if not result.pose_world_landmarks or not result.pose_landmarks:
        return None, None
    try:
        world = result.pose_world_landmarks[int(pose_index)]
        norm = result.pose_landmarks[int(pose_index)]
    except (IndexError, TypeError, ValueError):
        return None, None
    if len(world) < 33 or len(norm) < 33:
        return None, None

    p = lambda i: lm_tuple(world, norm, i)
    hip_l, hip_r = p(LEFT_HIP), p(RIGHT_HIP)
    sh_l, sh_r = p(LEFT_SHOULDER), p(RIGHT_SHOULDER)
    hip_center = avg(hip_l, hip_r)
    shoulder_center = avg(sh_l, sh_r)
    spine = lerp(hip_center, shoulder_center, 0.52)
    ear_center = avg(p(LEFT_EAR), p(RIGHT_EAR))
    nose = p(NOSE)
    head = (
        (ear_center[0] + nose[0]) * 0.5,
        (ear_center[1] + nose[1]) * 0.5,
        (ear_center[2] + nose[2]) * 0.5,
        min(ear_center[3], nose[3]),
    )
    joints = [
        hip_center, spine, shoulder_center, head,
        sh_l, p(LEFT_ELBOW), p(LEFT_WRIST), p(LEFT_INDEX),
        sh_r, p(RIGHT_ELBOW), p(RIGHT_WRIST), p(RIGHT_INDEX),
        hip_l, p(LEFT_KNEE), p(LEFT_ANKLE), p(LEFT_FOOT_INDEX),
        hip_r, p(RIGHT_KNEE), p(RIGHT_ANKLE), p(RIGHT_FOOT_INDEX),
    ]
    return joints, norm


def raw_pose_candidates(result):
    """Return every valid MediaPipe pose with data used for stable P1/P2 IDs."""
    worlds = getattr(result, "pose_world_landmarks", None) or []
    norms = getattr(result, "pose_landmarks", None) or []
    out = []
    for pose_index in range(min(len(worlds), len(norms), MAX_PLAYERS)):
        joints, norm = raw_kinect_order(result, pose_index)
        if joints is None or norm is None:
            continue
        try:
            cx = (float(norm[LEFT_HIP].x) + float(norm[RIGHT_HIP].x)) * 0.5
            cy = (float(norm[LEFT_HIP].y) + float(norm[RIGHT_HIP].y)) * 0.5
        except Exception:
            continue
        out.append({
            "pose_index": pose_index,
            "raw_joints": joints,
            "norm": norm,
            "center": np.array([cx, cy], dtype=np.float32),
        })
    return out


class MultiPoseIdentityTracker:
    """Keep MediaPipe detections attached to stable P1/P2 Kinect IDs.

    MediaPipe may return two people in a different list order between frames.
    We match each detection to a short motion prediction, so normal side swaps
    do not immediately swap scoring identities. A track is released only after
    the person has genuinely remained outside the frame.
    """
    def __init__(self, max_missing_frames=45):
        self.max_missing_frames = int(max_missing_frames)
        self.centers = [None, None]
        self.velocities = [np.zeros(2, dtype=np.float32) for _ in range(2)]
        self.missing = [self.max_missing_frames + 1, self.max_missing_frames + 1]

    def reset(self):
        self.centers = [None, None]
        self.velocities = [np.zeros(2, dtype=np.float32) for _ in range(2)]
        self.missing = [self.max_missing_frames + 1, self.max_missing_frames + 1]

    def _active(self, index):
        return (
            self.centers[index] is not None
            and self.missing[index] <= self.max_missing_frames
        )

    def _predicted(self, index):
        if self.centers[index] is None:
            return None
        steps = max(1, min(4, self.missing[index] + 1))
        return self.centers[index] + self.velocities[index] * float(steps)

    def _cost(self, track_index, candidate):
        predicted = self._predicted(track_index)
        if predicted is None:
            return 999.0
        delta = candidate["center"] - predicted
        # Horizontal separation is the strongest identity clue in a dance view.
        return float(abs(delta[0]) * 1.35 + abs(delta[1]) * 0.45)

    def assign(self, candidates):
        candidates = list(candidates[:MAX_PLAYERS])
        assigned = [None, None]
        used = set()

        active = [i for i in range(MAX_PLAYERS) if self._active(i)]

        if len(candidates) == 2 and len(active) == 2:
            direct = self._cost(0, candidates[0]) + self._cost(1, candidates[1])
            crossed = self._cost(0, candidates[1]) + self._cost(1, candidates[0])
            order = (0, 1) if direct <= crossed else (1, 0)
            assigned[0], assigned[1] = candidates[order[0]], candidates[order[1]]
            used.update(order)
        else:
            # Preserve every still-active identity first.
            pairs = []
            for track_index in active:
                for candidate_index, candidate in enumerate(candidates):
                    pairs.append((self._cost(track_index, candidate), track_index, candidate_index))
            for _, track_index, candidate_index in sorted(pairs):
                if assigned[track_index] is None and candidate_index not in used:
                    assigned[track_index] = candidates[candidate_index]
                    used.add(candidate_index)

            remaining_tracks = [i for i in range(MAX_PLAYERS) if assigned[i] is None]
            remaining_candidates = [
                i for i in range(len(candidates)) if i not in used
            ]

            if remaining_candidates:
                if not active and len(remaining_candidates) == 2:
                    # Initial IDs follow the mirrored player view: P1 is left,
                    # which is the greater X in the unmirrored inference frame.
                    remaining_candidates.sort(
                        key=lambda i: float(candidates[i]["center"][0]), reverse=True
                    )
                for track_index, candidate_index in zip(remaining_tracks, remaining_candidates):
                    assigned[track_index] = candidates[candidate_index]
                    used.add(candidate_index)

        for track_index, candidate in enumerate(assigned):
            if candidate is None:
                self.missing[track_index] += 1
                if self.missing[track_index] > self.max_missing_frames:
                    self.centers[track_index] = None
                    self.velocities[track_index][:] = 0.0
                continue

            center = candidate["center"]
            previous = self.centers[track_index]
            if previous is not None:
                measured = center - previous
                self.velocities[track_index] = (
                    self.velocities[track_index] * 0.55 + measured * 0.45
                )
            else:
                self.velocities[track_index][:] = 0.0
            self.centers[track_index] = center.copy()
            self.missing[track_index] = 0

        return assigned

class Calibrator:
    def __init__(self, cfg):
        self.cfg = cfg
        self.valid = False
        self.origin = np.zeros(3, dtype=np.float32)
        self.scale = 1.0
        self.x_sign = 1.0
        self.y_sign = 1.0
        self.z_sign = 1.0

    def calibrate(self, j):
        # Need head/hips/ankles/shoulders reasonably visible.
        needed = [0, 3, 4, 8, 12, 14, 16, 18]
        if min(j[i][3] for i in needed) < 0.25:
            return False

        hip = np.array(j[0][:3], dtype=np.float32)
        head = np.array(j[3][:3], dtype=np.float32)
        ankle_mid = (np.array(j[14][:3]) + np.array(j[18][:3])) * 0.5

        raw_height = float(np.linalg.norm(head - ankle_mid))
        if raw_height < 0.4:
            return False

        self.scale = float(self.cfg["target_height_m"]) / raw_height
        self.origin = hip.copy()

        # Force anatomical left shoulder < right shoulder in Kinect X.
        self.x_sign = 1.0 if j[4][0] < j[8][0] else -1.0
        # Force head Y > hip Y.
        self.y_sign = 1.0 if j[3][1] > j[0][1] else -1.0

        if self.cfg.get("x_manual_flip", False):
            self.x_sign *= -1.0
        if self.cfg.get("y_manual_flip", False):
            self.y_sign *= -1.0

        self.valid = True
        return True

    def calibrate_flexible(self, j):
        # Fallback for setups where feet/ankles are outside the camera frame.
        # Standard full-body calibration is always attempted first.
        needed = [0, 3, 4, 8, 12, 16]  # hip/head/shoulders/hips
        if min(j[i][3] for i in needed) < 0.25:
            return False

        hip = np.array(j[0][:3], dtype=np.float32)
        head = np.array(j[3][:3], dtype=np.float32)
        shoulder_center = (np.array(j[4][:3]) + np.array(j[8][:3])) * 0.5

        torso = float(np.linalg.norm(shoulder_center - hip))
        head_to_hip = float(np.linalg.norm(head - hip))
        if torso < 0.18 or head_to_hip < 0.25:
            return False

        # Estimate full body height from visible upper-body proportions.
        estimated_height = max(head_to_hip * 1.95, torso * 3.05)
        self.scale = float(self.cfg["target_height_m"]) / estimated_height
        self.origin = hip.copy()

        self.x_sign = 1.0 if j[4][0] < j[8][0] else -1.0
        self.y_sign = 1.0 if j[3][1] > j[0][1] else -1.0
        if self.cfg.get("x_manual_flip", False):
            self.x_sign *= -1.0
        if self.cfg.get("y_manual_flip", False):
            self.y_sign *= -1.0

        self.valid = True
        return True

    def transform(self, j):
        if not self.valid:
            return None

        out = []
        hip_h = float(self.cfg["hip_height_m"])
        z0 = float(self.cfg["baseline_z_m"])
        depth_gain = float(self.cfg["depth_gain"])

        for x, y, z, conf in j:
            v = np.array([x, y, z], dtype=np.float32) - self.origin
            X = float(v[0] * self.scale * self.x_sign)
            Y = float(v[1] * self.scale * self.y_sign + hip_h)
            Z = float(z0 + v[2] * self.scale * depth_gain)
            out.append((X, Y, Z, conf))
        return out

class HandAnchorFilter:
    """Kinect-like HAND joints.

    The Kinect 20-joint HAND joint sits in the middle of the palm, but the MediaPipe pose
    model only offers a finger landmark (LEFT/RIGHT_INDEX). That landmark jumps and loses
    visibility whenever the hand opens/closes quickly or the fingers are hidden, so Legacy
    saw a "lost / wrong" hand and could give an X even though the dancer was correct.

    When the finger landmark is reliable it is used unchanged. When it is not, the hand is
    continued along the (reliable) forearm - the same thing the Kinect SDK does for an
    "inferred" joint - and its confidence follows the wrist instead of the finger.
    """
    SIDES = ((5, 6, 7), (9, 10, 11))   # elbow, wrist, hand in Kinect 20-joint order

    def __init__(self, cfg):
        self.cfg = cfg
        self.length = [0.10, 0.10]     # learned wrist -> finger-landmark distance (m)

    def apply(self, joints):
        if joints is None or len(joints) < 12 or not self.cfg.get("hand_anchor_enabled", True):
            return joints
        out = list(joints)
        for side, (ei, wi, hi) in enumerate(self.SIDES):
            el, wr, hd = out[ei], out[wi], out[hi]
            if wr[3] < 0.25:
                continue                # wrist itself is unreliable: change nothing
            dx, dy, dz = wr[0] - el[0], wr[1] - el[1], wr[2] - el[2]
            n = math.sqrt(dx * dx + dy * dy + dz * dz)
            if n < 1e-4:
                continue
            ux, uy, uz = dx / n, dy / n, dz / n
            d = math.sqrt((hd[0] - wr[0]) ** 2 + (hd[1] - wr[1]) ** 2 + (hd[2] - wr[2]) ** 2)
            conf = hd[3]
            plausible = 0.03 <= d <= 0.28
            if conf >= 0.55 and plausible:
                self.length[side] = min(0.16, max(0.06, 0.9 * self.length[side] + 0.1 * d))
                continue                # reliable finger landmark: untouched
            w = 0.0 if not plausible else min(1.0, max(0.0, (conf - 0.20) / 0.35))
            L = self.length[side]
            ex, ey, ez = wr[0] + ux * L, wr[1] + uy * L, wr[2] + uz * L
            new_conf = max(conf, 0.85 * min(wr[3], el[3] if el[3] > 0 else wr[3]))
            out[hi] = (w * hd[0] + (1 - w) * ex, w * hd[1] + (1 - w) * ey,
                       w * hd[2] + (1 - w) * ez, min(1.0, new_conf))
        return out


class Smoother:
    """
    Adaptive low-latency smoothing:
    - tiny/jittery movements are smoothed more
    - fast dance movements get almost the current frame immediately
    This avoids the "rubber band" delay of one fixed alpha.

    v1.6.0: wrists, hands, ankles and feet (the joints that make fast, small dance moves)
    follow the camera more quickly (extremity_boost), so quick hand moves are not
    attenuated into something the game scores as an X.
    """
    EXTREMITY = (6, 7, 10, 11, 14, 15, 18, 19)

    def __init__(self, alpha, alpha_fast=0.93, speed_threshold=0.18):
        self.alpha_slow = float(alpha)
        self.alpha_fast = float(alpha_fast)
        self.speed_threshold = float(speed_threshold)
        self.extremity_boost = True
        self.prev = None

    def apply(self, joints):
        if joints is None:
            self.prev = None
            return None

        arr = np.array([[a,b,c,d] for a,b,c,d in joints], dtype=np.float32)

        if self.prev is None:
            self.prev = arr.copy()
            return [tuple(map(float, row)) for row in self.prev]

        delta = np.linalg.norm(arr[:, :3] - self.prev[:, :3], axis=1)

        slow = np.full(len(arr), self.alpha_slow, dtype=np.float32)
        thr = np.full(len(arr), max(self.speed_threshold, 1e-5), dtype=np.float32)
        if self.extremity_boost:
            idx = [i for i in self.EXTREMITY if i < len(arr)]
            slow[idx] = np.minimum(0.90, slow[idx] + 0.14)
            thr[idx] *= 0.45
        slow = np.minimum(slow, self.alpha_fast)

        # Per-joint adaptive alpha. Fast joints (hands/feet during dance moves)
        # follow the camera quickly, nearly removing smoothing latency.
        t = np.clip(delta / thr, 0.0, 1.0)
        alpha = (slow + (self.alpha_fast - slow) * t)[:, None]

        self.prev[:, :3] = alpha * arr[:, :3] + (1.0 - alpha) * self.prev[:, :3]
        self.prev[:, 3] = arr[:, 3]

        return [tuple(map(float, row)) for row in self.prev]



class JointStabilityFilter:
    """
    Keeps a joint alive for only a few frames when MediaPipe briefly loses it.
    This is meant to reduce random X/miss streaks caused by one-frame confidence
    drops, while still giving up quickly if tracking is genuinely lost.
    """
    def __init__(self, cfg):
        self.cfg = cfg
        self.prev = None
        self.hold = None

    def reset(self):
        self.prev = None
        self.hold = None

    def apply(self, joints):
        if joints is None:
            self.reset()
            return None

        arr = np.array(joints, dtype=np.float32)

        if not self.cfg.get("scoring_stability_enabled", True):
            self.prev = arr.copy()
            self.hold = np.zeros(len(arr), dtype=np.int32)
            return [tuple(map(float, row)) for row in arr]

        if self.prev is None or self.hold is None:
            self.prev = arr.copy()
            self.hold = np.zeros(len(arr), dtype=np.int32)
            return [tuple(map(float, row)) for row in arr]

        low_conf = float(self.cfg.get("scoring_low_conf", 0.18))
        prev_conf = float(self.cfg.get("scoring_prev_conf", 0.30))
        max_hold = int(self.cfg.get("scoring_hold_frames", 4))

        for i in range(len(arr)):
            cur_c = float(arr[i, 3])
            old_c = float(self.prev[i, 3])

            if cur_c < low_conf and old_c >= prev_conf and self.hold[i] < max_hold:
                # Very short temporal hold: keep last reliable XYZ and decay confidence.
                self.hold[i] += 1
                arr[i, :3] = self.prev[i, :3]
                arr[i, 3] = max(low_conf, old_c * (0.88 ** self.hold[i]))
            else:
                self.hold[i] = 0

        self.prev = arr.copy()
        return [tuple(map(float, row)) for row in arr]


class CameraSpaceXTracker:
    def __init__(self, cfg):
        self.cfg = cfg
        self.offset = 0.0
        self.valid = False

    def reset(self):
        self.offset = 0.0
        self.valid = False

    def update(self, norm):
        if norm is None or not self.cfg.get("camera_x_slot_tracking", True):
            return 0.0

        try:
            cam_x = (float(norm[LEFT_HIP].x) + float(norm[RIGHT_HIP].x)) * 0.5
        except Exception:
            return self.offset if self.valid else 0.0

        # BUGFIX V9.3:
        # MediaPipe reads the original unmirrored camera frame, while the
        # player-facing Kinect preview is mirrored. Legacy coach-slot selection
        # therefore received left/right movement in the opposite direction.
        #
        # Reverse ONLY the camera-space translation used for coach selection.
        # The tracked joint geometry itself is intentionally untouched so this
        # cannot invert dance/scoring movements.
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

        # TEST3 Coach Assist: amplify only the left/right body translation
        # that Legacy uses for coach-slot selection. Joint tracking/scoring
        # itself is unchanged.
        if self.cfg.get("coach_assist_enabled", True):
            target *= float(self.cfg.get("coach_assist_multiplier", 1.35))
            max_m = float(self.cfg.get("coach_assist_max_m", 1.35))
            target = float(np.clip(target, -max_m, max_m))

        alpha = float(np.clip(self.cfg.get("camera_x_smoothing", 0.42), 0.05, 1.0))

        if not self.valid:
            self.offset = target
            self.valid = True
        else:
            self.offset = self.offset * (1.0 - alpha) + target * alpha

        return self.offset


def apply_camera_space_translation(joints, norm, tracker, cfg):
    if joints is None:
        return None
    dx = tracker.update(norm)
    arr = np.array(joints, dtype=np.float32)
    arr[:, 0] += dx
    return [tuple(map(float, row)) for row in arr]


def apply_slot_snap(joints, cfg):
    """Make HipCenter X more decisive for Legacy's coach-slot assignment.

    Keeps full-body relative pose intact and shifts the whole skeleton together,
    so scoring geometry remains unchanged while player selection becomes less
    ambiguous near slot boundaries.
    """
    if joints is None or not cfg.get("slot_snap_enabled", True):
        return joints

    arr = np.array(joints, dtype=np.float32)
    hip_x = float(arr[0, 0])

    # Emphasize lateral movement without creating huge jumps.
    gain = float(cfg.get("slot_snap_gain", 1.35))
    dead = float(cfg.get("slot_snap_deadzone", 0.06))

    if abs(hip_x) < dead:
        target_x = 0.0
    else:
        target_x = hip_x * gain

    dx = target_x - hip_x
    arr[:, 0] += dx
    return [tuple(map(float, row)) for row in arr]


class SharedWriter:
    def __init__(self):
        self.mm = mmap.mmap(-1, SHARED_SIZE, tagname=SHARED_NAME)
        self.seq = 0
        self.write(None)

    def write(self, joints):
        tracked = 1 if joints is not None else 0
        self.seq += 1
        if not (self.seq & 1):
            self.seq += 1

        self.mm.seek(0)
        self.mm.write(struct.pack(HEADER_FMT, MAGIC, VERSION, self.seq, tracked, int(time.time()*1000)))
        if joints is None:
            for _ in range(JOINT_COUNT):
                self.mm.write(struct.pack(JOINT_FMT, 0,0,0,0))
        else:
            for j in joints:
                self.mm.write(struct.pack(JOINT_FMT, *j))

        self.seq += 1
        self.mm.seek(8)
        self.mm.write(struct.pack("<I", self.seq))

    def close(self):
        self.mm.close()


class SharedMultiWriter:
    """Atomic two-body bridge consumed by Kinect10 V10.7."""
    def __init__(self):
        self.mm = mmap.mmap(-1, MULTI_SHARED_SIZE, tagname=MULTI_SHARED_NAME)
        self.seq = 0
        self.write([None, None])

    def write(self, players):
        bodies = list(players[:MAX_PLAYERS])
        while len(bodies) < MAX_PLAYERS:
            bodies.append(None)
        tracked_mask = sum((1 << i) for i, joints in enumerate(bodies) if joints is not None)

        self.seq += 1
        if not (self.seq & 1):
            self.seq += 1

        self.mm.seek(0)
        self.mm.write(struct.pack(
            HEADER_FMT,
            MULTI_MAGIC,
            MULTI_VERSION,
            self.seq,
            tracked_mask,
            int(time.time() * 1000),
        ))
        for joints in bodies:
            if joints is None:
                for _ in range(JOINT_COUNT):
                    self.mm.write(struct.pack(JOINT_FMT, 0, 0, 0, 0))
            else:
                for joint in joints[:JOINT_COUNT]:
                    self.mm.write(struct.pack(JOINT_FMT, *joint))

        self.seq += 1
        self.mm.seek(8)
        self.mm.write(struct.pack("<I", self.seq))

    def close(self):
        self.mm.close()


class PlayerTrackingState:
    """A complete copy of the proven P1 post-processing chain for one ID."""
    def __init__(self, cfg, smooth_alpha, smooth_alpha_fast, speed_threshold, player_index):
        self.cfg = cfg
        self.player_index = int(player_index)
        self.calibrator = Calibrator(cfg)
        self.smoother = Smoother(smooth_alpha, smooth_alpha_fast, speed_threshold)
        self.smoother.extremity_boost = bool(cfg.get("extremity_responsive", True))
        self.hand_anchor = HandAnchorFilter(cfg)
        self.stability = JointStabilityFilter(cfg)
        self.camera_x_tracker = CameraSpaceXTracker(cfg)
        self.body_found_since = None

    def reset_filters(self, reset_calibration=False):
        if reset_calibration:
            self.calibrator = Calibrator(self.cfg)
        self.smoother.prev = None
        self.stability.reset()
        self.camera_x_tracker.reset()
        self.body_found_since = None

    def process(self, raw_joints, norm):
        transformed = None

        if raw_joints is not None and not self.calibrator.valid:
            if self.body_found_since is None:
                self.body_found_since = time.time()

            if self.calibrator.calibrate(raw_joints):
                self.body_found_since = None
                self.smoother.prev = None
                self.stability.reset()
                print(f"[OK] P{self.player_index + 1} AUTO KALIBRACJA GOTOWA")
                print("     scale =", self.calibrator.scale,
                      "x_sign =", self.calibrator.x_sign,
                      "y_sign =", self.calibrator.y_sign)
            elif self.cfg.get("flexible_calibration_enabled", True):
                delay = float(self.cfg.get("flexible_calibration_delay_sec", 4.0))
                if time.time() - self.body_found_since >= delay:
                    if self.calibrator.calibrate_flexible(raw_joints):
                        self.body_found_since = None
                        self.smoother.prev = None
                        self.stability.reset()
                        print(f"[OK] P{self.player_index + 1} FLEXIBLE AUTO KALIBRACJA GOTOWA")
                        print("     scale =", self.calibrator.scale,
                              "x_sign =", self.calibrator.x_sign,
                              "y_sign =", self.calibrator.y_sign)
        elif raw_joints is None and not self.calibrator.valid:
            self.body_found_since = None

        if raw_joints is not None and self.calibrator.valid:
            raw_joints = self.hand_anchor.apply(raw_joints)
            transformed = self.calibrator.transform(raw_joints)
            transformed = self.smoother.apply(transformed)
            transformed = self.stability.apply(transformed)
            transformed = apply_camera_space_translation(
                transformed, norm, self.camera_x_tracker, self.cfg
            )
            transformed = apply_slot_snap(transformed, self.cfg)

        return transformed



class FaceFollowPTZ:
    """Software pan/zoom that keeps the player's face near the center.

    This does NOT move the physical webcam. It crops and rescales the frame
    sent to Legacy, similar to an auto-framing camera. The same transform is
    applied to the player-index mask so RGB and silhouette stay aligned.
    """
    def __init__(self, cfg):
        self.cfg = cfg
        self.cx = 0.5
        self.cy = 0.38
        self.valid = False

    def reset(self):
        self.cx = 0.5
        self.cy = 0.38
        self.valid = False

    def update_from_norm(self, norm):
        if norm is None:
            return

        candidates = []
        for idx in (NOSE, LEFT_EAR, RIGHT_EAR):
            lm = norm[idx]
            vis = float(getattr(lm, "visibility", 1.0))
            pres = float(getattr(lm, "presence", 1.0))
            if min(vis, pres) >= 0.18:
                candidates.append((float(lm.x), float(lm.y)))

        if not candidates:
            return

        tx = sum(p[0] for p in candidates) / len(candidates)
        ty = sum(p[1] for p in candidates) / len(candidates)
        ty -= float(self.cfg.get("face_follow_y_bias", 0.08))

        tx = float(np.clip(tx, 0.0, 1.0))
        ty = float(np.clip(ty, 0.0, 1.0))

        a = float(self.cfg.get("face_follow_smoothing", 0.20))
        a = float(np.clip(a, 0.02, 1.0))
        if not self.valid:
            self.cx, self.cy = tx, ty
            self.valid = True
        else:
            self.cx = self.cx * (1.0 - a) + tx * a
            self.cy = self.cy * (1.0 - a) + ty * a

    def apply(self, frame, mask=None):
        if not self.cfg.get("face_follow_enabled", True) or not self.valid:
            return frame, mask

        h, w = frame.shape[:2]
        zoom = max(1.0, float(self.cfg.get("face_follow_zoom", 1.22)))

        crop_w = max(160, int(w / zoom))
        crop_h = max(120, int(h / zoom))

        center_x = int(self.cx * w)
        center_y = int(self.cy * h)

        x0 = int(np.clip(center_x - crop_w // 2, 0, max(0, w - crop_w)))
        y0 = int(np.clip(center_y - crop_h // 2, 0, max(0, h - crop_h)))
        x1, y1 = x0 + crop_w, y0 + crop_h

        out_frame = cv2.resize(frame[y0:y1, x0:x1], (w, h), interpolation=cv2.INTER_LINEAR)

        out_mask = mask
        if mask is not None:
            out_mask = cv2.resize(mask[y0:y1, x0:x1], (w, h), interpolation=cv2.INTER_NEAREST)

        return out_frame, out_mask


class SharedImageWriter:
    def __init__(self):
        self.mm = mmap.mmap(-1, IMAGE_SHARED_SIZE, tagname=IMAGE_SHARED_NAME)
        self.seq = 0
        self.write(None, None, False)

    def write(self, bgra, mask320, tracked):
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
            self.mm.write(b"\x00" * IMAGE_BGRA_SIZE)
        else:
            arr = np.ascontiguousarray(bgra, dtype=np.uint8)
            self.mm.write(arr.tobytes())

        if mask320 is None:
            self.mm.write(b"\x00" * IMAGE_MASK_SIZE)
        else:
            arr = np.ascontiguousarray(mask320, dtype=np.uint8)
            self.mm.write(arr.tobytes())

        self.seq += 1
        self.mm.seek(8)
        self.mm.write(struct.pack("<I", self.seq))

    def close(self):
        self.mm.close()


class SharedMultiImageWriter:
    """V2 camera bridge with a byte-valued Kinect player index mask."""
    def __init__(self):
        self.mm = mmap.mmap(
            -1, MULTI_IMAGE_SHARED_SIZE, tagname=MULTI_IMAGE_SHARED_NAME
        )
        self.seq = 0
        self.write(None, None, 0)

    def write(self, bgra, player_index_mask320, tracked_mask):
        self.seq += 1
        if not (self.seq & 1):
            self.seq += 1

        self.mm.seek(0)
        self.mm.write(struct.pack(
            IMAGE_HEADER_FMT,
            MULTI_IMAGE_MAGIC,
            MULTI_IMAGE_VERSION,
            self.seq,
            int(tracked_mask) & 0x3,
            IMAGE_W,
            IMAGE_H,
            int(time.time() * 1000),
        ))

        if bgra is None:
            self.mm.write(b"\x00" * IMAGE_BGRA_SIZE)
        else:
            self.mm.write(np.ascontiguousarray(bgra, dtype=np.uint8).tobytes())

        if player_index_mask320 is None:
            self.mm.write(b"\x00" * IMAGE_MASK_SIZE)
        else:
            self.mm.write(
                np.ascontiguousarray(player_index_mask320, dtype=np.uint8).tobytes()
            )

        self.seq += 1
        self.mm.seek(8)
        self.mm.write(struct.pack("<I", self.seq))

    def close(self):
        self.mm.close()


def build_player_mask(norm, width, height, fast=False):
    """Create a robust body mask from MediaPipe pose landmarks.

    This is intentionally wider than the skeleton lines so Legacy gets a
    player-shaped region for its native Kinect player preview.
    """
    mask = np.zeros((height, width), dtype=np.uint8)
    if norm is None:
        return mask

    def pt(idx):
        lm = norm[idx]
        vis = float(getattr(lm, "visibility", 1.0))
        pres = float(getattr(lm, "presence", 1.0))
        if min(vis, pres) < 0.18:
            return None
        x = int(np.clip(lm.x, 0.0, 1.0) * (width - 1))
        y = int(np.clip(lm.y, 0.0, 1.0) * (height - 1))
        return (x, y)

    # Torso.
    ls, rs, lh, rh = pt(LEFT_SHOULDER), pt(RIGHT_SHOULDER), pt(LEFT_HIP), pt(RIGHT_HIP)
    if all(v is not None for v in (ls, rs, lh, rh)):
        torso = np.array([ls, rs, rh, lh], dtype=np.int32)
        cv2.fillConvexPoly(mask, torso, 255)

    # Head/neck region.
    # v8.1: make the head much more generous. MediaPipe's face landmarks
    # sit around eyes/nose/ears, so a simple circle on the nose misses
    # forehead/hair. Build an ellipse centered slightly ABOVE the nose
    # and connect it solidly to the shoulders/neck.
    nose = pt(NOSE)
    le, re = pt(LEFT_EAR), pt(RIGHT_EAR)

    if nose is not None:
        if le is not None and re is not None:
            ear_dx = max(1, abs(re[0] - le[0]))
            head_w = max(int(ear_dx * 1.55), int(width * 0.10))
            ear_y = int((le[1] + re[1]) * 0.5)
            face_center_x = int((le[0] + re[0] + nose[0]) / 3.0)
            # Shift upward so forehead/hair are included.
            face_center_y = int(min(nose[1], ear_y) - head_w * 0.18)
            axes = (max(22, head_w // 2), max(28, int(head_w * 0.62)))
            cv2.ellipse(mask, (face_center_x, face_center_y), axes, 0, 0, 360, 255, -1)
        else:
            radius = max(30, int(width * 0.055))
            cv2.circle(mask, (nose[0], nose[1] - radius // 4), radius, 255, -1)

    if le is not None and re is not None:
        cv2.line(mask, le, re, max(28, int(width * 0.055)), 255)

    # Thick neck connection so the player mask is one continuous blob.
    if nose is not None and ls is not None and rs is not None:
        neck = (int((ls[0] + rs[0]) * 0.5), int((ls[1] + rs[1]) * 0.5))
        cv2.line(mask, nose, neck, max(26, int(width * 0.05)), 255, cv2.LINE_AA)

    # Limbs. Thick strokes approximate the Kinect player-index silhouette.
    limb_pairs = [
        (LEFT_SHOULDER, LEFT_ELBOW), (LEFT_ELBOW, LEFT_WRIST), (LEFT_WRIST, LEFT_INDEX),
        (RIGHT_SHOULDER, RIGHT_ELBOW), (RIGHT_ELBOW, RIGHT_WRIST), (RIGHT_WRIST, RIGHT_INDEX),
        (LEFT_HIP, LEFT_KNEE), (LEFT_KNEE, LEFT_ANKLE), (LEFT_ANKLE, LEFT_FOOT_INDEX),
        (RIGHT_HIP, RIGHT_KNEE), (RIGHT_KNEE, RIGHT_ANKLE), (RIGHT_ANKLE, RIGHT_FOOT_INDEX),
        (LEFT_SHOULDER, LEFT_HIP), (RIGHT_SHOULDER, RIGHT_HIP),
    ]
    thickness = max(18, int(width * 0.035))
    for a, b in limb_pairs:
        pa, pb = pt(a), pt(b)
        if pa is not None and pb is not None:
            cv2.line(mask, pa, pb, 255, thickness, cv2.LINE_AA)
            cv2.circle(mask, pa, thickness // 2, 255, -1)
            cv2.circle(mask, pb, thickness // 2, 255, -1)

    # Fill small holes and soften jagged borders.
    if fast:
        kernel = np.ones((5, 5), np.uint8)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel, iterations=1)
        mask = cv2.dilate(mask, np.ones((3, 3), np.uint8), iterations=1)
    else:
        kernel = np.ones((9, 9), np.uint8)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel, iterations=2)
        mask = cv2.dilate(mask, np.ones((5, 5), np.uint8), iterations=1)
    return mask



def build_full_body_mask(result, norm, width, height, pose_index=0):
    """
    v8.3: Prefer MediaPipe's real person segmentation mask.
    This gives Legacy a Kinect-like full-body player-index silhouette,
    including head, torso, arms and legs, instead of only a thickened skeleton.
    Falls back to the pose-derived mask if segmentation is unavailable.

    v1.7.0 BETA: the morphology / connected-components chain now runs at
    build_full_body_mask.scale (default 0.5) of the output size and the result is
    scaled back up. Same silhouette (IoU ~0.985) for about a third of the CPU time.
    scale = 1.0 reproduces the old full-resolution behaviour exactly.
    """
    try:
        if getattr(result, "segmentation_masks", None):
            seg = result.segmentation_masks[int(pose_index)]
            view = seg.numpy_view()
            if view.ndim == 3:
                view = view[:, :, 0]
            scale = float(getattr(build_full_body_mask, "scale", 0.5))

            if scale >= 0.99:
                arr = np.array(view, dtype=np.float32)
                arr = cv2.resize(arr, (width, height), interpolation=cv2.INTER_LINEAR)
                mask = (arr >= 0.22).astype(np.uint8) * 255
                mask = cv2.morphologyEx(
                    mask, cv2.MORPH_CLOSE, np.ones((11, 11), np.uint8), iterations=2
                )
                mask = cv2.dilate(mask, np.ones((5, 5), np.uint8), iterations=1)
            else:
                sw = max(16, int(width * scale))
                sh = max(16, int(height * scale))
                small = cv2.resize(np.ascontiguousarray(view, dtype=np.float32), (sw, sh),
                                   interpolation=cv2.INTER_LINEAR)
                mask = (small >= 0.22).astype(np.uint8) * 255
                kc = 2 * int(round((21.0 * scale - 1.0) / 2.0)) + 1      # 2 iterations of 11x11 at full size
                kd = max(3, 2 * int(round((5.0 * scale - 1.0) / 2.0)) + 1)
                mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((kc, kc), np.uint8), iterations=1)
                mask = cv2.dilate(mask, np.ones((kd, kd), np.uint8), iterations=1)

            num, labels, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
            if num > 1:
                best = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
                mask = (labels == best).astype(np.uint8) * 255

            if mask.shape[1] != width or mask.shape[0] != height:
                mask = cv2.resize(mask, (width, height), interpolation=cv2.INTER_LINEAR)
                mask = (mask >= 127).astype(np.uint8) * 255
            return mask
    except Exception as e:
        # Keep gameplay alive even if segmentation isn't supported by this
        # MediaPipe build; use the old pose-based mask instead.
        pass

    return build_player_mask(norm, width, height)


build_full_body_mask.scale = 0.5


def mirror_pose_landmarks(norm):
    if norm is None:
        return None

    class PreviewLM:
        pass

    mirrored = []
    for lm in norm:
        q = PreviewLM()
        q.x = 1.0 - float(lm.x)
        q.y = float(lm.y)
        q.z = float(getattr(lm, "z", 0.0))
        q.visibility = float(getattr(lm, "visibility", 1.0))
        q.presence = float(getattr(lm, "presence", 1.0))
        mirrored.append(q)
    return mirrored


def draw_pose(frame, norm, line_color=(0,255,0), point_color=(0,255,255), label=None):
    if norm is None:
        return
    h, w = frame.shape[:2]
    pts = {}
    for i, lm in enumerate(norm):
        pts[i] = (int(lm.x*w), int(lm.y*h), float(getattr(lm, "visibility", 1.0)))

    edges = [
        (LEFT_SHOULDER,RIGHT_SHOULDER),(LEFT_HIP,RIGHT_HIP),
        (LEFT_SHOULDER,LEFT_ELBOW),(LEFT_ELBOW,LEFT_WRIST),(LEFT_WRIST,LEFT_INDEX),
        (RIGHT_SHOULDER,RIGHT_ELBOW),(RIGHT_ELBOW,RIGHT_WRIST),(RIGHT_WRIST,RIGHT_INDEX),
        (LEFT_SHOULDER,LEFT_HIP),(RIGHT_SHOULDER,RIGHT_HIP),
        (LEFT_HIP,LEFT_KNEE),(LEFT_KNEE,LEFT_ANKLE),(LEFT_ANKLE,LEFT_FOOT_INDEX),
        (RIGHT_HIP,RIGHT_KNEE),(RIGHT_KNEE,RIGHT_ANKLE),(RIGHT_ANKLE,RIGHT_FOOT_INDEX),
    ]
    for a,b in edges:
        if pts[a][2] > .2 and pts[b][2] > .2:
            cv2.line(frame, pts[a][:2], pts[b][:2], line_color, 2, cv2.LINE_AA)
    for i in set(sum(([a,b] for a,b in edges), [])):
        if pts[i][2] > .2:
            cv2.circle(frame, pts[i][:2], 4, point_color, -1, cv2.LINE_AA)

    if label and pts.get(NOSE, (0, 0, 0))[2] > .2:
        x, y = pts[NOSE][:2]
        y = max(22, y - 25)
        cv2.putText(frame, str(label), (max(5, x - 16), y),
                    cv2.FONT_HERSHEY_SIMPLEX, .58, line_color, 2, cv2.LINE_AA)


def get_tracking_diagnostic(raw_joints, norm, transformed, calibrator,
                            body_found_since, tracking_fps, cfg):
    """Describe existing tracker state without changing tracking or scoring."""
    if raw_joints is None or norm is None:
        return (
            "NO PERSON DETECTED",
            "Step into view. Keep your full body visible.",
            (0, 90, 255),
        )

    visibility = [float(getattr(lm, "visibility", 1.0)) for lm in norm]
    avg_visibility = sum(visibility) / max(1, len(visibility))

    if transformed is not None:
        if tracking_fps > 0 and tracking_fps < 12:
            return (
                "TRACKED - LOW FPS",
                "Try the Low-End PC preset.",
                (0, 210, 255),
            )
        if avg_visibility < 0.45:
            return (
                "TRACKING UNSTABLE",
                "Improve lighting. Show your hands and feet.",
                (0, 210, 255),
            )
        return (
            "TRACKED - READY TO DANCE",
            "Skeleton active. Sent to Legacy.",
            (60, 230, 90),
        )

    # Pose landmarks exist but calibration has not completed yet.
    standard_needed = (0, 3, 4, 8, 12, 14, 16, 18)
    min_standard_conf = min(float(raw_joints[i][3]) for i in standard_needed)
    elapsed = 0.0 if body_found_since is None else max(
        0.0, time.time() - body_found_since
    )
    flexible_delay = float(cfg.get("flexible_calibration_delay_sec", 4.0))

    if min_standard_conf < 0.25 and elapsed < flexible_delay:
        return (
            "POSE FOUND - SHOW MORE BODY",
            "Move back. Show your hands and feet.",
            (0, 210, 255),
        )
    if cfg.get("flexible_calibration_enabled", True) and elapsed >= flexible_delay:
        return (
            "FLEXIBLE CALIBRATION",
            "Hold still and face the camera.",
            (0, 210, 255),
        )
    return (
        "AUTO CALIBRATING",
        "Hold still while the skeleton calibrates.",
        (0, 210, 255),
    )


class LatestFrameCamera:
    """
    Continuously drains the webcam on a background thread and keeps ONLY
    the newest frame. This prevents camera-buffer backlog from turning into
    visible skeleton delay when MediaPipe inference takes longer than a frame.
    """
    def __init__(self, cap, preprocess=None):
        self.cap = cap
        self.preprocess = preprocess
        self.lock = threading.Lock()
        self.frame_ready = threading.Condition(self.lock)
        self.latest = None
        self.sequence = 0
        self.ok = False
        self.running = True

        self._fps_frames = 0
        self._fps_value = 0.0
        self._fps_t0 = time.perf_counter()

        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def _loop(self):
        boost_current_thread_priority(highest=True)
        while self.running:
            ok, frame = self.cap.read()
            if not ok:
                time.sleep(0.002)
                continue
            if self.preprocess is not None:
                try:
                    frame = self.preprocess(frame)
                except Exception:
                    pass
            now = time.perf_counter()
            with self.frame_ready:
                self.latest = frame
                self.sequence += 1
                self.ok = True
                self._fps_frames += 1
                elapsed = now - self._fps_t0
                if elapsed >= 1.0:
                    self._fps_value = self._fps_frames / elapsed
                    self._fps_frames = 0
                    self._fps_t0 = now
                self.frame_ready.notify_all()

    def get_fps(self):
        with self.lock:
            return float(self._fps_value)

    def read(self):
        with self.lock:
            if not self.ok or self.latest is None:
                return False, None, self.sequence
            return True, self.latest, self.sequence

    def read_new(self, previous_sequence, timeout=0.05):
        """Wait briefly for a genuinely new camera frame.

        V10.2 returned the same cached frame as fast as the CPU could request it,
        so MediaPipe could process one physical camera frame many times. Waiting
        here removes that duplicate inference without changing pose/scoring data.
        """
        with self.frame_ready:
            if self.sequence == previous_sequence and self.running:
                self.frame_ready.wait(timeout=timeout)
            if (not self.ok or self.latest is None
                    or self.sequence == previous_sequence):
                return False, None, previous_sequence
            return True, self.latest, self.sequence

    def release(self):
        self.running = False
        if self.thread.is_alive():
            self.thread.join(timeout=0.4)
        self.cap.release()




_ICON_ALIASES = ("LegacySensor.ico", "legacy_sensor.ico", "legacysensor.ico")

def _resolve_asset(base, name):
    """v1.6.1: the application icon may be called LegacySensor.ico or legacy_sensor.ico - accept both."""
    p = os.path.join(base, name)
    if os.path.basename(name).lower() in ("legacysensor.ico", "legacy_sensor.ico") and not os.path.exists(p):
        for alt in _ICON_ALIASES:
            q = os.path.join(base, alt)
            if os.path.exists(q):
                return q
    return p

def _runtime_asset_path(name):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return _resolve_asset(base, name)


_BACK_TO_APP_REQUESTED = False
_BACK_BUTTON_RECT = (28, 474, 220, 518)

def _draw_rounded_rect_cv(img, pt1, pt2, color, radius=12, thickness=-1):
    x1, y1 = pt1
    x2, y2 = pt2
    radius = max(2, min(radius, (x2-x1)//2, (y2-y1)//2))
    if thickness < 0:
        cv2.rectangle(img, (x1+radius, y1), (x2-radius, y2), color, -1)
        cv2.rectangle(img, (x1, y1+radius), (x2, y2-radius), color, -1)
        cv2.circle(img, (x1+radius, y1+radius), radius, color, -1)
        cv2.circle(img, (x2-radius, y1+radius), radius, color, -1)
        cv2.circle(img, (x1+radius, y2-radius), radius, color, -1)
        cv2.circle(img, (x2-radius, y2-radius), radius, color, -1)
    else:
        cv2.rectangle(img, (x1+radius, y1), (x2-radius, y2), color, thickness)
        cv2.rectangle(img, (x1, y1+radius), (x2, y2-radius), color, thickness)
        cv2.ellipse(img, (x1+radius, y1+radius), (radius, radius), 0, 180, 270, color, thickness)
        cv2.ellipse(img, (x2-radius, y1+radius), (radius, radius), 0, 270, 360, color, thickness)
        cv2.ellipse(img, (x1+radius, y2-radius), (radius, radius), 0, 90, 180, color, thickness)
        cv2.ellipse(img, (x2-radius, y2-radius), (radius, radius), 0, 0, 90, color, thickness)

def _tracking_mouse_callback(event, x, y, flags, param):
    global _BACK_TO_APP_REQUESTED
    if event not in (cv2.EVENT_LBUTTONDOWN, cv2.EVENT_LBUTTONUP):
        return
    x1, y1, x2, y2 = _BACK_BUTTON_RECT
    # Keep the real button hitbox, but also accept a generous area around it.
    # This avoids OpenCV backend/window-resize coordinate differences on Windows.
    if (x1 - 18) <= x <= (x2 + 18) and (y1 - 18) <= y <= (y2 + 18):
        _BACK_TO_APP_REQUESTED = True

def _cv_window_closed(name, since=0.0, grace=2.5):
    """True once the user has closed an OpenCV window with its X button.

    cv2.imshow() silently re-creates a closed window on the next frame, which made the
    app "close and open again" and impossible to quit. Callers must check this and leave
    their loop instead.
    """
    try:
        if time.perf_counter() - since < grace:
            return False
        return cv2.getWindowProperty(name, cv2.WND_PROP_VISIBLE) < 1
    except Exception:
        return False


def _relaunch_legacy_sensor():
    """
    Relaunch the UI cleanly.
    PyInstaller one-file apps need a fresh extraction environment; otherwise
    the child can inherit the parent's temporary bundle and fail to import cv2.
    """
    try:
        env = os.environ.copy()
        env["LEGACY_SKIP_INTRO"] = "1"      # v1.6.1: coming back from a session -> no intro / title screen again
        if getattr(sys, "frozen", False):
            env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
            subprocess.Popen([sys.executable], env=env, close_fds=True)
        else:
            subprocess.Popen(
                [sys.executable, os.path.abspath(__file__)],
                env=env,
                close_fds=True
            )
        return True
    except Exception as e:
        print("[WARN] Could not relaunch Legacy Sensor:", e)
        return False

_TRACKING_BG_CACHE = {}

def _set_cv_window_icon(window_name):
    """Best-effort Windows icon for OpenCV's Phone Sensor monitor window."""
    if os.name != "nt": return
    try:
        import ctypes
        from ctypes import wintypes
        hwnd = ctypes.windll.user32.FindWindowW(None, window_name)
        if not hwnd: return
        icon_path = _qt_asset("LegacySensor.ico")
        if not os.path.exists(icon_path): return
        IMAGE_ICON=1; LR_LOADFROMFILE=0x00000010; LR_DEFAULTSIZE=0x00000040
        hicon = ctypes.windll.user32.LoadImageW(None, icon_path, IMAGE_ICON, 0, 0, LR_LOADFROMFILE|LR_DEFAULTSIZE)
        if hicon:
            ctypes.windll.user32.SendMessageW(hwnd, 0x0080, 1, hicon)
            ctypes.windll.user32.SendMessageW(hwnd, 0x0080, 0, hicon)
    except Exception as e:
        print("[PHONE SENSOR] icon setup warning:", e)


def make_tracking_preview_canvas(camera_frame, canvas_w=960, canvas_h=540,
                                 camera_w=None, camera_h=None):
    """
    Branded tracking window:
    - same dance/confetti background as the app
    - SMALL live camera preview in the upper-left
    - one Back to App button at the bottom-left
    """
    global _BACK_BUTTON_RECT

    key = (canvas_w, canvas_h)
    base = _TRACKING_BG_CACHE.get(key)

    if base is None:
        bg_path = _runtime_asset_path("LegacySensor_dance_bg.png")
        bg = cv2.imread(bg_path, cv2.IMREAD_COLOR) if os.path.exists(bg_path) else None

        if bg is None:
            base = np.full((canvas_h, canvas_w, 3), 248, dtype=np.uint8)
        else:
            h, w = bg.shape[:2]
            scale = max(canvas_w / max(w, 1), canvas_h / max(h, 1))
            nw, nh = max(1, int(w * scale)), max(1, int(h * scale))
            bg = cv2.resize(bg, (nw, nh), interpolation=cv2.INTER_AREA)
            x = max(0, (nw - canvas_w) // 2)
            y = max(0, (nh - canvas_h) // 2)
            base = bg[y:y + canvas_h, x:x + canvas_w].copy()

            # Same soft, readable fade as the launcher.
            white = np.full_like(base, 255)
            base = cv2.addWeighted(base, 0.50, white, 0.50, 0)

        _TRACKING_BG_CACHE[key] = base

    canvas = base.copy()

    # Header
    cv2.putText(
        canvas, "Legacy Sensor by ItsVexor",
        (28, 42), cv2.FONT_HERSHEY_SIMPLEX, 0.78,
        (35, 28, 42), 2, cv2.LINE_AA
    )

    if camera_frame is not None:
        ch, cw = camera_frame.shape[:2]

        # Small, lightweight preview — intentionally much smaller than V7.2.
        if camera_w is None:
            camera_w = 280
        if camera_h is None:
            camera_h = int(camera_w * ch / max(cw, 1))

        # Never let the preview become huge.
        camera_w = min(camera_w, 300)
        camera_h = min(camera_h, 225)

        frame = cv2.resize(
            camera_frame, (camera_w, camera_h),
            interpolation=cv2.INTER_AREA
        )

        x0, y0 = 28, 70
        x1, y1 = x0 + camera_w, y0 + camera_h

        # Soft shadow + white border to mimic a card.
        _draw_rounded_rect_cv(
            canvas, (x0 + 6, y0 + 6), (x1 + 6, y1 + 6),
            (220, 216, 225), radius=14, thickness=-1
        )
        _draw_rounded_rect_cv(
            canvas, (x0 - 3, y0 - 3), (x1 + 3, y1 + 3),
            (255, 255, 255), radius=14, thickness=-1
        )

        # Rounded clipping for the CAMERA IMAGE itself.
        # Visual-only: this happens after tracking has already produced the preview,
        # so pose detection / scoring / Kinect output are untouched.
        roi = canvas[y0:y1, x0:x1]
        mask = np.zeros((camera_h, camera_w), dtype=np.uint8)
        r = 14

        # Filled rounded-rectangle mask.
        cv2.rectangle(mask, (r, 0), (camera_w - r - 1, camera_h - 1), 255, -1)
        cv2.rectangle(mask, (0, r), (camera_w - 1, camera_h - r - 1), 255, -1)
        cv2.circle(mask, (r, r), r, 255, -1)
        cv2.circle(mask, (camera_w - r - 1, r), r, 255, -1)
        cv2.circle(mask, (r, camera_h - r - 1), r, 255, -1)
        cv2.circle(mask, (camera_w - r - 1, camera_h - r - 1), r, 255, -1)

        # Composite only the visible rounded portion of the frame.
        inv = cv2.bitwise_not(mask)
        bg_part = cv2.bitwise_and(roi, roi, mask=inv)
        cam_part = cv2.bitwise_and(frame, frame, mask=mask)
        canvas[y0:y1, x0:x1] = cv2.add(bg_part, cam_part)

        # Thin light border around the rounded camera viewport.
        _draw_rounded_rect_cv(
            canvas, (x0, y0), (x1, y1),
            (245, 242, 248), radius=r, thickness=2
        )

    # One bottom button only: Back to App
    btn_x1, btn_y1 = 28, canvas_h - 64
    btn_x2, btn_y2 = 220, canvas_h - 20
    _BACK_BUTTON_RECT = (btn_x1, btn_y1, btn_x2, btn_y2)

    _draw_rounded_rect_cv(
        canvas, (btn_x1, btn_y1), (btn_x2, btn_y2),
        (163, 79, 255), radius=12, thickness=-1
    )

    # Simple drawn back arrow — no emoji.
    cv2.line(canvas, (btn_x1 + 22, btn_y1 + 22), (btn_x1 + 34, btn_y1 + 13),
             (255,255,255), 2, cv2.LINE_AA)
    cv2.line(canvas, (btn_x1 + 22, btn_y1 + 22), (btn_x1 + 34, btn_y1 + 31),
             (255,255,255), 2, cv2.LINE_AA)
    cv2.line(canvas, (btn_x1 + 22, btn_y1 + 22), (btn_x1 + 44, btn_y1 + 22),
             (255,255,255), 2, cv2.LINE_AA)

    cv2.putText(
        canvas, "Back to App!",
        (btn_x1 + 54, btn_y1 + 29),
        cv2.FONT_HERSHEY_SIMPLEX, 0.54,
        (255,255,255), 1, cv2.LINE_AA
    )

    return canvas


def _get_tracking_window_canvas_size(default_w=960, default_h=540):
    """
    Match the rendered canvas to the CURRENT OpenCV window size.
    This prevents OpenCV from stretching a fixed 960x540 image when the user
    maximizes the window. The background grows; the webcam card stays ~280x210.
    """
    try:
        x, y, w, h = cv2.getWindowImageRect(
            "Legacy Sensor by ItsVexor v1.7.0 BETA"
        )
        if w >= 520 and h >= 320:
            return int(w), int(h)
    except Exception:
        pass
    return default_w, default_h


_CAMERA_SOURCES = []


def _camera_backend_candidates():
    """Backend list used to discover real Windows capture sources."""
    if os.name == "nt":
        return [
            ("DirectShow", cv2.CAP_DSHOW),
            ("Media Foundation", cv2.CAP_MSMF),
            ("Automatic", cv2.CAP_ANY),
        ]
    return [("Automatic", cv2.CAP_ANY)]


def _backend_from_name(name):
    for backend_name, backend in _camera_backend_candidates():
        if backend_name == name:
            return backend
    return cv2.CAP_ANY


def _camera_source_for(logical_index):
    try:
        logical_index = int(logical_index)
    except Exception:
        logical_index = 0
    if 0 <= logical_index < len(_CAMERA_SOURCES):
        return _CAMERA_SOURCES[logical_index]
    return {"logical": logical_index, "index": logical_index, "backend_name": "Automatic", "backend": cv2.CAP_ANY,
            "label": f"Camera {logical_index}"}


def _camera_label(logical_index):
    return _camera_source_for(logical_index).get("label", f"Camera {logical_index}")


def _probe_camera_pair(native_index, backend_name, backend, seconds=0.9):
    """Return an opened capture only if this exact index/backend produces frames."""
    cap = None
    try:
        cap = cv2.VideoCapture(native_index, backend)
        if cap is None or not cap.isOpened():
            if cap is not None:
                cap.release()
            return None
        try:
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        except Exception:
            pass
        deadline = time.time() + max(0.25, float(seconds))
        while time.time() < deadline:
            ok, frame = cap.read()
            if ok and frame is not None and getattr(frame, "size", 0) > 0:
                return cap
            time.sleep(0.03)
    except Exception:
        pass
    try:
        if cap is not None:
            cap.release()
    except Exception:
        pass
    return None


def detect_camera_sources(max_index=8, commit=True):
    """
    Discover backend-specific camera sources.

    The important part is that Camera N is no longer just an integer.  On
    Windows, index 1 in DirectShow can be a different device than index 1 in
    Media Foundation.  We therefore preserve the exact (index, backend) pair
    that produced a real frame and use that same pair in Camera Test,
    Photo Booth and the actual tracking session.
    """
    global _CAMERA_SOURCES
    sources = []

    old_log_level = None
    try:
        if hasattr(cv2, "getLogLevel"):
            old_log_level = cv2.getLogLevel()
        if hasattr(cv2, "setLogLevel"):
            cv2.setLogLevel(0)
    except Exception:
        pass

    try:
        for backend_name, backend in _camera_backend_candidates():
            # CAP_ANY is only a fallback; backend-specific sources are preferred.
            if backend_name == "Automatic" and sources:
                continue
            misses = 0
            found_here = 0
            for native_index in range(max_index + 1):
                cap = _probe_camera_pair(native_index, backend_name, backend, seconds=0.65)
                if cap is None:
                    # Device indices are contiguous: stop after a couple of misses instead of
                    # probing all 9 indices on every backend (the main cause of slow starts).
                    misses += 1
                    if misses >= (2 if found_here else 3):
                        break
                    continue
                misses = 0
                found_here += 1
                try:
                    actual_backend = cap.getBackendName()
                except Exception:
                    actual_backend = backend_name
                try:
                    cap.release()
                except Exception:
                    pass

                logical = len(sources)
                label = f"Camera {logical} · {backend_name}"
                sources.append({
                    "logical": logical,
                    "index": native_index,
                    "backend_name": backend_name,
                    "backend": backend,
                    "actual_backend": actual_backend,
                    "label": label,
                })
    finally:
        try:
            if old_log_level is not None and hasattr(cv2, "setLogLevel"):
                cv2.setLogLevel(old_log_level)
        except Exception:
            pass

    if not sources:
        sources = [{"logical":0,"index":0,"backend_name":"Automatic","backend":cv2.CAP_ANY,
                    "actual_backend":"Automatic","label":"Camera 0 · Automatic","_fallback":True}]

    if commit:
        _CAMERA_SOURCES = sources
        if not sources[0].get("_fallback"):
            _write_camera_cache(sources)
    return list(sources)


def open_camera(index, warmup_seconds=0.0, require_frame=False, backend_name=None, native_index=None):
    """
    Open the exact source selected in the UI.

    `index` is the logical UI slot.  If backend/native index are supplied from
    saved settings they take priority.  No fallback to another physical camera
    is allowed after a source was explicitly selected.
    """
    src = _camera_source_for(index)
    if native_index is None:
        native_index = src.get("index", index)
    if backend_name is None:
        backend_name = src.get("backend_name", "Automatic")
    backend = _backend_from_name(backend_name)

    cap = None
    try:
        cap = cv2.VideoCapture(int(native_index), backend)
        if cap is not None and cap.isOpened():
            try:
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            except Exception:
                pass
            print(f"[CAMERA] Logical Camera {index} -> native {native_index} via {backend_name}")
            return cap
    except Exception:
        pass

    try:
        if cap is not None:
            cap.release()
    except Exception:
        pass
    return None


def detect_available_cameras(max_index=8):
    sources = detect_camera_sources(max_index=max_index)
    return [s["logical"] for s in sources]


CAMERA_CACHE_FILE = os.path.join(_user_data_dir(), "camera_sources_cache.json")


def _read_camera_cache():
    try:
        with open(CAMERA_CACHE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        out = []
        for s in data.get("sources", []):
            name = str(s.get("backend_name", "Automatic"))
            out.append({"logical": len(out), "index": int(s.get("index", len(out))),
                        "backend_name": name, "backend": _backend_from_name(name),
                        "actual_backend": s.get("actual_backend", name),
                        "label": f"Camera {len(out)} · {name}"})
        return out
    except Exception:
        return []


def _write_camera_cache(sources):
    try:
        data = {"sources": [{"index": int(s["index"]), "backend_name": s["backend_name"],
                             "actual_backend": s.get("actual_backend", s["backend_name"])}
                            for s in sources]}
        with open(CAMERA_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception:
        pass


def _startup_camera_list(cfg):
    """Instant camera list for the first paint: last known sources + the saved selection.
    The real scan runs in the background after the window is already visible."""
    global _CAMERA_SOURCES
    sources = _read_camera_cache()
    saved_native = cfg.get("selected_camera_native_index", None)
    saved_backend = cfg.get("selected_camera_backend", None)
    if saved_native is not None and saved_backend:
        try:
            if not any(int(s["index"]) == int(saved_native) and s["backend_name"] == saved_backend
                       for s in sources):
                sources.append({"logical": len(sources), "index": int(saved_native),
                                "backend_name": str(saved_backend),
                                "backend": _backend_from_name(str(saved_backend)),
                                "actual_backend": str(saved_backend), "label": ""})
        except Exception:
            pass
    if not sources:
        name = "DirectShow" if os.name == "nt" else "Automatic"
        sources = [{"logical": 0, "index": 0, "backend_name": name,
                    "backend": _backend_from_name(name), "actual_backend": name, "label": ""}]
    for i, s in enumerate(sources):
        s["logical"] = i
        s["label"] = f"Camera {i} · {s['backend_name']}"
    _CAMERA_SOURCES = sources
    return [s["logical"] for s in sources]


def _start_background_camera_scan(win):
    """Scan webcams on a worker thread; swap the list in on the UI thread when done."""
    holder = {"done": False, "sources": None}

    def work():
        try:
            holder["sources"] = detect_camera_sources(commit=False)
        except Exception as e:
            print("[CAMERA] background scan failed:", e)
        finally:
            holder["done"] = True

    threading.Thread(target=work, daemon=True, name="camera-scan").start()
    timer = QTimer(win)
    timer.setInterval(250)

    def poll():
        if not holder["done"]:
            return
        timer.stop()
        try:
            win._apply_scanned_cameras(holder["sources"])
        except Exception as e:
            print("[CAMERA] could not apply scan result:", e)

    timer.timeout.connect(poll)
    timer.start()
    win._camera_scan_timer = timer


def choose_camera(requested_index=None):
    if requested_index is not None:
        print(f"[CAMERA] Using camera {requested_index} from --camera")
        return requested_index

    print("[CAMERA] Searching for available cameras...")
    cfg = load_saved_user_settings(cfg)
    if requested_camera is None:
        requested_camera = cfg.get("selected_camera", None)

    cameras = detect_available_cameras()

    if not cameras:
        print("[WARN] No camera was detected during the scan.")
        print("[INFO] Trying Camera 0 as fallback.")
        return 0

    if len(cameras) == 1:
        print(f"[CAMERA] Found Camera {cameras[0]} - selected automatically.")
        return cameras[0]

    print("")
    print("Available cameras:")
    for index in cameras:
        print(f"  [{index}] Camera {index}")
    print("")

    while True:
        try:
            value = input(f"Select camera ({'/'.join(map(str, cameras))}) [default {cameras[0]}]: ").strip()
        except (EOFError, OSError):
            value = ""

        if value == "":
            selected = cameras[0]
            break

        try:
            selected = int(value)
        except ValueError:
            print("[WARN] Please enter one of the camera numbers shown above.")
            continue

        if selected in cameras:
            break

        print("[WARN] That camera was not found. Choose one from the list.")

    print(f"[CAMERA] Selected Camera {selected}")
    return selected




SETTINGS_FILE = os.path.join(_user_data_dir(), "LegacySensor_settings.json")
_LEGACY_SETTINGS_FILE = "LegacySensor_settings.json"   # old location: current working directory

def load_saved_user_settings(cfg):
    try:
        path = SETTINGS_FILE if os.path.exists(SETTINGS_FILE) else _LEGACY_SETTINGS_FILE
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, dict):
                cfg.update(saved)
    except Exception as e:
        print("[SETTINGS] Could not load saved settings:", e)
    return cfg

def save_user_settings(cfg):
    try:
        keep = {
            "selected_camera": cfg.get("selected_camera", 0),
            "selected_camera_native_index": cfg.get("selected_camera_native_index", cfg.get("selected_camera",0)),
            "selected_camera_backend": cfg.get("selected_camera_backend", "Automatic"),
            "camera_rotation": int(cfg.get("camera_rotation", 0)),
            "player_count": 2 if int(cfg.get("player_count", 1)) == 2 else 1,
            "music_enabled": bool(cfg.get("music_enabled", True)),
            "sfx_enabled": bool(cfg.get("sfx_enabled", True)),
            "master_volume": max(0, min(100, int(cfg.get("master_volume", 70)))),
            "performance_mode": cfg.get("performance_mode", False),
            "high_fps_mode": cfg.get("high_fps_mode", False),
            "coach_assist_enabled": cfg.get("coach_assist_enabled", True),
            "face_follow_enabled": cfg.get("face_follow_enabled", True),
            "motion_smoothing_mode": cfg.get("motion_smoothing_mode", "Balanced"),
            "scoring_stability_enabled": cfg.get("scoring_stability_enabled", True),
            "flexible_calibration_enabled": cfg.get("flexible_calibration_enabled", True),
            "preview_mode": cfg.get("preview_mode", "Low"),
            "priority_boost_enabled": cfg.get("priority_boost_enabled", True),
            "camera_fps": cfg.get("camera_fps", 0),
            "camera_width": cfg.get("camera_width", 640),
            "camera_height": cfg.get("camera_height", 480),
            # v1.6.1 Appearance & Themes
            "seasonal_theme": str(cfg.get("seasonal_theme", "auto")).lower(),
            "seasonal_audio": bool(cfg.get("seasonal_audio", True)),
            "seasonal_animations": bool(cfg.get("seasonal_animations", True)),
            "seasonal_webs": bool(cfg.get("seasonal_webs", True)),
        }
        # Keep hand-added advanced options (e.g. skeleton_output_hz) instead of wiping them.
        merged = {}
        for path in (SETTINGS_FILE, _LEGACY_SETTINGS_FILE):
            if os.path.exists(path):
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        old = json.load(f)
                    if isinstance(old, dict):
                        merged = old
                        break
                except Exception:
                    pass
        merged.update(keep)
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(merged, f, indent=2)
    except Exception as e:
        print("[SETTINGS] Could not save settings:", e)

def apply_preset_to_vars(name, mode_var, smoothing_var, scoring_var,
                         flexible_var, preview_var, priority_var,
                         face_var, coach_var):
    if name == "Low-End PC":
        mode_var.set("High FPS")
        smoothing_var.set("Responsive")
        scoring_var.set(True)
        flexible_var.set(True)
        preview_var.set("Status Only")
        priority_var.set(True)
        face_var.set(False)
        coach_var.set(True)
    elif name == "Stable Scoring":
        mode_var.set("Balanced")
        smoothing_var.set("Balanced")
        scoring_var.set(True)
        flexible_var.set(True)
        preview_var.set("Low")
        priority_var.set(True)
        face_var.set(True)
        coach_var.set(True)
    else:
        mode_var.set("Balanced")
        smoothing_var.set("Balanced")
        scoring_var.set(True)
        flexible_var.set(True)
        preview_var.set("Low")
        priority_var.set(True)
        face_var.set(True)
        coach_var.set(True)





class ToggleSwitch(QPushButton):
    """Reliable animated switch - QPushButton makes click/toggle behavior explicit."""
    def __init__(self, checked=False, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(bool(checked))
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(48, 26)
        self.setFocusPolicy(Qt.NoFocus)
        self.setFlat(True)
        self._offset = 24.0 if self.isChecked() else 4.0
        self._anim = QPropertyAnimation(self, b"offset", self)
        self._anim.setDuration(150)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.toggled.connect(self._animate)

    def _get_offset(self):
        return self._offset

    def _set_offset(self, value):
        self._offset = float(value)
        self.update()

    offset = Property(float, _get_offset, _set_offset)

    def _animate(self, checked):
        self._anim.stop()
        self._anim.setStartValue(self._offset)
        self._anim.setEndValue(24.0 if checked else 4.0)
        self._anim.start()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#FF4FA3") if self.isChecked() else QColor("#D4D0D8"))
        p.drawRoundedRect(0, 2, 48, 22, 11, 11)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(int(self._offset), 5, 16, 16)
        p.end()


class ToggleControl(QWidget):
    """Switch + live Enabled/Disabled label, closer to the mockup and easier to understand."""
    def __init__(self, checked=False, parent=None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(9)

        self.switch = ToggleSwitch(checked)
        self.label = QLabel()
        self.label.setMinimumWidth(62)
        self.label.setStyleSheet("font-weight:700; color:#3B3640;")
        row.addWidget(self.switch)
        row.addWidget(self.label)

        self.switch.toggled.connect(self._sync)
        self._sync(self.switch.isChecked())

    def _sync(self, checked):
        self.label.setText("Enabled" if checked else "Disabled")
        self.label.setStyleSheet(
            "font-weight:700; color:#2F2A33;" if checked
            else "font-weight:700; color:#9A949E;"
        )

    def isChecked(self):
        return self.switch.isChecked()

    def setChecked(self, value):
        self.switch.setChecked(bool(value))


class AudioSettingsControl(QWidget):
    """Compact translucent music/SFX switches with a rounded volume slider."""
    musicToggled = Signal(bool)
    sfxToggled = Signal(bool)
    volumeChanged = Signal(int)

    def __init__(self, music_enabled=True, sfx_enabled=True, volume=70, parent=None):
        super().__init__(parent)
        self.setObjectName("AudioControl")
        self.setMinimumWidth(405)
        self.setFixedHeight(62)
        self.setStyleSheet("""
            QWidget#AudioControl {
                background:rgba(245,243,247,218);
                border:1px solid rgba(205,198,214,175);
                border-radius:12px;
            }
            QWidget#AudioControl QLabel {
                background:transparent;
                border:none;
            }
            QLabel#AudioLabel {
                color:#625B68;
                font-size:9px;
                font-weight:800;
                letter-spacing:0.5px;
            }
            QLabel#AudioValue {
                color:#D92984;
                background:rgba(255,255,255,205);
                border:1px solid rgba(222,214,229,190);
                border-radius:8px;
                padding:2px 7px;
                font-size:10px;
                font-weight:900;
            }
            QSlider::groove:horizontal {
                height:6px;
                background:rgba(126,117,135,46);
                border-radius:3px;
            }
            QSlider::sub-page:horizontal {
                background:#FF4FA3;
                border-radius:3px;
            }
            QSlider::add-page:horizontal {
                background:rgba(126,117,135,46);
                border-radius:3px;
            }
            QSlider::handle:horizontal {
                width:17px;
                height:17px;
                margin:-6px 0;
                background:white;
                border:2px solid #FF4FA3;
                border-radius:9px;
            }
            QSlider::handle:horizontal:hover {
                background:#FFF0F7;
            }
        """)

        row = QHBoxLayout(self)
        row.setContentsMargins(12, 7, 12, 7)
        row.setSpacing(13)

        def switch_group(text, checked):
            box = QWidget()
            lay = QVBoxLayout(box)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(2)
            label = QLabel(text)
            label.setObjectName("AudioLabel")
            switch = ToggleSwitch(checked)
            lay.addWidget(label, 0, Qt.AlignHCenter)
            lay.addWidget(switch, 0, Qt.AlignHCenter)
            return box, switch

        music_box, self.music_switch = switch_group("MUSIC", music_enabled)
        sfx_box, self.sfx_switch = switch_group("SFX", sfx_enabled)
        row.addWidget(music_box)
        row.addWidget(sfx_box)

        separator = QFrame()
        separator.setFrameShape(QFrame.VLine)
        separator.setStyleSheet("color:rgba(159,150,169,80); background:transparent;")
        row.addWidget(separator)

        volume_box = QWidget()
        volume_lay = QVBoxLayout(volume_box)
        volume_lay.setContentsMargins(0, 0, 0, 0)
        volume_lay.setSpacing(3)
        volume_top = QHBoxLayout()
        volume_top.setContentsMargins(0, 0, 0, 0)
        volume_title = QLabel("MASTER VOLUME")
        volume_title.setObjectName("AudioLabel")
        self.volume_value = QLabel()
        self.volume_value.setObjectName("AudioValue")
        volume_top.addWidget(volume_title)
        volume_top.addStretch(1)
        volume_top.addWidget(self.volume_value)
        volume_lay.addLayout(volume_top)

        self.volume_slider = QSlider(Qt.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setSingleStep(5)
        self.volume_slider.setPageStep(10)
        self.volume_slider.setFixedWidth(190)
        self.volume_slider.setCursor(Qt.PointingHandCursor)
        self.volume_slider.setValue(max(0, min(100, int(volume))))
        volume_lay.addWidget(self.volume_slider)
        row.addWidget(volume_box, 1)

        self.music_switch.toggled.connect(self.musicToggled.emit)
        self.sfx_switch.toggled.connect(self.sfxToggled.emit)
        self.volume_slider.valueChanged.connect(self._volume_changed)
        self._volume_changed(self.volume_slider.value(), emit=False)

    def _volume_changed(self, value, emit=True):
        value = int(value)
        self.volume_value.setText(f"{value}%")
        if emit:
            self.volumeChanged.emit(value)

    def musicEnabled(self):
        return self.music_switch.isChecked()

    def sfxEnabled(self):
        return self.sfx_switch.isChecked()

    def volume(self):
        return int(self.volume_slider.value())


class VectorIconBox(QWidget):
    """Small pastel icon tile drawn with QPainter so icons stay sharp in the EXE."""
    def __init__(self, kind, accent="#7C4DFF", parent=None):
        super().__init__(parent)
        self.kind = kind
        self.accent = QColor(accent)
        self.setFixedSize(50, 50)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        bg = self.accent.lighter(190)
        p.setPen(Qt.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(self.rect(), 11, 11)

        pen = QPen(self.accent)
        pen.setWidth(2)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        cx, cy = 24, 24

        k = self.kind
        if k == "camera":
            p.drawEllipse(15, 12, 18, 18)
            p.drawEllipse(20, 17, 8, 8)
            p.drawLine(17, 31, 31, 31)
            p.drawLine(20, 31, 18, 36)
            p.drawLine(28, 31, 30, 36)
        elif k == "tracking":
            p.drawEllipse(14, 14, 20, 20)
            p.drawEllipse(20, 20, 8, 8)
        elif k == "coach":
            p.drawEllipse(20, 12, 8, 8)
            p.drawLine(24, 20, 24, 31)
            p.drawLine(24, 23, 17, 28)
            p.drawLine(24, 23, 31, 28)
            p.drawLine(24, 31, 18, 37)
            p.drawLine(24, 31, 30, 37)
        elif k == "smooth":
            from math import sin, pi
            pts = []
            for i in range(25):
                x = 10 + i * 1.15
                y = 24 + sin(i / 24 * 2 * pi) * 8
                pts.append((int(x), int(y)))
            for a, b in zip(pts, pts[1:]):
                p.drawLine(a[0], a[1], b[0], b[1])
        elif k == "score":
            p.drawEllipse(12, 12, 24, 24)
            p.drawEllipse(17, 17, 14, 14)
            p.drawLine(24, 8, 24, 15)
            p.drawLine(24, 33, 24, 40)
            p.drawLine(8, 24, 15, 24)
            p.drawLine(33, 24, 40, 24)
        elif k == "calibration":
            p.drawLine(24, 10, 24, 38)
            p.drawLine(24, 10, 19, 15)
            p.drawLine(24, 10, 29, 15)
            p.drawLine(24, 38, 19, 33)
            p.drawLine(24, 38, 29, 33)
        elif k == "preview":
            p.drawRect(13, 15, 22, 18)
            p.drawLine(18, 35, 30, 35)
            p.drawLine(24, 33, 24, 38)
        elif k == "face":
            p.drawEllipse(15, 15, 18, 18)
            p.drawLine(10, 24, 16, 24)
            p.drawLine(32, 24, 38, 24)
            p.drawLine(24, 10, 24, 16)
            p.drawLine(24, 32, 24, 38)
        elif k == "rotation":
            # Camera-orientation icon matching the existing thin vector set.
            p.drawArc(QRect(13, 13, 22, 22), 35 * 16, 285 * 16)
            p.drawLine(34, 12, 34, 20)
            p.drawLine(34, 12, 27, 14)
            p.drawRoundedRect(QRect(19, 19, 11, 14), 2, 2)
        elif k == "audio":
            # Simple speaker and sound waves, matching the existing line icons.
            p.drawLine(13, 22, 19, 22)
            p.drawLine(13, 22, 13, 28)
            p.drawLine(13, 28, 19, 28)
            p.drawLine(19, 22, 26, 16)
            p.drawLine(26, 16, 26, 34)
            p.drawLine(26, 34, 19, 28)
            p.drawArc(QRect(24, 18, 12, 14), -60 * 16, 120 * 16)
            p.drawArc(QRect(24, 14, 18, 22), -55 * 16, 110 * 16)
        elif k == "players":
            # Two simple bodies without emoji or platform-dependent glyphs.
            p.drawEllipse(13, 13, 7, 7)
            p.drawLine(16, 20, 16, 31)
            p.drawLine(16, 23, 10, 27)
            p.drawLine(16, 31, 12, 37)
            p.drawEllipse(28, 13, 7, 7)
            p.drawLine(31, 20, 31, 31)
            p.drawLine(31, 23, 37, 27)
            p.drawLine(31, 31, 35, 37)

        p.end()


class FancyComboBox(QComboBox):
    """Rounded translucent combo with a hand-drawn chevron instead of the Windows arrow."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(38)
        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet("""
            QComboBox {
                background: rgba(245,243,247,225);
                color: #17141C;
                border: 1px solid rgba(198,191,207,180);
                border-radius: 10px;
                padding: 7px 42px 7px 13px;
                min-width: 205px;
            }
            QComboBox:hover {
                background: rgba(240,237,244,238);
                border-color: rgba(162,150,178,210);
            }
            QComboBox:focus {
                border: 1px solid #9C72E8;
                background: rgba(248,246,250,245);
            }
            QComboBox::drop-down {
                border: none;
                width: 38px;
                background: transparent;
            }
            QComboBox::down-arrow {
                image: none;
                width: 0px;
                height: 0px;
            }
            QComboBox QAbstractItemView {
                background: rgba(255,255,255,250);
                color: #17141C;
                selection-background-color: #7A36E8;
                selection-color: white;
                border: 1px solid #DED7E5;
                border-radius: 8px;
                padding: 5px;
                outline: 0;
            }
        """)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor("#514A57"))
        pen.setWidth(2)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        x = self.width() - 22
        y = self.height() // 2 - 1
        p.drawLine(x - 4, y - 2, x, y + 2)
        p.drawLine(x, y + 2, x + 4, y - 2)
        p.end()


def _draw_nav_icon(kind, color="#2B2730", size=24):
    """Crisp non-emoji sidebar icons drawn with QPainter."""
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)

    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)

    pen = QPen(QColor(color))
    pen.setWidthF(1.9)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)

    c = size / 2.0

    if kind == "settings":
        # gear: ring + 8 short teeth
        p.drawEllipse(int(c-4.2), int(c-4.2), 8, 8)
        p.drawEllipse(int(c-1.5), int(c-1.5), 3, 3)
        teeth = [
            (c,3,c,6), (c,size-3,c,size-6),
            (3,c,6,c), (size-3,c,size-6,c),
            (5,5,7.2,7.2), (size-5,size-5,size-7.2,size-7.2),
            (5,size-5,7.2,size-7.2), (size-5,5,size-7.2,7.2)
        ]
        for x1,y1,x2,y2 in teeth:
            p.drawLine(int(x1),int(y1),int(x2),int(y2))

    elif kind == "camera":
        # compact camera outline with lens
        p.drawRoundedRect(3, 7, size-6, size-10, 3, 3)
        p.drawEllipse(int(c-4), int(c-2), 8, 8)
        p.drawLine(7, 7, 9, 4)
        p.drawLine(9, 4, 15, 4)
        p.drawLine(15, 4, 17, 7)

    elif kind == "tracking":
        # smooth tracking waveform
        pts = [
            (3,c), (6,c), (8,c-3.5), (10,c+4.5),
            (12,c-6), (14,c+5), (17,c-3), (19,c), (size-3,c)
        ]
        for a,b in zip(pts, pts[1:]):
            p.drawLine(int(a[0]),int(a[1]),int(b[0]),int(b[1]))

    elif kind == "phone":
        # phone outline + wireless arcs
        p.drawRoundedRect(7, 3, size-14, size-6, 3, 3)
        p.drawLine(int(c-2), size-6, int(c+2), size-6)
        p.drawArc(2, 5, 8, 8, 45*16, 90*16)
        p.drawArc(size-10, 5, 8, 8, 45*16, -90*16)

    elif kind == "party":
        # two people
        p.drawEllipse(int(c-8), 5, 6, 6)
        p.drawArc(int(c-11), 13, 12, 8, 0, 180*16)
        p.drawEllipse(int(c+2), 5, 6, 6)
        p.drawArc(int(c-1), 13, 12, 8, 0, 180*16)

    elif kind == "player":
        p.drawRoundedRect(3, 4, size-6, size-8, 4, 4)
        p.drawEllipse(int(c-3), 7, 6, 6)
        p.drawArc(7, 13, size-14, 7, 0, 180*16)

    elif kind == "customize":
        p.drawLine(5, size-5, size-7, 7)
        p.drawLine(size-8, 4, size-8, 9)
        p.drawLine(size-11, 6, size-5, 6)
        p.drawLine(5, 5, 5, 9)
        p.drawLine(3, 7, 7, 7)

    elif kind == "challenges":
        p.drawRoundedRect(7, 5, size-14, 9, 2, 2)
        p.drawArc(3, 6, 7, 8, 90*16, 180*16)
        p.drawArc(size-10, 6, 7, 8, -90*16, 180*16)
        p.drawLine(int(c), 14, int(c), 19)
        p.drawLine(8, 20, size-8, 20)

    elif kind == "quiz":
            p.drawRoundedRect(3, 5, size-6, size-10, 4, 4)
            p.drawEllipse(7, 9, 3, 3)
            p.drawEllipse(size-10, 9, 3, 3)
            p.drawLine(8, size-7, size-8, size-7)
            p.drawLine(int(c), 8, int(c), 14)
    elif kind == "gift":
        # gift box + ribbon
        p.drawRoundedRect(4, 9, size-8, size-7, 2, 2)
        p.drawLine(3, 9, size-3, 9)
        p.drawLine(int(c), 9, int(c), size-3)
        p.drawArc(int(c)-7, 3, 7, 7, 0, 180*16)
        p.drawArc(int(c), 3, 7, 7, 0, 180*16)

    elif kind == "collection":
        # open book
        p.drawLine(4,6,4,size-5)
        p.drawLine(4,6,int(c)-1,8)
        p.drawLine(int(c)-1,8,int(c)-1,size-5)
        p.drawLine(int(c)+1,8,size-4,6)
        p.drawLine(size-4,6,size-4,size-5)
        p.drawLine(4,size-5,int(c)-1,size-3)
        p.drawLine(int(c)+1,size-3,size-4,size-5)
        p.drawLine(int(c),8,int(c),size-3)

    elif kind == "results":
        p.drawRoundedRect(4, 13, 4, 7, 1, 1)
        p.drawRoundedRect(10, 9, 4, 11, 1, 1)
        p.drawRoundedRect(16, 5, 4, 15, 1, 1)

    elif kind == "photobooth":
        p.drawRoundedRect(3, 7, size-6, size-10, 3, 3)
        p.drawEllipse(int(c-4), int(c-2), 8, 8)
        p.drawLine(7, 7, 9, 4)
        p.drawLine(9, 4, 15, 4)
        p.drawLine(15, 4, 17, 7)
        p.drawLine(size-5, 3, size-5, 7)
        p.drawLine(size-7, 5, size-3, 5)

    elif kind == "stickers":
        p.drawRoundedRect(4, 7, 12, 12, 3, 3)
        p.drawRoundedRect(9, 4, 11, 11, 3, 3)
        p.drawEllipse(8, 11, 3, 3)

    elif kind == "trash":
        p.drawRoundedRect(7, 8, size-14, size-11, 2, 2)
        p.drawLine(5, 7, size-5, 7)
        p.drawLine(9, 4, size-9, 4)
        p.drawLine(10, 11, 10, size-5)
        p.drawLine(size-10, 11, size-10, size-5)

    elif kind == "retake":
        p.drawArc(4, 4, size-8, size-8, 40*16, 285*16)
        p.drawLine(4, 8, 4, 3)
        p.drawLine(4, 3, 9, 3)

    elif kind == "download":
        p.drawLine(int(c), 4, int(c), 15)
        p.drawLine(int(c), 15, 8, 11)
        p.drawLine(int(c), 15, size-8, 11)
        p.drawRoundedRect(4, 17, size-8, 4, 1, 1)

    elif kind == "smaller":
        p.drawEllipse(4, 4, size-8, size-8)
        p.drawLine(8, int(c), size-8, int(c))

    elif kind == "larger":
        p.drawEllipse(4, 4, size-8, size-8)
        p.drawLine(8, int(c), size-8, int(c))
        p.drawLine(int(c), 8, int(c), size-8)

    elif kind == "about":
        p.drawEllipse(3, 3, size-6, size-6)
        p.drawLine(int(c), int(c-1), int(c), int(c+6))
        p.drawEllipse(int(c-1), 6, 2, 2)

    p.end()
    return QIcon(pix)


def _draw_preset_icon(kind, color="#2B2730", size=20):
    """Small crisp non-emoji icons for Quick Preset buttons."""
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(color))
    pen.setWidthF(1.9)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    c = size / 2.0

    if kind == "recommended":
        # 5-point star drawn as lines, no emoji glyph
        from math import cos, sin, pi
        pts = []
        for i in range(10):
            ang = -pi/2 + i*pi/5
            r = 7 if i % 2 == 0 else 3.2
            pts.append((c + cos(ang)*r, c + sin(ang)*r))
        for a, b in zip(pts, pts[1:] + [pts[0]]):
            p.drawLine(int(a[0]), int(a[1]), int(b[0]), int(b[1]))
    elif kind == "lowend":
        # laptop outline
        p.drawRoundedRect(4, 4, size-8, size-10, 2, 2)
        p.drawLine(2, size-4, size-2, size-4)
        p.drawLine(6, size-6, size-6, size-6)
    elif kind == "stable":
        # target / scoring reticle
        p.drawEllipse(4, 4, size-8, size-8)
        p.drawEllipse(7, 7, size-14, size-14)
        p.drawLine(int(c), 1, int(c), 5)
        p.drawLine(int(c), size-1, int(c), size-5)
        p.drawLine(1, int(c), 5, int(c))
        p.drawLine(size-1, int(c), size-5, int(c))
    p.end()
    return QIcon(pix)


def _draw_action_icon(kind, color="#FFFFFF", size=22):
    """Crisp custom bottom-bar icons; no emoji/font glyphs."""
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)

    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)

    pen = QPen(QColor(color))
    pen.setWidthF(1.9)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)

    if kind == "play":
        # outlined play button / launch symbol
        p.drawRoundedRect(3, 3, size - 6, size - 6, 5, 5)
        pts = [
            (int(size * 0.43), int(size * 0.31)),
            (int(size * 0.43), int(size * 0.69)),
            (int(size * 0.70), int(size * 0.50)),
        ]
        poly = QPolygon([QPoint(x, y) for x, y in pts])
        p.setBrush(QBrush(QColor(color)))
        p.drawPolygon(poly)

    elif kind == "save":
        # clean floppy/save icon in vector form
        p.drawRoundedRect(4, 3, size - 8, size - 6, 2, 2)
        p.drawRect(7, 4, size - 14, 6)
        p.drawRoundedRect(7, 13, size - 14, size - 18, 1, 1)
        p.drawLine(size - 8, 4, size - 8, 9)

    p.end()
    return QIcon(pix)


class EqualizerWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(116, 34)
        self.phase = 0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(160)

    def pause(self):
        self.timer.stop()

    def resume(self):
        if not self.timer.isActive():
            self.timer.start(160)

    def _tick(self):
        self.phase = (self.phase + 1) % 10
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        for i in range(12):
            h = 6 + ((i * 5 + self.phase * 3) % 20)
            x = 4 + i * 9
            y = 30 - h
            col = QColor("#FF4FA3" if i < 6 else "#54D4C6")
            p.fillRect(x, y, 5, h, col)
        p.end()


class StatusPanel(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("StatusPanel")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(18, 7, 14, 7)
        lay.setSpacing(12)

        self.check = QLabel("✓")
        self.check.setAlignment(Qt.AlignCenter)
        self.check.setFixedSize(32, 32)
        self.check.setStyleSheet(
            "background:#17201A; color:#54D776; border:2px solid #43B861;"
            "border-radius:16px; font-weight:900; font-size:18px;"
        )
        lay.addWidget(self.check)

        copy = QVBoxLayout()
        copy.setSpacing(0)
        self.title = QLabel("Ready to Start!")
        self.title.setStyleSheet("color:white;font-size:14px;font-weight:800;")
        self.sub = QLabel("Legacy Sensor is ready.")
        self.sub.setStyleSheet("color:#D8D3DB;font-size:10px;")
        copy.addWidget(self.title)
        copy.addWidget(self.sub)
        lay.addLayout(copy, 1)

        self.eq = EqualizerWidget()
        lay.addWidget(self.eq)

    def set_state(self, title, sub=""):
        self.title.setText(title)
        self.sub.setText(sub)


class _ConfettiField:
    """Slow, soft confetti drifting down behind the main window content (v1.6.1)."""
    COLORS = ("#FF2D95", "#7B3FE4", "#29B6F6", "#FFC400", "#2EC4B6", "#FF7A45", "#B388FF", "#FF5C8A")

    def __init__(self):
        self.w = self.h = 0
        self.items = []

    def _new(self, anywhere):
        import random
        r = random.random
        col = QColor(self.COLORS[int(r() * len(self.COLORS)) % len(self.COLORS)])
        col.setAlpha(170 + int(r() * 65))
        return {"x": r() * max(self.w, 1), "y": (r() * self.h if anywhere else -20.0 - r() * 120.0),
                "vy": 38.0 + r() * 62.0, "amp": 10.0 + r() * 26.0, "freq": 0.6 + r() * 1.4, "ph": r() * 6.283,
                "t": 0.0, "size": 8.0 + r() * 10.0, "rot": r() * 360.0, "vrot": (r() - 0.5) * 300.0,
                "shape": int(r() * 4), "col": col}

    def resize(self, w, h):
        self.w, self.h = w, h
        n = max(34, min(70, int(w * h / 15000)))
        while len(self.items) < n:
            self.items.append(self._new(True))
        del self.items[n:]

    @staticmethod
    def _rect(it):
        cx = it["x"] + it["amp"] * math.sin(it["t"] * it["freq"] + it["ph"])
        s = it["size"] * 1.3 + 3
        return QRect(int(cx - s), int(it["y"] - s), int(2 * s), int(2 * s))

    def step(self, dt, hidden=None):
        """Advance the animation. Returns the rectangles that must be repainted. Pieces that are completely
        covered by opaque cards (hidden(rect) is True before AND after the move) are not repainted at all."""
        dirty = []
        for i, it in enumerate(self.items):
            old = self._rect(it)
            it["t"] += dt
            it["y"] += it["vy"] * dt
            it["rot"] += it["vrot"] * dt
            if it["y"] > self.h + 20:
                self.items[i] = it = self._new(False)
            new = self._rect(it)
            if hidden is not None and hidden(old) and hidden(new):
                continue
            dirty.append(old.united(new))
        return dirty

    def paint(self, p, clip):
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)
        for it in self.items:
            if not self._rect(it).intersects(clip):
                continue
            cx = it["x"] + it["amp"] * math.sin(it["t"] * it["freq"] + it["ph"])
            sz = it["size"]
            p.save()
            p.translate(cx, it["y"])
            p.rotate(it["rot"])
            p.setBrush(it["col"])
            k = it["shape"]
            if k == 0:
                p.drawRect(QRectF(-sz / 2, -sz / 4, sz, sz / 2))
            elif k == 1:
                p.drawEllipse(QPointF(0, 0), sz / 2.4, sz / 2.4)
            elif k == 2:
                p.drawPolygon(QPolygonF([QPointF(0, -sz / 1.8), QPointF(sz / 1.8, sz / 2), QPointF(-sz / 1.8, sz / 2)]))
            else:
                p.drawRect(QRectF(-sz / 8, -sz, sz / 4, sz * 1.8))      # thin streamer
            p.restore()


class DanceBackground(QWidget):
    def __init__(self, image_path=None, parent=None):
        super().__init__(parent)
        self._confetti = None
        self._confetti_timer = None
        self._confetti_t = 0.0
        self.pix = QPixmap(image_path) if image_path and os.path.exists(image_path) else QPixmap()
        self.season_layer = None      # set by seasonal_theme.attach() (None = normal UI)
        self._scaled_cache = None     # (width, height, scaled pixmap)

    def paintEvent(self, event):
        p = QPainter(self)
        # v1.7.0: website-inspired dark gradient; only painted in the Qt settings UI.
        backdrop = QLinearGradient(0, 0, max(1, self.width()), max(1, self.height()))
        backdrop.setColorAt(0.0, QColor("#2B103E"))
        backdrop.setColorAt(0.48, QColor("#170D2D"))
        backdrop.setColorAt(1.0, QColor("#25235F"))
        p.fillRect(self.rect(), QBrush(backdrop))
        # v1.7 web-style glass circles and soft pink/blue glow. Static drawing
        # only: no extra timers or work in the camera/tracking pipeline.
        p.setPen(Qt.NoPen)
        for x,y,r,base in ((0.10,0.03,0.46,QColor(246,52,163,100)),
                           (0.87,0.82,0.49,QColor(87,98,242,93)),
                           (0.64,0.14,0.28,QColor(189,73,235,43))):
            cx=self.width()*x;cy=self.height()*y
            radius=min(self.width(),self.height())*r
            if radius<=0:continue
            glow=QRadialGradient(QPointF(cx,cy),radius)
            glow.setColorAt(0,base)
            edge=QColor(base);edge.setAlpha(0)
            glow.setColorAt(1,edge)
            p.setBrush(QBrush(glow))
            p.drawEllipse(QRectF(cx-radius,cy-radius,2*radius,2*radius))
        p.setBrush(Qt.NoBrush)
        for x,y,r in ((.80,.18,.16),(.16,.89,.12),(.92,.52,.09)):
            radius=self.width()*r
            p.setPen(QPen(QColor(253,181,255,17),1.5))
            p.drawEllipse(QPointF(self.width()*x,self.height()*y),radius,radius)
        if not self.pix.isNull():
            # Same drawing as before, but the scaled copy is cached per window size
            # instead of being re-scaled on every repaint.
            c = self._scaled_cache
            if c is None or c[0] != self.width() or c[1] != self.height():
                scaled = self.pix.scaled(self.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
                self._scaled_cache = c = (self.width(), self.height(), scaled)
            scaled = c[2]
            x = (scaled.width() - self.width()) // 2
            y = (scaled.height() - self.height()) // 2
            p.setOpacity(0.18)
            p.drawPixmap(-x, -y, scaled)
            p.setOpacity(1.0)
            p.fillRect(self.rect(), QColor(23, 8, 43, 38))
        layer = self.season_layer
        if layer is not None:
            try:
                layer.paint_background(p, self.rect())
            except Exception:
                pass
        cf = self._confetti
        if cf is not None:
            cf.paint(p, event.rect())          # always on (also in Halloween / Christmas look), BEHIND all cards
        p.end()


    def set_confetti(self, enabled):
        if enabled and self._confetti is None:
            self._confetti = _ConfettiField()
            self._confetti.resize(max(self.width(), 1), max(self.height(), 1))
            self._confetti_t = time.perf_counter()
            self._confetti_timer = QTimer(self)
            self._confetti_timer.setInterval(40)             # ~25 FPS, only small dirty rectangles are repainted
            self._confetti_timer.timeout.connect(self._tick_confetti)
            self._confetti_timer.start()
        elif not enabled and self._confetti is not None:
            self._confetti_timer.stop()
            self._confetti = None
            self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._confetti is not None:
            self._confetti.resize(max(self.width(), 1), max(self.height(), 1))

    _CARD_NAMES = ("Card", "SoftCard", "DailyTaskCard", "StatCard", "MiniNavCard", "PhotoDrawer", "Sidebar")

    def _behind_card(self, pt):
        """True when the point is covered by an opaque card / the sidebar (confetti would be invisible there)."""
        w = self.childAt(pt)
        while w is not None and w is not self:
            if w.objectName() in self._CARD_NAMES:
                return True
            w = w.parentWidget()
        return False

    def _rect_hidden(self, r):
        c = r.center()
        for pt in (c, r.topLeft(), r.topRight(), r.bottomLeft(), r.bottomRight()):
            if not self._behind_card(pt):
                return False
        return True

    def _confetti_paused(self, win):
        try:
            if getattr(win, "_startup_overlay", None) is not None:
                return True                                  # intro / title screen is covering the window
            for name in ("_phone_dialog", "_party_dialog"):
                dlg = getattr(win, name, None)
                if dlg is not None and dlg.isVisible():
                    return True                              # QR code / party screens are on top
        except Exception:
            pass
        return False

    def _tick_confetti(self):
        cf = self._confetti
        now = time.perf_counter()
        dt = min(0.1, now - self._confetti_t)
        self._confetti_t = now
        if cf is None:
            return
        win = self.window()
        if (win is None or not self.isVisible() or win.isMinimized() or not win.isActiveWindow()
                or self._confetti_paused(win)):
            return                                           # no work while minimized / inactive / covered
        for r in cf.step(dt, self._rect_hidden):
            self.update(r)


def _qt_asset(name):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return _resolve_asset(base, name)


def _qt_shadow(widget, blur=24, y=6, alpha=30):
    effect = QGraphicsDropShadowEffect(widget)
    effect.setBlurRadius(blur)
    effect.setOffset(0, y)
    effect.setColor(QColor(44, 32, 55, alpha))
    widget.setGraphicsEffect(effect)


_RUNTIME_AUDIO = {
    "music_enabled": True,
    "sfx_enabled": True,
    "master_volume": 70,
}
_MENU_MUSIC_SUSPENDED = False


def _set_runtime_audio_config(cfg):
    """Update the lightweight runtime copy used by Qt and WinMM players."""
    global _RUNTIME_AUDIO
    try:
        volume = int(cfg.get("master_volume", 70))
    except (TypeError, ValueError):
        volume = 70
    _RUNTIME_AUDIO = {
        "music_enabled": bool(cfg.get("music_enabled", True)),
        "sfx_enabled": bool(cfg.get("sfx_enabled", True)),
        "master_volume": max(0, min(100, volume)),
    }


def _audio_scale():
    return float(_RUNTIME_AUDIO.get("master_volume", 70)) / 100.0


def _qt_update_menu_music_volume():
    """Adjust an already-playing menu track without restarting it."""
    if os.name != "nt" or not _RUNTIME_AUDIO.get("music_enabled", True):
        return
    try:
        # Preserve the original menu mix (520/1000) at 100% master volume.
        volume = int(round(520 * _audio_scale()))
        ctypes.windll.winmm.mciSendStringW(
            f"setaudio legacysensor_menu_music volume to {volume}", None, 0, None
        )
    except Exception:
        pass


def _qt_start_menu_music():
    """Loop the bundled menu music while the Qt launcher is open."""
    if os.name != "nt" or _MENU_MUSIC_SUSPENDED:
        return
    if not _RUNTIME_AUDIO.get("music_enabled", True) or _audio_scale() <= 0.0:
        _qt_stop_menu_music()
        return
    try:
        path = None
        # v1.6.0 FIX7: seasonal menu track (Christmas) replaces the normal one while it is active.
        try:
            if seasonal_theme is not None:
                _season_rel = seasonal_theme.menu_music_relpath()
                if _season_rel:
                    _season_path = _qt_asset(_season_rel)
                    if os.path.exists(_season_path):
                        path = _season_path
        except Exception:
            path = None
        if path is None:
            path = _qt_asset("LegacySensor_Menu_Music.mp3")
        if not os.path.exists(path):
            return
        alias = "legacysensor_menu_music"
        winmm = ctypes.windll.winmm
        winmm.mciSendStringW(f"close {alias}", None, 0, None)
        winmm.mciSendStringW(f'open "{path}" type mpegvideo alias {alias}', None, 0, None)
        volume = int(round(520 * _audio_scale()))
        winmm.mciSendStringW(f"setaudio {alias} volume to {volume}", None, 0, None)
        winmm.mciSendStringW(f"play {alias} repeat", None, 0, None)
    except Exception as e:
        print("[WARN] Menu music error:", e)


def _qt_stop_menu_music():
    if os.name != "nt":
        return
    try:
        winmm = ctypes.windll.winmm
        winmm.mciSendStringW("stop legacysensor_menu_music", None, 0, None)
        winmm.mciSendStringW("close legacysensor_menu_music", None, 0, None)
    except Exception:
        pass


def _qt_play_sfx(asset_relative_path, alias):
    """Play a short MP3 without blocking the Qt UI."""
    if os.name != "nt":
        return
    if not _RUNTIME_AUDIO.get("sfx_enabled", True) or _audio_scale() <= 0.0:
        return
    try:
        path = _qt_asset(asset_relative_path)
        if not os.path.exists(path):
            print(f"[WARN] SFX missing: {path}")
            return
        winmm = ctypes.windll.winmm
        winmm.mciSendStringW(f"close {alias}", None, 0, None)
        winmm.mciSendStringW(f'open "{path}" type mpegvideo alias {alias}', None, 0, None)
        volume = int(round(1000 * _audio_scale()))
        winmm.mciSendStringW(f"setaudio {alias} volume to {volume}", None, 0, None)
        winmm.mciSendStringW(f"play {alias}", None, 0, None)
    except Exception as e:
        print(f"[WARN] SFX error ({alias}):", e)


def _qt_play_start_sound():
    # V8.5: new Just Dance-style Start Sensor sound.
    _qt_play_sfx(os.path.join("assets", "sounds", "start_sensor.mp3"), "legacysensor_start_qt")


def _qt_play_unlock_sound():
    # Short reward/unlock notification sound.
    _qt_play_sfx(os.path.join("assets", "sounds", "notification_unlock.mp3"), "legacysensor_unlock_qt")

def _qt_play_customize_select_sound():
    _qt_play_sfx(os.path.join("assets", "sounds", "customize_select.mp3"), "legacysensor_customize_select_qt")

def _qt_play_guide_complete_sound():
    _qt_play_sfx(os.path.join("assets", "sounds", "guide_complete.mp3"), "legacysensor_guide_complete_qt")

def _qt_play_locked_sound():
    _qt_play_sfx(os.path.join("assets", "sounds", "locked_item.mp3"), "legacysensor_locked_qt")


def _qt_play_gift_coin_sound():
    _qt_play_sfx(os.path.join("assets", "giftmachine", "sounds", "SFX ui mojo loop shiny companion.mp3"), "legacysensor_gift_coin_qt")

def _qt_play_gift_drop_sound():
    _qt_play_sfx(os.path.join("assets", "giftmachine", "sounds", "SFX ui objective update end soft.mp3"), "legacysensor_gift_drop_qt")

def _qt_play_gift_reveal_sound():
    _qt_play_sfx(os.path.join("assets", "giftmachine", "sounds", "SFX ui avatarunlock introshort.mp3"), "legacysensor_gift_reveal_qt")

def _qt_play_gift_coin_end_sound():
    _qt_play_sfx(os.path.join("assets", "giftmachine", "sounds", "SFX ui mojoshortcut end.mp3"), "legacysensor_gift_coin_end_qt")


# --- Player Card / Challenges / Session Results (V8 test) ---
def _profile_dir():
    root = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    p = os.path.join(root, "LegacySensorByItsVexor")
    os.makedirs(p, exist_ok=True)
    return p

PROFILE_PATH = os.path.join(_profile_dir(), "player_profile.json")

def _default_profile():
    return {"nickname":"ItsVexor","title":"Legacy Dancer!","sessions":0,"dance_seconds":0.0,
            "best_confidence":0.0,"selected_avatar":0,"selected_background":0,"selected_title":0,
            "xp":0,"last_result":None,"pending_notifications":[],"shown_notification_ids":[],"photo_count":0,
            "legacy_coins":300,"gift_machine_opened_count":0,
            "gift_unlocked_avatars":[],"gift_unlocked_backgrounds":[],"gift_unlocked_titles":[],"gift_unlocked_stickers":[],
            "selected_sticker_top":"","selected_sticker_bottom":"",
            "app_active_seconds":0.0,"avatar_changes":0,"background_changes":0,"title_changes":0,
            "daily_challenges_reset_at":0.0,"daily_challenges_tasks":[],
            "daily_challenges_baseline":{},"daily_challenges_claimed":[],
            "collection_chest_claimed":False,
            "profile_setup_complete":False,"guide_completed":False,"guide_xp_awarded":False}

def _load_profile():
    p=_default_profile()
    try:
        with open(PROFILE_PATH,"r",encoding="utf-8") as f:
            existing=json.load(f)
        # Existing Player Cards from older builds remain unlocked after updating.
        if isinstance(existing,dict) and existing and "profile_setup_complete" not in existing:
            existing["profile_setup_complete"]=True
            existing["guide_completed"]=True
            existing["guide_xp_awarded"]=True
        p.update(existing)
    except Exception:
        pass
    return p

def _save_profile(p):
    try:
        with open(PROFILE_PATH,"w",encoding="utf-8") as f: json.dump(p,f,indent=2)
    except Exception as e: print("[WARN] profile save:",e)

def _asset_files(kind):
    folder=_qt_asset(os.path.join("assets",kind))
    if not os.path.isdir(folder): return []
    return [os.path.join(folder,n) for n in sorted(os.listdir(folder)) if n.lower().endswith((".png",".jpg",".jpeg"))]

GIFT_COST = 100
GIFT_TITLES = [
    "Gift Machine Fan!",
    "Legacy Collector!",
    "Lucky Dancer!",
    "Capsule Hunter!",
    "Coin Chaser!",
    "Treasure Dancer!",
    "Legacy Jackpot!",
    "Gift Machine Legend!",
    "Lover of 2017 Summer Era!",
    "Ugh Give Me Matcha!",
    "Proud of Being Beauty!",
    "DIVA! <3",
    "Shining Like Neon!",
    "Just Dance Fever!",
    "Summer Pop Icon!",
    "Born to Slay!",
    "Serving Main Character!",
    "Glitter Mood!",
    "Dancefloor Darling!",
    "Pop Princess Energy!",
    "Catch Me in the Spotlight!",
    "Too Glam to Stop!",
    "Coach Energy!",
    "One More Song!",
]

COLLECTION_CHEST_TITLE = "Ultimate Legacy Collector! ✦"
COLLECTION_CHEST_COINS = 2500
COLLECTION_CHEST_XP = 1000

# Eight rotating Legacy Coin tasks. A fresh set is generated every 24 hours
# from the moment the current set was created. The easier customization/app-time
# tasks make it possible to earn Coins even before starting a dance session.
DAILY_CHALLENGE_POOLS = [
    [
        {"id":"daily_session_1","title":"Daily Warm-Up","desc":"Complete 1 Legacy Sensor session.","type":"sessions","goal":1,"coins":55},
        {"id":"daily_session_2","title":"Double Dance","desc":"Complete 2 Legacy Sensor sessions.","type":"sessions","goal":2,"coins":85},
    ],
    [
        {"id":"daily_track_5","title":"Five Minute Fever","desc":"Track for 5 minutes.","type":"minutes","goal":5,"coins":45},
        {"id":"daily_track_10","title":"Quick Groove","desc":"Track for 10 minutes.","type":"minutes","goal":10,"coins":65},
        {"id":"daily_track_15","title":"Fifteen Minute Fever","desc":"Track for 15 minutes.","type":"minutes","goal":15,"coins":80},
    ],
    [
        {"id":"daily_photo_1","title":"Say Cheese Today!","desc":"Save 1 Photo Booth picture.","type":"photos","goal":1,"coins":45},
        {"id":"daily_photo_2","title":"Photo Fever Today","desc":"Save 2 Photo Booth pictures.","type":"photos","goal":2,"coins":70},
    ],
    [
        {"id":"daily_xp_50","title":"Tiny XP Boost","desc":"Earn 50 XP.","type":"xp","goal":50,"coins":45},
        {"id":"daily_xp_100","title":"XP Sprint","desc":"Earn 100 XP.","type":"xp","goal":100,"coins":70},
    ],
    [
        {"id":"daily_app_5","title":"Hang Out With Legacy","desc":"Keep Legacy Sensor open for 5 minutes.","type":"appminutes","goal":5,"coins":60},
        {"id":"daily_app_10","title":"Legacy Chill Time","desc":"Keep Legacy Sensor open for 10 minutes.","type":"appminutes","goal":10,"coins":90},
    ],
    [
        {"id":"daily_avatar_1","title":"Fresh Face","desc":"Change your Avatar once.","type":"avatar_changes","goal":1,"coins":45},
        {"id":"daily_avatar_2","title":"Avatar Mood","desc":"Change your Avatar twice.","type":"avatar_changes","goal":2,"coins":65},
    ],
    [
        {"id":"daily_bg_1","title":"New Vibe","desc":"Change your Background once.","type":"background_changes","goal":1,"coins":45},
        {"id":"daily_bg_2","title":"Scene Switch","desc":"Change your Background twice.","type":"background_changes","goal":2,"coins":65},
    ],
    [
        {"id":"daily_title_1","title":"Say It Loud","desc":"Change your Title once.","type":"title_changes","goal":1,"coins":45},
        {"id":"daily_title_2","title":"Title Mood","desc":"Change your Title twice.","type":"title_changes","goal":2,"coins":65},
    ],
]

def _daily_metric_value(profile, kind):
    if kind == "sessions": return float(profile.get("sessions",0))
    if kind == "minutes": return float(profile.get("dance_seconds",0))/60.0
    if kind == "photos": return float(profile.get("photo_count",0))
    if kind == "xp": return float(profile.get("xp",0))
    if kind == "giftopens": return float(profile.get("gift_machine_opened_count",0))
    if kind == "appminutes": return float(profile.get("app_active_seconds",0.0))/60.0
    if kind == "avatar_changes": return float(profile.get("avatar_changes",0))
    if kind == "background_changes": return float(profile.get("background_changes",0))
    if kind == "title_changes": return float(profile.get("title_changes",0))
    return 0.0

def _daily_task_by_id(task_id):
    for pool in DAILY_CHALLENGE_POOLS:
        for task in pool:
            if task.get("id") == task_id:
                return task
    return None

def _start_new_daily_cycle(profile, now=None):
    now=float(time.time() if now is None else now)
    # Stable-looking but fresh selection each 24h cycle: one task from each category.
    rng=random.Random(int(now*1000) ^ int(profile.get("sessions",0))*131 ^ int(profile.get("xp",0))*17)
    tasks=[rng.choice(pool)["id"] for pool in DAILY_CHALLENGE_POOLS]
    profile["daily_challenges_tasks"]=tasks
    profile["daily_challenges_claimed"]=[]
    profile["daily_challenges_reset_at"]=now+86400.0
    kinds={(_daily_task_by_id(tid) or {}).get("type") for tid in tasks}
    profile["daily_challenges_baseline"]={k:_daily_metric_value(profile,k) for k in kinds if k}
    return profile

def _ensure_daily_challenges(profile, now=None):
    now=float(time.time() if now is None else now)
    tasks=profile.get("daily_challenges_tasks",[])
    reset=float(profile.get("daily_challenges_reset_at",0.0) or 0.0)
    valid_tasks=isinstance(tasks,list) and len(tasks)==len(DAILY_CHALLENGE_POOLS) and all(_daily_task_by_id(t) for t in tasks)
    # LEGACY PATCH S / DAILY RESET SAFEGUARD (recover corrupt legacy 28-day timestamp)
    if (not valid_tasks) or reset<=now or reset>now+172800.0:
        _start_new_daily_cycle(profile,now)
        return True
    return False

def _daily_task_value(profile, task):
    kind=task.get("type")
    baseline=profile.get("daily_challenges_baseline",{}) or {}
    return max(0.0,_daily_metric_value(profile,kind)-float(baseline.get(kind,0.0)))

def _daily_refresh_text(profile):
    left=max(0,int(float(profile.get("daily_challenges_reset_at",0.0) or 0.0)-time.time()))
    hours=left//3600; minutes=(left%3600)//60
    return f"New tasks in {hours}h {minutes:02d}m"

def _gift_reward_files(kind):
    folder=_qt_asset(os.path.join("assets","giftmachine","rewards",kind))
    if not os.path.isdir(folder): return []
    return [os.path.join(folder,n) for n in sorted(os.listdir(folder)) if n.lower().endswith((".png",".jpg",".jpeg"))]

def _gift_unlocked_files(profile, kind):
    key = {
        "avatars":"gift_unlocked_avatars",
        "backgrounds":"gift_unlocked_backgrounds",
        "stickers":"gift_unlocked_stickers",
    }.get(kind, "")
    if not key:
        return []
    # Preserve unlock order so selected indexes and Player Card sticker choices stay stable
    # when more Gift Machine rewards are added later.
    by_name = {os.path.basename(path): path for path in _gift_reward_files(kind)}
    return [by_name[name] for name in [str(x) for x in profile.get(key, [])] if name in by_name]

def _profile_asset_files(kind, profile=None):
    base = _asset_files(kind)
    if kind not in ("avatars", "backgrounds"):
        return base
    profile = profile or _load_profile()
    extra = _gift_unlocked_files(profile, kind)
    existing = {os.path.basename(x).lower() for x in base}
    return base + [x for x in extra if os.path.basename(x).lower() not in existing]

def _gift_remaining_rewards(profile):
    rewards=[]
    ua={str(x) for x in profile.get("gift_unlocked_avatars",[])}
    ub={str(x) for x in profile.get("gift_unlocked_backgrounds",[])}
    ut={str(x) for x in profile.get("gift_unlocked_titles",[])}
    us={str(x) for x in profile.get("gift_unlocked_stickers",[])}
    for path in _gift_reward_files("avatars"):
        name=os.path.basename(path)
        if name not in ua:
            rewards.append({"type":"avatar","value":name,"path":path,"display":""})
    for path in _gift_reward_files("backgrounds"):
        name=os.path.basename(path)
        if name not in ub:
            rewards.append({"type":"background","value":name,"path":path,"display":""})
    for title in GIFT_TITLES:
        if title not in ut:
            rewards.append({"type":"title","value":title,"path":None,"display":title})
    for path in _gift_reward_files("stickers"):
        name=os.path.basename(path)
        if name not in us:
            rewards.append({"type":"sticker","value":name,"path":path,"display":""})
    return rewards

def _gift_collection_stats(profile):
    """Return dynamic Gift Machine collection counts from the user's current reward folders."""
    avatar_total=len(_gift_reward_files("avatars"))
    bg_total=len(_gift_reward_files("backgrounds"))
    sticker_total=len(_gift_reward_files("stickers"))
    title_total=len(GIFT_TITLES)
    avatar_unlocked=len({str(x) for x in profile.get("gift_unlocked_avatars",[]) if str(x)})
    bg_unlocked=len({str(x) for x in profile.get("gift_unlocked_backgrounds",[]) if str(x)})
    sticker_unlocked=len({str(x) for x in profile.get("gift_unlocked_stickers",[]) if str(x)})
    title_unlocked=len({str(x) for x in profile.get("gift_unlocked_titles",[]) if str(x) in GIFT_TITLES})
    total=avatar_total+bg_total+sticker_total+title_total
    unlocked=min(avatar_total,avatar_unlocked)+min(bg_total,bg_unlocked)+min(sticker_total,sticker_unlocked)+min(title_total,title_unlocked)
    return {
        "avatars":(min(avatar_total,avatar_unlocked),avatar_total),
        "backgrounds":(min(bg_total,bg_unlocked),bg_total),
        "titles":(min(title_total,title_unlocked),title_total),
        "stickers":(min(sticker_total,sticker_unlocked),sticker_total),
        "all":(unlocked,total),
    }

def _collection_title_rows(profile):
    rows=[]
    for i,(title,kind,goal) in enumerate(TITLE_REWARDS):
        ok,_=_title_unlock_state(profile,i)
        if ok:
            rows.append(title)
    for title in profile.get("gift_unlocked_titles",[]) or []:
        if title not in rows:
            rows.append(str(title))
    if profile.get("collection_chest_claimed") and COLLECTION_CHEST_TITLE not in rows:
        rows.append(COLLECTION_CHEST_TITLE)
    return rows

def _unlock_gift_reward(profile, reward):
    rtype=reward.get("type")
    value=str(reward.get("value",""))
    key={"avatar":"gift_unlocked_avatars","background":"gift_unlocked_backgrounds","title":"gift_unlocked_titles","sticker":"gift_unlocked_stickers"}.get(rtype)
    if not key or not value:
        return profile
    items=[str(x) for x in profile.get(key,[])]
    if value not in items:
        items.append(value)
    profile[key]=items
    profile["gift_machine_opened_count"]=int(profile.get("gift_machine_opened_count",0))+1
    return profile

def _pix_label(path,w=120,h=120):
    lab=QLabel(); lab.setAlignment(Qt.AlignCenter); lab.setFixedSize(w,h)
    if path and os.path.exists(path):
        px=QPixmap(path)
        if not px.isNull(): lab.setPixmap(px.scaled(w,h,Qt.KeepAspectRatio,Qt.SmoothTransformation))
    return lab


def _background_display_name(path):
    name=os.path.basename(path or "").lower()
    if name == "11581219.png" or "pink_friday" in name or "pink friday" in name:
        return "Exclusive Background — Pink Friday 2 by Nicki Minaj"
    if name in ("exclusive_ariana_grande_sweetener_tour.png","gettyimages-1136735073.png") or "sweetener" in name:
        return "Exclusive — Ariana Grande Sweetener Tour Background"
    return ""


def _challenge_definitions():
    # reward_index maps to the SORTED avatars list, so Avatar filenames may vary.
    # Only rows with an existing Avatar PNG are shown.
    return [
        {"id":"first_dance",          "title":"First Dance!",          "desc":"Use Legacy Sensor 1 time.",                     "type":"sessions",   "goal":1,    "reward_index":1},
        {"id":"say_cheese",           "title":"Say Cheese!",           "desc":"Save your first Photo Booth picture.",          "type":"photos",     "goal":1,    "reward_index":2},
        {"id":"getting_started",      "title":"Getting Started",       "desc":"Use Legacy Sensor 3 times.",                     "type":"sessions",   "goal":3,    "reward_index":3},
        {"id":"steady_mover",         "title":"Steady Mover",          "desc":"Reach 45% Best Confidence.",                    "type":"confidence", "goal":45,   "reward_index":4},
        {"id":"warm_up",              "title":"Warm-Up Complete",      "desc":"Track for 15 minutes in total.",                  "type":"minutes",    "goal":15,   "reward_index":5},
        {"id":"sticker_fan",          "title":"Sticker Fan",           "desc":"Save 3 Photo Booth pictures.",                   "type":"photos",     "goal":3,    "reward_index":6},
        {"id":"legacy_rookie",        "title":"Legacy Rookie",         "desc":"Earn 250 XP.",                                   "type":"xp",         "goal":250,  "reward_index":7},
        {"id":"camera_star",          "title":"Camera Star",           "desc":"Save 5 Photo Booth pictures.",                   "type":"photos",     "goal":5,    "reward_index":8},
        {"id":"half_hour_heat",       "title":"Half-Hour Heat",        "desc":"Track for 30 minutes in total.",                  "type":"minutes",    "goal":30,   "reward_index":9},
        {"id":"clean_tracking",       "title":"Clean Tracking",        "desc":"Reach 60% Best Confidence.",                    "type":"confidence", "goal":60,   "reward_index":10},
        {"id":"weekend_dancer",       "title":"Weekend Dancer",        "desc":"Use Legacy Sensor 7 times.",                     "type":"sessions",   "goal":7,    "reward_index":11},
        {"id":"snapshot_fan",         "title":"Snapshot Fan",          "desc":"Save 10 Photo Booth pictures.",                  "type":"photos",     "goal":10,   "reward_index":12},
        {"id":"keep_dancing",         "title":"Keep Dancing!",         "desc":"Track for 60 minutes in total.",                  "type":"minutes",    "goal":60,   "reward_index":13},
        {"id":"legacy_regular",       "title":"Legacy Regular",        "desc":"Use Legacy Sensor 10 times.",                    "type":"sessions",   "goal":10,   "reward_index":14},
        {"id":"precision_dancer",     "title":"Precision Dancer",      "desc":"Reach 70% Best Confidence.",                    "type":"confidence", "goal":70,   "reward_index":15},
        {"id":"xp_collector",         "title":"XP Collector",          "desc":"Earn 750 XP.",                                   "type":"xp",         "goal":750,  "reward_index":16},
        {"id":"photo_fever",          "title":"Photo Fever",           "desc":"Save 15 Photo Booth pictures.",                  "type":"photos",     "goal":15,   "reward_index":17},
        {"id":"sensor_friend",        "title":"Sensor Friend",         "desc":"Use Legacy Sensor 12 times.",                    "type":"sessions",   "goal":12,   "reward_index":18},
        {"id":"dance_fever",          "title":"Dance Fever",           "desc":"Track for 2 hours in total.",                    "type":"hours",      "goal":2,    "reward_index":19},
        {"id":"smooth_operator",      "title":"Smooth Operator",       "desc":"Reach 80% Best Confidence.",                    "type":"confidence", "goal":80,   "reward_index":20},
        {"id":"photo_addict",         "title":"Photo Booth Addict",    "desc":"Save 25 Photo Booth pictures.",                  "type":"photos",     "goal":25,   "reward_index":21},
        {"id":"dedicated_dancer",     "title":"Dedicated Dancer",      "desc":"Use Legacy Sensor 20 times.",                    "type":"sessions",   "goal":20,   "reward_index":22},
        {"id":"three_hour_club",      "title":"Three Hour Club",       "desc":"Track for 3 hours in total.",                    "type":"hours",      "goal":3,    "reward_index":23},
        {"id":"legacy_star_power",    "title":"Legacy Star Power",     "desc":"Earn 1,500 XP.",                                 "type":"xp",         "goal":1500, "reward_index":24},
        {"id":"tracking_ace",         "title":"Tracking Ace",          "desc":"Reach 90% Best Confidence.",                    "type":"confidence", "goal":90,   "reward_index":25},
        {"id":"sensor_elite",         "title":"Sensor Elite",          "desc":"Use Legacy Sensor 35 times.",                    "type":"sessions",   "goal":35,   "reward_index":26},
        {"id":"photo_master",         "title":"Photo Booth Master",    "desc":"Save 40 Photo Booth pictures.",                  "type":"photos",     "goal":40,   "reward_index":27},
        {"id":"all_night_dancer",     "title":"All-Night Dancer",      "desc":"Track for 5 hours in total.",                    "type":"hours",      "goal":5,    "reward_index":28},
        {"id":"sensor_master",        "title":"Legacy Sensor Master",  "desc":"Use Legacy Sensor 50 times.",                    "type":"sessions",   "goal":50,   "reward_index":29},
        {"id":"ultimate_legacy",      "title":"Ultimate Legacy",       "desc":"Reach 95% Best Confidence.",                    "type":"confidence", "goal":95,   "reward_index":30},
    ]

def _challenge_value(profile, challenge):
    ctype = challenge["type"]
    if ctype == "sessions": return float(profile.get("sessions",0))
    if ctype == "minutes": return float(profile.get("dance_seconds",0))/60.0
    if ctype == "hours": return float(profile.get("dance_seconds",0))/3600.0
    if ctype == "photos": return float(profile.get("photo_count",0))
    if ctype == "confidence": return float(profile.get("best_confidence",0))
    if ctype == "xp": return float(profile.get("xp",0))
    return 0.0


def _challenge_complete(profile, challenge):
    return _challenge_value(profile,challenge) >= float(challenge["goal"])


def _unlock_for_index(i, sessions, seconds):
    if int(i) == 0: return True,"Unlocked"
    profile=_load_profile()
    for ch in _challenge_definitions():
        if int(ch.get("reward_index",-1)) == int(i):
            return _challenge_complete(profile,ch),ch.get("desc","Complete the Challenge")
    return False,"Complete more Challenges to unlock"


TITLE_REWARDS=[
    ("Legacy Dancer!","free",0),
    ("Legacy Fan!","sessions",2),
    ("Legacy Star!","sessions",5),
    ("I'm da BEST!","sessions",10),
    ("Legacy SuperStar!","minutes",60),
    ("I'll Show You How to Dance!","hours",2),
    ("Legacy MegaStar!","sessions",25),
]


def _requirement_value(profile,kind):
    if kind == "sessions": return float(profile.get("sessions",0))
    if kind == "photos": return float(profile.get("photo_count",0))
    if kind == "minutes": return float(profile.get("dance_seconds",0))/60.0
    if kind == "hours": return float(profile.get("dance_seconds",0))/3600.0
    return 999999.0


def _requirement_desc(kind,goal):
    if kind == "sessions": return f"Use Legacy Sensor {int(goal)} times."
    if kind == "photos": return f"Save {int(goal)} Photo Booth pictures."
    if kind == "minutes": return f"Track for {int(goal)} minutes in total."
    if kind == "hours": return f"Track for {int(goal)} hours in total."
    return "Unlocked"


def _title_unlock_state(profile,index):
    if index < 0 or index >= len(TITLE_REWARDS): return False,"Locked"
    _,kind,goal=TITLE_REWARDS[index]
    if kind == "free": return True,"Unlocked"
    return _requirement_value(profile,kind)>=float(goal),_requirement_desc(kind,goal)


def _special_background_rule(path):
    name=os.path.basename(path or "").lower().replace("-"," ").replace("_"," ")

    # Known exclusive backgrounds. Matching is intentionally loose because
    # users may have saved the same PNG under a different filename.
    if ("pink friday" in name or "nicki" in name or "11581219" in name):
        return "sessions",15,"Pink Friday Fever"

    if ("sweetener" in name or "ariana" in name or "1136735073" in name):
        return "photos",5,"Sweetener Spotlight"

    if ("rainbow" in name and ("exclusive" in name or "background" in name)):
        return "sessions",7,"Rainbow Rush"

    return None


def _background_unlock_state(profile,index,path=None):
    special=_special_background_rule(path)
    if special:
        kind,goal,_=special
        return _requirement_value(profile,kind)>=goal,_requirement_desc(kind,goal)
    secs=float(profile.get("dance_seconds",0)); sessions=int(profile.get("sessions",0)); photos=int(profile.get("photo_count",0))
    if index == 0: return True,"Unlocked"
    if index == 1: return secs>=60*60,"Track for 60 minutes in total"
    if index == 2: return sessions>=10,"Use Legacy Sensor 10 times"
    if index == 3: return secs>=2*3600,"Track for 2 hours in total"
    if index == 4: return photos>=10,"Save 10 Photo Booth pictures"
    return secs>=5*3600,"Track for 5 hours in total"


def _reward_item(reward_type, reward_index, title, reward_path=None):
    return {
        "id": f"{reward_type}:{reward_index}",
        "title": title,
        "reward_type": reward_type,
        "reward_index": int(reward_index),
        "reward_path": reward_path or "",
    }


def _collect_new_reward_notifications(before_profile, after_profile):
    """
    Compare profile state before/after an action and return every newly unlocked
    reward. Works for Sensor sessions and Photo Booth saves.
    """
    items = []
    shown = set(after_profile.get("shown_notification_ids", []) or [])
    pending_ids = {
        str(i.get("id",""))
        for i in (after_profile.get("pending_notifications", []) or [])
        if isinstance(i, dict)
    }

    def add(item):
        if item["id"] in shown or item["id"] in pending_ids:
            return
        items.append(item)
        pending_ids.add(item["id"])

    # Challenge avatar rewards.
    avatars = _asset_files("avatars")
    for ch in _challenge_definitions():
        ri = int(ch.get("reward_index",0))
        if ri >= len(avatars):
            continue
        if (not _challenge_complete(before_profile, ch)) and _challenge_complete(after_profile, ch):
            add(_reward_item("avatar", ri, ch.get("title","Challenge"), avatars[ri]))

    # Background rewards.
    backgrounds = _asset_files("backgrounds")
    for i in range(1, len(backgrounds)):
        before_unlocked, _ = _background_unlock_state(before_profile, i, backgrounds[i])
        after_unlocked, _ = _background_unlock_state(after_profile, i, backgrounds[i])
        if (not before_unlocked) and after_unlocked:
            add(_reward_item("background", i, "Background Unlocked!", backgrounds[i]))

    # Title rewards.
    title_names = [x[0] for x in TITLE_REWARDS]
    for i in range(1, len(title_names)):
        before_unlocked, _ = _title_unlock_state(before_profile, i)
        after_unlocked, _ = _title_unlock_state(after_profile, i)
        if (not before_unlocked) and after_unlocked:
            item = _reward_item("title", i, "New Title Unlocked!")
            item["reward_name"] = title_names[i]
            add(item)

    return items


def _queue_new_rewards(before_profile, after_profile):
    pending = list(after_profile.get("pending_notifications", []) or [])
    pending.extend(_collect_new_reward_notifications(before_profile, after_profile))
    after_profile["pending_notifications"] = pending
    return after_profile


GUIDE_REWARD_XP=100

def _guide_coach_path():
    coaches=_asset_files("coaches")
    for p in coaches:
        if os.path.basename(p).lower() == "guide_coach.png": return p
    return coaches[0] if coaches else None

def _profile_is_setup(profile):
    return bool(profile.get("profile_setup_complete",False))


class AssetBackgroundFrame(QFrame):
    """Rounded card that paints a selected image as its background."""
    def __init__(self, image_path=None, parent=None, darken=0):
        super().__init__(parent)
        self.image_path = image_path
        self.darken = darken
        self.setAttribute(Qt.WA_StyledBackground, True)

    def set_image(self, image_path):
        self.image_path = image_path
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = self.rect()

        from PySide6.QtGui import QPainterPath
        clip = QPainterPath()
        clip.addRoundedRect(rect, 16, 16)
        p.setClipPath(clip)

        if self.image_path and os.path.exists(self.image_path):
            px = QPixmap(self.image_path)
            if not px.isNull():
                scaled = px.scaled(rect.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
                x = max(0, (scaled.width() - rect.width()) // 2)
                y = max(0, (scaled.height() - rect.height()) // 2)
                source = scaled.rect().adjusted(x, y, -x, -y)
                p.drawPixmap(rect, scaled, source)
        else:
            p.fillRect(rect, QColor(248, 245, 252))

        if self.darken:
            p.fillRect(rect, QColor(16, 12, 24, self.darken))
        p.end()
        super().paintEvent(event)


def _draw_lock_icon(color="#5B5361", size=24):
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(color))
    pen.setWidthF(2.0)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    p.drawArc(6, 3, size-12, 13, 0, 180*16)
    p.drawRoundedRect(5, 10, size-10, size-7, 3, 3)
    p.drawEllipse(size//2-1, 14, 2, 2)
    p.drawLine(size//2, 16, size//2, 19)
    p.end()
    return QIcon(pix)


def _asset_button_icon(path, locked=False, size=112):
    base = QPixmap(size, size)
    base.fill(Qt.transparent)
    p = QPainter(base)
    p.setRenderHint(QPainter.Antialiasing)
    if path and os.path.exists(path):
        px = QPixmap(path)
        if not px.isNull():
            px = px.scaled(size-10, size-10, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            x = (size-px.width())//2
            y = (size-px.height())//2
            if locked:
                p.setOpacity(0.36)
            p.drawPixmap(x, y, px)
            p.setOpacity(1.0)
    if locked:
        p.fillRect(0, 0, size, size, QColor(236, 233, 240, 85))
        lock = _draw_lock_icon("#3E3943", 28).pixmap(28, 28)
        p.drawPixmap(size-34, size-34, lock)
    p.end()
    return QIcon(base)


def _level_from_xp(xp):
    xp = max(0, int(xp or 0))
    level = 1 + xp // 500
    in_level = xp % 500
    return level, in_level, 500


def _rounded_asset_thumb(path, w=76, h=76):
    lab = QLabel()
    lab.setAlignment(Qt.AlignCenter)
    lab.setFixedSize(w, h)
    lab.setStyleSheet("background:rgba(245,242,248,210); border:1px solid rgba(210,204,218,210); border-radius:13px;")
    if path and os.path.exists(path):
        px = QPixmap(path)
        if not px.isNull():
            lab.setPixmap(px.scaled(w-10, h-10, Qt.KeepAspectRatio, Qt.SmoothTransformation))
    return lab




def _default_share_dir():
    home = os.path.expanduser("~")
    for folder in ("Pictures", "Downloads", "Desktop"):
        p = os.path.join(home, folder)
        if os.path.isdir(p):
            return p
    return home


def _safe_share_name(value):
    value = str(value or "LegacySensor")
    value = re.sub(r'[<>:"/\\|?*]+', "_", value).strip()
    return value or "LegacySensor"


def _draw_share_watermark(painter, target_rect):
    """Use the first PNG/JPG from assets/watermark, small in the bottom-right corner."""
    wm_files = _asset_files("watermark")
    if not wm_files:
        return

    wm = QPixmap(wm_files[0])
    if wm.isNull():
        return

    # Small watermark, visible but not covering the card.
    max_w = max(120, int(target_rect.width() * 0.16))
    max_h = max(48, int(target_rect.height() * 0.13))
    wm = wm.scaled(max_w, max_h, Qt.KeepAspectRatio, Qt.SmoothTransformation)

    margin = max(10, int(target_rect.width() * 0.012))
    x = target_rect.right() - wm.width() - margin
    y = target_rect.bottom() - wm.height() - margin

    painter.setOpacity(0.90)
    painter.drawPixmap(x, y, wm)
    painter.setOpacity(1.0)


def _render_widget_share(widget, hidden_widgets=None):
    """Grab a clean widget image and add the user's watermark."""
    hidden_widgets = [w for w in (hidden_widgets or []) if w is not None]
    previous = []
    try:
        for w in hidden_widgets:
            previous.append((w, w.isVisible()))
            w.hide()

        QApplication.processEvents()
        pix = widget.grab()
        if pix.isNull():
            return None

        out = QPixmap(pix.size())
        out.fill(Qt.transparent)
        p = QPainter(out)
        p.setRenderHint(QPainter.Antialiasing)
        p.drawPixmap(0, 0, pix)
        _draw_share_watermark(p, out.rect())
        p.end()
        return out
    finally:
        for w, was_visible in previous:
            w.setVisible(was_visible)
        QApplication.processEvents()


def _save_widget_share_dialog(parent, widget, suggested_name, hidden_widgets=None):
    pix = _render_widget_share(widget, hidden_widgets)
    if pix is None:
        return None

    suggested_name = _safe_share_name(suggested_name)
    default_path = os.path.join(_default_share_dir(), suggested_name + ".png")

    path, _ = QFileDialog.getSaveFileName(
        parent,
        "Save Legacy Sensor image",
        default_path,
        "PNG image (*.png)"
    )
    if not path:
        return ""  # cancelled by user

    if not path.lower().endswith(".png"):
        path += ".png"

    if pix.save(path, "PNG"):
        return path
    return None



class PhotoBoothCanvas(QWidget):
    """Live camera canvas with draggable and scalable PNG stickers."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.frame = None
        self.frozen = False
        self.stickers = []
        self.selected = -1
        self.dragging = False
        self.drag_offset = QPointF(0, 0)
        self.image_rect = QRectF()
        self.setMinimumHeight(455)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)

    def set_frame(self, image):
        if not self.frozen:
            self.frame = image.copy() if image is not None else None
            self.update()

    def clear_frame(self):
        self.frame = None
        self.update()

    def set_frozen(self, value):
        self.frozen = bool(value)
        self.update()

    def add_sticker(self, path):
        if not path or not os.path.exists(path):
            return
        offset = min(0.12, len(self.stickers) * 0.025)
        self.stickers.append({
            "path": path,
            "x": min(0.72, 0.50 + offset),
            "y": min(0.72, 0.50 + offset),
            "scale": 0.24,
        })
        self.selected = len(self.stickers)-1
        self.update()

    def clear_stickers(self):
        self.stickers.clear()
        self.selected = -1
        self.update()

    def delete_selected(self):
        if 0 <= self.selected < len(self.stickers):
            del self.stickers[self.selected]
            self.selected = min(self.selected, len(self.stickers)-1)
            self.update()

    def scale_selected(self, factor):
        if 0 <= self.selected < len(self.stickers):
            s = self.stickers[self.selected]
            s["scale"] = max(0.07, min(0.68, float(s["scale"]) * float(factor)))
            self.update()

    def _calc_image_rect(self):
        r = QRectF(self.rect())
        if self.frame is None or self.frame.isNull():
            return r
        iw, ih = self.frame.width(), self.frame.height()
        if iw <= 0 or ih <= 0:
            return r
        scale = min(r.width()/iw, r.height()/ih)
        w, h = iw*scale, ih*scale
        return QRectF((r.width()-w)/2, (r.height()-h)/2, w, h)

    def _sticker_rect(self, sticker, image_rect=None):
        ir = image_rect or self.image_rect
        px = QPixmap(sticker["path"])
        if px.isNull() or ir.width() <= 0:
            return QRectF()
        sw = max(30.0, ir.width() * float(sticker["scale"]))
        sh = sw * (px.height()/max(1,px.width()))
        cx = ir.left() + float(sticker["x"])*ir.width()
        cy = ir.top() + float(sticker["y"])*ir.height()
        return QRectF(cx-sw/2, cy-sh/2, sw, sh)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("#0C0C10"))
        self.image_rect = self._calc_image_rect()

        if self.frame is not None and not self.frame.isNull():
            p.drawImage(self.image_rect, self.frame)
        else:
            p.setPen(QColor("#ECE8EF"))
            f = QFont("Segoe UI",16); f.setBold(True); p.setFont(f)
            p.drawText(self.rect(), Qt.AlignCenter, "Camera preview is off")

        for i,s in enumerate(self.stickers):
            px = QPixmap(s["path"])
            if px.isNull():
                continue
            sr = self._sticker_rect(s)
            p.drawPixmap(sr.toRect(), px)
            if i == self.selected and not self.frozen:
                pen = QPen(QColor("#FF4FA3"))
                pen.setWidthF(2.0)
                pen.setStyle(Qt.DashLine)
                p.setPen(pen)
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(sr.adjusted(-4,-4,4,4),7,7)

        # Watermark is mandatory and visible in live preview.
        if self.frame is not None and not self.frame.isNull():
            p.save()
            p.setClipRect(self.image_rect)
            _draw_share_watermark(p, self.image_rect.toRect())
            p.restore()
        p.end()

    def _hit_test(self, pos):
        for i in range(len(self.stickers)-1,-1,-1):
            if self._sticker_rect(self.stickers[i]).adjusted(-5,-5,5,5).contains(QPointF(pos)):
                return i
        return -1

    def mousePressEvent(self,event):
        if self.frozen:
            return
        self.setFocus()
        idx = self._hit_test(event.position())
        if event.button() == Qt.RightButton:
            if idx >= 0:
                self.selected = idx
                self.delete_selected()
            return
        if event.button() == Qt.LeftButton:
            self.selected = idx
            if idx >= 0 and self.image_rect.width() > 0:
                s = self.stickers[idx]
                center = QPointF(
                    self.image_rect.left()+s["x"]*self.image_rect.width(),
                    self.image_rect.top()+s["y"]*self.image_rect.height()
                )
                self.drag_offset = event.position()-center
                self.dragging = True
            self.update()

    def mouseMoveEvent(self,event):
        if self.frozen or not self.dragging or not (0 <= self.selected < len(self.stickers)):
            return
        ir = self.image_rect
        if ir.width() <= 0 or ir.height() <= 0:
            return
        pos = event.position()-self.drag_offset
        nx = (pos.x()-ir.left())/ir.width()
        ny = (pos.y()-ir.top())/ir.height()
        self.stickers[self.selected]["x"] = max(0.02,min(0.98,nx))
        self.stickers[self.selected]["y"] = max(0.02,min(0.98,ny))
        self.update()

    def mouseReleaseEvent(self,event):
        self.dragging = False

    def wheelEvent(self,event):
        if not self.frozen and 0 <= self.selected < len(self.stickers):
            self.scale_selected(1.10 if event.angleDelta().y() > 0 else 0.90)

    def keyPressEvent(self,event):
        if event.key() in (Qt.Key_Delete,Qt.Key_Backspace):
            self.delete_selected()
            return
        super().keyPressEvent(event)

    def render_photo(self):
        if self.frame is None or self.frame.isNull():
            return QPixmap()
        out = QPixmap.fromImage(self.frame)
        p = QPainter(out)
        p.setRenderHint(QPainter.Antialiasing)
        fw,fh = out.width(),out.height()
        for s in self.stickers:
            px=QPixmap(s["path"])
            if px.isNull():
                continue
            sw=max(25.0,fw*float(s["scale"]))
            sh=sw*(px.height()/max(1,px.width()))
            cx=float(s["x"])*fw
            cy=float(s["y"])*fh
            p.drawPixmap(QRectF(cx-sw/2,cy-sh/2,sw,sh).toRect(),px)
        _draw_share_watermark(p,out.rect())
        p.end()
        return out


class GiftMachineStage(QWidget):
    phaseChanged = Signal(str)
    animationFinished = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(430)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.machine = QPixmap(_qt_asset(os.path.join("assets","giftmachine","giftmachine.png")))
        self.knob = QPixmap(_qt_asset(os.path.join("assets","giftmachine","gift_knob.png")))
        self.coin = QPixmap(_qt_asset(os.path.join("assets","giftmachine","legacycoins.png")))
        self.closed = {}
        self.opened = {}
        for color in ("blue","pink","purple","orange"):
            self.closed[color] = QPixmap(_qt_asset(os.path.join("assets","giftmachine",f"Collectible_ball_{color}.png")))
            self.opened[color] = QPixmap(_qt_asset(os.path.join("assets","giftmachine",f"Collectible_ball_open_{color}.png")))
        self.color = "pink"
        self.reward = None
        self.elapsed = 0.0
        self._start_time = 0.0
        self._phase_sent = set()
        self._confetti = []
        self._running = False
        self.remaining_count = 0
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)

    def set_remaining_count(self, count):
        try:
            self.remaining_count=max(0,int(count))
        except Exception:
            self.remaining_count=0
        self.update()

    def reset_idle(self):
        self._timer.stop()
        self._running=False
        self.elapsed=0.0
        self.reward=None
        self._phase_sent.clear()
        self._confetti=[]
        self.update()

    def start_reward(self, reward, color):
        self.reward=dict(reward or {})
        self.color=color if color in self.closed else "pink"
        self.elapsed=0.0
        self._phase_sent=set()
        self._confetti=[]
        self._start_time=time.monotonic()
        self._running=True
        self._timer.start()
        self.update()

    def _emit_once(self, phase):
        if phase not in self._phase_sent:
            self._phase_sent.add(phase)
            self.phaseChanged.emit(phase)

    def _make_confetti(self):
        # Burst from the opened capsule instead of simply falling from the top.
        # Mixed paper strips / squares / dots give the reveal a more physical feel.
        palette=[QColor("#FF2F92"),QColor("#7A36E8"),QColor("#20C7D4"),QColor("#FF8A32"),
                 QColor("#FFD83D"),QColor("#55D46A"),QColor("#FFFFFF"),QColor("#4C7DFF")]
        self._confetti=[]
        rng=random.Random(1400 + int(time.time()*1000)%997)
        shapes=("strip","strip","square","dot")
        for i in range(132):
            angle=rng.uniform(math.radians(195),math.radians(345))
            speed=rng.uniform(0.10,0.34)
            self._confetti.append({
                "x":0.72+rng.uniform(-0.025,0.025),
                "y":0.48+rng.uniform(-0.025,0.025),
                "vx":math.cos(angle)*speed,
                "vy":math.sin(angle)*speed-rng.uniform(0.02,0.12),
                "w":rng.uniform(4.0,8.0),
                "h":rng.uniform(8.0,18.0),
                "rot":rng.uniform(0,360),
                "spin":rng.uniform(-460,460),
                "flutter":rng.uniform(5.0,13.0),
                "phase":rng.uniform(0,math.tau),
                "shape":shapes[i%len(shapes)],
                "color":palette[i%len(palette)]
            })

    def _tick(self):
        self.elapsed=max(0.0,time.monotonic()-self._start_time)
        # 0.0-0.9s: Legacy Coins fall one-by-one into the machine.
        if self.elapsed >= 0.92:
            self._emit_once("coin_end")
        # 0.92-2.02s: the yellow knob turns exactly three times.
        if self.elapsed >= 2.10:
            self._emit_once("drop")
        if self.elapsed >= 3.68:
            if "reveal" not in self._phase_sent:
                self._make_confetti()
            self._emit_once("reveal")
        if self.elapsed >= 5.55:
            self._timer.stop()
            self._running=False
            self._emit_once("done")
            self.animationFinished.emit()
        self.update()

    @staticmethod
    def _ease_out_back(x):
        x=max(0.0,min(1.0,float(x)))
        c1=1.70158; c3=c1+1
        return 1+c3*(x-1)**3+c1*(x-1)**2

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        from PySide6.QtGui import QPainterPath as _GiftRoundedPath
        _rounded_stage = _GiftRoundedPath()
        _rounded_stage.addRoundedRect(QRectF(0, 0, self.width(), self.height()), 24, 24)
        p.setClipPath(_rounded_stage)
        w=float(self.width()); h=float(self.height())

        grad=QLinearGradient(0,0,w,h)
        grad.setColorAt(0.0,QColor("#FFF7FB"))
        grad.setColorAt(0.55,QColor("#FFF4E8"))
        grad.setColorAt(1.0,QColor("#F6EEFF"))
        p.fillRect(self.rect(),grad)

        # subtle show-time rays during the reveal
        if self.elapsed >= 3.25 and self.reward:
            alpha=int(55*min(1.0,(self.elapsed-3.25)/0.35))
            p.save()
            p.translate(w*0.72,h*0.48)
            pen=QPen(QColor(255,170,40,alpha)); pen.setWidth(9); p.setPen(pen)
            for a in range(0,360,24):
                p.save(); p.rotate(a); p.drawLine(105,0,330,0); p.restore()
            p.restore()

        # The newer high-resolution machine is square and includes the full capsule tank.
        machine_size=min(h-30.0,w*0.40,370.0)
        mx=max(26.0,w*0.055); my=max(12.0,(h-machine_size)/2.0)
        shake=0.0
        if 1.90 <= self.elapsed <= 2.22:
            shake=math.sin((self.elapsed-1.90)*95.0)*5.0
        machine_rect=QRectF(mx+shake,my,machine_size,machine_size)
        if not self.machine.isNull():
            p.drawPixmap(machine_rect.toRect(),self.machine)

        # During selection the tank looks genuinely busy: many real capsule sprites
        # shuffle over the machine artwork instead of a few translucent circles.
        if self.reward and 0.54 <= self.elapsed <= 2.34:
            tank=QRectF(mx+machine_size*0.125,my+machine_size*0.055,machine_size*0.748,machine_size*0.475)
            p.save(); p.setClipRect(tank); p.setPen(Qt.NoPen)
            stir=max(0.0,min(1.0,(self.elapsed-0.54)/0.24))
            colors=("blue","pink","purple","orange")
            # 48 larger layered capsules keep the tank dense without looking like tiny dots.
            for i in range(48):
                colname=colors[(i*7+i//4)%len(colors)]
                ball=self.closed.get(colname,QPixmap())
                if ball.isNull():
                    continue
                row=i//8; slot=i%8
                base_x=0.07+slot*0.125+(0.055 if row%2 else 0.0)
                base_y=0.10+row*0.095
                bx=tank.left()+tank.width()*base_x
                by=tank.top()+tank.height()*base_y
                amp_x=machine_size*(0.012+0.003*(i%4))*stir
                amp_y=machine_size*(0.010+0.002*(i%3))*stir
                dx=math.sin(self.elapsed*(10.0+(i%5)*0.9)+i*1.31)*amp_x
                dy=math.cos(self.elapsed*(12.0+(i%4)*0.8)+i*1.77)*amp_y
                d=machine_size*(0.072+0.006*(i%3))
                p.save(); p.translate(bx+dx,by+dy); p.rotate(math.sin(self.elapsed*8+i)*8.0)
                p.setOpacity(0.92)
                p.drawPixmap(QRectF(-d/2,-d/2,d,d).toRect(),ball)
                p.restore()
            p.restore()

        # White number on the machine's blue counter = rewards still unopened.
        # The high-resolution Gift Machine art places this display near the lower-right.
        counter_c=QPointF(mx+shake+machine_size*0.703,my+machine_size*0.785)
        counter_d=machine_size*0.085
        p.save()
        shadow_font=QFont(); shadow_font.setBold(True); shadow_font.setPointSize(max(7,int(machine_size*0.027)))
        p.setFont(shadow_font); count_text=("999+" if int(self.remaining_count)>999 else str(int(self.remaining_count)))
        counter_rect=QRectF(counter_c.x()-counter_d*0.62,counter_c.y()-counter_d*0.48,counter_d*1.24,counter_d*0.96)
        p.setPen(QColor(0,70,105,170)); p.drawText(counter_rect.translated(0,1.4),Qt.AlignCenter,count_text)
        p.setPen(QColor("#FFFFFF")); p.drawText(counter_rect,Qt.AlignCenter,count_text)
        p.restore()

        # Legacy Coins enter the red/black coin slot one at a time BEFORE the knob turns.
        if self.reward and self.elapsed < 1.02 and not self.coin.isNull():
            slot=QPointF(mx+shake+machine_size*0.445,my+machine_size*0.600)
            for i in range(5):
                st=0.03+i*0.15; dur=0.44
                x=(self.elapsed-st)/dur
                if x < 0.0 or x > 1.0:
                    continue
                e=1-(1-x)**3
                sx=mx+machine_size*(0.12+0.025*i)
                sy=my-machine_size*(0.08+0.018*i)
                cx=sx+(slot.x()-sx)*e
                cy=sy+(slot.y()-sy)*e - math.sin(math.pi*e)*machine_size*0.10
                size=machine_size*0.072*(1.0-0.18*e)
                p.save(); p.translate(cx,cy); p.rotate(420*e+i*17)
                opacity=max(0.0,min(1.0,(1.0-e)*3.2)) if e>0.72 else 1.0
                p.setOpacity(opacity)
                p.drawPixmap(QRectF(-size/2,-size/2,size,size).toRect(),self.coin)
                p.restore()

        # Yellow knob overlay: after the coins are inserted it makes exactly three turns.
        if not self.knob.isNull():
            kc_x=mx+shake+machine_size*0.710
            kc_y=my+machine_size*0.595
            kd=machine_size*0.265
            angle=0.0
            if self.reward and self.elapsed >= 0.92:
                x=min(1.0,max(0.0,(self.elapsed-0.92)/1.10))
                angle=1080.0*(1-(1-x)**3)
            p.save(); p.translate(kc_x,kc_y); p.rotate(angle)
            p.drawPixmap(QRectF(-kd/2,-kd/2,kd,kd).toRect(),self.knob)
            p.restore()

        # helper copy / idle message
        if not self.reward:
            p.setPen(QColor("#2A2330")); f=QFont(); f.setPointSize(18); f.setBold(True); p.setFont(f)
            p.drawText(QRectF(w*0.50,h*0.23,w*0.43,45),Qt.AlignCenter,"Ready for a surprise?")
            p.setPen(QColor("#756C7A")); f.setPointSize(10); f.setBold(False); p.setFont(f)
            p.drawText(QRectF(w*0.52,h*0.34,w*0.39,70),Qt.AlignCenter|Qt.TextWordWrap,
                       "Open a capsule to unlock a new Avatar, Background, Title or Player Card Sticker.")
            p.end(); return

        # Selected capsule first travels DOWN through the tank and visibly falls into
        # the dark chute. Only after a short pause inside the chute does it fly out
        # toward the viewer for the reward reveal.
        tank_pick=QPointF(mx+machine_size*0.515,my+machine_size*0.330)
        chute_c=QPointF(mx+machine_size*0.500,my+machine_size*0.805)
        end_c=QPointF(w*0.72,h*0.48)
        closed=self.closed.get(self.color,QPixmap())

        # Phase A: capsule falls from the tank into the black hole.
        if 1.82 <= self.elapsed < 2.42:
            x=max(0.0,min(1.0,(self.elapsed-1.82)/0.60))
            e=x*x*(3.0-2.0*x)
            cx=tank_pick.x()+(chute_c.x()-tank_pick.x())*e
            cy=tank_pick.y()+(chute_c.y()-tank_pick.y())*e
            # A tiny arc + rotation makes it feel like a physical capsule dropping.
            cx+=math.sin(math.pi*x)*machine_size*0.055
            size=machine_size*(0.102-0.026*e)
            if not closed.isNull():
                p.save(); p.translate(cx,cy); p.rotate(260.0*e)
                # Fade slightly as the capsule disappears into the chute.
                p.setOpacity(1.0 if x<0.78 else max(0.20,1.0-(x-0.78)/0.22))
                p.drawPixmap(QRectF(-size/2,-size/2,size,size).toRect(),closed)
                p.restore()

        # Phase B: a brief glimpse inside the chute before it is launched outward.
        if 2.42 <= self.elapsed < 2.60 and not closed.isNull():
            pulse=(self.elapsed-2.42)/0.18
            size=machine_size*(0.050+0.018*pulse)
            p.save(); p.setOpacity(0.45+0.55*pulse)
            p.drawPixmap(QRectF(chute_c.x()-size/2,chute_c.y()-size/2,size,size).toRect(),closed)
            p.restore()

        # Phase C: the same capsule comes OUT of the chute and zooms to the center.
        if 2.60 <= self.elapsed < 3.68:
            x=max(0.0,min(1.0,(self.elapsed-2.60)/1.08))
            e=self._ease_out_back(x)
            cx=chute_c.x()+(end_c.x()-chute_c.x())*e
            cy=chute_c.y()+(end_c.y()-chute_c.y())*e
            size=36+(190-36)*e
            if not closed.isNull():
                p.save(); p.translate(cx,cy); p.rotate(-340.0*x)
                p.drawPixmap(QRectF(-size/2,-size/2,size,size).toRect(),closed)
                p.restore()

        if self.elapsed >= 3.38:
            flash=max(0.0,1.0-abs(self.elapsed-3.68)/0.30)
            if flash>0:
                p.setPen(Qt.NoPen); p.setBrush(QColor(255,244,168,int(180*flash)))
                p.drawEllipse(end_c,110+90*flash,110+90*flash)

        # opened capsule halves split apart
        if self.elapsed >= 3.68:
            x=min(1.0,(self.elapsed-3.68)/0.45)
            e=1-(1-x)**3
            op=self.opened.get(self.color,QPixmap())
            half=145.0
            split=35+85*e
            if not op.isNull():
                left_rect=QRectF(end_c.x()-split-half/2,end_c.y()+20-half/2,half,half)
                p.drawPixmap(left_rect.toRect(),op)
                mirror=op.transformed(QTransform().scale(-1,1))
                right_rect=QRectF(end_c.x()+split-half/2,end_c.y()+20-half/2,half,half)
                p.drawPixmap(right_rect.toRect(),mirror)

            # reward card pops from the capsule
            pop=min(1.0,(self.elapsed-3.75)/0.45)
            pop=self._ease_out_back(pop)
            rtype=self.reward.get("type","")
            title={"avatar":"NEW AVATAR!","background":"NEW BACKGROUND!","title":"NEW TITLE!","sticker":"NEW STICKER!"}.get(rtype,"NEW REWARD!")
            p.setPen(QColor("#E42D8B")); f=QFont(); f.setPointSize(22); f.setBold(True); p.setFont(f)
            p.drawText(QRectF(w*0.48,h*0.08,w*0.48,50),Qt.AlignCenter,title)

            path=self.reward.get("path")
            if path and os.path.exists(path):
                rp=QPixmap(path)
                if not rp.isNull():
                    maxw=190*pop; maxh=(120 if rtype=="background" else 175 if rtype=="sticker" else 165)*pop
                    scaled=rp.scaled(int(maxw),int(maxh),Qt.KeepAspectRatio,Qt.SmoothTransformation)
                    rr=QRectF(end_c.x()-scaled.width()/2,end_c.y()-scaled.height()/2-8,scaled.width(),scaled.height())
                    p.drawPixmap(rr.toRect(),scaled)
            else:
                p.setPen(QColor("#2A2330")); f.setPointSize(19); f.setBold(True); p.setFont(f)
                p.drawText(QRectF(w*0.55,h*0.35,w*0.34,90),Qt.AlignCenter|Qt.TextWordWrap,self.reward.get("display","New Title"))

            display=str(self.reward.get("display","")).strip()
            # Image rewards intentionally show no filename/caption. Titles are text rewards,
            # so their actual title remains visible in the center reveal above.
            if rtype=="title" and display:
                pass

            # confetti overlay — burst, gravity, flutter and mixed shapes
            dt=max(0.0,self.elapsed-3.68)
            p.setPen(Qt.NoPen)
            for c in self._confetti:
                xx=c["x"]+c["vx"]*dt+math.sin(c["phase"]+dt*c["flutter"])*0.006
                yy=c["y"]+c["vy"]*dt+0.23*dt*dt
                if yy>1.14 or xx<-0.08 or xx>1.08:
                    continue
                px=xx*w; py=yy*h
                p.save(); p.translate(px,py); p.rotate(c["rot"]+c["spin"]*dt); p.setBrush(c["color"])
                cw=float(c["w"]); ch=float(c["h"]); shape=c.get("shape","strip")
                if shape=="dot":
                    p.drawEllipse(QRectF(-cw/2,-cw/2,cw,cw))
                elif shape=="square":
                    s=max(cw,min(ch,10.0)); p.drawRect(QRectF(-s/2,-s/2,s,s))
                else:
                    # Thin paper strip that visually flips as it falls.
                    flip=max(0.18,abs(math.cos(c["phase"]+dt*c["flutter"])))
                    p.drawRoundedRect(QRectF(-cw*flip/2,-ch/2,cw*flip,ch),1.5,1.5)
                p.restore()
        p.end()


class LegacySensorQtWindow(QMainWindow):
    def __init__(self, cfg, cameras, requested_camera=None):
        super().__init__()
        self.cfg = cfg
        self.cfg["face_follow_enabled"] = False  # LEGACY PATCH U / CURSOR AND UI CONTROLS
        self.cameras = cameras
        self.result_camera = None
        self.should_start = False
        self.phone_service = None
        self._phone_overlay = None
        self._phone_blur_targets = []
        self.camera_cap = None
        self.preview_timer = QTimer(self)
        self.preview_timer.timeout.connect(self._camera_tick)

        self.pb_cap = None
        self.pb_timer = QTimer(self)
        self.pb_timer.timeout.connect(self._photo_booth_tick)
        self.pb_last_photo = QPixmap()
        self.pb_drawer_open = False
        self.pb_drawer_anim = None

        self.profile = _load_profile()
        # v1.7: new graphics are an optional READ-ONLY asset catalog.
        # Original player data, unlock checks and tracking remain unchanged.
        self._v17_catalog = None
        try:
            import legacy_v17_studio
            self._v17_catalog = legacy_v17_studio.AssetCatalog(BASE_DIR)
            if self._v17_catalog.zip is None:
                print("[V17 UI] NOWE ASSESTY.zip not found; using original Player Card/Customize")
            self._v17_level = _level_from_xp
            self._v17_save_profile = _save_profile
            self._v17_existing_assets = lambda kind: _profile_asset_files(kind, self.profile)
            self._v17_titles = list(TITLE_REWARDS) + [(t, 'gift', 0) for t in self.profile.get('gift_unlocked_titles',[])]
            self._v17_is_title_unlocked = lambda title: next((bool(_title_unlock_state(self.profile,i)[0]) for i,(t,*_) in enumerate(TITLE_REWARDS) if t==title),False)
        except Exception as exc:
            print('[V17 UI] Optional studio disabled:',exc)
            self._v17_catalog = None
        self._app_activity_last = time.time()
        self._app_activity_timer = QTimer(self)
        self._app_activity_timer.setInterval(15000)
        self._app_activity_timer.timeout.connect(self._record_app_activity)
        self._app_activity_timer.start()
        self._guide_step=None
        self._guide_target=None
        self._guide_pulse_on=False
        self._guide_pulse_timer=QTimer(self)
        self._guide_pulse_timer.setInterval(480)
        self._guide_pulse_timer.timeout.connect(self._guide_pulse_tick)

        self.setWindowTitle("Legacy Sensor by ItsVexor v1.7.0 BETA")
        self.resize(1280, 760)
        self.setMinimumSize(1100, 680)

        icon_path = _qt_asset("LegacySensor.ico")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))

        root = DanceBackground(_qt_asset("LegacySensor_dance_bg.png"))
        self.setCentralWidget(root)
        root.set_confetti(bool(self.cfg.get("confetti_background", True)))   # set "confetti_background": false in tracker_config.json to disable

        # v1.6.0 FIX6: seasonal overlays (auto: Halloween in October, Christmas in December)
        self._seasonal = None
        if seasonal_theme is not None:
            try:
                self._seasonal = seasonal_theme.attach(root, _qt_asset, self.cfg, _qt_play_sfx, _qt_start_menu_music)
            except Exception as _e:
                self._seasonal = None
                print("[SEASONAL] could not start:", _e)

        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.sidebar = self._build_sidebar()
        outer.addWidget(self.sidebar, 0)

        body = QWidget()
        self.main_body = body
        body.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        body.setMinimumWidth(0)
        body_l = QVBoxLayout(body)
        body_l.setContentsMargins(24, 18, 24, 18)
        body_l.setSpacing(12)

        header_row = QHBoxLayout()
        header_row.setSpacing(10)
        header_copy = QVBoxLayout()
        header_copy.setSpacing(2)
        self.header_title = QLabel("Legacy Sensor by ItsVexor v1.7.0 BETA")
        self.header_title.setObjectName("HeaderTitle")
        self.header_sub = QLabel("Choose your settings, then press Start Sensor.")
        self.header_sub.setObjectName("HeaderSub")
        header_copy.addWidget(self.header_title)
        header_copy.addWidget(self.header_sub)
        header_row.addLayout(header_copy, 1)
        self.legacy_account_badge = QLabel("✦  OFFLINE READY")
        self.legacy_account_badge.setObjectName("LegacyAccountBadge")
        self.legacy_account_badge.setAlignment(Qt.AlignCenter)
        self.legacy_account_badge.setMinimumHeight(34)
        self.legacy_account_badge.setContentsMargins(13, 0, 13, 0)
        header_row.addWidget(self.legacy_account_badge, 0, Qt.AlignVCenter)
        if getattr(self, "_seasonal", None) is not None:
            try:
                _season_badge = self._seasonal.make_header_badge()
                if _season_badge is not None:
                    header_row.addWidget(_season_badge, 0, Qt.AlignVCenter)
            except Exception as _e:
                print("[SEASONAL] header badge skipped:", _e)

        self.one_click = QPushButton("✦  One-click setup")
        self.one_click.setObjectName("OneClick")
        self.one_click.setFixedHeight(38)
        self.one_click.clicked.connect(lambda: self._apply_preset("Recommended"))
        header_row.addWidget(self.one_click, 0, Qt.AlignTop)
        body_l.addLayout(header_row)

        self.stack = QStackedWidget()
        self.pages = {
            "Settings": self._settings_page(requested_camera),
            "Camera": self._camera_page(),
            "Tracking": self._tracking_page(),
            "Photo Booth": self._photo_booth_page(),
            "Player Card": self._player_card_page(),
            "Customize": self._customize_page(),
            "Challenges": self._challenges_page(),
            "Quiz Time": self._quiz_page(),
            "Gift Machine": self._gift_machine_page(),
            "Collection Book": self._collection_book_page(),
            "Results": self._results_page(),
            "About": self._about_page(),
        }
        for page in self.pages.values():
            self.stack.addWidget(page)
        body_l.addWidget(self.stack, 1)
        body_l.addLayout(self._bottom_bar())
        outer.addWidget(body, 1)
        outer.setStretch(0, 0)
        outer.setStretch(1, 1)

        self._notification_queue = deque()
        self._notification_anim = None
        self._notification_out_anim = None
        self._notification_widget = None

        _v17_style = ''
        try:
            from legacy_v17_studio import STYLE
            _v17_style = STYLE
        except Exception:
            pass
        # LEGACY PATCH N / DESIGN SYSTEM: append cosmetics after existing styles.
        try:
            from legacy_v17_design_system import APP_QSS, enhance_ui
            _v17_design_extra = APP_QSS
        except Exception as _v17_design_error:
            _v17_design_extra = ""
            print("[UI Patch N] Styles unavailable:", _v17_design_error)
        self.setStyleSheet(self._qss() + "\nQScrollArea#SidebarNavScroll { background: transparent; border: none; }\nQScrollArea#SidebarNavScroll > QWidget > QWidget { background: transparent; }\n" + _v17_style + "\n" + _v17_design_extra)
        if _v17_design_extra:
            try: enhance_ui(self)
            except Exception as _v17_ui_error: print("[UI Patch N] Font polish skipped:", _v17_ui_error)
        self._go("Settings")
        # LEGACY PATCH V / EXTRA REWARDS AND CLICK-THROUGH TOAST
        try:
            from legacy_v17_reward_plus import install_reward_extensions
            install_reward_extensions(self)
        except Exception as _legacy_patch_v_exc:
            print('[Legacy Patch V] Optional unlock UI:', _legacy_patch_v_exc)
        try:
            from legacy_v17_cursor import install_cursor
            install_cursor(self, _load_profile, _profile_asset_files, _draw_nav_icon)
        except Exception as exc:
            print("[Legacy Cursor] Standard cursor fallback:", exc)
        QTimer.singleShot(250, _qt_start_menu_music)
        QTimer.singleShot(900, self._load_pending_notifications)

    def _record_app_activity(self):
        """Persist active app time for easy 24-hour Legacy Coin challenges."""
        now=time.time()
        delta=max(0.0,min(30.0,now-float(getattr(self,"_app_activity_last",now))))
        self._app_activity_last=now
        if delta < 0.25:
            return
        p=_load_profile()
        p["app_active_seconds"]=float(p.get("app_active_seconds",0.0))+delta
        _save_profile(p)
        self.profile=p

    def _guide_repolish(self,w):
        if w is None: return
        try:
            w.style().unpolish(w); w.style().polish(w); w.update()
        except Exception: pass

    def _guide_clear_target(self):
        if self._guide_target is not None:
            try:
                self._guide_target.setGraphicsEffect(None)
                self._guide_target.setProperty("guidePulse",False)
                self._guide_repolish(self._guide_target)
            except Exception:
                pass
        self._guide_target=None
        self._guide_pulse_timer.stop()
        self._guide_pulse_on=False

    def _guide_set_target(self,w):
        self._guide_clear_target()
        self._guide_target=w
        if w is not None:
            # Keep the widget's geometry completely unchanged.
            glow=QGraphicsDropShadowEffect(w)
            glow.setOffset(0,0)
            glow.setBlurRadius(18)
            glow.setColor(QColor(255,63,152,190))
            w.setGraphicsEffect(glow)
            w.setProperty("guidePulse",True)
            self._guide_repolish(w)
            self._guide_pulse_timer.start()

    def _guide_pulse_tick(self):
        if self._guide_target is None:
            return
        self._guide_pulse_on=not self._guide_pulse_on
        effect=self._guide_target.graphicsEffect()
        if isinstance(effect,QGraphicsDropShadowEffect):
            effect.setBlurRadius(26 if self._guide_pulse_on else 10)
            effect.setColor(QColor(255,63,152,235 if self._guide_pulse_on else 95))

    def _set_guide_gate(self,locked):
        allowed={"Customize","About"}

        for name,btn in self.nav.items():
            is_locked=bool(locked and name not in allowed)
            btn.setProperty("guideLocked",is_locked)
            btn.setEnabled(not is_locked)
            btn.setToolTip("Locked — complete your Player Card setup first." if is_locked else "")

            if is_locked:
                btn.setIcon(_draw_lock_icon("#7540D8",20))
                btn.setIconSize(QSize(20,20))
            else:
                kind=btn.property("navKind")
                active=bool(btn.property("active"))
                btn.setIcon(_draw_nav_icon(kind,"#7A36E8" if active else "#2B2730"))
                btn.setIconSize(QSize(20,20))
            self._guide_repolish(btn)

        # Bottom/header actions are visibly locked too.
        action_specs=[
            (getattr(self,"start_button",None),"play","#FFFFFF"),
            (getattr(self,"save_settings_button",None),"save","#6B36C9"),
        ]
        for btn,kind,color in action_specs:
            if btn is None:
                continue
            btn.setProperty("guideLocked",bool(locked))
            btn.setEnabled(not locked)
            if locked:
                btn.setIcon(_draw_lock_icon("#7540D8",20))
            else:
                btn.setIcon(_draw_action_icon(kind,color,22))
            btn.setIconSize(QSize(22,22))
            self._guide_repolish(btn)

        one=getattr(self,"one_click",None)
        if one is not None:
            one.setProperty("guideLocked",bool(locked))
            one.setEnabled(not locked)
            if locked:
                one.setIcon(_draw_lock_icon("#7540D8",18))
                one.setIconSize(QSize(18,18))
            else:
                one.setIcon(QIcon())
            self._guide_repolish(one)

    def _queue_coach_toast(self,title,message,sound="normal"):
        self._notification_queue.append({"id":f"coach:{time.time_ns()}","reward_type":"coach","reward_index":0,"reward_path":_guide_coach_path() or "","title":title,"message":message,"sound":sound})
        self._show_next_notification()

    def _maybe_start_first_launch_guide(self):
        self.profile=_load_profile()
        if _profile_is_setup(self.profile): self._set_guide_gate(False); return
        self._set_guide_gate(True); self._guide_step="customize"
        self._queue_coach_toast("WELCOME, DANCER!","Oo-oh! Welcome, Dancer! I'm one of the Just Dance coaches and I'll show you around. First, customize your Player Card and save your profile to unlock all Legacy Sensor features.")
        self._guide_set_target(self.nav.get("Customize"))

    def _guide_customize_opened(self):
        if self._guide_step != "customize": return
        self._guide_step="avatar"
        for b in getattr(self,"avatar_buttons",[]):
            if not bool(b.property("locked")): self._guide_set_target(b); break

    def _guide_avatar_selected(self):
        if self._guide_step != "avatar": return
        self._guide_step="save"; self._guide_set_target(getattr(self,"save_profile_button",None))

    def _finish_first_launch_guide(self):
        # Save Profile is the actual completion action. Do not keep a new user
        # trapped in the guide just because the avatar-selection hint was skipped.
        # This function is only called by the explicit Save Profile button.
        self.profile=_load_profile()
        # Once the guide is complete, future Save Profile clicks should behave
        # like normal profile saves and must not replay the completion toast.
        if self.profile.get("guide_completed",False) and self.profile.get("profile_setup_complete",False):
            return
        if not self.profile.get("guide_xp_awarded",False):
            self.profile["xp"]=int(self.profile.get("xp",0))+GUIDE_REWARD_XP; self.profile["guide_xp_awarded"]=True
        self.profile["profile_setup_complete"]=True; self.profile["guide_completed"]=True; _save_profile(self.profile)
        self._guide_step=None; self._guide_clear_target(); self._set_guide_gate(False); self._refresh_player_card()
        self._queue_coach_toast("CONGRATULATIONS!",f"You unlocked all Legacy Sensor features! +{GUIDE_REWARD_XP} XP. Enjoy dancing!",sound="guide_complete")
        self.status.set_state("Guide Complete!",f"All features unlocked • +{GUIDE_REWARD_XP} XP")

    def _locked_asset_clicked(self,kind):
        label={"avatar":"Avatar","background":"Background","title":"Title"}.get(str(kind).lower(),"reward")
        self._queue_coach_toast("UH-OH!",f"You haven't unlocked this {label} yet! Complete its Challenge to unlock it.",sound="locked")

    def _load_pending_notifications(self):
        self.profile = _load_profile()
        pending = list(self.profile.get("pending_notifications", []) or [])
        if not pending:
            return

        # Move persisted items into the in-memory queue. Mark IDs as shown so
        # they cannot be generated again on a future profile comparison.
        shown = set(self.profile.get("shown_notification_ids", []) or [])
        for item in pending:
            if not isinstance(item, dict):
                continue
            self._notification_queue.append(item)
            if item.get("id"):
                shown.add(str(item["id"]))

        self.profile["pending_notifications"] = []
        self.profile["shown_notification_ids"] = sorted(shown)
        _save_profile(self.profile)
        self._show_next_notification()

    def _show_next_notification(self):
        if self._notification_widget is not None or not self._notification_queue:
            return

            # LEGACY PATCH T / NEON NOTIFICATIONS: cosmetic renderer with original fallback
        try:
            from legacy_v17_notifications import show_modern_notification
            if show_modern_notification(self, _asset_files,
                                        _qt_play_guide_complete_sound,
                                        _qt_play_locked_sound,
                                        _qt_play_unlock_sound):
                return
        except Exception as _patch_t_toast_error:
            print('[Legacy Patch T] Oryginalne powiadomienie:', _patch_t_toast_error)

        item = self._notification_queue.popleft()
        reward_type = str(item.get("reward_type","avatar")).lower()
        reward_index = int(item.get("reward_index",0))

        reward_path = item.get("reward_path") or None
        # PyInstaller one-file extracts assets to a different temporary folder
        # on every launch. Pending notifications may therefore contain a stale
        # absolute _MEIPASS path. Rebuild it from reward type/index.
        if not reward_path or not os.path.exists(reward_path):
            if reward_type == "avatar":
                files = _asset_files("avatars")
            elif reward_type == "background":
                files = _asset_files("backgrounds")
            else:
                files = []
            if files:
                reward_path = files[min(reward_index, len(files)-1)]

        panel = QFrame(self.centralWidget())
        panel.setObjectName("UnlockToast")
        panel.setFixedSize(390, 112)
        panel.setStyleSheet("""
            QFrame#UnlockToast {
                background:rgba(247,247,249,242);
                border:1px solid rgba(255,255,255,245);
                border-radius:16px;
            }
            QFrame#UnlockToast QLabel {
                background:transparent;
                border:none;
            }
        """)
        _qt_shadow(panel, blur=24, y=6, alpha=48)

        row = QHBoxLayout(panel)
        row.setContentsMargins(12,10,12,10)
        row.setSpacing(11)

        if reward_type == "coach":
            reward = _rounded_asset_thumb(reward_path,82,82)
            reward.setStyleSheet("background:rgba(255,255,255,210); border:1px solid rgba(220,214,226,220); border-radius:13px;")
        elif reward_type == "title":
            reward = QLabel(item.get("reward_name","TITLE"))
            reward.setAlignment(Qt.AlignCenter)
            reward.setWordWrap(True)
            reward.setFixedSize(82,82)
            reward.setStyleSheet(
                "background:rgba(255,255,255,220);"
                "border:1px solid rgba(220,214,226,220);"
                "border-radius:13px;color:#D92984;font-size:11px;font-weight:900;"
            )
        else:
            reward = _rounded_asset_thumb(reward_path, 82, 82)
            reward.setStyleSheet("background:rgba(255,255,255,210); border:1px solid rgba(220,214,226,220); border-radius:13px;")
        row.addWidget(reward)

        copy = QVBoxLayout()
        copy.setSpacing(2)

        top = QHBoxLayout()
        icon = QLabel()
        icon.setFixedSize(22,22)
        icon.setPixmap(_draw_nav_icon("challenges", "#25A75A", 21).pixmap(21,21))
        top.addWidget(icon)

        title = QLabel("LEGACY SENSOR GUIDE" if reward_type == "coach" else "CHALLENGE COMPLETE!")
        title.setStyleSheet("font-size:12px;font-weight:900;color:#7A36E8;letter-spacing:0.4px;" if reward_type == "coach" else "font-size:12px;font-weight:900;color:#25A75A;letter-spacing:0.4px;")
        top.addWidget(title)
        top.addStretch()
        copy.addLayout(top)

        if reward_type == "coach":
            congrats_text=item.get("message","Welcome, Dancer!"); reward_label=""
        elif reward_type == "background":
            congrats_text = "Congratulations! You unlocked a new Background!"; reward_label = "NEW BACKGROUND"
        elif reward_type == "title":
            congrats_text = "Congratulations! You unlocked a new Title!"; reward_label = "NEW TITLE"
        else:
            congrats_text = "Congratulations! You unlocked a new Avatar!"; reward_label = "NEW AVATAR"

        congrats = QLabel(congrats_text)
        congrats.setStyleSheet("font-size:13px;font-weight:800;color:#241F28;")
        congrats.setWordWrap(True)
        copy.addWidget(congrats)

        # Avatar/background identity is shown by its PNG thumbnail, not by a
        # filename or asset name. Titles have no PNG, so keep the title text.
        if reward_type == "title":
            challenge_name = QLabel(item.get("reward_name") or "New Title")
            challenge_name.setStyleSheet("font-size:11px;color:#716A76;font-weight:700;")
            copy.addWidget(challenge_name)

        if reward_label:
            reward_text = QLabel(reward_label)
            reward_text.setStyleSheet("font-size:9px;color:#8B8490;font-weight:900;letter-spacing:0.7px;")
            copy.addWidget(reward_text)

        row.addLayout(copy,1)

        self._notification_widget = panel

        parent_rect = self.centralWidget().rect()
        margin = 22
        end_x = max(margin, parent_rect.width() - panel.width() - margin)
        y = 24
        start_x = parent_rect.width() + 10

        panel.setGeometry(start_x, y, panel.width(), panel.height())
        panel.show()
        panel.raise_()

        sound_kind=item.get("sound","normal")
        if sound_kind == "guide_complete": _qt_play_guide_complete_sound()
        elif sound_kind == "locked": _qt_play_locked_sound()
        else: _qt_play_unlock_sound()

        anim = QPropertyAnimation(panel, b"geometry", self)
        anim.setDuration(430)
        anim.setStartValue(QRect(start_x, y, panel.width(), panel.height()))
        anim.setEndValue(QRect(end_x, y, panel.width(), panel.height()))
        anim.setEasingCurve(QEasingCurve.OutCubic)
        self._notification_anim = anim
        anim.start()

        QTimer.singleShot(5000, self._hide_notification)

    def _hide_notification(self):
        panel = self._notification_widget
        if panel is None:
            return

        parent_rect = self.centralWidget().rect()
        end_x = parent_rect.width() + 12
        g = panel.geometry()

        anim = QPropertyAnimation(panel, b"geometry", self)
        anim.setDuration(390)
        anim.setStartValue(g)
        anim.setEndValue(QRect(end_x, g.y(), g.width(), g.height()))
        anim.setEasingCurve(QEasingCurve.InCubic)
        self._notification_out_anim = anim

        def finish():
            if self._notification_widget is panel:
                panel.deleteLater()
                self._notification_widget = None
            QTimer.singleShot(180, self._show_next_notification)

        anim.finished.connect(finish)
        anim.start()

    def _qss(self):
        # Qt controls remain the existing widgets; only their visual language changes.
        return """
        QMainWindow { background: transparent; }
        QWidget { color: #20152C; font-family: "Segoe UI"; font-size: 13px; }
        #Sidebar { background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 rgba(29,16,49,250),stop:1 rgba(45,24,77,248)); border-right:1px solid rgba(246,151,230,80); }
        #Brand { font-size: 21px; font-weight: 800; color: #FFFFFF; }
        #Muted { color: #77717C; }
        #Version { color: #FF98D4; font-size:12px; font-weight: 900; }
        #HeaderTitle { font-size: 29px; font-weight: 900; color: #FFFFFF; }
        #HeaderSub { color: #E3C9EC; font-size: 13px; }
        #Card { background:rgba(247,236,255,230); border:1px solid rgba(255,196,243,145); border-radius:24px; }
        #SoftCard { background:rgba(246,236,255,220); border:1px solid rgba(221,191,253,180); border-radius:20px; }
        #DailyTaskCard { background:rgba(250,243,255,234); border:1px solid rgba(232,189,233,190); border-radius:20px; }
        #DailyTaskCard QLabel { background:transparent; border:none; }
        #DailyTaskCard QPushButton#Secondary { background:rgba(255,255,255,205); border:1px solid rgba(215,208,222,210); border-radius:10px; }
        #DailyTaskCard QPushButton#Action { border-radius:10px; }
        #CardTitle { font-size: 16px; font-weight: 900; color: #241139; }
        #CardDesc { color: #5F5965; font-size: 12px; }
        #PurpleBadge { background: #F0E7FF; color: #6A34D4; border-radius: 9px; padding: 7px 9px; font-weight: 700; }
        #PinkBadge { background: #FFE6F2; color: #D92984; border-radius: 9px; padding: 7px 9px; font-weight: 700; }
        #GreenBadge { background: #E6F8EE; color: #238A55; border-radius: 9px; padding: 7px 9px; font-weight: 700; }
        QPushButton#Nav { text-align:left; background:transparent; border:1px solid transparent; border-radius:13px; padding:11px 13px; color:#EFE5FF; font-size:14px; font-weight:700; }
        QPushButton#Nav:hover { background:rgba(255,176,243,48); border:1px solid rgba(255,176,243,90); }
        QPushButton#Nav[active="true"] { background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #F451B2,stop:1 #A84DEA); color:#FFFFFF; border:1px solid #FC94D1; font-weight:900; }
        QPushButton#Preset { background:rgba(253,244,255,245); border:1px solid #E3CCF5; border-radius:15px; min-height:46px; font-weight:800; color:#342345; }
        QPushButton#Preset:hover { border-color:#CFC0DF; background:#FAF7FC; }
        QPushButton#Preset[active="true"] { background:#FF2F94; border:1px solid #FF2F94; color:white; }
        QPushButton#Start { background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #F956A9,stop:1 #B54EEC); color:white; border:none; border-radius:15px; min-height:48px; font-size:15px; font-weight:900; }
        QPushButton#Start:hover { background:#F33E95; }
        QPushButton#Save { background:#FFF8FF; color:#7439BA; border:1px solid #DCC4EE; border-radius:15px; min-height:48px; font-size:14px; font-weight:800; }
        QPushButton#Save:hover { background:#F8F4FC; }
        QPushButton#OneClick {
            background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #F652AD,stop:1 #A94CE3);
            color:white;
            border:none;
            border-radius:12px;
            padding:0 16px;
            font-weight:800;
        }
        QPushButton#OneClick:hover { background:#6B29D8; }
        QLabel#LegacyAccountBadge {
            color:#FFE8F7; background:rgba(255,110,193,57);
            border:1px solid rgba(255,160,224,125); border-radius:14px;
            font-size:11px; font-weight:900; padding:6px 12px;
        }
        #StatusPanel {
            background:#1B1230;
            border:1px solid #2C2930;
            border-radius:12px;
            min-height:52px;
        }
        QPushButton#Action { background:#FF4FA3; color:white; border:none; border-radius:9px; padding:10px 18px; font-weight:700; }
        QPushButton#Secondary { background:white; color:#5B5361; border:1px solid #DCD5E2; border-radius:9px; padding:10px 18px; font-weight:700; }
        QScrollArea { border:none; background:transparent; }
        QScrollArea > QWidget > QWidget { background:transparent; }

        QScrollBar:vertical {
            background: rgba(80,74,86,20);
            width: 9px;
            margin: 4px 1px 4px 1px;
            border: none;
            border-radius: 4px;
        }
        QScrollBar::handle:vertical {
            background: rgba(78,71,84,92);
            min-height: 34px;
            border-radius: 4px;
        }
        QScrollBar::handle:vertical:hover {
            background: rgba(78,71,84,130);
        }
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
            height: 0px;
            background: transparent;
            border: none;
        }
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
            background: transparent;
        }
        QScrollBar:horizontal {
            background: rgba(80,74,86,20);
            height: 8px;
            margin: 1px 4px;
            border: none;
            border-radius: 4px;
        }
        QScrollBar::handle:horizontal {
            background: rgba(78,71,84,92);
            min-width: 34px;
            border-radius: 4px;
        }
        QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
            width: 0px;
            background: transparent;
            border: none;
        }
        #StatusBlack { background:#211335; color:white; border-radius:15px; padding:8px 18px; font-weight:800; min-height:48px; }

        QLineEdit {
            background: rgba(96,89,104,22);
            color:#211D25;
            border:1px solid rgba(161,151,171,85);
            border-radius:11px;
            padding:10px 13px;
            min-height:18px;
            selection-background-color:#FF4FA3;
        }
        QLineEdit:focus { border:1px solid #B38BEA; background:rgba(255,255,255,220); }

        QPushButton#AssetTile {
            background:rgba(241,238,244,205);
            border:1px solid rgba(194,187,202,155);
            border-radius:16px;
            padding:6px;
        }
        QPushButton#AssetTile:hover { background:rgba(255,255,255,238); border:1px solid #B99BE1; }
        QPushButton#AssetTile[selected="true"] { background:rgba(255,236,247,242); border:2px solid #FF4FA3; }
        QPushButton#AssetTile:disabled { background:rgba(225,222,229,190); border:1px solid rgba(185,179,191,120); }
        QPushButton#AssetTile[locked="true"] { background:rgba(225,222,229,190); border:1px solid rgba(185,179,191,120); }
        QPushButton#TitleTile[locked="true"] { color:#918A96; background:rgba(221,218,225,165); border:1px solid rgba(185,179,191,120); }
        QPushButton#Nav[guidePulse="true"] {
            background:rgba(255,238,247,235);
            color:#D92984;
            border:2px solid #FF4FA3;
            border-radius:10px;
        }
        QPushButton#AssetTile[guidePulse="true"] {
            background:rgba(255,236,247,242);
            border:2px solid #FF4FA3;
            border-radius:15px;
        }
        QPushButton#Action[guidePulse="true"] {
            background:#FF4FA3;
            color:white;
            border:2px solid #FFB8D8;
            border-radius:9px;
        }

        QPushButton#Nav[guideLocked="true"],
        QPushButton#Nav[guideLocked="true"]:disabled {
            background:rgba(255,255,255,150);
            color:rgba(82,76,88,120);
            border:1px solid rgba(215,207,222,150);
            border-radius:10px;
        }
        QPushButton#Start[guideLocked="true"],
        QPushButton#Save[guideLocked="true"],
        QPushButton#OneClick[guideLocked="true"] {
            background:rgba(242,239,245,205);
            color:rgba(95,88,101,125);
            border:1px solid rgba(205,197,214,170);
        }

        QPushButton#TitleTile {
            background:rgba(239,236,243,190);
            color:#4C4552;
            border:1px solid rgba(192,184,202,145);
            border-radius:12px;
            padding:11px 14px;
            font-weight:700;
        }
        QPushButton#TitleTile:hover { background:rgba(255,255,255,235); border-color:#B69ADB; }
        QPushButton#TitleTile[selected="true"] { background:#FFE6F2; color:#D92984; border:1px solid #FF8FC4; }
        QPushButton#TitleTile:disabled { color:#918A96; background:rgba(221,218,225,165); }

        QProgressBar {
            background:rgba(78,72,84,28);
            border:1px solid rgba(137,128,146,45);
            border-radius:5px;
            text-align:center;
            color:transparent;
        }
        QProgressBar::chunk {
            background:rgba(111,102,120,115);
            border-radius:4px;
        }
        QProgressBar#XPBar::chunk { background:#FF4FA3; }
        QProgressBar#ChallengeBar { background:rgba(229,225,233,170); border:none; border-radius:4px; }
        QProgressBar#ChallengeBar::chunk { background:rgba(109,94,123,125); border-radius:4px; }

        #StatCard {
            background:rgba(255,255,255,218);
            border:1px solid rgba(218,211,226,210);
            border-radius:13px;
        }
        #MiniNavCard {
            background:rgba(255,255,255,235);
            border:1px solid rgba(218,211,226,210);
            border-radius:14px;
        }

        QPushButton#ShareButton {
            background:rgba(255,255,255,215);
            color:#6E2DDA;
            border:1px solid rgba(255,255,255,210);
            border-radius:11px;
            padding:9px 14px;
            font-weight:800;
        }
        QPushButton#ShareButton:hover {
            background:white;
            border:1px solid #CBB1F1;
        }

        #PhotoDrawer {
            background:rgba(244,242,247,232);
            border:1px solid rgba(220,214,226,215);
            border-radius:16px;
        }
        QPushButton#PhotoTool {
            background:rgba(255,255,255,218);
            color:#423A48;
            border:1px solid rgba(213,205,221,210);
            border-radius:10px;
            padding:9px 12px;
            font-weight:700;
        }
        QPushButton#PhotoTool:hover {
            background:white;
            border:1px solid #C6A9EB;
            color:#6F34D9;
        }
        QPushButton#PhotoTab {
            background:rgba(255,255,255,185);
            color:#5E5664;
            border:1px solid rgba(211,204,218,180);
            border-radius:9px;
            padding:8px 9px;
            font-weight:700;
        }
        QPushButton#PhotoTab[active="true"] {
            background:#FFE6F2;
            border:1px solid #FF91C6;
            color:#D92984;
        }
        #PhotoHint {
            background:rgba(255,255,255,205);
            color:#625A68;
            border:1px solid rgba(220,214,226,190);
            border-radius:9px;
            padding:7px 10px;
            font-size:11px;
        }
        """

    def _card(self, icon, title, desc, control=None, accent="#7B52D8", note=None):
        card = QFrame()
        card.setObjectName("Card")
        card.setMinimumHeight(76)
        _qt_shadow(card, blur=20, y=5, alpha=24)
        row = QHBoxLayout(card)
        row.setContentsMargins(16, 13, 16, 13)
        row.setSpacing(13)

        bar = QFrame()
        bar.setFixedWidth(4)
        bar.setStyleSheet(f"background:{accent}; border-radius:2px;")
        row.addWidget(bar)

        icon_map = {
            "▣": "camera",
            "◉": "tracking",
            "♙": "coach",
            "∿": "smooth",
            "◎": "score",
            "↕": "calibration",
            "◈": "preview",
            "⌖": "face",
            "↻": "rotation",
            "audio": "audio",
            "players": "players",
            "fps": "camera",
        }
        icon_box = VectorIconBox(icon_map.get(icon, "tracking"), accent)
        row.addWidget(icon_box)

        copy = QVBoxLayout()
        copy.setSpacing(2)
        t = QLabel(title); t.setObjectName("CardTitle")
        d = QLabel(desc); d.setObjectName("CardDesc"); d.setWordWrap(True)
        copy.addWidget(t); copy.addWidget(d)
        if note:
            n = QLabel(note)
            n.setWordWrap(True)
            n.setStyleSheet("color:#7A717E; font-size:11px; font-style:italic;")
            copy.addWidget(n)
        row.addLayout(copy, 1)

        if control is not None:
            row.addWidget(control, 0, Qt.AlignRight | Qt.AlignVCenter)
        return card

    def _scroll(self, content):
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        area.setWidget(content)
        return area

    def _nav_button(self, kind, text):
        # LEGACY PATCH N / DESIGN SYSTEM: short display name; preserves navigation key.
        display_text = "WebApp / Phone" if kind == "phone" else text
        b = QPushButton(display_text.replace("&", "&&"))
        b.setObjectName("Nav")
        b.setProperty("active", False)
        b.setIcon(_draw_nav_icon(kind, "#DABDEB"))
        b.setIconSize(QSize(24, 24))
        b.setMinimumHeight(40)
        b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        b.setProperty("navKind", kind)
        b.clicked.connect(lambda: self._go(text))
        self.nav[text] = b
        return b

    def _phone_overlay_resize(self):
        if self._phone_overlay is not None:
            self._phone_overlay.setGeometry(self.centralWidget().rect())

    def _close_phone_sensor_overlay(self):
        # Hide only. Keep the dialog object alive so reopening Web App iOS
        # cannot leave a stale blur-only overlay after deleteLater().
        if self._phone_dialog is not None:
            try: self._phone_dialog.hide()
            except Exception: pass
        if self._phone_overlay is not None:
            self._phone_overlay.hide()
        for w in self._phone_blur_targets:
            try: w.setGraphicsEffect(None)
            except Exception: pass
        self._phone_blur_targets = []
        QApplication.processEvents()

    def _show_phone_sensor_overlay(self):
        if PhoneSensorService is None:
            self._queue_coach_toast("PHONE SENSOR", "Phone Sensor module is missing. Rebuild with the v1.7.0 BETA package.", sound="locked")
            return
        root = self.centralWidget()
        # Reuse the already-built QR dialog on subsequent opens. This avoids
        # the previous blur-only state caused by deferred Qt deletion.
        existing = getattr(self, "_phone_dialog", None)
        if existing is not None and self._phone_overlay is not None:
            self._phone_overlay_resize()
            for w in self._phone_blur_targets:
                try: w.setGraphicsEffect(None)
                except Exception: pass
            self._phone_blur_targets = []
            for w in (getattr(self, "sidebar", None), getattr(self, "main_body", None)):
                if w is None: continue
                try:
                    eff = QGraphicsBlurEffect(w); eff.setBlurRadius(7.5); w.setGraphicsEffect(eff); self._phone_blur_targets.append(w)
                except Exception: pass
            self._phone_overlay.setGeometry(root.rect()); self._phone_overlay.show(); self._phone_overlay.raise_()
            existing.show(); existing.raise_()
            existing.move((root.width()-existing.width())//2,(root.height()-existing.height())//2)
            QApplication.processEvents()
            return
        if self._phone_overlay is None:
            overlay = QFrame(root)
            overlay.setObjectName("PhoneOverlay")
            overlay.setStyleSheet("QFrame#PhoneOverlay{background:rgba(35,35,42,178);}")
            overlay.mousePressEvent = lambda e: e.accept()
            self._phone_overlay = overlay

        # Clear any effects left by a previous open, then apply exactly one blur to each target.
        for w in self._phone_blur_targets:
            try: w.setGraphicsEffect(None)
            except Exception: pass
        self._phone_blur_targets = []
        for w in (getattr(self, "sidebar", None), getattr(self, "main_body", None)):
            if w is None: continue
            try:
                eff = QGraphicsBlurEffect(w)
                eff.setBlurRadius(7.5)
                w.setGraphicsEffect(eff)
                self._phone_blur_targets.append(w)
            except Exception: pass

        overlay.setGeometry(root.rect())
        overlay.raise_()
        overlay.show()

        # Rebuild dialog each time so the QR always contains the current LAN IP.
        old = getattr(self, "_phone_dialog", None)
        if old is not None:
            try:
                old.hide(); old.setParent(None); old.deleteLater()
            except Exception: pass
        dialog = QFrame(overlay)
        dialog.setObjectName("PhoneDialog")
        dialog.setStyleSheet("""
            QFrame#PhoneDialog { background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #271246,stop:1 #421D79); border:2px solid #A75BCC; border-radius:28px; }
            QLabel#PhoneTitle { color:#FFFFFF; font-size:23px; font-weight:950; }
            QLabel#PhoneBeta { color:#FF9ADD; font-size:11px; font-weight:950; letter-spacing:1px; }
            QLabel#PhoneCopy { color:#E8CFEE; font-size:11px; }
            QLabel#PhoneCode { color:#FFFFFF; font-size:13px; font-weight:950; }
            QPushButton#PhoneStart { background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #FF64B4,stop:1 #B94BEC); color:white; border:none; border-radius:13px; min-height:44px; font-size:13px; font-weight:900; padding:0 14px; }
            QPushButton#PhoneClose { background:rgba(103,60,144,220); color:#FFF5FF; border:1px solid #B488DA; border-radius:13px; min-height:44px; font-size:13px; font-weight:800; padding:0 14px; }
        """)
        dialog.setFixedSize(min(740, max(510, root.width()-24)), min(685, max(580, root.height()-24)))
        dlg_l = QVBoxLayout(dialog)
        dlg_l.setContentsMargins(24,15,24,15); dlg_l.setSpacing(6)
        top=QHBoxLayout()
        title=QLabel("WebApp IOS & Android"); title.setObjectName("PhoneTitle")
        beta=QLabel("v1.7.0 BETA"); beta.setObjectName("PhoneBeta")
        top.addWidget(title); top.addStretch(); top.addWidget(beta,0,Qt.AlignTop)
        dlg_l.addLayout(top)
        copy=QLabel("Use your iPhone or Android phone camera as a Kinect-style sensor for Legacy Sensor.")
        copy.setObjectName("PhoneCopy"); copy.setWordWrap(True); dlg_l.addWidget(copy)
        # LEGACY PATCH L: Branded phone QR. QR URL and transport remain unchanged.
        try:
            profile = _load_profile()
            nick = str(profile.get('nickname','Legacy Dancer'))[:24]
            copy.setText('Scan the live QR code below to connect your phone. Pairing as ' + nick + '.')
        except Exception:
            pass

        try:
            if self.phone_service is None:
                self.phone_service = PhoneSensorService(os.path.join(BASE_DIR, "phone_sensor_webapp"))
            url = self.phone_service.start()
            self.phone_service_url = url
        except Exception as e:
            self.phone_service = None
            url = "Phone server unavailable"
            print("[PHONE SENSOR] start error:", e)

        try:
            if not url.startswith(('https://','http://')):
                raise ValueError('Local phone service is unavailable')
            from legacy_v17_qr_art import branded_qr_label
            qr_label=branded_qr_label(url, BASE_DIR, width=min(646,dialog.width()-52))
        except Exception as exc:
            print('[PHONE SENSOR] Branded QR fallback:',exc)
            # Real, unmodified local-service URL is still usable as ordinary QR.
            qr_label=QLabel(); qr_label.setAlignment(Qt.AlignCenter)
            qr_label.setFixedHeight(245)
            try:
                import qrcode, io
                q=qrcode.QRCode(version=None,box_size=7,border=4)
                q.add_data(url);q.make(fit=True)
                raw=q.make_image(fill_color='black',back_color='white').convert('RGB')
                buf=io.BytesIO();raw.save(buf,format='PNG')
                img=QImage.fromData(buf.getvalue())
                qr_label.setPixmap(QPixmap.fromImage(img).scaled(232,232,Qt.KeepAspectRatio,Qt.FastTransformation))
            except Exception:
                qr_label.setText('Phone connection unavailable\n'+url)
        dlg_l.addWidget(qr_label,0,Qt.AlignCenter)
        code=QLabel("SCAN WITH YOUR PHONE  •  SAME WI-FI")
        code.setObjectName("PhoneCode"); code.setAlignment(Qt.AlignCenter); dlg_l.addWidget(code)
        addr=QLabel(url); addr.setObjectName("PhoneCopy"); addr.setAlignment(Qt.AlignCenter); addr.setWordWrap(True); dlg_l.addWidget(addr)
        tip=QLabel("iPhone: scan with the camera (Safari).  Android: scan with the camera (Chrome), tap Advanced > Proceed on the certificate warning, then allow local network access. Phone and PC must be on the same Wi-Fi.")
        tip.setObjectName("PhoneCopy"); tip.setAlignment(Qt.AlignCenter); tip.setWordWrap(True); dlg_l.addWidget(tip)
        dlg_l.addStretch()
        row=QHBoxLayout(); row.setSpacing(8)
        close=QPushButton("✕  Close"); close.setObjectName("PhoneClose"); close.clicked.connect(self._close_phone_sensor_overlay); close.pressed.connect(lambda: None); row.addWidget(close,1)
        start=QPushButton("Start Phone Sensor"); start.setObjectName("PhoneStart")
        def _start_phone():
            self.result_camera = "PHONE"
            self.should_start = True
            self._close_phone_sensor_overlay()
            self.close()
        start.clicked.connect(_start_phone); row.addWidget(start,1)
        copy_url=QPushButton('Copy link');copy_url.setObjectName('PhoneClose')
        copy_url.clicked.connect(lambda checked=False, link=url: QApplication.clipboard().setText(link))
        row.insertWidget(1,copy_url,0)
        dlg_l.addLayout(row)
        self._phone_dialog=dialog
        dialog.move((root.width()-dialog.width())//2, (root.height()-dialog.height())//2)
        dialog.show(); dialog.raise_()
        # Clicking the sidebar item should not change the current page underneath.

    def _close_party_master_overlay(self):
        d = getattr(self, "_party_dialog", None)
        if d is not None:
            try:
                d.hide(); d.deleteLater()
            except Exception: pass
        self._party_dialog = None
        ov = getattr(self, "_party_overlay", None)
        if ov is not None:
            ov.hide()
        for w in getattr(self, "_party_blur_targets", []):
            try: w.setGraphicsEffect(None)
            except Exception: pass
        self._party_blur_targets = []
        QApplication.processEvents()

    def _show_party_master_overlay(self):
        if PhoneSensorService is None:
            self._queue_coach_toast("PARTY MASTER", "Phone Sensor module is missing. Rebuild with the v1.7.0 BETA package.", sound="locked")
            return
        try:
            from party_master_ui import PartyMasterDialog
        except Exception as e:
            print("[PARTY] party_master_ui import error:", e)
            self._queue_coach_toast("PARTY MASTER", "party_master_ui.py is missing. Rebuild with the Party Master package.", sound="locked")
            return
        # The party runs on the same phone server (certificate + ports), so start it if needed.
        try:
            if self.phone_service is None:
                self.phone_service = PhoneSensorService(os.path.join(BASE_DIR, "phone_sensor_webapp"))
            self.phone_service.start()
        except Exception as e:
            print("[PARTY] phone server start error:", e)
            self.phone_service = None
        try: self._close_phone_sensor_overlay()      # never show two overlays at once
        except Exception: pass
        self._close_party_master_overlay()

        root = self.centralWidget()
        if getattr(self, "_party_overlay", None) is None:
            overlay = QFrame(root)
            overlay.setObjectName("PartyOverlay")
            overlay.setStyleSheet("QFrame#PartyOverlay{background:rgba(35,35,42,178);}")
            overlay.mousePressEvent = lambda e: e.accept()
            self._party_overlay = overlay
        overlay = self._party_overlay
        self._party_blur_targets = []
        for w in (getattr(self, "sidebar", None), getattr(self, "main_body", None)):
            if w is None: continue
            try:
                eff = QGraphicsBlurEffect(w); eff.setBlurRadius(7.5); w.setGraphicsEffect(eff)
                self._party_blur_targets.append(w)
            except Exception: pass
        overlay.setGeometry(root.rect()); overlay.raise_(); overlay.show()

        def _start_party():
            # LS_W9_PARTY_MUSIC_HANDOFF: same cleanup as standard Start Sensor.
            # Stops menu music and launcher-only camera/animations; does NOT stop the PhoneSensorService.
            self._prepare_for_tracking_handoff()
            _qt_stop_menu_music()
            _qt_play_start_sound()
            self.result_camera = "PHONE"
            self.should_start = True
            self._close_party_master_overlay()
            QTimer.singleShot(120, self.close)
        size = (min(880, max(660, root.width()-36)), min(660, max(520, root.height()-36)))
        dialog = PartyMasterDialog(overlay, self.phone_service, _qt_asset, _start_party,
                                   self._close_party_master_overlay, size)
        self._party_dialog = dialog
        # LEGACY PATCH O / PARTY MASTER VISUALS ONLY
        try:
            from legacy_v17_party_polish import polish_party_dialog
            polish_party_dialog(dialog)
        except Exception as _party_ui_error:
            print('[UI Patch O] Party polish skipped:', _party_ui_error)
        dialog.move((root.width()-dialog.width())//2, (root.height()-dialog.height())//2)
        dialog.show(); dialog.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._phone_overlay_resize()
        _po = getattr(self, "_party_overlay", None)
        if _po is not None and _po.isVisible():
            _root = self.centralWidget(); _po.setGeometry(_root.rect())
            _pd = getattr(self, "_party_dialog", None)
            if _pd is not None:
                _pd.move((_root.width()-_pd.width())//2, (_root.height()-_pd.height())//2)
        if getattr(self, "_phone_dialog", None) is not None and self._phone_dialog.isVisible():
            root=self.centralWidget(); d=self._phone_dialog
            d.move((root.width()-d.width())//2,(root.height()-d.height())//2)

    def _build_sidebar(self):
        sb = QFrame()
        sb.setObjectName("Sidebar")
        sb.setMinimumWidth(196)
        sb.setMaximumWidth(196)
        sb.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)

        lay = QVBoxLayout(sb)
        lay.setContentsMargins(12, 14, 12, 14)
        lay.setSpacing(4)

        # Sidebar artwork is independent from the Windows/EXE icon.
        # Keep LegacySensor.ico for the taskbar/EXE, but show the project watermark here.
        logo = QLabel()
        logo.setAlignment(Qt.AlignCenter)
        logo.setFixedSize(128, 132)
        logo.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        watermark_path = _qt_asset(os.path.join("assets","watermark","watermark.png"))
        pix = QPixmap(watermark_path)
        if not pix.isNull():
            logo.setPixmap(pix.scaled(120,124,Qt.KeepAspectRatio,Qt.SmoothTransformation))
        lay.addWidget(logo, 0, Qt.AlignHCenter)
        # The watermark already contains both LEGACY SENSOR and BY ITSVEXOR.
        # Keep only the version underneath so the sidebar cannot overlap the artwork
        # when Windows maximizes or rescales the application.
        lay.addSpacing(5)

        ver = QLabel("v1.7.0 BETA")
        ver.setObjectName("Version")
        ver.setAlignment(Qt.AlignCenter)
        ver.setMinimumHeight(20)
        ver.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        lay.addWidget(ver)
        lay.addSpacing(10)

        # Keep the branding area isolated from the navigation. The navigation
        # itself is scrollable so short windows / DPI scaling can never push
        # buttons over the watermark in the upper-left corner.
        self.nav = {}
        nav_scroll = QScrollArea()
        nav_scroll.setObjectName("SidebarNavScroll")
        nav_scroll.setWidgetResizable(True)
        nav_scroll.setFrameShape(QFrame.NoFrame)
        nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        nav_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        nav_content = QWidget()
        nav_l = QVBoxLayout(nav_content)
        nav_l.setContentsMargins(0, 0, 0, 0)
        nav_l.setSpacing(4)
        for kind, text in (
            ("settings", "Settings"), ("camera", "Camera"),
            ("tracking", "Tracking"), ("phone", "WebApp IOS & Android"), ("party", "Party Master"),
            ("photobooth", "Photo Booth"), (None, None),
            ("player", "Player Card"), ("customize", "Customize"),
            ("challenges", "Challenges"), ("quiz", "Quiz Time"), ("gift", "Gift Machine"),
            ("collection", "Collection Book"), ("results", "Results"),
            ("about", "About"),
        ):
            if kind is None:
                nav_l.addSpacing(8)
            else:
                nav_l.addWidget(self._nav_button(kind, text))
        nav_l.addStretch(1)
        nav_scroll.setWidget(nav_content)
        lay.addWidget(nav_scroll, 1)

        copyright = QLabel("© 2026 ItsVexor\nAll rights reserved.")
        copyright.setAlignment(Qt.AlignCenter)
        copyright.setMinimumHeight(36)
        copyright.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        copyright.setStyleSheet("color:#99939E; font-size:11px;")
        lay.addWidget(copyright)
        return sb

    def _current_camera_fps_request(self):
        combo=getattr(self,"camera_fps_combo",None)
        if combo is not None:
            try:
                value=int(combo.currentData())
                return value if value in (30,60) else 0
            except Exception:
                pass
        return _camera_fps_request(self.cfg)

    def _current_camera_resolution(self):
        combo = getattr(self, "camera_res_combo", None)
        if combo is not None:
            try:
                w, h = combo.currentData()
                return int(w), int(h)
            except Exception:
                pass
        return _camera_resolution_request(self.cfg)

    def _sync_camera_selection(self, logical_id):
        """Keep Settings, Camera Test and Photo Booth on the same logical source."""
        try:
            logical_id = int(logical_id)
        except Exception:
            return
        for combo in (getattr(self,"camera_combo",None), getattr(self,"camera_test_combo",None), getattr(self,"pb_camera_combo",None)):
            if combo is None:
                continue
            pos = combo.findData(logical_id)
            if pos >= 0 and combo.currentIndex() != pos:
                combo.blockSignals(True)
                combo.setCurrentIndex(pos)
                combo.blockSignals(False)

    def _settings_page(self, requested_camera):
        # LEGACY PATCH R / QUALITY AND CHALLENGES UI — settings colors only
        content = QWidget()
        try:
            from legacy_v17_ui_refinements import SETTINGS_STYLE
            content.setObjectName('LegacySettingsHub')
            content.setStyleSheet(SETTINGS_STYLE)
        except Exception as _ls_r_settings_error:
            print('[Patch R] Settings styling skipped:',_ls_r_settings_error)
        col = QVBoxLayout(content)
        col.setContentsMargins(4, 4, 14, 12)
        col.setSpacing(10)

        current_cam = requested_camera if requested_camera in self.cameras else self.cfg.get("selected_camera", self.cameras[0])

        if self.cfg.get("high_fps_mode", False):
            initial_mode = "High FPS"
        elif self.cfg.get("performance_mode", False):
            initial_mode = "Performance"
        else:
            initial_mode = "Balanced"

        preset_card = QFrame()
        preset_card.setObjectName("Card")
        _qt_shadow(preset_card)
        p = QVBoxLayout(preset_card)
        p.setContentsMargins(18, 14, 18, 14)
        p.setSpacing(7)

        h = QHBoxLayout()
        title_wrap = QWidget()
        title_wrap_l = QHBoxLayout(title_wrap)
        title_wrap_l.setContentsMargins(0,0,0,0)
        title_wrap_l.setSpacing(7)
        preset_icon = QLabel()
        preset_icon.setPixmap(_draw_preset_icon("recommended", "#17141C", 18).pixmap(18,18))
        preset_icon.setFixedSize(18,18)
        title = QLabel("QUICK PRESET")
        title.setObjectName("CardTitle")
        title_wrap_l.addWidget(preset_icon)
        title_wrap_l.addWidget(title)
        h.addWidget(title_wrap); h.addStretch()
        p.addLayout(h)

        desc = QLabel("Pick a starting profile. Every option below can still be changed manually.")
        desc.setObjectName("CardDesc")
        p.addWidget(desc)

        prow = QHBoxLayout()
        prow.setSpacing(8)
        self.preset_buttons = {}
        preset_defs = [
            ("Recommended", "Recommended", "recommended"),
            ("Low-End PC", "Low-End PC", "lowend"),
            ("Stable Scoring", "Stable Scoring", "stable"),
        ]
        for key, label, icon_kind in preset_defs:
            b = QPushButton(label)
            b.setObjectName("Preset")
            b.setProperty("active", key == "Recommended")
            b.setProperty("presetIconKind", icon_kind)
            b.setIcon(_draw_preset_icon(icon_kind, "#2B2730"))
            b.setIconSize(QSize(20, 20))
            b.clicked.connect(lambda checked=False, n=key: self._apply_preset(n))
            self.preset_buttons[key] = b
            prow.addWidget(b)
        p.addLayout(prow)
        col.addWidget(preset_card)

        self.camera_combo = FancyComboBox()
        self.camera_combo.setMinimumWidth(250)
        for i in self.cameras:
            self.camera_combo.addItem(_camera_label(i), i)
        pos = self.camera_combo.findData(current_cam)
        if pos >= 0:
            self.camera_combo.setCurrentIndex(pos)
        self.camera_combo.currentIndexChanged.connect(
            lambda _=0: self._sync_camera_selection(self.camera_combo.currentData())
        )
        col.addWidget(self._card("▣", "Camera",
            "Select which webcam Legacy Sensor should use. Useful for USB webcams or a phone used as a webcam.",
            self.camera_combo, "#8B54F6"))

        self.camera_fps_combo = FancyComboBox()
        self.camera_fps_combo.setMinimumWidth(250)
        self.camera_fps_combo.addItem("Auto — 30 FPS (recommended)", 0)
        self.camera_fps_combo.addItem("30 FPS — Stable", 30)
        self.camera_fps_combo.addItem("60 FPS — Smoother Camera", 60)
        fps_pos=self.camera_fps_combo.findData(_camera_fps_request(self.cfg))
        if fps_pos >= 0:
            self.camera_fps_combo.setCurrentIndex(fps_pos)
        col.addWidget(self._card("fps", "Camera FPS",
            "Legacy Sensor checks what the camera really delivers and falls back automatically (for example 60 → 30 FPS) if your webcam cannot do your choice. 60 FPS gives lower latency and sharper fast moves. See the result in Camera Preview.",
            self.camera_fps_combo, "#2FA4EA"))

        self.camera_res_combo = FancyComboBox()
        self.camera_res_combo.setMinimumWidth(250)
        for _w, _h, _label in CAMERA_RESOLUTIONS:
            self.camera_res_combo.addItem(_label, (_w, _h))
        _cur_res = _camera_resolution_request(self.cfg)
        for _i in range(self.camera_res_combo.count()):
            if tuple(self.camera_res_combo.itemData(_i)) == _cur_res:
                self.camera_res_combo.setCurrentIndex(_i)
                break
        col.addWidget(self._card("▣", "Camera Resolution",
            "Higher resolution gives a cleaner picture after scaling. Legacy still receives 640 × 480 and tracking speed does not change; 16:9 modes are centre-cropped to 4:3. Many webcams only offer 60 FPS at 640 × 480.",
            self.camera_res_combo, "#2FA4EA"))

        self.camera_rotation_combo = FancyComboBox()
        self.camera_rotation_combo.setMinimumWidth(250)
        self.camera_rotation_combo.addItem("0° — Normal", 0)
        self.camera_rotation_combo.addItem("90° — Clockwise", 90)
        self.camera_rotation_combo.addItem("180° — Upside Down", 180)
        self.camera_rotation_combo.addItem("270° — Clockwise", 270)
        rotation_pos = self.camera_rotation_combo.findData(
            int(self.cfg.get("camera_rotation", 0))
        )
        if rotation_pos >= 0:
            self.camera_rotation_combo.setCurrentIndex(rotation_pos)
        col.addWidget(self._card("↻", "Camera Orientation",
            "Rotate a vertical or upside-down camera directly in Legacy Sensor. The same orientation is used by Camera Test, Photo Booth and body tracking.",
            self.camera_rotation_combo, "#EF5A9B"))

        self.audio_control = AudioSettingsControl(
            self.cfg.get("music_enabled", True),
            self.cfg.get("sfx_enabled", True),
            self.cfg.get("master_volume", 70),
        )
        self.audio_control.musicToggled.connect(self._audio_music_toggled)
        self.audio_control.sfxToggled.connect(self._audio_sfx_toggled)
        self.audio_control.volumeChanged.connect(self._audio_volume_changed)
        col.addWidget(self._card("audio", "Audio",
            "Control intro, title and menu music separately from Start Sensor, Guide and reward sounds.",
            self.audio_control, "#9A70E8"))

        self.player_count_combo = FancyComboBox()
        self.player_count_combo.setMinimumWidth(250)
        self.player_count_combo.addItem("1 Player — Stable", 1)
        self.player_count_combo.addItem("2 Players — Experimental", 2)
        player_count_pos = self.player_count_combo.findData(
            2 if int(self.cfg.get("player_count", 1)) == 2 else 1
        )
        if player_count_pos >= 0:
            self.player_count_combo.setCurrentIndex(player_count_pos)
        col.addWidget(self._card("players", "Players",
            "One player uses stable tracking. Two Players is experimental — slight tracking delays may occur depending on PC performance.",
            self.player_count_combo, "#4CBFD0"))

        self.mode_combo = FancyComboBox()
        self.mode_combo.setMinimumWidth(250)
        self.mode_combo.addItems(["Balanced", "Performance", "High FPS"])
        self.mode_combo.setCurrentText(initial_mode)
        col.addWidget(self._card("◉", "Tracking Mode",
            "Balanced: best default quality. Performance: lighter processing. High FPS: maximum speed for weaker PCs.",
            self.mode_combo, "#53CDBB"))

        self.coach_toggle = ToggleControl(self.cfg.get("coach_assist_enabled", True))
        col.addWidget(self._card("♙", "Coach Selection Assist",
            "Makes left/right movement more decisive when selecting a Coach.",
            self.coach_toggle, "#D955B7"))

        self.motion_menu_toggle = ToggleControl(self.cfg.get("motion_menu_control_enabled", False))
        col.addWidget(self._card("✋", "Motion Menu Control — Experimental",
            "Use hand gestures to move through Legacy menus. Up/Down/Left/Right = arrows; hold a hand toward the camera for 2 seconds = Enter. OFF by default.",
            self.motion_menu_toggle, "#E26A9B"))

        self.smoothing_combo = FancyComboBox()
        self.smoothing_combo.setMinimumWidth(250)
        self.smoothing_combo.addItems(["Responsive", "Balanced", "Smooth"])
        self.smoothing_combo.setCurrentText(self.cfg.get("motion_smoothing_mode", "Balanced"))
        col.addWidget(self._card("∿", "Motion Smoothing",
            "Responsive: fastest reaction. Balanced: recommended. Smooth: steadier movement with slightly more delay.",
            self.smoothing_combo, "#4F79F4"))

        self.scoring_toggle = ToggleControl(self.cfg.get("scoring_stability_enabled", True))
        col.addWidget(self._card("◎", "Scoring Stability",
            "Helps prevent random X/misses when a hand or foot is briefly lost. It does not force scores.",
            self.scoring_toggle, "#F5B316"))

        self.flex_toggle = ToggleControl(self.cfg.get("flexible_calibration_enabled", True))
        col.addWidget(self._card("↕", "Flexible Calibration",
            "Helps if full legs or feet are outside the camera frame. Normal full-body calibration is still tried first.",
            self.flex_toggle, "#8D55EF"))

        self.preview_combo = FancyComboBox()
        self.preview_combo.setMinimumWidth(250)
        self.preview_combo.addItems(["Full", "Low"])
        self.preview_combo.setCurrentText(self.cfg.get("preview_mode", "Low"))
        col.addWidget(self._card("◈", "Sensor Preview",
            "Full: live camera preview every frame. Low: lighter live camera preview with reduced UI rendering load (recommended while playing).",
            self.preview_combo, "#44B8D2"))

        # Face Follow removed from Settings; retained as a hidden compat toggle for presets.
        self.face_toggle = ToggleControl(False)

        # ---- v1.6.1: Appearance & Themes (applied live, saved immediately) ----
        # Launcher particles are optional and can be disabled live.
        self.confetti_toggle = ToggleControl(self.cfg.get("confetti_background", True))
        col.addWidget(self._card("✦", "Animated Background Confetti",
            "Show the drifting particles behind application screens. Turning this off can make the interface calmer.",
            self.confetti_toggle, "#C554E8"))
        from legacy_v17_cursor import set_launcher_confetti
        self.confetti_toggle.switch.toggled.connect(
            lambda enabled: set_launcher_confetti(self, enabled, save_config, save_user_settings))

        theme_title = QLabel("APPEARANCE & THEMES")
        theme_title.setObjectName("CardTitle")
        theme_title.setContentsMargins(4, 10, 0, 0)
        col.addWidget(theme_title)

        self.season_combo = FancyComboBox()
        self.season_combo.setMinimumWidth(250)
        self.season_combo.addItem("Automatic (by date)", "auto")
        self.season_combo.addItem("Off — normal UI", "off")
        _sm = str(self.cfg.get("seasonal_theme", "auto")).strip().lower()
        if _sm in ("off", "none", "false", "0", "disabled", "disable", "normal"):
            _sm = "off"
        _pos = self.season_combo.findData("off" if _sm == "off" else "auto")
        self.season_combo.setCurrentIndex(max(0, _pos))
        col.addWidget(self._card("✦", "Seasonal Theme",
            "Automatic: Halloween in October, Christmas in December. Off: always the normal UI and music.",
            self.season_combo, "#FF7A1A"))

        self.season_audio_toggle = ToggleControl(self.cfg.get("seasonal_audio", True))
        col.addWidget(self._card("audio", "Seasonal Music & Sounds",
            "Seasonal menu music and sound effects. Disable to keep the normal menu music while a theme is on.",
            self.season_audio_toggle, "#8D55EF"))

        self.season_fx_toggle = ToggleControl(self.cfg.get("seasonal_animations", True))
        col.addWidget(self._card("◎", "Seasonal Effects",
            "Falling leaves, snow and floating decorations. Disable for a calmer, lighter launcher.",
            self.season_fx_toggle, "#4CBFD0"))

        self.season_webs_toggle = ToggleControl(self.cfg.get("seasonal_webs", True))
        col.addWidget(self._card("∿", "Cobwebs & Spiders",
            "Halloween only: cobwebs in the corners and hanging spiders.",
            self.season_webs_toggle, "#67B66C"))

        self.season_combo.currentIndexChanged.connect(self._apply_theme_settings)
        for _t in (self.season_audio_toggle, self.season_fx_toggle, self.season_webs_toggle):
            _t.switch.toggled.connect(self._apply_theme_settings)

        col.addStretch(1)
        return self._scroll(content)

    def _apply_theme_settings(self, *_args):
        """v1.6.1: write the Appearance & Themes choices to the config, apply them live and save."""
        try:
            self.cfg["seasonal_theme"] = str(self.season_combo.currentData() or "auto")
            self.cfg["seasonal_audio"] = self.season_audio_toggle.isChecked()
            self.cfg["seasonal_animations"] = self.season_fx_toggle.isChecked()
            self.cfg["seasonal_webs"] = self.season_webs_toggle.isChecked()
            layer = getattr(self, "_seasonal", None)
            if layer is not None:
                layer.refresh()
            save_user_settings(self.cfg)
        except Exception as _e:
            print("[THEME] could not apply theme settings:", _e)

    def _sync_audio_controls_to_config(self):
        if not hasattr(self, "audio_control"):
            return
        self.cfg["music_enabled"] = self.audio_control.musicEnabled()
        self.cfg["sfx_enabled"] = self.audio_control.sfxEnabled()
        self.cfg["master_volume"] = self.audio_control.volume()
        _set_runtime_audio_config(self.cfg)

    def _audio_music_toggled(self, enabled):
        self._sync_audio_controls_to_config()
        if enabled and self.audio_control.volume() > 0:
            _qt_start_menu_music()
        else:
            _qt_stop_menu_music()

    def _audio_sfx_toggled(self, enabled):
        self._sync_audio_controls_to_config()

    def _audio_volume_changed(self, value):
        previous = int(self.cfg.get("master_volume", 70))
        self._sync_audio_controls_to_config()
        if (
            previous <= 0
            and int(value) > 0
            and self.audio_control.musicEnabled()
        ):
            _qt_start_menu_music()
        else:
            _qt_update_menu_music_volume()

    def _apply_preset(self, name):
        if name == "Low-End PC":
            self.mode_combo.setCurrentText("High FPS")
            self.smoothing_combo.setCurrentText("Responsive")
            self.scoring_toggle.setChecked(True)
            self.flex_toggle.setChecked(True)
            self.preview_combo.setCurrentText("Low")
            self.face_toggle.setChecked(False)
            self.coach_toggle.setChecked(True)
        elif name == "Stable Scoring":
            self.mode_combo.setCurrentText("Balanced")
            self.smoothing_combo.setCurrentText("Balanced")
            self.scoring_toggle.setChecked(True)
            self.flex_toggle.setChecked(True)
            self.preview_combo.setCurrentText("Low")
            self.face_toggle.setChecked(True)
            self.coach_toggle.setChecked(True)
        else:
            self.mode_combo.setCurrentText("Balanced")
            self.smoothing_combo.setCurrentText("Balanced")
            self.scoring_toggle.setChecked(True)
            self.flex_toggle.setChecked(True)
            self.preview_combo.setCurrentText("Low")
            self.face_toggle.setChecked(True)
            self.coach_toggle.setChecked(True)

        for n, b in self.preset_buttons.items():
            active = (n == name)
            b.setProperty("active", active)
            kind = b.property("presetIconKind")
            b.setIcon(_draw_preset_icon(kind, "#FFFFFF" if active else "#2B2730"))
            b.style().unpolish(b)
            b.style().polish(b)

    def _apply_scanned_cameras(self, sources):
        """Background camera scan finished: install the real list, keep the user's selection."""
        global _CAMERA_SOURCES
        if not sources or sources[0].get("_fallback"):
            self.status.set_state("No Cameras Found", "Start your webcam source, then use Refresh Cameras.")
            return
        names = ("camera_combo", "camera_test_combo", "pb_camera_combo")

        def key_of(logical):
            s = _camera_source_for(logical)
            return (int(s.get("index", -1)), s.get("backend_name"))

        selected = {}
        for name in names:
            c = getattr(self, name, None)
            if c is not None and c.currentData() is not None:
                try:
                    selected[name] = key_of(int(c.currentData()))
                except Exception:
                    pass
        _CAMERA_SOURCES = sources
        cams = [s["logical"] for s in sources]
        self.cameras = cams
        for name in names:
            combo = getattr(self, name, None)
            if combo is None:
                continue
            combo.blockSignals(True)
            combo.clear()
            for i in cams:
                combo.addItem(_camera_label(i), i)
            pos = 0
            want = selected.get(name)
            if want:
                for k, s in enumerate(sources):
                    if (int(s["index"]), s["backend_name"]) == want:
                        pos = k
                        break
            combo.setCurrentIndex(pos)
            combo.blockSignals(False)
        if hasattr(self, "camera_status") and getattr(self, "camera_cap", None) is None:
            self.camera_status.setText("Found: " + ", ".join(_camera_label(i) for i in cams))
        _write_camera_cache(sources)

    def _refresh_camera_lists(self):
        """Rescan cameras and preserve exact backend-specific sources."""
        self.status.set_state("Searching Cameras...","Scanning built-in, USB and virtual webcams.")
        QApplication.processEvents()

        cams = detect_available_cameras()
        self.cameras = cams

        for combo in (
            getattr(self, "camera_combo", None),
            getattr(self, "camera_test_combo", None),
            getattr(self, "pb_camera_combo", None),
        ):
            if combo is None:
                continue
            old_data = combo.currentData()
            combo.blockSignals(True)
            combo.clear()
            for i in cams:
                combo.addItem(_camera_label(i), i)
            pos = combo.findData(old_data)
            if pos >= 0:
                combo.setCurrentIndex(pos)
            combo.blockSignals(False)

        if hasattr(self, "camera_status"):
            self.camera_status.setText("Found: " + ", ".join(_camera_label(i) for i in cams))

        self.status.set_state(
            "Camera Scan Complete!",
            f"Found {len(cams)} camera source" + ("" if len(cams)==1 else "s") + "."
        )

    def _camera_page(self):
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(4, 4, 14, 10)
        col.setSpacing(12)

        top = QFrame()
        top.setObjectName("Card")
        _qt_shadow(top)
        l = QVBoxLayout(top)
        l.setContentsMargins(16, 14, 16, 14)
        t = QLabel("Camera Preview"); t.setObjectName("CardTitle")
        d = QLabel("Use this to check framing before starting Legacy Sensor. Try to keep your full body visible.")
        d.setObjectName("CardDesc")
        l.addWidget(t); l.addWidget(d)

        controls = QHBoxLayout()
        self.camera_test_combo = FancyComboBox()
        self.camera_test_combo.setMinimumWidth(285)
        for i in self.cameras:
            self.camera_test_combo.addItem(_camera_label(i), i)
        self.camera_test_combo.currentIndexChanged.connect(
            lambda _=0: self._sync_camera_selection(self.camera_test_combo.currentData())
        )
        controls.addWidget(self.camera_test_combo)
        test = QPushButton("Test Camera"); test.setObjectName("Action"); test.clicked.connect(self._start_camera)
        stop = QPushButton("Stop"); stop.setObjectName("Secondary"); stop.clicked.connect(self._stop_camera)
        refresh = QPushButton("Refresh Cameras"); refresh.setObjectName("Secondary")
        refresh.setIcon(_draw_nav_icon("camera","#6E35D8",18))
        refresh.setIconSize(QSize(18,18))
        refresh.clicked.connect(self._refresh_camera_lists)
        controls.addWidget(test); controls.addWidget(stop); controls.addWidget(refresh); controls.addStretch()
        l.addLayout(controls)
        col.addWidget(top)

        preview = QFrame()
        preview.setObjectName("Card")
        _qt_shadow(preview)
        pv = QVBoxLayout(preview)
        pv.setContentsMargins(12, 12, 12, 12)
        self.camera_view = QLabel("▣\nCamera preview is off")
        self.camera_view.setAlignment(Qt.AlignCenter)
        self.camera_view.setMinimumHeight(390)
        self.camera_view.setStyleSheet("background:#0C0C0E; color:white; border-radius:11px; font-size:18px;")
        self.camera_status = QLabel("Select a camera and click Test Camera. Virtual cameras: start DroidCam/Camo/OBS first, then Refresh Cameras.")
        self.camera_status.setAlignment(Qt.AlignCenter)
        self.camera_status.setObjectName("CardDesc")
        pv.addWidget(self.camera_view, 1)
        pv.addWidget(self.camera_status)
        col.addWidget(preview, 1)
        return page

    def _start_camera(self):
        self._stop_camera()
        try:
            data = self.camera_test_combo.currentData()
            idx = int(data if data is not None else self.cameras[0])
        except Exception:
            idx = self.cameras[0]

        src = _camera_source_for(idx)
        cap = open_camera(idx, require_frame=False, backend_name=src.get("backend_name"), native_index=src.get("index"))
        if cap is None or not cap.isOpened():
            try:
                if cap is not None:
                    cap.release()
            except Exception:
                pass
            self.camera_status.setText(
                "Could not open this camera. For DroidCam/Camo/OBS, start the source first and click Refresh Cameras."
            )
            return

        fps_request=self._current_camera_fps_request()
        req_w, req_h = self._current_camera_resolution()
        eff_fps = fps_request or 30
        self.camera_status.setText("Applying camera settings and checking what the camera really delivers...")
        QApplication.processEvents()
        try:
            _neg_key = f"{src.get('backend_name')}:{src.get('index')}:{req_w}x{req_h}@{eff_fps}"
            info = negotiate_camera(
                cap, req_w, req_h, eff_fps, mjpg=bool(self.cfg.get("camera_mjpg", True)),
                measure=((req_w, req_h) != (640, 480) or eff_fps >= 50), cache_key=_neg_key)
        except Exception as e:
            info = None
            print("[CAMERA] negotiation failed:", e)
        self.camera_cap = cap
        self.preview_timer.start(16 if eff_fps >= 50 else 33)
        try:
            backend = self.camera_cap.getBackendName()
        except Exception:
            backend = "compatible backend"
        if info:
            self.camera_status.setText(f"{_camera_label(idx)} ({backend}) • {info['summary']}.")
        else:
            self.camera_status.setText(f"{_camera_label(idx)} is active ({backend}).")

    def _camera_tick(self):
        if self.camera_cap is None:
            return
        ok, frame = self.camera_cap.read()
        if not ok or frame is None:
            # Keep the camera handle open. Built-in and virtual cameras can need
            # a short warm-up before the first frame.
            return
        frame = apply_camera_rotation(
            frame, self.camera_rotation_combo.currentData()
        )
        frame = cv2.flip(frame, 1)
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        img = QImage(rgb.data, w, h, ch * w, QImage.Format_RGB888).copy()
        pix = QPixmap.fromImage(img).scaled(
            self.camera_view.size(), Qt.KeepAspectRatio, Qt.FastTransformation
        )
        self.camera_view.setText("")
        self.camera_view.setPixmap(pix)

    def _stop_camera(self):
        self.preview_timer.stop()
        if self.camera_cap is not None:
            try:
                self.camera_cap.release()
            except Exception:
                pass
        self.camera_cap = None
        if hasattr(self, "camera_view"):
            self.camera_view.setPixmap(QPixmap())
            self.camera_view.setText("▣\nCamera preview is off")

    def _photo_booth_page(self):
        page=QWidget()
        col=QVBoxLayout(page)
        col.setContentsMargins(4,4,14,10)
        col.setSpacing(10)

        top=QFrame(); top.setObjectName("Card"); _qt_shadow(top,blur=18,y=4,alpha=22)
        tl=QHBoxLayout(top); tl.setContentsMargins(12,8,12,8); tl.setSpacing(7)

        self.pb_camera_combo=FancyComboBox()
        self.pb_camera_combo.setMinimumWidth(240)
        for i in self.cameras:
            self.pb_camera_combo.addItem(_camera_label(i), i)
        self.pb_camera_combo.currentIndexChanged.connect(
            lambda _=0: self._sync_camera_selection(self.pb_camera_combo.currentData())
        )
        tl.addWidget(self.pb_camera_combo)

        start=QPushButton("Camera On"); start.setObjectName("PhotoTool")
        start.setIcon(_draw_nav_icon("camera","#6E35D8",18)); start.setIconSize(QSize(18,18))
        start.clicked.connect(self._start_photo_booth_camera); tl.addWidget(start)

        stop=QPushButton("Stop"); stop.setObjectName("PhotoTool")
        stop.clicked.connect(self._stop_photo_booth_camera); tl.addWidget(stop)

        refresh_pb=QPushButton("Refresh"); refresh_pb.setObjectName("PhotoTool")
        refresh_pb.setIcon(_draw_nav_icon("camera","#6E35D8",17))
        refresh_pb.setIconSize(QSize(17,17))
        refresh_pb.setToolTip("Rescan built-in, USB and virtual cameras")
        refresh_pb.clicked.connect(self._refresh_camera_lists)
        tl.addWidget(refresh_pb)

        tl.addStretch()

        st=QPushButton("Stickers"); st.setObjectName("PhotoTool")
        st.setIcon(_draw_nav_icon("stickers","#D92984",19)); st.setIconSize(QSize(19,19))
        st.clicked.connect(self._toggle_photo_drawer); tl.addWidget(st)

        clear=QPushButton("Clear"); clear.setObjectName("PhotoTool")
        clear.setIcon(_draw_nav_icon("trash","#6C6471",18)); clear.setIconSize(QSize(18,18))
        clear.clicked.connect(lambda:self.pb_canvas.clear_stickers()); tl.addWidget(clear)
        col.addWidget(top)

        stage=QHBoxLayout(); stage.setSpacing(10)

        self.pb_drawer=QFrame(); self.pb_drawer.setObjectName("PhotoDrawer")
        self.pb_drawer.setMinimumWidth(0); self.pb_drawer.setMaximumWidth(0)
        dl=QVBoxLayout(self.pb_drawer); dl.setContentsMargins(11,11,11,11); dl.setSpacing(8)

        dt=QLabel("STICKERS"); dt.setStyleSheet("font-size:15px;font-weight:900;color:#2C2730;")
        dl.addWidget(dt)

        tabs=QHBoxLayout()
        self.pb_avatar_tab=QPushButton("Avatars"); self.pb_avatar_tab.setObjectName("PhotoTab")
        self.pb_avatar_tab.setProperty("active",True)
        self.pb_avatar_tab.clicked.connect(lambda:self._populate_photo_stickers("avatars"))
        tabs.addWidget(self.pb_avatar_tab)

        self.pb_coach_tab=QPushButton("Coaches"); self.pb_coach_tab.setObjectName("PhotoTab")
        self.pb_coach_tab.setProperty("active",False)
        self.pb_coach_tab.clicked.connect(lambda:self._populate_photo_stickers("coaches"))
        tabs.addWidget(self.pb_coach_tab)
        dl.addLayout(tabs)

        self.pb_sticker_scroll=QScrollArea(); self.pb_sticker_scroll.setWidgetResizable(True)
        self.pb_sticker_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.pb_sticker_host=QWidget()
        self.pb_sticker_grid=QGridLayout(self.pb_sticker_host)
        self.pb_sticker_grid.setContentsMargins(2,2,2,2); self.pb_sticker_grid.setSpacing(7)
        self.pb_sticker_scroll.setWidget(self.pb_sticker_host)
        dl.addWidget(self.pb_sticker_scroll,1)
        stage.addWidget(self.pb_drawer)

        card=QFrame(); card.setObjectName("Card"); _qt_shadow(card,blur=22,y=5,alpha=28)
        cl=QVBoxLayout(card); cl.setContentsMargins(10,10,10,10); cl.setSpacing(8)

        self.pb_canvas=PhotoBoothCanvas()
        cl.addWidget(self.pb_canvas,1)

        hint=QLabel("Drag stickers • Mouse wheel = resize • Right-click / Delete = remove")
        hint.setObjectName("PhotoHint"); hint.setAlignment(Qt.AlignCenter)
        cl.addWidget(hint)

        # Sticker editing controls live inside the drawer so the camera area stays wide.
        editrow=QHBoxLayout(); editrow.setSpacing(5)
        smaller=QPushButton(""); smaller.setObjectName("PhotoTool")
        smaller.setToolTip("Smaller")
        smaller.setIcon(_draw_nav_icon("smaller","#6E35D8",18))
        smaller.clicked.connect(lambda:self.pb_canvas.scale_selected(0.88)); editrow.addWidget(smaller)

        larger=QPushButton(""); larger.setObjectName("PhotoTool")
        larger.setToolTip("Larger")
        larger.setIcon(_draw_nav_icon("larger","#6E35D8",18))
        larger.clicked.connect(lambda:self.pb_canvas.scale_selected(1.14)); editrow.addWidget(larger)

        delete=QPushButton(""); delete.setObjectName("PhotoTool")
        delete.setToolTip("Delete selected sticker")
        delete.setIcon(_draw_nav_icon("trash","#6C6471",18))
        delete.clicked.connect(self.pb_canvas.delete_selected); editrow.addWidget(delete)
        dl.addLayout(editrow)

        tools=QHBoxLayout(); tools.setSpacing(8)
        tools.addStretch()

        self.pb_retake_btn=QPushButton("Retake"); self.pb_retake_btn.setObjectName("Secondary")
        self.pb_retake_btn.setIcon(_draw_nav_icon("retake","#5B5361",18))
        self.pb_retake_btn.clicked.connect(self._photo_retake); self.pb_retake_btn.hide()
        tools.addWidget(self.pb_retake_btn)

        self.pb_save_btn=QPushButton("Save Photo"); self.pb_save_btn.setObjectName("Secondary")
        self.pb_save_btn.setIcon(_draw_nav_icon("download","#6E35D8",18))
        self.pb_save_btn.clicked.connect(self._save_photo_booth); self.pb_save_btn.hide()
        tools.addWidget(self.pb_save_btn)

        self.pb_take_btn=QPushButton("Take a Photo"); self.pb_take_btn.setObjectName("Action")
        self.pb_take_btn.setIcon(_draw_nav_icon("photobooth","#FFFFFF",20)); self.pb_take_btn.setIconSize(QSize(20,20))
        self.pb_take_btn.clicked.connect(self._take_photo_booth); tools.addWidget(self.pb_take_btn)

        cl.addLayout(tools)
        stage.addWidget(card,1)
        col.addLayout(stage,1)

        QTimer.singleShot(0,lambda:self._populate_photo_stickers("avatars"))
        return page

    def _toggle_photo_drawer(self):
        target=190 if not self.pb_drawer_open else 0
        self.pb_drawer_open=not self.pb_drawer_open
        anim=QPropertyAnimation(self.pb_drawer,b"maximumWidth",self)
        anim.setDuration(320)
        anim.setStartValue(self.pb_drawer.maximumWidth())
        anim.setEndValue(target)
        anim.setEasingCurve(QEasingCurve.OutCubic if target else QEasingCurve.InCubic)
        self.pb_drawer_anim=anim
        anim.start()

    def _clear_layout_widgets(self,layout):
        while layout.count():
            item=layout.takeAt(0)
            w=item.widget()
            if w is not None:
                w.deleteLater()
            child=item.layout()
            if child is not None:
                self._clear_layout_widgets(child)

    def _populate_photo_stickers(self,kind):
        if not hasattr(self,"pb_sticker_grid"):
            return
        self._clear_layout_widgets(self.pb_sticker_grid)
        for button,active in [
            (getattr(self,"pb_avatar_tab",None),kind=="avatars"),
            (getattr(self,"pb_coach_tab",None),kind=="coaches"),
        ]:
            if button is not None:
                button.setProperty("active",active)
                button.style().unpolish(button); button.style().polish(button)

        self.profile=_load_profile()
        if kind=="avatars":
            # Base avatars + every Avatar unlocked from the Gift Machine.
            files=_profile_asset_files("avatars",self.profile)
        elif kind=="coaches":
            # Keep the original Photo Booth coach library and append only the
            # Gift Machine coach stickers the player has actually unlocked.
            files=list(_asset_files("coaches"))
            unlocked=list(_gift_unlocked_files(self.profile,"stickers"))
            seen={os.path.basename(p).lower() for p in files}
            files += [p for p in unlocked if os.path.basename(p).lower() not in seen]
        else:
            files=_asset_files(kind)
        for i,path in enumerate(files):
            b=QPushButton(); b.setObjectName("AssetTile"); b.setFixedSize(76,76)
            b.setIcon(_asset_button_icon(path,locked=False,size=64)); b.setIconSize(QSize(64,64))
            b.setToolTip(os.path.splitext(os.path.basename(path))[0])
            b.clicked.connect(lambda checked=False,p=path:self.pb_canvas.add_sticker(p))
            self.pb_sticker_grid.addWidget(b,i//2,i%2)
        self.pb_sticker_grid.setRowStretch((len(files)+1)//2,1)

    def _start_photo_booth_camera(self):
        self._stop_camera()
        self._stop_photo_booth_camera(keep_preview=True)
        try:
            data=self.pb_camera_combo.currentData()
            idx=int(data if data is not None else (self.cameras[0] if self.cameras else 0))
        except Exception:
            idx=self.cameras[0] if self.cameras else 0

        src=_camera_source_for(idx)
        cap=open_camera(idx,require_frame=False,backend_name=src.get("backend_name"),native_index=src.get("index"))
        if cap is None or not cap.isOpened():
            try:
                if cap is not None:
                    cap.release()
            except Exception:
                pass
            self.status.set_state(
                "Camera Error",
                "Could not open this camera. Start DroidCam/Camo/OBS first, then click Refresh."
            )
            return

        try:
            cap.set(cv2.CAP_PROP_BUFFERSIZE,1)
            cap.set(cv2.CAP_PROP_FRAME_WIDTH,1280)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT,720)
            fps_request=self._current_camera_fps_request()
            if fps_request:
                cap.set(cv2.CAP_PROP_FPS,fps_request)
        except Exception:
            fps_request=0

        self.pb_cap=cap
        self.pb_canvas.set_frozen(False)
        self.pb_timer.start(16 if fps_request==60 else 33)
        self.status.set_state("Photo Booth Ready!","Camera is live. Add stickers and take a photo.")

    def _photo_booth_tick(self):
        if self.pb_cap is None or self.pb_canvas.frozen:
            return
        ok,frame=self.pb_cap.read()
        if not ok or frame is None:
            # Do not close a late-starting virtual/built-in camera.
            return
        frame=apply_camera_rotation(
            frame,self.camera_rotation_combo.currentData()
        )
        frame=cv2.flip(frame,1)
        rgb=cv2.cvtColor(frame,cv2.COLOR_BGR2RGB)
        h,w,ch=rgb.shape
        img=QImage(rgb.data,w,h,ch*w,QImage.Format_RGB888).copy()
        self.pb_canvas.set_frame(img)

    def _stop_photo_booth_camera(self,keep_preview=False):
        self.pb_timer.stop()
        if self.pb_cap is not None:
            try:self.pb_cap.release()
            except Exception:pass
        self.pb_cap=None
        if not keep_preview and hasattr(self,"pb_canvas"):
            self.pb_canvas.set_frozen(False)
            self.pb_canvas.clear_frame()
            self.pb_last_photo=QPixmap()
            if hasattr(self,"pb_take_btn"):
                self.pb_take_btn.show(); self.pb_save_btn.hide(); self.pb_retake_btn.hide()

    def _take_photo_booth(self):
        if not hasattr(self,"pb_canvas") or self.pb_canvas.frame is None:
            self.status.set_state("Photo Booth","Start the camera before taking a photo.")
            return

        self.pb_canvas.set_frozen(True)
        self.pb_last_photo=self.pb_canvas.render_photo()
        if self.pb_last_photo.isNull():
            self.pb_canvas.set_frozen(False)
            self.status.set_state("Photo Booth","Could not capture this frame.")
            return

        flash=QFrame(self.pb_canvas)
        flash.setStyleSheet("background:rgba(255,255,255,235);border:none;border-radius:13px;")
        flash.setGeometry(self.pb_canvas.rect()); flash.show(); flash.raise_()
        QTimer.singleShot(120,flash.deleteLater)

        self.pb_take_btn.hide(); self.pb_save_btn.show(); self.pb_retake_btn.show()
        self.status.set_state("Photo Captured!","Preview ready. Save it or retake.")

    def _photo_retake(self):
        self.pb_last_photo=QPixmap()
        self.pb_canvas.set_frozen(False)
        self.pb_take_btn.show(); self.pb_save_btn.hide(); self.pb_retake_btn.hide()
        self.status.set_state("Photo Booth Ready!","Camera is live again.")

    def _save_photo_booth(self):
        if self.pb_last_photo.isNull():
            self.status.set_state("Photo Booth","Take a photo first.")
            return

        nickname=_safe_share_name(self.profile.get("nickname","ItsVexor"))
        stamp=time.strftime("%Y-%m-%d_%H%M")
        default_path=os.path.join(_default_share_dir(),f"LegacySensor_PhotoBooth_{nickname}_{stamp}.png")
        path,_=QFileDialog.getSaveFileName(self,"Save Legacy Sensor Photo Booth image",default_path,"PNG image (*.png)")
        if not path:
            return
        if not path.lower().endswith(".png"):
            path+=".png"

        if self.pb_last_photo.save(path,"PNG"):
            profile=_load_profile()
            before_profile=dict(profile)
            profile["photo_count"]=int(profile.get("photo_count",0))+1

            # Queue every reward crossed by this Photo Booth save.
            profile=_queue_new_rewards(before_profile, profile)
            _save_profile(profile)
            self.profile=profile
            self.status.set_state("Photo Saved!",os.path.basename(path))

            # The normal app window is already visible here, so show queued
            # congratulations immediately.
            QTimer.singleShot(180, self._load_pending_notifications)
        else:
            self.status.set_state("Save Failed","Could not save the Photo Booth image.")

    def _tracking_page(self):
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(4, 4, 14, 10)
        col.setSpacing(12)

        top = QFrame()
        top.setObjectName("Card")
        _qt_shadow(top)
        l = QVBoxLayout(top)
        l.setContentsMargins(18, 16, 18, 16)

        h = QHBoxLayout()
        t = QLabel("Tracking Setup Check"); t.setObjectName("CardTitle")
        self.track_ready = QLabel("✓  READY TO TEST"); self.track_ready.setObjectName("GreenBadge")
        h.addWidget(t); h.addStretch(); h.addWidget(self.track_ready)
        l.addLayout(h)
        self.track_summary = QLabel()
        self.track_summary.setObjectName("CardDesc")
        l.addWidget(self.track_summary)
        col.addWidget(top)

        tips = QFrame()
        tips.setObjectName("Card")
        _qt_shadow(tips)
        tl = QVBoxLayout(tips)
        tl.setContentsMargins(18, 16, 18, 16)
        tt = QLabel("For the best tracking"); tt.setObjectName("CardTitle")
        tl.addWidget(tt)
        for s in [
            "✓  Keep your whole body visible when possible",
            "✓  Use good room lighting",
            "✓  Leave some space between you and the camera",
            "✓  If tracking FPS is low try the Low-End PC preset",
            "✓  Stable Scoring is recommended if hands or feet are briefly lost",
        ]:
            q = QLabel(s)
            q.setStyleSheet("color:#4F765E; font-size:13px; padding:3px;")
            tl.addWidget(q)
        col.addWidget(tips)

        legend = QFrame()
        legend.setObjectName("Card")
        _qt_shadow(legend)
        ll = QVBoxLayout(legend)
        ll.setContentsMargins(18, 16, 18, 16)
        lt = QLabel("Live Sensor Status")
        lt.setObjectName("CardTitle")
        ld = QLabel(
            "The Sensor preview now shows a green skeleton in both Full and Low modes. "
            "POSE FOUND means the camera can see you but calibration still needs better framing. "
            "TRACKED — READY TO DANCE means the skeleton is actively being sent to Legacy."
        )
        ld.setObjectName("CardDesc")
        ld.setWordWrap(True)
        ll.addWidget(lt)
        ll.addWidget(ld)
        col.addWidget(legend)

        refresh = QPushButton("Refresh Tracking Check")
        refresh.setObjectName("Action")
        refresh.clicked.connect(self._refresh_tracking)
        col.addWidget(refresh, 0, Qt.AlignLeft)
        col.addStretch()
        self._refresh_tracking()
        return page

    def _refresh_tracking(self):
        if not hasattr(self, "track_summary"):
            return
        self.track_summary.setText(
            f"Mode: {self.mode_combo.currentText()}    •    "
            f"Smoothing: {self.smoothing_combo.currentText()}    •    "
            f"Scoring Stability: {'ON' if self.scoring_toggle.isChecked() else 'OFF'}    •    "
            f"Flexible Calibration: {'ON' if self.flex_toggle.isChecked() else 'OFF'}"
        )

    def _about_page(self):
        content = QWidget()
        col = QVBoxLayout(content)
        col.setContentsMargins(4, 4, 14, 12)
        col.setSpacing(12)

        welcome = QFrame()
        welcome.setObjectName("Card")
        _qt_shadow(welcome)
        wl = QVBoxLayout(welcome)
        wl.setContentsMargins(18, 16, 18, 16)
        t = QLabel("WELCOME JUST DANCERS!")
        t.setObjectName("CardTitle")
        wl.addWidget(t)
        d = QLabel(
            "Hey everyone! ItsVexor here!\n\n"
            "Legacy Sensor was created for Just Dance Legacy Offline Mod players who do not have a real Kinect Sensor. "
            "If you have a webcam or a built-in laptop camera you can use Legacy Sensor to emulate Kinect tracking and play supported songs.\n\n"
            "Please remember that this is a BETA version. Camera-based Kinect emulation will not be exactly the same as a real Kinect Sensor."
        )
        d.setObjectName("CardDesc")
        d.setWordWrap(True)
        wl.addWidget(d)
        col.addWidget(welcome)

        steps = QFrame()
        steps.setObjectName("Card")
        _qt_shadow(steps)
        sl = QVBoxLayout(steps)
        sl.setContentsMargins(18, 16, 18, 16)
        sl.setSpacing(8)
        st = QLabel("HOW TO USE LEGACY SENSOR")
        st.setObjectName("CardTitle")
        sl.addWidget(st)

        for num, title, body in [
            ("1", "Replace kinect10.dll", "Take the kinect10.dll file from the ZIP and replace the old kinect10.dll in your LegacyPC-Game folder."),
            ("2", "Open Legacy Sensor", "Open Legacy Sensor by ItsVexor and wait for it to load. Make sure the camera can see your whole body."),
            ("3", "Start the game", "Open Just Dance Legacy. On the controller selection screen choose Kinect Sensor."),
            ("4", "Choose a song and enjoy", "Keep Legacy Sensor running while you play."),
        ]:
            r = QFrame()
            r.setObjectName("SoftCard")
            rl = QHBoxLayout(r)
            rl.setContentsMargins(12, 10, 12, 10)
            n = QLabel(num)
            n.setFixedSize(34, 34)
            n.setAlignment(Qt.AlignCenter)
            n.setStyleSheet("background:#FF4FA3;color:white;border-radius:17px;font-weight:800;")
            copy = QVBoxLayout()
            a = QLabel(title); a.setObjectName("CardTitle")
            b = QLabel(body); b.setObjectName("CardDesc"); b.setWordWrap(True)
            copy.addWidget(a); copy.addWidget(b)
            rl.addWidget(n); rl.addLayout(copy, 1)
            sl.addWidget(r)
        col.addWidget(steps)

        priority = QFrame()
        priority.setObjectName("Card")
        _qt_shadow(priority)
        pl = QVBoxLayout(priority)
        pl.setContentsMargins(18, 16, 18, 16)
        pt = QLabel("⚡  PERFORMANCE PRIORITY")
        pt.setObjectName("CardTitle")
        pl.addWidget(pt)

        pd = QLabel(
            "For lower tracking lag you can set the Legacy Sensor process priority manually in Windows. "
            "This is intentionally not changed automatically by the app."
        )
        pd.setObjectName("CardDesc")
        pd.setWordWrap(True)
        pl.addWidget(pd)

        hi = QLabel("✓  RECOMMENDED: HIGH")
        hi.setObjectName("GreenBadge")
        pl.addWidget(hi, 0, Qt.AlignLeft)

        hs = QLabel(
            "How to change priority:\n"
            "1. Open Task Manager (Ctrl + Shift + Esc)\n"
            "2. Go to Details\n"
            "3. Find Legacy Sensor by ItsVexor.exe\n"
            "4. Right-click → Set priority → High"
        )
        hs.setObjectName("CardDesc")
        hs.setWordWrap(True)
        pl.addWidget(hs)

        rt = QLabel("⚠  OPTIONAL: REALTIME")
        rt.setObjectName("PinkBadge")
        pl.addWidget(rt, 0, Qt.AlignLeft)

        warn = QLabel(
            "Realtime may reduce lag further, but it can reduce the performance or stability of other Windows applications. "
            "If anything becomes unstable, switch back to HIGH or NORMAL."
        )
        warn.setObjectName("CardDesc")
        warn.setWordWrap(True)
        pl.addWidget(warn)
        col.addWidget(priority)

        imp = QFrame()
        imp.setObjectName("Card")
        _qt_shadow(imp)
        il = QVBoxLayout(imp)
        il.setContentsMargins(18, 16, 18, 16)
        it = QLabel("IMPORTANT")
        it.setObjectName("CardTitle")
        il.addWidget(it)
        for line in [
            "• Legacy Sensor is currently in BETA",
            "• A webcam or built-in laptop camera is required",
            "• Keep your whole body visible for the best tracking",
            "• Do not close Legacy Sensor while playing",
            "• Results can vary depending on your camera and PC",
        ]:
            q = QLabel(line)
            q.setObjectName("CardDesc")
            il.addWidget(q)
        col.addWidget(imp)
        col.addStretch()
        return self._scroll(content)

    def _player_card_page(self):
        if self._v17_catalog is not None and self._v17_catalog.zip is not None:
            try:
                from legacy_v17_studio import build_player
                return build_player(self, self._v17_catalog)
            except Exception as exc:
                print('[V17 UI] Player Card fallback:',exc)
        return self._legacy_player_card_page()

    def _legacy_player_card_page(self):
        content = QWidget()
        col = QVBoxLayout(content)
        col.setSpacing(14)

        avatars = _profile_asset_files("avatars", self.profile)
        backgrounds = _profile_asset_files("backgrounds", self.profile)
        ai = min(int(self.profile.get("selected_avatar",0)), max(0,len(avatars)-1))
        bi = min(int(self.profile.get("selected_background",0)), max(0,len(backgrounds)-1))

        card = QFrame()
        card.setObjectName("Card")
        _qt_shadow(card, blur=22, y=5, alpha=26)
        row = QHBoxLayout(card)
        row.setContentsMargins(20,18,20,18)
        row.setSpacing(24)

        self.player_visual = AssetBackgroundFrame(backgrounds[bi] if backgrounds else None, darken=22)
        self.player_visual.setFixedSize(250,220)
        vl = QVBoxLayout(self.player_visual)
        vl.setContentsMargins(18,14,18,14)
        vl.addStretch()
        self.player_avatar_label = _pix_label(avatars[ai] if avatars else None,150,150)
        self.player_avatar_label.setStyleSheet("background:transparent;")
        vl.addWidget(self.player_avatar_label, 0, Qt.AlignHCenter)
        level, xp_in, xp_goal = _level_from_xp(self.profile.get("xp",0))
        self.player_level_badge = QLabel(str(level))
        self.player_level_badge.setAlignment(Qt.AlignCenter)
        self.player_level_badge.setFixedSize(42,42)
        self.player_level_badge.setStyleSheet("background:#32A85A;color:white;border:3px solid white;border-radius:21px;font-size:16px;font-weight:900;")
        vl.addWidget(self.player_level_badge, 0, Qt.AlignHCenter)

        # Two optional Gift Machine coach stickers decorate the Player Card.
        # They are positioned as overlays so they never affect the avatar/background layout.
        self.player_sticker_top = QLabel(self.player_visual)
        self.player_sticker_top.setFixedSize(82,96); self.player_sticker_top.setAlignment(Qt.AlignCenter)
        self.player_sticker_top.setStyleSheet("background:transparent;"); self.player_sticker_top.move(164,4); self.player_sticker_top.raise_()
        self.player_sticker_bottom = QLabel(self.player_visual)
        self.player_sticker_bottom.setFixedSize(82,96); self.player_sticker_bottom.setAlignment(Qt.AlignCenter)
        self.player_sticker_bottom.setStyleSheet("background:transparent;"); self.player_sticker_bottom.move(4,120); self.player_sticker_bottom.raise_()
        self._refresh_player_card_stickers()

        row.addWidget(self.player_visual)

        info = QVBoxLayout()
        info.setSpacing(7)
        name_row = QHBoxLayout()
        self.player_name_label = QLabel(self.profile.get("nickname","ItsVexor"))
        self.player_name_label.setStyleSheet("font-size:29px;font-weight:900;color:#17141C;")
        self.player_share_btn = QPushButton("Share Card")
        self.player_share_btn.setObjectName("Secondary")
        self.player_share_btn.setIcon(_draw_nav_icon("results", "#7A36E8", 18))
        self.player_share_btn.setIconSize(QSize(18,18))
        name_row.addWidget(self.player_name_label)
        name_row.addStretch()
        name_row.addWidget(self.player_share_btn)
        info.addLayout(name_row)

        self.player_title_label = QLabel(self.profile.get("title","Legacy Dancer!"))
        self.player_title_label.setStyleSheet("font-size:16px;color:#D92984;font-weight:800;")
        info.addWidget(self.player_title_label)

        xp_row = QHBoxLayout()
        self.player_level_text = QLabel(f"LEVEL {level}")
        self.player_level_text.setStyleSheet("color:#2E9A55;font-weight:800;font-size:12px;")
        self.player_xp_text = QLabel(f"{xp_in} / {xp_goal} XP")
        self.player_xp_text.setStyleSheet("color:#6E6873;font-size:11px;font-weight:700;")
        xp_row.addWidget(self.player_level_text); xp_row.addStretch(); xp_row.addWidget(self.player_xp_text)
        info.addLayout(xp_row)

        self.player_xp_bar = QProgressBar()
        self.player_xp_bar.setObjectName("XPBar")
        self.player_xp_bar.setRange(0,xp_goal); self.player_xp_bar.setValue(xp_in)
        self.player_xp_bar.setTextVisible(False); self.player_xp_bar.setFixedHeight(10)
        info.addWidget(self.player_xp_bar)
        info.addSpacing(9)

        statrow = QHBoxLayout(); statrow.setSpacing(8)
        self.player_stat_labels = {}
        stat_defs = [
            ("sessions","Sessions",str(int(self.profile.get("sessions",0)))),
            ("time","Dance Time",f"{self.profile.get('dance_seconds',0)/3600:.1f}h"),
            ("best","Best Confidence",f"{self.profile.get('best_confidence',0):.0f}%"),
        ]
        for key,label,value in stat_defs:
            sf=QFrame(); sf.setObjectName("StatCard")
            sl=QVBoxLayout(sf); sl.setContentsMargins(10,9,10,9); sl.setSpacing(2)
            v=QLabel(value); v.setAlignment(Qt.AlignCenter); v.setStyleSheet("font-size:19px;font-weight:900;color:#17141C;")
            d=QLabel(label); d.setAlignment(Qt.AlignCenter); d.setStyleSheet("font-size:10px;color:#77717C;")
            sl.addWidget(v); sl.addWidget(d); statrow.addWidget(sf,1)
            self.player_stat_labels[key]=v
        info.addLayout(statrow); info.addStretch()
        row.addLayout(info,1)
        col.addWidget(card)
        self.player_share_target = card
        self.player_share_btn.clicked.connect(self._share_player_card)

        shortcuts = QHBoxLayout(); shortcuts.setSpacing(10)
        for icon_kind, title, desc, page in [
            ("customize","Customize","Edit your avatar, background and title","Customize"),
            ("challenges","Challenges","Complete tasks and earn rewards","Challenges"),
            ("results","Session Results","View your latest tracking results","Results"),
        ]:
            b=QPushButton()
            b.setObjectName("MiniNavCard")
            b.setMinimumHeight(76)
            b.setIcon(_draw_nav_icon(icon_kind, "#7A36E8", 27)); b.setIconSize(QSize(27,27))
            b.setText(f"{title}\n{desc}")
            b.setStyleSheet("text-align:left;padding:10px 14px;font-weight:700;color:#2C2730;")
            b.clicked.connect(lambda checked=False,p=page:self._go(p))
            shortcuts.addWidget(b,1)
        col.addLayout(shortcuts)
        col.addStretch()
        return self._scroll(content)

    def _sticker_reward_path(self, filename):
        filename=str(filename or "")
        if not filename:
            return None
        for path in _gift_unlocked_files(self.profile, "stickers"):
            if os.path.basename(path)==filename:
                return path
        return None

    def _set_player_sticker_pixmap(self, label, filename):
        if label is None:
            return
        path=self._sticker_reward_path(filename)
        if path and os.path.exists(path):
            px=QPixmap(path)
            if not px.isNull():
                label.setPixmap(px.scaled(label.width(),label.height(),Qt.KeepAspectRatio,Qt.SmoothTransformation))
                label.show(); label.raise_(); return
        label.clear(); label.hide()

    def _refresh_player_card_stickers(self):
        self.profile=_load_profile()
        if hasattr(self,"player_sticker_top"):
            self._set_player_sticker_pixmap(self.player_sticker_top,self.profile.get("selected_sticker_top",""))
        if hasattr(self,"player_sticker_bottom"):
            self._set_player_sticker_pixmap(self.player_sticker_bottom,self.profile.get("selected_sticker_bottom",""))

    def _refresh_player_card(self):
        self.profile = _load_profile()
        if self._v17_catalog is not None and self._v17_catalog.zip is not None:
            try:
                page=getattr(self,'_v17_player_page',None)
                if page is not None:
                    page.refresh()
                    return
            except RuntimeError:
                pass
        avatars = _profile_asset_files("avatars", self.profile)
        backgrounds = _profile_asset_files("backgrounds", self.profile)
        ai = min(int(self.profile.get("selected_avatar",0)), max(0,len(avatars)-1))
        bi = min(int(self.profile.get("selected_background",0)), max(0,len(backgrounds)-1))
        if hasattr(self,"player_avatar_label"):
            px = QPixmap(avatars[ai]) if avatars else QPixmap()
            self.player_avatar_label.setPixmap(px.scaled(150,150,Qt.KeepAspectRatio,Qt.SmoothTransformation) if not px.isNull() else QPixmap())
        if hasattr(self,"player_visual"):
            self.player_visual.set_image(backgrounds[bi] if backgrounds else None)
        if hasattr(self,"player_name_label"):
            self.player_name_label.setText(self.profile.get("nickname","ItsVexor"))
            self.player_title_label.setText(self.profile.get("title","Legacy Dancer!"))
        level,xp_in,xp_goal = _level_from_xp(self.profile.get("xp",0))
        if hasattr(self,"player_level_badge"):
            self.player_level_badge.setText(str(level))
            self.player_level_text.setText(f"LEVEL {level}")
            self.player_xp_text.setText(f"{xp_in} / {xp_goal} XP")
            self.player_xp_bar.setRange(0,xp_goal); self.player_xp_bar.setValue(xp_in)
        if hasattr(self,"player_stat_labels"):
            self.player_stat_labels["sessions"].setText(str(int(self.profile.get("sessions",0))))
            self.player_stat_labels["time"].setText(f"{self.profile.get('dance_seconds',0)/3600:.1f}h")
            self.player_stat_labels["best"].setText(f"{self.profile.get('best_confidence',0):.0f}%")
        self._refresh_player_card_stickers()

    def _customize_page(self):
        if self._v17_catalog is not None and self._v17_catalog.zip is not None:
            try:
                from legacy_v17_studio import build_customize
                return build_customize(self, self._v17_catalog)
            except Exception as exc:
                print('[V17 UI] Locker Room fallback:',exc)
        return self._legacy_customize_page()

    def _legacy_customize_page(self):
        content=QWidget(); col=QVBoxLayout(content); col.setSpacing(12)
        nickcard=QFrame(); nickcard.setObjectName("Card")
        nr=QHBoxLayout(nickcard); nr.setContentsMargins(14,12,14,12); nr.setSpacing(10)
        self.nick_edit=QLineEdit(self.profile.get("nickname","ItsVexor")); self.nick_edit.setPlaceholderText("Nickname")
        save=QPushButton("Save Profile"); self.save_profile_button=save; save.setObjectName("Action")
        save.setIcon(_draw_action_icon("save","#FFFFFF",20)); save.setIconSize(QSize(20,20))
        def save_name(explicit=False):
            self.profile["nickname"]=(self.nick_edit.text().strip() or "ItsVexor")[:24]
            _save_profile(self.profile); self._refresh_player_card(); self.status.set_state("Profile Saved!","Player Card updated.")
            if explicit: self._finish_first_launch_guide()
        save.clicked.connect(lambda:save_name(True)); self.nick_edit.editingFinished.connect(lambda:save_name(False))
        nr.addWidget(self.nick_edit,1); nr.addWidget(save); col.addWidget(nickcard)

        h=QLabel("AVATARS"); h.setStyleSheet("font-size:18px;font-weight:900;color:#D92984;"); col.addWidget(h)
        grid=QGridLayout(); grid.setSpacing(12); self.avatar_buttons=[]
        base_avatars=_asset_files("avatars"); avatars=_profile_asset_files("avatars",self.profile); sessions=self.profile.get("sessions",0); secs=self.profile.get("dance_seconds",0)
        for i,path in enumerate(avatars):
            if i < len(base_avatars):
                ok,goal=_unlock_for_index(i,sessions,secs)
            else:
                ok,goal=True,"Gift Machine reward"
            b=QPushButton(); b.setObjectName("AssetTile"); b.setFixedSize(145,145); b.setIcon(_asset_button_icon(path,locked=not ok,size=118)); b.setIconSize(QSize(118,118))
            b.setToolTip(goal if not ok else "Unlocked"); b.setProperty("locked",not ok); b.setProperty("selected",i==int(self.profile.get("selected_avatar",0)))
            b.clicked.connect((lambda checked=False,j=i:self._select_avatar(j)) if ok else (lambda checked=False:self._locked_asset_clicked("avatar")))
            self.avatar_buttons.append(b); grid.addWidget(b,i//5,i%5)
        col.addLayout(grid)

        bgtitle=QLabel("BACKGROUNDS"); bgtitle.setStyleSheet("font-size:18px;font-weight:900;color:#7A36E8;"); col.addWidget(bgtitle)
        bggrid=QGridLayout(); bggrid.setSpacing(10); self.background_buttons=[]; base_backgrounds=_asset_files("backgrounds"); backgrounds=_profile_asset_files("backgrounds",self.profile)
        for i,path in enumerate(backgrounds):
            if i < len(base_backgrounds):
                ok,tip=_background_unlock_state(self.profile,i,path)
            else:
                ok,tip=True,"Gift Machine reward"
            wrap=QWidget(); wrap.setFixedWidth(172); wl=QVBoxLayout(wrap); wl.setContentsMargins(0,0,0,0); wl.setSpacing(3)
            b=QPushButton(); b.setObjectName("AssetTile"); b.setFixedSize(172,96); b.setIcon(_asset_button_icon(path,locked=not ok,size=144)); b.setIconSize(QSize(144,82))
            b.setToolTip(tip); b.setProperty("locked",not ok); b.setProperty("selected",i==int(self.profile.get("selected_background",0)))
            b.clicked.connect((lambda checked=False,j=i:self._select_background(j)) if ok else (lambda checked=False:self._locked_asset_clicked("background")))
            self.background_buttons.append(b); wl.addWidget(b)
            display_name=_background_display_name(path)
            if display_name:
                cap=QLabel(display_name); cap.setAlignment(Qt.AlignCenter); cap.setWordWrap(True); cap.setFixedWidth(172); cap.setStyleSheet("font-size:9px;color:#6E6773;font-weight:700;background:transparent;"); wl.addWidget(cap)
            bggrid.addWidget(wrap,i//5,i%5)
        col.addLayout(bggrid)

        titles=QLabel("TITLES"); titles.setStyleSheet("font-size:18px;font-weight:900;color:#6A34D4;"); col.addWidget(titles)
        tr=QGridLayout(); tr.setSpacing(10); self.title_buttons=[]
        title_rows=list(TITLE_REWARDS)+[(t,"gift",0) for t in self.profile.get("gift_unlocked_titles",[]) if t not in [x[0] for x in TITLE_REWARDS]]
        if self.profile.get("collection_chest_claimed") and COLLECTION_CHEST_TITLE not in [x[0] for x in title_rows]:
            title_rows.append((COLLECTION_CHEST_TITLE,"gift",0))
        for i,(title_text,kind,goal) in enumerate(title_rows):
            if kind == "gift":
                ok,tip=True,"Gift Machine reward"
            else:
                ok,tip=_title_unlock_state(self.profile,i)
            b=QPushButton(title_text); b.setObjectName("TitleTile"); b.setProperty("locked",not ok); b.setProperty("selected",title_text==self.profile.get("title","Legacy Dancer!"))
            if not ok:
                b.setIcon(_draw_lock_icon("#77717C",18)); b.setIconSize(QSize(18,18)); b.setToolTip(tip); b.clicked.connect(lambda checked=False:self._locked_asset_clicked("title"))
            else: b.clicked.connect(lambda checked=False,t=title_text:self._select_title(t))
            self.title_buttons.append((b,title_text)); tr.addWidget(b,i//4,i%4)
        col.addLayout(tr)

        stitle=QLabel("PLAYER CARD STICKERS")
        stitle.setStyleSheet("font-size:18px;font-weight:900;color:#D92984;")
        col.addWidget(stitle)
        shint=QLabel("Choose a Gift Machine coach sticker slot, then pick an unlocked sticker. Top Right and Bottom Left can be different.")
        shint.setObjectName("CardDesc"); shint.setWordWrap(True); col.addWidget(shint)

        slotrow=QHBoxLayout(); slotrow.setSpacing(8)
        self.sticker_slot_top_btn=QPushButton("Top Right")
        self.sticker_slot_bottom_btn=QPushButton("Bottom Left")
        self.sticker_slot_clear_btn=QPushButton("Clear Selected Slot")
        for b in (self.sticker_slot_top_btn,self.sticker_slot_bottom_btn,self.sticker_slot_clear_btn): b.setObjectName("Secondary")
        self._sticker_edit_slot=getattr(self,"_sticker_edit_slot","top")
        self.sticker_slot_top_btn.clicked.connect(lambda:self._set_sticker_edit_slot("top"))
        self.sticker_slot_bottom_btn.clicked.connect(lambda:self._set_sticker_edit_slot("bottom"))
        self.sticker_slot_clear_btn.clicked.connect(self._clear_selected_sticker_slot)
        slotrow.addWidget(self.sticker_slot_top_btn); slotrow.addWidget(self.sticker_slot_bottom_btn); slotrow.addWidget(self.sticker_slot_clear_btn); slotrow.addStretch()
        col.addLayout(slotrow)

        sg=QGridLayout(); sg.setSpacing(10); self.sticker_reward_buttons=[]
        stickers=_gift_unlocked_files(self.profile,"stickers")
        if not stickers:
            empty=QLabel("No Player Card stickers unlocked yet — find them in the Legacy Gift Machine!")
            empty.setObjectName("CardDesc"); empty.setWordWrap(True); sg.addWidget(empty,0,0,1,5)
        else:
            for i,path in enumerate(stickers):
                name=os.path.basename(path)
                b=QPushButton(); b.setObjectName("AssetTile"); b.setFixedSize(124,124)
                b.setIcon(_asset_button_icon(path,locked=False,size=104)); b.setIconSize(QSize(104,104))
                b.setToolTip(os.path.splitext(name)[0].replace("_"," "))
                b.clicked.connect(lambda checked=False,n=name:self._select_player_sticker(n))
                self.sticker_reward_buttons.append((b,name)); sg.addWidget(b,i//6,i%6)
        col.addLayout(sg)
        self._refresh_sticker_customize_selection()
        col.addStretch(); return self._scroll(content)

    def _set_sticker_edit_slot(self, slot):
        self._sticker_edit_slot="bottom" if slot=="bottom" else "top"
        self._refresh_sticker_customize_selection()

    def _refresh_sticker_customize_selection(self):
        slot=getattr(self,"_sticker_edit_slot","top")
        if hasattr(self,"sticker_slot_top_btn"):
            self.sticker_slot_top_btn.setText("Top Right  ✓" if slot=="top" else "Top Right")
            self.sticker_slot_bottom_btn.setText("Bottom Left  ✓" if slot=="bottom" else "Bottom Left")
        key="selected_sticker_bottom" if slot=="bottom" else "selected_sticker_top"
        selected=str(self.profile.get(key,"") or "")
        for b,name in getattr(self,"sticker_reward_buttons",[]):
            self._repolish_selected(b,name==selected)

    def _select_player_sticker(self, filename):
        self.profile=_load_profile()
        unlocked={os.path.basename(p) for p in _gift_unlocked_files(self.profile,"stickers")}
        if filename not in unlocked:
            self.status.set_state("Sticker Locked!","Unlock it in the Legacy Gift Machine first."); return
        slot=getattr(self,"_sticker_edit_slot","top")
        key="selected_sticker_bottom" if slot=="bottom" else "selected_sticker_top"
        self.profile[key]=filename; _save_profile(self.profile); _qt_play_customize_select_sound()
        self._refresh_sticker_customize_selection(); self._refresh_player_card()
        self.status.set_state("Sticker Selected!","Bottom Left updated." if slot=="bottom" else "Top Right updated.")

    def _clear_selected_sticker_slot(self):
        self.profile=_load_profile(); slot=getattr(self,"_sticker_edit_slot","top")
        key="selected_sticker_bottom" if slot=="bottom" else "selected_sticker_top"
        self.profile[key]=""; _save_profile(self.profile)
        self._refresh_sticker_customize_selection(); self._refresh_player_card()
        self.status.set_state("Sticker Cleared!","Player Card updated.")

    def _collection_equip_reward(self, rtype, value):
        self.profile=_load_profile()
        if rtype=="avatar":
            files=_profile_asset_files("avatars",self.profile)
            for i,path in enumerate(files):
                if os.path.basename(path)==str(value):
                    old=int(self.profile.get("selected_avatar",0)); self.profile["selected_avatar"]=i
                    if i!=old: self.profile["avatar_changes"]=int(self.profile.get("avatar_changes",0))+1
                    break
        elif rtype=="background":
            files=_profile_asset_files("backgrounds",self.profile)
            for i,path in enumerate(files):
                if os.path.basename(path)==str(value):
                    old=int(self.profile.get("selected_background",0)); self.profile["selected_background"]=i
                    if i!=old: self.profile["background_changes"]=int(self.profile.get("background_changes",0))+1
                    break
        elif rtype=="title":
            old=str(self.profile.get("title","Legacy Dancer!")); self.profile["title"]=str(value)
            if old!=str(value): self.profile["title_changes"]=int(self.profile.get("title_changes",0))+1
        elif rtype=="sticker":
            filename=str(value)
            if not self.profile.get("selected_sticker_top"):
                self.profile["selected_sticker_top"]=filename
            elif not self.profile.get("selected_sticker_bottom"):
                self.profile["selected_sticker_bottom"]=filename
            else:
                self.profile["selected_sticker_top"]=filename
        _save_profile(self.profile); _qt_play_customize_select_sound(); self._refresh_player_card()
        self.status.set_state("Collection Equipped!","Saved to your Player Card.")

    def _collection_surprise_me(self):
        self.profile=_load_profile()
        before_avatar=int(self.profile.get("selected_avatar",0)); before_bg=int(self.profile.get("selected_background",0)); before_title=str(self.profile.get("title","Legacy Dancer!"))
        base_a=_asset_files("avatars"); all_a=_profile_asset_files("avatars",self.profile)
        a_choices=[]
        for i,path in enumerate(all_a):
            if i>=len(base_a) or _unlock_for_index(i,self.profile.get("sessions",0),self.profile.get("dance_seconds",0))[0]: a_choices.append(i)
        base_b=_asset_files("backgrounds"); all_b=_profile_asset_files("backgrounds",self.profile)
        b_choices=[]
        for i,path in enumerate(all_b):
            if i>=len(base_b) or _background_unlock_state(self.profile,i,path)[0]: b_choices.append(i)
        t_choices=_collection_title_rows(self.profile)
        st=[os.path.basename(p) for p in _gift_unlocked_files(self.profile,"stickers")]
        if a_choices: self.profile["selected_avatar"]=random.choice(a_choices)
        if b_choices: self.profile["selected_background"]=random.choice(b_choices)
        if t_choices: self.profile["title"]=random.choice(t_choices)
        if st:
            picks=random.sample(st,min(2,len(st)))
            self.profile["selected_sticker_top"]=picks[0]
            self.profile["selected_sticker_bottom"]=picks[1] if len(picks)>1 else ""
        if int(self.profile.get("selected_avatar",0))!=before_avatar: self.profile["avatar_changes"]=int(self.profile.get("avatar_changes",0))+1
        if int(self.profile.get("selected_background",0))!=before_bg: self.profile["background_changes"]=int(self.profile.get("background_changes",0))+1
        if str(self.profile.get("title",""))!=before_title: self.profile["title_changes"]=int(self.profile.get("title_changes",0))+1
        _save_profile(self.profile); _qt_play_customize_select_sound(); self._refresh_player_card()
        self.status.set_state("Surprise Me!","A random unlocked Player Card look was equipped.")
        self._collection_refresh_page()

    def _collection_claim_chest(self):
        self.profile=_load_profile(); remaining=len(_gift_remaining_rewards(self.profile))
        if remaining>0:
            self.status.set_state("Chest Locked!",f"Unlock {remaining} more Gift Machine rewards first."); _qt_play_locked_sound(); return
        if self.profile.get("collection_chest_claimed"):
            self.status.set_state("Already Claimed!","Your Collection Chest reward is already yours."); return
        self.profile["collection_chest_claimed"]=True
        self.profile["legacy_coins"]=int(self.profile.get("legacy_coins",0))+COLLECTION_CHEST_COINS
        self.profile["xp"]=int(self.profile.get("xp",0))+COLLECTION_CHEST_XP
        _save_profile(self.profile); _qt_play_gift_reveal_sound()
        self.status.set_state("COLLECTION COMPLETE!",f"+{COLLECTION_CHEST_XP} XP • +{COLLECTION_CHEST_COINS} Coins • New exclusive Title!")
        self._collection_refresh_page()

    def _collection_refresh_page(self):
        if "Collection Book" not in getattr(self,"pages",{}): return
        try:
            names=["Settings","Camera","Tracking","Photo Booth","Player Card","Customize","Challenges","Quiz Time","Gift Machine","Collection Book","Results","About"]
            idx=names.index("Collection Book"); old=self.pages.get("Collection Book")
            new=self._collection_book_page()
            if old is not None:
                self.stack.removeWidget(old); old.deleteLater()
            self.stack.insertWidget(idx,new); self.pages["Collection Book"]=new; self.stack.setCurrentIndex(idx)
        except Exception as e:
            print("[WARN] collection refresh:",e)

    def _collection_book_page(self):
        self.profile=_load_profile(); stats=_gift_collection_stats(self.profile)
        content=QWidget(); col=QVBoxLayout(content); col.setContentsMargins(2,2,8,10); col.setSpacing(10)

        # Compact summary: leave breathing room for the actual collection wall.
        summary=QFrame(); summary.setObjectName("Card")
        sl=QHBoxLayout(summary); sl.setContentsMargins(12,9,12,9); sl.setSpacing(7)
        def stat_box(label,pair,color):
            box=QFrame(); box.setMinimumWidth(98)
            box.setStyleSheet("QFrame{background:rgba(255,255,255,178);border:1px solid #ECE5F0;border-radius:12px;}")
            l=QVBoxLayout(box); l.setContentsMargins(9,6,9,6); l.setSpacing(0)
            a=QLabel(label.upper()); a.setStyleSheet("font-size:8px;font-weight:900;color:#756C7A;background:transparent;border:none;")
            b=QLabel(f"{pair[0]} / {pair[1]}"); b.setStyleSheet(f"font-size:17px;font-weight:950;color:{color};background:transparent;border:none;")
            l.addWidget(a); l.addWidget(b); return box
        sl.addWidget(stat_box("Unlocked",stats["all"],"#F23891"),2)
        sl.addWidget(stat_box("Avatars",stats["avatars"],"#7A36E8"),1)
        sl.addWidget(stat_box("Backgrounds",stats["backgrounds"],"#2598EA"),1)
        sl.addWidget(stat_box("Titles",stats["titles"],"#A04BE9"),1)
        sl.addWidget(stat_box("Stickers",stats["stickers"],"#F0A400"),1)

        surprise_wrap=QFrame(); surprise_wrap.setStyleSheet("QFrame{background:transparent;border:none;}")
        sw=QVBoxLayout(surprise_wrap); sw.setContentsMargins(4,0,0,0); sw.setSpacing(2)
        surprise=QPushButton("✦  Surprise Me")
        surprise.setObjectName("Action"); surprise.setMinimumWidth(154)
        surprise.setToolTip("Randomly equips an unlocked Avatar, Background, Title and Player Card Stickers.")
        surprise.clicked.connect(self._collection_surprise_me)
        explain=QLabel("Random unlocked Player Card look")
        explain.setAlignment(Qt.AlignCenter); explain.setWordWrap(True)
        explain.setStyleSheet("font-size:8px;color:#7D7481;background:transparent;border:none;")
        sw.addWidget(surprise); sw.addWidget(explain)
        sl.addWidget(surprise_wrap)
        col.addWidget(summary)

        main=QHBoxLayout(); main.setSpacing(10)
        left=QFrame(); left.setObjectName("Card"); left.setFixedWidth(174)
        ll=QVBoxLayout(left); ll.setContentsMargins(9,10,9,10); ll.setSpacing(6)
        mtitle=QLabel("GIFT MACHINE"); mtitle.setAlignment(Qt.AlignCenter)
        mtitle.setStyleSheet("font-size:11px;font-weight:950;color:#2B2730;"); ll.addWidget(mtitle)
        machine=_pix_label(_qt_asset(os.path.join("assets","giftmachine","giftmachine.png")),150,205)
        ll.addWidget(machine,0,Qt.AlignHCenter)
        tip=QLabel("Unlock more rewards to complete your Collection Book.")
        tip.setWordWrap(True); tip.setAlignment(Qt.AlignCenter); tip.setObjectName("CardDesc"); ll.addWidget(tip)
        open_gift=QPushButton("Open Gift Machine"); open_gift.setObjectName("Action")
        open_gift.clicked.connect(lambda:self._go("Gift Machine")); ll.addWidget(open_gift)
        main.addWidget(left)

        panel=QFrame(); panel.setObjectName("Card")
        pl=QVBoxLayout(panel); pl.setContentsMargins(10,10,10,10); pl.setSpacing(8)
        tabs=QHBoxLayout(); tabs.setSpacing(5)
        self._collection_filter="all"; tab_buttons={}
        for key,label in (("all","All"),("avatars","Avatars"),("backgrounds","Backgrounds"),("titles","Titles"),("stickers","Stickers")):
            b=QPushButton(label); b.setObjectName("Preset"); b.setProperty("active",key=="all")
            # DEV9 UI polish: give Collection Book tabs enough breathing room.
            tab_widths={"all":52,"avatars":82,"backgrounds":118,"titles":72,"stickers":82}
            b.setMinimumSize(tab_widths.get(key,78),38); tab_buttons[key]=b; tabs.addWidget(b)
        tabs.addStretch(); pl.addLayout(tabs)

        scroll=QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); pl.addWidget(scroll,1)

        def build_body(which):
            self._collection_filter=which
            for k,b in tab_buttons.items():
                b.setProperty("active",k==which); b.style().unpolish(b); b.style().polish(b)
            inner=QWidget(); il=QVBoxLayout(inner); il.setContentsMargins(2,2,2,8); il.setSpacing(11)
            profile=_load_profile()

            def section(kind,title,items,unlocked_set):
                total=len(items); unlocked=sum(1 for v in items if ((v if kind=="titles" else os.path.basename(v)) in unlocked_set))
                head=QHBoxLayout(); head.setSpacing(6)
                lab=QLabel(f"{title.upper()}   {unlocked} / {total}")
                lab.setStyleSheet("font-size:12px;font-weight:950;color:#5E34D8;")
                head.addWidget(lab); head.addStretch()
                if which=="all" and total:
                    view=QPushButton("View all")
                    view.setObjectName("Secondary")
                    # DEV9 UI polish: old 82x30 cap squeezed the label badly.
                    view.setFixedSize(98,34)
                    target={"avatars":"avatars","backgrounds":"backgrounds","titles":"titles","stickers":"stickers"}[kind]
                    view.clicked.connect(lambda checked=False,t=target:build_body(t))
                    head.addWidget(view)
                il.addLayout(head)

                grid=QGridLayout(); grid.setHorizontalSpacing(7); grid.setVerticalSpacing(7)
                if kind in ("avatars","stickers"):
                    cols=6; limit=6 if which=="all" else len(items)
                elif kind=="backgrounds":
                    cols=5; limit=5 if which=="all" else len(items)
                else:
                    cols=4; limit=4 if which=="all" else len(items)
                shown=items[:limit] if which=="all" else items
                for i,v in enumerate(shown):
                    key=v if kind=="titles" else os.path.basename(v); ok=key in unlocked_set
                    if kind=="titles":
                        btn=QPushButton(str(v) if ok else "Locked")
                        btn.setObjectName("TitleTile"); btn.setFixedSize(142,50); btn.setProperty("locked",not ok)
                        btn.setToolTip(str(v) if ok else "Locked Gift Machine Title")
                        if not ok:
                            btn.setIcon(_draw_lock_icon("#8E8892",16)); btn.setEnabled(False)
                        else:
                            btn.clicked.connect(lambda checked=False,t=str(v):self._collection_equip_reward("title",t))
                    else:
                        btn=QPushButton(); btn.setObjectName("AssetTile")
                        if kind=="backgrounds":
                            btn.setFixedSize(116,68); icon_size=QSize(100,54); raw=98
                        else:
                            btn.setFixedSize(82,82); icon_size=QSize(67,67); raw=67
                        btn.setIcon(_asset_button_icon(v,locked=not ok,size=raw)); btn.setIconSize(icon_size)
                        btn.setProperty("locked",not ok)
                        if not ok:
                            btn.setEnabled(False)
                        else:
                            rtype={"avatars":"avatar","backgrounds":"background","stickers":"sticker"}[kind]
                            btn.clicked.connect(lambda checked=False,rt=rtype,val=key:self._collection_equip_reward(rt,val))
                    grid.addWidget(btn,i//cols,i%cols)
                il.addLayout(grid)

            categories=[]
            if which in ("all","avatars"):
                categories.append(("avatars","Avatars",_gift_reward_files("avatars"),set(map(str,profile.get("gift_unlocked_avatars",[])))))
            if which in ("all","stickers"):
                categories.append(("stickers","Stickers",_gift_reward_files("stickers"),set(map(str,profile.get("gift_unlocked_stickers",[])))))
            if which in ("all","backgrounds"):
                categories.append(("backgrounds","Backgrounds",_gift_reward_files("backgrounds"),set(map(str,profile.get("gift_unlocked_backgrounds",[])))))
            if which in ("all","titles"):
                categories.append(("titles","Titles",list(GIFT_TITLES),set(map(str,profile.get("gift_unlocked_titles",[])))))
            for args in categories: section(*args)
            il.addStretch(); scroll.setWidget(inner)

        for key,b in tab_buttons.items():
            b.clicked.connect(lambda checked=False,k=key:build_body(k))
        build_body("all")
        main.addWidget(panel,1); col.addLayout(main,1)

        footer=QFrame(); footer.setObjectName("Card")
        fl=QHBoxLayout(footer); fl.setContentsMargins(12,8,12,8); fl.setSpacing(10)
        progress=QProgressBar(); progress.setRange(0,max(1,stats["all"][1])); progress.setValue(stats["all"][0])
        progress.setFormat(f"{stats['all'][0]} / {stats['all'][1]} Unlocked"); progress.setMinimumHeight(22); fl.addWidget(progress,1)
        chest=QPushButton(); chest.setObjectName("Action")
        remaining=max(0,stats["all"][1]-stats["all"][0])
        if self.profile.get("collection_chest_claimed"):
            chest.setText("Collection Chest Claimed ✓"); chest.setEnabled(False)
        elif remaining==0:
            chest.setText("Claim Surprise Chest ✦"); chest.clicked.connect(self._collection_claim_chest)
        else:
            chest.setText(f"Chest Locked • {remaining} left"); chest.setEnabled(False)
        fl.addWidget(chest); col.addWidget(footer)
        return content

    def _gift_machine_page(self):
        content=QWidget(); col=QVBoxLayout(content); col.setSpacing(12)

        top=QFrame(); top.setObjectName("Card")
        tl=QHBoxLayout(top); tl.setContentsMargins(16,12,16,12); tl.setSpacing(10)
        coin_icon=_pix_label(_qt_asset(os.path.join("assets","giftmachine","legacycoins.png")),42,42)
        coin_icon.setStyleSheet("background:transparent;")
        tl.addWidget(coin_icon)
        coin_copy=QVBoxLayout(); coin_copy.setSpacing(0)
        cap=QLabel("LEGACY COINS"); cap.setStyleSheet("font-size:10px;color:#7A707D;font-weight:900;")
        self.gift_coin_label=QLabel(str(int(self.profile.get("legacy_coins",300))))
        self.gift_coin_label.setStyleSheet("font-size:25px;color:#7A36E8;font-weight:950;")
        coin_copy.addWidget(cap); coin_copy.addWidget(self.gift_coin_label); tl.addLayout(coin_copy)
        tl.addStretch(1)
        cost=QLabel(f"1 GIFT  •  {GIFT_COST} COINS")
        cost.setStyleSheet("background:#FFF0F8;border:1px solid #FFB0D4;border-radius:12px;padding:8px 12px;color:#D92984;font-weight:900;")
        tl.addWidget(cost)
        col.addWidget(top)

        self.gift_stage=GiftMachineStage()
        self.gift_stage.setStyleSheet("border:1px solid #E8DFEB;border-radius:18px;")
        self.gift_stage.phaseChanged.connect(self._gift_phase_changed)
        self.gift_stage.animationFinished.connect(self._gift_animation_finished)
        col.addWidget(self.gift_stage,1)

        controls=QFrame(); controls.setObjectName("Card")
        cl=QHBoxLayout(controls); cl.setContentsMargins(14,11,14,11); cl.setSpacing(10)
        self.gift_status=QLabel("Spend Legacy Coins to unlock exclusive Customize rewards.")
        self.gift_status.setObjectName("CardDesc"); self.gift_status.setWordWrap(True); cl.addWidget(self.gift_status,1)
        self.gift_equip=QPushButton("Equip Now"); self.gift_equip.setObjectName("Secondary"); self.gift_equip.hide(); self.gift_equip.clicked.connect(self._gift_equip_current)
        self.gift_continue=QPushButton("Continue"); self.gift_continue.setObjectName("Secondary"); self.gift_continue.hide(); self.gift_continue.clicked.connect(self._gift_continue)
        self.gift_open=QPushButton(f"Open Gift  •  {GIFT_COST} Coins"); self.gift_open.setObjectName("Action"); self.gift_open.clicked.connect(self._gift_open_clicked)
        cl.addWidget(self.gift_equip); cl.addWidget(self.gift_continue); cl.addWidget(self.gift_open)
        col.addWidget(controls)
        self._gift_refresh_ui()
        return content

    def _gift_refresh_ui(self):
        self.profile=_load_profile()
        if hasattr(self,"gift_coin_label"):
            self.gift_coin_label.setText(str(int(self.profile.get("legacy_coins",300))))
        remaining=len(_gift_remaining_rewards(self.profile))
        if hasattr(self,"gift_stage"):
            self.gift_stage.set_remaining_count(remaining)
        if hasattr(self,"gift_open") and not getattr(self,"_gift_animating",False):
            self.gift_open.setEnabled(remaining>0)
            if remaining<=0:
                self.gift_open.setText("Collection Complete!")
                if hasattr(self,"gift_status"):
                    self.gift_status.setText("You unlocked every Gift Machine reward. ✦")
            else:
                self.gift_open.setText(f"Open Gift  •  {GIFT_COST} Coins")

    def _gift_open_clicked(self):
        if getattr(self,"_gift_animating",False):
            return
        self.profile=_load_profile()
        remaining=_gift_remaining_rewards(self.profile)
        if not remaining:
            _qt_play_locked_sound(); self.gift_status.setText("Collection complete — every Gift Machine reward is already unlocked.")
            return
        coins=int(self.profile.get("legacy_coins",300))
        if coins < GIFT_COST:
            _qt_play_locked_sound(); self.gift_status.setText(f"Not enough Legacy Coins. You need {GIFT_COST-coins} more.")
            self.status.set_state("Not Enough Legacy Coins!",f"Need {GIFT_COST-coins} more Coins.")
            return

        reward=random.choice(remaining)
        self.profile["legacy_coins"]=coins-GIFT_COST
        self.profile=_unlock_gift_reward(self.profile,reward)
        _save_profile(self.profile)
        self._gift_current_reward=reward
        if hasattr(self,"gift_stage"):
            self.gift_stage.set_remaining_count(len(_gift_remaining_rewards(self.profile)))
        self._gift_animating=True
        self.gift_open.setEnabled(False); self.gift_equip.hide(); self.gift_continue.hide()
        self.gift_coin_label.setText(str(int(self.profile.get("legacy_coins",0))))
        self.gift_status.setText("Inserting Legacy Coins...")
        _qt_play_gift_coin_sound()
        self.gift_stage.start_reward(reward,random.choice(["blue","pink","purple","orange"]))

    def _gift_phase_changed(self,phase):
        if phase=="coin_end":
            self.gift_status.setText("Coins inserted — turning the knob...")
            _qt_play_gift_coin_end_sound()
        elif phase=="drop":
            self.gift_status.setText("A capsule dropped!"); _qt_play_gift_drop_sound()
        elif phase=="reveal":
            reward=getattr(self,"_gift_current_reward",{})
            label={"avatar":"New Avatar unlocked!","background":"New Background unlocked!","title":"New Title unlocked!","sticker":"New Player Card Sticker unlocked!"}.get(reward.get("type"),"New reward unlocked!")
            self.gift_status.setText(label); _qt_play_gift_reveal_sound()

    def _gift_animation_finished(self):
        self._gift_animating=False
        self.gift_open.setEnabled(True)
        self.gift_equip.show(); self.gift_continue.show()
        self._gift_refresh_ui()

    def _gift_equip_current(self):
        reward=getattr(self,"_gift_current_reward",None)
        if not reward: return
        self.profile=_load_profile(); rtype=reward.get("type"); value=reward.get("value")
        if rtype=="avatar":
            old=int(self.profile.get("selected_avatar",0))
            files=_profile_asset_files("avatars",self.profile)
            for i,path in enumerate(files):
                if os.path.basename(path)==value:
                    self.profile["selected_avatar"]=i
                    if i!=old: self.profile["avatar_changes"]=int(self.profile.get("avatar_changes",0))+1
                    break
        elif rtype=="background":
            old=int(self.profile.get("selected_background",0))
            files=_profile_asset_files("backgrounds",self.profile)
            for i,path in enumerate(files):
                if os.path.basename(path)==value:
                    self.profile["selected_background"]=i
                    if i!=old: self.profile["background_changes"]=int(self.profile.get("background_changes",0))+1
                    break
        elif rtype=="title":
            old=str(self.profile.get("title","Legacy Dancer!"))
            self.profile["title"]=str(value)
            if str(value)!=old: self.profile["title_changes"]=int(self.profile.get("title_changes",0))+1
        elif rtype=="sticker":
            # Prefer an empty slot; otherwise replace Top Right. Customize can change either slot later.
            if not self.profile.get("selected_sticker_top"):
                self.profile["selected_sticker_top"]=str(value)
            elif not self.profile.get("selected_sticker_bottom"):
                self.profile["selected_sticker_bottom"]=str(value)
            else:
                self.profile["selected_sticker_top"]=str(value)
        _save_profile(self.profile); _qt_play_customize_select_sound()
        self._refresh_player_card(); self.gift_status.setText("Equipped! You can change it anytime in Customize.")
        self.status.set_state("Reward Equipped!","Saved to your Player Card.")

    def _gift_continue(self):
        self._gift_current_reward=None
        self.gift_equip.hide(); self.gift_continue.hide()
        if hasattr(self,"gift_stage"):
            self.gift_stage.reset_idle()
        self.gift_status.setText("Ready for another gift.")
        self._gift_refresh_ui()

    def _repolish_selected(self, widget, selected):
        widget.setProperty("selected", bool(selected))
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        widget.update()

    def _refresh_customize_selection(self):
        selected_avatar = int(self.profile.get("selected_avatar",0))
        for i,b in enumerate(getattr(self,"avatar_buttons",[])):
            self._repolish_selected(b, i == selected_avatar)

        selected_bg = int(self.profile.get("selected_background",0))
        for i,b in enumerate(getattr(self,"background_buttons",[])):
            self._repolish_selected(b, i == selected_bg)

        selected_title = self.profile.get("title","Legacy Dancer!")
        for b,title_text in getattr(self,"title_buttons",[]):
            self._repolish_selected(b, title_text == selected_title)

    def _select_avatar(self,i):
        old=int(self.profile.get("selected_avatar",0))
        self.profile["selected_avatar"]=i
        if int(i)!=old: self.profile["avatar_changes"]=int(self.profile.get("avatar_changes",0))+1
        _save_profile(self.profile); _qt_play_customize_select_sound()
        self._refresh_customize_selection(); self._refresh_player_card(); self.status.set_state("Avatar Selected!","Player Card updated."); self._guide_avatar_selected()

    def _select_background(self,i):
        old=int(self.profile.get("selected_background",0))
        self.profile["selected_background"]=i
        if int(i)!=old: self.profile["background_changes"]=int(self.profile.get("background_changes",0))+1
        _save_profile(self.profile); _qt_play_customize_select_sound()
        self._refresh_customize_selection(); self._refresh_player_card(); self.status.set_state("Background Selected!","Player Card updated.")

    def _select_title(self,t):
        old=str(self.profile.get("title","Legacy Dancer!"))
        self.profile["title"]=t
        if str(t)!=old: self.profile["title_changes"]=int(self.profile.get("title_changes",0))+1
        _save_profile(self.profile); _qt_play_customize_select_sound()
        self._refresh_customize_selection(); self._refresh_player_card(); self.status.set_state("Title Selected!",t)

    def _share_player_card(self):
        target = getattr(self, "player_share_target", None)
        if target is None:
            self.status.set_state("Share Failed","Player Card is not ready yet.")
            return

        self.status.set_state("Preparing Share...","Opening Windows Save As dialog.")
        QApplication.processEvents()

        nickname = _safe_share_name(self.profile.get("nickname","ItsVexor"))
        path = _save_widget_share_dialog(
            self,
            target,
            f"LegacySensor_PlayerCard_{nickname}",
            [getattr(self,"player_share_btn",None)]
        )
        if path is None:
            self.status.set_state("Share Failed","Could not save Player Card image.")
        elif path:
            self.status.set_state("Player Card Saved!", os.path.basename(path))

    def _share_results(self):
        target = getattr(self, "results_share_target", None)
        if target is None:
            self.status.set_state("Share Failed","Session Result is not ready yet.")
            return

        self.status.set_state("Preparing Share...","Opening Windows Save As dialog.")
        QApplication.processEvents()

        nickname = _safe_share_name(self.profile.get("nickname","ItsVexor"))
        path = _save_widget_share_dialog(
            self,
            target,
            f"LegacySensor_Result_{nickname}"
        )
        if path is None:
            self.status.set_state("Share Failed","Could not save Session Result image.")
        elif path:
            self.status.set_state("Result Saved!", os.path.basename(path))

    def _claim_daily_challenge(self, task_id):
        self.profile=_load_profile()
        changed=_ensure_daily_challenges(self.profile)
        task=_daily_task_by_id(task_id)
        if not task:
            return
        claimed=[str(x) for x in self.profile.get("daily_challenges_claimed",[])]
        if task_id in claimed:
            self.status.set_state("Already Claimed!","This Daily Challenge reward was already collected.")
            return
        value=_daily_task_value(self.profile,task)
        if value < float(task.get("goal",0)):
            self.status.set_state("Challenge Incomplete",task.get("desc","Keep dancing!"))
            return
        reward=int(task.get("coins",0))
        self.profile["legacy_coins"]=int(self.profile.get("legacy_coins",300))+reward
        claimed.append(task_id); self.profile["daily_challenges_claimed"]=claimed
        _save_profile(self.profile)
        _qt_play_gift_coin_sound()
        self.status.set_state(f"+{reward} Legacy Coins!",task.get("title","Daily Challenge complete!"))
        # Rebuild the page immediately so the Claim button and balance state update.
        self._go("Challenges")

    def _daily_challenges_section(self):
        self.profile=_load_profile()
        changed=_ensure_daily_challenges(self.profile)
        if changed:
            _save_profile(self.profile)

        wrap=QFrame(); wrap.setObjectName("Card")
        outer=QVBoxLayout(wrap); outer.setContentsMargins(14,12,14,14); outer.setSpacing(9)
        head=QHBoxLayout(); head.setSpacing(9)
        coin=_pix_label(_qt_asset(os.path.join("assets","giftmachine","legacycoins.png")),32,32); coin.setStyleSheet("background:transparent;")
        head.addWidget(coin)
        hcopy=QVBoxLayout(); hcopy.setSpacing(0)
        title=QLabel("DAILY COIN CHALLENGES"); title.setStyleSheet("font-size:16px;font-weight:950;color:#D92984;")
        sub=QLabel("Eight fresh tasks every 24 hours. Easy tasks included — complete them and claim Legacy Coins."); sub.setObjectName("CardDesc")
        hcopy.addWidget(title); hcopy.addWidget(sub); head.addLayout(hcopy,1)
        refresh=QLabel(_daily_refresh_text(self.profile)); refresh.setObjectName("PurpleBadge"); refresh.setAlignment(Qt.AlignCenter); refresh.setMinimumWidth(150)
        head.addWidget(refresh); outer.addLayout(head)

        claimed={str(x) for x in self.profile.get("daily_challenges_claimed",[])}
        for task_id in self.profile.get("daily_challenges_tasks",[]):
            task=_daily_task_by_id(task_id)
            if not task: continue
            value=_daily_task_value(self.profile,task); goal=float(task.get("goal",1)); done=value>=goal; is_claimed=task_id in claimed
            row=QFrame(); row.setObjectName("DailyTaskCard")
            rl=QHBoxLayout(row); rl.setContentsMargins(12,9,10,9); rl.setSpacing(10)
            icon=QLabel(); icon.setFixedSize(26,26); icon.setPixmap(_draw_nav_icon("challenges","#2F9E59" if done else "#7A36E8",23).pixmap(23,23)); rl.addWidget(icon)
            copy=QVBoxLayout(); copy.setSpacing(3)
            tl=QLabel(task.get("title","Daily Challenge")); tl.setObjectName("CardTitle")
            dl=QLabel(task.get("desc","")); dl.setObjectName("CardDesc")
            pb=QProgressBar(); pb.setObjectName("ChallengeBar"); pb.setRange(0,1000); pb.setValue(int(min(1.0,value/max(1.0,goal))*1000)); pb.setTextVisible(False); pb.setFixedHeight(8)
            copy.addWidget(tl); copy.addWidget(dl); copy.addWidget(pb); rl.addLayout(copy,1)
            prog=QLabel(f"{min(value,goal):.0f} / {goal:.0f}"); prog.setObjectName("PurpleBadge"); prog.setAlignment(Qt.AlignCenter); prog.setMinimumWidth(58); rl.addWidget(prog)
            reward=QLabel(f"+{int(task.get('coins',0))} COINS"); reward.setStyleSheet("color:#D99100;font-size:11px;font-weight:950;padding:0 6px;"); reward.setMinimumWidth(78); reward.setAlignment(Qt.AlignCenter); rl.addWidget(reward)
            claim=QPushButton("Claimed" if is_claimed else ("Claim" if done else "In progress")); claim.setObjectName("Action" if done and not is_claimed else "Secondary")
            claim.setFixedWidth(105); claim.setEnabled(done and not is_claimed)
            claim.clicked.connect(lambda checked=False,tid=task_id:self._claim_daily_challenge(tid))
            rl.addWidget(claim)
            outer.addWidget(row)
        return wrap

    def _quiz_page(self):
        from legacy_quiz_time import QuizTimeWidget
        return QuizTimeWidget(self)

    def _challenges_page(self):
        # LEGACY PATCH S / NEON CHALLENGES JOURNEY
        # Visual presentation only. The original tasks and claims remain below
        # as a fallback if an older/local PySide6 installation cannot load it.
        try:
            from legacy_v17_challenge_journey import build_challenge_journey
            return build_challenge_journey(
                self,
                _challenge_definitions(), _challenge_value,
                _asset_files("avatars"), _asset_files("backgrounds"),
                _special_background_rule, TITLE_REWARDS,
                _requirement_value, _requirement_desc,
            )
        except Exception as _legacy_patch_s_error:
            import traceback as _legacy_patch_s_traceback
            print("[Legacy Patch S] UI fallback:", _legacy_patch_s_error)
            _legacy_patch_s_traceback.print_exc()
            # Original Challenges implementation runs unchanged below.

        content=QWidget(); content.setObjectName('LegacyChallengesHub')
        col=QVBoxLayout(content); col.setSpacing(11)
        # Challenges get their own deep-violet Progression design. Existing
        # claim buttons, progress values and persistence remain unchanged.
        try:
            from legacy_v17_ui_refinements import CHALLENGES_STYLE, challenge_progress_panel
            content.setStyleSheet(CHALLENGES_STYLE)
            col.addWidget(challenge_progress_panel(self))
        except Exception as _ls_r_challenges_error:
            print('[Patch R] Challenges ribbon skipped:',_ls_r_challenges_error)
        col.addWidget(self._daily_challenges_section())
        permanent=QLabel("PERMANENT CHALLENGES"); permanent.setStyleSheet("font-size:17px;font-weight:900;color:#F6C4FA;margin-top:10px;"); col.addWidget(permanent)
        avatars=_asset_files("avatars"); backgrounds=_asset_files("backgrounds"); rows=[]
        for ch in _challenge_definitions():
            if ch["reward_index"] >= len(avatars): continue
            rows.append((ch["title"],ch["desc"],_challenge_value(self.profile,ch),ch["goal"],"avatar",avatars[ch["reward_index"]],""))
        for path in backgrounds:
            rule=_special_background_rule(path)
            if rule:
                kind,goal,title=rule; rows.append((title,_requirement_desc(kind,goal),_requirement_value(self.profile,kind),goal,"background",path,""))
        for title_text,kind,goal in TITLE_REWARDS:
            if kind != "free": rows.append((f"Title: {title_text}",_requirement_desc(kind,goal),_requirement_value(self.profile,kind),goal,"title","",title_text))
        for title,desc,val,goal,rtype,rpath,rname in rows:
            f=QFrame(); f.setObjectName("Card"); r=QHBoxLayout(f); r.setContentsMargins(12,8,10,8); r.setSpacing(10)
            iconlab=QLabel(); iconlab.setFixedSize(28,28); iconlab.setPixmap(_draw_nav_icon("challenges","#2F9E59" if val>=goal else "#7A36E8",25).pixmap(25,25)); r.addWidget(iconlab,0,Qt.AlignTop)
            copy=QVBoxLayout(); copy.setSpacing(4); tl=QLabel(title); tl.setObjectName("CardTitle"); dl=QLabel(desc); dl.setObjectName("CardDesc"); copy.addWidget(tl); copy.addWidget(dl)
            pb=QProgressBar(); pb.setObjectName("ChallengeBar"); pb.setRange(0,1000); pb.setValue(int(min(1,val/goal)*1000)); pb.setTextVisible(False); pb.setFixedHeight(9); copy.addWidget(pb); r.addLayout(copy,1)
            rc=QVBoxLayout(); rc.setSpacing(5); prog=QLabel(f"{min(val,goal):.0f} / {goal:.0f}"); prog.setObjectName("PurpleBadge"); prog.setAlignment(Qt.AlignCenter); prog.setMinimumWidth(58); rc.addWidget(prog)
            if rtype == "title":
                badge=QLabel(rname); badge.setFixedSize(112,56); badge.setAlignment(Qt.AlignCenter); badge.setWordWrap(True); badge.setStyleSheet("background:rgba(255,240,248,220);border:1px solid #FF9CCB;border-radius:12px;color:#D92984;font-size:9px;font-weight:900;"); rc.addWidget(badge,0,Qt.AlignHCenter)
            else: rc.addWidget(_rounded_asset_thumb(rpath,56,56),0,Qt.AlignHCenter)
            cap=QLabel("REWARD"); cap.setAlignment(Qt.AlignCenter); cap.setStyleSheet("font-size:9px;color:#89828E;font-weight:800;"); rc.addWidget(cap); r.addLayout(rc); col.addWidget(f)
        col.addStretch(); return self._scroll(content)

    def _results_page(self):
        # LEGACY PATCH O / IMMERSIVE RESULTS (RESULTS ONLY)
        # All selected background/avatar/FX artwork stays strictly in Results.
        if self.profile.get('last_result') and getattr(self, '_v17_catalog', None) is not None:
            try:
                from legacy_v17_results_scene import build_results_page
                content = build_results_page(self, self._v17_catalog, self.profile['last_result'])
                return self._scroll(content)
            except Exception as _results_ui_error:
                print('[UI Patch O] New Results scene fallback:', _results_ui_error)
        content=QWidget(); col=QVBoxLayout(content); col.setSpacing(12)
        res=self.profile.get("last_result")
        if not res:
            empty=QFrame(); empty.setObjectName("Card")
            el=QVBoxLayout(empty); el.setContentsMargins(22,20,22,20)
            icon=QLabel(); icon.setPixmap(_draw_nav_icon("results","#7A36E8",34).pixmap(34,34)); el.addWidget(icon)
            q=QLabel("No session result yet."); q.setStyleSheet("font-size:18px;font-weight:800;")
            s=QLabel("Start Legacy Sensor and finish a tracking session first."); s.setObjectName("CardDesc")
            el.addWidget(q); el.addWidget(s); col.addWidget(empty); col.addStretch()
            return self._scroll(content)

        coaches=_asset_files("coaches"); backgrounds=_asset_files("backgrounds"); stars_assets=_asset_files("stars")
        ci=int(res.get("coach_index",0))%max(1,len(coaches)); rating=int(res.get("stars",1))

        hero=AssetBackgroundFrame(backgrounds[0] if backgrounds else None,darken=68)
        hero.setMinimumHeight(365)
        _qt_shadow(hero, blur=25, y=6, alpha=30)
        row=QHBoxLayout(hero); row.setContentsMargins(24,20,24,20); row.setSpacing(20)

        coach=_pix_label(coaches[ci] if coaches else None,260,325); coach.setStyleSheet("background:transparent;")
        row.addWidget(coach,0,Qt.AlignBottom)

        info=QVBoxLayout(); info.setSpacing(8)
        complete=QLabel("SESSION COMPLETE!"); complete.setStyleSheet("color:white;font-size:17px;font-weight:900;")
        rank=QLabel(res.get("rank","GOOD!")); rank.setStyleSheet("font-size:38px;font-weight:950;color:#FF55AE;")
        info.addWidget(complete); info.addWidget(rank)
        coins_earned=int(res.get("coins_earned",0))
        if coins_earned>0:
            coin_line=QLabel(f"+{coins_earned} LEGACY COINS")
            coin_line.setStyleSheet("color:#FFE36B;font-size:14px;font-weight:950;")
            info.addWidget(coin_line)

        if stars_assets:
            si=min(max(rating-1,0),len(stars_assets)-1)
            st=_pix_label(stars_assets[si],360,92); st.setStyleSheet("background:transparent;"); info.addWidget(st)

        sec=float(res.get("seconds",0)); mm=int(sec//60); ss=int(sec%60)
        statgrid=QGridLayout(); statgrid.setSpacing(7)
        vals=[
            ("Tracking Time",f"{mm:02d}:{ss:02d}"),
            ("Average Confidence",f"{res.get('avg_confidence',0):.0f}%"),
            ("Frames Tracked",f"{res.get('frames',0):,}"),
            ("Tracking Losses",str(res.get('losses',0))),
            ("Best Confidence",f"{res.get('best_confidence',0):.0f}%"),
            ("XP Earned",f"+{int(res.get('xp_earned',0))} XP"),
        ]
        for i,(label,value) in enumerate(vals):
            sf=QFrame()
            sf.setObjectName("ResultStat")
            sf.setStyleSheet("""
                QFrame#ResultStat {
                    background:rgba(255,255,255,168);
                    border:1px solid rgba(255,255,255,205);
                    border-radius:13px;
                }
                QFrame#ResultStat QLabel {
                    background:transparent;
                    border:none;
                    border-radius:0px;
                    padding:0px;
                }
            """)
            sl=QVBoxLayout(sf); sl.setContentsMargins(10,8,10,8); sl.setSpacing(2)
            v=QLabel(value); v.setStyleSheet("color:#231C29;font-size:17px;font-weight:900;")
            d=QLabel(label); d.setStyleSheet("color:#5F5666;font-size:9px;font-weight:700;")
            sl.addWidget(v); sl.addWidget(d); statgrid.addWidget(sf,i//3,i%3)
        info.addLayout(statgrid); info.addStretch(); row.addLayout(info,1)
        col.addWidget(hero)
        self.results_share_target = hero

        quality=QFrame(); quality.setObjectName("Card")
        ql=QHBoxLayout(quality); ql.setContentsMargins(16,12,16,12)
        qicon=QLabel(); qicon.setPixmap(_draw_nav_icon("results","#2F9E59",27).pixmap(27,27)); ql.addWidget(qicon)
        qcopy=QVBoxLayout()
        qt=QLabel("Session Quality"); qt.setObjectName("CardTitle")
        qs=QLabel(res.get("rank","GOOD!")); qs.setStyleSheet("font-size:20px;font-weight:900;color:#2F9E59;")
        qcopy.addWidget(qt); qcopy.addWidget(qs); ql.addLayout(qcopy); ql.addStretch()
        share=QPushButton("Share Result"); share.setObjectName("Action")
        share.setIcon(_draw_nav_icon("results","#FFFFFF",18)); share.setIconSize(QSize(18,18))
        share.clicked.connect(self._share_results)
        ql.addWidget(share)
        done=QPushButton("Done"); done.setObjectName("Secondary"); done.clicked.connect(lambda:self._go("Player Card")); ql.addWidget(done)
        col.addWidget(quality); col.addStretch()
        return self._scroll(content)

    def _bottom_bar(self):
        bar = QHBoxLayout()
        bar.setSpacing(10)
        start = QPushButton("Start Sensor")
        self.start_button=start
        start.setObjectName("Start")
        start.setIcon(_draw_action_icon("play", "#FFFFFF", 22))
        start.setIconSize(QSize(22, 22))
        start.clicked.connect(self._start_sensor)

        self.status = StatusPanel()

        save = QPushButton("Save Settings")
        self.save_settings_button=save
        save.setObjectName("Save")
        save.setIcon(_draw_action_icon("save", "#6B36C9", 22))
        save.setIconSize(QSize(22, 22))
        save.clicked.connect(self._save_only)

        bar.addWidget(start, 2)
        bar.addWidget(self.status, 1)
        bar.addWidget(save, 2)
        return bar

    def _collect(self):
        try:
            data = self.camera_combo.currentData()
            cam = int(data if data is not None else self.cameras[0])
        except Exception:
            cam = self.cameras[0]

        src = _camera_source_for(cam)
        self.cfg["selected_camera"] = cam
        self.cfg["selected_camera_native_index"] = int(src.get("index", cam))
        self.cfg["selected_camera_backend"] = src.get("backend_name", "Automatic")
        try:
            self.cfg["camera_rotation"] = int(self.camera_rotation_combo.currentData())
        except (TypeError, ValueError):
            self.cfg["camera_rotation"] = 0
        try:
            fps=int(self.camera_fps_combo.currentData())
            self.cfg["camera_fps"] = fps if fps in (30,60) else 0
        except Exception:
            self.cfg["camera_fps"] = 0
        try:
            _rw, _rh = self._current_camera_resolution()
            self.cfg["camera_width"], self.cfg["camera_height"] = int(_rw), int(_rh)
        except Exception:
            self.cfg["camera_width"], self.cfg["camera_height"] = 640, 480
        mode = self.mode_combo.currentText()
        self.cfg["high_fps_mode"] = (mode == "High FPS")
        self.cfg["performance_mode"] = (mode == "Performance")
        self.cfg["coach_assist_enabled"] = self.coach_toggle.isChecked()
        self.cfg["motion_menu_control_enabled"] = self.motion_menu_toggle.isChecked()
        self.cfg["face_follow_enabled"] = False
        self.cfg["confetti_background"] = self.confetti_toggle.isChecked()
        self.cfg["motion_smoothing_mode"] = self.smoothing_combo.currentText()
        self.cfg["scoring_stability_enabled"] = self.scoring_toggle.isChecked()
        self.cfg["flexible_calibration_enabled"] = self.flex_toggle.isChecked()
        self.cfg["preview_mode"] = self.preview_combo.currentText()
        try:
            self.cfg["player_count"] = 2 if int(self.player_count_combo.currentData()) == 2 else 1
        except (TypeError, ValueError):
            self.cfg["player_count"] = 1
        self._sync_audio_controls_to_config()
        self.cfg["priority_boost_enabled"] = False
        return cam

    def _save_only(self):
        self._collect()
        save_config(self.cfg)
        save_user_settings(self.cfg)
        self.status.set_state("Settings Saved!", "Your preferences were saved.")

    def _prepare_for_tracking_handoff(self):
        """
        Release launcher-only work before tracking starts.

        This does NOT alter tracking/scoring. It only makes sure the Qt launcher
        is no longer holding a camera, animation timer, Photo Booth stream, or
        menu-music resource while the tracking window is taking over.
        """
        # Camera Test and Photo Booth must never keep the selected camera open.
        self._stop_camera()
        self._stop_photo_booth_camera()

        # Stop guide pulse / UI-only animation work.
        try:
            self._guide_pulse_timer.stop()
        except Exception:
            pass
        try:
            if getattr(self, "_guide_target", None) is not None:
                self._guide_target.setGraphicsEffect(None)
        except Exception:
            pass

        # Stop the decorative equalizer.
        try:
            if hasattr(self.status, "eq"):
                self.status.eq.pause()
        except Exception:
            pass

        # Stop drawer animation if it is still running.
        try:
            if self.pb_drawer_anim is not None:
                self.pb_drawer_anim.stop()
        except Exception:
            pass

        # Stop toast animations/timers from doing work during the handoff.
        try:
            if self._notification_anim is not None:
                self._notification_anim.stop()
        except Exception:
            pass
        try:
            if self._notification_out_anim is not None:
                self._notification_out_anim.stop()
        except Exception:
            pass

        _qt_stop_menu_music()

    def _start_sensor(self):
        if not _profile_is_setup(_load_profile()):
            self._queue_coach_toast(
                "UH-OH!",
                "Customize your Player Card and press Save Profile before starting the Sensor.",
                sound="locked"
            )
            self._guide_set_target(self.nav.get("Customize"))
            return

        # Freeze the selected source first, then release all launcher resources.
        cam = self._collect()
        save_config(self.cfg)
        save_user_settings(self.cfg)
        self._prepare_for_tracking_handoff()

        _qt_play_start_sound()
        self.status.set_state("Sensor Started!", "Opening tracking camera…")
        QApplication.processEvents()

        self.should_start = True
        self.result_camera = cam

        # Shorter handoff; the launcher has already released both camera paths.
        QTimer.singleShot(120, self.close)

    def _go(self, name):
        if name == "WebApp IOS & Android":
            self._show_phone_sensor_overlay()
            return
        if name == "Party Master":
            self._show_party_master_overlay()
            return
        self._stop_camera()
        if name != "Photo Booth":
            self._stop_photo_booth_camera()
        names = ["Settings", "Camera", "Tracking", "Photo Booth", "Player Card", "Customize", "Challenges", "Quiz Time", "Gift Machine", "Collection Book", "Results", "About"]
        # Dynamic collection/progress pages are rebuilt on entry. Gift Machine
        # rewards appear in Customize immediately, and Daily Challenges can reset
        # or update their progress without restarting Legacy Sensor.
        # LEGACY PATCH O / RESULTS PAGE REFRESH (selected cosmetics stay live)
        if name in ("Customize","Challenges","Collection Book","Results"):
            self.profile = _load_profile()
            idx = names.index(name)
            old_page = self.pages.get(name)
            new_page = (self._customize_page() if name == "Customize"
                        else self._challenges_page() if name == "Challenges"
                        else self._collection_book_page() if name == "Collection Book"
                        else self._results_page())
            if old_page is not None:
                self.stack.removeWidget(old_page)
                old_page.deleteLater()
            self.stack.insertWidget(idx, new_page)
            self.pages[name] = new_page
        # LEGACY PATCH T / SCOPED SIX-SCREEN POLISH
        try:
            from legacy_v17_polish import apply_polish
            apply_polish(self)
        except Exception as _patch_t_polish_error:
            print('[Legacy Patch T] Polishing skipped:', _patch_t_polish_error)
        self.stack.setCurrentIndex(names.index(name))
        if name=='Player Card' and self._v17_catalog is not None:
            try:
                self._refresh_player_card()
            except Exception as exc:
                print('[V17 UI] profile refresh:',exc)
        for n, b in self.nav.items():
            active = (n == name)
            b.setProperty("active", active)
            kind = b.property("navKind")
            b.setIcon(_draw_nav_icon(kind, "#FFFFFF" if active else "#DABDEB"))
            b.style().unpolish(b)
            b.style().polish(b)

        titles = {
            "Settings": ("Legacy Sensor by ItsVexor v1.7.0 BETA", "Choose your settings, then press Start Sensor."),
            "Camera": ("Camera Test", "Check framing before starting the sensor."),
            "Tracking": ("Tracking Diagnostics", "Quick checks for stable body tracking and scoring."),
            "Photo Booth": ("PHOTO BOOTH", "Take camera photos, decorate them with Just Dance stickers, and save your creation."),
            "Player Card": ("PLAYER CARD", "Your dancer identity, level and personal style."),
            "Customize": ("LOCKER ROOM", "Explore avatars, backgrounds, frames and your collection."),
            "Challenges": ("CHALLENGES", "Complete permanent and 24-hour Daily Challenges to earn rewards and Legacy Coins."),
            "Quiz Time": ("QUIZ TIME", "Fast Sorting • mouse-only offline mini-game."),
            "Gift Machine": ("LEGACY GIFT MACHINE", "Spend Legacy Coins to unlock exclusive Player Card rewards."),
            "Collection Book": ("COLLECTION BOOK", "Track your unlocked Gift Machine rewards and complete your collection."),
            "Results": ("SESSION RESULTS", "Your latest Legacy Sensor tracking session."),
            "About": ("About Legacy Sensor", "Getting started with Legacy Sensor and Just Dance Legacy."),
        }
        a, b = titles[name]
        # LEGACY PATCH N / DESIGN SYSTEM: shorter, more readable headings.
        try:
            from legacy_v17_design_system import screen_copy
            a, b = screen_copy(name, a, b)
        except Exception:
            pass
        self.header_title.setText(a)
        self.header_sub.setText(b)
        if name == "Tracking":
            self._refresh_tracking()
        elif name == "Photo Booth":
            QTimer.singleShot(100,self._start_photo_booth_camera)
        elif name == "Player Card":
            self._refresh_player_card()
        elif name in ("Customize","Challenges","Gift Machine","Collection Book","Results"):
            self.profile = _load_profile()
        if name == "Customize": QTimer.singleShot(120,self._guide_customize_opened)
        if name == "Gift Machine" and hasattr(self,"gift_stage"):
            self._gift_continue()

    def closeEvent(self, event):
        try:
            from legacy_v17_cursor import stop_cursor
            stop_cursor(self)
        except Exception:
            pass
        try:
            self._record_app_activity()
            self._app_activity_timer.stop()
        except Exception:
            pass
        self._stop_camera()
        self._stop_photo_booth_camera()
        try:
            self._guide_pulse_timer.stop()
        except Exception:
            pass
        try:
            if hasattr(self.status, "eq"):
                self.status.eq.pause()
        except Exception:
            pass
        _qt_stop_menu_music()
        try:
            if getattr(self, "_seasonal", None) is not None:
                self._seasonal.shutdown()
        except Exception:
            pass
        super().closeEvent(event)




# ============================================================
# v1.2.0 STARTUP EXPERIENCE - IN-WINDOW VERSION
# The normal Legacy Sensor window opens immediately.
# Intro/title are drawn as an overlay INSIDE that same window.
# ============================================================

def _startup_asset(filename):
    return _qt_asset(os.path.join("assets", "startup", filename))


class _SkipIntroBadge(QWidget):
    """Dark, framed "ESC  Skip intro" badge shown in the corner while the intro video plays."""

    def __init__(self, host, on_click):
        super().__init__(host, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
        self._on_click = on_click
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setCursor(Qt.PointingHandCursor)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame()
        frame.setObjectName("SkipBadge")
        frame.setStyleSheet(
            "QFrame#SkipBadge{background:rgba(16,16,22,235); border:1px solid rgba(255,255,255,110); border-radius:13px;}"
        )
        outer.addWidget(frame)
        lay = QHBoxLayout(frame)
        lay.setContentsMargins(10, 8, 18, 8)
        lay.setSpacing(11)
        key = QLabel("ESC")
        key.setAlignment(Qt.AlignCenter)
        key.setStyleSheet(
            "color:#FFFFFF; background:rgba(255,255,255,34); border:1px solid rgba(255,255,255,150); "
            "border-radius:7px; padding:3px 10px; font-family:Arial; font-size:13px; font-weight:700;"
        )
        txt = QLabel("Skip intro")
        txt.setStyleSheet("color:#EDEDF3; background:transparent; font-family:Arial; font-size:15px; font-weight:600;")
        lay.addWidget(key)
        lay.addWidget(txt)

    def mousePressEvent(self, event):
        event.accept()
        try:
            self._on_click()
        except Exception:
            pass


class LegacyStartupOverlay(QWidget):
    finished = Signal()

    def __init__(self, host_window):
        super().__init__(host_window)
        self.host_window = host_window
        self.setObjectName("StartupOverlay")
        self.setStyleSheet("QWidget#StartupOverlay{background:black;}")
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_DeleteOnClose, True)

        self._phase = "intro"
        self._finished = False
        self._prompt_anim = None
        self._fade_anim = None

        # Follow resize / maximize / restore of the REAL Legacy Sensor window.
        self.host_window.installEventFilter(self)

        root = QVBoxLayout(self)
        root.setContentsMargins(0,0,0,0)
        root.setSpacing(0)

        self.stack = QStackedWidget()
        root.addWidget(self.stack)

        # ---------------- INTRO PAGE ----------------
        intro_page = QWidget()
        intro_page.setStyleSheet("background:black;")
        intro_lay = QVBoxLayout(intro_page)
        intro_lay.setContentsMargins(0,0,0,0)

        self.video_widget = QVideoWidget()
        self.video_widget.setAspectRatioMode(Qt.KeepAspectRatioByExpanding)
        intro_lay.addWidget(self.video_widget)
        self.stack.addWidget(intro_page)

        self.intro_player = QMediaPlayer(self)
        self.intro_audio = QAudioOutput(self)
        intro_volume = _audio_scale() if _RUNTIME_AUDIO.get("music_enabled", True) else 0.0
        self.intro_audio.setVolume(intro_volume)
        self.intro_player.setAudioOutput(self.intro_audio)
        self.intro_player.setVideoOutput(self.video_widget)
        self.intro_player.mediaStatusChanged.connect(self._intro_status_changed)
        self.intro_player.errorOccurred.connect(lambda *args: QTimer.singleShot(80, self._show_title))

        # ---------------- TITLE PAGE ----------------
        self.title_page = QWidget()
        self.title_page.setStyleSheet("background:white;")
        self.title_page.setFocusPolicy(Qt.StrongFocus)

        self.title_image = QLabel(self.title_page)
        self.title_image.setAlignment(Qt.AlignCenter)
        self.title_image.setScaledContents(False)
        self.title_pix = QPixmap(_startup_asset("TitleScreen.png"))

        self.prompt = QLabel("PRESS ENTER! TO START!", self.title_page)
        self.prompt.setAlignment(Qt.AlignCenter)
        # Force a genuinely transparent background: Qt can otherwise ignore
        # "background:transparent" in a stylesheet and paint a solid label
        # background anyway, which is what showed up as a white box/patch.
        self.prompt.setAutoFillBackground(False)
        self.prompt.setAttribute(Qt.WA_TranslucentBackground, True)
        self.prompt.setStyleSheet(
            "color:#4A4A50; background:transparent; "
            "font-family:Arial; font-size:24px; font-weight:500;"
        )

        self.stack.addWidget(self.title_page)

        self.title_player = QMediaPlayer(self)
        self.title_audio = QAudioOutput(self)
        title_volume = 0.78 * _audio_scale() if _RUNTIME_AUDIO.get("music_enabled", True) else 0.0
        self.title_audio.setVolume(title_volume)
        self.title_player.setAudioOutput(self.title_audio)
        self.title_player.mediaStatusChanged.connect(self._title_music_status)

        # Fade layer inside same application window.
        self.fade = QFrame(self)
        self.fade.setStyleSheet("background:white;")
        self.fade.hide()

        # "ESC  Skip intro" badge: separate frameless window owned by the main window, so it is drawn ABOVE the
        # intro video (QVideoWidget can cover ordinary child widgets).
        self.skip_badge = _SkipIntroBadge(
            host_window, lambda: self._show_title() if self._phase == "intro" else None)

        # Fallback if MP4 codec is unavailable.
        self.watchdog = QTimer(self)
        self.watchdog.setSingleShot(True)
        self.watchdog.timeout.connect(self._show_title)
        self.watchdog.start(35000)

        intro = _startup_asset("videoplayback.mp4")
        if os.path.exists(intro):
            self.intro_player.setSource(QUrl.fromLocalFile(intro))
            self.intro_player.play()
        else:
            QTimer.singleShot(100, self._show_title)

    def _layout_skip_badge(self):
        b = self.skip_badge
        host = self.host_window
        show = (self._phase == "intro" and not self._finished and host is not None
                and host.isVisible() and not host.isMinimized())
        if not show:
            b.hide()
            return
        b.adjustSize()
        origin = host.mapToGlobal(QPoint(0, 0))          # top-left of the host's client area
        b.move(origin.x() + max(0, host.width() - b.width() - 28),
               origin.y() + max(0, host.height() - b.height() - 28))
        if not b.isVisible():
            b.show()
        b.raise_()

    def _sync_to_host(self):
        if self.host_window is None:
            return
        self.setGeometry(self.host_window.rect())
        self.fade.setGeometry(self.rect())
        self.raise_()
        if self._phase == "title":
            self._layout_title()
        self._layout_skip_badge()

    def start(self):
        self._sync_to_host()
        self.show()
        self.raise_()
        self.setFocus()

    def eventFilter(self, watched, event):
        if watched is self.host_window and event.type() in (
            QEvent.Resize,
            QEvent.Show,
            QEvent.WindowStateChange,
            QEvent.Move
        ):
            # Queue one tick later so Qt has already applied the final client geometry.
            QTimer.singleShot(0, self._sync_to_host)
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fade.setGeometry(self.rect())
        if self._phase == "title":
            self._layout_title()
        self._layout_skip_badge()

    def _layout_title(self):
        if self.title_page.width() <= 0 or self.title_page.height() <= 0:
            return

        # Static title image: no left/right movement.
        # Scale once to fill the current application window smoothly.
        w = self.title_page.width()
        h = self.title_page.height()

        if not self.title_pix.isNull():
            scaled = self.title_pix.scaled(
                QSize(w, h),
                Qt.KeepAspectRatioByExpanding,
                Qt.SmoothTransformation
            )
            self.title_image.setPixmap(scaled)
            self.title_image.resize(scaled.size())

        base_x = (self.title_page.width() - self.title_image.width()) // 2
        base_y = (self.title_page.height() - self.title_image.height()) // 2
        self.title_image.move(base_x, base_y)

        # No white bar/patch: the title artwork stays completely untouched.
        # Put the ENTER prompt much lower, close to the bottom edge.
        prompt_w = min(760, int(self.title_page.width() * 0.68))
        prompt_h = 58
        prompt_x = (self.title_page.width() - prompt_w) // 2
        prompt_y = max(0, self.title_page.height() - prompt_h - 24)
        self.prompt.setGeometry(prompt_x, prompt_y, prompt_w, prompt_h)


    def _start_prompt_pulse(self):
        # Only the ENTER prompt animates; the background/title image stays perfectly still.
        from PySide6.QtWidgets import QGraphicsOpacityEffect

        old_effect = self.prompt.graphicsEffect()
        if old_effect is not None:
            self.prompt.setGraphicsEffect(None)

        effect = QGraphicsOpacityEffect(self.prompt)
        self.prompt.setGraphicsEffect(effect)

        if self._prompt_anim is not None:
            self._prompt_anim.stop()

        pulse = QPropertyAnimation(effect, b"opacity", self)
        pulse.setDuration(1850)
        pulse.setStartValue(0.50)
        pulse.setKeyValueAt(0.50, 1.0)
        pulse.setEndValue(0.50)
        pulse.setEasingCurve(QEasingCurve.InOutSine)
        pulse.setLoopCount(-1)
        self._prompt_anim = pulse
        pulse.start()


    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape and self._phase == "intro":
            self._show_title()
            event.accept()
            return
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and self._phase == "title":
            self._enter_app()
            event.accept()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event):
        # On title page, clicking also works like ENTER.
        if self._phase == "title" and event.button() == Qt.LeftButton:
            self._enter_app()
            event.accept()
            return
        super().mousePressEvent(event)

    def _intro_status_changed(self, status):
        if status == QMediaPlayer.EndOfMedia:
            self._show_title()

    def _title_music_status(self, status):
        if (
            self._phase == "title"
            and status == QMediaPlayer.EndOfMedia
            and _RUNTIME_AUDIO.get("music_enabled", True)
            and _audio_scale() > 0.0
        ):
            self.title_player.setPosition(0)
            self.title_player.play()

    def _fade_transition(self, midpoint_callback, finished_callback=None, duration=520):
        self.fade.raise_()
        self.fade.show()

        from PySide6.QtWidgets import QGraphicsOpacityEffect
        effect = QGraphicsOpacityEffect(self.fade)
        self.fade.setGraphicsEffect(effect)

        anim = QPropertyAnimation(effect, b"opacity", self)
        anim.setDuration(duration)
        anim.setStartValue(0.0)
        anim.setKeyValueAt(0.48, 1.0)
        anim.setEndValue(0.0)
        anim.setEasingCurve(QEasingCurve.InOutSine)
        self._fade_anim = anim

        QTimer.singleShot(int(duration * 0.48), midpoint_callback)

        def end():
            self.fade.hide()
            if finished_callback:
                finished_callback()

        anim.finished.connect(end)
        anim.start()

    def _show_title(self):
        if self._phase == "title" or self._finished:
            return

        self._phase = "title"
        self.skip_badge.hide()
        self.watchdog.stop()
        self.intro_player.stop()

        def switch():
            self.stack.setCurrentWidget(self.title_page)
            self._sync_to_host()
            self._layout_title()
            self._start_prompt_pulse()
            self.title_page.setFocus()

            music = _startup_asset("Music jd2019 titlepage.mp3")
            if (
                os.path.exists(music)
                and _RUNTIME_AUDIO.get("music_enabled", True)
                and _audio_scale() > 0.0
            ):
                self.title_player.setSource(QUrl.fromLocalFile(music))
                self.title_player.play()

        self._fade_transition(switch, duration=560)

    def _enter_app(self):
        if self._finished or self._phase != "title":
            return

        self._finished = True
        self.title_player.stop()
        self.intro_player.stop()

        if self._prompt_anim is not None:
            self._prompt_anim.stop()

        # One continuous fade in the SAME application window.
        self.fade.raise_()
        self.fade.show()

        from PySide6.QtWidgets import QGraphicsOpacityEffect
        effect = QGraphicsOpacityEffect(self.fade)
        self.fade.setGraphicsEffect(effect)

        anim = QPropertyAnimation(effect, b"opacity", self)
        anim.setDuration(360)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.InOutSine)
        self._fade_anim = anim

        def reveal_main_ui():
            # Hide/remove only the overlay; the main window never closes/reopens.
            try:
                self.host_window.removeEventFilter(self)
            except Exception:
                pass
            try:
                self.skip_badge.close()
                self.skip_badge.deleteLater()
            except Exception:
                pass
            self.finished.emit()
            self.hide()
            self.deleteLater()

        anim.finished.connect(reveal_main_ui)
        anim.start()


def _attach_v17_welcome_or_intro(win):
    """UI-only account gateway; successful login or offline choice continues to the ORIGINAL intro.

    Never block Back to App relaunches and never interfere with gameplay.
    """
    global _MENU_MUSIC_SUSPENDED
    if os.environ.get("LEGACY_SKIP_INTRO") == "1" or os.environ.get("LEGACY_V17_SKIP_WELCOME") == "1":
        _attach_startup_overlay(win)
        return
    try:
        from legacy_v17_welcome import LegacyWelcomeOverlay
        _MENU_MUSIC_SUSPENDED = True
        _qt_stop_menu_music()
        welcome = LegacyWelcomeOverlay(win, _qt_asset, win.cfg)
        win._startup_overlay = welcome
        win._legacy_welcome_overlay = welcome

        def _resume_intro(account=None):
            info = account if isinstance(account, dict) else None
            win.legacy_account_info = info
            badge = getattr(win, "legacy_account_badge", None)
            if badge is not None:
                name = str(info.get("displayName") or info.get("email") or "LEGACY MEMBER")[:32] if info else "OFFLINE READY"
                badge.setText("✦  " + name)
            try: welcome.close()
            except Exception: pass
            win._legacy_welcome_overlay = None
            _attach_startup_overlay(win)

        welcome.accepted.connect(_resume_intro)
        welcome.start()
    except Exception as e:
        print("[v1.7.0 UI] Welcome screen unavailable, using original intro:", e)
        win._legacy_welcome_overlay = None
        _attach_startup_overlay(win)


def _legacy_w7_check_releases(win):
    try:
        from legacy_updates_w7 import schedule_check
        schedule_check(win)
    except Exception as exc:
        print("[W7 UPDATE CHECK]", exc)


def _attach_startup_overlay(win):
    global _MENU_MUSIC_SUSPENDED
    # v1.6.1: "Back to App" relaunches the program with LEGACY_SKIP_INTRO=1 -> go straight to the normal UI.
    # The variable is consumed here, so the next normal start of the exe shows the intro again.
    if os.environ.pop("LEGACY_SKIP_INTRO", "") == "1":
        win._startup_overlay = None
        _MENU_MUSIC_SUSPENDED = False
        _qt_start_menu_music()
        QTimer.singleShot(450, win._maybe_start_first_launch_guide)
        QTimer.singleShot(2600, lambda: _legacy_w7_check_releases(win))
        return
    _MENU_MUSIC_SUSPENDED = True
    overlay = LegacyStartupOverlay(win)
    win._startup_overlay = overlay

    # Menu music must begin only after ENTER.
    _qt_stop_menu_music()

    def done():
        global _MENU_MUSIC_SUSPENDED
        _MENU_MUSIC_SUSPENDED = False
        win._startup_overlay = None
        _qt_start_menu_music()
        # Fresh users begin Guide only AFTER entering the normal UI.
        QTimer.singleShot(450, win._maybe_start_first_launch_guide)
        QTimer.singleShot(2600, lambda: _legacy_w7_check_releases(win))
    overlay.finished.connect(done)
    overlay.start()

def show_settings_gui(cfg, requested_camera=None):
    cfg = load_saved_user_settings(cfg)
    _set_runtime_audio_config(cfg)

    # Compatibility migration for settings files from older builds.
    # "Status Only" is no longer exposed because this release always keeps
    # a live camera preview available after Start Sensor.
    if cfg.get("preview_mode") not in ("Full", "Low"):
        cfg["preview_mode"] = "Low"
    if requested_camera is None:
        requested_camera = cfg.get("selected_camera", None)

    # Startup used to block here for many seconds probing every camera on every backend.
    # Now: instant list from the last scan + saved selection, real scan in the background.
    cameras = _startup_camera_list(cfg)

    saved_native = cfg.get("selected_camera_native_index", None)
    saved_backend = cfg.get("selected_camera_backend", None)
    if saved_native is not None and saved_backend:
        for source in _CAMERA_SOURCES:
            if int(source.get("index",-1)) == int(saved_native) and source.get("backend_name") == saved_backend:
                requested_camera = source.get("logical", requested_camera)
                break
    if requested_camera is not None and requested_camera not in cameras:
        requested_camera = cameras[0]

    # PACKAGED-BUILD AUDIO FIX:
    # QMediaPlayer/QAudioOutput silently have no working backend in a
    # PyInstaller --onefile build unless Qt's own binary plugins
    # (multimedia/mediaservice/audio) are told where to live at runtime.
    # BUILD_V1_6_0_BETA_EXE_HARDENED.bat bundles those plugin folders under
    # "PySide6/Qt/plugins/..." alongside assets/models/phone_sensor_webapp.
    # Running from source is unaffected: Qt already finds its plugins next
    # to the installed PySide6 package, so this only needs to point Qt at
    # the extracted _MEIPASS copy when running as a frozen executable.
    _meipass = getattr(sys, "_MEIPASS", None)
    if _meipass:
        _qt_plugins = os.path.join(_meipass, "PySide6", "Qt", "plugins")
        if os.path.isdir(_qt_plugins):
            os.environ["QT_PLUGIN_PATH"] = _qt_plugins
            QApplication.addLibraryPath(_qt_plugins)

    if os.name == "nt":
        try:    # own taskbar identity -> taskbar/Alt-Tab show the Legacy Sensor icon, not the generic Python one
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ItsVexor.LegacySensor.1.7.0")
        except Exception as _e_aumid:
            print("[WARN] AppUserModelID:", _e_aumid)
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)

    app.setApplicationName("Legacy Sensor by ItsVexor")
    app.setOrganizationName("ItsVexor")
    try:
        _app_icon = _qt_asset("LegacySensor.ico")
        if os.path.exists(_app_icon):
            app.setWindowIcon(QIcon(_app_icon))     # every window/dialog gets the Legacy Sensor icon
    except Exception as _e_icon:
        print("[WARN] app icon:", _e_icon)

    win = LegacySensorQtWindow(cfg, cameras, requested_camera)
    win.show()
    QTimer.singleShot(80, lambda: _attach_startup_overlay(win))
    QTimer.singleShot(300, lambda: _start_background_camera_scan(win))
    QTimer.singleShot(1500, _preload_mediapipe_async)
    app.exec()

    if not win.should_start:
        return None, cfg, None
    return win.result_camera, cfg, getattr(win, "phone_service", None)

def append_debug(joints):
    if joints is None:
        return
    exists = os.path.exists(DEBUG_PATH)
    with open(DEBUG_PATH, "a", encoding="utf-8") as f:
        if not exists:
            f.write("ts," + ",".join(f"j{i}_{axis}" for i in range(20) for axis in ("x","y","z","c")) + "\n")
        vals = [f"{time.time():.3f}"] + [f"{v:.5f}" for j in joints for v in j]
        f.write(",".join(vals) + "\n")

def _resolve_output_hz(cfg):
    """Skeleton output rate: "auto" = monitor refresh rate (clamped to 30..60 Hz) or a number."""
    val = cfg.get("skeleton_output_hz", "auto")
    try:
        if str(val).strip().lower() != "auto":
            return max(15.0, min(120.0, float(val)))
    except Exception:
        pass
    hz = 60.0
    try:
        if os.name == 'nt':
            dc = ctypes.windll.user32.GetDC(0)
            hz = float(ctypes.windll.gdi32.GetDeviceCaps(dc, 116))   # VREFRESH
            ctypes.windll.user32.ReleaseDC(0, dc)
    except Exception:
        hz = 60.0
    if hz < 30.0:      # 0 / 1 = "hardware default"
        hz = 60.0
    return max(30.0, min(60.0, hz))


class SkeletonPacer:
    """Keeps the skeleton the game reads smooth and at a steady 30 Hz.

    While tracking runs at >= ~25 FPS it is a pure pass-through (identical to the
    old direct writes, zero added latency). If inference falls below that (slow PC,
    2 players, dim camera), a 30 Hz timer thread writes poses linearly interpolated
    between the two newest real results, one interval behind, so the skeleton moves
    fluidly instead of stepping. Real data is never invented ahead of time.
    Tracking loss is always written immediately.
    """
    def __init__(self, writer, multi_writer, enabled=True, rate=30.0):
        self.writer = writer
        self.multi_writer = multi_writer
        self.enabled = bool(enabled)
        self.rate = max(15.0, min(120.0, float(rate)))
        self.period = 1.0 / self.rate
        self.lock = threading.Lock()
        self.frames = deque(maxlen=4)
        self.dt = 1.0 / 30.0
        self.interp = False
        self.running = True
        self.thread = None
        if self.enabled:
            self.thread = threading.Thread(target=self._loop, daemon=True)
            self.thread.start()

    def _write(self, players):
        self.writer.write(players[0])
        if self.multi_writer is not None:
            self.multi_writer.write(players)

    def push(self, players):
        now = time.perf_counter()
        players = list(players)
        lost = all(p is None for p in players)
        with self.lock:
            if self.frames:
                gap = now - self.frames[-1][0]
                if gap < 0.5:
                    self.dt = self.dt * 0.8 + gap * 0.2
            if lost:
                self.frames.clear()
            self.frames.append((now, players))
            # Interpolate whenever real tracking is slower than the output rate
            # (30 Hz output: below ~24 FPS; 60 Hz output: below ~48 FPS).
            if not self.interp and self.dt > self.period * 1.25:
                self.interp = True
            elif self.interp and self.dt < self.period * 1.10:
                self.interp = False
            if (not self.enabled) or (not self.interp) or lost:
                self._write(players)

    @staticmethod
    def _lerp_player(pa, pb, alpha):
        if pa is None or pb is None:
            return pb if alpha >= 0.5 else pa
        out = []
        for ja, jb in zip(pa, pb):
            if abs(jb[0] - ja[0]) > 0.8 or abs(jb[1] - ja[1]) > 0.8 or abs(jb[2] - ja[2]) > 0.8:
                return pb if alpha >= 0.5 else pa      # teleport/identity swap: never sweep
            out.append(tuple(u + (v - u) * alpha for u, v in zip(ja, jb)))
        return out

    def _sample(self, t_out):
        fr = list(self.frames)
        if len(fr) < 2:
            return None
        if t_out <= fr[0][0]:
            return fr[0][1]
        if t_out >= fr[-1][0]:
            return fr[-1][1]
        for i in range(len(fr) - 1):
            ta, pa = fr[i]
            tb, pb = fr[i + 1]
            if ta <= t_out <= tb:
                alpha = (t_out - ta) / max(1e-6, tb - ta)
                return [self._lerp_player(a, b, alpha) for a, b in zip(pa, pb)]
        return fr[-1][1]

    def _loop(self):
        period = self.period
        nxt = time.perf_counter()
        while self.running:
            nxt += period
            delay = nxt - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            elif delay < -0.2:
                nxt = time.perf_counter()
            if not self.running:
                break
            with self.lock:
                if not (self.enabled and self.interp) or len(self.frames) < 2:
                    continue
                t_out = time.perf_counter() - min(0.09, max(self.period, self.dt))
                players = self._sample(t_out)
                if players is not None:
                    try:
                        self._write(players)
                    except Exception:
                        pass

    def stop(self):
        self.running = False
        t = self.thread
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=0.5)


class InferenceWorker:
    """Runs camera-frame preprocessing + MediaPipe inference on its own thread.

    The tracking loop used to do everything one after another in a single
    thread (inference -> masks -> drawing -> imshow), so frame time was the SUM
    of all stages. With the worker, inference of frame N+1 overlaps with the
    post-processing of frame N, so frame time is only the SLOWEST stage.
    MediaPipe, OpenCV and numpy release the GIL, so this really runs in
    parallel. With threaded=False it behaves exactly like the old code.
    Each result keeps the frame it was computed from, so image and skeleton
    always stay in sync.
    """
    def __init__(self, cap, landmarker, cfg, t0, threaded=True):
        self.cap = cap
        self.landmarker = landmarker
        self.cfg = cfg
        self.t0 = t0
        self.threaded = bool(threaded)
        self.cond = threading.Condition()
        self.pack = None
        self.out_seq = 0
        self.error = None
        self.running = True
        self.infer_ms = 0.0
        self._last_cam_seq = -1
        self._last_ts = 0
        self._sync_seq = 0
        self.thread = None

    def __enter__(self):
        if self.threaded:
            self.thread = threading.Thread(target=self._loop, daemon=True)
            self.thread.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.stop()
        return False

    def stop(self):
        self.running = False
        with self.cond:
            self.cond.notify_all()
        t = self.thread
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=1.5)

    def _step(self, timeout=0.05):
        ok, raw, seq = self.cap.read_new(self._last_cam_seq, timeout)
        if not ok:
            return None
        self._last_cam_seq = seq
        cfg = self.cfg

        # V10.4: correct a physically vertical/upside-down camera before
        # inference and before creating the Kinect color/player output.
        camera_rotation = cfg.get("camera_rotation", 0)
        raw = apply_camera_rotation(raw, camera_rotation)
        raw = fit_portrait_sensor_frame(raw, camera_rotation)
        raw = _normalize_camera_frame(raw)      # any webcam size -> Kinect 640x480 (4:3)

        # Inference uses the unmirrored camera frame (unchanged behaviour).
        infer_frame = raw
        # Accuracy fix: the camera is 4:3, the old High FPS size (256x144) was 16:9.
        # Stretching the image distorted body proportions/angles before MediaPipe
        # saw them. Keep the real aspect ratio (same width, correct height).
        keep_aspect = bool(cfg.get("infer_keep_aspect", True))
        fh, fw = raw.shape[:2]
        if cfg.get("high_fps_mode", False):
            pw = int(cfg.get("high_fps_width", 256))
            ph = int(round(pw * fh / float(fw))) if keep_aspect else int(cfg.get("high_fps_height", 144))
            infer_frame = cv2.resize(raw, (pw, ph), interpolation=cv2.INTER_AREA)
        elif cfg.get("performance_mode", False):
            pw = int(cfg.get("performance_width", 320))
            ph = int(round(pw * fh / float(fw))) if keep_aspect else int(cfg.get("performance_height", 240))
            infer_frame = cv2.resize(raw, (pw, ph), interpolation=cv2.INTER_AREA)

        rgb = cv2.cvtColor(infer_frame, cv2.COLOR_BGR2RGB)
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)

        ts = int((time.perf_counter() - self.t0) * 1000)
        if ts <= self._last_ts:
            ts = self._last_ts + 1
        self._last_ts = ts

        t_inf = time.perf_counter()
        result = self.landmarker.detect_for_video(mp_image, ts)
        ms = (time.perf_counter() - t_inf) * 1000.0
        self.infer_ms = ms if self.infer_ms <= 0 else (self.infer_ms * 0.85 + ms * 0.15)
        return raw, result

    def _loop(self):
        boost_current_thread_priority(False)
        while self.running:
            try:
                pack = self._step(0.05)
            except BaseException as e:  # surfaced to the main loop
                with self.cond:
                    self.error = e
                    self.cond.notify_all()
                return
            if pack is None:
                continue
            with self.cond:
                self.pack = pack
                self.out_seq += 1
                self.cond.notify_all()

    def get_new(self, prev_seq, timeout=0.05):
        """-> (ok, raw_frame, result, seq). Only returns a genuinely new result."""
        if not self.threaded:
            pack = self._step(timeout)
            if pack is None:
                return False, None, None, prev_seq
            self._sync_seq += 1
            return True, pack[0], pack[1], self._sync_seq
        with self.cond:
            if self.out_seq == prev_seq and self.running and self.error is None:
                self.cond.wait(timeout=timeout)
            if self.error is not None:
                raise self.error
            if self.pack is None or self.out_seq == prev_seq:
                return False, None, None, prev_seq
            return True, self.pack[0], self.pack[1], self.out_seq


def main():
    global _BACK_TO_APP_REQUESTED
    _BACK_TO_APP_REQUESTED = False

    ap = argparse.ArgumentParser()
    ap.add_argument("--camera", type=int, default=None,
                    help="Camera index. If omitted, scan and ask which camera to use.")
    args = ap.parse_args()

    cfg = load_config()
    save_config(cfg)

    camera_index, cfg, phone_service = show_settings_gui(cfg, args.camera)
    if camera_index is None:
        print("[INFO] Legacy Sensor start cancelled.")
        return 0

    if camera_index == "PHONE":
        print("[PHONE SENSOR] v1.7.0 BETA session starting")
        print("[PHONE SENSOR] Web App:", getattr(phone_service, "phone_service_url", "unknown"))
        print("[PHONE SENSOR] Shared memory:", SHARED_NAME)
        print("[PHONE SENSOR] Waiting for phone pose data. Press ESC to stop or click Back to App!")
        window_name = "Legacy Sensor Phone Sensor v1.7.0 BETA"
        phone_motion = MotionMenuController(cfg.get("motion_menu_control_enabled", False), cfg)
        _phone_win_t0 = time.perf_counter()
        try:
            cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
            cv2.resizeWindow(window_name, 960, 540)
            cv2.waitKey(1)
            _set_cv_window_icon(window_name)
            cv2.setMouseCallback(window_name, _tracking_mouse_callback)
            while True:
                connected=bool(phone_service and (time.perf_counter()-float(getattr(phone_service,"last_seen",0.0))) < 2.5)
                fps=float(getattr(phone_service,"last_fps",0.0) if phone_service else 0.0)
                # Keep the PC monitor visual-only: the actual camera stays on
                # the iPhone.  We draw the latest 20-joint pose received from the
                # phone so the user can immediately verify the stream before
                # launching Just Dance.
                latest = getattr(phone_service, "last_joints", None) if phone_service else None
                try:
                    from party_bot_manager import p1_is_bot as _p1_is_bot
                    _bots_on = _p1_is_bot(phone_service)   # v1.6.1: a bot can never drive hand gestures
                except Exception:
                    _bots_on = False
                if phone_motion.enabled and phone_service is not None and not _bots_on:
                    # Only act on a fresh iPhone pose (never on stale data).
                    _pn = getattr(phone_service, "last_norm", None) if connected else None
                    _pa = phone_motion.update(_pn, getattr(phone_service, "last_world", None))
                    if _pa:
                        print(f"[MOTION MENU] {_pa}")
                # PARTY P1/P2 MONITOR: add-on only; the original single-phone
                # preview and tracking path below stay exactly as before.
                if getattr(phone_service, "party_code", None):
                    from party_sensor_monitor import render_party_monitor
                    frame = render_party_monitor(phone_service, EDGES, cv2, _draw_rounded_rect_cv,
                                                 make_tracking_preview_canvas)
                    cv2.imshow(window_name, frame)
                    key = cv2.waitKey(16) & 0xFF
                    if key in (27, ord('q'), ord('Q'), ord('b'), ord('B')):
                        if key in (ord('b'), ord('B')):
                            _BACK_TO_APP_REQUESTED = True
                        break
                    if _BACK_TO_APP_REQUESTED or _cv_window_closed(window_name, _phone_win_t0):
                        break
                    continue
                frame = make_tracking_preview_canvas(None, 960, 540)
                if latest:
                    pts = []
                    for j in latest[:20]:
                        x = int((float(j[0]) + 1.0) * 0.5 * 560 + 350)
                        y = int((float(j[1]) + 1.0) * 0.5 * 360 + 90)
                        pts.append((x, y, float(j[3])))
                    for a,b in EDGES:
                        if a < len(pts) and b < len(pts) and pts[a][2] > .15 and pts[b][2] > .15:
                            cv2.line(frame, pts[a][:2], pts[b][:2], (92,255,121), 4, cv2.LINE_AA)
                    for x,y,c in pts:
                        if c > .15:
                            cv2.circle(frame, (x,y), 5, (255,255,255), -1, cv2.LINE_AA)

                # Phone Sensor status card. The actual camera remains on the iPhone;
                # this PC window is the live bridge/Kinect monitor.
                _draw_rounded_rect_cv(frame, (350, 92), (920, 330), (255,255,255), radius=18, thickness=-1)
                cv2.putText(frame, "WEBAPP IOS & ANDROID", (385, 140), cv2.FONT_HERSHEY_SIMPLEX, 0.72, (55,45,65), 2, cv2.LINE_AA)
                cv2.putText(frame, "v1.7.0 BETA", (385, 172), cv2.FONT_HERSHEY_SIMPLEX, 0.50, (210,45,130), 2, cv2.LINE_AA)
                status = "PHONE CONNECTED" if connected else "WAITING FOR PHONE..."
                status_color = (70,190,100) if connected else (120,115,125)
                cv2.putText(frame, status, (385, 220), cv2.FONT_HERSHEY_SIMPLEX, 0.70, status_color, 2, cv2.LINE_AA)
                cv2.putText(frame, f"Pose stream: {fps:.1f} FPS", (385, 258), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (90,82,100), 1, cv2.LINE_AA)
                cv2.putText(frame, "Kinect bridge: ACTIVE", (385, 290), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (90,82,100), 1, cv2.LINE_AA)
                cv2.putText(frame, "Phone camera + tracking stay on the phone", (385, 315), cv2.FONT_HERSHEY_SIMPLEX, 0.43, (130,123,137), 1, cv2.LINE_AA)

                if phone_motion.enabled:
                    _draw_rounded_rect_cv(frame, (350, 340), (920, 382), (255,255,255), radius=12, thickness=-1)
                    cv2.putText(frame, phone_motion.debug_text, (370, 368), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (210,45,130), 2, cv2.LINE_AA)
                cv2.imshow(window_name, frame)
                key = cv2.waitKey(16) & 0xFF
                if key in (ord('g'), ord('G')) and phone_motion.enabled:
                    phone_motion.toggle_pause()
                if key in (27, ord('q'), ord('Q'), ord('b'), ord('B')):
                    if key in (ord('b'), ord('B')):
                        _BACK_TO_APP_REQUESTED = True
                    break
                # The Back to App button sets this flag from the mouse callback; this loop
                # never looked at it, so clicking the button did nothing.
                if _BACK_TO_APP_REQUESTED:
                    break
                if _cv_window_closed(window_name, _phone_win_t0):
                    print("[INFO] Phone Sensor window closed - exiting.")
                    break
        finally:
            try:
                if phone_service: phone_service.stop()
            except Exception: pass
            cv2.destroyAllWindows()
        if _BACK_TO_APP_REQUESTED:
            print("[INFO] Back to App requested - reopening settings UI.")
            _relaunch_legacy_sensor()
        return 0

    if not ensure_model():
        _fatal_message("Legacy Sensor", "The MediaPipe model could not be downloaded. "
                       "Connect to the internet once (it is stored permanently afterwards).")
        return 3

    # Freeze the UI choices for this tracking session.
    cfg["face_follow_enabled"] = bool(cfg.get("face_follow_enabled", True))
    cfg["coach_assist_enabled"] = bool(cfg.get("coach_assist_enabled", True))
    cfg["camera_x_reverse_for_coach_selection"] = bool(
        cfg.get("camera_x_reverse_for_coach_selection", True)
    )
    cfg["scoring_stability_enabled"] = bool(cfg.get("scoring_stability_enabled", True))
    cfg["flexible_calibration_enabled"] = bool(cfg.get("flexible_calibration_enabled", True))
    cfg["player_count"] = 2 if int(cfg.get("player_count", 1)) == 2 else 1

    print("[SETTINGS] Camera =", camera_index)
    print("[SETTINGS] Camera Rotation =", int(cfg.get("camera_rotation", 0)), "degrees")
    print("[SETTINGS] Face Follow =", "ON" if cfg["face_follow_enabled"] else "OFF")
    print("[SETTINGS] Coach Assist =", "ON" if cfg["coach_assist_enabled"] else "OFF")
    print("[SETTINGS] Scoring Stability =", "ON" if cfg["scoring_stability_enabled"] else "OFF")
    print("[SETTINGS] Flexible Calibration =", "ON" if cfg["flexible_calibration_enabled"] else "OFF")
    print("[SETTINGS] Players =", cfg["player_count"])
    print("[SETTINGS] Tracking Mode =", (
        "HIGH FPS" if cfg.get("high_fps_mode", False)
        else "PERFORMANCE" if cfg.get("performance_mode", False)
        else "BALANCED"
    ))
    print("[SETTINGS] Motion Smoothing =", cfg.get("motion_smoothing_mode", "Balanced"))
    print("[SETTINGS] Sensor Preview =", cfg.get("preview_mode", "Low"))

    timer_boosted = begin_high_resolution_timer() if cfg.get("high_res_timer", True) else False
    print("[PERF] High-resolution Windows timer =", "ON" if timer_boosted else "OFF")
    print("[INFO] Windows process priority: manual setting recommended (HIGH).")

    two_player_mode = int(cfg.get("player_count", 1)) == 2
    motion_menu = MotionMenuController(cfg.get("motion_menu_control_enabled", False), cfg)
    writer = SharedWriter()
    # COACH-FIX: always open the V2 map, even in 1-Player mode. The V1 map
    # (SharedWriter) keeps working exactly as before for scoring/tracking -
    # this only adds a parallel write so a Kinect10.dll that prefers the V2
    # map (used for coach-slot selection) also sees live data with 1 Player.
    multi_writer = SharedMultiWriter()
    image_writer = SharedImageWriter()
    multi_image_writer = SharedMultiImageWriter() if two_player_mode else None
    build_full_body_mask.scale = max(0.25, min(1.0, float(cfg.get("seg_mask_scale", 0.5))))
    skeleton_output_hz = _resolve_output_hz(cfg)
    skeleton_pacer = SkeletonPacer(writer, multi_writer, bool(cfg.get("skeleton_interpolation", True)), skeleton_output_hz)
    print(f"[PERF] Skeleton output = {skeleton_output_hz:.0f} Hz (interpolation {'ON' if cfg.get('skeleton_interpolation', True) else 'OFF'}; pass-through when tracking is as fast as the output)")
    cap = open_camera(
        camera_index,
        backend_name=cfg.get("selected_camera_backend"),
        native_index=cfg.get("selected_camera_native_index")
    )
    if cap is None or not cap.isOpened():
        print("[ERROR] Nie moge otworzyc kamery.")
        writer.close()
        if multi_writer is not None:
            multi_writer.close()
        image_writer.close()
        if multi_image_writer is not None:
            multi_image_writer.close()
        return 2

    try:
        cv2.namedWindow("Legacy Sensor by ItsVexor v1.7.0 BETA", cv2.WINDOW_NORMAL)
        cv2.resizeWindow("Legacy Sensor by ItsVexor v1.7.0 BETA", 960, 540)
        cv2.setMouseCallback("Legacy Sensor by ItsVexor v1.7.0 BETA", _tracking_mouse_callback)
    except Exception:
        pass

    # Resolution + FPS chosen in Settings. The request is applied AND verified: the camera is
    # read back (and timed for non-default requests); if it cannot do e.g. 60 FPS it falls back
    # to the closest working mode instead of silently running at something else.
    # "Auto" still means 30 FPS (a webcam left on its own default is often 15 FPS).
    req_w, req_h = _camera_resolution_request(cfg)
    requested_camera_fps = _camera_fps_request(cfg) or 30
    try:
        _src = _camera_source_for(camera_index)
        _neg_key = f"{_src.get('backend_name')}:{_src.get('index')}:{req_w}x{req_h}@{requested_camera_fps}"
    except Exception:
        _neg_key = None
    camera_info = negotiate_camera(
        cap, req_w, req_h, requested_camera_fps,
        mjpg=bool(cfg.get("camera_mjpg", True)),
        measure=((req_w, req_h) != (640, 480) or requested_camera_fps >= 50),
        cache_key=_neg_key,
    )
    print("[CAMERA]", camera_info["summary"])

    # Keep capture running independently so inference never queues old frames.
    # NOTE: requested_camera_fps changes capture input only. The existing
    # tracking/scoring pipeline remains intentionally unchanged.
    _cam_rot = int(cfg.get("camera_rotation", 0) or 0) % 360
    cap = LatestFrameCamera(cap, preprocess=(_normalize_camera_frame if _cam_rot in (0, 180) else None))

    BaseOptions = mp.tasks.BaseOptions
    PoseLandmarker = mp.tasks.vision.PoseLandmarker
    PoseLandmarkerOptions = mp.tasks.vision.PoseLandmarkerOptions
    RunningMode = mp.tasks.vision.RunningMode

    options = PoseLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=MODEL_PATH),
        running_mode=RunningMode.VIDEO,
        num_poses=int(cfg.get("player_count", 1)),
        min_pose_detection_confidence=0.45,
        min_pose_presence_confidence=0.45,
        min_tracking_confidence=0.45,
        output_segmentation_masks=(not (
            cfg.get("high_fps_mode", False)
            and cfg.get("high_fps_disable_segmentation", True)
        )),
    )

    calibrator = Calibrator(cfg)

    smoothing_mode = cfg.get("motion_smoothing_mode", "Balanced")
    if smoothing_mode == "Responsive":
        smooth_alpha = 0.72
        smooth_alpha_fast = 0.97
        speed_threshold = 0.14
    elif smoothing_mode == "Smooth":
        smooth_alpha = 0.46
        smooth_alpha_fast = 0.88
        speed_threshold = 0.22
    else:
        smooth_alpha = cfg.get("smooth_alpha", 0.58)
        smooth_alpha_fast = cfg.get("smooth_alpha_fast", 0.93)
        speed_threshold = cfg.get("smooth_speed_threshold", 0.18)

    smoother = Smoother(smooth_alpha, smooth_alpha_fast, speed_threshold)
    smoother.extremity_boost = bool(cfg.get("extremity_responsive", True))
    hand_anchor = HandAnchorFilter(cfg)
    stability = JointStabilityFilter(cfg)
    face_ptz = FaceFollowPTZ(cfg)
    camera_x_tracker = CameraSpaceXTracker(cfg)
    multi_identity = MultiPoseIdentityTracker(max_missing_frames=45)
    multi_states = [
        PlayerTrackingState(
            cfg, smooth_alpha, smooth_alpha_fast, speed_threshold, player_index=i
        )
        for i in range(MAX_PLAYERS)
    ]
    last_debug = 0.0
    body_found_since = None

    print("")
    print("Legacy Sensor by ItsVexor v1.7.0 BETA")
    print("-----------------------")
    print("Kalibracja = AUTOMATYCZNA")
    print("X = przelacz odbicie osi X")
    print("R = reset kalibracji")
    print("Q/ESC = wyjscie")
    print("S = wlacz/wylacz mocniejsze przypisanie do slotow")
    print("F = wlacz/wylacz sledzenie twarzy / auto-framing")
    print("P = PERFORMANCE/BALANCED")
    print("A = wlacz/wylacz COACH ASSIST")
    print("G = pauza/wznowienie gestow Motion Menu")
    print("Ustawienia poczatkowe sa tez dostepne w panelu GUI.")
    print("Motion Smoothing =", cfg.get("motion_smoothing_mode", "Balanced"))
    print("Scoring Stability =", "ON" if cfg.get("scoring_stability_enabled", True) else "OFF")
    print("Players =", 2 if two_player_mode else 1)
    if two_player_mode:
        print("Face Follow = SESSION OFF (keeps both players inside the frame)")
        print("P1/P2 = independent calibration, smoothing and Kinect tracking IDs")
    print("")
    print("STAN: pokaz cale cialo - kalibracja uruchomi sie automatycznie.")

    t0 = time.perf_counter()
    last_ts = 0

    fps_t0 = time.perf_counter()
    tracking_frames = 0
    tracking_fps = 0.0
    output_frames = 0
    output_fps = 0.0
    preview_counter = 0
    session_started = time.time()
    session_frames = 0
    session_tracked = 0
    session_losses = 0
    session_conf_sum = 0.0
    session_best_conf = 0.0
    was_tracked = False
    last_camera_sequence = -1
    post_ms_ema = 0.0
    wait_ms_ema = 0.0
    perf_print_t = time.perf_counter()
    last_preview_t = 0.0
    limit_text = "..."
    track_win_t0 = time.perf_counter()
    slow_prints = 0

    try:
        with PoseLandmarker.create_from_options(options) as landmarker, \
                InferenceWorker(cap, landmarker, cfg, t0,
                                threaded=bool(cfg.get("pipelined_inference", True))) as inference_worker:
            while True:
                # Process each physical camera frame at most once. V10.2 could
                # repeatedly infer the cached frame while waiting for the webcam.
                _t_req = time.perf_counter()
                ok, raw, result, last_camera_sequence = inference_worker.get_new(last_camera_sequence)
                if not ok:
                    # A short timeout only means that the next camera frame has
                    # not arrived yet. Keep the previous Kinect state instead of
                    # reporting a false tracking loss.
                    if not cap.running:
                        skeleton_pacer.push([None, None])
                    continue
                _t_got = time.perf_counter()
                wait_ms_ema = wait_ms_ema * 0.9 + (_t_got - _t_req) * 100.0
                tracking_frames += 1

                player_candidates = [None, None]
                transformed_players = [None, None]

                if two_player_mode:
                    # Each assigned ID runs through its own full copy of the P1
                    # chain: calibration -> smoothing -> stability -> coach X.
                    player_candidates = multi_identity.assign(raw_pose_candidates(result))
                    for player_index, candidate in enumerate(player_candidates):
                        raw_for_player = None if candidate is None else candidate["raw_joints"]
                        norm_for_player = None if candidate is None else candidate["norm"]
                        transformed_players[player_index] = multi_states[player_index].process(
                            raw_for_player, norm_for_player
                        )

                    primary = player_candidates[0]
                    raw_joints = None if primary is None else primary["raw_joints"]
                    norm = None if primary is None else primary["norm"]
                    transformed = transformed_players[0]
                    diagnostic_calibrator = multi_states[0].calibrator
                    diagnostic_body_found_since = multi_states[0].body_found_since
                else:
                    # EXACT V10.6 single-player pipeline.
                    raw_joints, norm = raw_kinect_order(result)
                    transformed = None

                    if raw_joints is not None and not calibrator.valid:
                        if body_found_since is None:
                            body_found_since = time.time()

                        if calibrator.calibrate(raw_joints):
                            body_found_since = None
                            smoother.prev = None
                            stability.reset()
                            print("[OK] AUTO KALIBRACJA GOTOWA")
                            print("     scale =", calibrator.scale,
                                  "x_sign =", calibrator.x_sign,
                                  "y_sign =", calibrator.y_sign)
                        elif cfg.get("flexible_calibration_enabled", True):
                            delay = float(cfg.get("flexible_calibration_delay_sec", 4.0))
                            if time.time() - body_found_since >= delay:
                                if calibrator.calibrate_flexible(raw_joints):
                                    body_found_since = None
                                    smoother.prev = None
                                    stability.reset()
                                    print("[OK] FLEXIBLE AUTO KALIBRACJA GOTOWA")
                                    print("     scale =", calibrator.scale,
                                          "x_sign =", calibrator.x_sign,
                                          "y_sign =", calibrator.y_sign)
                    elif raw_joints is None and not calibrator.valid:
                        body_found_since = None

                    if raw_joints is not None and calibrator.valid:
                        raw_joints = hand_anchor.apply(raw_joints)
                        transformed = calibrator.transform(raw_joints)
                        transformed = smoother.apply(transformed)
                        transformed = stability.apply(transformed)
                        transformed = apply_camera_space_translation(
                            transformed, norm, camera_x_tracker, cfg
                        )
                        transformed = apply_slot_snap(transformed, cfg)

                    player_candidates[0] = {
                        "pose_index": 0,
                        "raw_joints": raw_joints,
                        "norm": norm,
                    } if raw_joints is not None and norm is not None else None
                    transformed_players[0] = transformed
                    diagnostic_calibrator = calibrator
                    diagnostic_body_found_since = body_found_since

                # v1.6.0: optional experimental menu control uses only P1.
                # It is disabled by default and never changes Kinect/scoring data.
                if motion_menu.enabled:
                    _mm_world = None
                    try:
                        if result.pose_world_landmarks:
                            _mm_pi = int(player_candidates[0]["pose_index"]) if player_candidates[0] else 0
                            _mm_world = result.pose_world_landmarks[_mm_pi]
                    except Exception:
                        _mm_world = None
                    action = motion_menu.update(norm, _mm_world, raw.shape[0] / float(raw.shape[1]))
                    if action:
                        print(f"[MOTION MENU] {action}")

                # Keep the original bridge alive for V10.6 compatibility and
                # publish both stable IDs through the new V2 bridge. In
                # 1-Player mode transformed_players[1] stays None, which
                # SharedMultiWriter already writes as an empty/untracked body.
                skeleton_pacer.push(transformed_players)
                session_frames += 1
                now_tracked = transformed is not None
                if now_tracked:
                    session_tracked += 1
                    if norm is not None:
                        vis = [float(getattr(lm, "visibility", 1.0)) for lm in norm]
                        conf = (sum(vis) / max(1, len(vis))) * 100.0
                    else:
                        conf = 100.0
                    session_conf_sum += conf
                    session_best_conf = max(session_best_conf, conf)
                if was_tracked and not now_tracked:
                    session_losses += 1
                was_tracked = now_tracked

                # Kinect v1 color/player preview is mirrored like a user-facing camera.
                kinect_view = cv2.flip(raw, 1)
                if kinect_view.shape[1] != IMAGE_W or kinect_view.shape[0] != IMAGE_H:
                    kinect_view = cv2.resize(kinect_view, (IMAGE_W, IMAGE_H), interpolation=cv2.INTER_LINEAR)

                # Build one mirrored silhouette for each stable P1/P2 identity.
                mirrored_norms = [None, None]
                player_masks640 = [
                    np.zeros((IMAGE_H, IMAGE_W), dtype=np.uint8)
                    for _ in range(MAX_PLAYERS)
                ]
                for player_index, candidate in enumerate(player_candidates):
                    if candidate is None:
                        continue
                    mirrored_norms[player_index] = mirror_pose_landmarks(candidate["norm"])
                    if cfg.get("high_fps_mode", False) and cfg.get("high_fps_disable_segmentation", True):
                        player_masks640[player_index] = build_player_mask(
                            mirrored_norms[player_index], IMAGE_W, IMAGE_H,
                            fast=bool(cfg.get("high_fps_fast_masks", True))
                        )
                    else:
                        player_masks640[player_index] = build_full_body_mask(
                            result,
                            mirrored_norms[player_index],
                            IMAGE_W,
                            IMAGE_H,
                            pose_index=candidate["pose_index"],
                        )
                        if getattr(result, "segmentation_masks", None):
                            player_masks640[player_index] = cv2.flip(
                                player_masks640[player_index], 1
                            )

                mirrored_norm_for_mask = mirrored_norms[0]
                player_index_mask640 = np.zeros((IMAGE_H, IMAGE_W), dtype=np.uint8)
                for player_index in range(MAX_PLAYERS):
                    if transformed_players[player_index] is None:
                        continue
                    free_pixels = player_index_mask640 == 0
                    player_pixels = player_masks640[player_index] >= 64
                    player_index_mask640[player_pixels & free_pixels] = player_index + 1

                mask640 = (player_index_mask640 > 0).astype(np.uint8) * 255

                # V10.5 preview-only skeleton. Draw it on a separate copy BEFORE
                # Face Follow, then apply the identical crop so bones stay aligned.
                # LOW still renders only every second loop, preserving V10.3 speed.
                preview_mode_for_frame = cfg.get("preview_mode", "Low")
                _now_pv = time.perf_counter()
                _pv_hz = max(4.0, float(cfg.get("preview_max_fps", 20)))
                if post_ms_ema > 22.0:   # falling behind 30 FPS: shed preview load first
                    _pv_hz = min(_pv_hz, 8.0)
                preview_due = (_now_pv - last_preview_t) >= (1.0 / _pv_hz) - 0.002
                if preview_due:
                    last_preview_t = _now_pv
                should_draw_preview_pose = (
                    any(item is not None for item in mirrored_norms)
                    and preview_due
                    and preview_mode_for_frame in ("Full", "Low")
                )
                preview_pose_view = None
                if should_draw_preview_pose:
                    preview_pose_view = kinect_view.copy()
                    if two_player_mode:
                        draw_pose(
                            preview_pose_view, mirrored_norms[0],
                            line_color=(70, 235, 90), point_color=(0, 255, 255), label="P1"
                        )
                        draw_pose(
                            preview_pose_view, mirrored_norms[1],
                            line_color=(220, 95, 255), point_color=(255, 220, 80), label="P2"
                        )
                    else:
                        draw_pose(preview_pose_view, mirrored_norm_for_mask)

                # Software face-follow / auto-framing for the image sent to Legacy.
                # IMPORTANT: OFF means fully OFF. Do not update/crop with stale PTZ state.
                if cfg.get("face_follow_enabled", True) and not two_player_mode:
                    face_ptz.update_from_norm(mirrored_norm_for_mask)
                    if preview_pose_view is not None:
                        preview_pose_view, _ = face_ptz.apply(preview_pose_view, None)
                    kinect_view, player_index_mask640 = face_ptz.apply(
                        kinect_view, player_index_mask640
                    )
                    mask640 = (player_index_mask640 > 0).astype(np.uint8) * 255
                else:
                    if face_ptz.valid:
                        face_ptz.reset()

                mask320 = cv2.resize(mask640, (MASK_W, MASK_H), interpolation=cv2.INTER_NEAREST)
                player_index_mask320 = cv2.resize(
                    player_index_mask640, (MASK_W, MASK_H), interpolation=cv2.INTER_NEAREST
                )
                bgra = cv2.cvtColor(kinect_view, cv2.COLOR_BGR2BGRA)
                tracked_mask = sum(
                    (1 << i) for i, joints in enumerate(transformed_players)
                    if joints is not None
                )
                image_writer.write(bgra, mask320, bool(tracked_mask))
                if multi_image_writer is not None:
                    multi_image_writer.write(bgra, player_index_mask320, tracked_mask)
                output_frames += 1

                now_fps = time.perf_counter()
                fps_elapsed = now_fps - fps_t0
                if fps_elapsed >= 1.0:
                    tracking_fps = tracking_frames / fps_elapsed
                    output_fps = output_frames / fps_elapsed
                    tracking_frames = 0
                    output_frames = 0
                    fps_t0 = now_fps

                # Local preview is optional and should never be the bottleneck.
                preview_mode = cfg.get("preview_mode", "Low")
                preview_counter += 1
                camera_fps = cap.get_fps()
                if two_player_mode:
                    detected_count = sum(item is not None for item in player_candidates)
                    tracked_count = sum(item is not None for item in transformed_players)
                    player_labels = []
                    for player_index in range(MAX_PLAYERS):
                        if transformed_players[player_index] is not None:
                            state_text = "READY"
                        elif player_candidates[player_index] is not None:
                            state_text = "CALIBRATING"
                        else:
                            state_text = "NOT FOUND"
                        player_labels.append(f"P{player_index + 1} {state_text}")
                    status = " | ".join(player_labels)
                    if tracked_count == 2:
                        status_hint = "2/2 skeletons sent to Legacy."
                        color = (60, 230, 90)
                    elif tracked_count == 1:
                        status_hint = "1/2 tracked. Keep both full bodies visible."
                        color = (0, 210, 255)
                    elif detected_count:
                        status_hint = "Hold still while both players calibrate."
                        color = (0, 210, 255)
                    else:
                        status_hint = "Two players: step into view and show full bodies."
                        color = (0, 90, 255)
                else:
                    status, status_hint, color = get_tracking_diagnostic(
                        raw_joints, norm, transformed, diagnostic_calibrator,
                        diagnostic_body_found_since, tracking_fps, cfg
                    )

                if preview_mode == "Status Only":
                    # Tiny status window: no camera copy, contours, or skeleton drawing.
                    preview = np.zeros((185, 560, 3), dtype=np.uint8)
                    cv2.putText(preview, "Legacy Sensor: " + status, (12,34),
                                cv2.FONT_HERSHEY_SIMPLEX, .65, color, 2, cv2.LINE_AA)
                    cv2.putText(preview,
                                f"Camera {camera_fps:.1f} FPS | Tracking {tracking_fps:.1f} FPS | Output {output_fps:.1f} FPS | Target {int(cfg.get("target_tracking_fps",30))}",
                                (12,72), cv2.FONT_HERSHEY_SIMPLEX, .50, (255,255,255), 1, cv2.LINE_AA)
                    mode_label = "HIGH FPS" if cfg.get("high_fps_mode", False) else ("PERFORMANCE" if cfg.get("performance_mode", False) else "BALANCED")
                    boost_label = "ON" if cfg.get("priority_boost_enabled", True) else "OFF"
                    cv2.putText(preview, f"Mode {mode_label} | Priority Boost {boost_label}", (12,102),
                                cv2.FONT_HERSHEY_SIMPLEX, .46, (220,220,220), 1, cv2.LINE_AA)
                    cv2.putText(preview, status_hint, (12,126),
                                cv2.FONT_HERSHEY_SIMPLEX, .42, color, 1, cv2.LINE_AA)
                    cv2.putText(preview, "Status Only preview - Q/ESC to quit", (12,154),
                                cv2.FONT_HERSHEY_SIMPLEX, .48, (220,220,220), 1, cv2.LINE_AA)
                    cv2.imshow("Legacy Sensor by ItsVexor v1.7.0 BETA", preview)

                elif preview_mode == "Low":
                    # Draw the expensive visual preview only every second loop,
                    # at half resolution. Kinect output above remains full-size.
                    if preview_due:
                        preview_source = preview_pose_view if preview_pose_view is not None else kinect_view
                        preview = cv2.resize(preview_source, (320, 240), interpolation=cv2.INTER_AREA)
                        if two_player_mode:
                            small_labels = cv2.resize(
                                player_index_mask640, (320, 240), interpolation=cv2.INTER_NEAREST
                            )
                            for player_id, contour_color in ((1, (70,235,90)), (2, (220,95,255))):
                                one_mask = (small_labels == player_id).astype(np.uint8) * 255
                                contours, _ = cv2.findContours(
                                    one_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
                                )
                                if contours:
                                    cv2.drawContours(preview, contours, -1, contour_color, 1)
                        else:
                            small_mask = cv2.resize(mask640, (320, 240), interpolation=cv2.INTER_NEAREST)
                            contours, _ = cv2.findContours(small_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                            if contours:
                                cv2.drawContours(preview, contours, -1, (0,255,255), 1)

                        cv2.putText(preview, status, (8,20),
                                    cv2.FONT_HERSHEY_SIMPLEX, .42, color, 1, cv2.LINE_AA)
                        cv2.putText(preview,
                                    f"Cam {camera_fps:.0f} | Track {tracking_fps:.0f} | Out {output_fps:.0f} FPS | Target {int(cfg.get("target_tracking_fps",30))}",
                                    (8,39), cv2.FONT_HERSHEY_SIMPLEX, .36, (255,255,255), 1, cv2.LINE_AA)
                        cv2.putText(preview, status_hint, (8,57),
                                    cv2.FONT_HERSHEY_SIMPLEX, .31, color, 1, cv2.LINE_AA)
                        cv2.putText(preview,
                                    f"Inf {inference_worker.infer_ms:.0f}ms | Post {post_ms_ema:.0f}ms | {limit_text}"
                                    + (f" | {motion_menu.debug_text}" if motion_menu.enabled else ""),
                                    (8,75), cv2.FONT_HERSHEY_SIMPLEX, .31, (200,200,200), 1, cv2.LINE_AA)

                        win_w, win_h = _get_tracking_window_canvas_size()
                        display = make_tracking_preview_canvas(
                            preview, canvas_w=win_w, canvas_h=win_h,
                            camera_w=280, camera_h=210
                        )
                        cv2.imshow("Legacy Sensor by ItsVexor v1.7.0 BETA", display)

                elif preview_due:
                    # FULL = old visual behavior, plus diagnostics.
                    preview = (preview_pose_view.copy()
                               if preview_pose_view is not None else kinect_view.copy())

                    if two_player_mode:
                        for player_id, contour_color in ((1, (70,235,90)), (2, (220,95,255))):
                            one_mask = (player_index_mask640 == player_id).astype(np.uint8) * 255
                            contours, _ = cv2.findContours(
                                one_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
                            )
                            if contours:
                                cv2.drawContours(preview, contours, -1, contour_color, 2)
                    else:
                        contours, _ = cv2.findContours(mask640, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                        if contours:
                            cv2.drawContours(preview, contours, -1, (0,255,255), 2)

                    cv2.putText(preview, "Legacy Sensor: " + status, (12,30),
                                cv2.FONT_HERSHEY_SIMPLEX, .68, color, 2, cv2.LINE_AA)

                    cv2.putText(preview, status_hint, (12,56),
                                cv2.FONT_HERSHEY_SIMPLEX, .46, color, 1, cv2.LINE_AA)

                    ff = "OFF (2P)" if two_player_mode else (
                        "ON" if cfg.get("face_follow_enabled", True) else "OFF"
                    )
                    if cfg.get("high_fps_mode", False):
                        perf_name = "HIGH FPS"
                    else:
                        perf_name = "PERFORMANCE" if cfg.get("performance_mode", False) else "BALANCED"
                    coach_name = "ON" if cfg.get("coach_assist_enabled", True) else "OFF"
                    cv2.putText(preview, f"Mode {perf_name} | Players {2 if two_player_mode else 1} | FaceFollow {ff}", (12,82),
                                cv2.FONT_HERSHEY_SIMPLEX, .48, (255,255,255), 1, cv2.LINE_AA)
                    cv2.putText(preview,
                                f"Camera {camera_fps:.1f} | Tracking {tracking_fps:.1f} | Output {output_fps:.1f} FPS",
                                (12,106), cv2.FONT_HERSHEY_SIMPLEX, .48, (255,255,255), 1, cv2.LINE_AA)
                    cv2.putText(preview,
                                f"Inference {inference_worker.infer_ms:.0f} ms | Post {post_ms_ema:.0f} ms | {limit_text}"
                                + (f" | {motion_menu.debug_text}" if motion_menu.enabled else ""),
                                (12,154), cv2.FONT_HERSHEY_SIMPLEX, .48, (200,200,200), 1, cv2.LINE_AA)

                    if two_player_mode:
                        hip_parts = []
                        for i, player_joints in enumerate(transformed_players):
                            if player_joints is not None:
                                hip_parts.append(f"P{i + 1} HipX {player_joints[0][0]:+.2f}")
                        if hip_parts:
                            cv2.putText(preview, " | ".join(hip_parts), (12,130),
                                        cv2.FONT_HERSHEY_SIMPLEX, .45, (255,255,255), 1, cv2.LINE_AA)
                    elif transformed is not None:
                        hip = transformed[0]
                        cv2.putText(preview, f"HipX {hip[0]:+.2f}", (12,130),
                                    cv2.FONT_HERSHEY_SIMPLEX, .45, (255,255,255), 1, cv2.LINE_AA)

                    win_w, win_h = _get_tracking_window_canvas_size()
                    display = make_tracking_preview_canvas(
                        preview, canvas_w=win_w, canvas_h=win_h,
                        camera_w=280, camera_h=210
                    )
                    cv2.imshow("Legacy Sensor by ItsVexor v1.7.0 BETA", display)

                k = cv2.waitKey(1) & 0xff
                _t_end = time.perf_counter()
                post_ms_ema = post_ms_ema * 0.9 + (_t_end - _t_got) * 100.0
                # Which stage limits the frame rate? (shown in the preview + console)
                _cam_fps = cap.get_fps()
                if _cam_fps and _cam_fps < 24.0:
                    limit_text = "LIMIT: CAMERA %.0f FPS" % _cam_fps
                elif tracking_fps and tracking_fps < 26.0:
                    limit_text = "LIMIT: INFERENCE" if inference_worker.infer_ms >= post_ms_ema else "LIMIT: POST"
                else:
                    limit_text = "OK"
                if _t_end - perf_print_t >= 5.0:
                    perf_print_t = _t_end
                    if limit_text.startswith("LIMIT: CAMERA"):
                        print("[DIAG] Kamera dostarcza tylko %.0f FPS - to ogranicza wszystko. Najczesciej: za slabe swiatlo "
                              "(kamera sama schodzi do 15 FPS), wlaczone w sterowniku kamery automatyczne obnizanie FPS (Low light / Auto FPS), "
                              "port USB 2.0 albo kamera w trybie YUY2. Dodaj swiatla i wylacz Low light / Auto FPS w aplikacji kamery." % _cam_fps)
                    elif limit_text.startswith("LIMIT"):
                        slow_prints += 1
                        _seg_on = not (cfg.get("high_fps_mode", False) and cfg.get("high_fps_disable_segmentation", True))
                        if slow_prints >= 2 and _seg_on and not cfg.get("high_fps_mode", False):
                            print("[DIAG] Tryb Balanced/Performance liczy segmentacje sylwetki w MediaPipe co klatke - to najciezszy "
                                  "element. Dla stalych 30 FPS wybierz w ustawieniach tryb High FPS (siatka sylwetki liczona szybko z szkieletu).")
                    else:
                        slow_prints = 0
                    print(f"[PERF] cam {cap.get_fps():.0f} | track {tracking_fps:.0f} | out {output_fps:.0f} FPS"
                          f" | inference {inference_worker.infer_ms:.1f} ms | post {post_ms_ema:.1f} ms"
                          f" | wait {wait_ms_ema:.1f} ms | pipelined={inference_worker.threaded}"
                          f" | camera={camera_info.get('short', '?')}")

                if _BACK_TO_APP_REQUESTED:
                    break

                # Closing the window with its X must END the app. Without this check the next
                # cv2.imshow() re-created the window ("closes and opens again").
                if _cv_window_closed("Legacy Sensor by ItsVexor v1.7.0 BETA", track_win_t0):
                    print("[INFO] Window closed - exiting.")
                    break

                if k in (27, ord('q'), ord('Q')):
                    break
                elif k in (ord('c'), ord('C')):
                    if two_player_mode:
                        calibrated = 0
                        for i, candidate in enumerate(player_candidates):
                            if candidate is not None and multi_states[i].calibrator.calibrate(candidate["raw_joints"]):
                                multi_states[i].reset_filters(reset_calibration=False)
                                calibrated += 1
                                print(f"[OK] P{i + 1} KALIBRACJA GOTOWA")
                        if not calibrated:
                            print("[WARN] Nie moge skalibrowac P1/P2. Pokazcie cale ciala.")
                    elif raw_joints is not None and calibrator.calibrate(raw_joints):
                        smoother.prev = None
                        stability.reset()
                        face_ptz.reset()
                        camera_x_tracker.reset()
                        print("[OK] KALIBRACJA GOTOWA")
                        print("     scale =", calibrator.scale,
                              "x_sign =", calibrator.x_sign,
                              "y_sign =", calibrator.y_sign)
                    else:
                        print("[WARN] Nie moge skalibrowac. Pokaz cale cialo.")
                elif k in (ord('g'), ord('G')):
                    if motion_menu.enabled:
                        motion_menu.toggle_pause()
                elif k in (ord('x'), ord('X')):
                    cfg["x_manual_flip"] = not cfg["x_manual_flip"]
                    save_config(cfg)
                    if two_player_mode:
                        for state in multi_states:
                            state.reset_filters(reset_calibration=True)
                        multi_identity.reset()
                    else:
                        calibrator.valid = False
                        calibrator = Calibrator(cfg)
                        smoother.prev = None
                        stability.reset()
                    face_ptz.reset()
                    camera_x_tracker.reset()
                    print("[INFO] x_manual_flip =", cfg["x_manual_flip"], "-> automatyczna ponowna kalibracja")
                elif k in (ord('r'), ord('R')):
                    if two_player_mode:
                        for state in multi_states:
                            state.reset_filters(reset_calibration=True)
                        multi_identity.reset()
                    else:
                        calibrator.valid = False
                        smoother.prev = None
                        stability.reset()
                    face_ptz.reset()
                    camera_x_tracker.reset()
                    print("[INFO] Kalibracja P1/P2 wyzerowana -> automatyczna ponowna kalibracja.")
                elif k in (ord('s'), ord('S')):
                    cfg["slot_snap_enabled"] = not cfg.get("slot_snap_enabled", True)
                    save_config(cfg)
                    print("[INFO] slot_snap_enabled =", cfg["slot_snap_enabled"])
                elif k in (ord('f'), ord('F')):
                    cfg["face_follow_enabled"] = not cfg.get("face_follow_enabled", True)
                    save_config(cfg)
                    face_ptz.reset()
                    if two_player_mode:
                        print("[INFO] Face Follow remains OFF during a 2 Player session.")
                    else:
                        print("[INFO] face_follow_enabled =", cfg["face_follow_enabled"])
                elif k in (ord('a'), ord('A')):
                    cfg["coach_assist_enabled"] = not cfg.get("coach_assist_enabled", True)
                    save_config(cfg)
                    camera_x_tracker.reset()
                    if two_player_mode:
                        for state in multi_states:
                            state.camera_x_tracker.reset()
                    print("[INFO] Coach Assist =", "ON" if cfg["coach_assist_enabled"] else "OFF")
                elif k in (ord('p'), ord('P')):
                    # Runtime key still cycles the requested mode, but High FPS changes
                    # segmentation model output and therefore requires a restart.
                    if cfg.get("high_fps_mode", False):
                        cfg["high_fps_mode"] = False
                        cfg["performance_mode"] = False
                        mode_name = "BALANCED"
                    elif cfg.get("performance_mode", False):
                        cfg["high_fps_mode"] = True
                        cfg["performance_mode"] = True
                        mode_name = "HIGH FPS"
                    else:
                        cfg["high_fps_mode"] = False
                        cfg["performance_mode"] = True
                        mode_name = "PERFORMANCE"

                    save_config(cfg)
                    print("[INFO] Tracking mode requested =", mode_name)
                    print("[INFO] Restart Legacy Sensor to fully apply mode changes.")
    finally:
        session_seconds = max(0.0, time.time() - session_started)
        avg_conf = session_conf_sum / max(1, session_tracked)
        tracked_ratio = session_tracked / max(1, session_frames)
        quality = max(0.0, min(100.0, avg_conf * 0.75 + tracked_ratio * 25.0))
        if quality >= 96: stars, rank = 7, "MEGASTAR!"
        elif quality >= 92: stars, rank = 6, "SUPERSTAR!"
        elif quality >= 85: stars, rank = 5, "SUPER!"
        elif quality >= 75: stars, rank = 4, "GOOD!"
        elif quality >= 62: stars, rank = 3, "OK!"
        elif quality >= 45: stars, rank = 2, "KEEP DANCING!"
        else: stars, rank = 1, "TRY AGAIN!"
        profile = _load_profile()
        before_profile = dict(profile)

        profile["sessions"] = int(profile.get("sessions",0)) + 1
        profile["dance_seconds"] = float(profile.get("dance_seconds",0)) + session_seconds
        profile["best_confidence"] = max(float(profile.get("best_confidence",0)), session_best_conf)

        # Queue every newly unlocked reward from this finished session.
        # This includes Avatar / Background / Title rewards.
        profile = _queue_new_rewards(before_profile, profile)

        xp_earned = 40 + int(stars * 18) + min(180, int(session_seconds / 60.0) * 4)
        profile["xp"] = int(profile.get("xp",0)) + xp_earned
        coins_earned = 0 if session_seconds < 20 else (15 + int(stars * 5) + min(60, int(session_seconds / 60.0) * 3))
        profile["legacy_coins"] = int(profile.get("legacy_coins",300)) + coins_earned
        coach_count = len(_asset_files("coaches"))
        coach_index = (int(time.time()*1000) % coach_count) if coach_count else 0
        profile["last_result"] = {"seconds":session_seconds,"avg_confidence":avg_conf,"best_confidence":session_best_conf,
                                  "frames":session_tracked,"losses":session_losses,"stars":stars,"rank":rank,
                                  "coach_index":coach_index,"xp_earned":xp_earned,"coins_earned":coins_earned}
        _save_profile(profile)
        skeleton_pacer.stop()
        writer.write(None)
        if multi_writer is not None:
            multi_writer.write([None, None])
        writer.close()
        if multi_writer is not None:
            multi_writer.close()
        image_writer.write(None, None, False)
        if multi_image_writer is not None:
            multi_image_writer.write(None, None, 0)
        image_writer.close()
        if multi_image_writer is not None:
            multi_image_writer.close()
        cap.release()
        cv2.destroyAllWindows()
        if timer_boosted:
            end_high_resolution_timer()

    if _BACK_TO_APP_REQUESTED:
        print("[INFO] Back to App requested - reopening settings UI.")
        _relaunch_legacy_sensor()

    return 0

if __name__ == "__main__":
    try:
        _rc = main()
    except SystemExit as _e:
        _rc = _e.code if isinstance(_e.code, int) else 0
    except BaseException:
        import traceback
        traceback.print_exc()
        _rc = 1
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:
        pass
    # Hard exit: guarantees the process really ends (no lingering threads or hidden
    # windows that made the app look like it "opened again").
    os._exit(int(_rc or 0))
