import base64
import copy
import json
import re
import time
import warnings

from google.genai import types as genai_types

from myagent.constants import (
    GEMINI_DEPRECATED_MODEL_IDS,
    GEMINI_BUDGET0_SILENT_PREFIXES,
    GEMINI_DEPRECATED_MODEL_PREFIXES,
    GEMINI_FALLBACK_MODELS,
    GEMINI_MINIMAL_NEAR_OFF_PREFIXES,
    GEMINI_NON_AGENTIC_SUBSTRINGS,
    GEMINI_QUIET_STYLE_PREFIXES,
    GEMINI_QUIET_STYLES,
    gemini_effort_sent,
)
from myagent.helpers import camera_aware_hint, is_camera_result, note_served_models, screenshot_dims_hint
from myagent.retry_util import rate_limit_backoff, server_error_backoff
from myagent.pane_notes import PaneNotesMixin


def _thinking_level(name):
    """A ThinkingLevel by name, whether or not the installed google-genai
    lists it. The SDK's enum (1.67.0: LOW / MEDIUM / HIGH / MINIMAL) has no
    XHIGH, the level Gemini Helium added; asked for a name it does not know,
    the SDK warns "is not a valid ThinkingLevel" and hands back a member that
    holds the string as given — which is what it then puts on the wire, and
    lower-case "xhigh" is what the API takes (2026-12-27: through the SDK, a
    200 on both Helium ids and "Thinking level XHIGH is not supported" on
    Carbon). So the member is made ONCE, here, with that one warning
    silenced — at import, on the main thread, not around a call on the
    worker (catch_warnings is not thread-safe) — and a config built from it
    afterwards raises none. An SDK that does list the level returns its own
    member and this is a plain lookup."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return genai_types.ThinkingLevel(name)


# thinking_level=xhigh, for the tiers MyAgent offers it on (GEMINI_XHIGH_PREFIXES)
_THINKING_LEVEL_XHIGH = _thinking_level("xhigh")


class GeminiMixin(PaneNotesMixin):

    @staticmethod
    def _gemini_usage_dict(um):
        """Normalize a usage_metadata object into stream_worker's buckets.

        Two corrections, both verified live 2026-07-31 against gemini-3.5-flash
        (prompt=15009, candidates=1, thoughts=133, cached=8174, total=15143):

        1. IMPLICIT caching is automatic on the current tiers — no client opt-in,
           unlike Anthropic — and reports as cached_content_token_count, a SUBSET
           of prompt_token_count. stream_worker prices input at the full rate AND
           cache_read at the cached rate, so the raw overlapping totals would
           double-charge every cached token. Note the hit only appears above the
           model's implicit-cache floor (4,096 tokens on the Gemini 3 tiers), so
           a zero here is normal on short prompts, not a broken probe.
        2. thoughts_token_count is its OWN bucket, NOT part of
           candidates_token_count — the totals above only add up if you count it
           separately. Thinking tokens bill at the OUTPUT rate, so reading only
           candidates under-reported every thinking-enabled run.

        Returns None when there is nothing to report. Dict fallbacks cover
        looser SDK shapes.
        """
        if not um:
            return None

        def _field(*names):
            for name in names:
                val = (getattr(um, name, None)
                       or (um.get(name) if isinstance(um, dict) else None))
                if val:
                    return val
            return 0

        inp = _field("prompt_token_count", "input_tokens")
        out = _field("candidates_token_count", "output_tokens")
        cached = _field("cached_content_token_count")
        thoughts = _field("thoughts_token_count")
        cached = min(cached, inp)  # never let a bad report go negative
        if not (inp or out or thoughts):
            return None
        return {"input_tokens": inp - cached,
                "output_tokens": out + thoughts,
                "cache_read_input_tokens": cached}

    # Gemini uses pixel coordinates from the screenshot image (same convention
    # as Anthropic and OpenAI). The previous [0, 1000] normalised system forced
    # the model to mentally convert pixel-space visual perception into [0, 1000]
    # — which empirically introduced arithmetic errors, especially at higher
    # thinking budgets where the reasoning had more chances to drift. Direct
    # pixel coordinates let the model click where it visually sees the target.
    _GEMINI_COORD_HINTS = {
        "screenshot": (
            "\n\nAlways take a fresh screenshot before interacting with the screen."
        ),
    }

    # JSON-Schema fields the google-genai SDK's strict pydantic Schema validator
    # rejects with `extra_forbidden`. Native MyAgent tools never include them,
    # but MCP servers commonly do — `@modelcontextprotocol/server-filesystem`
    # emits `$schema: "http://json-schema.org/draft-07/schema#"` on every tool,
    # which crashes FunctionDeclaration construction without stripping. Mix of
    # JSON-Schema dialect markers ($schema/$id/$ref/$defs/definitions) and
    # pure-metadata fields (title/examples/default) plus the original
    # additionalProperties (kept here for one consolidated drop list).
    # NB: these are dropped from SCHEMA dicts only — a `properties` map's keys
    # are property names that may legitimately collide (find_window's "title")
    # and are protected by _clean_schema_for_gemini's is_property_map guard.
    _GEMINI_SCHEMA_DROPS = frozenset({
        "$schema", "$id", "$ref", "$defs", "definitions",
        "title", "examples", "default",
        "additionalProperties",
    })

    def _tools_to_gemini(self, tools):
        """Convert Anthropic tool schemas to Gemini FunctionDeclaration objects.

        Per-tool conversion is wrapped in try/except so one tool with an exotic
        JSON-Schema field we haven't taught the stripper about yet won't kill
        the entire request — the bad tool is skipped with a warning, the rest
        of the catalog still ships. Important for MCP, where third-party server
        authors decide what JSON-Schema features their tool inputs use.
        """
        declarations = []
        for tool in tools:
            schema = copy.deepcopy(tool.get("input_schema", {"type": "object", "properties": {}}))
            self._clean_schema_for_gemini(schema)
            desc = tool.get("description", "")
            desc += self._GEMINI_COORD_HINTS.get(tool["name"], "")
            try:
                declarations.append(genai_types.FunctionDeclaration(
                    name=tool["name"],
                    description=desc,
                    parameters=schema,
                ))
            except Exception as e:
                queue = getattr(self, "queue", None)
                if queue is not None:
                    queue.put({
                        "type": "tool_info",
                        "content": (
                            f"⚠ Gemini: skipping tool '{tool.get('name', '?')}' — "
                            f"schema conversion failed ({type(e).__name__}: {e})\n"
                        ),
                    })
        return declarations

    def _clean_schema_for_gemini(self, schema, is_property_map=False):
        """Recursively drop JSON-Schema fields the google-genai Schema
        validator rejects, and normalize enum constraints.

        Two-part cleanup:
        1. Drop every key in ``_GEMINI_SCHEMA_DROPS`` — dialect markers and
           pure-metadata fields that Gemini's pydantic Schema doesn't accept.
        2. For ``enum``, keep only string-typed enums (stringifying the values
           so the constraint survives the round trip); non-string enums are
           removed entirely to preserve the original type, because converting
           e.g. integer params to string confuses Gemini's coordinate reasoning
           in desktop tools. Blank ("" / whitespace-only) values are dropped —
           Gemini rejects them with "enum[i]: cannot be empty" — and an enum
           left empty afterwards is removed so the param degrades to a plain
           string instead of an impossible zero-choice constraint.

        A ``properties`` dict is a map of property NAMES to sub-schemas — its
        keys are user-chosen identifiers, not schema keywords, and they can
        collide with the drop list: find_window/wait_for_window's required
        "title" param, or an MCP tool's "title"/"default" argument. Dropping
        those keys deletes the property while ``required`` still references
        it, which Gemini rejects with 400 "required[0]: property is not
        defined". So for a properties map only the VALUES are cleaned (each
        one is a schema); key-dropping and enum handling are skipped.
        """
        if isinstance(schema, dict):
            if is_property_map:
                for v in schema.values():
                    self._clean_schema_for_gemini(v)
                return
            for k in self._GEMINI_SCHEMA_DROPS:
                schema.pop(k, None)
            if "enum" in schema and isinstance(schema["enum"], list):
                if schema.get("type") == "string":
                    # Gemini's Schema validator rejects blank enum values
                    # ("enum[i]: cannot be empty") AND empty enum lists.
                    # Stringify, then drop blank/whitespace-only entries; if
                    # nothing survives, remove the enum constraint entirely so
                    # the param degrades to a plain string. Two cases covered:
                    # proton_create_label's `parent` carries a legit "" (the
                    # top-level option, which Anthropic/OpenAI accept), and an
                    # unconfigured account enum patches in at runtime as [].
                    cleaned = [str(v) for v in schema["enum"] if str(v).strip()]
                    if cleaned:
                        schema["enum"] = cleaned
                    else:
                        schema.pop("enum")
                else:
                    schema.pop("enum")
            for key, v in schema.items():
                self._clean_schema_for_gemini(v, is_property_map=(key == "properties"))
        elif isinstance(schema, list):
            for item in schema:
                self._clean_schema_for_gemini(item)

    @staticmethod
    def _normalize_gemini_args(args_dict, properties=None):
        """Normalize Gemini protobuf args to plain Python types, guided by
        the tool's declared parameter types.

        Protobuf Struct returns all numbers as float64.  Edge cases
        (especially when schema enum types are mismatched) can produce
        string-encoded numbers like "500.0" that break downstream
        int(x) calls in shared tool methods.  Convert string numbers
        back to int/float — but ONLY for parameters the schema declares
        numeric.  The first cut converted every numeric-looking string,
        so type_text(text="12345") — a docket number, exactly what a
        form-filling instruction types — arrived as the int 12345 and
        `len(text)` killed the run (live 2026-09-22, gemini-3.8-flash,
        Process_Dockets, call #47).  A declared string is therefore never
        parsed, and a NUMBER Gemini sends for a declared string (it does,
        for numeric-looking values) is stringified — an integral float as
        its integer form, so 12345.0 types "12345", not "12345.0".

        `properties` is the tool's JSON-Schema ``properties`` map; a
        parameter not in it (or no map at all — an MCP tool that slipped
        the schema, an older caller) keeps the original numeric-string
        heuristic.
        """
        properties = properties or {}
        result = {}
        for k, v in args_dict.items():
            declared = (properties.get(k) or {}).get("type")
            if isinstance(declared, list):  # JSON-Schema union, e.g. ["string", "null"]
                declared = next((t for t in declared if t != "null"), None)
            if declared == "string":
                if isinstance(v, bool):
                    result[k] = v
                elif isinstance(v, float) and v == int(v):
                    result[k] = str(int(v))
                elif isinstance(v, (int, float)):
                    result[k] = str(v)
                else:
                    result[k] = v
            elif declared in ("integer", "number", None) and isinstance(v, str):
                try:
                    fv = float(v)
                    result[k] = int(fv) if fv == int(fv) else fv
                except (ValueError, OverflowError):
                    result[k] = v
            else:
                result[k] = v
        return result

    def _messages_to_gemini(self, messages):
        """Convert Anthropic-format messages to Gemini Content objects."""
        contents = []
        # Build tool_use_id → tool_name lookup for function responses
        id_to_name = {}
        for msg in messages:
            if msg["role"] == "assistant" and isinstance(msg.get("content"), list):
                for block in msg["content"]:
                    btype = getattr(block, "type", None) or (block.get("type") if isinstance(block, dict) else None)
                    if btype == "tool_use":
                        bid = getattr(block, "id", None) or (block.get("id") if isinstance(block, dict) else "")
                        bname = getattr(block, "name", None) or (block.get("name") if isinstance(block, dict) else "")
                        if bid and bname:
                            id_to_name[bid] = bname

        for msg in messages:
            role = msg["role"]
            content = msg.get("content")

            if role == "user":
                if isinstance(content, str):
                    contents.append(genai_types.Content(
                        role="user",
                        parts=[genai_types.Part.from_text(text=content)],
                    ))
                elif isinstance(content, list):
                    # Check if this is a tool_result list
                    has_tool_result = any(
                        isinstance(b, dict) and b.get("type") == "tool_result" for b in content
                    )
                    if has_tool_result:
                        parts = []
                        image_parts = []  # Collect images separately
                        image_from_camera = []  # one bool per collected image
                        all_text_parts = []  # Accumulate for dimension extraction
                        for block in content:
                            if isinstance(block, dict) and block.get("type") == "tool_result":
                                tool_id = block.get("tool_use_id", "")
                                tool_name = id_to_name.get(tool_id, "unknown")
                                tc_content = block.get("content", "")
                                # Extract text from content (may be string or list)
                                if isinstance(tc_content, list):
                                    text_parts = []
                                    from_camera = is_camera_result(tc_content)
                                    for part in tc_content:
                                        if isinstance(part, dict) and part.get("type") == "text":
                                            text_parts.append(part.get("text", ""))
                                        elif isinstance(part, dict) and part.get("type") == "image":
                                            # Collect images to send in a separate Content
                                            # after function responses — Gemini doesn't
                                            # handle mixed image + function_response Parts
                                            # in the same Content reliably.
                                            src = part.get("source", {})
                                            img_data = base64.b64decode(src.get("data", ""))
                                            media_type = src.get("media_type", "image/png")
                                            image_parts.append(genai_types.Part.from_bytes(
                                                data=img_data, mime_type=media_type,
                                            ))
                                            image_from_camera.append(from_camera)
                                        else:
                                            text_parts.append(str(part))
                                    response_text = "\n".join(text_parts) if text_parts else ""
                                    all_text_parts.extend(text_parts)
                                else:
                                    response_text = str(tc_content) if tc_content else ""
                                parts.append(genai_types.Part.from_function_response(
                                    name=tool_name,
                                    response={"result": response_text},
                                ))
                        if parts:
                            contents.append(genai_types.Content(role="user", parts=parts))
                        # Send images in a separate user Content so the model
                        # actually sees them (function_response Content can't
                        # reliably carry inline image Parts in Gemini).
                        if image_parts:
                            # Prefix with a text hint so Gemini associates the
                            # image with the preceding screenshot tool call and
                            # knows to use its pixel coordinates for mouse_click.
                            # Include image dimensions so the model has the
                            # coordinate space right next to the image.
                            dims_hint = screenshot_dims_hint(all_text_parts)
                            hint = genai_types.Part.from_text(
                                # A camera photo is no click surface (helpers.py)
                                text=camera_aware_hint(
                                    f"Below is the screenshot image{dims_hint} returned by "
                                    "the screenshot tool above. Use pixel (x, y) coordinates "
                                    "directly from this image when calling mouse_click — "
                                    "top-left is (0, 0), X increases rightward, Y increases "
                                    "downward. Coordinates are automatically mapped to the "
                                    "actual screen.",
                                    image_from_camera,
                                )
                            )
                            contents.append(genai_types.Content(
                                role="user", parts=[hint, *image_parts],
                            ))
                    else:
                        # User message with text + images
                        parts = []
                        for block in content:
                            if isinstance(block, dict):
                                if block.get("type") == "text":
                                    parts.append(genai_types.Part.from_text(text=block.get("text", "")))
                                elif block.get("type") == "image":
                                    src = block.get("source", {})
                                    img_data = base64.b64decode(src.get("data", ""))
                                    media_type = src.get("media_type", "image/png")
                                    parts.append(genai_types.Part.from_bytes(
                                        data=img_data, mime_type=media_type,
                                    ))
                            elif isinstance(block, str):
                                parts.append(genai_types.Part.from_text(text=block))
                        if parts:
                            contents.append(genai_types.Content(role="user", parts=parts))

            elif role == "assistant":
                if isinstance(content, str):
                    contents.append(genai_types.Content(
                        role="model",
                        parts=[genai_types.Part.from_text(text=content)],
                    ))
                elif isinstance(content, list):
                    parts = []
                    for block in content:
                        btype = getattr(block, "type", None) or (block.get("type") if isinstance(block, dict) else None)
                        if btype == "gemini_thinking":
                            # Reconstruct Gemini thinking part with thought=True
                            t = block.get("text") if isinstance(block, dict) else ""
                            if t:
                                parts.append(genai_types.Part(text=t, thought=True))
                        elif btype == "text":
                            t = getattr(block, "text", None) or (block.get("text") if isinstance(block, dict) else "")
                            if t:
                                parts.append(genai_types.Part.from_text(text=t))
                        elif btype == "tool_use":
                            bname = getattr(block, "name", None) or (block.get("name") if isinstance(block, dict) else "")
                            binput = getattr(block, "input", None) or (block.get("input") if isinstance(block, dict) else {})
                            # Include thought_signature if present (required by Gemini thinking models)
                            ts = block.get("thought_signature") if isinstance(block, dict) else getattr(block, "thought_signature", None)
                            if ts:
                                # Ensure bytes — may be base64 string if loaded from saved chat
                                if isinstance(ts, str):
                                    ts = base64.b64decode(ts)
                                parts.append(genai_types.Part(
                                    function_call=genai_types.FunctionCall(name=bname, args=binput),
                                    thought_signature=ts,
                                ))
                            else:
                                parts.append(genai_types.Part.from_function_call(
                                    name=bname, args=binput,
                                ))
                        # Skip thinking/redacted_thinking blocks
                    if parts:
                        contents.append(genai_types.Content(role="model", parts=parts))

        return contents

    def _gemini_thinking_config(self, style=None):
        """Build the ThinkingConfig for the current model + effort, with the
        Thinking checkbox ON.

        Gemini 3+ takes thinking_level using the UI's exact strength values
        (low/medium/high; a stale saved "max" coerces to high, "minimal" to
        low); Gemini 2.5 still requires the legacy thinking_budget —
        thinking_level is HTTP 400 there (verified live 2026-07). Every
        served 3.x tier accepts all three levels (probed live 2026-09-23 —
        the retired gemini-3-pro-preview's low|high-only rule is gone with
        it; 3.1-pro takes medium). include_thoughts=True makes thought
        summaries stream so the Show Thinking pane gets text — without it
        Gemini returns no thought parts at all. ``style`` ("level"/"budget")
        overrides the version rules — used by the reactive 400 fallback in
        _stream_gemini_call when a model rejects the style the rules picked.
        The checkbox OFF is _gemini_quiet_config's business.

        xhigh (2026-12-27) is sent as xhigh on the tiers MyAgent offers it on
        — GEMINI_XHIGH_PREFIXES, Gemini Helium under both its ids — and as
        HIGH on every other tier, the nearest rung of a ladder that ends
        there: it had no entry in the map and went out as its default,
        MEDIUM. This is the one guard a run without the editor has (a
        headless run of an instruction saved at xhigh whose model has since
        moved, an upgrade, a drift to the default model): the strength box's
        own correction only runs while the Instruction Editor is open. The
        rule is constants.gemini_effort_sent — a plain function, not a
        UIMixin helper, because this method is driven on bare GeminiMixin
        hosts — and the title bar and the cost log word the run by the same
        function, so what is logged is what was sent. A stale Max is still HIGH, on
        Helium too: nothing is raised to xhigh that was not asked for by
        name. The legacy budget has an entry for it as well, so the 400
        fallback does not land a Helium xhigh on the medium budget."""
        if style is None:
            style = "level" if self._gemini_uses_thinking_level() else "budget"
        effort = gemini_effort_sent(self.thinking_effort, getattr(self, "model", ""))
        if style == "level":
            level_map = {"minimal": "low", "low": "low", "medium": "medium",
                         "high": "high", "max": "high",
                         "xhigh": _THINKING_LEVEL_XHIGH}
            level = level_map.get(effort, "medium")
            return genai_types.ThinkingConfig(
                thinking_level=level, include_thoughts=True,
            )
        budget_map = {"minimal": 1024, "low": 1024, "medium": 8192,
                      "high": 24576, "xhigh": 32768, "max": 32768}
        return genai_types.ThinkingConfig(
            thinking_budget=budget_map.get(effort, 8192),
            include_thoughts=True,
        )

    def _gemini_quiet_style(self, model_id=None):
        """The rung of GEMINI_QUIET_STYLES this model is currently believed
        to accept for "think as little as you can" — what the wire carries
        when the Thinking checkbox is OFF. Learned per model per session
        (_gemini_quiet_styles: a 400 in _stream_gemini_call steps it down one
        rung and records it), pre-seeded from GEMINI_QUIET_STYLE_PREFIXES by
        longest prefix, "minimal" for an unlisted id."""
        mid = model_id or self.model or ""
        cache = getattr(self, "_gemini_quiet_styles", None)
        if cache is None:
            cache = self._gemini_quiet_styles = {}
        if mid not in cache:
            best, best_len = GEMINI_QUIET_STYLES[0], 0
            for prefix, style in GEMINI_QUIET_STYLE_PREFIXES.items():
                if mid.startswith(prefix) and len(prefix) > best_len:
                    best, best_len = style, len(prefix)
            cache[mid] = best
        return cache[mid]

    @staticmethod
    def _gemini_quiet_config(style):
        """The ThinkingConfig for a quiet-ladder rung — None for "none" (no
        thinking_config at all, the pre-2026-09-23 behaviour)."""
        if style == "minimal":
            return genai_types.ThinkingConfig(thinking_level="minimal")
        if style == "budget0":
            return genai_types.ThinkingConfig(thinking_budget=0)
        if style == "low":
            return genai_types.ThinkingConfig(thinking_level="low")
        return None

    @staticmethod
    def _gemini_quiet_describe(style, model_id=""):
        """One line on what a quiet-ladder rung does to the model — budget 0
        worded per tier (2026-10-17): 3.8 / 3.7 keep ~50 thoughts at it, Argon
        and the 2.5 family none (GEMINI_BUDGET0_SILENT_PREFIXES) — and
        minimal too (2026-12-27): it is off on the 3.x tiers that take it and
        only near-off on Helium, which can still think a little at it
        (GEMINI_MINIMAL_NEAR_OFF_PREFIXES). The Activity line, the retry
        warning and the Debug dump's thinking_off all read these words."""
        if style == "budget0":
            if str(model_id or "").startswith(GEMINI_BUDGET0_SILENT_PREFIXES):
                return "thinking_budget=0 (no thinking tokens on this tier)"
            return "thinking_budget=0 (this tier's floor — a few thinking tokens remain)"
        if style == "minimal" and str(model_id or "").startswith(GEMINI_MINIMAL_NEAR_OFF_PREFIXES):
            return "thinking_level=minimal (near-off on this tier — some thinking tokens may remain)"
        return {
            "minimal": "thinking_level=minimal (no thinking tokens)",
            "low": "thinking_level=low (this tier cannot stop thinking)",
            "none": "no thinking config (the model thinks at its default)",
        }.get(style, style)

    def _gemini_thinking_kwargs(self):
        """(thinking_config, quiet_style) for the current model and Thinking
        checkbox — the ONE decision behind both the live request
        (_stream_gemini_call) and the Debug payload (_payload_for_display):
        (None, None) for a model with no thinking at all; (the level / budget
        config, None) with the checkbox ON; (the tier's quietest config or
        None, its rung) with the checkbox OFF — because a Gemini 3.x tier
        sent nothing thinks at its default, silently, at the output rate
        (see GEMINI_QUIET_STYLES)."""
        if not self._is_gemini_thinking_model():
            return None, None
        if self.thinking_enabled:
            return self._gemini_thinking_config(), None
        style = self._gemini_quiet_style()
        return self._gemini_quiet_config(style), style

    def _gemini_announce_quiet(self, style):
        """One Activity line per model per session saying what "thinking off"
        is sending, so the setting the checkbox shows and the wire agree in
        the window (a tier that cannot stop thinking says so)."""
        announced = getattr(self, "_gemini_quiet_announced", None)
        if announced is None:
            announced = self._gemini_quiet_announced = set()
        if self.model in announced:
            return
        announced.add(self.model)
        queue = getattr(self, "queue", None)
        if queue is not None:
            queue.put({"type": "tool_info", "content": (
                f"Thinking is off: {self.model} is sent "
                f"{self._gemini_quiet_describe(style, self.model)}.\n")})

    def _stream_gemini_call(self, messages, max_retries, label_emitted):
        """Execute one Gemini API call with streaming and retry logic.
        Returns (stop_reason, content_blocks, full_text, had_thinking, label_emitted)."""
        system_prompt = self._build_system_prompt()
        tools = self._get_tools()
        gemini_tools = [genai_types.Tool(function_declarations=self._tools_to_gemini(tools))] if tools else None
        # Declared parameter types per tool, for _normalize_gemini_args: a
        # string that looks like a number must stay a string where the
        # schema says string (type_text's docket numbers).
        tool_properties = {
            t["name"]: (t.get("input_schema") or {}).get("properties") or {}
            for t in (tools or [])
        }
        gemini_contents = self._messages_to_gemini(messages)

        # Build config — thinking from the ONE decision the Debug dump also
        # shows (_gemini_thinking_kwargs): the level with the checkbox on,
        # the tier's quietest setting with it off.
        config_kwargs = {
            "system_instruction": system_prompt,
            "temperature": self.temperature,
        }
        thinking_config, quiet_style = self._gemini_thinking_kwargs()
        if thinking_config is not None:
            config_kwargs["thinking_config"] = thinking_config
        if quiet_style is not None:
            self._gemini_announce_quiet(quiet_style)
        if gemini_tools:
            config_kwargs["tools"] = gemini_tools

        config = genai_types.GenerateContentConfig(**config_kwargs)

        full_text = ""
        had_thinking = False
        thinking_text = ""  # accumulate thinking for message history
        tool_calls = []  # list of {name, id, input}
        usage_dict = None
        thinking_style_swapped = False

        for attempt in range(max_retries):
            try:
                in_thinking = False
                tool_index = 0
                last_chunk = None
                response_stream = self.gemini_client.models.generate_content_stream(
                    model=self.model,
                    contents=gemini_contents,
                    config=config,
                )
                for chunk in response_stream:
                    last_chunk = chunk
                    if self.stop_requested:
                        break
                    if not chunk.candidates:
                        continue
                    candidate = chunk.candidates[0]
                    if not candidate.content or not candidate.content.parts:
                        continue
                    for part in candidate.content.parts:
                        if getattr(part, "thought", False):
                            # Thinking part
                            if not in_thinking:
                                in_thinking = True
                                had_thinking = True
                                self.queue.put({"type": "thinking_start"})
                            thinking_text += part.text or ""
                            self.queue.put({"type": "thinking_delta", "content": part.text})
                        elif part.text is not None:
                            # Regular text
                            if in_thinking:
                                self.queue.put({"type": "thinking_end"})
                                in_thinking = False
                            if not label_emitted:
                                self.queue.put({"type": "label"})
                                label_emitted = True
                            full_text += part.text
                            self.queue.put({"type": "text_delta", "content": part.text})
                        elif part.function_call is not None:
                            # Tool call
                            if in_thinking:
                                self.queue.put({"type": "thinking_end"})
                                in_thinking = False
                            fc = part.function_call
                            tool_id = f"gemini_{fc.name}_{tool_index}"
                            tool_index += 1
                            tc_entry = {
                                "name": fc.name,
                                "id": tool_id,
                                "input": (self._normalize_gemini_args(
                                    dict(fc.args), tool_properties.get(fc.name))
                                    if fc.args else {}),
                            }
                            # Preserve thought_signature for thinking models (required by Gemini API)
                            ts = getattr(part, "thought_signature", None)
                            if ts is not None:
                                # Keep as bytes — the SDK expects bytes when reconstructing Parts
                                tc_entry["thought_signature"] = ts if isinstance(ts, bytes) else ts.encode("utf-8") if isinstance(ts, str) else ts
                            tool_calls.append(tc_entry)
                if in_thinking:
                    self.queue.put({"type": "thinking_end"})
                # Usage comes from the last streaming chunk, where Gemini
                # reports the call's cumulative usage_metadata.
                for source in ([last_chunk] if last_chunk else []):
                    usage_dict = self._gemini_usage_dict(
                        getattr(source, "usage_metadata", None))
                    if usage_dict:
                        break
                break  # success
            except Exception as e:
                err_str = str(e)
                err_low = err_str.lower()
                status = getattr(e, "code", 0) or getattr(e, "status_code", 0)
                # The status code decides when the SDK reports one; the text
                # is only a fallback for errors that carry none. Substrings
                # alone misfiled real 400s: "input token count (1050034)"
                # contains "500", so a context overflow was retried as a server
                # error for ten minutes before failing anyway.
                known = isinstance(status, int) and status > 0
                is_timeout = (isinstance(e, (TimeoutError, ConnectionError))
                              or (not known and ("timed out" in err_low or "timeout" in err_low)))
                is_rate_limit = status == 429 or (
                    not known and ("429" in err_str or "RESOURCE_EXHAUSTED" in err_str))
                is_server_error = (known and status >= 500) or (
                    not known and ("500" in err_str or "503" in err_str))
                is_bad_request = status == 400 or (
                    not known and ("400" in err_str or "invalid_argument" in err_low))
                if is_timeout and attempt < max_retries - 1:
                    self._tool_info(
                        f"Gemini stream timed out — retrying (attempt {attempt + 1}/{max_retries})...\n")
                    full_text = ""
                    thinking_text = ""
                    tool_calls = []
                elif is_rate_limit and attempt < max_retries - 1:
                    wait = rate_limit_backoff(attempt)
                    self._tool_info(
                        f"Rate limited — retrying in {wait}s (attempt {attempt + 1}/{max_retries})...\n")
                    time.sleep(wait)
                    full_text = ""
                    thinking_text = ""
                    tool_calls = []
                elif is_server_error and attempt < max_retries - 1:
                    wait = server_error_backoff(attempt)
                    self._tool_info(
                        f"API error — retrying in {wait}s (attempt {attempt + 1}/{max_retries})...\n")
                    time.sleep(wait)
                    full_text = ""
                    thinking_text = ""
                    tool_calls = []
                elif (quiet_style is not None
                      and is_bad_request
                      # Only a 400 ABOUT the thinking config steps the ladder:
                      # any other 400 (a bad image, an MCP schema, an overflow)
                      # walked it to "none" and taught the session to send no
                      # config — the silent thinking bill the ladder exists to stop.
                      and ("thinking" in err_low or "budget" in err_low)
                      and quiet_style != GEMINI_QUIET_STYLES[-1]
                      and attempt < max_retries - 1):
                    # The Thinking checkbox is OFF and the model refused this
                    # rung of the quiet ladder (3.8 / 3.7 / 3.1-pro reject
                    # thinking_level=minimal, 3.5-flash-lite and 3.1-pro
                    # reject thinking_budget=0 — probed 2026-09-23): step
                    # down one rung, remember it for the session, retry.
                    # The last rung sends no config at all, so this can
                    # never end in a hard failure the old code did not have.
                    quiet_style = GEMINI_QUIET_STYLES[GEMINI_QUIET_STYLES.index(quiet_style) + 1]
                    self._gemini_quiet_styles[self.model] = quiet_style
                    quiet_cfg = self._gemini_quiet_config(quiet_style)
                    if quiet_cfg is None:
                        config_kwargs.pop("thinking_config", None)
                    else:
                        config_kwargs["thinking_config"] = quiet_cfg
                    config = genai_types.GenerateContentConfig(**config_kwargs)
                    self._tool_info(
                        f"⚠ {self.model} rejected the thinking-off setting — retrying with "
                        f"{self._gemini_quiet_describe(quiet_style, self.model)} "
                        f"(attempt {attempt + 1}/{max_retries})...\n")
                    full_text = ""
                    thinking_text = ""
                    tool_calls = []
                elif ("thinking" in err_low
                      and is_bad_request
                      and not thinking_style_swapped
                      and quiet_style is None
                      and "thinking_config" in config_kwargs
                      and attempt < max_retries - 1):
                    # The model rejected the thinking style the version rules
                    # picked (e.g. a future generation dropping the legacy
                    # budget, or a -latest alias floating to a new family) —
                    # retry once with the other style before giving up.
                    thinking_style_swapped = True
                    was_level = getattr(config_kwargs["thinking_config"],
                                        "thinking_level", None) is not None
                    new_style = "budget" if was_level else "level"
                    config_kwargs["thinking_config"] = self._gemini_thinking_config(style=new_style)
                    config = genai_types.GenerateContentConfig(**config_kwargs)
                    self._tool_info(
                        f"⚠ Gemini rejected the thinking config — retrying with thinking_{new_style} (attempt {attempt + 1}/{max_retries})...\n")
                    full_text = ""
                    thinking_text = ""
                    tool_calls = []
                else:
                    raise

        # Determine stop reason
        stop_reason = "tool_use" if tool_calls else "end_turn"

        # Build content blocks in Anthropic-like dict format
        content_blocks = []
        # Preserve Gemini thinking parts for message history (required for thought_signature validation)
        if thinking_text:
            content_blocks.append({"type": "gemini_thinking", "text": thinking_text})
        if full_text:
            content_blocks.append({"type": "text", "text": full_text})
        for tc in tool_calls:
            block = {
                "type": "tool_use",
                "id": tc["id"],
                "name": tc["name"],
                "input": tc["input"],
            }
            if "thought_signature" in tc:
                ts = tc["thought_signature"]
                # Store as base64 string for JSON serialization safety
                block["thought_signature"] = base64.b64encode(ts).decode("ascii") if isinstance(ts, bytes) else ts
            content_blocks.append(block)

        return stop_reason, content_blocks, full_text, had_thinking, label_emitted, usage_dict

    def do_gemini_find_element(self, description, display=None):
        """Locate a UI element on a screenshot using Gemini's native spatial
        pointing. When display=N is specified, searches the cached image of
        that specific display — critical for multi-display setups where the
        target may be on a different display than whatever was captured last.
        Falls back to the most recent screenshot when display is omitted."""
        if not self.gemini_client:
            return "find_element error: Gemini client not available."
        # Resolve which image to search and which dims to use for the [0, 1000] → pixel conversion
        if display is not None and display in getattr(self, "_display_images", {}):
            image_bytes = self._display_images[display]
            _scale, _offset, dims_tuple = self._display_states[display]
            iw, ih = dims_tuple
            search_label = f"display {display}"
        else:
            image_bytes = getattr(self, "_last_screenshot_bytes", None)
            iw, ih = self._screenshot_dims
            search_label = f"display {display} (NOT FOUND, falling back to most recent capture)" if display is not None else "most recent screenshot"
        if not image_bytes:
            return ("Take a screenshot first — find_element needs a recent screenshot "
                    "to search.")
        if not (iw and ih):
            return "Take a screenshot first — no screenshot dimensions available."
        try:
            image_part = genai_types.Part.from_bytes(
                data=image_bytes,
                mime_type="image/png",
            )
            # Official Gemini pointing prompt — phrasing matches the Google docs
            # exactly so the trained pointing capability activates. Asking for a
            # custom JSON shape (single object) bypasses the trained behavior and
            # makes the model hallucinate plausible-looking but wrong coordinates.
            prompt = (
                f"Point to the {description}. "
                "The answer should follow the json format: "
                '[{"point": <point>, "label": <label1>}, ...]. '
                "The points are in [y, x] format normalized to 0-1000."
            )
            config = genai_types.GenerateContentConfig(
                temperature=0.0,
            )
            response = self.gemini_client.models.generate_content(
                model=self.model,
                contents=[image_part, prompt],
                config=config,
            )
            text = (response.text or "").strip()
            # Strip code fences defensively
            if text.startswith("```"):
                text = text.strip("`")
                if text.lower().startswith("json"):
                    text = text[4:].lstrip()
                if text.endswith("```"):
                    text = text[:-3].rstrip()
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                # Fallback: regex-extract the first [y, x] pair from the raw text
                m = re.search(r"\[\s*(\d+)\s*,\s*(\d+)\s*\]", text)
                if not m:
                    return (f"find_element: could not parse Gemini's response. "
                            f"Raw output: {text[:300]}")
                data = [{"point": [int(m.group(1)), int(m.group(2))], "label": description}]
            # Gemini's official pointing format is an array of {point, label} objects.
            # Accept both array-of-dicts (official) and single dict (legacy/custom).
            if isinstance(data, list):
                if not data:
                    return (f"find_element: '{description}' was not found in the most "
                            "recent screenshot. Try a different description or "
                            "take a fresh screenshot if the UI has changed.")
                first = data[0] if isinstance(data[0], dict) else {}
            elif isinstance(data, dict):
                first = data
            else:
                return f"find_element: unexpected response shape: {type(data).__name__}"
            point = first.get("point")
            label = first.get("label", description)
            if not point or not isinstance(point, (list, tuple)) or len(point) < 2:
                return (f"find_element: '{description}' was not found in the most "
                        "recent screenshot. Try a different description, take a "
                        "region screenshot zoomed into the suspected area, or take "
                        "a fresh screenshot if the UI has changed.")
            ny, nx = int(point[0]), int(point[1])
            # Gemini's pointing API returns [0, 1000] normalised coordinates.
            # We convert to pixels so the model can pass them directly to
            # mouse_click, which expects pixel coordinates (same convention
            # as Anthropic/OpenAI).
            ny = max(0, min(ny, 1000))
            nx = max(0, min(nx, 1000))
            px = round(nx / 1000 * iw)
            py = round(ny / 1000 * ih)
            click_hint = (
                f"mouse_click(x={px}, y={py}, display={display})"
                if display is not None
                else f"mouse_click(x={px}, y={py})"
            )
            return (
                f"Found '{label}' at pixel ({px}, {py}) in the {iw}x{ih} {search_label}. "
                f"Call {click_hint} to click on it."
            )
        except Exception as e:
            return f"find_element error: {e}"

    def _fetch_gemini_models(self):
        """Fetch the Gemini models suitable for the agentic loop.

        Two-stage filter over models.list(): require the generateContent
        action (drops bidi-only live/audio models, embeddings, imagen, veo),
        then drop by-name families that can't drive custom function calling —
        specialized output modalities (TTS, image/music/video generation),
        managed agents that live on the Interactions API (deep-research,
        antigravity), the computer-use preview (needs its own tool protocol),
        gemma open models (no function calling), robotics previews, the
        shut-down generations (2.0/1.x, which the API still lists), the
        legacy 2.5 family and — since the 2026-10-17 audit — the 3.x tiers
        Google's deprecations page names (GEMINI_DEPRECATED_MODEL_PREFIXES /
        _IDS), which stay in the served set so a pinned instruction runs on
        one until the real shutdown. What remains: the Gemini 4 tiers (Carbon
        / Neon / Hydrogen, and Helium under both the ids the listing serves,
        gemini-helium and its alias gemini-4-helium — Argon is a deprecated
        id since 2026-12-04), the
        pro / flash / flash-lite text tiers, their dated previews and variants
        (e.g. -customtools), and the floating -latest aliases. An entry the
        listing gives NO supported_actions passes the action test, so it is
        judged by its name alone (genie-4 reached the picker that way)."""
        if not self.gemini_client:
            note_served_models(self, "Google", None)
            return list(GEMINI_FALLBACK_MODELS)
        try:
            model_ids = []
            served = []   # every id a pinned instruction may still run (2.5 until its sunset)
            for m in self.gemini_client.models.list():
                mid = m.name  # e.g. "models/gemini-2.5-flash"
                # Strip "models/" prefix
                if mid.startswith("models/"):
                    mid = mid[len("models/"):]
                # ...but not the shut-down generations the API still lists.
                if not mid.startswith(("gemini-2.0-", "gemini-1.")):
                    served.append(mid)
                actions = getattr(m, "supported_actions", None) or []
                if actions and "generateContent" not in actions:
                    continue
                if any(skip in mid for skip in GEMINI_NON_AGENTIC_SUBSTRINGS):
                    continue
                # 2.0/1.x are shut down; 2.5 is the legacy generation (served
                # "until further notice" to accounts that used it, Google's
                # page says — new work goes to 3.x / 4) and picker-hidden
                # since the 2026-07 audit
                if mid.startswith(("gemini-2.5", "gemini-2.0-", "gemini-1.")):
                    continue
                # ...and the 3.x tiers Google has deprecated (2026-10-17
                # audit): picker-hidden, still in `served` above so a pinned
                # instruction runs on one until the real shutdown
                if mid in GEMINI_DEPRECATED_MODEL_IDS or mid.startswith(GEMINI_DEPRECATED_MODEL_PREFIXES):
                    continue
                model_ids.append(mid)
            model_ids.sort()
            self._gemini_model_display_names = {mid: mid for mid in model_ids}
            note_served_models(self, "Google", served)
            return model_ids if model_ids else list(GEMINI_FALLBACK_MODELS)
        except Exception:
            self._gemini_model_display_names = {}
            note_served_models(self, "Google", None)
            return list(GEMINI_FALLBACK_MODELS)
