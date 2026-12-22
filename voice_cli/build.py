"""Speech for video: a script said in a voice, as one recording and a timeline of where each sentence
starts and ends, so the edit can follow the voice.

Each sentence is made on its own, trimmed of the quiet at its ends, and laid on a track with known
gaps. Times are counted in samples, so the timeline is exact to the recording.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import wave
from array import array
from pathlib import Path

from .client import Client
from .text import Pause, Say, chunks, parse

QUIET = 330  # of 32767: under about -40 dBFS counts as silence at a sentence's ends
PAD_SECS = 0.03  # of that quiet kept each side, so words don't start or end clipped
INNER_GAP_SECS = 0.12  # between the pieces of a sentence too long for one request


def cache_dir() -> Path:
    return Path(os.environ.get("VOICE_CACHE") or Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "voice-cli")


def trim(pcm: bytes, rate: int) -> bytes:
    """The speech without the quiet before and after it (PAD_SECS kept each side)."""
    samples = array("h")
    samples.frombytes(pcm[: len(pcm) // 2 * 2])
    if sys.byteorder == "big":
        samples.byteswap()
    first = next((i for i, s in enumerate(samples) if abs(s) > QUIET), None)
    if first is None:
        return pcm
    last = next(i for i in range(len(samples) - 1, -1, -1) if abs(samples[i]) > QUIET)
    pad = int(PAD_SECS * rate)
    return pcm[max(0, first - pad) * 2:(last + 1 + pad) * 2]


def write_wav(path: str | Path, pcm: bytes, rate: int) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)


class Speaker:
    """Says sentences through the service, keeping each take: the same words in the same voice come
    back as the same sound next time, so changing one sentence leaves the others as they were."""

    def __init__(self, client: Client, *, sample_rate: int = 48000, cache: bool = True, trim_quiet: bool = True,
                 retake: frozenset = frozenset(), on_progress=None):
        self.client, self.rate, self.cache, self.trim_quiet = client, sample_rate, cache, trim_quiet
        self.retake, self.on_progress = retake, on_progress

    def _take(self, text: str, voice: str | None, fresh: bool) -> bytes:
        key = hashlib.sha256(json.dumps([self.client.url, voice, self.rate, text]).encode()).hexdigest()
        f = cache_dir() / key[:2] / f"{key}.pcm"
        if self.cache and not fresh and f.is_file():
            return f.read_bytes()
        pcm = self.client.speech(text, voice, self.rate)
        if self.cache:
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(".part")
            tmp.write_bytes(pcm)
            tmp.replace(f)
        return pcm

    def sentence(self, text: str, voice: str | None, number: int) -> bytes:
        """One sentence's PCM. `number` counts from 1 (for --retake and progress)."""
        parts = [self._take(c, voice, number in self.retake) for c in chunks(text)]
        if self.trim_quiet:
            parts = [trim(p, self.rate) for p in parts]
        if self.on_progress:
            self.on_progress(number, text)
        return (b"\0\0" * int(INNER_GAP_SECS * self.rate)).join(parts)


def narrate(speaker: Speaker, script: str, voice: str | None = None, *, gap: float = 0.3, paragraph_gap: float = 0.7,
            lead: float = 0.0, tail: float = 0.0, fps: float | None = None) -> tuple[bytes, dict]:
    """`script` said in `voice`: (PCM, timeline). The timeline lists each sentence's start and end in
    seconds (and frames, given `fps`), and each paragraph's."""
    rate = speaker.rate
    items = parse(script)
    if not any(isinstance(i, Say) for i in items):
        raise ValueError("there are no words to say")
    track = bytearray(b"\0\0" * int(lead * rate))
    rows, pending, previous = [], None, None

    def at(samples: int) -> float:
        return round(samples / rate, 3)

    for item in items:
        if isinstance(item, Pause):
            pending = (pending or 0.0) + item.seconds
            continue
        if previous is not None or pending is not None:
            # A written [pause] replaces the usual gap; otherwise sentences and paragraphs have their own.
            quiet = pending if pending is not None else (paragraph_gap if item.paragraph != previous else gap)
            track += b"\0\0" * int(quiet * rate)
        pending = None
        pcm = speaker.sentence(item.text, voice, len(rows) + 1)
        start = len(track) // 2
        track += pcm
        end = len(track) // 2
        row = {"index": len(rows) + 1, "paragraph": item.paragraph + 1, "text": item.text,
               "start": at(start), "end": at(end), "duration": at(end - start)}
        if fps:
            row["start_frame"], row["end_frame"] = round(start / rate * fps), round(end / rate * fps)
        rows.append(row)
        previous = item.paragraph
    track += b"\0\0" * int(((pending or 0.0) + tail) * rate)

    paragraphs = []
    for row in rows:
        if paragraphs and paragraphs[-1]["index"] == row["paragraph"]:
            paragraphs[-1].update(end=row["end"], text=paragraphs[-1]["text"] + " " + row["text"])
        else:
            paragraphs.append({"index": row["paragraph"], "start": row["start"], "end": row["end"], "text": row["text"]})
    for p in paragraphs:
        p["duration"] = round(p["end"] - p["start"], 3)
    timeline = {"voice": voice, "sample_rate": rate, "duration": at(len(track) // 2), "sentences": rows,
                "paragraphs": paragraphs}
    if fps:
        timeline["fps"] = fps
        timeline["frames"] = round(len(track) / 2 / rate * fps)
    return bytes(track), timeline


def _stamp(seconds: float, comma: bool) -> str:
    ms = round(seconds * 1000)
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02}{',' if comma else '.'}{ms:03}"


def subtitles(timeline: dict, kind: str = "srt") -> str:
    """The sentences as subtitles (srt or vtt), timed to the voice."""
    srt = kind == "srt"
    out = [] if srt else ["WEBVTT", ""]
    for row in timeline["sentences"]:
        if srt:
            out.append(str(row["index"]))
        out += [f"{_stamp(row['start'], srt)} --> {_stamp(row['end'], srt)}", row["text"], ""]
    return "\n".join(out)


def read_clips(path: str | Path) -> list[dict]:
    """The clips to make, from a file: JSON ([{"id", "text", "voice"?}] or {"clips": [...]}), or text
    with a blank line between clips (numbered 001, 002, ... in order)."""
    raw = Path(path).read_text(encoding="utf-8")
    if str(path).lower().endswith(".json"):
        data = json.loads(raw)
        data = data.get("clips") if isinstance(data, dict) else data
        if not isinstance(data, list) or not all(isinstance(c, dict) and str(c.get("text") or "").strip() for c in data):
            raise ValueError('expected [{"id", "text", "voice"?}, ...]: every clip needs its text')
        clips = [{"id": str(c.get("id") or f"{n:03}"), "text": str(c["text"]), "voice": c.get("voice")}
                 for n, c in enumerate(data, 1)]
    else:
        blocks = [b.strip() for b in raw.replace("\r\n", "\n").split("\n\n") if b.strip()]
        clips = [{"id": f"{n:03}", "text": b, "voice": None} for n, b in enumerate(blocks, 1)]
    ids = [c["id"] for c in clips]
    for i in ids:
        if not i.replace("-", "").replace("_", "").isalnum():
            raise ValueError(f"clip id {i!r}: letters, digits, - and _ only (it becomes a file name)")
    if len(set(ids)) != len(ids):
        raise ValueError("two clips have the same id")
    return clips
