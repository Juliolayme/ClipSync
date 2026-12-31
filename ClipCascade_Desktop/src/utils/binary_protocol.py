"""CCB1: bounded JSON headers and opaque bytes; legacy clipboard adapters at edges."""
import base64
import json
import logging
import math
import struct

MAGIC = b"CCB1"
MAX_HEADER = 65536
MAX_JSON_DEPTH = 64
MAX_SAFE_INTEGER = 2 ** 53 - 1
FORMAT = "ccb1"
CONTENT_TYPE = "application/octet-stream"
MAX_FILENAME_BYTES = 255
_WINDOWS_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
    | {"COM\u00b9", "COM\u00b2", "COM\u00b3", "LPT\u00b9", "LPT\u00b2", "LPT\u00b3"}
)
_INVALID_WINDOWS_CHARS = frozenset('<>:"/\\|?*')
_BIDI_OVERRIDE_CHARS = frozenset(
    "\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
)


def _has_unpaired_surrogate(text: str) -> bool:
    for ch in text:
        code = ord(ch)
        if 0xD800 <= code <= 0xDFFF:
            return True
    return False


def _validate_json_depth(raw_text: str, max_depth: int = MAX_JSON_DEPTH) -> None:
    depth = 0
    in_string = False
    escaped = False
    for ch in raw_text:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        else:
            if ch == '"':
                in_string = True
            elif ch in "{[":
                depth += 1
                if depth > max_depth:
                    raise ValueError("JSON nesting depth exceeds limit")
            elif ch in "}]":
                depth -= 1


def _safe_json_loads(raw_text: str):
    _validate_json_depth(raw_text)
    if _has_unpaired_surrogate(raw_text):
        raise ValueError("Invalid Unicode surrogate")
    try:
        parsed = json.loads(raw_text)
    except RecursionError as exc:
        raise ValueError("JSON nesting depth exceeds limit") from exc
    _reject_surrogates_in_obj(parsed)
    return parsed


def _reject_surrogates_in_obj(obj) -> None:
    stack = [obj]
    while stack:
        current = stack.pop()
        if isinstance(current, str):
            if _has_unpaired_surrogate(current):
                raise ValueError("Invalid Unicode surrogate")
        elif isinstance(current, dict):
            for k, v in current.items():
                stack.append(k)
                stack.append(v)
        elif isinstance(current, list):
            stack.extend(current)


def parse_safe_integral(value):
    """Consistent cross-language integral policy: accept finite integral ints/floats (e.g. 3, 3.0, 1e2); reject bool/NaN/Inf/fractional."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 0 <= value <= MAX_SAFE_INTEGER else None
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            return None
        ival = int(value)
        return ival if 0 <= ival <= MAX_SAFE_INTEGER else None
    return None


def is_dangerous_filename(name, allow_colon=False):
    """Identify genuinely dangerous path-injection attempts that must always be rejected."""
    if not isinstance(name, str) or not name or name in (".", ".."):
        return True
    if _has_unpaired_surrogate(name):
        return True
    forbidden = ("/", "\\") if allow_colon else ("/", "\\", ":")
    for ch in name:
        code = ord(ch)
        if code < 32 or code == 127 or ch in forbidden or ch in _BIDI_OVERRIDE_CHARS:
            return True
    return False


def is_safe_filename(name):
    """Reject path traversal, drive/ADS colons, UNC, control/BiDi chars, oversized names, and Windows device names."""
    if is_dangerous_filename(name):
        return False
    try:
        encoded_len = len(name.encode("utf-8"))
    except UnicodeEncodeError:
        return False
    if encoded_len > MAX_FILENAME_BYTES:
        return False
    for ch in name:
        if ch in _INVALID_WINDOWS_CHARS:
            return False
    if name.endswith((" ", ".")):
        return False
    stem = name.split(".", 1)[0].rstrip(" ").upper()
    if not stem or stem in _WINDOWS_RESERVED_NAMES:
        return False
    return True


def _truncate_utf8_filename(name, max_bytes=MAX_FILENAME_BYTES):
    if len(name.encode("utf-8")) <= max_bytes:
        return name
    dot = name.rfind(".")
    if 0 < dot < len(name) - 1:
        stem, ext = name[:dot], name[dot:]
        ext_bytes = len(ext.encode("utf-8"))
        if ext_bytes < max_bytes:
            budget = max_bytes - ext_bytes
            out = []
            used = 0
            for ch in stem:
                b = len(ch.encode("utf-8"))
                if used + b > budget:
                    break
                out.append(ch)
                used += b
            result = ("".join(out).rstrip(" .") or "file") + ext
            if len(result.encode("utf-8")) <= max_bytes:
                return result
    out = []
    used = 0
    for ch in name:
        b = len(ch.encode("utf-8"))
        if used + b > max_bytes:
            break
        out.append(ch)
        used += b
    return "".join(out).rstrip(" .") or "file"


def sanitize_os_filename(name, used_names=None, for_send=False):
    """Deterministically rename safe-but-awkward OS filenames while strictly rejecting dangerous paths.
    When for_send=True, replaces ':' with '_' instead of dropping the file; on receive, ':' is always rejected.
    """
    if is_dangerous_filename(name, allow_colon=for_send):
        raise ValueError(f"Dangerous filename rejected: {name!r}")
    candidate = name.replace(":", "_") if for_send else name
    if not is_safe_filename(candidate):
        cleaned = "".join("_" if ch in _INVALID_WINDOWS_CHARS else ch for ch in candidate)
        cleaned = cleaned.rstrip(" .")
        if not cleaned or cleaned in (".", ".."):
            cleaned = "file"
        dot = cleaned.find(".")
        stem = cleaned[:dot] if dot >= 0 else cleaned
        rest = cleaned[dot:] if dot >= 0 else ""
        trimmed_stem = stem.rstrip(" ")
        if not trimmed_stem or trimmed_stem.upper() in _WINDOWS_RESERVED_NAMES:
            cleaned = f"_{trimmed_stem or 'file'}{rest}"
        candidate = _truncate_utf8_filename(cleaned, MAX_FILENAME_BYTES)
        if not is_safe_filename(candidate):
            raise ValueError(f"Unsafe filename rejected: {name!r}")
    if used_names is not None:
        base_candidate = candidate
        dot = base_candidate.rfind(".")
        stem = base_candidate[:dot] if 0 < dot < len(base_candidate) - 1 else base_candidate
        ext = base_candidate[dot:] if 0 < dot < len(base_candidate) - 1 else ""
        idx = 1
        while candidate.lower() in used_names:
            suffix = f" ({idx})"
            budget = MAX_FILENAME_BYTES - len((suffix + ext).encode("utf-8"))
            short_stem = _truncate_utf8_filename(stem, max(1, budget))
            candidate = f"{short_stem}{suffix}{ext}"
            idx += 1
        used_names.add(candidate.lower())
    return candidate


def pack(header, payload, max_header=MAX_HEADER):
    encoded = json.dumps(header, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(encoded) > max_header:
        raise ValueError("Binary header too large")
    return MAGIC + struct.pack(">I", len(encoded)) + encoded + payload


def unpack(data, max_header=MAX_HEADER):
    if not isinstance(data, bytes) or len(data) < 8 or data[:4] != MAGIC:
        raise ValueError("Invalid binary frame")
    size = struct.unpack(">I", data[4:8])[0]
    if size > max_header or size > len(data) - 8:
        raise ValueError("Invalid binary header length")
    header_text = data[8:8 + size].decode("utf-8", errors="strict")
    header = _safe_json_loads(header_text)
    if not isinstance(header, dict):
        raise ValueError("Invalid binary header")
    return header, data[8 + size:]


def original_content(payload, kind, for_send=False, on_skipped=None):
    """Normalize legacy input once at ingress; validate filenames on legacy JSON path too."""
    if kind == "text":
        if not isinstance(payload, str) or _has_unpaired_surrogate(payload):
            raise ValueError("Invalid text payload")
        return payload
    if kind == "image":
        return payload if isinstance(payload, bytes) else base64.b64decode("".join(payload.split()), validate=True)
    if kind == "files":
        if isinstance(payload, dict):
            mapping = payload
        else:
            parsed = _safe_json_loads(payload)
            if not isinstance(parsed, dict):
                raise ValueError("Invalid legacy files payload")
            mapping = {
                name: base64.b64decode("".join(value.split()), validate=True)
                for name, value in parsed.items()
            }
        validated = {}
        used = set()
        skipped = 0
        for name, value in mapping.items():
            if is_dangerous_filename(name, allow_colon=for_send):
                skipped += 1
                continue
            safe_name = sanitize_os_filename(name, used, for_send=for_send)
            validated[safe_name] = value
        if skipped > 0:
            logging.warning(
                "Skipped %d unsafe %s during %s",
                skipped,
                "file" if skipped == 1 else "files",
                "send" if for_send else "receive",
            )
            if on_skipped is not None:
                on_skipped(skipped)
        if not validated:
            raise ValueError("No valid files in batch")
        return validated
    raise ValueError("Unsupported content type")


def legacy_content(payload, kind):
    if kind == "text" or isinstance(payload, str):
        return payload
    if kind == "image":
        return base64.b64encode(payload).decode("ascii")
    return json.dumps({name: base64.b64encode(value).decode("ascii") for name, value in payload.items()})


def content_parts(payload, kind, on_skipped=None):
    payload = original_content(payload, kind, for_send=True, on_skipped=on_skipped)
    if kind == "text":
        return {"type": kind, "files": None}, [payload.encode("utf-8")]
    if kind == "image":
        return {"type": kind, "files": None}, [payload]
    return {"type": kind, "files": [[name, len(value)] for name, value in payload.items()]}, list(payload.values())


def encode_content(payload, kind, cipher=None, on_raw_size=lambda size: None, on_skipped=None, max_header=MAX_HEADER):
    header, parts = content_parts(payload, kind, on_skipped=on_skipped)
    prefix = pack(header, b"", max_header)
    raw = b"".join([prefix, *parts])
    on_raw_size(len(raw))
    if cipher is not None:
        envelope = cipher.encrypt_bytes(raw)
        raw = bytes([len(envelope["nonce"])]) + envelope["nonce"] + envelope["tag"] + envelope["ciphertext"]
    return raw


def decode_content(raw, kind, cipher=None, limit=None, on_skipped=None, max_header=MAX_HEADER):
    if limit is not None and limit >= 0 and len(raw) > limit + max_header + 64:
        raise ValueError("Binary content exceeds receive limit")
    if cipher is not None:
        if not raw or not 8 <= raw[0] <= 32 or len(raw) < 1 + raw[0] + 16:
            raise ValueError("Invalid encrypted binary payload")
        n = raw[0]
        raw = cipher.decrypt_bytes(raw[1:1+n], raw[1+n+16:], raw[1+n:1+n+16])
    header, raw = unpack(raw, max_header)
    if header.get("type") != kind:
        raise ValueError("Content type mismatch")
    if limit is not None and limit >= 0 and len(raw) > limit:
        raise ValueError("Binary content exceeds receive limit")
    if kind == "text":
        decoded = raw.decode("utf-8", errors="strict")
        if _has_unpaired_surrogate(decoded):
            raise ValueError("Invalid Unicode surrogate")
        return decoded
    if kind == "image":
        return raw
    if kind != "files" or not isinstance(header.get("files"), list):
        raise ValueError("Invalid binary content")
    result, offset, used, skipped = {}, 0, set(), 0
    for entry in header["files"]:
        if not isinstance(entry, list) or len(entry) != 2:
            raise ValueError("Invalid file entry")
        name, raw_size = entry
        size = parse_safe_integral(raw_size)
        if size is None or size > len(raw) - offset:
            raise ValueError("Invalid file entry")
        chunk = raw[offset:offset + size]
        offset += size
        if is_dangerous_filename(name):
            skipped += 1
            continue
        safe_name = sanitize_os_filename(name, used)
        result[safe_name] = chunk
    if offset != len(raw):
        raise ValueError("Trailing binary content")
    if skipped > 0:
        logging.warning(
            "Skipped %d unsafe %s during receive",
            skipped,
            "file" if skipped == 1 else "files",
        )
        if on_skipped is not None:
            on_skipped(skipped)
    if not result:
        raise ValueError("Invalid file entry")
    return result


def encode_frame(payload, kind, metadata, encrypted=False, sealed=None):
    """`sealed` is the version of the packet, of an account with a key of its own (docs/v1/KEYS.md)."""
    return pack({"type": kind, "metadata": metadata, "encrypted": encrypted,
                 **({} if sealed is None else {"sealed": sealed})}, payload)


def decode_frame(data):
    header, payload = unpack(data)
    if header.get("type") not in ("text", "image", "files") or type(header.get("encrypted")) is not bool:
        raise ValueError("Invalid binary envelope")
    metadata = header.get("metadata")
    if not isinstance(metadata, dict):
        raise ValueError("Invalid binary metadata")
    size = parse_safe_integral(metadata.get("contentSizeBytes"))
    if size is None:
        raise ValueError("Invalid binary content size")
    metadata["contentSizeBytes"] = size
    if "isFragmented" in metadata and type(metadata["isFragmented"]) is not bool:
        raise ValueError("Invalid isFragmented flag")
    if "totalFragments" in metadata or metadata.get("isFragmented") is True:
        total = parse_safe_integral(metadata.get("totalFragments"))
        index = parse_safe_integral(metadata.get("index"))
        if (total is None or index is None or not 1 <= total <= 65536
                or not 0 <= index < total or metadata.get("isFragmented") is not (total > 1)
                or not isinstance(metadata.get("id"), str) or not metadata["id"] or len(payload) > 15360):
            raise ValueError("Invalid binary fragments")
        metadata["totalFragments"] = total
        metadata["index"] = index
    header["payload"] = payload
    header["_cc_binary"] = True
    return header
