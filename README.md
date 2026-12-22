# voice-cli

Make voices, and make speech for video, from the command line. It talks to our voice service
(`gpu.makemoredigital.com`, code in `agents/tools/voice-server`). Python 3.9+, no dependencies.

The point for video: **the voice leads the edit.** You get the recording and a timeline of where
every sentence starts and ends, so pictures are cut to the voice rather than the voice squeezed
into the cut.

## Set up in a project

```bash
pip install /path/to/voice-cli          # or: uv tool install /path/to/voice-cli, or copy voice_cli/ in
export VOICE_KEY=...                    # the project's own key (below)
voice voices
```

The key is looked for in `VOICE_KEY`, then a `VOICE_KEY=` line in a `.env` here or in a folder above,
then `~/.config/voice/key`. Never commit it. `VOICE_URL` points at another server if there is one.

**Each project has its own key** with only the scopes it needs: `speech,voices` to make speech,
plus `design` and `clone` to make voices. Adding one is two minutes on the box: voice-server
README, "Adding an app".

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
- Names are shared by every project on the server and can't be reused, so start with your project's
  name. A name starting `flisk-` shows up for every Flisk user: don't use that prefix by accident.
- There's no delete here. To remove a voice: the `/clone/` page, or `voice_tool delete` on the box.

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

## Tests

```bash
python3 -m unittest tests.test_voice_cli      # against a stand-in service: no network, no GPU
```
