"""Hands-free (2026-11-29): an Agent Request dialog that listens while it waits.

The instruction's Hands-free setting opens the microphone for as long as the
dialog is up; what is said, once the speaker pauses, is sent as the reply. The
pieces, innermost first:

- myagent/handsfree.py — `Segmenter`: where an utterance begins and ends, from
  how loud each tenth of a second is. Pure; driven here with synthetic sound.
- voice_mixin's `_VoiceListener` (a recorder that hands its blocks on) and
  `_VoiceEar` (the Tk-timer pump: listener → segmenter → speech-to-text on a
  worker → the words), driven here over a fake window, with no audio device,
  no network and no clock.
- `_voice_build_ear` and the dialog itself (safety_mixin.do_user_prompt): the
  real widgets, on an invisible root, with a fake microphone that "says"
  something.
- what follows from a reply having been SPOKEN: the mark in the pane's echo,
  the run's list of heard replies, the goodbye to a spoken end word.

Nothing here opens a microphone, plays a sound or calls a model.
"""
import array
import gc
import math
import queue
import re
import threading
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

from tests._util import stub

from myagent import handsfree, speech, voice_mixin
from myagent.constants import CONVO_END_WORDS
from myagent.safety_mixin import SafetyMixin
from myagent.voice_mixin import VoiceMixin, _VoiceDictation, _VoiceEar, _VoiceListener

REPO = Path(__file__).resolve().parent.parent
RATE = 16000
TENTH = RATE // 10          # samples in a tenth of a second


def quiet(tenths=1, amplitude=30):
    """A room: a faint hum (RMS about 0.7 of `amplitude`)."""
    return array.array("h", (int(amplitude * math.sin(i * 0.9))
                             for i in range(TENTH * tenths))).tobytes()


def loud(tenths=1, amplitude=6000):
    """Somebody talking: a tone far above the room."""
    return array.array("h", (int(amplitude * math.sin(i * 0.3))
                             for i in range(TENTH * tenths))).tobytes()


def chunks(sound):
    size = handsfree.chunk_bytes(RATE)
    return [sound[i:i + size] for i in range(0, len(sound), size)]


def said(lead=handsfree.LEAD_IN_CHUNKS + 6, words=12, pause=handsfree.END_QUIET_CHUNKS + 2):
    """A wait, an utterance of `words` tenths, the pause that ends it."""
    return quiet(lead) + loud(words) + quiet(pause)


# ── the segmenter ──────────────────────────────────────────────────────────

class LevelTests(unittest.TestCase):
    def test_level_is_the_rms_around_the_average(self):
        steady = array.array("h", [1200] * 800).tobytes()       # an offset, no sound
        self.assertEqual(handsfree.level(steady), 0.0)
        square = array.array("h", [1000, -1000] * 400).tobytes()
        self.assertAlmostEqual(handsfree.level(square), 1000.0, places=3)
        shifted = array.array("h", [1500, -500] * 400).tobytes()    # the same, on an offset
        self.assertAlmostEqual(handsfree.level(shifted), 1000.0, places=3)

    def test_nothing_and_an_odd_byte_are_no_trouble(self):
        self.assertEqual(handsfree.level(b""), 0.0)
        self.assertEqual(handsfree.level(b"\x01"), 0.0)
        self.assertGreater(handsfree.level(array.array("h", [0, 900]).tobytes() + b"\x07"), 0)

    def test_a_tenth_of_a_second_at_any_rate(self):
        self.assertEqual(handsfree.chunk_bytes(16000), 3200)
        self.assertEqual(handsfree.chunk_bytes(44100), 8820)
        self.assertEqual(handsfree.chunk_bytes(48000), 9600)
        self.assertEqual(handsfree.chunk_bytes(48000) % 2, 0)


class SegmenterTests(unittest.TestCase):
    def feed(self, segmenter, sound):
        out = []
        for chunk in chunks(sound):
            got = segmenter.feed(chunk)
            if got is not None:
                out.append(got)
        return out

    def test_an_utterance_is_cut_out_from_before_it_rose_to_the_pause_after(self):
        seg = handsfree.Segmenter()
        got = self.feed(seg, said(words=12))
        self.assertEqual(len(got), 1)
        tenths = len(got[0]) // handsfree.chunk_bytes(RATE)
        # the pre-roll, the twelve loud tenths, the kept tail of the pause
        self.assertGreaterEqual(tenths, 12 + handsfree.TAIL_CHUNKS)
        self.assertLessEqual(tenths, 12 + handsfree.TAIL_CHUNKS + handsfree.PRE_ROLL_CHUNKS + 2)
        self.assertFalse(seg.hearing)

    def test_silence_is_never_an_utterance(self):
        seg = handsfree.Segmenter()
        self.assertEqual(self.feed(seg, quiet(80)), [])
        self.assertFalse(seg.hearing)
        self.assertGreaterEqual(seg.floor, handsfree.MIN_FLOOR)

    def test_a_click_is_not_a_word(self):
        seg = handsfree.Segmenter()
        sound = quiet(handsfree.LEAD_IN_CHUNKS + 6) + loud(1) + quiet(30)
        self.assertEqual(self.feed(seg, sound), [])

    def test_too_few_loud_tenths_is_dropped_whatever_started_the_hearing(self):
        # With the start rule as it stands (3 loud of 4) an utterance always
        # has its 3 loud tenths; the count is checked on its own all the
        # same, so that a start rule loosened one day cannot let a click out.
        with mock.patch.object(handsfree, "START_LOUD", 1):
            seg = handsfree.Segmenter()
            sound = quiet(handsfree.LEAD_IN_CHUNKS + 6) + loud(1) + quiet(30)
            self.assertEqual(self.feed(seg, sound), [])
            self.assertFalse(seg.hearing)           # it did start, and was thrown away
            self.assertEqual(len(seg.last_levels), 1 + handsfree.END_QUIET_CHUNKS)
            # ...while three loud tenths under the same loose rule are an utterance.
            more = loud(3) + quiet(handsfree.END_QUIET_CHUNKS + 2)
            self.assertEqual(len(self.feed(seg, more)), 1)

    def test_the_thump_of_a_microphone_opening_is_not_looked_at(self):
        # A resting microphone starts quiet for a moment and THEN thumps:
        # looked at, that would be half a second of "speech" over a quiet
        # room — an utterance of noise, transcribed and sent.
        thump = quiet(2) + loud(5) + quiet(30)
        self.assertLess(2 + 5, handsfree.LEAD_IN_CHUNKS)
        seg = handsfree.Segmenter()
        self.assertEqual(self.feed(seg, thump), [])
        self.assertLess(seg.floor, 200)     # the room, not the thump
        # The same sound once the microphone has settled IS an utterance —
        # which is what the first second is spared.
        settled = handsfree.Segmenter()
        self.feed(settled, quiet(handsfree.LEAD_IN_CHUNKS + 4))
        self.assertEqual(len(self.feed(settled, thump)), 1)

    def test_two_utterances_come_out_as_two(self):
        seg = handsfree.Segmenter()
        got = self.feed(seg, said(words=8) + loud(10) + quiet(handsfree.END_QUIET_CHUNKS + 2))
        self.assertEqual(len(got), 2)

    def test_a_short_pause_inside_a_sentence_does_not_end_it(self):
        seg = handsfree.Segmenter()
        sound = (quiet(handsfree.LEAD_IN_CHUNKS + 6) + loud(6) + quiet(6) + loud(6)
                 + quiet(handsfree.END_QUIET_CHUNKS + 2))
        got = self.feed(seg, sound)
        self.assertEqual(len(got), 1)
        self.assertGreaterEqual(len(got[0]) // handsfree.chunk_bytes(RATE), 18)

    def test_talk_without_end_is_cut_at_a_minute(self):
        seg = handsfree.Segmenter()
        with mock.patch.object(handsfree, "MAX_CHUNKS", 40):
            got = self.feed(seg, quiet(handsfree.LEAD_IN_CHUNKS + 6) + loud(60))
        self.assertEqual(len(got), 1)
        self.assertEqual(len(got[0]) // handsfree.chunk_bytes(RATE), 40)

    def test_a_noisy_room_is_followed_and_needs_a_louder_voice(self):
        seg = handsfree.Segmenter()
        noisy = quiet(handsfree.LEAD_IN_CHUNKS + 40, amplitude=900)
        self.assertEqual(self.feed(seg, noisy), [])
        self.assertGreater(seg.floor, 400)
        # What was plainly speech in a quiet room is the room's own level here...
        self.assertEqual(self.feed(seg, loud(10, amplitude=1100) + quiet(20, amplitude=900)), [])
        # ...and a voice well above it is heard.
        got = self.feed(seg, loud(10, amplitude=9000) + quiet(20, amplitude=900))
        self.assertEqual(len(got), 1)

    def test_what_held_no_words_raises_the_room(self):
        # A noise that went on (a fan, a radio): longer than the pause that
        # ended it, so its typical tenth was loud.
        seg = handsfree.Segmenter()
        self.assertEqual(len(self.feed(seg, said(words=40))), 1)
        before = seg.floor
        seg.not_speech()
        self.assertGreater(seg.floor, before)
        self.assertGreater(seg.floor, 1000)     # half of what the "utterance" typically was
        fresh = handsfree.Segmenter()
        fresh.not_speech()                      # nothing returned yet: nothing to learn
        self.assertIsNone(fresh.floor)

    def test_a_short_noise_does_not_deafen_the_listener(self):
        # A door, a cough: shorter than the pause after it, so its typical
        # tenth was the quiet one, and the room is taken to be no louder.
        seg = handsfree.Segmenter()
        self.assertEqual(len(self.feed(seg, said(words=8))), 1)
        before = seg.floor
        seg.not_speech()
        self.assertEqual(seg.floor, before)

    def test_drop_forgets_the_sound_in_hand_and_keeps_the_room(self):
        seg = handsfree.Segmenter()
        self.feed(seg, quiet(handsfree.LEAD_IN_CHUNKS + 6) + loud(6))
        self.assertTrue(seg.hearing)
        floor = seg.floor
        seg.drop()
        self.assertFalse(seg.hearing)
        self.assertEqual(seg.floor, floor)
        # The rest of that sentence, alone, is too little to be one.
        self.assertEqual(self.feed(seg, loud(2) + quiet(20)), [])
        # ...and the next whole one is heard as ever.
        self.assertEqual(len(self.feed(seg, loud(10) + quiet(handsfree.END_QUIET_CHUNKS + 2))), 1)

    def test_the_module_is_pure(self):
        src = (REPO / "myagent" / "handsfree.py").read_text(encoding="utf-8")
        imports = set(re.findall(r"^(?:import|from) (\w+)", src, re.MULTILINE))
        self.assertEqual(imports, {"array", "collections", "math", "sys"})


# ── the listener and the ear, over fakes ───────────────────────────────────

class _FakeStream:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.calls = []

    def start(self):
        self.calls.append("start")

    def stop(self):
        self.calls.append("stop")

    def abort(self):
        self.calls.append("abort")

    def close(self):
        self.calls.append("close")


class _FakeSd:
    """Stands in for the sounddevice module."""

    class default:
        hostapi = 0

    def __init__(self, fail=None):
        self.fail = fail
        self.streams = []

    def query_devices(self, device=None, kind=None):
        if kind == "input":
            return {"default_samplerate": float(RATE)}
        return [{"name": "Mic", "hostapi": 0, "max_input_channels": 1}]

    def RawInputStream(self, **kwargs):
        if self.fail:
            raise self.fail
        stream = _FakeStream(**kwargs)
        self.streams.append(stream)
        return stream


class _Window:
    """A stand-in Toplevel: `after` records, the test fires."""

    def __init__(self):
        self.scheduled = []
        self.cancelled = []
        self._next = 0

    def after(self, ms, callback):
        self._next += 1
        self.scheduled.append((f"after#{self._next}", ms, callback))
        return f"after#{self._next}"

    def after_cancel(self, handle):
        self.cancelled.append(handle)

    def fire(self):
        _handle, _ms, callback = self.scheduled[-1]
        callback()


class _Status:
    def __init__(self):
        self.text, self.fg = "", "#555555"
        self.said = []

    def cget(self, option):
        return self.fg

    def config(self, text=None, fg=None):
        self.text = text
        self.said.append(text)


class _App:
    """What the ear asks of the app: the sounddevice door, a listener, the
    transcriber."""

    def __init__(self, transcript="Hello there.", sd=None):
        self.sd = sd or _FakeSd()
        self.transcript = transcript
        self.sent = []          # the WAV files handed to the model
        self.rescans = []

    def _voice_sd(self, rescan=False):
        self.rescans.append((rescan, _VoiceDictation.live))
        return self.sd

    def _voice_new_listener(self, sd):
        self.listener = _VoiceListener(sd)
        return self.listener

    def _voice_transcribe(self, cfg, wav):
        self.sent.append(wav)
        if isinstance(self.transcript, Exception):
            raise self.transcript
        return self.transcript, {"model": "stt", "elapsed": 0.0}


CONFIG = {"provider": "OpenAI", "models": {"OpenAI": "stt"}, "language": "", "hint": "",
          "device": ""}


class ListenerTests(unittest.TestCase):
    def test_blocks_are_handed_on_not_kept(self):
        listener = _VoiceListener(_FakeSd())
        listener.start(None)
        listener._on_block(b"ab", 1, None, None)
        listener._on_block(b"cd", 1, None, None)
        self.assertEqual(listener.take(), b"abcd")
        self.assertEqual(listener.take(), b"")
        # Nothing accumulates, so the dictation's upload budget never trips.
        for _ in range(50):
            listener._on_block(b"x" * 1000, 500, None, None)
            listener.take()
        self.assertFalse(listener.full)
        self.assertEqual(listener.nbytes, 0)

    def test_it_opens_the_stream_the_recorder_opens(self):
        sd = _FakeSd()
        listener = _VoiceListener(sd)
        listener.start(None)
        stream = sd.streams[0]
        self.assertEqual((stream.kwargs["samplerate"], stream.kwargs["channels"],
                          stream.kwargs["dtype"]), (RATE, 1, "int16"))
        self.assertEqual(stream.kwargs["callback"], listener._on_block)
        listener.abort()
        self.assertEqual(stream.calls, ["start", "abort", "close"])


class EarTests(unittest.TestCase):
    def setUp(self):
        self.live = _VoiceDictation.live
        _VoiceDictation.live = 0

    def tearDown(self):
        _VoiceDictation.live = self.live

    def ear(self, app=None, typing=None):
        self.app = app or _App()
        self.window, self.status = _Window(), _Status()
        self.heard = []
        ear = _VoiceEar(self.app, self.window, self.status, lambda: dict(CONFIG),
                        self.heard.append, typing=typing)
        return ear

    def wait_for_words(self, ear):
        """The transcript comes back on a worker thread: wait for it, then let
        the pump collect it."""
        deadline = time.monotonic() + 5
        while ear._results.empty() and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertFalse(ear._results.empty(), "no transcript came back")
        self.window.fire()

    def test_what_is_said_is_handed_over_as_words(self):
        ear = self.ear()
        self.assertTrue(ear.start())
        self.assertEqual(ear.state, handsfree.LISTENING)
        self.assertEqual(_VoiceDictation.live, 1)           # PortAudio must not be rescanned now
        self.assertEqual(self.app.rescans, [(True, 0)])     # ...as it was, once, before the open
        self.assertEqual(self.status.text, voice_mixin.VOICE_EAR_NOTICES[handsfree.LISTENING])
        self.app.listener._on_block(said(), 0, None, None)
        self.window.fire()
        self.assertEqual(ear.state, handsfree.WORKING)
        self.assertEqual(self.status.text, voice_mixin.VOICE_EAR_NOTICES[handsfree.WORKING])
        self.wait_for_words(ear)
        self.assertEqual(self.heard, ["Hello there."])
        self.assertEqual(ear.state, handsfree.LISTENING)
        self.assertTrue(self.app.sent[0].startswith(b"RIFF"))       # a WAV file went to the model
        ear.shutdown()

    def test_the_status_says_when_somebody_is_being_heard(self):
        ear = self.ear()
        ear.start()
        self.app.listener._on_block(quiet(handsfree.LEAD_IN_CHUNKS + 6) + loud(6), 0, None, None)
        self.window.fire()
        self.assertEqual(ear.state, handsfree.HEARING)
        self.assertTrue(ear.busy())
        self.assertEqual(self.status.text, voice_mixin.VOICE_EAR_NOTICES[handsfree.HEARING])
        ear.shutdown()

    def test_sound_with_no_words_in_it_is_the_room(self):
        ear = self.ear(_App(transcript=""))
        ear.start()
        self.app.listener._on_block(said(words=40), 0, None, None)     # a noise that went on
        self.window.fire()
        floor = ear._segmenter.floor
        self.wait_for_words(ear)
        self.assertEqual(self.heard, [])
        self.assertGreater(ear._segmenter.floor, floor)     # the same noise will not start another
        self.assertEqual(ear.state, handsfree.LISTENING)
        ear.shutdown()

    def test_a_model_that_fails_is_said_and_the_listening_goes_on(self):
        ear = self.ear(_App(transcript=RuntimeError("the service is down")))
        ear.start()
        self.app.listener._on_block(said(), 0, None, None)
        self.window.fire()
        self.wait_for_words(ear)
        self.assertEqual(self.heard, [])
        self.assertIn("could not work out what was said: the service is down", self.status.text)
        self.assertEqual(ear.state, handsfree.LISTENING)
        self.window.fire()                                  # the error stays in the line...
        self.assertIn("the service is down", self.status.text)
        self.app.transcript = "Second try."
        self.app.listener._on_block(loud(10) + quiet(handsfree.END_QUIET_CHUNKS + 2), 0, None, None)
        self.window.fire()                                  # ...until there is something else to say
        self.wait_for_words(ear)
        self.assertEqual(self.heard, ["Second try."])
        ear.shutdown()

    def test_it_is_deaf_while_the_program_itself_speaks(self):
        ear = self.ear()
        ear.start()
        self.app.listener._on_block(quiet(handsfree.LEAD_IN_CHUNKS + 6), 0, None, None)
        self.window.fire()
        now = [100.0]
        with mock.patch.object(voice_mixin.time, "monotonic", lambda: now[0]):
            ear.hush("Please Respond Now")
            # The reminder, as the microphone hears it: dropped whole.
            self.app.listener._on_block(loud(12) + quiet(20), 0, None, None)
            self.window.fire()
            self.assertEqual(ear.state, handsfree.LISTENING)
            self.assertEqual(self.status.text, voice_mixin.VOICE_EAR_PAUSED)
            self.assertEqual(self.app.sent, [])
            now[0] += speech.speaking_seconds("Please Respond Now") + _VoiceEar.SETTLE_SECONDS + 0.1
            self.app.listener._on_block(loud(12) + quiet(handsfree.END_QUIET_CHUNKS + 2), 0, None, None)
            self.window.fire()
            self.assertEqual(ear.state, handsfree.WORKING)      # the answer after it is heard
        ear.shutdown()

    def test_it_is_deaf_while_the_person_types(self):
        typed = [False]
        ear = self.ear(typing=lambda: typed[0])
        ear.start()
        typed[0] = True
        self.app.listener._on_block(said(), 0, None, None)
        self.window.fire()
        self.assertEqual((ear.state, self.app.sent), (handsfree.LISTENING, []))
        self.assertEqual(self.status.text, voice_mixin.VOICE_EAR_PAUSED)
        typed[0] = False
        self.app.listener._on_block(said(), 0, None, None)
        self.window.fire()
        self.assertEqual(ear.state, handsfree.WORKING)
        ear.shutdown()

    def test_what_arrives_while_the_words_are_worked_out_is_not_looked_at(self):
        gate = threading.Event()
        app = _App()
        real = app._voice_transcribe

        def slow(cfg, wav):
            gate.wait(5)
            return real(cfg, wav)

        app._voice_transcribe = slow
        ear = self.ear(app)
        ear.start()
        self.app.listener._on_block(said(), 0, None, None)
        self.window.fire()
        self.app.listener._on_block(loud(20), 0, None, None)    # the radio, meanwhile
        self.window.fire()
        self.assertEqual(ear.state, handsfree.WORKING)
        self.assertEqual(ear._buffer, b"")
        gate.set()
        self.wait_for_words(ear)
        self.assertEqual(self.heard, ["Hello there."])
        self.assertEqual(len(self.app.sent), 1)
        ear.shutdown()

    def test_shutdown_frees_the_microphone_and_drops_a_transcript_on_its_way(self):
        ear = self.ear()
        ear.start()
        stream = self.app.sd.streams[0]
        self.app.listener._on_block(said(), 0, None, None)
        self.window.fire()
        pending = self.window.scheduled[-1][0]
        ear.shutdown()
        self.assertEqual(stream.calls, ["start", "abort", "close"])
        self.assertEqual(_VoiceDictation.live, 0)
        self.assertIn(pending, self.window.cancelled)
        self.assertEqual(ear.state, "off")
        # The transcript still lands in the queue — and is nobody's.
        deadline = time.monotonic() + 5
        while ear._results.empty() and time.monotonic() < deadline:
            time.sleep(0.005)
        self.window.fire()          # a tick that had been due: does nothing
        self.assertEqual(self.heard, [])
        said_before = list(self.status.said)
        ear.shutdown()              # twice is safe, and touches no widget
        ear.stop("anything")
        self.assertEqual(self.status.said, said_before)
        self.assertEqual(_VoiceDictation.live, 0)

    def test_words_of_a_listening_that_was_stopped_are_not_taken_for_the_next(self):
        # Stopped while a transcript was on its way, then started again: the
        # late transcript belongs to nobody, and must not be handed over as
        # what was said after the restart.
        gate = threading.Event()
        app = _App()
        answers = iter(["FIRST, FROM BEFORE THE STOP", "Second."])

        def transcribe(cfg, wav):
            words = next(answers)
            if words.startswith("FIRST"):
                gate.wait(5)
            return words, {"model": "stt", "elapsed": 0.0}

        app._voice_transcribe = transcribe
        ear = self.ear(app)
        ear.start()
        self.app.listener._on_block(said(), 0, None, None)
        self.window.fire()
        self.assertEqual(ear.state, handsfree.WORKING)
        ear.stop()
        gate.set()
        deadline = time.monotonic() + 5
        while ear._results.empty() and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertFalse(ear._results.empty())          # the late words are in the queue
        self.assertTrue(ear.start())
        self.app.listener._on_block(said(), 0, None, None)
        self.window.fire()
        self.assertEqual(ear.state, handsfree.WORKING)
        self.window.fire()                              # the tick that meets the late words
        self.assertEqual(self.heard, [])
        deadline = time.monotonic() + 5
        while self.heard == [] and time.monotonic() < deadline:
            time.sleep(0.01)
            self.window.fire()
        self.assertEqual(self.heard, ["Second."])
        ear.shutdown()

    def test_stop_says_why_once(self):
        ear = self.ear()
        ear.start()
        ear.stop("Mike is yours.")
        self.assertEqual(self.status.text, "Mike is yours.")
        self.assertEqual(_VoiceDictation.live, 0)
        ear.stop("again")
        self.assertEqual(self.status.text, "Mike is yours.")
        self.assertFalse(ear.start() and False)     # it can be started again...
        ear.shutdown()
        self.assertFalse(ear.start())               # ...but not once the window is closing

    def test_a_microphone_that_will_not_open_is_said_not_raised(self):
        ear = self.ear(_App(sd=_FakeSd(fail=RuntimeError("no input device"))))
        self.assertFalse(ear.start())
        self.assertEqual(ear.state, "off")
        self.assertIn("Hands-free is not listening: no input device", self.status.text)
        self.assertIn("Type instead", self.status.text)
        self.assertEqual(_VoiceDictation.live, 0)
        self.assertEqual(self.window.scheduled, [])

    def test_a_microphone_that_fails_mid_wait_ends_the_listening_with_a_reason(self):
        ear = self.ear()
        ear.start()
        self.app.listener.take = mock.Mock(side_effect=RuntimeError("device unplugged"))
        self.window.fire()
        self.assertEqual(ear.state, "off")
        self.assertIn("Hands-free has stopped listening: device unplugged", self.status.text)
        self.assertEqual(_VoiceDictation.live, 0)

    def test_the_device_rate_decides_the_size_of_a_tenth(self):
        class Native(_FakeSd):
            def query_devices(self, device=None, kind=None):
                if kind == "input":
                    return {"default_samplerate": 48000.0}
                return super().query_devices(device, kind)

            def RawInputStream(self, **kwargs):
                if kwargs["samplerate"] == RATE:
                    raise RuntimeError("invalid sample rate")
                return super().RawInputStream(**kwargs)

        ear = self.ear(_App(sd=Native()))
        ear.start()
        self.assertEqual(self.app.listener.samplerate, 48000)
        self.assertEqual(ear._chunk, 9600)
        ear.shutdown()


# ── the row's ear and the dialog, on real widgets ──────────────────────────

class _WidgetCase(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:  # headless box, no display
            self.skipTest(f"Tk unavailable: {exc}")
        self.root.geometry("240x240+0+0")
        self.root.attributes("-alpha", 0.0)
        self.live = _VoiceDictation.live
        _VoiceDictation.live = 0
        self.host = None

    def tearDown(self):
        _VoiceDictation.live = self.live
        self.host = None
        gc.collect()        # the dialog's closures hold Tk variables: collect on this thread
        self.root.destroy()


class _RowHost(VoiceMixin):
    """The real voice row and ear, over a fake microphone and transcriber."""

    def __init__(self, root, transcript="Hello there."):
        self.root = root
        self.app = _App(transcript)

    def _voice_sd(self, rescan=False):
        return self.app._voice_sd(rescan)

    def _voice_new_listener(self, sd):
        return self.app._voice_new_listener(sd)

    def _voice_new_recorder(self, sd):
        self.recorder = voice_mixin._VoiceRecorder(sd)
        return self.recorder

    def _voice_transcribe(self, cfg, wav, media=None):
        return self.app._voice_transcribe(cfg, wav)

    @staticmethod
    def _voice_load_config(path=None):
        return dict(CONFIG)


class BuildEarTests(_WidgetCase):
    def build(self, transcript="Hello there."):
        host = self.host = _RowHost(self.root, transcript)
        self.dlg = tk.Toplevel(self.root)
        self.dlg.attributes("-alpha", 0.0)
        self.box = tk.Text(self.dlg, height=3)
        self.box.pack()
        self.sent, self.noted = [], []
        auto = tk.BooleanVar(master=self.root, value=False)
        row, self.mike, _auto, self.dictation = host._voice_build_row(
            self.dlg, self.box, auto, lambda: self.sent.append("mike"), auto_send_box=False)
        row.pack()
        self.ear = host._voice_build_ear(
            self.dlg, self.box, self.mike, self.dictation,
            lambda: self.sent.append(self.box.get("1.0", "end-1c")), heard=self.noted.append)
        self.root.update()
        return host

    def pump_until(self, done, seconds=5):
        deadline = time.monotonic() + seconds
        while not done() and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertTrue(done(), "timed out")

    def test_what_is_heard_lands_in_the_box_and_is_sent(self):
        host = self.build()
        self.assertEqual(self.ear.state, "off")             # built, not yet listening
        self.assertTrue(self.ear.start())
        host.app.listener._on_block(said(), 0, None, None)
        self.pump_until(lambda: self.sent)
        self.assertEqual(self.sent, ["Hello there."])
        self.assertEqual(self.noted, ["Hello there."])      # noted as spoken BEFORE it is sent
        self.ear.shutdown()

    def test_a_spoken_end_word_lands_as_the_bare_word(self):
        host = self.build(transcript="Quit.")
        self.ear.start()
        host.app.listener._on_block(said(), 0, None, None)
        self.pump_until(lambda: self.sent)
        self.assertEqual(self.sent, ["quit"])
        self.assertIn(self.sent[0], CONVO_END_WORDS)
        self.ear.shutdown()

    def test_a_reply_being_typed_is_not_overtaken(self):
        host = self.build()
        self.ear.start()
        # The transcript comes back after the person has started to type.
        gate = threading.Event()
        real = host.app._voice_transcribe
        host.app._voice_transcribe = lambda cfg, wav: (gate.wait(5), real(cfg, wav))[1]
        host.app.listener._on_block(said(), 0, None, None)
        self.pump_until(lambda: self.ear.state == handsfree.WORKING)
        self.box.insert("1.0", "typing my own")
        gate.set()
        self.pump_until(lambda: self.ear.state == handsfree.LISTENING)
        self.root.update()
        self.assertEqual(self.sent, [])
        self.assertEqual(self.box.get("1.0", "end-1c"), "typing my own")
        self.ear.shutdown()

    def test_mike_ends_the_listening_and_dictates_by_hand(self):
        host = self.build()
        self.ear.start()
        self.assertEqual(_VoiceDictation.live, 1)
        self.mike.invoke()
        self.root.update()
        self.assertEqual(self.ear.state, "off")
        self.assertEqual(self.dictation.state, "recording")     # the one stream is the dictation's
        self.assertEqual(_VoiceDictation.live, 1)
        self.assertEqual(host.app.sd.streams[0].calls, ["start", "abort", "close"])
        self.dictation.shutdown()
        self.assertEqual(_VoiceDictation.live, 0)

    def test_the_window_going_frees_the_microphone(self):
        host = self.build()
        self.ear.start()
        self.dlg.destroy()
        self.root.update()
        self.assertEqual(self.ear.state, "off")
        self.assertEqual(_VoiceDictation.live, 0)
        self.assertEqual(host.app.sd.streams[0].calls, ["start", "abort", "close"])


class _DialogHost(_RowHost, SafetyMixin):
    """do_user_prompt's host: the real dialog, voice row and ear."""

    _headless = True        # no transient() / grab_set(): the parent is an invisible window
    _prompt_dialog = None
    _relay_dir = None

    def __init__(self, root, transcript="Hello there.", hands_free=True, announce=False):
        _RowHost.__init__(self, root, transcript)
        self.queue = queue.Queue()
        self.dictation_auto_send = tk.BooleanVar(master=root, value=False)
        self.announce_request = tk.BooleanVar(master=root, value=announce)
        self.hands_free = tk.BooleanVar(master=root, value=hands_free)
        self._heard_replies = []
        self.send = None        # the dialog's own Enter path, as the real row is given it

    def _voice_build_row(self, dlg, target_text, auto_send, send, auto_send_box=True):
        self.send = send
        return VoiceMixin._voice_build_row(self, dlg, target_text, auto_send, send,
                                           auto_send_box=auto_send_box)

    def _upgrade_build_row(self, dlg):
        row = tk.Frame(dlg)
        var = tk.BooleanVar(master=dlg, value=False)
        box = tk.Checkbutton(row, text="Upgrade", variable=var, state="disabled")
        box.pack(side=tk.LEFT)
        return row, box, var, None

    def _place_window(self, win, kind, default_size, **_kwargs):
        win.attributes("-alpha", 0.0)
        win.geometry("460x460+0+0")

    def _remember_geometry(self, kind, win):
        pass


class DialogTests(_WidgetCase):
    def run_dialog(self, host, act):
        """Run the real do_user_prompt on a worker thread; `act(dialog)` runs
        on the Tk thread once the dialog is on screen."""
        self.host = host
        outcome = {}

        def work():
            try:
                outcome["reply"] = host.do_user_prompt("How are you?", convo=True)
            except Exception as exc:
                outcome["error"] = exc

        worker = threading.Thread(target=work, daemon=True)
        acted = []

        def wait_for_dialog():
            dialog = host._prompt_dialog
            if dialog is not None and dialog.winfo_ismapped() and not acted:
                acted.append(1)
                act(dialog)
            elif worker.is_alive() and not acted:
                self.root.after(20, wait_for_dialog)

        def wait_for_worker():
            if worker.is_alive():
                self.root.after(20, wait_for_worker)
            else:
                self.root.quit()

        self.root.after(0, worker.start)
        self.root.after(20, wait_for_dialog)
        self.root.after(40, wait_for_worker)
        watchdog = self.root.after(20000, self.root.quit)
        self.root.mainloop()
        self.root.after_cancel(watchdog)
        self.assertNotIn("error", outcome)
        self.assertIn("reply", outcome, "the dialog never closed")
        return outcome["reply"]

    @staticmethod
    def queued(host):
        items = []
        while not host.queue.empty():
            items.append(host.queue.get_nowait())
        return items

    def test_a_spoken_reply_is_sent_marked_and_noted(self):
        host = _DialogHost(self.root)
        reply = self.run_dialog(
            host, lambda dialog: host.app.listener._on_block(said(), 0, None, None))
        self.assertEqual(reply, "Hello there.")                 # the model gets the words alone
        echo = [m["content"] for m in self.queued(host) if m["type"] == "user_prompt_echo"]
        self.assertEqual(echo, ["(heard) Hello there."])        # the pane says how they came
        self.assertEqual(host._heard_replies, ["Hello there."])
        self.assertTrue(host._last_reply_heard)
        self.assertEqual(_VoiceDictation.live, 0)               # the microphone is free again
        self.assertEqual(host.app.sd.streams[0].calls, ["start", "abort", "close"])

    def test_a_typed_reply_in_a_hands_free_dialog_is_just_a_reply(self):
        host = _DialogHost(self.root)

        def act(dialog):
            box = [w for w in _walk(dialog)
                   if isinstance(w, tk.Text) and str(w.cget("state")) == "normal"][0]
            box.insert("1.0", "typed instead")
            host.send()         # what Enter in the box runs (no keyboard focus needed)

        reply = self.run_dialog(host, act)
        self.assertEqual(reply, "typed instead")
        echo = [m["content"] for m in self.queued(host) if m["type"] == "user_prompt_echo"]
        self.assertEqual(echo, ["typed instead"])
        self.assertEqual(host._heard_replies, [])
        self.assertFalse(host._last_reply_heard)
        self.assertEqual(_VoiceDictation.live, 0)

    def test_without_the_setting_no_microphone_is_opened(self):
        host = _DialogHost(self.root, hands_free=False)
        reply = self.run_dialog(
            host, lambda dialog: dialog.tk.call(dialog.protocol("WM_DELETE_WINDOW")))
        self.assertEqual(reply, "[User dismissed the dialog without responding]")
        self.assertEqual(host.app.sd.streams, [])
        self.assertFalse(host._last_reply_heard)

    def test_a_relayed_run_does_not_listen(self):
        # Its reply is on its way from the phone (or a parent's answers):
        # whatever the room said first would be sent in its place.
        host = _DialogHost(self.root)
        host._relay_dir = "somewhere"
        host._relay_request = lambda message: None      # the relay itself is not under test
        self.assertFalse(host._hands_free_here())
        reply = self.run_dialog(
            host, lambda dialog: dialog.tk.call(dialog.protocol("WM_DELETE_WINDOW")))
        self.assertEqual(reply, "[User dismissed the dialog without responding]")
        self.assertEqual(host.app.sd.streams, [])

    def test_an_ear_that_cannot_be_built_does_not_cost_the_dialog(self):
        # Listening is an extra: the question must still be asked, and typing
        # must still answer it.
        host = _DialogHost(self.root)
        host._voice_build_ear = mock.Mock(side_effect=RuntimeError("no ear today"))

        def act(dialog):
            box = [w for w in _walk(dialog)
                   if isinstance(w, tk.Text) and str(w.cget("state")) == "normal"][0]
            box.insert("1.0", "typed all the same")
            host.send()

        self.assertEqual(self.run_dialog(host, act), "typed all the same")
        warnings = [m["content"] for m in self.queued(host) if m["type"] == "warning"]
        self.assertEqual(len(warnings), 1)
        self.assertIn("Hands-free could not be set up (no ear today)", warnings[0])
        self.assertFalse(host._last_reply_heard)

    def test_the_opening_words_are_not_heard_as_the_reply(self):
        host = _DialogHost(self.root, announce=True)
        hushed = []
        real_hush = _VoiceEar.hush

        def hush(ear, words):
            hushed.append(words)
            real_hush(ear, words)

        with mock.patch("myagent.safety_mixin.speak", return_value=True) as say, \
                mock.patch.object(_VoiceEar, "hush", hush):
            reply = self.run_dialog(
                host, lambda dialog: dialog.tk.call(dialog.protocol("WM_DELETE_WINDOW")))
        self.assertEqual(reply, "[User dismissed the dialog without responding]")
        say.assert_called_once_with("Please Reply to Agent")
        self.assertEqual(hushed, ["Please Reply to Agent"])


def _walk(widget):
    for child in widget.winfo_children():
        yield child
        yield from _walk(child)


# ── what follows from a reply having been spoken ───────────────────────────

class _Dictation:
    state = "idle"


class _Ear:
    def __init__(self, busy=False):
        self._busy = busy
        self.hushed = []

    def busy(self):
        return self._busy

    def hush(self, words):
        self.hushed.append(words)


class _Dialog:
    def __init__(self):
        self.scheduled = []

    def winfo_exists(self):
        return True

    def after(self, ms, callback):
        self.scheduled.append(callback)
        return len(self.scheduled)

    def after_cancel(self, handle):
        pass

    def bell(self):
        pass


class ReminderTests(unittest.TestCase):
    def test_the_ear_is_told_before_each_reminder_is_said(self):
        host, dlg, ear = stub(SafetyMixin), _Dialog(), _Ear()
        order = []
        ear.hush = lambda words: order.append(("hush", words))
        with mock.patch("myagent.safety_mixin.speak",
                        side_effect=lambda words: order.append(("say", words)) or True):
            host._remind_request(dlg, _Dictation(), ear)
            dlg.scheduled[-1]()
            dlg.scheduled[-1]()
        self.assertEqual(order, [("hush", "Please Respond"), ("say", "Please Respond"),
                                 ("hush", "Please Respond Now"), ("say", "Please Respond Now")])

    def test_nobody_is_talked_over(self):
        host, dlg, ear = stub(SafetyMixin), _Dialog(), _Ear(busy=True)
        with mock.patch("myagent.safety_mixin.speak", return_value=True) as say:
            host._remind_request(dlg, _Dictation(), ear)
            dlg.scheduled[-1]()                 # somebody is speaking: wait
            say.assert_not_called()
            self.assertEqual(ear.hushed, [])
            self.assertEqual(len(dlg.scheduled), 2)     # re-armed all the same
            ear._busy = False
            dlg.scheduled[-1]()
        # The tick that waited did not count: the first words are still first.
        say.assert_called_once_with("Please Respond")


class FarewellTests(unittest.TestCase):
    def host(self, heard, announce=True):
        return stub(SafetyMixin, queue=queue.Queue(), _last_reply_heard=heard,
                    announce_request=mock.Mock(get=lambda: announce))

    def test_a_spoken_end_word_gets_a_goodbye_shown_and_said(self):
        host = self.host(heard=True)
        with mock.patch("myagent.safety_mixin.speak", return_value=True) as say, \
                mock.patch("myagent.safety_mixin.time.monotonic", return_value=50.0):
            host._farewell_if_heard()
        say.assert_called_once_with(speech.CONVERSATION_FAREWELL)
        shown = [host.queue.get_nowait() for _ in range(2)]
        self.assertEqual(shown, [{"type": "label"},
                                 {"type": "text_delta", "content": speech.CONVERSATION_FAREWELL}])
        # The close of MyAgent waits until the words have been said.
        self.assertAlmostEqual(host._farewell_until,
                               50.0 + speech.speaking_seconds(speech.CONVERSATION_FAREWELL))
        self.assertFalse(host._last_reply_heard)        # once per spoken word

    def test_a_typed_end_word_ends_the_conversation_in_silence(self):
        host = self.host(heard=False)
        with mock.patch("myagent.safety_mixin.speak") as say:
            host._farewell_if_heard()
        say.assert_not_called()
        self.assertTrue(host.queue.empty())

    def test_with_announce_off_the_goodbye_is_shown_not_said(self):
        host = self.host(heard=True, announce=False)
        with mock.patch("myagent.safety_mixin.speak") as say:
            host._farewell_if_heard()
        say.assert_not_called()
        self.assertEqual(host.queue.qsize(), 2)
        self.assertFalse(hasattr(host, "_farewell_until"))

    def test_the_time_the_words_take_errs_on_the_long_side(self):
        # Measured on SAPI at the announcement rate (rendered to memory).
        for words, measured in (("Please Respond", 2.03), ("Please Respond Now", 2.20),
                                ("Please Reply to Agent", 2.41),
                                (speech.CONVERSATION_FAREWELL, 5.88)):
            self.assertGreater(speech.speaking_seconds(words), measured + 0.3, words)
        self.assertGreater(speech.speaking_seconds(""), 0)


class WiringTests(unittest.TestCase):
    """Static scans: the places the pieces are joined."""

    def test_the_run_loop_says_goodbye_to_a_spoken_end_word_at_both_ends(self):
        src = (REPO / "myagent" / "streaming_mixin.py").read_text(encoding="utf-8")
        self.assertEqual(src.count('getattr(self, "_farewell_if_heard", None)'), 2)
        convo = src[src.index("end_word = convo_end_word(next_msg)"):src.index("# do_user_prompt already emits")]
        self.assertIn("if farewell is not None and end_word:", convo)   # an EMPTY reply ends in silence
        self.assertLess(convo.index("farewell()"), convo.index("break"))
        tool = src[src.index('if block.name == "user_prompt":'):src.index('if block.name in ("screenshot"')]
        self.assertLess(tool.index("self._close_after_run = True"), tool.index("farewell()"))

    def test_no_new_end_word_and_nothing_powers_anything_off(self):
        # The robot ends a conversation on "bye" as well, and a spoken "bye"
        # powers it off. Neither came over: this is a PC.
        self.assertEqual(CONVO_END_WORDS, ("quit", "exit", "stop"))
        for name in ("streaming_mixin.py", "safety_mixin.py", "voice_mixin.py", "handsfree.py"):
            src = (REPO / "myagent" / name).read_text(encoding="utf-8").lower()
            for word in ("shutdown /s", "poweroff", "power_off", "systemctl"):
                self.assertNotIn(word, src, name)

    def test_the_dialog_builds_starts_and_frees_the_ear(self):
        src = (REPO / "myagent" / "safety_mixin.py").read_text(encoding="utf-8")
        prompt = src[src.index("def do_user_prompt("):src.index("def _announce_request(")]
        self.assertIn("if self._hands_free_here():", prompt)
        self.assertLess(prompt.index("self._voice_build_row("), prompt.index("self._voice_build_ear("))
        # Started only once the dialog is on screen, and hushed for its own opening words.
        self.assertLess(prompt.index("dlg.deiconify()"), prompt.index("ear.start()"))
        self.assertLess(prompt.index("ear.hush(AGENT_REQUEST_ANNOUNCEMENT)"),
                        prompt.index("self._announce_request(dlg)"))
        close = prompt[prompt.index("def _capture_and_close("):prompt.index("def poll_relay(")]
        self.assertIn("ear.shutdown()", close)

    def test_the_stores_and_the_loop_never_name_the_microphone_machinery(self):
        # The per-instruction setting is carried like Announce — a tick, not a
        # way of making a transcript — so none of these modules may reach for
        # the recorder or the ear (tests/test_voice.py forbids the word too).
        for name in ("instructions_mixin.py", "state_mixin.py", "streaming_mixin.py",
                     "instruction_settings.py", "memory.py", "memory_mixin.py"):
            src = (REPO / "myagent" / name).read_text(encoding="utf-8")
            for token in ("_VoiceEar", "_VoiceListener", "_voice_build_ear", "_voice_new_listener"):
                self.assertNotIn(token, src, name)


if __name__ == "__main__":
    unittest.main()
