"""An HTTPS relay on this computer for browser checks of the phone entrance.

Imported, ``https_proxy`` gives a relay whose ``upstream`` port is set by the caller. Run as a program
(``python https_relay.py PORT``) it plays a tunnel program: relays to 127.0.0.1:PORT and prints its address the way
a tunnel program does, ``https://localhost:N``. A phone page opened in Chromium with ``ignore_https_errors`` reaches
the entrance through it as it would through a real tunnel: over HTTPS, with the Host of the public address.

By hand: it is a part of the checks of the phone entrance and checks nothing itself.
"""
from __future__ import annotations

import shutil
import ssl
import subprocess
import sys
import tempfile
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class RelayServer(ThreadingHTTPServer):
    upstream = 0  # the port on 127.0.0.1 the relay passes requests to
    daemon_threads = True
    request_queue_size = 128  # a page opens many connections at once; the default 5 refused some of them

    def handle_error(self, request, client_address):
        pass  # a handshake the browser gave up on is not an error of the check


class Relay(BaseHTTPRequestHandler):
    server: RelayServer
    timeout = 30

    def setup(self):
        # The TLS handshake runs here, in the connection's own thread: done while accepting, one browser connection
        # opened ahead and left silent held up every other request.
        self.request.settimeout(self.timeout)
        self.request.do_handshake()
        super().setup()

    def handle(self):
        try:
            super().handle()
        except (OSError, ssl.SSLError):
            pass  # a connection the browser dropped

    def proxy(self):
        upstream = HTTPConnection("127.0.0.1", self.server.upstream, timeout=10)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            upstream.request(self.command, self.path, self.rfile.read(length) if length else None,
                             {key: value for key, value in self.headers.items() if key.lower() != "connection"})
            response = upstream.getresponse()
            content = response.read()
        except OSError:
            self.send_error(502)
            return
        finally:
            upstream.close()
        self.send_response(response.status)
        for key, value in response.getheaders():
            if key.lower() not in {"connection", "transfer-encoding", "content-length"}:
                self.send_header(key, value)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    do_GET = do_POST = do_DELETE = do_HEAD = proxy

    def log_message(self, format, *args):  # noqa: A002 - the name the base class uses
        pass


def certificate(folder: Path) -> tuple[Path, Path]:
    cert, key = folder / "test.pem", folder / "test.key"
    config = folder / "openssl.cnf"
    config.write_text("[req]\ndistinguished_name=dn\n[dn]\n", encoding="ascii")
    subprocess.run(["openssl", "req", "-config", str(config), "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                    "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
                    "-out", str(cert), "-keyout", str(key)], check=True, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)
    return cert, key


def https_proxy(stack, folder: Path) -> RelayServer:
    """A relay on a free port, closed with ``stack``; set ``.upstream`` and serve it."""
    cert, key = certificate(folder)
    proxy = stack.enter_context(RelayServer(("127.0.0.1", 0), Relay))
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert, key)
    proxy.socket = tls.wrap_socket(proxy.socket, server_side=True, do_handshake_on_connect=False)
    return proxy


def main() -> None:
    from contextlib import ExitStack

    with ExitStack() as stack:
        folder = Path(tempfile.mkdtemp(prefix="bb-relay-"))
        stack.callback(shutil.rmtree, folder, True)
        proxy = https_proxy(stack, folder)
        proxy.upstream = int(sys.argv[1])
        print(f"Relay is ready: https://localhost:{proxy.server_port}", flush=True)
        proxy.serve_forever()


if __name__ == "__main__":
    main()
