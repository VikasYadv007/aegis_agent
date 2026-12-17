import json
import os
from datetime import datetime
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from PIL import Image

from aegis_analysis import analyze
from aegis_core import JOURNAL, execute_plan, undo, fingerprint, folder_lock
from aegis_plans import (
    apply_rules,
    matches,
    normalize_rules,
    save_plan,
    resume_plan,
    plan_path,
    plan_options,
    root_id,
)
from aegis_preview import preview
from aegis_watch import Monitor


class RoadmapTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "Workspace"
        self.root.mkdir()
        env = patch.dict(
            os.environ, {"AEGIS_DATA_DIR": str(self.root.parent / "settings")}
        )
        env.start()
        self.addCleanup(env.stop)
        self.path = self.root / "Report 1.txt"
        self.path.write_bytes(b"x" * 1024)
        self.rules = [dict(extension="TXT", pattern="report*", folder="Reports")]
        self.opts = plan_options(
            "Files only", "File type", "", True, "Reports", self.rules
        )

    def plan(self):
        plan, _ = analyze(self.root, strategy="File type")
        apply_rules(self.root, plan, self.rules)
        return plan

    def save(self):
        save_plan(self.root, self.plan(), self.opts, root_id(self.root))

    def test_rule_ranges_and_pattern(self):
        record = self.plan()[0]["record"]
        day = datetime.fromtimestamp(record.time).date().isoformat()
        r = dict(self.rules[0], after=day, before=day, minimum="1", maximum="1")
        self.assertTrue(matches(record, normalize_rules([r])[0]))
        self.assertFalse(
            matches(record, normalize_rules([dict(r, minimum="2", maximum="")])[0])
        )
        self.assertFalse(
            matches(
                record, normalize_rules([dict(r, after="2100-01-01", before="")])[0]
            )
        )

    def test_invalid_rules(self):
        for rule in (
            dict(folder="all"),
            dict(folder="../escape", pattern="*"),
            dict(folder="ok", minimum="-2"),
            dict(folder="ok", after="2025-02-30"),
            dict(folder="ok", minimum="2", maximum="1"),
        ):
            with self.subTest(rule=rule), self.assertRaises(ValueError):
                normalize_rules([rule])
        with self.assertRaises(ValueError):
            normalize_rules(self.rules * 2)

    def test_overlap_priority_and_review(self):
        self.rules.append(dict(pattern="*", folder="Other"))
        item = self.plan()[0]
        self.assertEqual(item["dest_folder"], "Reports")
        self.assertFalse(item["included"])
        self.rules.reverse()
        self.assertEqual(self.plan()[0]["dest_folder"], "Other")

    def test_duplicates_take_priority(self):
        (self.root / "Report 2.txt").write_bytes(self.path.read_bytes())
        plan = self.plan()
        self.assertEqual(
            {i["dest_folder"] for i in plan}, {"Reports", "Review - Duplicates"}
        )

    def test_rules_respect_conflicts(self):
        (self.root / "Reports").mkdir()
        (self.root / "Reports" / self.path.name).write_bytes(b"old")
        self.assertEqual(self.plan()[0]["status"], "Conflict")

    def test_saved_changes_and_snapshot(self):
        plan = self.plan()
        plan[0].update(included=False, dest_folder="Custom")
        save_plan(self.root, plan, self.opts, root_id(self.root))
        restored, settings, identity = resume_plan(self.root)
        self.assertEqual(settings, self.opts)
        self.assertFalse(restored[0]["included"])
        self.assertEqual(restored[0]["dest_folder"], "Custom")
        self.assertTrue(self.path.exists())

    def test_saved_inventory_invalidated(self):
        self.save()
        (self.root / "other.txt").write_text("new")
        with self.assertRaises(ValueError):
            resume_plan(self.root)

    def test_saved_source_invalidated(self):
        self.save()
        self.path.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            resume_plan(self.root)

    def test_saved_destination_invalidated(self):
        self.save()
        (self.root / "Reports").mkdir()
        (self.root / "Reports" / self.path.name).write_bytes(b"old")
        with self.assertRaises(ValueError):
            resume_plan(self.root)

    def test_replaced_root(self):
        self.save()
        self.root.rename(self.root.parent / "old")
        self.root.mkdir()
        with self.assertRaisesRegex(ValueError, "different folder"):
            resume_plan(self.root)

    def test_changed_nested_inventory(self):
        folder = self.root / "CV Jan"
        folder.mkdir()
        (folder / "cv.txt").write_bytes(b"old")
        plan, _ = analyze(self.root, task="Folders only")
        save_plan(
            self.root, plan, dict(self.opts, task="Folders only"), root_id(self.root)
        )
        (folder / "cv.txt").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            resume_plan(self.root)

    def test_damaged_plan(self):
        self.save()
        path = plan_path(self.root)
        data = json.loads(path.read_text())
        data["items"][self.path.name]["folder"] = "../other"
        path.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            resume_plan(self.root)

    def mutate(self, path):
        stat = path.stat()
        path.write_bytes(b"y" * stat.st_size)
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))

    def test_hash_catches_same_metadata_edit(self):
        self.assertEqual(execute_plan(self.root, self.plan(), verify=True), (1, []))
        moved = self.root / "Reports" / self.path.name
        self.mutate(moved)
        count, errors = undo(self.root)
        self.assertEqual(count, 0)
        self.assertIn("contents changed", errors[0])
        self.assertTrue(moved.exists())

    def test_nested_hash_catches_same_metadata_edit(self):
        folder = self.root / "CV 2026"
        folder.mkdir()
        (folder / "child.txt").write_bytes(b"abc")
        plan, _ = analyze(self.root, task="Folders only")
        self.assertEqual(execute_plan(self.root, plan, verify=True), (1, []))
        self.mutate(self.root / "Resumes" / folder.name / "child.txt")
        self.assertEqual(undo(self.root)[0], 0)

    def test_restore_markers_survive_retry(self):
        (self.root / "extra.txt").write_text("other")
        execute_plan(self.root, self.plan(), verify=True)
        event = threading.Event()
        self.assertEqual(
            undo(self.root, progress=lambda *_: event.set(), cancel=event), (1, [])
        )
        journal = self.root / JOURNAL
        self.assertIn("restored", json.loads(journal.read_text().splitlines()[-1]))
        next(self.root.glob("*.txt")).write_bytes(b"changed after restore")
        with journal.open("a") as stream:
            stream.write('{"restor')
        self.assertEqual(undo(self.root), (1, []))
        self.assertFalse(journal.exists())

    def test_folder_lock(self):
        with folder_lock(self.root):
            with self.assertRaises(OSError):
                execute_plan(self.root, self.plan())
        self.assertEqual(execute_plan(self.root, self.plan()), (1, []))
        self.assertFalse((self.root / ".aegis-lock").exists())

    def test_watcher_ignores_partial_and_in_use_files(self):
        monitor = Monitor(self.root, ".ignore")
        self.assertEqual(monitor.poll(), [])
        (self.root / "temp.crdownload").write_text("abc")
        (self.root / "test.ignore").write_text("xxx")
        new = self.root / "ready.txt"
        with new.open("wb") as writer:
            writer.write(b"part")
            writer.flush()
            for _ in range(4):
                self.assertEqual(monitor.poll(), [])
            writer.write(b"more")
        self.assertEqual(monitor.poll(), [])
        self.assertEqual(monitor.poll(), [])
        self.assertEqual(monitor.poll(), [new.name])
        self.assertEqual(monitor.poll(), [])
        self.assertTrue(new.exists())

    def test_preview_text_and_limits(self):
        self.path.write_bytes(b"A" * 25000)
        text = preview(self.path, fingerprint(self.path))
        self.assertLess(len(text), 17000)
        self.assertIn("16 KiB", text)

    def test_preview_image_and_pdf(self):
        for ext in ("png", "pdf"):
            with self.subTest(ext=ext):
                path = self.root / f"sample.{ext}"
                Image.new("RGB", (1200, 900), "green").save(path)
                result = preview(path, fingerprint(path))
                self.assertIsInstance(result, Image.Image)
                self.assertLessEqual(result.width, 720)
                self.assertLessEqual(result.height, 480)

    def test_bad_previews(self):
        for name in ("unknown.exe", "damaged.png", "invalid.pdf"):
            path = self.root / name
            path.write_bytes(b"invalid")
            with self.assertRaises(ValueError):
                preview(path, fingerprint(path))
        with self.assertRaises(ValueError):
            preview(self.path, fingerprint(self.path), timeout=0)
