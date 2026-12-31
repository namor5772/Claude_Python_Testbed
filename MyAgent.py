import sys
IS_WINDOWS = sys.platform == "win32"

import ctypes
if IS_WINDOWS:
    # DPI awareness for desktop automation. Must run before any window creation.
    # Prefer PER_MONITOR_AWARE_V2 (DPI_AWARENESS_CONTEXT = -4) over v1:
    # v1 PROCESS_PER_MONITOR_DPI_AWARE is broken for multi-monitor setups with
    # mixed DPIs — a 2560x1440 @ 225% secondary next to a 100% primary reports
    # as ~1138x640 in EnumDisplayMonitors under v1, causing ImageGrab to return
    # a low-res image and mouse clicks to land in the wrong place. V2 gives
    # consistent physical pixels across all monitors regardless of per-monitor DPI.
    # V2 is available on Windows 10 1703+ and Windows 11.
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(
            ctypes.c_void_p(-4)  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
        )
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)  # v1 fallback
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass

import tkinter as tk
from tkinter import messagebox
import anthropic
import openai
from google import genai
import httpx
import queue
import os
import urllib.request

from myagent.constants import (
    DEFAULT_GEOMETRY, DEFAULT_SYSTEM_PROMPT, DEFAULT_INSTRUCTION,
    XAI_DEFAULT_BASE_URL, KIMI_DEFAULT_BASE_URL, OLLAMA_READ_TIMEOUT,
    OLLAMA_DEFAULT_BASE_URL, _HAS_OLLAMA, _HAS_MCP, AGENT_STATE_FILE, _BASE_DIR,
    PERIODIC_SAVE_MS,
)
from myagent.ui_mixin import UIMixin
from myagent.state_mixin import StateMixin
from myagent.instructions_mixin import InstructionsMixin
from myagent.skills_mixin import SkillsMixin
from myagent.streaming_mixin import StreamingMixin
from myagent.anthropic_mixin import AnthropicMixin
from myagent.openai_mixin import OpenAIMixin
from myagent.gemini_mixin import GeminiMixin
from myagent.xai_mixin import XAIMixin
from myagent.kimi_mixin import KimiMixin
from myagent.ollama_mixin import OllamaMixin
from myagent.mcp_mixin import MCPMixin
from myagent.gmail_mixin import GmailMixin
from myagent.protonmail_mixin import ProtonMailMixin
from myagent.outlook_mixin import OutlookMixin
from myagent.document_mixin import DocumentMixin
from myagent.file_mixin import FileMixin
from myagent.desktop_mixin import DesktopMixin
from myagent.browser_mixin import BrowserMixin
from myagent.excel_mixin import ExcelMixin
from myagent.physical_mixin import PhysicalMixin
from myagent.safety_mixin import SafetyMixin
from myagent.voice_mixin import VoiceMixin
from myagent.model_upgrade_mixin import ModelUpgradeMixin
from myagent.other_setup_mixin import OtherSetupMixin
from myagent.memory_mixin import MemoryMixin
from myagent.prompt_mixin import PromptMixin
from myagent.chat_mixin import ChatMixin
from myagent.event_loop_mixin import EventLoopMixin
from myagent.keyboard import install_quit_handler

if _HAS_OLLAMA:
    import ollama

# One timeout for the three OpenAI-SDK clients (OpenAI, xAI, Moonshot): 600 s
# for a whole request, 10 s to connect and 120 s between bytes, so a hung
# stream raises instead of waiting for good.
_SDK_TIMEOUT = httpx.Timeout(600.0, connect=10.0, read=120.0)


# ── Main Application ────────────────────────────────────────────────────────

class App(UIMixin, StateMixin, InstructionsMixin, SkillsMixin,
          StreamingMixin, AnthropicMixin, OpenAIMixin, GeminiMixin,
          XAIMixin, KimiMixin, OllamaMixin, MCPMixin, GmailMixin,
          ProtonMailMixin, OutlookMixin, DocumentMixin, FileMixin,
          DesktopMixin, BrowserMixin, ExcelMixin, PhysicalMixin, SafetyMixin,
          VoiceMixin, ModelUpgradeMixin, OtherSetupMixin, MemoryMixin, PromptMixin,
          ChatMixin,
          EventLoopMixin):

    def __init__(self, root, launch_instruction=None, headless=False, result_file=None,
                 extra_file=None, relay_dir=None, prepend_file=None, show_window=False,
                 confirm_wait=None):
        self.root = root
        self._headless = headless
        # --confirm-wait (2026-12-03): how long a confirmation dialog of this
        # run — a command's, a mail action's — waits for a person before the
        # action is refused. None = the flag was not given, and
        # safety_mixin's _confirm_wait_limit decides: no limit for a run
        # started at its window, UNATTENDED_CONFIRM_WAIT_S for one started
        # unattended. A number is that many seconds (0 = never ask: refuse at
        # once, which is what run_instruction passes for a child it answers
        # for), math.inf the `forever` of the command line.
        self._confirm_wait = confirm_wait
        # A confirmation of the current run that nobody answered (the run's
        # later ones are then refused without a dialog), and the reason the
        # last refusal carried when no person gave it.
        self._confirm_unanswered = False
        self._confirm_refusal = ""
        # --show-window (2026-10-28): a --headless run that keeps its main
        # window on screen — a Telegram trigger whose first line starts with
        # "@". Everything else stays headless: no state file written, the
        # auto-close at run end, the unattended-launch rules. The window is a
        # view of the run, not the user's own session.
        self._show_window = bool(show_window)
        # Optional folder (from --relay-dir, set by Heartbeat's Telegram
        # listener on the runs it launches) through which every Agent Request
        # of this run is relayed to the phone and can be answered from it —
        # the file protocol is myagent/relay.py, the dialog side is
        # safety_mixin's do_user_prompt. None for a run started any other way.
        self._relay_dir = relay_dir
        self._relay_seq = 0
        # Optional path (from --result-file) where stream_worker writes a JSON
        # summary of the run's outcome on completion — the return channel for a
        # parent agent's blocking run_instruction(wait=true).
        self._result_file = result_file
        # Optional per-run task addendum (from --extra-file): UTF-8 text appended
        # to the -l instruction as an ADDITIONAL TASK CONTEXT block, so a generic
        # saved instruction can be parameterized per spawn (run_instruction's
        # extra_text). The file is read once here and never deleted by the child.
        self._extra_text = ""
        if extra_file:
            try:
                with open(extra_file, encoding="utf-8") as f:
                    self._extra_text = f.read()
            except OSError:
                pass  # missing/unreadable → run the instruction unmodified
        # Its twin in front (from --prepend-file, 2026-10-28): the Telegram
        # trigger's prompt for an instruction that has no ***** block to
        # rewrite — put before the saved text for this run, the store untouched.
        self._prepend_text = ""
        if prepend_file:
            try:
                with open(prepend_file, encoding="utf-8") as f:
                    self._prepend_text = f.read()
            except OSError:
                pass
        self.root.title("My Agent")
        self._set_geometry(self.root, DEFAULT_GEOMETRY)

        # Check for at least one API key
        self._has_anthropic = bool(os.environ.get("ANTHROPIC_API_KEY"))
        self._has_openai = bool(os.environ.get("OPENAI_API_KEY"))
        self._gemini_api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        self._has_gemini = bool(self._gemini_api_key)
        self._has_xai = bool(os.environ.get("XAI_API_KEY"))
        # Moonshot's own docs use MOONSHOT_API_KEY; the platform's 2026 rebrand
        # to kimi.ai makes KIMI_API_KEY a natural alias — accept both.
        self._kimi_api_key = (os.environ.get("MOONSHOT_API_KEY")
                              or os.environ.get("KIMI_API_KEY"))
        self._has_kimi = bool(self._kimi_api_key)
        # Ollama needs no API key — availability = local server responds on the
        # base URL. A quick HEAD on /api/tags with a short timeout catches the
        # common "Ollama not running" case without blocking UI init if the user
        # has Ollama installed but stopped.
        self._has_ollama = False
        self._ollama_base_url = os.environ.get("OLLAMA_BASE_URL", OLLAMA_DEFAULT_BASE_URL)
        if _HAS_OLLAMA:
            try:
                with urllib.request.urlopen(f"{self._ollama_base_url}/api/tags", timeout=0.5):
                    self._has_ollama = True
            except Exception:
                self._has_ollama = False
        if not (self._has_anthropic or self._has_openai or self._has_gemini
                or self._has_xai or self._has_kimi or self._has_ollama):
            messagebox.showerror(
                "API Key Missing",
                "Please set at least one of ANTHROPIC_API_KEY, OPENAI_API_KEY, "
                "GEMINI_API_KEY, XAI_API_KEY, or MOONSHOT_API_KEY — or start a "
                "local Ollama server.",
            )
            self.root.destroy()
            return

        # Claim an instance number via lock files
        self._instance_num = self._claim_instance_number()
        if self._instance_num == 1:
            self._state_file = AGENT_STATE_FILE
        else:
            self._state_file = os.path.join(_BASE_DIR, f"agent_state_{self._instance_num}.json")
        if self._instance_num > 1:
            self.root.title(f"My Agent ({self._instance_num})")

        # Initialize API clients for available providers
        self.client = anthropic.Anthropic() if self._has_anthropic else None
        self.openai_client = openai.OpenAI(timeout=_SDK_TIMEOUT) if self._has_openai else None
        self.gemini_client = genai.Client(
            api_key=self._gemini_api_key,
            http_options={"timeout": 120_000},  # 120s read timeout to prevent hung streams
        ) if self._has_gemini else None
        # xAI is OpenAI-compatible — same SDK, different base URL and key.
        self.xai_client = openai.OpenAI(
            api_key=os.environ.get("XAI_API_KEY"),
            base_url=XAI_DEFAULT_BASE_URL,
            timeout=_SDK_TIMEOUT,
        ) if self._has_xai else None
        # Moonshot (Kimi) is OpenAI-compatible too, and reached on Chat
        # Completions — same SDK, its own base URL/key, and its own
        # translators (kimi_mixin).
        self.kimi_client = openai.OpenAI(
            api_key=self._kimi_api_key,
            base_url=KIMI_DEFAULT_BASE_URL,
            timeout=_SDK_TIMEOUT,
        ) if self._has_kimi else None
        # Read timeout = the longest silent gap between stream chunks
        # (OLLAMA_READ_TIMEOUT, 900 s by default — constants.py says why the
        # 300 s it was until 2026-10-18 cut a 32B model's prompt prefill
        # short on this hardware): tolerates a cold load and a long prefill,
        # while a request stuck in Ollama's queue behind a wedged instance
        # still raises instead of blocking forever (the SDK default).
        self.ollama_client = ollama.Client(
            host=self._ollama_base_url,
            timeout=httpx.Timeout(OLLAMA_READ_TIMEOUT, connect=10.0),
        ) if self._has_ollama else None
        # The startup provider: the first with a key (or a server), in this order
        self.provider = next(name for name, available in (
            ("Anthropic", self._has_anthropic), ("OpenAI", self._has_openai),
            ("Google", self._has_gemini), ("xAI", self._has_xai),
            ("Moonshot", self._has_kimi), ("Ollama", True)) if available)
        self._openai_model_display_names = {}
        self._gemini_model_display_names = {}
        self._xai_model_display_names = {}
        self._xai_caps = {}  # per-model knob + vision records from /v1/language-models (xai_mixin)
        self._kimi_model_display_names = {}
        self._ollama_model_display_names = {}
        self._model_display_names = {}
        # Per-model cache of OpenAI server-side tools that the model rejected
        # with a 400 BadRequestError. Newer models like gpt-5.2-pro don't support
        # code_interpreter; older models did. The first call learns, subsequent
        # calls in the same session skip the unsupported tool upfront.
        self._openai_unsupported_tools = {}  # model_id → set of unsupported "type" strings
        # The Responses-API providers ("OpenAI", "xAI") that refused the verbatim
        # output items a turn replays (an unverifiable reasoning item, an input[]
        # shape they reject): for them _messages_to_responses rebuilds every
        # assistant turn from its text / tool_use blocks for the rest of the
        # session — the pre-2026-09-30 wire shape, reasoning not carried — and
        # the encrypted reasoning is no longer asked for. Per provider, so one
        # provider's refusal never switches the other's replay off.
        self._responses_replay_off = set()
        # Anthropic models (Opus 4.7+) that removed temperature/top_p/top_k and 400
        # if sent. Same learn-once-skip-after pattern as the OpenAI cache above.
        self._anthropic_no_temperature = set()  # model_ids that rejected temperature
        # Fable/Mythos beta surfaces ("block_binding", "fallbacks") the org turned
        # out not to be enrolled in (a 400 naming them). Learned once per session
        # by _stream_anthropic_call; _anthropic_fable_features stops sending them.
        self._anthropic_unsupported = set()
        # Each Anthropic model's output ceiling (the Models API's max_tokens),
        # filled by _fetch_available_models from the startup listing below
        # and by a 400 naming a lower ceiling; _anthropic_output_cap reads it
        # ahead of the family table for every call's max_tokens.
        self._anthropic_output_caps = {}
        # Kimi models that rejected the reasoning_content round-trip with a 400
        # (a future model without Preserved Thinking support). Learn once, then
        # _kimi_include_reasoning skips sending reasoning back for that model.
        self._kimi_reasoning_rejected = set()
        self.messages = []
        self.queue = queue.Queue()
        self.streaming = False
        self.stop_requested = False
        self.pending_images = []   # list of (base64_data, media_type, filename)
        self._editor_images = []   # working copy while editor is open
        self._screenshot_scale = 1.0
        self._screenshot_offset = (0, 0)  # display origin offset for per-display screenshots
        self._screenshot_dims = (0, 0)    # (width, height) of last screenshot sent to model
        # Per-display "most recent capture" — updated on BOTH full and region
        # captures. Used by mouse_click and find_element so the model can click
        # using coordinates from whatever it most recently saw of that display
        # (full screen or zoomed region).
        self._display_states = {}         # display_idx → (scale, (ox, oy), (w, h))
        self._display_images = {}         # display_idx → raw PNG bytes (pre-grid)
        # Per-display "full display state" — updated ONLY on full-display captures.
        # Used by region screenshots: when the model says "screenshot display=1
        # region (880, 250, 320, 160)", those coordinates are relative to display
        # 1's FULL image, not relative to whatever region was captured most recently.
        # Without this separation, chained region screenshots on the same display
        # would drift through stacked offsets.
        self._display_full_states = {}    # display_idx → (scale, (ox, oy), (w, h))
        self._display_full_images = {}    # display_idx → raw PNG bytes
        self._last_screenshot_bytes = None  # the last resized screenshot, PNG bytes — fallback for find_element when no display specified
        self.debug_enabled = tk.BooleanVar(value=False)
        self.tool_calls_enabled = tk.BooleanVar(value=False)
        self.show_activity = tk.BooleanVar(value=False)
        self.show_thinking = tk.BooleanVar(value=False)
        self.save_thinking = tk.BooleanVar(value=False)
        # Independent toggle for [DIAG] capture/click trace logging — separate
        # from Debug (which shows the API JSON payload). Off by default since
        # 2026-10-23, like Debug (it had been on); tick "Diag" in the main
        # window for the coordinate trail.
        self.diag_enabled = tk.BooleanVar(value=False)
        self.desktop_enabled = tk.BooleanVar(value=False)
        self.browser_enabled = tk.BooleanVar(value=False)
        self.excel_enabled = tk.BooleanVar(value=False)
        self.physical_enabled = tk.BooleanVar(value=False)
        self.meta_enabled = tk.BooleanVar(value=False)
        self.mcp_enabled = tk.BooleanVar(value=False)
        self._init_mcp_state()
        self.google_enabled = tk.BooleanVar(value=False)
        self._google_init_state()
        self.proton_enabled = tk.BooleanVar(value=False)
        self._proton_init_state()
        self.outlook_enabled = tk.BooleanVar(value=False)
        self._outlook_init_state()
        # Conversational mode: when on, MyAgent enforces a chatbot loop by
        # invoking do_user_prompt directly whenever the model ends a turn
        # without calling user_prompt itself. Useful for smaller models that
        # don't reliably follow "always call user_prompt" meta-rules.
        self.conversational_enabled = tk.BooleanVar(value=False)
        # The Agent Request dialog's Auto-send setting: a dictated reply is
        # sent the moment its transcript lands, as if Enter were pressed. Per
        # instruction like the toggles above; its box is the Instruction
        # Editor's since 2026-11-03 (the dialog's own until then), on its own
        # row with Announce, bound to this variable like the model params.
        self.dictation_auto_send = tk.BooleanVar(value=False)
        # The dialog's Announce setting (2026-11-02): whether the dialog says
        # "Please Reply to Agent" aloud as it opens and repeats its reminders
        # until it is answered. Per instruction; ON by default, so an
        # instruction saved before it existed announces. Its box sits beside
        # Auto-send in the editor.
        self.announce_request = tk.BooleanVar(value=True)
        # Hands-free (2026-11-29, from the robot): with it on, an Agent
        # Request dialog listens through the microphone while it waits, and
        # what is said, once the speaker pauses, is sent as the reply — no
        # key pressed (voice_mixin's _VoiceEar). Per instruction and OFF by
        # default: whatever the microphone hears becomes the reply, so it is
        # for a conversational instruction, never one whose questions approve
        # something. Its box sits beside Announce in the editor.
        self.hands_free = tk.BooleanVar(value=False)
        # Memory (2026-11-29, from the robot; memory_mixin): whether runs of
        # the instruction are told what earlier runs remembered and are
        # remembered themselves, and in WHICH memory — '' is the shared one,
        # a name is one of its own. Per instruction (the entry's "memory" /
        # "memory_name"); the editor's Memory box sets both.
        self.memory_enabled = tk.BooleanVar(value=False)
        self.memory_name = ""
        # The system prompt (2026-11-30; prompt_mixin): which one the
        # instruction's runs are sent — '' is the built-in
        # DEFAULT_SYSTEM_PROMPT, a name is one of the named prompts in the
        # shared agent_prompts folder. Per instruction (the entry's
        # "system_prompt"); the editor's Prompt box sets it. The TEXT a run
        # sends is self.system_prompt, set from this as the run starts.
        self.agent_prompt_name = ""
        # The running run's memory: (its Store, the note written when it
        # woke) — None for a run without one and between runs — the block it
        # was told (the Anthropic caller sends it behind the cache marker),
        # and the replies that were spoken, for the transcript the
        # remembering reads.
        self._memory_run = None
        self._run_memory_block = None
        self._heard_replies = []
        # The Memories window and its reload, and the editor's Memory box,
        # while they are open.
        self._memories_window = None
        self._memories_reload = None
        self._memory_combo = None
        # The Skills Manager's Files dialog (2026-11-29): the dialog, its
        # "show this skill" hook and the button whose label counts the files,
        # while they exist.
        self._files_dialog = None
        self._files_show = None
        self._files_button = None
        self._disabled_confirm_patterns = set()
        # Per-instruction hard tool blocklist: names here are stripped from the
        # offered tools AND refused at _execute_tool dispatch — a deterministic
        # guarantee for unattended runs, independent of model compliance.
        self._blocked_tools = set()
        self._playwright = None
        self._browser = None
        self._page = None
        self._edge_process = None
        self.system_prompt = DEFAULT_SYSTEM_PROMPT
        # The system prompt a run's calls send, frozen at START and let go at
        # its end (skills_mixin._freeze_system_prompt); None between runs.
        self._run_system_prompt = None
        self.model = self._default_model_for_provider(self.provider)
        self.temperature = 1.0
        self.thinking_enabled = False
        self.thinking_effort = "high"
        self.thinking_budget = 8192
        self.thinking_mode = "off"  # off/adaptive/low/medium/high/max (for adaptive models)
        self.text_verbosity = "medium"  # low/medium/high (for gpt-5 family)
        self.fast_mode = False  # Anthropic fast mode (Opus 4.8/5/5.5: speed="fast", 2x price)
        # A run upgraded to a stronger model from an Agent Request reply on
        # (model_upgrade_mixin): the run's OWN model fields while the upgrade
        # is active — what _save_last_state keeps writing and what the loop's
        # end restores — else None. _run_call_num is stream_worker's "Call #N"
        # counter, mirrored here so the switch can say which call it left the
        # first model at.
        self._upgrade_original = None
        # The upgrade's own speed while one is active (True = speed="fast"),
        # else None — read by _anthropic_fast_active ahead of fast_mode, which
        # stays the instruction's own and is never rewritten by a switch.
        self._upgrade_fast = None
        self._run_call_num = 0
        # WHICH model the Upgrade box moves to: the live instruction's
        # setting ({"provider", "model", "level", "fast"}; None = its
        # provider's default), per instruction like the Auto-send tick and
        # written through from Model Setup.
        self.upgrade_target = None
        # The window, field and button colours (other_setup_mixin): each
        # the chosen #rrggbb, or None for the platform default — kept in the
        # state file like the window positions, applied by _load_last_state.
        self.theme_bg = None
        self.theme_field = None
        self.theme_button = None
        self.instruction_editor_window = None
        # The editor's Instructions list (2026-09-11): the width of its
        # pane and the sections the user collapsed, both kept in agent_state.json
        self._instr_list_width = None
        self._collapsed_sections = set()
        self.skills_editor_window = None
        self._skills_refresh_list = None
        # The Skills Manager's SKILLS list (2026-10-31), the Instructions
        # list's twin: the list object while the dialog is open, and the
        # sections the user collapsed, kept in agent_state.json too
        self._skills_list = None
        self._skills_collapsed_sections = set()
        # The Skills Manager's Description dialog (2026-10-31, the Notes
        # dialog's twin): the dialog and its text box while open, the draft
        # string while closed, and the name box its title follows
        self._desc_dialog = None
        self._desc_text = None
        self._skill_desc_text = ""
        self._skills_name_entry = None
        self.skills = self._load_skills()
        self.available_models = self._fetch_models_for_provider()

        self._current_response_text = ""
        self._current_thinking_text = ""

        # Agent instruction — the text injected as the first user message
        self.agent_instruction = DEFAULT_INSTRUCTION
        self.agent_instruction_name = ""
        # The applied instruction's Notes (2026-10-20): general information
        # about the instruction, stored in its entry as "notes" and shown in
        # the editor's Notes box — never part of the prompt.
        self.agent_instruction_notes = ""
        # The chat name _start_agent gave the previous run (chat_mixin: the
        # next START replaces it with a fresh one unless the user typed a
        # name) and the current run's chat file stem, the cost log's CHAT.
        self._auto_chat_name = None
        self._run_chat_name = ""
        # The empty chat file an auto name was claimed with, until the run's
        # first save replaces it (chat_mixin._claim_chat_name, 2026-12-03).
        self._chat_claim = None
        # The pane text the chat's .txt was last written with (chat_mixin:
        # START writes the conversation on screen again only if it differs).
        self._chat_saved_text = None

        self.setup_ui()
        self._bind_geometry_tracking()
        self._load_last_state()
        # Defend the restored position against external window managers
        # (FancyZones et al.) that reposition new windows just after they map.
        self._start_geometry_reassert()

        try:
            self._save_last_state()
        except Exception:
            pass
        # A run the previous owner of this instance slot never finished —
        # killed from outside with its in-progress cost record left behind
        # (streaming_mixin) — gets its cost line now, before anything here
        # can start a run of its own.
        self._run_progress_fold_in()
        # This machine's earlier chats, still in the repo-root saved_chats
        # folder, move into the shared one in the background (chat_mixin;
        # the chats live in <OneDrive>/MyAppShare/saved_chats since
        # 2026-10-08). A no-op where no shared dir is in use.
        self._fold_local_chats_in()
        self.root.after(50, self.check_queue)
        self.root.after(PERIODIC_SAVE_MS, self._periodic_save)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        # macOS: Cmd+Q (Tk's application-menu Quit) is the same close — Tk
        # would otherwise end the process at once, skipping the state file,
        # the chat save and the instance lock (keyboard.py; a no-op elsewhere).
        install_quit_handler(self.root, self._on_close)

        # Connect MCP servers once the UI is built. The connect WAITS on the Tk
        # thread (up to 300 s) for every server's handshake — deliberately, so
        # an -l auto-launch sees the MCP tools — so a slow server keeps the
        # freshly drawn window unresponsive until it answers. The mixin
        # no-ops if no mcp_servers.json exists.
        if _HAS_MCP:
            self.root.after(100, self._connect_mcp_servers)

        if self._headless and not self._show_window:
            self.root.withdraw()

        # Auto-launch instruction from -l command-line argument
        self._launch_instruction = launch_instruction
        if self._launch_instruction:
            self.root.after(100, self._auto_launch)


if __name__ == "__main__":
    import argparse
    import signal
    from myagent.constants import UNATTENDED_CONFIRM_WAIT_S
    from myagent.helpers import confirm_wait_seconds    # --confirm-wait's value
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    parser = argparse.ArgumentParser(description="My Agent — autonomous task runner")
    parser.add_argument("-l", "--load", metavar="NAME",
                        help="Load an instruction by name and auto-start the agent")
    parser.add_argument("--headless", action="store_true",
                        help="Run without main window (dialogs still shown when needed)")
    parser.add_argument("--result-file", metavar="PATH",
                        help="Write a JSON result summary (status + final assistant text) "
                             "to PATH when the agentic loop ends — used by a parent "
                             "agent's run_instruction(wait=true)")
    parser.add_argument("--extra-file", metavar="PATH",
                        help="UTF-8 text file appended to the -l instruction as an "
                             "ADDITIONAL TASK CONTEXT block for this run only — used by "
                             "run_instruction's extra_text to parameterize a saved "
                             "instruction per spawn")
    parser.add_argument("--relay-dir", metavar="DIR",
                        help="Folder through which each Agent Request of this run is "
                             "relayed to, and answered from, the Telegram chat — set by "
                             "Heartbeat's listener on the runs it launches (myagent/relay.py)")
    parser.add_argument("--prepend-file", metavar="PATH",
                        help="UTF-8 text file put IN FRONT of the -l instruction's text "
                             "for this run only — Heartbeat's Telegram prompt for an "
                             "instruction without a ***** block to rewrite")
    parser.add_argument("--show-window", action="store_true",
                        help="With --headless: keep the main window on screen while the "
                             "run works — everything else stays headless (no state file, "
                             "auto-close at the end). Heartbeat passes it for a Telegram "
                             "trigger whose first line starts with '@'")
    parser.add_argument("--confirm-wait", metavar="SECONDS", type=confirm_wait_seconds,
                        help="How long a confirmation dialog of this run (a command's, a "
                             "mail action's) waits for a person before the action is "
                             "refused: a number of seconds, 0 to refuse at once without a "
                             "dialog, or 'forever'. Default: forever for a run started at "
                             f"its window, {UNATTENDED_CONFIRM_WAIT_S} for one started with "
                             "--headless or --result-file")
    args = parser.parse_args()
    root = tk.Tk()
    app = App(root, launch_instruction=args.load, headless=args.headless,
              result_file=args.result_file, extra_file=args.extra_file,
              relay_dir=args.relay_dir, prepend_file=args.prepend_file,
              show_window=args.show_window, confirm_wait=args.confirm_wait)
    root.mainloop()
