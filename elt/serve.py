"""
A local server for the page, with a working "Update now" button.

    python -m elt.serve        # then open http://127.0.0.1:8765

The page is a plain file and cannot fetch data or run anything by itself. This
serves it from this computer and adds one action, POST /update, which runs the
same update as `python -m elt.update`. It listens on 127.0.0.1 only.
"""

import json
import logging
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from elt import update
from elt.report import DEFAULT_OUT

logger = logging.getLogger("nhl_serve")

HOST = "127.0.0.1"
PORT = int(os.getenv("NHL_PORT", "8765"))
# A page on another site can make a browser POST here, but it cannot add this
# header without the browser first asking this server's permission, which is
# never given. So only this page's own script can start an update.
REQUIRED_HEADER = ("X-Requested-By", "nhl-page")


def make_handler(page: Path = DEFAULT_OUT, run_update=update.run):
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: bytes, content_type: str):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, payload: dict):
            self._send(code, json.dumps(payload).encode("utf-8"), "application/json")

        def do_GET(self):
            path = self.path.split("?")[0]
            if path in ("/", "/index.html"):
                if not page.exists():
                    self._send(404, b"No page yet. Run: python -m elt.update", "text/plain; charset=utf-8")
                    return
                self._send(200, page.read_bytes(), "text/html; charset=utf-8")
            elif path == "/status":
                self._json(200, {"can_update": True, "updating": lock.locked()})
            else:
                self._send(404, b"Not found", "text/plain; charset=utf-8")

        def do_POST(self):
            if self.path.split("?")[0] != "/update":
                self._send(404, b"Not found", "text/plain; charset=utf-8")
                return
            if self.headers.get(REQUIRED_HEADER[0]) != REQUIRED_HEADER[1]:
                self._json(403, {"ok": False, "message": "This request did not come from the page."})
                return
            if not lock.acquire(blocking=False):
                self._json(409, {"ok": False, "message": "An update is already running."})
                return
            try:
                code, message = run_update()
            except Exception as e:  # report it to the page instead of dropping the connection
                logger.exception("Update failed")
                code, message = 1, f"{type(e).__name__}: {e}"
            finally:
                lock.release()
            self._json(200 if code == 0 else 500, {"ok": code == 0, "message": message})

        def log_message(self, fmt, *args):
            logger.info("%s %s", self.address_string(), fmt % args)

    return Handler


def main():
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper())
    server = ThreadingHTTPServer((HOST, PORT), make_handler())
    logger.info("Serving the page at http://%s:%d  (Ctrl+C to stop)", HOST, PORT)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
