"""How transfers are written for the user, in the window, the tray menu and notifications."""
import math
import time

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


def time_of(at, now=None):
    """The day and the hour of something in the past."""
    then, today = time.localtime(at), time.localtime(now)
    clock = time.strftime("%H:%M", then)
    midnight = time.mktime((today.tm_year, today.tm_mon, today.tm_mday, 0, 0, 0, 0, 0, -1))
    yesterday = time.mktime((today.tm_year, today.tm_mon, today.tm_mday - 1, 0, 0, 0, 0, 0, -1))
    if at >= midnight:
        return t("devices_today", time=clock)
    if at >= yesterday:
        return t("devices_yesterday", time=clock)
    return t("devices_on_day", time=clock, day=time.strftime("%d/%m/%Y", then))


def left_text(seconds):
    if seconds < 60:
        return t("files_left_seconds", count=max(1, round(seconds)))
    minutes = round(seconds / 60)
    if minutes < 60:
        return t("files_left_minutes", count=minutes)
    return t("files_left_hours", hours=minutes // 60, minutes=minutes % 60)


def number_text(number):
    text = f"{number:,}"
    return text.replace(",", ".") if current_language() == "vi" else text


def title_text(transfer):
    if transfer["folders"] > 1:
        return tn("files_folder_more", transfer["folders"] - 1, name=transfer["name"])
    if transfer["folders"] or transfer["count"] == 1:
        return transfer["name"]
    return t("files_name_more", name=transfer["name"], count=transfer["count"] - 1)


def choice_text(names, folders, count, size, skipped):
    """What was chosen to send. `names` are the folders', or without folders the files'."""
    text = tn("files_chosen", count, number=number_text(count), size=size_text(size)) + "\n"
    if folders:
        text += names[0] if folders == 1 else tn("files_folder_more", folders - 1, name=names[0])
    else:
        text += names[0] if count == 1 else t("files_name_more", name=names[0], count=count - 1)
    return text + ("\n" + skipped_text(skipped) if skipped else "")


def counting_text(number):
    return t("files_counting") + (" " + number_text(number) if number else "")


def skipped_text(number):
    return tn("files_skipped", number, number=number_text(number))


def reason_text(reason, **values):
    """Why a transfer ended or could not start, and what to do."""
    if reason == "unreachable" and values.get("limit", 0) > 0:
        reason = "unreachable_limit"
    for name in ("limit", "used"):
        if values.get(name) is not None:
            values[name] = size_text(max(0, values[name]))
    return t(f"files_end.{reason}", **values)


def _end_text(transfer):
    receiving = transfer["direction"] == "receive"
    held = transfer.get("held", False)  # By the server, for a device that was off.
    kept = held and not receiving  # There it arrives as a whole or not at all.
    reason = transfer["reason"]
    if reason == "done":
        reason = "saved" if receiving else "held_saved" if held else "sent"
    elif held and reason == "space_here":
        reason = "held_space_here"
    elif receiving and reason in ("held_used_up_day", "held_used_up_month"):
        reason += "_here"  # It is not for the person here to try again.
    text = reason_text(
        reason, **{key: transfer.get(key) for key in ("device", "folder", "file", "limit", "used")})
    if transfer["reason"] == "done" and transfer["folders"] and not kept:
        text += " · " + tn("files_count", transfer["count"], number=number_text(transfer["count"]))
    if transfer["reason"] == "done" and held and receiving:
        text += " · " + t("files_held_while_off")
    if transfer["reason"] != "done" and transfer["finished"] and not kept:
        text = text.rstrip(".") + ". " + tn(
            "files_some_saved" if receiving else "files_some_sent", transfer["finished"],
            number=number_text(transfer["finished"]))
    if transfer["skipped"]:
        text = text.rstrip(".") + ". " + skipped_text(transfer["skipped"])
    return text


def status_text(transfer):
    """The line below the name: progress while it runs, then how it ended."""
    if transfer["reason"] is not None:
        return _end_text(transfer)
    if transfer["phase"] == "held":
        return t("files_held_waits_on" if transfer["on"] else "files_held_waits", device=transfer["device"],
                 hours=max(1, math.ceil(transfer["waits"] / 3600)))
    parts = [
        t("files_receive_from" if transfer["direction"] == "receive" else "files_send_to", device=transfer["device"]),
        t("files_state.held_back" if transfer.get("held_back") else f"files_state.{transfer['phase']}",
          done=size_text(transfer["done"]), total=size_text(transfer["total"])),
    ]
    if transfer.get("held") and transfer["phase"] in ("moving", "paused"):
        if transfer["direction"] == "receive":
            parts.insert(1, t("files_held_while_off"))
        else:
            parts.insert(0, t("files_held_sending"))
    if transfer["phase"] == "counting" and transfer["count"]:
        parts.append(tn("files_count", transfer["count"], number=number_text(transfer["count"])))
    if transfer["phase"] in ("moving", "paused") and transfer["folders"]:
        parts.insert(-1, t("files_state_count", finished=number_text(transfer["finished"]),
                          count=number_text(transfer["count"])))
    if transfer["phase"] == "paused" and transfer["waits"] is not None:
        parts.append(t("files_waits", left=_wait_text(transfer["waits"])))
    if transfer["rate"]:
        parts += [t("files_rate", size=size_text(transfer["rate"])), left_text(transfer["left"])]
    return " · ".join(parts)


def _wait_text(seconds):
    if seconds < 60:
        return tn("files_seconds", max(1, round(seconds)))
    return tn("files_minutes", round(seconds / 60))


def is_problem(transfer):
    return transfer["reason"] not in (None, "done", "cancelled_here", "cancelled_there")


def percent(transfer):
    return 100 * transfer["done"] // transfer["total"] if transfer["total"] else 0


def tray_text(transfers):
    """What is moving now, for the tray menu; empty when nothing is.

    Without how far it is: the menu is built anew for another text, which closes it on Windows.
    """
    for phase, word in (("moving", ""), ("paused", "paused_")):
        for transfer in transfers:
            if transfer["phase"] == phase and transfer["reason"] is None:
                word += "receiving" if transfer["direction"] == "receive" else "sending"
                return t(f"tray_files_{word}", device=transfer["device"])
    return ""


def notification(transfer):
    """Title and message at the end of a transfer; None when the user ended it here."""
    if transfer["reason"] == "cancelled_here":
        return None
    receiving, done = transfer["direction"] == "receive", transfer["reason"] == "done"
    if transfer["reason"] is None:  # The server has it, for a device that is off.
        return t("files_held_title"), status_text(transfer)
    if receiving:
        title = t("notify_download_done" if done else "notify_download_failed")
    else:
        title = t("files_sent_title" if done else "files_not_sent_title")
    if receiving and done:
        name = title_text(transfer) if transfer["folders"] else transfer["name"]
        message = tn("files_from_to", 1 if transfer["folders"] else transfer["count"],
                     name=name if len(name) <= 80 else name[:79] + "…",
                     device=transfer["device"], folder=transfer["folder"])
        if transfer.get("held"):
            message += ". " + t("files_held_while_off")
    else:
        message = _end_text(transfer)
    return title, message if len(message) <= _MAX_MESSAGE else message[:_MAX_MESSAGE - 1] + "…"
