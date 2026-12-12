# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.
It is kept short on purpose: the detail lives in `docs/claude/` and `.claude/rules/` — read those when a task needs them.

## Environment
- OS: Windows 11 or macOS (cross-platform)
- Python: Activate the `.venv` before running Python commands
  - Windows: `source .venv/Scripts/activate`
  - macOS: `source .venv/bin/activate`
- After activation, use `python` to run scripts (the venv maps it correctly)
- Shell: bash (Git Bash on Windows, zsh/bash on macOS)

## Commands
```bash
python MyAgent.py -l "Instruction Name"            # auto-launch a saved instruction
python MyAgent.py -l "Instruction Name" --headless # no main window, auto-closes
python MyAgent.py -l "Name" --headless --confirm-wait 60  # a confirmation waits 60 s, then is refused (headless default 300; 0 = never ask; forever)
python Heartbeat.py --listen                       # the resident Telegram listener
python Heartbeat.py                                # one pass, then exit
python UnreadSummary.py --dry-run                  # a real run EMAILS a digest — never run it as a test
python MyBackup.py [--headless | --dry-run]
# Kill before relaunching — Windows:
taskkill //F //IM pythonw.exe 2>/dev/null; taskkill //F //IM python.exe 2>/dev/null
# macOS:
pkill -f "python.*MyAgent.py" 2>/dev/null; pkill -f "python.*SelfBot.py" 2>/dev/null
python -m unittest discover -s tests -t .          # the characterization suite (stdlib unittest)
ruff check MyAgent.py myagent/                     # baseline 44 findings, all E402 — judge NEW findings only
```
Tests: `tests/_util.py` builds bare mixin hosts via `__new__` (no Tk, keys or network); widget tests build real
widgets on a withdrawn or transparent root and skip without a display; the five `tests/check_*_live.py` are hand-run
live checks outside discovery (voice, Kimi and OpenAI-usage are billed; Excel and Ollama are free). Run the Excel one
as `python tests/check_excel_live.py --private` whenever the user has a workbook open: it then drives a hidden Excel
instance of its own and never attaches to theirs (`--show` with it draws that instance's windows — Excel answers some
calls differently in a workbook that is not in front). Every command's flags, the ruff baseline's makeup and the
module-by-module test history: `docs/claude/commands-and-tests.md`.

## Project Structure
One line per item; each item's full contract and history: `docs/claude/project-structure.md`.
- `MyAgent.py` — entry point (`__init__` + main) for the tkinter autonomous agent; `App` inherits 29 mixins from `myagent/`; providers Anthropic, OpenAI, Google, xAI, Moonshot, Ollama
- `myagent/` — the mixins, one module per concern: `constants.py` (tool schemas, safety patterns, models, pricing tables), the provider callers (`anthropic_` / `openai_` / `gemini_` / `xai_` / `kimi_` / `ollama_mixin.py`), `streaming_mixin.py` (the agentic loop, `_execute_tool`, cost log, the `conversation_cost` tool), `ui_` / `state_` / `instructions_` / `skills_` / `chat_` / `event_loop_mixin.py`, mail (`gmail_` / `protonmail_` / `outlook_mixin.py`, `mail_common.py`), tools (`file_` / `document_` / `desktop_` / `browser_` / `excel_` / `physical_` / `voice_mixin.py`), `safety_mixin.py`, `model_upgrade_mixin.py`, `other_setup_mixin.py`, `mcp_mixin.py`, `memory_mixin.py` (what an instruction's runs remember: the run hooks, the remembering call, the Memories window), `prompt_mixin.py` (an instruction's own system prompt, 2026-11-30: the run hook, the editor's Prompt box, the System Prompts window), plus `helpers.py` (stdlib-only), `retry_util.py`, `datapaths.py` (shared-store IO), `keyboard.py`, `relay.py`, `speech.py`, `pane_notes.py`, `instruction_layout.py`, `sectioned_list.py`, and three pure modules of 2026-11-29 — `memory.py` (a memory's files, wording and the `manage_memories` tool), `handsfree.py` (where a spoken reply begins and ends) and `instruction_settings.py` (the per-instruction Hands-free / Memory / system-prompt keys as one table) — and `agent_prompts.py` (2026-11-30: the named system prompts' files and names), and `image_edit.py` (2026-12-11: the pure half of the `edit_image` Desktop tool)
- `SelfBot.py` — single-file Anthropic-only chatbot (never add other providers); inherits MyAgent's tool mixins; several helpers are byte-identical copies pinned by tests
- `Heartbeat.py` — zero-token Telegram dispatcher / resident listener; `UnreadSummary.py` — zero-token daily mail digest (since 2026-11-27 a sent digest is looked for in the recipient's mailbox; one that has not arrived is emailed again without the text of its Spam / Junk entries — quoted spam text is what gets a digest discarded, and such texts are noted so later digests arrive first time — and placed in the inbox directly only if that copy does not arrive either: `docs/unread-summary-delivery-check-2026-11-27.md`)
- `MyBackup.py`, `CSVEditor.py`, `TodoList.py` (+ native `TodoList.cpp` / `.mm` ports) — single-file tkinter apps
- `claude_code_mcp/` — MyAgent's tools and skills served to Claude Code over MCP (deny-by-default confirms)
- `desktop_launchers/` — Desktop shortcuts and icons; `close_chrome.ps1` / `.sh` — close the automation browser
- `tests/` — the characterization suite; `docs/` — dated write-ups; `skills/` — repo-root fallback of the OneDrive skills tree
- Historical / sample files (`TOOLS_REFERENCE.txt`, `Tools*.txt`, `plot*.py`, …) are never cited for current behaviour — the live tool catalogue is `myagent/constants.py`


Per-app architecture deep-dives live in `.claude/rules/` and load automatically (via their `paths` frontmatter) whenever the matching files are touched — read them explicitly when discussing an app without editing it:
- `.claude/rules/CLAUDE_SELFBOT.md` — SelfBot.py architecture (loads with SelfBot.py / LaunchSelfBot.bat / selfbot_position.ps1)
- `.claude/rules/CLAUDE_MYAGENT.md` — MyAgent + `myagent/` package architecture (loads with MyAgent.py, myagent/, tests/, Heartbeat.py, UnreadSummary.py)
- `.claude/rules/CLAUDE_CLOSE_CHROME.md` — close_chrome.ps1 / close_chrome.sh invariants and live-test notes (loads with either script)
- `desktop_launchers/CLAUDE.md` — launcher conventions (a nested file: loads whenever work touches `desktop_launchers/`)

## Shared data
Authored stores (`agent_instructions.json`, `system_prompts.json`, the `skills/` tree, the per-machine API cost logs,
`todos.json`, MyAgent's `saved_chats/` and, since 2026-11-29, `memory/` — what instructions remember — and, since 2026-11-30, `agent_prompts/` — the named system prompts instructions can use) live in `<OneDrive>/MyAppShare/`, outside this public repo, with gitignored
repo-root fallbacks; per-machine state (`agent_state*.json`, `~/.config/myagent-*`) stays local. Full tables:
`docs/claude/onedrive-shared-folders.md` (kept in step with the README's **OneDrive shared folders** section).
The cost logs' stamps are UTC, marked `Z`, since 2026-11-24 — the providers book by the UTC day, and so do both
viewers; each machine converts its own older local-time lines at launch (`docs/costlog-utc-2026-11-24.md`).

## Anthropic model work
For routine edits to model ids, pricing rows or model wiring in this repo, do NOT load the `claude-api` skill:
read `myagent/constants.py`, `MyAgent_Pricing.txt` and the relevant `docs/*` write-up instead. Load `claude-api`
only for a genuine Anthropic API / SDK question the repo cannot answer (a new parameter, an error's meaning, SDK usage).

## Portability
- No hardcoded paths — the project works when cloned to any directory on any Windows PC or Mac
- `LaunchSelfBot.bat` uses `%~dp0` (resolves to its own directory at runtime)
- Python files use relative paths for all runtime file I/O
- The `.venv` is gitignored and must be recreated on each machine (`python -m venv .venv` + `pip install` dependencies)

## Workflow
- After editing or changing a .py file, always re-run it automatically — close any currently running instance first if necessary
- A session's outcome goes into the repo, not the conversation: CLAUDE.md / the rules for the contract, and for a day's significant change a dated write-up `docs/<topic>-YYYY-MM-DD.md` linked from here (e.g. `docs/bank-credentials-vault-2026-11-09.md`; of 2026-11-29, `docs/handsfree-memories-skill-files-2026-11-29.md` — Hands-free, Memories and the skill Files window brought over from the `robot` repository, with how an instruction is made to talk back (Hands-free only hears; a spoken reply is the `physical-interface` skill's, asked for in the instruction's text) and its open list: nobody has spoken to it or heard it answer yet, and macOS is unrun; of the same day, `docs/conversation-cost-2026-11-29.md` — the `conversation_cost` tool: a MyAgent run, and a SelfBot chat, can say what it has cost so far, model and speech; of 2026-11-30, `docs/system-prompts-2026-11-30.md` — an instruction's own system prompt: named prompts in `<MyAppShare>/agent_prompts`, chosen in the editor's Prompt box, replacing the built-in text for that instruction's runs, and written in the System Prompts window or by an agent through the `manage_system_prompts` Meta tool; of 2026-12-03, `docs/skill-creator-skill-2026-12-03.md` — the `skill-creator` skill in the OneDrive tree (META, on demand; no code changed): Claude's skill for making skills adapted to MyAgent — a run drafts a skill through `manage_skills`, tests it as child runs beside a baseline, benchmarks pass rate, time, tokens and cost, serves a review page and registers the skill; with what its live trials taught (a test run must not be able to tell which arm it is) and its open list: macOS and other providers unrun; of the same day, `docs/unattended-run-fixes-2026-12-03.md` — the three things those trials found in MyAgent, fixed: a run claims its auto chat name on disk (two runs started in one second no longer share a transcript), `manage_instructions create` stores the model settings it is given, and a confirmation dialog of an unattended run waits five minutes — `--confirm-wait` — and is then refused, the model told that nobody decided (the default, and three more decisions in it, are unreviewed; macOS unrun); of 2026-12-04, `docs/model-pricing-audit-2026-12-04.md` — the five-provider pricing audit: price rows for the five picker models that had none (GPT-6.2 Astra / Sol, Gemini 4 Carbon / Neon / Hydrogen), `gpt-5.6-sol` back at its list price after a promotion, four retirements applied (Opus 4.5, Gemini 4 Argon, Opus 4.8's fast mode, `grok-build-0.1`), the Model upgrade's Google default moved to Carbon (a decision of the audit, unreviewed), and its open list: GPT-6.2 bills MyAgent's system prompt uncached on every call (it is sent as `instructions`), and `xhigh` on Neon / Hydrogen is not offered; of 2026-12-05, two: `docs/get-skill-names-freeze-2026-12-05.md` — the names the `get_skill` tool offers are fixed for the length of a run (a reply, in SelfBot), because a skill whose mode a `manage_skills` call changed mid-run changed the tool list, re-wrote the whole prompt cache and dropped the earlier thinking blocks (about US$19.50 of one US$56.99 skill-building run); `manage_skills` and `get_skill`'s lookup still read the live skills; open: no live Fable run has changed a skill's mode since the fix (a US$21.45 run of 2026-12-06 dropped nothing but changed none, so it is no test of it), macOS unrun — and `docs/google-workspace-agent-rule-2026-12-05.md` — no code changed: Google's rule that AI agents use its Workspace MCP servers from 1 February 2027, and what it means for MyAgent's direct Gmail access (a quota cap by what is published; consumer accounts not settled; re-read in January 2027); of 2026-12-06, `docs/chat-save-at-run-end-2026-12-06.md` — a run's chat is saved when the run ENDS: the chat files were rewritten only when the number of messages changed or the window closed, so a transcript stopped short of its run's closing lines unless MyAgent was closed with the chat on screen (15 of the 36 newest chats); the worker now asks for one save as its last act and START saves the chat on screen before clearing the pane, if it must; open: SelfBot has the same rule, unchanged; after a failed run START is enabled before the run's closing work is done; macOS unrun; the newest, of the same day, is `docs/memory-diary-heading-2026-12-06.md` — a memory's diary entry has ONE heading: the remembering model headed its entry as the entries it is shown are headed, the program wrote its own heading above that, and each such conversation read back as two entries (25 of 36 in four memories; a run was told about half as many conversations); the model's heading is now dropped on writing, a heading straight under a heading reads as one entry, and the remembering prompt says whose the heading is; the share's four diaries were cleaned of their 25 duplicate lines the same day, by hand, and the `robot` repository's twin was given the same fix (on its Pi since that evening); open: the other machines write doubles until they pull, macOS unrun; and, with no write-up of its own, the same day's doubling of a memory's budgets at the user's request — 6,000 words asked of the remembering model, 80,000 characters the cut, and the remembering call's output ceiling, 32,000, with them, the three to be changed together: the budgets paragraph of `docs/claude/myagent/stores-and-chats.md`; open: no memory is near a budget, the other machines work to the old figures until they pull, the `robot` repository's copy was doubled the same evening, its commit `289730b`; of 2026-12-11, `docs/edit-image-tool-2026-12-11.md` — the `edit_image` Desktop tool: an image FILE rotated, flipped, cropped, resized, adjusted or captioned (a text step, added the same day) with Pillow in one call, the result returned as a picture, after the user found Paint 3D has no API; in the Desktop group beside `view_image` (argued by me, confirmed by the user the same day: "leave it in Desktop"); live on Anthropic, OpenAI and Google; open: macOS, xAI / Moonshot / Ollama and a live SelfBot run unrun; two faults in a rotation's new corners fixed 2026-12-12 — a CMYK picture's were black, and the schema promised an opaque picture transparent ones — and in the robot's twin the same day, its commit `c8a035a`; and a result saved as GIF keeps its transparency since that day, in both repositories (the robot's commit `d85b548`): a transparent GIF had come back solid after a resize, an enhancement, text or a turn off the right angles; the three things then left were fixed the same day in both (the robot's commit `a91e4d3`) — LAB / YCbCr corners white, 16- and 32-bit grey pictures turning by any angle, clear pixels on white in a BMP — and what that measuring found was fixed that day too, in both (the robot's commit `94d8734`): a 16- or 32-bit grey picture is scaled to 8 bits and never clipped to a white sheet (the steps, the 8-bit formats, the preview the model is sent, `view_image`'s included), `overwrite` of a grey TIFF works on Windows, LAB's grayscale and PNG result work, a PNG clear by a transparent colour stays clear); and the three things then still left were fixed that day as well, in both (the robot's commit `899b656`) — a picture of 32-bit fractions is saved as a 16-bit PNG, a turn and a resize are cut off at a 32-bit picture's white (a later call reads the same white from the file), a 16-bit grey PNG's transparent grey level is kept as an alpha channel — with what was found beside them (a picture clear by a colour or a palette entry was solid as TIFF, an RGB one as WebP, and an RGB one could not be saved as GIF); three decisions in it are mine, unreviewed (the write-up names them), and one thing it does not end: a crop or a shrink can still move a 32-bit picture's white — transcripts and the Claude memory folder are per machine, and the user continues work on the Mac Mini and the desktop from a `git pull` (the README's **Claude Code integration** section has the handoff notes)

## Conventions
- Keep code simple and focused — this is a testbed for experimentation
- Use tkinter for GUI work
- SelfBot uses single-file architecture: all changes go in `SelfBot.py`
- MyBackup is single-file too (`MyBackup.py`): keep its mirror engine free of Tk so `tests/test_mybackup.py` can drive it on temp trees, and keep the GUI's worker thread off Tk (events go through the queue; `_poll_queue` is the one place they become widgets)
- MyAgent uses a mixin-based modular architecture: the `App` class in `MyAgent.py` inherits from 29 mixin classes in the `myagent/` package. Add new methods to the appropriate mixin module by concern. `MyAgent.py` itself contains only `__init__` and the entry point.
