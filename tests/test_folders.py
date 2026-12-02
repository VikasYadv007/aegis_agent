import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from aegis_analysis import analyze, AnalysisCancelled
from aegis_core import execute_plan, undo, JOURNAL, folder_snapshot
from aegis_folders import topic


class FolderOrganizationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "Downloads"
        self.root.mkdir()
        self.env = patch.dict(
            os.environ, {"AEGIS_DATA_DIR": str(Path(self.temp.name) / "settings")}
        )
        self.env.start()
        self.addCleanup(self.env.stop)

    def folder(self, name, child="nested/file.txt"):
        path = self.root / name
        file = path / child
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("original content", encoding="utf-8")
        return path

    def plan(self, task="Folders only"):
        return analyze(self.root, task=task)

    def test_clear_topics_and_preserved_original_names(self):
        names = [
            "Resumes January 2024",
            "CV March 2025",
            "Google Job Application",
            "Software November",
        ]
        for name in names:
            self.folder(name)
        plan, warnings = self.plan()
        self.assertFalse(warnings)
        self.assertEqual(
            {p["record"].name: p["dest_folder"] for p in plan},
            {
                names[0]: "Resumes",
                names[1]: "Resumes",
                names[2]: "Company Applications",
                names[3]: "Software",
            },
        )
        self.assertTrue(all(p["included"] for p in plan))
        self.assertTrue(all((self.root / name).exists() for name in names))

    def test_files_only_leaves_folders_out(self):
        self.folder("Resume 2025")
        (self.root / "resume.pdf").write_text("resume")
        plan, _ = self.plan("Files only")
        self.assertEqual([p["record"].name for p in plan], ["resume.pdf"])

    def test_folders_only_leaves_loose_files_out(self):
        self.folder("Resume 2025")
        (self.root / "resume.pdf").write_text("resume")
        plan, _ = self.plan()
        self.assertEqual([p["record"].name for p in plan], ["Resume 2025"])

    def test_combined_mode_groups_related_loose_files(self):
        self.folder("CV June")
        (self.root / "Vikas_resume.pdf").write_text("resume")
        (self.root / "setup.exe").write_text("inert test file")
        plan, _ = self.plan("Files & folders")
        self.assertEqual(
            {p["record"].name: p["dest_folder"] for p in plan},
            {
                "CV June": "Resumes",
                "Vikas_resume.pdf": "Resumes",
                "setup.exe": "Software",
            },
        )

    def test_unknown_and_mixed_folders_require_review(self):
        self.folder("Miscellaneous", child="resume.pdf")
        (self.root / "Miscellaneous" / "invoice.pdf").write_text("invoice")
        plan, _ = self.plan()
        self.assertFalse(plan[0]["included"])
        self.assertEqual(plan[0]["dest_folder"], "Review - Unclassified")

    def test_content_names_can_identify_undated_parent(self):
        self.folder("January 2025", child="Vikas resume.pdf")
        (self.root / "January 2025" / "Vikas CV.docx").write_text("cv")
        plan, _ = self.plan()
        self.assertEqual(plan[0]["dest_folder"], "Resumes")
        self.assertTrue(plan[0]["included"])

    def test_existing_categories_stay_in_place(self):
        self.folder("Resumes")
        self.folder("Software")
        self.assertEqual(self.plan()[0], [])

    def test_conflicting_folder_never_merges(self):
        self.folder("Resumes June")
        self.folder("Resumes/Resumes June", child="existing.txt")
        plan, _ = self.plan()
        self.assertEqual(plan[0]["status"], "Conflict")
        self.assertFalse(plan[0]["included"])

    def test_exclusion_applies_to_folder_names(self):
        self.folder("Resumes June")
        self.assertEqual(
            analyze(self.root, task="Folders only", exclusions="resumes june")[0], []
        )

    def test_accents_and_word_boundaries(self):
        self.assertEqual(topic("Résumés_2024"), "Resumes")
        self.assertEqual(topic("JobApplications2025"), "Company Applications")
        self.assertIsNone(topic("cvsomething"))
        self.assertEqual(topic("Software Applications"), "Software")
        self.assertIsNone(topic("Resumes and Invoices"))

    def test_cancelled_folder_scan(self):
        self.folder("Resumes June")
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(AnalysisCancelled):
            analyze(self.root, task="Folders only", cancel=cancel)

    @unittest.skipUnless(os.name == "nt", "Windows folder rename semantics")
    def test_folder_move_undo_roundtrip_and_repeated_analysis(self):
        original = self.folder("Resumes June")
        plan, _ = self.plan()
        self.assertEqual(execute_plan(self.root, plan), (1, []))
        moved = self.root / "Resumes" / original.name
        self.assertEqual((moved / "nested/file.txt").read_text(), "original content")
        self.assertEqual(self.plan()[0], [])
        self.assertEqual(undo(self.root), (1, []))
        self.assertEqual((original / "nested/file.txt").read_text(), "original content")

    @unittest.skipUnless(os.name == "nt", "Windows folder rename semantics")
    def test_nested_edit_after_preview_blocks_move(self):
        original = self.folder("Resumes June")
        plan, _ = self.plan()
        (original / "nested/file.txt").write_text("changed nested content")
        count, errors = execute_plan(self.root, plan)
        self.assertEqual(count, 0)
        self.assertEqual(len(errors), 1)
        self.assertTrue(original.exists())

    @unittest.skipUnless(os.name == "nt", "Windows folder rename semantics")
    def test_nested_edit_after_move_blocks_undo_and_keeps_journal(self):
        self.folder("Resumes June")
        execute_plan(self.root, self.plan()[0])
        (self.root / "Resumes/Resumes June/nested/file.txt").write_text("edited later")
        count, errors = undo(self.root)
        self.assertEqual(count, 0)
        self.assertEqual(len(errors), 1)
        self.assertTrue((self.root / JOURNAL).exists())

    def test_folder_cannot_be_its_own_parent(self):
        self.folder("Resumes June")
        plan, _ = self.plan()
        plan[0]["dest_folder"] = "Resumes June"
        with self.assertRaises(ValueError):
            execute_plan(self.root, plan)
        self.assertFalse((self.root / JOURNAL).exists())

    def test_moving_parent_category_in_same_run_is_rejected(self):
        self.folder("Resumes June")
        self.folder("Software June")
        plan, _ = self.plan()
        plan[0]["dest_folder"] = "Software June"
        with self.assertRaises(ValueError):
            execute_plan(self.root, plan)

    @unittest.skipUnless(os.name == "nt", "Windows folder rename semantics")
    def test_existing_empty_category_survives_undo(self):
        (self.root / "Resumes").mkdir()
        self.folder("Resumes June")
        execute_plan(self.root, self.plan()[0])
        self.assertEqual(undo(self.root), (1, []))
        self.assertTrue((self.root / "Resumes").is_dir())

    @unittest.skipUnless(os.name == "nt", "Windows folder rename semantics")
    def test_custom_parent_is_not_nested_on_next_run(self):
        self.folder("Resumes June")
        plan, _ = self.plan()
        plan[0]["dest_folder"] = "Career Documents"
        self.assertEqual(execute_plan(self.root, plan), (1, []))
        self.assertEqual(self.plan()[0], [])
        self.assertEqual(undo(self.root), (1, []))

    def test_link_in_nested_tree_is_rejected(self):
        original = self.folder("Resumes June")
        with patch("pathlib.Path.is_symlink", return_value=True):
            with self.assertRaises(ValueError):
                folder_snapshot(original)
