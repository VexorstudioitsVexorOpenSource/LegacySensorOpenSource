#!/usr/bin/env python3
"""V4 repairs Legacy Sensor's LOCAL phone/party bootstrap, not its motion engine or visual UI.

Run from the CURRENT project root. Never replace existing player-card, customize, W9,
or profile code. All changed sources are backed up before use.
"""
from __future__ import annotations
import ast, datetime, hashlib, json, os, pathlib, shutil, socket, ssl, subprocess, sys, time, traceback, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RES = ROOT/'LS_V4_RESOURCES'
LOG = ROOT/'LS_V4_REPORT'/'repair_report.txt'
APP = ROOT/'LegacySensor_v1_7_0_BETA_PHONE_SENSOR.py'
ORIG_SPEC = ROOT/'Legacy_Sensor_v1_7_0_REPAIRED_V3.spec'
SPEC = ROOT/'Legacy_Sensor_v1_7_0_REPAIRED_V4.spec'
BRIDGE = ROOT/'legacy_phone_v4.py'
EXE = 'Legacy Sensor by ItsVexor v1.7.0 BETA.exe'
DIAG_MARK = 'LS_V4_PHONE_BRIDGE'
SECRET_EXT = {'.key','.pem','.p12','.pfx','.jks','.keystore','.db','.sqlite','.sqlite3','.pyc'}
SECRET_NAMES = {'.env','credentials.json','token.json','private_key.json'}

def log(msg):
    print(msg,flush=True)
    LOG.parent.mkdir(parents=True,exist_ok=True)
    with LOG.open('a',encoding='utf8') as f:f.write(msg+'\n')

def source(p):return p.read_text('utf-8-sig')

def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda:f.read(1048576),b''):h.update(chunk)
    return h.hexdigest()

def backup(path):
    folder=ROOT/'BACKUP_V4_LOCAL_SERVER'/datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    dest=folder/path.relative_to(ROOT)
    dest.parent.mkdir(parents=True,exist_ok=True)
    shutil.copy2(path,dest)
    log('[BACKUP] '+str(dest.relative_to(ROOT)))

def safe_write(path,new):
    blob=new.encode('utf8') if isinstance(new,str) else new
    if path.is_file() and path.read_bytes()==blob:return False
    if path.exists():backup(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_name(path.name+'.v4tmp')
    tmp.write_bytes(blob)
    os.replace(tmp,path)
    log('[UPDATED] '+str(path.relative_to(ROOT)))
    return True

def check_workspace():
    for p in (APP,BRIDGE,ROOT/'phone_sensor_module.py',ROOT/'party_master_ui.py',ORIG_SPEC,ROOT/'LS_V3_RESOURCES'/'WEBAPP_W6.html'):
        if not p.is_file():raise RuntimeError('Missing '+str(p.relative_to(ROOT))+' — V4 must be next to your CURRENT successful V3 files, not in a separate folder.')
    root=ROOT/'phone_sensor_webapp'
    if not (root/'webapp.html').exists():raise RuntimeError('Missing phone_sensor_webapp/webapp.html')
    if not (ROOT/'assets'/'new assest').is_dir():raise RuntimeError('New Player Card assets folder missing. Do not continue.')
    log('[SOURCE] '+str(ROOT))
    log('[SOURCE] Main SHA256 '+sha(APP))
    log('[SOURCE] New Player Card and Customize preserved.')

def restore_missing_cosmetics():
    zfile=RES/'T_TO_W_SUPPORT_MISSING_ONLY.zip'
    nnew=nold=0
    with zipfile.ZipFile(zfile) as z:
        for info in z.infolist():
            if info.is_dir():continue
            parts=Path(info.filename.replace('\\','/'))
            if parts.is_absolute() or '..' in parts.parts or ':' in info.filename:raise RuntimeError('Unsafe path in recovery archive')
            if parts.name.lower() in SECRET_NAMES or parts.suffix.lower() in SECRET_EXT:continue
            dst=ROOT/parts
            if dst.exists():nold+=1;continue
            dst.parent.mkdir(parents=True,exist_ok=True)
            with z.open(info) as sr,dst.open('xb') as f:shutil.copyfileobj(sr,f)
            nnew+=1
    log(f'[ASSETS] T/S/Q/R/V and W support: restored {nnew} missing files, preserved {nold} existing files.')
    log('[ASSETS] Optional modules are recovered only when absent; existing app UI/integrations unchanged.')

def audit_optional_updates():
    # Reports whether visual feature modules are wired into *current* main code.
    # Do not patch integrations blindly; that could revert the working V3 UI.
    main=source(APP)
    optional={
      'T — Neon notifications': 'legacy_v17_notifications',
      'S — Challenges journey': 'legacy_v17_challenge_journey',
      'Q — Levels and prestige': 'legacy_v17_levels',
      'R — UI refinements': 'legacy_v17_ui_refinements',
      'V — Rewards and notices': 'legacy_v17_notifications_plus',
      'W3 — Profile sync': 'legacy_profile_sync',
      'W4 — Unified profile': 'legacy_profile_w4',
      'W5 — PC profile': 'legacy_profile_w5',
      'W8 — Quiz Time': 'legacy_quiz_time',
    }
    for label,module in optional.items():
        exists=(ROOT/(module+'.py')).is_file()
        wired=module in main
        log('[AUDIT] %s: %s / %s' % (label,'module present' if exists else 'MODULE MISSING',
                                      'referenced in main' if wired else 'not directly referenced in main'))
    log('[AUDIT] A module being present does not prove that its feature runs in the GUI.')

def check_webapp():
    web=ROOT/'phone_sensor_webapp'
    page=source(web/'webapp.html')
    required=['lsw2_assets/webapp_w2.js','lsw4_assets/unified_profile.js','lsw6_assets/offline_profile.js']
    if not ('<html' in page.lower() and '</html>' in page.lower() and all(k in page for k in required)):
        # If V3 was not fully installed, copying only resources risks mixing WebApp builds.
        raise RuntimeError('Local WebApp is not a coherent V3/W6 HTML. Run the V3 repair first. No HTML overwritten.')
    for p in required+['lsw2_assets/catalog.json','lsw2_assets/webapp_w2.css']:
        if not (web/p).is_file():raise RuntimeError('Missing WebApp resource '+p+' (V3 recovery incomplete).')
    log('[WEBAPP] W2 gallery, W4 PC sync and W6 offline references present.')

def check_w9():
    service=ast.parse(source(ROOT/'phone_sensor_module.py'))
    cls=next((x for x in service.body if isinstance(x,ast.ClassDef) and x.name=='PhoneSensorService'),None)
    if cls is None:raise RuntimeError('PhoneSensorService class missing: cannot safely patch current project.')
    methods={x.name for x in cls.body if isinstance(x,(ast.FunctionDef,ast.AsyncFunctionDef))}
    needed={'start','create_party','remove_bots','add_bot','set_bot_difficulty','party_url','_ensure_cert','_http_loop','_ws_loop_thread'}
    missing=sorted(needed-methods)
    if missing:raise RuntimeError('Party Master/W9 service methods missing: '+', '.join(missing)+'. Run the V3 W9 integration before V4; no old code will be substituted.')
    ui=source(ROOT/'party_master_ui.py')
    if '_on_set_bot_difficulty' not in ui:raise RuntimeError('W9 UI difficulty callback missing: restore W9 integration first.')
    log('[PARTY] W9 method integration confirmed. Reliable bridge will use these original methods.')

def patch_http_static_serving():
    # The old HTTP thread used os.chdir(web_root), changing the working
    # directory globally for the entire Qt application, which broke UI assets.
    path=ROOT/'phone_sensor_module.py'
    original=source(path)
    if 'LS_V4_NO_GLOBAL_CHDIR' in original:
        log('[WEBAPP] HTTP directory fix already installed; preserving service.')
        return
    old="    def _http_loop(self):\n        os.chdir(self.web_root)\n        service=self"
    new="    def _http_loop(self):\n        # LS_V4_NO_GLOBAL_CHDIR: keep Qt application cwd unchanged.\n        service=self"
    old_handler="        class Handler(SimpleHTTPRequestHandler):\n            def log_message(self,*args): pass"
    new_handler=("        class Handler(SimpleHTTPRequestHandler):\n"
                 "            def __init__(self, *args, **kwargs):\n"
                 "                super().__init__(*args, directory=service.web_root, **kwargs)\n"
                 "            def log_message(self,*args): pass")
    if original.count(old)!=1 or original.count(old_handler)!=1:
        raise RuntimeError('HTTP server source differs from known W9 implementation; not modifying an unknown server.')
    patched=original.replace(old,new,1).replace(old_handler,new_handler,1)
    compile(patched,str(path),'exec')
    safe_write(path,patched)
    log('[WEBAPP] Static assets now served with fixed directory, no process-wide os.chdir().')

def patch_main():
    text=source(APP)
    if DIAG_MARK in text:
        log('[MAIN] V4 import already installed; current main source preserved.')
        return
    old='from phone_sensor_module import PhoneSensorService'
    if text.count(old)!=1:raise RuntimeError('Cannot locate unique PhoneSensorService import. Current app differs; refusing to overwrite it.')
    patched=text.replace(old, 'from legacy_phone_v4 import ReliablePhoneSensorService as PhoneSensorService  # '+DIAG_MARK,1)
    # In the GUI the original try/except import has a silent fallback to None.
    # V4's new imported module logs full tracebacks to a writable diagnostic file.
    compile(patched,str(APP),'exec')
    safe_write(APP,patched)
    log('[MAIN] Only bridge import changed; all Player Card, Customize, scoring and UI callbacks preserved.')

def make_spec():
    s=source(ORIG_SPEC)
    if s.count('hiddenimports=hidden,')!=1:
        raise RuntimeError('V3 PyInstaller spec differs (hiddenimports). Refusing to guess spec edits.')
    # Kept all V3 spec asset trees and its existing runtime hook unchanged.
    s=s.replace('hiddenimports=hidden,', "hiddenimports=hidden + ['legacy_phone_v4'],  # LS_V4_PHONE_BRIDGE", 1)
    compile(s,str(SPEC),'exec')
    safe_write(SPEC,s)
    log('[SPEC] V4 spec retains V3 asset packaging/hook and embeds reliable local bridge.')

def prepare():
    LOG.parent.mkdir(exist_ok=True)
    LOG.write_text('Legacy Sensor V4: local WebApp and Party Master runtime repair\n'+str(datetime.datetime.now())+'\n',encoding='utf8')
    check_workspace()
    restore_missing_cosmetics()
    audit_optional_updates()
    check_webapp()
    check_w9()
    patch_http_static_serving()
    for n in ('legacy_phone_v4.py','phone_sensor_module.py','party_master_ui.py'):
        compile(source(ROOT/n),n,'exec')
    patch_main()
    make_spec()
    log('[PREPARED] Ready for local bridge self-test then separate V4 build. No EXE created yet.')

def selftest():
    check_workspace()
    from legacy_phone_v4 import ReliablePhoneSensorService,LOG_FILE
    s=None
    try:
        s=ReliablePhoneSensorService(str(ROOT/'phone_sensor_webapp'))
        url=s.start()
        log('[TEST] HTTPS/WSS startup OK: '+url)
        # Check the WebApp that the phone actually receives, not just the files on disk.
        import urllib.request
        ctx=ssl._create_unverified_context()  # localhost diagnostic ONLY
        base=f'https://127.0.0.1:{s.http_port}/'
        with urllib.request.urlopen(base+'webapp.html', context=ctx, timeout=5) as rsp:
            html=rsp.read(500000).decode('utf8','replace')
        if 'lsw6_assets/offline_profile.js' not in html:
            raise RuntimeError('WebApp served over HTTPS is not the latest offline W6 page.')
        with urllib.request.urlopen(base+'lsw6_assets/offline_profile.js', context=ctx, timeout=5) as rsp:
            script=rsp.read(500000)
            if len(script)<100:raise RuntimeError('Offline WebApp script was empty/truncated.')
        # Confirm a real secured WebSocket handshake too (not merely an open port).
        import asyncio, websockets
        async def _check_socket():
            async with websockets.connect(f'wss://127.0.0.1:{s.ws_port}',ssl=ctx,open_timeout=4) as ws:
                return ws is not None
        if not asyncio.run(_check_socket()):raise RuntimeError('WebSocket handshake unavailable.')
        log('[TEST] Actual W6 HTML/JS and WSS handshake OK.')
        code=s.create_party()
        if len(code)!=6:raise RuntimeError('Create Party returned invalid code.')
        ok,msg=s.set_bot_difficulty('easy')
        if not ok:raise RuntimeError('W9 difficulty failed: '+str(msg))
        ok,msg=s.add_bot()
        if not ok:raise RuntimeError('W9 add_bot failed: '+str(msg))
        log('[TEST] Bot added: '+str(msg))
        count=s.remove_bots()
        if count<1:raise RuntimeError('W9 remove_bots did not remove the test bot.')
        log('[TEST OK] Local HTTPS, WSS, Create Party, W9 difficulty, Add Bot, Remove Bots.')
        log('[TEST] Diagnostic: '+str(LOG_FILE))
    finally:
        if s is not None:
            try:s.stop()
            except Exception as exc:log('[WARNING] Cleanup failed: '+str(exc))

def verify():
    from PyInstaller.archive.readers import CArchiveReader
    exe=ROOT/'dist_v17_repaired_v4'/EXE
    if not exe.is_file():raise RuntimeError('V4 build EXE missing: '+str(exe))
    names={str(k).replace('\\','/').lower() for k in CArchiveReader(str(exe)).toc}
    required=['phone_sensor_webapp/webapp.html','phone_sensor_webapp/lsw2_assets/webapp_w2.js',
              'phone_sensor_webapp/lsw4_assets/unified_profile.js','phone_sensor_webapp/lsw6_assets/offline_profile.js',
              'models/pose_landmarker_lite.task']
    absent=[x for x in required if x not in names]
    if absent:raise RuntimeError('Missing inside EXE: '+repr(absent))
    if 'LS_V4_PHONE_BRIDGE' not in source(APP):raise RuntimeError('V4 bridge not integrated into current main source.')
    if 'legacy_phone_v4' not in source(SPEC):raise RuntimeError('V4 bridge not listed in spec hidden imports.')
    log('[VERIFY OK] '+str(exe.relative_to(ROOT))+' / '+str(round(exe.stat().st_size/1048576,1))+' MiB, SHA256 '+sha(exe))
    log('[VERIFY] Structural only. Launch EXE on Windows to confirm WebApp, QR and Party Master; check runtime log for errors.')

def diagnose():
    log('[DIAG] App: '+str(APP.exists())+' / V3 Spec: '+str(ORIG_SPEC.exists()))
    log('[DIAG] Phone bridge: '+str(BRIDGE.exists()))
    log('[DIAG] Phone module methods: '+str((ROOT/'phone_sensor_module.py').exists()))
    log('[DIAG] WebApp root: '+str((ROOT/'phone_sensor_webapp'/'webapp.html').exists()))
    log('[DIAG] Runtime log: '+str(Path(os.environ.get('LOCALAPPDATA') or str(ROOT))/'LegacySensorByItsVexor'/'LS_V4_PHONE_BRIDGE.log'))
    for port in (8765,8766):
        try:
            with socket.create_connection(('127.0.0.1',port),timeout=.3): log(f'[DIAG] Port {port}: IN USE')
        except OSError:log(f'[DIAG] Port {port}: free')

def main():
    if len(sys.argv)!=2 or sys.argv[1] not in {'prepare','selftest','verify','diagnose'}:
        print('Usage: python legacy_repair_v4.py prepare|selftest|verify|diagnose');return 2
    try:
        {'prepare':prepare,'selftest':selftest,'verify':verify,'diagnose':diagnose}[sys.argv[1]]()
    except Exception as e:
        log('[STOP] '+type(e).__name__+': '+str(e))
        traceback.print_exc()
        log('[HELP] Reports: '+str(LOG))
        return 1
    return 0

if __name__=='__main__':sys.exit(main())
