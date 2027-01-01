"""How transfers are written for the user, in the window, the tray menu and notifications."""
import math
import time

from i18n import current_language, t, tn

KIND_NAMES = {"windows": "Windows", "mac": "Mac", "linux": "Linux", "android": "Android"}
_UNITS = ("KB", "MB", "GB", "TB")
_MAX_MESSAGE = 250  # Windows cuts or refuses longer notifications.
_MAX_NAME = 80  # In one of them.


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


def lasts_text(seconds):
    """How much longer something is kept, rounded up as on the pages for links."""
    days = seconds / 86_400
    return tn("links_days", math.ceil(days)) if days >= 2 else tn("links_hours", max(1, math.ceil(seconds / 3600)))


def title_text(transfer):
    if transfer["folders"] > 1:
        return tn("files_folder_more", transfer["folders"] - 1, name=transfer["name"])
    if transfer["folders"] or transfer["count"] == 1:
        return transfer["name"]
    return t("files_name_more", name=transfer["name"], count=transfer["count"] - 1)


def _without_middle(name, length):
    """A long name keeps its end, which says what kind of file it is."""
    return name if len(name) <= length else name[:length - length // 2 - 1] + "…" + name[-(length // 2):]


def title_line(transfer, width, measure):
    """title_text() in one line of this width, if need be without the middle of the name."""
    name = " ".join(transfer["name"].split())

    def title(length):
        return title_text({**transfer, "name": _without_middle(name, length)})

    low, high = 3, max(3, len(name))
    while low < high:
        middle = (low + high + 1) // 2
        if measure(title(middle)) <= width:
            low = middle
        else:
            high = middle - 1
    return title(low)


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


def _is_for_link(transfer):
    return transfer.get("way") == "link"


def _how_it_came(transfer):
    return t("links_came" if _is_for_link(transfer) else "files_held_while_off")


def _end_text(transfer):
    receiving = transfer["direction"] == "receive"
    held = transfer.get("held", False)  # By the server, for a device that was off.
    kept = held and not receiving  # There it arrives as a whole or not at all.
    reason = transfer["reason"]
    if reason == "done" and _is_for_link(transfer) and not receiving:
        reason = "link_made"
    elif reason == "held_gone" and _is_for_link(transfer):
        reason = "link_gone"
    elif reason == "done":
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
        text += " · " + _how_it_came(transfer)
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
    receiving = transfer["direction"] == "receive"
    parts = [
        t("links_making") if _is_for_link(transfer) and not receiving
        else t("files_receive_from" if receiving else "files_send_to", device=transfer["device"]),
        t("files_state.held_back" if transfer.get("held_back") else f"files_state.{transfer['phase']}",
          done=size_text(transfer["done"]), total=size_text(transfer["total"])),
    ]
    if transfer.get("held") and transfer["phase"] in ("moving", "paused"):
        if receiving:
            parts.insert(1, _how_it_came(transfer))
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


def tray_text(transfers, waiting=0):
    """What is moving now, for the tray menu, or that something waits for the person; empty for neither.

    Without how far it is: the menu is built anew for another text, which closes it on Windows.
    """
    for phase, word in (("moving", ""), ("paused", "paused_")):
        for transfer in transfers:
            if transfer["phase"] == phase and transfer["reason"] is None:
                word += "receiving" if transfer["direction"] == "receive" else "sending"
                if word.endswith("sending") and _is_for_link(transfer):
                    return t(f"tray_link_{phase}")
                return t(f"tray_files_{word}", device=transfer["device"])
    return tn("tray_links_wait", waiting) if waiting else ""


def notification(transfer):
    """Title and message at the end of a transfer; None when the user ended it here."""
    if transfer["reason"] == "cancelled_here":
        return None
    receiving, done = transfer["direction"] == "receive", transfer["reason"] == "done"
    if transfer["reason"] is None:  # The server has it, for a device that is off.
        return t("files_held_title"), status_text(transfer)
    if receiving:
        title = t("notify_download_done" if done else "notify_download_failed")
    elif _is_for_link(transfer):
        title = t("links_made_title" if done else "links_not_made_title")
    else:
        title = t("files_sent_title" if done else "files_not_sent_title")
    if receiving and done:
        name = title_line(transfer, _MAX_NAME, len) if transfer["folders"] else _without_middle(transfer["name"], _MAX_NAME)
        message = tn("files_from_to", 1 if transfer["folders"] else transfer["count"],
                     name=name, device=transfer["device"], folder=transfer["folder"])
        if transfer.get("held"):
            message += ". " + _how_it_came(transfer)
    elif done and _is_for_link(transfer):
        message = t("links_made_text", name=title_text(transfer))
    else:
        message = _end_text(transfer)
    return title, _shortened(message)


def _shortened(message):
    return message if len(message) <= _MAX_MESSAGE else message[:_MAX_MESSAGE - 1] + "…"


# Links (docs/v1/HELD.md, section 6) -----------------------------------------------


def _amount_text(count, size):
    return tn("files_chosen", count, number=number_text(count), size=size_text(size))


def request_text(request):
    """The line below the name of what somebody has sent with a link from here."""
    return t("links_from", name=request["from"] or t("links_somebody")) + " · " + _amount_text(
        request["count"], request["size"])


def request_notification(request):
    sender = request["from"] or t("links_somebody")
    return t("links_waits_title"), _shortened(t(
        "links_waits_text", name=title_line(request, _MAX_NAME, len), sender=sender[0].upper() + sender[1:]))


def link_title(row):
    """What one of the links is for, as far as this device knows."""
    if row["kind"] == "inbox":
        return t("links_inbox" if row["mine"] else "links_inbox_elsewhere")
    return title_text(row) if row["own"] else t("links_elsewhere")


def link_status(row):
    """What is left of it, or how it ended."""
    if row["state"] != "ready":
        return t(f"links_state.{row['state']}")
    if row["kind"] == "inbox":
        parts = [t("links_lasts", left=lasts_text(row["left"])) if row["left"] else t("links_takes_no_more"),
                 t("links_room", used=size_text(row["used"]), most=size_text(row["most"]))]
        if row["waiting"]:
            parts.append(tn("links_waiting", row["waiting"]))
    else:
        parts = [_amount_text(row["count"], row["size"]) if row["own"] else size_text(row["size"]),
                 t("links_lasts", left=lasts_text(row["left"]))]
        if row["downloads"]:
            parts.append(tn("links_downloads_left", row["downloads_left"]) if row["downloads_left"]
                         else t("links_no_downloads_left"))
    return " · ".join(parts)
