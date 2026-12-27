# The remembering model on Anthropic is Claude Sonnet 5.6 (2026-12-27)

A run of an instruction with a memory makes one more model call as it ends: the call that rewrites
the memory and adds a diary entry. On 2026-12-27 the user asked which models make that call, where
that is decided and whether its cost is in the API cost log — and then for one change:

> change the remembering for Anthropic models to be claude-sonnet-5.6 (it is better than 5.5 AND
> not more expensive!)

The change itself is one constant. Checking it against the real API found that the program refused
the answer Sonnet 5.6 gives for a memory that is still empty, so the day also changed how a reply
is read and when a memory's text is written. This is the record of both, with what was measured.

## Which model remembers, and where that is decided

| The run is on | The remembering is done by | The call's settings |
|---|---|---|
| Anthropic, any model | `claude-sonnet-5-6` (`claude-sonnet-5-5` until this day); the run's own model if that call raises an error | no tools, adaptive thinking at low effort, at most 32,000 output tokens, never fast mode |
| OpenAI, xAI, Google, Moonshot, Ollama | the run's own model — the one it ENDED on, so the target of a Model upgrade | the run's own reasoning or thinking settings, through that provider's parameter builder |

Reading is separate: the memory is appended to the run's system prompt, so the run's own model
reads it on every call, as ordinary input. SelfBot has no Memories feature and makes no such call.

For an Anthropic run, `MemoryMixin._memory_keeper_model` takes the first of these that names a
model:

1. `<OneDrive>/MyAppShare/memory/settings.json` — `{"models": {"Anthropic": "<model id>"}}` (the
   robot's `{"model": "<id>"}` is read too). Read at every remembering call, so it needs no
   restart; in the share, so it applies on every machine. **There was no such file on this day.**
2. `constants.MEMORY_KEEPER_MODELS` — `{"Anthropic": "claude-sonnet-5-6"}`.
3. The run's own model, where the model chosen above cannot be called.

The file is honoured for Anthropic alone: the other providers' calls read neither it nor a row
(`tests/test_memory_mixin.py` pins that; the comment over the constant said `"<Provider>"`, and
says what the code does now). Nothing in the Instruction Editor, the Memories
window, Model Setup or the `manage_memories` tool chooses the model: the editor's Memory box
chooses WHICH memory an instruction uses.

## The change that was asked for

`MEMORY_KEEPER_MODELS = {"Anthropic": "claude-sonnet-5-6"}` (`myagent/constants.py`). Sonnet 5.5
had done the remembering since the feature arrived (2026-11-29), as the choice made for the robot
it was built for first. The two models are on one price card — US$2 input, US$10 output, US$2.50
cache write, US$0.10 cache read, a million tokens — so "not more expensive" holds for the card.
What a call costs is the card times the tokens the model writes, and that was measured below.

The request shape did not change and needed no change: Sonnet 5.6 is an adaptive-thinking model
(`_model_supports_thinking`), so the call goes out with `thinking {"type": "adaptive"}` and
`output_config {"effort": "low"}`. Sent live through the real code: one request, accepted, served
as `claude-sonnet-5-6`, priced by the model's own row.

## What the live check found: an answer the program refused

The first end-to-end check was two real headless runs sharing a new memory. The first run's
conversation was a thin one — an automated check: one tool call, one sentence — and it was **not
remembered**, at its own end or when the second run tried to make up for it:

```
⚠ The conversation was not put into memory (the model's reply held no memory). The next run with
this memory tries again.
```

What Sonnet 5.6 had replied, read from eight more calls through the same path:

```
<memory>
</memory>
<diary>
I ran the automated check with nobody at the screen: I called the cost tool once and replied with
the requested sentence. Nothing from this conversation needed adding to my memory.
</diary>
```

That is the remembering prompt's own last rule, kept to the letter — "If nothing in the
conversation is worth keeping, return the old memory unchanged and say so briefly in the diary
entry" — by a model that has no old memory to return. `parse_reply` read an empty block as a failed
call. The check behind that reading is sound (an empty text must never replace a memory), but the
consequence was wrong three times over: the conversation stayed owed and was asked for again at
EVERY later start with that memory; each of those calls was paid for; and none of them reached the
cost log, because a call's usage is returned only when its memory was written. A new memory used
by an instruction whose runs hold little — a scheduled check — would have paid for one more
failing call per run it had ever made, at each start, until some conversation wrote a first line.

Sonnet 5.5 never showed this because it never kept the rule: it always wrote something.

## What was measured

All of it through the real `MemoryMixin` code on a bare host with the real client, in temp folders,
on made-up material. "5.5" was reached through the memory folder's `settings.json`, which checks
that override as well.

**A thin conversation, a memory that is still empty** (the request `_memory_remember` builds for a
run it makes up for; eight calls a model):

| | Sonnet 5.6 | Sonnet 5.5 |
|---|---|---|
| The reply's memory block was empty | 7 of 8 | 0 of 8 |
| Remembered, before the fix | 1 of 8 | 8 of 8 |
| Remembered, with the fix | 8 of 8 — five "nothing new", three wrote 22 to 26 words | not run again |
| Output tokens a call | 128 to 224 (both sets of eight) | 177 to 225 |

The same material sent three times a model with the conversation's end one minute later came back
with a small memory every time, from both models. What tips Sonnet 5.6 one way or the other is not
understood; the fix does not depend on it.

**The same thin conversation, a memory that holds something** (made up: 711 words, two diary
entries):

| | Sonnet 5.6 | Sonnet 5.5 |
|---|---|---|
| The old memory came back to the letter | 6 of 6, and 3 of 3 with the fix | 0 of 3 |
| The memory was changed | never | 3 of 3: 53 to 73 words added about the check itself |
| Output tokens a call | 1,571 to 1,669 | 1,557 to 1,595 |
| Seconds a call | 8.5 to 9.1 | 8.0 to 8.3 |

So a memory that exists is safe with Sonnet 5.6: where a conversation brings nothing, it comes
back unchanged — byte for byte, nine times of nine. Sonnet 5.5 added lines the prompt tells it not
to keep ("the memory is about the people and the work, not about remembering"), which is one way a
memory grows.

**Two made-up conversations in a row** (twelve and ten lines; each model on its own new memory;
one run each, so no more than a first look):

| | Sonnet 5.6 | Sonnet 5.5 |
|---|---|---|
| First conversation | 1,412 in / 621 out, US$0.0090, 5.6 s | 1,412 in / 450 out, US$0.0073, 3.8 s |
| Second conversation | 1,763 in / 891 out, US$0.0124, 6.4 s | 1,795 in / 520 out, US$0.0088, 3.6 s |
| Both | 1,512 output tokens, US$0.0215, 12.0 s | 970 output tokens, US$0.0161, 7.4 s |
| The memory afterwards | 202 words | 205 words |

On that pair Sonnet 5.6 wrote about half as many output tokens again for a memory of the same
size, so each call cost about a third more and took about 60% longer. The card is the same; the
tokens are not. On the thin conversation the two wrote about the same number. The sample is far
too small to say what a real memory will cost: the remembering part of a run's cost-log line will
(below), against US$0.0435 a line before this day.

One thing read off that pair, a reading of one sample and no more: the second conversation said a
loaf "was a success" before the visit it had been promised for. Sonnet 5.6 kept the visit as a plan
and noted that the occasion had not been said; Sonnet 5.5 wrote that the visit had happened.

## The fix

Three places, and no word of the model-facing texts.

- **`memory.parse_reply`** — a reply whose `<memory>` block is empty, beside a diary entry, is
  "nothing to keep": it returns `("", entry)`. So does a block that holds only the words the request
  shows in place of an empty memory (`memory.EMPTY_MEMORY`, `(empty: the agent remembers nothing
  yet)`), which a model returning "the old memory unchanged" might send back: they must never
  become a memory's text. Still a failure: no `<memory>` block at all, and a reply with neither a
  memory nor a diary entry (an entry that is only a heading is none).
- **`Store.write`** — the memory's text is written only where the conversation CHANGED it. An empty
  text leaves the file as it is, whatever it holds: nothing can be blanked from here. The same text
  again leaves it as it is too: no rewrite, and no copy into `versions/`. It returns whether the
  text changed.
- **`MemoryMixin._memory_remember`** — the conversation is settled and its usage returned either
  way (the call was made: it belongs on the run's cost line), and the pane says which it was:
  `Remembered, by claude-sonnet-5-6.` or `Remembered, by claude-sonnet-5-6: nothing new for the
  memory.`

The second point follows from the model, not from the failure. With Sonnet 5.5 every remembered
conversation changed the text, so the 30 earlier states the Memories window's Roll back offers were
30 changes. Sonnet 5.6 returns the old text unchanged whenever a conversation brings nothing, and
`set_memory` copied the file into `versions/` each time: thirty quiet runs would have left thirty
copies of one text and no earlier state at all.

A memory that has a diary and no text was already a state a run can be told: `Store.prompt_block`
shows the diary and leaves out "What you remember". The wake line reads `Memory 'x': 0 words, 1
conversation in the diary.`

## End to end

Three real headless runs of temporary instructions on Claude Haiku 5.5, one memory between them, in
a scratch share (`MYAGENT_DATA_DIR`):

| Run | What it did | The pane | Its cost-log line |
|---|---|---|---|
| 1 | a thin check, on the memory while it was still empty | `Remembered, by claude-sonnet-5-6: nothing new for the memory.` | US$0.0048, split `claude-haiku-5-5,0.001063,6,54,7676,7541\|claude-sonnet-5-6,0.003712,1386,94,0,0` |
| 2 | read a made-up note with `read_file` | `Remembered, by claude-sonnet-5-6.` — a memory of 41 words | US$0.0062, `…\|claude-sonnet-5-6,0.005068,1629,181,0,0` |
| 3 | asked for what the note said, every file tool blocked | answered from memory alone; `… nothing new for the memory.` | US$0.0062, `…\|claude-sonnet-5-6,0.005812,1681,245,0,0` |

Each remembering part is its tokens at the model's own row to the last place. After run 1 there
was a diary entry, no `memory.md` and nothing owed; after run 3, three diary entries under three
headings. The fact was put into a TOOL RESULT on purpose: the first attempt had put it into the
instruction's text, which the prompt tells the remembering model a memory does not repeat — so
that attempt could not have passed whatever the code did.

Before the fix, the first attempt's thin run: refused at its end and again at the next run's
start; its line US$0.0013 with no split. Two paid calls, in no log.

## A memory with a diary and no text: the other readers

Until this day a diary could not exist without `memory.md`. Now that is how a new memory starts
whenever its first conversations are thin, so after the commit every reader that the checks above
had not touched was run once on such a memory — in a temp folder, with no model called:

- `memory.names`, `Store.exists` / `words` / `versions`, `Store.copy_to` (the copy gets the diary
  and the time last awake, and no text file), and `request_texts` for the next remembering call;
- the `manage_memories` tool: `list` (for a run with that memory, with the shared one, with none),
  `read` (`(nothing is remembered yet)` between the text's marks, then the diary), `copy`,
  `remember` (a first text, and no earlier state made of the nothing before it) and `edit`;
- the command line, `python -m myagent.memory list` and `show`;
- the Memories window on real widgets: its list, its facts line (`0 words. … In the diary: 1
  conversation. Earlier states: 0.`), its text (`(nothing is remembered yet)` over the diary), and
  its four buttons — Roll back says no earlier state has been kept, Copy copies, Edit saves a first
  text, Delete deletes.

Nothing raised, and the memory under test was as it had been afterwards. The check was made by
hand and is not in the suite.

## The cost log: what is on a run's line

Answered the same day, and unchanged by it. `stream_worker`'s `_add_memory_calls` adds each
remembering call to the run's own line before it is written: to the cost, to the four token fields
and to the 13th field, under the model that remembered. CALLS is not incremented.

- **The 13th field shows the remembering apart only where the remembering model is not the run's
  own** — it is written only when more than one model served the run. As the store stood that day
  seven of the 82 saved instructions had Memory on: six on Anthropic (one on Haiku 5.5, four on
  Sonnet 5.5, one on Sonnet 5.6) and one on Google. Until this change the four on Sonnet 5.5 had
  the remembering merged into their one model's totals; from it they show it apart, and the one on
  Sonnet 5.6 is merged instead. A run on another provider is always merged.
- **A run it makes up for is on the NEXT run's line**, under that run's rule for the model — and a
  memory two instructions share can put it on the other instruction's line.
- **In the logs by that day**, where it can be told apart (an Anthropic line on another model with
  a `claude-sonnet-5-5` part that has no cache tokens): 51 lines on the three machines, US$2.22,
  US$0.0435 a line. In the 1,289 saved transcripts: 59 `Remembered, by …` notes — 56 by Sonnet 5.5,
  two by `gpt-6-luna`, one by `gemini-4-helium`, so the remembering call HAS run against OpenAI and
  Google in real use, which the open lists had as not run.

## Decisions that were mine

The request named the model. These came with it, unasked by name; each can be undone in a line or
two.

1. **The reply is read differently at all.** Needed for what was asked: without it the new model
   leaves every thin conversation on a new memory owed, and paid for again at each start.
2. **An empty block means "unchanged" for a memory that holds something too.** Never seen — there
   Sonnet 5.6 returned the text nine times of nine. The other reading, a failure as before, keeps
   the paid retry for that case; nothing can be blanked under either.
3. **The same text again is not written and not copied into `versions/`.**
4. **The pane's second wording**, `… nothing new for the memory.`
5. **The words that stand for an empty memory are read as one** (`EMPTY_MEMORY`). Never seen.
6. **The comment over `MEMORY_KEEPER_MODELS`** says what the code does about `settings.json`.

## Not changed

The remembering prompt and every other model-facing text; the memory's budgets; the call's shape
and its 32,000-token ceiling; the other providers, which remember on the run's own model; the
`settings.json` override; SelfBot. **The `robot` repository** was not touched: its remembering
model is its own, and Sonnet 5.5 there.

## Found and left

- **The robot's `robot/memory.py` has the same reader and writer.** It is not exposed today —
  Sonnet 5.5 never returned an empty block — but it needs this fix BEFORE its remembering model is
  moved to Sonnet 5.6, or to any model that keeps the prompt's last rule.
- **A remembering call that is made and not completed is in no cost log.** `_memory_remember`
  returns the usage only when the conversation was settled. In the saved transcripts by this day:
  eight `it was stopped` (the window closed, or STOP pressed, while the call ran). An Anthropic
  stream is given up part-way; what Anthropic charges for one is not said on its streaming page
  (read 2026-12-27). The other providers' calls cannot be interrupted, so a stop there is noticed
  only after the call has returned, billed in full — read from the code, not seen. At most one call
  each, so well under a dollar in all.
- **What makes Sonnet 5.6 return an empty block or a small memory** for the same thin conversation.

## Open

- **The other machines** remember on Sonnet 5.5, with the earlier reader, until they pull and are
  restarted. The two go together, so nothing breaks in between: a machine on the old reader is on
  the model that never sends it an empty block.
- **A real memory has not been remembered by Sonnet 5.6 yet.** Every check ran on made-up material
  in temp folders and a scratch share; the seven memories in the share were not touched. What a
  remembering costs there, and how long it takes, will be on the next runs' lines.
- **macOS** unrun.
- **The robot's twin**, as above.

## Checks, and what they cost

`tests/test_memory.py` (six new: the reader's two answers and what still fails; a text that is
empty, the same, the same over the cut, and nothing for a memory with nothing yet),
`tests/test_memory_mixin.py` (three new: nothing to keep remembered and logged, an empty reply
against a memory that holds something, the old memory returned unchanged; and the model's name
throughout), `tests/test_claude56_wiring.py` (the default that has moved). The suite: 147 modules,
3,439 tests, 12 skipped on this machine; ruff at its baseline of 44.

Live, on the laptop: 52 remembering calls and 10 calls of the Haiku runs, about US$0.47 in all.
None of it is in a real cost log — a bare host writes none, and the headless runs wrote to the
scratch share's.

## Where the contracts are

- `docs/claude/myagent/stores-and-chats.md` — Memory; the remembering model and a conversation that
  changes nothing
- `docs/claude/myagent/cost-tracking.md` — the remembering call on the run's line
- `.claude/rules/CLAUDE_MYAGENT.md` — the Memory rule
