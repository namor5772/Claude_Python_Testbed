import tkinter as tk
from tkinter import font as tkfont

from myagent.constants import (
    MONO_FONT, TOOLBAR_ACTIVE_BG, LIST_TITLE_BG, FALLBACK_MODELS, DEFAULT_MODEL,
    OPENAI_DEFAULT_MODEL,
    ANTHROPIC_DEPRECATED_MODEL_PREFIXES,
    GEMINI_DEFAULT_MODEL, XAI_DEFAULT_MODEL, KIMI_DEFAULT_MODEL,
    OLLAMA_DEFAULT_MODEL, ADAPTIVE_THINKING_MODELS, STORES_SYNCED,
    ALWAYS_ON_THINKING_PREFIXES,
    ANTHROPIC_ALWAYS_ON_OPUS_MIN, ANTHROPIC_ALWAYS_ON_SONNET_MIN,
    ANTHROPIC_FAST_OPUS_VERSIONS, MANUAL_THINKING_PREFIXES, EFFORT_LEVELS,
    BUDGET_PRESETS, GEMINI_THINKING_PREFIXES, GEMINI_XHIGH_PREFIXES,
    gemini_effort_sent,
)
from myagent.helpers import note_served_models
from myagent.keyboard import (
    bind_mnemonics, install_class_bindings, install_focus_ring_defaults,
    install_scrollbar_defaults,
)
from myagent.pane_notes import PaneNotesMixin


# ── List title bands (2026-09-12) ───────────────────────────────────────
#
# The title over a list is a fixed band, not a ttk heading: a plain Label
# reacts to nothing, whereas a native heading lit up on hover and click — the
# theme engine paints its normal / hot / pressed looks, the Treeview class
# bindings drive them, and its -background is ignored, so it cannot hold one
# look — and read like a button to press. The blue, LIST_TITLE_BG
# (constants.py), is the vista theme's PRESSED header-item fill, sampled that
# day (hover is #d9ebf9), so a band wears the colour a clicked heading
# showed, on every OS; it is one list row tall (Arial 10 + 8 px). The caller
# grids it over the list proper only — never the scrollbar, which runs the
# full height beside band and list. SelfBot's Skills Manager wears one too,
# through an IN-FILE COPY of this function (its myagent import is the
# optional kind), pinned byte-identical by tests/test_selfbot_list_title_band.py
# — change both together.


def list_title_band(parent, text):
    """The uppercase title band over a list — INSTRUCTIONS (Instruction
    Editor), SKILLS (Skills Manager). Returned ungridded: the caller places
    it in the list's column."""
    return tk.Label(parent, text=text.upper(), anchor="w", font=("Arial", 10),
                    background=LIST_TITLE_BG, padx=5, pady=4, borderwidth=0)


# The three setup buttons at the bottom left (Voice / Model / Other) share
# one width, in characters of their font, so they are the same size — and
# one font, which is what sets a tk.Button's height: since 2026-10-23 every
# Instruction Editor button wears it too, so they stand as tall as Voice
# (the default TkDefaultFont made them 7 px taller at 200 %).
SETUP_BUTTON_WIDTH = 6
SMALL_BUTTON_FONT = ("Arial", 9)


class UIMixin(PaneNotesMixin):

    # ── UI Setup ────────────────────────────────────────────────────────

    def setup_ui(self):
        # Before the first button or scrollbar exists (myagent/keyboard.py):
        # on macOS the option database gives every tk.Button a focus ring Aqua
        # draws — the Tk-drawn default came out as a black line across the
        # focused Instruction button (Tk 9.0.3 / macOS 26); a no-op elsewhere.
        # And every tk.Scrollbar stays out of the Tab order — Tk 9.0.3 counted
        # them as stops, so Tab from the output pane landed on its scrollbar.
        install_focus_ring_defaults(self.root)
        install_scrollbar_defaults(self.root)
        self.root.grid_rowconfigure(0, weight=0)
        self.root.grid_rowconfigure(1, weight=1)
        self.root.grid_rowconfigure(2, weight=0)
        self.root.grid_columnconfigure(0, weight=1)
        self.root.grid_columnconfigure(1, weight=0)

        # Initialize StringVars for model controls (widgets created in editor)
        self._provider_var = tk.StringVar(value=self.provider)
        self._model_id_list = self.available_models
        self._model_var = tk.StringVar(value=self._get_display_name(self.model))
        self._temp_var = tk.DoubleVar(value=self.temperature)
        self._thinking_var = tk.BooleanVar(value=False)
        self._thinking_strength_var = tk.StringVar(value="high")
        self._thinking_mode_var = tk.StringVar(value="Off")
        self._text_verbosity_var = tk.StringVar(value="Medium")
        self._fast_var = tk.BooleanVar(value=bool(getattr(self, "fast_mode", False)))

        # No model widgets until editor is opened
        self._provider_combo = None
        self._model_combo = None
        self._temp_label = None
        self._temp_spin = None
        self._thinking_check = None
        self._thinking_strength_combo = None
        self._thinking_mode_combo = None
        self._verbosity_label = None
        self._verbosity_combo = None
        self._fast_check = None

        # Row 0: Chat toolbar — START/STOP + Instruction + Save
        chat_toolbar = tk.Frame(self.root)
        chat_toolbar.grid(row=0, column=0, columnspan=2, sticky="ew", padx=10, pady=(10, 0))

        # START / STOP / Instruction are a "last pressed" group: their commands
        # are wired by _track_toolbar_presses below, through the highlighter.
        # One shared font, so all three look identical at startup — only the
        # pressed one ever goes bold (its bold twin is derived from this).
        # CREATED in their left-to-right order (START, STOP, Instruction — the
        # user's order since 2026-09-21; Instruction used to come first):
        # creation order is Tab order, so packing alone would not move it.
        toolbar_font = ("Arial", 10)
        self._start_button = tk.Button(
            chat_toolbar, text="START", width=8, font=toolbar_font,
        )
        self._start_button.pack(side=tk.LEFT, padx=(0, 5))

        # STOP is disabled whenever it can't be used (idle, or already pressed
        # for this run): a disabled button ignores clicks, Space/Return and
        # invoke(), and Tab traversal skips it. It must never LOOK disabled,
        # though — its disabled text colour is set to its normal one, so the
        # disabled look IS the normal look and it matches the other two.
        self._stop_button = tk.Button(
            chat_toolbar, text="STOP", width=8, font=toolbar_font, state="disabled",
        )
        self._stop_button.config(disabledforeground=self._stop_button.cget("fg"))
        self._stop_button.pack(side=tk.LEFT, padx=(0, 8))

        self.instruction_button = tk.Button(
            chat_toolbar, text="Instruction", font=toolbar_font,
        )
        self.instruction_button.pack(side=tk.LEFT, padx=(0, 8))

        self._track_toolbar_presses(
            (self._start_button, self._start_agent),
            (self._stop_button, self._stop_agent),
            (self.instruction_button, self.open_instruction_editor),
        )

        self._update_title()

        tk.Label(chat_toolbar, text="Save Chat as", font=("Arial", 10)).pack(side=tk.LEFT, padx=(0, 5))
        self.chat_name_entry = tk.Entry(chat_toolbar, font=("Arial", 10))
        self.chat_name_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 10))

        # Row 1: Chat display
        # takefocus=1 keeps the read-only output pane a Tab stop (Tk skips a
        # disabled widget otherwise) so it can be scrolled and copied from the
        # keyboard; the 1-px highlight ring is its only visible focus cue,
        # since a disabled Text shows no insertion cursor.
        self.chat_display = tk.Text(
            self.root, wrap=tk.WORD, state="disabled", font=("Arial", 11),
            takefocus=1, highlightthickness=1,
        )
        self.chat_display.grid(row=1, column=0, sticky="nsew", padx=(10, 0), pady=10)

        # Not a Tab stop (install_scrollbar_defaults): Tab goes on to Voice Setup.
        scrollbar = tk.Scrollbar(self.root, command=self.chat_display.yview)
        scrollbar.grid(row=1, column=1, sticky="ns", pady=10, padx=(0, 10))
        self.chat_display.config(yscrollcommand=scrollbar.set)

        # Text tags for styling
        self.chat_display.tag_config(
            "user_label", foreground="#1a5fb4", font=("Arial", 11, "bold")
        )
        self.chat_display.tag_config("user", foreground="#1a5fb4")
        self.chat_display.tag_config(
            "assistant_label", foreground="#2e7d32", font=("Arial", 11, "bold")
        )
        self.chat_display.tag_config("assistant", foreground="#2e7d32")
        # The Agent Request dialog's message, shown under "Agent Request:".
        # Same look as "assistant" but its own tag, so _post_process_latex
        # (which rewrites assistant ranges) leaves it as the dialog showed it.
        self.chat_display.tag_config("agent_request", foreground="#2e7d32")
        self.chat_display.tag_config("error", foreground="#c62828")
        self.chat_display.tag_config(
            "tool_info", foreground="#757575", font=("Arial", 10, "italic")
        )
        self.chat_display.tag_config(
            "image_info", foreground="#6a1b9a", font=("Arial", 10, "italic")
        )
        self.chat_display.tag_config(
            "warning", foreground="#e65100", font=("Arial", 10, "italic")
        )
        self.chat_display.tag_config(
            "debug", foreground="#b06000", font=(MONO_FONT, 9)
        )
        self.chat_display.tag_config(
            "debug_label", foreground="#b06000", font=(MONO_FONT, 9, "bold")
        )
        self.chat_display.tag_config(
            "tool_debug", foreground="#00796b", font=(MONO_FONT, 9)
        )
        self.chat_display.tag_config(
            "tool_debug_label", foreground="#00796b", font=(MONO_FONT, 9, "bold")
        )
        self.chat_display.tag_config(
            "call_counter", foreground="#ffffff", background="#d32f2f",
            font=("Arial", 11, "bold")
        )
        self.chat_display.tag_config(
            "call_counter_subtle", foreground="#ffffff", background="#b06000",
            font=("Arial", 11, "bold")
        )
        self.chat_display.tag_config(
            "thinking", foreground="#b8860b", background="#fffde7",
            font=(MONO_FONT, 9, "italic")
        )
        self.chat_display.tag_config(
            "thinking_label", foreground="#b8860b", background="#fffde7",
            font=(MONO_FONT, 9, "bold italic")
        )
        self.chat_display.tag_config(
            "cost_info", foreground="#0277bd", font=(MONO_FONT, 9)
        )

        # Row 2: Voice Setup (bottom left) + the checkbox row.
        # The checkboxes stay centred on the WINDOW, exactly where they were
        # before the button arrived (2026-09-20): columns 0 and 4 form one
        # uniform group, so the empty right-hand column always matches the
        # button's, and the two weighted gaps split the slack evenly. (Short
        # of room for that mirror column the checkboxes slide left against
        # the button; it holds nothing, so what falls off the edge is air.)
        bottom_row = tk.Frame(self.root)
        bottom_row.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, 5))
        for column in (0, 4):
            bottom_row.grid_columnconfigure(column, uniform="edge")
        for column in (1, 3):
            bottom_row.grid_columnconfigure(column, weight=1)

        # The speech-to-text settings behind the Agent Request dialog's Mike
        # button (voice_mixin); since 2026-09-27, right of it, the upgrade
        # model behind the same dialog's Upgrade box (model_upgrade_mixin);
        # and since 2026-10-04, right of that, Other Setup — the settings
        # that belong to no other button: the window background colour
        # (other_setup_mixin). Here, not in a dialog, so they can be set up
        # before a run ever asks anything. All three sit in one frame in
        # the edge column, so the mirror column matches the row's width.
        # Created before the checkboxes: Tab order is creation order, and
        # they sit to their left. Since 2026-10-23 they read Voice / Model /
        # Other — the "Setup" each carried was the row's only word — at one
        # shared width in characters, so the three are the same size.
        self.setup_buttons = tk.Frame(bottom_row)
        self.setup_buttons.grid(row=0, column=0, sticky="w", padx=(10, 0))
        self.voice_setup_button = tk.Button(
            self.setup_buttons, text="Voice", width=SETUP_BUTTON_WIDTH,
            font=SMALL_BUTTON_FONT,
            command=self._voice_setup_from_main,
        )
        self.voice_setup_button.pack(side=tk.LEFT)
        self.model_setup_button = tk.Button(
            self.setup_buttons, text="Model", width=SETUP_BUTTON_WIDTH,
            font=SMALL_BUTTON_FONT,
            command=self._upgrade_setup_from_main,
        )
        self.model_setup_button.pack(side=tk.LEFT, padx=(5, 0))
        self.other_setup_button = tk.Button(
            self.setup_buttons, text="Other", width=SETUP_BUTTON_WIDTH,
            font=SMALL_BUTTON_FONT,
            command=self._other_setup_from_main,
        )
        self.other_setup_button.pack(side=tk.LEFT, padx=(5, 0))

        checkbox_frame = tk.Frame(bottom_row)
        checkbox_frame.grid(row=0, column=2)

        # A window too narrow for buttons + checkboxes side by side (three of
        # the user's saved monitor layouts are: 638-791 px, against the 798
        # the pair needed at 150 % DPI with one button) would push Diag off
        # the right edge. There the checkboxes take the line BELOW the buttons
        # instead — the full width, as before the buttons existed. Below, not
        # above: Tab order is creation order, and the buttons were created
        # first.
        def arrange_bottom_row(event=None):
            stacked = self._bottom_row_stacked(
                bottom_row.winfo_width(), self.setup_buttons.winfo_reqwidth() + 10,
                checkbox_frame.winfo_reqwidth())
            if stacked != arrange_bottom_row.stacked:
                arrange_bottom_row.stacked = stacked
                if stacked:
                    checkbox_frame.grid(row=1, column=0, columnspan=5)
                else:
                    checkbox_frame.grid(row=0, column=2, columnspan=1)

        arrange_bottom_row.stacked = False
        bottom_row.bind("<Configure>", arrange_bottom_row)

        self.tool_calls_toggle = tk.Checkbutton(
            checkbox_frame, text="Tool Calls", variable=self.tool_calls_enabled,
            font=("Arial", 9),
        )
        self.tool_calls_toggle.pack(side=tk.LEFT, padx=(5, 0))

        self.activity_toggle = tk.Checkbutton(
            checkbox_frame, text="Activity", variable=self.show_activity,
            font=("Arial", 9),
        )
        self.activity_toggle.pack(side=tk.LEFT, padx=(5, 0))

        self.thinking_toggle = tk.Checkbutton(
            checkbox_frame, text="Show Thinking", variable=self.show_thinking,
            font=("Arial", 9),
        )
        self.thinking_toggle.pack(side=tk.LEFT, padx=(5, 0))

        self.save_thinking_toggle = tk.Checkbutton(
            checkbox_frame, text="Save Thinking", variable=self.save_thinking,
            font=("Arial", 9),
        )
        self.save_thinking_toggle.pack(side=tk.LEFT, padx=(5, 0))

        self.diag_toggle = tk.Checkbutton(
            checkbox_frame, text="Diag", variable=self.diag_enabled,
            font=("Arial", 9),
        )
        self.diag_toggle.pack(side=tk.LEFT, padx=(5, 0))

        # Debug ends the row, right of Diag, since 2026-10-23 (it opened it
        # before): the two diagnostic boxes together, and created LAST, so
        # Tab from Other reaches Tool Calls first.
        self.debug_toggle = tk.Checkbutton(
            checkbox_frame, text="Debug", variable=self.debug_enabled,
            font=("Arial", 9),
        )
        self.debug_toggle.pack(side=tk.LEFT, padx=(5, 0))

        # Keyboard operation (2026-09-10, myagent/keyboard.py): the once-per-
        # root class bindings (Escape leaves any field, Return presses any
        # button), this window's Alt+letter mnemonics (not underlined — the
        # letters are in the README), and the initial focus — on Instruction,
        # NOT on the first button: that is START since 2026-09-21, and Return
        # presses the focused button, so a stray Enter on a freshly opened
        # window would start a run; on Instruction it only opens the editor.
        install_class_bindings(self.root)
        bind_mnemonics(self.root, {
            "i": self.instruction_button,
            "s": self._start_button,
            "t": self._stop_button,
            "c": self.chat_name_entry,
            "v": self.voice_setup_button,
            "m": self.model_setup_button,
            "o": self.other_setup_button,
        })
        self.instruction_button.focus_set()

    @staticmethod
    def _bottom_row_stacked(available, button_width, checkbox_width):
        """Must the checkbox row go under the Voice / Model / Other setup
        buttons? Yes when the button row and the checkbox row do
        not fit side by side in `available` pixels. A width of 1 is a window
        that has not been laid out yet, not a narrow one."""
        return 1 < available < button_width + checkbox_width

    # ── Toolbar "last pressed" highlight ────────────────────────────────

    def _track_toolbar_presses(self, *buttons_and_commands):
        """Make the given (button, command) pairs a "last pressed" group.

        Nothing is repainted here, so at startup every button keeps the look it
        was created with. Pressing one paints it TOOLBAR_ACTIVE_BG with a bold
        face and puts each other button back to its resting look: the
        creation-time background and its own font at regular weight. Only the
        weight changes — both twins are derived from the button's own font
        (never a hardcoded face), so each button keeps whatever family and
        size it was created with. The wrapper repaints BEFORE running the
        command, so a command that opens a dialog can't delay it.
        """
        self._toolbar_styles = {}
        for button, command in buttons_and_commands:
            rest_font = tkfont.Font(root=button, font=button.cget("font"))
            rest_font.configure(weight="normal")
            bold_font = tkfont.Font(root=button, font=button.cget("font"))
            bold_font.configure(weight="bold")
            self._toolbar_styles[button] = {
                "rest": {
                    "bg": button.cget("bg"),
                    "activebackground": button.cget("activebackground"),
                    # macOS Aqua ignores bg on the button face; the highlight
                    # frame around it is the one part that does take a colour.
                    "highlightbackground": button.cget("highlightbackground"),
                    "font": rest_font,
                },
                "active": {
                    "bg": TOOLBAR_ACTIVE_BG,
                    "activebackground": TOOLBAR_ACTIVE_BG,
                    "highlightbackground": TOOLBAR_ACTIVE_BG,
                    "font": bold_font,
                },
            }
            button.config(
                command=lambda b=button, c=command: self._press_toolbar_button(b, c))

    def _press_toolbar_button(self, button, command):
        """Repaint the group for a press of `button`, then run its command."""
        for other, styles in self._toolbar_styles.items():
            other.config(**styles["active" if other is button else "rest"])
        command()

    # ── Model / Thinking Helpers ────────────────────────────────────────

    def _fetch_available_models(self):
        try:
            response = self.client.models.list(limit=100)
            self._model_display_names = {}
            model_ids = []
            note_served_models(self, "Anthropic", [m.id for m in response.data])
            # Each served id's output ceiling — the listing's `max_tokens`
            # (the Models API's field since 2026-03, an attribute on the SDK's
            # object; 128,000 on every current tier, 64,000 on the dated 4.5
            # ids, live 2026-10-11) — is what every call sends as its
            # max_tokens (_anthropic_output_cap, since the same day). Kept for
            # the hidden ids too: a pinned instruction still runs one. An
            # object without the field (an older SDK) contributes nothing and
            # the family table answers; a failed fetch leaves the dict as it
            # was, so a ceiling a 400 taught survives a listing outage.
            caps = {}
            for m in response.data:
                cap = getattr(m, "max_tokens", None)
                if isinstance(cap, int) and not isinstance(cap, bool) and cap > 0:
                    caps[m.id] = cap
            self._anthropic_output_caps = caps
            for m in response.data:
                # Hide deprecated / retiring ids (2026-07 audit) — a pinned
                # instruction still runs one while it is served (the listing
                # noted above, read by _restore_model_params); this only
                # prunes the picker.
                if m.id.startswith(ANTHROPIC_DEPRECATED_MODEL_PREFIXES):
                    continue
                self._model_display_names[m.id] = m.display_name
                model_ids.append(m.id)
            return model_ids if model_ids else FALLBACK_MODELS
        except Exception:
            self._model_display_names = {}
            note_served_models(self, "Anthropic", None)
            return list(FALLBACK_MODELS)

    def _has_model_widgets(self):
        """Return True if the editor model widgets currently exist."""
        return self._model_combo is not None

    @staticmethod
    def _anthropic_mode_coerce(current, values):
        """A Thinking-mode value (another provider's, or one this model lacks)
        → the nearest meaning on an Anthropic model's ladder `values`:
        thinking off — "Off", or another provider's "None" — stays Off, or is
        Adaptive on an always-on model; "Minimal" (reason a little) is Low; an
        unsupported Xhigh / Max steps down to High. (None and Minimal used to
        become High: switching an OpenAI instruction with reasoning OFF to
        Anthropic switched thinking ON at a dearer level.)"""
        if current in values:
            return current
        if current in ("Off", "None"):
            return "Off" if "Off" in values else "Adaptive"
        if current == "Minimal":
            return "Low" if "Low" in values else "High"
        return "High"

    @staticmethod
    def _default_model_for_provider(provider):
        """The curated default model for a provider — the deliberate choice a
        fallback should land on, never a lexicographic accident."""
        return {"OpenAI": OPENAI_DEFAULT_MODEL,
                "Google": GEMINI_DEFAULT_MODEL,
                "xAI": XAI_DEFAULT_MODEL,
                "Moonshot": KIMI_DEFAULT_MODEL,
                "Ollama": OLLAMA_DEFAULT_MODEL}.get(provider, DEFAULT_MODEL)

    def _on_provider_changed(self, event=None):
        """Handle provider combobox selection change."""
        new_provider = self._provider_var.get()
        if new_provider == self.provider:
            return
        self.provider = new_provider
        # Refresh model list for the new provider
        self.available_models = self._fetch_models_for_provider()
        self._model_id_list = self.available_models
        display_names = [self._get_display_name(mid) for mid in self._model_id_list]
        if self._has_model_widgets():
            self._model_combo["values"] = display_names
        # Select default model for new provider
        default = self._default_model_for_provider(new_provider)
        if default in self.available_models:
            self.model = default
        elif self.available_models:
            self.model = self.available_models[0]
        self._model_var.set(self._get_display_name(self.model))
        self._on_model_selected()
        self._update_title()
        self._save_last_state()

    def _forget_all_model_widgets(self):
        """Hide all model parameter widgets to reset pack order."""
        if not self._has_model_widgets():
            return
        for w in (self._temp_label, self._temp_spin,
                  self._thinking_check, self._thinking_strength_combo,
                  self._thinking_mode_label, self._thinking_mode_combo,
                  self._verbosity_label, self._verbosity_combo,
                  self._fast_check):
            w.pack_forget()

    def _on_model_selected(self, event=None):
        selected_display = self._model_var.get()
        for mid in self._model_id_list:
            if self._get_display_name(mid) == selected_display:
                self.model = mid
                break
        support = self._model_supports_thinking()
        if self._has_model_widgets():
            # Reset all model param widgets to guarantee correct pack order
            self._forget_all_model_widgets()
            if support == "adaptive" and self.provider == "Anthropic":
                # Adaptive model (Anthropic): show mode combo
                self._thinking_mode_label.config(text="Thinking")
                self._thinking_mode_label.pack(side=tk.LEFT, padx=(10, 5))
                self._thinking_mode_combo.pack(side=tk.LEFT, padx=(0, 10))
                # Per-model values: Fable/Mythos 5 drop "Off" (thinking is always
                # on — an explicit disable is HTTP 400), Xhigh needs Opus 4.7+ /
                # Fable 5, Max needs Opus 4.6+ / Fable 5. Version-parsed so future
                # releases are covered without editing a hardcoded list.
                values = self._anthropic_mode_values()
                self._thinking_mode_combo["values"] = values
                current = self._thinking_mode_var.get()
                if current not in values:
                    self._thinking_mode_var.set(self._anthropic_mode_coerce(current, values))
                # Sync state from thinking_mode (may pack temp after combo)
                self._on_thinking_mode_changed()
                # Fast checkbox — only the fast-capable tiers (Opus 5 / 5.5,
                # Fable / Mythos 5.2 — Opus 4.8 lost fast mode on 2026-11-30,
                # and Opus 5.6 has none on the Claude API (2026-12-22);
                # all of them reject temperature, so it always lands
                # right after the mode combo). The stored fast_mode value
                # survives while the box is hidden — like temperature — and
                # the request builder gates on _anthropic_fast_active, so a
                # hidden True is never sent for an incapable model.
                if self._anthropic_supports_fast_mode():
                    self._fast_check.pack(side=tk.LEFT, padx=(10, 0))
            elif support == "extended" and self.provider == "OpenAI":
                # GPT-5.1+: show mode combobox with None/Low/.../Xhigh (+Max on 5.6+)
                self._thinking_mode_label.config(text="Reasoning")
                self._thinking_mode_label.pack(side=tk.LEFT, padx=(10, 5))
                self._thinking_mode_combo.pack(side=tk.LEFT, padx=(0, 10))
                # Per-model rungs from the pure, unit-tested helper: the -pro
                # tiers Medium/High ('none'/'low' are HTTP 400), gpt-6-astra
                # Low..Max with no None (always-reasoning — 'none' /
                # 'minimal' are HTTP 400, probed live 2026-09-06), gpt-6-sol
                # / luna None..Max (probed 2026-09-23), GPT-5.1+
                # None..High plus Xhigh (5.2+/codex-max) and Max (5.6+,
                # live-probed 2026-08-25: all three 5.6 tiers accept it).
                values = self._openai_reasoning_values()
                self._thinking_mode_combo["values"] = values
                # Validate current selection against this model's rungs with
                # the same nearest-rung rule the request builder applies: a
                # Max/Xhigh above the ceiling (saved on a 5.6, now on a 5.5)
                # steps down to the top rung, None on a -pro tier steps up to
                # Medium, a Claude Off/Adaptive becomes None (or Low on gpt-6-astra),
                # a GPT-5.0 Minimal becomes Low.
                current = self._thinking_mode_var.get()
                if current not in values:
                    nearest = self._openai_nearest_effort(current, [v.lower() for v in values])
                    self._thinking_mode_var.set(nearest.capitalize())
                self._on_thinking_mode_changed()
                # Show verbosity after mode combo
                self._verbosity_label.pack(side=tk.LEFT, padx=(10, 5))
                self._verbosity_combo.pack(side=tk.LEFT, padx=(0, 10))
            elif support == "extended" and self.provider == "xAI":
                # Grok models with a reasoning_effort knob — the ladder the
                # live /v1/language-models listing publishes for the model
                # (grok-4.3: None..Xhigh; grok-4.5 / 4.6 / 4.7: Low..Xhigh,
                # always-reasoning), else XAI_REASONING_EFFORT's
                # (grok-4.20-multi-agent: Low..Xhigh, the knob being agent
                # collaboration count — a table row only: the model is out of
                # the picker, XAI_UNRUNNABLE_SUBSTRINGS). Unlike OpenAI, xAI accepts
                # temperature alongside reasoning, so
                # _on_thinking_mode_changed packs the temp widgets after the combo.
                self._thinking_mode_label.config(text="Reasoning")
                self._thinking_mode_label.pack(side=tk.LEFT, padx=(10, 5))
                self._thinking_mode_combo.pack(side=tk.LEFT, padx=(0, 10))
                values = [v.capitalize() for v in self._xai_reasoning_values()]
                self._thinking_mode_combo["values"] = values
                current = self._thinking_mode_var.get()
                if current not in values:
                    # The same nearest-rung rule the request builder applies
                    # (_xai_effective_effort): a Claude Off / Adaptive → None
                    # where it exists (grok-4.3) else Low, a Max → Xhigh, a
                    # None carried onto an always-reasoning tier → Low.
                    self._thinking_mode_var.set(
                        self._xai_nearest_effort(current).capitalize())
                self._on_thinking_mode_changed()
            elif support == "extended" and self.provider == "Moonshot":
                # The model's own ladder (_kimi_reasoning_values): the sparse
                # None/Low/High/Max on kimi-k3 and the K3.1 Pro line (no
                # medium; None, a real off switch, since 2026-09-23), and
                # None/Low/Medium/High/Xhigh/Max on kimi-k3.2-flash
                # (2026-12-31); reasoning_effort's default is max on all of
                # them. No temperature widgets: Kimi fixes sampling
                # server-side, and _on_thinking_mode_changed's Moonshot branch
                # keeps temp hidden — at None too.
                self._thinking_mode_label.config(text="Reasoning")
                self._thinking_mode_label.pack(side=tk.LEFT, padx=(10, 5))
                self._thinking_mode_combo.pack(side=tk.LEFT, padx=(0, 10))
                values = [v.capitalize() for v in self._kimi_reasoning_values()]
                self._thinking_mode_combo["values"] = values
                current = self._thinking_mode_var.get()
                if current not in values:
                    # A stale saved mode coerces exactly as the request builder
                    # does (_kimi_reasoning_effort over _KIMI_EFFORT_COERCE), so
                    # the editor shows — and SAVE keeps — what a headless run
                    # sends: a Claude Off is None here too, not Max, and a
                    # Medium / Xhigh picked on kimi-k3.2-flash is High / Max
                    # once the model is changed to one without those rungs.
                    self._thinking_mode_var.set(self._kimi_reasoning_effort(
                        self._kimi_reasoning_values()).capitalize())
                self._on_thinking_mode_changed()
            elif support is not None:
                # Manual thinking model or OpenAI/Gemini reasoning: show checkbox + strength.
                # Ollama and Kimi are exceptions — Ollama's `think` flag is
                # boolean-only today, and Kimi's k2.6/k2.5 thinking toggle is
                # enabled/disabled with no strength knob — so both hide the
                # strength combo and show only the checkbox.
                self._thinking_check.pack(side=tk.LEFT, padx=(10, 2))
                self._thinking_check.config(state="normal")
                self._update_thinking_strength_options()
                if self.thinking_enabled:
                    # The strength combo is hidden for the boolean kinds —
                    # Kimi k2.6 / k2.5's enabled / disabled, Ollama's bool
                    # `think` — and shown for an Ollama LEVEL model (gpt-oss:
                    # low / medium / high on the wire, 2026-10-18).
                    boolean_kind = (self.provider == "Moonshot"
                                    or (self.provider == "Ollama"
                                        and not self._ollama_think_levels()))
                    if not boolean_kind:
                        self._thinking_strength_combo.pack(side=tk.LEFT, padx=(0, 10))
                        self._thinking_strength_combo.config(state="readonly")
                    if self.provider in ("Google", "Ollama"):
                        self._temp_label.pack(side=tk.LEFT, padx=(10, 5))
                        self._temp_spin.pack(side=tk.LEFT, padx=(0, 10))
                else:
                    # Kimi never shows temperature (fixed server-side, 400-risk
                    # to send); OpenAI reasoning models hide it too.
                    if (self.provider != "Moonshot"
                            and not (self.provider == "OpenAI"
                                     and self._is_openai_reasoning_model())):
                        self._temp_label.pack(side=tk.LEFT, padx=(10, 5))
                        self._temp_spin.pack(side=tk.LEFT, padx=(0, 10))
                # Show verbosity for gpt-5.0 family
                if self._has_openai_verbosity():
                    self._verbosity_label.pack(side=tk.LEFT, padx=(10, 5))
                    self._verbosity_combo.pack(side=tk.LEFT, padx=(0, 10))
            else:
                # No thinking support (for Kimi this is k2.7-code: thinking is
                # always ON server-side with no client knob — reasoning still
                # streams to the Show Thinking pane; there is just nothing to
                # configure, and temperature stays hidden like all Kimi models)
                self._thinking_var.set(False)
                self.thinking_enabled = False
                self.thinking_mode = "off"
                # gpt-5.x-chat Instant models don't support temperature
                if not self._is_gpt5_chat_model() and self.provider != "Moonshot":
                    self._temp_label.pack(side=tk.LEFT, padx=(10, 5))
                    self._temp_spin.pack(side=tk.LEFT, padx=(0, 10))
                # gpt-5.x-chat Instant models support verbosity
                if self._has_openai_verbosity():
                    self._verbosity_label.pack(side=tk.LEFT, padx=(10, 5))
                    self._verbosity_combo.pack(side=tk.LEFT, padx=(0, 10))
        else:
            # No widgets — just update state
            if support is None:
                self._thinking_var.set(False)
                self.thinking_enabled = False
                self.thinking_mode = "off"
        self._update_title()
        self._save_last_state()

    def _on_temp_changed(self):
        try:
            val = self._temp_var.get()
            self.temperature = max(0.0, min(1.0, val))
        except (tk.TclError, ValueError):
            self.temperature = 1.0
        self._temp_var.set(self.temperature)
        self._update_title()
        self._save_last_state()

    def _model_supports_thinking(self, model_id=None):
        mid = model_id or self.model
        if self.provider == "OpenAI":
            if self._is_openai_reasoning_model(mid):
                # The Reasoning combobox: GPT-5.1+ and gpt-6-sol / luna (a
                # None rung) and the always-reasoning gpt-6-astra (Low..Max,
                # no None); the o-series / GPT-5.0 keep the checkbox + effort combo.
                if self._has_reasoning_none(mid) or self._openai_always_reasoning(mid):
                    return "extended"
                return "adaptive"
            return None
        if self.provider == "Google":
            return "adaptive" if self._is_gemini_thinking_model(mid) else None
        if self.provider == "xAI":
            # Grok models with a reasoning_effort knob — per the live listing
            # first, the static table behind it — get the OpenAI-style
            # "extended" mode combobox; the rest (the pinned -reasoning /
            # -non-reasoning variants, grok-build, the floating grok-latest)
            # have no client-side knob — reasoning behaviour is baked into
            # the id (the reasoning ones still stream their summaries).
            return "extended" if self._xai_reasoning_values(mid) else None
        if self.provider == "Moonshot":
            # The K3 line has the reasoning_effort knob (none/low/high/max;
            # kimi-k3.2-flash none/low/medium/high/xhigh/max) → the
            # extended mode combobox; k2.6/k2.5 take a plain enabled/disabled
            # thinking toggle → the checkbox (strength hidden, Ollama-style);
            # k2.7-code always thinks with no client knob at all → None.
            if self._kimi_reasoning_values(mid):
                return "extended"
            return "manual" if self._kimi_thinking_toggleable(mid) else None
        if self.provider == "Ollama":
            # The checkbox kind — the strength combo stays hidden, Ollama's
            # `think` flag being boolean on the models here. WHICH models get
            # it is the server's own word: /api/show's `thinking` capability,
            # cached by the model fetch, with the name prefixes behind it for
            # a model the server has not described (2026-10-18 audit — the
            # prefix table alone knew nothing of Gemma 4 or Nemotron).
            return "manual" if self._is_ollama_thinking_model(mid) else None
        # Exact-match set catches the undated aliases; the version-parsed helper
        # backstops dated snapshots (claude-sonnet-4-6-20260101) and future
        # Opus/Sonnet 4.6+ minors the set doesn't list yet.
        if mid in ADAPTIVE_THINKING_MODELS or self._is_anthropic_adaptive_model(mid):
            return "adaptive"
        for prefix in MANUAL_THINKING_PREFIXES:
            if mid.startswith(prefix):
                return "manual"
        return None

    def _is_anthropic_always_on_thinking(self, model_id=None):
        """True for the models whose thinking is ALWAYS ON: the Claude 5
        Mythos-class (Fable 5 / 5.1, Mythos 5 / 5.1, by prefix); since
        the 2026-09-23 audit, Claude Opus 5.5 and any later Opus (an Opus
        minor of 5 or more, or a later major; a dated snapshot's date in the
        minor slot does not count); and since 2026-12-22 Claude Sonnet 5.6
        and any later Sonnet, by the same rule from (5, 6) — the Sonnet whose
        off switch is gone (5.5's between_tools is a 400 there, like the
        disable: constants.py, ANTHROPIC_ALWAYS_ON_SONNET_MIN). The API
        rejects thinking={"type": "disabled"} and budget_tokens with HTTP
        400 (only omitting the param or {"type": "adaptive"} is accepted —
        the message is '"thinking.type.disabled" is not supported for this
        model', probed live on Opus 5.5, Opus 5.6 and Sonnet 5.6), and
        sampling params are rejected unconditionally. The UI
        drops the "Off" mode for these, the streaming path always takes the
        thinking branch, and _anthropic_fable_features sends them the
        preserved-thinking binding and the refusal fallbacks."""
        if self.provider != "Anthropic":
            return False
        mid = model_id or self.model or ""
        if mid.startswith(ALWAYS_ON_THINKING_PREFIXES):
            return True
        for families, floor in ((("claude-opus-",), ANTHROPIC_ALWAYS_ON_OPUS_MIN),
                                (("claude-sonnet-",), ANTHROPIC_ALWAYS_ON_SONNET_MIN)):
            version = self._parse_claude_major_minor(mid, families)
            if version is None:
                continue
            major, minor = version
            if minor >= 100:
                minor = 0   # claude-opus-5-20260724: a date, not a minor
            return (major, minor) >= floor
        return False

    def _anthropic_version_gate(self, model_id, *floors):
        """The prelude the five Anthropic capability helpers below share:
        False off the Anthropic provider; True for the always-on Claude 5
        Mythos class and for Haiku 5+, which have every capability those
        helpers ask about; else whether the model's family version reaches a
        floor — each of `floors` a (family prefixes, (major, minor)) pair,
        tried in order through `_parse_claude_major_minor`, so a dated
        snapshot rides with its family."""
        if self.provider != "Anthropic":
            return False
        mid = model_id or self.model or ""
        if self._is_anthropic_always_on_thinking(mid) or self._is_anthropic_haiku_5(mid):
            return True
        for families, floor in floors:
            version = self._parse_claude_major_minor(mid, families)
            if version is not None and version >= floor:
                return True
        return False

    def _anthropic_thinking_on_by_default(self, model_id=None):
        """True for Anthropic models that run ADAPTIVE thinking when the
        `thinking` parameter is omitted — Opus 5+, Sonnet 5+ and Haiku 5+ (a
        silent change from the 4.x generation, which ran thinking-off on
        omission) and the always-on Mythos class. For these, "Off" must be sent as an
        explicit thinking={"type": "disabled"} or the model silently thinks
        (and bills thinking tokens) against the non-thinking max_tokens cap
        with the Show Thinking pane dark. (Opus 5 accepts the explicit
        disable only at effort high or below — satisfied here, since "Off"
        never sends an effort.) The always-on models never reach the off
        branch (their disable is HTTP 400 and the UI drops "Off")."""
        return self._anthropic_version_gate(model_id, (("claude-opus-", "claude-sonnet-"), (5, 0)))

    @staticmethod
    def _parse_claude_major_minor(mid, families):
        """Parse the (major, minor) version tuple from a
        claude-<family>-<major>[-<minor>] model id, for the first family prefix
        in ``families`` that ``mid`` starts with. Returns None if no family
        matches or the major isn't an integer. A missing or non-numeric minor
        parses as 0 — the Claude 5 generation dropped the minor from its ids
        (claude-sonnet-5 → (5, 0)), and dated snapshots keep working because
        the date lands in the minor slot ((5, 20260601) ≥ (5, 0)). Shared by
        the Anthropic capability helpers below, which each apply their own
        (major, minor) threshold."""
        for family in families:
            if mid.startswith(family):
                parts = mid[len(family):].split("-")
                try:
                    major = int(parts[0])
                except (ValueError, IndexError):
                    return None
                try:
                    minor = int(parts[1]) if len(parts) > 1 else 0
                except ValueError:
                    minor = 0
                return (major, minor)
        return None

    def _anthropic_rejects_temperature(self, model_id=None):
        """True for Anthropic models that removed sampling params (temperature/
        top_p/top_k) — Opus 4.7+, Sonnet 5+, Haiku 5+ (2026-10-08: '`temperature`
        is deprecated for this model', any value but 1) and the Claude 5 Mythos
        class (Fable/Mythos) return HTTP 400 if a non-default temperature is sent.
        Version-parsed per family so future releases are covered without a
        hardcoded list; the reactive cache in _stream_anthropic_call backstops
        anything this misses."""
        return self._anthropic_version_gate(model_id, (("claude-opus-",), (4, 7)),
                                            (("claude-sonnet-",), (5, 0)))

    def _anthropic_supports_max_effort(self, model_id=None):
        """True for Anthropic models that expose the 'max' thinking effort —
        Opus 4.6+, Sonnet 4.6+ (incl. Sonnet 5), Haiku 5+ and the Claude 5
        Mythos class (Fable/Mythos). Version-parsed per family so future releases keep "Max"
        without editing a hardcoded list. (An older revision capped Sonnet at
        High claiming the API 400s effort='max' for non-Opus — stale: the
        Models API capability tree reports max=True for claude-sonnet-4-6 and
        claude-sonnet-5, verified live 2026-07.)"""
        return self._anthropic_version_gate(model_id, (("claude-opus-", "claude-sonnet-"), (4, 6)))

    def _anthropic_supports_xhigh_effort(self, model_id=None):
        """True for Anthropic models that accept effort='xhigh' (between high
        and max) — Opus 4.7+, Sonnet 5+ (the first Sonnet tier with xhigh —
        verified live 2026-07 via the Models API capability tree; Sonnet 4.6
        reports xhigh=False), Haiku 5+ (its tree reports every level,
        2026-10-08), plus the Claude 5 Mythos class (Fable/Mythos)."""
        return self._anthropic_version_gate(model_id, (("claude-opus-",), (4, 7)),
                                            (("claude-sonnet-",), (5, 0)))

    def _anthropic_supports_fast_mode(self, model_id=None):
        """True for Anthropic models that serve fast mode (speed="fast" for up
        to 2.5x output speed at 2x the per-token price; constants.py's
        ANTHROPIC_FAST_MODE_BETA comment has the dates) — Opus 5 and Opus
        5.5, version-parsed as the window ANTHROPIC_FAST_OPUS_VERSIONS, from
        (5, 0) up to but NOT including (5, 6), and since 2026-11-10 Claude
        Fable 5.2 / Mythos 5.2, parsed as Fable / Mythos >= (5, 2) (the
        fast-mode page lists exactly those for the Claude API; 5.1 and 5
        have no fast mode) — so a later Fable keeps the Fast checkbox
        without a new entry. A later OPUS does not, since 2026-12-22: Opus
        5.6 shipped with no fast mode on the Claude API (speed="fast" is a
        400 there, probed live that day), and until then the open gate
        offered it the box. The Opus floor was (4, 8) until 2026-12-04: Opus 4.8's fast
        mode was removed on 2026-11-30 and speed="fast" is a 400 there now
        (probed live), as it always was on 4.7; 4.6 silently runs standard
        — all below the gate. A dated snapshot's date in the
        minor slot does not count (claude-opus-4-20250514 is a retired 4.0,
        not a 4.<date>; a dated 5.2 snapshot clamps to minor 0 and would
        FAIL the Fable gate — none is served, and the Opus rule has the same
        shape); the reactive 400 rung in _stream_anthropic_call backstops
        anything this over-admits — at a price, which is why the Opus gate
        no longer guesses: that rung learns fast mode off for the whole
        SESSION, every other model's included. Probed live 2026-11-10:
        claude-fable-5-2 served usage.speed="fast" with and without the
        beta header."""
        if self.provider != "Anthropic":
            return False
        mid = model_id or self.model or ""
        opus_floor, opus_ceiling = ANTHROPIC_FAST_OPUS_VERSIONS
        for families, floor, ceiling in (
                (("claude-opus-",), opus_floor, opus_ceiling),
                (("claude-fable-", "claude-mythos-"), (5, 2), None)):
            version = self._parse_claude_major_minor(mid, families)
            if version is None:
                continue
            major, minor = version
            if minor >= 100:
                minor = 0   # claude-opus-5-20260724: a date, not a minor
            return (major, minor) >= floor and (ceiling is None or (major, minor) < ceiling)
        return False

    def _anthropic_fast_active(self, model_id=None):
        """True when this run should send speed="fast": the speed asked for
        is fast, the model serves fast mode, and the session has not learned
        the surface off (a 400 naming speed / fast-mode adds "speed" to
        _anthropic_unsupported — an org without access, or a model the
        version gate over-admitted). The speed asked for is the Model
        upgrade's own (`_upgrade_fast`, set by `_upgrade_apply` for the rest
        of an upgraded run and None otherwise — 2026-11-10, model_upgrade_mixin
        has the why) ahead of the instruction's Fast checkbox, `fast_mode`.
        Shared by the live request (_stream_anthropic_call), the Debug dump
        (_payload_for_display), the title / cost-log param summary and the
        upgrade's pricing check, so all of them tell one story."""
        wanted = getattr(self, "_upgrade_fast", None)
        if wanted is None:
            wanted = bool(getattr(self, "fast_mode", False))
        return (wanted
                and self._anthropic_supports_fast_mode(model_id)
                and "speed" not in getattr(self, "_anthropic_unsupported", set()))

    def _anthropic_mode_values(self, model_id=None):
        """Thinking-mode combobox values for an Anthropic adaptive model.
        Always-on models (Fable / Mythos 5, Opus 5.5+, Sonnet 5.6+) get no
        "Off" entry; Xhigh and Max appear only where the API accepts them."""
        values = [] if self._is_anthropic_always_on_thinking(model_id) else ["Off"]
        values += ["Adaptive", "Low", "Medium", "High"]
        if self._anthropic_supports_xhigh_effort(model_id):
            values.append("Xhigh")
        if self._anthropic_supports_max_effort(model_id):
            values.append("Max")
        return values

    def _is_anthropic_haiku_5(self, model_id=None):
        """True for the Haiku 5 generation — claude-haiku-5-5 (live
        2026-10-07, audited 2026-10-08) and any later Haiku, version-parsed
        as Haiku major >= 5 so a dated snapshot rides along and Haiku 4.5
        keeps its manual budget. The first Haiku with the Claude 5 request
        contract: ADAPTIVE thinking only (the budget form is HTTP 400:
        '"thinking.type.enabled" is not supported for this model'), on by
        default when the param is omitted, an explicit disable accepted at
        effort high or below (400 at xhigh / max — "Off" sends no effort, so
        the UI keeps its Off rung), effort low..max (default MEDIUM, as on
        Opus 5.5), and no sampling params ('`temperature` is deprecated for
        this model' — any value but 1). Every fact probed live 2026-10-08
        against the Models API capability tree and the real endpoint. Read
        by the adaptive / temperature / on-by-default / xhigh / max helpers
        below and by _anthropic_fable_features (the thinking binding, no
        fallbacks) and _anthropic_server_tools (the current triple)."""
        if self.provider != "Anthropic":
            return False
        mid = model_id or self.model or ""
        version = self._parse_claude_major_minor(mid, ("claude-haiku-",))
        return version is not None and version >= (5, 0)

    def _is_anthropic_sonnet_55(self, model_id=None):
        """True for Claude Sonnet 5.5 (claude-sonnet-5-5, live 2026-09-28)
        and any later Sonnet — version-parsed as Sonnet (5, 5) or above, a
        dated snapshot's date in the minor slot not counting — the Sonnet
        that changed the off switch. THE OFF SHAPE IS 5.5'S ALONE (since
        2026-12-22): Sonnet 5.6 has no off switch at all — between_tools is
        a 400 there too — and is in the always-on class
        (_is_anthropic_always_on_thinking), so neither builder's off branch
        is ever reached for it or a later Sonnet; what this still answers
        for them is the binding and the fallbacks, which the always-on
        class takes anyway. The Models API tree (read 2026-11-02:
        thinking.types.disabled unsupported, between_tools supported — the
        only served model with that pair) and the 15-request probe of
        2026-10-14 (for SelfBot, US$0.03) agree: an explicit disable is HTTP
        400 ('To turn thinking off on this model, send "thinking": {"type":
        "between_tools"}'); `between_tools` — no extended thinking, the short
        notes between tool calls back as thinking blocks — is accepted at
        effort high or below only and with NO other field inside `thinking`
        (display / budget / block_binding each a 400; the binding's beta
        HEADER alone tolerated); adaptive thinking takes the binding and the
        summarized display; `fallbacks: "default"` is accepted beside either
        shape (a model list refused); the budget form and any temperature
        but 1 are 400; the 20260209 triple is accepted. Read by the Anthropic
        caller's off branch and the Debug dump (the Off shape) and by
        _anthropic_fable_features (the binding and the fallbacks); the Off
        rung stays in the picker. Until 2026-11-02 MyAgent sent it the
        explicit disable — a 400 on call 1 for an instruction pinned to it
        with Thinking Off (none of the four pinned that day was)."""
        if self.provider != "Anthropic":
            return False
        mid = model_id or self.model or ""
        version = self._parse_claude_major_minor(mid, ("claude-sonnet-",))
        if version is None:
            return False
        major, minor = version
        if minor >= 100:
            minor = 0   # claude-sonnet-5-20260629: a date, not a minor
        return (major, minor) >= (5, 5)

    def _is_anthropic_adaptive_model(self, model_id=None):
        """True for Anthropic models that use ADAPTIVE thinking (the {type:adaptive}
        + output_config effort API) rather than a manual token budget — Opus 4.6+,
        Sonnet 4.6+ and Haiku 5+ (_is_anthropic_haiku_5, 2026-10-08). Parses claude-(opus|sonnet)-<major>-<minor> >= (4, 6) so
        DATED snapshots (e.g. claude-sonnet-4-6-20260101) and future minors are
        detected without editing the exact-match ADAPTIVE_THINKING_MODELS set —
        the API returns some Claude IDs dated and some undated (verified live), so
        exact-match alone silently drops the thinking UI for a dated adaptive
        model. Mirrors the version parsing in _anthropic_supports_max_effort /
        _anthropic_rejects_temperature. Models < 4.6 (Opus/Sonnet 4.5) fall
        through to the MANUAL prefix check, exactly as before."""
        return self._anthropic_version_gate(model_id, (("claude-opus-", "claude-sonnet-"), (4, 6)))

    def _is_gemini_thinking_model(self, model_id=None):
        # No "lite" carve-out: the Flash-Lite tiers are thinking-capable too
        # (verified live 2026-07 — see GEMINI_THINKING_PREFIXES).
        mid = model_id or self.model
        return any(mid.startswith(p) for p in GEMINI_THINKING_PREFIXES)

    def _gemini_uses_thinking_level(self, model_id=None):
        """True for Gemini models that take ThinkingConfig.thinking_level
        (Gemini 3+); False for 2.5, which still requires the legacy
        thinking_budget — sending thinking_level to a 2.5 model is HTTP 400
        "Thinking level is not supported for this model", while 3.x tolerates
        either style (both verified live 2026-07). Non-versioned "-latest"
        aliases float to 3.x+ models, so anything without a parsable version
        defaults to True — as do unknown future generations."""
        mid = model_id or self.model or ""
        try:
            return float(mid.split("-")[1]) >= 3
        except (IndexError, ValueError):
            return True

    def _gemini_thinking_levels(self, model_id=None):
        """The thinking levels the editor's strength box offers a Gemini
        model, lowest first: low / medium / high, and xhigh on the tiers
        MyAgent offers it on (GEMINI_XHIGH_PREFIXES — Gemini Helium under
        both its ids, 2026-12-27). Model Setup's upgrade levels are these
        too. What a run SENDS is GeminiMixin._gemini_thinking_config's
        business, which reads the same tuple: a run started without the
        editor never passes through here."""
        mid = str(model_id or self.model or "")
        levels = ["low", "medium", "high"]
        if mid.startswith(GEMINI_XHIGH_PREFIXES):
            levels.append("xhigh")
        return levels

    def _restore_model_params(self, entry, state_file=False):
        """Restore provider, model, temperature, and thinking settings from an instruction entry or state file."""
        has_widgets = self._has_model_widgets()
        # Provider/model drift warnings are queued immediately AND stashed here:
        # _start_agent clears the whole output window right after -l auto-launch,
        # erasing anything queued during restore, so stream_worker re-posts these
        # at run start (the 2026-07-25 FNE incident: a Heartbeat-launched run
        # silently substituted grok for kimi-k3 with no visible trace).
        self._model_drift_warnings = []
        # Restore provider first (model list depends on it)
        provider_key = "provider"
        saved_provider = entry.get(provider_key, "Anthropic")
        # Legacy provider labels, renamed 2026-07-25 to company names (matching
        # the Anthropic/OpenAI/xAI convention; the MODEL ids are unchanged) —
        # instructions/state saved under the old names keep working.
        saved_provider = {"Kimi": "Moonshot", "Gemini": "Google"}.get(
            saved_provider, saved_provider)
        if saved_provider != self.provider:
            can_switch = (saved_provider == "Anthropic" and self._has_anthropic) or \
                         (saved_provider == "OpenAI" and self._has_openai) or \
                         (saved_provider == "Google" and self._has_gemini) or \
                         (saved_provider == "xAI" and self._has_xai) or \
                         (saved_provider == "Moonshot" and self._has_kimi) or \
                         (saved_provider == "Ollama" and self._has_ollama)
            if can_switch:
                self.provider = saved_provider
                self._provider_var.set(saved_provider)
                self.available_models = self._fetch_models_for_provider()
                self._model_id_list = self.available_models
                display_names = [self._get_display_name(mid) for mid in self._model_id_list]
                if has_widgets:
                    self._model_combo["values"] = display_names
            else:
                # Silent provider drift is dangerous for unattended -l runs (the
                # instruction's model is quietly ignored) — say why it happened.
                drift = (f"⚠ Instruction wants provider {saved_provider} but it is "
                         f"unavailable (API key not set in this environment?) — "
                         f"staying on {self.provider}\n")
                self._model_drift_warnings.append(drift)
                self._warn(drift)
        # Restore model (fall back to the provider's curated default if the
        # saved model is neither in the picker nor served by the provider)
        model_key = "last_model" if state_file else "model"
        model = entry.get(model_key, "")
        served = (getattr(self, "_served_model_ids", None) or {}).get(self.provider) or ()
        if model and model in self.available_models:
            self.model = model
            self._model_var.set(self._get_display_name(model))
        elif model and model in served:
            # Hidden from the picker (a retiring / deprecated id, or an alias)
            # yet still served: a pinned instruction runs on it until the
            # provider's real shutdown — the retirement policy, which drops a
            # retiring model from picker and pricing only. It used to be
            # swapped for the default like a model of another provider.
            self.model = model
            self._model_var.set(self._get_display_name(model))
            if not state_file:
                note = (f"⚠ {model} is hidden from the model picker (retiring or "
                        f"deprecated) but still served — running it as pinned; "
                        f"re-point this instruction before {self.provider} retires it\n")
                self._model_drift_warnings.append(note)
                self._warn(note)
        elif self.available_models:
            # Fall back to the provider's curated default, not available_models[0]:
            # fetched lists are sorted, and lexicographic-first can be a terrible
            # pick (xAI's sorted to grok-4.20-0309-non-reasoning, which is how the
            # 2026-07-25 FNE run ended up on a pinned non-reasoning variant — that
            # id left the picker 2026-10-17, and the pinned grok-4.20 reasoning
            # variant sorts first now).
            fallback = self._default_model_for_provider(self.provider)
            if fallback not in self.available_models:
                fallback = self.available_models[0]
            if model and not state_file:
                drift = (f"⚠ Saved model {model} not available for {self.provider} — "
                         f"falling back to {fallback}\n")
                self._model_drift_warnings.append(drift)
                self._warn(drift)
            self.model = fallback
            self._model_var.set(self._get_display_name(self.model))
        # Restore temperature
        temp = entry.get("temperature")
        if temp is not None:
            self.temperature = max(0.0, min(1.0, float(temp)))
            self._temp_var.set(self.temperature)
        # Restore thinking
        if "thinking_enabled" in entry:
            self.thinking_enabled = entry["thinking_enabled"]
            self.thinking_effort = entry.get("thinking_effort", "high")
            self.thinking_budget = entry.get("thinking_budget", 8192)
            # Restore thinking_mode with backward compat from old entries
            if "thinking_mode" in entry:
                self.thinking_mode = entry["thinking_mode"]
            elif self.thinking_enabled:
                # Old format: map thinking_enabled + thinking_effort → thinking_mode
                self.thinking_mode = self.thinking_effort  # low/medium/high/max
            else:
                self.thinking_mode = "off"
            self._thinking_var.set(self.thinking_enabled)
            # Capitalize thinking_mode for display; handle special values
            if self.thinking_mode == "off":
                self._thinking_mode_var.set("Off")
            elif self.thinking_mode == "none":
                self._thinking_mode_var.set("None")
            else:
                self._thinking_mode_var.set(self.thinking_mode.capitalize())
            support = self._model_supports_thinking()
            if support is None:
                self._thinking_var.set(False)
                self.thinking_enabled = False
                self.thinking_mode = "off"
                self._thinking_mode_var.set("Off")
            elif support == "adaptive" and self.provider == "Anthropic":
                # Adaptive model: _on_model_selected will show/hide correct widgets
                pass
            elif support == "extended":
                # GPT-5.1+: _on_model_selected will show mode combobox
                pass
            else:
                # Manual or OpenAI: restore strength combo
                if support == "adaptive":
                    self._thinking_strength_var.set(self.thinking_effort)
                elif support == "manual":
                    for k, v in BUDGET_PRESETS.items():
                        if v == self.thinking_budget:
                            self._thinking_strength_var.set(k)
                            break
            # Let _on_model_selected handle widget visibility and state
            if has_widgets:
                self._on_model_selected()
            else:
                self._on_thinking_toggled()
        # Restore text verbosity
        self.text_verbosity = entry.get("text_verbosity", "medium")
        self._text_verbosity_var.set(self.text_verbosity.capitalize())
        # Restore fast mode (Anthropic Opus 5+ / Fable 5.2; an entry saved before the
        # checkbox existed loads with it off). The var is getattr-guarded for
        # the bare test hosts that predate it — the real App always has it.
        self.fast_mode = bool(entry.get("fast_mode", False))
        if getattr(self, "_fast_var", None) is not None:
            self._fast_var.set(self.fast_mode)
        self._update_title()

    def _on_thinking_toggled(self):
        self.thinking_enabled = self._thinking_var.get()
        if self._has_model_widgets():
            # Reset and re-pack all widgets in correct order via _on_model_selected
            self._on_model_selected()
        self._save_last_state()

    def _update_thinking_strength_options(self):
        if not self._has_model_widgets():
            return
        support = self._model_supports_thinking()
        if support == "adaptive":
            if self.provider == "OpenAI" and self._is_gpt5_family() and self._parse_gpt5_minor() == 0:
                values = ["minimal", "low", "medium", "high"]
            elif self.provider == "OpenAI":
                values = ["low", "medium", "high"]
            elif self.provider == "Google":
                # Per model since 2026-12-27: Helium's ladder has a fourth
                # rung, xhigh. The correction below is what steps a saved
                # xhigh down to high when the model moves to a tier without it.
                values = self._gemini_thinking_levels()
            else:
                values = list(EFFORT_LEVELS)
            self._thinking_strength_combo["values"] = values
            if self._thinking_strength_var.get() not in values:
                self._thinking_strength_var.set(self.thinking_effort if self.thinking_effort in values else "high")
            # What the combo shows is what is sent and saved: an effort this
            # ladder lacks (Anthropic Xhigh, then Provider → Google) used to
            # stay in thinking_effort — the wire sent the provider's own map
            # of it (Gemini: MEDIUM) while the title and a SAVE said "xhigh".
            # (OpenAI / Google only: the strength IS their wire value; the
            # boolean-toggle kinds never send it.)
            if self.provider in ("OpenAI", "Google") and self.thinking_effort not in values:
                self.thinking_effort = self._thinking_strength_var.get()
        elif support == "manual" and self.provider == "Ollama":
            # An Ollama level model: the combo shows the rung the request
            # builder sends for the saved effort (its nearest-rung rule), and
            # thinking_effort follows, so a SAVE keeps what is sent. A boolean
            # Ollama model never shows the combo; nothing to fill.
            levels = self._ollama_think_levels()
            if levels:
                self._thinking_strength_combo["values"] = list(levels)
                wire = self._ollama_nearest_level(self.thinking_effort, levels)
                self._thinking_strength_var.set(wire)
                self.thinking_effort = wire
        elif support == "manual":
            values = list(BUDGET_PRESETS.keys())
            self._thinking_strength_combo["values"] = values
            current = self._thinking_strength_var.get()
            if current not in values:
                for k, v in BUDGET_PRESETS.items():
                    if v == self.thinking_budget:
                        self._thinking_strength_var.set(k)
                        break
                else:
                    self._thinking_strength_var.set("8K")

    def _on_thinking_strength_changed(self):
        val = self._thinking_strength_var.get()
        support = self._model_supports_thinking()
        if support == "adaptive" or self.provider == "Ollama":
            self.thinking_effort = val      # Ollama level models: the `think` rung
        elif support == "manual":
            self.thinking_budget = BUDGET_PRESETS.get(val, 8192)
        self._update_title()
        self._save_last_state()

    def _on_thinking_mode_changed(self):
        """Handle adaptive thinking mode combobox selection."""
        val = self._thinking_mode_var.get()
        mode = val.lower()  # "off", "none", "adaptive", "low", "medium", "high", "max", "xhigh"
        self.thinking_mode = mode
        if mode in ("off", "none"):
            self.thinking_enabled = False
            self._thinking_var.set(False)
            self.thinking_effort = mode  # "off" for Anthropic, "none" for OpenAI
        else:
            self.thinking_enabled = True
            self._thinking_var.set(True)
            if mode == "adaptive":
                self.thinking_effort = "high"  # internal default, but not sent to API
            else:
                self.thinking_effort = mode  # low/medium/high/max/xhigh/minimal
        # Update temp visibility — pack right after mode combo to maintain order
        # (temp_label and temp_spin were already forgotten by _forget_all_model_widgets,
        #  so packing here places them directly after the mode combo)
        if self._has_model_widgets():
            show_temp = False
            if self.provider == "xAI":
                # xAI accepts temperature alongside reasoning (Gemini-style);
                # _stream_xai_call drops it reactively if a model refuses.
                show_temp = True
            elif self.provider == "Moonshot":
                # Every Kimi model fixes sampling server-side (a 400 to send)
                # — including kimi-k3 on its None rung (2026-09-23), which
                # the generic "none shows temperature" rule below would
                # otherwise have surfaced.
                show_temp = False
            elif mode in ("off", "none"):
                if self.provider == "Anthropic" and self._anthropic_rejects_temperature():
                    show_temp = False  # Opus 4.7+ removed temperature (400 if sent)
                elif self.provider != "OpenAI" or not (self._is_gpt5_family()
                                                        or self._is_gpt6_family()):
                    show_temp = True  # non-gpt5/gpt-6 models
                elif mode == "none" and self._gpt5_supports_temp_at_none():
                    show_temp = True  # gpt-5.4+ and gpt-6-sol / luna with effort=none
            if show_temp:
                self._temp_label.pack(side=tk.LEFT, padx=(10, 5))
                self._temp_spin.pack(side=tk.LEFT, padx=(0, 10))
            else:
                self._temp_label.pack_forget()
                self._temp_spin.pack_forget()
        self._update_title()
        self._save_last_state()

    def _on_verbosity_changed(self):
        self.text_verbosity = self._text_verbosity_var.get().lower()
        self._update_title()
        self._save_last_state()

    def _on_fast_toggled(self):
        self.fast_mode = bool(self._fast_var.get())
        self._update_title()
        self._save_last_state()

    def _get_model_param_summary(self):
        """Build a compact string of the parameters actually in effect for
        the current provider/model. Mirrors the per-model widget-visibility
        logic in _on_model_selected so the title reflects what's truly being
        sent to the API — not a generic dump of every possible parameter."""
        parts = []
        support = self._model_supports_thinking()
        mode = (self.thinking_mode or "").lower()

        if support == "adaptive" and self.provider == "Anthropic":
            if mode == "off" and self._is_anthropic_always_on_thinking():
                # Always-on model (Fable / Mythos 5, Opus 5.5+, Sonnet 5.6+):
                # a stale "off" is sent as adaptive
                parts.append("mode=Adaptive")
            else:
                parts.append(f"mode={mode.capitalize() or 'Off'}")
                if mode == "off" and not self._anthropic_rejects_temperature():
                    parts.append(f"temp={self.temperature:g}")
            # Fast mode changes every token's price (2x), so the title and the
            # cost log's PARAMETERS field must say when the run asks for it —
            # gated by the same _anthropic_fast_active the wire uses, so a
            # session that learned the surface off stops claiming it.
            if self._anthropic_fast_active():
                parts.append("speed=fast")
        elif support == "extended" and self.provider == "OpenAI":
            # Report the effort that actually goes on the wire: the request
            # builder maps a stale value onto the nearest rung this model
            # accepts (None/minimal → Low on gpt-6-astra, minimal → Low and
            # off → None on 5.1+ and gpt-6-sol / luna, a Max above the
            # ceiling → the top rung).
            shown = self._openai_effective_effort()
            parts.append(f"reasoning={shown.capitalize()}")
            if self._has_openai_verbosity():
                parts.append(f"verbosity={self.text_verbosity}")
            if shown == "none" and self._gpt5_supports_temp_at_none():
                parts.append(f"temp={self.temperature:g}")
        elif support == "extended" and self.provider == "xAI":
            # Mirror _xai_model_params: the effort that goes on the wire (a
            # stale saved value → the nearest rung) + temperature always sent.
            parts.append(f"reasoning={self._xai_effective_effort().capitalize()}")
            parts.append(f"temp={self.temperature:g}")
        elif support == "extended" and self.provider == "Moonshot":
            # The K3 line: reasoning_effort only — Kimi never takes temperature.
            # The effort that goes on the wire (_kimi_reasoning_effort, the
            # builder's own coercion), not the raw saved mode: a stale
            # "adaptive" was logged as Adaptive while "high" was sent.
            wire = self._kimi_reasoning_effort(self._kimi_reasoning_values() or ["max"])
            parts.append(f"reasoning={wire.capitalize()}")
        elif support is not None:
            if self.thinking_enabled:
                if self.provider == "Ollama" and self._ollama_think_levels():
                    # A level model: the rung the request builder sends.
                    parts.append(f"thinking={self._ollama_think_value()}")
                elif self.provider in ("Ollama", "Moonshot"):
                    # Boolean thinking toggles — no strength knob (Ollama's
                    # `think` flag; Kimi k2.6/k2.5's enabled/disabled).
                    parts.append("thinking=on")
                elif support == "manual" and self.provider == "Anthropic":
                    # Anthropic manual (Haiku 4.5 / Sonnet 4.5 / older) uses a
                    # token budget (1K/4K/8K/16K/32K). thinking_effort is stale
                    # for these — use thinking_budget reverse-mapped to its label.
                    label = next(
                        (k for k, v in BUDGET_PRESETS.items() if v == self.thinking_budget),
                        f"{self.thinking_budget}tok",
                    )
                    parts.append(f"thinking={label}")
                else:
                    # Gemini / OpenAI adaptive (gpt-5 reasoning pre-5.1) — effort string.
                    # On Google it is the effort the wire carries for it
                    # (2026-12-27): an xhigh saved for Gemini Helium is sent
                    # as high to any other tier, and a run started without
                    # the editor — which is what corrects the saved value —
                    # was titled and logged "thinking=xhigh" all the same.
                    effort = self.thinking_effort
                    if self.provider == "Google":
                        effort = gemini_effort_sent(effort, self.model)
                    parts.append(f"thinking={effort}")
                if self.provider in ("Google", "Ollama"):
                    parts.append(f"temp={self.temperature:g}")
            else:
                parts.append("thinking=off")
                if (self.provider != "Moonshot"
                        and not (self.provider == "OpenAI"
                                 and self._is_openai_reasoning_model())):
                    parts.append(f"temp={self.temperature:g}")
            if self._has_openai_verbosity():
                parts.append(f"verbosity={self.text_verbosity}")
        else:
            if self.provider == "Moonshot":
                # k2.7-code: thinking is always on server-side, no knob, and
                # temperature is never sent for any Kimi model.
                parts.append("thinking=always-on")
            elif not self._is_gpt5_chat_model():
                parts.append(f"temp={self.temperature:g}")
            if self._has_openai_verbosity():
                parts.append(f"verbosity={self.text_verbosity}")

        # A run moved to a stronger model from an Agent Request reply on
        # (model_upgrade_mixin) says which model it started on and at which
        # call it left it — in the title, and in the cost log's PARAMETERS
        # field, whose MODEL field carries the model the run ended on. One
        # token, so the comma-joined log field cannot split.
        upgraded = getattr(self, "_upgrade_summary_part", None)
        if upgraded is not None and upgraded():
            parts.append(upgraded())

        return " ".join(parts)

    def _update_title(self):
        model_display = self._get_display_name(self.model)
        param_summary = self._get_model_param_summary()
        param_suffix = f" | {param_summary}" if param_summary else ""
        model_info = f"{self.provider} / {model_display}{param_suffix}"
        inst_num = getattr(self, '_instance_num', 1)
        suffix = f" ({inst_num})" if inst_num > 1 else ""
        # Same at-a-glance signal as TodoList: instructions/skills live in the
        # OneDrive-shared dir (not the repo-root solo fallback)
        synced = " — synced" if STORES_SYNCED else ""
        if self.agent_instruction_name:
            self.root.title(f"My Agent{suffix} — {self.agent_instruction_name}  [{model_info}]{synced}")
        else:
            self.root.title(f"My Agent{suffix}  [{model_info}]{synced}")
