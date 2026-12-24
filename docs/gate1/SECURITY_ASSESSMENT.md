# GATE 1 — SECURITY ASSESSMENT (`ClipCascade`)

> **Phạm vi:** Đánh giá mật mã, giao thức, lưu trữ, xác thực và rủi ro nền tảng trực tiếp trên mã nguồn `ClipCascade` (`main@2f027d8` + bản vá `feat/gate1-security-hardening`).

---

## 1. Đánh giá Mật mã & E2EE hiện có
- **Thuật toán & Tham số đã xác minh từ mã nguồn:**
  - *Dẫn xuất khóa E2EE (Client-side):* `PBKDF2-HMAC-SHA256`, `iterations = 664,937`, `dklen = 32` (256-bit), `salt = (username + password + config.salt).encode("utf-8")` (`ClipCascade_Desktop/src/utils/cipher_manager.py` L21–30).
  - *Mã hóa nội dung (Client-side):* `AES-256-GCM` (`PyCryptodome` trên Desktop; `react-native-aes-gcm-crypto` và native chunked cipher trên Android). Nonce ngẫu nhiên (16B PyCryptodome / 12B Android), tag 16B.
  - *Băm mật khẩu đăng nhập:* Client băm `SHA3-512` (hex) → Server băm lớp 2 bằng `BCrypt($2B, cost=12)` cắt 72 ký tự (`HashConfig.java` L16–47).
- **Server có đọc được plaintext không?**
  - **KHÔNG** khi `cipher_enabled = True` (mặc định). **CÓ** nếu client tắt `cipher_enabled = False` (server không cưỡng chế E2EE).
- **Lỗ hổng mật mã & quản lý khóa tồn đọng (chưa thay đổi ở Gate 1 để giữ tương thích ngược):**
  1. **Thiếu AAD & Replay Protection:** `AES-GCM` không dùng AAD gắn metadata/sender và không có timestamp/sequence chống replay.
  2. **Khóa tĩnh dùng chung cho mọi thiết bị:** Không có khóa riêng theo thiết bị, không thể thu hồi mật mã 1 thiết bị nếu không đổi mật khẩu tài khoản.
  3. **Salt mặc định tất định:** Khi `salt == ""` (mặc định), salt phụ thuộc hoàn toàn vào `username + password`.

## 2. Những lỗ hổng ĐÃ ĐƯỢC VÁ trong Gate 1 (kèm bằng chứng test)
1. **[HIGH — ĐÃ VÁ] Giả mạo `fromPeerId` trong P2P Signaling (`P2PWebSocketHandler.java`):** Đã xác thực `fromPeerId` khớp chính xác `userSessionsUUID.get(session.getId())` và chặn tự gửi chính mình. *(Test: `SecurityHardeningTests.p2pWebSocketHandlerDropsSpoofedFromPeerId`)*.
2. **[MEDIUM — ĐÃ VÁ] Rò rỉ nội dung clipboard trong `ClipboardData.toString()` (`ClipboardData.java`):** Đã ẩn hoàn toàn `payload`, chỉ in `[REDACTED len=N]` và tên khóa metadata. *(Test: `SecurityHardeningTests.clipboardDataToStringRedactsPayload`)*.
3. **[MEDIUM — ĐÃ VÁ] Thiếu kiểm tra kích thước `contentSizeBytes` tối đa ở `BinaryClipboardController.java`:** Đã kiểm tra `size <= properties.getMaxMessageSizeInBytes()` và `metadata.isObject()`. *(Test: `SecurityHardeningTests.binaryClipboardControllerRejectsOversizedAndMalformedFrames`)*.
4. **[HIGH — ĐÃ VÁ] Lọc tên tệp nguy hiểm & khung phân mảnh mâu thuẫn trên `CCB1` (`binary_protocol.py`, `BinaryProtocol.js`, `binary-protocol.js`):** Đã chặn Windows reserved device names (`CON`, `PRN`, `AUX`, `NUL`, `COM1..9`, `LPT1..9`), ký tự điều khiển `< 0x20`, tên > 255 byte, dấu chấm/khoảng trắng cuối tên, và `isFragmented: true` thiếu `totalFragments`. *(Test: 10/10 pytest + 5/5 node tests PASS)*.
5. **[HIGH — ĐÃ VÁ] Đồng bộ nhầm mật khẩu trên Windows (`clipboard_monitor_win.py`):** Đã kiểm tra định dạng chuẩn Windows `ExcludeClipboardContentFromMonitorProcessing` và `CanIncludeInClipboardHistory == 0`.
6. **[MEDIUM — ĐÃ VÁ] Quyền truy cập file `DATA` trên POSIX & redaction cấu hình (`core/config.py`):** Đã đặt `chmod 0600` trên POSIX và thêm `Config.redacted_summary()`.

## 3. Các vấn đề Bảo mật & Pháp lý CHƯA GIẢI QUYẾT (Open Findings)
- **[CRITICAL — OPEN] Desktop `use_keyring = False` mặc định:** Lưu `hashed_password` (AES key) và `JSESSIONID` plaintext trong `DATA` (`core/config.py` L40). Cần chiến lược migration để bật mặc định mà không làm mất phiên người dùng cũ.
- **[CRITICAL — OPEN] Hardcoded default H2 DB password & `admin/admin123`:** Tồn tại trong `application.properties`, `ClipCascadeProperties.java`, `ServerConstants.java`.
- **[CRITICAL — OPEN] Android `READ_LOGS` / Shizuku / `ClipboardFloatingActivity` & `usesCleartextTraffic="true"`:** Rủi ro bảo mật và không tương thích chính sách Google Play.
- **[HIGH — OPEN] `/update-password` không yêu cầu mật khẩu cũ (`ClipCascadeController.java` L490):** Cần thêm xác minh `currentPassword` (yêu cầu đồng bộ cập nhật Web UI).
- **[HIGH — OPEN] Session timeout mặc định 1 năm (`525960m`) & không thu hồi từng thiết bị.**
- **[CRITICAL — LEGAL BLOCKER `BLK-01`] Giấy phép `GPL-3.0`:** Chưa có phê duyệt pháp lý hay giấy phép thương mại riêng từ chủ bản quyền upstream.
