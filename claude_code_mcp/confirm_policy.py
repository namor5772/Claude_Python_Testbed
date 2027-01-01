"""Who answers a MyAgent confirmation when the client is Claude Code.

The pure half of server.py: no MyAgent, no MCP SDK, nothing done at import, so
the tests load it by path (tests/test_mcp_confirm_policy.py). server.py reads
the policy once, hands every confirmation to `decide` with the tool being
called and the client that called it, and marks tools/list with `tool_meta`.

In MyAgent a person confirms a mail send, reply, draft send, trash or label
deletion, and a shell command that matches a confirm pattern. MyAgent's dialog
cannot open in the server, so the answer is a policy - MYAGENT_MCP_CONFIRM:

  prompt  The default since 2027-01-01. The mail tools that ALWAYS confirm
          (MyAgent's three *_CONFIRM_TOOLS lists, fifteen that day) carry
          `_meta["anthropic/requiresUserInteraction"]: true` in tools/list.
          Claude Code shows its permission prompt on every call of such a
          tool - in every permission mode, `auto` and `bypassPermissions`
          included, with no "don't ask again", and an allow rule does not
          skip it - and refuses the call where nobody can answer (`-p`,
          `dontAsk`). A call that arrives was therefore put to a person, and
          the confirmation is granted: one keypress, as MyAgent's dialog is
          one click. Granted only to a client known to honour the marker
          (`client_prompts`); any other client is refused, as everything was
          before. Still refused under this policy, because the marker is per
          TOOL and these confirm only for some inputs: a run_command that
          matches a confirm pattern, and a mail confirmation reached through
          a tool that is not marked (a move to Trash or Spam by a
          *_modify_labels tool asks under the *_trash key).
  allow   Every confirmation granted and nothing marked: Claude Code's own
          permission prompt, where the session shows one, is the only gate.
  deny    Every confirmation refused and nothing marked - the default until
          2027-01-01.

A refusal is never a person's decision, and `decide` returns its reason in
the shape MyAgent's own "nobody decided" texts take (helpers.unconfirmed_...:
"... needs a person's approval, and {reason}."), which server.py leaves where
MyAgent's dispatcher looks for it.
"""
import re
from typing import NamedTuple

ENV_VAR = "MYAGENT_MCP_CONFIRM"
ALLOW, PROMPT, DENY = "allow", "prompt", "deny"
POLICIES = (ALLOW, PROMPT, DENY)
DEFAULT_POLICY = PROMPT

# What Claude Code reads in a tool's tools/list entry. The value must be the
# JSON boolean true; anything else is ignored.
MARKER = "anthropic/requiresUserInteraction"

# The client a marked tool's call is granted to. "claude-code" is the name
# Claude Code sends at initialize (read 2027-01-01 from 2.1.358). The floor is
# 2.1.292 (2026-10-06): from that release the documentation's statement holds
# in full - no permission mode, no allow rule, no hook answering "allow" and
# no mod's tool.check approval skips a marked tool's prompt (the permissions
# page names 2.1.292 for the last of these; the release notes first name the
# marker in 2.1.246, 2026-08-25). Measured on 2.1.358 with a probe server: the
# marked tool was refused in `-p` runs under `auto` with an allow rule and
# under `bypassPermissions`, while its unmarked twin ran. An older client, or
# one of another name, may not know the marker or may let something skip its
# prompt - it is refused, never trusted. Raise the floor here if a later
# release turns out not to hold.
#
# What no floor covers: code the USER installs into Claude Code. A mod's own
# calls ($.mcp.call) raise no permission prompt, by Claude Code's design since
# 2.1.321, and an Agent SDK application answers for its user in canUseTool. A
# call of either kind arrives here like a prompted one.
PROMPTING_CLIENT = "claude-code"
PROMPTING_SINCE = (2, 1, 292)


class Decision(NamedTuple):
    granted: bool
    note: str     # the line for the result's "MyAgent notes:"
    reason: str   # '' when granted; else why no person was asked


def policy_of(value):
    """The policy a MYAGENT_MCP_CONFIRM value names. Unset or empty is the
    default; a value that is none of the three is DENY - a typing mistake
    must never open a gate."""
    text = str(value or "").strip().lower()
    if not text:
        return DEFAULT_POLICY
    return text if text in POLICIES else DENY


def version_tuple(text):
    """'2.1.358' -> (2, 1, 358). None when the text does not begin with
    three numbers, so a version that cannot be read is never "new enough"."""
    found = re.match(r"\s*v?(\d+)\.(\d+)\.(\d+)", str(text or ""))
    return tuple(int(part) for part in found.groups()) if found else None


def version_text(version=PROMPTING_SINCE):
    return ".".join(str(part) for part in version)


def client_prompts(name, version):
    """Whether this client is known to ask a person before every call of a
    marked tool: Claude Code, at or after PROMPTING_SINCE."""
    if str(name or "").strip().lower() != PROMPTING_CLIENT:
        return False
    found = version_tuple(version)
    return found is not None and found >= PROMPTING_SINCE


def is_marked(policy, tool, prompted):
    """Whether `tool` carries the marker in tools/list: under `prompt` only,
    and only a tool that always confirms. Under `allow` a marker would bring
    back the prompt the setting exists to skip; under `deny` it would ask a
    person about a call that is then refused."""
    return policy == PROMPT and tool in prompted


def tool_meta(policy, tool, prompted):
    """The `_meta` of a tool's tools/list entry, or None for an entry that
    takes none."""
    return {MARKER: True} if is_marked(policy, tool, prompted) else None


def client_text(name, version):
    """The client in words, for a refusal: 'mcp 0.1.0', or what to call one
    that did not say."""
    text = " ".join(part for part in (str(name or "").strip(), str(version or "").strip()) if part)
    return text or "a client that did not name itself"


def decide(policy, tool, prompted, client_name, client_version, label, detail):
    """One confirmation: granted or not, the line for the result's notes, and
    - when refused - why no person was asked.

    `tool` is the tool the CLIENT called, never the key a confirmation asks
    under: a move to Trash by proton_modify_labels asks as proton_trash, and
    granting by that key would grant a call no prompt was shown for.
    `label` and `detail` name the confirmation as MyAgent's dialog would
    ("Proton proton_send", "Send a Proton email from ...?")."""
    if policy == ALLOW:
        return Decision(True, (f"⚠ {label} granted without MyAgent's dialog ({detail}); "
                               "Claude Code's permission prompt is the gate here"), "")
    if policy != PROMPT:
        return Decision(False, (
            f"⚠ {label} refused ({detail}): this server is set to refuse every "
            f"confirmation ({ENV_VAR}={DENY}). For a command, use Claude Code's own Bash tool."),
            f"this server is set to refuse every confirmation ({ENV_VAR}={DENY})")
    if tool not in prompted:
        return Decision(False, (
            f"⚠ {label} refused ({detail}): MyAgent would ask for confirmation here and no "
            "dialog can open in Claude Code. For a command, use Claude Code's own Bash tool; "
            "a mail action is asked about only through its own tool (a send, a reply, a "
            f"trash - not a move by a modify_labels tool). {ENV_VAR}={ALLOW} lets this server "
            "grant every confirm."),
            "MyAgent's dialog cannot open in Claude Code")
    if not client_prompts(client_name, client_version):
        who = client_text(client_name, client_version)
        return Decision(False, (
            f"⚠ {label} refused ({detail}): the client ({who}) is not a Claude Code known to "
            f"ask a person before this tool runs ({version_text()} or later). Update Claude "
            "Code; for one call the user asked for, see \"One call granted\" in "
            f"claude_code_mcp/README.md. {ENV_VAR}={ALLOW} lets this server grant every confirm."),
            (f"this server cannot tell that a person was asked - the client is {who}, not "
             f"Claude Code {version_text()} or later"))
    return Decision(True, f"⚠ {label} granted on Claude Code's approval prompt ({detail})", "")


def _joined(words):
    words = list(words)
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def instructions(policy, prompted):
    """What the server tells a model at initialize (Claude Code passes a
    server's instructions to the model; it reads the first 4,096 characters).
    The tool descriptions are MyAgent's own and promise MyAgent's dialog, so
    this is where a model learns what a confirmation is HERE."""
    head = ("MyAgent's own tools - the user's desktop agent - served without MyAgent's window.\n\n"
            "Confirmations. In MyAgent a person confirms a mail send, reply, draft send, trash "
            "or label deletion, and a shell command that matches a confirm pattern. MyAgent's "
            "dialog cannot open here. ")
    if policy == ALLOW:
        return head + (
            f"This server grants every one of them without asking ({ENV_VAR}={ALLOW}), so "
            "Claude Code's own permission prompt, where the session shows one, is the only "
            "check: send or trash mail, or run such a command, only when the user asked for it.")
    if policy != PROMPT:
        return head + (
            f"This server refuses every one of them ({ENV_VAR}={DENY}). Such a refusal is not a "
            "person's decision. For a command, use Claude Code's own shell tool; for a mail "
            "action, say that it was not done.")
    families = sorted({name.split("_", 1)[0] for name in prompted})
    actions = sorted({name.split("_", 1)[1] for name in prompted})
    return head + (
        "Instead:\n"
        f"- The {len(prompted)} mail tools that always confirm ({_joined(actions)} of "
        f"{_joined(families)}) are marked so that Claude Code shows the user its approval "
        "prompt on every call, in every permission mode. That prompt is the confirmation: for "
        "an action the user asked for, call the tool - no second question in the conversation "
        "is needed. A call the user declines was a person's decision; do not retry it.\n"
        "- Where nobody can answer a prompt (a -p run), Claude Code refuses those tools.\n"
        "- Every other confirmation is refused by this server, and such a refusal is NOT a "
        "person's decision: a run_command that matches a confirm pattern (use Claude Code's "
        "own shell tool for the command), and a mail action reached through another tool (a "
        "move to Trash or Spam by a modify_labels tool - use the account's trash tool).")
