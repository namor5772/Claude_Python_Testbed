"""The names get_skill offers are fixed for the length of a run (2026-12-05).

The get_skill tool lists the on-demand skills' names in its schema, and both
apps built that list from the live skills before EVERY call. The tool list
heads the cached prefix (tools -> system -> messages), so a manage_skills
update that changed a skill's mode mid-run changed the tools between two
calls: the next call re-wrote the whole prompt cache and, on the models that
bind thinking blocks to the prefix, the API dropped every earlier thinking
block. Found on JustChat_NOTALK_2026-12-05_133419, a run that built a skill on
Fable 5.2: five mode changes (disabled <-> on_demand), four rewrites of
380-580K tokens, about $19.50 of a $57 run. The system-prompt freeze of
2026-09-29 (test_system_prompt_freeze.py) had left this list out.

Now stream_worker fixes the list as it starts and lets go as it ends, and
_get_tools sends the fixed list meanwhile. Nothing else moves: manage_skills
changes the live skills as ever, and get_skill reads them, so a skill made on
demand mid-run is returned when asked for by name.
"""

import queue
import unittest
from unittest import mock

from myagent.helpers import _ToolBlock
from myagent.streaming_mixin import StreamingMixin
from tests.test_costlog_run_fields import _Host
from tests.test_selfbot_tool_parity import _app as _selfbot_tools_app
from tests.test_system_prompt_freeze import _selfbot_app


class _Var:
    def __init__(self, value=False):
        self.value = value

    def get(self):
        return self.value


def _skills():
    return {
        "bank-recon": {"mode": "on_demand", "description": "Reconcile.", "content": "# Recon"},
        "house-style": {"mode": "enabled", "description": "", "content": "Be brief."},
        "new-skill": {"mode": "disabled", "description": "New.", "content": "# New"},
    }


def _offered(tools):
    """The names the get_skill tool of `tools` offers; None when it is absent."""
    for tool in tools:
        if tool["name"] == "get_skill":
            return tool["input_schema"]["properties"]["skill_name"]["enum"]
    return None


class _ToolHost(StreamingMixin):
    def __init__(self, skills=None):
        self.queue = queue.Queue()
        self.provider = "Anthropic"
        self.skills = _skills() if skills is None else skills
        self._blocked_tools = set()
        self.desktop_enabled = _Var(False)
        self.browser_enabled = _Var(False)
        self.meta_enabled = _Var(False)


class GetToolsTests(unittest.TestCase):

    def test_outside_a_run_the_names_follow_the_live_skills(self):
        host = _ToolHost()
        self.assertEqual(_offered(host._get_tools()), ["bank-recon"])
        host.skills["new-skill"]["mode"] = "on_demand"
        self.assertEqual(_offered(host._get_tools()), ["bank-recon", "new-skill"])

    def test_fixed_names_ignore_a_mode_change_either_way(self):
        host = _ToolHost()
        host._run_get_skill_names = host._on_demand_skill_names()
        before = host._get_tools()
        host.skills["new-skill"]["mode"] = "on_demand"
        self.assertEqual(host._get_tools(), before)
        host.skills["bank-recon"]["mode"] = "disabled"
        self.assertEqual(host._get_tools(), before)
        host.skills["later"] = {"mode": "on_demand", "content": "z"}
        del host.skills["new-skill"]
        self.assertEqual(host._get_tools(), before)

    def test_a_run_that_started_with_none_keeps_the_tool_out(self):
        host = _ToolHost(skills={"new-skill": {"mode": "disabled", "content": "x"}})
        host._run_get_skill_names = host._on_demand_skill_names()
        self.assertIsNone(_offered(host._get_tools()))
        host.skills["new-skill"]["mode"] = "on_demand"
        self.assertIsNone(_offered(host._get_tools()))

    def test_the_fixed_list_is_not_handed_out_for_editing(self):
        host = _ToolHost()
        host._run_get_skill_names = host._on_demand_skill_names()
        _offered(host._get_tools()).append("tampered")
        self.assertEqual(host._run_get_skill_names, ["bank-recon"])

    def test_get_skill_still_reads_the_live_skills(self):
        """Fixing the list does not fix the lookup: a skill a manage_skills
        call made on demand mid-run is returned by name, and one it disabled
        is refused — what it did before."""
        host = _ToolHost()
        host._run_get_skill_names = host._on_demand_skill_names()
        host.skills["new-skill"]["mode"] = "on_demand"
        host.skills["bank-recon"]["mode"] = "disabled"
        made = host._execute_tool(_ToolBlock("get_skill", "t1", {"skill_name": "new-skill"}))
        self.assertEqual(made, "# New")
        gone = host._execute_tool(_ToolBlock("get_skill", "t2", {"skill_name": "bank-recon"}))
        self.assertIn("not on-demand", gone)


class _RunHost(_Host):
    """test_costlog_run_fields' two-call stream_worker host with real skills
    and the real _get_tools: each call records the tools it would send, and
    the tool call between the two changes a mode as manage_skills does."""

    def __init__(self, second_call="end"):
        super().__init__(second_call=second_call)
        self.skills = _skills()
        self._blocked_tools = set()
        self.desktop_enabled = _Var(False)
        self.browser_enabled = _Var(False)
        self.meta_enabled = _Var(False)
        self.tools_sent = []

    def _stream_anthropic_call(self, messages, max_retries, label_emitted):
        self.tools_sent.append(self._get_tools())
        return super()._stream_anthropic_call(messages, max_retries, label_emitted)

    def _execute_tool(self, block):
        self.skills["new-skill"]["mode"] = "on_demand"
        return super()._execute_tool(block)


class StreamWorkerTests(unittest.TestCase):

    def run_host(self, host):
        with mock.patch.object(host, "_log_api_cost"):
            host.stream_worker([{"role": "user", "content": "go"}])
        return host

    def test_every_call_of_a_run_sends_the_tools_it_started_with(self):
        host = self.run_host(_RunHost())
        self.assertEqual(len(host.tools_sent), 2)
        self.assertEqual(host.tools_sent[1], host.tools_sent[0])
        self.assertEqual(_offered(host.tools_sent[1]), ["bank-recon"])

    def test_the_change_reaches_the_tools_once_the_run_ends(self):
        host = self.run_host(_RunHost())
        self.assertIsNone(host._run_get_skill_names)
        self.assertEqual(_offered(host._get_tools()), ["bank-recon", "new-skill"])

    def test_the_next_run_starts_from_the_changed_skills(self):
        host = self.run_host(_RunHost())
        host._calls_made, host.tools_sent = 0, []
        self.run_host(host)
        self.assertEqual(_offered(host.tools_sent[0]), ["bank-recon", "new-skill"])

    def test_a_failed_run_lets_go_too(self):
        host = self.run_host(_RunHost(second_call="raise"))
        self.assertEqual(host.tools_sent[1], host.tools_sent[0])
        self.assertIsNone(host._run_get_skill_names)


class SelfBotTests(unittest.TestCase):

    def test_fixed_names_ignore_a_mode_change(self):
        app = _selfbot_tools_app()
        app.skills = _skills()
        self.assertEqual(_offered(app._get_tools()), ["bank-recon"])
        app._run_get_skill_names = ["bank-recon"]
        app.skills["new-skill"]["mode"] = "on_demand"
        app.skills["bank-recon"]["mode"] = "disabled"
        self.assertEqual(_offered(app._get_tools()), ["bank-recon"])
        app._run_get_skill_names = None
        self.assertEqual(_offered(app._get_tools()), ["new-skill"])

    def test_a_reply_fixes_the_names_and_lets_go(self):
        app = _selfbot_app()
        app.skills = _skills()
        seen = []
        edit = app._execute_tool

        def execute(block):
            seen.append(list(app._run_get_skill_names))
            app.skills["new-skill"]["mode"] = "on_demand"
            seen.append(list(app._run_get_skill_names))
            return edit(block)

        app._execute_tool = execute
        app.stream_worker([{"role": "user", "content": "update the skill"}])
        self.assertEqual(seen, [["bank-recon"], ["bank-recon"]])
        self.assertIsNone(app._run_get_skill_names)

    def test_a_failed_reply_lets_go_too(self):
        app = _selfbot_app(second="raise")
        app.stream_worker([{"role": "user", "content": "update the skill"}])
        self.assertIsNone(app._run_get_skill_names)


if __name__ == "__main__":
    unittest.main()
