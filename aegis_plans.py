"""Offline, ordered file rules and local, revalidated workspace snapshots."""

from datetime import date, datetime
from fnmatch import fnmatchcase
import hashlib
import json
from pathlib import Path
from aegis_core import (
    checked_root,
    data_dir,
    destination_error,
    save_json,
    validate_folder,
)
from aegis_analysis import analyze
from aegis_folders import TASKS

FIELDS = ("extension", "pattern", "after", "before", "minimum", "maximum", "folder")
STRATEGIES = ("Smart sessions", "File type", "By month", "Gemini assisted")


def normalize_rules(rows):
    if not isinstance(rows, list) or len(rows) > 100:
        raise ValueError("A preset supports up to 100 rules.")
    result, seen = [], set()
    for row in rows:
        if not isinstance(row, dict) or any(
            not isinstance(row.get(k, ""), str) for k in FIELDS
        ):
            raise ValueError("Invalid rule fields.")
        r = {k: row.get(k, "").strip() for k in FIELDS}
        validate_folder(r["folder"])
        ext = r["extension"].lower().lstrip(".")
        if ext and any(c in ext for c in " ,;/\\?*:"):
            raise ValueError("Use one extension such as pdf.")
        r["extension"] = "." + ext if ext else ""
        r["pattern"] = r["pattern"].casefold()
        if any(c in r["pattern"] for c in "/\\:") or len(r["pattern"]) > 180:
            raise ValueError("Use a filename pattern such as *invoice*.")
        for key in ("after", "before"):
            if r[key]:
                try:
                    r[key] = date.fromisoformat(r[key]).isoformat()
                except ValueError:
                    raise ValueError("Use dates in YYYY-MM-DD format.") from None
        for key in ("minimum", "maximum"):
            if r[key]:
                if not r[key].isdecimal() or len(r[key]) > 15:
                    raise ValueError("Sizes must be whole, non-negative KiB values.")
                r[key] = str(int(r[key]))
        if (r["before"] and r["before"] < r["after"]) or (
            r["maximum"] and int(r["maximum"]) < int(r["minimum"] or 0)
        ):
            raise ValueError("End of range must be at least the start.")
        conditions = tuple(r[k] for k in FIELDS[:-1])
        if not any(conditions):
            raise ValueError("Set at least one matching condition.")
        if conditions in seen:
            raise ValueError("These conditions already have a destination.")
        seen.add(conditions)
        result.append(r)
    return result


def matches(record, r):
    if getattr(record, "kind", "file") != "file":
        return False
    name = record.name.casefold()
    if not name.endswith(r["extension"]) or not fnmatchcase(name, r["pattern"] or "*"):
        return False
    if (
        r["minimum"]
        and record.size < int(r["minimum"]) * 1024
        or r["maximum"]
        and record.size > int(r["maximum"]) * 1024
    ):
        return False
    stamp = datetime.fromtimestamp(record.time).date().isoformat()
    return r["after"] <= stamp and (not r["before"] or stamp <= r["before"])


def apply_rules(root, plan, rows):
    rules = normalize_rules(rows)
    if not rules:
        return
    moving = {
        i["record"].path for i in plan if i["record"].kind == "folder" and i["included"]
    }
    for item in plan:
        record = item["record"]
        if item["duplicate"] or record.kind != "file":
            continue
        hits = [j for j, r in enumerate(rules, 1) if matches(record, r)]
        if not hits:
            continue
        folder = rules[hits[0] - 1]["folder"]
        error = destination_error(root, folder, record.name)
        if root / folder in moving:
            error = "This parent is also moving. Choose a different destination."
        competing = any(
            rules[n - 1]["folder"].casefold() != folder.casefold() for n in hits[1:]
        )
        reason = f"Rule {hits[0]} matched."
        if competing:
            reason += f" Other matching rules ({', '.join(map(str,hits[1:]))}) disagree. First rule wins. Check before including."
        item.update(
            dest_folder=folder,
            rule=hits[0],
            reason=reason,
            confidence=50 if competing else 100,
            included=not (error or competing),
            status="Conflict" if error else "Will Move",
            error=error,
            topic_parent=True,
        )


def root_id(root):
    info = checked_root(root).stat()
    return [info.st_dev, info.st_ino, info.st_birthtime_ns]


def plan_path(root):
    key = hashlib.sha256(str(root).casefold().encode()).hexdigest()
    return data_dir() / "plans" / (key + ".json")


def identity(record):
    return [record.kind, record.identity, getattr(record, "tree_signature", None)]


def plan_options(task, strategy, exclusions, duplicates, preset, rules):
    if (
        task not in TASKS
        or strategy not in STRATEGIES
        or not isinstance(exclusions, str)
        or not isinstance(duplicates, bool)
        or not isinstance(preset, str)
    ):
        raise ValueError("Invalid plan options.")
    return dict(
        task=task,
        strategy=strategy,
        exclusions=exclusions,
        duplicates=duplicates,
        preset=preset,
        rules=normalize_rules(rules),
    )


def save_plan(root, plan, options, folder_id):
    if not plan or folder_id != root_id(root):
        raise ValueError("Folder changed or preview is empty. Analyze again.")
    items = {
        i["record"].name: dict(
            identity=identity(i["record"]),
            folder=validate_folder(i["dest_folder"]),
            included=bool(i["included"] and i["status"] == "Will Move"),
            topic=bool(i.get("topic_parent")),
            duplicate=i["duplicate"],
        )
        for i in plan
    }
    save_json(
        plan_path(root),
        dict(
            version=1,
            root=str(root),
            folder_id=folder_id,
            options=plan_options(**options),
            items=items,
        ),
    )


def resume_plan(root, cancel=None, progress=None):
    root = checked_root(root)
    try:
        doc = json.loads(plan_path(root).read_text(encoding="utf-8"))
        if (
            doc["version"] != 1
            or Path(doc["root"]) != root
            or doc["folder_id"] != root_id(root)
        ):
            raise ValueError("This saved plan belongs to a different folder or drive.")
        options = plan_options(**doc["options"])
        saved = doc["items"]
        if not isinstance(saved, dict) or not saved:
            raise ValueError("Empty saved plan.")
        # Rebuild the inventory locally. Restoring Gemini names never sends a new request.
        plan, warnings = analyze(
            root,
            task=options["task"],
            strategy="File type",
            exclusions=options["exclusions"],
            duplicates=options["duplicates"],
            cancel=cancel,
            progress=progress,
        )
        if warnings or set(saved) != {i["record"].name for i in plan}:
            raise ValueError(
                "Folder inventory changed or is unavailable. Analyze again."
            )
        apply_rules(root, plan, options["rules"])
        parents = set()
        for item in plan:
            record = item["record"]
            entry = saved[record.name]
            if (
                entry["identity"] != identity(record)
                or entry["duplicate"] != item["duplicate"]
            ):
                raise ValueError(f"{record.name} changed. Analyze again.")
            folder = validate_folder(entry["folder"])
            error = destination_error(root, folder, record.name)
            if not isinstance(entry["included"], bool) or not isinstance(
                entry["topic"], bool
            ):
                raise ValueError("Invalid saved selection.")
            if entry["included"] and error:
                raise ValueError(
                    f"{record.name} has a destination conflict. Analyze again."
                )
            item.update(
                dest_folder=folder,
                included=entry["included"],
                topic_parent=entry["topic"],
                status="Conflict" if error else "Will Move",
                error=error,
                reason="Restored from your saved preview. Review before moving.",
            )
            if entry["included"]:
                parents.add(root / folder)
        if any(i["included"] and i["record"].path in parents for i in plan):
            raise ValueError("A saved destination would also move.")
        return plan, options, doc["folder_id"]
    except (AttributeError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError("Saved plan is damaged. Analyze this folder again.") from exc
