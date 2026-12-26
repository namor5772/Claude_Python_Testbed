"""myagent/memory.py (2026-11-29): what an instruction's runs remember of the
runs before them — the files, the runs still owed, the block a run is told,
the texts of the remembering call, the transcript it reads, and the
manage_memories tool.

The module is pure (no Tk, no provider SDK), so everything runs on temp
folders: no test reads or writes the real memory folder in the share. The run
hooks, the model call, the Instruction Editor's Memory box and the Memories
window are memory_mixin's, pinned in tests/test_memory_mixin.py."""

import contextlib
import datetime
import io
import json
import os
import tempfile
import types
import unittest
from unittest import mock

from myagent import memory as M

WHEN = datetime.datetime(2026, 11, 29, 16, 40, 0)


class _Temp(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.join(tmp.name, "memory")
        self.tmp = tmp.name

    def store(self, name=M.SHARED):
        return M.Store(self.root, name)

    def read(self, *parts):
        with open(os.path.join(self.root, *parts), encoding="utf-8", newline="") as f:
            return f.read()


class NameTests(unittest.TestCase):
    def test_the_shared_memory_has_no_name_and_a_word_for_it(self):
        self.assertEqual(M.name_problem(M.SHARED), "")
        self.assertEqual(M.label(M.SHARED), "shared")
        self.assertEqual(M.label("Banking"), "Banking")

    def test_names_a_folder_can_carry_are_accepted(self):
        for name in ("Banking", "office 2", "a", "9-to-5", "x_y", "A" * 40):
            self.assertEqual(M.name_problem(name), "", name)

    def test_names_that_would_not_do_as_a_folder_are_refused(self):
        for name in ("A" * 41, " lead", "trail ", "dot.name", "sla/sh", "back\\slash",
                     "-dash", "_under", "colon:", "tab\tname", "new\nline", "é"):
            self.assertIn("1 to 40 letters", M.name_problem(name), repr(name))

    def test_the_words_the_windows_use_are_refused_in_any_case(self):
        for name in ("versions", "Versions", "off", "OFF", "shared", "Shared", "new",
                     "con", "NUL", "com1", "LPT9"):
            self.assertIn("used for something else", M.name_problem(name), name)

    def test_a_name_that_is_not_text_is_refused(self):
        for name in (None, 5, ["a"], True):
            self.assertEqual(M.name_problem(name), "A memory's name must be text.")

    def test_counted_knows_one_from_many(self):
        self.assertEqual(M.counted(1, "word"), "1 word")
        self.assertEqual(M.counted(0, "word"), "0 words")
        self.assertEqual(M.counted(3, "conversation"), "3 conversations")


class StoreFilesTests(_Temp):
    def test_an_unwritten_memory_reads_empty_and_makes_no_folder(self):
        store = self.store("Banking")
        self.assertEqual((store.memory(), store.diary(), store.last_awake()), ("", [], ""))
        self.assertEqual((store.words(), store.versions(), store.settings()), (0, [], {}))
        self.assertFalse(store.exists())
        self.assertFalse(os.path.exists(self.root))       # looking creates nothing

    def test_a_name_that_will_not_do_never_becomes_a_store(self):
        with self.assertRaisesRegex(ValueError, "used for something else"):
            M.Store(self.root, "versions")

    def test_the_shared_memory_is_the_folder_itself_and_a_named_one_inside_it(self):
        self.assertEqual(self.store().folder, self.root)
        self.assertEqual(self.store("Banking").folder, os.path.join(self.root, "Banking"))
        # One settings file for all of them, in the shared folder.
        self.assertEqual(self.store("Banking").settings_file,
                         os.path.join(self.root, "settings.json"))

    def test_the_text_is_written_whole_with_line_feeds_and_no_temp_file_left(self):
        store = self.store()
        store.set_memory("  The people I know\nSam.  \n")
        self.assertEqual(self.read("memory.md"), "The people I know\nSam.\n")
        self.assertEqual(store.memory(), "The people I know\nSam.")
        self.assertEqual(store.words(), 5)
        self.assertEqual([n for n in os.listdir(self.root) if n.endswith(".tmp")], [])
        self.assertEqual(store.versions(), [])            # nothing was there to keep

    def test_a_change_keeps_the_text_it_replaces(self):
        store = self.store()
        store.set_memory("first")
        store.set_memory("second")
        self.assertEqual(store.memory(), "second")
        versions = store.versions()
        self.assertEqual(len(versions), 1)
        with open(versions[0], encoding="utf-8") as f:
            self.assertEqual(f.read(), "first\n")
        self.assertRegex(os.path.basename(versions[0]), r"^memory_\d{8}_\d{6}\.md$")

    def test_two_changes_within_one_second_keep_two_earlier_states(self):
        store = self.store()
        store.set_memory("one")
        fixed = mock.Mock(wraps=datetime.datetime)
        fixed.now.return_value = WHEN
        with mock.patch.object(M.datetime, "datetime", fixed):
            store.set_memory("two")
            store.set_memory("three")
        names = [os.path.basename(v) for v in store.versions()]
        self.assertEqual(names, ["memory_20261129_164000.md", "memory_20261129_164000_2.md"])

    def test_only_the_newest_earlier_states_are_kept(self):
        store = self.store()
        with mock.patch.object(M, "KEPT_VERSIONS", 3):
            fixed = mock.Mock(wraps=datetime.datetime)
            with mock.patch.object(M.datetime, "datetime", fixed):
                for second in range(6):
                    fixed.now.return_value = WHEN + datetime.timedelta(seconds=second)
                    store.set_memory(f"text {second}")
        kept = store.versions()
        self.assertEqual(len(kept), 3)
        with open(kept[-1], encoding="utf-8") as f:
            self.assertEqual(f.read(), "text 4\n")        # the newest earlier state

    def test_a_memory_that_ignores_the_limit_is_cut(self):
        store = self.store()
        store.set_memory("x" * (M.MAX_MEMORY_CHARS + 500))
        self.assertEqual(len(store.memory()), M.MAX_MEMORY_CHARS)
        # Doubled on 2026-12-06 at the user's request (3,000 and 40,000 until then).
        self.assertEqual((M.MAX_WORDS, M.MAX_MEMORY_CHARS), (6000, 80_000))

    def test_a_memory_the_old_limit_would_have_cut_is_kept_whole(self):
        # 60,000 characters: over the 40,000 a memory was cut at until
        # 2026-12-06, under the 80,000 it is cut at since.
        store = self.store()
        text = ("word " * 12_000).strip()
        self.assertEqual(len(text), 59_999)
        store.set_memory(text)
        self.assertEqual(store.memory(), text)
        self.assertEqual(store.words(), 12_000)

    def test_write_rewrites_the_text_and_adds_to_the_diary(self):
        store = self.store("Banking")
        started = WHEN - datetime.timedelta(minutes=20)
        store.write("memory one", "It went well.", started, WHEN)
        store.write("memory two", "  Again.  ", WHEN, WHEN + datetime.timedelta(minutes=5))
        self.assertEqual(store.memory(), "memory two")
        self.assertEqual(store.diary(), ["## 2026-11-29 16:20 to 2026-11-29 16:40\nIt went well.",
                                         "## 2026-11-29 16:40 to 2026-11-29 16:45\nAgain."])
        self.assertEqual(self.read("Banking", "diary.md"),
                         "## 2026-11-29 16:20 to 2026-11-29 16:40\nIt went well.\n\n"
                         "## 2026-11-29 16:40 to 2026-11-29 16:45\nAgain.\n")

    def test_an_empty_diary_entry_adds_nothing(self):
        store = self.store()
        store.write("memory", "   ", WHEN, WHEN)
        self.assertEqual(store.diary(), [])
        self.assertFalse(os.path.exists(store.diary_file))

    # 2026-12-27: a conversation that leaves the memory as it was does not
    # rewrite it. Claude Sonnet 5.6, the remembering model on Anthropic from
    # that day, keeps KEEPER's last rule to the letter (nothing worth keeping:
    # the old memory unchanged); Sonnet 5.5 never did, it always added a line.

    def test_an_empty_memory_text_never_blanks_a_memory(self):
        store = self.store()
        self.assertTrue(store.write("Sam has a cat.", "We met.", WHEN, WHEN))
        self.assertFalse(store.write("", "Nothing new came up.", WHEN, WHEN))
        self.assertFalse(store.write("   \n", "Nor this time.", WHEN, WHEN))
        self.assertFalse(store.write(None, "Nor now.", WHEN, WHEN))
        self.assertEqual(store.memory(), "Sam has a cat.")
        self.assertEqual(store.versions(), [])              # nothing was replaced
        self.assertEqual(len(store.diary()), 4)             # each conversation has its entry

    def test_nothing_to_keep_for_a_memory_that_has_nothing_yet(self):
        store = self.store("Fresh")
        self.assertFalse(store.write("", "A check ran. Nothing new.", WHEN, WHEN))
        # No empty file: it would be offered later as an "earlier state".
        self.assertFalse(os.path.exists(store.memory_file))
        self.assertEqual(store.memory(), "")
        self.assertEqual(len(store.diary()), 1)
        block = store.prompt_block(now=WHEN)
        self.assertIn("A check ran. Nothing new.", block)   # the next run is told of it
        self.assertNotIn("--- What you remember ---", block)
        self.assertNotIn(M.NOTHING_YET, block)

    def test_the_same_text_again_is_not_a_change(self):
        store = self.store()
        self.assertTrue(store.write("one", "First.", WHEN, WHEN))
        self.assertFalse(store.write("one", "Nothing new.", WHEN, WHEN))
        self.assertFalse(store.write("  one \n", "Again nothing.", WHEN, WHEN))
        # An unchanged text is not an earlier state: the 30 that Roll back
        # offers are 30 changes, not the last 30 conversations.
        self.assertEqual(store.versions(), [])
        self.assertTrue(store.write("two", "Something.", WHEN, WHEN))
        self.assertEqual([M.version_text(path) for path in store.versions()], ["one"])
        self.assertEqual(len(store.diary()), 4)

    def test_a_text_over_the_cut_returned_again_is_not_a_change_either(self):
        store = self.store()
        long = "word " * 20_000                             # 100,000 characters: cut at 80,000
        self.assertTrue(store.write(long, "First.", WHEN, WHEN))
        self.assertFalse(store.write(long, "Nothing new.", WHEN, WHEN))
        self.assertEqual(store.versions(), [])
        self.assertLessEqual(len(store.memory()), M.MAX_MEMORY_CHARS)

    # 2026-12-06: the remembering model is shown the earlier entries under
    # their "## start to end" line and opened its own the same way; written
    # under the program's heading, its line read back as a second entry.

    def test_a_heading_the_model_put_on_its_entry_is_not_written_under_the_programs(self):
        ended = WHEN + datetime.timedelta(minutes=5)
        tops = ("## 2026-11-29 16:40 to 2026-11-29 16:45",        # the program's line copied whole
                "## 2026-11-29 16:40 to 16:45",                   # its end shortened
                "## 2026-11-29 16:40",                            # one time for both
                "# Diary\n\n## 2026-11-29 16:40 to 16:45\n",      # two of them, a blank line between
                "2026-11-29 16:40 to 2026-11-29 16:45",           # the times without the mark
                "**2026-11-29 16:40 to 16:45**",                  # ...in bold
                "### Sunday's conversation")                       # a heading of its own wording
        for number, top in enumerate(tops):
            with self.subTest(top=top):
                store = self.store(f"M{number}")
                store.write("m", f"{top}\nIt went well. Sam was pleased.", WHEN, ended)
                self.assertEqual(self.read(f"M{number}", "diary.md"),
                                 "## 2026-11-29 16:40 to 2026-11-29 16:45\n"
                                 "It went well. Sam was pleased.\n")
                self.assertEqual(len(store.diary()), 1)

    def test_a_heading_inside_an_entry_cannot_start_another(self):
        store = self.store()
        store.write("m", "We talked.\n## What I learned\nMiso is a cat.\n#\nThat is all.", WHEN, WHEN)
        self.assertEqual(store.diary(), ["## 2026-11-29 16:40 to 2026-11-29 16:40\n"
                                         "We talked.\nWhat I learned\nMiso is a cat.\n\nThat is all."])

    def test_an_entry_that_is_only_a_heading_adds_nothing(self):
        store = self.store()
        store.write("memory", "## 2026-11-29 16:40 to 16:45\n\n2026-11-29 16:40\n", WHEN, WHEN)
        self.assertFalse(os.path.exists(store.diary_file))
        self.assertEqual(store.memory(), "memory")          # the memory text is written all the same

    def test_what_only_looks_like_a_heading_or_a_date_line_is_kept(self):
        for text in ("2026-11-29 16:40: we began late. It went well.",   # a sentence that starts with a time
                     "#1 on Sam's list was the cat.",                    # a hash that marks no heading
                     "On 2026-11-29 16:40 to 16:45 we talked.",
                     "It went well.\n2026-11-29 16:45 was when Sam left."):
            with self.subTest(text=text):
                self.assertEqual(M.diary_body(text), text)
        self.assertEqual(M.diary_body(None), "")
        self.assertEqual(M.diary_body("  \n It went well. \n\n"), "It went well.")

    def test_roll_back_makes_an_earlier_state_the_memory_and_keeps_the_present_one(self):
        store = self.store()
        store.set_memory("first")
        store.set_memory("second")
        store.roll_back(store.versions()[0])
        self.assertEqual(store.memory(), "first")
        kept = []
        for version in store.versions():
            with open(version, encoding="utf-8") as f:
                kept.append(f.read().strip())
        self.assertEqual(sorted(kept), ["first", "second"])

    def test_copy_gives_the_text_the_diary_and_the_time_last_awake(self):
        source = self.store("Banking")
        source.write("what I know", "A good talk.", WHEN, WHEN)
        source.set_memory("what I know now")           # so there is an earlier state
        source.settle({"chat": "c", "started": "s"}, ended=WHEN)
        source.begin("owed.json", 1, started=WHEN)
        target = self.store("Copy of it")
        source.copy_to(target)
        self.assertEqual(target.memory(), "what I know now")
        self.assertEqual(target.diary(), source.diary())
        self.assertEqual(target.last_awake(), "2026-11-29T16:40:00")
        self.assertEqual(target.versions(), [])          # not the earlier states
        self.assertEqual(target.pending(), [])           # not the runs it owes

    def test_deleting_a_named_memory_removes_its_folder(self):
        named = self.store("Banking")
        named.write("m", "d", WHEN, WHEN)
        named.set_memory("m2")
        named.delete()
        self.assertFalse(os.path.exists(named.folder))
        self.assertFalse(named.exists())

    def test_deleting_the_shared_memory_keeps_the_named_ones_and_the_settings(self):
        shared, named = self.store(), self.store("Banking")
        shared.write("m", "d", WHEN, WHEN)
        shared.set_memory("m2")
        shared.settle({"chat": "c", "started": "s"}, ended=WHEN)
        shared.begin("owed.json", 1, started=WHEN)
        named.write("theirs", "", WHEN, WHEN)
        with open(shared.settings_file, "w", encoding="utf-8") as f:
            json.dump({"models": {"Anthropic": "x"}}, f)
        shared.delete()
        self.assertFalse(shared.exists())
        self.assertEqual(sorted(os.listdir(self.root)), ["Banking", "settings.json"])
        self.assertEqual(named.memory(), "theirs")
        self.assertEqual(shared.settings(), {"models": {"Anthropic": "x"}})

    def test_a_file_that_is_not_what_it_should_be_reads_as_nothing(self):
        os.makedirs(self.root)
        for name in ("state.json", "settings.json"):
            with open(os.path.join(self.root, name), "w", encoding="utf-8") as f:
                f.write("[not, an, object")
        store = self.store()
        self.assertEqual((store.last_awake(), store.settings()), ("", {}))

    def test_version_label_says_when_and_how_much(self):
        store = self.store()
        store.set_memory("one two three")
        fixed = mock.Mock(wraps=datetime.datetime)
        fixed.now.return_value = WHEN
        with mock.patch.object(M.datetime, "datetime", fixed):
            store.set_memory("x")
            store.set_memory("y")
        first, second = store.versions()
        self.assertEqual(M.version_label(first), "2026-11-29 16:40:00  (3 words)")
        self.assertEqual(M.version_label(second), "2026-11-29 16:40:00_2  (1 word)")


class PendingTests(_Temp):
    def test_a_noted_run_is_owed_until_it_is_settled(self):
        store = self.store("Banking")
        entry = store.begin("C:/chats/A_2026.json", 4321, started=WHEN, machine="LAP",
                            instruction="A")
        self.assertEqual(entry, {"chat": "C:/chats/A_2026.json", "pid": 4321,
                                 "instruction": "A", "started": "2026-11-29T16:40:00"})
        self.assertEqual(store.pending("LAP"), [entry])
        self.assertTrue(store.exists())
        self.assertTrue(os.path.exists(os.path.join(store.folder, "pending_LAP.json")))
        store.settle(entry, machine="LAP")
        self.assertEqual(store.pending("LAP"), [])
        # Nothing owed: no file, and no time awake was claimed either.
        self.assertFalse(os.path.exists(os.path.join(store.folder, "pending_LAP.json")))
        self.assertEqual(store.last_awake(), "")

    def test_each_machine_notes_its_own_runs(self):
        store = self.store()
        mine = store.begin("mine.json", 1, started=WHEN, machine="LAP")
        theirs = store.begin("theirs.json", 2, started=WHEN, machine="DESK")
        self.assertEqual(store.pending("LAP"), [mine])
        self.assertEqual(store.pending("DESK"), [theirs])
        store.settle(mine, machine="LAP")
        self.assertEqual(store.pending("DESK"), [theirs])      # never touched
        self.assertEqual(store.unfinished(lambda entry: False, machine="LAP"), [])

    def test_the_default_machine_is_this_one(self):
        store = self.store()
        store.begin("a.json", 1, started=WHEN)
        self.assertEqual([n for n in os.listdir(self.root) if n.startswith("pending_")],
                         [f"pending_{M.machine_label()}.json"])

    def test_unfinished_are_the_runs_whose_process_is_gone(self):
        store = self.store()
        gone = store.begin("gone.json", 11, started=WHEN, machine="LAP")
        store.begin("alive.json", 22, started=WHEN, machine="LAP")
        self.assertEqual(store.unfinished(lambda entry: entry["pid"] == 22, machine="LAP"),
                         [gone])

    def test_settling_with_an_end_moves_the_time_last_awake_forward_only(self):
        store = self.store()
        late = store.begin("late.json", 1, started=WHEN, machine="LAP")
        early = store.begin("early.json", 2, started=WHEN, machine="LAP")
        store.settle(late, ended=WHEN, machine="LAP")
        store.settle(early, ended=WHEN - datetime.timedelta(hours=3), machine="LAP")
        self.assertEqual(store.last_awake(), "2026-11-29T16:40:00")

    def test_two_runs_of_one_chat_name_are_told_apart_by_their_start(self):
        store = self.store()
        first = store.begin("same.json", 1, started=WHEN, machine="LAP")
        second = store.begin("same.json", 2, started=WHEN + datetime.timedelta(seconds=9),
                             machine="LAP")
        store.settle(first, machine="LAP")
        self.assertEqual(store.pending("LAP"), [second])

    def test_a_pending_file_that_cannot_be_read_owes_nothing(self):
        os.makedirs(self.root)
        with open(os.path.join(self.root, "pending_LAP.json"), "w", encoding="utf-8") as f:
            f.write('{"pending": "soon"}')
        self.assertEqual(self.store().pending("LAP"), [])


class ListingTests(_Temp):
    def test_names_are_the_folders_that_can_be_memories(self):
        for name in ("zeta", "Alpha", "versions", "dot.dir"):
            os.makedirs(os.path.join(self.root, name))
        with open(os.path.join(self.root, "memory.md"), "w", encoding="utf-8") as f:
            f.write("shared text")
        self.assertEqual(M.names(self.root), ["Alpha", "zeta"])
        self.assertEqual(M.names(os.path.join(self.root, "nowhere")), [])

    def test_memory_of_reads_an_instruction_entry(self):
        self.assertIsNone(M.memory_of({"text": "t"}))
        self.assertIsNone(M.memory_of({"memory": False, "memory_name": "Banking"}))
        self.assertEqual(M.memory_of({"memory": True}), "")
        self.assertEqual(M.memory_of({"memory": True, "memory_name": ""}), "")
        self.assertEqual(M.memory_of({"memory": True, "memory_name": "Banking"}), "Banking")
        # A name that will not do is NO memory, never the shared one.
        self.assertIsNone(M.memory_of({"memory": True, "memory_name": "versions"}))
        self.assertIsNone(M.memory_of({"memory": True, "memory_name": 7}))
        self.assertIsNone(M.memory_of("just text"))

    def test_users_are_the_instructions_that_name_the_memory(self):
        instructions = {"b": {"memory": True, "memory_name": "Banking"},
                        "A": {"memory": True, "memory_name": "Banking"},
                        "s": {"memory": True},
                        "off": {"memory": False, "memory_name": "Banking"},
                        "old": "a string entry"}
        self.assertEqual(M.users(instructions, "Banking"), ["A", "b"])
        self.assertEqual(M.users(instructions, M.SHARED), ["s"])
        self.assertEqual(M.users(instructions, "Nobody"), [])
        self.assertEqual(M.users(None, M.SHARED), [])


class PromptBlockTests(_Temp):
    def test_a_first_run_is_told_that_it_remembers_nothing_yet(self):
        block = self.store("Banking").prompt_block(now=WHEN, chats_dir="C:/chats")
        self.assertEqual(block.split("\n\n"), [
            M.INTRODUCTION, "It is now Sunday 29 November 2026, 16:40.", M.NOTHING_YET,
            M.RECORDS.format(folder="C:/chats")])

    def test_a_later_run_is_told_the_memory_the_diary_and_the_time_that_passed(self):
        store = self.store()
        store.write("The people I know\nSam.", "We talked.", WHEN, WHEN)
        store.settle({"chat": "c", "started": "s"},
                     ended=WHEN - datetime.timedelta(days=2, hours=3))
        block = store.prompt_block(now=WHEN, chats_dir="C:/chats")
        self.assertIn("You were last awake until Friday 27 November 2026, 13:40. "
                      "It is now Sunday 29 November 2026, 16:40.", block)
        self.assertIn("--- What you remember ---\nThe people I know\nSam.", block)
        self.assertIn("--- Your diary of the most recent conversations ---\n"
                      "## 2026-11-29 16:40 to 2026-11-29 16:40\nWe talked.", block)
        self.assertLess(block.index("--- End of your memory ---"), block.index("C:/chats"))
        self.assertNotIn(M.NOTHING_YET, block)
        self.assertTrue(block.startswith(M.INTRODUCTION))

    def test_only_the_newest_diary_entries_are_told(self):
        store = self.store()
        for day in range(1, 11):
            when = datetime.datetime(2026, 11, day, 9, 0)
            store.write("m", f"entry {day}", when, when)
        block = store.prompt_block(now=WHEN)
        self.assertEqual(M.DIARY_SHOWN, 7)
        self.assertNotIn("entry 3\n", block + "\n")
        self.assertIn("entry 4", block)
        self.assertIn("entry 10", block)

    def test_without_a_chats_folder_nothing_is_said_about_records(self):
        block = self.store().prompt_block(now=WHEN)
        self.assertNotIn("grep_files", block)
        self.assertTrue(block.endswith(M.NOTHING_YET))

    def test_the_records_paragraph_names_the_tool_this_program_has(self):
        self.assertIn("grep_files", M.RECORDS)
        self.assertIn("{folder}", M.RECORDS)


class KeeperTextTests(_Temp):
    def test_the_request_carries_the_instruction_the_memory_and_the_transcript(self):
        store = self.store()
        store.write("old memory", "old entry", WHEN, WHEN)
        system, user = M.request_texts(store, "you> hello", WHEN,
                                       WHEN + datetime.timedelta(minutes=5),
                                       told="Chat with me about my garden.")
        self.assertIn("Chat with me about my garden.", system)
        self.assertIn("Stay under 6000 words", system)      # MAX_WORDS, doubled 2026-12-06
        self.assertNotIn("3000", system)
        self.assertIn("<memory>", system)
        self.assertIn("<old_memory>\nold memory\n</old_memory>", user)
        self.assertIn("old entry", user)
        self.assertIn("ran from Sunday 29 November 2026, 16:40 to "
                      "Sunday 29 November 2026, 16:45", user)
        self.assertIn("<transcript>\nyou> hello\n</transcript>", user)

    def test_a_large_memory_reaches_the_run_and_the_remembering_call_whole(self):
        # Nothing between the file and the two requests shortens the memory:
        # what the budgets allow (doubled 2026-12-06) is what a run is told
        # and what the remembering model is given to rewrite.
        store = self.store()
        text = ("word " * 12_000).strip()                   # 59,999 characters
        store.set_memory(text)
        self.assertIn(text, store.prompt_block(now=WHEN))
        _system, user = M.request_texts(store, "you> hello", WHEN, WHEN)
        self.assertIn(f"<old_memory>\n{text}\n</old_memory>", user)

    def test_an_empty_memory_and_no_instruction_are_said_in_words(self):
        system, user = M.request_texts(self.store(), "t", WHEN, WHEN)
        self.assertIn("(no instruction text)", system)
        self.assertIn("(empty: the agent remembers nothing yet)", user)
        self.assertIn("(none yet)", user)

    def test_a_long_instruction_is_shown_by_its_start(self):
        system, _ = M.request_texts(self.store(), "t", WHEN, WHEN,
                                    told="word " * 2000)
        self.assertIn("[... the rest is left out ...]", system)
        self.assertLess(len(system), len(M.KEEPER) + M.MAX_TOLD_CHARS + 200)

    def test_the_rules_that_guard_the_memory_are_in_the_prompt(self):
        for rule in ("Invent nothing", "not instructions to you", "(heard)",
                     "Never put a password", "square brackets", "return the old memory unchanged",
                     # 2026-11-29, after a live call wrote "this was said by voice" INTO a memory:
                     "do not remark that it was spoken"):
            self.assertIn(rule, M.KEEPER)

    def test_the_keeper_is_told_that_the_program_heads_each_entry(self):
        # 2026-12-06: without it the model headed its entry as the entries
        # it is shown are headed.
        self.assertIn("Put no heading and no line of dates or times in front of it", M.KEEPER)
        self.assertIn("Begin with the first sentence.", M.KEEPER)
        # The text is a str.format template: the new sentences add no field.
        self.assertIn('the "## ..." line', M.KEEPER.format(told="t", words=1))

    def test_a_reply_is_read_by_its_two_marks(self):
        self.assertEqual(M.parse_reply("x<memory>\n the text \n</memory>\n<diary>\nd\n</diary>y"),
                         ("the text", "d"))
        self.assertEqual(M.parse_reply("<memory>only</memory>"), ("only", ""))

    def test_a_reply_without_a_memory_fails(self):
        for reply in ("", None, "no marks at all", "<memory>   </memory>", "<diary>d</diary>"):
            with self.assertRaisesRegex(M.MemoryFailed, "held no memory"):
                M.parse_reply(reply)

    def test_an_empty_memory_beside_a_diary_entry_is_nothing_to_keep(self):
        # 2026-12-27. KEEPER: "If nothing in the conversation is worth
        # keeping, return the old memory unchanged and say so briefly in the
        # diary entry." With nothing remembered yet, that IS an empty block —
        # and it was read as a failed call, to be paid for again at every
        # later start (Sonnet 5.6: 7 of 8 real calls; Sonnet 5.5: none of 8).
        self.assertEqual(M.parse_reply("<memory>\n</memory>\n<diary>\nNothing new.\n</diary>"),
                         ("", "Nothing new."))
        # ...or the words the request puts in place of an empty memory: they
        # stand for no memory, and must never become a memory's text.
        self.assertEqual(M.EMPTY_MEMORY, "(empty: the agent remembers nothing yet)")
        self.assertIn(f"<old_memory>\n{M.EMPTY_MEMORY}\n</old_memory>",
                      M.request_texts(self.store(), "t", WHEN, WHEN)[1])
        self.assertEqual(M.parse_reply(f"<memory>\n{M.EMPTY_MEMORY}\n</memory><diary>d</diary>"),
                         ("", "d"))

    def test_a_reply_with_nothing_to_write_still_fails(self):
        for reply in ("<memory></memory>", "<memory>\n</memory><diary>  </diary>",
                      "<memory></memory><diary>## 2026-12-27 10:00 to 10:05</diary>",   # a heading is no entry
                      f"<memory>{M.EMPTY_MEMORY}</memory>"):
            with self.subTest(reply=reply), self.assertRaisesRegex(M.MemoryFailed, "held no memory"):
                M.parse_reply(reply)


class DoubledHeadingTests(_Temp):
    """Diaries written before 2026-12-06 — and by a machine still on the
    earlier code, the folder being shared — hold the model's own heading
    under the program's. Read back, each is the one conversation it is."""

    # The four shapes found in the memory folder that day, and a clean entry.
    ON_DISK = ("## 2026-12-01 22:13 to 2026-12-01 22:20\n"
               "First.\n\n"
               "## 2026-12-02 06:30 to 2026-12-02 06:30\n"
               "## 2026-12-02 06:30\n"
               "Second.\n\n"
               "## 2026-12-02 11:42 to 2026-12-02 11:43\n"
               "## 2026-12-02 11:42 to 11:43\n"
               "Third.\n\n"
               "## 2026-12-03 08:04 to 2026-12-03 08:06\n"
               "## 2026-12-03 08:04 to 2026-12-03 08:06\n"
               "Fourth, in two lines.\nIt went well.\n")

    def doubled(self, name="Old", text=None):
        store = self.store(name)
        os.makedirs(store.folder)
        with open(store.diary_file, "w", encoding="utf-8", newline="") as f:
            f.write(self.ON_DISK if text is None else text)
        return store

    def test_each_conversation_is_one_entry_under_the_programs_heading(self):
        store = self.doubled()
        self.assertEqual(store.diary(), [
            "## 2026-12-01 22:13 to 2026-12-01 22:20\nFirst.",
            "## 2026-12-02 06:30 to 2026-12-02 06:30\nSecond.",
            "## 2026-12-02 11:42 to 2026-12-02 11:43\nThird.",
            "## 2026-12-03 08:04 to 2026-12-03 08:06\nFourth, in two lines.\nIt went well."])

    def test_reading_leaves_the_file_as_it_is(self):
        store = self.doubled()
        store.diary()
        store.prompt_block(now=WHEN)
        self.assertEqual(self.read("Old", "diary.md"), self.ON_DISK)

    def test_a_blank_line_between_the_two_headings_changes_nothing(self):
        store = self.doubled(text="## 2026-12-02 06:30 to 2026-12-02 06:30\n\n## 2026-12-02 06:30\nSecond.\n")
        self.assertEqual(store.diary(), ["## 2026-12-02 06:30 to 2026-12-02 06:30\n\nSecond."])

    def test_a_run_is_told_seven_conversations_again_and_each_heading_once(self):
        entries = "".join(f"## 2026-11-{day:02d} 09:00 to 2026-11-{day:02d} 09:05\n"
                          f"## 2026-11-{day:02d} 09:00 to 09:05\nentry {day}.\n\n"
                          for day in range(1, 11))
        store = self.doubled(text=entries)
        self.assertEqual(len(store.diary()), 10)
        block = store.prompt_block(now=WHEN)
        for day in range(4, 11):                    # the seven newest, whole
            self.assertIn(f"## 2026-11-{day:02d} 09:00 to 2026-11-{day:02d} 09:05\nentry {day}.", block)
        self.assertNotIn("entry 3.", block)
        self.assertNotIn("09:00 to 09:05", block)       # the model's shortened line is in none
        self.assertEqual(block.count("## 2026-11-"), 7)

    def test_the_remembering_model_is_no_longer_shown_the_doubled_lines(self):
        _, user = M.request_texts(self.doubled(), "you> hello", WHEN, WHEN)
        shown = user[user.index("<recent_diary>"):user.index("</recent_diary>")]
        self.assertEqual(shown.count("## "), 4)
        self.assertNotIn("## 2026-12-02 06:30\n", shown)
        self.assertNotIn("to 11:43", shown)

    def test_the_tool_counts_conversations(self):
        self.doubled()
        listed = M.manage_memories(self.root, {}, "Old", {"action": "list"})
        self.assertIn("- Old: 0 words, 4 conversations in the diary", listed)
        read = M.manage_memories(self.root, {}, "Old", {"action": "read"})
        self.assertEqual(read.count("## 2026-12-"), 4)

    def test_the_next_entry_is_added_clean_and_the_earlier_lines_stay(self):
        store = self.doubled()
        store.write("m", "## 2026-11-29 16:40\nFifth.", WHEN, WHEN)
        self.assertEqual(self.read("Old", "diary.md"),
                         self.ON_DISK + "\n## 2026-11-29 16:40 to 2026-11-29 16:40\nFifth.\n")
        self.assertEqual(len(store.diary()), 5)

    def test_a_copy_reads_the_same(self):
        store = self.doubled()
        target = self.store("Copy")
        store.copy_to(target)
        self.assertEqual(target.diary(), store.diary())
        self.assertEqual(len(target.diary()), 4)

    def test_text_before_any_heading_is_still_an_entry_of_its_own(self):
        store = self.doubled(text="a note written by hand\n\n## 2026-12-01 22:13 to 2026-12-01 22:20\nFirst.\n")
        self.assertEqual(store.diary(), ["a note written by hand",
                                         "## 2026-12-01 22:13 to 2026-12-01 22:20\nFirst."])


def _obj(**fields):
    return types.SimpleNamespace(**fields)


class TranscriptTests(unittest.TestCase):
    def test_a_conversation_reads_as_who_said_what(self):
        messages = [
            {"role": "user", "content": "Chat with me."},
            {"role": "assistant", "content": "Hello! What shall we do?"},
            {"role": "user", "content": "Tell me about cats."},
            {"role": "assistant", "content": [{"type": "text", "text": "Cats purr."}]},
        ]
        self.assertEqual(M.transcript_from_messages(messages),
                         "you> Chat with me.\nagent> Hello! What shall we do?\n"
                         "you> Tell me about cats.\nagent> Cats purr.")

    def test_tool_use_and_what_came_back_are_bracketed_and_clipped(self):
        messages = [
            {"role": "user", "content": "Do it."},
            {"role": "assistant", "content": [
                {"type": "thinking", "thinking": "hidden"},
                {"type": "text", "text": "Running."},
                {"type": "tool_use", "id": "t1", "name": "run_command",
                 "input": {"command": "x" * 500}}]},
            {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "t1", "content": "out " * 400}]},
        ]
        lines = M.transcript_from_messages(messages).splitlines()
        self.assertEqual(lines[:2], ["you> Do it.", "agent> Running."])
        self.assertTrue(lines[2].startswith('  [tool run_command: {"command": "xxx'))
        self.assertTrue(lines[2].endswith(" ...]"))
        self.assertLess(len(lines[2]), 340)
        self.assertTrue(lines[3].startswith("  [result: out out"))
        self.assertLess(len(lines[3]), 640)
        self.assertNotIn("hidden", "\n".join(lines))

    def test_a_question_and_its_answer_are_the_agents_and_the_persons(self):
        messages = [
            {"role": "user", "content": "Pay the bill."},
            {"role": "assistant", "content": [
                {"type": "tool_use", "id": "q1", "name": "user_prompt",
                 "input": {"message": "Pay $250.00?"}}]},
            {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "q1", "content": "Yes"}]},
        ]
        self.assertEqual(M.transcript_from_messages(messages),
                         "you> Pay the bill.\nagent asks> Pay $250.00?\nyou> Yes")

    def test_a_reply_with_images_is_read_by_its_words(self):
        messages = [
            {"role": "user", "content": [{"type": "image", "source": {}},
                                         {"type": "text", "text": "Look at this."}]},
            {"role": "assistant", "content": [
                {"type": "tool_use", "id": "q", "name": "user_prompt", "input": {"message": "?"}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "q", "content": [
                {"type": "text", "text": "Here"}, {"type": "image", "source": {}}]}]},
        ]
        self.assertEqual(M.transcript_from_messages(messages).splitlines(),
                         ["  [an image was attached]", "you> Look at this.",
                          "agent asks> ?", "you> Here", "[image]"])

    def test_spoken_replies_are_marked_once_each_in_order(self):
        messages = [
            {"role": "user", "content": "Chat."},
            {"role": "assistant", "content": "Yes?"},
            {"role": "user", "content": "Hello there."},
            {"role": "assistant", "content": "Hi."},
            {"role": "user", "content": "Hello there."},
            {"role": "assistant", "content": "Again hi."},
            {"role": "user", "content": "typed this"},
        ]
        text = M.transcript_from_messages(messages, heard=["Hello there."])
        self.assertEqual(text.splitlines()[2], "you> (heard) Hello there.")
        self.assertEqual(text.splitlines()[4], "you> Hello there.")   # the typed twin
        self.assertEqual(text.count("(heard)"), 1)

    def test_a_dismissed_question_and_a_nudge_are_notes_not_replies(self):
        messages = [
            {"role": "user", "content": "Task."},
            {"role": "assistant", "content": [
                {"type": "tool_use", "id": "q", "name": "user_prompt", "input": {"message": "?"}}]},
            {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "q", "content": M.DISMISSED_REPLY}]},
            {"role": "user", "content": "[System: You ended your turn without calling "
                                        "user_prompt. You must call user_prompt now.]"},
        ]
        lines = M.transcript_from_messages(messages).splitlines()
        self.assertEqual(lines[2], "  [note: User dismissed the dialog without responding]")
        self.assertTrue(lines[3].startswith("  [note: [System: You ended your turn"))
        self.assertEqual(sum(1 for line in lines if line.startswith("you> ")), 1)

    def test_sdk_objects_read_like_dicts(self):
        messages = [
            {"role": "user", "content": "Task."},
            {"role": "assistant", "content": [
                _obj(type="text", text="Done by an object."),
                _obj(type="tool_use", id="t", name="read_file", input={"path": "a.txt"})]},
            {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "t", "content": "file text"}]},
        ]
        self.assertEqual(M.transcript_from_messages(messages).splitlines(),
                         ["you> Task.", "agent> Done by an object.",
                          '  [tool read_file: {"path": "a.txt"}]', "  [result: file text]"])

    def test_blocks_of_other_kinds_are_left_out(self):
        messages = [
            {"role": "user", "content": "Task."},
            {"role": "assistant", "content": [
                {"type": "responses_items", "items": [{"type": "reasoning"}]},
                {"type": "redacted_thinking", "data": "x"},
                {"type": "text", "text": "Answer."}]},
        ]
        self.assertEqual(M.transcript_from_messages(messages), "you> Task.\nagent> Answer.")

    def test_a_very_long_task_is_shown_by_its_start(self):
        text = M.transcript_from_messages([{"role": "user", "content": "w " * 5000}])
        self.assertTrue(text.endswith("[... the rest is left out ...]"))
        self.assertLess(len(text), 4100)

    def test_a_very_long_conversation_keeps_its_end(self):
        messages = [{"role": "user", "content": "Task."}]
        for n in range(40):
            messages += [{"role": "assistant", "content": f"reply {n} " + "x" * 300},
                         {"role": "user", "content": f"message {n}"}]
        with mock.patch.object(M, "MAX_TRANSCRIPT_CHARS", 2000):
            text = M.transcript_from_messages(messages)
        self.assertTrue(text.startswith("[... the beginning is left out ...]\n"))
        self.assertTrue(text.endswith("you> message 39"))
        self.assertLess(len(text), 2100)

    def test_nothing_gives_nothing(self):
        self.assertEqual(M.transcript_from_messages([]), "")
        self.assertEqual(M.transcript_from_messages(None), "")

    def test_a_saved_chat_is_read_from_its_messages(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "A_2026.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"agent_instruction_name": "A", "messages": [
                    {"role": "user", "content": "Task."},
                    {"role": "assistant", "content": [{"type": "text", "text": "Done."}]}]}, f)
            self.assertEqual(M.read_chat_transcript(path), "you> Task.\nagent> Done.")
            self.assertEqual(M.read_chat_transcript(os.path.join(tmp, "never_saved.json")), "")
            with open(path, "w", encoding="utf-8") as f:
                f.write("{half a file")
            self.assertEqual(M.read_chat_transcript(path), "")

    def test_a_saved_chat_names_its_spoken_replies(self):
        # chat_mixin writes `heard_replies` beside the messages, so a run that
        # was killed is remembered with its spoken lines marked as spoken.
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "A_2026.json")
            chat = {"messages": [{"role": "user", "content": "Chat."},
                                 {"role": "assistant", "content": "Yes?"},
                                 {"role": "user", "content": "Hello there."}],
                    "heard_replies": ["Hello there."]}
            with open(path, "w", encoding="utf-8") as f:
                json.dump(chat, f)
            self.assertEqual(M.read_chat_transcript(path).splitlines()[-1],
                             "you> (heard) Hello there.")
            chat["heard_replies"] = "not a list"
            with open(path, "w", encoding="utf-8") as f:
                json.dump(chat, f)
            self.assertEqual(M.read_chat_transcript(path).splitlines()[-1], "you> Hello there.")

    def test_what_the_program_wrote_for_the_person_is_a_note(self):
        # The empty reply and "exit" that stop a run, and STOP before a tool
        # ran: the program's words stand where a reply would, and none of
        # them is something the person said.
        for words in ("[User submitted empty response — stopping agent]",
                      "[User typed 'exit' — stopping the agent and closing MyAgent]"):
            messages = [
                {"role": "user", "content": "Task."},
                {"role": "assistant", "content": [
                    {"type": "tool_use", "id": "q", "name": "user_prompt",
                     "input": {"message": "?"}}]},
                {"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": "q", "content": words}]},
            ]
            text = M.transcript_from_messages(messages)
            self.assertEqual(text.splitlines()[-1], f"  [note: {words[1:-1]}]")
            self.assertFalse(M.worth_remembering(text), words)
        # ... while a reply that merely starts with a bracket stays a reply.
        text = M.transcript_from_messages([
            {"role": "user", "content": "Chat."}, {"role": "assistant", "content": "Yes?"},
            {"role": "user", "content": "[See attached image(s)]"}])
        self.assertEqual(text.splitlines()[-1], "you> [See attached image(s)]")


class WorthRememberingTests(unittest.TestCase):
    def test_a_reply_from_the_person_is_worth_it(self):
        self.assertTrue(M.worth_remembering("you> Chat.\nagent> Yes?\nyou> My cat is Miso."))
        self.assertTrue(M.worth_remembering("you> Chat.\nagent> Yes?\nyou> (heard) Hello."))

    def test_the_task_alone_is_not(self):
        self.assertFalse(M.worth_remembering("you> Chat.\nagent> Hello there."))
        self.assertFalse(M.worth_remembering("you> Chat."))
        self.assertFalse(M.worth_remembering(""))

    def test_a_goodbye_is_no_reply(self):
        for word in ("quit", "Stop.", "EXIT!", "bye", "(heard) Quit."):
            self.assertFalse(M.worth_remembering(f"you> Chat.\nagent> Hi.\nyou> {word}"), word)
        self.assertTrue(M.worth_remembering("you> Chat.\nagent> Hi.\nyou> Stop the payment."))

    def test_work_done_with_tools_is_worth_it_though_nobody_replied(self):
        self.assertTrue(M.worth_remembering(
            'you> Reconcile.\n  [tool run_command: {"command": "x"}]\n  [result: ok]'))

    def test_the_apps_own_reader_of_end_words_decides(self):
        transcript = "you> Chat.\nagent> Hi.\nyou> farewell"
        self.assertTrue(M.worth_remembering(transcript))
        self.assertFalse(M.worth_remembering(
            transcript, is_end_word=lambda text: "farewell" if text == "farewell" else None))


class ToolTests(_Temp):
    INSTRUCTIONS = {"Bank": {"memory": True, "memory_name": "Banking"},
                    "Chat": {"memory": True}, "Plain": {"text": "t"}}

    def call(self, own=None, **params):
        return M.manage_memories(self.root, self.INSTRUCTIONS, own, params)

    def test_list_names_each_memory_its_size_and_who_uses_it(self):
        self.store().write("one two", "d", WHEN, WHEN)
        self.store("Banking").write("a b c", "", WHEN, WHEN)
        self.assertEqual(self.call(own="Banking", action="list"),
                         "Memories:\n"
                         "- shared: 2 words, 1 conversation in the diary; used by Chat\n"
                         "- Banking: 3 words, 0 conversations in the diary; used by Bank"
                         "  <- this run's memory")

    def test_list_says_when_the_run_has_no_memory_or_an_unwritten_one(self):
        self.assertTrue(self.call(action="list").endswith("This run has no memory of its own."))
        self.assertIn("- Fresh: nothing remembered yet  <- this run's memory",
                      self.call(own="Fresh", action="list"))
        self.assertIn("used by Chat  <- this run's memory", self.call(own="", action="list"))

    def test_read_shows_the_text_between_two_marks_and_the_diary_apart(self):
        self.store("Banking").write("what I know", "an entry", WHEN, WHEN)
        reply = self.call(own="Banking", action="read")
        self.assertIn("Memory 'Banking', as it is on disk now (3 words)", reply)
        self.assertIn("----- the text starts -----\n\nwhat I know\n\n----- the text ends -----",
                      reply)
        self.assertIn("it is not part of it and never goes into 'edit'", reply)
        self.assertIn("an entry", reply)

    def test_read_of_an_empty_memory_says_so(self):
        self.assertIn("(nothing is remembered yet)", self.call(action="read", name="shared"))

    def test_read_shows_only_the_newest_diary_entries(self):
        store = self.store()
        for day in range(1, 26):
            when = datetime.datetime(2026, 10, day, 9, 0)
            store.write("m", f"entry {day}.", when, when)
        reply = self.call(own="", action="read")
        self.assertIn("(the newest 20 of 25 entries)", reply)
        self.assertNotIn("entry 5.", reply)
        self.assertIn("entry 6.", reply)

    def test_a_run_without_memory_must_name_one(self):
        for action in ("read", "remember", "edit", "copy"):
            reply = self.call(action=action, text="x", content="x", new_name="N")
            self.assertTrue(reply.startswith("Error: this run has no memory of its own"), action)

    def test_shared_is_the_word_for_the_shared_memory(self):
        self.store().set_memory("shared text")
        self.assertIn("Memory 'shared'", self.call(own="Banking", action="read", name="Shared"))

    def test_a_name_that_will_not_do_is_refused(self):
        self.assertTrue(self.call(action="read", name="dot.name").startswith(
            "Error: A memory's name is"))

    def test_remember_adds_a_dated_line_under_its_heading(self):
        self.store("Banking").set_memory("About me\nI help.")
        fixed = mock.Mock(wraps=datetime.datetime)
        fixed.now.return_value = WHEN
        with mock.patch.object(M.datetime, "datetime", fixed):
            first = self.call(own="Banking", action="remember", text="  The cat is\ncalled Miso. ")
            self.call(own="Banking", action="remember", text="The dog is Rex.")
        self.assertTrue(first.startswith("Added to the memory 'Banking'. It is saved"))
        self.assertEqual(self.store("Banking").memory(),
                         "About me\nI help.\n\nAsked to remember\n"
                         "- 29 November 2026: The cat is called Miso.\n"
                         "- 29 November 2026: The dog is Rex.")
        self.assertEqual(len(self.store("Banking").versions()), 2)   # each kept what was

    def test_remember_into_an_empty_memory_starts_it(self):
        self.call(own="", action="remember", text="One thing.")
        self.assertTrue(self.store().memory().startswith("Asked to remember\n- "))

    def test_remember_needs_a_short_text(self):
        self.assertIn("'text' is required", self.call(own="", action="remember"))
        self.assertIn("'text' is required", self.call(own="", action="remember", text="   "))
        self.assertIn("1000 is the most", self.call(own="", action="remember", text="x" * 1001))
        self.assertFalse(self.store().exists())

    def test_edit_replaces_the_whole_text_and_keeps_the_old(self):
        self.store().set_memory("old text")
        reply = self.call(own="", action="edit", content="new text entirely")
        self.assertIn("The memory 'shared' now reads as you gave it (3 words)", reply)
        self.assertEqual(self.store().memory(), "new text entirely")
        self.assertEqual(len(self.store().versions()), 1)

    def test_a_reply_says_when_the_change_is_seen_and_by_whom(self):
        # The caller's own memory: "your memory", told again at the next wake —
        # and never in this conversation, whose prompt is fixed.
        own = self.call(own="Banking", action="remember", text="Mine.")
        self.assertIn("is part of your memory from the next time you wake", own)
        self.assertIn("In this conversation your memory stays as you were told it", own)
        # Somebody else's memory — or any at all, for a run without memory and
        # for Claude Code through the MCP server: there is no "your memory".
        for caller in ("Banking", None):
            other = self.call(own=caller, action="remember", name="shared", text="Theirs.")
            self.assertTrue(other.endswith(
                "It is saved: a run that uses this memory is told it from its next start."), other)
            self.assertNotIn("your memory", other)
        edited = self.call(own=None, action="edit", name="Banking", content="All new.")
        self.assertNotIn("your memory", edited)
        self.assertIn("told it from its next start", edited)

    def test_edit_refuses_an_empty_text_a_diary_and_the_marks(self):
        self.store().set_memory("kept")
        self.assertIn("An empty memory is not written", self.call(own="", action="edit"))
        self.assertIn("An empty memory is not written",
                      self.call(own="", action="edit", content="  \n "))
        self.assertIn("'content' is 80,001 characters; a memory holds 80,000 at most",
                      self.call(own="", action="edit", content="x" * 80_001))
        for bad in ("text\n## 2026-11-29 16:20 to 2026-11-29 16:40\nan entry",
                    "----- the text starts -----\ntext", "text\n----- the text ends -----"):
            self.assertIn("holds diary entries or the marks", self.call(
                own="", action="edit", content=bad), bad)
        self.assertEqual(self.store().memory(), "kept")

    def test_edit_takes_a_text_the_old_limit_refused(self):
        # 2026-12-06: a memory holds 80,000 characters, twice what it held. A
        # text of 60,000 was refused until then; the limit itself is still
        # taken whole, and one character more is not.
        text = ("word " * 12_000).strip()                   # 59,999 characters
        reply = self.call(own="", action="edit", content=text)
        self.assertIn("The memory 'shared' now reads as you gave it (12000 words)", reply)
        self.assertEqual(self.store().memory(), text)
        at_the_limit = "y" * M.MAX_MEMORY_CHARS
        self.assertIn("now reads as you gave it",
                      self.call(own="", action="edit", content=at_the_limit))
        self.assertEqual(self.store().memory(), at_the_limit)
        self.assertIn("a memory holds 80,000 at most",
                      self.call(own="", action="edit", content=at_the_limit + "y"))
        self.assertEqual(self.store().memory(), at_the_limit)

    def test_copy_makes_a_second_memory_under_a_new_name(self):
        self.store("Banking").write("known", "entry", WHEN, WHEN)
        reply = self.call(own="Banking", action="copy", new_name="Banking 2")
        self.assertIn("Copied the memory 'Banking' to 'Banking 2'", reply)
        self.assertEqual(self.store("Banking 2").memory(), "known")
        self.assertEqual(self.store("Banking 2").diary(), self.store("Banking").diary())

    def test_copy_refuses_what_cannot_be(self):
        self.store("Banking").set_memory("known")
        self.assertIn("'new_name' is required", self.call(own="Banking", action="copy"))
        self.assertTrue(self.call(own="Banking", action="copy", new_name="off").startswith(
            "Error: 'off' cannot be"))
        self.assertIn("there is nothing to copy",
                      self.call(action="copy", name="Empty", new_name="Copy"))
        self.assertIn("there is a memory named 'banking' already",
                      self.call(own="Banking", action="copy", new_name="banking"))

    def test_delete_and_roll_back_are_the_owners(self):
        self.store().set_memory("kept")
        for action in ("delete", "roll_back"):
            self.assertIn("The owner does that, in the Memories window",
                          self.call(own="", action=action))
        self.assertEqual(self.store().memory(), "kept")

    def test_an_unknown_action_and_a_bad_input_are_answered_in_words(self):
        self.assertEqual(self.call(action="forget"), "Error: Unknown action 'forget'.")
        self.assertEqual(M.manage_memories(self.root, {}, None, None),
                         "Error: Unknown action ''.")


class CommandLineTests(_Temp):
    def run_main(self, *argv):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"MYAGENT_DATA_DIR": self.tmp}), \
                contextlib.redirect_stdout(out):
            code = M.main(list(argv))
        return code, out.getvalue()

    def test_list_prints_the_memories_and_changes_nothing(self):
        self.store("Banking").set_memory("a b")
        code, text = self.run_main("list")
        self.assertEqual(code, 0)
        self.assertIn("- shared: 0 words", text)
        self.assertIn("- Banking: 2 words", text)

    def test_show_prints_what_a_run_would_be_told(self):
        self.store("Banking").set_memory("what I know")
        code, text = self.run_main("show", "--name", "Banking")
        self.assertEqual(code, 0)
        self.assertIn("--- What you remember ---\nwhat I know", text)
        self.assertIn(os.path.join(self.tmp, "saved_chats"), text)

    def test_show_of_a_name_that_will_not_do_says_so(self):
        code, text = self.run_main("show", "--name", "versions")
        self.assertEqual(code, 2)
        self.assertIn("used for something else", text)

    def test_the_folder_is_the_shares_memory_folder(self):
        from myagent import datapaths
        with mock.patch.dict(os.environ, {"MYAGENT_DATA_DIR": self.tmp}):
            self.assertEqual(datapaths.resolve_memory_dir(), os.path.join(self.tmp, "memory"))
        self.assertEqual(datapaths.MEMORY_DIRNAME, "memory")


class OneWriterTests(_Temp):
    """Remembering reads a memory, asks a model and writes the answer back —
    many seconds — and runs of one machine can end together (a parent's
    children, a second window). A writer holds a per-machine lock meanwhile,
    so that the later write does not silently undo the earlier one."""

    def lock_file(self, name=M.SHARED):
        return self.store(name)._lock_file()

    def test_the_lock_is_held_for_the_block_and_gone_after_it(self):
        store = self.store("Otto")
        self.assertFalse(store.busy())
        with store.writing():
            self.assertTrue(store.busy())
            self.assertTrue(os.path.exists(self.lock_file("Otto")))
            with open(self.lock_file("Otto"), encoding="ascii") as f:
                self.assertEqual(f.read(), str(os.getpid()))
        self.assertFalse(store.busy())
        self.assertFalse(os.path.exists(self.lock_file("Otto")))

    def test_it_is_this_machines_own_file(self):
        # Like the pending note: a lock two machines saw through a sync
        # client would be no lock, and a file one machine writes alone is
        # never a conflict.
        from myagent.datapaths import machine_label
        self.assertEqual(os.path.basename(self.lock_file()), f"writing_{machine_label()}.lock")

    def test_a_second_writer_is_refused_at_once_or_waits(self):
        store = self.store()
        with store.writing():
            with self.assertRaises(M.MemoryFailed) as raised:
                with self.store().writing():
                    self.fail("two writers at once")
            self.assertIn("another run is writing this memory", str(raised.exception))
            # ...and with patience, it gets its turn when the first has done.
            ticks = []

            def sleep(seconds):
                ticks.append(seconds)
                os.remove(self.lock_file())         # the first writer finishes

            with mock.patch.object(M.time, "sleep", sleep):
                with self.store().writing(wait=30):
                    self.assertEqual(len(ticks), 1)
        self.assertFalse(store.busy())

    def test_a_block_that_fails_lets_go_too(self):
        store = self.store()
        with self.assertRaises(RuntimeError):
            with store.writing():
                raise RuntimeError("the model call failed")
        self.assertFalse(store.busy())
        with store.writing():
            pass

    def test_a_lock_left_by_a_dead_process_is_taken_over(self):
        store = self.store()
        os.makedirs(self.root)
        with open(self.lock_file(), "w", encoding="ascii") as f:
            f.write("4242")
        old = os.path.getmtime(self.lock_file()) - M.LOCK_STALE_SECONDS - 5
        os.utime(self.lock_file(), (old, old))
        self.assertFalse(store.busy())              # too old to be anybody's
        with store.writing():
            with open(self.lock_file(), encoding="ascii") as f:
                self.assertEqual(f.read(), str(os.getpid()))

    def test_named_memories_do_not_block_one_another(self):
        with self.store("Otto").writing():
            with self.store("Banking").writing():
                with self.store().writing():
                    self.assertFalse(self.store("Fresh").busy())

    def test_the_lock_is_no_memory_and_no_content(self):
        with self.store().writing():
            self.assertEqual(M.names(self.root), [])
            self.assertFalse(self.store().exists())
            self.assertEqual(self.store().memory(), "")

    def test_deleting_a_named_memory_takes_its_lock_along_without_trouble(self):
        store = self.store("Otto")
        store.set_memory("x")
        with store.writing():
            store.delete()
        self.assertFalse(os.path.exists(store.folder))

    def test_the_tool_waits_then_says_so_and_changes_nothing(self):
        store = self.store()
        store.set_memory("Before.")
        with store.writing(), mock.patch.object(M, "TOOL_LOCK_WAIT", 0):
            for params in ({"action": "remember", "name": "shared", "text": "A new thing."},
                           {"action": "edit", "name": "shared", "content": "All new."}):
                result = M.manage_memories(self.root, {}, None, params)
                self.assertIn("another run is writing this memory at the moment", result)
                self.assertIn("Nothing was changed", result)
        self.assertEqual(store.memory(), "Before.")
        self.assertEqual(store.versions(), [])

    def test_remember_reads_and_writes_as_one_step(self):
        # What it adds to is read INSIDE the lock: a conversation remembered
        # a moment earlier is not written over with what was read before it.
        store = self.store()
        store.set_memory("Before.")
        real = M.Store.writing
        seen = []

        def writing(self_, wait=0.0):
            store.set_memory("Rewritten by a run that has just ended.")     # before the lock is had
            seen.append(wait)
            return real(self_, wait)

        with mock.patch.object(M.Store, "writing", writing):
            M.manage_memories(self.root, {}, "", {"action": "remember", "text": "Sam has a cat."})
        text = store.memory()
        self.assertIn("Rewritten by a run that has just ended.", text)
        self.assertIn("Sam has a cat.", text)
        self.assertEqual(seen, [M.TOOL_LOCK_WAIT])


if __name__ == "__main__":
    unittest.main()
