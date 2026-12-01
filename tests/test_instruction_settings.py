"""Hands-free and Memory are settings of the INSTRUCTION (2026-11-29), and
so is its system prompt (2026-11-30).

Four keys in a store entry — `hands_free`, `memory`, `memory_name` (the
robot's, so an instruction reads the same in both programs) and
`system_prompt` — live on the app as `hands_free`, `memory_enabled` (Tk
BooleanVars), `memory_name` and `agent_prompt_name` (strs).
They travel through every hand the Announce setting travels through; a hand
that dropped one would lose the setting on that path only, which is how such
bugs hide. Each earlier setting was written into each site by itself; these
four are one table (myagent/instruction_settings.py) used by all of them:

    SAVE, a page selection, CLEAR, the editor's environment snapshot and the
    [X] that puts it back (instructions_mixin) — the state file's snapshot of
    the applied instruction and the restore from it, which is also the `-l`
    launch's path (state_mixin) — manage_instructions read / create / update.

Bare hosts, no Tk except where a real widget is the point.
"""
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from myagent import constants, instruction_settings as settings
from myagent.instructions_mixin import InstructionsMixin
from tests._util import stub
from tests.test_state_skill_modes import _Host as _StateHost

REPO = Path(__file__).resolve().parent.parent


class _Var:
    def __init__(self, value=False):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class _Bare:
    """A host with nothing on it but what a test puts there."""


def live(hands_free=False, memory=False, name="", prompt=""):
    return dict(hands_free=_Var(hands_free), memory_enabled=_Var(memory), memory_name=name,
                agent_prompt_name=prompt)


class TableTests(unittest.TestCase):
    def test_the_keys_and_their_defaults(self):
        self.assertEqual(settings.DEFAULTS, {"hands_free": False, "memory": False,
                                             "memory_name": "", "system_prompt": ""})
        self.assertEqual(settings.KEYS, ("hands_free", "memory", "memory_name", "system_prompt"))

    def test_an_entry_without_them_reads_as_the_defaults(self):
        for entry in ({}, {"text": "saved before the feature"}, None, "not a dict"):
            self.assertEqual(settings.of_entry(entry), settings.DEFAULTS)
        self.assertEqual(settings.of_entry({"hands_free": 1, "memory": "yes", "memory_name": None,
                                            "system_prompt": None}),
                         {"hands_free": True, "memory": True, "memory_name": "",
                          "system_prompt": ""})

    def test_the_live_settings_as_an_entry_stores_them(self):
        host = stub(_Bare, **live(True, True, "Otto", "Briefing"))
        self.assertEqual(settings.of_host(host),
                         {"hands_free": True, "memory": True, "memory_name": "Otto", "system_prompt": "Briefing"})

    def test_apply_makes_an_entry_live_and_nothing_gives_the_defaults(self):
        host = stub(_Bare, **live())
        settings.apply(host, {"hands_free": True, "memory": True, "memory_name": "Otto", "system_prompt": "Briefing"})
        self.assertEqual((host.hands_free.get(), host.memory_enabled.get(), host.memory_name,
                          host.agent_prompt_name), (True, True, "Otto", "Briefing"))
        settings.apply(host, {})
        self.assertEqual((host.hands_free.get(), host.memory_enabled.get(), host.memory_name,
                          host.agent_prompt_name), (False, False, "", ""))

    def test_a_host_without_them_is_left_alone_and_reads_as_the_defaults(self):
        # A bare test host, the MCP server's stand-in before 2026-11-29.
        host = stub(_Bare)
        settings.apply(host, {"hands_free": True, "memory": True, "memory_name": "Otto", "system_prompt": "Briefing"})
        self.assertEqual(vars(host), {})
        self.assertEqual(settings.of_host(host), settings.DEFAULTS)

    def test_what_a_tool_call_asks_for(self):
        self.assertEqual(settings.from_params({"text": "t"}), ({}, ""))
        self.assertEqual(settings.from_params({"hands_free": True, "memory": False}),
                         ({"hands_free": True, "memory": False}, ""))
        self.assertEqual(settings.from_params({"memory_name": "  Otto   2 "}),
                         ({"memory_name": "Otto 2"}, ""))
        # "shared" is the word for the shared memory, as it is in manage_memories.
        for word in ("shared", "Shared", ""):
            self.assertEqual(settings.from_params({"memory_name": word}), ({"memory_name": ""}, ""))
        # ...and "default" the word for the built-in system prompt.
        self.assertEqual(settings.from_params({"system_prompt": "  Morning   briefing "}),
                         ({"system_prompt": "Morning briefing"}, ""))
        for word in ("default", "Default", ""):
            self.assertEqual(settings.from_params({"system_prompt": word}),
                             ({"system_prompt": ""}, ""))

    def test_what_it_refuses(self):
        for params, said in (({"hands_free": "yes"}, "'hands_free' must be true or false"),
                             ({"memory": 1}, "'memory' must be true or false"),
                             ({"memory_name": 7}, "'memory_name' must be a string"),
                             ({"memory_name": "../escape"}, "A memory's name is 1 to 40"),
                             ({"memory_name": "versions"}, "cannot be a memory's name"),
                             ({"system_prompt": 7}, "'system_prompt' must be a string"),
                             ({"system_prompt": "../escape"}, "A system prompt's name is"),
                             ({"system_prompt": "nul"}, "cannot be a system prompt's name")):
            given, problem = settings.from_params(params)
            self.assertEqual(given, {}, params)
            self.assertTrue(problem.startswith("Error: "), params)
            self.assertIn(said, problem, params)

    def test_the_module_is_pure(self):
        src = (REPO / "myagent" / "instruction_settings.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"^(?:import|from) (\S+)", src, re.MULTILINE), ["myagent"])
        self.assertNotIn("tkinter", src)


# ── manage_instructions ────────────────────────────────────────────────────

class _ToolHost(InstructionsMixin):
    def __init__(self, store):
        self.store = store
        self.provider, self.model = "Anthropic", "claude-sonnet-5"
        self.thinking_enabled, self.thinking_effort = False, "high"
        self.thinking_budget, self.thinking_mode = 8192, "off"
        self.temperature, self.text_verbosity, self.fast_mode = 1.0, "medium", False
        self.skills, self._disabled_confirm_patterns, self._blocked_tools = {}, set(), set()
        self.agent_instruction_name = ""
        self.saves = 0

    def _load_saved_instructions(self):
        return self.store

    def _save_instructions_to_disk(self, instructions):
        self.saves += 1
        self.store = instructions

    def _upgrade_sanitize_target(self, target, provider):
        return target


class ManageInstructionsTests(unittest.TestCase):
    def test_read_reports_them_with_defaults_for_an_older_entry(self):
        host = _ToolHost({"Old": {"text": "t"},
                          "Otto": {"text": "t", "hands_free": True, "memory": True,
                                   "memory_name": "Otto", "system_prompt": "Briefing"}})
        old = json.loads(host.do_manage_instructions({"action": "read", "name": "Old"}))
        self.assertEqual({k: old[k] for k in settings.KEYS}, settings.DEFAULTS)
        otto = json.loads(host.do_manage_instructions({"action": "read", "name": "Otto"}))
        self.assertEqual({k: otto[k] for k in settings.KEYS},
                         {"hands_free": True, "memory": True, "memory_name": "Otto", "system_prompt": "Briefing"})

    def test_create_stores_what_was_given_and_defaults_for_the_rest(self):
        host = _ToolHost({})
        host.do_manage_instructions({"action": "create", "name": "Plain", "text": "t"})
        self.assertEqual({k: host.store["Plain"][k] for k in settings.KEYS}, settings.DEFAULTS)
        host.do_manage_instructions({"action": "create", "name": "Otto", "text": "t",
                                     "memory": True, "memory_name": "Otto", "hands_free": True,
                                     "system_prompt": "Briefing"})
        self.assertEqual({k: host.store["Otto"][k] for k in settings.KEYS},
                         {"hands_free": True, "memory": True, "memory_name": "Otto", "system_prompt": "Briefing"})

    def test_update_changes_only_what_it_names(self):
        host = _ToolHost({"Otto": {"text": "t", "hands_free": True, "memory": True,
                                   "memory_name": "Otto", "system_prompt": "Briefing"}})
        result = host.do_manage_instructions({"action": "update", "name": "Otto",
                                              "memory_name": "shared"})
        self.assertIn("updated", result)
        self.assertEqual({k: host.store["Otto"][k] for k in settings.KEYS},
                         {"hands_free": True, "memory": True, "memory_name": "",
                          "system_prompt": "Briefing"})
        host.do_manage_instructions({"action": "update", "name": "Otto", "hands_free": False})
        self.assertFalse(host.store["Otto"]["hands_free"])
        self.assertTrue(host.store["Otto"]["memory"])

    def test_a_bad_value_writes_nothing(self):
        host = _ToolHost({"Otto": {"text": "before"}})
        for action, extra in (("create", {"name": "New", "text": "t"}),
                              ("update", {"name": "Otto", "text": "after"})):
            result = host.do_manage_instructions(
                {"action": action, **extra, "memory": True, "memory_name": "a/b"})
            self.assertTrue(result.startswith("Error: A memory's name"), action)
        self.assertEqual(host.saves, 0)
        self.assertEqual(host.store, {"Otto": {"text": "before"}})     # not even the text

    def test_update_takes_any_one_of_them_alone_and_says_so_when_given_none(self):
        host = _ToolHost({"Otto": {"text": "t"}})
        self.assertIn("updated", host.do_manage_instructions(
            {"action": "update", "name": "Otto", "hands_free": True}))
        nothing = host.do_manage_instructions({"action": "update", "name": "Otto"})
        for key in settings.KEYS:
            self.assertIn(f"'{key}'", nothing)

    def test_the_schema_describes_all_four(self):
        tool = next(t for t in constants.META_TOOLS if t["name"] == "manage_instructions")
        props = tool["input_schema"]["properties"]
        self.assertEqual([props[k]["type"] for k in settings.KEYS], ["boolean", "boolean", "string", "string"])
        self.assertIn("Default false on create", props["hands_free"]["description"])
        self.assertIn("never one whose questions approve payments", props["hands_free"]["description"])
        self.assertIn("manage_memories", props["memory_name"]["description"])
        self.assertIn("REPLACES the built-in text", props["system_prompt"]["description"])
        self.assertIn("manage_system_prompts", props["system_prompt"]["description"])


# ── the editor ─────────────────────────────────────────────────────────────

def _editor_host(**extra):
    attrs = dict(
        provider="Anthropic", model="claude-sonnet-5", temperature=1.0,
        thinking_enabled=True, thinking_effort="low", thinking_budget=8192,
        thinking_mode="low", text_verbosity="medium", fast_mode=False,
        skills={}, _disabled_confirm_patterns=set(), _blocked_tools=set(),
        dictation_auto_send=_Var(False), announce_request=_Var(True), upgrade_target=None,
        agent_instruction_name="", streaming=False,
        _restore_model_params=lambda entry, state_file=False: None,
        _update_skills_button=lambda: None, _update_ps_safety_button=lambda: None,
        _update_title=lambda: None, _load_saved_instructions=lambda: {},
        **live(True, True, "Otto", "Briefing"))
    attrs.update(extra)
    return stub(InstructionsMixin, **attrs)


class EditorTests(unittest.TestCase):
    def test_the_environment_snapshot_holds_them(self):
        snap = _editor_host()._editor_env_snapshot()
        self.assertEqual({k: snap[k] for k in settings.KEYS},
                         {"hands_free": True, "memory": True, "memory_name": "Otto", "system_prompt": "Briefing"})

    def test_the_x_close_puts_back_what_a_browsed_page_replaced(self):
        host = _editor_host()
        host._editor_mark_env()
        settings.apply(host, {})                    # what selecting another page did
        host._editor_env_replaced = True
        host._editor_discard_env()
        self.assertEqual(settings.of_host(host),
                         {"hands_free": True, "memory": True, "memory_name": "Otto", "system_prompt": "Briefing"})

    def test_nothing_is_put_back_under_a_running_run(self):
        host = _editor_host(streaming=True)
        host._editor_mark_env()
        settings.apply(host, {})
        host._editor_env_replaced = True
        host._editor_discard_env()
        self.assertEqual(settings.of_host(host), settings.DEFAULTS)

    def test_setting_them_brings_the_two_boxes_up_to_date(self):
        host = _editor_host()
        host._memory_choice_sync = mock.Mock()
        host._prompt_choice_sync = mock.Mock()
        host._set_run_settings({"memory": True, "memory_name": "Banking",
                                "system_prompt": "Terse"})
        self.assertEqual((host.hands_free.get(), host.memory_name, host.agent_prompt_name),
                         (False, "Banking", "Terse"))
        host._memory_choice_sync.assert_called_once_with()
        host._prompt_choice_sync.assert_called_once_with()
        del host._memory_choice_sync                # a host without the boxes: nothing to sync
        del host._prompt_choice_sync
        host._set_run_settings({})
        self.assertFalse(host.memory_enabled.get())

    def test_every_editor_path_goes_through_the_table(self):
        src = (REPO / "myagent" / "instructions_mixin.py").read_text(encoding="utf-8")

        def between(start, end):
            return src[src.index(start):src.index(end)]

        self.assertIn("**instruction_settings.of_host(self)",
                      between("def _save_instruction(", "def _delete_instruction("))
        self.assertIn("self._set_run_settings({})",
                      between("def _clear_instruction_editor(", "def _on_instruction_selected("))
        self.assertIn("self._set_run_settings(entry)",
                      between("def _on_instruction_selected(", "def _apply_instruction("))
        self.assertIn("**instruction_settings.of_host(self)",
                      between("def _editor_env_snapshot(", "def _editor_mark_env("))
        self.assertIn("instruction_settings.apply(self, snap)",
                      between("def _editor_discard_env(", "def _set_run_settings("))
        manage = between("def do_manage_instructions(", "def open_instruction_editor(")
        self.assertIn("**instruction_settings.of_entry(entry)", manage)                    # read
        self.assertIn("**{**instruction_settings.DEFAULTS, **run_settings}", manage)       # create
        self.assertIn("+ instruction_settings.KEYS", manage)                               # update: accepted
        self.assertIn("entry.update(run_settings)", manage)                                # update: stored
        self.assertEqual(manage.count("instruction_settings.from_params(params)"), 2)

    def test_the_editor_shows_the_box_the_choice_and_the_window_button(self):
        src = (REPO / "myagent" / "instructions_mixin.py").read_text(encoding="utf-8")
        body = src[src.index("def open_instruction_editor"):src.index("def _editor_env_snapshot")]
        announce = body.index('text="Announce", variable=self.announce_request')
        hands_free = body.index('text="Hands-free", variable=self.hands_free')
        choice = body.index("memory_combo = self._memory_build_choice(dialog_frame)")
        buttons = body.index("buttons_frame = tk.Frame(win)")
        skills = body.index("self.skills_button = tk.Button(")
        memories = body.index('text="Memories", command=self.open_memories_window')
        # Tab order is creation order: Announce, Hands-free, Memory; Skills,
        # Memories (Safety stood between those two until 2026-12-02 — the
        # whole row is tests/test_editor_button_row.py's).
        self.assertLess(announce, hands_free)
        self.assertLess(hands_free, choice)
        self.assertLess(choice, buttons)
        self.assertLess(buttons, skills)
        self.assertLess(skills, memories)
        self.assertIn('"h": hands_free_cb,', body)
        self.assertIn('"y": memory_combo, "g": memories_btn,', body)
        # W would be Cmd+W on the Mac — Close — and is not to be taken for a button.
        self.assertNotIn('"w":', body)
        self.assertNotIn("_editor_hands_free", body)        # live variables, no draft copies
        # No letter is given twice.
        letters = re.findall(r'"(\w)": ', body[body.index("bind_mnemonics(win, {"):])
        letters = letters[:letters.index("e") + 1]          # the editor's own table ends with the text
        self.assertEqual(len(letters), len(set(letters)), letters)

    def test_closing_the_editor_takes_the_memories_window_along(self):
        src = (REPO / "myagent" / "instructions_mixin.py").read_text(encoding="utf-8")
        close = src[src.index("def _close_editor("):src.index("def _on_editor_close(")]
        self.assertLess(close.index("close_memories()"),
                        close.index("self.instruction_editor_window.destroy()"))
        self.assertIn("self._memory_combo = None",
                      src[src.index("def _nullify_editor_widgets("):src.index("def _capture_editor_geometry(")])


# ── the state file, and the -l launch ──────────────────────────────────────

class StateTests(unittest.TestCase):
    def setUp(self):
        fd, self.state_file = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.remove(self.state_file)
        self.addCleanup(lambda: os.path.exists(self.state_file) and os.remove(self.state_file))

    def host(self, **settings_):
        host = _StateHost({}, self.state_file)
        for key, value in live(**settings_).items():
            setattr(host, key, value)
        return host

    def test_the_applied_snapshot_carries_them_across_a_relaunch(self):
        self.host(hands_free=True, memory=True, name="Otto", prompt="Briefing")._save_last_state()
        with open(self.state_file, encoding="utf-8") as f:
            snap = json.load(f)["applied_instruction"]
        self.assertEqual({k: snap[k] for k in settings.KEYS},
                         {"hands_free": True, "memory": True, "memory_name": "Otto", "system_prompt": "Briefing"})
        relaunched = self.host()
        relaunched._load_last_state()
        self.assertEqual(settings.of_host(relaunched),
                         {"hands_free": True, "memory": True, "memory_name": "Otto", "system_prompt": "Briefing"})

    def test_a_state_file_from_before_the_feature_restores_the_defaults(self):
        with open(self.state_file, "w", encoding="utf-8") as f:
            json.dump({"last_instruction_name": "A",
                       "applied_instruction": {"text": "t", "images": [], "skill_modes": {}}}, f)
        host = self.host(hands_free=True, memory=True, name="left over")
        host._load_last_state()
        self.assertEqual(settings.of_host(host), settings.DEFAULTS)

    def test_a_launch_by_name_takes_them_from_the_store_entry(self):
        host = self.host()
        host._apply_instruction_entry("Otto", {"text": "t", "hands_free": True, "memory": True,
                                               "memory_name": "Otto", "system_prompt": "Briefing"})
        self.assertEqual(settings.of_host(host),
                         {"hands_free": True, "memory": True, "memory_name": "Otto", "system_prompt": "Briefing"})
        host._apply_instruction_entry("Plain", {"text": "t"})
        self.assertEqual(settings.of_host(host), settings.DEFAULTS)

    def test_a_host_without_them_saves_and_restores_as_before(self):
        host = _StateHost({}, self.state_file)          # no hands_free, no memory_enabled
        host._save_last_state()
        with open(self.state_file, encoding="utf-8") as f:
            snap = json.load(f)["applied_instruction"]
        self.assertEqual({k: snap[k] for k in settings.KEYS}, settings.DEFAULTS)
        host._load_last_state()

    def test_the_two_state_paths_go_through_the_table(self):
        src = (REPO / "myagent" / "state_mixin.py").read_text(encoding="utf-8")
        self.assertIn("**instruction_settings.of_host(self)",
                      src[src.index("def _save_last_state("):src.index("def _load_last_state(")])
        self.assertIn("instruction_settings.apply(self, entry)",
                      src[src.index("def _apply_instruction_entry("):src.index("def _merge_extra_text(")])

    def test_the_app_starts_with_both_off(self):
        src = (REPO / "MyAgent.py").read_text(encoding="utf-8")
        self.assertIn("self.hands_free = tk.BooleanVar(value=False)", src)
        self.assertIn("self.memory_enabled = tk.BooleanVar(value=False)", src)


if __name__ == "__main__":
    unittest.main()
