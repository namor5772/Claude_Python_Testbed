"""Characterization test: Gemini (UIMixin) and Ollama (OllamaMixin) detection.

Locks Gemini thinking detection (every current text tier is thinking-capable,
INCLUDING Flash-Lite — verified live 2026-07, no "lite" carve-out), the
budget-vs-level style split (_gemini_uses_thinking_level: 2.5 → legacy
thinking_budget, 3+ and the non-versioned -latest aliases → thinking_level),
and the overlapping qwen3vl case (thinking AND vision). Values are ACTUAL
captured outputs."""
import unittest

from tests._util import stub
from myagent.ui_mixin import UIMixin
from myagent.ollama_mixin import OllamaMixin

GEMINI = {
    "gemini-2.5-pro": True,
    "gemini-2.5-flash-lite": True,
    "gemini-3-pro": True,
    "gemini-3-flash": True,
    "gemini-3.1-flash-lite": True,
    "gemini-3.5-flash": True,
    "gemini-3.6-flash": True,
    "gemini-3.7-flash": True,   # stable 2026-08; low/medium/high probed live 2026-08-25
    "gemini-3.8-flash": True,   # stable 2026-09-02; low/medium probed live 2026-09-16
    "gemini-4-argon": True,     # stable 2026-10; low/medium/high probed live 2026-10-17 (minimal a 400)
    "gemini-4-carbon": True,    # the three tiers of 2026-11; low/medium/high probed live 2026-12-04
    "gemini-4-neon": True,
    "gemini-4-hydrogen": True,
    "gemini-helium": True,      # GA 2026-12-18; minimal..xhigh probed live 2026-12-27 — its own
    "gemini-4-helium": True,    # prefix: the documented id has no "4"; the alias rode "gemini-4"
    "gemini-lithium": False,    # ...and a later bare-named tier is not taken until it is added
    "gemini-2.0-flash": False,
    "gemini-1.5-pro": False,
    "gemini-flash-latest": True,
    "gemini-flash-lite-latest": True,
    "gemini-pro-latest": True,
}

# model -> uses thinking_level (Gemini 3+) instead of legacy thinking_budget
GEMINI_LEVEL = {
    "gemini-2.5-pro": False,
    "gemini-2.5-flash": False,
    "gemini-2.5-flash-lite": False,
    "gemini-3-pro-preview": True,
    "gemini-3-flash-preview": True,
    "gemini-3.1-pro-preview": True,
    "gemini-3.1-pro-preview-customtools": True,
    "gemini-3.1-flash-lite": True,
    "gemini-3.5-flash": True,
    "gemini-3.6-flash": True,
    "gemini-3.7-flash": True,
    "gemini-3.8-flash": True,
    "gemini-4-argon": True,
    "gemini-4-carbon": True,
    "gemini-4-neon": True,
    "gemini-4-hydrogen": True,
    "gemini-helium": True,      # no parsable version in the id: the level style, like the aliases
    "gemini-4-helium": True,
    "gemini-flash-latest": True,
    "gemini-flash-lite-latest": True,
    "gemini-pro-latest": True,
}

# model -> (thinking, vision) — the name-prefix FALLBACK: these stubs carry no
# capability cache, so the server's own word (/api/show, read first since the
# 2026-10-18 audit — tests/test_ollama_caps.py) is unknown and the tables answer.
OLLAMA = {
    "qwen3": (True, False),
    "qwen3:8b": (True, False),
    "deepseek-r1": (True, False),
    "gpt-oss": (True, False),
    "qwen2.5vl": (False, True),
    "qwen2.5-vl:32b": (False, True),
    "qwen3vl": (True, True),
    "llava": (False, True),
    "llama3.2": (False, False),
}


class TestGeminiDetect(unittest.TestCase):
    def setUp(self):
        self.u = stub(UIMixin, provider="Google", model="gemini-2.5-pro")

    def test_thinking(self):
        for model, expected in GEMINI.items():
            with self.subTest(model=model):
                self.assertEqual(self.u._is_gemini_thinking_model(model), expected)

    def test_uses_thinking_level(self):
        for model, expected in GEMINI_LEVEL.items():
            with self.subTest(model=model):
                self.assertEqual(self.u._gemini_uses_thinking_level(model), expected)


class TestOllamaDetect(unittest.TestCase):
    def setUp(self):
        self.o = stub(OllamaMixin, model="qwen3")

    def test_capabilities(self):
        for model, (thinking, vision) in OLLAMA.items():
            with self.subTest(model=model):
                self.assertEqual(self.o._is_ollama_thinking_model(model), thinking)
                self.assertEqual(self.o._is_ollama_vision_model(model), vision)


if __name__ == "__main__":
    unittest.main()
