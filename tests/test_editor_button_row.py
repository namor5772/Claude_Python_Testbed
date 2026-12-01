"""The Instruction Editor's button row (row 4) reads Attach Images, Remove
Selected, Skills, Memories, Prompts, Safety.

Safety ends the row since 2026-12-02 (the user's request; it stood between
Skills and Memories until then). Its label is the one on the row that grows —
"Safety", "Safety (7 bypassed)", "Safety (6 bypassed, 4 other-OS)" — and the
button has no fixed width, so where it stood a longer label pushed Memories
and Prompts along; at the row's end it moves no other button.

The last button on a row packed side=LEFT is also the one the packer cuts
when the window is too narrow for the row, and a button's text is centred:
cut, a label loses both its ends ("ety (6 bypassed, 4 other-"). So the
Safety button is an `_EndOfRowButton`: anchored west while it is narrower
than its label asks — the cut takes the label's end — and centred again the
moment the label fits.

Pins: the row's order as it is written (the pack calls are the order on
screen, creation is the Tab order, and the editor is too heavy a method to
build here — it needs the whole App); that Safety is the row's one
`_EndOfRowButton`; and the button itself on REAL widgets — a row of a set
width on a mapped but transparent root, the label and the room changed under
it, the case that brings no <Configure> event among them.
"""

import re
import tkinter as tk
import unittest
from pathlib import Path

from myagent.instructions_mixin import _EndOfRowButton
from myagent.ui_mixin import SMALL_BUTTON_FONT

REPO = Path(__file__).resolve().parent.parent

SHORT = "Safety"
LONG = "Safety (6 bypassed, 4 other-OS)"


def editor_source():
    src = (REPO / "myagent" / "instructions_mixin.py").read_text(encoding="utf-8")
    return src[src.index("def open_instruction_editor"):src.index("def _editor_env_snapshot")]


class RowOrderTests(unittest.TestCase):

    def test_the_row_reads_in_the_order_it_is_written_and_ends_with_safety(self):
        body = editor_source()
        row = body[body.index("buttons_frame = tk.Frame(win)"):body.index("paned = tk.PanedWindow(")]
        created = re.findall(r'(\S+) = (?:tk\.Button|_EndOfRowButton)\(\s*buttons_frame, text="([^"]+)"', row)
        self.assertEqual([text for _name, text in created],
                         ["Attach Images", "Remove Selected", "Skills", "Memories", "Prompts", "Safety"])
        # Every one is packed to the left, in the order it was created: the
        # order on screen and the Tab order are the same six, the same way.
        packed = re.findall(r"^\s*(\S+)\.pack\(side=tk\.LEFT", row, re.M)
        self.assertEqual(packed, [name for name, _text in created])
        self.assertEqual(packed[-1], "self.ps_safety_button")
        self.assertNotIn("side=tk.RIGHT", row)              # nothing is put to its right
        self.assertEqual(row.count("buttons_frame,"), 6)    # and nothing else into the row

    def test_the_move_left_the_buttons_letters_alone(self):
        body = editor_source()
        self.assertIn('"k": self.skills_button, "f": self.ps_safety_button,', body)
        self.assertIn('"y": memory_combo, "g": memories_btn,', body)

    def test_safety_is_the_rows_one_end_of_row_button(self):
        body = editor_source()
        self.assertIn("self.ps_safety_button = _EndOfRowButton(\n            buttons_frame,", body)
        self.assertEqual(body.count("_EndOfRowButton("), 1)


class EndOfRowButtonTests(unittest.TestCase):
    """A row as the editor packs it — a button, then Safety, both to the
    left — in a frame whose width the test sets."""

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:  # headless box, no display
            self.skipTest(f"Tk unavailable: {exc}")
        self.addCleanup(self.root.destroy)                  # runs after a skip in setUp too
        self.root.attributes("-alpha", 0.0)
        self.row = tk.Frame(self.root, height=60)
        self.row.pack_propagate(False)
        self.row.pack(anchor="w")
        self.before = tk.Button(self.row, text="Prompts", padx=10, font=SMALL_BUTTON_FONT)
        self.before.pack(side=tk.LEFT, padx=(0, 5))
        self.safety = _EndOfRowButton(self.row, text=SHORT, padx=10, font=SMALL_BUTTON_FONT)
        self.safety.pack(side=tk.LEFT, padx=(5, 5))
        self.short_asked = self.safety.winfo_reqwidth()
        self.safety.config(text=LONG)
        self.long_asked = self.safety.winfo_reqwidth()
        self.safety.config(text=SHORT)
        self.root.geometry(f"{self.room_for(self.long_asked) + 200}x80+0+0")
        self.room(self.room_for(self.short_asked))
        if self.safety.winfo_width() <= 1:
            self.skipTest("the display did not lay the window out")

    def room_for(self, asked):
        """The row width at which a Safety button `asked` wide just fits."""
        return self.before.winfo_reqwidth() + 5 + 5 + asked + 5

    def room(self, width):
        self.row.config(width=width)
        self.settle()

    def settle(self):
        for _ in range(4):
            self.root.update()

    def anchor(self):
        return str(self.safety.cget("anchor"))

    def test_it_is_a_button_whose_label_asks_for_its_width(self):
        self.assertIsInstance(self.safety, tk.Button)
        self.assertEqual(self.safety.winfo_class(), "Button")
        self.assertGreater(self.long_asked, self.short_asked + 40)

    def test_a_label_that_fits_is_centred_at_its_own_size(self):
        self.assertEqual(self.safety.winfo_width(), self.short_asked)
        self.assertEqual(self.anchor(), "center")

    def test_a_longer_label_in_a_row_with_no_more_room_is_cut_at_its_end(self):
        # The button already has all the room the row has left, so the
        # longer label changes no size and Tk sends no <Configure>: the
        # change of the label itself has to look at the anchor.
        self.safety.config(text=LONG)
        self.assertEqual(self.anchor(), "w")                # at once, before any event
        self.settle()
        self.assertEqual(self.safety.winfo_width(), self.short_asked)
        self.assertLess(self.safety.winfo_width(), self.safety.winfo_reqwidth())
        self.assertEqual(self.anchor(), "w")
        # ... and the button before it stands where it stood, whole.
        self.assertEqual(self.before.winfo_x(), 0)
        self.assertEqual(self.before.winfo_width(), self.before.winfo_reqwidth())

    def test_the_label_set_by_index_is_looked_at_too(self):
        self.safety["text"] = LONG
        self.assertEqual(self.anchor(), "w")

    def test_widening_the_window_centres_it_again_and_narrowing_cuts_it_again(self):
        self.safety.config(text=LONG)
        self.room(self.room_for(self.long_asked))
        self.assertEqual(self.safety.winfo_width(), self.long_asked)
        self.assertEqual(self.anchor(), "center")
        self.room(self.room_for(self.long_asked) - 1)       # a pixel short
        self.assertEqual(self.anchor(), "w")
        self.room(self.room_for(self.long_asked) + 150)     # room to spare
        self.assertEqual(self.safety.winfo_width(), self.long_asked)
        self.assertEqual(self.anchor(), "center")

    def test_a_label_that_grows_where_there_is_room_stays_centred(self):
        self.room(self.room_for(self.long_asked) + 150)
        self.safety.config(text=LONG)
        self.settle()
        self.assertEqual(self.safety.winfo_width(), self.long_asked)
        self.assertEqual(self.anchor(), "center")

    def test_a_shorter_label_fits_again_and_is_centred(self):
        self.safety.config(text=LONG)
        self.settle()
        self.assertEqual(self.anchor(), "w")
        self.safety.config(text=SHORT)
        self.settle()
        self.assertEqual(self.safety.winfo_width(), self.short_asked)
        self.assertEqual(self.anchor(), "center")

    def test_asking_it_a_question_changes_nothing(self):
        self.safety.config(text=LONG)
        self.settle()
        self.assertEqual(self.safety.configure("text")[-1], LONG)
        self.assertEqual(self.safety.cget("text"), LONG)
        self.assertIn("anchor", self.safety.configure())
        self.assertEqual(self.anchor(), "w")


if __name__ == "__main__":
    unittest.main()
