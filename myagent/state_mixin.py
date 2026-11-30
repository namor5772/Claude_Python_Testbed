import os
import re
import json
import time
import tempfile
import subprocess
import ctypes
import tkinter as tk
from tkinter import messagebox
from myagent import instruction_settings
from myagent.constants import (IS_WINDOWS, AGENT_LOCK_PREFIX, DEFAULT_GEOMETRY, _BASE_DIR,
                               PERIODIC_SAVE_MS)
from myagent.helpers import rotate_log_if_needed

# Optional diagnostic trace of every geometry save/restore, one line per event,
# to geometry_debug.log beside the state file (100 KB one-slot rotation). OFF by
# default; set MYAGENT_GEOMETRY_DEBUG=1 to turn it on — the reproduction switch
# for a "window comes back on the wrong monitor" report (it records the entry
# restored at launch and the geometry saved at each close, which is exactly what
# distinguishes a bad-save from a bad-restore). Best-effort, never fatal.
GEOMETRY_DEBUG = os.environ.get("MYAGENT_GEOMETRY_DEBUG", "").strip().lower() in ("1", "true", "yes", "on")
GEOMETRY_LOG_FILE = os.path.join(_BASE_DIR, "geometry_debug.log")
GEOMETRY_LOG_MAX_BYTES = 100_000

# Windows whose size/position persist per monitor layout, per instance
# (agent_state.json / agent_state_N.json): kind → key inside a layout entry.
# The on-disk key names predate this table and are kept so existing state
# files keep restoring unchanged.
GEOMETRY_KINDS = {
    "main": "geometry",
    "editor": "editor_geometry",
    "ps_safety": "ps_safety_dialog_geometry",
    "prompt": "prompt_dialog_geometry",
    "confirm": "confirm_dialog_geometry",
    "skills": "skills_dialog_geometry",
    "notes": "notes_dialog_geometry",       # the Instruction Editor's Notes dialog (2026-10-30)
    "skill_desc": "skill_desc_dialog_geometry",   # the Skills Manager's Description dialog (2026-10-31)
    "skill_files": "skill_files_dialog_geometry",  # the Skills Manager's Files dialog (2026-11-29)
    "memories": "memories_window_geometry",        # the Memories window (2026-11-29)
    "prompts": "prompts_window_geometry",          # the System Prompts window (2026-11-30)
}
# A saved position is usable only if enough of the window's title bar lands on
# a real monitor to grab it: at least GEOMETRY_VISIBLE_W px wide, and at least
# GEOMETRY_TITLE_VISIBLE_H px of the window's top GEOMETRY_TITLE_STRIP px.
GEOMETRY_VISIBLE_W = 50
GEOMETRY_TITLE_STRIP = 30
GEOMETRY_TITLE_VISIBLE_H = 10
# A saved main-window size below this is junk (a never-mapped root reports 1x1
# until Tk's first idle pass); the dialogs pass their own minimums.
MAIN_MIN_W, MAIN_MIN_H = 200, 150

# Windows only (Tk 8.6's Windows port): once a window is on screen its SIZE is
# compared with the one asked for and corrected by the residual, at most
# GEOMETRY_SETTLE_PASSES times — see _set_geometry. A residual beyond
# GEOMETRY_SETTLE_MAX_DELTA px on either axis is no frame difference (a
# minsize, a monitor edge) and is left alone rather than chased.
GEOMETRY_SETTLE_PASSES = 3
GEOMETRY_SETTLE_MAX_DELTA = 100

# When this module was imported — the process's start, near enough: an
# instance lock naming our own pid that is older than this can only be a
# crashed predecessor's (see _claim_instance_number).
_PROCESS_STARTED = time.time()


class StateMixin:

    # ── Instance Management ────────────────────────────────────────────

    @staticmethod
    def _is_pid_alive(pid):
        """Check if a process with the given PID is a running MyAgent.py instance.
        Verifies both that the executable is Python and that its command line
        contains 'MyAgent.py', so other Python processes (VS Code, Claude Code)
        don't falsely hold lock slots."""
        if IS_WINDOWS:
            try:
                kernel32 = ctypes.windll.kernel32
                psapi = ctypes.windll.psapi
                PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
                PROCESS_VM_READ = 0x0010
                handle = kernel32.OpenProcess(
                    PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ, False, pid
                )
                if not handle:
                    return False
                try:
                    # Get the executable name of the process
                    buf = ctypes.create_unicode_buffer(260)
                    if psapi.GetModuleBaseNameW(handle, None, buf, 260):
                        exe_name = buf.value.lower()
                        if exe_name not in ("python.exe", "pythonw.exe"):
                            return False
                    else:
                        return False
                finally:
                    kernel32.CloseHandle(handle)
                # Verify the command line names MyAgent.py. It is read straight
                # from the process (NtQueryInformationProcess): the wmic this
                # used is gone from current Windows 11 builds, and its failure
                # fell through to "accept the exe name" — so ANY python.exe
                # reusing a stale lock's PID (a Heartbeat child, a tool script)
                # held the slot, and the next launch became instance 2.
                cmdline = StateMixin._win_process_cmdline(pid)
                if cmdline is None:
                    return True   # unreadable: keep the exe-name answer (conservative)
                return "MyAgent.py" in cmdline
            except Exception:
                return False
        else:
            try:
                os.kill(pid, 0)
            except OSError:
                return False
            # PID exists — verify it belongs to a MyAgent.py process
            try:
                result = subprocess.run(
                    ["ps", "-p", str(pid), "-o", "command="],
                    capture_output=True, text=True, timeout=5,
                )
                return "MyAgent.py" in result.stdout
            except Exception:
                return True

    @staticmethod
    def _win_process_cmdline(pid):
        """Process `pid`'s command line (Windows 8.1+), or None when it cannot
        be read: NtQueryInformationProcess with ProcessCommandLineInformation
        (60), which needs only PROCESS_QUERY_LIMITED_INFORMATION — no WMI and
        no child process. Private WinDLL instances, so the argtypes set here
        never leak onto ctypes.windll's shared function objects."""
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32")
        ntdll = ctypes.WinDLL("ntdll")
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        query = ntdll.NtQueryInformationProcess
        query.restype = ctypes.c_long
        query.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                          wintypes.ULONG, ctypes.POINTER(wintypes.ULONG)]

        class _UnicodeString(ctypes.Structure):
            _fields_ = [("Length", wintypes.USHORT), ("MaximumLength", wintypes.USHORT),
                        ("Buffer", ctypes.c_void_p)]

        handle = kernel32.OpenProcess(0x1000, False, pid)   # QUERY_LIMITED_INFORMATION
        if not handle:
            return None
        try:
            # The answer is a UNICODE_STRING followed by its text in the same
            # buffer; a command line is at most 32767 UTF-16 units.
            buf = ctypes.create_string_buffer(65536 + ctypes.sizeof(_UnicodeString))
            returned = wintypes.ULONG(0)
            if query(handle, 60, buf, ctypes.sizeof(buf), ctypes.byref(returned)) != 0:
                return None
            text = _UnicodeString.from_buffer(buf)
            return ctypes.wstring_at(text.Buffer, text.Length // 2) if text.Buffer else ""
        finally:
            kernel32.CloseHandle(handle)

    def _claim_instance_number(self):
        """Claim the lowest available instance number via lock files.
        Each instance writes a lock file containing its PID. Stale locks
        (where the PID no longer exists) are cleaned up automatically.

        The claim itself is ATOMIC (O_CREAT|O_EXCL): siblings launched in the
        same instant — parallel run_instruction fan-out spawns children
        simultaneously — must not both claim slot N and then share
        agent_state_N.json / delete each other's lock. The loser of the
        exclusive create gets FileExistsError and moves to the next slot."""
        me = str(os.getpid())
        for num in range(1, 100):
            lock_path = f"{AGENT_LOCK_PREFIX}{num}.lock"
            if os.path.exists(lock_path):
                claimed_by_live = False
                stale_content = None
                try:
                    with open(lock_path) as f:
                        stale_content = f.read().strip()
                    # A lock naming OUR pid that predates this process is a
                    # crashed predecessor's whose pid Windows handed us — we
                    # are alive, so the liveness check alone would call it
                    # live and push this launch to the next slot. (One written
                    # since we started is a claimant's: the parallel-children
                    # tests model siblings as threads sharing our pid.)
                    own_predecessor = (stale_content == me and
                                       os.path.getmtime(lock_path) < _PROCESS_STARTED)
                    claimed_by_live = (not own_predecessor
                                       and self._is_pid_alive(int(stale_content)))
                except (ValueError, OSError):
                    # Unreadable PID: a sibling may be mid-claim (its O_EXCL
                    # create landed, its PID write hasn't yet). A FRESH lock is
                    # therefore assumed live; only an old unreadable lock is
                    # stale (crash leftovers don't get younger).
                    try:
                        claimed_by_live = (
                            time.time() - os.path.getmtime(lock_path)) < 5
                    except OSError:
                        pass  # vanished — race for the empty slot below
                if claimed_by_live:
                    continue  # slot taken
                # Judged stale — remove it under a per-slot mutex dir.
                # A bare check-then-remove is itself a TOCTOU: os.remove is
                # path-based and can't tell inode generations apart, so a
                # reclaimer descheduled between its re-read and its remove
                # would delete a sibling's FRESH replacement lock and both
                # would own the slot (the storm test hits this reliably on
                # macOS). The mutex serializes judge→remove; creation stays
                # arbitrated by O_EXCL below.
                if not self._reclaim_stale_lock(lock_path, stale_content):
                    continue  # a sibling owns or is reclaiming it
            # Claim this slot atomically; write the PID on the raw fd right
            # away so the unreadable-lock window above stays microscopic.
            try:
                fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                try:
                    os.write(fd, me.encode("ascii"))
                finally:
                    os.close(fd)
            except OSError:  # FileExistsError: a sibling won this slot
                continue
            # Verify ownership: a sibling that judged the PREVIOUS occupant
            # stale can have removed our fresh lock inside its judge→remove
            # window. If the file no longer says "us", the slot is theirs.
            try:
                with open(lock_path) as f:
                    if f.read().strip() != me:
                        continue  # clobbered — move on to the next slot
            except OSError:
                continue  # our lock vanished — move on
            self._lock_path = lock_path
            return num
        # Fallback — shouldn't happen
        self._lock_path = None
        return 1

    @staticmethod
    def _reclaim_stale_lock(lock_path, judged_content):
        """Remove a judged-stale lock atomically w.r.t. sibling reclaimers.

        Returns True when the slot is free to O_EXCL-create (we removed the
        stale lock, or it was already gone), False when the slot should be
        skipped (a sibling owns it, is mid-reclaim, or the state is unclear).

        The mutex is a directory (os.mkdir is atomic on POSIX and Windows);
        the lock content is re-validated INSIDE the mutex so only the exact
        file generation that was judged stale can be removed. A crashed
        reclaimer's leftover mutex (the mkdir→rmdir window is a few
        syscalls) is cleared once it is older than 10s; this claimant still
        skips the slot and retries on a later pass/launch."""
        mutex = lock_path + ".reclaim"
        try:
            os.mkdir(mutex)
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(mutex) > 10:
                    os.rmdir(mutex)
            except OSError:
                pass
            return False
        except OSError:
            return False
        try:
            try:
                with open(lock_path) as f:
                    current = f.read().strip()
            except FileNotFoundError:
                return True  # already cleared — race for the empty slot
            except OSError:
                return False  # unreadable now — leave it for a later pass
            if judged_content is None or current != judged_content:
                return False  # changed hands — a sibling owns it now
            try:
                os.remove(lock_path)
            except FileNotFoundError:
                pass
            except OSError:
                return False
            return True
        finally:
            try:
                os.rmdir(mutex)
            except OSError:
                pass

    def _release_instance_lock(self):
        """Remove this instance's lock file."""
        lock_path = getattr(self, '_lock_path', None)
        if lock_path and os.path.exists(lock_path):
            try:
                os.remove(lock_path)
            except OSError:
                pass

    # ── Display Geometry ───────────────────────────────────────────────

    @staticmethod
    def _get_macos_display_rects():
        """Return list of (left, top, right, bottom) for each display via CoreGraphics."""
        try:
            cg = ctypes.cdll.LoadLibrary(
                '/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics')

            class CGPoint(ctypes.Structure):
                _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

            class CGSize(ctypes.Structure):
                _fields_ = [("width", ctypes.c_double), ("height", ctypes.c_double)]

            class CGRect(ctypes.Structure):
                _fields_ = [("origin", CGPoint), ("size", CGSize)]

            max_displays = 16
            display_ids = (ctypes.c_uint32 * max_displays)()
            display_count = ctypes.c_uint32()
            cg.CGGetActiveDisplayList(max_displays, display_ids,
                                      ctypes.byref(display_count))

            cg.CGDisplayBounds.restype = CGRect

            rects = []
            for i in range(display_count.value):
                bounds = cg.CGDisplayBounds(display_ids[i])
                left = int(bounds.origin.x)
                top = int(bounds.origin.y)
                right = int(bounds.origin.x + bounds.size.width)
                bottom = int(bounds.origin.y + bounds.size.height)
                rects.append((left, top, right, bottom))
            return rects
        except Exception:
            return []

    @staticmethod
    def _get_windows_display_rects():
        """Return list of (left, top, right, bottom) for each display via EnumDisplayMonitors.
        Primary monitor (origin 0,0) is always first. Physical pixels under the
        PER_MONITOR_AWARE_V2 context MyAgent.py sets before Tk loads — the same
        units Tk's `wm geometry` reports, so saved positions compare directly."""
        try:
            user32 = ctypes.windll.user32

            class RECT(ctypes.Structure):
                _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                            ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

            monitors = []
            # BOOL CALLBACK MonitorEnumProc(HMONITOR, HDC, LPRECT, LPARAM) —
            # the handles and LPARAM are pointer-sized on x64
            MONITORENUMPROC = ctypes.WINFUNCTYPE(
                ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
                ctypes.POINTER(RECT), ctypes.c_void_p)

            def callback(hMonitor, hdcMonitor, lprcMonitor, dwData):
                r = lprcMonitor[0]
                monitors.append((r.left, r.top, r.right, r.bottom))
                return 1

            user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(callback), 0)
            if monitors:
                # Primary monitor has origin (0,0); sort it first, then by position
                monitors.sort(key=lambda r: (r[0] != 0 or r[1] != 0, r[0], r[1]))
                return monitors
        except Exception:
            pass
        return []

    @staticmethod
    def _get_display_rects():
        """Return list of (left, top, right, bottom) for each display. Cross-platform."""
        if IS_WINDOWS:
            return StateMixin._get_windows_display_rects()
        return StateMixin._get_macos_display_rects()

    @staticmethod
    def _get_virtual_screen_bounds():
        """Return (vx, vy, vw, vh) covering all monitors."""
        if IS_WINDOWS:
            try:
                user32 = ctypes.windll.user32
                vx = user32.GetSystemMetrics(76)   # SM_XVIRTUALSCREEN
                vy = user32.GetSystemMetrics(77)   # SM_YVIRTUALSCREEN
                vw = user32.GetSystemMetrics(78)   # SM_CXVIRTUALSCREEN
                vh = user32.GetSystemMetrics(79)   # SM_CYVIRTUALSCREEN
                if vw > 0 and vh > 0:
                    return vx, vy, vw, vh
            except Exception:
                pass
        else:
            # macOS: use CoreGraphics
            rects = StateMixin._get_macos_display_rects()
            if rects:
                min_x = min(r[0] for r in rects)
                min_y = min(r[1] for r in rects)
                max_x = max(r[2] for r in rects)
                max_y = max(r[3] for r in rects)
                vw = max_x - min_x
                vh = max_y - min_y
                if vw > 0 and vh > 0:
                    return min_x, min_y, vw, vh
        # Fallback: primary monitor only
        return 0, 0, 1920, 1080

    @staticmethod
    def _monitor_rects():
        """Every monitor's rect, falling back to the virtual desktop as one rect."""
        rects = StateMixin._get_display_rects()
        if rects:
            return list(rects)
        vx, vy, vw, vh = StateMixin._get_virtual_screen_bounds()
        return [(vx, vy, vx + vw, vy + vh)]

    @staticmethod
    def _primary_rect():
        """The monitor containing the origin (the primary), else the first one."""
        rects = StateMixin._monitor_rects()
        for rect in rects:
            left, top, right, bottom = rect
            if left <= 0 < right and top <= 0 < bottom:
                return rect
        return rects[0]

    @staticmethod
    def _get_monitor_config_key():
        """Return a string key identifying the current monitor layout, e.g.
        '-2560,0,0,1440|0,0,2560,1440' — every monitor's rect (Win32
        EnumDisplayMonitors / macOS CoreGraphics), sorted. Docked vs undocked,
        a rearrangement, or a monitor that has dropped off the bus each
        produce a different key, so every layout keeps its own set of window
        positions."""
        rects = StateMixin._get_display_rects()
        if rects:
            return "|".join(",".join(str(v) for v in rect) for rect in sorted(rects))
        # Fallback: use virtual screen bounds
        vx, vy, vw, vh = StateMixin._get_virtual_screen_bounds()
        return f"{vx},{vy},{vx + vw},{vy + vh}"

    @staticmethod
    def _parse_geometry(geo):
        """'WxH+X+Y' → (w, h, x, y), else None. X/Y may be negative — '+-723'
        is how Tk reports a window left of (or above) the primary monitor. A
        size-only string (DEFAULT_GEOMETRY) or Tk's right/bottom-anchored
        '-X' form, which this app never writes, is not a restorable position."""
        m = re.fullmatch(r"=?(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", str(geo or "").strip())
        if not m:
            return None
        return tuple(int(g) for g in m.groups())

    @staticmethod
    def _geometry_visible(x, y, w, h):
        """True when enough of the window's title bar lies on SOME monitor to
        grab it. Checked per monitor rather than against the virtual desktop's
        bounding box — an L-shaped layout has dead corners inside that box."""
        for left, top, right, bottom in StateMixin._monitor_rects():
            overlap_w = min(x + w, right) - max(x, left)
            overlap_h = min(y + GEOMETRY_TITLE_STRIP, bottom) - max(y, top)
            if overlap_w >= GEOMETRY_VISIBLE_W and overlap_h >= GEOMETRY_TITLE_VISIBLE_H:
                return True
        return False

    @staticmethod
    def _sanitize_geometry(geo, min_w=MAIN_MIN_W, min_h=MAIN_MIN_H):
        """Return `geo` normalised if it is a usable position on the CURRENT
        layout, else None — the caller then applies its own default (each
        dialog has its own; the main window uses _default_main_geometry(),
        DEFAULT_GEOMETRY centred on the primary monitor). Rejects
        tiny windows and positions whose title bar no monitor shows."""
        parsed = StateMixin._parse_geometry(geo)
        if parsed is None:
            return None
        w, h, x, y = parsed
        if w < min_w or h < min_h:
            return None
        if not StateMixin._geometry_visible(x, y, w, h):
            return None
        return f"{w}x{h}+{x}+{y}"

    @staticmethod
    def _clamp_to_monitor(x, y, w, h):
        """Shift (x, y) so a w×h window sits inside the monitor containing that
        point (the primary if none does)."""
        home = StateMixin._primary_rect()
        for rect in StateMixin._monitor_rects():
            left, top, right, bottom = rect
            if left <= x < right and top <= y < bottom:
                home = rect
                break
        left, top, right, bottom = home
        x = max(left, min(x, right - w))
        y = max(top, min(y, bottom - h))
        return x, y

    # ── Window Geometry Persistence (main window + every dialog) ───────
    #
    # One mechanism for every persisted window (GEOMETRY_KINDS): `_remember_geometry`
    # captures a window's REAL geometry into a per-process cache,
    # `_place_window` positions a dialog from that cache (or its default),
    # `_set_geometry` is the one way any of them is sized (the Windows
    # mixed-scale size correction lives there), and `_save_last_state` /
    # `_load_last_state` move the cache to and from this instance's state
    # file under the current monitor-layout key.

    def _geo_cache(self):
        """kind → last known NORMAL-state geometry (current layout)."""
        cache = getattr(self, "_geometry_cache", None)
        if cache is None:
            cache = self._geometry_cache = {}
        return cache

    def _remember_geometry(self, kind, win):
        """Cache `win`'s current geometry for `kind` — but only a REAL one: the
        window must be mapped and in the normal state.

        Why the guards (all three bit on Windows):
        - a never-mapped root reports '1x1+X+Y' until Tk's first idle pass, so
          the save in __init__ used to write a junk size that the next launch
          rejected as too small — and the window fell back to the primary
          monitor;
        - a maximized window reports the ZOOMED size with the NORMAL position
          ('2560x1417+-723+73'), a chimera that restored as a giant
          un-maximized window straddling both monitors — instead the zoomed
          flag is recorded and the last normal geometry kept;
        - an iconified window still holds its normal geometry but is left
          alone, so closing minimized-from-maximized still restores maximized.
        Returns the cached geometry, or None when nothing was captured."""
        try:
            if not win.winfo_exists():
                return None
            state = win.state()
        except tk.TclError:
            return None
        if kind == "main" and state in ("normal", "zoomed"):
            self._main_zoomed = (state == "zoomed")
        try:
            if state != "normal" or not win.winfo_ismapped():
                return None
            geo = win.geometry()
        except tk.TclError:
            return None
        parsed = self._parse_geometry(geo)
        if parsed is None or parsed[0] <= 1 or parsed[1] <= 1:
            return None
        self._geo_cache()[kind] = geo
        self._geometry_dirty = True
        return geo

    def _saved_geometry(self, kind, min_w=MAIN_MIN_W, min_h=MAIN_MIN_H):
        """The cached geometry for `kind`, if still visible on the current layout."""
        geo = self._geo_cache().get(kind)
        return self._sanitize_geometry(geo, min_w, min_h) if geo else None

    # ── Setting a geometry: the one way, every platform ────────────────

    def _set_geometry(self, win, geo):
        """The ONE way a persisted window's geometry is set — `_place_window`,
        the main-window restore, the monitor reclaim and PS Safety's re-apply
        all come through here — because on Windows a plain `win.geometry(geo)`
        does not give the size it names on a monitor whose scale differs from
        the primary's.

        Tk 8.6's Windows port sizes the frame around a window from the PRIMARY
        monitor's border metrics, while Windows (the process is per-monitor
        DPI aware) draws the frame at the monitor's own scale. Measured
        2026-10-02 on the laptop — a 150 % panel with a 100 % screen beside
        it: a window asked to be 613x946 on the 100 % screen maps as 619x963,
        the two frames' difference (6 px of width, 17 of height); Tk then
        re-measures the frame's HEIGHT from the mapped window but never its
        WIDTH, so every later width request on that screen comes out 6 px
        wide for the window's life. The app saves what Tk reports, so each
        launch grew the main window and every dialog by one frame difference
        — the "moves right a little each time it is reopened" report.

        So: the geometry is applied, and once the window is shown in the
        normal state (at once if it already is; else at its first <Map>, or
        for a maximized start at the first <Configure> after it returns to
        normal) `_settle_geometry` re-applies it and corrects the residual.
        A size-less `geo` ('' or '+x+y') is applied as is and cancels a
        pending correction — Model Setup gives its size back to Tk that way.
        Positions are exact on every platform and are never adjusted; off
        Windows this is `win.geometry(geo)`."""
        if not IS_WINDOWS or self._parse_geometry(geo) is None:
            win.geometry(geo)
            win._geometry_intent = None
            return
        if not getattr(win, "_geometry_settle_bound", False):
            win._geometry_settle_bound = True
            for seq in ("<Map>", "<Configure>"):
                win.bind(seq, lambda e, w=win: self._settle_when_shown(w, e), add="+")
        if self._shown_normal(win):
            win._geometry_intent = None
            self._settle_geometry(win, geo)
        else:
            win.geometry(geo)
            win._geometry_intent = geo

    @staticmethod
    def _shown_normal(win):
        """True while `win` is mapped in the normal state — the only state in
        which a size request takes effect at once (Tk parks one made while
        zoomed or iconic until the window is normal again)."""
        try:
            return bool(win.winfo_exists() and win.winfo_ismapped() and win.state() == "normal")
        except tk.TclError:
            return False

    def _settle_when_shown(self, win, event=None):
        """The <Map> / <Configure> handler: run the pending correction once the
        window is shown normal. Both bindings fire for every descendant too (a
        toplevel's path is in its children's bindtags), hence the identity
        check; the intent is cleared BEFORE the settle, whose own <Configure>s
        then find nothing to do — and a later move or resize by the user is
        never undone, because nothing is pending any more."""
        if event is not None and str(event.widget) != str(win):
            return
        geo = getattr(win, "_geometry_intent", None)
        if not geo or not self._shown_normal(win):
            return
        win._geometry_intent = None
        self._settle_geometry(win, geo)

    def _settle_geometry(self, win, geo):
        """Apply `geo` to a SHOWN window and make its size come out as asked:
        read the size Tk reports after each request and ask again with the
        residual taken off, at most GEOMETRY_SETTLE_PASSES times (two on the
        mixed-scale laptop, one wherever Tk gets it right). Pure Tk — no
        Win32 metrics — so it corrects whatever the frame difference is, in
        either direction, and an idle flush is enough for the read-back
        because Windows applies the request synchronously. A residual beyond
        GEOMETRY_SETTLE_MAX_DELTA is no frame difference (a minsize, a
        monitor edge) and is left alone rather than chased."""
        target = self._parse_geometry(geo)
        if target is None:
            return
        w, h, x, y = target
        ask_w, ask_h = w, h
        for _ in range(GEOMETRY_SETTLE_PASSES):
            try:
                win.geometry(f"{ask_w}x{ask_h}+{x}+{y}")
                win.update_idletasks()
                got = self._parse_geometry(win.geometry())
            except tk.TclError:
                return
            if got is None:
                return
            dw, dh = got[0] - w, got[1] - h
            if (dw, dh) == (0, 0) or max(abs(dw), abs(dh)) > GEOMETRY_SETTLE_MAX_DELTA:
                return
            ask_w, ask_h = max(1, ask_w - dw), max(1, ask_h - dh)

    def _place_window(self, win, kind, default_size, parent=None, min_size=(200, 150)):
        """Position a dialog before it is shown: the saved geometry for `kind`
        when still visible on this layout; else the saved SIZE — the user's
        resize survives a monitor change, only the position is lost — or, with
        nothing saved (or a too-small saved size), `default_size`; either one
        shrunk to fit the monitor, centred on `parent` — the main window by
        default — and clamped onto that monitor. A withdrawn parent
        (--headless) centres the dialog on the primary monitor instead.
        Returns the geometry applied (the PS Safety dialog re-applies it after
        mapping). SelfBot's `_place_dialog` mirrors these three branches."""
        geo = self._saved_geometry(kind, *min_size)
        if geo is None:
            w, h = default_size
            saved = self._parse_geometry(self._geo_cache().get(kind))
            if saved and saved[0] >= min_size[0] and saved[1] >= min_size[1]:
                w, h = saved[0], saved[1]
            parent = parent if parent is not None else self.root
            try:
                mapped = bool(parent.winfo_ismapped())
                px, py = parent.winfo_x(), parent.winfo_y()
                pw, ph = parent.winfo_width(), parent.winfo_height()
            except tk.TclError:
                mapped = False
            left, top, right, bottom = self._primary_rect()
            if mapped:
                cx, cy = px + pw // 2, py + ph // 2
            else:
                cx, cy = (left + right) // 2, (top + bottom) // 2
            for rect in self._monitor_rects():
                if rect[0] <= cx < rect[2] and rect[1] <= cy < rect[3]:
                    left, top, right, bottom = rect
                    break
            w, h = min(w, right - left), min(h, bottom - top)
            x, y = self._clamp_to_monitor(cx - w // 2, cy - h // 2, w, h)
            geo = f"{w}x{h}+{x}+{y}"
        self._set_geometry(win, geo)
        return geo

    def _open_geometry_windows(self):
        """(kind, window) for every persisted window currently open."""
        pairs = (("main", getattr(self, "root", None)),
                 ("editor", getattr(self, "instruction_editor_window", None)),
                 ("skills", getattr(self, "skills_editor_window", None)),
                 ("ps_safety", getattr(self, "_ps_safety_dialog", None)),
                 ("prompt", getattr(self, "_prompt_dialog", None)),
                 ("confirm", getattr(self, "_confirm_dialog", None)),
                 ("notes", getattr(self, "_notes_dialog", None)),
                 ("skill_desc", getattr(self, "_desc_dialog", None)),
                 ("skill_files", getattr(self, "_files_dialog", None)),
                 ("memories", getattr(self, "_memories_window", None)),
                 ("prompts", getattr(self, "_prompts_window", None)))
        out = []
        for kind, win in pairs:
            try:
                if win is not None and win.winfo_exists():
                    out.append((kind, win))
            except tk.TclError:
                pass
        return out

    def _build_geometry_entry(self):
        """Snapshot of every window's geometry for the current layout: open
        windows are re-captured live, closed ones contribute their cached
        last-known geometry. Empty when nothing real was ever captured."""
        for kind, win in self._open_geometry_windows():
            self._remember_geometry(kind, win)
        cache = self._geo_cache()
        entry = {key: cache[kind] for kind, key in GEOMETRY_KINDS.items() if cache.get(kind)}
        if entry:
            entry["main_zoomed"] = bool(getattr(self, "_main_zoomed", False))
            entry["saved_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        return entry

    def _geometries_for_save(self, existing_geometries, config_key):
        """The `geometries` dict to write. Other layouts' entries are preserved;
        this layout's entry is replaced only once a real geometry has been
        captured in this process (`_geometry_dirty`): a --headless run whose
        window never showed, or a launch still unmapped, must not overwrite a
        good entry with stale loaded values — possibly under a different key,
        if a monitor came or went during the run."""
        all_geos = dict(existing_geometries) if isinstance(existing_geometries, dict) else {}
        if getattr(self, "_geometry_dirty", False):
            entry = self._build_geometry_entry()
            if entry:
                all_geos[config_key] = entry
                self._geo_log("save", geometry=entry.get("geometry"),
                              zoomed=entry.get("main_zoomed"))
            else:
                self._geo_log("save-skip", why="no-real-geometry-captured")
        else:
            self._geo_log("save-skip", why="not-dirty",
                          existing=(all_geos.get(config_key) or {}).get("geometry"))
        return all_geos

    def _select_geometry_entry(self, state, config_key):
        """The layout entry to restore: this layout's own, else the legacy flat
        fields, else the most recently saved layout whose main-window position
        is still visible here — so a monitor that dropped off the bus, or a
        first launch after rearranging, keeps the window where it was rather
        than resetting it to the primary monitor."""
        all_geos = state.get("geometries")
        if not isinstance(all_geos, dict):
            all_geos = {}
        entry = all_geos.get(config_key)
        if isinstance(entry, dict):
            return entry
        if "geometry" in state:  # pre-per-layout state file
            return {k: state[k] for k in GEOMETRY_KINDS.values() if k in state}
        by_recency = sorted(
            (e for e in all_geos.values() if isinstance(e, dict)),
            key=lambda e: str(e.get("saved_at", "")), reverse=True)
        for entry in by_recency:
            if self._sanitize_geometry(entry.get("geometry")):
                return entry
        return {}

    def _default_main_geometry(self, size=None):
        """DEFAULT_GEOMETRY's size — or `size`, (w, h), the saved window's when
        only its POSITION was unusable (since 2026-10-13: the user's resize
        survives a monitor change, as it does for the dialogs and in MyBackup /
        CSVEditor / TodoList) — explicitly centred on the primary monitor.
        Without the +x+y the WM chooses the spot, which is NOT reliably the
        primary on a multi-monitor box — the same reason every dialog computes
        its own fallback position rather than leaving it to the WM."""
        if size:
            w, h = size
        else:
            m = re.match(r"(\d+)x(\d+)", DEFAULT_GEOMETRY)
            w, h = (int(m.group(1)), int(m.group(2))) if m else (1050, 930)
        left, top, right, bottom = self._primary_rect()
        w, h = min(w, right - left), min(h, bottom - top)
        x, y = self._clamp_to_monitor(
            left + (right - left - w) // 2, top + (bottom - top - h) // 2, w, h)
        return f"{w}x{h}+{x}+{y}"

    def _apply_geometry_entry(self, entry):
        """Restore a layout entry: cache every window's geometry (dialogs are
        re-validated when they open) and place the main window — its saved
        position when visible, else centred on the primary monitor — re-
        maximized if it was closed maximized."""
        self._geo_log("restore-entry", geometry=entry.get("geometry"),
                      zoomed=entry.get("main_zoomed"), keys=",".join(sorted(entry)))
        cache = self._geo_cache()
        for kind, key in GEOMETRY_KINDS.items():
            geo = entry.get(key)
            if self._parse_geometry(geo):
                cache[kind] = geo
        main = cache.get("main")
        zoomed = entry.get("main_zoomed")
        if zoomed is None and main:
            # Entry written before the zoomed flag existed: a width equal to a
            # monitor's is the old code's maximized chimera (zoomed size +
            # normal position) — restore it maximized, at the default size.
            w, h, x, y = self._parse_geometry(main)
            if any(w == rect[2] - rect[0] for rect in self._get_display_rects()):
                main = f"{DEFAULT_GEOMETRY.split('+')[0]}+{x}+{y}"
                zoomed = True
                self._geometry_dirty = True  # heal the file on the first save
        geo = self._sanitize_geometry(main) if main else None
        if geo:
            cache["main"] = geo
            self._set_geometry(self.root, geo)
        else:
            cache.pop("main", None)
            # Only the position was unusable (its monitor is gone): the saved
            # SIZE survives, centred on the primary; a junk size takes the default.
            parsed = self._parse_geometry(main) if main else None
            size = parsed[:2] if parsed and parsed[0] >= MAIN_MIN_W and parsed[1] >= MAIN_MIN_H else None
            geo = self._default_main_geometry(size)
            self._set_geometry(self.root, geo)
            self._geo_log("restore-default", applied=geo, rejected=main)
        self._main_zoomed = bool(zoomed)
        if self._main_zoomed:
            try:
                self.root.state("zoomed")
            except tk.TclError:
                self._main_zoomed = False
        # Remember where we placed the window so _reassert_main_geometry can
        # reclaim it if an external window manager (PowerToys FancyZones'
        # "open on active monitor" / "move to last zone", DisplayFusion, …)
        # yanks it to another monitor the moment it maps — the reason the main
        # window drifted while the dialogs (which re-assert on show) did not.
        self._reassert_geo = None if self._main_zoomed else geo
        self._geo_log("restore-applied", applied=geo, zoomed=self._main_zoomed)

    def _monitor_index_of_center(self, x, y, w, h):
        """Index (into _monitor_rects()) of the monitor holding the window's
        centre, or -1 if it is off every monitor."""
        cx, cy = x + w // 2, y + h // 2
        for i, (left, top, right, bottom) in enumerate(self._monitor_rects()):
            if left <= cx < right and top <= cy < bottom:
                return i
        return -1

    # Seconds after launch during which the restored monitor is defended
    # against an external mover; long enough to cover FancyZones acting on the
    # map event, short enough never to fight a deliberate move.
    REASSERT_WINDOW_SECS = 1.5

    def _start_geometry_reassert(self):
        """Arm the post-launch monitor-reclaim: open a short time window during
        which `_maybe_reclaim_monitor` (driven by the root's <Configure> and a
        few scheduled fallbacks) pulls the window back if an external mover
        drifts it to another monitor. No-op for a maximized restore or when no
        specific position was restored. Scheduled from __init__ after
        _load_last_state."""
        if not getattr(self, "_reassert_geo", None):
            return
        self._reassert_until = time.monotonic() + self.REASSERT_WINDOW_SECS
        # <Configure> catches the drift the instant it happens; these fallbacks
        # cover the case where the mover suppresses/coalesces that event.
        for delay in (150, 400, 800, 1200, 1500):
            self.root.after(delay, self._maybe_reclaim_monitor)

    def _maybe_reclaim_monitor(self):
        """Within the arm window, reclaim the restored spot ONLY when the window
        has drifted to a DIFFERENT monitor than it was restored to — the
        external-mover (FancyZones "open on active monitor") signature. A
        same-monitor nudge is left alone, and after the window closes it does
        nothing, so this never fights a deliberate move."""
        geo = getattr(self, "_reassert_geo", None)
        if not geo or getattr(self, "_main_zoomed", False):
            return
        if time.monotonic() > getattr(self, "_reassert_until", 0.0):
            return
        try:
            if not self.root.winfo_exists() or self.root.state() != "normal":
                return
            cur = self._parse_geometry(self.root.geometry())
            tgt = self._parse_geometry(geo)
            if not (cur and tgt):
                return
            if self._monitor_index_of_center(*cur) != self._monitor_index_of_center(*tgt):
                self._set_geometry(self.root, geo)
                self._geo_log("reassert", target=geo, drifted_from=f"{cur[2]}+{cur[3]}")
        except tk.TclError:
            pass

    def _geo_log(self, event, **fields):
        """Append one diagnostic line about a geometry save/restore. No-op
        unless MYAGENT_GEOMETRY_DEBUG is set — see GEOMETRY_DEBUG."""
        if not GEOMETRY_DEBUG:
            return
        try:
            rotate_log_if_needed(GEOMETRY_LOG_FILE, GEOMETRY_LOG_MAX_BYTES)
            inst = getattr(self, "_instance_num", "?")
            try:
                live = f"{self.root.state()}:{self.root.geometry()}" if self.root.winfo_exists() else "-"
            except tk.TclError:
                live = "-"
            parts = [time.strftime("%Y-%m-%d %H:%M:%S"), f"inst{inst}", event,
                     f"key={self._get_monitor_config_key()}", f"live={live}"]
            parts += [f"{k}={v}" for k, v in fields.items()]
            with open(GEOMETRY_LOG_FILE, "a", encoding="utf-8") as f:
                f.write(" | ".join(parts) + "\n")
        except Exception:
            pass

    def _bind_geometry_tracking(self):
        """Keep the main window's last NORMAL geometry current as it moves and
        resizes, so closing it maximized (or minimized) still persists the
        un-maximized spot. <Configure> on the root also fires for every
        descendant widget, hence the identity check."""
        def _on_configure(event):
            if event.widget is self.root or str(event.widget) == ".":
                self._remember_geometry("main", self.root)
                self._maybe_reclaim_monitor()
        self.root.bind("<Configure>", _on_configure, add="+")

    # ── State Persistence ───────────────────────────────────────────────

    def _save_last_state(self):
        # A --headless run never writes the state file: its instruction,
        # provider and model are a child's (a Heartbeat run, a run_instruction
        # spawn), and a child that claimed slot 1 while the GUI was closed
        # rewrote agent_state.json with them — the next GUI launch opened on
        # whatever ran last. (Its geometry was already protected by
        # _geometry_dirty; these fields were not.)
        if getattr(self, "_headless", False):
            return
        # Read existing state to preserve geometry entries for other monitor configs
        existing = {}
        if os.path.exists(self._state_file):
            try:
                with open(self._state_file, encoding="utf-8") as f:
                    existing = json.load(f)
            except (json.JSONDecodeError, OSError):
                pass
        # A run upgraded to a stronger model from an Agent Request reply on
        # (model_upgrade_mixin) keeps its OWN model fields in
        # _upgrade_original until the loop ends; the state file describes
        # THOSE — the instruction's model — never the upgrade, or a relaunch
        # (this method runs every five seconds) would come back on it.
        kept = getattr(self, "_upgrade_original", None) or {}
        model_fields = {
            "model": kept.get("model", self.model),
            "thinking_enabled": kept.get("thinking_enabled", self.thinking_enabled),
            "thinking_effort": kept.get("thinking_effort", self.thinking_effort),
            "thinking_budget": kept.get("thinking_budget", self.thinking_budget),
            "thinking_mode": kept.get("thinking_mode", self.thinking_mode),
        }
        state = {
            "provider": self.provider,
            "last_instruction_name": self.agent_instruction_name,
            "last_model": model_fields["model"],
            "temperature": self.temperature,
            "thinking_enabled": model_fields["thinking_enabled"],
            "thinking_effort": model_fields["thinking_effort"],
            "thinking_budget": model_fields["thinking_budget"],
            "thinking_mode": model_fields["thinking_mode"],
            "text_verbosity": self.text_verbosity,
            "fast_mode": getattr(self, "fast_mode", False),
            "applied_instruction": {
                "text": self.agent_instruction,
                "notes": getattr(self, "agent_instruction_notes", "") or "",
                "images": [
                    {"data": d, "media_type": mt, "filename": fn}
                    for d, mt, fn in getattr(self, "pending_images", [])
                ],
                "desktop": self.desktop_enabled.get(),
                "browser": self.browser_enabled.get(),
                "excel": self.excel_enabled.get(),
                "physical": self.physical_enabled.get(),
                "meta": self.meta_enabled.get(),
                "mcp": self.mcp_enabled.get(),
                "google": self.google_enabled.get(),
                "proton": self.proton_enabled.get(),
                "outlook": self.outlook_enabled.get(),
                "conversational": self.conversational_enabled.get(),
                "dictation_auto_send": self.dictation_auto_send.get(),
                "announce_request": self.announce_request.get(),
                # Hands-free and Memory (2026-11-29): hands_free, memory,
                # memory_name — the applied instruction's, so a relaunch
                # listens and remembers as the last Apply / Save left it.
                **instruction_settings.of_host(self),
                "provider": self.provider,
                "model": model_fields["model"],
                "temperature": self.temperature,
                "thinking_enabled": model_fields["thinking_enabled"],
                "thinking_effort": model_fields["thinking_effort"],
                "thinking_budget": model_fields["thinking_budget"],
                "thinking_mode": model_fields["thinking_mode"],
                "text_verbosity": self.text_verbosity,
                "fast_mode": getattr(self, "fast_mode", False),
                # The Upgrade box's model (model_upgrade_mixin) — the applied
                # instruction's setting, not touched by a switch.
                "upgrade_target": getattr(self, "upgrade_target", None),
                # The live per-skill modes ride along like every other field of
                # the applied environment, so a relaunch comes back on the same
                # skill layout the last Apply / Save / -l run left (2026-09-07).
                # They were deliberately omitted from 2026-06-04 to 2026-09-06,
                # which made every relaunch fall back to the skills tree's
                # GLOBAL modes -- the one part of the applied instruction that
                # did not survive a restart. Restoring them is safe because
                # _restore_skill_modes is session-only: it never writes to the
                # skills tree, which stays the sticky source of the global modes.
                "skill_modes": {sn: sk["mode"] for sn, sk in self.skills.items()},
                "disabled_confirm_patterns": sorted(getattr(self, "_disabled_confirm_patterns", [])),
                "blocked_tools": sorted(getattr(self, "_blocked_tools", [])),
            },
        }
        # Window geometries, keyed by monitor layout (other layouts' entries
        # are preserved; see _geometries_for_save for when this one is written)
        state["geometries"] = self._geometries_for_save(
            existing.get("geometries"), self._get_monitor_config_key())
        # Display checkboxes
        state["show_activity"] = self.show_activity.get()
        state["show_thinking"] = self.show_thinking.get()
        state["save_thinking"] = self.save_thinking.get()
        state["debug_enabled"] = self.debug_enabled.get()
        state["tool_calls_enabled"] = self.tool_calls_enabled.get()
        state["diag_enabled"] = self.diag_enabled.get()
        # The window background (other_setup_mixin, 2026-10-04): only a
        # chosen colour is written — no key means the platform default.
        if getattr(self, "theme_bg", None):
            state["background_color"] = self.theme_bg
        if getattr(self, "theme_field", None):
            state["field_color"] = self.theme_field
        if getattr(self, "theme_button", None):
            state["button_color"] = self.theme_button
        # The Instruction Editor's Instructions list (2026-09-11): which
        # sections are collapsed, and the list pane's width (its sash position)
        state["collapsed_sections"] = sorted(getattr(self, "_collapsed_sections", None) or ())
        if getattr(self, "_instr_list_width", None):
            state["instruction_list_width"] = self._instr_list_width
        # The Skills Manager's list pane width (2026-10-23), read off the
        # open dialog — at its close and at every periodic save while it is
        # open — else the last value kept
        live = self._skills_list_width_live() if hasattr(self, "_skills_list_width_live") else None
        if live:
            self._skills_list_width = live
        if getattr(self, "_skills_list_width", None):
            state["skills_list_width"] = self._skills_list_width
        # … and the SKILLS list's collapsed sections (2026-10-31), the
        # Instructions list's collapsed_sections twin
        state["skills_collapsed_sections"] = sorted(
            getattr(self, "_skills_collapsed_sections", None) or ())
        # Atomic — a temp file beside it, then os.replace — like the shared
        # stores: the file is rewritten every PERIODIC_SAVE_MS (10 s) and embeds the applied
        # instruction's images, and a process killed mid-write (taskkill /F is
        # routine here) left it truncated: the next launch restored nothing,
        # and its first save wrote every monitor layout's geometry away.
        directory = os.path.dirname(os.path.abspath(self._state_file))
        fd, tmp = tempfile.mkstemp(dir=directory, suffix=".tmp",
                                   prefix=os.path.basename(self._state_file) + ".")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(state, f, indent=2)
            os.replace(tmp, self._state_file)
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise

    def _load_last_state(self):
        if not os.path.exists(self._state_file):
            return
        try:
            with open(self._state_file, encoding="utf-8") as f:
                state = json.load(f)
        except (json.JSONDecodeError, OSError):
            return
        # Restore instruction (with its images).
        # Prefer the snapshot of the last APPLIED state (survives Apply, not just Save).
        # Fall back to the disk entry for backward compat with older agent_state.json files.
        instr_name = state.get("last_instruction_name", "")
        applied = state.get("applied_instruction")
        model_restored = False
        if applied and applied.get("text"):
            if "skill_modes" not in applied and instr_name:
                # A snapshot written before 2026-09-07 carries no skill modes
                # (see _save_last_state). Take them once from the named
                # instruction on disk -- the same source an explicit Apply
                # reads -- so the first launch after the upgrade already lands
                # on the instruction's skill layout rather than the tree's
                # global one; the next periodic save writes them into the
                # snapshot and this branch never runs again.
                disk_entry = self._load_saved_instructions().get(instr_name) or {}
                if disk_entry.get("skill_modes"):
                    applied = dict(applied, skill_modes=disk_entry["skill_modes"])
            model_restored = self._apply_instruction_entry(instr_name, applied)
        elif instr_name:
            instructions = self._load_saved_instructions()
            if instr_name in instructions:
                model_restored = self._apply_instruction_entry(instr_name, instructions[instr_name])
        if not model_restored:
            # Fall back to state file's model params (for old instructions or no instruction)
            self._restore_model_params(state, state_file=True)
        # Restore window geometries for the current monitor layout
        self._apply_geometry_entry(
            self._select_geometry_entry(state, self._get_monitor_config_key()))
        # Restore display checkboxes
        if "show_activity" in state:
            self.show_activity.set(state["show_activity"])
        if "show_thinking" in state:
            self.show_thinking.set(state["show_thinking"])
        if "save_thinking" in state:
            self.save_thinking.set(state["save_thinking"])
        if "debug_enabled" in state:
            self.debug_enabled.set(state["debug_enabled"])
        if "tool_calls_enabled" in state:
            self.tool_calls_enabled.set(state["tool_calls_enabled"])
        if "diag_enabled" in state:
            self.diag_enabled.set(state["diag_enabled"])
        # Instructions list layout state (see _save_last_state)
        self._collapsed_sections = {
            s for s in (state.get("collapsed_sections") or []) if isinstance(s, str)}
        width = state.get("instruction_list_width")
        self._instr_list_width = width if isinstance(width, int) and width > 0 else None
        width = state.get("skills_list_width")
        self._skills_list_width = width if isinstance(width, int) and width > 0 else None
        self._skills_collapsed_sections = {
            s for s in (state.get("skills_collapsed_sections") or []) if isinstance(s, str)}
        # The window, field and button colours (other_setup_mixin,
        # 2026-10-04): the saved colours, or the platform defaults when the
        # file has none. Guarded for the bare test hosts that predate the mixin.
        if hasattr(self, "_theme_apply"):
            self._theme_apply(state.get("background_color"))
            self._theme_apply_field(state.get("field_color"))
            self._theme_apply_button(state.get("button_color"))

    def _periodic_save(self):
        try:
            self._save_last_state()
        except Exception:
            pass
        if self.messages:
            try:
                msg_count = len(self.messages)
                if msg_count != getattr(self, '_last_autosaved_msg_count', 0):
                    self._auto_save_on_close()
                    self._last_autosaved_msg_count = msg_count
            except Exception:
                pass
        self.root.after(PERIODIC_SAVE_MS, self._periodic_save)

    def _apply_instruction_entry(self, name, entry):
        """Load an instruction entry into live state. Returns True if model params were restored."""
        self.agent_instruction = entry["text"]
        self.agent_instruction_name = name
        self.agent_instruction_notes = entry.get("notes", "") or ""
        self.pending_images = [
            (img["data"], img["media_type"], img["filename"])
            for img in entry.get("images", [])
        ]
        self.desktop_enabled.set(entry.get("desktop", False))
        self.browser_enabled.set(entry.get("browser", False))
        self.excel_enabled.set(entry.get("excel", False))
        self.physical_enabled.set(entry.get("physical", False))
        self.meta_enabled.set(entry.get("meta", False))
        self.mcp_enabled.set(entry.get("mcp", False))
        self.google_enabled.set(entry.get("google", False))
        self.proton_enabled.set(entry.get("proton", False))
        self.outlook_enabled.set(entry.get("outlook", False))
        self.conversational_enabled.set(entry.get("conversational", False))
        self.dictation_auto_send.set(entry.get("dictation_auto_send", False))
        self.announce_request.set(entry.get("announce_request", True))
        instruction_settings.apply(self, entry)     # hands_free, memory, memory_name
        self.upgrade_target = entry.get("upgrade_target")
        model_restored = "model" in entry
        if model_restored:
            self._restore_model_params(entry)
        self._restore_skill_modes(entry)
        self._disabled_confirm_patterns = set(entry.get("disabled_confirm_patterns", []))
        self._blocked_tools = set(entry.get("blocked_tools", []))
        self._update_title()
        return model_restored

    @staticmethod
    def _merge_extra_text(instruction_text, extra_text):
        """Append a per-run task addendum (--extra-file / run_instruction's
        extra_text) to the instruction text under a labeled separator. The saved
        instruction on disk is untouched — this parameterizes one run only."""
        if not extra_text:
            return instruction_text
        return (f"{instruction_text}\n\n"
                "--- ADDITIONAL TASK CONTEXT (for this run only, from the "
                "launching process) ---\n"
                f"{extra_text}")

    @staticmethod
    def _merge_prepend_text(instruction_text, prepend_text):
        """Put a per-run text IN FRONT of the instruction (--prepend-file,
        2026-10-28): the Telegram trigger's prompt for an instruction without
        a ***** block, which Heartbeat cannot rewrite in place — so the words
        come first, as the core of a marker instruction does, and the saved
        instruction on disk is untouched. Plain, no label: the marker form
        carries none either. Empty text is the identity."""
        if not prepend_text:
            return instruction_text
        return f"{prepend_text}\n\n{instruction_text}"

    def _unattended_launch(self):
        """A --headless run, or a --result-file one (a run_instruction child,
        even with a window): nobody is there to answer a dialog."""
        return bool(getattr(self, "_headless", False) or getattr(self, "_result_file", None))

    def _auto_launch_failed(self, title, message):
        """A -l launch that cannot start. A GUI session gets the dialog; an
        unattended one has nobody to answer it — a modal messagebox blocked its
        Tk thread for good, and the invisible process lived on holding its
        instance lock while a waiting parent sat out its whole timeout — so it
        writes its result file as an error and closes."""
        if not self._unattended_launch():
            messagebox.showerror(title, message)
            return
        self.queue.put({"type": "error", "content": f"{title}: {message}\n"})
        self._write_result_file("error", [], error=f"{title}: {message}")
        self.root.after(0, self._on_close)

    def _auto_launch(self):
        """Auto-load an instruction by name and start the agent (from -l arg)."""
        name = self._launch_instruction
        instructions = self._load_saved_instructions()
        if name not in instructions:
            self._auto_launch_failed(
                "Instruction Not Found",
                f"No saved instruction named '{name}'.\n\n"
                f"Available: {', '.join(sorted(instructions)) or '(none)'}",
            )
            return
        self._apply_instruction_entry(name, instructions[name])
        # The per-run texts: --prepend-file in front, --extra-file behind.
        self.agent_instruction = self._merge_prepend_text(
            self.agent_instruction, getattr(self, "_prepend_text", ""))
        self.agent_instruction = self._merge_extra_text(
            self.agent_instruction, getattr(self, "_extra_text", ""))
        if not self.agent_instruction.strip() and self._unattended_launch():
            # (A GUI session gets _start_agent's own "No instruction" warning.)
            self._auto_launch_failed("No instruction",
                                     f"The saved instruction '{name}' has no text.")
            return
        # "Save Chat as" is left empty, so _start_agent gives the run its
        # "<Name>_<timestamp>" chat name (chat_mixin._name_run_chat, which
        # names EVERY run since 2026-10-07 — this path named its own before;
        # same form, one place).
        self.chat_name_entry.delete(0, tk.END)
        self.root.after(200, self._start_agent)
