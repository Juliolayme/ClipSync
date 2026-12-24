# PHẦN 5/5 (V2): CI/CD ARCHITECTURE, TEST STRATEGY, RELEASE & DEPLOYMENT PLAN VÀ 6-GATE MINIMUM TECHNICAL PROTOTYPE

> **Phiên bản tài liệu:** `v2.0` (Đã hiệu chỉnh sau Phase 2.1 Consistency Review)  
> **Trạng thái:** Design-Only Clean-Room Specification (Chưa triển khai, chưa kiểm thử thực tế)  
> **Thay đổi quan trọng ở v2:**
> - Tách Minimum Technical Prototype (MTP) thành **6 Cổng kiểm chứng độc lập (Gates 1–6)** kèm môi trường kiểm thử và tiêu chí Go/No-Go tường minh để cô lập lỗi sớm mà không cần chờ hoàn thiện toàn hệ thống.
> - Đồng bộ hoàn toàn với **PostgreSQL 16+ duy nhất** (Server), **Android 14/15 Pending-Receive Flow**, **Authenticated 3-DH + SAS Pairing**, **Ed25519 signing bắt buộc** và **FTS5 Triggers (text/filename/tags)**.

---

## DELIVERABLE 12: CI/CD ARCHITECTURE

### 12.1 Pipeline trên GitHub Actions (Native Runners)

```mermaid
flowchart LR
    subgraph PR["Pull Request Validation (ci-pr.yml)"]
        Lint["Lint & Format\n(cargo clippy, golangci-lint, eslint, ktlint)"]
        Proto["Protobuf Lint & Breaking Check\n(buf lint / buf breaking)"]
        CoreTests["Rust Crypto, FTS5 Triggers & Golden Vectors\n(ubuntu, windows, macos)"]
        GoTests["Go Server + PostgreSQL 16 Service\n(go test -race + migrations)"]
        SecScan["SAST, SCA & Secret Scan\n(CodeQL, cargo-audit, govulncheck, gitleaks, Trivy)"]
    end

    subgraph Rel["Release Pipeline (SemVer Tag vX.Y.Z)"]
        CoreBuild["Build sync-core\n(Win/macOS/Android UniFFI)"]
        Win["windows-latest\nTauri MSI + Azure Trusted Signing"]
        Mac["macos-15\nUniversal DMG + Developer ID + Notarization"]
        And["ubuntu-latest\nGradle bundleRelease (.aab, R8) + Upload Key"]
        Srv["ubuntu-latest\nGo Multi-arch Distroless Docker + Cosign"]
        Supply["SBOM (CycloneDX) + SHA256SUMS\n+ Signed Ed25519 Updater Manifest"]
        CoreBuild --> Win & Mac & And
        Win & Mac & And & Srv --> Supply
    end
```

### 12.2 Quy chuẩn Ký số, Bảo mật Chuỗi cung ứng & Kiểm soát Chất lượng
- **PR Gates bắt buộc:** Mọi PR đều phải pass `buf breaking`, 6 bộ Golden Test Vectors (`TV-01` → `TV-06`) trên cả 3 hệ điều hành, test migration PostgreSQL 16, và quét `gitleaks` + `Trivy`/`cargo-audit`/`govulncheck`.
- **Windows:** Ký `.exe`/`.msi` bằng Azure Trusted Signing (hoặc EV Certificate trong HSM) + RFC 3161 timestamping.
- **macOS:** Build Universal Binary (`arm64` + `x86_64`), `codesign --options runtime`, đóng `.dmg`, Apple Notarization (`xcrun notarytool submit --wait`) và `stapler`.
- **Android:** Build `.aab` (`bundleRelease`) với R8 minify/obfuscation bật, đẩy lên Google Play Internal Testing Track.
- **Server:** Multi-arch Distroless Docker image (`linux/amd64`, `linux/arm64`), chạy non-root, ký bằng `Cosign`, kèm SBOM CycloneDX và `SHA256SUMS.txt`.

---

## DELIVERABLE 13: TEST STRATEGY

| Tầng kiểm thử | Phạm vi kiểm chứng (Khớp 100% với Spec v2) | Công cụ đề xuất |
|---|---|---|
| **1. Unit & Crypto Core Tests** | Phân cấp khóa (`ARK`, `SEK_e`, `MEK`, `FEK`, `CEK_i`), X25519 3-DH + SAS, Ed25519 signature transcript, `ReplayWindow`, SQLCipher FTS5 triggers (`INSERT`/`UPDATE`/`DELETE` cho text, filename, tags). | `cargo test`, `go test -race`, `vitest`, `JUnit5` |
| **2. Cross-Platform Golden Vectors** | Bộ vector tĩnh `TV-01` → `TV-06` chạy chéo Rust (Win/macOS/Android) ↔ Go Server. | `core/test-vectors/` |
| **3. Integration Tests (PostgreSQL 16)** | Toàn bộ ma trận ủy quyền `/api/v1/*`, Refresh Token reuse detection, `ROTATION_PENDING` state machine (khi mọi thiết bị tin cậy offline), Quick Share chunk idempotency & cancellation cleanup. | `Testcontainers (postgres:16-alpine, redis)` |
| **4. Platform E2E & Policy Tests** | Desktop clipboard hook + OS sensitive flags + echo suppression; Android Share Sheet + FCM Pending-Receive Flow trên Android 14 & 15 (Doze mode, xác minh không giữ FGS nền vĩnh viễn). | Tauri WebDriver, Android Compose UI Test |
| **5. Security & Fuzzing** | Fuzzing Protobuf decoder & `SyncProto v1` framer (`cargo-fuzz`); Zero-Plaintext Disk/Log verification; Independent External Pentest trước GA. | `cargo-fuzz`, OWASP ZAP, Pentest |
| **6. Chaos & Load Benchmarks** | Mất mạng đột ngột, sleep/wake, retry chunk khi đứt kết nối, 5,000 WS connections đồng thời trên Go Relay. | `toxiproxy`, `k6`, `criterion.rs` |

---

## DELIVERABLE 14: RELEASE AND DEPLOYMENT PLAN

### 14.1 Self-Hosted Deployment (PostgreSQL 16+ Sidecar)
- Cung cấp tệp `docker-compose.yml` chuẩn gồm: `sync-server` (distroless non-root), `postgres:16-alpine` (volume mã hóa khuyến nghị), và cấu hình mẫu reverse proxy **Caddy** (tự động TLS 1.3).
- **Fail-Closed Startup:** Server từ chối khởi động nếu thiếu khóa ký JWT, kết nối PostgreSQL, hoặc biến môi trường bảo mật bắt buộc (tuyệt đối không có mật khẩu mặc định).

### 14.2 Managed Cloud Deployment
- **Edge:** TLS 1.3 termination, rate limiting, DDoS protection.
- **Compute:** Stateless Go API & Relay Pods (auto-scale theo số WS mở & CPU).
- **Data:** Managed PostgreSQL 16 (Multi-AZ HA), Managed Redis (Pub/Sub cho Relay & tín hiệu `4003 DEVICE_REVOKED`), S3-compatible Object Storage (Lifecycle Policy tự xóa cứng sau 1 giờ bổ trợ cho TTL 15 phút của ứng dụng).
- **Zero-Knowledge Observability:** Chỉ thu thập metric hạ tầng (Prometheus/OpenTelemetry), cấm tuyệt đối ghi nhận dữ liệu người dùng.

### 14.3 Staged Rollout & Rollback
- **Internal Alpha → Closed Beta (Google Play Closed Testing + Signed Desktop) → Staged Production (`10% → 25% → 50% → 100%`).**
- Database migrations tuân thủ tuyệt đối **expand-and-contract** để luôn hỗ trợ rollback server không downtime; tạm dừng rollout tự động nếu crash-free rate < 99.5%.

---

## MINIMUM TECHNICAL PROTOTYPE (MTP) — 6 CỔNG KIỂM CHỨNG ĐỘC LẬP (SPRINT 0)

> **Nguyên tắc thực thi:** Mỗi Gate được thiết kế **độc lập tối đa** để xác định chính xác nguồn gốc rủi ro/thất bại ngay khi phát sinh mà **không cần chờ hoàn thiện toàn bộ hệ thống**. Chỉ được chuyển sang phát triển chính thức (Sprint 1) sau khi tất cả 6 Gate đạt chuẩn **GO** (hoặc đã cập nhật ADR thay đổi thành phần không đạt).

### Gate 1: Rust Cryptographic Core & Deterministic Test Vectors
- **Mục tiêu:** Chứng minh `sync-crypto`, `sync-protocol` và `sync-storage` (SQLCipher + FTS5 triggers) hoạt động chính xác, an toàn bộ nhớ và nhất quán byte-for-byte.
- **Môi trường kiểm thử:** GitHub Actions runners (`ubuntu-latest`, `windows-latest`, `macos-15`) chạy Rust stable mới nhất.
- **Phạm vi nguyên mẫu:** Hiện thực tối thiểu `TV-01` → `TV-05` (3-DH Pairing + SAS, Ed25519 transcript signing, AES-256-GCM AAD, `FEK`/`CEK_i` chunking, ReplayWindow) + SQLCipher DB với FTS5 triggers cho `text_content`, `file_names`, `tags_text`.
- **Tiêu chí GO:**
  - 100% `TV-01` → `TV-05` pass giống hệt nhau trên cả 3 OS.
  - Sửa 1 bit ở `header_bytes`, `nonce`, `ciphertext`, `sender_signature` hoặc `chunk_aad` đều bị từ chối.
  - FTS5 truy vấn trên 20,000 bản ghi tiếng Việt/Anh (text + filename + tag) đạt **p95 < 50ms**; thêm/sửa/xóa tag tự động phản ánh trong kết quả tìm kiếm.
- **Hành động nếu NO-GO:** Rà soát ngay thư viện mật mã/SQLCipher trước khi đụng vào bất kỳ client UI nào.

### Gate 2: UniFFI Integration with Kotlin (Android)
- **Mục tiêu:** Cô lập và kiểm chứng rủi ro biên FFI (Rust → Kotlin/JNI) trên Android mà chưa cần xây UI phức tạp hay server.
- **Môi trường kiểm thử:** Android Emulator API 34/35 + tối thiểu 1 thiết bị Android vật lý ARM64 (RAM ≤ 6 GB), Android NDK + Gradle.
- **Phạm vi nguyên mẫu:** Đóng gói `sync-core` thành `.aar` (ABI `arm64-v8a`, `armeabi-v7a`) qua UniFFI; viết ứng dụng Android tối giản gọi 4 hàm qua FFI: tính SAS Pairing, giải mã `TV-02`, ghi/đọc 1,000 bản ghi SQLCipher, và giải mã 1 tệp chunked.
- **Tiêu chí GO:**
  - Build `.aar` tự động thành công trên CI Linux runner.
  - Kích thước `.aar` tăng thêm **< 8 MB mỗi ABI**.
  - 1,000 vòng gọi FFI liên tiếp không crash JNI, không memory leak rõ rệt trong Android Profiler.
- **Hành động nếu NO-GO:** Chuyển phương án chia sẻ lõi sang Kotlin Multiplatform (KMP) hoặc Option B (Native tách biệt) trước khi đầu tư vào Android UI.

### Gate 3: Tauri v2 Desktop Clipboard Integration (Windows & macOS)
- **Mục tiêu:** Chứng minh Tauri v2 đáp ứng tốt yêu cầu hiệu năng nền, bắt sự kiện clipboard bản địa (không `sleep` cứng), lọc nội dung nhạy cảm và chống echo.
- **Môi trường kiểm thử:** Windows 11 (x64) và macOS 14/15 (Apple Silicon).
- **Phạm vi nguyên mẫu:** Ứng dụng Tauri v2 tối giản có System Tray/Menu Bar, mở/đóng cửa sổ lịch sử (hủy WebView khi đóng), bắt sự kiện copy Text & PNG, nhận diện Windows `ExcludeClipboardContentFromMonitorProcessing` / macOS `org.nspasteboard.ConcealedType` + foreground app name, và vòng lặp ghi clipboard từ xa không kích hoạt echo.
- **Tiêu chí GO:**
  - RAM nền khi cửa sổ đã đóng về Tray: **< 80 MB** Private Working Set (Win) / Physical Footprint (macOS); CPU chờ **< 1%**.
  - Độ trễ từ lúc copy text đến lúc tạo xong `EncryptedEnvelope` cục bộ: **p95 < 50ms**.
  - 0 vòng lặp echo trong 50 chu kỳ ghi/đọc liên tiếp; 100% chặn được nội dung gắn cờ nhạy cảm của OS và từ ứng dụng loại trừ mẫu.
- **Hành động nếu NO-GO:** Nếu Tauri WebView giữ RAM quá cao hoặc không ổn định khi tạo/hủy cửa sổ liên tục, tách Desktop UI sang Native (WinUI 3 / SwiftUI) trong khi vẫn giữ nguyên `sync-core` Rust.

### Gate 4: Android Share Sheet & Pending-Receive Workflow (Android 14/15 Compliance)
- **Mục tiêu:** Xác minh trải nghiệm người dùng và tính ổn định của luồng Android tuân thủ tuyệt đối chính sách Android 14/15+ mà không có hack nền.
- **Môi trường kiểm thử:** Thiết bị vật lý chạy Android 14 và Android 15 (bật tối ưu pin mặc định, thử ở cả trạng thái màn hình tắt / Doze mode).
- **Phạm vi nguyên mẫu:** Ứng dụng Kotlin tối giản hỗ trợ: (a) nhận Text/Image/Multi-file từ **Android Share Sheet**, (b) **Quick Settings Tile** mở hộp thoại gửi nhanh, (c) nhận **FCM data wake** → `WorkManager` kéo 1 gói tin mã hóa mẫu → lưu pending vào SQLCipher → hiện Notification → bấm mở app & bấm **Copy**.
- **Tiêu chí GO:**
  - Toàn trình Share Sheet (gửi) và FCM Pending-Receive (nhận → mở app → Copy) hoạt động ổn định trên cả Android 14 & 15.
  - Không yêu cầu `READ_LOGS`, `SYSTEM_ALERT_WINDOW`, Shizuku, ADB, hay Foreground Service khởi chạy từ `BOOT_COMPLETED`.
  - Thời gian từ khi bấm Share đến khi hoàn tất mã hóa < 500ms cho ảnh 2 MB.
- **Hành động nếu NO-GO:** Tinh chỉnh cơ chế FCM priority / `WorkManager` expedited work và luồng UX thông báo trước khi xây màn hình hoàn chỉnh.

### Gate 5: Go WebSocket Relay, PostgreSQL 16 & Authentication
- **Mục tiêu:** Chứng minh Go Relay + PostgreSQL 16 đáp ứng khả năng chịu tải, tương thích Protobuf với Rust (`TV-06`) và thực thi đúng quy tắc ủy quyền + thu hồi phiên.
- **Môi trường kiểm thử:** Máy chủ/VM Linux 2 vCPU / 2 GB RAM chạy `sync-server` + `postgres:16-alpine` + `redis:7-alpine`.
- **Phạm vi nguyên mẫu:** Triển khai tối thiểu `/api/v1/auth/*`, `/api/v1/devices/{id}/revoke`, `/api/v1/relay/ws` (WebSocket Binary `RelayFrame`), và bộ test `TV-06` Rust ↔ Go.
- **Tiêu chí GO:**
  - `TV-06` pass 100% hai chiều Rust ↔ Go.
  - Load test **5,000 kết nối WebSocket đồng thời** gửi bản tin 10 KB đạt **p95 relay latency < 100ms**, không rò rỉ goroutine/RAM sau khi ngắt kết nối.
  - Lệnh `revoke` đóng socket WebSocket mục tiêu (`4003`) trong **< 2 giây** và chặn ngay mọi bản tin ở `key_epoch` cũ khi `rotation_state = 'ROTATION_PENDING'`.
- **Hành động nếu NO-GO:** Tối ưu Go buffer pooling (`sync.Pool`), sharding Hub hoặc điều chỉnh cấu hình OS/PostgreSQL pool trước khi sang Sprint 1.

### Gate 6: Streaming File Transfer & Resource Benchmarks
- **Mục tiêu:** Xác minh luồng Quick Share streaming (per-file `FEK`, per-chunk `CEK_i`, retry, cancel, cleanup) không gây OOM trên cả Desktop lẫn Android.
- **Môi trường kiểm thử:** Windows 11, Android vật lý (RAM ≤ 6 GB), Go Server với Local FS / MinIO (S3-compatible) giới hạn băng thông mạng (giả lập 4G / mất gói 2%).
- **Phạm vi nguyên mẫu:** Truyền tệp thử nghiệm **100 MiB** (100 chunks × 1 MiB) từ Windows → Server → Android và ngược lại; kiểm thử gián đoạn mạng ở chunk 40 (retry idempotent) và bấm Cancel ở chunk 60.
- **Tiêu chí GO:**
  - Đỉnh RAM tăng thêm trong suốt quá trình mã hóa/upload/download/giải mã tệp 100 MiB: **< 32 MB** trên cả Desktop và Android, không OOM.
  - Xác minh `file_sha256` khớp 100%; gắn thành công `Zone.Identifier` (Win) / `com.apple.quarantine` (macOS).
  - Sau khi bấm Cancel hoặc hết TTL, **100%** chunk blobs bị xóa sạch khỏi storage trong < 5 giây.
- **Hành động nếu NO-GO:** Giảm kích thước chunk xuống 512 KiB hoặc giảm độ song song upload/download trên Mobile xuống 1–2 luồng, đo lại đến khi đạt tiêu chí.
