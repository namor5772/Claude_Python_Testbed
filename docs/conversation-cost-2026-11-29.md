# `conversation_cost` — a run, and a chat, can say what it has cost (2026-11-29)

The request: "I would like an Instruction running in MyAgent be able to self report the current
cumulative conversation cost. Is that a skill or code?" The `robot` repository's terminal port of
MyAgent already had a tool for it, `conversation_cost`. It was brought over the same day, then given
the robot's speech estimate, then added to SelfBot, then narrowed in SelfBot to the current chat.

This is what was built, why it is code and not a skill, where the two apps differ, what was verified
and how, and what has not been run. The contracts live in `docs/claude/myagent/cost-tracking.md` and
`docs/claude/selfbot/cost-tracking.md`; this file is the day's record.

## In one page

| | MyAgent | SelfBot |
|---|---|---|
| Tool | `conversation_cost`, in `TOOLS` after `user_prompt` | `conversation_cost`, the third entry of SelfBot's own `TOOLS` |
| Offered | to every run, whatever its checkboxes (`blocked_tools` can name it) | always |
| Reports | **this run** | **this chat**, from New Chat or Load |
| Model part | dollars, calls, the four token buckets; `By model:` after an upgrade or a fallback | the same, for the chat |
| Speech part | what was transcribed since the run began | what was transcribed since the chat began |
| Up to | the call that asked; the reply that follows is not in it | the same |
| Not in it | `run_instruction` children, the remembering call at the run's end | earlier chats; a loaded chat's turns from before it was loaded |
| The cost log | unchanged: the run's line, a little higher than the figure reported | unchanged: the whole session's line, on close |

A result reads:

```
The model: $0.0030 for 1 call (1,000 uncached input, 100 output, 0 cache-write and 0 cache-read tokens), the call that asked this included. The reply that follows is not in it yet.
Speech (an estimate; the transcription service bills it separately and it is in no cost log): $0.0090 for 120 seconds of sound in 2 pieces transcribed by gpt-transcribe.
Together so far: about $0.0120.
```

To use it: ask in a reply ("what has this cost so far?"), or write it into an instruction's text
("end your report with what this run cost").

## Why code and not a skill

A skill gives the model instructions; it cannot give it a number the model has no way to read.
MyAgent's running total lives in local variables of `stream_worker` (`total_cost`, the token totals,
`per_model`), and no shell command reaches those. Reading the cost log would not do either: the
run's line is written when the run ENDS. Only a tool can hand the account over mid-run.

## MyAgent

- `stream_worker`'s nested `_note_cost()` copies the account to `self._run_cost_now` at run start
  (so a new run never reports the last run's figure), after every call's accounting and after
  `_add_memory_calls`. `do_conversation_cost` (streaming_mixin) reads the copy.
- A call is priced BEFORE its tools are run. That is why the figure includes the call that asked
  and not the reply that reports it, and why the cost log's line for the run ends a little higher.
- Ollama is reported as free. A model whose calls added tokens and no dollars is named as missing
  from the dollars.
- Left out of the `claude_code_mcp` catalogue (`EXCLUDED_TOOLS`): there is no run behind that
  server. Its tool count stays 103.

## The speech part

MyAgent pays for hearing only. A spoken reply is made on the machine (SAPI, or edge-tts through the
`physical-interface` skill), so the robot's "speaking" half has no counterpart here.

- Every transcription goes through `VoiceMixin._voice_transcribe` — the Mike button, the Hands-free
  ear, the `microphone_listen` tool. On an ANSWERED request it calls `_voice_note_spent`, which
  adds to `_voice_spent`: model → [seconds of sound, pieces], for the program's life. The seconds
  are read from the WAV's own header; a clip that is not a WAV counts as a piece of 0 seconds.
- `_speech_mark()` notes the tally where the counting starts; `_speech_cost_part()` prices what
  came after at `VOICE_PRICING_PER_MIN` — the table behind the dialog's "≈ $0.0004" — one clause
  per transcribing model. Google's transcribers have no row there and are listed as
  `Speech with no known price, so not in the dollars`.
- It stays an estimate and stays out of the cost log (`MyAgent_Pricing.txt`'s note stands).
- **A constraint met on the way:** `tests/test_voice.py`'s IndependenceTests forbids the word
  `voice` anywhere in `streaming_mixin.py`. The first version did the arithmetic there and failed
  it. The arithmetic now lives in voice_mixin, and the loop calls two hooks whose names carry no
  `voice` (`_speech_mark`, `_speech_cost_part`), reached by `getattr`.

## SelfBot

- Its own schema and handler under MyAgent's tool name: MyAgent's wording speaks of runs, child
  instructions and remembering, none of which a chat has. The parity test no longer lists the name
  under `NOT_FOR_SELFBOT`.
- SelfBot's account is the PROCESS's (`_session_cost` and its companions): one line in the cost
  log, written on close, and New Chat does not reset it. The first version therefore reported the
  whole session. The user's ruling the same day: **"make it report only the current chat
  cumulatively."**
- So the account is left alone and the chat's part is a difference. `App._chat_cost_mark()` copies
  the account to `_chat_cost_base` and calls `_speech_mark()`; it is called by `_new_chat` and
  `_load_chat`. With no mark the chat is the program's first and the difference is the whole
  account.
- A loaded chat's earlier turns were paid for in another session, and the chat file does not hold
  their cost. For a loaded chat the figure is "since it was loaded", and both the description and
  the result say so.
- The per-model split is a difference too: a model that served only earlier chats drops out.
- The pane's own running "total" after each call is still the whole session, so after a New Chat
  it reads higher than the tool's figure. That is expected.

## What was verified, and how

| Check | How | Result |
|---|---|---|
| MyAgent, a real run | headless `claude-haiku-5-5` child against a scratch share (`MYAGENT_DATA_DIR`), told to run a command and then report its cost; three times, once per stage | quoted `$0.0014 for 1 call`, `Speech: nothing was transcribed in this run.`, `Together so far: about $0.0014.`; its log line `0.0016` for 2 calls |
| SelfBot, the real loop | `stream_worker` in-process on a bare `App` with the real Anthropic client and `claude-haiku-5-5`, no window | called the tool and quoted all three lines |
| SelfBot, two chats in one session | the same, with a first chat of $0.00096 and `_chat_cost_mark()` before the second | the second chat reported `$0.0001 for 1 call`; the session by then 3 calls, $0.0013 |
| The suite | `python -m unittest discover -s tests -t .` | 2,977 tests pass (135 modules); 27 are the two new modules' |
| ruff | `ruff check MyAgent.py myagent/` | the 43-finding E402 baseline, nothing new |

**Tried by the user, in the SelfBot window opened at the end of the session:** New Chat (the
figure starts again) and dictation with the Mike button (the speech line carries it) — "both
work".

Tests: `tests/test_conversation_cost.py` (16 — the REAL `stream_worker` on the cost-log hosts, the
REAL `_voice_transcribe` with its service stubbed) and `tests/test_selfbot_conversation_cost.py`
(11 — SelfBot's REAL `stream_worker` on the parity module's fake client, and the tool on a bare App).

## Not run

- **Speech in a MyAgent run.** The user dictated in SelfBot and asked (below), which exercises
  the shared tally and estimate; nobody has spoken to a MyAgent RUN and then asked — the Mike
  button in an Agent Request, Hands-free, `microphone_listen` — where the per-run mark is the
  part still seen only by tests.
- **SelfBot's Load button.** Unpressed in any live check; a test confirms `_load_chat` takes the
  mark.
- **The other five providers.** MyAgent's live runs were Anthropic's; the account is the loop's own
  and provider-neutral, and the Ollama and unpriced paths are unit-tested.
- **macOS.** Nothing here is platform-specific, and nothing was run there.

## Commits

`eeb7923` the MyAgent tool · `71a4560` the speech estimate · `1e97e5c` SelfBot · `b367d7c` SelfBot
reports the current chat.
