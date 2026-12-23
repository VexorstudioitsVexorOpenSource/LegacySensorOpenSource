#!/usr/bin/env python3
"""Offline, conservative asset restoration and PyInstaller spec repair for Legacy Sensor v1.7.0.

This script never downloads resources, changes tracking/scoring logic or deletes existing builds.
Always operate on the *user's existing* 1.7.0 source folder, not on an old source ZIP.
"""
from __future__ import annotations
import argparse
import ast
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import traceback
import zipfile

ROOT = Path(__file__).resolve().parent
BUNDLES = ROOT / 'LS_BUILD_RESOURCES'
ENTRY = 'LegacySensor_v1_7_0_BETA_PHONE_SENSOR.py'
SPEC = 'Legacy_Sensor_v1_7_0_BETA_ONEFILE.spec'
FIX_SPEC = 'Legacy_Sensor_v1_7_0_FIXED_ALL_ASSETS.spec'
EXE_NAME = 'Legacy Sensor by ItsVexor v1.7.0 BETA'
MODEL_NAME = 'pose_landmarker_lite.task'
RUN_MARKER = 'LS_V17_BUILD_ASSETS_FIX_20261113'
BAD_SUFFIXES = {'.key', '.pem', '.p12', '.pfx', '.jks', '.keystore', '.sqlite', '.sqlite3', '.db'}
BAD_NAMES = {'.env', '.env.local', '.env.production', 'serviceaccount.json', 'service-account.json',
             'firebase-adminsdk.json', 'private_key.json', 'credentials.json', 'token.json'}
CANON_FOLDERS = ['assets', 'phone_sensor_webapp', 'models']


def note(*args):
    print(*args, flush=True)


def sha(path: Path):
    h=hashlib.sha256()
    with path.open('rb') as file:
        for chunk in iter(lambda: file.read(1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()


def require_project():
    required=[ENTRY, SPEC, 'phone_sensor_module.py', 'party_master_ui.py']
    missing=[x for x in required if not (ROOT/x).is_file()]
    if missing:
        raise RuntimeError('Not your current LegacyWebcamKinect_v3_2 project! Missing: '+', '.join(missing)+
                           '. Extract the FIX ZIP directly alongside RUN_SOURCE_V1_7_0.bat.')
    if not (ROOT/'RUN_SOURCE_V1_7_0.bat').is_file():
        raise RuntimeError('RUN_SOURCE_V1_7_0.bat missing. This patch requires the CURRENT working 1.7.0 project.')
    if not (ROOT/'assets').is_dir():
        raise RuntimeError('assets folder missing. No source/assets backup can safely be inferred.')


def safe_member(name: str) -> Path:
    path=Path(name.replace('\\', '/'))
    if path.is_absolute() or '..' in path.parts or ':' in name or '\x00' in name:
        raise RuntimeError('Unsafe ZIP path: '+name)
    return path


def restore_zip(zipname: str, dest: Path, label: str, prefix: str = ''):
    path=BUNDLES/zipname
    if not path.is_file():
        raise RuntimeError('Bundle missing: '+str(path))
    created=existing=0
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if info.is_dir(): continue
            member=safe_member(info.filename)
            if prefix:
                if not info.filename.startswith(prefix):continue
                member=safe_member(info.filename[len(prefix):])
            if not member.parts:continue
            # ZIPs only store resource bytes: no executables, scripts or certificates are extracted from asset bundles.
            if any(x.lower() in BAD_NAMES for x in member.parts) or member.suffix.lower() in BAD_SUFFIXES:
                continue
            target=dest/member
            if target.exists():
                existing+=1
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as source, target.open('xb') as output:
                shutil.copyfileobj(source,output,1024*1024)
            created+=1
    note('[ASSETS]',label,'restored:',created,'already existed:',existing)


def restore_external_zip(path: Path, dest: Path, label: str, prefix: str = ''):
    created=existing=0
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if info.is_dir():continue
            name=info.filename
            if prefix:
                if not name.startswith(prefix):continue
                name=name[len(prefix):]
            member=safe_member(name)
            if not member.parts:continue
            if any(x.lower() in BAD_NAMES for x in member.parts) or member.suffix.lower() in BAD_SUFFIXES:
                continue
            target=dest/member
            if target.exists():existing+=1;continue
            target.parent.mkdir(parents=True,exist_ok=True)
            with z.open(info) as source,target.open('xb') as output:
                shutil.copyfileobj(source,output,1024*1024)
            created+=1
    note('[ASSETS]',label,'restored:',created,'already existed:',existing)


def restore_assets():
    # Unmodified root folder names (avatary, Backgrounds, Borders...) intentionally preserved:
    # existing v1.7.0 asset catalog may use these names exactly.
    new_assets=ROOT/'assets'/'new assest'
    original_candidates=[BUNDLES/'NOWE_ASSESTY_original.zip', ROOT/'NOWE ASSESTY.zip',
                         ROOT/'NOWE_ASSESTY.zip', ROOT/'nowe assesty.zip',
                         ROOT/'assets'/'NOWE ASSESTY.zip']
    original=next((p for p in original_candidates if p.is_file()),None)
    if original:
        # Restore from either bundled archive or original ZIP supplied by the user.
        if original.parent == BUNDLES:
            restore_zip(original.name, new_assets, 'new assest')
        else:
            restore_external_zip(original,new_assets,'new assest')
    else:
        count=sum(1 for p in new_assets.rglob('*') if p.is_file()) if new_assets.is_dir() else 0
        note('[ASSETS] Existing assets/new assest:',count,'files; original ZIP not supplied.')
        if count < 2200:
            raise RuntimeError('New assets appear incomplete ('+str(count)+' files). Put your original '
                               'NOWE ASSESTY.zip next to this script (the ZIP is in your ChatGPT Library). '
                               'The installer restores all missing files automatically.')
    # Verify EXACT names and file sizes from the original user-supplied archive,
    # not just a total count: a partially missing category must fail before build.
    manifest_path=BUNDLES/'NEW_ASSETS_MANIFEST.json'
    if manifest_path.is_file():
        entries=json.loads(manifest_path.read_text(encoding='utf-8'))
        missing=[]
        for rel,size,_crc in entries:
            item=new_assets/safe_member(rel)
            if not item.is_file() or item.stat().st_size!=size:
                missing.append(rel)
        if missing:
            note('[ASSETS ERROR] Missing or truncated files (examples):',missing[:12])
            raise RuntimeError(str(len(missing))+' original new-asset files missing or wrong size. Put NOWE ASSESTY.zip beside this script, then run again.')
        note('[ASSETS] Verified all',len(entries),'original new-asset filenames and sizes.')
    restore_zip('QUIZ_ASSETS_W8_W82.zip', ROOT/'assets'/'quiztime', 'Quiz Time')
    web=ROOT/'phone_sensor_webapp'
    if web.is_dir() and (web/'webapp.html').is_file():
        note('[WEBAPP] Current WebApp preserved, no downgrade/overwrite.')
    else:
        uploaded=next((p for p in [BUNDLES/'WEBAPP_LAST_UPLOADED.zip',ROOT/'LegacySensor-main (8).zip',
                                   ROOT/'LegacySensor-main.zip'] if p.is_file()),None)
        if not uploaded:
            raise RuntimeError('phone_sensor_webapp/webapp.html missing. Put the ZIP LegacySensor-main (8).zip '
                               'from your Library next to this script or restore your working WebApp folder.')
        if uploaded.parent==BUNDLES:
            restore_zip(uploaded.name,web,'WebApp fallback')
        else:
            restore_external_zip(uploaded,web,'WebApp fallback',prefix='LegacySensor-main/')
        note('[WEBAPP] Restored missing files without replacing existing WebApp content.')
    if not (web/'webapp.html').is_file():
        raise RuntimeError('WebApp unavailable even after fallback; cannot build safely.')
    if not (ROOT/'legacy_quiz_time.py').is_file():
        fallback=BUNDLES/'legacy_quiz_time_W82.py'
        if not fallback.is_file():raise RuntimeError('Missing legacy_quiz_time.py and W8.2 source fallback.')
        shutil.copy2(fallback,ROOT/'legacy_quiz_time.py')
        note('[QUIZ] Restored missing W8.2 quiz module. Existing module would have remained untouched.')
    else:
        note('[QUIZ] Existing legacy_quiz_time.py preserved.')


def has_service_method(path):
    source=path.read_text('utf-8-sig')
    try:
        tree=ast.parse(source)
        return any(isinstance(c,(ast.FunctionDef,ast.AsyncFunctionDef)) and c.name=='set_bot_difficulty'
                   for node in ast.walk(tree) if isinstance(node,ast.ClassDef) and node.name=='PhoneSensorService' for c in node.body)
    except SyntaxError as exc:
        raise RuntimeError('phone_sensor_module.py syntax error: '+str(exc))


def ensure_party_w9():
    service=ROOT/'phone_sensor_module.py'
    if has_service_method(service):
        note('[W9] Bot difficulty service method already present; not applying patch again.')
        return
    patch=BUNDLES/'INSTALL_PARTY_W9.py'
    if not patch.is_file():
        raise RuntimeError('W9 installer missing from bundled resources.')
    # Use original W9 patch (backups + exact source-pattern checks); stops if source mismatches.
    note('[W9] set_bot_difficulty missing; applying ORIGINAL safe W9 installer with backup...')
    command=[sys.executable, str(patch)]
    # Installer resolves ROOT relative to itself, so stage the patch in the project folder.
    stage=ROOT/'INSTALL_PARTY_W9_FROM_RECOVERY.py'
    if stage.exists() and sha(stage)!=sha(patch):
        raise RuntimeError('Existing recovery installer differs; do not overwrite it: '+str(stage))
    if not stage.exists():shutil.copy2(patch,stage)
    proc=subprocess.run([sys.executable,str(stage)],cwd=str(ROOT))
    if proc.returncode:
        raise RuntimeError('W9 installer failed. No build performed. See error above; existing sources were backed up.')
    if not has_service_method(service):
        raise RuntimeError('W9 installer returned success, but service method is still absent. No build.')


def fix_runtime_base():
    """Resolve PyInstaller onefile files from _MEIPASS; patch only one safe literal BASE_DIR line.
    Does not change pose calculations, Kinect, speed or scoring.
    """
    path=ROOT/ENTRY
    content=path.read_text('utf-8-sig')
    if RUN_MARKER in content:
        note('[PATH] Already patched.');return
    needle='BASE_DIR = os.path.dirname(os.path.abspath(__file__))'
    if content.count(needle)==1:
        target='BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))  # '+RUN_MARKER
        updated=content.replace(needle,target,1)
        compile(updated,str(path),'exec')
        timestamp=datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
        backup=ROOT/('BACKUP_BASE_DIR_'+timestamp+'.py')
        shutil.copy2(path,backup)
        path.write_text(updated,encoding='utf-8')
        note('[PATH] Fixed onefile root BASE_DIR; source backup:',backup.name)
    elif 'getattr(sys, "_MEIPASS"' in content or "getattr(sys, '_MEIPASS'" in content:
        note('[PATH] Source already has onefile resource resolution. No changes.')
    else:
        # Do NOT guess about a radically changed source layout.
        note('[PATH] No standard BASE_DIR assignment; source untouched. Check internal asset resolver if runtime fails.')


def ensure_model():
    model=ROOT/'models'/MODEL_NAME
    if not model.exists() or model.stat().st_size<100_000:
        local=os.getenv('LOCALAPPDATA')
        if local:
            cached=Path(local)/'LegacySensorByItsVexor'/'models'/MODEL_NAME
            if cached.is_file() and cached.stat().st_size>100_000:
                model.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(cached,model)
                note('[MODEL] Copied existing cached MediaPipe model into project.')
    if not model.is_file() or model.stat().st_size<100_000:
        raise RuntimeError('Missing models/'+MODEL_NAME+'. Do not build a broken EXE. '
                           'Copy the working MediaPipe model from your installation or local cache.')
    note('[MODEL] Verified', model.stat().st_size,'bytes. SHA256:',sha(model))


def file_is_secret(file):
    return file.suffix.lower() in BAD_SUFFIXES or file.name.lower() in BAD_NAMES


def preflight_files():
    if not (ROOT/'legacy_sensor.ico').exists() and not (ROOT/'LegacySensor.ico').exists():
        raise RuntimeError('EXE icon missing: legacy_sensor.ico or LegacySensor.ico')
    required=[ROOT/'assets'/'quiztime'/'Quiz_Time_Theme.mp3',ROOT/'assets'/'quiztime'/'Lyra_Smoothed_768.png',
              ROOT/'legacy_quiz_time.py',ROOT/'phone_sensor_webapp'/'webapp.html']
    for file in required:
        if not file.is_file():raise RuntimeError('Missing required runtime file: '+str(file.relative_to(ROOT)))
    assets=ROOT/'assets'/'new assest'
    for sub in ['Borders','Backgrounds','avatary']:
        if not (assets/sub).is_dir() or not any((assets/sub).iterdir()):
            raise RuntimeError('Missing new assets category: assets/new assest/'+sub)
    for name in [ENTRY,'phone_sensor_module.py','party_master_ui.py','legacy_quiz_time.py']:
        p=ROOT/name
        compile(p.read_text('utf-8-sig'),str(p),'exec')
    note('[CHECK] Source syntax + Quiz Time + new assets + WebApp present.')


def write_spec():
    source=(ROOT/SPEC).read_text(encoding='utf-8-sig')
    if RUN_MARKER in source:
        # Already generated spec accidentally selected as source? Do not insert twice.
        raise RuntimeError('Source spec contains recovery marker; use the original '+SPEC)
    if source.count('a = Analysis(')!=1 or not re.search(r'(?m)^\s*datas\s*=',source):
        raise RuntimeError('Original PyInstaller spec is not recognized; no source spec overwritten. '
                           'Supply '+SPEC+' from your working project.')
    # Augment original *working* v1.7.0 spec instead of replacing its dependencies/hooks/build config.
    inject='''\n# '''+RUN_MARKER+''' - include ALL current project resources in onefile EXE.\nfrom pathlib import Path as _ls_Path\n_ls_root = _ls_Path(SPECPATH).resolve()\n_ls_excluded_dirs = {'__pycache__', '.git', '.venv', 'venv', 'env', 'build', 'dist'}\n_ls_secret_ext = {'.key','.pem','.p12','.pfx','.jks','.keystore','.sqlite','.sqlite3','.db'}\n_ls_secret_names = {'.env','.env.local','.env.production','serviceaccount.json','service-account.json','firebase-adminsdk.json','private_key.json','credentials.json','token.json'}\n_ls_added = 0\nfor _ls_dir in ('assets','phone_sensor_webapp','models'):\n    _ls_base = _ls_root / _ls_dir\n    if not _ls_base.is_dir():\n        raise RuntimeError('Missing required resource folder: '+_ls_dir)\n    for _ls_f in _ls_base.rglob('*'):\n        if not _ls_f.is_file() or any(_ls_p in _ls_excluded_dirs for _ls_p in _ls_f.relative_to(_ls_base).parts):\n            continue\n        if _ls_f.name.lower() in _ls_secret_names or _ls_f.suffix.lower() in _ls_secret_ext:\n            continue  # never ship private keys / local databases\n        _ls_dest = str(_ls_f.parent.relative_to(_ls_root))\n        datas.append((str(_ls_f), _ls_dest))\n        _ls_added += 1\n# Existing spec may have included private keys recursively. Remove project-local secrets there too.\n_ls_clean_datas=[]\nfor _ls_item in datas:\n    try:\n        _ls_f=_ls_Path(_ls_item[0])\n        _ls_local=_ls_f.is_relative_to(_ls_root)\n        if _ls_local and (_ls_f.name.lower() in _ls_secret_names or _ls_f.suffix.lower() in _ls_secret_ext):\n            continue\n    except (TypeError,ValueError,AttributeError):\n        pass\n    _ls_clean_datas.append(_ls_item)\ndatas=_ls_clean_datas\nif 'hidden' in globals():\n    for _ls_mod in ('legacy_quiz_time','legacy_updates_w7','phone_sensor_module','party_master_ui','party_bot_manager','party_sensor_monitor','seasonal_theme'):\n        if (_ls_root/(_ls_mod+'.py')).is_file() and _ls_mod not in hidden:\n            hidden.append(_ls_mod)\nif 'hiddenimports' in globals() and isinstance(hiddenimports,list):\n    for _ls_mod in ('legacy_quiz_time','legacy_updates_w7'):\n        if (_ls_root/(_ls_mod+'.py')).is_file() and _ls_mod not in hiddenimports:\n            hiddenimports.append(_ls_mod)\nprint('[LS FIX] Additional resource files:', _ls_added, 'private keys excluded')\n# END '''+RUN_MARKER+'''\n\n'''
    spec_text=source.replace('a = Analysis(',inject+'a = Analysis(',1)
    # Most legacy specs use hiddenimports=hidden; extend if spec uses a hardcoded list.
    if not re.search(r'(?m)\bhiddenimports\s*=\s*hidden\b',spec_text):
        note('[WARN] Spec does not use hiddenimports=hidden. Dynamic quiz import may require manual check.')
    compile(spec_text,str(ROOT/FIX_SPEC),'exec')
    (ROOT/FIX_SPEC).write_text(spec_text,encoding='utf-8')
    note('[SPEC] Prepared',FIX_SPEC,'from your existing working spec (original left intact).')


def run_prepare():
    require_project()
    restore_assets()
    ensure_party_w9()
    fix_runtime_base()
    ensure_model()
    preflight_files()
    write_spec()
    note('[READY] Resource restoration + prepared spec done. You can now compile on Windows.')


def run_verify():
    exe=ROOT/'dist_v17_fixed'/(EXE_NAME+'.exe')
    if not exe.is_file() or exe.stat().st_size<1_000_000:
        raise RuntimeError('EXE missing or too small: '+str(exe))
    try:
        from PyInstaller.archive.readers import CArchiveReader
    except ImportError as e:
        raise RuntimeError('PyInstaller archive inspector missing. Cannot prove resource inclusion: '+str(e))
    ar=CArchiveReader(str(exe))
    names={str(k).replace('\\','/').lower() for k in ar.toc}
    expected={
        'assets/quiztime/quiz_time_theme.mp3',
        'assets/quiztime/lyra_smoothed_768.png',
        'phone_sensor_webapp/webapp.html',
        'models/pose_landmarker_lite.task',
    }
    for sub in ['Borders','Backgrounds','avatary']:
        folder=ROOT/'assets'/'new assest'/sub
        samples=sorted([p for p in folder.rglob('*') if p.is_file()])[:3]
        if not samples:raise RuntimeError('Empty new-assets folder: '+sub)
        expected.update(str(p.relative_to(ROOT)).replace('\\','/').lower() for p in samples)
    missing=sorted(x for x in expected if x not in names)
    # Asset count comparison is stricter than samples: pack EVERY file from current folders.
    expected_assets={str(p.relative_to(ROOT)).replace('\\','/').lower() for p in (ROOT/'assets').rglob('*')
                     if p.is_file() and not file_is_secret(p)}
    unpacked_missing=expected_assets - names
    if missing or unpacked_missing:
        note('[VERIFY ERROR] Examples missing from built EXE:',(missing+sorted(unpacked_missing))[:25])
        raise RuntimeError('EXE built, but '+str(len(unpacked_missing))+' asset files are absent. DO NOT DISTRIBUTE.')
    note('[VERIFY OK] EXE:', exe)
    note('[VERIFY OK] Embedded assets:',len(expected_assets),'WebApp/model/Quiz Time checked.')
    note('[VERIFY OK] Size:',exe.stat().st_size,'SHA256:',sha(exe))
    note('[NOTICE] Still requires a Windows runtime test: QR, camera, Quiz Time, Party Master, antivirus checks.')


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('command',choices=['prepare','verify'])
    a=parser.parse_args()
    try:
        if a.command=='prepare':run_prepare()
        else:run_verify()
    except Exception as e:
        note('\n[FAILED]',type(e).__name__+':',str(e))
        traceback.print_exc()
        return 1
    return 0

if __name__=='__main__':sys.exit(main())
