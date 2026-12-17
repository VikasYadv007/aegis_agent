"""Create and verify the portable ZIP after testing the Windows executable."""

import hashlib
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile


def digest(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()


def package(directory):
    app = directory / "Aegis"
    required = {
        "Aegis.exe",
        "Install-Shortcuts.cmd",
        "Install-Shortcuts.ps1",
        "README.md",
        "LOGIC_REVIEW.md",
    }
    if not (app / "_internal").is_dir() or not all(
        (app / name).is_file() for name in required
    ):
        raise ValueError("Incomplete application distribution")
    files = {}
    for path in sorted(app.rglob("*")):
        if path.is_symlink() or path.is_junction():
            raise ValueError(f"Unexpected link in distribution: {path}")
        if not path.is_file():
            continue
        name = path.name.lower()
        if (
            (path.parent == app and path.name not in required)
            or name.startswith(
                (
                    ".aegis",
                    "aegis_config",
                    "aegis_history",
                    "aegis_undo",
                    "agent_undo",
                    ".env",
                )
            )
            or name.endswith((".log", ".jsonl"))
        ):
            raise ValueError(f"Unexpected data in distribution: {path}")
        files[path.relative_to(directory).as_posix()] = path

    archive = directory / "Aegis-Windows-x64.zip"
    with TemporaryDirectory(dir=directory) as staging:
        temp = Path(staging) / archive.name
        with ZipFile(temp, "w", ZIP_DEFLATED, compresslevel=6) as bundle:
            for name, path in files.items():
                bundle.write(path, name)
        with ZipFile(temp) as bundle:
            if bundle.namelist() != list(files):
                raise ValueError("Archive contents differ from the tested build")
            for name, path in files.items():
                with bundle.open(name) as member, path.open("rb") as source:
                    if digest(member) != digest(source):
                        raise ValueError(f"Archive verification failed for {name}")
        with temp.open("rb") as stream:
            sha = digest(stream)
        os.replace(temp, archive)
        checksum = archive.with_suffix(".zip.sha256")
        checksum.write_text(f"{sha}  {archive.name}\n", encoding="ascii")
        print(f"Verified {len(files)} packaged files. ZIP SHA-256 {sha}")


if __name__ == "__main__":
    package(Path(sys.argv[1]).resolve(strict=True))
