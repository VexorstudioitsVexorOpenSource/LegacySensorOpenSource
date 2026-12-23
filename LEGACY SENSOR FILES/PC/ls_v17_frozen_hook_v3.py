# LS_FROZEN_V3_RUNTIME - PyInstaller hook; NO tracking/scoring edits.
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
        with (_user/'LS_V17_BUILD_V3_STARTUP.log').open('a',encoding='utf8') as _f:
            import datetime
            _f.write(datetime.datetime.now().isoformat()+' | V3 onefile | exe='+sys.executable+' | bundle='+str(_bundle)+' | assets='+str((_bundle/'assets').exists())+' | webapp='+str((_bundle/'phone_sensor_webapp'/'webapp.html').exists())+'\n')
    except Exception:pass
