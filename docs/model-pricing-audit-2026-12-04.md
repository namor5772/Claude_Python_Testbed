# Pricing audit — 2026-12-04

Every model MyAgent can run on the five paid providers (Anthropic, OpenAI,
Google, xAI, Moonshot; Ollama is free and local), checked for one thing: that
what MyAgent prices a call at is what the provider bills. Asked for as "audit
all models for their pricing in MyAgent, update". Done from the laptop with
the real keys. The last full audit was `docs/model-audit-2026-11-02.md`;
this one found more, because in the month between them three providers
shipped new tiers and four announced retirements.

## In one page

| | Before | After |
|---|---|---|
| Picker models with no price row (unpriced, their runs not logged) | `gpt-6.2-astra`, `gpt-6.2-sol`, `gemini-4-carbon`, `gemini-4-neon`, `gemini-4-hydrogen` | each has a row |
| A row that was a promotion | `gpt-5.6-sol` at $4 / $20 | $5 / $30, cached $0.50, write $6.25 |
| A row for an id that is now routed elsewhere | `gemini-3.5-flash` at $1.50 / $9.00 | 3.6 Flash's rate, where Google routes it |
| Retired by their provider, still offered and priced | `claude-opus-4-5`, `gemini-4-argon`, `grok-build-0.1`, Opus 4.8's fast mode | off the pickers and the tables |
| Not a chat model, in the Google picker | `genie-4` | filtered out |
| Model upgrade's Google default | `gemini-4-argon` High | `gemini-4-carbon` High |
| Everything else | — | re-read and unchanged |

## Method

1. **Every provider's live listing through MyAgent's own fetchers** on a bare
   host, and `_get_pricing` for every served id: what the picker offers, what
   prices by which row, what is unpriced.
2. **The rate cards**, each read whole: Anthropic's pricing page; OpenAI's
   pricing page (its `.md` copy), the three model pages concerned and the
   changelog; Google's pricing page (the `.md` copy — the page is over 100 KB
   and a fetch that summarises it gets the tail wrong); the xAI listing's own
   price fields and the docs' price table; Moonshot's client-rendered table
   (the React payload).
3. **The deprecation pages** of Anthropic, OpenAI and Google, Google's
   release notes back to the last audit, xAI's models page, Moonshot's model
   list.
4. **Live probes, tiny** (about US$0.03): where the three floating Gemini
   aliases and the routed Gemini ids resolve (`response.model_version`);
   thinking settings on the three new Gemini 4 tiers; reasoning settings on
   the two GPT-6.2 tiers and one call to each Healthcare configuration; the
   Grok aliases and the ids that had left the listing; `speed="fast"` on
   Opus 4.8.
5. **Six real headless MyAgent runs** on a scratch share (US$0.21), one per
   new or changed row, each a tool round trip — to see the cost line and the
   cost-log line computed from the new row.
6. **The instruction store's pins** against the picker and the price table.

## Findings

### Five picker models had no price row

A model without a row shows no cost and its run is not written to the cost
log (a `$0.0000` line would claim it was free); MyAgent says so at the start
and the end of the run. That is the design — there is deliberately no
`gpt-6` or `gemini-4` family row — and it is how these were found:

| Model | Released | Row (input / output / cached / cache write, per MTok) | Above the long-context line |
|---|---|---|---|
| `gpt-6.2-astra` | 2026-11-17 | $8.00 / $40.00 / $0.40 / $10.00 | > 272K: $16 / $60 / $0.80 / $20 |
| `gpt-6.2-sol` | 2026-11-17 | $2.00 / $10.00 / $0.10 / $2.50 | > 272K: $4 / $15 / $0.20 / $5 |
| `gemini-4-carbon` | 2026-11-10 | $4.00 / $20.00 / $0.20 | one rate |
| `gemini-4-neon` | 2026-11-18 | $3.00 / $15.00 / $0.15 | one rate |
| `gemini-4-hydrogen` | 2026-11-12 | $1.50 / $7.50 / $0.075 | one rate |

One saved instruction pins `gemini-4-neon`: its runs since the pin showed no
cost and reached no log. Nothing can be added back for them — an unpriced run
leaves no line to correct.

Both GPT-6.2 tiers are always-reasoning (their model pages: "The API rejects
requests that set reasoning effort to none"; probed: `none` and `minimal` are
HTTP 400, temperature is HTTP 400, `max` is accepted), so they joined
`OPENAI_ALWAYS_REASONING_PREFIXES`. The three Gemini 4 tiers take
`thinking_level` low / medium / high and `thinking_budget=0` (minimal is a
400 on each), so each is seeded on the quiet ladder at `budget0`; budget 0
leaves no thinking tokens on Carbon and a floor on Neon and Hydrogen, and
the thinking-off notice says which.

OpenAI also serves four **Healthcare configurations** since 2026-11-24, and
each answered a call. The two on GPT-6.2 bill their base model's card and
price by its prefix. `gpt-6-astra-healthcare` and `gpt-6.1-sol-healthcare`
list **no cache-write price**, so each has a 3-tuple row of its own — by
prefix they would have taken their base model's write rate. The card calls
all four prices promotional "at least through December 31, 2026".

### `gpt-5.6-sol` was priced at a promotion that has ended

The row had held $4 / $20 (cached $0.40, write $5.00) since the audit of
2026-08-25. OpenAI's changelog of 2026-08-21 says that price was
promotional, "available at least through November 21, 2026". The pricing
page and the model page now both read **$5 / $30, cached $0.50, write
$6.25** (long context $10 / $45 / $1.00 / $12.50). No end date was
published, so a `gpt-5.6-sol` run logged between 2026-11-22 and 2026-12-04
may be 20% low on input and a third low on output. Five saved instructions
pin this model.

### `gemini-3.5-flash` bills as the model it is routed to

Google's deprecations page says the endpoint "automatically routes API
requests to `gemini-3.6-flash`"; a call to the id came back with
`model_version` `gemini-3.6-flash`; and Google bills a routed id at its
target's rates (its wording for 2.5 Pro, 2.5 Flash and Argon). The row held
the tier's own old $1.50 / $9.00; it now holds 3.6 Flash's dated price. The
id is picker-hidden and nothing pins it.

### Four retirements, applied by the retirement policy

A model leaves the picker and the price table the day its retirement is
announced; its parameter wiring stays, so a pinned instruction still runs it
behind the "hidden from the picker" and "no pricing row" warnings.

- **Claude Opus 4.5** (`claude-opus-4-5-20251101`): deprecated 2026-11-23,
  retires 2027-01-22, replacement `claude-opus-5-5`. Off MyAgent's and
  SelfBot's pickers; its row left the table the two apps share.
- **Gemini 4 Argon**: deprecated 2026-12-01. From 2026-12-15 it cannot be
  picked in AI Studio and API requests route to `gemini-4-carbon` at
  Carbon's rates. Picker-hidden; its row and its dated launch price are
  gone. Its launch rate had ended on 2026-11-30 as the row expected.
- **Opus 4.8's fast mode**: removed by Anthropic on 2026-11-30. A
  `speed="fast"` request to `claude-opus-4-8` answers HTTP 400 "does not
  support the `speed` parameter", with the beta header and without. Its
  fast row left `ANTHROPIC_FAST_PRICING` and the Fast checkbox's version
  gate moved from Opus ≥ 4.8 to Opus ≥ 5. The model itself is unaffected.
- **`grok-build-0.1`** and its `grok-code-fast` aliases: gone from xAI's
  listing and from the docs' price table, HTTP 404 on each id. The two rows
  and the fallback-list entry left. `grok-build-latest`, an alias of
  `grok-4.5`, keeps its own row.

No saved instruction pins any of the four.

### The Model upgrade's Google default moved to Carbon

The default was Gemini 4 Argon at High. With Argon off the picker and the
price table, an upgrade to it would have run unpriced, so the default moved
to **Gemini 4 Carbon at High**: Google's own replacement, the same $4 / $20,
and High is the top of Carbon's ladder (`xhigh` is a 400 on it). This is a
decision made here, not one that was asked for; Model Setup changes it per
instruction, and `UPGRADE_DEFAULT_TARGETS` for all of them. OpenAI's default
stays `gpt-6-astra` Max — `gpt-6.2-astra` is cheaper, but nobody chose it.

### `genie-4` had reached the Google picker

Google lists its world-generation model (video and audio out, the
Interactions API) with no `supported_actions` at all, and the picker's
action test only drops an entry that names actions without
`generateContent`. Its name joined `GEMINI_NON_AGENTIC_SUBSTRINGS`, with
`decision` beside it for the Decisions API model.

### Unchanged, re-read row by row

Anthropic: every row, the Haiku 5.5 second card, the three remaining fast
rows, the web-search fee. OpenAI: every other row and long-context card,
and no picker model on the deprecations page. Google: the 3.6 / 3.8 Flash
promotion (still "through December 31, 2026"), 3.5 Flash-Lite, 3.1
Flash-Lite, 3.1 Pro and its > 200K card, 3 Flash Preview; the three
`-latest` aliases still resolve to 3.1-pro-preview / 3.8-flash /
3.5-flash-lite. xAI: the five picker models line for line against the
listing, `grok-latest` → 4.7, `grok-build-latest` → 4.5. Moonshot: the three
K3 rows with their cache-hit and both write rates; the K2 line's retirement
still reads "late December 2026". Speech-to-text: OpenAI's four per-minute
figures and xAI's $0.10 per hour.

## Verified live through MyAgent itself

Six headless `-l` runs against a scratch share (`MYAGENT_DATA_DIR`), every
tool toggle off, one `run_command` round trip each. Every run completed,
answered `SMOKE_OK_2026 DONE`, showed no warning, and wrote its cost-log
line; each cost line agrees with the row to the cent.

| Model | Calls | First call as MyAgent priced it | Run total |
|---|---|---|---|
| `gpt-6.2-sol` (Low) | 2 | 214 uncached + 7,740 written + 24 out = $0.0200 | $0.0214 |
| `gpt-6.2-astra` (Low) | 2 | 214 uncached + 7,740 written + 24 out = $0.0801 | $0.0858 |
| `gemini-4-carbon` (thinking off) | 2 | 3,145 in + 31 out = $0.0132 | $0.0221 |
| `gemini-4-neon` (Low) | 2 | 3,567 in + 112 out = $0.0124 | $0.0196 |
| `gemini-4-hydrogen` (Low) | 2 | 3,567 in + 79 out = $0.0059 | $0.0095 |
| `gpt-5.6-sol` (Low) | 2 | 3 uncached + 7,951 written + 24 out = $0.0504 | $0.0550 |

Carbon's run carried the notice "Thinking is off: gemini-4-carbon is sent
thinking_budget=0 (no thinking tokens on this tier)". These lines went to
the scratch share's log, not the real one.

The suite: 3,151 tests pass (139 modules), 7 of them new; twelve existing
modules had expectations moved with the tables. `ruff check MyAgent.py
myagent/`: 44 findings, all E402, the baseline. After the change the
inventory of step 1 shows a price row for every picker model on all five
providers.

## Open

- **GPT-6.2 does not cache the system prompt as MyAgent sends it.** OpenAI's
  guide: "Models starting with GPT-6.2 append top-level `instructions` after
  `input`" and, to make them cacheable, "put them in a `developer` message
  as the first item in `input`". MyAgent sends the system prompt as
  `instructions`. Measured above on the same prompt: 3 uncached tokens per
  call on `gpt-5.6-sol`, 214 on both GPT-6.2 tiers — the built-in system
  prompt, billed at the full input rate on every call. With an instruction
  whose skills put tens of thousands of tokens in the system prompt, that
  is the whole of it, every call. The prices are right; the request shape
  costs more than it needs to. Not changed here: it is a change to the
  OpenAI request builder, not to a price.
  **Closed 2026-12-21**, when GPT-6.3 Astra was wired and measured to do the
  same: from GPT-6.2 on MyAgent sends the system prompt as that leading
  `developer` message (`docs/gpt-6-3-astra-2026-12-21.md`).
- **`xhigh`** is a thinking level on Neon and Hydrogen. MyAgent's Gemini
  ladder ends at High and does not offer it.
- **Dates to re-read**: the Healthcare configurations' promotional prices
  (through 2026-12-31 at least); the Gemini Flash promotion, which the dated
  row ends by itself on 2027-01-01; Argon's routing on 2026-12-15; the K2
  line's retirement at the end of December.
- **Speech-to-text**: OpenAI's deprecations page gives `whisper-1`,
  `gpt-4o-transcribe` and `gpt-4o-mini-transcribe` a shutdown date,
  2027-02-26. Their prices are unchanged and Voice Setup's lists were left
  as they are.
- **macOS**: nothing here is platform-specific, and nothing was run there.

## Re-running

The listing script is not kept: it is the five fetchers on a bare host plus
`_get_pricing` per served id, and the memory note
`model-audit-probe-technique` has the recipe. Two things learned this time:
Git Bash's `curl` fails with error 43 on `ai.google.dev`, `platform.kimi.ai`
and `docs.x.ai` (now `docs.grok.com`) — fetch them with Python — and each of
Google's docs pages has a whole-page `.md.txt` copy that a script can read
section by section.
