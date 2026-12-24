# PHẦN 2/5: SYSTEM ARCHITECTURE DOCUMENT (SAD), ARCHITECTURE DECISION RECORDS (ADRs) & PROPOSED REPOSITORY STRUCTURE

> **Trạng thái:** Design-Only Architecture Specification (Clean-Room Independent Design)  
> **Nguyên tắc:** Không khẳng định một kiến trúc là "production-ready" hay tuyên bố thông số hiệu năng/RAM khi chưa có kết quả đo đạc từ nguyên mẫu kỹ thuật (Minimum Technical Prototype).

---

## DELIVERABLE 2: SYSTEM ARCHITECTURE DOCUMENT (SAD)

### 2.1 So sánh 3 phương án kiến trúc (Options A, B, C)

Dưới đây là đánh giá khách quan 3 phương án kiến trúc cho sản phẩm thương mại hỗ trợ Windows, macOS, Android (MVP) và iOS (tương lai):

- **Option A:** Shared Core bằng **Rust** (`sync-core` xuất FFI qua UniFFI) + Desktop bằng **Tauri v2** (Rust + React/TypeScript) + Mobile Native (**Kotlin** Android / **Swift** iOS) + Backend **Go**.
- **Option B:** Client hoàn toàn Native tách biệt (**C#/WinUI 3** cho Windows, **Swift/SwiftUI** cho macOS & iOS, **Kotlin/Compose** cho Android) + dùng chung tài liệu đặc tả giao thức/mật mã + Backend **Java (Spring Boot)**.
- **Option C (Giảm thiểu độ phức tạp bảo trì đa nền tảng):** Client Desktop + Mobile dùng **Flutter** (Dart UI thống nhất Windows/macOS/Android/iOS) kết hợp **Native Platform Channels** cho OS clipboard/Keychain/Share Extension + Shared Core **Rust** (qua `flutter_rust_bridge`) hoặc Pure Dart crypto + Backend **Go** (hoặc TypeScript/Node.js). *(Biến thể C2: Electron/React + React Native — bị loại trừ sớm cho mục tiêu iOS Share Extension do giới hạn RAM ~120MB của iOS Extension khiến JS runtime dễ bị hệ điều hành kill).*

#### Bảng so sánh đa chiều

| Tiêu chí | Option A (Rust Core + Tauri v2 + Native Mobile + Go Backend) | Option B (Full Native Clients + Spec Sharing + Java Spring Boot) | Option C (Flutter UI + Native Channels + Rust/Dart Core + Go Backend) |
|---|---|---|---|
| **Nỗ lực kỹ thuật ban đầu (Engineering Effort)** | **Trung bình – Cao:** Cần thiết lập pipeline FFI (UniFFI sang Kotlin/Swift), nhưng viết lõi mật mã/giao thức/DB đúng **1 lần**. | **Rất cao:** Phải triển khai và kiểm thử lại toàn bộ mật mã, giao thức, state machine, SQLCipher trên **3–4 ngôn ngữ khác nhau** (C#, Swift, Kotlin). | **Thấp – Trung bình:** Tái sử dụng UI cao nhất, nhưng vẫn phải viết Native code cho Win32/AppKit/Android Share/iOS Share Extension. |
| **Tái sử dụng mã đa nền tảng** | **Rất cao ở tầng lõi (100% crypto, protocol, sync, history DB)**; UI Desktop dùng chung giữa Win & macOS (Tauri); Mobile UI native riêng. | **Thấp (chỉ chia sẻ spec & test vectors);** có thể chia sẻ 1 phần Swift giữa macOS và iOS. | **Cao nhất** (cả UI và logic), trừ tầng OS Integration. |
| **Bảo mật (Security)** | **Rất cao:** Memory-safe (Rust) cho parser gói tin nhị phân và bộ xử lý mật mã; giảm nguy cơ sai lệch logic mật mã giữa các nền tảng. | **Cao nhưng dễ lệch phiên bản:** Lỗi bảo mật phải vá đồng thời trên 3–4 codebase client khác nhau. | **Trung bình – Cao:** Tốt nếu mật mã nằm trong Rust Core; yếu hơn nếu dùng thư viện Dart thuần thiếu kiểm toán sâu. |
| **Độ phức tạp Build & CI** | **Trung bình – Cao:** Cần toolchain Rust cross-compile (NDK, Xcode, MSVC) + Node/WebView2 + Go. | **Cao:** 4 toolchain tách biệt hoàn toàn (MSBuild, Xcode, Gradle, Maven/JDK). | **Trung bình:** Flutter CLI thống nhất, nhưng khi kết hợp `flutter_rust_bridge` độ phức tạp tương đương Option A. |
| **Tích hợp OS bản địa (Native OS Integration)** | **Rất tốt:** Desktop gọi thẳng Win32/AppKit trong Rust; Mobile là 100% Native Kotlin/Swift (tối ưu cho Share Sheet, Quick Settings, iOS Extensions). | **Tốt nhất:** 100% API hệ điều hành ở mọi tầng UI và nền. | **Khá – Tốt:** Cần duy trì Platform Channels cho Tray, Global Hotkey, Clipboard Listener; iOS Share Extension vẫn phải viết Swift thuần để tránh vượt giới hạn RAM. |
| **Nguồn nhân lực (Developer Availability)** | **Trung bình:** Kỹ sư Rust + Go ít phổ biến hơn Java/JS; tuy nhiên UI Desktop (React/TS) và Mobile (Kotlin/Swift) rất dễ tuyển. | **Cao (từng mảng) nhưng tốn nhân sự:** Cần ít nhất 4 vai trò chuyên biệt (Windows, Apple, Android, Java). | **Trung bình – Cao:** Nhân sự Flutter phổ biến, nhưng kỹ sư giỏi đồng thời Flutter Desktop + Native OS APIs không nhiều. |
| **Chi phí bảo trì dài hạn** | **Thấp – Trung bình:** Thêm tính năng giao thức/lịch sử/LAN sync chỉ cần sửa 1 chỗ trong `sync-core`. | **Rất cao:** Mọi thay đổi giao thức/lịch sử nhân 3–4 lần công sức phát triển và QA. | **Thấp – Trung bình:** Phụ thuộc vào độ ổn định của hệ sinh thái Flutter Desktop (Window/Tray plugins cộng đồng). |
| **Hiệu năng & Tài nguyên** | *Cần benchmark:* Rust + Tauri (native WebView) và Go thường có footprint nhỏ hơn Electron/JVM, nhưng WebView2 vẫn tốn RAM nền nhất định. | *Cần benchmark:* Native WinUI/SwiftUI tối ưu nhất về độ mượt UI và RAM ở trạng thái nghỉ; JVM Server tốn RAM hơn Go ở chế độ self-hosted nhỏ. | *Cần benchmark:* Skia/Impeller engine mượt cho UI nhưng mỗi cửa sổ desktop cần GPU context riêng. |
| **Khả năng mở rộng tương lai (iOS, LAN, Workspace)** | **Rất cao:** `sync-core` dễ dàng tích hợp mDNS/QUIC và đóng gói thành `XCFramework` cho iOS App + Share Extension. | **Trung bình:** Mỗi tính năng lớn (LAN QUIC, Group E2EE) phải viết lại 4 lần. | **Cao cho Mobile**, **Trung bình cho Desktop/iOS Extension** (vẫn phải tách Swift cho iOS Extension). |

#### Các Benchmark BẮT BUỘC phải đo ở giai đoạn Nguyên mẫu (trước khi chốt cứng)
Không được giả định hiệu năng trên lý thuyết; cần đo thực tế trên máy cấu hình trung bình (Windows 11, macOS Apple Silicon, Android tầm trung):
1. **Desktop Idle Footprint:** RAM (Working Set / Private Bytes) và % CPU khi app chạy nền ở System Tray (cửa sổ đóng hoàn toàn — Tauri hủy WebView khi ẩn cửa sổ vs giữ ẩn).
2. **Clipboard-to-Sync Latency:** Thời gian từ lúc nhấn `Ctrl+C` đến lúc gói tin mã hóa rời khỏi socket (mục tiêu < 50ms cục bộ).
3. **Streaming File Transfer Memory Peak:** Đỉnh RAM trên Desktop và Android khi mã hóa + gửi tệp 100 MB (mục tiêu đỉnh RAM tăng thêm < 32 MB).
4. **FTS5 History Search Latency:** Thời gian truy vấn SQLCipher + FTS5 trên 20,000 bản ghi clipboard.
5. **Android Binary Size & FFI Overhead:** Kích thước `.aab` sau khi nhúng `sync-core` (arm64-v8a + armeabi-v7a) và thời gian khởi tạo thư viện.

### 2.2 Kiến trúc được khuyến nghị: **Option A (Rust Shared Core + Tauri v2 Desktop + Native Kotlin/Swift Mobile + Go Backend)**

**Lý do chọn & Đánh đổi (Trade-offs):**
- **Tại sao chọn Option A:** Với một sản phẩm mà **tính đúng đắn của mật mã E2EE, giao thức đồng bộ, chống replay và cơ sở dữ liệu lịch sử cục bộ** là giá trị cốt lõi, việc đặt toàn bộ logic này vào **1 codebase Rust duy nhất (`sync-core`)** giúp loại bỏ hoàn toàn rủi ro sai lệch bảo mật giữa Windows, macOS, Android và iOS sau này. Đồng thời, dùng **Native Kotlin/Swift** trên Mobile là lựa chọn an toàn nhất để tuân thủ Google Play và triển khai iOS Share Extension/App Intents trong tương lai. Backend **Go** mang lại binary gọn nhẹ cho cả người dùng self-hosted lẫn cloud stateless.
- **Đánh đổi chấp nhận:** Đội ngũ phải đầu tư đường cong học tập cho Rust + UniFFI ở Sprint 0–1 và duy trì UI riêng giữa Desktop (React/TS trong Tauri) với Mobile (Compose/SwiftUI). *(Nếu đội ngũ hoàn toàn không có kinh nghiệm Rust và muốn rút ngắn thời gian ra mắt với chi phí cao hơn về dài hạn, có thể cân nhắc phương án dự phòng là Option B với Kotlin Multiplatform `KMP` thay cho Rust Core).*

### 2.3 Sơ đồ Kiến trúc Hệ thống Mục tiêu (Target System Architecture)

```mermaid
flowchart TB
    subgraph Clients["Client Applications"]
        subgraph Desktop["Desktop (Windows & macOS - Tauri v2)"]
            D_UI["React + TypeScript UI\n(History, Quick Share, Settings)"]
            D_OS["OS Adapter (Rust)\nWin32/AppKit Clipboard, Privacy Filter, Tray, Keychain/DPAPI"]
            D_Core["sync-core (Rust Library)"]
            D_DB[("SQLCipher Local DB\n+ FTS5")]
            D_UI <--> D_Core
            D_OS <--> D_Core
            D_Core <--> D_DB
        end

        subgraph Android["Android (Kotlin + Jetpack Compose)"]
            A_UI["Compose UI + Share Sheet + Quick Tile"]
            A_OS["Android Adapter (Kotlin)\nClipboardManager, Keystore, Foreground Service"]
            A_FFI["UniFFI Bridge (JNI)"]
            A_Core["sync-core (Rust .so)"]
            A_DB[("SQLCipher Local DB\n+ FTS5")]
            A_UI <--> A_OS <--> A_FFI <--> A_Core <--> A_DB
        end
    end

    subgraph Backend["Backend Platform (Go - Self-Hosted hoặc Managed Cloud)"]
        GW["API Gateway / Reverse Proxy (TLS 1.3)"]
        Auth["Auth & Device Service\n(REST/JSON: Users, Pairing, Devices, Revocation)"]
        Relay["Stateless Relay Service\n(WebSocket + Protobuf Framing)"]
        Blob["Ephemeral Transfer Service\n(Presigned / Streamed Encrypted Chunks)"]
        PubSub[("Redis Pub/Sub\n(Cloud multi-node) / In-Memory (Self-host)")]
        PgDB[("PostgreSQL (Cloud)\nhoặc SQLite (Self-host)")]
        ObjStore[("S3-Compatible / Local FS\n(Encrypted Blobs, Auto-TTL)")]
        Push["Push Notifier (FCM / APNs)"]

        GW --> Auth
        GW --> Relay
        GW --> Blob
        Auth --> PgDB
        Relay <--> PubSub
        Relay --> Push
        Blob --> ObjStore
        Blob --> PgDB
    end

    D_Core <-- "HTTPS / WSS (TLS 1.3 + E2EE)" --> GW
    A_Core <-- "HTTPS / WSS (TLS 1.3 + E2EE)" --> GW
    D_Core -. "Hậu MVP: Direct LAN (mDNS + QUIC/TLS)" .-> A_Core
```

---

## DELIVERABLE 3: ARCHITECTURE DECISION RECORDS (ADRs)

### ADR-001: Tách lõi nghiệp vụ và mật mã vào Shared Core Library bằng Rust
- **Decision:** Tập trung toàn bộ mật mã E2EE, serialization giao thức, máy trạng thái đồng bộ, chống trùng lặp và tầng lưu trữ lịch sử SQLCipher vào thư viện Rust dùng chung (`sync-core`), cung cấp giao diện cho Desktop (trực tiếp trong Tauri), Android (UniFFI → Kotlin) và iOS tương lai (UniFFI → Swift XCFramework).
- **Alternatives:** (1) Viết lại logic bằng ngôn ngữ native trên từng nền tảng (Option B); (2) Dùng Kotlin Multiplatform (KMP); (3) Dùng C++ shared core.
- **Rationale:** Đảm bảo 1 nguồn chân lý duy nhất (single source of truth) cho bảo mật và giao thức; Rust an toàn bộ nhớ (không có buffer overflow/UAF khi parse gói tin mạng như C++), và có hệ sinh thái thư viện mật mã chuẩn hóa tốt (`ring`/`rustcrypto`, `x25519-dalek`, `ed25519-dalek`).
- **Disadvantages:** Đòi hỏi kỹ năng Rust trong đội ngũ; tăng thời gian thiết lập CI cross-compile ban đầu.
- **Risks:** Độ phức tạp khi debug crash xuyên qua biên FFI (JNI/Swift); kích thước binary mobile tăng thêm vài MB.
- **Validation Experiment:** Trong Sprint 0, biên dịch `sync-core` với 1 hàm mã hóa AES-256-GCM + SQLCipher sang Android `.aar` và gọi từ Kotlin; đo kích thước APK tăng thêm và thời gian build CI.

### ADR-002: Chọn Tauri v2 cho ứng dụng Desktop (Windows & macOS)
- **Decision:** Xây dựng ứng dụng Desktop bằng Tauri v2 (backend Rust nhúng trực tiếp `sync-core` + giao diện React/TypeScript), hủy/tạm dừng WebView khi người dùng đóng cửa sổ chính để tối ưu RAM khi chỉ chạy nền ở System Tray.
- **Alternatives:** (1) Electron; (2) Native riêng biệt (WinUI 3 + SwiftUI); (3) Flutter Desktop.
- **Rationale:** Tận dụng trực tiếp `sync-core` mà không cần thêm cầu nối IPC/Node native addon; dung lượng bộ cài nhỏ hơn Electron đáng kể; dễ xây dựng UI hiện đại cho Clipboard History, Search, Quick Share dùng chung cho cả Windows và macOS.
- **Disadvantages:** Hành vi hiển thị CSS/WebView có thể hơi khác giữa WebView2 (Windows) và WKWebView (macOS).
- **Risks:** Một số tính năng OS sâu (global shortcut, tray popup positioning, drag-and-drop file ra ngoài cửa sổ) cần xử lý tinh chỉnh riêng theo từng OS.
- **Validation Experiment:** Xây dựng ứng dụng Tauri v2 tối giản có System Tray + bắt sự kiện clipboard nền trên Windows 11 và macOS 14; đo RAM khi mở cửa sổ và sau khi đóng cửa sổ về khay hệ thống.

### ADR-003: Kiến trúc Backend bằng Go với thiết kế Stateless Relay & Dual-Mode Deployment
- **Decision:** Xây dựng Backend bằng Go (1 binary biên dịch tĩnh) hỗ trợ 2 chế độ triển khai qua cấu hình: **Single-Node Self-Hosted** (SQLite/PostgreSQL + In-Memory Pub/Sub + Local FS blob) và **Managed Cloud** (PostgreSQL + Redis Pub/Sub + S3-compatible ephemeral storage).
- **Alternatives:** (1) Java Spring Boot; (2) Rust (Axum/Tokio); (3) Node.js/TypeScript.
- **Rationale:** Go có mô hình concurrency (goroutines) rất phù hợp cho hàng chục nghìn kết nối WebSocket đồng thời, thời gian khởi động nhanh, bộ nhớ thấp cho bản self-hosted Docker, và dễ tuyển dụng hơn Rust cho backend.
- **Disadvantages:** Không chia sẻ trực tiếp kiểu dữ liệu Rust với `sync-core` (khắc phục bằng việc dùng chung định nghĩa **Protobuf v3** cho giao thức).
- **Risks:** Quản lý vòng đời goroutine và backpressure khi client mạng chậm cần thiết kế kỹ để tránh rò rỉ bộ nhớ.
- **Validation Experiment:** Viết load test giả lập 5,000 kết nối WebSocket đồng thời gửi gói tin 10 KB qua Go Relay trên máy 2 vCPU / 2 GB RAM; đo p95 latency và mức sử dụng RAM.

### ADR-004: Chính sách Android tuân thủ tuyệt đối Google Play (Không lách quyền nền)
- **Decision:** Trên Android 10+, ứng dụng **chỉ** sử dụng các cơ chế được Android SDK và Google Play phê duyệt chính thức: Android Share Sheet (`ACTION_SEND`, `ACTION_SEND_MULTIPLE`, `PROCESS_TEXT`), Quick Settings Tile, nút thao tác trong app (foreground) và Foreground Service tuân thủ loại dịch vụ hợp lệ (kèm FCM cho đánh thức). Tuyệt đối **không** dùng `READ_LOGS`, Shizuku, ADB, Accessibility lạm dụng hay cửa sổ overlay ẩn.
- **Alternatives:** (1) Yêu cầu người dùng cấp quyền ADB/Shizuku để đọc clipboard nền; (2) Lạm dụng `AccessibilityService` để đọc clipboard.
- **Rationale:** Bảo vệ tuyệt đối tài khoản nhà phát triển Google Play và khả năng phân phối thương mại cho người dùng phổ thông không rành kỹ thuật.
- **Disadvantages:** Trải nghiệm trên Android không thể "copy bất kỳ đâu là tự bay sang PC ngầm" như trên Windows/macOS; người dùng cần thêm 1 chạm (Share hoặc Quick Tile).
- **Risks:** Người dùng kỳ vọng tính năng giống Desktop có thể đánh giá thấp nếu UX không rõ ràng.
- **Validation Experiment:** Thử nghiệm người dùng (UX test) luồng chia sẻ qua Share Sheet & Quick Settings Tile trên Android 14/15; rà soát bản khai Google Play Data Safety & Foreground Service Declaration trước khi nộp Internal Testing.

### ADR-005: Kiến trúc Vận chuyển Lai (Relay-First cho MVP, Trừu tượng hóa cho LAN Direct sau)
- **Decision:** Thiết kế interface `TransportProvider` trong `sync-core` ngay từ đầu, nhưng MVP v1.0 chỉ triển khai `RelayTransport` (WebSocket over TLS 1.3) cho clipboard và `ChunkedBlobTransport` (HTTPS streaming) cho tệp lớn. Tầng `LanDirectTransport` (mDNS + QUIC/TLS) sẽ được cắm vào cùng interface ở giai đoạn hậu MVP mà không thay đổi giao thức lớp ứng dụng.
- **Alternatives:** (1) Làm ngay WebRTC P2P + TURN từ MVP; (2) Làm ngay mDNS LAN từ MVP.
- **Rationale:** WebRTC P2P làm tăng mạnh độ phức tạp debugging NAT/firewall/ICE/STUN/TURN và thời gian ra mắt MVP; Relay TLS 1.3 hoạt động tin cậy 100% qua mọi mạng doanh nghiệp và di động.
- **Disadvantages:** Chi phí băng thông server cloud cao hơn nếu người dùng truyền nhiều tệp lớn trước khi có LAN direct.
- **Risks:** Giới hạn băng thông/chi phí egress trên cloud trong giai đoạn đầu (giảm thiểu bằng giới hạn dung lượng tệp MVP và lưu blob ngắn hạn).
- **Validation Experiment:** Chứng minh `sync-core` có thể hoán đổi giữa `MockLanTransport` và `RelayTransport` bằng cùng 1 bộ integration test và cơ chế deduplication dựa trên `message_id`.

### ADR-006: Phân tách khóa mật mã (Account Sync Key + Per-Device Asymmetric Keys + Key Rotation)
- **Decision:** Mỗi thiết bị sinh cặp khóa định danh (`Ed25519`) và trao đổi khóa (`X25519`) lưu trong OS Secure Store. Dữ liệu clipboard được mã hóa bằng **Sync Key** ngẫu nhiên 256-bit (có phiên bản `key_epoch`), được bọc (wrap) riêng cho từng thiết bị đã duyệt. Khi thu hồi 1 thiết bị, thiết bị còn lại sinh `key_epoch + 1` và phân phối lại cho các thiết bị hợp lệ.
- **Alternatives:** (1) Dẫn xuất trực tiếp khóa AES từ mật khẩu đăng nhập người dùng; (2) Mã hóa từng gói tin riêng cho từng thiết bị nhận (pairwise encryption).
- **Rationale:** Tách khóa khỏi mật khẩu giúp đổi mật khẩu không làm hỏng lịch sử mã hóa, cho phép thu hồi từng thiết bị tức thì mà không ảnh hưởng thiết bị khác, và tối ưu băng thông (mã hóa payload 1 lần cho nhiều thiết bị nhận).
- **Disadvantages:** Phức tạp hơn trong luồng đồng bộ khi nhiều thiết bị offline lâu ngày cần lấy `key_epoch` mới nhất.
- **Risks:** Rủi ro mất đồng bộ `key_epoch` (split-brain) nếu 2 thiết bị cùng thực hiện key rotation đồng thời (giải quyết bằng cơ chế optimistic concurrency / version counter trên server).
- **Validation Experiment:** Viết mô phỏng state machine với 3 thiết bị (1 thiết bị bị thu hồi, 1 thiết bị offline quay lại) để xác minh thiết bị bị thu hồi không giải mã được bản tin mới còn thiết bị offline lấy được khóa mới an toàn.

### ADR-007: Lưu trữ Lịch sử Cục bộ Local-First bằng SQLite + SQLCipher + FTS5
- **Decision:** Sử dụng SQLite mã hóa toàn bộ tệp bằng **SQLCipher** (AES-256-CBC + HMAC-SHA512) tích hợp sẵn trong `sync-core`, khóa DB ngẫu nhiên 256-bit lưu trong OS Keychain/DPAPI/Keystore, kết hợp chỉ mục tìm kiếm toàn văn **FTS5**.
- **Alternatives:** (1) Lưu JSON/file phẳng; (2) Dùng Realm/ObjectBox; (3) Lưu lịch sử tập trung trên Cloud DB.
- **Rationale:** SQLCipher là tiêu chuẩn công nghiệp đã kiểm chứng rộng rãi, chạy đồng nhất trên cả 4 nền tảng, bảo vệ dữ liệu at-rest ngay cả khi ổ đĩa chưa bật BitLocker/FileVault, và không tốn chi phí lưu trữ cloud.
- **Disadvantages:** Cần quản lý cẩn thận việc xoay khóa hoặc backup/export; tệp ảnh lớn nên lưu dạng file mã hóa riêng trên đĩa và chỉ lưu đường dẫn + metadata trong DB để tránh phình DB.
- **Risks:** Xung đột khóa tệp DB nếu nhiều tiến trình truy cập đồng thời (giải quyết bằng chế độ WAL + single-instance lock).
- **Validation Experiment:** Tạo DB thử nghiệm 20,000 bản ghi tiếng Việt + tiếng Anh trong SQLCipher; đo thời gian mở DB, insert và truy vấn FTS5 trên Desktop và Android.

### ADR-008: Định dạng Giao thức Độc lập bằng Protocol Buffers (Protobuf v3)
- **Decision:** Định nghĩa toàn bộ khung điều khiển, metadata và gói tin truyền tải bằng **Protocol Buffers (proto3)** với trường phiên bản giao thức tường minh (`protocol_version`), độc lập hoàn toàn với mọi dự án tham khảo trước đó.
- **Alternatives:** (1) JSON thuần; (2) CBOR / MessagePack; (3) Tự thiết kế định dạng nhị phân thủ công.
- **Rationale:** Protobuf có schema chặt chẽ, sinh mã tự động an toàn cho cả Rust (`prost`) và Go (`protobuf`), tương thích tiến/lùi tốt khi nâng cấp phiên bản ứng dụng, và gọn nhẹ hơn JSON.
- **Disadvantages:** Cần bước sinh mã (codegen) trong quy trình build; gói tin không đọc trực tiếp bằng mắt thường khi debug (cần công cụ decode).
- **Risks:** Cần tuân thủ nguyên tắc canonical serialization khi dùng metadata làm AAD cho AEAD (giải quyết bằng cách xác thực trực tiếp raw bytes của serialized `EnvelopeHeader`).
- **Validation Experiment:** Tạo bộ Golden Test Vectors (nhị phân Protobuf + ciphertext AEAD) từ Rust và giải mã thành công trên Go, Kotlin và Swift.

---

## DELIVERABLE 9: PROPOSED REPOSITORY STRUCTURE

> Cấu trúc monorepo đề xuất cho dự án **mới hoàn toàn** (chưa khởi tạo, chỉ ở mức thiết kế).

```text
sync-platform/
├── docs/
│   ├── prd/                        # Product Requirements & User Stories
│   ├── architecture/               # SAD, ADRs, Sequence Diagrams
│   ├── security/                   # Threat Model, Crypto Spec, Audit Reports
│   └── protocol/                   # Đặc tả giao thức & quy chuẩn tương thích
├── proto/
│   └── v1/
│       ├── envelope.proto          # Khung bản tin đồng bộ & AAD header
│       ├── relay.proto             # Khung điều khiển WebSocket Relay (ACK, Presence, Control)
│       └── transfer.proto          # Khung streaming chunk cho Quick Share
├── core/                           # Workspace Rust dùng chung đa nền tảng
│   ├── Cargo.toml
│   ├── sync-crypto/                # Ed25519, X25519, HKDF, AES-256-GCM, Argon2id, Key Wrapping
│   ├── sync-protocol/              # Protobuf codegen, Framing, Replay Window, Chunking
│   ├── sync-storage/               # SQLCipher local-first history DB, FTS5, encrypted blob cache
│   ├── sync-engine/                # State machine, TransportProvider trait, RelayTransport, Dedup
│   ├── sync-ffi/                   # UniFFI definitions (.udl / proc-macros) xuất Kotlin & Swift
│   └── test-vectors/               # Bộ test vector chuẩn hóa (JSON/Binary) kiểm tra chéo nền tảng
├── clients/
│   ├── desktop/                    # Ứng dụng Windows & macOS (Tauri v2)
│   │   ├── src-tauri/              # Rust host: Win32/AppKit clipboard, Privacy filter, Tray, Updater
│   │   └── web/                    # React + TypeScript UI: History, Search, Quick Share, Devices
│   ├── android/                    # Ứng dụng Android Native (Kotlin + Jetpack Compose + Gradle)
│   │   ├── app/                    # UI, ShareActivity, QuickTile, ForegroundService, Keystore
│   │   └── sync-core-aar/          # Đóng gói thư viện Rust UniFFI cho Android
│   └── ios/                        # (Giai đoạn hậu MVP) Swift + SwiftUI + ShareExtension + AppIntents
├── server/                         # Backend Service (Go)
│   ├── cmd/sync-server/            # Main entrypoint (hỗ trợ flags/env cho Self-hosted & Cloud)
│   ├── internal/
│   │   ├── config/                 # Cấu hình fail-closed (không có hardcoded secrets)
│   │   ├── auth/                   # Users, Argon2id, JWT/Refresh Token Rotation, Pairing
│   │   ├── device/                 # Device Registry, Approval, Revocation, Presence
│   │   ├── relay/                  # Stateless WebSocket Hub, Pub/Sub adapter (Memory / Redis)
│   │   ├── transfer/               # Ephemeral Encrypted Blob Upload/Download + Auto-TTL cleanup
│   │   ├── push/                   # FCM / APNs notifier
│   │   └── storage/                # PostgreSQL & SQLite repositories + SQL migrations
│   └── deploy/
│       ├── Dockerfile              # Multi-stage distroless, non-root user
│       ├── docker-compose.yml      # Mẫu tự host chuẩn bảo mật
│       └── reverse-proxy/          # Mẫu cấu hình Caddy / Nginx TLS 1.3
└── .github/
    └── workflows/                  # ci-pr.yml, security-scan.yml, release-desktop.yml, release-mobile.yml, release-server.yml
```
