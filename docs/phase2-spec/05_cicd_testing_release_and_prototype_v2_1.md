# PHẦN 5/5 (V2.1): CI/CD ARCHITECTURE, TEST STRATEGY, RELEASE PLAN & IMPROVED 6-GATE MTP

> **Phiên bản tài liệu:** `v2.1` (Hiệu chỉnh có mục tiêu từ `v2.0` theo Phase 2.2 Technical Corrections)  
> **Trạng thái:** Design-Only Specification — **CHƯA CÓ MÃ NGUỒN ĐƯỢC TRIỂN KHAI, CHƯA CÓ TEST NÀO ĐƯỢC CHẠY, TẤT CẢ 6 MTP GATES ĐANG Ở TRẠNG THÁI `NOT STARTED` (KHÔNG PHẢI PASSED).**

---

## DELIVERABLE 12, 13 & 14: CI/CD, TEST STRATEGY & RELEASE PLAN (CẬP NHẬT V2.1)

*(Giữ nguyên kiến trúc CI/CD, Test Strategy và Release Plan từ v2.0 với các bổ sung mục tiêu sau)*:
1. **CI Negative Protocol Vectors:** Workflow `ci-pr.yml` chạy trọn bộ **`TV-01` → `TV-12`** (bao gồm 6 negative vectors Strict Protobuf Parsing: duplicate singular, duplicate oneof, unknown fields, non-minimal varints, invalid UUID, malformed UTF-8) trên cả Rust và Go.
2. **CI SQLCipher FTS5 Verification:** Bắt buộc chạy bộ test `TC-DB-01` → `TC-DB-05` xác minh `PRAGMA foreign_keys = ON`, `INSERT`/`UPDATE`/`DELETE`, **tag rename**, **tag deletion** và **bulk delete**.
3. **macOS Architecture Policy:** Nếu giữ mục tiêu **Universal Binary (`arm64` + `x86_64`)**, CI Release và MTP Gate 3 bắt buộc có runner/thiết bị kiểm thử cho cả Apple Silicon (`macos-15`) và Intel (`macos-15-intel`). Nếu không có thiết bị/nhu cầu Intel Mac, phải ra quyết định chính thức chuyển sang `arm64`-only trước Sprint 1.
4. **Android Target Coverage:** Bổ sung kiểm thử trên **Android 14 (API 34), Android 15 (API 35) và Android 16 (API 36)** cho FCM High-Priority + Immediate Notification, Expedited `WorkManager` và User-Initiated Data Transfer Jobs (`UIDT`).

---

## MINIMUM TECHNICAL PROTOTYPE (MTP) — 6 CỔNG KIỂM CHỨNG ĐỘC LẬP (V2.1)

> **Trạng thái hiện tại của toàn bộ 6 Gates:** `NOT STARTED` (Chưa triển khai, chưa thực thi).

### Gate 1: Rust Cryptographic Core, Strict Protobuf & SQLCipher FTS5 (`Status: NOT STARTED`)
- **Môi trường kiểm thử:** GitHub Actions runners (`ubuntu-latest`, `windows-latest`, `macos-15`).
- **Phạm vi kiểm chứng:**
  - `TV-01` → `TV-06` (bao gồm `MEK` 6 tham số ngữ cảnh và `recovery_blob` AES-GCM).
  - Negative vectors `TV-07` → `TV-12` (Strict Protobuf Wire-Format Validator).
  - SQLCipher `PRAGMA foreign_keys = ON` + `TC-DB-01` → `TC-DB-05` (INSERT, UPDATE, DELETE, tag rename, tag deletion, bulk delete) trên 20,000 bản ghi.
- **Tiêu chí GO:** 100% `TV-01..TV-12` và `TC-DB-01..TC-DB-05` pass giống nhau trên cả 3 OS; FTS5 p95 < 50ms.

### Gate 2: UniFFI Integration with Kotlin (`Status: NOT STARTED`)
- **Môi trường kiểm thử:** Android Emulator (API 34/35/36) + tối thiểu 1 thiết bị Android vật lý ARM64 (RAM ≤ 6 GB), Gradle + Android NDK.
- **Phương pháp đo kích thước Per-ABI (Cập nhật V2.1):**
  - Build release đã strip debug symbols (`strip --strip-unneeded`) cho từng ABI độc lập (`arm64-v8a` và `armeabi-v7a`).
  - Báo cáo riêng biệt: (a) kích thước `libsync_core.so` chưa nén cho từng ABI, (b) kích thước nén trong `.aab` cho từng ABI, và (c) phần tăng thêm của APK tải xuống trên thiết bị người dùng cuối (dùng `bundletool get-size total`).
- **Tiêu chí GO:** Kích thước tải xuống tăng thêm **< 8 MB cho mỗi ABI**; 1,000 vòng gọi FFI stress test không crash JNI, không rò rỉ bộ nhớ trên Android Profiler.

### Gate 3: Tauri v2 Desktop Clipboard Integration (`Status: NOT STARTED`)
- **Môi trường kiểm thử (Cập nhật V2.1):**
  - Windows 11 (x64).
  - macOS 14/15 trên **Apple Silicon (`arm64`)**.
  - **Intel macOS (`x86_64`)** (máy thật hoặc runner `macos-15-intel`) **BẮT BUỘC** nếu sản phẩm giữ mục tiêu Universal Binary trong MVP.
- **Phương pháp đo:** Đo Private Working Set (Windows) / Physical Footprint (macOS) ở 3 trạng thái: cửa sổ mở, ngay sau khi đóng về Tray, và sau 10 chu kỳ đóng/mở; đo latency copy→encrypt; kiểm tra Desktop Offline Outbox (20 mục / 10 MiB / TTL 15m).
- **Tiêu chí GO:** RAM nền sau khi đóng cửa sổ về Tray **< 80 MB**; CPU chờ **< 1%**; copy→encrypt **p95 < 50ms**; 0 vòng lặp echo trong 50 chu kỳ; 100% chặn cờ nhạy cảm OS và ứng dụng loại trừ trên cả Win & macOS (cả Intel nếu trong scope).

### Gate 4: Android Share Sheet, FCM & UIDT Compliance — API 34, 35 & 36 (`Status: NOT STARTED`)
- **Môi trường kiểm thử (Cập nhật V2.1):** Thiết bị/emulator chạy **Android 14 (API 34), Android 15 (API 35) và Android 16 (API 36)** với chế độ tiết kiệm pin mặc định và trạng thái Doze.
- **Phạm vi kiểm chứng:**
  - Gửi qua Android Share Sheet (`SEND`/`SEND_MULTIPLE`) & Quick Settings Tile.
  - Nhận qua **High-Priority FCM (không plaintext)** → hiển thị ngay **user-visible notification** (xác minh không bị FCM deprioritize sau 20 lần gửi liên tiếp) + **Expedited `WorkManager`** kéo `pending_envelopes` → lưu SQLCipher (`is_pending = 1`) → mở app bấm Copy.
  - Truyền tệp chủ động bằng **User-Initiated Data Transfer Job (`UIDT`)** trên Android 14–16 (không dùng `dataSync` FGS chạy dài hoặc khởi chạy từ `BOOT_COMPLETED`).
- **Tiêu chí GO:** Toàn bộ 3 luồng hoạt động ổn định trên cả API 34, 35 và 36; không yêu cầu bất kỳ quyền bị hạn chế nào; xác nhận trạng thái thiết bị trên Server hiển thị đúng `PUSH_REACHABLE` khi app không ở foreground.

### Gate 5: Go WebSocket Relay, PostgreSQL 16, Authz & Restart Recovery (`Status: NOT STARTED`)
- **Môi trường & Phương pháp Load Test cụ thể (Cập nhật V2.1):**
  - Hạ tầng thử nghiệm: Linux VM 2 vCPU / 2 GB RAM chạy `sync-server` + `postgres:16-alpine` + `redis:7-alpine`, **bật đầy đủ TLS 1.3** (không đo trên plaintext WS).
  - **Tải tiêu chuẩn:** 5,000 kết nối WebSocket đồng thời (1,667 users × **fan-out trung bình 3 thiết bị/user**), tổng tốc độ **500 messages/giây** (kích thước payload 10 KiB đã mã hóa), duy trì liên tục trong **30 phút**.
  - **Đo độ trễ:** Ghi nhận **p50, p95, p99 end-to-end relay latency** (từ lúc client gửi khung đến lúc 2 thiết bị nhận khác nhận được khung).
  - **Kiểm thử bảo mật & Restart:**
    - Chạy `TV-06` → `TV-12` (Strict Protobuf Validator phía Go).
    - Kiểm thử Directional Frame Authorization (client giả mạo `actor_device_id`, `PresenceUpdate`, `KeyRotationNotice` phải bị từ chối).
    - Kiểm thử giao dịch nguyên tử `/api/v1/keys/rotate` (giả lập lỗi DB giữa chừng → xác minh rollback sạch cả `recovery_blob` lẫn `current_key_epoch`).
    - **Server Restart Test:** Khởi động lại `sync-server` giữa tải → xác minh client tự reconnect sạch, trạng thái `ROTATION_PENDING` và phiên thu hồi vẫn được giữ nguyên từ PostgreSQL.
- **Tiêu chí GO:** Duy trì 30 phút không crash, không rò rỉ goroutine/RAM sau khi ngắt tải; **p95 < 100ms, p99 < 250ms** dưới TLS 1.3; 100% kiểm thử phân quyền, rollback và restart pass.

### Gate 6: Streaming File Transfer (100 MiB), Idempotency & Orphan Cleanup (`Status: NOT STARTED`)
- **Môi trường & Phương pháp đo RAM cụ thể (Cập nhật V2.1):**
  - Windows 11 x64, Android vật lý (RAM ≤ 6 GB), Go Server + MinIO/Local Encrypted Storage + `toxiproxy` (giả lập 4G, mất gói 2%).
  - **Phương pháp đo đỉnh RAM (1 Hz sampling suốt quá trình truyền 100 MiB):**
    - *Windows:* Process `Private Working Set` lấy mẫu mỗi 1 giây qua PerfMon/ETW (so sánh `peak - baseline`).
    - *macOS:* `Physical Footprint` qua `footprint`/`vmmap` (so sánh `peak - baseline`).
    - *Android:* `Native Heap + Total PSS` lấy mẫu mỗi 1 giây qua `adb shell dumpsys meminfo <pkg>` + Android Studio Memory Profiler.
  - **Kịch bản kiểm thử bắt buộc:**
    1. Truyền tệp 100 MiB (100 chunks × 1 MiB) Win ↔ Android.
    2. **Chunk Retry Idempotency:** Retry chunk 40 với **cùng `X-Chunk-SHA256`** → trả `200 OK`; thử gửi lại chunk 40 với **khác `X-Chunk-SHA256`** → server phải trả **`409 Conflict`**, không ghi đè blob.
    3. **Cancel & Server Restart Cleanup:** Hủy phiên ở chunk 60 (và 1 phiên khác cho **khởi động lại server giữa chừng** rồi chờ hết TTL) → xác minh background sweeper sau khi server khởi động lại tự động xóa **100%** orphan chunk blobs trên storage.
- **Tiêu chí GO:** Đỉnh RAM tăng thêm (`peak - baseline`) **< 32 MB** trên cả Desktop và Android, không OOM; `file_sha256` khớp 100%; `409 Conflict` hoạt động chính xác; **0** tệp chunk mồ côi còn sót trên đĩa/S3 sau Cancel hoặc Server Restart + TTL.
