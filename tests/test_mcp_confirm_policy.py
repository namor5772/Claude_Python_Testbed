"""Who answers a MyAgent confirmation in the Claude Code MCP server (2027-01-01).

The user asked for "the one keystroke version" of a mail send from Claude
Code, on one condition: MyAgent's own behaviour does not change at all. So the
whole change lives in `claude_code_mcp/`: the mail tools that always confirm
are marked for Claude Code's approval prompt (`_meta`
"anthropic/requiresUserInteraction"), the confirmation of a call that arrives
from a Claude Code known to honour the marker is granted, and everything else
is refused as before — with MyAgent's own words for a refusal no person gave.

`confirm_policy.py` is the pure half and is loaded here by path (server.py
redirects stdout and builds a host at import, so it is read as text, as the
older tests of it do). The last class pins the condition itself."""

import importlib.util
import unittest
from pathlib import Path

from myagent import constants
from myagent.helpers import NOBODY_DECIDED, unconfirmed_command_text, unconfirmed_mail_note
from myagent.streaming_mixin import StreamingMixin

REPO = Path(__file__).resolve().parent.parent
FOLDER = REPO / "claude_code_mcp"


def _load():
    spec = importlib.util.spec_from_file_location("mcp_confirm_policy_under_test",
                                                  FOLDER / "confirm_policy.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cp = _load()
PROMPTED = frozenset(constants.GMAIL_CONFIRM_TOOLS + constants.PROTON_CONFIRM_TOOLS
                     + constants.OUTLOOK_CONFIRM_TOOLS)
CLAUDE = (cp.PROMPTING_CLIENT, "2.1.358")
OLD_CLAUDE = (cp.PROMPTING_CLIENT, "2.1.291")
OTHER = ("mcp", "0.1.0")
LABEL, DETAIL = "Proton proton_send", "Send a Proton email from someone@example.com?"


def decide(policy, tool, client=CLAUDE, label=LABEL, detail=DETAIL):
    return cp.decide(policy, tool, PROMPTED, client[0], client[1], label, detail)


class PolicyOf(unittest.TestCase):
    def test_unset_is_the_prompt_policy(self):
        for value in (None, "", "   "):
            self.assertEqual(cp.policy_of(value), cp.PROMPT, repr(value))
        self.assertEqual(cp.DEFAULT_POLICY, "prompt")

    def test_the_three_names_whatever_their_case(self):
        self.assertEqual(cp.policy_of("allow"), cp.ALLOW)
        self.assertEqual(cp.policy_of(" ALLOW "), cp.ALLOW)
        self.assertEqual(cp.policy_of("Deny"), cp.DENY)
        self.assertEqual(cp.policy_of("prompt"), cp.PROMPT)

    def test_a_typing_mistake_never_opens_a_gate(self):
        for value in ("alow", "allowed", "yes", "true", "1", "on", "ask"):
            self.assertEqual(cp.policy_of(value), cp.DENY, value)


class Versions(unittest.TestCase):
    def test_three_numbers_are_read(self):
        self.assertEqual(cp.version_tuple("2.1.358"), (2, 1, 358))
        self.assertEqual(cp.version_tuple(" v2.1.246"), (2, 1, 246))
        self.assertEqual(cp.version_tuple("2.1.358 (Claude Code)"), (2, 1, 358))
        self.assertEqual(cp.version_tuple("2.1.358-beta.2"), (2, 1, 358))

    def test_anything_else_is_no_version(self):
        for text in (None, "", "2.1", "next", "claude 2.1.358", "two.one.three"):
            self.assertIsNone(cp.version_tuple(text), repr(text))

    def test_the_floor_is_the_release_from_which_nothing_skips_the_prompt(self):
        # 2.1.292 (2026-10-06): the permissions page names it for the last
        # thing that could skip a marked tool's prompt, a mod's approval. The
        # marker itself is older (release notes, 2.1.246); measured on
        # 2.1.358. Raising the floor is a decision, lowering it needs
        # evidence — either way not by accident.
        self.assertEqual(cp.PROMPTING_SINCE, (2, 1, 292))
        self.assertEqual(cp.version_text(), "2.1.292")
        self.assertEqual(cp.PROMPTING_CLIENT, "claude-code")
        self.assertEqual(cp.MARKER, "anthropic/requiresUserInteraction")


class ClientPrompts(unittest.TestCase):
    def test_claude_code_from_the_floor_on(self):
        for version in ("2.1.292", "2.1.293", "2.1.358", "2.2.0", "3.0.0", "10.0.0"):
            self.assertTrue(cp.client_prompts("claude-code", version), version)
        self.assertTrue(cp.client_prompts(" Claude-Code ", "2.1.358"))

    def test_an_older_claude_code_is_not_trusted(self):
        # 2.1.246 knew the marker, and a mod's approval could still skip its prompt.
        for version in ("2.1.291", "2.1.246", "2.1.245", "2.1.0", "2.0.999", "1.9.999", "0.0.1"):
            self.assertFalse(cp.client_prompts("claude-code", version), version)

    def test_a_version_that_cannot_be_read_is_not_new_enough(self):
        for version in ("", None, "next", "2.1"):
            self.assertFalse(cp.client_prompts("claude-code", version), repr(version))

    def test_no_other_client_whatever_its_version(self):
        for name in ("mcp", "", None, "claude-code-fork", "claude", "smoke3", "claude-desktop"):
            self.assertFalse(cp.client_prompts(name, "99.0.0"), repr(name))

    def test_a_client_in_words(self):
        self.assertEqual(cp.client_text("mcp", "0.1.0"), "mcp 0.1.0")
        self.assertEqual(cp.client_text("mcp", ""), "mcp")
        self.assertEqual(cp.client_text("", None), "a client that did not name itself")


class Marking(unittest.TestCase):
    def test_the_fifteen_mail_tools_that_always_confirm(self):
        expected = {f"{family}_{action}" for family in ("gmail", "proton", "outlook")
                    for action in ("send", "reply", "send_draft", "trash", "delete_label")}
        self.assertEqual(set(PROMPTED), expected)

    def test_under_prompt_exactly_those_carry_the_marker(self):
        for tool in PROMPTED:
            self.assertEqual(cp.tool_meta(cp.PROMPT, tool, PROMPTED), {cp.MARKER: True}, tool)
            # Claude Code ignores any value but the JSON boolean true.
            self.assertIs(cp.tool_meta(cp.PROMPT, tool, PROMPTED)[cp.MARKER], True)
        for tool in ("run_command", "proton_modify_labels", "gmail_modify_labels", "gmail_search",
                     "proton_create_draft", "outlook_read", "write_file", "run_instruction", ""):
            self.assertIsNone(cp.tool_meta(cp.PROMPT, tool, PROMPTED), tool)

    def test_under_allow_and_deny_nothing_is_marked(self):
        # allow: a marker would bring back the prompt the setting exists to
        # skip. deny: it would ask a person about a call that is then refused.
        for policy in (cp.ALLOW, cp.DENY):
            for tool in sorted(PROMPTED) + ["run_command"]:
                self.assertIsNone(cp.tool_meta(policy, tool, PROMPTED), (policy, tool))
                self.assertFalse(cp.is_marked(policy, tool, PROMPTED))


class Decisions(unittest.TestCase):
    def test_a_marked_tool_called_by_claude_code_is_granted(self):
        for tool in PROMPTED:
            decision = decide(cp.PROMPT, tool)
            self.assertTrue(decision.granted, tool)
            self.assertEqual(decision.reason, "")
            self.assertIn("granted on Claude Code's approval prompt", decision.note)
            self.assertIn(LABEL, decision.note)
            self.assertIn(DETAIL, decision.note)

    def test_the_same_tool_is_refused_to_an_older_claude_code(self):
        decision = decide(cp.PROMPT, "proton_send", OLD_CLAUDE)
        self.assertFalse(decision.granted)
        self.assertIn("claude-code 2.1.291", decision.note)
        self.assertIn("2.1.292 or later", decision.note)
        self.assertIn("claude-code 2.1.291", decision.reason)
        self.assertIn("2.1.292 or later", decision.reason)

    def test_and_to_every_other_client(self):
        for client in (OTHER, ("", ""), ("claude-code", ""), ("smoke3", "9.9.9")):
            for tool in PROMPTED:
                decision = decide(cp.PROMPT, tool, client)
                self.assertFalse(decision.granted, (client, tool))
                self.assertTrue(decision.reason)
                self.assertIn(cp.ENV_VAR, decision.note)
        self.assertIn("a client that did not name itself", decide(cp.PROMPT, "gmail_send", ("", "")).note)

    def test_a_confirm_pattern_command_is_refused_whoever_asks(self):
        # The marker is per TOOL and run_command confirms only for some
        # commands: marking it would ask about every one.
        for client in (CLAUDE, OTHER):
            decision = decide(cp.PROMPT, "run_command", client, "command confirm", "pattern 'rm'")
            self.assertFalse(decision.granted)
            self.assertEqual(decision.reason, "MyAgent's dialog cannot open in Claude Code")
            self.assertIn("Claude Code's own Bash tool", decision.note)
            self.assertIn(cp.ENV_VAR, decision.note)

    def test_the_decision_is_by_the_tool_called_not_by_the_key_asked_under(self):
        # proton_modify_labels moving mail to Trash asks as proton_trash. It
        # carries no marker, so no prompt was shown: granting by the key
        # would grant a call nobody was asked about.
        decision = decide(cp.PROMPT, "proton_modify_labels", CLAUDE, "Proton proton_trash",
                          "Move 3 message(s) to Trash in someone@example.com?")
        self.assertFalse(decision.granted)
        self.assertIn("Proton proton_trash refused", decision.note)
        self.assertIn("modify_labels", decision.note)

    def test_no_call_on_record_is_refused(self):
        self.assertFalse(decide(cp.PROMPT, "").granted)

    def test_allow_grants_everything_and_says_so(self):
        for tool in ("proton_send", "run_command", "proton_modify_labels", ""):
            for client in (CLAUDE, OLD_CLAUDE, OTHER):
                decision = decide(cp.ALLOW, tool, client)
                self.assertTrue(decision.granted, (tool, client))
                self.assertEqual(decision.reason, "")
                self.assertIn("granted without MyAgent's dialog", decision.note)

    def test_deny_refuses_everything(self):
        for tool in ("proton_send", "run_command", "proton_modify_labels"):
            decision = decide(cp.DENY, tool)
            self.assertFalse(decision.granted, tool)
            self.assertIn(f"{cp.ENV_VAR}=deny", decision.reason)
            self.assertIn(f"{cp.ENV_VAR}=deny", decision.note)

    def test_a_policy_that_is_none_of_the_three_is_a_refusal(self):
        self.assertFalse(decide("alow", "proton_send").granted)
        self.assertFalse(decide("", "proton_send").granted)

    def test_every_note_is_one_warning_line(self):
        for policy in cp.POLICIES:
            for tool in ("proton_send", "run_command"):
                for client in (CLAUDE, OTHER):
                    note = decide(policy, tool, client).note
                    self.assertTrue(note.startswith("⚠ "), note)
                    self.assertNotIn("\n", note)

    def test_a_reason_completes_myagents_own_sentences(self):
        # helpers.unconfirmed_mail_note / unconfirmed_command_text write
        # "... needs a person's approval, and {reason}. Nobody approved it ..."
        reasons = {decide(cp.PROMPT, "proton_send", OTHER).reason,
                   decide(cp.PROMPT, "proton_send", OLD_CLAUDE).reason,
                   decide(cp.PROMPT, "run_command").reason,
                   decide(cp.DENY, "proton_send").reason}
        self.assertEqual(len(reasons), 4)
        for reason in reasons:
            self.assertFalse(reason.endswith("."), reason)
            self.assertFalse(reason[0].isupper() and not reason.startswith("MyAgent"), reason)
            self.assertIn(f", and {reason}. {NOBODY_DECIDED}", unconfirmed_mail_note(reason))
            self.assertIn(f", and {reason}. {NOBODY_DECIDED}", unconfirmed_command_text(reason, "rm"))


class Instructions(unittest.TestCase):
    def test_each_policy_has_its_own_and_claude_code_reads_all_of_it(self):
        texts = {policy: cp.instructions(policy, PROMPTED) for policy in cp.POLICIES}
        self.assertEqual(len(set(texts.values())), 3)
        for policy, text in texts.items():
            self.assertTrue(text.startswith("MyAgent's own tools"), policy)
            self.assertLessEqual(len(text), 4096, policy)     # what Claude Code reads of it

    def test_prompt_says_what_a_confirmation_is_here(self):
        text = cp.instructions(cp.PROMPT, PROMPTED)
        self.assertIn("The 15 mail tools that always confirm", text)
        self.assertIn("delete_label, reply, send, send_draft and trash", text)
        self.assertIn("gmail, outlook and proton", text)
        self.assertIn("approval prompt on every call, in every permission mode", text)
        self.assertIn("no second question in the conversation is needed", text)
        self.assertIn("A call the user declines was a person's decision", text)
        self.assertIn("a -p run", text)
        self.assertIn("is NOT a person's decision", text)
        self.assertIn("modify_labels", text)

    def test_allow_and_deny_name_their_setting(self):
        self.assertIn(f"{cp.ENV_VAR}=allow", cp.instructions(cp.ALLOW, PROMPTED))
        self.assertIn("only when the user asked for it", cp.instructions(cp.ALLOW, PROMPTED))
        self.assertIn(f"{cp.ENV_VAR}=deny", cp.instructions(cp.DENY, PROMPTED))
        self.assertIn("not a person's decision", cp.instructions(cp.DENY, PROMPTED))
        self.assertEqual(cp.instructions("alow", PROMPTED), cp.instructions(cp.DENY, PROMPTED))


class ServerWiring(unittest.TestCase):
    """server.py cannot be imported by a test (it redirects stdout and builds
    a host), so its wiring is read, as tests/test_memory_mixin.py reads it."""

    @classmethod
    def setUpClass(cls):
        cls.src = (FOLDER / "server.py").read_text(encoding="utf-8")

    def test_the_policy_is_read_once_and_unset_is_no_longer_deny(self):
        self.assertIn('CONFIRM_POLICY = confirm_policy.policy_of(os.environ.get("MYAGENT_MCP_CONFIRM"))',
                      self.src)
        self.assertNotIn('or "deny"', self.src)

    def test_the_prompted_tools_are_myagents_own_lists(self):
        self.assertIn("PROMPTED_TOOLS = frozenset(GMAIL_CONFIRM_TOOLS + PROTON_CONFIRM_TOOLS "
                      "+ OUTLOOK_CONFIRM_TOOLS)", self.src)

    def test_the_four_dialogs_are_answered_by_the_one_policy(self):
        self.assertEqual(self.src.count("return self._confirm_policy("), 4)
        self.assertIn("decision = confirm_policy.decide(CONFIRM_POLICY, self._mcp_tool, PROMPTED_TOOLS,",
                      self.src)

    def test_a_refusal_leaves_its_reason_for_myagents_dispatcher(self):
        self.assertIn("        if not decision.granted:\n"
                      "            self._confirm_refusal = decision.reason\n"
                      "        return decision.granted", self.src)

    def test_a_call_records_its_tool_and_client_and_forgets_them(self):
        self.assertIn("HOST._mcp_tool, HOST._mcp_client = name, client", self.src)
        self.assertIn('    finally:\n        HOST._mcp_tool, HOST._mcp_client = "", ("", "")', self.src)
        self.assertIn('HOST._confirm_refusal = ""', self.src)
        self.assertIn("_run_one, name, arguments, _client())", self.src)
        self.assertIn("server.request_context.session.client_params.clientInfo", self.src)

    def test_tools_list_carries_the_marker(self):
        self.assertIn('meta = confirm_policy.tool_meta(CONFIRM_POLICY, t["name"], PROMPTED_TOOLS)', self.src)
        self.assertIn('**({"_meta": meta} if meta else {})', self.src)

    def test_the_server_tells_a_model_what_a_confirmation_is_here(self):
        self.assertIn("instructions=confirm_policy.instructions(CONFIRM_POLICY, PROMPTED_TOOLS)", self.src)

    def test_the_slice_the_older_tests_cut_still_holds_only_the_excluded_names(self):
        start, end = self.src.index("EXCLUDED_TOOLS = "), self.src.index("CONFIRM_POLICY")
        self.assertLess(start, end)
        self.assertEqual(self.src[start:end].count("\n"), 1)


class MyAgentIsUntouched(unittest.TestCase):
    """The condition the change was made on: "this will not change the
    behaviour of MyAgent at all". Nothing MyAgent loads knows of the server,
    and what the server relies on in MyAgent is what was already there."""

    def test_nothing_outside_the_servers_folder_and_the_tests_names_it(self):
        words = ("claude_code_mcp", "confirm_policy", "requiresUserInteraction", "MYAGENT_MCP_CONFIRM")
        sources = sorted((REPO / "myagent").glob("*.py")) + sorted(REPO.glob("*.py"))
        self.assertGreater(len(sources), 40)
        for path in sources:
            text = path.read_text(encoding="utf-8", errors="replace")
            for word in words:
                self.assertNotIn(word, text, f"{path.name} names {word}")

    def test_the_confirm_lists_are_read_not_edited(self):
        # MyAgent's own lists say which tools are marked; the server sums
        # them into a set of its own and never writes to one.
        for path in sorted(FOLDER.glob("*.py")):
            src = path.read_text(encoding="utf-8")
            for name in ("GMAIL_CONFIRM_TOOLS", "PROTON_CONFIRM_TOOLS", "OUTLOOK_CONFIRM_TOOLS"):
                for write in (".append(", ".extend(", ".insert(", ".remove(", ".clear(", ".pop(",
                              " = ", " += ", "["):
                    self.assertNotIn(name + write, src, f"{path.name}: {name}{write}")

    def test_myagents_dispatcher_adds_the_truth_to_a_mail_refusal(self):
        # What the server's refusal leans on, as MyAgent has had it since
        # 2026-12-03: a reason left in _confirm_refusal during the call.
        host = StreamingMixin.__new__(StreamingMixin)
        reason = decide(cp.PROMPT, "proton_send", OTHER).reason

        def refused(params):
            host._confirm_refusal = reason
            return "user denied: proton_send was rejected by the user"

        result = host._with_confirm_note(refused, {})
        self.assertEqual(result, "user denied: proton_send was rejected by the user"
                         + unconfirmed_mail_note(reason))
        self.assertIn("This was not a person's decision", result)
        self.assertEqual(host._confirm_refusal, "")           # spent with the call

    def test_and_says_nothing_more_of_a_call_that_was_granted(self):
        host = StreamingMixin.__new__(StreamingMixin)
        self.assertEqual(host._with_confirm_note(lambda params: '{"ok": true}', {}), '{"ok": true}')

    def test_all_three_mail_families_go_through_that_dispatcher(self):
        src = (REPO / "myagent" / "streaming_mixin.py").read_text(encoding="utf-8")
        self.assertEqual(src.count("return self._with_confirm_note(method, block.input or {})"), 3)

    def test_a_refused_command_reads_the_same_place(self):
        src = (REPO / "myagent" / "safety_mixin.py").read_text(encoding="utf-8")
        self.assertIn('reason, self._confirm_refusal = getattr(self, "_confirm_refusal", ""), ""', src)
        self.assertIn("return unconfirmed_command_text(reason, info)", src)


if __name__ == "__main__":
    unittest.main()
