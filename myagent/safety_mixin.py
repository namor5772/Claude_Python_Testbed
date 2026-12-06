import math
import os
import re
import signal
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox

from myagent.constants import (
    IS_WINDOWS, _SUBPROCESS_NOWND, COMMAND_BLOCKED, COMMAND_CONFIRM,
    UNATTENDED_CONFIRM_WAIT_S,
    GMAIL_CONFIRM_TOOLS, PROTON_CONFIRM_TOOLS, OUTLOOK_CONFIRM_TOOLS,
    MONO_FONT, CONVO_END_WORDS, CONVO_EXIT_WORD, convo_end_word,
    _HAS_GOOGLE, _HAS_PROTONMAIL, _HAS_OUTLOOK,
)
from myagent.handsfree import HEARD_MARK
from myagent.helpers import (extract_text_from_html, input_wait_timer,
                             unconfirmed_command_text)
from myagent.keyboard import bind_mnemonics, link_embedded_checkbuttons
from myagent.pane_notes import PaneNotesMixin
from myagent import relay
from myagent.speech import AGENT_REQUEST_ANNOUNCEMENT, reminder_text, speak
from myagent.speech import CONVERSATION_FAREWELL, speaking_seconds

# How often an open Agent Request dialog looks for a reply relayed from the
# phone (a run the Telegram listener launched — see myagent/relay.py).
RELAY_POLL_MS = 500

# How long an Agent Request dialog opened on Mike waits between its spoken
# reminders ("Please Respond", then "Please Respond Now") while nobody has
# answered — see _remind_request (2026-10-31, the user's request; 60 s
# since 2026-11-01, the user's request again — 15 s until then).
REQUEST_REMINDER_MS = 60_000

from ddgs import DDGS
import httpx

# The colour of a dialog line that is information, not a question.
CONFIRM_MUTED_FG = "#555555"

# Prepended (on its own line) to every run_command on Windows: PowerShell 5.1
# writes redirected output in the console's OEM code page unless told
# otherwise. UTF8Encoding($false) = no BOM; the try keeps a host without a
# console on its default instead of failing the user's command.
_PS_UTF8_OUTPUT = ("try { [Console]::OutputEncoding = "
                   "New-Object System.Text.UTF8Encoding $false } catch {}")


class SafetyMixin(PaneNotesMixin):

    # ── Agent Start / Stop ──────────────────────────────────────────────

    def _start_agent(self):
        if self.streaming:
            return
        if not self.agent_instruction.strip():
            messagebox.showwarning("No instruction", "Set an Agent Instruction before starting.")
            return

        # The conversation on screen is about to be cleared and the box given
        # a new name: whatever of it its chat files do not hold yet is written
        # first, under the name still in the box (chat_mixin, 2026-12-06).
        self._save_chat_before_reset()

        # The run's chat name (chat_mixin._name_run_chat): the "Save Chat as"
        # text, or a fresh "<Instruction>_<timestamp>" when the box is empty
        # or still holds the previous run's auto name — every run leaves a
        # transcript, and the cost log's CHAT field names it.
        self._name_run_chat()

        # Reset for a new run
        self.messages = []
        # The file tools' read-before-write gate belongs to the conversation:
        # a new run's model must read a file itself before it may overwrite
        # or edit it (the gate outlived the run in a GUI session).
        self._file_read_paths = set()
        self.stop_requested = False
        # A new run asks again: the last one's unanswered confirmation says
        # nothing about who is here now (_confirm, below).
        self._confirm_unanswered = False
        self.chat_display.config(state="normal")
        self.chat_display.delete("1.0", tk.END)
        self.chat_display.config(state="disabled")

        user_text = self.agent_instruction.strip()

        # Build content with the instruction's images (keep originals for re-runs)
        images = list(self.pending_images)
        if images:
            content = []
            for image_data, media_type, _filename in images:
                content.append({
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": media_type,
                        "data": image_data,
                    },
                })
            content.append({"type": "text", "text": user_text})
            filenames = [img[2] for img in images]
            self.append_message("user", user_text, filenames=filenames)
        else:
            content = user_text
            self.append_message("user", user_text)

        self.messages.append({"role": "user", "content": content})
        self.streaming = True
        self._start_button.config(state="disabled")
        self._stop_button.config(state="normal")
        self.instruction_button.config(state="disabled")

        thread = threading.Thread(
            target=self.stream_worker, args=(self.messages,), daemon=True
        )
        thread.start()

    def _stop_agent(self):
        self.stop_requested = True
        # Unpressable until the next run enables it again (it never looks
        # disabled — see the STOP button's creation in ui_mixin).
        self._stop_button.config(state="disabled")

    def append_message(self, role, content, filenames=None):
        self.chat_display.config(state="normal")
        if role == "user":
            self.chat_display.insert(tk.END, "Instruction:\n", "user_label")
            if filenames:
                for name in filenames:
                    self.chat_display.insert(tk.END, f"[Image: {name}] ", "image_info")
            self.chat_display.insert(tk.END, content + "\n\n", "user")
        self.chat_display.see(tk.END)
        self.chat_display.config(state="disabled")

    # ── Core Tools ──────────────────────────────────────────────────────

    def search_web(self, query):
        try:
            results = DDGS().text(query, max_results=5)
            if not results:
                return "No results found."
            return "\n".join(f"Title: {r['title']}\nURL: {r['href']}\nSnippet: {r['body']}\n"
                             for r in results)
        except Exception as e:
            return f"Search error: {e}"

    def fetch_url(self, url):
        try:
            response = httpx.get(url, follow_redirects=True, timeout=15)
            response.raise_for_status()
            content_type = response.headers.get("content-type", "")
            if "html" in content_type:
                text = extract_text_from_html(response.text)
            else:
                text = response.text
            if len(text) > 20000:
                text = text[:20000] + "\n\n[Content truncated...]"
            return text
        except Exception as e:
            return f"Error fetching URL: {e}"

    def _open_ps_safety_dialog(self):
        parent = self.instruction_editor_window if (
            self.instruction_editor_window and self.instruction_editor_window.winfo_exists()
        ) else self.root
        dlg = tk.Toplevel(parent)
        self._ps_safety_dialog = dlg
        dlg.withdraw()  # Hide until geometry is set to prevent flicker/repositioning
        dlg.title("Safety — Confirm Patterns")
        if IS_WINDOWS:
            dlg.transient(parent)
        dlg.resizable(True, True)

        tk.Label(
            dlg, text="Checked items require confirmation before execution.\n"
                       "Uncheck to bypass the confirmation dialog. Command\n"
                       "patterns are matched by regex; mail entries (Gmail / IMAP /\n"
                       "Outlook) match the tool name.",
            font=("Arial", 9), justify="left",
        ).pack(padx=15, pady=(12, 6), anchor="w")

        # Use a Text widget with embedded checkbuttons for reliable scrolling
        text_frame = tk.Frame(dlg)
        text_frame.pack(fill=tk.BOTH, expand=True, padx=15, pady=(0, 5))
        scrollbar = tk.Scrollbar(text_frame, orient="vertical")
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        text_widget = tk.Text(
            text_frame, wrap="none", cursor="arrow",
            yscrollcommand=scrollbar.set, highlightthickness=0,
            borderwidth=1, relief="sunken",
        )
        scrollbar.config(command=text_widget.yview)
        text_widget.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        cbs = []  # every embedded checkbutton, in display order (keyboard traversal)

        def add_checkbox(pattern, label=None):
            """One embedded checkbox: ticked = confirm required. Its command
            binds the STORED pattern, whatever `label` shows (the IMAP tools
            display as IMAP_* while their proton_* names are what the bypass
            list holds)."""
            var = tk.BooleanVar(value=pattern not in self._disabled_confirm_patterns)
            cb = tk.Checkbutton(
                text_widget, text=pattern if label is None else label, variable=var,
                font=(MONO_FONT, 9), anchor="w", bg="white", activebackground="white",
                command=lambda p=pattern, v=var: self._toggle_confirm_pattern(p, v),
            )
            text_widget.window_create("end", window=cb, stretch=True)
            text_widget.insert("end", "\n")
            cbs.append(cb)

        # Section 1: shell command patterns (regex-based, matched in _check_command_safety)
        shell_label ="── PowerShell command patterns ──" if IS_WINDOWS else "── Shell command patterns ──"
        text_widget.insert("end", shell_label + "\n")
        for pattern in COMMAND_CONFIRM:
            add_checkbox(pattern)

        # Section 2: Gmail destructive tools (tool-name match, checked in _confirm_gmail_action).
        # Only shown when google support is available — keeps the dialog clean
        # for users who don't have google-api-python-client installed.
        if _HAS_GOOGLE:
            text_widget.insert("end", "\n── Gmail destructive tools ──\n")
            for tool_name in GMAIL_CONFIRM_TOOLS:
                add_checkbox(tool_name)

        # Section 3: IMAP mail destructive tools (Proton Bridge, WebCentral,
        # any IMAP/SMTP account) — same checkbox pattern, checked in
        # _confirm_proton_action. The tools are still named proton_* for
        # backward compatibility with existing instructions, but they route
        # through whichever account the agent picks from accounts.json.
        # DISPLAY LABEL vs STORED PATTERN: the checkbox shows "IMAP_send"
        # (etc.) for user-facing accuracy — the integration is no longer
        # Proton-specific. But the lambda binds p=tool_name with the
        # original "proton_send" string, so _disabled_confirm_patterns
        # still stores and checks against the actual tool name. The split
        # between display text and stored value is cosmetic-only and does
        # not affect the bypass-detection code path in _confirm_proton_action.
        if _HAS_PROTONMAIL:
            text_widget.insert("end", "\n── IMAP mail destructive tools ──\n")
            for tool_name in PROTON_CONFIRM_TOOLS:
                add_checkbox(tool_name, tool_name.replace("proton_", "IMAP_", 1))

        # Section 4: Outlook / Microsoft 365 destructive tools (Microsoft Graph)
        # — same checkbox + per-instruction bypass pattern, checked in
        # _confirm_outlook_action. Only shown when msal is installed.
        if _HAS_OUTLOOK:
            text_widget.insert("end", "\n── Outlook destructive tools ──\n")
            for tool_name in OUTLOOK_CONFIRM_TOOLS:
                add_checkbox(tool_name)

        text_widget.configure(state="disabled")

        def _on_close():
            self._remember_geometry("ps_safety", dlg)
            self._ps_safety_dialog = None
            self._save_last_state()
            dlg.destroy()

        dlg.protocol("WM_DELETE_WINDOW", _on_close)
        # Keyboard operation: Tab / Shift+Tab / Down / Up walk the checkboxes
        # (scrolling each into view — Tk's own traversal skips a widget that
        # is scrolled out of sight), Space toggles, Escape closes (nothing
        # here is a draft: every toggle is saved as it happens).
        link_embedded_checkbuttons(text_widget, cbs)
        dlg.bind("<Escape>", lambda e: _on_close())

        # Set geometry AFTER layout but BEFORE showing to prevent WM repositioning
        dlg.update_idletasks()
        geo = self._place_window(dlg, "ps_safety", (560, 1100), parent=parent)
        # Apply geometry twice: before and after deiconify, because the embedded
        # checkbuttons in the Text widget request a large natural size that
        # overrides the width/height on map. The delayed re-apply wins.
        # Use after(100ms) instead of after_idle — on macOS the WM repositions
        # transient windows asynchronously after deiconify, so after_idle fires
        # too early and gets overridden.
        dlg.deiconify()
        dlg.after(100, lambda: self._set_geometry(dlg, geo) if dlg.winfo_exists() else None)
        if cbs:
            cbs[0].focus_set()  # initial focus: the first checkbox

    def _toggle_confirm_pattern(self, pattern, var):
        if var.get():
            self._disabled_confirm_patterns.discard(pattern)
        else:
            self._disabled_confirm_patterns.add(pattern)
        self._update_ps_safety_button()
        self._save_last_state()

    def _check_command_safety(self, command):
        for pattern in COMMAND_BLOCKED:
            if re.search(pattern, command, re.IGNORECASE):
                return "blocked", f"BLOCKED: Command matches dangerous pattern ({pattern})"
        # Every confirm pattern is checked, not only the first that matches:
        # unticking a pattern in the Safety dialog bypasses THAT pattern, never
        # a still-ticked one the same command also matches ("Remove-Item x
        # -Recurse" with Remove-Item unticked still confirms on -Recurse).
        # Skipped only when every matching pattern is unticked.
        bypassed = None
        for pattern in COMMAND_CONFIRM:
            if re.search(pattern, command, re.IGNORECASE):
                if pattern not in self._disabled_confirm_patterns:
                    return "confirm", pattern
                if bypassed is None:
                    bypassed = pattern
        if bypassed is not None:
            return "skipped", bypassed
        return "safe", ""

    # ── Confirmations: a command, a mail action ────────────────────────
    # A confirmation waits for a person. A run started at its window has one.
    # A run started unattended (--headless, --result-file) may have nobody,
    # and until 2026-12-03 its dialog waited for good: on a screen where
    # nothing else of the run showed, saying nothing of which run asked,
    # with the run — and whatever waited for the run, a parent's
    # run_instruction — parked behind it. Since then such a wait has a limit
    # (_confirm_wait_limit): the dialog names the run and counts down, and
    # when the time is up it closes itself and the action is REFUSED, never
    # approved, the model told that no person decided (run_powershell; the
    # mail tools through streaming_mixin's _with_confirm_note). One
    # unanswered confirmation is taken as nobody being there: the run's later
    # ones are refused without a dialog, so a run stalls once, not once per
    # command. And --confirm-wait 0 — what run_instruction passes for a
    # child it was given `answers` for — shows no dialog at all.

    def _confirm_wait_limit(self):
        """How long a confirmation of this run waits for a person: None = as
        long as it takes, else seconds (0 = it is not shown at all).
        --confirm-wait decides when it was given (`forever` = None); without
        it a run started unattended (state_mixin's _unattended_launch) waits
        UNATTENDED_CONFIRM_WAIT_S and any other run has no limit, as ever."""
        given = getattr(self, "_confirm_wait", None)
        if given is not None:
            return None if given == math.inf else max(0, given)
        unattended = getattr(self, "_unattended_launch", None)
        if callable(unattended) and unattended():
            return UNATTENDED_CONFIRM_WAIT_S
        return None

    def _confirm_unasked_reason(self, limit):
        """Why a confirmation is refused before any dialog — the run cannot
        ask, or one of its confirmations has already gone unanswered — or ''
        when it is to be asked."""
        if limit is None:
            return ""
        if limit <= 0:
            return "this run was started with nobody to ask (--confirm-wait 0)"
        if getattr(self, "_confirm_unanswered", False):
            return ("an earlier confirmation of this run went unanswered, so this "
                    "one was not shown")
        return ""

    def _confirm_asker(self):
        """Which run is asking, for a dialog that stands alone on the screen:
        a headless run has no main window for its dialog to belong to. '' for
        a run at its window."""
        if not getattr(self, "_headless", False):
            return ""
        name = " ".join(str(getattr(self, "agent_instruction_name", "") or "").split())
        run = f'the headless run of "{name}"' if name else "a headless run"
        return f"Asked by {run} (MyAgent process {os.getpid()})."

    @staticmethod
    def _confirm_wait_text(seconds):
        """A limit in words, for the pane and the model: "5 minutes"."""
        if seconds >= 120 and seconds % 60 == 0:
            return f"{int(seconds // 60)} minutes"
        return f"{seconds:g} second{'' if seconds == 1 else 's'}"

    def _confirm_refused(self, reason, subject):
        """A confirmation no person answered: its reason left for the caller
        (`_confirm_refusal`), a line in the pane — which is the transcript —
        and False."""
        self._confirm_refusal = reason
        self._warn(f"⚠ Not confirmed — {reason}: {subject} was refused.\n")
        return False

    def _request_confirmation(self, command, matched_pattern=""):
        """Whether `command` may run: True only when a person pressed Allow.
        The Confirm Command dialog, with the pattern that asked for it."""
        return self._confirm(
            ("PowerShell" if IS_WINDOWS else "Shell") + " — Confirm Command",
            "The following command requires your approval:", command, "Allow execution?",
            (f"the command (pattern: {matched_pattern})" if matched_pattern else "the command"),
            trigger=f"Triggered by:  {matched_pattern}" if matched_pattern else "")

    def _confirm_mail_action(self, tool_name, title, summary, detail):
        """A mail tool's confirmation in a run whose confirmations have a
        time limit (mail_common.confirm_action sends it here; a run with no
        limit keeps the platform's own Yes / No box, which cannot close
        itself): the same dialog as a command's, the same limit, the same
        refusal when nobody answers."""
        return self._confirm(title, "The following mail action requires your approval:",
                             f"{summary}\n\n{detail}", "Proceed?", tool_name)

    def _confirm(self, title, heading, body, question, subject, trigger=""):
        """The confirmation dialog and the wait for its answer: True only
        when a person pressed Allow; Deny, Escape, the [X], a dialog that
        could not be built and a limit that ran out are all False. A False no
        person gave leaves its reason in `_confirm_refusal` ('' otherwise)
        and a ⚠ line in the pane, in which `subject` names the action.

        With a limit (see above) the dialog says which run asks, when that
        run is headless, and shows the time left; a key or a click in it
        starts the count again — somebody is reading — so it is only ever
        taken away from a screen nobody is at."""
        self._confirm_refusal = ""
        limit = self._confirm_wait_limit()
        reason = self._confirm_unasked_reason(limit)
        if reason:
            return self._confirm_refused(reason, subject)
        event = threading.Event()
        result_holder = [False]
        unanswered = []

        def build():
            dlg = tk.Toplevel(self.root)
            self._confirm_dialog = dlg
            dlg.withdraw()  # Hide until geometry is set
            dlg.title(title)
            if not self._headless:
                if IS_WINDOWS:
                    dlg.transient(self.root)
                dlg.grab_set()
            else:
                dlg.lift()
                dlg.focus_force()
            dlg.resizable(True, True)

            row = 0
            dlg.grid_columnconfigure(0, weight=1)

            tk.Label(
                dlg, text=heading,
                font=("Arial", 10), wraplength=450, justify="left",
            ).grid(row=row, column=0, sticky="w", padx=15, pady=(15, 5))
            row += 1

            # The two lines a limit adds wrap to the dialog's width, whatever
            # it is (`fit`, below): its size is remembered per machine, and
            # on a 200 % display a fixed 450 px broke them in the middle.
            fitted = []
            asker = self._confirm_asker()
            if asker:
                asker_label = tk.Label(
                    dlg, text=asker, font=("Arial", 9), fg=CONFIRM_MUTED_FG,
                    wraplength=450, justify="left",
                )
                asker_label.grid(row=row, column=0, sticky="w", padx=15, pady=(0, 5))
                fitted.append(asker_label)
                row += 1

            if trigger:
                tk.Label(
                    dlg, text=trigger,
                    font=(MONO_FONT, 9), fg="#cc3300", wraplength=450, justify="left",
                ).grid(row=row, column=0, sticky="w", padx=15, pady=(0, 5))
                row += 1

            dlg.grid_rowconfigure(row, weight=1)
            text_frame = tk.Frame(dlg)
            text_frame.grid(row=row, column=0, sticky="nsew", padx=15, pady=5)
            text_frame.grid_rowconfigure(0, weight=1)
            text_frame.grid_columnconfigure(0, weight=1)
            row += 1

            cmd_text = tk.Text(
                text_frame, wrap=tk.WORD, font=(MONO_FONT, 10),
                relief="sunken", bd=1, height=10,
                takefocus=1, highlightthickness=1,  # a Tab stop though read-only
            )
            cmd_text.grid(row=0, column=0, sticky="nsew")
            cmd_sb = tk.Scrollbar(text_frame, command=cmd_text.yview)
            cmd_sb.grid(row=0, column=1, sticky="ns")
            cmd_text.config(yscrollcommand=cmd_sb.set)
            cmd_text.insert("1.0", body)
            cmd_text.config(state="disabled")

            tk.Label(
                dlg, text=question, font=("Arial", 10),
            ).grid(row=row, column=0, pady=(5, 5))
            row += 1

            btn_frame = tk.Frame(dlg)
            btn_frame.grid(row=row, column=0, pady=(0, 15 if limit is None else 6))
            row += 1

            # The limit's clock: a Tk timer on the dialog, like the Agent
            # Request's relay poller — nothing blocks, and the worker is
            # released by the same event a button sets.
            deadline = [0.0]
            tick_id = [None]

            def _capture_geo():
                if tick_id[0] is not None:
                    dlg.after_cancel(tick_id[0])
                    tick_id[0] = None
                self._remember_geometry("confirm", dlg)
                self._confirm_dialog = None

            def on_yes():
                result_holder[0] = True
                _capture_geo()
                event.set()
                dlg.destroy()

            def on_no():
                result_holder[0] = False
                _capture_geo()
                event.set()
                dlg.destroy()

            def on_timeout():
                unanswered.append(True)     # nobody's answer: not a Deny
                on_no()

            deny_btn = tk.Button(btn_frame, text="Deny", command=on_no, width=10)
            deny_btn.pack(side=tk.LEFT, padx=10)
            allow_btn = tk.Button(btn_frame, text="Allow", command=on_yes, width=10)
            allow_btn.pack(side=tk.LEFT, padx=10)

            if limit is not None:
                countdown = tk.Label(dlg, font=("Arial", 9), fg=CONFIRM_MUTED_FG,
                                     wraplength=470, justify="center")
                countdown.grid(row=row, column=0, padx=15, pady=(0, 12))
                fitted.append(countdown)
                row += 1

                def show(left):
                    whole = math.ceil(left)
                    countdown.config(
                        text=f"No answer: refused automatically in {whole // 60}:{whole % 60:02d}. "
                             "A key or a click here starts the count again.")

                def restart(_event=None):
                    deadline[0] = time.monotonic() + limit

                def tick():
                    tick_id[0] = None
                    if not dlg.winfo_exists():
                        return
                    left = deadline[0] - time.monotonic()
                    if left <= 0:
                        on_timeout()
                        return
                    show(left)
                    tick_id[0] = dlg.after(max(20, min(1000, int(left * 1000))), tick)

                # The toplevel is in every child's bindtags: one binding here
                # sees a key or a click anywhere in the dialog. (Allow and
                # Deny end the wait themselves.)
                dlg.bind("<Key>", restart, add="+")
                dlg.bind("<Button>", restart, add="+")
                show(limit)     # its lines are part of the size worked out below

            def fit(configured):
                # The dialog's own size changes only: its children's reach
                # this binding too (the toplevel is in their bindtags).
                if configured.widget is dlg:
                    for label in fitted:
                        label.config(wraplength=max(200, configured.width - 30))

            if fitted:
                dlg.bind("<Configure>", fit, add="+")

            dlg.protocol("WM_DELETE_WINDOW", on_no)
            # Keyboard operation: Deny has the initial focus, so a reflexive
            # Enter is the safe answer; Alt+D / Alt+A press the buttons and
            # Escape denies, like a message box.
            bind_mnemonics(dlg, {"d": deny_btn, "a": allow_btn})
            dlg.bind("<Escape>", lambda e: on_no())

            # Restore geometry AFTER all content is laid out to prevent layout shifts
            dlg.update_idletasks()
            self._place_window(dlg, "confirm", (max(dlg.winfo_reqwidth(), 500),
                                                min(dlg.winfo_reqheight(),
                                                    400 if limit is None else 480)))
            dlg.deiconify()  # Show with correct geometry
            deny_btn.focus_set()
            # The clock starts last, with the dialog on screen: a build that
            # failed above leaves no timer behind on a destroyed window.
            if limit is not None:
                restart()
                tick()

        failure = []

        def ask():
            # A dialog that fails to build must not park the worker on
            # event.wait() for good (it has no timeout), nor leave its grab on
            # a window nobody can see: the command is denied instead.
            try:
                build()
            except Exception as exc:
                # Its TEXT only: the exception's traceback holds the builder's
                # frame and so its Tk widgets and variables, which must be
                # freed here on the Tk thread — the worker freeing them later
                # raises "main thread is not in main loop" and can abort the
                # process (Tcl_AsyncDelete).
                failure.append(repr(exc))
                self._abandon_dialog("_confirm_dialog")
                event.set()

        self.root.after(0, ask)
        # Time parked on the user's Allow/Deny doesn't count as run time
        # (cost log TIME(sec)) — see helpers.input_wait_timer.
        with input_wait_timer(self):
            event.wait()
        if failure:
            self._warn(
                f"⚠ The confirmation dialog failed "
                f"({failure[0]}) — {subject} was denied.\n")
            return False
        if unanswered:
            # Nobody is there: this run's later confirmations do not wait.
            self._confirm_unanswered = True
            return self._confirm_refused(
                f"nobody answered the dialog within {self._confirm_wait_text(limit)}", subject)
        return result_holder[0]

    def _abandon_dialog(self, attr):
        """Destroy a half-built dialog held on self.<attr> — its grab goes
        with it — and clear the reference: the recovery path when building
        the dialog raised."""
        dlg = getattr(self, attr, None)
        setattr(self, attr, None)
        if dlg is not None:
            try:
                dlg.destroy()
            except tk.TclError:
                pass

    # ── Agent Request relay (2026-10-26) ──────────────────────────────
    # A run Heartbeat's Telegram listener launched carries --relay-dir, and
    # every Agent Request of such a run is also posted to the phone: the
    # dialog writes the request to that folder, the listener's watcher sends
    # the text to the chat, the chat's next message comes back as reply.json,
    # and the dialog's poller drops it in the reply box and sends it through
    # on_inject — the one door every reply takes (Enter, Mike's Auto-send).
    # The dialog stays answerable at the PC; the first answer wins, and the
    # other side is told (answered.json withdraws the question in the chat).
    # All of it is best-effort: a relay folder that cannot be written never
    # stops a dialog from opening.

    def _relay_request(self, message):
        """Post the dialog's text to the run's relay folder; its sequence
        number, or None for a run with no relay (or a folder that failed)."""
        relay_dir = getattr(self, "_relay_dir", None)
        if not relay_dir:
            return None
        self._relay_seq = getattr(self, "_relay_seq", 0) + 1
        try:
            relay.write_request(relay_dir, self._relay_seq, message)
        except OSError as e:
            self._warn(f"⚠ Agent Request not relayed to the phone ({e})\n")
            return None
        return self._relay_seq

    def _relay_reply(self, seq):
        """The phone's reply to request ``seq`` once it has landed, else None."""
        try:
            return relay.read_reply(self._relay_dir, seq)
        except OSError:
            return None

    def _relay_settle(self, seq, from_relay):
        """The request is over: clear it, and — answered at the PC — leave the
        marker that lets the listener withdraw the question in the chat."""
        try:
            relay.clear(self._relay_dir)
            if not from_relay:
                relay.mark_answered(self._relay_dir, seq)
        except OSError:
            pass

    def do_user_prompt(self, message, convo=False, preface=""):
        """Pause the agent and ask the user for input via a modal dialog.

        Returns the reply text; any images the user attached are stashed on
        self._prompt_attached_images for the caller to pop via
        _take_prompt_images() (same thread — the streaming worker blocks on
        the dialog and reads the result synchronously). A run with a relay
        folder (--relay-dir) also takes the reply from the phone — see
        _relay_request above.

        ``preface`` (2026-10-28, the user's request) is the model's text that
        came just before the question — Convo mode's whole reply, or what the
        `user_prompt` tool's turn said before the call — shown ABOVE the
        message in the dialog's box and sent to the phone with it, so a run
        can be followed from the chat or in headless mode, where the output
        pane that already holds that text is not in view. The pane's own
        Agent Request line keeps the message alone: the reply is there
        already, as the Agent: paragraph above it."""
        # The model's tool input: a sloppy (local) model can send null or a
        # non-string, and Text.insert(None) raises inside the dialog builder.
        message = "" if message is None else str(message)
        preface = "" if preface is None else str(preface).strip()
        shown = f"{preface}\n\n{message}" if preface else message
        event = threading.Event()
        # [reply_text, [(b64, media_type, filename)], the upgrade target or None]
        result_holder = ["", [], None]
        # The words a Hands-free dialog heard and sent ("" for a reply that
        # was typed, dictated with Mike or relayed) — see the echo below.
        heard_holder = [""]

        # Show the request in the chat display too (the echo's twin, below):
        # the dialog is gone once answered, and the output pane — which is
        # also the saved .txt transcript — otherwise records the reply but
        # never the question. Emitted here so both callers are covered: the
        # user_prompt tool (the model's text) and Convo mode (the stock text).
        self.queue.put({"type": "user_prompt_request", "content": message})

        def build():
            dlg = tk.Toplevel(self.root)
            self._prompt_dialog = dlg
            dlg.withdraw()  # Hide until geometry is set
            dlg.title("Agent Request")
            if not self._headless:
                if IS_WINDOWS:
                    dlg.transient(self.root)
                dlg.grab_set()
            else:
                dlg.lift()
                dlg.focus_force()
            dlg.resizable(True, True)

            dlg.grid_rowconfigure(1, weight=1)
            dlg.grid_columnconfigure(0, weight=1)

            tk.Label(
                dlg, text="The agent is requesting your input:",
                font=("Arial", 10), anchor="w",
            ).grid(row=0, column=0, sticky="w", padx=15, pady=(15, 5))

            msg_frame = tk.Frame(dlg)
            msg_frame.grid(row=1, column=0, sticky="nsew", padx=15, pady=5)
            msg_frame.grid_rowconfigure(0, weight=1)
            msg_frame.grid_columnconfigure(0, weight=1)

            msg_text = tk.Text(
                msg_frame, wrap=tk.WORD, font=(MONO_FONT, 10),
                relief="sunken", bd=1, height=14 if preface else 6,  # room for the reply
                takefocus=1, highlightthickness=1,  # a Tab stop though read-only
            )
            msg_text.grid(row=0, column=0, sticky="nsew")
            msg_sb = tk.Scrollbar(msg_frame, command=msg_text.yview)
            msg_sb.grid(row=0, column=1, sticky="ns")
            msg_text.config(yscrollcommand=msg_sb.set)
            msg_text.insert("1.0", shown)
            msg_text.config(state="disabled")

            tk.Label(
                dlg, text="Your response (Ctrl+Enter for newline; Ctrl+V pastes a clipboard image as an attachment):",
                font=("Arial", 10), anchor="w",
            ).grid(row=2, column=0, sticky="w", padx=15, pady=(10, 2))

            resp_frame = tk.Frame(dlg)
            resp_frame.grid(row=3, column=0, sticky="nsew", padx=15, pady=5)
            resp_frame.grid_rowconfigure(0, weight=1)
            resp_frame.grid_columnconfigure(0, weight=1)

            resp_text = tk.Text(
                resp_frame, wrap=tk.WORD, font=(MONO_FONT, 10),
                relief="sunken", bd=1, height=7,
            )
            resp_text.grid(row=0, column=0, sticky="nsew")
            resp_sb = tk.Scrollbar(resp_frame, command=resp_text.yview)
            resp_sb.grid(row=0, column=1, sticky="ns")
            resp_text.config(yscrollcommand=resp_sb.set)

            # Voice row (voice_mixin): Mike toggles a recording whose
            # transcript lands in the reply box; the Auto-send box right of
            # it — the applied instruction's setting — has that transcript
            # sent at once, through on_inject: defined BELOW, which is why it
            # is handed over as a lambda, looked up when a transcript lands
            # and never at this line. (The settings are the main window's
            # Voice Setup button.) Built before the image row so Tab order
            # follows the visual order. The Auto-send and Announce boxes are
            # the Instruction Editor's since 2026-11-03 (the user's request:
            # their own row under the tool toggles) — the dialog reads the
            # applied instruction's two variables and shows no box (the row
            # is Mike and the status line; `auto_send_box=False`).
            voice_row, mike_btn, _auto_send_btn, dictation = self._voice_build_row(
                dlg, resp_text, self.dictation_auto_send, lambda: on_inject(),
                auto_send_box=False)
            voice_row.grid(row=4, column=0, sticky="ew", padx=15, pady=(5, 0))
            # Hands-free (2026-11-29, the instruction's setting): an ear on
            # the same row's microphone and status line, which listens for as
            # long as the dialog waits — what is said, once the speaker
            # pauses, lands in the reply box and is sent through on_inject,
            # noted as spoken on its way (heard_holder). Built here, started
            # below once the dialog is on screen.
            ear = None
            if self._hands_free_here():
                try:
                    ear = self._voice_build_ear(
                        dlg, resp_text, mike_btn, dictation, lambda: on_inject(),
                        heard=lambda words: heard_holder.__setitem__(0, words))
                except Exception as exc:
                    # Listening is an extra: a dialog that cannot listen must
                    # still open, with its reply box and Mike as they are.
                    self._warn(f"⚠ Hands-free could not be set up ({exc}): type the "
                               "reply, or use Mike.\n")

            # Upgrade row (model_upgrade_mixin): ticked, the run moves to the
            # instruction's upgrade model — Model Setup on the main window —
            # from this reply to the end of the run. The box is disabled,
            # with a label saying why, when there is nothing to move to or
            # the run has already moved. Read when the reply is sent; the
            # switch itself happens on the worker below, after the wait, to
            # the very target the box's label named.
            upgrade_row, upgrade_btn, upgrade_var, upgrade_target = self._upgrade_build_row(dlg)
            upgrade_row.grid(row=5, column=0, sticky="ew", padx=15, pady=(2, 0))

            # Image attachment row — mirrors the instruction editor's
            # Attach/Remove pattern so a reply can carry images back to the
            # model (they ride the tool_result / user message as standard
            # image blocks, same as screenshots).
            attached_images = []  # (b64_data, media_type, filename)

            img_frame = tk.Frame(dlg)
            img_frame.grid(row=6, column=0, sticky="ew", padx=15, pady=(5, 10))
            img_frame.grid_columnconfigure(2, weight=1)

            def _refresh_prompt_images():
                img_listbox.delete(0, tk.END)
                for _data, _mt, filename in attached_images:
                    img_listbox.insert(tk.END, filename)

            def on_attach_images():
                attached_images.extend(self._pick_image_files(parent=dlg))
                _refresh_prompt_images()

            def on_remove_images():
                for idx in reversed(list(img_listbox.curselection())):
                    del attached_images[idx]
                _refresh_prompt_images()

            attach_btn = tk.Button(
                img_frame, text="Attach Images", command=on_attach_images, width=15,
            )
            attach_btn.grid(row=0, column=0, padx=(0, 5), sticky="nw")
            remove_btn = tk.Button(
                img_frame, text="Remove Selected", command=on_remove_images, width=15,
            )
            remove_btn.grid(row=1, column=0, padx=(0, 5), pady=(5, 0), sticky="nw")
            # Created after the buttons so Tab order follows the visual order
            # (buttons, then the list), as in the instruction editor.
            img_listbox = tk.Listbox(img_frame, height=3, exportselection=False)
            img_listbox.grid(row=0, column=2, rowspan=2, sticky="ew")
            bind_mnemonics(dlg, {"i": attach_btn, "r": remove_btn, "m": mike_btn,
                                 "u": upgrade_btn})

            def on_paste(ev=None):
                # Ctrl+V with an image on the clipboard attaches it; with
                # text, returning None lets Tk's default paste proceed.
                pasted = self._grab_clipboard_images()
                if pasted:
                    attached_images.extend(pasted)
                    _refresh_prompt_images()
                    return "break"
                return None

            resp_text.bind("<Control-v>", on_paste)
            resp_text.bind("<Control-V>", on_paste)
            if not IS_WINDOWS:
                resp_text.bind("<Command-v>", on_paste)

            # The relay (see _relay_request): the request goes out as the
            # dialog is built, the poller below looks for the phone's reply,
            # and from_relay tells the close path which side answered.
            relay_seq = self._relay_request(shown)     # the phone sees what the box shows
            from_relay = [False]
            relay_poll = [None]
            # The spoken reminders' cancel (set below with the instruction's
            # Announce setting on): every way the dialog closes — Enter, [X],
            # a relayed reply — runs _capture_and_close, so that is where
            # they fall silent.
            stop_reminders = [lambda: None]

            def _capture_and_close():
                """Cache the dialog geometry before destroying."""
                dictation.shutdown()   # release the microphone, drop a pending transcript
                if ear is not None:
                    ear.shutdown()     # the hands-free ear's microphone too
                stop_reminders[0]()
                if relay_poll[0] is not None:
                    dlg.after_cancel(relay_poll[0])
                    relay_poll[0] = None
                if relay_seq is not None:
                    self._relay_settle(relay_seq, from_relay[0])
                self._remember_geometry("prompt", dlg)
                self._prompt_dialog = None

            def poll_relay():
                relay_poll[0] = None
                if not dlg.winfo_exists():
                    return
                text = self._relay_reply(relay_seq)
                # Mid-dictation the box belongs to the microphone: wait.
                if text is not None and dictation.state == "idle":
                    from_relay[0] = True
                    resp_text.delete("1.0", tk.END)
                    resp_text.insert("1.0", text)
                    on_inject()
                    return
                relay_poll[0] = dlg.after(RELAY_POLL_MS, poll_relay)

            def on_inject(ev=None):
                # Mid-dictation, Enter must not send: the speech would be
                # lost. While recording it ends the recording (like a second
                # Mike press); while the transcript is on its way it waits.
                if dictation.state == "recording":
                    dictation.toggle()
                    return "break"
                if dictation.state == "transcribing":
                    return "break"
                text = resp_text.get("1.0", tk.END).strip()
                # An image-only reply is still a reply — don't let the
                # empty-text path stop the agent.
                if not text and attached_images:
                    text = "[See attached image(s)]"
                result_holder[0] = text
                result_holder[1] = list(attached_images)
                result_holder[2] = upgrade_target if upgrade_var.get() else None
                _capture_and_close()
                event.set()
                dlg.destroy()
                return "break"

            def on_close():
                result_holder[0] = "[User dismissed the dialog without responding]"
                _capture_and_close()
                event.set()
                dlg.destroy()

            def on_newline(ev=None):
                resp_text.insert(tk.INSERT, "\n")
                return "break"

            # Enter sends the reply (the keypad Enter too); Ctrl+Enter is a
            # newline; Escape leaves the box without sending (class binding).
            resp_text.bind("<Return>", on_inject)
            resp_text.bind("<KP_Enter>", on_inject)
            resp_text.bind("<Control-Return>", on_newline)
            resp_text.bind("<Control-KP_Enter>", on_newline)
            dlg.protocol("WM_DELETE_WINDOW", on_close)

            # Restore geometry AFTER all content is laid out to prevent layout shifts
            dlg.update_idletasks()
            self._place_window(dlg, "prompt", (max(dlg.winfo_reqwidth(), 500),
                                               max(dlg.winfo_reqheight(), 400)))
            dlg.deiconify()  # Show with correct geometry

            # Initial focus: the reply box, ready for typing — or, with the
            # Auto-send box ticked (the applied instruction's setting), the
            # Mike button (2026-09-30, the user's request): Return or Space
            # presses the focused button, so a hands-free reply is Enter →
            # speak → Enter, the second one ending the recording through
            # Mike's own toggle and the transcript sent as it lands.
            # Shift+Tab is the reply box, for typing instead. And the cue to
            # start speaking — a request can arrive while the user is looking
            # elsewhere: since 2026-10-23 the words "Please Reply to Agent"
            # ("Agent Request" until 2026-11-01), spoken through the
            # platform's text-to-speech (the user's request; it was the
            # display bell), with the bell kept for a machine that cannot
            # speak — and since 2026-10-31 repeated every REQUEST_REMINDER_MS
            # (60 s) as "Please Respond", then "Please Respond Now", until the
            # dialog is answered (_remind_request). Under the Announce box
            # since 2026-11-02 (the Auto-send tick until then, the user's
            # request for a switch of its own): the applied instruction says
            # whether this dialog speaks at all, hands-free or not.
            mike_first = self.dictation_auto_send.get()
            (mike_btn if mike_first else resp_text).focus_set()
            # A Hands-free dialog starts listening here — deaf, first, for as
            # long as its own opening words take: the microphone would hear
            # them, and they would come back as the reply.
            if ear is not None and ear.start() and self.announce_request.get():
                ear.hush(AGENT_REQUEST_ANNOUNCEMENT)
            if self.announce_request.get():
                self._announce_request(dlg)
                stop_reminders[0] = self._remind_request(dlg, dictation, ear)
            if relay_seq is not None:
                relay_poll[0] = dlg.after(RELAY_POLL_MS, poll_relay)

        failure = []

        def ask():
            # A dialog that fails to build must not park the worker on
            # event.wait() for good (it has no timeout), nor leave its grab on
            # a window nobody can see — the main window, STOP included, would
            # take no input. Close whatever was built and end the run.
            try:
                build()
            except Exception as exc:
                failure.append(repr(exc))   # text only — see _request_confirmation
                self._abandon_dialog("_prompt_dialog")
                event.set()

        self.root.after(0, ask)
        # Time parked on the user's reply doesn't count as run time
        # (cost log TIME(sec)) — see helpers.input_wait_timer.
        with input_wait_timer(self):
            event.wait()
        # Echo the user's response in the chat display so it's visible
        response = result_holder[0]
        self._prompt_attached_images = list(result_holder[1])
        if failure:
            # "" stops the run on both callers (the user_prompt tool and Convo
            # mode); any text would be a reply nobody gave and, in Convo mode,
            # would loop on a dialog that cannot open.
            self._warn(
                f"⚠ The Agent Request dialog could not be shown "
                f"({failure[0]}) — stopping the run.\n")
            return ""
        # A reply a Hands-free dialog heard and sent: noted for the caller
        # (Convo mode says goodbye aloud to a SPOKEN end word) and for the
        # run's memory, whose transcript marks it — and marked in the pane's
        # echo, so the saved chat shows which lines came through a microphone.
        was_heard = bool(response) and heard_holder[0] == response
        self._last_reply_heard = was_heard
        if was_heard:
            heard = getattr(self, "_heard_replies", None)
            if heard is None:
                heard = self._heard_replies = []
            heard.append(response)
        if response and response != "[User dismissed the dialog without responding]":
            echo = (HEARD_MARK if was_heard else "") + response
            if result_holder[1]:
                names = ", ".join(fn for _d, _mt, fn in result_holder[1])
                echo += f"\n[Attached image(s): {names}]"
            self.queue.put({"type": "user_prompt_echo", "content": echo})
            # The Upgrade box: switch the run's model here, on the worker,
            # so the call that answers THIS reply is the first upgraded one
            # (the target was read when the dialog opened, on the Tk thread).
            # An empty reply stops the agent, so it upgrades nothing — and in
            # Convo mode (convo=True, stream_worker's own prompt) neither does
            # an end word: the run ends on it, and an upgrade with no call
            # left to serve would log the run under a model that never ran.
            # "exit" (CONVO_EXIT_WORD) ends the run from EITHER caller — and
            # closes MyAgent — so it never upgrades either.
            word = convo_end_word(response)
            ends_run = (convo and word in CONVO_END_WORDS) or word == CONVO_EXIT_WORD
            if result_holder[2] and response.strip() and not ends_run:
                self._upgrade_apply(result_holder[2])
        return response

    @staticmethod
    def _announce_request(dlg, text=AGENT_REQUEST_ANNOUNCEMENT):
        """The Agent Request dialog's audible cue: say ``text`` aloud.

        `speech.speak` hands the words to the platform's text-to-speech and
        returns at once; where nothing on the machine can speak it returns
        False and the display bell rings instead, as the dialog did before
        2026-10-23 — so the cue is never silent. Called with the Announce
        box ticked only (2026-11-02; the Auto-send box until then, like the
        bell it replaced) — with the opening words when the dialog appears,
        and with each reminder's words by _remind_request after it.
        """
        if not speak(text):
            dlg.bell()

    def _hands_free_here(self):
        """Whether an Agent Request of this run listens: the applied
        instruction's Hands-free setting — except in a run whose requests are
        relayed (--relay-dir: a Telegram-launched run, a run_instruction child
        given answers). Its reply is on its way from the phone or the parent,
        nobody is expected at this machine, and whatever the room said first
        would be sent in its place."""
        setting = getattr(self, "hands_free", None)
        if setting is None or getattr(self, "_relay_dir", None):
            return False
        try:
            return bool(setting.get())
        except tk.TclError:
            return False

    def _farewell_if_heard(self):
        """The person ended the conversation by SPEAKING an end word to a
        Hands-free dialog: say goodbye — in the pane as the agent's last
        line, and aloud where the instruction's Announce setting lets the
        dialog speak — so that somebody who is not looking at the screen
        knows the word was understood. The program's words, no model call
        (the robot's, whose feature this is). A typed end word, or one
        dictated with Mike, ends the conversation in silence as before.
        `_farewell_until` is when the words will have been said: a run that
        closes MyAgent as it ends ("exit", a headless run) lets them finish
        first (stream_worker's _close_if_due)."""
        if not getattr(self, "_last_reply_heard", False):
            return
        self._last_reply_heard = False
        self.queue.put({"type": "label"})
        self.queue.put({"type": "text_delta", "content": CONVERSATION_FAREWELL})
        announce = getattr(self, "announce_request", None)
        if announce is not None and announce.get() and speak(CONVERSATION_FAREWELL):
            self._farewell_until = time.monotonic() + speaking_seconds(CONVERSATION_FAREWELL)

    def _remind_request(self, dlg, dictation, ear=None):
        """Repeat the cue every REQUEST_REMINDER_MS until the dialog closes.

        The user's request (2026-10-31): the opening cue alerts
        whoever started the run that the agent is waiting, but they may be
        out of the room — so while nobody answers the dialog keeps asking:
        "Please Respond" at the first repeat, "Please Respond Now" at every
        one after (`speech.reminder_text`), each through `_announce_request`
        so a machine that cannot speak rings its bell instead. A Tk timer on
        the dialog (`after`), the relay poller's shape — nothing blocks, and
        the speech itself is handed off by `speak`. Returns the cancel the
        close path calls: a reply sent, the dialog dismissed, or a reply from
        the phone all run _capture_and_close, and the reminders stop there.
        A tick that finds a dictation under way (recording or transcribing)
        says nothing and waits for the next — the microphone would hear the
        reminder and transcribe it into the reply — and a tick after the
        dialog is gone (a failed build torn down without the close path)
        does nothing at all. `ear` is a Hands-free dialog's (2026-11-29),
        whose microphone is open the whole time: a tick that finds somebody
        talking, or their words being worked out, waits like one mid-
        dictation, and before any other the ear is told what is about to be
        said, so that it does not hear it as the reply.
        """
        handle = [None]
        repeats = [0]

        def tick():
            handle[0] = None
            if not dlg.winfo_exists():
                return
            if dictation.state == "idle":
                if ear is None or not ear.busy():
                    if ear is not None:
                        ear.hush(reminder_text(repeats[0]))
                    self._announce_request(dlg, reminder_text(repeats[0]))
                    repeats[0] += 1
            handle[0] = dlg.after(REQUEST_REMINDER_MS, tick)

        def cancel():
            if handle[0] is not None:
                dlg.after_cancel(handle[0])
                handle[0] = None

        handle[0] = dlg.after(REQUEST_REMINDER_MS, tick)
        return cancel

    def _take_prompt_images(self):
        """Pop the images attached in the last Agent Request dialog."""
        images = getattr(self, "_prompt_attached_images", [])
        self._prompt_attached_images = []
        return images

    @staticmethod
    def _prompt_image_blocks(images):
        """(b64, media_type, filename) tuples -> Anthropic-style image blocks
        (the internal history format; provider translators handle the rest)."""
        return [
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": media_type,
                    "data": image_data,
                },
            }
            for image_data, media_type, _filename in images
        ]

    @staticmethod
    def _kill_process_tree(proc):
        """Kill proc and every descendant. A plain proc.kill() leaves
        grandchildren alive holding the inherited stdout/stderr pipes, which
        keeps communicate() blocked forever (a nested 'powershell -File'
        spawning cmd -> cl.exe reproduced this as an indefinite agent hang)."""
        try:
            if IS_WINDOWS:
                subprocess.run(
                    ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                    capture_output=True, timeout=15, **_SUBPROCESS_NOWND,
                )
            else:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    @staticmethod
    def _run_command_env(environ=None, executable=None):
        """The environment a run_command child inherits: the caller's, with
        the interpreter's own bin folder FIRST on PATH (and VIRTUAL_ENV set)
        when MyAgent runs from a venv — what `activate` would have done.
        The launchers start `.venv/bin/python MyAgent.py` without activating
        anything, so a child's bare `python3` / `pip` resolved to whatever the
        system has — on the Mac the Xcode Command Line Tools' Python 3.9, with
        none of the venv's packages (the TCC log of 2026-10-06 showed the
        model's scripts running under it) — while every instruction and skill
        assumes the venv's. A venv is recognised by its `pyvenv.cfg` beside
        the bin folder, Python's own rule; outside one the environment comes
        back unchanged. Pure: the mapping and the interpreter are parameters
        so a test can pass its own."""
        env = dict(os.environ if environ is None else environ)
        exe = sys.executable if executable is None else executable
        if not exe:
            return env
        bin_dir = os.path.dirname(os.path.abspath(exe))
        venv_dir = os.path.dirname(bin_dir)
        if not os.path.isfile(os.path.join(venv_dir, "pyvenv.cfg")):
            return env
        same = os.path.normcase(bin_dir)
        rest = [p for p in env.get("PATH", "").split(os.pathsep)
                if p and os.path.normcase(p) != same]
        env["PATH"] = os.pathsep.join([bin_dir] + rest)
        env["VIRTUAL_ENV"] = venv_dir
        return env

    def run_powershell(self, command, timeout=30):
        safety, info = self._check_command_safety(command)
        if safety == "blocked":
            return info
        if safety == "skipped":
            self._warn(f"\u26a0 Confirm bypassed (pattern: {info})\n")
        elif safety == "confirm" and not self._request_confirmation(command, info):
            # A refusal no person gave (the limit ran out, the run cannot
            # ask) is said as what it is: "rejected by the user" would be a
            # decision nobody made, reported on as one.
            reason, self._confirm_refusal = getattr(self, "_confirm_refusal", ""), ""
            if reason:
                return unconfirmed_command_text(reason, info)
            return "Command was rejected by the user."
        try:
            # Windows PowerShell writes redirected output in the OEM code page
            # (437 here) while Python's text mode decoded it as ANSI (cp1252):
            # non-ASCII came back garbled, and a byte cp1252 leaves undefined
            # (ü, É, Å …) killed communicate()'s reader thread, so the WHOLE
            # stdout came back None — "[No output]". PowerShell is told to write
            # UTF-8 (no BOM; a console-less host just keeps its default) on its
            # own line, so an error's char position in the command stays true,
            # and it is decoded as UTF-8 with replacement: never a lost stream.
            shell_cmd = (["powershell", "-NoProfile", "-Command",
                          _PS_UTF8_OUTPUT + "\n" + command]
                         if IS_WINDOWS else ["/bin/bash", "-c", command])
            # Popen, not subprocess.run: on timeout the whole process TREE must
            # die before the final pipe read, and POSIX needs its own session
            # (start_new_session) for killpg to reach every descendant.
            popen_kwargs = dict(_SUBPROCESS_NOWND)
            if not IS_WINDOWS:
                popen_kwargs["start_new_session"] = True
            proc = subprocess.Popen(
                shell_cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=self._run_command_env(),
                **popen_kwargs,
            )
            try:
                stdout, stderr = proc.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                self._kill_process_tree(proc)
                try:
                    stdout, stderr = proc.communicate(timeout=10)
                except Exception:
                    stdout, stderr = "", ""
                partial = ""
                if (stdout or "").strip() or (stderr or "").strip():
                    partial = f"\nPartial output before timeout:\n{stdout or ''}"
                    if stderr:
                        partial += f"\nSTDERR:\n{stderr}"
                    if len(partial) > 20000:
                        partial = partial[:20000] + "\n\n[Output truncated...]"
                return (
                    f"Error: Command timed out after {timeout} seconds and its "
                    f"process tree was killed. If the command legitimately needs "
                    f"longer, re-run it with a larger 'timeout' (max 600)." + partial
                )
            output = ""
            if stdout:
                output += stdout
            if stderr:
                output += f"\nSTDERR:\n{stderr}"
            if proc.returncode != 0:
                output += f"\n[Exit code: {proc.returncode}]"
            if len(output) > 20000:
                output = output[:20000] + "\n\n[Output truncated...]"
            return output.strip() if output.strip() else "[No output]"
        except Exception as e:
            return f"Error running command: {e}"
