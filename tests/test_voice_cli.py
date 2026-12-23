import io
import json
import os
import tempfile
import unittest
import wave
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from tests.fake_service import KEY, LEAD, SECS_PER_CHAR, TAIL, Fake
from voice_cli import Client, Speaker, VoiceError, narrate, subtitles
from voice_cli.build import PAD_SECS, trim
from voice_cli.cli import main
from voice_cli.text import Pause, Say, chunks, parse, sentences


class Text(unittest.TestCase):
    def test_sentences_end_at_their_marks_but_not_at_abbreviations(self):
        self.assertEqual(sentences("Hello there. How are you? Fine!"), ["Hello there.", "How are you?", "Fine!"])
        self.assertEqual(sentences("Dr. Jones met J. Smith at 3.5 miles, e.g. here. Then left."),
                         ["Dr. Jones met J. Smith at 3.5 miles, e.g. here.", "Then left."])
        self.assertEqual(sentences('She said "Stop." Then it stopped… And began again'),
                         ['She said "Stop."', "Then it stopped…", "And began again"])
        self.assertEqual(sentences("Here am I. Next."), ["Here am I.", "Next."])

    def test_a_script_is_paragraphs_sentences_and_pauses(self):
        got = parse("One. Two.\nstill one paragraph.\n\n[pause 1.5]\n\nThree.\n")
        self.assertEqual(got, [Say("One.", 0), Say("Two. still one paragraph.", 0), Pause(1.5), Say("Three.", 1)])

    def test_a_long_sentence_is_cut_at_a_comma_to_fit_a_request(self):
        long = ", ".join(["a phrase of some words"] * 60) + "."
        parts = chunks(long)
        self.assertTrue(len(parts) > 1 and all(len(p) <= 900 for p in parts))
        self.assertEqual(" ".join(parts), long)
        self.assertTrue(all(p.endswith((",", ".")) for p in parts))


class WithService(unittest.TestCase):
    def setUp(self):
        self.fake = Fake()
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.env = {"VOICE_KEY": KEY, "VOICE_URL": self.fake.url, "VOICE_CACHE": str(self.dir / "cache")}
        self.old = {k: os.environ.get(k) for k in self.env}
        os.environ.update(self.env)
        self.addCleanup(self.cleanup)

    def cleanup(self):
        for k, v in self.old.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        self.fake.close()
        self.tmp.cleanup()

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(list(argv))
        return code, out.getvalue(), err.getvalue()


class Narration(WithService):
    def test_the_timeline_says_exactly_where_each_sentence_is_in_the_recording(self):
        rate = 16000
        pcm, t = narrate(Speaker(Client(), sample_rate=rate), "Hello there. Second one.\n\nNew paragraph.", "film-narrator",
                         gap=0.25, paragraph_gap=1.0, lead=0.5, tail=0.5, fps=25)
        texts = ["Hello there.", "Second one.", "New paragraph."]
        self.assertEqual([s["text"] for s in t["sentences"]], texts)
        self.assertEqual(self.fake.said, [("film-narrator", x) for x in texts])  # one request a sentence
        self.assertEqual([s["paragraph"] for s in t["sentences"]], [1, 1, 2])
        # Each sentence is its speech and a little pad: the model's quiet ends are trimmed off.
        for s in t["sentences"]:
            self.assertAlmostEqual(s["duration"], len(s["text"]) * SECS_PER_CHAR + 2 * PAD_SECS, delta=0.005)
            self.assertAlmostEqual(s["end"] - s["start"], s["duration"], places=3)
        one, two, three = t["sentences"]
        self.assertEqual(one["start"], 0.5)
        self.assertAlmostEqual(two["start"] - one["end"], 0.25, places=3)
        self.assertAlmostEqual(three["start"] - two["end"], 1.0, places=3)
        self.assertAlmostEqual(t["duration"], three["end"] + 0.5, places=3)
        self.assertEqual(t["duration"], round(len(pcm) / 2 / rate, 3))
        self.assertEqual((one["start_frame"], t["fps"], t["frames"]), (12, 25, round(t["duration"] * 25)))
        self.assertEqual([(p["index"], p["start"], p["end"]) for p in t["paragraphs"]],
                         [(1, one["start"], two["end"]), (2, three["start"], three["end"])])
        # The recording is silent in the gaps and has sound where the timeline says the sentences are.
        def loud(a, b):
            return max(abs(int.from_bytes(pcm[i:i + 2], "little", signed=True)) for i in range(int(a * rate) * 2, int(b * rate) * 2, 2))
        self.assertEqual(loud(0, 0.45), 0)
        self.assertEqual(loud(one["end"] + 0.01, two["start"] - 0.01), 0)
        self.assertGreater(loud(two["start"], two["end"]), 8000)

    def test_a_written_pause_replaces_the_gap(self):
        _pcm, t = narrate(Speaker(Client(), sample_rate=16000), "One.\n[pause 2]\nTwo.")
        one, two = t["sentences"]
        self.assertAlmostEqual(two["start"] - one["end"], 2.0, places=3)

    def test_takes_are_kept_so_only_changed_or_retaken_sentences_are_made_again(self):
        narrate(Speaker(Client()), "One. Two. Three.")
        self.assertEqual(len(self.fake.said), 3)
        narrate(Speaker(Client()), "One. Two changed. Three.")
        self.assertEqual([s for _v, s in self.fake.said[3:]], ["Two changed."])
        narrate(Speaker(Client(), retake=frozenset({3})), "One. Two changed. Three.")
        self.assertEqual([s for _v, s in self.fake.said[4:]], ["Three."])
        narrate(Speaker(Client(), cache=False), "One.")
        self.assertEqual(len(self.fake.said), 6)

    def test_trim_keeps_a_pad_and_leaves_silence_alone(self):
        rate = 16000
        pcm = b"\0\0" * rate + b"\x10\x27" * rate + b"\0\0" * rate
        self.assertEqual(len(trim(pcm, rate)) // 2, rate + 2 * int(PAD_SECS * rate))
        self.assertEqual(trim(b"\0\0" * 100, rate), b"\0\0" * 100)

    def test_busy_is_waited_out_and_other_refusals_are_said(self):
        self.fake.busy_first = 1
        self.assertTrue(Client().speech("Hi.", sample_rate=16000))
        with self.assertRaises(VoiceError) as e:
            Client().speech("Hi.", "nobody")
        self.assertEqual(e.exception.status, 404)
        with self.assertRaises(VoiceError) as e:
            Client(key="wrong").voices()
        self.assertEqual(e.exception.status, 401)

    def test_subtitles_follow_the_voice(self):
        _pcm, t = narrate(Speaker(Client(), sample_rate=16000), "Hello there. Second one.", lead=1.0)
        srt = subtitles(t).splitlines()
        self.assertEqual(srt[:3], ["1", "00:00:01,000 --> 00:00:01,660", "Hello there."])
        self.assertTrue(subtitles(t, "vtt").startswith("WEBVTT\n\n00:00:01.000 --> 00:00:01.660\nHello there."))


class CommandLine(WithService):
    def test_say_writes_the_recording_and_its_timeline(self):
        out = self.dir / "n" / "narration.wav"
        code, said, _ = self.run_cli("say", "Hello there.", "Second one.", "--voice", "film-narrator", "-o", str(out), "--srt", "--rate", "24000")
        self.assertEqual(code, 0, said)
        t = json.loads(out.with_suffix(".json").read_text())
        self.assertEqual((t["audio"], t["voice"], len(t["sentences"])), ("narration.wav", "film-narrator", 2))
        with wave.open(str(out)) as w:
            self.assertEqual((w.getnchannels(), w.getsampwidth(), w.getframerate()), (1, 2, 24000))
            self.assertEqual(round(w.getnframes() / 24000, 3), t["duration"])
        self.assertTrue(out.with_suffix(".srt").read_text().startswith("1\n00:00:00,000 --> "))

    def test_say_reads_a_file(self):
        script = self.dir / "s.txt"
        script.write_text("One.\n\nTwo.\n")
        code, printed, _ = self.run_cli("say", "--file", str(script), "-o", str(self.dir / "o.wav"), "--json", "-q")
        self.assertEqual(code, 0)
        self.assertEqual([s["paragraph"] for s in json.loads(printed)["sentences"]], [1, 2])
        self.assertEqual(self.run_cli("say", "-o", str(self.dir / "x.wav"))[0], 2)

    def test_clips_makes_a_recording_each_and_a_list_of_them(self):
        clips = self.dir / "shots.json"
        clips.write_text(json.dumps([{"id": "intro", "text": "Welcome. Sit down."}, {"id": "s02", "text": "Now this.", "voice": "default"}]))
        out = self.dir / "audio"
        code, _, _ = self.run_cli("clips", str(clips), "--voice", "film-narrator", "-o", str(out), "--fps", "30", "-q")
        self.assertEqual(code, 0)
        m = json.loads((out / "clips.json").read_text())
        self.assertEqual([(c["id"], c["audio"], c["voice"], len(c["sentences"])) for c in m["clips"]],
                         [("intro", "intro.wav", "film-narrator", 2), ("s02", "s02.wav", "default", 1)])
        for c in m["clips"]:
            with wave.open(str(out / c["audio"])) as w:
                self.assertEqual(round(w.getnframes() / w.getframerate(), 3), c["duration"])
            self.assertEqual(c["sentences"][0]["start"], 0.0)  # times are from the clip's own start
            self.assertEqual(c["frames"], round(c["duration"] * 30))
        self.assertAlmostEqual(m["duration"], sum(c["duration"] for c in m["clips"]), places=3)
        # Text: a blank line between clips, numbered in order.
        text = self.dir / "shots.txt"
        text.write_text("First clip. Two sentences.\n\nSecond clip.\n")
        self.assertEqual(self.run_cli("clips", str(text), "-o", str(self.dir / "t"), "-q")[0], 0)
        self.assertEqual([c["id"] for c in json.loads((self.dir / "t" / "clips.json").read_text())["clips"]], ["001", "002"])

    def test_voices_design_and_clone(self):
        code, printed, _ = self.run_cli("voices")
        self.assertEqual((code, printed.splitlines()[0]), (0, "default (default)\tclip"))
        code, printed, _ = self.run_cli("design", "film-gran", "--describe", "kind Welsh grandmother")
        self.assertEqual((code, printed.strip()), (0, "designed film-gran: design: kind Welsh grandmother"))
        code, _, err = self.run_cli("design", "film-x", "--describe", "full")
        self.assertEqual(code, 1)
        self.assertIn("no room on the GPU", err)
        clip = self.dir / "guy.m4a"
        clip.write_bytes(b"the recording's bytes")
        code, printed, _ = self.run_cli("clone", "film-guy", "--audio", str(clip), "--text", "Exactly this.", "--consent", "Guy agreed", "--about", "calm")
        self.assertEqual(code, 0, printed)
        self.assertEqual(self.fake.cloned[0], {"name": "film-guy", "audio": b"the recording's bytes", "text": "Exactly this.",
                                               "consent": "Guy agreed", "about": "calm"})
        code, printed, _ = self.run_cli("clone", "film-ann", "--audio", str(clip), "--consent", "Ann agreed")
        self.assertIn("what was heard", printed)
        with self.assertRaises(SystemExit):  # consent is required
            self.run_cli("clone", "film-bob", "--audio", str(clip))

    def test_no_key_is_said_plainly(self):
        os.environ.pop("VOICE_KEY")
        os.environ["XDG_CONFIG_HOME"] = str(self.dir / "nowhere")
        self.addCleanup(os.environ.pop, "XDG_CONFIG_HOME", None)
        cwd = os.getcwd()
        os.chdir(self.dir)
        self.addCleanup(os.chdir, cwd)
        code, _, err = self.run_cli("voices")
        self.assertEqual(code, 1)
        self.assertIn("voice login", err)

    def test_login_checks_the_key_then_keeps_it_for_this_user_alone(self):
        os.environ.pop("VOICE_KEY")
        os.environ["XDG_CONFIG_HOME"] = str(self.dir / "config")
        self.addCleanup(os.environ.pop, "XDG_CONFIG_HOME", None)
        cwd = os.getcwd()
        os.chdir(self.dir)
        self.addCleanup(os.chdir, cwd)
        saved = self.dir / "config" / "voice" / "key"

        code, _, err = self.run_cli("login", "--key", "wrong")
        self.assertEqual(code, 1)
        self.assertIn("wasn't accepted", err)
        self.assertFalse(saved.exists())

        code, out, _ = self.run_cli("login", "--key", f"  {KEY}\n")
        self.assertEqual(code, 0)
        self.assertNotIn(KEY, out)
        self.assertEqual(saved.read_text(), KEY + "\n")
        self.assertEqual(saved.stat().st_mode & 0o777, 0o600)
        code, out, _ = self.run_cli("voices")
        self.assertEqual(code, 0)
        self.assertIn("film-narrator", out)


if __name__ == "__main__":
    unittest.main()
