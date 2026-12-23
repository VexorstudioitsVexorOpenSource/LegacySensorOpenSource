"""Legacy Sensor v1.7.0 BETA — experimental, local-only Spine preview.

This module does not contain or distribute the Spine runtime or third-party art.
It extracts one chosen rig from the user's *own* NOWE ASSESTY.zip into a
private temporary directory and serves only those files over loopback.
Spine Player 4.0/4.2 is fetched from the upstream CDN by the preview webpage.
The user is responsible for permission to use the art and runtime.

Note: Skeleton exports may still be incompatible. UI shows any load errors.
The in-card renderer imports prepare_spine_rig() from this module.
"""
from __future__ import annotations

import atexit
import html
import json
import os
import re
import shutil
import tempfile
import threading
import zipfile
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

_VERSION_RE = re.compile(rb"\b(4\.[012])\.[0-9]{1,3}\b")
_PAGE_RE = re.compile(r"^[A-Za-z0-9][^\r\n\\/:]*\.png$", re.I)
_VALID_PATH = re.compile(r"^avatary/([A-Za-z0-9_-]+)/StaticTextures/([A-Za-z0-9_-]+)_DancerCard\.png$")
_SERVERS = []


class _OnlyPreviewFiles(SimpleHTTPRequestHandler):
    """Simple HTTP server exposing only selected converted rig files."""
    def __init__(self, *args, directory=None, **kwargs):
        super().__init__(*args, directory=directory, **kwargs)

    def log_message(self, format, *args):
        # No personal data, web history or tokens in logs.
        pass

    def do_GET(self):
        from urllib.parse import unquote, urlsplit
        path = unquote(urlsplit(self.path).path)
        allowed = path == '/' or path in ('/index.html', '/rig.skel', '/rig.atlas')
        allowed |= bool(re.fullmatch(r'/[A-Za-z0-9_.-]+\.png', path))
        if not allowed:
            self.send_error(404)
            return
        return super().do_GET()

    def do_POST(self):
        self.send_error(405)

    def end_headers(self):
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        super().end_headers()


class SpinePreviewError(RuntimeError):
    pass


def _build_html(character: str, version: str, page_count: int, preferred_skin: str = "Base"):
    major = '4.2' if version.startswith('4.2') else '4.0'
    script = ('https://unpkg.com/@esotericsoftware/spine-player@'
              + major + '.*/dist/iife/spine-player.min.js')
    css = ('https://unpkg.com/@esotericsoftware/spine-player@'
           + major + '.*/dist/spine-player.min.css')
    title = html.escape(character, quote=True)
    skin_label = html.escape(preferred_skin, quote=True)
    skin_js = ("skin:" + json.dumps(preferred_skin) + ",") if preferred_skin and preferred_skin != "Base" else ""
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>Legacy Sensor — {title} • Spine preview</title>
<link rel="stylesheet" href="{css}">
<style>
*{{box-sizing:border-box}}body{{margin:0;background:radial-gradient(circle at 20% 10%,#6632a7 0%,#251044 55%,#140d31 100%);color:#fff;font:14px Segoe UI,Arial,sans-serif}}
main{{max-width:890px;margin:24px auto;padding:18px}}.heading{{display:flex;justify-content:space-between;gap:16px;flex-wrap:wrap;align-items:center}}
h1{{margin:2px 0 8px;font-size:25px}}p{{color:#e3c4f7;line-height:1.5}}small{{color:#bda9d7}}.chip{{display:inline-block;background:#662c98;padding:7px 13px;border-radius:20px}}
#player{{height: min(72vh,670px);min-height:360px;background:rgba(32,10,64,.78);border:1px solid #b16ae0;border-radius:24px;overflow:hidden;box-shadow:0 15px 38px #0004}}
#error{{white-space:pre-wrap;color:#ffbdd8;margin:12px 0}}a{{color:#ff9bd6}}button{{background:#ad50df;color:white;border:0;border-radius:9px;padding:8px 13px;cursor:pointer}}
</style></head><body><main>
<div class="heading"><div><div class="chip">✦ LOCAL ANIMATED PREVIEW</div><h1>{title}</h1></div><small>Spine {version} · {page_count} texture(s) · {skin_label}</small></div>
<p>This experimental player loads your original local skeleton. It requires an internet connection for the Spine Player runtime. Nothing is uploaded to a server. Use the player controls to switch animations and skins.</p>
<div id="player"></div><div id="error" role="alert">Loading the renderer…</div>
<p><small>This viewer is for local development only. Check the Spine runtime licence and your artwork rights before releasing any bundled player.</small></p>
</main><script>
function fail(msg){{document.getElementById('error').textContent=String(msg);}}
function start(){{
  if(!window.spine || !window.spine.SpinePlayer){{fail('Spine Player runtime could not load. Check your internet access or the browser console.');return;}}
  try{{
    new spine.SpinePlayer('player',{{
      skeleton:'rig.skel',atlas:'rig.atlas',
      {skin_js}
      showControls:true,showLoading:true,
      alpha:true,
      backgroundColor:'#241044',
      success:function(player){{fail('Animation ready! Choose an animation using the controls.');}},
      error:function(player,msg){{fail('Renderer error: '+msg);}}
    }});
  }}catch(e){{fail('Could not initialize Spine: '+(e && e.message || e));}}
}}
</script><script src="{script}" onload="start()" onerror="fail('Unable to load Spine Player {major} from CDN. Internet access is needed for this experimental preview.')"></script>
</body></html>'''


def prepare_spine_rig(zip_path: str, asset_path: str, destination: str) -> dict:
    """Extract only selected rig + atlas pages into an already private directory."""
    match = _VALID_PATH.fullmatch(asset_path or '')
    if not match:
        raise SpinePreviewError('Select an avatar from Avatars or Avatar styles.')
    character, skin = match.groups()
    if not os.path.isfile(zip_path):
        raise SpinePreviewError('NOWE ASSESTY.zip was not found next to the app.')
    with zipfile.ZipFile(zip_path, 'r') as z:
        files = set(z.namelist())
        prefix = 'avatary/' + character + '/'
        rig_candidates = sorted(n for n in files if n.startswith(prefix+'SpineSkeleton/') and n.endswith('.skel.avataranim'))
        atlas_candidates = sorted(n for n in files if n.startswith(prefix+'SpineSkeleton/') and n.endswith('.avataratlas'))
        if not rig_candidates or not atlas_candidates:
            raise SpinePreviewError('No Spine rig found for this avatar; a static image will remain visible.')
        skeleton = z.read(rig_candidates[0])
        version_match = _VERSION_RE.search(skeleton[:96])
        if not version_match:
            raise SpinePreviewError('Unknown binary Spine format. Cannot choose a safe matching player.')
        version = version_match.group(0).decode('ascii')
        if not version.startswith(('4.0.','4.2.')):
            raise SpinePreviewError('This avatar uses unsupported Spine version '+version)
        # These game exports use CRLF. On Windows Path.write_text() with its
        # default newline translation would turn each CRLF into CR-CR-LF.
        # The Spine atlas parser can treat the stray CR as an empty line,
        # then mistake `size:`, `filter:` and region names for PNG pages.
        # Normalise *before* parsing, and write UTF-8 bytes to avoid a
        # second platform-dependent newline translation.
        atlas = z.read(atlas_candidates[0]).decode('utf-8-sig')
        atlas = atlas.replace('\r\n', '\n').replace('\r', '\n')
        # A few user-supplied atlas pages have a different filename case from
        # the PNG in the ZIP (eg Lyra_Base.png vs lyra_Base.png). Resolve only
        # unambiguous case-insensitive matches *inside this same rig folder*.
        # Never substitute a different skin's atlas: packed UV rectangles need
        # its exact texture page, not a similarly named thumbnail.
        pages = list(dict.fromkeys(line.strip() for line in atlas.splitlines()
                                   if _PAGE_RE.fullmatch(line.strip())))
        if not pages:
            raise SpinePreviewError('No texture pages found in the Spine atlas.')
        if len(pages) > 16:
            raise SpinePreviewError('Unusually large atlas (over 16 pages). Refusing to extract.')
        atlas_pngs = [n for n in files if n.startswith(prefix+'SpineAtlas/')
                      and n.lower().endswith('.png')]
        casefold_lookup = {}
        for n in atlas_pngs:
            casefold_lookup.setdefault(n.casefold(), []).append(n)
        source_pages = {}
        missing = []
        for p in pages:
            expected = prefix+'SpineAtlas/'+p
            matches = casefold_lookup.get(expected.casefold(), [])
            if expected in files:
                source_pages[p] = expected
            elif len(matches) == 1:
                source_pages[p] = matches[0]
            else:
                # Some single-page game exports have renamed the packed Base
                # atlas texture from <character>.png to <character>_Base.png.
                # This is a constrained SAME-RIG mapping, not a substitution
                # of an unrelated costume. Never try this for explicitly
                # named variant pages like *_Tennis.png or *_GoldDandy.png.
                if p.casefold() == (character + '.png').casefold():
                    replacement = prefix+'SpineAtlas/'+character+'_Base.png'
                    aliases = casefold_lookup.get(replacement.casefold(), [])
                    if len(aliases) == 1:
                        source_pages[p] = aliases[0]
                        if os.environ.get('LEGACY_SPINE_DEBUG') == '1':
                            print('[Legacy Spine] Matching same-character Base texture: '
                                  + p + ' -> ' + aliases[0].rsplit('/', 1)[-1],
                                  flush=True)
                        continue
                missing.append(p)
        if missing:
            raise SpinePreviewError('Missing original SpineAtlas textures for '
                                    +character+': '+', '.join(missing[:4])
                                    +'. These exact atlas images are absent from NOWE ASSESTY.zip; '
                                    'the matching variant atlas image is required; keeping the static card.')

        # The supplied PNG atlases are frequently downscaled (eg a 3410px
        # original atlas stored as a 512px preview). Keeping original bounds
        # with the downscaled image gives invalid texture coordinates, so
        # rescale the atlas page size and region rectangles to the actual PNG.
        # Spine's attachment/animation data stays untouched.
        page_sizes = {}
        image_data = {}
        for page, source in source_pages.items():
            data = z.read(source)
            if len(data) < 24 or not data.startswith(b'\x89PNG\r\n\x1a\n'):
                raise SpinePreviewError('Invalid PNG atlas page for '+character+': '+page)
            import struct
            width, height = struct.unpack('>II', data[16:24])
            if not (0 < width <= 8192 and 0 < height <= 8192):
                raise SpinePreviewError('Unsupported texture dimensions in '+page)
            page_sizes[page] = (width, height)
            image_data[page] = data
        fixed_lines = []
        active_page = None
        sx = sy = 1.0
        resized_pages = []
        for line in atlas.splitlines():
            item = line.strip()
            if item in page_sizes:
                active_page = item
                sx = sy = 1.0
                fixed_lines.append(line)
                continue
            if active_page and item.startswith('size:'):
                values = [v.strip() for v in item[5:].split(',')]
                if len(values) != 2 or any(not v.isdigit() for v in values):
                    raise SpinePreviewError('Unexpected atlas size syntax in '+character)
                original_w, original_h = map(int, values)
                target_w, target_h = page_sizes[active_page]
                if original_w < 1 or original_h < 1:
                    raise SpinePreviewError('Invalid atlas dimensions in '+character)
                sx, sy = target_w/original_w, target_h/original_h
                if (original_w,original_h) != (target_w,target_h):
                    resized_pages.append((active_page,(original_w,original_h),(target_w,target_h)))
                fixed_lines.append('size:'+str(target_w)+','+str(target_h))
                continue
            if active_page and item.startswith('bounds:'):
                values = [v.strip() for v in item[7:].split(',')]
                if len(values)!=4 or any(not re.fullmatch(r'\d+',v) for v in values):
                    raise SpinePreviewError('Unexpected atlas bounds syntax in '+character)
                x,y,w,h=map(int,values)
                # Respect UV coordinates and never collapse a small region.
                vals=[round(x*sx),round(y*sy),max(1,round(w*sx)),max(1,round(h*sy))]
                fixed_lines.append('bounds:'+','.join(str(v) for v in vals))
                continue
            fixed_lines.append(line)
        repaired_atlas='\n'.join(fixed_lines)+'\n'
        output = Path(destination)
        output.mkdir(mode=0o700,parents=True,exist_ok=True)
        (output/'rig.skel').write_bytes(skeleton)
        (output/'rig.atlas').write_bytes(repaired_atlas.encode('utf-8'))
        for page, data in image_data.items():
            (output/page).write_bytes(data)
        wanted_skin = skin[len(character)+1:] if skin.startswith(character+'_') else 'Base'
        # Only request an alternate skin if it is present in this skeleton file.
        if wanted_skin != 'Base' and wanted_skin.encode('utf-8') not in skeleton:
            wanted_skin = 'Base'
        (output/'index.html').write_text(_build_html(character,version,len(pages),wanted_skin),encoding='utf-8')
    return {'character':character,'skin':skin,'version':version,'pages':pages,'directory':str(output), 'resized_pages':resized_pages}


def _cleanup():
    for server, thread, folder in _SERVERS:
        try:server.shutdown();server.server_close()
        except Exception:pass
        try:shutil.rmtree(folder,ignore_errors=True)
        except Exception:pass

atexit.register(_cleanup)


def make_preview_url(zip_path: str, selected_asset_path: str) -> tuple[str, dict]:
    """Start a localhost-only viewer with one user's selected rig."""
    folder=tempfile.mkdtemp(prefix='legacy_spine_',dir=None)
    try:
        info=prepare_spine_rig(zip_path,selected_asset_path,folder)
        handler=partial(_OnlyPreviewFiles,directory=folder)
        server=ThreadingHTTPServer(('127.0.0.1',0),handler)
        thread=threading.Thread(target=server.serve_forever,name='LegacySpinePreview',daemon=True)
        thread.start()
        _SERVERS.append((server,thread,folder))
        return f'http://127.0.0.1:{server.server_port}/index.html', info
    except Exception:
        shutil.rmtree(folder,ignore_errors=True)
        raise


def open_animation(host, catalog, profile_provider):
    """Show local WebGL playback in a Qt dialog, or the user's browser if WebEngine missing."""
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import QMessageBox, QDialog, QVBoxLayout, QLabel
    profile=profile_provider()
    from legacy_v17_studio import chosen
    path=chosen(profile,'Avatars',catalog)
    if not path or not catalog.has_rig(path):
        QMessageBox.information(host,'Animated Avatar','Select an avatar with Spine animation data first.')
        return
    try:
        url, info = make_preview_url(catalog.path, path)
    except (SpinePreviewError, OSError, zipfile.BadZipFile) as exc:
        QMessageBox.warning(host,'Spine Preview',str(exc))
        return
    try:
        from PySide6.QtWebEngineWidgets import QWebEngineView
    except ImportError:
        QDesktopServices.openUrl(QUrl(url))
        QMessageBox.information(host,'Spine Preview','The animated preview was opened in your browser. Install PySide6-WebEngine to show it inside Legacy Sensor. It requires internet access to load the Spine Player runtime.')
        return
    dialog=QDialog(host)
    dialog.setWindowTitle('Legacy Sensor • Animated avatar — '+info['character'])
    dialog.resize(770,700)
    dialog.setStyleSheet('background:#20113C;color:#FFF3FF;')
    layout=QVBoxLayout(dialog)
    view=QWebEngineView(dialog)
    layout.addWidget(view,1)
    view.load(QUrl(url))
    dialog.exec()
