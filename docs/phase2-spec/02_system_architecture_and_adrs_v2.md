# PHẦN 2/5 (V2): SYSTEM ARCHITECTURE DOCUMENT (SAD), ARCHITECTURE DECISION RECORDS (ADRs) & PROPOSED REPOSITORY STRUCTURE

> **Phiên bản tài liệu:** `v2.0` (Đã hiệu chỉnh sau Phase 2.1 Consistency Review)  
> **Trạng thái:** Design-Only Architecture Specification (Chưa triển khai, chưa kiểm thử; không tuyên bố production-ready trước khi hoàn tất 6 cổng MTP).

---

## DELIVERABLE 2: SYSTEM ARCHITECTURE DOCUMENT (SAD)

### 2.1 Đánh giá 3 phương án kiến trúc (Options A, B, C)

- **Option A:** Shared Core bằng **Rust** (`sync-core` xuất FFI qua UniFFI) + Desktop **Tauri v2** (Rust + React/TypeScript) + Mobile Native (**Kotlin/Compose** Android, **Swift/SwiftUI** iOS) + Backend **Go**.
- **Option B:** Client Native tách biệt hoàn toàn (**C#/WinUI 3** Windows, **Swift/SwiftUI** macOS & iOS, **Kotlin/Compose** Android) + dùng chung đặc tả giao thức/mật mã + Backend **Java Spring Boot**.
- **Option C:** Giao diện đa nền tảng **Flutter** (Desktop + Mobile) + Native Platform Channels cho OS APIs + Shared Core Rust (`flutter_rust_bridge`) + Backend **Go**.

| Tiêu chí | Option A (Rust Core + Tauri v2 + Native Mobile + Go) | Option B (Full Native Clients + Spec + Spring Boot) | Option C (Flutter UI + Channels + Rust Core + Go) |
|---|---|---|---|
| **Nỗ lực kỹ thuật ban đầu** | **Trung bình – Cao:** Cần setup UniFFI + cross-compile, nhưng logic mật mã/giao thức/SQLCipher chỉ viết **1 lần**. | **Rất cao:** Phải triển khai & bảo trì lại toàn bộ crypto, protocol, replay window, SQLCipher trên **3–4 ngôn ngữ**. | **Trung bình:** Tái sử dụng UI cao, nhưng vẫn phải viết Native cho Win32/AppKit/Android Share/iOS Share Extension. |
| **Tái sử dụng mã** | **Rất cao ở tầng lõi (100% crypto/protocol/DB)**; dùng chung UI Desktop Win/macOS; Mobile UI native riêng. | **Thấp:** Chỉ chia sẻ spec & test vectors (có thể chia sẻ 1 phần Swift giữa macOS/iOS). | **Cao nhất ở tầng UI**, trừ các OS extension. |
| **Bảo mật** | **Rất cao:** 1 codebase memory-safe (Rust) cho toàn bộ parser nhị phân và mật mã; tránh lệch logic bảo mật giữa các OS. | **Cao nhưng dễ lệch phiên bản:** Mọi bản vá bảo mật lõi phải làm đồng thời trên 3–4 codebase. | **Cao** nếu toàn bộ crypto nằm trong Rust Core; tăng bề mặt tích hợp qua cầu nối Dart↔Rust↔Native. |
| **Độ phức tạp Build** | **Trung bình – Cao:** Rust cross-compile (MSVC/macOS/Android NDK) + Node + Go. | **Cao:** 4 hệ sinh thái build độc lập hoàn toàn. | **Trung bình – Cao:** Flutter toolchain + Rust FFI + Native SDKs. |
| **Tích hợp OS bản địa** | **Rất tốt:** Desktop gọi thẳng Win32/AppKit từ Rust; Mobile 100% Native Kotlin/Swift (tối ưu cho Android 14/15 & iOS Extensions). | **Tốt nhất:** 100% native từ UI tới hệ thống. | **Khá:** Phụ thuộc plugin cộng đồng cho Desktop Tray/Window; iOS Share Extension vẫn phải viết Swift riêng. |
| **Nguồn nhân lực** | **Trung bình:** Rust/Go ít đại trà hơn Java/JS, nhưng React/TS, Kotlin, Swift dễ tuyển. | **Cần đội ngũ lớn hơn:** Đòi hỏi 4 chuyên môn riêng biệt. | **Trung bình:** Dễ tuyển Flutter mobile, khó tuyển kỹ sư thành thạo cả Flutter Desktop + Rust FFI. |
| **Chi phí bảo trì dài hạn** | **Thấp – Trung bình:** Nâng cấp giao thức, LAN transport hay Workspace E2EE chỉ sửa 1 lần trong `sync-core`. | **Rất cao:** Mọi tính năng lõi nhân 3–4 lần chi phí dev và QA. | **Trung bình:** Chi phí bảo trì cao khi Flutter nâng cấp breaking hoặc plugin Desktop ngừng duy trì. |
| **Hiệu năng & Tài nguyên** | *Cần đo thực tế tại MTP Gate 2, 3, 5, 6.* | *Cần đo thực tế nếu chọn phương án này.* | *Cần đo thực tế về Skia/Impeller RAM trên Desktop.* |
| **Khả năng mở rộng (iOS, LAN, Team)** | **Rất cao:** `sync-core` đóng gói thành `XCFramework` dùng chung cho cả iOS App và iOS Share Extension; dễ cắm `LanDirectTransport`. | **Trung bình:** Tốn công nhân bản tính năng mới cho từng nền tảng. | **Cao cho Mobile**, **Trung bình cho Desktop/iOS Extension**. |

### 2.2 Kiến trúc được khuyến nghị: **Option A**
- **Lý do:** Sản phẩm có yêu cầu bảo mật E2EE, key rotation, streaming chunked encryption và local-first SQLCipher rất chặt chẽ. Việc gom toàn bộ tầng lõi vào **1 thư viện Rust duy nhất (`sync-core`)** giảm mạnh rủi ro sai lệch bảo mật liên nền tảng, đồng thời giữ Mobile hoàn toàn Native (Kotlin/Swift) để tuân thủ nghiêm ngặt chính sách Android 14/15 và iOS Extensions.
- **Đánh đổi:** Cần vượt qua rào cản kỹ thuật ban đầu ở UniFFI và Tauri WebView — đây chính là lý do **MTP được tách thành 6 cổng kiểm chứng độc lập** (xem Phần 5) trước khi cam kết triển khai toàn diện.

### 2.3 Sơ đồ Kiến trúc Hệ thống Mục tiêu (v2 — Nhất quán với Android Pending-Receive & PostgreSQL-only)

```mermaid
flowchart TB
    subgraph Clients["Client Applications"]
        subgraph Desktop["Desktop (Windows & macOS - Tauri v2)"]
            D_UI["React + TypeScript UI\n(History, Quick Share, Pairing, Settings)"]
            D_OS["OS Adapter (Rust)\nWin32/AppKit Clipboard, Privacy Filter, Tray, DPAPI/Keychain"]
            D_Core["sync-core (Rust Library)"]
            D_DB[("SQLCipher Local DB\n+ FTS5 Triggers")]
            D_UI <--> D_Core
            D_OS <--> D_Core
            D_Core <--> D_DB
        end

        subgraph Android["Android (Kotlin + Jetpack Compose - Tuân thủ API 29-35+)"]
            A_UI["Compose UI + Share Sheet + Quick Tile"]
            A_OS["Android Adapter (Kotlin)\nFCM Receiver, WorkManager, Short-Lived Transfer FGS, Keystore"]
            A_FFI["UniFFI Bridge (JNI)"]
            A_Core["sync-core (Rust .so)"]
            A_DB[("SQLCipher Local DB\n+ FTS5 Triggers + Pending Inbox")]
            A_UI <--> A_OS <--> A_FFI <--> A_Core <--> A_DB
        end
    end

    subgraph Backend["Backend Platform (Go - Self-Hosted Docker & Managed Cloud)"]
        GW["Reverse Proxy / Load Balancer (TLS 1.3)"]
        Auth["Auth, Pairing & Device Service\n(REST /api/v1)"]
        Relay["Stateless WebSocket Relay\n(/api/v1/relay/ws + SyncProto v1)"]
        Transfer["Ephemeral Transfer Service\n(/api/v1/transfers - Encrypted Chunks)"]
        PubSub[("Redis Pub/Sub (Cloud)\nhoặc In-Memory Bus (Single-Node Self-Host)")]
        PgDB[("PostgreSQL 16+\n(Duy nhất cho MVP)")]
        ObjStore[("S3-Compatible / Local Encrypted Blob Dir\n(Auto-TTL Cleanup)")]
        Push["Push Gateway (FCM / APNs)"]

        GW --> Auth & Relay & Transfer
        Auth --> PgDB
        Relay <--> PubSub
        Relay --> Push
        Transfer --> PgDB & ObjStore
    end

    D_Core <-- "HTTPS / WSS (TLS 1.3 + E2EE + Ed25519)" --> GW
    A_Core <-- "HTTPS / Foreground WSS + FCM Wake" --> GW
    D_Core -. "Hậu MVP: Direct LAN (mDNS + QUIC/TLS)" .-> A_Core
```

---

## DELIVERABLE 3: ARCHITECTURE DECISION RECORDS (ADRs)

### ADR-001: Tách lõi nghiệp vụ, mật mã và lưu trữ cục bộ vào Shared Core Rust (`sync-core`)
- **Decision:** Tập trung toàn bộ `sync-crypto`, `sync-protocol`, `sync-storage` (SQLCipher) và `sync-engine` vào workspace Rust dùng chung, tích hợp trực tiếp vào Tauri Desktop và xuất qua UniFFI cho Android Kotlin (và iOS Swift sau này).
- **Alternatives:** Viết lại logic native trên từng OS (Option B); dùng Kotlin Multiplatform (KMP); dùng C++ core.
- **Rationale:** Bảo đảm tính nhất quán tuyệt đối về mật mã, AAD, chữ ký Ed25519 và chống replay trên mọi nền tảng với an toàn bộ nhớ (memory safety).
- **Disadvantages:** Đòi hỏi kỹ năng Rust và bảo trì pipeline cross-compile CI.
- **Risks:** Độ phức tạp khi chẩn đoán lỗi xuyên biên FFI và dung lượng `.aar` tăng trên Android.
- **Validation Experiment:** **MTP Gate 1** (Rust Crypto + Golden Test Vectors) và **MTP Gate 2** (UniFFI gọi từ Kotlin trên Android thật/emulator, đo dung lượng ABI và chạy 1,000 vòng stress test).

### ADR-002: Chọn Tauri v2 cho ứng dụng Desktop (Windows & macOS)
- **Decision:** Dùng Tauri v2 (backend Rust + giao diện React/TS), hủy WebView khi người dùng đóng cửa sổ chính về System Tray/Menu Bar để tối ưu tài nguyên nền.
- **Alternatives:** Electron; Native WinUI 3 + SwiftUI; Flutter Desktop.
- **Rationale:** Giao tiếp trực tiếp với `sync-core` không cần lớp cầu nối thứ ba; dùng chung UI hiện đại cho cả Windows và macOS.
- **Disadvantages:** Khác biệt nhỏ giữa WebView2 (Win) và WKWebView (macOS) cần kiểm thử UI trên cả hai OS.
- **Risks:** Độ ổn định của native clipboard hook, global shortcut và hành vi khôi phục WebView sau khi đóng/mở nhiều lần.
- **Validation Experiment:** **MTP Gate 3** — Đo RAM nền khi đóng cửa sổ về Tray, đo độ trễ copy→encrypt, và kiểm thử lọc nội dung nhạy cảm trên Windows 11 & macOS.

### ADR-003: Backend bằng Go + **PostgreSQL 16+ duy nhất** cho MVP Server Database
- **Decision:** Viết Backend bằng Go (1 binary biên dịch tĩnh) và sử dụng **PostgreSQL 16+ làm cơ sở dữ liệu máy chủ duy nhất cho MVP** (áp dụng cho cả Managed Cloud và bản Self-Hosted Docker Compose kèm container `postgres:16-alpine`). *(Cập nhật v2: Loại bỏ giả định chạy chung DDL PostgreSQL trên SQLite cho server).*
- **Alternatives:** (1) Hỗ trợ song song PostgreSQL và SQLite với 2 bộ migration riêng biệt; (2) Java Spring Boot.
- **Rationale:** Loại bỏ hoàn toàn rủi ro lệch hành vi kiểu dữ liệu (`UUID`, `TIMESTAMPTZ`, `INET`, `BYTEA`), khóa giao dịch (optimistic locking khi xoay khóa `key_epoch`), và chi phí duy trì 2 bộ migration/test ở giai đoạn MVP. Bản Self-Hosted dùng Docker Compose chạy `sync-server` + `postgres:16-alpine` vẫn cực kỳ đơn giản với 1 lệnh `docker compose up -d`.
- **Disadvantages:** Người dùng self-hosted không thể chạy 1 file binary đơn lẻ mà không có PostgreSQL (có thể cân nhắc thêm adapter SQLite với bộ migration riêng ở v1.x nếu thị trường self-host bare-metal yêu cầu cao).
- **Risks:** Quản lý kết nối DB pool và goroutine backpressure ở mức tải cao.
- **Validation Experiment:** **MTP Gate 5** — Load test Go Relay + PostgreSQL 16 với kết nối WebSocket đồng thời và kiểm tra độ trễ/rò rỉ goroutine.

### ADR-004: Thiết kế Android tuân thủ hoàn toàn chính sách Android 14/15+ (Pending-Receive Flow)
- **Decision:** Loại bỏ mọi kỳ vọng về giám sát clipboard nền và WebSocket nền vĩnh viễn trên Android. Luồng gửi dùng **Share Sheet / Quick Tile / nút trong app**; luồng nhận Desktop → Android dùng **FCM push wake + `WorkManager` → giải mã & lưu pending vào SQLCipher → thông báo → người dùng mở app bấm Copy/Paste**. Foreground Service (`dataSync`) chỉ được khởi chạy ngắn hạn khi đang truyền tệp Quick Share chủ động và tuân thủ giới hạn thời lượng của Android 15 (không khởi chạy từ `BOOT_COMPLETED`).
- **Alternatives:** (1) Giữ Foreground Service kết nối WebSocket 24/7; (2) Yêu cầu ADB/Shizuku/overlay.
- **Rationale:** Tuân thủ tuyệt đối chính sách Google Play và cơ chế tiết kiệm pin/giới hạn Foreground Service của Android 14–15+, tránh bị hệ điều hành kill hoặc từ chối duyệt app. *(Lưu ý: Quy chuẩn cuối cùng của Google Play cần rà soát trực tiếp tại thời điểm nộp bản beta).*
- **Disadvantages:** Người dùng Android cần thêm 1 bước chạm vào thông báo để copy nội dung nhận từ máy tính.
- **Risks:** Độ trễ hoặc giới hạn quota của FCM khi người dùng copy liên tục trên Desktop (giảm thiểu bằng gộp/debounce thông báo push trên server).
- **Validation Experiment:** **MTP Gate 4** — Kiểm thử toàn trình Share Sheet (gửi) và FCM/Pending-Receive Notification (nhận) trên thiết bị Android 14 và Android 15 ở trạng thái màn hình khóa/Doze mode.

### ADR-005: Kiến trúc Vận chuyển Lai (Relay-First ở MVP, Interface sẵn sàng cho LAN Direct)
- **Decision:** Định nghĩa trait `TransportProvider` trong `sync-engine`; MVP triển khai `RelayTransport` (WSS `/api/v1/relay/ws`) và `ChunkedTransferClient` (HTTPS `/api/v1/transfers`). Hậu MVP bổ sung `LanDirectTransport` (mDNS + QUIC/TLS) mà không đổi giao thức `SyncProto v1`.
- **Alternatives:** Triển khai ngay WebRTC P2P + TURN hoặc mDNS LAN trong MVP.
- **Rationale:** Đảm bảo tỷ lệ kết nối thành công cao qua tường lửa/NAT doanh nghiệp và rút ngắn thời gian ra mắt MVP.
- **Disadvantages:** Lưu lượng dữ liệu MVP đi qua Relay Server.
- **Risks:** Chi phí băng thông Cloud nếu không kiểm soát tốt giới hạn dung lượng tệp và chính sách TTL.
- **Validation Experiment:** **MTP Gate 5 & Gate 6** — Đo băng thông, độ trễ và đỉnh RAM khi truyền tệp streaming 50–100 MiB qua Relay.

### ADR-006: Phân cấp Khóa, Xác thực Ghép đôi (Authenticated X25519 + SAS) & Tách bạch Thu hồi Thiết bị
- **Decision:** Áp dụng phân cấp khóa tường minh (`ARK` → `SEK_e` → `MEK` / `FEK` → `CEK_i`), ghép đôi thiết bị bằng **Authenticated X25519 ECDH + Transcript Binding + SAS**, bắt buộc ký **Ed25519** trên mọi `EncryptedEnvelope`, và tách bạch rạch ròi **Session Revocation** với **Cryptographic Key Rotation** (có máy trạng thái `ROTATION_PENDING` khi mọi thiết bị tin cậy khác đang offline).
- **Alternatives:** (1) Chỉ dùng khóa dẫn xuất từ mật khẩu; (2) Chỉ ký bản tin điều khiển; (3) Coi ngắt WebSocket là đã thu hồi mật mã xong.
- **Rationale:** Khắc phục triệt để lỗ hổng MITM từ Relay Server bị xâm nhập, giả mạo thiết bị cùng tài khoản, và trạng thái không nhất quán khi xoay vòng khóa lúc các thiết bị offline.
- **Disadvantages:** Tăng nhẹ chi phí CPU cho Ed25519 verify (~vài chục microsecond/gói tin) và độ phức tạp state machine cho `ROTATION_PENDING`.
- **Risks:** Sai sót trong triển khai transcript binding hoặc race condition khi xoay khóa đồng thời (bắt buộc kiểm toán bảo mật độc lập trước khi phát hành).
- **Validation Experiment:** **MTP Gate 1** — Kiểm thử toàn bộ chu trình Key Hierarchy, Authenticated Pairing (bao gồm kịch bản Relay tráo khóa bị phát hiện qua SAS), và kịch bản Revocation + `ROTATION_PENDING` bằng test tự động.

### ADR-007: Lưu trữ Cục bộ SQLCipher 4 + FTS5 đầy đủ Trigger (Text, Filename, Tag)
- **Decision:** Dùng SQLite + **SQLCipher 4** (`DB_KEY` 256-bit lưu trong OS Secret Store) kèm bảng ảo **FTS5** có đầy đủ trigger `INSERT`/`UPDATE`/`DELETE` đồng bộ 3 trường tìm kiếm: `text_content`, `file_names`, và `tags_text`.
- **Alternatives:** Lưu JSON mã hóa; chỉ đánh chỉ mục text mà không đánh chỉ mục tên tệp và tag.
- **Rationale:** Đáp ứng trọn vẹn yêu cầu tìm kiếm lịch sử ở PRD (`FR-B2`) với tốc độ truy vấn thấp và bảo vệ dữ liệu at-rest.
- **Disadvantages:** Cần quản lý cập nhật `tags_text` denormalized khi người dùng thêm/xóa tag trên một mục lịch sử.
- **Risks:** Lệch chỉ mục FTS5 nếu bỏ sót trigger khi cập nhật bảng `item_tags` (giải quyết bằng trigger trực tiếp trên cả `clipboard_items` và `item_tags`).
- **Validation Experiment:** **MTP Gate 1 & Gate 6** — Kiểm thử thêm/sửa/xóa mục & tag, xác minh truy vấn FTS5 trên 20,000 bản ghi tiếng Việt/Anh < 50ms (p95).

### ADR-008: Đặc tả Giao thức `SyncProto v1` hoàn chỉnh bằng Protobuf v3
- **Decision:** Định nghĩa toàn bộ khung điều khiển, bản tin mã hóa và manifest tệp trong hệ thống `.proto` hoàn chỉnh không có kiểu thiếu, áp dụng quy tắc **xác thực chữ ký và AAD trên exact raw `header_bytes`** trước khi giải mã và parse.
- **Alternatives:** JSON thuần; CBOR; định dạng nhị phân tự chế.
- **Rationale:** Schema mạnh, sinh mã đa ngôn ngữ an toàn (Rust `prost`, Go `google.golang.org/protobuf`), tránh mọi lỗi khác biệt canonicalization khi dùng `header_bytes` làm AAD.
- **Disadvantages:** Phải giữ nguyên raw `header_bytes` từ lúc nhận cho đến khi kiểm tra chữ ký và giải mã AEAD xong.
- **Risks:** Parser lỗi nếu chấp nhận gói tin không giới hạn độ sâu hoặc kích thước (giải quyết bằng giới hạn kích thước khung nghiêm ngặt trước khi decode).
- **Validation Experiment:** **MTP Gate 1 & Gate 5** — Bộ Golden Test Vectors xác minh tương thích byte-for-byte giữa Rust và Go.

---

## DELIVERABLE 9: PROPOSED REPOSITORY STRUCTURE

```text
sync-platform/
├── docs/
│   └── phase2-spec/                # Toàn bộ tài liệu thiết kế v2 & Review Log
├── proto/
│   ├── buf.yaml                    # Cấu hình buf lint & breaking change check
│   └── syncproto/v1/
│       ├── common.proto            # Enums & kiểu dùng chung
│       ├── envelope.proto          # EnvelopeHeader, EncryptedEnvelope, FileManifest
│       └── relay.proto             # ClientHello, ServerHello, Ack, Cancel, TransferStatus, Presence, RelayFrame
├── core/                           # Rust Workspace (Shared Core)
│   ├── Cargo.toml
│   ├── sync-crypto/                # ARK/SEK/MEK/FEK/CEK, Ed25519, X25519 SAS Pairing, AES-256-GCM, Zeroize
│   ├── sync-protocol/              # Protobuf codegen, Strict Framer, Replay Window, Chunk Streamer
│   ├── sync-storage/               # SQLCipher 4, Migrations, FTS5 Triggers (text/filename/tag)
│   ├── sync-engine/                # TransportProvider trait, RelayTransport, Rotation State Machine
│   ├── sync-ffi/                   # UniFFI bindings -> Kotlin (Android) & Swift (iOS sau này)
│   └── test-vectors/               # Golden Test Vectors (JSON + Binary) bất biến
├── clients/
│   ├── desktop/                    # Tauri v2 (Windows & macOS)
│   │   ├── src-tauri/              # Win32/AppKit Clipboard, Privacy Filter, Tray, DPAPI/Keychain, Updater
│   │   └── web/                    # React + TypeScript UI
│   ├── android/                    # Native Kotlin + Jetpack Compose (Android 10-15+)
│   │   ├── app/                    # UI, ShareActivity, QuickTile, FCM/WorkManager, Transfer FGS, Keystore
│   │   └── sync-core-aar/          # Rust UniFFI Android Archive
│   └── ios/                        # (Hậu MVP) Swift + SwiftUI + ShareExtension + AppIntents
├── server/                         # Go Backend Service
│   ├── cmd/sync-server/            # Entrypoint (fail-closed config)
│   ├── internal/
│   │   ├── auth/                   # Argon2id, JWT, Refresh Token Family Rotation
│   │   ├── pairing/                # Pairing requests, SAS transcript relay, TTL
│   │   ├── device/                 # Device Registry, Revocation, Rotation State Machine
│   │   ├── relay/                  # Stateless WebSocket Hub (/api/v1/relay/ws), Pub/Sub (Memory/Redis)
│   │   ├── transfer/               # Ephemeral Encrypted Chunk Store, Recipient Auth, Cleanup Sweeper
│   │   ├── push/                   # FCM (MVP) & APNs (Hậu MVP)
│   │   └── db/                     # PostgreSQL 16+ repositories & SQL migrations (golang-migrate)
│   └── deploy/
│       ├── Dockerfile              # Multi-stage distroless, non-root
│       ├── docker-compose.yml      # sync-server + postgres:16-alpine + caddy mẫu
│       └── k8s/                    # Manifests/Helm cho Managed Cloud
└── .github/workflows/              # ci-pr.yml, security-scan.yml, release-*.yml
```
