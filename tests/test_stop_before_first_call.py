"""A STOP that lands before a run's first API call (2026-12-13).

A run of an instruction with a memory remembers an earlier, cut-off
conversation before it makes a call of its own. STOP pressed during that left
the loop with no reply, and the line after the loop read `full_text`, a name
only a call assigns: the run ended as an error ("cannot access local variable
'full_text' ...") instead of as stopped."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import myagent.streaming_mixin as sm
from tests.test_costlog_run_fields import _Host


class StopBeforeTheFirstCall(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = mock.patch.object(sm, "APICOST_LOG_FILE",
                                    str(Path(tmp.name) / "APICostLog_test.txt"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_run_ends_as_stopped_not_as_an_error(self):
        host = _Host()
        host.stop_requested = True
        results = []
        host._write_result_file = lambda status, messages, error=None: \
            results.append((status, error))
        messages = [{"role": "user", "content": "go"}]
        host.stream_worker(messages)

        posted = []
        while not host.queue.empty():
            posted.append(host.queue.get_nowait())
        self.assertEqual([m for m in posted if m.get("type") == "error"], [])
        self.assertIn("complete", [m.get("type") for m in posted])
        self.assertEqual(results, [("stopped", None)])
        # No call was made, so nothing was added to the conversation.
        self.assertEqual(messages, [{"role": "user", "content": "go"}])


if __name__ == "__main__":
    unittest.main()
