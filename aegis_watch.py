"""Scoped polling of new or modified top-level files. Never executes a plan."""

import ctypes
from ctypes import wintypes as w
import os
from pathlib import Path
from aegis_core import eligible, fingerprint
from aegis_plans import root_id


def closed_for_writing(path):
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
    # Open existing with FILE_SHARE_READ only. A writer prevents this opening.
    handle = create(str(path), 0x80000000, 1, None, 3, 0x00200000, None)
    if handle == w.HANDLE(-1).value:
        return False
    kernel.CloseHandle(handle)
    return True


class Monitor:
    def __init__(self, root, exclusions):
        self.root = root
        self.excluded = {
            s.strip().lower() for s in exclusions.split(",") if s.strip()
        } | {".tmp", ".partial", ".opdownload", ".filepart"}
        self.seen = None
        self.pending = {}

    def poll(self):
        identity = root_id(self.root)
        if self.seen is not None and identity != self.identity:
            raise ValueError("Watched folder was replaced.")
        current = {}
        with os.scandir(self.root) as stream:
            for entry in stream:
                try:
                    if entry.stat(follow_symlinks=False).st_file_attributes & (
                        0x400 | 0x1000 | 0x40000 | 0x400000
                    ):
                        continue
                    path = Path(entry.path)
                    if eligible(path, self.excluded):
                        current[path] = fingerprint(path)
                except OSError:
                    continue
        if self.seen is None:
            self.identity = identity
            self.seen = current
            return []
        stable = []
        for path, stamp in current.items():
            if self.seen.get(path) != stamp:
                self.pending[path] = 0
            elif path in self.pending:
                self.pending[path] += 1
                if self.pending[path] >= 2 and closed_for_writing(path):
                    stable.append(path.name)
                    del self.pending[path]
        self.pending = {p: v for p, v in self.pending.items() if p in current}
        self.seen = current
        return stable
