# GATE 1 UPDATED STATUS (SUPERSEDES EARLIER GATE 1 REPORT)

> **Overall Remediation Status:** **`REMEDIATION_PARTIAL`** *(Chờ thực thi JDK 21 Maven, `pycryptodome` CI, thiết bị Android 12+ và Independent Claude Re-Review)*  
> **Gate 1 Pass Status:** **NOT PASSED** (Chưa thể đóng Gate 1 cho đến khi Claude re-review và CI chạy xanh đầy đủ).

| Finding | Status | Evidence |
|---|---|---|
| **G1-01 Actual payload size** | `FIXED_BUT_NOT_FULLY_VERIFIED` | Đã vá `BinaryClipboardController`, `ClipCascadeController`, `P2SDeliveryService` + viết JUnit tests; chờ chạy trên JDK 21 CI. |
| **G1-02 Filename validation** | `FIXED_AND_VERIFIED` | Đã vá CCB1, Legacy JSON và `save_download_file()` + `partition_download_batch()`; `pytest` & `node --test` PASS 100% trên Windows 11. |
| **G1-03 Sensitive clipboard security** | `FIXED_AND_VERIFIED` | Đã kiểm tra đủ 3 Windows markers trong 1 `OpenClipboard()` session, fail-closed, sequence-number check cho ảnh; `pytest` PASS trên Windows 11. |
| **G1-04 Functional regressions** | `FIXED_AND_VERIFIED` | Bounded retry (5×20ms) & xử lý clipboard busy trong `clipboard_monitor_win.py`; `pytest` PASS. |
| **G1-05 Chmod claim** | `FIXED_AND_VERIFIED` | Đã đính chính trung thực trong `CLAUDE_FINDINGS_DISPOSITION.md` và giữ `PRE-02` mở. |
| **G1-06 Logging leakage** | `FIXED_BUT_NOT_FULLY_VERIFIED` | Đã clamp Spring loggers trong `application.properties` và bỏ full message debug ở `p2p_manager.py`; Desktop test PASS, Server chờ JDK 21 CI. |
| **G1-07 P2P test quality** | `FIXED_BUT_NOT_FULLY_VERIFIED` | Đã viết lại test dùng real `ASSIGNED_ID` (`s1/s2/s3`) + positive control + malformed cases; chờ chạy trên JDK 21 CI. |
| **G1-08 Cross-language validation** | `FIXED_BUT_NOT_FULLY_VERIFIED` | Đã đồng bộ Python/JS/Java + tạo `shared_protocol_fixtures.json`; Python & Node PASS 100%, Java chờ JDK 21 CI. |
| **G1-09 Full server suite and CI** | `FIXED_BUT_NOT_FULLY_VERIFIED` | Đã sửa package `com.acme.clipcascade`, thêm P2S & P2P context tests, tạo `.github/workflows/gate1-security.yml`; CI chưa chạy do branch chưa push. |
| **G1-10 Production cryptography tests** | `FIXED_BUT_NOT_FULLY_VERIFIED` | Đã viết `TestRealProductionCipherManager` gọi trực tiếp `CipherManager` thật; skipped local do thiếu `pycryptodome`, sẽ chạy trong CI. |
| **P-1 Desktop-to-Android interoperability** | `FIXED_BUT_NOT_FULLY_VERIFIED` | Xác nhận 16B vs 12B IV từ mã nguồn; chuyển Desktop sang 12B nonce tương thích ngược; chưa kiểm thử trên máy Android 12+ thật. |

### Trạng thái Phê duyệt Chính thức
- **PRE-01 đến PRE-13:** `NOT IN SCOPE / OPEN`
- **BLK-01 (`GPL-3.0` Licensing):** `OPEN`
- **Google Play production approval:** `NOT GRANTED`
- **Production release approval:** `NOT GRANTED`
