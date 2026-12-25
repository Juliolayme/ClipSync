# GATE 1 UPDATED STATUS (SUPERSEDES EARLIER GATE 1 REPORT)

> **Overall Remediation Status:** **`REMEDIATION_PARTIAL`** *(Chờ thực thi JDK 21 Maven, `pycryptodome` CI, thiết bị Android 12+ và Independent Claude Re-Review)*  
> **Gate 1 Pass Status:** **NOT PASSED** (Chưa thể đóng Gate 1 cho đến khi Claude re-review và CI chạy xanh đầy đủ).

| Finding | Status | Evidence |
|---|---|---|
| **G1-01 Actual payload size** | `PARTIALLY_FIXED` | Đã vá `BinaryClipboardController` (ước lượng tối thiểu trừ `8 + 65536` cho frame mã hóa), `ClipCascadeController`, `P2SDeliveryService` (bật `STRICT_DUPLICATE_DETECTION` & `FAIL_ON_TRAILING_TOKENS`, cộng toàn bộ byte thừa từ khoảng trắng JSON/Base64 và escape `\uXXXX`) + JUnit tests 1,5 MiB (rác sau envelope, key trùng, khoảng trắng JSON/Base64, tên file trùng, `\uXXXX`) và positive control đúng giới hạn; chờ CI & Claude re-review. |
| **G1-02 Filename validation** | `FIXED_AND_VERIFIED` | Đã vá CCB1, Legacy JSON và `save_download_file()` (từ chối tuyệt đối path traversal, `/`, `\`, `:`, control, BiDi; kiểm tra `realpath`/`commonpath`); `pytest` & `node --test` PASS 100%. |
| **G1-03 Sensitive clipboard security** | `FIXED_BUT_NOT_FULLY_VERIFIED` | Đã kiểm tra đủ 3 Windows markers trong 1 `OpenClipboard()` session, fail-closed, sequence-number check cho ảnh; unit test mock Win32 PASS trên Windows CI, giữ `FIXED_BUT_NOT_FULLY_VERIFIED` cho tới khi kiểm thử với clipboard Windows thật. |
| **G1-04 Functional regressions** | `PARTIALLY_FIXED` | Đã bổ sung bounded retry (5×20ms) trong `clipboard_monitor_win.py`, bảo toàn lô đa tệp (khi gửi đổi `:` → `_`, khi nhận vẫn từ chối `:`, mọi tệp bị bỏ đều ghi `WARNING` log và thông báo số lượng cho người dùng), đồng bộ `" .c"` → `"_file.c"` giữa Python & JS; còn chờ smoke test clipboard Windows thật. |
| **G1-05 Chmod claim** | `FIXED_AND_VERIFIED` | Đã đính chính trung thực trong `CLAUDE_FINDINGS_DISPOSITION.md` và giữ `PRE-02` mở. |
| **G1-06 Logging leakage** | `FIXED_BUT_NOT_FULLY_VERIFIED` | Đã khóa `logging.level.org.springframework.web=INFO` cùng các logger messaging/socket/security trong `application.properties`, bỏ full message debug ở `p2p_manager.py`, và bổ sung `@SpringBootTest` thật chạy với `CC_SERVER_LOGGING_LEVEL=DEBUG`, gửi marker qua STOMP `/app/cliptext` và HTTP `PUT /update-password`, kiểm tra trực tiếp ROOT logger (test FAIL nếu xóa `logging.level.org.springframework.web=INFO`). |
| **G1-07 P2P test quality** | `FIXED_BUT_NOT_FULLY_VERIFIED` | Đã viết lại test dùng real `ASSIGNED_ID` (`s1/s2/s3`) + positive control + malformed cases; đã PASS trên JDK 21 CI (`51626314475`). |
| **G1-08 Cross-language validation** | `FIXED_BUT_NOT_FULLY_VERIFIED` | Đã đồng bộ Python/JS/Java (Java kiểm tra unpaired UTF-16 surrogates SAU khi parse JSON qua duyệt cây `JsonNode`, đồng bộ `" .c"` → `"_file.c"` trong `shared_protocol_fixtures.json`); đã PASS trên Python, Node và JDK 21 CI. |
| **G1-09 Full server suite and CI** | `FIXED_BUT_NOT_FULLY_VERIFIED` | Đã sửa package `com.acme.clipcascade`, sửa biên dịch `SecurityHardeningTests.java:122`, thêm P2S & P2P context tests; `.github/workflows/gate1-security.yml` đã chạy xanh 4/4 jobs ở run `51626314475` (không `-DskipTests`, không `continue-on-error`). |
| **G1-10 Production cryptography tests** | `FIXED_BUT_NOT_FULLY_VERIFIED` | Đã bổ sung test giải mã nonce 16-byte legacy và NIST SP 800-38D AES-256-GCM Test Cases 13 & 14 trực tiếp qua `CipherManager` thật; skipped local do thiếu `pycryptodome`, chạy trên CI (`ubuntu-latest` & `windows-latest`). |
| **P-1 Desktop-to-Android interoperability** | `FIXED_BUT_NOT_FULLY_VERIFIED` | Xác nhận 16B vs 12B IV từ mã nguồn; chuyển Desktop sang 12B nonce tương thích ngược; chưa kiểm thử trên máy Android 12+ thật. |

### Trạng thái Phê duyệt Chính thức
- **PRE-01 đến PRE-13:** `NOT IN SCOPE / OPEN`
- **BLK-01 (`GPL-3.0` Licensing):** `OPEN`
- **Google Play production approval:** `NOT GRANTED`
- **Production release approval:** `NOT GRANTED`
