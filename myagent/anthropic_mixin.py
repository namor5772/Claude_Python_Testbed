import time

import anthropic

from myagent.constants import (
    ANTHROPIC_MAX_OUTPUT_TOKENS, ANTHROPIC_MAX_OUTPUT_DEFAULT,
    ANTHROPIC_THINKING_BINDING_BETA, ANTHROPIC_THINKING_BLOCK_BINDING,
    ANTHROPIC_SERVER_FALLBACK_BETA, ANTHROPIC_SERVER_FALLBACKS,
    ANTHROPIC_FAST_MODE_BETA,
)
from myagent.helpers import (parse_output_cap, parse_overflow_counts, strip_old_images,
                             strip_pre_fallback_blocks, strip_thinking_blocks,
                             trim_history_for_context)
from myagent.retry_util import (connection_error_backoff, rate_limit_backoff,
                                server_error_backoff)
from myagent.pane_notes import PaneNotesMixin


_CACHE_CONTROL = {"type": "ephemeral"}
# Betas every Anthropic call carries (server-side web search + code execution,
# and the Files API for the code-execution file outputs). The Fable/Mythos
# class appends its own two — see _anthropic_fable_features.
_BASE_BETAS = ["web-search-2025-03-05", "code-execution-2025-08-25", "files-api-2025-04-14"]


class AnthropicMixin(PaneNotesMixin):

    @staticmethod
    def _anthropic_cache_system(system_text, tail=""):
        """System prompt as a single cached text block.

        Anthropic builds the cache prefix in the order tools → system →
        messages, and a breakpoint caches EVERYTHING before it — so this one
        marker covers the whole static header: every tool schema (the full
        TOOLS/FILE/DESKTOP/BROWSER/MCP/mail catalog) plus the built system
        prompt. Written once at 1.25x, read at 0.10x on every later turn.

        An empty prompt stays a bare string: a text block with "" is a 400.

        `tail` (2026-11-29) is the part of the prompt that is this run's
        alone — what the run remembers (memory_mixin) — sent as a second
        block AFTER the marked one. It states the time and changes with
        every run, so inside the marked block it would make each run write
        the whole header to the cache again; behind it, the next run still
        reads the tools and the shared prompt at 0.10x. Within the run the
        rolling message markers cover it like the rest.
        """
        if not system_text:
            return [{"type": "text", "text": tail}] if tail else system_text
        blocks = [{"type": "text", "text": system_text, "cache_control": dict(_CACHE_CONTROL)}]
        if tail:
            blocks.append({"type": "text", "text": tail})
        return blocks

    def _anthropic_system(self):
        """The `system` parameter of a call: the run's prompt, with what the
        run remembers split off behind the cache marker (see
        _anthropic_cache_system). memory_mixin appends that block to the
        frozen prompt for every provider and keeps it in `_run_memory_block`;
        a prompt that does not end with it is sent whole, as ever."""
        text = self._build_system_prompt()
        tail = getattr(self, "_run_memory_block", None) or ""
        if tail and text.endswith(tail) and len(text) > len(tail):
            # The head exactly as it was frozen — the text a run without a
            # memory sends for the same prompt — less the blank line between.
            return self._anthropic_cache_system(text[:-len(tail)].removesuffix("\n\n"), tail)
        return self._anthropic_cache_system(text)

    @staticmethod
    def _anthropic_cache_messages(messages, max_breakpoints=2):
        """Copy `messages` with rolling cache breakpoints on the newest turns.

        Two rolling markers (plus the static system one) stay under Anthropic's
        4-breakpoint ceiling. Turn N writes a cache ending at its last message;
        turn N+1 matches that prefix and reads it at 0.10x, then writes its own.
        The second, older marker is the safety net — if the newest write hasn't
        landed or has aged past the 5-minute TTL, the previous turn's prefix is
        still a hit instead of a full-price re-read of the whole conversation.

        NEVER mutates history: only the messages that receive a breakpoint are
        shallow-copied. `messages` stays the plain list stream_worker appends to
        and that the context-overflow handler trims in place — and because the
        caller rebuilds this per attempt, a trim is reflected on the retry.

        Assistant turns hold SDK block objects (streaming_mixin appends
        `final_message.content` verbatim), not dicts, so they are skipped; the
        eligible messages are the user turns carrying tool_result dicts, which
        are the natural turn boundaries anyway.
        """
        wire = list(messages)
        placed = 0
        for i in range(len(wire) - 1, -1, -1):
            if placed >= max_breakpoints:
                break
            msg = wire[i]
            if not isinstance(msg, dict):
                continue
            content = msg.get("content")
            if isinstance(content, str):
                if not content:
                    continue
                blocks = [{"type": "text", "text": content,
                           "cache_control": dict(_CACHE_CONTROL)}]
            elif isinstance(content, list) and content and isinstance(content[-1], dict):
                blocks = list(content)
                blocks[-1] = {**blocks[-1], "cache_control": dict(_CACHE_CONTROL)}
            else:
                continue
            wire[i] = {**msg, "content": blocks}
            placed += 1
        return wire

    def _anthropic_server_tools(self):
        """The Anthropic server-side tool declarations for the current model —
        (tools, extra_betas). Since 2026-09-25 the default is the CURRENT
        triple: web_search_20260209 + web_fetch_20260209 (dynamic filtering,
        no beta) and code_execution_20260521 — which also makes code
        execution FREE (no container-hour billing while a 20260209 web tool
        is declared, per the pricing page) and adds a real web-fetch
        capability Anthropic runs never had. Probed live 2026-09-25: every
        served model accepts the triple — Fable/Mythos 5 and 5.1, Opus 5.5 /
        5 / 4.5, Sonnet 5 / 4.5 — EXCEPT Haiku 4.5, whose 400 says it "does
        not support programmatic tool calling" (what the 20260209 filtering
        runs on); Haiku 4.5 keeps the older web pair (web_fetch_20250910
        under its beta) with the new code-execution type, also probed.
        Haiku 5.5 (2026-10-08) takes the triple like every other current
        model, so the fallback is gated to Haiku BELOW 5. A future
        model rejecting the triple is learned off per session by the
        BadRequest rung in _stream_anthropic_call ("server_tools_20260209"
        in _anthropic_unsupported) and retried on the fallback set. The
        definitions cost ~6.4K input tokens against the old pair's ~4K,
        absorbed by the prompt cache after the first call."""
        # Haiku BELOW 5 only: Haiku 5.5 accepts the triple (probed live
        # 2026-10-08 — HTTP 200 with the ~6.5K tokens of definitions;
        # its capability tree lists web_search + code_execution), so the
        # rule is version-parsed rather than the family prefix it was.
        haiku = self._parse_claude_major_minor(self.model or "", ("claude-haiku-",))
        fallback = (haiku is not None and haiku < (5, 0)) or (
            "server_tools_20260209" in getattr(self, "_anthropic_unsupported", set()))
        if fallback:
            return ([{"type": "web_search_20250305", "name": "web_search"},
                     {"type": "web_fetch_20250910", "name": "web_fetch"},
                     {"type": "code_execution_20260521", "name": "code_execution"}],
                    ["web-fetch-2025-09-10"])
        return ([{"type": "web_search_20260209", "name": "web_search"},
                 {"type": "web_fetch_20260209", "name": "web_fetch"},
                 {"type": "code_execution_20260521", "name": "code_execution"}],
                [])

    def _anthropic_fable_features(self):
        """The always-on class's request surface for this call — Fable /
        Mythos, and Claude Opus 5.5+ since 2026-09-23 (it carries preserved
        thinking and the refusal fallbacks too; both accepted live that day)
        — the thinking binding ALONE for Haiku 5.5+ (2026-10-08) — or None
        for every other model: the beta headers to add plus the
        `thinking.block_binding` and `fallbacks` values to send (constants.py
        explains both), minus any surface this session has already seen the
        API reject — `_anthropic_unsupported`, filled by the BadRequest rungs
        in _stream_anthropic_call, so an org that isn't enrolled in a beta
        learns once and stops sending it. Also drives the Debug payload dump
        (_payload_for_display), so the dump shows what is really sent."""
        always_on = self._is_anthropic_always_on_thinking()
        # Sonnet 5.5+ (2026-11-02 in MyAgent; probed 2026-10-14 for SelfBot)
        # takes both surfaces: the binding beside adaptive thinking (refused
        # beside between_tools — the same adaptive-branch rule as Haiku's)
        # and `fallbacks: "default"` beside either shape (a model list is
        # refused there).
        sonnet55 = self._is_anthropic_sonnet_55()
        # Haiku 5.5+ (2026-10-08) runs the preserved-thinking check too —
        # the binding is accepted beside adaptive thinking and refused
        # beside a disable ('thinking.disabled.block_binding: Extra inputs
        # are not permitted'), which is why the builder adds it in the
        # adaptive branch only — but it has NO server-side fallback: a
        # fallbacks list is a 400 and "default" is accepted and does
        # nothing (the migration guide says not to send it). Probed live.
        if not (always_on or sonnet55 or self._is_anthropic_haiku_5()):
            return None
        unsupported = getattr(self, "_anthropic_unsupported", set())
        features = {"betas": [], "block_binding": None, "fallbacks": None}
        if "block_binding" not in unsupported:
            features["betas"].append(ANTHROPIC_THINKING_BINDING_BETA)
            features["block_binding"] = dict(ANTHROPIC_THINKING_BLOCK_BINDING)
        if (always_on or sonnet55) and "fallbacks" not in unsupported:
            features["betas"].append(ANTHROPIC_SERVER_FALLBACK_BETA)
            features["fallbacks"] = ANTHROPIC_SERVER_FALLBACKS
        return features

    @staticmethod
    def _refusal_note(stop_details, fallbacks_requested=False):
        """The ⚠ line for a stop_reason="refusal" response. `stop_details` is
        whatever rode on the final message_delta — a plain dict on anthropic
        0.84.0 (the field isn't typed there, so the SDK's snapshot never copies
        it and _stream_anthropic_call captures it off the event), an object on
        newer SDKs, or None (the API may omit it even on a refusal — branch on
        stop_reason, never on this)."""
        def field(name):
            if isinstance(stop_details, dict):
                return stop_details.get(name)
            return getattr(stop_details, name, None) if stop_details is not None else None
        category = field("category")
        explanation = field("explanation")
        recommended = field("recommended_model")
        note = "⚠ The model declined this request (stop_reason=refusal"
        if category:
            note += f", category={category}"
        note += ")"
        if explanation:
            note += f": {explanation}"
        note += "\n  Any partial output above is incomplete."
        if fallbacks_requested:
            note += " A server-side fallback was requested but no fallback model served it"
            if recommended:
                note += f" — the API suggests retrying directly on {recommended}"
            note += "."
        note += " Rephrase the task or switch this instruction to claude-opus-5.\n"
        return note

    @staticmethod
    def _anthropic_output_cap_for(model_id):
        """The family table's output ceiling for an Anthropic id — the longest
        matching prefix of ANTHROPIC_MAX_OUTPUT_TOKENS, so a dated snapshot
        rides with its family — and ANTHROPIC_MAX_OUTPUT_DEFAULT for an id no
        row names (the 400 rung in _stream_anthropic_call corrects a guess
        the API refuses)."""
        best = None
        for prefix, cap in ANTHROPIC_MAX_OUTPUT_TOKENS:
            if (model_id or "").startswith(prefix) and (best is None or len(prefix) > len(best[0])):
                best = (prefix, cap)
        return best[1] if best else ANTHROPIC_MAX_OUTPUT_DEFAULT

    def _anthropic_output_cap(self, model=None):
        """The output ceiling an Anthropic call sends as `max_tokens` — the
        model's OWN maximum, thinking on or off: the startup listing's
        `max_tokens` for the id (`_anthropic_output_caps`, filled by
        _fetch_available_models and by a 400 naming a lower ceiling), else
        the family table. Nothing else bounds adaptive thinking, so a smaller
        figure cut a long reasoning phase off, billed and lost — see
        ANTHROPIC_MAX_OUTPUT_TOKENS in constants.py. The Debug dump reads the
        same helper, so it cannot drift from the wire."""
        model = model or self.model
        caps = getattr(self, "_anthropic_output_caps", None) or {}
        cap = caps.get(model)
        if isinstance(cap, int) and not isinstance(cap, bool) and cap > 0:
            return cap
        return self._anthropic_output_cap_for(model)

    @staticmethod
    def _thinking_drop_why(reasons):
        """Why the API dropped replayed thinking blocks, from the reasons its
        `input_transformations` gave, in plain words for the Activity line:
        model_binding_mismatch — they were written by another model (the one
        the run started on before a Model upgrade, or a refusal fallback's),
        and only the model that wrote a block reads it; prefix_binding_mismatch
        — earlier history changed since they were written (the overflow trim);
        anything else as given."""
        words = {
            "model_binding_mismatch": ("they were written by another model (the one this "
                                       "run started on, before the upgrade, or a refusal "
                                       "fallback's), which this model cannot read"),
            "prefix_binding_mismatch": "earlier history changed since they were written",
        }
        return "; ".join(words.get(r, f"reason: {r}") for r in reasons)

    def _stream_anthropic_call(self, messages, max_retries, label_emitted):
        """Execute one Anthropic API call with streaming and retry logic.
        Returns (stop_reason, content_blocks, full_text, had_thinking, label_emitted, usage)."""
        full_text = ""
        had_thinking = False

        tools = self._get_tools()
        # Add Anthropic server-side tools (current triple, or Haiku's
        # fallback set — see _anthropic_server_tools)
        server_tools, server_betas = self._anthropic_server_tools()
        tools.extend(server_tools)
        api_kwargs = {
            "model": self.model,
            "system": self._anthropic_system(),
            "messages": messages,  # replaced per attempt with the breakpointed copy
            "tools": tools,
        }
        # The model's own output ceiling, thinking on or off (the listing's
        # max_tokens, the family table, or a ceiling a 400 taught — see
        # _anthropic_output_cap): adaptive thinking is bounded by nothing
        # else, so a smaller figure cut a long reasoning phase off, billed and
        # lost (constants.py, ANTHROPIC_MAX_OUTPUT_TOKENS).
        api_kwargs["max_tokens"] = self._anthropic_output_cap()
        # Fable/Mythos — and Opus 5.5+, and Sonnet 5.6+ since 2026-12-22 —
        # thinking is always on (an explicit
        # disable is HTTP 400), so a stale thinking_mode of "off" — possible
        # via headless state restore, which skips the UI coercion — still
        # takes the thinking branch and is sent as plain adaptive.
        always_on = self._is_anthropic_always_on_thinking()
        # Fable 5.1's preserved-thinking binding + server-side refusal fallbacks
        # (None outside the always-on class; constants.py explains both).
        fable = self._anthropic_fable_features()
        if self.thinking_enabled or always_on:
            support = self._model_supports_thinking()
            if support == "adaptive":
                # display="summarized" restores readable thinking text on Fable /
                # Opus 4.7+ (their default became "omitted" — empty thinking deltas,
                # which would leave the Show Thinking pane blank). Accepted as a
                # no-op on Opus/Sonnet 4.6, which already summarize by default.
                # On Fable 5.1 "summarized" also carries its between-tool-call
                # progress notes (the `display: "updates"` subset), so long tool
                # chains keep narrating in the pane.
                api_kwargs["thinking"] = {"type": "adaptive", "display": "summarized"}
                if fable and fable["block_binding"]:
                    # A nested key the SDK doesn't type passes through its
                    # TypedDict transform untouched (probed on anthropic 0.84.0).
                    api_kwargs["thinking"]["block_binding"] = fable["block_binding"]
                if self.thinking_mode not in ("off", "adaptive"):
                    api_kwargs["output_config"] = {"effort": self.thinking_mode}
            elif support == "manual":
                api_kwargs["thinking"] = {"type": "enabled", "budget_tokens": self.thinking_budget}
        else:
            # Opus 5+, Sonnet 5+ and Haiku 5.5+ run ADAPTIVE thinking when the
            # param is omitted (a silent change from 4.x-era models, which ran
            # thinking-off on omission) — "Off" must be an explicit disable
            # there, or the model silently thinks, billed, with the Show
            # Thinking pane dark. Explicit
            # disabled is accepted on the whole 4.6+/5 Sonnet-Opus range
            # (Opus 5 and Haiku 5.5 only at effort ≤ high — satisfied, as "Off"
            # sends no effort); the always-on Fable/Mythos models (where it is HTTP
            # 400) never reach this branch.
            if self._anthropic_thinking_on_by_default():
                # Sonnet 5.5 refuses the explicit disable; its off switch is
                # a bare between_tools (display or the binding beside it is
                # a 400) with no effort — "Off" never sends one, and
                # between_tools takes high or below only (2026-11-02; see
                # _is_anthropic_sonnet_55, which has the probe). 5.5 ALONE:
                # Sonnet 5.6 refuses between_tools as well and is always-on,
                # so it never reaches this branch (2026-12-22).
                api_kwargs["thinking"] = ({"type": "between_tools"}
                                          if self._is_anthropic_sonnet_55()
                                          else {"type": "disabled"})
            if fable and fable["block_binding"]:
                # The binding rides only beside adaptive thinking (Haiku 5.5
                # refuses it beside a disable: thinking.disabled.block_binding
                # Extra inputs are not permitted), and this branch sends no
                # binding field, so its beta header stays home too.
                fable["block_binding"] = None
                fable["betas"] = [b for b in fable["betas"]
                                  if b != ANTHROPIC_THINKING_BINDING_BETA]
            # Opus 4.7+, Sonnet 5+, and Fable/Mythos 5 removed temperature/top_p/
            # top_k — sending temperature returns a 400. Skip it for those models
            # (parsed by version) and for any model that rejected it earlier this
            # session (reactive cache below).
            if not self._anthropic_rejects_temperature() and self.model not in self._anthropic_no_temperature:
                api_kwargs["temperature"] = self.temperature
        if fable and fable["fallbacks"]:
            # `fallbacks` is not a typed parameter in anthropic 0.84.0 (a typed
            # kwarg would raise) — extra_body merges it into the JSON body as-is.
            api_kwargs["extra_body"] = {"fallbacks": fable["fallbacks"]}
        # Fast mode (Fable 5.2 / Opus 5.5 GA, Opus 5 preview — see
        # constants.py): the Fast checkbox sends speed="fast" under the beta
        # header the preview tier still needs (tolerated by the GA ones —
        # probed on Fable 5.2 on 2026-11-10) — `speed` IS typed in anthropic
        # 0.84.0, unlike `fallbacks`. Two refusal shapes, two rungs below: a
        # 400 naming speed / fast-mode (a model the version gate over-admitted
        # — Opus 4.8 answers so since its 2026-11-30 removal, and has been
        # below the gate since 2026-12-04) learns the surface off,
        # and a fast-mode 429 drops the call to standard speed — with an org
        # or usage tier without access (fast limit of ZERO, a 429 that no
        # backoff unblocks) learning it off for the session. Fast and standard
        # prefixes do NOT share a prompt cache, so a mid-session learn-off
        # costs one cache rebuild — accepted, it fires at most once per
        # session.
        fast_requested = self._anthropic_fast_active()
        if fast_requested:
            api_kwargs["speed"] = "fast"
        betas = (_BASE_BETAS + server_betas + (fable["betas"] if fable else [])
                 + ([ANTHROPIC_FAST_MODE_BETA] if fast_requested else []))
        stripped_thinking = False  # one-shot guard for the signature-400 rung below

        for attempt in range(max_retries):
            # Rebuilt every attempt, not once before the loop: the retry paths
            # below mutate `messages` in place (the context-overflow trim), so
            # the wire copy has to be re-derived or the retry would resend the
            # pre-trim history — and the rolling breakpoints need to sit on the
            # post-trim tail anyway.
            api_kwargs["messages"] = self._anthropic_cache_messages(messages)
            try:
                with self.client.beta.messages.stream(betas=betas, **api_kwargs) as stream:
                    in_thinking = False
                    stop_details = None
                    for event in stream:
                        if self.stop_requested:
                            break
                        if event.type == "content_block_start":
                            block = event.content_block
                            if hasattr(block, "type") and block.type == "thinking":
                                in_thinking = True
                                had_thinking = True
                                self.queue.put({"type": "thinking_start"})
                            elif hasattr(block, "type") and block.type == "text":
                                if had_thinking and in_thinking:
                                    self.queue.put({"type": "thinking_end"})
                                    in_thinking = False
                                if not label_emitted:
                                    self.queue.put({"type": "label"})
                                    label_emitted = True
                            elif hasattr(block, "type") and block.type == "server_tool_use":
                                tool_name = getattr(block, "name", "")
                                if tool_name == "web_search":
                                    self._tool_info("Searching the web...\n")
                                elif tool_name == "web_fetch":
                                    self._tool_info("Fetching a web page...\n")
                                elif tool_name == "code_execution":
                                    self._tool_info("Running code execution...\n")
                            elif hasattr(block, "type") and block.type in (
                                    "code_execution_tool_result", "bash_code_execution_tool_result",
                                    "web_search_tool_result", "web_fetch_tool_result"):
                                pass  # Results extracted from final_message post-stream
                        elif event.type == "content_block_delta":
                            delta = event.delta
                            if hasattr(delta, "type") and delta.type == "thinking_delta":
                                self.queue.put({"type": "thinking_delta", "content": delta.thinking})
                            elif hasattr(delta, "type") and delta.type == "text_delta":
                                full_text += delta.text
                                self.queue.put({"type": "text_delta", "content": delta.text})
                        elif event.type == "content_block_stop":
                            if in_thinking:
                                self.queue.put({"type": "thinking_end"})
                                in_thinking = False
                        elif event.type == "message_delta":
                            # stop_details (the refusal category/explanation)
                            # rides on the delta; anthropic 0.84.0's snapshot
                            # copies only stop_reason/stop_sequence, so read
                            # it off the event (a raw dict there, untyped).
                            stop_details = getattr(event.delta, "stop_details", None) or stop_details
                    if self.stop_requested:
                        # Stream interrupted by user — synthesize a stop result
                        return "end_turn", [{"type": "text", "text": full_text}], full_text, had_thinking, label_emitted, None
                    try:
                        final_message = stream.get_final_message()
                    except Exception:
                        # Stream may be incomplete — synthesize a stop result
                        return "end_turn", [{"type": "text", "text": full_text}], full_text, had_thinking, label_emitted, None
                # Extract code execution file outputs from final message
                # (file IDs are only available after streaming completes)
                for block in final_message.content:
                    if getattr(block, "type", None) in ("code_execution_tool_result",
                                                          "bash_code_execution_tool_result"):
                        content = getattr(block, "content", None)
                        items = content if isinstance(content, list) else [content] if content else []
                        for item in items:
                            itype = getattr(item, "type", None)
                            if itype in ("code_execution_result", "bash_code_execution_result"):
                                stdout = getattr(item, "stdout", "")
                                if stdout:
                                    self._tool_info(stdout + "\n")
                                for sub in getattr(item, "content", []) or []:
                                    sub_type = getattr(sub, "type", None) or ""
                                    fid = getattr(sub, "file_id", "")
                                    if fid and ("output" in sub_type or sub_type == "file"):
                                        self.queue.put({"type": "ci_image", "url": "", "file_id": fid})
                            elif itype and ("output" in itype or itype == "file"):
                                fid = getattr(item, "file_id", "")
                                if fid:
                                    self.queue.put({"type": "ci_image", "url": "", "file_id": fid})
                break  # success
            except anthropic.RateLimitError as e:
                # Fast mode has its OWN rate limit, and its 429 must not ride
                # the backoff: an org outside the research preview has a fast
                # limit of ZERO ("rate limit of 0 fast mode input tokens per
                # minute", probed live 2026-09-24 — a 429, not a 400, so the
                # BadRequest rung never sees it), which no amount of waiting
                # unblocks. Limit-of-0 learns the surface off for the session;
                # a genuine fast-capacity 429 drops just this call to standard
                # speed (the docs' own fallback pattern — standard capacity is
                # a separate pool, so the retry needs no sleep). Either way a
                # standard-served call bills standard: pricing follows
                # usage.speed, not the checkbox.
                rl_msg = (getattr(e, "message", "") or str(e)).lower()
                if "fast mode" in rl_msg and "speed" in api_kwargs:
                    if "limit of 0" in rl_msg:
                        self._anthropic_unsupported.add("speed")
                        note = ("⚠ Fast mode is not enabled for this API key on this "
                                "model (its fast-mode rate limit is 0 — Opus 5 "
                                "is a research preview needing access, and the "
                                "Evaluation usage tier has no fast limit on any model; "
                                "claude.com/fast-mode) — running at standard speed and "
                                "standard rates for the rest of the session.\n")
                    else:
                        note = ("⚠ Fast mode is rate-limited right now — this call "
                                "runs at standard speed and bills standard rates.\n")
                    del api_kwargs["speed"]
                    betas = [b for b in betas if b != ANTHROPIC_FAST_MODE_BETA]
                    fast_requested = False
                    self._warn(note)
                    full_text = ""
                    continue
                if attempt < max_retries - 1:
                    wait = rate_limit_backoff(attempt)
                    self._tool_info(
                        f"Rate limited — retrying in {wait}s (attempt {attempt + 1}/{max_retries})...\n")
                    time.sleep(wait)
                    full_text = ""
                else:
                    raise
            except anthropic.BadRequestError as e:
                # Opus 4.7+ reject temperature/top_p/top_k with HTTP 400. Strip
                # temperature, cache the model so later calls skip it upfront, and
                # retry. Mirrors the OpenAI temperature-rejection fallback. (Caught
                # before APIStatusError since BadRequestError is a subclass of it.)
                msg = (getattr(e, "message", "") or str(e)).lower()
                if "temperature" in msg and "temperature" in api_kwargs:
                    del api_kwargs["temperature"]
                    self._anthropic_no_temperature.add(self.model)
                    self._tool_info("Model does not support temperature — retrying without it...\n")
                    full_text = ""
                    continue
                # Fast mode refused (a model without fast mode — Opus 4.7
                # rejects speed="fast" outright, Opus 4.8 does since 2026-11-30
                # — or an org without access; an unrecognised beta 400 names
                # the fast-mode flag): learn once for the session, drop it,
                # retry at standard speed. A WARNING, not tool_info: the run
                # the user priced at fast rates now bills at standard ones.
                if ("speed" in msg or "fast-mode" in msg) and "speed" in api_kwargs:
                    self._anthropic_unsupported.add("speed")
                    del api_kwargs["speed"]
                    betas = [b for b in betas if b != ANTHROPIC_FAST_MODE_BETA]
                    fast_requested = False
                    self._warn(
                        "⚠ Fast mode is not available here (this model has no fast "
                        "mode, or this API key has no access to it) — retrying at "
                        "standard speed; this run bills at standard rates.\n")
                    full_text = ""
                    continue
                # Claude Fable 5.1's preserved-thinking check: a replayed thinking
                # block whose conversation prefix has changed (the overflow trim
                # below is one such edit) is a 400 on enforced accounts —
                # "Invalid `signature` in `thinking` block … bound to a different
                # conversation". The drop_block binding normally has the API drop
                # such blocks instead; this rung is the no-beta floor: strip every
                # thinking block from history and retry once, so the turn goes on
                # without that reasoning rather than dying. Checked before the
                # beta-surface rungs because this error text also NAMES
                # block_binding (as the remedy), which must not disable it.
                if "signature" in msg and "thinking" in msg and not stripped_thinking:
                    stripped_thinking = True
                    removed = strip_thinking_blocks(messages)
                    if removed:
                        self._warn(
                            f"⚠ The API rejected {removed} replayed thinking block(s) — earlier "
                            "history changed since they were produced. Retrying without them; "
                            "the model continues without that reasoning.\n")
                        full_text = ""
                        continue
                # A Fable beta surface this API key isn't enrolled in (the 400
                # names it): learn once for the session, drop it, retry.
                if fable and fable["fallbacks"] and "fallback" in msg:
                    self._anthropic_unsupported.add("fallbacks")
                    fable["fallbacks"] = None
                    api_kwargs.pop("extra_body", None)
                    betas = [b for b in betas if b != ANTHROPIC_SERVER_FALLBACK_BETA]
                    self._tool_info("Server-side refusal fallbacks are not available on this "
                                    "API key — retrying without them...\n")
                    full_text = ""
                    continue
                if fable and fable["block_binding"] and ("block_binding" in msg or "thinking-binding" in msg):
                    self._anthropic_unsupported.add("block_binding")
                    fable["block_binding"] = None
                    api_kwargs.get("thinking", {}).pop("block_binding", None)
                    betas = [b for b in betas if b != ANTHROPIC_THINKING_BINDING_BETA]
                    self._tool_info("Thinking-binding controls are not available on this "
                                    "API key — retrying without them...\n")
                    full_text = ""
                    continue
                # A model that rejects the current 20260209 server-tool triple
                # (Haiku 4.5's shape: "does not support programmatic tool
                # calling", or a 400 naming one of the new types): learn once
                # for the session, rebuild on the fallback set, retry. The
                # known case (Haiku) never gets here — _anthropic_server_tools
                # gates it up front — so this is the backstop for a future
                # model the gate over-admits.
                if ("server_tools_20260209" not in self._anthropic_unsupported
                        and ("programmatic tool calling" in msg
                             or "web_search_20260209" in msg or "web_fetch_20260209" in msg)):
                    self._anthropic_unsupported.add("server_tools_20260209")
                    server_tools, server_betas = self._anthropic_server_tools()
                    api_kwargs["tools"] = self._get_tools() + server_tools
                    betas = betas + server_betas
                    self._tool_info(f"{self.model} does not take the current server-side "
                                    "web tools — retrying with the older variants...\n")
                    full_text = ""
                    continue
                # max_tokens above the model's ceiling ("max_tokens: 200000 >
                # 64000, which is the maximum allowed number of output tokens
                # for <model>" — the wording probed live 2026-10-11): an id
                # the startup listing did not describe and the family table
                # over-estimates. Learn the ceiling for the session (the
                # listing's own key), retry at it. A validation 400 — nothing
                # was billed.
                real_cap = parse_output_cap(msg)
                if real_cap and real_cap < api_kwargs.get("max_tokens", 0):
                    caps = getattr(self, "_anthropic_output_caps", None)
                    if caps is None:
                        caps = self._anthropic_output_caps = {}
                    caps[self.model] = real_cap
                    api_kwargs["max_tokens"] = real_cap
                    self._tool_info(f"{self.model} takes at most {real_cap:,} output tokens "
                                    "per call — retrying at that ceiling...\n")
                    full_text = ""
                    continue
                # Input exceeds the model's context window ("prompt is too long:
                # N tokens > M maximum"). Resending the same history can't fix it,
                # so compact instead: drop the oldest conversation rounds (never
                # orphaning a tool_use/tool_result pair) and retry with the same
                # in-place list — the trim hits `messages` itself, so it both
                # persists into stream_worker's ongoing loop and is picked up by
                # the next attempt's `_anthropic_cache_messages` rebuild at the
                # top of the retry loop (which is why that rebuild lives inside
                # the loop and not above it). Same sliding-
                # window recovery SelfBot uses for endless duo chats; here it lets
                # a long coding/agent run keep going instead of dying mid-task.
                if "prompt is too long" in msg or ("too long" in msg and "maximum" in msg):
                    rep_tok, rep_max = parse_overflow_counts(msg)
                    removed = trim_history_for_context(messages, rep_tok, rep_max)
                    if removed > 0:
                        self._warn(
                            f"⚠ Context exceeded the model's limit — dropped the {removed} "
                            f"oldest message(s) and retried; earlier history is no longer "
                            f"in context.\n")
                        full_text = ""
                        continue
                    # Only the last two rounds remain and they still overflow —
                    # nothing left to trim: the actionable advice as a warning,
                    # then the run ends through stream_worker's error path. (It
                    # used to post an "error" — which check_queue takes as the
                    # run's end, re-enabling START while the worker was still
                    # finishing — and return end_turn, so a waited parent's
                    # result file said "completed".)
                    detail = getattr(e, "message", "") or str(e)
                    self._warn(
                        f"⚠ Context window exceeded on {self.model}:\n  {detail}\n"
                        "  Even the most recent exchanges alone are larger than this model "
                        "can hold. 200K-window models (Haiku 4.5, Opus 4.5) cannot run "
                        "very long tasks — switch this instruction to a 1M-context model "
                        "(claude-opus-5-5, claude-fable-5-2, claude-sonnet-5-5, claude-haiku-5-5, or "
                        "claude-opus-4-8/4.7/4.6), or "
                        "split the task into smaller parts.\n")
                    raise RuntimeError(
                        f"Context window exceeded on {self.model} — nothing left to trim") from None
                raise
            except anthropic.APIStatusError as e:
                # HTTP 413 request_too_large: the BODY is over the API's 32 MB
                # limit — bytes, not tokens, so the overflow rung (a 400) never
                # sees it, and the bytes are the screenshots: every one the
                # loop took is still in the history, ~1 MB of base64 each at
                # the Anthropic resize cap. JustChat_2026-10-13_180525 (Opus
                # 5.5) died here on call #33 with 32 behind it. Replace the
                # oldest half with a note (the text and tool history stays
                # whole), retry on the same list — the rebuild at the top of
                # the loop picks it up. No image left to drop: fall back to
                # the overflow rung's round trim, then give up.
                if e.status_code == 413:
                    removed = strip_old_images(messages)
                    if removed:
                        self._warn(
                            f"⚠ The request grew past the API's size limit (HTTP 413) — "
                            f"removed the {removed} oldest screenshot/image(s) from the "
                            "history and retried; the newest ones and all the text stay. "
                            "The prompt cache is rebuilt once.\n")
                        full_text = ""
                        continue
                    removed = trim_history_for_context(messages)
                    if removed > 0:
                        self._warn(
                            f"⚠ The request grew past the API's size limit (HTTP 413) with "
                            f"no images to drop — dropped the {removed} oldest message(s) "
                            "and retried; earlier history is no longer in context.\n")
                        full_text = ""
                        continue
                    raise RuntimeError(
                        f"Request too large on {self.model} (HTTP 413) — nothing left to "
                        "remove") from None
                if e.status_code == 529 and attempt < max_retries - 1:
                    wait = server_error_backoff(attempt)
                    self._tool_info(
                        f"API overloaded — retrying in {wait}s (attempt {attempt + 1}/{max_retries})...\n")
                    time.sleep(wait)
                    full_text = ""
                else:
                    raise
            except anthropic.APIConnectionError as e:
                # No HTTP status at all: the request never reached the API, or
                # the stream broke under it (APITimeoutError is a subclass).
                # The SDK has already retried it twice, quickly, before raising;
                # here it used to end the run outright — the chat
                # JustChat_2026-10-13_172727 died on call #30 with a bare
                # "Connection error." and never got to clean up after itself.
                # A rung of its own, after APIStatusError (a sibling under
                # APIError, so neither catches the other): wait, retry the same
                # request. A mid-stream break restarts the call — the partial
                # text already shown is streamed again, as after a 429.
                if attempt < max_retries - 1:
                    wait = connection_error_backoff(attempt)
                    detail = (getattr(e, "message", "") or str(e) or "Connection error").strip()
                    self._tool_info(
                        f"{detail} — retrying in {wait}s "
                        f"(attempt {attempt + 1}/{max_retries})...\n")
                    time.sleep(wait)
                    full_text = ""
                else:
                    raise

        # Preserved-thinking bookkeeping (Fable 5.1+, thinking-binding beta): with
        # the header on, every response carries `input_transformations` — the
        # replayed thinking blocks the API dropped before the model saw them
        # (prefix_binding_mismatch: history changed, e.g. the overflow trim;
        # model_binding_mismatch: the blocks came from another model). Unbilled,
        # but the model re-plans without that reasoning, so say so.
        # Said ONCE per run per shape (count + reasons), not on every call:
        # after a Model upgrade the earlier model's blocks are dropped on
        # every later call — the same N, the same reason — and the line
        # repeated per call read like a fault (the 2026-10-11 report), when
        # nothing changes from one call to the next. A new count or reason
        # (a prefix edit joining the model mismatch) is a new line; the
        # memory is reset at run start by stream_worker.
        transformations = getattr(final_message, "input_transformations", None) or []
        if transformations:
            reasons = sorted({str((t.get("reason") if isinstance(t, dict)
                                   else getattr(t, "reason", None)) or "unknown")
                              for t in transformations})
            shape = (len(transformations), tuple(reasons))
            if shape != getattr(self, "_thinking_drops_noted", None):
                self._thinking_drops_noted = shape
                self._tool_info(f"API dropped {len(transformations)} replayed thinking "
                                f"block(s) — {self._thinking_drop_why(reasons)}; the model "
                                "continues without that reasoning (not billed, and the "
                                "text and tool history is intact).\n")

        # Server-side refusal fallback: `message.model` names the model that
        # produced this message, and a `fallback_message` entry in
        # usage.iterations is the served-by signal (a mid-output switch also
        # leaves a `fallback` content block; a sticky follow-up turn does not,
        # so the iterations check is the one that covers both).
        served_model = getattr(final_message, "model", None) or self.model
        usage = getattr(final_message, "usage", None)
        iterations = getattr(usage, "iterations", None) or []
        fallback_ran = any(
            (it.get("type") if isinstance(it, dict) else getattr(it, "type", None)) == "fallback_message"
            for it in iterations)
        content_blocks = strip_pre_fallback_blocks(list(final_message.content))
        if fallback_ran and final_message.stop_reason != "refusal":
            self._warn(
                f"⚠ {self.model} declined this request (safety classifier) — served by "
                f"{served_model} via server-side fallback; this call bills at "
                f"{served_model} rates.\n")

        # Fable safety classifiers can decline a request with HTTP 200 and
        # stop_reason="refusal" — pre-output refusals carry an EMPTY content
        # array (nothing streamed, nothing billed), so without this notice the
        # agent run would just end silently. The loop in stream_worker treats
        # any non-tool_use stop_reason as end of turn, which is the right exit.
        # With fallbacks on, a refusal here means the whole chain declined.
        if final_message.stop_reason == "refusal":
            self._warn(self._refusal_note(
                stop_details, fallbacks_requested=bool(fable and fable["fallbacks"])))

        # Extract usage for cost tracking
        usage_dict = None
        if usage:
            usage_dict = {
                "input_tokens": getattr(usage, "input_tokens", 0) or 0,
                "output_tokens": getattr(usage, "output_tokens", 0) or 0,
                "cache_creation_input_tokens": getattr(usage, "cache_creation_input_tokens", 0) or 0,
                "cache_read_input_tokens": getattr(usage, "cache_read_input_tokens", 0) or 0,
                # The model that produced the message — differs from self.model
                # after a fallback (and on its sticky follow-up turns);
                # stream_worker prices the call by it, so a fallback-served
                # call bills at the serving model's rates, not Fable's.
                "model": served_model,
                # The speed the API says served this call ("fast"/"standard")
                # — what stream_worker PRICES the call by (ANTHROPIC_FAST_
                # PRICING at "fast"). Falls back to the requested speed when
                # the field is absent from the stream snapshot: a request
                # that asked for fast and succeeded WAS served fast (an
                # incapable model errors instead — only Opus 4.6, below the
                # version gate, silently downgrades), so the fallback can
                # only ever be honest.
                "speed": getattr(usage, "speed", None) or ("fast" if fast_requested else None),
                # Executed server-side web searches this call — billed at a
                # flat $10/1,000 ON TOP of tokens (ANTHROPIC_WEB_SEARCH_FEE);
                # stream_worker adds the fee to the call's cost. Only
                # Anthropic emits the key (the other providers' usage dicts
                # simply lack it).
                "web_search_requests": getattr(
                    getattr(usage, "server_tool_use", None), "web_search_requests", 0) or 0,
            }

        return final_message.stop_reason, content_blocks, full_text, had_thinking, label_emitted, usage_dict
