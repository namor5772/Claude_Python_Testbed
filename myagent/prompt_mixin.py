"""An instruction's own system prompt — the app's side (2026-11-30).

myagent/agent_prompts.py holds the files and the names and knows nothing of
Tk. This mixin is the rest:

- the hook `stream_worker` calls as a run starts — `_agent_prompt_load`,
  just before the system prompt is frozen: the named prompt's text takes the
  built-in text's place for that run;
- the Instruction Editor's Prompt box;
- the System Prompts window, where the named prompts are written;
- the `manage_system_prompts` Meta tool (`do_manage_system_prompts`), which
  does for a run what the window does for its owner.

Which prompt a run is sent is a setting of the INSTRUCTION: the store
entry's `system_prompt` ('' the built-in one, else a name), live as
`agent_prompt_name` — `system_prompt` on the app is the prompt's TEXT, the
attribute skills_mixin composes the request's prompt from, which is why a
run only has to set it. It travels with Hands-free and Memory through
instruction_settings.py.

Modelled on memory_mixin.py. The first version had no tool — an agent could
point an instruction at a prompt and not write one; the owner asked the same
day for the Meta tools to reach all of it, "just like Memories". What keeps
that safe is in agent_prompts.py: the built-in prompt cannot be changed, and
the text a prompt had before a change is kept.
"""

import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from myagent import agent_prompts
from myagent.constants import AGENT_PROMPTS_DIR, DEFAULT_SYSTEM_PROMPT, IS_WINDOWS, MONO_FONT
from myagent.keyboard import bind_mnemonics
from myagent.pane_notes import PaneNotesMixin


class PromptMixin(PaneNotesMixin):

    # ── Which prompt ────────────────────────────────────────────────────

    def _agent_prompts_root(self):
        """The folder the named prompts are in (`_agent_prompts_dir` is a
        test's own)."""
        return getattr(self, "_agent_prompts_dir", None) or AGENT_PROMPTS_DIR

    def _agent_prompt_own(self):
        """The applied instruction's prompt: '' the built-in one, or a name."""
        return agent_prompts.prompt_of({"system_prompt": getattr(self, "agent_prompt_name", "")})

    def _agent_prompt_exists(self, name):
        return bool(agent_prompts.find(self._agent_prompts_root(), name))

    def _prompt_instructions(self):
        """The instruction store, for who uses which prompt ({} when it
        cannot be read)."""
        try:
            return dict(self._load_saved_instructions())
        except Exception:
            return {}

    # ── A run ───────────────────────────────────────────────────────────

    def _agent_prompt_load(self):
        """A run starts (stream_worker, the worker thread, just before the
        prompt is frozen): make the instruction's system prompt the text the
        run's requests are composed from. Every run sets it, so a run of an
        instruction without one is back on the built-in text whatever the
        run before it used. Never stops a run: a prompt that is gone or
        cannot be read is a warning, and the run uses the built-in one."""
        self.system_prompt = DEFAULT_SYSTEM_PROMPT
        self._run_prompt_name = ""          # what this run is sent, for the tool
        wanted = getattr(self, "agent_prompt_name", "") or ""
        if not wanted:
            return
        problem = agent_prompts.name_problem(wanted)
        if problem:
            self._warn(f"⚠ {problem} This run uses the built-in system prompt.\n")
            return
        try:
            text = agent_prompts.read(self._agent_prompts_root(), wanted).strip()
        except (OSError, ValueError) as error:
            self._warn(f"⚠ The system prompt '{wanted}' could not be used: {error}. "
                       "This run uses the built-in one.\n")
            return
        if not text:
            self._warn(f"⚠ The system prompt '{wanted}' is empty. "
                       "This run uses the built-in one.\n")
            return
        self.system_prompt = text
        self._run_prompt_name = wanted
        self._tool_info(f"System prompt '{wanted}': {agent_prompts.words(text)}, in place of "
                        "the built-in one.\n")

    # ── The manage_system_prompts tool ──────────────────────────────────

    def do_manage_system_prompts(self, params):
        """The Meta tool (constants.META_TOOLS): list, read, create, update,
        copy and delete the named prompts — agent_prompts.manage, which is
        the wording and the rules. "This run's prompt" is the one the run
        was sent as it started (`_run_prompt_name`), whatever has been
        picked in an editor left open since."""
        streaming = getattr(self, "streaming", False)
        own = (getattr(self, "_run_prompt_name", None) if streaming else None)
        if own is None:
            own = self._agent_prompt_own()
        result = agent_prompts.manage(self._agent_prompts_root(), self._prompt_instructions(),
                                      own, params, DEFAULT_SYSTEM_PROMPT)
        if isinstance(params, dict) and params.get("action") in ("create", "update", "copy",
                                                                 "delete"):
            self._prompt_post_refresh()
        return result

    def _prompt_post_refresh(self):
        """A change made off the Tk thread (the tool) reaching an open System
        Prompts window and the editor's Prompt box — memory_mixin's
        _memory_post_refresh twin. Nothing on a host without a root."""
        root = getattr(self, "root", None)
        if root is None:
            return
        try:
            root.after(0, self._prompt_ui_refresh)
        except (tk.TclError, RuntimeError):
            pass

    def _prompt_ui_refresh(self):
        refresh = getattr(self, "_prompts_reload", None)
        if refresh is not None:
            try:
                refresh()
            except tk.TclError:
                pass
        self._prompt_choice_sync()

    # ── The Instruction Editor's Prompt box ─────────────────────────────
    #
    # A read-only combobox right of the Memory box: Default, then each named
    # prompt there is (on disk, or the live one — listed even when its file
    # is gone, so the box shows what the instruction says). Like the boxes
    # beside it, it changes LIVE state at once — agent_prompt_name — and
    # SAVE / Apply carry that into the entry; a page selection sets it from
    # the page, and [X] after a browse puts the applied value back.

    def _prompt_choice_values(self):
        found = list(agent_prompts.names(self._agent_prompts_root()))
        own = self._agent_prompt_own()
        if own and own.lower() not in (name.lower() for name in found):
            found.append(own)
        return [agent_prompts.DEFAULT_LABEL] + sorted(found, key=str.lower)

    def _prompt_choice_sync(self):
        """Bring the editor's Prompt box up to date with the live setting and
        the prompts there are; a no-op with no editor open."""
        combo = getattr(self, "_prompt_combo", None)
        if combo is None:
            return
        try:
            if not combo.winfo_exists():
                return
            combo["values"] = self._prompt_choice_values()
            self._prompt_choice_var.set(agent_prompts.label(self._agent_prompt_own()))
        except tk.TclError:
            pass

    def _on_prompt_choice(self, event=None):
        picked = self._prompt_choice_var.get()
        self.agent_prompt_name = ("" if picked == agent_prompts.DEFAULT_LABEL else picked)
        self._prompt_choice_sync()

    def _prompt_build_choice(self, parent):
        """The Prompt label and box for the editor's row; returns the box
        (the Alt+J target)."""
        tk.Label(parent, text="Prompt", font=("Arial", 9)).pack(side=tk.LEFT, padx=(12, 4))
        self._prompt_choice_var = tk.StringVar(
            master=parent, value=agent_prompts.label(self._agent_prompt_own()))
        self._prompt_combo = ttk.Combobox(
            parent, textvariable=self._prompt_choice_var, state="readonly",
            font=("Arial", 9), width=22, values=self._prompt_choice_values())
        self._prompt_combo.pack(side=tk.LEFT)
        self._prompt_combo.bind("<<ComboboxSelected>>", self._on_prompt_choice)
        return self._prompt_combo

    def _prompt_ask_name(self, title, prompt, parent):
        """Ask for a new prompt's name: the name, or '' when none was given,
        it will not do, or there is one of that name (said in a message)."""
        typed = simpledialog.askstring(title, prompt, parent=parent)
        name = " ".join((typed or "").split())
        if not name:
            return ""
        problem = agent_prompts.name_problem(name)
        if not problem and self._agent_prompt_exists(name):
            problem = f"There is a system prompt named '{name}' already."
        if problem:
            messagebox.showwarning(title, problem, parent=parent)
            return ""
        return name

    # ── The System Prompts window ───────────────────────────────────────
    #
    # Every named prompt, and the built-in one to read and to copy from.
    # New starts from the built-in text, so a prompt keeps its rules — above
    # all that a question must go through user_prompt — unless they are
    # taken out on purpose. The folder is read again before every change:
    # another machine may have changed it. One window at a time (a second
    # press raises it), placed and remembered like the other persisted
    # windows (kind "prompts"); the text is edited in memory_mixin's text
    # dialog.

    def open_prompts_window(self):
        existing = getattr(self, "_prompts_window", None)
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
        self._prompts_window = win
        win.withdraw()      # hidden until its geometry is set
        win.title("System Prompts")
        if IS_WINDOWS:
            win.transient(parent)
        win.grid_columnconfigure(1, weight=1)
        win.grid_rowconfigure(1, weight=1)

        hint = tk.Label(
            win, text="The system prompt a run is sent before its instruction. An instruction "
                      "chooses one in the editor's Prompt box; without a choice it is sent "
                      "Default, the built-in one. A named prompt takes the built-in text's "
                      "place: the instruction's skills and memory are still added after it.",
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
        state = {"names": [], "shown": agent_prompts.DEFAULT}

        def body_of(name):
            """The prompt's text, or None when its file is gone."""
            if not name:
                return DEFAULT_SYSTEM_PROMPT
            try:
                return agent_prompts.read(self._agent_prompts_root(), name)
            except (OSError, ValueError):
                return None

        def show(name):
            state["shown"] = name
            used = agent_prompts.users(self._prompt_instructions(), name)
            body = body_of(name)
            if not name:
                used_label.config(text="Used by: every instruction that names no other"
                                       + (f" ({len(used)} now)" if used else ""))
                facts = (f"{agent_prompts.words(body)}.  Built in: it cannot be changed here. "
                         "Copy it to start a prompt of your own from it.")
            else:
                used_label.config(text="Used by: " + (", ".join(used) or "no instruction"))
                kept = len(agent_prompts.versions(self._agent_prompts_root(), name))
                facts = ((f"{agent_prompts.words(body)}."
                          + (f"  Earlier texts kept: {kept} (the versions folder)." if kept else ""))
                         if body is not None else
                         "Its file is gone: a run that names it uses the built-in prompt.")
            facts_label.config(text=facts)
            text.config(state="normal")
            text.delete("1.0", tk.END)
            text.insert("1.0", (body or "").strip())
            text.config(state="disabled")
            win.title(f"System Prompts — {agent_prompts.label(name)}")

        def reload(select=None):
            """Read what there is and show `select` (now: the one shown)."""
            if select is None:
                select = state["shown"]
            names = [agent_prompts.DEFAULT] + agent_prompts.names(self._agent_prompts_root())
            own = self._agent_prompt_own()
            if own and own.lower() not in (name.lower() for name in names):
                names.append(own)       # named by the instruction, its file gone
            state["names"] = names
            lowered = [name.lower() for name in names]
            index = lowered.index(select.lower()) if select.lower() in lowered else 0
            listbox.delete(0, tk.END)
            for name in names:
                listbox.insert(tk.END, agent_prompts.label(name))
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
            messagebox.showinfo("System Prompts", message, parent=win)

        def fail(error):
            messagebox.showerror("System Prompts", f"That could not be done: {error}", parent=win)

        def write(name, before, title):
            """Edit `before` in the text dialog and save it as `name`; True
            when it was saved."""
            after = self._memory_text_dialog(
                win, title, before,
                "A run of an instruction that names this prompt is sent this text as its "
                "system prompt, in place of the built-in one; the instruction's skills and "
                "memory are added after it. It takes effect at the next run.", editable=True)
            if after is None:
                return False
            if not after.strip():
                refuse("A system prompt cannot be empty.")
                return False
            try:
                agent_prompts.write(self._agent_prompts_root(), name, after)
            except (OSError, ValueError) as error:
                fail(error)
                return False
            return True

        def new(start=None):
            """A new prompt: from the built-in text, or (Copy) from the one
            shown."""
            name = self._prompt_ask_name(
                "New system prompt" if start is None else "Name of the copy",
                "Name of the system prompt (letters, digits, spaces, - and _).\n"
                "An instruction then chooses it in the editor's Prompt box.",
                parent=win)
            if not name:
                return
            before = DEFAULT_SYSTEM_PROMPT if start is None else start
            if write(name, before, f"System prompt '{name}'"):
                reload(name)
                self._prompt_choice_sync()

        def copy():
            body = body_of(state["shown"])
            if body is None:
                refuse("This prompt's file is gone: there is nothing to copy.")
                return
            new(start=body)

        def edit():
            name = state["shown"]
            if not name:
                refuse("The built-in prompt cannot be changed. Copy it, and choose the copy "
                       "in the instruction's Prompt box.")
                return
            body = body_of(name)
            if write(name, DEFAULT_SYSTEM_PROMPT if body is None else body,
                     f"System prompt '{name}'"):
                reload(name)
                self._prompt_choice_sync()

        def delete():
            name = state["shown"]
            if not name:
                refuse("The built-in prompt cannot be deleted.")
                return
            if body_of(name) is None:
                refuse("This prompt's file is gone already.")
                return
            used = agent_prompts.users(self._prompt_instructions(), name)
            after = (f"\n\n{', '.join(used)} will be sent the built-in prompt instead, with a "
                     "warning at each run, until another is chosen." if used else "")
            if not messagebox.askyesno(
                    "Delete system prompt",
                    f"Delete the system prompt '{name}'?{after}\n\nIt is removed from the "
                    "shared folder on every synced machine. This cannot be undone.",
                    icon="warning", default="no", parent=win):
                return
            try:
                agent_prompts.delete(self._agent_prompts_root(), name)
            except OSError as error:
                fail(error)
                return
            reload(agent_prompts.DEFAULT)
            self._prompt_choice_sync()

        new_btn = tk.Button(buttons, text="New", command=new, width=10)
        edit_btn = tk.Button(buttons, text="Edit", command=edit, width=10)
        copy_btn = tk.Button(buttons, text="Copy", command=copy, width=10)
        delete_btn = tk.Button(buttons, text="Delete", command=delete, width=10)
        for index, button in enumerate((new_btn, edit_btn, copy_btn, delete_btn)):
            button.pack(side=tk.LEFT, padx=(0 if index == 0 else 8, 0))

        def close(event=None):
            self._close_prompts_window(save_state=True)
            return "break"

        listbox.bind("<<ListboxSelect>>", on_select)
        listbox.bind("<Double-Button-1>", lambda e: edit())
        win.protocol("WM_DELETE_WINDOW", close)
        win.bind("<Escape>", close)     # nothing here is a draft: Escape closes
        bind_mnemonics(win, {"p": listbox, "r": text, "n": new_btn, "e": edit_btn,
                             "y": copy_btn, "d": delete_btn})
        self._prompts_reload = reload
        reload(self._agent_prompt_own())

        win.update_idletasks()
        self._place_window(win, "prompts", (900, 620), parent=parent, min_size=(480, 320))
        win.deiconify()
        listbox.focus_set()

    def _close_prompts_window(self, save_state=False):
        """Remember the window's geometry and destroy it; a no-op with none
        open. `save_state` writes the state file at once (its own [X])."""
        win = getattr(self, "_prompts_window", None)
        self._prompts_window = None
        self._prompts_reload = None
        if win is None:
            return
        try:
            if not win.winfo_exists():
                return
            self._remember_geometry("prompts", win)
            win.destroy()
        except tk.TclError:
            return
        if save_state:
            try:
                self._save_last_state()
            except Exception:
                pass
