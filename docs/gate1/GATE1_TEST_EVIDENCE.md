# GATE 1 REMEDIATION — TEST EVIDENCE LOG

## 1. Môi trường Thực thi Cục bộ
- **OS:** Microsoft Windows 11 Pro (`10.0.26100`, `x64`, 16 GB RAM)
- **Python:** `Python 3.10.11`, `pytest 9.1.1` (Lưu ý: `pycryptodome` chưa cài trong môi trường cục bộ)
- **Node.js:** `v24.14.0`
- **Java / Maven:** `NOT INSTALLED` (`java` / `javac` không có trên máy cục bộ)

## 2. Các Lệnh đã Chạy & Kết quả Thực tế

### 2.1 Desktop Security & Shared Fixture Suite (`pytest`)
- **Command:** `python -m pytest -v ClipCascade_Desktop/src/tests/test_gate1_security.py`
- **Exit Code:** `0`
- **Result:** **`8 passed, 1 skipped in 0.24s`**
  - `TestSharedProtocolFixtures::test_excessive_json_nesting_converted_to_value_error` — **PASSED**
  - `TestSharedProtocolFixtures::test_fragment_integral_float_accepted_and_fractional_rejected` — **PASSED**
  - `TestSharedProtocolFixtures::test_shared_frame_header_cases` — **PASSED**
  - `TestFilenameValidationEveryPath::test_all_unsafe_filenames_rejected_across_ccb1_legacy_and_save` — **PASSED**
  - `TestFilenameValidationEveryPath::test_safe_filenames_and_multifile_batch_preservation` — **PASSED**
  - `TestWindowsClipboardSecurityAndRetries::test_all_three_markers_fail_closed_retries_and_image_swap_guard` — **PASSED**
  - `TestLogRedaction::test_secret_markers_never_appear_in_redacted_summary_or_debug_logs` — **PASSED**
  - `TestRealProductionCipherManager::test_real_cipher_manager_12b_nonce_legacy_16b_decrypt_and_tamper` — **SKIPPED** (`pycryptodome not installed in local Python environment (runs in CI)`)
  - `TestEchoesLimitsAndRecipients::test_echoes_limits_and_recipients` — **PASSED**

### 2.2 Mobile & Server Web UI Security Suite (`node --test`)
- **Command:** `node --test ClipCascade_Mobile/src/__tests__/binary_protocol_security.test.mjs`
- **Exit Code:** `0`
- **Result:** **`5 passed, 0 failed in 132.57ms`**
  - `Mobile BinaryProtocol.js and Server static binary-protocol.js are byte-for-byte identical` — **PASSED**
  - `G1-08: Shared cross-language frame header fixtures match expected results` — **PASSED**
  - `G1-08: Rejects excessive JSON nesting depth (> 64)` — **PASSED**
  - `G1-02: Shared unsafe filenames rejected on both CCB1 and legacy JSON paths` — **PASSED**
  - `G1-02: Safe filenames roundtrip on CCB1 and legacy JSON` — **PASSED**

### 2.3 Git Hygiene Check
- **Command:** `git diff --check`
- **Exit Code:** `0` (Không có lỗi trailing whitespace / conflict marker)

## 3. Kết quả GitHub Actions CI & Các Kiểm thử Chưa Thực thi Cục bộ
1. **GitHub Actions CI (`.github/workflows/gate1-security.yml` trên nhánh `feat/gate1-remediation`):**
   - Đã chạy thực tế trên `Juliolayme/ClipSync` (các run `51626314475`, `51705910503`, `51708406901`, `51713758350` trên `637dbfc`): **4/4 jobs PASS** (`Server Full Maven Test Suite (JDK 21)`, `Mobile & Web BinaryProtocol Security`, `Desktop Security & CipherManager (ubuntu-latest)` có `pycryptodome==3.20.0`, `Desktop Security & CipherManager (windows-latest)` có `pycryptodome==3.20.0` + `pywin32`).
   - Claude re-review `637dbfc` đạt **`CONDITIONAL PASS`** (không còn yêu cầu sửa code Gate 1); chờ hoàn tất kiểm thử tay trên thiết bị thật theo [`MANUAL_DEVICE_VERIFICATION_CHECKLIST.md`](MANUAL_DEVICE_VERIFICATION_CHECKLIST.md).
2. **Server Full Maven Suite (`./mvnw -B test`):** Không chạy cục bộ do máy local chưa cài JDK 21; chạy đầy đủ trên GitHub Actions JDK 21 (không `-DskipTests`).
3. **Real `CipherManager` (`TestRealProductionCipherManager`):** `SKIPPED` cục bộ do thiếu `pycryptodome`; chạy đầy đủ trên cả Ubuntu và Windows trong GitHub Actions (`pycryptodome==3.20.0`).
4. **Windows Real Clipboard (`G1-03`/`G1-04`) & Android 12+ Physical Device (`P-1`):** `NOT VERIFIED` trên môi trường thật (CI chỉ chạy unit test Win32 mock và không có máy Android 12+ vật lý).
