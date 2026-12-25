"""File clipboard conversion without platform GUI dependencies."""
import base64
import json
import logging
import os
from urllib.parse import unquote, urlsplit

from utils.binary_protocol import (
    _truncate_utf8_filename,
    is_dangerous_filename,
    is_safe_filename,
    sanitize_os_filename,
)


def partition_download_batch(files, on_skipped=None):
    """Separate valid/sanitizable files from dangerous paths so one bad item never discards valid siblings."""
    accepted = {}
    rejected = []
    used = set()
    for name, content in files.items():
        if is_dangerous_filename(name):
            rejected.append(name)
            continue
        try:
            safe_name = sanitize_os_filename(name, used)
        except ValueError:
            rejected.append(name)
            continue
        accepted[safe_name] = content
    if rejected:
        logging.warning(
            "Skipped %d unsafe %s in download batch",
            len(rejected),
            "file" if len(rejected) == 1 else "files",
        )
        if on_skipped is not None:
            on_skipped(len(rejected))
    return accepted, rejected


def save_download_file(directory, filename, content, reserved_names=()):
    """Save a new copy inside `directory` without replacing an existing file or escaping target dir."""
    if is_dangerous_filename(filename):
        raise ValueError(f"Invalid download filename: {filename!r}")
    safe_name = sanitize_os_filename(filename)
    real_dir = os.path.realpath(directory)
    if not os.path.isdir(real_dir):
        raise ValueError(f"Download directory does not exist: {directory!r}")
    if os.name == "nt":
        # Respect Windows MAX_PATH (260) headroom for dedup suffixes like " (1)"
        max_name_chars = max(16, 240 - len(real_dir) - 1)
        if len(safe_name) > max_name_chars:
            safe_name = _truncate_utf8_filename(safe_name, max_name_chars)
    reserved = {name.casefold() for name in reserved_names}
    stem, extension = os.path.splitext(safe_name)
    candidate = safe_name
    number = 1
    while True:
        path = os.path.join(real_dir, candidate)
        real_target = os.path.realpath(path)
        if os.path.commonpath([real_dir, real_target]) != real_dir or real_target == real_dir:
            raise ValueError(f"Download path escapes target directory: {filename!r}")
        try:
            # Exclusive creation also protects against concurrent downloads.
            stream = open(real_target, "xb")
        except FileExistsError:
            while True:
                candidate = f"{stem} ({number}){extension}"
                number += 1
                if candidate.casefold() not in reserved:
                    break
        else:
            with stream:
                stream.write(content)
            return real_target


def local_file_paths(paths):
    """Decode local file URLs; never turn remote hosts into local paths."""
    result = []
    for path in paths:
        if path.startswith("#"):
            continue  # text/uri-list comment
        if path.startswith("file:"):
            url = urlsplit(path)
            if url.netloc.lower() not in ("", "localhost"):
                raise ValueError(f"Remote file URL is unsupported: {path}")
            path = unquote(url.path, encoding="utf-8", errors="strict")
        result.append(path)
    return result


def encode_files(file_paths, check_current=lambda: None, with_size=False, raw=False):
    paths = [path for path in file_paths if os.path.isfile(path)]
    reserved = {os.path.basename(path).casefold() for path in paths}
    used = set()
    encoded = {}
    total_size = 0
    for path in paths:
        check_current()
        name = os.path.basename(path)
        stem, extension = os.path.splitext(name)
        candidate = name
        index = 1
        if candidate.casefold() in used:
            while True:
                candidate = f"{stem} ({index}){extension}"
                index += 1
                if candidate.casefold() not in used | reserved:
                    break
        used.add(candidate.casefold())
        with open(path, "rb") as stream:
            parts = []
            # Multiples of three keep concatenated Base64 identical to the
            # legacy whole-file encoding, with no padding between reads.
            while True:
                check_current()
                block = stream.read(3 * 256 * 1024)
                if not block:
                    break
                total_size += len(block)
                parts.append(block if raw else base64.b64encode(block).decode("ascii"))
            encoded[candidate] = b"".join(parts) if raw else "".join(parts)
            del parts
    check_current()
    payload = encoded if raw else json.dumps(encoded)
    return (payload, total_size) if with_size else payload
