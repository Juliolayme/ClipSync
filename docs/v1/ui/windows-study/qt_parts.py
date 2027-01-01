"""What PyInstaller packs for Qt Widgets although no window here uses it."""
import re

NOT_NEEDED = re.compile(
    r"PySide6[\\/](opengl32sw|Qt6(Quick|Qml|Pdf|VirtualKeyboard|OpenGL|Network|Svg)\w*\.dll|QtNetwork\.pyd|translations[\\/]"
    r"|plugins[\\/](platforminputcontexts|networkinformation|tls|generic|imageformats|iconengines)[\\/])", re.I)


def needed(entries):
    return [entry for entry in entries if not NOT_NEEDED.match(entry[0])]
