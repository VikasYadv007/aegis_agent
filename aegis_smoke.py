"""Opt-in packaged integration check, operating exclusively on temporary files."""

import importlib
import json
import os
from pathlib import Path
import tempfile
import time


def run(output):
    output = Path(output).resolve()
    with tempfile.TemporaryDirectory(prefix="aegis-smoke-") as temporary:
        root = Path(temporary)
        os.environ["AEGIS_DATA_DIR"] = str(root / "settings")
        target = root / "sample files"
        target.mkdir()
        samples = {
            "report alpha.txt": b"alpha",
            "report copy.txt": b"alpha",
            "report beta.txt": b"different beta",
            "unicode \u6587\u4ef6.txt": b"unicode",
        }
        for name, content in samples.items():
            (target / name).write_bytes(content)
        from aegis_core import data_dir, save_json

        save_json(data_dir() / "aegis_config.json", {"last_dir": str(target)})
        module = importlib.import_module("aegis_app")
        from google import genai
        from google.genai import types

        with genai.Client(
            api_key="smoke-test-no-network",
            http_options=types.HttpOptions(timeout=30000),
        ) as client:
            assert client.models is not None
        dialogs = []
        module.messagebox.askyesno = lambda *a, **k: True
        module.messagebox.showinfo = lambda *a, **k: dialogs.append(a)
        module.messagebox.showwarning = lambda *a, **k: dialogs.append(a)
        module.messagebox.showerror = lambda *a, **k: (_ for _ in ()).throw(
            RuntimeError(str(a))
        )
        app = module.AegisAgentApp()
        app.withdraw()
        failures = []
        app.report_callback_exception = lambda *args: failures.append(str(args[1]))

        def wait():
            deadline = time.monotonic() + 30
            while app.busy and time.monotonic() < deadline:
                app.update()
                time.sleep(0.02)
            app.update()
            assert not app.busy, "Worker timed out"
            assert not failures, failures

        try:
            from aegis_preview import preview
            from aegis_core import fingerprint
            from PIL import Image

            sample = target / "report alpha.txt"
            assert preview(sample, fingerprint(sample)) == "alpha"
            for ext in ("png", "pdf"):
                image_path = root / f"sample.{ext}"
                Image.new("RGB", (300, 200), "red").save(image_path)
                result = preview(image_path, fingerprint(image_path))
                assert isinstance(result, Image.Image)
                assert result.getpixel((10, 10))[0] > 220
            app.run_analysis()
            wait()
            assert len(app.organization_plan) == len(samples)
            assert any(
                i["dest_folder"] == "Review - Duplicates" for i in app.organization_plan
            )
            assert all(
                (target / name).exists() for name in samples
            ), "Preview moved files"
            app.filter.set("Duplicates")
            app.render_plan()
            assert len(app.visible_indices) == 1
            assert "3 included outside this page" in app.selection_summary.cget("text")
            prompts = []
            module.messagebox.askyesno = (
                lambda title, question: prompts.append(question) or False
            )
            app.run_execution()
            assert not app.busy and "3 items outside" in prompts[-1]
            module.messagebox.askyesno = lambda *a, **k: True
            app.clear_filters()
            app.tree.selection_set("0")
            app.toggle_selected()
            assert not app.organization_plan[0]["included"]
            app.toggle_selected()
            assert app.organization_plan[0]["included"]
            app.destination_var.set("Custom folder")
            app.update_file_destination()
            assert app.organization_plan[0]["dest_folder"] == "Custom folder"
            app.open_editor()
            app.update()
            original_destination = app.organization_plan[0]["dest_folder"]
            app.editor_entry.delete(0, "end")
            app.editor_entry.insert(0, "../outside")
            app.apply_editor_destination()
            assert app.edit_dialog is not None
            assert app.editor_error.cget("text")
            assert app.organization_plan[0]["dest_folder"] == original_destination
            app.editor_entry.delete(0, "end")
            app.editor_entry.insert(0, "Edited in dialog")
            app.preview_destination(app.organization_plan[0])
            assert "Edited in dialog" in app.editor_preview.get()
            app.apply_editor_destination()
            assert app.edit_dialog is None
            app.task_changed(app.task.get())
            app.strategy_changed(app.strategy.get())
            app.set_target(target)
            assert app.organization_plan[0]["dest_folder"] == "Edited in dialog"
            assert "Selected folder:" in app.folder_label.cget("text")
            assert "Preview ready" in app.folder_state.cget("text")
            app.deiconify()
            app.state("normal")
            app.geometry("1000x600")
            app.update()
            for _ in range(15):
                app.update()
                time.sleep(0.02)
            app.adapt_layout()
            app.update()
            assert app.tree.winfo_height() >= 150
            assert app.folder_card.winfo_manager() == "grid"
            assert app.focused_preview, (
                app.winfo_width(),
                app._get_window_scaling(),
                app.layout_override,
                app.geometry(),
            )
            assert app.analyze_button.winfo_ismapped()
            for button in (
                app.save_button,
                app.resume_button,
                app.watch_button,
                app.nav["Rules"],
            ):
                assert (
                    button.winfo_ismapped()
                    and int(button.tk.call(button._w, "cget", "-takefocus")) == 1
                )
            assert str(app.save_button.tk_focusNext()) == str(app.resume_button)
            assert str(app.resume_button.tk_focusNext()) == str(app.watch_button)
            app.geometry("1380x850")
            app.update()
            for _ in range(15):
                app.update()
                time.sleep(0.02)
            app.adapt_layout()
            app.update()
            assert not app.focused_preview
            assert app.mode_row.winfo_ismapped()
            app.select_page()
            assert len(app.selected_indices()) == len(samples)
            app.tree.selection_set("0")
            app.read_selection()
            assert app.organization_plan[0]["record"].name in dialogs[-1][1]
            app.withdraw()
            snapshot = [
                (i["dest_folder"], i["included"]) for i in app.organization_plan
            ]
            for palette in module.PALETTES:
                app.accent_menu.choose(palette)
                app.update()
                assert app.settings["accent"] == palette
                assert snapshot == [
                    (i["dest_folder"], i["included"]) for i in app.organization_plan
                ]
            app.toggle_focus()
            app.update()
            assert app.focused_preview and not app.mode_row.winfo_manager()
            assert app.folder_card.winfo_manager() == "grid"
            assert app.folder_path.get() == str(target.resolve())
            app.toggle_focus()
            app.update()
            assert not app.focused_preview and app.folder_card.winfo_manager() == "grid"
            app.export_plan(root / "report.csv")
            assert (root / "report.csv").exists()
            app.verify_var.set(True)
            app.save_preferences()
            app.run_execution()
            wait()
            assert all(
                len(json.loads(line)["sha256"]) == 64
                for line in (target / ".aegis-undo.jsonl").read_text().splitlines()
            )
            assert "Organization complete" in app.folder_state.cget("text")
            assert "4 moved" in app.preview_summary.cget("text")
            app.tree.selection_set("0")
            app.open_editor()
            app.update()
            assert app.edit_dialog is not None
            assert app.editor_entry.cget("state") == "readonly"
            app.close_editor()
            assert all(
                not (target / name).exists() for name in samples
            ), "Execution failed"
            app.run_analysis()
            wait()
            assert "Already organized" in app.folder_state.cget("text")
            assert app.execute_button.cget("state") == "disabled"
            app.run_undo()
            wait()
            assert all(
                (target / name).read_bytes() == content
                for name, content in samples.items()
            )
            for view in app.views:
                app.switch_view(view)
                app.update()
            for theme in ["Dark", "Light"]:
                app.change_theme(theme)
                app.update()
            app.strategy.set("File type")
            app.strategy_changed("File type")
            app.run_analysis()
            wait()
            assert any(
                item["dest_folder"] == "Documents" for item in app.organization_plan
            )
            saved_plan = app.organization_plan
            saved_hint = app.mode_hint.cget("text")
            module.messagebox.askyesno = lambda *a, **k: False
            app.strategy.set("By month")
            app.strategy_changed("By month")
            assert app.strategy.get() == "File type"
            assert app.mode_hint.cget("text") == saved_hint
            assert app.organization_plan is saved_plan
            module.messagebox.askyesno = lambda *a, **k: True
            app.strategy.set("By month")
            app.strategy_changed("By month")
            assert app.phase == "empty" and not app.organization_plan
            assert app.execute_button.cget("state") == "disabled"
            app.run_analysis()
            wait()
            # A large preview renders a bounded page instead of thousands of widgets.
            original = app.organization_plan
            app.organization_plan = [dict(original[0]) for _ in range(601)]
            app.render_plan()
            assert len(app.tree.get_children()) == app.PAGE_SIZE
            app.change_page(1)
            assert app.page == 1
            app.change_page(1)
            assert len(app.tree.get_children()) == 101
            app.organization_plan = original
            app.reset_page()
            # Folder-only and combined tasks use real nested directories, not mocks.
            folder_samples = {
                "Resumes January 2025": "nested/Vikas CV.pdf",
                "Google Job Application": "cover letter.txt",
                "Software November": "setup.txt",
            }
            for name, child in folder_samples.items():
                path = target / name / child
                path.parent.mkdir(parents=True)
                path.write_text("folder sample", encoding="utf-8")
            unknown = target / "Miscellaneous"
            unknown.mkdir()
            (unknown / "random.txt").write_text("leave untouched")
            app.task.set("Folders only")
            app.task_changed("Folders only")
            app.run_analysis()
            wait()
            assert len(app.organization_plan) == 4
            assert len(app.ready_items()) == 3
            first, other = app.ready_items()[:2]
            app.tree.selection_set(str(app.organization_plan.index(first)))
            original_destination = first["dest_folder"]
            app.open_editor()
            app.update()
            app.editor_entry.delete(0, "end")
            app.editor_entry.insert(0, other["record"].name)
            app.apply_editor_destination()
            assert (
                app.editor_error.cget("text")
                and first["dest_folder"] == original_destination
            )
            app.close_editor()
            assert all(
                getattr(i["record"], "kind", "") == "folder"
                for i in app.organization_plan
            )
            app.run_execution()
            wait()
            assert (
                target / "Resumes/Resumes January 2025/nested/Vikas CV.pdf"
            ).exists()
            assert all(
                (target / name).exists() for name in samples
            ), "Folder-only moved a loose file"
            assert unknown.exists(), "Unclassified folder moved without review"
            app.run_undo()
            wait()
            assert all(
                (target / name / child).exists()
                for name, child in folder_samples.items()
            )
            (target / "Vikas Resume.pdf").write_text("loose resume")
            app.task.set("Files & folders")
            app.task_changed("Files & folders")
            app.run_analysis()
            wait()
            assert any(
                i["record"].name == "Vikas Resume.pdf" and i["dest_folder"] == "Resumes"
                for i in app.organization_plan
            )
            app.run_execution()
            wait()
            assert (target / "Resumes/Vikas Resume.pdf").exists()
            assert (target / "Resumes/Resumes January 2025").is_dir()
            app.run_undo()
            wait()
            assert (target / "Vikas Resume.pdf").exists()
            assert all(
                (target / name / child).exists()
                for name, child in folder_samples.items()
            )
            app.task.set("Files only")
            app.task_changed("Files only")
            app.run_analysis()
            wait()
            app.switch_view("Rules")
            app.load_preset("No preset")
            for key, value in {
                "extension": "txt",
                "pattern": "report*",
                "folder": "Reports",
                "name": "Test preset",
            }.items():
                app.fields[key].insert(0, value)
            app.add_rule()
            app.update()
            assert len(app.draft) == 1 and "2 matches" in app.rule_sample.cget("text")
            app.save_preset()
            app.run_analysis()
            wait()
            app.filter.set("Rule matches")
            app.render_plan()
            assert len(app.visible_indices) == 2
            assert all(
                app.organization_plan[n]["dest_folder"] == "Reports"
                for n in app.visible_indices
            )
            app.set_visible(False)
            app.save_workspace()
            wait()
            assert app.resume_button.cget("state") == "normal"
            app.set_visible(True)
            app.resume_workspace()
            wait()
            assert sum(not row["included"] for row in app.organization_plan) == 2
            assert app.phase == "preview" and sample.is_file()
            app.toggle_watch()
            assert app.monitor and app.monitor.root == target.resolve()
            other = root / "other"
            other.mkdir()
            app.set_target(other)
            assert app.monitor is None and app.resume_button.cget("state") == "disabled"
            app.hindi = True
            translated = module.Menu(
                app,
                values=["Files only", "Folders only"],
                command=lambda _: None,
                translate=app.tr,
                caption="task",
            )
            translated.set("Folders only")
            assert (
                translated.get() == "Folders only"
                and app.tr("Folders only") != "Folders only"
            )
            translated.destroy()
            app.update()
            assert not failures, failures
            output.write_text(
                json.dumps(
                    {
                        "passed": True,
                        "files": len(samples),
                        "checks": [
                            "startup",
                            "all views",
                            "preview",
                            "duplicates",
                            "filters",
                            "include/exclude",
                            "destination edit",
                            "CSV export",
                            "execute",
                            "undo",
                            "unicode paths",
                            "light/dark themes",
                            "five palettes including high contrast preserve preview",
                            "modal destination editor",
                            "focus preview and restore setup",
                            "persistent selected folder and completion status",
                            "compact preview has multiple visible rows",
                            "responsive settings and always-visible analyze action",
                            "inline invalid destination handling",
                            "read-only result details",
                            "strategy change confirmation and stale preview invalidation",
                            "select all visible rows",
                            "file-type mode",
                            "601-row pagination",
                            "folder-only move and undo",
                            "combined files and folders move and undo",
                            "unclassified folders excluded",
                            "filtered move count and cancellation",
                            "live destination path",
                            "reselecting the same options keeps edits",
                            "results show actual moves",
                            "cancelled strategy change preserves description",
                            "editor blocks a destination that will itself move",
                            "repeat scan recognizes already organized items",
                            "isolated text preview",
                            "isolated image and PDF thumbnails",
                            "compact sidebar buttons and keyboard traversal",
                            "native item summary",
                            "optional recovery hashes",
                            "rule builder and match sample",
                            "rule preview filter",
                            "saved plan revalidation and inclusion",
                            "watch stops when target changes",
                            "Hindi label round trip",
                        ],
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
        finally:
            app.destroy()
