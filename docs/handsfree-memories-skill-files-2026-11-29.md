# Hands-free, Memories and the skill Files window — brought over from the robot (2026-11-29)

The `robot` repository holds a terminal port of MyAgent for a Raspberry Pi. Three things were built
there first — a **Hands-free** way of answering, **Memories** that carry from one run to the next, and
a **Files** view of a skill's bundled files — and the request of 2026-11-29 was to wire them
"analogously" into MyAgent, with persistence and the Meta tool set done properly.

This is what was built, where it differs from the robot and why, what was verified and how, and what
has not been run. The contracts live in `docs/claude/myagent/` (pointers at the end); this file is the
day's record.

## In one page

| | In the robot | In MyAgent |
|---|---|---|
| **Memory** | an instruction's `memory` / `memory_name`; files in the data folder; one fixed model remembers | the same two keys and the same files, in `<OneDrive>/MyAppShare/memory/`; the remembering model follows the run's provider; a per-machine note of runs still owed; a lock so two runs ending together cannot undo each other |
| **`manage_memories`** | `list` / `read` / `remember` / `edit` / `copy` — no `delete`, no `roll_back` | the same five, as the fifth Meta tool; offered to Claude Code by the MCP server too |
| **Memories window** | Edit / Copy / Roll back / Delete | the same, a Tk window opened from the Instruction Editor |
| **Hands-free** | a box on the main window, kept in the session's state file | a setting of the **instruction** (a box beside Announce in the editor), because here a question can be "approve this payment?" |
| **Spoken end word** | says goodbye; a spoken "bye" also powers the Pi off | says goodbye. No "bye", no power-off: this is a PC |
| **Skill Files** | a Files button and a pick-then-show dialog | a Files button (`Files (3)`) and one window: the list beside the text |

New modules: `myagent/memory.py` (files, wording, the tool — pure), `myagent/memory_mixin.py` (the
28th mixin: the run hooks, the remembering call, the editor's Memory box, the Memories window),
`myagent/handsfree.py` (the segmenter — pure), `myagent/instruction_settings.py` (the three new
per-instruction keys as one table). Changed: `voice_mixin.py` (the ear), `safety_mixin.py` (the
dialog), `streaming_mixin.py` (the two hooks, the cost, the tool's dispatch), `skills_mixin.py` (the
Files dialog), `instructions_mixin.py` / `state_mixin.py` (the settings' journey),
`anthropic_mixin.py` (the memory behind the cache marker), `chat_mixin.py`, `speech.py`,
`constants.py`, `datapaths.py`, `MyAgent.py`, `claude_code_mcp/server.py`.

## Memory

### What it is

A run sees nothing of the runs before it. With a memory chosen for an instruction, three things
change that:

- **Falling asleep.** When the run ends, one separate model call reads the conversation, rewrites a
  small memory text whole and adds a few lines to a diary.
- **Waking up.** When the next such run starts, the memory, the newest seven diary entries and the
  time that has passed are put at the end of its system prompt.
- **Making up for a run that was cut off.** A run is noted when it begins. If it never got to
  remember (MyAgent was closed or killed, the computer restarted), the next run with that memory on
  that machine remembers it first, from its saved chat file.

There can be several memories. An instruction names the one it uses: no name is the **shared**
memory, a name is one of its own, and instructions that give the same name share it. A memory needs
no creating — its files appear the first time a conversation is remembered.

### The files

`<OneDrive>/MyAppShare/memory/` (`datapaths.resolve_memory_dir`; the repo-root `memory/`, gitignored,
on a machine without OneDrive). The shared memory's files are in the folder itself, a named memory's
in a folder inside it:

| File | What it holds |
|---|---|
| `memory.md` | the memory: plain text, rewritten whole each time, cut at 40,000 characters (the model is asked for under 3,000 words); 80,000 and 6,000 since 2026-12-06 |
| `diary.md` | one entry per conversation under a `## start to end` line; only ever added to |
| `state.json` | `last_awake` |
| `versions/memory_<stamp>.md` | the text as it was before each change — the newest 30 |
| `pending_<machine>.json` | the runs this machine has noted and not yet remembered; removed when there are none |
| `writing_<machine>.lock` | held while a run of this machine reads and rewrites the memory |
| `settings.json` (top folder, optional) | `{"models": {"Anthropic": "<id>"}}`, or the robot's `{"model": "<id>"}` |

The first four are the robot's, name for name, so a memory folder can be copied between the two
programs. The last three are where MyAgent differs:

- **`pending_<machine>.json`, not a list in `state.json`.** The folder is in OneDrive. Whether a noted
  run's process is still alive is a question only the machine that ran it can answer, and a file one
  machine writes alone is never a sync conflict.
- **The lock.** Remembering reads the memory, asks a model and writes the answer back — many seconds.
  Runs of one machine can end together (a parent's `run_instruction` children, a second window), and
  the later write would silently undo the earlier one. A writer holds the lock meanwhile; a second
  run waits up to 180 s, the tool up to 90 s, the Memories window not at all (it says the memory is
  being written). A lock older than 15 minutes was left by a dead process and is taken over. It is
  per machine for the same reason as the pending note — two machines are not protected from each
  other, which would need a lock a sync client cannot give.

### Where it enters the prompt

`stream_worker` freezes the system prompt once per run (`_freeze_system_prompt`). Right after that
freeze `_memory_wake` appends the memory block to the frozen text. Every provider's caller reads
that one text through `_build_system_prompt`, so all six send it, and none of the four prompt methods
SelfBot pins byte for byte was touched. It is appended once, so it is as fixed for the run as the
rest — `manage_memories` changes the files, never the run's prompt, and its replies say so.

**Anthropic sends it as a second system block, behind the cache marker.** The block states the time,
so it changes with every run. Inside the one cached block it would make each run write the whole
header — every tool schema and the system prompt — to the cache again. Behind the marker
(`_anthropic_cache_system(text, tail)`, `_anthropic_system`), the next run still reads the tools and
the shared prompt at a tenth of the price. Measured in the smoke run below: the second run's first
call read 10,342 tokens from the cache and wrote 771.

### The remembering call

One call, no tools: the system prompt is `memory.KEEPER` (the instruction's own text inside it), the
user message the old memory, the newest diary entries and the transcript. The reply must hold
`<memory>…</memory>` and `<diary>…</diary>`; anything else is a failure and writes nothing. (Since
2026-12-27 an EMPTY memory block beside a diary entry is "nothing to keep" and no failure, and a
memory's text is written only where a conversation changed it:
`docs/remembering-model-sonnet-5-6-2026-12-27.md`.)

- **Which model.** Anthropic: `claude-sonnet-5-5`, whatever the run is on (`MEMORY_KEEPER_MODELS` —
  the robot's choice: judging what matters is worth a capable model, and it runs once;
  `claude-sonnet-5-6` since 2026-12-27, at the user's request). The memory
  folder's `settings.json` overrules it. If that model cannot be called, the run's own model
  remembers instead. **Every other provider remembers on the run's own model with the run's own
  parameters** — the request shape each provider's builder is already known to get right for that
  model (`_openai_model_params`, `_xai_model_params`, `_gemini_thinking_kwargs`, `_kimi_model_params`,
  the Ollama request builder).
- **The Anthropic shape.** Streamed (the SDK refuses a long non-streamed call, and a stream can be
  given up), `max_tokens` 16,000, adaptive thinking at effort `low` where the model takes the
  adaptive form; if the API refuses that shape, the bare request is sent — which every model
  accepts.
- **The transcript** is made from the run's message history, not from the output pane: what the
  person said (`you> `), what the agent said and asked (`agent> `, `agent asks> `), and in square
  brackets, clipped, which tools it used and what came back. A reply that was spoken is marked
  `(heard)`. What the program itself wrote where a reply would stand — the dialog dismissed, the
  empty reply and `exit` that stop a run, STOP before a tool ran — is a note, not something the person
  said.
- **Whether it is worth a call.** Yes if the person replied at least once (an end word is no reply)
  or the agent used a tool. A run with only its own task in it is settled without a call.
- **When it is skipped.** MyAgent closing (the close must not wait on a model — the note stays, the
  close saves the chat, the next run remembers it); STOP pressed while it remembers. A run that was
  itself ended by STOP is remembered all the same.
- **A failure** is a warning in the pane and leaves the note: the next run with that memory tries
  again. It can never stop the end of a run — the cost line, the model restore and the prompt thaw
  follow regardless.

### What it costs, and where that is recorded

The call's tokens and cost join the run's own figures, so the run's cost-log line is what the run
cost: the totals include it, and the 13th field (the per-model split) carries it under the model
that remembered. CALLS stays the agent's own count. The pane shows `Remembering this
conversation...`, `Remembered, by <model>.` and a cost line (with Activity on).

### The tool: `manage_memories`

The fifth Meta tool, between `manage_skills` and `run_instruction`. `list` (the memories, who uses
each, which is this run's), `read` (text and diary as they are on disk now), `remember` (one or two
sentences added under "Asked to remember" at once — for "please remember…", so it is kept even if
the run is cut off), `edit` (the whole text replaced — for "forget that"; read first), `copy`. With no
`name` it is the memory the run woke with; `"shared"` is the word for the shared one.

**No `delete` and no `roll_back`**, as in the robot and for its reason: with Hands-free on the
program hears whoever speaks, and a deleted memory cannot be had back. Both are in the Memories
window. Not parallel-safe (it writes). `NOT_FOR_SELFBOT` in the parity test: SelfBot has no
instructions.

`manage_instructions` reads and sets `hands_free`, `memory` and `memory_name`; a bad name is refused
before anything is written, and `"shared"` as a name means the shared memory.

### In the Instruction Editor

On the row of Notes / Auto-send / Announce: a **Hands-free** box (Alt+H) and a **Memory** box
(Alt+Y) — Off, shared, each memory there is (on disk, named by an instruction, or the live one), and
"New name…". On the button row, right of Safety: **Memories** (Alt+G — not W: on the Mac the letters are
Cmd+letter, and Cmd+W closes the window).

**The Memories window**: every memory, the instructions that use the one selected, its size, when it
was last awake, the diary's length, the earlier states kept, and its text with the diary under it.
**Edit** (the text; the diary is a record and is not edited), **Copy**, **Roll back** (the earlier
states, newest first, each shown before it is chosen), **Delete** (asks, names the instructions that
would start again with nothing, default No). A change to the memory of the run in progress is
refused — the run writes it when it ends, over whatever was done here. A change made by a run or by
the tool shows up in the open window.

### The wording the models are given

Model-facing text, in `myagent/memory.py`: `INTRODUCTION`, `NOTHING_YET` and `RECORDS` in front of
the memory in a run's prompt, `KEEPER` for the model that remembers. They are the robot's, changed
where this program differs:

- the agent is "an AI agent that works and talks with a person through a desktop program", not a
  character with a name, and the instruction's own text stands where the robot's character does;
- the records are named as they are here — one `.txt` per conversation in the chats folder, searched
  with `grep_files`;
- **two rules were added.** *"Never put a password, a PIN, a card or account number, an API key or
  any other secret into the memory or the diary, even where the transcript shows one"* — this program
  logs into banks, and a memory is plain text in a synced folder. And *"A heard line that reads
  plainly is remembered like any other: do not remark that it was spoken"* — added after the first
  live call wrote "this was said by voice, so the name could be slightly misheard" into the memory
  itself; the second call, with the rule, did not.

The owner approved the robot's wording there; these two additions and the adaptations are new and
have been read by nobody but their author. They are the first thing to review.

## Hands-free

With the instruction's **Hands-free** setting on, an Agent Request dialog listens through the
microphone for as long as it waits. What is said, once the speaker pauses for a second and a half,
lands in the reply box and is sent — no key pressed. Typing still works, and so does Mike.

### Why it is per instruction here

In the robot it is a box on the main window: the robot is one thing with one job. MyAgent runs many
instructions, and for some of them an Agent Request is "approve this payment?" — a microphone that
sends whatever it hears must never be the thing that answers that. So it is a setting of the
instruction, off by default, saved and restored exactly as Announce is, and its tool description
says what it is for. It is not used by a run whose requests are relayed (`--relay-dir`: a
Telegram-launched run, a child given `answers`) — that reply is on its way from elsewhere, and
whatever the room said first would be sent in its place.

### How it works

- **`handsfree.Segmenter`** (pure) is fed the sound a tenth of a second at a time. It follows the
  room's own level, takes speech to have started when three of the last four tenths were well above
  it, and to have ended after a second and a half of quiet; it keeps half a second from before the
  start and returns the utterance. Less than three loud tenths was a click. The first second after
  the microphone opens is not looked at. The thresholds are ratios to the room's level, found by
  measurement on the robot's microphone and kept.
- **`_VoiceEar`** (voice_mixin) is not the robot's thread. Every PortAudio call here happens on the
  Tk thread (the voice input's rule: PortAudio's Windows backends initialise COM on whichever thread
  touches them first), so the ear is a 100 ms Tk timer: PortAudio's callback only appends blocks to a
  deque (`_VoiceListener`), the timer cuts them into tenths for the segmenter, and only the
  speech-to-text call runs on a worker thread, its result collected by the next tick. It uses Voice
  Setup's provider, model and microphone — nothing new to configure.
- **It is deaf on purpose** in three situations, the sound dropped with any utterance half heard:
  while the program itself speaks; while the person is typing (a reply being typed is not overtaken
  by the radio); and while a transcript is on its way.
- **The dialog's own words.** `speak()` hands words to the platform and returns, with no word of
  when they end. So the ear is told what is about to be said (`hush`) and hears nothing for
  `speech.speaking_seconds(text)` — measured on SAPI at the announcement rate by rendering to memory
  (nothing was played): 2.0 s for "Please Respond", 2.4 s for "Please Reply to Agent"; the estimate
  is a little over. A reminder that finds somebody talking, or their words being worked out, waits
  for its next turn, as it already did during a dictation.
- **Mike** pressed ends the listening for that dialog — one stream at a time, and a press means "I
  will dictate this one".
- **The status line** beside Mike says which it is: listening, hearing you, working out what you
  said, not listening while you type — or why it is not listening at all (no microphone, no key).
- A sound in which the model finds no words was the room. If it went on longer than the pause after
  it, the room is taken to be that loud from then on, so the same noise does not start another.

### What follows from a reply having been spoken

- The pane's echo is marked: `You: (heard) Hello there.` The model gets the words alone.
- The run keeps the list of spoken replies; the chat file saves it (`heard_replies`), so a run that
  is cut off is remembered with those lines marked too. The remembering model is told to trust a
  heard line less — it can be misheard, and it can be somebody else.
- A spoken end word — `quit`, `stop`, `exit` on its own — ends a Convo conversation as a typed one
  does, and the program says goodbye: shown as the agent's last line and, with Announce on, said
  aloud. A typed end word ends it in silence, as before. A run that closes MyAgent as it ends
  (`exit`, a headless run) waits for the words to finish.

### What was not brought over

- **No power-off.** In the robot a spoken "bye" powers the Pi off. Nothing here powers anything off.
- **No "bye".** `CONVO_END_WORDS` is still `quit` / `exit` / `stop`.
- **No main-window box.** See above.
- **No `speak` tool.** See the next section.

### Talking back — the other half (asked the same day)

The first question after trying it: *the dialog hears me, but the agent still answers in writing —
how does an instruction reply by voice, as the robot's do?*

Hands-free is the hearing half only. In the robot the speaking half is a tool of its own, `speak`
(the text goes to a text-to-speech service, the sound is played, and the tool returns when it has
been played to the end), and its instructions tell the model to use it. MyAgent has no such tool:
it **speaks through the `physical-interface` skill** — that skill's RULE 2 and its speech recipes
(on Windows the Aria voice through `edge-tts` with the local SAPI voice as the fallback; on macOS
`say`). A skill speaks when it is asked to, and the model cannot tell that a reply was *spoken* (it
is given the words alone), so nothing prompts it by itself.

**What to do:** set `physical-interface` to Enabled for the instruction and add this to its text:

> This is a spoken conversation: I talk to you through the microphone, so talk back. Say EVERY
> reply aloud with the physical-interface skill's speech recipe before you end your turn, then give
> the same words as your text reply. Keep replies short and conversational, a sentence or two unless
> I ask for more.

Each reply is then one `run_command` that returns only when the words have been said; the model's
text reply follows, and only then does the Agent Request dialog open and listen. The ear therefore
never hears the agent.

**What was checked** (all of it with the sound off):

| Check | Result |
|---|---|
| The real `App`, in-process, on a scratch share: a copy of a chat instruction of the owner's with that paragraph added, the skill copied in and Enabled, Claude Haiku 5.5 at Medium, Convo on, three replies (to the instruction's opening line and to two scripted questions, then the end word), the shell command recorded instead of run | the speech command on **every** turn, before the text reply, with the reply's own words; the skill's Aria recipe unaltered each time (20 lines, `--volume=+25%`, `Volume = 1.0`, the wait for the end, timeout 60 s); the first turn also ran the skill's platform probe; no other command. 8 model calls for the three turns, US$0.0153 |
| The real Safety check (`_check_command_safety`) on the skill's two speech recipes and its probe, with that instruction's bypass list and with none | all three **safe** — no Confirm dialog comes between a reply and its voice |
| The same check on a reply whose words name a risky command | *"…you would type rm -rf…"* is a **Confirm** (the words are inside a shell command); *"…use Remove-Item…"* passes only where that pattern is unticked |
| `edge-tts` 7.3.1 on the laptop, one short sentence, written to a file and not played | a 17 KB MP3 in 2.7 s |
| The recipe's playback path (WPF `MediaPlayer`) on that file, muted | length known after 0.8 s, 2.86 s played to its end, the command held the shell 3.18 s |

**What it costs, compared with a tool of its own:** one more model call per reply, and the model
writes the 20-line recipe out each time — a few seconds before the voice starts (the recipe's
synthesis alone took 2.7 s for one sentence); an MP3 per reply in the share's `general` folder; and
the Safety patterns read the spoken words. With Announce on, the dialog's "Please Reply to Agent"
follows each spoken reply and the ear waits for it; unticking Announce makes the conversation flow,
and takes the program's spoken goodbye with it.

**Not built:** a `speak` tool for MyAgent like the robot's (the text as data, no shell, no recipe
written out per reply). It was not asked for; the choice it needs first is the voice — the free
Aria voice the skill uses, or the robot's paid one.

## The skill Files window

A skill's folder is the skill: `SKILL.md` may sit beside `references/`, `scripts/`, `tests/` …, and
the `manage_skills` file actions have managed those since 2026-09-25. Until now only a run could see
them. The Skills Manager's Cycle Mode row has a third button, **Files** (Alt+F) — `Files (3)` for a
skill with three — which opens a window listing them with their sizes and showing the text of the
one selected. The text is read through the tool's own `read_file`, so a binary file, a missing one
and the 200,000-byte cut read exactly as a run reads them.

Inspection only: nothing in it writes. It follows the skill the manager shows, closes with it, and
is placed and remembered like the other persisted windows. A skill with no bundled files gets the
robot's sentence instead of an empty window: *"This skill has no bundled files: it is its text
alone."* `manage_skills` itself was not changed — the four file actions were already there.
SelfBot's own Skills Manager was not changed.

## Persistence: where the three settings travel

`hands_free`, `memory`, `memory_name` — the robot's key names. Live they are `hands_free` and
`memory_enabled` (Tk BooleanVars) and `memory_name` (a str). Each earlier per-instruction setting
was written into each of these sites by hand; these three are one table
(`myagent/instruction_settings.py`: `of_entry`, `of_host`, `apply`, `from_params`), so a site carries
all of them or none.

| Site | What happens there |
|---|---|
| Editor SAVE | written into the store entry |
| Editor Apply | live for the session; the state file's snapshot carries them across a relaunch |
| Selecting a page | set from the page at once; the Memory box follows |
| CLEAR | off, off, no name |
| [X] after browsing | the values that were live when the editor opened (or last saved) come back |
| `agent_state*.json` | in the applied-instruction snapshot; restored at launch |
| `-l <name>` launch | taken from the store entry |
| `manage_instructions` | `read` reports them, `create` / `update` set them, checked first |
| MCP server host | both off; it has no memory of its own, and reads and writes memories by name |

Window geometry: two new persisted kinds, `memories` and `skill_files`.

**The Alt letters.** Hands-free is Alt+H, the Memory box Alt+Y, the Memories button Alt+G, the
Skills Manager's Files button Alt+F. On the Mac the letters are Cmd+letter, and macOS owns some of
them: Cmd+W closes a window, which is why Memories is G and not W; Cmd+H hides the application, so
Hands-free — kept on H for the mnemonic — is Cmd+Shift+H there, by the rule the four earlier owned
letters (A, C, M, V) already follow. That last one is unmeasured, like everything else on the Mac.

## Also brought up to date

- **The `myagent-control-surface` skill** (the OneDrive skill a run reads to operate MyAgent without
  its window): a row and a paragraph for `manage_memories`, the three new instruction fields, the
  memory folder, and "deleting a memory and rolling one back are the human's" beside the Safety
  dialog's rule. Edited by the documented route for a skill other processes hold in memory: every
  `SKILL.md` checked to be in the serializer's form and none newer than the running MCP server, a
  backup in `<MyAppShare>/skills_backups/20261129_memories/`, the running MyAgent closed first, the
  file written with its CRLF line endings kept, then the same body sent through the session's own
  `manage_skills` — after which the file's SHA-256 was unchanged, which is the proof that the
  server's copy equals the file. No other file in the tree changed.
- **The MCP server for Claude Code** offers `manage_memories` (103 tools; counted on a fresh `Host`,
  and the tool called through the server's own dispatcher in a scratch share). It has no memory of
  its own, so a call names one. A server already running keeps its old catalogue until it is
  reconnected.
- **`MyAgent_Keyboard_Reference.txt`**: the editor's three keys, the Skills Manager's Files key, two
  lettered sections (8a the Memories window, 10a the Files window — lettered so that no existing
  section number moves), the Agent Request dialog's no-key reply, and H among the Mac's shifted
  letters, marked as not yet tried there.
- **The running MyAgent** on the laptop was closed through its own window-close path and started
  again on the new code; the Heartbeat listener and the MCP server were left running.

## Verification

**The suite**: 2,950 tests in 133 modules, all passing (11 skipped as before); `ruff check MyAgent.py
myagent/` at 43 findings, all E402 — one more than before, the new mixin's import in `MyAgent.py`,
where every import is one. New test modules:

| Module | Tests | What it drives |
|---|---|---|
| `tests/test_memory.py` | 94 | the files, the lock, the wording, the transcript, the tool, the command line — temp folders |
| `tests/test_memory_mixin.py` | 82 | waking, falling asleep, cut-off runs, the real `stream_worker` and its cost-log line, the call per provider over fake clients, the cache split on the real Anthropic caller, the Memory box and the Memories window on real widgets |
| `tests/test_handsfree.py` | 52 | the segmenter on synthetic sound, the listener and the ear over fakes, the real voice row and the real Agent Request dialog with a fake microphone, the reminders, the goodbye |
| `tests/test_instruction_settings.py` | 27 | the table, the tool, the editor paths, the state file and the `-l` launch |
| `tests/test_skill_files.py` | 17 | the real Skills Manager and Files dialog over a temp skills tree |

Eight existing test modules changed, each because it pins a table or a line this change extends: the
Meta tool list (`test_surface`), the geometry kinds (`test_geometry`), the buttons on the Cycle Mode
row (`test_skill_description`), SelfBot's "tools it does not offer" (`test_selfbot_tool_parity`), the
close line in `stream_worker` (`test_convo_exit`), the Skills Manager's "no plain Listbox" scan, now
scoped to the manager itself (`test_list_title_band`), and the two source scans of the dialog in
`test_voice` and `test_speech` — its local `hands_free`, which meant "Auto-send is on, focus Mike",
is now `mike_first`, and the reminders are armed with the dialog's ear.

**Do the tests bite?** Twenty-six safeguards of this change were disabled one at a time in a copy of the
package — a relayed run that listens, a bad memory name falling back to the shared memory, closing
that waits on the model, no lock, STOP ignored, the cost left off the total, a remembering failure
that stops the end of a run, the ear hearing the program's own words or listening while the person
types, a reminder talking over the person, a typed end word getting the spoken goodbye, the tool
accepting `delete`, the memory back inside the cached block, the Files window reading files its own
way, and more — and the new test modules run against each. The first pass caught 23; the three it
missed were gaps in the tests, not in the code (a restart path of the ear that nothing drove, and two
segmenter tests whose synthetic sound could not tell the guard was gone), and were closed. 26 of 26.

**Real calls and real hardware** (2026-11-29, the laptop):

| Check | Result |
|---|---|
| One remembering call through `_memory_ask` into a temp folder, twice (a made-up conversation) | `claude-sonnet-5-5` accepted the request; memory and diary written, the note settled. US$0.0044 and US$0.0040 |
| Two headless runs of a temporary instruction with a memory, in a scratch share (`MYAGENT_DATA_DIR`), Haiku 5.5 | Run 1 (a `glob_files` call) was remembered; its cost-log line: US$0.0063, split `claude-haiku-5-5 … \| claude-sonnet-5-5,0.004802,1396,201,0,0`. Run 2, told to use no tool, said what run 1 had done — from memory alone — US$0.0002, cache read 10,342 / write 771 |
| The ear on the real microphone for 6 s, the transcriber stubbed out — nothing uploaded | opened at 16 kHz through the ear's own path and released cleanly; the room idled at RMS 55 (max 217) against a speech-start threshold of 340; no false start |
| The MCP server's catalogue counted on a fresh host, and `manage_memories` called through its dispatcher (scratch share) | 103 tools; `list`, `remember` and a nameless `read` answered as designed |
| Every new or changed window rendered on a stub app over made-up data and looked at | the editor's row, the Memories window, the Skills Manager's `Files (3)`, the Files window, the Agent Request dialog listening. One fault found and fixed: the Memories window's second line was cut off instead of wrapping |

The user's instructions, memories, chats, cost log and running MyAgent were not touched by any of it.

## Not run — the open list

1. **Nobody has spoken to it.** The ear, the segmenter's thresholds on this microphone, and the
   speech-to-text round trip were exercised with synthetic sound and with a real but silent room —
   never with a real voice. First thing to try: an instruction with Convo and Hands-free on.
2. **The remembering call on OpenAI, Google, xAI, Moonshot and Ollama** has run only against fake
   clients. Each uses its provider's own parameter builder, so the likeliest fault is a parameter the
   non-streamed endpoint takes differently — it would show as "was not put into memory (…)", and the
   run would be remembered at the next start once fixed. (Seen in real use by 2026-12-27 on OpenAI
   and Google: the saved transcripts hold `Remembered, by gpt-6-luna.` twice and `Remembered, by
   gemini-4-helium.` once. xAI, Moonshot and Ollama still not.)
3. **macOS.** Nothing here was run on the Mac: the Memories window and the Files window (Tk on
   Aqua), the ear (the microphone permission belongs to the launching process), `say` and its timing
   (`speaking_seconds` was measured on SAPI only).
4. **The wording** — the two added rules and the adaptations — has been read by its author only.
5. **A long-lived memory.** The 3,000-word budget and what the remembering model lets go of first
   were not exercised beyond two short runs. (The budget is 6,000 words since 2026-12-06, the cut
   80,000 characters; still not exercised.)
6. **Two machines ending runs on one memory at the same moment** are not protected from each other
   (the lock is per machine). OneDrive would keep both files as a conflict fork; nothing here heals
   a forked `memory.md`.
7. **A reply spoken aloud in a Hands-free conversation.** "Talking back" above was checked with the
   sound off: the model issues the speech command every turn, the command passes the Safety check,
   the voice file is made and the player plays it — but the whole of it, heard, with the dialog
   listening afterwards, has not been run. Only Claude Haiku 5.5 was tried; the desktop and the Mac
   were not.

## Where the contracts are

- `docs/claude/myagent/stores-and-chats.md` — Memory; the skill Files window
- `docs/claude/myagent/agent-request-voice-upgrade.md` — Hands-free
- `docs/claude/myagent/loop-and-tools.md` — the run hooks; `manage_memories`
- `docs/claude/myagent/ui-and-windows.md` — the editor's row, the Memories window, the geometry kinds
- `docs/claude/myagent/providers.md` — the system prompt's second block
- `docs/claude/myagent/cost-tracking.md` — the remembering call on the run's line
