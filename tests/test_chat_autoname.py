"""Every MyAgent run names its chat (2026-10-07), and the cost log says which.

A -l / headless launch always filled "Save Chat as" with "<Name>_<timestamp>"
so its transcript was captured; a GUI run started with the box empty (the
default) saved nothing, and one started with the previous run's name still in
the box overwrote that run's files. Now _start_agent gives EVERY run a chat
name through chat_mixin._name_run_chat: the box's text when the user typed
one, else a fresh "<Instruction>_<YYYY-MM-DD_HHMMSS>" ("Agent_…" for an
ad-hoc run) put into the box — also when the box still holds the auto name
of the previous run, since each START is a new conversation. The -l path
leaves the box empty and relies on the same code: one place, one form.

And since every run now has one, the cost log records it: a 14th field, the
chat file stem (saved_chats/<stem>.json + .txt — no extension), sanitised
like the instruction; with it the 13th field (the per-model split) is ALWAYS
present, blank for a one-model run, so the two can never be confused. A
caller without a chat (SelfBot, a bare host) keeps the 12-/13-field shapes
exactly — tests/test_costlog_params.py and tests/test_costlog_split.py pin
that. Both viewers render it as the rightmost CHAT column
(tests/test_costlog_viewer_days.py's ChatColumnTests run the real viewer on
such lines).

An auto name is CLAIMED as it is given (2026-12-03, ClaimTests): the stamp
counts seconds, so two runs of one instruction started in the same second —
every parallel run_instruction fan-out — had one name, wrote the same two
files and lost one transcript. _claim_chat_name creates the name's .json
exclusively (an empty chat the first save replaces); the run that finds it
taken is named "<name>_2", then "_3" …; a typed name is never claimed. Every
test that names a run therefore works in a temporary chats folder.
"""

import inspect
import json
import os
import re
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import myagent.chat_mixin as cm
from myagent import datapaths, memory
import myagent.safety_mixin as sfm
import myagent.state_mixin as stm
import myagent.streaming_mixin as sm
from tests.test_costlog_run_fields import _Host


class _Entry:
    """A stand-in for the tk.Entry "Save Chat as" box: get / delete / insert."""

    def __init__(self, text=""):
        self.text = text

    def get(self):
        return self.text

    def delete(self, first, last=None):
        self.text = ""

    def insert(self, index, text):
        self.text = self.text[:index] + text + self.text[index:]


class _NameHost(cm.ChatMixin):
    def __init__(self, instruction="Balance Westpac", box=""):
        self.agent_instruction_name = instruction
        self.chat_name_entry = _Entry(box)
        self._auto_chat_name = None
        self._run_chat_name = ""


def _stamp(*stamps):
    return mock.patch.object(cm.time, "strftime", side_effect=list(stamps))


class _ChatsDir(unittest.TestCase):
    """Naming a run creates a file (the claim): these tests get a chats
    folder of their own, never the real <MyAppShare>/saved_chats."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.chats = Path(tmp.name) / "saved_chats"     # made by the claim itself
        patcher = mock.patch.object(cm, "CHATS_DIR", str(self.chats))
        patcher.start()
        self.addCleanup(patcher.stop)

    def files(self):
        return sorted(p.name for p in self.chats.iterdir()) if self.chats.is_dir() else []


class AutoNameTests(unittest.TestCase):

    def test_the_form_is_the_instruction_name_then_a_timestamp(self):
        with _stamp("2026-10-07_091500"):
            self.assertEqual(_NameHost()._new_auto_chat_name(),
                             "Balance Westpac_2026-10-07_091500")

    def test_an_ad_hoc_run_is_named_agent(self):
        with _stamp("2026-10-07_091500"):
            self.assertEqual(_NameHost(instruction="")._new_auto_chat_name(),
                             "Agent_2026-10-07_091500")

    def test_the_timestamp_is_the_launch_paths_format(self):
        # Real strftime: "<Name>_YYYY-MM-DD_HHMMSS", what -l always wrote.
        self.assertRegex(_NameHost()._new_auto_chat_name(),
                         r"^Balance Westpac_\d{4}-\d{2}-\d{2}_\d{6}$")


class NameRunChatTests(_ChatsDir):

    def test_an_empty_box_gets_the_auto_name(self):
        host = _NameHost(box="")
        with _stamp("2026-10-07_091500"):
            name = host._name_run_chat()
        self.assertEqual(name, "Balance Westpac_2026-10-07_091500")
        self.assertEqual(host.chat_name_entry.get(), name)   # shown in the box
        self.assertEqual(host._run_chat_name, name)          # the log's stem
        self.assertEqual(host._auto_chat_name, name)         # remembered as auto

    def test_a_typed_name_is_kept_and_its_file_stem_recorded(self):
        host = _NameHost(box="  my: chat  ")
        self.assertEqual(host._name_run_chat(), "my: chat")
        self.assertEqual(host.chat_name_entry.get(), "  my: chat  ")   # untouched
        self.assertEqual(host._run_chat_name, "my_ chat")              # as the file is named
        self.assertIsNone(host._auto_chat_name)

    def test_the_previous_runs_auto_name_is_replaced_by_a_fresh_one(self):
        # Each START is a new conversation: reusing the name the app gave the
        # last run would overwrite that run's transcript.
        host = _NameHost(box="")
        with _stamp("2026-10-07_091500", "2026-10-07_093000"):
            first = host._name_run_chat()
            second = host._name_run_chat()          # the box still holds `first`
        self.assertEqual(first, "Balance Westpac_2026-10-07_091500")
        self.assertEqual(second, "Balance Westpac_2026-10-07_093000")
        self.assertEqual(host.chat_name_entry.get(), second)
        self.assertEqual(host._run_chat_name, second)

    def test_a_name_the_user_edited_after_an_auto_name_is_kept(self):
        host = _NameHost(box="")
        with _stamp("2026-10-07_091500"):
            host._name_run_chat()
        host.chat_name_entry.text = "Keep me"
        self.assertEqual(host._name_run_chat(), "Keep me")
        self.assertEqual(host._run_chat_name, "Keep me")

    def test_the_stem_is_exactly_what_sanitize_filename_writes(self):
        raw = 'a<b>:"c/d\\e|f?g*h. '
        host = _NameHost(box=raw)
        host._name_run_chat()
        self.assertEqual(host._run_chat_name + ".json", cm.ChatMixin._sanitize_filename(raw))
        self.assertEqual(host._run_chat_name, 'a_b___c_d_e_f_g_h')

    def test_the_instruction_name_is_whitespace_collapsed(self):
        host = _NameHost(instruction="  Two   words\n", box="")
        with _stamp("2026-10-07_091500"):
            self.assertEqual(host._name_run_chat(), "Two words_2026-10-07_091500")


class WiringTests(unittest.TestCase):

    def test_start_agent_names_the_chat_before_the_run_is_reset_and_started(self):
        src = inspect.getsource(sfm.SafetyMixin._start_agent)
        self.assertIn("self._name_run_chat()", src)
        self.assertLess(src.index("self._name_run_chat()"), src.index("self.messages = []"))
        self.assertLess(src.index("self._name_run_chat()"), src.index("stream_worker"))

    def test_the_launch_path_leaves_the_naming_to_start_agent(self):
        src = inspect.getsource(stm.StateMixin._auto_launch)
        self.assertNotIn("strftime", src)
        self.assertNotIn("chat_name_entry.insert", src)
        self.assertIn("self.chat_name_entry.delete(0, tk.END)", src)
        self.assertLess(src.index("self.chat_name_entry.delete(0, tk.END)"),
                        src.index("self.root.after(200, self._start_agent)"))

    def test_stream_worker_snapshots_the_stem_and_hands_it_to_the_log(self):
        src = inspect.getsource(sm.StreamingMixin.stream_worker)
        self.assertIn('chat_name = getattr(self, "_run_chat_name", "")', src)
        self.assertIn("chat=chat_name", src)


class _LogHost(sm.StreamingMixin):
    def __init__(self, provider="OpenAI", model="gpt-6-luna"):
        self.provider, self.model = provider, model

    def _get_model_param_summary(self):
        return "reasoning=Max verbosity=low"

    def _tool_info(self, msg):
        pass


class _Isolated(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.log = Path(tmp.name) / "APICostLog_test.txt"
        patcher = mock.patch.object(sm, "APICOST_LOG_FILE", str(self.log))
        patcher.start()
        self.addCleanup(patcher.stop)

    def fields(self):
        lines = self.log.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        self.log.unlink()
        return lines[0].split(";")


class LogLineTests(_Isolated):

    def test_the_chat_is_the_14th_field_and_forces_a_blank_13th(self):
        _LogHost()._log_api_cost(0.0129, had_usage=True, duration_secs=117,
                                 instruction="Act_on_unread_emails", calls=9,
                                 tokens=(612, 8138, 48113, 276910),
                                 chat="Act_on_unread_emails_2026-10-07_071620")
        f = self.fields()
        self.assertEqual(len(f), 14)
        self.assertEqual(f[6:8], ["Act_on_unread_emails", "9"])
        self.assertEqual(f[8:12], ["612", "8138", "48113", "276910"])
        self.assertEqual(f[12], "")                               # nothing to split
        self.assertEqual(f[13], "Act_on_unread_emails_2026-10-07_071620")

    def test_with_a_split_both_sit_in_their_own_places(self):
        split = {"claude-sonnet-5": [0.0264, 2, 60, 10324, 0],
                 "claude-fable-5-1": [0.141, 2, 226, 10372, 0]}
        _LogHost("Anthropic", "claude-fable-5-1")._log_api_cost(
            0.1674, had_usage=True, tokens=(4, 286, 20696, 0), split=split,
            chat="ZZ_2026-10-07_091500")
        f = self.fields()
        self.assertEqual(len(f), 14)
        self.assertEqual(f[12], "claude-sonnet-5,0.026400,2,60,10324,0"
                                "|claude-fable-5-1,0.141000,2,226,10372,0")
        self.assertEqual(f[13], "ZZ_2026-10-07_091500")

    def test_the_chat_is_sanitised_like_the_instruction(self):
        _LogHost()._log_api_cost(0.5, had_usage=True, tokens=(1, 2, 3, 4),
                                 chat="  odd; name\nwith   breaks ")
        f = self.fields()
        self.assertEqual(len(f), 14)
        self.assertEqual(f[13], "odd, name with breaks")

    def test_no_chat_keeps_the_12_field_shape(self):
        for chat in (None, "", "   "):
            with self.subTest(chat=chat):
                _LogHost()._log_api_cost(0.5, had_usage=True, tokens=(1, 2, 3, 4), chat=chat)
                self.assertEqual(len(self.fields()), 12)

    def test_no_chat_with_a_split_keeps_the_13_field_shape(self):
        _LogHost("Anthropic", "claude-fable-5-1")._log_api_cost(
            0.5, had_usage=True, tokens=(1, 2, 3, 4),
            split={"claude-sonnet-5": [0.1, 1, 1, 1, 1], "claude-fable-5-1": [0.4, 0, 1, 2, 3]})
        self.assertEqual(len(self.fields()), 13)


class StreamWorkerChatTests(_Isolated):
    """The real loop (tests/test_costlog_run_fields._Host: a stubbed
    Anthropic call, tool round then answer) hands the stem to the log."""

    def test_the_run_logs_its_chat_stem_on_both_loop_end_paths(self):
        for second in ("end", "raise"):
            with self.subTest(path=second):
                host = _Host(second_call=second)
                host._run_chat_name = "Balance Westpac_2026-10-07_091500"
                host.stream_worker([{"role": "user", "content": "go"}])
                f = self.fields()
                self.assertEqual(len(f), 14)
                self.assertEqual(f[6], "Balance Westpac")
                self.assertEqual(f[12], "")
                self.assertEqual(f[13], "Balance Westpac_2026-10-07_091500")

    def test_the_stem_is_snapshotted_at_run_start(self):
        # Like the instruction name: the box can be edited mid-run, and the
        # line belongs to the chat the run STARTED as.
        host = _Host(second_call="end")
        host._run_chat_name = "Started_as"
        real_call = host._stream_anthropic_call

        def rename_then_call(*a, **k):
            host._run_chat_name = "Renamed_mid_run"
            return real_call(*a, **k)

        host._stream_anthropic_call = rename_then_call
        host.stream_worker([{"role": "user", "content": "go"}])
        self.assertEqual(self.fields()[13], "Started_as")

    def test_a_host_without_a_chat_keeps_12_fields(self):
        host = _Host(second_call="end")
        host.stream_worker([{"role": "user", "content": "go"}])
        self.assertEqual(len(self.fields()), 12)


class ChatFileTests(_ChatsDir):
    """The stem the log records is where _auto_save_on_close writes."""

    def test_the_stem_plus_extension_is_the_saved_file(self):
        host = _NameHost(box="")
        with _stamp("2026-10-07_091500"):
            name = host._name_run_chat()
        self.assertEqual(Path(cm.ChatMixin._chat_file_path(name)).name,
                         host._run_chat_name + ".json")
        self.assertTrue(re.fullmatch(r"Balance Westpac_\d{4}-\d{2}-\d{2}_\d{6}", host._run_chat_name))


STAMP = "2026-12-03_101500"
NAME = f"Balance Westpac_{STAMP}"


class ClaimTests(_ChatsDir):
    """An auto name is claimed by creating its .json, exclusively."""

    def start(self, host=None, stamp=STAMP):
        host = host or _NameHost(box="")
        with mock.patch.object(cm.time, "strftime", return_value=stamp):
            return host, host._name_run_chat()

    def test_naming_a_run_creates_an_empty_myagent_chat_under_the_name(self):
        host, name = self.start()
        self.assertEqual(name, NAME)
        self.assertEqual(self.files(), [NAME + ".json"])
        path = self.chats / (NAME + ".json")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")),
                         {"name": NAME, "agent_instruction_name": "Balance Westpac", "messages": []})
        self.assertTrue(datapaths._is_myagent_chat(str(path)))        # MyAgent's, to the chats' migration
        self.assertEqual(memory.read_chat_transcript(str(path)), "")  # a run that has not saved yet
        self.assertEqual(os.path.normcase(host._chat_claim), os.path.normcase(str(path)))

    def test_two_runs_started_in_the_same_second_get_two_names(self):
        first, a = self.start()
        second, b = self.start()
        third, c = self.start()
        self.assertEqual([a, b, c], [NAME, NAME + "_2", NAME + "_3"])
        self.assertEqual(self.files(), [NAME + ".json", NAME + "_2.json", NAME + "_3.json"])
        for host, name in ((first, a), (second, b), (third, c)):
            self.assertEqual(host.chat_name_entry.get(), name)       # shown in the box
            self.assertEqual(host._run_chat_name, name)              # the cost log's CHAT
            self.assertEqual(host._auto_chat_name, name)             # still known as an auto name
            self.assertEqual(Path(cm.ChatMixin._chat_file_path(name)).name, name + ".json")

    def test_the_numbered_name_is_replaced_by_a_fresh_one_at_the_next_start(self):
        self.start()
        host, name = self.start()
        self.assertEqual(name, NAME + "_2")
        _, again = self.start(host, stamp="2026-12-03_101501")       # the box still holds "_2"
        self.assertEqual(again, "Balance Westpac_2026-12-03_101501")

    def test_an_earlier_runs_chat_of_that_name_is_passed_over_untouched(self):
        self.chats.mkdir()
        earlier = self.chats / (NAME + ".json")
        earlier.write_text('{"agent_instruction_name": "Balance Westpac", "messages": [1, 2]}',
                           encoding="utf-8")
        _, name = self.start()
        self.assertEqual(name, NAME + "_2")
        self.assertEqual(json.loads(earlier.read_text(encoding="utf-8"))["messages"], [1, 2])

    def test_a_typed_name_is_never_claimed(self):
        host = _NameHost(box="my chat")
        self.assertEqual(host._name_run_chat(), "my chat")
        self.assertEqual(self.files(), [])
        self.assertIsNone(getattr(host, "_chat_claim", None))

    def test_the_file_is_named_as_the_save_will_name_it(self):
        # The claim and the save must agree on the file: both go through
        # _chat_file_path, which swaps what a file name cannot hold.
        a = _NameHost(instruction="Pay: A/B", box="")
        b = _NameHost(instruction="Pay: A/B", box="")
        _, first = self.start(a)
        _, second = self.start(b)
        self.assertEqual((first, second), (f"Pay: A/B_{STAMP}", f"Pay: A/B_{STAMP}_2"))
        self.assertEqual(self.files(), [f"Pay_ A_B_{STAMP}.json", f"Pay_ A_B_{STAMP}_2.json"])
        self.assertEqual(b._run_chat_name, f"Pay_ A_B_{STAMP}_2")

    def test_the_first_save_replaces_the_empty_file_and_spends_the_claim(self):
        host, name = self.start()
        host._save_chat_file(name, {"messages": [{"role": "user", "content": "go"}],
                                    "agent_instruction_name": "Balance Westpac"})
        saved = json.loads((self.chats / (NAME + ".json")).read_text(encoding="utf-8"))
        self.assertEqual(saved["messages"], [{"role": "user", "content": "go"}])
        self.assertEqual(saved["name"], NAME)
        self.assertIsNone(host._chat_claim)
        host._save_chat_file(name, {"messages": [1, 2, 3]})          # later saves: nothing to release
        self.assertEqual(self.files(), [NAME + ".json"])

    def test_a_box_renamed_before_the_first_save_leaves_no_empty_chat(self):
        host, _ = self.start()
        host._save_chat_file("Renamed", {"messages": [1]})
        self.assertEqual(self.files(), ["Renamed.json"])
        self.assertIsNone(host._chat_claim)

    def test_a_rename_after_a_save_keeps_what_was_saved(self):
        host, name = self.start()
        host._save_chat_file(name, {"messages": [1]})
        host._save_chat_file("Renamed", {"messages": [1, 2]})
        self.assertEqual(self.files(), [NAME + ".json", "Renamed.json"])

    def test_a_run_restarted_before_any_save_leaves_no_empty_chat(self):
        host, first = self.start()
        _, second = self.start(host, stamp="2026-12-03_101507")
        self.assertEqual(second, "Balance Westpac_2026-12-03_101507")
        self.assertEqual(self.files(), [second + ".json"])           # the first claim went with it

    def test_another_runs_claim_is_never_removed(self):
        other, taken = self.start()
        host, name = self.start()                                    # "_2"
        host._save_chat_file("Renamed", {"messages": [1]})           # releases host's own claim only
        self.assertEqual(self.files(), [taken + ".json", "Renamed.json"])
        self.assertIsNotNone(other._chat_claim)

    def test_a_folder_that_cannot_be_written_leaves_the_name_unclaimed(self):
        for target, error in (("open", PermissionError("denied")), ("makedirs", OSError("no share"))):
            with self.subTest(fails=target):
                host = _NameHost(box="")
                with mock.patch.object(cm.os, target, side_effect=error):
                    _, name = self.start(host)
                self.assertEqual(name, NAME)                         # the run still has its name
                self.assertEqual(host._run_chat_name, NAME)
                self.assertIsNone(getattr(host, "_chat_claim", None))
        self.assertEqual(self.files(), [])

    def test_a_claim_whose_first_write_fails_still_holds_the_name(self):
        host = _NameHost(box="")
        with mock.patch.object(cm.json, "dump", side_effect=OSError("disk full")):
            _, name = self.start(host)
        self.assertEqual(name, NAME)
        self.assertEqual(self.files(), [NAME + ".json"])             # empty, but there: the name is taken
        _, second = self.start()
        self.assertEqual(second, NAME + "_2")

    def test_the_search_for_a_free_name_ends(self):
        self.chats.mkdir()
        with mock.patch.object(cm.ChatMixin, "_CHAT_CLAIM_TRIES", 3):
            for taken in (NAME, NAME + "_2", NAME + "_3"):
                (self.chats / (taken + ".json")).write_text("{}", encoding="utf-8")
            host, name = self.start()
        self.assertEqual(name, NAME)                                 # unclaimed, as before the claim existed
        self.assertIsNone(getattr(host, "_chat_claim", None))

    def test_runs_claiming_at_the_same_moment_all_get_different_names(self):
        # The race itself: sixteen runs of one instruction, one stamp, released
        # together. Exactly one creates each file (O_EXCL), so no name repeats.
        count = 16
        barrier = threading.Barrier(count)
        hosts = [_NameHost(box="") for _ in range(count)]
        names, errors = [], []

        def run(host):
            try:
                barrier.wait(timeout=10)
                names.append(host._name_run_chat())
            except Exception as exc:        # reported below, on the test's thread
                errors.append(exc)

        with mock.patch.object(cm.time, "strftime", return_value=STAMP):
            threads = [threading.Thread(target=run, args=(h,)) for h in hosts]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=20)
        self.assertEqual(errors, [])
        self.assertEqual(sorted(names), sorted([NAME] + [f"{NAME}_{n}" for n in range(2, count + 1)]))
        self.assertEqual(len(self.files()), count)

    def test_the_app_starts_with_no_claim(self):
        entry = (Path(__file__).resolve().parents[1] / "MyAgent.py").read_text(encoding="utf-8")
        self.assertIn("self._chat_claim = None", entry)


if __name__ == "__main__":
    unittest.main()
