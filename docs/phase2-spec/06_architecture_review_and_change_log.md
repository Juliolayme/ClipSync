# PHẦN 6: ARCHITECTURE CONSISTENCY REVIEW, CROSS-DOCUMENT MATRIX & CHANGE LOG (PHASE 2.1)

> **Vai trò thực hiện:** Independent Principal Software Architect & Product Security Reviewer  
> **Phạm vi rà soát:** Toàn bộ 5 tài liệu thiết kế Phase 2 (`01` → `05` v1) và hiệu chỉnh đồng bộ thành phiên bản `v2` (`01_prd_and_mvp_plan_v2.md` → `05_cicd_testing_release_and_prototype_v2.md`).  
> **Trạng thái:** Design-Only Review — Không tạo/sửa mã nguồn ứng dụng; chưa có hạng mục nào được triển khai hay kiểm thử thực tế.

---

## 1. CROSS-DOCUMENT CONSISTENCY CHECK MATRIX

Ma trận dưới đây đối chiếu từng yêu cầu cốt lõi xuyên suốt cả 5 tài liệu `v2` để xác nhận không còn mâu thuẫn hoặc lỗ hổng liên kết:

| Yêu cầu cốt lõi | Doc 1 (PRD / Matrix / Stories) | Doc 2 (SAD / ADRs) | Doc 3 (Security / Protocol v1) | Doc 4 (DB Schema / API) | Doc 5 (CI/CD / Test / MTP) | Trạng thái sau v2 |
|---|---|---|---|---|---|---|
| **Authenticated Secure Pairing (3-DH + SAS)** | FR-D2, US-02 | ADR-006 | Mục 4.2 (X25519 3-DH + Transcript `T` + HKDF → SAS & `WrapKey`), TV-01 | `pairing_requests` (`eph_pub_*` + sig), `/api/v1/pairing/*` | Unit/Vector `TV-01`, MTP Gate 1 & 2 | **CONSISTENT** |
| **Device Revocation & Key Rotation** | FR-D4, US-03 | ADR-006 | Mục 4.3 (Tách 5 tầng + `ROTATION_PENDING` state machine), `KeyRotationNotice`, `ACK_KEY_ROTATION_REQUIRED` | `users.rotation_state`, `devices.status`, `device_key_envelopes`, `/api/v1/devices/{id}/revoke`, `/api/v1/keys/rotate` | Integration test `ROTATION_PENDING`, MTP Gate 5 | **CONSISTENT** |
| **Android 14/15 Compliant UX (Pending-Receive)** | FR-A2, Platform Matrix, US-05 | SAD Diagram, ADR-004 | Mục 5.3 Sequence Diagram (FCM wake → WorkManager → `is_pending=1` → User Copy) | `pending_envelopes`, `clipboard_items.is_pending`, `/api/v1/sync/pending` | Android 14/15 Doze Test, MTP Gate 4 | **CONSISTENT** |
| **Authoritative Crypto (Keys, AAD, Ed25519, Nonce)** | FR-E1, US-04 | ADR-001, ADR-006, ADR-008 | Mục 4.1 (7+ khóa chuẩn), Mục 4.4 (`MEK`, exact `header_bytes` AAD, Ed25519 bắt buộc mọi envelope), `TV-02` | `identity_pub_key`, `key_exchange_pub` (CHECK 32B), `sender_signature` (64B) | Cross-OS Golden Vectors (`TV-01..06`), MTP Gate 1 | **CONSISTENT** |
| **Complete Protobuf Protocol (`SyncProto v1`)** | FR-A1..A5 | ADR-008 | Mục 5.2 định nghĩa đủ 100% message (`ClientHello`, `ServerHello`, `Ping`, `Pong`, `Presence`, `EncryptedEnvelope`, `Ack`, `Cancel`, `FileManifest`, `TransferStatus`, `KeyRotationNotice`, `RelayFrame`) | `WS /api/v1/relay/ws` (nhất quán path giữa Doc 3 & Doc 4) | `buf lint`/`buf breaking`, `TV-06` Rust↔Go, MTP Gate 5 | **CONSISTENT** |
| **Server Database (PostgreSQL 16+ Only)** | Mục 1.3 MVP Scope | SAD Diagram, ADR-003 | Mục 4.3 optimistic lock `expected_epoch` | Mục 6.1 PostgreSQL 16+ DDL thuần chuẩn (`UUID`, `TIMESTAMPTZ`, `INET`, `BYTEA`, `CHECK`) | Testcontainers `postgres:16-alpine`, Docker Compose, MTP Gate 5 | **CONSISTENT** |
| **Local History & Full FTS5 Search (Text/File/Tag)** | FR-B1..B4, US-07 | ADR-007 | Mục 4.5 (SQLCipher 4 + `DB_KEY` trong OS Secret Store) | Mục 6.2 `clipboard_items` (`file_names`, `tags_text`) + FTS5 + đủ triggers `INSERT`/`UPDATE`/`DELETE` trên `clipboard_items` và `item_tags` | FTS5 20k-record benchmark (<50ms), MTP Gate 1 | **CONSISTENT** |
| **Quick Share Streaming Security** | FR-C1..C3, US-08 | ADR-005 | Mục 4.6 (`file_id`, per-file `FEK`, per-chunk `CEK_i`, canonical 45B `chunk_aad`, SHA-256, MotW/Quarantine), `FileManifest`, `TransferStatusFrame` | `ephemeral_transfers`, `_recipients`, `_files`, `_chunks` (`retry_count`, `cipher_sha256`), `/api/v1/transfers/*` + Auth Matrix | 100 MiB streaming test (<32 MB RAM peak), Cancel cleanup, MTP Gate 6 | **CONSISTENT** |
| **Clean-Room Boundary & Legal Flags** | Mục đầu Doc 1 (Legal Review Flags) | Doc 2 không phụ thuộc mã GPL | Doc 3 chuẩn IETF/NIST độc lập | Doc 4 schema/API độc lập | Doc 5 SCA/SBOM/License audit | **CONSISTENT** |

---

## 2. CHANGE LOG CHI TIẾT (V1 → V2)

### 2.1 Những gì đã thay đổi & Lý do (What Changed & Why)

1. **Sửa lỗi thiết kế SAS trong Secure Pairing (Critical Issue A — Doc 1, 2, 3, 4):**
   - *Vấn đề ở v1:* SAS được dẫn xuất chỉ từ khóa công khai + nonce công khai (`HKDF(IK_pub_A || IK_pub_B || pairing_nonce)`), không gắn kết với X25519 shared secret và không định nghĩa rõ vòng đời khóa tạm hay giới hạn forward secrecy.
   - *Thay đổi ở v2:* Thiết kế lại hoàn chỉnh bằng **Authenticated X25519 3-DH** (`eph_A/eph_B` + `KX_A/KX_B`), ràng buộc toàn bộ **Canonical Transcript Hash `T`** vào `HKDF-Extract` để dẫn xuất đồng thời cả **SAS 6 chữ số** lẫn **`WrapKey`**, bổ sung cột `eph_pub_approver`/`eph_pub_requester` và chữ ký vào bảng `pairing_requests`, đồng thời nêu rõ quy tắc zeroize khóa tạm và giới hạn forward secrecy của `SEK_e`.
2. **Tách bạch 5 tầng Thu hồi Thiết bị & Thêm máy trạng thái `ROTATION_PENDING` (Critical Issue B — Doc 1, 2, 3, 4):**
   - *Vấn đề ở v1:* Diễn đạt có thể gây hiểu nhầm rằng ngắt kết nối WebSocket là đã thu hồi mật mã xong; chưa định nghĩa xử lý khi toàn bộ thiết bị tin cậy còn lại đều đang offline.
   - *Thay đổi ở v2:* Tách tường minh 5 tầng (Session Revocation → WS Disconnect → Cryptographic Key Rotation → Future-Message Exclusion → giới hạn Historical Data), bổ sung cột `users.rotation_state` (`CLEAN` | `ROTATION_PENDING`) và quy tắc Relay Server từ chối mọi `EncryptedEnvelope` ở `key_epoch` cũ (`ACK_KEY_ROTATION_REQUIRED`) cho đến khi thiết bị `ACTIVE` đầu tiên online hoàn tất xoay khóa.
3. **Thiết kế lại hoàn toàn Luồng Android cho Android 14/15+ (Critical Issue C — Doc 1, 2, 3, 4, 5):**
   - *Vấn đề ở v1:* Vẫn dựa vào Foreground Service chạy nền liên tục (`BOOT_COMPLETED`) và mô tả mơ hồ về việc nhận clipboard nền trên Android.
   - *Thay đổi ở v2:* Chuyển sang **Pending-Receive Flow** (FCM wake → `WorkManager` kéo `pending_envelopes` → giải mã lưu `is_pending = 1` trong SQLCipher → Local Notification → người dùng mở app bấm Copy/Paste). Loại bỏ hoàn toàn WebSocket nền vĩnh viễn và `BOOT_COMPLETED` FGS; chỉ dùng FGS ngắn hạn khi đang truyền tệp Quick Share chủ động.
4. **Chuẩn hóa một nguồn chân lý duy nhất cho Mật mã (Critical Issue D — Doc 3):**
   - *Vấn đề ở v1:* Thiếu `FEK` vs `CEK_i`, chưa chốt bắt buộc ký Ed25519 cho mọi gói tin hay chỉ control message, chưa định nghĩa byte-level exact signature transcript.
   - *Thay đổi ở v2:* Lập bảng phân cấp khóa duy nhất (10 khóa chuẩn), chốt **bắt buộc ký Ed25519 cho MỌI `EncryptedEnvelope`**, định nghĩa chính xác `sig_input`, quy tắc **Verify-Before-Decrypt** trên exact raw `header_bytes`, và dẫn xuất khóa riêng cho từng bản tin (`MEK`) và từng chunk (`CEK_i`) để loại bỏ rủi ro lặp nonce AES-GCM.
5. **Hoàn thiện 100% Schema Protobuf v3 (Critical Issue E — Doc 3):**
   - *Vấn đề ở v1:* `RelayFrame` tham chiếu tới `ClientHello`, `ServerHello`, `PingFrame`, `PongFrame`, `PresenceUpdate` nhưng chưa định nghĩa message cho các kiểu này; thiếu `FileManifest`, `TransferStatusFrame`, `KeyRotationNotice`.
   - *Thay đổi ở v2:* Định nghĩa đầy đủ mọi enum và message trong `SyncProto v1` (không còn bất kỳ kiểu nào chưa khai báo), kèm quy tắc canonical parsing và giới hạn kích thước khung.
6. **Khắc phục mâu thuẫn Database, FTS5 Triggers & API Paths (Critical Issue F — Doc 2, 4):**
   - *Vấn đề ở v1:* Giả định 1 DDL PostgreSQL (`UUID`, `TIMESTAMPTZ`, `INET`, `BYTEA`) chạy được trên SQLite server; FTS5 thiếu triggers `INSERT`/`UPDATE`/`DELETE` và không tìm được theo filename/tags; Doc 3 ghi `/v1/relay/ws` còn Doc 4 ghi `/api/v1/relay/ws`; thiếu bảng recipients/files/chunks cho Quick Share và thiếu ma trận ủy quyền chi tiết.
   - *Thay đổi ở v2:* Chốt **PostgreSQL 16+ duy nhất** cho MVP Server DB; bổ sung đủ triggers FTS5 cho `text_content`, `file_names`, `tags_text` trên cả `clipboard_items` và `item_tags`; bổ sung 4 bảng Quick Share (`ephemeral_transfers`, `_recipients`, `_files`, `_chunks`) + `pending_envelopes`; thống nhất 100% đường dẫn `/api/v1/*` và lập Ma trận Ủy quyền tường minh cho mọi endpoint.
7. **Hoàn thiện Đặc tả Bảo mật Quick Share Streaming (Critical Issue G — Doc 3, 4):**
   - *Thay đổi ở v2:* Bổ sung `file_id` riêng từng tệp, `FEK` riêng từng tệp, `CEK_i` riêng từng chunk, `chunk_aad` cố định 45 bytes, kiểm tra `X-Chunk-SHA256` & idempotency khi retry, kiểm tra ủy quyền tải & hủy theo từng recipient, và dọn dẹp storage tức thời + background sweeper.
8. **Nâng cấp MTP thành 6 Cổng Kiểm chứng Độc lập (MTP Improvement — Doc 5):**
   - *Vấn đề ở v1:* MTP gộp chung nhiều thành phần nên khó cô lập nguyên nhân nếu thất bại.
   - *Thay đổi ở v2:* Tách thành **6 Gate độc lập** (Gate 1: Rust Crypto & FTS5 → Gate 2: UniFFI Kotlin → Gate 3: Tauri Desktop → Gate 4: Android 14/15 UX → Gate 5: Go Relay + PG16 → Gate 6: Streaming 100 MiB Benchmark) kèm môi trường kiểm thử và tiêu chí Go/No-Go cụ thể.

---

### 2.2 Quyết định được Giữ lại (Retained Decisions)
- **Kiến trúc Option A** (Rust `sync-core` + Tauri v2 Desktop + Native Kotlin Android + Go Backend + tương lai Native Swift iOS) — giữ nguyên vì vẫn tối ưu nhất cho tính nhất quán mật mã và khả năng tuân thủ store, nhưng ràng buộc chặt với 6 cổng MTP trước khi triển khai chính thức.
- **Relay-First cho MVP, trừu tượng hóa `TransportProvider` cho LAN Direct ở hậu MVP** — giữ nguyên để tránh độ phức tạp NAT/WebRTC trong phát hành đầu tiên.
- **Local-First History bằng SQLCipher 4 + OS Secret Store bắt buộc** — giữ nguyên và bổ sung đầy đủ FTS5 triggers.
- **Protobuf v3 (`SyncProto v1`)** — giữ nguyên và hoàn thiện 100% định nghĩa kiểu.

### 2.3 Quyết định bị Loại bỏ (Rejected Decisions)
- **Loại bỏ** cách dẫn xuất SAS chỉ từ khóa công khai + nonce công khai (không có X25519 shared secret).
- **Loại bỏ** hỗ trợ song song SQLite cho Server ở MVP bằng chung 1 DDL PostgreSQL.
- **Loại bỏ** kỳ vọng giữ WebSocket nền vĩnh viễn và khởi chạy Foreground Service từ `BOOT_COMPLETED` trên Android 14/15+.
- **Loại bỏ** tùy chọn chỉ ký Ed25519 trên bản tin điều khiển (chuyển sang bắt buộc ký mọi `EncryptedEnvelope`).
- **Loại bỏ** thiết kế dùng 1 `FileKey` mã hóa trực tiếp mọi chunk mà không có dẫn xuất khóa theo chunk (`CEK_i`).
- **Loại bỏ** mô hình MTP gộp 1 khối; thay bằng 6 Gate độc lập.

---

### 2.4 Hạng mục Vẫn cần Xác minh Thực nghiệm (Items Still Needing Verification)
1. **Hiệu năng RAM nền của Tauri v2** khi hủy/tạo lại WebView nhiều lần trên Windows 11 và macOS (xác minh tại **MTP Gate 3**).
2. **Độ ổn định & dung lượng ABI của UniFFI** khi tích hợp Rust `sync-core` + SQLCipher vào Android `.aar` (xác minh tại **MTP Gate 2**).
3. **Độ trễ thực tế của FCM High-Priority Wake + `WorkManager`** trên các hãng điện thoại Android có quản lý pin gắt (Samsung, Xiaomi, Pixel) ở chế độ Doze (xác minh tại **MTP Gate 4**).
4. **Đỉnh RAM khi streaming tệp 100 MiB** trên thiết bị Android RAM ≤ 6 GB (xác minh tại **MTP Gate 6**).
5. **Khả năng chịu tải 5,000 WebSocket đồng thời** trên máy 2 vCPU / 2 GB RAM với Go Relay + PostgreSQL 16 (xác minh tại **MTP Gate 5**).

### 2.5 Hạng mục Cần Kiểm toán Bảo mật Độc lập hoặc Tư vấn Pháp lý
- **Independent Security Review bắt buộc:**
  1. Kiểm toán giao thức Pairing 3-DH + Transcript Binding + SAS.
  2. Kiểm toán máy trạng thái `ROTATION_PENDING` & xử lý concurrent key rotation (`409 Conflict`).
  3. Kiểm toán triển khai `sync-crypto` (zeroize, constant-time, ZSTD decompression bomb guard, fuzzing Protobuf).
  4. Kiểm toán cơ chế lưu khóa OS Secret Store (DPAPI/Keychain/Android Keystore) và biên FFI.
  5. Kiểm toán phân quyền REST/WS và chống rò rỉ dữ liệu ở `ephemeral_transfers` / `pending_envelopes`.
- **Professional Legal Review bắt buộc:**
  1. Quy trình Clean-Room (tách biệt đội ngũ/tài liệu) đảm bảo quyền sở hữu trí tuệ sạch cho mã nguồn thương mại.
  2. Rà soát giấy phép toàn bộ thư viện bên thứ ba (Rust, Go, npm, Kotlin/Android) cho sản phẩm thương mại mã nguồn đóng.
  3. Tuân thủ quy định xuất khẩu mật mã (BIS/EAR, App Store Connect, Google Play) và quy định dữ liệu cá nhân (GDPR/CCPA/PDPA).
  4. Rà soát chính sách Google Play hiện hành cho quyền `POST_NOTIFICATIONS`, `FOREGROUND_SERVICE_DATA_SYNC` (ngắn hạn khi truyền tệp) và mục khai báo Data Safety.

---

## 3. DANH SÁCH CÁC VẤN ĐỀ CHẶN (BLOCKING ISSUES) PHẢI GIẢI QUYẾT TRƯỚC KHI BẮT ĐẦU VIẾT CODE

Không được bắt đầu viết mã nguồn ứng dụng sản phẩm (Sprint 1) cho đến khi **7 vấn đề chặn** sau được chốt dứt điểm:

1. **[BLOCKER-1 — Pháp lý & Clean-Room Sign-off]:** Chưa có xác nhận chính thức từ bộ phận/luật sư pháp lý về quy trình Clean-Room (đặc biệt nếu thành viên đã đọc mã nguồn GPL trước đó có tham gia đội ngũ lập trình hay không) và phạm vi cấp phép thương mại.
2. **[BLOCKER-2 — Chốt hoàn toàn kết quả 6 cổng MTP (Sprint 0)]:** Toàn bộ chỉ số RAM nền Tauri (Gate 3), kích thước/độ ổn định UniFFI (Gate 2), Android 14/15 FCM Pending-Receive (Gate 4), Go Relay 5,000 WS (Gate 5) và Streaming 100 MiB < 32 MB RAM (Gate 6) hiện mới là giả thuyết thiết kế — bắt buộc phải có kết quả đo đạt chuẩn **GO** trước khi chốt stack chính thức.
3. **[BLOCKER-3 — Security Review Thiết kế Mật mã (Pre-Implementation)]:** Giao thức Pairing 3-DH + SAS, máy trạng thái `ROTATION_PENDING` và `SyncProto v1` cần được chuyên gia bảo mật độc lập duyệt ở cấp đặc tả **trước khi đóng băng Golden Test Vectors (`TV-01` → `TV-06`)**.
4. **[BLOCKER-4 — Chính sách Lưu trữ `pending_envelopes` cho Thiết bị Mobile Offline]:** Cần chốt hạn mức nghiệp vụ cụ thể cho bảng `pending_envelopes` trên Server (tối đa bao nhiêu bản tin chờ / thiết bị, kích thước tối đa mỗi bản tin chờ, và chiến lược FIFO khi đầy) để tránh lạm dụng lưu trữ server khi thiết bị Android tắt nguồn nhiều ngày.
5. **[BLOCKER-5 — Chính sách Xử lý Thiết bị cuối cùng & Account Recovery UX]:** API `POST /api/v1/devices/{id}/revoke` hiện chặn tự thu hồi thiết bị cuối cùng (`target.id != dev`). Cần chốt luồng nghiệp vụ khi người dùng bị mất thiết bị duy nhất (thu hồi từ Web Portal hoặc dùng Recovery Key trên thiết bị mới để vô hiệu hóa toàn bộ thiết bị cũ + khởi tạo `key_epoch` mới).
6. **[BLOCKER-6 — Tài khoản & Hạ tầng Ký số Thương mại]:** Cần đăng ký sẵn **Azure Trusted Signing / EV Code Signing** (Windows), **Apple Developer Program** (macOS Notarization & tương lai iOS), **Google Play Console** và **Firebase (FCM)** trước khi bước vào Sprint 4–6 để không bị tắc nghẽn kiểm thử ký số và push notification thật.
7. **[BLOCKER-7 — Chính sách Kiểm soát Chi phí & Quota Cloud Relay]:** Cần chốt hạn mức gói miễn phí / trả phí (giới hạn `max_inline_bytes`, `max_transfer_bytes`, số phiên truyền đồng thời và giới hạn băng thông tháng) để cấu hình đúng bộ rate limiter và quota trên Go Server ngay từ Sprint 1.
