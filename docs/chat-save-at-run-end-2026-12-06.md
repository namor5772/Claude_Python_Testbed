# A run's chat is saved when the run ends (2026-12-06)

A saved chat's transcript now ends where its run did. Until this fix the `.txt` of a run that left
MyAgent open stopped short of the run's closing lines, unless MyAgent was later closed with that
chat still on screen.

## What was seen

`Reconcile_Banking_Transactions_2026-12-06_084811` (174 calls, US$21.45) was last saved at
09:46:23, when its final Agent Request opened. The run ended at 10:05:13, by the cost log. Missing
from the `.txt`: "Conversation ended.", the remembering lines, the last cost line (the transcript
showed $21.29, the log $21.45), "Logged API cost to …" and "Model restored to …". The `.json` held
every message.

At 10:37 MyAgent was closed with that chat still on screen, and the close wrote the missing lines.
They had been in the output pane all along and nowhere else.

It was not a one-off. Of the 40 newest chats in the share, 36 were run on this laptop:

| How the saved `.txt` ended | Chats | Why |
|---|---|---|
| At an Agent Request | 7 | Convo mode: the reply that ends the run adds no message |
| At or just before "Remembering this conversation…" | 8 | One save fired on the run's last message, mid-remembering; the later lines add no message |
| Complete | 21 | The save happened to fire after the last line, or the window was closed afterwards |

(Counted by comparing each file's modified time with the time of its cost-log line, and by which
closing lines the file holds. No chat content was read for the count.)

## The cause

A chat's two files were written in two places only:

- **the periodic save** (`state_mixin._periodic_save`, every `PERIODIC_SAVE_MS` = 10 s), and only
  when `len(self.messages)` differed from the count at its last save;
- **the close of the window** (`event_loop_mixin._finish_close`).

The `.txt` is a copy of the output pane, and the end of a run prints lines without adding a message:

- In Convo mode an empty reply, "quit" or "stop" breaks the loop and is not appended to the
  conversation. Nothing saved after the dialog opened.
- `_end_run` prints the remembering, the cost-log line and the model restored after an upgrade.
- On the other end paths the last message is appended as the run ends, so the periodic save fired
  once within ten seconds, usually while the remembering call was still running.

And `_start_agent` gave the box a new chat name, emptied the conversation and cleared the pane
without saving first, so a later START in the same window discarded the unsaved lines for good.

Runs that close MyAgent as they end were unaffected: headless runs, a run with a result file (a
`run_instruction` child), and a run ended with "exit".

## The fix

- **The worker asks for one save as its last act.** In `stream_worker` both loop-end paths now end
  with `_close_or_save_chat()`. `_close_if_due()` says whether it scheduled a close; when it did
  not, the worker posts `{"type": "save_chat"}`. It is posted last: the queue is first in, first
  out, so every line the run printed has been drawn when `check_queue` reaches it. On the error
  path that matters, because the `error` message is queued before the closing lines.
- **`check_queue` answers it** with `chat_mixin._save_run_chat()`, which calls the existing
  `_auto_save_on_close()` and swallows a failed write (the share unreachable), as the periodic save
  does.
- **A save records what it wrote.** `_auto_save_on_close` sets `_last_autosaved_msg_count` (counted
  before the files are written, so a message the worker appends meanwhile still looks unsaved) and
  `_chat_saved_text`, the pane text. The periodic save therefore does not repeat the run-end save
  ten seconds later.
- **START saves first, if it must.** `_start_agent` calls `chat_mixin._save_chat_before_reset()`
  before it renames the box and clears the pane. It writes the conversation on screen only when
  the pane text or the message count differ from what the last save recorded, so a run's files
  keep the time the run ended.

Unchanged: the periodic save's rule during a run, the close-time save, what the two files contain,
and runs that close MyAgent (one save, at the close).

## What you will notice

- A chat's `.txt` ends with the run's closing lines whether or not MyAgent is closed afterwards.
- The files' modified time is the time the run ended.
- One more file write per run that stays open. A START writes nothing when the chat on screen is
  already saved.

## Tests

`tests/test_chat_save_at_run_end.py` (29):

- what the worker posts last on a plain end, a failed run and a Convo end, and that a run which
  closes MyAgent posts nothing;
- what a save records, a message appended during the write, a transcript that cannot be written,
  and the periodic save not repeating a run-end save;
- START's save in each case (nothing changed, lines printed since, a message more, never saved,
  no conversation, an emptied name box, a failing write) and its place in `_start_agent`;
- on the real main window with the real `stream_worker` over a scripted call: today's Convo run
  reproduced (saved as the dialog opens, ended by a reply), a run that ends by itself, a run that
  fails, and a second START.

25 of the 29 fail against the code as it was. Two wiring tests that scan `stream_worker` for the
close decision were updated for the helper's name (`tests/test_convo_exit.py`,
`tests/test_model_upgrade.py`), and `tests/test_toolbar_highlight.py`'s `_start_agent` stub gained
the new collaborator. The suite is 141 modules / 3,192 tests; ruff is at its baseline.

**Live, zero tokens**: the real `MyAgent.App` on a real Tk loop in a scratch data folder
(`MYAGENT_DATA_DIR`), its window transparent, instance slot 90, the provider call and the Agent
Request dialog replaced. Run 1 held its "dialog" open for 12.5 s and was answered with nothing:
the periodic save had written the transcript up to the Agent Request, and a moment after the run
ended the `.txt` also held "Conversation ended." and "Logged API cost to …" and equalled the pane,
with the window still open. Run 2, started in the same window, left run 1's file untouched (same
time, same content) and was saved the same way. The real share, cost log and state file were not
written.

## Open

- **SelfBot** has the same message-count rule in its own `_periodic_save`. It was not changed and
  its transcripts were not examined.
- **After a run fails, START is enabled before the failed run's closing work has finished**: the
  `error` message is queued before `_end_run()` (the remembering, the log line, the model
  restored). Seen while reading the code, not changed. START's save covers the transcript, not
  the overlap itself.
- During a run the periodic save still follows the message count, so a transcript read mid-run
  can lag its pane. That is deliberate: every rewrite of a growing chat is a re-upload to OneDrive.
- A process that is killed, not closed, still loses what was not yet saved.
- macOS unrun.
