"""What an instruction's runs remember — the app's side (2026-11-29).

myagent/memory.py holds the files, the wording and the tool, and knows nothing
of Tk or of a provider. This mixin is the rest:

- the two hooks `stream_worker` calls — `_memory_wake` when a run starts
  (make up for runs that were cut off, append the memory to the run's frozen
  system prompt, note the run) and `_memory_sleep` when it ends (one model
  call that rewrites the memory and adds a diary entry);
- that call, per provider (`_memory_ask`);
- the `manage_memories` Meta tool (`do_manage_memories`);
- the Instruction Editor's Memory box, and the Memories window.

Which memory a run uses is a setting of the INSTRUCTION, like the tool
toggles: the store entry's `memory` (on / off) and `memory_name` ('' is the
shared memory, a name is one of its own) — the robot's two keys, so an
instruction reads the same in both programs. Live they are `memory_enabled`
(a BooleanVar) and `memory_name` (a str), carried through every place the
Announce setting is carried.

The design was built first for the owner's robot (the `robot` repository,
docs/claude/memory.md there); `docs/handsfree-memories-skill-files-2026-11-29.md`
says what differs here and why.
"""

import datetime
import os
import re
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from myagent import memory
from myagent.constants import (CHATS_DIR, IS_WINDOWS, MEMORY_DIR, MEMORY_KEEPER_MAX_TOKENS,
                               MEMORY_KEEPER_MODELS, MONO_FONT, convo_end_word)
from myagent.keyboard import bind_mnemonics
from myagent.pane_notes import PaneNotesMixin

# The Memory box's two fixed choices and its last one. No memory can be named
# like any of them: "off" and "shared" are reserved words (memory.name_problem)
# and a name holds no "…".
MEMORY_OFF = "Off"
MEMORY_NEW = "New name…"

# How long a run that is ending waits for another run of this machine that is
# writing the same memory (two children of one parent ending together).
MEMORY_LOCK_WAIT = 180


class MemoryMixin(PaneNotesMixin):

    # ── Which memory ────────────────────────────────────────────────────

    def _memory_root(self):
        """The folder the memories are in (`_memory_dir` is a test's own)."""
        return getattr(self, "_memory_dir", None) or MEMORY_DIR

    def _memory_own(self):
        """The applied instruction's memory: '' the shared one, a name, or
        None — memory off, or a name that will not do. Such a name gives a
        run WITHOUT memory, never one on the shared memory (memory.memory_of
        says why)."""
        enabled = getattr(self, "memory_enabled", None)
        try:
            on = bool(enabled.get()) if enabled is not None else False
        except tk.TclError:
            on = False
        return memory.memory_of({"memory": on, "memory_name": getattr(self, "memory_name", "")})

    def _memory_instructions(self):
        """The instruction store, for who uses which memory ({} when it
        cannot be read: the list then says "no instruction", no more)."""
        try:
            return dict(self._load_saved_instructions())
        except Exception:
            return {}

    # ── A run: waking up, and falling asleep ────────────────────────────
    #
    # Both run on the worker thread, called by stream_worker (waking right
    # after the system prompt is frozen, sleeping first thing in _end_run so
    # that what the remembering costs is on the run's own cost-log line).
    # Each returns the calls it made as (usage dict, model) pairs, and
    # stream_worker adds them to the run's cost as it adds its own calls.
    # Neither may end a run: a memory that cannot be read or written is a
    # warning, and the run goes on without it.

    def _memory_wake(self, chat_name="", instruction=""):
        self._memory_run = None             # (store, this run's note) while it runs
        self._run_memory_block = None       # what the run was told, for the Anthropic caller
        self._memory_stop_at_sleep = False
        self._heard_replies = []            # this run's spoken replies (hands-free)
        own = self._memory_own()
        if own is None:
            enabled = getattr(self, "memory_enabled", None)
            if enabled is not None and enabled.get():
                self._warn(f"⚠ {memory.name_problem(getattr(self, 'memory_name', ''))} "
                           "This run has no memory.\n")
            return []
        calls = []
        try:
            store = memory.Store(self._memory_root(), own)
            # 1. Runs that ended without remembering (the app was killed, the
            #    computer restarted, the window closed mid-run) come first:
            #    what they held is part of what this run is told.
            for entry in store.unfinished(self._memory_run_alive):
                if self._memory_interrupted():
                    break
                self._tool_info("Remembering an earlier conversation first...\n")
                call = self._memory_remember(store, entry)
                if call:
                    calls.append(call)
            # 2. What this run is told: appended to the prompt frozen a moment
            #    ago, so every provider's caller sends it and none of the
            #    prompt methods SelfBot pins is touched. After the skills, at
            #    the very end: the part runs have in common stays in front,
            #    where a prompt cache can still find it.
            frozen = getattr(self, "_run_system_prompt", None)
            if frozen is not None:
                block = store.prompt_block(chats_dir=CHATS_DIR)
                self._run_memory_block = block
                self._run_system_prompt = f"{frozen}\n\n{block}" if frozen else block
            self._tool_info(
                f"Memory '{memory.label(own)}': {memory.counted(store.words(), 'word')}, "
                f"{memory.counted(len(store.diary()), 'conversation')} in the diary.\n")
            # 3. Note the run, so that a run cut off is made up for (step 1 of
            #    the next one).
            chat = os.path.join(CHATS_DIR, f"{chat_name}.json") if chat_name else ""
            self._memory_run = (store, store.begin(chat, os.getpid(), instruction=instruction))
        except (OSError, ValueError) as error:
            self._warn(f"⚠ The memory '{memory.label(own)}' could not be used: {error}. "
                       "This run goes on without it.\n")
        return calls

    def _memory_sleep(self, messages):
        run, self._memory_run = getattr(self, "_memory_run", None), None
        self._run_memory_block = None       # the run's calls are over: nothing is sent it now
        if run is None:
            return []
        store, entry = run
        if getattr(self, "_closing", False):
            # MyAgent is being closed: the close must not wait on a model
            # call. The note stays, the chat file is saved by the close, and
            # the next run with this memory does the remembering.
            return []
        # STOP pressed before this point ended the run; pressed from here on
        # it is meant for the remembering.
        self._memory_stop_at_sleep = bool(getattr(self, "stop_requested", False))
        self._tool_info("Remembering this conversation...\n")
        transcript = memory.transcript_from_messages(
            messages, getattr(self, "_heard_replies", None) or ())
        call = self._memory_remember(
            store, entry, transcript=transcript, ended=datetime.datetime.now(),
            told=getattr(self, "agent_instruction", "") or "")
        self._memory_post_refresh()
        return [call] if call else []

    def _memory_run_alive(self, entry):
        """Whether the run a note was written for is still going. One of THIS
        process is not: runs are one at a time, and a note this process left
        is of a run that has ended (or of a dead process whose id it was
        handed)."""
        pid = entry.get("pid")
        if not isinstance(pid, int) or isinstance(pid, bool) or pid == os.getpid():
            return False
        alive = getattr(self, "_is_pid_alive", None)
        try:
            return bool(alive(pid)) if alive is not None else False
        except Exception:
            return False

    def _memory_interrupted(self):
        """The remembering is to be given up: MyAgent is closing, or STOP was
        pressed while it ran."""
        if getattr(self, "_closing", False):
            return True
        return bool(getattr(self, "stop_requested", False)) and not getattr(
            self, "_memory_stop_at_sleep", False)

    def _memory_remember(self, store, entry, transcript=None, ended=None, told=None):
        """Put one noted conversation into the memory: (usage, model) of the
        call, or None when no call was made or it failed. A failure is a
        warning and leaves the note, so the next start tries again. With no
        `transcript` the conversation is an earlier run's, read from its chat
        file."""
        started = memory.started_of(entry)
        if transcript is None:
            path = str(entry.get("chat") or "")
            transcript = memory.read_chat_transcript(path)
            try:
                ended = datetime.datetime.fromtimestamp(os.path.getmtime(path))
            except OSError:
                ended = started
            saved = self._memory_instructions().get(str(entry.get("instruction") or ""))
            told = saved.get("text", "") if isinstance(saved, dict) else ""
        try:
            if not memory.worth_remembering(transcript, convo_end_word):
                # Nobody replied and nothing was done: there is only the
                # instruction's own text in it.
                store.settle(entry, ended)
                return None
            with store.writing(MEMORY_LOCK_WAIT):
                # Read inside the lock: another run may just have written.
                system, user = memory.request_texts(store, transcript, started, ended, told)
                text, usage, model = self._memory_ask(system, user)
                if self._memory_interrupted():
                    raise memory.MemoryFailed("it was stopped")
                remembered, diary_entry = memory.parse_reply(text)
                changed = store.write(remembered, diary_entry, started, ended)
                store.settle(entry, ended)
        except Exception as error:      # a provider's error, a full disk, a reply without a memory
            words = str(error).strip() or type(error).__name__
            self._warn(f"⚠ The conversation was not put into memory ({words[:300]}). "
                       "The next run with this memory tries again.\n")
            return None
        # A conversation that left the memory's text as it was is remembered
        # too — the call was made and is paid for, the note is settled, the
        # diary has its entry — and the pane says which of the two it was.
        self._tool_info(f"Remembered, by {model}.\n" if changed else
                        f"Remembered, by {model}: nothing new for the memory.\n")
        return (usage, model) if usage else None

    # ── The call that does the remembering ──────────────────────────────

    def _memory_keeper_model(self):
        """The model that remembers for a run on Anthropic: the memory
        folder's settings.json ({"models": {"Anthropic": id}}, or the robot's
        {"model": id}), else constants.MEMORY_KEEPER_MODELS, else the run's
        own. Every other provider remembers on the run's own model with the
        run's own parameters — the one request shape its builder is known to
        get right for that model."""
        provider = getattr(self, "provider", "")
        chosen = ""
        if provider == "Anthropic":
            try:
                settings = memory.Store(self._memory_root()).settings()
            except (OSError, ValueError):
                settings = {}
            models = settings.get("models")
            if isinstance(models, dict):
                chosen = str(models.get(provider) or "").strip()
            chosen = chosen or str(settings.get("model") or "").strip()
            chosen = chosen or MEMORY_KEEPER_MODELS.get(provider, "")
        return chosen or self.model

    def _memory_ask(self, system, user):
        """One call with no tools: (the reply's text, its usage dict, the
        model that wrote it). Raises whatever the provider's SDK raises."""
        ask = {"Anthropic": self._memory_ask_anthropic, "OpenAI": self._memory_ask_openai,
               "Google": self._memory_ask_gemini, "xAI": self._memory_ask_xai,
               "Moonshot": self._memory_ask_kimi, "Ollama": self._memory_ask_ollama,
               }.get(getattr(self, "provider", ""), self._memory_ask_anthropic)
        return ask(system, user)

    def _memory_ask_anthropic(self, system, user):
        model = self._memory_keeper_model()
        try:
            return self._memory_anthropic_call(model, system, user)
        except memory.MemoryFailed:
            raise
        except Exception as error:
            if model == self.model or self._memory_interrupted():
                raise
            # A model this key cannot call (or one a later audit retired):
            # the run's own model has just answered, so it remembers instead.
            self._tool_info(f"{model} could not do the remembering "
                            f"({str(error)[:200]}) — asking {self.model}.\n")
            return self._memory_anthropic_call(self.model, system, user)

    def _memory_anthropic_call(self, model, system, user):
        """One Anthropic call. A little thinking where the model takes the
        adaptive form ("low" is a rung every such model has); should the API
        refuse that shape, the bare request — which every model accepts, and
        which leaves an always-on or on-by-default model thinking at its own
        default — is sent instead. Streamed: the SDK refuses a non-streamed
        call that may run long, and a stream can be given up."""
        import anthropic

        cap = getattr(self, "_anthropic_output_cap", None)
        ceiling = cap(model) if cap is not None else MEMORY_KEEPER_MAX_TOKENS
        base = {"model": model, "system": system,
                "messages": [{"role": "user", "content": user}],
                "max_tokens": min(ceiling, MEMORY_KEEPER_MAX_TOKENS)}
        shapes = [base]
        supports = getattr(self, "_model_supports_thinking", None)
        if supports is not None and supports(model) == "adaptive":
            shapes.insert(0, {**base, "thinking": {"type": "adaptive"},
                              "output_config": {"effort": "low"}})
        final = None
        for index, kwargs in enumerate(shapes):
            try:
                with self.client.messages.stream(**kwargs) as stream:
                    for _event in stream:
                        if self._memory_interrupted():
                            raise memory.MemoryFailed("it was stopped")
                    final = stream.get_final_message()
                break
            except anthropic.BadRequestError:
                if index == len(shapes) - 1:
                    raise
        if final.stop_reason not in ("end_turn", "stop_sequence"):
            raise memory.MemoryFailed(f"the model's reply ended early ({final.stop_reason})")
        text = "".join(getattr(block, "text", "") or "" for block in final.content
                       if getattr(block, "type", "") == "text")
        usage = getattr(final, "usage", None)
        # A dated snapshot the API names for an alias is the same model, kept
        # under the name the cost log's other lines show (stream_worker's rule).
        served = getattr(final, "model", None) or model
        if re.fullmatch(re.escape(model) + r"-\d{8}", served):
            served = model
        return text, {
            "input_tokens": getattr(usage, "input_tokens", 0) or 0,
            "output_tokens": getattr(usage, "output_tokens", 0) or 0,
            "cache_creation_input_tokens": getattr(usage, "cache_creation_input_tokens", 0) or 0,
            "cache_read_input_tokens": getattr(usage, "cache_read_input_tokens", 0) or 0,
            "model": served,
        }, served

    @staticmethod
    def _memory_responses_text(response):
        """The text of a Responses-API reply (OpenAI, xAI): the SDK's own
        output_text, or the output items' text parts gathered by hand."""
        text = getattr(response, "output_text", None)
        if text:
            return text
        parts = []
        for item in getattr(response, "output", None) or ():
            if getattr(item, "type", "") != "message":
                continue
            for part in getattr(item, "content", None) or ():
                if getattr(part, "type", "") == "output_text":
                    parts.append(getattr(part, "text", "") or "")
        return "".join(parts)

    def _memory_ask_openai(self, system, user):
        # The run's own model with the parameters its builder gives the run's
        # calls (reasoning, temperature, verbosity): what has just worked.
        params, _notice = self._openai_model_params(commit=False)
        response = self.openai_client.responses.create(
            model=self.model, instructions=system,
            input=[{"role": "user", "content": user}], store=False, **params)
        usage = getattr(response, "usage", None)
        return (self._memory_responses_text(response),
                self._openai_usage_dict(
                    usage, cache_write_billed=self._openai_bills_cache_writes()) if usage else None,
                self.model)

    def _memory_ask_xai(self, system, user):
        response = self.xai_client.responses.create(
            model=self.model, instructions=system,
            input=[{"role": "user", "content": user}], store=False,
            **self._xai_model_params())
        usage = getattr(response, "usage", None)
        return (self._memory_responses_text(response),
                self._xai_usage_dict(usage) if usage else None, self.model)

    def _memory_ask_gemini(self, system, user):
        from google.genai import types as genai_types

        config = {"system_instruction": system, "temperature": self.temperature}
        thinking, _quiet = self._gemini_thinking_kwargs()
        if thinking is not None:
            config["thinking_config"] = thinking
        response = self.gemini_client.models.generate_content(
            model=self.model, contents=user,
            config=genai_types.GenerateContentConfig(**config))
        parts = []
        for candidate in getattr(response, "candidates", None) or ():
            content = getattr(candidate, "content", None)
            for part in getattr(content, "parts", None) or ():
                if not getattr(part, "thought", False) and getattr(part, "text", None):
                    parts.append(part.text)
            break       # the first candidate is the reply
        return ("".join(parts),
                self._gemini_usage_dict(getattr(response, "usage_metadata", None)), self.model)

    def _memory_ask_kimi(self, system, user):
        kwargs = {"model": self.model,
                  "messages": [{"role": "system", "content": system},
                               {"role": "user", "content": user}]}
        extra = {}
        for key, value in self._kimi_model_params().items():
            if key == "max_completion_tokens":
                kwargs[key] = value
            else:
                extra[key] = value      # thinking / reasoning_effort: not typed by the SDK
        if extra:
            kwargs["extra_body"] = extra
        response = self.kimi_client.chat.completions.create(**kwargs)
        choices = getattr(response, "choices", None) or []
        text = (getattr(getattr(choices[0], "message", None), "content", "") or "") if choices else ""
        usage = getattr(response, "usage", None)
        return text, self._kimi_usage_dict(usage) if usage else None, self.model

    def _memory_ask_ollama(self, system, user):
        # The run's own request, with the two messages in place of the
        # conversation and no tools: the context size, keep-alive and `think`
        # value are the ones the loaded model is running with.
        kwargs = dict(self._ollama_request_kwargs([], announce=False))
        kwargs["messages"] = [{"role": "system", "content": system},
                              {"role": "user", "content": user}]
        kwargs["stream"] = False
        kwargs.pop("tools", None)
        response = self.ollama_client.chat(**kwargs)

        def field(obj, name):
            return obj.get(name) if isinstance(obj, dict) else getattr(obj, name, None)

        text = field(field(response, "message") or {}, "content") or ""
        counted_in, counted_out = field(response, "prompt_eval_count"), field(response, "eval_count")
        usage = ({"input_tokens": int(counted_in or 0), "output_tokens": int(counted_out or 0)}
                 if counted_in or counted_out else None)
        return text, usage, self.model

    # ── The manage_memories tool ────────────────────────────────────────

    def do_manage_memories(self, params):
        """The Meta tool (constants.META_TOOLS): look at the memories, add to
        or correct one, copy one. `own` is the memory of the run that is
        calling — the one noted when it woke — so "this run's memory" stays
        what the run was told even if the applied instruction is changed in
        an editor left open."""
        run = getattr(self, "_memory_run", None)
        own = run[0].name if run is not None else self._memory_own()
        result = memory.manage_memories(
            self._memory_root(), self._memory_instructions(), own, params)
        if isinstance(params, dict) and params.get("action") in ("remember", "edit", "copy"):
            self._memory_post_refresh()
        return result

    def _memory_post_refresh(self):
        """A change made off the Tk thread (the tool, a run's end) reaching
        an open Memories window and the editor's Memory box — the skills
        tool's _post_skill_ui_refresh twin. Nothing on a host without a root."""
        root = getattr(self, "root", None)
        if root is None:
            return
        try:
            root.after(0, self._memory_ui_refresh)
        except (tk.TclError, RuntimeError):
            pass

    def _memory_ui_refresh(self):
        refresh = getattr(self, "_memories_reload", None)
        if refresh is not None:
            try:
                refresh()
            except tk.TclError:
                pass
        self._memory_choice_sync()

    # ── The Instruction Editor's Memory box ─────────────────────────────
    #
    # A read-only combobox on the row of Notes / Auto-send / Announce /
    # Hands-free: Off, shared, each memory there is (on disk, or named by an
    # instruction, or the live one), and "New name…", which asks for a name.
    # Like the boxes beside it, it changes LIVE state at once — memory_enabled
    # and memory_name — and SAVE / Apply carry that into the entry; a page
    # selection sets it from the page, and [X] after a browse puts the
    # applied values back (_editor_discard_env).

    def _memory_choice_values(self):
        found = set(memory.names(self._memory_root()))
        for entry in self._memory_instructions().values():
            name = memory.memory_of(entry)
            if name:
                found.add(name)
        own = self._memory_own()
        if own:
            found.add(own)
        return ([MEMORY_OFF, memory.SHARED_LABEL] + sorted(found, key=str.lower)
                + [MEMORY_NEW])

    def _memory_choice_label(self):
        """What the box shows for the live setting."""
        own = self._memory_own()
        return MEMORY_OFF if own is None else memory.label(own)

    def _memory_choice_sync(self):
        """Bring the editor's Memory box up to date with the live setting and
        the memories there are; a no-op with no editor open."""
        combo = getattr(self, "_memory_combo", None)
        if combo is None:
            return
        try:
            if not combo.winfo_exists():
                return
            combo["values"] = self._memory_choice_values()
            self._memory_choice_var.set(self._memory_choice_label())
        except tk.TclError:
            pass

    def _memory_set(self, name):
        """Make `name` the live memory: None is off, '' the shared one."""
        self.memory_enabled.set(name is not None)
        self.memory_name = name or ""

    def _on_memory_choice(self, event=None):
        picked = self._memory_choice_var.get()
        if picked == MEMORY_OFF:
            self._memory_set(None)
        elif picked == memory.SHARED_LABEL:
            self._memory_set(memory.SHARED)
        elif picked == MEMORY_NEW:
            name = self._memory_ask_name(
                "New memory",
                "Name of the memory (letters, digits, spaces, - and _).\n"
                "It is empty until a run that uses it has ended; instructions\n"
                "that give the same name share it.")
            if name:
                self._memory_set(name)
        else:
            self._memory_set(picked)
        self._memory_choice_sync()      # the box shows what is live, whatever was picked

    def _memory_ask_name(self, title, prompt, parent=None):
        """Ask for a memory's name: the name, or '' when none was given or it
        will not do (said in a message)."""
        parent = parent or getattr(self, "instruction_editor_window", None) or self.root
        typed = simpledialog.askstring(title, prompt, parent=parent)
        name = " ".join((typed or "").split())
        if not name:
            return ""
        problem = memory.name_problem(name)
        if problem:
            messagebox.showwarning(title, problem, parent=parent)
            return ""
        return name

    def _memory_build_choice(self, parent):
        """The Memory label and box for the editor's row; returns the box
        (the Alt+Y target)."""
        tk.Label(parent, text="Memory", font=("Arial", 9)).pack(side=tk.LEFT, padx=(12, 4))
        self._memory_choice_var = tk.StringVar(master=parent, value=self._memory_choice_label())
        self._memory_combo = ttk.Combobox(
            parent, textvariable=self._memory_choice_var, state="readonly",
            font=("Arial", 9), width=22, values=self._memory_choice_values())
        self._memory_combo.pack(side=tk.LEFT)
        self._memory_combo.bind("<<ComboboxSelected>>", self._on_memory_choice)
        return self._memory_combo

    # ── The Memories window ─────────────────────────────────────────────
    #
    # A memory is made by using it, so there is nothing to create here: the
    # window shows each memory there is, lets its text be corrected, copies
    # one, takes one back to an earlier state and deletes one — the two
    # things the tool cannot do among them. The files are read again before
    # every change: a run may have remembered something since the window
    # opened. One window at a time (a second press raises it), placed and
    # remembered like the other persisted windows (kind "memories").

    def open_memories_window(self):
        existing = getattr(self, "_memories_window", None)
        try:
            if existing is not None and existing.winfo_exists():
                existing.lift()
                existing.focus_force()
                return
        except tk.TclError:
            pass
        editor = getattr(self, "instruction_editor_window", None)
        try:
            parent = editor if editor is not None and editor.winfo_exists() else self.root
        except tk.TclError:
            parent = self.root
        win = tk.Toplevel(parent)
        self._memories_window = win
        win.withdraw()      # hidden until its geometry is set
        win.title("Memories")
        if IS_WINDOWS:
            win.transient(parent)
        win.grid_columnconfigure(1, weight=1)
        win.grid_rowconfigure(1, weight=1)

        hint = tk.Label(
            win, text="What instructions remember from one run to the next. An instruction "
                      "chooses its memory in the editor's Memory box; a memory appears here "
                      "once a run that uses it has ended.",
            font=("Arial", 9), anchor="w", justify="left", wraplength=700)
        hint.bind("<Configure>", lambda e: hint.config(wraplength=max(e.width - 4, 200)))
        hint.grid(row=0, column=0, columnspan=2, sticky="ew", padx=15, pady=(12, 6))

        left = tk.Frame(win)
        left.grid(row=1, column=0, sticky="nsew", padx=(15, 8), pady=(0, 10))
        left.grid_rowconfigure(0, weight=1)
        listbox = tk.Listbox(left, font=("Arial", 10), width=26, exportselection=False,
                             activestyle="dotbox")
        listbox.grid(row=0, column=0, sticky="nsew")
        list_scroll = tk.Scrollbar(left, command=listbox.yview)
        list_scroll.grid(row=0, column=1, sticky="ns")
        listbox.config(yscrollcommand=list_scroll.set)

        right = tk.Frame(win)
        right.grid(row=1, column=1, sticky="nsew", padx=(0, 15), pady=(0, 10))
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(2, weight=1)
        used_label = tk.Label(right, text="", font=("Arial", 10), anchor="w", justify="left",
                              wraplength=520)
        used_label.bind("<Configure>",
                        lambda e: used_label.config(wraplength=max(e.width - 4, 200)))
        used_label.grid(row=0, column=0, columnspan=2, sticky="ew")
        facts_label = tk.Label(right, text="", font=("Arial", 9), anchor="w", justify="left",
                               fg="#555555", wraplength=520)
        # Wrapped to the width it really has, like the line above it: an
        # unwrapped label is cut off where the window ends.
        facts_label.bind("<Configure>",
                         lambda e: facts_label.config(wraplength=max(e.width - 4, 200)))
        facts_label.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 4))
        text = tk.Text(right, wrap=tk.WORD, font=(MONO_FONT, 10), state="disabled",
                       takefocus=1, highlightthickness=1)
        text.grid(row=2, column=0, sticky="nsew")
        text_scroll = tk.Scrollbar(right, command=text.yview)
        text_scroll.grid(row=2, column=1, sticky="ns")
        text.config(yscrollcommand=text_scroll.set)

        buttons = tk.Frame(win)
        buttons.grid(row=2, column=0, columnspan=2, sticky="ew", padx=15, pady=(0, 12))
        state = {"names": [], "store": None}

        def show(name):
            store = state["store"] = memory.Store(self._memory_root(), name)
            used = memory.users(self._memory_instructions(), name)
            used_label.config(text="Used by: " + (", ".join(used) or "no instruction"))
            awake = store.last_awake().replace("T", " ")[:16] or "never"
            owed = len(store.pending())
            facts_label.config(text=(
                f"{memory.counted(store.words(), 'word')}.  Last awake: {awake}.  "
                f"In the diary: {memory.counted(len(store.diary()), 'conversation')}.  "
                f"Earlier states: {len(store.versions())}."
                + (f"  Still to be remembered on this machine: {owed}." if owed else "")))
            remembered = store.memory() or "(nothing is remembered yet)"
            diary = "\n\n".join(store.diary())
            text.config(state="normal")
            text.delete("1.0", tk.END)
            text.insert("1.0", remembered + ("\n\n--- The diary ---\n\n" + diary if diary else ""))
            text.config(state="disabled")
            win.title(f"Memories — {memory.label(name)}")

        def reload(select=None):
            """Read what there is and show `select` (now: the one shown)."""
            if select is None:
                select = state["store"].name if state["store"] is not None else memory.SHARED
            names = [memory.SHARED] + memory.names(self._memory_root())
            own = self._memory_own()
            if own is not None and own not in names:
                # Nothing has been remembered in it yet, so it has no folder.
                # It is listed all the same: it is the one the person came
                # to see.
                names.append(own)
            state["names"] = names
            index = names.index(select) if select in names else 0
            listbox.delete(0, tk.END)
            for name in names:
                listbox.insert(tk.END, memory.label(name))
            listbox.selection_clear(0, tk.END)
            listbox.selection_set(index)
            listbox.activate(index)
            listbox.see(index)
            show(names[index])

        def on_select(event=None):
            picked = listbox.curselection()
            if picked and picked[0] < len(state["names"]):
                show(state["names"][picked[0]])

        def refuse(message):
            messagebox.showinfo("Memories", message, parent=win)

        def busy():
            """True — after saying why — while a change must wait: the run in
            progress uses this memory and writes it when it ends, over
            whatever was done here; or a run is writing it this moment."""
            store = state["store"]
            run = getattr(self, "_memory_run", None)
            if getattr(self, "streaming", False) and run is not None and run[0].name == store.name:
                refuse("The run in progress uses this memory and will write to it when it "
                       "ends. Change it when the run is over.")
                return True
            if store.busy():
                refuse("A run is writing this memory at the moment. Try again in a minute.")
                return True
            return False

        def fail(error):
            messagebox.showerror("Memories", f"That could not be done: {error}", parent=win)

        def edit():
            """Correct the memory's text by hand. The diary is a record and
            is not edited."""
            if busy():
                return
            name = state["store"].name
            before = state["store"].memory()
            after = self._memory_text_dialog(
                win, f"What '{memory.label(name)}' remembers", before,
                "A run with this memory is told this text as its own memory. SAVE keeps "
                "the text it had among the earlier states.", editable=True)
            if after is None or after.strip() == before:
                return
            try:
                store = memory.Store(self._memory_root(), name)
                with store.writing():
                    store.set_memory(after)
            except (OSError, memory.MemoryFailed) as error:
                fail(error)
                return
            reload(name)
            self._memory_choice_sync()

        def copy():
            source = state["store"]
            if not source.exists():
                refuse("This memory is empty: there is nothing to copy.")
                return
            name = self._memory_ask_name(
                "Name of the copy",
                "Letters, digits, spaces, - and _. An instruction can then use it.",
                parent=win)
            if not name:
                return
            target = memory.Store(self._memory_root(), name)
            if target.exists() or name.lower() in (
                    other.lower() for other in memory.names(self._memory_root())):
                refuse(f"There is a memory named '{name}' already.")
                return
            try:
                source.copy_to(target)
            except OSError as error:
                fail(error)
                return
            reload(name)
            self._memory_choice_sync()

        def roll_back():
            if busy():
                return
            name = state["store"].name
            versions = state["store"].versions()
            if not versions:
                refuse("No earlier state of this memory has been kept.")
                return
            version = self._memory_states_dialog(win, memory.label(name), versions[::-1])
            if version is None:
                return
            try:
                store = memory.Store(self._memory_root(), name)
                with store.writing():
                    store.roll_back(version)
            except (OSError, memory.MemoryFailed) as error:
                fail(error)
                return
            reload(name)

        def delete():
            if busy():
                return
            name = state["store"].name
            if not state["store"].exists():
                refuse("This memory is empty: there is nothing to delete.")
                return
            used = memory.users(self._memory_instructions(), name)
            after = f" {', '.join(used)} will start again with no memories." if used else ""
            if not messagebox.askyesno(
                    "Delete memory",
                    f"Delete everything '{memory.label(name)}' remembers, its diary and its "
                    f"earlier states?{after}\n\nIt is removed from the shared folder on every "
                    "synced machine. This cannot be undone.",
                    icon="warning", default="no", parent=win):
                return
            try:
                memory.Store(self._memory_root(), name).delete()
            except OSError as error:
                fail(error)
                return
            reload(memory.SHARED)
            self._memory_choice_sync()

        edit_btn = tk.Button(buttons, text="Edit", command=edit, width=10)
        copy_btn = tk.Button(buttons, text="Copy", command=copy, width=10)
        back_btn = tk.Button(buttons, text="Roll back", command=roll_back, width=10)
        delete_btn = tk.Button(buttons, text="Delete", command=delete, width=10)
        for index, button in enumerate((edit_btn, copy_btn, back_btn, delete_btn)):
            button.pack(side=tk.LEFT, padx=(0 if index == 0 else 8, 0))

        def close(event=None):
            self._close_memories_window(save_state=True)
            return "break"

        listbox.bind("<<ListboxSelect>>", on_select)
        win.protocol("WM_DELETE_WINDOW", close)
        win.bind("<Escape>", close)     # nothing here is a draft: Escape closes
        bind_mnemonics(win, {"m": listbox, "r": text, "e": edit_btn, "y": copy_btn,
                             "b": back_btn, "d": delete_btn})
        self._memories_reload = reload
        own = self._memory_own()
        reload(memory.SHARED if own is None else own)

        win.update_idletasks()
        self._place_window(win, "memories", (900, 620), parent=parent, min_size=(480, 320))
        win.deiconify()
        listbox.focus_set()

    def _close_memories_window(self, save_state=False):
        """Remember the window's geometry and destroy it; a no-op with none
        open. `save_state` writes the state file at once (its own [X])."""
        win = getattr(self, "_memories_window", None)
        self._memories_window = None
        self._memories_reload = None
        if win is None:
            return
        try:
            if not win.winfo_exists():
                return
            self._remember_geometry("memories", win)
            win.destroy()
        except tk.TclError:
            return
        if save_state:
            try:
                self._save_last_state()
            except Exception:
                pass

    def _memory_text_dialog(self, parent, title, text, hint, editable):
        """A modal text window over the Memories window: the text as edited
        when SAVE was pressed, else None. Read-only with `editable` false
        (Close alone)."""
        dlg = tk.Toplevel(parent)
        dlg.withdraw()
        dlg.title(title)
        if IS_WINDOWS:
            dlg.transient(parent)
        dlg.grid_rowconfigure(1, weight=1)
        dlg.grid_columnconfigure(0, weight=1)
        label = tk.Label(dlg, text=hint, font=("Arial", 9), anchor="w", justify="left",
                         wraplength=640)
        label.bind("<Configure>", lambda e: label.config(wraplength=max(e.width - 4, 200)))
        label.grid(row=0, column=0, columnspan=2, sticky="ew", padx=15, pady=(12, 6))
        box = tk.Text(dlg, wrap=tk.WORD, font=(MONO_FONT, 10), undo=True)
        box.grid(row=1, column=0, sticky="nsew", padx=(15, 0))
        scroll = tk.Scrollbar(dlg, command=box.yview)
        scroll.grid(row=1, column=1, sticky="ns", padx=(0, 15))
        box.config(yscrollcommand=scroll.set)
        box.insert("1.0", text)
        if not editable:
            box.config(state="disabled")
        result = [None]

        def done(save):
            if save:
                result[0] = box.get("1.0", "end-1c")
            self._remember_geometry("memory_text", dlg)
            dlg.destroy()

        row = tk.Frame(dlg)
        row.grid(row=2, column=0, columnspan=2, sticky="e", padx=15, pady=12)
        targets = {"t": box}
        if editable:
            save_btn = tk.Button(row, text="SAVE", width=10, command=lambda: done(True))
            save_btn.pack(side=tk.LEFT, padx=(0, 8))
            targets["s"] = save_btn
            dlg.bind("<Control-s>", lambda e: (done(True), "break")[1])
        cancel_btn = tk.Button(row, text="Cancel" if editable else "Close", width=10,
                               command=lambda: done(False))
        cancel_btn.pack(side=tk.LEFT)
        targets["c"] = cancel_btn
        bind_mnemonics(dlg, targets)
        dlg.protocol("WM_DELETE_WINDOW", lambda: done(False))
        if not editable:
            dlg.bind("<Escape>", lambda e: done(False))    # a draft never closes on Escape
        dlg.update_idletasks()
        self._place_window(dlg, "memory_text", (760, 560), parent=parent, min_size=(360, 240))
        dlg.deiconify()
        dlg.grab_set()
        box.focus_set()
        dlg.wait_window()
        return result[0]

    def _memory_states_dialog(self, parent, name, versions):
        """Roll back: the earlier states of a memory, newest first, with the
        text of the one selected beside the list. Returns the state chosen
        with "Make this the memory again", else None."""
        dlg = tk.Toplevel(parent)
        dlg.withdraw()
        dlg.title(f"Earlier states — {name}")
        if IS_WINDOWS:
            dlg.transient(parent)
        dlg.grid_rowconfigure(1, weight=1)
        dlg.grid_columnconfigure(1, weight=1)
        tk.Label(dlg, text="Go back to the memory as it was before a change. The memory as it "
                           "is now is kept among the earlier states.",
                 font=("Arial", 9), anchor="w", justify="left").grid(
            row=0, column=0, columnspan=3, sticky="ew", padx=15, pady=(12, 6))
        listbox = tk.Listbox(dlg, font=("Arial", 10), width=36, exportselection=False)
        listbox.grid(row=1, column=0, sticky="nsew", padx=(15, 8))
        for path in versions:
            listbox.insert(tk.END, memory.version_label(path))
        box = tk.Text(dlg, wrap=tk.WORD, font=(MONO_FONT, 10), state="disabled",
                      takefocus=1, highlightthickness=1)
        box.grid(row=1, column=1, sticky="nsew")
        scroll = tk.Scrollbar(dlg, command=box.yview)
        scroll.grid(row=1, column=2, sticky="ns", padx=(0, 15))
        box.config(yscrollcommand=scroll.set)
        result = [None]

        def selected():
            picked = listbox.curselection()
            return versions[picked[0]] if picked else None

        def on_select(event=None):
            path = selected()
            box.config(state="normal")
            box.delete("1.0", tk.END)
            if path is not None:
                box.insert("1.0", memory.version_text(path))
            box.config(state="disabled")

        def done(use):
            path = selected() if use else None
            if use and path is None:
                return
            if use and not messagebox.askyesno(
                    "Roll back", "Make this the memory again? The memory as it is now is "
                                 "kept among the earlier states.", parent=dlg):
                return
            result[0] = path
            self._remember_geometry("memory_states", dlg)
            dlg.destroy()

        row = tk.Frame(dlg)
        row.grid(row=2, column=0, columnspan=3, sticky="e", padx=15, pady=12)
        use_btn = tk.Button(row, text="Make this the memory again", command=lambda: done(True))
        use_btn.pack(side=tk.LEFT, padx=(0, 8))
        cancel_btn = tk.Button(row, text="Cancel", width=10, command=lambda: done(False))
        cancel_btn.pack(side=tk.LEFT)
        listbox.bind("<<ListboxSelect>>", on_select)
        bind_mnemonics(dlg, {"s": listbox, "t": box, "m": use_btn, "c": cancel_btn})
        dlg.protocol("WM_DELETE_WINDOW", lambda: done(False))
        dlg.bind("<Escape>", lambda e: done(False))
        listbox.selection_set(0)
        on_select()
        dlg.update_idletasks()
        self._place_window(dlg, "memory_states", (900, 560), parent=parent, min_size=(480, 280))
        dlg.deiconify()
        dlg.grab_set()
        listbox.focus_set()
        dlg.wait_window()
        return result[0]
