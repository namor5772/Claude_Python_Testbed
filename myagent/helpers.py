import json
import math
import os
import re
import time
from contextlib import contextmanager
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path


def estimate_content_tokens(content):
    """Rough token estimate for one message's content: ~chars/4, images ~1600 flat.

    Used only to size the history cut on a context-overflow 400 — never for
    billing — so a coarse heuristic is fine (and it deliberately errs toward
    over-counting base64 images, the safe direction for trimming). Ported from
    SelfBot's `_estimate_content_tokens` (same semantics)."""
    if isinstance(content, str):
        return len(content) // 4
    if not isinstance(content, list):
        return len(str(content)) // 4
    total = 0
    for block in content:
        if isinstance(block, dict):
            if block.get("type") == "image":
                total += 1600  # ~1MP image ≈ 1.15–1.6K tokens regardless of base64 length
            else:
                try:
                    total += len(json.dumps(block, default=str)) // 4
                except (TypeError, ValueError):
                    total += len(str(block)) // 4
        else:
            # Anthropic SDK block objects (assistant tool_use/text) — repr is
            # roughly proportional to content size.
            total += len(str(block)) // 4
    return total


def _block_type(block):
    """`type` of a content block that may be a dict (tool_result / translated
    providers) or an Anthropic SDK block object (assistant turns, appended
    verbatim from final_message.content)."""
    return block.get("type") if isinstance(block, dict) else getattr(block, "type", None)


def _block_field(block, name):
    return block.get(name) if isinstance(block, dict) else getattr(block, name, None)


def strip_thinking_blocks(messages):
    """Remove every thinking / redacted_thinking block from the assistant turns
    of `messages` IN PLACE (their text and tool_use blocks stay). Returns the
    number of blocks removed.

    The no-beta recovery for Claude Fable 5.1's preserved-thinking check: a 5.1
    thinking block's signature is bound to the conversation prefix that produced
    it, so replaying one after that prefix changed is a 400 ("Invalid `signature`
    in `thinking` block ... bound to a different conversation") on enforced
    accounts. Stripping the blocks and retrying once lets the turn proceed
    without the reasoning they carried — a one-time recovery, not a steady
    state (MyAgent's steady state is `block_binding: drop_block` under the
    thinking-binding-controls beta, which has the API drop them instead). An
    assistant turn that would end up EMPTY is left alone: an empty content list
    is itself a 400, and the retry loop's one-shot guard then surfaces the
    original error rather than looping."""
    removed = 0
    for msg in messages:
        if not isinstance(msg, dict) or msg.get("role") != "assistant":
            continue
        content = msg.get("content")
        if not isinstance(content, list):
            continue
        kept = [b for b in content
                if _block_type(b) not in ("thinking", "redacted_thinking")]
        if kept and len(kept) != len(content):
            removed += len(content) - len(kept)
            msg["content"] = kept
    return removed


def strip_pre_fallback_blocks(blocks):
    """Content blocks to echo back from a response that switched models via a
    server-side refusal fallback (a `fallback` block marks each switch point).

    Everything the declined model produced BEFORE the last fallback block is
    not part of the served response: its thinking / redacted_thinking and
    tool_use blocks must not be echoed (the fallback model never saw them and
    their ids would have no tool_result — the API's own echo rule), so only
    text blocks and PAIRED server-tool blocks (a server_tool_use with its
    *_tool_result before the boundary) survive from that partial; everything
    after the boundary is the serving model's own turn and echoes normally. The
    fallback markers are dropped too — the API treats them as ignorable audit
    markers, and anthropic 0.84.0 parses the unknown block type into a
    text-block shell it cannot re-serialize. Because the pre-boundary tool_use
    blocks are gone, stream_worker's tool dispatch naturally executes only the
    serving model's calls. A response with no fallback block is returned
    unchanged (same list object)."""
    last = -1
    for i, block in enumerate(blocks):
        if _block_type(block) == "fallback":
            last = i
    if last < 0:
        return blocks
    pre = blocks[:last]
    result_ids = {_block_field(b, "tool_use_id") for b in pre
                  if (_block_type(b) or "").endswith("_tool_result")}
    kept, kept_use_ids = [], set()
    for block in pre:
        btype = _block_type(block) or ""
        if btype == "text":
            kept.append(block)
        elif btype == "server_tool_use":
            bid = _block_field(block, "id")
            if bid in result_ids:
                kept.append(block)
                kept_use_ids.add(bid)
        elif btype.endswith("_tool_result"):
            if _block_field(block, "tool_use_id") in kept_use_ids:
                kept.append(block)
    kept.extend(b for b in blocks[last + 1:] if _block_type(b) != "fallback")
    return kept


def parse_overflow_counts(msg):
    """Extract (reported_tokens, reported_max) from a context-overflow 400
    message like 'prompt is too long: 1,597,842 tokens > 1,000,000 maximum'.
    Returns (None, None) when the counts don't parse."""
    mt = re.search(r"(\d[\d,]*)\s*tokens\s*>\s*(\d[\d,]*)", msg or "")
    if not mt:
        return None, None
    return (int(mt.group(1).replace(",", "")),
            int(mt.group(2).replace(",", "")))


def parse_output_cap(msg):
    """The model's output ceiling from the 400 an over-large `max_tokens`
    draws — 'max_tokens: 200000 > 64000, which is the maximum allowed number
    of output tokens for claude-haiku-4-5-20251001' (the exact wording, probed
    live 2026-10-11 on Haiku 4.5 and Fable 5.1). None for any other message:
    the overflow text ('prompt is too long: N tokens > M maximum') shares the
    N > M shape but never the max_tokens prefix, so the two cannot be
    confused."""
    mt = re.search(r"max_tokens:\s*(\d[\d,]*)\s*>\s*(\d[\d,]*)", msg or "")
    if not mt:
        return None
    cap = int(mt.group(2).replace(",", ""))
    return cap if cap > 0 else None


def trim_history_for_context(messages, reported_tokens=None, reported_max=None):
    """Drop the oldest conversation rounds IN PLACE so `messages` fits the
    context window after a 400 'prompt is too long'.

    Cuts ONLY at genuine user-turn boundaries — a role=='user' message counts
    as a turn start unless its content carries a tool_result — so a
    tool_use/tool_result pair is never orphaned (itself a 400) and the first
    kept message is always a real user turn. Sizes the cut proportionally when
    the reported <T>/<M> counts are known (target 0.75*M, leaving headroom for
    system prompt, tools, and output), else drops the oldest half. Always keeps
    at least the last two rounds. Returns the number of messages removed
    (0 = nothing safe to drop — even the recent context alone is over budget).
    Ported from SelfBot's `_trim_history_for_context` (same semantics)."""
    def is_turn_start(m):
        if m.get("role") != "user":
            return False
        c = m.get("content")
        if isinstance(c, str):
            return True
        if isinstance(c, list):
            for b in c:
                btype = b.get("type") if isinstance(b, dict) else getattr(b, "type", None)
                return btype != "tool_result"
            return True  # empty list — treat as a turn start
        return True

    starts = [i for i, m in enumerate(messages) if is_turn_start(m)]
    if len(starts) <= 2:
        return 0  # nothing safe to drop — keep the current exchange intact
    max_cut = starts[-2]  # never cut past this: preserve the last two rounds
    if reported_tokens and reported_max and reported_tokens > reported_max:
        target = int(reported_max * 0.75)
        need_remove = reported_tokens - target
        cut_at, removed = 0, 0
        for s in starts[1:]:
            if s > max_cut:
                break
            removed += sum(estimate_content_tokens(messages[i].get("content"))
                           for i in range(cut_at, s))
            cut_at = s
            if removed >= need_remove:
                break
    else:
        cut_at = min(starts[len(starts) // 2], max_cut)  # unknown size — drop the oldest half
    if cut_at <= 0:
        cut_at = min(starts[1], max_cut)  # guarantee at least one round is dropped
    del messages[:cut_at]
    return cut_at


IMAGE_REMOVED_NOTE = ("[image removed: the request had grown past the API's size "
                      "limit — take a fresh screenshot if you need to see it again]")


def strip_old_images(messages, keep=None):
    """Replace the OLDEST image blocks in `messages` with a short text note,
    IN PLACE, so the request fits the API's byte limit after an HTTP 413
    (`request_too_large`: the body is over 32 MB). Returns the number of
    images removed.

    Images are the bytes: a screenshot of a 2560x1440 display, resized to the
    Anthropic cap, is ~1 MB of base64, and the loop keeps every one in the
    history — the chat JustChat_2026-10-13_180525 (Opus 5.5) died on call #33
    with 32 screenshots behind it. The text and tool history stays whole, so
    the model keeps what it SAW; only the pixels of the oldest `n` images
    go, where `n` leaves the newest `keep` images (default: the newest half,
    rounded down, so a 413 removes at least one and the rung converges in a
    few rounds). Images in the FIRST user message — the instruction's
    reference images, attached at run start — are never touched: they are
    the task, not the record. Looks inside tool_result content lists (where
    screenshots live) and at a user turn's own blocks (a reply's attached
    images). A history edit, so on the models that bind thinking blocks to
    the prefix the API drops the earlier ones (unbilled) and the prompt cache
    is rebuilt once."""
    slots = []                          # (container list, index) per image, oldest first
    first_user_seen = False
    for msg in messages:
        if not isinstance(msg, dict) or msg.get("role") != "user":
            continue
        if not first_user_seen:
            first_user_seen = True
            continue
        content = msg.get("content")
        if not isinstance(content, list):
            continue
        for i, block in enumerate(content):
            btype = _block_type(block)
            if btype == "image":
                slots.append((content, i))
            elif btype == "tool_result" and isinstance(block, dict):
                inner = block.get("content")
                if isinstance(inner, list):
                    slots.extend((inner, j) for j, b in enumerate(inner)
                                 if _block_type(b) == "image")
    if not slots:
        return 0
    if keep is None:
        keep = len(slots) // 2
    remove = max(1, len(slots) - max(0, int(keep)))
    for container, i in slots[:remove]:
        container[i] = {"type": "text", "text": IMAGE_REMOVED_NOTE}
    return remove


def responses_usage_dict(usage, cache_write_billed=False):
    """Normalize a Responses-API usage object (OpenAI's shape, which xAI
    shares) into stream_worker's DISJOINT buckets.

    The subtraction is the load-bearing part: the provider reports the cache
    hit under input_tokens_details.cached_tokens as a SUBSET of input_tokens,
    whereas Anthropic's buckets are disjoint. stream_worker prices input at the
    full rate AND cache_read at the cached rate — and since 2026-09-14 writes
    the buckets to the cost log — so handing it the raw overlapping totals
    would double-charge (and double-count) every cached token. Verified live
    2026-07-31 on OpenAI (input_tokens=2714 with cached_tokens=2711 inside it)
    and 2026-09-15 on xAI (the grok-4.6 row whose authoritative cost the table
    rates reproduce ONLY under the subset reading). Clamped so a bad report
    can't go negative.

    `cache_write_tokens` is a subset of input_tokens too (verified live on
    gpt-6-astra 2026-09-06: 2420 of 2423 written on a first call, read back on
    the repeat). Whether it leaves the input bucket depends on the model: the
    OpenAI families before GPT-5.6 do not bill writes (a written token is
    ordinary full-rate input), so it stays put and no cache_creation key is
    emitted; GPT-5.6 and later bill writes at 1.25x, so with
    ``cache_write_billed`` (the caller decides from the pricing row) the
    written tokens move to a disjoint ``cache_creation_input_tokens`` bucket,
    exactly like Anthropic's.

    Returns None when there is no usage to report. Dict fallbacks cover
    older/looser SDK shapes.
    """
    if not usage:
        return None
    total_in = getattr(usage, "input_tokens", 0) or 0
    details = getattr(usage, "input_tokens_details", None)

    def _detail(name):
        if details is None:
            return 0
        return (getattr(details, name, None)
                or (details.get(name) if isinstance(details, dict) else None)
                or 0)

    cached = min(_detail("cached_tokens"), total_in)  # never let a bad report go negative
    out = {
        "input_tokens": total_in - cached,
        "output_tokens": getattr(usage, "output_tokens", 0) or 0,
        "cache_read_input_tokens": cached,
    }
    if cache_write_billed:
        written = min(_detail("cache_write_tokens"), total_in - cached)
        out["input_tokens"] -= written
        out["cache_creation_input_tokens"] = written
    return out


def responses_output_items(response):
    """A COMPLETED Responses-API response's output items as plain dicts, in
    order — the `responses_items` block StreamingMixin._messages_to_responses
    replays verbatim on the run's next call (OpenAI's and xAI's shape alike).
    [] (→ the turn is rebuilt from its text / tool_use blocks, as before) for
    an incomplete or failed response and for any item that will not dump to a
    typed dict.

    Why (2026-09-30, saved chat "BAD _REPEAT"): both providers are called with
    store=False, so between two calls the server remembers NOTHING — the
    model's reasoning, its server-side searches and each message's `phase`
    existed only in this list, and only its text and function calls reached
    the history. gpt-6-luna at Xhigh then met every tool result without the
    reasoning that asked for it, re-derived the situation from scratch
    (inventing a user who "asked if I'm sure", an on-screen clock nobody
    wanted) and spoke the time five times in eight calls. Replaying the items
    — encrypted reasoning included (RESPONSES_REASONING_INCLUDE) — is what
    both providers document for stateless tool loops."""
    status = getattr(response, "status", None)
    if status not in (None, "completed"):
        return []
    items = []
    for item in getattr(response, "output", None) or []:
        try:
            d = (item.model_dump(mode="json", exclude_none=True)
                 if hasattr(item, "model_dump") else dict(item))
        except Exception:
            return []
        if not isinstance(d, dict) or not d.get("type"):
            return []
        items.append(d)
    return items


def responses_replay_refused(error, input_items):
    """True when a Responses-API 400 is about the encrypted reasoning a
    request replayed or asked for, or about a replayed input item. Probed
    live 2026-09-30 with a corrupted ciphertext: OpenAI answers
    `code: invalid_encrypted_content` ("The encrypted content for item rs_…
    could not be verified"); xAI answers {"code": "invalid-argument",
    "error": "Could not decrypt the provided encrypted_content…"} — a body
    the SDK takes no `code` / `param` from — so the text is read for either
    spelling. Otherwise an error whose `param` points at an input item
    carrying the `id` the API gave it: replayed items do, while items rebuilt
    from text / tool_use blocks, user messages and function_call_outputs never
    do — so an error about, say, a bad image in a user message does not
    count."""
    code = getattr(error, "code", None) or ""
    text = str(error).lower()
    if (code == "invalid_encrypted_content" or "encrypted content" in text
            or "encrypted_content" in text):
        return True
    m = re.match(r"input\[(\d+)\]", str(getattr(error, "param", None) or ""))
    if m:
        idx = int(m.group(1))
        items = input_items or []
        return idx < len(items) and isinstance(items[idx], dict) and "id" in items[idx]
    return False


def rotate_log_if_needed(log_path, max_bytes):
    """One-slot size-cap rotation for the append-only runtime logs
    (heartbeat.log, APICostLog_<machine>.txt): past max_bytes the log is atomically
    renamed to <name>.old — replacing the previous archive — and restarts
    with a timestamped marker line. Best-effort: any OSError (no log yet,
    or the archive locked open) skips rotation until the next call, so
    housekeeping can never break the caller. Returns True on rotation."""
    path = Path(log_path)
    try:
        if path.stat().st_size <= max_bytes:
            return False
        path.replace(path.with_name(path.name + ".old"))
        # newline="\n": the cost logs sync cross-platform via OneDrive, and a
        # Windows CRLF marker line would show as ^M in the macOS viewer.
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} log restarted "
                    f"(previous log archived to {path.name}.old)\n")
    except OSError:
        return False
    return True


@contextmanager
def input_wait_timer(app):
    """Accumulate seconds spent blocked on user input into app._input_wait_secs.

    Wraps every dialog wait that parks the streaming thread on the user —
    do_user_prompt, _request_confirmation, and the mail confirms
    (mail_common.confirm_action) — so the cost log's TIME(sec) field measures
    the agent working, not the user's response latency: stream_worker zeroes
    the accumulator at run start and subtracts it from the wall clock at log
    time. The finally path accumulates even when the wrapped wait raises, and
    getattr-defaulting keeps the dialogs callable outside a run (nothing to
    bill the wait against)."""
    started = time.monotonic()
    try:
        yield
    finally:
        app._input_wait_secs = (getattr(app, "_input_wait_secs", 0.0)
                                + (time.monotonic() - started))


# ── A confirmation nobody answered (2026-12-03) ────────────────────────────
# A confirmation dialog of a run started unattended has a time limit
# (safety_mixin's _confirm): when it runs out — or the run was told not to
# ask at all — the action is refused, and the model is told that NO PERSON
# decided. A refusal that reads as a person's "no" is reported to the user as
# one. Pure text, here because two mixins need it and mixins never import
# one another.

NOBODY_DECIDED = "Nobody approved it and nobody refused it."


def confirm_wait_seconds(text):
    """--confirm-wait's value (MyAgent.py): how long a confirmation dialog of
    the run waits for a person. A number of seconds (0 = the dialog is not
    shown: whatever needs confirming is refused at once), or `forever`
    (math.inf) for the wait with no limit. Raises ValueError for anything
    else — argparse's `type=` turns that into a usage error."""
    word = str(text).strip().lower()
    if word == "forever":
        return math.inf
    seconds = float(word)               # ValueError for a word that is no number
    if not 0 <= seconds < math.inf:     # negative, inf, nan
        raise ValueError(f"not a number of seconds: {text!r}")
    return int(seconds) if seconds == int(seconds) else seconds


def unconfirmed_command_text(reason, pattern=""):
    """run_command's result for a command that needed a person's approval and
    got no answer from one: what happened (`reason`), that it was not a
    refusal, and what to do instead — the tools that do a read or a file
    write without a confirmation, or leaving the step out and saying so."""
    needs = (f"The command needs a person's approval (confirm pattern: {pattern})"
             if pattern else "The command needs a person's approval")
    return (f"Not run. {needs}, and {reason}. {NOBODY_DECIDED} Do not send it again "
            "in this run, and do not reword it to get it past the check. If one of your "
            "other tools does the step without an approval (read_file, glob_files, "
            "grep_files for reading and listing; write_file, edit_file for writing a "
            "file), use that tool; otherwise leave the step out and say so in your "
            "final answer.")


def unconfirmed_mail_note(reason):
    """What is added to a mail tool's "user denied: …" result when no person
    denied it (streaming_mixin's _with_confirm_note)."""
    return (f"\n[This was not a person's decision: the action needs a person's "
            f"approval, and {reason}. {NOBODY_DECIDED} Do not try it again in this "
            "run; leave it undone and say so in your final answer.]")


class HTMLTextExtractor(HTMLParser):
    """Strip HTML tags and return plain text."""

    def __init__(self):
        super().__init__()
        self._text = []
        self._skip = False

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self._skip = True

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript"):
            self._skip = False
        if tag in ("p", "br", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "tr"):
            self._text.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self._text.append(data)

    def get_text(self):
        return "".join(self._text).strip()


def extract_text_from_html(html):
    extractor = HTMLTextExtractor()
    extractor.feed(html)
    return extractor.get_text()


class _ToolBlock:
    """Thin wrapper so OpenAI/Gemini dict-based tool blocks expose the same
    .name, .id, .input attribute interface as Anthropic's Pydantic objects."""

    def __init__(self, name, id, input):
        self.name = name
        self.id = id
        self.input = input
        self.type = "tool_use"


# How a camera_capture result's text begins. physical_mixin writes it and
# is_camera_result reads it back, so the two ends share this one constant.
CAMERA_RESULT_MARKER = "Camera photo"
#: view_image's twin (2026-10-13): an image FILE read into the conversation is
#: no click surface either, and the hoisting hint must say so.
FILE_IMAGE_MARKER = "Image file"
_NON_SCREEN_MARKERS = ((CAMERA_RESULT_MARKER, "camera"), (FILE_IMAGE_MARKER, "file"))


def is_camera_result(tc_content):
    """What a tool_result's image is, when it is NOT the screen: "camera" for
    camera_capture's photo, "file" for view_image's file (a block list whose
    first text block opens with the tool's marker), else False. Truthy for
    either kind, so the translators' per-image flags need no change; the
    hint reads the kind to word itself."""
    if not isinstance(tc_content, list):
        return False
    for part in tc_content:
        if isinstance(part, dict) and part.get("type") == "text":
            text = str(part.get("text", ""))
            for marker, kind in _NON_SCREEN_MARKERS:
                if text.startswith(marker):
                    return kind
            return False
    return False


def _non_screen_words(kind, count):
    """(what the image is, the tool, what it shows) for the hint, per kind."""
    if kind == "file":
        what = "the image file" if count == 1 else f"the {count} image files"
        return what, "view_image", "a picture read from a file on disk"
    what = "the camera photo" if count == 1 else f"the {count} camera photos"
    return what, "camera_capture", "the physical scene in front of the camera"


def camera_aware_hint(screen_hint, from_camera):
    """The text introducing tool-result images that a translator hoists into
    a follow-up user message (every provider but Anthropic, which takes images
    inside the tool_result). `screen_hint` is the translator's own screenshot
    wording — "use these pixel coordinates for mouse_click" — and comes back
    UNTOUCHED unless non-screen images are among them: over a photo that
    sentence would send the model clicking at the furniture, over a file at
    the picture. `from_camera` holds one entry per hoisted image, in order:
    False for a screenshot, else the kind `is_camera_result` returned
    ("camera" / "file"; a bare True counts as a camera photo, the shape the
    camera's own tests use)."""
    if not any(from_camera):
        return screen_hint
    count = len(from_camera)
    kinds = [("file" if k == "file" else "camera") if k else None for k in from_camera]
    if all(from_camera):
        present = sorted({k for k in kinds if k}, key=("camera", "file").index)
        if len(present) == 1:
            what, tool, shows = _non_screen_words(present[0], count)
            return (f"Below is {what} returned by the {tool} tool above: {shows}, "
                    "NOT the screen. Describe or reason about what it shows; never "
                    f"use coordinates read from {'an image file' if present[0] == 'file' else 'a camera photo'} "
                    "for mouse_click.")
        return (f"Below are the {count} images returned by the camera_capture / "
                "view_image tools above: camera photos and image files, NOT the "
                "screen. Describe or reason about what they show; never use "
                "coordinates read from them for mouse_click.")
    parts = []
    for kind in ("camera", "file"):
        nums = [str(i + 1) for i, k in enumerate(kinds) if k == kind]
        if not nums:
            continue
        noun = "camera photo" if kind == "camera" else "image file"
        tool = "camera_capture" if kind == "camera" else "view_image"
        if len(nums) == 1:
            article = "a" if kind == "camera" else "an"
            parts.append(f"image {nums[0]} is {article} {noun} ({tool})")
        else:
            parts.append(f"images {', '.join(nums)} are {noun}s ({tool})")
    which = " and ".join(parts)
    if all(k != "file" for k in kinds):
        # The camera-only wording, byte-identical to before view_image.
        photos = [str(i + 1) for i, cam in enumerate(from_camera) if cam]
        which = (f"image {photos[0]} is a camera photo" if len(photos) == 1
                 else f"images {', '.join(photos)} are camera photos")
        return (f"{screen_hint} EXCEPTION: of the {count} images below, {which} "
                "(camera_capture) — the physical scene in front of the camera, not the "
                "screen. Never use coordinates read from a camera photo for mouse_click.")
    return (f"{screen_hint} EXCEPTION: of the {count} images below, {which} — not "
            "the screen. Never use coordinates read from a camera photo or an image "
            "file for mouse_click.")


_SCREENSHOT_DIMS_RE = re.compile(r"\((\d+)x(\d+)(?:\s+pixels)?\)")


def screenshot_dims_hint(texts):
    """" (WxH pixels)" from the first of `texts` that carries a screenshot's
    parenthesised size — the shape do_screenshot's result text writes and a
    camera photo's / view_image's deliberately never does — else "". The
    caller orders `texts`: the Responses and Kimi translators walk their wire
    list newest first, Ollama and Gemini this turn's text parts in order."""
    for text in texts:
        m = _SCREENSHOT_DIMS_RE.search(text)
        if m:
            return f" ({m.group(1)}x{m.group(2)} pixels)"
    return ""


def screenshot_hint(texts):
    """The sentence the Responses, Kimi and Ollama translators put before the
    screenshot images they hoist out of a tool_result into a follow-up user
    message (Gemini words its own — gemini_mixin), with the screenshot's size
    from `screenshot_dims_hint(texts)`. Word for word the text each translator
    carried before 2026-10-19; `camera_aware_hint` rewords it over a photo or
    an image file."""
    dims_hint = screenshot_dims_hint(texts)
    return (
        f"Below is the screenshot image{dims_hint} returned by the "
        "screenshot tool above. COORDINATE SYSTEM: the top-left pixel "
        "is (0, 0), X increases rightward, Y increases downward. "
        "When calling mouse_click, use the pixel (x, y) coordinates "
        "as they appear in THIS image — they are automatically "
        "scaled to actual screen coordinates."
    )


def tool_use_blocks(tool_calls_acc, block_id):
    """The function calls one streamed turn accumulated, as the Anthropic-style
    tool_use blocks the loop executes, in output order. `tool_calls_acc` maps an
    output index to the call's record — `name`, the streamed `arguments` JSON
    text (parsed here; text that is not JSON rides along as {"_raw": ...}, so
    the model sees what it sent) and whichever id field its API uses, which
    `block_id(record, index)` reads: Responses carries `call_id`, Chat
    Completions `id` (Kimi falls back to a synthesised one)."""
    blocks = []
    for idx in sorted(tool_calls_acc.keys()):
        tc = tool_calls_acc[idx]
        try:
            parsed_args = json.loads(tc["arguments"]) if tc["arguments"] else {}
        except json.JSONDecodeError:
            parsed_args = {"_raw": tc["arguments"]}
        blocks.append({
            "type": "tool_use",
            "id": block_id(tc, idx),
            "name": tc["name"],
            "input": parsed_args,
        })
    return blocks


_DRIVE_LETTER_RE = re.compile(r"^[A-Za-z]:[\\/]")


def note_served_models(owner, provider, model_ids):
    """Record on `owner` every model id `provider`'s live listing SERVES,
    before the picker's filters hide retiring / deprecated ids (None: the
    fetch failed, so nothing is known). _restore_model_params keeps a pinned
    model found here although the picker hides it — the retirement policy:
    picker and pricing drop a retiring model at once, but its param wiring
    stays so a pinned instruction runs until the provider's real shutdown."""
    served = getattr(owner, "_served_model_ids", None)
    if served is None:
        served = owner._served_model_ids = {}
    served[provider] = None if model_ids is None else set(model_ids)


def normalize_save_path(path, home=None, param="save_to"):
    """Make a model-supplied save path usable on this machine.

    Models sometimes hallucinate a path from the wrong OS — e.g. grok wrote
    an email attachment to C:\\Users\\...\\Temp\\INV.pdf on macOS (2026-07-23),
    which created a literal ``C:/`` directory tree inside the repo. Expands
    ``~``; on POSIX, a drive-letter path is redirected to ``~/Temp/<basename>``.

    Returns ``(usable_path, note)`` — ``note`` is "" when nothing was
    redirected, else a sentence for the tool result so the model learns where
    the file actually went; it names the tool's own argument (``param``: the
    mail tools' save_to, camera_capture's save_path). ``home`` overrides ``~``
    for tests.
    """
    home = home or os.path.expanduser("~")
    expanded = os.path.expanduser(path)
    if os.name != "nt" and _DRIVE_LETTER_RE.match(expanded):
        rest = _DRIVE_LETTER_RE.sub("", expanded).replace("\\", "/").rstrip("/")
        basename = rest.rsplit("/", 1)[-1]
        redirected = os.path.join(home, "Temp", basename or "attachment.bin")
        return redirected, (
            f"note: {param} {path!r} is a Windows path, invalid on this "
            f"machine — saved to {redirected} instead"
        )
    return expanded, ""
