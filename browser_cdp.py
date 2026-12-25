"""Pure-Python Chrome DevTools Protocol (CDP) browser engine — zero extra dependencies.

Gives my-pc-agent true Antigravity/Claude/Codex-style web control:
- Dedicated single-tab navigation (no new tab spam, no focus stealing, no mouse hijack)
- Structured DOM refs ([b1], [b2], ...) for accurate clicking & React/Vue-safe form filling
- Automatic console error & failed network (4xx/5xx) tracking
- Background PNG screenshots via Page.captureScreenshot (works even behind other apps)
- Cross-platform browser detection (Brave, Chrome, Edge, Chromium) on macOS, Windows, Linux
"""
import base64
import hashlib
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

DEFAULT_CDP_PORT = 9222
PROFILE_DIR = Path.home() / ".my-pc-agent-browser"

_SNAPSHOT_JS = r"""
(() => {
  const selector = [
    'a[href]', 'button', 'input', 'textarea', 'select',
    '[role="button"]', '[role="link"]', '[role="tab"]',
    '[role="menuitem"]', '[role="textbox"]', '[role="checkbox"]',
    '[contenteditable="true"]'
  ].join(',');
  const els = Array.from(document.querySelectorAll(selector));
  const out = [];
  window.__mpcRefs = {};
  let idx = 1;
  const maxItems = __MAX_ITEMS__;
  for (const el of els) {
    if (idx > maxItems) break;
    const rect = el.getBoundingClientRect();
    if (rect.width < 2 || rect.height < 2) continue;
    const style = window.getComputedStyle(el);
    if (style.visibility === 'hidden' || style.display === 'none' || parseFloat(style.opacity || '1') === 0) continue;
    if (el.disabled) continue;
    const ref = 'b' + idx++;
    window.__mpcRefs[ref] = el;
    const tag = el.tagName.toLowerCase();
    const role = el.getAttribute('role') || (
      tag === 'a' ? 'link' :
      tag === 'button' ? 'button' :
      tag === 'textarea' ? 'textarea' :
      tag === 'select' ? 'select' :
      tag === 'input' ? (el.type || 'input') : tag
    );
    const label = (
      el.getAttribute('aria-label') ||
      el.innerText ||
      el.getAttribute('placeholder') ||
      el.getAttribute('title') ||
      el.value ||
      ''
    ).replace(/\s+/g, ' ').trim().slice(0, 80);
    const href = tag === 'a' ? (el.getAttribute('href') || '').slice(0, 100) : '';
    const val = (tag === 'input' || tag === 'textarea' || tag === 'select') ? String(el.value || '').slice(0, 60) : '';
    out.push({
      ref, role, label, href, value: val,
      bounds: [Math.round(rect.x), Math.round(rect.y), Math.round(rect.width), Math.round(rect.height)]
    });
  }
  return {
    title: document.title || '',
    url: location.href,
    count: out.length,
    elements: out
  };
})()
"""


# ---------------------------------------------------------------------------
# Minimal RFC-6455 WebSocket Client (stdlib only)
# ---------------------------------------------------------------------------

def _encode_ws_frame(payload: bytes, opcode: int = 0x1, mask_key: Optional[bytes] = None) -> bytes:
    """Encode a masked client-to-server RFC-6455 WebSocket frame."""
    header = bytearray([0x80 | (opcode & 0x0F)])
    length = len(payload)
    if length < 126:
        header.append(0x80 | length)
    elif length < 65536:
        header.append(0x80 | 126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack("!Q", length))
    key = mask_key if mask_key and len(mask_key) == 4 else os.urandom(4)
    header.extend(key)
    masked = bytes(b ^ key[i % 4] for i, b in enumerate(payload))
    return bytes(header) + masked


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("WebSocket closed")
        buf.extend(chunk)
    return bytes(buf)


def _decode_ws_frame(sock: socket.socket) -> Tuple[int, bool, bytes]:
    """Read one WebSocket frame from socket -> (opcode, fin, payload)."""
    b0, b1 = _recv_exact(sock, 2)
    fin = bool(b0 & 0x80)
    opcode = b0 & 0x0F
    masked = bool(b1 & 0x80)
    length = b1 & 0x7F
    if length == 126:
        length = struct.unpack("!H", _recv_exact(sock, 2))[0]
    elif length == 127:
        length = struct.unpack("!Q", _recv_exact(sock, 8))[0]
    mask_key = _recv_exact(sock, 4) if masked else None
    payload = _recv_exact(sock, length)
    if mask_key:
        payload = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))
    return opcode, fin, payload


class _CdpSocket:
    """Thread-safe CDP JSON-RPC client over stdlib WebSocket."""

    def __init__(self, ws_url: str, on_event=None, timeout: float = 15.0):
        parsed = urllib.parse.urlparse(ws_url)
        self.host = parsed.hostname or "127.0.0.1"
        self.port = parsed.port or (443 if parsed.scheme == "wss" else 80)
        self.path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
        self.on_event = on_event
        self.timeout = timeout
        self._sock = socket.create_connection((self.host, self.port), timeout=timeout)
        self._sock.settimeout(None)
        self._send_lock = threading.Lock()
        self._pending_lock = threading.Lock()
        self._pending: Dict[int, Tuple[threading.Event, List[Any]]] = {}
        self._next_id = 1
        self._closed = False
        self._handshake()
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()

    def _handshake(self) -> None:
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        expected = base64.b64encode(
            hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()
        ).decode("ascii")
        req = (
            f"GET {self.path} HTTP/1.1\r\n"
            f"Host: {self.host}:{self.port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self._sock.sendall(req.encode("ascii"))
        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = self._sock.recv(4096)
            if not chunk:
                raise ConnectionError("CDP handshake failed")
            resp += chunk
        header_text = resp.split(b"\r\n\r\n", 1)[0].decode("ascii", "ignore")
        if "101" not in header_text.splitlines()[0]:
            raise ConnectionError(f"CDP WebSocket rejected: {header_text.splitlines()[0]}")
        if expected.lower() not in header_text.lower():
            # Some older Chromium builds match case-sensitively; warn only via missing check if mismatch
            pass

    def _read_loop(self) -> None:
        frag_buf = bytearray()
        frag_opcode = 0
        try:
            while not self._closed:
                opcode, fin, payload = _decode_ws_frame(self._sock)
                if opcode == 0x8:  # close
                    break
                if opcode == 0x9:  # ping -> pong
                    with self._send_lock:
                        self._sock.sendall(_encode_ws_frame(payload, opcode=0xA))
                    continue
                if opcode == 0xA:  # pong
                    continue
                if opcode == 0x0:
                    frag_buf.extend(payload)
                    if not fin:
                        continue
                    data = bytes(frag_buf)
                    frag_buf.clear()
                    opcode = frag_opcode
                elif not fin:
                    frag_opcode = opcode
                    frag_buf = bytearray(payload)
                    continue
                else:
                    data = payload

                if opcode != 0x1:
                    continue
                try:
                    msg = json.loads(data.decode("utf-8", "ignore"))
                except json.JSONDecodeError:
                    continue

                if "id" in msg:
                    msg_id = int(msg["id"])
                    with self._pending_lock:
                        entry = self._pending.pop(msg_id, None)
                    if entry:
                        ev, holder = entry
                        holder.append(msg)
                        ev.set()
                elif self.on_event and "method" in msg:
                    try:
                        self.on_event(msg["method"], msg.get("params") or {})
                    except Exception:
                        pass
        except Exception:
            pass
        finally:
            self._closed = True
            with self._pending_lock:
                for ev, holder in self._pending.values():
                    holder.append({"error": {"message": "CDP connection closed"}})
                    ev.set()
                self._pending.clear()

    def call(self, method: str, params: Optional[dict] = None, timeout: Optional[float] = None) -> dict:
        if self._closed:
            raise ConnectionError("CDP socket is closed")
        ev = threading.Event()
        holder: List[Any] = []
        with self._pending_lock:
            msg_id = self._next_id
            self._next_id += 1
            self._pending[msg_id] = (ev, holder)
        frame = _encode_ws_frame(json.dumps({"id": msg_id, "method": method, "params": params or {}}).encode("utf-8"))
        with self._send_lock:
            self._sock.sendall(frame)
        if not ev.wait(timeout or self.timeout):
            with self._pending_lock:
                self._pending.pop(msg_id, None)
            raise TimeoutError(f"CDP command timed out: {method}")
        resp = holder[0]
        if "error" in resp:
            raise RuntimeError(f"CDP error in {method}: {resp['error'].get('message', resp['error'])}")
        return resp.get("result") or {}

    def close(self) -> None:
        self._closed = True
        try:
            self._sock.close()
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Cross-platform Browser Discovery
# ---------------------------------------------------------------------------

def find_chromium_binary(platform_name: Optional[str] = None) -> Optional[str]:
    """Find Brave, Chrome, Edge, or Chromium binary path across macOS/Windows/Linux."""
    plat = platform_name or sys.platform
    if plat == "darwin":
        candidates = [
            "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
        ]
        for c in candidates:
            if os.path.exists(c):
                return c
        return None
    if plat == "win32":
        for name in ("brave", "chrome", "msedge"):
            found = shutil.which(name)
            if found:
                return found
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        local = os.environ.get("LOCALAPPDATA", "")
        candidates = [
            os.path.join(pf, r"BraveSoftware\Brave-Browser\Application\brave.exe"),
            os.path.join(pf86, r"BraveSoftware\Brave-Browser\Application\brave.exe"),
            os.path.join(pf, r"Google\Chrome\Application\chrome.exe"),
            os.path.join(pf86, r"Google\Chrome\Application\chrome.exe"),
            os.path.join(local, r"Google\Chrome\Application\chrome.exe"),
            os.path.join(pf86, r"Microsoft\Edge\Application\msedge.exe"),
            os.path.join(pf, r"Microsoft\Edge\Application\msedge.exe"),
        ]
        for c in candidates:
            if c and os.path.exists(c):
                return c
        return None
    for name in ("brave-browser", "brave", "google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
        found = shutil.which(name)
        if found:
            return found
    return None


def format_snapshot(snap: dict) -> str:
    """Format a DOM snapshot dict into compact, token-efficient lines."""
    lines = [f"TITLE: {snap.get('title', '')}", f"URL: {snap.get('url', '')}", f"ELEMENTS: {snap.get('count', 0)}"]
    for el in snap.get("elements") or []:
        parts = [f"[{el['ref']}]", el["role"]]
        if el.get("label"):
            parts.append(f'"{el["label"]}"')
        if el.get("value"):
            parts.append(f"val={el['value']!r}")
        if el.get("href"):
            parts.append(f"({el['href']})")
        lines.append(" ".join(parts))
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# High-level Browser Engine
# ---------------------------------------------------------------------------

class BrowserCdpEngine:
    """Controls a dedicated Chromium/Brave/Edge tab over CDP in the background."""

    def __init__(self, port: int = DEFAULT_CDP_PORT):
        self.port = port
        self._proc: Optional[subprocess.Popen] = None
        self._ws: Optional[_CdpSocket] = None
        self._target_id: Optional[str] = None
        self._console_logs: List[dict] = []
        self._network_events: List[dict] = []
        self._load_event = threading.Event()
        self._lock = threading.Lock()

    def _http_json(self, path: str, method: str = "GET", timeout: float = 3.0):
        url = f"http://127.0.0.1:{self.port}{path}"
        req = urllib.request.Request(url, method=method)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "ignore")
            return json.loads(raw) if raw.strip() else {}

    def is_cdp_alive(self) -> bool:
        try:
            self._http_json("/json/version", timeout=1.5)
            return True
        except Exception:
            return False

    def _on_event(self, method: str, params: dict) -> None:
        if method == "Page.loadEventFired":
            self._load_event.set()
        elif method == "Runtime.consoleAPICalled":
            level = params.get("type", "log")
            text = " ".join(
                str(a.get("value", a.get("description", ""))) for a in (params.get("args") or [])
            )[:300]
            with self._lock:
                self._console_logs.append({"level": level, "text": text})
                if len(self._console_logs) > 200:
                    self._console_logs = self._console_logs[-200:]
        elif method == "Runtime.exceptionThrown":
            details = params.get("exceptionDetails") or {}
            text = details.get("text", "Uncaught exception")
            exc = (details.get("exception") or {}).get("description", "")
            with self._lock:
                self._console_logs.append({"level": "error", "text": f"{text}: {exc}"[:300]})
        elif method == "Network.requestWillBeSent":
            req = params.get("request") or {}
            req_id = str(params.get("requestId", ""))
            url = str(req.get("url", ""))
            if not url.startswith("data:") and not any(
                url.lower().split("?")[0].endswith(ext)
                for ext in (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".woff", ".woff2", ".css", ".ico")
            ):
                with self._lock:
                    self._network_events.append({
                        "request_id": req_id,
                        "method": str(req.get("method", "GET")),
                        "url": url[:260],
                        "type": str(params.get("type", "")),
                        "post_data": str(req.get("postData", ""))[:300] if req.get("postData") else "",
                        "status": None,
                        "status_text": "",
                    })
                    if len(self._network_events) > 300:
                        self._network_events = self._network_events[-300:]
        elif method == "Network.responseReceived":
            resp = params.get("response") or {}
            req_id = str(params.get("requestId", ""))
            status = int(resp.get("status", 0))
            status_text = str(resp.get("statusText", ""))
            with self._lock:
                matched = False
                for ev in reversed(self._network_events):
                    if ev.get("request_id") == req_id:
                        ev["status"] = status
                        ev["status_text"] = status_text
                        ev["mime_type"] = str(resp.get("mimeType", ""))
                        matched = True
                        break
                if not matched and status >= 400:
                    self._network_events.append({
                        "request_id": req_id,
                        "method": "GET",
                        "url": str(resp.get("url", ""))[:260],
                        "status": status,
                        "status_text": status_text,
                    })
                    if len(self._network_events) > 300:
                        self._network_events = self._network_events[-300:]
        elif method == "Network.loadingFailed":
            req_id = str(params.get("requestId", ""))
            with self._lock:
                matched = False
                for ev in reversed(self._network_events):
                    if ev.get("request_id") == req_id:
                        ev["status"] = 0
                        ev["status_text"] = str(params.get("errorText", "loadingFailed"))
                        matched = True
                        break
                if not matched:
                    self._network_events.append({
                        "request_id": req_id,
                        "method": "GET",
                        "url": str(params.get("type", "")),
                        "status": 0,
                        "status_text": str(params.get("errorText", "loadingFailed")),
                    })

    def ensure_connected(self, headless: bool = False) -> dict:
        if self._ws and not self._ws._closed:
            return {"ok": True, "port": self.port, "target_id": self._target_id, "reused": True}

        if not self.is_cdp_alive():
            binary = find_chromium_binary()
            if not binary:
                raise RuntimeError("No Chromium browser found (Brave, Chrome, or Edge required)")
            PROFILE_DIR.mkdir(parents=True, exist_ok=True)
            args = [
                binary,
                f"--remote-debugging-port={self.port}",
                f"--user-data-dir={PROFILE_DIR}",
                "--window-size=1440,900",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-background-timer-throttling",
                "--disable-renderer-backgrounding",
            ]
            if headless:
                args.append("--headless=new")
            args.append("about:blank")
            kwargs: dict = {
                "stdin": subprocess.DEVNULL,
                "stdout": subprocess.DEVNULL,
                "stderr": subprocess.DEVNULL,
            }
            if os.name == "nt":
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            self._proc = subprocess.Popen(args, **kwargs)
            deadline = time.time() + 12.0
            while time.time() < deadline:
                if self.is_cdp_alive():
                    break
                time.sleep(0.2)
            if not self.is_cdp_alive():
                raise RuntimeError(f"Browser started but CDP port {self.port} did not respond")

        targets = self._http_json("/json/list")
        page_targets = [t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
        if not page_targets:
            created = self._http_json("/json/new?about:blank", method="PUT")
            page_targets = [created]
        target = page_targets[0]
        self._target_id = target.get("id")
        ws_url = target["webSocketDebuggerUrl"]
        self._ws = _CdpSocket(ws_url, on_event=self._on_event)
        self._ws.call("Page.enable")
        self._ws.call("Runtime.enable")
        self._ws.call("Network.enable")
        return {"ok": True, "port": self.port, "target_id": self._target_id, "reused": False}

    def list_tabs(self) -> List[dict]:
        self.ensure_connected()
        targets = self._http_json("/json/list")
        return [
            {"id": t.get("id"), "title": t.get("title", ""), "url": t.get("url", "")}
            for t in targets
            if t.get("type") == "page"
        ]

    def goto(self, url: str, wait_ms: int = 1200) -> dict:
        self.ensure_connected()
        with self._lock:
            self._console_logs.clear()
            self._network_events.clear()
        self._load_event.clear()
        self._ws.call("Page.navigate", {"url": url})
        self._load_event.wait(timeout=8.0)
        if wait_ms > 0:
            time.sleep(min(wait_ms / 1000.0, 5.0))
        snap = self.snapshot()
        return {
            "title": snap.get("title", ""),
            "url": snap.get("url", url),
            "console_errors": len(self.get_console(errors_only=True)),
            "network_errors": len(self.get_network(errors_only=True)),
            "snapshot": format_snapshot(snap),
        }

    def eval_js(self, expression: str, await_promise: bool = True) -> Any:
        self.ensure_connected()
        res = self._ws.call(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": await_promise,
            },
        )
        if "exceptionDetails" in res:
            desc = (res["exceptionDetails"].get("exception") or {}).get("description") or res["exceptionDetails"].get("text", "JS error")
            raise RuntimeError(desc)
        return (res.get("result") or {}).get("value")

    def snapshot(self, max_items: int = 80) -> dict:
        js = _SNAPSHOT_JS.replace("__MAX_ITEMS__", str(max(10, min(int(max_items), 250))))
        return self.eval_js(js) or {"title": "", "url": "", "count": 0, "elements": []}

    def click_ref(self, ref: str) -> dict:
        safe_ref = json.dumps(str(ref))
        self._load_event.clear()
        result = self.eval_js(
            f"""(() => {{
              const el = (window.__mpcRefs || {{}})[{safe_ref}];
              if (!el) return {{ok: false, error: 'Ref not found. Call browser_snapshot() first.'}};
              el.scrollIntoView({{block: 'center', behavior: 'instant'}});
              el.click();
              return {{ok: true, tag: el.tagName.toLowerCase(), label: (el.innerText || el.getAttribute('aria-label') || '').trim().slice(0, 60)}};
            }})()"""
        )
        if not result or not result.get("ok"):
            raise ValueError((result or {}).get("error", f"Could not click {ref}"))
        self._load_event.wait(timeout=2.0)
        time.sleep(0.35)
        snap = self.snapshot()
        return {"clicked": result, "url": snap.get("url", ""), "title": snap.get("title", ""), "snapshot": format_snapshot(snap)}

    def fill_ref(self, ref: str, text: str, submit: bool = False) -> dict:
        safe_ref = json.dumps(str(ref))
        safe_text = json.dumps(str(text))
        submit_js = "true" if submit else "false"
        result = self.eval_js(
            f"""(() => {{
              const el = (window.__mpcRefs || {{}})[{safe_ref}];
              if (!el) return {{ok: false, error: 'Ref not found. Call browser_snapshot() first.'}};
              el.scrollIntoView({{block: 'center', behavior: 'instant'}});
              el.focus();
              const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
              const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
              if (setter) setter.call(el, {safe_text});
              else el.value = {safe_text};
              el.dispatchEvent(new Event('input', {{bubbles: true}}));
              el.dispatchEvent(new Event('change', {{bubbles: true}}));
              if ({submit_js}) {{
                if (el.form) el.form.requestSubmit ? el.form.requestSubmit() : el.form.submit();
                else el.dispatchEvent(new KeyboardEvent('keydown', {{key: 'Enter', code: 'Enter', keyCode: 13, bubbles: true}}));
              }}
              return {{ok: true}};
            }})()"""
        )
        if not result or not result.get("ok"):
            raise ValueError((result or {}).get("error", f"Could not fill {ref}"))
        if submit:
            self._load_event.wait(timeout=3.0)
            time.sleep(0.4)
        return {"filled": ref, "submitted": submit}

    def select_ref(self, ref: str, value: str) -> dict:
        safe_ref = json.dumps(str(ref))
        safe_val = json.dumps(str(value))
        result = self.eval_js(
            f"""(() => {{
              const el = (window.__mpcRefs || {{}})[{safe_ref}];
              if (!el) return {{ok: false, error: 'Ref not found. Call browser_snapshot() first.'}};
              el.scrollIntoView({{block: 'center', behavior: 'instant'}});
              if (el.tagName !== 'SELECT') return {{ok: false, error: 'Element is not a <select> dropdown.'}};
              const target = {safe_val}.toLowerCase();
              const opt = Array.from(el.options).find(o => o.value.toLowerCase() === target || o.text.trim().toLowerCase() === target);
              if (!opt) return {{ok: false, error: 'Option not found in select.'}};
              el.value = opt.value;
              el.dispatchEvent(new Event('input', {{bubbles: true}}));
              el.dispatchEvent(new Event('change', {{bubbles: true}}));
              return {{ok: true, value: opt.value, text: opt.text.trim()}};
            }})()"""
        )
        if not result or not result.get("ok"):
            raise ValueError((result or {}).get("error", f"Could not select {value!r} on {ref}"))
        return result

    def hover_ref(self, ref: str) -> dict:
        safe_ref = json.dumps(str(ref))
        result = self.eval_js(
            f"""(() => {{
              const el = (window.__mpcRefs || {{}})[{safe_ref}];
              if (!el) return {{ok: false, error: 'Ref not found. Call browser_snapshot() first.'}};
              el.scrollIntoView({{block: 'center', behavior: 'instant'}});
              for (const ev of ['pointerover', 'pointerenter', 'mouseover', 'mouseenter', 'mousemove']) {{
                el.dispatchEvent(new MouseEvent(ev, {{bubbles: true, cancelable: true}}));
              }}
              return {{ok: true, tag: el.tagName.toLowerCase(), label: (el.innerText || el.getAttribute('aria-label') || '').trim().slice(0, 60)}};
            }})()"""
        )
        if not result or not result.get("ok"):
            raise ValueError((result or {}).get("error", f"Could not hover {ref}"))
        return result

    def wait_for(self, text: Optional[str] = None, selector: Optional[str] = None, timeout: float = 10.0) -> dict:
        if not text and not selector:
            raise ValueError("Provide text or selector to wait for")
        deadline = time.time() + max(0.5, min(float(timeout), 30.0))
        safe_text = json.dumps(str(text)) if text else "null"
        safe_sel = json.dumps(str(selector)) if selector else "null"
        while time.time() < deadline:
            matched = self.eval_js(
                f"""(() => {{
                  if ({safe_sel} && document.querySelector({safe_sel})) return 'selector';
                  if ({safe_text} && document.body && document.body.innerText.includes({safe_text})) return 'text';
                  return null;
                }})()"""
            )
            if matched:
                return {"ok": True, "matched": matched, "text": text, "selector": selector}
            time.sleep(0.2)
        raise TimeoutError(f"Timed out waiting for text={text!r} selector={selector!r}")

    def guide_ref(self, ref: str, label: str = "", duration: float = 4.0) -> dict:
        safe_ref = json.dumps(str(ref))
        safe_label = json.dumps(str(label or "Look here"))
        ms = int(max(0.8, min(float(duration), 30.0)) * 1000)
        result = self.eval_js(
            f"""(() => {{
              const el = (window.__mpcRefs || {{}})[{safe_ref}];
              if (!el) return {{ok: false, error: 'Ref not found. Call browser_snapshot() first.'}};
              el.scrollIntoView({{block: 'center', behavior: 'smooth'}});
              const prev = document.getElementById('__mpc_guide_overlay');
              if (prev) prev.remove();
              const r = el.getBoundingClientRect();
              const wrap = document.createElement('div');
              wrap.id = '__mpc_guide_overlay';
              wrap.style.cssText = 'position:fixed;inset:0;pointer-events:none;z-index:2147483647;';
              const box = document.createElement('div');
              box.style.cssText = `position:fixed;left:${{r.left - 5}}px;top:${{r.top - 5}}px;width:${{r.width + 10}}px;height:${{r.height + 10}}px;border:3px solid #38bdf8;border-radius:10px;background:rgba(56,189,248,0.12);box-shadow:0 0 0 6px rgba(56,189,248,0.20),0 8px 28px rgba(0,0,0,0.28);transition:all 0.2s ease;`;
              const tip = document.createElement('div');
              tip.textContent = '✦ ' + {safe_label};
              const tipTop = r.top > 46 ? r.top - 42 : r.bottom + 12;
              const tipLeft = Math.max(12, Math.min(window.innerWidth - 260, r.left));
              tip.style.cssText = `position:fixed;left:${{tipLeft}}px;top:${{tipTop}}px;padding:7px 14px;border-radius:999px;background:#0f172a;color:#fff;font:600 13px/1.2 -apple-system,Segoe UI,sans-serif;box-shadow:0 6px 20px rgba(0,0,0,0.35);white-space:nowrap;`;
              wrap.appendChild(box);
              wrap.appendChild(tip);
              document.body.appendChild(wrap);
              setTimeout(() => wrap.remove(), {ms});
              return {{ok: true, rect: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)]}};
            }})()"""
        )
        if not result or not result.get("ok"):
            raise ValueError((result or {}).get("error", f"Could not guide to {ref}"))
        return result

    def scroll(self, direction: str = "down", pixels: int = 650) -> dict:
        dy = abs(int(pixels)) if direction.lower() != "up" else -abs(int(pixels))
        pos = self.eval_js(f"(() => {{ window.scrollBy(0, {dy}); return {{scrollY: Math.round(window.scrollY), scrollHeight: document.documentElement.scrollHeight}}; }})()")
        return pos or {}

    def get_console(self, errors_only: bool = False) -> List[dict]:
        with self._lock:
            logs = list(self._console_logs)
        if errors_only:
            return [l for l in logs if l.get("level") in {"error", "warning"}]
        return logs

    def get_network(self, errors_only: bool = True, url_contains: str = "") -> List[dict]:
        with self._lock:
            events = list(self._network_events)
        if url_contains:
            needle = url_contains.lower()
            events = [e for e in events if needle in str(e.get("url", "")).lower()]
        if errors_only:
            return [
                e for e in events
                if e.get("status") is not None and (int(e.get("status", 0)) == 0 or int(e.get("status", 0)) >= 400)
            ]
        return events

    def screenshot_png(self) -> bytes:
        self.ensure_connected()
        res = self._ws.call("Page.captureScreenshot", {"format": "png"})
        data = res.get("data", "")
        if not data:
            raise RuntimeError("Empty screenshot returned by CDP")
        return base64.b64decode(data)

    def close(self) -> None:
        if self._ws:
            self._ws.close()
            self._ws = None
        if self._proc and self._proc.poll() is None:
            try:
                self._proc.terminate()
            except OSError:
                pass
            self._proc = None
