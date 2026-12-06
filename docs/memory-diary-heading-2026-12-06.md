# A memory's diary entry has one heading (2026-12-06)

A diary entry is no longer written with two heading lines, and the entries that already have two
read as the one conversation each of them is.

## What was seen

A memory's diary showed most conversations under two time-stamp lines:

```
## 2026-11-30 16:09 to 2026-11-30 16:09

## 2026-11-30 16:09
The user greeted me with a short hello. …
```

In the files the two lines stood together, with no blank line between. Four of the seven memories
held more than one conversation, and in those four, 25 of the 36 conversations were doubled. The
first entry of a memory never was.

| Memory | `## ` lines | Conversations | Doubled |
|---|---|---|---|
| `Actonunreademails_memory` | 14 | 9 | 5 |
| `JustChat_memories` | 21 | 11 | 10 |
| `JustChat_memories2` | 17 | 9 | 8 |
| `JustChat_NOTALK_memories` | 9 | 7 | 2 |

The second line was often a shortened form of the first (`## 2026-12-02 06:30`,
`## 2026-12-02 11:42 to 11:43`), sometimes the same line again.

## The cause

The first line is the program's: `Store.write` puts `## start to end` over each entry. The second
is the remembering model's. That model is shown the newest diary entries, each under its heading,
and asked for "a diary entry … two to five sentences". Nothing told it that the heading is the
program's to write, so from a memory's second conversation on it often opened its own entry the
same way. Its reply was written as it came, under the program's heading.

That was more than a blemish, because the heading line is the diary's one structure:
`Store.diary` cuts the file at every line that starts with `## `. Each doubled conversation
therefore read back as two entries, a heading with nothing under it and then the model's heading
with the text. So:

- **A run was told fewer conversations.** `DIARY_SHOWN` is 7 entries; with the doubles, the seven
  newest entries of `JustChat_memories2` covered four conversations.
- **Every count was too high**: "N conversations in the diary" at the start of a run, in the
  Memories window and in `manage_memories list`.
- **It fed itself.** The next remembering call was shown the doubled lines and copied them.

## The fix

All in `myagent/memory.py`:

- **`diary_body(entry)`**, used by `Store.write`: the lines at the top of the model's entry that
  are a markdown heading, or nothing but a date and time (or a span of them), are dropped, with
  any blank lines between them. A heading mark further down is taken off its line, which stays as
  text, so no line inside an entry can start another. An entry that was only a heading adds
  nothing to the diary.
- **`Store.diary()`** passes over a heading that follows a heading with no text between them. The
  entry reads as one conversation under the program's heading. This covers the entries already on
  disk, and the ones a machine still on the earlier code will write, the folder being shared.
  The file itself is not changed: the diary is only ever added to.
- **The remembering prompt** (`KEEPER`, point 2) gained three sentences: "Begin with the first
  sentence. Put no heading and no line of dates or times in front of it: the program writes the
  "## ..." line with the times over each entry itself, which is where those lines in the entries
  you are shown come from."

Every reader goes through `Store.diary()`: what a run is told, what the remembering call is
shown, the counts, the `manage_memories` tool and the Memories window. No other code changed.

## Checked

- `tests/test_memory.py` gained 14 tests and `tests/test_memory_mixin.py` one. They cover the
  seven forms of heading the model's entry may carry, a heading inside an entry, an entry that is
  only a heading, lines that merely look like one, the four shapes found on disk read back as one
  entry each, the file left untouched by reading, a run told seven conversations again, the
  remembering call no longer shown the doubles, the tool's counts, the next entry added clean, and
  the real `_memory_sleep` with a reply that carries a heading. 13 of the 15 fail against the code
  as it was; the other two guard what must not change (reading never writes the file, and text
  before any heading stays an entry of its own).
- The real memory folder, read with the fixed reader and not written (file hashes compared):
  the four memories read as 9, 11, 9 and 7 conversations, none an empty heading, and a run with
  `JustChat_memories2` is told its seven newest conversations whole.
- The suite is 141 modules / 3,207 tests; ruff is at its baseline.
- No real remembering call was made after the fix, so the new sentences have not been seen to
  change what a model writes. The outcome does not depend on them: a heading that comes anyway is
  dropped.

## Done the same day, at the owner's request

- **The four diary files were cleaned.** The 25 duplicate heading lines were taken out by hand,
  once: 5, 10, 8 and 2 lines. Only a `## ` line that stood straight under another `## ` line was
  removed, which is exactly what the fixed reader passes over; nothing else in a file changed.
  Each file was copied first to `<MyAppShare>/general/memory_diary_backup_20261206_164928/`, and
  rewritten under the memory's own write lock (`Store.writing`) through the module's atomic
  writer. Checked afterwards: each file has as many `## ` lines as conversations (9, 11, 9, 7),
  and the reader as it was BEFORE the fix now reads the same entries as the fixed one, so a
  program without the fix reads them correctly too. The program itself still only ever adds to
  a diary: this was a one-off by hand, not something the code does.
- **The `robot` repository was given the same fix** (its commit `36b12bd`, pushed to its `main`):
  `diary_body`, the tolerant `Store.diary`, the three sentences in its keeper's prompt, and 16
  tests. Its Raspberry Pi could not be reached at first. That evening the fix was deployed there
  and the robot's whole suite passed on the Pi (1,804 tests, 2 skipped). The Pi's own diaries
  held four entries with two headings; those four lines were taken out the same evening, also
  at the owner's request and by hand, with a backup kept on the Pi. The interface running on the
  Pi had started before the fix arrived and so still had the earlier code; it was started again
  twelve minutes after the deploy, by hand, and has the fix since. That was read from the
  program's start time against the checkout's log when the owner asked for a restart, which was
  therefore not needed: no session restarted anything there.

## Open

- **The other machines** write doubled headings into the shared diaries until they pull this
  change and MyAgent is restarted there. This machine reads such entries correctly; the files
  would hold the extra lines again until the next clean-up.
- No real remembering call was made after the fix (see "Checked").
- macOS unrun.
