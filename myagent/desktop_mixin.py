import os
import io
import csv
import base64
import shlex
import time
import subprocess
import tkinter as tk

from myagent.constants import IS_WINDOWS, _HAS_DESKTOP, _SUBPROCESS_NOWND
from myagent.pane_notes import PaneNotesMixin

if _HAS_DESKTOP:
    import pyautogui
    from PIL import Image, ImageGrab

if IS_WINDOWS:
    try:
        import pygetwindow as gw
    except Exception:
        pass


class DesktopMixin(PaneNotesMixin):

    def do_csv_search(self, file_path, search_value, column=None, match_mode="contains", max_results=50, delimiter=None):
        try:
            if not os.path.isfile(file_path):
                return f"Error: File not found: {file_path}"
            with open(file_path, encoding="utf-8-sig", newline="") as f:
                if delimiter is None:
                    sample = f.read(8192)
                    f.seek(0)
                    try:
                        dialect = csv.Sniffer().sniff(sample, delimiters=',\t|;')
                        delimiter = dialect.delimiter
                    except csv.Error:
                        delimiter = ','
                elif delimiter == '\\t':
                    delimiter = '\t'
                reader = csv.DictReader(f, delimiter=delimiter)
                headers = reader.fieldnames
                if not headers:
                    return "Error: CSV file has no headers."
                if column and column not in headers:
                    return f"Error: Column '{column}' not found. Available columns: {', '.join(headers)}"
                search_lower = search_value.lower()
                matches = []
                for row_num, row in enumerate(reader, start=2):
                    if column:
                        cells_to_check = [row.get(column, "")]
                    else:
                        # A row with MORE fields than the header (a trailing
                        # comma — common in bank exports) gets its extras as a
                        # LIST under key None: search them too, and never
                        # .lower() a list (it failed the whole search).
                        cells_to_check = []
                        for cell in row.values():
                            cells_to_check.extend(cell if isinstance(cell, list) else [cell])
                    for cell in cells_to_check:
                        cell_lower = (cell or "").lower()
                        matched = (
                            (match_mode == "exact" and cell_lower == search_lower)
                            or (match_mode == "starts_with" and cell_lower.startswith(search_lower))
                            or (match_mode == "contains" and search_lower in cell_lower)
                        )
                        if matched:
                            matches.append((row_num, row))
                            break
                    if len(matches) >= max_results:
                        break
            if not matches:
                scope = f"in column '{column}'" if column else "in any column"
                return f"No matches found for '{search_value}' {scope}.\nColumns: {', '.join(headers)}"
            lines = [f"Found {len(matches)} match(es). Columns: {', '.join(headers)}\n"]
            for row_num, row in matches:
                lines.append(f"--- Row {row_num} ---")
                lines.extend(f"  {h}: {row.get(h, '')}" for h in headers)
            if len(matches) >= max_results:
                lines.append(f"\n[Results limited to {max_results}. Use max_results to increase.]")
            output = "\n".join(lines)
            if len(output) > 20000:
                output = output[:20000] + "\n\n[Output truncated...]"
            return output
        except UnicodeDecodeError:
            return "Error: File encoding not supported. Expected UTF-8 CSV."
        except Exception as e:
            return f"Error reading CSV: {e}"

    # ── Desktop Automation Tools ────────────────────────────────────────

    KNOWN_APPS = {
        "chrome": "start chrome",
        "firefox": "start firefox",
        "edge": "start msedge",
        "notepad": "notepad",
        "notepad++": "start notepad++",
        "calculator": "calc",
        "calc": "calc",
        "excel": "start excel",
        "word": "start winword",
        "powerpoint": "start powerpnt",
        "explorer": "explorer",
        "cmd": "start cmd",
        "powershell": "start powershell",
        "vscode": "code",
        "code": "code",
        "spotify": "start spotify:",
        "discord": "start discord:",
        "slack": "start slack:",
        "teams": "start msteams:",
    } if IS_WINDOWS else {
        "chrome": "open -a 'Google Chrome'",
        "firefox": "open -a Firefox",
        "edge": "open -a 'Microsoft Edge'",
        "safari": "open -a Safari",
        "calculator": "open -a Calculator",
        "calc": "open -a Calculator",
        "terminal": "open -a Terminal",
        "finder": "open .",
        "explorer": "open .",
        "vscode": "code",
        "code": "code",
        "spotify": "open -a Spotify",
        "discord": "open -a Discord",
        "slack": "open -a Slack",
        "teams": "open -a 'Microsoft Teams'",
    }

    def _macos_display_screenshot(self, display_index=0):
        """Capture a single display on macOS using Quartz CoreGraphics.
        Returns (PIL Image, display_origin_x, display_origin_y) or (None, 0, 0)."""
        try:
            import Quartz
            rects = self._get_macos_display_rects()
            if not rects or display_index >= len(rects):
                return None, 0, 0
            # Use API order: display 0 = primary (origin 0,0)
            left, top, right, bottom = rects[display_index]
            w, h = right - left, bottom - top
            # Capture just this display's region
            cg_rect = Quartz.CGRectMake(left, top, w, h)
            cg_img = Quartz.CGWindowListCreateImage(
                cg_rect,
                Quartz.kCGWindowListOptionOnScreenOnly,
                Quartz.kCGNullWindowID,
                Quartz.kCGWindowImageDefault,
            )
            if not cg_img:
                return None, 0, 0
            iw = Quartz.CGImageGetWidth(cg_img)
            ih = Quartz.CGImageGetHeight(cg_img)
            cf_data = Quartz.CGDataProviderCopyData(Quartz.CGImageGetDataProvider(cg_img))
            img = Image.frombytes("RGBA", (iw, ih), cf_data, "raw", "BGRA")
            return img.convert("RGB"), left, top
        except Exception:
            return None, 0, 0

    def _resolve_coord_state(self, display=None):
        """Return (scale, (ox, oy), (iw, ih)) for the given display index, or current state.
        When display is given but not found in _display_states, returns the current state
        (so the caller can detect a missing screenshot via the (0, 0) dims check)."""
        if display is not None and display in self._display_states:
            return self._display_states[display]
        return (self._screenshot_scale, self._screenshot_offset, self._screenshot_dims)

    def _draw_coord_grid(self, img):
        """Overlay a faint coordinate grid every 100px with labels at intersections.
        Drawn on a copy of the image so the original is unchanged."""
        try:
            from PIL import ImageDraw, ImageFont
        except Exception:
            return img
        img = img.convert("RGB").copy()
        draw = ImageDraw.Draw(img)
        w, h = img.size
        grid_color = (255, 0, 255)   # magenta — uncommon in UIs, easy for vision models to see
        label_bg = (255, 255, 255)
        label_fg = (255, 0, 255)
        try:
            font = ImageFont.truetype("arial.ttf", 10)
        except Exception:
            try:
                font = ImageFont.truetype("DejaVuSans.ttf", 10)
            except Exception:
                font = ImageFont.load_default()
        spacing = 100
        for x in range(spacing, w, spacing):
            draw.line([(x, 0), (x, h)], fill=grid_color, width=1)
        for y in range(spacing, h, spacing):
            draw.line([(0, y), (w, y)], fill=grid_color, width=1)
        # Labels at intersections (skip 0,0 to avoid clutter at top-left)
        for x in range(0, w, spacing):
            for y in range(0, h, spacing):
                if x == 0 and y == 0:
                    continue
                label = f"{x},{y}"
                tx, ty = x + 3, y + 3
                try:
                    bbox = draw.textbbox((tx, ty), label, font=font)
                    draw.rectangle(bbox, fill=label_bg)
                except Exception:
                    pass
                draw.text((tx, ty), label, fill=label_fg, font=font)
        return img

    def _capture_single_display(self, display_idx, region=None, grid=False):
        """Capture a single display (or region), resize to API limit, update scale/offset.
        Returns list of content blocks [text, image] or error string."""
        # Diagnostic: log the full capture parameters up front (only when Diag checkbox is on)
        if self.diag_enabled.get():
            try:
                _diag_rects = self._get_display_rects()
                _diag_all_rects_str = ", ".join(
                    f"#{i}=({left},{top},{right-left}x{bottom-top})"
                    for i, (left, top, right, bottom) in enumerate(_diag_rects)
                ) if _diag_rects else "(none)"
                self._tool_info(
                    f"[DIAG capture] display_idx={display_idx} region={region} "
                    f"all_display_rects={_diag_all_rects_str}\n"
                )
            except Exception as _diag_e:
                self._tool_info(f"[DIAG capture] error: {_diag_e}\n")
        # Snapshot the active scale/offset BEFORE any state mutation so region→screen
        # conversion always uses the coordinate space the model was just looking at,
        # even when chaining region screenshots (region-inside-region).
        entry_scale = self._screenshot_scale
        entry_offset = self._screenshot_offset
        if region:
            ox, oy = entry_offset
            rx, ry, rw, rh = round(float(region[0])), round(float(region[1])), round(float(region[2])), round(float(region[3]))
            screen_x = round(rx * entry_scale) + ox
            screen_y = round(ry * entry_scale) + oy
            screen_w = max(round(rw * entry_scale), 1)
            screen_h = max(round(rh * entry_scale), 1)
            if IS_WINDOWS:
                # ImageGrab supports all_screens for multi-monitor; bbox is (l, t, r, b)
                img = ImageGrab.grab(bbox=(screen_x, screen_y,
                                          screen_x + screen_w, screen_y + screen_h),
                                    all_screens=True)
            else:
                img = pyautogui.screenshot(region=(screen_x, screen_y, screen_w, screen_h))
            # Update offset to region origin so subsequent clicks use region-relative coords
            self._screenshot_offset = (screen_x, screen_y)
            # DPI alignment: on macOS Retina, pyautogui returns physical resolution
            phys_w_r, _ = img.size
            if not IS_WINDOWS and phys_w_r != screen_w and screen_w:
                img = img.resize((screen_w, screen_h))
        elif not IS_WINDOWS:
            img, disp_x, disp_y = self._macos_display_screenshot(display_idx)
            if img is not None:
                self._screenshot_offset = (disp_x, disp_y)
            else:
                img = pyautogui.screenshot()
                self._screenshot_offset = (0, 0)
        else:
            # Windows: per-display capture via ImageGrab with all_screens
            rects = self._get_windows_display_rects()
            if rects and display_idx < len(rects):
                left, top, right, bottom = rects[display_idx]
                img = ImageGrab.grab(bbox=(left, top, right, bottom), all_screens=True)
                self._screenshot_offset = (left, top)
            else:
                img = pyautogui.screenshot()
                self._screenshot_offset = (0, 0)
        phys_w, phys_h = img.size
        # Align to logical coordinate space (handles DPI scaling)
        if not region:
            rects = self._get_display_rects()
            if rects:
                idx = min(display_idx, len(rects) - 1)
                left, top, right, bottom = rects[idx]
                log_w, log_h = right - left, bottom - top
            else:
                log_w, log_h = pyautogui.size()
            if phys_w != log_w and log_w:
                img = img.resize((log_w, log_h))
        logical_w, logical_h = img.size
        # Resize to API image limit (provider-specific)
        max_long_edge, max_megapixels = self._api_image_caps()
        longest = max(logical_w, logical_h)
        if longest > max_long_edge:
            r = max_long_edge / longest
            max_w = round(logical_w * r)
        else:
            max_w = logical_w
        max_h = round(logical_h * (max_w / logical_w)) if logical_w else logical_h
        if max_w * max_h > max_megapixels:
            r = (max_megapixels / (max_w * max_h)) ** 0.5
            max_w = round(max_w * r)
        if logical_w > max_w:
            ratio = logical_w / max_w
            new_h = round(logical_h / ratio)
            img = img.resize((max_w, new_h))
            self._screenshot_scale = ratio
            img_w, img_h = max_w, new_h
        else:
            self._screenshot_scale = 1.0
            img_w, img_h = logical_w, logical_h
        self._screenshot_dims = (img_w, img_h)
        # Diagnostic: log the full pipeline result so we can see exactly what
        # dims/scale/offset the coordinate math will use (Diag checkbox only).
        if self.diag_enabled.get():
            try:
                self._tool_info(
                    f"[DIAG capture] phys={phys_w}x{phys_h} logical={logical_w}x{logical_h} "
                    f"sent_to_model={img_w}x{img_h} scale={self._screenshot_scale:.4f} "
                    f"offset={self._screenshot_offset}\n"
                )
            except Exception:
                pass
        # Cache raw pre-grid image bytes for find_element re-use (Gemini pointing tool)
        raw_buf = io.BytesIO()
        img.save(raw_buf, format="PNG")
        raw_bytes = raw_buf.getvalue()
        self._last_screenshot_bytes = raw_bytes
        # Optional grid overlay — drawn AFTER resize so labels match the image the model sees
        if grid:
            img = self._draw_coord_grid(img)
        # Track per-display coordinate state AND raw image bytes so the model can
        # disambiguate clicks AND find_element calls in multi-display setups.
        # Full-display captures populate BOTH "most recent" (_display_states /
        # _display_images) AND "full display" (_display_full_states / _display_full_images).
        # Region captures populate only "most recent" — the full state is preserved
        # so subsequent region screenshots compute their coordinates against the
        # actual full display image, not against a stacked previous region.
        if not region:
            self._display_states[display_idx] = (
                self._screenshot_scale, self._screenshot_offset, self._screenshot_dims,
            )
            self._display_images[display_idx] = raw_bytes
            self._display_full_states[display_idx] = (
                self._screenshot_scale, self._screenshot_offset, self._screenshot_dims,
            )
            self._display_full_images[display_idx] = raw_bytes
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        b64_data = base64.standard_b64encode(buf.getvalue()).decode("utf-8")
        return img_w, img_h, b64_data

    def do_screenshot(self, region=None, display=None, grid=False):
        try:
            grid_note = " (grid overlay enabled)" if grid else ""
            if region:
                # Region screenshot. The model's region coordinates are always
                # interpreted relative to the FULL display image space — not
                # relative to whatever was captured most recently. So we restore
                # the FULL display state from _display_full_states[N] before
                # computing the region origin. This is the key difference from
                # mouse_click, which uses the "most recent capture" state in
                # _display_states[N] (which may be a region).
                target_display = display if display is not None else 0
                if display is not None and display in self._display_full_states:
                    ds_scale, ds_offset, ds_dims = self._display_full_states[display]
                    self._screenshot_scale = ds_scale
                    self._screenshot_offset = ds_offset
                    self._screenshot_dims = ds_dims
                img_w, img_h, b64_data = self._capture_single_display(target_display, region=region, grid=grid)
                # Update the "most recent capture" state for this display so
                # subsequent mouse_click(display=N) interprets its coordinates in
                # the region image we just sent. _display_full_states[N] is left
                # alone — chained region captures keep using the full display
                # space for region coordinates.
                if display is not None:
                    self._display_states[display] = (
                        self._screenshot_scale,
                        self._screenshot_offset,
                        self._screenshot_dims,
                    )
                    if self._last_screenshot_bytes is not None:
                        self._display_images[display] = self._last_screenshot_bytes
                disp_hint = f", display={display}" if display is not None else ""
                return [
                    {"type": "text", "text": (
                        f"Region screenshot. The image you see is exactly {img_w}x{img_h} pixels.{grid_note} "
                        f"Use pixel coordinates AS YOU READ THEM from this image for mouse_click{disp_hint}. "
                        "Do NOT scale or convert coordinates to a different resolution — the system handles "
                        "scaling internally. Note: if you want another region screenshot, the x/y coordinates "
                        "for that next call should be relative to the FULL display image (not this region)."
                    )},
                    {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64_data}},
                ]
            # Determine how many displays to capture
            rects = self._get_display_rects()
            num_displays = len(rects) if rects else 1
            if display is not None:
                # Specific display requested
                img_w, img_h, b64_data = self._capture_single_display(display, grid=grid)
                return [
                    {"type": "text", "text": (
                        f"Display {display} screenshot. The image you see is exactly {img_w}x{img_h} pixels.{grid_note} "
                        f"Use pixel coordinates AS YOU READ THEM from this image for mouse_click(display={display}). "
                        "Do NOT scale or convert coordinates to a different resolution — the system handles "
                        "scaling internally."
                    )},
                    {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64_data}},
                ]
            # No display specified — capture ALL displays
            result = []
            for i in range(num_displays):
                img_w, img_h, b64_data = self._capture_single_display(i, grid=grid)
                result.append({"type": "text", "text": f"Display {i} ({img_w}x{img_h} pixels){grid_note}:"})
                result.append({"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64_data}})
            result.append({"type": "text", "text": (
                "Use pixel coordinates AS YOU READ THEM from each image for mouse_click — do NOT scale or convert. "
                "When clicking, pass display=N to specify which display the coordinates are from. "
                "For precision on small targets, take a region screenshot of that display first."
            )})
            # Note: we no longer re-capture display 0 here. _display_states is
            # populated for every captured display in the loop above, so the
            # model can disambiguate via the `display` parameter on mouse_click.
            return result
        except Exception as e:
            return f"Screenshot error: {e}"

    def do_mouse_click(self, x, y, button="left", clicks=1, display=None):
        try:
            scale, (ox, oy), (iw, ih) = self._resolve_coord_state(display)
            # Diagnostic: log the full click math before any bounds/rounding (Diag checkbox only)
            if self.diag_enabled.get():
                try:
                    self._tool_info(
                        f"[DIAG click] input=(x={x}, y={y}) display={display} "
                        f"state: dims={iw}x{ih} scale={scale:.4f} offset=({ox},{oy})\n"
                    )
                except Exception:
                    pass
            if not (iw and ih):
                return ("Take a screenshot first — no screenshot has been captured "
                        "yet, so click coordinates cannot be mapped to the screen.")
            x, y = round(float(x)), round(float(y))
            # Tiered out-of-bounds handling: silent for tiny rounding (≤2px),
            # warn-and-clamp for moderate overflow, refuse for gross overflow.
            warning = ""
            dx = max(0, -x, x - (iw - 1))
            dy = max(0, -y, y - (ih - 1))
            if dx or dy:
                tol_pct = 0.02
                tol_x = max(2, int(iw * tol_pct))
                tol_y = max(2, int(ih * tol_pct))
                if dx > tol_x or dy > tol_y:
                    return (
                        f"Click coords ({x},{y}) are outside screenshot bounds {iw}x{ih} "
                        f"by ({dx},{dy})px. Re-take a screenshot, or take a region "
                        "screenshot zoomed into the target and use coordinates from that image."
                    )
                if dx > 2 or dy > 2:
                    warning = f" ⚠ coords ({x},{y}) outside screenshot {iw}x{ih} — clamped"
                x = max(0, min(x, iw - 1))
                y = max(0, min(y, ih - 1))
            screen_x = round(x * scale) + ox
            screen_y = round(y * scale) + oy
            # Diagnostic: log the computed screen coords just before pyautogui fires (Diag checkbox only)
            if self.diag_enabled.get():
                try:
                    self._tool_info(
                        f"[DIAG click] computed: image_clamped=({x},{y}) "
                        f"→ screen=({screen_x},{screen_y}) via {x}*{scale:.4f}+{ox}, "
                        f"{y}*{scale:.4f}+{oy}\n"
                    )
                except Exception:
                    pass
            pyautogui.click(screen_x, screen_y, button=button, clicks=clicks)
            time.sleep(0.05)  # let the click register before the next screenshot
            disp_note = f", display {display}" if display is not None else ""
            return (
                f"Clicked ({button}, {clicks}x) at screen ({screen_x}, {screen_y}) "
                f"[image ({x},{y}) of {iw}x{ih}, scale {scale:.2f}x, offset ({ox},{oy}){disp_note}]{warning}"
            )
        except Exception as e:
            return f"Click error: {e}"

    def do_type_text(self, text, interval=0.02):
        try:
            if all(ord(c) < 128 for c in text):
                pyautogui.write(text, interval=interval)
            else:
                try:
                    import pyperclip
                except ImportError:
                    return "Error: pyperclip is not installed (needed for non-ASCII text). Install with: pip install pyperclip"
                pyperclip.copy(text)
                paste_mod = "ctrl" if IS_WINDOWS else "command"
                pyautogui.hotkey(paste_mod, "v")
            return f"Typed {len(text)} characters"
        except Exception as e:
            return f"Type error: {e}"

    def do_press_key(self, keys):
        try:
            parts = [k.strip().lower() for k in keys.split("+")]
            # Normalize common aliases (platform-adaptive)
            if IS_WINDOWS:
                aliases = {"windows": "win", "control": "ctrl", "return": "enter", "esc": "escape"}
            else:
                aliases = {"windows": "command", "win": "command", "cmd": "command",
                           "control": "ctrl", "return": "enter", "esc": "escape", "option": "alt"}
            parts = [aliases.get(p, p) for p in parts]
            if len(parts) == 1:
                pyautogui.press(parts[0])
            else:
                pyautogui.hotkey(*parts)
            return f"Pressed: {keys}"
        except Exception as e:
            return f"Key press error: {e}"

    def do_mouse_scroll(self, clicks, x=None, y=None, display=None):
        try:
            scale, (ox, oy), (iw, ih) = self._resolve_coord_state(display)
            kwargs = {}
            if x is not None or y is not None:
                if not (iw and ih):
                    return ("Take a screenshot first — no screenshot has been captured "
                            "yet, so scroll coordinates cannot be mapped to the screen.")
                if x is not None:
                    kwargs["x"] = round(round(float(x)) * scale) + ox
                if y is not None:
                    kwargs["y"] = round(round(float(y)) * scale) + oy
            if kwargs:
                # A wheel event lands on whatever is under the CURSOR, and on
                # Windows pyautogui sends it without moving there — the tool
                # said "at (x, y)" while scrolling MyAgent's own pane. Move
                # first (pyautogui's macOS backend already does).
                cur_x, cur_y = pyautogui.position()
                pyautogui.moveTo(kwargs.get("x", cur_x), kwargs.get("y", cur_y))
            pyautogui.scroll(clicks, **kwargs)
            direction = "up" if clicks > 0 else "down"
            pos = f" at ({x}, {y})" if x is not None else ""
            return f"Scrolled {direction} {abs(clicks)} clicks{pos}"
        except Exception as e:
            return f"Scroll error: {e}"

    @staticmethod
    def _open_app_command(cmd, args, curated):
        """What open_application runs for `cmd` + `args`: on Windows a cmd.exe
        line — the argument ALWAYS double-quoted (any " inside dropped), so
        cmd metacharacters in it (& | < >) stay literal and cannot chain a
        second command; an uncurated name with spaces is quoted too — and
        elsewhere an argv list (shlex splits "open -a 'Google Chrome'")."""
        if IS_WINDOWS:
            if not curated and " " in cmd and not cmd.startswith('"'):
                cmd = f'"{cmd}"'
            return f'{cmd} "{str(args).replace(chr(34), "")}"'
        return shlex.split(cmd) + [str(args)]

    def do_open_application(self, name, args=None):
        try:
            key = name.lower().strip()
            cmd = self.KNOWN_APPS.get(key, name)
            if args:
                # Popen([cmd, args]) could never run a curated entry: "start
                # chrome" is a cmd.exe builtin, "code" a .cmd file, and "open -a
                # 'Google Chrome'" a whole command line — "args" always failed.
                subprocess.Popen(self._open_app_command(cmd, args, key in self.KNOWN_APPS),
                                 shell=IS_WINDOWS, **_SUBPROCESS_NOWND)
            else:
                subprocess.Popen(cmd, shell=True, **_SUBPROCESS_NOWND)
            return f"Opened {name}{f' with {args}' if args else ''} (command: {cmd})"
        except Exception as e:
            return f"Error opening {name}: {e}"

    def _find_windows_by_title(self, title):
        """Find windows matching title (case-insensitive substring). Cross-platform."""
        pattern = title.lower()
        if IS_WINDOWS:
            matches = gw.getWindowsWithTitle(title)
            return [{"title": w.title, "left": w.left, "top": w.top,
                      "width": w.width, "height": w.height, "_win": w} for w in matches]
        import Quartz
        wins = Quartz.CGWindowListCopyWindowInfo(
            Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements,
            Quartz.kCGNullWindowID)
        results = []
        for w in wins:
            app = w.get("kCGWindowOwnerName", "")
            name = w.get("kCGWindowName", "")
            full_title = f"{app} — {name}" if name else app
            if pattern in full_title.lower() or pattern in app.lower() or pattern in (name or "").lower():
                b = w.get("kCGWindowBounds", {})
                results.append({"title": full_title,
                                "left": int(b.get("X", 0)), "top": int(b.get("Y", 0)),
                                "width": int(b.get("Width", 0)), "height": int(b.get("Height", 0)),
                                "_app": app, "_pid": w.get("kCGWindowOwnerPID")})
        return results

    def do_find_window(self, title, activate=False):
        try:
            windows = self._find_windows_by_title(title)
            if not windows:
                return f"No windows found matching '{title}'"
            results = [f"  Title: {w['title']}\n  Position: ({w['left']}, {w['top']})\n  Size: {w['width']}x{w['height']}"
                       for w in windows]
            if activate and windows:
                try:
                    win = windows[0]
                    if IS_WINDOWS:
                        obj = win["_win"]
                        if obj.isMinimized:
                            obj.restore()
                        obj.activate()
                    else:
                        subprocess.run(["osascript", "-e",
                                        f'tell application "{win["_app"]}" to activate'],
                                       capture_output=True, timeout=5)
                    results.insert(0, f"Activated: {win['title']}")
                except Exception as e:
                    results.insert(0, f"Found but could not activate: {e}")
            return f"Found {len(windows)} window(s):\n" + "\n---\n".join(results)
        except Exception as e:
            return f"Window search error: {e}"

    def do_clipboard_read(self):
        try:
            text = self.root.clipboard_get()
            return f"Clipboard contents:\n{text}"
        except tk.TclError:
            return "Clipboard is empty or contains non-text data."
        except Exception as e:
            return f"Clipboard read error: {e}"

    def do_clipboard_write(self, text):
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            preview = text[:100] + "..." if len(text) > 100 else text
            return f"Copied to clipboard ({len(text)} chars): {preview}"
        except Exception as e:
            return f"Clipboard write error: {e}"

    def do_wait_for_window(self, title, timeout=10):
        try:
            deadline = time.time() + timeout
            while time.time() < deadline:
                windows = self._find_windows_by_title(title)
                if windows:
                    w = windows[0]
                    return (
                        f"Window found: {w['title']}\n"
                        f"Position: ({w['left']}, {w['top']})\n"
                        f"Size: {w['width']}x{w['height']}"
                    )
                time.sleep(0.5)
            return f"Timed out after {timeout}s waiting for window '{title}'"
        except Exception as e:
            return f"Wait for window error: {e}"

    def do_read_screen_text(self, x, y, width, height, display=None):
        try:
            scale, (ox, oy), (iw, ih) = self._resolve_coord_state(display)
            if not (iw and ih):
                return ("Take a screenshot first — no screenshot has been captured "
                        "yet, so OCR region cannot be mapped to the screen.")
            sx = round(round(float(x)) * scale) + ox
            sy = round(round(float(y)) * scale) + oy
            sw = max(round(round(float(width)) * scale), 1)
            sh = max(round(round(float(height)) * scale), 1)
            if IS_WINDOWS:
                img = ImageGrab.grab(bbox=(sx, sy, sx + sw, sy + sh), all_screens=True)
            else:
                img = pyautogui.screenshot(region=(sx, sy, sw, sh))

            if IS_WINDOWS:
                import winocr
                import asyncio
                result = asyncio.run(winocr.recognize_pil(img, lang="en"))
                text = result.text.strip()
            else:
                import objc
                import Quartz
                # Load the Vision framework for its side effect: registering the
                # VN* ObjC classes so Quartz.VNImageRequestHandler etc. resolve.
                objc.loadBundle("Vision", bundle_path="/System/Library/Frameworks/Vision.framework",
                                module_globals={})
                buf = io.BytesIO()
                img.save(buf, format="PNG")
                ns_data = Quartz.NSData.dataWithBytes_length_(buf.getvalue(), len(buf.getvalue()))
                ci_image = Quartz.CIImage.imageWithData_(ns_data)
                handler = Quartz.VNImageRequestHandler.alloc().initWithCIImage_options_(ci_image, None)
                request = Quartz.VNRecognizeTextRequest.alloc().init()
                request.setRecognitionLevel_(0)  # 0 = accurate
                handler.performRequests_error_([request], None)
                observations = request.results()
                lines = []
                for obs in (observations or []):
                    candidates = obs.topCandidates_(1)
                    if candidates:
                        lines.append(candidates[0].string())
                text = "\n".join(lines).strip()

            if not text:
                return "OCR returned no text for the specified region."
            return f"OCR text from ({x},{y} {width}x{height}):\n{text}"
        except Exception as e:
            return f"OCR error: {e}"

    def do_find_image_on_screen(self, image_path, confidence=0.8):
        try:
            if not os.path.isfile(image_path):
                return f"Image file not found: {image_path}"
            location = pyautogui.locateOnScreen(image_path, confidence=confidence)
            if location is None:
                return f"Image not found on screen (confidence={confidence}): {image_path}"
            cx = location.left + location.width // 2
            cy = location.top + location.height // 2
            scale = self._screenshot_scale
            ox, oy = self._screenshot_offset
            img_cx = round((cx - ox) / scale) if scale else cx
            img_cy = round((cy - oy) / scale) if scale else cy
            return (
                f"Image found at region ({location.left}, {location.top}, "
                f"{location.width}x{location.height})\n"
                f"Center (screen coords): ({cx}, {cy})\n"
                f"Center (image coords for clicking): ({img_cx}, {img_cy})"
            )
        except Exception as e:
            return f"Find image error: {e}"

    def _api_image_caps(self):
        """(max long edge, max pixels) an image sent to the current provider
        is resized to — the ONE table behind screenshots and view_image.
        Past these the API downscales anyway, and the extra bytes only slow
        the request down (and fill the 32 MB request limit sooner).

        Google: Gemini supports much higher resolution than Anthropic via its
        tile system (each image broken into 768x768 tiles, up to many tiles
        per request); 2048 / 4 MP gives small UI elements (close buttons,
        icons, menu items) the pixel density older models need and is safe
        under the tile budget. OpenAI: its vision pipeline silently resizes
        to ~2048 long edge server-side regardless of what is sent — verified
        empirically: sent 2560x1440, the model's code_interpreter loaded the
        cached bytes and PIL reported 2048x1152 — so capping at 2048 keeps
        _screenshot_scale matching what the model sees (otherwise scale=1.0
        lies about image pixels vs screen pixels and a model that inspects
        dimensions via code interpreter pre-scales coordinates); 5 MP is a
        permissive cap (well above 2048x2048 = 4.2 MP) so the long edge is
        the only constraint that ever bites. Everyone else: Anthropic's
        1568 / 1.15 MP."""
        provider = getattr(self, "provider", "")
        if provider == "Google":
            return 2048, 4_000_000
        if provider == "OpenAI":
            return 2048, 5_000_000
        return 1568, 1_150_000

    #: view_image refuses a file above this many bytes before decoding it —
    #: a PIL decode of a huge TIFF is memory, not pixels the model could use.
    VIEW_IMAGE_MAX_BYTES = 100 * 1024 * 1024
    VIEW_IMAGE_JPEG_QUALITY = 85
    #: A PNG encoding above this is re-encoded as JPEG: a photo compresses
    #: 5-10x better that way, and the history keeps every image (see the
    #: 413 rung) — a drawing, a chart or a screenshot stays PNG, crisp.
    VIEW_IMAGE_PNG_LIMIT = 1_200_000

    def do_view_image(self, path):
        """Read an image file into the conversation as an image block (the
        [text, image] pair a screenshot returns, so every provider path
        carries it), resized to the provider's API caps. NOT a click
        surface: it never touches _screenshot_scale / _offset / _dims or the
        per-display states, and its text opens with FILE_IMAGE_MARKER so the
        hoisting translators word their hint accordingly. 2026-10-13: a
        trail-camera review had no way to look at its files but to build a
        full-screen viewer and screenshot it, 32 times, until the request
        limit ended the run."""
        from myagent.helpers import FILE_IMAGE_MARKER
        raw = str(path or "").strip()
        if not raw:
            return "view_image error: no path given."
        path = os.path.expanduser(raw)
        if os.path.isdir(path):
            return f"view_image error: {path} is a directory, not an image file."
        if not os.path.isfile(path):
            return f"view_image error: file not found: {path}"
        try:
            size = os.path.getsize(path)
        except OSError as e:
            return f"view_image error: {e}"
        if size > self.VIEW_IMAGE_MAX_BYTES:
            return (f"view_image error: {path} is {size / 1e6:.0f} MB — too large to "
                    f"view (limit {self.VIEW_IMAGE_MAX_BYTES // (1024 * 1024)} MB).")
        try:
            from PIL import Image, ImageOps
        except ImportError:
            return "view_image error: Pillow is not installed (pip install pillow)."
        try:
            with Image.open(path) as im:
                im.load()
                full_w, full_h = im.size
                fmt = im.format or ""
                # A phone photo's orientation lives in EXIF; apply it, as the
                # Attach Images compression does, or the model sees it sideways.
                im = ImageOps.exif_transpose(im)
                from myagent import image_edit
                if image_edit.is_deep_grey(im):
                    # A 16- or 32-bit grey picture is SCALED to 8 bits. The
                    # conversion below CLIPS it, every value over 255 turning
                    # white: a 16-bit scan was shown as a blank white sheet
                    # (2026-12-12), and so was edit_image's preview of one.
                    # BEFORE the resize: the white of a 32-bit picture whose
                    # values go beyond its kind's is the lightest value it
                    # holds, and a resize rings past that (scaled after, the
                    # picture was shown darker).
                    im = image_edit.grey8(im)
                max_edge, max_pixels = self._api_image_caps()
                ratio = min(1.0, max_edge / max(im.size),
                            (max_pixels / (im.size[0] * im.size[1])) ** 0.5)
                if ratio < 1.0:
                    im = im.resize((max(1, round(im.size[0] * ratio)),
                                    max(1, round(im.size[1] * ratio))), Image.LANCZOS)
                shown_w, shown_h = im.size
                buf = io.BytesIO()
                if im.mode not in ("RGB", "RGBA", "L", "LA", "P"):
                    im = im.convert("RGB")
                im.save(buf, format="PNG", optimize=True)
                media = "image/png"
                if buf.tell() > self.VIEW_IMAGE_PNG_LIMIT:
                    buf = io.BytesIO()
                    im.convert("RGB").save(buf, format="JPEG",
                                           quality=self.VIEW_IMAGE_JPEG_QUALITY)
                    media = "image/jpeg"
        except Exception as e:
            return f"view_image error: could not read {path} as an image ({e})."
        b64_data = base64.standard_b64encode(buf.getvalue()).decode("utf-8")
        shown = ("" if (shown_w, shown_h) == (full_w, full_h)
                 else f", shown at {shown_w}x{shown_h}")
        # No "(WxH pixels)" in parentheses — the shape the translators'
        # screenshot-hint regex picks dimensions out of (the camera's rule).
        text = (f"{FILE_IMAGE_MARKER} — {os.path.basename(path)}, {fmt or 'image'} "
                f"{full_w}x{full_h} pixels{shown}, {size:,} bytes. This is a picture "
                "read from a file, NOT the screen: its pixel coordinates mean nothing "
                "to mouse_click.")
        return [
            {"type": "text", "text": text},
            {"type": "image", "source": {"type": "base64", "media_type": media,
                                         "data": b64_data}},
        ]

    def do_edit_image(self, inp):
        """Edit an image FILE with Pillow (myagent/image_edit.py) and return
        the result as view_image returns a file — so its text still opens with
        FILE_IMAGE_MARKER, and the edit's summary follows. The source is kept
        unless `overwrite`; the screenshot pipeline's state is never touched.
        2026-12-11: the user found Paint 3D has no API, and an edit done on
        the file is exact where one done by clicking an editor is not."""
        from myagent import image_edit
        from myagent.helpers import normalize_save_path
        inp = inp if isinstance(inp, dict) else {}
        save_path = str(inp.get("save_path") or "").strip()
        redirect = ""
        if save_path:
            save_path, redirect = normalize_save_path(save_path, param="save_path")
        try:
            done = image_edit.edit_file(inp.get("path"), inp.get("operations"),
                                        save_path=save_path,
                                        overwrite=bool(inp.get("overwrite", False)))
        except image_edit.EditError as e:
            return f"edit_image error: {e} Nothing was written."
        except Exception as e:
            return f"edit_image error: {e}. Nothing may have been written; check the target."
        w, h = done["size"]
        sw, sh = done["source_size"]
        what = "Replaced" if done["replaced"] else "Saved"
        summary = (f"edit_image: {what} {done['path']} — {done['format']} {w}x{h} pixels "
                   f"from a {sw}x{sh} source, {done['bytes']:,} bytes. Steps: "
                   + "; ".join(done["notes"]) + ".")
        if redirect:
            summary += f" ({redirect})"
        if not done["replaced"]:
            summary += " The source file is unchanged."
        preview = self.do_view_image(done["path"])
        if isinstance(preview, list) and preview and preview[0].get("type") == "text":
            # The marker must stay first: the hoisting translators read it there.
            preview[0] = {"type": "text", "text": preview[0]["text"] + "\n" + summary}
            return preview
        return f"{summary} (No preview: {preview})"

    def do_mouse_drag(self, start_x, start_y, end_x, end_y, duration=0.5, button="left", display=None):
        try:
            scale, (ox, oy), (iw, ih) = self._resolve_coord_state(display)
            if not (iw and ih):
                return ("Take a screenshot first — no screenshot has been captured "
                        "yet, so drag coordinates cannot be mapped to the screen.")
            sx = round(round(float(start_x)) * scale) + ox
            sy = round(round(float(start_y)) * scale) + oy
            ex = round(round(float(end_x)) * scale) + ox
            ey = round(round(float(end_y)) * scale) + oy
            pyautogui.moveTo(sx, sy, duration=0.1)
            pyautogui.mouseDown(button=button)
            pyautogui.moveTo(ex, ey, duration=duration)
            pyautogui.mouseUp(button=button)
            time.sleep(0.05)
            return (
                f"Dragged from ({start_x},{start_y}) to ({end_x},{end_y}) "
                f"with {button} button over {duration}s"
            )
        except Exception as e:
            return f"Mouse drag error: {e}"
