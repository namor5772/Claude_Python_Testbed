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

This module is the files, the names and the `manage_system_prompts` tool's
wording: no Tk, no provider, stdlib only. The app's side — the run hook, the
editor's Prompt box, the System Prompts window, the tool's dispatch — is
prompt_mixin.py. Modelled on memory.py, and much smaller: no diary and no
lock. A prompt can be rewritten or deleted by a run (the tool), so the text
it had before each change is kept: `<root>/versions/<name>.<UTC stamp>.md`,
the last VERSIONS_KEPT of each.

SelfBot's saved system prompts (system_prompts.json, environment bundles) are
another thing and another store.
"""

import os
import re
import shutil
import tempfile
import time

# The built-in prompt as an entry names it, and as a person reads it.
DEFAULT = ""
DEFAULT_LABEL = "Default"
EXTENSION = ".md"
NAME_MAX = 40
# The texts a prompt had before its changes: a folder inside the prompts'
# own (names() lists files, so it is never taken for a prompt).
VERSIONS_DIRNAME = "versions"
VERSIONS_KEPT = 20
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
    existing = find(root, name)
    name = existing or name
    if existing:
        keep(root, existing, unless=text.strip() + "\n")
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
    keep(root, existing)
    os.remove(path(root, existing))
    return True


def versions(root, name):
    """The earlier texts kept of a prompt (also of one since deleted),
    oldest first: full paths."""
    folder = os.path.join(root, VERSIONS_DIRNAME)
    prefix = (name or "").lower() + "."
    try:
        found = [file for file in os.listdir(folder)
                 if file.lower().startswith(prefix) and file.lower().endswith(EXTENSION)
                 and file[len(prefix):-len(EXTENSION)].replace("-", "").isalnum()]
    except OSError:
        return []
    return [os.path.join(folder, file) for file in sorted(found, key=str.lower)]


def keep(root, name, unless=None):
    """Put the prompt's present text among its earlier ones before it is
    replaced or deleted (not when the new text, `unless`, is the same). Never
    in the way of the change itself: a copy that cannot be made is skipped."""
    try:
        with open(path(root, name), encoding="utf-8") as file:
            now = file.read()
        if unless is not None and now == unless:
            return
        folder = os.path.join(root, VERSIONS_DIRNAME)
        os.makedirs(folder, exist_ok=True)
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        # A counter after the stamp, always, and one past the highest there
        # is for this second: changes within one second must still sort in
        # the order they were made, also once the oldest have been removed.
        head = f"{name}.{stamp}-".lower()
        taken = [os.path.basename(old).lower() for old in versions(root, name)]
        counts = [int(file[len(head):-len(EXTENSION)]) for file in taken
                  if file.startswith(head) and file[len(head):-len(EXTENSION)].isdigit()]
        target = os.path.join(folder, f"{name}.{stamp}-{max(counts, default=0) + 1:03d}{EXTENSION}")
        shutil.copyfile(path(root, name), target)
        for old in versions(root, name)[:-VERSIONS_KEPT]:
            os.remove(old)
    except OSError:
        pass


def users(instructions, name):
    """The instructions that name this prompt ('' = the built-in one), A-Z."""
    wanted = (name or "").lower()
    return sorted((instruction for instruction, entry in (instructions or {}).items()
                   if prompt_of(entry).lower() == wanted), key=str.lower)


def words(text):
    count = len((text or "").split())
    return f"{count:,} word{'' if count == 1 else 's'}"


# ── The manage_system_prompts tool ─────────────────────────────────────────

ACTIONS = ("list", "read", "create", "update", "copy", "delete")


def _named(params, key):
    """A name a call gave under `key`: (name, '') — '' for the built-in
    prompt, also when it says "default" — (None, '') when it gave none, or
    (None, an error text)."""
    value = params.get(key)
    if value is None:
        return None, ""
    if not isinstance(value, str):
        return None, f"Error: '{key}' must be a string."
    name = " ".join(value.split())
    if name.lower() == DEFAULT_LABEL.lower():
        name = DEFAULT
    problem = name_problem(name)
    if problem:
        return None, f"Error: {problem}"
    return name, ""


def manage(root, instructions, own, params, default_text):
    """The manage_system_prompts tool: look at the named system prompts and
    write, copy and delete them. `own` is the prompt of the run that is
    calling ('' the built-in one), `default_text` the built-in prompt's text,
    which can be read and copied from and never changed. Returns the text the
    model is given; nothing is written when it begins "Error:"."""
    if not isinstance(params, dict):
        return "Error: the tool takes an object with an 'action'."
    action = params.get("action")
    if action not in ACTIONS:
        return f"Error: 'action' must be one of {', '.join(ACTIONS)}."
    own = find(root, own) or own or DEFAULT

    def body(name):
        return default_text if not name else read(root, name)

    def used(name):
        return users(instructions, name)

    if action == "list":
        default_users = used(DEFAULT)
        lines = ["System prompts:",
                 f"- {DEFAULT_LABEL} (built in, {words(default_text)}): used by every "
                 "instruction that names no other"
                 + (f" ({len(default_users)} now)" if default_users else "")
                 + (" - this run's" if not own else "")]
        for name in names(root):
            try:
                size = words(read(root, name))
            except OSError:
                size = "unreadable"
            lines.append(f"- {name} ({size}): used by {', '.join(used(name)) or 'no instruction'}"
                         + (" - this run's" if name.lower() == own.lower() else ""))
        return "\n".join(lines)

    name, problem = _named(params, "name")
    if problem:
        return problem
    try:
        if action == "read":
            name = own if name is None else name
            if name and not find(root, name):
                return f"Error: there is no system prompt named '{name}'."
            name = find(root, name) or name
            text = body(name).strip()
            return f"System prompt '{label(name)}' ({words(text)}):\n\n{text}"

        if action == "copy":
            name = own if name is None else name
            if name and not find(root, name):
                return f"Error: there is no system prompt named '{name}'."
            new_name, problem = _named(params, "new_name")
            if problem:
                return problem
            if not new_name:
                return "Error: 'new_name' is required for copy, and cannot be the built-in prompt."
            if find(root, new_name):
                return f"Error: there is a system prompt named '{find(root, new_name)}' already."
            write(root, new_name, body(find(root, name) or name))
            return (f"System prompt '{new_name}' created as a copy of '{label(name)}'. An "
                    "instruction is sent it once its system_prompt is set to that name "
                    "(manage_instructions).")

        if name is None:
            return f"Error: 'name' is required for {action}."
        if not name:
            return ("Error: the built-in prompt cannot be changed or deleted. Copy it "
                    "(action copy, name 'default', new_name ...) and change the copy.")
        existing = find(root, name)

        if action == "delete":
            if not existing:
                return f"Error: there is no system prompt named '{name}'."
            left = used(existing)
            delete(root, existing)
            return (f"System prompt '{existing}' deleted; the text it had is kept among its "
                    "earlier ones."
                    + (f" {', '.join(left)} still name it and will be sent the built-in prompt, "
                       "with a warning at each run, until given another." if left else ""))

        content = params.get("content")
        if not isinstance(content, str) or not content.strip():
            return f"Error: 'content' is required for {action}: the prompt's whole text."
        if action == "create":
            if existing:
                return (f"Error: there is a system prompt named '{existing}' already. Use "
                        "update to replace its text.")
            write(root, name, content)
            return (f"System prompt '{name}' created ({words(content)}). An instruction is "
                    "sent it once its system_prompt is set to that name (manage_instructions).")
        if not existing:
            return (f"Error: there is no system prompt named '{name}'. Use create to "
                    "make it.")
        write(root, existing, content)
        return (f"System prompt '{existing}' updated ({words(content)}); the text it had is "
                "kept among its earlier ones. It reaches the next run of each instruction "
                "that names it"
                + (": this run keeps the text it started with." if existing.lower() == own.lower()
                   else "."))
    except (OSError, ValueError) as error:
        return f"Error: that could not be done: {error}"
