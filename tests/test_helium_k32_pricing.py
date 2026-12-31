"""Gemini Helium priced under both its ids, and `kimi-k3.2-flash` priced ahead
of its release (2026-12-27).

"Check all recently added models": every card of the five paid providers was
compared with the price tables by script that day — 527 published rates and
79 checks of which row or card applies, across 92 model ids, all equal to
what MyAgent prices a call at once the rows below were in. What it had found:

- HELIUM (`gemini-helium`, GA 2026-12-18). The picker had offered the model
  for nine days, under two ids, and the table held a row for neither:
  unpriced — no cost shown, the run not logged — which is the no-catch-all
  design doing its job, and how it was found. Google's docs name only
  `gemini-helium`; `gemini-4-helium` is in the listing alone and is an alias
  (model_version gemini-helium on every call, and it read the cache
  gemini-helium had written). Neither id is a prefix of the other, so each
  has a row: Hydrogen's card, $1.50 / $7.50, cached $0.075.
- HELIUM'S THINKING CONTROL. `gemini-helium` is the first Gemini 4 tier
  outside the "gemini-4" prefix, so it had no Thinking control and every call
  went out with no thinking config — the model at its default, HIGH: 2,030
  thinking tokens on a one-word lookup against 0 to 186 at minimal. Its alias
  was covered all along; the two ids of one model now behave alike.
- K3.2 FLASH. On Moonshot's card ($0.30 / $1.20, cached $0.006) and "not
  available on the Kimi API Platform yet". `kimi-k3` is a model AND a prefix
  of the id, so the day the listing serves it, it would have priced by that
  row — 10x over on input — with no warning, a row having matched. Price rows
  only: nothing else about the model is known or wired. (It is served since
  late December; its settings were wired on 2026-12-31 — the K3 row it took
  by prefix lacked two of its five reasoning levels:
  tests/test_kimi_k32_flash.py.)

What did NOT move is pinned too: no "gemini-4" catch-all, the fallback list,
the defaults, the Model upgrade's target — and that no Gemini row prices a
cache WRITE, which Google starts billing on Gemini 4 on 2027-01-12.
"""
import unittest
from datetime import date
from types import SimpleNamespace

from myagent.constants import (GEMINI_DEFAULT_MODEL, GEMINI_DEPRECATED_MODEL_IDS,
                               GEMINI_DEPRECATED_MODEL_PREFIXES, GEMINI_FALLBACK_MODELS,
                               GEMINI_LONG_CONTEXT_PRICING, GEMINI_PRICING,
                               GEMINI_QUIET_STYLE_PREFIXES, GEMINI_THINKING_PREFIXES,
                               GEMINI_XHIGH_PREFIXES, GENERIC_PRICING_PREFIXES,
                               KIMI_CACHE_HIT_PRICING, KIMI_CACHE_WRITE_PRICING,
                               KIMI_DEFAULT_MODEL, KIMI_FALLBACK_MODELS, KIMI_PRICING,
                               META_TOOLS, UPGRADE_DEFAULT_TARGETS)
from myagent.gemini_mixin import GeminiMixin
from myagent.streaming_mixin import StreamingMixin
from myagent.ui_mixin import UIMixin
from tests._util import stub
from tests.test_gemini_picker import GEN, _Client, _host
from tests.test_gemini_quiet import _Host as _WireHost
from tests.test_kimi_detect import _CostStub

HELIUM, ALIAS = "gemini-helium", "gemini-4-helium"
BOTH = (HELIUM, ALIAS)
CARD = (1.50, 7.50, 0.075)            # input / output / cached, USD per MTok
GEMINI_4 = ("gemini-4-carbon", "gemini-4-neon", "gemini-4-hydrogen") + BOTH
K32 = "kimi-k3.2-flash"


# ── 1. Helium's price ────────────────────────────────────────────────────

class HeliumPrice(unittest.TestCase):

    def test_each_id_prices_by_a_row_of_its_own_at_hydrogens_card(self):
        self.assertEqual(GEMINI_PRICING["gemini-4-hydrogen"], CARD)     # the card it succeeds
        for mid in BOTH:
            with self.subTest(model=mid):
                self.assertEqual(GEMINI_PRICING[mid], CARD)
                prefix, row = StreamingMixin._pricing_match("Google", mid)
                self.assertEqual(prefix, mid)                # its own row
                self.assertEqual(row, CARD)
                self.assertIsNone(StreamingMixin._unpriced_model_warning("Google", mid))
                self.assertIsNone(StreamingMixin._generic_pricing_warning("Google", mid))
                self.assertNotIn(prefix, GENERIC_PRICING_PREFIXES["Google"])

    def test_the_per_token_rates_the_cost_line_multiplies_by(self):
        for mid in BOTH:
            with self.subTest(model=mid):
                p = StreamingMixin._get_pricing("Google", mid)
                self.assertEqual(set(p), {"input", "output", "cache_read"})
                for key, per_mtok in (("input", 1.50), ("output", 7.50), ("cache_read", 0.075)):
                    self.assertAlmostEqual(p[key], per_mtok / 1_000_000, places=12, msg=key)
                # the Gemini 4 cache discount: 95%, where the 3.x tiers give 90%
                self.assertAlmostEqual(p["cache_read"], 0.05 * p["input"], places=12)

    def test_neither_id_covers_the_other(self):
        # "gemini-helium" is not a prefix of "gemini-4-helium", nor the other
        # way round: take either row away and that id is unpriced again.
        for mid in BOTH:
            with self.subTest(model=mid):
                without = {k: v for k, v in GEMINI_PRICING.items() if k != mid}
                self.assertEqual(StreamingMixin._pricing_match("Google", mid, table=without),
                                 (None, None))

    def test_one_rate_at_every_prompt_length_and_on_every_date(self):
        for mid in BOTH:
            with self.subTest(model=mid):
                self.assertFalse(any(mid.startswith(p) for p in GEMINI_LONG_CONTEXT_PRICING))
                base = StreamingMixin._get_pricing("Google", mid)
                long_ = StreamingMixin._get_pricing("Google", mid, prompt_tokens=900_000)
                self.assertEqual(long_, base)
                self.assertNotIn("long_context", long_)
                for day in (date(2026, 12, 18), date(2026, 12, 31), date(2027, 1, 1),
                            date(2027, 1, 12)):
                    self.assertEqual(StreamingMixin._get_pricing("Google", mid, today=day), base)

    def test_a_dated_variant_rides_with_the_row(self):
        self.assertEqual(StreamingMixin._pricing_match("Google", "gemini-helium-001")[0], HELIUM)

    def test_there_is_still_no_family_catch_all(self):
        # The design that found Helium: an id with no row is unpriced and
        # says so — it is never priced at a neighbour's rate.
        self.assertNotIn("gemini-4", GEMINI_PRICING)
        self.assertNotIn("gemini", GEMINI_PRICING)
        self.assertNotIn("gemini-", GEMINI_PRICING)
        for mid in ("gemini-4-xenon", "gemini-lithium", "gemini-4-argon"):
            with self.subTest(model=mid):
                self.assertIsNone(StreamingMixin._get_pricing("Google", mid))
                self.assertIsNotNone(StreamingMixin._unpriced_model_warning("Google", mid))

    def test_a_real_calls_usage_priced_by_the_row(self):
        # The usage Google reported for a Helium call on 2026-12-27: an 8,336
        # token prompt of which 6,279 were a cache hit (the rest is the
        # trailing window Gemini 4 always recomputes), 2 tokens of answer and
        # 131 of thinking — its own bucket, billed at the output rate.
        usage = GeminiMixin._gemini_usage_dict(SimpleNamespace(
            prompt_token_count=8336, candidates_token_count=2,
            thoughts_token_count=131, cached_content_token_count=6279))
        self.assertEqual(usage, {"input_tokens": 2057, "output_tokens": 133,
                                 "cache_read_input_tokens": 6279})
        for mid in BOTH:
            with self.subTest(model=mid):
                p = StreamingMixin._get_pricing("Google", mid)
                cost = (usage["input_tokens"] * p["input"]
                        + usage["output_tokens"] * p["output"]
                        + usage["cache_read_input_tokens"] * p["cache_read"])
                self.assertAlmostEqual(cost, (2057 * 1.50 + 133 * 7.50 + 6279 * 0.075) / 1e6,
                                       places=12)
                self.assertAlmostEqual(cost, 0.004554, places=6)
                # ...where the whole prompt at the input rate would say 3x that
                self.assertGreater(8336 * p["input"] + 133 * p["output"], 2.9 * cost)

    def test_no_gemini_row_prices_a_cache_write(self):
        # Google bills cache WRITES on every Gemini 4 model at 1.25x input
        # from 2027-01-12. Nothing here prices one — the rows are 3-tuples and
        # the usage normalizer has no written bucket — because the docs name
        # no usage field for the written tokens yet. When they do, this test
        # is where the change starts.
        for mid in GEMINI_4:
            with self.subTest(model=mid):
                self.assertEqual(len(GEMINI_PRICING[mid]), 3)
                self.assertNotIn("cache_write", StreamingMixin._get_pricing(
                    "Google", mid, today=date(2027, 1, 12)))
        usage = GeminiMixin._gemini_usage_dict(SimpleNamespace(
            prompt_token_count=5000, candidates_token_count=1,
            thoughts_token_count=0, cached_content_token_count=0))
        self.assertNotIn("cache_creation_input_tokens", usage)


# ── 2. Helium's thinking control ─────────────────────────────────────────

class HeliumThinking(unittest.TestCase):

    def test_both_ids_are_thinking_models_on_the_level_style(self):
        self.assertIn(HELIUM, GEMINI_THINKING_PREFIXES)
        # the documented id is under no other prefix — which is why it was missed
        self.assertFalse(any(HELIUM.startswith(p) for p in GEMINI_THINKING_PREFIXES if p != HELIUM))
        self.assertTrue(ALIAS.startswith("gemini-4"))
        for mid in BOTH:
            with self.subTest(model=mid):
                self.assertTrue(stub(UIMixin, model=mid)._is_gemini_thinking_model())
                self.assertTrue(stub(UIMixin, model=mid)._gemini_uses_thinking_level())

    def test_the_levels_the_wire_carries(self):
        # Helium takes minimal / low / medium / high / xhigh. MyAgent's ladder
        # for it is low / medium / high / xhigh — the top rung since the
        # afternoon of 2026-12-27, at the user's word, and on Helium alone
        # (tests/test_gemini_quiet.py drives it through the real call). A
        # stale Max is still sent as high: nothing is raised to xhigh for
        # the user.
        self.assertEqual(GEMINI_XHIGH_PREFIXES, BOTH)
        for mid in BOTH:
            for effort, level in (("low", "low"), ("medium", "medium"), ("high", "high"),
                                  ("xhigh", "xhigh"), ("max", "high"), ("minimal", "low")):
                with self.subTest(model=mid, effort=effort):
                    cfg = stub(GeminiMixin, model=mid, thinking_effort=effort,
                               _gemini_uses_thinking_level=lambda: True)._gemini_thinking_config()
                    self.assertTrue(str(cfg.thinking_level).lower().endswith(level))
                    self.assertTrue(cfg.include_thoughts)

    def test_the_tool_that_writes_instructions_is_told_about_xhigh_on_helium(self):
        # manage_instructions stores the thinking_effort it is given; its
        # schema is what tells a model which efforts a provider has.
        props = next(t for t in META_TOOLS if t["name"] == "manage_instructions")[
            "input_schema"]["properties"]
        self.assertIn("xhigh", props["thinking_effort"]["enum"])
        self.assertIn("Gemini Helium", props["thinking_effort"]["description"])

    def test_thinking_off_starts_at_minimal_with_no_seed(self):
        # minimal is accepted on Helium (a 400 on Carbon / Neon / Hydrogen,
        # which are seeded one rung down), and an unlisted id starts there.
        for mid in BOTH:
            with self.subTest(model=mid):
                self.assertFalse(any(mid.startswith(p) for p in GEMINI_QUIET_STYLE_PREFIXES))
                self.assertEqual(stub(GeminiMixin, model=mid)._gemini_quiet_style(), "minimal")
        self.assertEqual(stub(GeminiMixin, model="gemini-4-hydrogen")._gemini_quiet_style(),
                         "budget0")

    def test_a_real_call_carries_the_setting_for_both_ids(self):
        # The REAL _stream_gemini_call over a capturing client. Before the
        # prefix, gemini-helium's request carried no thinking config at all.
        for mid in BOTH:
            with self.subTest(model=mid, thinking="off"):
                host = _WireHost(model=mid, enabled=False)
                host._stream_gemini_call([{"role": "user", "content": "hi"}], 5, False)
                self.assertEqual(host.gemini_client.models.sent, ["minimal"])
                # ...and the notice says what minimal is on Helium: near-off,
                # not off (tests/test_gemini_quiet.py has the wording whole)
                self.assertEqual(host.infos(), [
                    f"Thinking is off: {mid} is sent thinking_level=minimal (near-off on "
                    "this tier — some thinking tokens may remain).\n"])
            with self.subTest(model=mid, thinking="medium"):
                host = _WireHost(model=mid, enabled=True, effort="medium")
                host._stream_gemini_call([{"role": "user", "content": "hi"}], 5, False)
                self.assertEqual(host.gemini_client.models.sent, ["level:medium"])

    def test_what_the_missing_prefix_sent(self):
        # The fault itself, on a model the prefixes do not take: no config,
        # so the model thinks at its default and no control is offered.
        host = _WireHost(model="gemini-lithium", enabled=True, effort="low")
        self.assertEqual(host._gemini_thinking_kwargs(), (None, None))
        host._stream_gemini_call([{"role": "user", "content": "hi"}], 5, False)
        self.assertEqual(host.gemini_client.models.sent, ["none"])

    def test_the_picker_offers_both_ids(self):
        listing = [(HELIUM, GEN + ["batchGenerateContent"]),
                   (ALIAS, GEN + ["batchGenerateContent"]),
                   ("gemini-4-hydrogen", GEN), ("gemini-3.8-flash", GEN)]
        host = _host(_Client(listing=listing))
        self.assertEqual(host._fetch_gemini_models(),
                         ["gemini-3.8-flash", ALIAS, "gemini-4-hydrogen", HELIUM])
        for mid in BOTH:
            self.assertNotIn(mid, GEMINI_DEPRECATED_MODEL_IDS)
            self.assertFalse(mid.startswith(GEMINI_DEPRECATED_MODEL_PREFIXES))

    def test_what_did_not_move(self):
        # Helium is priced and has its control; nothing was re-pointed at it.
        self.assertEqual(GEMINI_DEFAULT_MODEL, "gemini-3.8-flash")
        self.assertEqual(GEMINI_FALLBACK_MODELS,
                         ["gemini-3.8-flash", "gemini-4-carbon", "gemini-4-neon",
                          "gemini-4-hydrogen", "gemini-3.1-pro-preview", "gemini-3.6-flash",
                          "gemini-3.5-flash-lite"])
        self.assertEqual(UPGRADE_DEFAULT_TARGETS["Google"],
                         {"model": "gemini-4-carbon", "level": "High"})
        self.assertIn("gemini-4-hydrogen", GEMINI_PRICING)      # not deprecated: still priced


# ── 3. kimi-k3.2-flash, ahead of its release ─────────────────────────────

class K32FlashPrice(unittest.TestCase):

    def test_a_row_of_its_own_in_all_three_tables(self):
        self.assertEqual(KIMI_PRICING[K32], (0.30, 1.20))
        self.assertEqual(KIMI_CACHE_HIT_PRICING[K32], 0.006)
        self.assertEqual(KIMI_CACHE_WRITE_PRICING[K32], 0.30)
        for table in (None, KIMI_CACHE_HIT_PRICING, KIMI_CACHE_WRITE_PRICING):
            prefix, _row = StreamingMixin._pricing_match("Moonshot", K32, table=table)
            self.assertEqual(prefix, K32)
        self.assertIsNone(StreamingMixin._unpriced_model_warning("Moonshot", K32))
        self.assertEqual(StreamingMixin._get_pricing("Moonshot", K32),
                         {"input": 0.30 / 1_000_000, "output": 1.20 / 1_000_000})
        # its write rate is its miss rate, like every K3 row; its hit rate is
        # 0.02x input where the others read at 0.1x
        self.assertEqual(KIMI_CACHE_WRITE_PRICING[K32], KIMI_PRICING[K32][0])
        self.assertAlmostEqual(KIMI_CACHE_HIT_PRICING[K32] / KIMI_PRICING[K32][0], 0.02, places=9)

    def test_what_the_family_prefix_would_have_charged(self):
        # "kimi-k3" is a model and a prefix of the id: without these rows the
        # lookup lands on it, silently.
        for table, k3_rate, own_rate, times in (
                (KIMI_PRICING, (3.00, 15.00), (0.30, 1.20), None),
                (KIMI_CACHE_HIT_PRICING, 0.30, 0.006, 50),
                (KIMI_CACHE_WRITE_PRICING, 3.00, 0.30, 10)):
            without = {k: v for k, v in table.items() if k != K32}
            prefix, row = StreamingMixin._pricing_match("Moonshot", K32, table=without)
            self.assertEqual(prefix, "kimi-k3")
            self.assertEqual(row, k3_rate)
            if times:
                self.assertAlmostEqual(k3_rate / own_rate, times, places=9)
        self.assertAlmostEqual(KIMI_PRICING["kimi-k3"][0] / KIMI_PRICING[K32][0], 10, places=9)
        self.assertAlmostEqual(KIMI_PRICING["kimi-k3"][1] / KIMI_PRICING[K32][1], 12.5, places=9)

    def test_the_exact_cost_the_mixin_would_compute(self):
        # 1,000 prompt tokens = 300 uncached + 600 cache hits + 100 written,
        # 50 out: 300*0.30 + 600*0.006 + 100*0.30 + 50*1.20 per MTok
        obj = stub(_CostStub, provider="Moonshot", model=K32)
        usage = SimpleNamespace(
            prompt_tokens=1000, completion_tokens=50,
            prompt_tokens_details=SimpleNamespace(cached_tokens=600, cache_write_tokens=100))
        d = obj._kimi_usage_dict(usage)
        self.assertEqual((d["input_tokens"], d["cache_read_input_tokens"],
                          d["cache_creation_input_tokens"], d["output_tokens"]),
                         (300, 600, 100, 50))
        self.assertAlmostEqual(d["cost_usd"], (90 + 3.6 + 30 + 60) / 1e6, delta=1e-12)
        # the same call on the kimi-k3 row it would otherwise have matched
        k3 = stub(_CostStub, provider="Moonshot", model="kimi-k3")._kimi_usage_dict(usage)
        self.assertAlmostEqual(k3["cost_usd"], (900 + 180 + 300 + 750) / 1e6, delta=1e-12)
        self.assertGreater(k3["cost_usd"], 11 * d["cost_usd"])

    def test_the_served_k3_rows_are_untouched(self):
        self.assertEqual(KIMI_PRICING["kimi-k3"], (3.00, 15.00))
        self.assertEqual(KIMI_PRICING["kimi-k3.1-pro"], (2.00, 10.00))
        self.assertEqual(KIMI_PRICING["kimi-k3.1-pro-highspeed"], (4.00, 20.00))
        for mid in ("kimi-k3", "kimi-k3.1-pro", "kimi-k3.1-pro-highspeed"):
            with self.subTest(model=mid):
                for table in (None, KIMI_CACHE_HIT_PRICING, KIMI_CACHE_WRITE_PRICING):
                    self.assertEqual(
                        StreamingMixin._pricing_match("Moonshot", mid, table=table)[0], mid)
        # a later K3 tier with no row still lands on the family row — only
        # this one id was fenced off
        self.assertEqual(StreamingMixin._pricing_match("Moonshot", "kimi-k3.3-pro")[0], "kimi-k3")

    def test_price_rows_only(self):
        # On 2026-12-27 the model was not served, so it was not offered: price
        # rows and nothing else. It has been served since (seen 2026-12-31),
        # and that day it joined the offline list and was given its own
        # reasoning ladder — tests/test_kimi_k32_flash.py. The default is as it
        # was, and the K2 line is still unpriced.
        self.assertIn(K32, KIMI_FALLBACK_MODELS)
        self.assertEqual(KIMI_DEFAULT_MODEL, "kimi-k3.1-pro")
        self.assertIsNone(StreamingMixin._get_pricing("Moonshot", "kimi-k2.6"))


if __name__ == "__main__":
    unittest.main()
