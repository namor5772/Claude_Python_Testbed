import os
import subprocess
import time
import base64
import socket
import io
import json
from urllib.parse import urlsplit

from PIL import Image

from myagent.constants import IS_WINDOWS, _BASE_DIR


class BrowserMixin:

    #: How long a browser that was just launched is given to open its debug
    #: port — by the CLOCK. Until 2026-12-13 the wait was thirty looks half a
    #: second apart, which is 15 s only where a look at a closed local port is
    #: refused at once: on Windows each look sits out its one-second timeout
    #: (1.01 s, measured that day), so the wait there was 45 s. The user:
    #: "fix the wait loop so it takes 15 seconds on Windows".
    PORT_WAIT_SECONDS = 15.0
    #: The longest one look at the port may take, and the rest between two
    #: looks: what they always were.
    PORT_LOOK_TIMEOUT = 1.0
    PORT_LOOK_REST = 0.5

    #: The addresses of a tab with nothing in it, into which browser_open
    #: loads its page instead of opening a second tab beside it: the
    #: browsers' internal New Tab addresses. (A tab with no address, and
    #: about:blank, count too: _is_empty_tab.) chrome://new-tab-page joined on
    #: 2026-12-13: Chrome 159 starts there, the list did not know it, and a
    #: first browser_open left the New Tab page beside its own tab. These are
    #: PREFIXES of internal addresses; a New Tab page served from the web is
    #: in EMPTY_TAB_WEB_PAGES, matched whole.
    EMPTY_TAB_PREFIXES = ("chrome://newtab", "chrome://new-tab-page", "edge://newtab")

    #: New Tab pages that are served from the WEB, as (scheme, host, path) —
    #: matched WHOLE, never as a prefix and never by the query. One entry,
    #: observed once (2026-12-13, Edge 160, en-GB): Edge starts on
    #: https://ntp.msn.com/edge/ntp?locale=en-GB&title=New+tab&…, and that is
    #: also what the browser itself calls the tab (Chrome calls its own
    #: chrome://newtab/), so there is no internal address to know instead.
    #: Whole, because a service worker lives under the same prefix
    #: (/edge/ntp/service-worker.js) and the query carries the locale. A fresh
    #: launch never meets this page — the browser is started on about:blank —
    #: but an Edge that was already running on it got a second tab (the user:
    #: "fix the Edge new-tab page issue").
    EMPTY_TAB_WEB_PAGES = (("https", "ntp.msn.com", "/edge/ntp"),)

    @classmethod
    def _is_empty_tab(cls, url):
        """Whether a tab at `url` holds nothing that a browser_open must
        leave alone. Narrow on purpose: any other page gets a new tab — and a
        dialog of the browser's own is never called empty here (the task page
        must not be loaded into one): _first_tab passes it over instead."""
        url = url or ""
        if url in ("", "about:blank") or url.startswith(cls.EMPTY_TAB_PREFIXES):
            return True
        try:
            parts = urlsplit(url)
        except ValueError:
            return False
        return (parts.scheme.lower(), parts.netloc.lower(), parts.path) in cls.EMPTY_TAB_WEB_PAGES

    def _first_tab(self, pages):
        """The first of `pages` that is a TAB — a page that sits in a browser
        window — or the first page when none can be told to be one.

        The connection's first page was taken as the tools' page, whatever it
        was. On a fresh Edge profile that is, as often as not, a first-run
        dialog: edge://sync-confirmation-dialog/, a page target with NO
        browser window (measured 2026-12-13 on scratch profiles, Edge 160:
        the dialog came first in about half the connections, the tab in the
        rest; Browser.getWindowForTarget answers such a target with an error
        and every ordinary Chrome and Edge tab with its window). The tools
        then worked on the dialog, and browser_open — finding a "page" that
        was not empty — opened a second tab beside the blank one.

        Still the FIRST tab, not the emptiest: which tab is taken in a
        browser with several is what callers' ownership checks stand on. The
        dialog is passed over, not dismissed. And when no page passes, or the
        browser cannot be asked at all, the answer is the old one — the first
        page — never a new tab: a failed check must not cost an ordinary
        browser a second tab."""
        try:
            root = self._browser.new_browser_cdp_session()
        except Exception:
            return pages[0]
        try:
            for page in pages:
                try:
                    session = page.context.new_cdp_session(page)
                    try:
                        target_id = session.send("Target.getTargetInfo")["targetInfo"]["targetId"]
                    finally:
                        self._detach(session)
                    root.send("Browser.getWindowForTarget", {"targetId": target_id})
                except Exception:
                    continue
                return page
        finally:
            self._detach(root)
        return pages[0]

    @staticmethod
    def _detach(session):
        try:
            session.detach()
        except Exception:
            pass

    @staticmethod
    def _close_automation_command(debug_profile):
        """The command that closes the automation browser on `debug_profile`
        and only it: the repo's close_chrome script, which picks its
        processes by that path on their command line, so a personal browser
        window is never among them. "" when the script is not there."""
        if IS_WINDOWS:
            script = os.path.join(_BASE_DIR, "close_chrome.ps1")
            command = (f'powershell -NoProfile -ExecutionPolicy Bypass -File "{script}" '
                       f'-UserDataDir "{debug_profile}"')
        else:
            script = os.path.join(_BASE_DIR, "close_chrome.sh")
            command = f'bash "{script}" --user-data-dir "{debug_profile}"'
        return command if os.path.isfile(script) else ""

    @classmethod
    def _port_not_open_text(cls, browser_exe, debug_profile, waited):
        """What a model is told when the browser was launched and debug port
        9222 never opened.

        Until 2026-12-13 it read "Edge launched but debug port 9222 did not
        open. If Edge was already running without --remote-debugging-port,
        close all Edge windows and try again." — whatever had been launched,
        and from the days when the browser ran on the user's own profile.
        With the launched browser's name in it, that advice would have sent a
        model to close the user's everyday Chrome.

        Measured that day (Windows, Chrome 159, a scratch profile and port,
        a personal Chrome running throughout and never touched): a launch
        with the port opens it in half a second beside the personal browser,
        which is not involved; with a browser already running on the SAME
        profile without the port, the new process hands the launch to it and
        exits with code 0, and the port never opens; once that browser is
        closed the launch works again. So the text names the browser that was
        launched, says how long was waited (see _ensure_browser), and points
        at the one browser that can be the cause, by its profile folder."""
        name = os.path.splitext(os.path.basename(browser_exe))[0]
        closer = cls._close_automation_command(debug_profile)
        # The command goes LAST, on a line of its own, so that no sentence
        # runs on from it and nothing after it can be taken for part of it.
        how = f" This command closes only the automation browser:\n{closer}" if closer else ""
        return (
            f"The automation browser ({name}) was launched but its debug port 9222 did not "
            f"open in {round(waited)} seconds. Call browser_open again: the browser may only "
            "have been slow to start. If that fails too, an automation browser from an earlier "
            "run is probably still running without the debug port: such a browser takes over "
            "the launch, and the port never opens. Close that browser, then call browser_open "
            f"again. It is the one started with --user-data-dir={debug_profile} (the automation "
            "profile). Do NOT close the user's own browser windows: they run on a different "
            f"profile and are not the cause.{how}"
        )

    def _ensure_browser(self):
        if self._page is not None:
            try:
                self._page.title()
                return self._page
            except Exception:
                self._cleanup_browser()

        def _port_open(timeout=self.PORT_LOOK_TIMEOUT):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(timeout)
                return s.connect_ex(("127.0.0.1", 9222)) == 0

        if not _port_open():
            if IS_WINDOWS:
                edge_paths = [
                    os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
                    os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
                    os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
                    os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
                    os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
                    os.path.expandvars(r"%LocalAppData%\Microsoft\Edge\Application\msedge.exe"),
                ]
            else:
                edge_paths = [
                    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
                    os.path.expanduser("~/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"),
                    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                ]
            edge_exe = None
            for p in edge_paths:
                if os.path.isfile(p):
                    edge_exe = p
                    break
            if not edge_exe:
                raise RuntimeError(
                    "No supported browser found. Install Brave Browser, Google Chrome, or Microsoft Edge."
                )
            if IS_WINDOWS:
                import tempfile
                debug_profile = os.path.join(tempfile.gettempdir(), "myagent_browser_debug")
            else:
                debug_profile = os.path.expanduser("~/Library/Application Support/MyAgent/browser_profile")
            os.makedirs(debug_profile, exist_ok=True)
            self._edge_process = subprocess.Popen(
                [edge_exe,
                 "--remote-debugging-port=9222",
                 "--no-first-run",
                 "--no-default-browser-check",
                 "--disable-features=Translate",
                 "--disable-popup-blocking",
                 f"--user-data-dir={debug_profile}",
                 # The page to start on: a blank one, which browser_open
                 # knows as empty and loads its page into. Left to itself
                 # each browser starts on a New Tab page of its own, at an
                 # address of its own (measured 2026-12-13 on scratch
                 # profiles: Chrome 159 chrome://new-tab-page/, Edge 160
                 # https://ntp.msn.com/edge/ntp?…; with this argument each
                 # opened on one about:blank tab).
                 "about:blank"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            # The wait ends on PORT_WAIT_SECONDS by the clock, whatever a look
            # at a closed port costs on this system: a look, a rest, a look …
            # until the port answers or the time is up. The last look is
            # given no longer than the time left, and neither is the last
            # rest, so the wait never runs past its limit; what was waited is
            # timed for the text, not assumed.
            started = time.monotonic()
            deadline = started + self.PORT_WAIT_SECONDS
            while True:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise RuntimeError(self._port_not_open_text(
                        edge_exe, debug_profile, time.monotonic() - started))
                if _port_open(min(self.PORT_LOOK_TIMEOUT, left)):
                    break
                left = deadline - time.monotonic()
                if left > 0:
                    time.sleep(min(self.PORT_LOOK_REST, left))

        from playwright.sync_api import sync_playwright
        self._playwright = sync_playwright().start()
        self._browser = self._playwright.chromium.connect_over_cdp("http://127.0.0.1:9222")
        contexts = self._browser.contexts
        pages = contexts[0].pages if contexts else []
        if pages:
            self._page = self._first_tab(pages)
        else:
            ctx = contexts[0] if contexts else self._browser.new_context()
            self._page = ctx.new_page()
        return self._page

    def _cleanup_browser(self):
        try:
            if self._browser:
                self._browser.close()
        except Exception:
            pass
        try:
            if self._playwright:
                self._playwright.stop()
        except Exception:
            pass
        self._playwright = None
        self._browser = None
        self._page = None

    def do_browser_open(self, url):
        try:
            page = self._ensure_browser()
            try:
                current_url = page.url or ""
            except Exception:
                current_url = ""
            if not self._is_empty_tab(current_url):
                self._page = page.context.new_page()
            self._page.goto(url, wait_until="domcontentloaded", timeout=30000)
            return f"Navigated to {url} — page title: {self._page.title()}"
        except Exception as e:
            return f"Browser open error: {e}"

    def do_browser_navigate(self, url):
        try:
            if not self._page:
                return "No browser connected. Call browser_open first."
            self._page.goto(url, wait_until="domcontentloaded", timeout=30000)
            return f"Navigated to {url} — page title: {self._page.title()}"
        except Exception as e:
            return f"Browser navigate error: {e}"

    def do_browser_click(self, selector=None, text=None):
        try:
            if not self._page:
                return "No browser connected. Call browser_open first."
            if selector:
                self._page.click(selector, timeout=5000)
                return f"Clicked element: {selector}"
            if text:
                self._page.get_by_text(text, exact=False).first.click(timeout=5000)
                return f"Clicked element with text: {text}"
            return "Provide either 'selector' or 'text' to click."
        except Exception as e:
            return f"Browser click error: {e}"

    @staticmethod
    def _browser_free_name(path):
        """`path`, or "name (2).ext", "name (3).ext" … — the first that does
        not exist yet."""
        if not os.path.exists(path):
            return path
        root, ext = os.path.splitext(path)
        n = 2
        while os.path.exists(f"{root} ({n}){ext}"):
            n += 1
        return f"{root} ({n}){ext}"

    def do_browser_download(self, save_path, selector=None, text=None, timeout_s=60):
        """Click a download trigger inside page.expect_download() and persist
        the file. Required because Playwright's CDP attach sets the browser-wide
        download behavior to allowAndName: every download lands as a random
        GUID in Playwright's temp dir and shows as failed in the browser UI
        unless the Download object is claimed and save_as()'d like this. The
        expect_download() context must be armed BEFORE the click — the event
        fires during the click, so click-then-wait always misses it."""
        try:
            if not self._page:
                return "No browser connected. Call browser_open first."
            if not selector and not text:
                return "Provide either 'selector' or 'text' for the download trigger."
            try:
                timeout_ms = max(5, min(int(timeout_s), 600)) * 1000
            except (TypeError, ValueError):
                timeout_ms = 60_000
            with self._page.expect_download(timeout=timeout_ms) as dl_info:
                if selector:
                    self._page.click(selector, timeout=5000)
                else:
                    self._page.get_by_text(text, exact=False).first.click(timeout=5000)
            download = dl_info.value
            suggested = download.suggested_filename or "download.bin"
            target = os.path.abspath(os.path.expanduser(save_path))
            if os.path.isdir(target):
                # Into a folder under the site's own file name — never over a
                # file already there (a monthly "statement.pdf" replaced last
                # month's): "statement (2).pdf" instead.
                target = self._browser_free_name(os.path.join(target, suggested))
            parent = os.path.dirname(target)
            if parent:
                os.makedirs(parent, exist_ok=True)
            # save_as() waits for the download to complete and raises with the
            # failure reason if it doesn't — no separate failure() poll needed.
            download.save_as(target)
            size = os.path.getsize(target)
            return f"Downloaded '{suggested}' -> {target} ({size:,} bytes)"
        except Exception as e:
            return f"Browser download error: {e}"

    def do_browser_fill(self, selector, value):
        try:
            if not self._page:
                return "No browser connected. Call browser_open first."
            self._page.fill(selector, value, timeout=5000)
            return f"Filled {selector} with value ({len(value)} chars)"
        except Exception as e:
            return f"Browser fill error: {e}"

    def do_browser_get_text(self, selector=None):
        try:
            if not self._page:
                return "No browser connected. Call browser_open first."
            if selector:
                text = self._page.inner_text(selector, timeout=5000)
            else:
                text = self._page.inner_text("body", timeout=10000)
            if len(text) > 20000:
                text = text[:20000] + "\n\n[Content truncated at 20k chars]"
            return text
        except Exception as e:
            return f"Browser get text error: {e}"

    def do_browser_run_js(self, code):
        try:
            if not self._page:
                return "No browser connected. Call browser_open first."
            stripped = code.strip()
            if stripped.startswith("return "):
                code = f"() => {{ {stripped} }}"
            result = self._page.evaluate(code)
            return json.dumps(result, indent=2, default=str) if result is not None else "[No return value]"
        except Exception as e:
            return f"Browser JS error: {e}"

    def do_browser_screenshot(self):
        try:
            if not self._page:
                return "No browser connected. Call browser_open first."
            raw = self._page.screenshot(type="png")
            img = Image.open(io.BytesIO(raw))
            orig_w, orig_h = img.size
            max_w = 2048
            if orig_w > max_w:
                ratio = orig_w / max_w
                new_h = int(orig_h / ratio)
                img = img.resize((max_w, new_h))
                img_w, img_h = max_w, new_h
            else:
                img_w, img_h = orig_w, orig_h
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            b64_data = base64.standard_b64encode(buf.getvalue()).decode("utf-8")
            return [
                {"type": "text", "text": f"Browser screenshot ({img_w}x{img_h})."},
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64_data}},
            ]
        except Exception as e:
            return f"Browser screenshot error: {e}"

    def do_browser_close(self):
        try:
            self._cleanup_browser()
            # Whichever browser _ensure_browser found: it said "Edge" until
            # 2026-12-13, also when the browser it had launched was Chrome.
            return "Browser connection closed. The browser is still running."
        except Exception as e:
            return f"Browser close error: {e}"

    def do_browser_wait_for(self, selector, timeout=10000):
        try:
            if not self._page:
                return "No browser connected. Call browser_open first."
            el = self._page.wait_for_selector(selector, timeout=timeout)
            text = el.inner_text() if el else ""
            return f"Element '{selector}' appeared. Text: {text[:500]}"
        except Exception as e:
            return f"Browser wait error: {e}"

    def do_browser_select(self, selector, value=None, label=None):
        try:
            if not self._page:
                return "No browser connected. Call browser_open first."
            if value:
                self._page.select_option(selector, value=value, timeout=5000)
                return f"Selected option with value '{value}' in {selector}"
            if label:
                self._page.select_option(selector, label=label, timeout=5000)
                return f"Selected option with label '{label}' in {selector}"
            return "Provide either 'value' or 'label' to select."
        except Exception as e:
            return f"Browser select error: {e}"

    def do_browser_get_elements(self, selector, limit=10):
        try:
            if not self._page:
                return "No browser connected. Call browser_open first."
            js = f"""
            (() => {{
                const els = document.querySelectorAll({json.dumps(selector)});
                const results = [];
                for (let i = 0; i < Math.min(els.length, {limit}); i++) {{
                    const el = els[i];
                    const rect = el.getBoundingClientRect();
                    const attrs = {{}};
                    for (const a of el.attributes) attrs[a.name] = a.value;
                    results.push({{
                        tag: el.tagName.toLowerCase(),
                        text: (el.innerText || el.textContent || '').substring(0, 200),
                        attrs: attrs,
                        visible: rect.width > 0 && rect.height > 0,
                        rect: {{top: Math.round(rect.top), left: Math.round(rect.left),
                                width: Math.round(rect.width), height: Math.round(rect.height)}}
                    }});
                }}
                return results;
            }})()
            """
            results = self._page.evaluate(js)
            if not results:
                return f"No elements found matching '{selector}'"
            lines = [f"Found {len(results)} element(s) matching '{selector}':"]
            lines.extend(
                f"  <{r['tag']}> text={r['text'][:80]!r}\n"
                f"      attrs: {r['attrs']}\n"
                f"      visible: {r['visible']}, rect: {r.get('rect', {})}"
                for r in results
            )
            return "\n".join(lines)
        except Exception as e:
            return f"browser_get_elements error: {e}"
