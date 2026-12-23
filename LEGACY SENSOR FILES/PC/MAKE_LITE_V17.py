# -*- coding: utf-8 -*-
"""Create a separate Legacy Sensor Lite entry from the user's currently installed Full source.
No modifications to original Full source or WebApp.
"""
from __future__ import annotations
import ast
import hashlib
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'LegacySensor_v1_7_0_BETA_PHONE_SENSOR.py'
LITE = ROOT / 'LegacySensor_LITE_v1_7_0.py'
MARKER = '# LS_LITE_V01_GENERATED_FROM_CURRENT_FULL_SOURCE'


def rep_once(s: str, a: str, b: str, label: str) -> str:
    n = s.count(a)
    if n != 1:
        raise RuntimeError(f'{label}: expected exactly one match, got {n}; original files untouched')
    return s.replace(a, b, 1)


def replace_in_method(s: str, method: str, replacement):
    """Surgically replace the specified method's text in the LegacySensorQtWindow class."""
    tree = ast.parse(s)
    klass = next((n for n in tree.body if isinstance(n,ast.ClassDef) and n.name == 'LegacySensorQtWindow'), None)
    if klass is None: raise RuntimeError('LegacySensorQtWindow missing from source')
    node = next((n for n in klass.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name==method),None)
    if node is None: raise RuntimeError(f'Method missing: {method}')
    lines=s.splitlines(keepends=True)
    old=''.join(lines[node.lineno-1:node.end_lineno])
    new=replacement(old)
    if old==new: raise RuntimeError('No changes in required Lite method '+method)
    lines[node.lineno-1:node.end_lineno]=[new]
    return ''.join(lines)


def patch_init(method):
    pattern = r'(?m)^        self\.pages = \{\n(?:.*\n)*?        \}\n(?=        (?:_startup_mark\([^\n]*\)\n        )?for page in self\.pages\.values\(\):)'
    repl = '''        # LS_LITE: hide all Full-only feature pages; the sensor engine is identical.\n        self.pages = {\n            "Settings": self._settings_page(requested_camera),\n            "Camera": self._camera_page(),\n            "Tracking": self._tracking_page(),\n        }\n'''
    method, count = re.subn(pattern, lambda _:repl, method, count=1)
    if count != 1: raise RuntimeError('Could not locate main UI page registry')
    method=rep_once(method,'self.setWindowTitle("Legacy Sensor by ItsVexor v1.7.0 BETA")',
                    'self.setWindowTitle("Legacy Sensor Lite by ItsVexor v1.7.0 BETA")','Lite title')
    method=rep_once(method,'self.header_title = QLabel("Legacy Sensor by ItsVexor v1.7.0 BETA")',
                    'self.header_title = QLabel("Legacy Sensor Lite by ItsVexor v1.7.0 BETA")','Lite header')
    method=rep_once(method,'root.set_confetti(bool(self.cfg.get("confetti_background", True)))',
                    'root.set_confetti(False)  # Lite: no decorative confetti overhead','Lite confetti')
    method=rep_once(method,'QTimer.singleShot(900, self._load_pending_notifications)',
                    '# LS_LITE: do not show Full-only reward notifications','Lite notifications')
    method=rep_once(method,'self._app_activity_timer.start()',
                    '# LS_LITE: no challenge or playtime XP accrual from launcher','Lite activity timer')
    return method


def patch_sidebar(method):
    pattern = r'(?ms)^        for kind, text in \(\n.*?^        \):\n(?=            if kind is None:)'
    repl='''        # LS_LITE: five essential entries, two of them open the ORIGINAL dialogs.\n        for kind, text in (\n            ("settings", "Settings"), ("camera", "Camera"),\n            ("tracking", "Tracking"),\n            ("phone", "WebApp IOS & Android"),\n            ("party", "Party Master"),\n        ):\n'''
    method,count=re.subn(pattern,lambda _:repl,method,count=1)
    if count!=1:raise RuntimeError('Sidebar nav list format changed; refusing unsafe patch')
    method=rep_once(method,'ver = QLabel("v1.7.0 BETA")','ver = QLabel("LITE  •  v1.7.0 BETA")','Lite version label')
    return method


def patch_go(method):
    pattern=r'(?m)^        names = \["Settings", "Camera", "Tracking", .*\]\n'
    method,count=re.subn(pattern,'        names = list(self.pages)  # LS_LITE only visible pages\n',method,count=1)
    if count != 1: raise RuntimeError('Page names list in _go() changed; refusing patch')
    method=rep_once(method,'("Legacy Sensor by ItsVexor v1.7.0 BETA", "Choose your settings, then press Start Sensor.")',
                    '("LEGACY SENSOR LITE", "Choose your settings, then press Start Sensor.")', 'Lite page title')
    method=method.replace('a, b = screen_copy(name, a, b)', 'a, b = screen_copy(name, a, b)\n            if name == "Settings": a, b = "LEGACY SENSOR LITE", "v1.7.0 Beta · Set up your dance space."')
    return method


def patch_settings(method):
    """Keep camera, tracking, audio and essential settings; hide Full-only seasonal controls."""
    pattern = r'(?ms)^        # ---- v1\.6\.1: Appearance & Themes.*?(?=^        col\.addStretch\(1\))'
    # Accept older/newer sources as long as the same seasonal settings block exists.
    method, count = re.subn(pattern,
        '        # LS_LITE_V02: seasonal/appearance controls removed (normal UI only).\n\n',
        method, count=1)
    if count != 1:
        raise RuntimeError('Lite V02 could not locate seasonal settings block; no files changed')
    method = method.replace('The same orientation is used by Camera Test, Photo Booth and body tracking.',
                            'The same orientation is used by Camera Preview and body tracking.')
    method = method.replace('Control intro, title and menu music separately from Start Sensor, Guide and reward sounds.',
                            'Control intro and menu music, sound effects and volume.')
    return method



def patch_collect(method):
    """Keep Lite's removed UI controls out of the settings readback path.

    Full may still read the confetti / seasonal controls in _collect(). Lite
    deliberately removes those widgets, so any access would crash Start
    Sensor or Save Settings. Never invent widget objects or silently mask
    other missing widgets; hard-set only these known decorative options.
    """
    import re
    disabled = {
        'confetti_background': 'False',
        'seasonal_theme': '"off"',
        'seasonal_audio': 'False',
        'seasonal_animations': 'False',
        'seasonal_webs': 'False',
    }
    # Replace any direct assignment to a removed setting, even if the
    # expression used a now-deleted toggle. Other settings are untouched.
    for key, val in disabled.items():
        pattern = r'(?m)^([ ]{8,})self\.cfg\[["\']' + re.escape(key) + r'["\']\]\s*=\s*[^\n]*$'
        method, count = re.subn(pattern, lambda m, v=val: m.group(1) + 'self.cfg["' + key + '"] = ' + v + '  # Lite-only', method)
        if count > 1:
            raise RuntimeError(f'_collect has multiple assignments for {key}; do not overwrite Full')
    # Fail-safe: if a future version uses these deleted controls in another
    # way, stop the generator instead of shipping a silent Start Sensor crash.
    removed = ('confetti_toggle', 'season_combo', 'season_audio_toggle',
               'season_fx_toggle', 'season_webs_toggle')
    leftover = [name for name in removed if ('self.'+name) in method]
    if leftover:
        raise RuntimeError('Lite _collect still refers to removed widgets: ' + ', '.join(leftover))
    sentinel = '        return cam'
    if method.count(sentinel) != 1:
        raise RuntimeError('Unsupported _collect ending; Lite unchanged')
    # Also enforce "off" when a setting was not present in Full's _collect.
    # Avoid duplicate assignments for settings we replaced above.
    missing = [(key, val) for key, val in disabled.items()
               if not re.search(r'(?m)^\s+self\.cfg\[["\']' + re.escape(key) + r'["\']\]\s*=', method)]
    defaults = ''.join('        self.cfg["'+key+'"] = '+value+'  # Lite-only\n'
                       for key, value in missing)
    method = method.replace(sentinel, defaults + sentinel, 1)
    return method

def patch_disable_theme(method):
    """Leave a harmless compatibility method instead of referencing removed UI widgets."""
    a=method.splitlines(keepends=True)
    return a[0] + '        # LS_LITE_V02: no theme controls or effects in Lite.\n        return\n'


def patch_start(method):
    """Preserve Full's sensor setup while fixing the Lite -> tracking handoff."""
    method = rep_once(method, 'if not _profile_is_setup(_load_profile()):',
                      'if (not LS_LITE_MODE) and not _profile_is_setup(_load_profile()):',
                      'Remove Full-only Player Card setup gate')
    old_handoff = '        QTimer.singleShot(120, self.close)'
    new_handoff = """        # LITE_V03: tracking runs AFTER QApplication.exec() ends.
        # A stray overlay/tool window may otherwise keep the event loop open.
        def _lite_finish_handoff():
            try:
                self.close()
            finally:
                _ls_lite_log("launcher closed; quitting Qt event loop")
                _app = QApplication.instance()
                if _app is not None:
                    _app.quit()
        QTimer.singleShot(120, _lite_finish_handoff)"""
    method = rep_once(method, old_handoff, new_handoff, 'Lite tracking handoff')
    lines = method.splitlines(keepends=True)
    if not lines[0].strip().startswith('def _start_sensor(self):'):
        raise RuntimeError('Unexpected _start_sensor header')
    lines[0] = lines[0].replace('def _start_sensor(self):', 'def _start_sensor_lite_impl(self):', 1)
    wrapper = """    def _start_sensor(self):
        _ls_lite_log("Start Sensor button clicked")
        try:
            self._start_sensor_lite_impl()
            _ls_lite_log("handoff scheduled; should_start=%s, camera=%s" % (
                getattr(self, "should_start", None), getattr(self, "result_camera", None)))
        except Exception as _lite_error:
            import traceback
            _ls_lite_log("START SENSOR ERROR: " + traceback.format_exc())
            try:
                from PySide6.QtWidgets import QMessageBox
                QMessageBox.warning(self, "Legacy Sensor Lite - Start Sensor",
                    "Could not start tracking: " + str(_lite_error) +
                    "\\nDetails: %LOCALAPPDATA%/LegacySensorLite/Lite_start_sensor.log")
            except Exception:
                pass

"""
    return wrapper + ''.join(lines)


def patch_guide(method):
    # Disable the guide entirely without changing profile or awarding XP.
    a=method.splitlines(keepends=True)
    return a[0]+'        # LS_LITE: no Player Card/Customize onboarding in this edition.\n        return\n'


def patch_close(method):
    # Prevent challenge playtime from being persisted on Lite close.
    method = rep_once(method, '            self._record_app_activity()',
                      '            if not LS_LITE_MODE: self._record_app_activity()',
                      'Lite no challenge accrual on close')
    # Covers Start Phone Sensor / Party Master too (they close the same UI).
    new_tail = """        super().closeEvent(event)
        if LS_LITE_MODE and getattr(self, "should_start", False):
            _ls_lite_log("closeEvent received; forwarding to sensor")
            _app = QApplication.instance()
            if _app is not None:
                QTimer.singleShot(0, _app.quit)"""
    method = rep_once(method, '        super().closeEvent(event)', new_tail,
                      'Lite Qt exit on phone/party/sensor handoff')
    return method


def main():
    if not SOURCE.is_file():raise RuntimeError('Full source missing: '+str(SOURCE))
    source=SOURCE.read_text(encoding='utf-8-sig')
    if 'class LegacySensorQtWindow' not in source:raise RuntimeError('Unsupported Full source version')
    if MARKER in source:raise RuntimeError('Source already Lite; select the original Full project')
    src_hash=hashlib.sha256(source.encode('utf-8')).hexdigest()
    new=source
    # Separate edition settings; do not overwrite Full's local profile.
    new=new.replace('p = os.path.join(root, "LegacySensorByItsVexor")', 'p = os.path.join(root, "LegacySensorLite")')
    # Do not even import seasonal_theme in the separate Lite entry: saves startup work.
    new=rep_once(new,'    import seasonal_theme\n',
                 '    seasonal_theme = None  # LS_LITE_V02: seasonal features disabled\n',
                 'Disable seasonal import')
    new=replace_in_method(new,'__init__',patch_init)
    new=replace_in_method(new,'_settings_page',patch_settings)
    new=replace_in_method(new,'_collect',patch_collect)
    new=replace_in_method(new,'_apply_theme_settings',patch_disable_theme)
    new=replace_in_method(new,'_build_sidebar',patch_sidebar)
    new=replace_in_method(new,'_go',patch_go)
    new=replace_in_method(new,'_start_sensor',patch_start)
    new=replace_in_method(new,'_maybe_start_first_launch_guide',patch_guide)
    new=replace_in_method(new,'closeEvent',patch_close)
    # Diagnostic only: prove that the launcher returned a camera to the original
    # tracking engine. This does not modify the MediaPipe pipeline.
    _call = '    camera_index, cfg, phone_service = show_settings_gui(cfg, args.camera)'
    if _call in new:
        new = rep_once(new, _call,
            _call + '\n    _ls_lite_log("Qt loop returned; selected source=%r" % (camera_index,))',
            'Lite return path diagnostic')
    # W7-B already skips account UI; also support older Full sources for development.
    if 'QTimer.singleShot(80, lambda: _attach_v17_welcome_or_intro(win))' in new:
        new=rep_once(new,'QTimer.singleShot(80, lambda: _attach_v17_welcome_or_intro(win))',
                     'QTimer.singleShot(80, lambda: _attach_startup_overlay(win))', 'Skip Full welcome UI')
    # In Lite, create a per-installation TLS key outside the HTTP document root.
    # This avoids the older build's readable phone_key.pem under phone_sensor_webapp/.
    secure_runtime = '''# LS_LITE: TLS keys live in user data, NOT the static WebApp directory.
LS_LITE_MODE = True

def _ls_lite_log(message):
    """A small local log so Qt slot exceptions don't silently swallow Start Sensor."""
    import datetime
    try:
        _logdir = os.path.join(os.environ.get('LOCALAPPDATA') or os.path.expanduser('~'), 'LegacySensorLite')
        os.makedirs(_logdir, exist_ok=True)
        with open(os.path.join(_logdir, 'Lite_start_sensor.log'), 'a', encoding='utf-8') as _log:
            _log.write(datetime.datetime.now().isoformat(timespec='seconds') + ' ' + str(message) + '\\n')
    except Exception:
        pass
    print('[LITE START]', message, flush=True)

if PhoneSensorService is not None:
    _ls_lite_phone_init_original = PhoneSensorService.__init__
    def _ls_lite_phone_init(self, web_root):
        _ls_lite_phone_init_original(self, web_root)
        _root = os.path.join(os.environ.get('LOCALAPPDATA') or os.path.expanduser('~'), 'LegacySensorLite', 'certs')
        os.makedirs(_root, exist_ok=True)
        self.cert = os.path.join(_root, 'phone_cert.pem')
        self.key = os.path.join(_root, 'phone_key.pem')
        self.ts_cert = os.path.join(_root, 'tailscale_cert.pem')
        self.ts_key = os.path.join(_root, 'tailscale_key.pem')
    PhoneSensorService.__init__ = _ls_lite_phone_init

'''
    new=rep_once(new,'class LegacySensorQtWindow(QMainWindow):',
                 MARKER+'\n'+secure_runtime+'class LegacySensorQtWindow(QMainWindow):', 'Add Lite marker')
    # Use the exact same camera/tracking code (no edits below the Qt launcher).
    compile(new,str(LITE),'exec')
    if source != SOURCE.read_text(encoding='utf-8-sig'):
        raise RuntimeError('Original Full file changed during preparation; no output written')
    LITE.write_text(new,encoding='utf-8')
    if hashlib.sha256(SOURCE.read_text(encoding='utf-8-sig').encode('utf-8')).hexdigest()!=src_hash:
        LITE.unlink(missing_ok=True)
        raise RuntimeError('Full source was modified unexpectedly')
    print('[OK] Created Lite-only entry:', LITE.name)
    print('[OK] Full source SHA256 unchanged:',src_hash)
    print('[OK] Settings, Camera, Tracking, WebApp QR and Party Master preserved')
    print('[OK] Full-only profile onboarding is skipped without editing tracking')
    print('[OK] Lite Start Sensor handoff and hidden UI config readback checked')
    print('[NOTE] Quiz Time, Locker Room and other full UI pages are not loaded')

if __name__=='__main__':
    try: main()
    except Exception as e:print('[ERROR] Lite preparation failed:',e); sys.exit(1)
