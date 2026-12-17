"""Export a complete, spreadsheet-friendly preview without changing planned items."""

import csv
import os
from pathlib import Path

from aegis_core import atomic_text, is_link


def _cell(value):
    text = str(value)
    if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(
        ("\t", "\r", "\n")
    ):
        return "'" + text
    return text


def write_report(root, plan, path, display_status):
    target = Path(path)
    if target.suffix.lower() != ".csv" or os.path.isreserved(target.name):
        raise ValueError("Choose a valid .csv report name.")
    if os.path.lexists(target) and (is_link(target) or not target.is_file()):
        raise ValueError("Choose a regular CSV file.")
    target = target.resolve()
    root = Path(root).resolve()
    if target.is_relative_to(root):
        for item in plan:
            source = item["record"].path
            dest = root / item["dest_folder"] / source.name
            if target.is_relative_to(source) or target.is_relative_to(dest):
                raise ValueError(
                    "This report would change an item in the plan. Save it elsewhere."
                )
    with atomic_text(target, encoding="utf-8-sig") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "Item",
                "Type",
                "Source",
                "Destination path",
                "Bytes",
                "Included",
                "Status",
                "Reason",
            ]
        )
        for item in plan:
            record = item["record"]
            writer.writerow(
                [
                    _cell(record.name),
                    getattr(record, "kind", "file"),
                    _cell(record.path),
                    _cell(root / item["dest_folder"] / record.name),
                    record.size,
                    item.get("included", True),
                    display_status(item),
                    _cell(item.get("error") or item["reason"]),
                ]
            )
