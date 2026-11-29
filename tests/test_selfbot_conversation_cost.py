"""SelfBot's conversation_cost tool (2026-11-29): what the session has cost so
far, model and speech. MyAgent's tool of the same name reports a run
(tests/test_conversation_cost.py); SelfBot's account is the process's — the
figures its close writes to the cost log — so it covers every chat since the
program started.

The loop tests drive the REAL stream_worker against the parity module's fake
client: call 1 asks for the tool, call 2 is the reply that reports it."""
import unittest
from types import SimpleNamespace

from myagent import constants
from tests.test_conversation_cost import _wav
from tests.test_selfbot_anthropic_parity import (
    OPUS55, SelfBot, _app, _final, _needs_selfbot, _reply, _usage,
)
from tests.test_selfbot_costlog import _TempLog

HEARD = {"provider": "OpenAI", "models": {"OpenAI": "gpt-transcribe"}}


def _asks(block_id="c1"):
    return SimpleNamespace(type="tool_use", name="conversation_cost", id=block_id, input={})


def _asking_steps():
    """A reply of two calls: the tool asked for (100 in, 20 out), then the answer."""
    return [_final(stop_reason="tool_use", content=[_asks()], usage=_usage(100, 20, 0, 0)),
            _final(usage=_usage(10, 5, 0, 0))]


def _shown(app):
    """The tool's result as the model was given it."""
    for message in reversed(app.messages if getattr(app, "messages", None) else []):
        content = message.get("content")
        if isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    return block["content"]
    raise AssertionError("no tool result was given back")


def _hearing(app):
    """Stub the transcription service under the real `_voice_transcribe`."""
    app._voice_transcribe_openai = lambda model, cfg, wav, media=None: ("hello", "")
    return app


@_needs_selfbot
class RealLoopTests(_TempLog):
    def ask(self, app):
        app._state_file = "app_state.json"
        messages = [{"role": "user", "content": "What has this cost?"}]
        app.messages = messages
        _reply(app, messages)
        return _shown(app)

    def priced(self, tokens_in, tokens_out):
        row = SelfBot.App._get_pricing(OPUS55, tokens_in)
        return tokens_in * row["input"] + tokens_out * row["output"]

    def test_the_figure_runs_up_to_the_call_that_asked(self):
        app = _app(steps=_asking_steps())
        shown = self.ask(app)
        cost = self.priced(100, 20)
        self.assertEqual(
            shown,
            f"The model: ${cost:.4f} for 1 call (100 uncached input, 20 output, 0 cache-write "
            "and 0 cache-read tokens), the call that asked this included. The reply that "
            "follows is not in it yet. It is the whole session: every chat since SelfBot "
            "was started.\n"
            "Speech: nothing was transcribed in this session.\n"
            f"Together so far: about ${cost:.4f}.")
        # The reply came after: the session's account has one call more.
        self.assertEqual(app._session_calls, 2)
        self.assertGreater(app._session_cost, cost)

    def test_a_new_chat_does_not_begin_a_new_account(self):
        app = _app(steps=_asking_steps() + _asking_steps())
        self.ask(app)
        shown = self.ask(app)            # a second chat in the same program
        self.assertIn("for 3 calls (210 uncached input, 45 output", shown)

    def test_speech_since_the_program_started_is_estimated_and_added(self):
        # gpt-transcribe: $0.0045 a minute. Two minutes dictated before the
        # question is asked.
        app = _hearing(_app(steps=_asking_steps()))
        app._voice_transcribe(HEARD, _wav(60))
        app._voice_transcribe(HEARD, _wav(60))
        shown = self.ask(app)
        self.assertIn("Speech (an estimate; the transcription service bills it separately "
                      "and it is in no cost log): $0.0090 for 120 seconds of sound in 2 "
                      "pieces transcribed by gpt-transcribe.", shown)
        self.assertTrue(shown.endswith(
            f"Together so far: about ${self.priced(100, 20) + 0.009:.4f}."))


@_needs_selfbot
class ToolTests(unittest.TestCase):
    def bare(self, **attrs):
        app = SelfBot.App.__new__(SelfBot.App)
        values = dict(_session_had_usage=False, _session_cost=0.0, _session_calls=0,
                      _session_tokens_in=0, _session_tokens_out=0,
                      _session_tokens_cache_write=0, _session_tokens_cache_read=0,
                      _session_per_model={})
        values.update(attrs)
        for name, value in values.items():
            setattr(app, name, value)
        return app

    def test_before_any_call_it_says_nothing_is_known(self):
        self.assertEqual(
            self.bare().do_conversation_cost(),
            "The model: no call of this session has reported what it used yet, so nothing "
            "can be said about its cost.\n"
            "Speech: nothing was transcribed in this session.\n"
            "Together so far: about $0.0000.")

    def test_a_session_served_by_two_models_is_split(self):
        app = self.bare(_session_had_usage=True, _session_cost=0.018, _session_calls=2,
                        _session_tokens_in=2000, _session_tokens_out=200,
                        _session_per_model={"claude-sonnet-5": [0.003, 1000, 100, 0, 0],
                                            "claude-fable-5-1": [0.015, 1000, 100, 0, 0]})
        shown = app.do_conversation_cost({})
        self.assertIn("The model: $0.0180 for 2 calls", shown)
        self.assertIn("By model: claude-sonnet-5 $0.0030, claude-fable-5-1 $0.0150.", shown)

    def test_a_model_with_no_price_is_said_to_be_missing_from_the_dollars(self):
        app = self.bare(_session_had_usage=True, _session_calls=1, _session_tokens_in=100,
                        _session_tokens_out=20,
                        _session_per_model={"claude-next-9": [0.0, 100, 20, 0, 0]})
        self.assertIn("No price is known for claude-next-9, so its calls are in the token "
                      "counts and not in the dollars.", app.do_conversation_cost())

    def test_it_is_always_offered_with_its_own_wording(self):
        names = [t["name"] for t in SelfBot.TOOLS]
        self.assertEqual(names, ["run_command", "csv_search", "conversation_cost"])
        tool = SelfBot.TOOLS[-1]
        self.assertEqual(tool["input_schema"], {"type": "object", "properties": {}})
        self.assertIn("never guess one", tool["description"])
        self.assertIn("every chat since", tool["description"])
        # MyAgent's wording is a run's: its children and its remembering.
        self.assertNotIn("run_instruction", tool["description"])
        mine = next(t for t in constants.TOOLS if t["name"] == "conversation_cost")
        self.assertIn("run_instruction", mine["description"])


if __name__ == "__main__":
    unittest.main()
