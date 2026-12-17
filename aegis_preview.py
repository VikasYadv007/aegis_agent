"""Opt-in, time-limited content rendering in a disposable process."""

import ctypes
import io
import multiprocessing
from pathlib import Path
import struct
import warnings

from aegis_core import fingerprint, is_link

TEXT_TYPES = {
    ".txt",
    ".md",
    ".log",
    ".csv",
    ".json",
    ".xml",
    ".ini",
    ".yaml",
    ".yml",
    ".py",
    ".css",
    ".html",
    ".js",
}
IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp"}
SUPPORTED = TEXT_TYPES | IMAGE_TYPES | {".pdf"}
MAX_BYTES = 16 * 1024 * 1024
WIDTH, HEIGHT = 720, 480


def _limit_memory():
    # Windows job for this worker alone. Never render if a limit cannot be set.
    from ctypes import wintypes as w

    size = ctypes.c_size_t

    class Limits(ctypes.Structure):
        _fields_ = [
            ("time", ctypes.c_longlong * 2),
            ("flags", w.DWORD),
            ("min", size),
            ("max", size),
            ("count", w.DWORD),
            ("affinity", size),
            ("priority", w.DWORD),
            ("scheduling", w.DWORD),
            ("io", ctypes.c_ulonglong * 6),
            ("process", size),
            ("extra", size * 3),
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = w.HANDLE
    kernel.SetInformationJobObject.argtypes = [
        w.HANDLE,
        ctypes.c_int,
        w.LPVOID,
        w.DWORD,
    ]
    kernel.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    handle = kernel.CreateJobObjectW(None, None)
    limits = Limits(flags=0x100, process=384 * 1024 * 1024)
    if (
        not handle
        or not kernel.SetInformationJobObject(
            handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)
        )
        or not kernel.AssignProcessToJobObject(handle, -1)
    ):
        raise ValueError(
            "Windows could not isolate the preview. No content was loaded."
        )


def _render(path, identity):
    suffix = path.suffix.lower()
    if (
        suffix not in SUPPORTED
        or is_link(path)
        or not path.is_file()
        or fingerprint(path) != identity
    ):
        raise ValueError("File changed or unsupported. Refresh the preview.")
    if suffix in TEXT_TYPES:
        with path.open("rb") as stream:
            data = stream.read(16385)
        text = data[:16384].decode("utf-8-sig", "replace")
        if "\0" in text:
            raise ValueError("Binary content cannot be displayed.")
        if len(data) > 16384:
            text += "\n… Only the first 16 KiB shown."
        return b"T" + text.encode()
    if identity[0] > MAX_BYTES:
        raise ValueError("Image and PDF previews are limited to 16 MiB.")
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("File grew during inspection.")
    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = 16000000
    warnings.simplefilter("error", Image.DecompressionBombWarning)
    if suffix == ".pdf":
        import pypdfium2 as pdf

        with pdf.PdfDocument(data) as document:
            page = document[0]
            w, h = page.get_size()
            if not (0 < w < 100000 and 0 < h < 100000):
                raise ValueError("Invalid page size.")
            image = (
                page.render(scale=min(WIDTH / w, HEIGHT / h, 2), draw_annots=False)
                .to_pil()
                .convert("RGB")
            )
    else:
        with Image.open(
            io.BytesIO(data), formats=["PNG", "JPEG", "GIF", "BMP", "WEBP"]
        ) as raw:
            raw.thumbnail((WIDTH, HEIGHT))
            image = ImageOps.exif_transpose(raw).convert("RGB")
    image.thumbnail((WIDTH, HEIGHT))
    return b"I" + struct.pack("<HH", *image.size) + image.tobytes()


def _worker(channel, path, identity):
    try:
        _limit_memory()
        message = _render(path, identity)
    except ValueError as exc:
        message = b"E" + str(exc)[:160].encode("utf-8", "replace")
    except Exception:
        message = b"EThis file is unreadable, encrypted or damaged."
    channel.send_bytes(message)
    channel.close()


def preview(path, identity, timeout=12):
    ctx = multiprocessing.get_context("spawn")
    receiver, sender = ctx.Pipe(False)
    process = ctx.Process(
        target=_worker, args=(sender, Path(path), identity), daemon=True
    )
    with receiver, sender:
        process.start()
        sender.close()
        try:
            if not receiver.poll(timeout):
                raise ValueError("Preview timed out.")
            result = receiver.recv_bytes(WIDTH * HEIGHT * 3 + 5)
        except (EOFError, OSError) as exc:
            raise ValueError("Preview process stopped safely.") from exc
        finally:
            process.join(0.2)
            if process.is_alive():
                process.terminate()
                process.join(2)
            process.close()
    if result[:1] == b"T":
        return result[1:].decode("utf-8", "replace")
    if result[:1] == b"I" and len(result) >= 5:
        from PIL import Image

        w, h = struct.unpack("<HH", result[1:5])
        if 0 < w <= WIDTH and 0 < h <= HEIGHT and len(result) == 5 + w * h * 3:
            return Image.frombytes("RGB", (w, h), result[5:])
    raise ValueError(result[1:300].decode("utf-8", "replace") or "Preview unavailable.")
