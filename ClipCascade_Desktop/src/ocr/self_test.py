"""Check, inside a packaged build, that the text on an image can be read. Uses a picture drawn here.

Run with --self-test-reading REPORT, like the check in history/self_test.py.
"""
import io
import json
import time

from PIL import Image, ImageDraw, ImageFont

from ocr.service import DONE, PictureReader, is_available

LINES = ("Hóa đơn tiền điện tháng 12", "Người nhận: Nguyễn Thị Hồng Phượng", "Please pay before Friday")


def run_self_test(report_path):
    report = {"ok": False}
    try:
        report["available"] = is_available()
        image = Image.new("RGB", (460, 120), "white")
        font = ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf", 15)
        for row, line in enumerate(LINES):
            ImageDraw.Draw(image).text((20, 14 + 32 * row), line, font=font, fill=(30, 30, 30))
        with io.BytesIO() as output:
            image.save(output, format="PNG")
            started = time.monotonic()
            state, text = PictureReader().read(output.getvalue())
        report.update(state=state, text=text, seconds=round(time.monotonic() - started, 2))
        report["ok"] = report["available"] and state == DONE and text.splitlines() == list(LINES)
    except Exception as error:
        report["error"] = f"{type(error).__name__}: {error}"
    with open(report_path, "w", encoding="utf-8") as output:
        json.dump(report, output)
    return 0 if report["ok"] else 1
