import os
import io
import sys
import time
import queue
import tkinter as tk

from myagent.constants import CHATS_DIR

try:
    from PIL import Image, ImageTk
except ImportError:
    Image = None
    ImageTk = None


class EventLoopMixin:

    def _chat_insert(self, *segments, newline_first=True, see=True,
                     blank_line_first=False):
        """Insert (text, tag) segments into the chat display in one
        enable→insert→disable cycle, starting on a fresh line by default —
        or, with blank_line_first, as a new paragraph (one empty line above)."""
        self.chat_display.config(state="normal")
        if blank_line_first:
            self._ensure_blank_line()
        elif newline_first:
            self._ensure_newline()
        for text, tag in segments:
            self.chat_display.insert(tk.END, text, tag)
        if see:
            self.chat_display.see(tk.END)
        self.chat_display.config(state="disabled")

    def _ci_file_name(self, file_id, data):
        """Filename for a non-image code-execution output: the provider's
        stored filename when retrievable, else an extension sniffed from
        the bytes (utf-8 → .txt, otherwise .bin)."""
        name = ""
        try:
            if file_id and self.provider == "Anthropic" and getattr(self, "client", None):
                meta = self.client.beta.files.retrieve_metadata(file_id)
                name = getattr(meta, "filename", "") or ""
            elif file_id and getattr(self, "openai_client", None):
                meta = self.openai_client.files.retrieve(file_id)
                name = getattr(meta, "filename", "") or ""
        except Exception:
            name = ""
        if name:
            name = os.path.basename(name.replace("\\", "/"))
            name = "".join("_" if c in '<>:"/|?*' else c for c in name)
        if not name:
            try:
                data.decode("utf-8")
                name = "output.txt"
            except Exception:
                name = "output.bin"
        return name

    @staticmethod
    def _cost_line(msg):
        """The blue cost line for one cost_update message: this call's cost
        and the running total (4 decimals under a cent, else 2) with the
        call's tokens (_cost_tokens) — or, for a call no table could price
        (call_cost None: a paid provider's model without a pricing row, see
        _unpriced_model_warning), the tokens alone behind "unpriced", so API
        usage is shown even when its price is unknown (a gpt-6-sol run
        showed nothing at all, 2026-09-23). Pure — tests/test_costlog_run_fields.py."""
        token_str = EventLoopMixin._cost_tokens(msg)
        call_cost = msg["call_cost"]
        total_cost = msg["total_cost"]
        if call_cost is None:
            if msg.get("free"):   # Ollama: local inference, nothing to price
                return f"  local model — no charge  ({token_str})\n"
            return f"  unpriced this call  |  no pricing row  ({token_str})\n"
        # Use appropriate precision based on cost magnitude
        if total_cost < 0.01:
            return f"  ${call_cost:.4f} this call  |  ${total_cost:.4f} total  ({token_str})\n"
        return f"  ${call_cost:.4f} this call  |  ${total_cost:.2f} total  ({token_str})\n"

    @staticmethod
    def _cost_tokens(msg):
        """The token part of a cost line, from one cost_update message: `in:`
        is the WHOLE prompt the provider counted for the call, `out:` what the
        model wrote. When a cache bucket is in play the prompt's split by
        billing rate follows `in:` in brackets — `uncached` (the full input
        rate), `cache_write`, `cache_read` — and always sums to it; a call
        with no cache bucket reads `in:N  out:M` alone.

        The message carries the DISJOINT buckets the pricing tables rate: its
        input_tokens is the uncached bucket by itself (the cost log's {in}
        field), and until 2026-11-17 THAT was printed as `in:`. On the OpenAI
        tiers that bill cache writes it is only what follows the automatic
        cache breakpoint at the end of the newest message — 3 tokens on an
        ordinary call, of a prompt of 174,053 on the run that raised it — so
        all 153 lines of that run read `in:3`, and Anthropic's lines read
        `in:2` or so for the same reason: true, and taken for a broken
        counter. Pure, and byte-identical in MyAgent's EventLoopMixin and
        SelfBot's App (tests/test_cost_line_tokens.py)."""
        inp = msg["input_tokens"]
        out = msg["output_tokens"]
        cw = msg["cache_write_tokens"]
        cr = msg["cache_read_tokens"]
        if not (cw or cr):
            return f"in:{inp:,}  out:{out:,}"
        split = [f"uncached:{inp:,}"]
        if cw:
            split.append(f"cache_write:{cw:,}")
        if cr:
            split.append(f"cache_read:{cr:,}")
        return f"in:{inp + cw + cr:,} [{'  '.join(split)}]  out:{out:,}"

    def check_queue(self):
        try:
            while True:
                msg = self.queue.get_nowait()
                if (msg["type"] == "debug" and not self.debug_enabled.get()) or (
                        msg["type"] == "call_counter" and not self.show_activity.get()
                        and not self.debug_enabled.get() and not self.tool_calls_enabled.get()):
                    pass
                elif msg["type"] == "call_counter":
                    tag = "call_counter" if self.debug_enabled.get() else "call_counter_subtle"
                    self._chat_insert((f"  Call #{msg['content']}  ", tag), ("\n", "debug"))
                elif msg["type"] == "debug":
                    self._chat_insert(
                        ("--- PAYLOAD SENT TO API ---\n", "debug_label"),
                        (msg["content"] + "\n", "debug"),
                        ("--- END PAYLOAD ---\n\n", "debug_label"),
                    )
                elif msg["type"] == "tool_call_debug" and not self.tool_calls_enabled.get():
                    pass
                elif msg["type"] == "tool_call_debug":
                    self._chat_insert(
                        ("--- TOOL CALL ---\n", "tool_debug_label"),
                        (msg["content"] + "\n", "tool_debug"),
                    )
                elif msg["type"] == "thinking_start":
                    self._current_thinking_text = ""
                    if self.show_thinking.get():
                        self._chat_insert(("Thinking:\n", "thinking_label"))
                elif msg["type"] == "thinking_delta":
                    self._current_thinking_text += msg["content"]
                    if self.show_thinking.get():
                        self._chat_insert((msg["content"], "thinking"), newline_first=False)
                elif msg["type"] == "thinking_end":
                    if self.show_thinking.get():
                        self._chat_insert(("\n\n", "thinking"), newline_first=False)
                elif msg["type"] == "label":
                    self._current_response_text = ""
                    self._chat_insert(("Agent:\n", "assistant_label"), see=False)
                elif msg["type"] == "text_delta":
                    self._current_response_text += msg["content"]
                    self._chat_insert((msg["content"], "assistant"), newline_first=False)
                elif msg["type"] == "user_prompt_request":
                    # What the Agent Request dialog is asking, under its own
                    # heading. It LOOKS like the Agent: text but is tagged
                    # "agent_request", not "assistant": _post_process_latex
                    # rewrites every assistant range (lone $, backslashes and
                    # braces go), and this must stay what the dialog showed —
                    # "Pay $250.00 to …?", a Windows path. str(): the text is
                    # the model's tool input, and a sloppy model can send null.
                    request = str(msg["content"]).rstrip()
                    self._chat_insert(("Agent Request:\n", "assistant_label"),
                                      (request + "\n\n" if request else "\n", "agent_request"),
                                      blank_line_first=True)
                elif msg["type"] == "user_prompt_echo":
                    self._chat_insert(("You:\n", "user_label"),
                                      (msg["content"] + "\n\n", "user"),
                                      blank_line_first=True)
                elif msg["type"] == "ci_code" and not self.show_activity.get():
                    pass
                elif msg["type"] == "ci_code":
                    # Code interpreter code — display as a single readable block
                    self._chat_insert((msg["content"] + "\n", "tool_info"))
                elif msg["type"] == "ci_image":
                    # Code interpreter file output — decode/download, display
                    # inline if it's an image, else save it under its real name
                    # (code execution exports .txt/.csv/etc. too, not just images)
                    try:
                        url = msg.get("url", "")
                        file_id = msg.get("file_id", "")
                        img_data = None
                        if url and url.startswith("data:"):
                            # data URL: data:image/png;base64,<data>
                            import base64
                            parts = url.split(",", 1)
                            if len(parts) == 2:
                                img_data = base64.b64decode(parts[1])
                        elif url:
                            import urllib.request
                            with urllib.request.urlopen(url, timeout=30) as resp:
                                img_data = resp.read()
                        elif file_id and self.provider == "Anthropic" and hasattr(self, 'client') and self.client:
                            resp = self.client.beta.files.download(file_id)
                            img_data = resp.read()
                        elif file_id and hasattr(self, 'openai_client') and self.openai_client:
                            content = self.openai_client.files.content(file_id)
                            img_data = content.read()
                        if img_data:
                            pil_img = None
                            if Image is not None:
                                try:
                                    pil_img = Image.open(io.BytesIO(img_data))
                                    pil_img.load()  # a valid header can still hide a truncated body
                                except Exception:
                                    pil_img = None
                            # Beside the chats (the shared folder when
                            # OneDrive is in use) — the literal relative
                            # "saved_chats" this used was whatever the
                            # process's CWD held.
                            os.makedirs(CHATS_DIR, exist_ok=True)
                            ts = time.strftime("%Y%m%d_%H%M%S")
                            if pil_img is not None:
                                img_path = os.path.join(CHATS_DIR, f"ci_output_{ts}.png")
                                with open(img_path, "wb") as f:
                                    f.write(img_data)
                                # Scale to fit chat display width (max ~600px)
                                max_w = 600
                                if pil_img.width > max_w:
                                    ratio = max_w / pil_img.width
                                    pil_img = pil_img.resize(
                                        (max_w, int(pil_img.height * ratio)),
                                        Image.LANCZOS,
                                    )
                                tk_img = ImageTk.PhotoImage(pil_img)
                                # Keep reference to prevent garbage collection
                                if not hasattr(self, '_ci_images'):
                                    self._ci_images = []
                                self._ci_images.append(tk_img)
                                self.chat_display.config(state="normal")
                                self._ensure_newline()
                                self.chat_display.image_create(tk.END, image=tk_img)
                                self.chat_display.insert(tk.END, f"\n[Saved: {img_path}]\n", "tool_info")
                                self.chat_display.see(tk.END)
                                self.chat_display.config(state="disabled")
                            else:
                                fname = self._ci_file_name(file_id, img_data)
                                file_path = os.path.join(CHATS_DIR, f"ci_output_{ts}_{fname}")
                                with open(file_path, "wb") as f:
                                    f.write(img_data)
                                self._chat_insert((f"[File saved: {file_path}]\n", "tool_info"))
                    except Exception as e:
                        self.chat_display.config(state="normal")
                        self._ensure_newline()
                        self.chat_display.insert(tk.END, f"[Code interpreter file error: {e}]\n", "error")
                        self.chat_display.see(tk.END)
                        self.chat_display.config(state="disabled")
                elif msg["type"] == "tool_info" and not self.show_activity.get():
                    pass
                elif msg["type"] == "tool_info":
                    self._chat_insert((msg["content"], "tool_info"))
                elif msg["type"] == "warning":
                    self._chat_insert((msg["content"], "warning"))
                elif msg["type"] == "cost_update" and not self.show_activity.get():
                    pass
                elif msg["type"] == "cost_update":
                    self._chat_insert((self._cost_line(msg), "cost_info"))
                elif msg["type"] == "ensure_newline":
                    self.chat_display.config(state="normal")
                    self._ensure_newline()
                    self.chat_display.config(state="disabled")
                elif msg["type"] == "post_process_latex":
                    self.chat_display.config(state="normal")
                    self._post_process_latex()
                    self.chat_display.config(state="disabled")
                elif msg["type"] == "complete":
                    # Post-process: convert LaTeX to Unicode in the last response
                    self.chat_display.config(state="normal")
                    self._post_process_latex()
                    self.chat_display.insert(tk.END, "\n\n")
                    self.chat_display.config(state="disabled")
                    self.streaming = False
                    self._start_button.config(state="normal")
                    self._stop_button.config(state="disabled")
                    self.instruction_button.config(state="normal")
                elif msg["type"] == "error":
                    self._chat_insert((f"Error: {msg['content']}\n\n", "error"))
                    self.streaming = False
                    self._start_button.config(state="normal")
                    self._stop_button.config(state="disabled")
                    self.instruction_button.config(state="normal")
                elif msg["type"] == "save_chat":
                    # The last message of a run that leaves MyAgent open
                    # (stream_worker's _close_or_save_chat): everything the
                    # run printed came through this queue ahead of it and is
                    # drawn, so the chat files written now end where the run
                    # did (chat_mixin._save_run_chat). A bare host without
                    # the chat mixin has nothing to save.
                    save = getattr(self, "_save_run_chat", None)
                    if save is not None:
                        save()
        except queue.Empty:
            pass
        except Exception:
            pass
        self.root.after(50, self.check_queue)

    # ── Window Close ────────────────────────────────────────────────────

    def _on_close(self):
        if getattr(self, '_closing', False):
            return
        self._closing = True
        self.stop_requested = True
        if self.streaming:
            self.root.after(200, self._finish_close)
            return
        self._finish_close()

    def _finish_close(self):
        if self.streaming:
            self.root.after(200, self._finish_close)
            return
        # An Instruction Editor still open is discarded as its [X] does: a
        # page it was browsing must not leave its environment in the state
        # file under the applied instruction's name (instructions_mixin).
        discard = getattr(self, "_editor_discard_env", None)
        if discard is not None:
            self._close_step(discard)
        self._close_step(self._save_last_state)
        # Release the instance-number lock the moment persistent state is on
        # disk — BEFORE the potentially slow browser/MCP cleanup and chat save.
        # Otherwise a quick close-then-relaunch (common while a user is testing,
        # and slower still when browser automation is cleaning up) finds
        # agent_lock_1 still held by this exiting process, claims instance 2,
        # and restores from agent_state_2.json — so the window reopens on the
        # wrong monitor / at a stale size. The lock only governs the instance
        # slot; freeing it once agent_state.json is written lets the relaunch
        # reclaim THIS instance and its geometry. (Idempotent, so the belt-and-
        # braces call is harmless if a later close path runs.)
        self._close_step(self._release_instance_lock)
        self._close_step(self._auto_save_on_close)
        self._close_step(self._cleanup_browser)
        self._close_step(self._disconnect_mcp_servers)
        self._close_step(self._release_instance_lock)
        self.root.destroy()

    @staticmethod
    def _close_step(step):
        """One best-effort step of the close sequence. _closing is latched
        before it starts, so an exception escaping a step (a state file or
        chat save that can't be written) used to skip root.destroy(): a window
        no [X] could close, a headless child that never exited, its instance
        lock held. A failure is reported on stderr (when there is one —
        pythonw has none) and the sequence goes on."""
        try:
            step()
        except Exception as e:
            if sys.stderr is None:   # print(file=None) would go to stdout instead
                return
            try:
                print(f"MyAgent close: {getattr(step, '__name__', step)} failed: {e!r}",
                      file=sys.stderr)
            except Exception:
                pass
