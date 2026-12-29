"""Local review UI (stdlib http.server). Binds to 127.0.0.1 by default.

GET  /                       approval queue
GET  /<incident>             package (interactive: approve / reject / request more investigation)
GET  /<incident>/trace       reasoning trace (Markdown, as text)
GET  /<incident>/json        package JSON
POST /decide/<incident>      record a human decision; "request more investigation" re-runs the
                             agent with the reviewer note and shows the new package (again pending)
The server writes only to the output directory. It never touches the incident bundle or any system.
"""
from __future__ import annotations

import json
import os
import re
import socket
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SAFE_ID = re.compile(r"^[A-Za-z0-9._-]{1,80}$")


def has_desktop() -> bool:
    """True when opening a browser window makes sense on this machine.

    On Linux without a desktop (an SSH session, a container), Python's webbrowser falls back to a
    text browser such as lynx or w3m and waits for it to exit, which would hold up the review server.
    """
    if sys.platform in ("win32", "darwin"):
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def open_browser_later(url: str) -> bool:
    """Open the review page from a background thread, so a slow or missing browser never blocks the server."""
    if not has_desktop():
        return False

    def _go() -> None:
        try:
            import webbrowser
            webbrowser.open(url)
        except Exception:  # noqa: BLE001 - a missing browser must not stop the server
            pass

    threading.Thread(target=_go, daemon=True).start()
    return True


def serve(out_root: Path, incidents: Path, args, host: str = "127.0.0.1", port: int = 8765) -> None:
    from anet.cli import _config, _registry, investigate, make_llm, stored_signal_text, write_index
    from anet.gate import record_decision
    from anet.render import render_html

    write_index(out_root)

    class H(BaseHTTPRequestHandler):
        def _send(self, code: int, body: str, ctype: str = "text/html; charset=utf-8") -> None:
            data = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Security-Policy", "default-src 'self' 'unsafe-inline'")
            self.end_headers()
            self.wfile.write(data)

        def _pkg_dir(self, inc: str) -> Path | None:
            if not SAFE_ID.match(inc):
                return None
            d = out_root / inc
            return d if (d / "approval_package.json").exists() else None

        def do_GET(self):  # noqa: N802
            parts = [p for p in urllib.parse.urlparse(self.path).path.split("/") if p]
            if not parts or parts == ["index.html"]:
                write_index(out_root)
                html = (out_root / "index.html").read_text(encoding="utf-8").replace("/approval_package.html'", "'")
                return self._send(200, html)
            if parts == ["usage_declaration.json"] and (out_root / "usage_declaration.json").exists():
                return self._send(200, (out_root / "usage_declaration.json").read_text(encoding="utf-8"), "application/json")
            d = self._pkg_dir(parts[0])
            if d is None:
                return self._send(404, "not found", "text/plain")
            if len(parts) > 1 and parts[1] == "trace":
                return self._send(200, (d / "trace.md").read_text(encoding="utf-8"), "text/plain; charset=utf-8")
            if len(parts) > 1 and parts[1] == "json":
                return self._send(200, (d / "approval_package.json").read_text(encoding="utf-8"), "application/json")
            pkg = json.loads((d / "approval_package.json").read_text(encoding="utf-8"))
            ids = sorted(p.parent.name for p in out_root.glob("*/approval_package.json"))
            i = ids.index(parts[0]) if parts[0] in ids else -1
            nav = {"prev": ids[i - 1] if i > 0 else None, "next": ids[i + 1] if 0 <= i < len(ids) - 1 else None}
            return self._send(200, render_html(pkg, interactive=True, nav=nav))

        def do_POST(self):  # noqa: N802
            parts = [p for p in urllib.parse.urlparse(self.path).path.split("/") if p]
            if len(parts) != 2 or parts[0] != "decide":
                return self._send(404, "not found", "text/plain")
            d = self._pkg_dir(parts[1])
            if d is None:
                return self._send(404, "not found", "text/plain")
            n = min(int(self.headers.get("Content-Length", "0") or 0), 20000)
            form = urllib.parse.parse_qs(self.rfile.read(n).decode("utf-8", "replace"))
            decision = (form.get("decision") or [""])[0]
            by = (form.get("by") or [""])[0]
            note = (form.get("note") or [""])[0]
            try:
                rec = record_decision(d, decision, by, note)
            except ValueError as exc:
                return self._send(400, f"<p>{exc}</p><a href='/{parts[1]}'>back</a>")
            if rec["decision"] == "request_more_investigation":
                bundle = incidents / parts[1]
                if bundle.exists():
                    cfg = _config(args)
                    old = json.loads((d / "approval_package.json").read_text(encoding="utf-8"))
                    investigate(bundle, out_root, cfg, _registry(args), make_llm(cfg, quiet=True),
                                reviewer_note=note or "Reviewer requested more investigation", quiet=True,
                                signal_text=stored_signal_text(old, bundle))
            else:
                pkg = json.loads((d / "approval_package.json").read_text(encoding="utf-8"))
                (d / "approval_package.html").write_text(render_html(pkg), encoding="utf-8")
            write_index(out_root)
            self.send_response(303)
            self.send_header("Location", f"/{parts[1]}")
            self.end_headers()

        def log_message(self, fmt, *a):  # quieter console
            print("  " + fmt % a)

    class _Server(ThreadingHTTPServer):
        # On Windows SO_REUSEADDR lets a second copy bind the same port silently; refuse instead.
        allow_reuse_address = sys.platform != "win32"

        def server_bind(self):
            if sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            super().server_bind()

    try:
        httpd = _Server((host, port), H)
    except OSError as e:
        print(f"Could not start the review UI on {host}:{port} ({e}). The port is probably in use, most likely by "
              f"a review page that is already open: it now shows the new packages, so just refresh it. "
              f"Otherwise stop the other program, or use --port {port + 1}.", flush=True)
        return
    url = f"http://{host}:{port}/"
    print(f"Anet review UI on {url}  (keep this window open; Ctrl+C to stop)", flush=True)
    if not getattr(args, "no_browser", False) and not open_browser_later(url):
        print("No desktop found on this machine: open the address above in a browser yourself.", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
