# A mail send from Claude Code takes one keypress (2027-01-01)

Three requests of one session, on the laptop:

1. a test email — *"write an email from* [one of the IMAP accounts] *to* [the user's own Gmail address]
   *with subject "Claude Code MCP test" and body {a three day weather report …}"* — sent, and found in the
   recipient's inbox, but by a detour;
2. *"Why did you have trouble sending the email using the Claude code mcp while it can happen seamlesly via
   the MyAgent harness! Discuss, no code. Propose siolution if needed?"*;
3. *"do the one keystroke version. Just confirm this will not change the bahaviour of MuAgent ay all!"*

The change is the third. It is confined to `claude_code_mcp/`: nothing MyAgent loads was edited.

| | Until 2027-01-01 | Now (the default) |
|---|---|---|
| A mail send, reply, draft send, trash or label deletion called from Claude Code | Refused by the server. For a send the user had asked for, a hand-written one-call client with `MYAGENT_MCP_CONFIRM=allow` | Claude Code shows its approval prompt; one keypress, and the server grants it |
| The same call where nobody can answer (`claude -p`, `dontAsk`) | Refused by the server | Refused by Claude Code, before it reaches the server |
| A confirm-pattern `run_command`; a move to Trash or Spam by a `*_modify_labels` tool | Refused | Refused (unchanged) |
| Any of them from a client that is not a recent Claude Code | Refused | Refused (unchanged) |
| What a refusal says | `user denied: … was rejected by the user` | The same line, then *"This was not a person's decision … Nobody approved it and nobody refused it."* |
| What a model is told of the server at the start | Nothing; the tool descriptions promise MyAgent's dialog | The server's instructions say what a confirmation is here |

## What happened to the send

The registered server refused `proton_send`, as its deny-by-default policy said it should. The send then took
a refused call, a reading of `claude_code_mcp/README.md` to establish that its one-call route applied, a
hand-written stdio client and a run of it. Two details made that worse than it needed to be: the refusal
opened with "rejected by the user" although no person had decided, and it named only re-registration (the
user's call) and not the one-call route meant for a send the user had asked for.

It also protected nothing. The laptop's Claude Code runs in `auto` mode by default
(`~/.claude/settings.json`), so the Bash command that ran the one-call client was probably not put to the
user at all: the arrangement added friction without putting a person in the loop.

## Why MyAgent is smooth and the server was not

- MyAgent owns a window. A send stops at a Yes / No dialog (`mail_common.confirm_action`), one click.
- The dialog can be switched off per instruction (the Safety dialog; `disabled_confirm_patterns`). Counted
  that day in the instruction store: 41 of the 82 saved instructions have the send confirmation unticked, so
  their runs send with no click at all.
- The server has no window, is told nothing of Claude Code's permission mode (nothing documented tells a
  server that), and runs no instruction, so the per-instruction ticks do not apply. One switch replaced all
  of it, and it was set to refuse.

## What Claude Code offers

A server can mark a tool as needing a person. From the MCP page of the Claude Code documentation
(`https://code.claude.com/docs/en/mcp.md`, "Require approval for a specific tool"), read 2027-01-01:

> you can mark a tool as requiring explicit approval by setting `_meta["anthropic/requiresUserInteraction"]`
> to `true` in the tool's `tools/list` response entry. […] Claude Code shows that tool's permission prompt on
> every call Claude makes, even in `acceptEdits`, `auto`, and `bypassPermissions` permission modes, and
> doesn't offer a "don't ask again" option for it. Allow rules that match the tool don't skip the prompt
> either. In `dontAsk` mode, or a `-p` run with nothing to answer the prompt, Claude Code denies the call
> instead.

The permission-modes page lists such tools under "Actions no mode auto-approves". Followed from another
device (Remote Control), the full prompt is shown in place of a one-tap approval. The permissions page
(`permissions.md`, "Extend permissions with hooks") adds the two things that could otherwise answer for the
user: a marked tool *"still prompt[s] when a hook returns `"allow"`"*, and *"a mod's `tool.check` approval
doesn't skip the prompt. Requires Claude Code v2.1.292 or later."*

That answers the reason the server refused — *"Claude Code may be running with its own permission prompts
bypassed"*: for a marked tool, no mode bypasses the prompt.

## The change

`MYAGENT_MCP_CONFIRM` now has three values, read once when the server starts
(`claude_code_mcp/confirm_policy.py`, the pure half of `server.py`):

- **`prompt`** — the default, so the registration needs no change. The fifteen mail tools that always
  confirm (MyAgent's `GMAIL_CONFIRM_TOOLS`, `PROTON_CONFIRM_TOOLS` and `OUTLOOK_CONFIRM_TOOLS`: `send`,
  `reply`, `send_draft`, `trash`, `delete_label` of each) carry the marker in `tools/list`. The confirmation
  of a call of one of them is granted when the client is a Claude Code known to honour the marker; every
  other confirmation is refused.
- **`allow`** — every confirmation granted and nothing marked, as before.
- **`deny`** — every confirmation refused and nothing marked: the default until this day. A value that is
  none of the three is `deny`, so a typing mistake cannot open a gate (the server's log names it).

Three rules in it are worth knowing:

1. **The grant is by the tool the client called, never by the key a confirmation asks under.**
   `proton_modify_labels` moving mail to Trash asks as `proton_trash`. It carries no marker, so no prompt was
   shown for it; a grant by the key would have granted a call nobody was asked about. `_run_one` records the
   called tool on the host for the length of the call, and `decide` reads that.
2. **The marker is per tool, a MyAgent dialog per call.** `run_command` confirms only for a command that
   matches a pattern, and a `*_modify_labels` tool only for a move to Trash or Spam. Marking either would
   prompt on every call, so both keep the refusal: Claude Code's own shell tool is the way for the command,
   and the account's `*_trash` tool for the move.
3. **A marked call is granted only to a client known to ask.** The server reads what the client said of
   itself at initialize: `claude-code`, version 2.1.292 or later. An older Claude Code, or any other client
   (the smoke scripts, the one-call client without `allow`), may not know the marker at all, or may let
   something skip its prompt, and is refused as before.

A refusal leaves its reason in `_confirm_refusal` — the place MyAgent's dispatcher has read since 2026-12-03
for a confirmation no person answered (`streaming_mixin._with_confirm_note`, `safety_mixin.run_powershell`)
— so the honest wording is MyAgent's own, produced by code that was not edited:

> user denied: proton_send was rejected by the user
> [This was not a person's decision: the action needs a person's approval, and this server cannot tell that
> a person was asked - the client is smoke3 1.0, not Claude Code 2.1.292 or later. Nobody approved it and
> nobody refused it. Do not try it again in this run; leave it undone and say so in your final answer.]

The server now gives Claude Code `instructions` (1,112 characters under `prompt`; Claude Code reads 4,096):
which tools are asked about, that the prompt is the confirmation so no second question in the conversation is
needed, that a declined call was a person's decision, and that every other refusal is not.

Files: `claude_code_mcp/confirm_policy.py` (new), `server.py`, `smoke3.py` (new), `README.md`;
`tests/test_mcp_confirm_policy.py` (new, 42 tests).

## MyAgent is unchanged

The condition of the request, and what shows it:

- No file under `myagent/`, and none of the apps at the repository root, was edited. The commit's file list
  is `claude_code_mcp/`, one new test module and documentation.
- Nothing MyAgent loads names the server's folder, its policy module, the marker or the variable — pinned by
  `tests/test_mcp_confirm_policy.py` (`MyAgentIsUntouched`), so it stays that way.
- The server reads MyAgent's three confirm lists and never writes to one (pinned).
- No store in the OneDrive share is read differently or written: no instruction, skill, prompt or memory.
  The skills tree was searched for the old policy's words; no skill mentions it.
- A running MyAgent needs no restart, and its dialogs, its Safety ticks and its `--confirm-wait` are as they
  were. The change reaches a Claude Code session when that session's server restarts (`/mcp` → Reconnect).

## Measured

- **Claude Code's name and the marker, with a throwaway probe server** (two tools, one marked; headless runs
  on `claude-haiku-5-5`, about US$0.005 each). Claude Code 2.1.358 sends `clientInfo` `claude-code` /
  `2.1.358`. In `auto` mode with both tools allow-listed, the unmarked tool ran and the marked one came back
  `MCPTool requires permission.` without reaching the server; the same with `--permission-mode
  bypassPermissions`.
- **The real server, changed, under the real client**: a headless run with permissions bypassed was asked for
  `glob_files` and then a `proton_send` that could go nowhere (an account that does not exist, a missing
  attachment, a recipient at `.invalid`). `glob_files` ran; `proton_send` was refused by Claude Code itself.
- **`claude_code_mcp/smoke3.py`** (zero tokens, no mail): 105 tools, 15 marked under the default and none
  under `allow` / `deny`; a marked call refused to another client and to `claude-code 2.1.291`, granted to
  `claude-code 2.1.292` (ending at its missing attachment); the move to Trash by `proton_modify_labels` and
  the `rm` command refused for a Claude Code too; `alow` read as `deny`.
- Read, not measured: the release notes name the marker first in 2.1.246 (2026-08-25), as a fix to the
  prompt of a marked tool; the permissions page names 2.1.292 (2026-10-06) as the release from which a mod's
  approval no longer skips that prompt; the notes of 2.1.321 say that a mod's OWN tool calls raise no prompt.
- The suite: 149 modules, 3,513 tests (148 / 3,471 before); ruff's baseline of 44 unchanged, the new and
  changed files clean.

## Decisions

In the proposal the user answered with "do the one keystroke version":

- the fifteen mail tools that always confirm are the ones marked — trash and label deletion as well as the
  sends;
- a confirm-pattern command, and the label move into Trash or Spam, keep the refusal;
- the server refuses any client not known to honour the marker;
- a refusal that says no person decided, and server instructions that tell a model what a confirmation is
  here ("worth doing either way").

Made while building it — mine, unreviewed:

- **The floor, 2.1.292.** It is the release from which the documentation's statement holds in full: no
  permission mode, allow rule, hook answering `allow` or mod approval skips a marked tool's prompt. I first
  set it at 2.1.246, where the release notes first name the marker, and raised it the same day on reading
  the permissions page: between the two a mod's approval could still answer for the user. The behaviour was
  measured on 2.1.358 only; the other choice was that version itself, which would refuse a machine a week
  behind. One constant, `PROMPTING_SINCE`.
- **The new policy is the default, not a value to register with.** An unset variable used to mean `deny`; it
  now means `prompt`. The registration — the user's to change — was therefore not touched, and every machine
  gets the behaviour at its next pull and server start. `deny` is kept as an explicit value, and a value that
  is none of the three is `deny`.
- **`allow` stays unmarked.** A marker there would bring back the prompt that setting exists to skip.
- **The server's instructions tell a model that no second question in the conversation is needed** for an
  action the user asked for — that is what makes it one keypress.
- **A prompted grant leaves a `⚠` line** in the result's notes (`granted on Claude Code's approval prompt`),
  as an `allow` grant always has.
- **`TOOLS_REFERENCE.txt`'s confirmations paragraph** was rewritten in place and dated, under the file's
  2026-12-13 stamp.

## Open

- **Nobody has seen the prompt yet.** The session that made the change was running the old server, and a
  headless run can only show the refusal. The first mail send after `/mcp` → Reconnect is the check.
- macOS unrun. The other machines until they pull; each needs Claude Code 2.1.292 or later, or the mail
  tools are refused there as before. Every other open Claude Code session keeps its old server process
  until it reconnects.
- Releases between 2.1.292 and 2.1.358 are trusted by the documentation, not by measurement.
- **Not covered, by Claude Code's design: code the user installs into it.** A mod's own calls
  (`$.mcp.call`) raise no permission prompt (release notes of 2.1.321: *"even under your own ask rules or in
  `dontAsk` and `-p` runs"*), and an Agent SDK application answers for its user in its `canUseTool`
  callback. A call of either kind reaches the server like a prompted one and is granted. The gate holds
  against the model in every permission mode; it does not hold against a mod or an application the user
  chose to install. The laptop has no mod (the one it had was removed) and no hook.
- The one-call client in `claude_code_mcp/README.md` still has no human gate of its own in a session whose
  Bash calls are not put to the user. It is now needed only where Claude Code cannot ask.

## Found the same day, left

- **A copy filed by a send carries the date 1 January 1970.** `myagent/protonmail_mixin.py`
  (`_imap_append_to_drafts`) passes `imaplib.Time2Internaldate(0)` on every APPEND — Sent copies and drafts —
  and has since the first Proton commit (`c0f8625`, 2026-05-24). On the custom-domain mailboxes (Dovecot) the
  date sticks: the day's Sent copy answered `BEFORE 1-Jan-2000` and not `SINCE 31-Dec-2026`. Date-filtered
  searches miss such copies (a check of the Sent folder with `SINCE` first read as "no copy filed";
  `SENTSINCE` reads the `Date:` header and finds it), and a client sorting by received date would show them
  as 1970. Proton Bridge accounts not checked.
- **`web_search` returned relative `/go/v1/…` paths in place of URLs** for one query of two (`ddgs` 9.11.4,
  `DDGS().text` in `myagent/safety_mixin.py`); `fetch_webpage` cannot follow them. Not traced.
- One Proton search failed once with `EXAMINE => socket error: EOF` and worked when repeated.
