# PHẦN 1/5 (V2.1): PRODUCT REQUIREMENTS DOCUMENT (PRD), PLATFORM COMPATIBILITY, MVP USER STORIES & SPRINT BREAKDOWN

> **Phiên bản tài liệu:** `v2.1` (Hiệu chỉnh có mục tiêu từ `v2.0` theo Phase 2.2 Technical Corrections)  
> **Trạng thái:** Design-Only Specification (Chưa triển khai mã nguồn, chưa thực thi kiểm thử, chưa có MTP Gate nào đạt PASS)  
> **Tên sản phẩm:** Ký hiệu trung lập `[Product]` (chưa chốt thương hiệu).  
> **Ranh giới Clean-Room IP:** Đặc tả độc lập từ nguyên lý gốc. Các câu hỏi pháp lý (Clean-Room, giấy phép bên thứ ba, xuất khẩu mật mã, GDPR/PDPA) được gắn cờ **NEEDS LEGAL REVIEW**.

---

## DELIVERABLE 1: PRODUCT REQUIREMENTS DOCUMENT (PRD)

### 1.1 Tầm nhìn & Nguyên tắc cốt lõi
*(Giữ nguyên từ v2.0)*: Local-First & Offline-Resilient; Zero-Knowledge by Default; Platform-Policy Compliant; Strict Privacy Boundary (không tự gửi clipboard cá nhân sang Shared Workspace hay AI bên ngoài).

### 1.2 Yêu cầu chức năng (Functional Requirements — Đã cập nhật V2.1)

#### A. Universal Clipboard, Offline Outbox & Presence
- **FR-A1 (Desktop ↔ Desktop):** Đồng bộ tự động 2 chiều cho văn bản thuần (UTF-8) và hình ảnh (PNG/JPEG) giữa Windows và macOS.
- **FR-A2 (Desktop ↔ Android — Tuân thủ Android 10–16 / API 29–36):**
  - *Android → Desktop:* Gửi chủ động qua **Android Share Sheet**, **Quick Settings Tile**, hoặc nút **Send Clipboard** khi app đang foreground.
  - *Desktop → Android (Pending-Receive Flow):* (1) Server gửi tín hiệu đánh thức qua **High-Priority FCM** (tuyệt đối không chứa nội dung clipboard thuần), (2) Android hiển thị ngay **thông báo hiển thị cho người dùng (immediate user-visible notification)** để tránh bị hệ thống FCM hạ ưu tiên (deprioritization) và kích hoạt **Expedited `WorkManager`** tải `pending_envelopes`, (3) Giải mã cục bộ & lưu thành mục chờ (`is_pending = 1`) trong SQLCipher, (4) Người dùng chạm thông báo mở app và chủ động bấm **Copy** hoặc **Paste/View**.
- **FR-A3 (Chống trùng lặp & vòng lặp):** Phát hiện trùng bằng `BLAKE3` digest và chặn echo khi ghi clipboard từ xa.
- **FR-A4 (Điều khiển đồng bộ):** Pause/Resume và chế độ chiều (`BIDIRECTIONAL` | `SEND_ONLY` | `RECEIVE_ONLY`).
- **FR-A5 (Desktop Offline Outbox & Chính sách Xung đột — Cập nhật V2.1):**
  - Khi Desktop mất kết nối Relay, các bản tin clipboard mới được đưa vào **Offline Outbox cục bộ** (`offline_outbox` trong SQLCipher):
    - **Giới hạn hàng đợi (Queue Limits):** Tối đa **20 mục** hoặc tổng dung lượng **10 MiB** (xóa mục cũ nhất theo FIFO khi vượt giới hạn).
    - **Hạn sử dụng (Message TTL):** Mặc định **15 phút** (cấu hình được từ 1–60 phút); mọi mục quá hạn bị loại bỏ trước khi gửi khi có mạng lại.
    - **Thứ tự gửi (Ordering):** Gửi tuần tự FIFO theo đúng thứ tự `sender_seq` tăng dần.
    - **Chính sách Xung đột (Conflict Policy):** Với trạng thái clipboard hiện hành của OS áp dụng **Last-Write-Wins** theo `sent_at_ms` (phá vỡ hòa theo thứ tự từ điển của `message_id` UUIDv7); **đồng thời toàn bộ mục không trùng đều được giữ lại trong Local Clipboard History** để người dùng không bị mất dữ liệu khi 2 thiết bị copy cùng lúc.
- **FR-A6 (Trạng thái Hiện diện & Khả năng Tiếp cận — Cập nhật V2.1):**
  - Không dùng trạng thái nhị phân Online/Offline gây hiểu nhầm cho Android. Hệ thống phân biệt rõ **4 trạng thái**:
    1. `SOCKET_CONNECTED`: Thiết bị đang duy trì phiên WebSocket xác thực (Desktop đang chạy hoặc Android đang mở foreground).
    2. `PUSH_REACHABLE`: Không có WebSocket mở, nhưng có `push_token` (FCM/APNs) hợp lệ — trạng thái bình thường của Android khi chạy nền/nghỉ.
    3. `LAST_SEEN`: Không có WebSocket và không có push token hợp lệ (hoặc push báo lỗi) — chỉ hiển thị `last_active_at`.
    4. `UNKNOWN`: Thiết bị chưa từng kết nối hoặc trạng thái chưa xác minh.
- **FR-A7 (Hậu MVP):** Hybrid Direct LAN (mDNS + QUIC/TLS) với Internet Relay fallback.

#### B. Local-First Clipboard History
- **FR-B1..B4:** Lưu văn bản, ảnh và tham chiếu tệp vào SQLCipher; tìm kiếm toàn văn **FTS5** theo **nội dung văn bản**, **tên tệp**, và **thẻ (tags)** (kể cả sau khi đổi tên tag, xóa tag, xóa hàng loạt); Pin, Favorites, Categories, Tags, Auto-expire (không xóa mục Pin).

#### C. Encrypted Quick Share
- **FR-C1..C3:** Gửi đơn/đa tệp mã hóa streaming (per-file `FEK`, per-chunk `CEK_i`), tiến trình, retry chunk idempotent (từ chối `409 Conflict` nếu sai digest), hủy ngang có phân quyền nhất quán giữa REST & WebSocket, giới hạn dung lượng cấu hình (mặc định 50 MiB/phiên), tự xóa sau TTL. Trên Android 14–16 ưu tiên **User-Initiated Data Transfer Jobs (UIDT)** thay vì Foreground Service chạy dài.

#### D. Device Management, Secure Pairing & Revocation
- **FR-D1..D4:** Định danh `device_id` UUIDv7 + `(Ed25519, X25519)`; ghép đôi Authenticated X25519 3-DH + Transcript Binding + SAS; thu hồi thiết bị tách bạch 5 tầng + `ROTATION_PENDING` + **cập nhật nguyên tử `recovery_blob`** trong mỗi lần xoay khóa để Recovery Key luôn khôi phục đúng `SEK_e` mới nhất.

#### E. Security & Privacy Controls
- **FR-E1..E4:** E2EE bắt buộc; Ed25519 trên mọi envelope; SQLCipher với `PRAGMA foreign_keys = ON`; OS Secret Store bắt buộc; lọc cờ nhạy cảm OS + App Exclusion + Auto-clear + PIN/Biometric; cấm log dữ liệu nhạy cảm.

---

## DELIVERABLE 8: PLATFORM COMPATIBILITY MATRIX (V2.1 — CẬP NHẬT ANDROID 16 & IOS KEYCHAIN/SE)

| Khả năng | Windows (10/11 x64/ARM64) | macOS (13+ ARM64; Intel x86_64 xem ghi chú*) | Android (10–16 / API 29–36) | iOS (17+ — Hậu MVP) |
|---|---|---|---|---|
| **Giám sát Clipboard nền** | Win32 `AddClipboardFormatListener` (`WM_CLIPBOARDUPDATE`). | Polling `NSPasteboard.general.changeCount` (250–300ms). | **KHÔNG giám sát nền.** Chỉ gửi chủ động (Share Sheet / Quick Tile / Foreground). | **Bị OS cấm hoàn toàn ở nền.** Dùng Share Extension, App Intents, `UIPasteControl`. |
| **Nhận Clipboard từ xa** | Tự động ghi OS clipboard + lưu lịch sử. | Tự động ghi OS clipboard + lưu lịch sử. | **Pending-Receive Flow:** High-Priority FCM (chỉ wake, không plaintext) → Immediate User-Visible Notification → Expedited `WorkManager` tải `pending_envelopes` → SQLCipher (`is_pending=1`) → Người dùng mở app bấm Copy. | APNs + `NotificationServiceExtension` → Mở app / Widget / `UIPasteControl`. |
| **Thực thi nền & Truyền tệp** | Tiến trình nền + System Tray + Offline Outbox. | Menu Bar App (`LSUIElement=true`) + Offline Outbox. | **Tuân thủ Android 14/15/16 (API 34–36):** Không WS nền vĩnh viễn; không `dataSync` FGS từ `BOOT_COMPLETED`; dùng **User-Initiated Data Transfer Jobs (UIDT)** cho Quick Share chủ động (tránh giới hạn thời lượng 6h/24h của `dataSync` FGS); Expedited `WorkManager` cho kéo bản tin chờ. | Không WS nền. APNs + `BGAppRefreshTask` + `URLSession` background transfer. |
| **Trạng thái Presence** | `SOCKET_CONNECTED` / `LAST_SEEN` / `UNKNOWN`. | `SOCKET_CONNECTED` / `LAST_SEEN` / `UNKNOWN`. | `SOCKET_CONNECTED` (khi foreground) / `PUSH_REACHABLE` (trạng thái nền bình thường) / `LAST_SEEN` / `UNKNOWN`. | `PUSH_REACHABLE` / `SOCKET_CONNECTED` (foreground) / `LAST_SEEN`. |
| **Kho lưu bí mật** | Windows Credential Manager / DPAPI (`CURRENT_USER`). | macOS Keychain (`AfterFirstUnlockThisDeviceOnly`). | Android Keystore System (hardware-backed AES-256-GCM wrapping). | **Keychain Services** (`AfterFirstUnlockThisDeviceOnly`) cho khóa Curve25519; tùy chọn bọc bằng khóa **NIST P-256 trong Secure Enclave** *(xem Doc 3 Mục 4.5 — KHÔNG lưu trực tiếp Ed25519/X25519 trong Secure Enclave)*. |
| **Đóng gói & Ký số** | `.msi`/`.msix` + Azure Trusted Signing / EV Cert. | `.dmg` + Developer ID + Apple Notarization (*Universal hay ARM64-only cần chốt trước MTP Gate 3*). | `.aab` (R8/ProGuard) + Google Play App Signing. | `.ipa` + TestFlight / App Store. |

---

## DELIVERABLE 10 & 11: MVP USER STORIES & SPRINT BREAKDOWN (CẬP NHẬT V2.1)

*(Giữ nguyên danh sách US-01 → US-09 và Sprint 0 → Sprint 8 từ v2.0 với 4 bổ sung đồng bộ)*:
- **US-03 (Bổ sung V2.1):** Khi xoay khóa `key_epoch = e + 1`, hệ thống đồng thời cập nhật `recovery_blob` nguyên tử trong cùng transaction để Recovery Key luôn khôi phục được `SEK_{e+1}`.
- **US-04 (Bổ sung V2.1):** Khi Desktop mất mạng tạm thời, bản tin copy được đưa vào Offline Outbox (tối đa 20 mục / 10 MiB, TTL 15 phút) và tự gửi theo thứ tự FIFO khi kết nối lại.
- **US-05 (Bổ sung V2.1):** Kiểm thử xác minh trên **Android 14, 15 và 16 (API 34–36)** luồng High-Priority FCM luôn hiển thị thông báo người dùng ngay lập tức để tránh bị FCM hạ ưu tiên, và Quick Share dùng User-Initiated Data Transfer Jobs (UIDT).
- **US-07 (Bổ sung V2.1):** Tìm kiếm FTS5 cập nhật chính xác ngay sau thao tác **đổi tên tag**, **xóa tag** và **xóa hàng loạt (bulk delete)** với `PRAGMA foreign_keys = ON`.
