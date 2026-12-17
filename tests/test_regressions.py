"""End-to-end regressions with disposable working folders."""

import csv
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from aegis_analysis import analyze
from aegis_core import JOURNAL, execute_plan, recovery_sessions, undo
from aegis_report import write_report


class OrganizerRegressions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "Downloads"
        self.root.mkdir()
        env = patch.dict(
            os.environ, {"AEGIS_DATA_DIR": str(self.root.parent / "settings")}
        )
        env.start()
        self.addCleanup(env.stop)

    def files(self, *names):
        for name in names:
            (self.root / name).write_text(name, encoding="utf-8")
        return analyze(self.root, strategy="File type")[0]

    def test_mixed_mode_rechecks_inclusion_after_category_changes(self):
        (self.root / "Documents").mkdir()
        (self.root / "Documents/CV.pdf").write_bytes(b"existing")
        (self.root / "CV.pdf").write_bytes(b"new")
        plan, _ = analyze(self.root, task="Files & folders")
        self.assertEqual(plan[0]["dest_folder"], "Resumes")
        self.assertTrue(plan[0]["included"])
        self.assertEqual(plan[0]["status"], "Will Move")

    def test_custom_category_does_not_hide_other_unicode_names(self):
        (self.root / ".aegis-categories.json").write_text('["工作"]', encoding="utf-8")
        for name in ("工作", "旅行"):
            (self.root / name).mkdir()
        plan, _ = analyze(self.root, task="Folders only")
        self.assertEqual([p["record"].name for p in plan], ["旅行"])
        self.assertFalse(plan[0]["included"])

    def test_non_journal_is_never_removed_by_undo(self):
        path = self.root / "notes.txt"
        path.write_text("unfinished notes")
        with self.assertRaises(ValueError):
            undo(self.root, path)
        self.assertEqual(path.read_text(), "unfinished notes")

    def test_invalid_first_record_is_preserved(self):
        path = self.root / JOURNAL
        path.write_text("damaged")
        with self.assertRaises(ValueError):
            undo(self.root)
        self.assertEqual(path.read_text(), "damaged")

    def test_damaged_categories_block_folder_planning(self):
        path = self.root / ".aegis-categories.json"
        for data in ("{", "{}", '["../outside"]', "[null]"):
            with self.subTest(data=data), self.assertRaises(ValueError):
                path.write_text(data)
                analyze(self.root, task="Folders only")

    def test_report_cannot_replace_source_or_destination(self):
        plan = self.files("report.csv")
        record = plan[0]["record"]
        for path in (
            record.path,
            self.root / plan[0]["dest_folder"] / record.name,
            self.root / JOURNAL,
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                write_report(self.root, plan, path, str)
        self.assertEqual(record.path.read_text(), "report.csv")

    def test_report_cannot_change_nested_folder_inventory(self):
        folder = self.root / "CV January"
        folder.mkdir()
        plan, _ = analyze(self.root, task="Folders only")
        with self.assertRaises(ValueError):
            write_report(self.root, plan, folder / "new.csv", str)
        self.assertEqual(list(folder.iterdir()), [])

    def test_failed_report_write_keeps_existing_data(self):
        plan = self.files("one.txt")
        path = self.root / "previous.csv"
        path.write_bytes(b"original")
        with self.assertRaises(OSError):
            write_report(
                self.root,
                plan,
                path,
                unittest.mock.Mock(side_effect=OSError("disk failure")),
            )
        self.assertEqual(path.read_bytes(), b"original")
        self.assertEqual(list(self.root.glob(".aegis-*")), [])

    def test_report_handles_unicode_and_spreadsheet_formulas(self):
        plan = self.files("=工作.txt")
        path = self.root / "new.csv"
        write_report(self.root, plan, path, lambda item: item["status"])
        with path.open(encoding="utf-8-sig", newline="") as stream:
            row = next(csv.DictReader(stream))
        self.assertEqual(row["Item"], "'=工作.txt")
        self.assertEqual(row["Status"], "Will Move")

    def test_archive_ignores_unrelated_files(self):
        archive = self.root / ".aegis-history"
        archive.mkdir()
        (archive / "report.jsonl").write_text("[]")
        self.assertEqual(recovery_sessions(self.root), [])

    def test_settings_directory_is_never_a_target(self):
        settings = self.root.parent / "settings"
        settings.mkdir()
        with self.assertRaises(ValueError):
            analyze(settings)

    def test_download_metadata_uses_only_hostname(self):
        file = self.root / "sample.txt"
        file.write_text("sample")
        from aegis_analysis import FileRecord
        from unittest.mock import mock_open

        with patch(
            "builtins.open",
            mock_open(
                read_data="HostUrl=https://user:pass@www.example.com:8443/asset?q=123\n"
            ),
        ):
            self.assertEqual(FileRecord(file).domain, "example.com")

    @unittest.skipUnless(os.name == "nt", "Windows no-overwrite rename")
    def test_no_move_keeps_previous_latest_session(self):
        execute_plan(self.root, self.files("first.txt"))
        previous = (self.root / JOURNAL).read_bytes()
        plan = self.files("second.txt")
        (self.root / "second.txt").write_bytes(b"changed after preview")
        self.assertEqual(execute_plan(self.root, plan)[0], 0)
        self.assertEqual((self.root / JOURNAL).read_bytes(), previous)
        self.assertEqual(undo(self.root), (1, []))

    @unittest.skipUnless(os.name == "nt", "Windows no-overwrite rename")
    def test_invalid_earlier_record_blocks_entire_restore(self):
        execute_plan(self.root, self.files("one.txt", "two.txt"))
        journal = self.root / JOURNAL
        records = [json.loads(line) for line in journal.read_text().splitlines()]
        records[0]["original"] = str(self.root / "wrong.txt")
        journal.write_text("".join(json.dumps(r) + "\n" for r in records))
        with self.assertRaises(ValueError):
            undo(self.root)
        self.assertTrue(journal.exists())
        self.assertEqual(len(list((self.root / "Documents").iterdir())), 2)

    @unittest.skipUnless(os.name == "nt", "Windows no-overwrite rename")
    def test_torn_write_stops_further_moves_and_prior_work_can_be_undone(self):
        from aegis_core import append_record

        plan = self.files("one.txt", "two.txt", "three.txt")

        def fail_second(stream, record):
            if stream.tell():
                stream.write('{"original":')
                raise OSError("simulated write failure")
            append_record(stream, record)

        with patch("aegis_core.append_record", side_effect=fail_second):
            with self.assertRaises(OSError):
                execute_plan(self.root, plan)
        self.assertEqual(len(list(self.root.glob("*.txt"))), 2)
        self.assertEqual(undo(self.root), (1, []))
        self.assertEqual(len(list(self.root.glob("*.txt"))), 3)

    @unittest.skipUnless(os.name == "nt", "Windows no-overwrite rename")
    def test_unchanged_category_list_when_folder_move_is_skipped(self):
        folder = self.root / "CV 2025"
        folder.mkdir()
        plan, _ = analyze(self.root, task="Folders only")
        (folder / "changed").write_bytes(b"x")
        self.assertEqual(execute_plan(self.root, plan)[0], 0)
        self.assertFalse((self.root / ".aegis-categories.json").exists())
