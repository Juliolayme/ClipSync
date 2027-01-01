"""The history and the tray panel as web pages in WebView2, through pywebview."""
import base64
import io
import json
import logging
import os
import pathlib
import sys
import tempfile
import time

import win
from sample import ACTIONS, RAIL, find

STARTED = time.time()
PAGES = pathlib.Path(getattr(sys, "_MEIPASS", pathlib.Path(__file__).parent)) / "web"
HOST = "clipcascade.example"  # Reserved for examples, so nobody can own it. Only ever a folder on this machine.


def main():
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
    from Microsoft.Web.WebView2.Core import CoreWebView2HostResourceAccessKind as Access

    ready = edgechromium.EdgeChrome.on_webview_ready
    windows = {}

    def on_webview_ready(self, sender, args):
        if not args.IsSuccess:
            print("WebView2 did not start:", args.InitializationException, flush=True)
            return ready(self, sender, args)
        core = sender.CoreWebView2
        core.SetVirtualHostNameToFolderMapping(HOST, str(PAGES), Access.DenyCors)
        ready(self, sender, args)
        core.Settings.AreDefaultScriptDialogsEnabled = False
        core.Settings.IsZoomControlEnabled = False
        core.Settings.AreHostObjectsAllowed = False
        core.Settings.IsBuiltInErrorPageEnabled = False
        core.Settings.IsGeneralAutofillEnabled = False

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
            return {"dark": options.dark, "rail": RAIL, "actions": ACTIONS, "clips": find("")[2:5]}
        if operation == "list":
            return find(str(request.get("query", "")))
        if operation == "drawn":
            print(f"drawn {time.time() - STARTED:.3f} s after the first line; an attack gets {request['probe']}", flush=True)
        elif operation == "ready":
            form = browser.form
            form.Show()
            form.Activate()
        return None

    def later(window, action):
        """Windows' own objects may only be touched in the thread of the windows."""
        window.native.BeginInvoke(Action(action))

    def tell(window, **message):
        later(window, lambda: window.native.webview.CoreWebView2.PostWebMessageAsJson(json.dumps(message)))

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
    tray.events.before_show += dress_tray

    def show():
        def act():
            main_window.native.Show()
            main_window.native.Activate()
            main_window.native.webview.Focus()
        later(main_window, act)
        tell(main_window, event="focus")

    def show_tray():
        picture = None
        if options.tray == "still":
            with io.BytesIO() as packed:
                win.behind_tray().save(packed, "PNG", compress_level=1)
                picture = base64.b64encode(packed.getvalue()).decode()
        tell(tray, event="behind", picture=picture, dark=options.dark)

    def hide():
        for window in windows.values():
            later(window, window.native.Hide)

    win.on_event("show", show)
    win.on_event("tray", show_tray)
    win.on_event("hide", hide)

    def begin():
        if not options.hidden:
            main_window.events.shown.wait(20)
            show()

    storage = os.path.join(tempfile.gettempdir(), "ccstudy-webview")
    webview.start(begin, gui="edgechromium", private_mode=True, storage_path=storage)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
