"""One file for the owner: shows the prototype on a real Windows 11 and writes down what only such a machine can tell."""
import io
import os
import pathlib
import sys
import threading
import time
import traceback
import winreg

import win


class Notes(io.TextIOBase):
    """Keeps what the prototype prints."""
    lines = ""

    def write(self, text):
        self.lines += text
        return len(text)


def setting(path, name):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return None


def main():
    notes = sys.stdout = Notes()
    look = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
    answer = win.user32.MessageBoxW(
        None, "Đây là bản xem thử giao diện mới, nội dung là ví dụ.\n\n"
        "1. Cuộn danh sách lên xuống vài giây.\n2. Bấm các mục bên trái để xem giọt nước trượt.\n3. Gõ hop vào ô Tìm kiếm.\n"
        "4. Xem bảng nhỏ ở góc phải dưới.\n\nXong thì đóng cửa sổ lớn.", "ClipCascade - xem thử", 0x41)
    if answer != 1:
        return
    sys.argv[1:] = ["--tray", "acrylic", "--both", *(["--dark"] if setting(look, "AppsUseLightTheme") == 0 else [])]
    import web_glass
    web_glass.STARTED = time.time()
    used = {}

    def weigh():
        from measure import memory
        used.update(memory(os.getpid()))
        used.pop("network")  # Holds addresses of this machine.
        used["processes"] = [name for name in used["processes"] if not name.startswith("powershell")]  # Only asked the question.
    threading.Timer(12, weigh).start()

    def report():
        screen = win.user32.GetDC(None)
        rate, dots = (win.ctypes.windll.gdi32.GetDeviceCaps(win.wintypes.HDC(screen), number) for number in (116, 88))
        version = sys.getwindowsversion()
        text = "\n".join((
            f"Windows {version.major}.{version.minor}.{version.build}", f"Screen {rate} Hz, {dots} dpi",
            f"Transparency {setting(look, 'EnableTransparency')}, text size {setting('Software\\Microsoft\\Accessibility', 'TextScaleFactor')}",
            f"Memory in MB, with about 40 of the question itself: {used}", notes.lines))
        place = pathlib.Path(sys.executable).with_name("ClipCascade-ket-qua.txt")
        try:
            place.write_text(text, encoding="utf-8")
            words = f"Cảm ơn bạn. Hãy gửi cho Claude tệp này:\n{place}"
        except OSError:
            words = text
        win.user32.MessageBoxW(None, words, "ClipCascade - xem thử", 0x40)
        os._exit(0)

    def closed():
        try:
            report()
        except Exception:
            win.user32.MessageBoxW(None, traceback.format_exc()[-900:] + notes.lines, "ClipCascade - xem thử", 0x30)
            os._exit(1)
    web_glass.main(closed)


if __name__ == "__main__":
    main()
