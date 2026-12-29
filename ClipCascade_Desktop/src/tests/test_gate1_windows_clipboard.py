"""G1-03 / G1-04 on the real Windows clipboard: nothing in win32clipboard is mocked.

A separate process sets the clipboard, as another application would, and the real
monitor thread receives the real WM_CLIPBOARDUPDATE message.
"""
import os
import queue
import subprocess
import sys
import time

import pytest

if sys.platform != "win32":
    pytest.skip("needs the real Windows clipboard", allow_module_level=True)

SRC_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, SRC_DIR)

import win32clipboard  # noqa: E402
import win32con  # noqa: E402

from clipboard import clipboard_monitor_win as monitor  # noqa: E402

HELPER = os.path.join(os.path.dirname(__file__), "windows_clipboard_source.py")
MARKER_SCRIPT = os.path.abspath(
    os.path.join(SRC_DIR, "..", "..", "scripts", "gate1_manual", "win_set_sensitive_clipboard.py"))
SYNC_TIMEOUT = 8
QUIET_PERIOD = 3


@pytest.fixture
def events():
    received = queue.Queue()
    monitor.on_update(lambda kind, content: received.put((kind, content)), True, True)
    deadline = time.monotonic() + 5
    while monitor._hwnd is None and time.monotonic() < deadline:
        time.sleep(0.05)
    assert monitor._hwnd, "clipboard monitor window was not created"
    time.sleep(0.5)
    yield received
    monitor.stop()


def run(*command):
    result = subprocess.run([sys.executable, *command], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr


def source(*args):
    run(HELPER, *args)


def next_event(events, kind):
    try:
        received = events.get(timeout=SYNC_TIMEOUT)
    except queue.Empty:
        pytest.fail(f"no {kind} reached the monitor callback")
    assert received[0] == kind
    return received[1]


def drain(events):
    time.sleep(QUIET_PERIOD)
    while not events.empty():
        events.get_nowait()


def assert_blocked(events, secret):
    """The secret must be on the clipboard, and must not reach the callback."""
    time.sleep(QUIET_PERIOD)
    win32clipboard.OpenClipboard()
    try:
        assert win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT) == secret
    finally:
        win32clipboard.CloseClipboard()
    assert events.empty(), "sensitive clipboard content was handed to the sync callback"


@pytest.mark.parametrize("marker", ["exclude", "history", "cloud", "both"])
def test_marked_text_is_blocked_between_synced_controls(events, marker):
    """WIN-01 to WIN-03, using the same script as the manual checklist."""
    source("text", f"before-{marker}")
    assert next_event(events, "text") == f"before-{marker}"
    drain(events)

    run(MARKER_SCRIPT, "--marker", marker, "--text", f"SECRET-{marker}")
    assert_blocked(events, f"SECRET-{marker}")

    source("text", f"after-{marker}")
    assert next_event(events, "text") == f"after-{marker}"


def test_markers_that_allow_sync_do_not_block(events):
    source("allowed", "allowed-text")
    assert next_event(events, "text") == "allowed-text"


def test_malformed_marker_is_blocked(events):
    source("malformed", "SECRET-malformed")
    assert_blocked(events, "SECRET-malformed")


def test_image_and_file_list(events, tmp_path):
    source("image", "7")
    image = next_event(events, "image")
    assert image.size == (40, 30) and image.convert("RGB").getpixel((5, 5)) == (7, 100, 200)
    drain(events)

    names = [str(tmp_path / name) for name in ("một.txt", "hai.txt")]
    for name in names:
        with open(name, "w", encoding="utf-8") as output:
            output.write("x")
    source("files", *names)
    assert list(next_event(events, "files")) == names


def test_cells_are_text_and_pictures_stay_pictures(events):
    """Excel puts copied cells on the clipboard as text and as a picture of the cells."""
    cells = "Tên\tSố\r\nCám\t12\r\n"
    source("cells", cells, "60")
    assert next_event(events, "text") == cells
    drain(events)
    source("cells", " \r\n", "61")  # A picture with blank text beside it.
    assert next_event(events, "image").convert("RGB").getpixel((5, 5)) == (61, 100, 200)


def test_ordinary_excel_cells_are_not_taken_for_a_secret(events):
    """Excel 16 marks every copy of cells as "not for monitors"."""
    cells = "Tên\tSố\r\nCám\t12\r\n"
    source("excel-cells", cells, "63")
    assert next_event(events, "text") == cells


def test_excel_cells_with_another_marker_are_blocked(events):
    source("marked-excel-cells", "SECRET-excel")
    assert_blocked(events, "SECRET-excel")


def test_marked_cells_are_blocked(events):
    """The text must not get past the markers by another way."""
    source("marked-cells", "SECRET-cells", "62")
    assert_blocked(events, "SECRET-cells")


def test_clipboard_briefly_held_by_another_application(events):
    """WIN-05: the owner reopens the clipboard just when the monitor reads it."""
    with subprocess.Popen([sys.executable, HELPER, "busy", "busy-text"]) as process:
        assert next_event(events, "text") == "busy-text"
        assert process.wait(timeout=20) == 0


def test_delay_rendered_images_are_synced(events):
    """WIN-07: like Office, the owner promises an image and renders it only when asked."""
    process = subprocess.Popen(
        [sys.executable, "-u", HELPER, "delayed-images"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        lost = []
        for red in range(1, 6):
            process.stdin.write(f"{red}\n")
            process.stdin.flush()
            assert process.stdout.readline().strip() == f"set {red}"
            try:
                kind, image = events.get(timeout=SYNC_TIMEOUT)
            except queue.Empty:
                lost.append(red)
                continue
            assert kind == "image" and image.convert("RGB").getpixel((5, 5)) == (red, 100, 200)
            # The monitor waits 0.5 s before reading. An earlier render means something
            # else asked for the image, so its render-while-reading path was not tested.
            rendered = process.stdout.readline().split()
            assert rendered[0] == "rendered" and float(rendered[1]) >= 0.45, rendered
            drain(events)
        assert not lost, f"{len(lost)} of 5 delay-rendered images were dropped"
    finally:
        process.kill()
        process.wait()


def test_quitting_does_not_wait_for_a_program_that_stopped_responding(events, monkeypatch):
    monkeypatch.setattr(monitor, "STOP_TIMEOUT", 1)
    thread = monitor._clipboard_thread
    with subprocess.Popen([sys.executable, "-u", HELPER, "silent"], stdout=subprocess.PIPE, text=True) as process:
        try:
            assert process.stdout.readline().strip() == "asked"
            start = time.monotonic()
            monitor.stop()
            assert time.monotonic() - start < 5
            assert thread.is_alive(), "the monitor was not held up, so nothing was tested"
        finally:
            process.kill()
    thread.join(40)
    assert not thread.is_alive(), "the monitor did not end once the program was gone"

    # Starting again works.
    received = queue.Queue()
    monitor.on_update(lambda kind, content: received.put((kind, content)), True, True)
    time.sleep(1)
    source("text", "sau đó")
    assert next_event(received, "text") == "sau đó"
