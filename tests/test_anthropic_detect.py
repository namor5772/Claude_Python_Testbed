"""Characterization test: UIMixin Anthropic model-detection helpers.

Covers the version-parsers (_is_anthropic_adaptive_model /
_anthropic_rejects_temperature / _anthropic_supports_max_effort /
_anthropic_supports_xhigh_effort / _anthropic_thinking_on_by_default), plus
the composed _anthropic_mode_values and _is_anthropic_always_on_thinking.
Expected values reflect the LIVE Models API capability tree (verified
2026-07): Sonnet 5 is adaptive-only with xhigh+max effort, rejects
temperature, and runs adaptive thinking when the param is omitted; Sonnet
4.6 supports max (an older revision capped Sonnet at High — stale); minor-
less Claude 5 ids parse as (major, 0)."""
import unittest

from tests._util import stub
from myagent.ui_mixin import UIMixin

# model -> (always_on, rejects_temp, max_effort, xhigh_effort, adaptive, mode_values)
EXPECTED = {
    # Fable 5.2 / Mythos 5.2 (2026-11-09; wired 2026-11-10): the same prefix
    # rules again — the Models API tree read live that day is 5.1's (thinking
    # adaptive only, effort low..max); 5.2's own news is pricing and fast
    # mode, pinned in tests/test_fable52_wiring.py.
    "claude-fable-5-2":           (True,  True,  True,  True,  True,
                                   ["Adaptive", "Low", "Medium", "High", "Xhigh", "Max"]),
    "claude-mythos-5-2":          (True,  True,  True,  True,  True,
                                   ["Adaptive", "Low", "Medium", "High", "Xhigh", "Max"]),
    # Fable 5.1 / Mythos 5.1 (2026-08-28) ride the same prefix rules as Fable 5:
    # always-on adaptive thinking, no sampling params, effort through Max
    # (live Models API capability tree, 2026-09-02: effort low..max all True,
    # thinking types enabled=False / adaptive=True).
    "claude-fable-5-1":           (True,  True,  True,  True,  True,
                                   ["Adaptive", "Low", "Medium", "High", "Xhigh", "Max"]),
    "claude-mythos-5-1":          (True,  True,  True,  True,  True,
                                   ["Adaptive", "Low", "Medium", "High", "Xhigh", "Max"]),
    "claude-fable-5":             (True,  True,  True,  True,  True,
                                   ["Adaptive", "Low", "Medium", "High", "Xhigh", "Max"]),
    "claude-mythos-5":            (True,  True,  True,  True,  True,
                                   ["Adaptive", "Low", "Medium", "High", "Xhigh", "Max"]),
    "claude-opus-5":              (False, True,  True,  True,  True,
                                   ["Off", "Adaptive", "Low", "Medium", "High", "Xhigh", "Max"]),
    # Opus 5.5 (live 2026-09-21, audited 2026-09-23): the Opus line joins the
    # always-on class — thinking.type.disabled and the budget form are HTTP
    # 400 at every effort — so no Off; a dated 5.5 snapshot rides along, a
    # dated Opus 5 snapshot (the date in the minor slot) does not, and a
    # later major inherits the contract.
    "claude-opus-5-5":            (True,  True,  True,  True,  True,
                                   ["Adaptive", "Low", "Medium", "High", "Xhigh", "Max"]),
    "claude-opus-5-5-20260921":   (True,  True,  True,  True,  True,
                                   ["Adaptive", "Low", "Medium", "High", "Xhigh", "Max"]),
    "claude-opus-5-20260724":     (False, True,  True,  True,  True,
                                   ["Off", "Adaptive", "Low", "Medium", "High", "Xhigh", "Max"]),
    "claude-opus-6":              (True,  True,  True,  True,  True,
                                   ["Adaptive", "Low", "Medium", "High", "Xhigh", "Max"]),
    # Opus 5.6 (live 2026-12-21, wired 2026-12-22): inside the Opus gate as
    # it stood — the same Models API tree as 5.5.
    "claude-opus-5-6":            (True,  True,  True,  True,  True,
                                   ["Adaptive", "Low", "Medium", "High", "Xhigh", "Max"]),
    "claude-opus-4-8":            (False, True,  True,  True,  True,
                                   ["Off", "Adaptive", "Low", "Medium", "High", "Xhigh", "Max"]),
    "claude-opus-4-7":            (False, True,  True,  True,  True,
                                   ["Off", "Adaptive", "Low", "Medium", "High", "Xhigh", "Max"]),
    "claude-opus-4-6":            (False, False, True,  False, True,
                                   ["Off", "Adaptive", "Low", "Medium", "High", "Max"]),
    "claude-opus-4-5":            (False, False, False, False, False,
                                   ["Off", "Adaptive", "Low", "Medium", "High"]),
    "claude-sonnet-5":            (False, True,  True,  True,  True,
                                   ["Off", "Adaptive", "Low", "Medium", "High", "Xhigh", "Max"]),
    "claude-sonnet-5-20260601":   (False, True,  True,  True,  True,
                                   ["Off", "Adaptive", "Low", "Medium", "High", "Xhigh", "Max"]),
    # Sonnet 5.5 keeps its Off rung (sent as between_tools — tests/
    # test_sonnet55_wiring.py); Sonnet 5.6 (live 2026-12-21, wired
    # 2026-12-22) is the first ALWAYS-ON Sonnet: its tree lists disabled AND
    # between_tools unsupported and both are a 400 live, so no Off — gated
    # from (5, 6), a dated snapshot and a later Sonnet riding along.
    "claude-sonnet-5-5":          (False, True,  True,  True,  True,
                                   ["Off", "Adaptive", "Low", "Medium", "High", "Xhigh", "Max"]),
    "claude-sonnet-5-5-20260928": (False, True,  True,  True,  True,
                                   ["Off", "Adaptive", "Low", "Medium", "High", "Xhigh", "Max"]),
    "claude-sonnet-5-6":          (True,  True,  True,  True,  True,
                                   ["Adaptive", "Low", "Medium", "High", "Xhigh", "Max"]),
    "claude-sonnet-5-6-20261221": (True,  True,  True,  True,  True,
                                   ["Adaptive", "Low", "Medium", "High", "Xhigh", "Max"]),
    "claude-sonnet-6":            (True,  True,  True,  True,  True,
                                   ["Adaptive", "Low", "Medium", "High", "Xhigh", "Max"]),
    "claude-sonnet-4-6":          (False, False, True,  False, True,
                                   ["Off", "Adaptive", "Low", "Medium", "High", "Max"]),
    "claude-sonnet-4-6-20260101": (False, False, True,  False, True,
                                   ["Off", "Adaptive", "Low", "Medium", "High", "Max"]),
    "claude-sonnet-4-5":          (False, False, False, False, False,
                                   ["Off", "Adaptive", "Low", "Medium", "High"]),
    "claude-haiku-4-5":           (False, False, False, False, False,
                                   ["Off", "Adaptive", "Low", "Medium", "High"]),
    # Haiku 5.5 (live 2026-10-07, audited 2026-10-08): the first Haiku with
    # adaptive thinking — its Models API capability tree reports thinking
    # enabled=False / adaptive=True / disabled=True and effort low..max all
    # True; probed live, budget_tokens, any temperature but 1, fast mode and
    # a fallbacks list are 400, while disabled is accepted at effort <= high,
    # so it keeps its Off rung (unlike Opus 5.5). Version-gated as Haiku
    # major >= 5, so a dated snapshot and a later Haiku ride along and
    # Haiku 4.5 keeps its manual budget.
    "claude-haiku-5-5":           (False, True,  True,  True,  True,
                                   ["Off", "Adaptive", "Low", "Medium", "High", "Xhigh", "Max"]),
    "claude-haiku-5-5-20261007":  (False, True,  True,  True,  True,
                                   ["Off", "Adaptive", "Low", "Medium", "High", "Xhigh", "Max"]),
    "claude-haiku-6":             (False, True,  True,  True,  True,
                                   ["Off", "Adaptive", "Low", "Medium", "High", "Xhigh", "Max"]),
    "claude-opus-3":              (False, False, False, False, False,
                                   ["Off", "Adaptive", "Low", "Medium", "High"]),
}

# model -> omitting the thinking param runs adaptive (True) vs thinking-off
THINKING_DEFAULT_ON = {
    "claude-fable-5-2": True,
    "claude-mythos-5-2": True,
    "claude-fable-5-1": True,
    "claude-mythos-5-1": True,
    "claude-fable-5": True,
    "claude-mythos-5": True,
    # Opus 5 runs adaptive thinking on omission (unlike Opus 4.8/4.7) — the
    # off branch must send an explicit disable (2026-07 audit fix).
    "claude-opus-5": True,
    "claude-opus-5-5": True,
    "claude-opus-5-6": True,
    "claude-sonnet-5": True,
    "claude-sonnet-5-20260601": True,
    "claude-sonnet-5-5": True,
    "claude-sonnet-5-6": True,
    "claude-sonnet-4-6": False,
    "claude-sonnet-4-5": False,
    "claude-opus-4-8": False,
    "claude-haiku-4-5": False,
    # Haiku 5.5 thinks when the param is omitted (probed 2026-10-08), so
    # its Off is an explicit disable — accepted at effort <= high.
    "claude-haiku-5-5": True,
    "claude-haiku-5-5-20261007": True,
}


class TestAnthropicDetect(unittest.TestCase):
    def setUp(self):
        self.u = stub(UIMixin, provider="Anthropic", model="claude-opus-4-8")

    def test_matrix(self):
        for model, exp in EXPECTED.items():
            always, rej, mx, xh, adp, modes = exp
            with self.subTest(model=model):
                self.assertEqual(self.u._is_anthropic_always_on_thinking(model), always)
                self.assertEqual(self.u._anthropic_rejects_temperature(model), rej)
                self.assertEqual(self.u._anthropic_supports_max_effort(model), mx)
                self.assertEqual(self.u._anthropic_supports_xhigh_effort(model), xh)
                self.assertEqual(self.u._is_anthropic_adaptive_model(model), adp)
                self.assertEqual(self.u._anthropic_mode_values(model), modes)

    def test_thinking_on_by_default(self):
        for model, expected in THINKING_DEFAULT_ON.items():
            with self.subTest(model=model):
                self.assertEqual(self.u._anthropic_thinking_on_by_default(model), expected)

    def test_thinking_kind_per_haiku_generation(self):
        # The editor's control: Haiku 4.5 keeps the checkbox + budget
        # presets (manual), Haiku 5.5 gets the Thinking-mode combobox
        # (adaptive) — a budget request is HTTP 400 on it.
        self.assertEqual(self.u._model_supports_thinking("claude-haiku-4-5"), "manual")
        self.assertEqual(self.u._model_supports_thinking("claude-haiku-4-5-20251001"), "manual")
        self.assertEqual(self.u._model_supports_thinking("claude-haiku-5-5"), "adaptive")
        self.assertEqual(self.u._model_supports_thinking("claude-haiku-5-5-20261007"), "adaptive")
        self.assertTrue(self.u._is_anthropic_haiku_5("claude-haiku-5-5"))
        self.assertFalse(self.u._is_anthropic_haiku_5("claude-haiku-4-5"))
        self.assertFalse(self.u._is_anthropic_haiku_5("claude-sonnet-5-5"))
        other = stub(UIMixin, provider="OpenAI", model="gpt-6-luna")
        self.assertFalse(other._is_anthropic_haiku_5("claude-haiku-5-5"))

    def test_adaptive_requires_anthropic_provider(self):
        # _is_anthropic_adaptive_model returns False unless self.provider == "Anthropic"
        other = stub(UIMixin, provider="OpenAI", model="gpt-5.2")
        self.assertFalse(other._is_anthropic_adaptive_model("claude-opus-4-8"))


if __name__ == "__main__":
    unittest.main()
