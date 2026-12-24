# PHẦN 5/5: CI/CD ARCHITECTURE, TEST STRATEGY, RELEASE & DEPLOYMENT PLAN VÀ MINIMUM TECHNICAL PROTOTYPE

> **Trạng thái:** Design-Only Clean-Room Specification  
> **Lưu ý quan trọng:** Các cấu hình workflow và lệnh build dưới đây là thiết kế mục tiêu cho sản phẩm độc lập mới, **chưa kiểm thử thực tế** và chỉ được áp dụng sau khi khởi tạo mã nguồn. Không coi kiến trúc là "production-ready" trước khi vượt qua giai đoạn Minimum Technical Prototype (MTP).

---

## DELIVERABLE 12: CI/CD ARCHITECTURE

### 12.1 Kiến trúc Pipeline trên GitHub Actions (Native Runners)

```mermaid
flowchart LR
    subgraph PR["Pull Request Validation (ci-pr.yml)"]
        Lint["Lint & Format\n(cargo clippy, golangci-lint, eslint, ktlint)"]
        ProtoCheck["Protobuf Breaking Check\n(buf lint / buf breaking)"]
        Unit["Unit & Golden Vector Tests\n(Rust + Go + Web + Kotlin)"]
        SecScan["SAST, SCA & Secrets\n(CodeQL, cargo-audit, govulncheck, gitleaks, Trivy)"]
    end

    subgraph Rel["Release Pipeline (tag vX.Y.Z)"]
        CoreBuild["Build sync-core\n(Win/macOS/Android UniFFI)"]
        Win["windows-latest\nTauri MSI/NSIS + Azure Trusted Signing"]
        Mac["macos-15\nUniversal DMG + Developer ID Sign + Notarization"]
        And["ubuntu-latest\nGradle bundleRelease (.aab, R8) + Upload Key"]
        Srv["ubuntu-latest\nGo Multi-arch Distroless Docker + Cosign"]
        Supply["SBOM (CycloneDX) + SHA256SUMS\n+ Signed Updater Manifest + GitHub Release"]
        CoreBuild --> Win & Mac & And
        Win & Mac & And & Srv --> Supply
    end
```

### 12.2 Chi tiết các cổng kiểm soát (Quality & Security Gates)
1. **Pull Request Gates (bắt buộc pass trước khi merge):**
   - **Schema & API Compatibility:** Dùng `buf` kiểm tra thay đổi `.proto` không phá vỡ tương thích ngược.
   - **Cross-Platform Crypto Vectors:** Chạy cùng bộ `core/test-vectors/` trên `ubuntu-latest`, `windows-latest`, `macos-15` để xác minh không lệch endianness, padding hay serialization.
   - **Supply Chain & Secret Scanning:** `gitleaks` chặn tuyệt đối commit bí mật/khóa; `cargo-audit`, `govulncheck`, `npm audit` và `Trivy` quét lỗ hổng CVE.
2. **Release Signing & Trust (Bắt buộc cho sản phẩm thương mại):**
   - **Windows:** Ký `.exe` và `.msi` bằng **Azure Trusted Signing** (hoặc EV Code Signing Certificate lưu trong HSM/Cloud KMS) + timestamping RFC 3161 để vượt qua Windows SmartScreen.
   - **macOS:** Build Universal Binary (`aarch64-apple-darwin` + `x86_64-apple-darwin`), ký với `Developer ID Application` (`--options runtime` Hardened Runtime), đóng gói `.dmg`, nộp Apple Notarization (`xcrun notarytool submit --wait`), và đóng dấu `xcrun stapler staple`.
   - **Android:** Đóng gói **Android App Bundle (`.aab`)** với `minifyEnabled = true` (R8), ký bằng Upload Key (quản lý qua GitHub Environments với manual approval), đẩy tự động lên **Google Play Internal Testing Track** bằng Play Developer API.
   - **Server & Container:** Multi-stage Docker build (distroless, chạy bằng non-root UID), quét image bằng `Trivy` (fail trên CRITICAL/HIGH), ký image bằng `Sigstore Cosign`, và sinh **SBOM (CycloneDX JSON)** đính kèm mỗi bản phát hành.
   - **Auto-Updater Security:** Manifest cập nhật Desktop (`latest.json`) được ký bằng khóa **Ed25519** ngoại tuyến/HSM; client chỉ tải bản cập nhật khi chữ ký khớp với public key nhúng sẵn.

---

## DELIVERABLE 13: TEST STRATEGY

### 13.1 Kim tự tháp Kiểm thử (Testing Pyramid)

| Tầng kiểm thử | Phạm vi & Mục tiêu | Công cụ đề xuất | Tần suất chạy |
|---|---|---|---|
| **1. Unit Tests** | Logic `sync-crypto`, `sync-protocol`, `sync-storage` (SQLCipher/FTS5), `ReplayWindow`, Go services, React/Compose UI state. | `cargo test`, `go test -race`, `vitest`, `JUnit5` | Mọi Pull Request |
| **2. Cross-Platform Golden Vectors** | Đảm bảo Rust (Win/macOS/Android) và Go Server giải mã/xác thực 100% đồng nhất các gói Protobuf, AAD, Ed25519, X25519 Key Wrap và chunked file. | Bộ vector tĩnh trong `core/test-vectors/` | Mọi Pull Request |
| **3. Integration Tests** | Tương tác giữa `sync-core` ↔ Go Relay ↔ PostgreSQL/Redis (sử dụng Testcontainers); kiểm thử kịch bản Pairing, Key Rotation, Device Revocation, Transfer Cancel & Expiration. | `Testcontainers`, `go test`, Rust integration harness | Mọi Pull Request |
| **4. End-to-End (E2E) & OS Smoke Tests** | Copy/Paste thực trên OS clipboard (Windows/macOS), kiểm tra chống vòng lặp (echo suppression), Privacy Exclusion (ứng dụng loại trừ), Android Share Sheet UI test. | Tauri WebDriver, Android Espresso/Compose UI Test | Nightly & Pre-Release |
| **5. Security & Fuzz Testing** | Fuzzing bộ parser Protobuf & giải mã gói tin trong `sync-protocol` (`cargo-fuzz`); kiểm thử xâm nhập các luồng Auth, Refresh Token Reuse, Replay Attack, Path Traversal & MotW. | `cargo-fuzz`, OWASP ZAP, Independent Pentest | Hàng tuần (Fuzz) & Trước mỗi Major Release |
| **6. Chaos & Network Resilience** | Giả lập mất mạng đột ngột, chuyển Wi-Fi ↔ 4G, gói tin đến trễ/lặp, sleep/wake hệ điều hành, và mất kết nối giữa chừng khi đang upload chunk tệp. | `toxiproxy` / Network Link Conditioner | Pre-Release |
| **7. Performance & Load Benchmarks** | Đo 5 chỉ số bắt buộc (Desktop Idle RAM, Clipboard Latency, Streaming 100 MB Memory Peak, FTS5 20k items, Relay 5,000 concurrent WS). | `criterion.rs`, `k6` / `vegeta` | Sprint 0 (MTP) & Pre-Release |

### 13.2 Bộ tiêu chí chấp nhận bảo mật (Security Acceptance Criteria)
- **Zero-Plaintext Check:** Quét toàn bộ thư mục dữ liệu người dùng và log trên Windows/macOS/Android sau khi sử dụng → xác nhận **0** sự xuất hiện của chuỗi clipboard mẫu, mật khẩu, refresh token hay `SEK` ở dạng chưa mã hóa.
- **Revocation Proof:** Sau khi thu hồi thiết bị $B$, mô phỏng $B$ cố gắng dùng lại Access/Refresh Token cũ và giải mã gói tin `key_epoch + 1` → **100% bị từ chối**.
- **Privacy Exclusion Proof:** Copy chuỗi bí mật khi cửa sổ nằm trong danh sách loại trừ hoặc gắn cờ `ConcealedType` / `EXTRA_IS_SENSITIVE` → xác nhận không lưu DB cục bộ và không gửi ra socket.

---

## DELIVERABLE 14: RELEASE AND DEPLOYMENT PLAN

### 14.1 Mô hình Triển khai Song song (Dual Deployment Model)

#### A. Self-Hosted Deployment (Dành cho cá nhân / doanh nghiệp tự vận hành)
- **Đóng gói:** 1 Docker image duy nhất (`sync-server:<semver>`) hỗ trợ `linux/amd64` và `linux/arm64`, chạy non-root, đi kèm tệp `docker-compose.yml` chuẩn bảo mật.
- **Lưu trữ:** Mặc định dùng PostgreSQL container kèm theo (hoặc SQLite chế độ WAL cho triển khai siêu nhỏ 1 người dùng) + volume cục bộ cho ephemeral blobs (tự dọn sau 15 phút).
- **TLS bắt buộc:** Cung cấp mẫu reverse proxy sẵn dùng với **Caddy** (tự động cấp Let's Encrypt TLS 1.3) và **Nginx**. Server từ chối khởi động ở chế độ production nếu thiếu các biến môi trường bí mật bắt buộc (fail-closed, không có mật khẩu mặc định).

#### B. Managed Cloud Deployment (Hạ tầng thương mại của sản phẩm)
- **Kiến trúc:**
  - **Edge / Load Balancer:** Terminate TLS 1.3, chống DDoS, hỗ trợ sticky/long-lived WebSocket connections.
  - **Stateless API & Relay Pods:** Triển khai trên Kubernetes/Managed Container Service, auto-scale theo số kết nối WebSocket mở và CPU.
  - **State Layer:** Managed PostgreSQL (HA Multi-AZ + mã hóa đĩa + backup hàng ngày), Managed Redis (Pub/Sub điều phối bản tin giữa các Relay Pod và tín hiệu thu hồi thiết bị tức thời), Object Storage (S3/R2 với Lifecycle Policy tự xóa cứng sau 1 giờ làm lớp bảo vệ thứ hai bên cạnh TTL 15 phút của ứng dụng).
- **Observability (Zero-Knowledge Telemetry):** Chỉ thu thập metric kỹ thuật (Prometheus/OpenTelemetry: số kết nối WS, p95 latency, tỷ lệ lỗi 4xx/5xx, dung lượng blob tạm) — **không bao giờ** ghi nhận nội dung người dùng.

### 14.2 Kế hoạch Phát hành Theo Giai đoạn (Staged Rollout & Rollback)
1. **Stage 1 — Internal Alpha (Đội ngũ nội bộ):** Triển khai trên 3 nền tảng (Win/macOS/Android), tập trung kiểm tra ổn định sleep/wake, reconnection và memory leak trong 7 ngày liên tục.
2. **Stage 2 — Closed Beta (50–200 người dùng đăng ký sớm):** Phát hành qua Google Play Closed Testing + bản cài đặt Desktop đã ký số/notarized; thu thập crash reports (ẩn danh) và phản hồi UX Android.
3. **Stage 3 — Production Staged Rollout:**
   - Android (Google Play): Mở dần `10% → 25% → 50% → 100%` trong 7 ngày; tạm dừng ngay nếu Crash-free rate < 99.5%.
   - Desktop Auto-Updater: Phân phối theo cohort phần trăm trước khi mở toàn bộ.
   - Server: Rolling update (Blue/Green hoặc Canary) với database migrations theo nguyên tắc **expand-and-contract** (luôn tương thích ngược với phiên bản app cũ hơn tối thiểu 2 bản minor để cho phép rollback server an toàn).

---

## MINIMUM TECHNICAL PROTOTYPE (MTP) — ĐIỀU KIỆN TIÊN QUYẾT TRƯỚC KHI TRIỂN KHAI CHÍNH THỨC

> **Mục tiêu:** Không xây dựng toàn bộ sản phẩm trước khi kiểm chứng các rủi ro kỹ thuật lớn nhất của **Option A**. Giai đoạn MTP (dự kiến thực hiện trong **Sprint 0**) chỉ xây dựng nguyên mẫu tối thiểu nhằm **đo đạc số liệu thực tế** và chứng minh tính khả thi. Nếu MTP thất bại ở tiêu chí nào, phải điều chỉnh ADR tương ứng trước khi viết code sản phẩm.

### Phạm vi tối thiểu của MTP (5 thành phần bắt buộc)
1. **Prototype `sync-core` (Rust) + UniFFI Bridge:**
   - Hiện thực tối thiểu: sinh khóa `Ed25519`/`X25519`, mã hóa/giải mã `AES-256-GCM` với AAD là `EnvelopeHeader` (Protobuf v3), và 1 bảng SQLCipher + FTS5.
   - Biên dịch thành công sang 3 đích: thư viện Rust cho Desktop (Win/macOS) và `.aar` (JNI) cho Android.
2. **Prototype Desktop Clipboard & Tray (Tauri v2 trên Windows 11 & macOS):**
   - Bắt sự kiện copy Text & Image ở nền (Win32 `AddClipboardFormatListener` **không `sleep`**, macOS `NSPasteboard.changeCount`), lọc `ConcealedType` / `ExcludeClipboardContentFromMonitorProcessing`, chống vòng lặp echo khi ghi clipboard từ xa.
   - Đóng cửa sổ chính về System Tray/Menu Bar và đo RAM thực tế.
3. **Prototype Android Client (Kotlin + Jetpack Compose):**
   - Gọi được hàm mã hóa/giải mã và truy vấn SQLCipher từ `sync-core.aar` qua UniFFI.
   - Thử nghiệm hoàn chỉnh luồng **Android Share Sheet (`ACTION_SEND`)** và **Quick Settings Tile** trên Android 14/15 mà không cần bất kỳ quyền hạn chế nào.
4. **Prototype Go WebSocket Relay + Chunked Streaming Stub:**
   - 1 binary Go chuyển tiếp `RelayFrame` giữa 2 client đã xác thực và nhận/trả streaming chunk 1 MiB mã hóa.
5. **Bộ kịch bản Benchmark & Tiêu chí Đạt/Không đạt (Go / No-Go Criteria):**

| Hạng mục kiểm chứng | Tiêu chí ĐẠT (Go) | Hành động nếu KHÔNG ĐẠT (No-Go) |
|---|---|---|
| **1. FFI & Cross-compile CI** | Build tự động `sync-core` cho Win, macOS, Android pass trên GitHub Actions; dung lượng `.aar` tăng thêm hợp lý (< 8 MB/ABI); không crash JNI khi chạy stress test 1,000 lần gọi. | Cân nhắc chuyển Shared Core sang Kotlin Multiplatform (KMP) hoặc tách Native (Option B). |
| **2. Desktop Idle RAM & Latency** | Tauri v2 khi ẩn về Tray (hủy WebView) tiêu thụ RAM nền thấp (mục tiêu < 60–80 MB); độ trễ từ lúc Copy đến lúc gói mã hóa rời socket < 50ms. | Nếu WebView2/WKWebView giữ RAM quá cao hoặc tray UX kém mượt, cân nhắc chuyển Desktop UI sang Native (WinUI 3 / SwiftUI). |
| **3. Streaming 100 MB File** | Gửi & nhận tệp 100 MB (100 chunks × 1 MiB) trên Desktop và Android tầm trung với đỉnh RAM tăng thêm < 32 MB, không OOM, hủy ngang (Cancel) dừng giải phóng tài nguyên trong < 1 giây. | Giảm kích thước chunk (ví dụ 512 KiB) hoặc giảm số luồng upload song song từ 3 xuống 1–2 trên Mobile. |
| **4. SQLCipher + FTS5 Search** | Tìm kiếm FTS5 trên 20,000 bản ghi tiếng Việt + tiếng Anh trả kết quả < 50ms (p95). | Tối ưu chỉ mục, phân trang hoặc tách bảng nội dung lớn sang lazy-load. |
| **5. Go Relay Concurrency** | 5,000 kết nối WebSocket đồng thời gửi tải mẫu chạy ổn định trên máy 2 vCPU / 2 GB RAM, không rò rỉ goroutine/RAM, p95 relay latency < 100ms. | Tối ưu buffer pool (`sync.Pool`), kiểm tra giới hạn file descriptor (`ulimit`) và kiến trúc shard Hub. |
