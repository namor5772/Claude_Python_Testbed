"""manage_instructions create stores the model settings it is given (2026-12-03).

The tool's schema has always offered `provider`, `model`, `temperature`, the
four thinking fields, `text_verbosity` and `fast_mode`, each described as
"optional for update; create inherits current" — and create took them and
dropped them without a word: the new instruction got the CALLING run's
settings whatever the call said. Found live the same day: a Sonnet run asked
for a Haiku instruction, got "created successfully", and ran its tests on
Sonnet.

Now a given setting wins over the calling run's, stored as update stores it
(the thinking mode lower-cased); the ones a call omits are this run's, as
before — the instruction's own during a model upgrade, never the upgrade's
(tests/test_review_upgrade.py). The reply of a call that names any ends with
which were given and which are this run's; a call that names none gets the
reply it always got. Refused before anything is written: a provider MyAgent
does not have, a model that is not a name, and another provider's name with
no model (the model would be this run's, which that provider does not serve).
The upgrade target is checked for the provider the entry ends up with.

Pinned over the real `do_manage_instructions` and an in-memory store
(tests/test_meta_layout.py's host).
"""

import copy
import queue
import unittest

from myagent import constants
from myagent.helpers import _ToolBlock
from myagent.instructions_mixin import InstructionsMixin
from tests.test_meta_layout import _E2EInstrHost, _method, _read, tool_host

RUN = {"provider": "Anthropic", "model": "claude-sonnet-5", "temperature": 1.0,
       "thinking_enabled": True, "thinking_effort": "low", "thinking_budget": 8192,
       "thinking_mode": "low", "text_verbosity": "medium", "fast_mode": False}
HAIKU = {"provider": "Anthropic", "model": "claude-haiku-5-5", "temperature": 0.0,
         "thinking_enabled": True, "thinking_effort": "medium", "thinking_budget": 4096,
         "thinking_mode": "medium", "text_verbosity": "low", "fast_mode": False}
KEYS = tuple(RUN)


def live_host(**live):
    """tool_host() with some of the run's live settings changed (it sets the
    nine itself, so they cannot be passed to it again)."""
    host = tool_host()
    for key, value in live.items():
        setattr(host, key, value)
    return host


def create(host, **given):
    return host.do_manage_instructions({"action": "create", "name": "New", "text": "do it", **given})


def model_settings(entry):
    return {key: entry[key] for key in KEYS}


class GivenSettingsTests(unittest.TestCase):

    def test_the_nine_keys_are_the_stores_and_in_its_order(self):
        self.assertEqual(InstructionsMixin._MODEL_KEYS, KEYS)

    def test_a_call_that_names_none_gets_this_runs_and_the_reply_it_always_got(self):
        h = tool_host()
        self.assertEqual(create(h), "Instruction 'New' created successfully.")
        self.assertEqual(model_settings(h.store["New"]), RUN)

    def test_all_nine_given_are_all_stored(self):
        h = tool_host()
        out = create(h, **HAIKU)
        self.assertEqual(model_settings(h.store["New"]), HAIKU)
        self.assertEqual(out, "Instruction 'New' created successfully. Model settings: "
                              "Anthropic / claude-haiku-5-5 — provider, model, temperature, "
                              "thinking_enabled, thinking_effort, thinking_budget, thinking_mode, "
                              "text_verbosity, fast_mode as given.")

    def test_the_ones_a_call_omits_are_this_runs_and_the_reply_says_which(self):
        h = tool_host()
        out = create(h, model="claude-haiku-5-5", thinking_mode="medium")
        self.assertEqual(model_settings(h.store["New"]),
                         {**RUN, "model": "claude-haiku-5-5", "thinking_mode": "medium"})
        self.assertEqual(out, "Instruction 'New' created successfully. Model settings: "
                              "Anthropic / claude-haiku-5-5 — model, thinking_mode as given; "
                              "provider, temperature, thinking_enabled, thinking_effort, "
                              "thinking_budget, text_verbosity, fast_mode from this run.")

    def test_a_given_value_that_is_false_or_zero_is_still_a_given_value(self):
        h = live_host(fast_mode=True)
        create(h, temperature=0.0, thinking_enabled=False, fast_mode=False, thinking_budget=0)
        entry = h.store["New"]
        self.assertEqual((entry["temperature"], entry["thinking_enabled"], entry["fast_mode"],
                          entry["thinking_budget"]), (0.0, False, False, 0))

    def test_a_null_names_nothing(self):
        h = tool_host()
        out = create(h, provider=None, model=None, temperature=None, thinking_mode=None)
        self.assertEqual(out, "Instruction 'New' created successfully.")
        self.assertEqual(model_settings(h.store["New"]), RUN)

    def test_the_thinking_mode_is_lower_cased_as_update_stores_it(self):
        h = tool_host()
        create(h, thinking_mode="Max")
        self.assertEqual(h.store["New"]["thinking_mode"], "max")
        h.do_manage_instructions({"action": "update", "name": "New", "thinking_mode": "XHigh"})
        self.assertEqual(h.store["New"]["thinking_mode"], "xhigh")

    def test_create_and_update_store_a_setting_alike(self):
        made, changed = tool_host(), tool_host()
        create(made, **HAIKU)
        create(changed)
        changed.do_manage_instructions({"action": "update", "name": "New", **HAIKU})
        self.assertEqual(model_settings(made.store["New"]), model_settings(changed.store["New"]))

    def test_the_filing_note_comes_first(self):
        h = tool_host()
        out = create(h, model="claude-haiku-5-5", section="Banking")
        self.assertTrue(out.startswith("Instruction 'New' created successfully. "
                                       "Filed under 'Banking'. Model settings: Anthropic / "
                                       "claude-haiku-5-5 — model as given; "), out)

    def test_nothing_else_of_the_entry_changes(self):
        plain, given = tool_host(), tool_host()
        create(plain)
        create(given, **HAIKU)
        rest = lambda entry: {k: v for k, v in entry.items() if k not in KEYS}   # noqa: E731
        self.assertEqual(rest(plain.store["New"]), rest(given.store["New"]))

    def test_another_providers_instruction_from_this_run(self):
        h = tool_host()
        out = create(h, provider="OpenAI", model="gpt-6-luna", thinking_mode="high")
        entry = h.store["New"]
        self.assertEqual((entry["provider"], entry["model"], entry["thinking_mode"]),
                         ("OpenAI", "gpt-6-luna", "high"))
        self.assertIn("Model settings: OpenAI / gpt-6-luna — provider, model, thinking_mode as given; "
                      "temperature, thinking_enabled, thinking_effort, thinking_budget, "
                      "text_verbosity, fast_mode from this run.", out)


class DuringAnUpgradeTests(unittest.TestCase):
    """While a run is upgraded the live model fields are the upgrade's; the
    store gets the instruction's own (the stash) — and a given one still wins."""

    ORIGINAL = {"model": "claude-sonnet-5", "thinking_enabled": True, "thinking_effort": "low",
                "thinking_budget": 8192, "thinking_mode": "low", "call": 3}

    def upgraded(self):
        return live_host(model="claude-fable-5-2", thinking_effort="max", thinking_mode="max",
                         _upgrade_original=dict(self.ORIGINAL))

    def test_the_omitted_ones_are_the_instructions_own_not_the_upgrades(self):
        h = self.upgraded()
        create(h, temperature=0.2)
        entry = h.store["New"]
        self.assertEqual((entry["model"], entry["thinking_mode"], entry["temperature"]),
                         ("claude-sonnet-5", "low", 0.2))

    def test_a_given_model_wins_over_both(self):
        h = self.upgraded()
        create(h, model="claude-haiku-5-5", thinking_mode="medium")
        entry = h.store["New"]
        self.assertEqual((entry["model"], entry["thinking_mode"], entry["thinking_effort"]),
                         ("claude-haiku-5-5", "medium", "low"))


class RefusalTests(unittest.TestCase):
    """What cannot be honoured as it stands is refused, and nothing is written."""

    def refused(self, host, out):
        self.assertTrue(out.startswith("Error: "), out)
        self.assertTrue(out.endswith("Nothing was created."), out)
        self.assertEqual(host.saves, 0)
        self.assertNotIn("New", host.store)

    def test_another_provider_needs_its_model(self):
        h = tool_host()
        out = create(h, provider="OpenAI")
        self.refused(h, out)
        self.assertEqual(out, "Error: 'model' is required with provider 'OpenAI': this run is on "
                              "Anthropic, and its model (claude-sonnet-5) is not one of OpenAI's. "
                              "Nothing was created.")

    def test_the_refusal_names_the_instructions_model_during_an_upgrade(self):
        h = live_host(model="claude-fable-5-2",
                      _upgrade_original=dict(DuringAnUpgradeTests.ORIGINAL))
        self.assertIn("its model (claude-sonnet-5)", create(h, provider="Google"))

    def test_this_runs_own_provider_needs_none(self):
        h = tool_host()
        out = create(h, provider="Anthropic")
        self.assertIn("Model settings: Anthropic / claude-sonnet-5 — provider as given; ", out)
        self.assertEqual(h.saves, 1)

    def test_a_provider_myagent_does_not_have(self):
        for bad in ("Mistral", "anthropic", "", 7):
            with self.subTest(provider=bad):
                h = tool_host()
                out = create(h, provider=bad, model="x")
                self.refused(h, out)
                self.assertIn("Unknown provider", out)
                self.assertIn("Anthropic, OpenAI, Google, xAI, Moonshot, Ollama", out)

    def test_a_model_that_is_not_a_name(self):
        for bad in ("", "   ", 5, ["claude-haiku-5-5"]):
            with self.subTest(model=bad):
                h = tool_host()
                self.refused(h, create(h, model=bad))

    def test_the_other_checks_still_come_first_and_write_nothing(self):
        h = tool_host()
        out = h.do_manage_instructions({"action": "create", "name": "Pay", "text": "t",
                                        "provider": "Mistral"})
        self.assertEqual(out, "Error: Instruction 'Pay' already exists. Use 'update' to modify it.")
        out = h.do_manage_instructions({"action": "create", "name": "New", "provider": "OpenAI"})
        self.assertEqual(out, "Error: 'text' is required when creating an instruction.")
        self.assertEqual(h.saves, 0)

    def test_update_is_as_it_was(self):
        # update never checked a provider or a model, and still does not: the
        # entry it changes exists, and the caller may be half-way through.
        h = tool_host()
        before = copy.deepcopy(h.store["Pay"])
        out = h.do_manage_instructions({"action": "update", "name": "Pay", "provider": "OpenAI"})
        self.assertEqual(out, "Instruction 'Pay' updated successfully.")
        self.assertEqual(h.store["Pay"], {**before, "provider": "OpenAI"})


class UpgradeTargetTests(unittest.TestCase):
    """The upgrade target belongs to the ENTRY's provider."""

    def test_it_is_checked_for_the_provider_the_call_gives(self):
        h = tool_host()
        create(h, provider="OpenAI", model="gpt-6-luna",
               upgrade_target={"model": "gpt-6-astra", "level": "Max", "fast": True})
        self.assertEqual(h.store["New"]["upgrade_target"],
                         {"provider": "OpenAI", "model": "gpt-6-astra", "level": "Max",
                          "fast": False})          # fast is Anthropic's

    def test_without_a_given_provider_it_is_this_runs_as_before(self):
        h = tool_host()
        create(h, model="claude-haiku-5-5",
               upgrade_target={"model": "claude-fable-5-2", "level": "Max", "fast": True})
        self.assertEqual(h.store["New"]["upgrade_target"],
                         {"provider": "Anthropic", "model": "claude-fable-5-2", "level": "Max",
                          "fast": True})

    def test_none_given_stays_none(self):
        h = tool_host()
        create(h, provider="OpenAI", model="gpt-6-luna")
        self.assertIsNone(h.store["New"]["upgrade_target"])    # the provider default applies


class DispatchAndSchemaTests(unittest.TestCase):

    def test_through_the_dispatch(self):
        h = tool_host(_E2EInstrHost, queue=queue.Queue())
        out = h._execute_tool(_ToolBlock("manage_instructions", "toolu_1", {
            "action": "create", "name": "New", "text": "t", **HAIKU}))
        self.assertIn("created successfully. Model settings: Anthropic / claude-haiku-5-5", out)
        self.assertEqual(model_settings(h.store["New"]), HAIKU)

    def test_the_schema_no_longer_says_create_ignores_them(self):
        tool = next(t for t in constants.META_TOOLS if t["name"] == "manage_instructions")
        props = tool["input_schema"]["properties"]
        for key in KEYS:
            with self.subTest(key=key):
                text = props[key]["description"]
                self.assertNotIn("inherits current", text)
                self.assertIn("create uses this run's when it is omitted", text)
        self.assertIn("needs `model` with it", props["provider"]["description"])
        self.assertIn("the model settings the create call gives", tool["description"])
        self.assertNotIn("inherits current", _read("myagent", "constants.py"))

    def test_the_schema_offers_every_provider_create_accepts(self):
        tool = next(t for t in constants.META_TOOLS if t["name"] == "manage_instructions")
        self.assertEqual(tool["input_schema"]["properties"]["provider"]["enum"], constants.PROVIDERS)

    def test_create_checks_before_it_builds_and_overrides_after(self):
        src = _method(_read("myagent", "instructions_mixin.py"), "do_manage_instructions")
        create_src = src[src.index('if action == "create":'):src.index('if action == "update":')]
        check = create_src.index("problem = self._given_model_problem(given)")
        build = create_src.index("**self._store_model_fields(),")
        override = create_src.index("entry.update(given)")
        save = create_src.index("self._save_instructions_to_disk(instructions)")
        self.assertLess(check, build)
        self.assertLess(build, override)
        self.assertLess(override, save)


if __name__ == "__main__":
    unittest.main()
