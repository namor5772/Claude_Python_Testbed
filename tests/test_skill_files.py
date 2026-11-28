"""The Skills Manager's Files dialog (2026-11-29): a skill's bundled files,
looked at.

A skill's folder IS the skill — SKILL.md may sit beside references/, scripts/,
tests/ … (the manage_skills file actions, 2026-09-25) — and until now only a
run could see those files. A **Files** button right of Description on the
Cycle Mode row ("Files (3)" for a skill with three, Alt+F) opens a dialog that
lists them with their sizes and shows the text of the one selected, read
through the tool's own `read_file`. Inspection only: nothing here writes.
Built first for the owner's robot, whose two sentences the messages keep.

Pinned here on the REAL `open_skills_editor` and the REAL dialog, over a stub
host and a temp skills tree (a withdrawn root; nothing touches the shared
tree): the button's count following the skill shown; the rows and the text;
a skill with no files, and no skill, answered with a sentence instead of an
empty window; a second press raising the one dialog; the dialog following the
manager's selection; [X] and Escape remembering the geometry under the
"skill_files" kind; the manager's close taking the dialog along.
"""
import copy
import os
import pathlib
import tempfile
import tkinter as tk
import unittest
from unittest import mock

from myagent import datapaths as dp
from myagent import skills_mixin
from myagent.skills_mixin import SkillsMixin
from myagent.state_mixin import GEOMETRY_KINDS
from tests._util import stub
from tests.test_skills_list import _Button, _find, _walk

REPO = pathlib.Path(__file__).resolve().parents[1]

PALETTE = "# Palette\n\nUse the brand blue for links.\n"
SCRIPT = "print('hello')\n"


def _tree(root):
    """A skills tree on disk: one skill with three bundled files (one of them
    binary), one with none. Returns the skills dict as _load_skills gives it."""
    skills = {
        "with-files": {"content": "Read references/palette.md first.", "mode": "on_demand",
                       "description": "A skill that carries files."},
        "text-alone": {"content": "Just the text.", "mode": "disabled"},
    }
    dp.save_skills_tree(root, skills)
    folder = dp.skill_dir_for(root, "with-files")
    os.makedirs(os.path.join(folder, "references"))
    os.makedirs(os.path.join(folder, "scripts"))
    with open(os.path.join(folder, "references", "palette.md"), "w", encoding="utf-8",
              newline="") as f:
        f.write(PALETTE)
    with open(os.path.join(folder, "scripts", "run.py"), "w", encoding="utf-8", newline="") as f:
        f.write(SCRIPT)
    with open(os.path.join(folder, "logo.bin"), "wb") as f:
        f.write(b"\x00\x01\x02\x03" * 8)
    return skills


class _TreeCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tree = os.path.join(tmp.name, "skills")
        self.skills = _tree(self.tree)
        patcher = mock.patch.object(skills_mixin, "SKILLS_DIR", self.tree)
        patcher.start()
        self.addCleanup(patcher.stop)


class ListingTests(_TreeCase):
    def test_a_skills_bundled_files_with_their_sizes(self):
        host = stub(SkillsMixin, skills=self.skills)
        self.assertEqual(host._skill_files("with-files"),
                         [("logo.bin", 32), ("references/palette.md", len(PALETTE)),
                          ("scripts/run.py", len(SCRIPT))])     # forward slashes on every OS

    def test_none_for_a_skill_that_is_its_text_alone_or_no_skill_at_all(self):
        host = stub(SkillsMixin, skills=dict(self.skills, unsaved={"content": "x"}))
        for name in ("text-alone", "unsaved", "no-such-skill", "", None):
            self.assertEqual(host._skill_files(name), [], name)

    def test_skill_md_is_not_one_of_them(self):
        host = stub(SkillsMixin, skills=self.skills)
        self.assertNotIn("SKILL.md", [path for path, _size in host._skill_files("with-files")])


class _ManagerCase(_TreeCase):
    def setUp(self):
        super().setUp()
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:  # headless box, no display
            self.skipTest(f"Tk unavailable: {exc}")
        # Mapped but never seen: a transient of a withdrawn root never maps,
        # and a list in an unmapped window is not sent its selection event.
        self.root.geometry("240x240+0+0")
        self.root.attributes("-alpha", 0.0)
        self.saves, self.remembered, self.state_saves, self.placed = [], [], [], []
        host = self.host = stub(
            SkillsMixin, root=self.root, skills=self.skills,
            _skill_global_modes={n: e["mode"] for n, e in self.skills.items()},
            skills_editor_window=None, instruction_editor_window=None,
            _skills_refresh_list=None, _skills_list_width=None,
            _skills_collapsed_sections=set(), skills_button=_Button(),
            _desc_dialog=None, _desc_text=None, _skill_desc_text="", _skills_name_entry=None,
            _files_dialog=None, _files_show=None, _files_button=None)
        host._remember_geometry = lambda kind, win: self.remembered.append(kind)
        host._save_last_state = lambda: self.state_saves.append(1)

        def place(win, kind, size, **_kwargs):
            self.placed.append((kind, size))
            win.attributes("-alpha", 0.0)
            win.geometry(f"{size[0]}x{size[1]}+0+0")

        host._place_window = place
        host._save_skills = lambda: self.saves.append(copy.deepcopy(host.skills))
        host.open_skills_editor()
        self.win = host.skills_editor_window
        self.lst = host._skills_list
        self.files = host._files_button

    def tearDown(self):
        self.host._close_files_dialog()
        self.host._close_desc_dialog()
        self.root.destroy()

    def select(self, name):
        self.lst.select(("page", name))
        self.root.update()

    def open(self):
        self.files.invoke()
        self.root.update()
        return self.host._files_dialog

    @staticmethod
    def parts(dlg):
        return _find(dlg, "Listbox"), _find(dlg, "Text")


class ButtonTests(_ManagerCase):
    def test_it_sits_right_of_description_and_counts_the_files_of_the_skill_shown(self):
        cycle, desc = _find(self.win, "Button", text="Cycle Mode"), _find(self.win, "Button", text="Description")
        self.assertEqual(cycle.master.pack_slaves(), [cycle, desc, self.files])     # Tab order
        self.assertEqual(self.files.cget("text"), "Files")          # nothing selected yet
        self.select("with-files")
        self.assertEqual(self.files.cget("text"), "Files (3)")
        self.select("text-alone")
        self.assertEqual(self.files.cget("text"), "Files")
        self.select("with-files")
        _find(self.win, "Button", text="NEW").invoke()
        self.assertEqual(self.files.cget("text"), "Files")          # a new skill has none

    def test_a_skill_with_no_files_gets_a_sentence_not_an_empty_window(self):
        self.select("text-alone")
        with mock.patch.object(skills_mixin.messagebox, "showinfo") as info:
            self.assertIsNone(self.open())
        self.assertEqual(info.call_args.args[1],
                         "This skill has no bundled files: it is its text alone.")

    def test_no_skill_selected_says_so(self):
        with mock.patch.object(skills_mixin.messagebox, "showinfo") as info:
            self.assertIsNone(self.open())
        self.assertIn("Select a skill first", info.call_args.args[1])

    def test_alt_f_is_its_letter_and_no_letter_is_given_twice(self):
        src = (REPO / "myagent" / "skills_mixin.py").read_text(encoding="utf-8")
        manager = src[src.index("def open_skills_editor("):]
        table = manager[manager.index("bind_mnemonics(win, {"):manager.index("def _save_key(")]
        self.assertIn('"f": files_btn', table)
        import re
        letters = re.findall(r'"(\w)": ', table)
        self.assertEqual(len(letters), len(set(letters)), letters)


class DialogTests(_ManagerCase):
    def test_it_lists_the_files_and_shows_the_first_ones_text(self):
        self.select("with-files")
        dlg = self.open()
        self.assertEqual(dlg.title(), "Files — with-files")
        self.assertIs(dlg.master, self.win)                 # a child of the Skills Manager
        listbox, text = self.parts(dlg)
        self.assertEqual(listbox.get(0, tk.END),
                         ("logo.bin  (32 bytes)", f"references/palette.md  ({len(PALETTE)} bytes)",
                          f"scripts/run.py  ({len(SCRIPT)} bytes)"))
        self.assertEqual(listbox.curselection(), (0,))
        # A binary file reads here exactly as it reads to a run.
        self.assertIn("is a binary file (32 bytes)", text.get("1.0", "end-1c"))
        self.assertEqual(str(text.cget("state")), "disabled")       # looked at, not changed
        self.assertEqual(self.placed[-1], ("skill_files", (980, 600)))

    def test_selecting_a_file_shows_its_text(self):
        self.select("with-files")
        dlg = self.open()
        listbox, text = self.parts(dlg)
        for index, expected in ((1, PALETTE), (2, SCRIPT)):
            listbox.selection_clear(0, tk.END)
            listbox.selection_set(index)
            listbox.event_generate("<<ListboxSelect>>")
            self.root.update()
            self.assertEqual(text.get("1.0", "end-1c"), expected)

    def test_the_text_comes_through_the_tools_own_read_file(self):
        self.select("with-files")
        with mock.patch.object(self.host, "do_manage_skills", return_value="AS THE TOOL READS IT") as tool:
            dlg = self.open()
        tool.assert_called_with({"action": "read_file", "name": "with-files",
                                 "file_path": "logo.bin"})
        self.assertEqual(self.parts(dlg)[1].get("1.0", "end-1c"), "AS THE TOOL READS IT")

    def test_a_second_press_raises_the_one_dialog(self):
        self.select("with-files")
        dlg = self.open()
        self.assertIs(self.open(), dlg)
        toplevels = [w for w in _walk(self.win) if w.winfo_class() == "Toplevel"]
        self.assertEqual(toplevels, [self.win, dlg])

    def test_it_follows_the_skill_the_manager_shows(self):
        self.select("with-files")
        dlg = self.open()
        listbox, text = self.parts(dlg)
        self.select("text-alone")
        self.assertEqual(dlg.title(), "Files — text-alone")
        self.assertEqual(listbox.size(), 0)
        self.assertEqual(text.get("1.0", "end-1c"),
                         "This skill has no bundled files: it is its text alone.")
        _find(self.win, "Button", text="NEW").invoke()
        self.root.update()
        self.assertEqual(dlg.title(), "Files")
        self.assertEqual(text.get("1.0", "end-1c"), "No skill is selected in the Skills Manager.")
        self.select("with-files")
        self.assertEqual(listbox.size(), 3)

    def test_x_and_escape_close_it_and_remember_where_it_was(self):
        self.select("with-files")
        dlg = self.open()
        dlg.tk.call(dlg.protocol("WM_DELETE_WINDOW"))
        self.assertFalse(dlg.winfo_exists())
        self.assertEqual((self.remembered, self.state_saves), (["skill_files"], [1]))
        self.assertIsNone(self.host._files_dialog)
        self.assertIsNone(self.host._files_show)
        self.select("text-alone")               # following a closed dialog is no trouble
        self.select("with-files")
        src = (REPO / "myagent" / "skills_mixin.py").read_text(encoding="utf-8")
        dialog = src[src.index("def _open_files_dialog("):src.index("def _close_files_dialog(")]
        self.assertIn('dlg.bind("<Escape>", close)', dialog)        # nothing here is a draft
        self.assertNotIn(".insert(tk.END", dialog[dialog.index("def close("):])

    def test_the_managers_close_takes_it_along(self):
        self.select("with-files")
        dlg = self.open()
        self.win.tk.call(self.win.protocol("WM_DELETE_WINDOW"))
        self.assertFalse(dlg.winfo_exists())
        self.assertIn("skill_files", self.remembered)
        self.assertIn("skills", self.remembered)
        self.assertLess(self.remembered.index("skill_files"), self.remembered.index("skills"))
        self.assertIsNone(self.host._files_button)

    def test_nothing_in_the_dialog_writes(self):
        src = (REPO / "myagent" / "skills_mixin.py").read_text(encoding="utf-8")
        dialog = src[src.index("# ── The Files dialog"):src.index("def open_skills_editor(")]
        for token in ("write_file", "delete_file", "os.remove", "open(", "save_skills_tree",
                      "_save_skills"):
            self.assertNotIn(token, dialog, token)
        self.assertIn('{"action": "read_file", "name": state["name"], "file_path": path}', dialog)


class WiringTests(unittest.TestCase):
    def test_its_geometry_is_a_persisted_kind(self):
        self.assertEqual(GEOMETRY_KINDS["skill_files"], "skill_files_dialog_geometry")
        src = (REPO / "myagent" / "state_mixin.py").read_text(encoding="utf-8")
        windows = src[src.index("def _open_geometry_windows("):src.index("def _build_geometry_entry(")]
        self.assertIn('("skill_files", getattr(self, "_files_dialog", None))', windows)
        self.assertIn('("memories", getattr(self, "_memories_window", None))', windows)

    def test_the_app_starts_with_no_dialog(self):
        src = (REPO / "MyAgent.py").read_text(encoding="utf-8")
        for line in ("self._files_dialog = None", "self._files_show = None",
                     "self._files_button = None"):
            self.assertIn(line, src)


if __name__ == "__main__":
    unittest.main()
