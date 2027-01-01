# Nhóm 5: phần còn thiếu so với đặc tả V3.0

Ngày chốt: 01/01/2027. Claude đối chiếu đặc tả V3.0 với mã của nhánh feat/links-last, chọn những phần hợp với hướng bạn đã chốt ngày 30/12 và không cần bạn quyết định, không cần thư viện hay quyền mới. Phần dưới viết bằng tiếng Anh vì dành cho người viết mã.

## Người dùng nhận được gì

- **Nhận ra nội dung nhạy cảm**: mã OTP, số thẻ, khóa API. App che nội dung trong lịch sử và tự xóa sau 10 phút. Vẫn gửi sang máy khác như cũ, trừ khi bạn chọn không gửi.
- **Lọc lịch sử** theo chữ, link, ảnh, mục ghim. **Hoàn tác** khi lỡ xóa.
- **Dán ngay** từ lịch sử trên Windows, và **đổi được phím tắt**.
- **Tệp báo lỗi**: một tệp không có nội dung bạn chép, để gửi khi app có lỗi.

## Không làm, và vì sao

| Đặc tả | Vì sao để lại |
|---|---|
| 5: ghép máy trong LAN không cần máy chủ | Bạn đã chốt chỉ tự tìm máy chủ trong nhà |
| 7: SQLCipher, 20.000 mục | Lịch sử đã mã hóa từng mục. 1.000 và 500 mục đủ dùng, mở nhanh |
| 8.2: nhãn loại trừ với ô Excel | Làm lại lỗi bạn đã báo (D30) |
| 8.3: mặc định không gửi nội dung nhạy cảm | Chép mã OTP từ điện thoại sang máy tính là việc nhiều người cần. Có tùy chọn để tắt |
| 9.2: bảng ghim chia nhóm | Ghim đồng bộ và mẫu câu đã lo phần lớn. Làm khi có người cần |
| 7.1: giữ định dạng chữ | Đổi gói tin ở mọi máy, và phải lọc HTML. Để sau |
| 13.4: bỏ đọc log, Shizuku, cửa sổ nổi | Chờ bạn quyết định |
| 13.4: quyền mạng của Android 16 và 17 | Chỉ bắt buộc khi app nhắm tới Android 17. App đang nhắm Android 15 |
| 13.5: iPhone | Chờ bạn và luật sư |

## 1. Sensitive candidates (both apps)

One rule file, `docs/v1/sensitive_rules.json`, and one set of examples, `docs/v1/sensitive_vectors.json`, used by the tests of both apps. Rules are pure functions without network. They look at a text of at most 4,000 characters; a longer one is not looked at.

Kinds, each only when the evidence is strong:
- `otp`: a stand-alone group of 4 to 8 digits (also `123 456`, `123-456`, `G-123456`) AND a word near it that says so (`OTP`, `mã xác nhận`, `mã xác thực`, `verification code`, `one-time`, `passcode`, `security code` … Vietnamese with and without diacritics). A text that is only digits is never an OTP. Prices, dates, phone numbers, order numbers stay untouched.
- `card`: 13 to 19 digits with spaces or hyphens as people write them, a known first digit range and a right Luhn sum, and the number is at least half of the characters of its line or stands beside a word for a card. IMEI and order numbers that pass Luhn by chance: list examples and decide on the side of not marking.
- `key`: known shapes only: private key blocks, `AKIA…`, `ghp_…`/`github_pat_…`, `sk-…` long, `xox[bp]-…`, `AIza…`, JSON web tokens. Nothing by entropy.

What happens:
- History: the row shows a name for the kind and dots, never the content (list, search results, tooltips, accessibility names, notifications, thumbnails of nothing). **Hiện** in the row's menu (phone: a button) shows it until the window closes. Copying it works as always. Search does not find it by its content.
- It leaves the history 10 minutes after it was last used, also when the app was closed meanwhile (at the next start), unless it is pinned. Pinning it is a deliberate act and asks nothing. A pinned one stays hidden. An automatic pin sync follows the pin rules as they are.
- Setting **Nội dung có thể nhạy cảm**: `Gửi, và xóa khỏi lịch sử sau 10 phút` (default) · `Không gửi, không lưu` · `Như nội dung khác`. With "do not send": a copy that is not sent is said once, quietly, with the way to send it all the same (desktop: tray entry like the one for "only on this device"; phone: the same question the app asks now for content that is marked as sensitive). Applies from the next copy on. Choosing "like other content" shows what is hidden now.
- What arrives from another device is judged by the same rules for the history; it always reaches the clipboard.
- **Không phải nội dung nhạy cảm** in the menu: this item is then like any other, and stays so when copied again.
- The words say "có thể là" / "may be". The screen does not promise to find everything, and says what it cannot do: remove what was pasted elsewhere or already arrived on another device.
- Not run: text from pictures on its own, and nothing of it goes to a log beyond the kind.
- Text read from a picture is shown to who asked and not kept when it may be sensitive (D266). On the phone this holds for a text of more than 4,000 characters too, which is looked at in parts, because nothing is hidden or deleted for it; and a text kept under **Như nội dung khác** is forgotten there when it is read again under another choice. While such a text is on the screen, Android keeps no picture of it for the recent apps (D275).
- On Android, when our app writes such a text to the clipboard it sets the system's own "sensitive" hint.
- The marks that exist (Windows markers, D30, Android's hint, "only on this device", programs that are not synced, pause) come first and stay as they are.

## 2. History: filter and undo (both apps)

- Filter above the list: Tất cả · Chữ · Link · Ảnh · Đã ghim. One at a time, kept until the window or the app closes, works together with the search, and an empty result says which filter is on and offers to take it off. A link is a text that is one web address by the rule the link cleaner has. Desktop also by keyboard.
- Delete one: gone from the list at once, a line **Đã xóa. Hoàn tác** for 8 seconds, and only then really deleted, also when the window or the app closes. Undo brings it back to its place with pin and marks. A deletion of a pinned item is told to other devices only when it is final. "Clear all" keeps its question and has no undo.
- Time limits of GROUP1 section 6 stay: measure.

Measured for the desktop with 1,000 items, from the key to the rows on the screen, in ms (Linux / Windows / macOS test machines): another filter 2 / 5 / 2, filter and search 64 / 66 / 59, search 62 / 84 / 71, delete 36 / 76 / 65, undo 51 / 111 / 70. Looking through the marks when the app starts takes 97 / 91 / 65, on a thread of its own. To judge one copy takes up to 5 ms, mostly well under 1 ms.

## 3. Hotkey and paste (desktop)

- Settings: the two hotkeys can be changed by pressing the keys in the field. When another program has it, or it cannot be used, the field says so at once and the old one stays. Applies without a restart. Saved as text as now. An empty field turns it off.
- Windows, history window opened by the hotkey: **Enter copies and pastes** into the window that was in front before, by bringing it back to the front and sending Ctrl+V; Ctrl+Enter only copies. A setting turns it off (then Enter copies, as now); default on for new and old installations, and the line at the bottom of the window says what Enter does. Only after a press of the person, only for the content that they chose (check that the clipboard holds it when the keys go), never when the window in front before is gone, is our own, or runs as administrator and refuses input: then it stays a copy and the window says "Đã chép. Bấm Ctrl+V để dán." Keys that are still held down (the hotkey's own) are let go first. Opened from the tray: Enter copies.
- The same for a snippet. Files, macOS and Linux: as now.

## 4. A file for reporting a fault (both apps, and the server guide)

- Settings: **Tạo tệp báo lỗi**. Shows what goes in before it is saved. Desktop: a `.txt` or `.zip` where the person chooses. Phone: saved or shared with the share sheet.
- Holds: version, system, language, the switches of the settings by name from an allow list, connection state and the last kinds of error with times, whether permissions are given, free room in steps, the log of the app passed through a filter.
- Never holds: clipboard content or names of files, snippets, account or device names, server address (only http/https, home network or not, port default or not), IP addresses, tokens, keys, paths with the user's name. Built from an allow list, and the log filter removes addresses, long hexadecimal and base64 runs, e-mail addresses, home paths. Test with planted secrets in every field: none may come out.
- Nothing is sent anywhere by the app.
- Phone: also from the sign-in screen, because somebody who cannot sign in needs it most. The last errors then say why signing in failed (`signIn.refused`, `code.expired`), and the server is described from what stands in the form.

## Everywhere

Vietnamese and English, light and dark, keyboard and screen reader. No new library or permission. Old settings and files keep working, and a history written by this version must not break the version before it more than it has to: say what happens when somebody goes back.
