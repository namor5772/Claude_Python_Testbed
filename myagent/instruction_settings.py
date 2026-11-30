"""The per-instruction settings of 2026-11-29 — Hands-free and Memory — and
of 2026-11-30 — the system prompt — as every place that carries an
instruction's settings needs them.

An instruction's settings travel through many hands: the editor's SAVE, the
state file's snapshot of the applied instruction, a page selection, CLEAR, the
[X] that puts a browsed-away environment back, the `-l` launch, and the
manage_instructions tool. Each earlier setting was written into each of those
by hand, and a site that was missed lost the setting somewhere (the reason
tests/test_voice.py pins every one of Announce's lines). These four are kept
in one table instead, with the two directions as two functions, so a site
carries all of them or none:

    hands_free     bool  the Agent Request dialog listens while it waits
    memory         bool  runs are told, and add to, a memory
    memory_name    str   which one: '' the shared memory, else its name
    system_prompt  str   which system prompt: '' the built-in one, else the
                         name of one of the named prompts (agent_prompts.py)

Live they are `hands_free` and `memory_enabled` (Tk BooleanVars) and
`memory_name` and `agent_prompt_name` (strs) on the app — the last is not
called `system_prompt` because that attribute is the prompt's TEXT. A host
without them — a bare test host, the MCP server's stand-in — is left alone
and reads as the defaults.

Pure: no Tk import, no provider, nothing but the two modules' name rules.
"""

from myagent import agent_prompts, memory

# key in a store entry -> its value when the entry has none
DEFAULTS = {"hands_free": False, "memory": False, "memory_name": "", "system_prompt": ""}
KEYS = tuple(DEFAULTS)


def of_entry(entry):
    """The four settings as a store entry (or a state-file snapshot) holds
    them, defaults where it has none."""
    entry = entry if isinstance(entry, dict) else {}
    return {"hands_free": bool(entry.get("hands_free", False)),
            "memory": bool(entry.get("memory", False)),
            "memory_name": str(entry.get("memory_name") or ""),
            "system_prompt": str(entry.get("system_prompt") or "")}


def of_host(host):
    """The live settings, shaped as an entry stores them."""
    hands_free = getattr(host, "hands_free", None)
    enabled = getattr(host, "memory_enabled", None)
    return {"hands_free": bool(hands_free.get()) if hands_free is not None else False,
            "memory": bool(enabled.get()) if enabled is not None else False,
            "memory_name": str(getattr(host, "memory_name", "") or ""),
            "system_prompt": str(getattr(host, "agent_prompt_name", "") or "")}


def apply(host, entry):
    """Make an entry's settings the live ones ({} gives the defaults)."""
    values = of_entry(entry)
    hands_free = getattr(host, "hands_free", None)
    if hands_free is not None:
        hands_free.set(values["hands_free"])
    enabled = getattr(host, "memory_enabled", None)
    if enabled is not None:
        enabled.set(values["memory"])
        host.memory_name = values["memory_name"]
    if hasattr(host, "agent_prompt_name"):
        host.agent_prompt_name = values["system_prompt"]


def from_params(params):
    """What a manage_instructions call asks for: (the keys it gave with their
    values, '') or ({}, an error text). "shared" as a memory_name is the word
    for the shared memory, as it is in manage_memories, and "default" as a
    system_prompt the word for the built-in prompt. Whether a named prompt
    EXISTS is the caller's to check: this module reads no folder."""
    given = {}
    for key in ("hands_free", "memory"):
        value = params.get(key)
        if value is None:
            continue
        if not isinstance(value, bool):
            return {}, f"Error: '{key}' must be true or false."
        given[key] = value
    name = params.get("memory_name")
    if name is not None:
        if not isinstance(name, str):
            return {}, "Error: 'memory_name' must be a string."
        name = " ".join(name.split())
        if name.lower() == memory.SHARED_LABEL:
            name = memory.SHARED
        problem = memory.name_problem(name)
        if problem:
            return {}, f"Error: {problem}"
        given["memory_name"] = name
    prompt = params.get("system_prompt")
    if prompt is not None:
        if not isinstance(prompt, str):
            return {}, "Error: 'system_prompt' must be a string."
        prompt = " ".join(prompt.split())
        if prompt.lower() == agent_prompts.DEFAULT_LABEL.lower():
            prompt = agent_prompts.DEFAULT
        problem = agent_prompts.name_problem(prompt)
        if problem:
            return {}, f"Error: {problem}"
        given["system_prompt"] = prompt
    return given, ""
