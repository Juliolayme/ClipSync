# PHẦN 1/6 (V2.2 — STANDALONE): PRODUCT REQUIREMENTS DOCUMENT (PRD), PLATFORM COMPATIBILITY, MVP USER STORIES & SPRINT BREAKDOWN

> **Phiên bản tài liệu:** `v2.2` (Bản hợp nhất hoàn chỉnh, độc lập — Standalone Engineering Handoff Package)  
> **Trạng thái:** Design-Only Specification — Chưa triển khai mã nguồn, chưa thực thi kiểm thử, chưa có MTP Gate nào đạt `PASS`.  
> **Tên sản phẩm:** Chưa chốt thương hiệu — sử dụng ký hiệu trung lập `[Product]` xuyên suốt bộ tài liệu.  
> **Ranh giới Sở hữu trí tuệ (Clean-Room IP Boundary):** Toàn bộ bộ tài liệu `v2.2` được biên soạn từ nguyên lý gốc dựa trên yêu cầu sản phẩm độc lập và tài liệu chính thức công khai của các hệ điều hành. Không sao chép, dịch hay kế thừa mã nguồn từ bất kỳ dự án GPL nào.
>
> > [!IMPORTANT]
> > **Các hạng mục BẮT BUỘC cần tư vấn pháp lý chuyên nghiệp (`NEEDS LEGAL REVIEW` — Tài liệu này không phải tư vấn pháp lý):**
> > 1. **Quy trình Clean-Room:** Xác nhận quy trình tách biệt nhân sự/tài liệu để đảm bảo mã nguồn thương mại mới không vướng rủi ro tác phẩm phái sinh.
> > 2. **Giấy phép thư viện bên thứ ba & Phân phối Store:** Rà soát giấy phép toàn bộ thư viện Rust, Go, npm, Kotlin, Swift và điều khoản Google Play / Apple App Store.
> > 3. **Tuân thủ xuất khẩu mật mã (Encryption Export Compliance):** Đánh giá nghĩa vụ khai báo E2EE theo quy định từng thị trường và cửa hàng ứng dụng.
> > 4. **Quyền riêng tư dữ liệu (GDPR/CCPA/PDPA):** Chính sách lưu trữ/xóa metadata tài khoản, `device_id`, `push_token`, IP phiên và bản ghi kiểm toán.

---

## 1. PRODUCT REQUIREMENTS DOCUMENT (PRD)

### 1.1 Tầm nhìn & Nguyên tắc cốt lõi (Architecture & Product Freeze)
`[Product]` là ứng dụng thương mại đa nền tảng cho phép đồng bộ clipboard mã hóa đầu cuối (E2EE), quản lý lịch sử clipboard cục bộ (local-first) và chia sẻ nhanh tệp/ảnh mã hóa dạng streaming (Quick Share) giữa các thiết bị cá nhân của người dùng (Windows, macOS, Android ở MVP; định hướng iOS ở giai đoạn sau).

**7 Nguyên tắc bất biến:**
1. **Local-First & Offline-Resilient:** Lịch sử clipboard và thao tác cục bộ hoạt động tức thì khi không có Internet; Desktop duy trì hàng đợi Offline Outbox bền vững.
2. **Zero-Knowledge by Default:** Mọi nội dung clipboard và tệp truyền qua Relay Server đều được mã hóa đầu cuối; server không lưu clipboard thuần và không nắm giữ khóa giải mã.
3. **End-to-End Encryption Mandatory:** E2EE luôn bật bắt buộc, không cung cấp tùy chọn tắt mã hóa khi đồng bộ qua Relay.
4. **Platform-Policy Compliance:** Tuân thủ tuyệt đối chính sách của Microsoft, Apple và Google; cấm tuyệt đối các kỹ thuật lách quyền nền trên Android (`READ_LOGS`, Shizuku, ADB, overlay ẩn) và iOS.
5. **Strict Privacy Boundary:** Dữ liệu clipboard cá nhân mặc định luôn riêng tư; không bao giờ tự động gửi tới Shared Workspace hoặc dịch vụ AI bên ngoài nếu không có thao tác kích hoạt tường minh từ người dùng.
6. **Honest Presence & Delivery Semantics:** Không cam kết sai sự thật về đồng bộ tức thì 100% hay hiển thị Android như đang online liên tục khi Android không duy trì WebSocket nền.
7. **Relay-First MVP, Hybrid-Ready:** MVP sử dụng kiến trúc Relay-first ổn định; tầng vận chuyển được trừu tượng hóa để mở rộng sang Direct LAN (mDNS + QUIC/TLS) ở giai đoạn hậu MVP.

### 1.2 Yêu cầu chức năng chi tiết (Functional Requirements)

#### A. Universal Clipboard, Offline Outbox & Presence
- **FR-A1 (Desktop ↔ Desktop):** Đồng bộ tự động 2 chiều cho văn bản thuần (UTF-8) và hình ảnh (PNG/JPEG) giữa Windows và macOS qua WebSocket TLS 1.3.
- **FR-A2 (Desktop ↔ Android — Tuân thủ Android 10–16 / API 29–36, Giải quyết GAP 01):**
  - *Android → Desktop:* Gửi chủ động qua **Android Share Sheet** (`ACTION_SEND`, `ACTION_SEND_MULTIPLE`, `PROCESS_TEXT`), **Quick Settings Tile** hoặc nút **Send Clipboard** khi app đang foreground.
  - *Desktop → Android (Pending-Receive Flow & Fallback khi tắt quyền Thông báo):*
    - **Android 13+ (`POST_NOTIFICATIONS`):** Yêu cầu quyền thông báo tại lần sử dụng đầu tiên kèm giải thích rõ lợi ích (nhận thông báo khi có nội dung từ máy tính).
    - **Khi đã cấp quyền (`notification_permission_state == GRANTED`):** Server gửi **High-Priority FCM** (tuyệt đối **không** chứa clipboard plaintext, chỉ chứa `event_type="PENDING_SYNC"` và `pending_count`). `FirebaseMessagingService.onMessageReceived()` **lập tức** hiển thị thông báo cho người dùng (*"Có mục clipboard mã hóa mới từ [Tên thiết bị] — chạm để mở & sao chép"*) mà không chờ gọi mạng chặn (tránh bị FCM hạ ưu tiên sau cửa sổ 7 ngày), đồng thời lập lịch **Expedited `WorkManager`** (`OutOfQuotaPolicy.RUN_AS_NON_EXPEDITED_WORK_REQUEST`) tải `pending_envelopes`, giải mã và lưu thành mục chờ (`is_pending = 1`) trong SQLCipher.
    - **Khi từ chối quyền hoặc tắt trong Android Settings (`DENIED` / `DISABLED_IN_SETTINGS`):** Ứng dụng cập nhật trạng thái quyền lên Server (`PATCH /api/v1/devices/{id}`). Server **KHÔNG** gửi High-Priority FCM (tránh bị FCM deprioritize toàn app), chỉ lưu giữ `pending_envelopes` mã hóa trong hạn mức quota (mặc định tối đa 50 mục / 20 MiB / TTL 24 giờ cho mục chờ). Ứng dụng hiển thị banner giải thích tính năng bị giảm (không có thông báo nền) và cung cấp nút **Sync Now / Pull Pending Inbox** tường minh khi người dùng mở app.
    - **Khi app ở Foreground / Background / Terminated hoặc FCM bị trễ/hạ ưu tiên:** Khi ở Foreground, Android mở WebSocket tạm thời để nhận trực tiếp vào Pending Inbox; khi Background/Terminated và FCM bị trễ hoặc mất, mọi mục chưa hết hạn vẫn nằm an toàn trong `pending_envelopes` để người dùng kéo thủ công khi mở app. Không lặp vô hạn việc bắn High-Priority FCM để cố vượt hạn chế OS.
- **FR-A3 (Chống trùng lặp & vòng lặp):** Phát hiện trùng bằng `BLAKE3` digest và chặn echo hai chiều khi ghi clipboard từ xa.
- **FR-A4 (Điều khiển đồng bộ):** Pause/Resume toàn cục và chọn chiều đồng bộ (`BIDIRECTIONAL` | `SEND_ONLY` | `RECEIVE_ONLY`) trên từng thiết bị.
- **FR-A5 (Desktop Offline Outbox, HLC Ordering & Oversized Items — Giải quyết GAP 05):**
  - Khi Desktop mất kết nối Relay, các bản tin clipboard hợp lệ được lưu bền vững vào bảng `offline_outbox` trong SQLCipher:
    - **Giới hạn hàng đợi:** Tối đa **20 mục** và tổng dung lượng **10 MiB**.
    - **Mục đơn lẻ quá cỡ (> 10 MiB):** **Không** đưa vào Offline Outbox và **không** đẩy xóa các mục đang chờ trong hàng đợi; lưu bình thường vào Local Clipboard History kèm cảnh báo UI gợi ý dùng Quick Share khi có mạng lại.
    - **Loại bỏ khi đầy (Eviction):** Khi đầy 20 mục hoặc tổng dung lượng vượt 10 MiB, xóa mục cũ nhất theo thứ tự **FIFO** (ghi nhận sự kiện loại bỏ để thông báo nhẹ trên UI nếu cần, nhưng vẫn giữ nguyên trong Local Clipboard History).
    - **Thứ tự & Chống lệch đồng hồ (Hybrid Logical Clock — HLC):** Mỗi bản tin gắn `hlc_physical_ms` (max của wall clock cục bộ và HLC đã thấy, không bao giờ lùi dù đồng hồ hệ thống bị chỉnh lùi), `hlc_logical_counter` (tăng khi cùng millisecond hoặc đồng hồ lùi), `sender_seq` đơn điệu và `message_id` (UUIDv7).
    - **Giải quyết xung đột (Conflict Resolution):** Với clipboard hiện hành của OS áp dụng **Last-Write-Wins xác định** theo bộ ba `(hlc_physical_ms, hlc_logical_counter, message_id_uuidv7)`. **Toàn bộ mục không trùng đều được giữ lại trong Local Clipboard History** nên không bao giờ mất dữ liệu.
    - **TTL & Khởi động lại ứng dụng:** TTL mặc định **15 phút** tính theo đồng hồ đơn điệu (`monotonic`) khi app chạy liên tục và đối chiếu với `ServerHello.server_time_ms` khi khởi động lại app (từ chối/cảnh báo nếu phát hiện lệch đồng hồ hệ thống > 5 phút). Khi reconnect, gửi lại **nguyên bản** `envelope_bytes` đã ký sẵn theo thứ tự FIFO; mục đã quá TTL bị xóa trước khi gửi.
- **FR-A6 (Mô hình Hiện diện Chính xác — Giải quyết GAP 06):**
  - Hệ thống phân biệt rạch ròi **4 trạng thái chính (`presence_state`)** kết hợp metadata kỹ thuật tách biệt:
    1. `SOCKET_CONNECTED`: Thiết bị đang duy trì WebSocket xác thực (Desktop đang chạy hoặc Android đang mở foreground).
    2. `PUSH_REGISTERED`: Không mở WebSocket, nhưng thiết bị có `push_token` ở trạng thái `REGISTERED` (trạng thái nghỉ chuẩn của Android/iOS). **Tuyệt đối không hiển thị thiết bị này là "Online" như thể có kết nối trực tiếp.**
    3. `LAST_SEEN`: Không có WebSocket và không có `push_token` hợp lệ (hoặc `push_token_status == INVALIDATED`) — chỉ hiển thị `last_active_at`.
    4. `UNKNOWN`: Thiết bị mới hoặc chưa từng xác nhận hoạt động.
  - Metadata bổ trợ (chỉ hiển thị cho chính chủ tài khoản trong Device Manager, không rò rỉ dữ liệu nhạy cảm): `push_token_status` (`NONE` | `REGISTERED` | `INVALIDATED`), `notification_permission_state` (`UNKNOWN` | `GRANTED` | `DENIED` | `DISABLED_IN_SETTINGS`), `last_push_confirmed_at`, `last_active_at`.

#### B. Local-First Clipboard History
- **FR-B1:** Tự động lưu văn bản, hình ảnh và tham chiếu tệp vào cơ sở dữ liệu cục bộ SQLCipher 4 (`PRAGMA foreign_keys = ON`).
- **FR-B2:** Tìm kiếm toàn văn FTS5 tức thì trên **nội dung văn bản**, **tên tệp (`file_names`)** và **thẻ (`tags_text`)**, tự động cập nhật đồng bộ qua trigger khi `INSERT`, `UPDATE`, `DELETE`, **đổi tên tag**, **xóa tag** và **xóa hàng loạt**.
- **FR-B3:** Pin, Favorites, Categories, Tags, gộp trùng lặp (cập nhật `last_used_at_ms`), xóa lẻ, xóa hàng loạt, và Auto-expiration (không xóa mục Pin).
- **FR-B4 (Hậu MVP):** Đồng bộ lịch sử tùy chọn (opt-in).

#### C. Encrypted Quick Share (Giải quyết GAP 02, GAP 03, GAP 04)
- **FR-C1:** Gửi đơn/đa tệp và ảnh mã hóa dạng streaming (per-file `FEK`, per-chunk `CEK_i`, chunk 1 MiB) tới một hoặc nhiều thiết bị đích `ACTIVE`.
- **FR-C2:** Máy trạng thái phiên truyền hoàn chỉnh, phân tách **Transfer Status** (`PENDING`, `UPLOADING`, `READY`, `DOWNLOADING`, `COMPLETED`, `COMPLETED_WITH_DECLINES`, `DECLINED`, `CANCELLED`, `EXPIRED`, `FAILED`), **Recipient Status** và **Storage Status** — **tuyệt đối không** dùng `CANCELLED` để biểu diễn phiên tải hoàn tất thành công.
- **FR-C3:** Retry chunk idempotent an toàn đồng thời (cùng digest → `200 OK`, khác digest → `409 Conflict`, server tự tính SHA-256 độc lập từ body); hủy ngang phân quyền nhất quán REST & WS; xác minh `file_sha256` toàn tệp; gắn cờ MotW/Quarantine trên Desktop.
- **FR-C4 (Tương thích Android 10–16):** Phân nhánh chính thức giữa `WorkManager` + short-lived Foreground Service (Android 10–13 / API 29–33) và **User-Initiated Data Transfer Jobs (`UIDT`)** trên Android 14–16 (API 34–36).

#### D. Device Management, Authenticated Pairing & Revocation (Giải quyết GAP 07)
- **FR-D1:** Định danh bền vững `device_id` (UUIDv7) + cặp khóa `Ed25519` (`IK`) và `X25519` (`KX`).
- **FR-D2:** Ghép đôi thiết bị mới bằng Authenticated X25519 3-DH + Canonical Transcript Hash `T` + HKDF-SHA256 → **SAS 6 chữ số** & `WrapKey`.
- **FR-D3:** Quản lý danh sách thiết bị, đổi tên, xem 4-state presence và thu hồi riêng lẻ từng thiết bị (tách bạch 5 tầng + `ROTATION_PENDING` + khóa đồng thời PostgreSQL chống kích hoạt thiết bị bằng `key_epoch` cũ + giao dịch nguyên tử cập nhật `recovery_blob`).

#### E. Security & Privacy Controls
- **FR-E1:** E2EE bắt buộc; chữ ký Ed25519 bắt buộc trên mọi `EncryptedEnvelope`; Strict Protobuf Wire-Format Validation; chuẩn token xác thực cố định **JWT EdDSA (Ed25519)** + Refresh Token Rotation (GAP 08).
- **FR-E2:** SQLCipher 4 + OS Secret Store bắt buộc (không có fallback plaintext); lọc cờ nhạy cảm OS + App Exclusion + tùy chọn phát hiện OTP/private key + Auto-clear + PIN/Biometric; cấm tuyệt đối log dữ liệu nhạy cảm.

### 1.3 Phạm vi MVP (v1.0) vs Hậu MVP
| Hạng mục | Trong MVP (v1.0) | Ngoài MVP (Hậu MVP) |
|---|---|---|
| **Desktop** | **Bắt buộc:** Windows 10/11 (`x64`), macOS 13+ (`arm64`). *Windows ARM64: Best-effort; Intel macOS (`x86_64`): phụ thuộc chốt `BLK-04`.* | Linux Desktop |
| **Mobile** | Android 10–16 (API 29–36) tuân thủ đầy đủ chính sách Google Play | iOS 17+ (Native Swift/SwiftUI + Share Extension + APNs) |
| **Server DB & Transport** | **PostgreSQL 16+ duy nhất**; Relay-first (WSS TLS 1.3 + HTTPS Streaming) | Hybrid Direct LAN (mDNS + QUIC/TLS) |
| **Lịch sử & Quick Share** | Local-first SQLCipher + FTS5 (text/filename/tag); Quick Share 50 MiB streaming | Opt-in History Sync; QR Guest Share |
| **Nâng cao** | Không có | Smart Clipboard (OCR, Formatter, AI user-triggered), Browser Extension, Shared Workspaces & Audit Logs |

---

## 2. PLATFORM COMPATIBILITY MATRIX (V2.2 — BAO GỒM ANDROID 10–16 FILE TRANSFER MATRIX)

### 2.1 Ma trận Tương thích Đa nền tảng Tổng thể
| Khả năng | Windows 10/11 (`x64` Mandatory; `ARM64` Best-Effort) | macOS 13+ (`arm64` Mandatory; `x86_64` Conditional `BLK-04`) | Android 10–16 (API 29–36) | iOS 17+ (Hậu MVP) |
|---|---|---|---|---|
| **Giám sát Clipboard nền** | Event-driven Win32 `AddClipboardFormatListener` (`WM_CLIPBOARDUPDATE`). | Polling `NSPasteboard.general.changeCount` (250–300ms). | **KHÔNG giám sát nền.** Chỉ gửi chủ động (Share Sheet / Quick Tile / Foreground). | **Bị OS cấm hoàn toàn ở nền.** Share Extension / App Intents / `UIPasteControl`. |
| **Nhận Clipboard từ xa** | Tự động ghi OS clipboard + lưu lịch sử. | Tự động ghi OS clipboard + lưu lịch sử. | **Pending-Receive Flow:** High-Priority FCM (chỉ khi `POST_NOTIFICATIONS` = `GRANTED`) → Immediate Notification → Expedited `WorkManager` → SQLCipher (`is_pending=1`) → User mở app Copy. Fallback Manual Pending Inbox khi tắt thông báo. | APNs + `NotificationServiceExtension` → Mở app / Widget / `UIPasteControl`. |
| **Offline Outbox** | Có (`offline_outbox`, 20 mục / 10 MiB / TTL 15m / HLC). | Có (`offline_outbox`, 20 mục / 10 MiB / TTL 15m / HLC). | Không chạy nền tự bắt copy; các thao tác Share chủ động khi mất mạng báo lỗi rõ hoặc xếp hàng chờ Retry thủ công. | Tương tự Android (user-initiated). |
| **Trạng thái Presence** | `SOCKET_CONNECTED`, `LAST_SEEN`, `UNKNOWN`. | `SOCKET_CONNECTED`, `LAST_SEEN`, `UNKNOWN`. | `SOCKET_CONNECTED` (foreground), `PUSH_REGISTERED` (nền), `LAST_SEEN`, `UNKNOWN`. | `SOCKET_CONNECTED`, `PUSH_REGISTERED`, `LAST_SEEN`, `UNKNOWN`. |
| **Lọc nội dung nhạy cảm** | `GetForegroundWindow` + process name + `ExcludeClipboardContentFromMonitorProcessing` / `CanIncludeInClipboardHistory`. | `NSWorkspace.frontmostApplication` + `org.nspasteboard.ConcealedType` / `TransientType` / `AutoGeneratedType`. | `ClipDescription.EXTRA_IS_SENSITIVE` (API 33+) khi đọc foreground. | `UIPasteboard` expiration/localOnly khi ghi. |
| **Kho lưu bí mật** | Windows Credential Manager / DPAPI (`CURRENT_USER`). | macOS Keychain (`AfterFirstUnlockThisDeviceOnly`). | Android Keystore System (hardware-backed AES-256-GCM wrapping). | **Keychain Services** (`ThisDeviceOnly`) cho khóa Curve25519; tùy chọn bọc bằng khóa **NIST P-256 trong Secure Enclave** (không lưu trực tiếp Curve25519 trong SE). |
| **Đóng gói & Ký số** | `.msi`/`.msix` + Azure Trusted Signing / EV Cert. | `.dmg` + Developer ID + Apple Notarization. | `.aab` (R8/ProGuard) + Google Play App Signing. | `.ipa` + TestFlight / App Store. |

### 2.2 Ma trận Triển khai Truyền tệp Quick Share theo Phiên bản Android (Giải quyết GAP 02)

> **Nguồn tài liệu chính thức đã kiểm chứng (Ngày truy cập: `2026-12-24`):**
> - Android Developers — User-Initiated Data Transfer (UIDT): `https://developer.android.com/develop/background-work/background-tasks/uidt`
> - Android Developers — Foreground Service Timeouts (Android 15+): `https://developer.android.com/develop/background-work/services/fgs/timeout`
> - Android Developers — Notification Runtime Permission (Android 13+): `https://developer.android.com/develop/ui/views/notifications/notification-permission`
> - Android Developers — WorkManager Expedited Work: `https://developer.android.com/develop/background-work/background-tasks/persistent/getting-started/define-work#expedited`
> - Firebase Documentation — FCM High-Priority Message Deprioritization: `https://firebase.google.com/docs/cloud-messaging/android/message-priority`

| Khía cạnh | Android 10–13 (API 29–33) | Android 14 (API 34) | Android 15 (API 35) | Android 16 (API 36) |
|---|---|---|---|---|
| **Yêu cầu khởi phát từ người dùng** | Người dùng bấm gửi từ Share Sheet hoặc bấm chấp nhận tải trong app (trên API 31+ bắt buộc khởi chạy FGS khi app đang visible/foreground). | Người dùng bấm gửi/tải khi app đang visible (bắt buộc cho UIDT). | Người dùng bấm gửi/tải khi app đang visible (bắt buộc cho UIDT). | Người dùng bấm gửi/tải khi app đang visible (bắt buộc cho UIDT). |
| **Cơ chế thực thi nền** | `WorkManager` (`OneTimeWorkRequest`) + `setForeground(ForegroundInfo)` chạy **short-lived Foreground Service** (`foregroundServiceType="dataSync"`). | **User-Initiated Data Transfer Job (`UIDT`)** qua `JobScheduler` (`JobInfo.Builder.setUserInitiated(true)` + `RUN_USER_INITIATED_JOBS`). | **UIDT** qua `JobScheduler` (tránh hoàn toàn giới hạn 6 giờ/24 giờ và lệnh cấm `BOOT_COMPLETED` của `dataSync` FGS). | **UIDT** qua `JobScheduler` (chuẩn chính thức duy nhất cho truyền tệp do người dùng khởi phát). |
| **Có cần / cho phép FGS không?** | **Có (ngắn hạn):** Chỉ tồn tại trong thời gian truyền tệp, tự `stopSelf()` ngay khi xong/hủy/lỗi. Không chạy vĩnh viễn. | **Không dùng `dataSync` FGS** cho truyền tệp; hệ thống tự quản lý vòng đời qua UIDT. | **Không dùng `dataSync` FGS** (tránh `onTimeout()` sau 6h/24h và `ForegroundServiceStartNotAllowedException`). | **Không dùng `dataSync` FGS**. |
| **Hành vi Thông báo (Notification)** | API 29–32: Hiển thị thanh tiến trình bắt buộc của FGS. API 33: Yêu cầu `POST_NOTIFICATIONS`; nếu bị từ chối, FGS vẫn chạy nhưng thông báo tiến trình bị ẩn bởi OS (degraded UI: hiện tiến trình trong app). | UIDT yêu cầu thông báo do hệ thống quản lý (`JobService.setNotification()`); nếu `POST_NOTIFICATIONS` bị từ chối trên thiết bị, cảnh báo người dùng giữ app ở foreground hoặc cấp quyền để theo dõi tiến trình. | Tương tự API 34 + hiển thị trong trình quản lý tác vụ hệ thống (Task Manager). | Tương tự API 35; kiểm thử xác nhận hành vi thông báo/task-manager thực tế tại MTP Gate 4. |
| **Hành vi Hủy (Cancellation)** | Người dùng bấm Cancel trong app hoặc trên thông báo → hủy `WorkManager` + gọi `DELETE /api/v1/transfers/{id}` + `CancelTransferFrame`. | Hủy từ app/thông báo hoặc dừng từ System Task Manager → `JobService.onStopJob()` gọi cleanup + gửi lệnh hủy tới server. | Tương tự API 34. | Tương tự API 35. |
| **Retry & Recovery** | `WorkManager` hỗ trợ retry từng chunk idempotent khi có mạng lại (trong hạn `expires_at` 15 phút). | `JobScheduler` UIDT tự nối lại khi mạng khôi phục (miễn còn trong TTL 15 phút); nếu quá TTL chuyển `EXPIRED`. | Tương tự API 34. | Tương tự API 35. |
| **Giới hạn & Suy giảm (Degraded Behavior)** | Trên API 31–33, không thể tự khởi chạy FGS từ nền nếu app bị kill; giới hạn 50 MiB/phiên MVP. | Miễn hạn mức App Standby Buckets khi khởi chạy UIDT; nếu người dùng khóa tối ưu pin cực đoan của OEM, cần giữ app mở khi truyền tệp lớn. | Tương tự API 34; tuân thủ tuyệt đối không khởi chạy dịch vụ từ `BOOT_COMPLETED`. | Tương tự API 35; tiếp tục xác minh các hạn chế runtime mới tại MTP Gate 4. |

---

## 3. MVP USER STORIES (ĐẦY ĐỦ)

- **US-01 (Đăng ký & Khởi tạo khóa):** Người dùng đăng ký tài khoản; thiết bị đầu tiên sinh `ARK`, `SEK_1` và hiển thị 24-word Recovery Key để sao lưu ngoại tuyến. *AC:* Server chỉ lưu Argon2id hash, khóa công khai thiết bị và `recovery_blob` (`recovery_blob_epoch = 1`); không bao giờ nhận `ARK`/`SEK_1` thuần.
- **US-02 (Ghép đôi thiết bị an toàn với 3-DH + SAS):** Thiết bị tin cậy $A$ và thiết bị mới $B$ thực hiện X25519 3-DH + đối chiếu mã SAS 6 chữ số (dẫn xuất từ shared secret + canonical transcript `T`) trước khi $A$ bọc `{key_epoch, sek, ark}` gửi cho $B$. *AC:* Mã hết hạn 120s, dùng 1 lần; Relay tráo khóa làm sai SAS ngay lập tức; server từ chối kích hoạt $B$ (`409 Conflict`) nếu đang có `ROTATION_PENDING` hoặc lệch `key_epoch`.
- **US-03 (Quản lý & Thu hồi thiết bị tách bạch 5 tầng):** Người dùng xem danh sách thiết bị với 4-state presence (`SOCKET_CONNECTED`, `PUSH_REGISTERED`, `LAST_SEEN`, `UNKNOWN`), đổi tên và thu hồi 1 thiết bị. *AC:* Server thu hồi phiên/refresh token, đóng WS (`4003`), đặt `ROTATION_PENDING`; thiết bị `ACTIVE` xoay khóa nguyên tử cập nhật đồng thời `current_key_epoch`, `device_key_envelopes`, `recovery_blob`, `recovery_blob_epoch` và `rotation_state = 'CLEAN'`.
- **US-04 (Đồng bộ tự động Windows ↔ macOS & Offline Outbox):** Copy text/ảnh đồng bộ hai chiều; khi mất mạng đưa vào Offline Outbox (tối đa 20 mục / 10 MiB / TTL 15 phút / HLC), mục > 10 MiB không đẩy xóa hàng đợi mà lưu lịch sử kèm cảnh báo dùng Quick Share. *AC:* Mọi bản tin ký Ed25519, pass Strict Protobuf Validator, không vòng lặp echo.
- **US-05 (Luồng Android 10–16 tuân thủ chính sách & Fallback thông báo):** Người dùng gửi qua Share Sheet / Quick Tile; nhận qua High-Priority FCM + Immediate Notification + Expedited `WorkManager` → Pending Inbox → mở app bấm Copy. Nếu tắt quyền `POST_NOTIFICATIONS`, server ngừng gửi High-Priority FCM, giữ bản tin trong `pending_envelopes` theo quota và người dùng kéo thủ công qua nút Sync Now. *AC:* Không dùng `READ_LOGS`/Shizuku/overlay/WS nền vĩnh viễn.
- **US-06 (Tạm dừng & Điều khiển chiều đồng bộ):** Pause/Resume và chọn `BIDIRECTIONAL` | `SEND_ONLY` | `RECEIVE_ONLY`. *AC:* Trạng thái áp dụng tức thì và hiển thị rõ ở Tray/App.
- **US-07 (Lịch sử cục bộ SQLCipher & FTS5 đầy đủ):** Tìm kiếm FTS5 theo văn bản, tên tệp và tags; Pin, Favorites, Categories, xóa lẻ/hàng loạt, Auto-expire. *AC:* `PRAGMA foreign_keys = ON` trên mọi kết nối; FTS5 cập nhật chính xác sau `INSERT`, `UPDATE`, `DELETE`, **đổi tên tag**, **xóa tag** và **xóa hàng loạt**.
- **US-08 (Encrypted Quick Share Streaming):** Gửi đơn/đa tệp tới thiết bị đích chọn lọc (UIDT trên Android 14–16; WorkManager+short FGS trên Android 10–13), tiến trình, retry chunk idempotent (`200` nếu cùng digest, `409` nếu khác digest), hủy có phân quyền nhất quán REST & WS, trạng thái kết thúc chính xác (`COMPLETED`, `COMPLETED_WITH_DECLINES`, `DECLINED`, `CANCELLED`, `EXPIRED`, `FAILED`). *AC:* Xác minh `file_sha256`, gắn MotW/Quarantine, dọn sạch orphan chunks.
- **US-09 (Bảo vệ quyền riêng tư & Khóa ứng dụng):** Chặn nội dung nhạy cảm (OS flags + App Exclusion + tùy chọn OTP/private key), Auto-clear clipboard, khóa PIN/Biometric, cấm log dữ liệu nhạy cảm.

---

## 4. SPRINT BREAKDOWN (MVP — ĐẦY ĐỦ)

> Phân bổ theo thứ tự phụ thuộc (giả định 3–4 kỹ sư, mỗi Sprint 2 tuần; thời lượng chính thức chốt sau khi đạt chuẩn **GO** ở Sprint 0).

| Sprint | Mục tiêu | Hạng mục công việc | Phụ thuộc | Tiêu chí hoàn thành (DoD) |
|---|---|---|---|---|
| **Sprint 0 (MTP — 6 Independent Gates)** | Kiểm chứng định lượng 6 cổng độc lập trước khi code sản phẩm | Thực hiện **Gates 1–6** (Rust Crypto + Strict Protobuf + FTS5 → UniFFI Per-ABI → Tauri Win/macOS + Outbox → Android 10–16 FCM/Fallback/UIDT → Go Relay TLS 1.3 + PG16 + Restart → 100 MiB Streaming + Concurrency/Orphan Cleanup). | Legal & Pre-Freeze Crypto Review (`BLK-01`, `BLK-02`) | 6/6 Gate đạt chuẩn **GO** kèm Evidence Artifacts; chưa qua Sprint 0 tuyệt đối không mở Sprint 1. |
| **Sprint 1 (Foundation & CI/CD)** | Khởi tạo monorepo sạch & hạ tầng CI | Monorepo structure, GitHub Actions (`ci-pr.yml` chạy `buf`, `TV-01..TV-18`, `TC-DB-01..05`, SAST, `gitleaks`), PostgreSQL 16 migrations, khung Go Server & `sync-core`. | Sprint 0 = GO | Build xanh trên mọi runner; 18 Golden/Negative Test Vectors pass trên Rust & Go. |
| **Sprint 2 (Auth JWT EdDSA, Pairing & Revocation)** | Xác thực token cố định, ghép đôi 3-DH+SAS & thu hồi đồng thời | Triển khai JWT EdDSA (`kid` rotation), Refresh Token Family Rotation, 3-DH+SAS Pairing, khóa đồng thời PostgreSQL (`users → devices → pairing_requests`), giao dịch nguyên tử `/keys/rotate` + `recovery_blob`. | Sprint 1 | Pass toàn bộ test tranh chấp Pairing vs Rotation, Refresh reuse detection, và rollback nguyên tử. |
| **Sprint 3 (SyncProto v1, Strict Validator & Relay)** | Hoàn thiện giao thức, phân quyền WS & 4-state Presence | Strict Protobuf Pre-Validator (Rust & Go), Directional Control-Frame Authz, 4-state Presence (`SOCKET_CONNECTED`/`PUSH_REGISTERED`/`LAST_SEEN`/`UNKNOWN`), Redis Pub/Sub & HLC ordering. | Sprint 2 | Pass `TV-01..TV-18` và toàn bộ test giả mạo khung điều khiển WS. |
| **Sprint 4 (Desktop Clipboard, Privacy & Offline Outbox)** | Đồng bộ tự động Windows & macOS | Tauri v2 Tray/Menu Bar, Win32/AppKit clipboard listeners, echo suppression, `offline_outbox` (20 mục/10 MiB/15m/HLC/oversized warning), OS sensitive flags + App Exclusion, DPAPI/Keychain. | Sprint 3 | E2E đồng bộ Win ↔ macOS ổn định qua sleep/wake & mất mạng; 0 plaintext secret trên đĩa. |
| **Sprint 5 (Local History & Desktop UI)** | Lịch sử SQLCipher + FTS5 & UI hoàn chỉnh | SQLCipher (`PRAGMA foreign_keys=ON`), FTS5 triggers đầy đủ (text/filename/tags + rename/delete), phím tắt toàn cục, Pin/Favorites/Categories/Auto-expire, PIN/Biometric, Auto-clear. | Sprint 4 | Pass `TC-DB-01..05`; FTS5 p95 < 50ms trên 20k mục. |
| **Sprint 6 (Android Native Client — API 29–36)** | Ứng dụng Android tuân thủ Google Play | Kotlin + Compose + `sync-core.aar`, QR/SAS Pairing, Share Sheet, Quick Tile, `POST_NOTIFICATIONS` UX + High-Priority FCM/Fallback Pending Inbox + Expedited `WorkManager`, Android Keystore, SQLCipher History. | Sprint 3, 5 | Pass toàn bộ 8 kịch bản thông báo & FCM fallback trên Android 10–16. |
| **Sprint 7 (Encrypted Quick Share Streaming)** | Truyền đa tệp streaming & máy trạng thái hoàn chỉnh | Per-file `FEK` + per-chunk `CEK_i`, concurrent-safe chunk staging & `409 Conflict`, máy trạng thái 10 trạng thái chuẩn, UIDT (API 34–36) & short FGS (API 29–33), MotW/Quarantine, orphan cleanup sweeper. | Sprint 4, 6 | Pass toàn bộ 10 kịch bản chuyển trạng thái & concurrent chunk upload/crash recovery. |
| **Sprint 8 (Hardening, Signing & Staged Release)** | Kiểm toán bảo mật, ký số & phát hành có kiểm soát | External Security Pentest, Code Signing (Win Trusted Signing / macOS Developer ID + Notarization), Android `.aab` Play Internal Track, Self-Hosted Docker (`postgres:16-alpine` + Caddy) & Runbooks. | Sprint 7, `BLK-07` | Đạt 100% Security Acceptance Criteria; bộ cài sạch SmartScreen/Gatekeeper. |
