"""Conservative topic planning for intact folders and related loose files."""

from collections import Counter
import os
from pathlib import Path
import re
import sys
import unicodedata

from aegis_core import (
    settings_path,
    checked_root,
    destination_error,
    fingerprint,
    folder_snapshot,
    is_link,
    validate_folder,
    load_categories,
)

TASKS = ("Files only", "Folders only", "Files & folders")
TOPICS = (
    "Resumes",
    "Company Applications",
    "Software",
    "Projects",
    "Learning Materials",
    "Financial Documents",
    "Photos and Images",
    "Videos",
    "Audio",
    "Documents",
    "Spreadsheets",
    "Presentations",
    "Archives",
    "Other files",
    "Review - Unclassified",
    "Review - Duplicates",
    "Code",
    "Images",
    "Video",
    "Installers",
)


def words(name):
    name = re.sub(r"([a-z])([A-Z])", r"\1 \2", name)
    name = re.sub(
        r"([A-Za-z])([0-9])|([0-9])([A-Za-z])",
        lambda m: " ".join(p for p in m.groups() if p),
        name,
    )
    name = unicodedata.normalize("NFKD", name)
    name = "".join(c for c in name if not unicodedata.combining(c))
    return " ".join(re.findall(r"[a-z0-9]+", name.casefold()))


RULES = (
    (
        "Company Applications",
        r"\b(company applications?|job applications?|application confirmations?|interviews?|recruitment|recruiter|cover letters?|offer letters?|job search|job offers?|placements?)\b",
    ),
    ("Resumes", r"\b(resumes?|cvs?|curriculum vitae)\b"),
    ("Software", r"\b(software|installers?|setup|drivers?|utilities|programs?)\b"),
    ("Projects", r"\b(projects?|repositories|repository|repos?|source code)\b"),
    (
        "Learning Materials",
        r"\b(courses?|tutorials?|learning|training|lectures?|study|certifications?)\b",
    ),
    (
        "Financial Documents",
        r"\b(invoices?|receipts?|tax|taxes|bank statements?|financial|finance|payslips?|salary|budgets?)\b",
    ),
    ("Photos and Images", r"\b(photos?|images?|pictures?|screenshots?|wallpapers?)\b"),
    ("Videos", r"\b(videos?|movies?|recordings?)\b"),
    ("Audio", r"\b(audio|music|songs?|podcasts?)\b"),
)


def topic(name):
    normalized = words(name)
    matches = [
        category for category, pattern in RULES if re.search(pattern, normalized)
    ]
    # 'Software applications' should not become job application paperwork.
    if "Software" in matches and not re.search(
        r"\b(job|company|interview|recruitment)\b", normalized
    ):
        return (
            "Software" if set(matches) <= {"Software", "Company Applications"} else None
        )
    if len(matches) > 1 and not set(matches) <= {"Company Applications", "Resumes"}:
        return None
    return matches[0] if matches else None


class FolderRecord:
    kind = "folder"
    ext = "Folder"
    domain = None

    def __init__(self, path, cancel=None):
        self.path = Path(path)
        self.name = self.path.name
        self.identity = fingerprint(path)
        self.time = self.path.stat().st_mtime
        snapshot = folder_snapshot(path, cancel)
        self.tree_signature = snapshot["signature"]
        self.size = snapshot["size"]
        self.entry_count = snapshot["entries"]
        self.sample_names = snapshot["names"]


def classify_folder(record):
    direct = topic(record.name)
    if direct:
        return (
            direct,
            90,
            f"Folder name indicates {direct}. Original name and internal structure are preserved.",
        )
    evidence = Counter()
    for name in record.sample_names:
        inferred = topic(name)
        if not inferred and Path(name).suffix.lower() in {".exe", ".msi", ".msix"}:
            inferred = "Software"
        if inferred:
            evidence[inferred] += 1
    if evidence:
        ordered = evidence.most_common()
        winner, count = ordered[0]
        # Mixed folders should not be silently filed under a misleading category.
        if count / max(1, len(record.sample_names)) >= 0.6 and (
            len(ordered) == 1 or count > ordered[1][1]
        ):
            return (
                winner,
                80,
                f"{count} of {len(record.sample_names)} inspected entry names indicate {winner}. Contents stay together.",
            )
    return (
        "Review - Unclassified",
        40,
        "Purpose is unclear or mixed. Choose a meaningful parent category to include this folder; nothing inside is rearranged.",
    )


def analyze_folders(
    root, task, exclusions="", cancel=None, progress=None, duplicates=True
):
    from aegis_analysis import analyze, AnalysisCancelled, category

    root = checked_root(root)
    excluded = {p.strip().casefold() for p in exclusions.split(",") if p.strip()}
    canonical = {name.casefold() for name in TOPICS}
    canonical.update(name.casefold() for name in load_categories(root))
    protected = [
        Path(sys.executable).resolve(),
        settings_path().resolve(),
        Path(__file__).resolve().parent,
    ]
    warnings, plan = [], []

    def checkpoint():
        if cancel and cancel.is_set():
            raise AnalysisCancelled()

    if task == "Files & folders":
        plan, warnings = analyze(
            root,
            strategy="File type",
            exclusions=exclusions,
            duplicates=duplicates,
            cancel=cancel,
            progress=progress,
        )
        for item in plan:
            if not item["duplicate"]:
                inferred = topic(item["record"].name)
                folder = inferred or category(item["record"])
                folder = {
                    "Installers": "Software",
                    "Images": "Photos and Images",
                    "Video": "Videos",
                }.get(folder, folder)
                item.update(
                    dest_folder=folder,
                    reason=f"Related loose file grouped under {folder}.",
                    confidence=90 if inferred else 100,
                )
    with os.scandir(root) as stream:
        folders = []
        for entry in stream:
            checkpoint()
            try:
                if entry.is_dir(follow_symlinks=False):
                    folders.append(Path(entry.path))
            except OSError as exc:
                warnings.append(f"{entry.name}: {exc}")
        folders.sort(key=lambda p: p.name.casefold())
    for index, path in enumerate(folders):
        checkpoint()
        if path.name.startswith(".") or path.name.casefold() in excluded:
            continue
        if path.name.casefold() in canonical:
            continue  # Existing parent categories stay in place on repeated runs.
        if progress:
            progress(index, len(folders), f"Inspecting folder safely · {path.name}")
        try:
            if is_link(path):
                warnings.append(
                    f"{path.name}: linked folder or junction left untouched"
                )
                continue
            resolved = path.resolve()
            if any(p == resolved or resolved in p.parents for p in protected):
                warnings.append(
                    f"{path.name}: application/settings folder left untouched"
                )
                continue
            record = FolderRecord(path, cancel)
            folder, confidence, reason = classify_folder(record)
            plan.append(
                dict(
                    record=record,
                    dest_folder=folder,
                    confidence=confidence,
                    reason=reason,
                    duplicate=False,
                    included=confidence >= 80,
                    status="Will Move",
                    error="",
                )
            )
        except InterruptedError:
            raise AnalysisCancelled()
        except (OSError, ValueError) as exc:
            warnings.append(f"{path.name}: {exc}")
    # Recheck destinations after semantic classification, including cross-plan dependencies.
    source_folders = {
        item["record"].path.resolve()
        for item in plan
        if getattr(item["record"], "kind", "file") == "folder"
    }
    for item in plan:
        item["topic_parent"] = True
        parent = root / validate_folder(item["dest_folder"])
        error = destination_error(root, item["dest_folder"], item["record"].name)
        if parent in source_folders:
            error = "Parent category is also a folder in this preview; choose another parent or exclude it."
        if item["record"].kind == "file":
            item["included"] = not error
        item["status"] = "Conflict" if error else "Will Move"
        item["error"] = error
        if error:
            item["included"] = False
    checkpoint()
    return plan, warnings
