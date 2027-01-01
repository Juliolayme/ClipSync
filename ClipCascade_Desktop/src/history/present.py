"""How history items read on screen. Plain functions, so they can be tested without a window."""
import math
import time

from i18n import t, tn

ELLIPSIS = "…"


def fit_lines(text, width, measure, lines=2):
    """Wrap text into at most `lines` lines of `width`, ending in … when it is cut.

    `measure` returns the width of a string in the font used.
    """
    def longest_prefix(line, suffix=""):
        low, high = 0, len(line)
        while low < high:
            middle = (low + high + 1) // 2
            if measure(line[:middle].rstrip() + suffix) <= width:
                low = middle
            else:
                high = middle - 1
        return low

    text = " ".join(text.split())
    result = []
    while text:
        if measure(text) <= width:
            result.append(text)
            break
        if len(result) == lines - 1:
            result.append(text[:longest_prefix(text, ELLIPSIS)].rstrip() + ELLIPSIS)
            break
        end = max(1, longest_prefix(text))
        if end < len(text) and text[end] != " ":
            # Break between words, unless one word fills the whole line.
            space = text.rfind(" ", 0, end)
            end = space if space > 0 else end
        result.append(text[:end].rstrip())
        text = text[end:].lstrip()
    return "\n".join(result)


def relative_time(then, now=None):
    now = time.time() if now is None else now
    seconds = max(0, now - then)
    if seconds < 60:
        return t("time_now")
    if seconds < 3600:
        return tn("time_minutes", int(seconds // 60))
    if seconds < 24 * 3600:
        return tn("time_hours", int(seconds // 3600))
    days = _day_number(now) - _day_number(then)
    return t("time_yesterday") if days <= 1 else tn("time_days", days)


def _day_number(moment):
    """Days on the local calendar, so "yesterday" follows midnight."""
    local = time.localtime(moment)
    return int((moment + local.tm_gmtoff) // 86400)


def item_title(item):
    if item.get("secret"):
        return t(f"sensitive_name.{item['secret']}")
    if item["kind"] == "image":
        size = t("history_image", width=item["width"], height=item["height"])
        return f"{size} · {item['found']}" if item.get("found") else size
    return item["text"]


def item_details(item, now=None):
    parts = [t("history_pinned")] if item["pinned"] else []
    if item.get("ends_at") is not None:
        left = math.ceil((item["ends_at"] - (time.time() if now is None else now)) / 60)
        parts.append(tn("sensitive_left", left) if left > 1 else t("sensitive_left_short"))
    if item.get("here"):
        parts.append(t("history_here"))
    elif item.get("paused"):
        parts.append(t("history_while_paused"))
    else:
        parts.append(t("history_from_remote" if item["source"] == "remote" else "history_from_local"))
    parts.append(relative_time(item["used_at"], now))
    return " · ".join(parts)


# Pausing sync --------------------------------------------------------------------

def pause_left(pause):
    """How long it still lasts, as the second half of a sentence."""
    minutes = math.ceil(pause["left"] / 60)
    return tn("pause_left", minutes) if minutes > 1 else t("pause_left_short")


def pause_status(pause):
    """For the tray: short, and without a full stop.

    It names the time of the end and not the minutes left: a menu that changes every minute can close
    under the user's hand.
    """
    if pause["left"] is None:
        return t("pause_status_open_end")
    return t("pause_status", time=time.strftime("%H:%M", time.localtime(pause["until"])))


def pause_text(pause):
    """For the history window: the state, and what came in meanwhile."""
    state = t("pause_text_open_end") if pause["left"] is None else t("pause_text", left=pause_left(pause))
    return " ".join(filter(None, (state, pause_arrived(pause))))


def pause_arrived(pause):
    """What came in meanwhile, or ""."""
    kept, lost = pause["arrived"] - pause["lost"], pause["lost"]
    return " ".join(tn(key, count) for key, count in (("pause_kept", kept), ("pause_lost", lost)) if count > 0)
