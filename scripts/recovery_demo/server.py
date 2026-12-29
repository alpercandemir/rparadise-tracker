"""Internal-only, fixed fixtures. No forwarding or external lookups."""

import json
import socketserver
import ssl
import threading
import time
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

root = Path("/state")


class Playlist(BaseHTTPRequestHandler):
    def do_GET(self):
        # The playlist server starts after both mail listeners have bound.
        if self.path == "/health":
            self.send_response(204)
            self.end_headers()
            return
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        channel = query["chan"][0]
        limited = (root / "rate-limit").exists()
        with (root / "requests").open("a") as file:
            print(self.path, file=file)
        if (root / "slow").exists():
            time.sleep(1)
        if limited:
            # Let the test advance the injected clock while this request is in flight.
            deadline = time.monotonic() + 2
            while (root / "rate-limit").exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            self.send_response(429)
            self.send_header("Retry-After", "30")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if (root / "down").exists() and channel == "0":
            self.send_error(403)
            return
        songs = json.loads((root / "playlist").read_text())[channel]
        if "list_offset" in query:
            assert url.path == "/api/nowplaying_list_more_v2022"
            songs = [s for s in songs if int(s["event"]) < int(query["list_offset"][0])]
        else:
            assert url.path == "/api/nowplaying_list_v2022" and query["mode"] == ["wip-channel"]
        data = json.dumps({"chan": channel, "song": songs[:3]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class MailAPI(BaseHTTPRequestHandler):
    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        assert self.headers["Accept"] == "application/json"
        assert self.path == "/f/operator@example.invalid"
        status, result = self.express(raw)
        body = json.dumps(result).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def express(self, raw):
        assert self.headers["Content-Type"] == "application/x-www-form-urlencoded"
        fields = parse_qs(raw.decode(), strict_parsing=True)
        assert set(fields) == {"name", "_subject", "message", "_captcha"}
        assert fields["_captcha"] == ["false"]
        assert fields["name"] == ["Radio Paradise Tracker"]
        if (root / "unverified").exists():
            return 403, {
                "success": False,
                "message": "Email not verified. Please verify your email first.",
            }
        if (root / "redirect").exists():
            return 200, {"redirect": "https://example.invalid/unknown"}
        capture = [
            "operator@example.invalid",
            fields["_subject"][0],
            None,  # Express returns no message ID.
            fields["message"][0],
        ]
        with (root / "messages").open("a") as file:
            print(json.dumps(capture), file=file)
        return 200, {"success": True}


class Sink(socketserver.StreamRequestHandler):
    def reply(self, text):
        self.wfile.write(text.encode() + b"\r\n")

    def handle(self):
        self.reply("220 fixture")
        authenticated = False
        while line := self.rfile.readline():
            cmd = line.split()[0].upper()
            if cmd == b"EHLO":
                self.reply("250-fixture")
                self.reply(
                    "250 AUTH PLAIN" if isinstance(self.connection, ssl.SSLSocket) else "250 STARTTLS"
                )
            elif cmd == b"STARTTLS":
                self.reply("220 ready")
                self.connection = context.wrap_socket(self.connection, server_side=True)
                self.rfile = self.connection.makefile("rb")
                self.wfile = self.connection.makefile("wb", buffering=0)
            elif cmd == b"AUTH":
                authenticated = isinstance(self.connection, ssl.SSLSocket)
                self.reply("235 OK" if authenticated else "530 denied")
            elif cmd == b"DATA":
                assert authenticated
                if (root / "refuse").exists():
                    self.reply("451 retry")
                    continue
                self.reply("354 go")
                contents = []
                while chunk := self.rfile.readline():
                    if chunk == b".\r\n":
                        break
                    contents.append(chunk)
                message = BytesParser(policy=policy.default).parsebytes(b"".join(contents))
                with (root / "messages").open("a") as file:
                    print(
                        json.dumps(
                            [str(message[k]) for k in ("To", "Subject", "Message-ID")]
                            + [message.get_content()]
                        ),
                        file=file,
                    )
                self.reply("250 OK")
            elif cmd == b"QUIT":
                self.reply("221 bye")
                return
            else:
                self.reply("250 OK")


context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain(root / "cert.pem", root / "key.pem")
api = ThreadingHTTPServer(("", 8443), MailAPI)
api.socket = context.wrap_socket(api.socket, server_side=True)
threading.Thread(target=api.serve_forever, daemon=True).start()
smtp = socketserver.ThreadingTCPServer(("", 2525), Sink)
threading.Thread(target=smtp.serve_forever, daemon=True).start()
ThreadingHTTPServer(("", 8080), Playlist).serve_forever()
