"""
HTTPS server for the Excel add-in (excel-addin/): Excel loads add-ins only over HTTPS. It serves the add-in's own files
and forwards /api/xl/... (and nothing else) to the platform's backend, so Excel talks to one origin.

    sh scripts/py.sh scripts/excel_addin_server.py            # https://localhost:3443 → backend http://127.0.0.1:8000

Certificate: the localhost certificate Microsoft's office-addin-dev-certs creates and trusts
(~/.office-addin-dev-certs/localhost.crt and .key); override with MT_XL_CERT / MT_XL_KEY. Port MT_XL_PORT (3443),
backend MT_XL_BACKEND (http://127.0.0.1:8000). Binds to 127.0.0.1 only.
"""
from __future__ import annotations

import http.server
import os
import ssl
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "excel-addin"
FILES = {"/manifest.xml": "application/xml", "/functions.json": "application/json", "/functions.js": "application/javascript",
         "/functions.html": "text/html", "/taskpane.html": "text/html", "/icon-16.png": "image/png", "/icon-32.png": "image/png",
         "/icon-80.png": "image/png"}
BACKEND = os.environ.get("MT_XL_BACKEND", "http://127.0.0.1:8000").rstrip("/")


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "MacroTerminalExcel/1"

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:                                                 # noqa: N802
        path = self.path.split("?", 1)[0]
        if path in FILES:
            self._send(200, (ROOT / path.lstrip("/")).read_bytes(), FILES[path])
            return
        if path.startswith("/api/xl/"):
            req = urllib.request.Request(BACKEND + self.path, headers={k: v for k, v in self.headers.items() if k.lower() == "x-mt-key"})
            try:
                with urllib.request.urlopen(req, timeout=300) as r:
                    self._send(r.status, r.read(), r.headers.get("Content-Type", "application/json"))
            except urllib.error.HTTPError as e:
                self._send(e.code, e.read(), e.headers.get("Content-Type", "application/json"))
            except Exception as e:                                             # noqa: BLE001
                self._send(502, ('{"detail": "The platform backend is not reachable: %s"}' % str(e)[:120].replace('"', "'")).encode(), "application/json")
            return
        self._send(404, b'{"detail": "not found"}', "application/json")

    def log_message(self, fmt, *args) -> None:                                # keys never reach the log: only paths
        sys.stderr.write("[excel-addin] %s %s\n" % (self.command, self.path.split("?", 1)[0]))


def make_server(port: int, cert: str, key: str) -> http.server.ThreadingHTTPServer:
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    return srv


def main() -> None:
    home = Path.home() / ".office-addin-dev-certs"
    cert = os.environ.get("MT_XL_CERT", str(home / "localhost.crt"))
    key = os.environ.get("MT_XL_KEY", str(home / "localhost.key"))
    if not (Path(cert).exists() and Path(key).exists()):
        sys.exit("No trusted localhost certificate yet. Run once (it asks for your password to trust it):\n"
                 "  cd frontend && npx --yes office-addin-dev-certs install && cd ..\nthen start this server again.")
    port = int(os.environ.get("MT_XL_PORT", "3443"))
    print(f"Excel add-in on https://localhost:{port} → {BACKEND}")
    make_server(port, cert, key).serve_forever()


if __name__ == "__main__":
    main()
