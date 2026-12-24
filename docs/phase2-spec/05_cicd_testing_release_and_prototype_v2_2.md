# PHẦN 5/6 (V2.2 — STANDALONE): CI/CD ARCHITECTURE, TEST STRATEGY, RELEASE PLAN & REPRODUCIBLE 6-GATE MTP

> **Phiên bản tài liệu:** `v2.2` (Bản hợp nhất hoàn chỉnh, độc lập — Standalone Engineering Handoff Package)  
> **Trạng thái:** Design-Only Specification — **CHƯA CÓ MÃ NGUỒN ĐƯỢC TRIỂN KHAI, CHƯA CÓ TEST NÀO ĐƯỢC THỰC THI, TẤT CẢ 6 MTP GATES ĐANG Ở TRẠNG THÁI `NOT STARTED` (KHÔNG ĐƯỢC COI LÀ PASSED).**

---

## 1. CI/CD ARCHITECTURE (STANDALONE V2.2)

### 1.1 Pipeline trên GitHub Actions (Native Runners)
```mermaid
flowchart LR
    subgraph PR["Pull Request Validation (ci-pr.yml)"]
        Lint["Lint & Format\n(cargo clippy, golangci-lint, eslint, ktlint)"]
        Proto["Protobuf Lint & Breaking Check\n(buf lint / buf breaking)"]
        CoreTests["Rust Crypto, Strict Wire TV-01..TV-18\n& SQLCipher FTS5 TC-DB-01..05 (Win/macOS/Linux)"]
        GoTests["Go Server + PostgreSQL 16 + Redis\n(go test -race + migrations + TV-06..TV-18)"]
        SecScan["SAST, SCA & Secret Scan\n(CodeQL, cargo-audit, govulncheck, gitleaks, Trivy)"]
    end

    subgraph Rel["Release Pipeline (SemVer Tag vX.Y.Z)"]
        CoreBuild["Build sync-core\n(Win x64, macOS arm64/x64, Android arm64-v8a & armeabi-v7a)"]
        Win["windows-latest\nTauri MSI + Azure Trusted Signing"]
        Mac["macos-15 (+ macos-15-intel nếu BLK-04)\nDMG + Developer ID + Apple Notarization"]
        And["ubuntu-latest\nGradle bundleRelease (.aab, R8) + Play Upload Key"]
        Srv["ubuntu-latest\nGo Multi-arch Distroless Docker + Cosign"]
        Supply["SBOM (CycloneDX) + SHA256SUMS\n+ Ed25519 Signed Updater Manifest"]
        CoreBuild --> Win & Mac & And
        Win & Mac & And & Srv --> Supply
    end
```

### 1.2 Cổng Kiểm soát Chất lượng & Chuỗi cung ứng
- **PR Gates bắt buộc:** `buf breaking`, 100% **`TV-01` → `TV-18`** (6 Golden + 12 Negative Strict Protobuf Vectors) khớp trên cả Rust và Go, 100% **`TC-DB-01` → `TC-DB-05`** (`PRAGMA foreign_keys = ON` + FTS5 triggers), migration PostgreSQL 16, và quét `gitleaks`, `Trivy`, `cargo-audit`, `govulncheck`.
- **Ký số & Đóng gói:** Windows (Azure Trusted Signing / EV Cert + RFC 3161 timestamp); macOS (Developer ID + Hardened Runtime + `notarytool` + `stapler`); Android (`.aab` bật R8 + Play App Signing); Server (Distroless non-root multi-arch Docker + `Cosign` + CycloneDX SBOM); Desktop Auto-Updater Manifest ký Ed25519 ngoại tuyến.

---

## 2. TEST STRATEGY (STANDALONE V2.2)

| Tầng kiểm thử | Phạm vi kiểm chứng | Công cụ |
|---|---|---|
| **1. Unit & Crypto Core** | `ARK`/`SEK_e`/`MEK(6-ctx)`/`FEK`/`CEK_i`, 3-DH+SAS, JWT EdDSA pinning, HLC clock-backwards, `ReplayWindow`, SQLCipher `PRAGMA foreign_keys=ON` & FTS5 (`TC-DB-01..05`). | `cargo test`, `go test -race`, `vitest`, `JUnit5` |
| **2. Golden & Negative Vectors** | `TV-01..TV-06` (Golden) & `TV-07..TV-18` (12 Negative Strict Protobuf cases) chạy chéo Rust ↔ Go. | `core/test-vectors/` |
| **3. Integration (PostgreSQL 16)** | Toàn bộ Ma trận Ủy quyền `/api/v1/*`, khóa đồng thời `users → devices → pairing_requests`, giao dịch nguyên tử `/keys/rotate` + rollback, Staging-First concurrent chunk upload (`200`/`409`), 10-state Quick Share transitions. | `Testcontainers (postgres:16-alpine, redis)` |
| **4. Platform E2E & Policy** | Desktop Win32/AppKit clipboard + echo + Offline Outbox + OS sensitive flags; Android 10–16 Share Sheet + 8 kịch bản `POST_NOTIFICATIONS`/FCM Fallback + UIDT (API 34–36) / short FGS (API 29–33). | Tauri WebDriver, Android Compose UI Test |
| **5. Security & Fuzzing** | Fuzzing `strict_wire` & Protobuf decoder (`cargo-fuzz`); Zero-Plaintext Disk/Log scan; Independent External Pentest trước Public Beta/GA. | `cargo-fuzz`, OWASP ZAP, External Pentest |
| **6. Chaos & Recovery** | Mất mạng đột ngột, sleep/wake, server crash/restart giữa chunk upload và giữa key rotation, storage failure simulation. | `toxiproxy` |
| **7. Reproducible Benchmarks** | Chạy chuẩn hóa theo phương pháp định lượng của **6 MTP Gates** bên dưới. | `criterion.rs`, `k6`, `bundletool`, OS profilers |

---

## 3. RELEASE AND DEPLOYMENT PLAN (STANDALONE V2.2)

### 3.1 Self-Hosted Deployment
- Đóng gói 1 tệp `docker-compose.yml` chuẩn gồm: `sync-server` (distroless, non-root), `postgres:16-alpine` (cơ sở dữ liệu duy nhất cho MVP), và cấu hình mẫu **Caddy** tự động cấp TLS 1.3.
- **Fail-Closed Startup:** Server từ chối khởi động nếu thiếu khóa ký JWT EdDSA, chuỗi kết nối PostgreSQL, hoặc biến môi trường bảo mật bắt buộc (không có bất kỳ mật khẩu mặc định nào).

### 3.2 Managed Cloud Deployment
- Edge Load Balancer (TLS 1.3 + Rate Limiting/DDoS) → Stateless Go API & Relay Pods (auto-scale) → Managed PostgreSQL 16 (Multi-AZ HA) + Managed Redis (Pub/Sub) + S3-compatible Object Storage (Lifecycle Policy tự xóa cứng sau 1 giờ bổ trợ cho Orphan Blob Sweeper của ứng dụng).
- Zero-Knowledge Observability: Chỉ thu thập metric hạ tầng (Prometheus/OpenTelemetry); cấm ghi nhận nội dung người dùng.

### 3.3 Staged Rollout & Rollback
- Internal Alpha → Closed Beta (Google Play Closed Testing + Signed Desktop) → Staged Production (`10% → 25% → 50% → 100%`, tự dừng nếu crash-free rate < 99.5%). Database migrations tuân thủ **expand-and-contract** để luôn rollback server không downtime.

---

## 4. REPRODUCIBLE 6-GATE MINIMUM TECHNICAL PROTOTYPE (MTP — GAP 10)

> **Trạng thái hiện tại của cả 6 Gates:** `NOT STARTED`. Không có Gate nào được phép đánh dấu `PASSED` khi chưa có **Evidence Artifacts** thực tế.

### Gate 1: Rust Cryptographic Core, Strict Protobuf & SQLCipher FTS5 (`Status: NOT STARTED`)
- **Preconditions:** Khởi tạo workspace Rust tối thiểu (`sync-crypto`, `sync-protocol`, `sync-storage`) kèm bộ vector `TV-01..TV-18`.
- **Hardware & OS:** GitHub Actions runners tiêu chuẩn (`ubuntu-latest` 4 vCPU / 16 GB RAM, `windows-latest` 4 vCPU / 16 GB RAM, `macos-15` Apple Silicon M1/M2).
- **Database & Benchmark Methodology:**
  - SQLCipher 4 (`PRAGMA foreign_keys = ON`, `PRAGMA journal_mode = WAL`, `cipher_page_size = 4096`).
  - Dataset cố định sinh tất định (seeded PRNG): **20,000 bản ghi** (15,000 text UTF-8 tiếng Việt/Anh trung bình 500 bytes, 3,000 image metadata, 2,000 `FILE_REF` kèm `file_names` và 1–5 tags ngẫu nhiên từ 500 tags).
  - Query workload: 100 truy vấn FTS5 đại diện (50 text, 25 filename, 25 tag; gồm cả từ có dấu/không dấu).
  - Đo tách biệt **Cold Cache** (mở kết nối mới, chưa truy vấn) và **Warm Cache** (**50 vòng warm-up**, sau đó **500 lần lặp đo**); tính `p50`, `p95`, `p99` bằng `criterion.rs`.
- **Expected Output & Acceptance Criteria:** 100% `TV-01..TV-18` và `TC-DB-01..TC-DB-05` pass giống nhau trên cả 3 OS; Warm FTS5 **p95 < 50ms**, Cold FTS5 **p95 < 150ms**.
- **Evidence Artifacts:** JUnit/Cargo test logs từ 3 OS, JSON report `criterion.rs` (p50/p95/p99), SQLite query plan `EXPLAIN QUERY PLAN`.
- **Failure Classification & GO/NO-GO:** Bất kỳ sai lệch vector hoặc lỗi FK/trigger nào = **CRITICAL NO-GO**; p95 > 50ms = **PERFORMANCE NO-GO** (tối ưu schema/tokenizer trước khi tiếp tục).

### Gate 2: UniFFI Integration with Kotlin & Per-ABI Download Size (`Status: NOT STARTED`)
- **Preconditions:** Gate 1 = GO; cài đặt Android NDK, `cargo-ndk`, Gradle và `bundletool`.
- **Release ABIs:** Hỗ trợ chính thức 2 ABI release cho Android: **`arm64-v8a`** và **`armeabi-v7a`** (đo độc lập từng ABI).
- **Measurement Procedure:**
  1. Build **Baseline AAB** (app Kotlin Compose tối giản **chưa** nhúng `sync-core`) → chạy `bundletool build-apks` & `bundletool get-size total` cho từng ABI (`arm64-v8a`, `armeabi-v7a`).
  2. Build **Integrated AAB** (cùng app đó đã nhúng `sync-core.aar` release đã `strip --strip-unneeded`) → đo `bundletool get-size total` cho từng ABI.
  3. Tính **Incremental User Download Size** = `Integrated - Baseline` cho từng ABI (báo cáo kèm kích thước `.so` thô để tham khảo, **không** chỉ báo cáo `.so`).
  4. Chạy 1,000 vòng gọi FFI stress test (SAS Pairing, giải mã `TV-02`, CRUD SQLCipher, giải mã chunk) trên thiết bị vật lý ARM64 (RAM ≤ 6 GB) & Emulator API 35.
- **Acceptance Criteria:** Incremental download size **< 8 MB cho mỗi ABI**; 0 JNI crash; không rò rỉ bộ nhớ tăng tuyến tính qua 1,000 vòng trên Android Profiler.
- **Evidence Artifacts:** Output `bundletool get-size total` (Baseline vs Integrated cho từng ABI), Android Profiler heap dump, CI build log.
- **Failure Classification & GO/NO-GO:** Crash JNI hoặc kích thước vượt ngưỡng không tối ưu được (`LTO`/`opt-level="z"`) → **NO-GO** (cân nhắc KMP hoặc Option B).

### Gate 3: Tauri v2 Desktop Clipboard, Privacy & Offline Outbox (`Status: NOT STARTED`)
- **Preconditions:** Gate 1 = GO.
- **Platform Support & MTP Test Matrix (Giải quyết rõ phạm vi):**
  - **Mandatory MVP & Mandatory MTP Test Targets:** Windows 10/11 (`x64`), macOS 13+ (`arm64` Apple Silicon).
  - **Conditional Target:** Intel macOS (`x86_64`) — **Mandatory MTP Test Target** nếu `BLK-04` giữ Universal Binary; **Out of Scope** nếu `BLK-04` chốt `arm64`-only.
  - **Best-Effort (Không chặn MTP):** Windows 11 `ARM64` (chạy thử nếu có thiết bị, không chặn Gate 3).
- **Repeatable Profiling Methodology:** Khởi chạy bản release Tauri v2, đo 3 mốc sau khi ổn định 60 giây: (a) Cửa sổ mở, (b) Đóng cửa sổ về Tray (WebView bị hủy), (c) Sau 10 chu kỳ mở/đóng liên tiếp. Windows dùng PerfMon `Private Working Set`; macOS dùng `footprint` `Physical Footprint`. Chạy 50 chu kỳ copy/write tự động đo độ trễ copy→`EncryptedEnvelope`, kiểm tra 0 echo, kiểm tra OS sensitive flags, và kiểm tra Offline Outbox (ngắt mạng, copy 25 mục + 1 mục 12 MiB → xác minh giữ 20 mục mới nhất, mục 12 MiB vào History + hiện cảnh báo, reconnect gửi FIFO).
- **Acceptance Criteria:** RAM nền ở Tray **< 80 MB** (sau 10 chu kỳ mở/đóng không tăng trôi > 10%); CPU chờ **< 1%**; copy→encrypt **p95 < 50ms**; 0 echo; 100% pass Outbox & Privacy tests.
- **Evidence Artifacts:** PerfMon CSV / `footprint` logs, latency percentiles, screen/log capture cho Privacy & Outbox tests.
- **Failure Classification & GO/NO-GO:** RAM nền > 120 MB hoặc rò rỉ WebView nghiêm trọng → **NO-GO** cho Tauri (chuyển Desktop UI sang Native WinUI 3 / SwiftUI, giữ `sync-core`).

### Gate 4: Android 10–16 Compliance, Notification Fallback & UIDT (`Status: NOT STARTED`)
- **Preconditions:** Gate 2 = GO; có Firebase project test (`BLK-07`).
- **Test Environments (Phủ đủ dải API):**
  - Android 10–13 (API 29–33): tối thiểu 1 thiết bị/emulator API 30 và 1 API 33 (kiểm thử `WorkManager` + short FGS fallback & `POST_NOTIFICATIONS`).
  - Android 14 (API 34), Android 15 (API 35) và **Android 16 (API 36)**: kiểm thử **UIDT**, Expedited `WorkManager` và `dataSync` restrictions.
  - Tối thiểu 1 thiết bị vật lý OEM phổ biến (Pixel + Samsung/Xiaomi nếu có) để ghi nhận giới hạn OEM.
- **Test Procedure (Đủ 8 kịch bản GAP 01 & GAP 02):**
  1. `POST_NOTIFICATIONS` = **Granted**: gửi 20 bản tin từ Desktop trong trạng thái Doze → xác minh `onMessageReceived()` hiện thông báo ngay, Expedited `WorkManager` kéo `pending_envelopes`, mở app bấm Copy thành công; ghi nhận `RemoteMessage.getPriority()` vs `getOriginalPriority()` *(lưu ý: kết quả test pass **KHÔNG** chứng minh FCM không bao giờ bị deprioritize ngoài thực tế sản xuất)*.
  2. `POST_NOTIFICATIONS` = **Denied** và **Disabled in Settings**: xác minh client cập nhật `notification_permission_state` lên server, server **ngừng** gửi High-Priority FCM, bản tin vẫn giữ trong `pending_envelopes`, người dùng mở app thấy banner giải thích và kéo thành công bằng nút **Sync Now**.
  3. **FCM Delayed / Dropped:** Giả lập chặn FCM → xác minh Manual Pending Inbox pull hoạt động bình thường.
  4. **Quick Share File Transfer:** Gửi/nhận tệp 20 MiB trên API 30/33 (short FGS tự dừng sau khi xong) và API 34/35/36 (**UIDT** + hủy từ System Task Manager gọi `onStopJob()`).
- **Acceptance Criteria:** 100% kịch bản hoạt động đúng chính sách OS; 0 quyền bị hạn chế (`READ_LOGS`/Shizuku/overlay); `GET /api/v1/devices` hiển thị `PUSH_REGISTERED` khi app nền.
- **Evidence Artifacts:** `adb logcat` (đã ẩn danh), manifest permissions dump, video/screenshot UX trên API 30/33/34/35/36, ghi chú giới hạn OEM.
- **Failure Classification & GO/NO-GO:** Bất kỳ crash FGS/UIDT (`ForegroundServiceStartNotAllowedException`) hoặc vi phạm chính sách nào = **CRITICAL NO-GO**.

### Gate 5: Go WebSocket Relay, PostgreSQL 16, JWT EdDSA & Restart Recovery (`Status: NOT STARTED`)
- **Preconditions:** Gate 1 = GO.
- **Baseline Clarification:** Máy chủ thử nghiệm **2 vCPU / 2 GB RAM** Linux VM là **ngưỡng tối thiểu cố ý bị giới hạn (intentionally constrained minimum baseline)** dùng cho self-hosted/đo hiệu năng cơ bản, **KHÔNG** phải khuyến nghị cấu hình triển khai Production Cloud và không được dùng để cam kết khả năng scale production vô hạn.
- **Exact Load Test Configuration:**
  - Server VM: 2 vCPU / 2 GB RAM chạy `sync-server` + `postgres:16-alpine` (max connections = 50, Go `pgxpool` max = 25) + `redis:7-alpine` (256 MB `maxmemory`), **bật đầy đủ TLS 1.3** (chứng chỉ thật/private CA).
  - Load Generator: máy riêng biệt (≥ 4 vCPU) trong cùng LAN/VPC để không bóp nghẽn client.
  - Distribution: **5,000 kết nối WebSocket đồng thời** (1,667 users × **fan-out cố định 3 thiết bị/user**), tốc độ tổng **500 messages/giây** phân bổ đều (10 KiB encrypted payload/msg → 1,000 deliveries/giây ra mạng), duy trì liên tục **30 phút**.
  - Kiểm thử bổ sung: (a) `TV-06..TV-18` phía Go, (b) JWT EdDSA negative tests (`alg:none`, `HS256`, expired, `kid` rotation), (c) WS Directional Authz spoofing tests, (d) Pairing vs `/keys/rotate` concurrent lock test & DB error rollback, (e) **Server Restart Test** giữa tải (kill -TERM & start lại → đo thời gian reconnect toàn bộ 5,000 clients & xác minh `ROTATION_PENDING` giữ nguyên).
- **Metrics & Acceptance Criteria:**
  - Delivery success rate **≥ 99.99%** (không tính cửa sổ restart); **p50 < 30ms, p95 < 100ms, p99 < 250ms** (đo client-to-client có đồng bộ NTP).
  - Server CPU < 85% trung bình; RAM ổn định (không tăng đơn điệu sau phút thứ 5), goroutine count trở về baseline sau khi đóng 5,000 kết nối.
  - Backpressure: 50 slow consumers giả lập không làm ảnh hưởng latency của 4,950 kết nối khỏe mạnh.
  - 100% security/concurrency/restart tests pass.
- **Evidence Artifacts:** Báo cáo `k6`/custom loadgen (p50/p95/p99, throughput, error rate), Prometheus/pprof CPU/RAM/goroutine graphs, PostgreSQL pool stats, restart recovery log.
- **Failure Classification & GO/NO-GO:** Rò rỉ goroutine/RAM, deadlock DB, hoặc lỗ hổng Authz = **CRITICAL NO-GO**.

### Gate 6: Streaming File Transfer (100 MiB), Concurrency & Orphan Cleanup (`Status: NOT STARTED`)
- **Preconditions:** Gates 2, 3, 4, 5 = GO.
- **Test Environments:** Phủ đủ mọi nền tảng có trong tiêu chí MVP: Windows 11 (`x64`), macOS (`arm64`, và `x86_64` nếu `BLK-04`), Android vật lý ARM64 (RAM ≤ 6 GB), Go Server + MinIO (S3-compatible) + `toxiproxy` (giả lập 4G, 2% packet loss).
- **Memory Measurement Methodology (Tách riêng Client & Server):**
  - Định nghĩa **Baseline Memory:** Mức bộ nhớ trung bình trong 30 giây ở trạng thái nghỉ trước khi bắt đầu truyền.
  - **Primary Metric (OS/Profiler Peak):** Windows `PeakWorkingSetSize` / ETW heap peak; macOS `footprint` peak; Android Studio Memory Profiler Native Heap + Total PSS peak; Go Server `runtime.MemStats.HeapInuse` & container cgroup `memory.peak`.
  - **Supplementary Metric:** Lấy mẫu 1 Hz xuyên suốt quá trình truyền để dựng đồ thị theo thời gian.
- **Mandatory Test Scenarios:**
  1. Truyền tệp **100 MiB** (100 chunks × 1 MiB) Win ↔ Android và Win ↔ macOS; xác minh `file_sha256` khớp 100% và gắn thành công MotW/Quarantine.
  2. **Concurrent Upload & Strict Idempotency:** Bắn đồng thời 2 `PUT` cho cùng `(file_id, chunk_index = 40)` với cùng digest (1 trả `201`, 1 trả `200`, 0 staging blob mồ côi) và 1 `PUT` với digest khác (phải trả `409 CHUNK_DIGEST_MISMATCH`, không ghi đè).
  3. **Interrupted Upload, Storage Failure & Server Restart:** Ngắt kết nối mạng ở chunk 50 (retry thành công); giả lập lỗi ghi Object Storage ở chunk 60 (DB không ghi bản ghi lỗi); **restart server** giữa chừng khi có 1 phiên bị `CANCELLED` và 1 phiên quá `expires_at` → xác minh Orphan Blob Sweeper sau khi khởi động lại xóa **100%** staging & chunk blobs.
  4. **Terminal States:** Kiểm chứng đủ `COMPLETED`, `COMPLETED_WITH_DECLINES`, `DECLINED`, `CANCELLED`, `EXPIRED`.
- **Acceptance Criteria:** Đỉnh RAM tăng thêm (`OS Peak - Baseline`) **< 32 MB** trên mọi Client và **< 64 MB** trên Go Server (cho 1 phiên 100 MiB); 0 OOM; 100% pass concurrency/idempotency/state/cleanup tests; **0** orphan blobs còn sót sau chu kỳ sweeper.
- **Evidence Artifacts:** Biểu đồ profiler peak + 1 Hz CSV (Client & Server riêng), MinIO/FS bucket listing trước & sau sweeper, HTTP trace cho `201`/`200`/`409`.
- **Failure Classification & GO/NO-GO:** OOM, ghi đè chunk sai digest, hoặc còn sót orphan blobs sau restart = **CRITICAL NO-GO**.
