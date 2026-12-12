"""What a model is told about the automation browser (2026-12-13).

browser_open's description promised "the user's real browser profile with all
cookies, logins, and extensions", and browser_close's said "Edge stays open".
Both described the first browser tools. What browser_mixin._ensure_browser
does is connect to a browser on debug port 9222, or launch the first one
installed (Chrome then Edge on Windows; Brave, Chrome, Edge on macOS) with a
profile of its own. So a model was told a site would be signed in when it was
not, and the wrong browser's name; browser_close's result said "Edge is still
running" whatever had been launched; and SelfBot's built-in default prompt
repeated both statements.

This pins the wording to the code in the places a model reads it: the two
schema descriptions (ONE list, which MyAgent, SelfBot and the Claude Code MCP
server all offer), browser_close's result, and SelfBot's default prompt. The
browsers browser_open's description names are tied to the executables
_ensure_browser looks for, in their order, so a browser added there has to be
named in the description too.

The same day, at the user's next word, the fourth place: the error
_ensure_browser raises when the browser was launched and debug port 9222 never
opened. It read "Edge launched but debug port 9222 did not open. If Edge was
already running without --remote-debugging-port, close all Edge windows and
try again." whatever had been launched, and its advice was the real profile's.
What it says now was measured first (a scratch profile and port, a personal
Chrome running beside it and never touched): the personal browser is not
involved; a browser already running on the SAME profile without the port takes
the launch over, and the port never opens; closing that one browser cures it.
LaunchFailureTests drive the real _ensure_browser on a bare host with the
process launch, the socket, the file test, the folder creation and the sleep
all replaced, so no browser is ever started by this module.
"""

import inspect
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

from myagent import browser_mixin
from myagent import constants as c
from myagent.browser_mixin import BrowserMixin
from myagent.safety_mixin import SafetyMixin
from tests._util import stub

_saved_argv = sys.argv
sys.argv = ["SelfBot.py"]
try:
    import SelfBot
    _IMPORT_ERROR = None
except Exception as exc:  # pragma: no cover
    SelfBot = None
    _IMPORT_ERROR = exc
finally:
    sys.argv = _saved_argv

_needs_selfbot = unittest.skipIf(SelfBot is None, f"SelfBot not importable: {_IMPORT_ERROR}")

BRANDS = ("Chrome", "Edge", "Brave")
#: The two claims the descriptions made until 2026-12-13.
OLD_CLAIMS = ("real browser profile", "Edge stays open", "Edge is still running")


def _tool(name):
    return next(t for t in c.BROWSER_TOOLS if t["name"] == name)


def _launch_paths():
    """The browser executables _ensure_browser looks for, in the order it
    tries them, as they are written in its source."""
    source = inspect.getsource(BrowserMixin._ensure_browser)
    return re.findall(r'"([^"\n]*(?:\.exe|\.app/Contents/MacOS/[^"\n]*))"', source)


class _Page:
    """A stand-in for a Playwright page: records where it was sent."""

    def __init__(self, url="about:blank"):
        self.url = url
        self.went = []

    def goto(self, url, **kwargs):
        self.went.append(url)
        self.url = url

    def title(self):
        return "A title"


class _Closable:
    def __init__(self):
        self.calls = []

    def close(self):
        self.calls.append("close")

    def stop(self):
        self.calls.append("stop")


class OpenDescriptionTests(unittest.TestCase):

    def setUp(self):
        self.text = _tool("browser_open")["description"]

    def test_it_says_whose_profile_it_is(self):
        self.assertIn("profile of its own", self.text)
        self.assertIn("NOT the user's everyday browser profile", self.text)
        # ...and what follows from that for a task: a login may be needed,
        # and one made there is kept.
        self.assertIn("may need a login here", self.text)
        self.assertIn("stays for later runs", self.text)

    def test_it_keeps_what_was_true(self):
        self.assertIn("navigate to a URL", self.text)
        self.assertIn("launched automatically", self.text)
        self.assertIn("Call this first before using any other browser tools.", self.text)

    def test_it_names_every_browser_the_mixin_can_launch(self):
        paths = _launch_paths()
        self.assertGreaterEqual(len(paths), 2, paths)
        for path in paths:
            brands = [b for b in BRANDS if b.lower() in path.lower()]
            # A path of some other browser: name that browser in
            # browser_open's description, then add it to BRANDS.
            self.assertTrue(brands, f"a browser the description does not know: {path}")
            for brand in brands:
                self.assertIn(brand, self.text, path)

    def test_the_order_it_gives_is_the_mixins(self):
        paths = _launch_paths()
        windows = [p.lower() for p in paths if p.lower().endswith(".exe")]
        mac = [p.lower() for p in paths if ".app/contents/macos/" in p.lower()]
        self.assertTrue(windows and mac, paths)
        # "Google Chrome or Microsoft Edge": every Chrome path is tried
        # before any Edge path, on both systems...
        for group in (windows, mac):
            chrome = [i for i, p in enumerate(group) if "chrome" in p]
            edge = [i for i, p in enumerate(group) if "edge" in p]
            self.assertTrue(chrome and edge, group)
            self.assertLess(max(chrome), min(edge), group)
        self.assertIn("Google Chrome or Microsoft Edge", self.text)
        # ..."(on macOS, Brave first)", and Brave on macOS alone.
        self.assertIn("brave", mac[0])
        self.assertFalse([p for p in windows if "brave" in p], windows)
        self.assertIn("on macOS, Brave first", self.text)

    def test_the_port_and_the_profile_are_the_mixins(self):
        source = inspect.getsource(BrowserMixin._ensure_browser)
        self.assertIn("9222", source)
        self.assertIn("debug port 9222", self.text)
        # "a profile of its own": never the browser's default user data.
        self.assertIn("--user-data-dir={debug_profile}", source)
        self.assertIn("myagent_browser_debug", source)          # Windows
        self.assertIn("MyAgent/browser_profile", source)        # macOS


class CloseDescriptionTests(unittest.TestCase):

    def setUp(self):
        self.text = _tool("browser_close")["description"]

    def test_it_says_the_browser_stays(self):
        self.assertIn("The browser and its tabs stay open", self.text)
        self.assertIn("only the automation connection is closed", self.text)
        self.assertIn("a later browser_open reconnects to it", self.text)
        self.assertIn("Use this when you're done with browser tasks.", self.text)

    def test_it_names_no_browser(self):
        for brand in BRANDS:
            self.assertNotRegex(self.text, rf"\b{brand}\b")


class WholeListTests(unittest.TestCase):

    def test_the_old_claims_are_gone_from_every_description(self):
        for tool in c.BROWSER_TOOLS:
            texts = [tool["description"]] + [
                spec.get("description", "")
                for spec in tool["input_schema"].get("properties", {}).values()]
            for text in texts:
                for claim in OLD_CLAIMS:
                    self.assertNotIn(claim, text, tool["name"])

    def test_only_browser_open_names_a_browser(self):
        # Which browser it is is said once, where it is chosen: a second
        # tool naming one is how "Edge stays open" outlived the Edge default.
        for tool in c.BROWSER_TOOLS:
            if tool["name"] == "browser_open":
                continue
            texts = [tool["description"]] + [
                spec.get("description", "")
                for spec in tool["input_schema"].get("properties", {}).values()]
            for text in texts:
                for brand in BRANDS:
                    self.assertNotRegex(text, rf"\b{brand}\b", tool["name"])


class CloseResultTests(unittest.TestCase):

    def _host(self, **attrs):
        base = {"_browser": None, "_playwright": None, "_page": None}
        base.update(attrs)
        return stub(BrowserMixin, **base)

    def test_the_result_names_no_browser(self):
        result = self._host().do_browser_close()
        self.assertEqual(result, "Browser connection closed. The browser is still running.")
        for brand in BRANDS:
            self.assertNotIn(brand, result)

    def test_only_the_connection_is_closed(self):
        browser, playwright = _Closable(), _Closable()
        host = self._host(_browser=browser, _playwright=playwright, _page=_Page())
        host.do_browser_close()
        # Playwright's close() on a browser reached over CDP disconnects from
        # it; nothing here ends a process.
        self.assertEqual(browser.calls, ["close"])
        self.assertEqual(playwright.calls, ["stop"])
        self.assertIsNone(host._page)
        self.assertEqual(host.do_browser_navigate("https://example.com"),
                         "No browser connected. Call browser_open first.")

    def test_a_later_open_reconnects(self):
        host = self._host()
        host.do_browser_close()
        page = _Page()

        def ensure():
            host._page = page
            return page

        with mock.patch.object(host, "_ensure_browser", side_effect=ensure) as ensured:
            result = host.do_browser_open("https://example.com")
        ensured.assert_called_once_with()
        self.assertEqual(page.went, ["https://example.com"])
        self.assertEqual(result, "Navigated to https://example.com — page title: A title")


class _ClosedPort:
    """socket.socket, for a port nothing listens on. Counts the probes."""

    probes = 0

    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def settimeout(self, seconds):
        pass

    def connect_ex(self, address):
        type(self).probes += 1
        return 10061        # refused


class LaunchFailureTests(unittest.TestCase):
    """The browser is "launched" and the port never opens. Nothing real is
    started: Popen, the socket, the file test, makedirs and sleep are all
    stand-ins, and the browser found is whichever the mixin asks about first."""

    def setUp(self):
        _ClosedPort.probes = 0
        self.asked = []
        real_isfile = os.path.isfile

        def isfile(path):
            self.asked.append(path)
            if os.path.basename(path).startswith("close_chrome."):
                return real_isfile(path)            # the repo's own script
            return path == self.asked[0]            # the first browser it looks for

        patches = [
            mock.patch.object(browser_mixin.os.path, "isfile", side_effect=isfile),
            mock.patch.object(browser_mixin.os, "makedirs"),
            mock.patch.object(browser_mixin.subprocess, "Popen"),
            mock.patch.object(browser_mixin.socket, "socket", _ClosedPort),
            mock.patch.object(browser_mixin.time, "sleep"),
        ]
        started = [p.start() for p in patches]
        for p in patches:
            self.addCleanup(p.stop)
        self.makedirs, self.popen, self.sleep = started[1], started[2], started[4]
        self.host = stub(BrowserMixin, _browser=None, _playwright=None, _page=None)

    def _text(self):
        with self.assertRaises(RuntimeError) as caught:
            self.host._ensure_browser()
        return str(caught.exception)

    def _launched(self):
        (argv,), _ = self.popen.call_args
        profile = next(a for a in argv if a.startswith("--user-data-dir="))
        return argv, profile.split("=", 1)[1]

    def test_nothing_real_was_started(self):
        self._text()
        self.popen.assert_called_once()
        argv, profile = self._launched()
        self.assertEqual(argv[0], self.asked[0])
        self.assertIn("--remote-debugging-port=9222", argv)
        self.makedirs.assert_called_once_with(profile, exist_ok=True)
        # One look before launching, then the thirty probes, half a second apart.
        self.assertEqual(_ClosedPort.probes, 31)
        self.assertEqual(self.sleep.call_count, 30)
        self.assertEqual({call.args for call in self.sleep.call_args_list}, {(0.5,)})

    def test_it_names_the_browser_that_was_launched(self):
        text = self._text()
        name = os.path.splitext(os.path.basename(self.asked[0]))[0]
        self.assertIn(f"The automation browser ({name}) was launched", text)
        # Chrome on Windows, Brave on a Mac: never the Edge the old text named.
        self.assertNotIn("Edge", text)
        self.assertNotIn("edge", name.lower())

    def test_it_says_how_long_it_waited(self):
        # The wait is timed, because it is not the same everywhere: thirty
        # probes are about 45 s on Windows and about 15 s where a closed
        # port is refused at once.
        self.assertRegex(self._text(), r"its debug port 9222 did not open in \d+ seconds\.")
        said = BrowserMixin._port_not_open_text(self.asked[0], "P", 45.3)
        self.assertIn("did not open in 45 seconds.", said)

    def test_it_points_at_the_automation_browser_alone(self):
        text = self._text()
        _, profile = self._launched()
        self.assertIn(
            f"It is the one started with --user-data-dir={profile} (the automation profile).", text)
        self.assertIn("takes over the launch, and the port never opens", text)
        self.assertIn("Do NOT close the user's own browser windows", text)
        self.assertIn("they run on a different profile and are not the cause", text)
        # The old advice, which the launched browser's name would have aimed
        # at the user's everyday windows.
        self.assertNotIn("close all", text.lower())
        self.assertNotIn("already running without --remote-debugging-port", text)

    def test_it_says_to_try_again_first(self):
        text = self._text()
        self.assertIn("Call browser_open again: the browser may only have been slow to start.", text)
        self.assertLess(text.index("Call browser_open again"), text.index("If that fails too"))

    def test_it_gives_the_command_that_closes_only_that_browser(self):
        text = self._text()
        _, profile = self._launched()
        command = BrowserMixin._close_automation_command(profile)
        script = "close_chrome.ps1" if c.IS_WINDOWS else "close_chrome.sh"
        self.assertIn(os.path.join(c._BASE_DIR, script), command)
        self.assertIn(f'"{profile}"', command)
        self.assertIn("-UserDataDir" if c.IS_WINDOWS else "--user-data-dir", command)
        # Last, on a line of its own: no sentence runs on from the command.
        self.assertTrue(
            text.endswith(f" This command closes only the automation browser:\n{command}"), text)

    def test_the_command_it_gives_needs_no_confirmation(self):
        # A model that follows the advice in a run nobody is watching must
        # not meet a confirmation dialog: the command's own words match no
        # blocked and no confirm pattern (neutral folders, so that only the
        # command is judged and not this machine's path names).
        root = os.path.join(os.sep, "repo")
        profile = os.path.join(os.sep, "tmp", "myagent_browser_debug")
        with mock.patch.object(browser_mixin, "_BASE_DIR", root), \
                mock.patch.object(browser_mixin.os.path, "isfile", return_value=True):
            command = BrowserMixin._close_automation_command(profile)
        self.assertIn(root, command)
        host = stub(SafetyMixin, _disabled_confirm_patterns=set())
        self.assertEqual(host._check_command_safety(command), ("safe", ""))

    def test_without_the_script_it_names_no_command(self):
        with mock.patch.object(browser_mixin.os.path, "isfile", return_value=False):
            self.assertEqual(BrowserMixin._close_automation_command("P"), "")
            said = BrowserMixin._port_not_open_text(os.path.join("x", "chrome.exe"), "P", 45)
        self.assertNotIn("This command closes only", said)
        self.assertIn("--user-data-dir=P (the automation profile). Do NOT close", said)
        self.assertTrue(said.endswith("they run on a different profile and are not the cause."), said)

    def test_the_script_and_the_mixin_mean_the_same_profile(self):
        # The command names the profile outright, so it does not rest on the
        # script's default being the mixin's — but that default is the mixin's.
        self._text()
        _, profile = self._launched()
        if c.IS_WINDOWS:
            self.assertEqual(profile, os.path.join(tempfile.gettempdir(), "myagent_browser_debug"))
            with open(os.path.join(c._BASE_DIR, "close_chrome.ps1"), encoding="utf-8") as fh:
                self.assertIn('Join-Path $env:TEMP "myagent_browser_debug"', fh.read())
        else:
            self.assertEqual(
                profile, os.path.expanduser("~/Library/Application Support/MyAgent/browser_profile"))
            with open(os.path.join(c._BASE_DIR, "close_chrome.sh"), encoding="utf-8") as fh:
                self.assertIn("Library/Application Support/MyAgent/browser_profile", fh.read())

    def test_browser_open_hands_it_to_the_model(self):
        result = self.host.do_browser_open("https://example.com")
        self.assertTrue(result.startswith("Browser open error: The automation browser ("), result)
        self.assertIn("Do NOT close the user's own browser windows", result)


@_needs_selfbot
class SelfBotTests(unittest.TestCase):

    def test_it_offers_the_same_descriptions(self):
        for name in ("browser_open", "browser_close"):
            mine = next(t for t in SelfBot.BROWSER_TOOLS if t["name"] == name)
            self.assertEqual(mine["description"], _tool(name)["description"])

    def test_the_default_prompt_says_the_same(self):
        prompt = SelfBot.DEFAULT_SYSTEM_PROMPT
        for claim in OLD_CLAIMS + ("real profile",):
            self.assertNotIn(claim, prompt)
        opened = next(line for line in prompt.split("\n") if line.startswith("• browser_open"))
        self.assertIn("the automation browser", opened)
        self.assertIn("a profile of its own", opened)
        self.assertIn("everyday profile", opened)
        for brand in BRANDS:
            self.assertIn(brand, opened)
        self.assertIn("Call this first before other browser tools.", opened)
        closed = next(line for line in prompt.split("\n") if line.startswith("• browser_close"))
        self.assertEqual(closed, "• browser_close — disconnect from the browser (the browser stays open).")


if __name__ == "__main__":
    unittest.main()
