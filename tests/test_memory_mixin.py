"""What an instruction's runs remember — the app's side (memory_mixin, 2026-11-29).

tests/test_memory.py covers the files, the wording and the tool over temp
folders. This module covers what MyAgent does with them:

- waking: runs that were cut off are remembered first, the memory is appended
  to the run's frozen system prompt (once, at the end), the run is noted;
- falling asleep: one model call rewrites the memory and adds a diary entry —
  or none, when nothing is worth it, when MyAgent is closing, when STOP is
  pressed meanwhile; a failure leaves the note for the next start;
- the real stream_worker around both, and the cost-log line that carries what
  the remembering cost;
- the call itself per provider, over fake clients (the Anthropic shapes, the
  fallback to the run's own model);
- the Anthropic caller's split of the system prompt behind the cache marker;
- the manage_memories tool's dispatch, the editor's Memory box, the Memories
  window (real widgets on an invisible root).

No model is called, no microphone opened; every memory is in a temp folder.
"""
import datetime
import gc
import json
import os
import queue
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import myagent.streaming_mixin as sm
from myagent import constants, memory, memory_mixin
from myagent.anthropic_mixin import AnthropicMixin
from myagent.helpers import _ToolBlock
from myagent.memory_mixin import MEMORY_NEW, MEMORY_OFF, MemoryMixin
from myagent.skills_mixin import SkillsMixin
from myagent.ui_mixin import UIMixin
from tests._util import stub
from tests.test_costlog_run_fields import _Host as _LoopHost
from tests.test_fast_mode import _FakeStream, _WireHost, _bad_request

REPO = Path(__file__).resolve().parent.parent
REPLY = "<memory>\nThe people I know\nSam has a cat called Miso.\n</memory>\n<diary>\nWe talked about Sam's cat.\n</diary>"
USAGE = {"input_tokens": 500, "output_tokens": 50, "model": "claude-sonnet-5-6"}


class _Var:
    def __init__(self, value=False):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = bool(value)


class _Host(MemoryMixin):
    """A bare host: the memory folder is a test's own, the model call a fake."""

    def __init__(self, root, enabled=True, name="", provider="Anthropic", model="claude-opus-5"):
        self._memory_dir = root
        self.memory_enabled = _Var(enabled)
        self.memory_name = name
        self.provider, self.model = provider, model
        self.queue = queue.Queue()
        self.agent_instruction = "Chat with me about anything."
        self._run_system_prompt = "BASE PROMPT"
        self.stop_requested = False
        self.instructions = {}
        self.asked = []
        self.reply = REPLY

    def _load_saved_instructions(self):
        return self.instructions

    def _memory_ask(self, system, user):
        self.asked.append((system, user))
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply, dict(USAGE), "claude-sonnet-5-6"

    def said(self, kind=None):
        lines = []
        while not self.queue.empty():
            item = self.queue.get_nowait()
            if kind is None or item["type"] == kind:
                lines.append(item["content"])
        return lines


CHAT = [
    {"role": "user", "content": "Chat with me about anything."},
    {"role": "assistant", "content": "Hello. What is on your mind?"},
    {"role": "user", "content": "My cat is called Miso."},
    {"role": "assistant", "content": "A lovely name."},
]


class _Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.join(tmp.name, "memory")
        self.chats = os.path.join(tmp.name, "chats")
        os.makedirs(self.chats)
        patcher = mock.patch.object(memory_mixin, "CHATS_DIR", self.chats)
        patcher.start()
        self.addCleanup(patcher.stop)

    def store(self, name=""):
        return memory.Store(self.root, name)


# ── which memory ───────────────────────────────────────────────────────────

class OwnMemoryTests(_Case):
    def test_off_shared_named_and_a_name_that_will_not_do(self):
        self.assertIsNone(_Host(self.root, enabled=False, name="Otto")._memory_own())
        self.assertEqual(_Host(self.root)._memory_own(), "")
        self.assertEqual(_Host(self.root, name="Otto")._memory_own(), "Otto")
        # Never the shared memory instead: that would write where it was not meant to.
        self.assertIsNone(_Host(self.root, name="../escape")._memory_own())

    def test_a_host_without_the_setting_has_no_memory(self):
        self.assertIsNone(stub(MemoryMixin)._memory_own())

    def test_the_folder_is_the_shared_one_unless_a_test_says_otherwise(self):
        self.assertEqual(stub(MemoryMixin)._memory_root(), constants.MEMORY_DIR)
        self.assertEqual(os.path.basename(constants.MEMORY_DIR), "memory")


# ── waking ─────────────────────────────────────────────────────────────────

class WakeTests(_Case):
    def test_a_run_without_memory_is_left_alone(self):
        host = _Host(self.root, enabled=False)
        self.assertEqual(host._memory_wake("Chat_2026", "Chat"), [])
        self.assertEqual(host._run_system_prompt, "BASE PROMPT")
        self.assertIsNone(host._memory_run)
        self.assertIsNone(host._run_memory_block)
        self.assertFalse(os.path.exists(self.root))     # nothing is created by looking
        self.assertEqual(host.said(), [])

    def test_the_memory_is_appended_to_the_frozen_prompt_once_at_the_end(self):
        self.store().write("Sam has a cat called Miso.", "We met.", datetime.datetime(2026, 11, 28, 9),
                           datetime.datetime(2026, 11, 28, 9, 30))
        host = _Host(self.root)
        self.assertEqual(host._memory_wake("Chat_2026", "Chat"), [])
        prompt = host._run_system_prompt
        self.assertTrue(prompt.startswith("BASE PROMPT\n\nYour memory. You have lived before"))
        self.assertIn("--- What you remember ---\nSam has a cat called Miso.", prompt)
        self.assertIn("--- Your diary of the most recent conversations ---", prompt)
        self.assertIn(f"as text files in {self.chats}", prompt)     # where the records are
        self.assertEqual(prompt, "BASE PROMPT\n\n" + host._run_memory_block)
        self.assertEqual(host.said("tool_info"),
                         ["Memory 'shared': 6 words, 1 conversation in the diary.\n"])

    def test_the_first_run_is_told_it_has_no_memories_yet(self):
        host = _Host(self.root, name="Otto")
        host._memory_wake("Chat_2026", "Chat")
        self.assertIn("You have no memories yet", host._run_system_prompt)
        self.assertEqual(host.said("tool_info"),
                         ["Memory 'Otto': 0 words, 0 conversations in the diary.\n"])

    def test_the_run_is_noted_for_its_own_remembering(self):
        host = _Host(self.root, name="Otto")
        host._memory_wake("Chat_2026-11-29_101500", "Chat")
        store, entry = host._memory_run
        self.assertEqual(store.name, "Otto")
        self.assertEqual(entry["chat"], os.path.join(self.chats, "Chat_2026-11-29_101500.json"))
        self.assertEqual((entry["pid"], entry["instruction"]), (os.getpid(), "Chat"))
        self.assertEqual(self.store("Otto").pending(), [entry])

    def test_each_run_starts_with_no_spoken_replies(self):
        host = _Host(self.root, enabled=False)
        host._heard_replies = ["left over from the run before"]
        host._memory_wake("Chat", "Chat")
        self.assertEqual(host._heard_replies, [])

    def test_a_name_that_will_not_do_is_said_and_the_run_has_no_memory(self):
        host = _Host(self.root, name="a/b")
        self.assertEqual(host._memory_wake("Chat", "Chat"), [])
        self.assertEqual(host._run_system_prompt, "BASE PROMPT")
        warning = host.said("warning")
        self.assertEqual(len(warning), 1)
        self.assertIn("This run has no memory.", warning[0])

    def test_a_folder_that_cannot_be_used_is_a_warning_not_the_end_of_the_run(self):
        host = _Host(self.root)
        with mock.patch.object(memory.Store, "begin", side_effect=OSError("disk full")):
            self.assertEqual(host._memory_wake("Chat", "Chat"), [])
        self.assertIn("could not be used: disk full", host.said("warning")[0])
        self.assertIsNone(host._memory_run)

    def test_a_host_whose_prompt_is_not_frozen_gets_no_block(self):
        host = _Host(self.root)
        host._run_system_prompt = None      # a bare host without the freeze
        host._memory_wake("Chat", "Chat")
        self.assertIsNone(host._run_system_prompt)
        self.assertIsNone(host._run_memory_block)


# ── falling asleep ─────────────────────────────────────────────────────────

class SleepTests(_Case):
    def woken(self, **kwargs):
        host = _Host(self.root, **kwargs)
        host._memory_wake("Chat_2026", "Chat")
        host.said()
        return host

    def test_the_conversation_is_put_into_the_memory(self):
        host = self.woken()
        calls = host._memory_sleep(list(CHAT))
        self.assertEqual(calls, [(USAGE, "claude-sonnet-5-6")])
        store = self.store()
        self.assertEqual(store.memory(), "The people I know\nSam has a cat called Miso.")
        self.assertEqual(len(store.diary()), 1)
        self.assertTrue(store.diary()[0].endswith("We talked about Sam's cat."))
        self.assertEqual(store.pending(), [])           # the run is settled
        self.assertTrue(store.last_awake())
        self.assertIsNone(host._memory_run)
        self.assertEqual(host.said("tool_info"), ["Remembering this conversation...\n",
                                                  "Remembered, by claude-sonnet-5-6.\n"])

    def test_a_heading_the_model_puts_on_its_diary_entry_is_not_written_twice(self):
        # 2026-12-06: shown the earlier entries under their "## start to end"
        # line, the model opened its own the same way, and the file took it
        # under the program's heading — two "conversations" for one.
        self.store().write("Sam has a cat called Miso.", "We met.", datetime.datetime(2026, 11, 28, 9),
                           datetime.datetime(2026, 11, 28, 9, 30))
        host = self.woken()
        host.reply = ("<memory>\nThe people I know\nSam has a cat called Miso.\n</memory>\n"
                      "<diary>\n## 2026-11-29 10:15 to 10:20\nWe talked about Sam's cat.\n</diary>")
        host._memory_sleep(list(CHAT))
        store = self.store()
        with open(store.diary_file, encoding="utf-8") as f:
            headings = [line for line in f.read().splitlines() if line.startswith("## ")]
        self.assertEqual(len(headings), 2)                  # one a conversation, the program's
        self.assertNotIn("## 2026-11-29 10:15 to 10:20", headings)
        self.assertEqual(len(store.diary()), 2)
        self.assertTrue(store.diary()[1].endswith("\nWe talked about Sam's cat."))
        self.assertEqual(store.diary()[1].count("\n"), 1)   # its heading, then the sentence
        # ...and the model had been asked to leave the heading to the program.
        system, user = host.asked[-1]
        self.assertIn("Put no heading and no line of dates or times in front of it", system)
        again = _Host(self.root)
        again._memory_wake("Chat_2027", "Chat")
        self.assertIn("2 conversations in the diary", again.said("tool_info")[0])

    def test_the_remembering_model_reads_the_instruction_and_the_transcript(self):
        host = self.woken()
        host._heard_replies = ["My cat is called Miso."]
        host._memory_sleep(list(CHAT))
        system, user = host.asked[0]
        self.assertIn("Chat with me about anything.", system)       # what the agent is told anyway
        self.assertIn("you> Chat with me about anything.\nagent> Hello. What is on your mind?\n"
                      "you> (heard) My cat is called Miso.\nagent> A lovely name.", user)
        self.assertIn("(empty: the agent remembers nothing yet)", user)

    def test_a_run_nobody_answered_costs_no_call(self):
        host = self.woken()
        calls = host._memory_sleep([{"role": "user", "content": "Chat."},
                                    {"role": "assistant", "content": "Hello?"},
                                    {"role": "user", "content": "quit"}])
        self.assertEqual((calls, host.asked), ([], []))
        self.assertEqual(self.store().pending(), [])        # settled all the same
        self.assertEqual(self.store().memory(), "")

    def test_closing_myagent_does_not_wait_on_a_model(self):
        host = self.woken()
        host._closing = True
        self.assertEqual(host._memory_sleep(list(CHAT)), [])
        self.assertEqual(host.asked, [])
        self.assertEqual(len(self.store().pending()), 1)    # the next start remembers it

    def test_a_failed_call_is_a_warning_and_leaves_the_note(self):
        host = self.woken()
        host.reply = RuntimeError("529 overloaded")
        self.assertEqual(host._memory_sleep(list(CHAT)), [])
        self.assertIn("was not put into memory (529 overloaded)", host.said("warning")[0])
        self.assertEqual(len(self.store().pending()), 1)
        self.assertEqual(self.store().memory(), "")

    def test_a_reply_without_a_memory_writes_nothing(self):
        host = self.woken()
        host.reply = "I could not decide what to keep."
        self.assertEqual(host._memory_sleep(list(CHAT)), [])
        self.assertIn("the model's reply held no memory", host.said("warning")[0])
        self.assertEqual(self.store().memory(), "")
        self.assertEqual(len(self.store().pending()), 1)

    # 2026-12-27: Claude Sonnet 5.6, the remembering model from that day, keeps
    # the prompt's last rule to the letter — nothing worth keeping: the old
    # memory unchanged — and for a memory with nothing in it yet that is an
    # EMPTY block. It was read as a failed call: the conversation stayed owed,
    # and every later start paid for the same answer again, none of it logged
    # (7 of 8 real calls, and both runs of the day's live check).

    def test_nothing_to_keep_is_remembered_and_not_a_failure(self):
        host = self.woken()
        host.reply = "<memory>\n</memory>\n<diary>\nA check ran. Nothing new for my memory.\n</diary>"
        calls = host._memory_sleep(list(CHAT))
        self.assertEqual(calls, [(USAGE, "claude-sonnet-5-6")])     # the call was paid for: it is logged
        store = self.store()
        self.assertEqual(store.pending(), [])               # settled, so never asked for again
        self.assertEqual(store.memory(), "")
        self.assertFalse(os.path.exists(store.memory_file))
        self.assertTrue(store.diary()[0].endswith("A check ran. Nothing new for my memory."))
        self.assertEqual(host.said("tool_info"),
                         ["Remembering this conversation...\n",
                          "Remembered, by claude-sonnet-5-6: nothing new for the memory.\n"])
        again = _Host(self.root)
        self.assertEqual(again._memory_wake("Chat_2027", "Chat"), [])      # nothing to make up for
        self.assertIn("0 words, 1 conversation in the diary", again.said("tool_info")[0])
        self.assertIn("A check ran. Nothing new for my memory.", again._run_system_prompt)

    def test_an_empty_reply_cannot_blank_a_memory_that_holds_something(self):
        self.store().write("Sam has a cat called Miso.", "We met.", datetime.datetime(2026, 11, 28, 9),
                           datetime.datetime(2026, 11, 28, 9, 30))
        host = self.woken()
        host.reply = "<memory>\n</memory>\n<diary>\nNothing new.\n</diary>"
        self.assertEqual(len(host._memory_sleep(list(CHAT))), 1)
        store = self.store()
        self.assertEqual(store.memory(), "Sam has a cat called Miso.")
        self.assertEqual(store.versions(), [])              # nothing was replaced
        self.assertEqual((len(store.diary()), store.pending()), (2, []))

    def test_the_old_memory_returned_unchanged_is_not_written_again(self):
        # What Sonnet 5.6 does where there IS a memory (6 of 6 real calls):
        # the old text back, to the letter. Not a change: no new "earlier
        # state", and the pane says so.
        self.store().write("The people I know\nSam has a cat called Miso.", "We met.",
                           datetime.datetime(2026, 11, 28, 9), datetime.datetime(2026, 11, 28, 9, 30))
        host = self.woken()                                 # REPLY's memory is that very text
        self.assertEqual(len(host._memory_sleep(list(CHAT))), 1)
        store = self.store()
        self.assertEqual(store.memory(), "The people I know\nSam has a cat called Miso.")
        self.assertEqual(store.versions(), [])
        self.assertEqual(len(store.diary()), 2)
        self.assertEqual(host.said("tool_info")[-1],
                         "Remembered, by claude-sonnet-5-6: nothing new for the memory.\n")

    def test_stop_pressed_while_it_remembers_gives_it_up(self):
        host = self.woken()

        def ask(system, user):
            host.stop_requested = True      # STOP, meanwhile
            return REPLY, dict(USAGE), "claude-sonnet-5-6"

        host._memory_ask = ask
        self.assertEqual(host._memory_sleep(list(CHAT)), [])
        self.assertIn("it was stopped", host.said("warning")[0])
        self.assertEqual(self.store().memory(), "")
        self.assertEqual(len(self.store().pending()), 1)

    def test_a_run_that_was_stopped_is_remembered_all_the_same(self):
        # STOP ended the run; it is not a STOP of the remembering.
        host = self.woken()
        host.stop_requested = True
        self.assertEqual(len(host._memory_sleep(list(CHAT))), 1)
        self.assertEqual(self.store().pending(), [])

    def test_another_run_writing_the_memory_is_waited_for_then_given_up(self):
        host = self.woken()
        with mock.patch.object(memory_mixin, "MEMORY_LOCK_WAIT", 0), self.store().writing():
            self.assertEqual(host._memory_sleep(list(CHAT)), [])
        self.assertIn("another run is writing this memory", host.said("warning")[0])
        self.assertEqual(host.asked, [])                    # no call was paid for
        self.assertEqual(len(self.store().pending()), 1)

    def test_a_run_without_memory_has_nothing_to_do(self):
        host = _Host(self.root, enabled=False)
        host._memory_wake("Chat", "Chat")
        self.assertEqual(host._memory_sleep(list(CHAT)), [])
        self.assertEqual(host.said(), [])


# ── runs that were cut off ─────────────────────────────────────────────────

class UnfinishedTests(_Case):
    def chat_file(self, stem, messages=CHAT, **extra):
        path = os.path.join(self.chats, f"{stem}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"messages": messages, **extra}, f)
        return path

    def test_a_run_of_a_dead_process_is_remembered_before_this_one_is_told(self):
        path = self.chat_file("Chat_old", heard_replies=["My cat is called Miso."])
        self.store().begin(path, 999_999, datetime.datetime(2026, 11, 28, 9), instruction="Chat")
        host = _Host(self.root)
        host.instructions = {"Chat": {"text": "The saved instruction's text."}}
        host._is_pid_alive = lambda pid: False
        calls = host._memory_wake("Chat_new", "Chat")
        self.assertEqual(calls, [(USAGE, "claude-sonnet-5-6")])
        system, user = host.asked[0]
        self.assertIn("The saved instruction's text.", system)
        self.assertIn("you> (heard) My cat is called Miso.", user)      # the file names what was spoken
        # ...and what it held is part of what THIS run is told.
        self.assertIn("Sam has a cat called Miso.", host._run_system_prompt)
        pending = self.store().pending()
        self.assertEqual([e["chat"] for e in pending], [os.path.join(self.chats, "Chat_new.json")])
        self.assertEqual(host.said("tool_info")[0], "Remembering an earlier conversation first...\n")

    def test_a_run_still_going_in_another_window_is_left_alone(self):
        path = self.chat_file("Chat_other")
        self.store().begin(path, 4242, instruction="Chat")
        host = _Host(self.root)
        host._is_pid_alive = lambda pid: pid == 4242
        self.assertEqual(host._memory_wake("Chat_new", "Chat"), [])
        self.assertEqual(host.asked, [])
        self.assertEqual(len(self.store().pending()), 2)

    def test_an_earlier_run_of_this_very_process_has_ended(self):
        # Runs are one at a time: a note this process left is of a run that
        # is over (its remembering failed, or the window stayed open).
        path = self.chat_file("Chat_earlier")
        self.store().begin(path, os.getpid(), instruction="Chat")
        host = _Host(self.root)
        host._is_pid_alive = lambda pid: True       # we ARE alive: that must not count
        self.assertEqual(len(host._memory_wake("Chat_new", "Chat")), 1)
        self.assertEqual(len(self.store().pending()), 1)

    def test_a_run_killed_before_its_first_save_is_settled_without_a_call(self):
        self.store().begin(os.path.join(self.chats, "never_saved.json"), 999_999)
        host = _Host(self.root)
        self.assertEqual(host._memory_wake("Chat_new", "Chat"), [])
        self.assertEqual(host.asked, [])
        self.assertEqual(len(self.store().pending()), 1)        # this run's note alone

    def test_one_that_fails_again_stays_noted_and_the_run_goes_on(self):
        path = self.chat_file("Chat_old")
        self.store().begin(path, 999_999)
        host = _Host(self.root)
        host.reply = RuntimeError("no network")
        self.assertEqual(host._memory_wake("Chat_new", "Chat"), [])
        self.assertIn("no network", host.said("warning")[0])
        self.assertEqual(len(self.store().pending()), 2)
        self.assertIsNotNone(host._memory_run)

    def test_what_the_chat_file_saves_names_the_spoken_replies(self):
        src = (REPO / "myagent" / "chat_mixin.py").read_text(encoding="utf-8")
        save = src[src.index("def _auto_save_on_close("):src.index("# ── Image Attachment")]
        self.assertIn('"heard_replies": list(getattr(self, "_heard_replies", None) or ())', save)


# ── the real run loop around both ──────────────────────────────────────────

class _RunHost(_LoopHost, _Host, SkillsMixin):
    """test_costlog_run_fields' two-call stream_worker host (a tool call, then
    the end of the turn) with a memory: each call records the prompt it sends."""

    def __init__(self, root, second_call="end", enabled=True):
        _LoopHost.__init__(self, second_call=second_call, instruction="Chat")
        _Host.__init__(self, root, enabled=enabled, model="claude-sonnet-5")
        self._run_system_prompt = None
        self.system_prompt, self.skills = "You are an agent.", {}
        self._run_chat_name = "Chat_2026-11-29_101500"
        self.prompts_sent = []
        self.notes = []

    def _tool_info(self, message):
        self.notes.append(message)

    def _stream_anthropic_call(self, messages, max_retries, label_emitted):
        self.prompts_sent.append(self._build_system_prompt())
        return super()._stream_anthropic_call(messages, max_retries, label_emitted)


class StreamWorkerTests(_Case):
    def setUp(self):
        super().setUp()
        self.log = os.path.join(os.path.dirname(self.root), "APICostLog_test.txt")
        patcher = mock.patch.object(sm, "APICOST_LOG_FILE", self.log)
        patcher.start()
        self.addCleanup(patcher.stop)

    def fields(self):
        with open(self.log, encoding="utf-8") as f:
            lines = f.read().splitlines()
        self.assertEqual(len(lines), 1)
        return lines[0].split(";")

    def test_every_call_of_the_run_is_told_the_same_memory(self):
        self.store().write("Sam has a cat called Miso.", "We met.", datetime.datetime(2026, 11, 28, 9),
                           datetime.datetime(2026, 11, 28, 9, 30))
        host = _RunHost(self.root)
        host.stream_worker([{"role": "user", "content": "go"}])
        self.assertEqual(len(host.prompts_sent), 2)
        self.assertEqual(host.prompts_sent[0], host.prompts_sent[1])
        self.assertTrue(host.prompts_sent[0].startswith("You are an agent.\n\nYour memory."))
        self.assertIn("Sam has a cat called Miso.", host.prompts_sent[0])
        self.assertIsNone(host._run_system_prompt)      # let go with the run
        self.assertIsNone(host._run_memory_block)

    def test_the_run_is_remembered_when_it_ends(self):
        host = _RunHost(self.root)
        host.stream_worker([{"role": "user", "content": "go"}])
        self.assertEqual(self.store().memory(), "The people I know\nSam has a cat called Miso.")
        self.assertEqual(self.store().pending(), [])
        _system, user = host.asked[0]
        self.assertIn("you> go", user)
        self.assertIn("  [tool read_file: ", user)          # the work it did is in the transcript
        self.assertIn("  [result: ok]", user)
        # Said in the pane, in order, BEFORE the cost line is logged.
        said = [note for note in host.notes
                if note.startswith(("Remember", "Logged API cost"))]
        self.assertEqual(said[:2], ["Remembering this conversation...\n",
                                    "Remembered, by claude-sonnet-5-6.\n"])
        self.assertTrue(said[2].startswith("Logged API cost"))

    def test_what_remembering_cost_is_on_the_runs_own_line(self):
        host = _RunHost(self.root)
        host.stream_worker([{"role": "user", "content": "go"}])
        fields = self.fields()
        self.assertEqual(fields[7], "2")                    # CALLS: the agent's own two
        # two calls of 1000 / 100 on the run's model, and 500 / 50 of remembering
        self.assertEqual(fields[8:12], ["2500", "250", "0", "0"])
        self.assertIn("claude-sonnet-5-6", fields[12])      # split by the model that served
        run = constants.ANTHROPIC_PRICING["claude-sonnet-5"]
        keeper = constants.ANTHROPIC_PRICING["claude-sonnet-5-6"]
        expected = (2000 * run[0] + 200 * run[1] + 500 * keeper[0] + 50 * keeper[1]) / 1e6
        self.assertAlmostEqual(float(fields[3]), expected, places=4)

    def test_the_pane_gets_a_cost_line_for_the_remembering(self):
        host = _RunHost(self.root)
        host.stream_worker([{"role": "user", "content": "go"}])
        updates = [m for m in iter(lambda: host.queue.get_nowait() if not host.queue.empty() else None, None)
                   if m["type"] == "cost_update"]
        self.assertEqual(len(updates), 3)
        last = updates[-1]
        self.assertEqual((last["input_tokens"], last["output_tokens"]), (500, 50))
        self.assertEqual(last["total_input_tokens"], 2500)
        self.assertGreater(last["total_cost"], updates[-2]["total_cost"])

    def test_a_run_that_failed_is_remembered_too(self):
        host = _RunHost(self.root, second_call="raise")
        host.stream_worker([{"role": "user", "content": "go"}])
        self.assertEqual(len(host.asked), 1)                # the except tail falls asleep as well
        self.assertEqual(self.store().pending(), [])
        self.assertEqual(self.fields()[8:12], ["1500", "150", "0", "0"])

    def test_a_run_without_memory_is_exactly_as_before(self):
        host = _RunHost(self.root, enabled=False)
        host.stream_worker([{"role": "user", "content": "go"}])
        self.assertEqual(host.prompts_sent, ["You are an agent."] * 2)
        self.assertEqual(host.asked, [])
        self.assertEqual(self.fields()[8:12], ["2000", "200", "0", "0"])
        self.assertEqual(self.fields()[12], "")             # no per-model split: one model served
        self.assertFalse(os.path.exists(self.root))

    def test_remembering_can_never_stop_the_end_of_a_run(self):
        host = _RunHost(self.root)
        host._memory_sleep = mock.Mock(side_effect=RuntimeError("a bug in the remembering"))
        host.stream_worker([{"role": "user", "content": "go"}])
        self.assertEqual(self.fields()[7], "2")             # the cost line was still written
        self.assertIsNone(host._run_system_prompt)          # and the prompt let go
        warnings = [m["content"] for m in iter(
            lambda: host.queue.get_nowait() if not host.queue.empty() else None, None)
            if m["type"] == "warning"]
        self.assertTrue(any("a bug in the remembering" in w for w in warnings))

    def test_the_hooks_stand_where_the_prompt_is_frozen_and_before_the_cost_line(self):
        src = (REPO / "myagent" / "streaming_mixin.py").read_text(encoding="utf-8")
        worker = src[src.index("def stream_worker("):]
        self.assertLess(worker.index("freeze_prompt()"),
                        worker.index("_add_memory_calls(wake(chat_name, instr_name))"))
        end = worker[worker.index("def _end_run():"):worker.index("def _close_if_due():")]
        self.assertLess(end.index("_add_memory_calls(fall_asleep(messages))"), end.index("_log_run()"))
        self.assertLess(end.index("_log_run()"), end.index("thaw_prompt()"))


# ── the call ───────────────────────────────────────────────────────────────

class _Messages:
    """A fake `client.messages`: plays `steps` (a final message, or an
    exception to raise) and records each request."""

    def __init__(self, *steps):
        self.steps = list(steps)
        self.calls = []

    def stream(self, **kwargs):
        self.calls.append(kwargs)
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return _FakeStream(step)


def _final(text=REPLY, stop_reason="end_turn", model="claude-sonnet-5-6"):
    usage = SimpleNamespace(input_tokens=900, output_tokens=120,
                            cache_creation_input_tokens=0, cache_read_input_tokens=0)
    return SimpleNamespace(content=[SimpleNamespace(type="thinking", thinking="hm"),
                                    SimpleNamespace(type="text", text=text)],
                           stop_reason=stop_reason, model=model, usage=usage)


class _AnthropicHost(MemoryMixin, AnthropicMixin, UIMixin):
    def __init__(self, root, model="claude-opus-5", *steps):
        self._memory_dir = root
        self.provider, self.model = "Anthropic", model
        self.queue = queue.Queue()
        self.stop_requested = False
        self._anthropic_output_caps = {}
        self._anthropic_unsupported = set()
        self.messages_api = _Messages(*steps)
        self.client = SimpleNamespace(messages=self.messages_api)


class KeeperModelTests(_Case):
    def test_anthropic_remembers_on_sonnet_56_whatever_the_run_is_on(self):
        # Sonnet 5.6 since 2026-12-27, at the user's request (Sonnet 5.5, the
        # choice made for the robot, until then).
        self.assertEqual(constants.MEMORY_KEEPER_MODELS, {"Anthropic": "claude-sonnet-5-6"})
        # A keeper needs its price row, and its OWN: an id that is priced by
        # its family's row is mispriced with no warning (2026-12-22).
        self.assertIn("claude-sonnet-5-6", constants.ANTHROPIC_PRICING)
        self.assertEqual(sm.StreamingMixin._pricing_match("Anthropic", "claude-sonnet-5-6")[0],
                         "claude-sonnet-5-6")
        for model in ("claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5", "claude-fable-5-2"):
            self.assertEqual(_Host(self.root, model=model)._memory_keeper_model(),
                             "claude-sonnet-5-6")

    def test_the_folders_settings_overrule_it(self):
        os.makedirs(self.root)
        settings = os.path.join(self.root, "settings.json")
        with open(settings, "w", encoding="utf-8") as f:
            json.dump({"model": "claude-opus-5-5"}, f)      # the robot's key
        self.assertEqual(_Host(self.root)._memory_keeper_model(), "claude-opus-5-5")
        with open(settings, "w", encoding="utf-8") as f:
            json.dump({"model": "claude-opus-5-5", "models": {"Anthropic": "claude-haiku-5-5"}}, f)
        self.assertEqual(_Host(self.root)._memory_keeper_model(), "claude-haiku-5-5")
        with open(settings, "w", encoding="utf-8") as f:
            f.write("{not json")
        self.assertEqual(_Host(self.root)._memory_keeper_model(), "claude-sonnet-5-6")

    def test_every_other_provider_remembers_on_the_runs_own_model(self):
        os.makedirs(self.root)
        with open(os.path.join(self.root, "settings.json"), "w", encoding="utf-8") as f:
            json.dump({"model": "claude-opus-5-5", "models": {"OpenAI": "gpt-other"}}, f)
        for provider, model in (("OpenAI", "gpt-5.6-terra"), ("Google", "gemini-3.8-flash"),
                                ("xAI", "grok-4.3"), ("Moonshot", "kimi-k3.1-pro"),
                                ("Ollama", "qwen3:32b")):
            self.assertEqual(_Host(self.root, provider=provider, model=model)._memory_keeper_model(),
                             model)

    def test_each_provider_has_its_own_asker(self):
        host = stub(MemoryMixin)
        for provider in constants.PROVIDERS:
            name = {"Google": "gemini", "Moonshot": "kimi"}.get(provider, provider.lower())
            target = f"_memory_ask_{name}"
            with mock.patch.object(MemoryMixin, target, return_value=("t", None, "m")) as ask:
                host.provider = provider
                self.assertEqual(MemoryMixin._memory_ask(host, "s", "u"), ("t", None, "m"))
                ask.assert_called_once_with("s", "u")


class AnthropicCallTests(_Case):
    def test_one_streamed_call_with_a_little_thinking_and_no_tools(self):
        host = _AnthropicHost(self.root, "claude-opus-5", _final())
        text, usage, model = host._memory_ask("KEEPER", "MATERIAL")
        self.assertEqual(text, REPLY)                       # the text blocks alone
        self.assertEqual(model, "claude-sonnet-5-6")
        self.assertEqual(usage, {"input_tokens": 900, "output_tokens": 120,
                                 "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0,
                                 "model": "claude-sonnet-5-6"})
        sent = host.messages_api.calls[0]
        self.assertEqual(sent["model"], "claude-sonnet-5-6")
        self.assertEqual(sent["system"], "KEEPER")
        self.assertEqual(sent["messages"], [{"role": "user", "content": "MATERIAL"}])
        self.assertEqual(sent["max_tokens"], constants.MEMORY_KEEPER_MAX_TOKENS)
        self.assertEqual(sent["thinking"], {"type": "adaptive"})
        self.assertEqual(sent["output_config"], {"effort": "low"})
        for absent in ("tools", "temperature", "speed", "betas"):
            self.assertNotIn(absent, sent)

    def test_the_ceiling_holds_a_memory_that_stands_at_its_cut(self):
        # 2026-12-06: the memory's two budgets were doubled, and the call's
        # ceiling with them. The call writes the memory WHOLE and a reply cut
        # off at the ceiling is refused (a test further down), so a memory the
        # ceiling cannot hold could never be rewritten, and never brought back
        # under its budget. 2.5 characters a token is the proportion the three
        # values have had from the start; prose runs to about four.
        self.assertEqual(constants.MEMORY_KEEPER_MAX_TOKENS, 32_000)
        self.assertEqual((memory.MAX_WORDS, memory.MAX_MEMORY_CHARS), (6000, 80_000))
        self.assertGreaterEqual(constants.MEMORY_KEEPER_MAX_TOKENS * 2.5, memory.MAX_MEMORY_CHARS)
        host = _AnthropicHost(self.root, "claude-opus-5", _final())
        host._memory_ask("KEEPER", "MATERIAL")
        self.assertEqual(host.messages_api.calls[0]["max_tokens"], 32_000)

    def test_a_model_with_a_lower_ceiling_of_its_own_sends_that(self):
        # The doubled figure is a most, not a demand: a remembering model
        # whose own output maximum is lower is asked for no more than it has.
        host = _AnthropicHost(self.root, "claude-opus-5", _final())
        host._anthropic_output_caps = {"claude-sonnet-5-6": 20_000}
        host._memory_ask("KEEPER", "MATERIAL")
        self.assertEqual(host.messages_api.calls[0]["max_tokens"], 20_000)

    def test_a_shape_the_api_refuses_is_tried_again_bare(self):
        host = _AnthropicHost(self.root, "claude-opus-5", _bad_request("effort not supported"), _final())
        text, _usage, model = host._memory_ask("K", "M")
        self.assertEqual((text, model), (REPLY, "claude-sonnet-5-6"))
        first, second = host.messages_api.calls
        self.assertIn("thinking", first)
        self.assertEqual(sorted(second), ["max_tokens", "messages", "model", "system"])

    def test_a_model_this_key_cannot_call_hands_over_to_the_runs_own(self):
        host = _AnthropicHost(self.root, "claude-opus-5", RuntimeError("404 model not found"),
                              _final(model="claude-opus-5"))
        _text, usage, model = host._memory_ask("K", "M")
        self.assertEqual((model, usage["model"]), ("claude-opus-5", "claude-opus-5"))
        self.assertEqual([c["model"] for c in host.messages_api.calls],
                         ["claude-sonnet-5-6", "claude-opus-5"])
        note = host.queue.get_nowait()["content"]
        self.assertIn("claude-sonnet-5-6 could not do the remembering (404 model not found)", note)

    def test_the_runs_own_model_failing_is_the_failure(self):
        host = _AnthropicHost(self.root, "claude-sonnet-5-6", RuntimeError("overloaded"))
        with self.assertRaises(RuntimeError):
            host._memory_ask("K", "M")
        self.assertEqual(len(host.messages_api.calls), 1)

    def test_a_reply_cut_short_is_not_a_memory(self):
        host = _AnthropicHost(self.root, "claude-sonnet-5-6", _final(stop_reason="max_tokens"))
        with self.assertRaises(memory.MemoryFailed) as raised:
            host._memory_ask("K", "M")
        self.assertIn("ended early (max_tokens)", str(raised.exception))

    def test_a_dated_snapshot_is_logged_under_the_alias(self):
        host = _AnthropicHost(self.root, "claude-opus-5", _final(model="claude-sonnet-5-6-20261221"))
        _text, usage, model = host._memory_ask("K", "M")
        self.assertEqual((model, usage["model"]), ("claude-sonnet-5-6", "claude-sonnet-5-6"))

    def test_a_model_without_adaptive_thinking_gets_the_bare_request(self):
        host = _AnthropicHost(self.root, "claude-haiku-4-5", _final(model="claude-haiku-4-5"))
        with mock.patch.dict(constants.MEMORY_KEEPER_MODELS, {"Anthropic": "claude-haiku-4-5"}):
            host._memory_ask("K", "M")
        self.assertNotIn("thinking", host.messages_api.calls[0])

    def test_stop_gives_the_stream_up(self):
        host = _AnthropicHost(self.root, "claude-sonnet-5-6", _final())
        host._memory_stop_at_sleep = False

        class _Events(_FakeStream):
            def __iter__(self):
                host.stop_requested = True
                return iter([SimpleNamespace(type="content_block_delta")])

        host.messages_api.stream = lambda **kwargs: _Events(_final())
        with self.assertRaises(memory.MemoryFailed):
            host._memory_ask("K", "M")


class OtherProviderCallTests(unittest.TestCase):
    """Each asks the run's own model with the parameters its builder gives the
    run's calls, and no tools."""

    def test_openai(self):
        response = SimpleNamespace(output_text=REPLY, usage=SimpleNamespace(input_tokens=1))
        create = mock.Mock(return_value=response)
        host = stub(MemoryMixin, model="gpt-5.6-terra",
                    openai_client=SimpleNamespace(responses=SimpleNamespace(create=create)),
                    _openai_model_params=lambda commit=False: ({"reasoning": {"effort": "low"}}, None),
                    _openai_usage_dict=lambda usage, cache_write_billed=False: {"input_tokens": 1},
                    _openai_bills_cache_writes=lambda: True)
        self.assertEqual(host._memory_ask_openai("K", "M"), (REPLY, {"input_tokens": 1}, "gpt-5.6-terra"))
        create.assert_called_once_with(model="gpt-5.6-terra", instructions="K",
                                       input=[{"role": "user", "content": "M"}], store=False,
                                       reasoning={"effort": "low"})

    def test_xai(self):
        message = SimpleNamespace(type="message", content=[
            SimpleNamespace(type="output_text", text="<memory>a</memory>")])
        response = SimpleNamespace(output_text=None, usage=None,
                                   output=[SimpleNamespace(type="reasoning"), message])
        create = mock.Mock(return_value=response)
        host = stub(MemoryMixin, model="grok-4.3",
                    xai_client=SimpleNamespace(responses=SimpleNamespace(create=create)),
                    _xai_model_params=lambda: {"temperature": 1.0})
        self.assertEqual(host._memory_ask_xai("K", "M"), ("<memory>a</memory>", None, "grok-4.3"))
        self.assertNotIn("tools", create.call_args.kwargs)

    def test_gemini(self):
        parts = [SimpleNamespace(thought=True, text="thinking aloud"),
                 SimpleNamespace(thought=False, text="<memory>a</memory>")]
        response = SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=parts))],
                                   usage_metadata="UM")
        generate = mock.Mock(return_value=response)
        host = stub(MemoryMixin, model="gemini-3.8-flash", temperature=1.0,
                    gemini_client=SimpleNamespace(models=SimpleNamespace(generate_content=generate)),
                    _gemini_thinking_kwargs=lambda: (None, None),
                    _gemini_usage_dict=lambda um: {"input_tokens": 3})
        text, usage, model = host._memory_ask_gemini("K", "M")
        self.assertEqual((text, usage, model), ("<memory>a</memory>", {"input_tokens": 3},
                                                "gemini-3.8-flash"))      # the thought is not the reply
        sent = generate.call_args.kwargs
        self.assertEqual((sent["model"], sent["contents"]), ("gemini-3.8-flash", "M"))
        self.assertEqual(sent["config"].system_instruction, "K")
        self.assertIsNone(sent["config"].tools)

    def test_kimi(self):
        response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=REPLY))],
                                   usage="U")
        create = mock.Mock(return_value=response)
        completions = SimpleNamespace(completions=SimpleNamespace(create=create))
        host = stub(MemoryMixin, model="kimi-k3.1-pro", kimi_client=SimpleNamespace(chat=completions),
                    _kimi_model_params=lambda: {"max_completion_tokens": 131072,
                                                "reasoning_effort": "low"},
                    _kimi_usage_dict=lambda usage: {"input_tokens": 4})
        self.assertEqual(host._memory_ask_kimi("K", "M"), (REPLY, {"input_tokens": 4}, "kimi-k3.1-pro"))
        create.assert_called_once_with(
            model="kimi-k3.1-pro",
            messages=[{"role": "system", "content": "K"}, {"role": "user", "content": "M"}],
            max_completion_tokens=131072, extra_body={"reasoning_effort": "low"})

    def test_ollama(self):
        chat = mock.Mock(return_value={"message": {"content": REPLY},
                                       "prompt_eval_count": 700, "eval_count": 60})
        host = stub(MemoryMixin, model="qwen3:32b", ollama_client=SimpleNamespace(chat=chat),
                    _ollama_request_kwargs=lambda messages, announce=True: {
                        "model": "qwen3:32b", "messages": [{"role": "system", "content": "RUN"}],
                        "stream": True, "options": {"num_ctx": 32768}, "tools": ["t"],
                        "think": False})
        self.assertEqual(host._memory_ask_ollama("K", "M"),
                         (REPLY, {"input_tokens": 700, "output_tokens": 60}, "qwen3:32b"))
        chat.assert_called_once_with(
            model="qwen3:32b",
            messages=[{"role": "system", "content": "K"}, {"role": "user", "content": "M"}],
            stream=False, options={"num_ctx": 32768}, think=False)


# ── the Anthropic caller: the memory behind the cache marker ───────────────

class _WireMemoryHost(_WireHost):
    prompt = "TOOLS AND SKILLS"

    def _build_system_prompt(self):
        return self.prompt


class CacheSplitTests(unittest.TestCase):
    def test_the_marked_block_is_the_shared_prompt_and_the_memory_follows_it(self):
        blocks = AnthropicMixin._anthropic_cache_system("shared", "this run's memory")
        self.assertEqual(blocks, [
            {"type": "text", "text": "shared", "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": "this run's memory"}])
        # Without a tail it is the one block it always was.
        self.assertEqual(AnthropicMixin._anthropic_cache_system("shared"), [
            {"type": "text", "text": "shared", "cache_control": {"type": "ephemeral"}}])
        self.assertEqual(AnthropicMixin._anthropic_cache_system("", "memory alone"),
                         [{"type": "text", "text": "memory alone"}])

    def test_a_run_with_a_memory_sends_two_blocks(self):
        host = _WireMemoryHost(fast=False)
        host._run_memory_block = "Your memory. Sam has a cat."
        host.prompt = "TOOLS AND SKILLS\n\nYour memory. Sam has a cat."
        host._stream_anthropic_call([{"role": "user", "content": "hi"}], 3, False)
        system = host.calls[0][1]["system"]
        self.assertEqual([b["text"] for b in system],
                         ["TOOLS AND SKILLS", "Your memory. Sam has a cat."])
        # The head is byte for byte what a run WITHOUT memory sends: the same cache entry.
        self.assertEqual(system[0], {"type": "text", "text": "TOOLS AND SKILLS",
                                     "cache_control": {"type": "ephemeral"}})
        self.assertNotIn("cache_control", system[1])

    def test_a_run_without_one_sends_the_prompt_whole(self):
        host = _WireMemoryHost(fast=False)
        host._stream_anthropic_call([{"role": "user", "content": "hi"}], 3, False)
        self.assertEqual(host.calls[0][1]["system"],
                         [{"type": "text", "text": "TOOLS AND SKILLS",
                           "cache_control": {"type": "ephemeral"}}])

    def test_a_prompt_that_does_not_end_with_the_block_is_sent_whole(self):
        host = _WireMemoryHost(fast=False)
        host._run_memory_block = "a block from some other run"
        host._stream_anthropic_call([{"role": "user", "content": "hi"}], 3, False)
        self.assertEqual(len(host.calls[0][1]["system"]), 1)


# ── the tool ───────────────────────────────────────────────────────────────

class ToolTests(_Case):
    def test_it_is_the_fifth_meta_tool_between_skills_and_run_instruction(self):
        names = [t["name"] for t in constants.META_TOOLS]
        self.assertEqual(names, ["manage_instructions", "manage_skills", "manage_memories",
                                 "manage_system_prompts", "run_instruction", "upgrade_model"])
        tool = constants.META_TOOLS[2]
        self.assertEqual(tool["input_schema"]["properties"]["action"]["enum"],
                         ["list", "read", "remember", "edit", "copy"])      # no delete, no roll back
        self.assertEqual(tool["input_schema"]["required"], ["action"])
        self.assertIn("cannot delete a memory", tool["description"])
        self.assertNotIn("manage_memories", sm.PARALLEL_SAFE_TOOLS)         # it writes: one at a time

    def test_the_dispatcher_routes_it(self):
        host = stub(sm.StreamingMixin, _blocked_tools=set(), queue=queue.Queue(),
                    do_manage_memories=mock.Mock(return_value="Memories:\n- shared"))
        result = host._execute_tool(_ToolBlock("manage_memories", "t1", {"action": "list"}))
        self.assertEqual(result, "Memories:\n- shared")
        host.do_manage_memories.assert_called_once_with({"action": "list"})
        self.assertEqual(host.queue.get_nowait()["content"], "manage_memories: list\n")
        host._execute_tool(_ToolBlock("manage_memories", "t2", None))       # a sloppy model's null
        host.do_manage_memories.assert_called_with({})

    def test_this_runs_memory_is_the_one_it_woke_with(self):
        host = _Host(self.root, name="Otto")
        host.instructions = {"Chat": {"text": "t", "memory": True, "memory_name": "Otto"}}
        host._memory_wake("Chat", "Chat")
        host.memory_name = "Changed in an editor left open"
        result = host.do_manage_memories({"action": "remember", "text": "Sam's cat is called Miso."})
        self.assertIn("Added to the memory 'Otto'", result)
        self.assertIn("Sam's cat is called Miso.", self.store("Otto").memory())
        listed = host.do_manage_memories({"action": "list"})
        self.assertIn("used by Chat  <- this run's memory", listed)

    def test_a_run_without_memory_must_name_one(self):
        host = _Host(self.root, enabled=False)
        self.assertIn("this run has no memory of its own",
                      host.do_manage_memories({"action": "read"}))
        self.assertIn("Added to the memory 'shared'",
                      host.do_manage_memories({"action": "remember", "name": "shared", "text": "x"}))

    def test_a_change_reaches_an_open_window_on_the_tk_thread(self):
        host = _Host(self.root)
        host.root = mock.Mock()
        host.do_manage_memories({"action": "list"})
        host.root.after.assert_not_called()                 # looking changes nothing
        host.do_manage_memories({"action": "remember", "name": "shared", "text": "x"})
        host.root.after.assert_called_once_with(0, host._memory_ui_refresh)

    def test_the_mcp_server_offers_it_and_its_host_has_no_memory_of_its_own(self):
        src = (REPO / "claude_code_mcp" / "server.py").read_text(encoding="utf-8")
        self.assertIn("from myagent.memory_mixin import MemoryMixin", src)
        self.assertIn("OtherSetupMixin, MemoryMixin, PromptMixin,", src)
        self.assertIn("self.memory_enabled = _Flag(False)", src)
        self.assertIn("self.hands_free = _Flag(False)", src)
        excluded = src[src.index("EXCLUDED_TOOLS = "):src.index("CONFIRM_POLICY")]
        self.assertNotIn("manage_memories", excluded)

    def test_the_app_is_made_of_the_mixin(self):
        src = (REPO / "MyAgent.py").read_text(encoding="utf-8")
        self.assertIn("from myagent.memory_mixin import MemoryMixin", src)
        self.assertIn("OtherSetupMixin, MemoryMixin, PromptMixin,", src)
        self.assertIn("self.memory_enabled = tk.BooleanVar(value=False)", src)
        self.assertIn('self.memory_name = ""', src)


# ── the editor's Memory box and the Memories window ────────────────────────

class _WindowHost(_Host):
    def __init__(self, root_window, folder, **kwargs):
        super().__init__(folder, **kwargs)
        self.root = root_window
        self.memory_enabled = tk.BooleanVar(master=root_window, value=kwargs.get("enabled", True))
        self.instruction_editor_window = None
        self.streaming = False
        self._memory_run = None
        self.placed, self.remembered, self.saved = [], [], []

    def _place_window(self, win, kind, default_size, parent=None, min_size=(200, 150)):
        self.placed.append((kind, default_size))
        win.attributes("-alpha", 0.0)
        win.geometry(f"{default_size[0]}x{default_size[1]}+0+0")

    def _remember_geometry(self, kind, win):
        self.remembered.append(kind)

    def _save_last_state(self):
        self.saved.append(1)


class _WidgetCase(_Case):
    def setUp(self):
        super().setUp()
        try:
            self.tk = tk.Tk()
        except tk.TclError as exc:  # headless box, no display
            self.skipTest(f"Tk unavailable: {exc}")
        self.tk.geometry("240x240+0+0")
        self.tk.attributes("-alpha", 0.0)
        self.host = None

    def tearDown(self):
        if self.host is not None:
            self.host._close_memories_window()
        self.host = None
        gc.collect()
        self.tk.destroy()

    def make(self, **kwargs):
        self.host = _WindowHost(self.tk, self.root, **kwargs)
        return self.host


def _walk(widget):
    for child in widget.winfo_children():
        yield child
        yield from _walk(child)


def _button(window, text):
    return next(w for w in _walk(window) if isinstance(w, tk.Button) and w.cget("text") == text)


class MemoryBoxTests(_WidgetCase):
    def box(self, host):
        frame = tk.Frame(self.tk)
        frame.pack()
        return host._memory_build_choice(frame)

    def test_it_offers_off_shared_every_memory_there_is_and_a_new_name(self):
        self.store("Otto").set_memory("x")
        host = self.make(name="Mine")
        host.instructions = {"A": {"text": "t", "memory": True, "memory_name": "Banking"},
                             "B": {"text": "t", "memory": False, "memory_name": "Unused"}}
        combo = self.box(host)
        # on disk, named by an instruction, the live one — never one that is switched off
        self.assertEqual(list(combo["values"]),
                         [MEMORY_OFF, "shared", "Banking", "Mine", "Otto", MEMORY_NEW])
        self.assertEqual(host._memory_choice_var.get(), "Mine")
        self.assertEqual(str(combo.cget("state")), "readonly")

    def pick(self, host, combo, value):
        host._memory_choice_var.set(value)
        host._on_memory_choice()

    def test_a_choice_is_live_at_once(self):
        host = self.make(enabled=False)
        combo = self.box(host)
        self.assertEqual(host._memory_choice_var.get(), MEMORY_OFF)
        self.pick(host, combo, "shared")
        self.assertEqual((host.memory_enabled.get(), host.memory_name), (True, ""))
        self.store("Otto").set_memory("x")
        host._memory_choice_sync()
        self.pick(host, combo, "Otto")
        self.assertEqual((host.memory_enabled.get(), host.memory_name), (True, "Otto"))
        self.pick(host, combo, MEMORY_OFF)
        self.assertEqual((host.memory_enabled.get(), host.memory_name), (False, ""))

    def test_a_new_name_is_asked_for_and_joins_the_list(self):
        host = self.make(enabled=False)
        combo = self.box(host)
        with mock.patch.object(memory_mixin.simpledialog, "askstring", return_value="  Otto   2 "):
            self.pick(host, combo, MEMORY_NEW)
        self.assertEqual((host.memory_enabled.get(), host.memory_name), (True, "Otto 2"))
        self.assertEqual(host._memory_choice_var.get(), "Otto 2")
        self.assertIn("Otto 2", combo["values"])
        self.assertFalse(os.path.exists(self.root))     # a memory is made by a run, not by naming it

    def test_a_name_that_will_not_do_or_none_at_all_changes_nothing(self):
        host = self.make(name="Otto")
        combo = self.box(host)
        for typed in (None, "   ", "bad/name", "shared"):
            with mock.patch.object(memory_mixin.simpledialog, "askstring", return_value=typed), \
                    mock.patch.object(memory_mixin.messagebox, "showwarning") as warn:
                self.pick(host, combo, MEMORY_NEW)
            self.assertEqual((host.memory_enabled.get(), host.memory_name), (True, "Otto"), typed)
            self.assertEqual(host._memory_choice_var.get(), "Otto", typed)   # the box says what is live
            self.assertEqual(warn.called, typed in ("bad/name", "shared"), typed)

    def test_sync_follows_the_live_setting_and_is_safe_with_no_editor(self):
        host = self.make(enabled=False)
        host._memory_choice_sync()                      # no box yet: nothing to do
        combo = self.box(host)
        host._memory_set("Otto")
        host._memory_choice_sync()
        self.assertEqual(host._memory_choice_var.get(), "Otto")
        combo.destroy()
        host._memory_choice_sync()                      # the editor closed: still nothing to do


class MemoriesWindowTests(_WidgetCase):
    def open(self, host):
        host.open_memories_window()
        self.tk.update()
        win = host._memories_window
        listbox = next(w for w in _walk(win) if isinstance(w, tk.Listbox))
        text = next(w for w in _walk(win) if isinstance(w, tk.Text))
        return win, listbox, text

    def seeded(self, **kwargs):
        self.store().write("Sam has a cat called Miso.", "We met.", datetime.datetime(2026, 11, 28, 9),
                           datetime.datetime(2026, 11, 28, 9, 30))
        self.store("Otto").write("I am Otto.", "First light.", datetime.datetime(2026, 11, 27, 8),
                                 datetime.datetime(2026, 11, 27, 8, 5))
        host = self.make(**kwargs)
        host.instructions = {"Chat": {"text": "t", "memory": True},
                             "Robot": {"text": "t", "memory": True, "memory_name": "Otto"}}
        return host

    def select(self, listbox, index):
        listbox.selection_clear(0, tk.END)
        listbox.selection_set(index)
        listbox.event_generate("<<ListboxSelect>>")
        self.tk.update()

    def test_it_lists_every_memory_and_opens_on_the_instructions_own(self):
        host = self.seeded(name="Otto")
        win, listbox, text = self.open(host)
        self.assertEqual(listbox.get(0, tk.END), ("shared", "Otto"))
        self.assertEqual(listbox.curselection(), (1,))
        self.assertEqual(win.title(), "Memories — Otto")
        shown = text.get("1.0", "end-1c")
        self.assertTrue(shown.startswith("I am Otto.\n\n--- The diary ---\n\n## 2026-11-27 08:00"))
        labels = [w.cget("text") for w in _walk(win) if isinstance(w, tk.Label)]
        self.assertIn("Used by: Robot", labels)
        self.assertTrue(any(label.startswith("3 words.  Last awake: never.  In the diary: "
                                             "1 conversation.  Earlier states: 0.")
                            for label in labels))
        self.assertEqual(str(text.cget("state")), "disabled")
        self.assertEqual(host.placed, [("memories", (900, 620))])

    def test_a_memory_not_yet_written_is_listed_for_the_instruction_that_names_it(self):
        host = self.seeded(name="Fresh")
        _win, listbox, text = self.open(host)
        self.assertEqual(listbox.get(0, tk.END), ("shared", "Otto", "Fresh"))
        self.assertEqual(listbox.curselection(), (2,))
        self.assertEqual(text.get("1.0", "end-1c"), "(nothing is remembered yet)")

    def test_selecting_shows_the_other_memory(self):
        host = self.seeded(name="Otto")
        win, listbox, text = self.open(host)
        self.select(listbox, 0)
        self.assertEqual(win.title(), "Memories — shared")
        self.assertTrue(text.get("1.0", "end-1c").startswith("Sam has a cat called Miso."))

    def test_a_second_press_raises_the_one_window(self):
        host = self.seeded()
        win, _listbox, _text = self.open(host)
        host.open_memories_window()
        self.assertIs(host._memories_window, win)
        self.assertEqual(len([w for w in self.tk.winfo_children() if isinstance(w, tk.Toplevel)]), 1)

    def test_edit_replaces_the_text_and_keeps_the_text_it_had(self):
        host = self.seeded(enabled=False)
        win, _listbox, text = self.open(host)
        with mock.patch.object(host, "_memory_text_dialog", return_value="Sam has a dog now.") as dialog:
            _button(win, "Edit").invoke()
        self.assertEqual(dialog.call_args.args[2], "Sam has a cat called Miso.")
        self.assertEqual(self.store().memory(), "Sam has a dog now.")
        self.assertEqual(len(self.store().versions()), 1)
        self.assertTrue(text.get("1.0", "end-1c").startswith("Sam has a dog now."))
        # Cancel, or no change, writes nothing.
        for returned in (None, "  Sam has a dog now.  "):
            with mock.patch.object(host, "_memory_text_dialog", return_value=returned):
                _button(win, "Edit").invoke()
            self.assertEqual(len(self.store().versions()), 1)

    def test_copy_makes_a_second_memory_an_instruction_can_use(self):
        host = self.seeded(enabled=False)
        win, listbox, _text = self.open(host)
        with mock.patch.object(memory_mixin.simpledialog, "askstring", return_value="Miso notes"):
            _button(win, "Copy").invoke()
        self.assertEqual(self.store("Miso notes").memory(), "Sam has a cat called Miso.")
        self.assertEqual(listbox.get(0, tk.END), ("shared", "Miso notes", "Otto"))
        self.assertEqual(win.title(), "Memories — Miso notes")
        # A name that is taken, differing in case alone, is refused.
        with mock.patch.object(memory_mixin.simpledialog, "askstring", return_value="otto"), \
                mock.patch.object(memory_mixin.messagebox, "showinfo") as info:
            _button(win, "Copy").invoke()
        self.assertIn("There is a memory named 'otto' already.", info.call_args.args[1])
        self.assertEqual(memory.names(self.root), ["Miso notes", "Otto"])

    def test_roll_back_makes_an_earlier_state_the_memory_again(self):
        host = self.seeded(enabled=False)
        self.store().set_memory("A mistake.")
        win, _listbox, text = self.open(host)
        with mock.patch.object(host, "_memory_states_dialog",
                               side_effect=lambda parent, name, versions: versions[0]) as dialog:
            _button(win, "Roll back").invoke()
        self.assertEqual(dialog.call_args.args[1], "shared")
        self.assertEqual(self.store().memory(), "Sam has a cat called Miso.")
        self.assertEqual(len(self.store().versions()), 2)       # the mistake is kept too
        self.assertTrue(text.get("1.0", "end-1c").startswith("Sam has a cat called Miso."))

    def test_delete_asks_first_and_names_who_starts_again(self):
        host = self.seeded(name="Otto")
        win, listbox, _text = self.open(host)
        with mock.patch.object(memory_mixin.messagebox, "askyesno", return_value=False) as ask:
            _button(win, "Delete").invoke()
        self.assertTrue(self.store("Otto").exists())
        question = ask.call_args.args[1]
        self.assertIn("Delete everything 'Otto' remembers", question)
        self.assertIn("Robot will start again with no memories.", question)
        self.assertEqual(ask.call_args.kwargs["default"], "no")
        with mock.patch.object(memory_mixin.messagebox, "askyesno", return_value=True):
            _button(win, "Delete").invoke()
        self.assertFalse(self.store("Otto").exists())
        # The instruction still names it, so it is listed — empty — and the shared one is shown.
        self.assertEqual(listbox.get(0, tk.END), ("shared", "Otto"))
        self.assertEqual(win.title(), "Memories — shared")

    def test_the_memory_of_the_run_in_progress_is_not_to_be_changed(self):
        host = self.seeded(name="Otto")
        win, _listbox, _text = self.open(host)
        host.streaming = True
        host._memory_run = (self.store("Otto"), {})
        for label in ("Edit", "Roll back", "Delete"):
            with mock.patch.object(memory_mixin.messagebox, "showinfo") as info, \
                    mock.patch.object(host, "_memory_text_dialog") as dialog, \
                    mock.patch.object(memory_mixin.messagebox, "askyesno") as ask:
                _button(win, label).invoke()
            self.assertIn("The run in progress uses this memory", info.call_args.args[1], label)
            dialog.assert_not_called()
            ask.assert_not_called()
        self.assertEqual(self.store("Otto").memory(), "I am Otto.")

    def test_a_memory_being_written_this_moment_is_not_to_be_changed(self):
        host = self.seeded(enabled=False)
        win, _listbox, _text = self.open(host)
        with self.store().writing(), mock.patch.object(memory_mixin.messagebox, "showinfo") as info:
            _button(win, "Edit").invoke()
        self.assertIn("A run is writing this memory at the moment", info.call_args.args[1])

    def test_a_change_made_by_a_run_shows_up(self):
        host = self.seeded(enabled=False)
        _win, _listbox, text = self.open(host)
        self.store().set_memory("Remembered by a run meanwhile.")
        host._memory_ui_refresh()
        self.assertTrue(text.get("1.0", "end-1c").startswith("Remembered by a run meanwhile."))

    def test_closing_remembers_where_it_was(self):
        host = self.seeded()
        win, _listbox, _text = self.open(host)
        win.tk.call(win.protocol("WM_DELETE_WINDOW"))       # its own [X]
        self.assertFalse(win.winfo_exists())
        self.assertEqual((host.remembered, host.saved), (["memories"], [1]))
        self.assertIsNone(host._memories_window)
        host._memory_ui_refresh()                           # safe with no window
        host._close_memories_window()                       # and closing twice

    def test_the_text_dialog_returns_the_text_on_save_and_none_on_cancel(self):
        host = self.make()

        def press(label):
            dialogs = [w for w in self.tk.winfo_children() if isinstance(w, tk.Toplevel)]
            box = next(w for w in _walk(dialogs[-1]) if isinstance(w, tk.Text))
            box.insert("end", " More.")
            _button(dialogs[-1], label).invoke()

        self.tk.after(150, lambda: press("SAVE"))
        self.assertEqual(host._memory_text_dialog(self.tk, "Title", "Before.", "hint", True),
                         "Before. More.")
        self.tk.after(150, lambda: press("Cancel"))
        self.assertIsNone(host._memory_text_dialog(self.tk, "Title", "Before.", "hint", True))
        self.assertIn(("memory_text", (760, 560)), host.placed)

    def test_the_states_dialog_shows_each_state_and_returns_the_one_chosen(self):
        host = self.make()
        store = self.store()
        for text in ("one", "two", "three"):
            store.set_memory(text)
        versions = store.versions()[::-1]
        seen = {}

        def choose():
            dlg = [w for w in self.tk.winfo_children() if isinstance(w, tk.Toplevel)][-1]
            listbox = next(w for w in _walk(dlg) if isinstance(w, tk.Listbox))
            box = next(w for w in _walk(dlg) if isinstance(w, tk.Text))
            seen["rows"] = listbox.size()
            seen["newest"] = box.get("1.0", "end-1c")
            listbox.selection_clear(0, tk.END)
            listbox.selection_set(1)
            listbox.event_generate("<<ListboxSelect>>")
            self.tk.update()
            seen["older"] = box.get("1.0", "end-1c")
            with mock.patch.object(memory_mixin.messagebox, "askyesno", return_value=True):
                _button(dlg, "Make this the memory again").invoke()

        self.tk.after(150, choose)
        chosen = host._memory_states_dialog(self.tk, "shared", versions)
        self.assertEqual(seen, {"rows": 2, "newest": "two", "older": "one"})
        self.assertEqual(chosen, versions[1])


if __name__ == "__main__":
    unittest.main()
