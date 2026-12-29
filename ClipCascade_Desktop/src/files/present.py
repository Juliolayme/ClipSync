"""How transfers are written for the user, in the window, the tray menu and notifications."""
from i18n import current_language, t, tn

KIND_NAMES = {"windows": "Windows", "mac": "Mac", "linux": "Linux", "android": "Android"}
_UNITS = ("KB", "MB", "GB", "TB")
_MAX_MESSAGE = 250  # Windows cuts or refuses longer notifications.


def size_text(size):
    """Like the file manager shows it: 1024 bytes are 1 KB."""
    amount, unit = size / 1024, 0
    while amount >= 1023.5 and unit < len(_UNITS) - 1:
        amount, unit = amount / 1024, unit + 1
    digits = 0 if unit == 0 or amount >= 99.95 else 1
    if unit == 0 and size:
        amount = max(1, amount)
    text = f"{amount:.{digits}f}".removesuffix(".0")
    # The number and its unit stay on one line.
    return f"{text.replace('.', ',') if current_language() == 'vi' else text}\u00a0{_UNITS[unit]}"


def left_text(seconds):
    if seconds < 60:
        return t("files_left_seconds", count=max(1, round(seconds)))
    minutes = round(seconds / 60)
    if minutes < 60:
        return t("files_left_minutes", count=minutes)
    return t("files_left_hours", hours=minutes // 60, minutes=minutes % 60)


def title_text(transfer):
    if transfer["count"] == 1:
        return transfer["name"]
    return t("files_name_more", name=transfer["name"], count=transfer["count"] - 1)


def reason_text(reason, **values):
    """Why a transfer ended or could not start, and what to do."""
    if reason == "unreachable" and values.get("limit", 0) > 0:
        reason = "unreachable_limit"
    if "limit" in values:
        values["limit"] = size_text(max(0, values["limit"]))
    return t(f"files_end.{reason}", **values)


def _end_text(transfer):
    receiving = transfer["direction"] == "receive"
    reason = transfer["reason"]
    if reason == "done":
        reason = "saved" if receiving else "sent"
    text = reason_text(reason, **{key: transfer[key] for key in ("device", "folder", "file", "limit")})
    if transfer["reason"] != "done" and transfer["finished"]:
        text = text.rstrip(".") + ". " + tn(
            "files_some_saved" if receiving else "files_some_sent", transfer["finished"])
    return text


def status_text(transfer):
    """The line below the name: progress while it runs, then how it ended."""
    if transfer["reason"] is not None:
        return _end_text(transfer)
    parts = [
        t("files_receive_from" if transfer["direction"] == "receive" else "files_send_to", device=transfer["device"]),
        t(f"files_state.{transfer['phase']}", done=size_text(transfer["done"]), total=size_text(transfer["total"])),
    ]
    if transfer["rate"]:
        parts += [t("files_rate", size=size_text(transfer["rate"])), left_text(transfer["left"])]
    return " · ".join(parts)


def is_problem(transfer):
    return transfer["reason"] not in (None, "done", "cancelled_here", "cancelled_there")


def percent(transfer):
    return 100 * transfer["done"] // transfer["total"] if transfer["total"] else 0


def tray_text(transfers):
    """What is moving now, for the tray menu; empty when nothing is.

    Without how far it is: the menu is built anew for another text, which closes it on Windows.
    """
    for transfer in transfers:
        if transfer["phase"] == "moving" and transfer["reason"] is None:
            receiving = transfer["direction"] == "receive"
            return t("tray_files_receiving" if receiving else "tray_files_sending", device=transfer["device"])
    return ""


def notification(transfer):
    """Title and message at the end of a transfer; None when the user ended it here."""
    if transfer["reason"] == "cancelled_here":
        return None
    receiving, done = transfer["direction"] == "receive", transfer["reason"] == "done"
    if receiving:
        title = t("notify_download_done" if done else "notify_download_failed")
    else:
        title = t("files_sent_title" if done else "files_not_sent_title")
    if receiving and done:
        name = transfer["name"]
        message = tn("files_from_to", transfer["count"], name=name if len(name) <= 80 else name[:79] + "…",
                     device=transfer["device"], folder=transfer["folder"])
    else:
        message = _end_text(transfer)
    return title, message if len(message) <= _MAX_MESSAGE else message[:_MAX_MESSAGE - 1] + "…"
