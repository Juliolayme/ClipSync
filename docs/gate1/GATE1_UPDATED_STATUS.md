# GATE 1 UPDATED STATUS (SUPERSEDES EARLIER GATE 1 REPORT)

> **Overall Remediation Status:** **`REMEDIATION_PARTIAL`** *(Chờ thực thi JDK 21 Maven, `pycryptodome` CI, thiết bị Android 12+ và Independent Claude Re-Review)*  
> **Gate 1 Pass Status:** **NOT PASSED** (Chưa thể đóng Gate 1 cho đến khi Claude re-review và CI chạy xanh đầy đủ).

| Finding | Status | Evidence |
|---|---|---|
| **G1-01 Actual payload size** | `FIXED_BUT_NOT_FULLY_VERIFIED` | Đã vá `BinaryClipboardController` (ước lượng tối thiểu trừ `8 + 65536` cho frame mã hóa), `ClipCascadeController`, `P2SDeliveryService` (legacy envelope chỉ nhận đúng 3 string key `ciphertext`/`nonce`/`tag` có giới hạn độ dài) + JUnit tests (kể cả 1.5 MiB nhồi key thừa/`nonce` & file tên dài ở đúng giới hạn máy nhận); xác minh trên JDK 21 CI. |
| **G1-02 Filename validation** | `FIXED_AND_VERIFIED` | Đã vá CCB1, Legacy JSON và `save_download_file()` (từ chối tuyệt đối path traversal, `/`, `\`, `:`, control, BiDi; kiểm tra `realpath`/`commonpath`); `pytest` & `node --test` PASS 100% trên Windows 11. |
| **G1-03 Sensitive clipboard security** | `FIXED_BUT_NOT_FULLY_VERIFIED` | Đã kiểm tra đủ 3 Windows markers trong 1 `OpenClipboard()` session, fail-closed, sequence-number check cho ảnh; unit test mock Win32 PASS trên Windows 11, giữ `FIXED_BUT_NOT_FULLY_VERIFIED` cho tới khi kiểm thử với clipboard Windows thật. |
| **G1-04 Functional regressions** | `PARTIALLY_FIXED` | Đã bổ sung bounded retry (5×20ms) trong `clipboard_monitor_win.py` và bảo toàn lô đa tệp (một tên tệp xấu không làm mất tệp hợp lệ khác ở cả máy gửi & máy nhận, đổi tên an toàn các tên OS khó tính khi lưu trong `encode_content`/`decode_content`/`save_download_file`); còn chờ tích hợp UI báo từng tệp bị từ chối và smoke test clipboard thật. |
| **G1-05 Chmod claim** | `FIXED_AND_VERIFIED` | Đã đính chính trung thực trong `CLAUDE_FINDINGS_DISPOSITION.md` và giữ `PRE-02` mở. |
| **G1-06 Logging leakage** | `FIXED_BUT_NOT_FULLY_VERIFIED` | Đã khóa `logging.level.org.springframework.web=INFO` cùng các logger messaging/socket/security trong `application.properties`, bỏ full message debug ở `p2p_manager.py`, và thêm JUnit test bật `DEBUG` gửi marker qua `/app/cliptext` và `/update-password`; xác minh trên JDK 21 CI. |
| **G1-07 P2P test quality** | `FIXED_BUT_NOT_FULLY_VERIFIED` | Đã viết lại test dùng real `ASSIGNED_ID` (`s1/s2/s3`) + positive control + malformed cases; xác minh trên JDK 21 CI. |
| **G1-08 Cross-language validation** | `FIXED_BUT_NOT_FULLY_VERIFIED` | Đã đồng bộ Python/JS/Java (Java kiểm tra unpaired UTF-16 surrogates SAU khi parse JSON qua duyệt cây `JsonNode` mọi key & string) trên cùng `shared_protocol_fixtures.json` nguyên vẹn; Python & Node PASS 100%, Java xác minh trên JDK 21 CI. |
| **G1-09 Full server suite and CI** | `FIXED_BUT_NOT_FULLY_VERIFIED` | Đã sửa package `com.acme.clipcascade`, sửa lỗi biên dịch `SecurityHardeningTests.java:122`, thêm P2S & P2P context tests, chạy `.github/workflows/gate1-security.yml` không `-DskipTests`. |
| **G1-10 Production cryptography tests** | `FIXED_BUT_NOT_FULLY_VERIFIED` | Đã bổ sung test giải mã nonce 16-byte legacy và NIST SP 800-38D AES-256-GCM Test Cases 13 & 14 trực tiếp qua `CipherManager` thật; skipped local do thiếu `pycryptodome`, chạy trên CI (`ubuntu-latest` & `windows-latest`). |
| **P-1 Desktop-to-Android interoperability** | `FIXED_BUT_NOT_FULLY_VERIFIED` | Xác nhận 16B vs 12B IV từ mã nguồn; chuyển Desktop sang 12B nonce tương thích ngược; chưa kiểm thử trên máy Android 12+ thật. |

### Trạng thái Phê duyệt Chính thức
- **PRE-01 đến PRE-13:** `NOT IN SCOPE / OPEN`
- **BLK-01 (`GPL-3.0` Licensing):** `OPEN`
- **Google Play production approval:** `NOT GRANTED`
- **Production release approval:** `NOT GRANTED`
