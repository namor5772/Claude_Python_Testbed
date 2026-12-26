"""Claude Opus 5.6 and Claude Sonnet 5.6 (`claude-opus-5-6`,
`claude-sonnet-5-6`, both live 2026-12-21) in MyAgent and SelfBot (wired
2026-12-22).

Both ids had been in the pickers for a day — the pickers are the live
listing — and every version gate already had an answer for them. Three of
those answers were wrong, none of them visibly:

- PRICE. Each bills its 5.5 sibling's card ($4 / $20 and $2 / $10, cache
  reads at 0.05x), but neither id is under its sibling's prefix, so each
  longest-prefix-matched the bare family row: Opus 5.6 by `claude-opus-5`
  (25% over on every token, 2.5x on cache reads), Sonnet 5.6 by
  `claude-sonnet-5` (2x on cache reads). No warning, because a row matched.
- THE OFF SWITCH. Sonnet 5.5 had moved Off to `between_tools`, and the
  detector read "5.5 and later". Sonnet 5.6 has no off switch at all — its
  Models API tree lists disabled AND between_tools unsupported, and both are a
  400 live — so a run on it with Thinking Off was sent between_tools and ended
  on call 1 (no rung reads that 400). It is the first always-on Sonnet.
- FAST MODE. The Opus gate was "5 and later", and Opus 5.6 has no fast mode on
  the Claude API ("'claude-opus-5-6' does not support the `speed` parameter",
  a 400 with the beta header and without, probed 2026-12-22). The 400 rung
  recovers the call but learns fast mode off for the SESSION, every other
  model's included, so the gate became a window: Opus 5 and 5.5.

Everything else was already right and is pinned here so that it stays right:
the binding and the refusal fallbacks (both accepted live on both ids, with
their beta headers), the server-tool triple, the 128K ceiling, no temperature,
effort low..max. What this module drives: the two price tables through the
real lookups; the detectors; the REAL _stream_anthropic_call over
tests/test_fast_mode.py's capturing fake client, and the Debug dump beside
it; the Model upgrade's levels and speed for the two ids; the lists and the
defaults that did NOT move (one has since, at the user's request: Sonnet 5.6
does the remembering from 2026-12-27); SelfBot's twins on real builders.
"""

import unittest

import SelfBot
from myagent.anthropic_mixin import AnthropicMixin
from myagent.constants import (ADAPTIVE_THINKING_MODELS, ANTHROPIC_ALWAYS_ON_OPUS_MIN,
                               ANTHROPIC_ALWAYS_ON_SONNET_MIN, ANTHROPIC_FAST_MODE_BETA,
                               ANTHROPIC_FAST_OPUS_VERSIONS, ANTHROPIC_FAST_PRICING,
                               ANTHROPIC_LONG_CONTEXT_PRICING, ANTHROPIC_PRICING,
                               ANTHROPIC_SERVER_FALLBACK_BETA, ANTHROPIC_SERVER_FALLBACKS,
                               ANTHROPIC_THINKING_BINDING_BETA, DEFAULT_MODEL,
                               FALLBACK_MODELS, MEMORY_KEEPER_MODELS, META_TOOLS,
                               UPGRADE_DEFAULT_TARGETS)
from myagent.streaming_mixin import StreamingMixin
from myagent.ui_mixin import UIMixin
from tests._util import stub
from tests.test_fast_mode import _WireHost
from tests.test_model_upgrade import drained, host as upgrade_host, probe
from tests.test_review_providers import _AnthropicDumpHost, _Var

OPUS56, SONNET56 = "claude-opus-5-6", "claude-sonnet-5-6"
OPUS55, SONNET55 = "claude-opus-5-5", "claude-sonnet-5-5"
BOTH = (OPUS56, SONNET56)
SIBLING = {OPUS56: OPUS55, SONNET56: SONNET55}
FAMILY = {OPUS56: "claude-opus-5", SONNET56: "claude-sonnet-5"}
LADDER = ["Adaptive", "Low", "Medium", "High", "Xhigh", "Max"]
BINDING = {"prefix_mismatch_behavior": "drop_block"}
BOUND = {"type": "adaptive", "display": "summarized", "block_binding": BINDING}
TRIPLE = [{"type": "web_search_20260209", "name": "web_search"},
          {"type": "web_fetch_20260209", "name": "web_fetch"},
          {"type": "code_execution_20260521", "name": "code_execution"}]
HI = [{"role": "user", "content": "hi"}]


def _ui(model, **extra):
    return stub(UIMixin, provider="Anthropic", model=model,
                _anthropic_unsupported=set(), **extra)


# ── 1. the price ─────────────────────────────────────────────────────────

class PricingTests(unittest.TestCase):
    def test_each_bills_its_5_5_siblings_card_from_a_row_of_its_own(self):
        self.assertEqual(ANTHROPIC_PRICING[OPUS56], (4.00, 20.00, 5.00, 0.20))
        self.assertEqual(ANTHROPIC_PRICING[SONNET56], (2.00, 10.00, 2.50, 0.10))
        for model in BOTH:
            with self.subTest(model=model):
                self.assertEqual(ANTHROPIC_PRICING[model], ANTHROPIC_PRICING[SIBLING[model]])
                prefix, row = StreamingMixin._pricing_match("Anthropic", model)
                self.assertEqual(prefix, model)                 # its own row, not the family's
                self.assertEqual(row, ANTHROPIC_PRICING[model])
                self.assertIsNone(StreamingMixin._unpriced_model_warning("Anthropic", model))
                self.assertIsNone(StreamingMixin._generic_pricing_warning("Anthropic", model))
                # Plain tuples: SelfBot unpacks the table directly.
                self.assertIs(type(ANTHROPIC_PRICING[model]), tuple)

    def test_the_per_token_rates_the_cost_line_multiplies_by(self):
        p = StreamingMixin._get_pricing("Anthropic", OPUS56)
        for key, per_mtok in (("input", 4.00), ("output", 20.00),
                              ("cache_write", 5.00), ("cache_read", 0.20)):
            self.assertAlmostEqual(p[key], per_mtok / 1_000_000, places=12, msg=key)
        p = StreamingMixin._get_pricing("Anthropic", SONNET56)
        for key, per_mtok in (("input", 2.00), ("output", 10.00),
                              ("cache_write", 2.50), ("cache_read", 0.10)):
            self.assertAlmostEqual(p[key], per_mtok / 1_000_000, places=12, msg=key)
        # Cache reads are 0.05x input on both, not the standard 0.1x.
        for model in BOTH:
            row = ANTHROPIC_PRICING[model]
            self.assertAlmostEqual(row[3], 0.05 * row[0], places=9, msg=model)
            self.assertAlmostEqual(row[2], 1.25 * row[0], places=9, msg=model)

    def test_what_the_family_prefix_charged_until_the_rows_existed(self):
        # The fault itself: without a row of its own each id is priced —
        # silently — by the bare family row, which is dearer.
        for model in BOTH:
            with self.subTest(model=model):
                before = {k: v for k, v in ANTHROPIC_PRICING.items() if k != model}
                prefix, row = StreamingMixin._pricing_match("Anthropic", model, table=before)
                self.assertEqual(prefix, FAMILY[model])
                self.assertGreater(row[3], ANTHROPIC_PRICING[model][3])   # cache reads over
        self.assertEqual(ANTHROPIC_PRICING["claude-opus-5"], (5.00, 25.00, 6.25, 0.50))
        self.assertEqual(ANTHROPIC_PRICING["claude-sonnet-5"], (2.00, 10.00, 2.50, 0.20))

    def test_a_long_prompt_bills_the_same_card(self):
        # The pricing page: every Claude 4.6+ model but Haiku 5.5 has the
        # whole 1M window at standard rates.
        for model in BOTH:
            with self.subTest(model=model):
                self.assertFalse(any(model.startswith(p) for p in ANTHROPIC_LONG_CONTEXT_PRICING))
                base = StreamingMixin._get_pricing("Anthropic", model)
                long_ = StreamingMixin._get_pricing("Anthropic", model, prompt_tokens=900_000)
                self.assertEqual(long_, base)
                self.assertNotIn("long_context", long_)

    def test_the_fast_table(self):
        # Opus 5.6's row is the PUBLISHED fast price for a mode the Claude API
        # does not serve it in: without it the id would match claude-opus-5's
        # fast row, $10 / $50, should a call ever come back served fast.
        self.assertEqual(ANTHROPIC_FAST_PRICING[OPUS56], (8.00, 40.00, 10.00, 0.40))
        self.assertEqual(ANTHROPIC_FAST_PRICING[OPUS56],
                         tuple(2 * p for p in ANTHROPIC_PRICING[OPUS56]))
        prefix, _row = StreamingMixin._pricing_match("Anthropic", OPUS56,
                                                     table=ANTHROPIC_FAST_PRICING)
        self.assertEqual(prefix, OPUS56)
        p = StreamingMixin._get_pricing("Anthropic", OPUS56, speed="fast")
        self.assertAlmostEqual(p["input"], 8e-06, places=12)
        self.assertAlmostEqual(p["output"], 40e-06, places=12)
        self.assertAlmostEqual(p["cache_read"], 0.40e-06, places=12)
        without = {k: v for k, v in ANTHROPIC_FAST_PRICING.items() if k != OPUS56}
        self.assertEqual(StreamingMixin._pricing_match("Anthropic", OPUS56, table=without)[0],
                         "claude-opus-5")
        # Sonnet 5.6 has no fast mode anywhere and no fast price: unpriced.
        self.assertFalse(any(SONNET56.startswith(p) for p in ANTHROPIC_FAST_PRICING))
        self.assertIsNone(StreamingMixin._get_pricing("Anthropic", SONNET56, speed="fast"))


# ── 2. the detectors ─────────────────────────────────────────────────────

class GateTests(unittest.TestCase):
    def test_both_are_always_on_and_take_the_whole_ladder(self):
        for model in BOTH + (OPUS56 + "-20261221", SONNET56 + "-20261221"):
            with self.subTest(model=model):
                h = _ui(model)
                self.assertTrue(h._is_anthropic_always_on_thinking())
                self.assertEqual(h._model_supports_thinking(), "adaptive")
                self.assertTrue(h._is_anthropic_adaptive_model())
                self.assertTrue(h._anthropic_thinking_on_by_default())
                self.assertTrue(h._anthropic_rejects_temperature())
                self.assertTrue(h._anthropic_supports_xhigh_effort())
                self.assertTrue(h._anthropic_supports_max_effort())
                self.assertEqual(h._anthropic_mode_values(), LADDER)        # no Off
                self.assertEqual(AnthropicMixin._anthropic_output_cap_for(model), 128000)
        for model in BOTH:
            self.assertIn(model, ADAPTIVE_THINKING_MODELS)

    def test_the_sonnet_floor(self):
        self.assertEqual(ANTHROPIC_ALWAYS_ON_SONNET_MIN, (5, 6))
        self.assertEqual(ANTHROPIC_ALWAYS_ON_OPUS_MIN, (5, 5))              # unchanged
        h = _ui(SONNET56)
        for mid in (SONNET56, "claude-sonnet-5-6-20261221", "claude-sonnet-5-7",
                    "claude-sonnet-6", "claude-sonnet-6-0"):
            self.assertTrue(h._is_anthropic_always_on_thinking(mid), mid)
        for mid in (SONNET55, "claude-sonnet-5-5-20260928", "claude-sonnet-5",
                    "claude-sonnet-5-20260629",          # a date, not a minor
                    "claude-sonnet-4-6", "claude-sonnet-4-5-20250929",
                    "claude-haiku-5-5", "claude-opus-5"):
            self.assertFalse(h._is_anthropic_always_on_thinking(mid), mid)
        self.assertFalse(stub(UIMixin, provider="OpenAI", model=SONNET56)
                         ._is_anthropic_always_on_thinking())

    def test_sonnet_5_5_keeps_its_off_rung(self):
        h = _ui(SONNET55)
        self.assertFalse(h._is_anthropic_always_on_thinking())
        self.assertEqual(h._anthropic_mode_values(), ["Off"] + LADDER)
        self.assertTrue(h._is_anthropic_sonnet_55())

    def test_a_stale_off_is_shown_and_logged_as_adaptive(self):
        for model in BOTH:
            with self.subTest(model=model):
                h = _ui(model, thinking_mode="off", thinking_enabled=False,
                        temperature=0.7, fast_mode=False)
                self.assertEqual(UIMixin._get_model_param_summary(h), "mode=Adaptive")
                self.assertEqual(UIMixin._anthropic_mode_coerce("Off", h._anthropic_mode_values()),
                                 "Adaptive")
                self.assertEqual(UIMixin._anthropic_mode_coerce("None", h._anthropic_mode_values()),
                                 "Adaptive")

    def test_neither_has_fast_mode_on_the_claude_api(self):
        self.assertEqual(ANTHROPIC_FAST_OPUS_VERSIONS, ((5, 0), (5, 6)))
        for model in BOTH + (OPUS56 + "-20261221",):
            with self.subTest(model=model):
                h = _ui(model, fast_mode=True, thinking_mode="max", temperature=1.0)
                self.assertFalse(h._anthropic_supports_fast_mode())
                self.assertFalse(h._anthropic_fast_active())        # a ticked box is not sent
                self.assertEqual(UIMixin._get_model_param_summary(h), "mode=Max")
        # The window's other side is untouched.
        h = _ui(OPUS55)
        for mid in (OPUS55, "claude-opus-5", "claude-opus-5-20260724", "claude-fable-5-2"):
            self.assertTrue(h._anthropic_supports_fast_mode(mid), mid)


# ── 3. what is sent ──────────────────────────────────────────────────────

def _wire(model, mode, enabled, fast=False):
    host = _WireHost(fast=fast)
    host.model = model
    host.thinking_enabled = enabled
    host.thinking_mode = mode
    host.temperature = 0.7          # must never reach the wire
    return host


def _call(host):
    stop, *_rest, usage = host._stream_anthropic_call(list(HI), 3, False)
    assert stop == "end_turn"
    assert len(host.calls) == 1, host.calls    # no reactive 400 round trip
    betas, kwargs = host.calls[0]
    return betas, kwargs, usage


class WireTests(unittest.TestCase):
    """The REAL _stream_anthropic_call — the shapes the 2026-12-22 matrix
    answered HTTP 200 to on both ids."""

    def test_a_stale_off_goes_out_as_plain_adaptive(self):
        # The run that ended on call 1: Sonnet 5.6 was sent between_tools.
        for model in BOTH:
            with self.subTest(model=model):
                betas, kw, _usage = _call(_wire(model, "off", enabled=False))
                self.assertEqual(kw["model"], model)
                self.assertEqual(kw["thinking"], BOUND)
                self.assertNotIn(kw["thinking"]["type"], ("between_tools", "disabled"))
                self.assertNotIn("output_config", kw)     # the model's default effort: medium
                self.assertNotIn("temperature", kw)
                self.assertEqual(kw["extra_body"], {"fallbacks": ANTHROPIC_SERVER_FALLBACKS})
                self.assertEqual(kw["max_tokens"], 128000)
                self.assertEqual(kw["tools"], TRIPLE)
                self.assertIn(ANTHROPIC_THINKING_BINDING_BETA, betas)
                self.assertIn(ANTHROPIC_SERVER_FALLBACK_BETA, betas)

    def test_every_rung_is_sent_as_its_effort(self):
        for model in BOTH:
            _betas, kw, _usage = _call(_wire(model, "adaptive", enabled=True))
            self.assertNotIn("output_config", kw)
            for level in ("low", "medium", "high", "xhigh", "max"):
                with self.subTest(model=model, level=level):
                    _betas, kw, _usage = _call(_wire(model, level, enabled=True))
                    self.assertEqual(kw["output_config"], {"effort": level})
                    self.assertEqual(kw["thinking"], BOUND)
                    self.assertNotIn("temperature", kw)

    def test_a_ticked_fast_box_is_never_sent(self):
        # The gate, not the 400 rung: nothing is learned off, so a later run
        # on Opus 5.5 or Fable 5.2 in the same session still runs fast.
        for model in BOTH:
            with self.subTest(model=model):
                host = _wire(model, "high", enabled=True, fast=True)
                betas, kw, usage = _call(host)
                self.assertNotIn("speed", kw)
                self.assertNotIn(ANTHROPIC_FAST_MODE_BETA, betas)
                self.assertIsNone(usage["speed"])
                self.assertNotIn("speed", host._anthropic_unsupported)
        after = _wire(OPUS55, "high", enabled=True, fast=True)
        _betas, kw, usage = _call(after)
        self.assertEqual(kw["speed"], "fast")
        self.assertEqual(usage["speed"], "fast")

    def test_sonnet_5_5_is_the_unchanged_control(self):
        betas, kw, _usage = _call(_wire(SONNET55, "off", enabled=False))
        self.assertEqual(kw["thinking"], {"type": "between_tools"})
        self.assertNotIn(ANTHROPIC_THINKING_BINDING_BETA, betas)

    def test_the_debug_dump_shows_the_same_shape(self):
        for model in BOTH:
            with self.subTest(model=model):
                h = _AnthropicDumpHost(fast=True)
                h.model = model
                h.thinking_enabled, h.thinking_mode, h.thinking_effort = False, "off", "off"
                h.desktop_enabled = _Var(False)
                text = h._payload_for_display(list(HI)).replace("\r", "")
                self.assertIn('"type": "adaptive"', text)
                self.assertIn('"display": "summarized"', text)
                self.assertIn('"prefix_mismatch_behavior": "drop_block"', text)
                self.assertIn('"fallbacks": "default"', text)
                self.assertNotIn("between_tools", text)
                self.assertNotIn('"type": "disabled"', text)
                self.assertNotIn('"speed"', text)
                self.assertNotIn('"temperature"', text)


# ── 4. the Model upgrade ─────────────────────────────────────────────────

class UpgradeTests(unittest.TestCase):
    def test_model_setup_offers_the_ladder_without_off(self):
        p = probe()
        for model in BOTH:
            with self.subTest(model=model):
                self.assertEqual(p._upgrade_level_values("Anthropic", model), LADDER)
                self.assertEqual(p._upgrade_level_for("Anthropic", model, "low"), "Low")
                params = p._upgrade_params_for("Anthropic", model, "Low")
                self.assertEqual((params["thinking_enabled"], params["thinking_mode"]),
                                 (True, "low"))

    def test_an_upgrade_asking_fast_of_opus_5_6_runs_standard_and_says_so(self):
        h = upgrade_host()                                   # a run on Sonnet 5
        self.assertFalse(h._upgrade_fast_for(OPUS56, True))
        self.assertFalse(h._upgrade_fast_for(SONNET56, True))
        target = {"model": OPUS56, "level": "High", "fast": True}
        self.assertEqual(h._upgrade_box_state(target)[2],
                         f"Upgrade to {OPUS56} (High) for the rest of this run")
        self.assertTrue(h._upgrade_apply(target))
        self.assertIs(h._upgrade_fast, False)
        self.assertFalse(h._anthropic_fast_active())
        self.assertEqual(h._get_model_param_summary(),
                         "mode=High upgraded-from=claude-sonnet-5@call12")
        lines = drained(h.queue)
        self.assertEqual(len(lines), 1, lines)               # the ⬆ line, no pricing ⚠
        self.assertIn(f"claude-sonnet-5 → {OPUS56} (High), from call #13 on",
                      lines[0]["content"])

    def test_the_defaults_did_not_move(self):
        # None of these was asked for: the two new tiers are offered, not chosen.
        self.assertEqual(DEFAULT_MODEL, "claude-opus-5")
        self.assertEqual(FALLBACK_MODELS[0], "claude-opus-5")
        self.assertEqual(UPGRADE_DEFAULT_TARGETS["Anthropic"],
                         {"model": "claude-fable-5-2", "level": "Max"})
        # The remembering model did not move that day either (Sonnet 5.5). It
        # was moved to Sonnet 5.6 on 2026-12-27, and that one by the user's
        # own word — tests/test_memory_mixin.py's KeeperModelTests has why.
        self.assertEqual(MEMORY_KEEPER_MODELS, {"Anthropic": SONNET56})


# ── 5. the lists and the tool's own words ────────────────────────────────

class ListsTests(unittest.TestCase):
    def test_both_apps_name_both_ids(self):
        for lst, name in ((FALLBACK_MODELS, "MyAgent fallback"),
                          (SelfBot.FALLBACK_MODELS, "SelfBot fallback")):
            for model in BOTH:
                with self.subTest(list=name, model=model):
                    self.assertIn(model, lst)
                    self.assertLess(lst.index(model), lst.index(SIBLING[model]))
            self.assertEqual(lst[0], "claude-opus-5", name)     # the default slot
            self.assertEqual(len(lst), len(set(lst)), name)
        for s, name in ((ADAPTIVE_THINKING_MODELS, "MyAgent adaptive"),
                        (SelfBot.ADAPTIVE_THINKING_MODELS, "SelfBot adaptive")):
            for model in BOTH:
                self.assertIn(model, s, name)
        self.assertEqual(SelfBot.ALWAYS_ON_SONNET_MIN, ANTHROPIC_ALWAYS_ON_SONNET_MIN)
        self.assertEqual(SelfBot.ALWAYS_ON_OPUS_MIN, ANTHROPIC_ALWAYS_ON_OPUS_MIN)

    def test_manage_instructions_tells_an_agent_which_models_have_no_off(self):
        props = next(t for t in META_TOOLS
                     if t["name"] == "manage_instructions")["input_schema"]["properties"]
        self.assertIn("Opus 5.5+ and Sonnet 5.6+ have ALWAYS-ON thinking",
                      props["thinking_mode"]["description"])
        # Fast mode's list is unchanged, and still says "only".
        self.assertIn("Anthropic fast mode (Fable 5.2 / Opus 5.5 / Opus 5 only)",
                      props["fast_mode"]["description"])


# ── 6. SelfBot's twins ───────────────────────────────────────────────────

class SelfBotTests(unittest.TestCase):
    """SelfBot's in-file detectors and its real request builder on the two
    ids. Its picker is the live listing too, so Sonnet 5.6 with thinking Off
    failed there the same way; it has no fast mode of its own."""

    @staticmethod
    def _app(model, mode="off", enabled=False):
        app = SelfBot.App.__new__(SelfBot.App)
        app.model = model
        app.thinking_mode = mode
        app.thinking_enabled = enabled
        app.thinking_budget = 8192
        app.temperature = 0.7
        app._anthropic_unsupported = set()
        app._no_temperature = set()
        app._anthropic_output_caps = {}
        return app

    def test_detectors(self):
        for model in BOTH + (SONNET56 + "-20261221",):
            with self.subTest(model=model):
                a = self._app(model)
                self.assertTrue(a._is_always_on_thinking())
                self.assertTrue(a._is_adaptive_model())
                self.assertTrue(a._rejects_temperature())
                self.assertTrue(a._thinking_on_by_default())
                self.assertFalse(a._sends_temperature())
                self.assertEqual(a._anthropic_mode_values(), LADDER)
                self.assertEqual(a._model_supports_thinking(), "adaptive")
                self.assertEqual(a._get_model_param_summary(), "mode=Adaptive")

    def test_a_stale_off_is_built_as_plain_adaptive(self):
        for model in BOTH:
            with self.subTest(model=model):
                kw = self._app(model)._apply_thinking_params({})
                self.assertEqual(kw["thinking"], BOUND)
                self.assertNotIn("output_config", kw)
                self.assertNotIn("temperature", kw)
                self.assertEqual(kw["fallbacks"], "default")
                self.assertEqual(kw["max_tokens"], 128000)
                kw = self._app(model, "xhigh", enabled=True)._apply_thinking_params({})
                self.assertEqual(kw["output_config"], {"effort": "xhigh"})

    def test_the_fable_surface(self):
        for model in BOTH:
            f = self._app(model)._fable_features()
            self.assertEqual(f["betas"], [ANTHROPIC_THINKING_BINDING_BETA,
                                          ANTHROPIC_SERVER_FALLBACK_BETA], model)
            self.assertEqual(f["block_binding"], BINDING, model)
            self.assertEqual(f["fallbacks"], "default", model)

    def test_sonnet_5_5_still_sends_between_tools(self):
        a = self._app(SONNET55)
        self.assertFalse(a._is_always_on_thinking())
        self.assertEqual(a._anthropic_mode_values(), ["Off"] + LADDER)
        self.assertEqual(a._apply_thinking_params({})["thinking"], {"type": "between_tools"})

    def test_pricing_through_selfbots_lookup(self):
        p = SelfBot.App._get_pricing(OPUS56)
        self.assertAlmostEqual(p["input"], 4e-06, places=12)
        self.assertAlmostEqual(p["output"], 20e-06, places=12)
        self.assertAlmostEqual(p["cache_read"], 0.20e-06, places=12)
        p = SelfBot.App._get_pricing(SONNET56, prompt_tokens=900_000)
        self.assertAlmostEqual(p["input"], 2e-06, places=12)
        self.assertAlmostEqual(p["cache_read"], 0.10e-06, places=12)
        self.assertNotIn("long_context", p)


if __name__ == "__main__":
    unittest.main()
