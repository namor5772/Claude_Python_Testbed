# Claude Opus 5.6 and Claude Sonnet 5.6 in MyAgent — 2026-12-22

Asked for as "some new Anthropic models, e.g. Sonnet 5.6, are available.
Make sure they are fully integrated into MyAgent. Costs, parameters etc. are
set up correctly." Done from the laptop with the real key.

Two ids were new in the live listing, both created 2026-12-21:
`claude-opus-5-6` and `claude-sonnet-5-6`. The picker is that listing, so
both had been selectable for a day. Every version gate already had an answer
for them, and three of those answers were wrong — none of them with a
warning.

## In one page

| | Before (2026-12-21) | After |
|---|---|---|
| Opus 5.6's price | the `claude-opus-5` row: $5 / $25, cache write $6.25, cache read $0.50 | its own row: $4 / $20, $5.00, $0.20 |
| Sonnet 5.6's price | the `claude-sonnet-5` row: cache read $0.20 | its own row: $2 / $10, $2.50, $0.10 |
| Sonnet 5.6 with Thinking **Off** | sent Sonnet 5.5's `between_tools`: HTTP 400, the run ended on call 1 | no Off in the picker; a saved Off is sent as adaptive thinking |
| Opus 5.6's **Fast** box | shown; a ticked box was a 400, recovered, and switched fast mode off for the whole session | not shown, never sent |
| Opus 5.6 priced if ever served fast | by `claude-opus-5`'s fast row, $10 / $50 | its published fast price, $8 / $40 |
| Fallback lists, the adaptive sets | neither id | both, in both apps |
| What `manage_instructions` tells a model | "Opus 5.5+ have always-on thinking" | "Opus 5.5+ and Sonnet 5.6+" |
| SelfBot (not asked for — see Decisions) | the same Off failure on Sonnet 5.6 | the same floor and lists |

Nothing else needed changing, and that was checked rather than assumed: see
"What already worked". The two "Before" rows that describe a failure were
measured on the commit before this work, not inferred: see "Before and
after, measured".

## What Anthropic publishes

Read on 2026-12-22 through the docs server: the pricing page, the model
deprecations page, "What's new in Claude Sonnet 5.6", "What's new in Claude
Opus 5.6", both migration guides, the fast-mode page, the preserved-thinking
page, the thinking-blocks reference and the server-tools page.

- **Price.** Each bills its 5.5 sibling's card. Opus 5.6: $4 input, $5.00
  five-minute cache write, $0.20 cache read, $20 output per million tokens.
  Sonnet 5.6: $2, $2.50, $0.10, $10. Footnote 2 of the pricing page gives all
  four (Opus 5.6, Opus 5.5, Sonnet 5.6, Sonnet 5.5) cache reads at 0.05x
  input where the standard is 0.1x. No second card by prompt length: the
  whole 1M window is at these rates (Haiku 5.5 is the one exception on the
  page).
- **Limits.** 1,000,000 tokens of context, 128,000 of output, both.
- **Thinking cannot be disabled on Sonnet 5.6.** `between_tools`, the setting
  that turns thinking off on Sonnet 5.5, returns a 400. The guide's advice
  for code that ran with thinking off: adaptive thinking at `low` effort.
- **Default effort is medium** on both (Sonnet 5.5's is high; Opus 5.5's was
  medium already).
- **Editing earlier turns is a 400 by default** on both, for every account:
  a thinking block sent back is checked against the system prompt, the tools
  and every earlier message. With the `thinking-binding-controls-2026-08-01`
  beta and `prefix_mismatch_behavior: "drop_block"` the API drops the failing
  blocks instead.
- **Thinking summaries no longer stream.** With `display: "summarized"` a
  block's summary arrives when that block's reasoning has ended; the stream
  is kept open with empty `thinking_delta` events meanwhile. No request
  setting changes it.
- **Fast mode.** For Opus 5.6 it is available on Claude Models on Google
  Cloud only. The Claude API serves fast mode on Fable 5.2, Mythos 5.2, Opus
  5.5, and — a research preview — Opus 5. The published fast price for Opus
  5.6 is $8 / $40.
- **Opus 5.6 needs 30-day data retention** unless the organisation is
  eligible to use it under zero data retention; a request that does not meet
  that is a 400. Under standard retention "nothing changes".
- **Model switches.** Sonnet 5.6's thinking blocks are read by Opus 5.6 only;
  Opus 5.6's by no other model. A block the new model cannot read never
  causes an error: the API drops it for that request, unbilled.
- **Mixed turns.** Opus 5.6 calls a server tool and a client tool in one
  response more often than 5.5. The follow-up must hold nothing but
  `tool_result` blocks.
- **No retirement** came with them. Opus 5.5 / 5 / 4.8 / 4.7 / 4.6, Sonnet
  5.5 / 5 / 4.6 and both Haikus are Active on the deprecations page (the docs
  navigation files the older ones under "Legacy models", which is not a
  deprecation). Opus 4.5 was already hidden and unpriced since 2026-12-04.
- The other breaking changes — structured outputs stopping without a schema
  match, non-standard schema keywords, forced `tool_choice`, the
  `computer_20251124` tool, the advisor tool, MCP connector server names,
  extended batch output — touch nothing MyAgent sends: it uses no strict
  schema, no `tool_choice`, no MCP connector (its MCP is client-side), no
  Anthropic computer-use tool type and no batch.

## The Models API trees

`GET /v1/models` (unbilled), 16 ids that day.

- `claude-opus-5-6` is `claude-opus-5-5`'s tree exactly: effort low to max,
  thinking `adaptive` only (`enabled`, `disabled` and `between_tools` all
  unsupported).
- `claude-sonnet-5-6` differs from `claude-sonnet-5-5` in one field:
  `thinking.types.between_tools.supported` is false. With `disabled` false
  already, it has no off switch.

## Probed live

48 requests to the raw endpoint, small `max_tokens`. A validation 400 is not
billed.

| Request | `claude-sonnet-5-6` | `claude-opus-5-6` |
|---|---|---|
| no `thinking` field | 200 | 200 |
| `thinking` disabled | 400: "\"thinking.type.disabled\" is not supported for this model. Use \"thinking.type.adaptive\" and to minimize thinking, set \"output_config.effort\" to \"low\"." | 400, the same |
| `thinking` between_tools | 400, the same sentence with `between_tools` | 400, the same |
| a thinking budget | 400: "\"thinking.type.enabled\" is not supported" | 400, the same |
| adaptive, `display` summarized | 200 | 200 |
| effort low, medium, high, xhigh, max | 200 each | 200 each |
| effort "bogus" | 400 naming exactly those five | 400, the same |
| `temperature` 0.5 (and 1) | 400 "`temperature` is deprecated for this model" (200) | the same |
| the binding, with its beta header (and without) | 200, `input_transformations: []` (400 "Extra inputs are not permitted") | the same |
| `fallbacks: "default"`, with its beta header (and without) | 200 (400) | the same |
| binding + fallbacks + the server-tool triple — MyAgent's whole surface | 200, 6,553 input tokens | 200, 6,553 |
| `max_tokens` 128,000 (and 128,001) | 200 (400 "128001 > 128000, which is the maximum allowed number of output tokens") | the same |
| `speed: "fast"`, with the beta header, without it, with no beta at all | 400 each: "'claude-sonnet-5-6' does not support the `speed` parameter" | 400 each, naming `claude-opus-5-6` |

Opus 5.6's plain call answered 200, so this organisation meets its retention
requirement.

## What changed

All in `myagent/constants.py` and `myagent/ui_mixin.py`, with SelfBot's twins
in `SelfBot.py`.

1. **Two price rows**, `ANTHROPIC_PRICING`: `claude-opus-5-6` (4.00, 20.00,
   5.00, 0.20) and `claude-sonnet-5-6` (2.00, 10.00, 2.50, 0.10). Prices are
   matched by the longest prefix, and neither id is under its sibling's
   prefix (`claude-opus-5-5` is not a prefix of `claude-opus-5-6`), so each
   matched the bare family row. The "no row" and "catch-all row" warnings
   both stayed silent, because a specific row had matched — the same way
   Opus 5.5 was mispriced for its first two days and Sonnet 5.5 for sixteen.
2. **Sonnet joins the always-on class by version**:
   `ANTHROPIC_ALWAYS_ON_SONNET_MIN = (5, 6)`, read by
   `_is_anthropic_always_on_thinking` beside the Opus floor of (5, 5). A
   Sonnet minor of 6 or more, or a later major; a dated snapshot's date in
   the minor slot does not count, so `claude-sonnet-5-20260629` stays as it
   was. That one gate does the rest: the picker has no Off, a saved Off is
   coerced to Adaptive in the editor and sent as plain adaptive in a
   headless run, the title and the cost log say `mode=Adaptive`, and the
   binding and the fallbacks ride along.
   `_is_anthropic_sonnet_55` is unchanged and still answers True for a later
   Sonnet, but the off shape is now 5.5's alone: neither builder's off
   branch is reached for an always-on model.
3. **The Opus fast gate is a window**: `ANTHROPIC_FAST_OPUS_VERSIONS =
   ((5, 0), (5, 6))`, floor inclusive and ceiling exclusive — Opus 5 and 5.5,
   the two the fast-mode page names for the Claude API. It was "5 and
   later". The reason it matters more than one failed call: a 400 naming
   `speed` is recovered by learning fast mode off for the session
   (`_anthropic_unsupported`), and that set is the session's, not the
   model's. One fast run on Opus 5.6 would have left Opus 5.5 and Fable 5.2
   at standard speed until MyAgent was restarted. The Fable / Mythos gate
   (5.2 and later) is untouched.
4. **A fast price row for Opus 5.6**, (8.00, 40.00, 10.00, 0.40), although
   the gate keeps `speed` off its requests. The fast table's rule is "a model
   missing here is unpriced", and that does not hold for this id: without a
   row it prefix-matches `claude-opus-5`'s fast row, $10 / $50.
5. Both ids in `FALLBACK_MODELS` (each ahead of its 5.5 sibling;
   `claude-opus-5` keeps slot 0, the default) and `ADAPTIVE_THINKING_MODELS`.
6. `manage_instructions`' `thinking_mode` description names Sonnet 5.6+
   beside Opus 5.5+ as always-on.
7. **SelfBot**: `ALWAYS_ON_SONNET_MIN = (5, 6)` in `_is_always_on_thinking`,
   and both ids in its two lists. It prices through the shared table and has
   no fast mode.

## Before and after, measured

No saved instruction was on either id, so nobody had met the two failures.
To know them rather than deduce them, the `myagent` package of the commit
before this work (`8dad838`) was extracted to a scratch folder and the same
script run against it and against the new code: the real
`_stream_anthropic_call`, the real client, one bare host per case.

| Case | Before (`8dad838`) | After |
|---|---|---|
| Sonnet 5.6, Thinking Off saved | Off is offered; call 1 raises `BadRequestError` 400, "\"thinking.type.between_tools\" is not supported for this model…" — the run ends there (a validation error, not billed) | no Off offered; the call answers |
| Opus 5.6, Fast ticked | the Fast box is offered and `speed` is sent; the call answers after "⚠ Fast mode is not available here … retrying at standard speed", served standard; `speed` is learned off | the box is not offered, `speed` is not sent, nothing is learned off |
| …then Opus 5.5 with Fast ticked, same session | fast mode **not** active | active |
| …and Fable 5.2 with Fast ticked, same session | fast mode **not** active | active |

So the second fault was the wider one: a single fast run on Opus 5.6 put
every fast-capable model at standard speed, at standard rates, until MyAgent
was restarted — with one ⚠ line on the first run and none on the later ones.

## What already worked

Checked on the real call path, not read off the code:

- **The binding.** MyAgent has sent `block_binding: drop_block` to the
  always-on class since Fable 5.1, and its own overflow trim is exactly the
  edit 5.6 now refuses. A history edit between two calls came back HTTP 200
  on both ids with "API dropped 1 replayed thinking block(s) — earlier
  history changed since they were written".
- **The tool loop.** Assistant content goes back verbatim, empty thinking
  blocks included, and the follow-up to a tool call is `tool_result` blocks
  and nothing else (images ride inside the result), which is what a mixed
  server-and-client turn requires.
- **The fallbacks**, the **server-tool triple**, **no temperature**, and the
  **128K ceiling** (the listing gives it, and the family rows cover a failed
  listing).
- **The pane.** A summary that arrives late is still `thinking_delta` text;
  the empty deltas before it insert nothing. On these two models the pane
  shows `Thinking:`, waits, then the summary lands at once.
- **The remembering call** sends adaptive thinking at low effort, a shape
  both ids accept, and stays on Sonnet 5.5. (It moved to Sonnet 5.6 on
  2026-12-27, at the user's request:
  `docs/remembering-model-sonnet-5-6-2026-12-27.md`.)

## The real call path, live

The real `_stream_anthropic_call` on a bare host with the real client and one
client tool: call 1 produces thinking and a tool call, call 2 returns the
result with call 1's blocks replayed.

| Run | Result |
|---|---|
| Sonnet 5.6, a saved Off | thinking + tool call, then the answer; nothing learned off |
| Opus 5.6, a saved Off | the same |
| both at Max | the same, thinking replayed under the binding |
| both at Max, the first user message edited between the calls | 200; one block dropped, "earlier history changed" |
| Sonnet 5.6 → Fable 5.2 (the Model upgrade's default) | 200; one block dropped, "written by another model" |
| Opus 5.6 → Fable 5.2 | 200; the same |
| Sonnet 5.6 → Opus 5.6 | 200; nothing dropped — Opus 5.6 reads Sonnet 5.6's blocks |
| Sonnet 5.6 → Opus 5 (a model sent no binding at all) | 200, silently |
| Haiku 5.5 → Sonnet 5.6 | 200; nothing dropped |

Every row agrees with Anthropic's table of which model reads which.

## Two real runs

Headless, on a scratch share (`MYAGENT_DATA_DIR`), one `read_file` round trip
each; the real share, cost log and state files were not written.

| Instruction | Cost-log line | By the new row | The family row would have logged |
|---|---|---|---|
| Sonnet 5.6, saved with Thinking Off | $0.0296, `mode=Adaptive`, 2 calls | $0.0280 + $0.0017 | $0.0307 |
| Opus 5.6 at High, saved with Fast ticked | $0.0592, `mode=High`, 2 calls | $0.0559 + $0.0033 | $0.0767 |

Both runs had the same tokens: 6 uncached in, 107 out, 10,978 written to the
cache, 10,802 read from it. The first is the run that used to end on call 1.
The second shows no `speed=fast` and no warning: the hidden tick is not sent.
A run this short is mostly one cache write; on a long run, where cache reads
are most of the bill, the over-charge on Sonnet 5.6 approached 2x of that
part and on Opus 5.6 2.5x.

## Model upgrades and the new models

Nothing in the upgrade changed. This is Anthropic's table of which model
reads which, for the switches a run of these models can make; the rows run
live are in the table above, the others are the published rule. The
Anthropic default target is still Fable 5.2 at Max.

| A run started on | upgraded to | keeps its earlier reasoning |
|---|---|---|
| Sonnet 5.6 | Fable 5.2 | no — the Activity line says so, once |
| Opus 5.6 | Fable 5.2 | no |
| Sonnet 5.6 | Opus 5.6 | yes |
| Haiku 5.5, Sonnet 5.5, Opus 5.5, Opus 5 | Sonnet 5.6 or Opus 5.6 | yes (Opus 5.6 also reads Fable 5.2's) |
| Opus 5.6 | any other model | no |

The text and tool history is intact in every case, and a dropped block is
not billed.

## Tests

`tests/test_claude56_wiring.py`, 25 tests: the rows through the real lookups
and what the family prefix charged before them; the detectors and both
floors; the real `_stream_anthropic_call` over the capturing fake client (a
saved Off, every rung, a ticked Fast box never sent and nothing learned off,
Sonnet 5.5 as the unchanged control) and the Debug dump beside it; Model
Setup's levels and speed for the two ids; the lists; the defaults that did
not move; SelfBot's detectors, builder and price lookup.

One pinned expectation changed: `tests/test_fast_mode.py` had
`"claude-opus-6": True` — the open-ended gate, stated as a fact; it is False
now, with Opus 5.6, its dated snapshot and 5.7. Four matrices gained the new
ids: `test_anthropic_detect`, `test_pricing`, `test_review_followups`
(SelfBot against MyAgent on the Sonnet ids) and `test_selfbot_model_params`
(the real toolbar widgets). `tests/test_sonnet55_wiring.py` still asserts
that the Sonnet 5.5 detector answers True for a later Sonnet, with a note
that the off shape is no longer asked of one.

The suite: 146 modules, 3,403 tests, 12 skipped. `ruff` at its 44.

## Decisions of the wiring

Mine, and not asked for by name. Each can be undone in a line.

1. **SelfBot was changed too.** The request named MyAgent. SelfBot's picker
   is the same live listing and its Off on Sonnet 5.6 failed the same way,
   and the two apps' Anthropic gates are kept in step by a parity test, so
   the floor and the two lists went in with MyAgent's, as on Fable 5.2's
   day. Its request code was not otherwise touched.
2. **A later Opus is outside the fast gate until someone lets it in.** The
   alternative, "5 and later except 5.6", guesses that the next Opus will
   have fast mode. The window guesses nothing; its cost is a missing box
   until the page lists the model.
3. **A saved Off becomes Adaptive, not Low.** That is the rule the always-on
   class has had since Fable 5 — and on these two models Adaptive is medium
   effort. Anthropic's advice for code that ran without thinking is `low`.
   Left as the existing rule; an instruction that wants the cheapest setting
   says Low.
4. **No default moved.** The picker default stays `claude-opus-5`, the Model
   upgrade's Anthropic default Fable 5.2 Max, the remembering model Sonnet
   5.5. No saved instruction was re-pointed (none pins either new id; 38 are
   on Anthropic models). (The remembering model was moved to Sonnet 5.6 on
   2026-12-27 — by the user's request, not by this wiring.)

## Not built

- **Progress while these models think.** The pane waits, then shows the
  summary. Anthropic offers two betas for it: thinking titles in place of
  summaries, and an estimated token count on the empty deltas.
- **A warning for a price row matched by a family prefix.** The price fault
  is not new: by the table's own comments Fable 5.1, Opus 5.5, Sonnet 5.5
  and Fable 5.2 were each priced by their family's row for between one and
  sixteen days before these two. A check that the matched prefix is the id
  itself, or the id without a date suffix, would have said so on the first
  run of each. It would be new behaviour in every run of a future model, so
  it is offered, not added.

## Open

- **macOS** unrun.
- **SelfBot** was not run live on either id: its builder and widgets are
  tested, its endpoint path is not.
- **The `robot` repository** had the same three gaps in `robot/models.py`
  (no price rows for the two ids, the Sonnet 5.5 off shape built for a
  later Sonnet, no Sonnet floor among its always-on models) and a fast gate
  older still, Opus 4.8 and later with a 4.8 fast row. Reported here as
  found and left, then put right the same day at the user's word ("roll out
  the above fixes to the robot repo"): its commit `b942d5f`, by that
  repository's own workflow. Its Instruction Editor offers a fixed list, not
  the live listing, so there the two ids were not selectable until that
  commit. **Untried on its Pi**, which could not be reached that day: no
  call has gone to either model from the robot's program, and its notes
  name what is owed there (a read-only look at its saved instructions and
  cost log, the deploy, its unit tests, one paid call to each model). What
  that port found and left: Opus 4.5 is still priced and offered there.
- **Fast mode on Opus 5.6.** When Anthropic's fast-mode page lists it for
  the Claude API, move the ceiling of `ANTHROPIC_FAST_OPUS_VERSIONS`; the
  price row is already there.
- **The learned-off set is the session's.** Measured above for a 400, and
  not changed: the same holds for a fast-mode 429 with a limit of zero on
  Opus 5 (a preview this key has no access to), which also switches fast
  mode off for Fable 5.2 and Opus 5.5 until MyAgent is restarted. Keeping
  the set per model would end that; it is a change to the rung, not to
  these two models, and was left.
- **The other machines** run the old rows and gates until they `git pull`.
  The Claude Code MCP server holds the old `manage_instructions` wording
  until it is restarted.
- The live checks cost about US$0.41 in all and are in no cost log of the
  real share: 48 probe requests ($0.04), 26 round-trip calls ($0.23), the
  two runs ($0.09), and the three billed calls of the before-and-after
  measurement (about $0.05, estimated from their prompt size).
