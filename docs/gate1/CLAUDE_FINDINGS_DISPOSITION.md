# CLAUDE FINDINGS DISPOSITION (`G1-01` → `G1-10`, `P-1` & `PRE-01` → `PRE-13`)

## 1. Đính chính các tuyên bố chưa chính xác ở báo cáo Gate 1 trước đó
Báo cáo mới này **thay thế hoàn toàn** các kết luận lạc quan trước đó trong `GATE1_IMPLEMENTATION_REPORT.md`:
1. **Không** coi việc kiểm tra `metadata.contentSizeBytes` khai báo là đã giới hạn kích thước payload thực tế (đã khắc phục thực sự ở `G1-01`).
2. **Không** tuyên bố 100% tương đương Python/JS/Java khi chưa chạy cùng tệp fixture chung `shared_protocol_fixtures.json` trên cả 3 runtime (`G1-08`).
3. **Không** gọi smoke test thư viện `cryptography`/`hashlib` là application-level KAT cho `CipherManager` (`G1-10`).
4. **Không** tuyên bố `os.chmod(0o600)` là bản vá bảo mật POSIX mới (`tempfile.NamedTemporaryFile` đã là `0600` trên POSIX) và không tuyên bố nó bảo vệ Windows (`G1-05`).
5. **Không** tuyên bố redact `ClipboardData.toString()` loại bỏ toàn bộ rò rỉ log của Spring Framework (`G1-06`).
6. **Không** tuyên bố cơ chế clipboard nền Android hiện tại sẵn sàng cho Google Play (`PRE-04` vẫn OPEN).
7. **Không** tuyên bố CI PASS khi workflow `.github/workflows/gate1-security.yml` chưa được thực thi (`G1-09`).

## 2. Trạng thái Tách bạch Gate 2 (`PRE-01` → `PRE-13`) & Blockers
Các phát hiện có sẵn từ trước dưới đây **KHÔNG nằm trong phạm vi Gate 1 Remediation** và giữ nguyên trạng thái **`NOT IN SCOPE / OPEN`**:
- `PRE-01`: Default `admin/admin123` credentials.
- `PRE-02`: Desktop credentials plaintext (`use_keyring=False`) & Windows NTFS ACL / keyring migration.
- `PRE-03`: Login hash (`SHA3-512` client pre-hash) & key derivation architecture.
- `PRE-04`: Android Shizuku / `READ_LOGS` / overlay removal cho Google Play.
- `PRE-05`: Android `usesCleartextTraffic="true"`.
- `PRE-06`: Thiếu xác minh mật khẩu cũ trong `/update-password`.
- `PRE-07`: Hardcoded default H2 database passwords.
- `PRE-08`: Session timeout 1 năm (`525960m`), cookie flags & WebSocket `CC_ALLOWED_ORIGINS=*`.
- `PRE-09`: Legacy P2P fragment allocation limits.
- `PRE-10`: Replay protection & authenticated AAD message envelope.
- `PRE-11`: Mandatory E2EE policy (không cho tắt `cipher_enabled=False`).
- `PRE-12`: Per-device keys & individual device revocation.
- `PRE-13`: Signaling rate limits & server availability hardening.
- **`BLK-01` (GPL-3.0 Commercial Licensing):** `OPEN` — Chưa có phê duyệt pháp lý.
