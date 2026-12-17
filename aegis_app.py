"""Aegis 2: a preview-first Windows file organization workspace."""

import logging
import os
from pathlib import Path
import queue
import threading
from datetime import datetime
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import customtkinter as ctk
from aegis_analysis import analyze, AnalysisCancelled
from aegis_folders import TASKS
from aegis_report import write_report
from aegis_core import (
    data_dir,
    load_json,
    has_organized_items,
    save_json,
    validate_folder,
    execute_plan,
    undo,
    recovery_sessions,
    recovery_progress,
    JOURNAL,
    is_link,
    checked_root,
    destination_error,
)

from aegis_plans import apply_rules, plan_options, root_id, plan_path
from aegis_access import keyboard, announce, HINDI, Menu
from aegis_workspace import OFF, WorkspaceTools
from aegis_preview import SUPPORTED

APP_VERSION = "2.6.0"
BG = ("#F3F5F9", "#111827")
CARD = ("#FFFFFF", "#1B2536")
TEXT = ("#182538", "#ECF1F9")
MUTED = ("#4D6078", "#B8C7DA")
BORDER = ("#C9D5E4", "#465874")
BLUE, HOVER = "#3265E8", "#2452C8"
SOFT = ("#EAF0FF", "#263B60")

PALETTES = {
    "Contrast": (
        "#003DB3",
        "#002780",
        ("#D6E6FF", "#142850"),
        ("#FCFCFC", "#030303"),
        ("#FEFEFE", "#000000"),
    ),
    "Ocean": (
        "#2456D6",
        "#1945B8",
        ("#E8EFFF", "#263E68"),
        ("#F0F4FB", "#101B2E"),
        ("#FFFFFF", "#1A2940"),
    ),
    "Emerald": (
        "#08745D",
        "#065B49",
        ("#DDF4EB", "#183F38"),
        ("#EFF7F3", "#101F1C"),
        ("#FFFFFF", "#1A302A"),
    ),
    "Violet": (
        "#7042CE",
        "#5831A8",
        ("#EFE8FF", "#3B2D59"),
        ("#F5F1FC", "#1B152A"),
        ("#FFFFFF", "#2B213E"),
    ),
    "Amber": (
        "#97540A",
        "#764006",
        ("#FFF0D9", "#4B3622"),
        ("#FBF5EB", "#241C14"),
        ("#FFFFFF", "#35291E"),
    ),
}


def set_palette(name):
    global BLUE, HOVER, SOFT, BG, CARD
    BLUE, HOVER, SOFT, BG, CARD = PALETTES.get(name, PALETTES["Ocean"])


class ChoiceBar(ctk.CTkFrame):
    """Readable choice chips with keyboard focus and unmistakable selection."""

    def __init__(self, master, values, command=None, font=None, **kwargs):
        super().__init__(master, fg_color="transparent", corner_radius=10)
        self.values, self.command, self.choice, self.state = (
            list(values),
            command,
            "",
            "normal",
        )
        self.buttons = {}
        for index, value in enumerate(values):
            button = ctk.CTkButton(
                self,
                text=value,
                font=font,
                height=36,
                width=max(76, len(value) * 8 + 24),
                corner_radius=9,
                border_width=1,
                command=lambda value=value: self.choose(value),
            )
            button.grid(row=0, column=index, padx=(0, 5), pady=2)
            keyboard(button, button.invoke)
            self.buttons[value] = button
        self.refresh()

    def get(self):
        return self.choice

    def set(self, value):
        self.choice = value
        self.refresh()

    def choose(self, value):
        if self.state == "disabled":
            return
        self.set(value)
        if self.command:
            self.command(value)

    def refresh(self):
        for value, button in self.buttons.items():
            active = value == self.choice
            button.configure(
                fg_color=BLUE if active else CARD,
                hover_color=HOVER if active else SOFT,
                text_color="#FFFFFF" if active else TEXT,
                border_color=BLUE if active else BORDER,
                text_color_disabled=("#65758C", "#A4B0C1"),
                state=self.state,
            )

    def configure(self, **kwargs):
        state = kwargs.pop("state", None)
        if state is not None:
            self.state = state
            self.refresh()
        if kwargs:
            super().configure(**kwargs)


class HoverTip:
    def __init__(self, widget, text):
        self.widget, self.text, self.timer, self.popup = widget, text, None, None
        widget.bind("<Enter>", self.schedule, add="+")
        widget.bind("<Leave>", self.hide, add="+")
        widget.bind("<ButtonPress>", self.hide, add="+")
        widget.bind("<Destroy>", self.hide, add="+")

    def schedule(self, event=None):
        self.hide()
        self.timer = self.widget.after(650, self.show)

    def show(self):
        self.timer = None
        if not self.widget.winfo_exists():
            return
        popup = self.popup = ctk.CTkToplevel(self.widget)
        popup.withdraw()
        popup.overrideredirect(True)
        popup.attributes("-topmost", True)
        label = ctk.CTkLabel(
            popup,
            text=self.text,
            fg_color=("#182538", "#E8EFFA"),
            text_color=("#FFFFFF", "#182538"),
            corner_radius=8,
            padx=12,
            pady=10,
            wraplength=280,
            justify="left",
            font=("Segoe UI", 13),
        )
        label.pack()
        popup.update_idletasks()
        x = min(
            self.widget.winfo_rootx(),
            self.widget.winfo_screenwidth() - popup.winfo_reqwidth() - 16,
        )
        y = min(
            self.widget.winfo_rooty() + self.widget.winfo_height() + 6,
            self.widget.winfo_screenheight() - popup.winfo_reqheight() - 20,
        )
        popup.geometry(f"+{max(0,x)}+{max(0,y)}")
        popup.deiconify()

    def hide(self, event=None):
        if self.timer:
            self.widget.after_cancel(self.timer)
            self.timer = None
        if self.popup:
            self.popup.destroy()
            self.popup = None


def human_size(value):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:,.0f} {unit}" if unit == "B" else f"{value:,.1f} {unit}"
        value /= 1024


class AegisAgentApp(WorkspaceTools, ctk.CTk):
    def tr(self, text):
        return HINDI.get(text, text) if self.hindi else text

    PAGE_SIZE = 250

    def __init__(self):
        self.settings_path = data_dir() / "aegis_config.json"
        self.history_path = data_dir() / "aegis_history.json"
        self.settings = load_json(self.settings_path, {})
        self.settings.pop("api_key", None)
        self.hindi = self.settings.get("language") == "Hindi"
        self.monitor = self.watch_timer = None
        self.plan_settings = {}
        self.plan_root = None
        for key, allowed, fallback in (
            ("theme", ("Light", "Dark", "System"), "Light"),
            ("accent", PALETTES, "Ocean"),
            ("task", TASKS, "Files only"),
            (
                "strategy",
                ("Smart sessions", "File type", "By month", "Gemini assisted"),
                "Smart sessions",
            ),
        ):
            if (
                not isinstance(self.settings.get(key), str)
                or self.settings[key] not in allowed
            ):
                self.settings[key] = fallback
        if not isinstance(self.settings.get("last_dir", ""), str):
            self.settings["last_dir"] = ""
        if not isinstance(self.settings.get("recent_folders", []), list):
            self.settings["recent_folders"] = []
        if not isinstance(self.settings.get("exclusions", ""), str):
            self.settings["exclusions"] = ".ini, .tmp, .sys, .lnk"
        if not isinstance(self.settings.get("duplicates", True), bool):
            self.settings["duplicates"] = True
        set_palette(self.settings.get("accent", "Ocean"))
        self.focused_preview = False
        self.layout_override = False
        self.edit_dialog = None
        ctk.set_appearance_mode(self.settings.get("theme", "Light"))
        super().__init__()
        self.title("Aegis · File Organizer")
        # CTk geometry is in logical pixels; screen dimensions are physical on Windows.
        scale = self._get_window_scaling()
        width = min(1380, int((self.winfo_screenwidth() - 70) / scale))
        height = min(900, int((self.winfo_screenheight() - 100) / scale))
        self.geometry(f"{width}x{height}")
        self.minsize(1000, 600)
        self.configure(fg_color=BG)
        icon = Path(__file__).parent / "assets" / "aegis.ico"
        if icon.exists():
            self.after(200, lambda: self.iconbitmap(str(icon)))
        self.fonts = {
            name: ctk.CTkFont(family="Segoe UI", size=size, weight=weight)
            for name, size, weight in [
                ("title", 28, "bold"),
                ("h2", 18, "bold"),
                ("body", 14, "normal"),
                ("bold", 14, "bold"),
                ("small", 12, "normal"),
                ("metric", 26, "bold"),
            ]
        }
        saved = self.settings.get("last_dir", "")
        try:
            self.target_dir = checked_root(saved) if saved else None
        except (OSError, ValueError):
            self.target_dir = None
        self.already_organized = False
        self.organization_plan, self.warnings = [], []
        self.busy, self.phase = False, "empty"
        self.operation = None
        self.result_stopped = False
        self.cancel_event = threading.Event()
        self.events = queue.Queue()
        self.progress_lock = threading.Lock()
        self.pending_progress = None
        self.page, self.sort_key, self.sort_reverse = 0, "name", False
        self.render_after = None
        self.visible_indices, self.control_widgets = [], []
        self.views = {}
        self.protocol("WM_DELETE_WINDOW", self.close_app)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.create_sidebar()
        self.body = ctk.CTkFrame(self, fg_color="transparent", corner_radius=0)
        self.body.grid(row=0, column=1, sticky="nsew", padx=26, pady=(20, 16))
        self.body.grid_columnconfigure(0, weight=1)
        self.body.grid_rowconfigure(0, weight=1)
        self.create_workspace()
        self.create_history()
        self.create_settings()
        self.create_rules()
        self.create_statusbar()
        self.setup_table_style()
        self.last_theme = ctk.get_appearance_mode()
        self.switch_view("Workspace")
        self.update_folder_label()
        self.render_plan()
        self.task_changed(self.task.get(), persist=False)
        self.bind("<Control-s>", lambda e: self.save_workspace())
        self.bind("<Control-r>", lambda e: self.resume_workspace())
        self.bind("<Control-l>", lambda e: self.switch_view("Rules"))
        self.bind("<Alt-1>", lambda e: self.switch_view("Workspace"))
        self.bind("<Control-o>", lambda e: self.change_target_folder())
        self.bind("<Control-f>", self.focus_search)
        self.bind("<Control-Shift-F>", lambda e: self.toggle_focus())
        self.bind("<Control-Return>", self.confirm_shortcut)
        self.bind("<F5>", lambda e: self.run_analysis())
        self.bind("<Escape>", lambda e: self.cancel_operation() if self.busy else None)
        self.after(50, self.drain_events)
        self.layout_timer = None
        self.bind("<Configure>", self.schedule_layout, add="+")
        self.after(100, self.adapt_layout)

    def schedule_layout(self, event):
        if event.widget is not self:
            return
        if self.layout_timer:
            self.after_cancel(self.layout_timer)
        self.layout_timer = self.after(100, self.adapt_layout)

    def adapt_layout(self):
        self.layout_timer = None
        if not self.layout_override:
            self.focused_preview = (
                self.winfo_width() / self._get_window_scaling() < 1200
            )
        self.focus_button.configure(
            text=self.tr("Show settings" if self.focused_preview else "Hide settings")
        )
        if self.focused_preview:
            self.mode_row.grid_remove()
        else:
            self.mode_row.grid()
        # The address and status always remain visible, even in focused mode.
        self.folder_card.grid()
        width = max(
            400, self.folder_card.winfo_width() / self._get_window_scaling() - 40
        )
        self.folder_state.configure(wraplength=int(width))
        self.folder_label.configure(wraplength=int(max(250, width - 270)))

    def toggle_focus(self):
        self.layout_override = True
        self.focused_preview = not self.focused_preview
        self.focus_button.configure(
            text=self.tr("Show settings" if self.focused_preview else "Hide settings")
        )
        self.adapt_layout()

    def label(self, parent, text, font="body", color=None, **kwargs):
        return ctk.CTkLabel(
            parent,
            text=self.tr(text),
            font=self.fonts[font],
            text_color=color or TEXT,
            **kwargs,
        )

    def button(self, parent, text, command, primary=False, **kwargs):
        button = ctk.CTkButton(
            parent,
            text=self.tr(text),
            command=command,
            height=38,
            corner_radius=10,
            border_width=1,
            border_color=BLUE if primary else BORDER,
            font=self.fonts["bold"],
            fg_color=BLUE if primary else SOFT,
            hover_color=HOVER if primary else BG,
            text_color="#FFFFFF" if primary else TEXT,
            text_color_disabled=("#63758D", "#9BAEC6"),
            **kwargs,
        )
        tips = {
            "Show settings": "Choose what to organize and how. Ctrl+Shift+F toggles this panel.",
            "Hide settings": "Expand the list. Your selected folder stays visible.",
            "Details / edit": "Inspect full paths and reasons, or change the destination. Enter also opens details.",
            "Export preview CSV": "Export all items, including other pages and filtered rows.",
            "Analyze folder": "Create a preview. No files or folders are moved.",
            "Organize items": "Move only included items after confirmation. Ctrl+Enter.",
            "Undo latest": "Restore the most recent session. Conflicts stay untouched.",
            "Focus preview": "Hide setup to give the preview more space. Ctrl+Shift+F.",
            "Edit selection": "Open a spacious editor for one or more selected items. Double-click or Enter also works.",
            "Include page": "Include eligible items on this page only.",
            "Exclude page": "Leave items on this page untouched.",
            "Export CSV": "Save the full preview or result report, including hidden pages.",
            "Cancel": "Stop safely after the current operation. Completed moves remain recoverable.",
        }
        if text in tips:
            HoverTip(button, tips[text])
        keyboard(button, button.invoke)
        button.bind("<FocusIn>", lambda e: button.configure(border_width=2))
        button.bind("<FocusOut>", lambda e: button.configure(border_width=1))
        return button

    def card(self, parent, **kwargs):
        return ctk.CTkFrame(
            parent,
            fg_color=CARD,
            border_color=BORDER,
            border_width=1,
            corner_radius=12,
            **kwargs,
        )

    def page_header(self, parent, eyebrow, title, subtitle):
        frame = ctk.CTkFrame(parent, fg_color="transparent")
        self.label(frame, eyebrow, "small", BLUE).pack(anchor="w")
        self.label(frame, title, "title").pack(anchor="w", pady=(3, 2))
        self.label(frame, subtitle, color=MUTED).pack(anchor="w")
        return frame

    def create_sidebar(self):
        rail = ctk.CTkFrame(self, width=160, corner_radius=0, fg_color=CARD)
        rail.grid(row=0, column=0, rowspan=2, sticky="nsew")
        rail.grid_propagate(False)
        rail.grid_columnconfigure(0, weight=1)
        rail.grid_rowconfigure(6, weight=1)
        logo = ctk.CTkFrame(rail, fg_color="transparent")
        logo.grid(row=0, column=0, padx=20, pady=(30, 35), sticky="w")
        self.label(
            logo,
            "A",
            "title",
            "#FFFFFF",
            fg_color=BLUE,
            corner_radius=12,
            width=44,
            height=44,
        ).pack(side="left")
        self.label(logo, " aegis", "h2", TEXT).pack(side="left", padx=5)
        self.label(rail, "FILE ORGANIZER", "small", MUTED).grid(
            row=1, column=0, sticky="w", padx=22, pady=(0, 12)
        )
        self.nav = {}
        for row, (name, caption) in enumerate(
            [
                ("Workspace", "01   Workspace"),
                ("Rules", "02   Rules"),
                ("History", "03   Recovery"),
                ("Settings", "04   Preferences"),
            ],
            2,
        ):
            button = ctk.CTkButton(
                rail,
                text=self.tr(caption),
                anchor="w",
                height=44,
                corner_radius=8,
                fg_color="transparent",
                hover_color=SOFT,
                text_color=TEXT,
                font=self.fonts["bold"],
                command=lambda name=name: self.switch_view(name),
            )
            button.grid(row=row, column=0, padx=12, pady=4, sticky="ew")
            self.nav[name] = button
            keyboard(button, button.invoke)
        foot = ctk.CTkFrame(rail, fg_color="transparent")
        foot.grid(row=7, column=0, padx=12, pady=12, sticky="ew")
        self.save_button = self.button(
            foot, "Save plan", self.save_workspace, width=128
        )
        self.resume_button = self.button(
            foot, "Resume plan", self.resume_workspace, width=128
        )
        self.watch_button = self.button(
            foot, "Watch folder", self.toggle_watch, width=128
        )
        for action in (self.save_button, self.resume_button, self.watch_button):
            action.pack(fill="x", pady=3)
        self.label(rail, f"AEGIS  /  {APP_VERSION}", "small", MUTED).grid(
            row=8, column=0, padx=22, pady=(0, 20), sticky="w"
        )

    def create_workspace(self):
        view = ctk.CTkFrame(self.body, fg_color="transparent")
        self.views["Workspace"] = view
        view.grid_columnconfigure(0, weight=1)
        view.grid_rowconfigure(1, weight=1)
        folder = self.folder_card = self.card(view)
        folder.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        folder.grid_columnconfigure(0, weight=1)
        self.folder_label = self.label(folder, "Choose a folder", "h2", anchor="w")
        self.folder_label.grid(row=0, column=0, sticky="ew", padx=16, pady=(10, 0))
        self.folder_path = ctk.CTkEntry(
            folder, height=28, fg_color=BG, border_width=0, text_color=TEXT
        )
        self.folder_path.grid(row=1, column=0, sticky="ew", padx=16, pady=4)
        self.folder_state = self.label(
            folder, "No folder selected", "small", MUTED, anchor="w"
        )
        self.folder_state.grid(
            row=2, column=0, columnspan=3, sticky="ew", padx=16, pady=(0, 10)
        )
        self.folder_button = self.button(
            folder, "Choose folder", self.change_target_folder, width=115
        )
        self.folder_button.grid(row=0, column=1, rowspan=2, padx=8)
        self.recent_menu = Menu(
            folder,
            translate=self.tr,
            caption=self.tr("Recent folders"),
            values=["Recent folders"],
            width=130,
            fg_color=SOFT,
            button_color=SOFT,
            text_color=TEXT,
            command=self.choose_recent,
        )
        self.recent_menu.grid(row=0, column=2, rowspan=2, padx=(0, 12))
        self.control_widgets.extend([self.folder_button, self.recent_menu])
        self.refresh_recent()
        mode = self.mode_row = self.card(view)
        mode.grid(row=1, column=1, sticky="nsew", padx=(12, 0))
        mode.configure(width=220)
        mode.grid_propagate(False)
        mode.grid_columnconfigure(0, weight=1)
        self.label(mode, "Organization settings", "bold").grid(
            row=0, column=0, sticky="w", padx=14, pady=(16, 14)
        )
        self.label(mode, "What to organize", "small", MUTED).grid(
            row=1, column=0, sticky="w", padx=14
        )
        self.task = Menu(
            mode,
            translate=self.tr,
            caption=self.tr("What to organize"),
            values=list(TASKS),
            command=self.task_changed,
            width=190,
            fg_color=SOFT,
            button_color=BLUE,
            text_color=TEXT,
        )
        self.task.set(self.settings.get("task", "Files only"))
        self.task.grid(row=2, column=0, padx=14, pady=(6, 16), sticky="ew")
        self.label(mode, "Organize by", "small", MUTED).grid(
            row=3, column=0, sticky="w", padx=14
        )
        self.strategy = Menu(
            mode,
            translate=self.tr,
            caption=self.tr("Organize by"),
            values=["Smart sessions", "File type", "By month", "Gemini assisted"],
            command=self.strategy_changed,
            width=190,
            fg_color=SOFT,
            button_color=BLUE,
            text_color=TEXT,
        )
        self.strategy.set(self.settings.get("strategy", "Smart sessions"))
        self.strategy.grid(row=4, column=0, padx=14, pady=6, sticky="ew")
        self.mode_hint = self.label(
            mode, "", "small", MUTED, wraplength=185, justify="left"
        )
        self.mode_hint.grid(row=5, column=0, padx=14, pady=(0, 14), sticky="w")
        self.control_widgets.extend([self.task, self.strategy])
        panel = self.card(view)
        panel.grid(row=1, column=0, sticky="nsew")
        panel.grid_rowconfigure(3, weight=1)
        panel.grid_columnconfigure(0, weight=1)
        toolbar = ctk.CTkFrame(panel, fg_color="transparent")
        toolbar.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 6))
        self.preview_title = self.label(toolbar, "Organization preview", "h2")
        self.preview_title.pack(side="left")
        self.analyze_button = self.button(
            toolbar, "Analyze folder", self.run_analysis, primary=True, width=126
        )
        self.analyze_button.pack(side="right", padx=(8, 0))
        self.control_widgets.append(self.analyze_button)
        self.focus_button = self.button(
            toolbar, "Hide settings", self.toggle_focus, width=108
        )
        self.focus_button.pack(side="right")
        filters = ctk.CTkFrame(panel, fg_color="transparent")
        filters.grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 8))
        self.preview_summary = self.label(
            panel,
            "Select a folder, then analyze to preview changes.",
            "small",
            MUTED,
            anchor="w",
        )
        self.preview_summary.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 8))
        self.filter = Menu(
            filters,
            translate=self.tr,
            caption=self.tr("Review"),
            values=["All items", "Attention", "Duplicates", "Excluded", "Rule matches"],
            command=lambda v: self.reset_page(),
            width=110,
            fg_color=SOFT,
            button_color=BLUE,
            text_color=TEXT,
        )
        self.filter.set("All items")
        self.filter.pack(side="left")
        self.search_var = tk.StringVar()
        self.label(filters, "Search", "small", MUTED).pack(side="left", padx=(10, 5))
        self.search = ctk.CTkEntry(
            filters,
            textvariable=self.search_var,
            width=120,
            height=30,
            fg_color=BG,
            border_color=BORDER,
        )
        self.search.pack(side="left", fill="x", expand=True)
        self.clear_button = self.button(filters, "Clear", self.clear_filters, width=52)
        self.clear_button.pack(side="left", padx=(6, 0))
        self.search_var.trace_add("write", lambda *args: self.schedule_render())
        self.edit_button = self.button(
            filters, "Details / edit", self.open_editor, width=104
        )
        self.edit_button.pack(side="right", padx=(8, 0))
        center = ctk.CTkFrame(panel, fg_color="transparent")
        center.grid(row=3, column=0, sticky="nsew", padx=12)
        center.grid_columnconfigure(0, weight=1)
        center.grid_rowconfigure(0, weight=1)
        table_frame = ctk.CTkFrame(center, fg_color=CARD, corner_radius=0)
        table_frame.grid(row=0, column=0, sticky="nsew")
        table_frame.grid_columnconfigure(0, weight=1)
        table_frame.grid_rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(
            table_frame,
            columns=("include", "name", "destination", "size", "status"),
            show="headings",
            selectmode="extended",
            style="Aegis.Treeview",
        )
        for key, title, width in [
            ("include", "Use", 40),
            ("name", "File / folder name", 180),
            ("destination", "Destination folder", 190),
            ("size", "Size", 70),
            ("status", "Review", 104),
        ]:
            self.tree.heading(
                key, text=self.tr(title), command=lambda key=key: self.sort_by(key)
            )
            self.tree.column(
                key,
                width=width,
                minwidth=width if key in {"include", "size"} else 90,
                stretch=key in {"name", "destination"},
            )
        self.tree.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scroll.set)
        horizontal = ttk.Scrollbar(
            table_frame, orient="horizontal", command=self.tree.xview
        )
        horizontal.grid(row=1, column=0, sticky="ew")
        self.tree.configure(xscrollcommand=horizontal.set)
        self.tree.bind("<<TreeviewSelect>>", self.inspect_selection)
        self.tree.bind("<Button-1>", self.on_table_click)
        self.tree.bind("<space>", lambda e: self.toggle_selected())
        self.tree.bind("<Double-1>", self.open_editor)
        self.tree.bind("<Return>", self.open_editor)
        self.tree.bind("<Control-Return>", self.confirm_shortcut)
        self.tree.bind("<Control-a>", self.select_page)
        self.tree.bind("<Control-i>", self.read_selection)
        self.tree.bind("<Button-3>", self.context_menu)
        self.empty = ctk.CTkFrame(table_frame, fg_color=CARD, corner_radius=0)
        self.empty_title = self.label(self.empty, "A fresh start for your files.", "h2")
        self.empty_title.pack(pady=(8, 2))
        self.empty_text = self.label(self.empty, "", color=MUTED, justify="center")
        self.empty_text.pack(padx=15, pady=(0, 8))
        self.empty_action = self.button(
            self.empty, "Choose a folder", self.change_target_folder, primary=True
        )
        self.empty_action.pack(pady=(0, 6))
        # Details are presented in a dedicated dialog, never a narrow scrolling pane.
        self.destination_var = tk.StringVar()
        self.export_button = self.button(
            mode, "Export preview CSV", self.export_plan, width=190
        )
        self.export_button.grid(row=6, column=0, padx=14, pady=8, sticky="ew")
        bottom = ctk.CTkFrame(panel, fg_color="transparent")
        bottom.grid(row=4, column=0, sticky="ew", padx=12, pady=8)
        self.bulk_buttons = []
        for text, value in [("Include page", True), ("Exclude page", False)]:
            button = self.button(
                bottom, text, lambda value=value: self.set_visible(value), width=114
            )
            button.pack(side="left", padx=(0, 6))
            self.control_widgets.append(button)
            self.bulk_buttons.append(button)
        self.next_button = self.button(
            bottom, "Next", lambda: self.change_page(1), width=54
        )
        self.next_button.pack(side="right")
        self.page_label = self.label(bottom, "0 files", "small", MUTED)
        self.page_label.pack(side="right", padx=10)
        self.prev_button = self.button(
            bottom, "Previous", lambda: self.change_page(-1), width=72
        )
        self.prev_button.pack(side="right")
        actions = ctk.CTkFrame(view, fg_color="transparent")
        actions.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        self.selection_summary = self.label(actions, "", color=MUTED)
        self.selection_summary.pack(side="left")
        self.execute_button = self.button(
            actions, "Organize items", self.run_execution, primary=True, width=164
        )
        self.execute_button.pack(side="right")
        self.undo_button = self.button(actions, "Undo latest", self.run_undo, width=102)
        self.undo_button.pack(side="right", padx=8)
        self.control_widgets.extend([self.execute_button, self.undo_button])
        self.strategy_changed(self.strategy.get(), persist=False)

    def create_history(self):
        view = ctk.CTkFrame(self.body, fg_color="transparent")
        self.views["History"] = view
        self.page_header(
            view,
            "A WAY BACK",
            "Recovery & activity",
            "Restore a previous session in the current folder. Conflicting files stay untouched.",
        ).pack(fill="x", pady=(0, 22))
        target = self.card(view)
        target.pack(fill="x", pady=(0, 16))
        self.recovery_target = self.label(target, "", color=MUTED, anchor="w")
        self.recovery_target.pack(fill="x", padx=18, pady=16)
        self.recovery_list = ctk.CTkScrollableFrame(view, fg_color="transparent")
        self.recovery_list.pack(fill="both", expand=True)
        self.button(
            view, "Refresh recovery sessions", self.refresh_history, width=210
        ).pack(anchor="w", pady=12)

    def create_settings(self):
        view = ctk.CTkScrollableFrame(self.body, fg_color="transparent")
        self.views["Settings"] = view
        self.page_header(
            view,
            "MAKE IT YOURS",
            "Preferences",
            "A few thoughtful defaults. You decide how your workspace works.",
        ).pack(fill="x", pady=(0, 22))
        appearance = self.card(view)
        appearance.pack(fill="x", pady=(0, 14))
        self.label(appearance, "Appearance", "h2").pack(
            anchor="w", padx=22, pady=(18, 5)
        )
        self.label(
            appearance,
            "Choose a light, dark, or system-matched workspace.",
            color=MUTED,
        ).pack(anchor="w", padx=22)
        self.theme_menu = ChoiceBar(
            appearance,
            values=["Light", "Dark", "System"],
            command=self.change_theme,
            selected_color=SOFT,
            selected_hover_color=SOFT,
            unselected_color=CARD,
            unselected_hover_color=SOFT,
            text_color=TEXT,
            font=self.fonts["body"],
        )
        self.theme_menu.set(self.settings.get("theme", "Light"))
        self.theme_menu.pack(anchor="w", padx=22, pady=18)
        self.label(appearance, "Color theme", "bold").pack(
            anchor="w", padx=22, pady=(0, 8)
        )
        self.accent_menu = ChoiceBar(
            appearance,
            values=list(PALETTES),
            command=self.change_palette,
            font=self.fonts["body"],
        )
        self.accent_menu.set(self.settings.get("accent", "Ocean"))
        self.accent_menu.pack(anchor="w", padx=22, pady=(0, 12))
        self.label(
            appearance,
            "Ocean blue · Emerald green · Violet · Warm amber. Changes apply instantly.",
            "small",
            MUTED,
        ).pack(anchor="w", padx=22, pady=(0, 18))
        lang = ctk.CTkFrame(appearance, fg_color="transparent")
        lang.pack(fill="x", padx=22, pady=(0, 16))
        self.label(lang, "Workspace labels (restart to apply)", "bold").pack(
            side="left"
        )
        self.language = ChoiceBar(
            lang,
            ["English", "Hindi"],
            command=self.set_language,
            font=self.fonts["body"],
        )
        self.language.set("Hindi" if self.hindi else "English")
        self.language.pack(side="right")
        rules = self.card(view)
        rules.pack(fill="x", pady=(0, 14))
        self.label(rules, "Analysis rules", "h2").pack(
            anchor="w", padx=22, pady=(18, 5)
        )
        self.duplicate_var = tk.BooleanVar(value=self.settings.get("duplicates", True))
        self.verify_var = tk.BooleanVar(value=self.settings.get("verify") is True)
        hash_switch = ctk.CTkSwitch(
            rules,
            text="Verify contents on undo with SHA-256 (reads all files, slower)",
            variable=self.verify_var,
            progress_color=BLUE,
            command=self.save_preferences,
            font=self.fonts["body"],
            text_color=TEXT,
        )
        hash_switch.pack(anchor="w", padx=22, pady=(12, 0))
        keyboard(hash_switch, hash_switch.toggle)
        duplicates_switch = ctk.CTkSwitch(
            rules,
            text="Find exact duplicates and put them in a review folder",
            variable=self.duplicate_var,
            progress_color=BLUE,
            command=self.save_preferences,
            font=self.fonts["body"],
            text_color=TEXT,
        )
        duplicates_switch.pack(anchor="w", padx=22, pady=14)
        keyboard(duplicates_switch, duplicates_switch.toggle)
        self.label(
            rules, "Ignore filenames or extensions, separated by commas", color=MUTED
        ).pack(anchor="w", padx=22, pady=(5, 7))
        self.exclusions = ctk.CTkEntry(
            rules, height=38, fg_color=BG, border_color=BORDER
        )
        self.exclusions.insert(
            0, self.settings.get("exclusions", ".ini, .tmp, .sys, .lnk")
        )
        self.exclusions.pack(fill="x", padx=22, pady=(0, 10))
        self.button(rules, "Save rules", self.save_preferences, width=120).pack(
            anchor="w", padx=22, pady=(0, 18)
        )
        self.label(
            rules,
            "Rules apply on the next analysis. Downloads in progress and app state files are always excluded.",
            "small",
            MUTED,
        ).pack(anchor="w", padx=22, pady=(0, 18))
        ai = self.card(view)
        ai.pack(fill="x", pady=(0, 14))
        self.label(ai, "Optional Gemini naming", "h2").pack(
            anchor="w", padx=22, pady=(18, 5)
        )
        self.label(
            ai,
            "Only filenames and website origins are sent, after confirmation. Offline modes need no API key.",
            color=MUTED,
        ).pack(anchor="w", padx=22)
        self.api_entry = ctk.CTkEntry(
            ai,
            placeholder_text="API key · kept only for this session",
            show="*",
            height=38,
            fg_color=BG,
            border_color=BORDER,
        )
        self.api_entry.pack(fill="x", padx=22, pady=14)
        self.label(
            ai,
            "Network requests time out. Unavailable AI suggestions fall back to offline naming.",
            "small",
            MUTED,
        ).pack(anchor="w", padx=22, pady=(0, 18))
        about = self.card(view)
        about.pack(fill="x", pady=(0, 14))
        self.label(about, "Built for deliberate changes", "h2").pack(
            anchor="w", padx=22, pady=(18, 8)
        )
        self.label(
            about,
            "No automatic deletion. No background moving. Folder contents stay together.\nFolders are inspected for safety. Existing items are never merged or overwritten.",
            color=MUTED,
            justify="left",
        ).pack(anchor="w", padx=22, pady=(0, 15))
        self.button(
            about,
            "Open settings & logs",
            lambda: os.startfile(str(data_dir())),
            width=190,
        ).pack(anchor="w", padx=22, pady=(0, 18))

    def create_statusbar(self):
        bar = ctk.CTkFrame(self, fg_color=CARD, corner_radius=0, height=42)
        bar.grid(row=1, column=1, sticky="ew")
        bar.grid_columnconfigure(0, weight=1)
        self.status_label = self.label(
            bar, "Ready · Choose a folder to start", "small", MUTED, anchor="w"
        )
        self.status_label.grid(row=0, column=0, sticky="ew", padx=26, pady=10)
        self.progress = ctk.CTkProgressBar(
            bar, width=130, height=5, progress_color=BLUE
        )
        self.progress.grid(row=0, column=1, padx=12)
        self.progress.set(0)
        self.cancel_button = self.button(bar, "Cancel", self.cancel_operation, width=70)
        self.cancel_button.grid(row=0, column=2, padx=(0, 18), pady=5)
        self.cancel_button.configure(state="disabled")
        self.cancel_button.grid_remove()
        self.progress.grid_remove()

    def setup_table_style(self):
        dark = ctk.get_appearance_mode() == "Dark"
        index = 1 if dark else 0
        bg, fg, border = CARD[index], TEXT[index], BORDER[index]
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(
            "Aegis.Treeview",
            background=bg,
            fieldbackground=bg,
            foreground=fg,
            rowheight=36,
            borderwidth=0,
            font=("Segoe UI", 11),
        )
        style.configure(
            "Aegis.Treeview.Heading",
            background=SOFT[index],
            foreground=TEXT[index],
            font=("Segoe UI", 10, "bold"),
            padding=(8, 10),
            borderwidth=0,
            relief="flat",
        )
        style.map(
            "Aegis.Treeview",
            background=[("selected", BLUE)],
            foreground=[("selected", "#FFFFFF")],
        )
        style.map("Aegis.Treeview.Heading", background=[("active", border)])
        for tag, color in [
            ("attention", "#F1C26C" if dark else "#98620C"),
            ("excluded", "#B0BED0" if dark else "#61718A"),
            ("moved", "#65D4B2" if dark else "#14735C"),
        ]:
            self.tree.tag_configure(tag, foreground=color)
        self.tree.tag_configure("alternate", background=BG[index])

    def switch_view(self, name):
        self.current_view = name
        for key, view in self.views.items():
            view.grid_remove()
            self.nav[key].configure(
                fg_color=BLUE if key == name else "transparent",
                text_color="#FFFFFF" if key == name else TEXT,
            )
        self.views[name].grid(row=0, column=0, sticky="nsew")
        if name == "Rules":
            self.show_rule()
        if name == "History":
            self.refresh_history()

    def notify(self, text):
        self.status_label.configure(text=text)
        lower = text.lower()
        color = (
            ("#8A5300", "#FFD18A")
            if any(word in lower for word in ("error", "stopped", "conflict", "cancel"))
            else (
                ("#106747", "#7FE2BD")
                if any(
                    word in lower for word in ("complete", "saved", "exported", "ready")
                )
                else TEXT
            )
        )
        self.status_label.configure(text_color=color)

    def focus_search(self, event=None):
        self.switch_view("Workspace")
        self.search.focus_set()
        return "break"

    def confirm_shortcut(self, event):
        if self.current_view == "Workspace" and not self.edit_dialog:
            self.run_execution()
        return "break"

    def persist(self):
        try:
            save_json(self.settings_path, self.settings)
        except OSError as exc:
            logging.exception("Could not save preferences")
            messagebox.showwarning(
                "Preferences not saved", f"Changes apply only to this session.\n\n{exc}"
            )
            return False
        return True

    def change_theme(self, value):
        ctk.set_appearance_mode(value)
        self.settings["theme"] = value
        self.persist()
        self.setup_table_style()
        self.notify(f"{value} appearance applied")

    def change_palette(self, value):
        old = (BLUE, HOVER, SOFT, BG, CARD)
        set_palette(value)
        replacements = list(zip(old, (BLUE, HOVER, SOFT, BG, CARD)))

        def visit(widget):
            for option in (
                "fg_color",
                "bg_color",
                "text_color",
                "border_color",
                "hover_color",
                "progress_color",
                "button_color",
                "button_hover_color",
            ):
                try:
                    current = widget.cget(option)
                    for before, after in replacements:
                        if current == before or (
                            isinstance(current, (list, tuple))
                            and isinstance(before, (list, tuple))
                            and tuple(current) == tuple(before)
                        ):
                            widget.configure(**{option: after})
                            break
                except (ValueError, tk.TclError, AttributeError):
                    pass
            for child in widget.winfo_children():
                visit(child)
            if isinstance(widget, ChoiceBar):
                widget.refresh()

        visit(self)
        self.settings["accent"] = value
        self.persist()
        self.setup_table_style()
        self.notify(f"{value} theme applied · Your preview is preserved")

    def set_language(self, value):
        self.settings["language"] = value
        if self.persist():
            self.notify("Workspace labels will change after restarting Aegis")

    def save_preferences(self):
        self.settings["verify"] = self.verify_var.get()
        self.settings["duplicates"] = self.duplicate_var.get()
        if hasattr(self, "exclusions"):
            self.settings["exclusions"] = self.exclusions.get().strip()
        if self.persist():
            self.notify("Preferences saved · They apply to your next analysis")

    def strategy_changed(self, value, persist=True):
        hints = {
            "Smart sessions": "Website origins, names & time",
            "File type": "Documents, images, archives & more",
            "By month": "Use each file’s last modified month",
            "Gemini assisted": "Optional AI · API key in Preferences",
        }
        previous = self.settings.get("strategy", "Smart sessions")
        if persist and value == previous:
            return
        if (
            persist
            and value != previous
            and self.organization_plan
            and self.phase == "preview"
        ):
            if not messagebox.askyesno(
                "Replace preview?",
                "Changing the grouping clears your current preview and edits. Continue?",
            ):
                self.strategy.set(previous)
                return
        self.mode_hint.configure(text=hints.get(value, ""))
        self.settings["strategy"] = value
        if persist:
            self.organization_plan, self.warnings = [], []
            self.phase = "empty"
            self.clear_filters()
            self.persist()
            self.notify("Mode changed · Analyze again to create a new preview")

    def task_changed(self, value, persist=True):
        previous = self.settings.get("task", "Files only")
        if persist and value == previous:
            return
        if persist and self.organization_plan and self.phase == "preview":
            if not messagebox.askyesno(
                "Change organization task?",
                "Changing tasks clears the current preview. No items will be moved. Continue?",
            ):
                self.task.set(previous)
                return
        self.settings["task"] = value
        if persist:
            self.organization_plan, self.warnings = [], []
            self.phase = "empty"
            self.clear_filters()
            self.persist()
        self.configure_task_controls()
        if persist:
            self.notify(f"{value} selected · Analyze to build a new preview")

    def configure_task_controls(self):
        if self.task.get() == "Files only":
            self.strategy.configure(
                values=["Smart sessions", "File type", "By month", "Gemini assisted"],
                state="disabled" if self.busy else "normal",
            )
            self.strategy.set(self.settings.get("strategy", "Smart sessions"))
            self.strategy_changed(self.strategy.get(), persist=False)
        else:
            self.strategy.configure(values=["Topic categories"], state="disabled")
            self.strategy.set("Topic categories")
            self.mode_hint.configure(text="Resumes · Company Applications · Software")

    def refresh_recent(self):
        self.recent_paths = [
            p
            for p in self.settings.get("recent_folders", [])
            if isinstance(p, str) and Path(p).is_dir()
        ][:7]
        self.recent_menu.configure(
            values=["Recent folders"]
            + [f"{i+1}. {Path(p).name}" for i, p in enumerate(self.recent_paths)]
        )
        self.recent_menu.set("Recent folders")

    def choose_recent(self, choice):
        if not self.busy and choice != "Recent folders":
            self.set_target(Path(self.recent_paths[int(choice.split(".")[0]) - 1]))
        self.recent_menu.set("Recent folders")

    def change_target_folder(self):
        if self.busy:
            return
        selected = filedialog.askdirectory(
            title="Choose a folder to organize",
            initialdir=self.target_dir or Path.home(),
        )
        if selected:
            self.set_target(Path(selected))

    def set_target(self, path):
        if self.busy:
            return
        try:
            path = checked_root(path)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Folder unavailable", str(exc))
            return
        if path == self.target_dir:
            self.switch_view("Workspace")
            return
        if (
            self.organization_plan
            and self.phase == "preview"
            and not messagebox.askyesno(
                "Replace preview?",
                "Changing folders clears this preview. No items will be moved. Continue?",
            )
        ):
            return
        self.stop_watch()
        self.target_dir = path
        self.switch_view("Workspace")
        self.settings["last_dir"] = str(path)
        self.settings["recent_folders"] = [str(path)] + [
            p for p in self.settings.get("recent_folders", []) if p != str(path)
        ][:6]
        self.organization_plan, self.warnings = [], []
        self.phase = "empty"
        self.search_var.set("")
        self.filter.set("All items")
        self.refresh_recent()
        self.update_folder_label()
        self.render_plan()
        self.persist()
        self.notify("Folder selected · Analyze to see a preview")

    def update_folder_label(self):
        self.folder_label.configure(
            text=(
                f"{self.tr('Selected folder')}: {self.target_dir.name or self.target_dir.anchor}"
                if self.target_dir
                else self.tr("Choose a folder to begin")
            )
        )
        self.folder_path.configure(state="normal")
        self.folder_path.delete(0, "end")
        self.folder_path.insert(
            0, str(self.target_dir) if self.target_dir else "No folder selected"
        )
        self.folder_path.configure(state="readonly")
        self.folder_button.configure(
            text=self.tr("Change folder" if self.target_dir else "Choose folder")
        )
        self.update_folder_status()

    def update_folder_status(self):
        if not self.target_dir:
            text = "No folder selected"
        elif self.busy:
            text = "Working on this folder…"
        elif self.phase == "empty":
            text = "Selected · Not analyzed yet — click Analyze folder"
            if (self.target_dir / JOURNAL).exists():
                text = "Previous organization session found · Analyze to check for new items"
        elif self.phase == "result":
            moved = sum(i["status"] == "Moved" for i in self.organization_plan)
            pending = sum(i["status"] != "Moved" for i in self.organization_plan)
            failed = any(
                i["status"] in {"Skipped", "Not moved", "Conflict"}
                for i in self.organization_plan
            )
            prefix = (
                "Organization stopped"
                if self.result_stopped
                else (
                    "Organization needs review" if failed else "Organization complete"
                )
            )
            text = f"{prefix} · {moved} moved · {pending} left in place"
        elif self.warnings:
            text = "Analysis incomplete · Some items could not be checked — review warnings"
        elif not self.organization_plan and self.already_organized:
            text = "Already organized for this task · No eligible items remain at the top level"
        elif not self.organization_plan:
            text = "No eligible items for this task · Excluded files and existing categories stay in place"
        elif self.ready_items():
            text = f"Preview ready · {len(self.ready_items())} items ready to organize · Nothing moved yet"
        else:
            text = "Review needed · No items selected to move — check excluded items and conflicts"
        mode = self.tr(self.task.get())
        if self.task.get() == "Files only":
            mode += " / " + self.tr(self.strategy.get())
        if self.task.get() != "Folders only":
            preset = (
                self.plan_settings.get("preset", OFF)
                if self.phase != "empty"
                else getattr(self, "active_preset", OFF)
            )
            if preset != OFF:
                mode += f" / {preset}"
        if self.hindi:
            for phrase in (
                "Preview ready",
                "Organization complete",
                "Already organized for this task",
            ):
                text = text.replace(phrase, self.tr(phrase))
        self.folder_state.configure(
            text=f"{mode}  |  {text}" if self.target_dir else text
        )

    def post(self, callback):
        self.events.put(callback)

    def report_progress(self, done, total, message):
        with self.progress_lock:
            self.pending_progress = (done, total, message)

    def drain_events(self):
        for _ in range(40):
            try:
                callback = self.events.get_nowait()
            except queue.Empty:
                break
            try:
                callback()
            except Exception as exc:
                logging.exception("UI update failed")
                self.notify(f"Could not update the view: {exc}")
        with self.progress_lock:
            value, self.pending_progress = self.pending_progress, None
        if value and self.busy:
            done, total, message = value
            self.notify(message[:120])
            if total:
                self.progress.stop()
                self.progress.configure(mode="determinate")
                self.progress.set(done / total)
        if ctk.get_appearance_mode() != self.last_theme:
            self.last_theme = ctk.get_appearance_mode()
            self.setup_table_style()
        self.after(50, self.drain_events)

    def start_worker(self, work, complete, label):
        if self.busy:
            return
        self.busy = True
        self.operation = complete
        self.progress.configure(mode="indeterminate")
        self.progress.start()
        self.cancel_event.clear()
        self.notify(label)
        self.cancel_button.configure(state="normal", text="Cancel")
        self.cancel_button.grid()
        self.progress.grid()
        for widget in self.control_widgets:
            widget.configure(state="disabled")
        self.update_actions()

        def run():
            try:
                result = work()
                self.post(lambda: self.finish_worker(complete, result))
            except AnalysisCancelled:
                self.post(
                    lambda: self.finish_worker(
                        lambda result: self.notify(
                            "Analysis cancelled · No items were moved"
                        ),
                        None,
                    )
                )
            except Exception as exc:
                logging.exception("Operation failed")
                self.post(
                    lambda text=str(exc): self.finish_worker(self.show_error, text)
                )

        threading.Thread(target=run, daemon=False, name="Aegis worker").start()

    def finish_worker(self, complete, result):
        self.busy = False
        self.progress.stop()
        self.progress.configure(mode="determinate")
        with self.progress_lock:
            self.pending_progress = None
        for widget in self.control_widgets:
            widget.configure(state="normal")
        self.configure_task_controls()
        self.cancel_button.configure(state="disabled", text="Cancel")
        self.cancel_button.grid_remove()
        self.progress.grid_remove()
        self.progress.set(0)
        try:
            complete(result)
        finally:
            self.operation = None
            self.update_actions()
            if self.current_view == "History":
                self.refresh_history()

    def show_error(self, text):
        if self.operation == self.execution_done:
            self.result_stopped = True
            self.phase = "result"
            for item in self.ready_items():
                item.update(
                    status="Not moved",
                    error="Operation stopped. Analyze again to retry.",
                )
        elif self.operation == self.undo_done:
            self.phase = "empty"
            self.organization_plan, self.warnings = [], []
        self.notify("Operation stopped · Review the error before continuing")
        self.render_plan()
        messagebox.showerror(
            "Aegis could not finish",
            text + "\n\nExisting recovery records remain available in Recovery.",
        )

    def cancel_operation(self):
        if self.busy:
            self.cancel_event.set()
            self.cancel_button.configure(state="disabled", text="Stopping")
            self.notify("Stopping safely after the current file or network request…")

    def close_app(self):
        if self.busy:
            self.cancel_operation()
            messagebox.showinfo(
                "Stopping safely",
                "Cancellation requested. Wait for the operation to stop, then close the window.",
            )
            return
        self.stop_watch()
        self.destroy()

    def run_analysis(self):
        if self.busy:
            return
        if not self.target_dir:
            self.change_target_folder()
            if not self.target_dir:
                return
        if (
            self.organization_plan
            and self.phase == "preview"
            and not messagebox.askyesno(
                "Refresh preview?",
                "A new analysis replaces current selections and destination edits. Continue?",
            )
        ):
            return
        strategy, key = self.strategy.get(), self.api_entry.get().strip()
        if strategy == "Gemini assisted":
            if not key:
                self.switch_view("Settings")
                self.api_entry.focus_set()
                self.notify(
                    "Enter a Gemini API key, or choose an offline mode in Workspace"
                )
                return
            if not messagebox.askyesno(
                "Use Gemini naming?",
                "Filenames and website origins will be sent to Google Gemini. File contents are not sent. API usage may incur charges. Continue?",
            ):
                return
        self.switch_view("Workspace")
        root = self.target_dir
        options = dict(
            task=self.task.get(),
            strategy=strategy,
            exclusions=self.settings.get("exclusions", ".ini, .tmp, .sys, .lnk"),
            duplicates=self.settings.get("duplicates", True),
            cancel=self.cancel_event,
            progress=self.report_progress,
            api_key=key,
            model=os.environ.get("AEGIS_GEMINI_MODEL", "gemini-2.5-flash"),
        )

        preset = self.active_preset if self.task.get() != "Folders only" else OFF
        snapshot = plan_options(
            self.task.get(),
            self.settings["strategy"],
            options["exclusions"],
            options["duplicates"],
            preset,
            self.presets.get(preset, []),
        )

        def work():
            identity = root_id(root)
            plan, warnings = analyze(root, **options)
            apply_rules(root, plan, snapshot["rules"])
            if identity != root_id(root):
                raise ValueError("Working folder was replaced. Analyze again.")
            organized = (
                not plan and not warnings and has_organized_items(root, options["task"])
            )
            return plan, warnings, organized, snapshot, identity

        self.start_worker(
            work,
            self.analysis_done,
            "Analyzing folder · No items will be moved",
        )

    def analysis_done(self, result):
        self.tree.selection_remove(self.tree.selection())
        (
            self.organization_plan,
            self.warnings,
            self.already_organized,
            self.plan_settings,
            self.plan_root,
        ) = result
        self.phase = "preview"
        self.page = 0
        self.filter.set("All items")
        self.search_var.set("")
        self.render_plan()
        self.notify(
            self.folder_state.cget("text")
            if not self.organization_plan or self.warnings
            else "Review the checked items before organizing. Double-click a row to see its full path."
        )
        if self.warnings:
            messagebox.showwarning(
                "Some items could not be analyzed", "\n".join(self.warnings[:15])
            )

    def schedule_render(self):
        if self.render_after:
            self.after_cancel(self.render_after)
        self.render_after = self.after(180, self.reset_page)

    def reset_page(self):
        if self.render_after:
            self.after_cancel(self.render_after)
        self.render_after = None
        self.page = 0
        self.render_plan()

    def sort_by(self, key):
        self.sort_reverse = not self.sort_reverse if key == self.sort_key else False
        self.sort_key = key
        self.render_plan()

    def change_page(self, delta):
        self.page = max(0, self.page + delta)
        self.render_plan()

    def display_status(self, item):
        if item["status"] != "Will Move":
            return item["status"]
        if not item.get("included", True):
            return "Excluded"
        if item["duplicate"]:
            return "Duplicate"
        return "Review name" if item["confidence"] < 70 else "Ready"

    @staticmethod
    def needs_review(item):
        return item["status"] in {"Skipped", "Conflict", "Not moved"} or (
            item["status"] == "Will Move" and item["confidence"] < 70
        )

    def render_plan(self):
        if not hasattr(self, "tree"):
            return
        selected = set(self.tree.selection())
        self.tree.delete(*self.tree.get_children())
        term, choice = self.search_var.get().casefold().strip(), self.filter.get()

        def match(item):
            if (
                term
                and term
                not in (item["record"].name + " " + item["dest_folder"]).casefold()
            ):
                return False
            if choice == "Rule matches":
                return bool(item.get("rule"))
            if choice == "Attention":
                return self.needs_review(item)
            if choice == "Duplicates":
                return item["duplicate"]
            if choice == "Excluded":
                return not item.get("included", True)
            return True

        indices = [i for i, item in enumerate(self.organization_plan) if match(item)]

        def key(index):
            item = self.organization_plan[index]
            return {
                "name": item["record"].name.casefold(),
                "destination": item["dest_folder"].casefold(),
                "size": item["record"].size,
                "status": self.display_status(item),
                "include": item.get("included", True),
            }[self.sort_key]

        indices.sort(key=key, reverse=self.sort_reverse)
        pages = max(1, (len(indices) + self.PAGE_SIZE - 1) // self.PAGE_SIZE)
        self.page = min(self.page, pages - 1)
        self.visible_indices = indices[
            self.page * self.PAGE_SIZE : (self.page + 1) * self.PAGE_SIZE
        ]
        for row, index in enumerate(self.visible_indices):
            item = self.organization_plan[index]
            status = self.display_status(item)
            tags = ["alternate"] if row % 2 else []
            if status in {"Conflict", "Skipped", "Review name", "Not moved"}:
                tags.append("attention")
            elif status == "Excluded":
                tags.append("excluded")
            elif status == "Moved":
                tags.append("moved")
            self.tree.insert(
                "",
                "end",
                iid=str(index),
                values=(
                    "✓" if item.get("included", True) else "—",
                    (
                        "[Folder] "
                        if getattr(item["record"], "kind", "file") == "folder"
                        else ""
                    )
                    + item["record"].name,
                    item["dest_folder"],
                    human_size(item["record"].size),
                    self.tr(status),
                ),
                tags=tags,
            )
        for iid in selected:
            if self.tree.exists(iid):
                self.tree.selection_add(iid)
        self.page_label.configure(
            text=f"{len(indices):,} items · {self.page+1} / {pages}"
        )
        self.prev_button.configure(state="normal" if self.page else "disabled")
        self.next_button.configure(
            state="normal" if self.page < pages - 1 else "disabled"
        )
        total = len(self.organization_plan)
        ready = self.ready_items()
        attention = sum(map(self.needs_review, self.organization_plan))
        duplicates = sum(item["duplicate"] for item in self.organization_plan)
        self.preview_title.configure(
            text=self.tr(
                "Organization results"
                if self.phase == "result"
                else "Organization preview"
            )
        )
        if self.phase == "result":
            moved = sum(item["status"] == "Moved" for item in self.organization_plan)
            summary = f"{moved:,} moved · {total - moved:,} left in place · {attention:,} need review"
        elif total:
            summary = f"{total:,} items · {len(ready):,} included · {attention:,} need review · {duplicates:,} duplicates"
        elif self.phase == "preview":
            summary = "No moves proposed"
        else:
            summary = "Choose what to organize in settings. Analysis leaves everything in place."
        self.preview_summary.configure(text=summary)
        self.clear_button.configure(
            state="normal" if term or choice != "All items" else "disabled"
        )
        if not indices:
            self.empty.place(relx=0, rely=0, relwidth=1, relheight=1)
            if total:
                title, body = (
                    "No matching items",
                    "Try a different search or filter. Your preview is still here.",
                )
                self.empty_action.configure(
                    text="Clear filters", command=self.clear_filters
                )
            elif self.phase == "empty":
                title, body = (
                    (
                        "Ready to analyze"
                        if self.target_dir
                        else "Choose a folder to start"
                    ),
                    "Preview destinations before you move anything.",
                )
                self.empty_action.configure(
                    text=self.tr(
                        "Analyze folder" if self.target_dir else "Choose a folder"
                    ),
                    command=(
                        self.run_analysis
                        if self.target_dir
                        else self.change_target_folder
                    ),
                )
            else:
                title, body = (
                    (
                        "Review analysis warnings"
                        if self.warnings
                        else (
                            "Already organized for this task"
                            if self.already_organized
                            else "Nothing to move for this task"
                        )
                    ),
                    (
                        "Some items could not be inspected. Check the warnings before retrying."
                        if self.warnings
                        else "Existing categories and excluded items stay in place.\nChoose another task or folder to continue."
                    ),
                )
                self.empty_action.configure(
                    text="Choose another folder", command=self.change_target_folder
                )
            self.empty_title.configure(text=self.tr(title))
            self.empty_text.configure(text=body)
        else:
            self.empty.place_forget()
        self.inspect_selection()
        self.update_actions()

    def clear_filters(self):
        self.search_var.set("")
        self.filter.set("All items")
        self.reset_page()

    def ready_items(self):
        return [
            item
            for item in self.organization_plan
            if item.get("included", True) and item["status"] == "Will Move"
        ]

    def update_actions(self):
        if not hasattr(self, "execute_button"):
            return
        self.update_folder_status()
        self.save_button.configure(
            state=(
                "normal"
                if self.phase == "preview" and self.organization_plan and not self.busy
                else "disabled"
            )
        )
        self.resume_button.configure(
            state=(
                "normal"
                if self.target_dir
                and not self.busy
                and plan_path(self.target_dir).is_file()
                else "disabled"
            )
        )
        self.watch_button.configure(
            state="normal" if self.target_dir and not self.busy else "disabled"
        )
        ready = self.ready_items()
        can_move = bool(ready) and self.phase == "preview" and not self.busy
        self.execute_button.configure(
            state="normal" if can_move else "disabled",
            text=(
                (
                    f"{self.tr('Organize items')} ({len(ready):,})"
                    if self.hindi
                    else f"Organize {len(ready):,} items"
                )
                if ready
                else self.tr("Organize items")
            ),
        )
        if self.phase == "result":
            count = sum(item["status"] == "Moved" for item in self.organization_plan)
            self.selection_summary.configure(
                text=f"{count:,} moved · Analyze again for a new plan."
            )
        else:
            hidden = self.off_page_count(ready)
            note = (
                f"{hidden:,} included outside this page"
                if hidden
                else "No files are deleted"
            )
            self.selection_summary.configure(
                text=f'{len(ready):,} included · {human_size(sum(item["record"].size for item in ready))} · {note}'
            )
        recoverable = bool(self.target_dir and (self.target_dir / JOURNAL).exists())
        self.undo_button.configure(
            state="normal" if recoverable and not self.busy else "disabled"
        )
        self.export_button.configure(
            state="normal" if self.organization_plan and not self.busy else "disabled"
        )
        self.empty_action.configure(state="disabled" if self.busy else "normal")
        for button in self.bulk_buttons:
            button.configure(
                state=(
                    "normal"
                    if self.visible_indices
                    and self.phase == "preview"
                    and not self.busy
                    else "disabled"
                )
            )
        self.analyze_button.configure(
            state="disabled" if self.busy else "normal",
            text=self.tr(
                "Refresh preview" if self.phase == "preview" else "Analyze folder"
            ),
        )
        self.edit_button.configure(
            state=(
                "normal" if self.selected_indices() and not self.busy else "disabled"
            )
        )

    def selected_indices(self):
        return [int(iid) for iid in self.tree.selection()]

    def off_page_count(self, ready):
        shown = {id(self.organization_plan[i]) for i in self.visible_indices}
        return sum(id(item) not in shown for item in ready)

    def select_page(self, event=None):
        self.tree.selection_set(self.tree.get_children())
        return "break"

    def read_selection(self, event=None):
        indices = self.selected_indices()
        if indices and not self.busy:
            item = self.organization_plan[indices[0]]
            messagebox.showinfo(
                self.tr("Details / edit"),
                f"{item['record'].name}\n{self.tr('Destination folder')} · {item['dest_folder']}\n{self.tr(self.display_status(item))}\n{item.get('error') or item['reason']}",
            )
        return "break"

    def inspect_selection(self, event=None):
        indices = self.selected_indices()
        if indices and self.tree.focus_get() == self.tree:
            item = self.organization_plan[indices[0]]
            announce(
                self.tree,
                f"{item['record'].name}, {item['dest_folder']}, {self.tr(self.display_status(item))}",
            )
        self.edit_button.configure(
            state="normal" if indices and not self.busy else "disabled"
        )
        self.destination_var.set(
            self.organization_plan[indices[0]]["dest_folder"] if indices else ""
        )

    def on_table_click(self, event):
        if (
            self.tree.identify_column(event.x) == "#1"
            and self.tree.identify_region(event.x, event.y) == "cell"
        ):
            iid = self.tree.identify_row(event.y)
            if iid:
                self.tree.selection_set(iid)
                self.toggle_selected()
                return "break"

    def open_editor(self, event=None):
        if (
            event
            and event.num == 1
            and (
                self.tree.identify_region(event.x, event.y) != "cell"
                or self.tree.identify_column(event.x) == "#1"
            )
        ):
            return "break"
        indices = self.selected_indices()
        if self.busy or not indices:
            return "break"
        if self.edit_dialog and self.edit_dialog.winfo_exists():
            self.edit_dialog.lift()
            return "break"
        dialog = self.edit_dialog = ctk.CTkToplevel(self)
        editable = self.phase == "preview"
        dialog.title("Item details · Aegis")
        scale = self._get_window_scaling()
        x = max(
            0,
            min(
                int(self.winfo_rootx() + (self.winfo_width() - 680 * scale) / 2),
                int(self.winfo_screenwidth() - 680 * scale),
            ),
        )
        y = max(
            0,
            min(
                int(self.winfo_rooty() + (self.winfo_height() - 540 * scale) / 2),
                int(self.winfo_screenheight() - 580 * scale),
            ),
        )
        dialog.geometry(f"680x540+{x}+{y}")
        dialog.minsize(620, 500)
        dialog.resizable(True, True)
        dialog.configure(fg_color=BG)
        dialog.transient(self)
        item = self.organization_plan[indices[0]]
        actions = ctk.CTkFrame(dialog, fg_color="transparent")
        actions.pack(side="bottom", fill="x", padx=28, pady=18)
        self.label(
            dialog, "Review destination" if editable else "Organization result", "h2"
        ).pack(anchor="w", padx=28, pady=(28, 8))
        self.label(
            dialog,
            (
                item["record"].name
                if len(indices) == 1
                else f"{len(indices)} items selected"
            ),
            "bold",
            wraplength=550,
        ).pack(anchor="w", padx=28)
        self.label(
            dialog,
            "Items keep their original names. Folders keep everything inside them.",
            "small",
            MUTED,
            wraplength=550,
        ).pack(anchor="w", padx=28, pady=(8, 24))
        self.label(dialog, "Destination folder name", "bold").pack(anchor="w", padx=28)
        self.editor_entry = ctk.CTkEntry(
            dialog,
            height=44,
            font=self.fonts["body"],
            fg_color=CARD,
            border_color=BORDER,
        )
        self.editor_entry.pack(fill="x", padx=28, pady=8)
        common = {self.organization_plan[i]["dest_folder"] for i in indices}
        self.editor_entry.insert(0, item["dest_folder"] if len(common) == 1 else "")
        if not editable:
            self.editor_entry.configure(state="readonly")
        self.editor_error = self.label(
            dialog,
            (
                ""
                if len(common) == 1
                else (
                    "Multiple destinations selected. Enter a name to apply to all."
                    if editable
                    else "These items have different destinations."
                )
            ),
            "small",
            MUTED,
            wraplength=610,
            justify="left",
        )
        self.editor_error.pack(anchor="w", padx=28)
        for caption, path in (
            ("Original path", item["record"].path),
            (
                "Destination path",
                self.target_dir / item["dest_folder"] / item["record"].name,
            ),
        ):
            self.label(
                dialog,
                caption if len(indices) == 1 else caption + " (first item)",
                "small",
                MUTED,
            ).pack(anchor="w", padx=28)
            entry = ctk.CTkEntry(
                dialog, height=28, fg_color=CARD, border_width=0, text_color=TEXT
            )
            entry.insert(0, str(path))
            entry.configure(state="readonly")
            entry.pack(fill="x", padx=28, pady=(0, 4))
        self.label(
            dialog,
            f"Status: {self.display_status(item)} · {human_size(item['record'].size)}\n{item.get('error') or item['reason']}",
            "small",
            MUTED,
            wraplength=550,
            justify="left",
        ).pack(anchor="w", padx=28, pady=(0, 8))
        if editable:
            self.editor_preview = entry
            self.editor_entry.bind(
                "<KeyRelease>", lambda event: self.preview_destination(item)
            )
        if editable:
            self.button(
                actions,
                "Apply destination",
                self.apply_editor_destination,
                primary=True,
            ).pack(side="right")
        if (
            len(indices) == 1
            and item["record"].kind == "file"
            and item["record"].path.suffix.lower() in SUPPORTED
        ):
            self.button(
                actions, "Preview content", lambda: self.show_content(item)
            ).pack(side="left")
        self.button(actions, "Close", self.close_editor).pack(side="right", padx=10)
        dialog.protocol("WM_DELETE_WINDOW", self.close_editor)
        dialog.bind("<Escape>", lambda event: self.close_editor())
        if editable:
            self.editor_entry.bind(
                "<Return>", lambda event: self.apply_editor_destination()
            )
        dialog.after(
            100,
            lambda: (
                (dialog.grab_set(), self.editor_entry.focus_set())
                if dialog.winfo_exists()
                else None
            ),
        )
        return "break"

    def preview_destination(self, item):
        try:
            name = validate_folder(self.editor_entry.get().strip())
            path = str(self.target_dir / name / item["record"].name)
        except ValueError:
            path = ""
        self.editor_preview.configure(state="normal")
        self.editor_preview.delete(0, "end")
        self.editor_preview.insert(0, path)
        self.editor_preview.xview_moveto(1)
        self.editor_preview.configure(state="readonly")
        self.editor_error.configure(text="")

    def apply_editor_destination(self):
        self.destination_var.set(self.editor_entry.get())
        if self.update_file_destination():
            self.close_editor()

    def close_editor(self):
        if self.edit_dialog:
            self.edit_dialog.grab_release()
            self.edit_dialog.destroy()
            self.edit_dialog = None

    def context_menu(self, event):
        if self.busy:
            return
        row = self.tree.identify_row(event.y)
        if not row:
            return
        if row not in self.tree.selection():
            self.tree.selection_set(row)
        menu = tk.Menu(self, tearoff=False)
        state = "normal" if self.phase == "preview" else "disabled"
        menu.add_command(label="Item details / edit…", command=self.open_editor)
        menu.add_command(
            label="Include / exclude", command=self.toggle_selected, state=state
        )
        menu.add_separator()
        menu.add_command(label="Show in Explorer", command=self.reveal_selection)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def toggle_selected(self):
        if self.busy or self.phase != "preview":
            return "break"
        indices = [
            i
            for i in self.selected_indices()
            if self.organization_plan[i]["status"] == "Will Move"
        ]
        include = not all(
            self.organization_plan[i].get("included", True) for i in indices
        )
        for index in indices:
            item = self.organization_plan[index]
            if item["status"] == "Will Move":
                item["included"] = include
        self.render_plan()
        return "break"

    def set_visible(self, include):
        if self.busy or self.phase != "preview":
            return
        for index in self.visible_indices:
            if self.organization_plan[index]["status"] == "Will Move":
                self.organization_plan[index]["included"] = include
        self.render_plan()

    def update_file_destination(self):
        if self.busy or self.phase != "preview":
            return
        indices = self.selected_indices()
        if not indices:
            self.notify("Select one or more items before editing a destination")
            return
        try:
            name = validate_folder(self.destination_var.get().strip())
            folder = self.target_dir / name
            if folder.resolve().parent != self.target_dir.resolve():
                raise ValueError("The destination must stay inside the working folder.")
            if folder.exists() and is_link(folder):
                raise ValueError("Choose a regular folder, not a link or junction.")
            selected = set(indices)
            if any(
                item["record"].path == folder
                and (
                    i in selected
                    or (item["status"] == "Will Move" and item.get("included", True))
                )
                for i, item in enumerate(self.organization_plan)
            ):
                raise ValueError(
                    "This destination is also being moved. Exclude that folder or choose another parent."
                )
        except (ValueError, OSError) as exc:
            if self.edit_dialog:
                self.editor_error.configure(
                    text=str(exc), text_color=("#9A3412", "#FDBA74")
                )
            else:
                messagebox.showerror("Invalid folder name", str(exc))
            return
        for index in indices:
            item = self.organization_plan[index]
            conflict = destination_error(self.target_dir, name, item["record"].name)
            item.update(
                dest_folder=name,
                reason="Destination chosen by you",
                confidence=100,
                status="Conflict" if conflict else "Will Move",
                error=conflict,
                included=not conflict,
            )
        self.render_plan()
        self.notify(f"Destination updated for {len(indices)} items")
        return True

    def reveal_selection(self):
        indices = self.selected_indices()
        if not indices or not self.target_dir:
            return
        item = self.organization_plan[indices[0]]
        folder = (
            self.target_dir / item["dest_folder"]
            if item["status"] == "Moved"
            else self.target_dir
        )
        if folder.is_dir():
            os.startfile(str(folder))

    def run_execution(self):
        if self.busy or self.phase != "preview":
            return
        plan = self.ready_items()
        if not plan:
            return
        count = len({item["dest_folder"].casefold() for item in plan})
        hidden = self.off_page_count(plan)
        extra = (
            f"\n\nThis includes {hidden:,} items outside the current page or filter."
            if hidden
            else ""
        )
        if not messagebox.askyesno(
            "Organize these items?",
            f"Move {len(plan):,} items into {count:,} folders?{extra}\n\n{self.target_dir}\n\nExisting destinations will be skipped. You can undo this session in Recovery.",
        ):
            return
        root = self.target_dir
        verify = self.verify_var.get()

        def work():
            if self.plan_root != root_id(root):
                raise ValueError("Folder was replaced. Analyze again.")
            count, errors = execute_plan(
                root, plan, self.report_progress, self.cancel_event, verify=verify
            )
            self.record_history(
                "Organize", root, count, len(errors), self.cancel_event.is_set()
            )
            return count, errors

        self.start_worker(
            work,
            self.execution_done,
            "Organizing · Saving recovery records before each move",
        )

    def record_history(self, action, root, count, failures, cancelled):
        try:
            history = load_json(self.history_path, [])
            history.append(
                {
                    "date": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "target": str(root),
                    "action": action,
                    "files_moved": count,
                    "failures": failures,
                    "cancelled": cancelled,
                }
            )
            save_json(self.history_path, history[-1000:])
        except OSError:
            logging.exception("Activity history could not be saved")

    def execution_done(self, result):
        count, errors = result
        self.result_stopped = self.cancel_event.is_set()
        for item in self.organization_plan:
            if item["status"] == "Will Move" and item.get("included", True):
                item["status"] = "Not moved"
        self.phase = "result"
        self.clear_filters()
        self.notify(self.folder_state.cget("text"))
        if errors:
            messagebox.showwarning(
                "Some items stayed in place",
                "\n".join(errors[:12])
                + "\n\nSelect a skipped file to see its reason, or export the full CSV report.",
            )

    def run_undo(self, journal=None):
        if self.busy or not self.target_dir:
            return
        journal = Path(journal) if journal else self.target_dir / JOURNAL
        if not journal.exists():
            self.notify("No recovery session is available in this folder")
            return
        if not messagebox.askyesno(
            "Restore this session?",
            "Return files to their original locations?\n\nExisting or modified files will be left untouched. Recover newer sessions first if they involve the same files.",
        ):
            return
        root = self.target_dir

        def work():
            count, errors = undo(root, journal, self.report_progress, self.cancel_event)
            self.record_history(
                "Restore", root, count, len(errors), self.cancel_event.is_set()
            )
            return count, errors

        self.start_worker(work, self.undo_done, "Restoring original file locations")

    def undo_done(self, result):
        count, errors = result
        self.organization_plan, self.warnings = [], []
        self.phase = "empty"
        self.clear_filters()
        prefix = (
            "Stopped safely"
            if self.cancel_event.is_set()
            else ("Recovery needs review" if errors else "Recovery complete")
        )
        self.notify(f"{prefix} · {count:,} items restored · {len(errors):,} conflicts")
        if errors:
            messagebox.showwarning(
                "Recovery needs attention",
                "\n".join(errors[:12])
                + "\n\nThe session has been kept so you can retry.",
            )

    def refresh_history(self):
        if not hasattr(self, "recovery_list"):
            return
        for widget in self.recovery_list.winfo_children():
            widget.destroy()
        self.recovery_target.configure(
            text=(
                str(self.target_dir)
                if self.target_dir
                else "Choose a working folder in Workspace first."
            )
        )
        sessions = recovery_sessions(self.target_dir) if self.target_dir else []
        self.label(self.recovery_list, "Available recovery sessions", "h2").pack(
            anchor="w", padx=4, pady=(4, 12)
        )
        if not sessions:
            self.label(
                self.recovery_list,
                "Nothing to restore yet. Completed moves will appear here.",
                color=MUTED,
            ).pack(anchor="w", padx=4, pady=12)
        for path in sessions[:100]:
            card = self.card(self.recovery_list)
            card.pack(fill="x", pady=5)
            card.grid_columnconfigure(0, weight=1)
            label = "Latest session" if path.name == JOURNAL else "Earlier session"
            stamp = datetime.fromtimestamp(path.stat().st_mtime).strftime(
                "%d %b %Y · %H:%M"
            )
            self.label(card, label, "bold").grid(
                row=0, column=0, sticky="w", padx=18, pady=(12, 0)
            )
            self.label(card, stamp + recovery_progress(path), "small", MUTED).grid(
                row=1, column=0, sticky="w", padx=18, pady=(0, 12)
            )
            button = self.button(
                card,
                "Restore session",
                lambda path=path: self.run_undo(path),
                width=140,
            )
            button.grid(row=0, column=1, rowspan=2, padx=18)
            button.configure(state="disabled" if self.busy else "normal")
        self.label(self.recovery_list, "Recent activity", "h2").pack(
            anchor="w", padx=4, pady=(26, 12)
        )
        history = load_json(self.history_path, [])
        local = [
            item
            for item in history
            if isinstance(item, dict)
            and self.target_dir
            and item.get("target") == str(self.target_dir)
        ]
        if not local:
            self.label(
                self.recovery_list,
                "Activity for this folder appears after your first run.",
                color=MUTED,
            ).pack(anchor="w", padx=4)
        for item in reversed(local[-30:]):
            suffix = " · cancelled" if item.get("cancelled") else ""
            text = f'{item.get("date", "")}    {item.get("action", "Organize")}    {item.get("files_moved",0)} items · {item.get("failures",0)} skipped{suffix}'
            self.label(self.recovery_list, text, color=MUTED).pack(
                anchor="w", padx=4, pady=4
            )

    def export_plan(self, destination=None):
        if self.busy or not self.organization_plan:
            return
        path = destination or filedialog.asksaveasfilename(
            title="Export organization report",
            defaultextension=".csv",
            initialfile="Aegis-report.csv",
            filetypes=[("CSV report", "*.csv")],
        )
        if not path:
            return

        try:
            write_report(
                self.target_dir, self.organization_plan, path, self.display_status
            )
            self.notify(f"Report exported · {Path(path).name}")
        except (OSError, ValueError) as exc:
            messagebox.showerror("Could not export report", str(exc))


if __name__ == "__main__":
    AegisAgentApp().mainloop()
