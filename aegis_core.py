"""Windows file operations with durable recovery and no overwrite semantics."""

import json
import os
import re
import sys
import tempfile
import hashlib
import stat as stat_module
from contextlib import ExitStack, contextmanager
from datetime import datetime
from pathlib import Path

EXECUTABLE = Path(sys.executable).resolve()


def settings_path():
    return Path(
        os.environ.get("AEGIS_DATA_DIR")
        or Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Aegis"
    )


def data_dir():
    path = settings_path()
    path.mkdir(parents=True, exist_ok=True)
    return path


def load_json(path, default):
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
        return value if isinstance(value, type(default)) else default
    except (OSError, ValueError):
        return default


@contextmanager
def atomic_text(path, encoding="utf-8"):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".aegis-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="") as stream:
            yield stream
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def save_json(path, value):
    with atomic_text(path) as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)


def validate_folder(name):
    if (
        not isinstance(name, str)
        or not name
        or name in {".", ".."}
        or name.casefold().startswith(".aegis")
        or len(name) > 100
        or name.endswith((".", " "))
        or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
        or os.path.isreserved(name)
    ):
        raise ValueError(
            "Use a single valid Windows folder name (maximum 100 characters)."
        )
    return name


def load_categories(root):
    path = root / ".aegis-categories.json"
    if not os.path.lexists(path):
        return set()
    if is_link(path) or not path.is_file():
        raise ValueError("The category list must be a regular file.")
    try:
        names = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(names, list):
            raise ValueError()
        return {validate_folder(name) for name in names}
    except ValueError as exc:
        raise ValueError(
            "Invalid .aegis-categories.json. Check the saved categories before organizing folders."
        ) from exc


def fingerprint(path):
    stat = Path(path).stat()
    return [stat.st_size, stat.st_mtime_ns, stat.st_ino]


def is_link(path):
    """Include Windows junctions and other reparse points, not just symlinks."""
    info = Path(path).lstat()
    return Path(path).is_symlink() or bool(
        getattr(info, "st_file_attributes", 0) & 0x400
    )


def content_digest(path, cancel=None):
    if is_link(path) or not path.is_file():
        raise ValueError("Cannot verify a linked or missing file.")
    before = fingerprint(path)
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            if cancel and cancel.is_set():
                raise InterruptedError("Verification cancelled")
            digest.update(chunk)
    if fingerprint(path) != before:
        raise ValueError("File changed during verification.")
    return digest.hexdigest()


def folder_snapshot(path, cancel=None, limit=100000, verify=False):
    """Metadata manifest for an intact directory move; never follows links.

    Relative paths make this signature stable after a rename. Contents are not
    uploaded. When requested, hash every regular file locally as well.
    """
    root = Path(path)
    digest = hashlib.sha256()
    content = hashlib.sha256() if verify else None
    count, size, names = 0, 0, []
    pending = [root]
    while pending:
        directory = pending.pop()
        if is_link(directory):
            raise ValueError(
                f"Linked or reparse folder left untouched: {directory.name}"
            )
        with os.scandir(directory) as stream:
            entries = []
            for entry in stream:
                if cancel and cancel.is_set():
                    raise InterruptedError("Folder inspection cancelled")
                if len(entries) + count >= limit:
                    raise ValueError(
                        f"Folder exceeds the safety inspection limit ({limit:,} entries)"
                    )
                entries.append(entry)
            entries.sort(key=lambda entry: entry.name)
        for entry in entries:
            if cancel and cancel.is_set():
                raise InterruptedError("Folder inspection cancelled")
            count += 1
            if count > limit:
                raise ValueError(
                    f"Folder exceeds the safety inspection limit ({limit:,} entries)"
                )
            child = Path(entry.path)
            info = child.lstat()
            if child.is_symlink() or getattr(info, "st_file_attributes", 0) & 0x400:
                raise ValueError(
                    f"Folder contains a link or cloud placeholder: {child.name}"
                )
            directory_entry = stat_module.S_ISDIR(info.st_mode)
            if not directory_entry and not stat_module.S_ISREG(info.st_mode):
                raise ValueError(f"Unsupported entry inside folder: {child.name}")
            relative = child.relative_to(root).as_posix()
            digest.update(
                json.dumps(
                    [
                        relative,
                        directory_entry,
                        info.st_size,
                        info.st_mtime_ns,
                        info.st_ino,
                    ],
                    ensure_ascii=True,
                ).encode()
            )
            if len(names) < 200:
                names.append(child.name)
            if directory_entry:
                pending.append(child)
            else:
                size += info.st_size
                if verify:
                    content.update(bytes.fromhex(content_digest(child, cancel)))
    return {
        "sha256": content.hexdigest() if verify else None,
        "signature": digest.hexdigest(),
        "entries": count,
        "size": size,
        "names": names,
    }


def safe_move(source, destination):
    """Same-volume Windows rename preserves file metadata and refuses collisions."""
    source, destination = Path(source), Path(destination)
    if destination.exists():
        raise FileExistsError(f"Destination already exists: {destination.name}")
    if is_link(source) or is_link(destination.parent):
        raise ValueError("Symbolic links cannot be organized.")
    if os.name != "nt":
        raise OSError("This file mover requires Windows no-overwrite rename semantics.")
    os.rename(source, destination)


JOURNAL = ".aegis-undo.jsonl"
EXCLUDED = {
    "aegis_config.json",
    "aegis_history.json",
    "aegis_undo_log.json",
    "agent_undo_log.json",
}


def eligible(path, exclusions):
    return (
        path.is_file()
        and not is_link(path)
        and not path.name.startswith(".")
        and path.name.lower() not in EXCLUDED | exclusions
        and path.suffix.lower() not in exclusions
        and path.resolve() != EXECUTABLE
        and path.suffix.lower() not in {".crdownload", ".part", ".download"}
    )


def append_record(stream, record):
    stream.write(json.dumps(record) + "\n")
    stream.flush()
    os.fsync(stream.fileno())


def checked_root(root):
    root = Path(root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Select a folder, not a file.")
    app = (
        Path(sys.executable if getattr(sys, "frozen", False) else __file__)
        .resolve()
        .parent
    )
    settings = settings_path().resolve()
    if (
        root in {app, settings}
        or root.is_relative_to(settings)
        or (getattr(sys, "frozen", False) and root.is_relative_to(app / "_internal"))
    ):
        raise ValueError(
            "Choose a working folder outside the Aegis installation and settings."
        )
    return root


def destination_error(root, category, filename):
    """Check the final category consistently in every preview and manual edit."""
    parent = root / validate_folder(category)
    try:
        if os.path.lexists(parent) and (is_link(parent) or not parent.is_dir()):
            return "Destination must be a regular directory, not a file or link."
        if parent.resolve().parent != root:
            return "Destination points outside the selected folder."
        if os.path.lexists(parent / filename):
            return "Destination already exists. Choose another category."
    except OSError as exc:
        return f"Cannot verify destination: {exc}"
    return ""


def _begin_session(root):
    journal = root / JOURNAL
    previous = None
    if os.path.lexists(journal):
        if is_link(journal) or not journal.is_file():
            raise ValueError("The recovery path must be a regular file.")
        archive = root / ".aegis-history"
        archive.mkdir(exist_ok=True)
        if is_link(archive):
            raise ValueError("Recovery archive must not be a link or junction.")
        previous = archive / datetime.now().strftime("%Y%m%d-%H%M%S-%f.jsonl")
        journal.rename(previous)
    try:
        return journal.open("x", encoding="utf-8")
    except OSError:
        if previous and not os.path.lexists(journal):
            previous.rename(journal)
        raise


@contextmanager
def folder_lock(root):
    """A Windows create-new handle, released by the OS even after a crash."""
    import ctypes
    from ctypes import wintypes as w

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [
        w.LPCWSTR,
        w.DWORD,
        w.DWORD,
        w.LPVOID,
        w.DWORD,
        w.DWORD,
        w.HANDLE,
    ]
    create.restype = w.HANDLE
    kernel.CloseHandle.argtypes = [w.HANDLE]
    # DELETE access, exclusive sharing, CREATE_NEW, FILE_FLAG_DELETE_ON_CLOSE.
    handle = create(str(root / ".aegis-lock"), 0x10000, 0, None, 1, 0x04000000, None)
    if handle == w.HANDLE(-1).value:
        raise OSError(
            "Cannot lock this folder. Check write access and close any other Aegis job using it."
        ) from ctypes.WinError(ctypes.get_last_error())
    try:
        yield
    finally:
        kernel.CloseHandle(handle)


def execute_plan(root, plan, progress=None, cancel=None, verify=False):
    root = checked_root(root)
    plan = [
        item
        for item in plan
        if item["status"] == "Will Move" and item.get("included", True)
    ]
    if not plan or (cancel and cancel.is_set()):
        return 0, []
    with folder_lock(root):
        return _move_items(root, plan, progress, cancel, verify)


def _move_items(root, plan, progress, cancel, verify):
    # Validate all destinations before touching any user files.
    sources = {item["record"].path.resolve() for item in plan}
    for item in plan:
        validate_folder(item["dest_folder"])
        src = item["record"].path
        dest_dir = root / item["dest_folder"]
        if src.parent.resolve() != root or dest_dir.resolve().parent != root:
            raise ValueError("A destination escapes the selected folder.")
        if dest_dir.resolve() in sources:
            raise ValueError(
                "A parent category cannot also be an item being moved. Change the destination or exclude that folder."
            )
        if dest_dir.exists() and is_link(dest_dir):
            raise ValueError("A parent category cannot be a linked folder or junction.")
    category_path = root / ".aegis-categories.json"
    categories = (
        load_categories(root)
        if any(item.get("topic_parent") for item in plan)
        else set()
    )
    moved, errors = 0, []
    stream = None
    with ExitStack() as session:
        for index, item in enumerate(plan):
            if cancel and cancel.is_set():
                break
            src = item["record"].path
            dest = root / item["dest_folder"] / src.name
            try:
                if fingerprint(src) != item["record"].identity:
                    raise ValueError("Item changed since preview; analyze again")
                tree = getattr(item["record"], "tree_signature", None)
                sha = None
                if tree is not None:
                    snapshot = folder_snapshot(src, cancel, verify=verify)
                    if snapshot["signature"] != tree:
                        raise ValueError(
                            "Folder contents changed since preview. Analyze again."
                        )
                    sha = snapshot["sha256"]
                elif verify:
                    sha = content_digest(src, cancel)
                error = destination_error(root, item["dest_folder"], src.name)
                if error:
                    raise FileExistsError(error)
                if is_link(src) or fingerprint(src) != item["record"].identity:
                    raise ValueError("Item changed during verification. Analyze again.")
                if cancel and cancel.is_set():
                    break
                created_parent = False
                try:
                    dest.parent.mkdir()
                    created_parent = True
                except FileExistsError:
                    if is_link(dest.parent) or not dest.parent.is_dir():
                        raise ValueError("Destination is not a regular folder.")
                record = {
                    "original": str(src),
                    "new": str(dest),
                    "identity": item["record"].identity,
                    "kind": "folder" if tree is not None else "file",
                    "tree": tree,
                    "sha256": sha,
                    "created_parent": created_parent,
                }
            except (OSError, ValueError) as exc:
                if isinstance(exc, InterruptedError) and cancel and cancel.is_set():
                    break
                item.update(status="Skipped", error=str(exc))
                errors.append(f"{src.name}: {exc}")
                if progress:
                    progress(index + 1, len(plan), src.name)
                continue
            # Abort on journal I/O errors. Never append more moves after a torn record.
            if stream is None:
                stream = session.enter_context(_begin_session(root))
            append_record(stream, record)
            try:
                safe_move(src, dest)
                item["status"] = "Moved"
                moved += 1
            except (OSError, ValueError) as exc:
                item["status"] = "Skipped"
                item["error"] = str(exc)
                errors.append(f"{src.name}: {exc}")
            else:
                if item.get("topic_parent") and item["dest_folder"] not in categories:
                    categories.add(item["dest_folder"])
                    save_json(category_path, sorted(categories))
            if progress:
                progress(index + 1, len(plan), src.name)
    return moved, errors


def _session_path(root, path):
    archive = root / ".aegis-history"
    if path == root / JOURNAL:
        return True
    return bool(
        path.parent == archive
        and re.fullmatch(r"\d{8}-\d{6}-\d{6}\.jsonl", path.name)
        and archive.is_dir()
        and not is_link(archive)
    )


def _validate_record(root, item):
    if not isinstance(item, dict) or not all(
        isinstance(item.get(key), str) and "\x00" not in item[key]
        for key in ("original", "new")
    ):
        raise ValueError("Recovery journal contains an invalid record.")
    identity = item.get("identity")
    if (
        not isinstance(identity, list)
        or len(identity) != 3
        or not all(type(value) is int for value in identity)
    ):
        raise ValueError("Recovery journal contains an invalid item identity.")
    original, moved = Path(item["original"]), Path(item["new"])
    if (
        original.parent != root
        or moved.parent.parent != root
        or moved.name != original.name
        or not original.name
        or original.name.startswith(".")
        or os.path.isreserved(original.name)
        or (item.get("kind", "file") == "file" and original.name.lower() in EXCLUDED)
        or original == moved.parent
        or original == EXECUTABLE
    ):
        raise ValueError("Recovery paths do not describe a move within this folder.")
    validate_folder(moved.parent.name)
    if os.path.lexists(moved.parent) and is_link(moved.parent):
        raise ValueError("Recovery cannot follow a linked category.")
    kind = item.get("kind", "file")
    if (
        kind not in ("file", "folder")
        or type(item.get("created_parent", False)) is not bool
    ):
        raise ValueError("Invalid recovery metadata.")
    if kind == "folder" and not re.fullmatch(r"[0-9a-f]{64}", str(item.get("tree"))):
        raise ValueError("Missing or damaged folder inventory.")
    if kind == "file" and item.get("tree") is not None:
        raise ValueError("Unexpected folder inventory for a file.")
    if item.get("sha256") is not None and not re.fullmatch(
        r"[0-9a-f]{64}", str(item["sha256"])
    ):
        raise ValueError("Invalid recovery hash.")


def has_organized_items(root, task):
    """Confirm a previous move still exists before showing an organized empty state."""
    journal = root / JOURNAL
    try:
        if not journal.is_file() or is_link(journal):
            return False
        with journal.open(encoding="utf-8") as stream:
            for line in stream:
                item = json.loads(line)
                _validate_record(root, item)
                folder = item.get("kind") == "folder"
                if (folder and task == "Files only") or (
                    not folder and task == "Folders only"
                ):
                    continue
                path = Path(item["new"])
                if (
                    path.exists()
                    and not is_link(path)
                    and fingerprint(path) == item["identity"]
                ):
                    return True
    except (OSError, ValueError):
        return False
    return False


def undo(root, journal_path=None, progress=None, cancel=None):
    root = checked_root(root)
    with folder_lock(root):
        return _restore(root, journal_path, progress, cancel)


def _restore(root, journal_path, progress, cancel):
    journal = Path(journal_path).absolute() if journal_path else root / JOURNAL
    if not _session_path(root, journal) or is_link(journal) or not journal.is_file():
        raise ValueError("Recovery journal must belong to the selected folder.")
    records, completed = [], set()
    repair = False
    lines = journal.read_text(encoding="utf-8").splitlines(keepends=True)
    for index, line in enumerate(lines):
        try:
            entry = json.loads(line)
        except ValueError:
            # An interrupted final append cannot have reached its subsequent rename.
            if records and index == len(lines) - 1 and not line.endswith("\n"):
                repair = True
                break
            raise ValueError("Recovery journal is damaged; no files were restored.")
        if isinstance(entry, dict) and set(entry) in (
            {"restored"},
            {"restored", "done", "total"},
        ):
            marker = entry["restored"]
            if (
                type(marker) != int
                or marker not in range(len(records))
                or marker in completed
                or entry.get("total", len(records)) != len(records)
                or entry.get("done", len(completed) + 1) != len(completed) + 1
            ):
                raise ValueError("Invalid recovery progress marker.")
            completed.add(marker)
        else:
            if completed:
                raise ValueError("Unexpected move after recovery started.")
            records.append(entry)
    # Validate the complete journal before making any changes.
    for item in records:
        _validate_record(root, item)
    if journal.stat().st_nlink != 1:
        raise ValueError("Recovery journals cannot be hard links.")
    if repair or (lines and not lines[-1].endswith("\n")):
        with atomic_text(journal) as stream:
            for entry in records:
                stream.write(json.dumps(entry) + "\n")
            for marker in sorted(completed):
                stream.write(json.dumps({"restored": marker}) + "\n")
    restored, errors, stopped = 0, [], False
    for index, item in enumerate(reversed(records)):
        if cancel and cancel.is_set():
            stopped = True
            break
        marker = len(records) - 1 - index
        if marker in completed:
            continue
        src, dest = Path(item["new"]), Path(item["original"])
        try:
            if dest.parent.resolve() != root or src.parent.resolve().parent != root:
                raise ValueError("Undo path escapes the selected folder")
            if os.path.lexists(src.parent) and is_link(src.parent):
                raise ValueError("The category has become a link")
            if os.path.lexists(src) and (
                is_link(src) or src.is_dir() != (item.get("kind") == "folder")
            ):
                raise ValueError("The organized item has changed type")
            if (
                not src.exists()
                and dest.exists()
                and fingerprint(dest) == item["identity"]
                and (
                    not item.get("tree")
                    or folder_snapshot(dest, cancel)["signature"] == item["tree"]
                )
            ):
                continue  # Intent that did not move, or already restored in a prior attempt.
            if fingerprint(src) != item["identity"]:
                raise ValueError("Organized file changed; left untouched")
            sha = item.get("sha256")
            if item.get("tree"):
                snapshot = folder_snapshot(src, cancel, verify=bool(sha))
                if snapshot["signature"] != item["tree"] or snapshot["sha256"] != sha:
                    raise ValueError(
                        "Folder contents changed after organization. Left untouched."
                    )
            elif sha and content_digest(src, cancel) != sha:
                raise ValueError(
                    "File contents changed after organization. Left untouched."
                )
            if cancel and cancel.is_set():
                stopped = True
                break
            safe_move(src, dest)
            restored += 1
            try:
                if item.get("created_parent", False):
                    src.parent.rmdir()  # Only succeeds for empty folders.
            except OSError:
                pass
        except (OSError, ValueError) as exc:
            if isinstance(exc, InterruptedError) and cancel and cancel.is_set():
                stopped = True
                break
            errors.append(f"{dest.name}: {exc}")
        else:
            # A torn progress append must stop the run before another restore.
            with journal.open("a", encoding="utf-8") as stream:
                append_record(
                    stream,
                    {
                        "restored": marker,
                        "done": len(completed) + restored,
                        "total": len(records),
                    },
                )
        finally:
            if progress:
                progress(index + 1, len(records), dest.name)
    if not errors and not stopped:
        journal.unlink()
    return restored, errors


def recovery_progress(journal):
    """Read only the last append for the activity view. Undo always validates all rows."""
    try:
        if is_link(journal):
            return ""
        with journal.open("rb") as stream:
            stream.seek(max(0, journal.stat().st_size - 384))
            tail = stream.read(384).splitlines()
        if tail and b'"restored"' in tail[-1]:
            row = json.loads(tail[-1])
            if (
                isinstance(row, dict)
                and type(row.get("done")) is int
                and type(row.get("total")) is int
            ):
                return f"  ·  {row['done']} of {row['total']} restored"
    except (OSError, ValueError):
        pass
    return ""


def recovery_sessions(root):
    """Newest first; only journals physically inside this target are listed."""
    root = Path(root).resolve()
    paths = []
    if (root / JOURNAL).is_file():
        paths.append(root / JOURNAL)
    archive = root / ".aegis-history"
    if archive.is_dir() and not is_link(archive):
        paths.extend(sorted(archive.glob("*.jsonl"), reverse=True))
    return [
        path
        for path in paths
        if _session_path(root, path) and path.is_file() and not is_link(path)
    ]
