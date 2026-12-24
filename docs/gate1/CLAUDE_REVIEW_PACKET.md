# CLAUDE INDEPENDENT TECHNICAL & SECURITY REVIEW PACKET — GATE 1 (`ClipCascade` Hardening)

> **Mục đích:** Cung cấp đầy đủ ngữ cảnh, danh sách tệp thay đổi, lệnh kiểm thử và câu hỏi rủi ro để Claude thực hiện rà soát độc lập (independent review) nhánh `feat/gate1-security-hardening` của `ClipCascade`.

---

## 1. Bối cảnh & Ranh giới Pháp lý (`BLK-01`)
- **Hướng đi:** Tái sử dụng và gia cố trực tiếp kho mã nguồn `https://github.com/Sathvik-Rao/ClipCascade` (nhánh `feat/gate1-security-hardening`, gốc `main@2f027d8`), **không** viết lại từ đầu.
- **Giấy phép gốc:** `GPL-3.0` (giữ nguyên toàn bộ `LICENSE`, copyright và attribution). **Blocker `BLK-01` vẫn đang mở** — tuyệt đối không coi bản fork này là sản phẩm thương mại mã nguồn đóng khi chưa có phê duyệt pháp lý.

## 2. Danh sách Tệp đã Sửa & Lý do Thay đổi
1. `ClipCascade_Server/ClipCascade_Backend/src/main/java/com/acme/clipcascade/config/P2PWebSocketHandler.java` — Chặn giả mạo `fromPeerId` và tự gửi signaling tới chính mình.
2. `ClipCascade_Server/ClipCascade_Backend/src/main/java/com/acme/clipcascade/model/ClipboardData.java` — Redact `payload` trong `toString()` tránh lộ nội dung clipboard vào log server.
3. `ClipCascade_Server/ClipCascade_Backend/src/main/java/com/acme/clipcascade/controller/BinaryClipboardController.java` — Kiểm tra `metadata.isObject()` và chặn `contentSizeBytes > properties.getMaxMessageSizeInBytes()`.
4. `ClipCascade_Desktop/src/utils/binary_protocol.py` — Thêm `is_safe_filename()` (chặn Windows reserved device names, control chars, >255B, trailing dot/space) và chặn `isFragmented=True` mâu thuẫn trong `decode_frame()`.
5. `ClipCascade_Desktop/src/core/config.py` — Thêm `redacted_summary()` và đặt `os.chmod(0o600)` trên POSIX cho file `DATA`.
6. `ClipCascade_Desktop/src/clipboard/clipboard_monitor_win.py` — Bỏ qua clipboard gắn cờ `ExcludeClipboardContentFromMonitorProcessing` / `CanIncludeInClipboardHistory == 0`.
7. `ClipCascade_Mobile/src/BinaryProtocol.js` & `ClipCascade_Server/.../static/assets/js/binary-protocol.js` — Đồng bộ hardening `isSafeFilename()` & `decodeFrame()` và giữ byte-for-byte identical.
8. **New Test Files:**
   - `ClipCascade_Desktop/src/tests/test_gate1_security.py` (10 tests — **PASS**)
   - `ClipCascade_Mobile/src/__tests__/binary_protocol_security.test.mjs` (5 tests — **PASS**)
   - `ClipCascade_Server/ClipCascade_Backend/src/test/java/com/acme/ClipCascade/SecurityHardeningTests.java` (3 JUnit 5 tests — **CHƯA CHẠY LOCAL DO THIẾU JDK 21**)

## 3. Lệnh Chạy Kiểm thử Cục bộ
```powershell
cd c:\Users\ADMIN\Documents\ClipSync\ClipCascade

# 1. Desktop Python security & independent crypto KAT tests (Đã chạy: 10 passed)
python -m pytest -v ClipCascade_Desktop/src/tests/test_gate1_security.py

# 2. Mobile & Web UI CCB1 security + byte-for-byte parity tests (Đã chạy: 5 passed)
node --test ClipCascade_Mobile/src/__tests__/binary_protocol_security.test.mjs

# 3. Server JUnit 5 tests (Yêu cầu JDK 21 — chưa chạy trên máy hiện tại)
cd ClipCascade_Server\ClipCascade_Backend
.\mvnw.cmd test -Dtest=SecurityHardeningTests
```

## 4. Các đường dẫn mã nhạy cảm cần Claude soi kỹ
- `P2PWebSocketHandler.java` (L255–325): Kiểm tra concurrency lock (`userLocks`), xử lý khi `fromPeerId` là non-string JSON node (`asText()`), và khả năng bypass qua `handleBinaryMessage`.
- `BinaryClipboardController.java` (L29–58): Kiểm tra constructor injection mới (`ClipCascadeProperties`) có làm vỡ bất kỳ test/bean wiring nào của Spring Boot khi `app.p2p.enabled=false` không; kiểm tra sự khác biệt giữa `contentSizeBytes` khai báo và `data.length` thực tế.
- `clipboard_monitor_win.py` (L18–68): Kiểm tra việc gọi `OpenClipboard()`/`CloseClipboard()` 2 lần liên tiếp (1 lần kiểm tra sensitive, 1 lần đọc data) có tạo cửa sổ race condition nhỏ với app khác đang giữ clipboard hay không.
- `binary_protocol.py` & `BinaryProtocol.js`: Kiểm tra `is_safe_filename` với Unicode normalization, tên tệp có nhiều dấu chấm (ví dụ `CON.tar.gz`), và tính tương thích ngược giữa Desktop Python và Mobile/Web JS.

## 5. Vấn đề tồn đọng & Quyết định kiến trúc chưa chốt
1. **Desktop `use_keyring=False` mặc định** (plaintext AES key trong `DATA`).
2. **Hardcoded H2 DB password & `admin/admin123`** trên Server.
3. **Android `READ_LOGS`/Shizuku/overlay** cần thiết kế lại cho Google Play.
4. **Thiếu AAD, Replay Protection, Per-Device Revocation và Local History (SQLCipher/FTS5)** so với mục tiêu V2.2.
5. **Licensing Blocker `BLK-01` (`GPL-3.0`)** chưa được giải quyết.
