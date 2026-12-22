import os
import json
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from myagent.constants import (
    IS_WINDOWS, INSTRUCTIONS_FILE, DEFAULT_INSTRUCTION, PROVIDERS,
    ADAPTIVE_MODE_VALUES, MONO_FONT,
    _HAS_DESKTOP, _HAS_MCP,
    _HAS_GOOGLE, _HAS_PROTONMAIL, _HAS_OUTLOOK, _HAS_EXCEL, _HAS_PHYSICAL,
    DEFAULT_MODEL, OPENAI_DEFAULT_MODEL,
    GEMINI_DEFAULT_MODEL, XAI_DEFAULT_MODEL, KIMI_DEFAULT_MODEL, OLLAMA_DEFAULT_MODEL,
)
from myagent import instruction_settings
from myagent.datapaths import absorb_conflict_forks, load_store, save_store, store_unreadable
from myagent.instruction_layout import file_page, normalize_section, renumber, rows, section_of
from myagent.keyboard import bind_mnemonics
from myagent.sectioned_list import (
    SectionedList, note_toggle, populate, refresh, row_of, section_for_new, select_row,
    selected_name, selected_row, theme_colors, tree_alive,
)
from myagent.ui_mixin import SMALL_BUTTON_FONT


class _UnreadableStore(dict):
    """The session-only stand-in _load_saved_instructions serves while the
    store file exists but cannot be read or parsed. It behaves like the store
    for reading, but _save_instructions_to_disk refuses to write it: every
    caller modifies the dict it was handed and saves it, which replaced the
    whole library with the stand-in plus one change (and OneDrive synced that
    to every machine) — against the documented "never overwritten"."""


class StoreUnreadableError(RuntimeError):
    """A save refused because the instruction store could not be read."""


class _EndOfRowButton(tk.Button):
    """The last button of a row packed side=LEFT — the editor's Safety button
    since 2026-12-02 — which is the one the packer cuts when the window is
    too narrow for the row. A button's text is centred, so a cut label loses
    both its ends ("ety (6 bypassed, 4 other-"). This one is anchored west
    while it is narrower than its label asks, so the cut takes the label's
    end ("Safety (6 bypassed, 4 oth"), and is centred again the moment the
    label fits: nothing changes where there is room.

    The anchor is looked at again on every change of the button's size
    (<Configure>) AND of its options: a longer label on a button that
    already has all the room the row has left changes no size, and so brings
    no event."""

    def __init__(self, master=None, **options):
        super().__init__(master, **options)
        self.bind("<Configure>", self._fit_label, add="+")

    def configure(self, cnf=None, **options):
        result = super().configure(cnf, **options)
        if options or isinstance(cnf, dict):    # a change, not a query
            self._fit_label()
        return result

    config = configure

    def _fit_label(self, _event=None):
        anchor = "w" if self.winfo_width() < self.winfo_reqwidth() else "center"
        if str(self.cget("anchor")) != anchor:
            super().configure(anchor=anchor)


class InstructionsMixin:

    # ── Agent Instruction Editor ────────────────────────────────────────

    def _load_saved_instructions(self):
        """Load instructions from disk. Each entry is {text: str, images: list}.
        Migrates old string-only entries automatically. load_store also runs
        the one-shot repo-root→OneDrive migration, so it must be called before
        any existence check; a file that exists but doesn't parse (possibly a
        half-synced cloud write) is served as a session-only Default WITHOUT
        overwriting the store — the next launch retries."""
        data = load_store(INSTRUCTIONS_FILE)
        if data:
            changed = absorb_conflict_forks(INSTRUCTIONS_FILE, data)
            # Migrate old format: {name: "text"} → {name: {text: "...", images: []}}
            for name, entry in list(data.items()):
                if isinstance(entry, str):
                    data[name] = {"text": entry, "images": []}
                    changed = True
                elif isinstance(entry, dict) and "images" not in entry:
                    entry["images"] = []
                    changed = True
            if changed:
                self._save_instructions_to_disk(data)
            return data
        instructions = {"Default": {"text": DEFAULT_INSTRUCTION, "images": []}}
        if not os.path.exists(INSTRUCTIONS_FILE):
            self._save_instructions_to_disk(instructions)
        elif store_unreadable(INSTRUCTIONS_FILE):
            # Not a store that is empty — one that cannot be read: marked, so
            # nothing built on this stand-in is ever saved over the file.
            return _UnreadableStore(instructions)
        return instructions

    def _save_instructions_to_disk(self, instructions):
        if isinstance(instructions, _UnreadableStore):
            msg = ("The instruction store could not be read, so this change was "
                   "NOT saved — saving would have replaced the whole library "
                   "with this session's stand-in. Fix or restore "
                   f"{os.path.basename(INSTRUCTIONS_FILE)} (OneDrive keeps its "
                   "earlier versions), then restart MyAgent.")
            queue_ = getattr(self, "queue", None)
            if queue_ is not None:
                queue_.put({"type": "warning", "content": f"⚠ {msg}\n"})
            if threading.current_thread() is threading.main_thread():
                try:   # an editor action: say so where the user is looking
                    messagebox.showerror("Instruction store unreadable", msg,
                                         parent=getattr(self, "instruction_editor_window", None))
                except tk.TclError:
                    pass
            raise StoreUnreadableError(msg)
        save_store(INSTRUCTIONS_FILE, instructions)

    def _store_model_fields(self):
        """The five model fields a write to the instruction store records: the
        stashed originals while a run is upgraded (model_upgrade_mixin), else
        the live values — an upgrade never reaches a store (the rule
        _save_last_state follows for the state file)."""
        kept = getattr(self, "_upgrade_original", None) or {}
        return {field: kept.get(field, getattr(self, field))
                for field in ("model", "thinking_enabled", "thinking_effort",
                              "thinking_budget", "thinking_mode")}

    def do_manage_instructions(self, params):
        """CRUD operations on the saved instruction library."""
        action = params.get("action", "")
        name = params.get("name", "")
        instructions = self._load_saved_instructions()

        if action == "list":
            if not instructions:
                return "No saved instructions."
            lines = []
            for n, entry in sorted(instructions.items()):
                provider = entry.get("provider", "Anthropic")
                model = entry.get("model", "")
                desktop = "desktop" if entry.get("desktop") else ""
                browser = "browser" if entry.get("browser") else ""
                excel = "excel" if entry.get("excel") else ""
                physical = "physical" if entry.get("physical") else ""
                meta = "meta" if entry.get("meta") else ""
                mcp = "mcp" if entry.get("mcp") else ""
                google = "google" if entry.get("google") else ""
                proton = "proton" if entry.get("proton") else ""
                outlook = "outlook" if entry.get("outlook") else ""
                convo = "convo" if entry.get("conversational") else ""
                flags = " ".join(f for f in [desktop, browser, excel, physical, meta, mcp, google,
                                             proton, outlook, convo] if f)
                preview = entry.get("text", "")[:100].replace("\n", " ")
                section = section_of(entry)     # "" = unfiled: no tag
                tag = f"  (section: {section})" if section else ""
                lines.append(f"• {n}  [{provider}/{model}]{' [' + flags + ']' if flags else ''}{tag}\n  {preview}...")
            return "\n".join(lines)

        if not name:
            return "Error: 'name' is required for this action."

        if action == "read":
            if name not in instructions:
                return f"Error: Instruction '{name}' not found."
            entry = instructions[name]
            info = {
                "name": name,
                "text": entry.get("text", ""),
                "notes": entry.get("notes", ""),
                "section": section_of(entry),   # "" = unfiled
                "desktop": entry.get("desktop", False),
                "browser": entry.get("browser", False),
                "excel": entry.get("excel", False),
                "physical": entry.get("physical", False),
                "meta": entry.get("meta", False),
                "mcp": entry.get("mcp", False),
                "google": entry.get("google", False),
                "proton": entry.get("proton", False),
                "outlook": entry.get("outlook", False),
                "conversational": entry.get("conversational", False),
                "dictation_auto_send": entry.get("dictation_auto_send", False),
                "announce_request": entry.get("announce_request", True),
                # hands_free, memory, memory_name (instruction_settings.py)
                **instruction_settings.of_entry(entry),
                "provider": entry.get("provider", "Anthropic"),
                "model": entry.get("model", ""),
                "temperature": entry.get("temperature", 1.0),
                "thinking_enabled": entry.get("thinking_enabled", False),
                "thinking_effort": entry.get("thinking_effort", "medium"),
                "thinking_budget": entry.get("thinking_budget", 8192),
                "thinking_mode": entry.get("thinking_mode", ""),
                "text_verbosity": entry.get("text_verbosity", "medium"),
                "fast_mode": entry.get("fast_mode", False),
                "upgrade_target": entry.get("upgrade_target"),
                "image_count": len(entry.get("images", [])),
                "skill_modes": entry.get("skill_modes", {}),
                "blocked_tools": entry.get("blocked_tools", []),
            }
            return json.dumps(info, indent=2)

        if action == "create":
            if name in instructions:
                return f"Error: Instruction '{name}' already exists. Use 'update' to modify it."
            text = params.get("text", "")
            if not text:
                return "Error: 'text' is required when creating an instruction."
            section = params.get("section")
            if section is not None and not isinstance(section, str):
                return self._SECTION_TYPE_ERROR
            # Hands-free and Memory: checked before anything is written (a
            # memory's name becomes a folder's), defaults for what is not given.
            run_settings, problem = instruction_settings.from_params(params)
            problem = problem or self._named_prompt_problem(run_settings)
            if problem:
                return problem
            # The model settings the call names (2026-12-03). Until then
            # create took the nine keys and dropped them without a word — the
            # schema said "create inherits current" — so a run that asked for
            # a Haiku instruction from a Sonnet run got a Sonnet one and
            # tested on the wrong model. Given ones now win over this run's,
            # checked first: nothing is written for a call that cannot be
            # honoured as it stands.
            given = self._given_model_fields(params)
            problem = self._given_model_problem(given)
            if problem:
                return problem
            entry = {
                "text": text,
                "notes": params.get("notes") or "",
                "images": [],
                "desktop": params.get("desktop", False),
                "browser": params.get("browser", False),
                "excel": params.get("excel", False),
                "physical": params.get("physical", False),
                "meta": params.get("meta", False),
                "mcp": params.get("mcp", False),
                "google": params.get("google", False),
                "proton": params.get("proton", False),
                "outlook": params.get("outlook", False),
                "conversational": params.get("conversational", False),
                "dictation_auto_send": params.get("dictation_auto_send", False),
                "announce_request": params.get("announce_request", True),
                **{**instruction_settings.DEFAULTS, **run_settings},
                "provider": self.provider,
                # (the instruction's model, never a Model upgrade's)
                **self._store_model_fields(),
                "temperature": self.temperature,
                "text_verbosity": self.text_verbosity,
                "fast_mode": self.fast_mode,
                # None (absent) = the provider default (model_upgrade_mixin).
                "upgrade_target": self._upgrade_sanitize_target(
                    params.get("upgrade_target"), self.provider),
                "skill_modes": params.get("skill_modes",
                               {sn: sd["mode"] for sn, sd in self.skills.items()}),
                "disabled_confirm_patterns": sorted(self._disabled_confirm_patterns),
                "blocked_tools": sorted(params["blocked_tools"])
                                 if params.get("blocked_tools") is not None
                                 else sorted(getattr(self, "_blocked_tools", [])),
            }
            # What the call gave, over this run's — stored as update stores
            # it — and the upgrade target looked at again for the provider
            # the ENTRY has (it was read for this run's above).
            entry.update(given)
            if "provider" in given:
                entry["upgrade_target"] = self._upgrade_sanitize_target(
                    params.get("upgrade_target"), entry["provider"])
            instructions[name] = entry
            # Filing (2026-10-31): the list's own rule — the section's last
            # page, every page renumbered — so the tool and the editor's
            # Section… prompt leave the same layout behind.
            if section is not None:
                file_page(instructions, name, section)
            self._save_instructions_to_disk(instructions)
            self._post_instruction_ui_refresh(instructions)
            return (f"Instruction '{name}' created successfully."
                    + self._filing_note(section)
                    + self._model_note(entry, given))

        if action == "update":
            if name not in instructions:
                return f"Error: Instruction '{name}' not found. Use 'create' to add it."
            updatable = ("text", "notes", "desktop", "browser", "excel", "physical", "meta", "mcp", "google",
                         "proton", "outlook", "conversational", "dictation_auto_send", "upgrade_target",
                         "announce_request",
                         "skill_modes", "provider", "model",
                         "temperature", "thinking_enabled", "thinking_effort",
                         "thinking_budget", "thinking_mode", "text_verbosity",
                         "fast_mode", "blocked_tools", "section") + instruction_settings.KEYS
            if all(params.get(k) is None for k in updatable):
                # Built from `updatable` itself, so it can never again name
                # fewer fields than update accepts.
                return ("Error: At least one of "
                        + ", ".join(f"'{k}'" for k in updatable)
                        + " must be provided for update.")
            run_settings, problem = instruction_settings.from_params(params)
            problem = problem or self._named_prompt_problem(run_settings)
            if problem:
                return problem      # nothing written: checked before the entry is touched
            entry = instructions[name]
            entry.update(run_settings)
            for key in ("text", "notes", "desktop", "browser", "excel", "physical", "meta", "mcp", "google",
                        "proton", "outlook", "conversational", "dictation_auto_send", "announce_request",
                        "provider",
                        "model", "temperature",
                        "thinking_enabled", "thinking_effort",
                        "thinking_budget", "thinking_mode", "text_verbosity",
                        "fast_mode", "blocked_tools"):
                val = params.get(key)
                if val is not None:
                    if key == "thinking_mode" and isinstance(val, str):
                        val = val.lower()   # the stored form ("Max" -> "max"), as the schema says
                    entry[key] = sorted(val) if key == "blocked_tools" else val
            skill_modes = params.get("skill_modes")
            if skill_modes is not None:
                existing = entry.get("skill_modes", {})
                existing.update(skill_modes)
                entry["skill_modes"] = existing
            upgrade = params.get("upgrade_target")
            if upgrade is not None:
                # For the entry's provider — the updated one, when the same
                # call changes it (the loop above ran first).
                entry["upgrade_target"] = self._upgrade_sanitize_target(
                    upgrade, entry.get("provider", "Anthropic"))
            section = params.get("section")
            if section is not None:
                if not isinstance(section, str):
                    return self._SECTION_TYPE_ERROR
                file_page(instructions, name, section)
            self._save_instructions_to_disk(instructions)
            self._post_instruction_ui_refresh(instructions)
            if name == self.agent_instruction_name:
                return (f"Instruction '{name}' updated on disk. Changes will take effect "
                        "next time it is loaded." + self._filing_note(section))
            return f"Instruction '{name}' updated successfully." + self._filing_note(section)

        if action == "delete":
            if name not in instructions:
                return f"Error: Instruction '{name}' not found."
            del instructions[name]
            self._save_instructions_to_disk(instructions)
            self._post_instruction_ui_refresh(instructions)
            if self.agent_instruction_name == name:
                self.agent_instruction_name = ""
            return f"Instruction '{name}' deleted."

        return f"Error: Unknown action '{action}'."

    _SECTION_TYPE_ERROR = ("Error: 'section' must be a string — the section name to file "
                           "under, '' or 'Unfiled' to unfile.")

    @staticmethod
    def _filing_note(section):
        """The sentence a create / update's reply ends with when the call
        named a section: where the page now is. '' when it named none."""
        if section is None:
            return ""
        section = normalize_section(section)
        return f" Filed under '{section}'." if section else " Unfiled."

    # An entry's model settings, in the order the store keeps them.
    _MODEL_KEYS = ("provider", "model", "temperature", "thinking_enabled", "thinking_effort",
                   "thinking_budget", "thinking_mode", "text_verbosity", "fast_mode")

    @classmethod
    def _given_model_fields(cls, params):
        """The model settings a manage_instructions call names (a key that is
        absent or null names nothing), as the store keeps them: the thinking
        mode lower-cased ("Max" -> "max"), as update stores it."""
        given = {}
        for key in cls._MODEL_KEYS:
            value = params.get(key)
            if value is None:
                continue
            if key == "thinking_mode" and isinstance(value, str):
                value = value.lower()
            given[key] = value
        return given

    def _given_model_problem(self, given):
        """Why create cannot store the model settings it was given, or None.
        Only what would leave an entry that does not mean what the call said:
        a provider MyAgent does not have, a model that is not a name, and
        another provider's name with no model — the model would then be this
        run's, which that provider does not serve, and a run of the new
        instruction would quietly get the provider's default instead (the
        fallback of _restore_model_params). The other seven are stored as
        given, as update stores them."""
        provider = given.get("provider")
        if provider is not None and provider not in PROVIDERS:
            return (f"Error: Unknown provider '{provider}'. Valid providers: "
                    + ", ".join(PROVIDERS) + ". Nothing was created.")
        model = given.get("model")
        if model is not None and not (isinstance(model, str) and model.strip()):
            return ("Error: 'model' must be a model name (omit it to use this run's). "
                    "Nothing was created.")
        if provider is not None and provider != self.provider and model is None:
            return (f"Error: 'model' is required with provider '{provider}': this run is on "
                    f"{self.provider}, and its model ({self._store_model_fields()['model']}) "
                    f"is not one of {provider}'s. Nothing was created.")
        return None

    @classmethod
    def _model_note(cls, entry, given):
        """The sentence a create's reply ends with when the call named model
        settings: the provider and model the new instruction has, which of
        the nine settings were given and which are this run's — one of them
        can be right for this run's model and wrong for the new one (a
        thinking mode, mostly), and the caller should see it was not set.
        '' for a call that named none: the reply is what it always was."""
        if not given:
            return ""
        note = (f" Model settings: {entry['provider']} / {entry['model']} — "
                f"{', '.join(given)} as given")
        rest = [key for key in cls._MODEL_KEYS if key not in given]
        if rest:
            note += f"; {', '.join(rest)} from this run"
        return note + "."

    def _post_instruction_ui_refresh(self, instructions):
        """A tool-driven store change (manage_instructions create / update /
        delete) reaching an open Instruction Editor's list — on the Tk thread,
        since the tool runs on the worker; the skills tool's
        _post_skill_ui_refresh twin (2026-10-31; until then the open list went
        stale on every tool change). Nothing to do on a host without a root
        (a bare test host); _refresh_instruction_list itself does nothing
        while no editor is open."""
        root = getattr(self, "root", None)
        if root is None:
            return
        root.after(0, lambda: self._refresh_instruction_list(instructions))

    def open_instruction_editor(self):
        if self.instruction_editor_window and self.instruction_editor_window.winfo_exists():
            self.instruction_editor_window.lift()
            return

        win = tk.Toplevel(self.root)
        win.withdraw()  # Hide until geometry is set
        win.title("Instruction Editor")
        if IS_WINDOWS:
            win.transient(self.root)
        win.protocol("WM_DELETE_WINDOW", lambda: self._on_editor_close(win))
        self.instruction_editor_window = win

        # Row 0: Save row
        tk.Label(win, text="Instruction", font=("Arial", 10)).grid(
            row=0, column=0, padx=(10, 5), pady=(10, 5), sticky="w"
        )
        self._instr_name_entry = tk.Entry(win, font=("Arial", 10), width=30)
        self._instr_name_entry.grid(row=0, column=1, padx=5, pady=(10, 5), sticky="ew")

        save_btn = tk.Button(win, text="SAVE", command=self._save_instruction, width=6,
                             font=SMALL_BUTTON_FONT)
        save_btn.grid(row=0, column=2, padx=5, pady=(10, 5))
        delete_btn = tk.Button(win, text="DELETE", command=self._delete_instruction, width=7,
                               font=SMALL_BUTTON_FONT)
        delete_btn.grid(row=0, column=3, padx=5, pady=(10, 5))
        clear_btn = tk.Button(win, text="CLEAR", command=self._clear_instruction_editor, width=6,
                              font=SMALL_BUTTON_FONT)
        clear_btn.grid(row=0, column=4, padx=5, pady=(10, 5))
        # Apply ends the row (since 2026-09-11 — the Load Instruction row it
        # used to share with the old combobox became the list beside the text)
        _apply_btn = tk.Button(
            win, text="Apply", command=self._apply_instruction, width=6,
            font=SMALL_BUTTON_FONT,
        )
        _apply_btn.grid(row=0, column=5, padx=(5, 10), pady=(10, 5))

        # Row 1: Model / provider controls
        model_frame = tk.Frame(win)
        model_frame.grid(row=1, column=0, columnspan=6, sticky="ew", padx=10, pady=(5, 0))

        available_providers = [p for p in PROVIDERS
                               if (p == "Anthropic" and self._has_anthropic)
                               or (p == "OpenAI" and self._has_openai)
                               or (p == "Google" and self._has_gemini)
                               or (p == "xAI" and self._has_xai)
                               or (p == "Moonshot" and self._has_kimi)
                               or (p == "Ollama" and self._has_ollama)]
        self._provider_combo = ttk.Combobox(
            model_frame, textvariable=self._provider_var, state="readonly",
            font=("Arial", 9), width=10, values=available_providers,
        )
        self._provider_combo.pack(side=tk.LEFT, padx=(0, 10))
        self._provider_combo.bind("<<ComboboxSelected>>", self._on_provider_changed)

        tk.Label(model_frame, text="Model", font=("Arial", 10)).pack(side=tk.LEFT, padx=(0, 5))
        display_names = [self._get_display_name(mid) for mid in self._model_id_list]
        self._model_combo = ttk.Combobox(
            model_frame, textvariable=self._model_var, state="readonly",
            font=("Arial", 9), width=28
        )
        self._model_combo["values"] = display_names
        self._model_combo.pack(side=tk.LEFT, padx=(0, 10))
        self._model_combo.bind("<<ComboboxSelected>>", self._on_model_selected)

        self._temp_label = tk.Label(model_frame, text="Temp", font=("Arial", 10))
        self._temp_label.pack(side=tk.LEFT, padx=(10, 5))
        self._temp_spin = tk.Spinbox(
            model_frame, textvariable=self._temp_var,
            from_=0.0, to=1.0, increment=0.1,
            width=5, font=("Arial", 10), format="%.1f",
            command=self._on_temp_changed,
        )
        self._temp_spin.pack(side=tk.LEFT, padx=(0, 10))
        self._temp_spin.bind("<Return>", lambda e: self._on_temp_changed())
        self._temp_spin.bind("<FocusOut>", lambda e: self._on_temp_changed())

        self._thinking_check = tk.Checkbutton(
            model_frame, text="Thinking", variable=self._thinking_var,
            font=("Arial", 10), command=self._on_thinking_toggled,
        )
        self._thinking_check.pack(side=tk.LEFT, padx=(10, 2))

        self._thinking_strength_combo = ttk.Combobox(
            model_frame, textvariable=self._thinking_strength_var, state="disabled",
            font=("Arial", 9), width=6,
        )
        self._thinking_strength_combo.pack(side=tk.LEFT, padx=(0, 10))
        self._thinking_strength_combo.bind("<<ComboboxSelected>>", lambda e: self._on_thinking_strength_changed())

        # Adaptive thinking mode combobox (replaces checkbox + strength for adaptive models)
        self._thinking_mode_label = tk.Label(model_frame, text="Thinking", font=("Arial", 10))
        self._thinking_mode_label.pack(side=tk.LEFT, padx=(10, 5))
        self._thinking_mode_combo = ttk.Combobox(
            model_frame, textvariable=self._thinking_mode_var, state="readonly",
            font=("Arial", 9), width=8,
        )
        self._thinking_mode_combo["values"] = ADAPTIVE_MODE_VALUES
        self._thinking_mode_combo.pack(side=tk.LEFT, padx=(0, 10))
        self._thinking_mode_combo.bind("<<ComboboxSelected>>", lambda e: self._on_thinking_mode_changed())

        # Text verbosity combobox (gpt-5 family only)
        self._verbosity_label = tk.Label(model_frame, text="Verbosity", font=("Arial", 10))
        self._verbosity_label.pack(side=tk.LEFT, padx=(10, 5))
        self._verbosity_combo = ttk.Combobox(
            model_frame, textvariable=self._text_verbosity_var, state="readonly",
            font=("Arial", 9), width=7, values=["Low", "Medium", "High"],
        )
        self._verbosity_combo.pack(side=tk.LEFT, padx=(0, 10))
        self._verbosity_combo.bind("<<ComboboxSelected>>", lambda e: self._on_verbosity_changed())

        # Fast mode checkbox (Anthropic Fable 5.2 and Opus 5 / 5.5 — not Opus
        # 4.8 since 2026-12-04, never Opus 5.6: speed="fast", 2.5x output
        # speed at 2x price). Created last of the
        # model-param widgets so Tab reaches it after the combos; packed only
        # for a fast-capable model by _on_model_selected.
        self._fast_check = tk.Checkbutton(
            model_frame, text="Fast", variable=self._fast_var,
            font=("Arial", 10), command=self._on_fast_toggled,
        )
        self._fast_check.pack(side=tk.LEFT, padx=(10, 0))

        # Sync adaptive thinking mode var from state before applying widget states
        self._fast_var.set(bool(getattr(self, "fast_mode", False)))
        if self.thinking_mode == "off":
            self._thinking_mode_var.set("Off")
        elif self.thinking_mode == "none":
            self._thinking_mode_var.set("None")
        else:
            self._thinking_mode_var.set(self.thinking_mode.capitalize())

        # Apply current thinking/temp widget states
        self._on_model_selected()

        # Row 2: Tool toggle checkboxes
        checks_frame = tk.Frame(win)
        checks_frame.grid(row=2, column=0, columnspan=6, sticky="ew", padx=10, pady=(5, 0))

        self._editor_desktop = tk.BooleanVar(value=self.desktop_enabled.get() if _HAS_DESKTOP else False)
        self._editor_browser = tk.BooleanVar(value=self.browser_enabled.get())
        self._editor_excel = tk.BooleanVar(value=self.excel_enabled.get() if _HAS_EXCEL else False)
        self._editor_physical = tk.BooleanVar(value=self.physical_enabled.get() if _HAS_PHYSICAL else False)
        self._editor_meta = tk.BooleanVar(value=self.meta_enabled.get())
        self._editor_mcp = tk.BooleanVar(value=self.mcp_enabled.get() if _HAS_MCP else False)
        self._editor_google = tk.BooleanVar(value=self.google_enabled.get() if _HAS_GOOGLE else False)
        self._editor_proton = tk.BooleanVar(value=self.proton_enabled.get() if _HAS_PROTONMAIL else False)
        self._editor_outlook = tk.BooleanVar(value=self.outlook_enabled.get() if _HAS_OUTLOOK else False)
        self._editor_conversational = tk.BooleanVar(value=self.conversational_enabled.get())
        _desktop_cb = tk.Checkbutton(
            checks_frame, text="Desktop", variable=self._editor_desktop,
            font=("Arial", 9),
        )
        _desktop_cb.pack(side=tk.LEFT, padx=(0, 5))
        if not _HAS_DESKTOP:
            _desktop_cb.config(state=tk.DISABLED)
        tk.Checkbutton(
            checks_frame, text="Browser", variable=self._editor_browser,
            font=("Arial", 9),
        ).pack(side=tk.LEFT, padx=(5, 0))
        _excel_cb = tk.Checkbutton(
            checks_frame, text="Excel", variable=self._editor_excel,
            font=("Arial", 9),
        )
        _excel_cb.pack(side=tk.LEFT, padx=(5, 0))
        if not _HAS_EXCEL:
            _excel_cb.config(state=tk.DISABLED)
        _physical_cb = tk.Checkbutton(
            checks_frame, text="Physical", variable=self._editor_physical,
            font=("Arial", 9),
        )
        _physical_cb.pack(side=tk.LEFT, padx=(5, 0))
        if not _HAS_PHYSICAL:
            _physical_cb.config(state=tk.DISABLED)
        tk.Checkbutton(
            checks_frame, text="Meta", variable=self._editor_meta,
            font=("Arial", 9),
        ).pack(side=tk.LEFT, padx=(5, 0))
        _mcp_cb = tk.Checkbutton(
            checks_frame, text="MCP", variable=self._editor_mcp,
            font=("Arial", 9),
        )
        _mcp_cb.pack(side=tk.LEFT, padx=(5, 0))
        if not _HAS_MCP:
            _mcp_cb.config(state=tk.DISABLED)
        _google_cb = tk.Checkbutton(
            checks_frame, text="Gmail", variable=self._editor_google,
            font=("Arial", 9),
        )
        _google_cb.pack(side=tk.LEFT, padx=(5, 0))
        if not _HAS_GOOGLE:
            _google_cb.config(state=tk.DISABLED)
        _proton_cb = tk.Checkbutton(
            checks_frame, text="IMAP", variable=self._editor_proton,
            font=("Arial", 9),
        )
        _proton_cb.pack(side=tk.LEFT, padx=(5, 0))
        if not _HAS_PROTONMAIL:
            _proton_cb.config(state=tk.DISABLED)
        _outlook_cb = tk.Checkbutton(
            checks_frame, text="Outlook", variable=self._editor_outlook,
            font=("Arial", 9),
        )
        _outlook_cb.pack(side=tk.LEFT, padx=(5, 0))
        if not _HAS_OUTLOOK:
            _outlook_cb.config(state=tk.DISABLED)
        tk.Checkbutton(
            checks_frame, text="Convo", variable=self._editor_conversational,
            font=("Arial", 9),
        ).pack(side=tk.LEFT, padx=(5, 0))

        # Row 3 (2026-11-03, the user's request): the Agent Request dialog's
        # two per-instruction boxes, moved here from the dialog's Mike row
        # onto a row of their own under the tool toggles — Auto-send (a
        # dictated reply is sent the moment its transcript lands) and
        # Announce (the dialog speaks its cue and reminders). Bound to the
        # LIVE variables like the model params, not to editor drafts: a tick
        # takes effect for the session at once, SAVE / Apply carry it into
        # the entry, a page selection sets it from the page, and [X] after
        # a browse puts the applied values back (_editor_discard_env).
        # Created after the tool toggles, so Tab reaches them next — the
        # Notes button first, at the row's left (2026-11-03, the user's
        # request; right of Safety on the button row from 2026-10-30).
        dialog_frame = tk.Frame(win)
        dialog_frame.grid(row=3, column=0, columnspan=6, sticky="ew", padx=10, pady=(5, 0))
        # Notes (2026-10-20; its own dialog since 2026-10-30, the user's
        # request): the button opens the Notes dialog over the instruction's
        # notes draft — general information about the instruction, stored in
        # its entry as "notes", never sent to the model. The draft itself
        # lives in _instr_notes_text while the dialog is closed (see
        # _notes_draft); until 2026-10-30 it was a three-row box over the
        # instruction text.
        self._notes_button = tk.Button(
            dialog_frame, text="Notes", command=self._open_notes_dialog, padx=10,
            font=SMALL_BUTTON_FONT,
        )
        self._notes_button.pack(side=tk.LEFT, padx=(0, 10))
        auto_send_cb = tk.Checkbutton(
            dialog_frame, text="Auto-send", variable=self.dictation_auto_send,
            font=("Arial", 9),
        )
        auto_send_cb.pack(side=tk.LEFT)
        announce_cb = tk.Checkbutton(
            dialog_frame, text="Announce", variable=self.announce_request,
            font=("Arial", 9),
        )
        announce_cb.pack(side=tk.LEFT, padx=(5, 0))
        # Hands-free and Memory (2026-11-29, from the robot), on the same
        # row and bound to live state the same way. Hands-free: the Agent
        # Request dialog listens while it waits, and what is said is sent as
        # the reply (the dialog's listening ear). Memory: which memory the
        # instruction's runs are told and add to — Off, the shared one, a
        # named one, or a new name (memory_mixin builds and syncs the box).
        hands_free_cb = tk.Checkbutton(
            dialog_frame, text="Hands-free", variable=self.hands_free,
            font=("Arial", 9),
        )
        hands_free_cb.pack(side=tk.LEFT, padx=(5, 0))
        memory_combo = self._memory_build_choice(dialog_frame)
        # The system prompt (2026-11-30): which one the instruction's runs
        # are sent — Default (the built-in one) or a named one of the
        # owner's (prompt_mixin builds and syncs the box; the Prompts button
        # below opens the window they are written in).
        prompt_combo = self._prompt_build_choice(dialog_frame)

        # Row 4: Attach Images, Remove Selected, Skills, Memories, Prompts,
        # Safety — one row of buttons, 10 px apart (Notes left it for row 3
        # on 2026-11-03; Safety went from between Skills and Memories to the
        # row's end on 2026-12-02). The two image buttons opened the row below
        # until 2026-10-23 (stacked at its left, the Agent Request dialog's
        # layout, then side by side); they are created first, ahead of
        # Skills, because Tab order is creation order and they now lead.
        buttons_frame = tk.Frame(win)
        buttons_frame.grid(row=4, column=0, columnspan=6, sticky="ew", padx=10, pady=(5, 0))

        attach_btn = tk.Button(
            buttons_frame, text="Attach Images", command=self.attach_image, width=15,
            font=SMALL_BUTTON_FONT,
        )
        attach_btn.pack(side=tk.LEFT, padx=(0, 5))
        remove_btn = tk.Button(
            buttons_frame, text="Remove Selected", command=self._remove_selected_images, width=15,
            font=SMALL_BUTTON_FONT,
        )
        remove_btn.pack(side=tk.LEFT, padx=(5, 5))

        self.skills_button = tk.Button(
            buttons_frame, text="Skills", command=self.open_skills_editor, width=15,
            font=SMALL_BUTTON_FONT,   # Attach Images' width (2026-10-23), one height
        )
        self.skills_button.pack(side=tk.LEFT, padx=(5, 5))
        self._update_skills_button()

        # Memories (2026-11-29): the window over what the instructions
        # remember — every memory, not this instruction's alone — where a
        # memory's text is corrected, copied, rolled back and deleted
        # (memory_mixin.open_memories_window). Created after Skills, so Tab
        # reaches it next.
        memories_btn = tk.Button(
            buttons_frame, text="Memories", command=self.open_memories_window, padx=10,
            font=SMALL_BUTTON_FONT,
        )
        memories_btn.pack(side=tk.LEFT, padx=(5, 5))
        # Prompts (2026-11-30): the window the named system prompts are
        # written in (prompt_mixin.open_prompts_window) — all of them, not
        # this instruction's alone. After Memories on the row and in the Tab
        # order.
        prompts_btn = tk.Button(
            buttons_frame, text="Prompts", command=self.open_prompts_window, padx=10,
            font=SMALL_BUTTON_FONT,
        )
        prompts_btn.pack(side=tk.LEFT, padx=(5, 5))

        # Safety ends the row since 2026-12-02 (the user's request; it stood
        # between Skills and Memories until then): packed last, so it is the
        # rightmost button, and created last, so it is the row's last Tab
        # stop. Its width is the one on the row that changes — the label
        # grows to "Safety (2 bypassed, 1 other-OS)" and, unlike Skills, the
        # button has no fixed width — and at the row's end that moves no
        # other button. The last button is also the one the packer cuts
        # when the editor is too narrow for the row (with that label the row
        # asks for 1,056 px of editor at 150 % display scaling; the default
        # is 960), which is why it is an _EndOfRowButton: cut, it keeps the
        # label's beginning in view.
        self.ps_safety_button = _EndOfRowButton(
            buttons_frame, text="Safety", command=self._open_ps_safety_dialog, padx=10,
            font=SMALL_BUTTON_FONT,
        )
        self.ps_safety_button.pack(side=tk.LEFT, padx=(5, 5))
        self._update_ps_safety_button()

        # Row 5: the bottom row (since 2026-09-10) and the only weighted one,
        # so resizing the window grows it alone. Since 2026-09-11 it is a
        # two-pane split — the Instructions list on the left (sections
        # and their pages, OneNote-style; the model is instruction_layout.py),
        # the instruction text on the right — with a draggable sash whose
        # position is remembered per instance (agent_state.json). The list is
        # built first and the text last, so Tab traversal runs list → ▲ → ▼ →
        # Section… → text, and the text stays the editor's last stop.
        paned = tk.PanedWindow(win, orient=tk.HORIZONTAL, sashwidth=5,
                               sashrelief="raised", bd=0)
        paned.grid(row=5, column=0, columnspan=6, sticky="nsew", padx=10, pady=(5, 10))
        self._instr_list_pane = list_pane = tk.Frame(paned)
        text_pane = tk.Frame(paned)
        paned.add(list_pane, width=getattr(self, "_instr_list_width", None) or 230,
                  minsize=150)
        paned.add(text_pane, minsize=200)   # the stretchy pane (Tk stretches the last)

        # The list pane's first row (2026-10-23) is the attached-images
        # list, which the sash divides with the Instructions list below it —
        # as wide as the list, scrollbar included, whatever the sash
        # position. Before that day the images list was the window's own row
        # at the full width. The text pane holds the instruction text alone
        # since 2026-10-30: the three-row Notes box that stood over it from
        # 2026-10-20 (its row and the images row held to one height, so the
        # INSTRUCTIONS band and the text started level) became the Notes
        # dialog, opened by the Notes button on the row above. The images
        # list is created first: Tab order is creation order, and it runs
        # image list → Instructions list → ▲ → ▼ → Section… → text, the text
        # the editor's last stop.
        list_pane.grid_rowconfigure(1, weight=1)
        list_pane.grid_columnconfigure(0, weight=1)
        img_frame = tk.Frame(list_pane)
        img_frame.grid(row=0, column=0, sticky="nsew", pady=(0, 4))
        img_frame.grid_rowconfigure(0, weight=1)
        img_frame.grid_columnconfigure(0, weight=1)
        self._instr_image_listbox = tk.Listbox(
            img_frame, height=3, font=("Arial", 9), foreground="#6a1b9a",
            selectmode=tk.EXTENDED, exportselection=False,
        )
        self._instr_image_listbox.grid(row=0, column=0, sticky="nsew")
        img_list_scrollbar = tk.Scrollbar(img_frame, command=self._instr_image_listbox.yview)
        img_list_scrollbar.grid(row=0, column=1, sticky="ns")
        self._instr_image_listbox.config(yscrollcommand=img_list_scrollbar.set)
        list_frame = tk.Frame(list_pane)
        list_frame.grid(row=1, column=0, sticky="nsew")
        self._build_instruction_list(list_frame)

        text_pane.grid_rowconfigure(0, weight=1)
        text_pane.grid_columnconfigure(0, weight=1)
        self._instr_text = tk.Text(text_pane, wrap=tk.WORD, font=(MONO_FONT, 10))
        self._instr_text.grid(row=0, column=0, sticky="nsew")
        instr_scrollbar = tk.Scrollbar(text_pane, command=self._instr_text.yview)
        instr_scrollbar.grid(row=0, column=1, sticky="ns")
        self._instr_text.config(yscrollcommand=instr_scrollbar.set)
        # Ctrl+V with an image on the clipboard attaches it (text pastes normally)
        self._instr_text.bind("<Control-v>", self._on_editor_paste_image)
        self._instr_text.bind("<Control-V>", self._on_editor_paste_image)
        if not IS_WINDOWS:
            self._instr_text.bind("<Command-v>", self._on_editor_paste_image)

        # Grid weights
        win.grid_columnconfigure(1, weight=1)
        win.grid_rowconfigure(5, weight=1)

        # Keyboard operation (myagent/keyboard.py): Alt+letter for every
        # button and field (the letters are tabled in the README — nothing is
        # underlined), Ctrl+S = SAVE, Ctrl+Enter = Apply (also from inside
        # the text, where plain Enter is a newline). Escape / Ctrl+Tab leave
        # the text area (class binding); the editor never closes on Escape,
        # since closing discards the draft. The list's own keys (Enter,
        # Alt+Up / Alt+Down) are bound in _build_instruction_list.
        bind_mnemonics(win, {
            "s": save_btn, "d": delete_btn, "c": clear_btn, "a": _apply_btn,
            "n": self._instr_name_entry,
            "l": self._instr_tree,
            "t": self._instr_section_btn,
            "m": self._model_combo,
            "p": self._provider_combo,
            "k": self.skills_button, "f": self.ps_safety_button,
            "i": attach_btn, "r": remove_btn,
            "o": self._notes_button,
            "u": auto_send_cb, "b": announce_cb,     # the dialog's boxes (2026-11-03)
            "h": hands_free_cb,                      # Hands-free (2026-11-29)
            "y": memory_combo, "g": memories_btn,    # the Memory box, the Memories window
            # (g, not w: on the Mac the letters are Cmd+letter, and Cmd+W is Close)
            # The Prompt box (2026-11-30). The Prompts button beside Memories
            # has no letter — j was the last one free of a Mac Cmd shortcut
            # (q, v, w, x, z are Quit, Paste, Close, Cut, Undo) — and is the
            # Tab stop after Memories.
            "j": prompt_combo,
            "e": self._instr_text,
        })

        def _save_key(event):
            self._save_instruction()
            return "break"

        def _apply_key(event):
            self._apply_instruction()
            return "break"

        win.bind("<Control-s>", _save_key)
        for widget in (win, self._instr_text):
            widget.bind("<Control-Return>", _apply_key)
            widget.bind("<Control-KP_Enter>", _apply_key)

        # Work on a copy of images so closing without Apply discards changes
        self._editor_images = list(self.pending_images)

        # Load current instruction into editor: the LIVE text (it can differ
        # from the saved one after an Apply), with its row selected in the
        # list — a selection the list must not answer by reloading the disk
        # copy, which is what _instr_shown_name guards (see
        # _on_instruction_selected).
        self._instr_text.insert("1.0", self.agent_instruction)
        self._set_notes_draft(getattr(self, "agent_instruction_notes", "") or "")
        self._instr_shown_name = self.agent_instruction_name
        if self.agent_instruction_name:
            self._instr_name_entry.insert(0, self.agent_instruction_name)
        self._refresh_instruction_list(select=("page", self.agent_instruction_name))
        self._refresh_image_listbox()

        # Restore geometry AFTER all content is laid out, then show
        win.update_idletasks()
        # 960 wide: the ten tool toggles need 904 px at 150 % display scaling
        # (measured 2026-09-21, when Physical became the tenth)
        self._place_window(win, "editor", (960, 640), min_size=(400, 300))
        win.deiconify()
        # The list could not scroll to its selection before it had a size
        win.update_idletasks()
        self._select_instruction_row(self._selected_instruction_row())
        # Initial focus: the text area, cursor at the end of the instruction
        self._instr_text.mark_set("insert", "end-1c")
        self._instr_text.focus_set()
        # The environment [X] goes back to if a page selection replaces it
        self._editor_mark_env()

    # ── [X] discards what a page selection brought in ─────────────────────
    #
    # Selecting a page applies its environment-level settings at once — they
    # are live state, not draft (the model widgets ARE the live model). [X]
    # discards the draft, so it puts those settings back too; without that,
    # the browsed page's model, skill modes, Safety bypasses, blocklist,
    # Auto-send tick and upgrade model stayed live under the applied
    # instruction's name and text, and the close saved the mix.

    def _editor_env_snapshot(self):
        """The environment-level settings a page selection (or CLEAR) replaces,
        shaped like a state-file entry so _restore_model_params(...,
        state_file=True) takes them back quietly. The model fields are the
        stashed originals while a run is upgraded (_store_model_fields)."""
        fields = self._store_model_fields()
        return {
            "provider": self.provider,
            "last_model": fields["model"],
            "thinking_enabled": fields["thinking_enabled"],
            "thinking_effort": fields["thinking_effort"],
            "thinking_budget": fields["thinking_budget"],
            "thinking_mode": fields["thinking_mode"],
            "temperature": self.temperature,
            "text_verbosity": self.text_verbosity,
            "fast_mode": bool(self.fast_mode),
            "skill_modes": {sn: sk.get("mode", "disabled")
                            for sn, sk in self.skills.items()},
            "disabled_confirm_patterns": sorted(self._disabled_confirm_patterns),
            "blocked_tools": sorted(getattr(self, "_blocked_tools", set())),
            "dictation_auto_send": bool(self.dictation_auto_send.get()),
            "announce_request": bool(self.announce_request.get()),
            **instruction_settings.of_host(self),   # hands_free, memory, memory_name
            "upgrade_target": getattr(self, "upgrade_target", None),
        }

    def _editor_mark_env(self):
        """Record the live environment as the one [X] goes back to: when the
        editor opens, and after each SAVE (which makes the saved page the
        applied instruction)."""
        self._editor_env = self._editor_env_snapshot()
        self._editor_env_replaced = False

    def _editor_discard_env(self):
        """Put back the environment the editor opened on (or its last SAVE) if
        a page selection or CLEAR has replaced it since — the [X] close, and
        the app's close with the editor still open. Never while a run is
        streaming: it reads these settings on every call (the rule behind
        _editor_run_guard). The upgrade model is written through to the
        applied instruction's store entry (Model Setup) — and Auto-send /
        Announce were, from the dialog, until 2026-11-03 — so a saved
        instruction's values are read back from there: the entry is what the
        last SAVE wrote, the snapshot the fallback."""
        snap = getattr(self, "_editor_env", None)
        replaced = getattr(self, "_editor_env_replaced", False)
        self._editor_env = None
        self._editor_env_replaced = False
        if snap is None or not replaced or getattr(self, "streaming", False):
            return
        self._restore_model_params(snap, state_file=True)
        for sname, mode in snap["skill_modes"].items():
            if sname in self.skills:
                self.skills[sname]["mode"] = mode
        self._update_skills_button()
        self._disabled_confirm_patterns = set(snap["disabled_confirm_patterns"])
        self._blocked_tools = set(snap["blocked_tools"])
        auto, target = snap["dictation_auto_send"], snap["upgrade_target"]
        announce = snap.get("announce_request", True)
        name = getattr(self, "agent_instruction_name", "")
        if name:
            entry = self._load_saved_instructions().get(name)
            if isinstance(entry, dict):
                auto = entry.get("dictation_auto_send", auto)
                announce = entry.get("announce_request", announce)
                target = entry.get("upgrade_target", target)
        self.dictation_auto_send.set(bool(auto))
        self.announce_request.set(bool(announce))
        self.upgrade_target = target
        # Hands-free and Memory are written by SAVE and Apply alone (never
        # through to the store from elsewhere), so the snapshot is their one
        # source: what was live when the editor opened or last saved.
        instruction_settings.apply(self, snap)
        self._update_ps_safety_button()
        self._update_title()

    def _set_run_settings(self, entry):
        """Make an entry's Hands-free, Memory and system-prompt settings the
        live ones ({} gives the defaults) and bring the editor's Memory and
        Prompt boxes — which are no Tk variable's widgets, but lists of the
        memories and the prompts there are — up to date with them. The
        boxes' syncs are memory_mixin's and prompt_mixin's; a host without
        them (a bare test host) has no box to sync."""
        instruction_settings.apply(self, entry)
        for name in ("_memory_choice_sync", "_prompt_choice_sync"):
            sync = getattr(self, name, None)
            if sync is not None:
                sync()

    def _named_prompt_problem(self, run_settings):
        """manage_instructions: an error text when the call names a system
        prompt there is none of, else ''. An instruction is never left
        naming a prompt that was not there when it was named — prompts are
        made with manage_system_prompts or in the window (a host without
        prompt_mixin has no folder to look in and lets it pass)."""
        name = run_settings.get("system_prompt")
        exists = getattr(self, "_agent_prompt_exists", None)
        if not name or exists is None or exists(name):
            return ""
        return (f"Error: there is no system prompt named '{name}'. Make it first "
                "(manage_system_prompts, action create), or give '' for the built-in one.")

    def _nullify_editor_widgets(self):
        """Clear editor widget references so _has_model_widgets() returns False."""
        self._provider_combo = None
        self._model_combo = None
        self._temp_label = None
        self._temp_spin = None
        self._thinking_check = None
        self._thinking_strength_combo = None
        self._thinking_mode_combo = None
        self._thinking_mode_label = None
        self._verbosity_label = None
        self._verbosity_combo = None
        self._fast_check = None
        self._memory_combo = None
        self._prompt_combo = None
        self.ps_safety_button = None
        self._notes_button = None
        self._instr_list = None
        self._instr_tree = None
        self._instr_list_pane = None

    def _capture_editor_geometry(self):
        """Cache the editor window's geometry for restore on next open."""
        self._remember_geometry("editor", self.instruction_editor_window)

    def _close_editor(self):
        """Capture geometry (and the Instructions pane's width, i.e. the
        sash position), destroy the editor, and nullify widget refs."""
        self._capture_editor_geometry()
        try:
            self._instr_list_width = self._instr_list_pane.winfo_width()
        except (AttributeError, tk.TclError):
            pass
        # Capture PS Safety dialog geometry before editor destroy cascades to it
        ps_dlg = getattr(self, '_ps_safety_dialog', None)
        if ps_dlg is not None:
            self._remember_geometry("ps_safety", ps_dlg)
        # The Notes dialog too — closed first, so its text lands in the draft
        # the editor's close discards with the rest (nothing is lost that the
        # old inline box would have kept: the box went with the editor too).
        self._close_notes_dialog()
        # ... and the Memories window, a child of the editor too: closed
        # first, so its geometry is remembered before the destroy takes it.
        close_memories = getattr(self, "_close_memories_window", None)
        if close_memories is not None:
            close_memories()
        close_prompts = getattr(self, "_close_prompts_window", None)
        if close_prompts is not None:
            close_prompts()
        self.instruction_editor_window.destroy()
        self._ps_safety_dialog = None
        self._nullify_editor_widgets()

    def _on_editor_close(self, win):
        """Handle editor [X] close: the draft is discarded, and so is any
        environment a page selection or CLEAR brought in (_editor_discard_env)."""
        self._close_editor()
        try:
            self._editor_discard_env()
        except Exception:
            pass
        try:
            self._save_last_state()
        except Exception:
            pass

    # ── Notes: the instruction's notes draft and its dialog (2026-10-30) ──
    #
    # An instruction's notes (2026-10-20) are free text ABOUT it — what it is
    # for, caveats, what a run taught — stored in its entry as "notes" and
    # never sent to the model. They are a draft of the editor like the
    # instruction text: SAVE stores them, Apply makes them the applied
    # instruction's, a page selection loads the page's, CLEAR empties them,
    # [X] discards them with the rest. Until 2026-10-30 the draft was a
    # three-row box over the instruction text; now it is the string
    # `_instr_notes_text`, and the Notes dialog — the Notes button right of
    # Safety, Alt+O — is a window onto it: while open, its text box IS the
    # draft (the editor's SAVE with the dialog still open takes what is typed
    # there), and closing it — [X] / Alt+F4, or the editor closing — writes
    # the box back into the string. Nothing here reaches the disk: the
    # editor's SAVE does, as before, so the dialog has no Cancel, and since
    # 2026-10-31 no Close button either (the user's request: the keys do it) —
    # the text is its only control; by the keyboard contract (a window holding
    # a draft never closes on Escape) Escape never closes it. One
    # dialog at a time (a second press raises it), placed and remembered like
    # the other persisted windows (`_place_window` / `_remember_geometry`,
    # kind "notes" — `notes_dialog_geometry` in the state file), coloured
    # and title-barred by Other Setup like every Toplevel.

    def _notes_box(self):
        """The open Notes dialog's text widget, or None."""
        dlg = getattr(self, "_notes_dialog", None)
        box = getattr(self, "_notes_text", None)
        try:
            if dlg is not None and box is not None and dlg.winfo_exists():
                return box
        except tk.TclError:
            pass
        return None

    def _notes_draft(self):
        """The editor's notes draft: the dialog's text while it is open, else
        the string the editor's open, a page selection, CLEAR or the last
        dialog close left."""
        box = self._notes_box()
        if box is not None:
            return box.get("1.0", "end-1c")
        return getattr(self, "_instr_notes_text", "") or ""

    def _set_notes_draft(self, text):
        """Replace the draft — and what an open dialog shows, title included."""
        self._instr_notes_text = text or ""
        box = self._notes_box()
        if box is not None:
            box.delete("1.0", tk.END)
            box.insert("1.0", self._instr_notes_text)
            self._notes_dialog.title(self._notes_title())

    def _notes_title(self):
        """"Notes — <instruction>" after the editor's name box (the page shown,
        or the name being typed for a new one); "Notes" with no name."""
        name = ""
        entry = getattr(self, "_instr_name_entry", None)
        try:
            if entry is not None:
                name = entry.get().strip()
        except (AttributeError, tk.TclError):
            name = ""
        name = name or (getattr(self, "_instr_shown_name", "") or "")
        return f"Notes — {name}" if name else "Notes"

    def _open_notes_dialog(self):
        """The Notes button: open the dialog over the editor on the draft, or
        raise the one already open."""
        existing = getattr(self, "_notes_dialog", None)
        try:
            if existing is not None and existing.winfo_exists():
                existing.lift()
                existing.focus_force()
                self._notes_text.focus_set()
                return
        except tk.TclError:
            pass
        parent = self.instruction_editor_window if (
            self.instruction_editor_window and self.instruction_editor_window.winfo_exists()
        ) else self.root
        dlg = tk.Toplevel(parent)
        self._notes_dialog = dlg
        dlg.withdraw()  # Hide until geometry is set to prevent flicker/repositioning
        dlg.title(self._notes_title())
        if IS_WINDOWS:
            dlg.transient(parent)
        dlg.resizable(True, True)
        dlg.grid_rowconfigure(1, weight=1)
        dlg.grid_columnconfigure(0, weight=1)

        # The hint wraps to the dialog's width (Model Setup's pattern): a
        # label wider than the window is centred and clipped at both ends.
        hint = tk.Label(
            dlg, text="General information about the instruction — what it is for, caveats, "
                      "what a run taught. Kept with it by the editor's SAVE; never sent to the model.",
            font=("Arial", 9), anchor="w", justify="left", wraplength=440,
        )
        hint.bind("<Configure>", lambda e: hint.config(wraplength=max(e.width - 4, 200)))
        hint.grid(row=0, column=0, columnspan=2, sticky="ew", padx=15, pady=(12, 6))
        self._notes_text = tk.Text(dlg, wrap=tk.WORD, font=(MONO_FONT, 10))
        self._notes_text.grid(row=1, column=0, sticky="nsew", padx=(15, 0), pady=(0, 15))
        notes_scrollbar = tk.Scrollbar(dlg, command=self._notes_text.yview)
        notes_scrollbar.grid(row=1, column=1, sticky="ns", padx=(0, 15), pady=(0, 15))
        self._notes_text.config(yscrollcommand=notes_scrollbar.set)
        self._notes_text.insert("1.0", getattr(self, "_instr_notes_text", "") or "")

        def close(event=None):
            self._close_notes_dialog(save_state=True)
            return "break"

        # The text is the dialog's only control: no Close button (2026-10-31,
        # the user's request — the keys do it), as its parent the editor has
        # none. [X] and Alt+F4 are the close (WM_DELETE_WINDOW), keeping the
        # draft; no Escape-to-close, since the box is a draft (keyboard.py's
        # rule), and Escape in the text goes nowhere — there is nothing else.
        dlg.protocol("WM_DELETE_WINDOW", close)
        bind_mnemonics(dlg, {"n": self._notes_text})

        # Restore geometry AFTER all content is laid out, then show
        dlg.update_idletasks()
        self._place_window(dlg, "notes", (560, 320), parent=parent, min_size=(300, 150))
        dlg.deiconify()
        # Initial focus: the text, cursor at the end of the notes
        self._notes_text.mark_set("insert", "end-1c")
        self._notes_text.focus_set()

    def _close_notes_dialog(self, save_state=False):
        """Take the dialog's text into the draft, remember its geometry and
        destroy it; a no-op with no dialog open. `save_state` writes the
        state file at once (the dialog's own [X] / Alt+F4, as the Safety
        dialog's and the Skills Manager's do); the editor's close, which
        saves itself, passes nothing."""
        dlg = getattr(self, "_notes_dialog", None)
        box = getattr(self, "_notes_text", None)
        self._notes_dialog = None
        self._notes_text = None
        if dlg is None:
            return
        try:
            if not dlg.winfo_exists():
                return
            if box is not None:
                self._instr_notes_text = box.get("1.0", "end-1c")
            self._remember_geometry("notes", dlg)
            dlg.destroy()
        except tk.TclError:
            return
        if save_state:
            try:
                self._save_last_state()
            except Exception:
                pass

    # ── Instructions list: sections and pages (2026-09-11) ──────────────
    #
    # The list replaced the Load Instruction combobox (whose "arbitrary" order
    # was the store's dict order). It is a ttk.Treeview: one header row per
    # section with the section's pages beneath, unfiled pages last under an
    # "Unfiled" header. Row ids are "s:<section>" and "p:<name>". The order
    # and sections live on the store entries (instruction_layout.py, pure and
    # unit-tested); everything here is widgets and gestures.

    def _build_instruction_list(self, pane):
        """Build the list inside `pane`: the INSTRUCTIONS band, the tree under
        it with its scrollbar, and the ▲ / ▼ / Section… buttons under those —
        a SectionedList (myagent/sectioned_list.py: the widget half, shared
        with the Skills Manager's SKILLS list since 2026-10-31) over the
        instruction store. Gestures: selecting a page loads it into the
        editor (as choosing it in the old combobox did), Enter on a page
        jumps to the text, Alt+Up / Alt+Down move the selected page (or
        section) a step, a row can be dragged onto another row, and each
        section's open / closed state is remembered in agent_state.json."""
        self._instr_list = lst = SectionedList(
            pane, title="INSTRUCTIONS", noun="instruction",
            load=self._load_saved_instructions, save=self._save_instructions_to_disk,
            collapsed=self._collapsed,
            parent=lambda: self.instruction_editor_window,
            place_window=lambda *args, **kwargs: self._place_window(*args, **kwargs),
            on_select=self._on_instruction_selected,
            on_return=self._focus_instruction_text,
            colors=theme_colors(self))
        # The widgets the editor wires by name: the band, the tree (Alt+L,
        # SAVE's existence check, the delegates below) and the Section…
        # button (Alt+T)
        self._instr_heading = lst.band
        self._instr_tree = lst.tree
        self._instr_section_btn = lst.section_btn

    def _focus_instruction_text(self):
        """Enter on a page: it is already loaded (selection loads), so the
        focus goes to the text with the cursor at its end."""
        self._instr_text.mark_set("insert", "end-1c")
        self._instr_text.focus_set()

    # The list helpers below are the editor's names for sectioned_list.py's
    # functions, written against self._instr_tree and the persisted
    # collapsed set so a bare host holding only a Treeview can drive them
    # (tests/test_instruction_list.py).

    @staticmethod
    def _populate_instruction_tree(tree, instructions, collapsed=()):
        """Rebuild the list from the store: a header per section (id
        "s:<section>", the unfiled pseudo-section's is "s:"), its pages
        beneath (id "p:<name>"), in instruction_layout order; sections named
        in `collapsed` start closed."""
        populate(tree, instructions, collapsed)

    @staticmethod
    def _row_of(iid):
        """("page", name) or ("section", section) for a list row id."""
        return row_of(iid)

    def _collapsed(self):
        """The set of section names the user has collapsed (persisted)."""
        collapsed = getattr(self, "_collapsed_sections", None)
        if collapsed is None:
            collapsed = self._collapsed_sections = set()
        return collapsed

    def _refresh_instruction_list(self, instructions=None, select=None):
        """Rebuild the list (from `instructions`, else the store) and select
        `select` — a ("page", name) / ("section", section) row — or, when
        None, whatever was selected before if it still exists."""
        tree = getattr(self, "_instr_tree", None)
        if not tree_alive(tree):
            return
        if instructions is None:
            instructions = self._load_saved_instructions()
        refresh(tree, instructions, self._collapsed(), select)

    def _selected_instruction_row(self):
        """The selected list row as ("page", name) / ("section", section), or None."""
        return selected_row(getattr(self, "_instr_tree", None))

    def _selected_instruction_name(self):
        """The selected page's name, or "" (nothing, or a section header, selected)."""
        return selected_name(getattr(self, "_instr_tree", None))

    def _select_instruction_row(self, row):
        """Select the list row `row` (("page", name) / ("section", section)),
        scrolled into view — opening its section if that was collapsed — or
        clear the selection when `row` is None or names no row. Selection
        events this queues are ignored by _on_instruction_selected while the
        page is the one already shown."""
        select_row(self._instr_tree, row, self._collapsed())

    def _on_section_toggled(self, opened):
        """<<TreeviewOpen>> / <<TreeviewClose>>: remember the user's choice.
        Tk sets the focus item to the toggled row before generating them."""
        note_toggle(getattr(self, "_instr_tree", None), self._collapsed(), opened)

    def _section_for_new_page(self, instructions):
        """Where a newly SAVEd name is filed: the section of the selected
        page (or the selected section itself), else unfiled."""
        return section_for_new(self._instr_tree, instructions)

    def _commit_editor_state(self):
        """Copy the editor's draft onto the live state — the attached images
        and the ten tool toggles — the step SAVE (which then writes the store)
        and Apply (which does not) share."""
        self.pending_images = list(self._editor_images)
        self.desktop_enabled.set(self._editor_desktop.get())
        self.browser_enabled.set(self._editor_browser.get())
        self.excel_enabled.set(self._editor_excel.get())
        self.physical_enabled.set(self._editor_physical.get())
        self.meta_enabled.set(self._editor_meta.get())
        self.mcp_enabled.set(self._editor_mcp.get())
        self.google_enabled.set(self._editor_google.get())
        self.proton_enabled.set(self._editor_proton.get())
        self.outlook_enabled.set(self._editor_outlook.get())
        self.conversational_enabled.set(self._editor_conversational.get())

    def _save_instruction(self):
        name = self._instr_name_entry.get().strip()
        if not name:
            messagebox.showwarning("No name", "Enter a name for the instruction.", parent=self.instruction_editor_window)
            return
        text = self._instr_text.get("1.0", "end-1c").strip()
        if not text:
            messagebox.showwarning("Empty", "The instruction text is empty.", parent=self.instruction_editor_window)
            return
        notes = self._notes_draft().strip()
        # SAVE under the name of a DIFFERENT existing instruction replaces it
        # wholesale — text, images, settings — so it asks first, as DELETE
        # does (default No). Re-saving the page the editor shows asks nothing.
        shown = getattr(self, "_instr_shown_name", "")
        tree = getattr(self, "_instr_tree", None)
        if name != shown and tree is not None and tree.exists(f"p:{name}"):
            if not messagebox.askyesno(
                    "Replace instruction?",
                    f"An instruction named '{name}' already exists.\n\n"
                    "Replace it with the text and settings shown here?",
                    icon="warning", default="no", parent=self.instruction_editor_window):
                return
        # Commit editor state to live
        self._commit_editor_state()
        self.agent_instruction = text
        self.agent_instruction_name = name
        self.agent_instruction_notes = notes
        # Persist to disk. The entry is rebuilt from the editor, so the two
        # list-layout keys (instruction_layout.py: "section" / "order") are
        # carried over from the existing entry; a NEW name is filed into the
        # section the list's selection is in (else unfiled) as its last page.
        instructions = self._load_saved_instructions()
        existing = instructions.get(name)
        instructions[name] = {
            "text": text,
            # General information about the instruction (the editor's Notes
            # box) — stored with it, never part of the prompt.
            "notes": notes,
            "images": [
                {"data": d, "media_type": mt, "filename": fn}
                for d, mt, fn in self.pending_images
            ],
            "desktop": self.desktop_enabled.get(),
            "browser": self.browser_enabled.get(),
            "excel": self.excel_enabled.get(),
            "physical": self.physical_enabled.get(),
            "meta": self.meta_enabled.get(),
            "mcp": self.mcp_enabled.get(),
            "google": self.google_enabled.get(),
            "proton": self.proton_enabled.get(),
            "outlook": self.outlook_enabled.get(),
            "conversational": self.conversational_enabled.get(),
            # The Agent Request dialog's Auto-send and Announce settings: live
            # state like the model params (the editor's own row since
            # 2026-11-03 binds its boxes to the live variables).
            "dictation_auto_send": self.dictation_auto_send.get(),
            "announce_request": self.announce_request.get(),
            # Hands-free and Memory (2026-11-29): live state too, under the
            # robot's keys — hands_free, memory, memory_name.
            **instruction_settings.of_host(self),
            "provider": self.provider,
            # The instruction's model — the stashed original while a run is
            # upgraded, so a SAVE in an editor left open over the run never
            # stores the upgrade model.
            **self._store_model_fields(),
            "temperature": self.temperature,
            "text_verbosity": self.text_verbosity,
            "fast_mode": self.fast_mode,
            # The Upgrade box's model (Model Setup, on the main window): live
            # state like the model params — it has no editor widget; None =
            # the provider default.
            "upgrade_target": getattr(self, "upgrade_target", None),
            "skill_modes": {sn: sk["mode"] for sn, sk in self.skills.items()},
            "disabled_confirm_patterns": sorted(self._disabled_confirm_patterns),
            "blocked_tools": sorted(getattr(self, "_blocked_tools", [])),
        }
        entry = instructions[name]
        if existing:
            for key in ("section", "order"):
                if key in existing:
                    entry[key] = existing[key]
        else:
            section = self._section_for_new_page(instructions)
            if section:
                entry["section"] = section
            renumber(instructions, rows(instructions))   # lands last in its section
        self._save_instructions_to_disk(instructions)
        self._instr_shown_name = name
        self._refresh_instruction_list(instructions, select=("page", name))
        self._update_title()
        self._save_last_state()
        # SAVE made this page the applied instruction: its environment is
        # the one a later [X] keeps
        self._editor_mark_env()

    def _delete_instruction(self):
        row = self._selected_instruction_row()
        if row and row[0] == "section":
            messagebox.showwarning(
                "Section selected",
                "Select an instruction, not a section. A section is just the "
                "instructions filed in it — it disappears once they are moved out "
                "or deleted.", parent=self.instruction_editor_window)
            return
        name = row[1] if row else ""
        if not name:
            name = self._instr_name_entry.get().strip()
        if not name:
            messagebox.showwarning("No selection", "Select or enter an instruction name to delete.", parent=self.instruction_editor_window)
            return
        instructions = self._load_saved_instructions()
        if name not in instructions:
            messagebox.showwarning("Not found", f"No saved instruction named '{name}'.", parent=self.instruction_editor_window)
            return
        # GUI-only guard (2026-09-02): a click on DELETE is one slip away from
        # losing an instruction from the OneDrive-shared store on every
        # machine, with no undo. The manage_instructions tool's delete branch
        # is deliberately NOT gated — tool-driven deletes are the model acting
        # on an explicit instruction, and an unattended run has nobody to
        # answer a dialog.
        if not messagebox.askyesno(
                "Delete instruction",
                f"Permanently delete the saved instruction '{name}'?\n\n"
                "It is removed from the shared store on every synced machine. "
                "This cannot be undone.",
                icon="warning", default="no", parent=self.instruction_editor_window):
            return
        instructions.pop(name)
        self._save_instructions_to_disk(instructions)
        if getattr(self, "_instr_shown_name", "") == name:
            self._instr_shown_name = ""
        self._refresh_instruction_list(instructions)   # its row goes, and the selection with it
        self._instr_name_entry.delete(0, tk.END)

    def _editor_run_guard(self):
        """True — after saying why — while a run is live. Selecting a page or
        CLEAR restores environment-level settings at once (model params, skill
        modes, the tool blocklist, confirm bypasses, the upgrade target), and
        the running run reads them on every call: an editor opened before
        START (the Instruction button is disabled only for new opens) could
        change the model and the safety gates UNDER the run."""
        if not getattr(self, "streaming", False):
            return False
        messagebox.showinfo(
            "Run in progress",
            "A run is using the applied instruction's settings. Finish it or "
            "press STOP before switching or clearing instructions here.",
            parent=self.instruction_editor_window)
        return True

    def _clear_instruction_editor(self):
        if self._editor_run_guard():
            return
        self._editor_env_replaced = True    # [X] puts the environment back
        self._instr_text.delete("1.0", tk.END)
        self._instr_name_entry.delete(0, tk.END)
        self._instr_shown_name = ""
        self._set_notes_draft("")       # after the name: the Notes dialog's title follows it
        self._select_instruction_row(None)
        self._editor_images.clear()
        self._editor_desktop.set(False)
        self._editor_browser.set(False)
        self._editor_excel.set(False)
        self._editor_physical.set(False)
        self._editor_meta.set(False)
        self._editor_mcp.set(False)
        self._editor_google.set(False)
        self._editor_proton.set(False)
        self._editor_outlook.set(False)
        self._editor_conversational.set(False)
        self._disabled_confirm_patterns = set()
        self._blocked_tools = set()
        self.dictation_auto_send.set(False)
        self.announce_request.set(True)
        self._set_run_settings({})      # Hands-free off, no memory
        self.upgrade_target = None      # a new instruction starts on the provider default
        self._update_ps_safety_button()
        # Reset model controls to defaults
        if self._has_anthropic:
            default_provider = "Anthropic"
            default_model = DEFAULT_MODEL
        elif self._has_openai:
            default_provider = "OpenAI"
            default_model = OPENAI_DEFAULT_MODEL
        elif self._has_gemini:
            default_provider = "Google"
            default_model = GEMINI_DEFAULT_MODEL
        elif self._has_xai:
            default_provider = "xAI"
            default_model = XAI_DEFAULT_MODEL
        elif self._has_kimi:
            default_provider = "Moonshot"
            default_model = KIMI_DEFAULT_MODEL
        else:
            default_provider = "Ollama"
            default_model = OLLAMA_DEFAULT_MODEL
        self._provider_var.set(default_provider)
        if default_provider != self.provider:
            self._on_provider_changed()
        else:
            self._model_var.set(self._get_display_name(default_model))
            self._on_model_selected()
        self._temp_var.set(1.0)
        self._on_temp_changed()
        self._thinking_var.set(False)
        self.thinking_mode = "off"
        self._thinking_mode_var.set("Off")
        self._on_thinking_toggled()
        self.text_verbosity = "medium"
        self._text_verbosity_var.set("Medium")
        self.fast_mode = False
        self._fast_var.set(False)
        self._refresh_image_listbox()

    def _on_instruction_selected(self, event=None):
        """<<TreeviewSelect>> on the Instructions list: load the selected
        page into the editor. Tk QUEUES this event (it fires later, and every
        pending one sees the final selection), so a flag around the list's
        own programmatic selections could not silence it; instead the load is
        skipped when the selected page is the one the editor already shows
        (`_instr_shown_name`) — which is also what keeps a live, applied-but-
        unsaved draft from being replaced by its disk copy when the editor
        opens on it. Selecting a section header loads nothing."""
        name = self._selected_instruction_name()
        if not name or name == getattr(self, "_instr_shown_name", ""):
            return
        if self._editor_run_guard():
            shown = getattr(self, "_instr_shown_name", "")
            self._select_instruction_row(("page", shown) if shown else None)
            return
        instructions = self._load_saved_instructions()
        if name in instructions:
            self._instr_shown_name = name
            entry = instructions[name]
            self._instr_text.delete("1.0", tk.END)
            self._instr_text.insert("1.0", entry["text"])
            self._instr_name_entry.delete(0, tk.END)
            self._instr_name_entry.insert(0, name)
            self._set_notes_draft(entry.get("notes", "") or "")    # after the name: the dialog's title follows it
            # Load this instruction's saved images and tool toggles into editor
            self._editor_images = [
                (img["data"], img["media_type"], img["filename"])
                for img in entry.get("images", [])
            ]
            self._editor_desktop.set(entry.get("desktop", False))
            self._editor_browser.set(entry.get("browser", False))
            self._editor_excel.set(entry.get("excel", False))
            self._editor_physical.set(entry.get("physical", False))
            self._editor_meta.set(entry.get("meta", False))
            self._editor_mcp.set(entry.get("mcp", False))
            self._editor_google.set(entry.get("google", False))
            self._editor_proton.set(entry.get("proton", False))
            self._editor_outlook.set(entry.get("outlook", False))
            self._editor_conversational.set(entry.get("conversational", False))
            self._restore_model_params(entry)
            self._restore_skill_modes(entry)
            self._disabled_confirm_patterns = set(entry.get("disabled_confirm_patterns", []))
            self._blocked_tools = set(entry.get("blocked_tools", []))
            # Environment-level like the model params (no draft widget), so
            # they are restored at once rather than on Apply.
            self.dictation_auto_send.set(entry.get("dictation_auto_send", False))
            self.announce_request.set(entry.get("announce_request", True))
            self._set_run_settings(entry)       # Hands-free and Memory, the box with them
            self.upgrade_target = entry.get("upgrade_target")
            self._editor_env_replaced = True    # [X] puts the environment back
            self._update_ps_safety_button()
            self._refresh_image_listbox()

    def _apply_instruction(self):
        text = self._instr_text.get("1.0", "end-1c").strip()
        if not text:
            messagebox.showwarning("Empty", "The instruction text is empty.", parent=self.instruction_editor_window)
            return
        # Commit editor state to live (no disk write)
        self._commit_editor_state()
        self.agent_instruction = text
        self.agent_instruction_name = self._instr_name_entry.get().strip()
        self.agent_instruction_notes = self._notes_draft().strip()
        # Restore skill modes from whichever instruction is loaded in editor
        instructions = self._load_saved_instructions()
        instr_name = self.agent_instruction_name
        if instr_name and instr_name in instructions:
            self._restore_skill_modes(instructions[instr_name])
        self._update_title()
        self._save_last_state()
        self._editor_env = None     # Apply commits the environment as it stands
        self._editor_env_replaced = False
        self._close_editor()
