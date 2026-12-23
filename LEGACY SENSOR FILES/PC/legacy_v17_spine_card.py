"""Experimental in-card Spine avatar playback for Legacy Sensor 1.7.0 Beta.

The Locker Room gallery always uses static art. This viewer is used *only* in
selected Player Cards, never in thumbnails, and never in a separate dialog.
Assets are extracted read-only from the user's original NOWE ASSESTY.zip and
served over 127.0.0.1. Spine Web Player is loaded from unpkg for local tests;
verify runtime/art licences before redistribution.
"""
from __future__ import annotations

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

from legacy_v17_spine_preview import prepare_spine_rig, SpinePreviewError

_APPROVED = re.compile(r'^/(?:card\.html|rig\.skel|rig\.atlas|[A-Za-z0-9_.-]+\.png)$')


class _CardFiles(SimpleHTTPRequestHandler):
    def __init__(self, *args, directory=None, **kwargs):
        super().__init__(*args, directory=directory, **kwargs)

    def log_message(self, format, *args):
        pass

    def do_GET(self):
        from urllib.parse import unquote, urlsplit
        path = unquote(urlsplit(self.path).path)
        if not _APPROVED.fullmatch(path):
            self.send_error(404)
            return
        super().do_GET()

    def do_POST(self):
        self.send_error(405)

    def end_headers(self):
        self.send_header('Cache-Control', 'no-store, max-age=0')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'self' 'unsafe-inline' https://unpkg.com; style-src 'self' 'unsafe-inline' https://unpkg.com; connect-src 'self'; img-src 'self' data: blob:; font-src 'self' data:; object-src 'none'; base-uri 'none'; form-action 'none'")
        super().end_headers()


def _asset_png(catalog, source, target_dir, dest):
    if not source:
        return False
    try:
        if os.path.isfile(source):
            size = os.path.getsize(source)
            if not (0 < size <= 16 * 1024 * 1024):
                return False
            raw = Path(source).read_bytes()
        else:
            if not catalog.zip:
                return False
            info = catalog.zip.getinfo(source)
            if not (0 < info.file_size <= 16 * 1024 * 1024):
                return False
            raw = catalog.zip.read(info)
        if not raw.startswith(b'\x89PNG\r\n\x1a\n'):
            return False
        (Path(target_dir) / dest).write_bytes(raw)
        return True
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return False


def _safe_text(value, max_length=50):
    return html.escape(str(value or '')[:max_length], quote=True)


def _card_html(info, metadata, has_bg, has_border, has_badge, has_fallback):
    ver = '4.2' if info['version'].startswith('4.2.') else '4.0'
    # Runtime API differs: Spine 4.0 uses binaryUrl/atlasUrl;
    # 4.2 uses skeleton/atlas for binary .skel and .atlas URL files.
    player_js = f'https://unpkg.com/@esotericsoftware/spine-player@{ver}.*/dist/iife/spine-player.min.js'
    player_css = f'https://unpkg.com/@esotericsoftware/spine-player@{ver}.*/dist/spine-player.min.css'
    nick = _safe_text(metadata.get('nickname', 'Legacy Dancer'), 24)
    title = _safe_text(metadata.get('title', 'Legacy Dancer!'), 34)
    lvl = _safe_text(metadata.get('level', 1), 4)
    skin = info.get('skin', 'Base')
    character = info.get('character','')
    if character and skin.startswith(character+'_'):
        skin = skin[len(character)+1:]
    if skin != 'Base' and skin.encode('utf-8') not in Path(info['directory'], 'rig.skel').read_bytes():
        skin = 'Base'
    skin_cfg = ('skin:' + json.dumps(skin) + ',') if skin and skin != 'Base' else ''
    asset_cfg = ("binaryUrl:'rig.skel',atlasUrl:'rig.atlas'," if ver == '4.0'
                 else "skeleton:'rig.skel',atlas:'rig.atlas',")
    fallback = '<img id="fallback" src="fallback.png" alt="" />' if has_fallback else ''
    bg = '<img id="bg" src="background.png" alt="" />' if has_bg else ''
    border = '<img id="border" src="border.png" alt="" />' if has_border else ''
    badge = '<img id="badge" src="badge.png" alt="" />' if has_badge else ''
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<meta name="referrer" content="no-referrer" />
<link rel="stylesheet" href="{player_css}" />
<style>
*{{box-sizing:border-box}}html,body{{width:100%;height:100%;padding:0;margin:0;overflow:hidden;background:transparent;}}
#card{{position:relative;width:100%;height:100%;overflow:hidden;border-radius:7.5%;background:linear-gradient(150deg,#bd3fd7 0%,#673cbb 44%,#22125a 100%);font-family:'Segoe UI',Arial,sans-serif;color:white;isolation:isolate;}}
#bg{{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;z-index:0}}
#fallback{{position:absolute;top:3%;left:3%;width:94%;height:80%;object-fit:contain;z-index:1}}
#player{{position:absolute;inset:2% 3% 13% 3%;z-index:2;pointer-events:none;opacity:0;transition:opacity .2s ease;}}
#player .spine-player{{background:transparent!important}}#player canvas{{background:transparent!important}}
#shade{{position:absolute;left:0;right:0;bottom:0;height:38%;z-index:3;background:linear-gradient(to bottom,transparent,rgba(15,6,35,.45) 32%,rgba(15,6,35,.96) 100%);pointer-events:none}}
#border{{position:absolute;inset:0;width:100%;height:100%;object-fit:fill;pointer-events:none;z-index:4;}}
#badge{{position:absolute;right:4%;bottom:10%;width:24%;height:17%;object-fit:contain;pointer-events:none;z-index:5;}}
#level{{position:absolute;top:2.4%;left:3.6%;padding:2% 3%;font-size:clamp(10px,3.1cqw,15px);border:2px solid #ffc7eb;border-radius:10px;background:rgba(53,20,107,.82);font-weight:900;z-index:6;white-space:nowrap;}}
#foot{{position:absolute;left:5%;right:5%;bottom:4%;height:13%;display:flex;align-items:center;justify-content:center;flex-direction:column;z-index:7;text-shadow:0 2px 5px #160622;}}
#nick{{font-size:clamp(11px,6cqw,21px);font-weight:900;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:100%;}}
#title{{font-size:clamp(9px,3.4cqw,13px);font-weight:650;color:#ffe2f6;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:100%;}}
#status{{position:absolute;left:5%;right:5%;top:45%;text-align:center;color:#ffdaf0;font-size:10px;z-index:8;opacity:.92;text-shadow:0 1px 3px #231044}}
#card{{container-type:inline-size}}
</style></head><body><div id="card">{bg}{fallback}<div id="player"></div><div id="shade"></div>{border}{badge}
<div id="level">LVL {lvl}</div><div id="foot"><div id="nick">{nick}</div><div id="title">{title}</div></div><div id="status">Loading animation…</div></div>
<script>
window.legacySpineStatus='loading';
window.legacySpineError='';
window.legacySpineFrames=0;
window.updateCardMeta = function(nick,title,level) {{
 document.getElementById('nick').textContent=String(nick).slice(0,24);
 document.getElementById('title').textContent=String(title).slice(0,34);
 document.getElementById('level').textContent='LVL '+String(level);
}};
function fail(msg) {{
 window.legacySpineStatus='failed';window.legacySpineError=String(msg).slice(0,250);
 const el=document.getElementById('status');el.textContent='Static preview';el.title=String(msg);
 document.getElementById('player').style.opacity='0';
 document.getElementById('fallback')?.style.setProperty('opacity','1');
}}
function start() {{
 if(!window.spine || !window.spine.SpinePlayer){{fail('Spine Player unavailable');return}}
 try{{
  const config={{{asset_cfg}{skin_cfg}
   alpha:true,backgroundColor:'#00000000',showControls:false,showLoading:false,
   preserveDrawingBuffer:false,
   success:function(player){{
    const animations=player.skeleton?.data?.animations || [];
    let anim=animations.find(a=>/idle|rest|stand|breath|loop/i.test(a.name)) || animations[0];
    if(!anim){{fail('Skeleton contains no playable animations');return;}}
    player.setAnimation(anim.name,true);
    window.legacySpineStatus='playing';
    document.getElementById('player').style.opacity='1';
    document.getElementById('fallback')?.style.setProperty('opacity','0');
    document.getElementById('status').style.display='none';
   }},
   frame:function(player,delta){{
    if(window.legacySpineStatus==='playing'){{
     window.legacySpineFrames++;
     if(window.legacySpineFrames>=3)window.legacySpineStatus='ready';
    }}
   }},
   error:function(player,msg){{fail(msg)}}
  }};
  window.legacySpinePlayer=new spine.SpinePlayer('player',config);
 }}catch(e){{fail(e?.message||e)}}
}}
</script>
<script src="{player_js}" onload="start()" onerror="fail('CDN runtime unavailable')"></script>
</body></html>'''


class CardSession:
    """One localhost server per selected card; shut down when page is hidden."""
    def __init__(self, catalog, avatar_path, assets, metadata):
        self.folder = tempfile.mkdtemp(prefix='legacy_spine_card_')
        self.server = None
        self.thread = None
        try:
            info = prepare_spine_rig(catalog.path, avatar_path, self.folder)
            has_bg = _asset_png(catalog, assets.get('background'), self.folder, 'background.png')
            has_border = _asset_png(catalog, assets.get('border'), self.folder, 'border.png')
            has_badge = _asset_png(catalog, assets.get('badge'), self.folder, 'badge.png')
            has_fallback = _asset_png(catalog, avatar_path, self.folder, 'fallback.png')
            Path(self.folder, 'card.html').write_text(
                _card_html(info, metadata, has_bg, has_border, has_badge, has_fallback),
                encoding='utf-8',
            )
            handler = partial(_CardFiles, directory=self.folder)
            self.server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
            self.thread = threading.Thread(target=self.server.serve_forever, daemon=True,
                                           name='LegacySpineCard')
            self.thread.start()
            self.url = f'http://127.0.0.1:{self.server.server_port}/card.html'
            self.info = info
        except Exception:
            self.close()
            raise

    def close(self):
        srv, self.server = self.server, None
        folder, self.folder = self.folder, None
        if srv:
            # Don't block the UI thread in shutdown(); only loopback requests.
            def cleanup():
                try: srv.shutdown(); srv.server_close()
                finally:
                    if folder: shutil.rmtree(folder, ignore_errors=True)
            threading.Thread(target=cleanup, daemon=True, name='LegacySpineCleanup').start()
        elif folder:
            shutil.rmtree(folder, ignore_errors=True)


def embedded_available():
    try:
        from PySide6.QtWebEngineWidgets import QWebEngineView
        return True
    except ImportError:
        return False
