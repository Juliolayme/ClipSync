# PHẦN 2/6 (V2.2 — STANDALONE): SYSTEM ARCHITECTURE DOCUMENT (SAD), ARCHITECTURE DECISION RECORDS (ADRs) & PROPOSED REPOSITORY STRUCTURE

> **Phiên bản tài liệu:** `v2.2` (Bản hợp nhất hoàn chỉnh, độc lập — Standalone Engineering Handoff Package)  
> **Trạng thái:** Design-Only Architecture Specification (Chưa triển khai, chưa kiểm thử, không tuyên bố production-ready trước khi vượt qua 6 MTP Gates).

---

## 1. SYSTEM ARCHITECTURE DOCUMENT (SAD)

### 1.1 Đánh giá 3 Phương án Kiến trúc (Options A, B, C)
- **Option A (Khuyến nghị):** Shared Core bằng **Rust** (`sync-core` xuất FFI qua UniFFI) + Desktop **Tauri v2** (Rust + React/TypeScript) + Mobile Native (**Kotlin/Compose** Android, tương lai **Swift/SwiftUI** iOS) + Backend **Go** + **PostgreSQL 16+**.
- **Option B:** Client Native tách biệt hoàn toàn (**C#/WinUI 3** Windows, **Swift/SwiftUI** macOS & iOS, **Kotlin/Compose** Android) + dùng chung đặc tả giao thức/mật mã + Backend **Java Spring Boot**.
- **Option C:** Giao diện đa nền tảng **Flutter** (Desktop + Mobile) + Native Platform Channels cho OS APIs + Shared Core Rust (`flutter_rust_bridge`) + Backend **Go**.

| Tiêu chí | Option A (Rust Core + Tauri v2 + Native Mobile + Go) | Option B (Full Native Clients + Spec + Spring Boot) | Option C (Flutter UI + Channels + Rust Core + Go) |
|---|---|---|---|
| **Nỗ lực ban đầu** | **Trung bình – Cao:** Setup UniFFI + cross-compile, nhưng viết lõi mật mã/giao thức/HLC/SQLCipher đúng **1 lần**. | **Rất cao:** Viết & kiểm thử lại toàn bộ mật mã, Strict Protobuf Validator, HLC, SQLCipher trên **3–4 ngôn ngữ**. | **Trung bình:** Tái sử dụng UI cao, nhưng vẫn phải viết Native cho Win32/AppKit/Android UIDT/iOS Share Extension. |
| **Tái sử dụng mã** | **Rất cao ở tầng lõi (100% crypto/protocol/storage)**; dùng chung UI Desktop Win/macOS; Mobile UI native riêng. | **Thấp:** Chỉ chia sẻ spec & test vectors. | **Cao nhất ở tầng UI**, trừ OS extensions. |
| **Bảo mật** | **Rất cao:** 1 codebase memory-safe (Rust) cho toàn bộ parser nhị phân và mật mã; tránh lệch logic giữa các OS. | **Cao nhưng dễ lệch phiên bản:** Bản vá bảo mật lõi phải làm trên 3–4 codebase. | **Cao** nếu crypto ở Rust; tăng bề mặt cầu nối Dart↔Rust↔Native. |
| **Độ phức tạp Build** | **Trung bình – Cao:** Rust cross-compile (MSVC/macOS/Android NDK) + Node + Go. | **Cao:** 4 toolchain độc lập hoàn toàn. | **Trung bình – Cao:** Flutter + Rust FFI + Native SDKs. |
| **Tích hợp OS bản địa** | **Rất tốt:** Desktop gọi thẳng Win32/AppKit từ Rust; Mobile 100% Native Kotlin/Swift (tối ưu cho Android 10–16 UIDT & iOS Extensions). | **Tốt nhất:** 100% native từ UI tới hệ thống. | **Khá:** Phụ thuộc plugin cộng đồng cho Desktop Tray; iOS Share Extension vẫn phải viết Swift riêng. |
| **Nguồn nhân lực** | **Trung bình:** Rust/Go ít đại trà hơn Java/JS, nhưng React/TS, Kotlin, Swift dễ tuyển. | **Cần đội ngũ lớn hơn:** 4 chuyên môn riêng biệt. | **Trung bình:** Khó tuyển kỹ sư giỏi đồng thời Flutter Desktop + Rust FFI. |
| **Chi phí bảo trì dài hạn** | **Thấp – Trung bình:** Nâng cấp giao thức, LAN transport hay Workspace E2EE chỉ sửa 1 chỗ trong `sync-core`. | **Rất cao:** Mọi tính năng lõi nhân 3–4 lần chi phí dev/QA. | **Trung bình:** Phụ thuộc chu kỳ breaking change của Flutter Desktop plugins. |
| **Hiệu năng & Tài nguyên** | *Chưa khẳng định — Bắt buộc đo tại MTP Gates 1–6.* | *Chưa đo.* | *Chưa đo.* |
| **Khả năng mở rộng** | **Rất cao:** `sync-core` xuất `XCFramework` cho iOS App + Share Extension; cắm `LanDirectTransport` vào `TransportProvider`. | **Trung bình:** Nhân bản tính năng mới trên 4 nền tảng. | **Cao cho Mobile**, **Trung bình cho Desktop/iOS Extension**. |

### 1.2 Kiến trúc Đóng băng cho MVP (**Option A**)
Giữ nguyên **Option A** nhằm đảm bảo 1 nguồn chân lý duy nhất cho mật mã, Strict Protobuf Validator, HLC và SQLCipher FTS5, đồng thời giữ lớp tích hợp OS hoàn toàn Native trên Android (UIDT/FCM/Keystore) và iOS tương lai. Không bổ sung thêm hạ tầng, framework hay cơ sở dữ liệu phụ ngoài PostgreSQL 16+, Redis (Cloud Pub/Sub), và Object Storage (S3-compatible / Local FS).

### 1.3 Sơ đồ Kiến trúc Hệ thống Tổng thể (V2.2)

```mermaid
flowchart TB
    subgraph Clients["Client Applications"]
        subgraph Desktop["Desktop (Windows 10/11 & macOS 13+ - Tauri v2)"]
            D_UI["React + TypeScript UI\n(History, Quick Share, Pairing, 4-State Presence)"]
            D_OS["OS Adapter (Rust)\nWin32/AppKit Clipboard, Privacy Filter, Tray, DPAPI/Keychain"]
            D_Core["sync-core (Rust)\nStrict Protobuf | Crypto | HLC Offline Outbox (20/10MiB/15m)"]
            D_DB[("SQLCipher 4 (PRAGMA foreign_keys=ON)\n+ FTS5 Triggers (text/file/tag+rename)")]
            D_UI <--> D_Core
            D_OS <--> D_Core
            D_Core <--> D_DB
        end

        subgraph Android["Android (Kotlin + Compose - API 29-36 / Android 10-16)"]
            A_UI["Compose UI + Share Sheet + Quick Tile + Pending Inbox"]
            A_OS["Android Adapter (Kotlin)\nPOST_NOTIFICATIONS State | FCM + Immediate Notif / Fallback\nExpedited WorkManager | UIDT (API 34-36) / Short FGS (API 29-33)"]
            A_FFI["UniFFI Bridge (JNI)"]
            A_Core["sync-core (Rust .so per ABI)"]
            A_DB[("SQLCipher 4 (PRAGMA foreign_keys=ON)\n+ FTS5 + Pending Inbox")]
            A_UI <--> A_OS <--> A_FFI <--> A_Core <--> A_DB
        end
    end

    subgraph Backend["Backend Platform (Go - Self-Hosted Docker & Managed Cloud)"]
        GW["Reverse Proxy / LB (TLS 1.3)"]
        Auth["Auth (JWT EdDSA), Pairing & Device Service (/api/v1)\nLock Order: users -> devices -> pairing_requests"]
        Relay["Stateless WebSocket Relay (/api/v1/relay/ws)\nStrict Protobuf + Directional Authz + 4-State Presence"]
        Transfer["Ephemeral Transfer Service (/api/v1/transfers)\nStaging-First Chunk Idempotency (409) + 10-State Machine"]
        PubSub[("Redis Pub/Sub (Cloud)\nhoặc In-Memory Bus (Single-Node)")]
        PgDB[("PostgreSQL 16+\n(Duy nhất cho MVP)")]
        ObjStore[("S3-Compatible / Local Encrypted Blob Dir\n(Staging + Immutable Chunks + Sweeper)")]
        Push["Push Gateway (FCM Conditional High-Priority / APNs)"]

        GW --> Auth & Relay & Transfer
        Auth --> PgDB
        Relay <--> PubSub
        Relay --> Push
        Transfer --> PgDB & ObjStore
    end

    D_Core <-- "HTTPS / WSS (TLS 1.3 + E2EE + Ed25519)" --> GW
    A_Core <-- "HTTPS / Foreground WSS + Conditional FCM Wake" --> GW
    D_Core -. "Hậu MVP: Direct LAN (mDNS + QUIC/TLS)" .-> A_Core
```

---

## 2. ARCHITECTURE DECISION RECORDS (ADRs — ĐẦY ĐỦ 10 ADRs STANDALONE)

### ADR-001: Tách Lõi Nghiệp vụ, Mật mã và Lưu trữ Cục bộ vào Shared Core Rust (`sync-core`)
- **Decision:** Tập trung toàn bộ `sync-crypto`, `sync-protocol` (bao gồm Strict Wire-Format Validator), `sync-storage` (SQLCipher + FTS5 + Offline Outbox) và `sync-engine` (HLC + TransportProvider) vào workspace Rust duy nhất, dùng trực tiếp trong Tauri Desktop và xuất qua UniFFI sang Kotlin (Android) và Swift (iOS hậu MVP).
- **Alternatives:** Viết lại logic bằng 3–4 ngôn ngữ native (Option B); Kotlin Multiplatform (KMP); C++ shared core.
- **Rationale:** Đảm bảo 100% đồng nhất mật mã, AAD, Ed25519 transcript, Strict Protobuf parsing và replay protection giữa mọi OS với tính an toàn bộ nhớ của Rust.
- **Disadvantages:** Đòi hỏi kỹ năng Rust và thiết lập CI cross-compile NDK/macOS/Windows.
- **Risks:** Độ phức tạp debug xuyên biên JNI/FFI và dung lượng nhị phân tăng thêm trên Android.
- **Validation Experiment:** **MTP Gate 1** (Rust Crypto + `TV-01..TV-18` + FTS5) và **MTP Gate 2** (UniFFI per-ABI `bundletool` delta vs baseline APK + 1,000-call stress test).

### ADR-002: Chọn Tauri v2 cho Ứng dụng Desktop (Windows & macOS)
- **Decision:** Xây dựng Desktop Client bằng Tauri v2 (Rust backend nhúng trực tiếp `sync-core` + giao diện React/TypeScript), hủy WebView khi người dùng đóng cửa sổ chính về System Tray/Menu Bar để tối ưu RAM nền.
- **Alternatives:** Electron; Native riêng biệt (WinUI 3 + SwiftUI); Flutter Desktop.
- **Rationale:** Tích hợp trực tiếp Rust không cần cầu nối IPC phụ; dùng chung UI hiện đại cho Windows & macOS.
- **Disadvantages:** Khác biệt nhỏ giữa WebView2 (Windows) và WKWebView (macOS).
- **Risks:** Độ ổn định của việc hủy/tạo lại WebView qua nhiều chu kỳ và tích hợp clipboard hook bản địa.
- **Validation Experiment:** **MTP Gate 3** trên Windows 11 (`x64`), macOS Apple Silicon (`arm64`) và Intel macOS (`x86_64`, nếu `BLK-04` giữ Universal Binary).

### ADR-003: Backend bằng Go + PostgreSQL 16+ Duy nhất cho MVP Server Database
- **Decision:** Xây dựng Backend bằng Go (1 binary tĩnh) và chốt **PostgreSQL 16+ là cơ sở dữ liệu máy chủ duy nhất cho MVP** (áp dụng cho cả Cloud và Self-Hosted Docker Compose kèm `postgres:16-alpine`).
- **Alternatives:** Hỗ trợ song song SQLite & PostgreSQL với 2 bộ migration; Java Spring Boot.
- **Rationale:** Loại bỏ lệch DDL (`UUID`, `TIMESTAMPTZ`, `INET`, `BYTEA`, `CHECK`, `SELECT ... FOR UPDATE`), đơn giản hóa khóa đồng thời cho Key Rotation và Chunk Idempotency.
- **Disadvantages:** Triển khai self-hosted yêu cầu chạy kèm container PostgreSQL (không còn 1 file SQLite đơn lẻ).
- **Risks:** Quản lý connection pool và backpressure ở mức kết nối WebSocket cao.
- **Validation Experiment:** **MTP Gate 5** (5,000 WS / 500 msg/s / fan-out 3 / TLS 1.3 / 30 phút + Server Restart Test).

### ADR-004: Kiến trúc Android 10–16 (API 29–36) — Phân nhánh UIDT/FGS & Fallback Quyền Thông báo (Giải quyết GAP 01 & GAP 02)
- **Decision:**
  1. Không giám sát clipboard nền, không giữ WebSocket nền vĩnh viễn, không khởi chạy FGS từ `BOOT_COMPLETED`.
  2. **Nhận clipboard (Desktop → Android):** Khai báo và theo dõi `notification_permission_state` (`POST_NOTIFICATIONS` trên API 33+). Chỉ gửi **High-Priority FCM** (không plaintext) khi quyền là `GRANTED`, và `onMessageReceived()` **lập tức** hiển thị thông báo cho người dùng trước khi chạy **Expedited `WorkManager`** kéo `pending_envelopes`. Khi quyền bị từ chối/tắt, server **ngừng** bắn High-Priority FCM, giữ bản tin mã hóa trong `pending_envelopes` theo quota và cung cấp luồng kéo thủ công **Pending Inbox / Sync Now** trong app.
  3. **Truyền tệp Quick Share:** Phân nhánh theo phiên bản OS: **Android 14–16 (API 34–36)** dùng **User-Initiated Data Transfer Jobs (`UIDT`)**; **Android 10–13 (API 29–33)** dùng `WorkManager` + `setForeground()` (short-lived FGS khởi chạy từ foreground, tự dừng ngay khi xong/hủy).
- **Alternatives:** Dùng `dataSync` FGS cho mọi phiên bản (vi phạm giới hạn 6h/24h Android 15+); dùng UIDT duy nhất (không chạy được trên Android 10–13); gửi silent FCM bỏ qua quyền thông báo (bị FCM deprioritize trong 7 ngày).
- **Rationale:** Tuân thủ đầy đủ tài liệu chính thức Android Developers & Firebase hiện hành trên toàn dải API 29–36.
- **Disadvantages:** Phải duy trì 2 nhánh chiến lược truyền tệp (`Api29To33TransferRunner` vs `Api34PlusUidtRunner`) và UX suy giảm minh bạch khi người dùng tắt thông báo.
- **Risks:** Hành vi quản lý pin gắt của một số OEM vẫn có thể làm chậm `WorkManager` hoặc FCM.
- **Validation Experiment:** **MTP Gate 4** trên Android 10–13 và Android 14/15/16 với đầy đủ 8 kịch bản quyền thông báo, Doze mode và UIDT.

### ADR-005: Kiến trúc Vận chuyển Lai (Relay-First MVP, Sẵn sàng LAN Direct) & Quick Share Staging-First (Giải quyết GAP 03 & GAP 04)
- **Decision:** (1) Trừu tượng hóa `TransportProvider` trong `sync-engine`; MVP chạy `RelayTransport` (WSS TLS 1.3) + `ChunkedTransferClient` (HTTPS). (2) Quick Share áp dụng mô hình **Staging-First Immutable Object Storage**: upload chunk ghi vào khóa staging duy nhất trước, server tự tính SHA-256 độc lập, rồi `INSERT ... ON CONFLICT (file_id, chunk_index) DO NOTHING` trong PostgreSQL để đảm bảo an toàn đồng thời (tuyệt đối không tuyên bố DB transaction làm object storage thành transactional). (3) Tách bạch Transfer Status (10 trạng thái), Recipient Status và Storage Status.
- **Alternatives:** Làm ngay WebRTC P2P + TURN ở MVP; ghi đè trực tiếp 1 object key cố định (gây race condition khi 2 request cùng chunk đến đồng thời).
- **Rationale:** Đảm bảo 100% an toàn đồng thời cho chunk idempotency (`200` vs `409 Conflict`), không bao giờ âm thầm ghi đè chunk đã chấp nhận, và không đánh dấu sai phiên tải thành công là `CANCELLED`.
- **Disadvantages:** Có thể sinh staging blob mồ côi nếu server crash trước khi ghi DB (xử lý bằng background Orphan Blob Sweeper theo grace window).
- **Risks:** Chi phí băng thông Cloud Relay và tốc độ quét dọn dẹp storage.
- **Validation Experiment:** **MTP Gate 6** (100 MiB streaming, 2 concurrent PUTs cùng chunk, server restart & storage failure cleanup).

### ADR-006: Phân cấp Khóa, Khóa Đồng thời Pairing/Rotation & Ranh giới Đe dọa của `ARK` (Giải quyết GAP 07)
- **Decision:**
  1. Mọi thao tác xoay khóa (`/api/v1/keys/rotate`) thực thi nguyên tử trong 1 PostgreSQL transaction cập nhật đồng thời `current_key_epoch`, `recovery_blob`, `recovery_blob_epoch`, `device_key_envelopes` và `rotation_state = 'CLEAN'`.
  2. Cưỡng chế **thứ tự khóa cố định (Lock Acquisition Order)** trên mọi transaction liên quan đến tài khoản/thiết bị/ghép đôi: **`users` (`FOR UPDATE`) → `devices` (`ORDER BY id ASC FOR UPDATE`) → `pairing_requests` (`FOR UPDATE`)** để loại trừ deadlock và cấm kích hoạt thiết bị bằng `key_epoch` cũ khi có xoay khóa đồng thời.
  3. **Ranh giới đe dọa `ARK` (Ghi nhận minh bạch):** Vì mọi thiết bị `ACTIVE` giữ `ARK` để có thể cập nhật `recovery_blob` khi xoay khóa, nếu một thiết bị `ACTIVE` bị xâm nhập trước khi thu hồi và kẻ tấn công sao chép được `ARK` **đồng thời** chiếm được `recovery_blob` mới từ server bị xâm nhập, việc chỉ xoay `SEK_e` **không** làm vô hiệu hóa `ARK` cũ. Do đó, bổ sung luồng **"Rotate Account Root Key (Reset Recovery Key)"** cho kịch bản nghi ngờ thiết bị bị xâm nhập sâu (không chỉ mất máy khóa màn hình), và đánh dấu quyết định phân phối `ARK` là **`NEEDS INDEPENDENT CRYPTOGRAPHIC REVIEW`**.
- **Alternatives:** Không phân phối `ARK` cho các thiết bị (buộc người dùng nhập thủ công 24-word Recovery Key mỗi lần thu hồi thiết bị — UX rất nặng nề nhưng giảm bề mặt lộ `ARK`).
- **Rationale:** Cân bằng giữa tính khả dụng của thu hồi thiết bị tự động với minh bạch tuyệt đối về mô hình mối đe dọa, chờ chuyên gia mật mã độc lập chốt phương án cuối cùng.
- **Disadvantages:** Cần hỗ trợ luồng đổi Recovery Key (`POST /api/v1/keys/rotate-root`) khi có sự cố xâm nhập thiết bị.
- **Risks:** Xung đột `409 Conflict` khi 2 thiết bị cùng duyệt pairing và xoay khóa đồng thời (xử lý bằng retry chuẩn phía client).
- **Validation Experiment:** **MTP Gate 1 & Gate 5** — Integration test chạy đồng thời `approve` và `revoke`/`rotate` xác minh không deadlock và không có thiết bị nào `ACTIVE` với epoch cũ.

### ADR-007: Lưu trữ Cục bộ SQLCipher 4 + Bắt buộc `PRAGMA foreign_keys = ON` + FTS5 Triggers Đầy đủ
- **Decision:** Dùng SQLCipher 4 (`DB_KEY` trong OS Secret Store), bắt buộc chạy `PRAGMA foreign_keys = ON;` (có assertion runtime `== 1`) trên mọi kết nối, và triển khai đầy đủ triggers FTS5 cho `text_content`, `file_names`, `tags_text` bao gồm cả `trg_tags_au` khi đổi tên tag.
- **Alternatives:** Quản lý FTS5 bằng code ứng dụng.
- **Rationale:** Đảm bảo tính nhất quán dữ liệu tuyệt đối ở tầng DB cho cả `INSERT`, `UPDATE`, `DELETE`, đổi tên tag, xóa tag và xóa hàng loạt.
- **Disadvantages:** Chi phí cập nhật hàng loạt khi đổi tên tag gắn nhiều mục.
- **Risks:** Mở kết nối trực tiếp bỏ qua connection initializer (chặn bằng visibility module trong Rust `sync-storage`).
- **Validation Experiment:** **MTP Gate 1** (`TC-DB-01` → `TC-DB-05` + benchmark 20,000 bản ghi).

### ADR-008: Strict Canonical Protobuf Wire Validation, HLC Offline Ordering & Directional WS Authz (Giải quyết GAP 05 & GAP 09)
- **Decision:** (1) Chạy **Strict Wire-Format Pre-Validator** trước khi decode Protobuf trên cả Rust và Go (cấm duplicate singular, duplicate oneof, unknown fields, non-minimal varints, invalid UUID binary/text, malformed UTF-8, trailing bytes, wrong wire type, truncated/oversized fields, malformed nested messages) kèm 12 Negative Test Vectors (`TV-07` → `TV-18`). (2) Dùng **Hybrid Logical Clock (HLC)** cho thứ tự và giải quyết xung đột Offline Outbox thay vì chỉ tin cậy wall clock của client. (3) Cưỡng chế bảng phân quyền khung điều khiển WebSocket theo chiều (`Client → Server` vs `Server → Client`).
- **Alternatives:** Dùng parser Protobuf mặc định; dùng thuần client wall clock.
- **Rationale:** Chống tấn công parser differential giữa Rust/Go, chống lỗi lệch đồng hồ hoặc đồng hồ chạy lùi trên Desktop, và chống client giả mạo khung điều khiển server.
- **Disadvantages:** Tăng nhẹ khối lượng code ở tầng `sync-protocol` và Go Relay.
- **Risks:** Nâng cấp phiên bản giao thức sau này phải rẽ nhánh allowlist theo `protocol_version`.
- **Validation Experiment:** **MTP Gate 1, Gate 3 & Gate 5** (`TV-07..TV-18`, HLC clock-backwards unit test, WS spoofing tests).

### ADR-009: Chiến lược Lưu trữ Khóa trên iOS (Hậu MVP — Keychain vs Secure Enclave)
- **Decision:** Giữ nguyên giao thức liên nền tảng dùng **Ed25519 / X25519**. Trên iOS (ngoài MVP), lưu khóa Curve25519 trong **iOS Keychain Services** (`kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly`) và đánh giá bọc (ECIES) bằng một khóa **NIST P-256 trong Apple Secure Enclave** — không bao giờ tuyên bố lưu trực tiếp khóa Ed25519/X25519 bên trong Secure Enclave. *(Trạng thái: Hậu MVP — **NEEDS INDEPENDENT REVIEW**).*
- **Alternatives:** Đổi toàn bộ giao thức cross-platform sang NIST P-256; chỉ dùng Keychain không bọc SE.
- **Rationale:** Apple Secure Enclave chỉ hỗ trợ phần cứng NIST P-256; bọc khóa giúp giữ `SyncProto v1` thống nhất 1 đường cong Curve25519 cho toàn bộ hệ thống.
- **Disadvantages:** Thêm bước unwrap trên iOS; cần cấu hình cẩn thận cho App Group & `NotificationServiceExtension`.
- **Risks:** Chính sách `SecAccessControl` quá chặt có thể chặn nền Extension trên iOS.
- **Validation Experiment:** Spike riêng khi bắt đầu giai đoạn iOS (Milestone 5).

### ADR-010 (Mới ở V2.2): Chốt Chuẩn Token Xác thực Duy nhất cho MVP — **JWT (`EdDSA` / Ed25519, RFC 8037)** (Giải quyết GAP 08)
- **Decision:** Chốt **JWT (RFC 7519) ký bằng `EdDSA` (Ed25519, RFC 8037)** với **strict single-algorithm pinning** (`alg == "EdDSA"` duy nhất; từ chối tuyệt đối `none`, `HS256`, `RS256`, `ES256`) và tiêu đề `kid` hỗ trợ xoay vòng khóa ký, kết hợp **Opaque Refresh Token 256-bit CSPRNG** (lưu SHA-256 hash trong `device_sessions`, xoay vòng bắt buộc + phát hiện tái sử dụng). Loại bỏ việc để mở PASETO song song ở MVP.
- **Alternatives:** **PASETO `v4.public`** (chống nhầm lẫn `alg` ở cấp đặc tả, không có header `alg` linh hoạt, nhưng ít tương thích sẵn hơn với các API Gateway/OIDC/reverse-proxy chuẩn doanh nghiệp).
- **Rationale:** `JWT + EdDSA (Ed25519)` với allowlist cứng 1 thuật toán duy nhất đạt mức an toàn tương đương về chữ ký Ed25519, có hệ sinh thái thư viện chuẩn hóa rộng rãi trên Go/Rust, hỗ trợ đầy đủ claims chuẩn (`iss`, `sub`, `aud`, `iat`, `nbf`, `exp`, `jti`, `dev`, `dst`) và tương thích tốt với hạ tầng Cloud Gateway/Enterprise SSO ở các giai đoạn sau.
- **Disadvantages:** Phải kiểm soát nghiêm ngặt thư viện xác minh JWT để không bao giờ tin vào `alg` trong header (bắt buộc khóa cứng `WithValidMethods([]string{"EdDSA"})`).
- **Risks:** Rò rỉ Access Token nếu ghi log header `Authorization` hoặc đưa lên URL query string (cấm tuyệt đối trong chính sách log và WS handshake).
- **Validation Experiment:** **MTP Gate 5** — Unit & integration test xác minh từ chối `alg: none`, `HS256`, token hết hạn, `kid` không hợp lệ, clock skew > 30s, và thu hồi tức thời khi thiết bị `REVOKED`.

---

## 3. PROPOSED REPOSITORY STRUCTURE (STANDALONE V2.2)

```text
sync-platform/
├── docs/
│   └── phase2-spec/                      # Bộ đặc tả độc lập v2.2
├── proto/
│   ├── buf.yaml                          # buf lint & breaking change check
│   └── syncproto/v1/
│       ├── common.proto                  # Enums (4-state Presence, 10-state Transfer, ContentType...)
│       ├── envelope.proto                # EnvelopeHeader (với HLC), EncryptedEnvelope, FileManifest
│       └── relay.proto                   # ClientHello, ServerHello, Ack, Cancel, TransferStatus, RelayFrame
├── core/                                 # Rust Workspace (Shared Core)
│   ├── Cargo.toml
│   ├── sync-crypto/                      # ARK/SEK/MEK(6-ctx)/FEK/CEK, Ed25519, X25519 3-DH+SAS, AES-256-GCM, Zeroize
│   ├── sync-protocol/                    # Protobuf codegen, strict_wire.rs (Pre-Validator), HLC, ReplayWindow, Chunker
│   ├── sync-storage/                     # SQLCipher 4 (PRAGMA foreign_keys=ON), FTS5 Triggers, offline_outbox
│   ├── sync-engine/                      # TransportProvider trait, RelayTransport, Outbox Worker, Rotation Machine
│   ├── sync-ffi/                         # UniFFI bindings -> Kotlin (.aar) & Swift (.xcframework hậu MVP)
│   └── test-vectors/                     # TV-01..TV-06 (Golden) & TV-07..TV-18 (Negative Strict Protobuf)
├── clients/
│   ├── desktop/                          # Tauri v2 (Windows 10/11 & macOS 13+)
│   │   ├── src-tauri/                    # Win32/AppKit Clipboard, Privacy Filter, Tray, DPAPI/Keychain, Updater
│   │   └── web/                          # React + TypeScript UI (History, Quick Share, Pairing, 4-State Presence)
│   ├── android/                          # Native Kotlin + Jetpack Compose (Android 10-16 / API 29-36)
│   │   ├── app/                          # UI, ShareActivity, QuickTile, FCM/NotifFallback, Expedited WorkManager,
│   │   │                                 # Api29To33TransferRunner (short FGS) & Api34PlusUidtRunner (UIDT), Keystore
│   │   └── sync-core-aar/                # Rust UniFFI Android Archive (arm64-v8a, armeabi-v7a)
│   └── ios/                              # (Hậu MVP) Swift + SwiftUI + ShareExtension + AppIntents
├── server/                               # Go Backend Service
│   ├── cmd/sync-server/                  # Entrypoint (fail-closed config, JWT EdDSA signing keys)
│   ├── internal/
│   │   ├── auth/                         # Argon2id, JWT EdDSA (kid rotation), Opaque Refresh Rotation
│   │   ├── pairing/                      # 3-DH+SAS pairing, lock-ordered approval
│   │   ├── device/                       # Device Registry, 4-State Presence, Revocation, Atomic Rotation
│   │   ├── relay/                        # Stateless WS Hub (/api/v1/relay/ws), strict_wire.go, frame_authz.go
│   │   ├── transfer/                     # Staging-First Chunk Store, 10-State Machine, Orphan Blob Sweeper
│   │   ├── push/                         # Conditional High-Priority FCM (checks notification_permission_state)
│   │   └── db/                           # PostgreSQL 16+ repositories & golang-migrate SQL files
│   └── deploy/
│       ├── Dockerfile                    # Multi-stage distroless, non-root
│       ├── docker-compose.yml            # sync-server + postgres:16-alpine + caddy TLS 1.3 mẫu
│       └── k8s/                          # Managed Cloud deployment manifests
└── .github/workflows/                    # ci-pr.yml, security-scan.yml, release-*.yml
```
