"""An instruction's own system prompt (2026-11-30).

Every run used to be sent the one built-in system prompt. An instruction can
now name one of the owner's named prompts instead — the entry's
`system_prompt`, '' the built-in one — which takes the built-in text's place
for that instruction's runs; the skills and the memory are still appended.

    myagent/agent_prompts.py   the files, the names and the
                               manage_system_prompts tool's rules (pure)
    myagent/prompt_mixin.py    the run hook, the editor's Prompt box, the
                               System Prompts window, the tool's dispatch
    instruction_settings.py    the setting's travel (tests/test_instruction_settings.py)

Temp folders throughout; the REAL stream_worker for what a run is sent; real
widgets on a withdrawn root for the box and the window (skipped without a
display).
"""
import os
import queue
import re
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

import myagent.streaming_mixin as sm
from myagent import agent_prompts as P
from myagent import constants, datapaths
from myagent.prompt_mixin import PromptMixin
from myagent.skills_mixin import SkillsMixin
from tests._util import stub
from tests.test_costlog_run_fields import _Host as _LoopHost
from tests.test_instruction_settings import _ToolHost

REPO = Path(__file__).resolve().parent.parent
DEFAULT = constants.DEFAULT_SYSTEM_PROMPT


class _Folder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.join(tmp.name, "agent_prompts")     # not there yet


# ── the files ──────────────────────────────────────────────────────────────

class FileTests(_Folder):
    def test_a_folder_that_is_not_there_has_no_prompts(self):
        self.assertEqual(P.names(self.root), [])
        self.assertEqual(P.find(self.root, "Terse"), "")
        self.assertFalse(P.delete(self.root, "Terse"))
        with self.assertRaises(ValueError):
            P.read(self.root, "Terse")

    def test_a_prompt_is_one_file_and_reads_back(self):
        self.assertEqual(P.write(self.root, "Terse", "  Answer in one line.\n\n"), "Terse")
        self.assertEqual(os.listdir(self.root), ["Terse.md"])       # no temporary left behind
        self.assertEqual(P.read(self.root, "Terse"), "Answer in one line.\n")
        P.write(self.root, "Banking 2", "Be careful.")
        self.assertEqual(P.names(self.root), ["Banking 2", "Terse"])

    def test_names_are_one_whatever_their_capitals(self):
        P.write(self.root, "Terse", "one")
        self.assertEqual(P.find(self.root, "TERSE"), "Terse")
        self.assertEqual(P.write(self.root, "terse", "two"), "Terse")   # the file it has, replaced
        self.assertEqual(P.names(self.root), ["Terse"])
        self.assertEqual(sorted(os.listdir(self.root)), ["Terse.md", "versions"])
        self.assertEqual(P.read(self.root, "tERSE"), "two\n")
        self.assertTrue(P.delete(self.root, "TERSE"))
        self.assertEqual(P.names(self.root), [])

    def test_what_will_not_do_as_a_name(self):
        for name in ("Terse", "Banking 2", "a", "my_prompt-3", "x" * 40):
            self.assertEqual(P.name_problem(name), "", name)
        self.assertEqual(P.name_problem(""), "")                    # the built-in one
        for name in ("../escape", "a/b", "a\\b", " lead", "trail ", "dot.md", "-dash", "é",
                     "x" * 41, "default", "Default", "nul", "COM1", 7, None):
            self.assertNotEqual(P.name_problem(name), "", name)

    def test_a_bad_name_or_an_empty_text_writes_nothing(self):
        for name, text in (("../escape", "text"), ("", "text"), ("default", "text"),
                           ("Terse", ""), ("Terse", "  \n ")):
            with self.assertRaises(ValueError):
                P.write(self.root, name, text)
        self.assertFalse(os.path.exists(self.root) and os.listdir(self.root))

    def test_files_that_are_not_prompts_are_not_listed(self):
        P.write(self.root, "Terse", "one")
        for stray in ("notes.txt", ".writing-abc.tmp", "bad name!.md", "default.md"):
            Path(self.root, stray).write_text("x", encoding="utf-8")
        self.assertEqual(P.names(self.root), ["Terse"])

    def test_which_prompt_an_entry_names_and_who_names_one(self):
        self.assertEqual(P.prompt_of({"system_prompt": "Terse"}), "Terse")
        for entry in ({}, {"system_prompt": ""}, {"system_prompt": None}, {"system_prompt": 7},
                      {"system_prompt": "../escape"}, None):
            self.assertEqual(P.prompt_of(entry), "", entry)
        store = {"B": {"system_prompt": "terse"}, "a": {"system_prompt": "Terse"},
                 "C": {"text": "t"}, "D": {"system_prompt": "Other"}}
        self.assertEqual(P.users(store, "Terse"), ["a", "B"])
        self.assertEqual(P.users(store, ""), ["C"])                 # the built-in one's
        self.assertEqual(P.users(None, "Terse"), [])

    def test_the_label_and_the_word_count(self):
        self.assertEqual((P.label(""), P.label("Terse")), ("Default", "Terse"))
        self.assertEqual((P.words("one"), P.words("one two\nthree"), P.words("")),
                         ("1 word", "3 words", "0 words"))

    def test_the_module_is_stdlib_only(self):
        src = (REPO / "myagent" / "agent_prompts.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"^(?:import|from) (\S+)", src, re.MULTILINE),
                         ["os", "re", "shutil", "tempfile", "time"])

    def test_the_folder_is_in_the_shared_dir_with_the_repo_root_as_fallback(self):
        with mock.patch.object(datapaths, "_ensured_shared_dir", lambda: "S"):
            self.assertEqual(datapaths.resolve_agent_prompts_dir(),
                             os.path.join("S", "agent_prompts"))
        with mock.patch.object(datapaths, "_ensured_shared_dir", lambda: None):
            self.assertEqual(datapaths.resolve_agent_prompts_dir(),
                             os.path.join(datapaths._BASE_DIR, "agent_prompts"))
        self.assertIn("/agent_prompts/", (REPO / ".gitignore").read_text(encoding="utf-8"))


class EarlierTextTests(_Folder):
    def kept(self, name="Terse"):
        return [Path(p).read_text(encoding="utf-8") for p in P.versions(self.root, name)]

    def test_a_new_prompt_has_none(self):
        P.write(self.root, "Terse", "one")
        self.assertEqual(P.versions(self.root, "Terse"), [])
        self.assertFalse(os.path.exists(os.path.join(self.root, "versions")))

    def test_the_text_before_each_change_is_kept_oldest_first(self):
        P.write(self.root, "Terse", "one")
        P.write(self.root, "Terse", "two")
        P.write(self.root, "terse", "three")           # within the same second, and other capitals
        self.assertEqual(self.kept(), ["one\n", "two\n"])
        self.assertEqual(P.read(self.root, "Terse"), "three\n")

    def test_saving_the_same_text_keeps_nothing(self):
        P.write(self.root, "Terse", "one")
        P.write(self.root, "Terse", "  one \n")
        self.assertEqual(self.kept(), [])

    def test_a_deleted_prompts_text_is_kept_too(self):
        P.write(self.root, "Terse", "one")
        P.delete(self.root, "Terse")
        self.assertEqual(P.names(self.root), [])
        self.assertEqual(self.kept(), ["one\n"])

    def test_only_the_last_twenty_are_kept_and_another_prompts_are_left_alone(self):
        P.write(self.root, "Terse 2", "other one")
        P.write(self.root, "Terse 2", "other two")
        for number in range(P.VERSIONS_KEPT + 6):
            P.write(self.root, "Terse", f"text {number}")
        kept = self.kept()
        self.assertEqual(len(kept), P.VERSIONS_KEPT)
        self.assertEqual(kept[-1], f"text {P.VERSIONS_KEPT + 4}\n")
        self.assertEqual(self.kept("Terse 2"), ["other one\n"])

    def test_the_versions_folder_is_not_taken_for_a_prompt(self):
        P.write(self.root, "Terse", "one")
        P.write(self.root, "Terse", "two")
        self.assertEqual(P.names(self.root), ["Terse"])
        self.assertNotEqual(P.name_problem("versions.x"), "")


# ── the tool ───────────────────────────────────────────────────────────────

BUILT_IN = "Built-in rules. Ask through user_prompt."


class ToolTests(_Folder):
    STORE = {"Otto": {"system_prompt": "Terse"}, "Plain": {"text": "t"}}

    def ask(self, own="", **params):
        return P.manage(self.root, self.STORE, own, params, BUILT_IN)

    def test_list_names_every_prompt_its_size_who_uses_it_and_this_runs(self):
        P.write(self.root, "Terse", "Answer in one line.")
        P.write(self.root, "Spare", "x")
        self.assertEqual(self.ask(own="terse", action="list"), "\n".join([
            "System prompts:",
            "- Default (built in, 5 words): used by every instruction that names no other (1 now)",
            "- Spare (1 word): used by no instruction",
            "- Terse (4 words): used by Otto - this run's"]))
        self.assertTrue(self.ask(action="list").splitlines()[1].endswith("(1 now) - this run's"))

    def test_read_gives_a_prompt_the_built_in_one_or_this_runs(self):
        P.write(self.root, "Terse", "Answer in one line.")
        self.assertEqual(self.ask(action="read", name="TERSE"),
                         "System prompt 'Terse' (4 words):\n\nAnswer in one line.")
        for name in ("default", "Default", ""):
            self.assertEqual(self.ask(action="read", name=name),
                             f"System prompt 'Default' (5 words):\n\n{BUILT_IN}")
        self.assertIn("'Terse'", self.ask(own="Terse", action="read"))      # no name: this run's
        self.assertIn("'Default'", self.ask(action="read"))
        self.assertEqual(self.ask(action="read", name="Nope"),
                         "Error: there is no system prompt named 'Nope'.")

    def test_create_makes_one_and_refuses_one_there_is(self):
        said = self.ask(action="create", name="  Terse ", content="Answer in one line.")
        self.assertTrue(said.startswith("System prompt 'Terse' created (4 words)."))
        self.assertIn("manage_instructions", said)
        self.assertEqual(P.read(self.root, "Terse"), "Answer in one line.\n")
        again = self.ask(action="create", name="terse", content="Other.")
        self.assertTrue(again.startswith("Error: there is a system prompt named 'Terse' already"))
        self.assertEqual(P.read(self.root, "Terse"), "Answer in one line.\n")

    def test_update_replaces_the_text_keeps_the_old_and_says_when_it_takes_effect(self):
        P.write(self.root, "Terse", "Answer in one line.")
        said = self.ask(action="update", name="terse", content="Answer in two lines.")
        self.assertEqual(said, "System prompt 'Terse' updated (4 words); the text it had is kept "
                               "among its earlier ones. It reaches the next run of each "
                               "instruction that names it.")
        self.assertEqual(P.read(self.root, "Terse"), "Answer in two lines.\n")
        self.assertEqual(len(P.versions(self.root, "Terse")), 1)
        own = self.ask(own="Terse", action="update", name="Terse", content="Three.")
        self.assertTrue(own.endswith("names it: this run keeps the text it started with."))
        self.assertTrue(self.ask(action="update", name="Nope", content="x").startswith(
            "Error: there is no system prompt named 'Nope'. Use create"))

    def test_copy_starts_a_second_one_from_a_prompt_the_built_in_one_or_this_runs(self):
        P.write(self.root, "Terse", "Answer in one line.")
        self.assertIn("created as a copy of 'Terse'",
                      self.ask(action="copy", name="Terse", new_name="Longer"))
        self.assertEqual(P.read(self.root, "Longer"), "Answer in one line.\n")
        self.assertIn("created as a copy of 'Default'",
                      self.ask(action="copy", name="default", new_name="Mine"))
        self.assertEqual(P.read(self.root, "Mine"), BUILT_IN + "\n")
        self.assertIn("a copy of 'Terse'", self.ask(own="Terse", action="copy", new_name="Third"))
        for params, said in ((dict(name="Terse"), "'new_name' is required"),
                             (dict(name="Terse", new_name="default"), "'new_name' is required"),
                             (dict(name="Terse", new_name="LONGER"), "named 'Longer' already"),
                             (dict(name="Nope", new_name="X"), "no system prompt named 'Nope'"),
                             (dict(name="Terse", new_name="a/b"), "A system prompt's name is")):
            self.assertIn(said, self.ask(action="copy", **params), params)
        self.assertEqual(P.names(self.root), ["Longer", "Mine", "Terse", "Third"])

    def test_delete_removes_one_keeps_its_text_and_names_who_loses_it(self):
        P.write(self.root, "Terse", "Answer in one line.")
        P.write(self.root, "Spare", "x")
        self.assertEqual(self.ask(action="delete", name="Spare"),
                         "System prompt 'Spare' deleted; the text it had is kept among its "
                         "earlier ones.")
        said = self.ask(action="delete", name="terse")
        self.assertIn("Otto still name it and will be sent the built-in prompt", said)
        self.assertEqual(P.names(self.root), [])
        self.assertEqual(len(P.versions(self.root, "Terse")), 1)
        self.assertEqual(self.ask(action="delete", name="Terse"),
                         "Error: there is no system prompt named 'Terse'.")

    def test_the_built_in_prompt_cannot_be_changed_or_deleted(self):
        for action in ("update", "delete", "create"):
            for name in ("default", "DEFAULT", ""):
                said = self.ask(action=action, name=name, content="Mine now.")
                self.assertTrue(said.startswith("Error: the built-in prompt cannot be changed "
                                                "or deleted. Copy it"), (action, name))
        self.assertFalse(os.path.exists(self.root))

    def test_what_it_refuses_writes_nothing(self):
        for params, said in ((dict(), "'action' must be one of list, read, create"),
                             (dict(action="burn"), "'action' must be one of"),
                             (dict(action="create", content="x"), "'name' is required for create"),
                             (dict(action="delete"), "'name' is required for delete"),
                             (dict(action="create", name="Terse"), "'content' is required"),
                             (dict(action="create", name="Terse", content="  "), "'content' is required"),
                             (dict(action="create", name="Terse", content=7), "'content' is required"),
                             (dict(action="create", name=7, content="x"), "'name' must be a string"),
                             (dict(action="create", name="../escape", content="x"),
                              "A system prompt's name is"),
                             (dict(action="read", name="nul"), "cannot be a system prompt's name")):
            result = self.ask(**params)
            self.assertTrue(result.startswith("Error: "), params)
            self.assertIn(said, result, params)
        self.assertEqual(P.manage(self.root, {}, "", None, BUILT_IN),
                         "Error: the tool takes an object with an 'action'.")
        self.assertFalse(os.path.exists(self.root))

    def test_a_folder_that_cannot_be_written_is_an_error_not_a_crash(self):
        with mock.patch.object(P, "write", side_effect=OSError("disk full")):
            self.assertEqual(self.ask(action="create", name="Terse", content="x"),
                             "Error: that could not be done: disk full")

    def test_it_is_a_meta_tool_after_memories_with_these_actions(self):
        names = [t["name"] for t in constants.META_TOOLS]
        self.assertEqual(names[names.index("manage_memories") + 1], "manage_system_prompts")
        tool = next(t for t in constants.META_TOOLS if t["name"] == "manage_system_prompts")
        self.assertEqual(tuple(tool["input_schema"]["properties"]["action"]["enum"]), P.ACTIONS)
        self.assertEqual(tool["input_schema"]["required"], ["action"])
        for said in ("REPLACES the built-in", "cannot be changed or deleted", "user_prompt",
                     "NEXT run", "is kept on disk"):
            self.assertIn(said, tool["description"], said)
        self.assertNotIn("manage_system_prompts", sm.PARALLEL_SAFE_TOOLS)   # it writes: one at a time

    def test_the_dispatcher_routes_it(self):
        from myagent.helpers import _ToolBlock
        host = stub(sm.StreamingMixin, _blocked_tools=set(), queue=queue.Queue(),
                    do_manage_system_prompts=mock.Mock(return_value="System prompts:"))
        self.assertEqual(host._execute_tool(_ToolBlock("manage_system_prompts", "t1",
                                                       {"action": "list"})), "System prompts:")
        host.do_manage_system_prompts.assert_called_once_with({"action": "list"})
        self.assertEqual(host.queue.get_nowait()["content"], "manage_system_prompts: list\n")
        host._execute_tool(_ToolBlock("manage_system_prompts", "t2", None))     # a sloppy model's null
        host.do_manage_system_prompts.assert_called_with({})

    def test_the_mcp_server_offers_it(self):
        src = (REPO / "claude_code_mcp" / "server.py").read_text(encoding="utf-8")
        excluded = src[src.index("EXCLUDED_TOOLS = "):src.index("CONFIRM_POLICY")]
        self.assertNotIn("manage_system_prompts", excluded)


class ToolOnTheAppTests(_Folder):
    def host(self, name="", streaming=False, **extra):
        attrs = dict(_agent_prompts_dir=self.root, agent_prompt_name=name, queue=queue.Queue(),
                     system_prompt="x", streaming=streaming,
                     _load_saved_instructions=lambda: {"Otto": {"system_prompt": "Terse"}})
        attrs.update(extra)
        return stub(PromptMixin, **attrs)

    def test_it_reads_and_writes_the_apps_own_folder_and_store(self):
        host = self.host()
        self.assertIn("created", host.do_manage_system_prompts(
            {"action": "create", "name": "Terse", "content": "Answer in one line."}))
        self.assertEqual(P.names(self.root), ["Terse"])
        self.assertIn("- Terse (4 words): used by Otto",
                      host.do_manage_system_prompts({"action": "list"}))
        self.assertIn(DEFAULT, host.do_manage_system_prompts({"action": "read"}))

    def test_this_runs_prompt_is_the_one_it_started_with(self):
        P.write(self.root, "Terse", "Answer in one line.")
        P.write(self.root, "Other", "Other text.")
        host = self.host("Terse", streaming=True)
        host._agent_prompt_load()
        host.agent_prompt_name = "Other"            # picked in an editor left open
        self.assertIn("'Terse'", host.do_manage_system_prompts({"action": "read"}))
        host.streaming = False                      # between runs: the applied instruction's
        self.assertIn("'Other'", host.do_manage_system_prompts({"action": "read"}))

    def test_a_run_that_fell_back_is_on_the_built_in_one(self):
        host = self.host("Gone", streaming=True)
        host._agent_prompt_load()
        self.assertIn("'Default'", host.do_manage_system_prompts({"action": "read"}))

    def test_a_change_reaches_an_open_window_and_the_editors_box_on_the_tk_thread(self):
        root = mock.Mock()
        host = self.host(root=root)
        for action, extra, refreshes in (
                ("list", {}, False), ("read", {}, False),
                ("create", {"name": "Terse", "content": "x"}, True),
                ("update", {"name": "Terse", "content": "y"}, True),
                ("copy", {"name": "Terse", "new_name": "Two"}, True),
                ("delete", {"name": "Two"}, True)):
            root.after.reset_mock()
            host.do_manage_system_prompts({"action": action, **extra})
            self.assertEqual(root.after.called, refreshes, action)
        root.after.assert_called_with(0, host._prompt_ui_refresh)
        host._prompts_reload, host._prompt_choice_sync = mock.Mock(), mock.Mock()
        host._prompt_ui_refresh()
        host._prompts_reload.assert_called_once_with()
        host._prompt_choice_sync.assert_called_once_with()

    def test_manage_instructions_points_at_what_the_tool_made(self):
        host = _CheckingHost({"Otto": {"text": "t"}}, self.root)
        refused = host.do_manage_instructions({"action": "update", "name": "Otto",
                                               "system_prompt": "Terse"})
        self.assertIn("Make it first (manage_system_prompts, action create)", refused)
        host.do_manage_system_prompts({"action": "create", "name": "Terse", "content": "One line."})
        self.assertIn("updated", host.do_manage_instructions(
            {"action": "update", "name": "Otto", "system_prompt": "Terse"}))


# ── a run ──────────────────────────────────────────────────────────────────

class _Run(_Folder):
    def host(self, name=""):
        host = stub(PromptMixin, _agent_prompts_dir=self.root, agent_prompt_name=name,
                    queue=queue.Queue(), system_prompt="left over from the run before")
        return host

    def said(self, host):
        out = []
        while not host.queue.empty():
            out.append(host.queue.get_nowait())
        return out


class RunHookTests(_Run):
    def test_an_instruction_without_one_is_sent_the_built_in_text(self):
        host = self.host()
        host._agent_prompt_load()
        self.assertEqual(host.system_prompt, DEFAULT)
        self.assertEqual(self.said(host), [])

    def test_a_named_prompt_takes_its_place_and_the_pane_says_so(self):
        P.write(self.root, "Terse", "Answer in one line.")
        host = self.host("terse")                       # capitals do not matter
        host._agent_prompt_load()
        self.assertEqual(host.system_prompt, "Answer in one line.")
        (line,) = self.said(host)
        self.assertEqual(line["content"], "System prompt 'terse': 4 words, in place of the "
                                          "built-in one.\n")

    def test_the_next_run_without_one_is_back_on_the_built_in_text(self):
        P.write(self.root, "Terse", "Answer in one line.")
        host = self.host("Terse")
        host._agent_prompt_load()
        host.agent_prompt_name = ""
        host._agent_prompt_load()
        self.assertEqual(host.system_prompt, DEFAULT)

    def test_a_prompt_that_is_gone_is_a_warning_and_the_built_in_text(self):
        for name, said in (("Gone", "there is no system prompt named 'Gone'"),
                           ("../escape", "A system prompt's name is")):
            host = self.host(name)
            host._agent_prompt_load()
            self.assertEqual(host.system_prompt, DEFAULT, name)
            (line,) = self.said(host)
            self.assertTrue(line["content"].startswith("⚠ "), name)
            self.assertIn(said, line["content"])
            self.assertIn("built-in", line["content"])

    def test_a_file_emptied_by_hand_is_a_warning_too(self):
        os.makedirs(self.root)
        Path(self.root, "Blank.md").write_text("  \n", encoding="utf-8")
        host = self.host("Blank")
        host._agent_prompt_load()
        self.assertEqual(host.system_prompt, DEFAULT)
        self.assertIn("is empty", self.said(host)[0]["content"])


class _SentHost(PromptMixin, SkillsMixin, _LoopHost):
    """The cost-log loop host with the real prompt methods: records the
    system prompt each call would send."""

    def __init__(self, root, name):
        super().__init__()
        self._agent_prompts_dir = root
        self.agent_prompt_name = name
        self.system_prompt = DEFAULT
        self.skills = {"Tone": {"mode": "enabled", "content": "Be kind."},
                       "Maps": {"mode": "on_demand", "content": "x", "description": "maps"}}
        self.sent = []

    def _stream_anthropic_call(self, messages, max_retries, label_emitted):
        self.sent.append(self._build_system_prompt())
        return super()._stream_anthropic_call(messages, max_retries, label_emitted)


class RealLoopTests(_Folder):
    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = mock.patch.object(sm, "APICOST_LOG_FILE", os.path.join(tmp.name, "log.txt"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_host(self, name):
        host = _SentHost(self.root, name)
        host.stream_worker([{"role": "user", "content": "go"}])
        return host

    def test_every_call_of_the_run_is_sent_the_named_prompt_with_the_skills_after_it(self):
        P.write(self.root, "Terse", "Answer in one line.")
        host = self.run_host("Terse")
        self.assertEqual(len(host.sent), 2)
        self.assertEqual(host.sent[0], host.sent[1])            # frozen for the run
        self.assertTrue(host.sent[0].startswith("Answer in one line.\n\n## Skill: Tone\nBe kind."))
        self.assertIn("## On-Demand Skills", host.sent[0])
        self.assertNotIn("You are an autonomous AI agent", host.sent[0])
        self.assertIsNone(host._run_system_prompt)              # let go at the run's end

    def test_a_run_without_one_is_sent_what_it_always_was(self):
        host = self.run_host("")
        self.assertTrue(host.sent[0].startswith(DEFAULT + "\n\n## Skill: Tone"))

    def test_the_prompt_is_read_once_so_an_edit_reaches_the_next_run(self):
        P.write(self.root, "Terse", "Answer in one line.")

        class _Edited(_SentHost):
            def _execute_tool(self, block):
                P.write(self._agent_prompts_dir, "Terse", "Answer at length.")
                return "ok"

        host = _Edited(self.root, "Terse")
        host.stream_worker([{"role": "user", "content": "go"}])
        self.assertTrue(all(sent.startswith("Answer in one line.") for sent in host.sent))
        host.sent.clear()
        host._calls_made = 0
        host.stream_worker([{"role": "user", "content": "again"}])
        self.assertTrue(host.sent[0].startswith("Answer at length."))

    def test_the_loop_loads_it_just_before_the_freeze(self):
        src = (REPO / "myagent" / "streaming_mixin.py").read_text(encoding="utf-8")
        worker = src[src.index("def stream_worker("):]
        load = worker.index('getattr(self, "_agent_prompt_load", None)')
        freeze = worker.index('getattr(self, "_freeze_system_prompt", None)')
        wake = worker.index('getattr(self, "_memory_wake", None)')
        self.assertLess(load, freeze)
        self.assertLess(freeze, wake)       # the memory is appended to what was frozen


# ── manage_instructions ────────────────────────────────────────────────────

class _CheckingHost(PromptMixin, _ToolHost):
    def __init__(self, store, root):
        super().__init__(store)
        self._agent_prompts_dir = root
        self.agent_prompt_name = ""


class ManageInstructionsTests(_Folder):
    def test_a_name_must_be_a_prompt_there_is(self):
        P.write(self.root, "Terse", "Answer in one line.")
        host = _CheckingHost({"Otto": {"text": "before"}}, self.root)
        for action, extra in (("create", {"name": "New", "text": "t"}),
                              ("update", {"name": "Otto", "text": "after"})):
            result = host.do_manage_instructions({"action": action, **extra,
                                                  "system_prompt": "Nope"})
            self.assertTrue(result.startswith("Error: there is no system prompt named 'Nope'"),
                            action)
        self.assertEqual(host.saves, 0)
        self.assertEqual(host.store, {"Otto": {"text": "before"}})

    def test_an_existing_one_is_given_and_default_takes_it_away(self):
        P.write(self.root, "Terse", "Answer in one line.")
        host = _CheckingHost({"Otto": {"text": "t"}}, self.root)
        self.assertIn("updated", host.do_manage_instructions(
            {"action": "update", "name": "Otto", "system_prompt": "Terse"}))
        self.assertEqual(host.store["Otto"]["system_prompt"], "Terse")
        self.assertIn('"system_prompt": "Terse"',
                      host.do_manage_instructions({"action": "read", "name": "Otto"}))
        host.do_manage_instructions({"action": "update", "name": "Otto",
                                     "system_prompt": "default"})
        self.assertEqual(host.store["Otto"]["system_prompt"], "")

    def test_a_host_with_no_folder_to_look_in_lets_a_name_pass(self):
        host = _ToolHost({"Otto": {"text": "t"}})       # no prompt_mixin
        self.assertIn("updated", host.do_manage_instructions(
            {"action": "update", "name": "Otto", "system_prompt": "Anything"}))


# ── the editor's box and the window: real widgets ──────────────────────────

class _WindowHost(PromptMixin):
    def __init__(self, tk_root, root, store=None):
        self.root = tk_root
        self._agent_prompts_dir = root
        self.agent_prompt_name = ""
        self.store = store or {}
        self.placed, self.remembered, self.saved = [], [], 0
        self.dialog_returns = None      # what the text dialog gives back
        self.dialog_seen = []

    def _load_saved_instructions(self):
        return self.store

    def _place_window(self, win, kind, size, parent=None, min_size=None):
        self.placed.append((kind, size))

    def _remember_geometry(self, kind, win):
        self.remembered.append(kind)

    def _save_last_state(self):
        self.saved += 1

    def _memory_text_dialog(self, parent, title, text, hint, editable):
        self.dialog_seen.append((title, text))
        return self.dialog_returns


class _Widgets(_Folder):
    def setUp(self):
        super().setUp()
        try:
            self.tk = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"no display: {error}")
        self.tk.withdraw()
        self.addCleanup(self.tk.destroy)

    def button(self, win, text):
        stack = [win]
        while stack:
            widget = stack.pop()
            if isinstance(widget, tk.Button) and widget.cget("text") == text:
                return widget
            stack.extend(widget.winfo_children())
        raise AssertionError(f"no {text} button")

    def of_class(self, win, kind):
        stack, found = [win], []
        while stack:
            widget = stack.pop()
            if type(widget) is kind:
                found.append(widget)
            stack.extend(widget.winfo_children())
        return found


class EditorBoxTests(_Widgets):
    def test_the_box_lists_default_and_the_prompts_and_shows_the_live_one(self):
        P.write(self.root, "Terse", "one")
        P.write(self.root, "banking", "two")
        host = _WindowHost(self.tk, self.root)
        host.agent_prompt_name = "Terse"
        box = host._prompt_build_choice(tk.Frame(self.tk))
        self.assertEqual(list(box["values"]), ["Default", "banking", "Terse"])
        self.assertEqual(host._prompt_choice_var.get(), "Terse")
        self.assertEqual(str(box.cget("state")), "readonly")

    def test_a_pick_is_live_at_once_and_default_is_the_empty_name(self):
        P.write(self.root, "Terse", "one")
        host = _WindowHost(self.tk, self.root)
        host._prompt_build_choice(tk.Frame(self.tk))
        host._prompt_choice_var.set("Terse")
        host._on_prompt_choice()
        self.assertEqual(host.agent_prompt_name, "Terse")
        host._prompt_choice_var.set("Default")
        host._on_prompt_choice()
        self.assertEqual(host.agent_prompt_name, "")

    def test_a_name_whose_file_is_gone_is_still_shown(self):
        host = _WindowHost(self.tk, self.root)
        host.agent_prompt_name = "Gone"
        box = host._prompt_build_choice(tk.Frame(self.tk))
        self.assertEqual(list(box["values"]), ["Default", "Gone"])
        self.assertEqual(host._prompt_choice_var.get(), "Gone")

    def test_the_sync_follows_the_setting_and_does_nothing_without_an_editor(self):
        P.write(self.root, "Terse", "one")
        host = _WindowHost(self.tk, self.root)
        host._prompt_choice_sync()                      # no box yet
        box = host._prompt_build_choice(tk.Frame(self.tk))
        P.write(self.root, "New one", "x")
        host.agent_prompt_name = "New one"
        host._prompt_choice_sync()
        self.assertEqual(list(box["values"]), ["Default", "New one", "Terse"])
        self.assertEqual(host._prompt_choice_var.get(), "New one")
        box.destroy()
        host._prompt_choice_sync()                      # the editor closed


class WindowTests(_Widgets):
    def open(self, host):
        host.open_prompts_window()
        win = host._prompts_window
        self.addCleanup(lambda: win.winfo_exists() and win.destroy())
        return win

    def shown(self, win):
        (listbox,) = self.of_class(win, tk.Listbox)
        (text,) = self.of_class(win, tk.Text)
        picked = listbox.curselection()
        return (list(listbox.get(0, tk.END)), listbox.get(picked[0]) if picked else None,
                text.get("1.0", "end-1c"))

    def test_it_opens_on_the_instructions_prompt_placed_like_the_other_windows(self):
        P.write(self.root, "Terse", "Answer in one line.")
        host = _WindowHost(self.tk, self.root, {"Otto": {"system_prompt": "Terse"}})
        host.agent_prompt_name = "Terse"
        win = self.open(host)
        self.assertEqual(self.shown(win), (["Default", "Terse"], "Terse", "Answer in one line."))
        self.assertEqual(win.title(), "System Prompts — Terse")
        self.assertEqual(host.placed, [("prompts", (900, 620))])
        labels = [w.cget("text") for w in self.of_class(win, tk.Label)]
        self.assertIn("Used by: Otto", labels)
        host.open_prompts_window()                      # a second press raises it
        self.assertIs(host._prompts_window, win)

    def test_default_is_shown_and_cannot_be_changed_or_deleted(self):
        host = _WindowHost(self.tk, self.root)
        win = self.open(host)
        self.assertEqual(self.shown(win), (["Default"], "Default", DEFAULT))
        with mock.patch("myagent.prompt_mixin.messagebox") as box:
            self.button(win, "Edit").invoke()
            self.button(win, "Delete").invoke()
        self.assertEqual(box.showinfo.call_count, 2)
        self.assertEqual(host.dialog_seen, [])
        self.assertEqual(P.names(self.root), [])

    def test_new_starts_from_the_built_in_text(self):
        host = _WindowHost(self.tk, self.root)
        host._prompt_build_choice(tk.Frame(self.tk))
        win = self.open(host)
        host.dialog_returns = "Answer in one line."
        with mock.patch("myagent.prompt_mixin.simpledialog.askstring", return_value=" Terse "):
            self.button(win, "New").invoke()
        self.assertEqual(host.dialog_seen, [("System prompt 'Terse'", DEFAULT)])
        self.assertEqual(P.read(self.root, "Terse"), "Answer in one line.\n")
        self.assertEqual(self.shown(win)[:2], (["Default", "Terse"], "Terse"))
        self.assertEqual(list(host._prompt_combo["values"]), ["Default", "Terse"])  # the editor's box too

    def test_a_cancelled_or_emptied_text_makes_no_prompt(self):
        host = _WindowHost(self.tk, self.root)
        win = self.open(host)
        with mock.patch("myagent.prompt_mixin.simpledialog.askstring", return_value="Terse"), \
                mock.patch("myagent.prompt_mixin.messagebox") as box:
            host.dialog_returns = None
            self.button(win, "New").invoke()
            host.dialog_returns = "   "
            self.button(win, "New").invoke()
        box.showinfo.assert_called_once()
        self.assertEqual(P.names(self.root), [])

    def test_a_name_that_will_not_do_or_is_taken_is_refused(self):
        P.write(self.root, "Terse", "one")
        host = _WindowHost(self.tk, self.root)
        win = self.open(host)
        for typed in ("../escape", "TERSE", "default"):
            with mock.patch("myagent.prompt_mixin.simpledialog.askstring", return_value=typed), \
                    mock.patch("myagent.prompt_mixin.messagebox") as box:
                self.button(win, "New").invoke()
            box.showwarning.assert_called_once()
        self.assertEqual(host.dialog_seen, [])

    def test_edit_replaces_the_text_and_copy_starts_from_the_one_shown(self):
        P.write(self.root, "Terse", "Answer in one line.")
        host = _WindowHost(self.tk, self.root)
        host.agent_prompt_name = "Terse"
        win = self.open(host)
        host.dialog_returns = "Answer in two lines."
        self.button(win, "Edit").invoke()
        self.assertEqual(host.dialog_seen[-1], ("System prompt 'Terse'", "Answer in one line.\n"))
        self.assertEqual(P.read(self.root, "Terse"), "Answer in two lines.\n")
        host.dialog_returns = "Answer in three lines."
        with mock.patch("myagent.prompt_mixin.simpledialog.askstring", return_value="Longer"):
            self.button(win, "Copy").invoke()
        self.assertEqual(host.dialog_seen[-1], ("System prompt 'Longer'", "Answer in two lines.\n"))
        self.assertEqual(P.names(self.root), ["Longer", "Terse"])
        self.assertEqual(P.read(self.root, "Terse"), "Answer in two lines.\n")

    def test_delete_asks_first_and_names_who_loses_it(self):
        P.write(self.root, "Terse", "one")
        host = _WindowHost(self.tk, self.root, {"Otto": {"system_prompt": "Terse"}})
        host.agent_prompt_name = "Terse"
        win = self.open(host)
        with mock.patch("myagent.prompt_mixin.messagebox") as box:
            box.askyesno.return_value = False
            self.button(win, "Delete").invoke()
            self.assertEqual(P.names(self.root), ["Terse"])
            self.assertIn("Otto will be sent the built-in prompt", box.askyesno.call_args[0][1])
            box.askyesno.return_value = True
            self.button(win, "Delete").invoke()
        self.assertEqual(P.names(self.root), [])
        # Still named by the instruction: listed, and said to be gone.
        names, picked, text = self.shown(win)
        self.assertEqual((names, picked), (["Default", "Terse"], "Default"))

    def test_closing_remembers_where_it_was(self):
        host = _WindowHost(self.tk, self.root)
        win = self.open(host)
        host._close_prompts_window(save_state=True)
        self.assertFalse(win.winfo_exists())
        self.assertEqual((host.remembered, host.saved), (["prompts"], 1))
        self.assertIsNone(host._prompts_window)
        host._close_prompts_window()                    # none open: nothing


# ── the wiring ─────────────────────────────────────────────────────────────

class WiringTests(unittest.TestCase):
    def read(self, *parts):
        return REPO.joinpath(*parts).read_text(encoding="utf-8")

    def test_the_app_and_the_mcp_server_are_made_of_the_mixin(self):
        app = self.read("MyAgent.py")
        self.assertIn("from myagent.prompt_mixin import PromptMixin", app)
        self.assertIn("MemoryMixin, PromptMixin,", app)
        self.assertIn('self.agent_prompt_name = ""', app)
        self.assertIn("self.system_prompt = DEFAULT_SYSTEM_PROMPT", app)
        server = self.read("claude_code_mcp", "server.py")
        self.assertIn("MemoryMixin, PromptMixin,", server)
        self.assertIn('self.agent_prompt_name = ""', server)

    def test_the_editor_has_the_box_after_memory_and_the_button_after_memories(self):
        src = self.read("myagent", "instructions_mixin.py")
        body = src[src.index("def open_instruction_editor"):src.index("def _editor_env_snapshot")]
        self.assertLess(body.index("self._memory_build_choice(dialog_frame)"),
                        body.index("prompt_combo = self._prompt_build_choice(dialog_frame)"))
        self.assertLess(body.index('text="Memories", command=self.open_memories_window'),
                        body.index('text="Prompts", command=self.open_prompts_window'))
        self.assertIn('"j": prompt_combo,', body)
        close = src[src.index("def _close_editor("):src.index("def _on_editor_close(")]
        self.assertLess(close.index("close_prompts()"),
                        close.index("self.instruction_editor_window.destroy()"))
        self.assertIn("self._prompt_combo = None",
                      src[src.index("def _nullify_editor_widgets("):
                          src.index("def _capture_editor_geometry(")])

    def test_an_open_window_is_among_those_whose_geometry_is_kept(self):
        src = self.read("myagent", "state_mixin.py")
        self.assertIn('("prompts", getattr(self, "_prompts_window", None))', src)

    def test_the_prompt_methods_selfbot_pins_are_untouched(self):
        # The named text reaches a request through self.system_prompt alone.
        src = self.read("myagent", "skills_mixin.py")
        self.assertNotIn("agent_prompt", src)
        self.assertIn("parts = [self.system_prompt]", src)

    def test_a_chat_file_does_not_gain_the_key_that_marks_a_selfbot_chat(self):
        # datapaths tells the two apps' chats apart by system_prompt_name.
        for name in ("prompt_mixin.py", "agent_prompts.py", "instruction_settings.py"):
            self.assertNotIn("system_prompt_name", self.read("myagent", name), name)


if __name__ == "__main__":
    unittest.main()
