# GATE 1 — MANUAL DEVICE VERIFICATION CHECKLIST (WINDOWS & ANDROID 12+)

> **Branch:** `feat/gate1-remediation`  
> **Gate 1 Status:** **`CONDITIONAL PASS`** (CI run `51713758350` PASS 4/4 jobs; Claude re-review `637dbfc` xác nhận đạt toàn bộ yêu cầu code Gate 1).  
> **Mục đích:** Ghi nhận bằng chứng kiểm thử tay trên thiết bị thật để đóng các mục `FIXED_BUT_NOT_FULLY_VERIFIED` (`G1-03`, `G1-04`, `P-1`) và xác nhận vận hành thực tế của `G1-02` trên Android.  
> **Hướng dẫn:** Người kiểm thử để trống cho tới khi thực thi trực tiếp trên thiết bị thật; điền `PASS` / `FAIL` và bằng chứng cụ thể vào các cột bên dưới.

---

## 1. Thông tin Môi trường Kiểm thử

| Thông tin | Windows Desktop | Android 12+ Device |
|---|---|---|
| **Thiết bị / Model** | | |
| **Phiên bản OS / API Level** | | |
| **Commit SHA đang chạy** | | |
| **Chế độ kết nối (P2S / P2P)** | | |
| **E2EE (`cipher_enabled`)** | | |
| **Người kiểm thử** | | |
| **Ngày kiểm thử** | | |

---

## 2. Checklist Windows Desktop — Clipboard Thật (`G1-03`, `G1-04`)

| ID | Hạng mục | Các bước thực hiện | Kết quả mong đợi | Kết quả (`PASS`/`FAIL`) | Bằng chứng / Ghi chú |
|---|---|---|---|---|---|
| **WIN-01** | `ExcludeClipboardContentFromMonitorProcessing` (`G1-03`) | **Đối chứng trước:** copy text thường và xác nhận đồng bộ thành công. Sau đó copy mật khẩu từ KeePass / Bitwarden / 1Password (hoặc chạy `win_set_sensitive_clipboard.py --marker exclude`). **Đối chứng sau:** copy một text thường khác. | Text thường trước và sau đều đồng bộ thành công; nội dung nhạy cảm ở giữa bị ClipCascade Desktop bỏ qua, **không** đồng bộ sang thiết bị khác và **không** ghi vào log. | | |
| **WIN-02** | `CanIncludeInClipboardHistory == 0` (`G1-03`) | **Đối chứng trước:** copy text thường và xác nhận đồng bộ thành công. Sau đó chạy [`scripts/gate1_manual/win_set_sensitive_clipboard.py`](../../scripts/gate1_manual/win_set_sensitive_clipboard.py) với `--marker history` (`CanIncludeInClipboardHistory = 0`). **Đối chứng sau:** copy một text thường khác. | Text thường trước và sau đều đồng bộ thành công; text giả có `CanIncludeInClipboardHistory = 0` bị bỏ qua, **không** gửi lên server / peer. | | |
| **WIN-03** | `CanUploadToCloudClipboard == 0` (`G1-03`) | **Đối chứng trước:** copy text thường và xác nhận đồng bộ thành công. Sau đó chạy [`scripts/gate1_manual/win_set_sensitive_clipboard.py`](../../scripts/gate1_manual/win_set_sensitive_clipboard.py) với `--marker cloud` (`CanUploadToCloudClipboard = 0`). **Đối chứng sau:** copy một text thường khác. | Text thường trước và sau đều đồng bộ thành công; text giả có `CanUploadToCloudClipboard = 0` bị bỏ qua, **không** gửi lên server / peer. | | |
| **WIN-04** | Copy text & ảnh bình thường (`G1-04`) | Copy text tiếng Việt và chụp ảnh màn hình bằng Snipping Tool (`Win+Shift+S`). | Text và ảnh đồng bộ thành công sang thiết bị nhận, không bị rớt khi clipboard vừa mở. | | |
| **WIN-05** | Clipboard tạm bận (`G1-04`) | Copy nhiều lần liên tiếp trong Excel / Paint / Snipping Tool khi ứng dụng giữ clipboard ngắn hạn. | Bounded retry (5×20ms) đọc thành công ảnh/text khi clipboard nhả ra; không treo ứng dụng hoặc rò rỉ handle clipboard. | | |
| **WIN-06** | Lô đa tệp có tên xung đột OS / tệp nguy hiểm (`G1-02`, `G1-04`) | Gửi/nhận lô gồm tệp hợp lệ + tên chứa `:` (từ Linux/macOS) hoặc tên `CON.txt` / `bad<name>.txt`. | Khi gửi: `:` đổi thành `_`. Khi nhận: tệp hợp lệ vẫn lưu đủ, tên khó tính được đổi tên an toàn (`_CON.txt`), tệp nguy hiểm (`../`, `:`) bị bỏ kèm thông báo hệ thống đúng 1 lần hiển thị số tệp bị bỏ và không treo vòng lặp P2P. | | |
| **WIN-07** | Copy ảnh/biểu đồ lặp từ Excel và Word (`G1-04`) | Copy ảnh/biểu đồ từ **Microsoft Excel** 5 lần và copy ảnh từ **Microsoft Word** 5 lần liên tiếp (ghi nhận số lần thành công cho từng ứng dụng). | Ảnh/biểu đồ phải được đồng bộ thành công cả **5/5 lần** ở Excel và cả **5/5 lần** ở Word. | | |

---

## 3. Checklist Android 12+ Vật lý (`P-1`, `G1-02`, `G1-04`)

| ID | Hạng mục | Các bước thực hiện | Kết quả mong đợi | Kết quả P2S (`PASS`/`FAIL`) | Kết quả P2P (`PASS`/`FAIL`) | Bằng chứng / Ghi chú |
|---|---|---|---|---|---|---|
| **AND-01** | Desktop → Android 12+ E2EE Text (`P-1`) | Bật E2EE trên cả hai máy. Copy text tiếng Việt trên Windows Desktop, nhận trên Android 12+ (Conscrypt). | Android giải mã thành công (nonce 12-byte), không báo lỗi `InvalidAlgorithmParameterException` / `AEADBadTagException`. | | | |
| **AND-02** | Desktop → Android 12+ E2EE Image (`P-1`) | Bật E2EE. Copy ảnh trên Windows Desktop, nhận trên Android 12+. | Android giải mã và hiển thị/lưu ảnh chính xác. | | | |
| **AND-03** | Desktop → Android 12+ E2EE Multi-file (`P-1`, `G1-04`) | Bật E2EE. Gửi lô nhiều tệp (kể cả tệp tên tiếng Việt) từ Desktop sang Android 12+. | Android giải mã, hiển thị thông báo tải đủ số tệp và lưu được vào thư mục tải xuống. | | | |
| **AND-04** | Android 12+ → Desktop E2EE Roundtrip (`P-1`) | Bật E2EE. Gửi text, ảnh và tệp từ Android 12+ sang Windows Desktop. | Windows Desktop giải mã thành công cả 3 loại nội dung. | | | |
| **AND-05** | Android nhận legacy JSON `files` có tên nguy hiểm (`G1-02`, `G1-04`) | **Tắt E2EE trên Android trước khi thử.** Chạy [`scripts/gate1_manual/and05_send_legacy_bad_files.py`](../../scripts/gate1_manual/and05_send_legacy_bad_files.py) tới server thử của chính mình (gửi `ok.txt`, `file.txt:ads`, `../x` qua P2S STOMP). **Bật lại E2EE trên Android ngay sau khi thử xong.** | Chỉ `ok.txt` được lưu/cho phép tải; xuất hiện thông báo `ClipCascade: Files skipped` báo 2 tệp bị bỏ; không ghi tệp nào ra ngoài thư mục tải xuống. | | `N/A` *(script chỉ hỗ trợ P2S)* | |
| **AND-06** | Android gửi tệp có dấu `:` (`G1-04`) | Chia sẻ tệp có tên chứa `:` từ Android sang Windows Desktop (cả binary và legacy). | Tên tệp được đổi `:` → `_` trước khi gửi và Windows Desktop lưu thành công. | | | |

---

## 4. Kết luận Sau Kiểm thử Thiết bị Thật

- **Kết luận tổng thể (`PASS` / `FAIL`):** 
- **Các mục còn mở ngoài phạm vi Gate 1 (giữ nguyên `OPEN`):** `PRE-01` → `PRE-13`, `BLK-01` (`GPL-3.0`).
- **Chữ ký / Xác nhận người kiểm thử:** 
