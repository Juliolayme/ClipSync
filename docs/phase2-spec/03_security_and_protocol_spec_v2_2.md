# PHẦN 3/6 (V2.2 — STANDALONE): SECURITY & CRYPTOGRAPHY SPECIFICATION VÀ PROTOCOL SPECIFICATION (`SyncProto v1`)

> **Phiên bản tài liệu:** `v2.2` (Bản hợp nhất hoàn chỉnh, độc lập — Standalone Engineering Handoff Package)  
> **Trạng thái:** Design-Only Clean-Room Specification — **NEEDS INDEPENDENT CRYPTOGRAPHIC REVIEW** (Chưa triển khai mã nguồn, chưa thực thi kiểm thử, chưa đóng băng công thức mật mã trước khi chuyên gia mật mã độc lập rà soát).  
> **Nguyên tắc mật mã:** Chỉ sử dụng các nguyên thủy mật mã chuẩn quốc tế (NIST SP 800-38D, RFC 5869, RFC 7519, RFC 7748, RFC 8032, RFC 8037, RFC 9106) thông qua thư viện đã qua kiểm toán; không tự chế thuật toán mật mã. Không tuyên bố giao thức đã được chứng nhận an toàn chỉ vì sử dụng nguyên thủy chuẩn.

---

## 1. AUTHORITATIVE SECURITY AND CRYPTOGRAPHY SPECIFICATION

### 1.1 Bảng Phân cấp Khóa Chuẩn (Authoritative Key Hierarchy)

| Tên khóa | Ký hiệu | Thuật toán / Kích thước | Nơi sinh & Lưu trữ | Vai trò & Vòng đời |
|---|---|---|---|---|
| **Account Root Key** | `ARK` | 256-bit CSPRNG | Sinh trên thiết bị đầu tiên; phân phối trong gói Pairing cho thiết bị `ACTIVE` (xem ranh giới đe dọa Mục 1.3.3); sao lưu ngoại tuyến qua `RK` | Bọc/giải mã `recovery_blob` chứa `SEK_e` hiện hành. Không dùng trực tiếp mã hóa clipboard. |
| **Recovery Key** | `RK` | 24 từ BIP-39 (256-bit entropy + checksum) | Mã hóa trực tiếp từ `ARK`; người dùng lưu ngoại tuyến | Khôi phục `ARK` khi mất toàn bộ thiết bị. Server không bao giờ nhìn thấy. |
| **Sync Epoch Key** | `SEK_e` | 256-bit CSPRNG, gắn `key_epoch = e` | Sinh trên thiết bị tin cậy; lưu OS Secret Store; phân phối qua `device_key_envelopes` | Khóa gốc dẫn xuất `MEK` trong chu kỳ `e`. Bắt buộc xoay sang `e + 1` khi thu hồi thiết bị hoặc định kỳ 90 ngày. |
| **Per-Message Encryption Key** | `MEK` | 256-bit via `HKDF-SHA256` (6 tham số ngữ cảnh) | Dẫn xuất tạm trong RAM, `zeroize` ngay sau khi dùng | Mã hóa duy nhất 1 `EncryptedEnvelope` bằng `AES-256-GCM`. |
| **File Encryption Key** | `FEK` | 256-bit CSPRNG (riêng cho từng tệp `file_id`) | Sinh tại thiết bị gửi; truyền bên trong `FileManifest` đã mã hóa bằng `MEK` | Khóa gốc riêng của từng tệp trong phiên Quick Share. |
| **Per-Chunk Encryption Key** | `CEK_i` | 256-bit via `HKDF-SHA256` | Dẫn xuất tạm từ `FEK` cho từng `chunk_index = i`, `zeroize` ngay sau khi dùng | Mã hóa duy nhất 1 chunk tệp (tối đa 1 MiB) bằng `AES-256-GCM`. |
| **Device Identity Key** | `IK_pub`, `IK_priv` | Ed25519 (RFC 8032) | Sinh 1 lần trên mỗi thiết bị; `IK_priv` lưu trong OS Secret Store | Ký xác thực **mọi** `EncryptedEnvelope`, `device_key_envelopes`, `recovery_blob` và yêu cầu ghép đôi. |
| **Device Key Agreement Key** | `KX_pub`, `KX_priv` | X25519 (RFC 7748) | Sinh 1 lần trên mỗi thiết bị; `KX_priv` lưu trong OS Secret Store | Tham gia X25519 3-DH khi ghép đôi và nhận bản bọc `SEK_e` khi xoay khóa. |
| **Pairing Ephemeral Key** | `eph_A`, `eph_B` | X25519 (RFC 7748) | Sinh mới cho mỗi phiên ghép đôi trong RAM; `zeroize` ngay khi xong/hết hạn 120s | Tạo forward secrecy cho quá trình bọc gói khóa Pairing và ràng buộc vào SAS. |
| **Local Database Key** | `DB_KEY` | 256-bit CSPRNG | Sinh 1 lần trên mỗi thiết bị; lưu trong OS Secret Store | Khóa mã hóa SQLCipher 4 và tệp cache cục bộ. Không đồng bộ lên server. |

---

### 1.2 Authenticated Secure Pairing (X25519 3-DH + Transcript Binding + SAS)
1. **Khởi tạo (Approver $A$):** $A$ sinh `(eph_priv_A, eph_pub_A)` và gọi `POST /api/v1/pairing/initiate` gửi `eph_pub_A` + chữ ký `IK_priv_A`. Server tạo `pairing_id` (UUIDv7) và `pairing_code` ngẫu nhiên 6 ký tự (TTL **120 giây**, dùng 1 lần).
2. **Yêu cầu (Requester $B$):** $B$ đăng nhập (nhận JWT phạm vi `dst = "PENDING"`), sinh `device_id_B`, `(IK_B, KX_B)`, `(eph_priv_B, eph_pub_B)` và gọi `POST /api/v1/pairing/claim` gửi `pairing_code`, `IK_pub_B`, `KX_pub_B`, `eph_pub_B` + chữ ký `IK_priv_B` trên `(pairing_id || device_id_B || KX_pub_B || eph_pub_B)`.
3. **Thỏa thuận khóa 3-DH & Canonical Transcript Hash `T`:**
   - Trên $A$: `SS = X25519(eph_priv_A, eph_pub_B) || X25519(KX_priv_A, eph_pub_B) || X25519(eph_priv_A, KX_pub_B)`
   - Trên $B$: `SS = X25519(eph_priv_B, eph_pub_A) || X25519(eph_priv_B, KX_pub_A) || X25519(KX_priv_B, eph_pub_A)`
   - *(Hủy phiên ngay nếu bất kỳ kết quả X25519 nào là all-zero).*
   - `T = SHA-256("sync-pairing-v1" || pairing_id(16B) || user_id(16B) || device_id_A(16B) || IK_pub_A(32B) || KX_pub_A(32B) || eph_pub_A(32B) || device_id_B(16B) || IK_pub_B(32B) || KX_pub_B(32B) || eph_pub_B(32B))`
   - `PRK = HKDF-Extract(salt = T, IKM = SS)`
   - `SAS_code` (6 chữ số `XXX-XXX`, unbiased modulo `1_000_000`) từ `HKDF-Expand(PRK, "sync-pairing-sas-v1", 4)`.
   - `WrapKey` (32B) = `HKDF-Expand(PRK, "sync-pairing-wrap-v1", 32)`.
4. **Xác minh SAS & Bọc `PairingKeyBundle`:** Người dùng đối chiếu trực quan 6 chữ số `SAS_code` trên $A$ và $B$ (hoặc quét QR chứa `SHA-256(IK_pub_A || eph_pub_A)`). Khi khớp, $A$ mã hóa `PairingKeyBundle { key_epoch, sek, ark }` bằng `AES-256-GCM(WrapKey, random_12B_nonce, aad = T || be32(key_epoch))`, ký bằng `IK_priv_A`, gửi qua `POST /api/v1/pairing/{id}/approve`.
5. **Vòng đời khóa tạm & Giới hạn Forward Secrecy:** `eph_priv_A`/`eph_priv_B` bị `zeroize` ngay sau khi bọc/mở khóa hoặc hết hạn 120s. 3-DH bảo vệ `PairingKeyBundle` trên đường truyền ngay cả khi `KX_priv` bị lộ về sau, nhưng `SEK_e` bản thân nó vẫn tồn tại cho đến chu kỳ xoay khóa `e + 1`.
6. **Phòng thủ tấn công:** MITM/Relay tráo khóa làm sai `SS` và `T` → xác suất trùng SAS chỉ $10^{-6}$ (tối đa 1 lần thử/phiên); Replay bị chặn bằng `pairing_id` đơn nhất + TTL 120s + chuyển trạng thái nguyên tử; Device Key Substitution bị chặn do `IK_pub` và `KX_pub` nằm trong `T` và AAD.

---

### 1.3 Thu hồi Thiết bị (5 Tầng), Khóa Đồng thời Pairing/Rotation & Ranh giới Đe dọa `ARK` (Giải quyết GAP 07)

#### 1.3.1 Tách bạch 5 tầng Thu hồi Thiết bị
1. **Server Session Revocation:** Đánh dấu `devices.status = 'REVOKED'`, thu hồi mọi `device_sessions` & `token_family_id` của $R$ (có hiệu lực ngay khi commit DB).
2. **Immediate WebSocket Disconnect:** Phát sự kiện Pub/Sub đóng mọi socket của $R$ với mã `4003 DEVICE_REVOKED` (< 2 giây best-effort; **không** đồng nghĩa thu hồi mật mã).
3. **Cryptographic Key Rotation:** Thiết bị `ACTIVE` sinh `SEK_{e+1}`, bọc cho 100% thiết bị `ACTIVE` còn lại (trừ $R$), đồng thời tạo `updated_recovery_blob` bọc `SEK_{e+1}` dưới `ARK`, gửi `POST /api/v1/keys/rotate` kèm `expected_epoch = e`.
4. **Future-Message Exclusion:** Chỉ khi `/api/v1/keys/rotate` commit thành công (`current_key_epoch = e + 1`, `rotation_state = 'CLEAN'`) và các thiết bị gửi chuyển sang `e + 1` thì thu hồi mới **có hiệu lực mật mã thực sự** đối với các bản tin tương lai.
5. **Historical Data:** Dữ liệu $R$ đã giải mã trước thời điểm thu hồi nằm cục bộ trên $R$ **không thể thu hồi hồi tố bằng mật mã** (app trên $R$ sẽ xóa DB cục bộ khi nhận `4003` ở mức best-effort).

#### 1.3.2 Mô hình Khóa Đồng thời PostgreSQL (Pairing vs Revocation vs Key Rotation)
Để đảm bảo **không thiết bị nào có thể chuyển sang `ACTIVE` bằng `key_epoch` cũ** khi xoay khóa đang diễn ra và **tránh hoàn toàn deadlock**, mọi transaction thay đổi trạng thái thiết bị/khóa trên Server **BẮT BUỘC** chiếm khóa theo đúng thứ tự cố định:
1. **Lock 1:** `SELECT id, current_key_epoch, recovery_blob_epoch, rotation_state FROM users WHERE id = $1 FOR UPDATE`
2. **Lock 2:** `SELECT id, status FROM devices WHERE user_id = $1 ORDER BY id ASC FOR UPDATE`
3. **Lock 3 (nếu liên quan pairing):** `SELECT id, status, expires_at FROM pairing_requests WHERE id = $1 FOR UPDATE`

**Quy tắc chuyển trạng thái đồng thời:**
- **Khi `POST /api/v1/pairing/{id}/approve` chạy:** Trong transaction đã khóa `users → devices → pairing_requests`, Server kiểm tra:
  - `users.rotation_state == 'CLEAN'` **VÀ** `envelope.key_epoch == users.current_key_epoch`.
  - Nếu `rotation_state == 'ROTATION_PENDING'` hoặc `envelope.key_epoch != current_key_epoch` → **ROLLBACK và trả `409 Conflict (KEY_ROTATION_IN_PROGRESS)`**. Thiết bị Approver phải hoàn tất xoay khóa (`e + 1`) trước, rồi re-wrap gói khóa ở `e + 1` và gửi lại `approve`.
- **Khi `POST /api/v1/devices/{id}/revoke` chạy:** Khóa `users → devices` → đặt `target.status = 'REVOKED'`, thu hồi `device_sessions`, hủy mọi `pairing_requests` mà `target` là `approving_device_id` hoặc `requesting_device_id`, đặt `users.rotation_state = 'ROTATION_PENDING'` → `COMMIT`. Trong lúc `ROTATION_PENDING`, Relay Server **từ chối** mọi `EncryptedEnvelope` có `key_epoch <= current_key_epoch` (`ACK_KEY_ROTATION_REQUIRED`).
- **Khi `POST /api/v1/keys/rotate` chạy:** Khóa `users → devices` → xác minh `expected_epoch == users.current_key_epoch`, `new_epoch == expected_epoch + 1`, danh sách `envelopes[]` khớp **chính xác 100%** tập `devices` đang `ACTIVE`, và `updated_recovery_blob` + chữ ký Ed25519 hợp lệ → `INSERT device_key_envelopes`, `UPDATE users SET current_key_epoch = new_epoch, recovery_blob = ..., recovery_blob_epoch = new_epoch, rotation_state = 'CLEAN'` → `COMMIT`. Lỗi bất kỳ bước nào → `ROLLBACK` hoàn toàn (trả `409 Conflict` nếu lệch epoch hoặc danh sách thiết bị `ACTIVE` đã thay đổi).
- **Khôi phục sau Server Restart / Xoay khóa dở dang:** Vì mọi bước đều nằm trong 1 ACID transaction PostgreSQL, nếu server crash giữa chừng PostgreSQL tự rollback, giữ `users.rotation_state = 'ROTATION_PENDING'` nguyên vẹn; thiết bị `ACTIVE` đầu tiên kết nối lại sẽ thấy `ServerHello.rotation_pending == true` và tự động thực thi `/api/v1/keys/rotate`.

#### 1.3.3 Phân tích Mô hình Mối đe dọa của việc Phân phối `ARK` tới mọi Thiết bị `ACTIVE` (**NEEDS INDEPENDENT CRYPTOGRAPHIC REVIEW**)
- **Rủi ro đã xác định rõ:** Vì mọi thiết bị `ACTIVE` giữ `ARK` trong OS Secret Store để tự động cập nhật `recovery_blob` khi xoay `SEK_e`, nếu một thiết bị từng tin cậy $C$ **bị xâm nhập sâu trước khi bị thu hồi** và kẻ tấn công trích xuất được `ARK`, sau đó kẻ tấn công **cũng** chiếm được `updated_recovery_blob` mới từ một Server bị xâm nhập, thì việc chỉ xoay `SEK_e → SEK_{e+1}` **KHÔNG** bảo vệ được `SEK_{e+1}` khỏi kẻ tấn công nắm cả `ARK` lẫn `updated_recovery_blob`!
- **Giảm thiểu ở V2.2:**
  1. Trong tình huống mất thiết bị bình thường (máy bị khóa màn hình / OS Keychain chưa bị phá), thu hồi + xoay `SEK_e` là đủ.
  2. Trong tình huống **nghi ngờ thiết bị bị xâm nhập sâu (device compromise)**, cung cấp luồng tường minh **"Rotate Recovery Key (`POST /api/v1/keys/rotate-root`)"**: sinh `ARK_new` mới (hiển thị 24-word Recovery Key mới cho người dùng lưu), sinh `SEK_{e+1}`, cập nhật `recovery_blob` bọc bằng `ARK_new` và phân phối `{e+1, SEK_{e+1}, ARK_new}` chỉ cho các thiết bị `ACTIVE` còn lại.
  3. **Câu hỏi mở bắt buộc gửi Chuyên gia Mật mã Độc lập (`BLK-02`):** Nên giữ thiết kế hiện tại (phân phối `ARK` kèm luồng `rotate-root` khi bị xâm nhập) hay cấm phân phối `ARK` tới thiết bị và yêu cầu người dùng nhập Recovery Key thủ công mỗi khi cập nhật `recovery_blob`?

---

### 1.4 Chuẩn Token Xác thực Đóng băng cho MVP — **JWT `EdDSA` (Ed25519, RFC 8037)** (Giải quyết GAP 08)

Hệ thống **đóng băng duy nhất một chuẩn token** cho MVP (không để mở PASETO song song):
- **Token Format & Algorithm:** **JWT (RFC 7519)** ký bằng **`EdDSA` (Ed25519, RFC 8037)**. Bắt buộc **strict single-algorithm pinning** (`alg == "EdDSA"` duy nhất; từ chối tuyệt đối `none`, `HS256`, `RS256`, `ES256`, mọi `alg` khác). Header bắt buộc chứa `typ: "JWT"`, `alg: "EdDSA"`, `kid: "<key-id>"`.
- **Signing Key Management & Rotation:** Server nạp cặp khóa Ed25519 ký JWT từ KMS/Secret Manager (không hardcode, fail-closed nếu thiếu). Hỗ trợ xoay khóa ký không downtime: xuất bản tối đa 2 khóa hoạt động (`kid_current` để ký mới + xác minh, `kid_previous` chỉ để xác minh trong cửa sổ 30 phút > Access Token TTL 15 phút, sau đó hủy `kid_previous`).
- **Required Claims:**
  - `iss`: URL chuẩn hóa của máy chủ phát hành (ví dụ `https://api.example.com`).
  - `sub`: `user_id` (UUIDv7 string — Account identity).
  - `aud`: `"sync-platform-api"` (kiểm tra khớp tuyệt đối).
  - `iat`: Unix epoch seconds (thời điểm phát hành).
  - `nbf`: Bằng `iat` (không hợp lệ trước thời điểm phát hành).
  - `exp`: `iat + 900` (**Access Token Lifetime = 15 phút**).
  - `jti`: UUIDv7 duy nhất của Access Token.
  - `dev`: `device_id` (UUIDv7 string — Device identity).
  - `dst`: `"ACTIVE"` hoặc `"PENDING"` (Device status tại thời điểm cấp).
- **Clock Skew Handling:** Chấp nhận sai lệch đồng hồ tối đa **±30 giây** khi xác minh `nbf` và `exp`.
- **Refresh Token Standard:** Chuỗi ngẫu nhiên **256-bit CSPRNG** (Base64URL, opaque — không phải JWT), **Lifetime = 30 ngày**, lưu dạng `SHA-256(refresh_token)` trong bảng `device_sessions` gắn chặt `(device_id, token_family_id)`.
  - **Rotation & Reuse Detection:** Mỗi lần gọi `POST /api/v1/auth/refresh` phát hành Refresh Token mới và đánh dấu bản ghi cũ đã dùng (`replaced_by`). Nếu phát hiện một Refresh Token đã thay thế bị gửi lại → **thu hồi ngay toàn bộ `token_family_id` của thiết bị đó** và đóng WebSocket (`4001`).
- **Thống nhất REST & WebSocket Auth + Revocation + Logout:**
  - Cả REST (`/api/v1/*`) và WebSocket (`/api/v1/relay/ws`) bắt buộc truyền Access Token qua HTTP Header `Authorization: Bearer <jwt>` (cấm đưa token lên URL query string; cấm ghi token vào log).
  - Access Token **chỉ giữ trong RAM**; Refresh Token bắt buộc lưu trong **OS Secret Store** (không lưu trong SharedPreferences/JSON thường).
  - Khi Logout hoặc Device Revocation: Server thu hồi `device_sessions`, thêm `device_id` vào cache thu hồi tức thời (Redis/Memory TTL 15 phút ≥ Access Token lifetime) để từ chối cả Access Token còn hạn ngay lập tức trên REST và đóng WebSocket (`4003 DEVICE_REVOKED`).

---

### 1.5 Dẫn xuất Khóa Bản tin (`MEK`), Nonce, Chữ ký Ed25519 & iOS Key Storage
- **Công thức `MEK` (6 tham số ngữ cảnh — `NEEDS INDEPENDENT REVIEW`):**
  ```text
  mek_salt = SHA-256("syncproto-v1-mek-salt" || user_id(16B) || be32(key_epoch) || sender_device_id(16B) || message_id(16B))
  mek_info = "syncproto-v1-mek" || be32(protocol_version) || be32(content_type)
  MEK      = HKDF-SHA256(salt = mek_salt, ikm = SEK_e, info = mek_info, L = 32)
  ```
- **Nonce & Va chạm `message_id`:** Dùng 96-bit CSPRNG `nonce` kết hợp `message_id` UUIDv7 (74 bit ngẫu nhiên/ms) làm cho xác suất va chạm `(MEK, nonce)` **không đáng kể về mặt mật mã (cryptographically negligible)** (không tuyên bố bằng 0 tuyệt đối về toán học). Khi retry gửi cùng 1 bản tin, client bắt buộc gửi lại nguyên bản `EncryptedEnvelope` đã mã hóa/ký sẵn; receiver từ chối trùng `message_id` qua `ReplayWindow`.
- **Exact Ed25519 Signature Transcript (Bắt buộc trên MỌI `EncryptedEnvelope`):**
  ```text
  sig_input = "syncproto-v1-env-sig"(20B) || SHA-256(header_bytes)(32B) || nonce(12B) || SHA-256(ciphertext)(32B)
  sender_signature = Ed25519_Sign(IK_priv_sender, sig_input)
  ```
  Phía nhận bắt buộc **Verify-Before-Decrypt** trên exact raw `header_bytes` và truyền nguyên bản `header_bytes` làm AAD cho `AES-256-GCM`. Giải nén ZSTD giới hạn cứng `max_decompressed_size == plaintext_size`.
- **Lưu trữ Khóa trên iOS (Hậu MVP — `NEEDS INDEPENDENT REVIEW`):** Phân biệt rõ **iOS Keychain Services** (`kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly`, lưu trực tiếp khóa Curve25519) với **Apple Secure Enclave** (chỉ hỗ trợ phần cứng **NIST P-256**). Giữ giao thức cross-platform thống nhất bằng Ed25519/X25519; đánh giá bọc khóa Curve25519 trong Keychain bằng khóa NIST P-256 của Secure Enclave (ECIES) — tuyệt đối không tuyên bố lưu trực tiếp Ed25519/X25519 trong Secure Enclave.

---

### 1.6 Quick Share Streaming Security, Chunk Idempotency Đồng thời & 10-State Machine (Giải quyết GAP 03 & GAP 04)

#### 1.6.1 Mã hóa theo Tệp (`FEK`) & theo Chunk (`CEK_i`)
- Mỗi tệp có `file_id` (UUIDv7), `FEK` (256-bit CSPRNG) nằm trong `FileManifest` (đã mã hóa `MEK` + ký Ed25519).
- Chunk `i` (tối đa 1 MiB plaintext):
  - `CEK_i = HKDF-SHA256(salt = file_id(16B) || be32(i), ikm = FEK, info = "syncproto-v1-chunk-key", L = 32)`
  - `chunk_aad` (45B cố định) = `transfer_id(16B) || file_id(16B) || be32(chunk_index) || be32(total_chunks) || is_final(1B) || be32(chunk_plaintext_size)`
  - Chunk blob = `chunk_nonce(12B CSPRNG) || AES-256-GCM(CEK_i, chunk_nonce, chunk_plaintext, aad = chunk_aad)`.
- Phía nhận xác minh GCM tag từng chunk, ghép đủ `0..total_chunks-1` xuống file tạm, xác minh **SHA-256 toàn tệp khớp `file_sha256`**, rồi gắn MotW (`Zone.Identifier` Win) / `com.apple.quarantine` (macOS).

#### 1.6.2 An toàn Đồng thời & Nhất quán Lưu trữ khi Upload Chunk (Staging-First — GAP 04)
> **Nguyên tắc:** PostgreSQL transactions **KHÔNG** làm cho Object Storage bên ngoài (S3/Local FS) trở nên transactional. Hệ thống đảm bảo an toàn bằng mô hình **Staging-First Immutable Objects + Unique DB Constraint**:
1. **Unique Constraint:** `PRIMARY KEY (file_id, chunk_index)` trong `ephemeral_transfer_chunks`.
2. **Độc lập tính SHA-256:** Server stream HTTP request body vào một khóa staging **duy nhất bất biến** `staging/<transfer_id>/<file_id>/<chunk_index>/<upload_uuid>`, đồng thời tự tính `computed_sha256` của ciphertext. Nếu `computed_sha256 != header X-Chunk-SHA256` → xóa ngay staging object, trả `400 Bad Request (DIGEST_HEADER_MISMATCH)`. Không bao giờ tin tưởng mù quáng header client.
3. **Ghi DB an toàn đồng thời (khi 2 request upload cùng chunk đến đồng thời):**
   - Thực thi `INSERT INTO ephemeral_transfer_chunks (file_id, chunk_index, cipher_size_bytes, cipher_sha256, storage_object_key) VALUES (...) ON CONFLICT (file_id, chunk_index) DO NOTHING RETURNING file_id`.
   - *Nhánh thắng (row inserted):* Staging object vừa ghi trở thành đối tượng bất biến chính thức (`storage_object_key`). Trả `201 Created`.
   - *Nhánh xung đột (0 rows inserted):* Truy vấn `SELECT cipher_sha256 FROM ephemeral_transfer_chunks WHERE file_id=$1 AND chunk_index=$2`:
     - Nếu `existing.cipher_sha256 == computed_sha256`: Xóa staging object dư thừa của request này, tăng `retry_count`, trả **`200 OK` (`idempotent: true`)**.
     - Nếu `existing.cipher_sha256 != computed_sha256`: Xóa staging object dư thừa của request này, trả **`409 Conflict (CHUNK_DIGEST_MISMATCH)`**. **Tuyệt đối không bao giờ ghi đè chunk đã được chấp nhận.**
4. **Xử lý lỗi & Khởi động lại Server:**
   - *Blob ghi thành công nhưng DB insert lỗi / Server crash trước commit:* Staging object không có tham chiếu trong `ephemeral_transfer_chunks` → **Orphan Blob Sweeper** chạy định kỳ (mỗi 5 phút và ngay sau server startup) xóa mọi staging object quá grace window (5 phút) không có bản ghi DB.
   - *DB insert thành công nhưng client mất mạng trước khi nhận `201`:* Client retry gửi lại chunk giống hệt → đi vào nhánh trùng `cipher_sha256` → trả `200 OK` an toàn cả sau khi server restart.

#### 1.6.3 Máy trạng thái Quick Share 10 Trạng thái & Tách bạch 3 Lớp (Giải quyết GAP 03)
Hệ thống tách bạch hoàn toàn **3 trạng thái độc lập**:
- **Transfer Session Status (`ephemeral_transfers.status`):** `PENDING` | `UPLOADING` | `READY` | `DOWNLOADING` | `COMPLETED` | `COMPLETED_WITH_DECLINES` | `DECLINED` | `CANCELLED` | `EXPIRED` | `FAILED`
- **Recipient Status (`ephemeral_transfer_recipients.status`):** `PENDING` | `DOWNLOADING` | `COMPLETED` | `DECLINED` | `FAILED` | `EXPIRED` | `CANCELLED`
- **Storage Status (`ephemeral_transfers.storage_status`):** `ACTIVE` | `PENDING_CLEANUP` | `PURGED`

| # | Kịch bản | Chuyển trạng thái Recipient | Chuyển trạng thái Transfer Session | Storage Status & Điều kiện xóa Chunk |
|---|---|---|---|---|
| 1 | **Sender hủy phiên** (`DELETE` hoặc `CancelTransferFrame`) | Mọi recipient chưa `COMPLETED` → `CANCELLED` | Bất kỳ non-terminal → **`CANCELLED`** | `PENDING_CLEANUP` → **Xóa ngay** toàn bộ chunks |
| 2 | **1 recipient từ chối** (còn recipient khác đang `PENDING`/`DOWNLOADING`) | Recipient đó → `DECLINED`; recipient khác giữ nguyên | Giữ nguyên `READY` hoặc `DOWNLOADING` | Giữ `ACTIVE` (không xóa blob của người nhận khác!) |
| 3 | **Tất cả recipients đều từ chối** | 100% recipients = `DECLINED` | → **`DECLINED`** (terminal) | `PENDING_CLEANUP` → **Xóa ngay** toàn bộ chunks |
| 4 | **1 recipient tải xong, 1 recipient khác còn `PENDING`** | Recipient 1 → `COMPLETED`; Recipient 2 = `PENDING` | Giữ `DOWNLOADING` (chưa terminal) | Giữ `ACTIVE` cho đến khi Recipient 2 xong/từ chối/hết hạn |
| 5 | **Tất cả recipients tải thành công** | 100% recipients = `COMPLETED` | → **`COMPLETED`** (terminal — **KHÔNG BAO GIỜ dùng `CANCELLED`**) | `PENDING_CLEANUP` → **Xóa ngay** toàn bộ chunks |
| 6 | **1 recipient `COMPLETED`, 1 recipient `DECLINED` hoặc `FAILED`** | R1 = `COMPLETED`, R2 = `DECLINED` / `FAILED` | Khi mọi recipient đã ở trạng thái kết thúc (≥1 `COMPLETED` và ≥1 `DECLINED`/`FAILED`) → **`COMPLETED_WITH_DECLINES`** | `PENDING_CLEANUP` → **Xóa ngay** toàn bộ chunks |
| 7 | **Phiên hết hạn (`now() >= expires_at`)** | Mọi recipient chưa `COMPLETED`/`DECLINED` → `EXPIRED` | Nếu chưa có ai `COMPLETED` → **`EXPIRED`**; nếu đã có ≥1 `COMPLETED` → **`COMPLETED_WITH_DECLINES`** | `PENDING_CLEANUP` → Sweeper xóa sạch chunks |
| 8 | **Server khởi động lại giữa phiên** | Giữ nguyên trạng thái trong PostgreSQL | Giữ nguyên (`UPLOADING`/`READY`/`DOWNLOADING`); client tiếp tục retry chunk idempotent | Giữ `ACTIVE` nếu còn hạn; `PENDING_CLEANUP` nếu đã quá `expires_at` |
| 9 | **Hủy khi đang upload chunks** | Mọi recipient → `CANCELLED` | `UPLOADING` → **`CANCELLED`** (từ chối mọi `PUT` chunk tiếp theo với `409`) | `PENDING_CLEANUP` → Xóa mọi chunk đã upload + staging blobs |
| 10 | **Sender ngắt kết nối bất ngờ khi đang upload** | Giữ `PENDING` cho đến hết upload timeout (5 phút) hoặc `expires_at` | `UPLOADING` → **`FAILED`** (nếu vượt upload inactivity timeout) hoặc **`EXPIRED`** | `PENDING_CLEANUP` → Sweeper xóa toàn bộ chunk dở dang |

---

## 2. PROTOCOL SPECIFICATION (`SyncProto v1` — STANDALONE V2.2)

### 2.1 Strict Canonical Protobuf Wire-Format Validator (Giải quyết GAP 09)
Cả Rust (`core/sync-protocol/src/strict_wire.rs`) và Go (`server/internal/relay/strict_wire.go`) **bắt buộc** chạy cùng quy chuẩn pre-validation trước khi decode:
1. Cấm duplicate singular fields (cấm "last-one-wins").
2. Cấm duplicate `oneof` fields.
3. Cấm unknown field tags (strict allowlist cho `protocol_version = 1`; tương thích tiến kiểm soát tường minh bằng `protocol_version = 2`).
4. Cấm non-minimal varints (overlong encoding hoặc > 10 bytes).
5. Kiểm tra UUID binary (`len == 16` + version 7 & RFC 9562 variant bits) và UUID string (đúng 36 ký tự thường có dấu gạch ngang).
6. Kiểm tra UTF-8 hợp lệ, cấm byte `NUL` (`0x00`).
7. Cấm wire type sai, length-delimited bị cắt cụt (truncated), vượt giới hạn khung (oversized), byte thừa (trailing bytes) và nested message trùng lặp/sai cấu trúc.

### 2.2 Toàn văn Schema Protobuf v3 (`SyncProto v1` — Tự đủ 100%)

```protobuf
syntax = "proto3";
package syncproto.v1;

enum ContentType {
  CONTENT_TYPE_UNSPECIFIED = 0;
  CONTENT_TYPE_TEXT_PLAIN = 1;
  CONTENT_TYPE_IMAGE_PNG = 2;
  CONTENT_TYPE_IMAGE_JPEG = 3;
  CONTENT_TYPE_FILE_MANIFEST = 4;
  CONTENT_TYPE_CONTROL_KEY_ROTATION = 10;
}

enum Compression {
  COMPRESSION_NONE = 0;
  COMPRESSION_ZSTD = 1;
}

// GAP 06: 4 trạng thái Presence chính xác (đổi PUSH_REACHABLE -> PUSH_REGISTERED)
enum DevicePresenceState {
  PRESENCE_UNKNOWN = 0;
  PRESENCE_SOCKET_CONNECTED = 1;
  PRESENCE_PUSH_REGISTERED = 2;
  PRESENCE_LAST_SEEN = 3;
}

// GAP 03: Máy trạng thái phiên truyền Quick Share đầy đủ (10 trạng thái)
enum TransferLifecycleStatus {
  TRANSFER_STATUS_UNSPECIFIED = 0;
  TRANSFER_STATUS_PENDING = 1;
  TRANSFER_STATUS_UPLOADING = 2;
  TRANSFER_STATUS_READY = 3;
  TRANSFER_STATUS_DOWNLOADING = 4;
  TRANSFER_STATUS_COMPLETED = 5;
  TRANSFER_STATUS_COMPLETED_WITH_DECLINES = 6;
  TRANSFER_STATUS_DECLINED = 7;
  TRANSFER_STATUS_CANCELLED = 8;
  TRANSFER_STATUS_EXPIRED = 9;
  TRANSFER_STATUS_FAILED = 10;
}

enum RecipientTransferStatus {
  RECIPIENT_STATUS_UNSPECIFIED = 0;
  RECIPIENT_STATUS_PENDING = 1;
  RECIPIENT_STATUS_DOWNLOADING = 2;
  RECIPIENT_STATUS_COMPLETED = 3;
  RECIPIENT_STATUS_DECLINED = 4;
  RECIPIENT_STATUS_FAILED = 5;
  RECIPIENT_STATUS_EXPIRED = 6;
  RECIPIENT_STATUS_CANCELLED = 7;
}

message ClientCapabilities {
  uint64 max_inline_bytes = 1;
  bool supports_chunked_transfer = 2;
  repeated Compression supported_compressions = 3;
}

message ClientHello {
  repeated uint32 supported_versions = 1; // [1]
  string device_id = 2;                   // UUIDv7 lowercase string
  uint32 current_key_epoch = 3;
  ClientCapabilities capabilities = 4;
}

message ServerHello {
  uint32 negotiated_version = 1;
  string session_id = 2;
  int64 server_time_ms = 3;               // UTC epoch ms (dùng kiểm tra clock skew > 5 phút)
  uint32 heartbeat_interval_ms = 4;       // 25000
  uint64 max_frame_bytes = 5;             // 4194304 (4 MiB)
  uint32 current_key_epoch = 6;
  bool rotation_pending = 7;
  repeated PresenceUpdate initial_presence = 8;
}

message PingFrame {
  uint64 ping_id = 1;
  int64 sent_at_ms = 2;
}

message PongFrame {
  uint64 ping_id = 1;
  int64 server_time_ms = 2;
}

message PresenceUpdate {
  string device_id = 1;
  DevicePresenceState state = 2;
  int64 last_active_at_ms = 3;
}

// GAP 05: Bổ sung Hybrid Logical Clock (HLC) vào EnvelopeHeader (exact raw bytes = AAD)
message EnvelopeHeader {
  uint32 protocol_version = 1;            // = 1
  bytes message_id = 2;                   // 16 bytes UUIDv7
  string sender_device_id = 3;            // 36-char lowercase UUIDv7
  repeated string target_device_ids = 4;  // Rỗng = mọi thiết bị ACTIVE trừ sender
  uint64 sender_seq = 5;                  // Bộ đếm đơn điệu tăng dần theo sender
  uint32 key_epoch = 6;                   // Phiên bản SEK_e
  ContentType content_type = 7;
  Compression compression = 8;
  int64 hlc_physical_ms = 9;              // HLC physical component (không bao giờ chạy lùi)
  uint32 hlc_logical_counter = 10;        // HLC logical counter (phá vỡ đồng thời / clock backwards)
  int64 expires_at_ms = 11;               // UTC epoch ms (TTL)
  uint64 plaintext_size = 12;             // Kích thước plaintext gốc trước nén/mã hóa
  string transfer_id = 13;                // UUIDv7 nếu content_type == FILE_MANIFEST
}

message EncryptedEnvelope {
  bytes header_bytes = 1;                 // Exact serialized EnvelopeHeader (AAD)
  bytes nonce = 2;                        // 12 bytes CSPRNG
  bytes ciphertext = 3;                   // Ciphertext + 16 bytes GCM tag
  bytes sender_signature = 4;             // 64 bytes Ed25519 signature
}

message FileEntry {
  string file_id = 1;                     // UUIDv7 riêng từng tệp
  string sanitized_name = 2;
  string mime_type = 3;
  uint64 file_size_bytes = 4;
  uint32 chunk_size_bytes = 5;            // 1048576 (1 MiB)
  uint32 total_chunks = 6;
  bytes file_sha256 = 7;                  // 32 bytes SHA-256 toàn tệp gốc
  bytes fek = 8;                          // 32 bytes File Encryption Key riêng
}

message FileManifest {
  string transfer_id = 1;
  repeated FileEntry files = 2;
  int64 expires_at_ms = 3;
  string optional_note = 4;
}

message AckFrame {
  bytes message_id = 1;
  enum Status {
    ACK_OK = 0;
    ACK_DUPLICATE = 1;
    ACK_KEY_EPOCH_MISMATCH = 2;
    ACK_KEY_ROTATION_REQUIRED = 3;
    ACK_SIZE_LIMIT_EXCEEDED = 4;
    ACK_EXPIRED = 5;
    ACK_AUTH_FAILED = 6;
    ACK_REPLAY_REJECTED = 7;
    ACK_INVALID_WIRE_FORMAT = 8;
  }
  Status status = 2;
  uint32 expected_key_epoch = 3;
}

message CancelTransferFrame {
  string transfer_id = 1;
  string actor_device_id = 2;
  string reason = 3;                      // "USER_CANCELLED" | "RECIPIENT_DECLINED" | "STORAGE_FULL" | "ERROR"
}

message TransferStatusFrame {
  string transfer_id = 1;
  string device_id = 2;
  TransferLifecycleStatus transfer_status = 3;
  RecipientTransferStatus recipient_status = 4;
  uint32 completed_chunks = 5;
  uint32 total_chunks = 6;
  int64 updated_at_ms = 7;
}

message KeyRotationNotice {
  uint32 new_key_epoch = 1;
  string rotated_by_device_id = 2;
  bool rotation_pending = 3;
}

message RelayFrame {
  oneof payload {
    ClientHello client_hello = 1;
    ServerHello server_hello = 2;
    PingFrame ping = 3;
    PongFrame pong = 4;
    PresenceUpdate presence = 5;
    EncryptedEnvelope envelope = 6;
    AckFrame ack = 7;
    CancelTransferFrame cancel_transfer = 8;
    TransferStatusFrame transfer_status = 9;
    KeyRotationNotice key_rotation_notice = 10;
  }
}
```

### 2.3 Bảng Phân quyền Khung Điều khiển WebSocket (Directional Authz)
- **`Client → Server` ONLY:** `ClientHello` (`device_id == session.dev`, chỉ 1 lần đầu), `PingFrame`.
- **`Server → Client` ONLY:** `ServerHello`, `PongFrame`, `PresenceUpdate`, `KeyRotationNotice` (Client gửi bất kỳ khung nào trong 4 loại này → từ chối & đóng WS `4008`).
- **`Client ↔ Server` (Kiểm tra session & DB):**
  - `EncryptedEnvelope`: `sender_device_id == session.dev`; `rotation_state == 'CLEAN'`; mọi `target_device_ids` thuộc `session.sub`.
  - `AckFrame`: Client chỉ gửi ACK cho `message_id` được giao tới `session.dev`.
  - `CancelTransferFrame`: `actor_device_id == session.dev`; chỉ `sender_device_id` hủy toàn phiên (`CANCELLED`); recipient chỉ chuyển bản ghi của mình sang `DECLINED` (khớp 100% REST `DELETE /api/v1/transfers/{id}`).
  - `TransferStatusFrame`: `device_id == session.dev` và là sender hoặc recipient hợp lệ của `transfer_id`.

### 2.4 Bộ 18 Test Vectors Chuẩn hóa (`TV-01` → `TV-18`, Giải quyết GAP 09)

#### A. 6 Golden Positive/Crypto Vectors (`TV-01` → `TV-06`)
- `TV-01`: 3-DH Pairing + Canonical Transcript `T` + 6-digit SAS + `WrapKey` (thay 1 byte khóa phải đổi SAS).
- `TV-02`: `MEK` 6 tham số ngữ cảnh + `AES-256-GCM` AAD `header_bytes` + Ed25519 Verify-Before-Decrypt (thay đổi bất kỳ 1 trong 6 tham số `MEK` hoặc 1 bit `header_bytes`/`ciphertext`/`signature` phải fail).
- `TV-03`: Replay Window (`ACK_REPLAY_REJECTED`) & Expiration (`ACK_EXPIRED`) & HLC ordering tie-break.
- `TV-04`: Per-File `FEK` + Per-Chunk `CEK_i` + 45B `chunk_aad` + `file_sha256` (tráo chunk / cắt chunk cuối phải fail).
- `TV-05`: ZSTD Decompression Bomb Guard (`decompressed > plaintext_size` phải từ chối trước khi cấp phát).
- `TV-06`: Protobuf Interop 2 chiều Rust `prost` ↔ Go `protobuf` cho đủ 10 nhánh `RelayFrame`.

#### B. 12 Independent Negative Strict Protobuf Vectors (`TV-07` → `TV-18`)
Mỗi điều kiện lỗi độc lập mang 1 ID riêng, chạy bắt buộc trên CI cho cả Rust và Go:

| ID | Điều kiện lỗi độc lập | Mẫu Input Bytes (Hex minh họa cho `EnvelopeHeader` / `RelayFrame`) | Lý do từ chối kỳ vọng | Rust Result | Go Result | Error Category | CI Assertion |
|---|---|---|---|---|---|---|---|
| **TV-07** | Duplicate singular field | `08 01 28 05 28 06` (`sender_seq` tag 5 lặp 2 lần) | `DUPLICATE_SINGULAR_FIELD` | `Err(Wire::DuplicateField)` | `ErrDuplicateField` | `WIRE_FORMAT` | Both reject, exact code match |
| **TV-08** | Duplicate `oneof` field | `1A 02 08 01 32 00` (`RelayFrame` chứa cả `ping` tag 3 & `envelope` tag 6) | `DUPLICATE_ONEOF_FIELD` | `Err(Wire::DuplicateOneof)` | `ErrDuplicateOneof` | `WIRE_FORMAT` | Both reject, exact code match |
| **TV-09** | Unknown field tag | `08 01 F8 06 01` (tag `99` không nằm trong allowlist v1) | `UNKNOWN_FIELD_TAG` | `Err(Wire::UnknownField)` | `ErrUnknownField` | `WIRE_FORMAT` | Both reject, exact code match |
| **TV-10** | Non-minimal varint | `08 81 00` (`protocol_version=1` mã hóa overlong 2 bytes) | `NON_MINIMAL_VARINT` | `Err(Wire::NonMinimalVarint)` | `ErrNonMinimalVarint` | `WIRE_FORMAT` | Both reject, exact code match |
| **TV-11** | Invalid UUID binary encoding | `12 0F <15 bytes>` (`message_id` dài 15B hoặc sai bits version 7) | `INVALID_UUID_BYTES` | `Err(Wire::InvalidUuidBytes)` | `ErrInvalidUuidBytes` | `SEMANTIC_VALIDATION` | Both reject, exact code match |
| **TV-12** | Invalid UUID textual encoding | `1A 24 "019412A8-..."` (`sender_device_id` chứa chữ hoa hoặc sai gạch ngang) | `INVALID_UUID_STRING` | `Err(Wire::InvalidUuidString)` | `ErrInvalidUuidString` | `SEMANTIC_VALIDATION` | Both reject, exact code match |
| **TV-13** | Malformed UTF-8 string | `1A 04 FF FE 00 41` (byte không hợp lệ UTF-8 hoặc chứa `NUL 0x00`) | `MALFORMED_UTF8` | `Err(Wire::MalformedUtf8)` | `ErrMalformedUtf8` | `WIRE_FORMAT` | Both reject, exact code match |
| **TV-14** | Trailing bytes | `<valid PingFrame bytes> DE AD BE EF` | `TRAILING_BYTES` | `Err(Wire::TrailingBytes)` | `ErrTrailingBytes` | `WIRE_FORMAT` | Both reject, exact code match |
| **TV-15** | Incorrect wire type | `0A 01 01` (tag 1 `protocol_version` dùng wire type 2 thay vì 0 varint) | `INVALID_WIRE_TYPE` | `Err(Wire::InvalidWireType)` | `ErrInvalidWireType` | `WIRE_FORMAT` | Both reject, exact code match |
| **TV-16** | Truncated length-delimited field | `12 10 01 02 03` (khai báo length 16 nhưng chỉ có 3 bytes) | `TRUNCATED_FIELD` | `Err(Wire::Truncated)` | `ErrTruncated` | `WIRE_FORMAT` | Both reject, exact code match |
| **TV-17** | Oversized field length | `12 80 80 80 04 ...` (khai báo length > `max_frame_bytes` 4 MiB) | `OVERSIZED_FIELD` | `Err(Wire::Oversized)` | `ErrOversized` | `LIMIT_EXCEEDED` | Both reject before alloc |
| **TV-18** | Malformed / duplicate nested message | `ClientHello` chứa 2 trường `capabilities` (tag 4 lặp) hoặc nested field lỗi | `MALFORMED_NESTED_MSG` | `Err(Wire::InvalidNested)` | `ErrInvalidNested` | `WIRE_FORMAT` | Both reject, exact code match |

---

### 2.5 Checklist Kiểm toán Mật mã Độc lập Bắt buộc (`BLK-02`)
Trước khi đóng băng `TV-01` → `TV-18` và bắt đầu Sprint 1, chuyên gia mật mã độc lập phải rà soát chính thức toàn bộ 10 hạng mục:
1. X25519 3-DH Pairing, Canonical Transcript `T` và chuyển đổi unbiased sang 6-digit SAS.
2. Công thức dẫn xuất `MEK` 6 tham số ngữ cảnh và `CEK_i`.
3. Phân cấp `ARK` / `SEK_e` và mô hình mối đe dọa khi phân phối `ARK` tới thiết bị `ACTIVE`.
4. Định dạng `recovery_blob` và giao dịch nguyên tử `/api/v1/keys/rotate`.
5. Máy trạng thái 5 tầng Device Revocation & `ROTATION_PENDING` + khóa đồng thời Pairing/Rotation.
6. Cơ chế chống Replay (`ReplayWindow` + HLC + `sender_seq`).
7. Quản lý Nonce 96-bit AES-256-GCM và quy tắc cấm tái sử dụng `(MEK, nonce)` khi retry.
8. Exact Ed25519 Signature Transcript và quy tắc Verify-Before-Decrypt trên `header_bytes`.
9. Strict Protobuf Wire-Format Pre-Validator (`TV-07` → `TV-18`) và chống sai khác Rust/Go.
10. Chiến lược lưu khóa iOS (Keychain vs Secure Enclave NIST P-256 wrapping) cho giai đoạn hậu MVP.
