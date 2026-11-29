"""The conversation_cost tool (2026-11-29): what a run has cost so far, for an
instruction that reports its own cost. After the robot's tool of the same name.

stream_worker keeps the run's account in locals; `_note_cost` copies it to
`_run_cost_now` after every call's accounting — which is before that call's
tools are run — and `do_conversation_cost` reads the copy. So the call that
asked is in the figure and the reply that follows is not."""

import io
import queue
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

import myagent.streaming_mixin as sm
from myagent import constants
from myagent.helpers import _ToolBlock
from tests._util import stub
from myagent.voice_mixin import VoiceMixin
from tests.test_costlog_run_fields import _CacheHost, _Host, _OllamaHost

REPO = Path(__file__).resolve().parent.parent


def _asking(base):
    """`base`, whose tool round asks what the run has cost."""

    class _Asking(base):
        def _execute_tool(self, block):
            self.shown = self.do_conversation_cost({})
            return self.shown

    return _Asking


class _Isolated(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = mock.patch.object(sm, "APICOST_LOG_FILE",
                                    str(Path(tmp.name) / "APICostLog_test.txt"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_host(self, host):
        host.stream_worker([{"role": "user", "content": "go"}])
        return host


class DuringARun(_Isolated):
    def test_the_figure_runs_up_to_the_call_that_asked(self):
        # Sonnet 5: $2 a million in, $10 a million out. One call of 1000 in
        # and 100 out is 0.002 + 0.001 dollars.
        host = self.run_host(_asking(_Host)())
        self.assertEqual(
            host.shown,
            "The model: $0.0030 for 1 call (1,000 uncached input, 100 output, "
            "0 cache-write and 0 cache-read tokens), the call that asked this included. "
            "The reply that follows is not in it yet.\n"            "Speech: nothing was transcribed in this run.\n"            "Together so far: about $0.0030.")
        # The run goes on: by its end there is one call more than was reported.
        self.assertEqual(host._run_cost_now["calls"], 2)
        self.assertAlmostEqual(host._run_cost_now["total_cost"], 0.006)

    def test_the_cache_tokens_are_in_it(self):
        host = self.run_host(_asking(_CacheHost)())
        self.assertIn("(1,000 uncached input, 100 output, 40 cache-write and 7 cache-read "
                      "tokens)", host.shown)

    def test_a_run_served_by_two_models_is_split(self):
        class _Switching(_Host):
            def _execute_tool(self, block):
                self.model = "claude-fable-5-1"
                return "ok"

        host = self.run_host(_Switching())
        shown = host.do_conversation_cost()
        self.assertIn("The model: $0.0180 for 2 calls", shown)
        self.assertIn("By model: claude-sonnet-5 $0.0030, claude-fable-5-1 $0.0150.", shown)

    def test_a_local_model_is_free(self):
        # (The loop runs only dict-shaped tool blocks for Ollama, so this
        # host's tool round is not run: asked once the run has ended.)
        host = self.run_host(_OllamaHost())
        self.assertEqual(
            host.do_conversation_cost(),
            "The model: free (a local Ollama model, nothing is billed), 2 calls "
            "(2,000 uncached input, 200 output, 0 cache-write and 0 cache-read tokens), "
            "the call that asked this included.\n"            "Speech: nothing was transcribed in this run.\n"            "Together so far: about $0.0000.")

    def test_a_model_with_no_price_is_said_to_be_missing_from_the_dollars(self):
        host = _asking(_Host)()
        host.model = "claude-next-9"
        with mock.patch.object(sm.StreamingMixin, "_get_pricing", return_value=None):
            self.run_host(host)
        self.assertIn("The model: $0.0000 for 1 call", host.shown)
        self.assertIn("No price is known for claude-next-9, so its calls are in the token "
                      "counts and not in the dollars.", host.shown)

    def test_a_new_run_starts_from_zero(self):
        host = _Host()
        self.run_host(host)
        seen = []

        def first_call(*_args):
            seen.append(host.do_conversation_cost())
            raise RuntimeError("stop here")

        host._stream_anthropic_call = first_call
        self.run_host(host)
        self.assertEqual(seen, ["The model: no call of this run has reported what it used "
                                "yet, so nothing can be said about its cost.\n"                                "Speech: nothing was transcribed in this run.\n"                                "Together so far: about $0.0000."])


def _wav(seconds, rate=16000):
    """`seconds` of silence as the recorder makes it: 16 kHz, mono, 16 bit."""
    held = io.BytesIO()
    with wave.open(held, "wb") as clip:
        clip.setnchannels(1)
        clip.setsampwidth(2)
        clip.setframerate(rate)
        clip.writeframes(b"\0\0" * int(rate * seconds))
    return held.getvalue()


class _Hearing(VoiceMixin, _Host):
    """The loop host with the real `_voice_transcribe`, its service stubbed."""

    def _voice_transcribe_openai(self, model, cfg, wav_bytes, media=None):
        return " hello ", ""

    def _voice_transcribe_gemini(self, model, cfg, wav_bytes, media=None):
        return "hello", ""

    def _voice_transcribe_xai(self, model, cfg, wav_bytes, media=None):
        raise RuntimeError("down")

    def hear(self, seconds, provider="OpenAI", model="gpt-transcribe"):
        return self._voice_transcribe({"provider": provider, "models": {provider: model}},
                                      _wav(seconds))


class Speech(_Isolated):
    def test_what_is_transcribed_is_counted_by_its_length(self):
        host = _Hearing()
        self.assertEqual(host.hear(3)[0], "hello")
        host.hear(1.5)
        self.assertEqual(host._voice_spent, {"gpt-transcribe": [4.5, 2]})

    def test_a_transcription_that_fails_is_not_counted(self):
        host = _Hearing()
        with self.assertRaises(RuntimeError):
            host.hear(3, provider="xAI", model="grok-voice-transcribe")
        self.assertEqual(host._voice_spent_copy(), {})

    def test_a_clip_that_is_not_a_wav_is_a_piece_of_unknown_length(self):
        host = _Hearing()
        host._voice_transcribe({"provider": "OpenAI", "models": {"OpenAI": "gpt-transcribe"}},
                               b"OggS not a wav")
        self.assertEqual(host._voice_spent, {"gpt-transcribe": [0.0, 1]})

    def test_speech_during_the_run_is_estimated_and_added(self):
        # gpt-transcribe: $0.0045 a minute. Two minutes heard while the tool
        # round runs, then the tool is asked.
        class _Listening(_Hearing):
            def _execute_tool(self, block):
                self.hear(60)
                self.hear(60)
                self.shown = self.do_conversation_cost({})
                return self.shown

        host = self.run_host(_Listening())
        self.assertIn("Speech (an estimate; the transcription service bills it separately "
                      "and it is in no cost log): $0.0090 for 120 seconds of sound in 2 "
                      "pieces transcribed by gpt-transcribe.", host.shown)
        self.assertTrue(host.shown.endswith("Together so far: about $0.0120."))

    def test_a_run_counts_only_its_own_speech(self):
        # The window runs one run after another, and the Mike button is used
        # between them too.
        host = _Hearing()
        host.hear(600)
        self.run_host(host)
        self.assertIn("Speech: nothing was transcribed in this run.",
                      host.do_conversation_cost())
        host.hear(60)
        self.assertIn("$0.0045 for 60 seconds of sound in 1 piece transcribed by "
                      "gpt-transcribe.", host.do_conversation_cost())

    def test_a_transcriber_with_no_price_is_said_to_be_missing_from_the_dollars(self):
        host = self.run_host(_Hearing())
        host.hear(30, provider="Google", model="gemini-3.5-transcribe")
        shown = host.do_conversation_cost()
        self.assertIn("Speech with no known price, so not in the dollars: 30 seconds of "
                      "sound in 1 piece transcribed by gemini-3.5-transcribe.", shown)
        self.assertTrue(shown.endswith("Together so far: about $0.0060."))


class TheTool(unittest.TestCase):
    def test_before_any_run_it_says_nothing_is_known(self):
        host = stub(sm.StreamingMixin)
        self.assertIn("no call of this run has reported", host.do_conversation_cost())

    def test_it_is_offered_to_every_run_after_user_prompt(self):
        names = [t["name"] for t in constants.TOOLS]
        self.assertEqual(names[-2:], ["user_prompt", "conversation_cost"])
        tool = constants.TOOLS[-1]
        self.assertEqual(tool["input_schema"], {"type": "object", "properties": {}})
        self.assertIn("never guess one", tool["description"])
        self.assertIn("run_instruction", tool["description"])     # children are not in it
        self.assertIn("transcribing", tool["description"])        # speech is, as an estimate

    def test_the_dispatcher_routes_it(self):
        host = stub(sm.StreamingMixin, _blocked_tools=set(), queue=queue.Queue(),
                    do_conversation_cost=mock.Mock(return_value="The model: $0.0100"))
        result = host._execute_tool(_ToolBlock("conversation_cost", "t1", {}))
        self.assertEqual(result, "The model: $0.0100")
        self.assertEqual(host.queue.get_nowait()["content"],
                         "conversation_cost: what this run has cost so far\n")

    def test_claude_code_is_not_offered_it(self):
        # There is no MyAgent run behind the MCP server, so no account to read.
        src = (REPO / "claude_code_mcp" / "server.py").read_text(encoding="utf-8")
        excluded = src[src.index("EXCLUDED_TOOLS = "):src.index("CONFIRM_POLICY")]
        self.assertIn('"conversation_cost"', excluded)


if __name__ == "__main__":
    unittest.main()
