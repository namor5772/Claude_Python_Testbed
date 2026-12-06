# The names `get_skill` offers are fixed for the length of a run (2026-12-05)

A run that builds or re-modes a skill no longer rewrites its own prompt cache and loses its
earlier thinking each time the skill's mode changes. MyAgent fixes the list per run, SelfBot per
reply. Creating a skill is unaffected.

## What was seen

The chat `JustChat_NOTALK_2026-12-05_133419` (81 calls, US$56.99; Sonnet 5.5 upgraded to Fable 5.2
at Max from call 9) built the `new-recurring-payment` skill. Five times its output pane said:

```
API dropped 53 replayed thinking block(s) — earlier history changed since they were written;
the model continues without that reasoning (not billed, and the text and tool history is intact).
```

Each line followed a `manage_skills: update` (the last one also a `manage_instructions: update`).

| Call | The skill's mode became | Blocks dropped | Prompt cache | Cost of the call |
|---|---|---|---|---|
| 62 | on_demand | 53 | rewritten in full (383,765 tokens) | $4.67 |
| 63 | disabled | 1 | read (534,181 tokens, still warm) | $0.39 |
| 65 | on_demand | 55 | rewritten in full (416,800) | $4.26 |
| 75 | disabled | 8 | rewritten in full (583,509) | $5.99 |
| 80 | on_demand | 59 | rewritten in full (459,636) | $4.61 |

The four full rewrites cost $19.54. A neighbouring call that read the cache cost $0.21 to $0.56.

## What the message means

- On each call a model writes reasoning ("thinking blocks") before it acts. MyAgent sends those
  blocks back on every later call so the model can see its own earlier reasoning.
- On Fable 5.1 and later, a block is bound to everything that preceded it in the request. The
  order of a request is tools, then the system prompt, then the messages. If any of that changes,
  the block no longer matches.
- MyAgent asks the API to drop a block that no longer matches and go on
  (`block_binding.prefix_mismatch_behavior: "drop_block"`), instead of failing the call. The line
  in the pane reports each such drop (`input_transformations`, reason `prefix_binding_mismatch`).
- A dropped block is not billed. The cost is elsewhere: the same change invalidates the prompt
  cache, so the whole prompt is written again at the cache-write rate ($10 per million tokens on
  Fable 5.2) instead of read at $0.20.

## The cause

The `get_skill` tool carries the names of the on-demand skills in its schema (an `enum`).
`_get_tools` built that list from the live skills before every call. `manage_skills update` with
a `mode` changes the live skills at once, so a skill moving to or from `on_demand` changed the
tool list between two calls of one run — and the tool list is the first thing in the request.

The run changed the new skill's mode five times: created `disabled`, then `on_demand`, `disabled`,
`on_demand`, `disabled`, `on_demand` (read from the tool calls in the chat's `.json`). So there
were two tool lists, and the counts in the table alternate: going back to a list makes the blocks
written under it readable again and the other list's blocks unreadable. Call 63 was cheap because
the cache written under the first list was less than five minutes old.

The system prompt has been fixed per run since 2026-09-29 for this same reason
(`tests/test_system_prompt_freeze.py`). That fix covered the prompt's own listing of the on-demand
skills and missed the copy of their names in the tool schema, which sits ahead of the prompt.

## The fix

- `StreamingMixin._on_demand_skill_names()` returns the live names.
- `stream_worker` stores them in `_run_get_skill_names` right after the system-prompt freeze, and
  `_end_run` clears it beside the thaw.
- `_get_tools` sends a copy of the stored list while it is set, and the live names otherwise (the
  Debug dump uses the same builder).
- SelfBot has the same three steps in `SelfBot.py`, per reply.

What did not change, by the user's condition that creating a skill must be unaffected:

- `manage_skills` writes the live skills and their files as before; its result text is the same.
- `get_skill`'s lookup in `_execute_tool` still reads the live skills. A skill made on demand
  mid-run is returned when asked for by name, and one disabled mid-run is refused.

What a run will notice:

- A skill switched to on-demand mid-run is not in the offered list until the next run.
- A run that starts with no on-demand skill has no `get_skill` tool for its whole length.
- In SelfBot the list follows the live skills between two replies, so a mode changed in one reply
  still changes the tools of the next message.

## Tests

`tests/test_get_skill_names_freeze.py` (12): the list outside a run, the fixed list against a mode
change in either direction, a run that started with none, the stored list not handed out for
editing, `get_skill` still reading the live skills, the real `stream_worker` sending the same tools
on both calls of a run whose tool call changes a mode, the list let go at the end of a run and of a
failed run, and SelfBot's three. The suite is 140 modules / 3,163 tests; ruff is at its baseline.

## Looked at since

**2026-12-06: a Fable run with the fix loaded, which does not test it.** The user asked whether
an expensive run showed the problem again. The chat
`Reconcile_Banking_Transactions_2026-12-06_084811` is 174 calls and US$21.45:

| Part of the run | Model | Calls | Cost |
|---|---|---|---|
| The reconciliation | Haiku 5.5, High | 1 to 107 | $0.84 |
| A follow-up asked in the same run: to update the skills from what the run had learned | Fable 5.2, Max, after the model upgrade | 108 to 174 | $20.45 |
| Remembering the conversation | Sonnet 5.5 | 1 | $0.16 |

- **The problem did not occur.** The transcript has no "API dropped …" line. Only two calls
  wrote the whole prompt to the cache: call 1, and call 108, the upgrade. Each of the 66 calls
  after the upgrade read the previous call's cache. The MyAgent that ran it had been started
  after the fix was written.
- **That is not a confirmation.** The run made seven `manage_skills: update` calls on Fable, and
  each changed a skill's text only. None changed a mode, so the tool list never changed, and the
  code as it was before the fix would have behaved the same.
- **Where the money went.** Of Fable's $20.45, $9.50 was output and thinking (237,523 tokens),
  $5.58 cache reads (every call reads the whole conversation again, which grew from about 200K
  to 537K tokens) and $5.37 cache writes, $2.02 of them call 108 writing the 201,635 tokens of
  history into the new model's cache. The expense was the follow-up itself, asked of a long run
  on the upgrade model at Max. Nothing was at fault.
- **A model upgrade showed no "API dropped …" line** in either run (Sonnet 5.5 to Fable 5.2 on
  2026-12-05, Haiku 5.5 to Fable 5.2 on 2026-12-06). What it cost each time was one write of
  the whole prompt, the new model being unable to read the earlier model's cache.
- **How to read a run for this fault:** a healthy call's cost line shows a small `cache_write`
  beside a large `cache_read`; the fault shows the whole prompt under `cache_write` and nothing
  read. A model upgrade gives that shape once.

## Open

- No live run on a Fable model has changed a skill's mode since the fix: the run above changed
  none. The first that does is the confirmation: no "API dropped …" line after a
  `manage_skills: update` that changes a mode.
- Two other causes of the same line are unchanged in the code: the context-overflow trim
  (earlier history cut) and a model upgrade or refusal fallback (blocks written by another
  model). Neither of the two upgrades looked at showed the line (above); why not was not looked
  into.
- Anything else that makes `_get_tools` depend on something a run can change would bring this
  back. The mail tools' `account` lists are read per call; nothing in a run changes them today.
- macOS unrun.
