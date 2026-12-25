# GATE 1 UPDATED STATUS (SUPERSEDES EARLIER GATE 1 REPORT)

> **Overall Remediation Status:** **`REMEDIATION_PARTIAL`** *(GitHub Actions CI JDK 21 + `pycryptodome` + Node đã chạy xanh 4/4 jobs ở run `51708406901`; còn chờ lượt CI mới nhất xác nhận bản vá G1-01 envelope mã hóa, Android legacy `files` receive, P2P off-loop notify, kiểm thử clipboard Windows thật, thiết bị Android 12+ vật lý và Independent Claude Re-Review)*  
> **Gate 1 Pass Status:** **NOT PASSED** (Chưa thể đóng Gate 1 cho đến khi Claude re-review xác nhận các mục còn mở).

| Finding | Status | Evidence |
|---|---|---|
| **G1-01 Actual payload size** | `PARTIALLY_FIXED` | Đã vá `BinaryClipboardController`, `ClipCascadeController` (làm sạch metadata chỉ giữ `contentSizeBytes` nguyên hợp lệ), `P2SDeliveryService` (bật `STRICT_DUPLICATE_DETECTION` & `FAIL_ON_TRAILING_TOKENS`, giới hạn khung `files` map ở `65536B`, cho phép 5 byte `json.dumps` mặc định, ước lượng tối thiểu chắc chắn cho `image` trừ tối đa 2B đệm Base64 và `files` trừ khung `65536B` + đệm từng file) + JUnit tests 1 MiB / 1,5 MiB qua mã hóa AES-GCM & `json.dumps` thật; chờ CI & Claude re-review. |
| **G1-02 Filename validation** | `PARTIALLY_FIXED` | Đã vá Desktop/Web CCB1, Legacy JSON, `save_download_file()`, và bổ sung `InboundFiles.normalizeInboundPayload()` cho luồng nhận legacy `files` trên Android (`StartForegroundService.js` cả STOMP & P2P) + test Node; chờ CI & Claude re-review xác nhận đóng G1-02. |
| **G1-03 Sensitive clipboard security** | `FIXED_BUT_NOT_FULLY_VERIFIED` | Đã kiểm tra đủ 3 Windows markers trong 1 `OpenClipboard()` session, fail-closed, sequence-number check cho ảnh; unit test mock Win32 PASS trên Windows CI (`51708406901`), giữ `FIXED_BUT_NOT_FULLY_VERIFIED` cho tới khi kiểm thử với clipboard Windows thật. |
| **G1-04 Functional regressions** | `PARTIALLY_FIXED` | Đã bổ sung bounded retry (5×20ms) trong `clipboard_monitor_win.py`, bảo toàn lô đa tệp (khi gửi đổi `:` → `_` ở cả binary & legacy Desktop/Mobile; khi nhận từ chối `:` trên Desktop, Web, Mobile CCB1 và Android legacy `InboundFiles.js`; tệp bị bỏ ghi `WARNING` và gọi thông báo số lượng qua `utils.notification_manager.NotificationManager` ngoài event loop P2P trên Desktop / `notifee.displayNotification` trên Mobile đúng 1 lần mỗi lượt gửi kể cả lô toàn tệp xấu); còn chờ smoke test clipboard Windows thật & máy Android thật. |
| **G1-05 Chmod claim** | `FIXED_AND_VERIFIED` | Đã đính chính trung thực trong `CLAUDE_FINDINGS_DISPOSITION.md` và giữ `PRE-02` mở. |
| **G1-06 Logging leakage** | `FIXED_AND_VERIFIED` | Đã khóa `logging.level.org.springframework.web=INFO` cùng các logger messaging/socket/security trong `application.properties`, bỏ full message debug ở `p2p_manager.py`; `SpringDebugLoggingLeakageTests` (`@SpringBootTest` thật với `CC_SERVER_LOGGING_LEVEL=DEBUG`, STOMP `/app/cliptext` + HTTP `PUT /update-password`, kiểm tra ROOT logger) đã PASS trên JDK 21 CI (`51705910503`, `51708406901`) và được Claude xác nhận đạt. |
| **G1-07 P2P test quality** | `FIXED_AND_VERIFIED` | Đã viết lại test dùng real `ASSIGNED_ID` (`s1/s2/s3`) + positive control + malformed cases; đã PASS trên JDK 21 CI (`51626314475`, `51705910503`, `51708406901`). |
| **G1-08 Cross-language validation** | `FIXED_AND_VERIFIED` | Đã đồng bộ Python/JS/Java (Java kiểm tra unpaired UTF-16 surrogates SAU khi parse JSON qua duyệt cây `JsonNode`, đồng bộ `" .c"` → `"_file.c"` và so trùng tên `ß`/`SS` qua `.lower()`/`.toLowerCase()` trong `shared_protocol_fixtures.json`); đã PASS 4/4 jobs trên CI (`51708406901`) và được Claude xác nhận đạt. |
| **G1-09 Full server suite and CI** | `FIXED_AND_VERIFIED` | Đã sửa package `com.acme.clipcascade`, sửa biên dịch `SecurityHardeningTests.java:122`, thêm P2S & P2P context tests và `SpringDebugLoggingLeakageTests`; `.github/workflows/gate1-security.yml` đã chạy xanh 4/4 jobs ở các run `51626314475`, `51705910503`, `51708406901` (không `-DskipTests`, không `continue-on-error`). |
| **G1-10 Production cryptography tests** | `FIXED_AND_VERIFIED` | Đã kiểm chứng trực tiếp `CipherManager` thật (PBKDF2 664,937 vòng, 12B nonce, giải mã legacy 16B nonce, NIST SP 800-38D AES-256-GCM Test Cases 13 & 14, SHA3-512 NIST FIPS 202 KAT) với `pycryptodome==3.20.0` thật trên cả `ubuntu-latest` và `windows-latest` CI (`51626314475`, `51705910503`, `51708406901`). |
| **P-1 Desktop-to-Android interoperability** | `FIXED_BUT_NOT_FULLY_VERIFIED` | Xác nhận 16B vs 12B IV từ mã nguồn; chuyển Desktop sang 12B nonce tương thích ngược; chưa kiểm thử trên máy Android 12+ vật lý. |

### Trạng thái Phê duyệt Chính thức
- **PRE-01 đến PRE-13:** `NOT IN SCOPE / OPEN`
- **BLK-01 (`GPL-3.0` Licensing):** `OPEN`
- **Google Play production approval:** `NOT GRANTED`
- **Production release approval:** `NOT GRANTED`
