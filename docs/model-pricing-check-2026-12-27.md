# Pricing check of the recently added models — 2026-12-27

Asked for as "integrate the pricing data correctly for any recently updated
models used in MyAgent, so that running them will accurately reflect the
cost in the API cost log", then "check all recently added models". Done
from the laptop with the real keys. The last full pricing audit was
`docs/model-pricing-audit-2026-12-04.md`; GPT-6.3 Astra was priced on
2026-12-21 and Claude Opus 5.6 / Sonnet 5.6 on 2026-12-22.

## In one page

| | Before | After |
|---|---|---|
| Gemini Helium (GA 2026-12-18), in the picker under two ids | no price row: no cost shown, the run not logged | `gemini-helium` and `gemini-4-helium` each have a row, $1.50 / $7.50, cached $0.075 |
| `gemini-helium`'s Thinking control | none: every call sent with no thinking setting, the model at its default, High | the control its alias already had |
| `kimi-k3.2-flash`, on Moonshot's card, not served yet | would price by the `kimi-k3` row, 10x over, without a warning | its own rows in the three Kimi tables |
| `MyAgent_Models_Settings_Costs.txt` | no block for `claude-opus-5-6` or `claude-sonnet-5-6` | both added |
| Every other model, new or old | — | re-read and unchanged: 527 published rates across 92 model ids equal what MyAgent prices a call at |

One thing is **due and not built**: from 2027-01-12 Google bills cache
writes on the Gemini 4 models. See Open.

## The recently added models, one by one

"Recently added" is taken as everything the five providers released since
the 2026-11-02 audit that a MyAgent run can use.

| Model | Released | Row since | Row (input / output / cached / cache write, per MTok) | Checked today |
|---|---|---|---|---|
| `gemini-helium` | 2026-12-18 | **2026-12-27** | $1.50 / $7.50 / $0.075 | card, live probe, a real run |
| `gemini-4-helium` (its alias) | 2026-12-18 | **2026-12-27** | the same | card, live probe, a real run |
| `claude-opus-5-6` | 2026-12-21 | 2026-12-22 | $4 / $20 / $0.20 / $5 | card; prices by its own row; its fast row $8 / $40 |
| `claude-sonnet-5-6` | 2026-12-21 | 2026-12-22 | $2 / $10 / $0.10 / $2.50 | card; prices by its own row |
| `gpt-6.3-astra` | 2026-12-11 | 2026-12-21 | $8 / $40 / $0.40 / $10; > 272K: $16 / $60 / $0.80 / $20 | card, both context lengths |
| `gpt-6.3-astra-healthcare`, `gpt-6.1-terra-healthcare`, `gpt-6-luna-healthcare` | 2026-12-11 | by their base rows | their base model's card | card, both context lengths |
| `gpt-6.2-astra`, `gpt-6.2-sol` and their Healthcare configurations | 2026-11-17 / 24 | 2026-12-04 | $8 / $40 / $0.40 / $10 and $2 / $10 / $0.10 / $2.50 | card, both context lengths |
| `gpt-6-astra-healthcare`, `gpt-6.1-sol-healthcare` | 2026-11-24 | 2026-12-04 | no cache-write price: rows of their own | card |
| `gemini-4-carbon`, `-neon`, `-hydrogen` | 2026-11-10 / 18 / 12 | 2026-12-04 | $4 / $20 / $0.20, $3 / $15 / $0.15, $1.50 / $7.50 / $0.075 | card, live probe |
| `claude-fable-5-2` | 2026-11-09 | 2026-11-10 | $8 / $40 / $0.20 / $10; fast $16 / $80 | card |
| `kimi-k3.2-flash` | on the card, **not served** | **2026-12-27** | $0.30 / $1.20 / $0.006; 5-minute write $0.30 | card only: no call can be made |

xAI has added no model since `grok-4.7` (2026-09). The listings also show
`gpt-live-1.2` (a realtime voice model) and Google's live, transcribe,
image and music models of December: none can run MyAgent's loop and none
reaches a picker. OpenAI's Cyber, Rosalind and Law configurations are on
its card and are not served to this key.

## Method

1. **Every provider's live listing through MyAgent's own fetchers** on a
   bare host, and the price lookup for every served id: what each picker
   offers, which row prices it, what is unpriced. This is what named the two
   Helium ids.
2. **The rate cards, each saved whole and compared by script**, not by eye:
   Anthropic's pricing page (the model table, the fast table, the
   web-search fee), OpenAI's (the Standard table at both context lengths and
   the specialised-configuration table), Google's (the Standard tab of every
   text model, with the dated Flash prices on both sides of New Year and
   3.1 Pro above 200K), xAI's docs table and the listing's own price fields,
   Moonshot's client-rendered table. For each published rate the script asks
   MyAgent's lookup what it prices that model at.
3. **The deprecation pages**, each saved whole and read by script for
   every picker and priced id — Google's tables row by row, OpenAI's 159
   table rows by the deprecated-models column, Anthropic's status table —
   with Google's and OpenAI's release notes and Moonshot's model list back
   to the last read.
4. **Live probes, tiny**: which model answers each priced Gemini id and each
   alias (`modelVersion`), Helium's thinking settings under both ids, its
   usage object with a cache hit.
5. **Real headless MyAgent runs** on a scratch share, on the committed code
   and on the new tables: the cost line and the cost-log line.

## Findings

### Gemini Helium had no price row, under either of its ids

Google released Gemini Helium on 2026-12-18 as Hydrogen's successor, at
Hydrogen's card: **$1.50 input, $7.50 output, $0.075 cached** per million
tokens, one rate at every prompt length, implicit caching only. MyAgent's
picker is the live listing, so the model was offered from that day — and
with no row it showed no cost and its runs were not written to the cost log.
That is the design (there is deliberately no `gemini-4` family row: an
unknown id is unpriced and says so, never priced at a neighbour's rate), and
it is how this was found: a real run that morning opened with "⚠
gemini-4-helium has no row in the Google pricing table".

The model has **two ids**, and each needed a row:

- `gemini-helium` is the id on every docs page — the pricing page, the
  release notes, the deprecations table, the model page. It has no "4" in
  it: the first Gemini 4 tier outside the `gemini-4` prefix.
- `gemini-4-helium` is in the listing and on no docs page. It is an alias:
  every call to it answered with `modelVersion` `gemini-helium`, and its
  first call read the cache `gemini-helium` had just written (6,279 of
  8,336 prompt tokens).

Neither id is a prefix of the other, so one row cannot cover both. The
alias's row is like the `-latest` rows: it holds its target's rate and is to
be re-probed when a tier ships.

One saved instruction pinned the alias — an id that is on no docs page, and
so can leave the listing without a notice. It was reported and left; the
user then asked for it to be changed, and the same day it was re-pointed to
`gemini-helium`, the id Google documents. Two files, with MyAgent closed,
each checked to differ from what it was by those values alone:

- **The shared instruction store**: the entry's `model`. Written by the
  app's own store writer, which reproduces the file byte for byte, so the
  one value is all that changed. Its thinking settings and its upgrade model
  are as they were.
- **The laptop's `agent_state.json`**: `last_model` and the `model` of the
  last-applied snapshot. A GUI launch restores that snapshot in preference
  to the store, so with the store alone changed the next START on that
  machine would still have run the alias; only a `-l` launch reads the
  store. The other machines' snapshots are theirs and were not touched.

The instruction was not run to check it: it is a real bank reconciliation.
Its model settings — Thinking at medium, temperature 0 — are covered by the
checks above: `gemini-helium` went through MyAgent at High and with Thinking
off, its alias at Medium, and Medium was accepted under both ids in the
probes.

### `gemini-helium` had no Thinking control

This is beyond the pricing request: a decision made here, reported as
unrequested, and kept by the user the same day. MyAgent
decides whether a Gemini model gets the Thinking checkbox, and a thinking
setting on the wire, by a list of prefixes. `gemini-4-helium` was under
`gemini-4`; `gemini-helium` was under none. So the documented id ran with no
control and no setting, and Helium's default is High. Measured on a one-word
lookup over an 8,336-token prompt:

| Setting sent | Thinking tokens |
|---|---|
| none (the default, High) | 2,030 |
| `low` | 245 |
| `minimal` | 0, 121, 131, 186 (four runs) |
| `thinking_budget` 0 | 120 |

Thinking tokens are billed at the output rate, so the cost line was right
either way once a row existed — but one model behaved differently by which
of its two names was picked, and the cheaper behaviour was out of reach for
one of them. `gemini-helium` joined `GEMINI_THINKING_PREFIXES`. Both ids
accept `minimal`, `low`, `medium`, `high`, `xhigh` and a budget of 0;
MyAgent sends low / medium / high — and xhigh since that afternoon, below —
and `minimal` for Thinking off, the top of the quiet ladder, where an
unlisted id starts, so Helium needed no seed there. The repository's own contract already said this: `tests/
test_gemini_picker.py` requires every picker id to be thinking-capable and
priced by a row of its own, and both Helium ids fail it on the committed
code once they are in its listing.

### `kimi-k3.2-flash` is priced ahead of its release

Also a decision made here, and kept by the same answer. Moonshot's price
card has a fourth K3 row:
**$0.30 input, $1.20 output, $0.006 cached, $0.30 for a 5-minute cache
write**. The page says the model "isn't available on the Kimi API Platform
yet", and the listing does not serve it, so no run has billed it.

`kimi-k3` is both a model and a prefix of this id. MyAgent's picker takes
every `kimi-k` id the listing serves, so the day Moonshot serves it the
picker shows it — and the longest-prefix lookup would have landed on the
`kimi-k3` row: 10x over on input, 12.5x on output, 50x on a cache hit, with
no warning, because a row did match. That is the fault Claude Opus 5.6 had
on 2026-12-22. The rows are in all three Kimi tables (base, cache hit,
cache write). Price rows only: nothing about the model's request parameters
is known, nothing else is wired, and no call has been made to it.

### Every other rate is unchanged

| Provider | Published rates compared | Checks of which row or card applies | Model ids | Differences |
|---|---|---|---|---|
| OpenAI | 188 | 25 | 25 | none |
| Anthropic | 97 | 20 | 18 | none |
| Google | 162 | 18 | 18 | none |
| xAI | 64 | — | 27 | none |
| Moonshot | 16 | 16 | 4 | none |
| All | 527 | 79 | 92 | none |

A rate is compared once for each condition its card distinguishes: both
context lengths on OpenAI, both sides of New Year for the dated Gemini Flash
prices, Anthropic's fast table and its web-search fee. The second column is
the question a matching number cannot answer: does the id price by a row of
its own, and does its long-context card apply.

Before the change the same script found the two Helium ids with no row, and
`kimi-k3.2-flash` priced by the `kimi-k3` row in all four of its rates.
Fourteen rows on the cards belong to models MyAgent leaves unpriced under
the retirement policy, and ten to configurations this key is not served.

Also re-read, with no change needed:

- **Anthropic**: the Models API lists nothing newer than the two 5.6 ids.
  The deprecations page's status table has all 15 picker ids Active and
  Opus 4.5 alone Deprecated (retires 2027-01-22).
- **OpenAI**: the Healthcare prices still read "promotional ... at least
  through December 31, 2026". The deprecations page names no picker
  model as deprecated; its newest model notices, of 2026-12-01, are a
  realtime and a live voice model.
- **Google**: the Flash promotion still reads "through December 31, 2026",
  and the dated row ends it by itself on 2027-01-01. The three `-latest`
  aliases resolve where their rows say (3.1-pro-preview, 3.8-flash,
  3.5-flash-lite). `gemini-4-argon` now answers as `gemini-4-carbon`, as
  announced. `gemini-3.7-flash` now answers as `gemini-3.8-flash`; its row
  already holds that rate, and the deprecations page says of it what it
  says of 3.5 Flash: "the endpoint is not shutting down and automatically
  routes API requests". Every picker tier on that page — 3.1 Pro Preview,
  3.5 Flash-Lite, 3.6 Flash, 3.8 Flash, Carbon, Neon, Helium, Hydrogen —
  reads "No shutdown date announced" with no replacement named; Hydrogen
  is not deprecated by Helium's release.
- **xAI**: nothing is newer than `grok-4.7`. `grok-latest` is in no
  listing, so it was called once: it still answers as `grok-4.7`, and the
  cost xAI reported for the call is the docs' rates to the digit (106
  uncached and 1,152 cached input tokens, 65 output: $0.001178).
- **Moonshot**: the K2 line is still served and its retirement still reads
  "late December 2026".

### A reference file had missed two models

`MyAgent_Models_Settings_Costs.txt` lists each model's settings beside its
price. It had no block for `claude-opus-5-6` or `claude-sonnet-5-6`, which
were priced and wired on 2026-12-22. Both are added, with Helium and a note
on K3.2 Flash.

## Verified live through MyAgent itself

Headless `-l` runs against a scratch share (`MYAGENT_DATA_DIR`), every tool
toggle off, one `run_command` round trip each, the same task. Every run
completed and answered `SMOKE_OK_2026 DONE`.

On the committed code (a copy of the commit before, in a folder of its own):

| Model | What the run showed |
|---|---|
| `gemini-4-helium` (Medium) | "⚠ gemini-4-helium has no row in the Google pricing table ...", then "⚠ Run NOT written to the API cost log"; no log file written |
| `gemini-helium` (Medium) | the same two warnings for `gemini-helium`; no log file written |

On the new tables:

| Model | Calls | As MyAgent priced it | Logged |
|---|---|---|---|
| `gemini-4-helium` (Medium, temperature 0) | 2 | 3,152 in + 85 out = $0.0054; then 2,221 uncached + 1,045 cached + 47 out = $0.0038 | $0.0091 |
| `gemini-helium` (Thinking off) | 2 | 3,152 in + 78 out = $0.0053; then 2,214 + 1,045 cached + 45 out = $0.0037 | $0.0090 |
| `gemini-helium` (High) | 2 | 3,152 in + 78 out = $0.0053; then 2,214 + 1,045 cached + 47 out = $0.0038 | $0.0091 |

Each logged figure is the row applied by hand to the tokens on its line: the
first, 5,373 x $1.50 + 1,045 x $0.075 + 132 x $7.50 per million = $0.009128.
The Thinking-off run carried the notice "Thinking is off: gemini-helium is
sent thinking_level=minimal" — on the committed code that id was sent no
setting at all. No warning in any of the three. These lines went to the
scratch share's log, not the real one, and the state files in the
repository were unchanged afterwards.

The suite: 3,423 tests pass (147 modules, 12 skipped here), 20 of them new,
all in `tests/test_helium_k32_pricing.py`; four existing modules had cases
added with the tables (the pricing table, the picker's listing, the Gemini
detection table, the quiet ladder's seeds). Run against the committed code,
the new and extended tests fail in 25 places, the picker contract among
them. `ruff check MyAgent.py myagent/`: 44 findings, all E402, the baseline.

After the change the live inventory of step 1 shows a price row for each of
the 68 picker models on the five providers, none priced by a catch-all row,
and a Thinking control for each of Google's 13.

## The run that was not logged, and its line

The saved chats hold one run that used Helium while it had no row:
`gemini-4-helium`, the morning of 2026-12-27 — three calls, and the
remembering call that ends a run with a memory. Its transcript still shows
the tokens (an unpriced call prints them):

| | Prompt | of it a cache hit | Output | On Helium's row |
|---|---|---|---|---|
| Call 1 | 29,069 | — | 589 | $0.048021 |
| Call 2 | 61,635 | 29,070 | 356 | $0.053698 |
| Call 3 | 72,559 | 61,633 | 85 | $0.021649 |
| The remembering call | 7,096 | — | 3,078 | $0.033729 |
| The run | 170,359 | 90,703 | 4,108 | **$0.1571** |

The run wrote nothing to the cost log. Its line was added the same day, when
the user asked for it ("add the cost log line for this morning's run"):

```
2026-12-26 19:57:26Z;Google;gemini-4-helium;0.1571;thinking=medium, temp=0;;<instruction>;3;79656;4108;0;90703;;<chat>
```

It was written by MyAgent's own writer, `_log_api_cost`, on a bare host —
with the provider, model, parameters and time it takes for a line written on
behalf of another run, which is how a run killed from outside gets its line
at the next launch — into the log of the machine that ran it, after a
rehearsal on a copy; every earlier byte of the log is unchanged. Each field
is derived from the run's own record:

- **Cost and tokens**: the four token lines, priced call by call as the
  worker prices them. The remembering call is on the line, as it is for
  every run with a memory; it was made by the run's own model, so there is
  no per-model split.
- **Calls: 3.** The call count is the agent's own; the remembering call is
  not in it. (The first report of this run said four calls: it had counted
  the token lines.)
- **Parameters**: the real summary method on the settings the chat file
  saved, which gives what a scratch run with those settings logged.
- **The time** is when the run's memory was written, 06:57:26 local, the
  moment before its own log call would have fired — handed over as local
  time, which the writer converts to UTC. The chat files were last saved at
  07:00:45, when the window was closed; that is not when the run ended.
- **Working seconds: blank.** The run recorded none, and they exclude any
  wait for the user, which the transcript does not show. By the file times
  the run lasted about 30 seconds.

No marker was added to the line: `unfinished@call` means killed mid-run,
which this run was not. That it was written later is recorded here.

## Decided here, not asked for — and kept

- **`gemini-helium` got its Thinking control** (the prefix). The request
  was for prices.
- **`kimi-k3.2-flash` has price rows before it can be run.**

Both were reported as unrequested, so that each could be kept or reverted.
The user's answer, the same day: "keep the two unrequested choices". They stand, and
are not open for review.

What was deliberately not done: nothing was re-pointed at Helium. The Google
default stays `gemini-3.8-flash`, the offline fallback list is as it was, and
the Model upgrade's Google default stays Gemini 4 Carbon at High.

## The thinking-off notice on Helium

Listed here as open at first, and fixed the same day when the user asked
("fix the thinking-off notice wording for Helium").

With the Thinking box unticked MyAgent sends a Gemini model its quietest
setting and says once, in the Activity log, what that is. For
`thinking_level=minimal` the line read "no thinking tokens" — true of the
3.x tiers that take that rung, which idle at 0 there, and not of Helium,
where minimal is Google's "near-off": a short ask thought 0 tokens, and a
one-word lookup over an 8K prompt 0, 121, 131 and 186 on four runs. So a
Helium run was told there would be no thinking tokens, and a call at that
rung can be billed for some.

The line is worded per tier now, as the `thinking_budget=0` line has been
since October:

| Model | The notice at `minimal` |
|---|---|
| `gemini-helium`, `gemini-4-helium` | `thinking_level=minimal (near-off on this tier — some thinking tokens may remain)` |
| every other tier that takes the rung | `thinking_level=minimal (no thinking tokens)`, as before |

Both of Helium's ids are named, neither being a prefix of the other
(`GEMINI_MINIMAL_NEAR_OFF_PREFIXES`). One function words the Activity line,
the retry warning and the Debug dump's `thinking_off`, so all three changed
together. Wording only: the rung Helium is sent is the same. The sentence
promises no size — what was measured is none to a couple of hundred tokens,
and nothing harder was tried.

One new test, `test_minimal_wording_is_per_tier`, drives the real call for
both ids and checks the line, the Debug dump, and that every other tier, an
unlisted id and a call that names no model keep their words; on the code
before the fix it fails for both ids. The suite is 3,424 tests with it. Two
more headless runs on the scratch share, Thinking off, one under each id:
each transcript carries the new line, and each run is priced as before
($0.0090 and $0.0072).

## The xhigh level on Helium

Also listed as open at first, and added the same day when the user asked
("add the xhigh thinking level for Helium").

Helium's ladder is minimal / low / medium / high (its default) / xhigh;
MyAgent's Gemini ladder ended at High on every tier. The Thinking box now
offers **xhigh on Gemini Helium, under both its ids**, and nowhere else on
Google.

| Where a level is chosen or sent | Before | Now |
|---|---|---|
| The editor's Thinking box | low / medium / high on every Gemini model | + xhigh on `gemini-helium` and `gemini-4-helium` |
| Model Setup's upgrade levels | Off / Low / Medium / High | + Xhigh on those two |
| The wire, for a saved `xhigh` | `medium` on every Gemini model (no entry in the map: its default) | `xhigh` on those two; `high` on any other tier |
| The title bar and the cost log's PARAMETERS | the saved level, whatever was sent | the level that is sent |
| The `manage_instructions` tool's schema | named Anthropic and OpenAI for `xhigh` | names Gemini Helium too |

One tuple, `GEMINI_XHIGH_PREFIXES`, decides who is offered the rung, and one
function, `gemini_effort_sent`, decides what a saved effort is sent as; the
wire and the title / log both read it. That matters outside the editor: the
box corrects a saved level only while the Instruction Editor is open, so for
a run started headless or from the list the wire's own rule is the only
guard. Moving the Model box from Helium at xhigh to another tier shows and
saves High.

**The SDK.** google-genai 1.67.0 has no `XHIGH` in its `ThinkingLevel` enum.
Given a name it does not know it warns and passes the string through as
given, and lower-case `xhigh` is what the API takes. The member is made once,
at import, with that one warning silenced; the SDK was not upgraded. Proved
with bare SDK calls on one arithmetic question:

| Model | `high` | `xhigh` |
|---|---|---|
| `gemini-helium` | 211 thinking tokens | 350 |
| `gemini-4-helium` | 247 | 339 |
| `gemini-4-carbon` | 516 | HTTP 400, "Thinking level XHIGH is not supported for this model" |

The 400 on Carbon is the proof that the value is sent and not dropped.

**Through MyAgent itself**, headless on the scratch share, one `run_command`
round trip each:

| Run | Sent | Logged PARAMETERS | First call's output tokens | Run |
|---|---|---|---|---|
| `gemini-helium`, saved xhigh | xhigh | `thinking=xhigh, temp=0` | 404, then 339 on a second run | $0.0121, $0.0115 |
| `gemini-4-helium`, saved xhigh | xhigh | `thinking=xhigh, temp=0` | 381 | $0.0104 |
| `gemini-helium`, saved high (control) | high | `thinking=high, temp=0` | 265 | $0.0109 |
| `gemini-4-carbon`, saved xhigh | high | `thinking=high, temp=0` | 507 | $0.0307 |

No run fell back to the legacy budget and none printed a refusal. The Carbon
run is the stepped-down case: sent `high`, completed — and on its first run,
before the title and the log were given the wire's rule, it was logged
`thinking=xhigh`; that was found by this run and fixed before the second.

**Decided here, with the rung:**

- **Helium only.** Neon and Hydrogen accept `xhigh` too; the request named
  Helium.
- **A stale Max is still sent as High**, on Helium too. Nothing is raised to
  xhigh that was not asked for by name.
- **In Model Setup an unknown level aimed at Helium now lands on Xhigh**, by
  that dialog's existing rule (a level the model does not offer becomes its
  strongest), where it landed on High.
- **The title and the log follow the wire** for this rule alone.

Six new tests, with assertions added to the Model upgrade's: the real call
for both ids and the tiers without the rung, the fallback to the legacy
budget, the strength box in both directions, the summary against the wire,
the tool's schema. Run before the rung was wired — the tuple alone in place
— four of the new tests and four of the extended ones failed in 26 places.
The fifth new test, which also pins that no level is ever raised, passed
there; it was tightened afterwards and fails when the box does not offer the
rung. The sixth pins what the Carbon run found. The suite is 3,430 tests
with them.

**No saved instruction is affected.** The store was read that day: none of
the four Google instructions is saved at `xhigh`, and no upgrade model is a
Helium id. The instruction re-pointed to `gemini-helium` earlier is at
medium, as it was.

**A machine that has not pulled this** sends Medium for a saved `xhigh` on
any Gemini model, Helium included, while its title and log say
`thinking=xhigh`. And its editor does not know the rung: opening an
instruction saved at `xhigh` there shows High, and a SAVE on that machine
writes High back to the shared store.

## Open

- **Gemini 4 cache writes, from 2027-01-12.** Google's pricing page and its
  release notes of 2026-12-11: "Starting January 12, 2027, cache writes on
  all Gemini 4 models cost 1.25x your service tier's base input rate", in
  exchange for a default minimum cache lifetime of 5 minutes; cache reads stay at
  0.05x; Gemini 3 and earlier do not change. Today a write is free.
  MyAgent's Gemini rows are (input, output, cached) and its usage reader has
  no written-tokens bucket, so from that day a Carbon, Neon, Helium or
  Hydrogen call will be logged **low by a quarter of the input rate on every
  newly cached token**. It was not built ahead because the caching guide
  names no usage field for the written tokens — only the cached-read count —
  so there is nothing yet to price them from. On or after that date: read
  one live usage object, then give the four rows a write rate and the reader
  a bucket (the OpenAI rows of 2026-09-06 are the pattern).
  `tests/test_helium_k32_pricing.py` pins today's state and is where that
  change starts.
- **`xhigh` on Neon and Hydrogen.** Both accept it (a 400 on Carbon) and
  are not offered it; Helium got it the same day, above. Adding one is its
  id in `GEMINI_XHIGH_PREFIXES`.
- **A stale Max or Minimal on a Gemini model** is still titled and logged
  under its saved name while High or Low is sent — older than this day, and
  only reachable by a run started without the editor. Found while the
  `xhigh` rule was written; not changed.
- **`kimi-k3.2-flash` is unrun.** When the listing serves it: one call, and
  its reasoning settings — the K3 line's are assumed by prefix. *Closed
  2026-12-31* (`docs/kimi-model-audit-2026-12-31.md`): it was served by
  then, the assumption was wrong — Moonshot gives it five levels, the K3
  row three — and it has its own ladder; its price rows were right, and
  were checked against the account balance.
- **Dates to re-read**: the Healthcare configurations' promotional prices
  and the K2 line's retirement, after 2026-12-31; the Gemini Flash
  promotion, which the dated row ends by itself on 2027-01-01; Gemini 4
  cache writes, 2027-01-12; Opus 4.5's retirement, 2027-01-22.
- **The other machines** price Helium as before until they pull. That matters
  more since the instruction was re-pointed: the store reaches them at once
  through OneDrive and the code only with a pull, so until then a run of it
  there is on `gemini-helium` with no price row and no Thinking control —
  unlogged, and thinking at the model's default, High. A machine whose own
  last-applied snapshot is this instruction keeps the model that snapshot
  holds until the instruction is selected again there.
- **macOS**: nothing here is platform-specific, and nothing was run there.

## What it cost

About US$0.35, all but a tenth of a cent of it on the Google key: the
probes (most of it the 8K-prompt thinking comparison and the SDK check of
xhigh), thirteen headless runs — about a cent each on Helium, three cents on
Carbon — and one call to `grok-latest`. The listings, the
pages and the comparison are free.

## Re-running

The scripts are not kept. The comparison is: save each provider's pricing
page (Anthropic's `.md` copy is served again; Moonshot's table is in the
HTML page's payload, not its `.md`), parse the tables, and for each
published rate ask `StreamingMixin._get_pricing` — with `prompt_tokens` for
a long-context card, `speed="fast"` for Anthropic's fast table, `today` for
a dated price — then `_pricing_match` for whether the id prices by a row of
its own. A Gemini id is compared with the card of the model that answers it
(`modelVersion`), which is what catches an alias and a routed id.
