# Three fixes for runs nobody is watching (2026-12-03)

The request: *"Fix the three MyAgent issues you noticed"* — the three things the live trials of the
`skill-creator` skill ran into the same day and left alone (`docs/skill-creator-skill-2026-12-03.md`,
its last section). All three show up when one run starts others, or when a run has no person at it.

| | What happened | What happens now |
|---|---|---|
| 1 | Two runs of one instruction started in the same second were given one chat name and wrote the same two files: one transcript lost, two cost-log lines naming one chat | The name is claimed on disk as it is given; the second run is named `…_2` |
| 2 | `manage_instructions create` accepted `provider`, `model` and the thinking settings and dropped them without a word: the new instruction got the calling run's | A given setting is stored, the omitted ones are the calling run's, and the reply says which were which |
| 3 | A confirmation dialog of a headless run waited for good, on a screen where nothing else of the run showed | It waits five minutes, says which run asks and counts down; then the action is refused and the model is told that nobody decided |

## 1. A chat name is claimed

A run's chat is `<Instruction>_<YYYY-MM-DD_HHMMSS>.json` + `.txt` (`chat_mixin._name_run_chat`). The stamp
counts seconds, and a parallel `run_instruction` fan-out starts its children within one: both pairs of
parallel children in the skill trials had the same stamp.

`_claim_chat_name` now creates the name's `.json` with `O_CREAT | O_EXCL` — of two processes exactly one
succeeds, the idiom `_claim_instance_number` uses for instance slots — and the one that finds it taken
tries `<name>_2`, `_3` … The file it makes is a chat with no messages (`name`, `agent_instruction_name`,
`messages: []`): a MyAgent chat to `datapaths._is_myagent_chat`, "a run that has not saved yet" to
`memory.read_chat_transcript`. The run's first save replaces it.

- The name's form is unchanged unless two runs really collide; then the box, the files and the cost log's
  CHAT field all carry the numbered name.
- A **typed** name is never claimed: the user chose it, and the next run still overwrites it.
- A claim no save ever used is removed — the box renamed or emptied before the first save (ten seconds),
  or the run restarted before one — so a rename leaves no empty chat (`_release_chat_claim`). A run killed
  before its first save leaves the empty file: that is what happened.
- A folder that cannot be written leaves the name unclaimed and the run goes on, as before.
- Two **machines** starting one instruction in the same second still produce a OneDrive conflict copy
  (`<stem>-<Computer>.json`); nothing local can see that coming, and nothing is lost by it.

## 2. `create` takes the model settings it is given

The schema of `manage_instructions` has always listed nine model settings — `provider`, `model`,
`temperature`, `thinking_enabled`, `thinking_effort`, `thinking_budget`, `thinking_mode`, `text_verbosity`,
`fast_mode` — each described as *"optional for update; create inherits current"*. A model reads that as
"optional", passes them to `create`, gets *"created successfully"* — and the instruction is on the calling
run's model. In the trials a Sonnet run asked for Haiku test instructions and tested on Sonnet.

Now a given setting wins and is stored exactly as `update` stores it (`thinking_mode` lower-cased); the
ones a call omits are the calling run's, as before (the instruction's own during a model upgrade, never
the upgrade's). The reply of a call that names any of them ends with which were which:

> Instruction 'New' created successfully. Model settings: Anthropic / claude-haiku-5-5 — model, thinking_mode
> as given; provider, temperature, thinking_enabled, thinking_effort, thinking_budget, text_verbosity,
> fast_mode from this run.

A call that names none gets the reply it always got. Refused, with nothing written:

- a provider MyAgent does not have;
- a model that is not a name;
- **another provider's name with no model** — the model would be this run's, which that provider does not
  serve, and a run of the new instruction would quietly get the provider's default (the fallback in
  `_restore_model_params`).

The upgrade target is checked against the provider the entry ends up with. `update` is as it was. The nine
schema descriptions now read *"optional; create uses this run's when it is omitted"*.

## 3. A confirmation that nobody answers

A command matching a `COMMAND_CONFIRM` pattern, and a mail tool that sends, trashes or deletes a label,
wait for a person's Allow. A run started at its window has one. A `--headless` run may not, and its dialog
waited for good. In the trials a hidden test run issued `Get-ChildItem -Recurse`, and then the run testing
it wrote a file with `Set-Content`: two dialogs with nothing to say which run they belonged to, each
holding up everything behind it until it was stopped by hand.

**How long a confirmation waits** (`safety_mixin._confirm_wait_limit`):

| The run | Waits |
|---|---|
| started at its window (START, or `-l` without `--headless`) | for as long as it takes — unchanged |
| started unattended: `--headless`, or `--result-file` | 300 seconds (`UNATTENDED_CONFIRM_WAIT_S` in `constants.py`) |
| started with `--confirm-wait SECONDS` | that long, whatever kind of run |
| started with `--confirm-wait forever` | for as long as it takes — the old behaviour, asked for |
| started with `--confirm-wait 0` | not at all: no dialog, refused at once |

**With a limit**, the dialog (`_confirm`) says who asks when the run is headless — *Asked by the headless
run of "Name" (MyAgent process 1234).* — and shows *No answer: refused automatically in 4:59. A key or a
click here starts the count again.* A key or a click means somebody is reading, so the dialog is only
ever taken away from a screen nobody is at. When the time is up it closes itself and the action is
**refused** — never approved.

**The model is told what happened**, because *"Command was rejected by the user"* would be a decision
nobody made, reported on as one:

> Not run. The command needs a person's approval (confirm pattern: …), and nobody answered the dialog within
> 5 minutes. Nobody approved it and nobody refused it. Do not send it again in this run, and do not reword
> it to get it past the check. If one of your other tools does the step without an approval (read_file,
> glob_files, grep_files for reading and listing; write_file, edit_file for writing a file), use that tool;
> otherwise leave the step out and say so in your final answer.

A mail tool's *"user denied: …"* gets a bracketed sentence to the same effect added in the dispatch
(`streaming_mixin._with_confirm_note`, which the three mail branches call the tool through: the fifteen
call sites are untouched, and the reason belongs to that one call). The pane, and so the
transcript, gets a `⚠ Not confirmed — <why>: <what> was refused.` line. A person's Deny keeps its old words.

**One unanswered confirmation is taken as nobody being there**: the run's later ones are refused without a
dialog, so a run stalls once, not once per command. A new run asks again.

**`run_instruction` with `answers`** launches the child with `--confirm-wait 0`: the tool's description
has always said such a child *"never waits on a dialog"*, and now that is true of its confirmations as
well as its questions. A child without `answers` has the default (five minutes, it is headless).

**Mail confirmations** follow the same limit. The platform's Yes / No box cannot close itself, so a run
with a limit is asked through MyAgent's own dialog instead (`mail_common.confirm_action` →
`_confirm_mail_action`); a run with none keeps the platform's box.

**Unchanged:** a run at its window; an Agent Request, which still waits for its answer in every kind of run
(it is relayed, spoken and repeated — a confirmation is none of those); the Safety dialog's bypasses, which
run an action unasked as before; `blocked_tools`; SelfBot (its own dialog, the platform's box for mail);
the Claude Code MCP server (deny by default); Heartbeat's command line — a run started from the phone is
headless, so it gets the five minutes.

### Decisions here that are mine, and easy to change

Nobody reviewed these; each is one line.

1. **Five minutes** as the default for an unattended run (`UNATTENDED_CONFIRM_WAIT_S`). A scheduled job
   that used to sit at a dialog until someone came back now goes on without that step after five minutes
   and says so. `--confirm-wait forever` on that job's command line restores the wait.
2. **After one unanswered confirmation the run stops asking.** Without it a run with three such commands
   stalls fifteen minutes and a waited child outlives its parent's timeout.
3. **Mail confirmations are included.** Leaving them out would have left the same hang behind another
   door; the cost is that an unattended run's mail confirmation looks like the command one, not like the
   platform's box.
4. **A confirmation is not relayed to the phone and cannot be answered by a parent's `answers`.** Approving
   a shell command from Telegram, or by a model on a person's behalf, is a different thing from waiting
   less long, and is the owner's to ask for.

## Verification

- **Tests** — 94 new, 3,144 in 139 modules, all passing; `ruff check MyAgent.py myagent/` at its baseline
  of 44.
  - `tests/test_chat_autoname.py` (+16): the empty chat the claim makes, two and three runs with one stamp,
    an earlier chat of that name passed over untouched, a typed name unclaimed, the file named as the save
    names it, the first save spending the claim, a rename and a restart before any save, another run's
    claim never removed, a folder that cannot be written, sixteen threads claiming at one moment. Every
    test that names a run now works in a temporary chats folder.
  - `tests/test_create_model_fields.py` (27): none / all / some given, false and zero as values, null as
    nothing, the lower-casing, create and update storing alike, the reply's wording, during a model
    upgrade, the three refusals with nothing written, the upgrade target, the dispatch, the schema.
  - `tests/test_confirm_wait.py` (51): the policy table, the flag's parser, a mistyped value starting
    nothing (the real `MyAgent.py`), the refusals before any dialog, `run_command`'s reply, and the **real
    dialog on a transparent root** — it closes itself, the next one is not shown, Allow / Deny / Escape /
    [X] are a person's, who asks and the time left, the two added lines wrapping to the dialog's width, a
    key and a click starting the count again, no clock with `forever`, the mail action through the same
    dialog, a build that fails — then the mail path, the note in the dispatch (a tool that raised does
    not hand its reason to the next one), and `run_instruction`'s flag.
- **Live, on the laptop, in a scratch share** (`MYAGENT_DATA_DIR`; Haiku 5.5):
  - four headless runs of one instruction started together all drew the stamp `104339` and wrote
    `…104339`, `…104339_2`, `_3`, `_4` — four transcripts, four cost-log lines each naming its own;
  - `--confirm-wait 0`: no dialog, the run over in 11 seconds, the ⚠ line in its transcript, the model
    handed the text above;
  - `--confirm-wait 4`: the dialog appeared, closed itself, the command was refused and the run completed,
    with 3 seconds of run time booked — the wait is not counted;
  - `--confirm-wait 12`: the dialog was **answered by a person with Allow** before it ran out, and the
    command ran. Not what the run was for, and a fair check of the other half: an answer still counts;
  - `create` with a model, through the MCP server's window-less host (all 29 mixins) against the scratch
    store: stored as given, the reply as above, another provider without a model refused.
  - Cost of the live runs: under one US cent, logged in the scratch share.

## Not run, and open

- **macOS**: nothing here was run there. The claim is `os.open(O_EXCL)`, the dialog plain Tk; the tests
  that need a display skip without one.
- **The five-minute default was not sat through**: the live runs used 4 and 12 seconds. The default is
  pinned by the tests.
- **A timed mail confirmation, live.** The dialog is the command's (run on real widgets in the tests); no
  headless run was made to send or trash mail.
- **A run started from the phone** (Heartbeat) was not launched to meet a confirmation.
- **Providers other than Anthropic**: the texts are tool results, the same for every provider; only
  Anthropic ran.
- **The other machines** get this at their next `git pull`. Until then a run there behaves as before, and
  the two skills that describe these behaviours say both.
- **Scheduled jobs** were not changed. One that depends on a person coming back to a dialog now needs
  `--confirm-wait forever` in its command line; one that should never wait can take `--confirm-wait 0`.

## The two skills that described the old behaviour

Both live in the OneDrive tree, not here.

- `skill-creator`: its test runs are launched with `answers`, so they are no longer asked to confirm
  anything; the text about a dialog "you may have to answer", about `create` ignoring the model and about
  never launching one instruction twice in a turn now gives the new behaviour first and the old one for a
  machine that has not been updated. `scripts/workspace.py` reads a numbered chat name.
- `myagent-control-surface`: the flag, `create`'s settings, the claim.
