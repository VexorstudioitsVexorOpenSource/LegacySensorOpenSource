#!/usr/bin/env python3
"""Legacy Sensor V1.7.0: frozen runtime + WebApp + Party Master recovery.
Runs ONLY in user's CURRENT working project. No tracking, camera, scoring or profile edits.
"""
from __future__ import annotations
import ast
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import traceback
import urllib.parse
import zipfile

ROOT=Path(__file__).resolve().parent
PAYLOAD=ROOT/'LS_V2_RESOURCES'
APP='LegacySensor_v1_7_0_BETA_PHONE_SENSOR.py'
SPEC='Legacy_Sensor_v1_7_0_BETA_ONEFILE.spec'
FIX_SPEC='Legacy_Sensor_v1_7_0_REPAIRED_V2.spec'
EXE='Legacy Sensor by ItsVexor v1.7.0 BETA.exe'
MODEL='models/pose_landmarker_lite.task'
MANIFEST=PAYLOAD/'NEW_ASSETS_MANIFEST.json'
MARK='LS_FROZEN_V2_RUNTIME'
SECRET_SUFFIX={'.key','.pem','.p12','.pfx','.jks','.keystore','.db','.sqlite','.sqlite3','.pyc','.pyo'}
SECRET_NAME={'.env','.env.local','credentials.json','service-account.json','serviceaccount.json','token.json','private_key.json'}
LOG_ROOT=ROOT/'LS_V2_REPORT'
LOG=LOG_ROOT/'repair_report.txt'


def say(*s):
    line=' '.join(map(str,s))
    print(line,flush=True)
    LOG_ROOT.mkdir(exist_ok=True)
    with LOG.open('a',encoding='utf8') as f:f.write(line+'\n')


def cleanzip(n):
    n=n.replace('\\','/')
    p=Path(n)
    if p.is_absolute() or '..' in p.parts or ':' in n or '\0' in n:raise RuntimeError('Unsafe ZIP member '+n)
    return p


def sha(p):
    x=hashlib.sha256()
    with open(p,'rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):x.update(chunk)
    return x.hexdigest()


def safe_text(path):return path.read_text('utf-8-sig')


def backup(path):
    dest=ROOT/'BACKUP_REPAIR_V2'/dt.datetime.now().strftime('%Y%m%d_%H%M%S_%f')/path.relative_to(ROOT)
    dest.parent.mkdir(parents=True,exist_ok=True)
    shutil.copy2(path,dest)
    say('[BACKUP]',dest.relative_to(ROOT))


def atomic(path,content):
    tmp=path.with_suffix(path.suffix+'.v2tmp')
    tmp.write_text(content,encoding='utf8')
    os.replace(tmp,path)


def check_project():
    for f in (APP,SPEC,'RUN_SOURCE_V1_7_0.bat','phone_sensor_module.py','party_master_ui.py'):
        if not (ROOT/f).is_file():raise RuntimeError(f'Missing {f}. Extract package DIRECTLY into your actual LegacyWebcamKinect_v3_2 project (not into a subfolder).')
    for folder in ('assets','phone_sensor_webapp'):
        if not (ROOT/folder).is_dir():raise RuntimeError('Missing folder '+folder)
    say('[SOURCE] Using current project:',ROOT)
    say('[SOURCE] Current app SHA256:',sha(ROOT/APP))


def unzip_missing(filename,base,prefix=''):
    zpath=PAYLOAD/filename
    if not zpath.is_file():raise RuntimeError('Missing patch recovery archive '+str(zpath))
    created=already=0
    with zipfile.ZipFile(zpath) as z:
        for f in z.infolist():
            if f.is_dir():continue
            n=f.filename
            if prefix:
                if not n.startswith(prefix):continue
                n=n[len(prefix):]
            target=base/cleanzip(n)
            if target.suffix.lower() in SECRET_SUFFIX or target.name.lower() in SECRET_NAME:continue
            if target.is_file():already+=1;continue
            target.parent.mkdir(parents=True,exist_ok=True)
            with z.open(f) as src,target.open('xb') as dst:shutil.copyfileobj(src,dst)
            created+=1
    say('[RESTORE]',filename,'added',created,'existing preserved',already)


def check_new_assets():
    root=ROOT/'assets'/'new assest'
    if not root.is_dir():raise RuntimeError('Missing assets\\new assest. Restore your original folder or NOWE ASSESTY.zip before running this.')
    manifest=json.loads(MANIFEST.read_text('utf8'))
    missing=[]
    for rel,size,_crc in manifest:
        p=root/cleanzip(rel)
        if not p.is_file() or p.stat().st_size!=size:missing.append(rel)
    if missing:
        say('[ERROR] Missing new assets samples:',repr(missing[:15]))
        raise RuntimeError(f'{len(missing)} new asset files missing or truncated. This patch does NOT guess / silently substitute other avatars. Restore NOWE ASSESTY.zip.')
    say('[ASSETS] Verified',len(manifest),'new original assets incl avatars / borders / backgrounds')
    return len(manifest)


def check_web_assets():
    # Recover exact W-W6 static resource folders WITHOUT replacing the current WebApp.
    unzip_missing('WEBAPP_RECOVERY.zip',ROOT)
    web=ROOT/'phone_sensor_webapp'
    html=web/'webapp.html'
    if not html.is_file():raise RuntimeError('Current webapp.html missing. Static resources were restored, but the HTML is NOT reconstructed because W6 local profile must be retained.')
    page=safe_text(html)
    # Old page is not a safe substitute for v1.7.0 W6.
    if 'lsw2_assets/webapp_w2.js' not in page or 'lsw6_assets/offline_profile.js' not in page:
        raise RuntimeError('WebApp HTML is older or incomplete (missing W2 gallery or W6 offline script references). Do not build. Restore latest W6 WebApp HTML, NOT LegacySensor-main (8).zip alone.')
    missing=[]
    for url in re.findall(r'(?i)(?:src|href)\s*=\s*[\'\"]([^\'\"]+)[\'\"]',page):
        url=url.split('?',1)[0].split('#',1)[0]
        if not url or url.startswith(('#','data:','mailto:','//','http:','https:','javascript:','/','${')):continue
        url=urllib.parse.unquote(url)
        if '{' in url or '}' in url:continue
        local=web/cleanzip(url)
        if not local.is_file() and not local.is_dir():missing.append(url)
    if missing:raise RuntimeError('Broken local WebApp HTML references: '+repr(missing[:25]))
    for needed in ['lsw2_assets/webapp_w2.js','lsw2_assets/webapp_w2.css','lsw2_assets/catalog.json','lsw4_assets/unified_profile.js','lsw6_assets/offline_profile.js']:
        if not (web/needed).is_file():raise RuntimeError('WebApp missing '+needed)
    say('[WEBAPP] W2 catalog + W4 PC profile + W6 offline scripts available; local HTML references OK.')
    say('[WEBAPP] Service will use local HTML (remote redirect disabled in frozen EXE).')


def check_party():
    main=safe_text(ROOT/APP); mod=safe_text(ROOT/'phone_sensor_module.py'); ui=safe_text(ROOT/'party_master_ui.py')
    def flags(a,b,c):
        service=ast.parse(b)
        cls=next((n for n in service.body if isinstance(n,ast.ClassDef) and n.name=='PhoneSensorService'),None)
        meth={n.name for n in (cls.body if cls else []) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))}
        ui_methods={n.name for n in ast.walk(ast.parse(c)) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))}
        return ('LS_W9_RIVALRY_PRESETS' in b and 'set_bot_difficulty' in meth,
                'LS_W9_RIVALRY_PRESETS' in c and '_on_set_bot_difficulty' in ui_methods and 'bot_difficulty_buttons' in c,
                'LS_W9_PARTY_MUSIC_HANDOFF' in a)
    service_ok,ui_ok,main_ok=flags(main,mod,ui)
    if not (service_ok and ui_ok and main_ok):
        # Patch only the missing W9 components, using EXACT match validation from original W9 script.
        # Never replace a source file that is already W9 or has an unknown, modified implementation.
        import importlib.util
        installer=PAYLOAD/'INSTALL_PARTY_W9.py'
        spec=importlib.util.spec_from_file_location('ls_v2_original_w9_patch',str(installer))
        pmod=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pmod)
        before={'phone_sensor_module.py':mod,'party_master_ui.py':ui,APP:main}
        proposed={}
        for f,ok,fn in [('phone_sensor_module.py',service_ok,pmod.patch_service),
                         ('party_master_ui.py',ui_ok,pmod.patch_party_ui),
                         (APP,main_ok,pmod.patch_main)]:
            if ok:continue
            old=before[f]
            if (f in ('phone_sensor_module.py','party_master_ui.py') and 'LS_W9_RIVALRY_PRESETS' in old) or (f==APP and 'LS_W9_PARTY_MUSIC_HANDOFF' in old):
                raise RuntimeError('W9 marker present but W9 functions missing/inconsistent in '+f+'. Source not changed.')
            try:proposed[f]=fn(old)
            except Exception as e:raise RuntimeError('Current source incompatible with W9 '+f+': '+str(e))
        # Revalidate ALL proposed components, BEFORE writing any file.
        after={f:proposed.get(f,src) for f,src in before.items()}
        if not all(flags(after[APP],after['phone_sensor_module.py'],after['party_master_ui.py'])):
            raise RuntimeError('W9 patch still incomplete after preparation. No source changed.')
        for f in proposed:backup(ROOT/f)
        changed=[]
        try:
            for f,src in proposed.items():
                atomic(ROOT/f,src)
                changed.append(f)
        except Exception:
            for f in changed:atomic(ROOT/f,before[f])
            raise
        say('[PARTY] Repaired incomplete W9 source components:',', '.join(proposed))
        main,mod,ui=after[APP],after['phone_sensor_module.py'],after['party_master_ui.py']
    if 'PartyMasterDialog' not in ui or 'PhoneSensorService' not in main:
        raise RuntimeError('Missing Party Master class or PhoneSensorService integration.')
    for module in ['party_bot_manager.py','party_sensor_monitor.py']:
        if not (ROOT/module).is_file():raise RuntimeError('Party Master missing '+module)
    say('[PARTY] Complete W9 service, difficulty UI and handoff detected.')

def ensure_model():
    model=ROOT/MODEL
    if not model.is_file() or model.stat().st_size<100000:
        base=os.environ.get('LOCALAPPDATA')
        other=(Path(base)/'LegacySensorByItsVexor'/'models'/'pose_landmarker_lite.task') if base else None
        if other and other.is_file() and other.stat().st_size>100000:
            model.parent.mkdir(exist_ok=True,parents=True)
            shutil.copy2(other,model)
    if not model.is_file() or model.stat().st_size<100000:raise RuntimeError('MediaPipe model missing. Restore models/pose_landmarker_lite.task from working installation.')
    say('[MODEL] Verified',model.stat().st_size,'bytes')


def ensure_base_dir():
    p=ROOT/APP
    src=safe_text(p)
    needle='BASE_DIR = os.path.dirname(os.path.abspath(__file__))'
    if needle in src:
        if src.count(needle)!=1:raise RuntimeError('Multiple ambiguous BASE_DIR definitions; stop.')
        before=src
        src=src.replace(needle,'BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))  # LS_V2_PACKAGED_ASSETS',1)
        compile(src,str(p),'exec'); backup(p);atomic(p,src)
        say('[BASE] Patched frozen BASE_DIR safely.')
    elif '_MEIPASS' in src:
        say('[BASE] Frozen asset base is already referenced; source preserved.')
    else:
        say('[WARNING] Unknown BASE_DIR layout, original source preserved. A frozen runtime hook will set working directory.')


def runtime_hook():
    # Source-mode execution remains unchanged. Absolute per-user progress paths are unchanged.
    s='''# LS_FROZEN_V2_RUNTIME - PyInstaller hook; NO tracking/scoring edits.
import os,sys
from pathlib import Path
if getattr(sys,'frozen',False):
    _bundle=Path(getattr(sys,'_MEIPASS',Path(sys.executable).parent)).resolve()
    os.environ['LEGACY_WEBAPP_URL']=''  # this build is offline/local Wi-Fi only
    os.environ['LS_V17_BUNDLED_ROOT']=str(_bundle)
    try:
        os.chdir(str(_bundle))  # Party UI and older styles use relative assets/ paths
    except Exception as _e:pass
    try:
        _user=Path(os.environ.get('LOCALAPPDATA') or Path.home())/'LegacySensorByItsVexor'
        _user.mkdir(parents=True,exist_ok=True)
        with (_user/'LS_V17_BUILD_V2_STARTUP.log').open('a',encoding='utf8') as _f:
            import datetime
            _f.write(datetime.datetime.now().isoformat()+' | V2 onefile | exe='+sys.executable+' | bundle='+str(_bundle)+' | assets='+str((_bundle/'assets').exists())+' | webapp='+str((_bundle/'phone_sensor_webapp'/'webapp.html').exists())+'\\n')
    except Exception:pass
'''
    p=ROOT/'ls_v17_frozen_hook.py'
    if p.exists() and p.read_text('utf8')!=s:
        backup(p)
    atomic(p,s)
    compile(s,str(p),'exec')
    say('[HOOK] Runtime hook installed; frozen cwd -> _MEIPASS; offline localhost WebApp enabled.')


def script_preflight():
    for n in [APP,'phone_sensor_module.py','party_master_ui.py','party_bot_manager.py','party_sensor_monitor.py','legacy_quiz_time.py']:
        p=ROOT/n
        if not p.is_file():raise RuntimeError('Missing runtime Python module: '+n)
        try:compile(safe_text(p),str(p),'exec')
        except SyntaxError as e:raise RuntimeError(f'Python syntax error in {n}: {e}')
    say('[SOURCE] Required UI, Party, Quiz modules compile successfully (static syntax check).')


def spec_prepare():
    source=safe_text(ROOT/SPEC)
    if source.count('a = Analysis(')!=1:raise RuntimeError('Original spec not recognized (Analysis)')
    if not re.search(r'\bdatas\s*=',source):raise RuntimeError('Original spec missing datas')
    if not re.search(r'(?m)\bruntime_hooks\s*=\s*\[\s*\]',source):
        raise RuntimeError('Spec has custom runtime_hooks. No unsafe override attempted; send spec for tailored patch.')
    source=re.sub(r'\bruntime_hooks\s*=\s*\[\s*\]','runtime_hooks=[str(_ls_root / "ls_v17_frozen_hook.py")]',source,count=1)
    pre='''\n# LS_V17_RUNTIME_SPEC_V2: preserve existing source build; recover missing packaged files.\nfrom pathlib import Path as _lsPath\n_ls_root = _lsPath(SPECPATH).resolve()\n_ls_pack_excl = {'__pycache__','.git','build','dist','node_modules','.venv','venv','env'}\n_ls_secret_ext = {'.key','.pem','.p12','.pfx','.jks','.keystore','.sqlite','.db','.pyc','.pyo'}\n_ls_secret_names = {'.env','.env.local','.env.production','serviceaccount.json','credentials.json','token.json','private_key.json'}\n# Append all current resources, preserving relative directory names including 'new assest'.\n_ls_added=0\nfor _ls_folder in ('assets','phone_sensor_webapp','models'):\n    _ls_base = _ls_root/_ls_folder\n    if not _ls_base.is_dir(): raise RuntimeError('Missing resource tree '+_ls_folder)\n    for _ls_f in _ls_base.rglob('*'):\n        if not _ls_f.is_file() or any(part in _ls_pack_excl for part in _ls_f.relative_to(_ls_base).parts): continue\n        if _ls_f.name.lower() in _ls_secret_names or _ls_f.suffix.lower() in _ls_secret_ext:continue\n        _ls_dest = str(_ls_f.parent.relative_to(_ls_root))\n        _ls_tuple = (str(_ls_f),_ls_dest)\n        if _ls_tuple not in datas:\n            datas.append(_ls_tuple);_ls_added+=1\n# If old datas included secrets in assets directory, remove them.\n_ls_clean=[]\nfor _ls_item in datas:\n    _ls_p=_lsPath(_ls_item[0])\n    if _ls_p.name.lower() in _ls_secret_names or _ls_p.suffix.lower() in _ls_secret_ext: continue\n    _ls_clean.append(_ls_item)\ndatas=_ls_clean\nfor _ls_mod in ('party_master_ui','phone_sensor_module','party_bot_manager','party_sensor_monitor','legacy_quiz_time','legacy_profile_w4','legacy_updates_w7'):\n    if (_ls_root/(_ls_mod+'.py')).is_file() and 'hidden' in globals() and _ls_mod not in hidden:hidden.append(_ls_mod)\nprint('[LS V2 SPEC] Extra resource files:',_ls_added)\n# end LS_V17_RUNTIME_SPEC_V2\n'''
    source=source.replace('a = Analysis(',pre+'\na = Analysis(',1)
    compile(source,str(ROOT/FIX_SPEC),'exec')
    atomic(ROOT/FIX_SPEC,source)
    say('[SPEC] Generated',FIX_SPEC,'(original spec kept).')


def prepare():
    LOG_ROOT.mkdir(exist_ok=True)
    LOG.write_text('Legacy Sensor V2 repair report\n'+dt.datetime.now().isoformat()+'\n',encoding='utf8')
    check_project()
    check_new_assets()
    unzip_missing('QUIZ_ASSETS_W8_W82.zip',ROOT/'assets'/'quiztime')
    check_web_assets()
    ensure_model()
    check_party()
    ensure_base_dir()
    script_preflight()
    runtime_hook()
    spec_prepare()
    say('[PREPARED] EXE NOT built yet. Build with included BAT; run Windows runtime tests after building.')


def verify():
    from PyInstaller.archive.readers import CArchiveReader
    exe=ROOT/'dist_v17_repaired'/EXE
    if not exe.is_file():raise RuntimeError('Build did not create expected EXE: '+str(exe))
    names={str(k).replace('\\','/').lower() for k in CArchiveReader(str(exe)).toc}
    required=['assets/quiztime/quiz_time_theme.mp3','phone_sensor_webapp/webapp.html',MODEL,'phone_sensor_webapp/lsw2_assets/webapp_w2.js','phone_sensor_webapp/lsw2_assets/catalog.json','phone_sensor_webapp/lsw4_assets/unified_profile.js','phone_sensor_webapp/lsw6_assets/offline_profile.js']
    assetfolder=ROOT/'assets'/'new assest'
    for folder in ('avatary','Backgrounds','Borders'):
        choices=sorted(p for p in (assetfolder/folder).rglob('*') if p.is_file())
        if not choices:raise RuntimeError('New assets category missing: '+folder)
        required.append(str(choices[0].relative_to(ROOT)).replace('\\','/'))
    absent=[x for x in required if x.lower() not in names]
    expected=0
    missing_assets=[]
    for folder in ('assets','phone_sensor_webapp'):
        for path in (ROOT/folder).rglob('*'):
            if not path.is_file() or path.suffix.lower() in SECRET_SUFFIX or path.name.lower() in SECRET_NAME:continue
            expected+=1
            rel=str(path.relative_to(ROOT)).replace('\\','/').lower()
            if rel not in names:missing_assets.append(rel)
    if absent or missing_assets:
        say('[BUILD FAILED] Missing in EXE:',(absent+missing_assets)[:30])
        raise RuntimeError(f'Missing {len(missing_assets)} asset and WebApp files in compiled EXE. DO NOT DISTRIBUTE.')
    say('[VERIFY OK] Embedded files:',expected,'EXE size MB:',round(exe.stat().st_size/1048576,1))
    say('[VERIFY OK] EXE SHA256:',sha(exe))
    say('[IMPORTANT] Structural check only: manual launch, Player Card, Customize, WebApp QR and Party Master still need Windows testing.')


def diagnose():
    check_project()
    for f in ['phone_sensor_webapp/webapp.html','phone_sensor_webapp/lsw2_assets/catalog.json','phone_sensor_webapp/lsw4_assets/unified_profile.js','phone_sensor_webapp/lsw6_assets/offline_profile.js','assets/new assest/avatary','assets/new assest/Borders','models/pose_landmarker_lite.task']:
        p=ROOT/f;say('[DIAG]',f,'present' if p.exists() else 'MISSING')
    for f in [APP,SPEC,'phone_sensor_module.py','party_master_ui.py']:
        say('[DIAG]',f,'bytes', (ROOT/f).stat().st_size,'sha',sha(ROOT/f))
    for s in ['set_bot_difficulty','LS_W9_RIVALRY_PRESETS']:
        say('[DIAG]',s,'service present?',s in safe_text(ROOT/'phone_sensor_module.py'))
    for s in ['_on_set_bot_difficulty','bot_difficulty_buttons']:
        say('[DIAG]',s,'Party UI present?',s in safe_text(ROOT/'party_master_ui.py'))
    say('[DIAG] Version 2 start log:',str(Path(os.getenv('LOCALAPPDATA') or str(ROOT))/'LegacySensorByItsVexor'/'LS_V17_BUILD_V2_STARTUP.log'))


def main():
    if len(sys.argv)!=2 or sys.argv[1] not in ['prepare','verify','diagnose']:
        print('Usage: python legacy_repair_v2.py prepare|verify|diagnose');return 2
    try:
        {'prepare':prepare,'verify':verify,'diagnose':diagnose}[sys.argv[1]]()
    except Exception as exc:
        say('[STOP]',type(exc).__name__,str(exc))
        traceback.print_exc()
        say('[HELP] Report saved at:',LOG)
        return 1
    return 0

if __name__=='__main__':sys.exit(main())
