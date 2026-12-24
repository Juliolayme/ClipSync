# PHẦN 1/5: PRODUCT REQUIREMENTS DOCUMENT (PRD), PLATFORM COMPATIBILITY, MVP USER STORIES & SPRINT BREAKDOWN

> **Trạng thái tài liệu:** Design-Only Specification (Clean-Room Independent Design)  
> **Tên sản phẩm:** Chưa chốt thương hiệu — sử dụng ký hiệu trung lập `[Product]` xuyên suốt tài liệu.  
> **Ranh giới Sở hữu trí tuệ (IP Boundary):** Tài liệu này được biên soạn từ nguyên lý gốc (first principles) dựa trên yêu cầu sản phẩm độc lập và tài liệu công khai của các hệ điều hành (Win32, AppKit, Android SDK, Apple Developer Docs). **Không** sử dụng, dịch, mô phỏng hay kế thừa bất kỳ tệp mã nguồn, cấu trúc nội bộ, hằng số, hay định dạng gói tin nào từ các dự án mã nguồn mở GPL trước đó.
>
> > [!IMPORTANT]
> > **Điểm cần rà soát pháp lý (Legal Review Flags):**
> > 1. **Quy trình Clean-Room:** Nếu có kỹ sư đã từng đọc mã nguồn GPL trước đó tham gia triển khai, cần luật sư IP tư vấn về mức độ tách biệt phòng sạch (Chinese Wall / Clean-Room Team) để đảm bảo mã nguồn thương mại mới không bị coi là tác phẩm phái sinh.
> > 2. **Quy định xuất khẩu mật mã (Encryption Export Compliance):** Khi phát hành lên Apple App Store và Google Play với E2EE, cần khai báo tuân thủ quy định mã hóa (ví dụ: BIS/EAR tại Mỹ và App Store Connect Encryption Compliance).
> > 3. **Quyền riêng tư dữ liệu (GDPR/CCPA/PDPA):** Dù nội dung clipboard được mã hóa đầu cuối (zero-knowledge), metadata tài khoản, thiết bị và IP kết nối vẫn thuộc phạm vi dữ liệu cá nhân cần chính sách bảo mật và cơ chế xóa tài khoản.

---

## DELIVERABLE 1: PRODUCT REQUIREMENTS DOCUMENT (PRD)

### 1.1 Tầm nhìn & Mục tiêu sản phẩm
`[Product]` là ứng dụng thương mại đa nền tảng cho phép đồng bộ clipboard an toàn, quản lý lịch sử clipboard cục bộ (local-first) và chia sẻ nhanh tệp/ảnh mã hóa đầu cuối (Quick Share) giữa các thiết bị cá nhân của người dùng (Windows, macOS, Android và định hướng iOS).

**Nguyên tắc cốt lõi của sản phẩm:**
1. **Local-First & Offline-Resilient:** Mọi thao tác clipboard và lịch sử cục bộ phải hoạt động tức thời ngay cả khi không có Internet.
2. **Zero-Knowledge Security by Default:** Nội dung clipboard và tệp chia sẻ luôn được mã hóa đầu cuối (E2EE); máy chủ chuyển tiếp (Relay Server) không bao giờ nắm giữ khóa giải mã.
3. **Platform-Compliant:** Tuân thủ tuyệt đối chính sách bảo mật và phân phối của Microsoft, Apple (App Store/Notarization) và Google (Google Play). Không sử dụng kỹ thuật lách quyền hệ điều hành.
4. **Privacy Boundary:** Dữ liệu clipboard cá nhân luôn ở chế độ riêng tư mặc định; mọi hành động chia sẻ sang không gian làm việc nhóm (Shared Workspace) hoặc gửi tới công cụ AI trong tương lai phải do người dùng kích hoạt tường minh.

### 1.2 Phân loại yêu cầu chức năng (Functional Requirements)

#### A. Universal Clipboard (Đồng bộ Clipboard đa thiết bị)
- **FR-A1:** Đồng bộ 2 chiều tự động cho văn bản thuần (UTF-8) và hình ảnh (PNG/JPEG) giữa Windows ↔ Windows, Windows ↔ macOS, macOS ↔ macOS.
- **FR-A2:** Đồng bộ giữa Desktop ↔ Android theo đúng cơ chế được hệ điều hành Android cho phép (gửi qua Share Sheet / Quick Settings Tile / thao tác chủ động trong app; nhận tự động qua Foreground Service khi người dùng cho phép).
- **FR-A3:** Hỗ trợ phát hiện trùng lặp (content digest) và chống vòng lặp đồng bộ (echo suppression) trên mọi nền tảng.
- **FR-A4:** Hỗ trợ tạm dừng/tiếp tục đồng bộ (Pause/Resume) toàn cục hoặc theo chiều (Send Only / Receive Only / Bidirectional) trên từng thiết bị.
- **FR-A5:** Tự động kết nối lại (exponential backoff + jitter) khi mất mạng tạm thời, hiển thị rõ trạng thái kết nối và trạng thái Online/Offline của từng thiết bị.
- **FR-A6 (Hậu MVP):** Hỗ trợ định tuyến lai (Hybrid Transport): tự động phát hiện thiết bị cùng mạng LAN để truyền trực tiếp, tự động chuyển sang Internet Relay khi khác mạng.

#### B. Local-First Clipboard History (Lịch sử Clipboard cục bộ)
- **FR-B1:** Tự động lưu lịch sử clipboard văn bản và hình ảnh vào cơ sở dữ liệu mã hóa cục bộ trên thiết bị.
- **FR-B2:** Tìm kiếm tức thời (full-text search) theo nội dung văn bản, tên tệp hoặc thẻ (tags).
- **FR-B3:** Ghim (Pin), Đánh dấu yêu thích (Favorites), phân loại bằng Danh mục/Thẻ (Categories/Tags).
- **FR-B4:** Chống lưu trùng lặp (gộp hoặc đẩy mục trùng lên đầu danh sách kèm cập nhật thời gian).
- **FR-B5:** Xóa từng mục, xóa hàng loạt (Bulk Delete), và cấu hình tự động hết hạn (Auto-expiration theo số ngày hoặc giới hạn số lượng/dung lượng).
- **FR-B6 (Hậu MVP):** Tùy chọn bật/tắt đồng bộ lịch sử có chọn lọc (opt-in sync) giữa các thiết bị đã ghép đôi.

#### C. Encrypted Quick Share (Chia sẻ nhanh tệp & ảnh)
- **FR-C1:** Gửi văn bản, hình ảnh, tệp đơn và đa tệp (PDF, DOCX, XLSX, ZIP, v.v.) tới một thiết bị cụ thể hoặc tất cả thiết bị của cùng tài khoản.
- **FR-C2:** Truyền tải dạng phân mảnh dòng (chunked streaming) — không nạp toàn bộ tệp lớn vào RAM; hiển thị tiến trình (%), tốc độ và cho phép hủy ngang (Cancel) từ cả hai phía.
- **FR-C3:** Giới hạn kích thước tệp cấu hình được ở cấp máy chủ và cấp thiết bị (mặc định MVP: ví dụ 50 MB qua Relay).
- **FR-C4 (Hậu MVP):** Ghép đôi hoặc nhận tệp nhanh qua mã QR.

#### D. Device Management & Pairing (Quản lý thiết bị & Ghép đôi)
- **FR-D1:** Mỗi thiết bị sở hữu một định danh bền vững (`device_id`) và cặp khóa mật mã riêng biệt.
- **FR-D2:** Ghép đôi thiết bị mới an toàn (mã QR hoặc mã xác thực ngắn hạn + duyệt trên thiết bị tin cậy hiện có).
- **FR-D3:** Danh sách thiết bị hiển thị tên thiết bị, loại nền tảng, trạng thái Online/Offline, thời gian hoạt động gần nhất (`last_active_at`).
- **FR-D4:** Cho phép đổi tên thiết bị và **thu hồi riêng lẻ từng thiết bị (Device Revocation)** — ngắt kết nối tức thời, vô hiệu hóa token và xoay vòng khóa đồng bộ để thiết bị bị thu hồi không thể giải mã dữ liệu mới.

#### E. Security & Privacy Controls (Bảo mật & Quyền riêng tư)
- **FR-E1:** E2EE bắt buộc cho mọi dữ liệu clipboard và tệp truyền qua mạng.
- **FR-E2:** Cơ sở dữ liệu lịch sử cục bộ được mã hóa (at rest); khóa và token lưu trong kho bí mật của hệ điều hành (Credential Manager / Keychain / Android Keystore).
- **FR-E3:** Tôn trọng cờ nội dung nhạy cảm của hệ điều hành (Windows clipboard exclusion formats, macOS concealed pasteboard types, Android `EXTRA_IS_SENSITIVE`).
- **FR-E4:** Danh sách ứng dụng loại trừ cấu hình được (mặc định chặn các trình quản lý mật khẩu phổ biến) + tùy chọn tự động xóa clipboard sau $N$ giây (Auto-clear).
- **FR-E5:** Khóa ứng dụng bằng PIN hoặc sinh trắc học (Windows Hello / Touch ID / Android BiometricPrompt).
- **FR-E6:** Chính sách ghi log nghiêm ngặt: cấm tuyệt đối ghi nội dung clipboard, tên tệp nhạy cảm, token hay khóa mật mã vào log ứng dụng/server.

### 1.3 Yêu cầu phi chức năng (Non-Functional Requirements)
- **NFR-1 (Độ trễ đồng bộ):** < 300ms (p95) cho văn bản < 10 KB qua Relay cùng khu vực địa lý; không có độ trễ ngủ cứng (hardcoded sleep) trong luồng bắt sự kiện clipboard.
- **NFR-2 (Tài nguyên):** Ứng dụng Desktop ở trạng thái chờ tiêu thụ < 1% CPU trung bình; truyền tệp 100 MB không làm tăng đỉnh RAM vượt ngưỡng buffer streaming cấu hình (cần xác minh bằng benchmark ở nguyên mẫu).
- **NFR-3 (Độ tin cậy):** Hoạt động ổn định qua các chu kỳ Sleep/Wake của Windows/macOS và chuyển đổi mạng Wi-Fi ↔ 4G/5G trên Android.
- **NFR-4 (Khả năng triển khai):** Hỗ trợ song song **Self-Hosted** (1 container Docker duy nhất + PostgreSQL/SQLite) và **Managed Cloud** (mở rộng ngang stateless).

### 1.4 Ranh giới Phạm vi MVP (Release 1.0) vs Các giai đoạn sau
| Hạng mục | Trong MVP (v1.0) | Ngoài MVP (v1.x / v2.0) |
|---|---|---|
| **Nền tảng** | Windows 10/11, macOS 13+, Android 10+ | iOS 17+, Linux Desktop |
| **Đồng bộ Clipboard** | Tự động 2 chiều (Win/macOS); User-driven Share & Receive (Android) qua **Server Relay** | Hybrid LAN direct (mDNS + QUIC/TLS) với Relay fallback |
| **Lịch sử Clipboard** | Local-first (SQLCipher), Text/Image, Search, Pin, Favorites, Categories, Delete, Auto-expire | Đồng bộ lịch sử tùy chọn đa thiết bị |
| **Quick Share** | Gửi đơn/đa tệp & ảnh mã hóa streaming tới thiết bị chọn lọc, progress & cancel | Nhận tệp nhanh không cần tài khoản qua QR |
| **Quản lý thiết bị** | Pairing (QR/Code), Danh sách, Đổi tên, Online/Last Active, Thu hồi từng thiết bị | Quản trị tổ chức, Enterprise Policies |
| **Bảo mật & Riêng tư** | E2EE, Key Rotation khi thu hồi, OS Secret Store, App Exclusion, OS Sensitive Flags, Auto-clear, PIN/Biometric | Hardware Security Keys (FIDO2) nâng cao |
| **Nâng cao** | Không có | Smart Clipboard (OCR, Formatter, AI user-triggered), Browser Extension, Shared Workspaces & Audit Logs |

---

## DELIVERABLE 8: PLATFORM COMPATIBILITY MATRIX

| Khả năng (Capability) | Windows (10/11 x64/ARM64) | macOS (13+ Apple Silicon/Intel) | Android (10+ / API 29–35+) | iOS (17+ — Giai đoạn tương lai) |
|---|---|---|---|---|
| **Giám sát Clipboard nền** | **Hỗ trợ đầy đủ:** Win32 `AddClipboardFormatListener` (`WM_CLIPBOARDUPDATE`). | **Hỗ trợ (Polling):** `NSPasteboard.general.changeCount` chu kỳ ngắn (250–300ms) trên main/dedicated queue. | **Hạn chế bởi OS:** Android 10+ chặn đọc clipboard ở nền. **Không lách luật** (không Shizuku/READ_LOGS/overlay). Dùng Share Sheet, Quick Settings Tile, nút Sync trong app. | **Bị OS cấm hoàn toàn** ở nền. Không hứa hẹn auto-sync nền. Dùng Share Extension, Shortcuts/App Intents, `UIPasteControl`. |
| **Đọc/Ghi Clipboard** | Text (`CF_UNICODETEXT`), Image (`CF_DIB`/`PNG`), File paths (`CF_HDROP`). | Text (`NSPasteboardTypeString`), Image (`PNG`/`TIFF`), File URLs. | Đọc khi foreground hoặc qua `ACTION_SEND`/`SEND_MULTIPLE`/`PROCESS_TEXT`. Ghi `ClipboardManager.setPrimaryClip` khi app có quyền/foreground hoặc người dùng bấm nhận. | Đọc qua `UIPasteControl` (không hiện banner hỏi quyền) hoặc khi app ở foreground. Ghi `UIPasteboard.general` khi foreground/Shortcuts. |
| **Chạy nền (Background)** | Tiến trình nền + System Tray. | Menu Bar Accessory App (`LSUIElement = true`). | Foreground Service tuân thủ Android 14+ (`dataSync` hoặc `connectedDevice` tùy ngữ cảnh sử dụng hợp lệ) + WorkManager; tôn trọng Doze mode & FCM wakeup. | Không giữ kết nối WebSocket liên tục ở nền. Đánh thức qua **APNs** + `NotificationServiceExtension` + `BGAppRefreshTask`. |
| **Tự khởi động (Autostart)** | Registry `HKCU\...\Run` hoặc MSIX StartupTask. | `SMAppService.mainApp.register()` (ServiceManagement framework). | `BOOT_COMPLETED` (tùy chọn người dùng bật, khởi chạy dịch vụ khi hợp lệ). | Không hỗ trợ autostart hệ thống. |
| **Lọc nội dung nhạy cảm** | Kiểm tra `GetForegroundWindow` + process name + định dạng `CanIncludeInClipboardHistory` / `ExcludeClipboardContentFromMonitorProcessing`. | Kiểm tra `NSWorkspace.shared.frontmostApplication` + `org.nspasteboard.ConcealedType` / `TransientType` / `AutoGeneratedType`. | Kiểm tra `ClipDescription.extras` có cờ `EXTRA_IS_SENSITIVE` (Android 13+/API 33+). | Kiểm tra `UIPasteboard` localOnly/expiration khi ghi; không đọc nền tự động. |
| **Kho lưu bí mật (Secure Storage)** | Windows Credential Manager / DPAPI (`CryptProtectData`). | macOS Keychain Services (`SecItemAdd` với `kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly`). | Android Keystore System (Hardware-backed AES-GCM / StrongBox nếu có) + EncryptedSharedPreferences/Key-wrapping. | iOS Keychain Services + Secure Enclave + `LocalAuthentication` (Face ID/Touch ID). |
| **Khám phá mạng LAN (Hậu MVP)** | mDNS / DNS-SD (`DnsServiceBrowse` hoặc thư viện Rust mDNS). | Bonjour (`NWBrowser` / `NWListener`). | Android `NsdManager` (yêu cầu `CHANGE_WIFI_MULTICAST_STATE` khi quét). | Bonjour (`NSLocalNetworkUsageDescription` + Multicast Entitlement từ Apple). |
| **Đóng gói & Ký số** | `.msi` (WiX v4) hoặc `.msix`, ký bằng Azure Trusted Signing / EV Code Signing. | Universal `.dmg` / `.pkg`, ký Developer ID Application + Apple Notarization (`notarytool`). | Android App Bundle (`.aab`) bật R8/ProGuard, ký qua Google Play App Signing. | `.ipa` qua Xcode Cloud/GitHub Actions macOS, TestFlight & Apple App Store. |
| **Cập nhật tự động** | Tauri Updater / Velopack / Microsoft Store (ký chữ ký số Ed25519). | Sparkle / Tauri Updater (ký Ed25519 + notarized). | Google Play Store. | Apple App Store. |

---

## DELIVERABLE 10: MVP USER STORIES

### Epic 1: Tài khoản, Ghép đôi & Quản lý thiết bị
- **US-01 (Đăng ký & Khởi tạo khóa):** Là người dùng mới, tôi muốn tạo tài khoản và thiết lập Master Passphrase (hoặc Recovery Key) để toàn bộ dữ liệu clipboard của tôi được mã hóa đầu cuối ngay từ thiết bị đầu tiên.
  - *Acceptance Criteria:* Mật khẩu đăng nhập và khóa mã hóa dữ liệu được tách biệt; hệ thống tạo Recovery Kit (24 từ hoặc mã 128-bit) và bắt buộc người dùng xác nhận đã lưu; không gửi khóa giải mã lên server.
- **US-02 (Ghép đôi thiết bị an toàn):** Là người dùng đã có thiết bị A (Desktop), tôi muốn ghép đôi thiết bị B (Desktop/Android) bằng cách quét mã QR hoặc nhập mã 6 ký tự kèm xác nhận trên thiết bị A để thiết bị B tham gia mạng thiết bị của tôi.
  - *Acceptance Criteria:* Mã pairing hết hạn sau 120 giây và dùng 1 lần; thiết bị A xác minh mã đối chiếu (SAS) trước khi bọc (wrap) Account Sync Key gửi cho thiết bị B; thiết bị B xuất hiện trong danh sách thiết bị sau < 3 giây.
- **US-03 (Quản lý & Thu hồi thiết bị):** Là người dùng, tôi muốn xem danh sách thiết bị (tên, OS, trạng thái online, lần hoạt động cuối), đổi tên thiết bị, và thu hồi ngay một thiết bị bị mất.
  - *Acceptance Criteria:* Sau khi bấm Revoke, kết nối WebSocket của thiết bị bị thu hồi bị server đóng trong < 2 giây; refresh token bị hủy; thiết bị còn lại tự động xoay vòng Sync Key phiên bản mới để thiết bị bị thu hồi không giải mã được gói tin tương lai.

### Epic 2: Đồng bộ Clipboard Đa thiết bị (Universal Clipboard)
- **US-04 (Đồng bộ tự động Desktop ↔ Desktop):** Là người dùng làm việc trên Windows và macOS, khi tôi copy văn bản hoặc ảnh chụp màn hình trên máy này, nội dung xuất hiện trên clipboard máy kia trong < 1 giây mà không gây vòng lặp.
  - *Acceptance Criteria:* Hỗ trợ UTF-8 (kể cả tiếng Việt/emoji) và ảnh PNG/JPEG; copy cùng nội dung 2 lần không tạo bản tin thừa; ghi clipboard từ xa không kích hoạt gửi ngược lại.
- **US-05 (Chia sẻ & Nhận trên Android chuẩn Play Store):** Là người dùng Android, tôi muốn chia sẻ văn bản/ảnh/tệp từ bất kỳ ứng dụng nào qua Android Share Sheet hoặc nút "Send Clipboard" trong app, và nhận clipboard từ máy tính qua thông báo/giao diện app.
  - *Acceptance Criteria:* Không yêu cầu quyền `READ_LOGS`, `SYSTEM_ALERT_WINDOW`, Shizuku hay ADB; hoạt động ổn định trên Android 10–15.
- **US-06 (Tạm dừng & Điều khiển chiều đồng bộ):** Là người dùng, tôi muốn tạm dừng đồng bộ nhanh từ System Tray/Menu Bar hoặc đặt chế độ chỉ gửi / chỉ nhận trên từng thiết bị.
  - *Acceptance Criteria:* Khi Pause, clipboard mới vẫn có thể lưu vào lịch sử cục bộ (tùy chọn) nhưng tuyệt đối không gửi qua mạng; icon tray đổi trạng thái rõ ràng.

### Epic 3: Lịch sử Clipboard Cục bộ (Local-First History)
- **US-07 (Xem, Tìm kiếm & Dán lại lịch sử):** Là người dùng, tôi muốn mở nhanh cửa sổ lịch sử bằng phím tắt toàn cục (ví dụ `Ctrl+Shift+V` / `Cmd+Shift+V`), tìm kiếm theo từ khóa và chọn 1 mục để dán lại.
  - *Acceptance Criteria:* Tìm kiếm FTS5 trả kết quả < 50ms trên 10,000 mục; database được mã hóa trên ổ đĩa bằng SQLCipher.
- **US-08 (Tổ chức & Dọn dẹp lịch sử):** Là người dùng, tôi muốn Pin mục quan trọng, đánh dấu Favorite, gắn Category/Tag, xóa 1 mục, xóa hàng loạt và đặt thời gian tự động xóa mục cũ (trừ mục đã Pin).
  - *Acceptance Criteria:* Tự động dọn dẹp chạy định kỳ không xóa mục đã Pin; xóa hàng loạt xóa cả tệp ảnh thumbnail liên quan trên đĩa.

### Epic 4: Encrypted Quick Share
- **US-09 (Gửi & Nhận tệp mã hóa dạng Streaming):** Là người dùng, tôi muốn kéo-thả nhiều tệp (PDF, DOCX, XLSX, ZIP) chọn thiết bị đích, theo dõi thanh tiến trình và có thể bấm Hủy nếu cần.
  - *Acceptance Criteria:* Hỗ trợ gửi nhiều tệp lên đến giới hạn cấu hình (mặc định 50 MB qua Relay); tệp được mã hóa từng chunk và xác thực toàn vẹn SHA-256; tệp tải về Windows/macOS được gắn cờ Mark-of-the-Web / Quarantine.

### Epic 5: Bảo mật & Quyền riêng tư
- **US-10 (Chặn đồng bộ nội dung nhạy cảm & Auto-clear):** Là người dùng, tôi muốn ứng dụng tự động bỏ qua nội dung copy từ trình quản lý mật khẩu (1Password, Bitwarden, KeePass...) hoặc gắn cờ nhạy cảm của OS, và tùy chọn tự xóa clipboard sau 30–60 giây.
  - *Acceptance Criteria:* Copy từ ứng dụng nằm trong danh sách loại trừ không bị đồng bộ và không lưu vào lịch sử; tính năng khóa PIN/Biometric bảo vệ cửa sổ lịch sử khi bật.

---

## DELIVERABLE 11: SPRINT BREAKDOWN (MVP)

> **Lưu ý về ước lượng:** Không đưa ra cam kết số tuần/tháng cứng khi chưa biết quy mô đội ngũ thực tế. Lộ trình được chia theo **8 Sprint logic (mỗi Sprint giả định chuẩn 2 tuần cho 1 đội ngũ nòng cốt 3–4 kỹ sư: 1 Rust/Core, 1 Desktop/Frontend, 1 Android, 1 Backend/DevOps)**, kèm độ phức tạp và tiêu chí hoàn thành (DoD) rõ ràng.

| Sprint | Mục tiêu chính | Hạng mục công việc | Phụ thuộc | Độ phức tạp |
|---|---|---|---|---|
| **Sprint 0 (Spike & Prototype)** | Kiểm chứng kiến trúc (MTP) trước khi viết code sản phẩm | Dựng Minimum Technical Prototype: Rust core + FFI sang Kotlin + Tauri desktop clipboard hook + Relay stub + Benchmark RAM/latency; chốt Security Spec. | Hoàn tất Phase 2 Design | Medium |
| **Sprint 1 (Foundation & CI/CD)** | Khởi tạo monorepo sạch & hạ tầng CI | Setup monorepo, GitHub Actions (lint, test, SAST, secret scan), PostgreSQL migrations, khung server Go, bộ khung `sync-core` (crypto primitives + test vectors). | Sprint 0 | Medium |
| **Sprint 2 (Auth & Device Pairing)** | Xác thực tài khoản & ghép đôi thiết bị | REST Auth API (Argon2id, JWT/Refresh rotation), Device Registry, giao thức QR/Code Pairing (X25519 key wrap), thu hồi thiết bị & key rotation logic. | Sprint 1 | High |
| **Sprint 3 (Protocol & Relay Server)** | Giao thức truyền tin v1 & WebSocket Relay | Triển khai Protobuf protocol v1 trong `sync-core`, WebSocket Relay Server (stateless + Redis Pub/Sub), ACK/Retry/Replay protection, kết nối lại tự động. | Sprint 2 | High |
| **Sprint 4 (Desktop Clipboard & Sync)** | Đồng bộ tự động Windows & macOS | Tauri v2 tray/menu bar, native clipboard listeners (Win32/AppKit), chống echo/loop, Privacy filter (OS concealed flags + App Exclusion), OS Keychain/DPAPI. | Sprint 3 | High |
| **Sprint 5 (Local History & Desktop UI)** | Lịch sử clipboard cục bộ & UI hoàn chỉnh | `history-store` (SQLCipher + FTS5), phím tắt toàn cục, UI Search/Pin/Favorites/Categories/Auto-expire, PIN/Biometric lock, Auto-clear clipboard. | Sprint 4 | Medium |
| **Sprint 6 (Android Native Client)** | Ứng dụng Android chuẩn Google Play | Kotlin + Jetpack Compose nhúng `sync-core` (UniFFI), Pairing QR scanner, Share Sheet (`SEND`/`SEND_MULTIPLE`), Quick Settings Tile, Android Keystore, lịch sử local. | Sprint 3, 5 | High |
| **Sprint 7 (Encrypted Quick Share)** | Truyền đa tệp streaming & tiến trình | Chunked encrypted streaming upload/download (ephemeral blob store), thanh tiến trình, hủy truyền (Cancel), kiểm tra loại tệp & gắn MotW/Quarantine. | Sprint 4, 6 | High |
| **Sprint 8 (Hardening, Signing & Release)** | Kiểm thử toàn diện, ký số & phát hành | Pentest/Security review nội bộ, Load test Relay, Code signing (Win/macOS Notarization), Google Play Internal Track (`.aab`), Docker self-hosted docs & release. | Sprint 7 | High |
