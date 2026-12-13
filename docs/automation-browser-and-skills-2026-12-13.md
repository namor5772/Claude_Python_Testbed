# The automation browser, and the skills that use it (2026-12-13)

One day's work on MyAgent's browser tools — what they tell a model, how they start the browser, which tab they take — and on the skills in the OneDrive tree that describe that browser. It began with the rewrite of `TOOLS_REFERENCE.txt` against the code: reading every tool for it showed that `browser_open` and `browser_close` described a browser MyAgent does not launch. Each step after the first was reported as found and left, and done at the user's next word.

The code's contract — what each change does, what was measured before it and the tests that pin it — is the `browser_mixin.py` entry of `docs/claude/project-structure.md`. This file holds the day's order, what was changed in the skills (they are not in git), the one instruction run on the result, and what is open.

## The code, in order

| Commit | What changed |
|---|---|
| `b519e32` | `TOOLS_REFERENCE.txt` rewritten against the code — where the rest was found |
| `de3ab42` | What a model is told: the `browser_open` / `browser_close` descriptions, `browser_close`'s result and SelfBot's built-in default prompt had promised the user's real browser profile and named Edge; the browser is the first one installed, on a profile of its own |
| `d0f87a7` | The error for a debug port that does not open, measured first: the user's own browser is not involved, a browser left on the automation profile without the port is. With it, the ten saved SelfBot prompts in the share that carried the old bullets |
| `473d331` | The wait for the port: 15 seconds by the clock on every system; it had been about 45 seconds on Windows |
| `d4a5f0d` | The first tab: the browser is launched on `about:blank` and Chrome's New Tab page counts as empty, so a first `browser_open` no longer leaves a second tab |
| `8bf4f4b` | Edge: its New Tab page, which is served from the web, is known by host and path, and a windowless first-run dialog is passed over when the tools' page is chosen |

All of it is pinned in `tests/test_browser_wording.py` (50 tests). No product code changed after `8bf4f4b` (`774e563` corrected a constant in that test module and a count in the docs): everything below is in the skills tree or in the docs.

## What the first-tab change meant for the skills

Looked at after `d4a5f0d`, read-only. The bank-login skills (ANZ, CBA, Westpac) make their first browser call with a marker address, `browser_open("about:blank#<task-id>")`, and their helpers then find that tab in `http://127.0.0.1:9222/json/list` by its exact address or take an explicit `--target-id`. On a fresh launch that marker used to open in a second tab beside the New Tab page; it is now a fragment-only navigation INSIDE the first tab. Live on the real path: it succeeds, the target list holds exactly one page at exactly the marker address, and the navigation that follows stays in that tab — so those runs start on one tab where they had two, and there is no startup New Tab page for them to record.

With a Chrome that is ALREADY running on its New Tab page the marker now lands in that existing tab, which the helpers call a reused baseline tab and recover from (a second `browser_open` for the task page, then the reused tab navigated back): emulated live on a scratch profile, the second `browser_open` opened its own tab (`about:blank#…` is not an empty tab) and `Page.navigate` back to the tab's original address was verified within the helper's 8 s.

One fact explains why the helpers' own lists knew the New Tab page and MyAgent's did not: `/json/list` reports that tab as `chrome://newtab/`, Playwright's `page.url` reports the same tab as `chrome://new-tab-page/`.

## The skills, five rounds

A skill is text a run reads. The skills are in `<OneDrive>/MyAppShare/skills/`, outside git, and reach the other machines through OneDrive at once, while the code reaches them only at their next `git pull` — so each sentence changed below is written to hold on both sides of that gap.

### 1. The startup New Tab page

The skills' own texts said that a new browser HAS a startup New Tab page — a tab a fresh launch no longer has — and were made conditional the same day, at the user's word: eleven passages in seven files of the OneDrive tree (the SKILL.md of anz-login, cba-login, westpac-login, westpac-recon and westpac-transaction-export, and two of westpac-login's reference files — two more skills than the three first named when the passages were reported, cba-login and westpac-recon, and two more of westpac-login's own files, found by searching the whole tree) now speak of ANY startup New Tab page the target list shows, and each of the three login skills says, where its startup record is made — anz-login in its startup step, cba-login in its Windows step and in its macOS step, westpac-login in its ownership reference — that an updated MyAgent's fresh launch lists the marker page alone while one not yet updated leaves a New Tab page beside it.

A run cannot know which MyAgent it is under, and the desktop and the Mac give the older picture until they pull, so the wording turns on what the run sees and no ownership guard was loosened; cba-login's macOS step keeps its observation and marks the new launch as not yet run on a Mac.

Left as they were: the dated observations (the 6 December worked example, browser-task-cleanup's "can also hold"), the texts about the macOS helper's own launch and every script and test — none reads the prose. The tree is not in git; the originals are in `<MyAppShare>/skills_backups/20261213_startup_new_tab/`.

### 2. What the reused tab is called

The "reused blank tab" wording was left in that round too and widened later the same day, at the user's next word: the four passages that name the baseline tab `browser_open` took (anz-login, cba-login, and westpac-login's ownership reference and Windows runbook) now say a blank tab or one that showed the browser's New Tab page.

The branch itself is decided by the target's ID and was not changed — its reuse of a New Tab page tab had been emulated on a scratch profile that morning, not run by an instruction, and the user's clean run below did not take it — and in the same step of cba-login "only the marker tab is" task-owned, said of a browser that was already running, became "only the tab this task opened is": in the reuse case the marker tab is the baseline tab that is never claimed.

Done as the first round was — the two reference files edited, then anz-login and cba-login each sent whole to this session's server before the other was touched, each proved by its unchanged hash. The files as they were before that second round are in `<MyAppShare>/skills_backups/20261213_reused_tab_wording/`.

### 3. A tab that was already open is not the run's to close

Reported to the user then, and fixed at their next word: browser-task-cleanup's generic rule that the tab a run navigated in a browser left by an earlier run is that run's to close assumed `browser_open` had opened the tab — where that browser's first tab was empty the run navigated a tab that was already there, and closing it could close the leftover browser's last window.

The skill's baseline now lists the tabs of an automation browser that is already open (a one-line TAB command over `/json/list`: the id and the address, without its query, of each page target); after the first `browser_open` a tab whose id is new is the run's to close, and a tab that was already there is never closed — it is navigated back to its baseline address and left, the baseline ids are checked at the end, and the report says what was done; a run with no baseline list (skipped, or failed) has no tab proven to be its own and closes none. The list cuts each address at `?` and `#`, so a change of fragment alone does not show in it — only the bank skills' markers are of that kind, and those skills keep their own full list. The ROOT command, the guarded close and the step letters that other skills cite are unchanged.

Tried that day on a scratch-profile Chrome with the real tool methods, the command run through MyAgent's own `run_command` path (it matches no blocked and no confirm pattern, and the macOS line matches none of the macOS ones, read as data): a tab taken over on `chrome://newtab/` and one on `about:blank` each went back by `browser_navigate` and were still listed after `browser_close`; where the first tab showed a page the tool opened a tab of its own; the list held the page targets only, two of nine. Not an instruction run; Edge and macOS unrun.

The file as it was is in `<MyAppShare>/skills_backups/20261213_cleanup_taken_over_tab/`.

### 4. Closing a tab by its id, and what `browser_close` answers

Two things were found in that round, reported, and fixed at the user's next word. First, the skill's closer for a tab the run opened, `browser_run_js("window.close()")`, did not close it. Step 4c now carries a CLOSE command that takes the tab's id and closes it through the debug port's `/json/close/<id>` — and closes nothing unless that id is listed and is not the browser's only tab; `window.close()` and the `ctrl+w` fallback, which was never tried and acts on whichever tab is in front, are gone, and a refusal or a failure is reported, not worked around.

Step 3 says what makes a tab the run's own: its id was absent from a list of the browser's tabs taken before one of the run's own `browser_open` calls and is in the list taken right after — whichever command or login skill took the lists, so a run that cba-login or cba-pay-anyone sends to 4c with its recorded task tab can use the closer; an id that merely turns up later is not proven, and is left. The only-tab guard counts page targets, and the windowless first-run dialog seen on a fresh Edge profile is listed as one, so on Edge the guard may not hold; the macOS line is the bare close with the guard in prose.

Tried on a scratch-profile Chrome through MyAgent's `run_command` path (no confirmation pattern matches it, and the macOS `curl` line matches none of the macOS ones, read as data): it closed a tab the tool had opened, before and after `browser_close`, and two in one run; it left the tab that was already there; it refused the browser's only tab; and it said so for an id that was not listed and for a port nothing answered on. Not an instruction run; Edge and macOS unrun.

Second, the passages that still said in the present tense that `browser_close` answers "Edge" — true only of a MyAgent older than that morning's change. They were seven places in four skills once every mention of the tool was read (browser-task-cleanup's description and Facts, cba-pay-anyone, reliable-youtube-music-playback twice, weather-report-generator and its ownership reference), not the five a search for the phrase had found; each now says what holds on both sides of a pull — the answer names no browser, and a MyAgent not yet updated says "Edge" whatever the browser is — the rule that neither a browser name nor a closure is taken from it stands, and the dated incidents stay as history.

The files as they were before this round are in `<MyAppShare>/skills_backups/20261213_closer_and_edge_wording/`.

### 5. The YouTube skill's own closing recipe

Found while every mention of `browser_close` was being read for the round before, reported, and fixed at the user's next word. reliable-youtube-music-playback closed "the browser" by name: every `chrome` and `msedge` process that had a main window was asked to close, the user's own browser among them. Looked at before the fix, read-only: with no automation browser running, that selector matched exactly one process on the machine — the user's Chrome — and MyAgent's safety check passes the command without a confirmation.

The recipe is gone. The closing section now sends the run to browser-task-cleanup: its guarded close of the one browser this run launched, or, in a browser that was already open, the close of the tab this run opened, by its id. The workflow's first step loads that skill and takes its baseline before the first `browser_open`, because ownership cannot be shown afterwards; a run with no baseline pauses the video, closes nothing and reports. The skill's tool list names what that needs.

What "close the browser" now does, by case: a browser the run launched is closed, and only that one; in an automation browser left by an earlier run the window stays — a tab the run opened is closed by its id, and where the music was playing in a tab that was already there, that tab is put back on its start page and left open; and without a baseline the run only pauses the video and says so. Nothing was run for this round: the section carries no command of its own, and the steps it cites were tried elsewhere that day — the tab rules on a scratch profile (above), the guarded close of a launched browser in the user's own run (below). It has not been run from this skill, with a video playing, or on a Mac, and no saved instruction or SelfBot prompt has the skill switched on (it is disabled in the tree). The file as it was is in `<MyAppShare>/skills_backups/20261213_youtube_closing_recipe/`.

## How the skill files were edited

How it was done with two Claude Code MCP servers holding the old texts in memory: the reference files were simply edited (a server holds only the SKILL.md texts), and each SKILL.md was edited and then sent whole through `manage_skills` to this session's server before the next was touched — its save is whole-dict, so syncing one of several edited files would have written the old text back over the others — and proved by the file's unchanged hash and time stamp (five bodies of 11 to 30 thousand characters, each exact at the first attempt; a closing no-op save changed nothing, and no other file of the tree changed).

That was the first round. The later ones were done the same way: sixteen bodies sent in all, each exact at the first attempt, one of them carrying a changed description in the same call. The rule for more than one file — one at a time, and why — is now in `claude_code_mcp/README.md` (**Editing a SKILL.md from a Claude Code session**).

## The first instruction run

The first instruction run on the day's changes was the user's own, `WBC_LoginToWebsite`, later that morning ("No problems"; Windows, Chrome, the real automation profile, OpenAI `gpt-6-luna`), read afterwards, read-only, from the run's saved chat and the Westpac helper's ownership records: no automation browser beforehand; the browser the run launched carries `about:blank` on its command line; the marker `browser_open` went into that one tab, and the helper's record of the new browser holds NO startup tab and no other page — where each of the fourteen earlier records of a newly launched browser in the temp folder (5 December to that same morning, before the change) holds exactly one, `chrome://newtab/`; the login was verified, the session signed out, `browser_close` answered that the browser is still running, the task instance was closed by `browser-task-cleanup`'s guarded close at the first attempt and the user's own Chrome was left as it was — one page target when the browser was claimed and one in the run's listing before it was closed.

The run worked from the edited runbook and ownership reference. What one clean run does not show: the wait's failure path and the launch-failure error (the port opened), an automation browser that is already running (the reuse of its tab), Edge, Brave, macOS, and the ANZ and CBA skills.

## Found and left

Left and reported: an instruction memory of JustChat that quotes the old answer as "not proof" (a memory is its instruction's own, and the rule in it is sound).

Two saved instructions, `Weather_Agent` and `Weather_Report_Generator_v2`, carry what the YouTube skill carried, and harder: their browser cleanup is a forced stop of every Chrome and Edge process by name. Both instructions have MyAgent's `Stop-Process` confirmation switched off, but the `-Force` on the same line still asks — each line was put through the safety check with that instruction's own settings — so a run is stopped at a confirmation before anything is killed, and an unattended one is refused when nobody answers. Found by searching the instruction store and SelfBot's saved prompts for the pattern once the skill was fixed (the prompts have none); reported, not changed — the instructions are the user's.

`weather-report-generator` still offers `window.close()` as one way to close a tab its run created, with a verify after it. On the laptop three skills added since 2026-11-07 were not linked as Claude Code skills (25 links under `~/.claude/skills`, 28 skills in the tree) — `skill-creator` on purpose, Claude Code having one of its own. The other two were linked that day at the user's word, by hand as `link_skills.ps1` links them, since the script itself would have linked all three: 27 junctions, and the open session listed both skills at once (`claude_code_mcp/README.md`, **Linking some skills only**).

## Open

- **macOS:** nothing of the day has run on a Mac — the launch on `about:blank`, the wait and its error, the skills' macOS lines.
- **Brave:** unobserved.
- **Edge:** one version and one locale, on scratch profiles only — never on the automation profile, and never launched by the mixin on this machine, where Chrome is found first. The tab closer's only-tab guard may not hold on a fresh Edge profile.
- **The wait's failure path and the launch-failure error** have not been met by an instruction.
- **A tab that was already there:** its reuse by `browser_open`, and `browser-task-cleanup`'s two rules for it (navigate it back; close a tab of the run's own by its id), were tried on a scratch-profile Chrome only — no instruction has taken that path. The YouTube skill's closing section, which now rests on those rules, has not been run since it was changed.
- **Old skill texts in memory:** the other machines' running apps, and any other Claude Code session's MCP server on this one (one was open all day), hold the texts they loaded and write them back on their next skills save. The passages would then be stale again, and `browser-task-cleanup` would have its old closing rule back. A restart of the app, or a reconnect of the server, ends it.

## Totals

Twelve files of the skills tree changed: nine `SKILL.md` (anz-login, browser-task-cleanup, cba-login, cba-pay-anyone, reliable-youtube-music-playback, weather-report-generator, westpac-login, westpac-recon, westpac-transaction-export) and three reference files (two of westpac-login's, one of weather-report-generator's). Five backup folders under `<MyAppShare>/skills_backups/`, one per round, each with the files as they were before that round. Ten of the 23 saved SelfBot prompts in the share. In the repository: `myagent/browser_mixin.py`, `myagent/constants.py`, `SelfBot.py`, `tests/test_browser_wording.py`, `TOOLS_REFERENCE.txt` and the docs.
