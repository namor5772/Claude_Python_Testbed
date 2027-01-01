"""Third zero-token pass: who answers a confirmation, over the wire.

No mail is sent and nothing is deleted. The one call that is GRANTED names an
account that does not exist, an attachment that does not exist and a
recipient at .invalid, so it ends in an error after the confirmation and
before any connection; every other call is refused.

  default (prompt)  the mail tools that always confirm carry Claude Code's
                    approval marker and no other tool does; the server's
                    instructions say what a confirmation is here; a marked
                    call is granted to a Claude Code that honours the marker
                    and refused to an older one and to any other client, the
                    result saying that no person decided; a confirm-pattern
                    command, and a move to Trash by modify_labels, are
                    refused whoever asks.
  deny              nothing marked, everything refused.
  allow             nothing marked, the call granted.
  a value that is none of the three is deny.
"""
import asyncio
import os
import sys
import tempfile

import mcp.types as types
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import confirm_policy as cp  # this folder heads sys.path: the script is run from it by path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # a cp1252 console cannot print "⚠" (see smoke.py)
FLOOR = cp.PROMPTING_SINCE
CLAUDE = (cp.PROMPTING_CLIENT, cp.version_text())                      # the oldest Claude Code a marked call is granted to
OLD_CLAUDE = (cp.PROMPTING_CLIENT, cp.version_text(FLOOR[:2] + (FLOOR[2] - 1,)))
OTHER = ("smoke3", "1.0")
FIFTEEN = sorted(f"{family}_{action}" for family in ("gmail", "proton", "outlook")
                 for action in ("send", "reply", "send_draft", "trash", "delete_label"))
NOBODY = "Nobody approved it and nobody refused it."
ACCOUNT = "smoke3-no-such-account"


def text_of(res):
    return "\n".join(c.text for c in res.content if c.type == "text")


async def with_server(policy, client, work):
    """Spawn server.py with the whole environment (see smoke.py) and the
    given policy (None = the variable unset), as a client of the given name."""
    env = dict(os.environ)
    env.pop(cp.ENV_VAR, None)
    if policy is not None:
        env[cp.ENV_VAR] = policy
    params = StdioServerParameters(command=sys.executable, args=[os.path.join(HERE, "server.py")], env=env)
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w, client_info=types.Implementation(name=client[0], version=client[1])) as s:
            init = await s.initialize()
            tools = (await s.list_tools()).tools
            marked = sorted(t.name for t in tools if (t.meta or {}).get(cp.MARKER) is True)
            print(f"\n== policy {policy or 'unset'}, client {' '.join(client)}: {len(tools)} tools, {len(marked)} marked")
            return await work(s, init, marked)


async def main():
    tmp = tempfile.mkdtemp(prefix="myagent-mcp-smoke3-")
    os.makedirs(os.path.join(tmp, "sub"))
    send = {"account": ACCOUNT, "to": "nobody@example.invalid", "subject": "smoke3",
            "body": "never sent", "attachments": [os.path.join(tmp, "no-such-file.bin")]}
    move = {"account": ACCOUNT, "uids": ["1"], "add_to": "Trash"}

    async def called(s, name, arguments):
        txt = text_of(await s.call_tool(name, arguments))
        print(txt)
        return txt

    async def send_refused(s, why):
        txt = await called(s, "proton_send", send)
        assert "user denied" in txt and "not a person's decision" in txt and NOBODY in txt, "a refusal must say nobody decided"
        assert "proton_send granted" not in txt and why in txt and cp.ENV_VAR in txt, why

    async def send_granted(s, how):
        txt = await called(s, "proton_send", send)
        assert how in txt and "user denied" not in txt, how
        assert "attachment not found" in txt, "the granted call must end at its missing attachment"

    async def command_refused(s):
        txt = await called(s, "run_command", {"command": f"rm -r {tmp}/sub && echo removed"})
        assert os.path.exists(os.path.join(tmp, "sub")), "a confirm-pattern command must be refused"
        assert NOBODY in txt and cp.ENV_VAR in txt

    async def other_client(s, init, marked):
        assert marked == FIFTEEN, f"marked {sorted(set(marked) ^ set(FIFTEEN))} differ from the fifteen"
        told = init.instructions or ""
        print(f"instructions: {len(told)} chars")
        assert "approval prompt" in told and len(told) <= 4096
        await send_refused(s, "not a Claude Code known to ask")
        await command_refused(s)

    async def claude(s, init, marked):
        assert marked == FIFTEEN
        await send_granted(s, "granted on Claude Code's approval prompt")
        txt = await called(s, "proton_modify_labels", move)      # asks under the proton_trash key
        assert "user denied" in txt and NOBODY in txt and "proton_trash granted" not in txt, "a move to Trash by an unmarked tool must be refused"
        await command_refused(s)

    async def old_claude(s, init, marked):
        await send_refused(s, " ".join(OLD_CLAUDE))

    async def denied(s, init, marked):
        assert marked == [], marked
        await send_refused(s, "set to refuse every confirmation")
        await command_refused(s)

    async def allowed(s, init, marked):
        assert marked == [], marked
        await send_granted(s, "granted without MyAgent's dialog")

    await with_server(None, OTHER, other_client)
    await with_server(None, CLAUDE, claude)
    await with_server(None, OLD_CLAUDE, old_claude)
    await with_server("deny", CLAUDE, denied)
    await with_server("alow", CLAUDE, denied)      # a typing mistake is deny, never allow
    await with_server("allow", OTHER, allowed)
    print("\nsmoke3 passed")

asyncio.run(main())
