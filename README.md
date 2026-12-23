# voice-cli

Make voices, and make speech for video, from the command line. Python 3.9+, no dependencies.

The point for video: **the voice leads the edit.** You get the recording and a timeline of where
every sentence starts and ends, so pictures are cut to the voice rather than the voice squeezed
into the cut.

It's the client for Make More Digital's voice service, so it needs a key from us. It won't work
without one.

## Install

```bash
pip install git+https://github.com/makemore/voice-cli.git
voice login                             # paste the key you were given; it's checked and saved
voice voices                            # the voices you can use
```

- No pip to hand, or you want it kept apart from your project: `pipx install git+https://github.com/makemore/voice-cli.git`
  or `uv tool install git+https://github.com/makemore/voice-cli.git`.
- A newer version: add `--upgrade` to the pip line (`pipx upgrade voice-cli`, `uv tool upgrade voice-cli`).
- In a project's requirements: `voice-cli @ git+https://github.com/makemore/voice-cli.git@v0.2.0`.
- If `voice` isn't found afterwards, `python3 -m voice_cli` is the same thing.

### Your key

`voice login` keeps the key in `~/.config/voice/key`, readable by you alone. For a server, CI or a
shared project, set it instead: `VOICE_KEY` in the environment, or a `VOICE_KEY=` line in a `.env`
in the project folder or one above it. Those win over the saved one. Never commit a key; if one
gets out, tell us and we'll replace it.

A key allows some things and not others: making speech and listing voices, and, if yours has them,
designing voices and cloning from a recording. If a command says the key isn't allowed to, ask for
that to be added.

## A. Make a voice

From a description (10-30 s):

```bash
voice design myfilm-narrator --describe "warm Yorkshire man in his sixties, dry, unhurried"
```

From a recording of a person, with the words they say in it:

```bash
voice clone myfilm-guy --audio guy.m4a \
  --text "Exactly what Guy says in the recording, word for word." \
  --consent "Guy's own voice; he agreed on 22 Dec 2026" --about "calm Leeds man"
```

- The recording: 3-30 s (10 or more is better) of one person speaking clearly, no music, no one else.
  WAV, M4A, MP3, FLAC, OGG or WebM. The first 30 s are used.
- `--text` must be what is actually said. Leave it out and the server transcribes it and tells you
  what it heard, but wrong words make a worse voice.
- `--consent` is required and is stored with the voice. **Only clone someone who has agreed.**
- Names are shared by everyone on the service and can't be reused, so start with your project's
  name (`myfilm-`).
- There's no delete here. To have a voice removed, ask us.

## B. Speech for video

### One recording, with a timeline

```bash
voice say --file script.txt --voice myfilm-narrator -o out/narration.wav --fps 25 --srt
```

writes `narration.wav`, `narration.json` and `narration.srt`. In the script, a blank line starts a new
paragraph and a line of `[pause 1.5]` is that much silence.

```json
{
  "audio": "narration.wav",
  "voice": "myfilm-narrator",
  "sample_rate": 48000,
  "duration": 14.82,
  "sentences": [
    {"index": 1, "paragraph": 1, "text": "The reservoir was built in 1912.",
     "start": 0.0, "end": 2.41, "duration": 2.41, "start_frame": 0, "end_frame": 60}
  ],
  "paragraphs": [{"index": 1, "start": 0.0, "end": 6.9, "duration": 6.9, "text": "…"}],
  "fps": 25,
  "frames": 371
}
```

Times are seconds from the start of the recording. `start` and `end` are where the sound of the
sentence is (the quiet at each end is trimmed to 30 ms), so a cut on `start` lands on the first word.

### Clip by clip

```bash
voice clips shots.json --voice myfilm-narrator -o out/audio/ --fps 25
```

`shots.json` is `[{"id": "intro", "text": "…", "voice": "optional, for this clip"}, …]`, or use a text
file with a blank line between clips (they're numbered `001`, `002`, …). You get `intro.wav`, … and
`clips.json`: each clip's `duration` (and `frames`), and its sentences timed from the clip's own start.
Make each shot as long as its clip's `duration`.

### Pacing and retakes

| Option | |
|---|---|
| `--gap 0.3` | quiet between sentences |
| `--paragraph-gap 0.7` | quiet between paragraphs |
| `--lead`, `--tail` | quiet before the first word and after the last (`say`) |
| `--retake 4` | sentence 4 didn't sound right: make it again (repeatable) |
| `--rate 48000` | sample rate: 16000, 22050, 24000, 44100 or 48000 |
| `--no-trim` | keep the quiet the model leaves around each sentence |
| `--no-cache` | make everything afresh |

**Takes are kept.** The model says a sentence a little differently each time, so each take is saved
(`~/.cache/voice-cli`, or `VOICE_CACHE`). Run the same script again and you get the same sound; change
one sentence and only that one is made again, with the timeline shifted to fit. `--retake N` asks for a
new take of sentence N.

## From Python

```python
from voice_cli import Client, Speaker, narrate, write_wav

speaker = Speaker(Client(), sample_rate=48000)
pcm, timeline = narrate(speaker, open("script.txt").read(), voice="myfilm-narrator", fps=25)
write_wav("narration.wav", pcm, speaker.rate)
for s in timeline["sentences"]:
    print(s["start"], s["end"], s["text"])
```

`Client` also has `voices()`, `design(name, describe)`, `clone(name, audio, consent, text)` and
`speech(text, voice)` (raw 16-bit mono PCM, at most 1,000 characters).

## What it doesn't do yet

- **Word-level times.** The timeline is per sentence. Word times would need the server to align the
  audio with Whisper.
- **Pitch, pace and emotion controls.** A voice speaks as it was made; design or clone another for a
  different delivery.
- **MP3 or other formats.** It writes 16-bit mono WAV; convert with ffmpeg if needed.

## Working on it

```bash
git clone https://github.com/makemore/voice-cli.git && cd voice-cli
pip install -e .
python3 -m unittest tests.test_voice_cli      # against a stand-in service: no network, no GPU
```
