"""Named system prompts for MyAgent's instructions (2026-11-30) — the files.

Every run used to be sent the one built-in system prompt
(constants.DEFAULT_SYSTEM_PROMPT), with the skills and the memory appended.
An instruction can now name a system prompt of its own instead: the entry's
`system_prompt` is the name, '' the built-in one. A named prompt is a text
file, `<root>/<name>.md`, in the shared folder beside the instructions that
name it (constants.AGENT_PROMPTS_DIR), so instructions that give the same
name share it and every synced machine has it.

A named prompt REPLACES the built-in text; the instruction's enabled skills,
the on-demand listing and its memory are appended to it exactly as they are
to the built-in one (skills_mixin._compose_system_prompt, memory_mixin).

This module is the files and the names alone: no Tk, no provider, stdlib
only. The app's side — the run hook, the editor's Prompt box, the System
Prompts window — is prompt_mixin.py. Modelled on memory.py, and much smaller:
a prompt is written by its owner, never by a run, so there is no diary, no
lock and no earlier states.

SelfBot's saved system prompts (system_prompts.json, environment bundles) are
another thing and another store.
"""

import os
import re
import tempfile

# The built-in prompt as an entry names it, and as a person reads it.
DEFAULT = ""
DEFAULT_LABEL = "Default"
EXTENSION = ".md"
NAME_MAX = 40
_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9 _-]*[A-Za-z0-9_-])?")
# Not names: the built-in prompt's word, and what Windows will not have as a
# file's name whatever its extension.
_RESERVED = {"default", "con", "prn", "aux", "nul",
             *(f"com{n}" for n in range(1, 10)), *(f"lpt{n}" for n in range(1, 10))}


def label(name):
    """A prompt's name as shown: the built-in one is "Default"."""
    return name or DEFAULT_LABEL


def name_problem(name):
    """Why `name` will not do as a system prompt's name, or '' when it will.
    '' itself is the built-in prompt and is fine."""
    if name == DEFAULT:
        return ""
    if not isinstance(name, str):
        return "A system prompt's name must be text."
    if len(name) > NAME_MAX:
        return f"A system prompt's name is at most {NAME_MAX} characters."
    if not _NAME.fullmatch(name):
        return ("A system prompt's name is letters, digits, spaces, - and _, "
                "beginning with a letter or a digit.")
    if name.lower() in _RESERVED:
        return f"'{name}' cannot be a system prompt's name."
    return ""


def prompt_of(entry):
    """The system prompt an instruction's entry names: '' for the built-in
    one — also for an entry with none, and for a name that will not do (a
    hand-edited store: the run then says so and uses the built-in prompt)."""
    name = entry.get("system_prompt") if isinstance(entry, dict) else None
    name = name if isinstance(name, str) else ""
    return "" if name_problem(name) else name


def names(root):
    """The named prompts there are, in A-Z order ([] with no folder yet)."""
    try:
        found = os.listdir(root)
    except OSError:
        return []
    out = []
    for file in found:
        stem, extension = os.path.splitext(file)
        if extension.lower() == EXTENSION and stem and not name_problem(stem):
            out.append(stem)
    return sorted(out, key=str.lower)


def find(root, name):
    """The name as it is on disk — names are one whatever their capitals, as
    files are on Windows and macOS — or '' when there is no such prompt."""
    wanted = (name or "").lower()
    if not wanted:
        return ""
    for existing in names(root):
        if existing.lower() == wanted:
            return existing
    return ""


def path(root, name):
    return os.path.join(root, name + EXTENSION)


def read(root, name):
    """A named prompt's text. Raises OSError when it cannot be read and
    ValueError when there is no prompt of that name."""
    existing = find(root, name)
    if not existing:
        raise ValueError(f"there is no system prompt named '{name}'")
    with open(path(root, existing), encoding="utf-8") as file:
        return file.read()


def write(root, name, text):
    """Create or replace a named prompt; returns the name as it is on disk.
    Written beside the file and moved over it, so a reader — a run starting
    on this or a synced machine — never finds half a prompt. Raises
    ValueError for a name that will not do or a text that is empty, OSError
    when the folder cannot be written."""
    problem = name_problem(name)
    if problem or not name:
        raise ValueError(problem or "A system prompt needs a name.")
    if not (text or "").strip():
        raise ValueError("A system prompt cannot be empty.")
    os.makedirs(root, exist_ok=True)
    name = find(root, name) or name
    handle, temporary = tempfile.mkstemp(dir=root, prefix=".writing-", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as file:
            file.write(text.strip() + "\n")
        os.replace(temporary, path(root, name))
    except BaseException:
        try:
            os.remove(temporary)
        except OSError:
            pass
        raise
    return name


def delete(root, name):
    """Remove a named prompt; True when there was one."""
    existing = find(root, name)
    if not existing:
        return False
    os.remove(path(root, existing))
    return True


def users(instructions, name):
    """The instructions that name this prompt ('' = the built-in one), A-Z."""
    wanted = (name or "").lower()
    return sorted((instruction for instruction, entry in (instructions or {}).items()
                   if prompt_of(entry).lower() == wanted), key=str.lower)


def words(text):
    count = len((text or "").split())
    return f"{count:,} word{'' if count == 1 else 's'}"
