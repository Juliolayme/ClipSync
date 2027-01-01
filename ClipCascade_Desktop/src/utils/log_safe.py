"""What the log may say about an error: its kind. The text of an error can quote an address, a path or what was copied."""
_MAX_CAUSES = 4


def kind_of(error):
    """For example "ConnectionError < MaxRetryError < ConnectionRefusedError 10061": from the outside to the reason."""
    kinds, seen, pending = [], [], [error]
    while pending and len(kinds) < _MAX_CAUSES:
        error = pending.pop(0)
        if not isinstance(error, BaseException) or any(error is known for known in seen):
            continue
        seen.append(error)
        number = getattr(error, "winerror", None) or getattr(error, "errno", None) \
            or getattr(getattr(error, "response", None), "status_code", None)
        kinds.append(type(error).__name__ + (f" {number}" if isinstance(number, int) else ""))
        # requests and urllib3 keep the reason in different places.
        pending += [error.__cause__, getattr(error, "reason", None), *error.args, error.__context__]
    return " < ".join(kinds)
