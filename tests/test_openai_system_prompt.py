"""Where an OpenAI request carries the system prompt (2026-12-21).

From GPT-6.2 on the Responses API appends the request's top-level
`instructions` AFTER `input` and bills it at the full input rate on every
call, cache hit or not (OpenAI's caching guide: "Put reusable instructions in
the first `developer` message in `input`"). Measured with
tests/check_openai_usage_live.py, a 3,100-token text sent as `instructions`:
gpt-6-astra, gpt-6.1-sol and gpt-6.1-terra wrote it to the cache and read it
back, 3 tokens left over; gpt-6.2-sol and gpt-6.3-astra cached none of it on
any call. A real headless run on gpt-6.3-astra paid for its system prompt,
about 1,860 tokens, in full on each of its three calls.

So MyAgent sends the system prompt as a `developer` message heading `input`
from GPT-6.2 on, and as `instructions` to everything older:

  * the gate      — _openai_prompt_in_input, by version, both sides measured;
  * the placement — _openai_place_system_prompt: its two shapes, that it never
                    doubles the message, an empty prompt;
  * the wire      — the api_kwargs _stream_responses_call hands the SDK;
  * the dump      — _payload_for_display shows the same placement;
  * the loop      — through the real stream_worker every call of a tool loop
                    starts with the one developer message, and the
                    replay-refusal rung, which rebuilds `input` from the
                    history, puts it back.
"""

import unittest

from myagent.openai_mixin import OpenAIMixin
from tests._util import stub
from tests.test_gpt6_params import _ReqHost
from tests.test_openai_replay import (GO, LEGACY_FC1, OUT1, _Host, bad_request, dumped,
                                      function_call, reasoning, two_call_script)

DEV = {"role": "developer", "content": "SYS"}
HI = {"role": "user", "content": "hi"}

IN_INPUT = ("gpt-6.2-astra", "gpt-6.2-sol", "gpt-6.3-astra",
            # the Healthcare configurations ride their base model's version
            "gpt-6.2-astra-healthcare", "gpt-6.2-sol-healthcare", "gpt-6.3-astra-healthcare",
            # a later 6.x tier nobody has measured: the provider's rule is
            # "models starting with GPT-6.2", and a developer message is
            # cached by every model, so it is the safe side
            "gpt-6.3-sol", "gpt-6.4-nova", "gpt-6.10-astra")
AS_INSTRUCTIONS = ("gpt-6-astra", "gpt-6-sol", "gpt-6-luna", "gpt-6.1-sol", "gpt-6.1-terra",
                   "gpt-6-astra-healthcare", "gpt-6.1-sol-healthcare",
                   "gpt-6.1-terra-healthcare", "gpt-6-luna-healthcare",
                   "gpt-5.6-terra", "gpt-5.6-sol", "gpt-5.6-luna", "gpt-5.5", "gpt-5.2",
                   "gpt-4.1", "o3", "gpt-6", "gpt-60.2-x", "")


class Gate(unittest.TestCase):

    def test_the_prompt_moves_into_input_from_gpt_6_2_on(self):
        p = stub(OpenAIMixin, provider="OpenAI", model="gpt-5.6-terra")
        for mid in IN_INPUT:
            self.assertTrue(p._openai_prompt_in_input(mid), mid)
        for mid in AS_INSTRUCTIONS:
            self.assertFalse(p._openai_prompt_in_input(mid), mid)

    def test_the_running_model_is_asked_when_none_is_named(self):
        self.assertTrue(stub(OpenAIMixin, model="gpt-6.3-astra")._openai_prompt_in_input())
        self.assertFalse(stub(OpenAIMixin, model="gpt-6-astra")._openai_prompt_in_input())
        self.assertFalse(stub(OpenAIMixin, model=None)._openai_prompt_in_input())


class Placement(unittest.TestCase):

    def place(self, model, payload, prompt="SYS"):
        stub(OpenAIMixin, provider="OpenAI", model=model)._openai_place_system_prompt(
            payload, prompt)
        return payload

    def test_an_older_model_keeps_instructions_and_its_input(self):
        payload = self.place("gpt-6.1-terra", {"model": "m", "input": [dict(HI)],
                                               "instructions": "OLD", "tools": []})
        self.assertEqual(payload["instructions"], "SYS")
        self.assertEqual(payload["input"], [HI])
        # the key stays where the request literal put it (the Debug dump's order)
        self.assertEqual(list(payload), ["model", "input", "instructions", "tools"])

    def test_from_gpt_6_2_a_developer_message_heads_the_input(self):
        history = [dict(HI)]
        payload = self.place("gpt-6.3-astra", {"model": "m", "input": history,
                                               "instructions": "SYS", "tools": []})
        self.assertNotIn("instructions", payload)
        self.assertEqual(payload["input"], [DEV, HI])
        self.assertEqual(history, [HI])          # the caller's list is not the wire's

    def test_placing_again_replaces_the_message_and_never_doubles_it(self):
        payload = self.place("gpt-6.2-sol", {"input": [dict(HI)]})
        self.place("gpt-6.2-sol", payload)
        self.assertEqual(payload["input"], [DEV, HI])
        self.place("gpt-6.2-sol", payload, prompt="NEW")
        self.assertEqual(payload["input"], [{"role": "developer", "content": "NEW"}, HI])

    def test_an_empty_prompt_adds_no_message(self):
        payload = self.place("gpt-6.3-astra", {"input": [dict(HI)], "instructions": ""}, prompt="")
        self.assertEqual(payload, {"input": [HI]})

    def test_a_request_with_no_input_yet_gets_the_message_alone(self):
        self.assertEqual(self.place("gpt-6.3-astra", {})["input"], [DEV])


class Wire(unittest.TestCase):

    def test_gpt_6_2_and_6_3_send_the_prompt_as_the_first_input_item(self):
        for model in ("gpt-6.3-astra", "gpt-6.2-astra", "gpt-6.2-sol",
                      "gpt-6.3-astra-healthcare"):
            with self.subTest(model=model):
                h = _ReqHost(model=model, effort="high")
                h.call()
                (kw,) = h.sent
                self.assertNotIn("instructions", kw)
                self.assertEqual(kw["input"], [DEV, HI])
                # the rest of the request is what it was
                self.assertEqual(kw["model"], model)
                self.assertEqual(kw["reasoning"], {"effort": "high", "summary": "auto"})
                self.assertNotIn("temperature", kw)
                self.assertIs(kw["store"], False)
                self.assertEqual([t["type"] for t in kw["tools"]],
                                 ["function", "web_search_preview", "code_interpreter"])
                self.assertEqual(kw["include"], ["code_interpreter_call.outputs",
                                                 "reasoning.encrypted_content"])

    def test_everything_older_still_sends_instructions(self):
        for model in ("gpt-6-astra", "gpt-6.1-sol", "gpt-6.1-terra", "gpt-6-luna",
                      "gpt-5.6-terra", "gpt-5.5", "gpt-4.1"):
            with self.subTest(model=model):
                h = _ReqHost(model=model)
                h.call()
                (kw,) = h.sent
                self.assertEqual(kw["instructions"], "SYS")
                self.assertEqual(kw["input"], [HI])


class Dump(unittest.TestCase):

    def test_the_debug_dump_shows_the_placement_the_wire_has(self):
        text = _ReqHost(model="gpt-6.3-astra")._payload_for_display([dict(HI)])
        self.assertNotIn('"instructions"', text)
        self.assertEqual(text.count('"SYS"'), 1)
        self.assertLess(text.index('"role": "developer"'), text.index('"role": "user"'))
        text = _ReqHost(model="gpt-6-astra")._payload_for_display([dict(HI)])
        self.assertIn('"instructions": "SYS"', text)
        self.assertNotIn('"role": "developer"', text)


class Loop(unittest.TestCase):

    FIRST = [reasoning("rs_1", "ENC1"), function_call("fc_1", "call_1")]

    def run_worker(self, script, model):
        h = _Host(script, model=model)
        history = [dict(GO)]
        h.stream_worker(history)
        self.assertEqual([m for m in h.drain_all() if m.get("type") == "error"], [])
        # the history is the conversation: it never gains the system prompt
        self.assertFalse(any(m.get("role") == "developer" for m in history))
        return h

    def test_every_call_of_a_tool_loop_starts_with_the_one_developer_message(self):
        h = self.run_worker(two_call_script(self.FIRST), "gpt-6.3-astra")
        self.assertEqual(len(h.sent), 2)
        for kw in h.sent:
            self.assertNotIn("instructions", kw)
            self.assertEqual([i for i in kw["input"] if i.get("role") == "developer"], [DEV])
        self.assertEqual(h.sent[0]["input"], [DEV, GO])
        # the second call: the same first item, then the turn as the API
        # returned it — reasoning included — and the tool's result
        self.assertEqual(h.sent[1]["input"], [DEV, GO] + [dumped(i) for i in self.FIRST] + [OUT1])

    def test_the_replay_refusal_rung_puts_the_message_back(self):
        # That rung rebuilds `input` from the history (streaming_mixin's
        # _responses_drop_replay, shared with xAI): the retry must still open
        # with the system prompt, or the model would run without one.
        script = two_call_script(self.FIRST)
        script.insert(1, bad_request("The encrypted content for item rs_1 could not be verified.",
                                     code="invalid_encrypted_content"))
        h = self.run_worker(script, "gpt-6.3-astra")
        self.assertEqual(len(h.sent), 3)                 # call 1, refused, retry
        self.assertEqual(h.sent[2]["input"], [DEV, GO, LEGACY_FC1, OUT1])
        self.assertNotIn("instructions", h.sent[2])
        self.assertEqual(h._responses_replay_off, {"OpenAI"})

    def test_an_older_model_runs_the_same_loop_on_instructions(self):
        h = self.run_worker(two_call_script(self.FIRST), "gpt-6.1-terra")
        for kw in h.sent:
            self.assertEqual(kw["instructions"], "SYS")
        self.assertEqual(h.sent[1]["input"], [GO] + [dumped(i) for i in self.FIRST] + [OUT1])


if __name__ == "__main__":
    unittest.main()
