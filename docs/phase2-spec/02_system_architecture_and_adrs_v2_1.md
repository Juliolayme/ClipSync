# PHẦN 2/5 (V2.1): SYSTEM ARCHITECTURE DOCUMENT (SAD), ARCHITECTURE DECISION RECORDS (ADRs) & PROPOSED REPOSITORY STRUCTURE

> **Phiên bản tài liệu:** `v2.1` (Hiệu chỉnh có mục tiêu từ `v2.0` theo Phase 2.2 Technical Corrections)  
> **Trạng thái:** Design-Only Architecture Specification (Chưa triển khai, chưa kiểm thử; không tuyên bố production-ready trước khi vượt qua 6 cổng MTP).

---

## DELIVERABLE 2: SYSTEM ARCHITECTURE DOCUMENT (SAD)

*(Giữ nguyên phân tích so sánh Options A/B/C và khuyến nghị **Option A: Rust `sync-core` + Tauri v2 Desktop + Native Kotlin/Swift Mobile + Go Backend + PostgreSQL 16+** từ v2.0, cập nhật sơ đồ kiến trúc đồng bộ với Offline Outbox, 4-state Presence, Android 16 UIDT/Expedited WorkManager và Strict Protobuf Validator).*

```mermaid
flowchart TB
    subgraph Clients["Client Applications"]
        subgraph Desktop["Desktop (Windows 10/11 & macOS 13+ - Tauri v2)"]
            D_UI["React + TypeScript UI\n(History, Quick Share, Pairing, 4-State Presence)"]
            D_OS["OS Adapter (Rust)\nWin32/AppKit Clipboard, Privacy Filter, Tray, DPAPI/Keychain"]
            D_Core["sync-core (Rust)\nStrict Proto Validator | Crypto | Offline Outbox (20 items/10MiB/15m)"]
            D_DB[("SQLCipher 4 (PRAGMA foreign_keys=ON)\n+ FTS5 Triggers (text/file/tag+rename)")]
            D_UI <--> D_Core
            D_OS <--> D_Core
            D_Core <--> D_DB
        end

        subgraph Android["Android (Kotlin + Compose - API 29-36 / Android 10-16)"]
            A_UI["Compose UI + Share Sheet + Quick Tile"]
            A_OS["Android Adapter (Kotlin)\nHigh-Priority FCM + Immediate Notification\nExpedited WorkManager | UIDT Jobs | Keystore"]
            A_FFI["UniFFI Bridge (JNI)"]
            A_Core["sync-core (Rust .so per ABI)"]
            A_DB[("SQLCipher 4 (PRAGMA foreign_keys=ON)\n+ FTS5 + Pending Inbox")]
            A_UI <--> A_OS <--> A_FFI <--> A_Core <--> A_DB
        end
    end

    subgraph Backend["Backend Platform (Go - Self-Hosted Docker & Managed Cloud)"]
        GW["Reverse Proxy / LB (TLS 1.3)"]
        Auth["Auth, Pairing & Device Service (/api/v1)\nAtomic Key Rotation + Recovery Blob Tx"]
        Relay["Stateless WebSocket Relay (/api/v1/relay/ws)\nDirectional Frame Authz + 4-State Presence"]
        Transfer["Ephemeral Transfer Service (/api/v1/transfers)\nStrict Chunk Idempotency (409 on Digest Mismatch)"]
        PubSub[("Redis Pub/Sub (Cloud)\nhoặc In-Memory Bus (Single-Node)")]
        PgDB[("PostgreSQL 16+\n(Duy nhất cho MVP)")]
        ObjStore[("S3-Compatible / Local Encrypted Blob Dir\n(Cancel + Restart Sweeper)")]
        Push["Push Gateway (FCM High-Priority Wake / APNs)"]

        GW --> Auth & Relay & Transfer
        Auth --> PgDB
        Relay <--> PubSub
        Relay --> Push
        Transfer --> PgDB & ObjStore
    end

    D_Core <-- "HTTPS / WSS (TLS 1.3 + E2EE + Ed25519)" --> GW
    A_Core <-- "HTTPS / Foreground WSS + FCM Wake" --> GW
```

---

## DELIVERABLE 3: ARCHITECTURE DECISION RECORDS (ADRs — CẬP NHẬT V2.1)

*(Giữ nguyên `ADR-001`, `ADR-002`, `ADR-003`, `ADR-005` từ v2.0; bổ sung hiệu chỉnh trọng yếu vào `ADR-004`, `ADR-006`, `ADR-007`, `ADR-008` và thêm `ADR-009` về iOS Key Storage).*

### ADR-004 (Cập nhật V2.1): Thiết kế Android tuân thủ Android 14, 15 và 16 (API 34–36)
- **Decision:** Mở rộng phạm vi mục tiêu lên **Android 16 (API 36)**. Luồng nhận clipboard từ Desktop dùng **High-Priority FCM (không chứa plaintext)** → **hiển thị ngay thông báo người dùng** (tránh bị FCM deprioritize) + **Expedited `WorkManager`** kéo `pending_envelopes`. Luồng truyền tệp Quick Share chủ động trên Android 14–16 ưu tiên **User-Initiated Data Transfer Jobs (`UIDT`)** thay cho `dataSync` Foreground Service chạy dài (vốn chịu giới hạn 6 giờ/24 giờ và cấm khởi chạy từ `BOOT_COMPLETED`). Trạng thái hiện diện mặc định của Android khi nghỉ là `PUSH_REACHABLE`, không hiển thị như đang online WebSocket liên tục.
- **Alternatives:** Giữ `dataSync` FGS liên tục; gửi silent FCM không hiện thông báo (rủi ro cao bị Google FCM hạ mức ưu tiên xuống normal và delay hàng chục phút).
- **Rationale:** Bám sát hướng dẫn chính thức của Android 14–16 về quản lý pin, FCM priority quota và UIDT.
- **Disadvantages:** Bắt buộc hiển thị thông báo khi có bản tin chờ từ Desktop; cần kiểm thử trên nhiều OEM.
- **Risks:** Biến thể quản lý pin của OEM (Xiaomi/Samsung) vẫn có thể trì hoãn Expedited WorkManager.
- **Validation Experiment:** **MTP Gate 4** trên Android 14, 15 và 16 (API 34, 35, 36).

### ADR-006 (Cập nhật V2.1): Cập nhật Nguyên tử `recovery_blob` khi Xoay khóa & Ngữ cảnh Dẫn xuất `MEK`
- **Decision:** (1) Mọi thiết bị `ACTIVE` đều nhận được `ARK` (bọc cùng `SEK_e` trong gói Pairing đã xác thực SAS) để có thể tạo `updated_recovery_blob` khi thực hiện xoay khóa. Giao dịch `POST /api/v1/keys/rotate` thực thi **nguyên tử** trong 1 PostgreSQL transaction cập nhật đồng thời `current_key_epoch`, `device_key_envelopes`, `recovery_blob`, `recovery_blob_epoch` và `rotation_state = 'CLEAN'`. (2) Dẫn xuất `MEK` ràng buộc đủ 6 tham số ngữ cảnh (`user_id`, `key_epoch`, `sender_device_id`, `message_id`, `content_type`, `protocol_version`). *(Trạng thái: **NEEDS INDEPENDENT REVIEW** trước khi đóng băng).*
- **Alternatives:** Chỉ cập nhật `recovery_blob` bằng 1 API tách rời (rủi ro lệch `recovery_blob_epoch` < `current_key_epoch` khiến người dùng mất dữ liệu sau khi khôi phục).
- **Rationale:** Bảo đảm Recovery Key luôn khôi phục đúng `SEK_e` mới nhất ngay cả sau nhiều lần thu hồi thiết bị.
- **Disadvantages:** Thiết bị `ACTIVE` giữ `ARK` trong OS Secret Store (tăng giá trị mục tiêu nếu thiết bị bị xâm nhập cục bộ, nhưng vốn dĩ thiết bị `ACTIVE` đã có quyền tạo `SEK` mới và đọc toàn bộ dữ liệu hiện tại).
- **Risks:** Lỗi rollback nửa vời nếu không gói trọn trong 1 DB transaction có `SELECT ... FOR UPDATE`.
- **Validation Experiment:** **MTP Gate 1 & Gate 5** — Kiểm thử giả lập lỗi DB giữa chừng trong `/keys/rotate` xác minh toàn bộ trạng thái giữ nguyên không bị lệch epoch.

### ADR-007 (Cập nhật V2.1): SQLCipher 4 với Bắt buộc `PRAGMA foreign_keys = ON` & FTS5 Triggers cho Đổi tên/Xóa Tag
- **Decision:** Mọi kết nối mở SQLCipher trong `sync-storage` **bắt buộc** thực thi `PRAGMA foreign_keys = ON;` ngay khi khởi tạo (có assertion kiểm tra lại giá trị trả về = 1). Bổ sung trigger `AFTER UPDATE OF name ON tags` và kiểm thử đầy đủ `INSERT`, `UPDATE`, `DELETE`, đổi tên tag, xóa tag và xóa hàng loạt.
- **Alternatives:** Quản lý cập nhật FTS5 bằng code ứng dụng (dễ bỏ sót khi thêm thao tác bulk delete).
- **Rationale:** SQLite tắt foreign keys mặc định; không bật cờ này sẽ làm `ON DELETE CASCADE` không chạy và gây rác `item_tags` + lệch chỉ mục FTS5.
- **Disadvantages:** Tăng nhẹ chi phí ghi khi đổi tên 1 tag gắn trên hàng nghìn mục (chấp nhận được với quy mô lịch sử cục bộ).
- **Risks:** Lập trình viên mở kết nối trực tiếp bỏ qua connection factory.
- **Validation Experiment:** **MTP Gate 1** — Unit test tự động cho tất cả 6 thao tác CRUD + rename tag + delete tag + bulk delete.

### ADR-008 (Cập nhật V2.1): Strict Canonical Protobuf Wire Validation & Directional WebSocket Control-Frame Authorization
- **Decision:** Bổ sung tầng **Strict Protobuf Wire-Format Validator** trước khi decode (từ chối duplicate singular fields, duplicate oneof, unknown fields, non-minimal varints, invalid UUID, malformed UTF-8) trên cả Rust và Go, đồng thời áp dụng **Directional Frame Authorization** trên WebSocket Relay (xác thực `actor_device_id` khớp session token và chặn client giả mạo khung server-originated).
- **Alternatives:** Dùng cấu hình decode mặc định của `prost` / `google.golang.org/protobuf` (chấp nhận last-one-wins và bỏ qua unknown fields).
- **Rationale:** Loại bỏ lớp tấn công parser differential giữa Rust và Go khi ký `header_bytes`.
- **Disadvantages:** Cần viết và bảo trì wire-level pre-validator (~200–300 dòng code) kèm negative test vectors.
- **Risks:** Phải cẩn thận khi nâng cấp lên `protocol_version = 2` trong tương lai (validator phải rẽ nhánh theo `protocol_version`).
- **Validation Experiment:** **MTP Gate 1 & Gate 5** — Bộ negative test vectors `TV-07` → `TV-12`.

### ADR-009 (Mới ở V2.1): Chiến lược Lưu trữ Khóa trên iOS (Hậu MVP — Keychain vs Secure Enclave)
- **Decision:** Giữ nguyên giao thức liên nền tảng dùng **Ed25519 / X25519** (không chuyển sang NIST P-256 trên toàn hệ thống). Khi triển khai iOS ở giai đoạn hậu MVP: lưu `IK_priv` (Ed25519), `KX_priv` (X25519), `SEK_e` và `DB_KEY` trong **iOS Keychain Services** (`kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly`) và đánh giá phương án bọc (hardware-backed key wrapping) các khóa này bằng một khóa **NIST P-256 nằm trong Apple Secure Enclave** (qua ECIES). **Tuyệt đối không** tuyên bố lưu trực tiếp khóa Ed25519/X25519 bên trong Secure Enclave. *(Trạng thái: Hậu MVP — **NEEDS INDEPENDENT REVIEW**).*
- **Alternatives:** (1) Đổi toàn bộ giao thức cross-platform sang NIST P-256 để dùng trực tiếp Secure Enclave trên iOS; (2) Chỉ dùng Keychain Services thuần không bọc Secure Enclave P-256.
- **Rationale:** Apple Secure Enclave chỉ hỗ trợ phần cứng cho khóa NIST P-256; việc bọc khóa Curve25519 bằng khóa Secure Enclave P-256 đạt được bảo vệ phần cứng tương đương mà vẫn giữ giao thức `SyncProto v1` đơn giản, thống nhất 1 đường cong duy nhất (Curve25519) cho mọi nền tảng.
- **Disadvantages:** Thêm 1 bước unwrap khi khởi chạy app iOS (và cần xử lý khéo léo quyền truy cập cho iOS Share Extension trong App Group).
- **Risks:** Khóa Secure Enclave có chính sách biometric/passcode có thể chặn hoạt động nền của `NotificationServiceExtension` nếu cấu hình sai `SecAccessControl`.
- **Validation Experiment:** Lập Spike kỹ thuật riêng khi bắt đầu giai đoạn iOS (Milestone 5, ngoài phạm vi MVP).

---

## DELIVERABLE 9: PROPOSED REPOSITORY STRUCTURE

*(Giữ nguyên cấu trúc monorepo từ v2.0; bổ sung rõ module `core/sync-protocol/src/strict_wire.rs`, `server/internal/relay/frame_authz.go`, và `core/test-vectors/negative/` cho `TV-07..TV-12`).*
