"""The history and the tray panel as web pages in WebView2, through pywebview."""
import base64
import io
import json
import logging
import os
import pathlib
import sys
import tempfile
import threading
import time

import win
from sample import ACTIONS, RAIL, find

STARTED = time.time()
PAGES = pathlib.Path(getattr(sys, "_MEIPASS", pathlib.Path(__file__).parent)) / "web"
HOST = "clipcascade.example"  # Reserved for examples, so nobody can own it. Only ever a folder on this machine.


def main(on_closed=None):
    options = win.options()
    import webview
    from webview.platforms import winforms
    if not winforms.is_chromium:
        # pywebview would go on with the engine of Internet Explorer, and say so only in its log.
        win.user32.MessageBoxW(None, "Máy này chưa có WebView2.", "ClipCascade study", 0x40)
        sys.exit(3)
    from webview.platforms import edgechromium
    from System import Action
    from System.Drawing import Color
    from Microsoft.Web.WebView2.Core import CoreWebView2HostResourceAccessKind as Access, CoreWebView2MemoryUsageTargetLevel as Level

    ready = edgechromium.EdgeChrome.on_webview_ready
    windows = {}

    def on_webview_ready(self, sender, args):
        if not args.IsSuccess:
            # It is registered but broken, or an administrator has forbidden it. pywebview would leave an empty window.
            print("WebView2 did not start:", str(args.InitializationException)[:200], flush=True)
            self.form.Hide()
            win.user32.MessageBoxW(None, "WebView2 không mở được. App sẽ dùng cửa sổ kiểu cũ.", "ClipCascade study", 0x40)
            os._exit(3)
        core = sender.CoreWebView2
        core.SetVirtualHostNameToFolderMapping(HOST, str(PAGES), Access.DenyCors)
        ready(self, sender, args)
        core.Settings.AreDefaultScriptDialogsEnabled = False
        core.Settings.IsZoomControlEnabled = False
        core.Settings.AreHostObjectsAllowed = False
        core.Settings.IsBuiltInErrorPageEnabled = False
        core.Settings.IsGeneralAutofillEnabled = False
        core.Settings.IsReputationCheckingRequired = False  # Nothing to check: no page comes from outside.
        print("WebView2", core.Environment.BrowserVersionString, flush=True)

    def on_navigation_start(self, sender, args):
        if not str(args.Uri).startswith(f"https://{HOST}/"):
            args.Cancel = True
            print("Not opened:", str(args.Uri)[:60], flush=True)

    def on_script_notify(self, sender, args):
        """Takes the place of pywebview's own bridge, which needs eval in the page and can call any method by name."""
        request = json.loads(args.WebMessageAsJson)
        value = answer(self, request)
        sender.CoreWebView2.PostWebMessageAsJson(json.dumps({"reply": request.get("seq"), "value": value}))

    edgechromium.EdgeChrome.on_webview_ready = on_webview_ready
    edgechromium.EdgeChrome.on_navigation_start = on_navigation_start
    edgechromium.EdgeChrome.on_script_notify = on_script_notify
    edgechromium.EdgeChrome.on_new_window_request = lambda self, sender, args: args.set_Handled(True)
    edgechromium.EdgeChrome.clear_user_data = lambda self: None  # The folder stays; nothing private is in it.

    def answer(browser, request):
        operation = request.get("op")
        if operation == "start":
            if options.both and browser.pywebview_window is tray:
                threading.Timer(1, show_tray).start()  # Only now does the page listen.
            return {"dark": options.dark, "probe": options.probe, "rail": RAIL, "actions": ACTIONS, "clips": find("")[2:5]}
        if operation == "list":
            return find(str(request.get("query", "")))
        if operation == "drawn":
            print(f"drawn {time.time() - STARTED:.3f} s after the first line", flush=True)
        elif operation == "probe":
            print("An attack gets", request["probe"], flush=True)
        elif operation == "frames":
            win.tell_frames(request["what"], request["count"], request["seconds"], request["longest"])
        elif operation == "ready":
            form = browser.form
            form.Show()
            form.Activate()
        return None

    def later(window, action):
        """Windows' own objects may only be touched in the thread of the windows."""
        window.native.BeginInvoke(Action(action))

    def tell(window, **message):
        def send():
            core = window.native.webview.CoreWebView2
            if core is not None:  # Otherwise the page is still to come, and puts the focus right itself.
                core.PostWebMessageAsJson(json.dumps(message))
        later(window, send)

    wall = win.LOOK[options.dark]["walls"]
    # The title bar takes the colour that the wall has below it.
    main_window = webview.create_window(
        win.TITLE, f"https://{HOST}/window.html", width=win.WIDTH, height=win.HEIGHT, x=win.PLACE[0], y=win.PLACE[1],
        min_size=(560, 420), hidden=True, background_color=wall[0], text_select=True)
    tray = webview.create_window(
        win.TRAY_TITLE, f"https://{HOST}/tray.html", width=win.TRAY[0], height=win.TRAY[1], min_size=(100, 100),
        hidden=True, frameless=True, easy_drag=False, on_top=True, resizable=False,
        background_color="#000000" if options.tray == "acrylic" else wall[0])
    windows.update(main=main_window, tray=tray)

    def dress_main():
        handle = main_window.native.Handle.ToInt32()
        win.dress(handle, options.dark, caption=win.rgb("#bfe2fd" if not options.dark else "#0e3a69"))
        win.fit(handle, *win.PLACE, win.WIDTH, win.HEIGHT)

    def dress_tray():
        handle = tray.native.Handle.ToInt32()
        win.tool_window(handle)
        if options.tray == "acrylic":
            win.dress(handle, options.dark, backdrop=win.ACRYLIC)
            tray.native.webview.DefaultBackgroundColor = Color.Transparent
        else:
            win.dress(handle, options.dark)
        win.user32.SetWindowPos(handle, None, *win.tray_place(), *win.TRAY, 0x0014)

    main_window.events.before_show += dress_main
    if on_closed:
        main_window.events.closed += on_closed
    tray.events.before_show += dress_tray

    def rest(window):
        """A hidden window gives back what it can. Showing it wakes it up again."""
        def act():
            core = window.native.webview.CoreWebView2
            if options.rest and core is not None and not window.native.Visible:
                core.MemoryUsageTargetLevel = Level.Low
                core.TrySuspendAsync()
        threading.Timer(3, lambda: later(window, act)).start()

    def wake(window):
        core = window.native.webview.CoreWebView2
        if options.rest and core is not None:
            core.Resume()
            core.MemoryUsageTargetLevel = Level.Normal

    def show():
        def act():
            wake(main_window)
            main_window.native.Show()
            main_window.native.Activate()
            main_window.native.webview.Focus()
        later(main_window, act)
        tell(main_window, event="focus")

    def show_tray():
        later(tray, lambda: wake(tray))
        picture = None
        if options.tray == "still":
            with io.BytesIO() as packed:
                win.behind_tray().save(packed, "PNG", compress_level=1)
                picture = base64.b64encode(packed.getvalue()).decode()
        tell(tray, event="behind", picture=picture, dark=options.dark)

    def hide():
        for window in windows.values():
            later(window, window.native.Hide)
            rest(window)

    win.on_event("show", show)
    win.on_event("tray", show_tray)
    win.on_event("hide", hide)

    def begin():
        if not options.hidden:
            main_window.events.shown.wait(20)
            show()
        elif options.rest:
            time.sleep(3)
            rest(main_window)
            rest(tray)

    storage = os.path.join(tempfile.gettempdir(), "ccstudy-webview")
    webview.start(begin, gui="edgechromium", private_mode=True, storage_path=storage)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
