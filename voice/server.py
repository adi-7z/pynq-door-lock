"""Single-process HTTPS lab server. One physical door, one active profile."""
import json
from getpass import getpass
import os
import ssl
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path

from board import Door
from axi_interface import Port

STATIC = Path(__file__).parent / "static"


class Server(HTTPServer):
    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(10)
        return self.context.wrap_socket(sock, server_side=True), address


class Handler(BaseHTTPRequestHandler):
    def reply(self, body, kind="application/json", status=200):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/":
            self.reply((STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/app.js":
            self.reply((STATIC / "app.js").read_bytes(), "text/javascript")
        else:
            self.send_error(404)

    def do_POST(self):
        if (self.headers.get("Origin") != self.server.origin or
                self.headers.get_content_type() != "application/json"):
            return self.send_error(403)
        try:
            size = int(self.headers["Content-Length"])
            if not 0 < size <= 440000:
                raise ValueError("Invalid request size.")
            data = json.loads(self.rfile.read(size))
            result = self.server.door.request(self.path[1:], data)
        except ValueError as exc:
            return self.reply(json.dumps(dict(error=str(exc))).encode(), status=400)
        except (KeyError, TypeError, AttributeError):
            return self.reply(b'{"error":"Invalid input."}', status=400)
        except Exception:
            self.server.door.reset()
            return self.reply(b'{"error":"Check board, model and profile key."}', status=503)
        self.reply(json.dumps(result).encode())


if __name__ == "__main__":
    from engine import SpeakerVerifier
    os.umask(0o077)
    root = Path(os.environ["LOCK_DIR"])
    origin = os.environ["LOCK_ORIGIN"].rstrip("/")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(root / "cert.pem", root / "key.pem")
    phrase = None
    if os.getenv("LOCK_VOSK") == "1":
        from profiles import check_answer
        def phrase(clip, words):
            check_answer(clip, words, allow_whisper=False)
    with Server(("", 8443), Handler) as server:
        server.context, server.origin = context, origin
        port = Port(os.getenv("LOCK_UIO"))
        try:
            server.door = Door(root / "board.db", (root / "profile.key").read_bytes().strip(),
                               getpass("Admin password for this run: "), port, SpeakerVerifier(), phrase)
            server.serve_forever()
        finally:
            port.select(None)
