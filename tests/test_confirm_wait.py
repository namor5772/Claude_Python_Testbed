"""A confirmation of an unattended run has a time limit (2026-12-03).

A command that matches a confirm pattern, and a mail tool that sends, trashes
or deletes, wait for a person's Allow. A run started at its window has one. A
run started unattended (--headless, or --result-file) may have nobody — and
its dialog waited for good, on a screen where nothing else of the run showed,
saying nothing of which run asked, with the run and whatever waited for it (a
parent's run_instruction) parked behind it. Found live the same day: a hidden
test run's `Get-ChildItem -Recurse`, then its parent's `Set-Content`.

Now (myagent/safety_mixin.py, `_confirm` and the methods around it):

* `_confirm_wait_limit` — None (no limit) for a run at its window,
  UNATTENDED_CONFIRM_WAIT_S for an unattended launch, and whatever
  --confirm-wait says when it is given (`forever`, a number of seconds, 0);
* with a limit the dialog names the run (a headless one) and counts down; a
  key or a click starts the count again; when the time is up it closes itself
  and the action is REFUSED — the model is told that no person decided
  (`unconfirmed_command_text`; the mail tools' "user denied" gets
  `unconfirmed_mail_note` in the dispatch);
* one unanswered confirmation is taken as nobody being there: the run's later
  ones are refused without a dialog;
* a limit of 0 shows no dialog at all — what run_instruction passes
  (`--confirm-wait 0`) for a child it was given `answers` for;
* a mail confirmation of a run with a limit goes through the same dialog
  (mail_common.confirm_action); a run without one, and SelfBot, keep the
  platform's Yes / No box.

The dialog tests build the real dialog on a transparent root, as
tests/test_review_safety.py's do; everything else runs on bare hosts.
"""

import gc
import inspect
import math
import os
import pathlib
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import unittest
from unittest import mock

from myagent import constants
from myagent import helpers
from myagent import mail_common
from myagent import safety_mixin
from myagent.gmail_mixin import GmailMixin
from myagent.helpers import _ToolBlock
from myagent.safety_mixin import SafetyMixin
from myagent.state_mixin import StateMixin
from myagent.streaming_mixin import StreamingMixin
from tests._util import stub
from tests.test_agent_request_display import _DialogHost, _walk
from tests.test_run_instruction_answers import _Case

REPO = pathlib.Path(__file__).resolve().parents[1]
LIMIT = constants.UNATTENDED_CONFIRM_WAIT_S
PATTERN = r"\bRemove-Item\b"
NOBODY_TO_ASK = "this run was started with nobody to ask (--confirm-wait 0)"
EARLIER = "an earlier confirmation of this run went unanswered, so this one was not shown"


def _read(*parts):
    return (REPO / pathlib.Path(*parts)).read_text(encoding="utf-8")


class _Run(SafetyMixin):
    """A run as the policy sees it: how it was started, and the flag."""
    _unattended_launch = StateMixin._unattended_launch


def run(headless=False, result_file=None, confirm_wait=None, **extra):
    return stub(_Run, _headless=headless, _result_file=result_file, _confirm_wait=confirm_wait,
                _disabled_confirm_patterns=set(), queue=queue.Queue(), root=None, **extra)


def warnings(host):
    out = []
    while not host.queue.empty():
        item = host.queue.get_nowait()
        if item["type"] == "warning":
            out.append(item["content"])
    return out


# ── The policy ───────────────────────────────────────────────────────────

class LimitTests(unittest.TestCase):

    def test_the_default_is_five_minutes(self):
        self.assertEqual(LIMIT, 300)

    def test_a_run_at_its_window_has_no_limit(self):
        self.assertIsNone(run()._confirm_wait_limit())

    def test_an_unattended_launch_has_the_default(self):
        self.assertEqual(run(headless=True)._confirm_wait_limit(), LIMIT)
        # run_instruction's waited child with headless=false: a window, and
        # still nobody to answer (state_mixin._unattended_launch).
        self.assertEqual(run(result_file="r.json")._confirm_wait_limit(), LIMIT)

    def test_the_flag_decides_when_it_is_given(self):
        self.assertIsNone(run(headless=True, confirm_wait=math.inf)._confirm_wait_limit())
        self.assertEqual(run(headless=True, confirm_wait=0)._confirm_wait_limit(), 0)
        self.assertEqual(run(headless=True, confirm_wait=45)._confirm_wait_limit(), 45)
        self.assertEqual(run(confirm_wait=45)._confirm_wait_limit(), 45)    # a run at its window too
        self.assertEqual(run(confirm_wait=-3)._confirm_wait_limit(), 0)     # never a negative wait

    def test_a_host_that_cannot_say_how_it_was_started_has_no_limit(self):
        # SafetyMixin alone (a test host, a future composition): as before.
        self.assertIsNone(stub(SafetyMixin, _headless=True)._confirm_wait_limit())

    def test_what_is_refused_before_any_dialog(self):
        host = run(headless=True)
        self.assertEqual(host._confirm_unasked_reason(None), "")
        self.assertEqual(host._confirm_unasked_reason(300), "")
        self.assertEqual(host._confirm_unasked_reason(0), NOBODY_TO_ASK)
        host._confirm_unanswered = True
        self.assertEqual(host._confirm_unasked_reason(300), EARLIER)
        self.assertEqual(host._confirm_unasked_reason(None), "")    # no limit: always asked

    def test_a_limit_in_words(self):
        text = SafetyMixin._confirm_wait_text
        self.assertEqual([text(300), text(120), text(90), text(60), text(1), text(0.4)],
                         ["5 minutes", "2 minutes", "90 seconds", "60 seconds", "1 second",
                          "0.4 seconds"])

    def test_who_asks(self):
        self.assertEqual(run()._confirm_asker(), "")                # its window says it
        host = run(headless=True, agent_instruction_name="  Balance   Westpac ")
        self.assertEqual(host._confirm_asker(), 'Asked by the headless run of "Balance Westpac" '
                                                f"(MyAgent process {os.getpid()}).")
        self.assertEqual(run(headless=True)._confirm_asker(),
                         f"Asked by a headless run (MyAgent process {os.getpid()}).")

    def test_a_new_run_asks_again(self):
        src = inspect.getsource(SafetyMixin._start_agent)
        self.assertIn("self._confirm_unanswered = False", src)
        self.assertLess(src.index("self._confirm_unanswered = False"), src.index("stream_worker"))


# ── The flag ─────────────────────────────────────────────────────────────

class FlagTests(unittest.TestCase):

    def test_seconds_zero_and_forever(self):
        parse = helpers.confirm_wait_seconds
        self.assertEqual(parse("forever"), math.inf)
        self.assertEqual(parse(" Forever "), math.inf)
        self.assertEqual((parse("0"), parse("90"), parse("2.5")), (0, 90, 2.5))
        self.assertIsInstance(parse("90"), int)

    def test_anything_else_is_refused(self):
        for bad in ("soon", "", "-1", "inf", "nan", "5m", "never"):
            with self.subTest(value=bad):
                with self.assertRaises(ValueError):
                    helpers.confirm_wait_seconds(bad)

    def test_myagent_takes_the_flag_and_keeps_it(self):
        entry = _read("MyAgent.py")
        self.assertIn('parser.add_argument("--confirm-wait", metavar="SECONDS", '
                      "type=confirm_wait_seconds,", entry)
        self.assertIn("confirm_wait=args.confirm_wait)", entry)
        self.assertIn("confirm_wait=None):", entry)
        self.assertIn("self._confirm_wait = confirm_wait", entry)
        self.assertIn("self._confirm_unanswered = False", entry)
        self.assertIn('self._confirm_refusal = ""', entry)
        self.assertIn("{UNATTENDED_CONFIRM_WAIT_S} for one started with", entry)

    def test_a_mistyped_value_starts_nothing(self):
        # argparse ends the process on a bad value BEFORE any window or run:
        # a typo must not start a run that waits in a way nobody asked for.
        done = subprocess.run([sys.executable, str(REPO / "MyAgent.py"), "--confirm-wait", "soon"],
                              capture_output=True, text=True, timeout=120, cwd=str(REPO))
        self.assertEqual(done.returncode, 2)
        self.assertIn("argument --confirm-wait: invalid", done.stderr)


# ── Refused without a dialog ─────────────────────────────────────────────

class NotAskedTests(unittest.TestCase):
    """root is None on these hosts: a dialog would raise."""

    def test_a_run_that_cannot_ask_refuses_at_once(self):
        host = run(headless=True, confirm_wait=0)
        self.assertIs(host._request_confirmation("Remove-Item x", PATTERN), False)
        self.assertEqual(host._confirm_refusal, NOBODY_TO_ASK)
        self.assertEqual(warnings(host), [
            f"⚠ Not confirmed — {NOBODY_TO_ASK}: the command (pattern: {PATTERN}) was refused.\n"])

    def test_after_an_unanswered_one_the_rest_are_not_shown(self):
        host = run(headless=True, _confirm_unanswered=True)
        self.assertIs(host._request_confirmation("Remove-Item x", PATTERN), False)
        self.assertEqual(host._confirm_refusal, EARLIER)
        self.assertEqual(len(warnings(host)), 1)

    def test_run_command_tells_the_model_what_happened_and_runs_nothing(self):
        host = run(headless=True, confirm_wait=0)
        with mock.patch.object(safety_mixin.subprocess, "Popen") as popen:
            out = host.run_powershell("Remove-Item C:\\temp\\x.txt")
        popen.assert_not_called()
        self.assertEqual(out, helpers.unconfirmed_command_text(NOBODY_TO_ASK, PATTERN))
        self.assertTrue(out.startswith("Not run. The command needs a person's approval "
                                       f"(confirm pattern: {PATTERN}), and {NOBODY_TO_ASK}. "
                                       "Nobody approved it and nobody refused it. "), out)
        self.assertIn("do not reword it to get it past the check", out)
        self.assertIn("write_file, edit_file", out)
        self.assertIn("say so in your final answer", out)
        self.assertNotIn("rejected by the user", out)
        self.assertEqual(host._confirm_refusal, "")         # spent: the next call starts clean

    def test_a_persons_no_keeps_its_wording(self):
        host = run()
        host._request_confirmation = lambda command, pattern="": False      # Deny pressed
        with mock.patch.object(safety_mixin.subprocess, "Popen") as popen:
            out = host.run_powershell("Remove-Item C:\\temp\\x.txt")
        popen.assert_not_called()
        self.assertEqual(out, "Command was rejected by the user.")

    def test_a_reason_left_by_an_earlier_call_is_not_this_calls(self):
        host = run()
        host._confirm_refusal = "stale"

        def deny(command, pattern=""):
            host._confirm_refusal = ""          # what _confirm does on entry
            return False
        host._request_confirmation = deny
        self.assertEqual(host.run_powershell("Remove-Item x"), "Command was rejected by the user.")

    def test_a_bypassed_pattern_is_still_run_without_asking(self):
        host = run(headless=True, confirm_wait=0)
        host._disabled_confirm_patterns = {PATTERN}
        self.assertEqual(host._check_command_safety("Remove-Item x"), ("skipped", PATTERN))

    def test_a_blocked_command_is_still_blocked_first(self):
        host = run(headless=True, confirm_wait=0)
        self.assertTrue(host.run_powershell("diskpart" if constants.IS_WINDOWS else "mkfs /dev/x")
                        .startswith("BLOCKED: "))

    def test_the_texts(self):
        self.assertEqual(helpers.unconfirmed_command_text("nobody answered", ""),
                         "Not run. The command needs a person's approval, and nobody answered. "
                         "Nobody approved it and nobody refused it. Do not send it again in this "
                         "run, and do not reword it to get it past the check. If one of your other "
                         "tools does the step without an approval (read_file, glob_files, "
                         "grep_files for reading and listing; write_file, edit_file for writing a "
                         "file), use that tool; otherwise leave the step out and say so in your "
                         "final answer.")
        self.assertEqual(helpers.unconfirmed_mail_note("nobody answered"),
                         "\n[This was not a person's decision: the action needs a person's "
                         "approval, and nobody answered. Nobody approved it and nobody refused it. "
                         "Do not try it again in this run; leave it undone and say so in your "
                         "final answer.]")


# ── The dialog ───────────────────────────────────────────────────────────

class _ConfirmHost(_DialogHost):
    """_confirm's host: the real dialog; _DialogHost places it transparent
    and is headless, so no transient() / grab on the invisible test root."""
    _confirm_dialog = None
    _unattended_launch = StateMixin._unattended_launch
    _result_file = None
    agent_instruction_name = "Balance Westpac"

    def __init__(self, root, confirm_wait):
        super().__init__(root)
        self._confirm_wait = confirm_wait
        self._confirm_unanswered = False
        self._disabled_confirm_patterns = set()


class _BrokenTimedHost(_ConfirmHost):
    def _place_window(self, win, kind, default_size, **_kwargs):
        raise RuntimeError("boom")


def _labels(dialog):
    return [w.cget("text") for w in _walk(dialog) if isinstance(w, tk.Label)]


def _button(dialog, text):
    return next(w for w in _walk(dialog) if isinstance(w, tk.Button) and w.cget("text") == text)


class DialogTests(unittest.TestCase):

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:  # headless box, no display
            self.skipTest(f"Tk unavailable: {exc}")
        self.root.geometry("240x240+0+0")
        self.root.attributes("-alpha", 0.0)

    def tearDown(self):
        # The dialogs' reference cycles are collected here, on the main
        # thread, before the root goes (tests/test_agent_request_display.py).
        self.host = None
        gc.collect()
        self.root.destroy()

    def ask(self, host, call, act=None, repeat=False):
        """call() on a worker thread while this thread runs the main loop, as
        stream_worker does. act(dialog) once the dialog is on screen — again
        and again while it stays, with repeat. Returns (result, seconds)."""
        self.host = host
        outcome = {}
        started = time.monotonic()
        worker = threading.Thread(target=lambda: outcome.setdefault("result", call()),
                                  daemon=True)
        seen = []

        def watch():
            dialog = getattr(host, "_confirm_dialog", None)
            if dialog is not None and dialog.winfo_ismapped() and (repeat or not seen):
                seen.append(dialog)
                if act is not None:
                    act(dialog)
            if worker.is_alive():
                self.root.after(20, watch)
            else:
                self.root.quit()

        self.root.after(0, worker.start)
        self.root.after(20, watch)
        watchdog = self.root.after(20000, self.root.quit)
        self.root.mainloop()
        self.root.after_cancel(watchdog)
        self.assertFalse(worker.is_alive(), "the worker is still parked on the dialog")
        return outcome["result"], time.monotonic() - started

    def test_nobody_answers_it_closes_itself_and_the_command_is_refused(self):
        host = _ConfirmHost(self.root, 0.4)
        shown = []
        allowed, took = self.ask(host, lambda: host._request_confirmation("Remove-Item x", PATTERN),
                                 lambda dialog: shown.append(dialog.title()))
        self.assertIs(allowed, False)
        self.assertEqual(len(shown), 1)                     # it was on screen
        self.assertGreaterEqual(took, 0.4)
        self.assertLess(took, 5)
        self.assertIsNone(host._confirm_dialog)
        self.assertIs(host._confirm_unanswered, True)
        self.assertEqual(host._confirm_refusal, "nobody answered the dialog within 0.4 seconds")
        self.assertEqual(warnings(host), [
            "⚠ Not confirmed — nobody answered the dialog within 0.4 seconds: "
            f"the command (pattern: {PATTERN}) was refused.\n"])

    def test_the_runs_next_confirmation_is_then_not_shown(self):
        host = _ConfirmHost(self.root, 0.3)
        self.ask(host, lambda: host._request_confirmation("Remove-Item x", PATTERN))
        warnings(host)
        shown = []
        allowed, took = self.ask(host, lambda: host._request_confirmation("Remove-Item y", PATTERN),
                                 shown.append)
        self.assertIs(allowed, False)
        self.assertEqual(shown, [])
        self.assertLess(took, 0.3)                          # no wait at all
        self.assertEqual(host._confirm_refusal, EARLIER)

    def test_run_command_reports_the_unanswered_dialog_to_the_model(self):
        host = _ConfirmHost(self.root, 0.3)
        with mock.patch.object(safety_mixin.subprocess, "Popen") as popen:
            out, _ = self.ask(host, lambda: host.run_powershell("Remove-Item C:\\temp\\x.txt"))
        popen.assert_not_called()
        self.assertEqual(out, helpers.unconfirmed_command_text(
            "nobody answered the dialog within 0.3 seconds", PATTERN))

    def test_allow_is_a_persons_answer(self):
        host = _ConfirmHost(self.root, 30)
        allowed, took = self.ask(host, lambda: host._request_confirmation("Remove-Item x", PATTERN),
                                 lambda dialog: _button(dialog, "Allow").invoke())
        self.assertIs(allowed, True)
        self.assertLess(took, 10)
        self.assertEqual(host._confirm_refusal, "")
        self.assertIs(host._confirm_unanswered, False)
        self.assertEqual(warnings(host), [])
        self.assertIsNone(host._confirm_dialog)

    def test_deny_escape_and_the_close_box_are_a_persons_no(self):
        ways = {"Deny": lambda d: _button(d, "Deny").invoke(),
                "Escape": lambda d: d.event_generate("<Escape>"),
                "[X]": lambda d: d.tk.call(d.protocol("WM_DELETE_WINDOW"))}
        for name, act in ways.items():
            with self.subTest(way=name):
                host = _ConfirmHost(self.root, 30)
                allowed, _ = self.ask(
                    host, lambda: host._request_confirmation("Remove-Item x", PATTERN), act)
                self.assertIs(allowed, False)
                self.assertEqual(host._confirm_refusal, "")     # a person refused: not "nobody"
                self.assertIs(host._confirm_unanswered, False)
                self.assertEqual(warnings(host), [])

    def test_the_dialog_says_who_asks_and_how_long_is_left(self):
        host = _ConfirmHost(self.root, 30)
        seen = {}

        def act(dialog):
            seen["title"] = dialog.title()
            seen["labels"] = _labels(dialog)
            seen["command"] = [w for w in _walk(dialog) if isinstance(w, tk.Text)][0].get("1.0", "end-1c")
            _button(dialog, "Deny").invoke()

        self.ask(host, lambda: host._request_confirmation("Remove-Item x -Recurse", PATTERN), act)
        self.assertTrue(seen["title"].endswith(" — Confirm Command"))
        self.assertEqual(seen["command"], "Remove-Item x -Recurse")
        self.assertEqual(seen["labels"][:3], [
            "The following command requires your approval:",
            f'Asked by the headless run of "Balance Westpac" (MyAgent process {os.getpid()}).',
            f"Triggered by:  {PATTERN}"])
        self.assertIn("Allow execution?", seen["labels"])
        self.assertEqual(seen["labels"][-1], "No answer: refused automatically in 0:30. "
                                             "A key or a click here starts the count again.")

    def test_the_two_added_lines_wrap_to_the_dialogs_width(self):
        # Its size is remembered per machine: on a 200 % display it is over a
        # thousand pixels wide, and a fixed 450 broke the lines in the middle.
        host = _ConfirmHost(self.root, 30)
        seen = {}

        def act(dialog):
            seen.setdefault("first", time.monotonic())
            wraps = {str(w.cget("text"))[:9]: int(str(w.cget("wraplength")))
                     for w in _walk(dialog) if isinstance(w, tk.Label)}
            if wraps["Asked by "] != 450 or time.monotonic() - seen["first"] > 2:
                seen["width"], seen["wraps"] = dialog.winfo_width(), wraps
                _button(dialog, "Deny").invoke()

        self.ask(host, lambda: host._request_confirmation("Remove-Item x", PATTERN), act,
                 repeat=True)
        self.assertGreater(seen["width"], 230)
        self.assertEqual(seen["wraps"]["Asked by "], seen["width"] - 30)
        self.assertEqual(seen["wraps"]["No answer"], seen["width"] - 30)
        self.assertEqual(seen["wraps"]["The follo"], 450)       # the heading is as it was

    def test_a_run_with_no_limit_gets_no_clock_and_is_waited_for(self):
        host = _ConfirmHost(self.root, math.inf)            # --confirm-wait forever
        seen = {}

        def act(dialog):
            seen.setdefault("first", time.monotonic())
            seen["labels"] = _labels(dialog)
            if time.monotonic() - seen["first"] > 0.6:      # still there: nothing took it away
                _button(dialog, "Allow").invoke()

        allowed, took = self.ask(host, lambda: host._request_confirmation("Remove-Item x", PATTERN),
                                 act, repeat=True)
        self.assertIs(allowed, True)
        self.assertGreater(took, 0.6)
        self.assertFalse(any("refused automatically" in text for text in seen["labels"]))
        self.assertTrue(any(text.startswith("Asked by the headless run") for text in seen["labels"]))

    def test_a_key_or_a_click_starts_the_count_again(self):
        for event in ("<Key-a>", "<Button-1>"):
            with self.subTest(event=event):
                host = _ConfirmHost(self.root, 0.8)
                poked = []

                def act(dialog, event=event, poked=poked):
                    poked.append(time.monotonic())
                    if len(poked) == 1:
                        # 0.4 s in, somebody touches the dialog: the 0.8 s start over.
                        dialog.after(400, lambda: dialog.winfo_exists()
                                     and dialog.event_generate(event))

                allowed, took = self.ask(
                    host, lambda: host._request_confirmation("Remove-Item x", PATTERN), act)
                self.assertIs(allowed, False)
                self.assertIs(host._confirm_unanswered, True)
                self.assertGreaterEqual(took, 1.15)         # 0.4 + 0.8, not 0.8
                warnings(host)

    def test_the_mail_confirmation_is_the_same_dialog_with_the_same_limit(self):
        host = _ConfirmHost(self.root, 0.4)
        seen = {}

        def act(dialog):
            seen["title"] = dialog.title()
            seen["labels"] = _labels(dialog)
            seen["body"] = [w for w in _walk(dialog) if isinstance(w, tk.Text)][0].get("1.0", "end-1c")

        allowed, _ = self.ask(host, lambda: host._confirm_mail_action(
            "gmail_send", "Confirm Gmail send", "Send email from account 'a' to: b@example.com",
            "Subject: Hello"), act)
        self.assertIs(allowed, False)
        self.assertEqual(seen["title"], "Confirm Gmail send")
        self.assertEqual(seen["labels"][0], "The following mail action requires your approval:")
        self.assertIn("Proceed?", seen["labels"])
        self.assertEqual(seen["body"], "Send email from account 'a' to: b@example.com\n\nSubject: Hello")
        self.assertEqual(warnings(host), [
            "⚠ Not confirmed — nobody answered the dialog within 0.4 seconds: "
            "gmail_send was refused.\n"])

    def test_a_timed_dialog_that_fails_to_build_denies_like_any_other(self):
        host = _BrokenTimedHost(self.root, 30)
        allowed, took = self.ask(host, lambda: host._request_confirmation("Remove-Item x", PATTERN))
        self.assertIs(allowed, False)
        self.assertLess(took, 10)
        self.assertIsNone(host._confirm_dialog)
        self.assertEqual(host._confirm_refusal, "")         # not "nobody answered": it never opened
        self.assertIs(host._confirm_unanswered, False)
        notes = warnings(host)
        self.assertEqual(len(notes), 1)
        self.assertIn("The confirmation dialog failed", notes[0])
        self.assertIn("boom", notes[0])
        self.assertIn("denied", notes[0])

    def test_the_clock_starts_only_once_the_dialog_is_on_screen(self):
        # A build that fails must leave no timer on a destroyed window.
        src = inspect.getsource(SafetyMixin._confirm)
        build = src[src.index("def build():"):src.index("failure = []")]
        self.assertLess(build.index("dlg.deiconify()"), build.rindex("tick()"))
        self.assertEqual(build.count("restart()\n"), 1)     # nothing starts it earlier


# ── Mail confirmations ───────────────────────────────────────────────────

class _MailApp:
    """What mail_common.confirm_action reads from an app."""

    def __init__(self, limit="absent", answer=True):
        self.root = None
        self.queue = queue.Queue()
        self._disabled_confirm_patterns = set()
        self.asked = []
        if limit != "absent":
            self._confirm_wait_limit = lambda: limit
            self._confirm_mail_action = self._timed
        self.answer = answer

    def _timed(self, tool_name, title, summary, detail):
        self.asked.append((tool_name, title, summary, detail))
        return self.answer


class MailConfirmTests(unittest.TestCase):

    def confirm(self, app, native=True):
        with mock.patch.object(mail_common.messagebox, "askyesno", return_value=native) as box:
            out = mail_common.confirm_action(app, "Gmail", "gmail_send", "Confirm Gmail send",
                                             "Send email", "Subject: Hello")
        return out, box

    def test_a_run_with_a_limit_is_asked_through_myagents_own_dialog(self):
        for limit in (300, 0, 0.5):
            with self.subTest(limit=limit):
                app = _MailApp(limit=limit, answer=False)
                out, box = self.confirm(app)
                self.assertIs(out, False)
                box.assert_not_called()                     # the native box cannot close itself
                self.assertEqual(app.asked, [("gmail_send", "Confirm Gmail send", "Send email",
                                              "Subject: Hello")])

    def test_its_allow_is_an_allow(self):
        app = _MailApp(limit=300, answer=True)
        self.assertIs(self.confirm(app, native=False)[0], True)

    def test_a_run_without_a_limit_keeps_the_platforms_box(self):
        app = _MailApp(limit=None)
        out, box = self.confirm(app, native=True)
        self.assertIs(out, True)
        box.assert_called_once()
        self.assertEqual(box.call_args.kwargs.get("default"), "no")
        self.assertEqual(app.asked, [])

    def test_an_app_that_has_no_such_policy_keeps_it_too(self):
        # SelfBot inherits the mail mixins and has none of SafetyMixin.
        app = _MailApp()
        out, box = self.confirm(app, native=False)
        self.assertIs(out, False)
        box.assert_called_once()

    def test_the_bypass_list_still_comes_first(self):
        app = _MailApp(limit=0, answer=False)
        app._disabled_confirm_patterns = {"gmail_send"}
        out, box = self.confirm(app)
        self.assertIs(out, True)
        box.assert_not_called()
        self.assertEqual(app.asked, [])

    def test_selfbot_is_not_given_the_policy(self):
        src = _read("SelfBot.py")
        self.assertNotIn("_confirm_wait_limit", src)
        self.assertNotIn("SafetyMixin)", src[src.index("class App("):src.index("def __init__(self, root):")])


class _Flag:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value


class _MailRun(StreamingMixin, GmailMixin, _Run):
    """The dispatch over a mail tool that confirms, as every one of them
    does: ask, and answer a False with "user denied: …"."""

    def do_gmail_probe(self, params):
        if not self._confirm_gmail_action("gmail_probe", "Confirm Gmail probe", "Probe", "Detail"):
            return "user denied: gmail_probe not sent"
        return "sent"

    def do_gmail_listing(self, params):
        return [{"type": "text", "text": "not a string"}]


def mail_run(**extra):
    return stub(_MailRun, _headless=True, _result_file=None, google_enabled=_Flag(True),
                _blocked_tools=set(), _mcp_tools_by_name={}, _disabled_confirm_patterns=set(),
                queue=queue.Queue(), root=None, **extra)


@unittest.skipUnless(constants._HAS_GOOGLE, "the Gmail tools are not installed")
class MailNoteTests(unittest.TestCase):

    def call(self, host, name="gmail_probe"):
        return host._execute_tool(_ToolBlock(name, "toolu_1", {}))

    def test_a_refusal_nobody_gave_is_said_as_one(self):
        host = mail_run(_confirm_wait=0)
        out = self.call(host)
        self.assertEqual(out, "user denied: gmail_probe not sent"
                              + helpers.unconfirmed_mail_note(NOBODY_TO_ASK))
        self.assertEqual(host._confirm_refusal, "")         # spent
        self.assertEqual(warnings(host), [
            f"⚠ Not confirmed — {NOBODY_TO_ASK}: gmail_probe was refused.\n"])

    def test_the_run_that_stopped_asking_says_so_too(self):
        host = mail_run(_confirm_wait=None, _confirm_unanswered=True)
        self.assertIn(EARLIER, self.call(host))

    def test_a_persons_no_is_left_as_it_is(self):
        host = mail_run(_confirm_wait=math.inf)             # no limit: the platform's box
        with mock.patch.object(mail_common.messagebox, "askyesno", return_value=False):
            self.assertEqual(self.call(host), "user denied: gmail_probe not sent")

    def test_a_persons_yes_goes_through(self):
        host = mail_run(_confirm_wait=math.inf)
        with mock.patch.object(mail_common.messagebox, "askyesno", return_value=True):
            self.assertEqual(self.call(host), "sent")

    def test_a_result_that_is_not_text_is_returned_as_it_is(self):
        host = mail_run(_confirm_wait=0, _confirm_refusal="left over")
        out = self.call(host, "gmail_listing")
        self.assertEqual(out, [{"type": "text", "text": "not a string"}])
        self.assertEqual(host._confirm_refusal, "")

    def test_nothing_is_added_where_nothing_was_refused(self):
        host = stub(StreamingMixin)                         # no attribute at all
        self.assertEqual(host._with_confirm_note(lambda params: "ok " + params["x"], {"x": "y"}),
                         "ok y")

    def test_a_tool_that_raised_does_not_hand_its_reason_to_the_next(self):
        host = mail_run(_confirm_wait=0)

        def refused_then_broke(params):
            host._confirm_gmail_action("gmail_probe", "Confirm", "S", "D")     # refused: reason set
            raise RuntimeError("boom")

        with self.assertRaises(RuntimeError):
            host._with_confirm_note(refused_then_broke, {})
        self.assertEqual(host._confirm_refusal, "")
        self.assertEqual(host._with_confirm_note(lambda params: "3 messages", {}), "3 messages")

    def test_all_three_mail_families_go_through_the_note(self):
        src = inspect.getsource(StreamingMixin._execute_tool)
        self.assertEqual(src.count("return self._with_confirm_note(method, block.input or {})"), 3)
        for family in ("Gmail", "Proton", "Outlook"):
            line = f'self._tool_info(f"{family}: {{block.name}}\\n")'
            after = src[src.index(line) + len(line):].lstrip()
            self.assertTrue(after.startswith("return self._with_confirm_note("), family)


# ── run_instruction ──────────────────────────────────────────────────────

class RunInstructionTests(_Case):

    def test_a_child_that_is_answered_for_is_never_asked_to_confirm(self):
        for params in ({"answers": []}, {"answers": ["yes"], "wait": True},
                       {"answers": "one", "headless": False}):
            with self.subTest(params=params):
                _, cmd, _ = self.launch(params)
                self.assertEqual(cmd[cmd.index("--confirm-wait") + 1], "0")
                self.assertEqual(cmd.count("--confirm-wait"), 1)
                self.assertEqual(cmd[cmd.index("--relay-dir") + 2], "--confirm-wait")

    def test_a_child_without_answers_keeps_its_own_default(self):
        for params in ({}, {"wait": True}, {"show_window": True}, {"headless": False}):
            with self.subTest(params=params):
                _, cmd, _ = self.launch(params)
                self.assertNotIn("--confirm-wait", cmd)

    def test_the_schema_says_so(self):
        tool = next(t for t in constants.META_TOOLS if t["name"] == "run_instruction")
        text = tool["input_schema"]["properties"]["answers"]["description"]
        self.assertIn("refused at once, with no dialog", text)
        self.assertIn("waits 5 minutes", text)              # UNATTENDED_CONFIRM_WAIT_S, in words
        self.assertEqual(SafetyMixin._confirm_wait_text(LIMIT), "5 minutes")
        self.assertIn("never waits on a dialog", tool["description"])

    def test_heartbeat_launches_as_it_did(self):
        # A Telegram-launched run is headless: the default limit is its own.
        self.assertNotIn("--confirm-wait", _read("Heartbeat.py"))


if __name__ == "__main__":
    unittest.main()
