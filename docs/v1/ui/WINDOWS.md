# The new look on Windows: which way to build it

A study of 1 January 2027 for the look in `LOOK.md`. Nothing of it is in the app, and the app's requirements are unchanged.
The same two things were built three times, packed like the app and measured on one Windows runner: the history with 500 rows and its search, and the panel at the tray icon. The prototypes and the measuring are in `windows-study/`, the workflow is `ui-windows-study.yml`. `windows-study/which.txt` says what it measures (`now tk web qt`, or `none` for only the trial below); `[sizes]` in the commit message also packs the whole app with each library.

**Recommendation: a web view (pywebview with the WebView2 that Windows brings).** It is the chosen mock-up itself, with its motion, and not a copy of it. It adds 1 MB. Its price is memory: about 110 MB more while the window is kept ready. If that is too much for the owner, PySide6 (Qt Widgets) is the good second choice. tkinter is not. **A new library is the owner's decision.**

## Numbers

Windows Server 2025 (build 26100), 4 virtual cores, **no graphics chip**, 1024 × 768 at 64 Hz, PyInstaller 6.22.3 `--onefile`. Good for comparing with each other, not for promising. All from run [53084915846](https://github.com/Juliolayme/ClipSync/actions/runs/53084915846) unless another is named. Two other runs (53082154945, and 53087504522 for web and Qt) gave the same order.

| | Today's window | tkinter, new look | Web view | Qt Widgets |
|---|---|---|---|---|
| The whole app packed with it (now 87.2 MB, run 53082154945) | – | +0 | **+1.1 MB** | **+19.8 MB**, +41.1 with all that PyInstaller takes along (Qt Quick: +165.5, not trimmed) |
| The prototype alone | 20.0 MB | 18.7 | 18.4 | 34.7 |
| First start, nothing in the cache, until drawn | 4.1 s | 3.3 | 6.2 | 4.1 |
| Later starts, middle of 5 | 1.9 s | 1.5 | 1.8 | 1.6 |
| Kept ready and hidden, then shown until drawn | 191 ms, builds it then | 47 to 93 | 46 to 126, **669 the first time** | 46 to 94 |
| Panel, blurred still picture behind it | – | 96 to 145 | 95 to 144 | 112 to 144 |
| Panel, glass from Windows | – | 46 to 80, **words broken** | 47 to 64 | 47 to 80 |
| Memory of its own, open, all processes | 28 MB | 32 | **149** (187 after much scrolling) | **33** |
| Memory of its own, ready and hidden | 19 MB | 31 | **137**, 106 when told to rest | **29** |
| Key pressed until the 500 rows are filtered | 79 ms, 40 of them on purpose | 31 | 63 | 31 |
| Scrolling: new pictures on the screen each second | 20 | 20 | 32 | 30 |
| Scrolling: drawn, by its own count | – | 20 | 64, never more than 16 ms apart | 81 |
| The drop: new pictures on the screen each second | – | 28 | 32 | 28 |
| Told to a screen reader | nothing | nothing | every row, button and field | every row, button and field |
| Windows' text size at 150% | ignored | ignored | **everything grows and the page rearranges itself** | ignored |
| Windows Defender | clean | clean | clean | clean |

The camera on the screen managed only 31 to 47 looks a second, so "on the screen" has its ceiling there and the own count says more. Memory is the private part of the working set. Qt's and Tk's own counts for the drop cannot be compared: Qt paints nothing while the drop stands on the same pixel, Tk draws faster than any screen.

## Pictures

Left to right tkinter, web view, Qt:

![History](windows/history.jpg)

The panel with a blurred still picture behind it (first three) and with the glass from Windows (last three). On this server Windows draws only grey there. In the fourth the words are gone: that is tkinter.

![Panel](windows/panel.jpg)

Also: `windows/now.jpg` (today), `windows/web-text-150.jpg` (text size 150%), `windows/trial.jpg` (what the owner would see).

## What was found

**tkinter** comes surprisingly near in a still picture, and breaks in use:
- No widget can be see-through. The search field is one flat colour cut into the glass.
- With the glass of Windows behind it, every word loses its solidity (fourth panel above). Only the blurred still picture works.
- The list reaches 20 pictures a second. Today's list does no better; why was not looked into.
- Every button, switch, sheet and focus ring would have to be drawn and made to work by hand, and a screen reader is told nothing of it. That is so today as well.
- The title bar in the colour of the wall works, also in today's windows.

**Web view**
- The pages use `look.css`, `screens.css` and the fonts of the mock-up unchanged, with 25 lines of their own. Website, mock-up and Windows could keep one look in one place.
- A page that is hidden draws nothing, so the first showing takes up to 0.7 s, later ones about 0.1 s.
- Resting (`MemoryUsageTargetLevel` low and `TrySuspendAsync`) saves 30 MB. Fewer renderer processes save nothing more.
- pywebview's own bridge to Python needs `eval` in the page, can call any public method by name, and its local pages come from a small web server on this machine. The prototype uses none of the three: the folder is mapped to an address that exists only inside the window, and messages go through one function that knows a few operations.
- Words from the clipboard only ever become text. The rules of the page (Content-Security-Policy with Trusted Types) forbid markup from text. What an attack would try was tried: markup, `eval`, loading from outside, a new window, leaving the page. All refused.
- **The runtime of Microsoft opens connections to Microsoft by itself** (port 443, also with background networking switched off). The app sends nothing there and no content was seen going out, but it was not read either. Anybody asking should be told.
- Without WebView2 pywebview silently uses the engine of Internet Explorer, or leaves an empty window. The prototype notices both (only the second was tried) and can open today's window instead.
- The prototype replaces five inner functions of pywebview. Its version has to be pinned and looked at before each update.

**Qt Widgets (PySide6)**
- The most frugal and the fastest, one process, and no need for anything on the machine. It would also serve Linux and macOS, which use the same `gui/` today.
- Every pane, slope and motion has to be written again in Python and kept in step with the CSS. Pages that come in, things that shrink when pressed and a live blur below a sheet were not tried; Widgets have no ready answer for them. Qt Quick has, and costs far more room.
- Words have to be set to plain text by hand, or Qt reads a copied `<b>` as a command.
- Licence: LGPL 3, which goes with GPL 3.0. From memory, not checked by a lawyer; the same for pywebview (BSD, read in its package) and Microsoft's three small files that it brings along (licence not read).

**All of them**: a blur of what is *behind* the window comes either from Windows or from a still picture taken just before the panel opens (kept in memory only, never written). The corners then are the 8 px of Windows, not the 28 of the mock-up. The title bar stays the one of Windows, in the colour of the wall, so that moving, snapping and the close button work as people know them.

## What it costs to build

Now: 4,865 lines of windows in `gui/` (without tray and menu), and 117 window tests in 2,760 lines.

| | Web view | Qt Widgets |
|---|---|---|
| New, estimated | 600 lines Python, 2,000 JavaScript and HTML, 200 CSS | 4,000 to 4,500 lines Python |
| Window tests | written anew against the page, about 1,500 lines | nearly all ported, about 2,700 |
| What stays | the tray and its menu (`tray.py`, `windows_tray.py`, 1,233 lines), all services, history, files, pins, keys, `i18n.py`, and the `*panel.py` files: they already answer plain messages over a pipe, which fits both | the same |
| Today's windows | stay as the safety net without WebView2, and for Linux and macOS: two sets to look after | can go in the end |

## Steps, each one shippable

Begin after the other branches that change `gui/` are merged.

1. **The window and the history.** One process owns the new window and the panel. History and snippets are in it, the other four parts of the rail open today's windows. A setting in the menu goes back to the old window, and so does a missing WebView2.
2. **The panel.** A left click on the icon opens it. The right click keeps the whole menu of today, so no function can get lost.
3. **Sync and files**, with dragging files in.
4. **Share and settings**: devices, programs, key, updates.
5. **Sign-in and questions** last, because without them nobody gets in.

Each step: the old window's tests stay green, each of its functions gets a test in the page, and the owner tries that part before the next begins.

## Risks

| Risk | Answer |
|---|---|
| The owner's tested functions | Services and messages do not change, only who draws. One part at a time, with the way back in the menu |
| Memory on a small machine | Rest when hidden. If that is not enough, end the process after some minutes and accept a start of 1 to 2 s |
| WebView2 missing, forbidden or broken | Today's window opens |
| A hole in the page reaches the clipboard | The rules above, tested in every build; a short list of operations; no content from outside |
| An update of Edge changes something | The pages are plain HTML and CSS; the tests run on the newest runner |
| Two sets of windows | Decide after step 5 whether Linux and macOS follow |

## Only a real Windows 11 can tell

- Whether the glass of Windows behind the panel looks good and the words on it stay readable (4.5 to 1). Windows answered "yes" to the request here and drew grey.
- Round corners, and how smooth it is with a graphics chip and a 60 or 144 Hz screen.
- Memory and starting time there, two screens with different scaling, typing with Unikey, Narrator itself, and a real drop of files.

For this there is **`ClipCascade-xem-thu.exe`** (18.6 MB, examples only, connects to nothing of ours). It explains in Vietnamese what to press, and when it is closed it writes `ClipCascade-ket-qua.txt` beside itself with the version of Windows, the frames, the memory and what Windows answered. It is the download `ClipCascade-xem-thu` of the newest run of the workflow "UI Windows study"; GitHub asks for a sign-in and keeps it for 14 days. It is not signed, so Windows may warn. A robot has played it through on the runner.
