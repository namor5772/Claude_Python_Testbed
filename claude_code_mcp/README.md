# MyAgent tools in Claude Code

`server.py` publishes MyAgent's whole tool catalogue to Claude Code as a
Model Context Protocol server. It is its own folder of the repository and
changes nothing in MyAgent: it imports the `myagent` package read-only, builds a
headless host from the same mixins MyAgent's `App` class is made of, and
routes every call through MyAgent's own dispatcher (`_run_tool`). The Tk-bound
methods (the confirmation dialogs, the Agent Request dialog, the clipboard,
the Skills Manager refresh) are overridden on the subclass.

## Registered

From the repository root, once per machine:

    claude mcp add --scope user myagent -- "$PWD/.venv/bin/python" "$PWD/claude_code_mcp/server.py"

Tools appear in Claude Code as `mcp__myagent__<name>` (105 since 2026-12-11,
when `edit_image` joined — an image file edited with Pillow; 104 from 2026-11-30,
when `manage_system_prompts` joined — the named system prompts MyAgent's
instructions can use: list, read, create, update, copy, delete; 103 from
2026-11-29, when `manage_memories` joined; 102 from 2026-11-18, when `excel_table`,
`excel_freeze_panes` and `excel_zoom` did — 99 until then; the same on
the Mac Mini and the Windows laptop: desktop, browser, Excel, camera + microphone,
Gmail / Proton / Outlook, read_document, the file tools, run_command,
web_search / fetch_webpage,
csv_search, manage_instructions / manage_skills / manage_memories /
run_instruction, get_skill). `manage_memories` reads and writes what MyAgent's
instructions remember (`<OneDrive>/MyAppShare/memory`) by NAME — the server is
no run of an instruction, so it has no memory of its own and a call must say
which (`"shared"`, or a memory's name); it cannot delete one or roll one back.
Left out on purpose: `find_element` (Gemini's pointing API), `user_prompt`,
`upgrade_model` and `conversation_cost` (controls and the account of a
MyAgent run — there is no run here), and MyAgent's own MCP
servers (register those in Claude Code directly).

## Confirmations

MyAgent asks a person before a mail send, reply, draft send, trash or label
deletion, and before a confirm-pattern command (`rm`, `mv`, …). No MyAgent
dialog can open here, so a confirmation is answered by a policy — the
variable `MYAGENT_MCP_CONFIRM`, read once when the server starts
(`confirm_policy.py`, the pure half of `server.py`):

| Value | A mail send / reply / draft send / trash / label deletion | Every other confirmation |
|---|---|---|
| unset, or `prompt` — the default since 2027-01-01 | **Claude Code asks the user, on every call; then granted** | refused |
| `allow` | granted, nothing asked by the server | granted |
| `deny` — the default until 2027-01-01 | refused | refused |

A value that is none of the three is `deny` (the server's log names it): a
typing mistake never opens a gate. Why the default changed, what was measured
and what is still open: `docs/mcp-mail-approval-prompt-2027-01-01.md`.

### The default: Claude Code asks

The fifteen mail tools that ALWAYS confirm — `send`, `reply`, `send_draft`,
`trash` and `delete_label` of `gmail_`, `proton_` and `outlook_`, by
MyAgent's own three `*_CONFIRM_TOOLS` lists — carry
`_meta["anthropic/requiresUserInteraction"]: true` in `tools/list`. Claude
Code then shows its permission prompt on every call of one: in every
permission mode, `auto` and `bypassPermissions` included, with no "don't ask
again", and an allow rule does not skip it. One keypress, as MyAgent's dialog
is one click. Where nobody can answer (`claude -p`, `dontAsk`) Claude Code
refuses the call itself, before it reaches the server.

A call that arrives was therefore put to a person, and the server grants its
confirmation — under three rules:

- **Only to a client known to ask.** The server reads what the client said
  of itself at initialize and grants to `claude-code` 2.1.292 or later — the
  release from which nothing skips a marked tool's prompt: no permission
  mode, no allow rule, no hook answering `allow`, no mod's approval (the
  marker itself is older, named in the notes of 2.1.246; the behaviour was
  measured on 2.1.358). An older Claude Code, and any other client — the
  smoke scripts, the one-call client below without `allow` — may not know
  the marker, or may let something skip its prompt, and is refused.
- **By the tool that was called, never by the key a confirmation asks
  under.** `proton_modify_labels` moving mail to Trash or Spam asks as
  `proton_trash`; it carries no marker, so nobody was asked, and it is
  refused. Use the account's `*_trash` tool, which is asked about.
- **A confirm-pattern command stays refused.** The marker is per tool and
  `run_command` confirms only for some commands: marking it would ask about
  every one. Claude Code's own Bash tool is the way for such a command.

The server's `instructions` (what Claude Code passes to the model at the
start of a session) say the same in a few lines, and that the prompt is the
confirmation: for an action the user asked for, no second question in the
conversation is needed.

What this does NOT cover, by Claude Code's own design: code the user installs
into it. A mod's own calls (`$.mcp.call`) raise no permission prompt, and an
Agent SDK application answers for its user in its `canUseTool` callback; a
call of either kind reaches the server like a prompted one and is granted.
The gate holds against the model in every permission mode — not against a mod
or an application someone chose to install.

### `allow` and `deny`

    claude mcp remove myagent -s user
    claude mcp add --scope user -e MYAGENT_MCP_CONFIRM=allow myagent -- <python> <server.py>

`allow` grants every confirmation and marks nothing, so Claude Code's own
per-call permission prompt is the only gate — and a session in
`bypassPermissions` mode shows none, while one in `auto` mode leaves the
decision to a classifier, not to a person. `deny` refuses every confirmation.

### A refusal is nobody's decision

A refusal names the dialog MyAgent would have shown ("Send a Proton email
from roman1@ri.com.au?") and says, in MyAgent's own words for a confirmation
no person answered, that nobody decided:

    user denied: proton_send was rejected by the user
    [This was not a person's decision: the action needs a person's approval, and …
    Nobody approved it and nobody refused it. Do not try it again in this run; …]

The first line is the mail tool's own and not the server's to change; the
bracket is added by MyAgent's dispatcher from the reason the server leaves in
`_confirm_refusal`. A call the USER declines at Claude Code's prompt never
reaches the server: Claude Code reports that one, and it was a person's
decision.

`COMMAND_BLOCKED` patterns are refused either way, inside MyAgent's
`run_powershell`. Note that list is Windows-shaped; `rm -rf /` is a CONFIRM
pattern (`\brm\b`), not a blocked one.

### One call granted, the registration kept

Since 2027-01-01 this route is needed only where Claude Code cannot ask: a
client that is not Claude Code, a headless run, a confirm-pattern command
through `run_command`. It has no human gate of its own — the only check on it
is Claude Code's permission prompt for the command that runs the script; a
session in `bypassPermissions` mode shows none, and one in `auto` mode leaves
that decision to a classifier.

The policy is read from the environment once, at import, so a separate client
process that spawns `server.py` with the variable set grants confirms in THAT
child alone — the registered server keeps its own policy (deny-by-default
when this was written). Verified
2026-11-07: a `proton_send` the registered server had refused, sent this way
from the same Claude Code session once the user had asked for it explicitly.
From the venv, in the repo root:

    import asyncio, os, sys
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    env = dict(os.environ, MYAGENT_MCP_CONFIRM="allow")

    async def main():
        params = StdioServerParameters(command=sys.executable,
                                       args=["claude_code_mcp/server.py"], env=env)
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                res = await s.call_tool("proton_send", {"account": "...", "to": "...",
                                                        "subject": "...", "body": "..."})
                print([c.text for c in res.content if c.type == "text"], res.isError)

    asyncio.run(main())

The grant is still logged by the server (`granted without MyAgent's dialog`)
and the result carries the same `MyAgent notes:` line, so the transcript
shows the gate was passed on purpose.

## Environment

The server inherits Claude Code's environment. API keys for `microphone_listen`'s
transcription (Voice Setup's provider) and the mail credentials under
`~/.config/myagent-*` are read exactly as MyAgent reads them. `MYAGENT_REPO`
overrides the repository path; `MYAGENT_DATA_DIR` reaches the package as usual.

macOS permissions are per launching app: the first screenshot, camera or
microphone call from Claude Code's terminal raises that app's own prompt.

## Checks

    <venv python> smoke.py     # list + read-only calls, zero tokens
    <venv python> smoke2.py    # screenshot image, clipboard, a confirm-pattern command refused
    <venv python> smoke3.py    # who answers a confirmation: the three policies, the marker, the client

`smoke3.py` (2027-01-01) sends no mail and deletes nothing: the one call that
is GRANTED names an account that does not exist, an attachment that does not
exist and a recipient at `.invalid`, so it ends in an error after the
confirmation and before any connection. It spawns the server six times — as
another client, as `claude-code` at the floor version and one below it, and
under `deny`, a misspelt value and `allow` — and checks the fifteen markers,
the server's instructions, each grant and each refusal's wording.

All three spawn `server.py` with this process's WHOLE environment
(`env=dict(os.environ)`), as Claude Code does. Left to the SDK's default the
child gets a dozen variables, and on Windows `OneDrive` is not one of them:
`datapaths` then falls back to the repo-root `skills/` folder and the server
serves 98 tools and `No skills defined.` — the first Windows run, 2026-11-07,
until the scripts passed the environment. They also set stdout to UTF-8, since
a cp1252 Windows console cannot print the `•` / `⚠` in tool results, and the
`run_command` check joins its two commands with `;`, which bash and PowerShell
share. The first two pass on the Windows laptop since that day, `smoke3.py`
since 2027-01-01.

## Live use

First used from a real Claude Code session on the Mac Mini on 2026-11-07,
driven by the `/physical-interface` skill: `get_skill` (the skill text out of
the OneDrive tree), `camera_capture` with `save_path` (the 1920x1080 file in
`MyAppShare/general` plus the provider-sized inline image Claude Code
displays), `screenshot` of the display to verify a Preview window, and a
`proton_send` through the one-call client above — each through this server,
MyAgent itself idle. Two things seen on the way: Claude Code's `/mcp` warning
that `ANTHROPIC_API_KEY` in the environment disables the claude.ai connectors
does not touch this server (local stdio, no claude.ai login), and
`get_skill`'s `skill_name` enum lists the skills whose mode is `on_demand` at
server start — the index MyAgent's system prompt would show — so a mode change
in the Skills Manager reaches it at the next reconnect.

### A whole instruction, end to end (2026-11-07, later the same evening)

A MyAgent instruction pasted into Claude Code — the Westpac Mastercard top-up
("DRY_RUN=False": westpac-login, read the summary, transfer the shortfall with
westpac-transfer-funds, email the report from Gmail, sign out, close only the
task window) — ran to completion with no MyAgent window: the login helper's
snapshot / open / prepare / submit / verify over `run_command`-style Bash, a
$1,308.36 transfer with both local-date guards (receipt C08863), the
`gmail_send` through the one-call client above, sign-out verified, the task
target closed by id and the browser re-enumerated. The user's verdict:
"Claude Code can act just like my MyAgent harness". Two things differ from a
MyAgent run, and both are worth knowing before pasting the next instruction:

- **Confirmations.** MyAgent's dialog does not exist here. The two mail sends
  went through the one-call client because the instruction asked for them in
  so many words; Claude Code's own permission prompt is the only gate on that
  path, and a session with permissions bypassed has none. For unattended runs
  MyAgent's dialog, or the Telegram relay, remains the safer design. (Since
  2027-01-01 a mail send, reply, trash or label deletion called through the
  registered server shows Claude Code's approval prompt instead — one
  keypress each, in every permission mode — and needs no one-call client:
  see Confirmations.)
- **Browser steps.** The skills are written for MyAgent's `browser_*` tools.
  In Claude Code the tighter route is a small Playwright script per checkpoint
  (form filled and read back; Continue and the confirm dialog; Confirm and the
  receipt; the re-read), each `connect_over_cdp` to port 9222 — MyAgent's
  automation Chrome, the one the login helper used — and bound to the helper's
  exact `target_id` through `Target.getTargetInfo`, never to "the Westpac tab".
  **Never call Playwright's `browser.close()` on that connection:** it closed
  the task page (the debug browser went to zero targets, the session not signed
  out); letting the `sync_playwright()` context exit only disconnects. The
  helper then rightly refused to recreate the page, and the instruction
  started with its own fresh baseline.

The physical-interface rules held as written — "tell me" was spoken through
`say`, the photos went to the share, the viewer was verified by screenshot —
because the skill text is the same file either way.

### A mail-housekeeping instruction, end to end (2026-11-09, the Windows laptop)

The second pasted instruction was `Act_on_unread_emails` — the daily
follow-up to `UnreadSummary.py`'s digest: read the newest "Summary of Unread
Emails" in the Gmail inbox, trash and mark read exactly its numbered emails in
every account (a Spam folder included), process any SPECIFYING LIST matches
through the payment skills, report by email from the Outlook account. It ran
to completion in one Claude Code session, Fable 5.1 at high effort, with no
MyAgent window: the digest (10 numbered emails across 8 accounts, 0 matches)
read through `gmail_read`; every numbered email located in its own account by
id and matched to the digest by sender, subject and date BEFORE anything
changed; 11 messages marked read and 11 trashed across both Gmail accounts,
Proton and Outlook, nothing else touched; the saved settings read through
`manage_instructions`; the report sent through `outlook_send`. The pattern
that made it safe is the one to keep: the read-only and mark-read calls went
through the REGISTERED server, and the four `*_trash` calls plus the send went
through the one-call allow client above, one script per phase, each granted
result carrying the server's `granted without MyAgent's dialog` note. (Since
2027-01-01 such calls go through the registered server as well, each at
Claude Code's approval prompt.) The
over-trash hazard MyAgent's version of this instruction guards against (a
2026-06-08 run trashed every unread email) does not change here: the
numbered list is the only authority, and the matching step is what enforces
it.

### Tools added from inside a session (2026-11-18, the Windows laptop)

`excel_table` and `excel_freeze_panes` were written in a Claude Code session
that was itself using this server — to attach to an open workbook, read it back
and save it — after a table and a frozen header had needed a hand-written COM
script (`docs/excel-table-freeze-panes-2026-11-18.md`). Nothing in this folder
changed: a tool added to `EXCEL_TOOLS` with its `do_<name>` on the mixin is in
`_get_tools()`'s catalogue, and so in the next server process, MyAgent's own
dispatcher finding it by its `excel_` prefix.

What that took in practice:

- **The session's own server kept the old catalogue** — 99 tools — because it
  had imported the package before the change. `/mcp` → Reconnect started a new
  process: 101 tools, both new ones listed and answering, no restart of Claude
  Code. Until then the change was checked against a server spawned fresh over
  stdio, as `smoke.py` spawns one.
- **Every open session has its own server process** and reconnects on its own.
  Two more were running on the laptop that afternoon, started before the change
  by sessions still open; they serve the old catalogue until they reconnect.
- **The Excel tools attach to the Excel you have running.** To TRY a new one,
  never point this server at a workbook that matters:
  `python tests/check_excel_live.py --private` runs every Excel tool in a hidden
  Excel instance of its own. (`smoke.py` lists the catalogue but exercises no
  Excel tool — and its `clipboard_read` call prints whatever is on the clipboard,
  which an agent's transcript then holds.)

`excel_zoom`, and a place for a sheet in `excel_sheet` (`before` / `after` on
`add`, and a `move` action), followed the same afternoon the same way — a
schema and a `do_` method, nothing in this folder — and were checked against a
server spawned fresh over stdio: 102 tools, twelve `excel_*`, both called with
input they refuse before any Excel is touched. A changed SCHEMA of an existing
tool (`excel_sheet`'s new action and parameters) reaches a session exactly as a
new tool does: at its server's next start, so after `/mcp` → Reconnect.

Server log lines go to stderr (Claude Code's MCP log); the protocol owns the
real stdout, and fd 1 is pointed at stderr so child processes cannot corrupt it.

### One keypress for a mail send (2027-01-01, the Windows laptop)

A test email asked for in a Claude Code session ("write an email from … to
…") was refused by the registered server and went out through the one-call
client above — a refused call, a reading of this file, a hand-written script
and a run of it, in a session whose default permission mode is `auto`, so
probably with no prompt shown at any step. The user's question — why this is
trouble here and seamless in MyAgent — and then "do the one keystroke
version. Just confirm this will not change the behaviour of MyAgent at all"
gave the Confirmations section above its present form.

What was measured on the way, worth knowing before relying on it elsewhere:

- Claude Code names itself `claude-code` at initialize and gives its version
  (`2.1.358` that day), and declares the `elicitation` capability.
- A tool marked `requiresUserInteraction` by THIS SDK (`mcp` 1.27.0:
  `types.Tool(..., _meta={...})`) is honoured: in headless runs the marked
  tool came back `MCPTool requires permission.` without reaching the server,
  under `auto` with the tool allow-listed and under `bypassPermissions`,
  while an unmarked tool ran — a probe server first, then this server itself
  with a `proton_send` that could go nowhere.
- Nothing in MyAgent changed: the folder reads the package, and the refusal's
  honest wording comes from `_confirm_refusal`, which MyAgent's dispatcher
  has read since 2026-12-03.

Not yet seen by anyone: the prompt itself. The session that made the change
ran the old server, and a headless run can show only the refusal — the first
mail send after `/mcp` → Reconnect is the check. `docs/mcp-mail-approval-prompt-2027-01-01.md`
has the rest, with three things found that day and left.

## Skills

MyAgent's skills are Claude Code skills too, since 2026-11-07 (25 then; on
the laptop 27 of the tree's 28 since 2026-12-13 — see below): one symlink
per skill folder directly under `~/.claude/skills/`, made by `link_skills.sh` (`link_skills.ps1` on Windows).
Claude Code follows a top-level symlink and tolerates the `mode` / `section` /
`order` frontmatter keys, but does NOT scan a nested folder (all three probed
with headless Haiku runs), so a single link to the whole tree does not work
and the per-skill links need a refresh when a skill is added or deleted:

    <repo>/claude_code_mcp/link_skills.sh      # macOS / Linux: symlinks; idempotent, adds / removes only its own links
    .\claude_code_mcp\link_skills.ps1          # Windows: directory JUNCTIONS (no Developer Mode or elevation needed)

On Windows the twin uses junctions because a symbolic link needs Developer
Mode or an elevated shell and Git Bash's `ln -s` silently copies without them;
`-Remove` drops every junction of its own. Never `Remove-Item -Recurse` one
of those junctions by hand — Windows PowerShell follows it into the shared
skills tree. First run on Windows 2026-11-07, on the laptop: 25 junctions
added under `~\.claude\skills`, a real folder already there left alone, a skill
readable through its junction, the second run `0 added, 0 removed, 25
unchanged`, and the open Claude Code session listed all 25 skills at once,
no restart.

**Linking some skills only.** The script links every skill in the tree. To
keep one out — on the laptop `skill-creator` is left unlinked on purpose,
Claude Code having a skill of that name of its own — do not run the script:
make the wanted junctions one by one, as the script does,

    New-Item -ItemType Junction -Path "$HOME\.claude\skills\<name>" -Target "<OneDrive>\MyAppShare\skills\<name>"

after checking that the skill's folder holds a `SKILL.md` and that no entry of
that name exists under `~\.claude\skills`. A junction made this way is one of
the script's own to it (a junction whose target lies inside the skills tree),
so a later run keeps it — and adds every skill still unlinked. Done on
2026-12-13 for two of the three skills added since the first run: 27
junctions, each checked through its link, `skill-creator` the one skill
without, and the open session listed both new ones at once.

The server registration on Windows, from the repo root in PowerShell:

    claude mcp add --scope user myagent -- "$PWD\.venv\Scripts\python.exe" "$PWD\claude_code_mcp\server.py"

Done on the laptop 2026-11-07: `claude mcp get myagent` reports Connected, and a
headless `claude -p` run calling `manage_skills` through the registered server
listed the 25 skills — Claude Code passes the whole environment, `OneDrive`
included (see Checks).

Claude Code picks changes up live (no restart). The skills appear in `/skills`
and as `/<name>` slash commands; the model loads one when its description
fits. MyAgent's `mode` means nothing here — a disabled skill is as available
as an enabled one. The skill text itself is the OneDrive file, so an edit in
MyAgent's Skills Manager, or by `manage_skills`, is live for Claude Code at
once. The skills themselves stay in OneDrive, outside git, as they always have;
nothing of them enters this folder.

### Editing a SKILL.md from a Claude Code session (2026-11-17)

The server reads the skills tree once, at start, and every `manage_skills`
save writes its whole in-memory copy back (a file whose text already matches
is left untouched). So a SKILL.md changed behind its back — Claude Code's own
`Edit` on the OneDrive file — is put back to the old text by the server's next
skill save, exactly as a running MyAgent or SelfBot would do. Either reconnect
the server afterwards (`/mcp`), or bring it in step without a restart, as was
done for `email-attachment-processing` that day:

1. Before: check that no file in the tree is newer than the server's start,
   and that every SKILL.md is already in the form the serializer writes
   (`_serialize_skill_md(*_entry_from_md(_read_text(md), folder)) == text`,
   the three in `myagent/datapaths.py`) — otherwise the save rewrites those
   files too. Copy the file to
   `<OneDrive>/MyAppShare/skills_backups/<yyyymmdd>_<topic>/<skill>/`.
2. Make the change with `Edit` (exact; the file's line endings are kept) and
   note the file's SHA-256.
3. Send the full new body through `manage_skills` (`update`, `content=…`).
   Backslashes arrive as typed.
4. The hash must be unchanged: the save found the file identical to what the
   server now holds, so the two agree. A changed hash is a transcription
   slip — compare with the `Edit` result. A second update that changes
   nothing (`mode` set to its current value) rules out a swallowed write
   error.

Close a running MyAgent or SelfBot first — only a restart reaches their copy —
and remember the apps on the other machines. The record of that day is
`docs/show-documents-qr-attachment-2026-11-17.md`.

**More than one SKILL.md (2026-12-13): one at a time.** The save in step 3 is
of the whole tree, so with several files edited the first one sent writes the
server's old text back over all the others. Take each file through steps 1–4
before touching the next — smallest first, so the likeliest slip has no later
save behind it. A slip cannot be left for later either: the server then holds
the wrong body and every later save rewrites that file with it, so send the
body again until the file equals the copy kept after the `Edit`. Finish with
the no-op update, then compare every file with its kept copy and check that
no other file in the tree changed.

- A skill's bundled files (`references/…`, `scripts/…`) are not in the
  server's copy: edit them directly.
- A changed frontmatter `description` goes in the same update, as
  `description`.
- Every other Claude Code session on the machine has a server of its own,
  holding the old text. This does not reach it; tell the user.
- Look for a running MyAgent or SelfBot again before every round — the user
  may have started one since the last.

Nine SKILL.md files were changed this way that day, in five rounds, sixteen
bodies in all, each exact at the first attempt:
`docs/automation-browser-and-skills-2026-12-13.md`.
