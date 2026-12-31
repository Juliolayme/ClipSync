# Nhóm 1: tạm dừng, chỉ giữ trên máy này, chữ thuần, làm sạch link, mẫu câu

Ngày chốt: 30/12/2026. Thứ tự do bạn chốt sau khi đối chiếu bản đặc tả V3.0 với mã. Chi tiết do Claude quyết, theo vai trò PM. Phần dưới viết bằng tiếng Anh vì dành cho người viết mã.

## Người dùng nhận được gì

- **Tạm dừng đồng bộ** 5, 15, 30 phút hoặc đến khi bật lại. Trong lúc đó app không tự đọc, không lưu và không gửi gì. Đồ từ máy khác tới được cất trong lịch sử, không tự thay nội dung bạn đang chép.
- **Chỉ giữ trên máy này** (máy tính): không gửi lần chép tới, hoặc chọn những chương trình mà nội dung chép từ đó không bao giờ gửi đi.
- **Bỏ định dạng**: giữ lại chữ, bỏ phông, màu và kiểu.
- **Làm sạch link**: bỏ phần theo dõi trong link, cho xem trước rồi bạn mới bấm dùng.
- **Mẫu câu**: lưu những đoạn hay dùng, tìm và chép nhanh, điền được ngày, giờ và chỗ trống.
- Lịch sử giữ được nhiều hơn: 1.000 mục trên máy tính, 500 trên điện thoại (trước đây 200).

## 1. Pause

- Desktop tray and history window; Android home screen, notification and quick settings are fine as they are (sending by a tap stays possible). Choices 5, 15, 30 minutes, until turned on. The state and the time left are always visible where sync is shown; one tap ends it. The tray icon looks different while paused.
- Kept over a restart of the app and of the device, as the moment it ends (wall clock) with the longest allowed length as a guard against a clock that was changed. Each device has its own.
- While paused: nothing is read by itself, so nothing goes to the history and nothing is sent. What somebody does by hand (Send, share menu, tile, sending files, Share, copying from the history) works as always.
- The connection stays. What arrives goes to the history with the mark "Nhận khi tạm dừng" and not to the clipboard; one line says how many came. With the history off, or for content it does not keep, only the number is shown. Never both lost and unsaid.
- When it ends: what is in the clipboard then counts as seen and is not sent.

## 2. Keep on this device only (desktop)

- Tray: **Không gửi lần chép tới**: applies to the next copy only, then turns itself off, and off after 5 minutes unused. The history marks it "Chỉ trên máy này". "Gửi đi" in its menu sends it later.
- Settings: **Chương trình không đồng bộ**: a list of program names (Windows: the process that owns the clipboard, asked in the moment of the change; X11 where it can be known; hidden elsewhere), picked from the running ones or typed. For each: do not send, or do not send and do not save. The text says that Windows cannot always tell.
- The check comes before history, preview and network. When the owner cannot be read, the copy is treated as usual and nothing pretends otherwise.
- The rule for Excel stays as it is (D30 and the later fix): cells are synced although Excel marks them.

## 3. Plain text

- Tray **Bỏ định dạng nội dung vừa chép** and a hotkey that is off by default: replaces the clipboard with its own text only. Every character stays, also line breaks, tabs, indentation, Vietnamese in both Unicode forms. An image or files: a sentence, and nothing changes. Our own write is not sent a second time.
- What the app syncs is plain text already; the page and Android need nothing.

## 4. Cleaning a link

- In the menu of a history item that is one web address (desktop and Android), and in the tray for what was just copied. Shows the old and the new address, and what goes; **Chép link sạch** copies the new one as a new item, the old one stays. Never by itself, never over the network.
- Rules in `docs/v1/link_cleaner.json`, the same file in both apps: names of parameters that are known to be only for tracking, for all sites, and some for single sites. Everything unknown stays, also when it looks odd. Order, encoding, fragment and case of the rest stay byte for byte. A link with a signature or token (`sig`, `signature`, `token`, `X-Amz-…`, `Expires`…) is left alone as a whole.
- Nothing to remove: it says so.

## 5. Snippets ("Mẫu câu")

- A title (optional, 80 characters) and a text (10,000 characters), at most 500, in an order of one's own. Encrypted with the same kind of key as the history, in a file of their own: turning the history off or clearing it leaves them alone. Where the system has no place for a key, the screen says that snippets cannot be saved here; they are never written readable.
- Desktop: a second tab in the history window (same hotkey; Tab key or Ctrl+2 changes over). Android: a second part of the history screen. Search without diacritics as in the history. Copy, edit, delete with a question, move up and down. "Lưu thành mẫu câu" in the menu of a text in the history.
- Placeholders `{ngày}` `{giờ}` `{date}` `{time}` and any other `{word}` is asked for; `{{` stays a brace. When there is one to fill in, a preview shows the finished text before it is copied. Values are not stored.
- Copying one is a normal copy: it is synced like any other. Snippets themselves stay on the device in this version, and the screen says so. Export and import as a file only if it is little work: otherwise leave it out and write it down.

## 6. A longer history

1,000 unpinned items on the desktop, 500 on Android, 30 days and the limits for images as before. The window opens within 300 ms and a search answers within 150 ms with full lists on the test machines; measure it and write the numbers down. When that needs another way of loading, do that rather than lower the number.

Measured for the desktop with 1,000 items on the test machines, from the click to the rows on the screen: Linux 170-190 ms before and 110 ms after, Windows 266-421 ms before and 171-187 ms after. "After" is with a process
that waits ready (about 18 MB) and the list opened while the window appears. From a letter to its result: 62-72 ms on Linux. The old way needed 120 ms of waiting plus 90-145 ms in the store there.

## Everywhere

Vietnamese and English, light and dark, keyboard and screen reader. No content in logs. Old settings and history files keep working. No new library, no new permission. READ_LOGS, Shizuku and the overlay on Android stay as they are: do not extend them.
