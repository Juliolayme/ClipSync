# PHẦN 1/5 (V2): PRODUCT REQUIREMENTS DOCUMENT (PRD), PLATFORM COMPATIBILITY, MVP USER STORIES & SPRINT BREAKDOWN

> **Phiên bản tài liệu:** `v2.0` (Đã hiệu chỉnh sau Phase 2.1 Consistency Review)  
> **Trạng thái:** Design-Only Specification (Chưa triển khai, chưa kiểm thử thực tế)  
> **Tên sản phẩm:** Chưa chốt thương hiệu — sử dụng ký hiệu trung lập `[Product]`.  
> **Ranh giới Sở hữu trí tuệ (Clean-Room IP Boundary):** Tài liệu này là đặc tả sản phẩm độc lập được xây dựng từ nguyên lý gốc dựa trên yêu cầu nghiệp vụ và tài liệu công khai của các hệ điều hành. Tài liệu không tham chiếu, kế thừa hay mô phỏng mã nguồn của bất kỳ dự án mã nguồn mở nào.
>
> > [!IMPORTANT]
> > **Các vấn đề cần tư vấn pháp lý chuyên nghiệp (Legal Review Required — Không phải kết luận pháp lý):**
> > 1. **Quy trình phát triển Clean-Room:** Cần luật sư sở hữu trí tuệ tư vấn quy trình tách biệt nhân sự/tài liệu để đảm bảo mã nguồn thương mại mới không vướng rủi ro tranh chấp tác phẩm phái sinh.
> > 2. **Cấp phép thương mại & Phân phối Store:** Cần rà soát điều khoản phân phối của Apple App Store, Google Play Store và giấy phép của toàn bộ thư viện bên thứ ba dự kiến sử dụng (Rust crates, Go modules, npm packages, Android/iOS SDKs) trước khi thương mại hóa.
> > 3. **Tuân thủ xuất khẩu mật mã (Encryption Export Compliance):** Việc tích hợp E2EE yêu cầu đánh giá nghĩa vụ khai báo mật mã theo quy định từng thị trường và cửa hàng ứng dụng.
> > 4. **Bảo vệ dữ liệu cá nhân (GDPR/CCPA/PDPA):** Dù nội dung clipboard là zero-knowledge, metadata tài khoản, `device_id`, IP phiên và log kiểm toán vẫn cần chính sách quyền riêng tư, lưu trữ và xóa dữ liệu hợp chuẩn.

---

## DELIVERABLE 1: PRODUCT REQUIREMENTS DOCUMENT (PRD)

### 1.1 Tầm nhìn & Nguyên tắc cốt lõi
`[Product]` là ứng dụng thương mại đa nền tảng cho phép đồng bộ clipboard mã hóa đầu cuối (E2EE), quản lý lịch sử clipboard cục bộ (local-first) và chia sẻ nhanh tệp/ảnh mã hóa dạng streaming (Quick Share) giữa các thiết bị cá nhân của người dùng (Windows, macOS, Android ở MVP; định hướng iOS ở giai đoạn sau).

1. **Local-First & Offline-Resilient:** Lịch sử clipboard cục bộ hoạt động độc lập, không phụ thuộc kết nối Internet.
2. **Zero-Knowledge by Default:** Mọi nội dung clipboard và tệp truyền qua máy chủ chuyển tiếp (Relay Server) đều được mã hóa đầu cuối; máy chủ không lưu trữ nội dung clipboard thuần và không nắm giữ khóa giải mã.
3. **Platform-Policy Compliant:** Tuân thủ nghiêm ngặt giới hạn và chính sách chính thức của Windows, macOS, Android (10–15+) và iOS (17+). Không sử dụng cơ chế lách quyền nền.
4. **Strict Privacy Boundary:** Dữ liệu clipboard cá nhân luôn riêng tư mặc định. Không tự động truyền dữ liệu sang Shared Workspace hay bất kỳ dịch vụ AI bên ngoài nào nếu không có thao tác kích hoạt tường minh từ người dùng.

### 1.2 Yêu cầu chức năng (Functional Requirements)

#### A. Universal Clipboard
- **FR-A1 (Desktop ↔ Desktop):** Đồng bộ tự động 2 chiều cho văn bản thuần (UTF-8) và hình ảnh (PNG/JPEG) giữa Windows và macOS.
- **FR-A2 (Desktop ↔ Android — Tuân thủ chính sách Android 10–15+):**
  - *Android → Desktop:* Người dùng chủ động gửi qua **Android Share Sheet** (`ACTION_SEND`, `ACTION_SEND_MULTIPLE`, `PROCESS_TEXT`), **Quick Settings Tile** (mở giao diện nhận thao tác trong app) hoặc nút **Send Clipboard** khi app đang ở foreground.
  - *Desktop → Android (Pending-Receive Flow):* (1) Thiết bị Android nhận bản tin mã hóa (khi app đang mở hoặc được đánh thức qua FCM push + `WorkManager`), (2) Giải mã cục bộ và lưu thành **mục chờ (pending item)** trong cơ sở dữ liệu SQLCipher, (3) Hiển thị thông báo cục bộ cho người dùng, (4) Người dùng chạm thông báo để mở app, (5) Người dùng chủ động bấm **Copy** hoặc **Paste/View** nội dung đã nhận. **Không** dựa vào kết nối WebSocket chạy vĩnh viễn ở nền hay ghi/đọc clipboard ngầm trái phép.
- **FR-A3 (Chống trùng lặp & vòng lặp):** Phát hiện nội dung trùng bằng content digest (`BLAKE3`) và chặn echo hai chiều khi ghi clipboard từ xa.
- **FR-A4 (Điều khiển đồng bộ):** Tạm dừng/tiếp tục đồng bộ (Pause/Resume) và chọn chiều đồng bộ (`BIDIRECTIONAL` | `SEND_ONLY` | `RECEIVE_ONLY`) trên từng thiết bị.
- **FR-A5 (Kết nối lại & Trạng thái):** Tự động kết nối lại (exponential backoff + jitter) trên Desktop; hiển thị trạng thái Online/Offline và lần hoạt động cuối (`last_active_at`) của từng thiết bị.
- **FR-A6 (Hậu MVP — Hybrid Transport):** Tự động phát hiện thiết bị cùng mạng LAN để truyền trực tiếp và chuyển về Internet Relay khi khác mạng.

#### B. Local-First Clipboard History
- **FR-B1:** Lưu lịch sử văn bản, hình ảnh và tham chiếu tệp đã nhận/gửi vào cơ sở dữ liệu SQLCipher cục bộ.
- **FR-B2:** Tìm kiếm toàn văn (FTS5) theo **nội dung văn bản**, **tên tệp (filename)** và **thẻ (tags)**.
- **FR-B3:** Hỗ trợ Ghim (Pin), Yêu thích (Favorites), Danh mục (Categories) và Thẻ (Tags).
- **FR-B4:** Phát hiện trùng lặp (gộp/cập nhật `last_used_at_ms`), xóa từng mục, xóa hàng loạt (Bulk Delete), và cấu hình tự động hết hạn (Auto-expiration, không xóa mục đã Pin).
- **FR-B5 (Hậu MVP):** Đồng bộ lịch sử có chọn lọc (opt-in) giữa các thiết bị.

#### C. Encrypted Quick Share
- **FR-C1:** Gửi văn bản, hình ảnh, tệp đơn và đa tệp (PDF, DOCX, XLSX, ZIP, v.v.) tới một hoặc nhiều thiết bị đích cụ thể.
- **FR-C2:** Truyền tải dạng **chunked streaming mã hóa** (không nạp toàn bộ tệp vào RAM), hiển thị tiến trình, hỗ trợ thử lại từng chunk (retry) và hủy ngang (cancel) từ cả người gửi lẫn người nhận hợp lệ.
- **FR-C3:** Giới hạn kích thước cấu hình được ở server và thiết bị (mặc định MVP: 50 MiB/phiên truyền qua Relay), tự động hết hạn và dọn dẹp blob mã hóa tạm trên server.
- **FR-C4 (Hậu MVP):** Ghép đôi/nhận tệp nhanh qua mã QR.

#### D. Device Management & Secure Pairing
- **FR-D1:** Mỗi thiết bị có định danh bền vững (`device_id` UUIDv7) và cặp khóa riêng (`Ed25519` + `X25519`).
- **FR-D2:** Ghép đôi thiết bị mới qua **Authenticated Key Agreement** (X25519 ECDH + Transcript Binding + HKDF-SHA256) kèm xác minh **Short Authentication String (SAS)** hoặc mã QR gắn khóa công khai để chống MITM từ server bị xâm nhập.
- **FR-D3:** Quản lý danh sách thiết bị: xem tên, nền tảng, trạng thái (`PENDING` | `ACTIVE` | `REVOKED`), Online/Offline, `last_active_at`, và đổi tên thiết bị.
- **FR-D4:** Thu hồi riêng lẻ từng thiết bị (**Device Revocation**) tách bạch rõ: (1) thu hồi phiên/token trên server, (2) ngắt WebSocket tức thời, (3) xoay vòng khóa mật mã (`key_epoch + 1`) để loại trừ thiết bị khỏi mọi bản tin tương lai — đồng thời thông báo minh bạch rằng dữ liệu lịch sử thiết bị cũ đã giải mã trước đó không thể xóa ngược bằng mật mã.

#### E. Security & Privacy Controls
- **FR-E1:** E2EE bắt buộc cho mọi bản tin clipboard và tệp; chữ ký số Ed25519 xác thực nguồn gốc thiết bị gửi.
- **FR-E2:** Cơ sở dữ liệu cục bộ mã hóa bằng SQLCipher; khóa và token bắt buộc lưu trong OS Secret Store (không có chế độ lưu plaintext dự phòng).
- **FR-E3:** Tôn trọng cờ nhạy cảm của hệ điều hành (Windows clipboard exclusion formats, macOS `ConcealedType`/`TransientType`, Android `EXTRA_IS_SENSITIVE`), danh sách ứng dụng loại trừ cấu hình được, tùy chọn phát hiện OTP/mật khẩu, tự xóa clipboard (Auto-clear) và khóa PIN/Sinh trắc học.
- **FR-E4:** Chính sách log nghiêm ngặt: không bao giờ ghi nội dung clipboard, tên tệp nhạy cảm, khóa hay token vào log.

### 1.3 Phạm vi MVP (v1.0) vs Hậu MVP
| Hạng mục | Trong MVP (v1.0) | Hậu MVP (v1.x / v2.0) |
|---|---|---|
| **Nền tảng** | Windows 10/11, macOS 13+, Android 10–15+ | iOS 17+, Linux Desktop |
| **Truyền tải** | Server Relay (WebSocket TLS 1.3 + HTTPS Chunked Streaming) | Hybrid Direct LAN (mDNS + QUIC/TLS) + Relay fallback |
| **Server Database** | **PostgreSQL 16+ duy nhất** (cho cả Self-Hosted Docker và Cloud) | Tùy chọn mở rộng cluster/read-replica |
| **Android UX** | Share Sheet, Quick Tile, Foreground Sync, FCM Pending-Receive Notification | Không bao giờ dùng hack nền (Shizuku/READ_LOGS/overlay) |
| **Lịch sử Clipboard** | Local-first (SQLCipher + FTS5 tìm text/filename/tag), Pin, Favorites, Categories, Expire | Opt-in History Sync |
| **Quick Share** | Đa tệp mã hóa streaming, Progress, Retry, Cancel, Auto-TTL | QR Guest Receive |
| **Nâng cao** | Không có | iOS App, Smart Clipboard (OCR/Formatter/AI user-triggered), Browser Extension, Shared Workspaces & Audit Logs |

---

## DELIVERABLE 8: PLATFORM COMPATIBILITY MATRIX

| Khả năng | Windows (10/11 x64/ARM64) | macOS (13+ ARM64/x64) | Android (10–15+ / API 29–35+) | iOS (17+ — Hậu MVP) |
|---|---|---|---|---|
| **Giám sát Clipboard nền** | Event-driven Win32 `AddClipboardFormatListener` (`WM_CLIPBOARDUPDATE`). | Polling `NSPasteboard.general.changeCount` (250–300ms). | **KHÔNG giám sát nền.** Android 10+ chặn đọc clipboard nền. Chỉ gửi chủ động (Share Sheet / Quick Tile / Foreground). | **Bị OS cấm hoàn toàn ở nền.** Chỉ dùng Share Extension, Shortcuts/App Intents, `UIPasteControl`. |
| **Nhận Clipboard từ xa** | Tự động ghi OS clipboard (trừ khi Pause/Receive-Off) + lưu lịch sử. | Tự động ghi OS clipboard + lưu lịch sử. | **Pending-Receive Flow:** Nhận qua FCM/WorkManager (hoặc WS khi app mở) → Lưu pending vào SQLCipher → Thông báo → Người dùng mở app bấm Copy/Paste. | **Pending-Receive Flow:** Nhận qua APNs / `NotificationServiceExtension` → Mở app / Widget / `UIPasteControl` để copy. |
| **Thực thi nền & Giới hạn OS** | Tiến trình nền + System Tray. | Menu Bar App (`LSUIElement = true`). | **Tuân thủ Android 14/15+:** Không giữ WS nền vĩnh viễn; không khởi chạy `dataSync` FGS từ `BOOT_COMPLETED` (bị cấm từ Android 15); chỉ dùng FGS ngắn hạn (`dataSync` giới hạn thời lượng theo OS) khi đang truyền tệp Quick Share chủ động; dùng FCM + `WorkManager` cho đánh thức nhận tin. | Không giữ WebSocket nền. Dùng APNs + `BGAppRefreshTask` + `URLSession` background transfer. |
| **Tự khởi động** | Registry `HKCU\...\Run` / MSIX StartupTask. | `SMAppService.mainApp.register()`. | Không tự mở FGS khi boot (chỉ đăng ký kênh FCM / WorkManager hợp lệ). | Không hỗ trợ autostart. |
| **Lọc nội dung nhạy cảm** | `GetForegroundWindow` + process name + `ExcludeClipboardContentFromMonitorProcessing` / `CanIncludeInClipboardHistory`. | `NSWorkspace.frontmostApplication` + `org.nspasteboard.ConcealedType` / `TransientType` / `AutoGeneratedType`. | `ClipDescription.EXTRA_IS_SENSITIVE` (API 33+) khi đọc ở foreground. | `UIPasteboard` expiration/localOnly khi ghi. |
| **Kho lưu bí mật** | Windows Credential Manager / DPAPI (`CURRENT_USER`). | macOS Keychain (`kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly`). | Android Keystore System (hardware-backed AES-256-GCM wrapping). | iOS Keychain + Secure Enclave (`ThisDeviceOnly`). |
| **Đóng gói & Ký số** | `.msi`/`.msix` + Azure Trusted Signing / EV Cert. | Universal `.dmg` + Developer ID + Apple Notarization. | `.aab` (bật R8/ProGuard) + Google Play App Signing. | `.ipa` + TestFlight / App Store. |

---

## DELIVERABLE 10: MVP USER STORIES

- **US-01 (Khởi tạo tài khoản & Recovery Key):** Người dùng đăng ký tài khoản, thiết bị đầu tiên sinh `ARK` và `SEK_1` cục bộ, hiển thị 24-word Recovery Key để sao lưu ngoại tuyến. *AC:* Server chỉ nhận hash Argon2id mật khẩu, khóa công khai thiết bị và `recovery_blob` đã mã hóa; không bao giờ nhận `ARK`/`SEK_1` dạng thuần.
- **US-02 (Ghép đôi thiết bị an toàn với SAS):** Thiết bị mới $B$ yêu cầu ghép đôi; thiết bị $A$ và $B$ thực hiện X25519 ECDH + đối chiếu mã SAS 6 chữ số (dẫn xuất từ shared secret + toàn bộ transcript) trước khi $A$ bọc `SEK_e` gửi cho $B$. *AC:* Mã hết hạn sau 120s, dùng 1 lần; nếu Relay bị xâm nhập cố tráo khóa công khai, mã SAS giữa $A$ và $B$ sẽ khác nhau và người dùng từ chối.
- **US-03 (Thu hồi thiết bị tách bạch Session & Key Rotation):** Người dùng thu hồi thiết bị $R$ từ thiết bị tin cậy $A$. *AC:* Server lập tức thu hồi session/refresh token và đóng WebSocket của $R$ (`4003`); nếu $A$ online, $A$ xoay khóa ngay sang `key_epoch = e + 1`; nếu mọi thiết bị tin cậy khác đều offline (ví dụ thu hồi từ web/thiết bị duy nhất sau đó tắt máy), server chuyển tài khoản sang trạng thái `ROTATION_PENDING` và thiết bị tin cậy đầu tiên online lại sẽ bắt buộc hoàn tất xoay khóa trước khi gửi bản tin mới.
- **US-04 (Đồng bộ tự động Windows ↔ macOS):** Copy text/ảnh trên Windows hoặc macOS xuất hiện trên máy kia mà không gây vòng lặp và không gửi nội dung từ ứng dụng loại trừ. *AC:* Mọi bản tin có chữ ký Ed25519 và AAD hợp lệ; bản tin lặp hoặc quá hạn bị từ chối.
- **US-05 (Luồng Android tuân thủ Google Play — Gửi & Nhận chờ):** Trên Android, người dùng gửi text/ảnh/tệp qua Share Sheet hoặc nút trong app; khi nhận clipboard từ Desktop, Android giải mã lưu vào mục chờ (pending) và hiện thông báo để người dùng mở app bấm Copy. *AC:* Không dùng `READ_LOGS`, Shizuku, overlay hay WebSocket nền vĩnh viễn; hoạt động đúng trên Android 14 và 15.
- **US-06 (Tạm dừng & Điều khiển chiều đồng bộ):** Người dùng chọn Pause, Send-Only hoặc Receive-Only trên từng thiết bị. *AC:* Trạng thái hiển thị rõ ở Tray/App và tuân thủ ngay lập tức.
- **US-07 (Lịch sử cục bộ & Tìm kiếm FTS5 đầy đủ):** Người dùng tìm kiếm lịch sử theo nội dung văn bản, tên tệp hoặc thẻ (tags), Pin/Favorite/Category, xóa lẻ/xóa hàng loạt và cấu hình Auto-expire. *AC:* Trigger FTS5 đồng bộ tức thời khi INSERT/UPDATE/DELETE; tìm tên tệp và tag trả đúng kết quả; mục Pin không bị xóa tự động.
- **US-08 (Encrypted Quick Share Streaming):** Người dùng gửi đơn/đa tệp tới thiết bị đích chọn lọc, xem tiến trình, hỗ trợ retry chunk lỗi và bấm Cancel bất cứ lúc nào. *AC:* Mỗi tệp có `FEK` riêng và khóa theo từng chunk `CEK_i`; xác minh thứ tự chunk và SHA-256 toàn tệp; gắn MotW/Quarantine trên Desktop; hủy truyền xóa ngay blob tạm trên server.
- **US-09 (Bảo vệ quyền riêng tư & Khóa ứng dụng):** Tự động bỏ qua nội dung nhạy cảm (OS flags + App Exclusion + tùy chọn phát hiện OTP/private key), Auto-clear clipboard sau $N$ giây, khóa cửa sổ lịch sử bằng PIN/Biometric. *AC:* Không lưu lịch sử và không gửi mạng đối với mục nhạy cảm; log ứng dụng không chứa dữ liệu nhạy cảm.

---

## DELIVERABLE 11: SPRINT BREAKDOWN (MVP)

> Ước lượng theo thứ tự phụ thuộc (giả định nhóm 3–4 kỹ sư, mỗi Sprint 2 tuần; thời lượng thực tế cần hiệu chỉnh sau kết quả **MTP Gates 1–6**).

| Sprint | Mục tiêu | Hạng mục chính | Tiêu chí hoàn thành (DoD) |
|---|---|---|---|
| **Sprint 0 (MTP — 6 Independent Gates)** | Kiểm chứng kỹ thuật từng phần độc lập trước khi code sản phẩm | Thực hiện **6 cổng MTP độc lập** (Rust Crypto Vectors → UniFFI Kotlin → Tauri Clipboard → Android Share/Pending UX → Go Relay → Streaming Benchmark). | 6/6 Gate đạt chuẩn Go hoặc đã cập nhật ADR điều chỉnh stack trước khi sang Sprint 1. |
| **Sprint 1 (Foundation & CI)** | Khởi tạo monorepo sạch & CI/CD nền | CI PR gates (lint, `buf`, tests, SAST, `gitleaks`), PostgreSQL 16 migrations, khung Go Server, khung `sync-core`. | Build xanh trên Win/macOS/Android/Server; Golden Test Vectors pass trên mọi runner. |
| **Sprint 2 (Auth, Pairing & Revocation)** | Tài khoản, ghép đôi SAS & máy trạng thái thu hồi | Auth Argon2id + Refresh Token Rotation, X25519+SAS Pairing, Device Registry, Revocation + `ROTATION_PENDING` state machine. | Test tích hợp xác minh MITM bị phát hiện qua SAS và thiết bị bị thu hồi bị chặn ở cả session lẫn `key_epoch` mới. |
| **Sprint 3 (Protocol v1 & Relay)** | Hoàn thiện `SyncProto v1` & Go Relay | Toàn bộ Protobuf frames, Ed25519 signing bắt buộc, 3-layer Replay Protection, Go WS Relay + Redis Pub/Sub. | 100% Golden Vectors pass; kiểm thử replay/tamper/expired bị từ chối đúng mã ACK. |
| **Sprint 4 (Desktop Clipboard & Privacy)** | Đồng bộ tự động Windows & macOS | Tauri v2 Tray/Menu Bar, Win32/AppKit clipboard listeners, echo suppression, OS sensitive flags + App Exclusion, OS Secret Store. | E2E đồng bộ Win ↔ macOS ổn định qua sleep/wake; kiểm tra 0 plaintext secret trên đĩa. |
| **Sprint 5 (Local History & Desktop UI)** | Lịch sử SQLCipher + FTS5 & UI | SQLCipher + FTS5 triggers (text/filename/tag), phím tắt toàn cục, Pin/Favorites/Categories/Auto-expire, PIN/Biometric, Auto-clear. | Tìm kiếm text/filename/tag pass; auto-expire bảo toàn mục Pin. |
| **Sprint 6 (Android Native Client)** | Ứng dụng Android chuẩn Android 14/15 | Kotlin + Compose + `sync-core.aar`, QR/SAS Pairing, Share Sheet, Quick Tile, FCM Pending-Receive Flow, Android Keystore, SQLCipher History. | Vượt qua checklist tuân thủ Android 14/15 (không FGS nền vĩnh viễn, không `READ_LOGS`). |
| **Sprint 7 (Encrypted Quick Share)** | Truyền đa tệp streaming & quản lý vòng đời | Per-file `FEK` + per-chunk `CEK_i`, upload/download streaming 1 MiB, retry idempotent, Cancel từ 2 phía, SHA-256 verify, MotW/Quarantine, TTL cleanup. | Truyền tệp 50 MiB Win ↔ Android thành công, hủy ngang xóa sạch blob tạm. |
| **Sprint 8 (Hardening, Signing & Release)** | Bảo mật, ký số & phát hành có kiểm soát | Pentest/Security Review độc lập, Code Signing (Win/macOS Notarization), Android `.aab` Internal Track, Self-Hosted Docker (`postgres:16-alpine` + Caddy) docs. | Đạt 100% Security Acceptance Criteria; bộ cài sạch cảnh báo SmartScreen/Gatekeeper. |
