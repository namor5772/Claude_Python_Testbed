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
process launch, the socket, the file test, the folder creation and the clock
all replaced, so no browser is ever started by this module.

And, at the word after that, the wait itself ("fix the wait loop so it takes
15 seconds on Windows"). It had been thirty looks at the port, half a second
apart: fifteen seconds only where a closed local port is refused at once, and
forty-five on Windows, where each look sat out its one-second timeout. It is
fifteen seconds by the clock now, whatever a look costs (WaitTests), and the
port opening still ends it at once (LaunchSuccessTests, with Playwright a
stand-in). The clock those tests move is the mixin's alone, so none of them
waits a real second.

And the first tab ("fix the new-tab page issue"): Chrome's first tab was its
New Tab page, chrome://new-tab-page/, which the test for an empty tab did not
know, so a first browser_open loaded its page into a second tab and left two.
The browser is launched on about:blank now, and Chrome's New Tab page counts
as empty for a browser that was already running (FirstTabTests); a tab that
holds a page is still left alone.

And Edge ("fix the Edge new-tab page issue"), measured on scratch profiles:
its New Tab page is served from the web and is what the browser itself calls
the tab, so it is known by scheme, host and path, whole (FirstTabTests); and a
fresh Edge profile lists a windowless first-run dialog among its pages, often
first, which was taken as the tools' page — the page taken is now the first
that sits in a browser window (PageChoiceTests). The stand-in browser's pages
say whether they have a window, and its CDP sessions answer as the real ones
did.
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
    """A stand-in for a Playwright page: records where it was sent. `window`
    says whether it sits in a browser window — whether it is a TAB; a page
    target without one is a dialog of the browser's own."""

    _ids = 0

    def __init__(self, url="about:blank", window=True):
        self.url = url
        self.window = window
        self.went = []
        _Page._ids += 1
        self.target_id = "TARGET-%d" % _Page._ids

    def goto(self, url, **kwargs):
        self.went.append(url)
        self.url = url

    def title(self):
        return "A title"


class _Session:
    """A CDP session of the stand-in browser. Attached to a page it answers
    Target.getTargetInfo; the browser's own answers Browser.getWindowForTarget,
    with an error for a target that has no window — as Edge 160 answered for
    its first-run dialog. Every session notes whether it was detached."""

    def __init__(self, harness, page=None):
        self.harness = harness
        self.page = page
        self.detached = False
        harness.sessions.append(self)

    def send(self, method, params=None):
        if self.page is not None:
            if method != "Target.getTargetInfo":
                raise AssertionError(method)
            return {"targetInfo": {"targetId": self.page.target_id, "type": "page"}}
        if method != "Browser.getWindowForTarget":
            raise AssertionError(method)
        page = next(p for p in self.harness.context.pages if p.target_id == params["targetId"])
        if not page.window:
            raise RuntimeError("Protocol error (Browser.getWindowForTarget): Browser window not found")
        return {"windowId": 7, "bounds": {"windowState": "normal"}}

    def detach(self):
        self.detached = True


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


class _Clock:
    """What browser_mixin sees as `time`: a clock that moves only when the
    code under test sleeps, or when a look at the port takes time. No test
    here waits a real second."""

    def __init__(self, start=1000.0):
        self.now = start
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


#: What a look at a closed local port costs. Windows: the look sits out its
#: whole timeout, whatever that is (1.01 s with the one-second timeout,
#: measured 2026-12-13). Where the port is refused at once: nothing.
WINDOWS_COST = float("inf")
REFUSED_AT_ONCE = 0.0


class _Port:
    """socket.socket, for the debug port. Closed until `opens_at` on the fake
    clock (never, when that is None); a look at it while closed costs `cost`
    seconds, but no longer than the look's own timeout."""

    clock = None
    cost = WINDOWS_COST
    opens_at = None
    looks = 0
    timeouts = ()

    def __init__(self, *args, **kwargs):
        self.timeout = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def settimeout(self, seconds):
        self.timeout = seconds
        type(self).timeouts += (seconds,)

    def connect_ex(self, address):
        cls = type(self)
        cls.looks += 1
        if cls.opens_at is not None and cls.clock.now >= cls.opens_at:
            return 0
        cls.clock.now += min(cls.cost, self.timeout)
        return 10061        # refused, or timed out: not open


class _BrowserHarness(unittest.TestCase):
    """The real _ensure_browser on a bare host, with nothing real behind it:
    Popen, the socket, the file test, makedirs and the clock are stand-ins,
    and the browser found is whichever the mixin asks about first."""

    cost = WINDOWS_COST

    def setUp(self):
        self.clock = _Clock()
        _Port.clock, _Port.cost, _Port.opens_at = self.clock, self.cost, None
        _Port.looks, _Port.timeouts = 0, ()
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
            mock.patch.object(browser_mixin.socket, "socket", _Port),
            # The NAME `time` in browser_mixin, not the time module: the
            # clock is the mixin's alone and nothing else in the process
            # sees it move.
            mock.patch.object(browser_mixin, "time", self.clock),
        ]
        started = [p.start() for p in patches]
        for p in patches:
            self.addCleanup(p.stop)
        self.makedirs, self.popen = started[1], started[2]
        self.host = stub(BrowserMixin, _browser=None, _playwright=None, _page=None)

    def _text(self):
        with self.assertRaises(RuntimeError) as caught:
            self.host._ensure_browser()
        return str(caught.exception)

    def _launched(self):
        (argv,), _ = self.popen.call_args
        profile = next(a for a in argv if a.startswith("--user-data-dir="))
        return argv, profile.split("=", 1)[1]

    def _reset(self, cost):
        """Start again on the same stand-ins, with another cost for a look."""
        self.clock.now, self.clock.sleeps = 1000.0, []
        _Port.cost, _Port.opens_at, _Port.looks, _Port.timeouts = cost, None, 0, ()
        self.popen.reset_mock()
        self.makedirs.reset_mock()
        self.host._page = None

    def _fail(self):
        """(the error's text, the seconds from the launch to the error on the
        fake clock: all that passed, less the one look made before launching)."""
        before = self.clock.now
        text = self._text()
        return text, self.clock.now - before - min(_Port.cost, 1.0)

    @staticmethod
    def _real(values):
        """Without the vanishing leftovers of float arithmetic: a look or a
        rest of less than a microsecond is no look and no rest."""
        return [v for v in values if v > 1e-6]


class WaitTests(_BrowserHarness):
    """How long a launched browser is given to open its debug port: fifteen
    seconds by the clock, whatever a look at a closed port costs. Until
    2026-12-13 it was thirty looks half a second apart, which is 15 s only
    where a closed port is refused at once: on Windows, where each look sat
    out its one-second timeout, it was 45 s (the user: "fix the wait loop so
    it takes 15 seconds on Windows")."""

    SAID = "its debug port 9222 did not open in 15 seconds."

    def test_the_limit_is_fifteen_seconds(self):
        self.assertEqual(BrowserMixin.PORT_WAIT_SECONDS, 15.0)
        # A look and the rest between two looks are what they always were.
        self.assertEqual(BrowserMixin.PORT_LOOK_TIMEOUT, 1.0)
        self.assertEqual(BrowserMixin.PORT_LOOK_REST, 0.5)

    def test_on_windows_it_is_fifteen_seconds(self):
        # The case this was written for: every look costs its whole timeout.
        self._reset(WINDOWS_COST)
        text, waited = self._fail()
        self.assertAlmostEqual(waited, 15.0, places=6)
        self.assertIn(self.SAID, text)
        # Ten looks a second long, each followed by half a second's rest.
        self.assertEqual(_Port.looks, 1 + 10)
        self.assertEqual(self.clock.sleeps, [0.5] * 10)

    def test_where_a_closed_port_is_refused_at_once_it_is_fifteen_seconds_too(self):
        self._reset(REFUSED_AT_ONCE)
        text, waited = self._fail()
        self.assertAlmostEqual(waited, 15.0, places=6)
        self.assertIn(self.SAID, text)
        self.assertEqual(_Port.looks, 1 + 30)
        self.assertEqual(self.clock.sleeps, [0.5] * 30)

    def test_an_awkward_cost_still_ends_on_the_limit(self):
        # 0.7 s a look: the thirteenth look begins 0.6 s before the limit and
        # is given only that, so the wait ends on fifteen seconds, not after.
        self._reset(0.7)
        text, waited = self._fail()
        self.assertAlmostEqual(waited, 15.0, places=6)
        self.assertIn(self.SAID, text)
        looks = self._real(_Port.timeouts[1:])
        self.assertEqual(len(looks), 13)
        self.assertEqual(set(looks[:-1]), {1.0})                # each a full second's patience …
        self.assertAlmostEqual(looks[-1], 0.6, places=6)        # … but the last, cut to what is left
        # The look before launching keeps its own second: it is not part of the wait.
        self.assertEqual(_Port.timeouts[0], 1.0)

    def test_the_last_rest_is_cut_to_the_time_left(self):
        # 0.9 s a look: after the eleventh, a tenth of a second is left.
        self._reset(0.9)
        text, waited = self._fail()
        self.assertAlmostEqual(waited, 15.0, places=6)
        self.assertIn(self.SAID, text)
        rests = self._real(self.clock.sleeps)
        self.assertEqual(rests[:-1], [0.5] * 10)
        self.assertAlmostEqual(rests[-1], 0.1, places=6)

    def test_it_never_runs_past_the_limit(self):
        for cost in (WINDOWS_COST, REFUSED_AT_ONCE, 0.7, 0.9, 0.33, 0.05, 2.5):
            with self.subTest(cost=cost):
                self._reset(cost)
                text, waited = self._fail()
                self.assertLessEqual(waited, 15.0 + 1e-6)
                self.assertAlmostEqual(waited, 15.0, places=6)
                self.assertIn(self.SAID, text)
                self.assertTrue(all(t <= 1.0 for t in _Port.timeouts), _Port.timeouts)
                self.assertTrue(all(s <= 0.5 for s in self.clock.sleeps), self.clock.sleeps)


class _ConnectedHarness(_BrowserHarness):
    """The harness, with a browser to connect to: Playwright is a stand-in in
    sys.modules, so none starts, and the browser it "connects" to has one
    tab, `self.page`, and hands out `self.new_page` when a tab is opened."""

    def setUp(self):
        super().setUp()
        self.page = _Page()                     # the tab the browser is found on
        self.new_page = _Page()                 # what "open a new tab" hands back
        self.context = mock.Mock()
        self.context.pages = [self.page]
        self.context.new_page.return_value = self.new_page
        self.page.context = self.context
        # The browser can be asked whether a page sits in a window, the way
        # _ensure_browser asks: through CDP sessions. `can_ask` switches the
        # two ways of asking off, for a browser that cannot be asked.
        self.sessions = []
        self.can_ask = {"page": True, "browser": True}
        test = self

        def page_session(page):
            if not test.can_ask["page"]:
                raise RuntimeError("no session for this page")
            return _Session(test, page)

        def browser_session():
            if not test.can_ask["browser"]:
                raise RuntimeError("no browser session")
            return _Session(test)

        self.context.new_cdp_session = page_session

        class _Chromium:
            def connect_over_cdp(self, address):
                test.connected_to = address
                browser = mock.Mock()
                browser.contexts = [test.context]
                browser.new_browser_cdp_session = browser_session
                return browser

        class _Playwright:
            chromium = _Chromium()

            def start(self):
                return self

        module = mock.Mock()
        module.sync_playwright = _Playwright
        patch = mock.patch.dict(sys.modules, {"playwright.sync_api": module})
        patch.start()
        self.addCleanup(patch.stop)
        self.connected_to = None


class LaunchSuccessTests(_ConnectedHarness):
    """The other way out of the wait: the port opens, and the browser is
    connected to."""

    def test_a_port_that_opens_during_the_wait_ends_it(self):
        # The browser needs 3.2 s after its launch (a look, a rest, a look …).
        _Port.opens_at = self.clock.now + 1.0 + 3.2
        before = self.clock.now
        page = self.host._ensure_browser()
        self.assertIs(page, self.page)
        self.assertEqual(self.connected_to, "http://127.0.0.1:9222")
        self.popen.assert_called_once()
        waited = self.clock.now - before - 1.0
        self.assertGreaterEqual(waited, 3.2)
        self.assertLess(waited, 3.2 + 1.5)          # found within one look and one rest
        self.assertLess(waited, BrowserMixin.PORT_WAIT_SECONDS)

    def test_a_port_that_opens_on_the_last_look_still_counts(self):
        _Port.opens_at = self.clock.now + 1.0 + 13.4      # the tenth look begins at 13.5 s
        page = self.host._ensure_browser()
        self.assertIs(page, self.page)

    def test_a_browser_already_listening_is_used_without_a_launch(self):
        _Port.opens_at = self.clock.now                   # open from the start
        page = self.host._ensure_browser()
        self.assertIs(page, self.page)
        self.popen.assert_not_called()
        self.makedirs.assert_not_called()
        self.assertEqual(self.clock.sleeps, [])
        self.assertEqual(_Port.looks, 1)


class _LostPage(_Page):
    """A tab that cannot say where it is."""

    @property
    def url(self):
        raise RuntimeError("the target is gone")

    @url.setter
    def url(self, value):
        pass


class FirstTabTests(_ConnectedHarness):
    """Which tab a first browser_open uses (2026-12-13, the user's "fix the
    new-tab page issue"). The browser's first tab was Chrome's New Tab page,
    chrome://new-tab-page/, which the test for an empty tab did not know
    (about:blank, chrome://newtab, edge://newtab), so a first browser_open
    loaded its page into a SECOND tab and left the New Tab page beside it.
    Measured on real browsers: Chrome 159 starts on chrome://new-tab-page/
    and Edge 160 on a hosted page, https://ntp.msn.com/edge/ntp?…, with a
    locale in its query; started with about:blank as the last argument, each
    opens on one about:blank tab instead. So the browser is launched on a
    blank page — no vendor's address has to be known for that — and Chrome's
    New Tab page is known too, for a browser that was already running."""

    URL = "https://example.com/start"

    def _open(self, first_tab_at, already_running=True):
        self.page.url = first_tab_at
        _Port.opens_at = self.clock.now if already_running else self.clock.now + 1.2
        return self.host.do_browser_open(self.URL)

    def test_the_browser_is_launched_on_a_blank_page(self):
        result = self._open("about:blank", already_running=False)
        self.assertEqual(result, f"Navigated to {self.URL} — page title: A title")
        self.popen.assert_called_once()
        argv, profile = self._launched()
        self.assertEqual(argv[-1], "about:blank")
        # ...and with all it was launched with before.
        self.assertEqual(argv[0], self.asked[0])
        self.assertIn("--remote-debugging-port=9222", argv)
        self.assertIn(f"--user-data-dir={profile}", argv)
        for flag in ("--no-first-run", "--no-default-browser-check",
                     "--disable-features=Translate", "--disable-popup-blocking"):
            self.assertIn(flag, argv)
        self.assertEqual(len(argv), 8)

    #: Edge 160's New Tab page, the address as the browser's target list gave
    #: it (en-GB, 2026-12-13) — and a made-up one for another locale: one
    #: page, whatever its query.
    EDGE_NEW_TAB = ("https://ntp.msn.com/edge/ntp?locale=en-GB&title=New+tab&dsp=1&sp=Bing"
                    "&feed_dis=peek&en_widget_reg=false&startpage=1&PC=LCTS"
                    "&invalidaterender=marketchange")
    EDGE_NEW_TAB_ELSEWHERE = "https://ntp.msn.com/edge/ntp?locale=pl-PL&title=Nowa+karta"

    def test_a_first_open_loads_into_the_empty_tab(self):
        for start in ("about:blank",                    # what a launch gives now
                      "chrome://new-tab-page/",         # Chrome 159's New Tab page
                      "chrome://new-tab-page-third-party/",
                      "chrome://newtab/",
                      "edge://newtab/",
                      self.EDGE_NEW_TAB,                # Edge 160's, served from the web
                      self.EDGE_NEW_TAB_ELSEWHERE,
                      ""):
            with self.subTest(first_tab_at=start):
                self._reset(WINDOWS_COST)
                self.page.went.clear()
                self.new_page.went.clear()
                self.context.new_page.reset_mock()
                result = self._open(start)
                self.assertEqual(result, f"Navigated to {self.URL} — page title: A title")
                self.context.new_page.assert_not_called()       # no second tab
                self.assertEqual(self.page.went, [self.URL])    # the page is in the first one
                self.assertIs(self.host._page, self.page)
                self.assertEqual(self.new_page.went, [])

    def test_a_tab_holding_a_page_gets_a_new_tab_beside_it(self):
        # "Empty" stays narrow: a page somebody is on is never navigated away.
        for start in ("https://example.com/account",
                      "https://ntp.msn.com/",                       # the same host, another page
                      "https://example.com/?next=" + self.EDGE_NEW_TAB,
                      "chrome://settings/", "chrome://downloads/",
                      "data:text/html,<p>x</p>", "file:///C:/notes.html"):
            with self.subTest(first_tab_at=start):
                self._reset(WINDOWS_COST)
                self.page.went.clear()
                self.new_page.went.clear()
                self.context.new_page.reset_mock()
                result = self._open(start)
                self.assertEqual(result, f"Navigated to {self.URL} — page title: A title")
                self.context.new_page.assert_called_once_with()
                self.assertEqual(self.new_page.went, [self.URL])
                self.assertEqual(self.page.went, [])            # left where it was
                self.assertEqual(self.page.url, start)
                self.assertIs(self.host._page, self.new_page)

    def test_what_counts_as_an_empty_tab(self):
        empty = ("", None, "about:blank", "chrome://newtab/", "chrome://new-tab-page/",
                 "chrome://new-tab-page-third-party/", "edge://newtab/")
        held = ("https://example.com/", "https://www.google.com/", "chrome://settings/",
                "edge://settings/", "about:blank#frame", "data:text/html,x", "file:///C:/x.html")
        for url in empty:
            self.assertTrue(BrowserMixin._is_empty_tab(url), url)
        for url in held:
            self.assertFalse(BrowserMixin._is_empty_tab(url), url)

    def test_edges_new_tab_page_is_known_by_host_and_path(self):
        # 2026-12-13, the user's "fix the Edge new-tab page issue". Edge's
        # New Tab page is served from the web, and that web address is what
        # the browser itself calls the tab (Chrome calls its own
        # chrome://newtab/): it is known by scheme, host and path, WHOLE —
        # whatever its query, which carries the locale.
        for url in (self.EDGE_NEW_TAB, self.EDGE_NEW_TAB_ELSEWHERE,
                    "https://ntp.msn.com/edge/ntp", "https://NTP.MSN.COM/edge/ntp?x=1",
                    "https://ntp.msn.com/edge/ntp#top"):
            self.assertTrue(BrowserMixin._is_empty_tab(url), url)
        # Everything that merely looks like it holds a page.
        for url in ("https://ntp.msn.com/",                                    # another page of that host
                    "https://ntp.msn.com/edge/ntp/service-worker.js?bundles=x",   # under the same prefix
                    "https://ntp.msn.com/edge/ntpx",
                    "https://ntp.msn.com/edge/ntp/",
                    "https://ntp.msn.com/edge",
                    "https://www.msn.com/edge/ntp",                            # another host
                    "https://ntp.msn.com.example.org/edge/ntp",
                    "https://example.org/edge/ntp",
                    "https://ntp.msn.com:8443/edge/ntp",
                    "https://user@ntp.msn.com/edge/ntp",
                    "http://ntp.msn.com/edge/ntp",                             # another scheme
                    "https://example.com/?next=https://ntp.msn.com/edge/ntp",   # inside another address
                    "https://example.com/#https://ntp.msn.com/edge/ntp",
                    "view-source:https://ntp.msn.com/edge/ntp"):
            self.assertFalse(BrowserMixin._is_empty_tab(url), url)
        # One web address, no more, and matched whole: not a prefix.
        self.assertEqual(BrowserMixin.EMPTY_TAB_WEB_PAGES, (("https", "ntp.msn.com", "/edge/ntp"),))
        self.assertFalse([p for p in BrowserMixin.EMPTY_TAB_PREFIXES if p.startswith("http")])

    def test_a_dialog_of_the_browser_is_never_an_empty_tab(self):
        # The task page must never be loaded into a windowless dialog: the
        # dialog is passed over when the page is chosen (PageChoiceTests),
        # never called empty.
        for url in ("edge://sync-confirmation-dialog/", "chrome://sync-confirmation/",
                    "edge://signin-dice-web-intercept/", "chrome://profile-picker/"):
            self.assertFalse(BrowserMixin._is_empty_tab(url), url)

    def test_a_tab_that_cannot_say_where_it_is_is_used_as_it_is(self):
        lost = _LostPage()
        lost.context = self.context
        self.context.pages = [lost]
        _Port.opens_at = self.clock.now
        result = self.host.do_browser_open(self.URL)
        self.assertEqual(result, f"Navigated to {self.URL} — page title: A title")
        self.context.new_page.assert_not_called()
        self.assertEqual(lost.went, [self.URL])


class PageChoiceTests(_ConnectedHarness):
    """Which of the browser's pages the tools take when they connect
    (2026-12-13, the user's "fix the Edge new-tab page issue"). It was the
    first page the connection listed. On a fresh Edge profile that is, as
    often as not, a first-run dialog — edge://sync-confirmation-dialog/, a
    page target with NO browser window (measured, Edge 160: the dialog first
    in two launches of three, the tab first in the third) — so browser_open
    found a "page" that was not empty and opened a second tab beside the
    blank one. The page taken is now the first that sits in a browser WINDOW:
    the first tab. Still the FIRST one, not the emptiest: which tab is taken
    in a browser with several is what the bank helpers' ownership check
    stands on. And a browser that cannot be asked gets the old choice, never
    a new tab."""

    URL = "https://example.com/start"
    DIALOG = "edge://sync-confirmation-dialog/"

    def _connect(self, *pages):
        for page in pages:
            page.context = self.context
        self.context.pages = list(pages)
        _Port.opens_at = self.clock.now               # a browser already listening
        return self.host._ensure_browser()

    def test_a_page_without_a_window_is_passed_over(self):
        # Both orders were seen on the real browser.
        for dialog_first in (True, False):
            with self.subTest(dialog_first=dialog_first):
                self._reset(WINDOWS_COST)
                dialog, tab = _Page(self.DIALOG, window=False), _Page("about:blank")
                taken = self._connect(*((dialog, tab) if dialog_first else (tab, dialog)))
                self.assertIs(taken, tab)
                self.assertIs(self.host._page, tab)
                self.context.new_page.assert_not_called()

    def test_browser_open_then_loads_into_the_tab_beside_the_dialog(self):
        # A fresh Edge profile, started on about:blank: one tab afterwards.
        dialog, tab = _Page(self.DIALOG, window=False), _Page("about:blank")
        self._connect(dialog, tab)
        self.host._page = None                        # as browser_open finds the host
        _Port.opens_at = self.clock.now
        result = self.host.do_browser_open(self.URL)
        self.assertEqual(result, f"Navigated to {self.URL} — page title: A title")
        self.assertEqual(tab.went, [self.URL])
        self.assertEqual(dialog.went, [])             # nothing is ever loaded into the dialog
        self.context.new_page.assert_not_called()     # and no second tab

    def test_edge_already_on_its_new_tab_page_keeps_one_tab(self):
        # A fresh Edge profile started on its own New Tab page: dialog and tab.
        dialog = _Page(self.DIALOG, window=False)
        tab = _Page(FirstTabTests.EDGE_NEW_TAB)
        for page in (dialog, tab):
            page.context = self.context
        self.context.pages = [dialog, tab]
        _Port.opens_at = self.clock.now
        result = self.host.do_browser_open(self.URL)
        self.assertEqual(result, f"Navigated to {self.URL} — page title: A title")
        self.assertEqual(tab.went, [self.URL])
        self.assertEqual(dialog.went, [])
        self.context.new_page.assert_not_called()

    def test_it_is_the_first_tab_not_the_emptiest(self):
        held, empty = _Page("https://example.com/account"), _Page("about:blank")
        taken = self._connect(held, empty)
        self.assertIs(taken, held)
        # ...so a browser_open there opens its own tab, as it always did.
        self.host._page = None
        result = self.host.do_browser_open(self.URL)
        self.assertEqual(result, f"Navigated to {self.URL} — page title: A title")
        self.context.new_page.assert_called_once_with()
        self.assertEqual(self.new_page.went, [self.URL])
        self.assertEqual((held.went, empty.went), ([], []))

    def test_an_ordinary_browser_is_untouched(self):
        # Chrome: every page a tab. The first is taken, as before.
        first, second = _Page("https://example.com/a"), _Page("https://example.com/b")
        self.assertIs(self._connect(first, second), first)

    def test_when_no_page_has_a_window_the_first_is_taken_as_before(self):
        one, two = _Page(self.DIALOG, window=False), _Page("edge://other-dialog/", window=False)
        self.assertIs(self._connect(one, two), one)
        self.context.new_page.assert_not_called()     # never a new tab for that

    def test_a_browser_that_cannot_be_asked_gets_the_old_choice(self):
        # Neither way of asking works: the first page, and no new tab — a
        # failed check must not cost an ordinary browser a second tab.
        for broken in ("browser", "page"):
            with self.subTest(cannot_open=broken):
                self._reset(WINDOWS_COST)
                self.can_ask = {"page": True, "browser": True, broken: False}
                dialog, tab = _Page(self.DIALOG, window=False), _Page("about:blank")
                self.assertIs(self._connect(dialog, tab), dialog)
                self.context.new_page.assert_not_called()

    def test_no_pages_at_all_still_opens_one(self):
        self.context.pages = []
        _Port.opens_at = self.clock.now
        self.assertIs(self.host._ensure_browser(), self.new_page)
        self.context.new_page.assert_called_once_with()

    def test_every_session_it_opens_is_closed_again(self):
        dialog, tab = _Page(self.DIALOG, window=False), _Page("about:blank")
        self._connect(dialog, tab)
        self.assertGreaterEqual(len(self.sessions), 3)    # the browser's, and one a page asked
        self.assertTrue(all(s.detached for s in self.sessions), self.sessions)

    def test_it_asks_no_further_than_the_first_tab(self):
        first, second, third = _Page("https://example.com/a"), _Page("about:blank"), _Page("about:blank")
        self._connect(first, second, third)
        asked = [s.page for s in self.sessions if s.page is not None]
        self.assertEqual(asked, [first])


class LaunchFailureTests(_BrowserHarness):
    """The browser is "launched" and the port never opens: what the model is
    told. (Windows cost: a look sits out its timeout.)"""

    def test_nothing_real_was_started(self):
        self._text()
        self.popen.assert_called_once()
        argv, profile = self._launched()
        self.assertEqual(argv[0], self.asked[0])
        self.assertIn("--remote-debugging-port=9222", argv)
        self.makedirs.assert_called_once_with(profile, exist_ok=True)

    def test_it_names_the_browser_that_was_launched(self):
        text = self._text()
        name = os.path.splitext(os.path.basename(self.asked[0]))[0]
        self.assertIn(f"The automation browser ({name}) was launched", text)
        # Chrome on Windows, Brave on a Mac: never the Edge the old text named.
        self.assertNotIn("Edge", text)
        self.assertNotIn("edge", name.lower())

    def test_it_says_how_long_it_waited(self):
        # The figure is the time that passed, not words written into the
        # sentence: fifteen seconds since 2026-12-13 (WaitTests), and whatever
        # the text is handed otherwise.
        self.assertIn("its debug port 9222 did not open in 15 seconds.", self._text())
        said = BrowserMixin._port_not_open_text(self.asked[0], "P", 7.4)
        self.assertIn("did not open in 7 seconds.", said)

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
