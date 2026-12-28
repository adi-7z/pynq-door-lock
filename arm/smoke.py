"""Loopback HTTPS test. Uses fresh temporary credentials and no hardware."""
from ipaddress import IPv4Address
import http.client
from pathlib import Path
import ssl
import sys
import tempfile
import threading
from setup import setup

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "voice"))
from server import Handler, Server
from board import Door
from test_board import Sim

with tempfile.TemporaryDirectory() as tmp, Server(("127.0.0.1", 0), Handler) as srv:
    root = Path(tmp)
    setup(root, IPv4Address("127.0.0.1"))
    srv.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    srv.context.load_cert_chain(root / "cert.pem", root / "key.pem")
    srv.origin = "https://127.0.0.1:" + str(srv.server_port)
    client = ssl.create_default_context(cafile=str(root / "cert.pem"))
    def serve():
        srv.door = Door(":memory:", (root / "profile.key").read_bytes(),
                        "temporary-only", Sim(), None)
        for _ in range(4):
            srv.handle_request()
        srv.door.db.close()
    worker = threading.Thread(target=serve, daemon=True)
    worker.start()
    for url, expected in [("/", 200), ("/app.js", 200), ("/list", 200), ("/list", 403)]:
        conn = http.client.HTTPSConnection(*srv.server_address, context=client, timeout=5)
        conn.request("POST" if url == "/list" else "GET", url, b"{}",
                     {"Content-Type":"application/json", "Origin":srv.origin if expected==200 else "https://invalid"})
        response = conn.getresponse()
        assert response.status == expected and response.read()
        conn.close()
    worker.join(5)
    assert not worker.is_alive()
    print("PASS HTTPS page, JS, API and foreign origin rejection")
