"""Workspace actions for plans, local previews, presets and folder watching."""

import threading
from tkinter import messagebox, ttk
import customtkinter as ctk

from aegis_access import Menu
from aegis_plans import (
    FIELDS,
    normalize_rules,
    matches,
    save_plan,
    resume_plan,
    plan_path,
)
from aegis_preview import preview
from aegis_watch import Monitor

OFF = "No preset"


class WorkspaceTools:
    def create_rules(self):
        self.presets = {}
        prefs = self.settings.get("presets", {})
        if isinstance(prefs, dict):
            for name, rows in prefs.items():
                try:
                    if name.strip() and name != OFF:
                        self.presets[name] = normalize_rules(rows)
                except ValueError:
                    pass
        self.active_preset = self.settings.get("preset", OFF)
        if (
            not isinstance(self.active_preset, str)
            or self.active_preset not in self.presets
        ):
            self.active_preset = OFF
        view = ctk.CTkScrollableFrame(self.body, fg_color="transparent")
        self.views["Rules"] = view
        self.page_header(
            view,
            "AUTOMATION",
            "File rules",
            "Rules apply to loose files on the next analysis. Duplicate review takes priority.",
        ).pack(fill="x", pady=(0, 10))
        top = self.card(view)
        top.pack(fill="x", pady=(0, 12))
        self.preset_menu = Menu(
            top,
            values=[OFF, *self.presets],
            command=self.load_preset,
            translate=self.tr,
            caption="Rule presets",
            width=170,
        )
        self.preset_menu.pack(side="left", padx=12, pady=12)
        for label, fn in [
            ("New", lambda: self.load_preset(OFF)),
            ("Delete", self.delete_preset),
            ("Disable rules", self.disable_rules),
        ]:
            self.button(top, label, fn, width=85).pack(side="left", padx=4)
        self.preset_status = self.label(top, "", "small")
        self.preset_status.pack(side="right", padx=12)
        body = self.card(view)
        body.pack(fill="x")
        for i in (0, 1, 2, 3):
            body.grid_columnconfigure(i, weight=1, uniform="rule")
        self.fields = {}
        labels = [
            "Extension",
            "Name pattern",
            "From · YYYY-MM-DD",
            "To · YYYY-MM-DD",
            "Min KiB",
            "Max KiB",
            "Destination",
            "Preset name",
        ]
        for j, (key, label) in enumerate(zip((*FIELDS, "name"), labels)):
            row, col = divmod(j, 4)
            self.label(body, label, "small").grid(
                row=row * 2, column=col, sticky="w", padx=12, pady=(8, 0)
            )
            field = ctk.CTkEntry(
                body,
                height=34,
                placeholder_text=[
                    "pdf",
                    "*invoice*",
                    "Modified on or after",
                    "Modified on or before",
                    "0",
                    "1024",
                    "Invoices",
                    "My documents",
                ][j],
            )
            field.grid(row=row * 2 + 1, column=col, sticky="ew", padx=10)
            self.fields[key] = field
        commands = ctk.CTkFrame(body, fg_color="transparent")
        commands.grid(row=4, column=0, columnspan=4, padx=10, pady=12, sticky="ew")
        for title, fn in [
            ("Add rule", self.add_rule),
            ("Update", lambda: self.add_rule(True)),
            ("Up", lambda: self.move_rule(-1)),
            ("Down", lambda: self.move_rule(1)),
            ("Remove", lambda: self.move_rule(0)),
        ]:
            self.button(commands, title, fn, width=74).pack(side="left", padx=3)
        self.button(
            commands, "Save & use", self.save_preset, primary=True, width=114
        ).pack(side="right")
        self.rules_table = ttk.Treeview(
            body,
            columns=("order", "match", "folder"),
            show="headings",
            style="Aegis.Treeview",
            height=4,
            selectmode="browse",
        )
        for key, title, width in [
            ("order", "#", 44),
            ("match", "Conditions · all must match", 370),
            ("folder", "Destination", 180),
        ]:
            self.rules_table.heading(key, text=self.tr(title))
            self.rules_table.column(key, width=width, stretch=key != "order")
        self.rules_table.grid(row=5, column=0, columnspan=4, padx=(12, 26), sticky="ew")
        scroll = ttk.Scrollbar(body, command=self.rules_table.yview)
        scroll.grid(row=5, column=3, sticky="nse", padx=(0, 8))
        self.rules_table.configure(yscrollcommand=scroll.set)
        self.rules_table.bind("<<TreeviewSelect>>", self.show_rule)
        self.rule_sample = self.label(body, "", "body", wraplength=680, justify="left")
        self.rule_sample.grid(
            row=6, column=0, columnspan=4, sticky="w", padx=12, pady=12
        )
        self.label(
            view,
            "First match wins. Conflicting destinations start unchecked. Select Rule matches in the workspace to review them.",
            "small",
            wraplength=700,
            justify="left",
        ).pack(anchor="w", pady=8)
        self.load_preset(self.active_preset)

    def load_preset(self, name):
        self.draft = list(self.presets.get(name, []))
        self.preset_menu.configure(values=[OFF, *self.presets])
        self.preset_menu.set(name)
        self.preset_status.configure(text=f"Active · {self.active_preset}")
        for field in self.fields.values():
            field.delete(0, "end")
        if name != OFF:
            self.fields["name"].insert(0, name)
        self.draw_rules()

    def draw_rules(self, focus=None):
        self.rules_table.delete(*self.rules_table.get_children())
        for n, r in enumerate(self.draft):
            conditions = [r["extension"], r["pattern"]]
            for key, caption in [
                ("after", "from"),
                ("before", "to"),
                ("minimum", "min KiB"),
                ("maximum", "max KiB"),
            ]:
                if r[key]:
                    conditions.append(caption + " " + r[key])
            self.rules_table.insert(
                "",
                "end",
                iid=str(n),
                values=(n + 1, "  ·  ".join(filter(None, conditions)), r["folder"]),
            )
        if focus is not None:
            self.rules_table.selection_set(str(focus))
            self.rules_table.see(str(focus))
        self.show_rule()

    def show_rule(self, event=None):
        selected = self.rules_table.selection()
        if not selected:
            self.rule_sample.configure(
                text="Add a rule, or select one to see matching files from the current preview."
            )
            return
        row = self.draft[int(selected[0])]
        for key in FIELDS:
            self.fields[key].delete(0, "end")
            self.fields[key].insert(0, row[key])
        if self.phase != "preview":
            self.rule_sample.configure(
                text="Analyze a folder in Workspace to see matching files here."
            )
            return
        names = [
            i["record"].name
            for i in self.organization_plan
            if not i["duplicate"] and matches(i["record"], row)
        ]
        self.rule_sample.configure(
            text=f"{len(names)} matches before ordering  ·  "
            + ", ".join(names[:5])[:200]
        )

    def add_rule(self, update=False):
        selected = self.rules_table.selection()
        if update and not selected:
            self.rule_sample.configure(text="Select a rule to update.")
            return
        rules = list(self.draft)
        index = int(selected[0]) if update else len(rules)
        rules[index : index + 1] = [{key: self.fields[key].get() for key in FIELDS}]
        try:
            self.draft = normalize_rules(rules)
        except ValueError as exc:
            self.rule_sample.configure(text=str(exc))
            return
        self.draw_rules(index)

    def move_rule(self, delta):
        selection = self.rules_table.selection()
        if selection:
            i = int(selection[0])
            if not delta:
                self.draft.pop(i)
                self.draw_rules()
            elif 0 <= i + delta < len(self.draft):
                self.draft.insert(i + delta, self.draft.pop(i))
                self.draw_rules(i + delta)

    def save_preset(self):
        name = self.fields["name"].get().strip()
        if not self.draft or not name or len(name) > 28 or name == OFF:
            self.rule_sample.configure(
                text="Add a rule and name the preset (1–28 characters)."
            )
            return
        if name in self.presets and not messagebox.askyesno(
            "Replace preset?", f"Replace the saved rules in {name}?"
        ):
            return
        self.presets[name] = list(self.draft)
        self.active_preset = name
        self.store_presets()

    def disable_rules(self):
        self.active_preset = OFF
        self.store_presets()

    def delete_preset(self):
        name = self.preset_menu.get()
        if name in self.presets and messagebox.askyesno(
            "Delete preset?", f"Delete {name} from saved presets?"
        ):
            del self.presets[name]
            if name == self.active_preset:
                self.active_preset = OFF
            self.store_presets()

    def store_presets(self):
        self.settings.update(preset=self.active_preset, presets=self.presets)
        self.load_preset(self.active_preset)
        self.update_folder_status()
        if self.persist():
            self.notify("Rules saved · Analyze again to apply these settings")

    def save_workspace(self):
        if self.busy or self.phase != "preview" or not self.organization_plan:
            return
        root = self.target_dir
        if plan_path(root).exists() and not messagebox.askyesno(
            "Replace saved plan?", f"Replace the saved preview for {root}?"
        ):
            return
        plan, options, identity = (
            self.organization_plan,
            self.plan_settings,
            self.plan_root,
        )
        self.start_worker(
            lambda: save_plan(root, plan, options, identity),
            lambda _: self.notify(
                "Plan saved locally · Resume it by selecting this folder"
            ),
            "Saving your plan",
        )

    def resume_workspace(self):
        if self.busy or not self.target_dir:
            return
        root = self.target_dir
        if not plan_path(root).is_file():
            self.notify("No saved plan for this folder")
            return
        if (
            self.phase == "preview"
            and self.organization_plan
            and not messagebox.askyesno(
                "Resume plan?",
                "Replace this preview with the saved plan after checking all items?",
            )
        ):
            return
        self.switch_view("Workspace")

        def done(result):
            plan, options, identity = result
            self.task.set(options["task"])
            self.settings.update(task=options["task"], strategy=options["strategy"])
            self.configure_task_controls()
            self.analysis_done((plan, [], False, options, identity))
            self.notify(
                "Saved plan rechecked · Review all items before confirming. A fresh analysis uses current preferences."
            )

        self.start_worker(
            lambda: resume_plan(root, self.cancel_event, self.report_progress),
            done,
            "Rechecking the saved inventory and destinations",
        )

    def show_content(self, item):
        record = item["record"]
        path = (
            self.target_dir / item["dest_folder"] / record.name
            if item["status"] == "Moved"
            else record.path
        )
        window = ctk.CTkToplevel(self.edit_dialog)
        window.title("Preview · " + record.name)
        window.geometry("760x560")
        window.transient(self.edit_dialog)

        def close():
            window.destroy()
            if self.edit_dialog:
                self.edit_dialog.grab_set()

        window.protocol("WM_DELETE_WINDOW", close)
        window.bind("<Escape>", lambda e: close())
        self.button(window, "Close", close).pack(side="bottom", pady=10)
        area = self.label(window, "Loading a local preview…", wraplength=640)
        area.pack(fill="both", expand=True, padx=12, pady=6)
        window.after(120, lambda: window.grab_set() if window.winfo_exists() else None)

        def display(data):
            if not window.winfo_exists():
                return
            if isinstance(data, str):
                area.destroy()
                text = ctk.CTkTextbox(window, wrap="word", font=self.fonts["body"])
                text.pack(fill="both", expand=True, padx=14, pady=12)
                text.insert("1.0", data)
                text.configure(state="disabled")
            else:
                area.configure(
                    text="",
                    image=ctk.CTkImage(
                        light_image=data, dark_image=data, size=data.size
                    ),
                )

        def reader():
            try:
                data = preview(path, record.identity)
            except Exception as exc:
                data = f"Preview unavailable. {exc}"
            self.post(lambda: display(data))

        threading.Thread(target=reader, daemon=True).start()

    def toggle_watch(self):
        if self.monitor:
            self.stop_watch()
            self.notify("Monitoring off")
        elif self.target_dir and messagebox.askyesno(
            "Watch this folder?",
            f"Check for settled loose files in {self.target_dir} while this folder is open? You will be prompted to analyze. Nothing will move automatically.",
        ):
            self.monitor = Monitor(
                self.target_dir, self.settings.get("exclusions", ".ini,.tmp,.sys,.lnk")
            )
            self.watch_button.configure(text=self.tr("Stop watching"))
            self.notify("Watching for new or updated files · No automatic moves")
            self.poll_watch()

    def stop_watch(self):
        self.monitor = None
        if self.watch_timer:
            self.after_cancel(self.watch_timer)
            self.watch_timer = None
        self.watch_button.configure(text=self.tr("Watch folder"))

    def poll_watch(self):
        self.watch_timer = None
        watcher = self.monitor
        if not watcher:
            return
        if self.busy or self.edit_dialog:
            self.watch_timer = self.after(4000, self.poll_watch)
            return

        def deliver(names, error):
            if self.monitor is not watcher:
                return
            if error:
                self.stop_watch()
                self.notify(f"Monitoring stopped · {error}")
                return
            self.watch_timer = self.after(4000, self.poll_watch)
            if names:
                self.notify(f"{len(names)} settled files detected · Analyze to review")
                if (
                    not self.busy
                    and not self.edit_dialog
                    and messagebox.askyesno(
                        "New files ready",
                        f"{len(names)} new or changed files in {watcher.root.name}.\n\n"
                        + ", ".join(names[:4])[:180]
                        + "\n\nAnalyze now with the selected task?",
                    )
                ):
                    self.run_analysis()

        def scan():
            try:
                names = watcher.poll()
                self.post(lambda: deliver(names, None))
            except (OSError, ValueError) as exc:
                self.post(lambda error=str(exc): deliver([], error))

        threading.Thread(target=scan, daemon=True).start()
