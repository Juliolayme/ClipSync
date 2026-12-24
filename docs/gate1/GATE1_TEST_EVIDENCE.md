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

## 3. Các Kiểm thử CHƯA Thực thi & Lý do
1. **Server Full Maven Suite (`./mvnw -B test`):** `NOT EXECUTED` cục bộ do thiếu JDK 21; đã được khai báo chạy đầy đủ trong `.github/workflows/gate1-security.yml`.
2. **Real `CipherManager` (`TestRealProductionCipherManager`):** `SKIPPED` cục bộ do thiếu `pycryptodome`; sẽ chạy tự động trên cả Ubuntu và Windows trong `.github/workflows/gate1-security.yml` (`pip install pycryptodome==3.20.0`).
3. **GitHub Actions CI (`.github/workflows/gate1-security.yml`):** `NOT EXECUTED` vì nhánh `feat/gate1-remediation` chưa được commit/push (chờ user phê duyệt tường minh).
4. **Android 12+ Physical Device Interop (`P-1`):** `NOT VERIFIED` vì không có thiết bị Android 12+ thật trong môi trường cục bộ.
