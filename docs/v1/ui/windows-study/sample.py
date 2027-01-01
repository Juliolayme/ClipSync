"""The same 500 rows for every prototype. Nothing here is real."""
import unicodedata

TEXTS = (
    "Số 12 ngõ 34 phố Đê La Thành, phường Ô Chợ Dừa, Hà Nội",
    "Cảm ơn bạn đã liên hệ. Mình sẽ trả lời trong hôm nay, chậm nhất là sáng mai.",
    "https://example.com/tin-tuc/gia-xang-hom-nay?utm_source=chia-se",
    "Mua sữa, trứng, bánh mì và một bó rau muống",
    "Họp lúc 9 giờ 30 sáng thứ Hai, phòng tầng 3. Nhớ mang bản in báo cáo tháng 12 và danh sách khách mời.",
    "Mã đơn hàng: DH-2027-0101",
    '<img src=x onerror="alert(1)"><b>Chữ này phải hiện nguyên văn</b>',
    "Ảnh 1920 × 1080",
    "https://example.com/ban-do/quan-com-tam",
    "Nguyễn Thị Hồng Nhung, 0912 345 678, hẹn thứ Sáu lúc 14:30 ở quầy lễ tân",
)
NOTES = ("Từ thiết bị khác · Vừa xong", "Từ máy này · 4 phút trước", "Từ máy này · 12 phút trước",
         "Từ thiết bị khác · 38 phút trước", "Từ thiết bị khác · Hôm qua")
RAIL = (("sync", "Đồng bộ"), ("history", "Lịch sử"), ("file", "Gửi tệp"), ("share", "Chia sẻ"), ("gear", "Cài đặt"))
ACTIONS = (("link", "Làm sạch link"), ("pin", "Ghim"), ("text", "Lưu thành mẫu câu"), ("trash", "Xóa"))


def plain(text):
    """Without marks, so that "hop" finds "Họp"."""
    marks = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in marks if not unicodedata.combining(c)).replace("đ", "d")


def rows(count=500):
    found = []
    for number in range(count):
        text = TEXTS[number % len(TEXTS)]
        kind = "link" if text.startswith("https:") else "image" if text.startswith("Ảnh") else "text"
        found.append({"id": number, "kind": kind, "text": text if number < 20 else f"{text} (số {number})",
                      "note": NOTES[number % len(NOTES)], "pinned": number < 2})
    return found


ROWS = rows()
_FOLDED = [plain(row["text"]) for row in ROWS]


def find(query):
    wanted = plain(query.strip())
    return [row for row, text in zip(ROWS, _FOLDED) if wanted in text]
