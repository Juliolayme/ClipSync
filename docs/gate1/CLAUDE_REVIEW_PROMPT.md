# PROMPT GỬI CLAUDE ĐỂ REVIEW ĐỘC LẬP — GATE 1 (`ClipCascade` Security Hardening)

Bạn là Principal Security Engineer và Senior Full-Stack Reviewer (Java/Spring Boot, Python, JavaScript/React Native). Hãy thực hiện một buổi **Independent Code & Security Review** nghiêm khắc đối với nhánh `feat/gate1-security-hardening` trong kho mã nguồn `ClipCascade` (`c:\Users\ADMIN\Documents\ClipSync\ClipCascade`).

Đọc trước `docs/gate1/CLAUDE_REVIEW_PACKET.md`, `docs/gate1/SECURITY_ASSESSMENT.md`, `docs/gate1/CLIPCASCADE_V2_2_COMPATIBILITY.md`, và `git diff main..HEAD` trong `ClipCascade`.

**Yêu cầu kiểm tra cụ thể (KHÔNG khen ngợi chung chung, hãy tìm lỗi thật):**
1. **Java Server (`P2PWebSocketHandler.java`, `BinaryClipboardController.java`, `ClipboardData.java`, `SecurityHardeningTests.java`):**
   - Kiểm tra lỗi biên dịch hoặc Spring bean wiring với constructor mới của `BinaryClipboardController`.
   - Kiểm tra `P2PWebSocketHandler` xem có thể bypass kiểm tra `fromPeerId` (JSON types, null, binary frame, race condition) hay không.
   - Kiểm tra xem `BinaryClipboardController` kiểm tra `contentSizeBytes` khai báo nhưng chưa chặn payload thực tế (`data.length`) vượt quá giới hạn có tạo lỗ hổng không.
2. **Desktop Python (`binary_protocol.py`, `config.py`, `clipboard_monitor_win.py`, `test_gate1_security.py`):**
   - Soi kỹ `clipboard_monitor_win.py`: việc `OpenClipboard()`/`CloseClipboard()` 2 lần có gây `pywintypes.error` (Access Denied) khi app khác đang giữ clipboard không?
   - Soi kỹ `is_safe_filename()` trên Windows/macOS/Linux (Unicode, ADS `:`, reserved names có extension, trailing spaces).
   - Soi kỹ `config.py` `chmod 0o600` (có hoạt động trên Windows không? Có cần ACL NTFS không?).
3. **Mobile & Web JS (`BinaryProtocol.js`, `binary-protocol.js`, `binary_protocol_security.test.mjs`):**
   - Kiểm tra sự tương đương 100% giữa `isSafeFilename` JS và `is_safe_filename` Python (ví dụ regex `split('.', 1)` trong JS hoạt động khác Python `split(".", 1)`!).
   - Kiểm tra xem có edge case nào phá vỡ tương thích ngược với client ClipCascade 3.5.0 hiện có không.
4. **Đánh giá phạm vi & Thiếu sót:**
   - Chỉ ra các lỗ hổng CRITICAL/HIGH còn tồn đọng chưa được vá trong Gate 1 và đề xuất thứ tự ưu tiên cho Gate 2.
   - Rà soát tính trung thực của test evidence và các blocker pháp lý (`GPL-3.0` / `BLK-01`).

**Định dạng đầu ra bắt buộc:** Với mỗi phát hiện, ghi rõ: `Severity (CRITICAL/HIGH/MEDIUM/LOW)`, `File & Line`, `Concrete Bug / Vulnerability`, `Reproduction Steps`, và `Exact Remediation`.
