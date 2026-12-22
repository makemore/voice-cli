"""A stand-in for the voice service, for tests: same paths and answers, a tone instead of a voice."""

from __future__ import annotations

import base64
import json
import math
import struct
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = "k" * 40
LEAD, TAIL = 0.2, 0.1  # the quiet the "model" leaves at each end
SECS_PER_CHAR = 0.05


def tone(seconds: float, rate: int) -> bytes:
    return b"".join(struct.pack("<h", int(9000 * math.sin(2 * math.pi * 220 * i / rate))) for i in range(int(seconds * rate)))


class Fake:
    def __init__(self):
        self.said, self.cloned, self.busy_first = [], [], 0
        self.voices = [{"name": "default", "source": "clip"}, {"name": "film-narrator", "source": "design: warm"}]
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def answer(self, status, body, kind="application/json"):
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def ok(self):
                if self.headers.get("Authorization") == f"Bearer {KEY}":
                    return True
                self.answer(401, {"detail": "an app key is required"})
                return False

            def do_GET(self):
                if self.ok() and self.path == "/v1/voices":
                    self.answer(200, {"voices": fake.voices, "default": "default"})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if not self.ok():
                    return
                if self.path == "/v1/speech":
                    if fake.busy_first > 0:
                        fake.busy_first -= 1
                        return self.answer(429, {"detail": "busy making speech, try again shortly"})
                    if len(body["text"]) > 1000:
                        return self.answer(400, {"detail": "text: some words, at most 1000 characters"})
                    if body.get("voice") and body["voice"] not in [v["name"] for v in fake.voices]:
                        return self.answer(404, {"detail": "no such voice here (GET /v1/voices lists them)"})
                    fake.said.append((body.get("voice"), body["text"]))
                    rate = body["sample_rate"]
                    pcm = b"\0\0" * int(LEAD * rate) + tone(len(body["text"]) * SECS_PER_CHAR, rate) + b"\0\0" * int(TAIL * rate)
                    return self.answer(200, pcm, f"audio/L16; rate={rate}; channels=1")
                if self.path == "/v1/voices":
                    if body["describe"] == "full":
                        return self.answer(503, {"detail": "no room on the GPU to design a voice now: 1.8 GB free"})
                    fake.voices.append({"name": body["name"], "source": f"design: {body['describe']}"})
                    return self.answer(200, fake.voices[-1])
                if self.path == "/v1/voices/clip":
                    fake.cloned.append({**body, "audio": base64.b64decode(body["audio"])})
                    return self.answer(200, {"name": body["name"], "source": "clip: " + (body.get("about") or body["name"]),
                                             "seconds": 6.0, "trimmed": False, "text": body.get("text") or "what was heard",
                                             "transcribed": not body.get("text")})
                self.answer(404, {"detail": "Not Found"})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
