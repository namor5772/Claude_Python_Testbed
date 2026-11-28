"""Hands-free: cutting what was said out of an open microphone (2026-11-29).

With an instruction's Hands-free setting on, the Agent Request dialog listens
for as long as it waits: no button starts or ends a recording, so something
has to decide where an utterance begins and ends. That is the `Segmenter`
here. It is fed the microphone's sound a tenth of a second at a time, follows
how loud the room itself is, and returns the sound of an utterance — from
just before the level rose to the pause that follows — the moment one has
ended. What turns that sound into words, and what is done with them, is
voice_mixin's `_VoiceEar` and the dialog.

Pure: 16-bit little-endian mono PCM in, PCM out; no Tk, no audio device, no
network (tests/test_handsfree.py drives it with synthetic sound). Built first
for the owner's robot (the `robot` repository's robot/handsfree.py), whose
thresholds were found by measurement on its microphone and are kept: they are
ratios to the room's own level, so the same figures serve another microphone.
"""

import array
import collections
import math
import sys

CHUNKS_PER_SECOND = 10

# A microphone that has just been opened starts with a thump and takes most
# of a second to settle (measured on the robot: 7,100, then 2,500, then 600
# to 1,300 for seven tenths, in a room whose own level was 300). That much is
# not looked at.
LEAD_IN_CHUNKS = 10
PRE_ROLL_CHUNKS = 5     # kept from before the level rose: the start of a word is soft
START_WINDOW = 4        # speech has started when 3 of the last 4 tenths were loud
START_LOUD = 3
END_QUIET_CHUNKS = 15   # and has ended after a second and a half of quiet
TAIL_CHUNKS = 3         # of which this much is kept
MAX_CHUNKS = 600        # a minute: longer than that is cut and handed over as it is
MIN_LOUD_CHUNKS = 3     # less than this in all was a click, not a word

MIN_FLOOR = 40.0        # a room is never taken to be quieter than this

LISTENING, HEARING, WORKING = "listening", "hearing", "working"

# In front of a reply that was spoken, not typed — in the output pane's "You:"
# echo, and in the transcript the remembering model reads (myagent/memory.py),
# which is told to trust such a line less: it can be misheard, and it can be
# somebody else's voice.
HEARD_MARK = "(heard) "


def chunk_bytes(samplerate):
    """The size of a tenth of a second of 16-bit mono sound at `samplerate`."""
    return max(2, int(samplerate) // CHUNKS_PER_SECOND * 2)


def level(chunk):
    """How loud a piece of 16-bit sound is: the RMS of its samples around
    their own average, so that a microphone's steady offset counts as nothing."""
    samples = array.array("h")
    samples.frombytes(chunk[:len(chunk) - len(chunk) % 2])
    if not samples:
        return 0.0
    if sys.byteorder == "big":
        samples.byteswap()
    mean = sum(samples) / len(samples)
    return math.sqrt(max(0.0, sum(s * s for s in samples) / len(samples) - mean * mean))


class Segmenter:
    """Cuts what was said out of a stream of sound, a tenth of a second at a
    time.

    `feed` takes each chunk and returns the sound of an utterance when one
    has just ended, else None. The room's own level (`floor`) is followed all
    the time, so the same code serves a quiet room and a noisy one."""

    def __init__(self):
        self.floor = None
        self.hearing = False
        self._seen = 0
        self._recent = collections.deque(maxlen=START_WINDOW)
        # The pre-roll, and the loud tenths that came before speech was sure.
        self._before = collections.deque(maxlen=PRE_ROLL_CHUNKS + START_LOUD - 1)
        self._kept = []
        self._levels = []
        self._loud = 0
        self._quiet_run = 0
        self.last_levels = []   # of the utterance returned last

    def _start_level(self):
        return max(self.floor * 2.5, self.floor + 300.0)

    def _end_level(self):
        return max(self.floor * 1.6, self.floor + 150.0)

    def feed(self, chunk):
        self._seen += 1
        if self._seen <= LEAD_IN_CHUNKS:
            return None
        loud = level(chunk)
        if self.floor is None:
            # The first tenth is taken for the room. Should somebody be
            # talking already, the level comes down within a second of their
            # stopping.
            self.floor = max(MIN_FLOOR, loud)
        if not self.hearing:
            return self._while_quiet(chunk, loud)
        return self._while_hearing(chunk, loud)

    def _while_quiet(self, chunk, loud):
        if loud < self.floor:               # the room is quieter than was thought: follow fast
            self.floor = max(MIN_FLOOR, 0.7 * self.floor + 0.3 * loud)
        elif loud < self._start_level():    # a little louder: follow slowly
            self.floor = 0.98 * self.floor + 0.02 * loud
        self._recent.append(loud >= self._start_level())
        if sum(self._recent) >= START_LOUD:
            self.hearing = True
            self._kept = list(self._before) + [chunk]
            self._levels = [loud]
            self._loud = sum(self._recent)
            self._quiet_run = 0
            self._recent.clear()
            self._before.clear()
        else:
            self._before.append(chunk)
        return None

    def _while_hearing(self, chunk, loud):
        self._kept.append(chunk)
        self._levels.append(loud)
        if loud >= self._end_level():
            self._quiet_run = 0
            if loud >= self._start_level():
                self._loud += 1
        else:
            self._quiet_run += 1
        if self._quiet_run < END_QUIET_CHUNKS and len(self._kept) < MAX_CHUNKS:
            return None
        kept, loud_chunks = self._kept, self._loud
        drop = max(0, self._quiet_run - TAIL_CHUNKS)
        if drop:
            kept = kept[:-drop]
        self.last_levels = self._levels
        self.hearing = False
        self._kept, self._quiet_run = [], 0
        if loud_chunks < MIN_LOUD_CHUNKS:
            return None
        return b"".join(kept)

    def not_speech(self):
        """The utterance returned last held no words: it was the room. Take
        the room to be that loud, so that the same noise does not start
        another."""
        if self.last_levels and self.floor is not None:
            typical = sorted(self.last_levels)[len(self.last_levels) // 2]
            self.floor = max(self.floor, typical / 2.0)

    def drop(self):
        """Forget the sound in hand — an utterance half heard, the pre-roll —
        and keep what is known of the room. For the moments the listener
        must not hear: the program itself is speaking, or the person has
        started to type."""
        self.hearing = False
        self._kept, self._levels = [], []
        self._loud = self._quiet_run = 0
        self._recent.clear()
        self._before.clear()
