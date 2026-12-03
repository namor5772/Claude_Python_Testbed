# `skill-creator`: Claude's skill for making skills, adapted to MyAgent (2026-12-03)

The request: *"create a MyAgent skill called skill-creator which is a copy of the skill-creator skill
available in Claude Code. Make any adjustments you need to make applicable to the MyAgent Harness."*

The skill is in the shared tree, **`<OneDrive>/MyAppShare/skills/skill-creator/`** (META section, mode
`on_demand`), not in this repository, like every skill. No code in `myagent/` changed. This file is the
record: what the skill is, what had to change and why, what the live trials found, and what is unrun.

## What it is

Anthropic's `skill-creator` (in Claude Code: `anthropic-skills:skill-creator`, Apache License 2.0) is a
method: capture intent, draft a skill, run realistic test prompts **with the skill and without it**, grade
the results against assertions, benchmark them, show the user the outputs in a browser page and take
their feedback, improve, repeat; then tune the description that makes a run pick the skill up.

The MyAgent version keeps the method and most of the text. A run that has it (and the Meta tools):

1. interviews through `user_prompt`, and drafts the skill with `manage_skills` (kept `disabled` while it is
   being developed);
2. saves test cases with the skill (`evals/<case>/prompt.md`, `expected.md`, `assertions.md`, `files/`);
3. plans an iteration with the bundled `scripts/workspace.py`, creates one temporary `ZZ_…` instruction per
   test run with `manage_instructions`, and launches them all in one turn with `run_instruction`;
4. collects each run (`workspace.py collect`: transcript, seconds, tokens and **cost** from the chat file
   and the API cost log), grades, aggregates (`scripts/aggregate_benchmark.py`) and serves the review page
   (`eval-viewer/generate_review.py --background`);
5. waits for the user at a `user_prompt`, reads `feedback.json`, improves, repeats;
6. optionally tunes the on-demand description with probe runs;
7. registers the skill in the instructions that will use it, deletes its `ZZ_…` instructions, and reports.

To use it: switch `skill-creator` on (on demand) in an instruction that has **Meta** ticked — Skills
Manager, Cycle Mode, then SAVE the instruction — and ask for a skill. It is off in every instruction until
then, as any new skill is. `Teach_Skill` remains the lighter route (learn a task once, write it down, no
test loop).

## What is in the folder

| File | Origin |
|---|---|
| `SKILL.md` (501 lines) | the original's text, rewritten for MyAgent |
| `agents/grader.md`, `comparator.md`, `analyzer.md` | the original's, with a MyAgent note, MyAgent tool names, cost among the metrics |
| `references/schemas.md` | rewritten: MyAgent's test-case layout, `runs.json`, `timing.json`, `cost_usd`, probes |
| `references/myagent-harness.md` | new: the detail behind the steps (runner instructions, launching, baselines, judge runs, probes, cleanup, what bites) |
| `references/origin-and-changes.md` | new: the licence notice, the change table, what was tested |
| `scripts/workspace.py` | new: `paths`, `snapshot`, `plan`, `probes`, `collect`, `add-input`, `blind` |
| `scripts/aggregate_benchmark.py` | the original's + cost, the model from `timing.json`, a derived summary, automatic notes, UTF-8 |
| `eval-viewer/generate_review.py`, `viewer.html` | the original's page; the server half rewritten (`--background`, `--stop`, idle end), a cost row, MyAgent wording |
| `tests/test_workspace.py`, `tests/test_pipeline.py` | new: the scripts' tests (temporary folders, no model) |
| `LICENSE.txt` | the original's Apache-2.0 text |

Not carried over: `run_eval.py`, `run_loop.py`, `improve_description.py`, `generate_report.py` (all built on
`claude -p`), `package_skill.py`, `quick_validate.py`, `utils.py`, `assets/eval_review.html`, and the
Claude.ai and Cowork sections.

## The adaptations, and why

| The original assumes | MyAgent has | So the skill |
|---|---|---|
| A skill is files you write; packaging makes a `.skill` | The store writes `SKILL.md` and holds the library in memory; a skill is off in every instruction until its `skill_modes` lists it | writes through `manage_skills` only, and ends with a **register** step in place of packaging |
| Subagents | `run_instruction`: a saved instruction run as a child process, loaded as saved | makes one `ZZ_<skill>_<case>_<config>` instruction per run (skill mode, model and tools live on the instruction) |
| A task notification with time and tokens | A chat file per run and one cost-log line naming it | `workspace.py collect` reads both; cost in US dollars is a fourth benchmark metric |
| Work goes on while subagents run | A waited child blocks the run | assertions are drafted before launching |
| A workspace beside the skill folder | Every folder in the skills tree is taken for a skill | `<share>/general/skill-creator/<skill>-workspace/` |
| `claude plugin eval` case folders | nothing that reads them | `prompt.md` / `expected.md` / `assertions.md` / `files/` |
| `nohup … &`, `kill`, `lsof` | `run_command` waits for a command and confirms `Start-Process` / `Stop-Process` / `kill`; no `lsof` on Windows | the review server detaches itself (`--background`), is asked to end with a token (`--stop`), and ends itself when idle |
| `claude -p` to test whether a description triggers | The on-demand index and `get_skill` | probe runs: the query alone as a child run with the changing tools blocked; `collect` reports who called `get_skill` |
| Test tasks are file tasks in a sandbox | A child run has the owner's real tools and accounts | sorts test cases into safe / not safe before anything runs |

## What the live trials found

Everything below was found by running it, in a scratch share (`MYAGENT_DATA_DIR`), and is why the skill
reads as it does.

**1. A baseline that knows it is the baseline.** The first design told a run to save into
`…/iteration-1/<case>/without_skill/outputs` and gave it an input file inside the skill's own folder. The
baseline run (Haiku 5.5) searched that folder, listed `SKILL.md` and `assertions.md`, and reported: *"I did
not open the skill's own instructions, since this was a run without the skill."* It had read its condition
from a path and had the answer key one `read_file` away. Since then `plan` gives every run a folder of its
own under the system's temporary folder (`<temp>/myagent-runs/<8 hex digits>/` with `inputs/` and
`outputs/`), nothing a run is told names the skill, the configuration or a test, the snapshot leaves the
test cases out, and `collect` flags a run that reached the test cases, the workspace or (a baseline) the
skills library as `contaminated`. Anthropic's original has the same leak (the output folder it hands a
subagent is `…/without_skill/outputs/`).

**2. Confirm Command dialogs from hidden runs.** In the first run of the whole skill a test run listed a
folder with `Get-ChildItem -Recurse`: MyAgent's Confirm Command dialog opened, from a headless child, and
the run sat there until it was stopped. The run doing the testing then wrote its grading files with
`Set-Content` and sat at a second dialog. Fixes: the plan's `extra_text` tells a run that nobody can
confirm a command and names the commands that need confirming on that system; `SKILL.md` tells the
skill-creator run the same and to write files with `write_file`; `collect` says when a run ended in the
middle of a tool call, and which; `plan --attended` leaves the note out for runs the user watches. The
skill's own seventeen command forms match none of `COMMAND_CONFIRM` / `COMMAND_BLOCKED`.

**3. A model passed to `create`.** In the second run the model passed `provider` / `model` / the thinking
fields to `manage_instructions create`, which ignores them (it copies the calling run's), so the first pair
of test runs ran on Sonnet instead of Haiku. The text now makes the model a second, separate call, says
`create` ignores those fields, and `collect` prints the `models` the runs really used.

**4. Smaller things.** A grading file written with the expectations only showed as 0%: the benchmark script
now derives the summary. The run lost the path of the review script: `collect` now ends with the next two
commands, with their real paths. It skipped the analyst notes: the script writes the countable ones itself
(an assertion every configuration passes tells nothing apart). To repeat a run it planned a whole new
iteration: the text now names `collect --redo`. Gemini reuses tool-call ids, and OpenAI / xAI turns are
saved twice in a chat file (normalised and raw): the transcript writer handles both.

## Verification

- `tests/test_workspace.py` and `tests/test_pipeline.py` (in the skill) pass, from the scratch copy and
  from the installed one. They cover every `workspace.py` command, the chat parser over 400 real chats of
  five providers, the benchmark, and the review server started exactly as `run_command` starts a command
  (PowerShell, both pipes captured: it returns in about a second). Both tabs of the review page were
  rendered in a headless browser and looked at.
- Child runs, live (Haiku 5.5): a with / without pair (the skill loaded on demand, 5 of 5 against 0 of 5),
  two description probes (the matching request loaded the skill, the near-miss did not, each stopped at its
  first question by the empty relay reply).
- The skill driving a run, live (a Sonnet 5.5 instruction with the skill on demand, given an ordinary
  request, its dialogs answered through `--relay-dir`), three times: the first stopped by hand at the two
  dialogs of finding 2; the second completed (create a skill: tests, grading, benchmark, review page,
  feedback read from the page and applied, registration, clean-up, a plain report); the third completed
  without a wasted step (improve a skill against its old version: snapshot, 5 of 5 against 3 of 5).
- Installed through MyAgent's own loader, layout and writer (`load_skills_tree`, `file_page`, `save_skills_tree`
  — what `manage_skills create` with `section` does): the 21 other `SKILL.md` files byte for byte as before,
  the five after META differing only in their `order:` line.
- Cost of the live trials: about US$1.15 on the Anthropic key (the parent runs $0.30, $0.50 and $0.24; a
  Haiku test run $0.001–0.003). These runs wrote their cost lines to the scratch share, so the Cost Log
  viewers do not show them.

## Not run / open

- macOS: nothing was run there. The scripts are written for it (`start_new_session`, the bash launch in the
  test, the macOS confirm-command list); the tests say so.
- A provider other than Anthropic driving the skill. Only the chat parser was exercised on other providers'
  chats.
- A blind comparison and a judge run carried out by a model (the `blind` command and the judge recipe are
  tested as scripts and written down, not driven by a run); test runs that use the Desktop or Browser tools;
  more than one round of description tuning.
- Nobody but the model has used the review page in a browser: in the trials it was served with
  `--no-browser` and reviewed through its two HTTP requests.
- `claude_code_mcp/link_skills.ps1` was not run, so the skill has no junction under `~\.claude\skills`:
  Claude Code has Anthropic's own. The script links every skill folder, so a later run of it will link this
  one too; its description tells a Claude Code session which one to use.
- Claude Code sessions' MyAgent MCP servers that were already running hold the tree as it was: they do not
  list `skill-creator` until they reconnect.

## Seen in MyAgent on the way (fixed the same day)

Left alone while the skill was made, then fixed at the user's request the same day:
`docs/unattended-run-fixes-2026-12-03.md`. As they were found:

- **Two runs of one instruction started in the same second share a chat file.** A run's chat is named
  `<instruction>_<date>_<time to the second>`; both pairs of parallel children here got the same stamp. The
  skill avoids it by giving every run its own instruction; a parallel fan-out of one instruction would lose
  a transcript. *Now: a run claims its name on disk, and the second is named `…_2`.*
- **`manage_instructions create` accepts and ignores model fields without saying so** (finding 3). A line
  in its reply, or honouring them, would save a model the mistake. *Now: it does both.*
- **A headless child's Confirm Command dialog waits for good**, on a screen where nothing else of that run
  is visible (finding 2). `run_instruction`'s `answers` reach only Agent Requests. *Now: a child given
  `answers` is not asked at all (refused at once, and told), and any other headless run's dialog names the
  run, counts down five minutes and is then refused.*

The skill's text was brought into line (it says what a MyAgent older than this does, too: the other
machines run the old code until their next `git pull`), and its `workspace.py` reads a numbered chat name.
