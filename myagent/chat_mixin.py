import os
import re
import json
import io
import time
import base64
import threading
import tkinter as tk
from tkinter import filedialog, messagebox

from myagent.constants import CHATS_DIR, LOCAL_CHATS_DIR, IS_WINDOWS
from myagent.datapaths import migrate_local_chats

try:
    from PIL import Image, ImageOps
except ImportError:
    Image = ImageOps = None

_MEDIA_EXT = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
}


class ChatMixin:

    MAX_IMAGE_BYTES = 4_800_000  # stay under Anthropic's 5MB limit

    IMAGE_MEDIA_TYPES = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".gif": "image/gif",
        ".webp": "image/webp",
    }

    @staticmethod
    def _sanitize_filename(name, ext='.json'):
        safe = re.sub(r'[<>:"/\\|?*]', '_', name)
        safe = safe.strip('. ')
        return (safe or '_') + ext

    @staticmethod
    def _chat_file_path(name):
        return os.path.join(CHATS_DIR, ChatMixin._sanitize_filename(name))

    def _new_auto_chat_name(self):
        """A fresh auto name for a run's chat: ``<Instruction>_<YYYY-MM-DD_HHMMSS>``
        — the applied instruction's name (whitespace-collapsed), ``Agent`` for
        an ad-hoc run — the form a ``-l`` launch has always used."""
        base = " ".join(str(getattr(self, "agent_instruction_name", "") or "").split())
        return f"{base or 'Agent'}_{time.strftime('%Y-%m-%d_%H%M%S')}"

    def _name_run_chat(self):
        """Give the run about to START its chat name (2026-10-07): the "Save
        Chat as" box's text when the user typed one, else a fresh auto name
        put into the box — so EVERY run leaves saved_chats/<name>.json + .txt,
        as a -l / headless launch always did, where a GUI run with the box
        empty (the default) used to leave nothing. The box is auto-named when
        it is empty or still holds the name this app gave the PREVIOUS run
        (`_auto_chat_name`): each START is a new conversation, and reusing
        that name would overwrite the earlier run's transcript; a name the
        user typed or edited is kept. An auto name is claimed on disk as it is
        given (`_claim_chat_name`, 2026-12-03), so two runs of one instruction
        started in the same second get two names — the second ends ``_2``.
        Records the file stem — the name as
        _sanitize_filename writes it, no extension — in `_run_chat_name`,
        which stream_worker snapshots for the cost log's CHAT field (its 14th).
        Returns the name."""
        name = self.chat_name_entry.get().strip()
        if not name or name == getattr(self, "_auto_chat_name", None):
            name = self._auto_chat_name = self._claim_chat_name(self._new_auto_chat_name())
            self.chat_name_entry.delete(0, tk.END)
            self.chat_name_entry.insert(0, name)
        self._run_chat_name = self._sanitize_filename(name, "")
        return name

    # How many numbered names a claim tries before it gives up and uses the
    # plain one: far more runs than one instruction can start in one second.
    _CHAT_CLAIM_TRIES = 200

    def _claim_chat_name(self, name):
        """Make an AUTO chat name this run's alone (2026-12-03). The name's
        stamp counts seconds, so two runs of one instruction started in the
        same second — a parallel run_instruction fan-out does it every time —
        were given one name and wrote the same two files, each save replacing
        the other's: one transcript lost, and two cost-log lines naming one
        chat. The name is now claimed by CREATING its .json (O_EXCL: of two
        processes exactly one succeeds); the loser takes ``<name>_2``, then
        ``_3`` … The file made holds a chat with no messages — to
        datapaths._is_myagent_chat a MyAgent chat, to
        memory.read_chat_transcript a run that has not saved yet — and the
        run's first save replaces it (`_release_chat_claim`). A typed name is
        never claimed: the user chose it, and saving over that file is theirs
        to decide. A folder that cannot be written leaves the name as it is,
        unclaimed (the save will fail in its own time, as it did before).
        Returns the name to use."""
        self._release_chat_claim(None)      # a claim no save ever used
        try:
            os.makedirs(CHATS_DIR, exist_ok=True)
        except OSError:
            return name
        candidate = name
        for number in range(2, self._CHAT_CLAIM_TRIES + 2):
            path = self._chat_file_path(candidate)
            try:
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                candidate = f"{name}_{number}"
                continue
            except OSError:
                return name
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump({
                        "name": candidate,
                        "agent_instruction_name": getattr(self, "agent_instruction_name", "") or "",
                        "messages": [],
                    }, f, indent=2, ensure_ascii=False)
            except OSError:
                pass                        # the file exists: the name is taken
            self._chat_claim = path
            return candidate
        return name

    def _release_chat_claim(self, saved_path):
        """The claim `_claim_chat_name` made is spent: the chat was saved to
        ``saved_path``, or (None) a new run is being named. Saved under the
        claimed name, there is nothing to do — the save replaced the empty
        file. Otherwise the claim was never written to — the box was renamed
        or emptied before the run's first save, or the run was restarted
        before one — and it is still the empty file, which is removed: no
        run leaves a chat with nothing in it behind a rename."""
        claim, self._chat_claim = getattr(self, "_chat_claim", None), None
        if not claim or (saved_path and os.path.normcase(os.path.abspath(saved_path))
                         == os.path.normcase(os.path.abspath(claim))):
            return
        try:
            os.remove(claim)
        except OSError:
            pass

    def _fold_local_chats_in(self):
        """At launch (MyAgent.py __init__): move this machine's earlier MyAgent
        chats from the repo-root saved_chats folder into the shared one
        (2026-10-08 — the chats followed the stores and the cost log into
        <OneDrive>/MyAppShare; datapaths.migrate_local_chats says what moves
        and what stays: SelfBot's chats and the ci_output_* files never do),
        on a daemon thread, so a first pass over a few hundred files never
        delays the launch and a copy into OneDrive's File Provider volume on
        the Mac never holds the Tk thread. Every launch runs it — a folder
        with no MyAgent chat left costs one listing — and the pane gets an
        Activity line when files moved (a bare host without a queue gets
        none). Returns the thread, or None where no shared dir is in use and
        the chats are at the repo root as ever."""
        if (os.path.normcase(os.path.abspath(LOCAL_CHATS_DIR))
                == os.path.normcase(os.path.abspath(CHATS_DIR))):
            return None

        def run():
            try:
                summary = migrate_local_chats(LOCAL_CHATS_DIR, CHATS_DIR)
            except Exception:
                return
            q = getattr(self, "queue", None)
            if q is None or not (summary["moved"] or summary["absorbed"]):
                return
            text = (f"Moved {summary['moved']} earlier chat file(s) from "
                    f"{LOCAL_CHATS_DIR} into {CHATS_DIR}")
            if summary["errors"]:
                text += (f" ({summary['errors']} could not be moved — "
                         "tried again at the next launch)")
            q.put({"type": "tool_info", "content": text})

        thread = threading.Thread(target=run, daemon=True, name="chats-fold-in")
        thread.start()
        return thread

    def _save_chat_file(self, name, data):
        os.makedirs(CHATS_DIR, exist_ok=True)
        data['name'] = name
        fpath = self._chat_file_path(name)
        with open(fpath, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        self._release_chat_claim(fpath)

    @staticmethod
    def _clean_content_block(block):
        if not isinstance(block, dict):
            return block
        btype = block.get("type")
        if btype == "text":
            return {"type": "text", "text": block.get("text", "")}
        if btype == "tool_use":
            cleaned = {"type": "tool_use", "id": block["id"], "name": block["name"], "input": block["input"]}
            if "thought_signature" in block:
                cleaned["thought_signature"] = block["thought_signature"]
            return cleaned
        if btype == "tool_result":
            cleaned = {"type": "tool_result", "tool_use_id": block["tool_use_id"]}
            if "content" in block:
                content = block["content"]
                if isinstance(content, list):
                    sub_blocks = []
                    for sub in content:
                        if isinstance(sub, dict) and sub.get("type") == "image":
                            sub_blocks.append({"type": "text", "text": "[Screenshot]"})
                        elif isinstance(sub, dict):
                            sub_blocks.append(ChatMixin._clean_content_block(sub))
                        else:
                            sub_blocks.append(sub)
                    cleaned["content"] = sub_blocks
                else:
                    cleaned["content"] = content
            return cleaned
        if btype == "image":
            return {"type": "text", "text": "[Image was attached]"}
        if btype == "thinking":
            return {"type": "thinking", "thinking": block.get("thinking", ""), "signature": block.get("signature", "")}
        if btype == "redacted_thinking":
            return {"type": "redacted_thinking", "data": block.get("data", "")}
        return block

    @staticmethod
    def _clean_responses_items(block, strip_thinking):
        """An OpenAI turn's `responses_items` block (the output items the next
        call replays — openai_mixin) as a saved chat keeps it: web searches,
        messages and function calls as the API returned them; reasoning items
        only when Save Thinking is on, and even then without their
        encrypted_content — kilobytes of ciphertext only OpenAI can read, and
        nothing loads a saved chat back into a conversation."""
        items = []
        for item in block.get("items") or ():
            if not isinstance(item, dict):
                continue
            if item.get("type") == "reasoning":
                if strip_thinking:
                    continue
                item = dict(item)
                enc = item.pop("encrypted_content", None)
                if enc:
                    item["encrypted_content"] = f"[{len(enc)} chars, not saved]"
            items.append(item)
        return {"type": "responses_items", "items": items}

    def _serialize_messages(self):
        strip_thinking = not self.save_thinking.get()
        serialized = []
        for msg in self.messages:
            content = msg["content"]
            if isinstance(content, str):
                serialized.append({"role": msg["role"], "content": content})
            elif isinstance(content, list):
                blocks = []
                for block in content:
                    if isinstance(block, dict):
                        if strip_thinking and block.get("type") in ("thinking", "redacted_thinking"):
                            continue
                        if block.get("type") == "responses_items":
                            blocks.append(self._clean_responses_items(block, strip_thinking))
                            continue
                        blocks.append(self._clean_content_block(block))
                    elif hasattr(block, "model_dump"):
                        d = block.model_dump()
                        if strip_thinking and d.get("type") in ("thinking", "redacted_thinking"):
                            continue
                        blocks.append(self._clean_content_block(d))
                    else:
                        blocks.append({"type": "text", "text": str(block)})
                if blocks:
                    serialized.append({"role": msg["role"], "content": blocks})
            else:
                serialized.append({"role": msg["role"], "content": str(content)})
        return serialized

    def _auto_save_on_close(self):
        if not self.messages:
            return
        name = self.chat_name_entry.get().strip()
        if not name:
            return
        # Counted before the files are written: a message the worker appends
        # meanwhile must still look unsaved to the next periodic save.
        saved_count = len(self.messages)
        self._save_chat_file(name, {
            "messages": self._serialize_messages(),
            "tools": self._get_tools(),
            "system_prompt": self.system_prompt,
            "agent_instruction_name": self.agent_instruction_name,
            "provider": self.provider,
            "model": self.model,
            "temperature": self.temperature,
            "thinking_enabled": self.thinking_enabled,
            "thinking_effort": self.thinking_effort,
            "thinking_budget": self.thinking_budget,
            "thinking_mode": self.thinking_mode,
            # The replies that were SPOKEN, not typed (hands-free, 2026-11-29),
            # in the order given: a run that is cut off is remembered from
            # this file (memory.read_chat_transcript), and a spoken line is
            # one the remembering model is told to trust less.
            "heard_replies": list(getattr(self, "_heard_replies", None) or ()),
        })
        txt_path = os.path.join(CHATS_DIR, self._sanitize_filename(name, '.txt'))
        try:
            output_text = self.chat_display.get("1.0", tk.END).rstrip()
            with open(txt_path, "w", encoding="utf-8") as f:
                f.write(output_text)
        except Exception:
            return
        # What the two files now hold: the message count the periodic save
        # compares (state_mixin._periodic_save — a save made at a run's end
        # must not be made again ten seconds later) and the pane's text, which
        # START compares before it clears the pane (_save_chat_before_reset).
        self._last_autosaved_msg_count = saved_count
        self._chat_saved_text = output_text

    def _save_run_chat(self):
        """Write the chat files as a run ends and MyAgent stays open
        (2026-12-06) — check_queue's answer to the `save_chat` message, the
        last thing stream_worker posts, so every line the run printed is in
        the pane by now. Until then the files were rewritten only when the
        number of messages changed (the periodic save) or the window closed,
        and nothing a run prints as it ends adds a message: the saved .txt
        stopped at the last Agent Request of a Convo-mode run, or part-way
        through the remembering, unless MyAgent was closed with that chat
        still on screen — and the next START cleared the pane for good. A
        save that fails (the share unreachable) is left to the next one, as
        the periodic save leaves it."""
        try:
            self._auto_save_on_close()
        except Exception:
            pass

    def _save_chat_before_reset(self):
        """START is about to clear the pane and give the box a new chat name
        (_start_agent): the conversation on screen is written first when its
        files do not hold all of it — lines printed after the run's own save
        (a failed run's closing lines arrive after START is enabled again, a
        warning posted while idle), or a save that failed. Nothing is written
        when the pane and the message count are what the last save recorded,
        so a run's files keep the time the run ended; nothing when there is
        no conversation, or no name in the box (`_auto_save_on_close`)."""
        try:
            if not self.messages:
                return
            shown = self.chat_display.get("1.0", tk.END).rstrip()
            if (shown == getattr(self, "_chat_saved_text", None)
                    and len(self.messages) == getattr(self, "_last_autosaved_msg_count", 0)):
                return
            self._auto_save_on_close()
        except Exception:
            pass

    # ── Image Attachment ────────────────────────────────────────────────

    @staticmethod
    def _compress_image(raw_bytes, max_bytes):
        """Downscale and/or compress an image until it fits under max_bytes.
        Returns (compressed_bytes, media_type)."""
        img = Image.open(io.BytesIO(raw_bytes))
        # A phone photo's EXIF orientation must be APPLIED before the JPEG
        # re-save drops the tag, or a portrait shot reaches the model sideways.
        try:
            img = ImageOps.exif_transpose(img)
        except Exception:
            pass
        # JPEG stores only L / RGB / CMYK: an LA or a 16-bit ("I;16") PNG made
        # the save raise "cannot write mode … as JPEG", failing the whole
        # attach. Deep integer modes are scaled to 8 bits first — a plain
        # convert clips them, turning the picture white.
        if img.mode.startswith("I"):
            img = img.convert("I").point(lambda v: v * (1 / 256)).convert("L")
        elif img.mode == "F":
            img = img.convert("L")
        if img.mode not in ("RGB", "L", "CMYK"):
            img = img.convert("RGB")

        # Try JPEG at decreasing quality first
        for quality in (90, 75, 60, 45, 30):
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=quality)
            if buf.tell() <= max_bytes:
                return buf.getvalue(), "image/jpeg"

        # Still too large — progressively halve dimensions
        for _ in range(5):
            w, h = img.size
            img = img.resize((w // 2, h // 2), Image.LANCZOS)
            for quality in (80, 60, 40):
                buf = io.BytesIO()
                img.save(buf, format="JPEG", quality=quality)
                if buf.tell() <= max_bytes:
                    return buf.getvalue(), "image/jpeg"

        # Last resort — return whatever we have
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=30)
        return buf.getvalue(), "image/jpeg"

    def _pick_image_files(self, parent=None):
        """Open a file dialog and return the chosen images as
        (base64_data, media_type, filename) tuples, compressed to the API
        size limit. Shared by the instruction editor and the Agent Request
        dialog."""
        kwargs = {"parent": parent} if parent is not None else {}
        filepaths = filedialog.askopenfilenames(
            title="Select image(s)",
            filetypes=[
                ("Image files", "*.png *.jpg *.jpeg *.gif *.webp"),
                ("All files", "*.*"),
            ],
            **kwargs,
        )
        if not filepaths:
            return []
        images = []
        for filepath in filepaths:
            ext = os.path.splitext(filepath)[1].lower()
            media_type = self.IMAGE_MEDIA_TYPES.get(ext)
            if not media_type:
                messagebox.showwarning("Unsupported format", f"Unsupported image type: {ext}")
                continue
            with open(filepath, "rb") as f:
                raw = f.read()
            # Compress if over the API size limit
            if len(raw) > self.MAX_IMAGE_BYTES:
                raw, media_type = self._compress_image(raw, self.MAX_IMAGE_BYTES)
            image_data = base64.standard_b64encode(raw).decode("utf-8")
            filename = os.path.basename(filepath)
            images.append((image_data, media_type, filename))
        return images

    def attach_image(self):
        self._editor_images.extend(self._pick_image_files())
        self._refresh_image_listbox()

    def _on_editor_paste_image(self, ev=None):
        """Ctrl+V in the instruction editor: an image on the clipboard
        becomes an attachment; text falls through to Tk's default paste."""
        pasted = self._grab_clipboard_images()
        if pasted:
            self._editor_images.extend(pasted)
            self._refresh_image_listbox()
            return "break"
        return None

    def _grab_clipboard_images(self):
        """Return the clipboard's image content as (b64, media_type, filename)
        tuples, or [] when the clipboard holds no image — the caller then lets
        the normal text paste proceed. Covers both a bitmap (PrintScreen /
        'Copy Image') and image FILES copied in Explorer/Finder."""
        if Image is None:
            return []
        try:
            from PIL import ImageGrab
            content = ImageGrab.grabclipboard()
        except Exception:
            return []
        images = self._clipboard_content_to_images(content)
        if not images and IS_WINDOWS:
            # Web apps (OneDrive Photos and friends) often copy an <img>
            # REFERENCE (CF_HTML) instead of a bitmap — Pillow sees nothing.
            images = self._html_to_image_tuples(self._get_clipboard_html())
        return images

    def _clipboard_content_to_images(self, content):
        """Pure conversion of ImageGrab.grabclipboard()'s three result shapes
        (PIL Image / list of file paths / None) into attachment tuples."""
        if content is None:
            return []
        if isinstance(content, list):
            # Copied files — keep only recognised image types, skip the rest
            # silently (a mixed Explorer selection may include non-images).
            images = []
            for path in content:
                ext = os.path.splitext(path)[1].lower()
                media_type = self.IMAGE_MEDIA_TYPES.get(ext)
                if not media_type:
                    continue
                try:
                    with open(path, "rb") as f:
                        raw = f.read()
                except OSError:
                    continue
                if len(raw) > self.MAX_IMAGE_BYTES:
                    raw, media_type = self._compress_image(raw, self.MAX_IMAGE_BYTES)
                images.append((
                    base64.standard_b64encode(raw).decode("utf-8"),
                    media_type,
                    os.path.basename(path),
                ))
            return images
        # A bitmap (PIL Image)
        try:
            buf = io.BytesIO()
            content.save(buf, format="PNG")
        except Exception:
            return []
        raw = buf.getvalue()
        media_type = "image/png"
        if len(raw) > self.MAX_IMAGE_BYTES:
            raw, media_type = self._compress_image(raw, self.MAX_IMAGE_BYTES)
        filename = f"pasted_{time.strftime('%H%M%S')}.png"
        return [(base64.standard_b64encode(raw).decode("utf-8"), media_type, filename)]

    @staticmethod
    def _get_clipboard_html():
        """Windows: return the clipboard's 'HTML Format' payload as text, or
        None. Explicit restypes matter — the 64-bit handle/pointer values
        truncate under ctypes' default c_int."""
        if not IS_WINDOWS:
            return None
        try:
            import ctypes
            u32 = ctypes.windll.user32
            k32 = ctypes.windll.kernel32
            u32.GetClipboardData.restype = ctypes.c_void_p
            k32.GlobalLock.restype = ctypes.c_void_p
            k32.GlobalLock.argtypes = [ctypes.c_void_p]
            k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
            k32.GlobalSize.restype = ctypes.c_size_t
            k32.GlobalSize.argtypes = [ctypes.c_void_p]
            cf_html = u32.RegisterClipboardFormatW("HTML Format")
            if not cf_html or not u32.OpenClipboard(None):
                return None
            try:
                handle = u32.GetClipboardData(cf_html)
                if not handle:
                    return None
                ptr = k32.GlobalLock(handle)
                if not ptr:
                    return None
                try:
                    raw = ctypes.string_at(ptr, k32.GlobalSize(handle))
                finally:
                    k32.GlobalUnlock(handle)
            finally:
                u32.CloseClipboard()
            return raw.split(b"\x00", 1)[0].decode("utf-8", "replace")
        except Exception:
            return None

    _IMAGE_MAGIC = (
        (b"\x89PNG\r\n\x1a\n", "image/png"),
        (b"\xff\xd8\xff", "image/jpeg"),
        (b"GIF8", "image/gif"),
        (b"RIFF", "image/webp"),  # RIFF....WEBP — checked further below
    )

    @classmethod
    def _sniff_image_media_type(cls, raw):
        for magic, media_type in cls._IMAGE_MAGIC:
            if raw.startswith(magic):
                if media_type == "image/webp" and raw[8:12] != b"WEBP":
                    continue
                return media_type
        return None

    def _html_to_image_tuples(self, html):
        """Extract the first <img src=...> from a CF_HTML payload and turn it
        into an attachment tuple: a data: URI decodes locally, an http(s) URL
        is downloaded (10s timeout). Returns [] on any failure."""
        if not html:
            return []
        m = re.search(r"<img[^>]+?src=[\"']([^\"']+)", html, re.IGNORECASE)
        if not m:
            return []
        src = m.group(1)
        raw = None
        if src.startswith("data:"):
            dm = re.match(r"data:image/[\w.+-]+;base64,(.*)", src, re.DOTALL)
            if not dm:
                return []
            try:
                raw = base64.b64decode(dm.group(1))
            except Exception:
                return []
        elif src.startswith(("http://", "https://")):
            raw = self._fetch_image_url(src)
        if not raw:
            return []
        normalized = self._normalize_image_bytes(raw)
        if not normalized:
            return []
        raw, media_type = normalized
        if len(raw) > self.MAX_IMAGE_BYTES:
            raw, media_type = self._compress_image(raw, self.MAX_IMAGE_BYTES)
        filename = f"pasted_{time.strftime('%H%M%S')}{_MEDIA_EXT.get(media_type, '.png')}"
        return [(base64.standard_b64encode(raw).decode("utf-8"), media_type, filename)]

    @classmethod
    def _normalize_image_bytes(cls, raw):
        """Fully decode downloaded/decoded clipboard bytes and return
        (bytes, media_type) guaranteed API-valid, or None. A truncated file
        fails the full decode (magic alone passed one to the API as an
        'Invalid PNG' — live 2026-08-24); an exotic variant (16-bit PNG,
        CMYK JPEG, TIFF...) is re-encoded to plain PNG."""
        if Image is None:  # can't validate — fall back to the magic sniff
            media_type = cls._sniff_image_media_type(raw)
            return (raw, media_type) if media_type else None
        try:
            img = Image.open(io.BytesIO(raw))
            fmt = img.format
            img.load()  # forces FULL decode — catches truncation
        except Exception:
            return None
        common = {"PNG": "image/png", "JPEG": "image/jpeg",
                  "GIF": "image/gif", "WEBP": "image/webp"}
        if fmt in common and img.mode in ("1", "L", "P", "RGB", "RGBA"):
            return raw, common[fmt]
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGB")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue(), "image/png"

    @staticmethod
    def _fetch_image_url(url, timeout=10, max_bytes=30_000_000):
        """Download an image the clipboard HTML references. Best-effort: the
        URL may need auth cookies we don't have — then this returns None."""
        import urllib.request
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                # Loop until EOF — a single read(n) can return short on
                # chunked responses, which truncates the image.
                chunks, total = [], 0
                while total < max_bytes:
                    chunk = resp.read(min(1_048_576, max_bytes - total))
                    if not chunk:
                        break
                    chunks.append(chunk)
                    total += len(chunk)
                return b"".join(chunks)
        except Exception:
            return None

    def _refresh_image_listbox(self):
        """Populate the editor's image listbox from _editor_images."""
        try:
            if (self.instruction_editor_window
                    and self.instruction_editor_window.winfo_exists()
                    and self._instr_image_listbox.winfo_exists()):
                self._instr_image_listbox.delete(0, tk.END)
                for _data, _mt, filename in self._editor_images:
                    self._instr_image_listbox.insert(tk.END, filename)
        except (tk.TclError, AttributeError):
            pass

    def _remove_selected_images(self):
        """Remove images selected in the editor's listbox."""
        try:
            selection = list(self._instr_image_listbox.curselection())
        except (tk.TclError, AttributeError):
            return
        if not selection:
            return
        for idx in reversed(selection):
            del self._editor_images[idx]
        self._refresh_image_listbox()

    # ── LaTeX Processing ───────────────────────────────────────────────

    def _post_process_latex(self):
        """Replace LaTeX notation with Unicode in assistant-tagged text only."""
        try:
            # Get all ranges tagged as "assistant" and process each one
            ranges = self.chat_display.tag_ranges("assistant")
            # Process in reverse order so replacements don't shift later positions
            pairs = [(str(ranges[i]), str(ranges[i + 1])) for i in range(0, len(ranges), 2)]
            for start, end in reversed(pairs):
                raw = self.chat_display.get(start, end)
                if not raw:
                    continue
                converted = self._latex_to_unicode(raw)
                if converted != raw:
                    self.chat_display.delete(start, end)
                    self.chat_display.insert(start, converted, "assistant")
        except Exception:
            pass  # Don't break the UI if conversion fails

    def _ensure_newline(self):
        """Ensure the chat display ends with a newline so the next insert starts on a fresh line."""
        end_pos = self.chat_display.index("end-1c")
        if end_pos != "1.0":
            last_char = self.chat_display.get("end-2c", "end-1c")
            if last_char != "\n":
                self.chat_display.insert(tk.END, "\n")

    def _ensure_blank_line(self):
        """Ensure the chat display ends with an empty line (or is empty), so a
        heading starts its own paragraph — exactly one blank line above it,
        whatever the previous insert ended with."""
        if self.chat_display.index("end-1c") == "1.0":
            return
        # The last two characters (one, when the display holds only one —
        # a lone "\n" is already an empty line).
        tail = self.chat_display.get("end-3c", "end-1c")
        if tail in ("\n", "\n\n"):
            return
        self.chat_display.insert(tk.END, "\n" if tail.endswith("\n") else "\n\n")

    @staticmethod
    def _latex_to_unicode(text):
        """Convert LaTeX math notation to Unicode equivalents and strip delimiters."""
        # Strip display math delimiters first (longer patterns before shorter)
        text = text.replace("$$", "")
        text = text.replace("\\[", "")
        text = text.replace("\\]", "")
        # Strip inline math delimiters
        text = text.replace("\\(", "")
        text = text.replace("\\)", "")
        # Strip single $ delimiters ($$ is already gone). EVERY lone $ goes,
        # currency included ("$5" -> "5") — accepted for prose; text that
        # must survive verbatim (the Agent Request) wears its own tag, which
        # this pass never touches.
        text = re.sub(r'(?<!\$)\$(?!\$)', '', text)

        # Fractions: \frac{a}{b} → a/b
        text = re.sub(r'\\frac\{([^}]*)\}\{([^}]*)\}', r'\1/\2', text)

        # Square root: \sqrt{x} → √x, \sqrt → √
        text = re.sub(r'\\sqrt\{([^}]*)\}', r'√\1', text)
        text = text.replace("\\sqrt", "√")

        # Superscripts: ^{...} and ^x
        _sup_map = str.maketrans("0123456789+-=()nixy", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱˣʸ")
        def _sup_repl(m):
            return m.group(1).translate(_sup_map)
        # Only convert braced superscripts ^{...} to avoid false positives in code/filenames
        text = re.sub(r'\^\{([^}]*)\}', _sup_repl, text)

        # Subscripts: only braced _{...} to avoid false positives (e.g. sinc_plot.png)
        _sub_map = str.maketrans("0123456789+-=()aeiourxhklmnpst", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑᵢₒᵤᵣₓₕₖₗₘₙₚₛₜ")
        def _sub_repl(m):
            return m.group(1).translate(_sub_map)
        text = re.sub(r'_\{([^}]*)\}', _sub_repl, text)

        # Greek letters (common ones)
        _greek = {
            "\\alpha": "α", "\\beta": "β", "\\gamma": "γ", "\\delta": "δ",
            "\\epsilon": "ε", "\\zeta": "ζ", "\\eta": "η", "\\theta": "θ",
            "\\iota": "ι", "\\kappa": "κ", "\\lambda": "λ", "\\mu": "μ",
            "\\nu": "ν", "\\xi": "ξ", "\\pi": "π", "\\rho": "ρ",
            "\\sigma": "σ", "\\tau": "τ", "\\upsilon": "υ", "\\phi": "φ",
            "\\chi": "χ", "\\psi": "ψ", "\\omega": "ω",
            "\\Alpha": "Α", "\\Beta": "Β", "\\Gamma": "Γ", "\\Delta": "Δ",
            "\\Theta": "Θ", "\\Lambda": "Λ", "\\Pi": "Π", "\\Sigma": "Σ",
            "\\Phi": "Φ", "\\Psi": "Ψ", "\\Omega": "Ω",
        }
        # Operators, relations, arrows, sets, misc
        _symbols = {
            "\\times": "×", "\\div": "÷", "\\pm": "±", "\\mp": "∓",
            "\\cdot": "·", "\\cdots": "⋯", "\\ldots": "…",
            "\\le": "≤", "\\leq": "≤", "\\ge": "≥", "\\geq": "≥",
            "\\ne": "≠", "\\neq": "≠", "\\approx": "≈", "\\equiv": "≡",
            "\\infty": "∞", "\\propto": "∝",
            "\\sum": "Σ", "\\prod": "Π", "\\int": "∫",
            "\\to": "→", "\\rightarrow": "→", "\\leftarrow": "←",
            "\\Rightarrow": "⇒", "\\Leftarrow": "⇐",
            "\\leftrightarrow": "↔", "\\Leftrightarrow": "⇔",
            "\\in": "∈", "\\notin": "∉", "\\subset": "⊂", "\\subseteq": "⊆",
            "\\supset": "⊃", "\\supseteq": "⊇",
            "\\cup": "∪", "\\cap": "∩", "\\emptyset": "∅",
            "\\forall": "∀", "\\exists": "∃", "\\neg": "¬",
            "\\partial": "∂", "\\nabla": "∇", "\\degree": "°",
            "\\circ": "°", "\\prime": "′",
            # Functions (just strip the backslash)
            "\\sin": "sin", "\\cos": "cos", "\\tan": "tan",
            "\\sec": "sec", "\\csc": "csc", "\\cot": "cot",
            "\\arcsin": "arcsin", "\\arccos": "arccos", "\\arctan": "arctan",
            "\\sinh": "sinh", "\\cosh": "cosh", "\\tanh": "tanh",
            "\\log": "log", "\\ln": "ln", "\\exp": "exp",
            "\\lim": "lim", "\\max": "max", "\\min": "min",
            "\\det": "det", "\\dim": "dim",
        }
        # Sizing delimiters go FIRST, and only as whole commands (\leftarrow is
        # an arrow, not \left + "arrow"): stripped after the symbol table, as
        # they were, "\le" had already turned "\left(" into "≤ft(".
        text = re.sub(r'\\(?:left|right|big|Big|bigg|Bigg)(?![A-Za-z])', '', text)
        # Apply all replacements (longer keys first to avoid partial matches),
        # each a WHOLE command: "\in" is not the start of \infty, \int or \inf
        # (which became "∈f"), nor "\le" of \leq. (A lambda replacement: the
        # Unicode symbol must not be read as a regex template.)
        all_replacements = {**_greek, **_symbols}
        for latex, uni in sorted(all_replacements.items(), key=lambda x: -len(x[0])):
            if latex[-1:].isalpha():
                text = re.sub(re.escape(latex) + r'(?![A-Za-z])', lambda _m, u=uni: u, text)
            else:
                text = text.replace(latex, uni)

        # Clean up remaining LaTeX formatting commands
        text = re.sub(r'\\(?:text|mathrm|mathbf|mathit|mathbb|mathcal|operatorname)\{([^}]*)\}', r'\1', text)
        text = text.replace("\\,", " ")
        text = text.replace("\\;", " ")
        text = text.replace("\\!", "")
        text = text.replace("\\quad", "  ")
        text = text.replace("\\qquad", "    ")
        text = text.replace("\\\\", "\n")
        # Strip remaining \command patterns that we don't recognize (just remove backslash)
        text = re.sub(r'\\([a-zA-Z]+)', r'\1', text)
        # Clean up braces used for grouping
        return re.sub(r'\{([^}]*)\}', r'\1', text)
