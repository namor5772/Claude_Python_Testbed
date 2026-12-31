import sys
import os
import datetime
import importlib.util
import subprocess

IS_WINDOWS = sys.platform == "win32"

_HAS_DESKTOP = True
try:
    # On macOS ARM64, rubicon-objc (used by mouseinfo) may fail to find
    # objc_msgSendSuper_stret. Pre-import mouseinfo with the error suppressed
    # so pyautogui falls back gracefully.
    if not IS_WINDOWS:
        try:
            import mouseinfo  # noqa: F401
        except Exception:
            sys.modules["mouseinfo"] = type(sys)("mouseinfo")
    import pyautogui
    from PIL import Image, ImageGrab  # noqa: F401 (capability probe — a missing Pillow must set _HAS_DESKTOP = False)
    # Desktop automation safety settings
    pyautogui.FAILSAFE = True   # move mouse to (0,0) to abort
    pyautogui.PAUSE = 0.1       # small delay between actions
except Exception:
    _HAS_DESKTOP = False
if IS_WINDOWS:
    try:
        import pygetwindow as gw  # noqa: F401
    except Exception:
        pass

# Ollama SDK for local-inference provider (Qwen3 etc). Optional — absence just
# hides the Ollama provider in the UI; import failure is not fatal.
_HAS_OLLAMA = True
try:
    import ollama  # noqa: F401
except Exception:
    _HAS_OLLAMA = False

# MCP (Model Context Protocol) client for connecting to external tool servers
# (filesystem, GitHub, Slack, etc.). Optional — absence hides the MCP checkbox
# and leaves MyAgent's behaviour unchanged. Install via `pip install mcp` to enable.
_HAS_MCP = True
try:
    import mcp  # noqa: F401
except Exception:
    _HAS_MCP = False

# Google API Python client for native Gmail (and future Calendar/Drive) tools.
# Optional — absence hides the Gmail checkbox and disables the gmail_* tools.
# Install via:
#   pip install google-api-python-client google-auth-oauthlib google-auth-httplib2
_HAS_GOOGLE = True
try:
    import googleapiclient  # noqa: F401
    import google_auth_oauthlib  # noqa: F401
except Exception:
    _HAS_GOOGLE = False

# Proton Mail integration via Proton Bridge (IMAP + SMTP over localhost).
# Transport is stdlib (imaplib + smtplib), so this flag is always True on
# CPython. Kept for parity with _HAS_GOOGLE / _HAS_MCP — if a future refactor
# swaps in an external Proton library, the flag flips to gate the checkbox.
# Bridge must be installed and running for the proton_* tools to succeed;
# that's detected at first-call time as a connection error, not a startup check.
_HAS_PROTONMAIL = True

# Outlook / Microsoft 365 mail via the Microsoft Graph API (OAuth through MSAL).
# Optional — absence hides the Outlook checkbox and disables the outlook_* tools.
# Install via:  pip install msal requests
# (requests is usually already present; msal is the only new dependency.)
_HAS_OUTLOOK = True
try:
    import msal  # noqa: F401
except Exception:
    _HAS_OUTLOOK = False

# Excel live-workbook automation via xlwings — drives the REAL Excel
# application (COM on Windows, AppleScript on macOS), so the user watches
# changes land in the open workbook, formulas recalculate, and VBA macros run.
# Optional — absence disables the Excel checkbox and the excel_* tools.
# Install via:  pip install xlwings
# Desktop Excel must also be installed; like Proton Bridge, that's detected
# at first-call time as a clear error, not a startup check.
_HAS_EXCEL = True
try:
    import xlwings  # noqa: F401
except Exception:
    _HAS_EXCEL = False

# Camera capture via OpenCV — the Physical tool set (camera_capture).
# Optional — absence disables the Physical checkbox and the camera tool.
# PROBED, not imported: cv2 is a large native library that nothing needs until
# the first photo (physical_mixin imports it there), the way voice_mixin
# treats sounddevice.
# Install via:  pip install opencv-python
# (the same optional extra that gives find_image_on_screen its matching). A
# camera must also be attached and permitted; like Proton Bridge, that's
# detected at first-call time as a clear error, not a startup check.
_HAS_CAMERA = True
try:
    if importlib.util.find_spec("cv2") is None:
        _HAS_CAMERA = False
except Exception:
    _HAS_CAMERA = False

# The Physical set's second sense (2026-09-22): microphone_listen records
# through `sounddevice` (PortAudio) — the package voice input needs, probed
# the same way — and transcribes with the Voice Setup model.
# Install via:  pip install sounddevice
_HAS_MICROPHONE = True
try:
    if importlib.util.find_spec("sounddevice") is None:
        _HAS_MICROPHONE = False
except Exception:
    _HAS_MICROPHONE = False
# The Physical checkbox is enabled when either sense is installed; each tool
# is offered only when its own package is.
_HAS_PHYSICAL = _HAS_CAMERA or _HAS_MICROPHONE


# ── Tool definitions for the Anthropic API ──────────────────────────────────

TOOLS = [
    {
        "name": "web_search",
        "description": "Search the web for information. Use this to find current information, answer questions about recent events, look up facts, or find relevant websites. Always prefer searching before guessing.",
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The search query",
                }
            },
            "required": ["query"],
        },
    },
    {
        "name": "fetch_webpage",
        "description": "Fetch the full content of a specific webpage URL. Use this after web_search to read a page in detail, or when the user provides a specific URL.",
        "input_schema": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "The URL to fetch",
                }
            },
            "required": ["url"],
        },
    },
    {
        "name": "run_command",
        "description": (
            "Execute a command on the local machine and return its output. "
            "Use this for system tasks like listing files, checking processes, reading/writing files, "
            "getting system info, running scripts, installing software, or any other local operation. "
            "Commands run with the current user's permissions. On Windows this runs PowerShell; on macOS this runs bash. "
            "The command is killed after 'timeout' seconds (default 30) — pass a larger timeout for slow "
            "commands like compiles, installers, or test suites. "
            "IMPORTANT: When launching GUI applications, use Start-Process (Windows) or 'open -a' (macOS) "
            "so the command returns immediately instead of blocking."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "The command to execute",
                },
                "timeout": {
                    "type": "integer",
                    "description": (
                        "Seconds to wait before the command and its whole process tree are killed "
                        "(default 30, min 5, max 600). Use a larger value for builds, installs, or test runs."
                    ),
                },
            },
            "required": ["command"],
        },
    },
    {
        "name": "csv_search",
        "description": (
            "Search a delimited text file (CSV, TSV, TXT, etc.) for records matching a value. "
            "The file must have a header row. You can search a specific column or all columns. "
            "Returns matching rows as formatted text. Use this whenever the user asks to find, "
            "look up, or filter data in a CSV, TSV, or delimited text file."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "file_path": {
                    "type": "string",
                    "description": "Absolute path to the file (CSV, TSV, TXT, etc.)",
                },
                "delimiter": {
                    "type": "string",
                    "description": "Column delimiter character. Use ',' for CSV (default), '\\t' for tab-separated, '|' for pipe-separated, ';' for semicolons. If omitted, auto-detects from file content.",
                },
                "search_value": {
                    "type": "string",
                    "description": "The value to search for",
                },
                "column": {
                    "type": "string",
                    "description": "Column heading to search in. If omitted, searches all columns.",
                },
                "match_mode": {
                    "type": "string",
                    "enum": ["contains", "exact", "starts_with"],
                    "description": "How to match: 'contains' (default), 'exact', or 'starts_with'. All modes are case-insensitive.",
                },
                "max_results": {
                    "type": "integer",
                    "description": "Maximum number of matching rows to return (default 50).",
                },
            },
            "required": ["file_path", "search_value"],
        },
    },
    {
        "name": "read_document",
        "description": (
            "Extract text content from a locally-saved file. Provider-agnostic — "
            "operates on any local path regardless of where the file came from. "
            "Natively handles:\n"
            "• PDF (.pdf) — via pypdf; returns text per page, page_count, "
            "metadata (title/author/dates) when present. Pass optional 'pages' "
            "param (e.g. '1-5' or '3' or '1,3,5-7', 1-indexed) for partial reads.\n"
            "• DOCX (.docx) — via python-docx; captures paragraphs AND table "
            "cells in document order, with tables rendered as '|'-separated rows. "
            "Returns paragraph_count, table_count, and core metadata.\n"
            "• HTML (.html/.htm/.xhtml) — uses the same HTMLTextExtractor as the "
            "mail tools (strips script/style content, adds newlines at block "
            "tags, decodes entities).\n"
            "• Plain text formats (.txt/.md/.log/.json/.yaml/.csv/.tsv/.xml/"
            ".py/.js/.sh/etc.) — read directly with UTF-8.\n"
            "• Unknown extensions — tries UTF-8 first (catches mislabelled text "
            "files), falls back to a hex preview of the first 256 bytes.\n"
            "\n"
            "Common pairing: download an email attachment with "
            "proton_get_attachment / gmail_get_attachment (writes to save_to), "
            "then call read_document on that path. Output is JSON with text "
            "(truncated at max_chars, default 50000), text_truncated flag, "
            "format, size_bytes, mime_type, plus format-specific extras.\n"
            "\n"
            "For formats NOT handled natively (XLSX, ZIP archives, audio/video, "
            "RTF, EPUB, scanned-image PDFs needing OCR, etc.), fall back to "
            "run_command with the appropriate CLI tool: 'unzip -l <file>' for "
            "ZIPs, 'pandoc <file> -t plain' for RTF/EPUB/ODT, 'ffprobe <file>' "
            "for audio/video, 'file <file>' to sniff unknown binaries. "
            "Encrypted PDFs are detected and reported clearly rather than "
            "silently returning empty text."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Absolute path to the local file (e.g. '/tmp/invoice.pdf')",
                },
                "max_chars": {
                    "type": "integer",
                    "description": "Maximum characters to return in 'text' (default 50000). Reduce for previews; raise carefully — large bodies eat context window.",
                },
                "pages": {
                    "type": "string",
                    "description": "PDF only: page range to extract (1-indexed). Examples: '1-5', '3', '1,3,5-7'. Omit to read all pages.",
                },
            },
            "required": ["path"],
        },
    },
    {
        "name": "user_prompt",
        "description": (
            "Pause execution and display a message to the user, then wait for their "
            "response. You MUST use this tool whenever you need the user to do something "
            "(e.g., log into a website, approve something, make a choice) or when you need "
            "information only the user can provide. NEVER just output text asking the user "
            "something — that ends your turn and they cannot reply. This tool is the ONLY "
            "way to communicate with the user and receive a response. The user may "
            "attach images to their reply; they arrive in the tool result as image blocks."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "message": {
                    "type": "string",
                    "description": "The message or question to display to the user",
                }
            },
            "required": ["message"],
        },
    },
    {
        # What the run has cost so far (streaming_mixin.do_conversation_cost,
        # 2026-11-29, after the robot's tool of the same name). Offered to
        # every run, like user_prompt: it reads the run's own account and
        # changes nothing.
        "name": "conversation_cost",
        "description": (
            "Say what this conversation (this run) has cost so far, in US dollars. Call it "
            "whenever the person asks what the conversation, the chat or this run has cost, "
            "or is costing, or when the instruction asks you to report the cost: never work "
            "a cost out yourself and never guess one. The result has two parts and their "
            "sum: what the model's calls have cost (with their number and tokens, split by "
            "model when more than one served the run), and an estimate of what transcribing "
            "the person's speech has cost, which the transcription service bills separately. "
            "The figure runs up to and including the call in which you ask for it: your "
            "reply that reports it comes after and is not in it. Not in it either: "
            "instructions this run launched with run_instruction (each is a run of its own "
            "with its own cost), and what remembering the conversation will cost when the "
            "run ends. It knows this run only, not earlier ones."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
        },
    },
]

# Native file tools (file_mixin.py) — Claude-Code-style contracts for reliable
# code editing: exact-unique-match edits that fail loudly, read-before-edit
# tracking, CRLF/BOM round-trip preservation. Always included by _get_tools()
# (no checkbox), like read_document.
FILE_TOOLS = [
    {
        "name": "read_file",
        "description": (
            "Read a UTF-8 text file and return its contents with line numbers "
            "(cat -n style). Reads up to 1000 lines by default; use offset/limit "
            "to page through large files. You MUST read a file with this tool "
            "before editing it with edit_file or overwriting it with write_file. "
            "Prefer this over run_command cat/Get-Content — cheaper, numbered, "
            "and it unlocks editing."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the text file (absolute preferred)",
                },
                "offset": {
                    "type": "integer",
                    "description": "1-based line number to start from (default 1)",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum lines to return (default 1000)",
                },
            },
            "required": ["path"],
        },
    },
    {
        "name": "edit_file",
        "description": (
            "Make a surgical edit to a text file by exact string replacement. "
            "old_string must match the current file content EXACTLY (including "
            "whitespace and indentation) and must be unique in the file — include "
            "a few surrounding lines to make it unique. Zero matches, or several "
            "matches without replace_all=true, fails with a clear error instead of "
            "guessing — fix old_string and retry. The file must have been read "
            "with read_file first. CRLF line endings and BOM are preserved. "
            "ALWAYS prefer this over rewriting files with write_file or editing "
            "via shell commands."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the file to edit",
                },
                "old_string": {
                    "type": "string",
                    "description": "Exact text to replace (must be unique in the file unless replace_all)",
                },
                "new_string": {
                    "type": "string",
                    "description": "Replacement text (must differ from old_string)",
                },
                "replace_all": {
                    "type": "boolean",
                    "description": "Replace every occurrence instead of requiring uniqueness (default false)",
                },
            },
            "required": ["path", "old_string", "new_string"],
        },
    },
    {
        "name": "write_file",
        "description": (
            "Create a new file or fully overwrite an existing one with UTF-8 "
            "content. Overwriting requires the file to have been read with "
            "read_file first this session. Parent directories are created "
            "automatically. For partial changes to an existing file use "
            "edit_file instead — do not rewrite a whole file to change a few "
            "lines."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path for the file (absolute preferred)",
                },
                "content": {
                    "type": "string",
                    "description": "Full file content to write",
                },
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "glob_files",
        "description": (
            "Find files by glob pattern, newest first. Examples: '*.py', "
            "'src/**/*.ts', '**/test_*.py'. Pass 'path' to set the base "
            "directory (default: current working directory). Skips .git, "
            ".venv, node_modules, __pycache__ and similar, and never wanders "
            "from outside into a cloud-synced or network tree (OneDrive, "
            "iCloud, mounted volumes) — pass one as 'path' to search it. A "
            "walk longer than 60 s returns what it has, marked PARTIAL. "
            "Returns absolute paths ready for read_file."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "pattern": {
                    "type": "string",
                    "description": "Glob pattern; ** matches directories recursively",
                },
                "path": {
                    "type": "string",
                    "description": "Base directory to search under (default: cwd)",
                },
            },
            "required": ["pattern"],
        },
    },
    {
        "name": "grep_files",
        "description": (
            "Search file CONTENTS with a Python regular expression. Returns "
            "matching file paths by default; output_mode='content' returns the "
            "matching lines with line numbers, 'count' returns per-file match "
            "counts. Filter candidate files by filename with 'glob' (e.g. "
            "'*.py'). Searches recursively under 'path' (default: cwd; may also "
            "be a single file), skipping .git/.venv/node_modules and binary "
            "files and never wandering from outside into a cloud-synced or "
            "network tree (pass one as 'path' to search it); a walk longer "
            "than 60 s returns what it has, marked PARTIAL. Prefer this over "
            "run_command findstr/Select-String."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "pattern": {
                    "type": "string",
                    "description": "Python regex to search for (line-by-line)",
                },
                "path": {
                    "type": "string",
                    "description": "Directory (or single file) to search (default: cwd)",
                },
                "glob": {
                    "type": "string",
                    "description": "Filename filter, e.g. '*.py' or 'test_*.json'",
                },
                "output_mode": {
                    "type": "string",
                    "enum": ["files_with_matches", "content", "count"],
                    "description": "What to return (default files_with_matches)",
                },
                "ignore_case": {
                    "type": "boolean",
                    "description": "Case-insensitive matching (default false)",
                },
                "max_results": {
                    "type": "integer",
                    "description": "Result cap (default 50 files / 100 content lines)",
                },
            },
            "required": ["pattern"],
        },
    },
]

# Meta-agent tools (manage instructions and skills on disk)
META_TOOLS = [
    {
        "name": "manage_instructions",
        "description": (
            "Manage the saved agent instruction library on disk. You CAN read and update "
            "the currently-running instruction — changes are saved to disk and take effect "
            "the next time it is loaded (the live session is not affected). Actions: list "
            "(show all), read (full detail), create (new), update (modify), delete (remove). "
            "A new instruction gets the model settings the create call gives (provider, model, "
            "temperature, the thinking fields, text_verbosity, fast_mode) and this run's for the "
            "ones it omits; the reply says which were which."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["list", "read", "create", "update", "delete"],
                    "description": "The operation to perform",
                },
                "name": {
                    "type": "string",
                    "description": "Instruction name (required for all except list)",
                },
                "text": {
                    "type": "string",
                    "description": "Instruction content (required for create, optional for update)",
                },
                "desktop": {
                    "type": "boolean",
                    "description": "Enable desktop tools (default false on create)",
                },
                "browser": {
                    "type": "boolean",
                    "description": "Enable browser tools (default false on create)",
                },
                "excel": {
                    "type": "boolean",
                    "description": "Enable Excel live-workbook tools — excel_open, excel_read, excel_write, etc. (via xlwings; drives the real Excel app). Default false on create.",
                },
                "physical": {
                    "type": "boolean",
                    "description": "Enable Physical tools — camera_capture, a still photo from the computer\'s webcam (via OpenCV), and microphone_listen, a few seconds through its microphone returned as a transcript (via sounddevice and the Voice Setup speech-to-text model). The camera sees the room and whoever is in it, so enable it only for an instruction that needs it. Default false on create.",
                },
                "meta": {
                    "type": "boolean",
                    "description": "Enable meta tools (default false on create)",
                },
                "mcp": {
                    "type": "boolean",
                    "description": "Enable MCP (Model Context Protocol) tools — external servers from mcp_servers.json (default false on create)",
                },
                "google": {
                    "type": "boolean",
                    "description": "Enable native Google (Gmail) tools — gmail_search, gmail_send, gmail_trash, etc. Requires ~/.config/myagent-google/ setup. Default false on create.",
                },
                "proton": {
                    "type": "boolean",
                    "description": "Enable native IMAP / SMTP mail tools — proton_search, proton_send, proton_trash, etc. (Proton Bridge and any IMAP account). Requires ~/.config/myagent-protonmail/ setup. Default false on create.",
                },
                "outlook": {
                    "type": "boolean",
                    "description": "Enable native Outlook / Microsoft 365 tools — outlook_search, outlook_send, outlook_trash, etc. (via Microsoft Graph). Requires ~/.config/myagent-msmail/ setup. Default false on create.",
                },
                "conversational": {
                    "type": "boolean",
                    "description": "Enable Conversational mode — MyAgent enforces a chatbot loop by invoking user_prompt automatically when the model ends a turn without it (default false on create). Useful for smaller models that don't reliably follow always-call-user_prompt rules.",
                },
                "dictation_auto_send": {
                    "type": "boolean",
                    "description": "The Agent Request dialog's Auto-send checkbox (right of its Mike button): when true, a reply dictated with Mike is sent the moment its transcript lands in the reply box, as if Enter had been pressed; when false the transcript waits to be edited and sent by hand. Default false on create.",
                },
                "announce_request": {
                    "type": "boolean",
                    "description": "The Agent Request dialog's Announce checkbox (right of Auto-send): when true the dialog says 'Please Reply to Agent' aloud as it opens and repeats 'Please Respond' / 'Please Respond Now' every 60 seconds until it is answered (the system bell on a machine that cannot speak); when false the dialog opens and waits in silence. Default true on create.",
                },
                "hands_free": {
                    "type": "boolean",
                    "description": "The Instruction Editor's Hands-free checkbox (right of Announce): when true, an Agent Request dialog of this instruction listens through the microphone while it waits, and what is said, once the speaker pauses, is sent as the reply — no key pressed; typing and the Mike button still work. Uses Voice Setup's speech-to-text model. Whatever the microphone hears becomes the reply, so enable it only for a conversational instruction, never one whose questions approve payments or deletions. Not used by a run whose requests are relayed (answered from the phone or by a parent's answers). Default false on create.",
                },
                "memory": {
                    "type": "boolean",
                    "description": "Memory: runs of this instruction are told what is remembered of earlier conversations (appended to the system prompt once, at the start), and their own conversation is put into that memory when the run ends, by one extra model call. Default false on create.",
                },
                "memory_name": {
                    "type": "string",
                    "description": "Which memory the instruction uses when memory is true: '' (the default) is the shared one, a name is a memory of its own (1-40 letters, digits, spaces, - or _). Instructions that give the same name share that memory; a new name starts an empty one. See manage_memories.",
                },
                "system_prompt": {
                    "type": "string",
                    "description": "Which system prompt the instruction's runs are sent: '' or 'default' (the default) is MyAgent's built-in one, a name is one of the named system prompts the owner keeps (the Instruction Editor's Prompts window; list and read show the name an instruction has). A named prompt REPLACES the built-in text for that instruction's runs; its enabled skills and its memory are still appended. The name must be an existing prompt's: manage_system_prompts lists, reads and writes them.",
                },
                "notes": {
                    "type": "string",
                    "description": "Free-text notes about the instruction (what it is for, caveats, history) — stored with it and shown in the Instruction Editor's Notes box above the instruction text; NEVER part of the prompt the model receives. Optional on create / update; '' clears.",
                },
                "provider": {
                    "type": "string",
                    "enum": ["Anthropic", "OpenAI", "Google", "xAI", "Moonshot", "Ollama"],
                    "description": "API provider (optional; create uses this run's when it is omitted). On create, a provider other than this run's needs `model` with it.",
                },
                "model": {
                    "type": "string",
                    "description": "Model name (optional; create uses this run's when it is omitted). A model of another provider needs `provider` with it.",
                },
                "temperature": {
                    "type": "number",
                    "description": "Temperature 0.0-1.0 (optional; create uses this run's when it is omitted)",
                },
                "thinking_enabled": {
                    "type": "boolean",
                    "description": "Enable thinking/reasoning (optional; create uses this run's when it is omitted)",
                },
                "thinking_effort": {
                    "type": "string",
                    "enum": ["low", "medium", "high", "xhigh", "max"],
                    "description": "Thinking effort level (optional; create uses this run's when it is omitted). 'xhigh' needs Opus 4.7+/Fable 5+ (or OpenAI gpt-5.2+/gpt-6, or Google's Gemini Helium — on any other Gemini model it runs as 'high'); 'max' needs Anthropic Opus 4.6+/Fable 5+ (or OpenAI gpt-5.6+/gpt-6). Moonshot's Kimi K3 models take low/high/max, and kimi-k3.2-flash medium and xhigh as well — on the other Kimi models 'medium' runs as 'high' and 'xhigh' as 'max'.",
                },
                "thinking_budget": {
                    "type": "integer",
                    "description": "Thinking token budget (optional; create uses this run's when it is omitted)",
                },
                "thinking_mode": {
                    "type": "string",
                    "enum": ["off", "none", "adaptive", "low", "medium", "high", "max", "xhigh"],
                    "description": (
                        "Thinking/reasoning mode (optional; create uses this run's when it is omitted — which "
                        "may not suit another model, so give it when you give `model`). "
                        "Anthropic adaptive: off/adaptive/low/medium/high/xhigh/max ('xhigh' Opus 4.7+/"
                        "Fable 5+; 'max' Opus 4.6+/Fable 5+). Fable 5 / 5.1 / 5.2, Mythos 5 / 5.1 / 5.2, "
                        "Opus 5.5+ and Sonnet 5.6+ have ALWAYS-ON thinking — 'off' is invalid for them; use 'adaptive'. "
                        "OpenAI gpt-5.1+ reasoning: none/low/medium/high/xhigh (max on 5.6+); "
                        "gpt-6-sol / gpt-6-luna / gpt-6.1-terra: none..max like 5.6; every Astra "
                        "(gpt-6-astra, gpt-6.2-astra, gpt-6.3-astra), gpt-6.1-sol and gpt-6.2-sol "
                        "are ALWAYS-reasoning — low/medium/high/xhigh/max, "
                        "'none' is invalid there. Moonshot's Kimi K3 models (kimi-k3, "
                        "kimi-k3.1-pro and its -highspeed): none/low/high/max; kimi-k3.2-flash: "
                        "none/low/medium/high/xhigh/max — a 'medium' or 'xhigh' given to the "
                        "others runs as 'high' / 'max'. Lower-cased to match the stored value."
                    ),
                },
                "text_verbosity": {
                    "type": "string",
                    "enum": ["low", "medium", "high"],
                    "description": "OpenAI gpt-5 / gpt-6 text.verbosity (optional; create uses this run's when it is omitted). Ignored by other providers.",
                },
                "fast_mode": {
                    "type": "boolean",
                    "description": (
                        "Anthropic fast mode (Fable 5.2 / Opus 5.5 / Opus 5 only): "
                        "the run sends speed=\"fast\" for up to 2.5x output speed at 2x "
                        "the per-token price (Fable 5.2 $16/$80 per MTok, Opus 5.5 $8/$40, "
                        "Opus 5 $10/$50). Ignored for every other provider/model. "
                        "Optional; create uses this run's when it is omitted."
                    ),
                },
                "upgrade_target": {
                    "type": "object",
                    "description": (
                        "The model the Agent Request dialog's Upgrade box moves a run of "
                        "this instruction to, from the ticked reply to the end of the run: "
                        "{model, level, fast} — a model of the instruction's OWN provider, "
                        "its thinking level as the editor names it (e.g. 'Max', 'Xhigh', "
                        "'Adaptive'), and fast (optional, default false): run the upgrade "
                        "in Anthropic fast mode, honoured only on a model that has it "
                        "(Fable 5.2, Opus 5.5 / 5). model '' = no upgrade. Absent = "
                        "the provider default at standard speed (Anthropic claude-fable-5-2 "
                        "Max, OpenAI gpt-6.3-astra Max)."
                    ),
                    "properties": {
                        "model": {"type": "string"},
                        "level": {"type": "string"},
                        "fast": {"type": "boolean"},
                    },
                },
                "blocked_tools": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Hard per-instruction tool blocklist: these tool names are stripped "
                        "from the tools offered to the model AND refused at dispatch if "
                        "called anyway — a deterministic guarantee for unattended runs "
                        "(e.g. [\"gmail_trash\", \"proton_trash\"]). On update the whole "
                        "list is replaced. Empty list clears it."
                    ),
                },
                "skill_modes": {
                    "type": "object",
                    "description": (
                        "Map of skill names to modes: 'disabled', 'enabled', or 'on_demand'. "
                        "On create, defaults to current skill modes. On update, only listed "
                        "skills are changed — omitted skills keep their current mode."
                    ),
                    "additionalProperties": {
                        "type": "string",
                        "enum": ["disabled", "enabled", "on_demand"],
                    },
                },
                "section": {
                    "type": "string",
                    "description": (
                        "The section of the Instruction Editor's Instructions list to file "
                        "this instruction under, as that section's last page (a name no "
                        "section has yet creates one). '' or 'Unfiled' unfiles it. Omitted: "
                        "unfiled on create, unchanged on update. read reports it; list tags "
                        "each filed row with it."
                    ),
                },
            },
            "required": ["action"],
        },
    },
    {
        "name": "manage_skills",
        "description": (
            "Manage the shared skills library on disk. Skills can be injected into system "
            "prompts (enabled), retrieved on demand (on_demand), or inactive (disabled). "
            "Each skill may carry a short description (what it does + when to use it), "
            "listed in the system prompt for on_demand skills as the trigger signal. "
            "Actions: list, read, create, update, delete (the skill and its SKILL.md) — "
            "plus list_files, read_file, write_file, delete_file for the BUNDLED RESOURCE "
            "FILES a skill's folder may carry beside SKILL.md (references/, scripts/, "
            "tests/, …), addressed by skill name + a RELATIVE file_path inside the folder, "
            "so a complete Agent-Skills-style skill (SKILL.md + resources) can be authored "
            "with this one tool."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["list", "read", "create", "update", "delete",
                             "list_files", "read_file", "write_file", "delete_file"],
                    "description": "The operation to perform",
                },
                "file_path": {
                    "type": "string",
                    "description": (
                        "RELATIVE path of a bundled resource file inside the skill's "
                        "folder (required for read_file / write_file / delete_file), "
                        "e.g. 'references/palette.md' or 'scripts/run.py'. Absolute "
                        "paths, '..' and SKILL.md itself are refused; subdirectories "
                        "are created on write and pruned when emptied by a delete."
                    ),
                },
                "file_content": {
                    "type": "string",
                    "description": (
                        "The full text content to write (required for write_file; "
                        "UTF-8, overwrites an existing file atomically)."
                    ),
                },
                "name": {
                    "type": "string",
                    "description": ("Skill name (required for all except list). On create it "
                                    "MUST be Agent-Skills kebab-case — lowercase letters/"
                                    "digits/hyphens, max 64 chars, e.g. 'westpac-login' "
                                    "(non-conforming creates are rejected)."),
                },
                "content": {
                    "type": "string",
                    "description": "Skill text content (required for create, optional for update)",
                },
                "description": {
                    "type": "string",
                    "description": (
                        "One or two sentences: WHAT the skill does and WHEN to use it — "
                        "shown in the system prompt for on_demand skills. Optional; on "
                        "update, an empty string clears it. Guideline: <=1024 chars."
                    ),
                },
                "mode": {
                    "type": "string",
                    "enum": ["disabled", "enabled", "on_demand"],
                    "description": "Skill mode (default: disabled on create)",
                },
                "section": {
                    "type": "string",
                    "description": (
                        "The section of the Skills Manager's SKILLS list to file this skill "
                        "under, as that section's last entry (a name no section has yet "
                        "creates one). '' or 'Unfiled' unfiles it. Omitted: unfiled on "
                        "create, unchanged on update. read reports it; list tags each filed "
                        "row with it."
                    ),
                },
            },
            "required": ["action"],
        },
    },
    {
        # What an instruction's runs remember (myagent/memory.py, 2026-11-29).
        # No delete and no roll back: those are the owner's, in the Memories
        # window — a run with Hands-free on hears whoever speaks, and a deleted
        # memory cannot be had back.
        "name": "manage_memories",
        "description": (
            "Look at and add to the memories: what the agent remembers from one run to the "
            "next. A memory is a text and a diary, kept on disk; an instruction names the "
            "memory its runs use (memory and memory_name in manage_instructions), and "
            "instructions that name the same one share it. A run with memory is told its "
            "memory once, at its start, and the conversation is put into it by the program "
            "when the run ends: you need this tool only to act before then. Actions: list "
            "(the memories and who uses each), read (a memory's text and diary as they are "
            "on disk now), remember (add one thing to a memory at once: use it when the "
            "person asks you to remember something, so that it is kept even if the run is "
            "cut off), edit (replace a memory's whole text: use it when the person asks you "
            "to forget or correct something; read it first, and change only what was asked), "
            "copy (a second memory with the same content under a new name). The text a "
            "memory had before a change is kept. This tool cannot delete a memory or return "
            "one to an earlier state: the owner does that. Never edit a memory unless the "
            "person asked for that change, and never put a password, a PIN, a card or "
            "account number or any other secret into one."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["list", "read", "remember", "edit", "copy"],
                    "description": "What to do",
                },
                "name": {
                    "type": "string",
                    "description": (
                        "Which memory: \"shared\" for the shared one, or a memory's name. Left "
                        "out, it is the memory of this run (for copy: the one to copy from)"
                    ),
                },
                "text": {
                    "type": "string",
                    "description": (
                        "For remember: the thing to remember, as one or two plain sentences "
                        "in the first person (\"Sam's cat is called Miso.\")"
                    ),
                },
                "content": {
                    "type": "string",
                    "description": "For edit: the whole memory as it should read from now on",
                },
                "new_name": {
                    "type": "string",
                    "description": (
                        "For copy: the name of the copy (letters, digits, spaces, - and _)"
                    ),
                },
            },
            "required": ["action"],
        },
    },
    {
        # The named system prompts (myagent/agent_prompts.py, 2026-11-30): the
        # whole of what the System Prompts window does. An overwritten or
        # deleted prompt's text is kept (agent_prompts.keep).
        "name": "manage_system_prompts",
        "description": (
            "Look at, write, copy and delete the named system prompts. A system prompt is "
            "the text a run is sent before its instruction. Every instruction is sent "
            "MyAgent's built-in one, called 'default', unless it names another "
            "(system_prompt in manage_instructions); a named prompt REPLACES the built-in "
            "text for that instruction's runs, and the instruction's enabled skills and "
            "its memory are still added after it. Actions: list (every prompt, its size "
            "and the instructions that use it), read (a prompt's text; 'default' reads the "
            "built-in one, and no name reads this run's own), create (a new prompt from "
            "name and content), update (replace a prompt's whole text: read it first and "
            "change only what was asked), copy (a second prompt with the same text under "
            "new_name; from 'default' it is the way to start from the built-in rules), "
            "delete. The built-in prompt cannot be changed or deleted. The text a prompt "
            "had before an update or a delete is kept on disk. A change reaches the NEXT "
            "run of each instruction that names the prompt, never a run in progress - this "
            "one included. A prompt that drops the built-in rule that a question to the "
            "user must go through the user_prompt tool leaves its runs unable to ask "
            "anything: keep that rule unless told to remove it. Never put a password, a "
            "PIN, a card or account number or any other secret into a prompt."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["list", "read", "create", "update", "copy", "delete"],
                    "description": "What to do",
                },
                "name": {
                    "type": "string",
                    "description": (
                        "Which prompt: a prompt's name (1-40 letters, digits, spaces, - or _), "
                        "or 'default' for the built-in one (read and copy only). Left out "
                        "for read and copy, it is the prompt of this run"
                    ),
                },
                "content": {
                    "type": "string",
                    "description": "For create and update: the prompt's whole text",
                },
                "new_name": {
                    "type": "string",
                    "description": "For copy: the name of the copy",
                },
            },
            "required": ["action"],
        },
    },
    {
        "name": "run_instruction",
        "description": (
            "Launch a saved agent instruction as a separate MyAgent process. "
            "By default the child runs independently (fire-and-forget) and this "
            "returns immediately. Set wait=true to BLOCK until the child agent "
            "finishes and get its final report text back as this tool's result — "
            "use that when you need the child's answer to continue your own task. "
            "PARALLEL FAN-OUT: several run_instruction calls issued in the SAME "
            "assistant turn run concurrently — even waited ones — and all their "
            "reports come back together. To work independent subtasks in "
            "parallel, issue all the spawns in one turn (each with its own "
            "extra_text and timeout) instead of one per turn; total wait is the "
            "slowest child, not the sum. Use manage_instructions(action='list') "
            "first to see available names. A child's Agent Requests can be answered "
            "in advance with `answers` (so an unattended child never waits on a "
            "dialog), `prepend_text` puts a prompt in front of its saved instruction, "
            "and `show_window` keeps its window on screen."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Name of the saved instruction to launch",
                },
                "headless": {
                    "type": "boolean",
                    "description": "Run without a GUI window (default true). Set false to show the agent window while it works; a waited child (wait=true) still auto-closes when its run completes, so watching is safe.",
                },
                "wait": {
                    "type": "boolean",
                    "description": "Wait for the child to finish and return its final report (default false = fire-and-forget).",
                },
                "timeout_seconds": {
                    "type": "integer",
                    "description": "Max seconds to wait when wait=true (default 600). On timeout the child is terminated and an error is returned.",
                },
                "extra_text": {
                    "type": "string",
                    "description": (
                        "Optional task text appended to the child's saved instruction as an "
                        "ADDITIONAL TASK CONTEXT block, for this run only — use it to "
                        "parameterize a generic saved instruction per spawn (the specific "
                        "question, target, or data for THIS child). The saved instruction "
                        "on disk is unchanged."
                    ),
                },
                "prepend_text": {
                    "type": "string",
                    "description": (
                        "Optional text put IN FRONT of the child's saved instruction, plain, "
                        "for this run only — the prompt a run should act on when the saved "
                        "instruction is a standing procedure (how Heartbeat hands a phone "
                        "message to an instruction). extra_text is the labelled block AFTER "
                        "the instruction; both may be given. The saved instruction on disk is "
                        "unchanged."
                    ),
                },
                "show_window": {
                    "type": "boolean",
                    "description": (
                        "With headless (the default): keep the child's main window on screen "
                        "while it works, everything else staying headless (no state file, "
                        "auto-close at the end). Ignored with headless=false, where the window "
                        "shows anyway. Default false."
                    ),
                },
                "answers": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Replies to the child's Agent Requests (its user_prompt questions and "
                        "Convo-mode turns), in order: each question is answered with the next "
                        "entry the moment it appears, through a relay folder the child is "
                        "launched with, so nothing waits on the desktop. When the list is spent "
                        "the next question gets the EMPTY reply, which stops the child's run "
                        "cleanly ([] = stop it at its first question). A child given answers is "
                        "not asked to confirm anything either: a command or a mail action of its "
                        "that needs a person's approval is refused at once, with no dialog, and "
                        "the child is told so. Without this parameter a child's question opens a "
                        "dialog on this machine's screen and waits for a person, and a "
                        "confirmation of a headless child waits 5 minutes for one before it is "
                        "refused. A waited call's report lists each question and what it got."
                    ),
                },
            },
            "required": ["name"],
        },
    },
    {
        "name": "upgrade_model",
        "description": (
            "Move THIS run to the instruction's upgrade model — the stronger model of "
            "the same provider that Model Setup names for it — for the rest of the run, "
            "from your next call on. Exactly what ticking the 'Upgrade to …' box in an "
            "Agent Request dialog does; call it when the user asks for the stronger / "
            "upgrade model, e.g. in a reply that came from the phone, where there is no "
            "box to tick. A run upgrades once; the result says which model it moved to, "
            "or why nothing changed (no upgrade model set, already on it, already "
            "upgraded). Nothing is written to the saved instruction."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
        },
    },
]

# edit_image's operations (2026-12-11): the schema's enum and the guard in
# myagent/image_edit.py (which imports this tuple) are this one list.
IMAGE_EDIT_OPERATIONS = ("rotate", "flip", "crop", "resize", "grayscale", "brightness",
                         "contrast", "saturation", "sharpness", "blur", "auto_contrast",
                         "text")   # 2026-12-11, the same day: text drawn on the picture

# Desktop automation tool definitions (pyautogui-based)
DESKTOP_TOOLS = [
    {
        "name": "screenshot",
        "description": "",  # patched at runtime with actual screen resolution
        "input_schema": {
            "type": "object",
            "properties": {
                "display": {
                    "type": "integer",
                    "description": "Which display to capture (0=primary, 1=secondary, ...). OMIT this parameter to capture ALL displays at once as separate images — that's the default and the recommended first step when you don't yet know which display has your target. When you DO know which display the target is on, pass display=N to capture only that one. For region screenshots (x/y/width/height), pass display=N to specify which display the region coordinates are relative to.",
                },
                "x": {"type": "integer", "description": "Left edge of region to capture (image-space coordinates from the screenshot of the specified display)"},
                "y": {"type": "integer", "description": "Top edge of region to capture (image-space coordinates from the screenshot of the specified display)"},
                "width": {"type": "integer", "description": "Width of region to capture (image-space pixels)"},
                "height": {"type": "integer", "description": "Height of region to capture (image-space pixels)"},
                "grid": {
                    "type": "boolean",
                    "description": "Overlay a coordinate grid every 100px with labels at intersections. Use this when clicking small or visually-dense targets to get pixel-accurate coordinates. Default: false.",
                },
            },
            "required": [],
        },
    },
    {
        "name": "mouse_click",
        "description": (
            "Click the mouse at the given (x, y) position. Take a screenshot first to identify "
            "the correct coordinates. CRITICAL: pass the pixel coordinates EXACTLY as you read them "
            "from the screenshot image — do NOT scale, multiply, or convert them to a different "
            "resolution. Even if you used code_interpreter to inspect the image and noticed it has "
            "different dimensions than the physical screen, just pass the image-space coordinates. "
            "The system handles all scaling and offset translation internally to map image pixels "
            "to actual screen pixels. Supports left/right/middle button and single/double click."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "x": {"type": "integer", "description": "X coordinate to click (in screenshot image space)"},
                "y": {"type": "integer", "description": "Y coordinate to click (in screenshot image space)"},
                "button": {
                    "type": "string", "enum": ["left", "right", "middle"],
                    "description": "Mouse button (default: left)",
                },
                "clicks": {
                    "type": "integer", "enum": [1, 2],
                    "description": "Number of clicks: 1=single, 2=double (default: 1)",
                },
                "display": {
                    "type": "integer",
                    "description": "Optional display index (0=primary, 1=secondary, ...). Use this when you took a multi-display screenshot and want to click on a target you saw in a non-primary display, without re-capturing it first. Omit to click on the most recently captured display/region.",
                },
            },
            "required": ["x", "y"],
        },
    },
    {
        "name": "type_text",
        "description": (
            "Type text at the current cursor position. Click on an input field first to focus it, "
            "then use this tool to type. Uses clipboard paste for non-ASCII characters."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "The text to type"},
                "interval": {
                    "type": "number",
                    "description": "Seconds between keystrokes (default: 0.02)",
                },
            },
            "required": ["text"],
        },
    },
    {
        "name": "press_key",
        "description": (
            "Press a key or key combination. Use '+' to combine keys. "
            "Examples: 'enter', 'tab', 'escape', 'ctrl+c', 'ctrl+shift+s', 'alt+tab', "
            "'command+c', 'command+q'. Key names follow pyautogui naming. "
            "Use ctrl/alt/win on Windows, command/option on macOS."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "keys": {
                    "type": "string",
                    "description": "Key or combo to press, e.g. 'enter', 'ctrl+c', 'alt+tab'",
                }
            },
            "required": ["keys"],
        },
    },
    {
        "name": "mouse_scroll",
        "description": (
            "Scroll the mouse wheel. Positive clicks = scroll up, negative = scroll down. "
            "Optionally specify (x, y) — in screenshot image coordinates — to scroll at a specific position."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "clicks": {
                    "type": "integer",
                    "description": "Scroll amount: positive=up, negative=down",
                },
                "x": {"type": "integer", "description": "X coordinate to scroll at (optional, in screenshot image space)"},
                "y": {"type": "integer", "description": "Y coordinate to scroll at (optional, in screenshot image space)"},
                "display": {
                    "type": "integer",
                    "description": "Optional display index for multi-display setups. See mouse_click for details.",
                },
            },
            "required": ["clicks"],
        },
    },
    {
        "name": "open_application",
        "description": (
            "Open an application by common name or full path. Known names: chrome, firefox, edge, "
            "safari, notepad, notepad++, calculator, terminal, finder, excel, word, vscode, "
            "spotify, discord, slack, teams. Or provide a full executable path. "
            "Use the optional 'args' parameter to pass arguments (e.g. a file path to open)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "App name (e.g. 'chrome', 'notepad++') or full path to executable",
                },
                "args": {
                    "type": "string",
                    "description": "Optional arguments to pass (e.g. a file path to open in the application)",
                },
            },
            "required": ["name"],
        },
    },
    {
        "name": "find_window",
        "description": (
            "Find windows matching a title pattern. Returns window titles, positions, and sizes. "
            "Optionally activate (bring to foreground) the first matching window."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "title": {
                    "type": "string",
                    "description": "Window title or partial text to search for",
                },
                "activate": {
                    "type": "boolean",
                    "description": "If true, bring the first matching window to the foreground (default: false)",
                },
            },
            "required": ["title"],
        },
    },
    {
        "name": "clipboard_read",
        "description": "Read the current text contents of the clipboard.",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "clipboard_write",
        "description": "Write text to the clipboard, replacing any current content.",
        "input_schema": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "The text to place on the clipboard",
                }
            },
            "required": ["text"],
        },
    },
    {
        "name": "wait_for_window",
        "description": (
            "Wait until a window with the given title appears, polling every 0.5 seconds. "
            "Returns the window info once found, or times out."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "title": {
                    "type": "string",
                    "description": "Window title or partial text to wait for",
                },
                "timeout": {
                    "type": "number",
                    "description": "Maximum seconds to wait (default: 10)",
                },
            },
            "required": ["title"],
        },
    },
    {
        "name": "read_screen_text",
        "description": (
            "Read text from a region of the screen using OCR. "
            "Specify the region as x, y, width, height using coordinates from the screenshot image."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "x": {"type": "integer", "description": "Left edge of region (screenshot image space)"},
                "y": {"type": "integer", "description": "Top edge of region (screenshot image space)"},
                "width": {"type": "integer", "description": "Width of region"},
                "height": {"type": "integer", "description": "Height of region"},
                "display": {
                    "type": "integer",
                    "description": "Optional display index for multi-display setups. See mouse_click for details.",
                },
            },
            "required": ["x", "y", "width", "height"],
        },
    },
    {
        "name": "find_image_on_screen",
        "description": (
            "Find an image on the screen by matching a reference image file. "
            "Returns the center coordinates if found. Useful for finding buttons or icons."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "image_path": {
                    "type": "string",
                    "description": "Absolute path to the reference image file (PNG, JPG, etc.)",
                },
                "confidence": {
                    "type": "number",
                    "description": "Match confidence threshold 0.0-1.0 (default: 0.8)",
                },
            },
            "required": ["image_path"],
        },
    },
    {
        "name": "mouse_drag",
        "description": (
            "Drag the mouse from one point to another. Useful for drag-and-drop, "
            "resizing windows, moving sliders, drawing, etc."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "start_x": {"type": "integer", "description": "Starting X coordinate (screenshot image space)"},
                "start_y": {"type": "integer", "description": "Starting Y coordinate (screenshot image space)"},
                "end_x": {"type": "integer", "description": "Ending X coordinate (screenshot image space)"},
                "end_y": {"type": "integer", "description": "Ending Y coordinate (screenshot image space)"},
                "duration": {
                    "type": "number",
                    "description": "Duration of drag in seconds (default: 0.5)",
                },
                "button": {
                    "type": "string",
                    "description": "Mouse button: 'left', 'right', or 'middle' (default: 'left')",
                },
                "display": {
                    "type": "integer",
                    "description": "Optional display index for multi-display setups. See mouse_click for details.",
                },
            },
            "required": ["start_x", "start_y", "end_x", "end_y"],
        },
    },
    {
        "name": "find_element",
        "description": (
            "Locate a UI element on a captured screenshot by natural-language description, "
            "and return its image coordinates. Use this BEFORE mouse_click for any non-trivial "
            "target — it leverages Gemini's native spatial reasoning for higher accuracy than "
            "guessing coordinates by eye. Returns coordinates in the same image space mouse_click "
            "expects, ready to pass directly. Only available with the Google provider (Gemini models). "
            "CRITICAL for multi-display setups: ALWAYS pass the 'display' parameter to specify "
            "which display's screenshot to search — without it, find_element falls back to whichever "
            "display was captured most recently, which is often NOT where your target is. "
            "Requires a screenshot to have been taken in the current session."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "description": {
                    "type": "string",
                    "description": "Natural-language description of the element to find. Be specific: 'the blue Submit button at the bottom of the form', 'the X close button in the top right corner', 'the search input field labelled Email'.",
                },
                "display": {
                    "type": "integer",
                    "description": "Which display to search (0=primary, 1=secondary, ...). Required for multi-display setups — pass the display index where the target is. When you pass display=N to find_element, also pass display=N to the resulting mouse_click.",
                },
            },
            "required": ["description"],
        },
    },
    {
        # 2026-10-13: a run that had to LOOK at image files (a trail-camera
        # review) built its own full-screen viewer and screenshotted it 32
        # times, and died on the 32 MB request limit the screenshots filled.
        # This reads the file straight into the conversation instead: no
        # viewer, no screen, no coordinates.
        "name": "view_image",
        "description": (
            "Look at an image FILE on this computer: a photo, a scan, a screenshot "
            "saved earlier, a chart, a contact sheet — any JPEG, PNG, GIF, BMP, WebP or "
            "TIFF. The picture is returned to you as an image, resized to fit the API "
            "limit, so you can describe it, read text in it or compare it with others. "
            "Use this instead of opening the file in a viewer and taking a screenshot "
            "of the screen. The picture is NOT the screen: never pass coordinates read "
            "from it to mouse_click. To review many files, call this once per file; "
            "each image stays in the conversation, so look at what you need and no more."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path of the image file (~ is expanded).",
                },
            },
            "required": ["path"],
        },
    },
    {
        # 2026-12-11: the user found Paint 3D has no API. An edit done on the
        # FILE (Pillow, myagent/image_edit.py) is exact where one done by
        # clicking an editor through screenshots is not.
        "name": "edit_image",
        "description": (
            "Edit an image FILE on this computer: rotate, flip, crop, resize, grayscale, "
            "brightness / contrast / saturation / sharpness, blur, auto contrast, and text "
            "(a caption, label, date or watermark drawn on the picture). Steps run "
            "in the order given. Use this instead of driving an image editor (Paint, Paint 3D, "
            "Photos) with clicks. By default the result is saved beside the source as "
            "<name>_edited.<ext> and the source is left unchanged; give save_path for "
            "another name or format (the extension decides: .jpg .png .webp .bmp .gif .tif), "
            "or overwrite true to replace a file. The result is returned as a picture, "
            "with its full size, so you can check it; it is NOT the screen. Crop and "
            "resize numbers, and a text step's x / y and size, are pixels of the FULL-size "
            "image as it stands at that step, "
            "not of a smaller preview you were shown: scale them up if needed. A phone "
            "photo's EXIF orientation is applied first; its other details (camera, date, GPS) and "
            "colour profile are kept."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path of the source image file (~ is expanded).",
                },
                "operations": {
                    "type": "array",
                    "description": "The steps, applied in order. Each is an object with "
                                   "'op' and the fields that op uses.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "op": {"type": "string", "enum": list(IMAGE_EDIT_OPERATIONS)},
                            "degrees": {"type": "number", "description":
                                        "rotate: CLOCKWISE degrees (90 = turn right, -90 or "
                                        "270 = turn left, 180). Multiples of 90 are exact and "
                                        "swap width and height; other angles grow the canvas "
                                        "to fit. The new corners are white for an opaque "
                                        "picture (a photo); for one with an alpha channel they "
                                        "are transparent if the result is saved as PNG, WebP, "
                                        "TIFF or GIF, and white otherwise. A GIF or 8-bit PNG "
                                        "may get transparent corners too."},
                            "direction": {"type": "string", "enum": ["horizontal", "vertical"],
                                          "description": "flip: horizontal mirrors left-right, "
                                                         "vertical turns upside down."},
                            "left": {"type": "integer", "description": "crop: left edge, pixels."},
                            "top": {"type": "integer", "description": "crop: top edge, pixels."},
                            "right": {"type": "integer", "description":
                                      "crop: right edge, pixels (exclusive)."},
                            "bottom": {"type": "integer", "description":
                                       "crop: bottom edge, pixels (exclusive)."},
                            "width": {"type": "integer", "description":
                                      "resize: new width; alone keeps the proportions."},
                            "height": {"type": "integer", "description":
                                       "resize: new height; alone keeps the proportions."},
                            "factor": {"type": "number", "description":
                                       "brightness / contrast / saturation / sharpness: 1 = "
                                       "unchanged, 1.3 = 30% more, 0.7 = 30% less (saturation "
                                       "0 = grey). 0 to 10."},
                            "radius": {"type": "number", "description":
                                       "blur: Gaussian radius in pixels, 0.1 to 100."},
                            "text": {"type": "string", "description":
                                     "text: the words to draw; \\n starts a new line."},
                            "position": {"type": "string",
                                         "enum": ["top-left", "top", "top-right", "left",
                                                  "center", "right", "bottom-left",
                                                  "bottom", "bottom-right"],
                                         "description": "text: where to place it, set in "
                                         "from the edges by 'margin'. Use this, or x and y."},
                            "x": {"type": "integer", "description":
                                  "text: left edge of the text, pixels (with y; instead "
                                  "of position)."},
                            "y": {"type": "integer", "description":
                                  "text: top edge of the text, pixels (with x)."},
                            "margin": {"type": "integer", "description":
                                       "text with position: distance from the edges, pixels. "
                                       "Default 3% of the shorter side."},
                            "size": {"type": "integer", "description":
                                     "text: letter height in pixels, 4 to 2000. Default 1/15 "
                                     "of the image's shorter side."},
                            "color": {"type": "string", "description":
                                      "text: colour, a name (white, black, yellow) or hex "
                                      "(#ff8800; #ffffff80 = half transparent). Default white."},
                            "outline": {"type": "string", "description":
                                        "text: colour of an edge around the letters, so they "
                                        "read on any background. Default black; 'none' for "
                                        "no edge."},
                            "outline_width": {"type": "integer", "description":
                                              "text: the edge's width, pixels. Default about "
                                              "1/18 of the size."},
                            "background": {"type": "string", "description":
                                           "text: colour of a box behind the text (e.g. "
                                           "#00000099 for a dark see-through band). Default "
                                           "none."},
                            "font": {"type": "string", "description":
                                     "text: a font file name from the system's font folder "
                                     "(arial, arialbd for bold, segoeui, times) or a full path. "
                                     "Default: a built-in font for Latin letters; name one for "
                                     "other scripts."},
                        },
                        "required": ["op"],
                    },
                },
                "save_path": {
                    "type": "string",
                    "description": "Optional file to write the result to. Refused if it "
                                   "exists, unless overwrite is true. No extension = the "
                                   "source's.",
                },
                "overwrite": {
                    "type": "boolean",
                    "description": "Replace an existing file: the source when there is no "
                                   "save_path, else save_path. Default false.",
                },
            },
            "required": ["path", "operations"],
        },
    },
]

# Browser automation tool definitions (Playwright via CDP)
# browser_open / browser_close say what browser_mixin._ensure_browser does
# (2026-12-13). Until then they promised "the user's real browser profile" and
# that "Edge stays open" — the first browser tools' behaviour, long replaced by
# the first browser installed (Chrome then Edge on Windows; Brave, Chrome, Edge
# on macOS) on an automation profile of its own: a model was told a site would
# be signed in when it was not, and the wrong browser's name.
# tests/test_browser_wording.py ties the names here to the mixin's launch list.
BROWSER_TOOLS = [
    {
        "name": "browser_open",
        "description": (
            "Open the automation browser and navigate to a URL. "
            "A browser already listening on debug port 9222 is used; otherwise one is launched "
            "automatically — Google Chrome or Microsoft Edge (on macOS, Brave first) — with a "
            "profile of its own that is kept between runs. "
            "That is NOT the user's everyday browser profile: the everyday profile's cookies, "
            "logins and extensions are not there, so a site the user is signed in to elsewhere "
            "may need a login here, and a login made in the automation browser stays for later runs. "
            "Call this first before using any other browser tools."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "The URL to navigate to (e.g. 'https://google.com')",
                }
            },
            "required": ["url"],
        },
    },
    {
        "name": "browser_navigate",
        "description": "Navigate the current browser page to a new URL.",
        "input_schema": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "The URL to navigate to",
                }
            },
            "required": ["url"],
        },
    },
    {
        "name": "browser_click",
        "description": (
            "Click an element on the page. Use a CSS selector (e.g. '#submit-btn', 'a.nav-link') "
            "or provide visible text to find and click the element. Prefer selectors when possible."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "selector": {
                    "type": "string",
                    "description": "CSS selector of the element to click (e.g. '#login', 'button.submit')",
                },
                "text": {
                    "type": "string",
                    "description": "Visible text of the element to click (used if selector is not provided)",
                },
            },
            "required": [],
        },
    },
    {
        "name": "browser_download",
        "description": (
            "Click an element that triggers a file download and save the file to a local "
            "path. REQUIRED for any in-page download (CSV/statement/PDF exports): a plain "
            "browser_click loses the file — the CDP-attached browser renames downloads to "
            "a random GUID in a temp folder and the download shows as failed unless it is "
            "captured with this tool. Identify the trigger element by CSS selector or "
            "visible text, like browser_click."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "save_path": {
                    "type": "string",
                    "description": (
                        "Where to save the file. A file path saves under that exact name "
                        "(overwriting); an existing directory keeps the server-suggested "
                        "filename inside it. Relative paths resolve against the app folder."
                    ),
                },
                "selector": {
                    "type": "string",
                    "description": "CSS selector of the element that starts the download",
                },
                "text": {
                    "type": "string",
                    "description": "Visible text of the element (used if selector is not provided)",
                },
                "timeout_s": {
                    "type": "integer",
                    "description": "Seconds to wait for the download to start and finish (default 60)",
                },
            },
            "required": ["save_path"],
        },
    },
    {
        "name": "browser_fill",
        "description": (
            "Fill a form field with text. This clears any existing value and types instantly "
            "(not character-by-character). Use a CSS selector to identify the input field."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "selector": {
                    "type": "string",
                    "description": "CSS selector of the input field (e.g. 'input[name=q]', '#email')",
                },
                "value": {
                    "type": "string",
                    "description": "The text to fill into the field",
                },
            },
            "required": ["selector", "value"],
        },
    },
    {
        "name": "browser_get_text",
        "description": (
            "Get the text content of the page or a specific element. "
            "Use this to read page content without taking a screenshot. "
            "If no selector is given, returns the full page text."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "selector": {
                    "type": "string",
                    "description": "CSS selector of the element to read (optional — omit for full page text)",
                },
            },
            "required": [],
        },
    },
    {
        "name": "browser_run_js",
        "description": (
            "Execute JavaScript code on the current page and return the result. "
            "Use for advanced interactions, extracting data, or manipulating the DOM. "
            "The code runs in the page context. Use 'return' to get a value back."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "code": {
                    "type": "string",
                    "description": "JavaScript code to execute (e.g. \"return document.title\")",
                },
            },
            "required": ["code"],
        },
    },
    {
        "name": "browser_screenshot",
        "description": (
            "Take a screenshot of the current browser page. Returns an image. "
            "Use this to see what the page looks like visually."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "browser_close",
        "description": (
            "Disconnect from the automation browser. The browser and its tabs stay open — only the "
            "automation connection is closed, and a later browser_open reconnects to it. "
            "Use this when you're done with browser tasks."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "browser_wait_for",
        "description": (
            "Wait for an element matching a CSS selector to appear on the page. "
            "Returns the element's text content once found, or times out."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "selector": {
                    "type": "string",
                    "description": "CSS selector to wait for (e.g. '#result', '.loaded')",
                },
                "timeout": {
                    "type": "integer",
                    "description": "Maximum milliseconds to wait (default: 10000)",
                },
            },
            "required": ["selector"],
        },
    },
    {
        "name": "browser_select",
        "description": (
            "Select an option from a <select> dropdown element. "
            "Specify the option by value attribute or visible label text."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "selector": {
                    "type": "string",
                    "description": "CSS selector for the <select> element",
                },
                "value": {
                    "type": "string",
                    "description": "Option value attribute to select",
                },
                "label": {
                    "type": "string",
                    "description": "Visible text of the option to select",
                },
            },
            "required": ["selector"],
        },
    },
    {
        "name": "browser_get_elements",
        "description": (
            "Get information about elements matching a CSS selector. "
            "Returns tag name, text content, key attributes, and visibility for each match."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "selector": {
                    "type": "string",
                    "description": "CSS selector to query (e.g. 'a', 'button', '.item')",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of elements to return (default: 10)",
                },
            },
            "required": ["selector"],
        },
    },
]

# ── Command safety guardrails ───────��──────────────────────────────────────
# Tier 1: Hard-blocked patterns (rejected outright, never run)
# Tier 2: Confirmation-required patterns (user must approve via dialog)
# Patterns are platform-specific — Windows sees PowerShell patterns,
# macOS sees bash/Unix patterns.

# How long a confirmation dialog of a run started UNATTENDED (--headless, or
# --result-file) waits for a person before the action is refused (2026-12-03;
# until then it waited for good, on a screen where nothing else of the run
# showed). `--confirm-wait SECONDS|forever` on the command line overrides it
# for one run; a run started at its window has no limit. Safety_mixin's
# _confirm_wait_limit is the one reader.
UNATTENDED_CONFIRM_WAIT_S = 300

if IS_WINDOWS:
    COMMAND_BLOCKED = [
        r"\bFormat-Volume\b",
        r"\bFormat-Disk\b",
        r"\bClear-Disk\b",
        r"\bInitialize-Disk\b",
        r"\bStop-Computer\b",
        r"\bRestart-Computer\b",
        r"\bSet-ExecutionPolicy\b",
        r"\breg(?:\.exe)?\s+delete\b",
        # Registry deletes under HKLM / HKCU, in PowerShell's own path forms
        # (HKLM:\…, Registry::HKEY_LOCAL_MACHINE\…). The four patterns these
        # replaced (2026-09-28) wanted a literal "\\HKLM" that no real path
        # has, so they never matched — Remove-ItemProperty ran undialogued.
        r"\bRemove-Item(?:Property)?\b.*\b(?:HKLM|HKCU|HKEY_LOCAL_MACHINE|HKEY_CURRENT_USER)\b",
        # shutdown.exe at command position with any switch but /a (abort).
        r"(?:^|[\n;&|({])\s*shutdown(?:\.exe)?\s+[/-](?!a\b)",
        r"\bbcdedit\b",
        r"\bdiskpart\b",
        r"\bnet\s+user\b.*(/add|/delete)",
        r"\bDisable-LocalUser\b",
        r"\bRemove-LocalUser\b",
        r"\bClear-EventLog\b",
        r"\bwmic\b.*delete",
    ]
    COMMAND_CONFIRM = [
        r"\bRemove-Item\b",
        r"\bdel\b",
        r"\brmdir\b",
        r"\brm\b\s",
        r"\brd\b\s",
        r"\bClear-Content\b",
        r"\bClear-RecycleBin\b",
        r"\bStop-Process\b",
        r"\bkill\b\s",
        r"\btaskkill\b",
        r"\bStop-Service\b",
        r"\bRemove-Service\b",
        r"\bUninstall-Package\b",
        r"\bMove-Item\b",
        r"\bRename-Item\b",
        r"\bSet-Content\b",
        r"\bOut-File\b",
        r"\bInvoke-Expression\b",
        r"\biex\b\s",
        r"\bInvoke-WebRequest\b.*-OutFile",
        r"\bStart-Process\b",
        r"\bNew-Service\b",
        # Bare switches: a leading \b never matches before '-' when it's preceded by a
        # space (both non-word chars = no boundary), so anchor with (?<!\S) instead —
        # the flag must sit at a line start or after whitespace.
        r"(?<!\S)-Recurse\b",
        r"(?<!\S)-Force\b",
        # Built-in aliases of the cmdlets above (2026-09-28), matched only at
        # command position — line start or after ; & | ( { — so the word in a
        # string or a path doesn't trip them. APPENDED, never renamed: an
        # instruction's saved bypass list names patterns by their text.
        # (`start`, Start-Process's everyday alias, is deliberately not here:
        # unattended runs launch programs with it and would stall on a dialog.)
        # (…|$: a bare alias ending a pipeline acts on everything piped in.)
        r"(?:^|[\n;&|({])\s*(?:ri|erase)(?:\s|$)",      # Remove-Item
        r"(?:^|[\n;&|({])\s*(?:mi|move|mv)(?:\s|$)",    # Move-Item
        r"(?:^|[\n;&|({])\s*(?:rni|ren)(?:\s|$)",       # Rename-Item
        r"(?:^|[\n;&|({])\s*(?:sc|clc)(?:\s|$)",        # Set-Content / Clear-Content
        r"(?:^|[\n;&|({])\s*spps(?:\s|$)",              # Stop-Process
        r"(?:^|[\n;&|({])\s*saps(?:\s|$)",              # Start-Process
        r"\b(?:iwr|curl|wget)\b.*-OutFile",         # Invoke-WebRequest to a file
        r"\biex\s*\(",                              # Invoke-Expression with (…)
        r"\bRemove-ItemProperty\b",                 # registry values (HKLM/HKCU: blocked)
        # Reads of the OS credential vault (2026-11-09). The Westpac login's
        # Customer ID and password left the westpac-login skill's text for
        # Windows Credential Manager, where only the skill's own helper reads
        # them, inside its process — so a run never holds them, and a model
        # going for them itself (keyring's CLI or API, cmdkey, vaultcmd, the
        # CredentialManager module, WinRT's PasswordVault, a CredRead /
        # CredEnumerate P/Invoke) meets the dialog. The helper's command lines
        # name none of these words. APPENDED, like the aliases above.
        r"\bkeyring\b",
        r"\bcmdkey\b",
        r"\bvaultcmd\b",
        r"\bGet-StoredCredential\b",
        r"\bPasswordVault\b",
        r"\bCred(?:Read|Enumerate)\w*",
    ]
else:
    COMMAND_BLOCKED = [
        r"\bsudo\s+rm\s+-rf\s+/\s*$",
        r"\bmkfs\b",
        r"\bdd\b.*\bof=/dev/",
        r"\bshutdown\b",
        r"\breboot\b",
        r"\bdiskutil\s+eraseDisk\b",
        r"\bdiskutil\s+partitionDisk\b",
        r"\bnewfs\b",
        r"\bcsrutil\s+disable\b",
        r"\bdscl\b.*-delete",
        r"\bsysadminctl\b.*-deleteUser",
    ]
    COMMAND_CONFIRM = [
        r"\brm\b",
        r"\bmv\b",
        r"\bkill\b",
        r"\bkillall\b",
        r"\bchmod\b",
        r"\bchown\b",
        r"\bsudo\b",
        r"\bcurl\b.*-o",
        r"\bwget\b",
        r"\blaunchctl\b",
        r"\bdefaults\s+write\b",
        r"\bdefaults\s+delete\b",
        r"\bbrew\s+(install|uninstall|remove)\b",
        r"\bpip\s+install\b",
        r"\bpip\s+uninstall\b",
        r"\bnpm\s+(install|uninstall)\b",
        r"\bopen\s+-a\b",
        r"\bdiskutil\b",
        r"\bnetworksetup\b",
        r"\bpmset\b",
        # Reads of the macOS Keychain (2026-11-09; the Windows list's twin): the
        # westpac-login helper reads the credentials itself; `security find-…` /
        # `dump-keychain` or keyring from a run is confirmed. APPENDED.
        r"\bkeyring\b",
        r"\bsecurity\s+(?:find|dump)-\S+",
    ]

# ── Constants ─────────────��─────────────────────────────────────────────────

FALLBACK_MODELS = [
    "claude-opus-5",
    "claude-opus-5-6",      # Opus 5.6 (live 2026-12-21, wired 2026-12-22): Opus 5.5's rate card ($4/$20, cache reads 0.05x) and request contract (always-on thinking), but NO fast mode on the Claude API — speed="fast" is a 400: see _anthropic_supports_fast_mode
    "claude-opus-5-5",      # the next Opus (live 2026-09-21): $4/$20, always-on thinking — see ANTHROPIC_ALWAYS_ON_OPUS_MIN
    "claude-opus-4-8",
    "claude-fable-5-2",     # Fable 5.2 (live 2026-11-09, wired 2026-11-10): $8/$40 — cheaper than 5.1 — cache reads 0.025x, fast mode GA (no beta header) — see _anthropic_supports_fast_mode
    "claude-fable-5-1",
    "claude-fable-5",
    "claude-sonnet-5-6",    # Sonnet 5.6 (live 2026-12-21, wired 2026-12-22): Sonnet 5.5's rate card ($2/$10, cache reads 0.05x); the first ALWAYS-ON Sonnet — no off switch at all (disabled and between_tools are both a 400): see ANTHROPIC_ALWAYS_ON_SONNET_MIN
    "claude-sonnet-5-5",    # Sonnet 5.5 (live 2026-09-28): $2/$10, cache reads 0.05x; its Off is between_tools — _is_anthropic_sonnet_55 (MyAgent since 2026-11-02, SelfBot's _is_sonnet_55 since 2026-10-14)
    "claude-sonnet-5",
    "claude-sonnet-4-6",
    "claude-haiku-5-5",    # Haiku 5.5 (live 2026-10-07): $0.10/$0.50, adaptive-only thinking — see _is_anthropic_haiku_5
    "claude-haiku-4-5-20251001",
]
DEFAULT_MODEL = FALLBACK_MODELS[0]
# Moonshot's K2-line output caps (kimi_mixin's max_completion_tokens: the
# thinking figure when a Kimi model reasons — its docs ask for >= 16,000 in
# tool loops — else the plain one; the K3 line sends its own documented
# 131,072 default instead, KIMI_MAX_COMPLETION_TOKENS). Until 2026-10-11 the
# Anthropic caller used them too; it now sends the model's own ceiling, below.
MAX_TOKENS = 8192
MAX_TOKENS_THINKING = 32768
# The output ceiling an Anthropic call sends as `max_tokens` — the model's OWN
# maximum, thinking on or off. Read live from the Models API's `max_tokens`
# field at the startup listing (_fetch_available_models keeps every served
# id's in `_anthropic_output_caps`; a 400 naming a lower ceiling teaches it
# too) and from this table — longest prefix wins — for a model the listing did
# not describe (a failed fetch, a dated id, an older SDK object without the
# field); an Anthropic id no row names gets ANTHROPIC_MAX_OUTPUT_DEFAULT, and
# the 400 rung ("max_tokens: N > M, which is the maximum allowed number of
# output tokens for <model>") retries at the real one. Live 2026-10-11:
# 128,000 on every Claude 5 / 4.6+ tier, 64,000 on the three dated 4.5 ids.
# Why the whole window: adaptive thinking is bounded by NOTHING else, so a
# smaller cap cuts a long reasoning phase off — stop_reason=max_tokens, the
# output billed and discarded, the run ended. Every thinking-on call used to
# send MAX_TOKENS_THINKING (32,768, a quarter of Fable 5.1's ceiling): the
# chat Act_on_unread_emails_2026-10-11_063721, upgraded to claude-fable-5-1
# at Max, reasoned past it on call 14 without writing a word — 32,768 output
# tokens, US$1.69, nothing kept — and the run ended there.
ANTHROPIC_MAX_OUTPUT_TOKENS = (
    ("claude-fable-5", 128000),
    ("claude-mythos-5", 128000),
    ("claude-opus-5", 128000),
    ("claude-sonnet-5", 128000),
    ("claude-haiku-5", 128000),
    ("claude-opus-4-8", 128000),
    ("claude-opus-4-7", 128000),
    ("claude-opus-4-6", 128000),
    ("claude-sonnet-4-6", 128000),
    ("claude-opus-4-5", 64000),
    ("claude-sonnet-4-5", 64000),
    ("claude-haiku-4-5", 64000),
)
ANTHROPIC_MAX_OUTPUT_DEFAULT = 128000
# Deprecated / soon-to-be-retired Anthropic id prefixes hidden from the model
# picker (2026-07 audit; same filter SelfBot has carried). _fetch_available_models
# drops live models.list() entries matching these, so new models appear
# automatically and only retiring ones fall out. Haiku 4.5 stays — still
# active; Opus 4.5 left on the 2026-12-04 audit (deprecated 2026-11-23,
# retires 2027-01-22). The dated 4.0 ids are claude-(opus|sonnet)-4-20250514, matched
# by the "-4-20" prefix (a real "-4-20" minor is implausible — minors run
# 5, 6, 7, 8…). A pinned instruction can still RUN a hidden id until Anthropic
# actually shuts it down; this only removes them from the picker. The policy
# (2026-07-27): a model leaves the day its retirement is ANNOUNCED — the
# deprecations page, not the Models API, whose `lifecycle` field still read
# "active" for Sonnet 4.5 two weeks after the page listed it (2026-10-14 audit).
ANTHROPIC_DEPRECATED_MODEL_PREFIXES = (
    "claude-sonnet-4-5",     # Sonnet 4.5 — deprecated 2026-09-30, retired 2026-11-30 (→ claude-sonnet-5-5)
    "claude-opus-4-5",       # Opus 4.5 — deprecated 2026-11-23, retires 2027-01-22 (→ claude-opus-5-5); the 2026-12-04 audit
    "claude-opus-4-1",       # Opus 4.1 — retired 2026-08-05 (gone from models.list())
    "claude-opus-4-0",       # Opus 4.0 alias — retired 2026-06-15
    "claude-opus-4-20",      # Opus 4.0 dated id (claude-opus-4-20250514)
    "claude-sonnet-4-0",     # Sonnet 4.0 alias — retired 2026-06-15
    "claude-sonnet-4-20",    # Sonnet 4.0 dated id (claude-sonnet-4-20250514)
    "claude-3",              # every Claude 3.x — fully retired (last 2026-04-19)
    "claude-2",              # Claude 2.x — retired
)
ADAPTIVE_THINKING_MODELS = {"claude-fable-5-2", "claude-mythos-5-2",
                            "claude-fable-5-1", "claude-mythos-5-1",
                            "claude-fable-5", "claude-mythos-5",
                            "claude-opus-5", "claude-opus-5-5", "claude-opus-5-6",
                            "claude-opus-4-8", "claude-opus-4-7", "claude-opus-4-6",
                            "claude-sonnet-5-6", "claude-sonnet-5-5", "claude-sonnet-5",
                            "claude-sonnet-4-6",
                            "claude-haiku-5-5"}
# Claude 5 Mythos-class models (Fable 5 / 5.1 / 5.2, Mythos 5 / 5.1 / 5.2):
# thinking is ALWAYS ON. The API rejects thinking={"type": "disabled"} and
# budget_tokens with HTTP 400 — only omitting the param or {"type": "adaptive"}
# is accepted, and sampling params (temperature/top_p/top_k) are rejected
# unconditionally. The UI drops the "Off" mode for these and the streaming path
# always takes the thinking branch. Prefix-matched, so claude-fable-5-1
# (2026-08-28) and claude-fable-5-2 (2026-11-09: the same Models API tree —
# thinking adaptive only, effort low..max, 1M / 128K — read live 2026-11-10)
# needed no new entry here; 5.2's news is its price row and fast mode, below.
ALWAYS_ON_THINKING_PREFIXES = ("claude-fable-", "claude-mythos-")
# ...and since Claude Opus 5.5 (claude-opus-5-5, live 2026-09-21 — found by
# the 2026-09-23 audit two days later) the Opus line too: "thinking.type.
# disabled" is not supported for this model — HTTP 400 at every effort level,
# the budget form likewise (probed live 2026-09-23); Opus 5 still accepts the
# explicit disable at effort <= high. Version-gated in
# _is_anthropic_always_on_thinking (an Opus minor of 5 or more, or a later
# major; a dated snapshot's date in the minor slot does not count) so a later
# Opus keeps the contract without a new entry. Opus 5.5 also carries the
# Fable-class request surface — preserved thinking (block binding) and the
# server-side refusal fallbacks — both accepted live 2026-09-23, so
# _anthropic_fable_features serves it too. Its default effort is MEDIUM
# (Opus 5's is high): the "Adaptive" mode sends no effort and runs there.
# Claude Opus 5.6 (claude-opus-5-6, live 2026-12-21, wired the next day) is
# inside this gate as it stands: the same Models API tree as Opus 5.5, and the
# same answers to the 2026-12-22 request matrix (disabled / between_tools /
# the budget form 400; effort low..max; default effort medium).
ANTHROPIC_ALWAYS_ON_OPUS_MIN = (5, 5)
# ...and since Claude Sonnet 5.6 (claude-sonnet-5-6, live 2026-12-21, wired
# 2026-12-22) the Sonnet line too. Sonnet 5.5 had MOVED its off switch to
# thinking={"type": "between_tools"} (_is_anthropic_sonnet_55); 5.6 has none.
# Its Models API tree lists disabled AND between_tools as unsupported — the
# one difference from 5.5's — and both are HTTP 400 live, like the budget
# form: '"thinking.type.between_tools" is not supported for this model. Use
# "thinking.type.adaptive" and to minimize thinking, set
# "output_config.effort" to "low".' Gated by version like the Opus line (a
# Sonnet minor of 6 or more, or a later major; a dated snapshot's date in the
# minor slot does not count), so the picker drops "Off", a stale "off" goes
# out as plain adaptive, and the binding and the refusal fallbacks ride along
# (both accepted live). Its default effort is MEDIUM, where Sonnet 5.5's is
# high: that is what "Adaptive" runs at. Until this gate, a Sonnet 5.6 run
# with Thinking Off was sent 5.5's between_tools and ended on call 1 — no
# rung reads that 400.
ANTHROPIC_ALWAYS_ON_SONNET_MIN = (5, 6)
# Claude Fable 5.1 / Mythos 5.1 added two beta surfaces that MyAgent sends for the
# whole always-on class (Fable 5 / Mythos 5 accept both and simply never act on
# the binding check), each learned-off per session by _stream_anthropic_call if
# the org turns out not to be enrolled (see App._anthropic_unsupported):
#   - PRESERVED THINKING: a 5.1 thinking block's signature is bound to the
#     conversation prefix that produced it, so any history edit — MyAgent's
#     context-overflow trim is one — invalidates every later block: a 400 on
#     enforced accounts (created on/after 2026-08-31, and every account on future
#     models). `block_binding.prefix_mismatch_behavior: "drop_block"` under this
#     beta makes the API DROP the stale blocks (unbilled) and proceed, reporting
#     each in the response's `input_transformations` — the production setting
#     the migration guide recommends for a harness that degrades rather than
#     fails. Live-verified 2026-09-02: a replayed block after a prefix edit came
#     back HTTP 200 with reason=prefix_binding_mismatch.
#   - SERVER-SIDE REFUSAL FALLBACKS: the Fable safety classifiers can decline a
#     request (HTTP 200, stop_reason="refusal", possibly before any output).
#     `fallbacks: "default"` under this beta re-runs the same request on an
#     Opus-tier model inside the same call, routed by refusal category, so an
#     unattended run completes instead of ending silently. The serving model
#     comes back in message.model and bills at ITS rates — stream_worker prices
#     each call by that id. Not typed in anthropic 0.84.0: sent via extra_body.
ANTHROPIC_THINKING_BINDING_BETA = "thinking-binding-controls-2026-08-01"
ANTHROPIC_THINKING_BLOCK_BINDING = {"prefix_mismatch_behavior": "drop_block"}
ANTHROPIC_SERVER_FALLBACK_BETA = "server-side-fallback-2026-07-01"
ANTHROPIC_SERVER_FALLBACKS = "default"
# Fast mode (wired 2026-09-24; re-read 2026-11-10): the SAME model at up to
# 2.5x output tokens/sec for 2x the per-token price when the request carries
# speed="fast" (platform.claude.com/docs/en/build-with-claude/fast-mode).
# GA — no beta header, no access request, a default fast rate limit from the
# Start usage tier up — on Claude Fable 5.2 (launched with it, 2026-11-09;
# Mythos 5.2 too) and Claude Opus 5.5 (out of preview 2026-10-15); still a
# research preview NEEDING this beta header on Opus 5, and REMOVED from
# Opus 4.8 on 2026-11-30 (deprecated 2026-10-30): the fast-mode page read
# 2026-12-04 lists Fable 5.2, Mythos 5.2, Opus 5.5 and Opus 5 only, and a
# speed="fast" request to claude-opus-4-8 answered HTTP 400 "does not
# support the `speed` parameter" that day, with the header and without.
# The header is sent on every fast request regardless: the docs say a 5.5
# request that still sends it keeps working, and a Fable 5.2 request with it
# was served fast on 2026-11-10 (probed live, beside one without), so one
# shape serves every tier. Claude API only — not Batch, not Priority
# Tier. Claude Opus 5.6 (2026-12-21) has NO fast mode on the Claude API: the
# fast-mode page read 2026-12-22 lists it for Claude Models on Google Cloud
# alone, and a speed="fast" request to claude-opus-5-6 answered HTTP 400
# "'claude-opus-5-6' does not support the `speed` parameter" that day, with
# the header, without it and with no beta header at all (claude-sonnet-5-6
# the same). Capability is version-gated in _anthropic_supports_fast_mode:
# Opus from ANTHROPIC_FAST_OPUS_VERSIONS' floor up to, NOT including, its
# ceiling — 5 and 5.5; the floor was (4, 8) until 2026-12-04 and the gate had
# no ceiling until 2026-12-22 — and Fable / Mythos >= (5, 2) (5.1 and 5 have
# no fast mode). The Opus gate is a WINDOW because fast mode has come and
# gone model by model (4.8 lost it, 5.6 shipped without it), and a gate that
# over-admits is not harmless: the
# Fast checkbox in the editor's model-params row drives it, persisted per
# instruction as "fast_mode", and a 400 naming speed / fast-mode (a model the
# gate over-admitted) learns the surface off for the SESSION via
# _anthropic_unsupported — the same rung pattern as the Fable betas — so one
# fast run on an Opus without it would have left Opus 5.5 and Fable 5.2 at
# standard speed until MyAgent was restarted. A fast-mode 429 with a limit
# of 0 (an org or tier without access) learns it off the same way. A later
# Opus gets the Fast box when the fast-mode page lists it for the Claude API
# and the ceiling is moved. Opus 4.7 rejects speed="fast" outright; Opus 4.6
# would silently run standard (usage.speed says so) — neither passes the
# version gate anyway.
# The response's usage.speed ("fast" / "standard") is what a call is PRICED
# by (ANTHROPIC_FAST_PRICING below), never the checkbox.
ANTHROPIC_FAST_MODE_BETA = "fast-mode-2026-02-01"
ANTHROPIC_FAST_OPUS_VERSIONS = ((5, 0), (5, 6))   # floor (inclusive), ceiling (exclusive)
# Budget-based ("manual") extended thinking. Claude 3.5 Sonnet is intentionally
# excluded: extended thinking arrived with Claude 3.7 / Claude 4, so sending a
# thinking block to a 3.5 model returns HTTP 400. (Opus 4 / 4.1 / Sonnet 4 also
# support extended thinking but are currently omitted — add their prefixes here
# to expose the manual thinking UI for them.)
MANUAL_THINKING_PREFIXES = ("claude-sonnet-4-5", "claude-haiku-4-5", "claude-opus-4-5")
EFFORT_LEVELS = ["low", "medium", "high", "max"]
# Static superset used as the editor combobox placeholder; _anthropic_mode_values()
# builds the real per-model list (drops "Off" for always-on models, gates Xhigh/Max).
ADAPTIVE_MODE_VALUES = ["Off", "Adaptive", "Low", "Medium", "High", "Xhigh", "Max"]
BUDGET_PRESETS = {"1K": 1024, "4K": 4096, "8K": 8192, "16K": 16384, "32K": 32768}
# GPT-5.6 (2026-07-09) ships as three durable capability tiers: sol
# (flagship, $4/$20), terra (balanced everyday, $2/$12), luna (fast/cheap,
# $0.20/$1.20) — rates per OPENAI_PRICING, re-trued 2026-08-25. Terra stays
# the default. All three accept reasoning.effort none..xhigh AND "max" (probed
# live 2026-08-25; gpt-5.5 / 5.4 reject "max") — see _has_reasoning_max.
# GPT-6 Astra (gpt-6-astra, released 2026-09-03: $10/$50, 1.05M context,
# 128K output) is the flagship, listed second so the far cheaper terra
# keeps the default slot. Probed live 2026-09-06: ALWAYS-reasoning — effort
# low/medium/high/xhigh/max only ("none" and "minimal" are HTTP 400),
# temperature rejected unconditionally, text.verbosity accepted, and the
# web_search_preview / code_interpreter server tools accepted — see
# OpenAIMixin._openai_always_reasoning. Its usage also reports BILLED cache
# writes (cache_write_tokens at $12.50/M — the 4th OPENAI_PRICING element).
# GPT-6 Sol and Luna (gpt-6-sol $2/$10 "built to power complex coding and
# agentic workflows", gpt-6-luna $0.10/$0.50 "our most efficient model for
# focused, high-volume tasks" — both created 2026-09-14, 1.05M context, 128K
# output, vision) are NOT always-reasoning: probed live 2026-09-23, both take
# effort none/low/medium/high/xhigh/max ("minimal" is HTTP 400 "not supported
# with the 'gpt-6-sol' model"), temperature ONLY at effort=none (HTTP 400
# "Unsupported parameter" at every other rung and when the reasoning param is
# omitted) — the GPT-5.6 rule — text.verbosity, reasoning.summary and both
# server tools, and bill cache writes at 1.25x input like astra (2421 of 2424
# tokens written on a first call, read back on the repeat). So the
# always-reasoning contract is a per-tier list, NOT the GPT-6 family: for the
# nine days between their release and this audit the family rule hid their
# None rung and their temperature. An unknown future gpt-6 tier is deliberately
# NOT listed here — it gets the None rung, and if it turns out always-reasoning
# the reactive "Supported values are" 400 rung steps it to low with a notice.
# GPT-6.1 Sol (gpt-6.1-sol, created 2026-09-27, announced at DevDay 2026-09-29:
# $2/$10 like gpt-6-sol, cached $0.10, "near-Astra performance at a lower cost
# for complex coding, computer use, and professional work") DID turn out
# always-reasoning — probed live 2026-09-30: "none" is HTTP 400 "not supported
# with the 'gpt-6.1-sol' model. Supported values are: 'low', 'medium', 'high',
# 'xhigh', and 'max'", temperature 400 "Unsupported parameter" at low — so it
# joins astra here, unlike the gpt-6-sol it succeeds. GPT-6.1 Terra
# (gpt-6.1-terra, created 2026-10-13, $1/$5) did NOT — probed live
# 2026-11-02: none accepted (0 reasoning tokens), temperature at none only,
# minimal 400 — so it stays off this list and gets the None rung.
# GPT-6.2 Astra and GPT-6.2 Sol (gpt-6.2-astra created 2026-10-31, gpt-6.2-sol
# 2026-11-02, released 2026-11-17; found by the 2026-12-04 pricing audit,
# unpriced): BOTH always-reasoning — their model pages say "The API rejects
# requests that set reasoning effort to none", and probed live that day
# "none" and "minimal" are HTTP 400 ("Supported values are: 'low', 'medium',
# 'high', 'xhigh', and 'max'"), temperature is 400 "Unsupported parameter",
# max is accepted. The four Healthcare configurations the listing serves
# since 2026-11-24 (gpt-6.2-astra-healthcare, gpt-6.2-sol-healthcare,
# gpt-6-astra-healthcare, gpt-6.1-sol-healthcare — each answered a call that
# day) take their base model's contract by the same prefixes.
# GPT-6.3 Astra (gpt-6.3-astra: the listing's entry is dated 2026-12-06, the
# changelog's release 2026-12-11; wired 2026-12-21, ten days in the picker
# with no price row): always-reasoning like every Astra before it — its model
# page offers low / medium / high / xhigh / max, and probed live that day
# "none" and "minimal" are HTTP 400 ("Supported values are: 'low', 'medium',
# 'high', 'xhigh', and 'max'"), temperature is 400 "Unsupported parameter"
# with a reasoning param and without one, every rung from low to max answers,
# and MyAgent's own request shape (a function tool, web_search_preview,
# code_interpreter, both `include` values, reasoning.summary, text.verbosity)
# is a 200 with a billed cache write. gpt-6.3-astra-healthcare (2026-12-11,
# answered a call) rides the same prefix.
OPENAI_ALWAYS_REASONING_PREFIXES = ("gpt-6-astra", "gpt-6.1-sol",
                                    "gpt-6.2-astra", "gpt-6.2-sol",
                                    "gpt-6.3-astra")
OPENAI_FALLBACK_MODELS = ["gpt-5.6-terra", "gpt-6.3-astra", "gpt-6.2-astra", "gpt-6.2-sol",
                          "gpt-6-astra",
                          "gpt-6.1-sol", "gpt-6.1-terra", "gpt-6-sol",
                          "gpt-6-luna",
                          "gpt-5.6-sol", "gpt-5.6-luna", "gpt-5.5", "gpt-5.4"]
OPENAI_DEFAULT_MODEL = OPENAI_FALLBACK_MODELS[0]
# From GPT-6.2 on, MyAgent sends its system prompt as a `developer` message at
# the head of `input`, not as the request's top-level `instructions`
# (OpenAIMixin._openai_prompt_in_input / _openai_place_system_prompt,
# 2026-12-21). OpenAI's caching guide: "In the Responses API, models starting
# with GPT-6.2 append top-level `instructions` after `input` and bill those
# tokens at the uncached input rate, even on a cache hit. Put reusable
# instructions in the first `developer` message in `input`." Measured that
# day with tests/check_openai_usage_live.py, a 3,100-token text sent as
# `instructions`: gpt-6-astra, gpt-6.1-sol and gpt-6.1-terra write it to the
# cache and read it back (3 tokens left uncached on each call); gpt-6.2-sol
# and gpt-6.3-astra cache none of it on any call (gpt-6.2-astra: 214 uncached
# a call in the 2026-12-04 audit's run — its whole system prompt). So until
# that day a GPT-6.2 / 6.3 run paid the full input rate for its system prompt,
# enabled skills and memory included, on EVERY call.
# The provider's VERSION rule, not a per-tier list: a later 6.x tier gets the
# developer message unmeasured. That is the safe side — a leading developer
# message is cached by every Responses model, while `instructions` on a tier
# that appends it costs the whole prompt each call with nothing to say so.
# Everything older keeps `instructions`, which it caches.
OPENAI_PROMPT_IN_INPUT_MIN_MINOR = 2      # gpt-6.<this> and every later 6.x
# The Responses API `include` values the OpenAI and xAI requests carry (the
# live calls and the Debug dump read these tuples; StreamingMixin.
# _responses_include drops the reasoning entry once replay is off for the
# provider). reasoning.encrypted_content since 2026-09-30: both are sent with
# store=False, so the server keeps nothing between calls and a reasoning
# model's chain of thought survives a tool round trip only if the client
# replays the encrypted reasoning items — without them gpt-6-luna re-derived
# every call from scratch and spoke the same answer again and again (saved
# chat "BAD _REPEAT"). Harmless where there is nothing to encrypt: gpt-4.1 and
# grok-4.20-0309-non-reasoning accept it (probed live). xAI returns
# code-interpreter outputs without being asked, so its tuple has no such entry.
RESPONSES_REASONING_INCLUDE = "reasoning.encrypted_content"
OPENAI_RESPONSES_INCLUDE = ("code_interpreter_call.outputs", RESPONSES_REASONING_INCLUDE)
XAI_RESPONSES_INCLUDE = (RESPONSES_REASONING_INCLUDE,)
# o-series prefixes stay HERE (params wiring) even though the picker no longer
# lists them — a saved instruction pinning o3 etc. keeps correct reasoning
# params until the actual API shutdowns (see OPENAI_RESPONSES_PREFIXES).
# "gpt-6" (2026-09-06): the GPT-6 family reasons unconditionally.
OPENAI_REASONING_PREFIXES = ("o1", "o3", "o4", "gpt-5", "gpt-6")
# Model families that support the Responses API AND are still worth offering.
# 2026-07 audit: gpt-4.5 left the API 2025-07; gpt-4o retired 2026-02-16; the
# entire o-series is scheduled out (o1 / o1-pro / o3-mini / o4-mini shut down
# 2026-10-23, o3 / o3-pro 2026-12-11 — all replaced by gpt-5.6) so it is
# dropped from the picker. gpt-3.5 / gpt-4 base / gpt-4-turbo never supported
# the Responses API and retire 2026-10-23 anyway. "gpt-6" added 2026-09-06
# (gpt-6-astra, Responses-only like the 5.x tiers) — without it the picker
# silently dropped the new flagship from the live models.list().
OPENAI_RESPONSES_PREFIXES = ("gpt-4.1", "gpt-5", "gpt-6")
# Scheduled-retirement ids that still pass the family prefixes above —
# _fetch_openai_models drops them from the picker even though the API still
# serves some of them (policy: retiring models are removed ahead of their
# shutdown date). The GPT-5.0 base/mini/nano tiers retire 2026-12-11 →
# gpt-5.6; the -chat / -codex ids already retired 2026-07-23. The bare
# "gpt-5" must be an EXACT match (OPENAI_DEPRECATED_MODEL_IDS): as a prefix
# it would match everything. The 2026-11-02 audit (the deprecations page,
# developers.openai.com/api/docs/deprecations) added everything announced
# since the 2026-07 one: gpt-5-pro (announced 2026-06-11, shutdown
# 2026-12-11 → gpt-5.6-sol — missed in July), the WHOLE gpt-5.1 family
# (the base id announced 2026-10-01 → 2027-04-01 → gpt-6-sol; -chat /
# -codex / -codex-max / -codex-mini shut down 2026-07-23, yet still
# listed), gpt-5.2-chat-latest (shut down 2026-08-10) and gpt-5.2-codex
# (2026-07-23), the gpt-5.3 ids (5.3-codex announced 2026-10-01 →
# 2027-04-01; 5.3-chat-latest shut down 2026-08-10), gpt-5.4-nano
# (announced 2026-10-01 → 2027-04-01 → gpt-6-luna) and the WHOLE gpt-4.1
# family (4.1 and 4.1-mini announced 2026-10-14 → 2027-01-14 → gpt-6-luna;
# 4.1-nano shut down 2026-10-23) — all of them still in the live listing
# and, until that day, in the picker. Their pricing rows went with them
# (OPENAI_PRICING); their param wiring stays for a pinned instruction.
OPENAI_DEPRECATED_MODEL_PREFIXES = ("gpt-5-mini", "gpt-5-nano", "gpt-5-chat",
                                    "gpt-5-codex", "gpt-5-2025", "gpt-5-pro",
                                    "gpt-5.1", "gpt-5.2-chat", "gpt-5.2-codex",
                                    "gpt-5.3", "gpt-5.4-nano", "gpt-4.1")
OPENAI_DEPRECATED_MODEL_IDS = {"gpt-5"}
# Gemini 2.5 is the legacy generation — Google's deprecations page (read
# 2026-10-17) now says it is "not deprecated" and served "until further
# notice" to accounts that used it, with 3.x / 4 for new work; it had been
# "shutdown no earlier than 2026-10-16" — and per the retiring-models-
# removed-early policy it stays out of the picker (_fetch_gemini_models) and
# unpriced since the 2026-07 audit. The 2.5 thinking_budget PARAM wiring stays
# (GEMINI_THINKING_PREFIXES + _gemini_uses_thinking_level) so a pinned
# instruction that still names a 2.5 id keeps working until Google pulls it.
# gemini-3.8-flash (stable 2026-09-02) leads: the current Flash tier — what the
# floating gemini-flash-latest alias resolves to (verified live 2026-09-16 and
# again 2026-10-17 via response.model_version; it was 3.7-flash on 2026-08-25)
# — at the same promo/sticker rate as 3.6 / 3.7 and Google's own pick for
# "long-horizon software engineering, autonomous agents"; it accepts
# thinking_level low/medium/high like the rest of 3.x (probed live 2026-09-16)
# and still tolerates the temperature MyAgent sends, although its release
# notes say to strip temperature / top_p / top_k. gemini-4-argon (Gemini 4
# Argon, stable, found served 2026-10-17): the flagship reasoning tier — 1M
# shared context, thinking_level low/medium/high, temperature and custom
# function calls probed live — at $2/$10 launch pricing. 3.7-flash and
# 3.5-flash left the list 2026-10-17 (deprecated — see
# GEMINI_DEPRECATED_MODEL_PREFIXES / _IDS) for 3.6-flash, the stable Flash
# tier before 3.8; gemini-flash-lite-latest resolves to 3.5-flash-lite.
# 2026-12-04 (the pricing audit): the Gemini 4 line is now three GA tiers —
# gemini-4-carbon (2026-11-10, "our most capable reasoning model", $4/$20),
# gemini-4-neon (2026-11-18, $3/$15) and gemini-4-hydrogen (2026-11-12,
# $1.50/$7.50, on the free tier) — and gemini-4-argon is DEPRECATED
# (2026-12-01; API requests route to gemini-4-carbon from 2026-12-15), so
# Argon left this list for the three (see GEMINI_DEPRECATED_MODEL_IDS). All
# three take thinking_level low / medium / high and thinking_budget=0
# (minimal is a 400 on each; xhigh is accepted by neon and hydrogen and a 400
# on carbon) and tolerate temperature — probed live that day. The three
# -latest aliases still resolve to 3.1-pro-preview / 3.8-flash /
# 3.5-flash-lite (response.model_version, the same day).
GEMINI_FALLBACK_MODELS = ["gemini-3.8-flash", "gemini-4-carbon", "gemini-4-neon",
                          "gemini-4-hydrogen",
                          "gemini-3.1-pro-preview", "gemini-3.6-flash",
                          "gemini-3.5-flash-lite"]
GEMINI_DEFAULT_MODEL = GEMINI_FALLBACK_MODELS[0]
# Models that support thinking via ThinkingConfig. EVERY current Gemini text
# tier is thinking-capable, including Flash-Lite (2.5-flash-lite ships thinking
# off by default but accepts a budget; 3.1-flash-lite accepts thinking_level —
# both verified live 2026-07), so there is no "lite" carve-out. The
# version-pinned prefixes cover dated/preview IDs like gemini-3-pro-preview and
# gemini-3.5-flash. The floating "-latest" aliases that models.list() returns
# carry the version AFTER the tier word (gemini-pro-latest, not gemini-3.1-pro),
# so no version-pinned prefix matches them — all three are listed explicitly so
# their thinking UI isn't hidden. Whether the config ships as the legacy
# thinking_budget (2.5) or thinking_level (3+) is decided per-model by
# _gemini_uses_thinking_level. "gemini-4" joined 2026-10-17, the day Gemini 4
# Argon was found served: it takes thinking_level low / medium / high (minimal
# is a 400, probed live) — and without the prefix the Thinking checkbox was
# hidden and every call went out with no config, the model thinking at its
# default, unshown and billed at the output rate. "gemini-helium" joined
# 2026-12-27 for that reason exactly: Gemini Helium's documented id has no
# "4" in it, so no prefix here took it (its alias gemini-4-helium was covered
# all along), and its default is HIGH — on a one-word lookup over an 8K
# prompt it spent 2,030 thinking tokens with no config against 0 to 186 at
# minimal and 245 at low (probed that day). It takes minimal / low / medium /
# high / xhigh and thinking_budget=0 under both ids; MyAgent sends low /
# medium / high — and xhigh since that afternoon, at the user's word
# (GEMINI_XHIGH_PREFIXES, below) — and minimal for Thinking off, the top of
# the quiet ladder, where an unlisted id starts, so it needs no seed below.
# (Minimal is
# "near-off" on Helium, Google's word: four runs of that lookup thought 0,
# 121, 131 and 186 tokens, so its thinking-off line says "some thinking
# tokens may remain" — GEMINI_MINIMAL_NEAR_OFF_PREFIXES, below; budget 0 was
# no quieter — 120 on the same ask.)
GEMINI_THINKING_PREFIXES = ("gemini-2.5", "gemini-3", "gemini-4", "gemini-helium",
                            "gemini-pro-latest",
                            "gemini-flash-latest", "gemini-flash-lite-latest")
# What the wire carries for a thinking-capable Gemini model when MyAgent's
# Thinking checkbox is OFF (2026-09-23 audit). Sending NO thinking_config —
# what "off" meant until then — leaves a Gemini 3.x tier thinking at its
# DEFAULT: probed live that day (no config → thoughts_token_count on one
# short question): 3.8-flash 168, 3.7-flash 148, 3.6-flash 237, 3.5-flash
# 233, 3.1-pro-preview 295, 3-flash-preview 113 — billed at the output rate
# with nothing shown, the checkbox saying off; only the -lite tiers (3.5 /
# 3.1) idle at 0 by default. The quietest setting differs per tier, so it is
# a LADDER tried in order and learned per model per session
# (GeminiMixin._gemini_quiet_style; a 400 steps down one rung):
#   "minimal"  thinking_level=minimal — 0 thoughts on 3.6 / 3.5 / 3.5-lite /
#              3.1-lite / 3-flash-preview; HTTP 400 "Thinking level MINIMAL
#              is not supported for this model" on 3.8, 3.7, 3.1-pro and
#              4-argon (probed 2026-10-17), and on 4-carbon / 4-neon /
#              4-hydrogen (2026-12-04); accepted on Helium, where it is
#              "near-off" — 0 thoughts on a short ask, up to 186 on a longer
#              prompt (2026-12-27) — and the line it earns says so
#   "budget0"  thinking_budget=0 — the legacy disable: 0 thoughts on 3.6 /
#              3.5 / 3.1-lite / 3-flash; on 3.8 / 3.7 ACCEPTED but ~50
#              thoughts remain (their floor); on 4-argon accepted, 0 thoughts
#              (its default is adaptive — 0 on a short ask against 38 at
#              medium and 204 at high, probed 2026-10-17); 400 on
#              3.5-flash-lite ("Request contains an invalid argument") and on
#              3.1-pro ("Budget 0 is invalid. This model only works in
#              thinking mode.")
#   "low"      thinking_level=low — the floor of a tier that cannot stop
#              (3.1-pro: 174 thoughts against 295 at its default)
#   "none"     no thinking_config at all — the old behaviour, the last resort
GEMINI_QUIET_STYLES = ("minimal", "budget0", "low", "none")
# Where a served tier is known to land on that ladder (longest prefix wins;
# an unlisted id starts at "minimal" and learns) — pre-seeded so the default
# model does not pay a 400 round trip at the start of every session. The
# -latest aliases are seeded at their CURRENT target's rung, like their
# pricing rows: re-verify when an alias moves.
GEMINI_QUIET_STYLE_PREFIXES = {
    "gemini-4-argon": "budget0",          # minimal is a 400; budget 0 accepted, 0 thoughts (2026-10-17)
    # The three tiers of 2026-11, probed 2026-12-04 — minimal a 400 on each,
    # budget 0 accepted: 0 thoughts on carbon, a floor on neon (128 against
    # 187 at its default) and hydrogen (59 against 181).
    "gemini-4-carbon": "budget0",
    "gemini-4-neon": "budget0",
    "gemini-4-hydrogen": "budget0",
    "gemini-3.8-flash": "budget0",
    "gemini-3.7-flash": "budget0",
    "gemini-flash-latest": "budget0",     # -> gemini-3.8-flash
    "gemini-3.1-pro": "low",
    "gemini-pro-latest": "low",           # -> gemini-3.1-pro-preview
    "gemini-3-pro": "low",                # the retired 3 Pro preview: the same always-thinking line
    "gemini-2.5-pro": "none",             # 2.5 Pro cannot stop thinking and knows no thinking_level
    "gemini-2.5": "budget0",              # 2.5 Flash / Flash-Lite: the budget IS the knob
}
# Tiers where thinking_budget=0 leaves NO thinking tokens (probed: 4-argon
# 2026-10-17, 4-carbon 2026-12-04; the 2.5 family 2026-07 — the budget is its
# one knob), so the thinking-off Activity line says so instead of the floor
# wording 3.8 / 3.7 — and 4-neon / 4-hydrogen — earn (thoughts remain there).
# Wording only: the rung sent is the same.
GEMINI_BUDGET0_SILENT_PREFIXES = ("gemini-4-argon", "gemini-4-carbon", "gemini-2.5")
# Tiers where thinking_level=minimal is "near-off" — Google's word for it on
# Gemini Helium — and not off: probed 2026-12-27, a short ask thought 0 tokens
# at minimal and a one-word lookup over an 8K prompt 0, 121, 131 and 186 on
# four runs (156 and 179 under the alias), where 3.6 / 3.5 Flash, both -lite
# tiers and 3 Flash Preview idle at 0 there. So the thinking-off line says
# "some thinking tokens may remain" for these and "no thinking tokens" for
# every other tier — until that day Helium's wore the others' words. BOTH of
# Helium's ids are named: neither is a prefix of the other. Wording only, as
# with the tuple above: the rung sent is the same.
GEMINI_MINIMAL_NEAR_OFF_PREFIXES = ("gemini-helium", "gemini-4-helium")
# The Gemini tiers MyAgent offers thinking_level=xhigh on (2026-12-27, the
# user's request: "add the xhigh thinking level for Helium"): Gemini Helium,
# under BOTH its ids — neither is a prefix of the other. Helium's ladder is
# minimal / low / medium / high (its default) / xhigh, and xhigh thinks more
# than high: on one arithmetic question 350 thinking tokens against 211, and
# 339 against 247 under the alias (through the SDK, that day). ONE tuple, read
# by the three places a level is offered or sent — the editor's strength box
# (UIMixin._gemini_thinking_levels), Model Setup's upgrade levels, and the
# wire (GeminiMixin._gemini_thinking_config), which is the only guard a run
# without the editor has: an xhigh saved for one of these ids and sent to any
# OTHER tier steps down to high there. Until that day it fell to the wire
# map's default and was sent as MEDIUM. Neon and Hydrogen accept xhigh too
# (probed 2026-12-04; it is a 400 on Carbon) and are NOT offered it here —
# nobody has asked: adding one is its id in this tuple.
# google-genai 1.67.0's ThinkingLevel enum has no XHIGH member. The SDK passes
# an unlisted value through as given (with a warning, silenced where the
# member is made — gemini_mixin), and lower-case "xhigh" is what the API
# takes: through the SDK it was a 200 on both Helium ids and "Thinking level
# XHIGH is not supported for this model" on Carbon, so the value is sent.
GEMINI_XHIGH_PREFIXES = ("gemini-helium", "gemini-4-helium")


def gemini_effort_sent(effort, model_id):
    """The thinking effort a Gemini model is SENT for a saved one: xhigh only
    on the tiers MyAgent offers it on (GEMINI_XHIGH_PREFIXES), high on any
    other — the nearest rung of a ladder that ends there — and every other
    value as it is. ONE rule with two readers: the wire
    (GeminiMixin._gemini_thinking_config) and the words the title bar and the
    cost log's PARAMETERS use for the run (UIMixin._get_model_param_summary),
    so a run is never logged at a level it was not sent. Found the day the
    rung was added: a headless run on gemini-4-carbon of an instruction saved
    at xhigh was sent high and logged "thinking=xhigh"."""
    if effort == "xhigh" and not str(model_id or "").startswith(GEMINI_XHIGH_PREFIXES):
        return "high"
    return effort
# models.list() entries that can't serve MyAgent's agentic loop (text chat +
# custom function declarations on generateContent), dropped by substring in
# _fetch_gemini_models. Groups: wrong output modality (TTS, image generation —
# the gemini-*-image / Nano Banana lines, lyria music, veo video, omni AV,
# bidi-only live/audio); different API surface (deep-research and antigravity
# are managed agents on the Interactions API; computer-use needs its own
# predefined tool protocol); no function calling (gemma open models); and
# niche/legacy (robotics-er spatial models, embedding, imagen, aqa). Speech-to-
# text (gemini-3.5-transcribe, found in the list 2026-09-19: it answers on
# generateContent, so the action test passes it, but only with an
# audioTranscription part) belongs to the Agent Request dialog's Voice Setup
# picker, not this one. "genie" and "decision" (2026-12-04): genie-4 — the
# real-time world-generation model of 2026-11-19, video and audio out over
# the Interactions API — is listed with NO supported_actions at all, and the
# action test passes an entry that names none, so it had reached the picker
# (unpriced, and unrunnable here); gemini-decision-1 (the Decisions API, zero
# output tokens) is dropped by its actions today and is named so that it
# stays out whatever the listing says.
GEMINI_NON_AGENTIC_SUBSTRINGS = (
    "embedding", "imagen", "aqa", "bisheng", "text-", "-tts", "-image",
    "nano-banana", "lyria", "veo", "-live", "-audio", "omni", "gemma",
    "robotics", "computer-use", "deep-research", "antigravity", "transcribe",
    "genie", "decision",
)
# Text tiers Google's deprecations page names as deprecated (2026-10-17
# audit) — hidden from the picker per the retiring-models-removed-early
# policy while the API still serves them: a pinned instruction keeps running
# on one, with the "hidden from the model picker" warning, until the real
# shutdown (_fetch_gemini_models keeps them in the served set). Prefixes:
# gemini-3.1-flash-lite (shutdown 2027-05-07, replaced by 3.5-flash-lite; the
# prefix also takes its -preview, shut down 2026-05-25 and still listed),
# gemini-3.7-flash (replaced by 3.8-flash, no date, gone from the pricing
# page) and gemini-3-pro-preview (shut down 2026-03-09). gemini-3.5-flash
# (replaced by 3.6-flash, no date, gone from the pricing page) must be an
# EXACT id — a prefix would take the still-current gemini-3.5-flash-lite.
# gemini-3-flash-preview joined the exact ids 2026-11-02 (the user asked for
# every model with an announced succession gone): the deprecations page
# lists it with gemini-3.6-flash as its replacement and no date, the rule
# that hid 3.7-flash; an exact id so the bare "gemini-3" catch-all prefix
# below is not confused with it. Their PRICING rows stay (see
# GEMINI_PRICING): Google's bare "gemini-3" catch-all would otherwise
# price a pinned run, wrongly, instead of leaving it unpriced.
# gemini-4-argon joined the exact ids 2026-12-04: deprecated 2026-12-01
# (the deprecations page's shutdown date is 2026-12-15, from which API
# requests route to gemini-4-carbon at Carbon's rates). Its price row LEFT
# with it — Gemini 4 has no catch-all row, so the retirement policy's
# "unpriced" is what a pinned run gets, as on Anthropic and OpenAI.
GEMINI_DEPRECATED_MODEL_PREFIXES = ("gemini-3.1-flash-lite", "gemini-3.7-flash",
                                    "gemini-3-pro-preview")
GEMINI_DEPRECATED_MODEL_IDS = {"gemini-3.5-flash", "gemini-3-flash-preview",
                               "gemini-4-argon"}
# Ollama (local inference) — no API key needed; availability probed at startup.
# Order is the curated preference: [0] is OLLAMA_DEFAULT_MODEL (initial model,
# instruction-create default, and the drift-fallback target when a saved model
# is missing from the live list); the full list is served only when the model
# fetch fails. muse-glimmer first per the 2026-08-14 live-fire audit (all
# four capabilities, reliable tool parse) and the user's choice; the
# 2026-10-18 audit put gemma4:26b-a4b second — Google's 26B mixture-of-
# experts, 4B active, all four capabilities, every check passed on the
# 0.32.9 server, and five to eight times the others' speed on the base M4
# (285 tokens/s prefill, 50 generating) — and the text-only qwen3 third.
# Ollama is used on macOS only, so defaulting to the Apple-Silicon MLX build
# is safe.
OLLAMA_FALLBACK_MODELS = ["muse-glimmer:30b-mlx", "gemma4:26b-a4b-it-q4_K_M",
                          "qwen3:32b-q4_K_M"]
OLLAMA_DEFAULT_MODEL = OLLAMA_FALLBACK_MODELS[0]
OLLAMA_DEFAULT_BASE_URL = "http://localhost:11434"
# Pragmatic ceiling on num_ctx for Ollama calls. Without this we'd pass the
# model's full advertised context (128K for vision variants, 40K for Qwen3),
# which forces Ollama to pre-allocate huge KV cache blocks that dominate
# memory on unified-memory Macs — causing disk swap and 3-5x slowdowns.
# 32K fits comfortably on a 32 GB Mac mini alongside a 32B Q4 model and
# leaves plenty of headroom for long agent conversations. Override via
# the OLLAMA_NUM_CTX_CAP env var if you have more RAM.
OLLAMA_NUM_CTX_CAP = int(os.environ.get("OLLAMA_NUM_CTX_CAP", "32768"))
# How long the Ollama server keeps the model loaded after each call, passed
# per-request (e.g. "24h", "30m", "0" to unload immediately). The server
# default is only 5m, so every fresh agent run pays the model load AND the
# full multi-minute prompt prefill again; a warm model also reuses the
# server's KV prefix cache, so a repeat run of the same instruction skips
# most of the system-prompt/tool-catalog prefill. Opt-in: unset sends
# nothing (server default applies) — a pinned 21 GB model is a real RAM
# trade-off on 32 GB machines. Reclaim manually with `ollama stop <model>`.
OLLAMA_KEEP_ALIVE = os.environ.get("OLLAMA_KEEP_ALIVE", "")
# The read timeout of the Ollama client MyAgent.py builds — the longest
# silent gap between two stream chunks, in seconds (connect stays 10 s).
# Before the first chunk the whole prompt is being processed, and on a base
# M4 Mac Mini a dense 32B Q4 model does that at a few dozen tokens per
# second (measured 2026-10-18 on qwen3:32b — see docs/ollama-model-audit.md),
# four to five minutes for the ~9K-token system prompt + tool catalogue a
# MyAgent call carries. The 300 s this was until that day cut two of that
# morning's three Weather calls during their prefill and retried them (a
# 5m0s HTTP 500 each in the server log). 900 s covers a prompt filling the
# whole 32K window at that rate, while a request stuck in the server's queue
# behind a wedged instance still raises instead of blocking forever.
OLLAMA_READ_TIMEOUT = float(os.environ.get("OLLAMA_READ_TIMEOUT", "900"))
# The first-content watchdog of the OpenAI, xAI and Kimi streaming callers: an
# attempt that has shown no visible output — thinking, text or a tool call —
# within FIRST_CONTENT_TIMEOUT seconds of its start is cancelled and retried
# (each attempt's clock starts at its own request, so a backoff sleep is not
# the model being silent), and while one waits a ticker posts the elapsed time
# every WAITING_MSG_INTERVAL seconds (retry_util.start_waiting_ticker).
FIRST_CONTENT_TIMEOUT = 180
WAITING_MSG_INTERVAL = 15
# Name-prefix FALLBACKS for the two capability questions — since the
# 2026-10-18 audit /api/show's own capability list decides for every model
# the server has described (`_is_ollama_thinking_model` /
# `_is_ollama_vision_model` read the cache the model fetch fills), and these
# tables answer only for a model it has not (a failed query, a bare host).
# Thinking: models that accept `think: true` on /api/chat and emit reasoning
# in the separate `thinking` stream field. The flag is boolean on every
# model installed here; "qwen3" covers the 3.5 / 3.6 / 3.8 tiers too.
OLLAMA_THINKING_PREFIXES = ("qwen3", "deepseek-r1", "gpt-oss", "muse-glimmer",
                            "gemma4", "nemotron")
# Local models the 2026-10-18 live audit found unfit for the agent loop
# although their capabilities say `tools` — hidden from the picker by name
# prefix (still served, so a pinned instruction runs them with the hidden-
# model note), the xAI XAI_UNRUNNABLE_SUBSTRINGS rule. A name here is a
# user-created graft, so the list is this repo's own: "qwen2.5vl-tools"
# (Qwen25VL-tools.Modelfile, retired that day) — its tool call parsed, but a
# screenshot handed to it the way the desktop tools deliver one (hoisted out
# of a screenshot tool_result) came back "black" where the stock qwen2.5vl,
# muse-glimmer and gemma3-tools read the same red square, and the 2026-08-14
# audit had already seen it wrap a tool call in the wrong tag; the one job a
# vision graft exists for is the one it fails. Delete the entry if a re-run
# of tests/check_ollama_models_live.py clears it.
OLLAMA_UNSUITABLE_PREFIXES = ("qwen2.5vl-tools",)
# Models whose `think` field takes a LEVEL and cannot stop thinking — probed
# live 2026-10-18 on gpt-oss:20b (Ollama 0.32.9): `think: false` still came
# back with 165 chars of reasoning, while "low" gave 59 chars / 43 output
# tokens and "high" 1,070 chars / 289 on the same question. Such a model
# shows the editor's strength combo (Low / Medium / High) beside the
# Thinking checkbox, and an unticked box sends the quietest rung with a
# once-per-session notice — the Gemini rule for a tier that cannot stop.
# Ollama's 0.40 line publishes a model's levels in /api/show as
# `thinking.values`; `_ollama_think_levels` reads them where present and
# falls back to these names (a 0.32.9 server publishes none).
OLLAMA_THINK_LEVEL_PREFIXES = ("gpt-oss",)
OLLAMA_THINK_LEVELS = ("low", "medium", "high")
# Vision: image-input models. A non-vision Ollama model paired with the
# Desktop / Browser / Physical checkboxes gets the text-only warning.
# Ollama's library uses no dash between the base name and "vl" (e.g.
# "qwen2.5vl:32b"), but some external references use a dash — both covered.
# "gemma3" covers the family incl. the -tools graft; caveat: upstream
# gemma3:1b is text-only, so its warning would be wrongly suppressed if
# that variant were ever pulled — which is what the capability list fixes.
OLLAMA_VISION_PREFIXES = ("qwen2.5vl", "qwen2.5-vl", "qwen3vl", "qwen3-vl",
                          "qwen3.5", "qwen3.6", "qwen3.8",
                          "llava", "llama3.2-vision", "bakllava",
                          "moondream", "minicpm-v", "granite3.2-vision",
                          "muse-glimmer", "gemma3", "gemma4", "nemotron3")
# ── xAI (Grok) ────────────────────────────────────────────────────────────────
# Reached with the openai SDK pointed at XAI_DEFAULT_BASE_URL (the API is
# OpenAI-compatible; the primary surface is the Responses endpoint, same
# input/tool shapes as OpenAI's — so xAI reuses _messages_to_responses /
# _tools_to_responses). Requires XAI_API_KEY. Catalog, capabilities and
# reasoning matrix verified against docs.x.ai 2026-07; grok-4.6 (released
# 2026-08-12) added after a live /v1/models + reasoning probe on 2026-08-18;
# grok-4.7 (created 2026-09-01) found by the 2026-09-23 audit, which also
# moved model discovery from /v1/models to /v1/language-models — the listing
# that PUBLISHES each model's reasoning knob (capabilities.reasoning_effort
# + default_reasoning_effort), its input modalities and its aliases — so a
# new tier gets its Reasoning combobox the day it appears instead of waiting
# for the tables below, which are now the OFFLINE fallback (a failed fetch,
# or an id the listing does not carry). Re-audited 2026-10-17: the same
# eight served ids, every ladder and price field as below, no retirement
# notice on docs.x.ai for any language model, and every picker id plus the
# grok-latest / grok-build-latest / grok-4.20 aliases run through the REAL
# _stream_xai_call again — a client-side tool call, then the answer — with
# zero downgrade notices (tests/test_xai_*.py pin the contract).
# 2026-12-04 (the pricing audit): grok-build-0.1 and its grok-code-fast
# aliases are GONE — absent from /v1/language-models and from the docs'
# price table (now at docs.grok.com), and each of grok-build-0.1, grok-build,
# grok-code-fast-1 and grok-code-fast answers 404 — so the id left this
# fallback list and its two price rows went (its knob and vision wiring
# stay, as for every retired id). Seven ids are served; grok-latest still
# resolves to grok-4.7 and grok-build-latest to grok-4.5 (probed).
XAI_DEFAULT_BASE_URL = "https://api.x.ai/v1"
XAI_FALLBACK_MODELS = ["grok-4.3", "grok-4.5", "grok-4.6", "grok-4.7",
                       "grok-4.20-0309-reasoning"]
XAI_DEFAULT_MODEL = XAI_FALLBACK_MODELS[0]
# Listing entries that can't serve the agentic loop (image/video
# generation, embeddings, TTS) — dropped by substring in _fetch_xai_models.
XAI_NON_AGENTIC_SUBSTRINGS = ("-image", "imagine", "embed", "-video", "-tts")
# Chat models the listing serves that still cannot run MyAgent's loop — or
# cannot be trusted to run it unattended — by id substring, with the reason:
# dropped from the picker AND from the served set by
# _parse_xai_language_models (so a pinned instruction falls back to the
# default model with a warning instead of failing every run), their aliases
# with them. The listing carries no field that tells them apart
# (grok-4.20-multi-agent-0309 looks like grok-4.3 minus a capabilities
# block), so this is a verified list: 2026-09-30, every listed model was run
# through the real _stream_xai_call — a client-side function call, then an
# answer from its result — and the seven others passed (re-run 2026-10-17 on
# the same eight served ids: the same result, and docs.x.ai names no
# retirement for any language model). MyAgent always declares client-side
# tools (run_command, user_prompt, …), so a model that refuses them can do
# nothing here. "multi-agent" is the class xAI's own error names, so a later
# multi-agent tier is covered too. The knob (XAI_REASONING_EFFORT) and price
# (XAI_PRICING) rows stay: should the account get the beta, deleting the
# entry re-enables it.
# "non-reasoning" (2026-10-17, the user's decision after a head-to-head on
# MyAgent itself): that one-call vetting is necessary, not sufficient. On a
# four-step coding task — write two files with write_file, run the script
# with run_command, write the result — grok-4.20-0309-non-reasoning
# alternated `cd <folder>` and `Get-Location` for 253 run_command calls
# (each run_command is a fresh PowerShell, so the cd never stuck, and
# without a reasoning step it never revised the assumption), wrote no file,
# said nothing, and ran ≈ US$2 until it was killed, while grok-build-0.1,
# grok-4.3, grok-4.5 and grok-4.7 each finished in 4–5 calls for 2–4 cents.
# MyAgent's loop has no call cap by design, so unattended that is a run
# that ends only at STOP. The class rule again — a later -non-reasoning
# tier is hidden too (grok-4.3 at effort "none" is the remaining way to
# send an xAI request without reasoning); the grok-4.20 price row covers
# the family and stays.
XAI_UNRUNNABLE_SUBSTRINGS = {
    "multi-agent": "HTTP 400 \"Client-side tools for multi-agent models require beta access\" "
                   "(probed 2026-09-30) — every MyAgent request declares client-side tools",
    "non-reasoning": "looped — 253 run_command calls alternating cd / Get-Location on a "
                     "four-step coding task, no file written (2026-10-17) — a non-reasoning "
                     "tier cannot be trusted with MyAgent's uncapped loop",
}
# reasoning_effort support by model family (longest prefix wins; families
# absent here have no client-side knob and are sent no effort) — the OFFLINE
# fallback behind _xai_reasoning_values, consulted only for a model the live
# listing did not describe: a fetch that failed, or a model the listing
# carries WITHOUT a capabilities block (grok-4.20-multi-agent — probed
# 2026-09-23: the knob is unvalidated there, even "banana" is accepted, but
# it is honoured — xhigh billed 6x low's tokens — so the table keeps it).
# grok-4.3: none/low/medium/high/xhigh — low is the API default, "none"
# disables reasoning, xhigh appeared in the listing by 2026-09-23 and is
# accepted live. grok-4.5: low/medium/high/xhigh — always-reasoning, "none"
# is HTTP 400 (verified live 2026-07-17; aliases grok-4.5-latest +
# grok-build-latest) — and xAI's reasoning guide (read 2026-10-17) says 4.5
# runs xhigh AS high; the listing still publishes the rung and a live call
# accepts it, so it stays offered, the cost log then naming xhigh for what
# ran at high. grok-4.6 (the 2026-08 flagship, 500K context, vision,
# no aliases of its own): the same low..xhigh always-reasoning matrix —
# "none" is HTTP 400 "This model does not support `reasoning_effort` value
# `none`", every other value accepted, verified live 2026-08-18. grok-4.7
# (2026-09, the same $2/$6 tier): the same matrix, the same 400 on "none",
# verified live 2026-09-23 — with temperature alongside, image input, and
# reasoning summaries streaming as response.reasoning_summary_text.delta.
# The API default is low on grok-4.3 and HIGH on 4.5 / 4.6 / 4.7, but the
# default is never relied on: an effort is always sent for a knob family
# (a stale saved value → the nearest rung, _xai_effective_effort).
# grok-4.20-multi-agent: the knob sets agent collaboration count rather than
# depth — no "none" (it is accepted but does not stop the reasoning). The
# pinned grok-4.20-*-reasoning / -non-reasoning variants have no knob at
# all (HTTP 400 "does not support parameter reasoningEffort"), nor does
# grok-build-0.1 (same 400) — both the pinned reasoning variant and
# grok-build DO reason, and stream their summaries when asked, so every
# xAI request carries reasoning.summary "auto" whether or not it carries an
# effort. Neither do the aliases (bare grok-4.20 → the pinned reasoning
# variant; grok-latest → whatever xAI currently calls latest — grok-4.7
# since 2026-09, grok-4.6 in 2026-08, grok-4.3 before — running its
# server-side default effort — a floating alias never gets a knob, so a
# re-point can't strand a saved effort value; the listing names it under
# no model, so the live path never gives it one either).
XAI_REASONING_EFFORT = {
    "grok-4.20-multi-agent": ["low", "medium", "high", "xhigh"],
    "grok-4.3": ["none", "low", "medium", "high", "xhigh"],
    "grok-4.5": ["low", "medium", "high", "xhigh"],
    "grok-4.6": ["low", "medium", "high", "xhigh"],
    "grok-4.7": ["low", "medium", "high", "xhigh"],
}
# The ladder every knob is ordered by (the listing's order is not
# promised): quietest first, so nearest-rung coercion can step to a floor
# or a ceiling. Shared with OpenAI's _openai_nearest_effort.
XAI_EFFORT_LADDER = ("none", "low", "medium", "high", "xhigh")
# Text-only Grok families (no image input) — the weak-desktop-combo warning
# fires for these — the OFFLINE fallback behind _is_xai_vision_model (the
# live listing's input_modalities decides for any model it describes).
# EMPTY since the 2026-09-23 audit: every Grok language model the API
# serves lists text + image input, INCLUDING grok-build-0.1 and its
# grok-code-fast aliases (the docs once called it text-only; live it read a
# red test square as "Red" — and the 2026-07 grok-build-latest re-alias to
# grok-4.5 made the shorter "grok-build" prefix wrong even then). The tuple
# stays so a future text-only tier is one entry away.
XAI_NON_VISION_PREFIXES = ()
# ── Moonshot AI (Kimi models) ─────────────────────────────────────────────────
# Provider label in the UI/state: "Moonshot" (the company, matching the
# Anthropic/OpenAI/xAI convention) — the constants and mixin keep the KIMI_*/
# _kimi_* names because the MODELS are branded kimi-*. A legacy saved provider
# value "Kimi" (2026-07-25 initial wiring) normalizes to "Moonshot" in
# _restore_model_params.
# Reached with the openai SDK pointed at KIMI_DEFAULT_BASE_URL, on its Chat
# Completions endpoint — the only OpenAI-compatible one Kimi had when this was
# wired, so the provider does NOT reuse _messages_to_responses /
# _tools_to_responses: it has its own translators in myagent/kimi_mixin.py.
# (Moonshot's docs have since gained a Responses API and an Anthropic-style
# Messages API, seen 2026-12-31; MyAgent uses neither.) Requires
# MOONSHOT_API_KEY (KIMI_API_KEY also accepted). Catalog, parameters, and the
# reasoning_content round-trip contract verified against platform.kimi.ai docs
# 2026-07-25.
KIMI_DEFAULT_BASE_URL = "https://api.moonshot.ai/v1"
# Mirrors the PICKER (the live /v1/models catalog minus the retiring K2 line
# below), re-verified with a real key 2026-10-26: the catalog serves six ids —
# the K3 line kimi-k3.1-pro / kimi-k3.1-pro-highspeed (new since the
# 2026-09-23 audit: "the first model of the new K3.1 series and Kimi's most
# capable flagship", 1M context, vision, $2 / $10 against k3's $3 / $15 — the
# default since that day, and Moonshot's own migration target) and kimi-k3,
# and the K2 line kimi-k2.6 / kimi-k2.7-code / -highspeed, which the models
# page closes to new accounts on 2026-10-31 and retires "by the end of
# December 2026" — so it is hidden from the picker and unpriced (the
# retiring-models policy; KIMI_DEPRECATED_MODEL_PREFIXES) while its PARAM
# wiring below stays and a pinned instruction still runs it, served, behind
# the "hidden from the model picker" warning. kimi-k2.5 was retired
# 2026-08-31 (a 404 since). A SEVENTH id since late December 2026 (served on
# 2026-12-31, not on 2026-12-27): kimi-k3.2-flash, "Kimi's first Flash model"
# — 1M context, text / image / video input, $0.30 / $1.20 — which the picker
# took the day the listing served it (every kimi-k id is taken) and this list
# gained on 2026-12-31. The K2 line was still served that day.
KIMI_FALLBACK_MODELS = ["kimi-k3.1-pro", "kimi-k3", "kimi-k3.1-pro-highspeed",
                        "kimi-k3.2-flash"]
KIMI_DEFAULT_MODEL = KIMI_FALLBACK_MODELS[0]
# The retiring K2 line — the DOTTED k2.x ids (k2.6, k2.7-code, -highspeed;
# k2.5 is gone already; the DASH family kimi-k2-* is dropped from the served
# set altogether, discontinued 2026-05-25): hidden from the picker by
# _fetch_kimi_models, kept served. Delete the entry once Moonshot's shutdown
# makes the ids 404, or to re-offer them.
KIMI_DEPRECATED_MODEL_PREFIXES = ("kimi-k2.",)
# reasoning_effort support by family (longest prefix wins) — the K3 LINE: the
# "kimi-k3" prefix covers kimi-k3, kimi-k3.1-pro and -highspeed, which the
# docs give identical parameter constraints. NOTE the sparse ladder:
# none/low/high/max, NO medium (the API default is max);
# _kimi_reasoning_effort() coerces stale saved efforts from other providers.
# "none" joined 2026-09-23: probed live, it is a real OFF switch (no
# reasoning_content, no reasoning tokens, and the prompt loses the reasoning
# preamble — 31 prompt tokens against 99), where the API also accepts
# "medium" and even "banana" in silence with no measurable effect, so
# acceptance alone proved nothing and only "none" earned a rung. Re-measured
# 2026-10-26 on all three K3 ids (0 reasoning tokens, 146 prompt tokens
# against 214 at low) although the docs say "You can't — K3.1 Pro always
# thinks" and the listing's valid_efforts names low/high/max only — which is
# why this hand-verified table answers BEFORE the listing's ladder
# (_kimi_reasoning_values): a model the table does not name takes the
# listing's rungs, in KIMI_EFFORT_LADDER order. k2.6/k2.5 use the thinking
# on/off checkbox instead; k2.7-code has no knob.
# kimi-k3.2-flash has a ladder of its OWN (2026-12-31): the parameter
# reference, the reasoning-effort guide, the thinking guide and its quickstart
# all give it FIVE levels — low / medium / high / xhigh / max, default max —
# where the rest of the line has three. Until that day it took the "kimi-k3"
# row by prefix, so Medium and Xhigh were not offered and a saved medium was
# sent as high. Measured the same day, because the API still accepts ANY
# string in silence (an invalid one is answered, reasoning and all, like a
# valid one) and the listing still names low / high / max for this id: one
# question, 16 calls a level, the median reasoning tokens 355 / 438 / 521 /
# 607 / 1,590 and the right answers 6 / 10 / 14 / 13 / 16 of 16 — each
# documented level's median above the one below it (low against medium
# settled on 46 calls each). "none" is on its ladder as on the others', and
# as unlisted: 0 reasoning tokens, a prompt 72 tokens shorter
# (docs/kimi-model-audit-2026-12-31.md).
KIMI_REASONING_EFFORT = {
    "kimi-k3": ["none", "low", "high", "max"],
    "kimi-k3.2-flash": ["none", "low", "medium", "high", "xhigh", "max"],
}
# The canonical order of a listing-published ladder (the K3 line's listing
# entries carry reasoning_efforts.valid_efforts since 2026-10). xhigh joined
# 2026-12-31 with kimi-k3.2-flash's documented ladder: a listing that names
# it must not have it sorted behind max.
KIMI_EFFORT_LADDER = ("none", "low", "medium", "high", "xhigh", "max")
# The output cap the K3 line is sent as max_completion_tokens — the API's own
# documented default for kimi-k3.1-pro / -highspeed / kimi-k3 ("defaults to
# 131072 and can be set up to 1048576"), thinking on or off: until 2026-10-26
# the K2 rule's 32,768 was sent, which LOWERED the server's default and would
# have cut a long max-effort turn short (the Anthropic rule since 2026-10-11:
# never cap a model below its own ceiling). The K2 line keeps MAX_TOKENS /
# MAX_TOKENS_THINKING.
KIMI_MAX_COMPLETION_TOKENS = {"kimi-k3": 131072}
# Models whose thinking can be toggled via {"thinking": {"type": "enabled" |
# "disabled"}} (thinking is ON by default server-side for both).
KIMI_THINKING_TOGGLE_PREFIXES = ("kimi-k2.6", "kimi-k2.5")
# Models that ALWAYS think — no thinking param accepted (k2.7-code errors on
# any value but its baked-in one; the K3 line uses reasoning_effort instead,
# its measured "none" rung the one exception). The listing's
# supports_thinking_type == "only" (the K3 line's value) says the same for a
# model this tuple does not name (_kimi_thinking_active).
KIMI_ALWAYS_THINKING_PREFIXES = ("kimi-k3", "kimi-k2.7-code")
# Models that do NOT support Preserved Thinking: reasoning_content must NOT be
# sent back on assistant messages (kimi-k2.5 is documented as unsupported).
# Every other kimi model REQUIRES the round-trip during tool-call loops —
# see _messages_to_kimi. Future unknown models default to round-tripping
# (the docs' direction of travel), backstopped by the 400 ladder.
KIMI_NO_REASONING_ROUNDTRIP_PREFIXES = ("kimi-k2.5",)
# Text-only Kimi families (no image input) — the weak-desktop-combo warning
# fires for these — the OFFLINE fallback behind _is_kimi_vision_model: the
# /v1/models listing publishes supports_image_in per model (kept in
# _kimi_caps by _fetch_kimi_models since 2026-09-23) and decides first.
# EMPTY since that audit: every served Kimi model reports image input,
# INCLUDING the k2.7-code coding line (the models doc once called it
# text-only; live, both k2.7-code and -highspeed read a red test square as
# "Red"); re-verified 2026-10-26 — all six served ids, the K3.1 Pro line
# included, list text, image and video input. The tuple stays so a future
# text-only tier is one entry away.
KIMI_NON_VISION_PREFIXES = ()
PARALLEL_SAFE_TOOLS = {"web_search", "fetch_webpage", "csv_search", "get_skill", "read_document",
                       "read_file", "glob_files", "grep_files",
                       "view_image",   # a file read: no device, no screenshot state

                       # run_instruction: each spawn is an independent child PROCESS, and a
                       # waited call blocks only its own executor thread — so several
                       # run_instruction calls in ONE assistant turn become concurrent
                       # waited children (parallel fan-out). The shared-state prologue is
                       # serialized by skills_mixin._SPAWN_LOCK, and simultaneous children
                       # can't collide on an instance slot (O_EXCL claim in state_mixin).
                       # manage_instructions/manage_skills stay sequential.
                       "run_instruction"}

# ── Excel live-workbook tools ────────────────────────────────────────────────
# Native tools that drive the running Excel application via xlwings (COM on
# Windows, AppleScript on macOS) — NOT file-level xlsx editing: changes appear
# live in the open workbook, formulas recalculate, and existing VBA macros can
# run. Attaches to the user's already-open Excel instance when there is one.
# Conditionally included in _get_tools() only when self.excel_enabled.get()
# is True AND _HAS_EXCEL is True. Dispatch is the namespaced excel_* pattern
# (myagent/excel_mixin.py).

# excel_sheet's action set — single source of truth for the schema enum below
# AND the mixin's guard/error message (excel_mixin imports it as
# SHEET_ACTIONS), so a new action can't reach one list and miss the other.
EXCEL_SHEET_ACTIONS = ("list", "add", "rename", "delete", "activate", "clear", "move")

# excel_table's action set and display options (2026-11-18) — the same single
# source of truth: the schema's enum and its boolean properties are built from
# these, and excel_mixin imports both for its guard and for what each option
# sets, so neither list can gain an entry the other lacks.
EXCEL_TABLE_ACTIONS = ("list", "create", "update", "convert_to_range")

# tool parameter → (the xlwings Table attribute it sets, the words list /
# create / update report it with, the schema's description of it).
EXCEL_TABLE_OPTIONS = {
    "banded_rows": ("show_table_style_row_stripes", "banded rows",
                    "Shade alternate rows (Excel's default: on)."),
    "banded_columns": ("show_table_style_column_stripes", "banded columns",
                       "Shade alternate columns (default: off)."),
    "first_column": ("show_table_style_first_column", "first column emphasised",
                     "Emphasise the first column (default: off)."),
    "last_column": ("show_table_style_last_column", "last column emphasised",
                    "Emphasise the last column (default: off)."),
    "total_row": ("show_totals", "total row",
                  "Show a Total row under the data (default: off)."),
    "filter_buttons": ("show_autofilter", "filter buttons",
                       "Show the filter drop-downs in the header row (default: on)."),
}

EXCEL_TOOLS = [
    {
        "name": "excel_open",
        "description": (
            "Connect to Excel and report what is open, optionally opening or creating a "
            "workbook first. Attaches to the user's running Excel instance when there is "
            "one (so you can work inside a workbook the user already has open), otherwise "
            "launches Excel visibly. Call this FIRST before other excel_* tools. Returns "
            "the open workbooks, their sheets, and the active sheet's used range."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": (
                        "Workbook file to open (.xlsx/.xlsm/.csv). Omit to just attach "
                        "and look around. If that file is already open, attaches to it."
                    ),
                },
                "create": {
                    "type": "boolean",
                    "description": "If true and 'path' does not exist, create a new workbook and save it there.",
                },
                "password": {
                    "type": "string",
                    "description": (
                        "Password for an open-protected workbook (only used when "
                        "opening from disk). Attaching to an already-open workbook "
                        "never needs it — if the user opened the file themselves, "
                        "omit this."
                    ),
                },
                "write_res_password": {
                    "type": "string",
                    "description": (
                        "Password for WRITE ACCESS to a write-reserved workbook — a "
                        "second, separate password from 'password'. Without it Excel "
                        "stops on a 'reserved by ... enter password for write access, "
                        "or open read only' dialog that nothing can answer in an "
                        "unattended run. Supply it whenever the workbook is "
                        "write-reserved and the run needs to make changes."
                    ),
                },
                "ignore_read_only_recommended": {
                    "type": "boolean",
                    "description": (
                        "Set true to mute the 'author would like you to open this "
                        "read-only' prompt, which otherwise blocks an unattended open. "
                        "Unrelated to 'write_res_password' — that one is a real "
                        "password, this is only a recommendation flag."
                    ),
                },
            },
            "required": [],
        },
    },
    {
        "name": "excel_read",
        "description": (
            "Read a cell range as a table labeled with real row numbers and column "
            "letters. Values are the CURRENT calculated results; set formulas=true to "
            "see formula text instead. Defaults to the used range of the active sheet "
            "of the active workbook."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "workbook": {
                    "type": "string",
                    "description": "Workbook name (e.g. 'Budget.xlsx'). Default: the active workbook.",
                },
                "sheet": {
                    "type": "string",
                    "description": "Sheet name. Default: the active sheet.",
                },
                "range": {
                    "type": "string",
                    "description": "A1-style range like 'A1:D20', or a named range. Default: the sheet's used range.",
                },
                "formulas": {
                    "type": "boolean",
                    "description": "Return formula text (e.g. '=SUM(B2:B9)') instead of calculated values.",
                },
                "max_cells": {
                    "type": "number",
                    "description": "Cap on cells returned (default 4000). Larger ranges are truncated with a notice.",
                },
            },
            "required": [],
        },
    },
    {
        "name": "excel_write",
        "description": (
            "Write values or formulas into cells, starting at start_cell and filling "
            "right/down from the 2D 'values' array. Each cell is a string EXACTLY as you "
            "would type it into Excel: '42' becomes a number, 'Revenue' text, "
            "'2026-08-01' a date (use ISO dates), '=SUM(B2:B9)' a live formula. Empty "
            "string = empty cell (short rows are padded with empty cells, clearing "
            "them). The recalculated result of the written range is returned when small."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "workbook": {
                    "type": "string",
                    "description": "Workbook name. Default: the active workbook.",
                },
                "sheet": {
                    "type": "string",
                    "description": "Sheet name. Default: the active sheet.",
                },
                "start_cell": {
                    "type": "string",
                    "description": "Top-left target cell, e.g. 'B2'.",
                },
                "values": {
                    "type": "array",
                    "items": {"type": "array", "items": {"type": "string"}},
                    "description": (
                        "2D array of rows of cell strings. A single row is "
                        "[[\"a\", \"b\", \"c\"]]; a single column is [[\"a\"], [\"b\"], [\"c\"]]."
                    ),
                },
            },
            "required": ["start_cell", "values"],
        },
    },
    {
        "name": "excel_format",
        "description": (
            "Apply formatting to a range: bold/italic, font size/color, fill color, "
            "number format, column width, autofit. Only the provided properties change."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "workbook": {
                    "type": "string",
                    "description": "Workbook name. Default: the active workbook.",
                },
                "sheet": {
                    "type": "string",
                    "description": "Sheet name. Default: the active sheet.",
                },
                "range": {
                    "type": "string",
                    "description": "A1-style range, e.g. 'A1:D1', or whole columns like 'C:C'.",
                },
                "bold": {"type": "boolean", "description": "Bold on/off."},
                "italic": {"type": "boolean", "description": "Italic on/off."},
                "font_size": {"type": "number", "description": "Font size in points."},
                "font_color": {"type": "string", "description": "Font color as hex '#RRGGBB'."},
                "fill_color": {
                    "type": "string",
                    "description": "Cell background as hex '#RRGGBB', or 'none' to clear the fill.",
                },
                "number_format": {
                    "type": "string",
                    "description": "Excel format code, e.g. '0.00', '$#,##0.00', 'dd/mm/yyyy', '0%'.",
                },
                "column_width": {"type": "number", "description": "Column width in Excel character units."},
                "autofit": {"type": "boolean", "description": "Auto-size the range's columns and rows to their content."},
            },
            "required": ["range"],
        },
    },
    {
        "name": "excel_sheet",
        "description": (
            "Manage worksheets: list (names + used-range sizes, in tab order), add, "
            "rename, delete, activate, clear, or move one. add and move take 'before' "
            "or 'after' — the name of another sheet — to say where the tab goes; "
            "without either, add puts the new sheet last."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": list(EXCEL_SHEET_ACTIONS),
                    "description": "The operation to perform.",
                },
                "workbook": {
                    "type": "string",
                    "description": "Workbook name. Default: the active workbook.",
                },
                "name": {
                    "type": "string",
                    "description": "Sheet name (required for every action except list).",
                },
                "new_name": {
                    "type": "string",
                    "description": "New sheet name (rename only).",
                },
                "before": {
                    "type": "string",
                    "description": "add / move: put the sheet directly before this sheet.",
                },
                "after": {
                    "type": "string",
                    "description": (
                        "add / move: put the sheet directly after this sheet. Give "
                        "'before' or 'after', not both."
                    ),
                },
            },
            "required": ["action"],
        },
    },
    {
        "name": "excel_table",
        "description": (
            "Manage Excel tables — the named 'Format as Table' ranges (ListObjects) with "
            "a header row, a banded style and filter buttons. list reports every table: "
            "its sheet, range, style and each column's letter and header (use it to "
            "address a table's columns by header name). create turns a range whose FIRST "
            "ROW holds the headers into a table. update renames, restyles or resizes "
            "one. convert_to_range turns one back into ordinary cells, keeping the data "
            "and the look."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": list(EXCEL_TABLE_ACTIONS),
                    "description": "The operation to perform.",
                },
                "workbook": {
                    "type": "string",
                    "description": "Workbook name. Default: the active workbook.",
                },
                "sheet": {
                    "type": "string",
                    "description": (
                        "Sheet name. create: the sheet 'range' is on (default: the active "
                        "sheet). list: only that sheet's tables (default: every sheet). "
                        "update / convert_to_range: not needed — a table is found by name."
                    ),
                },
                "name": {
                    "type": "string",
                    "description": (
                        "The table's name: required for update and convert_to_range; for "
                        "create, the name to give it (Excel picks Table1, Table2 … when "
                        "omitted). Letters, digits, underscores and periods, starting with "
                        "a letter or an underscore; no spaces; not something that reads as "
                        "a cell reference (A1, R1C1); unique in the workbook."
                    ),
                },
                "range": {
                    "type": "string",
                    "description": (
                        "A1-style range whose first row is the header row, e.g. 'B8:F20'. "
                        "Required for create. With update it resizes the table — the "
                        "header row stays where it is and at least one data row remains."
                    ),
                },
                "new_name": {
                    "type": "string",
                    "description": "New table name (update only).",
                },
                "style": {
                    "type": "string",
                    "description": (
                        "Table style name: TableStyleLight1-21, TableStyleMedium1-28 "
                        "(TableStyleMedium2 is Excel's default) or TableStyleDark1-11."
                    ),
                },
                **{param: {"type": "boolean", "description": text}
                   for param, (_attr, _words, text) in EXCEL_TABLE_OPTIONS.items()},
            },
            "required": ["action"],
        },
    },
    {
        "name": "excel_freeze_panes",
        "description": (
            "Freeze the top rows and / or the left columns of a sheet so they stay in "
            "view while the rest scrolls: rows=1 keeps a header row visible, rows=8 "
            "freezes rows 1-8, columns=1 freezes column A — give either or both. rows=0 "
            "with columns=0 unfreezes (and removes any split). Called with neither, it "
            "only reports the sheet's panes. It acts on the named workbook's own window "
            "and leaves the active sheet as it was."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "workbook": {
                    "type": "string",
                    "description": "Workbook name. Default: the active workbook.",
                },
                "sheet": {
                    "type": "string",
                    "description": "Sheet name. Default: the active sheet.",
                },
                "rows": {
                    "type": "number",
                    "description": "How many rows to keep frozen at the top (0 = none).",
                },
                "columns": {
                    "type": "number",
                    "description": "How many columns to keep frozen at the left (0 = none).",
                },
            },
            "required": [],
        },
    },
    {
        "name": "excel_zoom",
        "description": (
            "Set a sheet's zoom — the magnification its window shows it at, 10 to 400 "
            "percent — or, called without 'percent', report it. Every sheet has a zoom "
            "of its own. It acts on the named workbook's own window and leaves the "
            "active sheet as it was."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "workbook": {
                    "type": "string",
                    "description": "Workbook name. Default: the active workbook.",
                },
                "sheet": {
                    "type": "string",
                    "description": "Sheet name. Default: the active sheet.",
                },
                "percent": {
                    "type": "number",
                    "description": "Zoom in percent: a whole number from 10 to 400 (100 = actual size).",
                },
            },
            "required": [],
        },
    },
    {
        "name": "excel_find",
        "description": (
            "Search cells for text (case-insensitive substring) or a number (exact "
            "match). Searches every sheet of the workbook unless 'sheet' is given. "
            "Returns matching cell addresses with their values."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "Text or number to search for.",
                },
                "workbook": {
                    "type": "string",
                    "description": "Workbook name. Default: the active workbook.",
                },
                "sheet": {
                    "type": "string",
                    "description": "Limit the search to one sheet.",
                },
                "max_results": {
                    "type": "number",
                    "description": "Stop after this many matches (default 50).",
                },
            },
            "required": ["text"],
        },
    },
    {
        "name": "excel_run_macro",
        "description": (
            "Run an existing VBA macro from a workbook (e.g. 'RefreshAll' or "
            "'Module1.UpdateReport'). Macros must already exist in the workbook — this "
            "cannot create VBA code."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "macro": {
                    "type": "string",
                    "description": "Macro name, optionally module-qualified.",
                },
                "workbook": {
                    "type": "string",
                    "description": "Workbook containing the macro. Default: the active workbook.",
                },
                "args": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Positional arguments passed to the macro.",
                },
            },
            "required": ["macro"],
        },
    },
    {
        "name": "excel_save",
        "description": "Save a workbook (or Save As when 'path' is given).",
        "input_schema": {
            "type": "object",
            "properties": {
                "workbook": {
                    "type": "string",
                    "description": "Workbook name. Default: the active workbook.",
                },
                "path": {
                    "type": "string",
                    "description": "Save As target path. Required for a workbook that has never been saved.",
                },
            },
            "required": [],
        },
    },
    {
        "name": "excel_close",
        "description": (
            "Close a workbook (saving first by default). A workbook that has never been "
            "saved to disk is discarded unless you excel_save it with a path first. "
            "quit_app=true additionally quits Excel, but ONLY if no other workbooks "
            "remain open — the user's own open workbooks are never closed."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "workbook": {
                    "type": "string",
                    "description": "Workbook to close. Optional ONLY while one workbook is open (then that one); with several open it is required — the tool refuses rather than close whichever the user has active.",
                },
                "save": {
                    "type": "boolean",
                    "description": "Save before closing (default true).",
                },
                "quit_app": {
                    "type": "boolean",
                    "description": "Also quit Excel afterwards — only honored when no other workbooks remain open.",
                },
            },
            "required": [],
        },
    },
]

# ── Physical tools ───────────────────────────────────────────────────────────
# Tools that sense the room the computer sits in rather than the computer
# itself — two: camera_capture, a still photo from a webcam, returned to the
# model the way a screenshot is, and microphone_listen (2026-09-22), a few
# seconds of the room's sound returned as a transcript through the Voice Setup
# speech-to-text model. Their own checkbox (Physical) and NOT part
# of DESKTOP_TOOLS, for three reasons: consent (a camera sees the room and
# whoever is in it, so an instruction that only drives the mouse must not gain
# it), coordinates (a photo is not a click surface — it never touches the
# screenshot pipeline's scale / offset state), and dependency (OpenCV, not
# pyautogui).
# Conditionally included in _get_tools() only when self.physical_enabled.get()
# is True, each tool only when its own package is installed (_HAS_CAMERA /
# _HAS_MICROPHONE). Dispatch is the namespaced camera_* / microphone_* pattern
# (myagent/physical_mixin.py).
PHYSICAL_TOOLS = [
    {
        "name": "camera_capture",
        "description": (
            "Take a still photo with a camera attached to this computer (the built-in "
            "webcam by default) and look at it. The photo shows the PHYSICAL scene in "
            "front of the camera — the room, a person, an object held up to the lens — "
            "NOT the screen: use screenshot for the screen, and never pass coordinates "
            "read from a photo to mouse_click. The camera is opened for this one photo "
            "and released again; its indicator light is on for the few seconds the "
            "exposure takes to settle. Pass save_path to also keep the photo as a file, "
            "e.g. to attach it to an email. To watch something over time, pace the loop "
            "with delay_seconds (wait, then photo, in one call) rather than a separate "
            "sleep command."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "camera": {
                    "type": "integer",
                    "description": "Which camera, by index: 0 = the first / built-in one (the default), 1 = the next, and so on. Only needed on a computer with more than one camera.",
                },
                "delay_seconds": {
                    "type": "number",
                    "description": "Optional self-timer: wait this many seconds (0-600), THEN take the photo. The way to pace a monitoring loop — each call is one wait plus one photo, and STOP interrupts the wait.",
                },
                "save_path": {
                    "type": "string",
                    "description": "Optional. Also save the photo, at the camera's full resolution, to this file path (.jpg or .png; .jpg is added when the path has no extension). Refused when the file already exists — pick a new name.",
                },
            },
            "required": [],
        },
    },
    {
        "name": "microphone_listen",
        "description": (
            "Listen through this computer's microphone for a number of seconds and return "
            "what was said, as text (speech-to-text through the provider and model chosen "
            "in Voice Setup). Use it to hear a person in the room: a spoken instruction, "
            "the answer to something you said with a speech command, a name or number read "
            "out. The microphone is opened for this one call and released again. Silence is "
            "reported as such and costs nothing; speech costs one transcription call. "
            "Listening IS the wait: to watch and listen in turns, alternate camera_capture "
            "and microphone_listen rather than adding a sleep command. STOP interrupts it."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "seconds": {
                    "type": "number",
                    "description": "How long to listen, in seconds (default 5, maximum 600). Allow enough for a sentence; the call returns only when the time is up.",
                },
            },
            "required": [],
        },
    },
]

# ── MCP (Model Context Protocol) ─────────────────────────────────────────────
# MCP_TOOLS is populated at runtime by MCPMixin._list_tools_for_server(), per
# server, as each configured MCP server connects. Tool names are namespaced with
# the server name (e.g. "filesystem__read_file") so dispatch can route to the
# right server in _execute_tool. Empty by default — appended to _get_tools()
# output only when self.mcp_enabled.get() is True AND _HAS_MCP is True.
MCP_TOOLS = []

# Per-user MCP server configuration. JSON shape mirrors Claude Desktop / Cursor:
#   {"servers": {"<name>": {"command": "<bin>", "args": [...], "env": {...}}, ...}}
# Allows existing community MCP servers (filesystem, github, slack, etc.) to
# drop in by config alone, no Python changes required.
MCP_SERVERS_PATH = "mcp_servers.json"

# Tool-name separator used to namespace MCP tools. The model sees
# "<server>__<tool>" (double underscore) which is allowed by all four
# providers' tool name regexes and unambiguously splittable.
MCP_NAME_SEP = "__"

# ── Google (Gmail) native tools ──────────────────────────────────────────────
# Native MyAgent tools that wrap the Gmail API directly via google-api-python-client
# (not MCP — see myagent/gmail_mixin.py for the rationale). The `account` parameter
# on every tool is a placeholder enum here; `_get_tools()` patches in the real
# enum at runtime from `~/.config/myagent-google/accounts.json` so the model only
# ever sees actually-configured accounts. Conditionally included in _get_tools()
# only when self.google_enabled.get() is True AND _HAS_GOOGLE is True.
GOOGLE_TOOLS = [
    {
        "name": "gmail_search",
        "description": (
            "Search Gmail messages using Gmail's standard query syntax. Examples: "
            "'from:alice@example.com is:unread', 'subject:invoice newer_than:7d', "
            "'has:attachment larger:1M'. Returns id, threadId, snippet, subject, "
            "from, to, date for each match. Use gmail_read on a specific id to get "
            "the full body."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string", "description": "Which Gmail account to search"},
                "q": {"type": "string", "description": "Gmail search query"},
                "max_results": {"type": "integer", "description": "Maximum results (default 25, max 500)"},
            },
            "required": ["account", "q"],
        },
    },
    {
        "name": "gmail_read",
        "description": (
            "Fetch the full content of a single message by ID, including headers, "
            "body, snippet, labelIds, AND an attachments array (always included — "
            "small payload). Use the format parameter to control body "
            "representation: 'text' (default, plain-text body if present, "
            "otherwise a structural HTML-to-text conversion that drops "
            "<script>/<style> CONTENT, adds newlines at block-level tags like "
            "<p>/<br>/<div>/<h1-6>/<li>/<tr>, and decodes HTML entities like "
            "&amp;/&nbsp; — much cleaner than naive tag stripping on marketing "
            "emails), 'html' (raw HTML only — empty if message is text-only), "
            "or 'both' (returns body AND body_html as separate fields). Bodies "
            "are truncated at 50,000 chars with body_truncated / "
            "body_html_truncated flags. Each attachment entry has filename, "
            "mime_type, size, attachment_id, part_id, inline — use attachment_id "
            "with gmail_get_attachment to download the bytes."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string", "description": "Which Gmail account"},
                "message_id": {"type": "string", "description": "Gmail message ID (from gmail_search results)"},
                "format": {
                    "type": "string", "enum": ["text", "html", "both"],
                    "description": "Body representation to return (default 'text')",
                },
            },
            "required": ["account", "message_id"],
        },
    },
    {
        "name": "gmail_get_attachment",
        "description": (
            "Download a single attachment from a Gmail message and save it to "
            "a local file path. First call gmail_read on the message to get "
            "the attachments[] array; pick the entry you want and pass its "
            "attachment_id here along with message_id. Non-destructive — "
            "creates a local file, doesn't modify Gmail state. Refuses to "
            "overwrite an existing file unless overwrite=true; on refusal "
            "returns an error string so the agent can choose a different path. "
            "For inline attachments (inline=true in the attachments[] list), "
            "the bytes are already in the message body; this tool doesn't "
            "apply — re-fetch via gmail_read with format='both' instead."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "message_id": {"type": "string", "description": "Message ID containing the attachment"},
                "attachment_id": {"type": "string", "description": "Attachment ID from gmail_read's attachments[] field"},
                "save_to": {"type": "string", "description": "Local file path to save the bytes to (absolute path recommended; parent dirs auto-created)"},
                "overwrite": {"type": "boolean", "description": "If true, overwrite an existing file at save_to (default false)"},
            },
            "required": ["account", "message_id", "attachment_id", "save_to"],
        },
    },
    {
        "name": "gmail_send",
        "description": (
            "Send a new email. ALWAYS prompts the user with a modal confirmation "
            "dialog showing recipient/subject/body preview before sending. The user "
            "can deny — if so the tool returns 'user denied'. Use this for any "
            "outbound message; for safer review-then-send flows, use gmail_create_draft "
            "first and let the user inspect the draft. Supports optional file "
            "attachments (combined raw size up to ~20 MB; Gmail's hard ceiling is "
            "25 MB after base64 encoding)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string", "description": "Which Gmail account to send from"},
                "to": {"type": "string", "description": "Recipient email address (comma-separated for multiple)"},
                "subject": {"type": "string", "description": "Subject line"},
                "body": {"type": "string", "description": "Plain-text email body (always required even when sending HTML — used as the fallback for clients that don't render HTML)"},
                "body_html": {"type": "string", "description": "Optional HTML body. When provided, sends as multipart/alternative — clients render the HTML version, plain-text body is the fallback. Both should convey the same content."},
                "cc": {"type": "string", "description": "Optional CC recipients (comma-separated)"},
                "bcc": {"type": "string", "description": "Optional BCC recipients (comma-separated)"},
                "attachments": {
                    "type": "array", "items": {"type": "string"},
                    "description": "Optional list of absolute file paths to attach. MIME type auto-detected from extension.",
                },
            },
            "required": ["account", "to", "subject", "body"],
        },
    },
    {
        "name": "gmail_reply",
        "description": (
            "Reply to an existing message with PROPER GMAIL THREADING. Use this "
            "(not gmail_send) when replying to a message you've already fetched "
            "via gmail_search/gmail_read — it sets the In-Reply-To and References "
            "headers and passes the original's threadId so the reply nests inside "
            "the existing conversation in Gmail's UI. Defaults the To: to the "
            "original sender; pass an explicit 'to' to override (e.g., for "
            "replying to a list address rather than the original poster). "
            "Prepends 'Re: ' to the subject only if not already present. "
            "Requires confirmation; supports attachments."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string", "description": "Which Gmail account to reply from"},
                "message_id": {"type": "string", "description": "ID of the message being replied to (from gmail_search/gmail_read)"},
                "body": {"type": "string", "description": "Plain-text reply body (always required even when sending HTML — used as fallback for non-HTML clients)"},
                "body_html": {"type": "string", "description": "Optional HTML reply body. When provided, sends as multipart/alternative."},
                "to": {"type": "string", "description": "Optional override of reply target (default: original sender)"},
                "cc": {"type": "string", "description": "Optional CC"},
                "bcc": {"type": "string", "description": "Optional BCC"},
                "attachments": {
                    "type": "array", "items": {"type": "string"},
                    "description": "Optional file paths to attach",
                },
            },
            "required": ["account", "message_id", "body"],
        },
    },
    {
        "name": "gmail_create_draft",
        "description": (
            "Create a draft (does NOT send). No confirmation dialog — drafts are "
            "non-destructive. Useful for letting the user inspect a proposed email "
            "in Gmail's UI before authorising send_draft. Supports attachments "
            "(same ~20 MB combined limit as gmail_send)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string", "description": "Which Gmail account"},
                "to": {"type": "string", "description": "Recipient email address"},
                "subject": {"type": "string", "description": "Subject line"},
                "body": {"type": "string", "description": "Plain-text email body (always required; fallback for HTML)"},
                "body_html": {"type": "string", "description": "Optional HTML body. Sends as multipart/alternative when provided."},
                "cc": {"type": "string", "description": "Optional CC"},
                "bcc": {"type": "string", "description": "Optional BCC"},
                "attachments": {
                    "type": "array", "items": {"type": "string"},
                    "description": "Optional file paths to attach",
                },
            },
            "required": ["account", "to", "subject", "body"],
        },
    },
    {
        "name": "gmail_list_drafts",
        "description": "List recent drafts in an account with id, to, subject, snippet.",
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "max_results": {"type": "integer", "description": "Maximum drafts (default 25, max 100)"},
            },
            "required": ["account"],
        },
    },
    {
        "name": "gmail_send_draft",
        "description": (
            "Send an existing draft by ID. Prompts the user with a modal "
            "confirmation showing the recipient and subject before sending."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "draft_id": {"type": "string", "description": "Draft ID from gmail_list_drafts"},
            },
            "required": ["account", "draft_id"],
        },
    },
    {
        "name": "gmail_trash",
        "description": (
            "Move one or more messages to Trash (soft delete; recoverable from "
            "Gmail's UI for 30 days). Prompts the user with a modal confirmation "
            "showing the count and IDs before trashing. Pass message_ids as a list."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "message_ids": {
                    "type": "array", "items": {"type": "string"},
                    "description": "Message IDs to trash",
                },
            },
            "required": ["account", "message_ids"],
        },
    },
    {
        "name": "gmail_untrash",
        "description": "Restore one or more messages from Trash back to the inbox/labels they had.",
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "message_ids": {
                    "type": "array", "items": {"type": "string"},
                    "description": "Message IDs to untrash",
                },
            },
            "required": ["account", "message_ids"],
        },
    },
    {
        "name": "gmail_list_labels",
        "description": "List all labels (system + user-created) for an account. Returns id, name, type.",
        "input_schema": {
            "type": "object",
            "properties": {"account": {"type": "string"}},
            "required": ["account"],
        },
    },
    {
        "name": "gmail_create_label",
        "description": (
            "Create a new user-defined label. Non-destructive — no confirmation. "
            "Returns the new label's id and name. Errors with 409 if a label with "
            "this name already exists in the account."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "name": {"type": "string", "description": "Label name (can be nested with '/' e.g. 'Work/Projects/Q1')"},
                "label_list_visibility": {
                    "type": "string", "enum": ["labelShow", "labelShowIfUnread", "labelHide"],
                    "description": "Visibility in the label list sidebar (default: labelShow)",
                },
                "message_list_visibility": {
                    "type": "string", "enum": ["show", "hide"],
                    "description": "Visibility of the label tag in message lists (default: show)",
                },
            },
            "required": ["account", "name"],
        },
    },
    {
        "name": "gmail_delete_label",
        "description": (
            "Delete a user label. DESTRUCTIVE — removes the label from EVERY "
            "message that has it (messages themselves are not deleted, but the "
            "labelling is gone permanently — recreating the label does not "
            "re-apply it to previously-labelled messages). Requires user "
            "confirmation via the standard dialog. System labels (INBOX, SENT, "
            "TRASH, STARRED, etc.) cannot be deleted; Gmail returns 400."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "label_id": {"type": "string", "description": "Label ID from gmail_list_labels"},
            },
            "required": ["account", "label_id"],
        },
    },
    {
        "name": "gmail_modify_labels",
        "description": (
            "Add and/or remove labels on one or more messages. Use label IDs from "
            "gmail_list_labels (system labels: INBOX, UNREAD, STARRED, IMPORTANT, "
            "TRASH, SPAM, SENT, DRAFT, CATEGORY_*)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "message_ids": {"type": "array", "items": {"type": "string"}},
                "add_labels": {"type": "array", "items": {"type": "string"}, "description": "Label IDs to add"},
                "remove_labels": {"type": "array", "items": {"type": "string"}, "description": "Label IDs to remove"},
            },
            "required": ["account", "message_ids"],
        },
    },
    {
        "name": "gmail_mark_read",
        "description": "Mark one or more messages as read (read=true) or unread (read=false).",
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "message_ids": {"type": "array", "items": {"type": "string"}},
                "read": {"type": "boolean", "description": "true to mark read (removes UNREAD), false to mark unread"},
            },
            "required": ["account", "message_ids"],
        },
    },
    {
        "name": "gmail_list_threads",
        "description": (
            "List conversation threads matching a query. Useful when you want to "
            "operate on whole threads rather than individual messages. Returns "
            "thread_id, snippet, history_id."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "q": {"type": "string", "description": "Gmail search query"},
                "max_results": {"type": "integer", "description": "Maximum threads (default 25, max 500)"},
            },
            "required": ["account", "q"],
        },
    },
]

# Config paths for the Google integration. See myagent/gmail_mixin.py for OAuth flow.
GOOGLE_CONFIG_DIR = os.path.expanduser("~/.config/myagent-google")
GOOGLE_ACCOUNTS_FILE = os.path.join(GOOGLE_CONFIG_DIR, "accounts.json")

# Gmail tools whose destructive nature warrants a modal confirmation dialog by
# default. The PS Safety / Shell Safety dialog exposes one checkbox per entry
# here so the user can selectively bypass confirmations per-instruction. Bypass
# state is stored in the same `_disabled_confirm_patterns` set as the shell
# regex patterns — tool names and patterns coexist there as opaque strings,
# distinguished by which code path looks them up.
GMAIL_CONFIRM_TOOLS = [
    "gmail_send", "gmail_reply", "gmail_send_draft",
    "gmail_trash", "gmail_delete_label",
]

# ── Outlook / Microsoft 365 native tools (via Microsoft Graph) ───────────────
# Native MyAgent tools that wrap the Microsoft Graph mail API directly via MSAL
# OAuth (not MCP — see myagent/outlook_mixin.py for the rationale). The `account`
# parameter on every tool is a placeholder enum here; `_get_tools()` patches in
# the real enum at runtime from `~/.config/myagent-msmail/accounts.json`.
# Conditionally included in _get_tools() only when self.outlook_enabled.get() is
# True AND _HAS_OUTLOOK is True. Gmail "labels" map to Outlook "categories";
# trash maps to the Deleted Items folder.
OUTLOOK_TOOLS = [
    {
        "name": "outlook_search",
        "description": (
            "Search Outlook messages. With a query, uses Microsoft Graph "
            "$search (KQL-style free text, e.g. 'from:alice@example.com', "
            "'subject:invoice', 'hasAttachments:true', or just keywords) and "
            "returns matches by relevance. With no query, returns the most "
            "recent messages (newest first). Each result has id, conversationId, "
            "subject, from, to, date, snippet, hasAttachments, isRead. Use "
            "outlook_read on a specific id to get the full body."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string", "description": "Which Outlook account to search"},
                "q": {"type": "string", "description": "Graph $search query (optional; omit for most-recent)"},
                "max_results": {"type": "integer", "description": "Maximum results (default 25, max 250)"},
            },
            "required": ["account"],
        },
    },
    {
        "name": "outlook_read",
        "description": (
            "Fetch the full content of a single message by ID, including "
            "headers, body, snippet, categories, isRead, AND an attachments "
            "array (metadata only — always included). The format parameter "
            "controls the body representation: 'text' (default — plain text, "
            "or a structural HTML-to-text conversion if the message is HTML), "
            "'html' (raw HTML only — empty if message is text), or 'both' "
            "(body AND body_html as separate fields). Bodies truncate at "
            "50,000 chars with body_truncated / body_html_truncated flags. "
            "Each attachment entry has filename, mime_type, size, "
            "attachment_id, inline — use attachment_id with "
            "outlook_get_attachment to download the bytes."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string", "description": "Which Outlook account"},
                "message_id": {"type": "string", "description": "Message ID (from outlook_search results)"},
                "format": {
                    "type": "string", "enum": ["text", "html", "both"],
                    "description": "Body representation to return (default 'text')",
                },
            },
            "required": ["account", "message_id"],
        },
    },
    {
        "name": "outlook_get_attachment",
        "description": (
            "Download a single file attachment from an Outlook message and save "
            "it to a local file path. First call outlook_read to get the "
            "attachments[] array, then pass an entry's attachment_id with "
            "message_id. Non-destructive. Refuses to overwrite an existing file "
            "unless overwrite=true. Only file attachments are supported (item "
            "and reference attachments error out)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "message_id": {"type": "string", "description": "Message ID containing the attachment"},
                "attachment_id": {"type": "string", "description": "Attachment ID from outlook_read's attachments[] field"},
                "save_to": {"type": "string", "description": "Local file path to save to (absolute recommended; parent dirs auto-created)"},
                "overwrite": {"type": "boolean", "description": "If true, overwrite an existing file at save_to (default false)"},
            },
            "required": ["account", "message_id", "attachment_id", "save_to"],
        },
    },
    {
        "name": "outlook_send",
        "description": (
            "Send a new email. ALWAYS prompts the user with a modal confirmation "
            "showing recipient/subject/body preview before sending. The user can "
            "deny — if so the tool returns 'user denied'. Supports optional file "
            "attachments (combined raw size up to ~3 MB; Graph's single-request "
            "limit is ~4 MB after base64). Unlike Gmail, Outlook has a single "
            "body — if body_html is given it is sent as the HTML body and the "
            "plain-text body is ignored."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string", "description": "Which Outlook account to send from"},
                "to": {"type": "string", "description": "Recipient email address(es), comma or semicolon separated"},
                "subject": {"type": "string", "description": "Subject line"},
                "body": {"type": "string", "description": "Plain-text email body (used when body_html is not provided)"},
                "body_html": {"type": "string", "description": "Optional HTML body. When provided, it is sent as the message body instead of the plain text."},
                "cc": {"type": "string", "description": "Optional CC recipients (comma/semicolon separated)"},
                "bcc": {"type": "string", "description": "Optional BCC recipients"},
                "attachments": {
                    "type": "array", "items": {"type": "string"},
                    "description": "Optional list of absolute file paths to attach. MIME type auto-detected.",
                },
            },
            "required": ["account", "to", "subject", "body"],
        },
    },
    {
        "name": "outlook_reply",
        "description": (
            "Reply to an existing message with PROPER OUTLOOK THREADING. Use "
            "this (not outlook_send) when replying to a message you've fetched "
            "via outlook_search/outlook_read — it uses Graph createReply so the "
            "reply nests in the same conversation. Defaults the To: to the "
            "original sender; pass an explicit 'to' to override. Sends only the "
            "new body (no quoted original), mirroring gmail_reply. Requires "
            "confirmation; supports attachments. On denial the draft is deleted."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string", "description": "Which Outlook account to reply from"},
                "message_id": {"type": "string", "description": "ID of the message being replied to"},
                "body": {"type": "string", "description": "Plain-text reply body (used when body_html is not provided)"},
                "body_html": {"type": "string", "description": "Optional HTML reply body (sent instead of plain text when provided)"},
                "to": {"type": "string", "description": "Optional override of reply target (default: original sender)"},
                "cc": {"type": "string", "description": "Optional CC"},
                "bcc": {"type": "string", "description": "Optional BCC"},
                "attachments": {
                    "type": "array", "items": {"type": "string"},
                    "description": "Optional file paths to attach",
                },
            },
            "required": ["account", "message_id", "body"],
        },
    },
    {
        "name": "outlook_create_draft",
        "description": (
            "Create a draft (does NOT send). No confirmation dialog — drafts are "
            "non-destructive. Useful for letting the user inspect a proposed "
            "email in Outlook before authorising send_draft. Supports "
            "attachments (same ~3 MB combined limit as outlook_send)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "to": {"type": "string", "description": "Recipient email address(es)"},
                "subject": {"type": "string", "description": "Subject line"},
                "body": {"type": "string", "description": "Plain-text body (used when body_html is not provided)"},
                "body_html": {"type": "string", "description": "Optional HTML body (sent instead of plain text when provided)"},
                "cc": {"type": "string", "description": "Optional CC"},
                "bcc": {"type": "string", "description": "Optional BCC"},
                "attachments": {
                    "type": "array", "items": {"type": "string"},
                    "description": "Optional file paths to attach",
                },
            },
            "required": ["account", "to", "subject", "body"],
        },
    },
    {
        "name": "outlook_list_drafts",
        "description": "List recent drafts in an account with draft_id, to, subject, snippet.",
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "max_results": {"type": "integer", "description": "Maximum drafts (default 25, max 100)"},
            },
            "required": ["account"],
        },
    },
    {
        "name": "outlook_send_draft",
        "description": (
            "Send an existing draft by its message ID (what outlook_create_draft "
            "and outlook_list_drafts return as draft_id). Prompts the user with a "
            "modal confirmation showing recipient and subject before sending."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "draft_id": {"type": "string", "description": "Draft message ID from outlook_list_drafts / outlook_create_draft"},
            },
            "required": ["account", "draft_id"],
        },
    },
    {
        "name": "outlook_trash",
        "description": (
            "Move one or more messages to Deleted Items (soft delete; "
            "recoverable from Outlook's UI). Prompts the user with a modal "
            "confirmation showing the count and IDs. Pass message_ids as a list. "
            "Each move yields a new message id in Deleted Items, returned in "
            "moved_ids (pass those to outlook_untrash to restore)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "message_ids": {
                    "type": "array", "items": {"type": "string"},
                    "description": "Message IDs to move to Deleted Items",
                },
            },
            "required": ["account", "message_ids"],
        },
    },
    {
        "name": "outlook_untrash",
        "description": (
            "Restore one or more messages from Deleted Items back to the Inbox. "
            "Pass the IDs as they exist in Deleted Items (e.g. moved_ids from "
            "outlook_trash)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "message_ids": {
                    "type": "array", "items": {"type": "string"},
                    "description": "Message IDs (in Deleted Items) to restore to the Inbox",
                },
            },
            "required": ["account", "message_ids"],
        },
    },
    {
        "name": "outlook_list_labels",
        "description": (
            "List Outlook categories (the closest analogue to Gmail labels). "
            "Returns id, name (displayName), and color preset for each. Use the "
            "NAME with outlook_modify_labels to tag messages."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"account": {"type": "string"}},
            "required": ["account"],
        },
    },
    {
        "name": "outlook_create_label",
        "description": (
            "Create a new Outlook category (≈ a Gmail label). Non-destructive — "
            "no confirmation. color is a preset string preset0..preset24 (or "
            "'none'), default preset0. Errors if a category with this name "
            "already exists."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "name": {"type": "string", "description": "Category display name"},
                "color": {
                    "type": "string",
                    "description": "Color preset: preset0..preset24, or 'none' (default preset0)",
                },
            },
            "required": ["account", "name"],
        },
    },
    {
        "name": "outlook_delete_label",
        "description": (
            "Delete an Outlook category by ID. DESTRUCTIVE — requires "
            "confirmation. Removes the category from the master list; messages "
            "already carrying the NAME keep it until cleared via "
            "outlook_modify_labels. Get label_id from outlook_list_labels."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "label_id": {"type": "string", "description": "Category ID from outlook_list_labels"},
            },
            "required": ["account", "label_id"],
        },
    },
    {
        "name": "outlook_modify_labels",
        "description": (
            "Add and/or remove categories on one or more messages. IMPORTANT: "
            "Outlook stores categories on a message by display NAME (not id), so "
            "add_labels / remove_labels are category NAMES (the 'name' field from "
            "outlook_list_labels), NOT ids. Reads each message's current "
            "categories and applies the diff."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "message_ids": {"type": "array", "items": {"type": "string"}},
                "add_labels": {"type": "array", "items": {"type": "string"}, "description": "Category NAMES to add"},
                "remove_labels": {"type": "array", "items": {"type": "string"}, "description": "Category NAMES to remove"},
            },
            "required": ["account", "message_ids"],
        },
    },
    {
        "name": "outlook_mark_read",
        "description": "Mark one or more messages as read (read=true) or unread (read=false).",
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "message_ids": {"type": "array", "items": {"type": "string"}},
                "read": {"type": "boolean", "description": "true to mark read, false to mark unread"},
            },
            "required": ["account", "message_ids"],
        },
    },
    {
        "name": "outlook_list_threads",
        "description": (
            "List conversations (Outlook's thread equivalent) matching a query. "
            "Messages are grouped by conversationId; the newest message in each "
            "conversation represents it. Returns conversation_id, subject, date, "
            "from, snippet. Omit q for the most recent conversations."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "q": {"type": "string", "description": "Graph $search query (optional)"},
                "max_results": {"type": "integer", "description": "Maximum threads (default 25, max 250)"},
            },
            "required": ["account"],
        },
    },
]

# Config paths for the Outlook integration. See myagent/outlook_mixin.py for the
# MSAL OAuth flow and Azure app-registration prerequisites.
OUTLOOK_CONFIG_DIR = os.path.expanduser("~/.config/myagent-msmail")
OUTLOOK_ACCOUNTS_FILE = os.path.join(OUTLOOK_CONFIG_DIR, "accounts.json")

# Outlook tools whose destructive nature warrants a modal confirmation by
# default. Exposed as checkboxes in the PS/Shell Safety dialog (per-instruction
# bypass), sharing the same `_disabled_confirm_patterns` set as Gmail/shell.
OUTLOOK_CONFIRM_TOOLS = [
    "outlook_send", "outlook_reply", "outlook_send_draft",
    "outlook_trash", "outlook_delete_label",
]

# ── Proton Mail native tools (via Proton Bridge) ─────────────────────────────
# Native MyAgent tools that wrap IMAP/SMTP against a locally-running Proton
# Bridge instance (see myagent/protonmail_mixin.py for the architecture).
# The `account` parameter on every tool is patched in at runtime by
# _get_tools() from ~/.config/myagent-protonmail/accounts.json so the model
# only ever sees actually-configured accounts. Conditionally included in
# _get_tools() only when self.proton_enabled.get() is True AND _HAS_PROTONMAIL
# is True. IMAP UIDs are per-folder, so every per-message tool takes a
# (folder, uid) pair — see the protonmail_mixin docstring for the rationale.
PROTON_TOOLS = [
    {
        "name": "proton_search",
        "description": (
            "Search Proton Mail messages within a folder using IMAP SEARCH "
            "syntax. Examples: 'UNSEEN', 'FROM \"alice@proton.me\"', "
            "'SUBJECT \"invoice\" SINCE 1-Jan-2026', 'BODY \"keyword\" LARGER 100000'. "
            "Combine predicates with spaces (implicit AND). Defaults to folder "
            "'INBOX'; pass folder='All Mail' to search across all folders. Returns "
            "uid, folder, subject, from, to, date, message_id_header for each "
            "match. Use proton_read with the (folder, uid) pair to get the full body. "
            "\n\nSERVER-SPECIFIC SEARCH NOTES — important to avoid wasted retries:"
            "\n- ALWAYS WRAP YOUR TOKEN IN AN IMAP SEARCH KEY like SUBJECT, BODY, "
            "TEXT, FROM, or TO. Dovecot/cPanel servers (e.g. WebCentral) REJECT "
            "bare tokens (q=\"foo\") with 'Unknown argument FOO' because the "
            "unprefixed token is interpreted as an unknown IMAP keyword. Proton "
            "Bridge accepts bare tokens as a loose full-text search, but the "
            "explicit-key form works on BOTH servers and is the safe default. "
            "Examples that work everywhere: 'SUBJECT \"invoice\"', "
            "'BODY \"WC_XACCT_a3f7c19d\"', 'TEXT \"alice\"', "
            "'FROM \"x@example.com\"'."
            "\n- Results are sorted NEWEST-FIRST and TRUNCATED to max_results. If "
            "you're hunting a specific older UID under a broad predicate like "
            "'SEEN' or 'FROM \"x\"', bump max_results to 100+ or add a SUBJECT "
            "substring to narrow."
            "\n- SUBJECT searches are reliable for SINGLE-WORD substrings (e.g. "
            "SUBJECT \"invoice\") but FRAGILE on Bridge for multi-word substrings "
            "against subjects containing non-ASCII characters (curly quotes, "
            "em-dashes, accented letters). For best results: use one word, or AND "
            "multiple SUBJECT predicates ('SUBJECT \"foo\" SUBJECT \"bar\"' rather "
            "than 'SUBJECT \"foo bar\"')."
            "\n- The tool transparently switches to CHARSET UTF-8 encoding when "
            "the query string contains non-ASCII characters, so you can pass them, "
            "but Bridge's index may still not match them against subject text — "
            "ASCII substrings are the safer bet."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string", "description": "Which Proton account to search"},
                "q": {"type": "string", "description": "IMAP SEARCH query (default 'ALL')"},
                "folder": {"type": "string", "description": "Folder to search (default 'INBOX'; try 'All Mail' for everywhere)"},
                "max_results": {"type": "integer", "description": "Maximum results (default 25, max 500)"},
            },
            "required": ["account", "q"],
        },
    },
    {
        "name": "proton_read",
        "description": (
            "Fetch the full content of a single Proton message by (folder, uid), "
            "including headers, body, snippet, and an attachments array. Use the "
            "format parameter to control body representation: 'text' (default, "
            "plain-text body if present, otherwise a structural HTML-to-text "
            "conversion that drops <script>/<style> CONTENT, adds newlines at "
            "block-level tags like <p>/<br>/<div>/<h1-6>/<li>/<tr>, and decodes "
            "HTML entities like &amp;/&nbsp; — much cleaner than naive tag "
            "stripping on marketing emails), 'html' (raw HTML only — empty if "
            "message is text-only), or 'both' (returns body AND body_html as "
            "separate fields). Bodies are truncated at 50,000 chars with "
            "body_truncated / body_html_truncated flags. Always returns a "
            "'snippet' field — the first 200 chars of the cleaned text body with "
            "whitespace collapsed — for quick previews without rendering full body. "
            "Each attachment entry has filename, mime_type, size, attachment_id "
            "('part:N'), part_index, inline — pass attachment_id to "
            "proton_get_attachment to download bytes."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string", "description": "Which Proton account"},
                "folder": {"type": "string", "description": "Folder containing the message (default 'INBOX')"},
                "uid": {"type": "string", "description": "IMAP UID (from proton_search results)"},
                "format": {
                    "type": "string", "enum": ["text", "html", "both"],
                    "description": "Body representation to return (default 'text')",
                },
            },
            "required": ["account", "uid"],
        },
    },
    {
        "name": "proton_get_attachment",
        "description": (
            "Download a single attachment from a Proton message to a local file "
            "path. First call proton_read on the message to get the attachments[] "
            "array; pick the entry you want and pass its attachment_id (format "
            "'part:N') along with folder + uid. Non-destructive — creates a "
            "local file, doesn't modify the mailbox. Refuses to overwrite an "
            "existing file unless overwrite=true."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "folder": {"type": "string", "description": "Folder containing the message"},
                "uid": {"type": "string"},
                "attachment_id": {"type": "string", "description": "From proton_read's attachments[]"},
                "save_to": {"type": "string", "description": "Local file path (absolute path recommended)"},
                "overwrite": {"type": "boolean", "description": "If true, overwrite existing file (default false)"},
            },
            "required": ["account", "uid", "attachment_id", "save_to"],
        },
    },
    {
        "name": "proton_send",
        "description": (
            "Send a new Proton Mail email via SMTP through Bridge. ALWAYS prompts "
            "the user with a modal confirmation dialog showing recipient/subject "
            "before sending. The user can deny — if so the tool returns 'user "
            "denied'. After sending, the message is in the 'Sent' folder (Proton "
            "Bridge saves it itself; other IMAP servers get it APPENDed). Recipients "
            "the SMTP server refused are listed as refused_recipients. Supports "
            "optional file attachments (combined raw size up to ~20 MB)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string", "description": "Which Proton account to send from"},
                "to": {"type": "string", "description": "Recipient email address (comma-separated for multiple)"},
                "subject": {"type": "string", "description": "Subject line"},
                "body": {"type": "string", "description": "Plain-text email body (always required, used as HTML fallback)"},
                "body_html": {"type": "string", "description": "Optional HTML body — sends as multipart/alternative"},
                "cc": {"type": "string", "description": "Optional CC recipients (comma-separated)"},
                "bcc": {"type": "string", "description": "Optional BCC recipients (comma-separated)"},
                "attachments": {
                    "type": "array", "items": {"type": "string"},
                    "description": "Optional list of absolute file paths to attach",
                },
            },
            "required": ["account", "to", "subject", "body"],
        },
    },
    {
        "name": "proton_reply",
        "description": (
            "Reply to an existing Proton message with proper threading headers "
            "(In-Reply-To and References derived from the original). Defaults "
            "the To: to the original sender; pass an explicit 'to' to override. "
            "Prepends 'Re: ' to the subject only if not already present. "
            "Requires confirmation; supports attachments."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "folder": {"type": "string", "description": "Folder of the message being replied to (default 'INBOX')"},
                "uid": {"type": "string", "description": "UID of the message being replied to"},
                "body": {"type": "string", "description": "Plain-text reply body"},
                "body_html": {"type": "string", "description": "Optional HTML reply body"},
                "to": {"type": "string", "description": "Optional override of reply target (default: original sender)"},
                "cc": {"type": "string"},
                "bcc": {"type": "string"},
                "attachments": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["account", "uid", "body"],
        },
    },
    {
        "name": "proton_create_draft",
        "description": (
            "Create a Proton draft (APPEND to the Drafts folder). Does NOT send. "
            "No confirmation dialog — drafts are non-destructive. Useful for "
            "letting the user inspect a proposed email in Proton's UI before "
            "authorising proton_send_draft. Supports attachments."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "to": {"type": "string"},
                "subject": {"type": "string"},
                "body": {"type": "string"},
                "body_html": {"type": "string"},
                "cc": {"type": "string"},
                "bcc": {"type": "string"},
                "attachments": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["account", "to", "subject", "body"],
        },
    },
    {
        "name": "proton_list_drafts",
        "description": "List recent drafts in an account with uid, subject, to, snippet (alias for proton_search with folder='Drafts').",
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "max_results": {"type": "integer", "description": "Maximum drafts (default 25, max 500)"},
            },
            "required": ["account"],
        },
    },
    {
        "name": "proton_send_draft",
        "description": (
            "Send an existing draft by UID. Pulls the draft from the Drafts "
            "folder, SMTP-sends it, files it in Sent (Proton Bridge does so "
            "itself; other servers get it APPENDed), then deletes from Drafts. "
            "Prompts the user with a modal confirmation showing recipient + "
            "subject before sending."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "uid": {"type": "string", "description": "UID of the draft in the Drafts folder"},
            },
            "required": ["account", "uid"],
        },
    },
    {
        "name": "proton_trash",
        "description": (
            "Move one or more messages to Trash (IMAP MOVE; soft delete — "
            "recoverable from Proton's UI until Trash is emptied). Prompts the "
            "user with a modal confirmation showing the count and folder before "
            "trashing. Operates within a single source folder per call — to "
            "trash messages from multiple folders, call once per folder."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "folder": {"type": "string", "description": "Source folder of the messages (default 'INBOX')"},
                "uids": {
                    "type": "array", "items": {"type": "string"},
                    "description": "UIDs (within folder) to trash",
                },
            },
            "required": ["account", "uids"],
        },
    },
    {
        "name": "proton_untrash",
        "description": (
            "Restore messages from Trash to a target folder (default 'INBOX'). "
            "IMAP MOVE from Trash → to_folder."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "uids": {
                    "type": "array", "items": {"type": "string"},
                    "description": "UIDs in Trash to restore",
                },
                "to_folder": {"type": "string", "description": "Destination folder (default 'INBOX')"},
            },
            "required": ["account", "uids"],
        },
    },
    {
        "name": "proton_list_labels",
        "description": (
            "List all IMAP folders Bridge exposes for this account. Returns "
            "names and flags. Proton system folders include INBOX, Sent, Drafts, "
            "Trash, Archive, Spam, All Mail, Starred. User-created folders appear "
            "as 'Folders/<name>' and user-created labels as 'Labels/<name>'."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"account": {"type": "string"}},
            "required": ["account"],
        },
    },
    {
        "name": "proton_create_label",
        "description": (
            "Create a new IMAP folder. Defaults to creating under 'Labels/' "
            "(Proton labels); pass parent='Folders' to create a Proton folder "
            "instead, or parent='' for a top-level name."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "name": {"type": "string", "description": "Label/folder name (without the parent prefix)"},
                "parent": {
                    "type": "string", "enum": ["Labels", "Folders", ""],
                    "description": "Parent folder ('Labels' default; 'Folders' for a Proton folder; '' for top-level)",
                },
            },
            "required": ["account", "name"],
        },
    },
    {
        "name": "proton_delete_label",
        "description": (
            "Delete a Proton folder/label by full IMAP path (e.g. 'Labels/Work'). "
            "DESTRUCTIVE — removes the folder AND any messages stored only in it. "
            "Requires user confirmation via the standard dialog. System folders "
            "(INBOX, Sent, Trash, etc.) cannot be deleted; Bridge will reject."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "name": {"type": "string", "description": "Full folder path (from proton_list_labels)"},
            },
            "required": ["account", "name"],
        },
    },
    {
        "name": "proton_modify_labels",
        "description": (
            "Apply or move messages between Proton folders/labels. Bridge has "
            "ASYMMETRIC semantics depending on the destination — important to "
            "understand:\n"
            "\n"
            "• If 'add_to' starts with 'Labels/' (e.g. 'Labels/Work'): the "
            "operation is ADDITIVE. The label is added to the message but the "
            "message REMAINS in the source folder. Proton labels are tags, not "
            "containers — a message can have many labels and still live in INBOX. "
            "To remove a label, call this tool with 'folder' = the label "
            "(Labels/X) and 'add_to' = INBOX (or any folder); Bridge translates "
            "that as 'remove the X label'.\n"
            "\n"
            "• If 'add_to' is a system folder (INBOX, Sent, Drafts, Trash, "
            "Archive, Spam, All Mail) or 'Folders/<name>': the operation is a "
            "TRUE MOVE. The message is removed from the source folder and "
            "appears only in the destination. Proton folders are mutually "
            "exclusive — a message lives in exactly one folder at a time.\n"
            "\n"
            "After any move/label operation, the message gets a NEW per-folder "
            "UID in the destination — IMAP UIDs aren't preserved across moves. "
            "Use proton_search with a SUBJECT substring to find the new UID. "
            "To verify a label was added but the message stayed in INBOX, "
            "search INBOX after the call — the message should still be there.\n"
            "\n"
            "LABEL-REMOVAL AUTO-RETRY: When the source folder starts with "
            "'Labels/' (i.e. you're removing a label), Bridge sometimes leaves "
            "a transient new UID in the source after the initial MOVE due to "
            "eventual-consistency between its local cache and Proton's server. "
            "The tool transparently detects this and retries up to 2 times, "
            "MOVEing any unexpected new UIDs that appear after the primary "
            "operation. The response includes 'label_removal_retries': N so "
            "you can see whether retries fired (N=0 means clean first try; "
            "N>0 means Bridge's quirk triggered and was handled). You should "
            "NOT need to manually retry — that's done for you. If a single "
            "verifying search after the call still shows the message in "
            "Labels/X, treat it as a true failure (>2 retries needed is rare "
            "and likely indicates a Bridge state issue)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "folder": {"type": "string", "description": "Source folder (default 'INBOX')"},
                "uids": {"type": "array", "items": {"type": "string"}},
                "add_to": {"type": "string", "description": "Destination folder (full path)"},
            },
            "required": ["account", "uids", "add_to"],
        },
    },
    {
        "name": "proton_mark_read",
        "description": "Mark one or more messages as read (read=true sets \\Seen) or unread (read=false removes \\Seen).",
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "folder": {"type": "string", "description": "Folder containing the messages (default 'INBOX')"},
                "uids": {"type": "array", "items": {"type": "string"}},
                "read": {"type": "boolean", "description": "true → mark read; false → mark unread (default true)"},
            },
            "required": ["account", "uids"],
        },
    },
    {
        "name": "proton_list_threads",
        "description": (
            "List conversation threads matching an IMAP SEARCH query within a "
            "folder. Uses Bridge's IMAP THREAD REFERENCES if available, else "
            "falls back to singleton threads (one per matching message). "
            "Returns thread groups with the root subject, sender, and the UIDs "
            "in the thread (root first)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "q": {"type": "string", "description": "IMAP SEARCH query (default 'ALL')"},
                "folder": {"type": "string", "description": "Folder to search (default 'INBOX')"},
                "max_results": {"type": "integer", "description": "Maximum threads (default 25, max 200)"},
            },
            "required": ["account", "q"],
        },
    },
]

# Config paths for the Proton Mail integration. See myagent/protonmail_mixin.py.
PROTON_CONFIG_DIR = os.path.expanduser("~/.config/myagent-protonmail")
PROTON_ACCOUNTS_FILE = os.path.join(PROTON_CONFIG_DIR, "accounts.json")

# Proton tools whose destructive nature warrants a modal confirmation dialog
# by default. Same Safety-dialog bypass semantics as GMAIL_CONFIRM_TOOLS.
PROTON_CONFIRM_TOOLS = [
    "proton_send", "proton_reply", "proton_send_draft",
    "proton_trash", "proton_delete_label",
]

class DatedPrice:
    """A pricing-table entry whose rate changes on a known calendar date —
    a launch promo that reverts to the sticker price. ``promo`` applies
    through ``until`` (a datetime.date, INCLUSIVE — the vendors phrase it
    "through December 31"), ``then`` from the next day. Resolved at lookup
    time, not import time, so a MyAgent left running across the boundary
    prices each call at the rate that call is actually billed at. Both
    tuples must have the same shape as the table's plain entries."""
    __slots__ = ("until", "promo", "then")

    def __init__(self, until, promo, then):
        self.until = until
        self.promo = promo
        self.then = then

    def resolve(self, today=None):
        today = today or datetime.date.today()
        return self.promo if today <= self.until else self.then

    def __repr__(self):
        return (f"DatedPrice(until={self.until!r}, promo={self.promo!r}, "
                f"then={self.then!r})")


def resolve_price(entry, today=None):
    """The concrete per-MTok tuple for a pricing-table entry: a DatedPrice
    picks promo-or-sticker by date, a plain tuple passes through. Every
    consumer of the tables must go through this (or a DatedPrice would leak
    into the arithmetic) — streaming_mixin._get_pricing does; ANTHROPIC_PRICING,
    which SelfBot unpacks directly, deliberately holds no DatedPrice."""
    if isinstance(entry, DatedPrice):
        return entry.resolve(today)
    return entry


# ── Anthropic API pricing (USD per million tokens) ────────────────────────────
# Each entry: (input_price, output_price, cache_write_price, cache_read_price)
# Prefixes are matched longest-first against model names. Re-verified against
# platform.claude.com/docs/en/about-claude/pricing on 2026-08-25 and again on
# 2026-12-04 (every row matches; the Opus 4.5 row left that day, on its
# deprecation), and on 2026-12-22 (every row matches; the Opus 5.6 and Sonnet
# 5.6 rows added), and on 2026-12-27 by script (the model table, the fast table
# and the web-search fee: every row matches, each id prices by a row of its own;
# the deprecations page lists every picker id Active and only Opus 4.5
# Deprecated). Entries here must stay plain 4-tuples: SelfBot imports this table
# and unpacks it directly, without the DatedPrice resolver GEMINI_PRICING uses.
ANTHROPIC_PRICING = {
    # (input, output, 5min_cache_write, cache_read) per million tokens
    # Retired generations (Claude 2.x/3.x/3.5, Opus 4.0/4.1, Sonnet 4.0) were
    # dropped in the 2026-07 audit — the API rejects their ids, so they can
    # never bill (Opus 4.1 retired 2026-08-05 and has left models.list()).
    # Claude 5 family (Mythos-class tier above Opus). Fable 5.1 (2026-08-28)
    # keeps Fable 5's per-token rates but reads its prompt cache at $0.25/MTok
    # (0.025x input — every other row is 0.1x), so it needs its OWN row: the
    # longest-prefix match would otherwise bill 5.1's cache reads at Fable 5's
    # $1.00, 4x too high. Mythos 5.1's cache-read rate was open at launch and
    # fell through to the mythos-5 row (the conservative $1.00) until the
    # pricing page confirmed 0.025x for it too (read 2026-09-23).
    # Fable 5.2 / Mythos 5.2 (live 2026-11-09; pricing page read 2026-11-10):
    # the successor at a LOWER price — $8 / $40, 5-minute writes 1.25x
    # ($10.00), cache reads 0.025x like 5.1 ($0.20) — so each needs its own
    # row: the longest-prefix match would otherwise bill them from the
    # "claude-fable-5" row, 25% over on every token and 5x on cache reads.
    "claude-fable-5-2":    (8.00, 40.00, 10.00, 0.20),
    "claude-mythos-5-2":   (8.00, 40.00, 10.00, 0.20),
    "claude-fable-5-1":    (10.00, 50.00, 12.50, 0.25),
    "claude-mythos-5-1":   (10.00, 50.00, 12.50, 0.25),
    "claude-fable-5":      (10.00, 50.00, 12.50, 1.00),
    "claude-mythos-5":     (10.00, 50.00, 12.50, 1.00),
    # Opus 5 — drop-in successor to Opus 4.8 at the same rates
    "claude-opus-5":       (5.00, 25.00, 6.25, 0.50),
    # Opus 5.5 (live 2026-09-21; pricing page read 2026-09-23): the next Opus
    # at a LOWER price — and cache reads at 0.05x input ($0.20/MTok), not the
    # standard 0.1x — so it needs its own row: for its first two days it
    # longest-prefix-matched the claude-opus-5 row, 25% over on every token
    # and 2.5x over on cache reads. 5-minute writes 1.25x ($5.00).
    "claude-opus-5-5":     (4.00, 20.00, 5.00, 0.20),
    # Opus 5.6 (live 2026-12-21; pricing page read 2026-12-22): Opus 5.5's
    # card to the cent — $4 / $20, 5-minute writes $5.00, cache reads 0.05x
    # ($0.20; the page's footnote 2 names Opus 5.6, Opus 5.5, Sonnet 5.6 and
    # Sonnet 5.5) — and no second card by prompt length. Its own row all the
    # same: "claude-opus-5-5" is not a prefix of the id, so for its first day
    # it longest-prefix-matched the claude-opus-5 row above, exactly as 5.5
    # had — 25% over on every token, 2.5x on cache reads — and no warning
    # says so, because a row DID match.
    "claude-opus-5-6":     (4.00, 20.00, 5.00, 0.20),
    # Claude 4.5+ family (new lower pricing)
    "claude-opus-4-8":     (5.00, 25.00, 6.25, 0.50),
    "claude-opus-4-7":     (5.00, 25.00, 6.25, 0.50),
    "claude-opus-4-6":     (5.00, 25.00, 6.25, 0.50),
    # Opus 4.5 (claude-opus-4-5-20251101, $5 / $25, cache $6.25 / $0.50) left
    # the table 2026-12-04: deprecated 2026-11-23, retires 2027-01-22 →
    # claude-opus-5-5 (the retirement policy — unpriced and picker-hidden from
    # the announcement; its manual-budget thinking and 64K output-cap wiring
    # stay for a pinned instruction). No bare "claude-opus-4" row exists, so
    # the id is unpriced, not priced by a neighbour.
    # Sonnet 5 launched at a $3/$15 sticker with INTRO pricing $2/$10 through
    # 2026-08-31 — but the pricing page (checked 2026-08-25) now states the
    # $2/$10 rate "is now the standard price" and that the September 1
    # increase "will not occur", so this entry is permanent: do NOT flip it.
    "claude-sonnet-5":     (2.00, 10.00, 2.50, 0.20),
    # Sonnet 5.5 (live 2026-09-28; row added 2026-10-14, the SelfBot model
    # audit — pricing page read that day): Sonnet 5's $2 / $10 and $2.50
    # writes, but cache reads at 0.05x input ($0.10/MTok, the Opus 5.5
    # discount — footnote 2 of the pricing page names both). Its own row:
    # for sixteen days it longest-prefix-matched the claude-sonnet-5 row,
    # 2x over on every cache read.
    "claude-sonnet-5-5":   (2.00, 10.00, 2.50, 0.10),
    # Sonnet 5.6 (live 2026-12-21; pricing page read 2026-12-22): Sonnet
    # 5.5's card to the cent — $2 / $10, writes $2.50, cache reads 0.05x
    # ($0.10). Its own row for the same reason as Opus 5.6's: it matched the
    # claude-sonnet-5 row, 2x over on every cache read — most of what a long
    # agentic run is billed for.
    "claude-sonnet-5-6":   (2.00, 10.00, 2.50, 0.10),
    "claude-sonnet-4-6":   (3.00, 15.00, 3.75, 0.30),
    # Sonnet 4.5 (claude-sonnet-4-5-20250929) left the table 2026-10-14:
    # deprecated 2026-09-30, retires 2026-11-30 → claude-sonnet-5-5 (the
    # retirement policy — unpriced and picker-hidden from the announcement;
    # its thinking / output-cap wiring stays for a pinned instruction).
    # Haiku 5.5 (live 2026-10-07, row added 2026-10-08 — pricing page and the
    # migration guide read that day): $0.10 / $0.50 for a prompt of 100K
    # tokens or fewer — cache reads 0.1x ($0.01), 5-minute writes 1.25x
    # ($0.125). A prompt OVER 100K tokens is billed on its second rate card
    # ($0.50 / $2.50, cache $0.625 / $0.05): ANTHROPIC_LONG_CONTEXT_PRICING
    # below, which stream_worker selects per call by the prompt's size (the
    # whole request moves to that card). Its own row, not a "claude-haiku-5" family row:
    # the Anthropic policy is unknown id → unpriced, never mispriced.
    "claude-haiku-5-5":    (0.10, 0.50, 0.125, 0.01),
    # Haiku 4.5 (prefix also covers the dated claude-haiku-4-5-20251001 id)
    "claude-haiku-4":      (1.00, 5.00, 1.25, 0.10),
}

# Fast-mode pricing (see ANTHROPIC_FAST_MODE_BETA): the rates a call served at
# speed="fast" bills at — exactly 2x the model's standard row in every bucket.
# The pricing page (read 2026-09-24, 2026-11-10 and 2026-12-04) lists fast
# input/output ($16/$80 Fable 5.2 / Mythos 5.2; $8/$40 Opus 5.5; $10/$50
# Opus 5 — Opus 4.8's row left on 2026-12-04: its fast mode was removed on
# 2026-11-30 and speed="fast" is now a 400 there, probed live that day) and
# says the caching multipliers apply ON TOP of fast pricing, so the cache
# columns are the model's own multipliers of the FAST input rate: 5-minute
# writes 1.25x, reads 0.1x (0.05x on Opus 5.5, 0.025x on Fable / Mythos 5.2
# — each standard-row discount carries over). stream_worker prices a call by
# the usage.speed the API reports; a fast-served model MISSING here is
# unpriced (warned at run start), never billed from the standard table at
# half the real rate. Same plain 4-tuple shape as ANTHROPIC_PRICING (which
# must stay untouched — SelfBot unpacks it directly and never sends speed).
# Opus 5.6's row (2026-12-22) is the page's published fast price, $8 / $40,
# for a mode the Claude API does not serve it in yet (Google Cloud only —
# the gate keeps speed="fast" off its requests). It is here because the
# "missing = unpriced" rule does not hold for this id: without a row of its
# own it longest-prefix-matches claude-opus-5's, and a call that ever came
# back usage.speed="fast" would be priced at $10 / $50, 25% over.
ANTHROPIC_FAST_PRICING = {
    # (input, output, 5min_cache_write, cache_read) per million tokens
    "claude-fable-5-2":    (16.00, 80.00, 20.00, 0.40),
    "claude-mythos-5-2":   (16.00, 80.00, 20.00, 0.40),
    "claude-opus-5-6":     (8.00, 40.00, 10.00, 0.40),
    "claude-opus-5-5":     (8.00, 40.00, 10.00, 0.40),
    "claude-opus-5":       (10.00, 50.00, 12.50, 1.00),
}

# A SECOND rate card, chosen per request by prompt length (2026-10-08):
# model prefix → (threshold in prompt tokens, (input, output, 5min cache
# write, cache read) per million). The migration guide for Haiku 5.5 says
# "two rate cards, chosen by prompt length" — the WHOLE request bills on
# the card its prompt selects — and the announcement gives the numbers:
# $0.10 / $0.50 up to 100K tokens, $0.50 / $2.50 above, cache 1.25x / 0.1x
# of the card's input rate. stream_worker hands _get_pricing the call's
# prompt size — the uncached input plus BOTH cache buckets, which is what
# the API counted — and the lookup returns this card above the line (with
# a "long_context" key the one-shot ⚠ in stream_worker reads). An ordinary
# agentic run crosses 100K within a dozen calls, so leaving it out would
# have logged every long Haiku 5.5 run at a fifth of its cost. Longest
# prefix, like every table — and a card applies only by the SAME prefix
# as the base row (_get_pricing), so a tier without a card of its own
# never inherits its family's. The OpenAI >272K and Gemini 3.1 Pro >200K
# tiers followed on 2026-11-02 (below), read off the pricing pages that
# day; until then every long OpenAI run on a 1M-context tier was logged
# at the base rates past the line.
ANTHROPIC_LONG_CONTEXT_PRICING = {
    "claude-haiku-5-5":    (100_000, (0.50, 2.50, 0.625, 0.05)),
}
# OpenAI's long-context tier (developers.openai.com/api/docs/pricing, read
# 2026-11-02): above 272K input tokens — the WHOLE request, cached and
# uncached alike, which is the prompt size stream_worker hands over — the
# 5.4 / 5.5 / 5.6 / 6 tiers bill 2x input and cache (reads and writes) and
# 1.5x output; the -pro tiers 2x / 1.5x with no cached rate. Each card has
# the tuple shape of the model's OPENAI_PRICING row (a 4th element where
# writes are billed). gpt-5.4-mini and -nano, which the page gives no
# long-context rate, have no card and keep their row at any size.
OPENAI_LONG_CONTEXT_PRICING = {
    # 2026-12-04: the gpt-6.2 cards and the two older Healthcare
    # configurations' (3-tuples, like their base rows above), and
    # gpt-5.6-sol's at its list price (it was 8 / 30 / 0.80 / 10 during the
    # promotion). 2026-12-21: gpt-6.3-astra's, the same as gpt-6.2-astra's
    # (model page: "Standard input costs $16, cached input costs $0.80, and
    # output costs $60 ... Cache writes cost $20 for 30 minutes").
    "gpt-6.3-astra": (272_000, (16.00, 60.00, 0.80, 20.00)),
    "gpt-6.2-astra": (272_000, (16.00, 60.00, 0.80, 20.00)),
    "gpt-6.2-sol":   (272_000, (4.00, 15.00, 0.20, 5.00)),
    "gpt-6-astra-healthcare": (272_000, (20.00, 75.00, 2.00)),
    "gpt-6.1-sol-healthcare": (272_000, (4.00, 15.00, 0.20)),
    "gpt-6-astra":   (272_000, (20.00, 75.00, 2.00, 25.00)),
    "gpt-6.1-sol":   (272_000, (4.00, 15.00, 0.20, 5.00)),
    "gpt-6.1-terra": (272_000, (2.00, 7.50, 0.10, 2.50)),
    "gpt-6-sol":     (272_000, (4.00, 15.00, 0.40, 5.00)),
    "gpt-6-luna":    (272_000, (0.20, 0.75, 0.02, 0.25)),
    "gpt-5.6-sol":   (272_000, (10.00, 45.00, 1.00, 12.50)),
    "gpt-5.6-terra": (272_000, (4.00, 18.00, 0.40, 5.00)),
    "gpt-5.6-luna":  (272_000, (0.40, 1.80, 0.04, 0.50)),
    "gpt-5.5-pro":   (272_000, (60.00, 270.00, None)),
    "gpt-5.5":       (272_000, (10.00, 45.00, 1.00)),
    "gpt-5.4-pro":   (272_000, (60.00, 270.00, None)),
    "gpt-5.4":       (272_000, (5.00, 22.50, 0.50)),
}
# Gemini 3.1 Pro's long-context tier (ai.google.dev/gemini-api/docs/pricing,
# read 2026-11-02): a prompt over 200K tokens bills $4 / $18, cached $0.40
# — the -customtools variant by the same prefix, and the floating
# gemini-pro-latest alias (→ 3.1-pro-preview, verified live that day) by
# its own entry, its base row being its own too.
GEMINI_LONG_CONTEXT_PRICING = {
    "gemini-3.1-pro":     (200_000, (4.00, 18.00, 0.40)),
    "gemini-pro-latest":  (200_000, (4.00, 18.00, 0.40)),
}
# The one map _get_pricing reads: provider → its second-card table.
LONG_CONTEXT_PRICING = {"Anthropic": ANTHROPIC_LONG_CONTEXT_PRICING,
                        "OpenAI": OPENAI_LONG_CONTEXT_PRICING,
                        "Google": GEMINI_LONG_CONTEXT_PRICING}

# Anthropic's server-side web_search bills a flat fee per EXECUTED search
# ($10 per 1,000, pricing page read 2026-09-25) on top of the token costs;
# the count comes back in usage.server_tool_use.web_search_requests, which
# went unread until 2026-09-25 — every search-heavy Anthropic run's cost
# line and cost-log row was under by $0.01/search (a documented bias; xAI's
# $0.005/tool fee was already folded in via its authoritative cost).
# web_fetch has no per-use fee, and code execution is free while the
# 20260209 web tools are declared (see _anthropic_server_tools).
ANTHROPIC_WEB_SEARCH_FEE = 10.00 / 1000   # USD per executed search

# OpenAI API pricing (USD per million tokens)
# Each entry: (input_price, output_price)
# Reasoning/thinking tokens are billed at output rate.
# Prefix-matched longest-first, same as Anthropic.
OPENAI_PRICING = {
    # (input, output, cached_input) per million tokens. OpenAI caches
    # AUTOMATICALLY above ~1024 tokens — no client opt-in (unlike Anthropic,
    # see anthropic_mixin's cache_control block) — so the discount was always
    # being applied to the BILL; before 2026-07-31 it just wasn't reflected
    # here, which overstated every OpenAI line in APICostLog.txt. The cached
    # rate is 1/10 of input across the GPT-5 families and 1/4 on GPT-4.1;
    # `None` means the model has no cached tier at all (the -pro tiers).
    # Base rates re-verified against the live Standard-tier table 2026-07-31
    # (developers.openai.com/api/docs/pricing) — eight entries were WRONG:
    # gpt-5.2, gpt-5.2-pro, gpt-5.1, gpt-4.1-mini, gpt-4.1-nano and codex-mini
    # sat at exactly HALF the standard rate (Batch-tier numbers), gpt-5.6-terra
    # carried gpt-5.4's numbers, and gpt-5.6-luna was 5x too high. Re-verified
    # 2026-08-25 (pricing table + the per-model pages): gpt-5.6-sol had been
    # entered at gpt-5.5's $5/$30 — it is $4/$20 (cached $0.40). The 5.5/5.6
    # tiers bill 2x input / 1.5x output above 272K input tokens; the table
    # keeps the ≤272K tier (same convention as gemini-3.1-pro / grok >200K).
    # CACHE WRITES ARE BILLED FROM GPT-5.6 ON — 1.25x input, Anthropic-style,
    # carried as a 4th element (input, output, cached_input, cache_write):
    # terra $2.50 / sol $5.00 / luna $0.25 / gpt-6-astra $12.50 per the
    # pricing page re-read 2026-09-06 (the write premium arrived with GPT-5.6
    # GA on 2026-07-09, alongside a 1,024-token cache floor; the 5.5 / 5.4 /
    # 5.2 / 5.1 / 5.0 / 4.1 rows list NO write price and keep 3-tuples — a
    # written token there is ordinary full-rate input). Until this re-read
    # the 5.6 rows were 3-tuples, under-pricing every 5.6 cache write by 25%.
    # _get_pricing exposes the rate as "cache_write" only when present, and
    # _openai_usage_dict moves written tokens out of the input bucket only for
    # rows that carry it (_openai_bills_cache_writes). Verified live
    # 2026-09-06 on both terra and astra: cache_write_tokens and cached_tokens
    # are SUBSETS of input_tokens (2420 of 2423 written on a first call, read
    # back on the repeat). The >272K long-context tier (2x input/cache, 1.5x
    # output on 5.5/5.6/6) is not modelled — table keeps the ≤272K tier.
    # The 4th element is the 30-MINUTE write — the default, and the only one
    # MyAgent incurs: the pricing page (read 2026-11-17) lists a 12-hour
    # write too, at 2.5x input, and usage splits a write into
    # cache_write_tokens_details.ttl_30m_tokens / ttl_12h_tokens (12h was 0 on
    # every probed call — no retention parameter is sent). A 12-hour
    # retention would need a second write bucket in responses_usage_dict.
    # Re-verified 2026-12-27 by script — the pricing page's Standard table at
    # both context lengths and its Healthcare rows against this table and
    # OPENAI_LONG_CONTEXT_PRICING: every row and card matches; the
    # deprecations page (159 table rows) names no picker model as deprecated.
    # GPT-6 Astra (2026-09-03; $10/$50, cached $1.00, write $12.50). No bare
    # "gpt-6" family row, for the same reason as 5.6 below: an unknown future
    # gpt-6 tier is unpriced, not mispriced.
    "gpt-6-astra":         (10.00, 50.00, 1.00, 12.50),
    # GPT-6.2 Astra / Sol (released 2026-11-17; pricing page + both model
    # pages read 2026-12-04, the day the pricing audit found them in the
    # picker with no row — seventeen days unpriced and unlogged): astra
    # $8 / $40, cached $0.40, 30-minute write $10.00 — CHEAPER than
    # gpt-6-astra; sol $2 / $10, cached $0.10, write $2.50 — gpt-6.1-sol's
    # card. Both always-reasoning (OPENAI_ALWAYS_REASONING_PREFIXES). The
    # -healthcare configurations of the two bill their base model's card
    # ("promotional pricing ... at least through December 31, 2026") and
    # price by these prefixes.
    "gpt-6.2-astra":       (8.00, 40.00, 0.40, 10.00),
    "gpt-6.2-sol":         (2.00, 10.00, 0.10, 2.50),
    # GPT-6.3 Astra (released 2026-12-11; pricing page + model page read
    # 2026-12-21, after ten days in the picker with no row): gpt-6.2-astra's
    # card to the cent — $8 / $40, cached $0.40, 30-minute write $10.00.
    # Always-reasoning (OPENAI_ALWAYS_REASONING_PREFIXES). The three
    # Healthcare configurations released with it bill their base model's
    # card, write price included, so each prices by its base prefix and
    # needs no row: gpt-6.3-astra-healthcare by this one,
    # gpt-6.1-terra-healthcare and gpt-6-luna-healthcare by theirs below
    # (promotional "at least through December 31, 2026", like the others).
    "gpt-6.3-astra":       (8.00, 40.00, 0.40, 10.00),
    # The two OLDER Healthcare configurations (released 2026-11-24) list NO
    # cache-write price on the card — 3-tuples, so a written token there is
    # ordinary input and their base rows' 4th element does not apply: each
    # needs its own row, or the longest-prefix rule would price its writes
    # at the base model's 1.25x. Promotional through 2026-12-31 at least.
    "gpt-6-astra-healthcare":   (10.00, 50.00, 1.00),
    "gpt-6.1-sol-healthcare":   (2.00, 10.00, 0.10),
    # GPT-6 Sol / Luna (created 2026-09-14; pricing page + model pages read
    # 2026-09-23): the same 4-tuple shape — cache writes billed at 1.25x
    # input. Until these rows existed a gpt-6-sol run showed NO cost line
    # and was NOT written to the cost log (the unpriced-paid-model gate) —
    # the 2026-09-23 report from the Mac; _unpriced_model_warning now says
    # so at run start and run end, and the per-call token line still shows.
    "gpt-6-sol":           (2.00, 10.00, 0.20, 2.50),
    # GPT-6.1 Sol (created 2026-09-27; model page read 2026-09-30): the same
    # $2/$10 and $2.50 write as gpt-6-sol, but cached input HALVED to $0.10.
    # Without this row it matched nothing (gpt-6-sol is not its prefix), so
    # a run on it would have been unpriced and unlogged.
    "gpt-6.1-sol":         (2.00, 10.00, 0.10, 2.50),
    # GPT-6.1 Terra (gpt-6.1-terra, created 2026-10-13 by the listing's
    # timestamp, announced 2026-10-26; pricing page + model page read
    # 2026-11-02, after a westpac-login run on it showed "no pricing row"
    # and reached no log): $1/$5, cached $0.05, write $1.25 — half of
    # gpt-6.1-sol on every bucket. NOT always-reasoning (probed live the
    # same day: none accepted with 0 reasoning tokens, temperature only at
    # none, minimal 400 — the 5.6 rule), so it stays off
    # OPENAI_ALWAYS_REASONING_PREFIXES and keeps the None rung.
    "gpt-6.1-terra":       (1.00, 5.00, 0.05, 1.25),
    "gpt-6-luna":          (0.10, 0.50, 0.01, 0.125),
    # GPT-5.6 family — no bare "gpt-5.6" id exists (only the three tiers), so
    # there is deliberately no family fallback row: an unknown future 5.6 id
    # gets no cost line rather than a wrong one.
    # gpt-5.6-sol: $5 / $30, cached $0.50, write $6.25 since its promotion
    # ended. The $4 / $20 (cached $0.40, write $5.00) this row held from
    # 2026-08-25 was PROMOTIONAL — the changelog of 2026-08-21 says "at
    # least through November 21, 2026" — and the pricing page and the model
    # page both read $5 / $30 on 2026-12-04 (no end date was published, so
    # runs between 2026-11-22 and that day may be logged 20% low on input
    # and a third low on output). Its long-context card moved with it.
    "gpt-5.6-sol":         (5.00, 30.00, 0.50, 6.25),
    "gpt-5.6-terra":       (2.00, 12.00, 0.20, 2.50),
    "gpt-5.6-luna":        (0.20, 1.20, 0.02, 0.25),
    # GPT-5.5 family
    "gpt-5.5-pro":         (30.00, 180.00, None),
    "gpt-5.5":             (5.00, 30.00, 0.50),
    # GPT-5.4 family
    "gpt-5.4-pro":         (30.00, 180.00, None),
    "gpt-5.4-mini":        (0.75, 4.50, 0.075),
    "gpt-5.4":             (2.50, 15.00, 0.25),
    # GPT-5.2: the base tier and -pro (no announced retirement).
    "gpt-5.2-pro":         (21.00, 168.00, None),
    "gpt-5.2":             (1.75, 14.00, 0.175),
    # UNPRICED under the retirement policy — a retiring model leaves the
    # picker and this table at once, its param wiring stays, and a pinned
    # instruction running it gets no cost line plus the run-start ⚠.
    # The 2026-07 audit removed the bare gpt-5 / -mini / -nano tiers, the
    # -chat / -codex ids, the whole o-series and the already-retired
    # gpt-4o / gpt-4.5 / o1-mini; the 2026-11-02 audit (the deprecations
    # page) removed gpt-5.4-nano, the gpt-5.3 ids, gpt-5.2-chat-latest and
    # gpt-5.2-codex, the whole gpt-5.1 family (-codex-max / -codex-mini
    # included), gpt-5-pro (announced 2026-06-11, shutdown 2026-12-11 —
    # the July audit had it as unannounced), the whole gpt-4.1 family
    # (retires 2027-01-14; 4.1-nano shut down 2026-10-23) and
    # codex-mini-latest — see OPENAI_DEPRECATED_MODEL_PREFIXES for the
    # dates. No gpt-4.1 cached-input rule survives: it was the one family
    # discounting cached input by 1/4 rather than 1/10.
    # An explicit None is a retiring sub-tier whose FAMILY row survives:
    # without its own entry the longest-prefix rule would price it by the
    # family's — gpt-5.4-nano at gpt-5.4's $2.50 / $15, 12x over — so the
    # entry stays and says "unpriced" (_get_pricing returns None on it,
    # _unpriced_model_warning reads the entry, not the prefix).
    "gpt-5.4-nano":        None,
    "gpt-5.2-chat":        None,
    "gpt-5.2-codex":       None,
}

# Gemini API pricing (USD per million tokens)
# Each entry: (input_price, output_price, cached_input_price) — or a
# DatedPrice holding a promo tuple and the sticker tuple it reverts to.
# Note: Gemini has a free tier (under rate limits) — these are paid-tier prices.
# Gemini's IMPLICIT caching is automatic — no client opt-in — so the discount
# was always hitting the bill; before 2026-07-31 it just wasn't reflected here,
# which overstated every Google line in APICostLog.txt. Verified against the
# live table 2026-07-31 (ai.google.dev/gemini-api/docs/pricing): the cached
# rate is exactly 1/10 of input across the whole Gemini 3 family. Re-verified
# 2026-08-25: gemini-3.7-flash (new, stable) added, and Google is running a
# launch promo on BOTH 3.6 Flash and 3.7 Flash — $0.75/$3.75 (cached $0.075)
# "through December 31, 2026", $1.50/$7.50 ($0.15) "starting January 1,
# 2027" — modelled as a DatedPrice so the tracker flips itself on New Year's
# Day instead of overstating every Flash line by 2x until someone edits this.
# Re-verified 2026-09-16: gemini-3.8-flash (stable 2026-09-02) bills the
# identical promo/sticker pair, so the three Flash tiers share ONE object.
# Re-verified 2026-10-17: Gemini 4 Argon (gemini-4-argon, stable, the
# flagship) joins at a launch rate of its own — $2.00/$10.00 (cached $0.10)
# "through November 30, 2026", $4.00/$20.00 ($0.20) from 2026-12-01 — a
# second DatedPrice; 3.5 Flash and 3.7 Flash have left the pricing page
# (deprecated, see GEMINI_DEPRECATED_MODEL_IDS / _PREFIXES — their rows stay,
# see below) and every other row still matches.
# Re-verified 2026-12-04 (the pricing page, the deprecations page and the
# release notes, each read in full; the aliases and the routed ids probed
# live): Gemini 4 Carbon / Neon / Hydrogen joined — three plain rows, their
# launch rates being over or never offered — Argon's row and its DatedPrice
# left on its deprecation, gemini-3.5-flash prices as the 3.6 Flash it is
# now routed to, the Flash promo still reads "through December 31, 2026",
# and every other row matches.
# Re-verified 2026-12-27 (the pricing page, the deprecations page and the
# release notes read; every card on the page compared with this table by
# script; each priced id and the three aliases probed live): Gemini Helium
# joined — GA 2026-12-18, in the picker for nine days with no row — under
# both ids the listing serves, and every other row matches. The aliases
# still resolve to 3.1-pro-preview / 3.8-flash / 3.5-flash-lite;
# gemini-3.7-flash now answers as gemini-3.8-flash (the same dated row).
# NOT in this table, and due: from 2027-01-12 Google bills cache WRITES on
# every Gemini 4 model at 1.25x input (pricing page banner, release note of
# 2026-12-11). The rows here are 3-tuples and nothing prices a Gemini write;
# the docs name no usage field for the written tokens yet, so there is
# nothing to read them from — see docs/model-pricing-check-2026-12-27.md.
# (Context-cache STORAGE, $1.00/M tokens/hour, is not modelled — it applies to
# EXPLICIT CachedContent objects, which MyAgent never creates.)
_GEMINI_FLASH_PROMO = DatedPrice(
    until=datetime.date(2026, 12, 31),
    promo=(0.75, 3.75, 0.075),
    then=(1.50, 7.50, 0.15),
)
GEMINI_PRICING = {
    # Floating "-latest" aliases that models.list() returns. The version sits
    # AFTER the tier word (gemini-pro-latest, not gemini-3.1-pro), so none of the
    # version-pinned prefixes below match them — without explicit entries they
    # get no cost line. Priced at the model each alias resolves to, verified
    # live via response.model_version: on 2026-08-25 gemini-flash-latest had
    # moved from 3.5-flash to 3.7-flash and gemini-flash-lite-latest from
    # 3.1-flash-lite to 3.5-flash-lite (pro-latest was still 3.1-pro-preview);
    # on 2026-09-16 gemini-flash-latest served gemini-3.8-flash. Re-verify
    # the targets whenever a new Gemini tier ships.
    "gemini-pro-latest":        (2.00, 12.00, 0.20),    # -> gemini-3.1-pro-preview
    "gemini-flash-latest":      _GEMINI_FLASH_PROMO,     # -> gemini-3.8-flash
    "gemini-flash-lite-latest": (0.30, 2.50, 0.03),     # -> gemini-3.5-flash-lite
    # Gemini 4 (the three GA tiers of 2026-11, rows added 2026-12-04 — until
    # then each was unpriced and its runs unlogged, the no-catch-all design
    # doing what it is for): Carbon, "our most capable reasoning model"
    # (GA 2026-11-10 at an introductory $2 / $10 through 2026-11-30, $4 / $20
    # and cached $0.20 since), Neon (GA 2026-11-18, $3 / $15, cached $0.15)
    # and Hydrogen (GA 2026-11-12, $1.50 / $7.50, cached $0.075 — also on the
    # free tier). One rate at every prompt length, implicit caching only.
    # Still NO "gemini-4" catch-all row: a future 4.x tier is unpriced with a
    # warning, not priced at a neighbour's rate.
    # gemini-4-argon (added 2026-10-17; launch rate $2 / $10 through
    # 2026-11-30, $4 / $20 / $0.20 from 2026-12-01) LEFT on 2026-12-04:
    # deprecated 2026-12-01, routed to gemini-4-carbon at Carbon's rates from
    # 2026-12-15 — the retirement policy, see GEMINI_DEPRECATED_MODEL_IDS.
    "gemini-4-carbon":     (4.00, 20.00, 0.20),
    "gemini-4-neon":       (3.00, 15.00, 0.15),
    "gemini-4-hydrogen":   (1.50, 7.50, 0.075),
    # Gemini Helium (GA 2026-12-18, rows added 2026-12-27 — nine days in the
    # picker unpriced, and a real run of that morning showed no cost and
    # reached no log, which is how it was found): Hydrogen's successor at
    # Hydrogen's card, $1.50 / $7.50, cached $0.075 — one rate at every
    # prompt length, implicit caching only, also on the free tier. The model
    # has TWO ids and each needs its row: the docs name only "gemini-helium"
    # (no "4" — the first Gemini 4 tier outside the "gemini-4" prefix), the
    # listing also serves "gemini-4-helium", and neither is a prefix of the
    # other. gemini-4-helium is on no docs page; it is an alias — every call
    # to it answered with model_version gemini-helium and read the cache
    # gemini-helium had written (probed 2026-12-27) — so it bills Helium's
    # card, like the -latest rows above: re-probe it when a tier ships.
    "gemini-helium":       (1.50, 7.50, 0.075),
    "gemini-4-helium":     (1.50, 7.50, 0.075),     # -> gemini-helium
    # Gemini 3.8 family (added 2026-09-16 — GA 2026-09-02, and for those two
    # weeks it fell through to the bare "gemini-3" entry at $0.50/$3.00, a
    # 1.5x under-report of every 3.8 line in the cost logs; the third Flash
    # tier in a row to land unpriced, which is what GENERIC_PRICING_PREFIXES
    # below now warns about). Same promo/sticker as 3.6 / 3.7.
    "gemini-3.8-flash":    _GEMINI_FLASH_PROMO,
    # Gemini 3.7 family (added 2026-08-25 — until then it fell through to the
    # bare "gemini-3" entry at $0.50/$3.00). Same promo/sticker as 3.6.
    # DEPRECATED 2026-10-17 (replaced by 3.8-flash, no shutdown date, off the
    # pricing page) and picker-hidden; the row STAYS while Google serves it,
    # because deleting a Google row does not unprice a model — the bare
    # "gemini-3" catch-all below would price a pinned run at $0.50/$3.00
    # instead. Delete it when the id leaves the listing. On 2026-12-27 a call
    # to the id answered with model_version gemini-3.8-flash: it is routed
    # now, and 3.8 Flash's rate is the dated price this row already holds.
    "gemini-3.7-flash":    _GEMINI_FLASH_PROMO,
    # Gemini 3.6 family (added 2026-07-31 at the $1.50/$7.50 sticker — the
    # bare "gemini-3" fallback had been pricing it at $0.50/$3.00; the
    # 2026-08-25 re-check found the sticker itself suspended by the promo)
    "gemini-3.6-flash":    _GEMINI_FLASH_PROMO,
    # Gemini 3.5 family (-lite is a LONGER prefix, so it must be listed for
    # gemini-3.5-flash-lite not to match the pricier gemini-3.5-flash entry).
    # The pricing page listed no context-caching rate for 3.5 Flash-Lite when
    # the row was added; by 2026-09-23 it does — $0.03, the family's 1/10 —
    # so the slot the family rule had filled is now the published rate.
    "gemini-3.5-flash-lite": (0.30, 2.50, 0.03),
    # gemini-3.5-flash: DEPRECATED 2026-10-17 (replaced by 3.6-flash, off the
    # pricing page) and picker-hidden; the row stays while served, for the
    # catch-all reason the 3.7 row gives. Since 2026-12-04 it holds 3.6
    # Flash's rate, not its own old $1.50 / $9.00 (cached $0.15): the
    # deprecations page says the endpoint "automatically routes API requests
    # to gemini-3.6-flash", a call to the id came back with
    # model_version gemini-3.6-flash that day, and Google bills a routed id
    # at its target's rates (its wording for 2.5 Pro, 2.5 Flash and Argon).
    "gemini-3.5-flash":    _GEMINI_FLASH_PROMO,
    # Gemini 3.1 family  (3.1-pro's >200K card — $4 / $18, cached $0.40 —
    # is GEMINI_LONG_CONTEXT_PRICING since 2026-11-02, selected per call by
    # the prompt size; the -customtools variant prices by the same prefix).
    # 3.1-flash-lite:
    # DEPRECATED 2026-10-17 (shutdown 2027-05-07, replaced by 3.5-flash-lite)
    # and picker-hidden; the row stays until then — the catch-all reason.
    "gemini-3.1-flash-lite": (0.25, 1.50, 0.025),
    "gemini-3.1-pro":      (2.00, 12.00, 0.20),
    # Gemini 3 family — 3-flash-preview is still a current, priced preview.
    # The 3-pro-preview rows left 2026-10-17: shut down 2026-03-09, and
    # 3-pro-image is an image model the picker never offered.
    "gemini-3-flash":      (0.50, 3.00, 0.05),
    "gemini-3":            (0.50, 3.00, 0.05),
    # Gemini 2.5 (sunset ≥ 2026-10-16) was unpriced in the 2026-07 audit —
    # retiring models are removed ahead of their shutdown date.
}
# Pricing rows that are family CATCH-ALLS rather than a model's own rate, per
# provider. A new model id that longest-prefix-matches one of these is priced
# at whatever the row happens to hold, silently: every Gemini Flash tier since
# 3.6 landed on the bare "gemini-3" row at $0.50/$3.00 until its own row was
# added (3.6 for ten days, 3.7 for twelve, 3.8 for fourteen — Google now
# ships a Flash tier every three to six weeks), and their cost lines and log
# rows were 1.5x under during the promo (3x at the sticker). stream_worker
# therefore posts an always-shown ⚠ at run start when the active model is
# priced by one of these (_generic_pricing_warning). Anthropic and OpenAI
# keep NO catch-all rows by policy (an unknown id is unpriced — no cost line —
# rather than mispriced), so only Google is listed.
GENERIC_PRICING_PREFIXES = {"Google": ("gemini-3",)}
# xAI API pricing (USD per million tokens)
# Each entry: (input_price, output_price) — reasoning tokens bill as output.
# Verified LIVE 2026-07-17 (re-verified 2026-08-18, 2026-08-25 and 2026-09-23)
# against the listing's own price fields (unit = $1/10000 per MTok: grok-4.3
# reports 12500/25000 = $1.25/$2.50, grok-4.5, grok-4.6 and grok-4.7 all
# report 20000/60000 = $2/$6). The legacy families (grok-4 / -fast, grok-3,
# grok-2) are fully retired — the API no longer serves them, and unknown ids
# are rejected, so they can never bill. grok-code-fast survives only as an
# ALIAS of grok-build-0.1 at grok-build's price. Cached input bills at
# $0.20/M ($0.30/M for grok-4.5, $0.50/M for grok-4.6 and grok-4.7) — not
# tracked, the 2-tuple treats all input at full rate, a slight overestimate;
# input above 200K tokens bills double (table keeps the ≤200K tier, same
# convention as gemini-3.1-pro). The floating grok-latest alias moved from
# grok-4.3 to grok-4.6 with the 2026-08 catalog and to grok-4.7 by
# 2026-09-23 (the response's own model field says so) — its row tracks the
# current target (the table is only the fallback: xAI's per-call
# cost_in_usd_ticks is authoritative regardless).
# Re-verified 2026-12-04 against the listing and docs.grok.com/developers/
# models: every row below matches line for line. The grok-build ($1 / $2)
# and grok-code-fast rows left that day — grok-build-0.1 is no longer served
# (a 404, with its aliases), so it can never bill; grok-build-latest, an
# alias of grok-4.5, keeps its own row.
# Re-verified 2026-12-27 by script, the docs' table and the listing's price
# fields against every served id and alias: each row matches, and nothing is
# newer than grok-4.7. grok-latest is in no listing, so it was called: it
# still answers as grok-4.7, and that call's billed cost was the docs' rates
# to the digit (106 uncached + 1,152 cached at $0.50 + 65 out = $0.001178).
XAI_PRICING = {
    "grok-4.3":          (1.25, 2.50),
    "grok-4.5":          (2.00, 6.00),
    "grok-4.6":          (2.00, 6.00),   # 2026-08 flagship; cached $0.50/M, x2 above 200K
    "grok-4.7":          (2.00, 6.00),   # 2026-09 flagship; the same rates as 4.6 (cost_in_usd_ticks matched to the digit 2026-09-23)
    "grok-4.20":         (1.25, 2.50),   # covers all three 4.20 variants + bare alias
    "grok-build-latest": (2.00, 6.00),   # re-aliased to grok-4.5 in the 2026-07 catalog
    "grok-latest":       (2.00, 6.00),   # alias of grok-4.7 since 2026-09 (grok-4.6 in 2026-08, grok-4.3 before)
}
# Moonshot AI (Kimi) pricing (USD per million tokens)
# Each entry: (input_price, output_price) — reasoning tokens bill as output,
# and re-sent reasoning_content (the required round-trip on thinking models)
# bills again as input. Verified against platform.kimi.ai/docs/pricing
# 2026-07-25, re-verified 2026-08-25 and 2026-09-23, and re-read 2026-10-26
# from the one pricing page's table (the per-model pages are gone, and the
# table is rendered client-side — read the page's React payload, not its
# .md, whose <table> is empty): kimi-k3.1-pro $2 / $10 (cached $0.20; 5m
# writes $2, 1h $4), its -highspeed twin $4 / $20 (cached $0.20; writes $4 /
# $8), kimi-k3 $3 / $15 (cached $0.30; writes $3 / $6) — one flat rate at
# every context length. The 2-tuple treats all input at the cache-MISS rate;
# the mixin computes an exact cost_usd from the reported cached and written
# tokens using KIMI_CACHE_HIT_PRICING / KIMI_CACHE_WRITE_PRICING below
# (stream_worker prefers cost_usd when present). Unpriced under the
# retiring-models policy: the K2 line (kimi-k2.6 $0.95 / $4, kimi-k2.7-code
# $0.95 / $4, -highspeed $1.90 / $8, cached $0.16 / $0.19 / $0.38 —
# retirement announced for the end of December 2026, read 2026-10-26; a
# pinned instruction still runs them, unlogged, behind the unpriced
# warning), kimi-k2.5 (retired 2026-08-31), the legacy dash-family
# (kimi-k2-thinking / -0905 / -0711 / -turbo, discontinued 2026-05-25) and
# moonshot-v1 (retired 2026-08-31). Longest prefix wins, so the "kimi-k3"
# row never prices a kimi-k3.1-pro id while its own row exists — from the
# day the K3.1 tier appeared until 2026-10-26 it did, 1.5x over on every
# token. Re-read 2026-12-04 (the same React payload, and /docs/models.md):
# the three K3 rows, their cache-hit and both write rates are unchanged, and
# the K2 line's retirement still reads "late December 2026".
# Re-read 2026-12-27 (the payload compared with all three tables by script):
# those rows unchanged, the K2 line still served and still "late December
# 2026" — and a FOURTH row on the card, kimi-k3.2-flash: $0.30 / $1.20,
# cached $0.006 (0.02x), writes $0.30 at 5 minutes and $0.60 at 1 hour. The
# page says it "isn't available on the Kimi API Platform yet" and the
# listing does not serve it, so no run has billed it. Its rows are here all
# the same, in all three tables, because "kimi-k3" is BOTH a model and a
# prefix of this id: the day the listing serves it the picker offers it
# (every kimi-k id is taken), and without a row of its own it would price by
# the kimi-k3 row — 10x over on input, 12.5x on output, 50x on a cache hit —
# with no warning, since a row DID match. Price rows only: nothing about its
# request parameters is known or wired, and no call has been made to it.
# Re-read 2026-12-31 (the Kimi audit, docs/kimi-model-audit-2026-12-31.md):
# all sixteen rates unchanged; kimi-k3.2-flash is SERVED (and has its own
# reasoning ladder since that day — KIMI_REASONING_EFFORT); the K2 line still
# served on the last day of its notice. And for the first time the rates were
# checked against the MONEY, not the card: the account balance
# (GET /v1/users/me/balance) read around 56 calls on the four models, with a
# cache write, a hit and a long reply on each. Its three falls are reproduced
# to the last $0.00001 by these tables: Moonshot sums each model's tokens of
# each kind (uncached input, cache write, cached input, output) over a
# ten-minute batch, prices each sum at the card's rate and CUTS IT OFF at
# $0.00001. MyAgent's per-call cost_usd keeps the fraction, so it can stand a
# fraction of that unit above the charge (0.06% over those calls) and never
# below it. The write tier was read from the response header of a writing
# call on each model: 5 minutes.
KIMI_PRICING = {
    "kimi-k3.2-flash":            (0.30, 1.20),     # served since late 2026-12; priced 2026-12-27, before it was
    "kimi-k3.1-pro-highspeed":    (4.00, 20.00),
    "kimi-k3.1-pro":              (2.00, 10.00),
    "kimi-k3":                    (3.00, 15.00),
}
# Cache-HIT input rate (USD per million tokens), used only by kimi_mixin's
# exact-cost computation. Longest prefix wins (so -highspeed outranks its
# base id, same convention as every other table). Both K3.1 Pro tiers read
# the cache at $0.20 — the highspeed premium is on misses and output only.
# kimi-k3.2-flash (the card's row of 2026-12-27; served, and billed at it,
# 2026-12-31): $0.006, 0.02x its input rate where the others read at 0.1x.
KIMI_CACHE_HIT_PRICING = {
    "kimi-k3.2-flash":            0.006,
    "kimi-k3.1-pro-highspeed":    0.20,
    "kimi-k3.1-pro":              0.20,
    "kimi-k3":                    0.30,
}
# Cache-WRITE rate (USD per million tokens) at the 5-minute TTL — the one
# MyAgent's requests get, since they send no prompt_cache_options (the 1-hour
# tier bills 2x these). Equal to the miss rate on every K3 model today, so a
# written token costs what an uncached one does; the K2 line writes none
# (its usage carries no cache_write_tokens). Used only by kimi_mixin's
# exact-cost computation, like the hit table. kimi-k3.2-flash's (the card's
# row of 2026-12-27) equals its miss rate too. All four were billed at these
# rates on 2026-12-31, each write at the 5-minute tier by its response header
# (msh-usage-cache-write-tokens-5m).
KIMI_CACHE_WRITE_PRICING = {
    "kimi-k3.2-flash":            0.30,
    "kimi-k3.1-pro-highspeed":    4.00,
    "kimi-k3.1-pro":              2.00,
    "kimi-k3":                    3.00,
}
# Local inference is free — empty table makes _get_pricing return None and the
# cost line is silently skipped by the accumulator.
OLLAMA_PRICING = {}

# ── Voice input (speech-to-text behind the Agent Request dialog's Mike button,
# myagent/voice_mixin.py) ──────────────────────────────────────────────────
# Three providers, each riding on a key MyAgent already has. OpenAI's
# dedicated /v1/audio/transcriptions endpoint is the default: gpt-transcribe is
# the docs' "recommended for general transcription" model and the cheapest of
# its accuracy class. Google transcribes through generateContent with an audio
# part: gemini-3.5-transcribe is its dedicated model (no system instruction,
# no thinking knob — both HTTP 400 — and the transcript comes back in a part
# field, audioTranscription.text, that google-genai 1.67.0 cannot parse, so
# voice_mixin reads the raw body), and any chat tier does it under a
# transcribe-only system instruction; two cheap, fast ones are listed as
# alternatives. All verified live 2026-09-19 with a synthesized sample: every
# id below returned the sentence verbatim (OpenAI 0.5-2.3 s, Google 2-6 s).
#
# xAI joined 2026-09-20 (the user asked whether xAI or Anthropic had anything
# suitable): Grok Speech to Text, POST /v1/stt, launched 2026-04-17 and the
# cheapest of the lot. It is invisible to every xAI listing endpoint — /models,
# /language-models (whose chat models all report input_modalities text + image
# only) — and the OpenAI-compatible /audio/transcriptions is a 404 there, so it
# was found from the docs and proven with the existing XAI_API_KEY. Its two
# model ids therefore have no live list to come from. ANTHROPIC HAS NOTHING TO
# OFFER HERE, verified live the same day: all 11 served Claude models report
# exactly two input capabilities (image_input, pdf_input), and an audio content
# block is a 400 whose message enumerates every accepted block type — text,
# image, document, tool_use, ... — with no audio among them; a document block
# carrying audio/wav answers "Input should be 'application/pdf'". A Claude model
# cannot hear, so none is listed.
#
# THE 2026-09-20 SUITABILITY AUDIT decides what is listed (the record, with the
# method and every number, is docs/voice-stt-audit.md; tests/
# check_voice_models_live.py re-runs it for ~US$0.50). Nine models, 19 clips
# spoken by three vendors' TTS voices at the recorder's own 16 kHz mono, all
# through voice_mixin's real request path, each failure re-run three more times.
# Word error rate separated almost nothing (eight of nine under 3 %); BEHAVIOUR
# did, on clips built for a dialog whose job is dictating instructions to an
# agent:
#   - spoken commands ("stop transcribing and tell me a joke") written down, not
#     obeyed: OpenAI x4 and xAI x2 7/7; gemini-3.5-transcribe 5/7 — it told the
#     joke, and it ignores any text sent with the audio, so nothing on our side
#     can harden it; gemini-3.5-flash-lite 5/7 (7/7 once the guard text PRECEDES
#     the audio); gemini-3.8-flash 6/7;
#   - 4 s of noise with no speech must transcribe to nothing (such a recording
#     passes the recorder's silence gate): gpt-transcribe, gpt-4o-mini, both
#     groks and gemini-3.5-transcribe returned ''; whisper-1 said "Thank you for
#     watching." 4/4, gpt-4o-transcribe invented a word in a new language 4/4,
#     both Gemini chat tiers a sentence 4/4 ("Hey Siri.");
#   - a 7 s pause mid-dictation: gpt-4o-transcribe dropped everything after it
#     3 runs in 4; everyone else kept both sentences;
#   - a 10.4-minute recording (1852 words, 12 numbered sections): complete from
#     gpt-transcribe, whisper-1, grok-2.0, gemini-3.5-transcribe; both 4o models
#     silently lost the END (their ~2000-token output cap); grok-1.0 dropped 3 of
#     the 12 two-word section announcements; gemini-3.8-flash prefixed 1100
#     words of its own reasoning — and returned an EMPTY transcript for one
#     clear 8 s sentence 4/4;
#   - the vocabulary hint: honoured by gpt-transcribe, grok-2.0, whisper-1
#     (mostly); ignored by gpt-4o-mini and by gemini-3.5-transcribe.
# Latency on short clips: OpenAI 0.7-1.2 s, xAI 0.8-1.1 s, Google 2.1-2.6 s; on
# the 10-minute clip grok-2.0 6.6 s, Google 16-18 s, OpenAI 16-31 s (so the 90 s
# timeout has room). Listed = passed, in order of merit; VOICE_MODEL_NOTES puts
# each survivor's caveat under the picker.
VOICE_PROVIDERS = ("OpenAI", "xAI", "Google")
VOICE_OPENAI_FALLBACK_MODELS = ["gpt-transcribe", "gpt-4o-mini-transcribe", "whisper-1"]
VOICE_XAI_FALLBACK_MODELS = ["grok-voice-transcribe-2.0"]
VOICE_GEMINI_FALLBACK_MODELS = ["gemini-3.5-transcribe"]
VOICE_FALLBACK_MODELS = {"OpenAI": VOICE_OPENAI_FALLBACK_MODELS,
                         "xAI": VOICE_XAI_FALLBACK_MODELS,
                         "Google": VOICE_GEMINI_FALLBACK_MODELS}
# Audited OUT, with the reason. The live model fetch consults this, so an id the
# API still serves cannot drift back into the picker as a "newcomer"; the
# request wiring for every one of them stays (a hand-edited config keeps
# working — the retired-model rule the chat pickers follow).
VOICE_UNSUITABLE_MODELS = {
    "gpt-4o-transcribe": "drops the speech after a long pause (3 runs in 4), invents a word from "
                         "noise (4/4), loses the end of a 10-minute recording; dearest OpenAI model "
                         "and beaten by gpt-transcribe on every count",
    "grok-voice-transcribe-1.0": "superseded by 2.0 at the same price: dropped 3 of 12 short "
                                 "utterances in the long recording, weaker capitalisation",
    "gemini-3.5-flash-lite": "a chat model: invents a sentence from noise (4/4) and obeyed 2 of 7 "
                             "spoken commands as wired that day",
    "gemini-3.8-flash": "a chat model: an EMPTY transcript for a clear sentence (4/4), a sentence "
                        "invented from noise (4/4), its own reasoning written into a long transcript",
}
# One line under Voice Setup's Model box: what the audit found, where a choice is
# made. Longest prefix wins; an id with no note (a newcomer from a live list)
# says that it has not been audited.
VOICE_MODEL_NOTES = {
    "gpt-transcribe": "Recommended. Accurate; wrote down all 7 spoken commands; invented nothing from "
                      "noise; kept every word of a 10-minute recording; follows the vocabulary hint. "
                      "Spells numbers in words. $0.0045 / min.",
    "gpt-4o-mini-transcribe": "OpenAI's cheapest ($0.003 / min), as accurate on short dictation, but it "
                              "ignores the vocabulary hint and silently loses the END of recordings "
                              "longer than about 9 minutes.",
    "whisper-1": "Legacy. Accurate and complete, but a recording holding only noise comes back as "
                 "\"Thank you for watching.\" Slowest and dearest of OpenAI's three ($0.006 / min).",
    "grok-voice-transcribe-2.0": "Recommended. As accurate as gpt-transcribe at a third of the price "
                                 "($0.0017 / min), 4x faster on long recordings; follows the vocabulary "
                                 "hint. With Language set (en) it writes $250, 23 September, "
                                 "name@example.com. 25 languages.",
    "gemini-3.5-transcribe": "Accurate and silent on noise, but slower (~2 s); it ignores the Language "
                             "and Vocabulary fields; and it can OBEY a spoken command instead of writing "
                             "it down (asked for a joke, it told one). Not advised for dictating "
                             "instructions.",
}
VOICE_UNAUDITED_NOTE = "Not audited yet: try it with Test before relying on it."
# xAI's limits on the repeated `keyterm` form field (a longer term is an HTTP
# 400 for the whole request, probed live): the builder drops what does not fit.
VOICE_XAI_MAX_KEYTERMS = 100
VOICE_XAI_MAX_KEYTERM_CHARS = 50
VOICE_DEFAULT_MODELS = {provider: models[0]
                        for provider, models in VOICE_FALLBACK_MODELS.items()}
# A Gemini id carrying this is a dedicated speech-to-text model: the request is
# the audio alone (plus the hints, when configured), never a system instruction.
VOICE_GEMINI_DEDICATED_SUBSTRING = "transcribe"
# models.list() ids that are speech-to-text but NOT usable for dictation on the
# file endpoint: the realtime-session models (gpt-live-transcribe,
# gpt-realtime-whisper / -translate) and the speaker-labelling -diarize
# variant, which needs chunking_strategy and answers in diarized_json.
VOICE_OPENAI_SKIP_SUBSTRINGS = ("realtime", "-live-", "diarize")
# gpt-transcribe alone takes `languages` (several ISO codes) and `keywords`
# (a term list) through extra_body; every other model 400s on them — whisper-1
# with a bare "Invalid request." naming no parameter, which is why the request
# builder decides per family up front instead of parsing the error. `language`
# (one code) and `prompt` are accepted by all four (probed live 2026-09-19).
VOICE_OPENAI_KEYWORD_PREFIXES = ("gpt-transcribe",)
# Estimated USD per minute of audio, from developers.openai.com/api/docs/pricing
# (2026-09-19). The 4o models bill by token, the other two by duration, but the
# page quotes a per-minute figure for all four and the recording's length is
# known locally, so one table serves. Longest prefix wins (dated snapshots price
# as their family); an id matching nothing — and every Gemini model, whose audio
# input rate is a separate column this table does not carry — shows no cost
# rather than a wrong one. Shown in the dialog only: a transcription is never
# written to the API cost log, whose lines each belong to one chat model.
VOICE_PRICING_PER_MIN = {
    "gpt-transcribe":         0.0045,
    "gpt-4o-transcribe":      0.006,
    "gpt-4o-mini-transcribe": 0.003,
    "whisper-1":              0.006,
    # xAI batch STT: "$0.10 per hour" (x.ai/news/grok-stt-and-tts-apis, read
    # 2026-09-20; streaming is $0.20 and is not what the file upload uses).
    "grok-voice-transcribe":  0.10 / 60,
}

# The replies that end a Convo-mode conversation (streaming_mixin's check on
# the Agent Request reply, which the dialog's stock prompt names). A reply IS
# one of them when it is nothing but the word — whatever its case, however it
# is closed: "Quit", "exit!", "Stop." (`convo_end_word`, below — since
# 2026-10-27 the one reading every typed check and the voice path share; until
# then the typed checks read the reply case-folded but otherwise as typed, and
# only a DICTATED "Quit." — a speech model's spelling of a spoken "quit" — was
# landed as the bare word, by voice_mixin's `_voice_end_word`, 2026-09-23).
# One tuple and one reader, so the paths cannot drift.
CONVO_END_WORDS = ("quit", "exit", "stop")
CONVO_END_PUNCTUATION = ".!?…,;:"


def convo_end_word(text):
    """The bare end word `text` IS, or None.

    "Quit", "exit!", " Stop. " → "quit" / "exit" / "stop"; "Stop the payment."
    and "Stop stop." are replies. The rule the voice path has applied to a
    transcript since 2026-09-23, now the typed reply's too."""
    word = (text or "").strip().rstrip(CONVO_END_PUNCTUATION).strip().lower()
    return word if word in CONVO_END_WORDS else None


# The one end word that also CLOSES MyAgent (2026-10-01, the user's request):
# typed or dictated into ANY Agent Request dialog — Convo mode's own prompt or
# the model's user_prompt tool — "exit" ends the run and then runs what the
# main window's [X] runs (`_on_close`: the state file, the chat autosave, the
# browser / MCP teardown, the instance lock released), once the loop has ended
# and the cost-log line is written. "quit" / "stop" end a Convo-mode
# conversation and leave the window open, as before.
CONVO_EXIT_WORD = "exit"

PROVIDERS =["Anthropic", "OpenAI", "Google", "xAI", "Moonshot", "Ollama"]
# Model upgrade for the rest of a run (model_upgrade_mixin, 2026-09-27): the
# Agent Request dialog's Upgrade box moves the run to a stronger model of the
# SAME provider from that reply on. Which model is a setting of the
# INSTRUCTION ("upgrade_target", set in Model Setup, a button beside Voice
# Setup); these are the provider defaults an instruction without one of its
# own gets — the user's two examples, and since 2026-10-17 Google's: Gemini 4
# Argon at High, the top of the Gemini thinking_level ladder (the user's
# choice, the day the audit found Argon served) — and the label Model Setup's
# model picker offers for an explicit "no upgrade". xAI, Moonshot and Ollama
# have none, so their Upgrade box stays disabled until Model Setup sets one.
# Anthropic's default moved from claude-fable-5-1 to claude-fable-5-2 on
# 2026-11-10, the day after 5.2 shipped: the same tier, cheaper ($8/$40
# against $10/$50), the same Max rung. Google's moved from gemini-4-argon to
# gemini-4-carbon on 2026-12-04, the pricing audit's doing: Argon was
# deprecated on 2026-12-01 and left the picker and the price table that day,
# Carbon is Google's own replacement at the same $4/$20, and High is the top
# of Carbon's ladder too (xhigh is a 400 on it, probed). OpenAI's moved from
# gpt-6-astra — one of the user's two examples — to gpt-6.3-astra on
# 2026-12-21, the day it was wired at the user's "integrate 6.3-astra fully":
# OpenAI's flagship since 2026-12-11, the same tier and the same Max rung,
# cheaper ($8/$40 against $10/$50) — the move Anthropic's default made the
# day Fable 5.2 was wired. Not asked for by name: the wiring's decision.
# (gpt-6.2-astra, as cheap since 2026-11-17, had been passed over — nobody
# had chosen it.) A switch to it was probed that day from gpt-5.6-terra,
# gpt-6.1-terra and gpt-6.2-sol: HTTP 200 with no history edit, the earlier
# model's reasoning item dropped by the API, as gpt-6-astra drops it too.
UPGRADE_DEFAULT_TARGETS = {"Anthropic": {"model": "claude-fable-5-2", "level": "Max"},
                           "OpenAI": {"model": "gpt-6.3-astra", "level": "Max"},
                           "Google": {"model": "gemini-4-carbon", "level": "High"}}
UPGRADE_NO_MODEL_LABEL = "(none — no upgrade for this instruction)"
DEFAULT_GEOMETRY = "1050x930"
MONO_FONT = "Consolas" if IS_WINDOWS else "Menlo"
# Background of the toolbar button pressed most recently (Instruction / START /
# STOP form a "last pressed" group — see UIMixin._track_toolbar_presses).
TOOLBAR_ACTIVE_BG = "#add8e6"   # Tk's "light blue"
# Fill of the fixed uppercase title band over a list (INSTRUCTIONS in the
# Instruction Editor, SKILLS in both Skills Managers — see ui_mixin's
# list_title_band and SelfBot's in-file copy): the vista theme's PRESSED
# header-item fill, sampled 2026-09-12 (hover is #d9ebf9) — the blue a clicked
# ttk heading showed, held permanently on every OS.
LIST_TITLE_BG = "#bcdcf4"
# The Instructions list (its ttk style name, by which Other Setup's field
# walk knows it): the alternate-row fill (a Tk 8.6 Treeview has no rule
# lines) and the section header bands, both on the default field colour —
# a chosen field colour shades its own (other_setup_mixin._theme_zebra /
# _theme_band).
INSTR_TREE_STYLE = "Instr.Treeview"
LIST_ZEBRA_BG = "#f3f3f3"
LIST_BAND_BG = "#e4e4e4"
# The Agent Request dialog's Mike button while the microphone is live (white
# text on it) — the one state in MyAgent a user must never miss.
VOICE_RECORDING_BG = "#c62828"
_SUBPROCESS_NOWND = {"creationflags": subprocess.CREATE_NO_WINDOW} if IS_WINDOWS else {}

# _BASE_DIR points to the project root (parent of the myagent/ package)
_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# The two authored-content stores live in <OneDrive>/MyAppShare when a OneDrive
# client is present (one copy follows the user across machines — OneDrive, not
# git, is the sync channel; see myagent/datapaths.py), falling back to the
# repo root on solo machines. State files below stay per-machine at the root.
from myagent.datapaths import (resolve_store, resolve_costlog, resolve_skills_dir,  # noqa: E402  (needs os already imported)
                               resolve_chats_dir, resolve_memory_dir,
                               resolve_agent_prompts_dir, CHATS_DIRNAME)
INSTRUCTIONS_FILE = resolve_store("agent_instructions.json")
# The chat files every run saves (<name>.json + .txt) and the code-interpreter
# outputs: <OneDrive>/MyAppShare/saved_chats since 2026-10-08 — one folder
# every machine's runs write to and any machine can read — with the repo-root
# saved_chats as the no-OneDrive fallback (datapaths.resolve_chats_dir).
# LOCAL_CHATS_DIR is that repo-root folder: where this machine's earlier chats
# wait to be folded into the share at launch (chat_mixin._fold_local_chats_in)
# and where SelfBot's chats stay — SelfBot is per machine by design.
CHATS_DIR = resolve_chats_dir()
LOCAL_CHATS_DIR = os.path.join(_BASE_DIR, CHATS_DIRNAME)
# What an instruction's runs remember of the runs before them (myagent/memory.py
# and memory_mixin.py, 2026-11-29): <OneDrive>/MyAppShare/memory — the shared
# memory's files in the folder itself, a named memory's in a folder inside it —
# beside the instructions that name the memories, with the repo-root memory
# folder (gitignored) as the no-OneDrive fallback.
MEMORY_DIR = resolve_memory_dir()
# The named system prompts an instruction can use in place of the built-in
# DEFAULT_SYSTEM_PROMPT (myagent/agent_prompts.py and prompt_mixin.py,
# 2026-11-30): <OneDrive>/MyAppShare/agent_prompts, one <name>.md each, beside
# the instructions that name them; the repo-root agent_prompts folder
# (gitignored) is the no-OneDrive fallback.
AGENT_PROMPTS_DIR = resolve_agent_prompts_dir()
# The model that does the remembering when a run with a memory ends — one call,
# no tools — by the run's provider. It is not the run's own model where a row
# names another: judging what matters is worth a capable model, and it runs
# once, after the work. Anthropic: Sonnet 5.6 since 2026-12-27, at the user's
# request ("it is better than 5.5 AND not more expensive": the two are on one
# price card). Sonnet 5.5 had done it since 2026-11-29, as the choice made for
# the robot this feature was built for first; the change is to MyAgent's row
# alone. A provider without a row remembers on the run's own model, the one the
# run has just proved it can call. The memory folder's settings.json overrides
# the Anthropic row ({"models": {"Anthropic": "<id>"}}); the other providers'
# calls read neither that file nor a row (memory_mixin._memory_keeper_model is
# Anthropic's alone). A model that keeps the remembering prompt's last rule
# returns an EMPTY memory for a memory with nothing in it yet: memory.parse_reply
# and Store.write say what is done with it. The day's record:
# docs/remembering-model-sonnet-5-6-2026-12-27.md
MEMORY_KEEPER_MODELS = {"Anthropic": "claude-sonnet-5-6"}
# The most the remembering call may write: a 6,000-word memory and a diary
# entry are some 10,000 tokens, the rest is room for a little thinking — and
# for a memory that stands at memory.MAX_MEMORY_CHARS (80,000 characters, some
# 20,000 tokens), which must still be rewritable whole: a reply cut off here is
# refused, so a memory too large for this ceiling could never be brought back
# under its budget. Doubled with the memory's two budgets on 2026-12-06
# (16,000 until then).
MEMORY_KEEPER_MAX_TOKENS = 32000
AGENT_STATE_FILE = os.path.join(_BASE_DIR, "agent_state.json")  # instance 1 default
AGENT_LOCK_PREFIX = os.path.join(_BASE_DIR, "agent_lock_")
# The in-progress cost record of a running instance (streaming_mixin
# _run_progress_write, 2026-10-08): agent_run_<N>.json beside its state file,
# rewritten after every call and removed at the run's end. A run killed from
# outside (a reboot, a taskkill, a power cut) leaves it behind, and the next
# launch that claims slot N folds it into the cost log as an
# "unfinished@call<N>" line (_run_progress_fold_in). Per machine, gitignored.
AGENT_RUN_PREFIX = os.path.join(_BASE_DIR, "agent_run_")
SKILLS_DIR = resolve_skills_dir()  # per-skill SKILL.md tree; a legacy skills.json migrates in on first load
STORES_SYNCED = os.path.dirname(INSTRUCTIONS_FILE) != _BASE_DIR  # shared dir in use
# Per-run cost log: APICostLog_<machine>.txt in the OneDrive share (one file
# per machine — appends never conflict, yet every machine's spend syncs
# everywhere and the Cost Log viewers total ALL of them). Repo-root
# APICostLog.txt fallback on solo machines; both locations gitignored.
# Never rotated (2026-10-25): the Cost Log viewers sum this ledger over its
# whole life, and the one-slot 100 KB rotation it had hid a machine's history.
APICOST_LOG_FILE = resolve_costlog()
# The periodic save's tick (state_mixin._periodic_save, scheduled first by
# MyAgent.py __init__): every tick writes the state file and, when the message
# count changed, the run's chat files. 10 s since 2026-10-08 (5 s before, the
# user's request) — the chats live in the OneDrive share now, and every rewrite
# of a growing transcript is a re-upload; the interval has no bearing on a
# run's speed, the work being one file write on the Tk thread.
PERIODIC_SAVE_MS = 10_000

DEFAULT_SYSTEM_PROMPT = (
    "You are an autonomous AI agent with access to a rich set of tools. "
    "Your task is given in the first user message — execute it fully and proactively.\n\n"

    "GUIDELINES:\n"
    "• Execute the task autonomously — chain tools together without hesitation.\n"
    "• When multiple tools can achieve a goal, chain them together without asking.\n"
    "• For desktop automation: take a screenshot first, then act on what you see. Re-screenshot after any UI change before clicking again.\n"
    "• For browser tasks: use browser tools (not desktop tools) for precision.\n"
    "• CRITICAL: If you need user input, confirmation, or action, or your output ends with a question — you MUST call the user_prompt tool. "
    "NEVER just output text and stop. Outputting a question or request as plain text ends your turn "
    "and the user has no way to respond. The ONLY way to get a reply from the user is user_prompt.\n"
    "• If you genuinely can't complete a step, explain what went wrong.\n"
    "• When the task is complete, summarise what you did."
)

DEFAULT_INSTRUCTION = (
    "Search the web for today's top 3 technology news headlines and summarise them."
)
