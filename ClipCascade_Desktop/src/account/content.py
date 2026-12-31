"""Clipboard content of an account with a key of its own, in both modes (docs/v1/KEYS.md, section 5)."""
from account.packets import LONGEST_FRONT, VERSION, Dropped
from utils import binary_protocol as binary

MAX_FILES_HEADER = 512 * 1024  # The list of names stands inside, where the server cannot see it.
# What a packet can be longer than what was copied.
MOST_AROUND_IT = LONGEST_FRONT + 28 + 8 + MAX_FILES_HEADER


def pack(payload, kind, on_skipped=None):
    """What goes into a packet. Raises ValueError for more files than a packet can name."""
    return binary.encode_content(payload, kind, on_skipped=on_skipped, max_header=MAX_FILES_HEADER if kind == "files" else binary.MAX_HEADER)


def require_sealed(body):
    """Everything readable and everything in an older form is dropped. `body` as from binary.decode_frame, or something else."""
    if not (isinstance(body, dict) and body.get("_cc_binary") is True and body["encrypted"] is True
            and type(body.get("sealed")) is int and body["sealed"] == VERSION):
        raise Dropped("form")


def unpack(line, packet, kind, limit, on_skipped=None):
    """Opens a packet and looks again at its size, which the frame around it only claims."""
    return binary.decode_content(line.open(packet, kind), kind, limit=limit, on_skipped=on_skipped,
                                 max_header=MAX_FILES_HEADER if kind == "files" else binary.MAX_HEADER)
