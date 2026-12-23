# Legacy Sensor v1.7.0 Beta / V4 local phone bridge bootstrap.
# The original phone_sensor_module owns all pose, tracking, scoring and bot logic.
# This module changes only initialization, HTTPS key storage, logging, and startup checks.
from __future__ import annotations
import asyncio
import datetime as _dt
import json
import os
from pathlib import Path
import socket
import ssl
import threading
import time
import traceback
import urllib.request

LOG_ROOT = Path(os.environ.get('LOCALAPPDATA') or (Path.home() / '.local' / 'share')) / 'LegacySensorByItsVexor'
LOG_FILE = LOG_ROOT / 'LS_V4_PHONE_BRIDGE.log'

def _log(msg, err=None):
    try:
        LOG_ROOT.mkdir(parents=True, exist_ok=True)
        line = f'[{_dt.datetime.now().isoformat(timespec="seconds")}] {msg}'
        if err is not None:
            line += '\n' + ''.join(traceback.format_exception(type(err), err, err.__traceback__))
        with LOG_FILE.open('a', encoding='utf-8') as fh:
            fh.write(line+'\n')
        print('[LS PHONE V4]', msg, flush=True)
    except Exception:
        pass

def report_error(msg, error=None):
    _log(msg, error)

try:
    import phone_sensor_module as _phone
    _phone.WEBAPP_REMOTE_URL = ''  # local network; never redirect to an old GitHub Pages build
    _OriginalPhoneSensorService = _phone.PhoneSensorService
except Exception as _error:
    _log('Import of phone_sensor_module failed', _error)
    raise


def _port_bound(port):
    try:
        with socket.create_connection(('127.0.0.1', int(port)), timeout=0.35):
            return True
    except OSError:
        return False


class ReliablePhoneSensorService(_OriginalPhoneSensorService):
    """Original PhoneSensorService with reliable localhost bootstrap and usable diagnostics.

    Original websocket routes, pose bridges, Party Master API and bot logic are unchanged.
    """
    def __init__(self, web_root):
        root = Path(web_root).resolve()
        if not (root / 'webapp.html').is_file():
            error = FileNotFoundError(f'Local WebApp missing: {root / "webapp.html"}')
            _log('WebApp HTML is missing from bundled resources', error)
            raise error
        _log(f'Initializing local bridge: web_root={root}')
        try:
            super().__init__(str(root))
        except Exception as exc:
            _log('PhoneSensorService initializer failed', exc)
            raise
        # In PyInstaller --onefile the bundled _MEIPASS folder is temporary.
        # Keep keys/certificates in user-writable LOCALAPPDATA, never inside the EXE.
        private_dir = LOG_ROOT / 'phone_https'
        private_dir.mkdir(parents=True, exist_ok=True)
        self.cert = str(private_dir / 'phone_cert.pem')
        self.key = str(private_dir / 'phone_key.pem')
        self.ts_host = None
        self.tailscale_ip = None
        self._v4_http_error = None
        self._v4_ws_error = None
        self._v4_http_running = False
        self._v4_ws_running = False
        self.ws_server = None

    async def _ws_main(self):
        # Original websocket handler and payloads remain unchanged. This small
        # bootstrap tracks the listener so readiness requires no dummy handshake.
        import websockets
        self.ws_loop = asyncio.get_running_loop()
        context = self._make_ssl_ctx()
        async with websockets.serve(self._ws_handler, '0.0.0.0', self.ws_port,
                                    max_size=4*2**20, ping_interval=10,
                                    ping_timeout=10, ssl=context) as server:
            self.ws_server = server
            try:
                while not self._stopped.is_set():
                    await asyncio.sleep(.25)
            finally:
                self.ws_server = None

    def _run_http(self):
        try:
            self._http_loop()  # retains original HTTPS endpoints and web content
        except BaseException as exc:
            self._v4_http_error = exc
            _log('HTTPS web server thread failed', exc)

    def _run_ws(self):
        try:
            self._ws_loop_thread()  # retains original WebSocket protocol
        except BaseException as exc:
            self._v4_ws_error = exc
            _log('WebSocket server thread failed', exc)

    def start(self):
        if getattr(self, '_started', False):
            if self.http_thread and self.http_thread.is_alive() and self.httpd is not None \
                    and self.ws_thread and self.ws_thread.is_alive():
                return self.phone_service_url
            self._started = False
            raise RuntimeError('Previous phone server threads stopped. Close Legacy Sensor before restarting the bridge; see LS_V4_PHONE_BRIDGE.log')
        _log(f'Start requested, HTTPS={self.http_port}, WSS={self.ws_port}, IP={self.ip}')
        # A stale app can occupy 8766/8765. Do not silently connect to another app.
        for port in (self.http_port, self.ws_port):
            if _port_bound(port):
                error = OSError(f'Port {port} is already in use. Close old Legacy Sensor/Python processes and retry.')
                _log('Start blocked by occupied port', error)
                raise error
        self._stopped.clear()
        self.tailscale_ip = None
        self.ts_host = None
        # No Tailscale lookups, certificates, or external redirection.
        try:
            self._ensure_cert()
            # Confirm both SSL chains load before spawning threads.
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.load_cert_chain(self.cert, self.key)
        except Exception as exc:
            _log('Cannot create/load HTTPS certificate', exc)
            raise RuntimeError(f'Local HTTPS setup failed: {exc}') from exc
        self._v4_http_error = self._v4_ws_error = None
        self.http_thread = threading.Thread(target=self._run_http, name='LegacyV4-HTTPS', daemon=True)
        self.ws_thread = threading.Thread(target=self._run_ws, name='LegacyV4-WSS', daemon=True)
        self.http_thread.start()
        self.ws_thread.start()
        deadline = time.monotonic() + 6.0
        while time.monotonic() < deadline:
            if self._v4_http_error is not None:
                raise RuntimeError(f'HTTPS server failed: {self._v4_http_error}') from self._v4_http_error
            if self._v4_ws_error is not None:
                raise RuntimeError(f'WebSocket server failed: {self._v4_ws_error}') from self._v4_ws_error
            http_ok = self.httpd is not None and self.http_thread.is_alive()
            ws_ok = self.ws_server is not None and self.ws_thread.is_alive()
            if http_ok and ws_ok:
                break
            time.sleep(0.08)
        else:
            msg = f'Phone bridge did not become ready. HTTPS={self.httpd is not None}, WSS={self.ws_server is not None}'
            _log(msg)
            raise RuntimeError(msg)
        # An actual local TLS request catches stalled handlers and cert issues.
        try:
            insecure_local = ssl._create_unverified_context()
            with urllib.request.urlopen(f'https://127.0.0.1:{self.http_port}/status', timeout=3, context=insecure_local) as rsp:
                status = json.load(rsp)
                if not status.get('ok'):
                    raise RuntimeError('Local /status endpoint did not return ok')
        except Exception as exc:
            _log('HTTPS localhost self-test failed', exc)
            raise RuntimeError(f'HTTPS self-test failed: {exc}') from exc
        self.phone_service_url = (
            f'https://{self.ip}:{self.http_port}/webapp.html?bridge={self.ip}'
            f'&bridgePort={self.ws_port}&httpPort={self.http_port}'
        )
        threading.Thread(target=self._reaper_loop, name='LegacyV4-Reaper', daemon=True).start()
        self._started = True
        _log('READY: local WebApp + WSS reachable; Party Master API available')
        return self.phone_service_url
