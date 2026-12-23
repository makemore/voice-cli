"""voice: make voices, and make speech for video.

    voice login                                         save the key you were given (once)
    voice voices                                        the voices there are
    voice design NAME --describe "warm Yorkshire man, sixties, unhurried"
    voice clone NAME --audio guy.m4a --text "exactly what he says" --consent "Guy's own voice; he agreed 22 Dec"
    voice say "Hello. This is the film." --voice NAME -o narration.wav
    voice say --file script.txt --voice NAME -o narration.wav --srt --fps 25
    voice clips shots.json --voice NAME -o audio/

`say` writes the recording and, beside it, a .json timeline: where each sentence starts and ends.
`clips` makes one recording per clip and clips.json with each one's length and sentence times.
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys
from pathlib import Path

from . import __version__
from .build import Speaker, narrate, read_clips, subtitles, write_wav
from .client import SAMPLE_RATES, Client, VoiceError, save_key


def _say_options(p: argparse.ArgumentParser) -> None:
    p.add_argument("--voice", help="a voice's name (voice voices); the service's default if left out")
    p.add_argument("--rate", type=int, default=48000, choices=SAMPLE_RATES, help="sample rate (default 48000, as video uses)")
    p.add_argument("--gap", type=float, default=0.3, metavar="SECS", help="quiet between sentences (default 0.3)")
    p.add_argument("--paragraph-gap", type=float, default=0.7, metavar="SECS", help="quiet between paragraphs (default 0.7)")
    p.add_argument("--fps", type=float, help="also give each sentence's start and end as frame numbers at this rate")
    p.add_argument("--retake", type=int, action="append", default=[], metavar="N",
                   help="say sentence N again (a new take) rather than reuse the kept one; repeatable")
    p.add_argument("--no-cache", action="store_true", help="make everything afresh and keep nothing")
    p.add_argument("--no-trim", action="store_true", help="leave the quiet the model puts at each sentence's ends")
    p.add_argument("--quiet", "-q", action="store_true", help="no progress on stderr")


def _speaker(args, client: Client) -> Speaker:
    def progress(number, text):
        if not args.quiet:
            print(f"  {number:>3}  {text[:70]}{'…' if len(text) > 70 else ''}", file=sys.stderr)
    return Speaker(client, sample_rate=args.rate, cache=not args.no_cache, trim_quiet=not args.no_trim,
                   retake=frozenset(args.retake), on_progress=progress)


def _write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def cmd_login(args) -> int:
    key = args.key or (getpass.getpass("Paste your key (it won't show): ") if sys.stdin.isatty() else sys.stdin.readline())
    key = key.strip()
    if not key:
        raise ValueError("no key given")
    try:
        found = Client(key=key, url=args.url, retries=1).voices()  # a wrong key is refused here, before it's saved
    except VoiceError as e:
        if e.status in (401, 403):
            raise VoiceError("that key wasn't accepted, so it wasn't saved: check you pasted all of it", e.status) from None
        raise
    where = save_key(key)
    print(f"The key works ({len(found['voices'])} voices there) and is saved in {where}. Try: voice voices")
    return 0


def cmd_voices(args, client: Client) -> int:
    found = client.voices()
    if args.json:
        print(json.dumps(found, indent=2, ensure_ascii=False))
        return 0
    for v in found["voices"]:
        mark = " (default)" if v["name"] == found.get("default") else ""
        print(f"{v['name']}{mark}\t{v.get('source') or ''}")
    return 0


def cmd_design(args, client: Client) -> int:
    made = client.design(args.name, args.describe, args.sample)
    print(f"designed {made['name']}: {made['source']}")
    return 0


def cmd_clone(args, client: Client) -> int:
    text = args.text
    if args.text_file:
        text = Path(args.text_file).read_text(encoding="utf-8").strip()
    made = client.clone(args.name, args.audio, args.consent, text, args.about)
    print(f"added {made['name']} from {made['seconds']} s of recording" + (" (the first 30 s kept)" if made.get("trimmed") else ""))
    if made.get("transcribed"):
        print(f"No words were given, so these were heard. If they're wrong, the voice will be worse:\n  {made['text']}")
    return 0


def cmd_say(args, client: Client) -> int:
    if bool(args.text) == bool(args.file):
        raise ValueError("give the words, or --file (- for stdin), not both")
    script = " ".join(args.text) if args.text else (sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8"))
    out = Path(args.out)
    pcm, timeline = narrate(_speaker(args, client), script, args.voice, gap=args.gap, paragraph_gap=args.paragraph_gap,
                            lead=args.lead, tail=args.tail, fps=args.fps)
    write_wav(out, pcm, args.rate)
    timeline = {"audio": out.name, **timeline}
    _write_json(out.with_suffix(".json"), timeline)
    wrote = [str(out), str(out.with_suffix(".json"))]
    for kind, wanted in (("srt", args.srt), ("vtt", args.vtt)):
        if wanted:
            out.with_suffix(f".{kind}").write_text(subtitles(timeline, kind), encoding="utf-8")
            wrote.append(str(out.with_suffix(f".{kind}")))
    if args.json:
        print(json.dumps(timeline, indent=2, ensure_ascii=False))
    else:
        n = len(timeline["sentences"])
        print(f"{timeline['duration']} s, {n} sentence{'' if n == 1 else 's'}: " + ", ".join(wrote))
    return 0


def cmd_clips(args, client: Client) -> int:
    clips = read_clips(args.file)
    folder = Path(args.out)
    folder.mkdir(parents=True, exist_ok=True)
    speaker = _speaker(args, client)
    rows, total = [], 0.0
    for clip in clips:
        voice = clip["voice"] or args.voice
        if not args.quiet:
            print(f"{clip['id']}:", file=sys.stderr)
        pcm, timeline = narrate(speaker, clip["text"], voice, gap=args.gap, paragraph_gap=args.paragraph_gap, fps=args.fps)
        write_wav(folder / f"{clip['id']}.wav", pcm, args.rate)
        row = {"id": clip["id"], "audio": f"{clip['id']}.wav", "voice": voice, "text": " ".join(clip["text"].split()),
               "duration": timeline["duration"], "sentences": timeline["sentences"]}
        if args.fps:
            row["frames"] = timeline["frames"]
        rows.append(row)
        total += timeline["duration"]
    manifest = {"sample_rate": args.rate, "duration": round(total, 3), "clips": rows}
    if args.fps:
        manifest["fps"] = args.fps
    _write_json(folder / "clips.json", manifest)
    if args.json:
        print(json.dumps(manifest, indent=2, ensure_ascii=False))
    else:
        print(f"{len(rows)} clip{'' if len(rows) == 1 else 's'}, {round(total, 3)} s in all: {folder}/ (clips.json has each one's length and sentence times)")
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="voice", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=f"voice-cli {__version__}")
    p.add_argument("--url", help="the voice service (default: VOICE_URL, or https://gpu.makemoredigital.com)")
    sub = p.add_subparsers(dest="cmd", required=True, metavar="command")

    s = sub.add_parser("login", help="save your key on this computer (once)",
                       description="Checks the key with the service and saves it for you alone (~/.config/voice/key). "
                                   "Asks for it if --key isn't given; or pipe it in.")
    s.add_argument("--key", help="the key (leave out to be asked, so it stays out of your shell history)")
    s.set_defaults(run=cmd_login, login=True)

    s = sub.add_parser("voices", help="list the voices")
    s.add_argument("--json", action="store_true")
    s.set_defaults(run=cmd_voices)

    s = sub.add_parser("design", help="a new voice from a description (10-30 s)")
    s.add_argument("name", help="new: a-z 0-9 - _ ; start it with your project's name (myfilm-narrator)")
    s.add_argument("--describe", required=True, help="who, age, accent, manner, pace (at most 500 characters)")
    s.add_argument("--sample", help="what the voice says to be copied from (20-400 characters); a lively default otherwise")
    s.set_defaults(run=cmd_design)

    s = sub.add_parser("clone", help="a new voice from a recording of someone who agreed",
                       description="A new voice from a recording: 3-30 s (10+ is better) of one person speaking clearly, "
                                   "with no music or other voices. WAV, M4A, MP3, FLAC, OGG or WebM. Nothing is trained: "
                                   "it's ready at once. Only use the voice of someone who has agreed.")
    s.add_argument("name", help="new: a-z 0-9 - _ ; start it with your project's name (myfilm-guy)")
    s.add_argument("--audio", required=True, help="the recording")
    words = s.add_mutually_exclusive_group()
    words.add_argument("--text", help="exactly what is said in the recording, word for word")
    words.add_argument("--text-file", help="the same, from a file")
    s.add_argument("--consent", required=True, help='whose voice it is, and that they agreed ("Guy\'s own voice; he agreed 22 Dec")')
    s.add_argument("--about", help='what it sounds like, in a few words ("calm Leeds man")')
    s.set_defaults(run=cmd_clone)

    s = sub.add_parser("say", help="words in a voice: one recording and its timeline",
                       description="Says the words and writes OUT.wav and OUT.json (each sentence's start and end, in seconds). "
                                   "In a file, a blank line starts a new paragraph and a line of [pause 1.5] is that much silence.")
    s.add_argument("text", nargs="*", help="the words")
    s.add_argument("--file", "-f", help="or a file of them (- for stdin)")
    s.add_argument("--out", "-o", required=True, help="the recording to write (.wav)")
    s.add_argument("--lead", type=float, default=0.0, metavar="SECS", help="quiet before the first word")
    s.add_argument("--tail", type=float, default=0.0, metavar="SECS", help="quiet after the last word")
    s.add_argument("--srt", action="store_true", help="also write subtitles (OUT.srt), timed to the voice")
    s.add_argument("--vtt", action="store_true", help="also write subtitles (OUT.vtt)")
    s.add_argument("--json", action="store_true", help="print the timeline")
    _say_options(s)
    s.set_defaults(run=cmd_say)

    s = sub.add_parser("clips", help="one recording per clip, and each one's length",
                       description='Makes a recording per clip into a folder, and clips.json. The file is JSON '
                                   '([{"id", "text", "voice"?}, ...]) or text with a blank line between clips (001, 002, ...).')
    s.add_argument("file", help="the clips: .json, or text with a blank line between clips")
    s.add_argument("--out", "-o", required=True, help="the folder to write into")
    s.add_argument("--json", action="store_true", help="print clips.json")
    _say_options(s)
    s.set_defaults(run=cmd_clips)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        if getattr(args, "login", False):
            return args.run(args)
        return args.run(args, Client(url=args.url))
    except VoiceError as e:
        print(f"voice: {e}", file=sys.stderr)
        return 1
    except (ValueError, OSError) as e:
        print(f"voice: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
