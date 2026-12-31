"""Characterization test: StreamingMixin._get_pricing (static).

Locks the longest-prefix match, the per-million -> per-token conversion, the
Anthropic 4-key vs OpenAI/Gemini 2-key dict shape, and None on miss. Values are
ACTUAL current outputs captured from the live code (including the float-repr
artifact in claude-haiku-4-5's cache_read)."""
import unittest
from datetime import date

from myagent.streaming_mixin import StreamingMixin

# Google's 3.6/3.7/3.8 Flash launch promo ("through December 31, 2026") and
# the sticker it reverts to ("starting January 1, 2027") — the DatedPrice pair.
GEMINI_FLASH_PROMO = {"input": 0.75 / 1_000_000, "output": 3.75 / 1_000_000,
                      "cache_read": 0.075 / 1_000_000}
GEMINI_FLASH_STICKER = {"input": 1.50 / 1_000_000, "output": 7.50 / 1_000_000,
                        "cache_read": 0.15 / 1_000_000}
# Gemini 4 Carbon's card — $4 / $20, cached $0.20, the rate the deprecated
# Argon ended on (its own row, a DatedPrice with a launch rate through
# 2026-11-30, left the table on 2026-12-04).
GEMINI_CARBON = {"input": 4.00 / 1_000_000, "output": 20.00 / 1_000_000,
                 "cache_read": 0.20 / 1_000_000}


class TestGetPricing(unittest.TestCase):
    CASES = {
        ("Anthropic", "claude-opus-4-8"): {
            "input": 5e-06, "output": 2.5e-05,
            "cache_write": 6.25e-06, "cache_read": 5e-07},
        ("Anthropic", "claude-sonnet-4-6"): {
            "input": 3e-06, "output": 1.5e-05,
            "cache_write": 3.75e-06, "cache_read": 3e-07},
        ("Anthropic", "claude-haiku-4-5"): {
            "input": 1e-06, "output": 5e-06,
            "cache_write": 1.25e-06, "cache_read": 1.0000000000000001e-07},
        ("Anthropic", "claude-fable-5"): {
            "input": 1e-05, "output": 5e-05,
            "cache_write": 1.25e-05, "cache_read": 1e-06},
        # Fable 5.2 / Mythos 5.2 (live 2026-11-09, rows added 2026-11-10):
        # the cheaper successor — $8 / $40, writes 1.25x ($10), cache reads
        # 0.025x ($0.20) — each its own row, or the "claude-fable-5" prefix
        # would bill 25% over on every token and 5x on cache reads.
        ("Anthropic", "claude-fable-5-2"): {
            "input": 8e-06, "output": 4e-05,
            "cache_write": 1e-05, "cache_read": 2.0000000000000002e-07},
        ("Anthropic", "claude-mythos-5-2"): {
            "input": 8e-06, "output": 4e-05,
            "cache_write": 1e-05, "cache_read": 2.0000000000000002e-07},
        # Fable 5.1: same per-token rates as Fable 5 but cache reads at
        # $0.25/MTok (0.025x input) — it MUST out-rank the "claude-fable-5"
        # prefix, or its cache reads would bill 4x too high.
        ("Anthropic", "claude-fable-5-1"): {
            "input": 1e-05, "output": 5e-05,
            "cache_write": 1.25e-05, "cache_read": 2.5e-07},
        # Mythos 5.1's cache-read rate was open at launch and fell through to
        # the mythos-5 row ($1.00) until the pricing page confirmed 0.025x
        # for it too (read 2026-09-23): its own row now.
        ("Anthropic", "claude-mythos-5-1"): {
            "input": 1e-05, "output": 5e-05,
            "cache_write": 1.25e-05, "cache_read": 2.5e-07},
        # Launched as intro pricing through 2026-08-31 ($2/$10); the pricing
        # page made it the permanent standard rate (checked 2026-08-25) —
        # there is no September flip to $3/$15.
        ("Anthropic", "claude-sonnet-5"): {
            "input": 2e-06, "output": 1e-05,
            "cache_write": 2.5e-06, "cache_read": 2.0000000000000002e-07},
        # Opus 5 — drop-in successor to Opus 4.8 at the same rates
        ("Anthropic", "claude-opus-5"): {
            "input": 5e-06, "output": 2.5e-05,
            "cache_write": 6.25e-06, "cache_read": 5e-07},
        # Opus 5.5 (live 2026-09-21, row added 2026-09-23): cheaper than Opus
        # 5 and cache reads at 0.05x input — its own row, or the opus-5
        # prefix would bill it 25% over (2.5x on cache reads)
        ("Anthropic", "claude-opus-5-5"): {
            "input": 4.00 / 1_000_000, "output": 20.00 / 1_000_000,
            "cache_write": 5.00 / 1_000_000, "cache_read": 0.20 / 1_000_000},
        # Opus 5.6 (live 2026-12-21, row added 2026-12-22): Opus 5.5's card
        # to the cent, and its own row for the same reason — the id is not
        # under the claude-opus-5-5 prefix, so it priced by claude-opus-5's
        # ($5 / $25, cache reads $0.50) with nothing to say so. A dated
        # snapshot rides with it; a later minor does NOT inherit the card.
        ("Anthropic", "claude-opus-5-6"): {
            "input": 4.00 / 1_000_000, "output": 20.00 / 1_000_000,
            "cache_write": 5.00 / 1_000_000, "cache_read": 0.20 / 1_000_000},
        ("Anthropic", "claude-opus-5-6-20261221"): {
            "input": 4.00 / 1_000_000, "output": 20.00 / 1_000_000,
            "cache_write": 5.00 / 1_000_000, "cache_read": 0.20 / 1_000_000},
        # Haiku 5.5 (live 2026-10-07, row added 2026-10-08): the <= 100K-token
        # rate card — the prompt-length tier above it is not modelled — with
        # cache reads 0.1x and writes 1.25x; a later Haiku 5.x id is unpriced,
        # not caught by a family prefix (the Anthropic policy).
        ("Anthropic", "claude-haiku-5-5"): {
            "input": 0.10 / 1_000_000, "output": 0.50 / 1_000_000,
            "cache_write": 0.125 / 1_000_000, "cache_read": 0.01 / 1_000_000},
        ("Anthropic", "claude-haiku-5-6"): None,
        # Sonnet 5.5 (live 2026-09-28, row added 2026-10-14): Sonnet 5's rates
        # but cache reads at 0.05x input ($0.10/MTok) — its own row, or the
        # claude-sonnet-5 prefix would bill every cache read 2x over.
        ("Anthropic", "claude-sonnet-5-5"): {
            "input": 2.00 / 1_000_000, "output": 10.00 / 1_000_000,
            "cache_write": 2.50 / 1_000_000, "cache_read": 0.10 / 1_000_000},
        # Sonnet 5.6 (live 2026-12-21, row added 2026-12-22): Sonnet 5.5's
        # card to the cent — it priced by the claude-sonnet-5 row until then,
        # 2x over on every cache read.
        ("Anthropic", "claude-sonnet-5-6"): {
            "input": 2.00 / 1_000_000, "output": 10.00 / 1_000_000,
            "cache_write": 2.50 / 1_000_000, "cache_read": 0.10 / 1_000_000},
        # Retired generations were dropped from the table (2026-07 audit);
        # Sonnet 4.5 the day its retirement was announced (deprecated
        # 2026-09-30, retires 2026-11-30 — the policy, applied 2026-10-14)
        ("Anthropic", "claude-3-haiku-20240307"): None,
        ("Anthropic", "claude-opus-4-1"): None,
        ("Anthropic", "claude-sonnet-4-5"): None,
        ("Anthropic", "claude-sonnet-4-5-20250929"): None,
        # ...and Opus 4.5 on 2026-12-04 (deprecated 2026-11-23, retires
        # 2027-01-22 → claude-opus-5-5): no "claude-opus-4" family row
        # exists, so it is unpriced, not priced by a neighbour
        ("Anthropic", "claude-opus-4-5"): None,
        ("Anthropic", "claude-opus-4-5-20251101"): None,
        ("Anthropic", "claude-opus-4-6"): {
            "input": 5e-06, "output": 2.5e-05,
            "cache_write": 6.25e-06, "cache_read": 5e-07},
        ("Anthropic", "totally-unknown-xyz"): None,
        # OpenAI/Gemini gained a cache_read key on 2026-07-31 (their caching is
        # automatic, so the discount was always billed — it just wasn't
        # reported). Rates re-verified against the live Standard-tier tables
        # the same day; several base rates were Batch-tier numbers.
        # GPT-5.6 tiers (2026-07-09). sol re-trued 2026-08-25: it had been
        # entered at gpt-5.5's $5/$30 but bills $4/$20 (cached $0.40). There
        # is no bare "gpt-5.6" family row any more — an unknown 5.6 id is
        # unpriced rather than mispriced.
        # OpenAI BILLS cache writes from GPT-5.6 on (1.25x input, like
        # Anthropic) — the 5.6 tiers and gpt-6-astra carry a 4th element and
        # are the only OpenAI results with a cache_write key. Pricing page
        # re-read 2026-09-06 (the 5.6 rows had been 3-tuples, under-pricing
        # every 5.6 cache write by 25%).
        # sol again, 2026-12-04: the $4/$20 was PROMOTIONAL ("at least
        # through November 21, 2026", the changelog of 2026-08-21) and has
        # ended — the pricing page and the model page read $5 / $30, cached
        # $0.50, write $6.25.
        ("OpenAI", "gpt-5.6-sol"): {"input": 5.00 / 1_000_000,
                                    "output": 30.00 / 1_000_000,
                                    "cache_read": 0.50 / 1_000_000,
                                    "cache_write": 6.25 / 1_000_000},
        ("OpenAI", "gpt-5.6-unknown-tier"): None,
        # GPT-6.2 Astra / Sol (released 2026-11-17, rows added 2026-12-04 —
        # the pricing audit found both in the picker, unpriced): astra is
        # CHEAPER than gpt-6-astra, sol is gpt-6.1-sol's card. Neither is a
        # prefix of the other family's rows.
        ("OpenAI", "gpt-6.2-astra"): {"input": 8.00 / 1_000_000, "output": 40.00 / 1_000_000,
                                      "cache_read": 0.40 / 1_000_000,
                                      "cache_write": 10.00 / 1_000_000},
        ("OpenAI", "gpt-6.2-sol"): {"input": 2.00 / 1_000_000, "output": 10.00 / 1_000_000,
                                    "cache_read": 0.10 / 1_000_000,
                                    "cache_write": 2.50 / 1_000_000},
        # The Healthcare configurations (2026-11-24): the 6.2 pair bills its
        # base model's card and prices by the base prefix; the two OLDER ones
        # list no cache-write price, so each has a 3-tuple row of its own —
        # without it the base row's write rate would apply.
        ("OpenAI", "gpt-6.2-astra-healthcare"): {"input": 8.00 / 1_000_000,
                                                 "output": 40.00 / 1_000_000,
                                                 "cache_read": 0.40 / 1_000_000,
                                                 "cache_write": 10.00 / 1_000_000},
        ("OpenAI", "gpt-6.2-sol-healthcare"): {"input": 2.00 / 1_000_000,
                                               "output": 10.00 / 1_000_000,
                                               "cache_read": 0.10 / 1_000_000,
                                               "cache_write": 2.50 / 1_000_000},
        ("OpenAI", "gpt-6-astra-healthcare"): {"input": 10.00 / 1_000_000,
                                               "output": 50.00 / 1_000_000,
                                               "cache_read": 1.00 / 1_000_000},
        ("OpenAI", "gpt-6.1-sol-healthcare"): {"input": 2.00 / 1_000_000,
                                               "output": 10.00 / 1_000_000,
                                               "cache_read": 0.10 / 1_000_000},
        # ...and an unknown 6.2 tier is unpriced (no family row)
        ("OpenAI", "gpt-6.2-terra"): None,
        # GPT-6.3 Astra (released 2026-12-11, row added 2026-12-21 — ten days
        # in the picker, unpriced): gpt-6.2-astra's card to the cent.
        ("OpenAI", "gpt-6.3-astra"): {"input": 8.00 / 1_000_000, "output": 40.00 / 1_000_000,
                                      "cache_read": 0.40 / 1_000_000,
                                      "cache_write": 10.00 / 1_000_000},
        # The three Healthcare configurations released with it bill their
        # base model's card, write price INCLUDED (unlike the two older
        # ones), so each prices by its base prefix with no row of its own.
        ("OpenAI", "gpt-6.3-astra-healthcare"): {"input": 8.00 / 1_000_000,
                                                 "output": 40.00 / 1_000_000,
                                                 "cache_read": 0.40 / 1_000_000,
                                                 "cache_write": 10.00 / 1_000_000},
        ("OpenAI", "gpt-6.1-terra-healthcare"): {"input": 1.00 / 1_000_000,
                                                 "output": 5.00 / 1_000_000,
                                                 "cache_read": 0.05 / 1_000_000,
                                                 "cache_write": 1.25 / 1_000_000},
        ("OpenAI", "gpt-6-luna-healthcare"): {"input": 0.10 / 1_000_000,
                                              "output": 0.50 / 1_000_000,
                                              "cache_read": 0.01 / 1_000_000,
                                              "cache_write": 0.125 / 1_000_000},
        # ...and an unknown 6.3 tier is unpriced (no family row)
        ("OpenAI", "gpt-6.3-terra"): None,
        ("OpenAI", "gpt-6-astra"): {"input": 10.00 / 1_000_000,
                                    "output": 50.00 / 1_000_000,
                                    "cache_read": 1.00 / 1_000_000,
                                    "cache_write": 12.50 / 1_000_000},
        # ...and no bare "gpt-6" family row, same policy as 5.6
        ("OpenAI", "gpt-6-unknown-tier"): None,
        # Arithmetic form (like the Kimi cases below) wherever the naive
        # literal would miss the live float-division repr — see the docstring.
        ("OpenAI", "gpt-5.6-terra"): {"input": 2.00 / 1_000_000,
                                      "output": 12.00 / 1_000_000,
                                      "cache_read": 0.20 / 1_000_000,
                                      "cache_write": 2.50 / 1_000_000},
        ("OpenAI", "gpt-5.6-luna"): {"input": 0.20 / 1_000_000,
                                     "output": 1.20 / 1_000_000,
                                     "cache_read": 0.02 / 1_000_000,
                                     "cache_write": 0.25 / 1_000_000},
        ("OpenAI", "gpt-5.2"): {"input": 1.75e-06, "output": 1.4e-05,
                                "cache_read": 1.75e-07},
        # gpt-5.1: deprecated 2026-10-01 (shutdown 2027-04-01) — unpriced
        # under the retirement policy since the 2026-11-02 audit, with the
        # rest of its family, gpt-5.4-nano, the 5.3 ids, the 5.2 -chat /
        # -codex ids and codex-mini-latest
        ("OpenAI", "gpt-5.1"): None,
        ("OpenAI", "gpt-5.1-codex-max"): None,
        ("OpenAI", "gpt-5.4-nano"): None,
        ("OpenAI", "gpt-5.3-codex"): None,
        ("OpenAI", "gpt-5.2-chat-latest"): None,
        ("OpenAI", "gpt-5.2-codex"): None,
        ("OpenAI", "codex-mini-latest"): None,
        ("OpenAI", "gpt-5.4-mini"): {"input": 0.75 / 1_000_000, "output": 4.50 / 1_000_000,
                                     "cache_read": 0.075 / 1_000_000},
        ("OpenAI", "gpt-5.5"): {"input": 5e-06, "output": 3e-05,
                                "cache_read": 5e-07},
        # The GPT-4.1 family retires 2027-01-14 (announced 2026-10-14; 4.1-nano
        # shut down 2026-10-23) — unpriced since the 2026-11-02 audit
        ("OpenAI", "gpt-4.1"): None,
        ("OpenAI", "gpt-4.1-mini"): None,
        # The -pro tiers have NO cached tier — the key must be absent entirely,
        # not present as 0 (which would silently price cached tokens free)
        ("OpenAI", "gpt-5.5-pro"): {"input": 3e-05, "output": 0.00018},
        ("OpenAI", "gpt-5.2-pro"): {"input": 2.1e-05, "output": 0.000168},
        # gpt-5-pro retires 2026-12-11 (announced 2026-06-11 — the July audit
        # had it as unannounced) — unpriced since the 2026-11-02 audit
        ("OpenAI", "gpt-5-pro"): None,
        # Retired / scheduled-retirement ids are unpriced (2026-07 audit):
        # gpt-4o retired 2026-02-16; the gpt-5.0 base tiers retire 2026-12-11;
        # the o-series retires 2026-10-23 / 2026-12-11 → gpt-5.6
        ("OpenAI", "gpt-4o"): None,
        ("OpenAI", "gpt-5"): None,
        ("OpenAI", "gpt-5-mini"): None,
        ("OpenAI", "o3"): None,
        ("OpenAI", "o4-mini"): None,
        # Gemini 2.5 (legacy, picker-hidden) unpriced under the same policy
        ("Google", "gemini-2.5-pro"): None,
        # Gemini's cached rate is exactly 1/10 of input across the family
        ("Google", "gemini-3.1-pro-preview"): {"input": 2.00 / 1_000_000,
                                               "output": 12.00 / 1_000_000,
                                               "cache_read": 0.20 / 1_000_000},
        # gemini-3.5-flash must NOT prefix-match down to the cheaper
        # "gemini-3" fallback entry — and its row STAYS although the tier was
        # deprecated 2026-10-17 (picker-hidden): deleting a Google row would
        # route a pinned run to that catch-all, mispriced rather than unpriced.
        # Since 2026-12-04 the row holds 3.6 Flash's DatedPrice — Google
        # routes the id to gemini-3.6-flash — so it is in DATED_CASES below.
        # Gemini 4 (2026-12-04): Carbon / Neon / Hydrogen each have a row;
        # the deprecated Argon's left (routed to Carbon from 2026-12-15), and
        # with no "gemini-4" catch-all it and any later 4.x id are unpriced.
        ("Google", "gemini-4-carbon"): GEMINI_CARBON,
        ("Google", "gemini-4-neon"): {"input": 3.00 / 1_000_000, "output": 15.00 / 1_000_000,
                                      "cache_read": 0.15 / 1_000_000},
        ("Google", "gemini-4-hydrogen"): {"input": 1.50 / 1_000_000,
                                          "output": 7.50 / 1_000_000,
                                          "cache_read": 0.075 / 1_000_000},
        ("Google", "gemini-4-argon"): None,
        ("Google", "gemini-4-xenon"): None,
        # Gemini Helium (GA 2026-12-18, rows added 2026-12-27): Hydrogen's
        # card under BOTH ids the listing serves — the documented
        # gemini-helium and its alias gemini-4-helium, neither a prefix of
        # the other (tests/test_helium_k32_pricing.py).
        ("Google", "gemini-helium"): {"input": 1.50 / 1_000_000,
                                      "output": 7.50 / 1_000_000,
                                      "cache_read": 0.075 / 1_000_000},
        ("Google", "gemini-4-helium"): {"input": 1.50 / 1_000_000,
                                        "output": 7.50 / 1_000_000,
                                        "cache_read": 0.075 / 1_000_000},
        ("Google", "gemini-lithium"): None,
        # ...and gemini-3.5-flash-lite must not match gemini-3.5-flash (longer
        # prefix wins). The floating gemini-flash-lite-latest alias resolved
        # to it on 2026-08-25 (it had been 3.1-flash-lite at $0.25/$1.50).
        ("Google", "gemini-3.5-flash-lite"): {"input": 3e-07, "output": 2.5e-06,
                                              "cache_read": 3e-08},
        ("Google", "gemini-flash-lite-latest"): {"input": 3e-07, "output": 2.5e-06,
                                                 "cache_read": 3e-08},
        # gemini-3.6-flash / 3.7-flash / 3.8-flash / gemini-flash-latest are
        # DatedPrice entries — see DATED_CASES below.
        # GPT-6 Sol / Luna (created 2026-09-14; rows added 2026-09-23 after a
        # gpt-6-sol run showed no cost and reached no log): the same billed
        # cache-write shape as astra and the 5.6 tiers, 1.25x input.
        ("OpenAI", "gpt-6-sol"): {"input": 2.00 / 1_000_000, "output": 10.00 / 1_000_000,
                                  "cache_read": 0.20 / 1_000_000, "cache_write": 2.50 / 1_000_000},
        ("OpenAI", "gpt-6-luna"): {"input": 0.10 / 1_000_000, "output": 0.50 / 1_000_000,
                                   "cache_read": 0.01 / 1_000_000, "cache_write": 0.125 / 1_000_000},
        # GPT-6.1 Sol (created 2026-09-27, row added 2026-09-30): gpt-6-sol's
        # rates with cached input halved to $0.10 — gpt-6-sol is NOT its prefix
        ("OpenAI", "gpt-6.1-sol"): {"input": 2.00 / 1_000_000, "output": 10.00 / 1_000_000,
                                    "cache_read": 0.10 / 1_000_000, "cache_write": 2.50 / 1_000_000},
        # GPT-6.1 Terra (created 2026-10-13, row added 2026-11-02 after a run on
        # it showed the unpriced warning): half of gpt-6.1-sol on every bucket
        ("OpenAI", "gpt-6.1-terra"): {"input": 1.00 / 1_000_000, "output": 5.00 / 1_000_000,
                                      "cache_read": 0.05 / 1_000_000, "cache_write": 1.25 / 1_000_000},
        # ...and an unknown future gpt-6 tier stays unpriced (no family row)
        ("OpenAI", "gpt-6-terra"): None,
        ("xAI", "grok-4.3"): {"input": 1.25e-06, "output": 2.5e-06},
        ("xAI", "grok-4.5"): {"input": 2e-06, "output": 6e-06},
        ("xAI", "grok-4.6"): {"input": 2e-06, "output": 6e-06},
        # grok-4.7 (2026-09): the same $2/$6 tier — cost_in_usd_ticks matched
        # the table to the digit on 2026-09-23 (103 uncached + 1152 cached
        # at $0.50/M + 81 out = $0.001268)
        ("xAI", "grok-4.7"): {"input": 2e-06, "output": 6e-06},
        ("xAI", "grok-4.20-multi-agent-0309"): {"input": 1.25e-06, "output": 2.5e-06},
        # grok-build-0.1 and its grok-code-fast aliases are gone (2026-12-04:
        # absent from the listing and the docs, a 404 on every one of the
        # ids) — their $1 / $2 rows left, like every retired xAI family
        ("xAI", "grok-build-0.1"): None,
        ("xAI", "grok-code-fast-1"): None,
        # Aliases: grok-latest floats — grok-4.3 until 2026-08, grok-4.6
        # then, grok-4.7 since 2026-09 (the response's model field says so,
        # again on 2026-12-04) — so its row tracks the current target;
        # grok-build-latest (re-aliased to grok-4.5) keeps its own row now
        # that the grok-build prefix it used to out-rank is gone.
        ("xAI", "grok-latest"): {"input": 2e-06, "output": 6e-06},
        ("xAI", "grok-build-latest"): {"input": 2e-06, "output": 6e-06},
        # Retired families are no longer priced (the API rejects their ids)
        ("xAI", "grok-3-mini"): None,
        ("xAI", "totally-unknown-xyz"): None,
        # Kimi (Moonshot) — cache-MISS input rates; the mixin's cost_usd
        # applies the cache-hit and cache-write rates separately. Expressed
        # as arithmetic (rate / 1e6) to match the live float conversion.
        ("Moonshot", "kimi-k3"): {"input": 3.00 / 1_000_000,
                              "output": 15.00 / 1_000_000},
        # The K3.1 Pro line (2026-10-26) has its own rows, so the shorter
        # "kimi-k3" prefix never prices it (1.5x over) — and -highspeed (2x)
        # must NOT prefix-match down to kimi-k3.1-pro
        ("Moonshot", "kimi-k3.1-pro"): {"input": 2.00 / 1_000_000,
                                    "output": 10.00 / 1_000_000},
        ("Moonshot", "kimi-k3.1-pro-highspeed"): {"input": 4.00 / 1_000_000,
                                              "output": 20.00 / 1_000_000},
        # kimi-k3.2-flash (2026-12-27): priced from the card before the API
        # served it — its own row so that the "kimi-k3" prefix could not price
        # it 10x over the day it was (tests/test_helium_k32_pricing.py);
        # served since late December, the row re-read 2026-12-31, unchanged
        ("Moonshot", "kimi-k3.2-flash"): {"input": 0.30 / 1_000_000,
                                      "output": 1.20 / 1_000_000},
        # The K2 line is retiring (new accounts cut off 2026-10-31, retirement
        # by the end of December 2026 — read 2026-10-26): unpriced under the
        # retiring-models policy, like kimi-k2.5 (retired 2026-08-31) before it
        ("Moonshot", "kimi-k2.6"): None,
        ("Moonshot", "kimi-k2.7-code"): None,
        ("Moonshot", "kimi-k2.7-code-highspeed"): None,
        ("Moonshot", "kimi-k2.5"): None,
        # The discontinued DASH family (kimi-k2-thinking etc.) is filtered out
        # of the picker and deliberately unpriced
        ("Moonshot", "kimi-k2-thinking"): None,
        ("Moonshot", "totally-unknown-xyz"): None,
        ("Ollama", "qwen3"): None,
        ("Bogus", "x"): None,
    }

    # (provider, model, today) -> expected. A DatedPrice bills the promo on
    # its LAST day (inclusive "through December 31") and the sticker from the
    # next day; the boundary is resolved per lookup, never at import.
    DATED_CASES = {
        # gemini-3.8-flash (GA 2026-09-02) bills the same pair; until its row
        # was added on 2026-09-16 it fell through to the bare "gemini-3" entry
        # at $0.50/$3.00 — the third Flash tier in a row to do so.
        ("Google", "gemini-3.8-flash", date(2026, 9, 16)): GEMINI_FLASH_PROMO,
        ("Google", "gemini-3.8-flash", date(2026, 12, 31)): GEMINI_FLASH_PROMO,
        ("Google", "gemini-3.8-flash", date(2027, 1, 1)): GEMINI_FLASH_STICKER,
        ("Google", "gemini-3.7-flash", date(2026, 8, 25)): GEMINI_FLASH_PROMO,
        ("Google", "gemini-3.7-flash", date(2026, 12, 31)): GEMINI_FLASH_PROMO,
        ("Google", "gemini-3.7-flash", date(2027, 1, 1)): GEMINI_FLASH_STICKER,
        ("Google", "gemini-3.6-flash", date(2026, 12, 31)): GEMINI_FLASH_PROMO,
        ("Google", "gemini-3.6-flash", date(2027, 1, 1)): GEMINI_FLASH_STICKER,
        # gemini-3.5-flash (deprecated, picker-hidden) bills as the 3.6 Flash
        # Google routes it to (response.model_version said so on 2026-12-04)
        # — the same DatedPrice, not its old $1.50 / $9.00.
        ("Google", "gemini-3.5-flash", date(2026, 12, 4)): GEMINI_FLASH_PROMO,
        ("Google", "gemini-3.5-flash", date(2026, 12, 31)): GEMINI_FLASH_PROMO,
        ("Google", "gemini-3.5-flash", date(2027, 1, 1)): GEMINI_FLASH_STICKER,
        # Gemini 4 Carbon's launch rate ended 2026-11-30, before its row
        # existed: a plain row, the same on every date.
        ("Google", "gemini-4-carbon", date(2026, 12, 4)): GEMINI_CARBON,
        ("Google", "gemini-4-carbon", date(2030, 1, 1)): GEMINI_CARBON,
        # The floating alias resolves to 3.8-flash (verified live 2026-09-16;
        # it was 3.7-flash on 2026-08-25) and must NOT prefix-match the
        # cheaper bare "gemini-3" entry.
        ("Google", "gemini-flash-latest", date(2026, 12, 31)): GEMINI_FLASH_PROMO,
        ("Google", "gemini-flash-latest", date(2027, 1, 1)): GEMINI_FLASH_STICKER,
        # A plain-tuple entry ignores `today` entirely.
        ("Google", "gemini-3.5-flash-lite", date(2030, 1, 1)): {
            "input": 3e-07, "output": 2.5e-06, "cache_read": 3e-08},
        ("Anthropic", "claude-sonnet-5", date(2030, 1, 1)): {
            "input": 2e-06, "output": 1e-05,
            "cache_write": 2.5e-06, "cache_read": 2.0000000000000002e-07},
    }

    def test_pricing(self):
        for (provider, model), expected in self.CASES.items():
            with self.subTest(provider=provider, model=model):
                self.assertEqual(
                    StreamingMixin._get_pricing(provider, model), expected)

    def test_dated_pricing(self):
        for (provider, model, today), expected in self.DATED_CASES.items():
            with self.subTest(provider=provider, model=model, today=today):
                self.assertEqual(
                    StreamingMixin._get_pricing(provider, model, today=today),
                    expected)

    def test_dated_entry_resolves_without_an_explicit_date(self):
        # The production call site passes no date: whichever side of the
        # boundary the real clock is on, the result is a concrete rate dict.
        got = StreamingMixin._get_pricing("Google", "gemini-3.7-flash")
        self.assertIn(got, (GEMINI_FLASH_PROMO, GEMINI_FLASH_STICKER))


class TestUnpricedModelWarning(unittest.TestCase):
    """_unpriced_model_warning: the run-start ⚠ for a paid provider's model
    with no pricing row at all (2026-09-23 — a gpt-6-sol run had shown no
    cost line and reached no cost log, in silence)."""

    def test_unpriced_paid_model_warns(self):
        for provider, model in (("OpenAI", "gpt-7-nova"), ("Anthropic", "claude-future-99"),
                                ("Google", "gemini-9-ultra"), ("Moonshot", "kimi-k9")):
            with self.subTest(provider=provider, model=model):
                msg = StreamingMixin._unpriced_model_warning(provider, model)
                self.assertIsNotNone(msg)
                self.assertIn(model, msg)
                self.assertIn(f"{provider} pricing table", msg)
                self.assertIn("NOT be written to the API cost log", msg)

    def test_priced_models_are_silent(self):
        for provider, model in (("OpenAI", "gpt-6-sol"), ("OpenAI", "gpt-6-luna"),
                                ("OpenAI", "gpt-6-astra"), ("Anthropic", "claude-fable-5-1"),
                                ("Moonshot", "kimi-k3"),
                                # the rows of 2026-12-04
                                ("OpenAI", "gpt-6.2-astra"), ("OpenAI", "gpt-6.2-sol"),
                                ("OpenAI", "gpt-6.2-sol-healthcare"),
                                ("OpenAI", "gpt-6-astra-healthcare"),
                                ("Google", "gemini-4-carbon"), ("Google", "gemini-4-neon"),
                                ("Google", "gemini-4-hydrogen"),
                                # the row of 2026-12-21, and the Healthcare
                                # configurations that price by a base row
                                ("OpenAI", "gpt-6.3-astra"),
                                ("OpenAI", "gpt-6.3-astra-healthcare"),
                                ("OpenAI", "gpt-6.1-terra-healthcare"),
                                ("OpenAI", "gpt-6-luna-healthcare"),
                                # the rows of 2026-12-27
                                ("Google", "gemini-helium"), ("Google", "gemini-4-helium"),
                                ("Moonshot", "kimi-k3.2-flash")):
            with self.subTest(provider=provider, model=model):
                self.assertIsNone(StreamingMixin._unpriced_model_warning(provider, model))

    def test_the_models_that_left_on_2026_12_04_warn(self):
        # Retired by their providers' announcements: a pinned run is told it
        # has no price row (xAI's grok-build never warns — its API reports
        # the cost itself, and the id is a 404 anyway).
        for provider, model in (("Google", "gemini-4-argon"),
                                ("Anthropic", "claude-opus-4-5-20251101")):
            with self.subTest(provider=provider, model=model):
                self.assertIsNotNone(StreamingMixin._unpriced_model_warning(provider, model))
        self.assertIsNone(StreamingMixin._unpriced_model_warning("xAI", "grok-build-0.1"))

    def test_catch_all_row_is_the_generic_warnings_business(self):
        # gemini-3-something prices by the bare "gemini-3" row: not unpriced
        self.assertIsNone(StreamingMixin._unpriced_model_warning("Google", "gemini-3-future"))
        self.assertIsNotNone(StreamingMixin._generic_pricing_warning("Google", "gemini-3-future"))

    def test_free_and_authoritative_providers_never_warn(self):
        self.assertIsNone(StreamingMixin._unpriced_model_warning("Ollama", "qwen3:32b"))
        self.assertIsNone(StreamingMixin._unpriced_model_warning("xAI", "grok-9"))


class TestGenericPricingWarning(unittest.TestCase):
    """The catch-all-row guard (2026-09-16): gemini-3.8-flash ran for two
    weeks on the bare "gemini-3" row ($0.50/$3.00) before its own row was
    added — the third Flash tier in a row — so a model priced by a
    GENERIC_PRICING_PREFIXES row now gets a run-start ⚠ instead of a silent
    1.5x under-report. _pricing_match is the longest-prefix step split out of
    _get_pricing so the warning can see WHICH row priced the model."""

    def test_pricing_match_returns_the_longest_prefix(self):
        self.assertEqual(
            StreamingMixin._pricing_match("Google", "gemini-3.8-flash")[0],
            "gemini-3.8-flash")
        self.assertEqual(
            StreamingMixin._pricing_match("Google", "gemini-3.9-flash")[0],
            "gemini-3")
        self.assertEqual(
            StreamingMixin._pricing_match("Google", "gemini-2.5-pro"), (None, None))
        self.assertEqual(StreamingMixin._pricing_match("Bogus", "x"), (None, None))

    def test_warns_only_for_a_catch_all_row(self):
        note = StreamingMixin._generic_pricing_warning("Google", "gemini-3.9-flash")
        self.assertIn("gemini-3.9-flash", note)
        self.assertIn("'gemini-3'", note)
        for provider, model in [
            ("Google", "gemini-3.8-flash"),      # its own row since 2026-09-16
            ("Google", "gemini-3.7-flash"),
            ("Google", "gemini-flash-latest"),
            ("Google", "gemini-3-flash"),        # the original 3 Flash: a real row
            ("Google", "gemini-2.5-pro"),        # unpriced, not mispriced
            ("Anthropic", "claude-fable-5-1"),
            ("OpenAI", "gpt-6-unknown-tier"),    # unpriced by policy, no catch-all
            ("Bogus", "x"),
        ]:
            with self.subTest(provider=provider, model=model):
                self.assertIsNone(
                    StreamingMixin._generic_pricing_warning(provider, model))

    def test_get_pricing_unchanged_by_the_refactor(self):
        # _get_pricing goes through _pricing_match now; the catch-all row still
        # PRICES an unknown 3.x id — the warning is additive, not a refusal.
        self.assertEqual(
            StreamingMixin._get_pricing("Google", "gemini-3.9-flash"),
            {"input": 0.50 / 1_000_000, "output": 3.00 / 1_000_000,
             "cache_read": 0.05 / 1_000_000})


class TestLongContextCard(unittest.TestCase):
    """Haiku 5.5's second rate card (2026-10-08): the whole request moves to
    $0.50 / $2.50 (cache $0.625 / $0.05) once its prompt — uncached input
    plus both cache buckets — exceeds 100K tokens. Selected per call by
    prompt_tokens; a lookup without it, or at the line, is the base card."""
    BASE = {"input": 0.10 / 1_000_000, "output": 0.50 / 1_000_000,
            "cache_write": 0.125 / 1_000_000, "cache_read": 0.01 / 1_000_000}
    LONG = {"input": 0.50 / 1_000_000, "output": 2.50 / 1_000_000,
            "cache_write": 0.625 / 1_000_000, "cache_read": 0.05 / 1_000_000,
            "long_context": 100_000}

    def test_base_card_without_a_prompt_size_or_at_the_line(self):
        for n in (None, 0, 99_999, 100_000):
            with self.subTest(prompt_tokens=n):
                self.assertEqual(StreamingMixin._get_pricing(
                    "Anthropic", "claude-haiku-5-5", prompt_tokens=n), self.BASE)

    def test_long_card_above_the_line(self):
        for model in ("claude-haiku-5-5", "claude-haiku-5-5-20261007"):
            for n in (100_001, 400_000):
                with self.subTest(model=model, prompt_tokens=n):
                    self.assertEqual(StreamingMixin._get_pricing(
                        "Anthropic", model, prompt_tokens=n), self.LONG)

    def test_models_without_a_second_card_ignore_the_prompt_size(self):
        for provider, model in (("Anthropic", "claude-opus-5-5"),
                                ("Anthropic", "claude-haiku-4-5"),
                                ("OpenAI", "gpt-5.4-mini"),      # its own row, no card
                                ("OpenAI", "gpt-5.2"),
                                ("Google", "gemini-3.8-flash"),
                                ("Google", "gemini-4-carbon"),
                                ("Google", "gemini-4-neon")):
            with self.subTest(model=model):
                big = StreamingMixin._get_pricing(provider, model, prompt_tokens=900_000)
                self.assertEqual(big, StreamingMixin._get_pricing(provider, model))
                self.assertNotIn("long_context", big)

    def test_openai_cards_above_272k(self):
        # 2026-11-02: the pricing page's long-context rows — 2x input and
        # cache, 1.5x output — for the 5.4 / 5.5 / 5.6 / 6 tiers, the -pro
        # tiers still without a cached key, a dated snapshot by its prefix.
        cases = {
            "gpt-6-astra": {"input": 20.00, "output": 75.00, "cache_read": 2.00, "cache_write": 25.00},
            # 2026-12-04: the gpt-6.2 cards, the Healthcare configurations
            # (the 6.2 pair by its base prefix, the two older ones by
            # 3-tuple cards of their own) and gpt-5.6-sol at its list price
            "gpt-6.2-astra": {"input": 16.00, "output": 60.00, "cache_read": 0.80, "cache_write": 20.00},
            "gpt-6.2-sol": {"input": 4.00, "output": 15.00, "cache_read": 0.20, "cache_write": 5.00},
            "gpt-6.2-astra-healthcare": {"input": 16.00, "output": 60.00, "cache_read": 0.80,
                                         "cache_write": 20.00},
            "gpt-6-astra-healthcare": {"input": 20.00, "output": 75.00, "cache_read": 2.00},
            "gpt-6.1-sol-healthcare": {"input": 4.00, "output": 15.00, "cache_read": 0.20},
            # 2026-12-21: gpt-6.3-astra's card (gpt-6.2-astra's), and the
            # Healthcare configurations of 2026-12-11 by their base prefixes
            "gpt-6.3-astra": {"input": 16.00, "output": 60.00, "cache_read": 0.80, "cache_write": 20.00},
            "gpt-6.3-astra-healthcare": {"input": 16.00, "output": 60.00, "cache_read": 0.80,
                                         "cache_write": 20.00},
            "gpt-6.1-terra-healthcare": {"input": 2.00, "output": 7.50, "cache_read": 0.10,
                                         "cache_write": 2.50},
            "gpt-6-luna-healthcare": {"input": 0.20, "output": 0.75, "cache_read": 0.02,
                                      "cache_write": 0.25},
            "gpt-5.6-sol": {"input": 10.00, "output": 45.00, "cache_read": 1.00, "cache_write": 12.50},
            "gpt-6.1-terra": {"input": 2.00, "output": 7.50, "cache_read": 0.10, "cache_write": 2.50},
            "gpt-5.6-terra": {"input": 4.00, "output": 18.00, "cache_read": 0.40, "cache_write": 5.00},
            "gpt-5.5": {"input": 10.00, "output": 45.00, "cache_read": 1.00},
            "gpt-5.5-2026-04-23": {"input": 10.00, "output": 45.00, "cache_read": 1.00},
            "gpt-5.5-pro": {"input": 60.00, "output": 270.00},
            "gpt-5.4": {"input": 5.00, "output": 22.50, "cache_read": 0.50},
        }
        for model, rates in cases.items():
            expected = {k: v / 1_000_000 for k, v in rates.items()}
            expected["long_context"] = 272_000
            for n in (272_001, 900_000):
                with self.subTest(model=model, prompt_tokens=n):
                    self.assertEqual(StreamingMixin._get_pricing("OpenAI", model, prompt_tokens=n),
                                     expected)
            with self.subTest(model=model, prompt_tokens=272_000):
                at_line = StreamingMixin._get_pricing("OpenAI", model, prompt_tokens=272_000)
                self.assertEqual(at_line, StreamingMixin._get_pricing("OpenAI", model))
                self.assertNotIn("long_context", at_line)

    def test_gemini_pro_card_above_200k(self):
        # 2026-11-02: 3.1 Pro's >200K tier — $4 / $18, cached $0.40 — the
        # -customtools variant by the same prefix and the floating pro
        # alias (→ 3.1-pro-preview, verified live that day) by its own entry.
        expected = {"input": 4.00 / 1_000_000, "output": 18.00 / 1_000_000,
                    "cache_read": 0.40 / 1_000_000, "long_context": 200_000}
        for model in ("gemini-3.1-pro-preview", "gemini-3.1-pro-preview-customtools",
                      "gemini-pro-latest"):
            with self.subTest(model=model):
                self.assertEqual(StreamingMixin._get_pricing("Google", model, prompt_tokens=200_001),
                                 expected)
                self.assertNotIn("long_context",
                                 StreamingMixin._get_pricing("Google", model, prompt_tokens=200_000))

    def test_fast_lookup_is_untouched(self):
        self.assertEqual(
            StreamingMixin._get_pricing("Anthropic", "claude-opus-5-5",
                                        speed="fast", prompt_tokens=900_000),
            StreamingMixin._get_pricing("Anthropic", "claude-opus-5-5", speed="fast"))


if __name__ == "__main__":
    unittest.main()
