"""One real desktop app on Windows and a scripted second device, through the real server."""
import ctypes
import io
import os
import statistics
import subprocess
import sys
import time
from ctypes import wintypes

import win32api
import win32clipboard
import win32con
import win32gui
from PIL import Image, ImageGrab

from harness import REPO, Report, Server, picture, pixels, print_logs, wait
from windows_desktop import HELPER, WindowsApp, click, clipboard_text, copy, sign_in as type_sign_in, window

sys.path.insert(0, str(REPO / "ClipCascade_Mobile" / "scripts" / "smoke"))
from peer import Peer  # noqa: E402

ACCOUNT, PASSWORD = "lan", "Mat-khau-2026"

report = Report("Relay mode, one Windows desktop and a scripted device")
server = Server(18080)
downloads = None


pc = WindowsApp("pc", "vi", {"default_file_download_location": str(REPO / "e2e-work" / "saved")})
peer = None


def clipboard_image():
    try:
        image = ImageGrab.grabclipboard()
    except OSError:
        return None
    if not isinstance(image, Image.Image):
        return None
    with io.BytesIO() as output:
        image.convert("RGB").save(output, format="PNG")
        return output.getvalue()


def changes():
    return ctypes.windll.user32.GetClipboardSequenceNumber()


def sign_in():
    global peer
    server.start()
    server.add_user(ACCOUNT, PASSWORD)
    os.makedirs(REPO / "e2e-work" / "saved", exist_ok=True)
    pc.start()
    type_sign_in(pc, server.url, ACCOUNT, PASSWORD)
    pc.wait_ready(60)
    peer = Peer(server.url, ACCOUNT, PASSWORD)
    peer.connect()
    time.sleep(1.5)
    return "typed into the sign-in window"


def text_both_ways():
    for text in ("Đường Nguyễn Huệ, Thừa Thiên Huế", "👍🏽 👨‍👩‍👧‍👦 🇻🇳", "dòng một\r\n\tdòng hai\r\n", "  hai đầu  "):
        copy("text", text)
        assert peer.wait_for(text, 15), f"{text!r} was not sent; the other device has {peer.received[-1:]}"
        back = f"{text} <-"
        peer.send(back)
        wait(lambda: clipboard_text() == back, f"{back!r} on the clipboard", 15)
        time.sleep(1.2)


def image_both_ways():
    peer.forget()
    copy("image", 40)
    assert peer.wait_for_image(15), "the picture was not sent"
    size, data = pixels(next(content for kind, content in peer.received if kind == "image"))
    assert size == (40, 30) and data[:3] == bytes((40, 100, 200)), (size, data[:3])
    content = picture(90)
    peer.send(content, "image")
    wait(lambda: (clipboard_image() or b"") and pixels(clipboard_image()) == pixels(content), "the picture", 15)
    time.sleep(1.2)
    logo = picture(91, mode="RGBA")
    peer.send(logo, "image")
    wait(lambda: (clipboard_image() or b"") and pixels(clipboard_image())[1][9:12] == bytes((91, 90, 160)),
         "the picture with a transparent corner", 15)
    assert pixels(clipboard_image())[1][:3] == b"\xff\xff\xff", "the transparent corner is not white"


def file_both_ways():
    name, content = "Báo cáo tháng 12 (bản 1).bin", bytes(range(256)) * 2000 + os.urandom(1000)
    path = pc.home / name
    path.write_bytes(content)
    peer.forget()
    copy("files", path)
    wait(lambda: any(kind == "files" for kind, _ in peer.received), "the file on the other device", 15)
    received = next(value for kind, value in peer.received if kind == "files")
    assert {key: bytes(value) for key, value in received.items()} == {name: content}, "the file differs"
    content = content[::-1]
    peer.send({name: content}, "files")
    wait(lambda: "download" in pc.ask("status")["keys"], "the download entry in the tray menu", 15, 0.2)
    pc.ask("click", key="download")
    saved = REPO / "e2e-work" / "saved" / name
    wait(lambda: saved.exists() and saved.stat().st_size == len(content), "the saved file", 15)
    assert saved.read_bytes() == content, "the saved file differs"
    return f"{len(content)} bytes, identical"


def no_echo():
    time.sleep(1.5)
    for kind, content in (("text", f"một lần {time.time()}"), ("image", picture(123))):
        peer.forget()
        before = changes()
        peer.send(content, kind)
        wait(lambda: changes() > before, "the change", 15)
        time.sleep(2.5)
        settled = changes()
        time.sleep(1)
        assert changes() == settled, "the clipboard keeps changing"
        assert not peer.received, f"the {kind} came back"
    peer.forget()
    copy("text", "chỉ gửi một lần")
    assert peer.wait_for("chỉ gửi một lần", 15)
    time.sleep(2)
    assert len(peer.received) == 1, f"sent {len(peer.received)} times"


def rapid_copies():
    peer.forget()
    win32clipboard.OpenClipboard()
    win32clipboard.CloseClipboard()
    for number in range(20):
        for _ in range(50):
            try:
                win32clipboard.OpenClipboard()
                break
            except win32clipboard.error:
                time.sleep(0.01)
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, f"nhanh {number}")
        win32clipboard.CloseClipboard()
        time.sleep(0.1)
    assert peer.wait_for("nhanh 19", 20), f"the last copy was not sent; got {peer.received}"
    time.sleep(4)
    assert peer.received[-1] == ("text", "nhanh 19"), peer.received
    for number in range(20):
        peer.send(f"về nhanh {number}")
        time.sleep(0.05)
    wait(lambda: clipboard_text() == "về nhanh 19", "the last text received", 20)
    peer.forget()
    time.sleep(3)
    assert clipboard_text() == "về nhanh 19" and not peer.received, f"came back: {peer.received}"
    return f"20 each way; {len(peer.received)} came back"


def delay():
    out, back = [], []
    for number in range(20):
        text = f"đo {number}"
        win32clipboard.OpenClipboard()
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, text)
        win32clipboard.CloseClipboard()
        started = time.monotonic()
        assert peer.wait_for(text, 15)
        out.append(time.monotonic() - started)
        time.sleep(0.8)
        started = time.monotonic()
        peer.send(text + " về")
        wait(lambda: clipboard_text() == text + " về", "the text", 15, 0.005)
        back.append(time.monotonic() - started)
        time.sleep(0.8)
    return "; ".join(
        f"{name}: median {statistics.median(times) * 1000:.0f} ms, worst {max(times) * 1000:.0f} ms"
        for name, times in (("from Windows", out), ("to Windows", back)))


def history():
    items = pc.ask("history")
    assert items["persistent"], "Windows has a credential store, so the history must be on disk"
    newest = items["items"][:2]
    assert [(item["text"], item["source"]) for item in newest] == [("đo 19 về", "remote"), ("đo 19", "local")], newest
    started = time.monotonic()
    pc.ask("click", key="history")
    handle = wait(lambda: window("Lịch sử sao chép"), "the history window", 30, 0.01)
    opened = time.monotonic() - started
    time.sleep(1)
    peer.forget()
    click(handle, 40, 60)
    pc.type("do 12 ve")
    time.sleep(1)
    pc.key(win32con.VK_RETURN)
    assert peer.wait_for("đo 12 về", 10), f"copying again did not send it; got {peer.received}"
    return f"right sources; window after {opened:.2f} s; copied again and sent on"


def paused():
    peer.forget()
    copy("text", "trước khi tạm dừng")
    assert peer.wait_for("trước khi tạm dừng", 15)
    pc.ask("click", key="pause_open_end")
    time.sleep(1)
    copy("text", "chép khi tạm dừng")
    peer.send("đến khi tạm dừng")
    wait(lambda: pc.ask("history")["items"][0].get("paused"), "the arrival in the history", 15)
    assert clipboard_text() == "chép khi tạm dừng", "what arrived replaced what was being copied"
    pc.quit()
    pc.start()
    pc.wait_ready(60)
    assert pc.ask("pause") == {"active": True, "left": None, "until": None, "arrived": 1, "lost": 0}
    copy("text", "chép khi tạm dừng, sau khi mở lại")
    time.sleep(2)
    pc.ask("click", key="resume")
    time.sleep(3)
    texts = [content for _, content in peer.received]
    assert texts == ["trước khi tạm dừng"], texts
    assert not [item for item in pc.ask("history")["items"] if "chép khi tạm dừng" in item.get("text", "")]
    copy("text", "sau khi tạm dừng")
    assert peer.wait_for("sau khi tạm dừng", 15)
    return "nothing left, also not over a restart; what arrived is in the history"


def snippets():
    """Written, filled in and copied with the keyboard, as a person does."""
    peer.forget()
    pc.ask("click", key="history")
    handle = wait(lambda: window("Lịch sử sao chép"), "the history window", 30, 0.01)
    time.sleep(1)
    click(handle, 40, 110)
    pc.key(win32con.VK_TAB)
    time.sleep(0.5)
    pc.key(ord("N"), control=True)
    time.sleep(0.5)
    pc.type("Chao {ten}, {{x}")
    pc.key(win32con.VK_RETURN, control=True)
    time.sleep(1)
    pc.key(win32con.VK_RETURN)
    time.sleep(0.5)
    pc.type("Hoa")
    pc.key(win32con.VK_RETURN)
    assert peer.wait_for("Chao Hoa, {x}", 10), f"got {peer.received}"
    raw = (pc.user_data / "ClipCascade" / "SNIPPETS").read_bytes()
    assert b"Chao" not in raw, "the file can be read"
    return "written, filled in, copied and sent on; the file cannot be read"


def thousand_items():
    assert pc.ask("fill_history", count=1000) >= 1000
    times = []
    for _ in range(3):
        started = time.monotonic()
        pc.ask("click", key="history")
        handle = wait(lambda: window("Lịch sử sao chép"), "the history window", 30, 0.005)
        visible = time.monotonic() - started
        left, top, right, bottom = win32gui.GetWindowRect(handle)
        wait(lambda: len(ImageGrab.grab((left + 20, top + 140, left + 300, top + 300)).getcolors(1 << 20)) > 8,
             "rows in the window", 20, 0.005)
        times.append((visible, time.monotonic() - started))
        pc.key(win32con.VK_ESCAPE)
        wait(lambda: not window("Lịch sử sao chép"), "the window to close", 10)
        time.sleep(0.5)
    return "; ".join(f"window {visible * 1000:.0f} ms, rows {shown * 1000:.0f} ms" for visible, shown in times)


def cells_from_excel():
    """Excel offers copied cells as text and as a picture of the cells."""
    time.sleep(1.5)
    peer.forget()
    sys.path.insert(0, str(HELPER.parent))
    from windows_clipboard_source import dib, set_clipboard
    set_clipboard((win32con.CF_UNICODETEXT, "Tên\tSố\r\nCám\t12\r\n"), (win32con.CF_DIB, dib(60)))
    with peer.arrived:
        peer.arrived.wait_for(lambda: peer.received, 10)
    assert peer.received and peer.received[0][0] == "text", (
        f"the other device got {[kind for kind, _ in peer.received]} and cannot paste the text")
    assert peer.received[0][1] == "Tên\tSố\r\nCám\t12\r\n", peer.received
    time.sleep(1.5)
    assert len(peer.received) == 1, f"also sent {[kind for kind, _ in peer.received[1:]]}"


def password_changed():
    server.change_password(ACCOUNT, PASSWORD, "Mat-khau-moi-2027")
    wait(lambda: pc.ask("status").get("state") == "Cần đăng nhập lại", "the menu to say what to do", 20, 0.2)
    pc.quit("logout")
    pc.start()
    handle = wait(lambda: window("ClipCascade"), "the sign-in window", 60, 0.1)
    time.sleep(1)
    click(handle)
    pc.type("Mat-khau-moi-2027")
    pc.key(win32con.VK_RETURN)
    pc.wait_ready(60)
    return "cut off, the menu says to sign in again, the new password works"


def idle_cost(seconds=30):
    handle = win32api.OpenProcess(win32con.PROCESS_QUERY_INFORMATION | win32con.PROCESS_VM_READ, False, pc.process.pid)

    def used():
        times = [wintypes.FILETIME() for _ in range(4)]
        ctypes.windll.kernel32.GetProcessTimes(wintypes.HANDLE(int(handle)), *map(ctypes.byref, times))
        return sum((value.dwHighDateTime << 32 | value.dwLowDateTime) for value in times[2:]) / 1e7

    before = used()
    time.sleep(seconds)
    memory = subprocess.run(
        ["powershell", "-NoProfile", "-Command", f"(Get-Process -Id {pc.process.pid}).WorkingSet64"],
        capture_output=True, text=True, timeout=60).stdout.strip()
    return f"{(used() - before) / (seconds) * 100:.1f}% of one CPU over {seconds} s, {int(memory) // 2 ** 20} MB"


def restart():
    copy("text", "giữ lại sau khi mở lại")
    assert peer.wait_for("giữ lại sau khi mở lại", 15)
    pc.quit()
    raw = pc.history_file.read_bytes()
    assert not (pc.folder / "CLIPBOARD_HISTORY").exists(), "the history is in the folder all accounts share"
    assert "giữ lại".encode() not in raw, "the history file can be read"
    pc.start()
    pc.wait_ready(60)
    kept = [item.get("text") for item in pc.ask("history")["items"]]
    assert "giữ lại sau khi mở lại" in kept, "the history is gone"
    time.sleep(1)
    copy("text", "sau khi mở lại")
    assert peer.wait_for("sau khi mở lại", 15)
    return f"still signed in, {len(kept)} items kept, file unreadable from outside"


def main():
    check = report.check
    report.need("Sign in", sign_in)
    check("Text both ways", text_both_ways)
    check("Image both ways", image_both_ways)
    check("File both ways", file_both_ways)
    check("Nothing comes back", no_echo)
    check("Rapid copies", rapid_copies)
    check("Sync delay", delay)
    check("History", history)
    check("Paused", paused)
    check("Snippets", snippets)
    check("History window with 1,000 items", thousand_items)
    check("Idle cost", idle_cost)
    check("Restart the app", restart)
    check("Cells copied from Excel", cells_from_excel)
    check("Password changed on the web", password_changed)
    check("Quit", lambda: pc.quit() or "from the tray menu")


try:
    main()
finally:
    pc.kill()
    server.stop()
    code = report.finish()
    if code:
        print_logs([pc], [server])
sys.exit(code)
