import errno
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app
import file_ops
import rename_ops


class FileSafetyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.paths = [self.base / f"{name}.txt" for name in "abc"]
        for path in self.paths:
            path.write_text(path.stem, encoding="utf-8")

    def test_swap_and_case_only(self):
        a, b, _ = self.paths
        rename_ops.execute_renames([("a", a, b), ("b", b, a)])
        self.assertEqual(a.read_text(), "b")
        self.assertEqual(b.read_text(), "a")
        rename_ops.execute_renames([("a", a, a.with_name("A.txt"))])
        self.assertIn("A.txt", [p.name for p in self.base.iterdir()])

    def test_failure_after_swap_restores_all_originals(self):
        a, b, c = self.paths
        destination = self.base / "last.txt"
        real_move = rename_ops.move_no_replace

        def fail_last(source, target):
            if target == destination:
                raise PermissionError("injected final rename failure")
            real_move(source, target)

        with patch.object(rename_ops, "move_no_replace", side_effect=fail_last):
            with self.assertRaises(rename_ops.RenameFailure) as caught:
                rename_ops.execute_renames([("a", a, b), ("b", b, a), ("c", c, destination)])
        self.assertEqual(caught.exception.recovery_errors, [])
        for path in self.paths:
            self.assertEqual(path.read_text(), path.stem)
        self.assertEqual(len(list(self.base.iterdir())), 3)

    def test_recovery_conflict_is_reported_and_content_preserved(self):
        a, _, _ = self.paths
        target = self.base / "target.txt"
        real_move = rename_ops.move_no_replace

        def conflict(source, destination):
            if destination == target:
                a.write_text("external")
                raise PermissionError("injected")
            real_move(source, destination)

        with patch.object(rename_ops, "move_no_replace", side_effect=conflict):
            with self.assertRaises(rename_ops.RenameFailure) as caught:
                rename_ops.execute_renames([("a", a, target)])
        self.assertTrue(caught.exception.recovery_errors)
        self.assertEqual(a.read_text(), "external")
        self.assertEqual(caught.exception.locations["a"].read_text(), "a")

    def test_copy_and_move_never_overwrite(self):
        a, b, _ = self.paths
        for move in (False, True):
            with self.assertRaises(FileExistsError):
                file_ops.transfer_file(a, b, move=move)
            self.assertEqual(a.read_text(), "a")
            self.assertEqual(b.read_text(), "b")

    def test_failed_cross_volume_copy_retains_source_and_cleans_partial(self):
        target = self.base / "new.txt"
        with patch.object(file_ops, "move_no_replace", side_effect=OSError(errno.EXDEV, "cross volume")):
            with patch.object(file_ops.shutil, "copyfileobj", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    file_ops.transfer_file(self.paths[0], target, move=True)
        self.assertFalse(target.exists())
        self.assertEqual(self.paths[0].read_text(), "a")

    def test_cross_volume_move(self):
        target = self.base / "new.txt"
        with patch.object(file_ops, "move_no_replace", side_effect=OSError(errno.EXDEV, "cross volume")):
            file_ops.transfer_file(self.paths[0], target, move=True)
        self.assertEqual(target.read_text(), "a")
        self.assertFalse(self.paths[0].exists())


class AppTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = app.TkinterDnD.Tk() if app.TkinterDnD else app.tk.Tk()
        self.root.withdraw()
        self.ui = app.EasyRenameApp(self.root)
        self.addCleanup(self.ui._close_window)
        self.paths = [self.base / "First.txt", self.base / "Second.txt"]
        for path in self.paths:
            path.write_text(path.stem)
        self.ui._add_paths([str(p) for p in self.paths], "test")
        self.rows = list(self.ui.items)
        self.root.update()

    def test_same_selection_event_preserves_input(self):
        self.ui.name_var.set("edited")
        self.ui.on_selection_changed(None)
        self.assertEqual(self.ui.name_var.get(), "edited")

    def test_pending_selection_does_not_write_to_wrong_row(self):
        self.ui.name_var.set("edited")
        self.ui.tree.selection_set(self.rows[1])
        self.ui._commit_active_name()
        self.root.update()
        self.assertEqual(self.ui.items[self.rows[0]].new_stem, "edited")
        self.assertEqual(self.ui.items[self.rows[1]].new_stem, "Second")

    def test_translation_preserves_live_edits(self):
        self.ui.translation_snapshot = {
            row: (item.source_path, item.new_stem) for row, item in self.ui.items.items()
        }
        self.ui.name_var.set("manual edit")
        self.ui._finish_translation({row: "translated" for row in self.rows}, 0, None)
        self.assertEqual(self.ui.name_var.get(), "manual edit")
        self.assertEqual(self.ui.items[self.rows[1]].new_stem, "translated")

    def test_validation_reserved_control_and_missing_source(self):
        for name in ("CON.backup", "bad\x00name", "bad\x01name", "bad."):
            self.ui.items[self.rows[0]].new_stem = name
            _, errors = self.ui._build_plan()
            self.assertTrue(errors, repr(name))
        self.ui.items[self.rows[0]].new_stem = "valid"
        self.paths[0].unlink()
        self.assertTrue(self.ui._build_plan()[1])

    def test_case_only_rename_through_gui(self):
        self.ui.name_var.set("FIRST")
        with patch.object(app.messagebox, "askyesno", return_value=True):
            self.ui.rename_files()
        self.assertIn("FIRST.txt", [p.name for p in self.base.iterdir()])

    def test_game_search_rejects_unrelated_and_ambiguous_games(self):
        unrelated = {"title": "Some Other Game", "description": "2005 video game"}
        self.assertIsNone(self.ui._pick_best_game_page("First", [unrelated]))
        matches = [{"title": f"First ({year} video game)", "description": "video game"} for year in (1990, 2020)]
        self.assertIsNone(self.ui._pick_best_game_page("First", matches))
        self.assertEqual(self.ui._pick_best_game_page("First", matches[:1]), matches[0])
        self.assertTrue(self.ui._description_looks_like_game("Japanese visual novel"))
        self.assertFalse(self.ui._description_looks_like_game("Film based on a video game"))
        edition = {"title": "First (Remastered)", "description": "video game"}
        self.assertIsNone(self.ui._pick_best_game_page("First", [edition]))

    def test_english_japanese_page_does_not_replace_original_spelling(self):
        page = {"description": "video game", "langlinks": [{"title": "FIRST"}]}
        match = self.ui._build_game_title_match("First", page)
        self.assertTrue(match.is_game)
        self.assertIsNone(match.japanese_title)

    def test_resource_path_ignores_working_directory(self):
        with patch.object(os, "getcwd", return_value=str(self.base)):
            self.assertEqual(Path(app.resource_path("EasyRename.png")).parent, Path(app.__file__).parent)


if __name__ == "__main__":
    unittest.main()
