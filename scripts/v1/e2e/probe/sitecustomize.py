"""Lets the end-to-end check look inside a desktop app that was started normally.

Python loads this file by itself because the check puts its folder on PYTHONPATH.
`python main.py` therefore runs unchanged. The probe only answers questions and
clicks tray entries, which a virtual display without a tray area cannot offer.
"""
import json
import os
import sys
import threading


def _application():
    import gc

    module = sys.modules.get("core.application")
    if module is None or not hasattr(module, "Application"):
        return None
    if _application.found is None:
        _application.found = next(
            (thing for thing in gc.get_objects() if type(thing) is module.Application), None)
    return _application.found


_application.found = None


def _tray(app):
    return app.stomp_manager.sys_tray


def _status(app, request):
    if app is None or not hasattr(app, "transport_manager"):
        return {"connected": False, "tray": False}
    tray = _tray(app)
    result = {"connected": bool(app.transport_manager.is_connected), "tray": tray is not None}
    if tray is not None:
        result.update(
            menu=[str(entry) for entry in tray.icon.menu],
            keys=[getattr(entry, "_clipcascade_key", None) for entry in tray.icon.menu], state=tray._connection_status(),
            stats=app.transport_manager.get_stats())
        panel = getattr(tray, "share_panel", None)
        result["share"] = panel and panel.page.state
        result["peers"] = app.p2p_manager.live_connections
    return result


def _entries(menu):
    for entry in menu:
        yield entry
        if entry.submenu:
            yield from _entries(entry.submenu)


def _click(app, request):
    """Do what clicking this entry of the tray menu does."""
    tray = _tray(app)
    for entry in _entries(tray.icon.menu):
        if getattr(entry, "_clipcascade_key", None) == request["key"]:
            if not entry.enabled:
                raise RuntimeError("the entry is greyed out")
            entry(tray.icon)
            return True
    raise RuntimeError("no such entry in the tray menu")


def _history(app, request):
    app.history_service.flush()
    return {"items": app.history_service.list(request.get("query", "")),
            "persistent": app.history_service.persistent}


def _fill_history(app, request):
    """Many small items, written the same way as real copies but without waiting for each."""
    for number in range(request["count"]):
        app.history_service.record("text", f"mục số {number}: " + "nội dung thử " * 12)
        app.history_service.flush()
    return len(app.history_service.list())


def _pause(app, request):
    return app.pause.snapshot()


def _pins(app, request):
    """Everything the history window can do about a pinned item, by its text."""
    history, do = app.history_service, request["do"]
    if do == "clear":
        return history.clear()
    if do == "switch":
        return app.pins.set_enabled(request["on"])
    row = next(item["id"] for item in history.list() if item.get("text") == request["text"])
    return history.delete(row) if do == "delete" else history.set_pinned(row, do == "pin")


def _setting(app, request):
    return app.config.data[request["name"]]


def _files(app, request):
    import file_operations
    return file_operations.run(app.file_service, request)


def _link(app, request):
    """What the window with the code for a phone says, without the code."""
    view = app.link_service.snapshot()
    return {**{name: value for name, value in view.items() if name != "rows"}, "open": app.link_panel.is_open}


def _found(app, request):
    """What the sign-in window shows from the network. Asks Tk nothing: this is another thread, maybe before its loop."""
    import gc
    for thing in gc.get_objects():
        if type(thing).__name__ == "LoginForm":
            return [url for url, _ in (getattr(thing, "_shown_servers", None) or [[]])[0]]
    return None


def _account(app, request):
    import key_operations
    if app is None or not hasattr(app, "transport_manager"):
        return None
    return {**key_operations.account(app.config, app.transport_manager, app.file_service),
            "question": key_operations.question(), "unknown": app.mover._unknown if hasattr(app, "mover") else False}


def _secrets(app, request):
    import key_operations
    return key_operations.secrets(app.config)


_OPERATIONS = {
    "account": _account, "secrets": _secrets,
    "status": _status, "click": _click, "history": _history, "fill_history": _fill_history, "setting": _setting,
    "files": _files, "link": _link, "found": _found, "pause": _pause, "pins": _pins, "pid": lambda app, request: os.getpid(),
}


def _serve(listener, operations, find_subject):
    while True:
        connection, _ = listener.accept()
        with connection, connection.makefile("rw", encoding="utf-8") as stream:
            try:
                request = json.loads(stream.readline())
                answer = {"value": operations[request["op"]](find_subject(), request)}
            except Exception as error:
                answer = {"error": f"{type(error).__name__}: {error}"}
            stream.write(json.dumps(answer) + "\n")
            stream.flush()


def start(operations, find_subject):
    import socket

    listener = socket.create_server(("127.0.0.1", 0))
    threading.Thread(target=_serve, args=(listener, operations, find_subject), name="E2EProbe", daemon=True).start()
    if sys.platform != "win32":
        import faulthandler
        import signal
        faulthandler.register(signal.SIGUSR1, all_threads=True)  # To see where a hung app hangs.
    path = os.environ["CLIPCASCADE_E2E_PROBE"]
    with open(path + ".new", "w") as target:
        target.write(str(listener.getsockname()[1]))
    os.replace(path + ".new", path)


# The history window and other helpers inherit the environment; only the app itself is probed.
if os.environ.get("CLIPCASCADE_E2E_PROBE") and sys.orig_argv[-1].endswith("main.py"):
    start(_OPERATIONS, _application)
