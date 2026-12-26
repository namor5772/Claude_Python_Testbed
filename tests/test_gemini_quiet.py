"""Characterization tests for Gemini's "thinking off" wire contract
(2026-09-23 audit).

With MyAgent's Thinking checkbox OFF the Gemini call used to carry NO
thinking_config — and a Gemini 3.x tier sent nothing thinks at its DEFAULT
(probed live that day: 168 thoughts on 3.8-flash, 295 on 3.1-pro, on one
short question), billed at the output rate and shown nowhere. The quietest
setting a tier accepts differs per tier (GEMINI_QUIET_STYLES), so it is a
ladder: pre-seeded for the served tiers, learned per model per session from
the API's 400s, never able to end in a failure the old code did not have
(the last rung sends nothing). The same decision (_gemini_thinking_kwargs)
feeds the live call and the Debug payload, which until then showed Google an
Anthropic-shaped request."""
import queue
import types as pytypes
import unittest

from myagent.constants import (GEMINI_MINIMAL_NEAR_OFF_PREFIXES, GEMINI_QUIET_STYLES,
                               GEMINI_XHIGH_PREFIXES)
from myagent.gemini_mixin import GeminiMixin
from myagent.streaming_mixin import StreamingMixin
from myagent.ui_mixin import UIMixin

TOOL = {"name": "read_file", "description": "d",
        "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}}}


class _Bad400(Exception):
    code = 400


def _chunk(text="12:15"):
    part = pytypes.SimpleNamespace(thought=False, text=text, function_call=None)
    content = pytypes.SimpleNamespace(parts=[part])
    usage = pytypes.SimpleNamespace(prompt_token_count=34, candidates_token_count=5,
                                    thoughts_token_count=0, cached_content_token_count=0)
    return pytypes.SimpleNamespace(candidates=[pytypes.SimpleNamespace(content=content)],
                                   usage_metadata=usage)


def _style_of(config):
    tc = getattr(config, "thinking_config", None)
    if tc is None:
        return "none"
    if tc.thinking_budget == 0:
        return "budget0"
    if tc.thinking_budget:
        return "budget"
    level = str(tc.thinking_level)
    level = level.split(".")[-1].lower() if "." in level else level.lower()
    return {"minimal": "minimal", "low": "low"}.get(level, "level:" + level)


class _FakeModels:
    def __init__(self, reject):
        self.reject = set(reject)
        self.sent = []

    def generate_content_stream(self, model, contents, config):
        style = _style_of(config)
        self.sent.append(style)
        if style in self.reject:
            raise _Bad400(f"400 INVALID_ARGUMENT. Thinking {style} is not supported for this model.")
        return iter([_chunk()])


class _Host(GeminiMixin, UIMixin, StreamingMixin):
    """The live-call host: GeminiMixin's caller plus UIMixin's two Gemini
    detection helpers, as in App. Widget-free."""

    def __init__(self, model="gemini-3.8-flash", enabled=False, effort="high", reject=()):
        self.provider = "Google"
        self.model = model
        self.thinking_enabled = enabled
        self.thinking_effort = effort
        self.temperature = 0.4
        self.stop_requested = False
        self.queue = queue.Queue()
        self.gemini_client = pytypes.SimpleNamespace(models=_FakeModels(reject))

    def _build_system_prompt(self):
        return "SYS"

    def _get_tools(self):
        return [dict(TOOL)]

    def call(self):
        return self._stream_gemini_call([{"role": "user", "content": "hi"}], 5, False)

    def infos(self):
        out = []
        while not self.queue.empty():
            m = self.queue.get_nowait()
            if m["type"] == "tool_info":
                out.append(m["content"])
        return out


class QuietStyle(unittest.TestCase):

    def test_seeds(self):
        for mid, expected in (("gemini-4-argon", "budget0"),   # minimal a 400, budget 0 accepted (2026-10-17)
                              # the three tiers of 2026-11, probed 2026-12-04: the same rung
                              ("gemini-4-carbon", "budget0"), ("gemini-4-neon", "budget0"),
                              ("gemini-4-hydrogen", "budget0"),
                              ("gemini-4-xenon", "minimal"),    # an unlisted 4.x: starts at the top
                              # Helium (2026-12-27): unseeded on purpose — it ACCEPTS minimal
                              ("gemini-helium", "minimal"), ("gemini-4-helium", "minimal"),
                              ("gemini-3.8-flash", "budget0"), ("gemini-3.7-flash", "budget0"),
                              ("gemini-flash-latest", "budget0"), ("gemini-3.1-pro-preview", "low"),
                              ("gemini-3.1-pro-preview-customtools", "low"), ("gemini-pro-latest", "low"),
                              ("gemini-3.6-flash", "minimal"), ("gemini-3.5-flash", "minimal"),
                              ("gemini-3.5-flash-lite", "minimal"), ("gemini-3.1-flash-lite", "minimal"),
                              ("gemini-3-flash-preview", "minimal"), ("gemini-flash-lite-latest", "minimal"),
                              ("gemini-3.9-flash", "minimal"),          # unlisted: starts at the top
                              ("gemini-2.5-pro", "none"), ("gemini-2.5-flash", "budget0")):
            with self.subTest(model=mid):
                self.assertEqual(_Host(model=mid)._gemini_quiet_style(), expected)

    def test_configs_per_rung(self):
        c = GeminiMixin._gemini_quiet_config("minimal")
        self.assertEqual((str(c.thinking_level).lower().endswith("minimal"), c.include_thoughts), (True, None))
        self.assertEqual(GeminiMixin._gemini_quiet_config("budget0").thinking_budget, 0)
        self.assertTrue(str(GeminiMixin._gemini_quiet_config("low").thinking_level).lower().endswith("low"))
        self.assertIsNone(GeminiMixin._gemini_quiet_config("none"))
        self.assertEqual(GEMINI_QUIET_STYLES, ("minimal", "budget0", "low", "none"))

    def test_thinking_kwargs_is_the_one_decision(self):
        cfg, style = _Host(enabled=True, effort="high")._gemini_thinking_kwargs()
        self.assertTrue(str(cfg.thinking_level).lower().endswith("high"))
        self.assertTrue(cfg.include_thoughts)
        self.assertIsNone(style)
        cfg, style = _Host(enabled=False)._gemini_thinking_kwargs()
        self.assertEqual((cfg.thinking_budget, style), (0, "budget0"))
        self.assertEqual(_Host(model="gemini-2.0-flash")._gemini_thinking_kwargs(), (None, None))
        # 3.1-pro accepts medium now (the retired 3-pro preview's low|high
        # rule is gone): no coercion
        cfg, _ = _Host(model="gemini-3.1-pro-preview", enabled=True, effort="medium")._gemini_thinking_kwargs()
        self.assertTrue(str(cfg.thinking_level).lower().endswith("medium"))


class LiveCallLadder(unittest.TestCase):

    def test_seeded_tier_sends_its_rung_at_once(self):
        h = _Host(model="gemini-3.8-flash")
        stop, blocks, text, thinking, _label, usage = h.call()
        self.assertEqual(h.gemini_client.models.sent, ["budget0"])
        self.assertEqual((stop, text), ("end_turn", "12:15"))
        self.assertEqual(h.infos(), ["Thinking is off: gemini-3.8-flash is sent thinking_budget=0 "
                                     "(this tier's floor — a few thinking tokens remain).\n"])
        # Announced once per model per session
        h.call()
        self.assertEqual(h.infos(), [])

    def test_budget0_wording_is_per_tier(self):
        # Argon idles at 0 thoughts on budget 0 (probed 2026-10-17), 3.8 keeps
        # ~50: the same rung, two true sentences. Found the day Argon was
        # checked end to end — its notice wore the 3.8 floor wording.
        h = _Host(model="gemini-4-argon")
        h.call()
        self.assertEqual(h.gemini_client.models.sent, ["budget0"])
        self.assertEqual(h.infos(), ["Thinking is off: gemini-4-argon is sent thinking_budget=0 "
                                     "(no thinking tokens on this tier).\n"])
        describe = GeminiMixin._gemini_quiet_describe
        self.assertIn("a few thinking tokens remain", describe("budget0", "gemini-3.8-flash"))
        self.assertIn("a few thinking tokens remain", describe("budget0"))
        self.assertIn("no thinking tokens on this tier", describe("budget0", "gemini-2.5-flash"))
        self.assertIn("no thinking tokens on this tier", describe("budget0", "gemini-4-argon-20261013"))
        # 2026-12-04: Carbon idles at 0 like Argon; Neon and Hydrogen keep a
        # floor (128 and 59 thoughts on the probe), so they get the floor words
        self.assertIn("no thinking tokens on this tier", describe("budget0", "gemini-4-carbon"))
        self.assertIn("a few thinking tokens remain", describe("budget0", "gemini-4-neon"))
        self.assertIn("a few thinking tokens remain", describe("budget0", "gemini-4-hydrogen"))
        # The Debug dump reads the same words
        self.assertEqual(h._gemini_quiet_describe("budget0", h.model),
                         "thinking_budget=0 (no thinking tokens on this tier)")

    def test_minimal_wording_is_per_tier(self):
        # Helium ACCEPTS thinking_level=minimal, and there it is "near-off"
        # (Google's word), not off: probed 2026-12-27, a short ask thought 0
        # tokens and a one-word lookup over an 8K prompt 0, 121, 131 and 186
        # on four runs — where 3.6 Flash, at the same rung, idles at 0. One
        # rung, two true sentences; until that day Helium's notice wore the
        # "no thinking tokens" of the tiers that have none. Both of its ids:
        # neither is a prefix of the other.
        near_off = ("thinking_level=minimal (near-off on this tier — "
                    "some thinking tokens may remain)")
        none_left = "thinking_level=minimal (no thinking tokens)"
        self.assertEqual(GEMINI_MINIMAL_NEAR_OFF_PREFIXES, ("gemini-helium", "gemini-4-helium"))
        for mid in ("gemini-helium", "gemini-4-helium"):
            with self.subTest(model=mid):
                h = _Host(model=mid)
                h.call()
                self.assertEqual(h.gemini_client.models.sent, ["minimal"])    # the rung is unchanged
                self.assertEqual(h.infos(), [f"Thinking is off: {mid} is sent {near_off}.\n"])
                # The Debug dump reads the same words
                self.assertEqual(h._gemini_quiet_describe("minimal", h.model), near_off)
                dump = h._payload_for_display([{"role": "user", "content": "hi"}])
                self.assertIn('"thinking_off": "thinking_level=minimal (near-off on this tier', dump)
                self.assertNotIn("no thinking tokens", dump)
        describe = GeminiMixin._gemini_quiet_describe
        self.assertEqual(describe("minimal", "gemini-helium-001"), near_off)   # a dated id rides along
        # Every other tier, an unlisted one and a call that names no model
        # keep the words that are true of them.
        for mid in ("gemini-3.6-flash", "gemini-3.5-flash-lite", "gemini-3-flash-preview",
                    "gemini-3.9-flash", "gemini-4-xenon", "gemini-lithium", ""):
            with self.subTest(model=mid):
                self.assertEqual(describe("minimal", mid), none_left)
        self.assertEqual(describe("minimal"), none_left)
        h = _Host(model="gemini-3.6-flash")
        h.call()
        self.assertEqual(h.infos(), [f"Thinking is off: gemini-3.6-flash is sent {none_left}.\n"])
        # Budget 0 is not the rung Helium is sent; were it, the floor words
        # fit it (120 thinking tokens on that lookup).
        self.assertIn("a few thinking tokens remain", describe("budget0", "gemini-helium"))

    def test_unlisted_tier_learns_from_the_400(self):
        h = _Host(model="gemini-3.9-flash", reject={"minimal"})
        h.call()
        self.assertEqual(h.gemini_client.models.sent, ["minimal", "budget0"])
        self.assertEqual(h._gemini_quiet_styles["gemini-3.9-flash"], "budget0")
        infos = h.infos()
        self.assertEqual(len(infos), 2)
        self.assertIn("thinking_level=minimal", infos[0])
        self.assertTrue(infos[1].startswith("⚠ gemini-3.9-flash rejected the thinking-off setting — retrying with thinking_budget=0"))
        # The next call goes straight to the learned rung
        h.call()
        self.assertEqual(h.gemini_client.models.sent[-1], "budget0")

    def test_a_tier_that_cannot_stop_lands_on_low(self):
        h = _Host(model="gemini-3.9-pro", reject={"minimal", "budget0"})
        h.call()
        self.assertEqual(h.gemini_client.models.sent, ["minimal", "budget0", "low"])
        self.assertEqual(h._gemini_quiet_styles["gemini-3.9-pro"], "low")

    def test_the_last_rung_sends_nothing_and_succeeds(self):
        h = _Host(model="gemini-3.9-odd", reject={"minimal", "budget0", "low"})
        stop, _b, text, _t, _l, _u = h.call()
        self.assertEqual(h.gemini_client.models.sent, ["minimal", "budget0", "low", "none"])
        self.assertEqual(text, "12:15")
        self.assertEqual(h._gemini_quiet_styles["gemini-3.9-odd"], "none")

    def test_xhigh_reaches_the_wire_on_helium_and_steps_down_elsewhere(self):
        # 2026-12-27: Helium's ladder has a rung above high, and MyAgent
        # offers it on Helium's two ids alone. The wire's map is the only
        # guard a run without the editor has, so it is pinned through the
        # real call: an xhigh saved for Helium and sent to another tier goes
        # out as HIGH — it had no entry in the map and went out as MEDIUM.
        self.assertEqual(GEMINI_XHIGH_PREFIXES, ("gemini-helium", "gemini-4-helium"))
        for mid in ("gemini-helium", "gemini-4-helium", "gemini-helium-001"):
            with self.subTest(model=mid):
                h = _Host(model=mid, enabled=True, effort="xhigh")
                h.call()
                self.assertEqual(h.gemini_client.models.sent, ["level:xhigh"])
                self.assertEqual(h.infos(), [])                     # nothing to announce
                # The Debug dump shows the same value, spelled as the wire has it
                dump = h._payload_for_display([{"role": "user", "content": "hi"}])
                self.assertIn('"thinking_level": "xhigh"', dump)
                self.assertIn('"include_thoughts": true', dump)
        for mid in ("gemini-4-carbon", "gemini-4-neon", "gemini-4-hydrogen", "gemini-3.8-flash",
                    "gemini-3.1-pro-preview", "gemini-flash-latest", "gemini-4-xenon"):
            with self.subTest(model=mid):
                h = _Host(model=mid, enabled=True, effort="xhigh")
                h.call()
                self.assertEqual(h.gemini_client.models.sent, ["level:high"])
        # The rungs below it, and the two stale values, are sent as before —
        # a Max does NOT become Helium's xhigh.
        for effort, sent in (("low", "low"), ("medium", "level:medium"), ("high", "level:high"),
                             ("max", "level:high"), ("minimal", "low")):
            with self.subTest(effort=effort):
                h = _Host(model="gemini-helium", enabled=True, effort=effort)
                h.call()
                self.assertEqual(h.gemini_client.models.sent, [sent])

    def test_xhigh_survives_the_swap_to_the_legacy_budget(self):
        # A thinking 400 on the level style retries once on thinking_budget.
        # xhigh had no budget either and landed on the medium one (8,192);
        # it takes the top budget where the rung exists, high's elsewhere.
        h = _Host(model="gemini-helium", enabled=True, effort="xhigh", reject={"level:xhigh"})
        h.call()
        self.assertEqual(h.gemini_client.models.sent, ["level:xhigh", "budget"])

        def budget(mid, effort):
            host = _Host(model=mid, enabled=True, effort=effort)
            return host._gemini_thinking_config("budget").thinking_budget

        self.assertEqual(budget("gemini-helium", "xhigh"), 32768)
        self.assertEqual(budget("gemini-4-helium", "xhigh"), 32768)
        self.assertEqual(budget("gemini-2.5-flash", "xhigh"), 24576)         # no such rung: high's
        self.assertEqual(budget("gemini-helium", "high"), 24576)
        self.assertEqual(budget("gemini-helium", "max"), 32768)              # as before

    def test_thinking_on_is_untouched_and_keeps_its_own_swap(self):
        h = _Host(model="gemini-3.8-flash", enabled=True, effort="low")
        h.call()
        self.assertEqual(h.gemini_client.models.sent, ["low"])
        self.assertEqual(h.infos(), [])                         # no quiet announcement
        # A 400 on the level style still swaps to the legacy budget (the
        # 2026-07 fallback), never onto the quiet ladder
        h = _Host(model="gemini-3.8-flash", enabled=True, effort="low", reject={"low"})
        h.call()
        self.assertEqual(h.gemini_client.models.sent, ["low", "budget"])
        self.assertNotIn("gemini-3.8-flash", getattr(h, "_gemini_quiet_styles", {}))


class DebugPayload(unittest.TestCase):

    def test_google_dump_mirrors_the_wire(self):
        h = _Host(model="gemini-3.8-flash")
        text = h._payload_for_display([{"role": "user", "content": "hi"}])
        self.assertIn('"system_instruction": "SYS"', text)
        self.assertIn('"temperature": 0.4', text)
        self.assertIn('"thinking_budget": 0', text)
        self.assertIn('"thinking_off": "thinking_budget=0', text)
        self.assertIn('"function_declarations"', text)
        self.assertIn('"read_file"', text)
        self.assertNotIn('"max_tokens"', text)                  # no longer the Anthropic shape
        self.assertNotIn('"system":', text)
        h = _Host(model="gemini-3.5-flash", enabled=True, effort="medium")
        text = h._payload_for_display([{"role": "user", "content": "hi"}])
        self.assertIn('"thinking_level": "MEDIUM"', text)      # the SDK's enum value
        self.assertIn('"include_thoughts": true', text)
        self.assertNotIn("thinking_off", text)


if __name__ == "__main__":
    unittest.main()
