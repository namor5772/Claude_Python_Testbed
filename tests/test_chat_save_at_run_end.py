"""A run's chat is saved when the run ENDS, not only when a message is added
(2026-12-06).

The chat files (<name>.json + <name>.txt, the .txt a copy of the output pane)
were rewritten in two places only: the periodic save, every ten seconds, when
the NUMBER OF MESSAGES had changed since its last save, and the close of the
window. Nothing a run prints as it ends is a message — the reply that ends a
Convo-mode run ("quit", or nothing), "Conversation ended.", the remembering,
the last cost line with the run's total, the "Logged API cost to …" line, the
model restored after an upgrade — so the saved transcript stopped short of
them unless MyAgent was closed with that chat still on screen, and the next
START cleared the pane for good. Found on
Reconcile_Banking_Transactions_2026-12-06_084811: last saved at 09:46:23, when
its final Agent Request opened; ended at 10:05:13. Of the 36 newest chats on
that machine 15 were cut this way: seven at an Agent Request (Convo mode: the
ending reply adds no message), eight at or just before "Remembering this
conversation…" (the save fired once on the run's last message, the later
lines added none).

Now stream_worker posts one `save_chat` message as the LAST thing a run does
when the run leaves MyAgent open (a run that closes it is saved by the close),
and check_queue answers it with chat_mixin._save_run_chat: the queue is first
in, first out, so every line the run printed is in the pane by then. And
START, which clears the pane and renames the box, first writes the
conversation on screen if its files do not hold all of it
(_save_chat_before_reset) — and writes nothing when they do, so a run's files
keep the time the run ended.

The window tests build the real main window on a withdrawn Tk root and run
the real stream_worker over a scripted provider call; they skip without a
display.
"""

import gc
import inspect
import json
import queue
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

import myagent.chat_mixin as cm
import myagent.safety_mixin as sfm
import myagent.state_mixin as stm
import myagent.streaming_mixin as sm
from myagent.chat_mixin import ChatMixin
from myagent.event_loop_mixin import EventLoopMixin
from myagent.ui_mixin import UIMixin
from tests._util import stub
from tests.test_costlog_run_fields import _Host

REPO = Path(__file__).resolve().parents[1]
USAGE = {"input_tokens": 1000, "output_tokens": 100}


class _Var:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value


class _Root:
    """Records what the worker schedules on the Tk thread (the close)."""

    def __init__(self):
        self.after_calls = []

    def after(self, ms, fn):
        self.after_calls.append((ms, fn))


class _Entry:
    """The "Save Chat as" box."""

    def __init__(self, text=""):
        self.text = text

    def get(self):
        return self.text


class _Pane:
    """The output pane as the save reads it: Tk hands back a final newline."""

    def __init__(self, text=""):
        self.text = text

    def get(self, start, end):
        return self.text + "\n"


def _kinds(q):
    kinds = []
    while True:
        try:
            kinds.append(q.get_nowait())
        except queue.Empty:
            return kinds


class _Isolated(unittest.TestCase):
    """A cost log and a chats folder of the test's own."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.chats = self.tmp / "saved_chats"
        for target, name, value in ((sm, "APICOST_LOG_FILE", str(self.tmp / "APICostLog_test.txt")),
                                    (cm, "CHATS_DIR", str(self.chats))):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def txt(self, name):
        return (self.chats / f"{name}.txt").read_text(encoding="utf-8")

    def saved_messages(self, name):
        return json.loads((self.chats / f"{name}.json").read_text(encoding="utf-8"))["messages"]


# ── the worker: what it posts last ─────────────────────────────────────────

class _WorkerHost(_Host):
    """test_costlog_run_fields' two-call host (a tool round, then the end of
    the turn or an error) whose Activity lines reach the queue, as on the app."""

    def __init__(self, second_call="end", headless=False, result_file=None):
        super().__init__(second_call=second_call)
        self._headless = headless
        self._result_file = result_file
        self.root = _Root()
        self._on_close = lambda: None

    def _tool_info(self, msg):
        self.queue.put({"type": "tool_info", "content": msg})


class _ConvoHost(_WorkerHost):
    """One call that ends its turn with text; Convo mode then asks, and the
    reply — an end word, or nothing — ends the run."""

    def __init__(self, reply="quit", **kwargs):
        super().__init__(**kwargs)
        self.conversational_enabled = _Var(True)
        self.reply = reply
        self.at_dialog = None

    def _stream_anthropic_call(self, messages, max_retries, label_emitted):
        self._calls_made += 1
        return "end_turn", [], "All done.", False, True, dict(USAGE)

    def do_user_prompt(self, message, convo=False, preface=""):
        self.queue.put({"type": "user_prompt_request", "content": message})
        if self.at_dialog is not None:
            self.at_dialog()
        return self.reply

    def _take_prompt_images(self):
        return []


class WorkerTests(_Isolated):

    def run_host(self, host, messages=None):
        messages = [{"role": "user", "content": "go"}] if messages is None else messages
        host.stream_worker(messages)
        return _kinds(host.queue), messages

    @staticmethod
    def where(msgs, kind, needle=""):
        return [i for i, m in enumerate(msgs)
                if m["type"] == kind and needle in str(m.get("content", ""))]

    def test_a_run_that_leaves_myagent_open_asks_for_the_save_last(self):
        msgs, _ = self.run_host(_WorkerHost())
        self.assertEqual([m["type"] for m in msgs][-2:], ["complete", "save_chat"])
        self.assertEqual(len(self.where(msgs, "save_chat")), 1)
        # ...after everything the end of the run printed.
        self.assertLess(self.where(msgs, "tool_info", "Logged API cost to")[0],
                        self.where(msgs, "save_chat")[0])

    def test_a_failed_run_asks_after_its_closing_lines_not_after_the_error(self):
        # The error is queued first and the run's closing lines after it: a
        # save made on `error` would miss them.
        msgs, _ = self.run_host(_WorkerHost(second_call="raise"))
        error = self.where(msgs, "error")[0]
        logged = self.where(msgs, "tool_info", "Logged API cost to")[0]
        self.assertLess(error, logged)
        self.assertEqual(msgs[-1]["type"], "save_chat")
        self.assertLess(logged, len(msgs) - 1)

    def test_the_reply_that_ends_a_convo_run_adds_no_message(self):
        # Why the periodic save, which watches the message count, never
        # wrote the end of such a run.
        for reply in ("quit", "stop", ""):
            with self.subTest(reply=reply):
                host = _ConvoHost(reply=reply)
                counted = []
                messages = [{"role": "user", "content": "go"}]
                host.at_dialog = lambda: counted.append(len(messages))
                msgs, _ = self.run_host(host, messages)
                self.assertEqual(counted, [2])                  # the answer, then the dialog
                self.assertEqual(len(messages), 2)              # the reply added nothing
                self.assertTrue(self.where(msgs, "tool_info", "Conversation ended."))
                self.assertEqual(msgs[-1]["type"], "save_chat")

    def test_a_run_that_closes_myagent_leaves_the_save_to_the_close(self):
        cases = {
            "headless": lambda: _WorkerHost(headless=True),
            "a result file": lambda: _WorkerHost(result_file=str(self.tmp / "result.json")),
            "exit typed into the dialog": lambda: _ConvoHost(reply="exit"),
            "a headless run that failed": lambda: _WorkerHost(second_call="raise", headless=True),
        }
        for label, make in cases.items():
            with self.subTest(run=label):
                host = make()
                msgs, _ = self.run_host(host)
                self.assertEqual(self.where(msgs, "save_chat"), [])
                self.assertEqual([fn for _ms, fn in host.root.after_calls], [host._on_close])

    def test_an_open_run_schedules_no_close(self):
        host = _WorkerHost()
        self.run_host(host)
        self.assertEqual(host.root.after_calls, [])


# ── the save: what it records, and START's use of it ───────────────────────

class _SaveHost(ChatMixin):
    def __init__(self, messages=(), name="Chat_A", pane=""):
        self.messages = list(messages)
        self.chat_name_entry = _Entry(name)
        self.chat_display = _Pane(pane)
        self.save_thinking = _Var(False)
        self.system_prompt = "You are an agent."
        self.agent_instruction_name = "Chat"
        self.provider, self.model, self.temperature = "Anthropic", "claude-haiku-5-5", 1.0
        self.thinking_enabled, self.thinking_effort = False, "high"
        self.thinking_budget, self.thinking_mode = 8192, "off"

    def _get_tools(self):
        return []


GO = {"role": "user", "content": "go"}
DONE = {"role": "assistant", "content": "done"}


class SaveRecordTests(_Isolated):

    def test_a_save_records_the_message_count_and_the_pane_text(self):
        host = _SaveHost([GO, DONE], pane="Agent:\ndone\n\n")
        host._auto_save_on_close()
        self.assertEqual(self.txt("Chat_A"), "Agent:\ndone")
        self.assertEqual(self.saved_messages("Chat_A"), [GO, DONE])
        self.assertEqual(host._last_autosaved_msg_count, 2)
        self.assertEqual(host._chat_saved_text, "Agent:\ndone")

    def test_a_message_added_while_the_files_are_written_still_looks_unsaved(self):
        host = _SaveHost([GO], pane="x")
        real = host._save_chat_file

        def save_then_append(name, data):
            real(name, data)
            host.messages.append(DONE)          # the worker, meanwhile

        host._save_chat_file = save_then_append
        host._auto_save_on_close()
        self.assertEqual(host._last_autosaved_msg_count, 1)
        self.assertEqual(len(host.messages), 2)

    def test_a_transcript_that_could_not_be_written_records_nothing(self):
        host = _SaveHost([GO], pane="x")
        host.chat_display.get = mock.Mock(side_effect=tk.TclError("no pane"))
        host._auto_save_on_close()
        self.assertFalse(hasattr(host, "_chat_saved_text"))
        self.assertFalse(hasattr(host, "_last_autosaved_msg_count"))

    def test_no_conversation_or_no_name_saves_nothing(self):
        for host in (_SaveHost([], pane="x"), _SaveHost([GO], name="  ", pane="x")):
            host._auto_save_on_close()
            self.assertFalse(self.chats.exists())
            self.assertFalse(hasattr(host, "_chat_saved_text"))

    def test_the_run_end_save_survives_a_share_that_cannot_be_written(self):
        host = _SaveHost([GO], pane="x")
        host._save_chat_file = mock.Mock(side_effect=OSError("share offline"))
        host._save_run_chat()                   # must not raise into check_queue
        self.assertFalse(hasattr(host, "_chat_saved_text"))

    def test_the_periodic_save_does_not_repeat_a_run_end_save(self):
        class _TickHost(stm.StateMixin, _SaveHost):
            pass

        host = _TickHost([GO, DONE], pane="Agent:\ndone")
        host.root = _Root()
        host._save_last_state = lambda: None
        with mock.patch.object(host, "_save_chat_file", wraps=host._save_chat_file) as save:
            host._save_run_chat()
            host._periodic_save()               # nothing new since the run ended
            self.assertEqual(save.call_count, 1)
            host.messages.append(GO)
            host._periodic_save()               # a new message is still saved
            self.assertEqual(save.call_count, 2)


class BeforeResetTests(_Isolated):
    """START writes the conversation on screen first — only if it must."""

    def saved_host(self, pane="Agent:\ndone"):
        host = _SaveHost([GO, DONE], pane=pane)
        host._save_run_chat()
        return host

    def counted(self, host):
        return mock.patch.object(host, "_save_chat_file", wraps=host._save_chat_file)

    def test_nothing_is_written_when_the_files_hold_everything(self):
        host = self.saved_host()
        with self.counted(host) as save:
            host._save_chat_before_reset()
        save.assert_not_called()

    def test_lines_printed_after_the_last_save_are_written(self):
        host = self.saved_host()
        host.chat_display.text += "\nError: boom\nLogged API cost to log.txt: line"
        host._save_chat_before_reset()
        self.assertTrue(self.txt("Chat_A").endswith("Logged API cost to log.txt: line"))
        self.assertEqual(host._chat_saved_text, host.chat_display.text)

    def test_a_message_the_files_lack_is_written(self):
        host = self.saved_host()
        host.messages.append(GO)
        host._save_chat_before_reset()
        self.assertEqual(len(self.saved_messages("Chat_A")), 3)

    def test_a_conversation_never_saved_is_written(self):
        host = _SaveHost([GO, DONE], pane="Agent:\ndone")
        host._save_chat_before_reset()
        self.assertEqual(self.txt("Chat_A"), "Agent:\ndone")

    def test_no_conversation_writes_nothing(self):
        host = _SaveHost([], pane="A warning posted at launch")
        host._save_chat_before_reset()
        self.assertFalse(self.chats.exists())

    def test_an_emptied_name_box_writes_nothing_more(self):
        host = self.saved_host()
        host.chat_display.text += "\nmore"
        host.chat_name_entry.text = ""
        with self.counted(host) as save:
            host._save_chat_before_reset()
        save.assert_not_called()

    def test_a_save_that_fails_does_not_stop_the_start(self):
        host = self.saved_host()
        host.chat_display.text += "\nmore"
        host._save_chat_file = mock.Mock(side_effect=OSError("share offline"))
        host._save_chat_before_reset()          # must not raise into _start_agent


class StartAgentTests(unittest.TestCase):

    def host(self, order, **attrs):
        values = dict(
            streaming=False, agent_instruction="do the thing", messages=[GO, DONE],
            stop_requested=False, pending_images=[], _start_button=mock.Mock(),
            _stop_button=mock.Mock(), instruction_button=mock.Mock(),
            stream_worker=lambda *args: None, append_message=lambda *a, **k: None,
            _save_chat_before_reset=lambda: order.append("save the old chat"),
            _name_run_chat=lambda: order.append("name the new chat"))
        values.update(attrs)
        host = stub(sfm.SafetyMixin, **values)
        host.chat_display = mock.Mock()
        host.chat_display.delete.side_effect = lambda *a: order.append("clear the pane")
        return host

    def test_the_old_chat_is_saved_before_the_box_is_renamed_and_the_pane_cleared(self):
        order = []
        host = self.host(order)
        with mock.patch.object(sfm.threading, "Thread"):
            host._start_agent()
        self.assertEqual(order, ["save the old chat", "name the new chat", "clear the pane"])

    def test_a_start_that_does_not_start_saves_nothing(self):
        order = []
        self.host(order, streaming=True)._start_agent()      # a run is going
        with mock.patch.object(sfm.messagebox, "showwarning"):
            self.host(order, agent_instruction="  ")._start_agent()
        self.assertEqual(order, [])

    def test_the_source_order(self):
        src = inspect.getsource(sfm.SafetyMixin._start_agent)
        self.assertLess(src.index("self._save_chat_before_reset()"),
                        src.index("self._name_run_chat()"))
        self.assertLess(src.index("self._save_chat_before_reset()"),
                        src.index('self.chat_display.delete("1.0", tk.END)'))


class WiringTests(unittest.TestCase):

    def test_check_queue_answers_the_message_with_the_run_end_save(self):
        src = inspect.getsource(EventLoopMixin.check_queue)
        branch = src[src.index('elif msg["type"] == "save_chat":'):]
        self.assertIn('getattr(self, "_save_run_chat", None)', branch)

    def test_a_host_without_the_chat_mixin_ignores_the_message(self):
        host = stub(EventLoopMixin, queue=queue.Queue(), root=_Root(),
                    debug_enabled=_Var(False), show_activity=_Var(False),
                    tool_calls_enabled=_Var(False))
        host.queue.put({"type": "save_chat"})
        host.check_queue()
        self.assertTrue(host.queue.empty())

    def test_both_loop_end_paths_end_with_the_one_helper(self):
        src = inspect.getsource(sm.StreamingMixin.stream_worker)
        tail = src[src.index('self.queue.put({"type": "complete"})'):]
        self.assertEqual(tail.count("_close_or_save_chat()"), 2)
        self.assertNotIn("_close_if_due()", tail)

    def test_the_app_starts_with_no_saved_text(self):
        self.assertIn("self._chat_saved_text = None",
                      (REPO / "MyAgent.py").read_text(encoding="utf-8"))


# ── the real window: the files hold the run's last lines ───────────────────

class _RunWindow(_ConvoHost, UIMixin, EventLoopMixin, ChatMixin):
    """The real main window, queue renderer and chat save around the real
    stream_worker, the provider call scripted."""

    script = "convo"

    def _stream_anthropic_call(self, messages, max_retries, label_emitted):
        if self.script == "convo":
            return _ConvoHost._stream_anthropic_call(self, messages, max_retries, label_emitted)
        return _Host._stream_anthropic_call(self, messages, max_retries, label_emitted)

    def _get_tools(self):
        return []


class WindowTests(_Isolated):

    def setUp(self):
        super().setUp()
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:  # headless box, no display
            self.skipTest(f"Tk unavailable: {exc}")
        self.root.withdraw()
        app = stub(_RunWindow, root=self.root, provider="OpenAI", model="m",
                   available_models=["m"], temperature=1.0, queue=queue.Queue())
        for name in ("debug_enabled", "tool_calls_enabled", "show_activity",
                     "show_thinking", "save_thinking", "diag_enabled"):
            setattr(app, name, tk.BooleanVar(master=self.root, value=False))
        app._update_title = lambda: None
        app._get_display_name = lambda model_id: model_id
        app.open_instruction_editor = app._start_agent = app._stop_agent = lambda: None
        app._voice_setup_from_main = lambda: None
        app._upgrade_setup_from_main = lambda: None
        app._other_setup_from_main = lambda: None
        app.setup_ui()
        app.show_activity.set(True)             # the run's lines, as the user sees them
        # The run itself: test_costlog_run_fields._Host's state, on Anthropic.
        app.provider, app.model = "Anthropic", "claude-sonnet-5"
        app._temp_var = _Var(1.0)
        app.thinking_enabled, app.thinking_effort = False, "high"
        app.thinking_budget, app.thinking_mode = 8192, "off"
        app.stop_requested, app._headless, app._result_file = False, False, None
        app.agent_instruction_name, app.system_prompt = "Convo Run", "You are an agent."
        app._second_call, app._calls_made, app.tool_calls = "end", 0, []
        app.conversational_enabled = _Var(False)
        app.reply, app.at_dialog = "quit", None
        app.messages = [dict(GO)]
        app.chat_name_entry.insert(0, "Run_Chat")
        self.app = app

    def tearDown(self):
        # The real check_queue re-arms its own 50 ms poll: cancel it, and
        # collect the stub's cycles (Tk variables among them) on this thread
        # before the root goes — tests/test_agent_request_display.py's rule.
        root = getattr(self, "root", None)
        if root is not None:
            for after_id in root.tk.splitlist(root.tk.call("after", "info")):
                root.after_cancel(after_id)
            self.app = None
            gc.collect()
            root.destroy()

    def test_a_convo_run_ended_by_a_reply_is_saved_to_its_last_line(self):
        # The run that found it: the answer is a message, so the periodic
        # save writes the files as the dialog opens; the reply that ends the
        # run is not one, and nothing after it is.
        app = self.app
        app.conversational_enabled = _Var(True)
        seen = {}

        def at_dialog():
            app.check_queue()                   # the pane as the dialog opens
            app._auto_save_on_close()           # the ten-second save, on the new message
            seen["messages"] = len(app.messages)
            seen["txt"] = self.txt("Run_Chat")

        app.at_dialog = at_dialog
        app.stream_worker(app.messages)
        self.assertNotIn("Conversation ended.", seen["txt"])
        self.assertTrue(seen["txt"].rstrip().endswith("('Quit.' and 'Exit!' work too)."))
        self.assertEqual(self.txt("Run_Chat"), seen["txt"])     # as it stayed until 2026-12-06
        self.assertEqual(len(app.messages), seen["messages"])   # ...the count never moved again

        app.check_queue()                       # the run's last messages, the save among them
        text = self.txt("Run_Chat")
        self.assertTrue(text.startswith(seen["txt"]))
        tail = text[len(seen["txt"]):]
        self.assertIn("Conversation ended.", tail)
        self.assertIn("Logged API cost to", tail)
        self.assertLess(tail.index("Conversation ended."), tail.index("Logged API cost to"))
        self.assertEqual(text, app.chat_display.get("1.0", tk.END).rstrip())
        self.assertEqual(len(self.saved_messages("Run_Chat")), len(app.messages))
        self.assertEqual(app._last_autosaved_msg_count, len(app.messages))
        self.assertFalse(app.streaming)

    def test_a_run_that_ends_by_itself_is_saved_with_its_log_line(self):
        app = self.app
        app.script = "tool round"
        app.stream_worker(app.messages)
        self.assertFalse((self.chats / "Run_Chat.txt").exists())    # nothing saved it yet
        app.check_queue()
        text = self.txt("Run_Chat")
        self.assertIn("Logged API cost to", text)
        self.assertEqual(text, app.chat_display.get("1.0", tk.END).rstrip())
        self.assertEqual(len(self.saved_messages("Run_Chat")), len(app.messages))

    def test_a_run_that_fails_is_saved_with_its_error_and_what_followed(self):
        app = self.app
        app.script, app._second_call = "tool round", "raise"
        app.stream_worker(app.messages)
        app.check_queue()
        text = self.txt("Run_Chat")
        self.assertIn("Error: boom on call 2", text)
        self.assertLess(text.index("Error: boom on call 2"), text.index("Logged API cost to"))

    def test_a_second_start_writes_the_first_chat_only_if_the_pane_moved_on(self):
        app = self.app
        app.script = "tool round"
        app.stream_worker(app.messages)
        app.check_queue()
        with mock.patch.object(app, "_save_chat_file", wraps=app._save_chat_file) as save:
            app._save_chat_before_reset()       # START, the pane as the run left it
            save.assert_not_called()
            app._chat_insert(("⚠ a warning posted while idle\n", "warning"))
            app._save_chat_before_reset()
            self.assertEqual(save.call_count, 1)
        self.assertIn("a warning posted while idle", self.txt("Run_Chat"))


if __name__ == "__main__":
    unittest.main()
