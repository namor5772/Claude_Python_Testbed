# Moonshot (Kimi) model audit — 2026-12-31

Asked for as "make sure that for all the kimi models (Moonshot) the
parameters/settings are correctly exposed and the correct cost calculations
are set". Done from the laptop with the real key. The earlier audits are
`docs/kimi-model-audit.md` (2026-10-26, the K3.1 Pro line) and the Moonshot
part of `docs/model-pricing-check-2026-12-27.md`.

## In one page

| | Before | After |
|---|---|---|
| `kimi-k3.2-flash`'s Reasoning box | None / Low / High / Max — the `kimi-k3` row, taken by prefix | None / Low / Medium / High / Xhigh / Max, a row of its own |
| A `medium` or `xhigh` saved for `kimi-k3.2-flash` | sent as `high` / `max`, and titled and logged so | sent as saved |
| The offline model list (used when the listing cannot be fetched) | three models | four: `kimi-k3.2-flash` joined |
| The `manage_instructions` tool's schema | named no Kimi level at all | names the two Kimi ladders |
| Every price row | — | re-read against the card: all 16 rates equal, no change |
| What Moonshot actually charges | never compared | compared with the account balance on all four models, 58 calls: the charge is reproduced to the last $0.00001 from MyAgent's own token counts and rates |
| Every other setting of every served model | — | re-checked against the documentation and live: no change |

One thing was wrong, and it was a setting, not a price: the newest model was
offered four reasoning levels where Moonshot gives it five.

## The catalogue

Seven ids are served. One is new since 2026-12-27: `kimi-k3.2-flash`, which
was on the price card that day and "not available on the Kimi API Platform
yet". The platform changelog's December entry is "Kimi K3.2 Flash launched";
the model list now names it first.

| Model | Context | Input | Reasoning levels (documentation) | Status |
|---|---|---|---|---|
| `kimi-k3.2-flash` | 1,048,576 | text, image, video | low / medium / high / xhigh / max, default max | **new** — "Kimi's first Flash model", for high-volume and latency-sensitive work |
| `kimi-k3.1-pro` | 1,048,576 | text, image, video | low / high / max, default max | the flagship, MyAgent's default |
| `kimi-k3.1-pro-highspeed` | 1,048,576 | text, image, video | the same | the same model, 2-3x the speed |
| `kimi-k3` | 1,048,576 | text, image, video | the same | the previous flagship |
| `kimi-k2.6`, `kimi-k2.7-code`, `kimi-k2.7-code-highspeed` | 262,144 | text, image, video | no levels: a `thinking` on / off on `kimi-k2.6`, always on for the two others | retiring: "Deprecation expected in late December 2026" — still served on the 31st |

The K2 line stays as it has been since 2026-10-26: hidden from the picker
and unpriced under the retirement policy, served, its parameter wiring kept.
No saved instruction is on it.

Moonshot's own notes on K3.2 Flash, which matter when choosing a level: it
"tends to over-explain", it "tends to overthink at `max` reasoning effort",
and for everyday work the page recommends low, medium or high.

## What was wrong: one model, two missing levels

MyAgent decides a Kimi model's reasoning levels from a table keyed by prefix,
and the table had one row: `kimi-k3` — none / low / high / max. That row is
right for `kimi-k3`, `kimi-k3.1-pro` and `kimi-k3.1-pro-highspeed`, which the
parameter reference gives one contract. `kimi-k3.2-flash` begins with the
same letters, so it took the row too.

Five places in Moonshot's documentation give K3.2 Flash a different ladder —
the parameter reference, the reasoning-effort guide, the thinking guide, the
model's quickstart and the Chat Completions reference's schema: **low /
medium / high / xhigh / max**, default max. So on K3.2 Flash:

- the Reasoning box did not offer Medium or Xhigh;
- a `medium` that reached it — written by `manage_instructions`, or left in
  an entry whose model was changed without the editor — was sent as `high`,
  and an `xhigh` as `max`: the coercion that is right for the other three
  models.

Nothing was sent that the model refuses, and nothing was mispriced. The
price rows had been given to this model on 2026-12-27, ahead of its release,
exactly because of the prefix; its settings could not be, the documentation
for them not existing yet. That day's write-up left it open: "its reasoning
settings — the K3 line's are assumed by prefix".

The fix is a second row: `kimi-k3.2-flash` — none / low / medium / high /
xhigh / max. Every other answer the prefix gives it is right and stays: the
131,072 output ceiling ("defaults to 131072 and can be set up to 1048576",
the same sentence as K3's), no `thinking` parameter, never a temperature,
reasoning sent back on every turn, image input.

An effort a model's ladder does not have is still coerced onto it, by the
one function the editor, the request and the title all use. So moving an
instruction from K3.2 Flash at Medium to K3.1 Pro shows, sends and logs
High; at Xhigh, Max.

## The ladder, measured

Moonshot's API accepts any string as `reasoning_effort` in silence, so a
level that is "accepted" proves nothing; and the `/v1/models` listing still
gives `kimi-k3.2-flash` low / high / max, the K3 line's entry. So the levels
were measured, straight against the API with nothing of MyAgent's in
between: one question (a small counting puzzle whose answer is 10), sixteen
calls a level.

| `reasoning_effort` | Reasoning tokens, median | Lowest – highest | Right answers |
|---|---|---|---|
| `low` | 355 | 42 – 623 | 6 of 16 |
| `medium` | 438 | 172 – 729 | 10 of 16 |
| `high` | 521 | 354 – 830 | 14 of 16 |
| `xhigh` | 607 | 451 – 1,798 | 13 of 16 |
| `max` | 1,590 | 1,218 – 2,901 | 16 of 16 |

Each level's median is above the one below it. Neighbouring levels compared
by how often a call of the higher one reasoned longer than a call of the
lower (0.5 would be no difference): medium over low 0.61, high over medium
0.76, xhigh over high 0.69, max over xhigh 0.96. Low against medium was the
one pair sixteen calls did not settle, so it was run again, thirty more of
each: over all 46 a medium call out-reasoned a low one in 63% of pairs
(p = 0.017), with 32 right answers against 22.

Also measured:

- **`none`** — not in the documentation, as on the rest of the line ("K3.2
  Flash always has thinking mode enabled"). It is an off switch here too: no
  reasoning text, no reasoning tokens, and a prompt 72 tokens shorter (59
  against 131; through MyAgent 146 against 218). It stays on the ladder,
  where the prefix had already put it.
- **No setting at all** reasoned as `max` does, the documented default (two
  calls each on an easier question: 1,236 and 1,460 tokens against 1,034 and
  986).
- **An invalid value** (`banana`) is answered with HTTP 200 and reasons at
  length — 409 to 2,898 tokens over seven calls. MyAgent never sends a value
  that is not on the model's ladder.

What this does not show: that the levels differ by as much on other tasks.
On a one-word question every level thought for 9 to 36 tokens.

## Through MyAgent's own caller

The real `_stream_kimi_call` on a bare host (`tests/check_kimi_models_live.py
all`, which now runs every rung of every picker model's ladder):

| Model | Tool round trip at low | Every rung, as sent | `none` |
|---|---|---|---|
| `kimi-k3` | tool call, then the answer from its result | none / low / high / max | 0 reasoning tokens, prompt 146 against 214 |
| `kimi-k3.1-pro` | the same | none / low / high / max | the same |
| `kimi-k3.1-pro-highspeed` | the same | none / low / high / max | the same |
| `kimi-k3.2-flash` | the same | none / low / medium / high / xhigh / max | 0 reasoning tokens, prompt 146 against 218 |

On each model call 1 returned the `get_weather` call with its reasoning
streamed first, and call 2 carried that reasoning back as
`reasoning_content` beside the tool result and answered from it. The served
model id echoed the request every time, no request was downgraded, and every
request carried `max_completion_tokens` 131,072 and no temperature. K3.2
Flash was also taken through the round trip at `medium`, at `xhigh` and at
`none` (it calls the tool without reasoning). A `medium` and an `xhigh` given
to `kimi-k3.1-pro` went out as `high` and `max`. `temperature: 0.3` is still
HTTP 400 "invalid temperature: only 1 is allowed for this model", on
`kimi-k3.1-pro` and on `kimi-k3.2-flash`.

And three real headless runs (`MyAgent.py -l … --headless`) on a scratch
share, one `run_command` round trip each:

| Run | Logged PARAMETERS | Calls | As MyAgent priced it | Logged |
|---|---|---|---|---|
| `kimi-k3.2-flash`, saved medium | `reasoning=Medium` | 2 | 140 uncached + 2,816 written + 77 out; then 251 + 2,816 read + 24 out | $0.0011 |
| `kimi-k3.2-flash`, saved xhigh | `reasoning=Xhigh` | 2 | 140 + 256 written + 2,560 read + 84 out; then 2 + 256 written + 2,816 read + 28 out | $0.0004 |
| `kimi-k3.1-pro`, saved medium (the control) | `reasoning=High` | 2 | 136 + 2,816 written + 80 out; then 250 + 2,816 read + 27 out | $0.0080 |

Each logged figure is the model's rows applied to the tokens on its line: the
first, 391 x $0.30 + 2,816 x $0.30 + 2,816 x $0.006 + 101 x $1.20 per million
= $0.001100. No warning in any of the three; the repository's own state
files were unchanged afterwards.

The suite: 3,471 tests pass (148 modules, 12 skipped here), 32 of them new,
all in `tests/test_kimi_k32_flash.py` — the ladder, the coercion both ways,
the real caller's wire, the editor's Reasoning box on real widgets, the
upgrade levels, the tool schema, the picker and the offline list, the live
usage priced, and the charge of fifteen of the calls below — with cases
added to five older modules. Run against the commit before, the new and
extended tests fail in 27 places. `ruff check MyAgent.py myagent/`: 44
findings, all E402, the baseline.

## Prices

Moonshot's one price table, read from the page's script payload (its `.md`
copy still has an empty table), per million tokens:

| Model | Input | Output | Cached input | Cache write, 5 minutes | Cache write, 1 hour |
|---|---|---|---|---|---|
| `kimi-k3.2-flash` | 0.30 | 1.20 | 0.006 | 0.30 | 0.60 |
| `kimi-k3.1-pro` | 2.00 | 10.00 | 0.20 | 2.00 | 4.00 |
| `kimi-k3.1-pro-highspeed` | 4.00 | 20.00 | 0.20 | 4.00 | 8.00 |
| `kimi-k3` | 3.00 | 15.00 | 0.30 | 3.00 | 6.00 |

All sixteen rates MyAgent uses are the card's; nothing changed since
2026-12-27. One flat rate at every context length. MyAgent sends no
`prompt_cache_options`, so its writes are at the 5-minute tier — confirmed
on each of the four models by the response header of a call that wrote
(`msh-usage-cache-write-tokens-5m` 5,888, `-1h` 0).

The usage K3.2 Flash returns has the K3 line's shape: written, cached and
uncached tokens are separate and sum to the prompt (35,250 = 35,072 written
+ 178, then 35,072 cached + 178), and reasoning tokens are inside the
completion count. A cache hit names the count twice, flat and in the
details; it is counted once.

## What Moonshot actually charges

Until now a Kimi cost was checked against the card only: tokens times the
published rates. Moonshot reports no cost per call, but it has a balance
endpoint (`GET /v1/users/me/balance`, five decimals), and the balance was
read before and after sets of calls of known usage. Three kinds of call on
each model, through MyAgent's own caller: a long prompt nobody had sent
before (a cache write), the same request again (a cache hit), and a short
prompt with a long reply (output).

The balance does not move call by call. It fell in steps, ten minutes
apart, each for all the calls of the minutes before — three for the
comparison, and a fourth later for one more headless run (the one under
Open):

| Posted | Calls | MyAgent computed | The balance fell by |
|---|---|---|---|
| 10:41 | 4 on `kimi-k3.2-flash`: write, hit, output, hit | $0.0208641 | **$0.02085** |
| 10:51 | 9: write, hit, output on each of `kimi-k3.1-pro`, `kimi-k3`, `kimi-k3.1-pro-highspeed` | $0.1224796 | **$0.12244** |
| 11:01 | 43 on all four models: the live check's round trips and rungs, a smaller write / hit / output set on K3.2 Flash, the three headless runs | $0.0414164 | **$0.04136** |
| 11:21 | 2 on `kimi-k3.2-flash`: the fourth headless run | $0.0011356 | **$0.00112** |
| | 58 | $0.1858957 | **$0.18577** |

MyAgent's figure is the charge plus $0.00013 over the 58 calls: seven
hundredths of one per cent, and never below it.

That last fraction is explained too. Moonshot sums **each model's tokens of
each kind** — uncached input, cache write, cached input, output — over the
batch, prices each sum at the card's rate and **cuts it off at $0.00001**.
Applied to the usage MyAgent recorded, that rule gives each fall to the
unit — and the fourth was worked out from it before the balance moved:

| Rule tried | 10:41 | 10:51 | 11:01 | 11:21 |
|---|---|---|---|---|
| The balance fell by (units of $0.00001) | 2,085 | 12,244 | 4,136 | 112 |
| Each model's tokens of each kind, cut off | **2,085** | **12,244** | **4,136** | **112** |
| Each call cut off | 2,085 | 12,245 | 4,120 | 113 |
| Each model's total cut off | 2,086 | 12,246 | 4,140 | 113 |
| Each kind's total over all models cut off | 2,085 | 12,247 | 4,139 | 112 |
| Nothing cut off (MyAgent's sum) | 2,086.4 | 12,248.0 | 4,141.6 | 113.6 |

What that shows:

- **Every rate MyAgent uses is the one charged**: input, cache write, cached
  input and output on all four models, sixteen rates, each billed at least
  once. A wrong one would have moved a total by tens to hundreds of units.
- **MyAgent sorts the tokens into the right kinds.** The rule only works on
  its own four buckets: written, cached and uncached input kept apart, and
  the reasoning inside the output.
- **A cache write costs what the card says**, the input rate; a hit a tenth
  of it on the three older models and a fiftieth on K3.2 Flash.
- **MyAgent's per-call figure is not rounded down, and Moonshot's is** — per
  model and kind, per batch. So a logged cost can exceed the charge by a
  fraction of $0.00001 for each of the up to four kinds a run uses on a
  model. Nothing was changed for it: the cost log keeps four decimals.

The first reading of these numbers was wrong, and is recorded because it is
the natural one. After the first posting "each call cut off" fitted exactly;
the second missed it by one unit, which looked like noise; the third, with
many small calls, missed it by sixteen. One batch on one model cannot tell
the rules apart.

Posting times seen that day: 06:21, 10:41, 10:51, 11:01, 11:21 — about one
minute past each ten, covering calls up to some four minutes before, and
none at 11:11, when there had been no calls. A balance read straight after a
call shows nothing.

## The saved instructions and the cost logs

Read, not changed. Of the 83 saved instructions, 17 are on Moonshot: fifteen
on `kimi-k3`, one on `kimi-k3.1-pro`, one on `kimi-k3.2-flash` (at High).
Each is a picker model with a price row of its own, at a level its ladder
has, its saved mode and effort equal — so what the editor shows is what a
headless run sends. Four entries hold a Kimi model as their Model upgrade
(`kimi-k3.1-pro` three times, `kimi-k3` once, all at Max, a level both
have): one is the instruction on K3.2 Flash; the other three are
instructions now on another provider, where a Kimi upgrade does not apply.

The three machines' cost logs hold 243 Moonshot lines, none since 2026-11-11
and none on `kimi-k3.2-flash`. The six dated from 2026-10-26 on, the day the
K3.1 Pro rows went in, were re-priced from their own token buckets: five
give the logged figure to its four decimals, and the sixth is the run of
that morning, made before the rows and priced by the old prefix, which the
October audit found and left as written. Older lines were not re-priced.

## Decided here, not asked for

- **The `manage_instructions` schema names the Kimi ladders.** Its two
  thinking fields listed Anthropic's, OpenAI's and Google's levels and said
  "'max' needs Anthropic … (or OpenAI …)". They now say which levels a Kimi
  model takes and that a `medium` or `xhigh` given to a model without them
  runs as `high` / `max`. This is the text a model reads when it writes an
  instruction's settings.
- **`none` stays on K3.2 Flash's ladder.** It is undocumented there as on
  the other three models, where MyAgent has offered it since 2026-09-23. It
  was already offered on this model, by the prefix; it was measured before
  being kept.
- **`kimi-k3.2-flash` joined the offline list**, which mirrors the picker.
- **The live check's `all` runs every rung** of every picker model's ladder
  (it ran `none` and `low` only), and every command of it ends with what the
  balance should fall by for its own calls, by the rule above.
- **The comments and documents no longer say Kimi has only Chat
  Completions.** Moonshot's documentation now describes a Responses API and
  an Anthropic-style Messages API. MyAgent uses neither; they say now that
  it uses Chat Completions, and nothing was changed to use another.

What was deliberately not done: the default stays `kimi-k3.1-pro`; no
instruction was re-pointed or re-levelled; the Model upgrade has no Moonshot
default, as before.

## Open

- **The next K3.x tier will fall into the same trap.** A new id beginning
  `kimi-k3` takes the `kimi-k3` row in every Kimi table — the ladder, the
  output ceiling and, if it is not on the price card first, the price — with
  no warning, because a row does match. The listing is no guard: it gave
  K3.2 Flash the wrong ladder. The guard today is reading the model's column
  of the parameter reference the day it is served. A run-start warning for a
  Kimi model that is priced or levelled by the family row and not its own
  (the warning Gemini's catch-all row has had since September) would make it
  visible; it was not built — it is a new warning on the user's screen.
- **`reasoning_effort: "none"` is undocumented on all four models.** It has
  held since September; it is re-measured by the live check, not promised by
  Moonshot.
- **An entry whose thinking MODE and EFFORT differ runs headless at the
  effort.** `manage_instructions` stores each field as given, so an
  instruction written with a mode and no effort keeps the effort it had; the
  request reads the effort, and only the editor copies the mode into it.
  Run to see it: an entry on K3.2 Flash with mode `low` and effort `max`,
  launched headless, logged `reasoning=Max`. By the code the same holds for
  the other reasoning-box providers (OpenAI, xAI), which were not run. Older
  than this day; found while the schema text was written, not changed. Every
  saved Kimi entry has the two equal.
- **The K2 line** is still served on the last day of its notice. When its ids
  answer 404: drop `kimi-k2.` from `KIMI_DEPRECATED_MODEL_PREFIXES`, and the
  K2 parameter wiring can go with it.
- **The other machines** offer K3.2 Flash four levels until they pull, and
  send `high` for a saved `medium`. An instruction saved here at Medium or
  Xhigh, opened there, shows High or Max, and a SAVE there writes that back
  to the shared store.
- **The remembering call is still unrun on Moonshot** — an open item of
  2026-11-29, unchanged.
- **macOS**: nothing here is platform-specific, and nothing was run there.

## Found in the documents afterwards

A pass over the documents the same day ("update docs"), after the change was
committed with its own. The counted claims were in step but for two line
counts in the README; the rest was prose the commit had not reached:

- **The open item this audit closed stood open in three more places.**
  "K3.2 Flash unrun" is an item of the 2026-12-27 check, and it is repeated
  wherever that check is summarised: its write-up and CLAUDE.md were told,
  the README's row for it, the project map's entry and the contract's
  paragraph were not.
- **The editor rule did not know the new levels.** The contract's paragraph
  on which thinking controls each model shows gave every K3 model None / Low
  / High / Max.
- **A wrong figure for the K2 line, older than this audit.** The paragraph
  on a memory's budgets said a Moonshot remembering call sends 16,000 or
  8,192 output tokens on the K2 line. It sends 32,768 while the model thinks
  and 8,192 with thinking off, as the code and its test have had it
  throughout; 16,000 is the minimum Moonshot's documentation asks for in
  tool loops. Written 2026-12-06, not caught then.
- The README's row for `MyAgent_Models_Settings_Costs.txt` still dated the
  file's last update to the 27th, and this write-up's own row sat beside the
  October audit, out of the table's date order.

Nothing in the OneDrive skills tree needed a change: two files there mention
Kimi, neither its levels.

## What it cost

About US$0.35, all on the Moonshot key: $0.15 for the ladder measurement
(186 calls to K3.2 Flash), $0.16 for the write / hit / output calls of the
balance comparison, $0.04 for the live check and the four headless runs.
The listing, the balance endpoint, the documentation and the cost-log and
store reads are free.

## Re-running

`python tests/check_kimi_models_live.py all` — the listing, a tool round
trip on every picker model, every rung of every ladder, the temperature
probe — prints what MyAgent priced its calls at and what the balance should
fall by. Read the balance before it and ten minutes after.

A rung is proved by reasoning tokens over many calls, never by a 200. The
scripts for that, for the price table and for the balance comparison are not
kept; the method is above. The price table is in the HTML of
`platform.kimi.ai/docs/pricing/chat`; the per-model levels are in
`platform.kimi.ai/docs/api/models-overview.md`; `platform.kimi.ai/docs/llms.txt`
lists every page.
