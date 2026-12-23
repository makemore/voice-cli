"""The voice service, over HTTPS: speech, the voice library, new voices. Standard library only.

    VOICE_KEY   your key (or a line VOICE_KEY=... in a .env here or above, or what `voice login` saved)
    VOICE_URL   the service (default https://gpu.makemoredigital.com)
"""

from __future__ import annotations

import base64
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_URL = "https://gpu.makemoredigital.com"
SAMPLE_RATES = (16000, 22050, 24000, 44100, 48000)
MAX_CLIP_BYTES = 32 * 1024 * 1024


class VoiceError(Exception):
    """The service said no, or couldn't be reached. `status` is the HTTP status, if there was one."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def _from_dotenv(name: str) -> str | None:
    folder = Path.cwd()
    for here in (folder, *folder.parents):
        f = here / ".env"
        if f.is_file():
            try:
                for line in f.read_text(encoding="utf-8").splitlines():
                    key, _, value = line.strip().removeprefix("export ").partition("=")
                    if key.strip() == name and value.strip():
                        return value.strip().strip("\"'")
            except OSError:
                pass
    return None


def find_key() -> str | None:
    key = os.environ.get("VOICE_KEY") or _from_dotenv("VOICE_KEY")
    if key:
        return key.strip()
    try:
        return key_file().read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def key_file() -> Path:
    """Where `voice login` keeps the key: ~/.config/voice/key."""
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "voice" / "key"


def save_key(key: str) -> Path:
    """Keep the key for this user, readable by them alone."""
    f = key_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    try:
        f.parent.chmod(0o700)
    except OSError:
        pass
    fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        out.write(key.strip() + "\n")
    try:
        f.chmod(0o600)
    except OSError:
        pass
    return f


class Client:
    def __init__(self, key: str | None = None, url: str | None = None, *, timeout: float = 300, retries: int = 6):
        self.key = key or find_key()
        self.url = (url or os.environ.get("VOICE_URL") or _from_dotenv("VOICE_URL") or DEFAULT_URL).rstrip("/")
        self.timeout, self.retries = timeout, retries
        if not self.key:
            raise VoiceError("no key yet: run `voice login` and paste the key you were given (or set VOICE_KEY)")

    def _call(self, method: str, path: str, body: dict | None = None) -> tuple[bytes, str]:
        data = json.dumps(body).encode() if body is not None else None
        wait = 1.0
        for attempt in range(self.retries + 1):
            req = urllib.request.Request(self.url + path, data=data, method=method, headers={
                "Authorization": f"Bearer {self.key}", "Content-Type": "application/json", "User-Agent": "voice-cli"})
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    return r.read(), r.headers.get("content-type", "")
            except urllib.error.HTTPError as e:
                raw = e.read()
                try:
                    detail = json.loads(raw).get("detail")
                except (ValueError, AttributeError):
                    detail = None
                # Busy (429) or a blip at the front door (502-504): wait and ask again.
                if e.code in (429, 502, 503, 504) and attempt < self.retries and not (e.code == 503 and detail):
                    time.sleep(wait)
                    wait = min(wait * 2, 20)
                    continue
                raise VoiceError(str(detail or f"HTTP {e.code}"), e.code) from None
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                if attempt < min(self.retries, 2):
                    time.sleep(wait)
                    wait *= 2
                    continue
                raise VoiceError(f"couldn't reach {self.url}: {getattr(e, 'reason', e)}") from None
        raise VoiceError("gave up")  # (unreachable)

    def voices(self) -> dict:
        """{"voices": [{"name", "source"}], "default"}"""
        return json.loads(self._call("GET", "/v1/voices")[0])

    def speech(self, text: str, voice: str | None = None, sample_rate: int = 48000) -> bytes:
        """`text` (at most 1,000 characters) in `voice`: 16-bit mono PCM at `sample_rate`."""
        body = {"text": text, "sample_rate": sample_rate, "format": "pcm"}
        if voice:
            body["voice"] = voice
        return self._call("POST", "/v1/speech", body)[0]

    def design(self, name: str, describe: str, sample: str | None = None) -> dict:
        """A new voice from a description. Takes 10-30 s."""
        body = {"name": name, "describe": describe}
        if sample:
            body["sample"] = sample
        return json.loads(self._call("POST", "/v1/voices", body)[0])

    def clone(self, name: str, audio: bytes | str | Path, consent: str, text: str | None = None,
              about: str | None = None) -> dict:
        """A new voice from a recording (3-30 s of one person speaking clearly; WAV, M4A, MP3, FLAC, OGG, WebM).
        `text` is exactly what's said in it (Whisper's guess if left out: check it). `consent` says whose
        voice it is and that they agreed; it's kept with the voice."""
        if not isinstance(audio, bytes):
            audio = Path(audio).read_bytes()
        if len(audio) > MAX_CLIP_BYTES:
            raise VoiceError("the recording is over 32 MB: cut it to the best 30 seconds")
        body = {"name": name, "audio": base64.b64encode(audio).decode(), "consent": consent}
        if text:
            body["text"] = text
        if about:
            body["about"] = about
        return json.loads(self._call("POST", "/v1/voices/clip", body)[0])
