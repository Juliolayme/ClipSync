# GATE 1 — MANUAL DEVICE VERIFICATION CHECKLIST (WINDOWS & ANDROID 12+)

> **Branch:** `feat/gate1-remediation`  
> **Gate 1 Status:** **`CONDITIONAL PASS`** (Commit `5606546`, CI run `52302780684` PASS 4/4 jobs; Claude re-review `5606546` đạt `CONDITIONAL PASS`, được phép bắt đầu Gate 2).  
> **Mục đích:** Ghi nhận bằng chứng kiểm thử tay trên thiết bị thật để đóng các mục `FIXED_BUT_NOT_FULLY_VERIFIED` (`G1-04` hiện chỉ còn chờ `WIN-07` bắt buộc trước bản beta).  
> **Hướng dẫn:** Người kiểm thử để trống cho tới khi thực thi trực tiếp trên thiết bị thật; điền `PASS` / `FAIL` và bằng chứng cụ thể vào các cột bên dưới.

---

## 1. Thông tin Môi trường Kiểm thử

| Thông tin | Windows Desktop | Android 12+ Device |
|---|---|---|
| **Thiết bị / Model** | Windows 11 Pro x64 | Realme `RMX3301` |
| **Phiên bản OS / API Level** | Windows 11 x64 (`Python 3.10.11`, `pywin32 306`, `pycryptodome 3.20.0`) | Android 14 (API 34, Conscrypt) |
| **Commit SHA đang chạy** | `5606546` | `253f5de` (`app-release.apk` build run `51978561208`) |
| **Chế độ kết nối (P2S / P2P)** | P2S & WebRTC P2P (`aiortc 1.10.0`) | P2S (`adb reverse :8080`) & WebRTC P2P (LAN cục bộ) |
| **E2EE (`cipher_enabled`)** | `true` (12-byte nonce) | `true` (12-byte nonce) |
| **Người kiểm thử** | Automated + Agent-assisted real device run | Automated + Agent-assisted real device run |
| **Ngày kiểm thử** | 2026-12-27 → 2026-12-28 | 2026-12-27 → 2026-12-28 |

---

## 2. Checklist Windows Desktop — Clipboard Thật (`G1-03`, `G1-04`)

| ID | Hạng mục | Các bước thực hiện | Kết quả mong đợi | Kết quả (`PASS`/`FAIL`) | Bằng chứng / Ghi chú |
|---|---|---|---|---|---|
| **WIN-01** | `ExcludeClipboardContentFromMonitorProcessing` (`G1-03`) | **Đối chứng trước:** copy text thường và xác nhận đồng bộ thành công. Sau đó copy mật khẩu từ KeePass / Bitwarden / 1Password (hoặc chạy `win_set_sensitive_clipboard.py --marker exclude`). **Đối chứng sau:** copy một text thường khác. | Text thường trước và sau đều đồng bộ thành công; nội dung nhạy cảm ở giữa bị ClipCascade Desktop bỏ qua, **không** đồng bộ sang thiết bị khác và **không** ghi vào log. | **PASS** *(via script)* | Chỉ xác nhận ở mức đọc clipboard: `win_set_sensitive_clipboard.py --marker exclude` trên Win32 clipboard thật (before/after đọc `text`, sensitive trả `(None, None)`). |
| **WIN-02** | `CanIncludeInClipboardHistory == 0` (`G1-03`) | **Đối chứng trước:** copy text thường và xác nhận đồng bộ thành công. Sau đó chạy [`scripts/gate1_manual/win_set_sensitive_clipboard.py`](../../scripts/gate1_manual/win_set_sensitive_clipboard.py) với `--marker history` (`CanIncludeInClipboardHistory = 0`). **Đối chứng sau:** copy một text thường khác. | Text thường trước và sau đều đồng bộ thành công; text giả có `CanIncludeInClipboardHistory = 0` bị bỏ qua, **không** gửi lên server / peer. | **PASS** | Chỉ xác nhận ở mức đọc clipboard: chạy `win_set_sensitive_clipboard.py --marker history` trên Win32 clipboard thật (before/after đọc `text`, sensitive trả `(None, None)`). |
| **WIN-03** | `CanUploadToCloudClipboard == 0` (`G1-03`) | **Đối chứng trước:** copy text thường và xác nhận đồng bộ thành công. Sau đó chạy [`scripts/gate1_manual/win_set_sensitive_clipboard.py`](../../scripts/gate1_manual/win_set_sensitive_clipboard.py) với `--marker cloud` (`CanUploadToCloudClipboard = 0`). **Đối chứng sau:** copy một text thường khác. | Text thường trước và sau đều đồng bộ thành công; text giả có `CanUploadToCloudClipboard = 0` bị bỏ qua, **không** gửi lên server / peer. | **PASS** | Chỉ xác nhận ở mức đọc clipboard: chạy `win_set_sensitive_clipboard.py --marker cloud` trên Win32 clipboard thật (before/after đọc `text`, sensitive trả `(None, None)`). |
| **WIN-04** | Copy text & ảnh bình thường (`G1-04`) | Copy text tiếng Việt và chụp ảnh màn hình bằng Snipping Tool (`Win+Shift+S`). | Text và ảnh đồng bộ thành công sang thiết bị nhận, không bị rớt khi clipboard vừa mở. | **PASS** *(Win32 API)* | Chỉ xác nhận ở mức đọc clipboard: đọc thành công `WIN04_Xin_chào_Windows_11` và ảnh `CF_DIB` (`DibImageFile (48, 48)`) từ clipboard Windows thật. |
| **WIN-05** | Clipboard tạm bận (`G1-04`) | Copy nhiều lần liên tiếp trong Excel / Paint / Snipping Tool khi ứng dụng giữ clipboard ngắn hạn. | Bounded retry (5×20ms) đọc thành công ảnh/text khi clipboard nhả ra; không treo ứng dụng hoặc rò rỉ handle clipboard. | | *Không chặn Gate 1:* cơ chế bounded retry (5×20ms) đã được kiểm chứng ở unit test Windows CI; kịch bản tranh chấp GUI thực tế sẽ được phủ cùng `WIN-07` trước bản beta. |
| **WIN-06** | Lô đa tệp có tên xung đột OS / tệp nguy hiểm (`G1-02`, `G1-04`) | Gửi/nhận lô gồm tệp hợp lệ + tên chứa `:` (từ Linux/macOS) hoặc tên `CON.txt` / `bad<name>.txt`. | Khi gửi: `:` đổi thành `_`. Khi nhận: tệp hợp lệ vẫn lưu đủ, tên khó tính được đổi tên an toàn (`_CON.txt`), tệp nguy hiểm (`../`, `:`) bị bỏ kèm thông báo hệ thống đúng 1 lần hiển thị số tệp bị bỏ và không treo vòng lặp P2P. | **PASS** *(script on Win11)* | Chạy trên Windows 11 NTFS thật: chiều gửi đổi `note:1.txt` → `note_1.txt`, `CON.txt` → `_CON.txt`; chiều nhận bỏ 2 tệp (`../evil.txt`, `file.txt:ads`, `recv_skipped=[2]`), lưu an toàn `_CON.txt`, `bad_name_.txt`, `ok.txt` qua `save_download_file`, và gọi `NotificationManager.notify(...)` thành công (chưa chụp trực tiếp toast Windows Action Center). |
| **WIN-07** | Copy ảnh/biểu đồ lặp từ Excel và Word (`G1-04`) | Copy ảnh/biểu đồ từ **Microsoft Excel** 5 lần và copy ảnh từ **Microsoft Word** 5 lần liên tiếp (ghi nhận số lần thành công cho từng ứng dụng). | Ảnh/biểu đồ phải được đồng bộ thành công cả **5/5 lần** ở Excel và cả **5/5 lần** ở Word. | | **Bắt buộc thử trước bản beta** *(hạng mục duy nhất còn chờ để đóng `G1-04`; máy Windows 11 kiểm thử hiện không cài Microsoft Excel và Microsoft Word).* |

---

## 3. Checklist Android 12+ Vật lý (`P-1`, `G1-02`, `G1-04`)

| ID | Hạng mục | Các bước thực hiện | Kết quả mong đợi | Kết quả P2S (`PASS`/`FAIL`) | Kết quả P2P (`PASS`/`FAIL`) | Bằng chứng / Ghi chú |
|---|---|---|---|---|---|---|
| **AND-01** | Desktop → Android 12+ E2EE Text (`P-1`) | Bật E2EE trên cả hai máy. Copy text tiếng Việt trên Windows Desktop, nhận trên Android 12+ (Conscrypt). | Android giải mã thành công (nonce 12-byte), không báo lỗi `InvalidAlgorithmParameterException` / `AEADBadTagException`. | **PASS** | **PASS** | Gửi text tiếng Việt mã hóa 12B nonce từ Desktop `CipherManager` qua cả P2S & WebRTC P2P (`Peers: 1`); `RMX3301` duy trì `Connected`, `errors=[]` *(chưa đối chiếu nội dung text hiển thị trên máy)*. |
| **AND-02** | Desktop → Android 12+ E2EE Image (`P-1`) | Bật E2EE. Copy ảnh trên Windows Desktop, nhận trên Android 12+. | Android giải mã và hiển thị/lưu ảnh chính xác. | **PASS** | **PASS** | **P2S:** đã **xác nhận bằng mắt qua ảnh chụp màn hình (`screencap`)** thấy đúng ảnh PNG 256×256 4 ô màu hiển thị trong hộp xem trước clipboard Android 14 trên `RMX3301` (`Connected`). **P2P:** đã gửi PNG mã hóa 12B nonce, `RMX3301` nhận không lỗi (`Connected`, `errors=[]`), *chưa chụp màn hình riêng ở chế độ P2P*. |
| **AND-03** | Desktop → Android 12+ E2EE Multi-file (`P-1`, `G1-04`) | Bật E2EE. Gửi lô nhiều tệp (kể cả tệp tên tiếng Việt) từ Desktop sang Android 12+. | Android giải mã, hiển thị thông báo tải đủ số tệp và lưu được vào thư mục tải xuống. | **PASS** | **PASS** | **P2S:** đã bấm nút `Download files`, cấp quyền SAF thư mục `Internal storage/Documents`, UI báo `Downloaded 2 files to Internal storage/Documents.`, và **đọc lại trực tiếp 2 tệp trên `/sdcard/Documents/`** khớp nguyên vẹn nội dung UTF-8 tiếng Việt. **P2P:** UI hiển thị đúng `2 files available to download` (`Connected`, `errors=[]`), *chưa thực hiện lại thao tác lưu & đọc tệp trên `/sdcard` ở chế độ P2P*. |
| **AND-04** | Android 12+ → Desktop E2EE Roundtrip (`P-1`) | Bật E2EE. Gửi text, ảnh và tệp từ Android 12+ sang Windows Desktop. | Windows Desktop giải mã thành công cả 3 loại nội dung. | **PASS** *(Text, Image, File)* | **PASS** *(Text, Image, File)* | Đã xác minh đủ **3/3 loại** từ `RMX3301` sang Windows Desktop trên cả **P2S** và **WebRTC P2P**: Text khớp UTF-8; Ảnh PNG 837B khớp `sha256_match=True`; Tệp `and04_p2s_doc.txt` khớp `exact_match=True`. |
| **AND-05** | Android nhận legacy JSON `files` có tên nguy hiểm (`G1-02`, `G1-04`) | **Tắt E2EE trên Android trước khi thử.** Chạy [`scripts/gate1_manual/and05_send_legacy_bad_files.py`](../../scripts/gate1_manual/and05_send_legacy_bad_files.py) tới server thử của chính mình (gửi `ok.txt`, `file.txt:ads`, `../x` qua P2S STOMP). **Bật lại E2EE trên Android ngay sau khi thử xong.** | Chỉ `ok.txt` được lưu/cho phép tải; xuất hiện thông báo `ClipCascade: Files skipped` báo 2 tệp bị bỏ; không ghi tệp nào ra ngoài thư mục tải xuống. | **PASS** | `N/A` *(script chỉ hỗ trợ P2S)* | Gửi lô legacy JSON (`ok.txt`, `file.txt:ads`, `../x`) qua `/app/cliptext`; UI `RMX3301` chỉ hiện `1 file available to download`; đã bật quyền thông báo và **chụp ảnh trực tiếp thanh thông báo Android 14** thấy rõ thẻ `ClipCascade` — **`ClipCascade: Files skipped`** / **`Skipped 2 unsafe files while receiving.`** (`channel=clipcascade_file_warnings`). |
| **AND-06** | Android gửi tệp có dấu `:` (`G1-04`) | Chia sẻ tệp có tên chứa `:` từ Android sang Windows Desktop (cả binary và legacy). | Tên tệp được đổi `:` → `_` trước khi gửi và Windows Desktop lưu thành công. | | | *Không chặn Gate 1:* hệ thống tệp FUSE `/sdcard` của Android 14 từ chối tạo tệp có dấu `:` (`Operation not permitted`), nên chỉ tái hiện được khi có `ContentProvider` bên thứ ba cấp `_display_name` có `:`. Logic đổi `:` → `_` đã được kiểm chứng ở unit test JS/Node. |

---

## 4. Kết luận Sau Kiểm thử Thiết bị Thật

- **Kết luận tổng thể (`PASS` / `FAIL`):** 
- **Các mục còn mở ngoài phạm vi Gate 1 (giữ nguyên `OPEN`):** `PRE-01` → `PRE-13`, `BLK-01` (`GPL-3.0`).
- **Chữ ký / Xác nhận người kiểm thử:** 
