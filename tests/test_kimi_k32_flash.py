"""kimi-k3.2-flash, served: a reasoning ladder of its own (2026-12-31).

"Make sure that for all the Kimi models the parameters / settings are
correctly exposed and the correct cost calculations are set." Every served
Kimi model was checked that day against Moonshot's documentation, its price
card, the live listing and live calls through the real caller
(docs/kimi-model-audit-2026-12-31.md). One thing was wrong.

`kimi-k3.2-flash` — priced on 2026-12-27, before the API served it — was
being served, and the picker had taken it the day it was (every `kimi-k` id
is). Its PRICE was right, a row of its own in all three tables. Its SETTINGS
were the `kimi-k3` row's, by prefix: None / Low / High / Max. Moonshot gives
this one model FIVE levels — low / medium / high / xhigh / max — so Medium
and Xhigh were not offered, and a `medium` saved for it went out as `high`,
an `xhigh` as `max`.

It has its own row now: none / low / medium / high / xhigh / max. The five
are the documented ones; `none` is the off switch the docs do not list,
measured on this model as on the rest of the line. What is pinned here is
that row, that the other models' ladders did not move, that an effort a
model does not have is still coerced onto its ladder (in the editor, on the
wire and in the title alike), that the listing's own ladder for this id —
low / high / max, still, on 2026-12-31 — does not take the two rungs away
again, and the model's place in the offline list.

The usage in the last class is what three live calls returned that day.
"""
import queue
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace

from myagent.constants import (KIMI_CACHE_HIT_PRICING, KIMI_CACHE_WRITE_PRICING,
                               KIMI_DEFAULT_MODEL, KIMI_EFFORT_LADDER, KIMI_FALLBACK_MODELS,
                               KIMI_MAX_COMPLETION_TOKENS, KIMI_PRICING, KIMI_REASONING_EFFORT,
                               META_TOOLS)
from myagent.kimi_mixin import KimiMixin
from myagent.model_upgrade_mixin import ModelUpgradeMixin
from myagent.streaming_mixin import StreamingMixin
from myagent.ui_mixin import UIMixin
from tests._util import stub

FLASH = "kimi-k3.2-flash"
SPARSE = ("kimi-k3", "kimi-k3.1-pro", "kimi-k3.1-pro-highspeed")
FLASH_LADDER = ["none", "low", "medium", "high", "xhigh", "max"]
SPARSE_LADDER = ["none", "low", "high", "max"]
# What /v1/models published for EVERY K3 id on 2026-12-31, this one included
LISTED = {"vision": True, "context": 1048576, "reasoning": True,
          "efforts": ["low", "high", "max"], "thinking_type": "only"}


class _Host(UIMixin, ModelUpgradeMixin, StreamingMixin, KimiMixin):
    """The mixins the App composes, as far as a Kimi request, its title and
    the Model upgrade's level list need them."""


class _Client:
    """A Chat Completions client that keeps each request and answers it with
    one streamed word and a usage chunk."""

    def __init__(self):
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.requests.append(kwargs)
        word = SimpleNamespace(content="ok", reasoning_content=None, tool_calls=None)
        return iter([
            SimpleNamespace(usage=None, choices=[SimpleNamespace(finish_reason=None, delta=word)]),
            SimpleNamespace(usage=None, choices=[SimpleNamespace(finish_reason="stop", delta=None)]),
            SimpleNamespace(usage=SimpleNamespace(prompt_tokens=12, completion_tokens=3),
                            choices=[]),
        ])


def _host(model, effort="high", **attrs):
    mode = effort or "high"
    host = stub(_Host, provider="Moonshot", model=model, thinking_effort=effort,
                thinking_mode=mode, thinking_enabled=mode not in ("none", "off"),
                temperature=1.0, text_verbosity="medium", stop_requested=False,
                queue=queue.Queue(), kimi_client=_Client(), **attrs)
    host._build_system_prompt = lambda: "SYS"
    host._get_tools = lambda: []
    return host


def _sent(host):
    """The reasoning_effort the real caller put on the wire."""
    host._stream_kimi_call([{"role": "user", "content": "hi"}], 3, False)
    request = host.kimi_client.requests[-1]
    return request, (request.get("extra_body") or {}).get("reasoning_effort")


# ── 1. The ladder ────────────────────────────────────────────────────────

class Ladder(unittest.TestCase):

    def test_flash_has_six_rungs_and_the_others_still_four(self):
        self.assertEqual(KIMI_REASONING_EFFORT[FLASH], FLASH_LADDER)
        self.assertEqual(stub(KimiMixin, model=FLASH)._kimi_reasoning_values(), FLASH_LADDER)
        for mid in SPARSE:
            with self.subTest(model=mid):
                self.assertEqual(stub(KimiMixin, model=mid)._kimi_reasoning_values(),
                                 SPARSE_LADDER)

    def test_the_five_documented_levels_in_order_and_the_unlisted_none(self):
        # "low" / "medium" / "high" / "xhigh" / "max" (default "max") in the
        # parameter reference, the reasoning-effort guide, the thinking guide
        # and the model's quickstart
        self.assertEqual(FLASH_LADDER[1:], ["low", "medium", "high", "xhigh", "max"])
        self.assertEqual(FLASH_LADDER[0], "none")
        self.assertEqual(FLASH_LADDER[-1], "max")          # the API's default is the top rung

    def test_a_dated_flash_id_rides_its_row_and_a_later_tier_the_familys(self):
        self.assertEqual(stub(KimiMixin, model="kimi-k3.2-flash-1215")._kimi_reasoning_values(),
                         FLASH_LADDER)
        # The trap this model fell into, still there for the NEXT one: a K3.x
        # id the table does not name is named by "kimi-k3" all the same.
        self.assertEqual(stub(KimiMixin, model="kimi-k3.3-pro")._kimi_reasoning_values(),
                         SPARSE_LADDER)

    def test_the_listing_does_not_take_the_two_rungs_away(self):
        # The listing gave this id low / high / max on 2026-12-31 — the K3
        # line's entry, copied. The table answers first.
        caps = {FLASH: dict(LISTED), "kimi-k3.1-pro": dict(LISTED)}
        self.assertEqual(stub(KimiMixin, model=FLASH, _kimi_caps=caps)._kimi_reasoning_values(),
                         FLASH_LADDER)
        self.assertEqual(stub(KimiMixin, model="kimi-k3.1-pro", _kimi_caps=caps)
                         ._kimi_reasoning_values(), SPARSE_LADDER)

    def test_a_listed_xhigh_is_sorted_below_max(self):
        # For a model no table names, the listing's ladder is put in
        # KIMI_EFFORT_LADDER order — which had no xhigh, so one would have
        # been appended AFTER max.
        self.assertEqual(KIMI_EFFORT_LADDER, ("none", "low", "medium", "high", "xhigh", "max"))
        caps = {"kimi-k9": {**LISTED, "efforts": ["max", "xhigh", "low", "medium", "high"]}}
        self.assertEqual(stub(KimiMixin, model="kimi-k9", _kimi_caps=caps)._kimi_reasoning_values(),
                         ["low", "medium", "high", "xhigh", "max"])


# ── 2. An effort the model does not have ─────────────────────────────────

class Coercion(unittest.TestCase):

    def test_on_flash_every_rung_is_sent_as_saved(self):
        for effort in FLASH_LADDER:
            with self.subTest(effort=effort):
                self.assertEqual(stub(KimiMixin, model=FLASH, thinking_effort=effort)
                                 ._kimi_reasoning_effort(FLASH_LADDER), effort)

    def test_on_flash_a_foreign_effort_still_lands_on_the_ladder(self):
        for saved, sent in {"minimal": "low", "off": "none", "adaptive": "max",
                            "": "max", "banana": "max"}.items():
            with self.subTest(saved=saved):
                self.assertEqual(stub(KimiMixin, model=FLASH, thinking_effort=saved)
                                 ._kimi_reasoning_effort(FLASH_LADDER), sent)

    def test_leaving_flash_medium_is_high_and_xhigh_is_max(self):
        for mid in SPARSE:
            for saved, sent in (("medium", "high"), ("xhigh", "max")):
                with self.subTest(model=mid, saved=saved):
                    host = stub(KimiMixin, model=mid, thinking_effort=saved)
                    self.assertEqual(host._kimi_reasoning_effort(host._kimi_reasoning_values()),
                                     sent)


# ── 3. The request ───────────────────────────────────────────────────────

class Wire(unittest.TestCase):

    def test_the_builder_sends_each_rung_with_the_k3_cap_and_nothing_else(self):
        self.assertEqual(KIMI_MAX_COMPLETION_TOKENS, {"kimi-k3": 131072})   # flash by prefix
        for effort in FLASH_LADDER:
            with self.subTest(effort=effort):
                params = stub(KimiMixin, model=FLASH, thinking_effort=effort,
                              thinking_enabled=effort != "none")._kimi_model_params()
                # "defaults to 131072 and can be set up to 1048576" — the same
                # sentence in this model's quickstart as in K3's; never
                # temperature (fixed at 1.0), never a thinking parameter
                self.assertEqual(params, {"max_completion_tokens": 131072,
                                          "reasoning_effort": effort})

    def test_the_real_caller_puts_medium_and_xhigh_on_the_wire(self):
        for effort in ("medium", "xhigh"):
            with self.subTest(effort=effort):
                request, sent = _sent(_host(FLASH, effort))
                self.assertEqual(sent, effort)
                self.assertEqual(request["model"], FLASH)
                self.assertEqual(request["max_completion_tokens"], 131072)
                self.assertNotIn("temperature", request)
                self.assertNotIn("thinking", request.get("extra_body") or {})

    def test_what_the_family_row_sent_for_the_same_settings(self):
        # The fault, as the three older models still (rightly) behave: the
        # same saved effort, one rung up.
        for effort, sent in (("medium", "high"), ("xhigh", "max")):
            with self.subTest(effort=effort):
                self.assertEqual(_sent(_host("kimi-k3.1-pro", effort))[1], sent)
        # ...and with the row taken away again, so does flash
        saved = KIMI_REASONING_EFFORT.pop(FLASH)
        try:
            self.assertEqual(stub(KimiMixin, model=FLASH)._kimi_reasoning_values(), SPARSE_LADDER)
            self.assertEqual(_sent(_host(FLASH, "medium"))[1], "high")
            self.assertEqual(_sent(_host(FLASH, "xhigh"))[1], "max")
        finally:
            KIMI_REASONING_EFFORT[FLASH] = saved

    def test_none_stops_the_thinking_and_every_other_rung_thinks(self):
        self.assertFalse(stub(KimiMixin, model=FLASH, thinking_effort="none")
                         ._kimi_thinking_active())
        for effort in FLASH_LADDER[1:]:
            with self.subTest(effort=effort):
                self.assertTrue(stub(KimiMixin, model=FLASH, thinking_effort=effort)
                                ._kimi_thinking_active())

    def test_reasoning_goes_back_and_images_go_in(self):
        host = stub(KimiMixin, model=FLASH)
        self.assertTrue(host._kimi_roundtrips_reasoning())      # Preserved Thinking, always on
        self.assertTrue(host._is_kimi_vision_model())
        self.assertFalse(host._kimi_thinking_toggleable())      # no `thinking` parameter


# ── 4. The editor, the title and the Model upgrade ───────────────────────

class Shown(unittest.TestCase):

    def test_the_reasoning_box_and_what_the_title_says(self):
        self.assertEqual(_host(FLASH)._model_supports_thinking(), "extended")
        for effort in FLASH_LADDER:
            with self.subTest(effort=effort):
                self.assertEqual(_host(FLASH, effort)._get_model_param_summary(),
                                 f"reasoning={effort.capitalize()}")
        # the title names what is SENT: the same saved medium on K3.1 Pro
        self.assertEqual(_host("kimi-k3.1-pro", "medium")._get_model_param_summary(),
                         "reasoning=High")
        self.assertEqual(_host("kimi-k3.1-pro", "xhigh")._get_model_param_summary(),
                         "reasoning=Max")

    def test_the_levels_the_model_upgrade_offers(self):
        host = _host(FLASH)
        self.assertEqual(host._upgrade_level_values("Moonshot", FLASH),
                         ["None", "Low", "Medium", "High", "Xhigh", "Max"])
        for mid in SPARSE:
            self.assertEqual(host._upgrade_level_values("Moonshot", mid),
                             ["None", "Low", "High", "Max"])
        # with the listing's ladder in hand, as a running app has it
        host._kimi_caps = {FLASH: dict(LISTED)}
        self.assertEqual(host._upgrade_level_values("Moonshot", FLASH),
                         ["None", "Low", "Medium", "High", "Xhigh", "Max"])
        self.assertEqual(host._upgrade_level_for("Moonshot", FLASH, "xhigh"), "Xhigh")
        self.assertEqual(host._upgrade_level_for("Moonshot", FLASH, "medium"), "Medium")

    def test_the_tool_that_writes_instructions_is_told(self):
        props = next(t for t in META_TOOLS if t["name"] == "manage_instructions")[
            "input_schema"]["properties"]
        for key in ("thinking_effort", "thinking_mode"):
            with self.subTest(field=key):
                self.assertIn("medium", props[key]["enum"])
                self.assertIn("xhigh", props[key]["enum"])
                self.assertIn(FLASH, props[key]["description"])
        self.assertIn("none", props["thinking_mode"]["enum"])


class Editor(unittest.TestCase):
    """The Instruction Editor's Reasoning box on real widgets (a withdrawn
    root): the levels it offers for each model, and what changing the model
    does to a level the new model does not have. Skips with no display."""

    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as e:
            raise unittest.SkipTest(f"no display: {e}")
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def editor(self, model, mode):
        class _W(UIMixin, KimiMixin):
            def _has_model_widgets(self):
                return True

            def _update_title(self):
                pass

            def _save_last_state(self):
                pass

            def _get_display_name(self, mid):
                return mid

        h = _W.__new__(_W)
        h.provider, h.model = "Moonshot", model
        h.temperature, h.text_verbosity, h.fast_mode = 1.0, "medium", False
        h.thinking_effort, h.thinking_mode, h.thinking_enabled = mode, mode, mode != "none"
        h.thinking_budget = 8192
        h._model_id_list = list(SPARSE) + [FLASH]
        frame = tk.Frame(self.root)
        h._model_var = tk.StringVar(value=model)
        h._thinking_var = tk.BooleanVar(value=True)
        h._thinking_strength_var = tk.StringVar(value="")
        h._thinking_mode_var = tk.StringVar(value=mode.capitalize())
        h._text_verbosity_var = tk.StringVar(value="Medium")
        h._fast_var = tk.BooleanVar(value=False)
        h._thinking_check = tk.Checkbutton(frame, text="Thinking", variable=h._thinking_var)
        h._thinking_strength_combo = ttk.Combobox(frame, textvariable=h._thinking_strength_var)
        h._thinking_mode_label = tk.Label(frame, text="Thinking")
        h._thinking_mode_combo = ttk.Combobox(frame, textvariable=h._thinking_mode_var)
        h._verbosity_label = tk.Label(frame, text="Verbosity")
        h._verbosity_combo = ttk.Combobox(frame, textvariable=h._text_verbosity_var)
        h._fast_check = tk.Checkbutton(frame, text="Fast", variable=h._fast_var)
        h._temp_label = tk.Label(frame, text="Temp")
        h._temp_spin = tk.Spinbox(frame)
        h._on_model_selected()
        return h

    @staticmethod
    def pick(h, model):
        """Choose another model in the Model box."""
        h._model_var.set(model)
        h._on_model_selected()

    @staticmethod
    def box(h):
        return list(h._thinking_mode_combo["values"]), h._thinking_mode_var.get()

    def test_the_box_offers_six_levels_on_flash_and_four_on_the_others(self):
        h = self.editor(FLASH, "medium")
        self.assertEqual(self.box(h), (["None", "Low", "Medium", "High", "Xhigh", "Max"], "Medium"))
        self.assertEqual(h._thinking_mode_label.cget("text"), "Reasoning")
        self.assertEqual((h.thinking_mode, h.thinking_effort, h.thinking_enabled),
                         ("medium", "medium", True))
        # a level box alone: no checkbox, no strength box, never a temperature
        self.assertTrue(h._thinking_mode_combo.winfo_manager())
        for hidden in (h._thinking_check, h._thinking_strength_combo, h._temp_spin, h._fast_check):
            self.assertFalse(hidden.winfo_manager())
        for mid in SPARSE:
            with self.subTest(model=mid):
                self.assertEqual(self.box(self.editor(mid, "high")),
                                 (["None", "Low", "High", "Max"], "High"))

    def test_leaving_flash_a_level_the_new_model_lacks_steps_to_the_one_sent(self):
        for mode, becomes in (("medium", "high"), ("xhigh", "max")):
            for mid in SPARSE:
                with self.subTest(mode=mode, to=mid):
                    h = self.editor(FLASH, mode)
                    self.pick(h, mid)
                    self.assertEqual(self.box(h), (["None", "Low", "High", "Max"],
                                                   becomes.capitalize()))
                    # ...and that is what a SAVE keeps and a run sends
                    self.assertEqual((h.thinking_mode, h.thinking_effort), (becomes, becomes))
                    self.assertEqual(h._kimi_model_params()["reasoning_effort"], becomes)

    def test_arriving_on_flash_keeps_the_level_and_offers_the_two_more(self):
        for mode in ("none", "low", "high", "max"):
            with self.subTest(mode=mode):
                h = self.editor("kimi-k3.1-pro", mode)
                self.pick(h, FLASH)
                self.assertEqual(self.box(h), (["None", "Low", "Medium", "High", "Xhigh", "Max"],
                                               mode.capitalize()))
                self.assertEqual(h.thinking_effort, mode)
        h = self.editor(FLASH, "none")
        self.assertFalse(h.thinking_enabled)                  # None is the off switch here too
        self.assertFalse(h._temp_spin.winfo_manager())

    def test_picking_each_of_the_two_new_levels(self):
        h = self.editor(FLASH, "high")
        for label in ("Medium", "Xhigh"):
            with self.subTest(level=label):
                h._thinking_mode_var.set(label)
                h._on_thinking_mode_changed()
                self.assertEqual((h.thinking_mode, h.thinking_effort, h.thinking_enabled),
                                 (label.lower(), label.lower(), True))
                self.assertEqual(h._kimi_model_params()["reasoning_effort"], label.lower())
                self.assertEqual(h._get_model_param_summary(), f"reasoning={label}")


# ── 5. The picker and the offline list ───────────────────────────────────

class Offered(unittest.TestCase):
    # The seven ids /v1/models served on 2026-12-31
    LIVE = ["kimi-k2.6", "kimi-k2.7-code", "kimi-k2.7-code-highspeed",
            "kimi-k3", "kimi-k3.1-pro", "kimi-k3.1-pro-highspeed", FLASH]

    def _fetched(self):
        k3 = {"supports_image_in": True, "supports_video_in": True, "supports_reasoning": True,
              "context_length": 1048576, "supports_thinking_type": "only",
              "reasoning_efforts": {"default_effort": "max", "support": True,
                                    "valid_efforts": ["low", "high", "max"]}}
        k2 = {"supports_image_in": True, "supports_video_in": True, "supports_reasoning": True,
              "context_length": 262144}
        data = [SimpleNamespace(id=mid, **(k3 if mid.startswith("kimi-k3") else k2))
                for mid in self.LIVE]
        host = stub(KimiMixin, kimi_client=SimpleNamespace(
            models=SimpleNamespace(list=lambda: SimpleNamespace(data=data))))
        return host, host._fetch_kimi_models()

    def test_the_picker_offers_four_and_the_offline_list_is_those_four(self):
        host, picker = self._fetched()
        self.assertEqual(picker, ["kimi-k3", "kimi-k3.1-pro", "kimi-k3.1-pro-highspeed", FLASH])
        self.assertEqual(set(KIMI_FALLBACK_MODELS), set(picker))
        self.assertEqual(len(KIMI_FALLBACK_MODELS), 4)
        # the K2 line is still served, still hidden
        self.assertEqual(host._served_model_ids["Moonshot"], set(self.LIVE))

    def test_the_default_did_not_move(self):
        self.assertEqual(KIMI_DEFAULT_MODEL, "kimi-k3.1-pro")
        self.assertEqual(KIMI_FALLBACK_MODELS[0], KIMI_DEFAULT_MODEL)

    def test_the_listing_is_kept_and_overruled(self):
        host, _picker = self._fetched()
        self.assertEqual(host._kimi_caps[FLASH], LISTED)
        self.assertEqual(host._kimi_reasoning_values(FLASH), FLASH_LADDER)
        self.assertEqual(host._kimi_reasoning_values("kimi-k3"), SPARSE_LADDER)
        self.assertIsNone(host._kimi_reasoning_values("kimi-k2.7-code"))


# ── 6. What its calls cost ───────────────────────────────────────────────

class Cost(unittest.TestCase):
    """The usage three live calls returned on 2026-12-31, through the real
    caller: a 35,250-token prompt nobody had sent before (written to the
    cache), the same request again (read from it), and a short prompt with a
    long reply."""

    def usage(self, **fields):
        details = fields.pop("details", None)
        if details is not None:
            fields["prompt_tokens_details"] = SimpleNamespace(**details)
        return stub(_Host, provider="Moonshot", model=FLASH)._kimi_usage_dict(
            SimpleNamespace(**fields))

    def test_a_write_is_billed_at_the_input_rate(self):
        d = self.usage(prompt_tokens=35250, completion_tokens=24,
                       details={"cache_write_tokens": 35072})
        self.assertEqual((d["input_tokens"], d["cache_creation_input_tokens"], d["output_tokens"]),
                         (178, 35072, 24))
        self.assertNotIn("cache_read_input_tokens", d)
        self.assertAlmostEqual(d["cost_usd"], (178 * 0.30 + 35072 * 0.30 + 24 * 1.20) / 1e6,
                               delta=1e-12)
        self.assertAlmostEqual(d["cost_usd"], 0.0106038, places=7)

    def test_a_hit_is_billed_at_a_fiftieth_of_it(self):
        # The live shape names the hit twice — flat, and in the details
        # beside a cache_write_tokens of 0. It is counted once.
        d = self.usage(prompt_tokens=35250, completion_tokens=23, cached_tokens=35072,
                       details={"cached_tokens": 35072, "cache_write_tokens": 0})
        self.assertEqual((d["input_tokens"], d["cache_read_input_tokens"], d["output_tokens"]),
                         (178, 35072, 23))
        self.assertNotIn("cache_creation_input_tokens", d)
        self.assertEqual(d["input_tokens"] + d["cache_read_input_tokens"], 35250)
        self.assertAlmostEqual(d["cost_usd"], (178 * 0.30 + 35072 * 0.006 + 23 * 1.20) / 1e6,
                               delta=1e-12)
        self.assertAlmostEqual(d["cost_usd"], 0.000291432, places=9)
        # the same request cost 36 times as much the first time
        self.assertGreater(0.0106038 / d["cost_usd"], 36)

    def test_reasoning_and_answer_are_one_output_figure(self):
        # completion_tokens holds the reasoning tokens (12 of these 8,027)
        d = self.usage(prompt_tokens=150, completion_tokens=8027,
                       details={"cache_write_tokens": 0})
        self.assertEqual(d, {"input_tokens": 150, "output_tokens": 8027,
                             "cost_usd": d["cost_usd"]})
        self.assertAlmostEqual(d["cost_usd"], (150 * 0.30 + 8027 * 1.20) / 1e6, delta=1e-12)

    def test_the_three_rows_are_the_cards(self):
        # $0.30 / $1.20, cached input $0.006, 5m writes $0.30 — re-read from
        # the pricing page on 2026-12-31, unchanged since 2026-12-27
        self.assertEqual(KIMI_PRICING[FLASH], (0.30, 1.20))
        self.assertEqual(KIMI_CACHE_HIT_PRICING[FLASH], 0.006)
        self.assertEqual(KIMI_CACHE_WRITE_PRICING[FLASH], 0.30)


# ── 7. What Moonshot took from the account ───────────────────────────────

class Charged(unittest.TestCase):
    """The first time a Kimi cost was checked against the money and not the
    card. Moonshot reports no cost per call, but its balance endpoint has
    five decimals; it was read before and after thirteen live calls of
    2026-12-31 — on each model a prompt nobody had sent (a cache write), the
    same request again (a hit) and a short prompt with a long reply. The
    balance moves in batches, so the calls are checked as the two batches
    they posted in. Each tuple is a call's raw usage:
    (prompt_tokens, completion_tokens, cached_tokens, cache_write_tokens)."""

    BATCHES = (
        # the balance fell by, and the calls it was for
        (0.02085, {FLASH: [(35250, 24, 0, 35072), (35250, 23, 35072, 0),
                           (150, 8027, 0, 0), (35250, 23, 35072, 0)]}),
        (0.12244, {"kimi-k3.1-pro": [(5991, 32, 0, 5888), (5991, 28, 5888, 0),
                                     (140, 1235, 0, 0)],
                   "kimi-k3": [(5995, 34, 0, 5888), (5995, 24, 5888, 0),
                               (144, 1488, 0, 0)],
                   "kimi-k3.1-pro-highspeed": [(5994, 26, 0, 5888), (5994, 21, 5888, 0),
                                               (143, 1255, 0, 0)]}),
    )

    @staticmethod
    def priced(calls):
        """Each call's usage as MyAgent's own reader makes it, with its model."""
        out = []
        for model, usages in calls.items():
            host = stub(_Host, provider="Moonshot", model=model)
            for prompt, completion, cached, written in usages:
                details = {"cache_write_tokens": written}
                if cached:
                    details["cached_tokens"] = cached
                out.append((model, host._kimi_usage_dict(SimpleNamespace(
                    prompt_tokens=prompt, completion_tokens=completion,
                    prompt_tokens_details=SimpleNamespace(**details)))))
        return out

    def test_what_myagent_computes_is_what_was_charged(self):
        # MyAgent's figure keeps the fraction Moonshot cuts off: it is never
        # under the charge and, over these batches, under four units of
        # $0.00001 above it.
        for fell, calls in self.BATCHES:
            with self.subTest(fell=fell):
                computed = sum(usage["cost_usd"] for _model, usage in self.priced(calls))
                self.assertGreaterEqual(computed, fell)
                self.assertLess(computed - fell, 0.00004)
        self.assertAlmostEqual(sum(u["cost_usd"] for _m, u in self.priced(self.BATCHES[0][1])),
                               0.020864064, places=9)
        self.assertAlmostEqual(sum(u["cost_usd"] for _m, u in self.priced(self.BATCHES[1][1])),
                               0.1224796, places=9)

    def test_the_charge_is_each_models_tokens_of_each_kind_cut_off(self):
        # ...and the charge itself, to the unit: per model and per kind of
        # token, summed over the batch, cut off at $0.00001. The hand-run live
        # check prints this figure for its own calls.
        from tests import check_kimi_models_live as live
        for fell, calls in self.BATCHES:
            with self.subTest(fell=fell):
                self.assertAlmostEqual(live.expected_fall(self.priced(calls)), fell, places=9)

    def test_no_simpler_rule_gives_the_second_batch(self):
        # Nine calls on three models: cutting off each CALL gives 12,245
        # units and each MODEL's total 12,246; the balance fell by 12,244.
        priced = self.priced(self.BATCHES[1][1])
        per_call = sum(int(usage["cost_usd"] * 1e5 + 1e-9) for _model, usage in priced)
        self.assertEqual(per_call, 12245)
        by_model = {}
        for model, usage in priced:
            by_model[model] = by_model.get(model, 0.0) + usage["cost_usd"]
        self.assertEqual(sum(int(total * 1e5 + 1e-9) for total in by_model.values()), 12246)
        from tests import check_kimi_models_live as live
        self.assertEqual(round(live.expected_fall(priced) * 1e5), 12244)

    def test_a_fall_worked_out_before_it_happened(self):
        # A headless run made later that morning: two calls on flash — 2,956
        # prompt tokens of which 2,816 were written, then 3,085 of which
        # 2,816 were read and 256 written. The rule said 112 units before the
        # balance moved, where each call cut off gives 113; ten minutes on it
        # fell by $0.00112.
        priced = self.priced({FLASH: [(2956, 95, 0, 2816), (3085, 31, 2816, 256)]})
        self.assertAlmostEqual(sum(usage["cost_usd"] for _model, usage in priced),
                               0.001135596, places=9)
        self.assertEqual(sum(int(usage["cost_usd"] * 1e5 + 1e-9) for _model, usage in priced), 113)
        from tests import check_kimi_models_live as live
        self.assertEqual(round(live.expected_fall(priced) * 1e5), 112)

    def test_every_rate_of_every_model_is_in_those_batches(self):
        # Sixteen rates — four models, four kinds of token — and each was
        # billed at least once: a wrong one would have moved a total by tens
        # of units, not by none.
        seen = set()
        for _fell, calls in self.BATCHES:
            for model, usage in self.priced(calls):
                seen |= {(model, key) for key in ("input_tokens", "output_tokens",
                                                  "cache_read_input_tokens",
                                                  "cache_creation_input_tokens")
                         if usage.get(key)}
        self.assertEqual(len(seen), 16)
        self.assertEqual({model for model, _key in seen}, set(KIMI_PRICING))


if __name__ == "__main__":
    unittest.main()
