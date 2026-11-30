# An instruction's own system prompt (2026-11-30)

Until today every run MyAgent started was sent the same base system prompt —
`constants.DEFAULT_SYSTEM_PROMPT`, "You are an autonomous AI agent…" — with the instruction's enabled
skills, the on-demand listing and its memory appended. The instruction's own text was (and is) the
first user message, never part of the system prompt. The request: "add a per-instruction system
prompt to MyAgent. You decide how to implement it, with persistence of course, maybe modelled on the
Memories infrastructure."

This is what was built, the decisions taken and why, what was verified and how, and what has not been
run. The contracts live in `docs/claude/myagent/stores-and-chats.md` (pointers at the end); this file
is the day's record.

## In one page

| | |
|---|---|
| What it is | **Named system prompts.** A prompt is a text with a name; an instruction names the one its runs are sent |
| The setting | the store entry's `system_prompt`: `""` the built-in prompt (the default), else a prompt's name |
| Where prompts live | `<OneDrive>/MyAppShare/agent_prompts/<Name>.md`, one plain-text file each; the gitignored repo-root `agent_prompts/` on a machine without OneDrive |
| What a named prompt does | it REPLACES the built-in text for that instruction's runs. Its enabled skills, the on-demand listing and its memory are appended after it, as they are to the built-in one |
| Choosing one | the Instruction Editor's **Prompt** box (Alt+J), right of Memory: *Default*, then every named prompt |
| Writing one | the editor's **Prompts** button → the **System Prompts** window: New, Edit, Copy, Delete |
| When it takes effect | at the next run. The text is read once, as the run starts, and is fixed for that run |
| A prompt that is gone | a ⚠ in the pane, and the run uses the built-in prompt. Nothing stops |
| By tool | the `manage_system_prompts` Meta tool does all the window does — list, read, create, update, copy, delete; `manage_instructions` gives an instruction an EXISTING prompt (`system_prompt`), or `"default"` to take it away |
| Earlier texts | before a replace or a delete the text is copied to `agent_prompts/versions/`, the last 20 of each prompt |

## The decisions

**Named prompts, not a text box per instruction.** Either would have worked. Names won for the
reason memories are named: several instructions can share one prompt, a change to it reaches all of
them, and the instruction's entry stays small — a name, where the whole text would otherwise be
copied into every instruction that wants the same behaviour.

**A named prompt replaces the built-in text rather than adding to it.** An addition could never take
anything away, and the point of a prompt of one's own is to say something different. The cost is that
the built-in prompt's rules go with it — above all that a question to the user must go through the
`user_prompt` tool. So **New starts from the built-in text**: a prompt keeps those rules unless they
are deleted on purpose, and Copy on *Default* does the same.

**A tool that does all of it — the second decision of the day.** The first version had no tool: a run with Hands-free on hears whoever speaks, and a model that could rewrite the system prompt its own instruction is sent could talk itself out of every rule in it. The owner then asked for the opposite — "I would like Meta tools to be able to fully edit / access the Prompts infrastructure (just like Memories etc)" — and `manage_system_prompts` was added the same day: list, read, create, update, copy, delete. What is left of the caution is three things. The built-in prompt cannot be changed or deleted, so there is always a known-good one. **The text a prompt had before a replace or a delete is kept** (`versions/`), which the first version did not need and this one does. And the change reaches the next run, never the one making it. An instruction that should not be able to touch prompts gets `manage_system_prompts` in its blocked tools. `manage_instructions` still refuses to name a prompt there is none of.

**The built-in prompt is not a file.** *Default* is `DEFAULT_SYSTEM_PROMPT` in the code, shown
read-only in the window. It cannot be edited or deleted there, so there is always a known-good prompt
to fall back to, and `default` is a reserved word as a name.

**Its own store.** SelfBot's `system_prompts.json` holds environment bundles (a prompt with names, a
model, tool toggles, skill modes) and is not shared with this: a different thing, in a different
folder.

## How it works

- **The files** — `myagent/agent_prompts.py`, pure (stdlib only): `names`, `find` (names are one
  whatever their capitals, as files are on Windows and macOS), `read`, `write` (beside the file,
  then moved over it, so a run starting elsewhere never reads half a prompt), `delete`, `users`,
  `prompt_of`, `name_problem` (1–40 letters, digits, spaces, `-`, `_`, beginning with a letter or a
  digit; not `default`, not a Windows device name).
- **The setting** travels through `myagent/instruction_settings.py`, the table Hands-free and Memory
  use — so SAVE, a page selection, CLEAR, the editor's snapshot and its [X], the state file, the
  `-l` launch and `manage_instructions` all carry it, by adding one key. Live it is
  `agent_prompt_name`; `system_prompt` on the app was already the prompt's TEXT.
- **The run** — `stream_worker` calls `PromptMixin._agent_prompt_load()` just before
  `_freeze_system_prompt()`. It sets `self.system_prompt` to the named text, or to the built-in one;
  `_compose_system_prompt` then builds the request's prompt from it as it always did. Every run sets
  it, so a run of an instruction without a prompt is back on the built-in text whatever ran before.
  The four prompt methods SelfBot pins byte for byte are untouched.
- **The memory** is appended to the frozen prompt by `_memory_wake`, after this, so it follows a
  named prompt exactly as it follows the built-in one.
- **The tool** — `agent_prompts.manage` is its rules and wording, pure and tested on temp
  folders; `PromptMixin.do_manage_system_prompts` hands it the app's folder, the store and
  the prompt the run started with, and carries a change to an open window on the Tk thread.
- **Earlier texts** — `agent_prompts.keep`, called by `write` and `delete`, so the window's
  changes are kept too: `versions/<Name>.<UTC stamp>-<NNN>.md`, the last 20 of each.
- **The mixin** — `myagent/prompt_mixin.py` (`PromptMixin`, the 29th): the run hook, the editor's
  box, the window, the tool's dispatch. Also in the `claude_code_mcp` server's bases, so `manage_instructions` there
  checks a prompt's name too.
- **The windows** — the System Prompts window is placed and remembered like the others (geometry
  kind `prompts`); a prompt's text is edited in the Memories text dialog.

## What was verified, and how

| Check | How | Result |
|---|---|---|
| A named prompt reaches the model | headless `claude-haiku-5-5` child against a scratch share, instruction "Say hello in one short sentence.", prompt *Pirate* ("Begin every reply with the single word ARRR…") | `ARRR, ahoy there, matey!` |
| No prompt | the same instruction with `system_prompt: ""` | `Hello!`; the saved chat's system prompt begins "You are an autonomous AI agent…" |
| A prompt whose file is gone | the same with `system_prompt: "Vanished"` | `Hello!`, and the pane: `⚠ The system prompt 'Vanished' could not be used: there is no system prompt named 'Vanished'. This run uses the built-in one.` |
| An agent authors a prompt | a headless run with Meta on, told to read `default`, create *Pirate* from it with a line added, give it to a second instruction, update it and list the prompts; the second instruction run before and after | before: `Hello!`; after: `ARRR Hello there, nice to meet you! YO HO`; the list named Pirate as used by the second instruction; `versions/Pirate.20261130T010819Z-001.md` held the text before the update |
| The chat file | the three runs' `saved_chats/*.json` | each records the prompt it was really sent; none gained `system_prompt_name`, the key that marks a SelfBot chat |
| The editor and the window | the REAL `App` over a scratch share, the editor and the System Prompts window opened and screenshotted | the Prompt box fits on the row and shows the page's prompt; the window lists Default and the named prompts with who uses each |
| The suite | `python -m unittest discover -s tests -t .` | 3,039 tests pass (136 modules) |
| ruff | `ruff check MyAgent.py myagent/` | 44 findings, all E402 — the baseline's 43 plus `MyAgent.py`'s import of the new mixin, the same finding as its 40 other imports |

Tests: `tests/test_agent_prompts.py` (62 — the files in temp folders, the earlier texts, every action and refusal of the tool, the run hook, the REAL
`stream_worker` for what each call is sent, `manage_instructions`, the editor's box and the window on
real widgets, the wiring); `tests/test_instruction_settings.py` now pins four settings where it
pinned three.

## Not run

- **Nobody has pressed the buttons.** The window's New / Edit / Copy / Delete were driven by tests on
  real widgets with the name prompt and the text dialog stubbed, and looked at in a screenshot; no
  person has written a prompt in it yet.
- **The tool from Claude Code.** The MCP server offers it (104 tools); it was not called through a session — this one's server was started before the change.
- **The other five providers.** The live runs were Anthropic's. The named text reaches every
  provider's caller through the same `_build_system_prompt()`, which is why one was run.
- **A prompt together with a memory**, live. The order — prompt, skills, memory — is pinned by a
  test of where the hooks are called.
- **macOS**, and a second machine picking a prompt up through OneDrive.

## Where the contracts are

`docs/claude/myagent/stores-and-chats.md` (**An instruction's own system prompt**),
`docs/claude/myagent/ui-and-windows.md` (the box and the window), `docs/claude/myagent/providers.md`
(**System prompt fixed per run** — where the named text is read), the README's
**System prompts** section and keyboard tables, `MyAgent_Keyboard_Reference.txt` section 8b.
